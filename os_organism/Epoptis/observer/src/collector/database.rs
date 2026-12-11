//! The Database Guard bridge (BL-194 B1-4c): the Observer runs
//! `python -m os_organism.Epoptis.database_reporting` for its own instance, as a
//! contained child, and [`Dispatch`] routes each batch to its collector.
//!
//! - **Dispatch.** One queue, one active batch: a batch whose first due key is
//!   a `database` key is that one key and goes to the [`DatabaseCollector`];
//!   every other batch is the Reporter's, formed from the due keys without any
//!   `database` key. A database key never reaches the Reporter and never forms
//!   a Dependency batch.
//! - **Launch** as the Reporter is launched ([`super::preflight`]: `.venv`
//!   64, interpreter 65, `python -c "import os_organism.Epoptis.database_reporting"`
//!   66; cwd `launcher_root`; a kill-on-close Job; an attempt folder
//!   `<scratch_dir>\db-attempt-<ms>`), with `--environment <own>
//!   --machine-config <the Observer's own configuration file> --output-dir
//!   <attempt>\out`, and a deadline of its own ([`DEADLINE`]).
//! - **Binding** ([`environment`]): the launcher's envelope without every
//!   ambient `GEPETTO_*` and `OS_ORGANISM_*` variable (the environment prefixes
//!   of both package layouts, BL-205), plus `OS_ORGANISM_ROOT` = the own root's
//!   bundle (`<root>\os_organism`, where `config\runtime.json` is) and
//!   `OS_ORGANISM_INSTANCE_DIR` = the own instance directory, both from the
//!   Observer's configuration: nothing ambient can point the child at another
//!   bundle or another instance's `runtime.local.json` (and so another state
//!   root). The child's inventory refuses a root that is not its own code.
//! - **Own root** ([`resolve_root`]): resolved at the launch and kept for the
//!   run. The collector reports the code root it resolved, so the binding is
//!   compared with this resolution, not with the configured spelling.
//!   Production is bound through its `current` pointer by release design: at
//!   the evaluation it is resolved again, and a different directory (another
//!   release) rejects the result. A development root must already be its own
//!   resolved spelling: one bound through a link is refused at the launch, as
//!   the collector's `ALIAS` refuses it.
//! - **Result**: `database-result.json` is read whenever it was written (exit
//!   0, 3 or 4), its exit and status must agree, and it is validated by
//!   [`report::database::parse`]; a collector or interpreter source that
//!   changed during the run ([`identity`]) rejects it.

use std::ffi::OsString;
use std::fs::File;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use super::job::Job;
use super::{launcher, mapping, preflight, quote, report};
use crate::change::RootKey;
use crate::change::identity::{FNV_OFFSET, file_identity, fnv1a};
use crate::coordinator::Collector;
use crate::state::batch::{Outcome, SubjectDescriptor};
use crate::state::model::{Current, DATABASE_GUARD, ObserverError, ObserverErrorCode, SubjectKey};
use crate::timestamp::Timestamp;

/// The collector's module (`python -m`).
pub const MODULE: &str = "os_organism.Epoptis.database_reporting";
/// The collector's package and the persistence package it reads through,
/// relative to `launcher_root`: their `*.py` make up its [`identity`].
pub const SOURCE_DIRS: [&str; 2] = [
    r"os_organism\Epoptis\database_reporting",
    r"os_organism\persistence",
];
/// The deadline of one run. A run is bounded by the acquisition bounds: per
/// store at most a few bounded reads of at most 3 s each (four stores), plus
/// the scratch builds of the migration chains and the interpreter start; the
/// real Lane 1 run takes seconds. Two minutes is many times that, and keeps a
/// hung collector from holding the single queue the way the Reporter's 15 min
/// may.
pub const DEADLINE: Duration = Duration::from_secs(120);
/// The entry's exit codes (`result.EXIT`).
pub const EXIT_EVALUATED: u32 = 0;
pub const EXIT_REFUSED: u32 = 3;
pub const EXIT_FAILED: u32 = 4;
/// The attempt folders' prefix (the Reporter's are `attempt-`).
pub const ATTEMPT_PREFIX: &str = "db-attempt-";
/// The variables the child receives from the Observer's configuration.
pub const ROOT_VARIABLE: &str = "OS_ORGANISM_ROOT";
pub const INSTANCE_DIR_VARIABLE: &str = "OS_ORGANISM_INSTANCE_DIR";
/// The bundle directory under a root (the configuration's BundleRoot: its
/// marker is `<root>\os_organism\config\runtime.json`).
pub const BUNDLE_DIR: &str = "os_organism";
/// The environment prefixes of both package layouts (`persistence.release_manifest.
/// LAYOUTS`): no ambient variable of either reaches the child (BL-205 O-2).
pub const STRIPPED_PREFIXES: &[&str] = &["GEPETTO_", "OS_ORGANISM_"];

