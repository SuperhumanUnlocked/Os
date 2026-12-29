//! The Observer's durable current state.
//!
//! A state directory holds `current.json` (one complete generation,
//! [`model::Current`]), `schedule.json` (the Dependency schedule,
//! [`model::Schedule`]) and, once a database schedule was set,
//! `schedule_database.json` (the database schedule, the same shape; PL ruling
//! 2026-11-30: `schedule.json` never holds a database entry, because an
//! Observer of v1.8.0 loops on one). [`Store`] is their single writer:
//!
//! - **Commit.** The next document is written to a temporary file in the same
//!   directory (`.<name>.<pid>.<nanos>.tmp`), flushed to disk
//!   (`FlushFileBuffers`), closed, and moved over the target with
//!   `MoveFileExW(MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`. Only
//!   after that returns is the in-memory projection replaced. Any failure
//!   returns an error, removes the temporary file and leaves file and
//!   projection as they were. A reader therefore sees the old or the new
//!   document whole, never a mix (atomic visibility on NTFS); after a power
//!   loss NTFS does not promise which of the two survives.
//! - **One writer.** [`lock::InstanceLock`] (a named mutex, no file) refuses a
//!   second Observer or `rebuild-state` on the same directory while the first
//!   lives; the kernel releases it when the process ends.
//! - **Start recovery** ([`Store::open`]): leftover temporary files of a killed
//!   writer are removed; no `current.json` is the empty generation 0; a valid
//!   one is loaded; one with a RUNNING attempt is first committed as
//!   INTERRUPTED and AUTO_PAUSED. A corrupt document, an unknown
//!   `schema_version` or another instance's `current.json` pauses the store in
//!   memory and leaves the file untouched. A `current.json` of the previous
//!   schema ([`model::READABLE_SCHEMA_VERSIONS`]) is no pause: it is read as it
//!   is and written in this build's schema by the next commit. A paused store refuses every write;
//!   only [`rebuild_state`] clears a pause.
//! - **The database schedule** never pauses the store: an unloadable
//!   `schedule_database.json` (not JSON, an unknown schema, another instance,
//!   a failed check) only disables database schedules
//!   ([`DatabaseSchedule::Unloadable`]); it is left byte for byte until
//!   [`repair_database_schedule`] (or `rebuild-state`) replaces it. An absent
//!   file is no schedule and is not created until one is set.

pub mod batch;
mod fault;
pub mod freshness;
pub mod lock;
pub mod model;

use std::fmt;
use std::io::{self, Write as _};
use std::os::windows::ffi::OsStrExt as _;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use arc_swap::ArcSwap;
use serde::Serialize;
use serde::de::DeserializeOwned;
use serde_json::Value;
use windows_sys::Win32::Foundation::{ERROR_ACCESS_DENIED, ERROR_SHARING_VIOLATION};
use windows_sys::Win32::Storage::FileSystem::{
    MOVEFILE_REPLACE_EXISTING, MOVEFILE_WRITE_THROUGH, MoveFileExW,
};

use self::batch::{BatchRefusal, Outcome, SubjectDescriptor};
use self::freshness::FreshnessPolicy;
use self::lock::{InstanceLock, LockError};
use self::model::{
    AttemptOutcome, Current, ObserverError, Pause, PauseReason, READABLE_SCHEMA_VERSIONS,
    SCHEDULE_SCHEMA_VERSION, Schedule, ScheduleEntry, StaleCode, StaleReason, SubjectKey,
};
use crate::timestamp::Timestamp;

pub const CURRENT_FILE: &str = "current.json";
pub const SCHEDULE_FILE: &str = "schedule.json";
pub const DATABASE_SCHEDULE_FILE: &str = "schedule_database.json";
/// A replace refused because another process has the target open without
/// delete sharing (a reader, a virus scanner) is retried this often.
const REPLACE_ATTEMPTS: u32 = 20;
const REPLACE_BACKOFF: Duration = Duration::from_millis(25);

/// The step of a file replacement that failed, and why.
pub(crate) type FileError = (&'static str, io::Error);

/// What readers see: the last committed documents and the pause, if any.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Projection {
    /// `None` when `current.json` could not be loaded (the store is paused).
    pub current: Option<Current>,
    /// `None` when `schedule.json` could not be loaded (the store is paused).
    pub schedule: Option<Schedule>,
    /// A durable pause (in `current`) or an in-memory one (file not loadable).
    pub pause: Option<Pause>,
    /// `schedule_database.json`; never a pause.
    pub database_schedule: DatabaseSchedule,
}

