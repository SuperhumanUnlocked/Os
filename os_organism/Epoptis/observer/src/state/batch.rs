//! Generation transitions, pure: each takes the current generation and returns
//! the next complete one, or refuses and changes nothing. The store writes what
//! they return; nothing here touches a file.

use std::collections::BTreeSet;
use std::fmt;

use super::freshness::FreshnessPolicy;
use super::model::{
    Activity, Applicability, Attempt, AttemptOutcome, AttemptStatus, Conformity, Coverage, Current,
    DATABASE_GUARD, DatabaseRow, DependencyRow, Fact, Freshness, ObserverError, ObserverErrorCode,
    Pause, PauseReason, READABLE_SCHEMA_VERSIONS, Recovery, RecoveryState, SCHEMA_VERSION,
    SourceKind, StaleReason, Subject, SubjectKey, SubjectStatus, WorldChecks, Writer,
};
use crate::timestamp::Timestamp;

/// A subject selected for a batch, with its identity.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubjectDescriptor {
    pub key: SubjectKey,
    pub host_id: String,
    pub environment_aliases: Vec<String>,
    pub client_refs: Option<Vec<String>>,
}

/// What a batch learned about one selected subject.
#[derive(Debug, Clone, PartialEq, Eq)]
#[expect(
    clippy::large_enum_variant,
    reason = "outcomes live one batch long in one Vec; boxing would only add indirection"
)]
pub enum Outcome {
    /// Qualified collector facts.
    Observed(ObservedFacts),
    /// The collector stated, qualified, that the guard does not apply here.
    NotApplicable,
    /// Nothing usable: the Observer records UNKNOWN (no earlier success) or
    /// STALE (earlier facts kept as historical) with its own error.
    Unobserved(ObserverError),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ObservedFacts {
    pub installed: Option<Fact>,
    pub declared: Option<Fact>,
    pub latest: Option<Fact>,
    /// The collector's verdict; CONFORMS or DRIFT needs installed and
    /// declared, or dependency rows carrying the verdicts.
    pub conformity: Conformity,
    /// The identity of the subject's defining files when the facts were
    /// collected, attached by the coordinator (not the collector).
    pub source_identity: Option<String>,
    /// The subject's dependency rows (replacing the previous ones).
    pub rows: Vec<DependencyRow>,
    /// A uv world's three checks (replacing the previous ones); `None` for
    /// every other subject.
    pub world_checks: Option<WorldChecks>,
    /// The Database Guard's subject only: one row per store of this
    /// observation, merged per role (see `merge_database`); empty for every
    /// other subject.
    pub database_rows: Vec<DatabaseRow>,
}

/// Why a transition was refused. Nothing was committed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum BatchRefusal {
    Paused(PauseReason),
    AttemptRunning(String),
    NoRunningAttempt,
    EmptySelection,
    EmptyIdentity(String),
    DuplicateSelection(SubjectKey),
    HostConflict {
        key: SubjectKey,
        known: String,
        given: String,
    },
    DuplicateOutcome(SubjectKey),
    ExtraOutcome(SubjectKey),
    MissingOutcome(SubjectKey),
    Unqualified {
        key: SubjectKey,
        reason: String,
    },
}

impl fmt::Display for BatchRefusal {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Paused(reason) => write!(f, "state is AUTO_PAUSED ({})", reason.as_str()),
            Self::AttemptRunning(id) => write!(f, "attempt {id} is still RUNNING"),
            Self::NoRunningAttempt => write!(f, "no attempt is RUNNING"),
            Self::EmptySelection => write!(f, "the selection is empty"),
            Self::EmptyIdentity(what) => write!(f, "selection: {what} is empty"),
            Self::DuplicateSelection(key) => write!(f, "{key} is selected twice"),
            Self::HostConflict { key, known, given } => {
                write!(f, "{key} is on host {known}, not {given}")
            }
            Self::DuplicateOutcome(key) => write!(f, "{key} has two outcomes"),
            Self::ExtraOutcome(key) => write!(f, "{key} has an outcome but was not selected"),
            Self::MissingOutcome(key) => write!(f, "{key} was selected but has no outcome"),
            Self::Unqualified { key, reason } => write!(f, "{key}: unqualified outcome: {reason}"),
        }
    }
}

