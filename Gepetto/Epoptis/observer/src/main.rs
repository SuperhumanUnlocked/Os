//! Epoptis Observer command line (BL-192 AP-1, AP-3, AP-4).
//!
//! `--version` prints the package name and version and exits 0.
//! `run --config <path> --instance <id>` validates the configuration file,
//! opens the instance's state directory (creating it when absent, recovering it
//! as `state` describes), starts the watches of every configured root
//! (`change`), rechecks stored source identities, prints timestamped start facts
//! including the state and watch summary, and then reports hints, coverage,
//! waits and the queue (`runner`) until Ctrl+C, Ctrl+Break or the console
//! closes; it prints a shutdown line and exits 0.
//! `rebuild-state --config <path> --instance <id>` is the operator verb that
//! writes a fresh, empty, unpaused generation and exits 0.
//! An invalid configuration exits 1 before anything is started; a state
//! directory held by another live Observer exits 3; a state file operation that
//! fails exits 1. Any other invocation prints the usage line and exits 2.
//!
//! This build has no listener, collector or child process: a hint is recorded
//! dirty/STALE once and queued, and no batch starts. The declared port is
//! reported, not bound.

use std::ffi::OsString;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::time::{Duration, Instant};

use epoptis_observer::change::{ChangeSource, Timing, configured_roots};
use epoptis_observer::config;
use epoptis_observer::coordinator::{Coordinator, CoordinatorTiming, FsMutationProbe};
use epoptis_observer::runner::Runner;
use epoptis_observer::state::freshness::FreshnessPolicy;
use epoptis_observer::state::{self, Store, StoreError};
use epoptis_observer::timestamp::{self, Timestamp};

const NAME: &str = env!("CARGO_PKG_NAME");
const VERSION: &str = env!("CARGO_PKG_VERSION");
const EXIT_FAILURE: u8 = 1;
const EXIT_USAGE: u8 = 2;
const EXIT_STATE_LOCKED: u8 = 3;
/// How often the loop drains watch events and advances the coordinator.
const STEP: Duration = Duration::from_millis(500);

#[derive(Clone, Copy, PartialEq, Eq)]
enum Verb {
    Run,
    RebuildState,
}

enum Command {
    Version,
    Instance {
        verb: Verb,
        config: PathBuf,
        instance: String,
    },
}

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    match parse_command(&args) {
        Some(Command::Version) => {
            say(&format!("{NAME} {VERSION}"));
            ExitCode::SUCCESS
        }
        Some(Command::Instance {
            verb,
            config,
            instance,
        }) => match verb {
            Verb::Run => run(&config, &instance),
            Verb::RebuildState => rebuild_state(&config, &instance),
        },
        None => {
            eprintln!(
                "usage: {NAME} --version | {NAME} run --config <path> --instance <id> \
                 | {NAME} rebuild-state --config <path> --instance <id>"
            );
            ExitCode::from(EXIT_USAGE)
        }
    }
}

/// `--version` alone, or `run`/`rebuild-state` with `--config` and
/// `--instance` each exactly once (either order) and nothing else.
fn parse_command(args: &[OsString]) -> Option<Command> {
    match args {
        [only] if only == "--version" => Some(Command::Version),
        [verb, rest @ ..] if rest.len() == 4 => {
            let verb = match verb.to_str()? {
                "run" => Verb::Run,
                "rebuild-state" => Verb::RebuildState,
                _ => return None,
            };
            let (mut config, mut instance) = (None, None);
            for pair in rest.chunks(2) {
                let slot = match pair[0].to_str()? {
                    "--config" => &mut config,
                    "--instance" => &mut instance,
                    _ => return None,
                };
                if slot.replace(pair[1].clone()).is_some() {
                    return None;
                }
            }
            let instance = instance?.into_string().ok().filter(|id| !id.is_empty())?;
            Some(Command::Instance {
                verb,
                config: PathBuf::from(config?),
                instance,
            })
        }
        _ => None,
    }
}

fn load_config(path: &Path, instance: &str) -> Result<config::Config, ExitCode> {
    config::load(path, instance).map_err(|refusal| {
        eprintln!("{refusal}");
        ExitCode::from(EXIT_FAILURE)
    })
}

fn state_failure(error: &StoreError) -> ExitCode {
    eprintln!("{error}");
    match error {
        StoreError::Locked { .. } => ExitCode::from(EXIT_STATE_LOCKED),
        _ => ExitCode::from(EXIT_FAILURE),
    }
}

