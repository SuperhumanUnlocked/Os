//! The Coordinator: turns hints, coverage gaps, manual requests
//! and due schedules into at most one active batch per instance.
//!
//! - **Queue.** Keyed by the subject, after resolving an environment alias to
//!   the subject that carries it, so one physical subject is queued once. A
//!   hint or gap first persists the subject dirty/STALE (once: a subject already
//!   dirty and QUEUED is not written again) and then queues it, due after a quiet
//!   window that each further hint restarts, at the latest `max_delay` after the
//!   first. A manual or scheduled request is due at once.
//! - **One batch.** A batch starts only when none is active and a collector is
//!   attached; a manual request while one is active is `BUSY`. The collector is a
//!   seam ([`Collector`]); without one a hint is persisted and queued and no
//!   batch starts.
//! - **Mutation awareness.** Before a batch, and again on its result, each
//!   subject's defining files must be stable and no installation in progress
//!   ([`MutationProbe`]); the identity after must equal the identity before.
//!   Otherwise the subject is `WAITING_FOR_MUTATION` and retried with bounded
//!   exponential backoff; when the wait limit passes it is recorded STALE (or
//!   UNKNOWN) with `MUTATION_TIMEOUT`. Other subjects continue, and none of this
//!   pauses the instance: only Observer integrity failures do (the store's
//!   recovery rules).

use std::collections::BTreeMap;
use std::path::PathBuf;
use std::time::{Duration, SystemTime};

use crate::change::identity::scope_identity;
use crate::change::{RootSet, Scope};
use crate::state::batch::{Outcome, SubjectDescriptor};
use crate::state::model::{
    Current, ObserverError, ObserverErrorCode, StaleCode, StaleReason, SubjectKey,
};
use crate::state::{Store, StoreError};
use crate::timestamp::Timestamp;

/// The batch collector seam. `start` begins collecting for the selection;
/// `poll` returns the outcomes once they are complete.
pub trait Collector {
    /// The subjects one batch covers when `due` is due; queued subjects among
    /// them are taken off the queue (coalesced). Default: exactly `due`.
    fn batch_for(&mut self, due: &[SubjectKey]) -> Vec<SubjectKey> {
        due.to_vec()
    }
    fn start(&mut self, selection: &[SubjectDescriptor]);
    /// The outcomes once complete; `current` is the last committed generation.
    fn poll(&mut self, current: Option<&Current>) -> Option<Vec<(SubjectKey, Outcome)>>;
    /// The batch's outcomes were committed.
    fn committed(&mut self) {}
    /// End any running collection now (shutdown).
    fn shutdown(&mut self) {}
    /// Terminal lines the collector produced since the last call.
    fn lines(&mut self) -> Vec<String> {
        Vec::new()
    }
}

/// Whether a subject's defining files are settled.
pub trait MutationProbe {
    fn check(&mut self, key: &SubjectKey) -> Probe;
    /// Every key of a batch; the default checks them one by one.
    fn check_all(&mut self, keys: &[SubjectKey]) -> Vec<Probe> {
        keys.iter().map(|key| self.check(key)).collect()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Probe {
    /// Settled; the identity of the defining files (`None` outside the table).
    Stable { identity: Option<String> },
    /// Changing, or an installation shows activity.
    Mutating { evidence: String },
}

/// Queue and backoff timing.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CoordinatorTiming {
    /// A hinted subject is due this long after its last hint...
    pub quiet: Duration,
    /// ...but at the latest this long after its first.
    pub max_delay: Duration,
    /// The first retry of a waiting subject; doubled per retry up to `backoff_max`.
    pub backoff_first: Duration,
    pub backoff_max: Duration,
    /// A subject waiting longer than this is recorded MUTATION_TIMEOUT.
    pub wait_limit: Duration,
}

impl CoordinatorTiming {
    pub const DEFAULT: Self = Self {
        quiet: Duration::from_secs(5),
        max_delay: Duration::from_secs(60),
        backoff_first: Duration::from_secs(5),
        backoff_max: Duration::from_secs(60),
        wait_limit: Duration::from_secs(600),
    };
}

/// Why a subject is queued.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Trigger {
    Hint(StaleCode),
    Manual,
    Scheduled,
}

impl Trigger {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Hint(code) => code.as_str(),
            Self::Manual => "MANUAL",
            Self::Scheduled => "SCHEDULED",
        }
    }
}

