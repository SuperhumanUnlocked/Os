//! The Source Reader: one bound candidate as one complete, verified list of
//! files (BL-207 AP-3 §3).
//!
//! - **Commit**: membership and rows are the inventory's own
//!   ([`SourceGuard::collect`]); bytes are committed blobs.
//! - **Staged**: the integration owner's manifest of stage-zero entries; bytes
//!   are the named blobs, never `HEAD` and never the working files.
//! - **Release**: the sealed file list the release owner verified
//!   ([`Release`]); bytes are read in place and compared with it.
//! - **Worktree**: the owner's manifest, complete or as changes on its base
//!   commit; bytes are read in place and compared with the manifest before and
//!   after. An edit that is undone between the two is not seen, which the
//!   candidate states ([`RESTORED_EDIT`]).
//!
//! A manifest comes from the caller's trusted binding, and the request names
//! its digest. It is validated offline: this module discovers no index, change
//! or merge by itself and recomputes no owner fingerprint.

use std::cell::Cell;
use std::collections::{BTreeMap, BTreeSet};
use std::fs::File as Handle;
use std::io::Read as _;
use std::path::Path;

use serde::Deserialize;

use super::contexts::steers;
use super::contract::{
    Area, Assurance, Candidate, Content, Gap, GapCode, Owned, Scope, Source, SourceKind, Stop,
    digest_of,
};
use super::release::Release;
use crate::change::RootKey;
use crate::config::{inside, normalize, root_path};
use crate::source_reporting::classify::{self, Class, Domain, HEADER_BYTES, Label};
use crate::source_reporting::contract::{
    Digest, MAX_INPUT_BYTES, Object, Oid, Repository, Request, Row, Target,
};
use crate::source_reporting::evidence::{blob_id, contained, sha256};
use crate::source_reporting::git::{Entry, Fault, Git};
use crate::source_reporting::{SourceGuard, physical};

/// Recorded with every candidate that is read in place.
pub(super) const RESTORED_EDIT: &str = "read in place: an edit restored between the checks before and after, or a file in a \
     directory without a listed source, is not detected";

/// Recorded with every release.
const UNSEALED_MODES: &str = "the sealed list has no file modes: every file counts as a plain one";

/// Files that decide how names resolve, beside the sources themselves.
const LOOKUP_FILES: [&str; 5] = [
    "Cargo.toml",
    "package.json",
    "pyproject.toml",
    "pytest.ini",
    "tsconfig.json",
];

/// The languages an adapter can exist for.
pub(super) fn analyzable(label: Label) -> bool {
    matches!(
        label,
        Label::JavaScript | Label::PowerShell | Label::Python | Label::Rust
    )
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct File {
    pub area: Area,
    pub class: Class,
    pub content: Content,
    pub domain: Domain,
    pub label: Option<Label>,
    pub mode: String,
    pub size: u64,
}

impl File {
    /// The language of a source an adapter can read.
    pub fn language(&self) -> Option<Label> {
        self.label.filter(|label| analyzable(*label))
    }
}

/// Whether `path` decides how names resolve.
pub(super) fn is_lookup(path: &str) -> bool {
    LOOKUP_FILES.contains(&path.rsplit('/').next().unwrap_or(path))
}

/// The verified view of one candidate.
pub(super) struct SourceSnapshot<'a> {
    pub candidate: Candidate,
    /// Every path of the view.
    pub files: BTreeMap<String, File>,
    /// What is not established about it, whatever the operation.
    pub gaps: Vec<Gap>,
    /// Old → new path, as the owner declared.
    pub moves: BTreeMap<String, String>,
    /// Bytes read so far.
    pub read: Cell<u64>,
    reader: &'a Reader<'a>,
    source: Source,
    unlisted: BTreeSet<String>,
}

pub(super) struct Reader<'a> {
    pub guard: &'a SourceGuard,
    pub git: &'a Git<'a>,
    pub installation: RootKey,
    /// The installation's configured root.
    pub root: &'a Path,
    pub manifest: Option<&'a Path>,
    /// The verified release of a release source.
    pub release: Option<&'a Release>,
}