/// Everything the database collector runs with: all from the Observer's own
/// configuration.
#[derive(Debug, Clone)]
pub struct DatabaseSettings {
    pub launcher_root: PathBuf,
    pub scratch_dir: PathBuf,
    /// The own environment and its root (the configured root equal to
    /// `launcher_root`, `control::own_environment`).
    pub own: RootKey,
    pub own_root: PathBuf,
    /// `production_context.instance_root` for production, else
    /// `<root>\os_organism\config`.
    pub instance_dir: PathBuf,
    /// The Observer's configuration file (its `roots` bind the environment).
    pub machine_config: PathBuf,
    pub deadline: Duration,
}

impl DatabaseSettings {
    /// The own instance directory: production's `instance_root` (what its
    /// wrapper sets), a lane's `<root>\os_organism\config` (where its
    /// configuration resolves without an override).
    pub fn instance_dir(own: RootKey, own_root: &Path, instance_root: Option<&Path>) -> PathBuf {
        match (own, instance_root) {
            (RootKey::Production, Some(instance)) => instance.to_path_buf(),
            _ => own_root.join(BUNDLE_DIR).join("config"),
        }
    }

    /// The own bundle root: `<root>\os_organism`.
    pub fn bundle_root(&self) -> PathBuf {
        self.own_root.join(BUNDLE_DIR)
    }

    /// The key of the own environment's database subject.
    pub fn key(&self) -> SubjectKey {
        SubjectKey {
            guard: DATABASE_GUARD.into(),
            physical_id: self.own.as_str().into(),
        }
    }
}

/// The child's environment: the launcher's envelope of `ambient` without any
/// variable of either layout's prefix ([`STRIPPED_PREFIXES`], names compared
/// case-insensitively), plus the own root and instance directory.
pub fn environment(
    ambient: impl IntoIterator<Item = (OsString, OsString)>,
    settings: &DatabaseSettings,
) -> Vec<(String, String)> {
    let mut out: Vec<(String, String)> = launcher::environment_from(ambient)
        .into_iter()
        .filter(|(name, _)| {
            let upper = name.to_ascii_uppercase();
            !STRIPPED_PREFIXES
                .iter()
                .any(|prefix| upper.starts_with(prefix))
        })
        .collect();
    out.push((
        ROOT_VARIABLE.into(),
        settings.bundle_root().display().to_string(),
    ));
    out.push((
        INSTANCE_DIR_VARIABLE.into(),
        settings.instance_dir.display().to_string(),
    ));
    out
}

/// The files that make up the collector, relative to `launcher_root`: the
/// interpreter and every `*.py` directly in [`SOURCE_DIRS`].
pub fn files(launcher_root: &Path) -> Vec<PathBuf> {
    let mut out = vec![
        PathBuf::from(r".venv\pyvenv.cfg"),
        PathBuf::from(r".venv\Scripts\python.exe"),
    ];
    for dir in SOURCE_DIRS {
        let mut sources: Vec<PathBuf> = std::fs::read_dir(launcher_root.join(dir))
            .into_iter()
            .flatten()
            .flatten()
            .filter(|entry| entry.file_type().is_ok_and(|t| t.is_file()))
            .map(|entry| entry.file_name().to_string_lossy().into_owned())
            .filter(|name| name.to_ascii_lowercase().ends_with(".py"))
            .map(|name| Path::new(dir).join(name))
            .collect();
        sources.sort();
        out.extend(sources);
    }
    out
}

