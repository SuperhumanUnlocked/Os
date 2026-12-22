//! The database collector with real processes: a stand-in collector package
//! (`os_organism\Epoptis\database_reporting\__main__.py`) under a scratch launcher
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
/// `OS_ORGANISM_ROOT` bundle the Observer set, resolved as the real collector
/// resolves its code root).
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
    env = {k: v for k, v in os.environ.items() if k.upper().startswith(("GEPETTO_", "OS_ORGANISM_"))}
    json.dump({"env": env, "argv": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(), **extra},
              open(os.path.join(OUT, "probe.json"), "w"))
def document(status="EVALUATED", root=None, pad=0):
    d = json.load(open(os.path.join(HERE, "fixture.json"), encoding="utf-8"))
    d["started_at"] = now()
    d["environment_id"] = A["--environment"]
    d["status"] = status
    if status == "EVALUATED":
        d["binding"]["environment_id"] = A["--environment"]
        d["binding"]["source_root"] = root or os.path.realpath(os.path.dirname(os.environ["OS_ORGANISM_ROOT"]))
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
    stand_in_at(root.path(), main);
    root
}

/// [`stand_in`] at `root`.
fn stand_in_at(root: &Path, main: &str) {
    let lane = lane_root();
    std::fs::create_dir_all(root.join(r".venv\Scripts")).unwrap();
    for file in [r".venv\pyvenv.cfg", r".venv\Scripts\python.exe"] {
        std::fs::copy(lane.join(file), root.join(file)).unwrap();
    }
    for package in [
        r"os_organism",
        r"os_organism\Epoptis",
        SOURCE_DIRS[0],
        SOURCE_DIRS[1],
    ] {
        std::fs::create_dir_all(root.join(package)).unwrap();
        std::fs::write(root.join(package).join("__init__.py"), "").unwrap();
    }
    let package = root.join(SOURCE_DIRS[0]);
    std::fs::write(package.join("fixture.json"), DATABASE_FIXTURE).unwrap();
    std::fs::write(package.join("__main__.py"), format!("{PRELUDE}{main}\n")).unwrap();
}

/// A real directory junction (`mklink /J`, no elevation), removed on drop:
/// `remove_dir` removes the link itself, never its target's content.
struct Junction(PathBuf);

impl Junction {
    fn new(link: &Path, target: &Path) -> Self {
        let junction = Self(link.to_path_buf());
        junction.point(target);
        junction
    }

    fn point(&self, target: &Path) {
        let status = std::process::Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .arg(&self.0)
            .arg(target)
            .stdout(std::process::Stdio::null())
            .status()
            .unwrap();
        assert!(status.success(), "mklink /J {}", self.0.display());
    }

    fn repoint(&self, target: &Path) {
        std::fs::remove_dir(&self.0).unwrap();
        self.point(target);
    }
}

impl Drop for Junction {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir(&self.0);
    }
}

/// A production-shaped layout under one scratch base: stand-in releases
/// `releases\v1` and `releases\v2` (the same `main`), `current` a junction to
/// `v1`, and production settings bound through `current`. The junction is
/// declared first, so it is removed before its base.
struct Production {
    current: Junction,
    base: tempfile::TempDir,
    scratch: tempfile::TempDir,
}

impl Production {
    fn new(main: &str) -> Self {
        let base = tempfile::tempdir().expect("production base");
        for release in ["v1", "v2"] {
            stand_in_at(&base.path().join("releases").join(release), main);
        }
        let current = Junction::new(
            &base.path().join("current"),
            &base.path().join(r"releases\v1"),
        );
        Self {
            current,
            base,
            scratch: tempfile::tempdir().unwrap(),
        }
    }

    fn release(&self, id: &str) -> PathBuf {
        self.base.path().join("releases").join(id)
    }

    fn settings(&self) -> DatabaseSettings {
        let root = &self.current.0;
        DatabaseSettings {
            launcher_root: root.clone(),
            scratch_dir: self.scratch.path().to_path_buf(),
            own: RootKey::Production,
            own_root: root.clone(),
            instance_dir: DatabaseSettings::instance_dir(
                RootKey::Production,
                root,
                Some(&self.base.path().join("instance")),
            ),
            machine_config: self.base.path().join("observer.local.json"),
            deadline: Duration::from_secs(60),
        }
    }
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
        ("OS_ORGANISM_ROOT", r"D:\Gepetto_Prod\current"),
        ("Gepetto_Instance_Dir", r"D:\Gepetto_Prod\instance"),
        ("gepetto_root", r"D:\Elsewhere"),
        ("Os_Organism_Instance_Dir", r"D:\Elsewhere\instance"),
        ("OS_ORGANISM_SPARK_ENDPOINT", "http://192.0.2.1:9"),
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
    outcome_within(collector, within)
}

