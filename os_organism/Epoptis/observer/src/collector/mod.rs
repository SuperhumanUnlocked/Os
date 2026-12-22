//! The Reporter bridge: the Observer's collector runs the
//! unchanged Dependency Reporter as a contained child, one target per batch.
//!
//! - **Direct start:** no PowerShell in the path. The collector does
//!   what the launcher `Invoke-DependencyReport.ps1` does ([`launcher`]): from
//!   `launcher_root`, `.venv` absent → precondition 64, `.venv\Scripts\
//!   python.exe` absent → 65, `python -c "import os_organism.Epoptis.
//!   dependency_reporting.report"` failing → 66 (each an Observer outcome for
//!   every subject of the target, never a pause); then `python -m
//!   os_organism.Epoptis.dependency_reporting.report --repo-root <target>
//!   --reports-dir <scratch_dir>\<attempt>\reports --cache-dir
//!   <scratch_dir>\cache`, for production also `--tools-root --instance-root`
//!   from `production_context`; cwd = `launcher_root`; the environment is the
//!   Observer's own minus the launcher's removed variables plus
//!   `PYTHONDONTWRITEBYTECODE=1`; stdout/stderr into the attempt folder. One
//!   run at a time. A parity test binds these constants to the script.
//! - **Containment:** the preflight and the run each run in a kill-on-close Job
//!   Object ([`job`]); the deadline (15 min), a shutdown (Ctrl+C, console
//!   close) and the Observer's death end the job. Descendants are tracked (the
//!   safety net and the measurement): each run line names how many there were
//!   and, by image, any that were outside the job when first seen.
pub mod database;
pub mod job;
pub mod launcher;
pub mod mapping;
pub mod report;

use std::fs::File;
use std::io::{Read as _, Seek as _, SeekFrom};
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use self::job::{Job, JobUsage, TreeUsage};
use crate::change::{RootKey, RootSet};
use crate::coordinator::Collector;
use crate::state::batch::{Outcome, SubjectDescriptor};
use crate::state::model::{Current, ObserverError, ObserverErrorCode, SubjectKey};
use crate::timestamp::Timestamp;

/// The longest the import preflight (precondition 66) may take.
const PREFLIGHT_TIMEOUT: Duration = Duration::from_secs(120);

/// The largest `latest.json` that is read (F207-14); real ones are below
/// 0.5 MiB.
const MAX_REPORT_BYTES: u64 = 8 << 20;
/// How much of a failed run's `stderr.txt` is read for its first line.
const MAX_STDERR_BYTES: u64 = 64 << 10;

/// Everything the collector runs with.
#[derive(Debug, Clone)]
pub struct Settings {
    pub launcher_root: PathBuf,
    pub scratch_dir: PathBuf,
    pub roots: RootSet,
    /// `production_context.instance_root` (the tools root is in `roots`).
    pub instance_root: Option<PathBuf>,
    pub deadline: Duration,
}

impl Settings {
    pub const DEADLINE: Duration = Duration::from_secs(15 * 60);
}

struct Running {
    env: RootKey,
    root: PathBuf,
    attempt: PathBuf,
    job: Job,
    started: Timestamp,
    started_at: Instant,
    identity: String,
    selection: Vec<SubjectKey>,
    sample: (Instant, Duration),
    /// The highest mean core use over one whole [`PEAK_WINDOW`]; `None` until
    /// a window completed.
    peak_cores: Option<f64>,
}

/// The window the peak core figure is averaged over. CPU time is charged in
/// scheduler quanta and a finished child's time arrives at once, so a shorter
/// window reports bursts no machine could run.
pub const PEAK_WINDOW: Duration = Duration::from_secs(2);

/// What one run cost, for the terminal and the report.
#[derive(Debug, Clone, PartialEq)]
pub struct RunStats {
    pub target: String,
    pub wall: Duration,
    pub exit: Option<u32>,
    pub usage: JobUsage,
    /// What tracking saw of the tree.
    pub tree: TreeUsage,
    pub peak_cores: f64,
    pub verdict: String,
}

