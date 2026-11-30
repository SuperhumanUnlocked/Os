//! The two state documents, typed and closed: `current.json` ([`Current`]) and
//! `schedule.json` ([`Schedule`]).
//!
//! Every struct refuses unknown fields and every enum refuses unknown values, so
//! a document that parses is exactly a document this build wrote. Field order in
//! the structs is the order in the files.

use serde::{Deserialize, Serialize};

use crate::timestamp::Timestamp;

/// `schema_version` of `current.json` written by this build (2: subjects carry
/// `dirty`, `stale_reason` and `source_identity`; 3: subjects carry `rows`,
/// conformity knows `NOT_DECLARED`; 4: world subjects carry `world_checks`;
/// 5: the database guard's subject carries `database_rows`).
pub const SCHEMA_VERSION: u32 = 5;

/// The `current.json` schema versions this build reads. A schema-3 or -4
/// document is read as it is (no `database_rows`; schema 3 also no
/// `world_checks`) and written as schema 5 by the next commit, every Dependency
/// fact kept; it never pauses the store. Any other version does.
pub const READABLE_SCHEMA_VERSIONS: [u32; 3] = [3, 4, SCHEMA_VERSION];

/// The guard id of the Database Guard (BL-194): one subject per own
/// environment, its facts in `database_rows`, its Dependency fields empty.
pub const DATABASE_GUARD: &str = "database";

/// `schema_version` of `schedule.json`.
pub const SCHEDULE_SCHEMA_VERSION: u32 = 3;

/// Who wrote a document.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Writer {
    pub name: String,
    pub version: String,
}

impl Writer {
    pub fn this_build() -> Self {
        Self {
            name: env!("CARGO_PKG_NAME").to_string(),
            version: env!("CARGO_PKG_VERSION").to_string(),
        }
    }
}

/// `current.json`: one complete generation of the Observer's observations.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Current {
    pub schema_version: u32,
    pub writer: Writer,
    /// The configuration instance id that owns this state directory.
    pub instance: String,
    /// 0 for the empty generation that was never written; every commit adds 1.
    pub generation: u64,
    /// When this generation was committed (`None` only for generation 0).
    pub committed_at: Option<Timestamp>,
    pub recovery: Recovery,
    pub last_attempt: Option<Attempt>,
    /// Sorted by (guard, physical_id); each pair at most once.
    pub subjects: Vec<Subject>,
}

impl Current {
    /// The empty generation of `instance`: nothing observed, nothing written.
    pub fn empty(instance: &str) -> Self {
        Self {
            schema_version: SCHEMA_VERSION,
            writer: Writer::this_build(),
            instance: instance.to_string(),
            generation: 0,
            committed_at: None,
            recovery: Recovery::normal(),
            last_attempt: None,
            subjects: Vec::new(),
        }
    }

    pub fn subject(&self, key: &SubjectKey) -> Option<&Subject> {
        self.subjects.iter().find(|subject| subject.key() == *key)
    }
}

/// Whether the Observer may write new observations.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Recovery {
    pub state: RecoveryState,
    /// Set exactly when `state` is `AUTO_PAUSED`.
    pub pause: Option<Pause>,
}

impl Recovery {
    pub fn normal() -> Self {
        Self {
            state: RecoveryState::Normal,
            pause: None,
        }
    }

