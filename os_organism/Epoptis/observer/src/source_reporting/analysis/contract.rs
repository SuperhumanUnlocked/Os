//! The closed v1 wire types of the source analysis: the request read from
//! stdin, the result written to stdout, and the facts both the result and the
//! store hold. Every object has one fixed field order and every set one sort
//! order, so equal values are equal bytes.

use std::collections::BTreeMap;
use std::io::Read;

use serde::{Deserialize, Serialize};

use crate::change::RootKey;
use crate::source_reporting::classify::{Domain, Label};
use crate::source_reporting::contract::{
    Digest, MAX_INPUT_BYTES, Object, Oid, Repository, RequestError, Target,
};
use crate::source_reporting::evidence::{contained, sha256};

pub const SCHEMA_VERSION: u32 = 1;
/// The version of what this Guard derives by itself: contexts, roles, file
/// nodes, refresh rule, environments. A change of any needs a new one; it enters every
/// context hash.
pub const ANALYSIS_VERSION: u32 = 3;
/// The one profile this version derives.
pub const DEFAULT_PROFILE: &str = "default";
const MAX_ID: usize = 64;

/// The digest of a value's one serialized form.
pub(super) fn digest_of<T: Serialize>(value: &T) -> Digest {
    let bytes = serde_json::to_vec(value).expect("string keys and plain values");
    sha256(&bytes).expect("the platform hashes what fits the store's bound")
}