impl<'a> Reader<'a> {
    /// The complete view of `source`. What cannot be established stops it.
    pub fn snapshot(&'a self, source: &Source, scope: &Scope) -> Result<SourceSnapshot<'a>, Stop> {
        let mut view = match source {
            Source::Commit {
                commit,
                base,
                target,
            } => self.commit(commit, base.as_ref(), *target)?,
            Source::Release(_) => self.released()?,
            Source::Worktree(owned) => self.owned(owned, None)?,
            Source::Staged { owned, target } => self.owned(owned, Some(target))?,
        };
        let links = view
            .files
            .iter()
            .filter(|(path, file)| !file.mode.starts_with("100") && scope.holds(path))
            .map(|(path, _)| Gap::new(GapCode::UnsupportedEntry, "a link or submodule").at(path));
        view.gaps.extend(links);
        let members: Vec<(&String, &String, &Content)> = view
            .files
            .iter()
            .map(|(path, file)| (path, &file.mode, &file.content))
            .collect();
        let mut candidate = view.candidate;
        candidate.members = digest_of(&members);
        let mut snapshot = SourceSnapshot {
            candidate,
            files: view.files,
            gaps: view.gaps,
            moves: view.moves,
            read: Cell::new(0),
            reader: self,
            source: source.clone(),
            unlisted: BTreeSet::new(),
        };
        if snapshot.in_place() {
            snapshot.verify()?;
            snapshot.unlisted = snapshot.list();
            let extra = snapshot.unlisted.iter().filter(|path| scope.holds(path));
            snapshot.gaps.extend(extra.map(|path| {
                Gap::new(
                    GapCode::UnlistedInput,
                    "a source beside listed ones, not in the owner's manifest",
                )
                .at(path)
            }));
        }
        Ok(snapshot)
    }

    fn commit(
        &self,
        commit: &Oid,
        base: Option<&Oid>,
        target: Option<Target>,
    ) -> Result<View, Stop> {
        if let Some(base) = base {
            self.git.tree(base).map_err(|fault| source_gap(&fault))?;
        }
        let (tree, rows, faults) = match target {
            Some(target) => {
                let mut found = self
                    .guard
                    .collect_with(self.git, Request::committed(target))
                    .map_err(|error| Gap::new(GapCode::Source, error.to_string()))?;
                let Some(binding) = found.bindings.remove(target.as_str()) else {
                    return Err(stopped(
                        found
                            .gaps
                            .iter()
                            .map(|gap| inventory_gap(gap.code.as_str(), gap.path.as_deref())),
                    ));
                };
                if binding.commit != *commit {
                    return Err(Gap::new(
                        GapCode::CandidateMismatch,
                        format!("{} is at {}", target.as_str(), binding.commit.as_str()),
                    )
                    .into());
                }
                let rows = found
                    .inventories
                    .remove(commit)
                    .map(|inventory| inventory.rows)
                    .unwrap_or_default();
                let faults = found
                    .gaps
                    .into_iter()
                    .map(|gap| Fault {
                        code: gap.code,
                        path: gap.path,
                    })
                    .collect();
                (binding.tree, rows, faults)
            }
            None => {
                self.git.verify_main().map_err(|fault| source_gap(&fault))?;
                let (tree, inventory, faults) = self
                    .guard
                    .revision(self.git, commit, &mut BTreeMap::new())
                    .map_err(|faults| stopped(faults.iter().map(source_gap)))?;
                (tree, inventory.rows, faults)
            }
        };
        let blobs: BTreeMap<String, (Oid, u64)> = self
            .git
            .entries(commit)
            .map_err(|fault| source_gap(&fault))?
            .into_iter()
            .map(|entry| (entry.path, (entry.oid, entry.size)))
            .collect();
        let mut files = BTreeMap::new();
        for row in rows {
            let path = row.path.clone();
            // The same commit was listed a moment ago: both or neither.
            let Some((oid, size)) = blobs.get(&path).cloned() else {
                return Err(inventory_gap("READ_FAILED", Some(&path)).into());
            };
            files.insert(path, file(row, Content::Blob(oid), size, Area::Base));
        }
        Ok(View {
            candidate: Candidate {
                assurance: Assurance::Stable,
                base: base.cloned(),
                commit: Some(commit.clone()),
                fingerprint: None,
                kind: SourceKind::Commit,
                layers: BTreeMap::new(),
                limitation: None,
                members: digest_of(&()),
                repository: Repository::Os,
                target: None,
                tree: Some(tree),
            },
            files,
            // Links are listed by scope with those of every other source.
            gaps: faults
                .iter()
                .filter(|fault| fault.path.is_none())
                .map(source_gap)
                .collect(),
            moves: BTreeMap::new(),
        })
    }

    fn release(&self) -> Result<&'a Release, Stop> {
        self.release
            .ok_or_else(|| Gap::new(GapCode::ManifestMissing, "no release was bound").into())
    }

