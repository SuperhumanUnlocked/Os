//! One running Observer instance: the store, the ChangeSource, the Coordinator
//! and the schedule, stepped by the binary's loop. Every step returns the terminal
//! lines it produced (already rate-limited).

use std::time::Instant;

use crate::change::{Change, ChangeSource, RootKey, ScopeCoverage, key_identity};
use crate::console::{LineKind, RateLimiter};
use crate::coordinator::{Coordinator, Notice, Trigger};
use crate::schedule::{self, LocalClock};
use crate::state::Store;
use crate::state::model::{Cadence, ScheduleEntry, StaleCode, SubjectKey};
use crate::timestamp::Timestamp;

/// Watch coverage: scopes and roots, distinct directories watched / absent /
/// lost, and scopes without coverage.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, serde::Serialize)]
pub struct WatchCounts {
    pub scopes: usize,
    pub roots: usize,
    pub watched: usize,
    pub absent: usize,
    pub lost: usize,
    pub uncovered: usize,
}

pub struct Runner {
    pub store: Store,
    pub source: ChangeSource,
    pub coordinator: Coordinator,
    lines: RateLimiter,
    clock: Box<dyn LocalClock>,
    /// The database guard's only environment ([`crate::control::own_environment`]).
    own: Option<RootKey>,
    /// [`crate::control::DATABASE_SCANS_ENABLED`]; tests may set it.
    database_scans: bool,
    /// [`crate::control::DATABASE_SCHEDULES_ENABLED`]; tests may set it.
    database_schedules: bool,
}

impl Runner {
    pub fn new(
        store: Store,
        source: ChangeSource,
        coordinator: Coordinator,
        clock: Box<dyn LocalClock>,
    ) -> Self {
        Self {
            store,
            source,
            coordinator,
            lines: RateLimiter::new(RateLimiter::INTERVAL),
            clock,
            own: None,
            database_scans: crate::control::DATABASE_SCANS_ENABLED,
            database_schedules: crate::control::DATABASE_SCHEDULES_ENABLED,
        }
    }

    /// This instance's own environment, from its own configuration: the only
    /// target of the database guard. Without one every database request is
    /// refused `NOT_CONFIGURED`.
    #[must_use]
    pub fn with_own_environment(mut self, own: Option<RootKey>) -> Self {
        self.own = own;
        self
    }

    pub fn own_environment(&self) -> Option<RootKey> {
        self.own
    }

    #[cfg(test)]
    pub(crate) fn set_database_switches(&mut self, scans: bool, schedules: bool) {
        self.database_scans = scans;
        self.database_schedules = schedules;
    }

    /// Whether `entry` of `schedule.json` may come due: every Dependency
    /// entry; a database entry only for the own environment and only while
    /// database schedules are enabled (never queued, never advanced otherwise).
    fn schedulable(&self, entry: &ScheduleEntry) -> bool {
        entry.guard_id != crate::control::DATABASE_GUARD
            || (self.database_schedules
                && self.own.map(RootKey::as_str) == Some(entry.physical_environment_id.as_str()))
    }

