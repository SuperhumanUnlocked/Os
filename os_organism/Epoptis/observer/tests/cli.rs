//! The Observer's command-line contract, run against the built binary.

use std::io::{BufRead as _, BufReader, Write};
use std::path::Path;
use std::process::{Child, Command, Output, Stdio};
use std::time::{Duration, Instant};

fn observer(arguments: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
        .args(arguments)
        .output()
        .expect("the built epoptis-observer binary starts")
}

#[test]
fn version_prints_name_and_version_and_exits_zero() {
    let output = observer(&["--version"]);
    assert_eq!(output.status.code(), Some(0));
    assert_eq!(
        String::from_utf8_lossy(&output.stdout),
        format!("{} {}\n", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"))
    );
    assert!(output.stderr.is_empty());
}

/// Any invocation that is not one complete verb is usage: exit 2, nothing
/// started.
#[test]
fn every_other_invocation_exits_two_with_usage() {
    let usage = format!(
        "usage: {name} --version | {name} run --config <path> --instance <id> \
         | {name} stop --config <path> --instance <id> \
         | {name} control --config <path> --instance <id> --action <status|request_scan|configure_schedule> \
         [--scope <production|lane_1|lane_2|development|all>] [--mode <normal|recovery>] \
         [--cadence <No|Daily|Weekly|Monthly>] [--guard <world|dependency|database>] \
         | {name} rebuild-state --config <path> --instance <id> \
         | {name} repair-database-schedule --config <path> --instance <id> \
         | {name} set-schedule --config <path> --instance <id> --guard <world|database> \
         --environment <production|lane_1|lane_2> --cadence <No|Daily|Weekly|Monthly> \
         | {name} source-inventory --repo-root <path> --git-exe <path> \
         [--machine-config <path>] [--capture <production|export>=<file>]... (request on stdin) \
         | {name} source-analysis --machine-config <path> \
         --installation <lane_1|lane_2|production> [--repo-root <path> --git-exe <path>] [--manifest <file>] \
         (request on stdin)\n",
        name = env!("CARGO_PKG_NAME")
    );
    for arguments in [
        &["--unknown"][..],
        &[],
        &["--version", "--version"],
        &["run"],
        &["run", "--config", "c.json"],
        &["run", "--config", "c.json", "--instance"],
        &["run", "--config", "c.json", "--config", "d.json"],
        &[
            "run",
            "--config",
            "c.json",
            "--instance",
            "lane-1",
            "--extra",
        ],
        &["run", "--config", "c.json", "--port", "18900"],
        &["run", "--config", "c.json", "--instance", ""],
        &["rebuild-state", "--config", "c.json"],
        &["stop", "--instance", "lane-1"],
        &["control", "--config", "c.json", "--instance", "lane-1"],
        &[
            "control",
            "--config",
            "c.json",
            "--instance",
            "lane-1",
            "--action",
            "status",
            "--force",
            "1",
        ],
        &[
            "control",
            "--config",
            "c.json",
            "--instance",
            "lane-1",
            "--action",
            "status",
            "--scope",
        ],
        &["rebuild", "--config", "c.json", "--instance", "lane-1"],
        &["set-schedule", "--config", "c.json", "--instance", "lane-1"],
    ] {
        let output = observer(arguments);
        assert_eq!(output.status.code(), Some(2), "{arguments:?}");
        assert!(output.stdout.is_empty(), "{arguments:?}");
        assert_eq!(
            String::from_utf8_lossy(&output.stderr),
            usage,
            "{arguments:?}"
        );
    }
}

/// A refused configuration exits nonzero before anything is started: no start
/// fact is printed, and the refusal names the file, the entry and its value.
#[test]
fn a_refused_configuration_exits_one_and_starts_nothing() {
    let mut file = tempfile::NamedTempFile::new().expect("temporary configuration file");
    file.write_all(
        br#"{"roots":{"production":null,"lane_1":null,"lane_2":null},
             "instances":{"lane-1":{"port":70000,"state_dir":"C:\\unused","launcher_root":"C:\\l","scratch_dir":"C:\\s"}}}"#,
    )
    .expect("configuration written");
    let path = file.path().to_str().expect("utf-8 temp path");
    let output = observer(&["run", "--instance", "lane-1", "--config", path]);
    assert_eq!(output.status.code(), Some(1));
    assert!(output.stdout.is_empty(), "nothing was started");
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains(path) && stderr.contains("instances.lane-1.port = 70000"),
        "{stderr}"
    );
}

/// A started Observer whose stdout was read up to its "running" line.
struct Running {
    child: Child,
    facts: String,
    /// What it wrote to stderr so far.
    errors: std::sync::Arc<std::sync::Mutex<String>>,
    lines: std::sync::mpsc::Receiver<String>,
    /// The configuration and instance it runs as: `drop` stops it by them.
    config: std::path::PathBuf,
    instance: String,
}

impl Running {
    fn start(config: &Path) -> Self {
        Self::start_as(config, "lane-1")
    }

    fn start_as(config: &Path, instance: &str) -> Self {
        Self::start_with(config, instance, &[])
    }

    /// As `start_as`, with extra environment variables for the Observer.
    fn start_with(config: &Path, instance: &str, environment: &[(&str, &str)]) -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
            .args([
                "run",
                "--config",
                config.to_str().unwrap(),
                "--instance",
                instance,
            ])
            .envs(environment.iter().copied())
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("observer starts");
        let errors = std::sync::Arc::new(std::sync::Mutex::new(String::new()));
        let (stderr, kept) = (child.stderr.take().unwrap(), errors.clone());
        let reading = std::thread::spawn(move || {
            for line in BufReader::new(stderr).split(b'\n').map_while(Result::ok) {
                let line = String::from_utf8_lossy(&line);
                kept.lock().unwrap().push_str(&format!("{line}\n"));
            }
        });
        let stdout = child.stdout.take().unwrap();
        let (sender, lines) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if sender.send(line).is_err() {
                    return;
                }
            }
        });
        let mut running = Self {
            child,
            facts: String::new(),
            errors,
            lines,
            config: config.to_path_buf(),
            instance: instance.to_string(),
        };
        while let Ok(line) = running.lines.recv_timeout(Duration::from_secs(30)) {
            running.facts.push_str(&line);
            running.facts.push('\n');
            if line.contains(" running; ") {
                return running;
            }
        }
        let ended = running.exit_within(Duration::from_secs(5));
        if ended.is_some() {
            let _ = reading.join();
        }
        panic!("observer not running (exit {ended:?}):\n{}", running.facts);
    }

    /// Every line printed within `span`.
    fn lines_within(&self, span: Duration) -> Vec<String> {
        let end = Instant::now() + span;
        let mut out = Vec::new();
        while let Some(left) = end.checked_duration_since(Instant::now()) {
            match self.lines.recv_timeout(left) {
                Ok(line) => out.push(line),
                Err(_) => break,
            }
        }
        out
    }
}

/// Stopped in order when dropped, on every path: the `stop` verb of its own
/// instance (it waits for the end), then at most 30 s for the exit. Only an
/// Observer still running then is killed, and that is named on stderr: a kill
/// during a spawn is how a collector child could be left behind.
impl Drop for Running {
    fn drop(&mut self) {
        if std::thread::panicking() {
            let errors = self.errors.lock().map(|errors| errors.clone());
            eprintln!("the Observer's stderr:\n{}", errors.unwrap_or_default());
        }
        if !matches!(self.child.try_wait(), Ok(Some(_))) {
            let stopped = observer(&[
                "stop",
                "--config",
                self.config.to_str().unwrap_or_default(),
                "--instance",
                &self.instance,
            ]);
            if self.exit_within(Duration::from_secs(30)).is_none() {
                eprintln!(
                    "Running::drop: FALLBACK KILL of {} (pid {}): still running after `stop` (exit {:?})",
                    self.instance,
                    self.child.id(),
                    stopped.status.code()
                );
                let _ = self.child.kill();
            }
        }
        let _ = self.child.wait();
    }
}

/// The real binary on a real state directory: `run` creates the directory and
/// shows the state summary; a second `run` or `rebuild-state` is refused with
/// exit 3 while the first lives; a corrupt `current.json` starts AUTO_PAUSED and
/// stays untouched; `rebuild-state` clears the pause for the next start.
#[test]
fn run_shows_and_guards_the_state_and_rebuild_state_clears_a_pause() {
    let root = tempfile::tempdir().expect("temp dir");
    let state_dir = root.path().join("state");
    let config = root.path().join("observer.local.json");
    let document = serde_json::json!({
        "roots": { "production": null, "lane_1": null, "lane_2": null },
        "instances": { "lane-1": {
            "port": free_port(), "state_dir": state_dir,
            "launcher_root": sleeping_launcher(root.path()), "scratch_dir": root.path().join("collector")
        } }
    });
    std::fs::write(&config, document.to_string()).unwrap();
    let args = |verb: &'static str| -> [String; 5] {
        [
            verb.into(),
            "--config".into(),
            config.to_str().unwrap().into(),
            "--instance".into(),
            "lane-1".into(),
        ]
    };
    let invoke = |verb: &'static str| {
        let args = args(verb);
        observer(&args.iter().map(String::as_str).collect::<Vec<_>>())
    };

    let first = Running::start(&config);
    assert!(
        first.facts.contains("current  generation 0, 0 subject(s)"),
        "{}",
        first.facts
    );
    assert!(first.facts.contains("pause    none"), "{}", first.facts);
    assert!(state_dir.is_dir(), "state_dir created at start");
    for verb in ["run", "rebuild-state"] {
        let refused = invoke(verb);
        assert_eq!(refused.status.code(), Some(3), "{verb}");
        assert!(
            String::from_utf8_lossy(&refused.stderr).contains("another live Observer"),
            "{verb}"
        );
    }
    drop(first);

    let corrupt = b"{\"schema_version\": 1, \"generation\": ";
    std::fs::write(state_dir.join("current.json"), corrupt).unwrap();
    let paused = Running::start(&config);
    assert!(
        paused.facts.contains("current  not loaded"),
        "{}",
        paused.facts
    );
    assert!(
        paused.facts.contains("pause    AUTO_PAUSED CORRUPT_STATE"),
        "{}",
        paused.facts
    );
    drop(paused);
    assert_eq!(
        std::fs::read(state_dir.join("current.json")).unwrap(),
        corrupt
    );

    let rebuilt = invoke("rebuild-state");
    assert_eq!(rebuilt.status.code(), Some(0));
    let stdout = String::from_utf8_lossy(&rebuilt.stdout);
    assert!(stdout.contains("generation 1 written"), "{stdout}");
    assert!(
        stdout.contains("cleared AUTO_PAUSED CORRUPT_STATE"),
        "{stdout}"
    );
    let resumed = Running::start(&config);
    assert!(
        resumed
            .facts
            .contains("current  generation 1, 0 subject(s)"),
        "{}",
        resumed.facts
    );
    assert!(resumed.facts.contains("pause    none"), "{}", resumed.facts);
    drop(resumed);
}

