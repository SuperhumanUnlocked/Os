//! The Dependency Reporter's `latest.json` as closed types, and its validation.
//!
//! Every object the collector reads refuses unknown keys, and every vocabulary
//! it maps is a closed enum spelled as the Reporter spells it, so a document of
//! another Reporter shape is rejected whole rather than half read. Objects and
//! fields the collector does not read are kept as untyped JSON values, but
//! their keys are still fixed. The key lists are the Reporter's
//! (`report.py::_build_report`, `observe.py`, `worlds.py`, `cargo_world.py`).

use std::collections::BTreeMap;

use serde::Deserialize;
use serde_json::Value;

use crate::state::model::{DeclaredComparison, ReporterStatus, UpstreamComparison};
use crate::timestamp::Timestamp;

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Document {
    pub run: Run,
    pub observations: Vec<Row>,
    pub runtime_context: RuntimeContext,
    pub watchlist: Vec<Value>,
    pub coverage: Coverage,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Run {
    pub bl: String,
    pub ap: String,
    pub generated_at: String,
    pub manifest_path: String,
    pub repo_root_token: String,
    pub observed_roots: BTreeMap<String, ObservedRoot>,
    pub world_origins: BTreeMap<String, Option<String>>,
    pub child_envelope: Value,
    pub host: String,
    pub python: String,
    pub status: String,
    pub row_count: u64,
    pub observation_status_counts: BTreeMap<String, u64>,
    pub manager_failed_rows: Vec<String>,
    pub world_checks: Value,
    pub direct_declaration_counts: Value,
    pub governed_runtimes: Vec<String>,
    pub embedded_capability_conformity: Value,
    pub watchlist_count: u64,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ObservedRoot {
    pub path: Option<String>,
    pub source: String,
    #[serde(default)]
    pub exists: Option<bool>,
    #[serde(default)]
    pub files: Option<Value>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RuntimeContext {
    pub governed_runtimes: Vec<Value>,
    pub host_inventory: Vec<Value>,
    pub embedded_capabilities: Vec<Value>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Coverage {
    pub covered_surfaces: Vec<Value>,
    pub explicitly_deferred: Vec<Value>,
    pub unresolved_discoveries: Vec<Value>,
    pub discovery_errors: Vec<String>,
    pub conflicting_sources: Vec<Value>,
}

/// One manifest row's observation.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Row {
    pub id: String,
    pub row_class: String,
    pub manager_ref: Option<String>,
    pub unmanaged_reason: Option<String>,
    pub acquisition_kind: String,
    pub version_scheme: String,
    pub resolved_location: String,
    pub location_exists: bool,
    pub installed_version: Option<String>,
    pub installed_probe_error: Option<String>,
    pub declared_constraints: Vec<DeclaredConstraint>,
    pub latest_observed_version: Option<String>,
    pub latest_release_date: Option<String>,
    pub release_channel: String,
    pub prereleases_seen: Vec<Value>,
    pub comparison_upstream: UpstreamComparison,
    pub comparison_declared: DeclaredComparison,
    pub comparison_declared_reasons: Vec<Value>,
    pub distance: Option<String>,
    pub integrity: String,
    pub conflicting_sources: Vec<Value>,
    pub consumer_count: u64,
    pub consumer_edges: Vec<Value>,
    pub on_boot_path: String,
    pub on_deploy_path: String,
    pub on_pm_access_path: String,
    pub observation_status: ReporterStatus,
    pub upstream_note: Option<String>,
    pub upstream_error: Option<String>,
    pub cache_age_seconds: Option<f64>,
    pub observed_at: String,
    pub world_state: Option<WorldState>,
    pub direct_declarations: Option<Vec<Declaration>>,
    pub cargo_state: Option<CargoState>,
    pub crate_facts: Option<Value>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeclaredConstraint {
    pub source: String,
    pub field: String,
    pub value: Option<String>,
    pub resolved: bool,
    pub note: Option<String>,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorldState {
    pub world_id: String,
    pub world_root: String,
    pub world_root_exists: bool,
    pub venv_python: Option<String>,
    pub projection_command: Vec<Value>,
    pub projection_groups: Vec<Value>,
    pub projection_schema: Option<String>,
    pub lock_currency: WorldCheck,
    pub environment: WorldCheck,
    pub interpreter_conformity: WorldCheck,
    pub environment_origin: EnvironmentOrigin,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct WorldCheck {
    pub check: String,
    pub verdict: Verdict,
    pub observation_status: ReporterStatus,
    pub detail: String,
    pub evidence: Value,
}

/// A world check's verdict (the state model's closed spelling).
pub use crate::state::model::CheckVerdict as Verdict;

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct EnvironmentOrigin {
    pub kind: OriginKind,
    pub projection_flags: Vec<Value>,
    pub reason: String,
    pub evidence: Value,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum OriginKind {
    DevCheckout,
    MaterializedRelease,
    Unknown,
}

/// One direct declaration of a uv world (a package).
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Declaration {
    pub name: String,
    pub section: String,
    pub group: Option<String>,
    pub extras: Vec<Value>,
    pub declared_specifier: String,
    pub declaration_marker: Option<String>,
    pub declaration_source: String,
    pub index_resolution: String,
    pub index_note: Option<String>,
    pub version_scheme: String,
    pub installed_version: Option<String>,
    pub latest_observed_version: Option<String>,
    pub latest_release_date: Option<String>,
    pub release_channel: String,
    pub prereleases_seen: Vec<Value>,
    pub comparison_upstream: UpstreamComparison,
    pub distance: Option<String>,
    pub observation_status: ReporterStatus,
    pub upstream_note: Option<String>,
    pub upstream_error: Option<String>,
    pub cache_age_seconds: Option<f64>,
    pub observed_at: String,
    pub upstream_liveness: Option<Value>,
    pub environment_origin: String,
    pub expected_installed: bool,
}

#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CargoState {
    pub applicability: Applicability,
    pub reason: Option<String>,
    pub fault: Option<CargoFault>,
    pub state: Option<Value>,
    pub cache_population: Option<Value>,
    pub crates: Option<Vec<Crate>>,
}

/// The declaration file of a cargo world that could not be read, and why.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CargoFault {
    pub file: String,
    pub reason: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Applicability {
    Applicable,
    NotApplicable,
}

/// One direct crate of a cargo world.
#[derive(Debug, Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Crate {
    pub name: String,
    pub alias: Option<String>,
    pub kind: String,
    pub target: Option<String>,
    /// `null` for a declaration without a version (path, git, workspace); the
    /// key itself is required.
    #[serde(deserialize_with = "Option::deserialize")]
    pub requirement: Option<String>,
    pub locked: Option<String>,
    pub locked_all: Vec<Value>,
    pub latest: Option<String>,
    pub comparison: Option<UpstreamComparison>,
    pub distance: Option<String>,
    pub license: Option<String>,
    pub yanked: Option<bool>,
    pub prereleases_seen: Vec<Value>,
    pub status: CrateStatus,
    pub reason: Option<String>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum CrateStatus {
    Ok,
    Unknown,
    NotApplicable,
}

/// The run's facts the collector checks a document against.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Expected<'a> {
    /// The target root as passed to `--repo-root`.
    pub root: &'a str,
    pub started: Timestamp,
    pub finished: Timestamp,
}

/// Parse and validate a `latest.json`, or say why it is rejected whole.
pub fn parse(bytes: &[u8], expected: &Expected) -> Result<Document, String> {
    let document: Document = serde_json::from_slice(bytes)
        .map_err(|error| format!("latest.json does not parse: {error}"))?;
    let run = &document.run;
    if run.status != "SUCCESS" {
        return Err(format!("run.status is {:?}, not SUCCESS", run.status));
    }
    let observed = run
        .observed_roots
        .get("%OS_ORGANISM_OS_ROOT%")
        .and_then(|root| root.path.as_deref())
        .unwrap_or("<none>");
    if same_path(observed) != same_path(expected.root) {
        return Err(format!(
            "observed root {observed} is not the target {}",
            expected.root
        ));
    }
    if run.row_count != document.observations.len() as u64 {
        return Err(format!(
            "run.row_count {} differs from {} observations",
            run.row_count,
            document.observations.len()
        ));
    }
    let generated = iso_utc(&run.generated_at).ok_or_else(|| {
        format!(
            "run.generated_at {:?} is not an ISO UTC time",
            run.generated_at
        )
    })?;
    if generated < expected.started || generated > expected.finished {
        return Err(format!(
            "run.generated_at {generated} lies outside the run {}..{}",
            expected.started, expected.finished
        ));
    }
    for row in &document.observations {
        iso_utc(&row.observed_at).ok_or_else(|| {
            format!(
                "{}: observed_at {:?} is not an ISO UTC time",
                row.id, row.observed_at
            )
        })?;
        if let Some(cargo) = &row.cargo_state {
            check_cargo(cargo).map_err(|problem| format!("{}: {problem}", row.id))?;
        }
    }
    Ok(document)
}

/// The combinations of a cargo state the Reporter never writes.
fn check_cargo(cargo: &CargoState) -> Result<(), String> {
    if cargo.fault.is_some()
        && (cargo.applicability == Applicability::NotApplicable
            || cargo.state.is_some()
            || cargo.cache_population.is_some()
            || cargo.crates.is_some())
    {
        return Err("a cargo fault beside an inapplicable or a read project".into());
    }
    for krate in cargo.crates.iter().flatten() {
        if krate.requirement.is_none() && krate.status != CrateStatus::NotApplicable {
            return Err(format!(
                "crate {} is compared but declares no requirement",
                krate.name
            ));
        }
    }
    Ok(())
}

/// Python's `datetime.isoformat()` of a UTC time (`…[.ffffff]+00:00`), to
/// milliseconds.
pub fn iso_utc(text: &str) -> Option<Timestamp> {
    let body = text.strip_suffix("+00:00")?;
    let (seconds, fraction) = match body.split_once('.') {
        Some((seconds, fraction)) => (seconds, fraction),
        None => (body, "0"),
    };
    if seconds.len() != 19 || fraction.is_empty() || !fraction.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let millis: String = fraction.chars().chain("000".chars()).take(3).collect();
    Timestamp::parse(&format!("{seconds}.{millis}Z"))
}

fn same_path(text: &str) -> String {
    text.replace('/', "\\")
        .trim_end_matches('\\')
        .to_lowercase()
}

/// The Database Guard's result document (`database-result.json`), written by
/// `python -m os_organism.Epoptis.database_reporting` (its `result.py`), as closed
/// types, and its validation. Unlike the Reporter's document it is versioned
/// and size-bounded: the size is checked before anything is parsed.
pub mod database {
    use std::collections::BTreeSet;

    use serde::Deserialize;

    use super::{iso_utc, same_path};
    use crate::timestamp::Timestamp;

    pub const RESULT_SCHEMA: &str = "gepetto.database-guard.result";
    pub const RESULT_SCHEMA_VERSION: u32 = 1;
    pub const RESULT_FILE_NAME: &str = "database-result.json";
    pub const GUARD: &str = "database";
    /// The one size limit, the writer's (`result.MAX_RESULT_BYTES`).
    pub const MAX_RESULT_BYTES: usize = 256 * 1024;

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Document {
        pub schema: String,
        pub schema_version: u32,
        pub guard: String,
        pub status: Status,
        pub environment_id: String,
        pub binding: Option<Binding>,
        pub started_at: String,
        pub finished_at: String,
        pub refusal: Option<Problem>,
        pub failure: Option<Problem>,
        pub stores: Vec<Store>,
        pub stores_truncated: u64,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "SCREAMING_SNAKE_CASE")]
    pub enum Status {
        Evaluated,
        Refused,
        Failed,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Binding {
        pub environment_id: String,
        pub kind: BindingKind,
        pub source_root: String,
        pub source_kind: String,
        pub source_commit: String,
        pub source_content_digest: String,
        pub source_dirty: Option<bool>,
        pub state_root: String,
        pub active_store_root: String,
        pub release_id: Option<String>,
        pub generation_id: Option<String>,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum BindingKind {
        Production,
        Development,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Problem {
        pub code: String,
        pub detail: String,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Store {
        pub role: String,
        pub path: String,
        pub presence: Presence,
        pub identity: Option<Identity>,
        pub observed_at: String,
        pub conformity: Verdict,
        pub schema: Schema,
        pub reference: Option<Reference>,
        pub backup: Option<Backup>,
        pub health: Option<Health>,
        pub extraction_truncated: bool,
        pub error: Option<Problem>,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum Presence {
        ExpectedPresent,
        ExpectedMissing,
        Unknown,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Identity {
        pub volume: u64,
        pub file_id: u64,
        pub size: u64,
        pub modified_ns: u64,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "SCREAMING_SNAKE_CASE")]
    pub enum Verdict {
        Conforms,
        Drift,
        Unknown,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Schema {
        pub conformity: SchemaConformity,
        pub unknown: Option<String>,
        pub declared_version: Option<u32>,
        pub observed_version: Option<u32>,
        pub version: Option<Version>,
        pub compared_to_version: Option<u32>,
        pub identity: Option<Stamp>,
        pub differences: Vec<Difference>,
        pub truncated: u32,
        pub detail: String,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum SchemaConformity {
        Conforming,
        Nonconforming,
        Unknown,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum Version {
        Equal,
        Behind,
        Ahead,
        Unversioned,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum Stamp {
        Ok,
        Unstamped,
        Divergent,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Difference {
        pub kind: String,
        pub name: String,
        pub change: String,
        pub aspects: Vec<String>,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Reference {
        pub status: ReferenceStatus,
        pub unknown: Option<String>,
        pub artifact: Option<String>,
        pub artifact_sha256: Option<String>,
        pub binding_keys: Vec<String>,
        pub binding_differences: Vec<String>,
        pub missing_keys: Vec<String>,
        pub extra_keys: Vec<String>,
        pub changed: Vec<Changed>,
        pub truncated: u32,
        pub detail: String,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum ReferenceStatus {
        Conforms,
        Drift,
        NotDeclared,
        Unknown,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Changed {
        pub key: String,
        pub fields: Vec<String>,
        pub binding: bool,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Backup {
        pub policy: BackupPolicy,
        pub locations: Vec<Location>,
        pub adjuncts_not_covered: Vec<String>,
        pub retained_generations: u32,
        pub foreign: u32,
        pub receipts: String,
        pub restore_evidence: String,
        pub detail: String,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum BackupPolicy {
        NotDeclared,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Location {
        pub kind: LocationKind,
        pub state: LocationState,
        pub count: u32,
        pub newest_time: Option<String>,
        pub newest_age_s: Option<f64>,
        pub truncated: u32,
        pub unrecognized: u32,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum LocationKind {
        DatabaseSnapshot,
        PartialExport,
    }

    #[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
    #[serde(rename_all = "snake_case")]
    pub enum LocationState {
        Present,
        Empty,
        Absent,
        Unreadable,
        Foreign,
    }

    #[derive(Debug, Clone, Deserialize)]
    #[serde(deny_unknown_fields)]
    pub struct Health {
        pub reachable: bool,
        pub readable: Option<bool>,
        pub detail: String,
    }

    /// The run's facts a document is checked against.
    #[derive(Debug, Clone, PartialEq, Eq)]
    pub struct Expected<'a> {
        /// The environment id passed to `--environment`.
        pub environment_id: &'a str,
        /// The target root as the Observer resolved it at the launch
        /// (`database::resolve_root`): the binding's source root, the code root
        /// the collector resolved, must be it. Production reaches it through
        /// its `current` pointer; a development root is its own spelling.
        pub root: &'a str,
        pub started: Timestamp,
        pub finished: Timestamp,
    }

    /// Parse and validate a `database-result.json`, or say why it is rejected
    /// whole: oversized (checked first), malformed or of another shape, another
    /// schema, version or guard, another environment or root (foreign), a role
    /// twice (duplicate), times outside the run, or an inconsistent status.
    pub fn parse(bytes: &[u8], expected: &Expected) -> Result<Document, String> {
        if bytes.len() > MAX_RESULT_BYTES {
            return Err(format!(
                "{RESULT_FILE_NAME} is {} bytes > {MAX_RESULT_BYTES}",
                bytes.len()
            ));
        }
        let document: Document = serde_json::from_slice(bytes)
            .map_err(|error| format!("{RESULT_FILE_NAME} does not parse: {error}"))?;
        if document.schema != RESULT_SCHEMA
            || document.schema_version != RESULT_SCHEMA_VERSION
            || document.guard != GUARD
        {
            return Err(format!(
                "{} version {} guard {:?} is not {RESULT_SCHEMA} version {RESULT_SCHEMA_VERSION} guard {GUARD:?}",
                document.schema, document.schema_version, document.guard
            ));
        }
        if document.environment_id != expected.environment_id {
            return Err(format!(
                "environment {:?} is not {:?}",
                document.environment_id, expected.environment_id
            ));
        }
        let started = time(&document.started_at, "started_at")?;
        let finished = time(&document.finished_at, "finished_at")?;
        if started < expected.started || finished > expected.finished || started > finished {
            return Err(format!(
                "the document's run {started}..{finished} lies outside the run {}..{}",
                expected.started, expected.finished
            ));
        }
        if document.stores_truncated != 0 {
            return Err("stores_truncated is not 0".into());
        }
        match document.status {
            Status::Evaluated => {
                let Some(binding) = &document.binding else {
                    return Err("EVALUATED without a binding".into());
                };
                if document.refusal.is_some()
                    || document.failure.is_some()
                    || document.stores.is_empty()
                {
                    return Err("EVALUATED needs stores and no refusal or failure".into());
                }
                if binding.environment_id != expected.environment_id
                    || !same_root(&binding.source_root, expected.root)
                {
                    return Err(format!(
                        "binding {:?} at {} is not {:?} at {}",
                        binding.environment_id,
                        binding.source_root,
                        expected.environment_id,
                        expected.root
                    ));
                }
            }
            Status::Refused | Status::Failed => {
                let (stated, other) = if document.status == Status::Refused {
                    (&document.refusal, &document.failure)
                } else {
                    (&document.failure, &document.refusal)
                };
                if stated.is_none() || other.is_some() || !document.stores.is_empty() {
                    return Err(format!(
                        "{:?} needs its own problem, no other and no stores",
                        document.status
                    ));
                }
            }
        }
        let mut roles = BTreeSet::new();
        for store in &document.stores {
            if store.role.trim().is_empty() || !roles.insert(store.role.as_str()) {
                return Err(format!("store role {:?} is empty or repeated", store.role));
            }
            let at = time(&store.observed_at, &format!("{}: observed_at", store.role))?;
            if at < started || at > finished {
                return Err(format!(
                    "{}: observed_at {at} lies outside the document's run",
                    store.role
                ));
            }
            if store.presence == Presence::Unknown && store.error.is_none() {
                return Err(format!("{}: an unknown store states no error", store.role));
            }
            if let Some(backup) = &store.backup {
                for location in &backup.locations {
                    if let Some(newest) = &location.newest_time {
                        time(newest, &format!("{}: newest_time", store.role))?;
                    }
                }
            }
        }
        Ok(document)
    }

    /// Whether two spellings name the same path (separators, a trailing
    /// separator and case ignored); no resolution.
    pub fn same_root(a: &str, b: &str) -> bool {
        same_path(a) == same_path(b)
    }

    /// The binding a facts set was observed under, as one comparable text.
    pub fn binding_text(binding: &Binding) -> String {
        [
            binding.environment_id.as_str(),
            &binding.source_content_digest,
            &same_path(&binding.state_root),
            &same_path(&binding.active_store_root),
            binding.release_id.as_deref().unwrap_or("-"),
            binding.generation_id.as_deref().unwrap_or("-"),
        ]
        .join("|")
    }

    pub fn time(text: &str, what: &str) -> Result<Timestamp, String> {
        iso_utc(text).ok_or_else(|| format!("{what} {text:?} is not an ISO UTC time"))
    }
}