pub struct ReporterCollector {
    settings: Settings,
    running: Option<Running>,
    finished: Option<Vec<(SubjectKey, Outcome)>>,
    last_attempt: Option<PathBuf>,
    lines: Vec<String>,
    last_stats: Option<RunStats>,
}

impl ReporterCollector {
    pub fn new(settings: Settings) -> Self {
        Self {
            settings,
            running: None,
            finished: None,
            last_attempt: None,
            lines: Vec::new(),
            last_stats: None,
        }
    }

    pub fn last_stats(&self) -> Option<&RunStats> {
        self.last_stats.as_ref()
    }

    /// Whether `pid` is in the running collection's job (tests).
    #[cfg(test)]
    pub fn contains(&self, pid: u32) -> Option<bool> {
        self.running
            .as_ref()
            .and_then(|running| running.job.contains(pid))
    }

    /// The process id of the running launcher, if any.
    #[cfg(test)]
    pub fn running_pid(&self) -> Option<u32> {
        self.running.as_ref().map(|running| running.job.pid())
    }

    fn all(
        selection: &[SubjectKey],
        code: ObserverErrorCode,
        detail: &str,
        now: Timestamp,
    ) -> Vec<(SubjectKey, Outcome)> {
        selection
            .iter()
            .map(|key| {
                (
                    key.clone(),
                    Outcome::Unobserved(ObserverError::new(code, detail, now)),
                )
            })
            .collect()
    }

    /// The Reporter's arguments, as the launcher would pass them on.
    fn arguments(&self, root: &Path, attempt: &Path, env: RootKey) -> String {
        let mut line = format!(
            "--repo-root {} --reports-dir {} --cache-dir {}",
            quote(root),
            quote(&attempt.join("reports")),
            quote(&self.settings.scratch_dir.join("cache")),
        );
        if env == RootKey::Production
            && let (Some(tools), Some(instance)) = (
                &self.settings.roots.tools_root,
                &self.settings.instance_root,
            )
        {
            line.push_str(&format!(
                " --tools-root {} --instance-root {}",
                quote(tools),
                quote(instance)
            ));
        }
        line
    }

    /// The launcher's checks 64, 65 and 66, in its order; the interpreter.
    fn preconditions(
        &self,
        attempt: &Path,
        environment: &[(String, String)],
    ) -> Result<PathBuf, String> {
        preflight(
            &self.settings.launcher_root,
            launcher::MODULE,
            attempt,
            environment,
        )
    }

    fn launch(&mut self, selection: &[SubjectKey]) -> Result<(), String> {
        let env = selection
            .iter()
            .find_map(|key| RootKey::parse(&key.physical_id))
            .ok_or("the selection names no target")?;
        let root = self
            .settings
            .roots
            .root(env)
            .ok_or_else(|| format!("roots.{} is not configured", env.as_str()))?
            .to_path_buf();
        let attempt = self
            .settings
            .scratch_dir
            .join(format!("attempt-{}", Timestamp::now().as_millis()));
        std::fs::create_dir_all(attempt.join("reports"))
            .map_err(|e| format!("create {}: {e}", attempt.display()))?;
        std::fs::create_dir_all(self.settings.scratch_dir.join("cache"))
            .map_err(|e| format!("create cache: {e}"))?;
        let environment = launcher::environment();
        let identity = launcher::identity(&self.settings.launcher_root);
        let python = self.preconditions(&attempt, &environment)?;
        let stdout =
            File::create(attempt.join("stdout.txt")).map_err(|e| format!("stdout file: {e}"))?;
        let stderr =
            File::create(attempt.join("stderr.txt")).map_err(|e| format!("stderr file: {e}"))?;
        let line = format!(
            "{} -m {} {}",
            quote(&python),
            launcher::MODULE,
            self.arguments(&root, &attempt, env)
        );
        let job = Job::spawn(
            &line,
            &self.settings.launcher_root,
            &environment,
            &stdout,
            &stderr,
        )
        .map_err(|e| format!("cannot start the Reporter: {e}"))?;
        self.lines.push(format!(
            "  collect  {} started: reporter pid {}, {}",
            env.as_str(),
            job.pid(),
            attempt.display()
        ));
        let now = Instant::now();
        self.running = Some(Running {
            env,
            root,
            attempt,
            job,
            started: Timestamp::now(),
            started_at: now,
            identity,
            selection: selection.to_vec(),
            sample: (now, Duration::ZERO),
            peak_cores: None,
        });
        Ok(())
    }