/// The state of `schedule_database.json`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DatabaseSchedule {
    /// No file: no database schedule (written at the first set).
    Absent,
    Loaded(Schedule),
    /// Not loadable: database schedules are disabled until it is repaired.
    Unloadable(Pause),
}

impl DatabaseSchedule {
    /// The entries in force (none when absent or unloadable).
    pub fn entries(&self) -> &[ScheduleEntry] {
        match self {
            Self::Loaded(schedule) => &schedule.entries,
            Self::Absent | Self::Unloadable(_) => &[],
        }
    }

    /// `ABSENT`, `LOADED` or `UNLOADABLE`.
    pub fn state(&self) -> &'static str {
        match self {
            Self::Absent => "ABSENT",
            Self::Loaded(_) => "LOADED",
            Self::Unloadable(_) => "UNLOADABLE",
        }
    }

    fn read(dir: &Path, instance: &str, now: Timestamp) -> Result<Self, StoreError> {
        Ok(
            match read_document::<Schedule>(dir, DATABASE_SCHEDULE_FILE, instance, now)? {
                Loaded::Absent => Self::Absent,
                Loaded::Valid(schedule) => Self::Loaded(schedule),
                Loaded::Paused(pause) => Self::Unloadable(pause),
            },
        )
    }
}

/// What [`Store::open`] did besides loading.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct OpenReport {
    /// Leftover temporary files of a killed writer that were removed.
    pub removed_temporaries: Vec<String>,
    /// The id of a RUNNING attempt that was committed as INTERRUPTED.
    pub interrupted_attempt: Option<String>,
}

#[derive(Debug)]
pub enum StoreError {
    /// Another live process is the writer of this directory.
    Locked { dir: PathBuf, name: String },
    /// A transition was refused; nothing was committed.
    Refused(BatchRefusal),
    /// `schedule_database.json` is not loadable: database schedules are
    /// disabled; nothing was written.
    DatabaseScheduleUnloadable(String),
    /// A file operation failed; nothing was committed.
    Io {
        action: &'static str,
        path: PathBuf,
        error: io::Error,
    },
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Locked { dir, name } => write!(
                f,
                "observer state refused: {}: another live Observer holds it ({name})",
                dir.display()
            ),
            Self::Refused(refusal) => write!(f, "observer state refused: {refusal}"),
            Self::DatabaseScheduleUnloadable(detail) => write!(
                f,
                "observer state refused: {detail}; database schedules are disabled until \
                 `repair-database-schedule` (or `rebuild-state`) replaces the file"
            ),
            Self::Io {
                action,
                path,
                error,
            } => write!(
                f,
                "observer state failed: {action} {}: {error}",
                path.display()
            ),
        }
    }
}

impl std::error::Error for StoreError {}

pub struct Store {
    dir: PathBuf,
    instance: String,
    policy: FreshnessPolicy,
    projection: ArcSwap<Projection>,
    _lock: InstanceLock,
}

