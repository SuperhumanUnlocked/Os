//! One running Observer instance: the store, the ChangeSource and the
//! Coordinator, stepped by the binary's loop. Every step returns the terminal
//! lines it produced (already rate-limited).

use std::time::Instant;

use crate::change::{Change, ChangeSource, ScopeCoverage, key_identity};
use crate::console::{LineKind, RateLimiter};
use crate::coordinator::{Coordinator, Notice, Trigger};
use crate::state::Store;
use crate::state::model::{StaleCode, SubjectKey};
use crate::timestamp::Timestamp;

pub struct Runner {
    pub store: Store,
    pub source: ChangeSource,
    pub coordinator: Coordinator,
    lines: RateLimiter,
    has_collector: bool,
}

impl Runner {
    pub fn new(
        store: Store,
        source: ChangeSource,
        coordinator: Coordinator,
        has_collector: bool,
    ) -> Self {
        Self {
            store,
            source,
            coordinator,
            lines: RateLimiter::new(RateLimiter::INTERVAL),
            has_collector,
        }
    }

    /// The watch summary for the start facts.
    pub fn watch_summary(&self) -> String {
        let scopes = self.source.scopes();
        let (mut dirs, mut absent, mut lost) = (0, 0, 0);
        for scope in &scopes {
            match self.source.coverage(*scope) {
                ScopeCoverage::Watched { dirs: d, absent: a } => {
                    dirs += d;
                    absent += a;
                }
                ScopeCoverage::Lost => lost += 1,
            }
        }
        format!(
            "{} scope(s) in {} root(s): {dirs} directories watched, {absent} absent, {lost} scope(s) without coverage",
            scopes.len(),
            self.source.roots().len()
        )
    }

    /// Start recheck (BL-192 AP-4 MUST 8): subjects whose stored source
    /// identity differs from their files now become dirty and queued; the rest
    /// are not touched. A paused store is not rechecked.
    pub fn start_recheck(&mut self, now: Timestamp) -> Vec<String> {
        if self.store.projection().pause.is_some() {
            return Vec::new();
        }
        let roots = self.source.roots().to_vec();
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
                }
            }
        }
        let notices = self.coordinator.tick(&mut self.store, now);
        out.extend(self.render(notices, instant));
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