/// What happened, for the terminal.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Notice {
    /// The subject was written dirty/STALE (once per gap).
    Persisted {
        key: SubjectKey,
        code: StaleCode,
    },
    Queued {
        key: SubjectKey,
        trigger: Trigger,
    },
    /// A manual request while a batch is active.
    Busy {
        key: SubjectKey,
    },
    Waiting {
        key: SubjectKey,
        evidence: String,
        retry_in: Duration,
    },
    WaitExpired {
        key: SubjectKey,
    },
    BatchStarted {
        keys: Vec<SubjectKey>,
    },
    BatchCompleted {
        generation: u64,
        keys: Vec<SubjectKey>,
    },
    /// The store refused or failed a write; the work stays queued.
    StoreRefused {
        error: String,
    },
}

#[derive(Debug, Clone)]
struct Queued {
    trigger: Trigger,
    first: Timestamp,
    due: Timestamp,
}

#[derive(Debug, Clone)]
struct Waiting {
    since: Timestamp,
    attempts: u32,
    next_try: Timestamp,
}

struct Active {
    identities: BTreeMap<SubjectKey, Option<String>>,
}

pub struct Coordinator {
    host_id: String,
    timing: CoordinatorTiming,
    queue: BTreeMap<SubjectKey, Queued>,
    waiting: BTreeMap<SubjectKey, Waiting>,
    active: Option<Active>,
    collector: Option<Box<dyn Collector>>,
    probe: Box<dyn MutationProbe>,
}

impl Coordinator {
    pub fn new(
        host_id: &str,
        timing: CoordinatorTiming,
        collector: Option<Box<dyn Collector>>,
        probe: Box<dyn MutationProbe>,
    ) -> Self {
        Self {
            host_id: host_id.to_string(),
            timing,
            queue: BTreeMap::new(),
            waiting: BTreeMap::new(),
            active: None,
            collector,
            probe,
        }
    }

    pub fn is_active(&self) -> bool {
        self.active.is_some()
    }

    /// Whether `key` is a subject of the active batch.
    pub fn is_running(&self, key: &SubjectKey) -> bool {
        self.active
            .as_ref()
            .is_some_and(|active| active.identities.contains_key(key))
    }

    /// The queued subjects and why each is queued.
    pub fn queued(&self) -> Vec<(SubjectKey, Trigger)> {
        self.queue
            .iter()
            .map(|(key, q)| (key.clone(), q.trigger))
            .collect()
    }

    pub fn waiting(&self) -> Vec<SubjectKey> {
        self.waiting.keys().cloned().collect()
    }

    /// A change hint or coverage gap for `key`: persist dirty/STALE once, queue.
    pub fn hint(
        &mut self,
        store: &mut Store,
        key: &SubjectKey,
        code: StaleCode,
        detail: &str,
        now: Timestamp,
    ) -> Vec<Notice> {
        let key = resolve(store, key);
        let mut notices = Vec::new();
        let reason = StaleReason {
            code,
            detail: detail.to_string(),
            at: now,
        };
        match store.mark(&[(self.descriptor(store, &key), reason)], now) {
            Ok(true) => notices.push(Notice::Persisted {
                key: key.clone(),
                code,
            }),
            Ok(false) => {}
            Err(error) => notices.push(Notice::StoreRefused {
                error: error.to_string(),
            }),
        }
        let due = now.plus(self.timing.quiet);
        let first_seen = self.queue.get(&key).map(|q| q.first).unwrap_or(now);
        let cap = first_seen.plus(self.timing.max_delay);
        let newly = !self.queue.contains_key(&key);
        self.queue.insert(
            key.clone(),
            Queued {
                trigger: Trigger::Hint(code),
                first: first_seen,
                due: due.min(cap),
            },
        );
        if newly {
            notices.push(Notice::Queued {
                key,
                trigger: Trigger::Hint(code),
            });
        }
        notices
    }

    /// A manual re-observation request: `BUSY` while a batch is active.
    pub fn request(&mut self, store: &Store, key: &SubjectKey, now: Timestamp) -> Notice {
        let key = resolve(store, key);
        if self.active.is_some() {
            return Notice::Busy { key };
        }
        self.enqueue_now(key.clone(), Trigger::Manual, now);
        Notice::Queued {
            key,
            trigger: Trigger::Manual,
        }
    }

