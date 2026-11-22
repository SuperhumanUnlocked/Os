//! The Reporter bridge with real processes (a stand-in launcher written per
//! test under a scratch launcher root), real files, and the fixture trimmed
//! from the WO-5-A production report.

use std::io::{BufRead as _, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use sysinfo::{Pid, ProcessesToUpdate, System};

use super::mapping::{host_key, outcomes, target_keys};
use super::report::{Expected, parse};
use super::*;
use crate::state::Store;
use crate::state::freshness::FreshnessPolicy;
use crate::state::model::{
    Applicability, Conformity, DeclaredComparison, Freshness, RowKind, RowState, UpstreamComparison,
};

const FIXTURE: &str = include_str!("fixtures/report.json");
const HOLDER_ENV: &str = "EPOPTIS_OBSERVER_TEST_HOLDER_DIR";

/// The fixture as a run against `root` generated at `at`.
fn fixture(root: &str, at: &str) -> String {
    FIXTURE
        .replace("__GENERATED_AT__", at)
        .replace("__ROOT__", &root.replace('\\', "\\\\"))
}

fn iso(at: Timestamp) -> String {
    format!("{}000+00:00", at.to_string().trim_end_matches('Z'))
}

/// A launcher root whose launcher is `script`, with the identity inputs.
fn stand_in(script: &str) -> tempfile::TempDir {
    let root = tempfile::tempdir().expect("launcher root");
    let reporter = root.path().join(launcher::REPORTER_DIR);
    std::fs::create_dir_all(&reporter).unwrap();
    std::fs::write(reporter.join(launcher::LAUNCHER_SCRIPT), script).unwrap();
    std::fs::write(reporter.join("report.py"), "# reporter\n").unwrap();
    std::fs::create_dir_all(root.path().join(r".venv\Scripts")).unwrap();
    std::fs::write(root.path().join(r".venv\pyvenv.cfg"), "home = C:\\py\n").unwrap();
    root
}

/// PowerShell that reads `--name value` pairs into `$a`.
const ARGS: &str = "$a = @{}; for ($i = 0; $i -lt $args.Count - 1; $i++) { if ($args[$i] -like '--*') { $a[$args[$i]] = $args[$i + 1] } }\n";

fn settings(launcher_root: &Path, scratch: &Path, target: &Path, deadline: Duration) -> Settings {
    let (shell, shell_packaged) = powershell().expect("PowerShell 7");
    Settings {
        launcher_root: launcher_root.to_path_buf(),
        scratch_dir: scratch.to_path_buf(),
        roots: RootSet::new(vec![(RootKey::Lane1, target.to_path_buf())], None),
        instance_root: None,
        deadline,
        shell,
        shell_packaged,
    }
}

fn selection(collector: &mut ReporterCollector) -> Vec<SubjectDescriptor> {
    collector
        .batch_for(&[SubjectKey {
            guard: "uv-world-root".into(),
            physical_id: "lane_1".into(),
        }])
        .iter()
        .map(|key| mapping::descriptor(key, "host-a"))
        .collect()
}

fn run_to_end(collector: &mut ReporterCollector, within: Duration) -> Vec<(SubjectKey, Outcome)> {
    let chosen = selection(collector);
    collector.start(&chosen);
    let end = Instant::now() + within;
    while Instant::now() < end {
        if let Some(outcomes) = collector.poll(None) {
            return outcomes;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    panic!("the collection did not finish within {within:?}");
}

fn codes(outcomes: &[(SubjectKey, Outcome)]) -> Vec<Option<ObserverErrorCode>> {
    outcomes
        .iter()
        .map(|(_, outcome)| match outcome {
            Outcome::Unobserved(error) => Some(error.code),
            _ => None,
        })
        .collect()
}

fn details(outcomes: &[(SubjectKey, Outcome)]) -> String {
    outcomes
        .iter()
        .filter_map(|(_, o)| match o {
            Outcome::Unobserved(e) => Some(e.detail.clone()),
            _ => None,
        })
        .collect::<Vec<_>>()
        .join(" | ")
}

/// Every launcher exit other than 0, and an exit 0 without a result, give
/// every subject of the target an Observer error outcome naming it.
#[test]
fn a_failed_run_gives_every_subject_an_observer_outcome() {
    let target = tempfile::tempdir().unwrap();
    for (exit, code, needle) in [
        (1, ObserverErrorCode::CollectionFailed, "launcher exit 1"),
        (2, ObserverErrorCode::CollectionFailed, "launcher exit 2"),
        (3, ObserverErrorCode::CollectionFailed, "launcher exit 3"),
        (4, ObserverErrorCode::CollectionFailed, "launcher exit 4"),
        (64, ObserverErrorCode::CollectionFailed, "launcher exit 64"),
        (65, ObserverErrorCode::CollectionFailed, "launcher exit 65"),
        (
            66,
            ObserverErrorCode::CollectionFailed,
            "launcher exit 66: FAIL-CLOSED",
        ),
        (0, ObserverErrorCode::ResultRejected, "latest.json"),
    ] {
        let launcher = stand_in(&format!(
            "[Console]::Error.WriteLine('FAIL-CLOSED ({exit})'); exit {exit}\n"
        ));
        let scratch = tempfile::tempdir().unwrap();
        let mut collector = ReporterCollector::new(settings(
            launcher.path(),
            scratch.path(),
            target.path(),
            Duration::from_secs(60),
        ));
        let outcomes = run_to_end(&mut collector, Duration::from_secs(60));
        assert_eq!(
            outcomes.len(),
            7,
            "exit {exit}: the 5 worlds and caddy of lane_1, and the host"
        );
        assert!(
            codes(&outcomes).iter().all(|c| *c == Some(code)),
            "exit {exit}: {outcomes:?}"
        );
        assert!(
            details(&outcomes).contains(needle),
            "exit {exit}: {}",
            details(&outcomes)
        );
    }
}

/// A launcher whose sources change during the run: the result is discarded.
#[test]
fn a_launcher_changed_during_the_run_discards_the_result() {
    let target = tempfile::tempdir().unwrap();
    let fixture_path = target.path().join("fixture.json");
    std::fs::write(&fixture_path, FIXTURE).unwrap();
    let launcher = stand_in(&format!(
        "{ARGS}Add-Content (Join-Path $PSScriptRoot 'report.py') '# changed'\n\
         $t = [IO.File]::ReadAllText('{}').Replace('__GENERATED_AT__', [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.ffffff') + '+00:00').Replace('__ROOT__', $a['--repo-root'].Replace('\\', '\\\\'))\n\
         [IO.File]::WriteAllText((Join-Path $a['--reports-dir'] 'latest.json'), $t)\nexit 0\n",
        fixture_path.display()
    ));
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(60),
    ));
    let outcomes = run_to_end(&mut collector, Duration::from_secs(60));
    assert!(
        codes(&outcomes)
            .iter()
            .all(|c| *c == Some(ObserverErrorCode::LauncherChanged)),
        "{outcomes:?}"
    );
}

/// The same stand-in without the change: a valid result is mapped, and the
/// mapped row values are the values of that run's `latest.json`.
#[test]
fn a_valid_run_is_mapped_with_the_values_of_its_latest_json() {
    let target = tempfile::tempdir().unwrap();
    let fixture_path = target.path().join("fixture.json");
    std::fs::write(&fixture_path, FIXTURE).unwrap();
    let launcher = stand_in(&format!(
        "{ARGS}$t = [IO.File]::ReadAllText('{}').Replace('__GENERATED_AT__', [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ss.ffffff') + '+00:00').Replace('__ROOT__', $a['--repo-root'].Replace('\\', '\\\\'))\n\
         [IO.File]::WriteAllText((Join-Path $a['--reports-dir'] 'latest.json'), $t)\nexit 0\n",
        fixture_path.display()
    ));
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(60),
    ));
    let outcomes = run_to_end(&mut collector, Duration::from_secs(60));
    let written: serde_json::Value = serde_json::from_slice(
        &std::fs::read(
            collector
                .last_attempt
                .clone()
                .unwrap()
                .join(r"reports\latest.json"),
        )
        .unwrap(),
    )
    .unwrap();
    let declaration = &written["observations"][0]["direct_declarations"][0];
    let root = outcomes
        .iter()
        .find(|(k, _)| k.guard == "uv-world-root")
        .map(|(_, o)| o)
        .unwrap();
    let Outcome::Observed(facts) = root else {
        panic!("{root:?}")
    };
    let row = &facts.rows[0];
    assert_eq!(
        (
            row.name.as_str(),
            row.installed.as_ref().map(|f| f.value.as_str()),
            row.declared.as_ref().map(|f| f.value.as_str()),
            row.latest.as_ref().map(|f| f.value.as_str()),
        ),
        (
            declaration["name"].as_str().unwrap(),
            declaration["installed_version"].as_str(),
            declaration["declared_specifier"].as_str(),
            declaration["latest_observed_version"].as_str(),
        )
    );
    assert_eq!(
        facts.installed.as_ref().map(|f| f.value.as_str()),
        written["observations"][0]["installed_version"].as_str()
    );
    // Committed, the older attempt folders go; the last one stays.
    std::fs::create_dir_all(scratch.path().join("attempt-1")).unwrap();
    collector.committed();
    let attempts: Vec<String> = std::fs::read_dir(scratch.path())
        .unwrap()
        .flatten()
        .map(|e| e.file_name().to_string_lossy().into_owned())
        .filter(|n| n.starts_with("attempt-"))
        .collect();
    assert_eq!(attempts.len(), 1, "{attempts:?}");
}