    /// The delivered files of the active release.
    fn released(&self) -> Result<View, Stop> {
        let release = self.release()?;
        let mut members = BTreeMap::new();
        for (path, digest) in release.files()? {
            let place = self.root.join(path.replace('/', "\\"));
            let size = std::fs::metadata(&place)
                .map_err(|error| Gap::new(GapCode::CandidateDrift, error.to_string()).at(&path))?
                .len();
            let member = Member {
                area: Area::Base,
                content: Content::Sha256(digest),
                mode: "100644".into(),
                size,
            };
            members.insert(path, member);
        }
        distinct(&members)?;
        let (files, gaps) = self.classified(members, false)?;
        Ok(View {
            candidate: Candidate {
                assurance: Assurance::Stable,
                base: None,
                commit: Some(release.commit.clone()),
                fingerprint: Some(release.tree.clone()),
                kind: SourceKind::Release,
                layers: BTreeMap::new(),
                limitation: Some(UNSEALED_MODES.into()),
                members: digest_of(&()),
                repository: Repository::Os,
                target: None,
                tree: None,
            },
            files,
            gaps,
            moves: BTreeMap::new(),
        })
    }

    /// The view an owner's manifest describes; `target` for a staged one.
    fn owned(&self, owned: &Owned, target: Option<&Oid>) -> Result<View, Stop> {
        let Manifest {
            files,
            changes,
            base,
            candidate,
            target: merged_into,
            ..
        } = self.manifest(owned, target.is_some())?;
        if base != owned.base || candidate != owned.candidate || merged_into.as_ref() != target {
            return Err(mismatch("base, candidate or target differs from the request").into());
        }
        self.at_base(&base)?;
        if let Some(target) = target {
            self.git.tree(target).map_err(|fault| source_gap(&fault))?;
        }
        let mut moves = BTreeMap::new();
        let members = match (files, changes) {
            (Some(files), None) => complete(files, target.is_some())?,
            (None, Some(changes)) if target.is_none() => {
                let entries = self
                    .git
                    .entries(&base)
                    .map_err(|fault| source_gap(&fault))?;
                let mut members: BTreeMap<String, Member> = entries
                    .into_iter()
                    .map(|entry| {
                        let member = Member {
                            area: Area::Base,
                            content: Content::Blob(entry.oid),
                            mode: entry.mode,
                            size: entry.size,
                        };
                        (entry.path, member)
                    })
                    .collect();
                apply(&mut members, changes, &mut moves)?;
                members
            }
            _ => return Err(invalid("a view is files, or (of a worktree) changes").into()),
        };
        let mut layers = BTreeMap::new();
        if target.is_none() && members.values().any(|member| member.area != Area::Base) {
            for member in members.values() {
                *layers.entry(member.area).or_default() += 1;
            }
        }
        let (files, gaps) = self.classified(members, target.is_some())?;
        let (assurance, limitation, kind) = match target {
            Some(_) => (Assurance::Stable, None, SourceKind::Staged),
            None => (
                Assurance::Provisional,
                Some(RESTORED_EDIT.to_string()),
                SourceKind::Worktree,
            ),
        };
        Ok(View {
            candidate: Candidate {
                assurance,
                base: Some(base),
                commit: None,
                fingerprint: Some(candidate),
                kind,
                layers,
                limitation,
                members: digest_of(&()),
                repository: Repository::Os,
                target: target.cloned(),
                tree: None,
            },
            files,
            gaps,
            moves,
        })
    }