/// The real binary watching a scratch lane root, its initial collection held
/// running by a sleeping stand-in launcher: churn (bytecode, caches, sources)
/// prints and writes nothing; a changed lock prints the hint and records the
/// subject dirty/STALE once; a second change of the same subject writes
/// nothing new.
#[test]
fn run_records_a_hint_once_and_ignores_churn() {
    let scratch = tempfile::tempdir().expect("temp dir");
    let lane = scratch.path().join("lane");
    let state_dir = scratch.path().join("state");
    for (path, text) in [
        ("uv.lock", "version = 1\n"),
        ("pyproject.toml", "[project]\n"),
    ] {
        std::fs::create_dir_all(&lane).unwrap();
        std::fs::write(lane.join(path), text).unwrap();
    }
    let config = scratch.path().join("observer.local.json");
    let document = serde_json::json!({
        "roots": { "production": null, "lane_1": lane, "lane_2": null },
        "instances": { "lane-1": {
            "port": free_port(), "state_dir": state_dir,
            "launcher_root": sleeping_launcher(scratch.path()), "scratch_dir": scratch.path().join("collector")
        } }
    });
    std::fs::write(&config, document.to_string()).unwrap();
    let running = Running::start(&config);
    assert!(running.facts.contains("  watch    "), "{}", running.facts);
    let started = running.lines_within(Duration::from_secs(8)).join("\n");
    assert!(started.contains("collect  lane_1 started"), "{started}");
    let read = || -> serde_json::Value {
        serde_json::from_slice(&std::fs::read(state_dir.join("current.json")).unwrap()).unwrap()
    };
    let generation = read()["generation"].clone();

    std::fs::create_dir_all(lane.join("__pycache__")).unwrap();
    std::fs::write(lane.join("__pycache__").join("x.cpython-314.pyc"), "x").unwrap();
    std::fs::create_dir_all(lane.join(".pytest_cache")).unwrap();
    std::fs::write(lane.join("conftest.py"), "x").unwrap();
    let churn = running.lines_within(Duration::from_secs(4));
    assert!(churn.is_empty(), "{churn:?}");
    assert_eq!(read()["generation"], generation, "nothing written");

    std::fs::write(lane.join("uv.lock"), "version = 2\n").unwrap();
    let lines = running.lines_within(Duration::from_secs(5)).join("\n");
    for needle in [
        "hint     uv-world-root@lane_1 changed: uv.lock",
        "uv-world-root@lane_1 recorded dirty/STALE (CHANGE_HINT)",
        "uv-world-root@lane_1 queued (CHANGE_HINT)",
    ] {
        assert!(lines.contains(needle), "{needle}: {lines}");
    }
    let current = read();
    let hinted = current["generation"].clone();
    assert_ne!(hinted, generation);
    let subject = current["subjects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|s| s["guard"] == "uv-world-root")
        .unwrap();
    assert_eq!(
        (
            &subject["dirty"],
            &subject["activity"],
            &subject["stale_reason"]["code"]
        ),
        (
            &serde_json::json!(true),
            &serde_json::json!("RUNNING"),
            &serde_json::json!("CHANGE_HINT")
        )
    );

    std::fs::write(lane.join("uv.lock"), "version = 3\n").unwrap();
    running.lines_within(Duration::from_secs(4));
    assert_eq!(read()["generation"], hinted, "persisted once");
}

/// `set-schedule` writes one entry; an environment that is no scope
/// (`development`), a root that is not configured, an unknown guard or
/// cadence exit 2 and write nothing; so does the database guard: for any
/// environment but the instance's own (its launcher root), and for the own one
/// while database schedules are not enabled; while a live Observer holds the state
/// directory it exits 3.
#[test]
fn set_schedule_writes_one_entry_and_refuses_what_is_no_scope() {
    let scratch = tempfile::tempdir().expect("temp dir");
    let lane = scratch.path().join("lane");
    std::fs::create_dir_all(&lane).unwrap();
    let state_dir = scratch.path().join("state");
    let config = scratch.path().join("observer.local.json");
    let document = serde_json::json!({
        "roots": { "production": null, "lane_1": lane, "lane_2": null },
        "instances": { "lane-1": {
            "port": free_port(), "state_dir": state_dir,
            "launcher_root": sleeping_launcher(scratch.path()), "scratch_dir": scratch.path().join("collector")
        } }
    });
    std::fs::write(&config, document.to_string()).unwrap();
    let set = |guard: &str, environment: &str, cadence: &str| {
        observer(&[
            "set-schedule",
            "--config",
            config.to_str().unwrap(),
            "--instance",
            "lane-1",
            "--guard",
            guard,
            "--environment",
            environment,
            "--cadence",
            cadence,
        ])
    };
    for (guard, environment, cadence, reason) in [
        (
            "uv-world-root",
            "development",
            "Daily",
            "Development is no scope",
        ),
        ("uv-world-root", "lane_2", "Daily", "roots.lane_2 is null"),
        ("pip-world", "lane_1", "Daily", "is not one of"),
        (
            "uv-world-root",
            "lane_1",
            "Hourly",
            "is not No, Daily, Weekly or Monthly",
        ),
        (
            "database",
            "lane_1",
            "Daily",
            "only this instance's own environment (none)",
        ),
    ] {
        let refused = set(guard, environment, cadence);
        assert_eq!(
            refused.status.code(),
            Some(2),
            "{environment} {guard} {cadence}"
        );
        assert!(
            String::from_utf8_lossy(&refused.stderr).contains(reason),
            "{reason}"
        );
    }
    assert!(!state_dir.join("schedule.json").exists());

    let written = set("uv-world-root", "lane_1", "Weekly");
    assert_eq!(written.status.code(), Some(0));
    assert!(
        String::from_utf8_lossy(&written.stdout).contains("uv-world-root@lane_1: Weekly, next due")
    );
    let schedule: serde_json::Value =
        serde_json::from_slice(&std::fs::read(state_dir.join("schedule.json")).unwrap()).unwrap();
    let entry = &schedule["entries"][0];
    assert_eq!(
        (
            &entry["guard_id"],
            &entry["physical_environment_id"],
            &entry["cadence"],
            &entry["catchup"]
        ),
        (
            &serde_json::json!("uv-world-root"),
            &serde_json::json!("lane_1"),
            &serde_json::json!("Weekly"),
            &serde_json::json!(true)
        )
    );
    assert!(entry["last_due"].is_string(), "first due at the next slot");

    let running = Running::start(&config);
    let locked = set("uv-world-root", "lane_1", "Daily");
    assert_eq!(locked.status.code(), Some(3));
    drop(running);

    // An instance that runs from its lane: the database guard names only it.
    let other = scratch.path().join("other-lane");
    std::fs::create_dir_all(&other).unwrap();
    let own_state = scratch.path().join("own-state");
    let own_config = scratch.path().join("observer.own.json");
    let document = serde_json::json!({
        "roots": { "production": null, "lane_1": lane, "lane_2": other },
        "instances": { "lane-1": {
            "port": free_port(), "state_dir": own_state,
            "launcher_root": lane, "scratch_dir": scratch.path().join("collector-own")
        } }
    });
    std::fs::write(&own_config, document.to_string()).unwrap();
    let refused = observer(&[
        "set-schedule",
        "--config",
        own_config.to_str().unwrap(),
        "--instance",
        "lane-1",
        "--guard",
        "database",
        "--environment",
        "lane_2",
        "--cadence",
        "Daily",
    ]);
    assert_eq!(refused.status.code(), Some(2), "lane_2");
    assert!(
        String::from_utf8_lossy(&refused.stderr)
            .contains("only this instance's own environment (lane_1); --environment lane_2"),
        "{refused:?}"
    );
    assert!(!own_state.join("schedule.json").exists(), "nothing written");

    // The own environment: the entry goes to schedule_database.json only.
    let written = observer(&[
        "set-schedule",
        "--config",
        own_config.to_str().unwrap(),
        "--instance",
        "lane-1",
        "--guard",
        "database",
        "--environment",
        "lane_1",
        "--cadence",
        "Daily",
    ]);
    assert_eq!(written.status.code(), Some(0), "{written:?}");
    assert!(String::from_utf8_lossy(&written.stdout).contains("database@lane_1: Daily, next due"));
    assert!(
        !own_state.join("schedule.json").exists(),
        "schedule.json never takes it"
    );
    let file: serde_json::Value =
        serde_json::from_slice(&std::fs::read(own_state.join("schedule_database.json")).unwrap())
            .unwrap();
    assert_eq!(file["entries"][0]["guard_id"], "database");
    assert_eq!(file["entries"][0]["physical_environment_id"], "lane_1");
    assert_eq!(file["entries"][0]["cadence"], "Daily");
}

/// [`launcher`] with a stand-in Reporter that sleeps: a collection it starts
/// stays running.
fn sleeping_launcher(base: &Path) -> std::path::PathBuf {
    launcher(
        base,
        "import time\nif __name__ == \"__main__\":\n    time.sleep(600)\n",
    )
}

/// A stand-in Reporter that fails after 2 s: every collection ends (failed),
/// so the instance becomes idle again.
fn failing_launcher(base: &Path) -> std::path::PathBuf {
    launcher(
        base,
        "import sys, time\nif __name__ == \"__main__\":\n    time.sleep(2)\n    sys.exit(1)\n",
    )
}

/// A launcher root with a real interpreter (a copy of the lane's venv
/// redirector) and the stand-in Reporter module `report`.
fn launcher(base: &Path, report: &str) -> std::path::PathBuf {
    let root = base.join("launcher");
    let lane = Path::new(env!("CARGO_MANIFEST_DIR")).join(r"..\..\..");
    std::fs::create_dir_all(root.join(r".venv\Scripts")).unwrap();
    std::fs::copy(
        lane.join(r".venv\pyvenv.cfg"),
        root.join(r".venv\pyvenv.cfg"),
    )
    .unwrap();
    std::fs::copy(
        lane.join(r".venv\Scripts\python.exe"),
        root.join(r".venv\Scripts\python.exe"),
    )
    .unwrap();
    let reporter = root.join(r"os_organism\Epoptis\dependency_reporting");
    std::fs::create_dir_all(&reporter).unwrap();
    for package in [
        r"os_organism",
        r"os_organism\Epoptis",
        r"os_organism\Epoptis\dependency_reporting",
    ] {
        std::fs::write(root.join(package).join("__init__.py"), "").unwrap();
    }
    std::fs::write(reporter.join("report.py"), report).unwrap();
    // A just-created .venv reads as an installation in progress (the
    // mutation probe); date it an hour back.
    {
        use std::os::windows::fs::OpenOptionsExt as _;
        let venv = std::fs::OpenOptions::new()
            .write(true)
            .custom_flags(0x0200_0000) // FILE_FLAG_BACKUP_SEMANTICS: open a directory
            .open(root.join(".venv"))
            .unwrap();
        venv.set_modified(std::time::SystemTime::now() - Duration::from_secs(3_600))
            .unwrap();
    }
    root
}

/// A loopback port for the caller alone, whose paired Os port (port - 820) is
/// valid. It is not bound yet, so two things keep it free: it lies below the
/// range Windows takes the ports of connections from, and its UDP twin stays
/// bound until this process ends, which tells every other caller, in this
/// process or beside it, that it is taken.
fn free_port() -> u16 {
    const PORTS: std::ops::Range<u32> = 30_000..48_000;
    static NEXT: std::sync::OnceLock<std::sync::atomic::AtomicU32> = std::sync::OnceLock::new();
    let next = NEXT.get_or_init(|| (std::process::id().wrapping_mul(97)).into());
    for _ in PORTS {
        let turn = next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let port = (PORTS.start + turn % (PORTS.end - PORTS.start)) as u16;
        if let Ok(claim) = std::net::UdpSocket::bind(("127.0.0.1", port))
            && std::net::TcpListener::bind(("127.0.0.1", port)).is_ok()
        {
            std::mem::forget(claim);
            return port;
        }
    }
    panic!("no free loopback port");
}

/// One GET on a fresh connection: (status, body as JSON or null).
fn get(port: u16, target: &str) -> (u16, serde_json::Value) {
    use std::io::Read as _;
    let mut stream = std::net::TcpStream::connect(("127.0.0.1", port)).unwrap();
    stream
        .set_read_timeout(Some(Duration::from_secs(10)))
        .unwrap();
    write!(
        stream,
        "GET {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    )
    .unwrap();
    let mut raw = String::new();
    stream.read_to_string(&mut raw).unwrap();
    let (head, body) = raw.split_once("\r\n\r\n").unwrap_or((&raw, ""));
    let status = head
        .split(' ')
        .nth(1)
        .and_then(|s| s.parse().ok())
        .unwrap_or(0);
    (
        status,
        serde_json::from_str(body).unwrap_or(serde_json::Value::Null),
    )
}

/// A configuration with the given instances (id, port), each with its own
/// state and scratch directory under `base`; `lane` is roots.lane_1.
fn instances_config(
    base: &Path,
    instances: &[(&str, u16)],
    lane: Option<&Path>,
) -> std::path::PathBuf {
    let launcher = sleeping_launcher(base);
    config_with(base, instances, lane, None, &launcher)
}

/// As `instances_config`, with both lane roots and the given launcher root.
fn config_with(
    base: &Path,
    instances: &[(&str, u16)],
    lane_1: Option<&Path>,
    lane_2: Option<&Path>,
    launcher: &Path,
) -> std::path::PathBuf {
    let mut declared = serde_json::Map::new();
    for (id, port) in instances {
        declared.insert(
            (*id).to_string(),
            serde_json::json!({
                "port": port,
                "state_dir": base.join(format!("state-{id}")),
                "launcher_root": launcher,
                "scratch_dir": base.join(format!("collector-{id}")),
            }),
        );
    }
    let document = serde_json::json!({
        "roots": { "production": null, "lane_1": lane_1, "lane_2": lane_2 },
        "instances": declared,
    });
    let config = base.join("observer.local.json");
    std::fs::write(&config, document.to_string()).unwrap();
    config
}

fn stop(config: &Path, instance: &str) -> Output {
    observer(&[
        "stop",
        "--config",
        config.to_str().unwrap(),
        "--instance",
        instance,
    ])
}

impl Running {
    /// The exit code once the process ended within `within`.
    fn exit_within(&mut self, within: Duration) -> Option<i32> {
        let end = Instant::now() + within;
        while Instant::now() < end {
            if let Ok(Some(status)) = self.child.try_wait() {
                return status.code();
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        None
    }
}

/// A lane root with the two defining files of the root world.
fn lane_root(base: &Path) -> std::path::PathBuf {
    let lane = base.join("lane");
    std::fs::create_dir_all(&lane).unwrap();
    std::fs::write(lane.join("uv.lock"), "version = 1\n").unwrap();
    std::fs::write(lane.join("pyproject.toml"), "[project]\n").unwrap();
    lane
}

/// The reporter pid of the first `collect  lane_1 started` line.
fn reporter_pid(lines: &str) -> u32 {
    lines
        .split("collect  lane_1 started: reporter pid ")
        .nth(1)
        .and_then(|rest| rest.split(',').next())
        .and_then(|pid| pid.trim().parse().ok())
        .unwrap_or_else(|| panic!("no started line: {lines}"))
}

/// `stop` ends exactly the named instance through the orderly shutdown; the
/// other instance keeps running and answering; a second `run` of a running
/// instance is still refused by the lock; a stopped or never-started instance
/// is "not running" (exit 4) and `stop` creates no event.
#[test]
fn stop_ends_its_own_instance_and_nothing_else() {
    let base = tempfile::tempdir().unwrap();
    let (one, two) = (free_port(), free_port());
    let config = instances_config(
        base.path(),
        &[("lane-1", one), ("lane-2", two), ("lane-3", free_port())],
        None,
    );
    let mut first = Running::start_as(&config, "lane-1");
    let mut second = Running::start_as(&config, "lane-2");
    for fact in [
        format!("listen   http://127.0.0.1:{one} "),
        format!("origin   http://127.0.0.1:{} ", one - 820),
        "stop     Local\\epoptis-observer-stop-".to_string(),
    ] {
        assert!(first.facts.contains(&fact), "{fact}: {}", first.facts);
    }
    let pipe_of = |facts: &str| -> String {
        facts
            .lines()
            .find_map(|l| l.split("  control  ").nth(1))
            .and_then(|rest| rest.split(' ').next())
            .unwrap_or_else(|| panic!("no control fact: {facts}"))
            .to_string()
    };
    let (pipe_one, pipe_two) = (pipe_of(&first.facts), pipe_of(&second.facts));
    assert!(pipe_one.starts_with(r"\\.\pipe\epoptis-observer-control-"));
    assert_ne!(pipe_one, pipe_two, "two instances, two pipes");
    let (_, health) = get(one, "/health");
    assert_eq!(health["control"], pipe_one.as_str());

    let again = observer(&[
        "run",
        "--config",
        config.to_str().unwrap(),
        "--instance",
        "lane-1",
    ]);
    assert_eq!(
        again.status.code(),
        Some(3),
        "double start refused by the lock"
    );

    let stopped = stop(&config, "lane-1");
    assert_eq!(
        stopped.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&stopped.stderr)
    );
    assert_eq!(first.exit_within(Duration::from_secs(5)), Some(0));
    let tail = first.lines_within(Duration::from_millis(500)).join("\n");
    assert!(tail.contains("listen   closed"), "{tail}");
    assert!(tail.contains("control  closed"), "{tail}");
    assert!(tail.contains("epoptis-observer shutdown (stop)"), "{tail}");
    assert_eq!(
        control_verb(&config, "lane-1", &["--action", "status"])
            .status
            .code(),
        Some(4),
        "the pipe is gone with the instance"
    );
    assert_eq!(
        control_verb(&config, "lane-2", &["--action", "status"])
            .status
            .code(),
        Some(0)
    );

    assert_eq!(
        second.exit_within(Duration::from_millis(500)),
        None,
        "lane-2 untouched"
    );
    let (status, health) = get(two, "/health");
    assert_eq!(
        (status, &health["instance"]),
        (200, &serde_json::json!("lane-2"))
    );

    std::fs::create_dir_all(base.path().join("state-lane-3")).unwrap();
    for instance in ["lane-1", "lane-3"] {
        let refused = stop(&config, instance);
        assert_eq!(refused.status.code(), Some(4), "{instance}");
        assert!(
            String::from_utf8_lossy(&refused.stderr).contains("not running"),
            "{instance}"
        );
        let name =
            epoptis_observer::stop::event_name(&base.path().join(format!("state-{instance}")))
                .unwrap();
        let wide: Vec<u16> = name.encode_utf16().chain(std::iter::once(0)).collect();
        // SAFETY: a NUL-terminated name that outlives the call.
        let handle = unsafe {
            windows_sys::Win32::System::Threading::OpenEventW(
                windows_sys::Win32::System::Threading::EVENT_MODIFY_STATE,
                0,
                wide.as_ptr(),
            )
        };
        assert!(handle.is_null(), "{instance}: stop left no event behind");
    }
    drop(second);
}

/// A collection held running by the sleeping stand-in Reporter: `stop` runs
/// the orderly shutdown, which ends the Reporter's tree and records the
/// attempt interrupted.
#[test]
fn stop_during_a_collection_ends_its_descendants() {
    let base = tempfile::tempdir().unwrap();
    let lane = lane_root(base.path());
    let config = instances_config(base.path(), &[("lane-1", free_port())], Some(&lane));
    let mut running = Running::start(&config);
    let started = running.lines_within(Duration::from_secs(8)).join("\n");
    let reporter = reporter_pid(&started);
    std::thread::sleep(Duration::from_secs(1));
    let tree = descendants_of(reporter);
    assert!(
        tree.len() >= 2,
        "the redirector and its interpreter: {tree:?}"
    );

    let stopped = stop(&config, "lane-1");
    assert_eq!(
        stopped.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&stopped.stderr)
    );
    assert_eq!(running.exit_within(Duration::from_secs(5)), Some(0));
    let tail = running.lines_within(Duration::from_millis(500)).join("\n");
    assert!(tail.contains("ended by shutdown"), "{tail}");
    assert!(tail.contains("epoptis-observer shutdown (stop)"), "{tail}");
    let alive: Vec<u32> = tree.iter().copied().filter(|pid| is_alive(*pid)).collect();
    assert_eq!(alive, Vec::<u32>::new(), "the Reporter's tree ended");
    let current: serde_json::Value = serde_json::from_slice(
        &std::fs::read(base.path().join("state-lane-1").join("current.json")).unwrap(),
    )
    .unwrap();
    let subject = current["subjects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|s| s["guard"] == "uv-world-root")
        .unwrap();
    assert_eq!(
        (
            &current["last_attempt"]["outcome"],
            &subject["activity"],
            &subject["error"]["code"]
        ),
        (
            &serde_json::json!("FAILED"),
            &serde_json::json!("FAILED"),
            &serde_json::json!("ATTEMPT_INTERRUPTED")
        ),
        "nothing left RUNNING"
    );
}

/// A burst of reads during a running collection queues, starts and writes
/// nothing.
#[test]
fn a_burst_of_reads_queues_no_collection() {
    let base = tempfile::tempdir().unwrap();
    let lane = lane_root(base.path());
    let port = free_port();
    let config = instances_config(base.path(), &[("lane-1", port)], Some(&lane));
    let running = Running::start(&config);
    let started = running.lines_within(Duration::from_secs(8)).join("\n");
    assert!(started.contains("collect  lane_1 started"), "{started}");
    let state = base.path().join("state-lane-1").join("current.json");
    let before = std::fs::read(&state).unwrap();
    let (_, batch) = get(port, "/batch");
    assert_eq!(batch["active"], true);
    for round in 0..100 {
        for target in [
            "/health",
            "/current",
            "/batch",
            "/current?guard=uv-world-root",
        ] {
            assert_eq!(get(port, target).0, 200, "{round} {target}");
        }
    }
    let lines = running.lines_within(Duration::from_secs(2));
    assert!(lines.is_empty(), "{lines:?}");
    assert_eq!(std::fs::read(&state).unwrap(), before, "nothing written");
    let (_, after) = get(port, "/batch");
    assert_eq!(
        (&after["active"], &after["queued"], &after["generation"]),
        (
            &serde_json::json!(true),
            &serde_json::json!([]),
            &batch["generation"]
        )
    );
}

/// A port held by another socket refuses the start, naming the port.
#[test]
fn a_port_in_use_refuses_the_start() {
    let base = tempfile::tempdir().unwrap();
    let holder = std::net::TcpListener::bind(("127.0.0.1", free_port())).unwrap();
    let port = holder.local_addr().unwrap().port();
    let config = instances_config(base.path(), &[("lane-1", port)], None);
    let output = observer(&[
        "run",
        "--config",
        config.to_str().unwrap(),
        "--instance",
        "lane-1",
    ]);
    assert_eq!(output.status.code(), Some(1));
    let stderr = String::from_utf8_lossy(&output.stderr);
    assert!(
        stderr.contains(&format!("start refused: cannot listen on 127.0.0.1:{port}")),
        "{stderr}"
    );
    assert!(!String::from_utf8_lossy(&output.stdout).contains(" running; "));
}

const CTRL_C_ENV: &str = "EPOPTIS_OBSERVER_TEST_CTRL_C_CONFIG";

#[link(name = "kernel32")]
unsafe extern "system" {
    fn SetConsoleCtrlHandler(handler: *const core::ffi::c_void, add: i32) -> i32;
    fn GenerateConsoleCtrlEvent(event: u32, group: u32) -> i32;
}

/// Started on a console of its own (no window) by the Ctrl+C test: it ignores
/// Ctrl+C itself, so the Observer it starts inherits the ignore flag; then it
/// raises Ctrl+C on that console and reports how the Observer ended.
#[test]
#[ignore = "the console owner of the Ctrl+C test; started only by it"]
fn ctrl_c_child() {
    let Ok(config) = std::env::var(CTRL_C_ENV) else {
        return;
    };
    // SAFETY: a null handler with add = 1 sets this process's ignore flag.
    unsafe { SetConsoleCtrlHandler(std::ptr::null(), 1) };
    let mut running = Running::start(Path::new(&config));
    // SAFETY: CTRL_C_EVENT (0) to every process on this (private) console.
    let raised = unsafe { GenerateConsoleCtrlEvent(0, 0) };
    println!("CHILD RAISED {raised}");
    match running.exit_within(Duration::from_secs(15)) {
        Some(code) => println!("CHILD EXIT {code}"),
        None => println!("CHILD TIMEOUT"),
    }
    for line in running.lines_within(Duration::from_millis(500)) {
        println!("CHILD LINE {line}");
    }
}

/// An Observer started with the ignore-Ctrl+C flag inherited (a new process
/// group, Git Bash) still stops on Ctrl+C.
#[test]
fn ctrl_c_stops_the_run_even_after_an_inherited_ignore_flag() {
    use std::os::windows::process::CommandExt as _;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let base = tempfile::tempdir().unwrap();
    let config = instances_config(base.path(), &[("lane-1", free_port())], None);
    let output = Command::new(std::env::current_exe().unwrap())
        .args([
            "ctrl_c_child",
            "--exact",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env(CTRL_C_ENV, &config)
        .creation_flags(CREATE_NO_WINDOW)
        .stdin(Stdio::null())
        .output()
        .unwrap();
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(stdout.contains("CHILD RAISED 1"), "{stdout}");
    assert!(stdout.contains("CHILD EXIT 0"), "{stdout}");
    assert!(
        stdout.contains("epoptis-observer shutdown (ctrl_c)"),
        "{stdout}"
    );
}

/// Every live descendant of `root`, `root` included.
fn descendants_of(root: u32) -> Vec<u32> {
    let Ok(mut system) = sysinfo::System::new() else {
        return vec![root];
    };
    system.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    let mut tree = vec![root];
    loop {
        let before = tree.len();
        for (pid, process) in system.processes() {
            if let Some(parent) = process.parent()
                && tree.contains(&parent.as_u32())
                && !tree.contains(&pid.as_u32())
            {
                tree.push(pid.as_u32());
            }
        }
        if tree.len() == before {
            return tree;
        }
    }
}

fn is_alive(pid: u32) -> bool {
    let Ok(mut system) = sysinfo::System::new() else {
        return false;
    };
    system.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    system.process(sysinfo::Pid::from_u32(pid)).is_some()
}

/// One control request on the instance's pipe (library client).
fn ask(state_dir: &Path, request: serde_json::Value) -> serde_json::Value {
    let pipe = epoptis_observer::control::pipe_name(state_dir).unwrap();
    epoptis_observer::control::send(&pipe, &request, Duration::from_secs(5)).unwrap()
}

fn start_id_of(state_dir: &Path) -> String {
    ask(
        state_dir,
        serde_json::json!({"action_id": "status-0", "action": "status"}),
    )["start_id"]
        .as_str()
        .unwrap()
        .to_string()
}

fn control_verb(config: &Path, instance: &str, rest: &[&str]) -> Output {
    let mut args = vec![
        "control",
        "--config",
        config.to_str().unwrap(),
        "--instance",
        instance,
    ];
    args.extend_from_slice(rest);
    observer(&args)
}

/// Both lane roots, each with the defining files of its root world.
fn two_lanes(base: &Path) -> (std::path::PathBuf, std::path::PathBuf) {
    let one = lane_root(base);
    let two = base.join("lane2");
    std::fs::create_dir_all(&two).unwrap();
    std::fs::write(two.join("uv.lock"), "version = 1\n").unwrap();
    std::fs::write(two.join("pyproject.toml"), "[project]\n").unwrap();
    (one, two)
}

impl Running {
    /// Lines until every needle appeared (or `within` passed), joined.
    fn lines_until(&self, needles: &[&str], within: Duration) -> String {
        let end = Instant::now() + within;
        let mut seen = String::new();
        while let Some(left) = end.checked_duration_since(Instant::now()) {
            if needles.iter().all(|n| seen.contains(n)) {
                break;
            }
            match self.lines.recv_timeout(left) {
                Ok(line) => {
                    seen.push_str(&line);
                    seen.push('\n');
                }
                Err(_) => break,
            }
        }
        seen
    }
}

/// Scans over the pipe: every target of the scope queued (all = every
/// configured root, development = both lanes) or nothing; BUSY while any batch is active or queued; a repeated
/// action id answers the first answer again; refusals name their reason; the
/// verb's exit codes follow the outcome.
#[test]
fn control_scans_follow_the_scope_and_busy_rules() {
    let base = tempfile::tempdir().unwrap();
    let (one, two) = two_lanes(base.path());
    let launcher = failing_launcher(base.path());
    let config = config_with(
        base.path(),
        &[("lane-1", free_port())],
        Some(&one),
        Some(&two),
        &launcher,
    );
    let state = base.path().join("state-lane-1");
    let running = Running::start(&config);
    let initial = running.lines_until(
        &["collect  lane_1 failed", "collect  lane_2 failed"],
        Duration::from_secs(60),
    );
    assert!(initial.contains("collect  lane_2 failed"), "{initial}");
    std::thread::sleep(Duration::from_secs(1));
    let sid = start_id_of(&state);
    let scan = |id: &str, scope: &str, mode: &str| {
        serde_json::json!({"action_id": id, "start_id": sid, "action": "request_scan",
                           "scope": scope, "mode": mode})
    };
    // (case, request, outcome, reason)
    let table: Vec<(&str, serde_json::Value, &str, serde_json::Value)> = vec![
        (
            "status",
            serde_json::json!({"action_id": "s1", "action": "status"}),
            "OK",
            serde_json::Value::Null,
        ),
        (
            "unknown scope",
            scan("r1", "staging", "normal"),
            "REFUSED",
            serde_json::json!("INVALID_VALUE"),
        ),
        (
            "scope without a configured root",
            scan("r2", "production", "normal"),
            "REFUSED",
            serde_json::json!("NOT_CONFIGURED"),
        ),
        (
            "unknown key",
            serde_json::json!({"action_id": "r3", "start_id": sid, "action": "request_scan",
                               "scope": "lane_1", "mode": "normal", "force": true}),
            "REFUSED",
            serde_json::json!("UNKNOWN_FIELD"),
        ),
        (
            "wrong start_id",
            serde_json::json!({"action_id": "r4", "start_id": "1-1", "action": "request_scan",
                               "scope": "lane_1", "mode": "normal"}),
            "REFUSED",
            serde_json::json!("WRONG_INSTANCE"),
        ),
        (
            "recovery while not paused",
            scan("r5", "lane_1", "recovery"),
            "REFUSED",
            serde_json::json!("NOT_PAUSED"),
        ),
        (
            "all while idle",
            scan("d1", "all", "normal"),
            "QUEUED",
            serde_json::Value::Null,
        ),
        (
            "another scan while queued",
            scan("d2", "lane_1", "normal"),
            "BUSY",
            serde_json::json!("BATCH_ACTIVE"),
        ),
        (
            "development while queued",
            scan("d3", "development", "normal"),
            "BUSY",
            serde_json::json!("BATCH_ACTIVE"),
        ),
    ];
    let mut first_d1 = serde_json::Value::Null;
    for (case, request, outcome, reason) in table {
        let answer = ask(&state, request);
        assert_eq!(
            (&answer["outcome"], &answer["reason"]),
            (&serde_json::json!(outcome), &reason),
            "{case}: {answer}"
        );
        assert_eq!(answer["start_id"], sid, "{case}");
        assert_eq!(answer["instance"], "lane-1", "{case}");
        if case == "all while idle" {
            assert_eq!(
                answer["targets"],
                serde_json::json!([{"target": "lane_1"}, {"target": "lane_2"}])
            );
            first_d1 = answer;
        }
    }
    let again = ask(&state, scan("d1", "all", "normal"));
    assert_eq!(
        again, first_d1,
        "a repeated action id answers the first answer"
    );
    for (args, code) in [
        (&["--action", "status"][..], 0),
        (&["--action", "request_scan", "--scope", "lane_2"][..], 6),
        (&["--action", "request_scan", "--scope", "all"][..], 6),
        (&["--action", "request_scan", "--scope", "staging"][..], 7),
    ] {
        let output = control_verb(&config, "lane-1", args);
        assert_eq!(output.status.code(), Some(code), "{args:?}: {output:?}");
        let printed: serde_json::Value =
            serde_json::from_slice(output.stdout.trim_ascii()).unwrap();
        assert_eq!(printed["instance"], "lane-1");
    }
    let ran = running.lines_until(
        &[
            "collect  lane_1 started",
            "collect  lane_2 started",
            "control  d2 request_scan: BUSY BATCH_ACTIVE",
        ],
        Duration::from_secs(60),
    );
    for line in [
        "control  d2 request_scan: BUSY BATCH_ACTIVE",
        "control  d1 request_scan: QUEUED",
        "control  r2 request_scan: REFUSED NOT_CONFIGURED",
    ] {
        assert!(ran.contains(line), "wire spelling {line:?}: {ran}");
    }
    for target in ["lane_1", "lane_2"] {
        assert_eq!(
            ran.matches(&format!("collect  {target} started")).count(),
            1,
            "{target} collected once: {ran}"
        );
    }
}

/// `/schedule` once `until` holds for its entries (the run loop publishes
/// after every step), else its last answer.
fn schedule_until(
    port: u16,
    target: &str,
    until: impl Fn(&[serde_json::Value]) -> bool,
) -> Vec<serde_json::Value> {
    let end = Instant::now() + Duration::from_secs(10);
    loop {
        let (status, body) = get(port, target);
        assert_eq!(status, 200, "{target}: {body}");
        let entries = body["entries"].as_array().cloned().unwrap_or_default();
        if until(&entries) || Instant::now() > end {
            return entries;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Schedules over the pipe: one commit for every (guard, target) key of the
/// scope with the CLI semantics; development writes both lanes; an unknown
/// guard writes nothing. `/schedule` serves every configured (world,
/// environment) pair, defaults included, with its next due time; `/health`
/// names the configured roots.
#[test]
fn control_schedule_writes_every_key_of_the_scope() {
    let base = tempfile::tempdir().unwrap();
    let (one, two) = two_lanes(base.path());
    let launcher = sleeping_launcher(base.path());
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&one),
        Some(&two),
        &launcher,
    );
    let state = base.path().join("state-lane-1");
    let _running = Running::start(&config);
    let sid = start_id_of(&state);
    assert_eq!(
        get(port, "/health").1["roots"],
        serde_json::json!(["lane_1", "lane_2"])
    );
    let defaults = schedule_until(port, "/schedule", |e| !e.is_empty());
    let in_env = |entries: &[serde_json::Value], env: &str| -> Vec<serde_json::Value> {
        entries
            .iter()
            .filter(|e| e["physical_environment_id"] == env)
            .cloned()
            .collect()
    };
    assert!(!in_env(&defaults, "lane_1").is_empty(), "{defaults:?}");
    assert_eq!(
        in_env(&defaults, "lane_1").len(),
        in_env(&defaults, "lane_2").len()
    );
    for entry in &defaults {
        assert_eq!(
            (
                &entry["cadence"],
                &entry["next_due"],
                &entry["last_due"],
                &entry["catchup"]
            ),
            (
                &serde_json::json!("No"),
                &serde_json::Value::Null,
                &serde_json::Value::Null,
                &serde_json::json!(false)
            ),
            "an unset pair is the default: {entry}"
        );
    }
    let schedule = |id: &str, scope: &str, cadence: &str, guard: Option<&str>| {
        let mut request = serde_json::json!({"action_id": id, "start_id": sid,
            "action": "configure_schedule", "scope": scope, "cadence": cadence});
        if let Some(guard) = guard {
            request["guard"] = guard.into();
        }
        ask(&state, request)
    };
    let entries = || -> Vec<serde_json::Value> {
        let file: serde_json::Value =
            serde_json::from_slice(&std::fs::read(state.join("schedule.json")).unwrap()).unwrap();
        file["entries"].as_array().unwrap().clone()
    };

    let lane_1 = schedule("c1", "lane_1", "Daily", None);
    assert_eq!(lane_1["outcome"], "SCHEDULED", "{lane_1}");
    assert_eq!(lane_1["targets"][0]["target"], "lane_1");
    assert!(lane_1["targets"][0]["next_due"].is_string(), "{lane_1}");
    let served = schedule_until(port, "/schedule?physical_id=lane_1", |e| {
        e.iter().all(|entry| entry["cadence"] == "Daily")
    });
    assert_eq!(served.len(), in_env(&defaults, "lane_1").len());
    for entry in &served {
        assert_eq!(
            entry["next_due"], lane_1["targets"][0]["next_due"],
            "{entry}"
        );
        assert!(entry["last_due"].is_string(), "{entry}");
    }
    let lane_2 = schedule_until(port, "/schedule?physical_id=lane_2", |_| true);
    assert_eq!(lane_2, in_env(&defaults, "lane_2"), "lane_2 untouched");
    let root_world = schedule_until(port, "/schedule?guard=uv-world-root", |_| true);
    assert_eq!(root_world.len(), 2, "one per lane: {root_world:?}");
    let written = entries();
    assert!(!written.is_empty());
    for entry in &written {
        assert_eq!(
            (
                &entry["physical_environment_id"],
                &entry["cadence"],
                &entry["catchup"]
            ),
            (
                &serde_json::json!("lane_1"),
                &serde_json::json!("Daily"),
                &serde_json::json!(true)
            ),
            "{entry}"
        );
        assert!(entry["last_due"].is_string(), "{entry}");
    }

    let development = schedule("c2", "development", "Weekly", Some("uv-world-root"));
    assert_eq!(development["outcome"], "SCHEDULED", "{development}");
    assert_eq!(development["targets"].as_array().unwrap().len(), 2);
    let after = entries();
    for target in ["lane_1", "lane_2"] {
        let entry = after
            .iter()
            .find(|e| e["guard_id"] == "uv-world-root" && e["physical_environment_id"] == target)
            .unwrap_or_else(|| panic!("{target}: {after:?}"));
        assert_eq!(entry["cadence"], "Weekly", "{target}");
    }
    assert_eq!(after.len(), written.len() + 1, "one new key (lane_2)");

    let all = schedule("c4", "all", "Monthly", None);
    assert_eq!(all["outcome"], "SCHEDULED", "{all}");
    assert_eq!(
        all["targets"]
            .as_array()
            .unwrap()
            .iter()
            .map(|t| t["target"].clone())
            .collect::<Vec<_>>(),
        [serde_json::json!("lane_1"), serde_json::json!("lane_2")]
    );
    let everything = entries();
    assert_eq!(everything.len(), defaults.len(), "every key written once");
    assert!(
        everything.iter().all(|e| e["cadence"] == "Monthly"),
        "{everything:?}"
    );

    let bytes = std::fs::read(state.join("schedule.json")).unwrap();
    let unknown = schedule("c3", "lane_1", "Daily", Some("pip-world"));
    assert_eq!(
        (&unknown["outcome"], &unknown["reason"]),
        (
            &serde_json::json!("REFUSED"),
            &serde_json::json!("UNKNOWN_GUARD")
        )
    );
    assert_eq!(std::fs::read(state.join("schedule.json")).unwrap(), bytes);

    // The database guard over the pipe: this instance runs from no configured
    // root, so it has no own environment; nothing is written.
    let database = schedule("c5", "all", "Daily", Some("database"));
    assert_eq!(
        (&database["outcome"], &database["reason"]),
        (
            &serde_json::json!("REFUSED"),
            &serde_json::json!("NOT_CONFIGURED")
        ),
        "{database}"
    );
    assert_eq!(std::fs::read(state.join("schedule.json")).unwrap(), bytes);
}

/// A paused Observer refuses scans and schedules; only the recovery request
/// clears the pause, after which every configured target is collected once.
#[test]
fn control_recovery_is_the_only_way_out_of_a_pause() {
    let base = tempfile::tempdir().unwrap();
    let (one, two) = two_lanes(base.path());
    let launcher = failing_launcher(base.path());
    let config = config_with(
        base.path(),
        &[("lane-1", free_port())],
        Some(&one),
        Some(&two),
        &launcher,
    );
    let state = base.path().join("state-lane-1");
    std::fs::create_dir_all(&state).unwrap();
    let corrupt = b"{\"schema_version\": 3, \"generation\": ";
    std::fs::write(state.join("current.json"), corrupt).unwrap();
    let running = Running::start(&config);
    assert!(
        running.facts.contains("pause    AUTO_PAUSED CORRUPT_STATE"),
        "{}",
        running.facts
    );
    let sid = start_id_of(&state);
    let request = |id: &str, extra: serde_json::Value| {
        let mut request = serde_json::json!({"action_id": id, "start_id": sid, "scope": "lane_1"});
        for (k, v) in extra.as_object().unwrap() {
            request[k] = v.clone();
        }
        ask(&state, request)
    };
    for (case, extra) in [
        (
            "normal scan",
            serde_json::json!({"action": "request_scan", "mode": "normal"}),
        ),
        (
            "schedule",
            serde_json::json!({"action": "configure_schedule", "cadence": "Daily"}),
        ),
        (
            "normal scan of all",
            serde_json::json!({"action": "request_scan", "mode": "normal", "scope": "all"}),
        ),
        (
            "schedule of all",
            serde_json::json!({"action": "configure_schedule", "cadence": "Daily", "scope": "all"}),
        ),
    ] {
        let answer = request(&case.replace(' ', "-"), extra);
        assert_eq!(
            (&answer["outcome"], &answer["reason"]),
            (&serde_json::json!("REFUSED"), &serde_json::json!("PAUSED")),
            "{case}"
        );
    }
    assert_eq!(
        std::fs::read(state.join("current.json")).unwrap(),
        corrupt,
        "untouched"
    );

    let recovered = request(
        "recover",
        serde_json::json!({"action": "request_scan", "mode": "recovery"}),
    );
    assert_eq!(recovered["outcome"], "RECOVERED", "{recovered}");
    assert_eq!(
        recovered["targets"],
        serde_json::json!([{"target": "lane_1"}, {"target": "lane_2"}])
    );
    let ran = running.lines_until(
        &["collect  lane_1 failed", "collect  lane_2 failed"],
        Duration::from_secs(60),
    );
    assert!(ran.contains("control  recovery: generation"), "{ran}");
    for target in ["lane_1", "lane_2"] {
        assert_eq!(
            ran.matches(&format!("collect  {target} started")).count(),
            1,
            "{target}: {ran}"
        );
    }
    let current: serde_json::Value =
        serde_json::from_slice(&std::fs::read(state.join("current.json")).unwrap()).unwrap();
    assert_eq!(current["recovery"]["state"], "NORMAL");
    let again = request(
        "recover-2",
        serde_json::json!({"action": "request_scan", "mode": "recovery"}),
    );
    assert_eq!(again["reason"], "NOT_PAUSED");
}

// --- the database collector (BL-194 B1-4c) ---------------------------------

const DATABASE_FIXTURE: &str = include_str!("../src/collector/fixtures/database-result.json");

/// Python of the stand-in database collector: `probe()` records what the
/// child received, `document()` writes a valid result from the fixture, its
/// source root resolved as the real collector resolves its code root.
const DATABASE_PRELUDE: &str = r#"import json, os, subprocess, sys, time
from datetime import datetime, timezone
A = {}
for i in range(1, len(sys.argv) - 1):
    if sys.argv[i].startswith("--"):
        A[sys.argv[i]] = sys.argv[i + 1]
OUT = A["--output-dir"]
HERE = os.path.dirname(os.path.abspath(__file__))
def now():
    return datetime.now(timezone.utc).isoformat()
def probe(**extra):
    env = {k: v for k, v in os.environ.items() if k.upper().startswith(("GEPETTO_", "OS_ORGANISM_"))}
    json.dump({"env": env, "pid": os.getpid(), **extra}, open(os.path.join(OUT, "probe.json"), "w"))
def document():
    d = json.load(open(os.path.join(HERE, "fixture.json"), encoding="utf-8"))
    d["started_at"] = now()
    d["environment_id"] = d["binding"]["environment_id"] = A["--environment"]
    d["binding"]["source_root"] = os.path.realpath(os.path.dirname(os.environ["OS_ORGANISM_ROOT"]))
    for s in d["stores"]:
        s["observed_at"] = now()
        s["path"] = os.path.join(os.environ["OS_ORGANISM_ROOT"], "var", "data", s["role"], s["role"] + ".db")
    d["finished_at"] = now()
    open(os.path.join(OUT, "database-result.json"), "w", encoding="utf-8").write(json.dumps(d))
"#;

/// A lane whose root is its own launcher (so it is the instance's own
/// environment): the failing stand-in Reporter and a stand-in database
/// collector whose `__main__` runs `main`; plus a second lane root.
fn own_lane(base: &Path, main: &str) -> (std::path::PathBuf, std::path::PathBuf) {
    let root = failing_launcher(base);
    for package in [
        r"os_organism\Epoptis\database_reporting",
        r"os_organism\persistence",
    ] {
        std::fs::create_dir_all(root.join(package)).unwrap();
        std::fs::write(root.join(package).join("__init__.py"), "").unwrap();
    }
    let package = root.join(r"os_organism\Epoptis\database_reporting");
    std::fs::write(package.join("fixture.json"), DATABASE_FIXTURE).unwrap();
    std::fs::write(
        package.join("__main__.py"),
        format!("{DATABASE_PRELUDE}{main}\n"),
    )
    .unwrap();
    let other = base.join("lane-2");
    std::fs::create_dir_all(&other).unwrap();
    (root, other)
}

/// Ambient values that would bind another instance.
const POISON: [(&str, &str); 2] = [
    ("OS_ORGANISM_ROOT", r"D:\Gepetto_Prod\current"),
    ("OS_ORGANISM_INSTANCE_DIR", r"D:\Gepetto_Prod\instance"),
];

fn probe_of(scratch: &Path) -> serde_json::Value {
    let end = Instant::now() + Duration::from_secs(30);
    while Instant::now() < end {
        let found = std::fs::read_dir(scratch)
            .into_iter()
            .flatten()
            .flatten()
            .find_map(|e| {
                let name = e.file_name().to_string_lossy().into_owned();
                if name.starts_with("db-attempt-") {
                    std::fs::read(e.path().join(r"out\probe.json")).ok()
                } else {
                    None
                }
            });
        if let Some(bytes) = found
            && let Ok(value) = serde_json::from_slice(&bytes)
        {
            return value;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    panic!("no probe under {}", scratch.display());
}

fn database_subject(port: u16) -> Option<serde_json::Value> {
    let (_, body) = get(port, "/current?guard=database");
    body["current"]["subjects"].as_array()?.first().cloned()
}

/// Until `ready` holds for the database subject (at most 60 s).
fn database_until(port: u16, ready: impl Fn(&serde_json::Value) -> bool) -> serde_json::Value {
    let end = Instant::now() + Duration::from_secs(60);
    while Instant::now() < end {
        if let Some(subject) = database_subject(port)
            && ready(&subject)
        {
            return subject;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    panic!("database subject never ready: {:?}", database_subject(port));
}

fn idle(port: u16) {
    let end = Instant::now() + Duration::from_secs(60);
    while Instant::now() < end {
        let collector = &get(port, "/health").1["collector"];
        if collector == &serde_json::json!({"active": false, "queued": 0, "waiting": 0}) {
            return;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    panic!("never idle");
}

/// The own database subject is collected at start; under poisoned ambient
/// `OS_ORGANISM_*` values the child receives only the own root and instance
/// directory; a manual scan of `lane_1` with guard `database` collects it
/// again; one of `lane_2` is refused; the Dependency subjects of both targets
/// are collected beside it.
#[test]
fn the_own_database_subject_is_collected_at_start_and_on_a_manual_scan() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&root),
        Some(&other),
        &root,
    );
    let state = base.path().join("state-lane-1");
    let running = Running::start_with(&config, "lane-1", &POISON);
    assert!(
        running
            .facts
            .contains("--environment lane_1 (own environment; deadline 120 s;")
            && running
                .facts
                .contains("database@lane_1 was never collected: initial collection queued"),
        "{}",
        running.facts
    );

    let first = database_until(port, |s| s["last_success_at"].is_string());
    let roles: Vec<&str> = first["database_rows"]
        .as_array()
        .unwrap()
        .iter()
        .map(|r| r["role"].as_str().unwrap())
        .collect();
    assert_eq!(roles, ["access", "assessment", "governance", "registry"]);
    let probe = probe_of(&base.path().join("collector-lane-1"));
    assert_eq!(
        probe["env"],
        serde_json::json!({
            "OS_ORGANISM_ROOT": root.join("os_organism").display().to_string(),
            "OS_ORGANISM_INSTANCE_DIR": root.join(r"os_organism\config").display().to_string(),
        }),
        "the ambient values never reach the child"
    );

    idle(port);
    let sid = start_id_of(&state);
    let scan = |id: &str, scope: &str| {
        ask(
            &state,
            serde_json::json!({"action_id": id, "start_id": sid, "action": "request_scan",
                               "scope": scope, "mode": "normal", "guard": "database"}),
        )
    };
    let queued = scan("d1", "lane_1");
    assert_eq!(queued["outcome"], "QUEUED", "{queued}");
    let again = database_until(port, |s| s["last_success_at"] != first["last_success_at"]);
    assert!(again["last_success_at"].as_str() > first["last_success_at"].as_str());
    idle(port);
    let foreign = scan("d2", "lane_2");
    assert_eq!(
        (&foreign["outcome"], &foreign["reason"]),
        (
            &serde_json::json!("REFUSED"),
            &serde_json::json!("FOREIGN_SCOPE")
        )
    );
    let (_, current) = get(port, "/current");
    let dependency: Vec<String> = current["current"]["subjects"]
        .as_array()
        .unwrap()
        .iter()
        .filter(|s| s["guard"] != "database")
        .map(|s| {
            format!(
                "{}@{}",
                s["guard"].as_str().unwrap(),
                s["physical_id"].as_str().unwrap()
            )
        })
        .collect();
    assert!(
        dependency.iter().any(|s| s == "uv-world-root@lane_1")
            && dependency.iter().any(|s| s == "uv-world-root@lane_2"),
        "both targets' Dependency subjects were collected: {dependency:?}"
    );
    drop(running);
}

/// `stop` during a database collection ends the collector and its child and
/// records the subject ATTEMPT_INTERRUPTED.
#[test]
fn stop_during_a_database_collection_ends_its_tree() {
    let base = tempfile::tempdir().unwrap();
    let main = "child = subprocess.Popen(['ping', '-n', '120', '127.0.0.1'], stdout=subprocess.DEVNULL)\nprobe(child=child.pid)\ntime.sleep(120)";
    let (root, other) = own_lane(base.path(), main);
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&root),
        Some(&other),
        &root,
    );
    let mut running = Running::start(&config);
    let probe = probe_of(&base.path().join("collector-lane-1"));
    let pids = [
        probe["pid"].as_u64().unwrap() as u32,
        probe["child"].as_u64().unwrap() as u32,
    ];
    assert!(pids.iter().all(|pid| is_alive(*pid)), "the tree runs");

    let stopped = stop(&config, "lane-1");
    assert_eq!(stopped.status.code(), Some(0), "{stopped:?}");
    assert_eq!(running.exit_within(Duration::from_secs(30)), Some(0));
    let end = Instant::now() + Duration::from_secs(10);
    while pids.iter().any(|pid| is_alive(*pid)) && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(100));
    }
    assert!(
        !pids.iter().any(|pid| is_alive(*pid)),
        "the collector's tree ended"
    );
    let current: serde_json::Value = serde_json::from_slice(
        &std::fs::read(base.path().join(r"state-lane-1\current.json")).unwrap(),
    )
    .unwrap();
    let subject = current["subjects"]
        .as_array()
        .unwrap()
        .iter()
        .find(|s| s["guard"] == "database")
        .expect("the database subject");
    assert_eq!(subject["error"]["code"], "ATTEMPT_INTERRUPTED", "{subject}");
}

// --- database schedules in schedule_database.json (BL-194 B1-4-D) -----------

fn database_schedule_file(entries: serde_json::Value) -> String {
    serde_json::json!({
        "schema_version": 3,
        "writer": {"name": "epoptis-observer", "version": "0.0.0"},
        "instance": "lane-1",
        "entries": entries,
    })
    .to_string()
}

/// A due `(database, lane_1)` entry of `schedule_database.json` (its slot
/// missed, catch-up on) runs one database collection through the one queue;
/// `last_due` and `last_run` are recorded in that file only; `/schedule`
/// serves the entry and the file's state; `schedule.json` never holds it.
#[test]
fn a_due_database_schedule_runs_from_its_own_file() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&root),
        Some(&other),
        &root,
    );
    let state = base.path().join("state-lane-1");
    std::fs::create_dir_all(&state).unwrap();
    std::fs::write(
        state.join("schedule_database.json"),
        database_schedule_file(serde_json::json!([{
            "guard_id": "database", "physical_environment_id": "lane_1", "cadence": "Daily",
            "last_due": "2026-11-01T03:00:00.000Z", "last_run": null, "catchup": true}])),
    )
    .unwrap();
    let running = Running::start(&config);
    let file = || -> serde_json::Value {
        serde_json::from_slice(&std::fs::read(state.join("schedule_database.json")).unwrap())
            .unwrap()
    };
    let end = Instant::now() + Duration::from_secs(60);
    while file()["entries"][0]["last_run"].is_null() && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(200));
    }
    let entry = &file()["entries"][0];
    assert!(entry["last_run"].is_string(), "{entry}");
    assert_ne!(entry["last_due"], "2026-11-01T03:00:00.000Z", "advanced");
    let (_, schedule) = get(port, "/schedule?guard=database");
    assert_eq!(
        schedule["database_schedule"],
        serde_json::json!({"state": "LOADED", "findings": []})
    );
    assert_eq!(schedule["entries"][0]["cadence"], "Daily", "{schedule}");
    assert!(schedule["entries"][0]["next_due"].is_string(), "{schedule}");
    let dependency = state.join("schedule.json");
    assert!(
        !dependency.exists()
            || !std::fs::read_to_string(&dependency)
                .unwrap()
                .contains("\"database\""),
        "schedule.json never holds it"
    );
    drop(running);
}

