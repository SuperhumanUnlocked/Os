//! The database collector with real processes: a stand-in collector package
//! (`Gepetto\Epoptis\database_reporting\__main__.py`) under a scratch launcher
//! root with a copy of the lane's interpreter, and the committed document.

use std::ffi::OsString;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use sysinfo::{Pid, ProcessesToUpdate, System};

use super::*;
use crate::state::model::Conformity;

const DATABASE_FIXTURE: &str = include_str!("../fixtures/database-result.json");

/// The lane root these tests run in (three levels above this crate).
fn lane_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join(r"..\..\..")
        .canonicalize()
        .expect("lane root")
}

/// Python shared by every stand-in: `A` holds the `--name value` arguments;
/// `probe()` records what the child received; `document()` writes a result
/// from the committed fixture for this run (root: the parent of the
/// `GEPETTO_ROOT` bundle the Observer set).
const PRELUDE: &str = r#"import json, os, subprocess, sys, time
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
    env = {k: v for k, v in os.environ.items() if k.upper().startswith("GEPETTO_")}
    json.dump({"env": env, "argv": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(), **extra},
              open(os.path.join(OUT, "probe.json"), "w"))
def document(status="EVALUATED", root=None, pad=0):
    d = json.load(open(os.path.join(HERE, "fixture.json"), encoding="utf-8"))
    d["started_at"] = now()
    d["environment_id"] = A["--environment"]
    d["status"] = status
    if status == "EVALUATED":
        d["binding"]["environment_id"] = A["--environment"]
        d["binding"]["source_root"] = root or os.path.dirname(os.environ["GEPETTO_ROOT"])
        for s in d["stores"]:
            s["observed_at"] = now()
    else:
        d["binding"], d["stores"] = None, []
        problem = {"code": "UNKNOWN_ENVIRONMENT" if status == "REFUSED" else "InventoryFailure",
                   "detail": "stand-in"}
        d["refusal" if status == "REFUSED" else "failure"] = problem
    d["finished_at"] = now()
    text = json.dumps(d) + " " * pad
    open(os.path.join(OUT, "database-result.json"), "w", encoding="utf-8").write(text)
"#;

/// A launcher root with a real interpreter (a copy of the lane's venv
/// redirector and its `pyvenv.cfg`), the stand-in package whose `__main__`
/// is [`PRELUDE`] + `main`, the fixture beside it and a persistence package.
fn stand_in(main: &str) -> tempfile::TempDir {
    let root = tempfile::tempdir().expect("launcher root");
    let lane = lane_root();
    std::fs::create_dir_all(root.path().join(r".venv\Scripts")).unwrap();
    for file in [r".venv\pyvenv.cfg", r".venv\Scripts\python.exe"] {
        std::fs::copy(lane.join(file), root.path().join(file)).unwrap();
    }
    for package in [
        r"Gepetto",
        r"Gepetto\Epoptis",
        SOURCE_DIRS[0],
        SOURCE_DIRS[1],
    ] {
        std::fs::create_dir_all(root.path().join(package)).unwrap();
        std::fs::write(root.path().join(package).join("__init__.py"), "").unwrap();
    }
    let package = root.path().join(SOURCE_DIRS[0]);
    std::fs::write(package.join("fixture.json"), DATABASE_FIXTURE).unwrap();
    std::fs::write(package.join("__main__.py"), format!("{PRELUDE}{main}\n")).unwrap();
    root
}

fn settings(launcher: &Path, scratch: &Path, deadline: Duration) -> DatabaseSettings {
    DatabaseSettings {
        launcher_root: launcher.to_path_buf(),
        scratch_dir: scratch.to_path_buf(),
        own: RootKey::Lane1,
        own_root: launcher.to_path_buf(),
        instance_dir: DatabaseSettings::instance_dir(RootKey::Lane1, launcher, None),
        machine_config: launcher.join("observer.local.json"),
        deadline,
    }
}