/// Declare a closed vocabulary of derived (de)serialization.
macro_rules! words {
    ($(#[$meta:meta])* $name:ident { $($(#[$note:meta])* $variant:ident,)+ }) => {
        $(#[$meta])*
        #[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
        #[serde(rename_all = "SCREAMING_SNAKE_CASE")]
        pub enum $name { $($(#[$note])* $variant,)+ }
    };
}

words! { Operation { Analyze, Compare, } }
words! { Delivery { Delta, Full, } }
words! { Status { Complete, Partial, Failed, Cancelled, } }
words! {
    /// L5 is deferred beyond BL-207.
    Depth { L1, L2, L3, L4, }
}
words! {
    Relation {
        Calls, Contains, Defines, Implements, Imports, Inherits, Overrides,
        Patches, UsesFixture, UsesType,
    }
}
impl Relation {
    /// The first level at which a relation is one: what it links are files,
    /// declared types, or what the declarations do.
    pub(super) fn level(self) -> Depth {
        match self {
            Self::Imports => Depth::L1,
            Self::Contains | Self::Defines | Self::Implements | Self::Inherits => Depth::L3,
            Self::Calls | Self::Overrides | Self::Patches | Self::UsesFixture | Self::UsesType => {
                Depth::L4
            }
        }
    }
}

words! { NodeKind { Class, File, Function, Interface, Method, Module, Type, } }
words! { Confidence { Exact, Inferred, } }
words! { Role { Source, Support, Test, } }
words! {
    /// How far the bytes behind a candidate can be trusted.
    Assurance {
        /// Read in place from a mutable worktree.
        Provisional,
        /// Content-addressed Git blobs, or the files of a sealed release.
        Stable,
    }
}
words! { SourceKind { Commit, Release, Staged, Worktree, } }
words! {
    /// Which layer of a worktree supplies a file.
    Area { Base, Index, Untracked, Worktree, }
}
words! { ChangeKind { Added, Changed, Context, Invalidated, Removed, } }
words! { Aspect { Content, Domain, Facts, Mode, Role, } }
words! {
    /// Why something is not established.
    GapCode {
        AdapterFailed,
        AdapterMissing,
        /// Another process publishes for this installation.
        Busy,
        Cancelled,
        /// The candidate changed while it was read.
        CandidateDrift,
        /// The request's candidate is not what the trusted binding shows.
        CandidateMismatch,
        Limit,
        ManifestInvalid,
        ManifestMismatch,
        ManifestMissing,
        ParseFailed,
        PartialTarget,
        ReferenceDamaged,
        ReferenceForeign,
        ReferenceIncompatible,
        ReferenceMismatch,
        ReferenceMissing,
        ScopeEmpty,
        /// The reference never covered the whole requested scope.
        ScopeNotAnalyzed,
        /// The source inventory could not establish it; `detail` has its code.
        Source,
        StoreFailed,
        /// In the worktree, and not in the owner's manifest.
        UnlistedInput,
        Unresolved,
        UnsupportedDepth,
        UnsupportedEntry,
        UnsupportedLanguage,
        UnsupportedProfile,
    }
}

/// What a file's bytes are known by.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Content {
    /// The Git blob id; a checkout may have converted the line ends.
    Blob(Oid),
    /// The owner's digest of the exact bytes.
    Sha256(Digest),
}

/// The paths asked for: all, or files and directories (ending in `/`).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Scope {
    kind: ScopeKind,
    #[serde(default)]
    paths: Vec<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
enum ScopeKind {
    All,
    Paths,
}

impl Scope {
    /// The one form of an acceptable scope: paths sorted, none repeated or
    /// inside another.
    pub(super) fn normal(mut self) -> Option<Self> {
        self.paths.sort_unstable();
        let shape = match self.kind {
            ScopeKind::All => self.paths.is_empty(),
            ScopeKind::Paths => !self.paths.is_empty(),
        };
        let below = |outer: &String, inner: &String| within(outer, inner);
        let distinct = !self.paths.windows(2).any(|pair| below(&pair[0], &pair[1]));
        let valid = |path: &String| contained(path.strip_suffix('/').unwrap_or(path));
        (shape && distinct && self.paths.iter().all(valid)).then_some(self)
    }

    pub fn holds(&self, path: &str) -> bool {
        self.kind == ScopeKind::All || self.paths.iter().any(|entry| within(entry, path))
    }

    /// Whether every path of `other` is a path of this.
    pub fn covers(&self, other: &Self) -> bool {
        self.kind == ScopeKind::All
            || (other.kind == ScopeKind::Paths && other.paths.iter().all(|path| self.holds(path)))
    }

    pub(super) fn paths(&self) -> &[String] {
        &self.paths
    }
}

/// `path` is `entry`, or below the directory `entry`.
pub(super) fn within(entry: &str, path: &str) -> bool {
    entry == path || (entry.ends_with('/') && path.starts_with(entry))
}

/// The bound candidate of a request.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Source {
    /// `target` binds the commit to what the target points at now; without
    /// one the commit stands for itself. `base` starts a range.
    Commit {
        commit: Oid,
        base: Option<Oid>,
        target: Option<Target>,
    },
    /// The active release, by its owner's evidence.
    Release(Sealed),
    Worktree(Owned),
    Staged {
        owned: Owned,
        /// The revision the staged result is to be merged into.
        target: Oid,
    },
}

/// What the release owner's evidence is asked to prove.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Sealed {
    pub commit: Oid,
    /// The release's tree digest: that of its sealed file list.
    pub candidate: Digest,
    /// The digest of the evidence file.
    pub manifest: Digest,
}

/// What an owner manifest is asked to prove.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Owned {
    /// The commit the view was taken on.
    pub base: Oid,
    /// The owner's fingerprint of the candidate.
    pub candidate: Digest,
    /// The digest of the manifest file.
    pub manifest: Digest,
}

/// A valid request: only [`AnalysisRequest::parse`] makes one.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AnalysisRequest {
    pub(super) request_id: String,
    pub(super) repository: Repository,
    pub(super) environment: RootKey,
    pub(super) source: Source,
    pub(super) operation: Operation,
    pub(super) scope: Scope,
    pub(super) depth: Depth,
    pub(super) profiles: Vec<String>,
    pub(super) base_id: Option<Digest>,
    pub(super) delivery: Option<Delivery>,
    pub(super) publish: bool,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WireRequest {
    schema_version: u32,
    request_id: String,
    repository: Repository,
    environment: String,
    source: Object<WireSource>,
    operation: Operation,
    scope: Object<Scope>,
    depth: Depth,
    profiles: Vec<String>,
    #[serde(default)]
    base_id: Option<Digest>,
    #[serde(default)]
    delivery: Option<Delivery>,
    #[serde(default)]
    publish: Option<bool>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct WireSource {
    kind: String,
    #[serde(default)]
    base: Option<Oid>,
    #[serde(default)]
    candidate: Option<Digest>,
    #[serde(default)]
    commit: Option<Oid>,
    #[serde(default)]
    manifest: Option<Digest>,
    #[serde(default)]
    target: Option<String>,
}

impl WireSource {
    fn typed(self) -> Result<Source, RequestError> {
        let refuse = |why: &str| Err(RequestError::new(why));
        let owned = match (&self.base, &self.candidate, &self.manifest) {
            (Some(base), Some(candidate), Some(manifest)) => Some(Owned {
                base: base.clone(),
                candidate: candidate.clone(),
                manifest: manifest.clone(),
            }),
            _ => None,
        };
        match (self.kind.as_str(), owned) {
            ("commit", _) => {
                let (Some(commit), None, None) = (self.commit, self.candidate, self.manifest)
                else {
                    return refuse("a commit source has commit, and optionally base and target");
                };
                let target = match self.target.as_deref() {
                    None => None,
                    Some("origin/master") => Some(Target::OriginMaster),
                    Some("lane_1") => Some(Target::Environment(RootKey::Lane1)),
                    Some("lane_2") => Some(Target::Environment(RootKey::Lane2)),
                    Some(_) => return refuse("a commit target is lane_1, lane_2 or origin/master"),
                };
                Ok(Source::Commit {
                    commit,
                    base: self.base,
                    target,
                })
            }
            ("worktree", Some(owned)) if self.commit.is_none() && self.target.is_none() => {
                Ok(Source::Worktree(owned))
            }
            ("staged", Some(owned)) if self.commit.is_none() => {
                match self.target.as_deref().and_then(Oid::parse) {
                    Some(target) => Ok(Source::Staged { owned, target }),
                    None => refuse("a staged source has the target commit"),
                }
            }
            ("release", None) if self.base.is_none() && self.target.is_none() => {
                match (self.commit, self.candidate, self.manifest) {
                    (Some(commit), Some(candidate), Some(manifest)) => {
                        Ok(Source::Release(Sealed {
                            commit,
                            candidate,
                            manifest,
                        }))
                    }
                    _ => refuse("a release source has exactly commit, candidate and manifest"),
                }
            }
            ("release", _) => refuse("a release source has exactly commit, candidate and manifest"),
            ("worktree", _) => refuse("a worktree source has exactly base, candidate and manifest"),
            ("staged", _) => {
                refuse("a staged source has exactly base, candidate, manifest and target")
            }
            ("export", _) => refuse("export sources are not supported by this version"),
            _ => refuse("unknown source kind"),
        }
    }
}

impl AnalysisRequest {
    /// Read and parse one request of at most 8 MiB.
    pub fn read(input: impl Read) -> Result<Self, RequestError> {
        let mut bytes = Vec::new();
        input
            .take(MAX_INPUT_BYTES + 1)
            .read_to_end(&mut bytes)
            .map_err(|error| RequestError::new(format!("the request is unreadable: {error}")))?;
        Self::parse(&bytes)
    }

    pub fn parse(bytes: &[u8]) -> Result<Self, RequestError> {
        let refuse = |why: &str| Err(RequestError::new(why));
        if bytes.len() as u64 > MAX_INPUT_BYTES {
            return refuse("the request is larger than 8 MiB");
        }
        let Object(wire) = serde_json::from_slice::<Object<WireRequest>>(bytes)
            .map_err(|error| RequestError::new(error.to_string()))?;
        if wire.schema_version != SCHEMA_VERSION {
            return refuse("schema_version must be 1");
        }
        if !word(&wire.request_id) {
            return refuse("request_id has 1 to 64 characters of A-Z a-z 0-9 - _ . :");
        }
        let Some(environment) = RootKey::parse(&wire.environment) else {
            return refuse("unknown environment");
        };
        let Object(source) = wire.source;
        let source = source.typed()?;
        if wire.repository != Repository::Os {
            return refuse("Os-DevInfra has export sources only, which are not supported yet");
        }
        // A lane never stands for the active release, nor the other way round.
        if (environment == RootKey::Production) != matches!(source, Source::Release(_)) {
            return refuse("production has release sources, and only production has them");
        }
        let Object(scope) = wire.scope;
        let Some(scope) = scope.normal() else {
            return refuse("scope is all, or distinct relative paths (a directory ends in /)");
        };
        let mut profiles = wire.profiles;
        profiles.sort_unstable();
        if profiles.is_empty()
            || !profiles.iter().all(|profile| word(profile))
            || profiles.windows(2).any(|pair| pair[0] == pair[1])
        {
            return refuse("profiles must be nonempty and unique");
        }
        match wire.operation {
            Operation::Compare if wire.publish.is_some() || wire.delivery.is_some() => {
                return refuse("COMPARE takes neither publish nor delivery");
            }
            // A staged candidate has no published use: its result is the
            // caller's alone, and the caller says so.
            Operation::Analyze
                if matches!(source, Source::Staged { .. }) && wire.publish != Some(false) =>
            {
                return refuse("ANALYZE of a staged source states publish false");
            }
            Operation::Analyze
                if wire.publish == Some(false)
                    && (wire.delivery == Some(Delivery::Delta) || wire.base_id.is_some()) =>
            {
                return refuse("publish false answers FULL, without DELTA or base_id");
            }
            _ => {}
        }
        Ok(Self {
            request_id: wire.request_id,
            repository: wire.repository,
            environment,
            source,
            operation: wire.operation,
            scope,
            depth: wire.depth,
            profiles,
            base_id: wire.base_id,
            delivery: wire.delivery,
            publish: wire.operation == Operation::Analyze && wire.publish != Some(false),
        })
    }
}

fn word(text: &str) -> bool {
    (1..=MAX_ID).contains(&text.len())
        && text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"-_.:".contains(&b))
}

/// What a candidate is, by content: the same view has the same digest however
/// its manifest was written.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Candidate {
    pub assurance: Assurance,
    pub base: Option<Oid>,
    pub commit: Option<Oid>,
    /// The owner's fingerprint, of an owner's view.
    pub fingerprint: Option<Digest>,
    pub kind: SourceKind,
    /// Files per layer of a worktree view; empty otherwise.
    pub layers: BTreeMap<Area, u64>,
    /// What the assurance leaves open.
    pub limitation: Option<String>,
    /// The digest of every path with its mode and content.
    pub members: Digest,
    pub repository: Repository,
    pub target: Option<Oid>,
    pub tree: Option<Oid>,
}