impl Store {
    /// Take the directory (created when absent), recover and load it.
    pub fn open(
        dir: &Path,
        instance: &str,
        policy: FreshnessPolicy,
        now: Timestamp,
    ) -> Result<(Self, OpenReport), StoreError> {
        let lock = take(dir)?;
        let mut report = OpenReport {
            removed_temporaries: remove_temporaries(dir)?,
            ..OpenReport::default()
        };
        let (current, current_pause) =
            match read_document::<Current>(dir, CURRENT_FILE, instance, now)? {
                Loaded::Absent => (Some(Current::empty(instance)), None),
                Loaded::Valid(current) => (Some(current), None),
                Loaded::Paused(pause) => (None, Some(pause)),
            };
        let (schedule, schedule_pause) =
            match read_document::<Schedule>(dir, SCHEDULE_FILE, instance, now)? {
                Loaded::Absent => (Some(Schedule::empty(instance)), None),
                Loaded::Valid(schedule) => (Some(schedule), None),
                Loaded::Paused(pause) => (None, Some(pause)),
            };
        let database_schedule = DatabaseSchedule::read(dir, instance, now)?;
        let store = Self {
            dir: dir.to_path_buf(),
            instance: instance.to_string(),
            policy,
            projection: ArcSwap::from_pointee(Projection {
                current: None,
                schedule: None,
                pause: None,
                database_schedule,
            }),
            _lock: lock,
        };
        let pause = current_pause.or(schedule_pause);
        if pause.is_none()
            && let Some(loaded) = &current
            && let Some(attempt) = &loaded.last_attempt
            && attempt.outcome == AttemptOutcome::Running
        {
            report.interrupted_attempt = Some(attempt.id.clone());
            let next = batch::interrupt(loaded, &store.policy, now);
            store.write(CURRENT_FILE, &next, "recovery")?;
            // The committed generation is AUTO_PAUSED; the projection's pause
            // says so too (it decides every refusal and the start facts).
            let pause = next.recovery.pause.clone();
            store.publish(Some(next), schedule, pause);
            return Ok((store, report));
        }
        let pause = pause.or_else(|| current.as_ref().and_then(|c| c.recovery.pause.clone()));
        store.publish(current, schedule, pause);
        Ok((store, report))
    }

    pub fn dir(&self) -> &Path {
        &self.dir
    }

    /// The last committed state. Never ahead of the disk.
    pub fn projection(&self) -> Arc<Projection> {
        self.projection.load_full()
    }

    /// Persist a new RUNNING attempt over `selection` before any work starts.
    pub fn begin(
        &mut self,
        selection: &[SubjectDescriptor],
        now: Timestamp,
    ) -> Result<Arc<Projection>, StoreError> {
        let prev = self.writable_current()?;
        let next =
            batch::begin(&prev, selection, &self.policy, now).map_err(StoreError::Refused)?;
        self.commit_current(next, "begin")?;
        fault::point("begin", "after_publish");
        Ok(self.projection())
    }

    /// Finish the RUNNING attempt with one outcome per selected subject and
    /// publish the resulting generation, or refuse and commit nothing.
    pub fn complete(
        &mut self,
        outcomes: &[(SubjectKey, Outcome)],
        now: Timestamp,
    ) -> Result<Arc<Projection>, StoreError> {
        let prev = self.writable_current()?;
        let next =
            batch::complete(&prev, outcomes, &self.policy, now).map_err(StoreError::Refused)?;
        self.commit_current(next, "complete")?;
        Ok(self.projection())
    }

    /// Mark subjects dirty and QUEUED with a reason (a change hint, a coverage
    /// gap, a changed source at start). Commits only when something changed:
    /// returns whether it did.
    pub fn mark(
        &mut self,
        marks: &[(SubjectDescriptor, StaleReason)],
        now: Timestamp,
    ) -> Result<bool, StoreError> {
        let prev = self.writable_current()?;
        match batch::mark(&prev, marks, &self.policy, now).map_err(StoreError::Refused)? {
            Some(next) => {
                self.commit_current(next, "mark")?;
                Ok(true)
            }
            None => Ok(false),
        }
    }

    /// Record subjects whose defining files did not settle within the bounded
    /// wait: STALE (or UNKNOWN) with the reason, FAILED, never a pause.
    pub fn mark_unobservable(
        &mut self,
        keys: &[SubjectKey],
        reason: &StaleReason,
        error: &ObserverError,
        now: Timestamp,
    ) -> Result<bool, StoreError> {
        let prev = self.writable_current()?;
        match batch::mark_unobservable(&prev, keys, reason, error, &self.policy, now)
            .map_err(StoreError::Refused)?
        {
            Some(next) => {
                self.commit_current(next, "mark")?;
                Ok(true)
            }
            None => Ok(false),
        }
    }