/// Ambient values that would bind another instance, in several spellings.
fn poisoned() -> Vec<(OsString, OsString)> {
    let mut ambient: Vec<(OsString, OsString)> = std::env::vars_os().collect();
    for (name, value) in [
        ("GEPETTO_ROOT", r"D:\Gepetto_Prod\current"),
        ("Gepetto_Instance_Dir", r"D:\Gepetto_Prod\instance"),
        ("gepetto_root", r"D:\Elsewhere"),
        ("GEPETTO_SPARK_ENDPOINT", "http://192.0.2.1:9"),
        ("PYTHONPATH", r"D:\Elsewhere\site"),
    ] {
        ambient.push((name.into(), value.into()));
    }
    ambient
}

fn start(collector: &mut DatabaseCollector) {
    let key = collector.settings().key();
    collector.start(&[SubjectDescriptor {
        key,
        host_id: "host-a".into(),
        environment_aliases: vec!["lane_1".into()],
        client_refs: None,
    }]);
}

fn run_to_end(collector: &mut DatabaseCollector, within: Duration) -> Outcome {
    start(collector);
    let end = Instant::now() + within;
    while Instant::now() < end {
        if let Some(mut outcomes) = collector.poll(None) {
            assert_eq!(outcomes.len(), 1);
            return outcomes.remove(0).1;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    panic!("the collection did not finish within {within:?}");
}

fn attempt_out(scratch: &Path) -> PathBuf {
    let attempt = std::fs::read_dir(scratch)
        .unwrap()
        .flatten()
        .find(|e| e.file_name().to_string_lossy().starts_with(ATTEMPT_PREFIX))
        .expect("an attempt folder")
        .path();
    attempt.join("out")
}

/// The envelope drops every ambient `GEPETTO_*` (any spelling) and the
/// launcher's removed variables, and sets exactly the own bundle root and the
/// own instance directory: production's `instance_root`, a lane's
/// `<root>\Gepetto\config`.
#[test]
fn the_child_environment_binds_the_own_instance_whatever_is_ambient() {
    let own = settings(Path::new(r"D:\Gepetto_Os"), Path::new(r"D:\S"), DEADLINE);
    let env = environment(poisoned(), &own);
    let gepetto: Vec<(&str, &str)> = env
        .iter()
        .filter(|(n, _)| n.to_ascii_uppercase().starts_with("GEPETTO_"))
        .map(|(n, v)| (n.as_str(), v.as_str()))
        .collect();
    assert_eq!(
        gepetto,
        [
            ("GEPETTO_ROOT", r"D:\Gepetto_Os\Gepetto"),
            ("GEPETTO_INSTANCE_DIR", r"D:\Gepetto_Os\Gepetto\config")
        ]
    );
    assert!(
        !env.iter()
            .any(|(n, _)| n.eq_ignore_ascii_case("PYTHONPATH"))
    );
    assert!(env.contains(&("PYTHONDONTWRITEBYTECODE".into(), "1".into())));
    assert_eq!(
        DatabaseSettings::instance_dir(
            RootKey::Production,
            Path::new(r"D:\Gepetto_Prod\current"),
            Some(Path::new(r"D:\Gepetto_Prod\instance"))
        ),
        PathBuf::from(r"D:\Gepetto_Prod\instance")
    );
}

/// A real child under poisoned ambient values receives only the own binding,
/// the three arguments and the launcher root as its directory; its document
/// is mapped to one row per store.
#[test]
fn a_real_child_receives_only_the_own_binding_and_its_document_is_mapped() {
    let launcher = stand_in("probe()\ndocument()\nsys.exit(0)");
    let scratch = tempfile::tempdir().unwrap();
    let own = settings(launcher.path(), scratch.path(), Duration::from_secs(60));
    let mut collector = DatabaseCollector::new(own.clone()).with_ambient(poisoned());

    let outcome = run_to_end(&mut collector, Duration::from_secs(60));

    let Outcome::Observed(facts) = outcome else {
        panic!("not observed: {outcome:?}")
    };
    let mut roles: Vec<&str> = facts
        .database_rows
        .iter()
        .map(|r| r.role.as_str())
        .collect();
    roles.sort_unstable();
    assert_eq!(roles, ["access", "assessment", "governance", "registry"]);
    assert_eq!(
        facts.conformity,
        Conformity::Unknown,
        "access is unreadable in the fixture"
    );
    let probe: serde_json::Value = serde_json::from_slice(
        &std::fs::read(attempt_out(scratch.path()).join("probe.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(
        probe["env"],
        serde_json::json!({
            "GEPETTO_ROOT": own.bundle_root().display().to_string(),
            "GEPETTO_INSTANCE_DIR": own.instance_dir.display().to_string(),
        })
    );
    let argv: Vec<String> = serde_json::from_value(probe["argv"].clone()).unwrap();
    assert_eq!(
        argv[0..4],
        [
            "--environment",
            "lane_1",
            "--machine-config",
            &own.machine_config.display().to_string()
        ]
    );
    assert_eq!(argv[4], "--output-dir");
    assert!(
        probe["cwd"]
            .as_str()
            .unwrap()
            .eq_ignore_ascii_case(&launcher.path().display().to_string()),
        "{probe}"
    );
}

/// The document is read for every exit that writes one (0, 3, 4) and must
/// agree with it; no document, an oversized or foreign one, and a source
/// changed during the run reject the result.
#[test]
fn every_exit_is_read_with_its_document_or_rejected() {
    // (case, stand-in main, expected code (None: observed), detail part)
    let table: [(&str, &str, Option<ObserverErrorCode>, &str); 9] = [
        ("evaluated", "document()\nsys.exit(0)", None, ""),
        (
            "refused",
            "document('REFUSED')\nsys.exit(3)",
            Some(ObserverErrorCode::CollectionFailed),
            "binding refused: UNKNOWN_ENVIRONMENT: stand-in",
        ),
        (
            "failed",
            "document('FAILED')\nsys.exit(4)",
            Some(ObserverErrorCode::CollectionFailed),
            "collector failed: InventoryFailure: stand-in",
        ),
        (
            "exit and status disagree",
            "document('REFUSED')\nsys.exit(0)",
            Some(ObserverErrorCode::ResultRejected),
            "does not match the document's status",
        ),
        (
            "exit 4 without a document",
            "sys.exit(4)",
            Some(ObserverErrorCode::ResultRejected),
            "exit 4, no database-result.json",
        ),
        (
            "a crash",
            "sys.stderr.write('boom\\n')\nsys.exit(1)",
            Some(ObserverErrorCode::CollectionFailed),
            "exit 1, no database-result.json: boom",
        ),
        (
            "oversized",
            "document(pad=300 * 1024)\nsys.exit(0)",
            Some(ObserverErrorCode::ResultRejected),
            "bytes > 262144",
        ),
        (
            "another root",
            "document(root=r'D:\\Gepetto_Prod\\current')\nsys.exit(0)",
            Some(ObserverErrorCode::ResultRejected),
            "binding",
        ),
        (
            "a source changed during the run",
            "open(os.path.join(HERE, '..', '..', 'persistence', '__init__.py'), 'a').write('# changed')\ndocument()\nsys.exit(0)",
            Some(ObserverErrorCode::LauncherChanged),
            "collector identity changed during the run",
        ),
    ];
    for (case, main, code, detail) in table {
        let launcher = stand_in(main);
        let scratch = tempfile::tempdir().unwrap();
        let mut collector = DatabaseCollector::new(settings(
            launcher.path(),
            scratch.path(),
            Duration::from_secs(60),
        ));
        let outcome = run_to_end(&mut collector, Duration::from_secs(60));
        match (code, &outcome) {
            (None, Outcome::Observed(_)) => {}
            (Some(code), Outcome::Unobserved(error)) => {
                assert_eq!(error.code, code, "{case}: {error:?}");
                assert!(error.detail.contains(detail), "{case}: {}", error.detail);
            }
            _ => panic!("{case}: {outcome:?}"),
        }
    }
}

fn alive(pids: &[u32]) -> Vec<u32> {
    let mut system = System::new().expect("process table");
    system.refresh_processes(ProcessesToUpdate::All, true);
    pids.iter()
        .copied()
        .filter(|pid| system.process(Pid::from_u32(*pid)).is_some())
        .collect()
}

fn wait_for_probe(scratch: &Path) -> serde_json::Value {
    let end = Instant::now() + Duration::from_secs(30);
    while Instant::now() < end {
        if let Ok(out) = std::fs::read_dir(scratch)
            .map(|_| attempt_out(scratch))
            .map(|out| std::fs::read(out.join("probe.json")))
            && let Ok(bytes) = out
            && let Ok(value) = serde_json::from_slice::<serde_json::Value>(&bytes)
        {
            return value;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    panic!("the stand-in never wrote its probe");
}

fn gone_within(pids: &[u32], within: Duration) -> Vec<u32> {
    let end = Instant::now() + within;
    loop {
        let left = alive(pids);
        if left.is_empty() || Instant::now() > end {
            return left;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// The deadline and a shutdown each end the child's whole tree (the
/// collector and a grandchild it started); the deadline is an outcome.
#[test]
fn the_deadline_and_a_shutdown_end_the_whole_tree() {
    let main = "child = subprocess.Popen(['ping', '-n', '120', '127.0.0.1'], stdout=subprocess.DEVNULL)\nprobe(child=child.pid)\ntime.sleep(120)";
    for end_by in ["deadline", "shutdown"] {
        let launcher = stand_in(main);
        let scratch = tempfile::tempdir().unwrap();
        let mut collector = DatabaseCollector::new(settings(
            launcher.path(),
            scratch.path(),
            Duration::from_secs(4),
        ));
        start(&mut collector);
        let probe = wait_for_probe(scratch.path());
        let pids = [
            probe["pid"].as_u64().unwrap() as u32,
            probe["child"].as_u64().unwrap() as u32,
        ];
        assert_eq!(alive(&pids).len(), 2, "{end_by}: the tree runs");
        if end_by == "deadline" {
            let outcome = loop {
                if let Some(mut outcomes) = collector.poll(None) {
                    break outcomes.remove(0).1;
                }
                std::thread::sleep(Duration::from_millis(100));
            };
            match outcome {
                Outcome::Unobserved(error) => {
                    assert_eq!(error.code, ObserverErrorCode::CollectionTimedOut)
                }
                other => panic!("{other:?}"),
            }
        } else {
            collector.shutdown();
            assert!(collector.running_pid().is_none());
        }
        assert_eq!(
            gone_within(&pids, Duration::from_secs(10)),
            Vec::<u32>::new(),
            "{end_by}"
        );
    }
}

/// The poll that sees the child's exit evaluates the result but returns
/// nothing; the next poll returns it. The Coordinator commits with the time
/// its tick began, so a result returned on the poll that evaluated it could
/// carry observation times after that commit time (and be refused).
#[test]
fn a_result_is_delivered_on_the_poll_after_its_evaluation() {
    let launcher = stand_in("probe()\ndocument()\nsys.exit(0)");
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = DatabaseCollector::new(settings(
        launcher.path(),
        scratch.path(),
        Duration::from_secs(60),
    ));
    start(&mut collector);
    let pid = collector.running_pid().expect("running");
    let end = Instant::now() + Duration::from_secs(60);
    while !alive(&[pid]).is_empty() && Instant::now() < end {
        std::thread::sleep(Duration::from_millis(50));
    }
    std::thread::sleep(Duration::from_millis(200));

    assert!(
        collector.poll(None).is_none(),
        "evaluated, not yet delivered"
    );
    assert!(collector.running_pid().is_none());
    let delivered = collector.poll(None).expect("delivered on the next poll");
    assert!(
        matches!(delivered[0].1, Outcome::Observed(_)),
        "{delivered:?}"
    );
}