    fn evaluate(
        &self,
        running: &Running,
        exit: u32,
        current: Option<&Current>,
    ) -> Vec<(SubjectKey, Outcome)> {
        let now = Timestamp::now();
        let selection = &running.selection;
        if exit != 0 {
            let stderr = stderr_head(&running.attempt.join("stderr.txt"));
            let first = stderr
                .lines()
                .find(|l| !l.trim().is_empty())
                .unwrap_or("")
                .trim();
            let detail = format!(
                "reporter exit {exit}{}",
                if first.is_empty() {
                    String::new()
                } else {
                    format!(": {first}")
                }
            );
            return Self::all(selection, ObserverErrorCode::CollectionFailed, &detail, now);
        }
        let after = launcher::identity(&self.settings.launcher_root);
        if after != running.identity {
            let detail = format!(
                "launcher identity changed during the run ({} -> {after})",
                running.identity
            );
            return Self::all(selection, ObserverErrorCode::LauncherChanged, &detail, now);
        }
        let path = running.attempt.join("reports").join("latest.json");
        let bytes = match read_report(&path) {
            Ok(bytes) => bytes,
            Err(problem) => {
                let detail = format!("exit 0 but {} {problem}", path.display());
                return Self::all(selection, ObserverErrorCode::ResultRejected, &detail, now);
            }
        };
        let root = running.root.display().to_string();
        let expected = report::Expected {
            root: &root,
            started: running.started,
            finished: now,
        };
        match report::parse(&bytes, &expected) {
            Ok(document) => mapping::outcomes(
                &document,
                running.env,
                &running.root,
                selection,
                current,
                now,
            ),
            Err(reason) => Self::all(selection, ObserverErrorCode::ResultRejected, &reason, now),
        }
    }

    fn finish(&mut self, mut running: Running, exit: Option<u32>, verdict: &str) {
        let usage = running.job.usage();
        let tree = running.job.tree_usage();
        running.job.terminate();
        let wall = running.started_at.elapsed();
        // A run shorter than one window has no window peak: its mean stands in.
        let mean = (usage.cpu + tree.outside_cpu).as_secs_f64() / wall.as_secs_f64().max(1e-3);
        let stats = RunStats {
            target: running.env.as_str().into(),
            wall,
            exit,
            usage,
            tree: tree.clone(),
            peak_cores: running.peak_cores.unwrap_or(mean),
            verdict: verdict.into(),
        };
        self.lines.push(format!(
            "  collect  {} {verdict} in {:.1} s: exit {}, {} processes, cpu {:.1} s (peak {:.2} cores), peak memory {:.0} MiB",
            stats.target,
            stats.wall.as_secs_f64(),
            exit.map_or_else(|| "-".to_string(), |code| code.to_string()),
            usage.processes,
            usage.cpu.as_secs_f64(),
            stats.peak_cores,
            usage.peak_memory as f64 / (1024.0 * 1024.0),
        ));
        let images = tree
            .images
            .iter()
            .map(|i| match (i.in_job, i.outside) {
                (n, 0) => format!("{} x{n}", i.image),
                (0, o) => format!("{} x{o} OUTSIDE", i.image),
                (n, o) => format!("{} x{n} (+{o} OUTSIDE)", i.image),
            })
            .collect::<Vec<_>>()
            .join(", ");
        self.lines.push(format!(
            "  collect  tree: {} descendant(s), {} outside the job; tree cpu {:.1} s, peak tree working set {:.0} MiB; {}",
            tree.descendants,
            tree.outside,
            (usage.cpu + tree.outside_cpu).as_secs_f64(),
            tree.peak_memory as f64 / (1024.0 * 1024.0),
            if images.is_empty() { "no descendants".to_string() } else { images },
        ));
        self.last_attempt = Some(running.attempt.clone());
        self.last_stats = Some(stats);
    }
}