/// An unloadable `schedule_database.json` is reported at start and on
/// `/schedule` and pauses nothing; `repair-database-schedule` is refused while
/// the Observer runs (exit 3), replaces the file once it is stopped (exit 0)
/// and then has nothing to repair.
#[test]
fn an_unloadable_database_schedule_is_reported_and_repaired_by_a_verb() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&root),
        Some(&other),
        &root,
    );
    let state = base.path().join("state-lane-1");
    std::fs::create_dir_all(&state).unwrap();
    std::fs::write(state.join("schedule_database.json"), b"{ damaged").unwrap();
    let repair = || {
        observer(&[
            "repair-database-schedule",
            "--config",
            config.to_str().unwrap(),
            "--instance",
            "lane-1",
        ])
    };
    {
        let running = Running::start(&config);
        assert!(
            running
                .facts
                .contains("schedule schedule_database.json is not loadable (CORRUPT_STATE"),
            "{}",
            running.facts
        );
        assert!(
            running.facts.contains("  pause    none"),
            "{}",
            running.facts
        );
        let (_, schedule) = get(port, "/schedule");
        assert_eq!(schedule["database_schedule"]["state"], "UNLOADABLE");
        assert_eq!(repair().status.code(), Some(3), "refused while running");
        let (_, health) = get(port, "/health");
        assert_eq!(health["readiness"], "READY");
    }
    let replaced = repair();
    assert_eq!(replaced.status.code(), Some(0), "{replaced:?}");
    assert!(
        String::from_utf8_lossy(&replaced.stdout).contains(
            "schedule_database.json replaced by an empty database schedule (was CORRUPT_STATE"
        ),
        "{replaced:?}"
    );
    let again = repair();
    assert_eq!(again.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&again.stdout).contains("is LOADED; nothing to repair"));
}