    pub fn paused(pause: Pause) -> Self {
        Self {
            state: RecoveryState::AutoPaused,
            pause: Some(pause),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RecoveryState {
    Normal,
    AutoPaused,
}

/// Why the Observer paused itself. Only `rebuild-state` clears a pause.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Pause {
    pub reason: PauseReason,
    pub detail: String,
    pub since: Timestamp,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PauseReason {
    /// A batch was RUNNING when the previous Observer stopped (durable).
    InterruptedAttempt,
    /// A state file is not a valid document of this build (in memory only).
    CorruptState,
    /// A state file carries another `schema_version` (in memory only).
    UnknownSchema,
    /// `current.json` belongs to another instance (in memory only).
    ForeignInstance,
}

impl PauseReason {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::InterruptedAttempt => "INTERRUPTED_ATTEMPT",
            Self::CorruptState => "CORRUPT_STATE",
            Self::UnknownSchema => "UNKNOWN_SCHEMA",
            Self::ForeignInstance => "FOREIGN_INSTANCE",
        }
    }
}

/// The last batch attempt: begun (RUNNING) or finished.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Attempt {
    pub id: String,
    /// The selected subjects, in selection order.
    pub scope: Vec<SubjectKey>,
    /// One entry per scope member, in scope order.
    pub per_subject_status: Vec<SubjectStatus>,
    pub outcome: AttemptOutcome,
    pub started_at: Timestamp,
    pub finished_at: Option<Timestamp>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SubjectStatus {
    pub guard: String,
    pub physical_id: String,
    pub status: AttemptStatus,
}

/// Per subject of an attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum AttemptStatus {
    Running,
    /// Qualified facts (or a qualified NOT_APPLICABLE) were committed.
    Succeeded,
    /// The Observer recorded UNKNOWN/STALE with an error.
    Failed,
    /// The Observer stopped while the attempt was RUNNING.
    Interrupted,
}

/// Of the whole attempt.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum AttemptOutcome {
    Running,
    /// Every subject succeeded.
    Succeeded,
    /// Some succeeded, some failed.
    Partial,
    /// Every subject failed.
    Failed,
    Interrupted,
}

/// A subject's identity: one guard on one physical environment.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SubjectKey {
    pub guard: String,
    pub physical_id: String,
}

impl std::fmt::Display for SubjectKey {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}@{}", self.guard, self.physical_id)
    }
}

/// One observed subject.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Subject {
    pub physical_id: String,
    pub host_id: String,
    pub environment_aliases: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub client_refs: Option<Vec<String>>,
    pub guard: String,
    pub applicability: Applicability,
    pub installed: Option<Fact>,
    pub declared: Option<Fact>,
    pub latest: Option<Fact>,
    /// True when the facts above are the last successful ones, kept after a
    /// failed attempt: shown, never FRESH.
    pub historical: bool,
    /// A change hint, a coverage gap or a changed source since the last
    /// success: the facts may no longer hold and the subject needs
    /// re-observation. Never FRESH while set.
    pub dirty: bool,
    /// Why the subject is STALE (or UNKNOWN) beyond its facts, if it is.
    pub stale_reason: Option<StaleReason>,
    /// The identity of the subject's defining files when its facts were
    /// collected; compared with the files at start.
    pub source_identity: Option<String>,
    /// When qualified facts (or NOT_APPLICABLE) were last committed; never set
    /// by a failed attempt.
    pub last_success_at: Option<Timestamp>,
    pub conformity: Conformity,
    /// As evaluated at `committed_at` (see `freshness`).
    pub freshness: Freshness,
    pub activity: Activity,
    /// Which of installed/declared/latest are present.
    pub coverage: Coverage,
    pub error: Option<ObserverError>,
    /// World subjects only: the Reporter's three world checks of the last
    /// success, verbatim; `None` for every other subject, a not-applicable
    /// one, and a world not collected since schema 4 (absent in schema 3).
    #[serde(default)]
    pub world_checks: Option<WorldChecks>,
    /// The dependency rows the collector reported for this subject: a world's
    /// packages or crates, a tool's own row, the host's global rows.
    pub rows: Vec<DependencyRow>,
    /// Database Guard subjects only (schema 5): one row per declared store,
    /// sorted by role. Absent (and never written) for every other subject.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub database_rows: Vec<DatabaseRow>,
}