/// The collector identity of `launcher_root` (FNV-1a 64, as the launcher's).
pub fn identity(launcher_root: &Path) -> String {
    let mut hash = FNV_OFFSET;
    for file in files(launcher_root) {
        let entry = format!(
            "{}={}\n",
            file.display(),
            file_identity(&launcher_root.join(&file))
        );
        hash = fnv1a(hash, entry.as_bytes());
    }
    format!("fnv1a64:{hash:016x}")
}

/// The directory `root` resolves to (links followed), without the `\\?\`
/// verbatim prefix `canonicalize` adds (`\\?\UNC\` becomes `\\`).
pub fn resolve_root(root: &Path) -> Result<String, String> {
    let resolved = std::fs::canonicalize(root)
        .map_err(|e| format!("the own root {} does not resolve: {e}", root.display()))?;
    let text = resolved.display().to_string();
    Ok(match text.strip_prefix(r"\\?\") {
        Some(rest) => match rest.strip_prefix(r"UNC\") {
            Some(share) => format!(r"\\{share}"),
            None => rest.to_string(),
        },
        None => text,
    })
}

struct Running {
    key: SubjectKey,
    attempt: PathBuf,
    job: Job,
    started: Timestamp,
    started_at: Instant,
    identity: String,
    /// The own root as resolved at the launch ([`resolve_root`]).
    resolved_root: String,
}

pub struct DatabaseCollector {
    settings: DatabaseSettings,
    running: Option<Running>,
    finished: Option<Vec<(SubjectKey, Outcome)>>,
    last_attempt: Option<PathBuf>,
    lines: Vec<String>,
    /// The ambient environment the child's envelope is built from; `None`:
    /// the Observer's own (tests poison it).
    ambient: Option<Vec<(OsString, OsString)>>,
}

impl DatabaseCollector {
    pub fn new(settings: DatabaseSettings) -> Self {
        Self {
            settings,
            running: None,
            finished: None,
            last_attempt: None,
            lines: Vec::new(),
            ambient: None,
        }
    }

    /// Build the child's envelope from `ambient` instead of the process
    /// environment (tests).
    #[cfg(test)]
    pub fn with_ambient(mut self, ambient: Vec<(OsString, OsString)>) -> Self {
        self.ambient = Some(ambient);
        self
    }

    pub fn settings(&self) -> &DatabaseSettings {
        &self.settings
    }

    /// The process id of the running collector, if any (tests).
    #[cfg(test)]
    pub fn running_pid(&self) -> Option<u32> {
        self.running.as_ref().map(|running| running.job.pid())
    }

    fn unobserved(
        keys: &[SubjectKey],
        code: ObserverErrorCode,
        detail: &str,
        now: Timestamp,
    ) -> Vec<(SubjectKey, Outcome)> {
        keys.iter()
            .map(|key| {
                (
                    key.clone(),
                    Outcome::Unobserved(ObserverError::new(code, detail, now)),
                )
            })
            .collect()
    }