    /// Due schedules: queue their subjects at once (shared subjects once).
    pub fn schedule(&mut self, store: &Store, keys: &[SubjectKey], now: Timestamp) -> Vec<Notice> {
        let mut notices = Vec::new();
        for key in keys {
            let key = resolve(store, key);
            if !self.queue.contains_key(&key) {
                notices.push(Notice::Queued {
                    key: key.clone(),
                    trigger: Trigger::Scheduled,
                });
            }
            self.enqueue_now(key, Trigger::Scheduled, now);
        }
        notices
    }

    fn enqueue_now(&mut self, key: SubjectKey, trigger: Trigger, now: Timestamp) {
        let first = self.queue.get(&key).map(|q| q.first).unwrap_or(now);
        self.queue.insert(
            key,
            Queued {
                trigger,
                first,
                due: now,
            },
        );
    }

    /// Advance: finish an active batch whose outcomes are in, expire or retry
    /// waits, and start the next batch from the due queue.
    pub fn tick(&mut self, store: &mut Store, now: Timestamp) -> Vec<Notice> {
        let mut notices = Vec::new();
        if self.active.is_some() {
            let projection = store.projection();
            let current = projection.current.as_ref();
            let Some(outcomes) = self.collector.as_mut().and_then(|c| c.poll(current)) else {
                return notices;
            };
            self.finish(store, outcomes, now, &mut notices);
        }

        let mut expired = Vec::new();
        let mut retry = Vec::new();
        for (key, wait) in &self.waiting {
            if now >= wait.since.plus(self.timing.wait_limit) {
                expired.push(key.clone());
            } else if now >= wait.next_try && !self.queue.contains_key(key) {
                retry.push(key.clone());
            }
        }
        if !expired.is_empty() {
            let reason = StaleReason {
                code: StaleCode::MutationTimeout,
                detail: format!(
                    "defining files or an installation did not settle within {} s",
                    self.timing.wait_limit.as_secs()
                ),
                at: now,
            };
            let error = ObserverError::new(
                ObserverErrorCode::MutationInProgress,
                reason.detail.clone(),
                now,
            );
            match store.mark_unobservable(&expired, &reason, &error, now) {
                Ok(_) => {
                    for key in expired {
                        self.waiting.remove(&key);
                        self.queue.remove(&key);
                        notices.push(Notice::WaitExpired { key });
                    }
                }
                Err(error) => notices.push(Notice::StoreRefused {
                    error: error.to_string(),
                }),
            }
        }
        for key in retry {
            self.enqueue_now(key, Trigger::Hint(StaleCode::ChangeHint), now);
        }

        if self.collector.is_none() || self.active.is_some() {
            return notices;
        }
        let due: Vec<SubjectKey> = self
            .queue
            .iter()
            .filter(|(_, q)| q.due <= now)
            .map(|(key, _)| key.clone())
            .collect();
        if due.is_empty() {
            return notices;
        }
        let batch = self
            .collector
            .as_mut()
            .expect("checked above")
            .batch_for(&due);
        for key in &batch {
            self.queue.remove(key);
        }
        let probes = self.probe.check_all(&batch);
        let mut selection = Vec::new();
        let mut identities = BTreeMap::new();
        for (key, probe) in batch.into_iter().zip(probes) {
            match probe {
                Probe::Stable { identity } => {
                    self.waiting.remove(&key);
                    selection.push(self.descriptor(store, &key));
                    identities.insert(key, identity);
                }
                Probe::Mutating { evidence } => {
                    self.queue.remove(&key);
                    let retry_in = self.wait(&key, now);
                    notices.push(Notice::Waiting {
                        key,
                        evidence,
                        retry_in,
                    });
                }
            }
        }
        if selection.is_empty() {
            return notices;
        }
        match store.begin(&selection, now) {
            Ok(_) => {
                self.collector
                    .as_mut()
                    .expect("checked above")
                    .start(&selection);
                notices.push(Notice::BatchStarted {
                    keys: selection.iter().map(|d| d.key.clone()).collect(),
                });
                self.active = Some(Active { identities });
            }
            Err(error) => {
                for descriptor in &selection {
                    self.enqueue_now(descriptor.key.clone(), Trigger::Manual, now);
                }
                notices.push(Notice::StoreRefused {
                    error: error.to_string(),
                });
            }
        }
        notices
    }

    /// Queue `key` at once (a coverage recovery, an initial collection).
    pub fn enqueue(
        &mut self,
        store: &Store,
        key: &SubjectKey,
        trigger: Trigger,
        now: Timestamp,
    ) -> Vec<Notice> {
        let key = resolve(store, key);
        let newly = !self.queue.contains_key(&key);
        self.enqueue_now(key.clone(), trigger, now);
        if newly {
            vec![Notice::Queued { key, trigger }]
        } else {
            Vec::new()
        }
    }