impl Subject {
    pub fn key(&self) -> SubjectKey {
        SubjectKey {
            guard: self.guard.clone(),
            physical_id: self.physical_id.clone(),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Applicability {
    Applicable,
    /// The guard does not apply to this environment: no facts, by qualified
    /// collector statement, not by failure.
    NotApplicable,
}

/// Why a subject turned STALE without a failed attempt, or could not be
/// observed.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct StaleReason {
    pub code: StaleCode,
    pub detail: String,
    pub at: Timestamp,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum StaleCode {
    /// A defining file of the subject's scope changed.
    ChangeHint,
    /// The watch of the subject's scope lost events (overflow, error, rename,
    /// delete+recreate) or was rebound: no lossless claim.
    CoverageLost,
    /// At start, the defining files differ from the stored source identity.
    SourceChangedAtStart,
    /// The defining files kept changing, or an installation was in progress,
    /// until the bounded wait expired.
    MutationTimeout,
}

impl StaleCode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::ChangeHint => "CHANGE_HINT",
            Self::CoverageLost => "COVERAGE_LOST",
            Self::SourceChangedAtStart => "SOURCE_CHANGED_AT_START",
            Self::MutationTimeout => "MUTATION_TIMEOUT",
        }
    }
}

/// One fact about a subject's dependency version.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Fact {
    pub value: String,
    pub source: FactSource,
    /// When the source stated the value.
    pub as_of: Timestamp,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FactSource {
    pub kind: SourceKind,
    /// What exactly was read (file, command, registry URL).
    pub reference: String,
}

/// The kind of source a fact came from; the freshness TTL is per kind.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum SourceKind {
    /// The installed state of the environment (`installed`).
    LocalInspection,
    /// The repository's declaration (`declared`).
    Declaration,
    /// An upstream registry (`latest`).
    UpstreamRegistry,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Conformity {
    Conforms,
    Drift,
    Unknown,
    /// Nothing is declared to conform to (the Reporter's `no-declaration`);
    /// never a deviation.
    NotDeclared,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Freshness {
    Fresh,
    Stale,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Activity {
    Idle,
    Queued,
    Running,
    Failed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum Coverage {
    /// installed, declared and latest.
    Full,
    /// Some of them.
    Partial,
    /// None.
    None,
}

impl Coverage {
    pub fn of(installed: bool, declared: bool, latest: bool) -> Self {
        match [installed, declared, latest].iter().filter(|p| **p).count() {
            3 => Self::Full,
            0 => Self::None,
            _ => Self::Partial,
        }
    }
}

/// An error the Observer itself recorded, never a collector fact: the `origin`
/// tag is fixed, so a collector statement cannot parse as one.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ObserverError {
    pub origin: ErrorOrigin,
    pub code: ObserverErrorCode,
    pub detail: String,
    pub at: Timestamp,
}

impl ObserverError {
    pub fn new(code: ObserverErrorCode, detail: impl Into<String>, at: Timestamp) -> Self {
        Self {
            origin: ErrorOrigin::Observer,
            code,
            detail: detail.into(),
            at,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ErrorOrigin {
    Observer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ObserverErrorCode {
    /// The collector failed or returned nothing usable for the subject.
    CollectionFailed,
    /// The collector ran past its time limit.
    CollectionTimedOut,
    /// The Observer stopped while the subject's attempt was RUNNING.
    AttemptInterrupted,
    /// The defining files changed, or an installation showed activity, while
    /// the batch collected; the facts were discarded.
    MutationDuringCollection,
    /// The defining files did not settle within the bounded wait.
    MutationInProgress,
    /// The collector's result failed validation; nothing of it was used.
    ResultRejected,
    /// The launcher (interpreter, reporter sources or their distributions)
    /// changed during the run; the result was discarded.
    LauncherChanged,
    /// The collection did not report this subject (or reported it unusable).
    NotReported,
}

/// A uv world's three checks, as the Reporter's `world_state` states them; the
/// subject's conformity is derived from their verdicts (all `conforms` →
/// CONFORMS, any `violates` → DRIFT, else UNKNOWN).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorldChecks {
    pub lock_currency: WorldCheck,
    pub environment: WorldCheck,
    pub interpreter_conformity: WorldCheck,
}

/// One world check: the Reporter's `check`, `verdict`, `observation_status`
/// and `detail` (its reason), verbatim. Its `evidence` is not kept.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorldCheck {
    pub check: String,
    pub verdict: CheckVerdict,
    pub observation_status: ReporterStatus,
    pub detail: String,
}

/// A world check's verdict, spelled as the Reporter spells it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum CheckVerdict {
    Conforms,
    Violates,
    Unknown,
}

/// One dependency row of a subject, as the Reporter stated it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DependencyRow {
    /// The Reporter's row id, or `<world>/<package>`, `<world>/crate:<name>`.
    pub row_id: String,
    pub kind: RowKind,
    pub name: String,
    /// Where it was found (the Reporter's resolved location), if stated.
    pub location: Option<String>,
    pub installed: Option<Fact>,
    pub declared: Option<Fact>,
    pub latest: Option<Fact>,
    /// The Reporter's verdicts in the Observer's terms (see `state`).
    pub state: RowState,
    /// The Reporter's verdicts verbatim.
    pub observation_status: ReporterStatus,
    pub comparison_declared: Option<DeclaredComparison>,
    pub comparison_upstream: Option<UpstreamComparison>,
    /// The Reporter's reason when `state` is UNKNOWN or NOT_APPLICABLE.
    pub reason: Option<String>,
    /// Host-global rows only: the declared verdict per observed root.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub per_root: Vec<RootDeclared>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RowKind {
    Package,
    Crate,
    Tool,
}

/// A row's state: the declared verdict where the Reporter states one,
/// `OBSERVED` where it states facts but no declared verdict (packages, crates).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum RowState {
    Conforms,
    Drift,
    Unknown,
    NotDeclared,
    NotApplicable,
    Observed,
}

/// One root's declared verdict of a host-global row.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RootDeclared {
    pub root: String,
    pub declared: Option<Fact>,
    pub comparison_declared: DeclaredComparison,
    pub state: RowState,
    pub as_of: Timestamp,
}

