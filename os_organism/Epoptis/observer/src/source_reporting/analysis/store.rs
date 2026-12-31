//! `StructuralStore`: the current structural facts of one installation
//! (BL-207 AP-3 §6.4).
//!
//! `structure/current.json` is one closed, versioned envelope: a payload and
//! the SHA-256 of the payload's bytes. The document has exactly one valid
//! spelling, compact JSON of the types here, so a reader accepts a file only
//! when it is byte for byte what this build writes for the same content. The
//! checksum finds corruption; whether the facts are fresh is decided by their
//! bindings, not here.
//!
//! One writer: [`Writer`] holds the [`InstanceLock`] of the `structure`
//! directory, a different mutex from the running Observer's. Readers take no
//! lock and see one whole committed document; they never create, repair or
//! clean anything. The operational `state::Store` is not involved.

use std::collections::{BTreeMap, BTreeSet};
use std::io::{self, BufReader, Read};
use std::os::windows::fs::MetadataExt as _;
use std::path::{Path, PathBuf};

use serde::de::{Deserializer as _, IgnoredAny, MapAccess, Visitor};
use serde::{Deserialize, Serialize};
use serde_json::{Number, Value};

use super::contexts::namespace;
use super::contract::{
    Assurance, Binding, Block, Coverage, Depth, Gap, GapCode, Key, Recovery, SCHEMA_VERSION, Scope,
    Stop, digest_of,
};
use crate::source_reporting::contract::{Digest, Repository};
use crate::source_reporting::evidence::sha256;
use crate::state::lock::{InstanceLock, LockError};
use crate::state::{remove_leftovers, stage};

pub const STRUCTURE_DIR: &str = "structure";
pub const CURRENT_FILE: &str = "current.json";
/// The largest document that is read or written.
const MAX_BYTES: u64 = 256 << 20;
const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x400;

/// Whose facts a store holds.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Installation {
    pub environment: String,
    /// The lane key of `Invoke-Observer.ps1`.
    pub key: String,
    pub repository: Repository,
}

impl Installation {
    /// First 12 hex digits of the SHA-256 of the lowercase lane root.
    pub(super) fn lane_key(normalized_root: &str) -> Option<String> {
        let digest = sha256(normalized_root.as_bytes())?;
        Some(digest.as_str().strip_prefix("sha256:")?[..12].to_string())
    }
}

/// A block and the binding (by digest) it was last verified against.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Stored {
    pub binding: Digest,
    pub block: Block,
}

/// One analyzed scope.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Analyzed {
    pub scope: Scope,
    pub profiles: Vec<String>,
    pub depth: Depth,
    pub binding: Digest,
    pub coverage: Coverage,
    pub gaps: Vec<Gap>,
    /// None once a later, overlapping scope replaced some of its facts: the
    /// scope stays a reference for comparison, and is no base for a delta.
    pub result_id: Option<Digest>,
}

impl Analyzed {
    pub(super) fn answers(&self, scope: &Scope, profiles: &[String], depth: Depth) -> bool {
        self.scope == *scope && self.profiles == profiles && self.depth == depth
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Payload {
    /// By their digests; only those in use.
    pub bindings: BTreeMap<String, Binding>,
    /// Sorted by path, context and profile.
    pub blocks: Vec<Stored>,
    pub installation: Installation,
    /// Sorted by scope, profiles and depth.
    pub scopes: Vec<Analyzed>,
}

#[derive(Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Envelope {
    payload: Payload,
    schema_version: u32,
    sha256: Digest,
}

/// The identity of a result: its candidate and context binding, its blocks,
/// its coverage and its gaps. Nothing of the invocation.
pub(super) fn result_id<'a>(record: &Analyzed, blocks: impl Iterator<Item = &'a Block>) -> Digest {
    let blocks: Vec<Digest> = blocks.map(digest_of).collect();
    digest_of(&(
        &record.binding,
        &blocks,
        &record.coverage,
        &record.gaps,
        &record.scope,
        &record.profiles,
        record.depth,
    ))
}

impl Payload {
    pub(super) fn empty(installation: Installation) -> Self {
        Self {
            bindings: BTreeMap::new(),
            blocks: Vec::new(),
            installation,
            scopes: Vec::new(),
        }
    }

    /// Why its facts are no reference at `depth`, if they are none. An
    /// installation holds one depth; an older build could mix them.
    pub(super) fn other_depth(&self, depth: Depth) -> Option<String> {
        let known: BTreeSet<Depth> = self.scopes.iter().map(|known| known.depth).collect();
        let others = known.iter().any(|known| *known != depth);
        let named: Vec<String> = known.iter().map(|known| format!("{known:?}")).collect();
        others.then(|| format!("analyzed at depth {}, not {depth:?}", named.join(" and ")))
    }