/// Every start collects the own database subject, collected before or not
/// (PL ruling 2026-11-30): a second start logs the start collection and publishes a
/// newer observation.
#[test]
fn every_start_collects_the_own_database_subject_again() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let port = free_port();
    let config = config_with(
        base.path(),
        &[("lane-1", port)],
        Some(&root),
        Some(&other),
        &root,
    );
    let first = {
        let mut running = Running::start(&config);
        assert!(
            running
                .facts
                .contains("database@lane_1 was never collected: initial collection queued"),
            "{}",
            running.facts
        );
        let first =
            database_until(port, |s| s["last_success_at"].is_string())["last_success_at"].clone();
        idle(port);
        assert_eq!(stop(&config, "lane-1").status.code(), Some(0));
        assert_eq!(running.exit_within(Duration::from_secs(30)), Some(0));
        first
    };
    let running = Running::start(&config);
    assert!(
        running.facts.contains(
            "database@lane_1 start collection queued (at every start; the last observation stays published until it commits)"
        ),
        "{}",
        running.facts
    );
    let again = database_until(port, |s| s["last_success_at"] != first);
    assert!(again["last_success_at"].as_str() > first.as_str());
    drop(running);
}

// --- the relay of database observations between Observers (BL-194 B1-D7) ---------

/// A machine file whose roots are the given launcher roots (each instance's
/// own environment), with a production context when production has a root.
fn exchange_config(
    base: &Path,
    roots: [Option<&Path>; 3],
    instances: &[(&str, u16, &Path)],
) -> std::path::PathBuf {
    let mut declared = serde_json::Map::new();
    for (id, port, launcher) in instances {
        declared.insert(
            (*id).to_string(),
            serde_json::json!({
                "port": port,
                "state_dir": base.join(format!("state-{id}")),
                "launcher_root": launcher,
                "scratch_dir": base.join(format!("collector-{id}")),
            }),
        );
    }
    let mut document = serde_json::json!({
        "roots": { "production": roots[0], "lane_1": roots[1], "lane_2": roots[2] },
        "instances": declared,
    });
    if roots[0].is_some() {
        document["production_context"] = serde_json::json!({
            "tools_root": base.join("prod-tools"),
            "instance_root": base.join("prod-instance"),
        });
    }
    let config = base.join("observer.local.json");
    std::fs::write(&config, document.to_string()).unwrap();
    config
}