/// Any validation failure rejects the whole result.
#[test]
fn an_invalid_result_is_rejected_whole() {
    let started = Timestamp::now();
    let at = iso(started.plus(Duration::from_millis(5)));
    let finished = started.plus(Duration::from_secs(10));
    let expected = Expected {
        root: r"D:\Prod\current",
        started,
        finished,
    };
    let good = fixture(r"D:\Prod\current", &at);
    assert!(
        parse(good.as_bytes(), &expected).is_ok(),
        "{:?}",
        parse(good.as_bytes(), &expected).err()
    );
    let cases: Vec<(&str, String, &str)> = vec![
        (
            "unknown key",
            good.replacen("\"row_class\"", "\"extra\": 1,\n  \"row_class\"", 1),
            "unknown field",
        ),
        (
            "unknown enum",
            good.replacen(
                "\"comparison_declared\": \"conforms\"",
                "\"comparison_declared\": \"maybe\"",
                1,
            ),
            "unknown variant",
        ),
        (
            "wrong root",
            fixture(r"D:\Gepetto_Os", &at),
            "is not the target",
        ),
        (
            "bad count",
            good.replacen("\"row_count\": 10", "\"row_count\": 11", 1),
            "row_count 11",
        ),
        (
            "not SUCCESS",
            good.replacen("\"status\": \"SUCCESS\"", "\"status\": \"PARTIAL\"", 1),
            "not SUCCESS",
        ),
        (
            "outside the run",
            fixture(r"D:\Prod\current", "2026-01-01T00:00:00.000000+00:00"),
            "outside the run",
        ),
        ("not JSON", "{".into(), "does not parse"),
    ];
    for (name, text, needle) in cases {
        let error = parse(text.as_bytes(), &expected).expect_err(name);
        assert!(error.contains(needle), "{name}: {error}");
    }
}

