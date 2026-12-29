//! The source inventory: which languages and formats a committed revision
//! holds, per requested target (BL-207 AP-2).
//!
//! [`SourceGuard::collect`] answers one [`Request`] with one [`Snapshot`]: a
//! binding per target, one inventory per distinct commit and a gap for
//! everything that could not be established. A target with a failure has no
//! binding and, unless another target shares it intact, no inventory: a
//! truncated tree is never published. Only committed objects are read, from
//! the approved main worktree's repository and through a contained Git
//! ([`git`]); staged, unstaged and untracked changes do not exist for it.
//! Nothing is written, no instance is started and no state is kept.
//!
//! `production` and `export` are bound by an owner's capture ([`evidence`]),
//! which the caller took beforehand: the Guard starts no owner tool. The
//! release's commit is then read from the Product's Git like any other; the
//! export is listed from its capture alone.
//!
//! [`analysis`] builds on it: which source depends on which provider in one
//! bound candidate (AP-3), with a store of its own.

pub mod analysis;
mod classify;
mod contract;
mod evidence;
mod git;
mod process;
mod roots;

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::path::{Path, PathBuf};

use self::classify::Layout;
pub use self::classify::{Class, Domain, Label};
pub use self::contract::{
    Binding, Digest, Gap, GapCode, Inventory, Oid, Repository, Request, RequestError, Row, Scope,
    Snapshot, Target, Totals,
};
use self::evidence::{Capture, Pin};
use self::git::{Entry, Fault, Git, Limits};
use crate::change::RootKey;
use crate::config::{inside, normalize};

/// What the caller vouches for: where the repository, Git, the machine file
/// and the captures are. None of it comes from a request.
#[derive(Debug, Clone)]
pub struct ScanContext {
    repo_root: PathBuf,
    /// None for an installation that has no Git.
    git_exe: Option<String>,
    machine_config: Option<PathBuf>,
    captures: Vec<(Target, PathBuf)>,
    limits: Limits,
}

impl ScanContext {
    /// `repo_root` and `git_exe` must be absolute and Unicode, and Git must
    /// lie outside the repository.
    pub fn new(
        repo_root: &OsStr,
        git_exe: &OsStr,
        machine_config: Option<&Path>,
    ) -> Result<Self, RequestError> {
        let absolute = |name: &str, value: &OsStr| {
            value
                .to_str()
                .filter(|text| Path::new(text).is_absolute() && !text.contains('"'))
                .map(str::to_string)
                .ok_or_else(|| {
                    RequestError::new(format!("{name} must be an absolute Unicode path"))
                })
        };
        let context = Self {
            repo_root: absolute("--repo-root", repo_root)?.into(),
            git_exe: Some(absolute("--git-exe", git_exe)?),
            machine_config: machine_config.map(Path::to_path_buf),
            captures: Vec::new(),
            limits: Limits::RULED,
        };
        context.git_outside(&context.repo_root)?;
        Ok(context)
    }

    /// For an installation that reads no Git: only its configured roots.
    fn without_git(machine_config: &Path) -> Self {
        Self {
            repo_root: PathBuf::new(),
            git_exe: None,
            machine_config: Some(machine_config.to_path_buf()),
            captures: Vec::new(),
            limits: Limits::RULED,
        }
    }

    /// Add the capture `file` for `target`, `production` or `export`. It is
    /// read when a request names the target, and ignored otherwise.
    pub fn with_capture(mut self, target: &str, file: PathBuf) -> Result<Self, RequestError> {
        let target = [Target::Environment(RootKey::Production), Target::Export]
            .into_iter()
            .find(|owned| owned.as_str() == target)
            .ok_or_else(|| RequestError::new("--capture is for production or export"))?;
        self.captures.push((target, file));
        Ok(self)
    }

    fn capture(&self, target: Target) -> Result<Capture, GapCode> {
        let files: Vec<PathBuf> = self
            .captures
            .iter()
            .filter(|(known, _)| *known == target)
            .map(|(_, file)| file.clone())
            .collect();
        Capture::read(&files)
    }

    fn git_outside(&self, root: &Path) -> Result<(), RequestError> {
        let within = |exe: &String| inside(&physical(Path::new(exe)), &physical(root));
        if self.git_exe.as_ref().is_some_and(within) {
            return Err(RequestError::new(
                "--git-exe must lie outside every observed root",
            ));
        }
        Ok(())
    }
}