    fn launch(&mut self, key: &SubjectKey) -> Result<(), String> {
        let own = self.settings.key();
        if *key != own {
            return Err(format!(
                "{key} is not this instance's database subject ({own}); nothing started"
            ));
        }
        let resolved_root = resolve_root(&self.settings.own_root)?;
        if self.settings.own != RootKey::Production {
            let configured = self.settings.own_root.display().to_string();
            if !report::database::same_root(&resolved_root, &configured) {
                return Err(format!(
                    "a development root is bound through a link: {configured} resolves to \
                     {resolved_root}; nothing started"
                ));
            }
        }
        let attempt = self
            .settings
            .scratch_dir
            .join(format!("{ATTEMPT_PREFIX}{}", Timestamp::now().as_millis()));
        let out = attempt.join("out");
        std::fs::create_dir_all(&out).map_err(|e| format!("create {}: {e}", out.display()))?;
        let ambient = self
            .ambient
            .clone()
            .unwrap_or_else(|| std::env::vars_os().collect());
        let environment = environment(ambient, &self.settings);
        let identity = identity(&self.settings.launcher_root);
        let python = preflight(&self.settings.launcher_root, MODULE, &attempt, &environment)?;
        let stdout =
            File::create(attempt.join("stdout.txt")).map_err(|e| format!("stdout file: {e}"))?;
        let stderr =
            File::create(attempt.join("stderr.txt")).map_err(|e| format!("stderr file: {e}"))?;
        // Before the spawn: the document's run must lie inside this window.
        let started = Timestamp::now();
        let line = format!(
            "{} -m {MODULE} --environment {} --machine-config {} --output-dir {}",
            quote(&python),
            self.settings.own.as_str(),
            quote(&self.settings.machine_config),
            quote(&out),
        );
        let job = Job::spawn(
            &line,
            &self.settings.launcher_root,
            &environment,
            &stdout,
            &stderr,
        )
        .map_err(|e| format!("cannot start the database collector: {e}"))?;
        self.lines.push(format!(
            "  collect  {key} started: database collector pid {}, {}",
            job.pid(),
            attempt.display()
        ));
        self.running = Some(Running {
            key: key.clone(),
            attempt,
            job,
            started,
            started_at: Instant::now(),
            identity,
            resolved_root,
        });
        Ok(())
    }

    /// The outcome of a finished run with exit code `exit`.
    fn evaluate(&self, running: &Running, exit: u32) -> Outcome {
        let now = Timestamp::now();
        let fail =
            |code, detail: String| Outcome::Unobserved(ObserverError::new(code, detail, now));
        // Production's `current` resolving elsewhere now means another release
        // than the one launched: checked first, because the switch also
        // explains any identity change it causes.
        if self.settings.own == RootKey::Production {
            let switched = match resolve_root(&self.settings.own_root) {
                Ok(again) if report::database::same_root(&again, &running.resolved_root) => None,
                Ok(again) => Some(again),
                Err(reason) => Some(reason),
            };
            if let Some(now_at) = switched {
                return fail(
                    ObserverErrorCode::ResultRejected,
                    format!(
                        "the production root switched during the run: {} resolved to {} at the \
                         launch, now {now_at}",
                        self.settings.own_root.display(),
                        running.resolved_root
                    ),
                );
            }
        }
        let after = identity(&self.settings.launcher_root);
        if after != running.identity {
            return fail(
                ObserverErrorCode::LauncherChanged,
                format!(
                    "collector identity changed during the run ({} -> {after})",
                    running.identity
                ),
            );
        }
        let path = running
            .attempt
            .join("out")
            .join(report::database::RESULT_FILE_NAME);
        let size = match std::fs::metadata(&path) {
            Ok(meta) => meta.len(),
            Err(_) => {
                let stderr =
                    std::fs::read_to_string(running.attempt.join("stderr.txt")).unwrap_or_default();
                let last = stderr
                    .lines()
                    .rev()
                    .find(|l| !l.trim().is_empty())
                    .unwrap_or("")
                    .trim()
                    .to_string();
                let code = if [EXIT_EVALUATED, EXIT_REFUSED, EXIT_FAILED].contains(&exit) {
                    ObserverErrorCode::ResultRejected
                } else {
                    ObserverErrorCode::CollectionFailed
                };
                return fail(
                    code,
                    format!(
                        "database collector exit {exit}, no {}{}",
                        report::database::RESULT_FILE_NAME,
                        if last.is_empty() {
                            String::new()
                        } else {
                            format!(": {last}")
                        }
                    ),
                );
            }
        };
        if size > report::database::MAX_RESULT_BYTES as u64 {
            return fail(
                ObserverErrorCode::ResultRejected,
                format!(
                    "{} is {size} bytes > {}",
                    report::database::RESULT_FILE_NAME,
                    report::database::MAX_RESULT_BYTES
                ),
            );
        }
        let bytes = match std::fs::read(&path) {
            Ok(bytes) => bytes,
            Err(error) => {
                return fail(
                    ObserverErrorCode::ResultRejected,
                    format!("{} unreadable: {error}", path.display()),
                );
            }
        };
        let expected = report::database::Expected {
            environment_id: self.settings.own.as_str(),
            root: &running.resolved_root,
            started: running.started,
            finished: now,
        };
        let document = match report::database::parse(&bytes, &expected) {
            Ok(document) => document,
            Err(reason) => return fail(ObserverErrorCode::ResultRejected, reason),
        };
        let expected_exit = match document.status {
            report::database::Status::Evaluated => EXIT_EVALUATED,
            report::database::Status::Refused => EXIT_REFUSED,
            report::database::Status::Failed => EXIT_FAILED,
        };
        if exit != expected_exit {
            return fail(
                ObserverErrorCode::ResultRejected,
                format!(
                    "exit {exit} does not match the document's status {:?} (exit {expected_exit})",
                    document.status
                ),
            );
        }
        mapping::database_outcome(&document, now)
    }

