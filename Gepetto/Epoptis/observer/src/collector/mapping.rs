//! A validated Reporter document → one outcome per subject of the target
//! (BL-192 AP-5). Nothing is re-derived: every verdict is the Reporter's,
//! renamed into the Observer's vocabulary.
//!
//! | Reporter | Observer |
//! |---|---|
//! | world checks (lock-currency, environment, interpreter-conformity) | world subject: all `conforms` → CONFORMS, any `violates` → DRIFT, else UNKNOWN |
//! | `comparison_declared` `conforms` / `violates` / `unknown` / `no-declaration` | CONFORMS / DRIFT / UNKNOWN / NOT_DECLARED (never a deviation) |
//! | `comparison_upstream` | carried verbatim; never DRIFT, never UNKNOWN |
//! | cargo `not-applicable` | NOT_APPLICABLE |
//! | a package not expected in the environment | that row NOT_APPLICABLE |
//!
//! **Row states (WO-7-E).** A row's state follows its declared comparison
//! only. The upstream side never decides it: an unavailable or unknown
//! upstream leaves `latest` without a value and `comparison_upstream` saying
//! why. A row is UNKNOWN only when its installed fact or its declared
//! comparison could not be established:
//!
//! | Row | Installed fact | → state |
//! |---|---|---|
//! | tool | `installed_probe_error` set, or `manager-failed` | UNKNOWN (the probe's error) |
//! | tool | established | `comparison_declared`: CONFORMS / DRIFT / NOT_DECLARED / UNKNOWN |
//! | host row (its own state; per root as a tool) | not established / established | UNKNOWN / OBSERVED |
//! | package (expected installed) | no `installed_version` / a version | UNKNOWN (the Reporter's reason) / OBSERVED |
//! | crate | not locked / locked | UNKNOWN / OBSERVED (the upstream reason kept) |
//!
//! Subjects of a target: its worlds and root-scoped tools from the watch
//! table (each the Reporter row of that id), and the host subject `host@host`,
//! which holds every host-global row once (keyed by row id and resolved
//! location) with its declared verdict per observed root.

use std::collections::BTreeMap;
use std::path::Path;

use super::report::{self, Applicability, Crate, CrateStatus, Declaration, Document, Row, Verdict};
use crate::change::{RootKey, RootSet};
use crate::state::batch::{ObservedFacts, Outcome, SubjectDescriptor};
use crate::state::model::{
    Conformity, Current, DeclaredComparison, DependencyRow, Fact, FactSource, ObserverError,
    ObserverErrorCode, ReporterStatus, RootDeclared, RowKind, RowState, SourceKind, SubjectKey,
    WorldCheck, WorldChecks,
};
use crate::timestamp::Timestamp;

pub const HOST: &str = "host";

/// The host subject.
pub fn host_key() -> SubjectKey {
    SubjectKey {
        guard: HOST.into(),
        physical_id: HOST.into(),
    }
}

/// Every subject one collection of `env` covers.
pub fn target_keys(roots: &RootSet, env: RootKey) -> Vec<SubjectKey> {
    let mut keys: Vec<SubjectKey> = roots
        .worlds(env)
        .into_iter()
        .map(|world| SubjectKey {
            guard: world.into(),
            physical_id: env.as_str().into(),
        })
        .collect();
    keys.push(host_key());
    keys
}

/// The descriptor of a subject not yet known.
pub fn descriptor(key: &SubjectKey, host_id: &str) -> SubjectDescriptor {
    SubjectDescriptor {
        key: key.clone(),
        host_id: host_id.into(),
        environment_aliases: vec![key.physical_id.clone()],
        client_refs: None,
    }
}

/// Every subject of `selection` → its outcome from `document` of target `env`
/// (rooted at `root`). `previous` supplies the host rows of other roots.
pub fn outcomes(
    document: &Document,
    env: RootKey,
    root: &Path,
    selection: &[SubjectKey],
    previous: Option<&Current>,
    now: Timestamp,
) -> Vec<(SubjectKey, Outcome)> {
    let rows: BTreeMap<&str, &Row> = document
        .observations
        .iter()
        .map(|row| (row.id.as_str(), row))
        .collect();
    let subject_guards: Vec<&str> = selection.iter().map(|key| key.guard.as_str()).collect();
    selection
        .iter()
        .map(|key| {
            let outcome = if *key == host_key() {
                host_outcome(document, env, root, &subject_guards, previous, now)
            } else {
                match rows.get(key.guard.as_str()) {
                    Some(row) => subject_outcome(row, now),
                    None => unobserved(format!("the Reporter reported no row {}", key.guard), now),
                }
            };
            (key.clone(), outcome)
        })
        .collect()
}