/// The identity of the directory or file `path` leads to (links followed);
/// of the spelling itself when nothing is there.
fn physical(path: &Path) -> String {
    let resolved = path.canonicalize().unwrap_or_else(|_| path.to_path_buf());
    let text = resolved.to_string_lossy();
    normalize(match text.strip_prefix(r"\\?\") {
        Some(drive) if drive.as_bytes().get(1) == Some(&b':') => drive,
        _ => &text,
    })
}

/// How a target that is still in the running gets its revision.
enum Source<'a> {
    /// From a reference; an environment's by its configured root.
    Reference(Option<&'a Path>),
    /// From the release owner's evidence.
    Release(Pin),
    /// From the DevInfra owner's evidence, its files included.
    Export(Capture),
}

/// The native Guard over one [`ScanContext`].
pub struct SourceGuard {
    context: ScanContext,
}

impl SourceGuard {
    pub fn new(context: ScanContext) -> Self {
        Self { context }
    }

    /// Answer `request`. An error means nothing was read from any source.
    pub fn collect(&self, request: Request) -> Result<Snapshot, RequestError> {
        self.collect_with(&Git::new(&self.context), request)
    }

    fn collect_with(&self, git: &Git, request: Request) -> Result<Snapshot, RequestError> {
        let mut snapshot = Snapshot::empty(&request);
        let environments = self.environments(&request)?;
        let root = |key: RootKey| {
            environments
                .iter()
                .find(|(known, _)| *known == key)
                .map(|(_, root)| root.as_path())
        };

        // Every target either has a source to pin it or has its gap here.
        let mut pending: Vec<(Target, Source)> = Vec::new();
        for target in request.targets() {
            let source = match target {
                Target::OriginMaster => Ok(Source::Reference(None)),
                Target::Export => self.context.capture(*target).map(Source::Export),
                Target::Environment(key) => match root(*key) {
                    None => Err(GapCode::RootInvalid),
                    Some(path) if *key == RootKey::Production => self
                        .context
                        .capture(*target)
                        .and_then(|capture| evidence::bind_release(&capture, path))
                        .map(Source::Release),
                    Some(path) => Ok(Source::Reference(Some(path))),
                },
            };
            match source {
                Ok(source) => pending.push((*target, source)),
                Err(code) => snapshot.gap(*target, Fault::whole(code)),
            }
        }
        if pending.is_empty() {
            return Ok(snapshot.sorted());
        }
        if let Err(fault) = git.verify_main() {
            for (target, _) in pending {
                snapshot.gap(target, fault.clone());
            }
            return Ok(snapshot.sorted());
        }

        // Each reference is resolved once; targets on one commit share it.
        let mut revisions: BTreeMap<Oid, Vec<(Target, Pin)>> = BTreeMap::new();
        for (target, source) in pending {
            let pin = match source {
                Source::Release(pin) => Ok(pin),
                Source::Reference(configured) => {
                    git.resolve_ref(target, configured)
                        .map(|(commit, reference)| Pin {
                            commit,
                            reference: reference.into(),
                            export_identity: None,
                            observed_at: None,
                            tag: None,
                        })
                }
                Source::Export(capture) => {
                    match self.export(&capture, request.scope()) {
                        Ok((pin, tree, inventory)) => {
                            snapshot.inventories.insert(pin.commit.clone(), inventory);
                            snapshot
                                .bindings
                                .insert(target.as_str(), Binding::new(pin, tree));
                        }
                        Err(code) => snapshot.gap(target, Fault::whole(code)),
                    }
                    continue;
                }
            };
            match pin {
                Ok(pin) => revisions
                    .entry(pin.commit.clone())
                    .or_default()
                    .push((target, pin)),
                Err(fault) => snapshot.gap(target, fault),
            }
        }
        let mut headers = BTreeMap::new();
        for (commit, targets) in revisions {
            match self.revision(git, &commit, &mut headers) {
                Ok((tree, inventory, notes)) => {
                    for (target, pin) in targets {
                        for note in &notes {
                            snapshot.gap(target, note.clone());
                        }
                        snapshot
                            .bindings
                            .insert(target.as_str(), Binding::new(pin, tree.clone()));
                    }
                    snapshot.inventories.insert(commit, inventory);
                }
                Err(faults) => {
                    for (target, _) in targets {
                        for fault in &faults {
                            snapshot.gap(target, fault.clone());
                        }
                    }
                }
            }
        }
        Ok(snapshot.sorted())
    }