    /// Whether publishing `scope` with `profiles` at `depth` leaves facts of
    /// that depth alone and loses no deeper one: all that is stored has it, or
    /// nothing is deeper and every stored scope is replaced.
    pub(super) fn settles(&self, scope: &Scope, profiles: &[String], depth: Depth) -> bool {
        let replaced = |known: &Analyzed| {
            scope.covers(&known.scope) && known.profiles.iter().all(|own| profiles.contains(own))
        };
        self.other_depth(depth).is_none()
            || (self.scopes.iter()).all(|known| known.depth <= depth && replaced(known))
    }

    /// How many of `blocks` have no facts although the stored ones have some.
    pub(super) fn lost(&self, blocks: &[Block]) -> usize {
        let analyzed: BTreeSet<Key> = (self.blocks.iter())
            .filter(|stored| stored.block.depth.is_some())
            .map(|stored| stored.block.key())
            .collect();
        (blocks.iter())
            .filter(|block| block.depth.is_none() && analyzed.contains(&block.key()))
            .count()
    }

    pub(super) fn within<'a>(
        &'a self,
        scope: &'a Scope,
        profiles: &'a [String],
    ) -> impl Iterator<Item = &'a Stored> {
        self.blocks.iter().filter(move |stored| {
            scope.holds(&stored.block.path) && profiles.contains(&stored.block.profile)
        })
    }

    /// The payload once `record` with its `blocks` is the last word on its
    /// scope. Facts outside keep the binding they were verified against.
    pub(super) fn advanced(&self, record: Analyzed, binding: Binding, blocks: &[Block]) -> Self {
        let inside = |block: &Block| {
            record.scope.holds(&block.path) && record.profiles.contains(&block.profile)
        };
        let mut next = self.clone();
        next.blocks.retain(|stored| !inside(&stored.block));
        next.blocks.extend(blocks.iter().map(|block| Stored {
            binding: record.binding.clone(),
            block: block.clone(),
        }));
        next.blocks.sort_by_cached_key(|stored| stored.block.key());
        next.bindings
            .insert(record.binding.as_str().to_string(), binding);
        next.scopes.retain(|known| {
            !(record.scope.covers(&known.scope)
                && known
                    .profiles
                    .iter()
                    .all(|profile| record.profiles.contains(profile)))
        });
        next.scopes.push(record);
        next.scopes.sort_by(|a, b| {
            (&a.scope, &a.profiles, a.depth).cmp(&(&b.scope, &b.profiles, b.depth))
        });
        let scopes = std::mem::take(&mut next.scopes);
        next.scopes = scopes
            .into_iter()
            .map(|mut known| {
                if known.result_id.is_some() && !next.reproduces(&known) {
                    known.result_id = None;
                }
                known
            })
            .collect();
        let used: BTreeSet<&str> = (next.blocks.iter().map(|stored| stored.binding.as_str()))
            .chain(next.scopes.iter().map(|known| known.binding.as_str()))
            .collect();
        let used: BTreeSet<String> = used.into_iter().map(str::to_string).collect();
        next.bindings.retain(|digest, _| used.contains(digest));
        next
    }

    /// Whether the blocks held now are still the result `record` names.
    fn reproduces(&self, record: &Analyzed) -> bool {
        let held = || self.within(&record.scope, &record.profiles);
        held().all(|stored| stored.binding == record.binding)
            && record.result_id.as_ref()
                == Some(&result_id(record, held().map(|stored| &stored.block)))
    }

    /// Everything about the payload its checksum cannot say.
    fn check(&self) -> Result<(), &'static str> {
        let holds = |condition: bool, why: &'static str| if condition { Ok(()) } else { Err(why) };
        for (digest, binding) in &self.bindings {
            holds(
                digest_of(binding).as_str() == digest,
                "a binding is not its digest",
            )?;
            holds(
                binding.candidate.repository == self.installation.repository,
                "a binding of another repository",
            )?;
        }
        let keys: Vec<Key> = self
            .blocks
            .iter()
            .map(|stored| stored.block.key())
            .collect();
        holds(
            keys.windows(2).all(|pair| pair[0] < pair[1]),
            "blocks are repeated or unsorted",
        )?;
        for Stored { binding, block } in &self.blocks {
            let context = self
                .bindings
                .get(binding.as_str())
                .and_then(|binding| binding.contexts.get(&block.context));
            holds(context.is_some(), "a block without its binding or context")?;
            check_facts(block)?;
        }
        let order = |a: &Analyzed, b: &Analyzed| {
            (&a.scope, &a.profiles, a.depth) < (&b.scope, &b.profiles, b.depth)
        };
        holds(
            self.scopes.windows(2).all(|pair| order(&pair[0], &pair[1])),
            "scopes are repeated or unsorted",
        )?;
        for record in &self.scopes {
            holds(
                record.scope.clone().normal().as_ref() == Some(&record.scope),
                "an unacceptable scope",
            )?;
            holds(
                self.bindings.contains_key(record.binding.as_str()),
                "a scope without its binding",
            )?;
            holds(
                record.result_id.is_none() || self.reproduces(record),
                "a result id its facts do not give",
            )?;
            let counted = record
                .coverage
                .contexts
                .iter()
                .all(|context| context.analyzed <= context.files);
            holds(counted, "impossible coverage")?;
        }
        Ok(())
    }
}