    /// A database request's target: the own environment when the scope is
    /// `all` or names it, and only while the switch of the request's kind is
    /// on (a schedule: schedules; a scan or recovery: scans); else the refusal
    /// (NOT_CONFIGURED, FOREIGN_SCOPE, then GUARD_NOT_ENABLED).
    #[expect(
        clippy::result_large_err,
        reason = "the refusal is the answer itself, built and sent once per request"
    )]
    fn database_target(
        &self,
        request: &crate::control::Request,
        me: &crate::control::Instance,
    ) -> Result<RootKey, crate::control::Answer> {
        use crate::control::{Action, DATABASE_GUARD, Reason, Scope};
        let id = Some(request.action_id.as_str());
        let Some(own) = self.own else {
            return Err(me.refuse(
                id,
                Reason::NotConfigured,
                "this instance's launcher_root is none of its configured roots: the database guard has no own environment",
            ));
        };
        let fits = match request.scope {
            Some(Scope::All) => true,
            Some(scope) => scope.targets(&[]) == [own],
            None => false,
        };
        if !fits {
            return Err(me.refuse(
                id,
                Reason::ForeignScope,
                &format!(
                    "the {DATABASE_GUARD} guard observes only this instance's own environment {}; scope {} is refused",
                    own.as_str(),
                    request.scope.map_or_else(|| "none".to_string(), |s| wire(&s))
                ),
            ));
        }
        let (enabled, kind, effect) = if request.action == Action::ConfigureSchedule {
            (
                self.database_schedules,
                "schedules",
                "schedule.json is not written",
            )
        } else {
            (self.database_scans, "scans", "nothing queued")
        };
        if !enabled {
            return Err(me.refuse(
                id,
                Reason::GuardNotEnabled,
                &format!(
                    "{DATABASE_GUARD} {kind} of {} are not enabled in this build; {effect}",
                    own.as_str()
                ),
            ));
        }
        Ok(own)
    }

    /// The watch summary for the start facts.
    pub fn watch_summary(&self) -> String {
        let w = self.watch_counts();
        format!(
            "{} scope(s) in {} root(s): {} directories watched, {} absent, {} lost, {} scope(s) without coverage",
            w.scopes, w.roots, w.watched, w.absent, w.lost, w.uncovered
        )
    }

    /// The watch coverage now.
    pub fn watch_counts(&self) -> WatchCounts {
        let scopes = self.source.scopes();
        let uncovered = scopes
            .iter()
            .filter(|scope| self.source.coverage(**scope) == ScopeCoverage::Lost)
            .count();
        let (watched, absent, lost) = self.source.directory_counts();
        WatchCounts {
            scopes: scopes.len(),
            roots: self.source.roots().roots.len(),
            watched,
            absent,
            lost,
            uncovered,
        }
    }

    /// What the read routes serve: the committed projection and the
    /// coordinator's activity, as of `now`.
    pub fn snapshot(&self, now: Timestamp) -> crate::serve::Snapshot {
        crate::serve::Snapshot {
            projection: self.store.projection(),
            active: self.coordinator.is_active(),
            queued: self
                .coordinator
                .queued()
                .into_iter()
                .map(|(key, trigger)| (key, trigger.as_str()))
                .collect(),
            waiting: self.coordinator.waiting(),
            watch: self.watch_counts(),
            schedule: self.schedule_view(now),
            published_at: now,
        }
    }

    /// Every configured (world, environment) pair's schedule entry, defaults
    /// included, sorted as `schedule.json` is, each with its next due slot
    /// after `now`; `None` while `schedule.json` is not loaded.
    pub fn schedule_view(&self, now: Timestamp) -> Option<Vec<crate::serve::ScheduleView>> {
        self.store.projection().schedule.as_ref()?;
        let roots = self.source.roots();
        let own = self.own.filter(|_| self.database_schedules);
        let mut view: Vec<crate::serve::ScheduleView> = RootKey::ALL
            .into_iter()
            .filter(|env| roots.root(*env).is_some())
            .flat_map(|env| {
                let mut guards = roots.worlds(env);
                if own == Some(env) {
                    guards.push(crate::control::DATABASE_GUARD);
                }
                guards.into_iter().map(move |world| {
                    let entry = self.store.schedule_entry(world, env.as_str());
                    crate::serve::ScheduleView {
                        next_due: schedule::next_slot(entry.cadence, now, &*self.clock),
                        guard_id: entry.guard_id,
                        physical_environment_id: entry.physical_environment_id,
                        cadence: entry.cadence,
                        last_due: entry.last_due,
                        last_run: entry.last_run,
                        catchup: entry.catchup,
                    }
                })
            })
            .collect();
        view.sort_by(|a, b| {
            (&a.guard_id, &a.physical_environment_id)
                .cmp(&(&b.guard_id, &b.physical_environment_id))
        });
        Some(view)
    }

    /// Apply one control request in the run loop. Returns the
    /// answer and the terminal lines it produced. Never runs a collection
    /// inline: a scan only queues; the coordinator runs it on later steps.
    pub fn apply_control(
        &mut self,
        request: &crate::control::Request,
        me: &crate::control::Instance,
        now: Timestamp,
    ) -> (crate::control::Answer, Vec<String>) {
        let (answer, mut lines) = self.decide_control(request, me, now);
        if request.action != crate::control::Action::Status {
            lines.insert(
                0,
                format!(
                    "  control  {} {}: {}{}",
                    request.action_id,
                    wire(&request.action),
                    wire(&answer.outcome),
                    answer
                        .reason
                        .map(|r| format!(" {}", wire(&r)))
                        .unwrap_or_default()
                ),
            );
        }
        (answer, lines)
    }

    fn decide_control(
        &mut self,
        request: &crate::control::Request,
        me: &crate::control::Instance,
        now: Timestamp,
    ) -> (crate::control::Answer, Vec<String>) {
        use crate::control::{Action, Mode, Outcome, Reason, Target};
        let id = Some(request.action_id.as_str());
        let paused = self.store.projection().pause.is_some();
        let roots = self.source.roots().clone();
        let configured: Vec<RootKey> = roots.roots.iter().map(|(key, _)| *key).collect();
        let mut lines = Vec::new();
        let database = request.action != Action::Status
            && request.guard.as_deref() == Some(crate::control::DATABASE_GUARD);
        let targets = match request.scope {
            _ if database => match self.database_target(request, me) {
                Ok(own) => vec![own],
                Err(answer) => return (answer, lines),
            },
            None => configured.clone(),
            Some(scope) => {
                let targets = scope.targets(&configured);
                if let Some(missing) = targets.iter().find(|t| !configured.contains(t)) {
                    let answer = me.refuse(
                        id,
                        Reason::NotConfigured,
                        &format!("roots.{} is not configured", missing.as_str()),
                    );
                    return (answer, lines);
                }
                targets
            }
        };
        let listed = |targets: &[RootKey]| -> Vec<Target> {
            targets
                .iter()
                .map(|t| Target {
                    target: t.as_str(),
                    next_due: None,
                })
                .collect()
        };
        let answer = match (request.action, request.mode) {
            (Action::Status, _) => crate::control::Answer {
                targets: listed(&configured),
                ..me.answer(id, Outcome::Ok)
            },
            (Action::RequestScan, Some(Mode::Normal)) => {
                if paused {
                    me.refuse(
                        id,
                        Reason::Paused,
                        "the Observer is AUTO_PAUSED; only a recovery request clears it",
                    )
                } else if self.coordinator.is_active()
                    || !self.coordinator.queued().is_empty()
                    || !self.coordinator.waiting().is_empty()
                {
                    crate::control::Answer {
                        reason: Some(Reason::BatchActive),
                        detail: Some("a batch is active, queued or waiting; nothing queued".into()),
                        ..me.answer(id, Outcome::Busy)
                    }
                } else {
                    for target in &targets {
                        let guard = if database {
                            Some(crate::control::DATABASE_GUARD)
                        } else {
                            roots.worlds(*target).first().copied()
                        };
                        if let Some(world) = guard {
                            let key = SubjectKey {
                                guard: world.to_string(),
                                physical_id: target.as_str().to_string(),
                            };
                            let notices =
                                self.coordinator
                                    .enqueue(&self.store, &key, Trigger::Manual, now);
                            lines.extend(self.render(notices, Instant::now()));
                        }
                    }
                    crate::control::Answer {
                        targets: listed(&targets),
                        ..me.answer(id, Outcome::Queued)
                    }
                }
            }
            (Action::RequestScan, _) => {
                if !paused {
                    me.refuse(id, Reason::NotPaused, "the Observer is not AUTO_PAUSED")
                } else {
                    match self.store.rebuild(now) {
                        Err(error) => me.refuse(id, Reason::StoreFailed, &error.to_string()),
                        Ok(report) => {
                            lines.push(format!(
                                "  control  recovery: generation {} written, pause cleared{}",
                                report.generation,
                                report
                                    .cleared
                                    .as_ref()
                                    .map(|p| format!(" ({})", p.reason.as_str()))
                                    .unwrap_or_default()
                            ));
                            lines.extend(self.queue_initial_collections(now));
                            crate::control::Answer {
                                targets: listed(&configured),
                                ..me.answer(id, Outcome::Recovered)
                            }
                        }
                    }
                }
            }
            (Action::ConfigureSchedule, _) => {
                let cadence = request.cadence.unwrap_or(Cadence::No);
                let mut entries = Vec::new();
                let mut refusal = None;
                for target in &targets {
                    let worlds = roots.worlds(*target);
                    let guards: Vec<&str> = match &request.guard {
                        _ if database => vec![crate::control::DATABASE_GUARD],
                        Some(guard) if worlds.contains(&guard.as_str()) => vec![guard.as_str()],
                        Some(guard) => {
                            refusal = Some(format!(
                                "guard {guard:?} is not a world of {}",
                                target.as_str()
                            ));
                            break;
                        }
                        None => worlds,
                    };
                    for guard in guards {
                        let previous = self.store.schedule_entry(guard, target.as_str());
                        entries.push(crate::state::model::ScheduleEntry {
                            cadence,
                            last_due: schedule::last_slot(cadence, now, &*self.clock),
                            catchup: true,
                            ..previous
                        });
                    }
                }
                if let Some(detail) = refusal {
                    me.refuse(id, Reason::UnknownGuard, &detail)
                } else if paused {
                    me.refuse(
                        id,
                        Reason::Paused,
                        "the Observer is AUTO_PAUSED; schedule.json is not written",
                    )
                } else {
                    let count = entries.len();
                    match self.store.set_schedule_entries(entries) {
                        Err(error) => me.refuse(id, Reason::StoreFailed, &error.to_string()),
                        Ok(_) => {
                            let next = schedule::next_slot(cadence, now, &*self.clock);
                            lines.push(format!(
                                "  control  schedule {}: {} for {count} scope(s), next due {}",
                                targets
                                    .iter()
                                    .map(|t| t.as_str())
                                    .collect::<Vec<_>>()
                                    .join("+"),
                                wire(&cadence),
                                next.map_or_else(|| "never".to_string(), |slot| slot.to_string())
                            ));
                            crate::control::Answer {
                                targets: targets
                                    .iter()
                                    .map(|t| Target {
                                        target: t.as_str(),
                                        next_due: Some(next),
                                    })
                                    .collect(),
                                ..me.answer(id, Outcome::Scheduled)
                            }
                        }
                    }
                }
            }
        };
        (answer, lines)
    }

    /// Initial collection: every configured target none of
    /// whose subjects was ever collected successfully is queued once; the
    /// coordinator runs them one after another.
    pub fn queue_initial_collections(&mut self, now: Timestamp) -> Vec<String> {
        let roots = self.source.roots().clone();
        let keys = initial_targets(&self.store, &roots);
        let mut out = Vec::new();
        for key in keys {
            out.push(format!(
                "  queue    {} was never collected: initial collection queued",
                key.physical_id
            ));
            let notices = self
                .coordinator
                .enqueue(&self.store, &key, Trigger::Manual, now);
            out.extend(self.render(notices, Instant::now()));
        }
        out
    }

    /// Shutdown: end a running collection without leaving its attempt RUNNING.
    pub fn shutdown(&mut self, reason: &str, now: Timestamp) -> Vec<String> {
        let notices = self.coordinator.abort(&mut self.store, reason, now);
        let mut out = self.coordinator.collector_lines();
        out.extend(self.render(notices, Instant::now()));
        out
    }

    /// Start recheck: subjects whose stored source
    /// identity differs from their files now become dirty and queued; the rest
    /// are not touched. A paused store is not rechecked.
    pub fn start_recheck(&mut self, now: Timestamp) -> Vec<String> {
        if self.store.projection().pause.is_some() {
            return Vec::new();
        }
        let roots = self.source.roots().clone();
        let changed = match self
            .store
            .recheck_sources(|key| key_identity(&roots, key), now)
        {
            Ok(changed) => changed,
            Err(error) => return vec![format!("  queue    store refused: {error}")],
        };
        let mut out = Vec::new();
        for key in changed {
            out.push(format!(
                "  hint     {key} source changed while the Observer was down"
            ));
            let notices = self.coordinator.hint(
                &mut self.store,
                &key,
                StaleCode::SourceChangedAtStart,
                "the defining files differ from the stored source identity",
                now,
            );
            out.extend(self.render(notices, Instant::now()));
        }
        out
    }

    /// One loop step: changes from the watches, then the coordinator.
    pub fn step(&mut self, instant: Instant, now: Timestamp) -> Vec<String> {
        let mut out = Vec::new();
        for change in self.source.poll(instant) {
            match change {
                Change::Hint { scope, files } => {
                    let what = files.join(", ");
                    out.extend(self.lines.line(
                        LineKind::Hint,
                        &scope.to_string(),
                        &format!("{scope} changed: {what}"),
                        instant,
                    ));
                    let notices = self.coordinator.hint(
                        &mut self.store,
                        &scope.subject_key(),
                        StaleCode::ChangeHint,
                        &format!("changed: {what}"),
                        now,
                    );
                    out.extend(self.render(notices, instant));
                }
                Change::CoverageLost { scope, reason } => {
                    out.extend(self.lines.line(
                        LineKind::Coverage,
                        &scope.to_string(),
                        &format!("{scope} lost: {reason}; rebinding"),
                        instant,
                    ));
                    let notices = self.coordinator.hint(
                        &mut self.store,
                        &scope.subject_key(),
                        StaleCode::CoverageLost,
                        &reason,
                        now,
                    );
                    out.extend(self.render(notices, instant));
                }
                Change::CoverageRestored { scope } => {
                    out.extend(self.lines.line(
                        LineKind::Coverage,
                        &format!("{scope}+"),
                        &format!("{scope} watched again"),
                        instant,
                    ));
                    let notices = self.coordinator.enqueue(
                        &self.store,
                        &scope.subject_key(),
                        Trigger::Hint(StaleCode::CoverageLost),
                        now,
                    );
                    out.extend(self.render(notices, instant));
                }
            }
        }
        let mut notices = self.coordinator.tick(&mut self.store, now);
        if let Some(failed) = record_runs(&mut self.store, &notices, now) {
            notices.push(failed);
        }
        out.extend(self.coordinator.collector_lines());
        out.extend(self.render(notices, instant));
        out.extend(self.check_schedule(now));
        out
    }

    /// Due schedules: advance their `last_due` (one `schedule.json` commit) and
    /// queue the subjects of those that run, together.
    pub fn check_schedule(&mut self, now: Timestamp) -> Vec<String> {
        let projection = self.store.projection();
        let (Some(schedule), None) = (&projection.schedule, &projection.pause) else {
            return Vec::new();
        };
        let entries: Vec<ScheduleEntry> = schedule
            .entries
            .iter()
            .filter(|entry| self.schedulable(entry))
            .cloned()
            .collect();
        let due = schedule::due(&entries, now, &*self.clock, schedule::GRACE);
        if due.is_empty() {
            return Vec::new();
        }
        if let Err(error) = self
            .store
            .set_schedule_entries(due.iter().map(|d| d.entry.clone()).collect())
        {
            return vec![format!("  schedule store: {error}")];
        }
        let instant = Instant::now();
        let mut out = Vec::new();
        for scope in &due {
            let text = match (scope.runs, scope.missed) {
                (true, false) => format!(
                    "{} due ({:?} slot {})",
                    scope.key, scope.entry.cadence, scope.slot
                ),
                (true, true) => format!(
                    "{} due: catching up the missed {:?} slot {} (once)",
                    scope.key, scope.entry.cadence, scope.slot
                ),
                (false, _) => format!(
                    "{} missed {:?} slot {} skipped (catchup off)",
                    scope.key, scope.entry.cadence, scope.slot
                ),
            };
            out.extend(self.lines.line(
                LineKind::Schedule,
                &format!("{}@due", scope.key),
                &text,
                instant,
            ));
        }
        let keys: Vec<SubjectKey> = due
            .iter()
            .filter(|d| d.runs)
            .map(|d| d.key.clone())
            .collect();
        out.extend(self.due(&keys, now));
        out
    }

    /// Queue due schedules (shared subjects once).
    pub fn due(&mut self, keys: &[SubjectKey], now: Timestamp) -> Vec<String> {
        let notices = self.coordinator.schedule(&self.store, keys, now);
        self.render(notices, Instant::now())
    }

    pub fn render(&mut self, notices: Vec<Notice>, instant: Instant) -> Vec<String> {
        let mut out = Vec::new();
        for notice in notices {
            let (kind, subject, text) = match &notice {
                Notice::Persisted { key, code } => (
                    LineKind::Hint,
                    format!("{key}!"),
                    format!("{key} recorded dirty/STALE ({})", code.as_str()),
                ),
                Notice::Queued { key, trigger } => (
                    if *trigger == Trigger::Scheduled {
                        LineKind::Schedule
                    } else {
                        LineKind::Queue
                    },
                    key.to_string(),
                    format!("{key} queued ({})", trigger.as_str()),
                ),
                Notice::Busy { key } => (
                    LineKind::Queue,
                    key.to_string(),
                    format!("{key} BUSY: a batch is active"),
                ),
                Notice::Waiting {
                    key,
                    evidence,
                    retry_in,
                } => (
                    LineKind::Wait,
                    key.to_string(),
                    format!(
                        "{key} WAITING_FOR_MUTATION: {evidence}; retry in {} s",
                        retry_in.as_secs()
                    ),
                ),
                Notice::WaitExpired { key } => (
                    LineKind::Wait,
                    format!("{key}x"),
                    format!("{key} wait expired: recorded STALE/UNKNOWN (MUTATION_TIMEOUT)"),
                ),
                Notice::BatchStarted { keys } => (
                    LineKind::Queue,
                    "batch".into(),
                    format!("batch started: {} subject(s)", keys.len()),
                ),
                Notice::BatchCompleted { generation, keys } => (
                    LineKind::Queue,
                    "batch-done".into(),
                    format!(
                        "batch completed: {} subject(s), generation {generation}",
                        keys.len()
                    ),
                ),
                Notice::StoreRefused { error } => {
                    (LineKind::Queue, "store".into(), format!("store: {error}"))
                }
            };
            out.extend(self.lines.line(kind, &subject, &text, instant));
        }
        out
    }
}

