//! One running Observer instance: the store, the ChangeSource, the Coordinator
//! and the schedule, stepped by the binary's loop. Every step returns the terminal
//! lines it produced (already rate-limited).

use std::time::Instant;

use crate::change::{Change, ChangeSource, ScopeCoverage, key_identity};
use crate::console::{LineKind, RateLimiter};
use crate::coordinator::{Coordinator, Notice, Trigger};
use crate::schedule::{self, LocalClock};
use crate::state::Store;
use crate::state::model::{Cadence, StaleCode, SubjectKey};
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
    has_collector: bool,
    clock: Box<dyn LocalClock>,
}

impl Runner {
    pub fn new(
        store: Store,
        source: ChangeSource,
        coordinator: Coordinator,
        has_collector: bool,
        clock: Box<dyn LocalClock>,
    ) -> Self {
        Self {
            store,
            source,
            coordinator,
            lines: RateLimiter::new(RateLimiter::INTERVAL),
            has_collector,
            clock,
        }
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
            published_at: now,
        }
    }

    /// Initial collection (BL-192 AP-5 MUST 9): every configured target none of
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

    /// Start recheck (BL-192 AP-4 MUST 8): subjects whose stored source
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
        let notices = self.coordinator.tick(&mut self.store, now);
        self.record_runs(&notices, now);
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
        let due = schedule::due(&schedule.entries, now, &*self.clock, schedule::GRACE);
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

    /// A completed batch sets `last_run` of the scheduled scopes it observed.
    fn record_runs(&mut self, notices: &[Notice], now: Timestamp) {
        let projection = self.store.projection();
        let (Some(schedule), None) = (&projection.schedule, &projection.pause) else {
            return;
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
        if !updated.is_empty() {
            let _ = self.store.set_schedule_entries(updated);
        }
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
                    if self.has_collector {
                        format!("{key} queued ({})", trigger.as_str())
                    } else {
                        format!(
                            "{key} queued ({}); no collector in this build, no batch starts",
                            trigger.as_str()
                        )
                    },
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
                .any(|s| s.physical_id == env.as_str() && s.last_success_at.is_some())
        })
        .filter_map(|(env, _)| {
            roots.worlds(*env).first().map(|world| SubjectKey {
                guard: (*world).to_string(),
                physical_id: env.as_str().to_string(),
            })
        })
        .collect()
}
