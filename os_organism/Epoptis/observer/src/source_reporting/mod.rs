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
//! `production` and `export` need an owner's capture. This build takes none,
//! so both answer `CAPTURE_MISSING`.

mod classify;
mod contract;
mod git;
mod roots;

use std::collections::BTreeMap;
use std::ffi::OsStr;
use std::path::{Path, PathBuf};

pub use self::classify::{Class, Domain, Label};
pub use self::contract::{
    Binding, Gap, GapCode, Inventory, Oid, Repository, Request, RequestError, Row, Scope, Snapshot,
    Target, Totals,
};
use self::git::{Entry, Fault, Git, Limits};
use crate::change::RootKey;
use crate::config::{inside, normalize};

/// What the caller vouches for: where the repository, Git and the machine
/// file are. None of it comes from a request.
#[derive(Debug, Clone)]
pub struct ScanContext {
    repo_root: PathBuf,
    git_exe: String,
    machine_config: Option<PathBuf>,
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
            git_exe: absolute("--git-exe", git_exe)?,
            machine_config: machine_config.map(Path::to_path_buf),
            limits: Limits::RULED,
        };
        context.git_outside(&context.repo_root)?;
        Ok(context)
    }

    fn git_outside(&self, root: &Path) -> Result<(), RequestError> {
        if inside(&physical(Path::new(&self.git_exe)), &physical(root)) {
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

        // Every target either stays for Git or has its gap here.
        let mut pending: Vec<(Target, Option<&Path>)> = Vec::new();
        for target in request.targets() {
            let refused = match target {
                Target::Export => Some(GapCode::CaptureMissing),
                Target::OriginMaster => {
                    pending.push((*target, None));
                    None
                }
                Target::Environment(key) => match (key, root(*key)) {
                    (_, None) => Some(GapCode::RootInvalid),
                    (RootKey::Production, Some(_)) => Some(GapCode::CaptureMissing),
                    (_, Some(path)) => {
                        pending.push((*target, Some(path)));
                        None
                    }
                },
            };
            if let Some(code) = refused {
                snapshot.gap(*target, Fault::whole(code));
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
        let mut revisions: BTreeMap<Oid, Vec<(Target, &'static str)>> = BTreeMap::new();
        for (target, configured) in pending {
            match git.resolve_ref(target, configured) {
                Ok((commit, reference)) => revisions
                    .entry(commit)
                    .or_default()
                    .push((target, reference)),
                Err(fault) => snapshot.gap(target, fault),
            }
        }
        let mut headers = BTreeMap::new();
        for (commit, targets) in revisions {
            match self.revision(git, &commit, &mut headers) {
                Ok((tree, inventory, notes)) => {
                    for (target, reference) in targets {
                        for note in &notes {
                            snapshot.gap(target, note.clone());
                        }
                        snapshot.bindings.insert(
                            target.as_str(),
                            Binding {
                                commit: commit.clone(),
                                reference: reference.into(),
                                tree: tree.clone(),
                            },
                        );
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
        for entry in &mut unresolved {
            if !headers.contains_key(&entry.oid) {
                let header = git.header(entry).map_err(|fault| vec![fault])?;
                headers.insert(entry.oid.clone(), header);
            }
            entry.header = headers.get(&entry.oid).cloned();
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests;