/// The first subject key of every configured target none of whose subjects
/// has a `last_success_at`.
pub fn initial_targets(store: &Store, roots: &crate::change::RootSet) -> Vec<SubjectKey> {
    let projection = store.projection();
    let Some(current) = projection.current.as_ref() else {
        return Vec::new();
    };
    roots
        .roots
        .iter()
        .filter(|(env, _)| {
            !current
                .subjects
                .iter()
                // A database subject shares the environment id; only the
                // Dependency subjects say whether the target was collected.
                .any(|s| {
                    s.guard != crate::control::DATABASE_GUARD
                        && s.physical_id == env.as_str()
                        && s.last_success_at.is_some()
                })
        })
        .filter_map(|(env, _)| {
            roots.worlds(*env).first().map(|world| SubjectKey {
                guard: (*world).to_string(),
                physical_id: env.as_str().to_string(),
            })
        })
        .collect()
}

/// A control or schedule value as the wire spells it (`request_scan`, `BUSY`,
/// `BATCH_ACTIVE`, `Daily`), never the Rust debug form.
pub(crate) fn wire<T: serde::Serialize>(value: &T) -> String {
    match serde_json::to_value(value) {
        Ok(serde_json::Value::String(text)) => text,
        Ok(other) => other.to_string(),
        Err(_) => "?".into(),
    }
}

