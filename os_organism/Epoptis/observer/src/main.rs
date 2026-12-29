//! Epoptis Observer command line.
//!
//! `--version` prints the package name and version and exits 0.
//! `run --config <path> --instance <id>` validates the configuration file,
//! re-enables Ctrl+C (even when it inherited the ignore flag), opens the
//! instance's state directory (creating it when absent, recovering it as
//! `state` describes), creates the instance's stop event (`stop`) and control pipe (`control`), binds the
//! read listener on `127.0.0.1:<port>` (`serve`; a port in use refuses the
//! start, exit 1), starts the watches of every configured root (`change`),
//! rechecks stored source identities, prints timestamped start facts, queues
//! the initial collection of every target never collected and of the own
//! database subject (at every unpaused start), starts the relay of the other
//! instances' database observations (`relay`), and then runs:
//! hints, coverage, waits, the queue and the collector (`runner`, `collector`)
//! until Ctrl+C, Ctrl+Break, the console closes or `stop` sets the event; a
//! running collection is then ended and recorded as interrupted, the listener
//! closes, and it prints a shutdown line and exits 0.
//! `stop --config <path> --instance <id>` sets that instance's stop event (it
//! never creates one) and waits until the instance is gone: exit 0; exit 4
//! when it is not running, exit 5 when it did not end within [`STOP_WAIT`].
//! `rebuild-state --config <path> --instance <id>` is the operator verb that
//! writes a fresh, empty, unpaused generation and exits 0.
//! `repair-database-schedule --config <path> --instance <id>` replaces an
//! unloadable `schedule_database.json` by an empty database schedule and exits
//! 0; a loadable or absent one is left as it is.
//! `set-schedule --config <path> --instance <id> --guard <world|database> --environment
//! <production|lane_1|lane_2> --cadence <No|Daily|Weekly|Monthly>` sets one
//! schedule entry and exits 0; an unknown guard, environment (`development`
//! included) or cadence exits 2; so does `database` for any environment but the
//! instance's own, and for the own one while database schedules are not
//! enabled (`control::DATABASE_SCHEDULES_ENABLED`).
//! An invalid configuration exits 1 before anything is started; a state
//! directory held by another live Observer exits 3; a state file operation that
//! fails exits 1. Any other invocation prints the usage line and exits 2.
//!
//! `source-inventory --repo-root <main worktree> --git-exe <git>
//! [--machine-config <path>] [--capture <target>=<file>]...` reads one
//! inventory request from stdin and writes one snapshot of the requested
//! committed revisions to stdout
//! (`source_reporting`): exit 0 complete, 5 with gaps, 2 with
//! `REQUEST_INVALID` on stderr. It starts no instance and writes no file.
//!
//! `source-analysis --machine-config <path> --installation
//! <lane_1|lane_2|production> [--repo-root <main worktree> --git-exe <git>]
//! [--manifest <file>]` (repository and Git for a lane, never for production)
//! reads one analysis request from stdin and writes one result to stdout
//! (`source_reporting::analysis`): exit 0 complete, 5 partial, 1 failed or
//! cancelled (Ctrl+C), 2 with `REQUEST_INVALID` on stderr. It starts no
//! instance, and the installation's language adapters only for what must be
//! analyzed again; only a publishing request writes, and only to the installation's
//! structure store.
//!
//! `control --config <path> --instance <id> --action <…> [--scope …] [--mode …]
//! [--cadence …] [--guard …]` sends one request over the instance's control pipe
//! (`control`) and prints the answer: exit 0 for OK/QUEUED/SCHEDULED/RECOVERED,
//! 6 BUSY, 7 REFUSED, 4 not running.
//!
//! The listener serves reads only; control goes over the pipe. The only child
//! processes are the contained Reporter runs and the Git of the two source verbs.

use std::ffi::{OsStr, OsString};
use std::io::Write;
use std::os::windows::ffi::{OsStrExt as _, OsStringExt as _};
use std::path::{Path, PathBuf};
use std::process::ExitCode;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use arc_swap::ArcSwap;
use epoptis_observer::serve::{self, Identity, Published, Server, Snapshot};
use epoptis_observer::stop::{StopEvent, Stopped};
use epoptis_observer::{control, port_contract, relay};

use epoptis_observer::change::{ChangeSource, RootSet, Timing, configured_roots};
use epoptis_observer::collector::database::{self, DatabaseCollector, DatabaseSettings, Dispatch};
use epoptis_observer::collector::{ReporterCollector, Settings, launcher};
use epoptis_observer::config;
use epoptis_observer::coordinator::{Collector, Coordinator, CoordinatorTiming, FsMutationProbe};
use epoptis_observer::runner::Runner;
use epoptis_observer::schedule::{self, SystemLocalClock};
use epoptis_observer::source_reporting::analysis::contract::{AnalysisResult, Status};
use epoptis_observer::source_reporting::analysis::{self, AnalysisContext};
use epoptis_observer::source_reporting::{Request, RequestError, ScanContext, SourceGuard};
use epoptis_observer::state::freshness::FreshnessPolicy;
use epoptis_observer::state::{self, Store, StoreError};
use epoptis_observer::timestamp::{self, Timestamp};