impl std::error::Error for BatchRefusal {}

/// The next generation after `prev` with a new attempt RUNNING over `selection`.
/// New subjects enter with no facts; selected ones become `RUNNING`.
pub fn begin(
    prev: &Current,
    selection: &[SubjectDescriptor],
    policy: &FreshnessPolicy,
    now: Timestamp,
) -> Result<Current, BatchRefusal> {
    writable(prev)?;
    if let Some(attempt) = &prev.last_attempt
        && attempt.outcome == AttemptOutcome::Running
    {
        return Err(BatchRefusal::AttemptRunning(attempt.id.clone()));
    }
    if selection.is_empty() {
        return Err(BatchRefusal::EmptySelection);
    }
    let mut next = prev.clone();
    let mut seen = BTreeSet::new();
    for descriptor in selection {
        let key = &descriptor.key;
        for (what, value) in [
            ("guard", &key.guard),
            ("physical_id", &key.physical_id),
            ("host_id", &descriptor.host_id),
        ] {
            if value.trim().is_empty() {
                return Err(BatchRefusal::EmptyIdentity(format!("{what} of {key}")));
            }
        }
        if !seen.insert(key.clone()) {
            return Err(BatchRefusal::DuplicateSelection(key.clone()));
        }
        match next.subjects.iter_mut().find(|s| s.key() == *key) {
            Some(subject) => {
                if subject.host_id != descriptor.host_id {
                    return Err(BatchRefusal::HostConflict {
                        key: key.clone(),
                        known: subject.host_id.clone(),
                        given: descriptor.host_id.clone(),
                    });
                }
                subject.environment_aliases = descriptor.environment_aliases.clone();
                subject.client_refs = descriptor.client_refs.clone();
                subject.activity = Activity::Running;
            }
            None => next
                .subjects
                .push(new_subject(descriptor, Activity::Running)),
        }
    }
    let scope: Vec<SubjectKey> = selection.iter().map(|d| d.key.clone()).collect();
    next.last_attempt = Some(Attempt {
        id: format!("attempt-{}", prev.generation + 1),
        per_subject_status: statuses(&scope, |_| AttemptStatus::Running),
        scope,
        outcome: AttemptOutcome::Running,
        started_at: now,
        finished_at: None,
    });
    Ok(advance(next, policy, now))
}