    /// The manifest file of the trusted binding, once it is the one named.
    fn manifest(&self, owned: &Owned, staged: bool) -> Result<Manifest, Stop> {
        let bytes = self.manifest_bytes()?;
        if sha256(&bytes).as_ref() != Some(&owned.manifest) {
            return Err(mismatch("the manifest's digest differs from the request").into());
        }
        let Object(manifest) = serde_json::from_slice::<Object<Manifest>>(&bytes)
            .map_err(|error| invalid(&error.to_string()))?;
        if manifest.schema_version != 1 {
            return Err(invalid("schema_version must be 1").into());
        }
        let kind = if staged { "staged" } else { "worktree" };
        let root = root_path(&manifest.root).map(|(identity, _)| identity);
        if manifest.kind != kind
            || manifest.repository != Repository::Os
            || manifest.environment != self.installation.as_str()
            || root != Some(normalize(&self.root.to_string_lossy()))
        {
            return Err(
                mismatch("kind, repository, environment or root is not the bound one").into(),
            );
        }
        Ok(manifest)
    }

    pub fn manifest_bytes(&self) -> Result<Vec<u8>, Stop> {
        let Some(path) = self.manifest else {
            return Err(Gap::new(GapCode::ManifestMissing, "no manifest was bound").into());
        };
        let mut bytes = Vec::new();
        Handle::open(path)
            .and_then(|file| file.take(MAX_INPUT_BYTES + 1).read_to_end(&mut bytes))
            .map_err(|error| Gap::new(GapCode::ManifestMissing, error.to_string()))?;
        if bytes.len() as u64 > MAX_INPUT_BYTES {
            return Err(Gap::new(GapCode::Limit, "the manifest is larger than 8 MiB").into());
        }
        Ok(bytes)
    }

    /// The installation's `HEAD` is still the commit the view was taken on.
    fn at_base(&self, base: &Oid) -> Result<(), Stop> {
        self.git.verify_main().map_err(|fault| source_gap(&fault))?;
        let (head, _) = self
            .git
            .resolve_ref(Target::Environment(self.installation), Some(self.root))
            .map_err(|fault| source_gap(&fault))?;
        if head == *base {
            Ok(())
        } else {
            Err(mismatch(&format!("HEAD is {}, not the base", head.as_str())).into())
        }
    }

    /// Classify a whole view with the inventory's own rules.
    fn classified(
        &self,
        members: BTreeMap<String, Member>,
        staged: bool,
    ) -> Result<(BTreeMap<String, File>, Vec<Gap>), Stop> {
        let mut entries: Vec<Entry> = members
            .iter()
            .map(|(path, member)| Entry {
                path: path.clone(),
                blob: member.mode != "160000",
                mode: member.mode.clone(),
                oid: match &member.content {
                    Content::Blob(oid) => oid.clone(),
                    Content::Sha256(_) => null_id(),
                },
                size: member.size,
                header: None,
            })
            .collect();
        if staged {
            self.guard
                .probe(self.git, &mut entries, &mut BTreeMap::new())
                .map_err(|faults| stopped(faults.iter().map(source_gap)))?;
        } else {
            for entry in entries.iter_mut().filter(|e| classify::needs_header(e)) {
                let mut header = self.in_place(&entry.path, HEADER_BYTES as u64)?;
                header.truncate(HEADER_BYTES);
                entry.header = Some(header);
            }
        }
        let layout = classify::layout(&entries);
        let gaps = match layout {
            Some(_) => Vec::new(),
            None => vec![inventory_gap("LAYOUT", None)],
        };
        let files = entries
            .iter()
            .zip(members)
            .map(|(entry, (path, member))| {
                let row = classify::classify(entry, layout);
                (path, file(row, member.content, member.size, member.area))
            })
            .collect();
        Ok((files, gaps))
    }