    fn finish(&mut self, mut running: Running, exit: Option<u32>, verdict: &str) {
        let usage = running.job.usage();
        running.job.terminate();
        self.lines.push(format!(
            "  collect  {} {verdict} in {:.1} s: exit {}, {} processes, cpu {:.1} s, peak memory {:.0} MiB",
            running.key,
            running.started_at.elapsed().as_secs_f64(),
            exit.map_or_else(|| "-".to_string(), |code| code.to_string()),
            usage.processes,
            usage.cpu.as_secs_f64(),
            usage.peak_memory as f64 / (1024.0 * 1024.0),
        ));
        self.last_attempt = Some(running.attempt);
    }
}

impl Collector for DatabaseCollector {
    /// Exactly the due database keys (one: the own subject).
    fn batch_for(&mut self, due: &[SubjectKey]) -> Vec<SubjectKey> {
        due.iter()
            .filter(|key| key.guard == DATABASE_GUARD)
            .take(1)
            .cloned()
            .collect()
    }

    fn start(&mut self, selection: &[SubjectDescriptor]) {
        let keys: Vec<SubjectKey> = selection.iter().map(|d| d.key.clone()).collect();
        let result = match keys.as_slice() {
            [key] => self.launch(key),
            _ => Err(format!(
                "a database batch is one subject, not {}",
                keys.len()
            )),
        };
        if let Err(reason) = result {
            self.lines
                .push(format!("  collect  database not started: {reason}"));
            self.finished = Some(Self::unobserved(
                &keys,
                ObserverErrorCode::CollectionFailed,
                &reason,
                Timestamp::now(),
            ));
        }
    }

    /// A result (or a deadline) is evaluated on one poll and delivered on the
    /// next, so its times never post-date the commit of the tick that takes it.
    fn poll(&mut self, _current: Option<&Current>) -> Option<Vec<(SubjectKey, Outcome)>> {
        if let Some(done) = self.finished.take() {
            return Some(done);
        }
        let running = self.running.as_mut()?;
        running.job.track();
        if running.started_at.elapsed() > self.settings.deadline {
            let running = self.running.take().expect("checked");
            let key = running.key.clone();
            let detail = format!(
                "deadline of {} s passed; the process tree was ended",
                self.settings.deadline.as_secs()
            );
            self.finish(running, None, "ended at the deadline");
            self.finished = Some(Self::unobserved(
                &[key],
                ObserverErrorCode::CollectionTimedOut,
                &detail,
                Timestamp::now(),
            ));
            return None;
        }
        let exit = running.job.exit_code()?;
        let mut running = self.running.take().expect("checked");
        running.job.terminate();
        let outcome = self.evaluate(&running, exit);
        let verdict = match &outcome {
            Outcome::Unobserved(error) => format!("failed ({})", crate::runner::wire(&error.code)),
            _ => "collected".to_string(),
        };
        let key = running.key.clone();
        self.finish(running, Some(exit), &verdict);
        // Delivered on the next poll: the Coordinator commits with the time
        // its tick began, so every time of this result must lie before the
        // next tick (a result evaluated now could post-date this tick's).
        self.finished = Some(vec![(key, outcome)]);
        None
    }