/// The next generation after `prev` with its RUNNING attempt finished by
/// `outcomes`: exactly one per selected subject, each qualified.
pub fn complete(
    prev: &Current,
    outcomes: &[(SubjectKey, Outcome)],
    policy: &FreshnessPolicy,
    now: Timestamp,
) -> Result<Current, BatchRefusal> {
    writable(prev)?;
    let attempt = match &prev.last_attempt {
        Some(attempt) if attempt.outcome == AttemptOutcome::Running => attempt,
        _ => return Err(BatchRefusal::NoRunningAttempt),
    };
    let scope: BTreeSet<&SubjectKey> = attempt.scope.iter().collect();
    let mut given = BTreeSet::new();
    for (key, outcome) in outcomes {
        if !given.insert(key) {
            return Err(BatchRefusal::DuplicateOutcome(key.clone()));
        }
        if !scope.contains(key) {
            return Err(BatchRefusal::ExtraOutcome(key.clone()));
        }
        qualify(key, outcome, now)?;
    }
    if let Some(missing) = attempt.scope.iter().find(|key| !given.contains(key)) {
        return Err(BatchRefusal::MissingOutcome(missing.clone()));
    }

    let mut next = prev.clone();
    for (key, outcome) in outcomes {
        let subject = next
            .subjects
            .iter_mut()
            .find(|s| s.key() == *key)
            .expect("begin put every scope member into the subjects");
        match outcome {
            Outcome::Observed(facts) if subject.guard == DATABASE_GUARD => {
                subject.applicability = Applicability::Applicable;
                subject.installed = None;
                subject.declared = None;
                subject.latest = None;
                subject.rows = Vec::new();
                subject.world_checks = None;
                subject.historical = false;
                subject.dirty = false;
                subject.stale_reason = None;
                subject.source_identity = facts.source_identity.clone();
                merge_database(subject, &facts.database_rows);
                subject.conformity = database_conformity(&subject.database_rows);
                subject.last_success_at = Some(now);
                subject.activity = Activity::Idle;
                subject.error = None;
            }
            Outcome::Observed(facts) => {
                subject.applicability = Applicability::Applicable;
                subject.installed = facts.installed.clone();
                subject.declared = facts.declared.clone();
                subject.latest = facts.latest.clone();
                subject.historical = false;
                subject.dirty = false;
                subject.stale_reason = None;
                subject.source_identity = facts.source_identity.clone();
                subject.rows = facts.rows.clone();
                subject.world_checks = facts.world_checks.clone();
                subject.last_success_at = Some(now);
                subject.conformity = facts.conformity;
                subject.activity = Activity::Idle;
                subject.error = None;
            }
            Outcome::NotApplicable => {
                subject.applicability = Applicability::NotApplicable;
                subject.installed = None;
                subject.declared = None;
                subject.latest = None;
                subject.rows = Vec::new();
                subject.world_checks = None;
                subject.database_rows = Vec::new();
                subject.historical = false;
                subject.dirty = false;
                subject.stale_reason = None;
                subject.last_success_at = Some(now);
                subject.conformity = Conformity::Unknown;
                subject.activity = Activity::Idle;
                subject.error = None;
            }
            Outcome::Unobserved(error) => fail(subject, error.clone()),
        }
    }
    let succeeded = |key: &SubjectKey| {
        outcomes
            .iter()
            .find(|(k, _)| k == key)
            .is_some_and(|(_, outcome)| !matches!(outcome, Outcome::Unobserved(_)))
    };
    let attempt = next.last_attempt.as_mut().expect("checked above");
    let ok = attempt.scope.iter().filter(|key| succeeded(key)).count();
    attempt.per_subject_status = statuses(&attempt.scope, |key| {
        if succeeded(key) {
            AttemptStatus::Succeeded
        } else {
            AttemptStatus::Failed
        }
    });
    attempt.outcome = match ok {
        0 => AttemptOutcome::Failed,
        n if n == attempt.scope.len() => AttemptOutcome::Succeeded,
        _ => AttemptOutcome::Partial,
    };
    attempt.finished_at = Some(now);
    Ok(advance(next, policy, now))
}

/// Start recovery of a generation whose attempt is still RUNNING: the attempt
/// becomes INTERRUPTED, its subjects FAILED with an Observer error, and the
/// state AUTO_PAUSED, durably, until `rebuild-state`.
pub fn interrupt(prev: &Current, policy: &FreshnessPolicy, now: Timestamp) -> Current {
    let mut next = prev.clone();
    let Some(attempt) = next.last_attempt.as_mut() else {
        return next;
    };
    let id = attempt.id.clone();
    for status in &mut attempt.per_subject_status {
        if status.status == AttemptStatus::Running {
            status.status = AttemptStatus::Interrupted;
        }
    }
    attempt.outcome = AttemptOutcome::Interrupted;
    attempt.finished_at = Some(now);
    let scope = attempt.scope.clone();
    for subject in next
        .subjects
        .iter_mut()
        .filter(|s| scope.contains(&s.key()) && s.activity == Activity::Running)
    {
        let error = ObserverError::new(
            ObserverErrorCode::AttemptInterrupted,
            format!("the Observer stopped while {id} was RUNNING"),
            now,
        );
        fail(subject, error);
    }
    next.recovery = Recovery::paused(Pause {
        reason: PauseReason::InterruptedAttempt,
        detail: format!("{id} was RUNNING when the previous Observer stopped"),
        since: now,
    });
    advance(next, policy, now)
}