/// The references inside one block: nodes of this file, links that start at
/// one of them, evidence that exists.
pub(super) fn check_facts(block: &Block) -> Result<(), &'static str> {
    let facts = &block.facts;
    let file = node_key(&block.path);
    let own = |key: &str| {
        key.strip_prefix(file.as_str())
            .is_some_and(|rest| rest.is_empty() || rest.starts_with('#'))
    };
    if !facts.nodes.iter().any(|node| node.key == file) {
        return Err("a block without its file node");
    }
    if !facts.nodes.windows(2).all(|pair| pair[0].key < pair[1].key)
        || !facts.nodes.iter().all(|node| own(&node.key))
    {
        return Err("a node is repeated, unsorted or of another file");
    }
    for edge in &facts.edges {
        let target = node_key(&edge.target_path);
        let at_target = edge
            .target
            .strip_prefix(target.as_str())
            .is_some_and(|rest| rest.is_empty() || rest.starts_with('#'));
        if !facts.nodes.iter().any(|node| node.key == edge.source) || !at_target {
            return Err("a link without its ends");
        }
        let known = |at: &u32| (*at as usize) < facts.evidence.len();
        if edge.evidence.is_empty()
            || !edge.evidence.iter().all(known)
            || !edge.evidence.windows(2).all(|pair| pair[0] < pair[1])
        {
            return Err("a link without its evidence");
        }
    }
    let sorted = facts.edges.windows(2).all(|pair| pair[0] < pair[1])
        && facts.evidence.windows(2).all(|pair| pair[0] < pair[1])
        && facts.gaps.windows(2).all(|pair| pair[0] < pair[1]);
    if !sorted {
        return Err("facts are repeated or unsorted");
    }
    let of_file = |gap: &Gap| gap.path.as_deref() == Some(block.path.as_str());
    if !facts.gaps.iter().all(of_file) {
        return Err("a gap of another file");
    }
    Ok(())
}

/// The key of the file node of `path`.
pub fn node_key(path: &str) -> String {
    format!("Os:{path}")
}

/// One committed document and its direct lookups.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Current {
    pub payload: Payload,
    /// (namespace, path) → the files with a link to it. A link never leaves
    /// its namespace, so neither does its reverse.
    consumers: BTreeMap<(String, String), BTreeSet<String>>,
}

impl Current {
    pub(super) fn of(payload: Payload) -> Self {
        let mut consumers: BTreeMap<_, BTreeSet<String>> = BTreeMap::new();
        for Stored { block, .. } in &payload.blocks {
            for edge in &block.facts.edges {
                consumers
                    .entry((namespace(&block.context).into(), edge.target_path.clone()))
                    .or_default()
                    .insert(block.path.clone());
            }
        }
        Self { payload, consumers }
    }

    /// The files with a link to a target in `path`, derived from the forward
    /// links of every context that shares `context`'s files.
    pub fn consumers(&self, context: &str, path: &str) -> impl Iterator<Item = &str> {
        self.consumers
            .get(&(namespace(context).into(), path.into()))
            .into_iter()
            .flatten()
            .map(String::as_str)
    }

    /// The files `path` links to in `context`.
    pub fn providers(&self, context: &str, path: &str) -> BTreeSet<&str> {
        let first = self
            .payload
            .blocks
            .partition_point(|stored| stored.block.path.as_str() < path);
        self.payload.blocks[first..]
            .iter()
            .take_while(|stored| stored.block.path == path)
            .filter(|stored| stored.block.context == context)
            .flat_map(|stored| &stored.block.facts.edges)
            .map(|edge| edge.target_path.as_str())
            .collect()
    }

    /// The assurance a stored block was verified with.
    pub(super) fn binding(&self, stored: &Stored) -> &Binding {
        &self.payload.bindings[stored.binding.as_str()]
    }