fn outcome_within(collector: &mut DatabaseCollector, within: Duration) -> Outcome {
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

/// The envelope drops every ambient `GEPETTO_*` and `OS_ORGANISM_*` (any
/// spelling) and the launcher's removed variables, and sets exactly the own
/// bundle root and the
/// own instance directory: production's `instance_root`, a lane's
/// `<root>\os_organism\config`.
#[test]
fn the_child_environment_binds_the_own_instance_whatever_is_ambient() {
    let own = settings(Path::new(r"D:\Gepetto_Os"), Path::new(r"D:\S"), DEADLINE);
    let env = environment(poisoned(), &own);
    let layout_vars: Vec<(&str, &str)> = env
        .iter()
        .filter(|(n, _)| {
            let upper = n.to_ascii_uppercase();
            upper.starts_with("GEPETTO_") || upper.starts_with("OS_ORGANISM_")
        })
        .map(|(n, v)| (n.as_str(), v.as_str()))
        .collect();
    assert_eq!(
        layout_vars,
        [
            ("OS_ORGANISM_ROOT", r"D:\Gepetto_Os\os_organism"),
            (
                "OS_ORGANISM_INSTANCE_DIR",
                r"D:\Gepetto_Os\os_organism\config"
            )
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
            "OS_ORGANISM_ROOT": own.bundle_root().display().to_string(),
            "OS_ORGANISM_INSTANCE_DIR": own.instance_dir.display().to_string(),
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
            // F207-14: the cause is the last line, however much precedes it.
            "sys.stderr.write('x' * (1 << 20) + '\\nboom\\n')\nsys.exit(1)",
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

/// Production bound through its `current` junction (BL-194a): the collector
/// reports the resolved release directory, and it is accepted; a foreign root
/// is rejected as before. Removing the junction leaves its target intact.
#[test]
fn a_production_root_through_its_pointer_is_accepted_and_a_foreign_one_rejected() {
    for (case, main, accepted) in [
        ("the resolved release", "document()\nsys.exit(0)", true),
        (
            "a foreign root",
            "document(root=r'D:\\Elsewhere')\nsys.exit(0)",
            false,
        ),
    ] {
        let production = Production::new(main);
        let mut collector = DatabaseCollector::new(production.settings());
        let outcome = run_to_end(&mut collector, Duration::from_secs(60));
        match (&outcome, accepted) {
            (Outcome::Observed(facts), true) => {
                assert_eq!(facts.database_rows.len(), 4, "{case}")
            }
            (Outcome::Unobserved(error), false) => {
                assert_eq!(error.code, ObserverErrorCode::ResultRejected, "{case}");
                assert!(
                    error.detail.contains(r"at D:\Elsewhere is not"),
                    "{case}: {}",
                    error.detail
                );
            }
            _ => panic!("{case}: {outcome:?}"),
        }
        let Production { current, base, .. } = production;
        drop(current);
        assert!(
            base.path()
                .join(r"releases\v1")
                .join(SOURCE_DIRS[0])
                .join("__main__.py")
                .is_file(),
            "{case}: the junction's removal left its target"
        );
    }
}

/// `current` repointed to another release between the launch and the
/// evaluation: the result is rejected and the switch named, although the
/// document names the release the run started in and both releases are
/// identical (so the collector identity does not change).
#[test]
fn a_production_root_switched_during_the_run_rejects_the_result() {
    let main = "document()\nwhile not os.path.exists(os.path.join(OUT, 'go')):\n    time.sleep(0.05)\nsys.exit(0)";
    let production = Production::new(main);
    let mut collector = DatabaseCollector::new(production.settings());
    start(&mut collector);
    let end = Instant::now() + Duration::from_secs(30);
    let out = loop {
        if let Ok(entries) = std::fs::read_dir(production.scratch.path())
            && entries.count() > 0
        {
            let out = attempt_out(production.scratch.path());
            if out.join(report::database::RESULT_FILE_NAME).is_file() {
                break out;
            }
        }
        assert!(
            Instant::now() < end,
            "the stand-in never wrote its document"
        );
        std::thread::sleep(Duration::from_millis(50));
    };
    production.current.repoint(&production.release("v2"));
    std::fs::write(out.join("go"), "").unwrap();

    match outcome_within(&mut collector, Duration::from_secs(60)) {
        Outcome::Unobserved(error) => {
            assert_eq!(error.code, ObserverErrorCode::ResultRejected, "{error:?}");
            assert!(
                error
                    .detail
                    .contains("the production root switched during the run")
                    && error.detail.ends_with(r"releases\v2"),
                "{}",
                error.detail
            );
        }
        other => panic!("{other:?}"),
    }
}

/// A lane root bound through a junction is refused at the launch, as the
/// collector's `ALIAS` refuses it: nothing is started.
#[test]
fn a_lane_root_through_a_link_is_refused_at_the_launch() {
    let base = tempfile::tempdir().unwrap();
    stand_in_at(
        &base.path().join("tree"),
        "probe()\ndocument()\nsys.exit(0)",
    );
    let lane = Junction::new(&base.path().join("lane"), &base.path().join("tree"));
    let scratch = tempfile::tempdir().unwrap();
    let mut collector =
        DatabaseCollector::new(settings(&lane.0, scratch.path(), Duration::from_secs(60)));

    match run_to_end(&mut collector, Duration::from_secs(10)) {
        Outcome::Unobserved(error) => {
            assert_eq!(error.code, ObserverErrorCode::CollectionFailed, "{error:?}");
            assert!(
                error
                    .detail
                    .contains("a development root is bound through a link"),
                "{}",
                error.detail
            );
        }
        other => panic!("{other:?}"),
    }
    assert_eq!(
        std::fs::read_dir(scratch.path()).unwrap().count(),
        0,
        "no attempt was made"
    );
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