/// The tools and rules the facts depend on.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Settings {
    pub adapters: Vec<Tool>,
    pub analysis_version: u32,
    pub rules_version: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Tool {
    pub id: String,
    /// The digest of everything that decides its answers.
    pub identity: Digest,
    pub language: Label,
    pub version: String,
}

/// What a set of facts was verified against.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Binding {
    pub candidate: Candidate,
    /// Context → the digest of everything its links can depend on.
    pub contexts: BTreeMap<String, Digest>,
    pub settings: Settings,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Node {
    /// `<repository>:<path>` of a file; `#` and a qualified name follow for
    /// what it defines.
    pub key: String,
    pub kind: NodeKind,
    pub name: String,
    pub native_kind: String,
}

/// A resolved link whose ends are both active in the block's profile.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Edge {
    pub source: String,
    pub relation: Relation,
    pub target: String,
    /// The file that defines the target.
    pub target_path: String,
    pub conditions: Vec<String>,
    pub expression: String,
    /// Positions in the block's `evidence`, ascending.
    pub evidence: Vec<u32>,
}

/// Lines and columns from 1; the end is exclusive.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Span {
    pub start_line: u32,
    pub start_column: u32,
    pub end_line: u32,
    pub end_column: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Evidence {
    pub span: Span,
    pub analyzer: String,
    pub analyzer_version: String,
    pub confidence: Confidence,
    pub method: String,
}

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Gap {
    pub code: GapCode,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub context: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub path: Option<String>,
    pub detail: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub analyzer: Option<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub candidates: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub expression: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub relation: Option<Relation>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub span: Option<Span>,
}