fn production() -> RootSet {
    RootSet::new(
        vec![
            (RootKey::Production, PathBuf::from(r"D:\Prod\current")),
            (RootKey::Lane1, PathBuf::from(r"D:\Os")),
        ],
        Some(PathBuf::from(r"D:\Prod\tools")),
    )
}

/// One commit of a production collection holds CONFORMS, DRIFT, UNKNOWN,
/// NOT_DECLARED and NOT_APPLICABLE subjects; rows carry the Reporter's
/// verdicts; the subjects are FRESH and clean; a second target's collection
/// keeps every host row once, with one declared verdict per root.
#[test]
fn one_commit_holds_every_state_and_host_rows_stay_once() {
    let roots = production();
    let started = Timestamp::now();
    let at = iso(started);
    let doc = parse(
        fixture(r"D:\Prod\current", &at).as_bytes(),
        &Expected {
            root: r"D:\Prod\current",
            started,
            finished: started.plus(Duration::from_secs(1)),
        },
    )
    .unwrap();
    let dir = tempfile::tempdir().unwrap();
    let mut store = Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, started)
        .unwrap()
        .0;
    let keys = target_keys(&roots, RootKey::Production);
    let descriptors: Vec<SubjectDescriptor> = keys
        .iter()
        .map(|k| mapping::descriptor(k, "host-a"))
        .collect();
    let now = started.plus(Duration::from_secs(2));
    store.begin(&descriptors, now).unwrap();
    let mapped = outcomes(
        &doc,
        RootKey::Production,
        Path::new(r"D:\Prod\current"),
        &keys,
        None,
        now,
    );
    store.complete(&mapped, now).unwrap();
    let current = store.projection().current.clone().unwrap();
    let subject = |guard: &str, env: &str| {
        current
            .subject(&SubjectKey {
                guard: guard.into(),
                physical_id: env.into(),
            })
            .unwrap()
            .clone()
    };
    for (guard, conformity) in [
        ("uv-world-root", Conformity::Conforms),
        ("uv-world-assessment", Conformity::Drift),
        ("uv-world-device-agents", Conformity::Unknown),
        ("cargo-world-observer", Conformity::Conforms),
        ("caddy", Conformity::NotDeclared),
        ("tunnel-client", Conformity::NotDeclared),
    ] {
        let s = subject(guard, "production");
        assert_eq!(s.conformity, conformity, "{guard}");
        assert_eq!((s.freshness, s.dirty), (Freshness::Fresh, false), "{guard}");
    }
    assert_eq!(
        subject("cargo-world-seed", "production").applicability,
        Applicability::NotApplicable
    );
    let crates = subject("cargo-world-observer", "production").rows;
    assert!(
        crates
            .iter()
            .all(|r| r.kind == RowKind::Crate && r.state == RowState::Observed),
        "{crates:?}"
    );
    let caddy = &subject("caddy", "production").rows[0];
    assert_eq!(
        (
            caddy.state,
            caddy.comparison_declared,
            caddy.comparison_upstream
        ),
        (
            RowState::NotDeclared,
            Some(DeclaredComparison::NoDeclaration),
            Some(UpstreamComparison::Behind)
        )
    );
    let host = subject("host", "host");
    assert_eq!(host.freshness, Freshness::Fresh, "judged by its rows");
    let ids: Vec<&str> = host.rows.iter().map(|r| r.row_id.as_str()).collect();
    assert_eq!(ids, ["rust-toolchain", "uv", "winget"]);
    let winget = host.rows.iter().find(|r| r.row_id == "winget").unwrap();
    assert_eq!(winget.state, RowState::Unknown, "a row error is UNKNOWN");
    assert!(winget.reason.is_some());

    // The same rows seen again from lane_1: still once, two roots' verdicts.
    let lane_keys = target_keys(&roots, RootKey::Lane1);
    let lane_doc = parse(
        fixture(r"D:\Os", &at).as_bytes(),
        &Expected {
            root: r"D:\Os",
            started,
            finished: started.plus(Duration::from_secs(1)),
        },
    )
    .unwrap();
    let later = now.plus(Duration::from_secs(1));
    store
        .begin(
            &lane_keys
                .iter()
                .map(|k| mapping::descriptor(k, "host-a"))
                .collect::<Vec<_>>(),
            later,
        )
        .unwrap();
    let previous = store.projection().current.clone();
    let mapped = outcomes(
        &lane_doc,
        RootKey::Lane1,
        Path::new(r"D:\Os"),
        &lane_keys,
        previous.as_ref(),
        later,
    );
    store.complete(&mapped, later).unwrap();
    let current = store.projection().current.clone().unwrap();
    let host = current.subject(&host_key()).unwrap();
    assert_eq!(host.rows.len(), 3, "held once");
    let rust = host
        .rows
        .iter()
        .find(|r| r.row_id == "rust-toolchain")
        .unwrap();
    let roots_seen: Vec<&str> = rust.per_root.iter().map(|e| e.root.as_str()).collect();
    assert_eq!(roots_seen, ["lane_1", "production"]);
}