fn unobserved(detail: String, now: Timestamp) -> Outcome {
    Outcome::Unobserved(ObserverError::new(
        ObserverErrorCode::NotReported,
        detail,
        now,
    ))
}

fn subject_outcome(row: &Row, now: Timestamp) -> Outcome {
    if let Some(cargo) = &row.cargo_state
        && cargo.applicability == Applicability::NotApplicable
    {
        return Outcome::NotApplicable;
    }
    let at = super::report::iso_utc(&row.observed_at).unwrap_or(now);
    let installed = installed(row, at);
    let declared = declared(row, at);
    let latest = latest(
        row.latest_observed_version.as_deref(),
        row.upstream_note.as_deref(),
        at,
        row.cache_age_seconds,
    );
    let (conformity, rows) = if let Some(world) = &row.world_state {
        let verdicts = [
            world.lock_currency.verdict,
            world.environment.verdict,
            world.interpreter_conformity.verdict,
        ];
        let conformity = if verdicts.iter().all(|v| *v == Verdict::Conforms) {
            Conformity::Conforms
        } else if verdicts.contains(&Verdict::Violates) {
            Conformity::Drift
        } else {
            Conformity::Unknown
        };
        let rows = row
            .direct_declarations
            .iter()
            .flatten()
            .map(|declaration| package_row(&row.id, declaration, now))
            .collect();
        (conformity, rows)
    } else if let Some(cargo) = &row.cargo_state {
        let rows = cargo
            .crates
            .iter()
            .flatten()
            .map(|krate| {
                let state = crate_state(krate);
                let reason = krate.reason.clone();
                DependencyRow {
                    row_id: format!("{}/crate:{}", row.id, krate.name),
                    kind: RowKind::Crate,
                    name: krate.name.clone(),
                    location: None,
                    installed: fact(
                        krate.locked.as_deref(),
                        SourceKind::LocalInspection,
                        "Cargo.lock",
                        at,
                    ),
                    declared: fact(
                        Some(&krate.requirement),
                        SourceKind::Declaration,
                        "Cargo.toml",
                        at,
                    ),
                    latest: fact(
                        krate.latest.as_deref(),
                        SourceKind::UpstreamRegistry,
                        "crates.io",
                        at,
                    ),
                    state,
                    observation_status: ReporterStatus::Ok,
                    comparison_declared: None,
                    comparison_upstream: krate.comparison,
                    reason,
                    per_root: Vec::new(),
                }
            })
            .collect();
        (row_conformity(row), rows)
    } else {
        (
            row_conformity(row),
            vec![tool_row(
                row,
                installed.clone(),
                declared.clone(),
                latest.clone(),
            )],
        )
    };
    if installed.is_none() && declared.is_none() && latest.is_none() && rows.is_empty() {
        return unobserved(
            format!(
                "{}: {}",
                row.id,
                reason(row).unwrap_or_else(|| "no facts".into())
            ),
            now,
        );
    }
    Outcome::Observed(ObservedFacts {
        installed,
        declared,
        latest,
        conformity,
        source_identity: None,
        rows,
        world_checks: row.world_state.as_ref().map(|world| WorldChecks {
            lock_currency: world_check(&world.lock_currency),
            environment: world_check(&world.environment),
            interpreter_conformity: world_check(&world.interpreter_conformity),
        }),
    })
}

/// One world check as the Reporter stated it (its evidence is not kept).
fn world_check(check: &report::WorldCheck) -> WorldCheck {
    WorldCheck {
        check: check.check.clone(),
        verdict: check.verdict,
        observation_status: check.observation_status,
        detail: check.detail.clone(),
    }
}

/// A crate's state (module table): locked is its installed fact; an upstream
/// that did not answer leaves `latest` empty and keeps the reason.
fn crate_state(krate: &Crate) -> RowState {
    match krate.status {
        CrateStatus::NotApplicable => RowState::NotApplicable,
        CrateStatus::Ok | CrateStatus::Unknown if krate.locked.is_some() => RowState::Observed,
        CrateStatus::Ok | CrateStatus::Unknown => RowState::Unknown,
    }
}

/// A non-world subject: the state of its one row.
fn row_conformity(row: &Row) -> Conformity {
    match declared_state(row).0 {
        RowState::Conforms => Conformity::Conforms,
        RowState::Drift => Conformity::Drift,
        RowState::NotDeclared => Conformity::NotDeclared,
        _ => Conformity::Unknown,
    }
}

