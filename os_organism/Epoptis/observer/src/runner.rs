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
    /// entry; a database entry never (PL ruling 2026-11-30: database schedules
    /// live in `schedule_database.json`; one found here is reported, never
    /// queued, advanced, migrated or deleted).
    fn schedulable(&self, entry: &ScheduleEntry) -> bool {
        entry.guard_id != crate::control::DATABASE_GUARD
    }

    /// Whether `entry` of `schedule_database.json` may come due: only
    /// `(database, <own environment>)`, and only while database schedules are
    /// enabled. Any other entry there is reported, never queued or advanced.
    fn database_schedulable(&self, entry: &ScheduleEntry) -> bool {
        self.database_schedules
            && entry.guard_id == crate::control::DATABASE_GUARD
            && self.own.map(RootKey::as_str) == Some(entry.physical_environment_id.as_str())
    }

    /// What the schedule files hold that is never due, and an unloadable
    /// `schedule_database.json`: one sentence each (start facts, `/schedule`).
    pub fn schedule_findings(&self) -> Vec<String> {
        use crate::state::{DATABASE_SCHEDULE_FILE, DatabaseSchedule, SCHEDULE_FILE};
        let projection = self.store.projection();
        let mut out = Vec::new();
        if let Some(schedule) = &projection.schedule {
            for entry in schedule
                .entries
                .iter()
                .filter(|e| e.guard_id == crate::control::DATABASE_GUARD)
            {
                out.push(format!(
                    "{SCHEDULE_FILE} holds {}@{}: never due (database schedules live in {DATABASE_SCHEDULE_FILE}); left as it is",
                    entry.guard_id, entry.physical_environment_id
                ));
            }
        }
        match &projection.database_schedule {
            DatabaseSchedule::Unloadable(pause) => out.push(format!(
                "{DATABASE_SCHEDULE_FILE} is not loadable ({} {}): database schedules are disabled; \
                 repair: repair-database-schedule (or rebuild-state)",
                pause.reason.as_str(),
                pause.detail
            )),
            DatabaseSchedule::Loaded(schedule) => {
                for entry in schedule
                    .entries
                    .iter()
                    .filter(|e| !self.database_schedulable(e) && self.database_schedules)
                {
                    out.push(format!(
                        "{DATABASE_SCHEDULE_FILE} holds {}@{}: never due (only database@{} is); left as it is",
                        entry.guard_id,
                        entry.physical_environment_id,
                        self.own.map_or("<no own environment>", RootKey::as_str)
                    ));
                }
            }
            DatabaseSchedule::Absent => {}
        }
        out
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
                    request.scope.map_or("none", crate::control::Scope::as_str)
                ),
            ));
        }
        let (enabled, kind, effect) = if request.action == Action::ConfigureSchedule {
            (
                self.database_schedules,
                "schedules",
                "schedule_database.json is not written",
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
            database_schedule: crate::serve::DatabaseScheduleView {
                state: self.store.projection().database_schedule.state(),
                findings: self.schedule_findings(),
            },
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
                    let entry = if world == crate::control::DATABASE_GUARD {
                        self.store.database_schedule_entry(world, env.as_str())
                    } else {
                        self.store.schedule_entry(world, env.as_str())
                    };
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
                        let previous = if database {
                            self.store.database_schedule_entry(guard, target.as_str())
                        } else {
                            self.store.schedule_entry(guard, target.as_str())
                        };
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
                    let written = if database {
                        self.store.set_database_schedule_entries(entries)
                    } else {
                        self.store.set_schedule_entries(entries)
                    };
                    match written {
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

    /// Initial collection: every configured target none of whose Dependency
    /// subjects was ever collected successfully is queued once, and the own
    /// database subject at every start (`start_database`); the coordinator
    /// runs them one after another.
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
        if let Some((key, collected)) = self.start_database(&roots) {
            out.push(if collected {
                format!(
                    "  queue    {key} start collection queued (at every start; the last observation stays published until it commits)"
                )
            } else {
                format!("  queue    {key} was never collected: initial collection queued")
            });
            let notices = self
                .coordinator
                .enqueue(&self.store, &key, Trigger::Manual, now);
            out.extend(self.render(notices, Instant::now()));
        }
        out
    }

    /// The own database subject, queued at every start of an unpaused store
    /// (PL ruling 2026-11-30: a store file replaced while the Observer was down
    /// must not stay reported as current), and at a recovery; with whether it
    /// was collected before. None while paused, without an own environment or
    /// with database scans disabled. It runs as its own batch
    /// (`collector::database::Dispatch`); a due schedule or a hint meanwhile
    /// coalesces with it (the queue and `Runner::check_schedule`).
    fn start_database(&self, roots: &crate::change::RootSet) -> Option<(SubjectKey, bool)> {
        let own = self.own.filter(|_| self.database_scans)?;
        roots.root(own)?;
        let projection = self.store.projection();
        if projection.pause.is_some() {
            return None;
        }
        let current = projection.current.as_ref()?;
        let key = SubjectKey {
            guard: crate::control::DATABASE_GUARD.into(),
            physical_id: own.as_str().into(),
        };
        let collected = current
            .subject(&key)
            .is_some_and(|s| s.last_success_at.is_some());
        Some((key, collected))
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
        if let Some(failed) = self.record_database_runs(&notices, now) {
            notices.push(failed);
        }
        if notices.iter().any(|n| {
            matches!(n, Notice::BatchCompleted { keys, .. }
                if keys.iter().any(|k| k.guard == crate::control::DATABASE_GUARD))
        }) {
            self.watch_database_files();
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
        let database_entries: Vec<ScheduleEntry> = projection
            .database_schedule
            .entries()
            .iter()
            .filter(|entry| self.database_schedulable(entry))
            .cloned()
            .collect();
        // One due check (slots, catch-up, the grace rule) for both files.
        let dependency_due = schedule::due(&entries, now, &*self.clock, schedule::GRACE);
        let database_due = schedule::due(&database_entries, now, &*self.clock, schedule::GRACE);
        if dependency_due.is_empty() && database_due.is_empty() {
            return Vec::new();
        }
        let mut due = Vec::new();
        if !dependency_due.is_empty() {
            if let Err(error) = self
                .store
                .set_schedule_entries(dependency_due.iter().map(|d| d.entry.clone()).collect())
            {
                return vec![format!("  schedule store: {error}")];
            }
            due.extend(dependency_due);
        }
        if !database_due.is_empty() {
            match self.store.set_database_schedule_entries(
                database_due.iter().map(|d| d.entry.clone()).collect(),
            ) {
                Ok(_) => due.extend(database_due),
                Err(error) => {
                    if due.is_empty() {
                        return vec![format!("  schedule store: {error}")];
                    }
                }
            }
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
        // A due database entry whose subject is in the active batch is served
        // by that batch (it started after the slot, in this step or a later
        // one): it is advanced, not queued a second time; its `last_run` is
        // recorded when that batch completes. Dependency keys are queued as
        // before.
        let keys: Vec<SubjectKey> = due
            .iter()
            .filter(|d| d.runs)
            .filter(|d| {
                d.key.guard != crate::control::DATABASE_GUARD
                    || !self.coordinator.is_running(&d.key)
            })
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

    /// Record `last_run` of the own database schedule entry when a completed
    /// batch collected the own database subject (`schedule_database.json`).
    fn record_database_runs(&mut self, notices: &[Notice], now: Timestamp) -> Option<Notice> {
        let projection = self.store.projection();
        if projection.pause.is_some() {
            return None;
        }
        let collected: Vec<&SubjectKey> = notices
            .iter()
            .filter_map(|n| match n {
                Notice::BatchCompleted { keys, .. } => Some(keys),
                _ => None,
            })
            .flatten()
            .collect();
        let updated: Vec<ScheduleEntry> = projection
            .database_schedule
            .entries()
            .iter()
            .filter(|entry| self.database_schedulable(entry) && entry.cadence != Cadence::No)
            .filter(|entry| {
                collected.iter().any(|key| {
                    key.guard == entry.guard_id && key.physical_id == entry.physical_environment_id
                })
            })
            .map(|entry| ScheduleEntry {
                last_run: Some(now),
                ..entry.clone()
            })
            .collect();
        if updated.is_empty() {
            return None;
        }
        self.store
            .set_database_schedule_entries(updated)
            .err()
            .map(|error| Notice::StoreRefused {
                error: format!("database schedule last_run not recorded: {error}"),
            })
    }

    /// Point the ChangeSource's database watch at the own database subject's
    /// store files as its last result named them (`database_rows[].path`):
    /// no database is opened and nothing else is asked. Without an own
    /// environment, scans disabled or rows, nothing is watched.
    pub fn watch_database_files(&mut self) {
        let Some(own) = self.own.filter(|_| self.database_scans) else {
            return;
        };
        let key = SubjectKey {
            guard: crate::control::DATABASE_GUARD.into(),
            physical_id: own.as_str().into(),
        };
        let projection = self.store.projection();
        let files: Vec<std::path::PathBuf> = projection
            .current
            .as_ref()
            .and_then(|current| current.subject(&key))
            .map(|subject| {
                subject
                    .database_rows
                    .iter()
                    .map(|row| std::path::PathBuf::from(&row.path))
                    .collect()
            })
            .unwrap_or_default();
        self.source.watch_database(own, files);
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
            // A database entry here is never due and never written back.
            for entry in schedule
                .entries
                .iter()
                .filter(|e| e.guard_id != crate::control::DATABASE_GUARD)
            {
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
        new_lab_with(own, |_| {})
    }

    /// As `new_lab`, with `seed` writing into the state directory before the
    /// store opens it.
    fn new_lab_with(own: Option<RootKey>, seed: impl FnOnce(&std::path::Path)) -> Lab {
        let dir = tempfile::tempdir().expect("temp dir");
        let one = dir.path().join("lane-1");
        let two = dir.path().join("lane-2");
        let state = dir.path().join("state");
        for path in [&one, &two, &state] {
            std::fs::create_dir_all(path).expect("dir");
        }
        seed(&state);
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
        assert!(
            !lab.state.join(SCHEDULE_FILE).exists(),
            "schedule.json never receives a database entry"
        );
        let projection = lab.runner.store.projection();
        let keys: Vec<(&str, &str, Cadence)> = projection
            .database_schedule
            .entries()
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

    /// The state directory as an older or a hand-edited build might leave
    /// it: `schedule.json` with a Dependency entry and two database entries,
    /// both due long ago.
    fn seed_schedule_json(state: &std::path::Path, world: &str) {
        let entry = |guard: &str, env: &str| {
            serde_json::json!({"guard_id": guard, "physical_environment_id": env,
                "cadence": "Daily", "last_due": "2026-11-01T03:00:00.000Z",
                "last_run": null, "catchup": true})
        };
        let mut entries = vec![
            entry("database", "lane_1"),
            entry("database", "lane_2"),
            entry(world, "lane_1"),
        ];
        entries.sort_by_key(|e| {
            (
                e["guard_id"].as_str().unwrap().to_string(),
                e["physical_environment_id"].as_str().unwrap().to_string(),
            )
        });
        let document = serde_json::json!({
            "schema_version": 3,
            "writer": {"name": "epoptis-observer", "version": "0.0.0"},
            "instance": "lane-1",
            "entries": entries,
        });
        std::fs::write(state.join(SCHEDULE_FILE), document.to_string()).unwrap();
    }

    /// A database entry in `schedule.json` (PL ruling: database schedules live
    /// in `schedule_database.json`) is never due, whatever the switches: never
    /// queued, never advanced, never migrated or deleted, and reported; the
    /// Dependency entry beside it runs as before.
    #[test]
    fn a_database_entry_in_schedule_json_is_never_due_and_left_as_it_is() {
        let world = "uv-world-root";
        let mut lab = new_lab_with(Some(RootKey::Lane1), |s| seed_schedule_json(s, world));
        lab.runner.set_database_switches(true, true);
        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        let now = Timestamp::parse(NOW).expect("time");

        lab.runner.check_schedule(now);

        let queued: Vec<String> = lab
            .runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect();
        assert_eq!(
            queued,
            [format!("{world}@lane_1")],
            "only the Dependency entry"
        );
        let schedule = lab.runner.store.projection().schedule.clone().unwrap();
        let last_due = |guard: &str, env: &str| {
            schedule
                .entries
                .iter()
                .find(|e| e.guard_id == guard && e.physical_environment_id == env)
                .map(|e| e.last_due)
        };
        assert_eq!(
            last_due("database", "lane_1"),
            Some(Some(past)),
            "kept, not advanced"
        );
        assert_eq!(
            last_due("database", "lane_2"),
            Some(Some(past)),
            "kept, not advanced"
        );
        assert!(
            last_due(world, "lane_1").unwrap() > Some(past),
            "the Dependency entry ran"
        );
        assert!(
            !lab.state
                .join(crate::state::DATABASE_SCHEDULE_FILE)
                .exists(),
            "not migrated"
        );
        let findings = lab.runner.schedule_findings();
        assert_eq!(findings.len(), 2, "{findings:?}");
        assert!(
            findings
                .iter()
                .all(|f| f.starts_with("schedule.json holds database@"))
        );
    }

    /// `schedule_database.json` (seeded by `set_database_schedule_entries`):
    /// only `(database, <own>)` comes due, and only while schedules are on; it
    /// is advanced in that file and queued through the one queue; an entry of
    /// another environment is never due, kept and reported.
    #[test]
    fn only_the_own_entry_of_schedule_database_json_is_due() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        let entry = |env: &str| ScheduleEntry {
            cadence: Cadence::Daily,
            last_due: Some(past),
            catchup: true,
            ..ScheduleEntry::default_for("database", env)
        };
        lab.runner
            .store
            .set_database_schedule_entries(vec![entry("lane_1"), entry("lane_2")])
            .expect("database schedule");
        assert!(
            !lab.state.join(SCHEDULE_FILE).exists(),
            "schedule.json untouched"
        );
        let now = Timestamp::parse(NOW).expect("time");
        for (scans, schedules) in [(true, false), (false, true)] {
            lab.runner.set_database_switches(scans, schedules);
            lab.runner.check_schedule(now);
            let projection = lab.runner.store.projection();
            let last_due = |env: &str| {
                projection
                    .database_schedule
                    .entries()
                    .iter()
                    .find(|e| e.physical_environment_id == env)
                    .and_then(|e| e.last_due)
            };
            let queued: Vec<String> = lab
                .runner
                .coordinator
                .queued()
                .iter()
                .map(|(k, _)| k.to_string())
                .collect();
            assert_eq!(last_due("lane_2"), Some(past), "foreign: never due");
            if schedules {
                assert_eq!(queued, ["database@lane_1"]);
                assert!(last_due("lane_1") > Some(past), "advanced in its own file");
                assert_eq!(
                    lab.runner.schedule_findings(),
                    [
                        "schedule_database.json holds database@lane_2: never due (only database@lane_1 is); left as it is"
                    ]
                );
            } else {
                assert!(queued.is_empty(), "schedules off: {queued:?}");
                assert_eq!(last_due("lane_1"), Some(past));
            }
        }
        assert!(
            !lab.state.join(SCHEDULE_FILE).exists(),
            "schedule.json still untouched"
        );
    }

    /// An unloadable `schedule_database.json` disables database schedules
    /// only: no pause, the Dependency schedule and manual database scans keep
    /// working, a database schedule request is refused and the file is left
    /// byte for byte, the finding names the repair.
    #[test]
    fn an_unloadable_database_schedule_disables_database_schedules_only() {
        let world = "uv-world-root";
        let damaged = b"{ not json";
        let mut lab = new_lab_with(Some(RootKey::Lane1), |s| {
            std::fs::write(s.join(crate::state::DATABASE_SCHEDULE_FILE), damaged).unwrap();
        });
        lab.runner.set_database_switches(true, true);
        assert!(
            lab.runner.store.projection().pause.is_none(),
            "no store pause"
        );
        assert_eq!(
            lab.runner.store.projection().database_schedule.state(),
            "UNLOADABLE"
        );
        let findings = lab.runner.schedule_findings();
        assert!(
            findings[0].contains("is not loadable (CORRUPT_STATE")
                && findings[0].contains("repair-database-schedule"),
            "{findings:?}"
        );
        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        lab.runner
            .store
            .set_schedule_entry(ScheduleEntry {
                cadence: Cadence::Daily,
                last_due: Some(past),
                catchup: true,
                ..ScheduleEntry::default_for(world, "lane_1")
            })
            .unwrap();

        let refused = apply(
            &mut lab,
            &request(Action::ConfigureSchedule, Scope::Lane1, Some("database")),
        );
        assert_eq!(refused.reason, Some(Reason::StoreFailed), "{refused:?}");
        assert!(refused.detail.unwrap().contains("repair-database-schedule"));
        let scan = apply(
            &mut lab,
            &request(Action::RequestScan, Scope::Lane1, Some("database")),
        );
        assert_eq!(
            scan.outcome,
            Outcome::Queued,
            "manual database scans work: {scan:?}"
        );
        let now = Timestamp::parse(NOW).expect("time");
        lab.runner.check_schedule(now);
        let queued: Vec<String> = lab
            .runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect();
        assert!(queued.contains(&format!("{world}@lane_1")), "{queued:?}");
        assert_eq!(
            std::fs::read(lab.state.join(crate::state::DATABASE_SCHEDULE_FILE)).unwrap(),
            damaged,
            "left byte for byte"
        );
    }

    // --- file-identity triggers and recovery through the Runner (B1-4-D) ----

    /// Commit an observed database subject for lane_1 whose rows name the
    /// stores under `data` (`<role>\<role>.db`).
    fn commit_database(lab: &mut Lab, data: &std::path::Path, now: Timestamp) {
        use crate::state::batch::{ObservedFacts, Outcome};
        use crate::state::model::{Conformity, DatabaseRow, Freshness, StorePresence, SubjectKey};
        let key = SubjectKey {
            guard: "database".into(),
            physical_id: "lane_1".into(),
        };
        let rows = ["access", "registry"]
            .iter()
            .map(|role| DatabaseRow {
                role: (*role).into(),
                path: data
                    .join(role)
                    .join(format!("{role}.db"))
                    .display()
                    .to_string(),
                presence: StorePresence::ExpectedPresent,
                identity: None,
                binding: "lane_1|sha256:x|s|a|-|-".into(),
                observed_at: Some(now),
                freshness: Freshness::Unknown,
                historical: false,
                conformity: Conformity::Conforms,
                schema: None,
                reference: None,
                backup: None,
                health: None,
                extraction_truncated: false,
                error: None,
            })
            .collect();
        let descriptor = crate::state::batch::SubjectDescriptor {
            key: key.clone(),
            host_id: "host".into(),
            environment_aliases: vec!["lane_1".into()],
            client_refs: None,
        };
        lab.runner.store.begin(&[descriptor], now).unwrap();
        lab.runner
            .store
            .complete(
                &[(
                    key,
                    Outcome::Observed(ObservedFacts {
                        installed: None,
                        declared: None,
                        latest: None,
                        conformity: Conformity::Conforms,
                        source_identity: None,
                        rows: Vec::new(),
                        world_checks: None,
                        database_rows: rows,
                    }),
                )],
                now,
            )
            .unwrap();
    }

    fn step_for(lab: &mut Lab, span: std::time::Duration) {
        let end = std::time::Instant::now() + span;
        while std::time::Instant::now() < end {
            let now = Timestamp::parse(NOW).expect("time");
            lab.runner.step(std::time::Instant::now(), now);
            std::thread::sleep(std::time::Duration::from_millis(50));
        }
    }

    /// The Runner watches the store files its committed database result names;
    /// repeated ordinary writes to `.db`, `-wal` and `-shm` leave the queue
    /// empty; one replace of a store queues one `database@lane_1` refresh
    /// (recorded dirty/STALE, CHANGE_HINT) through the ChangeSource debounce.
    #[test]
    fn database_file_changes_queue_one_refresh_and_ordinary_writes_none() {
        use std::io::Write as _;
        let mut lab = new_lab(Some(RootKey::Lane1));
        let data = lab
            .runner
            .source
            .roots()
            .root(RootKey::Lane1)
            .unwrap()
            .join(r"os_organism\var\data");
        for role in ["access", "registry"] {
            std::fs::create_dir_all(data.join(role)).unwrap();
            std::fs::write(
                data.join(role).join(format!("{role}.db")),
                b"SQLite format 3\0",
            )
            .unwrap();
        }
        let now = Timestamp::parse(NOW).expect("time");
        commit_database(&mut lab, &data, now);
        lab.runner.watch_database_files();
        assert_eq!(lab.runner.source.database_files().len(), 2);

        let registry = data.join(r"registry\registry.db");
        for _ in 0..30 {
            let mut db = std::fs::OpenOptions::new()
                .append(true)
                .open(&registry)
                .unwrap();
            db.write_all(b"page").unwrap();
            for suffix in ["-wal", "-shm"] {
                std::fs::write(data.join(format!(r"registry\registry.db{suffix}")), b"x").unwrap();
            }
        }
        step_for(&mut lab, std::time::Duration::from_millis(3_000));
        assert!(
            lab.runner.coordinator.queued().is_empty(),
            "zero queue entries: {:?}",
            lab.runner.coordinator.queued()
        );

        let staged = data.join(r"registry\registry.db.restore");
        std::fs::write(&staged, b"SQLite format 3\0restored").unwrap();
        std::fs::rename(&staged, &registry).unwrap();
        step_for(&mut lab, std::time::Duration::from_millis(3_000));
        let queued: Vec<(String, &'static str)> = lab
            .runner
            .coordinator
            .queued()
            .into_iter()
            .map(|(k, t)| (k.to_string(), t.as_str()))
            .collect();
        assert_eq!(queued, [("database@lane_1".to_string(), "CHANGE_HINT")]);
        let current = lab.runner.store.projection().current.clone().unwrap();
        let subject = current
            .subjects
            .iter()
            .find(|s| s.guard == "database")
            .unwrap();
        assert!(subject.dirty, "recorded dirty (STALE)");
    }

    /// A recovery request queues the own database subject as well as the
    /// Dependency targets (it was never collected in the fresh generation).
    #[test]
    fn recovery_queues_the_own_database_subject() {
        let mut lab = new_lab_with(Some(RootKey::Lane1), |state| {
            std::fs::write(state.join(crate::state::CURRENT_FILE), b"{").unwrap();
        });
        lab.runner.set_database_switches(true, true);
        assert!(lab.runner.store.projection().pause.is_some(), "paused");
        let mut recovery = request(Action::RequestScan, Scope::Lane1, None);
        recovery.mode = Some(Mode::Recovery);
        let answer = apply(&mut lab, &recovery);
        assert_eq!(answer.outcome, Outcome::Recovered, "{answer:?}");
        let queued: Vec<String> = lab
            .runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect();
        assert!(
            queued.contains(&"database@lane_1".to_string()),
            "{queued:?}"
        );
        assert!(
            queued
                .iter()
                .any(|k| k.ends_with("@lane_1") && !k.starts_with("database"))
        );
    }

    /// The `FOREIGN_SCOPE` detail spells the scope as requests do.
    #[test]
    fn the_foreign_scope_detail_spells_the_scope_as_requests_do() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        let answer = apply(
            &mut lab,
            &request(Action::RequestScan, Scope::Lane2, Some("database")),
        );
        let detail = answer.detail.unwrap();
        assert!(
            detail.ends_with("own environment lane_1; scope lane_2 is refused"),
            "{detail}"
        );
    }

    /// A collector that takes a batch and never finishes it.
    struct Hold;
    impl crate::coordinator::Collector for Hold {
        fn start(&mut self, _selection: &[crate::state::batch::SubjectDescriptor]) {}
        fn poll(
            &mut self,
            _current: Option<&crate::state::model::Current>,
        ) -> Option<Vec<(SubjectKey, crate::state::batch::Outcome)>> {
            None
        }
    }

    /// A due database entry whose subject is in the active batch (the start
    /// collection began after the slot) is advanced but not queued a second
    /// time; a due Dependency entry in the same situation is queued as before.
    #[test]
    fn a_due_database_entry_is_served_by_its_running_collection() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        let roots = lab.runner.source.roots().clone();
        let probe = FsMutationProbe {
            roots,
            launcher_dirs: Vec::new(),
            settle: std::time::Duration::ZERO,
            recent: std::time::Duration::ZERO,
        };
        lab.runner.coordinator = Coordinator::new(
            "host",
            CoordinatorTiming::DEFAULT,
            Some(Box::new(Hold)),
            Box::new(probe),
        );
        lab.runner.set_database_switches(true, true);
        let now = Timestamp::parse(NOW).expect("time");
        lab.runner.queue_initial_collections(now);
        lab.runner.coordinator.tick(&mut lab.runner.store, now);
        let database = SubjectKey {
            guard: "database".into(),
            physical_id: "lane_1".into(),
        };
        let root = SubjectKey {
            guard: "uv-world-root".into(),
            physical_id: "lane_1".into(),
        };
        assert!(lab.runner.coordinator.is_running(&database));
        assert!(lab.runner.coordinator.is_running(&root));
        assert!(lab.runner.coordinator.queued().is_empty());

        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        let due = |guard: &str| ScheduleEntry {
            cadence: Cadence::Daily,
            last_due: Some(past),
            catchup: true,
            ..ScheduleEntry::default_for(guard, "lane_1")
        };
        lab.runner
            .store
            .set_database_schedule_entries(vec![due("database")])
            .unwrap();
        lab.runner
            .store
            .set_schedule_entry(due("uv-world-root"))
            .unwrap();
        lab.runner.check_schedule(now);

        let queued: Vec<String> = lab
            .runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect();
        assert_eq!(
            queued,
            ["uv-world-root@lane_1"],
            "Dependency as before; the database run is the active one"
        );
        assert!(
            lab.runner
                .store
                .database_schedule_entry("database", "lane_1")
                .last_due
                > Some(past),
            "advanced"
        );
    }

    // --- the start rule -------------------------------------------------------

    /// Commit an observed Dependency subject `uv-world-root@<env>`.
    fn commit_dependency(lab: &mut Lab, env: &str, now: Timestamp) {
        use crate::state::batch::{ObservedFacts, Outcome, SubjectDescriptor};
        use crate::state::model::{Conformity, Fact, FactSource, SourceKind};
        let key = SubjectKey {
            guard: "uv-world-root".into(),
            physical_id: env.into(),
        };
        let fact = |kind| {
            Some(Fact {
                value: "1.0".into(),
                source: FactSource {
                    kind,
                    reference: "double".into(),
                },
                as_of: now,
            })
        };
        lab.runner
            .store
            .begin(
                &[SubjectDescriptor {
                    key: key.clone(),
                    host_id: "host".into(),
                    environment_aliases: vec![env.into()],
                    client_refs: None,
                }],
                now,
            )
            .unwrap();
        lab.runner
            .store
            .complete(
                &[(
                    key,
                    Outcome::Observed(ObservedFacts {
                        installed: fact(SourceKind::LocalInspection),
                        declared: fact(SourceKind::Declaration),
                        latest: None,
                        conformity: Conformity::Conforms,
                        source_identity: None,
                        rows: Vec::new(),
                        world_checks: None,
                        database_rows: Vec::new(),
                    }),
                )],
                now,
            )
            .unwrap();
    }

    fn queued_keys(lab: &Lab) -> Vec<String> {
        lab.runner
            .coordinator
            .queued()
            .iter()
            .map(|(k, _)| k.to_string())
            .collect()
    }

    /// Every start of an unpaused store queues `database@<own>`, collected
    /// before or not; a Dependency target is queued only when it was never
    /// collected (lane_1 collected: not queued; lane_2 never: queued). While
    /// the start collection runs, the earlier database result stays published.
    #[test]
    fn every_start_queues_the_database_subject_and_dependency_only_when_never_collected() {
        let mut lab = new_lab(Some(RootKey::Lane1));
        let roots = lab.runner.source.roots().clone();
        lab.runner.coordinator = Coordinator::new(
            "host",
            CoordinatorTiming::DEFAULT,
            Some(Box::new(Hold)),
            Box::new(FsMutationProbe {
                roots,
                launcher_dirs: Vec::new(),
                settle: std::time::Duration::ZERO,
                recent: std::time::Duration::ZERO,
            }),
        );
        let now = Timestamp::parse(NOW).expect("time");
        let data = lab
            .runner
            .source
            .roots()
            .root(RootKey::Lane1)
            .unwrap()
            .join(r"os_organism\var\data");
        commit_database(&mut lab, &data, now);
        commit_dependency(&mut lab, "lane_1", now);

        let lines = lab.runner.queue_initial_collections(now);

        let mut queued = queued_keys(&lab);
        queued.sort();
        assert_eq!(
            queued,
            ["database@lane_1", "uv-world-root@lane_2"],
            "{lines:?}"
        );
        assert!(
            lines.iter().any(|l| l.contains(
                "database@lane_1 start collection queued (at every start; the last observation stays published until it commits)"
            )),
            "{lines:?}"
        );
        lab.runner.coordinator.tick(&mut lab.runner.store, now);
        let current = lab.runner.store.projection().current.clone().unwrap();
        let database = current
            .subjects
            .iter()
            .find(|s| s.guard == "database")
            .unwrap();
        assert!(
            lab.runner.coordinator.is_running(&SubjectKey {
                guard: "database".into(),
                physical_id: "lane_1".into()
            }),
            "the start collection runs"
        );
        assert!(database.last_success_at.is_some(), "still published");
        assert_eq!(database.database_rows.len(), 2, "still published");
    }

    /// A paused store queues nothing at start: a durable pause (an attempt
    /// left RUNNING by a killed writer) and an unloadable `current.json`.
    #[test]
    fn a_paused_store_queues_no_start_collection() {
        let durable = new_lab_with(Some(RootKey::Lane1), |state| {
            let now = Timestamp::parse(NOW).expect("time");
            let (mut store, _) =
                Store::open(state, "lane-1", FreshnessPolicy::RULED, now).expect("open");
            store
                .begin(
                    &[crate::state::batch::SubjectDescriptor {
                        key: SubjectKey {
                            guard: "database".into(),
                            physical_id: "lane_1".into(),
                        },
                        host_id: "host".into(),
                        environment_aliases: vec!["lane_1".into()],
                        client_refs: None,
                    }],
                    now,
                )
                .expect("a RUNNING attempt");
        });
        let corrupt = new_lab_with(Some(RootKey::Lane1), |state| {
            std::fs::write(state.join(crate::state::CURRENT_FILE), b"{").unwrap();
        });
        for (case, mut lab) in [("durable pause", durable), ("unloadable", corrupt)] {
            assert!(lab.runner.store.projection().pause.is_some(), "{case}");
            let now = Timestamp::parse(NOW).expect("time");
            lab.runner.queue_initial_collections(now);
            assert!(
                !queued_keys(&lab).iter().any(|k| k.starts_with("database@")),
                "{case}: {:?}",
                queued_keys(&lab)
            );
        }
    }

    /// The Dispatch with a recording double per kind; the database double
    /// answers every key not observed once released (enough for counting).
    #[derive(Clone, Default)]
    struct Count {
        starts: std::sync::Arc<std::sync::Mutex<Vec<Vec<SubjectKey>>>>,
        selected: std::sync::Arc<std::sync::Mutex<Vec<SubjectKey>>>,
    }
    impl crate::coordinator::Collector for Count {
        fn start(&mut self, selection: &[crate::state::batch::SubjectDescriptor]) {
            let keys: Vec<SubjectKey> = selection.iter().map(|d| d.key.clone()).collect();
            self.starts.lock().unwrap().push(keys.clone());
            *self.selected.lock().unwrap() = keys;
        }
        fn poll(
            &mut self,
            _current: Option<&crate::state::model::Current>,
        ) -> Option<Vec<(SubjectKey, crate::state::batch::Outcome)>> {
            let keys = std::mem::take(&mut *self.selected.lock().unwrap());
            (!keys.is_empty()).then(|| {
                keys.into_iter()
                    .map(|key| {
                        let error = crate::state::model::ObserverError::new(
                            crate::state::model::ObserverErrorCode::CollectionFailed,
                            "double",
                            Timestamp::parse(NOW).expect("time"),
                        );
                        (key, crate::state::batch::Outcome::Unobserved(error))
                    })
                    .collect()
            })
        }
    }

    /// An already collected database subject and a due database schedule at
    /// start give exactly one database collection: the start collection runs
    /// when the schedule comes due and serves its slot (`last_due` advanced,
    /// `last_run` recorded). With a change hint at start as well (it holds the
    /// key queued for the quiet window) it is still exactly one.
    #[test]
    fn a_collected_subject_a_due_schedule_and_a_hint_at_start_give_one_collection() {
        for with_hint in [false, true] {
            one_collection_at_start(with_hint);
        }
    }

    fn one_collection_at_start(with_hint: bool) {
        use crate::collector::database::Dispatch;
        let mut lab = new_lab(Some(RootKey::Lane1));
        lab.runner.set_database_switches(true, true);
        let (dependency, database) = (Count::default(), Count::default());
        let roots = lab.runner.source.roots().clone();
        lab.runner.coordinator = Coordinator::new(
            "host",
            CoordinatorTiming::DEFAULT,
            Some(Box::new(Dispatch::new(
                Box::new(dependency.clone()),
                Some(Box::new(database.clone())),
            ))),
            Box::new(FsMutationProbe {
                roots,
                launcher_dirs: Vec::new(),
                settle: std::time::Duration::ZERO,
                recent: std::time::Duration::ZERO,
            }),
        );
        let now = Timestamp::parse(NOW).expect("time");
        let data = lab
            .runner
            .source
            .roots()
            .root(RootKey::Lane1)
            .unwrap()
            .join(r"os_organism\var\data");
        commit_database(&mut lab, &data, now);
        let past = Timestamp::parse("2026-11-01T03:00:00.000Z").expect("time");
        lab.runner
            .store
            .set_database_schedule_entries(vec![ScheduleEntry {
                cadence: Cadence::Daily,
                last_due: Some(past),
                catchup: true,
                ..ScheduleEntry::default_for("database", "lane_1")
            }])
            .unwrap();
        let key = SubjectKey {
            guard: "database".into(),
            physical_id: "lane_1".into(),
        };

        // The start: the start collection (and a hint from the start), then steps.
        lab.runner.queue_initial_collections(now);
        if with_hint {
            lab.runner.coordinator.hint(
                &mut lab.runner.store,
                &key,
                crate::state::model::StaleCode::ChangeHint,
                "registry.db",
                now,
            );
        }
        for _ in 0..6 {
            lab.runner.step(std::time::Instant::now(), now);
        }

        let database_starts: Vec<Vec<SubjectKey>> = database.starts.lock().unwrap().clone();
        assert_eq!(
            database_starts,
            [vec![key.clone()]],
            "exactly one database collection (hint: {with_hint})"
        );
        let entry = lab
            .runner
            .store
            .database_schedule_entry("database", "lane_1");
        assert!(entry.last_due > Some(past), "the slot was served");
        assert!(entry.last_run.is_some(), "recorded by the one collection");
        assert!(
            dependency
                .starts
                .lock()
                .unwrap()
                .iter()
                .flatten()
                .all(|k| k.guard != "database")
        );
    }
}