/// A target none of whose subjects was ever collected is queued once; a
/// collected one is not.
#[test]
fn initial_collection_queues_each_never_collected_target_once() {
    let roots = production();
    let dir = tempfile::tempdir().unwrap();
    let now = Timestamp::now();
    let mut store = Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, now)
        .unwrap()
        .0;
    let initial = crate::runner::initial_targets(&store, &roots);
    let targets: Vec<&str> = initial.iter().map(|k| k.physical_id.as_str()).collect();
    assert_eq!(targets, ["production", "lane_1"]);
    let lane = target_keys(&roots, RootKey::Lane1);
    store
        .begin(
            &lane
                .iter()
                .map(|k| mapping::descriptor(k, "h"))
                .collect::<Vec<_>>(),
            now,
        )
        .unwrap();
    let doc = parse(
        fixture(r"D:\Os", &iso(now)).as_bytes(),
        &Expected {
            root: r"D:\Os",
            started: now,
            finished: now.plus(Duration::from_secs(1)),
        },
    )
    .unwrap();
    let mapped = outcomes(&doc, RootKey::Lane1, Path::new(r"D:\Os"), &lane, None, now);
    store.complete(&mapped, now).unwrap();
    let initial = crate::runner::initial_targets(&store, &roots);
    assert_eq!(
        initial
            .iter()
            .map(|k| k.physical_id.as_str())
            .collect::<Vec<_>>(),
        ["production"]
    );
}