/// Why the installed fact of a tool row could not be established, if it
/// could not: the probe failed, or the manager could not enumerate the row.
fn installed_failure(row: &Row) -> Option<String> {
    if row.observation_status == ReporterStatus::ManagerFailed {
        let cause = row
            .installed_probe_error
            .as_deref()
            .or(row.upstream_error.as_deref())
            .unwrap_or("the manager could not enumerate this row");
        return Some(format!("manager-failed: {cause}"));
    }
    row.installed_probe_error.clone()
}

/// The state of a row with a declared comparison, and why when UNKNOWN
/// (module table). `observation_status` and the upstream side do not enter.
fn declared_state(row: &Row) -> (RowState, Option<String>) {
    if let Some(cause) = installed_failure(row) {
        return (RowState::Unknown, Some(cause));
    }
    match row.comparison_declared {
        DeclaredComparison::Conforms => (RowState::Conforms, None),
        DeclaredComparison::Violates => (RowState::Drift, None),
        DeclaredComparison::NoDeclaration => (RowState::NotDeclared, None),
        DeclaredComparison::Unknown => {
            let stated: Vec<String> = row
                .comparison_declared_reasons
                .iter()
                .map(|r| r.as_str().map_or_else(|| r.to_string(), str::to_string))
                .collect();
            (
                RowState::Unknown,
                Some(if stated.is_empty() {
                    "the declared comparison could not be established".into()
                } else {
                    stated.join("; ")
                }),
            )
        }
    }
}

fn reason(row: &Row) -> Option<String> {
    row.upstream_error
        .clone()
        .or_else(|| row.installed_probe_error.clone())
        .or_else(|| {
            (row.observation_status != ReporterStatus::Ok)
                .then(|| format!("observation_status {:?}", row.observation_status))
        })
}

fn tool_row(
    row: &Row,
    installed: Option<Fact>,
    declared: Option<Fact>,
    latest: Option<Fact>,
) -> DependencyRow {
    let (state, reason) = declared_state(row);
    DependencyRow {
        row_id: row.id.clone(),
        kind: RowKind::Tool,
        name: row.id.clone(),
        location: Some(row.resolved_location.clone()),
        installed,
        declared,
        latest,
        state,
        observation_status: row.observation_status,
        comparison_declared: Some(row.comparison_declared),
        comparison_upstream: Some(row.comparison_upstream),
        reason,
        per_root: Vec::new(),
    }
}

fn package_row(world: &str, declaration: &Declaration, now: Timestamp) -> DependencyRow {
    let at = super::report::iso_utc(&declaration.observed_at).unwrap_or(now);
    let (state, reason) = if !declaration.expected_installed {
        (
            RowState::NotApplicable,
            Some(format!(
                "not expected in this environment ({})",
                declaration.environment_origin
            )),
        )
    } else if declaration.installed_version.is_none() {
        (
            RowState::Unknown,
            Some(declaration.upstream_error.clone().unwrap_or_else(|| {
                "declared, but no installed version was observed in this world's environment".into()
            })),
        )
    } else {
        (RowState::Observed, None)
    };
    DependencyRow {
        row_id: format!("{world}/{}", declaration.name),
        kind: RowKind::Package,
        name: declaration.name.clone(),
        location: None,
        installed: fact(
            declaration.installed_version.as_deref(),
            SourceKind::LocalInspection,
            "world environment",
            at,
        ),
        declared: fact(
            Some(&declaration.declared_specifier),
            SourceKind::Declaration,
            &declaration.declaration_source,
            at,
        ),
        latest: latest(
            declaration.latest_observed_version.as_deref(),
            declaration.upstream_note.as_deref(),
            at,
            declaration.cache_age_seconds,
        ),
        state,
        observation_status: declaration.observation_status,
        comparison_declared: None,
        comparison_upstream: Some(declaration.comparison_upstream),
        reason,
        per_root: Vec::new(),
    }
}

fn fact(value: Option<&str>, kind: SourceKind, reference: &str, at: Timestamp) -> Option<Fact> {
    let value = value.filter(|v| !v.trim().is_empty())?;
    Some(Fact {
        value: value.to_string(),
        source: FactSource {
            kind,
            reference: if reference.trim().is_empty() {
                "reporter".into()
            } else {
                reference.into()
            },
        },
        as_of: at,
    })
}

fn installed(row: &Row, at: Timestamp) -> Option<Fact> {
    fact(
        row.installed_version.as_deref(),
        SourceKind::LocalInspection,
        &row.resolved_location,
        at,
    )
}