/// The report's bytes, or what is wrong with it. One larger than
/// [`MAX_REPORT_BYTES`] is refused by its size, before any of it is read.
fn read_report(path: &Path) -> Result<Vec<u8>, String> {
    let unreadable = |error: std::io::Error| format!("unreadable: {error}");
    let file = File::open(path).map_err(unreadable)?;
    let size = file.metadata().map_err(unreadable)?.len();
    if size > MAX_REPORT_BYTES {
        return Err(format!("is {size} bytes > {MAX_REPORT_BYTES}"));
    }
    let mut bytes = Vec::new();
    // A file that still grows is read no further than the size judged above.
    file.take(size)
        .read_to_end(&mut bytes)
        .map_err(unreadable)?;
    Ok(bytes)
}

/// The first [`MAX_STDERR_BYTES`] of a failed run's stderr; empty when it
/// cannot be read.
fn stderr_head(path: &Path) -> String {
    let mut bytes = Vec::new();
    match File::open(path).and_then(|file| file.take(MAX_STDERR_BYTES).read_to_end(&mut bytes)) {
        Ok(_) => String::from_utf8_lossy(&bytes).into_owned(),
        Err(_) => String::new(),
    }
}

/// The last line with text in the last [`MAX_STDERR_BYTES`] of `path`, trimmed;
/// empty when there is none or the file cannot be read.
fn stderr_last_line(path: &Path) -> String {
    let tail = || -> std::io::Result<Vec<u8>> {
        let mut file = File::open(path)?;
        let size = file.metadata()?.len();
        file.seek(SeekFrom::Start(size.saturating_sub(MAX_STDERR_BYTES)))?;
        let mut bytes = Vec::new();
        file.take(MAX_STDERR_BYTES).read_to_end(&mut bytes)?;
        Ok(bytes)
    };
    let text = tail().unwrap_or_default();
    String::from_utf8_lossy(&text)
        .lines()
        .rev()
        .find(|l| !l.trim().is_empty())
        .unwrap_or("")
        .trim()
        .to_string()
}

/// The launcher's checks 64, 65 and 66 for `module`, in its order (shared by
/// the Reporter and the database collector); the interpreter.
fn preflight(
    root: &Path,
    module: &str,
    attempt: &Path,
    environment: &[(String, String)],
) -> Result<PathBuf, String> {
    let venv = root.join(launcher::VENV_DIR);
    if !venv.is_dir() {
        return Err(format!(
            "precondition 64 (launcher FAIL-CLOSED 64): no environment at {}",
            venv.display()
        ));
    }
    let python = launcher::interpreter(root);
    if !python.is_file() {
        return Err(format!(
            "precondition 65 (launcher FAIL-CLOSED 65): {} exists but the interpreter {} does not",
            venv.display(),
            python.display()
        ));
    }
    let out = File::create(attempt.join("preflight-stdout.txt"))
        .map_err(|e| format!("preflight stdout: {e}"))?;
    let err = File::create(attempt.join("preflight-stderr.txt"))
        .map_err(|e| format!("preflight stderr: {e}"))?;
    let line = format!("{} -c \"import {}\"", quote(&python), module);
    let mut job = Job::spawn(&line, root, environment, &out, &err).map_err(|e| {
        format!(
            "precondition 66 (launcher FAIL-CLOSED 66): cannot start {}: {e}",
            python.display()
        )
    })?;
    let code = job.wait(PREFLIGHT_TIMEOUT);
    job.terminate();
    match code {
        Some(0) => Ok(python),
        Some(code) => {
            let last = stderr_last_line(&attempt.join("preflight-stderr.txt"));
            Err(format!(
                "precondition 66 (launcher FAIL-CLOSED 66): {} cannot run {} (exit {code}){}",
                python.display(),
                module,
                if last.is_empty() {
                    String::new()
                } else {
                    format!(": {last}")
                }
            ))
        }
        None => Err(format!(
            "precondition 66 (launcher FAIL-CLOSED 66): the import preflight did not finish within {} s",
            PREFLIGHT_TIMEOUT.as_secs()
        )),
    }
}