fn databases(port: u16) -> serde_json::Value {
    get(port, "/databases").1
}

fn environment_entry(view: &serde_json::Value, environment: &str) -> serde_json::Value {
    view["environments"]
        .as_array()
        .unwrap_or(&Vec::new())
        .iter()
        .find(|e| e["environment"] == environment)
        .cloned()
        .unwrap_or(serde_json::Value::Null)
}

/// Until `ready` holds for `/databases` of `port` (at most `within`).
fn databases_until(
    port: u16,
    within: Duration,
    ready: impl Fn(&serde_json::Value) -> bool,
) -> serde_json::Value {
    let end = Instant::now() + within;
    loop {
        let view = databases(port);
        if ready(&view) {
            return view;
        }
        assert!(Instant::now() < end, "never ready: {view}");
        std::thread::sleep(Duration::from_millis(250));
    }
}

/// The names of the files in a state directory.
fn state_files(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = std::fs::read_dir(dir)
        .unwrap()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .collect();
    names.sort();
    names
}

const ENVIRONMENTS: [(&str, &str); 3] = [
    ("production", "production"),
    ("lane-1", "lane_1"),
    ("lane-2", "lane_2"),
];

/// Three Observers (production, lane_1, lane_2), each collecting only its own
/// database subject, relay each other's: every `/databases` shows all three
/// environments OBSERVED, the own one from the own state and the two others
/// from their peers, with the peers' own times. What a peer reads
/// (`/current`) holds only the own subject, and nothing relayed is written to
/// any state file.
#[test]
fn three_observers_exchange_their_own_database_observations() {
    let base = tempfile::tempdir().unwrap();
    let program = "probe()\ndocument()\nsys.exit(0)";
    let roots: Vec<std::path::PathBuf> = ["p", "one", "two"]
        .iter()
        .map(|sub| own_lane(&base.path().join(sub), program).0)
        .collect();
    let ports = [free_port(), free_port(), free_port()];
    let config = exchange_config(
        base.path(),
        [Some(&roots[0]), Some(&roots[1]), Some(&roots[2])],
        &[
            ("production", ports[0], &roots[0]),
            ("lane-1", ports[1], &roots[1]),
            ("lane-2", ports[2], &roots[2]),
        ],
    );
    let running: Vec<Running> = ENVIRONMENTS
        .iter()
        .map(|(id, _)| Running::start_as(&config, id))
        .collect();
    for (index, (id, _)) in ENVIRONMENTS.iter().enumerate() {
        let others: Vec<&str> = ENVIRONMENTS
            .iter()
            .filter(|(other, _)| other != id)
            .map(|(other, _)| *other)
            .collect();
        assert!(
            running[index].facts.contains("  relay    2 peer(s), GET /current?guard=database every 15 s (at most 2000 ms, 512 KiB; memory only): ")
                && others.iter().all(|o| running[index].facts.contains(&format!("{o} 127.0.0.1:"))),
            "{}",
            running[index].facts
        );
    }
    let own: Vec<serde_json::Value> = ports
        .iter()
        .map(|port| database_until(*port, |s| s["last_success_at"].is_string()))
        .collect();
    for (index, port) in ports.iter().enumerate() {
        let view = databases_until(*port, Duration::from_secs(60), |view| {
            ENVIRONMENTS
                .iter()
                .all(|(_, env)| environment_entry(view, env)["state"] == "OBSERVED")
        });
        for (other, (id, env)) in ENVIRONMENTS.iter().enumerate() {
            let entry = environment_entry(&view, env);
            assert_eq!(entry["instance"], *id, "{entry}");
            assert_eq!(
                entry["source"],
                if other == index { "own" } else { "peer" },
                "{entry}"
            );
            assert_eq!(entry["conformity"], own[other]["conformity"], "{entry}");
            assert_eq!(entry["subject"]["physical_id"], *env);
            assert_eq!(
                entry["subject"]["last_success_at"], own[other]["last_success_at"],
                "the source's own time"
            );
            assert!(entry["committed_at"].is_string());
            if other != index {
                assert!(entry["received_at"].is_string() && entry["checked_at"].is_string());
            }
        }
    }
    // No recursion: a peer reads only the own subject; /current has no relay.
    for (index, port) in ports.iter().enumerate() {
        let (_, answer) = get(*port, "/current?guard=database");
        let subjects: Vec<&str> = answer["current"]["subjects"]
            .as_array()
            .unwrap()
            .iter()
            .map(|s| s["physical_id"].as_str().unwrap())
            .collect();
        assert_eq!(subjects, [ENVIRONMENTS[index].1]);
        let mut keys: Vec<&String> = answer.as_object().unwrap().keys().collect();
        keys.sort();
        assert_eq!(keys, ["current", "instance", "pause", "published_at"]);
        let (_, whole) = get(*port, "/current");
        let databases_held: Vec<&str> = whole["current"]["subjects"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|s| s["guard"] == "database")
            .map(|s| s["physical_id"].as_str().unwrap())
            .collect();
        assert_eq!(databases_held, [ENVIRONMENTS[index].1]);
    }
    // Memory only: the state files are the usual ones and hold only the own subject.
    for (id, env) in ENVIRONMENTS {
        let dir = base.path().join(format!("state-{id}"));
        let files = state_files(&dir);
        // The Observers still run: a commit may be under way in the Store's
        // `.<name>.<pid>.<nanos>.tmp`.
        let of_contract = |file: &str| {
            ["current.json", "schedule.json", "schedule_database.json"]
                .iter()
                .any(|name| {
                    file == *name
                        || file
                            .strip_prefix(&format!(".{name}."))
                            .and_then(|rest| rest.strip_suffix(".tmp"))
                            .and_then(|rest| rest.split_once('.'))
                            .is_some_and(|(pid, nanos)| {
                                [pid, nanos].iter().all(|part| {
                                    !part.is_empty() && part.bytes().all(|b| b.is_ascii_digit())
                                })
                            })
                })
        };
        assert!(
            files.contains(&"current.json".to_string()) && files.iter().all(|f| of_contract(f)),
            "{id}: no file beyond the state contract: {files:?}"
        );
        let current: serde_json::Value =
            serde_json::from_slice(&std::fs::read(dir.join("current.json")).unwrap()).unwrap();
        let held: Vec<&str> = current["subjects"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|s| s["guard"] == "database")
            .map(|s| s["physical_id"].as_str().unwrap())
            .collect();
        assert_eq!(held, [env], "{id}");
    }
    drop(running);
}