    /// Start recheck: every subject with a stored source identity whose
    /// defining files now have another identity (`identity_now`) becomes dirty
    /// with `SOURCE_CHANGED_AT_START`; unchanged subjects are not touched.
    /// Returns the subjects marked. Nothing is written when none changed.
    pub fn recheck_sources(
        &mut self,
        identity_now: impl Fn(&SubjectKey) -> Option<String>,
        now: Timestamp,
    ) -> Result<Vec<SubjectKey>, StoreError> {
        let prev = self.writable_current()?;
        let marks: Vec<(SubjectDescriptor, StaleReason)> = prev
            .subjects
            .iter()
            .filter_map(|subject| {
                let stored = subject.source_identity.as_ref()?;
                let current = identity_now(&subject.key());
                (current.as_ref() != Some(stored)).then(|| {
                    (
                        SubjectDescriptor {
                            key: subject.key(),
                            host_id: subject.host_id.clone(),
                            environment_aliases: subject.environment_aliases.clone(),
                            client_refs: subject.client_refs.clone(),
                        },
                        StaleReason {
                            code: StaleCode::SourceChangedAtStart,
                            detail: "the defining files differ from the stored source identity"
                                .into(),
                            at: now,
                        },
                    )
                })
            })
            .collect();
        let keys = marks.iter().map(|(d, _)| d.key.clone()).collect();
        if !marks.is_empty() {
            self.mark(&marks, now)?;
        }
        Ok(keys)
    }

    /// The schedule entry of one (guard, physical environment); default `No`.
    pub fn schedule_entry(&self, guard_id: &str, physical_environment_id: &str) -> ScheduleEntry {
        self.projection()
            .schedule
            .as_ref()
            .and_then(|schedule| {
                schedule.entries.iter().find(|entry| {
                    entry.guard_id == guard_id
                        && entry.physical_environment_id == physical_environment_id
                })
            })
            .cloned()
            .unwrap_or_else(|| ScheduleEntry::default_for(guard_id, physical_environment_id))
    }

    /// The database schedule entry of one (guard, physical environment) from
    /// `schedule_database.json`; default `No` (also when absent or unloadable).
    pub fn database_schedule_entry(
        &self,
        guard_id: &str,
        physical_environment_id: &str,
    ) -> ScheduleEntry {
        self.projection()
            .database_schedule
            .entries()
            .iter()
            .find(|entry| {
                entry.guard_id == guard_id
                    && entry.physical_environment_id == physical_environment_id
            })
            .cloned()
            .unwrap_or_else(|| ScheduleEntry::default_for(guard_id, physical_environment_id))
    }

    /// Replace (or add) database schedule entries in one
    /// `schedule_database.json` commit (created by the first). Refused while
    /// the store is paused, and while the file is unloadable (it stays as it
    /// is). Only `database` entries are taken: `schedule.json` is never written
    /// here and this file never receives another guard.
    pub fn set_database_schedule_entries(
        &mut self,
        entries: Vec<ScheduleEntry>,
    ) -> Result<Arc<Projection>, StoreError> {
        let projection = self.projection();
        if let Some(pause) = &projection.pause {
            return Err(StoreError::Refused(BatchRefusal::Paused(pause.reason)));
        }
        let mut next = match &projection.database_schedule {
            DatabaseSchedule::Loaded(schedule) => schedule.clone(),
            DatabaseSchedule::Absent => Schedule::empty(&self.instance),
            DatabaseSchedule::Unloadable(pause) => {
                return Err(StoreError::DatabaseScheduleUnloadable(pause.detail.clone()));
            }
        };
        for entry in entries {
            assert_eq!(
                entry.guard_id,
                model::DATABASE_GUARD,
                "schedule_database.json takes database entries only"
            );
            next.entries.retain(|known| {
                (&known.guard_id, &known.physical_environment_id)
                    != (&entry.guard_id, &entry.physical_environment_id)
            });
            next.entries.push(entry);
        }
        next.entries.sort_by(|a, b| {
            (&a.guard_id, &a.physical_environment_id)
                .cmp(&(&b.guard_id, &b.physical_environment_id))
        });
        next.writer = model::Writer::this_build();
        self.write(DATABASE_SCHEDULE_FILE, &next, "database_schedule")?;
        let mut published = (*self.projection()).clone();
        published.database_schedule = DatabaseSchedule::Loaded(next);
        self.projection.store(Arc::new(published));
        Ok(self.projection())
    }

    /// Replace (or add) one schedule entry and commit `schedule.json`.
    pub fn set_schedule_entry(
        &mut self,
        entry: ScheduleEntry,
    ) -> Result<Arc<Projection>, StoreError> {
        self.set_schedule_entries(vec![entry])
    }