const NAME: &str = env!("CARGO_PKG_NAME");
const VERSION: &str = env!("CARGO_PKG_VERSION");
const EXIT_FAILURE: u8 = 1;
const EXIT_USAGE: u8 = 2;
const EXIT_STATE_LOCKED: u8 = 3;
const EXIT_NOT_RUNNING: u8 = 4;
const EXIT_STOP_TIMEOUT: u8 = 5;
/// `source-inventory` wrote a snapshot with gaps, `source-analysis` a partial
/// result.
const EXIT_GAPS: u8 = 5;
const EXIT_BUSY: u8 = 6;
const EXIT_REFUSED: u8 = 7;
/// How long `control` waits while every control pipe instance is busy.
const CONTROL_WAIT: Duration = Duration::from_secs(5);
/// How often the loop drains watch events and advances the coordinator.
const STEP: Duration = Duration::from_millis(500);
/// How often the loop checks the stop event.
const STOP_POLL: Duration = Duration::from_millis(200);
/// How long `stop` waits for the instance to be gone.
const STOP_WAIT: Duration = Duration::from_secs(30);

#[derive(Clone, PartialEq, Eq)]
enum Verb {
    Run,
    Stop,
    RebuildState,
    RepairDatabaseSchedule,
    SetSchedule {
        guard: String,
        environment: String,
        cadence: String,
    },
    Control {
        action: String,
        scope: Option<String>,
        mode: Option<String>,
        cadence: Option<String>,
        guard: Option<String>,
    },
}

/// The options of `source-inventory`.
struct Options {
    repo_root: OsString,
    git_exe: OsString,
    machine_config: Option<OsString>,
    /// Target and file of each `--capture`, in order.
    captures: Vec<(String, PathBuf)>,
}

/// The options of `source-analysis`.
struct AnalysisOptions {
    /// The main worktree and Git.
    repository: Option<(OsString, OsString)>,
    machine_config: PathBuf,
    installation: String,
    manifest: Option<PathBuf>,
}

enum Command {
    Version,
    /// `None`: the verb with options it does not accept.
    SourceAnalysis(Option<AnalysisOptions>),
    /// `None`: the verb with options it does not accept.
    SourceInventory(Option<Options>),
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
        Some(Command::SourceAnalysis(options)) => source_analysis(options),
        Some(Command::SourceInventory(options)) => source_inventory(options),
        Some(Command::Instance {
            verb,
            config,
            instance,
        }) => match verb {
            Verb::Run => run(&config, &instance),
            Verb::Stop => stop(&config, &instance),
            Verb::RebuildState => rebuild_state(&config, &instance),
            Verb::RepairDatabaseSchedule => repair_database_schedule(&config, &instance),
            Verb::SetSchedule {
                guard,
                environment,
                cadence,
            } => set_schedule(&config, &instance, &guard, &environment, &cadence),
            Verb::Control {
                action,
                scope,
                mode,
                cadence,
                guard,
            } => control(&config, &instance, &action, scope, mode, cadence, guard),
        },
        None => {
            eprintln!(
                "usage: {NAME} --version | {NAME} run --config <path> --instance <id> \
                 | {NAME} stop --config <path> --instance <id> \
                 | {NAME} control --config <path> --instance <id> --action <status|request_scan|configure_schedule> \
                 [--scope <production|lane_1|lane_2|development|all>] [--mode <normal|recovery>] \
                 [--cadence <No|Daily|Weekly|Monthly>] [--guard <world|dependency|database>] \
                 | {NAME} rebuild-state --config <path> --instance <id> \
                 | {NAME} repair-database-schedule --config <path> --instance <id> \
                 | {NAME} set-schedule --config <path> --instance <id> --guard <world|database> \
                 --environment <production|lane_1|lane_2> --cadence <No|Daily|Weekly|Monthly> \
                 | {NAME} {SOURCE_INVENTORY_USAGE} \
                 | {NAME} {SOURCE_ANALYSIS_USAGE}"
            );
            ExitCode::from(EXIT_USAGE)
        }
    }
}

const SOURCE_INVENTORY_USAGE: &str = "source-inventory --repo-root <path> --git-exe <path> \
     [--machine-config <path>] [--capture <production|export>=<file>]... (request on stdin)";

const SOURCE_ANALYSIS_USAGE: &str = "source-analysis --machine-config <path> \
     --installation <lane_1|lane_2|production> [--repo-root <path> --git-exe <path>] [--manifest <file>] \
     (request on stdin)";