/// The next generation with every subject of `marks` dirty (STALE, never FRESH)
/// and QUEUED for re-observation, with the reason. A subject not yet known enters
/// with no facts. A subject that is already dirty and QUEUED or RUNNING is left
/// as it is, so a burst of hints persists once: `None` when nothing changed.
pub fn mark(
    prev: &Current,
    marks: &[(SubjectDescriptor, StaleReason)],
    policy: &FreshnessPolicy,
    now: Timestamp,
) -> Result<Option<Current>, BatchRefusal> {
    writable(prev)?;
    let mut next = prev.clone();
    let mut changed = false;
    for (descriptor, reason) in marks {
        let subject = match next.subjects.iter_mut().find(|s| s.key() == descriptor.key) {
            Some(subject) => subject,
            None => {
                next.subjects
                    .push(new_subject(descriptor, Activity::Queued));
                next.subjects.last_mut().expect("just pushed")
            }
        };
        let settled = subject.dirty
            && matches!(subject.activity, Activity::Queued | Activity::Running)
            && subject.stale_reason.is_some();
        if settled {
            continue;
        }
        subject.dirty = true;
        subject.stale_reason = Some(reason.clone());
        if subject.activity != Activity::Running {
            subject.activity = Activity::Queued;
        }
        changed = true;
    }
    Ok(changed.then(|| advance(next, policy, now)))
}

/// The next generation with each known subject of `keys` recorded as not
/// observable now (its defining files did not settle): facts kept as historical,
/// conformity UNKNOWN, FAILED with the Observer's error, dirty with `reason`.
/// Never pauses. `None` when no key names a known subject.
pub fn mark_unobservable(
    prev: &Current,
    keys: &[SubjectKey],
    reason: &StaleReason,
    error: &ObserverError,
    policy: &FreshnessPolicy,
    now: Timestamp,
) -> Result<Option<Current>, BatchRefusal> {
    writable(prev)?;
    let mut next = prev.clone();
    let mut changed = false;
    for subject in next.subjects.iter_mut().filter(|s| keys.contains(&s.key())) {
        fail(subject, error.clone());
        subject.dirty = true;
        subject.stale_reason = Some(reason.clone());
        changed = true;
    }
    Ok(changed.then(|| advance(next, policy, now)))
}

/// A fresh, empty generation for `rebuild-state`, numbered after `previous`.
pub fn rebuilt(instance: &str, previous: Option<u64>, now: Timestamp) -> Current {
    Current {
        generation: previous.unwrap_or(0) + 1,
        committed_at: Some(now),
        ..Current::empty(instance)
    }
}