/// A production Observer whose root is its `current` pointer, a real
/// directory junction to a release directory (BL-194a): the stand-in reports
/// the resolved release directory as its source root, and the own database
/// subject is collected and shown OBSERVED. The junction is removed by the
/// test (the link only).
#[test]
fn a_production_root_through_its_current_pointer_is_collected() {
    let base = tempfile::tempdir().unwrap();
    let built = own_lane(
        &base.path().join("build"),
        "probe()\ndocument()\nsys.exit(0)",
    )
    .0;
    let release = base.path().join(r"prod\releases\v1");
    std::fs::create_dir_all(release.parent().unwrap()).unwrap();
    std::fs::rename(&built, &release).unwrap();
    let current = base.path().join(r"prod\current");
    let status = Command::new("cmd")
        .args(["/c", "mklink", "/J"])
        .arg(&current)
        .arg(&release)
        .stdout(Stdio::null())
        .status()
        .unwrap();
    assert!(status.success(), "mklink /J");
    struct Unlink<'a>(&'a Path);
    impl Drop for Unlink<'_> {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir(self.0);
        }
    }
    let unlink = Unlink(&current);
    let port = free_port();
    let config = exchange_config(
        base.path(),
        [Some(&current), None, None],
        &[("production", port, &current)],
    );
    let running = Running::start_as(&config, "production");

    let subject = database_until(port, |s| {
        s["last_success_at"].is_string() || !s["error"].is_null()
    });
    assert!(
        subject["last_success_at"].is_string() && subject["error"].is_null(),
        "{subject}"
    );
    let view = databases_until(port, Duration::from_secs(30), |view| {
        environment_entry(view, "production")["state"] == "OBSERVED"
    });
    assert_eq!(environment_entry(&view, "production")["source"], "own");

    drop(running);
    drop(unlink);
    assert!(
        release
            .join(r"os_organism\Epoptis\database_reporting\__main__.py")
            .is_file(),
        "removing the junction left its target"
    );
}

/// Two Observers relay each other; once one stops, the other's entry for it
/// turns NOT_CURRENT: the last admitted observation stays, attributed to its
/// source's commit and observation times, without a conformity.
#[test]
fn a_stopped_peer_turns_not_current_and_its_observation_keeps_its_time() {
    let base = tempfile::tempdir().unwrap();
    let program = "probe()\ndocument()\nsys.exit(0)";
    let one = own_lane(&base.path().join("one"), program).0;
    let two = own_lane(&base.path().join("two"), program).0;
    let ports = [free_port(), free_port()];
    let config = exchange_config(
        base.path(),
        [None, Some(&one), Some(&two)],
        &[("lane-1", ports[0], &one), ("lane-2", ports[1], &two)],
    );
    let first = Running::start_as(&config, "lane-1");
    let mut second = Running::start_as(&config, "lane-2");
    let observed = databases_until(ports[0], Duration::from_secs(60), |view| {
        environment_entry(view, "lane_2")["state"] == "OBSERVED"
    });
    databases_until(ports[1], Duration::from_secs(60), |view| {
        environment_entry(view, "lane_1")["state"] == "OBSERVED"
    });
    let before = environment_entry(&observed, "lane_2");
    assert_eq!(
        environment_entry(&observed, "production")["state"],
        "NOT_CONFIGURED"
    );
    assert_eq!(stop(&config, "lane-2").status.code(), Some(0));
    assert_eq!(second.exit_within(Duration::from_secs(30)), Some(0));
    let gone = environment_entry(
        &databases_until(ports[0], Duration::from_secs(40), |view| {
            environment_entry(view, "lane_2")["state"] == "NOT_CURRENT"
        }),
        "lane_2",
    );
    assert_eq!(gone["conformity"], serde_json::Value::Null);
    assert_eq!(
        gone["committed_at"], before["committed_at"],
        "attributed to its commit"
    );
    assert_eq!(
        gone["subject"]["last_success_at"], before["subject"]["last_success_at"],
        "and to its observation"
    );
    assert_eq!(gone["received_at"], before["received_at"]);
    assert!(gone["checked_at"].as_str() > before["checked_at"].as_str());
    assert!(
        gone["reason"]
            .as_str()
            .unwrap()
            .starts_with("no answer since "),
        "{gone}"
    );
    drop(first);
}

/// A listener that accepts and never answers; counts its connections.
fn hanging_listener() -> (u16, std::sync::Arc<std::sync::atomic::AtomicUsize>) {
    let listener = std::net::TcpListener::bind(("127.0.0.1", free_port())).unwrap();
    let port = listener.local_addr().unwrap().port();
    let count = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
    let seen = count.clone();
    std::thread::spawn(move || {
        let mut held = Vec::new();
        for stream in listener.incoming().flatten() {
            seen.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
            held.push(stream);
        }
    });
    (port, count)
}

/// Each answer of a stand-in peer, as a raw HTTP response.
fn answering_listener(body: String) -> u16 {
    let listener = std::net::TcpListener::bind(("127.0.0.1", free_port())).unwrap();
    let port = listener.local_addr().unwrap().port();
    std::thread::spawn(move || {
        for stream in listener.incoming().flatten() {
            let body = body.clone();
            std::thread::spawn(move || {
                let mut stream = stream;
                let mut reader = BufReader::new(stream.try_clone().unwrap());
                let mut line = String::new();
                while reader.read_line(&mut line).is_ok_and(|n| n > 0) && line != "\r\n" {
                    line.clear();
                }
                let _ = write!(
                    stream,
                    "HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: {}\r\n\r\n{body}",
                    body.len()
                );
            });
        }
    });
    port
}