    /// Replace (or add) several schedule entries in one `schedule.json` commit.
    pub fn set_schedule_entries(
        &mut self,
        entries: Vec<ScheduleEntry>,
    ) -> Result<Arc<Projection>, StoreError> {
        let projection = self.projection();
        if let Some(pause) = &projection.pause {
            return Err(StoreError::Refused(BatchRefusal::Paused(pause.reason)));
        }
        let mut next = projection
            .schedule
            .clone()
            .expect("an unpaused store has a schedule");
        for entry in entries {
            assert_ne!(
                entry.guard_id,
                model::DATABASE_GUARD,
                "schedule.json never takes a database entry (schedule_database.json does)"
            );
            next.entries.retain(|known| {
                (&known.guard_id, &known.physical_environment_id)
                    != (&entry.guard_id, &entry.physical_environment_id)
            });
            next.entries.push(entry);
        }
        next.entries.sort_by(|a, b| {
            (&a.guard_id, &a.physical_environment_id)
                .cmp(&(&b.guard_id, &b.physical_environment_id))
        });
        next.writer = model::Writer::this_build();
        self.write(SCHEDULE_FILE, &next, "schedule")?;
        self.publish(projection.current.clone(), Some(next), None);
        Ok(self.projection())
    }

    fn writable_current(&self) -> Result<Current, StoreError> {
        let projection = self.projection();
        if let Some(pause) = &projection.pause {
            return Err(StoreError::Refused(BatchRefusal::Paused(pause.reason)));
        }
        Ok(projection
            .current
            .clone()
            .expect("an unpaused store has a current generation"))
    }

    fn commit_current(&mut self, next: Current, phase: &str) -> Result<(), StoreError> {
        self.write(CURRENT_FILE, &next, phase)?;
        let schedule = self.projection().schedule.clone();
        let pause = next.recovery.pause.clone();
        self.publish(Some(next), schedule, pause);
        Ok(())
    }

    fn write<T: Serialize>(&self, name: &str, document: &T, phase: &str) -> Result<(), StoreError> {
        let target = self.dir.join(name);
        write_atomic(&self.dir, name, &encode(document), phase).map_err(|(action, error)| {
            StoreError::Io {
                action,
                path: target,
                error,
            }
        })?;
        fault::point(phase, "after_replace");
        Ok(())
    }

    fn publish(&self, current: Option<Current>, schedule: Option<Schedule>, pause: Option<Pause>) {
        let database_schedule = self.projection.load().database_schedule.clone();
        self.projection.store(Arc::new(Projection {
            current,
            schedule,
            pause,
            database_schedule,
        }));
    }
}

/// What `rebuild-state` wrote.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RebuildReport {
    pub generation: u64,
    /// The pause that was in force before (durable or in memory), if any.
    pub cleared: Option<Pause>,
    /// True when `schedule.json` was not loadable and was reset to its default.
    pub schedule_reset: bool,
    /// True when `schedule_database.json` was not loadable and was reset to
    /// its default (a loadable or absent one is left byte for byte).
    pub database_schedule_reset: bool,
    pub removed_temporaries: Vec<String>,
}

/// The operator verb: write a fresh, empty, unpaused generation (numbered after
/// the previous one when that one is a loadable document of this instance), and
/// reset `schedule.json` only when it is not loadable. Refused while an
/// Observer holds the directory.
pub fn rebuild_state(
    dir: &Path,
    instance: &str,
    now: Timestamp,
) -> Result<RebuildReport, StoreError> {
    let _lock = take(dir)?;
    rebuild_locked(dir, instance, now).map(|(report, _)| report)
}

impl Store {
    /// The recovery request of a running Observer: the same
    /// transition `rebuild-state` performs, under the lock this store already
    /// holds, then the projection is the fresh generation (unpaused).
    pub fn rebuild(&mut self, now: Timestamp) -> Result<RebuildReport, StoreError> {
        let (report, fresh) = rebuild_locked(&self.dir, &self.instance, now)?;
        let schedule =
            match read_document::<Schedule>(&self.dir, SCHEDULE_FILE, &self.instance, now)? {
                Loaded::Valid(schedule) => schedule,
                Loaded::Absent | Loaded::Paused(_) => Schedule::empty(&self.instance),
            };
        let database_schedule = DatabaseSchedule::read(&self.dir, &self.instance, now)?;
        self.projection.store(Arc::new(Projection {
            current: Some(fresh),
            schedule: Some(schedule),
            pause: None,
            database_schedule,
        }));
        Ok(report)
    }
}