/// Structural checks a parsed `current.json` must pass beyond its types.
pub fn validate(current: &Current) -> Result<(), String> {
    if !READABLE_SCHEMA_VERSIONS.contains(&current.schema_version) {
        return Err(format!("schema_version {}", current.schema_version));
    }
    if current.schema_version == 3 && current.subjects.iter().any(|s| s.world_checks.is_some()) {
        return Err(format!(
            "schema_version {} has no world_checks",
            current.schema_version
        ));
    }
    if current.schema_version != SCHEMA_VERSION
        && current.subjects.iter().any(|s| !s.database_rows.is_empty())
    {
        return Err(format!(
            "schema_version {} has no database_rows",
            current.schema_version
        ));
    }
    if current.generation == 0 || current.committed_at.is_none() {
        return Err("a written generation has generation >= 1 and committed_at".into());
    }
    match (&current.recovery.state, &current.recovery.pause) {
        (RecoveryState::Normal, None) | (RecoveryState::AutoPaused, Some(_)) => {}
        _ => return Err("recovery.pause must be set exactly when AUTO_PAUSED".into()),
    }
    let keys: Vec<SubjectKey> = current.subjects.iter().map(Subject::key).collect();
    if keys.windows(2).any(|pair| pair[0] >= pair[1]) {
        return Err("subjects are not sorted by (guard, physical_id) or repeat one".into());
    }
    for subject in &current.subjects {
        database_shape(subject)?;
        let coverage = Coverage::of(
            subject.installed.is_some(),
            subject.declared.is_some(),
            subject.latest.is_some(),
        );
        if coverage != subject.coverage {
            return Err(format!(
                "{}: coverage disagrees with its facts",
                subject.key()
            ));
        }
        for (slot, fact, kind) in [
            ("installed", &subject.installed, SourceKind::LocalInspection),
            ("declared", &subject.declared, SourceKind::Declaration),
            ("latest", &subject.latest, SourceKind::UpstreamRegistry),
        ] {
            if let Some(fact) = fact
                && fact.source.kind != kind
            {
                return Err(format!(
                    "{}: {slot} has source kind {:?}",
                    subject.key(),
                    fact.source.kind
                ));
            }
        }
    }
    if let Some(attempt) = &current.last_attempt {
        let unique: BTreeSet<&SubjectKey> = attempt.scope.iter().collect();
        if attempt.scope.is_empty() || unique.len() != attempt.scope.len() {
            return Err(format!(
                "{}: scope is empty or repeats a subject",
                attempt.id
            ));
        }
        if let Some(key) = attempt.scope.iter().find(|key| !keys.contains(key)) {
            return Err(format!(
                "{}: scope member {key} is not a subject",
                attempt.id
            ));
        }
        let listed: Vec<SubjectKey> = attempt
            .per_subject_status
            .iter()
            .map(|s| SubjectKey {
                guard: s.guard.clone(),
                physical_id: s.physical_id.clone(),
            })
            .collect();
        if listed != attempt.scope {
            return Err(format!(
                "{}: per_subject_status does not follow scope",
                attempt.id
            ));
        }
    }
    Ok(())
}

fn new_subject(descriptor: &SubjectDescriptor, activity: Activity) -> Subject {
    Subject {
        physical_id: descriptor.key.physical_id.clone(),
        host_id: descriptor.host_id.clone(),
        environment_aliases: descriptor.environment_aliases.clone(),
        client_refs: descriptor.client_refs.clone(),
        guard: descriptor.key.guard.clone(),
        applicability: Applicability::Applicable,
        installed: None,
        declared: None,
        latest: None,
        historical: false,
        dirty: false,
        stale_reason: None,
        source_identity: None,
        last_success_at: None,
        conformity: Conformity::Unknown,
        freshness: Freshness::Unknown,
        activity,
        coverage: Coverage::None,
        error: None,
        world_checks: None,
        rows: Vec::new(),
        database_rows: Vec::new(),
    }
}

fn writable(prev: &Current) -> Result<(), BatchRefusal> {
    match &prev.recovery.pause {
        Some(pause) => Err(BatchRefusal::Paused(pause.reason)),
        None => Ok(()),
    }
}

/// A failed subject: facts kept as historical (never FRESH), last success kept,
/// conformity UNKNOWN, the Observer's error recorded.
fn fail(subject: &mut Subject, error: ObserverError) {
    subject.historical =
        subject.installed.is_some() || subject.declared.is_some() || subject.latest.is_some();
    // The Database Guard's rows: each one's facts kept as historical.
    for row in &mut subject.database_rows {
        row.historical = row.observed_at.is_some();
    }
    subject.conformity = Conformity::Unknown;
    subject.activity = Activity::Failed;
    subject.error = Some(error);
}