    pub(super) fn assurance(&self, stored: &Stored) -> Assurance {
        self.binding(stored).candidate.assurance
    }
}

/// What a read found.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Loaded {
    Absent,
    Valid(Box<Current>),
    /// Not usable, and why.
    Rejected(Rejection, String),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Rejection {
    Damaged,
    /// Whole, and of another installation.
    Foreign,
    /// Of an older schema version.
    Incompatible,
    /// Of a later schema version, whatever else it holds: a later build's
    /// facts, which this one can neither read nor replace.
    Newer,
}

/// The document of `installation` in the `structure` directory `dir`, with
/// the bytes it was read from. Only a failed read is an error.
pub fn read(dir: &Path, installation: &Installation) -> io::Result<(Loaded, Option<Vec<u8>>)> {
    let Some(file) = open(dir)? else {
        return Ok((Loaded::Absent, None));
    };
    let (loaded, bytes) = load(file, MAX_BYTES, installation)?;
    Ok((loaded, Some(bytes)))
}

fn open(dir: &Path) -> io::Result<Option<std::fs::File>> {
    match std::fs::File::open(dir.join(CURRENT_FILE)) {
        Ok(file) => Ok(Some(file)),
        Err(error) if error.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(error) => Err(error),
    }
}

/// The first bytes of a document, one more than `most` when it is larger.
fn head(source: &mut impl Read, most: u64) -> io::Result<Vec<u8>> {
    let mut bytes = Vec::new();
    source.take(most + 1).read_to_end(&mut bytes)?;
    Ok(bytes)
}

pub(super) fn load(
    mut source: impl Read,
    most: u64,
    installation: &Installation,
) -> io::Result<(Loaded, Vec<u8>)> {
    let bytes = head(&mut source, most)?;
    let loaded = if bytes.len() as u64 <= most {
        decode(&bytes, installation)
    } else {
        // Too large to take in, and still perhaps a later build's.
        match later_version(bytes.as_slice().chain(source))? {
            Some(version) => newer(&version),
            None => Loaded::Rejected(Rejection::Damaged, "larger than 256 MiB".into()),
        }
    };
    Ok((loaded, bytes))
}

/// The schema version a document states when it is later than this build's.
/// Only that field counts: the rest may be of any shape, and may end or break
/// off after it. Only a failed read is an error.
fn later_version(source: impl Read) -> io::Result<Option<Number>> {
    struct Stated<'a>(&'a mut Option<Number>);
    impl<'de> Visitor<'de> for Stated<'_> {
        type Value = ();
        fn expecting(&self, to: &mut std::fmt::Formatter) -> std::fmt::Result {
            to.write_str("an object")
        }
        fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<(), A::Error> {
            while let Some(name) = map.next_key::<String>()? {
                if name != "schema_version" {
                    map.next_value::<IgnoredAny>()?;
                } else if let Value::Number(version) = map.next_value()?
                    && (version.as_f64()).is_some_and(|stated| stated > f64::from(SCHEMA_VERSION))
                {
                    *self.0 = Some(version);
                }
            }
            Ok(())
        }
    }
    let mut later = None;
    let mut document = serde_json::Deserializer::from_reader(BufReader::new(source));
    match document.deserialize_map(Stated(&mut later)) {
        Err(error) if error.is_io() && later.is_none() => Err(error.into()),
        _ => Ok(later),
    }
}

pub(super) fn encode(payload: &Payload) -> Vec<u8> {
    let sha256 = digest_of(payload);
    let envelope = Envelope {
        payload: payload.clone(),
        schema_version: SCHEMA_VERSION,
        sha256,
    };
    serde_json::to_vec(&envelope).expect("string keys and plain values")
}

pub(super) fn decode(bytes: &[u8], installation: &Installation) -> Loaded {
    #[derive(Deserialize)]
    struct Version {
        schema_version: u32,
    }
    let damaged = |why: &str| Loaded::Rejected(Rejection::Damaged, why.into());
    let envelope: Envelope = match serde_json::from_slice(bytes) {
        Ok(envelope) => envelope,
        Err(error) => {
            // Another version has other fields: ask for the version alone.
            if let Ok(Some(version)) = later_version(bytes) {
                return newer(&version);
            }
            return match serde_json::from_slice::<Version>(bytes) {
                Ok(Version { schema_version }) if schema_version < SCHEMA_VERSION => {
                    incompatible(schema_version)
                }
                _ => damaged(&error.to_string()),
            };
        }
    };
    if envelope.schema_version > SCHEMA_VERSION {
        return newer(&envelope.schema_version.into());
    }
    if envelope.schema_version < SCHEMA_VERSION {
        return incompatible(envelope.schema_version);
    }
    if digest_of(&envelope.payload) != envelope.sha256 {
        return damaged("the checksum differs");
    }
    if encode(&envelope.payload) != bytes {
        return damaged("not the one spelling of its content");
    }
    if envelope.payload.installation != *installation {
        let found = &envelope.payload.installation;
        return Loaded::Rejected(
            Rejection::Foreign,
            format!("belongs to {} {}", found.environment, found.key),
        );
    }
    match envelope.payload.check() {
        Ok(()) => Loaded::Valid(Box::new(Current::of(envelope.payload))),
        Err(why) => damaged(why),
    }
}