// --- containment, with real process trees ---------------------------------

/// A launcher that starts a non-PowerShell child (`cmd`) that starts a
/// grandchild (`ping`), all waiting.
fn tree_launcher() -> tempfile::TempDir {
    stand_in(&format!(
        "{ARGS}$c = Start-Process cmd -NoNewWindow -PassThru -ArgumentList '/c','ping -n 600 127.0.0.1 > nul'\n\
         Start-Sleep -Seconds 3\nSet-Content (Join-Path $a['--reports-dir'] 'tree.ready') $c.Id\nStart-Sleep 600\n"
    ))
}

/// (pid, start time) of `root` and every descendant.
fn tree_of(root: u32) -> Vec<(u32, u64)> {
    let mut system = System::new().expect("process snapshot");
    system.refresh_processes(ProcessesToUpdate::All, true);
    let mut tree = vec![root];
    let mut index = 0;
    while index < tree.len() {
        let parent = Pid::from_u32(tree[index]);
        for (pid, process) in system.processes() {
            if process.parent() == Some(parent) && !tree.contains(&pid.as_u32()) {
                tree.push(pid.as_u32());
            }
        }
        index += 1;
    }
    tree.iter()
        .filter_map(|pid| {
            system
                .process(Pid::from_u32(*pid))
                .map(|p| (*pid, p.start_time()))
        })
        .collect()
}

fn alive(processes: &[(u32, u64)]) -> Vec<u32> {
    let mut system = System::new().expect("process snapshot");
    system.refresh_processes(ProcessesToUpdate::All, true);
    processes
        .iter()
        .filter(|(pid, started)| {
            system
                .process(Pid::from_u32(*pid))
                .is_some_and(|p| p.start_time() == *started)
        })
        .map(|(pid, _)| *pid)
        .collect()
}