/// An Observed outcome must state at least one fact or row, every fact
/// well-formed, from the source kind of its slot and not from the future, and
/// CONFORMS/DRIFT only with both installed and declared, or with rows.
fn qualify(key: &SubjectKey, outcome: &Outcome, now: Timestamp) -> Result<(), BatchRefusal> {
    let Outcome::Observed(facts) = outcome else {
        return Ok(());
    };
    let refuse = |reason: String| {
        Err(BatchRefusal::Unqualified {
            key: key.clone(),
            reason,
        })
    };
    let slots = [
        ("installed", &facts.installed, SourceKind::LocalInspection),
        ("declared", &facts.declared, SourceKind::Declaration),
        ("latest", &facts.latest, SourceKind::UpstreamRegistry),
    ];
    if key.guard == DATABASE_GUARD {
        return qualify_database(facts, now).or_else(refuse);
    }
    if !facts.database_rows.is_empty() {
        return refuse(format!("database_rows on a {} subject", key.guard));
    }
    if slots.iter().all(|(_, fact, _)| fact.is_none()) && facts.rows.is_empty() {
        return refuse("no fact and no row; use an Observer error outcome instead".into());
    }
    for row in &facts.rows {
        for (slot, fact) in [
            ("installed", &row.installed),
            ("declared", &row.declared),
            ("latest", &row.latest),
        ] {
            if let Some(fact) = fact
                && fact.as_of > now
            {
                return refuse(format!(
                    "row {} {slot}: as_of {} is after {now}",
                    row.row_id, fact.as_of
                ));
            }
        }
    }
    for (slot, fact, kind) in slots {
        let Some(fact) = fact else { continue };
        if fact.value.trim().is_empty() {
            return refuse(format!("{slot}: empty value"));
        }
        if fact.source.reference.trim().is_empty() {
            return refuse(format!("{slot}: empty source reference"));
        }
        if fact.source.kind != kind {
            return refuse(format!(
                "{slot}: source kind {:?}, expected {kind:?}",
                fact.source.kind
            ));
        }
        if fact.as_of > now {
            return refuse(format!("{slot}: as_of {} is after {now}", fact.as_of));
        }
    }
    if matches!(facts.conformity, Conformity::Conforms | Conformity::Drift)
        && (facts.installed.is_none() || facts.declared.is_none())
        && facts.rows.is_empty()
    {
        return refuse(format!(
            "{:?} needs both installed and declared, or rows",
            facts.conformity
        ));
    }
    Ok(())
}

fn statuses(
    scope: &[SubjectKey],
    status: impl Fn(&SubjectKey) -> AttemptStatus,
) -> Vec<SubjectStatus> {
    scope
        .iter()
        .map(|key| SubjectStatus {
            guard: key.guard.clone(),
            physical_id: key.physical_id.clone(),
            status: status(key),
        })
        .collect()
}

/// Number, stamp and normalize a generation: sorted subjects, derived
/// coverage, every subject's freshness evaluated at `now` against its own
/// facts' clocks.
fn advance(mut next: Current, policy: &FreshnessPolicy, now: Timestamp) -> Current {
    next.schema_version = SCHEMA_VERSION;
    next.writer = Writer::this_build();
    next.generation += 1;
    next.committed_at = Some(now);
    next.subjects.sort_by_key(Subject::key);
    for subject in &mut next.subjects {
        subject.coverage = Coverage::of(
            subject.installed.is_some(),
            subject.declared.is_some(),
            subject.latest.is_some(),
        );
        let dirty = subject.dirty;
        for row in &mut subject.database_rows {
            row.freshness = if row.observed_at.is_none() {
                Freshness::Unknown
            } else if row.historical || dirty {
                Freshness::Stale
            } else {
                Freshness::Fresh
            };
        }
        subject.freshness = policy.subject(subject, now);
    }
    next
}