    /// At most `limit` and one more bytes of the working file `path`, which
    /// must lie below the root itself, not behind a link.
    fn in_place(&self, path: &str, limit: u64) -> Result<Vec<u8>, Stop> {
        let drift = |why: String| Gap::new(GapCode::CandidateDrift, why).at(path);
        let target = self.root.join(path.replace('/', "\\"));
        if !inside(&physical(&target), &physical(self.root)) {
            return Err(drift("the path leads out of the root".into()).into());
        }
        let mut bytes = Vec::new();
        Handle::open(&target)
            .and_then(|file| file.take(limit + 1).read_to_end(&mut bytes))
            .map_err(|error| drift(error.to_string()))?;
        Ok(bytes)
    }
}

impl SourceSnapshot<'_> {
    fn in_place(&self) -> bool {
        matches!(
            self.candidate.kind,
            SourceKind::Release | SourceKind::Worktree
        )
    }

    /// The exact bytes of a file of the view.
    pub fn bytes(&self, path: &str) -> Result<Vec<u8>, Stop> {
        let file = &self.files[path];
        let limit = self.reader.guard.context.limits.bytes;
        let bytes = if self.in_place() {
            let bytes = self.reader.in_place(path, limit)?;
            if bytes.len() as u64 > limit {
                return Err(Gap::new(GapCode::Limit, "larger than 8 MiB")
                    .at(path)
                    .into());
            }
            if !proves(&bytes, file) {
                return Err(
                    Gap::new(GapCode::CandidateDrift, "not the bytes of the manifest")
                        .at(path)
                        .into(),
                );
            }
            bytes
        } else {
            let Content::Blob(oid) = &file.content else {
                return Err(invalid("a stable view has blob ids").at(path).into());
            };
            self.reader
                .git
                .read_blob(oid, file.size)
                .map_err(|code| inventory_gap(code.as_str(), Some(path)))?
        };
        self.read.set(self.read.get() + bytes.len() as u64);
        Ok(bytes)
    }

    /// The exact bytes of `paths`, committed ones in few Git processes.
    /// `alive` is asked before each.
    pub fn read_all<'p>(
        &self,
        paths: impl IntoIterator<Item = &'p str>,
        alive: &dyn Fn() -> Result<(), Stop>,
    ) -> Result<BTreeMap<String, Vec<u8>>, Stop> {
        let mut found = BTreeMap::new();
        let mut wanted = Vec::new();
        for path in paths {
            let file = &self.files[path];
            match &file.content {
                Content::Blob(oid) if !self.in_place() => {
                    wanted.push((path, (oid.clone(), file.size)));
                }
                _ => {
                    alive()?;
                    found.insert(path.to_string(), self.bytes(path)?);
                }
            }
        }
        let (paths, blobs): (Vec<&str>, Vec<(Oid, u64)>) = wanted.into_iter().unzip();
        let mut done = 0;
        while done < blobs.len() {
            alive()?;
            let read = (self.reader.git.read_blobs(&blobs[done..]))
                .map_err(|(at, code)| inventory_gap(code.as_str(), Some(paths[done + at])))?;
            for bytes in read {
                self.read.set(self.read.get() + bytes.len() as u64);
                found.insert(paths[done].to_string(), bytes);
                done += 1;
            }
        }
        Ok(found)
    }

    /// Whether the file at `path` has the content `known`. Different kinds of
    /// identity are compared by the bytes.
    pub fn same_content(&self, path: &str, known: &Content) -> Result<bool, Stop> {
        let own = &self.files[path].content;
        match (own, known) {
            (Content::Blob(_), Content::Sha256(digest)) => {
                Ok(sha256(&self.bytes(path)?).as_ref() == Some(digest))
            }
            (Content::Sha256(_), Content::Blob(oid)) => {
                Ok(blob_id(&self.bytes(path)?).as_ref() == Some(oid))
            }
            _ => Ok(own == known),
        }
    }

    /// Compare every working file a result can depend on with its identity.
    fn verify(&self) -> Result<(), Stop> {
        let bound = self
            .files
            .iter()
            .filter(|(path, file)| file.language().is_some() || is_lookup(path) || steers(path));
        for (path, _) in bound {
            self.bytes(path)?;
        }
        Ok(())
    }

    /// Sources that lie beside listed ones and are not in the view.
    fn list(&self) -> BTreeSet<String> {
        let known: BTreeSet<String> = self.files.keys().map(|path| path.to_lowercase()).collect();
        let directories: BTreeSet<&str> = self
            .files
            .iter()
            .filter(|(_, file)| file.language().is_some())
            .map(|(path, _)| path.rsplit_once('/').map_or("", |(directory, _)| directory))
            .collect();
        let mut found = BTreeSet::new();
        for directory in directories {
            let place = self.reader.root.join(directory.replace('/', "\\"));
            // A directory that is gone has lost its files: `verify` says so.
            for entry in std::fs::read_dir(place).into_iter().flatten().flatten() {
                let name = entry.file_name().to_string_lossy().into_owned();
                let path = if directory.is_empty() {
                    name
                } else {
                    format!("{directory}/{name}")
                };
                if !known.contains(&path.to_lowercase())
                    && entry.file_type().is_ok_and(|kind| kind.is_file())
                    && named(&path).is_some()
                {
                    found.insert(path);
                }
            }
        }
        found
    }

    /// The binding still holds: the reference, the manifest and, read in
    /// place, every byte and the membership.
    pub fn recheck(&self) -> Result<(), Stop> {
        let drift = |why: &str| Stop::from(Gap::new(GapCode::CandidateDrift, why));
        let (manifest, base) = match &self.source {
            Source::Commit { target: None, .. } => return Ok(()),
            Source::Commit {
                commit,
                target: Some(target),
                ..
            } => {
                let roots = self
                    .reader
                    .guard
                    .environments(&Request::committed(*target))
                    .map_err(|error| drift(&error.to_string()))?;
                let root = roots
                    .iter()
                    .find(|(key, _)| Target::Environment(*key) == *target)
                    .map(|(_, root)| root.as_path());
                let (now, _) = self
                    .reader
                    .git
                    .resolve_ref(*target, root)
                    .map_err(|_| drift("the target can no longer be read"))?;
                return if now == *commit {
                    Ok(())
                } else {
                    Err(drift("the target moved"))
                };
            }
            Source::Release(sealed) => (&sealed.manifest, None),
            Source::Worktree(owned) | Source::Staged { owned, .. } => {
                (&owned.manifest, Some(&owned.base))
            }
        };
        let bytes = self.reader.manifest_bytes()?;
        if sha256(&bytes).as_ref() != Some(manifest) {
            return Err(drift("the manifest changed"));
        }
        match base {
            Some(base) => self.reader.at_base(base).map_err(|_| drift("HEAD moved"))?,
            None => {
                self.reader.release()?.files()?;
            }
        }
        if self.in_place() {
            self.verify()?;
            if self.list() != self.unlisted {
                return Err(drift("a source appeared or disappeared"));
            }
            // Last, so that every byte above was read under one pointer.
            if let Some(release) = self.reader.release {
                release.still_active()?;
            }
        }
        Ok(())
    }
}