/// `--version` alone; `source-inventory` and `source-analysis` with their own options; `run`/`stop`/`rebuild-state` with `--config` and
/// `--instance`; `set-schedule` with those and `--guard`, `--environment`,
/// `--cadence`; `control` with those two and `--action`, optionally
/// `--scope`, `--mode`, `--cadence`, `--guard`. Each option at most once, in
/// any order, with a non-empty value; every required one present; nothing else.
fn parse_command(args: &[OsString]) -> Option<Command> {
    if let Some((verb, rest)) = args.split_first() {
        if verb == "source-inventory" {
            return Some(Command::SourceInventory(parse_source_inventory(rest)));
        }
        if verb == "source-analysis" {
            return Some(Command::SourceAnalysis(parse_source_analysis(rest)));
        }
    }
    if let [only] = args {
        return (only == "--version").then_some(Command::Version);
    }
    let (verb, rest) = args.split_first()?;
    let (required, optional): (&[&str], &[&str]) = match verb.to_str()? {
        "run" | "stop" | "rebuild-state" | "repair-database-schedule" => {
            (&["--config", "--instance"], &[])
        }
        "set-schedule" => (
            &[
                "--config",
                "--instance",
                "--guard",
                "--environment",
                "--cadence",
            ],
            &[],
        ),
        "control" => (
            &["--config", "--instance", "--action"],
            &["--scope", "--mode", "--cadence", "--guard"],
        ),
        _ => return None,
    };
    if rest.len() % 2 != 0 {
        return None;
    }
    let names: Vec<&str> = required.iter().chain(optional).copied().collect();
    let mut values: Vec<Option<String>> = vec![None; names.len()];
    for pair in rest.chunks(2) {
        let index = names.iter().position(|name| pair[0] == *name)?;
        let value = pair[1]
            .clone()
            .into_string()
            .ok()
            .filter(|v| !v.is_empty())?;
        if values[index].replace(value).is_some() {
            return None;
        }
    }
    if values[..required.len()].iter().any(Option::is_none) {
        return None;
    }
    let mut values = values.into_iter();
    let config = PathBuf::from(values.next()??);
    let instance = values.next()??;
    let verb = match verb.to_str()? {
        "run" => Verb::Run,
        "stop" => Verb::Stop,
        "rebuild-state" => Verb::RebuildState,
        "repair-database-schedule" => Verb::RepairDatabaseSchedule,
        "control" => Verb::Control {
            action: values.next()??,
            scope: values.next()?,
            mode: values.next()?,
            cadence: values.next()?,
            guard: values.next()?,
        },
        _ => Verb::SetSchedule {
            guard: values.next()??,
            environment: values.next()??,
            cadence: values.next()??,
        },
    };
    Some(Command::Instance {
        verb,
        config,
        instance,
    })
}

/// `--capture <target>=<file>` any number of times, every other option at most
/// once, each with a non-empty value; `--repo-root` and `--git-exe` required,
/// nothing else. Paths keep their `OsString` form.
fn parse_source_inventory(rest: &[OsString]) -> Option<Options> {
    let (pairs, []) = rest.as_chunks::<2>() else {
        return None;
    };
    let mut values: [Option<OsString>; 3] = [None, None, None];
    let mut captures = Vec::new();
    for [name, value] in pairs {
        if name == "--capture" {
            captures.push(split_capture(value)?);
            continue;
        }
        let index = ["--repo-root", "--git-exe", "--machine-config"]
            .iter()
            .position(|known| name == known)?;
        if value.is_empty() || values[index].replace(value.clone()).is_some() {
            return None;
        }
    }
    let [repo_root, git_exe, machine_config] = values;
    Some(Options {
        repo_root: repo_root?,
        git_exe: git_exe?,
        machine_config,
        captures,
    })
}

/// Every option at most once with a non-empty value; `--manifest` may be
/// missing, and `--repo-root` and `--git-exe` both.
fn parse_source_analysis(rest: &[OsString]) -> Option<AnalysisOptions> {
    let (pairs, []) = rest.as_chunks::<2>() else {
        return None;
    };
    let mut values: [Option<OsString>; 5] = [const { None }; 5];
    for [name, value] in pairs {
        let index = [
            "--repo-root",
            "--git-exe",
            "--machine-config",
            "--installation",
            "--manifest",
        ]
        .iter()
        .position(|known| name == known)?;
        if value.is_empty() || values[index].replace(value.clone()).is_some() {
            return None;
        }
    }
    let [repo_root, git_exe, machine_config, installation, manifest] = values;
    let repository = match (repo_root, git_exe) {
        (Some(repo_root), Some(git_exe)) => Some((repo_root, git_exe)),
        (None, None) => None,
        _ => return None,
    };
    Some(AnalysisOptions {
        repository,
        machine_config: machine_config?.into(),
        installation: installation?.into_string().ok()?,
        manifest: manifest.map(PathBuf::from),
    })
}

/// `<target>=<file>` at its first `=`, neither part empty.
fn split_capture(value: &OsStr) -> Option<(String, PathBuf)> {
    let wide: Vec<u16> = value.encode_wide().collect();
    let at = wide.iter().position(|unit| *unit == u16::from(b'='))?;
    let target = String::from_utf16(&wide[..at]).ok()?;
    let file = OsString::from_wide(&wide[at + 1..]);
    (!target.is_empty() && !file.is_empty()).then(|| (target, file.into()))
}

