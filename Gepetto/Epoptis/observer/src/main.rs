//! Epoptis Observer: foundation (BL-192 AP-1).
//!
//! `--version` prints the package name and version and exits 0.
//! `run --config <path> --instance <id>` validates the configuration file, prints
//! timestamped start facts and waits until Ctrl+C, Ctrl+Break or the console
//! closes, then prints a shutdown line and exits 0. An invalid configuration
//! exits 1 before anything is started. Any other invocation prints the usage
//! line and exits 2.
//!
//! This build observes nothing yet: no listener, watcher, scheduler, state file
//! or child process. The declared port is reported, not bound.

mod config;
mod timestamp;

use std::ffi::OsString;
use std::io::Write;
use std::path::PathBuf;
use std::process::ExitCode;

const NAME: &str = env!("CARGO_PKG_NAME");
const VERSION: &str = env!("CARGO_PKG_VERSION");
const EXIT_CONFIG_REFUSED: u8 = 1;
const EXIT_USAGE: u8 = 2;

enum Command {
    Version,
    Run { config: PathBuf, instance: String },
}

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    match parse_command(&args) {
        Some(Command::Version) => {
            say(&format!("{NAME} {VERSION}"));
            ExitCode::SUCCESS
        }
        Some(Command::Run { config, instance }) => run(&config, &instance),
        None => {
            eprintln!("usage: {NAME} --version | {NAME} run --config <path> --instance <id>");
            ExitCode::from(EXIT_USAGE)
        }
    }
}

/// `--version` alone, or `run` with `--config` and `--instance` each exactly
/// once (either order) and nothing else.
fn parse_command(args: &[OsString]) -> Option<Command> {
    match args {
        [only] if only == "--version" => Some(Command::Version),
        [verb, rest @ ..] if verb == "run" && rest.len() == 4 => {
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
            Some(Command::Run {
                config: PathBuf::from(config?),
                instance,
            })
        }
        _ => None,
    }
}

fn run(config_path: &std::path::Path, instance: &str) -> ExitCode {
    let config = match config::load(config_path, instance) {
        Ok(config) => config,
        Err(refusal) => {
            eprintln!("{refusal}");
            return ExitCode::from(EXIT_CONFIG_REFUSED);
        }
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
    event("running; Ctrl+C or closing this console stops the observer");

    let reason = runtime.block_on(signals.wait());
    event(&format!("{NAME} shutdown ({reason})"));
    ExitCode::SUCCESS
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

    async fn wait(mut self) -> &'static str {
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