/// Whether `bytes` are the working form of `file`: its exact bytes, or, where
/// the owner lists no working change, its content with converted line ends.
fn proves(bytes: &[u8], file: &File) -> bool {
    let is = |bytes: &[u8]| match &file.content {
        Content::Blob(oid) => blob_id(bytes).as_ref() == Some(oid),
        Content::Sha256(digest) => sha256(bytes).as_ref() == Some(digest),
    };
    if is(bytes) {
        return bytes.len() as u64 == file.size;
    }
    let mut unix = Vec::with_capacity(bytes.len());
    for (at, byte) in bytes.iter().enumerate() {
        if *byte != b'\r' || bytes.get(at + 1) != Some(&b'\n') {
            unix.push(*byte);
        }
    }
    let converted = matches!(
        (file.area, &file.content),
        (Area::Base, Content::Blob(_)) | (Area::Index, _)
    ) && unix.len() < bytes.len();
    converted && is(&unix) && unix.len() as u64 == file.size
}

/// The analyzable language the name alone gives `path`.
fn named(path: &str) -> Option<Label> {
    let entry = Entry {
        path: path.into(),
        mode: "100644".into(),
        blob: true,
        oid: null_id(),
        size: 1,
        header: None,
    };
    let label = classify::classify(&entry, None).label;
    label.filter(|label| analyzable(*label))
}