/// Record `last_run` of every scheduled entry a completed batch collected. A
/// failed `schedule.json` write is a `StoreRefused` notice, rendered like every
/// other store failure (`queue    store: ...`); the next completion records again.
fn record_runs(store: &mut Store, notices: &[Notice], now: Timestamp) -> Option<Notice> {
    let projection = store.projection();
    let (Some(schedule), None) = (&projection.schedule, &projection.pause) else {
        return None;
    };
    let mut updated = Vec::new();
    for notice in notices {
        if let Notice::BatchCompleted { keys, .. } = notice {
            for entry in &schedule.entries {
                let key = SubjectKey {
                    guard: entry.guard_id.clone(),
                    physical_id: entry.physical_environment_id.clone(),
                };
                if entry.cadence != Cadence::No && keys.contains(&key) {
                    let mut entry = entry.clone();
                    entry.last_run = Some(now);
                    updated.push(entry);
                }
            }
        }
    }
    if updated.is_empty() {
        return None;
    }
    store
        .set_schedule_entries(updated)
        .err()
        .map(|error| Notice::StoreRefused {
            error: format!("schedule last_run not recorded: {error}"),
        })
}

#[cfg(test)]
mod tests {
    use std::os::windows::fs::OpenOptionsExt as _;

    use super::record_runs;
    use crate::coordinator::Notice;
    use crate::state::freshness::FreshnessPolicy;
    use crate::state::model::{Cadence, ScheduleEntry, SubjectKey};
    use crate::state::{SCHEDULE_FILE, Store};
    use crate::timestamp::Timestamp;