/// The Reporter's `observation_status`, spelled as it spells it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum ReporterStatus {
    Ok,
    SourceUnavailable,
    ParseFailed,
    ManagerFailed,
}

/// The Reporter's `comparison_declared`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum DeclaredComparison {
    Conforms,
    Violates,
    NoDeclaration,
    Unknown,
}

/// The Reporter's `comparison_upstream` (rows, declarations, crates).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum UpstreamComparison {
    Equal,
    Behind,
    Ahead,
    Incomparable,
    Unknown,
    ManagerDelegated,
}

/// `schedule.json`: the cadence per (guard, physical environment).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Schedule {
    pub schema_version: u32,
    pub writer: Writer,
    pub instance: String,
    /// Sorted by (guard_id, physical_environment_id); each pair at most once.
    /// A pair without an entry has the default entry (cadence `No`).
    pub entries: Vec<ScheduleEntry>,
}

impl Schedule {
    pub fn empty(instance: &str) -> Self {
        Self {
            schema_version: SCHEDULE_SCHEMA_VERSION,
            writer: Writer::this_build(),
            instance: instance.to_string(),
            entries: Vec::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ScheduleEntry {
    pub guard_id: String,
    pub physical_environment_id: String,
    pub cadence: Cadence,
    pub last_due: Option<Timestamp>,
    pub last_run: Option<Timestamp>,
    /// Whether a due run missed while the Observer was down runs at next start.
    pub catchup: bool,
}

impl ScheduleEntry {
    /// The entry of a pair that has none in the file.
    pub fn default_for(guard_id: &str, physical_environment_id: &str) -> Self {
        Self {
            guard_id: guard_id.to_string(),
            physical_environment_id: physical_environment_id.to_string(),
            cadence: Cadence::No,
            last_due: None,
            last_run: None,
            catchup: false,
        }
    }
}

/// Spelled as the operator sees it.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Cadence {
    No,
    Daily,
    Weekly,
    Monthly,
}

/// One declared store of the Database Guard's subject: what the database
/// collector last stated about it, with its own observation time and
/// freshness. A role whose read failed keeps its last facts as historical
/// (STALE), or has none (UNKNOWN); a rebind of the source or of the store
/// file makes kept conformity UNKNOWN.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseRow {
    pub role: String,
    pub path: String,
    pub presence: StorePresence,
    pub identity: Option<StoreIdentity>,
    /// The binding the facts were observed under (environment, source
    /// content, state root, release, generation): a different one is a rebind.
    pub binding: String,
    /// When these facts were observed; `None` when none ever were.
    pub observed_at: Option<Timestamp>,
    /// As evaluated at `committed_at`: UNKNOWN without facts, STALE when
    /// historical or the subject is dirty, else FRESH.
    pub freshness: Freshness,
    /// True when the facts are the last successful ones, kept after a failed
    /// read of this role.
    pub historical: bool,
    /// The store's verdict: DRIFT (schema nonconforming or binding reference
    /// drift), UNKNOWN (either not established), else CONFORMS.
    pub conformity: Conformity,
    pub schema: Option<DatabaseSchema>,
    pub reference: Option<DatabaseReference>,
    pub backup: Option<DatabaseBackup>,
    pub health: Option<DatabaseHealth>,
    pub extraction_truncated: bool,
    /// The last read failure of this role, if the last read failed.
    pub error: Option<DatabaseError>,
}

/// The inventory's classification of a declared store.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum StorePresence {
    ExpectedPresent,
    ExpectedMissing,
    Unknown,
}