fn run(config_path: &Path, instance: &str) -> ExitCode {
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    let runtime = match tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
    {
        Ok(runtime) => runtime,
        Err(error) => {
            eprintln!("{NAME}: cannot start the async runtime: {error}");
            return ExitCode::FAILURE;
        }
    };
    let signals = match runtime.block_on(async { ShutdownSignals::install() }) {
        Ok(signals) => signals,
        Err(error) => {
            eprintln!("{NAME}: cannot install the shutdown handlers: {error}");
            return ExitCode::FAILURE;
        }
    };
    // Recovery (and its durable INTERRUPTED commit) happens here, before any
    // start fact is printed.
    let (store, report) = match Store::open(
        &config.state_dir,
        &config.instance,
        FreshnessPolicy::RULED,
        Timestamp::now(),
    ) {
        Ok(opened) => opened,
        Err(error) => return state_failure(&error),
    };

    let roots = configured_roots(&config.roots);
    let source = match ChangeSource::start(&roots, Timing::DEFAULT) {
        Ok(source) => source,
        Err(error) => {
            eprintln!("{NAME}: cannot start the watches: {error}");
            return ExitCode::FAILURE;
        }
    };
    let probe = FsMutationProbe {
        roots: roots.clone(),
        launcher_root: config.launcher_root.clone(),
        settle: FsMutationProbe::SETTLE,
        recent: FsMutationProbe::RECENT,
    };
    let host = std::env::var("COMPUTERNAME").unwrap_or_else(|_| "localhost".into());
    let coordinator = Coordinator::new(&host, CoordinatorTiming::DEFAULT, None, Box::new(probe));
    let mut runner = Runner::new(store, source, coordinator, false);
    let recheck = runner.start_recheck(Timestamp::now());

    event(&format!("{NAME} {VERSION} start"));
    event(&format!("  instance {}", config.instance));
    event(&format!(
        "  port     {} (declared; not bound in this build)",
        config.port
    ));
    for (key, root) in config.roots.entries() {
        match root {
            Some(path) => event(&format!("  root     {key:<10} {}", path.display())),
            None => event(&format!("  root     {key:<10} n/a")),
        }
    }
    event(&format!("  config   {}", config.path.display()));
    event(&format!("  state    {}", runner.store.dir().display()));
    let projection = runner.store.projection();
    match &projection.current {
        Some(current) => event(&format!(
            "  current  generation {}, {} subject(s)",
            current.generation,
            current.subjects.len()
        )),
        None => event(&format!(
            "  current  not loaded ({} left untouched)",
            state::CURRENT_FILE
        )),
    }
    match &projection.pause {
        None => event("  pause    none"),
        Some(pause) => event(&format!(
            "  pause    AUTO_PAUSED {}: {} (clear with rebuild-state)",
            pause.reason.as_str(),
            pause.detail
        )),
    }
    if let Some(id) = &report.interrupted_attempt {
        event(&format!("  recovery {id} recorded as INTERRUPTED"));
    }
    if !report.removed_temporaries.is_empty() {
        event(&format!(
            "  recovery removed {} leftover temporary file(s)",
            report.removed_temporaries.len()
        ));
    }
    event(&format!("  watch    {}", runner.watch_summary()));
    for line in recheck {
        event(&line);
    }
    event("running; Ctrl+C or closing this console stops the observer");

    let mut signals = signals;
    let reason = runtime.block_on(async {
        let mut step = tokio::time::interval(STEP);
        step.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
        loop {
            tokio::select! {
                reason = signals.next() => break reason,
                _ = step.tick() => {
                    for line in runner.step(Instant::now(), Timestamp::now()) {
                        event(&line);
                    }
                }
            }
        }
    });
    event(&format!("{NAME} shutdown ({reason})"));
    ExitCode::SUCCESS
}

fn rebuild_state(config_path: &Path, instance: &str) -> ExitCode {
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    match state::rebuild_state(&config.state_dir, &config.instance, Timestamp::now()) {
        Ok(report) => {
            event(&format!(
                "rebuild-state {}: generation {} written, 0 subjects",
                config.state_dir.display(),
                report.generation
            ));
            match &report.cleared {
                Some(pause) => event(&format!(
                    "  pause    cleared AUTO_PAUSED {}: {}",
                    pause.reason.as_str(),
                    pause.detail
                )),
                None => event("  pause    none was set"),
            }
            if report.schedule_reset {
                event(&format!(
                    "  schedule {} reset to its default",
                    state::SCHEDULE_FILE
                ));
            }
            ExitCode::SUCCESS
        }
        Err(error) => state_failure(&error),
    }
}

/// The console events that end a run. Installed before the start facts are
/// printed, so a Ctrl+C after "running" is never lost.
struct ShutdownSignals {
    ctrl_c: tokio::signal::windows::CtrlC,
    ctrl_break: tokio::signal::windows::CtrlBreak,
    ctrl_close: tokio::signal::windows::CtrlClose,
}

impl ShutdownSignals {
    fn install() -> std::io::Result<Self> {
        Ok(Self {
            ctrl_c: tokio::signal::windows::ctrl_c()?,
            ctrl_break: tokio::signal::windows::ctrl_break()?,
            ctrl_close: tokio::signal::windows::ctrl_close()?,
        })
    }

    async fn next(&mut self) -> &'static str {
        tokio::select! {
            _ = self.ctrl_c.recv() => "ctrl_c",
            _ = self.ctrl_break.recv() => "ctrl_break",
            _ = self.ctrl_close.recv() => "console_close",
        }
    }
}

/// One timestamped line on stdout.
fn event(line: &str) {
    say(&format!("{} {line}", timestamp::utc_now()));
}

/// Write one line to stdout, ignoring a closed console: shutdown after the
/// console went away must still exit 0 instead of panicking in `println!`.
fn say(line: &str) {
    let mut out = std::io::stdout().lock();
    let _ = writeln!(out, "{line}");
    let _ = out.flush();
}