fn source_inventory(options: Option<Options>) -> ExitCode {
    let collected = match options {
        None => Err(RequestError::new(format!(
            "usage: {NAME} {SOURCE_INVENTORY_USAGE}"
        ))),
        Some(options) => ScanContext::new(
            &options.repo_root,
            &options.git_exe,
            options.machine_config.as_deref().map(OsStr::as_ref),
        )
        .and_then(|context| {
            let context = options
                .captures
                .into_iter()
                .try_fold(context, |context, (target, file)| {
                    context.with_capture(&target, file)
                })?;
            let request = Request::read(std::io::stdin().lock())?;
            SourceGuard::new(context).collect(request)
        }),
    };
    let snapshot = match collected {
        Ok(snapshot) => snapshot,
        Err(error) => {
            eprintln!("{error}");
            return ExitCode::from(EXIT_USAGE);
        }
    };
    let mut out = std::io::stdout().lock();
    // A consumer that did not get the whole document must not read success.
    if let Err(error) = out
        .write_all(snapshot.to_json().as_bytes())
        .and_then(|()| out.flush())
    {
        eprintln!("{NAME}: cannot write the snapshot: {error}");
        return ExitCode::from(EXIT_FAILURE);
    }
    if snapshot.gaps.is_empty() {
        ExitCode::SUCCESS
    } else {
        ExitCode::from(EXIT_GAPS)
    }
}

/// Set by Ctrl+C while `source-analysis` works.
static ANALYSIS_CANCELLED: AtomicBool = AtomicBool::new(false);

fn source_analysis(options: Option<AnalysisOptions>) -> ExitCode {
    let answered = match options {
        None => Err(RequestError::new(format!(
            "usage: {NAME} {SOURCE_ANALYSIS_USAGE}"
        ))),
        Some(options) => AnalysisContext::new(
            (options.repository.as_ref()).map(|(root, git)| (root.as_os_str(), git.as_os_str())),
            &options.machine_config,
            &options.installation,
            options.manifest,
            &ANALYSIS_CANCELLED,
        )
        .and_then(|context| {
            cancel_analysis_on_ctrl_c();
            analysis::run(&context, std::io::stdin().lock())
        }),
    };
    let result: AnalysisResult = match answered {
        Ok(result) => result,
        Err(error) => {
            eprintln!("{error}");
            return ExitCode::from(EXIT_USAGE);
        }
    };
    let mut out = std::io::stdout().lock();
    if let Err(error) = out
        .write_all(result.to_json().as_bytes())
        .and_then(|()| out.flush())
    {
        eprintln!("{NAME}: cannot write the result: {error}");
        return ExitCode::from(EXIT_FAILURE);
    }
    match result.status {
        Status::Complete => ExitCode::SUCCESS,
        Status::Partial => ExitCode::from(EXIT_GAPS),
        Status::Failed | Status::Cancelled => ExitCode::from(EXIT_FAILURE),
    }
}