    /// Terminal lines of the collector.
    pub fn collector_lines(&mut self) -> Vec<String> {
        self.collector
            .as_mut()
            .map(|c| c.lines())
            .unwrap_or_default()
    }

    /// Shutdown: end a running collection and record its subjects as not
    /// observed (`ATTEMPT_INTERRUPTED`), so no attempt is left RUNNING.
    pub fn abort(&mut self, store: &mut Store, reason: &str, now: Timestamp) -> Vec<Notice> {
        let Some(active) = self.active.take() else {
            return Vec::new();
        };
        if let Some(collector) = self.collector.as_mut() {
            collector.shutdown();
        }
        let error = ObserverError::new(ObserverErrorCode::AttemptInterrupted, reason, now);
        let keys: Vec<SubjectKey> = active.identities.keys().cloned().collect();
        let outcomes: Vec<(SubjectKey, Outcome)> = keys
            .iter()
            .map(|key| (key.clone(), Outcome::Unobserved(error.clone())))
            .collect();
        match store.complete(&outcomes, now) {
            Ok(projection) => vec![Notice::BatchCompleted {
                generation: projection.current.as_ref().map_or(0, |c| c.generation),
                keys,
            }],
            Err(error) => vec![Notice::StoreRefused {
                error: error.to_string(),
            }],
        }
    }

    fn finish(
        &mut self,
        store: &mut Store,
        outcomes: Vec<(SubjectKey, Outcome)>,
        now: Timestamp,
        notices: &mut Vec<Notice>,
    ) {
        let active = self.active.take().expect("an active batch");
        let mut final_outcomes = Vec::new();
        for (key, outcome) in outcomes {
            let before = active.identities.get(&key).cloned().flatten();
            let settled = match self.probe.check(&key) {
                Probe::Stable { identity } if identity == before => Ok(identity),
                Probe::Stable { .. } => {
                    Err("the defining files changed during the batch".to_string())
                }
                Probe::Mutating { evidence } => Err(evidence),
            };
            match (settled, outcome) {
                (Ok(identity), Outcome::Observed(mut facts)) => {
                    facts.source_identity = identity;
                    final_outcomes.push((key, Outcome::Observed(facts)));
                }
                (Ok(_), outcome) => final_outcomes.push((key, outcome)),
                (Err(evidence), _) => {
                    let error = ObserverError::new(
                        ObserverErrorCode::MutationDuringCollection,
                        evidence.clone(),
                        now,
                    );
                    final_outcomes.push((key.clone(), Outcome::Unobserved(error)));
                    let retry_in = self.wait(&key, now);
                    notices.push(Notice::Waiting {
                        key,
                        evidence,
                        retry_in,
                    });
                }
            }
        }
        let keys: Vec<SubjectKey> = active.identities.keys().cloned().collect();
        let result = match store.complete(&final_outcomes, now) {
            Err(StoreError::Refused(refusal)) => {
                // The collector's answer did not qualify: record every selected
                // subject as not observed, so the attempt never stays RUNNING.
                let error = ObserverError::new(
                    ObserverErrorCode::CollectionFailed,
                    format!("collector outcome refused: {refusal}"),
                    now,
                );
                let all: Vec<(SubjectKey, Outcome)> = keys
                    .iter()
                    .map(|key| (key.clone(), Outcome::Unobserved(error.clone())))
                    .collect();
                store.complete(&all, now)
            }
            other => other,
        };
        match result {
            Ok(projection) => {
                if let Some(collector) = self.collector.as_mut() {
                    collector.committed();
                }
                notices.push(Notice::BatchCompleted {
                    generation: projection.current.as_ref().map_or(0, |c| c.generation),
                    keys,
                });
            }
            Err(error) => notices.push(Notice::StoreRefused {
                error: error.to_string(),
            }),
        }
    }

    /// Start or extend a subject's wait; returns the delay until its retry.
    fn wait(&mut self, key: &SubjectKey, now: Timestamp) -> Duration {
        let entry = self.waiting.entry(key.clone()).or_insert(Waiting {
            since: now,
            attempts: 0,
            next_try: now,
        });
        let factor = 1u32 << entry.attempts.min(16);
        let delay = (self.timing.backoff_first * factor).min(self.timing.backoff_max);
        entry.attempts += 1;
        entry.next_try = now.plus(delay);
        delay
    }