/// `os.lstat` of the store file: volume serial and file index identify it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct StoreIdentity {
    pub volume: u64,
    pub file_id: u64,
    pub size: u64,
    pub modified_ns: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseSchema {
    pub conformity: SchemaConformity,
    /// The collector's reason when `conformity` is UNKNOWN.
    pub unknown: Option<String>,
    pub declared_version: Option<u32>,
    pub observed_version: Option<u32>,
    pub version: Option<VersionRelation>,
    pub compared_to_version: Option<u32>,
    pub identity: Option<StampState>,
    /// `<kind> <name> <change>[ (<aspects>)]`, at most the collector's bound.
    pub differences: Vec<String>,
    pub truncated: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum SchemaConformity {
    Conforming,
    Nonconforming,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum VersionRelation {
    Equal,
    Behind,
    Ahead,
    Unversioned,
}

/// The store's identity stamp against its declaration.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum StampState {
    Ok,
    Unstamped,
    Divergent,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseReference {
    pub status: ReferenceStatus,
    pub unknown: Option<String>,
    pub binding_differences: Vec<String>,
    pub missing_keys: Vec<String>,
    pub extra_keys: Vec<String>,
    pub changed_keys: Vec<String>,
    pub truncated: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ReferenceStatus {
    Conforms,
    Drift,
    NotDeclared,
    Unknown,
}

/// Backup evidence as counted by the collector; never a verdict.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseBackup {
    pub policy: BackupPolicy,
    pub locations: Vec<BackupLocation>,
    pub adjuncts_not_covered: Vec<String>,
    pub retained_generations: u32,
    pub foreign: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum BackupPolicy {
    NotDeclared,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct BackupLocation {
    pub kind: BackupKind,
    pub state: BackupLocationState,
    pub count: u32,
    pub newest_time: Option<Timestamp>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum BackupKind {
    DatabaseSnapshot,
    PartialExport,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum BackupLocationState {
    Present,
    Empty,
    Absent,
    Unreadable,
    Foreign,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseHealth {
    pub reachable: bool,
    pub readable: Option<bool>,
}

/// A role's read failure as the collector stated it.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DatabaseError {
    pub code: String,
    pub detail: String,
}