/// Ctrl+C and Ctrl+Break ask the analysis to stop: it ends its child, frees
/// its lock and answers CANCELLED. Every other console event ends the process.
fn cancel_analysis_on_ctrl_c() {
    unsafe extern "system" fn on_event(event: u32) -> i32 {
        const CTRL_C_EVENT: u32 = 0;
        const CTRL_BREAK_EVENT: u32 = 1;
        let ours = matches!(event, CTRL_C_EVENT | CTRL_BREAK_EVENT);
        if ours {
            ANALYSIS_CANCELLED.store(true, Ordering::SeqCst);
        }
        i32::from(ours)
    }
    // SAFETY: the handler is a function of this program with the expected
    // signature; it only stores to an atomic. Clearing the inherited ignore
    // flag (null handler, `add = 0`) installs nothing.
    unsafe {
        SetConsoleCtrlHandler(None, 0);
        SetConsoleCtrlHandler(Some(on_event), 1);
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
    enable_ctrl_c();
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
    // The lock is held from here: the stop event and the port are this
    // instance's.
    let stop_event = match StopEvent::create(&config.state_dir) {
        Ok(event) => event,
        Err(error) => {
            eprintln!("{NAME}: cannot create the stop event: {error}");
            return ExitCode::FAILURE;
        }
    };
    let Some(mut identity) = Identity::new(&config.instance, config.port) else {
        eprintln!(
            "{NAME}: port {} has no paired Os port (port - {})",
            config.port,
            port_contract::OS_PORT_OFFSET
        );
        return ExitCode::FAILURE;
    };
    let me = control::Instance {
        instance: config.instance.clone(),
        start_id: identity.start_id.clone(),
    };
    let (jobs, mut control_jobs) = tokio::sync::mpsc::channel::<control::Job>(control::QUEUE);
    let control_server = match control::pipe_name(&config.state_dir)
        .and_then(|name| control::Server::start(name, me.clone(), jobs))
    {
        Ok(server) => server,
        Err(error) => {
            eprintln!("{NAME}: start refused: cannot create the control pipe: {error}");
            return ExitCode::FAILURE;
        }
    };
    identity.control = Some(control_server.name().to_string());
    identity.roots = config
        .roots
        .entries()
        .into_iter()
        .filter_map(|(key, root)| root.map(|_| key))
        .collect();
    let roots = RootSet::new(
        configured_roots(&config.roots),
        config
            .production_context
            .as_ref()
            .map(|c| c.tools_root.clone()),
    );
    let own = control::own_environment(&roots, &config.launcher_root);
    // The other instances' own database observations, relayed in memory only
    // (BL-194 B1-D7): the peers come from the machine file and nowhere else.
    let (peers, unasked) = relay::peers(&config.peers, &roots);
    let board = Arc::new(relay::Board::new(
        own,
        roots.roots.iter().map(|(key, _)| *key).collect(),
        peers,
    ));
    identity.relay = Some(board.clone());
    let published: Published = Arc::new(ArcSwap::from_pointee(Snapshot {
        projection: store.projection(),
        active: false,
        queued: Vec::new(),
        waiting: Vec::new(),
        watch: Default::default(),
        schedule: None,
        database_schedule: Default::default(),
        published_at: Timestamp::now(),
    }));
    let server = match Server::start(identity.clone(), published.clone()) {
        Ok(server) => server,
        Err(error) => {
            eprintln!(
                "{NAME}: start refused: cannot listen on {}: {error}",
                identity.host()
            );
            return ExitCode::FAILURE;
        }
    };

    let settings = Settings {
        launcher_root: config.launcher_root.clone(),
        scratch_dir: config.scratch_dir.clone(),
        roots: roots.clone(),
        instance_root: config
            .production_context
            .as_ref()
            .map(|c| c.instance_root.clone()),
        deadline: Settings::DEADLINE,
    };
    let source = match ChangeSource::start(&roots, Timing::DEFAULT) {
        Ok(source) => source,
        Err(error) => {
            eprintln!("{NAME}: cannot start the watches: {error}");
            return ExitCode::FAILURE;
        }
    };
    let probe = FsMutationProbe {
        roots: roots.clone(),
        launcher_dirs: launcher::install_dirs(&config.launcher_root),
        settle: FsMutationProbe::SETTLE,
        recent: FsMutationProbe::RECENT,
    };
    let host = std::env::var("COMPUTERNAME").unwrap_or_else(|_| "localhost".into());
    let collector = ReporterCollector::new(settings.clone());
    let database_settings = database_settings(&config, &roots, own);
    let dispatch = Dispatch::new(
        Box::new(collector),
        database_settings
            .clone()
            .map(|s| Box::new(DatabaseCollector::new(s)) as Box<dyn Collector>),
    );
    let coordinator = Coordinator::new(
        &host,
        CoordinatorTiming::DEFAULT,
        Some(Box::new(dispatch)),
        Box::new(probe),
    );
    let mut runner = Runner::new(store, source, coordinator, Box::new(SystemLocalClock))
        .with_own_environment(own);
    let mut recheck = runner.start_recheck(Timestamp::now());
    recheck.extend(runner.queue_initial_collections(Timestamp::now()));
    runner.watch_database_files();

    event(&format!("{NAME} {VERSION} start"));
    event(&format!("  instance {}", config.instance));
    event(&format!(
        "  listen   http://{} (GET /health, /current, /batch, /schedule, /databases; reads only)",
        server.local_addr()
    ));
    event(&format!(
        "  origin   {} (the paired Os instance: port - {})",
        identity.origin,
        port_contract::OS_PORT_OFFSET
    ));
    event(&format!(
        "  stop     {} (set by: {NAME} stop --config <path> --instance {})",
        stop_event.name(),
        config.instance
    ));
    event(&format!(
        "  control  {} (current user and SYSTEM only; {NAME} control --config <path> --instance {} --action ...)",
        control_server.name(),
        config.instance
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
            "  current  generation {}, {} subject(s), schema {}{}",
            current.generation,
            current.subjects.len(),
            current.schema_version,
            if current.schema_version == state::model::SCHEMA_VERSION {
                String::new()
            } else {
                format!(
                    " (read as is; the next commit writes schema {})",
                    state::model::SCHEMA_VERSION
                )
            }
        )),
        None => event(&format!(
            "  current  not loaded ({} left untouched)",
            state::CURRENT_FILE
        )),
    }
    match &projection.pause {
        None => event("  pause    none"),
        Some(pause) => event(&format!(
            "  pause    AUTO_PAUSED {}: {} (clear with: control --action request_scan --mode recovery; or rebuild-state while stopped)",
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
    event(&format!(
        "  collect  {} -m {} (started directly, as {} would; deadline {} s), scratch {}",
        launcher::interpreter(&settings.launcher_root).display(),
        launcher::MODULE,
        launcher::LAUNCHER_SCRIPT,
        settings.deadline.as_secs(),
        settings.scratch_dir.display()
    ));
    event(&match &database_settings {
        Some(db) => format!(
            "  database {} -m {} --environment {} (own environment; deadline {} s; {}={}, {}={})",
            launcher::interpreter(&db.launcher_root).display(),
            database::MODULE,
            db.own.as_str(),
            db.deadline.as_secs(),
            database::ROOT_VARIABLE,
            db.bundle_root().display(),
            database::INSTANCE_DIR_VARIABLE,
            db.instance_dir.display()
        ),
        None if !control::DATABASE_SCANS_ENABLED => {
            "  database not enabled in this build".to_string()
        }
        None => "  database none: this instance's launcher_root is no configured root".to_string(),
    });
    for finding in runner.schedule_findings() {
        event(&format!("  schedule {finding}"));
    }
    event(&relay_line(&board, &unasked));
    let relay = match relay::Relay::start(board.clone(), relay::Settings::DEFAULT) {
        Ok(relay) => Some(relay),
        Err(error) => {
            event(&format!("  relay    not started: {error}"));
            None
        }
    };
    for line in recheck {
        event(&line);
    }
    published.store(Arc::new(runner.snapshot(Timestamp::now())));
    event("running; Ctrl+C, closing this console or `stop` stops the observer");

    let mut signals = signals;
    let reason = runtime.block_on(async {
        let mut step = tokio::time::interval(STEP);
        step.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
        let mut stop_poll = tokio::time::interval(STOP_POLL);
        stop_poll.set_missed_tick_behavior(tokio::time::MissedTickBehavior::Delay);
        let mut repeats = control::Repeats::default();
        loop {
            tokio::select! {
                reason = signals.next() => break reason,
                _ = stop_poll.tick() => {
                    if stop_event.is_set() {
                        break "stop";
                    }
                }
                _ = step.tick() => {
                    for line in runner.step(Instant::now(), Timestamp::now()) {
                        event(&line);
                    }
                    published.store(Arc::new(runner.snapshot(Timestamp::now())));
                }
                Some(job) = control_jobs.recv() => {
                    let at = Instant::now();
                    let answer = match repeats.get(&job.request.action_id, at) {
                        Some(first) => first,
                        None => {
                            let (answer, lines) =
                                runner.apply_control(&job.request, &me, Timestamp::now());
                            for line in lines {
                                event(&line);
                            }
                            repeats.remember(&job.request.action_id, at, &answer);
                            published.store(Arc::new(runner.snapshot(Timestamp::now())));
                            answer
                        }
                    };
                    let _ = job.reply.send(answer);
                }
            }
        }
    });
    // From here every control request is refused (SHUTTING_DOWN).
    control_jobs.close();
    while let Ok(job) = control_jobs.try_recv() {
        let _ = job.reply.send(me.refuse(
            Some(&job.request.action_id),
            control::Reason::ShuttingDown,
            "the Observer is shutting down",
        ));
    }
    for line in runner.shutdown(
        &format!("the Observer stopped ({reason})"),
        Timestamp::now(),
    ) {
        event(&line);
    }
    published.store(Arc::new(runner.snapshot(Timestamp::now())));
    if let Some(relay) = relay {
        if relay.shutdown(serve::SHUTDOWN_WAIT) {
            event("  relay    stopped");
        } else {
            event("  relay    stopped; a request still open ends with the process");
        }
    }
    if server.shutdown(serve::SHUTDOWN_WAIT) {
        event("  listen   closed");
    } else {
        event("  listen   closed; connections still open end with the process");
    }
    if control_server.shutdown(serve::SHUTDOWN_WAIT) {
        event("  control  closed");
    } else {
        event("  control  closed; connections still open end with the process");
    }
    event(&format!("{NAME} shutdown ({reason})"));
    ExitCode::SUCCESS
}

/// The start fact of the relay: the peers asked, the bounds, the instances
/// not asked (no environment).
fn relay_line(board: &relay::Board, unasked: &[String]) -> String {
    let asked: Vec<String> = board
        .peers()
        .iter()
        .map(|p| {
            format!(
                "{} {}:{} ({})",
                p.instance,
                port_contract::LOOPBACK,
                p.port,
                p.environment.as_str()
            )
        })
        .collect();
    let mut line = if asked.is_empty() {
        "  relay    no peer".to_string()
    } else {
        format!(
            "  relay    {} peer(s), GET {} every {} s (at most {} ms, {} KiB; memory only): {}",
            asked.len(),
            relay::PEER_TARGET,
            relay::PEER_INTERVAL.as_secs(),
            relay::PEER_TIMEOUT.as_millis(),
            relay::PEER_MAX_BYTES / 1024,
            asked.join(", ")
        )
    };
    if !unasked.is_empty() {
        line.push_str(&format!(
            "; not asked (no environment): {}",
            unasked.join(", ")
        ));
    }
    line
}

/// `control`: read the instance's `start_id` with `status`, send one request,
/// print the answer (one JSON line). Exit 0 for OK, QUEUED, SCHEDULED or
/// RECOVERED; [`EXIT_BUSY`] for BUSY; [`EXIT_REFUSED`] for REFUSED;
/// [`EXIT_NOT_RUNNING`] when no instance runs.
fn control(
    config_path: &Path,
    instance: &str,
    action: &str,
    scope: Option<String>,
    mode: Option<String>,
    cadence: Option<String>,
    guard: Option<String>,
) -> ExitCode {
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    let not_running = || {
        eprintln!(
            "control {}: not running (no control pipe for {})",
            config.instance,
            config.state_dir.display()
        );
        ExitCode::from(EXIT_NOT_RUNNING)
    };
    if !config.state_dir.is_dir() {
        return not_running();
    }
    let pipe = match control::pipe_name(&config.state_dir) {
        Ok(pipe) => pipe,
        Err(error) => {
            eprintln!("control {}: {error}", config.instance);
            return ExitCode::FAILURE;
        }
    };
    let millis = Timestamp::now().as_millis();
    let base = format!("cli-{millis}-{}", std::process::id());
    let ask = |request: serde_json::Value| control::send(&pipe, &request, CONTROL_WAIT);
    let status =
        match ask(serde_json::json!({ "action_id": format!("{base}-status"), "action": "status" }))
        {
            Ok(answer) => answer,
            Err(control::ClientError::NotRunning) => return not_running(),
            Err(control::ClientError::Io(error)) => {
                eprintln!("control {}: {error}", config.instance);
                return ExitCode::FAILURE;
            }
        };
    let answer = if action == "status" {
        status
    } else {
        let mut request = serde_json::Map::new();
        request.insert("action_id".into(), base.clone().into());
        request.insert("start_id".into(), status["start_id"].clone());
        request.insert("action".into(), action.into());
        let mode = match (action, mode) {
            ("request_scan", None) => Some("normal".to_string()),
            (_, mode) => mode,
        };
        for (name, value) in [
            ("scope", scope),
            ("mode", mode),
            ("cadence", cadence),
            ("guard", guard),
        ] {
            if let Some(value) = value {
                request.insert(name.into(), value.into());
            }
        }
        match ask(serde_json::Value::Object(request)) {
            Ok(answer) => answer,
            Err(control::ClientError::NotRunning) => return not_running(),
            Err(control::ClientError::Io(error)) => {
                eprintln!("control {}: {error}", config.instance);
                return ExitCode::FAILURE;
            }
        }
    };
    say(&answer.to_string());
    match answer["outcome"].as_str() {
        Some("OK" | "QUEUED" | "SCHEDULED" | "RECOVERED") => ExitCode::SUCCESS,
        Some("BUSY") => ExitCode::from(EXIT_BUSY),
        _ => ExitCode::from(EXIT_REFUSED),
    }
}

/// The database collector's settings, all from the Observer's own
/// configuration; `None` without an own environment or while database scans
/// are not enabled.
fn database_settings(
    config: &config::Config,
    roots: &RootSet,
    own: Option<epoptis_observer::change::RootKey>,
) -> Option<DatabaseSettings> {
    let own = own.filter(|_| control::DATABASE_SCANS_ENABLED)?;
    let own_root = roots.root(own)?.to_path_buf();
    let instance_root = config
        .production_context
        .as_ref()
        .map(|c| c.instance_root.as_path());
    Some(DatabaseSettings {
        launcher_root: config.launcher_root.clone(),
        scratch_dir: config.scratch_dir.clone(),
        own,
        instance_dir: DatabaseSettings::instance_dir(own, &own_root, instance_root),
        own_root,
        machine_config: std::path::absolute(&config.path).unwrap_or_else(|_| config.path.clone()),
        deadline: database::DEADLINE,
    })
}

/// `repair-database-schedule`: replace an unloadable `schedule_database.json`
/// by an empty database schedule (exit 0); a loadable or absent one is left
/// as it is (exit 0, nothing written). Exit 3 while an Observer holds the
/// directory, 1 on a file failure.
fn repair_database_schedule(config_path: &Path, instance: &str) -> ExitCode {
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    match state::repair_database_schedule(&config.state_dir, &config.instance, Timestamp::now()) {
        Ok((state::DatabaseScheduleRepair::Nothing { state }, _)) => {
            event(&format!(
                "repair-database-schedule {}: {} is {state}; nothing to repair, nothing written",
                config.state_dir.display(),
                state::DATABASE_SCHEDULE_FILE
            ));
            ExitCode::SUCCESS
        }
        Ok((
            state::DatabaseScheduleRepair::Replaced {
                reason,
                bytes,
                fnv1a64,
            },
            _,
        )) => {
            event(&format!(
                "repair-database-schedule {}: {} replaced by an empty database schedule \
                 (was {} {}; {bytes} bytes, fnv1a64 {fnv1a64})",
                config.state_dir.display(),
                state::DATABASE_SCHEDULE_FILE,
                reason.reason.as_str(),
                reason.detail
            ));
            ExitCode::SUCCESS
        }
        Err(error) => state_failure(&error),
    }
}

/// `stop`: set the instance's stop event and wait until it is gone.
fn stop(config_path: &Path, instance: &str) -> ExitCode {
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    match epoptis_observer::stop::request(&config.state_dir, STOP_WAIT) {
        Ok(Stopped::Ended) => {
            event(&format!("stop {}: stopped", config.instance));
            ExitCode::SUCCESS
        }
        Ok(Stopped::NotRunning) => {
            eprintln!(
                "stop {}: not running (no Observer holds {})",
                config.instance,
                config.state_dir.display()
            );
            ExitCode::from(EXIT_NOT_RUNNING)
        }
        Ok(Stopped::StillRunning) => {
            eprintln!(
                "stop {}: signalled, but it did not end within {} s",
                config.instance,
                STOP_WAIT.as_secs()
            );
            ExitCode::from(EXIT_STOP_TIMEOUT)
        }
        Err(error) => {
            eprintln!("stop {}: {error}", config.instance);
            ExitCode::FAILURE
        }
    }
}

// Declared here: `Win32_System_Console` is not a feature of the frozen
// windows-sys baseline; kernel32 is linked by every Windows program.
#[link(name = "kernel32")]
unsafe extern "system" {
    fn SetConsoleCtrlHandler(
        handler: Option<unsafe extern "system" fn(u32) -> i32>,
        add: i32,
    ) -> i32;
}

/// Restore normal Ctrl+C processing: a process started in a new process group
/// (or by a parent that ignores Ctrl+C) inherits the ignore flag, and the
/// console would then never deliver Ctrl+C to the run loop.
fn enable_ctrl_c() {
    // SAFETY: a null handler with `add = 0` only clears the process's
    // ignore-Ctrl+C attribute; it installs and removes no handler.
    unsafe { SetConsoleCtrlHandler(None, 0) };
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
            if report.database_schedule_reset {
                event(&format!(
                    "  schedule {} reset to its default (it was not loadable)",
                    state::DATABASE_SCHEDULE_FILE
                ));
            }
            ExitCode::SUCCESS
        }
        Err(error) => state_failure(&error),
    }
}

/// Set one schedule entry. The entry keeps its `last_run`; its `last_due` is
/// set to the latest slot before now, so it is first due at the next slot;
/// `catchup` is on (one missed slot is caught up after downtime).
fn set_schedule(
    config_path: &Path,
    instance: &str,
    guard: &str,
    environment: &str,
    cadence: &str,
) -> ExitCode {
    use epoptis_observer::change::{RootKey, worlds};
    use epoptis_observer::state::model::{Cadence, ScheduleEntry};
    let config = match load_config(config_path, instance) {
        Ok(config) => config,
        Err(code) => return code,
    };
    let refuse = |message: String| {
        eprintln!("set-schedule refused: {message}");
        ExitCode::from(EXIT_USAGE)
    };
    let Some(env) = RootKey::parse(environment) else {
        return refuse(if environment.eq_ignore_ascii_case("development") {
            "Development is no scope; use production, lane_1 or lane_2".into()
        } else {
            format!("--environment {environment:?} is not production, lane_1 or lane_2")
        });
    };
    if !configured_roots(&config.roots)
        .iter()
        .any(|(key, _)| *key == env)
    {
        return refuse(format!(
            "roots.{environment} is null in {}",
            config.path.display()
        ));
    }
    if guard == control::DATABASE_GUARD {
        let roots = RootSet::new(configured_roots(&config.roots), None);
        let own = control::own_environment(&roots, &config.launcher_root);
        if own != Some(env) {
            return refuse(format!(
                "the {guard} guard schedules only this instance's own environment ({}); \
                 --environment {environment} is refused",
                own.map_or("none", RootKey::as_str)
            ));
        }
        if !control::DATABASE_SCHEDULES_ENABLED {
            return refuse(format!(
                "{guard} schedules of {environment} are not enabled in this build; \
                 schedule_database.json is not written"
            ));
        }
    } else if !worlds().contains(&guard) {
        return refuse(format!(
            "--guard {guard:?} is not one of {}",
            worlds().join(", ")
        ));
    }
    let cadence = match cadence {
        "No" => Cadence::No,
        "Daily" => Cadence::Daily,
        "Weekly" => Cadence::Weekly,
        "Monthly" => Cadence::Monthly,
        other => {
            return refuse(format!(
                "--cadence {other:?} is not No, Daily, Weekly or Monthly"
            ));
        }
    };
    let now = Timestamp::now();
    let (mut store, _) = match Store::open(
        &config.state_dir,
        &config.instance,
        FreshnessPolicy::RULED,
        now,
    ) {
        Ok(opened) => opened,
        Err(error) => return state_failure(&error),
    };
    let database = guard == control::DATABASE_GUARD;
    let previous = if database {
        store.database_schedule_entry(guard, env.as_str())
    } else {
        store.schedule_entry(guard, env.as_str())
    };
    let entry = ScheduleEntry {
        cadence,
        last_due: schedule::last_slot(cadence, now, &SystemLocalClock),
        catchup: true,
        ..previous
    };
    let written = if database {
        store.set_database_schedule_entries(vec![entry])
    } else {
        store.set_schedule_entry(entry)
    };
    if let Err(error) = written {
        return state_failure(&error);
    }
    let next = schedule::next_slot(cadence, now, &SystemLocalClock)
        .map_or_else(|| "never".to_string(), |slot| slot.to_string());
    event(&format!(
        "set-schedule {guard}@{}: {cadence:?}, next due {next}",
        env.as_str()
    ));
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