/// `rebuild-state`'s writes, for a caller that holds the directory's lock.
fn rebuild_locked(
    dir: &Path,
    instance: &str,
    now: Timestamp,
) -> Result<(RebuildReport, Current), StoreError> {
    let removed_temporaries = remove_temporaries(dir)?;
    let (previous, current_pause) =
        match read_document::<Current>(dir, CURRENT_FILE, instance, now)? {
            Loaded::Absent => (None, None),
            Loaded::Valid(current) => (Some(current.generation), current.recovery.pause),
            Loaded::Paused(pause) => (None, Some(pause)),
        };
    let (schedule_reset, schedule_pause) =
        match read_document::<Schedule>(dir, SCHEDULE_FILE, instance, now)? {
            Loaded::Absent | Loaded::Valid(_) => (false, None),
            Loaded::Paused(pause) => (true, Some(pause)),
        };
    let io = |name: &str| {
        let path = dir.join(name);
        move |(action, error)| StoreError::Io {
            action,
            path,
            error,
        }
    };
    if schedule_reset {
        write_atomic(
            dir,
            SCHEDULE_FILE,
            &encode(&Schedule::empty(instance)),
            "rebuild",
        )
        .map_err(io(SCHEDULE_FILE))?;
    }
    // The database schedule follows the same rule: replaced only when it is
    // not loadable; loadable or absent, it is left byte for byte.
    let database_schedule_reset = matches!(
        DatabaseSchedule::read(dir, instance, now)?,
        DatabaseSchedule::Unloadable(_)
    );
    if database_schedule_reset {
        write_atomic(
            dir,
            DATABASE_SCHEDULE_FILE,
            &encode(&Schedule::empty(instance)),
            "rebuild",
        )
        .map_err(io(DATABASE_SCHEDULE_FILE))?;
    }
    let fresh = batch::rebuilt(instance, previous, now);
    write_atomic(dir, CURRENT_FILE, &encode(&fresh), "rebuild").map_err(io(CURRENT_FILE))?;
    Ok((
        RebuildReport {
            generation: fresh.generation,
            cleared: current_pause.or(schedule_pause),
            schedule_reset,
            database_schedule_reset,
            removed_temporaries,
        },
        fresh,
    ))
}

/// What `repair-database-schedule` did.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum DatabaseScheduleRepair {
    /// The file was loadable or absent: nothing was written.
    Nothing { state: &'static str },
    /// The unloadable file (its reason, size and FNV-1a 64) was replaced by an
    /// empty database schedule of this instance.
    Replaced {
        reason: Pause,
        bytes: u64,
        fnv1a64: String,
    },
}

/// The operator verb that repairs an unloadable `schedule_database.json`
/// without a hand edit: it is replaced (atomically) by an empty database
/// schedule of this instance; a loadable or absent file is left as it is.
/// Nothing else in the directory is touched. Refused while an Observer holds
/// the directory.
pub fn repair_database_schedule(
    dir: &Path,
    instance: &str,
    now: Timestamp,
) -> Result<(DatabaseScheduleRepair, Vec<String>), StoreError> {
    let _lock = take(dir)?;
    let removed = remove_temporaries(dir)?;
    let reason = match DatabaseSchedule::read(dir, instance, now)? {
        DatabaseSchedule::Unloadable(pause) => pause,
        state => {
            return Ok((
                DatabaseScheduleRepair::Nothing {
                    state: state.state(),
                },
                removed,
            ));
        }
    };
    let path = dir.join(DATABASE_SCHEDULE_FILE);
    let old = std::fs::read(&path).map_err(|error| StoreError::Io {
        action: "read",
        path: path.clone(),
        error,
    })?;
    write_atomic(
        dir,
        DATABASE_SCHEDULE_FILE,
        &encode(&Schedule::empty(instance)),
        "repair",
    )
    .map_err(|(action, error)| StoreError::Io {
        action,
        path,
        error,
    })?;
    Ok((
        DatabaseScheduleRepair::Replaced {
            reason,
            bytes: old.len() as u64,
            fnv1a64: format!(
                "{:016x}",
                crate::change::identity::fnv1a(crate::change::identity::FNV_OFFSET, &old)
            ),
        },
        removed,
    ))
}

