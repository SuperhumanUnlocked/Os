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

/// Anything but `--version` or a complete `run`/`rebuild-state` is usage, exit
/// 2, nothing started.
#[test]
fn every_other_invocation_exits_two_with_usage() {
    let usage = format!(
        "usage: {name} --version | {name} run --config <path> --instance <id> \
         | {name} stop --config <path> --instance <id> \
         | {name} rebuild-state --config <path> --instance <id> \
         | {name} set-schedule --config <path> --instance <id> --guard <world> \
         --environment <production|lane_1|lane_2> --cadence <No|Daily|Weekly|Monthly>\n",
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
    lines: std::sync::mpsc::Receiver<String>,
}

impl Running {
    fn start(config: &Path) -> Self {
        Self::start_as(config, "lane-1")
    }

    fn start_as(config: &Path, instance: &str) -> Self {
        let mut child = Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
            .args([
                "run",
                "--config",
                config.to_str().unwrap(),
                "--instance",
                instance,
            ])
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("observer starts");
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
            lines,
        };
        while let Ok(line) = running.lines.recv_timeout(Duration::from_secs(30)) {
            running.facts.push_str(&line);
            running.facts.push('\n');
            if line.contains(" running; ") {
                return running;
            }
        }
        panic!("observer ended before running:\n{}", running.facts);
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

/// Killed and reaped when dropped, on every path.
impl Drop for Running {
    fn drop(&mut self) {
        let _ = self.child.kill();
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
/// cadence exit 2 and write nothing; while a live Observer holds the state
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
}

/// A launcher root with a real interpreter (a copy of the lane's venv
/// redirector) and a stand-in Reporter that sleeps: a collection it starts
/// stays running.
fn sleeping_launcher(base: &Path) -> std::path::PathBuf {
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
    let reporter = root.join(r"Gepetto\Epoptis\dependency_reporting");
    std::fs::create_dir_all(&reporter).unwrap();
    for package in [
        r"Gepetto",
        r"Gepetto\Epoptis",
        r"Gepetto\Epoptis\dependency_reporting",
    ] {
        std::fs::write(root.join(package).join("__init__.py"), "").unwrap();
    }
    std::fs::write(
        reporter.join("report.py"),
        "import time\nif __name__ == \"__main__\":\n    time.sleep(600)\n",
    )
    .unwrap();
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

/// A free loopback port whose paired Os port (port - 820) is valid.
fn free_port() -> u16 {
    loop {
        let port = std::net::TcpListener::bind(("127.0.0.1", 0))
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        if port > 820 {
            return port;
        }
    }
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
        "roots": { "production": null, "lane_1": lane, "lane_2": null },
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
    assert!(tail.contains("epoptis-observer shutdown (stop)"), "{tail}");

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