impl Gap {
    pub(super) fn new(code: GapCode, detail: impl Into<String>) -> Self {
        Self {
            code,
            context: None,
            path: None,
            detail: detail.into(),
            analyzer: None,
            candidates: Vec::new(),
            expression: None,
            relation: None,
            span: None,
        }
    }

    pub(super) fn at(mut self, path: &str) -> Self {
        self.path = Some(path.into());
        self
    }

    pub(super) fn of(mut self, context: &str) -> Self {
        self.context = Some(context.into());
        self
    }
}

/// What an analyzer established for one file.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Facts {
    pub edges: Vec<Edge>,
    pub evidence: Vec<Evidence>,
    pub gaps: Vec<Gap>,
    pub nodes: Vec<Node>,
}

/// The unit of reuse and of delivery: one file in one context and profile.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Block {
    pub path: String,
    pub context: String,
    pub profile: String,
    pub content: Content,
    /// The depth its facts reach; none for a file no analyzer read.
    pub depth: Option<Depth>,
    pub domain: Domain,
    pub facts: Facts,
    pub language: Label,
    pub mode: String,
    pub role: Role,
}

/// (path, context, profile)
pub(super) type Key = (String, String, String);

impl Block {
    pub(super) fn key(&self) -> Key {
        (
            self.path.clone(),
            self.context.clone(),
            self.profile.clone(),
        )
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Coverage {
    pub contexts: Vec<ContextCoverage>,
    /// Files of the scope that are no source of an analyzed language.
    pub excluded: u64,
    /// Files of the scope in a language no version analyzes, and links.
    pub unsupported: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ContextCoverage {
    pub context: String,
    pub profile: String,
    pub achieved: Option<Depth>,
    pub analyzed: u64,
    pub files: u64,
    /// The relations the analyzer reports; every other one is not covered.
    pub relations: Vec<Relation>,
    pub requested: Depth,
}

/// One difference from the reference.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize)]
pub struct Change {
    /// None for the change of a whole context.
    pub path: Option<String>,
    pub context: String,
    pub profile: String,
    pub kind: ChangeKind,
    pub aspects: Vec<Aspect>,
    /// The files that linked to the path in the reference.
    pub consumers: Vec<String>,
    /// Whether the reference's coverage proves `consumers` to be all.
    pub consumers_complete: bool,
    /// The other side of a move the owner declared.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub moved: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Identity {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub binding: Option<Binding>,
    pub environment: &'static str,
}

/// Facts about this one invocation; part of no identity.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct Metrics {
    pub adapter_starts: u64,
    /// One entry per start.
    pub adapters: Vec<AdapterRun>,
    /// Supplying the bound bytes to the adapters.
    pub batch_ms: u64,
    pub elapsed_ms: u64,
    /// Bytes read to verify the source or to feed an adapter.
    pub input_bytes: u64,
    pub published: bool,
    pub recovery: Recovery,
    /// The state of the store before this operation.
    pub reference: &'static str,
    pub refreshed_blocks: u64,
    pub reused_blocks: u64,
    pub snapshot_ms: u64,
}

/// What one adapter run took. CPU, memory and processes are those of its
/// whole process tree; `read_ms` and `analysis_ms` are by its own clock.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct AdapterRun {
    pub analysis_ms: u64,
    pub cpu_ms: u64,
    /// The end of its stderr.
    #[serde(skip_serializing_if = "String::is_empty")]
    pub diagnostics: String,
    pub id: String,
    pub input_bytes: u64,
    pub output_bytes: u64,
    pub peak_memory_bytes: u64,
    /// Writing its job and checking its files.
    pub prepare_ms: u64,
    pub processes: u32,
    pub read_ms: u64,
    /// Reading its answer and checking its files again.
    pub result_ms: u64,
    pub version: String,
    /// From the start to its exit and the end of its output.
    pub wall_ms: u64,
}

/// The writer's cleanup of what a killed one left.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct Recovery {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub failure: Option<String>,
    pub removed: Vec<String>,
}