    fn completed(key: &SubjectKey) -> Notice {
        Notice::BatchCompleted {
            generation: 2,
            keys: vec![key.clone()],
        }
    }

    /// A schedule write that fails after a scan is a store failure line, not
    /// silence; a later completion records `last_run` again.
    #[test]
    fn a_failed_schedule_write_after_a_batch_is_a_store_refusal() {
        const FILE_SHARE_READ: u32 = 0x1;
        let dir = tempfile::tempdir().expect("temp dir");
        let now = Timestamp::parse("2026-11-24T03:00:00.000Z").expect("time");
        let (mut store, _) =
            Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, now).expect("open");
        let key = SubjectKey {
            guard: "uv-world-root".into(),
            physical_id: "D:/lane-1".into(),
        };
        let mut entry = ScheduleEntry::default_for(&key.guard, &key.physical_id);
        entry.cadence = Cadence::Daily;
        store
            .set_schedule_entries(vec![entry])
            .expect("schedule set");

        let reader = std::fs::OpenOptions::new()
            .read(true)
            .share_mode(FILE_SHARE_READ)
            .open(dir.path().join(SCHEDULE_FILE))
            .expect("reader without delete sharing");
        match record_runs(&mut store, &[completed(&key)], now) {
            Some(Notice::StoreRefused { error }) => {
                assert!(
                    error.starts_with("schedule last_run not recorded: "),
                    "{error}"
                )
            }
            other => panic!("not a store refusal: {other:?}"),
        }
        drop(reader);