fn take(dir: &Path) -> Result<InstanceLock, StoreError> {
    std::fs::create_dir_all(dir).map_err(|error| StoreError::Io {
        action: "create",
        path: dir.to_path_buf(),
        error,
    })?;
    InstanceLock::acquire(dir).map_err(|error| match error {
        LockError::Held { name } => StoreError::Locked {
            dir: dir.to_path_buf(),
            name,
        },
        LockError::Io { name, error } => StoreError::Io {
            action: "lock",
            path: PathBuf::from(name),
            error,
        },
    })
}

enum Loaded<T> {
    Absent,
    Valid(T),
    Paused(Pause),
}

/// A state document of this build, schema and instance; or the pause it causes.
/// Only an I/O failure other than "absent" is an error.
fn read_document<T: StateDocument>(
    dir: &Path,
    name: &str,
    instance: &str,
    now: Timestamp,
) -> Result<Loaded<T>, StoreError> {
    let path = dir.join(name);
    let bytes = match std::fs::read(&path) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Ok(Loaded::Absent),
        Err(error) => {
            return Err(StoreError::Io {
                action: "read",
                path,
                error,
            });
        }
    };
    let pause = |reason: PauseReason, detail: String| {
        Ok(Loaded::Paused(Pause {
            reason,
            detail: format!("{name}: {detail}"),
            since: now,
        }))
    };
    let value: Value = match serde_json::from_slice(&bytes) {
        Ok(value) => value,
        Err(error) => return pause(PauseReason::CorruptState, format!("not JSON: {error}")),
    };
    match value.get("schema_version") {
        Some(Value::Number(n))
            if n.as_u64()
                .is_some_and(|v| T::SCHEMAS.iter().any(|known| u64::from(*known) == v)) => {}
        Some(Value::Number(n)) => {
            return pause(PauseReason::UnknownSchema, format!("schema_version {n}"));
        }
        _ => {
            return pause(
                PauseReason::CorruptState,
                "no numeric schema_version".into(),
            );
        }
    }
    match value.get("instance") {
        Some(Value::String(owner)) if owner == instance => {}
        Some(Value::String(owner)) => {
            return pause(
                PauseReason::ForeignInstance,
                format!("belongs to instance {owner}, not {instance}"),
            );
        }
        _ => return pause(PauseReason::CorruptState, "no instance".into()),
    }
    let document: T = match serde_json::from_value(value) {
        Ok(document) => document,
        Err(error) => return pause(PauseReason::CorruptState, error.to_string()),
    };
    match document.check() {
        Ok(()) => Ok(Loaded::Valid(document)),
        Err(detail) => pause(PauseReason::CorruptState, detail),
    }
}

trait StateDocument: DeserializeOwned {
    /// The `schema_version`s read; any other pauses the store.
    const SCHEMAS: &'static [u32];
    fn check(&self) -> Result<(), String>;
}

impl StateDocument for Current {
    const SCHEMAS: &'static [u32] = &READABLE_SCHEMA_VERSIONS;
    fn check(&self) -> Result<(), String> {
        batch::validate(self)
    }
}

impl StateDocument for Schedule {
    const SCHEMAS: &'static [u32] = &[SCHEDULE_SCHEMA_VERSION];
    fn check(&self) -> Result<(), String> {
        let pairs: Vec<(&str, &str)> = self
            .entries
            .iter()
            .map(|e| (e.guard_id.as_str(), e.physical_environment_id.as_str()))
            .collect();
        if pairs.windows(2).any(|pair| pair[0] >= pair[1]) {
            return Err(
                "entries are not sorted by (guard_id, physical_environment_id) or repeat one"
                    .into(),
            );
        }
        Ok(())
    }
}

/// Pretty JSON, LF, UTF-8 without BOM, trailing newline.
fn encode<T: Serialize>(document: &T) -> Vec<u8> {
    let mut bytes = serde_json::to_vec_pretty(document).expect("state documents always serialize");
    bytes.push(b'\n');
    bytes
}