/// A peer that accepts and never answers delays nothing local: the own
/// database collection, its commit, a due database schedule, control requests
/// and reads all complete as without it; the peer is asked once per interval
/// and reads UNREACHABLE; a stop ends the relay at once.
#[test]
fn a_hanging_peer_delays_no_local_work() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let (hang_port, hung) = hanging_listener();
    let port = free_port();
    let config = exchange_config(
        base.path(),
        [None, Some(&root), Some(&other)],
        &[("lane-1", port, &root), ("lane-2", hang_port, &other)],
    );
    let state = base.path().join("state-lane-1");
    std::fs::create_dir_all(&state).unwrap();
    std::fs::write(
        state.join("schedule_database.json"),
        database_schedule_file(serde_json::json!([{
            "guard_id": "database", "physical_environment_id": "lane_1", "cadence": "Daily",
            "last_due": "2026-11-01T03:00:00.000Z", "last_run": null, "catchup": true}])),
    )
    .unwrap();
    let started = Instant::now();
    let mut running = Running::start(&config);
    assert!(
        running
            .facts
            .contains(&format!("lane-2 127.0.0.1:{hang_port} (lane_2)")),
        "{}",
        running.facts
    );
    // The own collection and its commit, and the due schedule's run.
    let subject = database_until(port, |s| s["last_success_at"].is_string());
    assert_eq!(subject["physical_id"], "lane_1");
    let end = Instant::now() + Duration::from_secs(60);
    let file = || -> serde_json::Value {
        serde_json::from_slice(&std::fs::read(state.join("schedule_database.json")).unwrap())
            .unwrap()
    };
    while file()["entries"][0]["last_run"].is_null() && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(200));
    }
    assert!(file()["entries"][0]["last_run"].is_string(), "{}", file());
    idle(port);
    // Control and reads while the relay waits on the hanging peer.
    let sid = start_id_of(&state);
    for n in 0..6 {
        let asked = Instant::now();
        let answer = ask(
            &state,
            serde_json::json!({"action_id": format!("s{n}"), "start_id": sid, "action": "status"}),
        );
        assert_eq!(answer["outcome"], "OK");
        assert!(
            asked.elapsed() < Duration::from_secs(1),
            "{:?}",
            asked.elapsed()
        );
        let read = Instant::now();
        assert_eq!(get(port, "/health").0, 200);
        assert!(
            read.elapsed() < Duration::from_secs(1),
            "{:?}",
            read.elapsed()
        );
        std::thread::sleep(Duration::from_millis(500));
    }
    let asked = Instant::now();
    let scheduled = ask(
        &state,
        serde_json::json!({"action_id": "sch", "start_id": sid, "action": "configure_schedule",
                           "scope": "lane_1", "cadence": "Weekly", "guard": "database"}),
    );
    assert_eq!(scheduled["outcome"], "SCHEDULED", "{scheduled}");
    assert!(asked.elapsed() < Duration::from_secs(1));
    assert_eq!(
        file()["entries"][0]["cadence"],
        "Weekly",
        "the schedule commit"
    );
    let refused = ask(
        &state,
        serde_json::json!({"action_id": "far", "start_id": sid, "action": "request_scan",
                           "scope": "lane_2", "mode": "normal", "guard": "database"}),
    );
    assert_eq!(
        (&refused["outcome"], &refused["reason"]),
        (
            &serde_json::json!("REFUSED"),
            &serde_json::json!("FOREIGN_SCOPE")
        ),
        "control for another environment stays refused"
    );
    let entry = environment_entry(&databases(port), "lane_2");
    assert_eq!(entry["state"], "UNREACHABLE", "{entry}");
    assert!(
        entry["reason"]
            .as_str()
            .unwrap()
            .contains("no complete answer within 2000 ms"),
        "{entry}"
    );
    assert_eq!(entry["subject"], serde_json::Value::Null);
    let asked_count = hung.load(std::sync::atomic::Ordering::SeqCst);
    let allowed = 1 + (started.elapsed().as_secs() / 15) as usize;
    assert!(
        (1..=allowed).contains(&asked_count),
        "{asked_count} requests in {:?}",
        started.elapsed()
    );
    let stopping = Instant::now();
    assert_eq!(stop(&config, "lane-1").status.code(), Some(0));
    assert_eq!(running.exit_within(Duration::from_secs(30)), Some(0));
    assert!(
        stopping.elapsed() < Duration::from_secs(10),
        "{:?}",
        stopping.elapsed()
    );
    let tail = running.lines_within(Duration::from_secs(1)).join("\n");
    assert!(tail.contains("  relay    stopped"), "{tail}");
    assert!(tail.contains("epoptis-observer shutdown (stop)"), "{tail}");
}

/// A paused peer reads PAUSED, a verified older peer (state schema 4, no
/// Database Guard, as v1.8.0 serves it) NOT_SUPPORTED; neither carries a
/// conformity.
#[test]
fn a_paused_peer_and_an_older_peer_are_named_as_such() {
    let base = tempfile::tempdir().unwrap();
    let (root, other) = own_lane(base.path(), "probe()\ndocument()\nsys.exit(0)");
    let production = base.path().join("prod");
    std::fs::create_dir_all(&production).unwrap();
    let older = serde_json::json!({
        "instance": "production",
        "pause": null,
        "current": {
            "schema_version": 4,
            "writer": {"name": "epoptis-observer", "version": "1.8.0"},
            "instance": "production",
            "generation": 412,
            "committed_at": "2026-11-30T03:00:12.000Z",
            "recovery": {"state": "NORMAL", "pause": null},
            "last_attempt": null,
            "subjects": [],
        },
        "published_at": "2026-12-01T08:00:00.000Z",
    })
    .to_string();
    let production_port = answering_listener(older);
    let ports = [free_port(), free_port()];
    let config = exchange_config(
        base.path(),
        [Some(&production), Some(&root), Some(&other)],
        &[
            ("production", production_port, &production),
            ("lane-1", ports[0], &root),
            ("lane-2", ports[1], &other),
        ],
    );
    // lane-2's state is not loadable: it starts paused (CORRUPT_STATE).
    let paused_state = base.path().join("state-lane-2");
    std::fs::create_dir_all(&paused_state).unwrap();
    std::fs::write(paused_state.join("current.json"), "not json").unwrap();
    let paused = Running::start_as(&config, "lane-2");
    assert!(
        paused.facts.contains("pause    AUTO_PAUSED CORRUPT_STATE"),
        "{}",
        paused.facts
    );
    let running = Running::start(&config);
    let view = databases_until(ports[0], Duration::from_secs(30), |view| {
        environment_entry(view, "production")["state"] == "NOT_SUPPORTED"
            && environment_entry(view, "lane_2")["state"] == "PAUSED"
    });
    let production = environment_entry(&view, "production");
    assert_eq!(production["schema_version"], 4, "the verified older schema");
    assert_eq!(production["subject"], serde_json::Value::Null);
    assert_eq!(production["conformity"], serde_json::Value::Null);
    assert!(
        production["reason"]
            .as_str()
            .unwrap()
            .contains("state schema 4"),
        "{production}"
    );
    let lane_2 = environment_entry(&view, "lane_2");
    assert_eq!(lane_2["conformity"], serde_json::Value::Null);
    assert!(
        lane_2["reason"]
            .as_str()
            .unwrap()
            .starts_with("CORRUPT_STATE: "),
        "{lane_2}"
    );
    drop(running);
    drop(paused);
}

// --- source-inventory -------------------------------------------------------

/// The trusted Git of this machine, by the test runner's own `PATH`.
fn git_exe() -> std::path::PathBuf {
    std::env::split_paths(&std::env::var_os("PATH").expect("PATH"))
        .map(|dir| dir.join("git.exe"))
        .find(|exe| exe.is_file())
        .expect("git.exe on PATH")
}

/// Git in `root` with a fixed identity and no machine configuration.
fn git(root: &Path, arguments: &[&str]) -> String {
    let mut command = Command::new(git_exe());
    command.current_dir(root).args(arguments);
    for role in ["AUTHOR", "COMMITTER"] {
        command
            .env(format!("GIT_{role}_NAME"), "Fixture")
            .env(format!("GIT_{role}_EMAIL"), "fixture@example.invalid")
            .env(format!("GIT_{role}_DATE"), "1700000000 +0000");
    }
    let output = command
        .env("GIT_CONFIG_GLOBAL", "NUL")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .output()
        .expect("git starts");
    assert!(output.status.success(), "git {arguments:?}: {output:?}");
    String::from_utf8(output.stdout).unwrap().trim().to_string()
}

/// `source-inventory` with `request` on stdin and nothing on its `PATH`.
fn inventory(arguments: &[&std::ffi::OsStr], request: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
        .arg("source-inventory")
        .args(arguments)
        .env("PATH", "")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("observer starts");
    // A refused invocation never reads its stdin.
    let _ = child.stdin.take().unwrap().write_all(request.as_bytes());
    child.wait_with_output().unwrap()
}

/// Every file below `dir` with its bytes.
fn files_below(dir: &Path, found: &mut Vec<(std::path::PathBuf, Vec<u8>)>) {
    for entry in std::fs::read_dir(dir).unwrap().flatten() {
        if entry.file_type().unwrap().is_dir() {
            files_below(&entry.path(), found);
        } else {
            found.push((entry.path(), std::fs::read(entry.path()).unwrap()));
        }
    }
    found.sort();
}

/// Request and response of the approved design (BL-207 AP-2 §4.2). It does
/// not state the metadata of its commit, so that one id is the fixture's own.
const DESIGN_REQUEST: &str = r#"{"schema_version":1,"repository":"Os","scope":"committed","targets":["lane_1","lane_2","production"]}"#;
const DESIGN_COMMIT: &str = "12219fc174349c7afc7511b56770be1acfec16c5";
const DESIGN_SNAPSHOT: &str = r#"{
  "bindings": {
    "lane_1": {"commit":"12219fc174349c7afc7511b56770be1acfec16c5","ref":"HEAD","tree":"7b8accbe3e4592487228f6d2664aa0cf92f1aa5b"},
    "lane_2": {"commit":"12219fc174349c7afc7511b56770be1acfec16c5","ref":"HEAD","tree":"7b8accbe3e4592487228f6d2664aa0cf92f1aa5b"}
  },
  "gaps": [{"code":"CAPTURE_MISSING","path":null,"target":"production"}],
  "inventories": {
    "12219fc174349c7afc7511b56770be1acfec16c5": {
      "rows": [
        {"blob":"e0ac49d1ecfb8f96f2418b1a87e1d20e587d9d0f","class":"language","domain":"EC","domain_evidence":"os_organism/EC","evidence":".sql","label":"SQL","mode":"100644","path":"os_organism/EC/query.sql"},
        {"blob":"e69de29bb2d1d6434b8b29ae775ad8c2e48c5391","class":"language","domain":"Unassigned","domain_evidence":"package-root","evidence":".py","label":"Python","mode":"100644","path":"os_organism/__init__.py"}
      ],
      "totals": {"classes":{"language":2},"domains":{"EC":1,"Unassigned":1}}
    }
  },
  "repository":"Os","rules_version":1,"schema_version":1,"scope":"committed"
}"#;