fn null_id() -> Oid {
    Oid::parse(&"0".repeat(40)).expect("forty digits")
}

fn file(row: Row, content: Content, size: u64, area: Area) -> File {
    // The inventory excludes an empty file as a placeholder. To a lookup an
    // empty module is a module: it can be imported, and it can hide another.
    let empty = size == 0 && row.class == Class::Excluded && row.mode.starts_with("100");
    let (class, label) = match named(&row.path).filter(|_| empty) {
        Some(language) => (Class::Language, Some(language)),
        None => (row.class, row.label),
    };
    File {
        area,
        class,
        content,
        domain: row.domain,
        label,
        mode: row.mode,
        size,
    }
}

fn inventory_gap(code: &str, path: Option<&str>) -> Gap {
    let gap = Gap::new(GapCode::Source, code);
    match path {
        Some(path) => gap.at(path),
        None => gap,
    }
}

pub(super) fn source_gap(fault: &Fault) -> Gap {
    inventory_gap(fault.code.as_str(), fault.path.as_deref())
}

fn stopped(gaps: impl Iterator<Item = Gap>) -> Stop {
    Stop {
        status: super::contract::Status::Failed,
        gaps: gaps.collect(),
    }
}

fn invalid(why: &str) -> Gap {
    Gap::new(GapCode::ManifestInvalid, why)
}

fn mismatch(why: &str) -> Gap {
    Gap::new(GapCode::ManifestMismatch, why)
}

struct View {
    candidate: Candidate,
    files: BTreeMap<String, File>,
    gaps: Vec<Gap>,
    moves: BTreeMap<String, String>,
}

/// One path of an owner's view.
struct Member {
    area: Area,
    content: Content,
    mode: String,
    size: u64,
}

