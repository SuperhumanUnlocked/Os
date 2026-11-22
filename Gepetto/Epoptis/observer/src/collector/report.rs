//! The Dependency Reporter's `latest.json` as closed types, and its validation
//! (BL-192 AP-5).
//!
//! Every object the collector reads refuses unknown keys, and every vocabulary
//! it maps is a closed enum spelled as the Reporter spells it, so a document of
//! another Reporter shape is rejected whole rather than half read. Objects and
//! fields the collector does not read are kept as untyped JSON values, but
//! their keys are still fixed. The key lists are the Reporter's
//! (`report.py::_build_report`, `observe.py`, `worlds.py`, `cargo_world.py`) as
//! observed in BL-192 WO-5-A.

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

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum Verdict {
    Conforms,
    Violates,
    Unknown,
}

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
    pub fault: Option<String>,
    pub state: Option<Value>,
    pub cache_population: Option<Value>,
    pub crates: Option<Vec<Crate>>,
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
    pub requirement: String,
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
        .get("%GEPETTO_OS_ROOT%")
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
    }
    Ok(document)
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