fn is_temporary(name: &str) -> bool {
    [CURRENT_FILE, SCHEDULE_FILE, DATABASE_SCHEDULE_FILE]
        .iter()
        .any(|target| name.starts_with(&format!(".{target}.")) && name.ends_with(".tmp"))
}

/// Remove the leftover temporary files a killed writer left; the lock is held.
fn remove_temporaries(dir: &Path) -> Result<Vec<String>, StoreError> {
    remove_leftovers(dir, |name, _| is_temporary(name))
}

/// Remove the regular files of `dir` that `owned` accepts; the caller holds
/// the lock of `dir`.
pub(crate) fn remove_leftovers(
    dir: &Path,
    owned: impl Fn(&str, &std::fs::DirEntry) -> bool,
) -> Result<Vec<String>, StoreError> {
    let io = |action: &'static str, path: &Path| {
        let path = path.to_path_buf();
        move |error| StoreError::Io {
            action,
            path,
            error,
        }
    };
    let mut removed = Vec::new();
    for entry in std::fs::read_dir(dir).map_err(io("list", dir))? {
        let entry = entry.map_err(io("list", dir))?;
        let name = entry.file_name().to_string_lossy().into_owned();
        if owned(&name, &entry)
            && entry
                .file_type()
                .map_err(io("inspect", &entry.path()))?
                .is_file()
        {
            std::fs::remove_file(entry.path()).map_err(io("remove", &entry.path()))?;
            removed.push(name);
        }
    }
    removed.sort();
    Ok(removed)
}

/// A flushed and closed temporary file beside its target. Dropped without
/// [`Staged::commit`], it is removed.
pub(crate) struct Staged {
    temp: PathBuf,
    moved: bool,
}

impl Staged {
    pub(crate) fn path(&self) -> &Path {
        &self.temp
    }

    /// Atomically move the file over `target`, in the same directory.
    pub(crate) fn commit(mut self, target: &Path) -> Result<(), FileError> {
        replace(&self.temp, target).map_err(|error| ("replace", error))?;
        self.moved = true;
        Ok(())
    }
}

impl Drop for Staged {
    fn drop(&mut self) {
        if !self.moved {
            let _ = std::fs::remove_file(&self.temp);
        }
    }
}

/// Temp file in `dir`, flushed, then atomically moved over `dir\name`.
fn write_atomic(dir: &Path, name: &str, bytes: &[u8], phase: &str) -> Result<(), FileError> {
    stage(dir, name, bytes, phase)?.commit(&dir.join(name))
}

/// Exclusively create `.<name>.<pid>.<nanos>.tmp` in `dir`, write, flush and
/// close it.
pub(crate) fn stage(
    dir: &Path,
    name: &str,
    bytes: &[u8],
    phase: &str,
) -> Result<Staged, FileError> {
    fault::point(phase, "before_temp");
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let temp = dir.join(format!(".{name}.{}.{nanos}.tmp", std::process::id()));
    let staged = (|| {
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&temp)?;
        file.write_all(bytes)?;
        file.sync_all()
    })();
    if let Err(error) = staged {
        let _ = std::fs::remove_file(&temp);
        return Err(("stage", error));
    }
    let staged = Staged { temp, moved: false };
    fault::point(phase, "after_temp");
    Ok(staged)
}

fn replace(from: &Path, to: &Path) -> io::Result<()> {
    let wide = |path: &Path| -> Vec<u16> {
        path.as_os_str()
            .encode_wide()
            .chain(std::iter::once(0))
            .collect()
    };
    let (from, to) = (wide(from), wide(to));
    let mut attempt = 1;
    loop {
        // SAFETY: both buffers are NUL-terminated UTF-16 paths that outlive the call.
        let moved = unsafe {
            MoveFileExW(
                from.as_ptr(),
                to.as_ptr(),
                MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH,
            )
        };
        if moved != 0 {
            return Ok(());
        }
        let error = io::Error::last_os_error();
        let transient = matches!(
            error.raw_os_error().map(|code| code as u32),
            Some(ERROR_ACCESS_DENIED | ERROR_SHARING_VIOLATION)
        );
        if !transient || attempt >= REPLACE_ATTEMPTS {
            return Err(error);
        }
        attempt += 1;
        std::thread::sleep(REPLACE_BACKOFF);
    }
}

#[cfg(test)]
mod tests;