    /// The export of `capture`: from its bytes alone, once `--repo-root` is
    /// known to be a main worktree.
    fn export(&self, capture: &Capture, scope: Scope) -> Result<(Pin, Oid, Inventory), GapCode> {
        let root = &self.context.repo_root;
        let (pin, tree, entries) = evidence::bind_export(
            capture,
            &[normalize(&root.to_string_lossy()), physical(root)],
            &physical(&root.join(".git")),
            scope,
        )?;
        let rows = entries
            .iter()
            .map(|entry| classify::classify(entry, Some(Layout::DevInfra)))
            .collect();
        Ok((pin, tree, Inventory::of(rows)))
    }

    /// The usable configured roots when the request names an environment.
    fn environments(&self, request: &Request) -> Result<Vec<(RootKey, PathBuf)>, RequestError> {
        let named = request
            .targets()
            .iter()
            .any(|target| matches!(target, Target::Environment(_)));
        if !named {
            return Ok(Vec::new());
        }
        let Some(path) = &self.context.machine_config else {
            return Err(RequestError::new(
                "--machine-config is required for lane_1, lane_2 and production",
            ));
        };
        let environments = roots::load(path);
        for (_, root) in &environments {
            self.context.git_outside(root)?;
        }
        Ok(environments)
    }

    /// One commit's tree and inventory, with the gaps that leave it usable;
    /// or the faults that withhold it.
    fn revision(
        &self,
        git: &Git,
        commit: &Oid,
        headers: &mut BTreeMap<Oid, Vec<u8>>,
    ) -> Result<(Oid, Inventory, Vec<Fault>), Vec<Fault>> {
        let tree = git.tree(commit).map_err(|fault| vec![fault])?;
        let mut entries = git.entries(commit).map_err(|fault| vec![fault])?;
        self.probe(git, &mut entries, headers)?;

        let mut notes = Vec::new();
        let layout = classify::layout(&entries);
        if layout.is_none() {
            notes.push(Fault::whole(GapCode::Layout));
        }
        let mut rows = Vec::with_capacity(entries.len());
        for entry in &entries {
            if !entry.is_file() {
                notes.push(Fault::at(GapCode::UnsupportedEntry, &entry.path));
            }
            rows.push(classify::classify(entry, layout));
        }
        Ok((tree, Inventory::of(rows), notes))
    }

    /// Read the first bytes of the files only their content can classify.
    fn probe(
        &self,
        git: &Git,
        entries: &mut [Entry],
        headers: &mut BTreeMap<Oid, Vec<u8>>,
    ) -> Result<(), Vec<Fault>> {
        let mut unresolved: Vec<&mut Entry> = entries
            .iter_mut()
            .filter(|entry| classify::needs_header(entry))
            .collect();
        let over: Vec<Fault> = unresolved
            .iter()
            .filter(|entry| entry.size > self.context.limits.bytes)
            .map(|entry| Fault::at(GapCode::Limit, &entry.path))
            .collect();
        if !over.is_empty() {
            return Err(over);
        }
        let mut open: BTreeMap<&Oid, &Entry> = BTreeMap::new();
        for entry in &unresolved {
            if !headers.contains_key(&entry.oid) {
                open.entry(&entry.oid).or_insert(entry);
            }
        }
        let open: Vec<&Entry> = open.into_values().collect();
        let wanted: Vec<(Oid, u64)> = open.iter().map(|e| (e.oid.clone(), e.size)).collect();
        let mut done = 0;
        while done < wanted.len() {
            let blobs = git
                .read_blobs(&wanted[done..])
                .map_err(|(at, code)| vec![Fault::at(code, &open[done + at].path)])?;
            for (mut header, (oid, _)) in blobs.into_iter().zip(&wanted[done..]) {
                header.truncate(classify::HEADER_BYTES);
                headers.insert(oid.clone(), header);
                done += 1;
            }
        }
        for entry in &mut unresolved {
            entry.header = headers.get(&entry.oid).cloned();
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests;