/// The declared constraints as one fact: `<source>[ <field>]=<value>` (or the
/// source alone when the constraint is a whole block), joined.
fn declared(row: &Row, at: Timestamp) -> Option<Fact> {
    if row.declared_constraints.is_empty() {
        return None;
    }
    let value = row
        .declared_constraints
        .iter()
        .map(|c| match &c.value {
            Some(value) => format!("{}={value}", c.source),
            None => c.source.clone(),
        })
        .collect::<Vec<_>>()
        .join("; ");
    let reference = row
        .declared_constraints
        .iter()
        .map(|c| format!("{} {}", c.source, c.field))
        .collect::<Vec<_>>()
        .join("; ");
    fact(Some(&value), SourceKind::Declaration, &reference, at)
}

fn latest(
    value: Option<&str>,
    note: Option<&str>,
    at: Timestamp,
    cache_age: Option<f64>,
) -> Option<Fact> {
    let as_of = match cache_age {
        Some(age) if age > 0.0 => {
            Timestamp::from_millis(at.as_millis().saturating_sub((age * 1_000.0) as u64))
        }
        _ => at,
    };
    fact(
        value,
        SourceKind::UpstreamRegistry,
        note.unwrap_or("upstream"),
        as_of,
    )
}

/// The host subject: every host-global row of this document, merged with the
/// rows (and other roots' declared verdicts) already held.
fn host_outcome(
    document: &Document,
    env: RootKey,
    root: &Path,
    subject_guards: &[&str],
    previous: Option<&Current>,
    now: Timestamp,
) -> Outcome {
    let root_prefix = root.to_string_lossy().replace('/', "\\").to_lowercase();
    let mut held: Vec<DependencyRow> = previous
        .and_then(|current| current.subject(&host_key()))
        .map(|subject| subject.rows.clone())
        .unwrap_or_default();
    for row in &document.observations {
        let location = row.resolved_location.replace('/', "\\");
        let scoped = row.world_state.is_some()
            || row.cargo_state.is_some()
            || subject_guards.contains(&row.id.as_str())
            || crate::change::worlds().contains(&row.id.as_str())
            || location.starts_with('%')
            || location.to_lowercase().starts_with(&root_prefix);
        if scoped {
            continue;
        }
        let at = super::report::iso_utc(&row.observed_at).unwrap_or(now);
        let declared = declared(row, at);
        let mut fresh = tool_row(
            row,
            installed(row, at),
            None,
            latest(
                row.latest_observed_version.as_deref(),
                row.upstream_note.as_deref(),
                at,
                row.cache_age_seconds,
            ),
        );
        let failure = installed_failure(row);
        fresh.state = if failure.is_some() {
            RowState::Unknown
        } else {
            RowState::Observed
        };
        fresh.reason = failure;
        fresh.comparison_declared = None;
        let this_root = RootDeclared {
            root: env.as_str().into(),
            declared,
            comparison_declared: row.comparison_declared,
            state: declared_state(row).0,
            as_of: at,
        };
        match held
            .iter_mut()
            .find(|known| known.row_id == fresh.row_id && known.location == fresh.location)
        {
            Some(known) => {
                let mut per_root = std::mem::take(&mut known.per_root);
                per_root.retain(|entry| entry.root != this_root.root);
                per_root.push(this_root);
                per_root.sort_by(|a, b| a.root.cmp(&b.root));
                *known = DependencyRow { per_root, ..fresh };
            }
            None => held.push(DependencyRow {
                per_root: vec![this_root],
                ..fresh
            }),
        }
    }
    held.sort_by(|a, b| (&a.row_id, &a.location).cmp(&(&b.row_id, &b.location)));
    // The host's conformity summarizes its rows' declared verdicts over every
    // root: any DRIFT, else any UNKNOWN, else any CONFORMS, else NOT_DECLARED.
    let states: Vec<RowState> = held
        .iter()
        .flat_map(|row| row.per_root.iter().map(|e| e.state))
        .collect();
    let conformity = if states.contains(&RowState::Drift) {
        Conformity::Drift
    } else if states.contains(&RowState::Unknown) {
        Conformity::Unknown
    } else if states.contains(&RowState::Conforms) {
        Conformity::Conforms
    } else {
        Conformity::NotDeclared
    };
    if held.is_empty() {
        return Outcome::Unobserved(ObserverError::new(
            ObserverErrorCode::NotReported,
            "the Reporter reported no host-global row",
            now,
        ));
    }
    Outcome::Observed(ObservedFacts {
        installed: None,
        declared: None,
        latest: None,
        conformity,
        source_identity: None,
        rows: held,
        world_checks: None,
    })
}