/// The closed v1 owner manifest: `files` is the whole view, `changes` what
/// differs from `base`.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema_version: u32,
    kind: String,
    repository: Repository,
    environment: String,
    root: String,
    base: Oid,
    candidate: Digest,
    #[serde(default)]
    target: Option<Oid>,
    #[serde(default)]
    files: Option<Vec<Object<Listed>>>,
    #[serde(default)]
    changes: Option<Vec<Object<Changed>>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Listed {
    path: String,
    mode: String,
    content: Content,
    size: u64,
    /// The index stage; required of a staged view, where only 0 is resolved.
    #[serde(default)]
    stage: Option<u8>,
    /// The layer of a worktree view.
    #[serde(default)]
    area: Option<Area>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Changed {
    area: Area,
    kind: ChangedKind,
    path: String,
    #[serde(default)]
    old_path: Option<String>,
    #[serde(default)]
    mode: Option<String>,
    #[serde(default)]
    content: Option<Content>,
    #[serde(default)]
    size: Option<u64>,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum ChangedKind {
    Added,
    Deleted,
    Modified,
    Renamed,
}

fn member(
    path: &str,
    area: Area,
    content: Content,
    mode: String,
    size: u64,
) -> Result<Member, Stop> {
    if !matches!(mode.as_str(), "100644" | "100755" | "120000" | "160000") {
        return Err(invalid("an unknown mode").at(path).into());
    }
    Ok(Member {
        area,
        content,
        mode,
        size,
    })
}

/// The members of a complete view.
fn complete(files: Vec<Object<Listed>>, staged: bool) -> Result<BTreeMap<String, Member>, Stop> {
    let mut members = BTreeMap::new();
    for Object(listed) in files {
        let path = listed.path;
        if staged {
            if listed.stage != Some(0) {
                return Err(invalid("not at stage 0: the merge is unresolved")
                    .at(&path)
                    .into());
            }
            if listed.area.is_some() || matches!(listed.content, Content::Sha256(_)) {
                return Err(invalid("a staged file has a blob id and no area")
                    .at(&path)
                    .into());
            }
        } else if listed.stage.is_some() {
            return Err(invalid("only a staged view has stages").at(&path).into());
        }
        let area = listed.area.unwrap_or(Area::Base);
        let member = member(&path, area, listed.content, listed.mode, listed.size)?;
        if members.insert(path.clone(), member).is_some() {
            return Err(invalid("a repeated path").at(&path).into());
        }
    }
    distinct(&members)?;
    Ok(members)
}

/// Lay the owner's changes over the base: the index first, then the working
/// files. Each must fit what it is applied to.
fn apply(
    members: &mut BTreeMap<String, Member>,
    changes: Vec<Object<Changed>>,
    moves: &mut BTreeMap<String, String>,
) -> Result<(), Stop> {
    let mut changes: Vec<Changed> = changes.into_iter().map(|Object(change)| change).collect();
    let layer = |change: &Changed| change.area != Area::Index;
    // Within a layer what is taken away goes first, so that a path can be
    // freed and taken in one step.
    changes.sort_by(|a, b| {
        (layer(a), a.kind != ChangedKind::Deleted, &a.path).cmp(&(
            layer(b),
            b.kind != ChangedKind::Deleted,
            &b.path,
        ))
    });
    let repeated = changes
        .windows(2)
        .any(|pair| (pair[0].area, &pair[0].path) == (pair[1].area, &pair[1].path));
    if repeated {
        return Err(invalid("two changes of one path in one area").into());
    }
    for working in [false, true] {
        let earlier = moves.clone();
        let renamed =
            |change: &&Changed| layer(change) == working && change.kind == ChangedKind::Renamed;
        for change in changes.iter().filter(renamed) {
            let old = change.old_path.as_deref().unwrap_or_default();
            if members.remove(old).is_none() {
                return Err(conflict(&change.path));
            }
            // A move of a moved file starts where the first one did.
            let origin = earlier
                .iter()
                .find(|(_, new)| *new == old)
                .map_or(old, |(first, _)| first)
                .to_string();
            moves.insert(origin, change.path.clone());
        }
        for change in changes.iter().filter(|change| layer(change) == working) {
            let path = &change.path;
            let known = members.contains_key(path);
            let fits = change.area != Area::Base
                && (change.area != Area::Untracked || change.kind == ChangedKind::Added)
                && change.old_path.is_some() == (change.kind == ChangedKind::Renamed)
                && match change.kind {
                    ChangedKind::Added | ChangedKind::Renamed => !known,
                    ChangedKind::Deleted | ChangedKind::Modified => known,
                };
            if !fits {
                return Err(conflict(path));
            }
            if change.kind == ChangedKind::Deleted {
                if change.mode.is_some() || change.content.is_some() || change.size.is_some() {
                    return Err(invalid("a deleted file has no content").at(path).into());
                }
                members.remove(path);
                continue;
            }
            let (Some(mode), Some(content), Some(size)) =
                (&change.mode, &change.content, change.size)
            else {
                return Err(invalid("a present file has mode, content and size")
                    .at(path)
                    .into());
            };
            let member = member(path, change.area, content.clone(), mode.clone(), size)?;
            members.insert(path.clone(), member);
        }
    }
    distinct(members)
}

fn conflict(path: &str) -> Stop {
    invalid("the change does not fit the view it is applied to")
        .at(path)
        .into()
}

/// Every path stays below the root, and no two are one on Windows.
fn distinct(members: &BTreeMap<String, Member>) -> Result<(), Stop> {
    let mut seen = BTreeSet::new();
    for path in members.keys() {
        if !contained(path) {
            return Err(invalid("not a relative path below the root")
                .at(path)
                .into());
        }
        if !seen.insert(path.to_lowercase()) {
            return Err(invalid("two paths that are one on Windows").at(path).into());
        }
    }
    Ok(())
}
