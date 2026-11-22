//! The Reporter bridge (BL-192 AP-5): the Observer's collector runs the
//! unchanged Dependency Reporter as a contained child, one target per batch.
//!
//! - **Invocation:** `<PowerShell 7> -NoProfile -NonInteractive -File
//!   <launcher_root>\Gepetto\Epoptis\dependency_reporting\Invoke-DependencyReport.ps1
//!   --repo-root <target> --reports-dir <scratch_dir>\<attempt>\reports
//!   --cache-dir <scratch_dir>\cache`, for production also `--tools-root
//!   --instance-root` from `production_context`; cwd = `launcher_root`;
//!   stdout/stderr into `<attempt>\{stdout,stderr}.txt`. One run at a time.
//!   The shell is PowerShell 7 (the launcher `#requires -Version 7.0`):
//!   `%ProgramFiles%\PowerShell\7\pwsh.exe` when installed, else the MSIX
//!   package's `%LOCALAPPDATA%\Microsoft\WindowsApps\pwsh.exe`. The non-package
//!   children of a packaged process leave every job (measured: `cmd`, `ping`,
//!   the Reporter's `python`, `uv`, `winget`, `npm`), so with the MSIX shell the
//!   collector also tracks and ends descendants itself ([`job::Job::track`]),
//!   which an Observer killed outright cannot do: containment is then partial,
//!   and the run's terminal line says so.
//! - **Containment:** the tree runs in a kill-on-close Job Object ([`job`]);
//!   the deadline (15 min), a shutdown (Ctrl+C, console close) and the
//!   Observer's death end every descendant, and nothing outside the job.
//! - **Identity:** the launcher identity ([`launcher`]) before and after; a
//!   difference discards the result.
//! - **Validation** ([`report::parse`]) before any mapping; any failure, a
//!   non-zero exit or the deadline gives every subject of the target an
//!   Observer error outcome with the reason, never a pause.
//! - **Mapping** ([`mapping`]): the Reporter's verdicts, renamed.
//! - **Attempt folders:** after a committed batch every attempt folder but
//!   the last one is removed; the shared cache stays.

pub mod job;
pub mod launcher;
pub mod mapping;
pub mod report;

use std::fs::File;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use self::job::{Job, JobUsage, TreeUsage};
use crate::change::{RootKey, RootSet};
use crate::coordinator::Collector;
use crate::state::batch::{Outcome, SubjectDescriptor};
use crate::state::model::{Current, ObserverError, ObserverErrorCode, SubjectKey};
use crate::timestamp::Timestamp;

/// Everything the collector runs with.
#[derive(Debug, Clone)]
pub struct Settings {
    pub launcher_root: PathBuf,
    pub scratch_dir: PathBuf,
    pub roots: RootSet,
    /// `production_context.instance_root` (the tools root is in `roots`).
    pub instance_root: Option<PathBuf>,
    pub deadline: Duration,
    /// The PowerShell 7 that runs the launcher ([`powershell`]).
    pub shell: PathBuf,
    /// The shell is an MSIX package: its non-package children leave the job.
    pub shell_packaged: bool,
}

impl Settings {
    pub const DEADLINE: Duration = Duration::from_secs(15 * 60);
}

/// PowerShell 7: the installed (non-packaged) one when present, else the MSIX
/// package's alias; with whether it is the packaged one.
pub fn powershell() -> Option<(PathBuf, bool)> {
    let installed = std::env::var_os("ProgramFiles")
        .map(|root| PathBuf::from(root).join(r"PowerShell\7\pwsh.exe"))
        .filter(|path| path.is_file());
    if let Some(path) = installed {
        return Some((path, false));
    }
    std::env::var_os("LOCALAPPDATA")
        .map(|root| PathBuf::from(root).join(r"Microsoft\WindowsApps\pwsh.exe"))
        .filter(|path| path.exists())
        .map(|path| (path, true))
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
    peak_cores: f64,
}

/// What one run cost, for the terminal and the report.
#[derive(Debug, Clone, PartialEq)]
pub struct RunStats {
    pub target: String,
    pub wall: Duration,
    pub exit: Option<u32>,
    pub usage: JobUsage,
    /// What tracking saw (only with the packaged shell).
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

    fn command_line(&self, root: &Path, attempt: &Path, env: RootKey) -> String {
        let quote =
            |path: &Path| format!("\"{}\"", path.display().to_string().trim_end_matches('\\'));
        let mut line = format!(
            "{} -NoProfile -NonInteractive -File {} --repo-root {} --reports-dir {} --cache-dir {}",
            quote(&self.settings.shell),
            quote(&launcher::script(&self.settings.launcher_root)),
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
        let stdout =
            File::create(attempt.join("stdout.txt")).map_err(|e| format!("stdout file: {e}"))?;
        let stderr =
            File::create(attempt.join("stderr.txt")).map_err(|e| format!("stderr file: {e}"))?;
        let identity = launcher::identity(&self.settings.launcher_root);
        let line = self.command_line(&root, &attempt, env);
        let mut job = Job::spawn(&line, &self.settings.launcher_root, &stdout, &stderr)
            .map_err(|e| format!("cannot start the launcher: {e}"))?;
        job.set_tracking(self.settings.shell_packaged);
        self.lines.push(format!(
            "  collect  {} started: launcher pid {}, {}",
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
            peak_cores: 0.0,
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
            let stderr =
                std::fs::read_to_string(running.attempt.join("stderr.txt")).unwrap_or_default();
            let first = stderr
                .lines()
                .find(|l| !l.trim().is_empty())
                .unwrap_or("")
                .trim();
            let detail = format!(
                "launcher exit {exit}{}",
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
        let bytes = match std::fs::read(&path) {
            Ok(bytes) => bytes,
            Err(error) => {
                let detail = format!("exit 0 but {} unreadable: {error}", path.display());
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
        let stats = RunStats {
            target: running.env.as_str().into(),
            wall: running.started_at.elapsed(),
            exit,
            usage,
            tree,
            peak_cores: running.peak_cores,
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
        if self.settings.shell_packaged {
            self.lines.push(format!(
                "  collect  tree: {} descendant(s) seen, {} outside the job (PowerShell 7 is an MSIX package; ended at the deadline \
                 and at shutdown, not if the Observer is killed); tree cpu {:.1} s, peak tree working set {:.0} MiB",
                tree.descendants,
                tree.outside,
                (usage.cpu + tree.outside_cpu).as_secs_f64(),
                tree.peak_memory as f64 / (1024.0 * 1024.0),
            ));
        }
        self.last_attempt = Some(running.attempt.clone());
        self.last_stats = Some(stats);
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
        if self.settings.shell_packaged {
            running.job.track();
        }
        let now = Instant::now();
        let usage = running.job.usage();
        let cpu = usage.cpu + running.job.tree_usage().outside_cpu;
        let span = now.duration_since(running.sample.0).as_secs_f64();
        if span >= 0.25 {
            let cores = cpu.saturating_sub(running.sample.1).as_secs_f64() / span;
            running.peak_cores = running.peak_cores.max(cores);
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
            Some((_, Outcome::Unobserved(error))) if failed => format!("failed ({:?})", error.code),
            _ => "collected".to_string(),
        };
        self.finish(running, Some(exit), &verdict);
        Some(outcomes)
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