impl Collector for ReporterCollector {
    /// One target: the first due subject's root (a due host subject alone
    /// picks the first configured root), with every subject of that target.
    fn batch_for(&mut self, due: &[SubjectKey]) -> Vec<SubjectKey> {
        let env = due
            .iter()
            .find_map(|key| {
                RootKey::parse(&key.physical_id)
                    .filter(|env| self.settings.roots.root(*env).is_some())
            })
            .or_else(|| self.settings.roots.roots.first().map(|(env, _)| *env));
        match env {
            Some(env) => mapping::target_keys(&self.settings.roots, env),
            None => due.to_vec(),
        }
    }

    fn start(&mut self, selection: &[SubjectDescriptor]) {
        let keys: Vec<SubjectKey> = selection.iter().map(|d| d.key.clone()).collect();
        if let Err(reason) = self.launch(&keys) {
            self.lines.push(format!("  collect  not started: {reason}"));
            self.finished = Some(Self::all(
                &keys,
                ObserverErrorCode::CollectionFailed,
                &reason,
                Timestamp::now(),
            ));
        }
    }

    fn poll(&mut self, current: Option<&Current>) -> Option<Vec<(SubjectKey, Outcome)>> {
        if let Some(done) = self.finished.take() {
            return Some(done);
        }
        let running = self.running.as_mut()?;
        running.job.track();
        let now = Instant::now();
        let usage = running.job.usage();
        let cpu = usage.cpu + running.job.tree_usage().outside_cpu;
        let span = now.duration_since(running.sample.0);
        if span >= PEAK_WINDOW {
            let cores = cpu.saturating_sub(running.sample.1).as_secs_f64() / span.as_secs_f64();
            running.peak_cores = Some(running.peak_cores.map_or(cores, |peak| peak.max(cores)));
            running.sample = (now, cpu);
        }
        if running.started_at.elapsed() > self.settings.deadline {
            let running = self.running.take().expect("checked");
            let selection = running.selection.clone();
            let detail = format!(
                "deadline of {} s passed; the process tree was ended",
                self.settings.deadline.as_secs()
            );
            self.finish(running, None, "ended at the deadline");
            return Some(Self::all(
                &selection,
                ObserverErrorCode::CollectionTimedOut,
                &detail,
                Timestamp::now(),
            ));
        }
        let exit = running.job.exit_code()?;
        let mut running = self.running.take().expect("checked");
        // End leftover descendants before reading what the run wrote.
        running.job.terminate();
        let outcomes = self.evaluate(&running, exit, current);
        let failed = outcomes
            .iter()
            .all(|(_, o)| matches!(o, Outcome::Unobserved(_)));
        let verdict = match outcomes.first() {
            Some((_, Outcome::Unobserved(error))) if failed => {
                format!("failed ({})", crate::runner::wire(&error.code))
            }
            _ => "collected".to_string(),
        };
        self.finish(running, Some(exit), &verdict);
        // Delivered on the next poll (F194-09): the Coordinator commits with
        // the time its tick began, and a row's facts carry the row's
        // `observed_at`; a result handed over on the poll that evaluated it
        // could post-date that tick and be refused whole. The next tick's
        // time is taken after this evaluation. A shutdown before then records
        // the subjects by the interruption rule (`Coordinator::abort`).
        self.finished = Some(outcomes);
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
            if name.starts_with("attempt-")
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

/// A path as one double-quoted command-line argument (no trailing separator,
/// which would escape the closing quote).
fn quote(path: &Path) -> String {
    format!("\"{}\"", path.display().to_string().trim_end_matches('\\'))
}