/// The answer to one request.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct AnalysisResult {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub base_id: Option<Digest>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub blocks: Option<Vec<Block>>,
    pub changes: Vec<Change>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub coverage: Option<Coverage>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub delivery: Option<Delivery>,
    /// The gaps of the scope as a whole; a block has its own.
    pub gaps: Vec<Gap>,
    pub identity: Identity,
    pub metrics: Metrics,
    pub operation: Operation,
    pub request_id: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub result_id: Option<Digest>,
    pub schema_version: u32,
    pub scope: Scope,
    pub status: Status,
}

impl AnalysisResult {
    pub(super) fn open(request: &AnalysisRequest) -> Self {
        Self {
            base_id: None,
            blocks: None,
            changes: Vec::new(),
            coverage: None,
            delivery: None,
            gaps: Vec::new(),
            identity: Identity {
                binding: None,
                environment: request.environment.as_str(),
            },
            metrics: Metrics {
                reference: "UNREAD",
                ..Metrics::default()
            },
            operation: request.operation,
            request_id: request.request_id.clone(),
            result_id: None,
            schema_version: SCHEMA_VERSION,
            scope: request.scope.clone(),
            status: Status::Failed,
        }
    }

    /// One line of compact JSON and a line feed.
    pub fn to_json(&self) -> String {
        let mut text = serde_json::to_string(self).expect("string keys and plain values");
        text.push('\n');
        text
    }
}

/// An operation that ended without a usable answer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub(super) struct Stop {
    pub status: Status,
    pub gaps: Vec<Gap>,
}

impl From<Gap> for Stop {
    fn from(gap: Gap) -> Self {
        Self {
            status: if gap.code == GapCode::Cancelled {
                Status::Cancelled
            } else {
                Status::Failed
            },
            gaps: vec![gap],
        }
    }
}