    fn committed(&mut self) {
        let Some(keep) = self.last_attempt.clone() else {
            return;
        };
        let Ok(entries) = std::fs::read_dir(&self.settings.scratch_dir) else {
            return;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let name = entry.file_name().to_string_lossy().into_owned();
            if name.starts_with(ATTEMPT_PREFIX)
                && path != keep
                && entry.file_type().is_ok_and(|t| t.is_dir())
            {
                let _ = std::fs::remove_dir_all(&path);
            }
        }
    }

    fn shutdown(&mut self) {
        if let Some(running) = self.running.take() {
            self.finish(running, None, "ended by shutdown");
        }
    }

    fn lines(&mut self) -> Vec<String> {
        std::mem::take(&mut self.lines)
    }
}

#[cfg(test)]
mod tests;

/// Which collector a batch went to.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Dependency,
    Database,
}

/// The one collector the Coordinator holds: routes each batch (module docs).
pub struct Dispatch {
    dependency: Box<dyn Collector>,
    /// `None` when the instance has no own environment.
    database: Option<Box<dyn Collector>>,
    active: Option<Kind>,
    last: Option<Kind>,
    /// Outcomes answered without a collector (no own environment).
    pending: Option<Vec<(SubjectKey, Outcome)>>,
}

impl Dispatch {
    pub fn new(dependency: Box<dyn Collector>, database: Option<Box<dyn Collector>>) -> Self {
        Self {
            dependency,
            database,
            active: None,
            last: None,
            pending: None,
        }
    }

    /// The collector of the running batch, if any.
    pub fn active(&self) -> Option<Kind> {
        self.active
    }

    fn is_database(key: &SubjectKey) -> bool {
        key.guard == DATABASE_GUARD
    }
}

impl Collector for Dispatch {
    fn batch_for(&mut self, due: &[SubjectKey]) -> Vec<SubjectKey> {
        match due.first() {
            Some(first) if Self::is_database(first) => vec![first.clone()],
            _ => {
                let dependency: Vec<SubjectKey> = due
                    .iter()
                    .filter(|key| !Self::is_database(key))
                    .cloned()
                    .collect();
                if dependency.is_empty() {
                    return Vec::new();
                }
                self.dependency
                    .batch_for(&dependency)
                    .into_iter()
                    .filter(|key| !Self::is_database(key))
                    .collect()
            }
        }
    }

    fn start(&mut self, selection: &[SubjectDescriptor]) {
        let database = !selection.is_empty() && selection.iter().all(|d| Self::is_database(&d.key));
        if database {
            self.active = Some(Kind::Database);
            match self.database.as_mut() {
                Some(collector) => collector.start(selection),
                None => {
                    // No own environment: answered at once by poll.
                    self.active = None;
                    self.last = None;
                    self.pending = Some(DatabaseCollector::unobserved(
                        &selection.iter().map(|d| d.key.clone()).collect::<Vec<_>>(),
                        ObserverErrorCode::CollectionFailed,
                        "this instance has no own environment: no database collector",
                        Timestamp::now(),
                    ));
                }
            }
        } else {
            self.active = Some(Kind::Dependency);
            self.dependency.start(selection);
        }
    }

    fn poll(&mut self, current: Option<&Current>) -> Option<Vec<(SubjectKey, Outcome)>> {
        if let Some(done) = self.pending.take() {
            return Some(done);
        }
        let outcomes = match self.active? {
            Kind::Dependency => self.dependency.poll(current),
            Kind::Database => self.database.as_mut()?.poll(current),
        }?;
        self.last = self.active.take();
        Some(outcomes)
    }

    fn committed(&mut self) {
        match self.last {
            Some(Kind::Dependency) => self.dependency.committed(),
            Some(Kind::Database) => {
                if let Some(database) = self.database.as_mut() {
                    database.committed();
                }
            }
            None => {}
        }
    }

    fn shutdown(&mut self) {
        self.dependency.shutdown();
        if let Some(database) = self.database.as_mut() {
            database.shutdown();
        }
        self.active = None;
    }

    fn lines(&mut self) -> Vec<String> {
        let mut out = self.dependency.lines();
        if let Some(database) = self.database.as_mut() {
            out.extend(database.lines());
        }
        out
    }
}
