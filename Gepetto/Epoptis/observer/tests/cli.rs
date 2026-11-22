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
        let mut child = Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
            .args([
                "run",
                "--config",
                config.to_str().unwrap(),
                "--instance",
                "lane-1",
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
            "port": 18900, "state_dir": state_dir,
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
            "port": 18900, "state_dir": state_dir,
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
            "port": 18900, "state_dir": state_dir,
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