fn wait_for_ready(scratch: &Path) {
    let end = Instant::now() + Duration::from_secs(60);
    while Instant::now() < end {
        let ready = std::fs::read_dir(scratch)
            .into_iter()
            .flatten()
            .flatten()
            .any(|e| e.path().join(r"reports\tree.ready").exists());
        if ready {
            return;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    panic!("the process tree never became ready");
}

fn wait_gone(processes: &[(u32, u64)]) -> Vec<u32> {
    let end = Instant::now() + Duration::from_secs(15);
    loop {
        let left = alive(processes);
        if left.is_empty() || Instant::now() > end {
            return left;
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

/// A tree with grandchildren ends on the deadline, on shutdown (the path
/// Ctrl+C and console close take) and when the process holding the job is
/// killed; an unrelated process survives all three. With the MSIX PowerShell
/// 7 (this host) the non-PowerShell descendants are outside the job: deadline
/// and shutdown still end them (tracking); a killed holder ends only the job.
#[test]
fn every_end_of_a_run_ends_the_whole_tree_and_nothing_else() {
    let target = tempfile::tempdir().unwrap();
    let packaged = powershell().expect("PowerShell 7").1;
    let mut unrelated = Command::new(std::env::var("ComSpec").unwrap_or_else(|_| "cmd.exe".into()))
        .args(["/c", "ping -n 300 127.0.0.1 > nul"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let unrelated_tree: Vec<(u32, u64)> = tree_of(unrelated.id())
        .into_iter()
        .filter(|(pid, _)| *pid == unrelated.id())
        .collect();

    // deadline
    let launcher = tree_launcher();
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(8),
    ));
    let chosen = selection(&mut collector);
    collector.start(&chosen);
    wait_for_ready(scratch.path());
    let tree = tree_of(collector.running_pid().unwrap());
    assert!(tree.len() >= 3, "launcher, child, grandchild: {tree:?}");
    let outside: Vec<u32> = tree
        .iter()
        .map(|(pid, _)| *pid)
        .filter(|pid| collector.contains(*pid) != Some(true))
        .collect();
    if packaged {
        // The MSIX PowerShell 7: its cmd and ping leave the job (the gap the
        // tracking closes for the deadline and shutdown).
        assert!(
            !outside.is_empty(),
            "the packaged shell's children are expected outside the job"
        );
    } else {
        assert_eq!(outside, Vec::<u32>::new(), "every descendant is in the job");
    }
    let end = Instant::now() + Duration::from_secs(60);
    let outcomes = loop {
        if let Some(outcomes) = collector.poll(None) {
            break outcomes;
        }
        assert!(Instant::now() < end, "deadline never reached");
        std::thread::sleep(Duration::from_millis(100));
    };
    assert!(
        codes(&outcomes)
            .iter()
            .all(|c| *c == Some(ObserverErrorCode::CollectionTimedOut))
    );
    assert_eq!(wait_gone(&tree), Vec::<u32>::new(), "deadline");
    if packaged {
        let stats = collector.last_stats().expect("stats");
        assert!(
            stats.tree.outside >= 2,
            "cmd and ping counted outside: {stats:?}"
        );
    }

    // shutdown
    let launcher = tree_launcher();
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(600),
    ));
    let chosen = selection(&mut collector);
    collector.start(&chosen);
    wait_for_ready(scratch.path());
    let tree = tree_of(collector.running_pid().unwrap());
    collector.shutdown();
    assert_eq!(wait_gone(&tree), Vec::<u32>::new(), "shutdown");

    // the holder of the job killed
    let launcher = tree_launcher();
    let scratch = tempfile::tempdir().unwrap();
    let name = format!(
        "{}::holder_child",
        module_path!().trim_start_matches("epoptis_observer::")
    );
    let mut holder = Command::new(std::env::current_exe().unwrap())
        .args([
            name.as_str(),
            "--exact",
            "--ignored",
            "--nocapture",
            "--test-threads=1",
        ])
        .env(
            HOLDER_ENV,
            format!(
                "{}|{}|{}",
                launcher.path().display(),
                scratch.path().display(),
                target.path().display()
            ),
        )
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    let stderr = holder.stderr.take().unwrap();
    let pid: u32 = BufReader::new(stderr)
        .lines()
        .map_while(Result::ok)
        .find_map(|line| {
            line.strip_prefix("LAUNCHER ")
                .map(|p| p.trim().parse().unwrap())
        })
        .expect("holder reports its launcher");
    wait_for_ready(scratch.path());
    let tree = tree_of(pid);
    assert!(tree.len() >= 3, "{tree:?}");
    holder.kill().unwrap();
    holder.wait().unwrap();
    let left = wait_gone(&tree);
    if packaged {
        // Stated gap: an Observer killed outright ends its job, but not the
        // descendants a packaged shell started outside it.
        assert!(
            !left.contains(&pid),
            "the launcher (in the job) ends: {left:?}"
        );
        for survivor in left {
            let _ = Command::new("taskkill")
                .args(["/F", "/PID", &survivor.to_string()])
                .output();
        }
    } else {
        assert_eq!(left, Vec::<u32>::new(), "holder killed");
    }

    assert!(
        alive(&unrelated_tree).contains(&unrelated.id()),
        "the unrelated process survives"
    );
    for (pid, _) in tree_of(unrelated.id()) {
        let _ = Command::new("taskkill")
            .args(["/F", "/PID", &pid.to_string()])
            .output();
    }
    let _ = unrelated.wait();
}

/// The killed holder of the containment test: runs a tree and waits.
#[test]
#[ignore = "the killed process of the containment test; started only by it"]
fn holder_child() {
    let Ok(spec) = std::env::var(HOLDER_ENV) else {
        return;
    };
    let parts: Vec<&str> = spec.split('|').collect();
    let mut collector = ReporterCollector::new(settings(
        Path::new(parts[0]),
        Path::new(parts[1]),
        Path::new(parts[2]),
        Duration::from_secs(600),
    ));
    let chosen = selection(&mut collector);
    collector.start(&chosen);
    eprintln!("LAUNCHER {}", collector.running_pid().unwrap());
    loop {
        std::thread::sleep(Duration::from_secs(3_600));
    }
}