fn incompatible(version: u32) -> Loaded {
    Loaded::Rejected(
        Rejection::Incompatible,
        format!("schema_version {version}, not {SCHEMA_VERSION}"),
    )
}

fn newer(version: &Number) -> Loaded {
    Loaded::Rejected(
        Rejection::Newer,
        format!(
            "schema_version {version} is later than {SCHEMA_VERSION}: a newer Observer wrote it, and this one leaves it"
        ),
    )
}

fn failed(what: &str, why: impl std::fmt::Display) -> Stop {
    Gap::new(GapCode::StoreFailed, format!("{what}: {why}")).into()
}

/// The one writer of an installation's store, for as long as it lives.
pub(super) struct Writer {
    dir: PathBuf,
    pub recovery: Recovery,
    _lock: InstanceLock,
}

impl Writer {
    /// Create `dir` when missing, take its lock and remove what a killed
    /// writer left. A held lock is `BUSY`, at once, and touches nothing.
    pub fn open(dir: &Path) -> Result<Self, Stop> {
        std::fs::create_dir_all(dir).map_err(|error| failed("create", error))?;
        let lock = InstanceLock::acquire(dir).map_err(|error| match error {
            LockError::Held { .. } => Gap::new(
                GapCode::Busy,
                "another process publishes for this installation",
            )
            .into(),
            LockError::Io { error, .. } => failed("lock", error),
        })?;
        let owned = |name: &str, entry: &std::fs::DirEntry| {
            let reparse = |found: std::fs::Metadata| {
                found.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
            };
            is_leftover(name) && entry.metadata().is_ok_and(|found| !reparse(found))
        };
        let recovery = match remove_leftovers(dir, owned) {
            Ok(removed) => Recovery {
                failure: None,
                removed,
            },
            Err(error) => Recovery {
                failure: Some(error.to_string()),
                removed: Vec::new(),
            },
        };
        Ok(Self {
            dir: dir.to_path_buf(),
            recovery,
            _lock: lock,
        })
    }

    /// Replace the document whose bytes were `base` by `payload`. `ready` is
    /// asked last, when the new document is on disk and found whole; until
    /// the replacement itself every refusal leaves the old one untouched.
    pub fn publish(
        &self,
        base: Option<&[u8]>,
        payload: &Payload,
        ready: impl FnOnce() -> Result<(), Stop>,
    ) -> Result<(), Stop> {
        let bytes = encode(payload);
        if bytes.len() as u64 > MAX_BYTES {
            return Err(Gap::new(GapCode::Limit, "the store would exceed 256 MiB").into());
        }
        let staged = stage(&self.dir, CURRENT_FILE, &bytes, "structure")
            .map_err(|(step, error)| failed(step, error))?;
        let found = std::fs::read(staged.path()).map_err(|error| failed("verify", error))?;
        match decode(&found, &payload.installation) {
            Loaded::Valid(current) if current.payload == *payload => {}
            Loaded::Rejected(_, why) => return Err(failed("verify", why)),
            _ => return Err(failed("verify", "another document")),
        }
        ready()?;
        let now = open(&self.dir)
            .and_then(|file| file.map(|mut file| head(&mut file, MAX_BYTES)).transpose())
            .map_err(|error| failed("base", error))?;
        if now.as_deref() != base {
            return Err(failed("base", "the document changed under the lock"));
        }
        staged
            .commit(&self.dir.join(CURRENT_FILE))
            .map_err(|(step, error)| failed(step, error))
    }
}

/// `.current.json.<pid>.<nanos>.tmp`, both numbers.
fn is_leftover(name: &str) -> bool {
    let number = |text: &str| !text.is_empty() && text.bytes().all(|b| b.is_ascii_digit());
    name.strip_prefix(".current.json.")
        .and_then(|rest| rest.strip_suffix(".tmp"))
        .and_then(|rest| rest.split_once('.'))
        .is_some_and(|(pid, nanos)| number(pid) && number(nanos))
}