/// The design's example byte for byte (its layout whitespace aside), twice,
/// with exit 5; exit 0 without `production` and with its capture; exit 2 with
/// an empty stdout for everything refused. No file of the repository, the lanes or the machine
/// directory changes, and the declared instance leaves no trace.
#[test]
fn source_inventory_answers_the_design_example_and_leaves_nothing_behind() {
    use std::os::windows::ffi::OsStringExt as _;
    let base = tempfile::tempdir().unwrap();
    let main = base.path().join("main tree");
    std::fs::create_dir_all(main.join(r"os_organism\EC")).unwrap();
    std::fs::write(main.join(r"os_organism\__init__.py"), "").unwrap();
    std::fs::write(main.join(r"os_organism\EC\query.sql"), "SELECT 1;\n").unwrap();
    git(&main, &["init", "-q"]);
    git(&main, &["add", "-A"]);
    git(&main, &["commit", "-q", "-m", "example"]);
    git(&main, &["checkout", "-q", "--detach"]);
    git(&main, &["worktree", "add", "-q", "--detach", "../lane two"]);
    let commit = git(&main, &["rev-parse", "HEAD"]);
    let config = base.path().join("observer.local.json");
    let document = serde_json::json!({
        "roots": { "production": base.path().join("current"), "lane_1": main,
                   "lane_2": base.path().join("lane two") },
        "production_context": { "tools_root": base.path(), "instance_root": base.path() },
        "instances": { "lane-1": {
            "port": free_port(), "state_dir": base.path().join("state"),
            "launcher_root": main, "scratch_dir": base.path().join("scratch")
        } }
    });
    std::fs::write(&config, document.to_string()).unwrap();
    let release = base.path().join("releases").join("v2");
    let line = format!(
        "release | OK | tag=v2 | commit={commit} | rehearsal=False | root={} | production=True\r\n",
        release.display()
    );
    let evidence = serde_json::json!({
        "v": 1, "target": "production", "observed_at": "2026-12-22T10:11:12.345Z",
        "call": { "exit": 0, "stdout": line },
        "current": base.path().join("current"), "before": release, "after": release
    });
    let captured = base.path().join("a=b.json");
    std::fs::write(&captured, evidence.to_string()).unwrap();
    let mut evidence = std::ffi::OsString::from("production=");
    evidence.push(&captured);
    let exe = git_exe();
    let [root_flag, git_flag, config_flag] =
        ["--repo-root", "--git-exe", "--machine-config"].map(std::ffi::OsStr::new);
    let complete = [
        root_flag,
        main.as_os_str(),
        git_flag,
        exe.as_os_str(),
        config_flag,
        config.as_os_str(),
    ];
    let mut before = Vec::new();
    files_below(base.path(), &mut before);

    let mut expected: serde_json::Value =
        serde_json::from_str(&DESIGN_SNAPSHOT.replace(DESIGN_COMMIT, &commit)).unwrap();
    for _ in 0..2 {
        let output = inventory(&complete, DESIGN_REQUEST);
        assert_eq!(output.status.code(), Some(5), "{output:?}");
        assert_eq!(
            String::from_utf8(output.stdout).unwrap(),
            format!("{expected}\n")
        );
        assert!(output.stderr.is_empty());
    }
    expected["gaps"] = serde_json::json!([]);
    let output = inventory(&complete, &DESIGN_REQUEST.replace(r#","production""#, ""));
    assert_eq!(output.status.code(), Some(0), "{output:?}");
    assert_eq!(
        String::from_utf8(output.stdout).unwrap(),
        format!("{expected}\n")
    );

    // With the owner's evidence, production is one more binding of the commit.
    let capture = std::ffi::OsStr::new("--capture");
    let proven = [&complete[..], &[capture, evidence.as_os_str()]].concat();
    let output = inventory(&proven, DESIGN_REQUEST);
    assert_eq!(output.status.code(), Some(0), "{output:?}");
    let found: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    let production = &found["bindings"]["production"];
    assert_eq!(production["commit"], commit);
    assert_eq!(production["tag"], "v2");
    assert_eq!(production["observed_at"], "2026-12-22T10:11:12.345Z");
    assert!(
        production["ref"]
            .as_str()
            .is_some_and(|digest| digest.starts_with("sha256:"))
    );
    assert_eq!(found["inventories"], expected["inventories"]);
    assert_eq!(inventory(&proven, DESIGN_REQUEST).stdout, output.stdout);

    let no_unicode = std::ffi::OsString::from_wide(&[0x43, 0x3a, 0x5c, 0xd800]);
    let [of_a_lane, no_file, no_target] =
        ["lane_1=x.json", "production=", "x.json"].map(std::ffi::OsStr::new);
    let relative = std::ffi::OsStr::new("git.exe");
    let inside = main.join("git.exe");
    let newer = DESIGN_REQUEST.replace(r#"version":1"#, r#"version":2"#);
    let refused: [(&str, Vec<&std::ffi::OsStr>, &str); 13] = [
        ("no option", vec![], DESIGN_REQUEST),
        ("no --git-exe", complete[..2].to_vec(), DESIGN_REQUEST),
        ("no value", complete[..5].to_vec(), DESIGN_REQUEST),
        (
            "no --machine-config",
            complete[..4].to_vec(),
            DESIGN_REQUEST,
        ),
        (
            "repeated",
            [&complete[..], &complete[..2]].concat(),
            DESIGN_REQUEST,
        ),
        (
            "a capture of a lane",
            [&complete[..], &[capture, of_a_lane]].concat(),
            DESIGN_REQUEST,
        ),
        (
            "a capture without a file",
            [&complete[..], &[capture, no_file]].concat(),
            DESIGN_REQUEST,
        ),
        (
            "a capture without a target",
            [&complete[..], &[capture, no_target]].concat(),
            DESIGN_REQUEST,
        ),
        (
            "relative Git",
            vec![root_flag, main.as_os_str(), git_flag, relative],
            DESIGN_REQUEST,
        ),
        (
            "non-Unicode Git",
            vec![root_flag, main.as_os_str(), git_flag, &no_unicode],
            DESIGN_REQUEST,
        ),
        (
            "Git inside the repository",
            vec![root_flag, main.as_os_str(), git_flag, inside.as_os_str()],
            DESIGN_REQUEST,
        ),
        ("another version", complete.to_vec(), &newer),
        ("no request", complete.to_vec(), ""),
    ];
    for (name, arguments, request) in refused {
        let output = inventory(&arguments, request);
        assert_eq!(output.status.code(), Some(2), "{name}: {output:?}");
        assert!(output.stdout.is_empty(), "{name}");
        assert!(
            output.stderr.starts_with(b"REQUEST_INVALID: "),
            "{name}: {output:?}"
        );
    }

    let mut after = Vec::new();
    files_below(base.path(), &mut after);
    assert!(before == after, "a file below the test root changed");
}

// --- source-analysis --------------------------------------------------------

/// A repository as Lane 1, its machine directory, and the options for both.
struct Analysis {
    base: tempfile::TempDir,
    main: std::path::PathBuf,
    commit: String,
    options: Vec<std::ffi::OsString>,
}

impl Analysis {
    fn new() -> Self {
        let base = tempfile::tempdir().unwrap();
        let main = base.path().join("main tree");
        std::fs::create_dir_all(main.join("os_organism")).unwrap();
        std::fs::write(main.join(r"os_organism\__init__.py"), "").unwrap();
        std::fs::write(main.join("consumer.py"), "import provider as p\n").unwrap();
        std::fs::write(main.join("provider.py"), "VALUE = 1\n").unwrap();
        git(&main, &["init", "-q"]);
        git(&main, &["add", "-A"]);
        git(&main, &["commit", "-q", "-m", "example"]);
        git(&main, &["checkout", "-q", "--detach"]);
        let commit = git(&main, &["rev-parse", "HEAD"]);
        let config = base
            .path()
            .join(r"Local\machine-config\observer.local.json");
        std::fs::create_dir_all(config.parent().unwrap()).unwrap();
        let document = serde_json::json!({
            "roots": { "production": null, "lane_1": main, "lane_2": null }
        });
        std::fs::write(&config, document.to_string()).unwrap();
        let options = vec![
            "--repo-root".into(),
            main.clone().into(),
            "--git-exe".into(),
            git_exe().into(),
            "--machine-config".into(),
            config.into(),
            "--installation".into(),
            "lane_1".into(),
        ];
        Self {
            base,
            main,
            commit,
            options,
        }
    }

    fn request(&self, operation: &str) -> serde_json::Value {
        serde_json::json!({
            "schema_version": 1, "request_id": "cli", "repository": "Os",
            "environment": "lane_1", "source": {"kind": "commit", "commit": self.commit},
            "operation": operation, "scope": {"kind": "all"}, "depth": "L1",
            "profiles": ["default"]
        })
    }

    /// `source-analysis` with nothing on its `PATH`.
    fn start(options: &[std::ffi::OsString]) -> std::process::Child {
        Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
            .arg("source-analysis")
            .args(options)
            .env("PATH", "")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .expect("observer starts")
    }

    fn run(options: &[std::ffi::OsString], request: &str) -> Output {
        let mut child = Self::start(options);
        // A refused invocation never reads its stdin.
        let _ = child.stdin.take().unwrap().write_all(request.as_bytes());
        child.wait_with_output().unwrap()
    }

    fn ask(&self, request: &serde_json::Value) -> (Option<i32>, serde_json::Value) {
        let output = Self::run(&self.options, &request.to_string());
        assert!(output.stderr.is_empty(), "{output:?}");
        let result = serde_json::from_slice(&output.stdout).unwrap();
        (output.status.code(), result)
    }

    fn files(&self) -> Vec<(std::path::PathBuf, Vec<u8>)> {
        let mut found = Vec::new();
        files_below(self.base.path(), &mut found);
        found
    }
}

/// The built program: a comparison with nothing (5), a publication whose
/// languages are all gaps because no adapter is bound (5), a complete
/// comparison with it (0), a held store and an absent commit (1), and a
/// refusal of everything else (2). Only the publication writes a file.
#[test]
fn source_analysis_states_its_gaps_and_writes_only_when_it_publishes() {
    use epoptis_observer::state::lock::InstanceLock;
    let lab = Analysis::new();
    let before = lab.files();
    let (code, result) = lab.ask(&lab.request("COMPARE"));
    assert_eq!((code, &result["status"]), (Some(5), &"PARTIAL".into()));
    assert_eq!(result["gaps"][0]["code"], "REFERENCE_MISSING");
    let mut quiet = lab.request("ANALYZE");
    quiet["publish"] = false.into();
    let (code, result) = lab.ask(&quiet);
    assert_eq!((code, &result["delivery"]), (Some(5), &"FULL".into()));
    assert_eq!(result["gaps"][0]["code"], "ADAPTER_MISSING");
    assert!(lab.files() == before, "a reader wrote");

    let (code, published) = lab.ask(&lab.request("ANALYZE"));
    assert_eq!((code, &published["status"]), (Some(5), &"PARTIAL".into()));
    assert_eq!(published["result_id"], result["result_id"]);
    assert_eq!(published["blocks"].as_array().unwrap().len(), 3);
    let after = lab.files();
    let new: Vec<_> = after.iter().filter(|file| !before.contains(file)).collect();
    assert_eq!((new.len(), after.len()), (1, before.len() + 1));
    let store = &new[0].0;
    assert!(store.ends_with(r"structure\current.json"), "{store:?}");
    let lanes = lab.base.path().join(r"Local\epoptis-observer");
    assert!(store.starts_with(lanes), "{store:?}");
    let (code, repeated) = lab.ask(&lab.request("ANALYZE"));
    assert_eq!((code, &repeated["delivery"]), (Some(5), &"DELTA".into()));
    assert_eq!(repeated["blocks"], serde_json::json!([]));
    assert_eq!(repeated["metrics"]["published"], false);
    let (code, compared) = lab.ask(&lab.request("COMPARE"));
    assert_eq!((code, &compared["status"]), (Some(0), &"COMPLETE".into()));
    assert_eq!(compared["base_id"], published["result_id"]);

    let lock = InstanceLock::acquire(store.parent().unwrap()).unwrap();
    let (code, busy) = lab.ask(&lab.request("ANALYZE"));
    assert_eq!((code, &busy["status"]), (Some(1), &"FAILED".into()));
    assert_eq!(busy["gaps"][0]["code"], "BUSY");
    assert!(busy.get("result_id").is_none() && busy.get("blocks").is_none());
    assert_eq!(lab.ask(&lab.request("COMPARE")).0, Some(0), "readers go on");
    drop(lock);
    let mut absent = lab.request("ANALYZE");
    absent["source"]["commit"] = "0".repeat(40).into();
    assert_eq!(lab.ask(&absent).0, Some(1));

    let valid = lab.request("ANALYZE").to_string();
    let mut full = lab.request("COMPARE");
    full["delivery"] = "FULL".into();
    let mut elsewhere = lab.request("ANALYZE");
    elsewhere["environment"] = "lane_2".into();
    let swapped = |at: usize, value: &std::ffi::OsStr| {
        let mut options = lab.options.clone();
        options[at] = value.into();
        options
    };
    let inside = lab.main.join("git.exe");
    let refused: [(&str, Vec<std::ffi::OsString>, String); 9] = [
        ("no option", vec![], valid.clone()),
        (
            "no --installation",
            lab.options[..6].to_vec(),
            valid.clone(),
        ),
        (
            "repeated",
            [&lab.options[..], &lab.options[..2]].concat(),
            valid.clone(),
        ),
        ("installation", swapped(7, "lane-1".as_ref()), valid.clone()),
        (
            "Git inside the repository",
            swapped(3, inside.as_ref()),
            valid.clone(),
        ),
        (
            "a loose machine file",
            swapped(5, r"C:\observer.json".as_ref()),
            valid,
        ),
        ("COMPARE with FULL", lab.options.clone(), full.to_string()),
        (
            "another installation",
            lab.options.clone(),
            elsewhere.to_string(),
        ),
        ("no request", lab.options.clone(), String::new()),
    ];
    for (name, options, request) in refused {
        let output = Analysis::run(&options, &request);
        assert_eq!(output.status.code(), Some(2), "{name}: {output:?}");
        assert!(output.stdout.is_empty(), "{name}");
        assert!(
            output.stderr.starts_with(b"REQUEST_INVALID: "),
            "{name}: {output:?}"
        );
    }
    assert!(lab.files() == after, "a refusal or a reader wrote");
}

/// Ctrl+C, also with the ignore flag inherited, ends the analysis with a
/// CANCELLED result and exit 1; nothing is written and the store is free.
/// The test runs itself again on a console of its own (no window), so that
/// the event reaches no other process.
#[test]
fn ctrl_c_cancels_a_source_analysis() {
    use std::os::windows::process::CommandExt as _;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    const OWN_CONSOLE: &str = "EPOPTIS_OBSERVER_TEST_OWN_CONSOLE";
    if std::env::var_os(OWN_CONSOLE).is_none() {
        let output = Command::new(std::env::current_exe().unwrap())
            .args(["ctrl_c_cancels_a_source_analysis", "--exact", "--nocapture"])
            .env(OWN_CONSOLE, "1")
            .creation_flags(CREATE_NO_WINDOW)
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert!(output.status.success(), "{output:?}");
        assert!(
            String::from_utf8_lossy(&output.stdout).contains("1 passed"),
            "{output:?}"
        );
        return;
    }
    let lab = Analysis::new();
    let before = lab.files();
    // SAFETY: a null handler with add = 1 sets this process's ignore flag,
    // which the Observer started below inherits.
    unsafe { SetConsoleCtrlHandler(std::ptr::null(), 1) };
    let mut child = Analysis::start(&lab.options);
    let mut stdin = child.stdin.take().unwrap();
    // More than the pipe holds: once it is written the program is reading its
    // request, and its handler is in place.
    stdin.write_all(&[b' '; 1 << 20]).unwrap();
    // SAFETY: CTRL_C_EVENT (0) to every process on this (private) console.
    assert_ne!(unsafe { GenerateConsoleCtrlEvent(0, 0) }, 0);
    // The event is delivered on a thread of its own.
    std::thread::sleep(Duration::from_millis(500));
    let request = lab.request("ANALYZE").to_string();
    stdin.write_all(request.as_bytes()).unwrap();
    drop(stdin);
    let output = child.wait_with_output().unwrap();
    assert_eq!(output.status.code(), Some(1), "{output:?}");
    let result: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(result["status"], "CANCELLED");
    assert_eq!(result["gaps"][0]["code"], "CANCELLED");
    assert!(lab.files() == before, "a cancelled analysis wrote");
    assert_eq!(
        lab.ask(&lab.request("ANALYZE")).0,
        Some(5),
        "the store is free"
    );
}