/// The Database Guard's per-role transitions. A role read successfully
/// replaces its row. A role whose read failed keeps its last facts as
/// historical with the new error -- their conformity UNKNOWN when the source
/// binding or the store file changed (a rebind) -- or enters without facts
/// (UNKNOWN). A role this observation does not name keeps its facts as
/// historical, conformity UNKNOWN on a rebind.
fn merge_database(subject: &mut Subject, rows: &[DatabaseRow]) {
    let binding = rows.first().map(|row| row.binding.clone());
    for new in rows {
        match subject
            .database_rows
            .iter_mut()
            .find(|row| row.role == new.role)
        {
            Some(old) if new.error.is_some() => {
                let rebound = old.binding != new.binding
                    || matches!((&old.identity, &new.identity), (Some(a), Some(b))
                        if (a.volume, a.file_id) != (b.volume, b.file_id));
                old.historical = old.observed_at.is_some();
                old.error = new.error.clone();
                if rebound || old.observed_at.is_none() {
                    old.conformity = Conformity::Unknown;
                }
            }
            Some(old) => *old = new.clone(),
            None => subject.database_rows.push(new.clone()),
        }
    }
    for old in subject
        .database_rows
        .iter_mut()
        .filter(|old| !rows.iter().any(|new| new.role == old.role))
    {
        old.historical = old.observed_at.is_some();
        if binding
            .as_ref()
            .is_some_and(|binding| *binding != old.binding)
        {
            old.conformity = Conformity::Unknown;
        }
    }
    subject.database_rows.sort_by(|a, b| a.role.cmp(&b.role));
}

/// The subject's verdict from its rows: any DRIFT is DRIFT, all CONFORMS is
/// CONFORMS, anything else UNKNOWN.
fn database_conformity(rows: &[DatabaseRow]) -> Conformity {
    if rows.iter().any(|row| row.conformity == Conformity::Drift) {
        Conformity::Drift
    } else if !rows.is_empty()
        && rows
            .iter()
            .all(|row| row.conformity == Conformity::Conforms)
    {
        Conformity::Conforms
    } else {
        Conformity::Unknown
    }
}

/// A Database Guard Observed outcome: database rows only, each role once, a
/// failed role without facts, no time from the future.
fn qualify_database(facts: &ObservedFacts, now: Timestamp) -> Result<(), String> {
    if facts.installed.is_some()
        || facts.declared.is_some()
        || facts.latest.is_some()
        || !facts.rows.is_empty()
        || facts.world_checks.is_some()
    {
        return Err("a database subject states database_rows only".into());
    }
    if facts.database_rows.is_empty() {
        return Err("no database row; use an Observer error outcome instead".into());
    }
    let mut roles = BTreeSet::new();
    for row in &facts.database_rows {
        if row.role.trim().is_empty() || !roles.insert(row.role.as_str()) {
            return Err(format!(
                "database row role {:?} is empty or repeated",
                row.role
            ));
        }
        if row.historical {
            return Err(format!("{}: a new observation is not historical", row.role));
        }
        if row.error.is_some()
            && (row.observed_at.is_some() || row.conformity != Conformity::Unknown)
        {
            return Err(format!(
                "{}: a failed read states no observed facts",
                row.role
            ));
        }
        if row.observed_at.is_some_and(|at| at > now) {
            return Err(format!("{}: observed_at is after {now}", row.role));
        }
        if row.conformity == Conformity::NotDeclared {
            return Err(format!(
                "{}: a store is CONFORMS, DRIFT or UNKNOWN",
                row.role
            ));
        }
    }
    Ok(())
}

/// The database fields of a parsed subject: only the Database Guard's subject
/// carries `database_rows` (sorted by role, each once), and that subject no
/// Dependency facts.
fn database_shape(subject: &Subject) -> Result<(), String> {
    if subject.guard != DATABASE_GUARD {
        return if subject.database_rows.is_empty() {
            Ok(())
        } else {
            Err(format!(
                "{}: database_rows on a non-database subject",
                subject.key()
            ))
        };
    }
    if subject.installed.is_some()
        || subject.declared.is_some()
        || subject.latest.is_some()
        || !subject.rows.is_empty()
        || subject.world_checks.is_some()
    {
        return Err(format!(
            "{}: a database subject carries Dependency facts",
            subject.key()
        ));
    }
    if subject
        .database_rows
        .windows(2)
        .any(|pair| pair[0].role >= pair[1].role)
    {
        return Err(format!(
            "{}: database_rows are not sorted by role or repeat one",
            subject.key()
        ));
    }
    Ok(())
}