    fn descriptor(&self, store: &Store, key: &SubjectKey) -> SubjectDescriptor {
        let projection = store.projection();
        match projection.current.as_ref().and_then(|c| c.subject(key)) {
            Some(subject) => SubjectDescriptor {
                key: key.clone(),
                host_id: subject.host_id.clone(),
                environment_aliases: subject.environment_aliases.clone(),
                client_refs: subject.client_refs.clone(),
            },
            None => SubjectDescriptor {
                key: key.clone(),
                host_id: self.host_id.clone(),
                environment_aliases: vec![key.physical_id.clone()],
                client_refs: None,
            },
        }
    }
}

/// The subject a key names: itself when known, else the known subject of the
/// same guard that carries `physical_id` as an environment alias.
fn resolve(store: &Store, key: &SubjectKey) -> SubjectKey {
    let projection = store.projection();
    let Some(current) = projection.current.as_ref() else {
        return key.clone();
    };
    if current.subject(key).is_some() {
        return key.clone();
    }
    current
        .subjects
        .iter()
        .find(|s| s.guard == key.guard && s.environment_aliases.contains(&key.physical_id))
        .map(|s| s.key())
        .unwrap_or_else(|| key.clone())
}

/// The file-system probe. Stable means: two reads of each scope identity
/// `settle` apart agree (one settle for a whole batch), and neither the scope's
/// venv directories (and their `Lib\site-packages`) nor the launcher's install
/// directories were written within `recent`. A heuristic over directory write
/// times: an installer that writes nothing there, or pauses longer than
/// `recent`, is not seen.
pub struct FsMutationProbe {
    pub roots: RootSet,
    /// The launcher's `.venv` and its `site-packages`.
    pub launcher_dirs: Vec<PathBuf>,
    pub settle: Duration,
    pub recent: Duration,
}

impl FsMutationProbe {
    pub const SETTLE: Duration = Duration::from_secs(1);
    pub const RECENT: Duration = Duration::from_secs(10);

    fn recently_written(&self, path: &std::path::Path) -> bool {
        std::fs::metadata(path)
            .and_then(|meta| meta.modified())
            .ok()
            .and_then(|modified| SystemTime::now().duration_since(modified).ok())
            .is_some_and(|age| age < self.recent)
    }

    fn scope_of(&self, key: &SubjectKey) -> Option<Scope> {
        Scope::of_key(key).filter(|scope| self.roots.worlds(scope.env).contains(&scope.world))
    }

    fn judge(&self, scope: Option<Scope>, first: &Option<String>, second: Option<String>) -> Probe {
        let mut watched = self.launcher_dirs.clone();
        if let Some(scope) = scope {
            if *first != second {
                return Probe::Mutating {
                    evidence: format!(
                        "defining files of {scope} changed within {} ms",
                        self.settle.as_millis()
                    ),
                };
            }
            for (_, row, dir) in self.roots.rows(scope.env) {
                if row.world == scope.world && row.files.contains(&"pyvenv.cfg") {
                    watched.push(dir.join("Lib").join("site-packages"));
                    watched.push(dir);
                }
            }
        }
        if let Some(busy) = watched.iter().find(|path| self.recently_written(path)) {
            return Probe::Mutating {
                evidence: format!(
                    "{} was written within the last {} s (installation in progress?)",
                    busy.display(),
                    self.recent.as_secs()
                ),
            };
        }
        Probe::Stable { identity: second }
    }
}

impl MutationProbe for FsMutationProbe {
    fn check(&mut self, key: &SubjectKey) -> Probe {
        self.check_all(std::slice::from_ref(key)).remove(0)
    }

    fn check_all(&mut self, keys: &[SubjectKey]) -> Vec<Probe> {
        let scopes: Vec<Option<Scope>> = keys.iter().map(|key| self.scope_of(key)).collect();
        let identity =
            |scope: &Option<Scope>| scope.map(|s| scope_identity(&self.roots, s.env, s.world));
        let first: Vec<Option<String>> = scopes.iter().map(identity).collect();
        if scopes.iter().any(Option::is_some) {
            std::thread::sleep(self.settle);
        }
        scopes
            .iter()
            .zip(first)
            .map(|(scope, first)| {
                let second = identity(scope);
                self.judge(*scope, &first, second)
            })
            .collect()
    }
}

#[cfg(test)]
mod tests;