        assert!(record_runs(&mut store, &[completed(&key)], now).is_none());
        let schedule = store.projection().schedule.clone().expect("schedule");
        assert_eq!(schedule.entries[0].last_run, Some(now));
    }

    // --- the database guard's control and schedule (BL-194 B1-4-B) ---------

    use super::Runner;
    use crate::change::{ChangeSource, RootKey, RootSet, Timing};
    use crate::control::{Action, Answer, Instance, Mode, Outcome, Reason, Request, Scope};
    use crate::coordinator::{Coordinator, CoordinatorTiming, FsMutationProbe};
    use crate::schedule::FixedOffset;

    const NOW: &str = "2026-11-24T12:00:00.000Z";

    struct Lab {
        _dir: tempfile::TempDir,
        state: std::path::PathBuf,
        runner: Runner,
    }

    /// A runner over two scratch lanes (no collector), its own environment `own`.
    fn new_lab(own: Option<RootKey>) -> Lab {
        let dir = tempfile::tempdir().expect("temp dir");
        let one = dir.path().join("lane-1");
        let two = dir.path().join("lane-2");
        let state = dir.path().join("state");
        for path in [&one, &two, &state] {
            std::fs::create_dir_all(path).expect("dir");
        }
        let roots = RootSet::new(vec![(RootKey::Lane1, one), (RootKey::Lane2, two)], None);
        let now = Timestamp::parse(NOW).expect("time");
        let (store, _) = Store::open(&state, "lane-1", FreshnessPolicy::RULED, now).expect("open");
        let source = ChangeSource::start(&roots, Timing::DEFAULT).expect("watches");
        let probe = FsMutationProbe {
            roots,
            launcher_dirs: Vec::new(),
            settle: FsMutationProbe::SETTLE,
            recent: FsMutationProbe::RECENT,
        };
        let coordinator =
            Coordinator::new("host", CoordinatorTiming::DEFAULT, None, Box::new(probe));
        let runner = Runner::new(store, source, coordinator, Box::new(FixedOffset(0)))
            .with_own_environment(own);
        Lab {
            _dir: dir,
            state,
            runner,
        }
    }

    fn me() -> Instance {
        Instance {
            instance: "lane-1".into(),
            start_id: "1-1".into(),
        }
    }

    fn request(action: Action, scope: Scope, guard: Option<&str>) -> Request {
        Request {
            action_id: "t1".into(),
            start_id: Some("1-1".into()),
            action,
            scope: Some(scope),
            mode: (action == Action::RequestScan).then_some(Mode::Normal),
            cadence: (action == Action::ConfigureSchedule).then_some(Cadence::Daily),
            guard: guard.map(str::to_string),
        }
    }

    fn apply(lab: &mut Lab, request: &Request) -> Answer {
        let now = Timestamp::parse(NOW).expect("time");
        lab.runner.apply_control(request, &me(), now).0
    }

    /// Every database request is checked against the instance's own
    /// environment (taken from its configuration, never from the request) and,
    /// while its switch is off, refused GUARD_NOT_ENABLED: nothing is
    /// queued, `schedule.json` and `current.json` are never written.
    #[test]
    fn a_database_request_is_own_environment_only_and_refused_until_enabled() {
        use Action::{ConfigureSchedule as Sched, RequestScan as Scan};
        let mut lab = new_lab(Some(RootKey::Lane1));
        // Both switches off, whatever this build ships (B1-4c enables scans).
        lab.runner.set_database_switches(false, false);
        let mut recovery = request(Scan, Scope::Lane1, Some("database"));
        recovery.mode = Some(Mode::Recovery);
        let table: Vec<(&str, Request, Reason)> = vec![
            (
                "scan own",
                request(Scan, Scope::Lane1, Some("database")),
                Reason::GuardNotEnabled,
            ),
            (
                "scan all = own",
                request(Scan, Scope::All, Some("database")),
                Reason::GuardNotEnabled,
            ),
            ("recovery own", recovery, Reason::GuardNotEnabled),
            (
                "scan other lane",
                request(Scan, Scope::Lane2, Some("database")),
                Reason::ForeignScope,
            ),
            (
                "scan development",
                request(Scan, Scope::Development, Some("database")),
                Reason::ForeignScope,
            ),
            (
                "scan production (unconfigured)",
                request(Scan, Scope::Production, Some("database")),
                Reason::ForeignScope,
            ),
            (
                "schedule own",
                request(Sched, Scope::Lane1, Some("database")),
                Reason::GuardNotEnabled,
            ),
            (
                "schedule all = own",
                request(Sched, Scope::All, Some("database")),
                Reason::GuardNotEnabled,
            ),
            (
                "schedule other lane",
                request(Sched, Scope::Lane2, Some("database")),
                Reason::ForeignScope,
            ),
            (
                "schedule development",
                request(Sched, Scope::Development, Some("database")),
                Reason::ForeignScope,
            ),
        ];
        for (case, request, reason) in &table {
            let answer = apply(&mut lab, request);
            assert_eq!(
                (answer.outcome, answer.reason, answer.targets.len()),
                (Outcome::Refused, Some(*reason), 0),
                "{case}: {answer:?}"
            );
        }
        assert!(lab.runner.coordinator.queued().is_empty(), "nothing queued");
        assert!(
            !lab.state.join(SCHEDULE_FILE).exists(),
            "schedule.json not written"
        );
        assert!(
            !lab.state.join("current.json").exists(),
            "current.json not written"
        );

        let mut unbound = new_lab(None);
        let answer = apply(&mut unbound, &request(Scan, Scope::All, Some("database")));
        assert_eq!(answer.reason, Some(Reason::NotConfigured), "{answer:?}");

        // The explicit Dependency selector is today's scan of the scope.
        let answer = apply(&mut lab, &request(Scan, Scope::Lane2, Some("dependency")));
        assert_eq!(answer.outcome, Outcome::Queued, "{answer:?}");
        let queued: Vec<String> = lab
            .runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect();
        assert_eq!(queued.len(), 1, "{queued:?}");
        assert!(
            queued[0].ends_with("@lane_2") && !queued[0].starts_with("database"),
            "{queued:?}"
        );
    }

    /// Each switch opens only its own kind (scans can be enabled while
    /// schedules stay off), and behind it the same rules queue and schedule the
    /// own environment's database subject only (B1-4c dispatches it).
    #[test]
    fn each_switch_opens_only_its_kind_and_names_only_the_own_subject() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        lab.runner.set_database_switches(true, false);

        let scan = apply(
            &mut lab,
            &request(Action::RequestScan, Scope::All, Some("database")),
        );
        assert_eq!(
            (scan.outcome, scan.targets.len()),
            (Outcome::Queued, 1),
            "{scan:?}"
        );
        assert_eq!(scan.targets[0].target, "lane_1");
        let queued: Vec<SubjectKey> = lab
            .runner
            .coordinator
            .queued()
            .into_iter()
            .map(|(k, _)| k)
            .collect();
        assert_eq!(
            queued,
            [SubjectKey {
                guard: "database".into(),
                physical_id: "lane_1".into()
            }]
        );

        let refused = apply(
            &mut lab,
            &request(Action::ConfigureSchedule, Scope::All, Some("database")),
        );
        assert_eq!(
            refused.reason,
            Some(Reason::GuardNotEnabled),
            "schedules stay off: {refused:?}"
        );
        assert!(
            !lab.state.join(SCHEDULE_FILE).exists(),
            "schedule.json not written"
        );

        lab.runner.set_database_switches(false, true);
        let refused = apply(
            &mut lab,
            &request(Action::RequestScan, Scope::Lane1, Some("database")),
        );
        assert_eq!(
            refused.reason,
            Some(Reason::GuardNotEnabled),
            "scans off: {refused:?}"
        );
        let scheduled = apply(
            &mut lab,
            &request(Action::ConfigureSchedule, Scope::All, Some("database")),
        );
        assert_eq!(scheduled.outcome, Outcome::Scheduled, "{scheduled:?}");
        let schedule = lab
            .runner
            .store
            .projection()
            .schedule
            .clone()
            .expect("schedule");
        let keys: Vec<(&str, &str, Cadence)> = schedule
            .entries
            .iter()
            .map(|e| {
                (
                    e.guard_id.as_str(),
                    e.physical_environment_id.as_str(),
                    e.cadence,
                )
            })
            .collect();
        assert_eq!(keys, [("database", "lane_1", Cadence::Daily)]);
    }

    /// A database entry in `schedule.json` (written by a later build, or by
    /// hand) is never due while database schedules are off (whatever the scan
    /// switch says), nor for a foreign environment: it is neither queued nor
    /// advanced; the Dependency entry beside it runs as before.
    #[test]
    fn a_database_schedule_entry_is_never_due_while_schedules_are_off() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        let world = lab.runner.source.roots().worlds(RootKey::Lane1)[0];
        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        let entry = |guard: &str, env: &str| ScheduleEntry {
            cadence: Cadence::Daily,
            last_due: Some(past),
            catchup: true,
            ..ScheduleEntry::default_for(guard, env)
        };
        lab.runner
            .store
            .set_schedule_entries(vec![
                entry("database", "lane_1"),
                entry("database", "lane_2"),
                entry(world, "lane_1"),
            ])
            .expect("schedule");

        for (scans, schedules) in [(false, false), (true, false), (false, true)] {
            lab.runner.set_database_switches(scans, schedules);
            let now = Timestamp::parse(NOW).expect("time");
            lab.runner.check_schedule(now);
            let queued: Vec<String> = lab
                .runner
                .coordinator
                .queued()
                .iter()
                .map(|(k, _)| k.to_string())
                .collect();
            let schedule = lab
                .runner
                .store
                .projection()
                .schedule
                .clone()
                .expect("schedule");
            let last_due = |guard: &str, env: &str| {
                schedule
                    .entries
                    .iter()
                    .find(|e| e.guard_id == guard && e.physical_environment_id == env)
                    .and_then(|e| e.last_due)
            };
            assert_eq!(
                last_due("database", "lane_2"),
                Some(past),
                "foreign: never due"
            );
            if schedules {
                assert!(queued.iter().any(|k| k == "database@lane_1"), "{queued:?}");
                assert!(last_due("database", "lane_1") > Some(past));
            } else {
                assert_eq!(
                    queued,
                    [format!("{world}@lane_1")],
                    "only the Dependency entry"
                );
                assert_eq!(last_due("database", "lane_1"), Some(past), "not advanced");
                assert!(
                    last_due(world, "lane_1") > Some(past),
                    "the Dependency entry advanced"
                );
            }
        }
    }
}
