//! The Reporter bridge with real processes (a stand-in launcher written per
//! test under a scratch launcher root), real files, and a fixture trimmed
//! from a real production report.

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

/// `text` with every row's `observed_at` set to `at`.
fn observed_at(text: &str, at: &str) -> String {
    const KEY: &str = "\"observed_at\": \"";
    let mut out = String::with_capacity(text.len());
    let mut rest = text;
    while let Some(start) = rest.find(KEY) {
        let value = start + KEY.len();
        let end = value + rest[value..].find('"').expect("closing quote");
        out.push_str(&rest[..value]);
        out.push_str(at);
        rest = &rest[end..];
    }
    out.push_str(rest);
    out
}

fn iso(at: Timestamp) -> String {
    format!("{}000+00:00", at.to_string().trim_end_matches('Z'))
}

/// The lane root these tests run in (three levels above this crate).
fn lane_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR"))
        .join(r"..\..\..")
        .canonicalize()
        .expect("lane root")
}

/// A launcher root with a real interpreter (a copy of the lane's venv
/// `python.exe` redirector and its `pyvenv.cfg`) and a stand-in Reporter
/// module whose `__main__` body is `main` (stdlib only); `top` runs at import.
fn stand_in(top: &str, main: &str) -> tempfile::TempDir {
    let root = tempfile::tempdir().expect("launcher root");
    let lane = lane_root();
    std::fs::create_dir_all(root.path().join(r".venv\Scripts")).unwrap();
    std::fs::copy(
        lane.join(r".venv\pyvenv.cfg"),
        root.path().join(r".venv\pyvenv.cfg"),
    )
    .unwrap();
    std::fs::copy(
        lane.join(r".venv\Scripts\python.exe"),
        root.path().join(r".venv\Scripts\python.exe"),
    )
    .unwrap();
    let reporter = root.path().join(launcher::REPORTER_DIR);
    std::fs::create_dir_all(&reporter).unwrap();
    for package in [
        r"os_organism",
        r"os_organism\Epoptis",
        launcher::REPORTER_DIR,
    ] {
        std::fs::write(root.path().join(package).join("__init__.py"), "").unwrap();
    }
    std::fs::write(
        reporter.join(launcher::LAUNCHER_SCRIPT),
        "# stand-in launcher script\n",
    )
    .unwrap();
    let body: String = main.lines().map(|line| format!("    {line}\n")).collect();
    std::fs::write(
        reporter.join("report.py"),
        format!("{PRELUDE}{top}\nif __name__ == \"__main__\":\n{body}"),
    )
    .unwrap();
    root
}

/// Python shared by every stand-in: `A` holds the `--name value` arguments.
const PRELUDE: &str = r#"import json, os, subprocess, sys, time
from datetime import datetime, timezone
A = {}
for i in range(1, len(sys.argv) - 1):
    if sys.argv[i].startswith("--"):
        A[sys.argv[i]] = sys.argv[i + 1]
def write_result(fixture):
    text = open(fixture, encoding="utf-8").read()
    text = text.replace("__GENERATED_AT__", datetime.now(timezone.utc).isoformat())
    text = text.replace("__ROOT__", A["--repo-root"].replace("\\", "\\\\"))
    open(os.path.join(A["--reports-dir"], "latest.json"), "w", encoding="utf-8").write(text)
"#;

fn settings(launcher_root: &Path, scratch: &Path, target: &Path, deadline: Duration) -> Settings {
    Settings {
        launcher_root: launcher_root.to_path_buf(),
        scratch_dir: scratch.to_path_buf(),
        roots: RootSet::new(vec![(RootKey::Lane1, target.to_path_buf())], None),
        instance_root: None,
        deadline,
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

/// The launcher's three preconditions and every Reporter failure give every
/// subject of the target an Observer outcome naming the code (and the path).
#[test]
fn a_failed_precondition_or_run_gives_every_subject_an_observer_outcome() {
    let target = tempfile::tempdir().unwrap();
    type Break = fn(&Path);
    let cases: &[(&str, &str, &str, Break, ObserverErrorCode, &str)] = &[
        (
            "no .venv",
            "",
            "sys.exit(0)",
            |r| std::fs::remove_dir_all(r.join(".venv")).unwrap(),
            ObserverErrorCode::CollectionFailed,
            "precondition 64",
        ),
        (
            "no interpreter",
            "",
            "sys.exit(0)",
            |r| std::fs::remove_file(r.join(r".venv\Scripts\python.exe")).unwrap(),
            ObserverErrorCode::CollectionFailed,
            "precondition 65",
        ),
        (
            "import fails",
            // F207-14: the cause is the last line, however much precedes it.
            "sys.stderr.write('x' * (1 << 20) + '\\n')\nraise ImportError('stand-in broken')",
            "sys.exit(0)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "cannot run os_organism.Epoptis.dependency_reporting.report (exit 1): ImportError: stand-in broken",
        ),
        (
            "exit 1",
            "",
            "sys.exit(1)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "reporter exit 1",
        ),
        (
            "exit 2",
            "",
            "print('MANIFEST REJECTED: x', file=sys.stderr); sys.exit(2)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "reporter exit 2: MANIFEST REJECTED",
        ),
        (
            "exit 3",
            "",
            "sys.exit(3)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "reporter exit 3",
        ),
        (
            "exit 4",
            "",
            "sys.exit(4)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "reporter exit 4",
        ),
        (
            "exit 0, no result",
            "",
            "sys.exit(0)",
            |_| {},
            ObserverErrorCode::ResultRejected,
            "latest.json",
        ),
        // F207-14: both files a run leaves are read within a bound.
        (
            "exit 0, a result of one byte too many",
            "",
            "open(os.path.join(A['--reports-dir'], 'latest.json'), 'wb').truncate((8 << 20) + 1)",
            |_| {},
            ObserverErrorCode::ResultRejected,
            "latest.json is 8388609 bytes > 8388608",
        ),
        (
            "exit 5, a flood on stderr",
            "",
            "sys.stderr.write('first cause\\n' + 'x' * (1 << 20) + 'TAIL'); sys.exit(5)",
            |_| {},
            ObserverErrorCode::CollectionFailed,
            "reporter exit 5: first cause",
        ),
    ];
    for (name, top, main, broken, code, needle) in cases {
        let launcher = stand_in(top, main);
        broken(launcher.path());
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
            "{name}: the 5 worlds and caddy of lane_1, and the host"
        );
        assert!(
            codes(&outcomes).iter().all(|c| *c == Some(*code)),
            "{name}: {outcomes:?}"
        );
        assert!(
            details(&outcomes).contains(needle),
            "{name}: {}",
            details(&outcomes)
        );
    }
}

/// F207-14: of a failed child's stderr only the end is read, and its last line
/// with text is the diagnostic.
#[test]
fn the_last_stderr_line_is_read_within_a_bound() {
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("stderr.txt");
    assert_eq!(stderr_last_line(&path), "", "no file");
    let flood = "x".repeat(1 << 20);
    for (text, expected) in [
        ("first\r\n  the cause \r\n \r\n".to_string(), "the cause"),
        (format!("first\n{flood}\nthe cause\n"), "the cause"),
        (" \n".to_string(), ""),
    ] {
        std::fs::write(&path, text).unwrap();
        assert_eq!(stderr_last_line(&path), expected);
    }
    std::fs::write(&path, format!("HEAD{flood}TAIL")).unwrap();
    let line = stderr_last_line(&path);
    assert!(line.len() == 64 << 10 && line.ends_with("TAIL"));
}

/// The Reporter runs with the Observer's environment minus the launcher's
/// removed variables plus PYTHONDONTWRITEBYTECODE=1 (a real child reports
/// what it got); an unrelated variable is inherited.
#[test]
fn the_reporter_gets_the_launchers_environment() {
    for (name, value) in [
        ("PYTHONPATH", r"C:\nowhere"),
        ("PYTHONHOME", r"C:\nowhere"),
        ("PYTHONSTARTUP", r"C:\nowhere\start.py"),
        ("VIRTUAL_ENV", r"C:\nowhere"),
        ("UV_PROJECT", r"C:\nowhere"),
        ("UV_PROJECT_ENVIRONMENT", r"C:\nowhere"),
        ("PYTHONDONTWRITEBYTECODE", "0"),
        ("EPOPTIS_TEST_UNRELATED", "kept"),
    ] {
        // SAFETY: nextest runs this test alone in its own process.
        unsafe { std::env::set_var(name, value) };
    }
    let launcher = stand_in(
        "",
        "json.dump(dict(os.environ), open(os.path.join(A['--reports-dir'], 'env.json'), 'w'))\nsys.exit(0)",
    );
    let target = tempfile::tempdir().unwrap();
    let scratch = tempfile::tempdir().unwrap();
    let mut collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(60),
    ));
    run_to_end(&mut collector, Duration::from_secs(60));
    let seen: std::collections::BTreeMap<String, String> = serde_json::from_slice(
        &std::fs::read(
            collector
                .last_attempt
                .clone()
                .unwrap()
                .join(r"reports\env.json"),
        )
        .unwrap(),
    )
    .unwrap();
    let upper: std::collections::BTreeMap<String, String> = seen
        .into_iter()
        .map(|(k, v)| (k.to_uppercase(), v))
        .collect();
    // The last removed variable, PYTHONDONTWRITEBYTECODE, is set again (SET_VARIABLE).
    for removed in &launcher::REMOVED_VARIABLES[..6] {
        assert!(!upper.contains_key(*removed), "{removed} was removed");
    }
    assert_eq!(
        upper.get("PYTHONDONTWRITEBYTECODE").map(String::as_str),
        Some("1")
    );
    assert_eq!(
        upper.get("EPOPTIS_TEST_UNRELATED").map(String::as_str),
        Some("kept")
    );
}

/// The Observer's start of the Reporter is bound to the operator's launcher
/// script: the interpreter path, the module, the removed variables and the set
/// one must be the script's.
#[test]
fn the_direct_start_matches_the_launcher_script() {
    let script = std::fs::read_to_string(
        lane_root()
            .join(launcher::REPORTER_DIR)
            .join(launcher::LAUNCHER_SCRIPT),
    )
    .expect("launcher script");
    let quoted = |line: &str| -> Vec<String> {
        line.split('\'')
            .skip(1)
            .step_by(2)
            .map(str::to_string)
            .collect()
    };
    let line = |needle: &str| {
        script
            .lines()
            .find(|l| l.trim_start().starts_with(needle))
            .unwrap_or_else(|| panic!("no line {needle:?}"))
    };
    assert_eq!(
        quoted(line("$venvDir = Join-Path $repoRoot")),
        [launcher::VENV_DIR]
    );
    assert_eq!(
        quoted(line("$python = Join-Path $venvDir")),
        [launcher::INTERPRETER]
    );
    assert_eq!(quoted(line("$module = ")), [launcher::MODULE]);
    let removed = script
        .lines()
        .find(|l| l.trim_start().starts_with("foreach ($name in ") && l.contains("'PYTHONPATH'"))
        .expect("the removal loop");
    assert_eq!(quoted(removed), launcher::REMOVED_VARIABLES);
    let set: Vec<&str> = script
        .lines()
        .filter(|l| l.trim_start().starts_with("$env:"))
        .collect();
    assert_eq!(
        set,
        [format!(
            "$env:{} = '{}'",
            launcher::SET_VARIABLE.0,
            launcher::SET_VARIABLE.1
        )],
        "exactly one variable set"
    );
    assert!(
        script.contains("Push-Location -LiteralPath $repoRoot"),
        "cwd = the root"
    );
    assert!(
        script.contains("& $python -c \"import $module\""),
        "the import preflight"
    );
    assert!(
        script.contains("& $python -m $module @reportArgs"),
        "the module run"
    );
}

/// A Reporter whose sources change during the run: the result is discarded.
#[test]
fn a_launcher_changed_during_the_run_discards_the_result() {
    let target = tempfile::tempdir().unwrap();
    let fixture_path = target.path().join("fixture.json");
    std::fs::write(&fixture_path, FIXTURE).unwrap();
    let main = format!(
        "open(os.path.join(os.path.dirname(__file__), 'manifest.yaml'), 'a').write('# changed')\nwrite_result(r'{}')\nsys.exit(0)",
        fixture_path.display()
    );
    let launcher = stand_in("", &main);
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

/// A valid run is mapped, and the mapped row values are the values of that
/// run's `latest.json`.
#[test]
fn a_valid_run_is_mapped_with_the_values_of_its_latest_json() {
    let target = tempfile::tempdir().unwrap();
    let fixture_path = target.path().join("fixture.json");
    std::fs::write(&fixture_path, FIXTURE).unwrap();
    let launcher = stand_in(
        "",
        &format!("write_result(r'{}')\nsys.exit(0)", fixture_path.display()),
    );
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

    // The cargo contract, from the producer's own faulted and read projects.
    use serde_json::{Value, json};
    let cargo = |change: &dyn Fn(&mut Value, &mut Value)| {
        let mut raw: Value = serde_json::from_str(
            &CARGO_FIXTURE
                .replace("__GENERATED_AT__", &at)
                .replace("__ROOT__", r"D:\\Prod\\current"),
        )
        .unwrap();
        let rows = raw["observations"].as_array_mut().unwrap();
        let take = |rows: &mut Vec<Value>, id: &str| {
            let row = rows.iter_mut().find(|row| row["id"] == id).unwrap();
            row["cargo_state"].take()
        };
        let mut faulted = take(rows, "cargo-world-seed");
        let mut read = take(rows, "cargo-world-observer");
        change(&mut faulted, &mut read);
        for row in rows {
            match row["id"].as_str().unwrap() {
                "cargo-world-seed" => row["cargo_state"] = faulted.take(),
                "cargo-world-observer" => row["cargo_state"] = read.take(),
                _ => {}
            }
        }
        parse(raw.to_string().as_bytes(), &expected)
    };
    assert!(cargo(&|_, _| {}).is_ok(), "{:?}", cargo(&|_, _| {}).err());
    type Change = fn(&mut Value, &mut Value);
    let beside = "a cargo fault beside";
    let cases: [(&str, Change, &str); 11] = [
        (
            "text fault",
            |f, _| f["fault"] = json!("broken"),
            "CargoFault",
        ),
        (
            "unknown fault field",
            |f, _| f["fault"]["line"] = json!(1),
            "unknown field",
        ),
        (
            "fault without a reason",
            |f, _| f["fault"] = json!({"file": "Cargo.lock"}),
            "missing field `reason`",
        ),
        (
            "fault reason not text",
            |f, _| f["fault"]["reason"] = json!(null),
            "invalid type",
        ),
        (
            "fault, inapplicable",
            |f, _| f["applicability"] = json!("not-applicable"),
            beside,
        ),
        ("fault, state", |f, _| f["state"] = json!({}), beside),
        (
            "fault, cache",
            |f, _| f["cache_population"] = json!({}),
            beside,
        ),
        ("fault, crates", |f, _| f["crates"] = json!([]), beside),
        (
            "no requirement key",
            |_, r| {
                r["crates"][1]
                    .as_object_mut()
                    .unwrap()
                    .remove("requirement");
            },
            "missing field `requirement`",
        ),
        (
            "requirement not text",
            |_, r| r["crates"][1]["requirement"] = json!(1),
            "invalid type",
        ),
        (
            "a compared crate without a requirement",
            |_, r| r["crates"][0]["requirement"] = json!(null),
            "crate serde is compared but declares no requirement",
        ),
    ];
    for (name, change, needle) in cases {
        let error = cargo(&change).expect_err(name);
        assert!(error.contains(needle), "{name}: {error}");
    }
}

/// A report the Python producer generated (BL-207 AP-1d: `generate_report`
/// over a project without its `Cargo.lock`, one with path and git
/// declarations with and without a version, and a winget row answered by a
/// recorded listing that offers nothing for it).
const CARGO_FIXTURE: &str = include_str!("fixtures/report-cargo.json");

/// One unreadable Cargo project leaves only its own subject unobserved, with
/// the file and reason; the other project and the host row are mapped, and a
/// declaration without a version yields no declared fact.
#[test]
fn a_cargo_fault_and_versionless_crates_leave_their_peers_observed() {
    let started = Timestamp::now();
    let doc = parse(
        CARGO_FIXTURE
            .replace("__GENERATED_AT__", &iso(started))
            .replace("__ROOT__", r"D:\\Prod\\current")
            .as_bytes(),
        &Expected {
            root: r"D:\Prod\current",
            started,
            finished: started.plus(Duration::from_secs(1)),
        },
    )
    .unwrap();
    let key = |guard: &str| SubjectKey {
        guard: guard.into(),
        physical_id: "production".into(),
    };
    let mapped = outcomes(
        &doc,
        RootKey::Production,
        Path::new(r"D:\Prod\current"),
        &[
            key("cargo-world-seed"),
            key("cargo-world-observer"),
            host_key(),
        ],
        None,
        started,
    );
    let Outcome::Unobserved(error) = &mapped[0].1 else {
        panic!("{:?}", mapped[0].1)
    };
    assert_eq!(error.code, ObserverErrorCode::NotReported);
    assert!(
        error
            .detail
            .contains("cargo-world-seed: Cargo project not read: [Cargo.lock] file not found"),
        "{error:?}"
    );
    let Outcome::Observed(facts) = &mapped[1].1 else {
        panic!("{:?}", mapped[1].1)
    };
    let crates: Vec<_> = facts
        .rows
        .iter()
        .map(|r| {
            (
                r.name.as_str(),
                r.declared.as_ref().map(|f| f.value.as_str()),
                r.state,
                r.reason.is_some(),
            )
        })
        .collect();
    assert_eq!(
        crates,
        [
            ("serde", Some("1.0.229"), RowState::Observed, false),
            ("local-util", None, RowState::NotApplicable, true),
            ("forked", None, RowState::NotApplicable, true),
            ("pinned", Some("0.3"), RowState::NotApplicable, true),
        ]
    );
    let Outcome::Observed(host) = &mapped[2].1 else {
        panic!("{:?}", mapped[2].1)
    };
    let git = host.rows.iter().find(|r| r.row_id == "git").unwrap();
    assert_eq!(
        (git.state, git.reason.as_deref()),
        (RowState::Observed, None)
    );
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
    // The rows observed at this run's start: the fixture's own observation
    // times (2026-11-22) passed the 8-day upstream expiry on 2026-11-30.
    let mut text: serde_json::Value =
        serde_json::from_str(&observed_at(&fixture(r"D:\Prod\current", &at), &at)).unwrap();
    // A healthy winget-managed host row for which winget lists no offer.
    let uv = text["observations"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|row| row["id"] == "uv")
        .unwrap();
    uv["latest_observed_version"] = serde_json::Value::Null;
    uv["comparison_upstream"] = "unknown".into();
    uv["observation_status"] = "source-unavailable".into();
    uv["upstream_note"] = "NO_UPDATE_OFFERED".into();
    let doc = parse(
        text.to_string().as_bytes(),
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
    // World checks: the run's `world_state` verbatim (without evidence) for
    // every uv world, whatever its verdicts; none for any other subject.
    let raw: serde_json::Value = serde_json::from_str(&fixture(r"D:\Prod\current", &at)).unwrap();
    let stated = |guard: &str| {
        let row = raw["observations"]
            .as_array()
            .unwrap()
            .iter()
            .find(|row| row["id"] == guard)
            .unwrap();
        let world = &row["world_state"];
        world.is_object().then(|| {
            serde_json::json!(
                ["lock_currency", "environment", "interpreter_conformity"]
                    .iter()
                    .map(|name| {
                        let check = &world[*name];
                        (
                            (*name).to_string(),
                            serde_json::json!({
                                "check": check["check"],
                                "verdict": check["verdict"],
                                "observation_status": check["observation_status"],
                                "detail": check["detail"],
                            }),
                        )
                    })
                    .collect::<serde_json::Map<_, _>>()
            )
        })
    };
    for (guard, kind) in [
        ("uv-world-root", "all conform"),
        ("uv-world-assessment", "one violates"),
        ("uv-world-device-agents", "unknown"),
        ("cargo-world-observer", "not a uv world"),
        ("cargo-world-seed", "not applicable"),
        ("caddy", "a tool"),
    ] {
        let kept = subject(guard, "production")
            .world_checks
            .map(|checks| serde_json::to_value(checks).unwrap());
        assert_eq!(kept, stated(guard), "{guard} ({kind})");
    }
    assert!(
        stated("uv-world-assessment")
            .unwrap()
            .to_string()
            .contains("violates")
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
    assert_eq!(
        (
            winget.state,
            winget.reason.as_deref(),
            winget.comparison_upstream,
            winget.per_root[0].state
        ),
        (
            RowState::Observed,
            None,
            Some(UpstreamComparison::Unknown),
            RowState::NotDeclared
        ),
        "an unavailable upstream is no UNKNOWN"
    );
    let uv = host.rows.iter().find(|r| r.row_id == "uv").unwrap();
    assert_eq!(
        (
            uv.state,
            uv.reason.as_deref(),
            uv.installed.is_some(),
            uv.latest.is_none(),
            uv.comparison_upstream
        ),
        (
            RowState::Observed,
            None,
            true,
            true,
            Some(UpstreamComparison::Unknown)
        ),
        "no offer is neither a failure nor a latest version"
    );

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

/// A report the Python producer generated (BL-207 AP-1a: the real manifest's
/// winget -> node -> npm -> git-mcp-server rows, real host probes, upstreams
/// offline) with the new acquisition kind `bundled`.
const BUNDLED_FIXTURE: &str = include_str!("fixtures/report-bundled.json");

/// The producer's `bundled` npm row parses unchanged and joins the host
/// subject like any other host row: once per (row, location), its manager
/// edge to node intact, one declared verdict per root after a second root's
/// collection. Fails if the contract refuses the new vocabulary value or if
/// the host grouping drops or duplicates the Node.js chain.
#[test]
fn a_producer_bundled_row_parses_and_groups_once_per_host() {
    let roots = production();
    let started = Timestamp::now();
    let at = iso(started);
    let document = |root: &str| {
        let text = observed_at(
            &BUNDLED_FIXTURE
                .replace("__GENERATED_AT__", &at)
                .replace("__ROOT__", &root.replace('\\', "\\\\")),
            &at,
        );
        parse(
            text.as_bytes(),
            &Expected {
                root,
                started,
                finished: started.plus(Duration::from_secs(1)),
            },
        )
        .unwrap()
    };
    let doc = document(r"D:\Prod\current");
    let npm = doc.observations.iter().find(|r| r.id == "npm").unwrap();
    assert_eq!(
        (npm.acquisition_kind.as_str(), npm.manager_ref.as_deref()),
        ("bundled", Some("node"))
    );
    let dir = tempfile::tempdir().unwrap();
    let mut store = Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, started)
        .unwrap()
        .0;
    let mut previous = None;
    for (offset, env, root) in [
        (2, RootKey::Production, r"D:\Prod\current"),
        (3, RootKey::Lane1, r"D:\Os"),
    ] {
        let keys = target_keys(&roots, env);
        let now = started.plus(Duration::from_secs(offset));
        store
            .begin(
                &keys
                    .iter()
                    .map(|k| mapping::descriptor(k, "host-a"))
                    .collect::<Vec<_>>(),
                now,
            )
            .unwrap();
        let mapped = outcomes(
            &document(root),
            env,
            Path::new(root),
            &keys,
            previous.as_ref(),
            now,
        );
        store.complete(&mapped, now).unwrap();
        previous = store.projection().current.clone();
    }
    let current = previous.unwrap();
    let host = current.subject(&host_key()).unwrap();
    let ids: Vec<&str> = host.rows.iter().map(|r| r.row_id.as_str()).collect();
    assert_eq!(
        ids,
        ["git-mcp-server", "node", "npm", "winget"],
        "held once"
    );
    let npm = host.rows.iter().find(|r| r.row_id == "npm").unwrap();
    let roots_seen: Vec<&str> = npm.per_root.iter().map(|e| e.root.as_str()).collect();
    assert_eq!(roots_seen, ["lane_1", "production"]);
    assert_eq!(
        (npm.state, npm.reason.as_deref(), npm.comparison_upstream),
        (RowState::Observed, None, Some(UpstreamComparison::Unknown)),
        "no upstream of its own is no failure"
    );
}

/// The fixture's production document with one row changed by `change`, mapped
/// for the subject `guard`: its first row and its conformity.
fn mapped_with(
    guard: &str,
    change: impl Fn(&mut serde_json::Value),
) -> (crate::state::model::DependencyRow, Conformity) {
    let started = Timestamp::now();
    let mut raw: serde_json::Value =
        serde_json::from_str(&fixture(r"D:\Prod\current", &iso(started))).unwrap();
    let row = raw["observations"]
        .as_array_mut()
        .unwrap()
        .iter_mut()
        .find(|row| row["id"] == guard)
        .unwrap();
    change(row);
    let doc = parse(
        raw.to_string().as_bytes(),
        &Expected {
            root: r"D:\Prod\current",
            started,
            finished: started.plus(Duration::from_secs(1)),
        },
    )
    .unwrap();
    let key = SubjectKey {
        guard: guard.into(),
        physical_id: "production".into(),
    };
    let mapped = outcomes(
        &doc,
        RootKey::Production,
        Path::new(r"D:\Prod\current"),
        &[key],
        None,
        started,
    );
    let Outcome::Observed(facts) = &mapped[0].1 else {
        panic!("{guard}: {:?}", mapped[0].1)
    };
    (facts.rows[0].clone(), facts.conformity)
}

/// Row states follow the declared comparison only: declared
/// verdict x upstream availability x installed fact (a declaration absent is
/// `no-declaration`). The upstream never makes a row UNKNOWN; it leaves
/// `latest` empty and `comparison_upstream` unknown. Packages and crates rest
/// on their installed (locked) fact.
#[test]
fn row_states_follow_the_declared_comparison_only() {
    use serde_json::json;
    let upstream_ok = json!({"latest_observed_version": "9.9.9", "comparison_upstream": "behind",
                             "upstream_error": null, "observation_status": "ok"});
    let upstream_gone = json!({"latest_observed_version": null, "comparison_upstream": "unknown",
                               "upstream_error": "registry did not answer",
                               "observation_status": "source-unavailable"});
    let probe_failed = json!({"installed_version": null, "installed_probe_error": "binary not found",
                              "observation_status": "source-unavailable"});
    let merge = |row: &mut serde_json::Value, patch: &serde_json::Value| {
        for (k, v) in patch.as_object().unwrap() {
            row[k] = v.clone();
        }
    };
    // (declared verdict, state with the installed fact, subject conformity)
    let table = [
        ("conforms", RowState::Conforms, Conformity::Conforms),
        ("violates", RowState::Drift, Conformity::Drift),
        (
            "no-declaration",
            RowState::NotDeclared,
            Conformity::NotDeclared,
        ),
        ("unknown", RowState::Unknown, Conformity::Unknown),
    ];
    for (verdict, state, conformity) in table {
        for (upstream, patch) in [
            ("upstream ok", &upstream_ok),
            ("upstream unavailable", &upstream_gone),
        ] {
            for installed in [true, false] {
                let case = format!("{verdict}, {upstream}, installed {installed}");
                let (row, subject) = mapped_with("caddy", |row| {
                    row["comparison_declared"] = json!(verdict);
                    row["comparison_declared_reasons"] = json!([]);
                    merge(row, patch);
                    if !installed {
                        merge(row, &probe_failed);
                    }
                });
                let expected = if installed {
                    (state, conformity)
                } else {
                    (RowState::Unknown, Conformity::Unknown)
                };
                assert_eq!((row.state, subject), expected, "{case}");
                assert_eq!(
                    row.reason.as_deref(),
                    match (installed, verdict) {
                        (false, _) => Some("binary not found"),
                        (true, "unknown") =>
                            Some("the declared comparison could not be established"),
                        _ => None,
                    },
                    "{case}"
                );
                if upstream == "upstream unavailable" {
                    assert_eq!(
                        (row.latest.is_none(), row.comparison_upstream),
                        (true, Some(UpstreamComparison::Unknown)),
                        "{case}"
                    );
                }
            }
        }
    }
    // F207-11: a manager that did not answer costs the upstream side only,
    // unless the installed fact is missing too.
    let manager_failed = json!({"latest_observed_version": null, "comparison_upstream": "unknown",
                                "upstream_error": "winget exited 1",
                                "observation_status": "manager-failed"});
    for (case, change, state, conformity, reason) in [
        (
            "installed",
            json!({"comparison_declared": "conforms"}),
            RowState::Conforms,
            Conformity::Conforms,
            "manager-failed: winget exited 1",
        ),
        (
            "installed, declared unknown",
            json!({"comparison_declared": "unknown", "comparison_declared_reasons": ["no anchor"]}),
            RowState::Unknown,
            Conformity::Unknown,
            "no anchor; manager-failed: winget exited 1",
        ),
        (
            "no installed version",
            json!({"installed_version": null, "comparison_declared": "conforms"}),
            RowState::Unknown,
            Conformity::Unknown,
            "manager-failed: winget exited 1",
        ),
        (
            "probe failed",
            json!({"installed_probe_error": "binary not found", "comparison_declared": "conforms"}),
            RowState::Unknown,
            Conformity::Unknown,
            "manager-failed: binary not found",
        ),
    ] {
        let (row, subject) = mapped_with("caddy", |row| {
            merge(row, &manager_failed);
            merge(row, &change);
        });
        assert_eq!(
            (row.state, subject, row.reason.as_deref()),
            (state, conformity, Some(reason)),
            "manager-failed, {case}"
        );
        assert!(row.latest.is_none(), "manager-failed, {case}");
        assert_eq!(
            row.installed.is_some(),
            case != "no installed version",
            "manager-failed, {case}"
        );
    }

    // (case, change to the first declaration, state)
    let package = |declaration: serde_json::Value| {
        mapped_with("uv-world-root", move |row| {
            merge(&mut row["direct_declarations"][0], &declaration);
        })
        .0
    };
    for (case, declaration, state) in [
        ("installed, upstream ok", json!({}), RowState::Observed),
        (
            "installed, upstream unavailable",
            upstream_gone.clone(),
            RowState::Observed,
        ),
        (
            "not installed, expected",
            json!({"installed_version": null, "observation_status": "source-unavailable",
                   "comparison_upstream": "unknown", "upstream_error": "declared but not installed"}),
            RowState::Unknown,
        ),
        (
            "not expected",
            json!({"expected_installed": false}),
            RowState::NotApplicable,
        ),
    ] {
        let row = package(declaration);
        assert_eq!(
            (row.kind, row.state),
            (RowKind::Package, state),
            "package {case}"
        );
        assert!(row.declared.is_some(), "package {case}: declared kept");
    }
    for (case, krate, state) in [
        ("locked, upstream ok", json!({}), RowState::Observed),
        (
            "locked, upstream unavailable",
            json!({"status": "unknown", "latest": null, "comparison": "unknown",
                   "reason": "crates.io did not answer"}),
            RowState::Observed,
        ),
        (
            "not locked",
            json!({"status": "unknown", "locked": null, "locked_all": [], "latest": null,
                   "comparison": null, "reason": "not locked as a crates.io package in Cargo.lock"}),
            RowState::Unknown,
        ),
    ] {
        let (row, _) = mapped_with("cargo-world-observer", |row| {
            merge(&mut row["cargo_state"]["crates"][0], &krate);
        });
        assert_eq!(
            (row.kind, row.state),
            (RowKind::Crate, state),
            "crate {case}"
        );
        assert_eq!(
            row.reason.as_deref(),
            krate["reason"].as_str(),
            "crate {case}"
        );
    }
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

/// A Reporter that starts a child (`cmd`) that starts a grandchild (`ping`),
/// all waiting.
fn tree_launcher() -> tempfile::TempDir {
    stand_in(
        "",
        "subprocess.Popen(['cmd', '/c', 'ping -n 600 127.0.0.1 > nul'])\ntime.sleep(3)\nopen(os.path.join(A['--reports-dir'], 'tree.ready'), 'w').write('ready')\ntime.sleep(600)",
    )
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

/// The processes of `processes` still alive after at most 15 s, each as
/// `<pid> <image>`, so a failing assertion names the surviving images.
fn wait_gone(processes: &[(u32, u64)]) -> Vec<String> {
    let end = Instant::now() + Duration::from_secs(15);
    loop {
        let left = alive(processes);
        if left.is_empty() || Instant::now() > end {
            let mut system = System::new().expect("process snapshot");
            system.refresh_processes(ProcessesToUpdate::All, true);
            return left
                .iter()
                .map(|pid| {
                    let image = system
                        .process(Pid::from_u32(*pid))
                        .map(|p| p.name().to_string_lossy().into_owned())
                        .unwrap_or_else(|| "<ended meanwhile>".into());
                    format!("{pid} {image}")
                })
                .collect();
        }
        std::thread::sleep(Duration::from_millis(200));
    }
}

/// A tree with grandchildren (python → cmd → ping) runs wholly in the job,
/// and ends on the deadline, on shutdown (the path Ctrl+C and console close
/// take) and when the process holding the job is killed; an unrelated process
/// survives all three.
#[test]
fn every_end_of_a_run_ends_the_whole_tree_and_nothing_else() {
    let target = tempfile::tempdir().unwrap();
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
        Duration::from_secs(10),
    ));
    let chosen = selection(&mut collector);
    collector.start(&chosen);
    wait_for_ready(scratch.path());
    let tree = tree_of(collector.running_pid().unwrap());
    assert!(tree.len() >= 3, "python, cmd, ping: {tree:?}");
    let outside: Vec<u32> = tree
        .iter()
        .map(|(pid, _)| *pid)
        .filter(|pid| collector.contains(*pid) != Some(true))
        .collect();
    assert_eq!(outside, Vec::<u32>::new(), "every descendant is in the job");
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
    assert_eq!(
        wait_gone(&tree),
        Vec::<String>::new(),
        "deadline: surviving processes"
    );
    let stats = collector.last_stats().expect("stats");
    assert_eq!(stats.tree.outside, 0, "measured in the job: {stats:?}");
    assert!(
        stats
            .tree
            .images
            .iter()
            .any(|i| i.image.eq_ignore_ascii_case("ping.exe")),
        "{stats:?}"
    );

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
    assert_eq!(
        wait_gone(&tree),
        Vec::<String>::new(),
        "shutdown: surviving processes"
    );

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
            line.strip_prefix("REPORTER ")
                .map(|p| p.trim().parse().unwrap())
        })
        .expect("holder reports its reporter");
    wait_for_ready(scratch.path());
    let tree = tree_of(pid);
    assert!(tree.len() >= 3, "{tree:?}");
    holder.kill().unwrap();
    holder.wait().unwrap();
    assert_eq!(
        wait_gone(&tree),
        Vec::<String>::new(),
        "holder killed: surviving processes"
    );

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
    eprintln!("REPORTER {}", collector.running_pid().unwrap());
    loop {
        std::thread::sleep(Duration::from_secs(3_600));
    }
}

// --- The Database Guard's result document ------------------------------------

const DATABASE_FIXTURE: &str = include_str!("fixtures/database-result.json");

fn database_expected() -> report::database::Expected<'static> {
    report::database::Expected {
        environment_id: "lane_1",
        root: r"D:\Gepetto_Os",
        started: Timestamp::parse("2026-11-30T12:22:26.000Z").unwrap(),
        finished: Timestamp::parse("2026-11-30T12:22:28.000Z").unwrap(),
    }
}

/// The collector's real document (a synthetic lane, one store unreadable)
/// parses, and maps to one Observed outcome: a row per store, the unreadable
/// one without observed facts, UNKNOWN, with its error; the others with their
/// verdict and observation time.
#[test]
fn a_database_result_is_read_and_mapped_per_store() {
    let now = Timestamp::parse("2026-11-30T12:23:00.000Z").unwrap();
    let document = report::database::parse(DATABASE_FIXTURE.as_bytes(), &database_expected())
        .expect("the collector's document parses");
    let Outcome::Observed(facts) = mapping::database_outcome(&document, now) else {
        panic!("an EVALUATED document is Observed");
    };
    let rows: Vec<(&str, Conformity, bool, bool)> = facts
        .database_rows
        .iter()
        .map(|r| {
            (
                r.role.as_str(),
                r.conformity,
                r.observed_at.is_some(),
                r.error.is_some(),
            )
        })
        .collect();
    assert_eq!(
        rows,
        vec![
            ("registry", Conformity::Conforms, true, false),
            ("governance", Conformity::Conforms, true, false),
            ("access", Conformity::Unknown, false, true),
            ("assessment", Conformity::Conforms, true, false),
        ]
    );
    assert!(facts.installed.is_none() && facts.rows.is_empty() && facts.world_checks.is_none());
    let binding = &facts.database_rows[0].binding;
    assert!(
        binding.starts_with("lane_1|sha256:")
            && facts.database_rows.iter().all(|r| &r.binding == binding)
    );
}

/// A document is rejected whole, as the Reporter's is: oversized (before it is
/// parsed), malformed, of another shape, schema, version or guard, of another
/// environment or root (foreign), a role twice (duplicate), outside the run,
/// or with an inconsistent status. A REFUSED one is no facts: an Observer error.
#[test]
fn a_database_result_is_rejected_whole_or_refused_without_facts() {
    let expected = database_expected();
    let doc = || -> serde_json::Value { serde_json::from_str(DATABASE_FIXTURE).unwrap() };
    let mut oversized = DATABASE_FIXTURE.as_bytes().to_vec();
    oversized.resize(report::database::MAX_RESULT_BYTES + 1, b' ');
    let cases: Vec<(&str, Vec<u8>)> = vec![
        ("oversized", oversized),
        ("malformed", b"{\"schema\": ".to_vec()),
        ("unknown key", {
            let mut d = doc();
            d["extra"] = 1.into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("version", {
            let mut d = doc();
            d["schema_version"] = 2.into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("guard", {
            let mut d = doc();
            d["guard"] = "dependency".into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("foreign environment", {
            let mut d = doc();
            d["environment_id"] = "lane_2".into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("foreign root", {
            let mut d = doc();
            d["binding"]["source_root"] = r"D:\Elsewhere".into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("duplicate role", {
            let mut d = doc();
            let first = d["stores"][0].clone();
            d["stores"].as_array_mut().unwrap().push(first);
            serde_json::to_vec(&d).unwrap()
        }),
        ("outside the run", {
            let mut d = doc();
            d["finished_at"] = "2026-11-30T13:00:00+00:00".into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("refused with stores", {
            let mut d = doc();
            d["status"] = "REFUSED".into();
            serde_json::to_vec(&d).unwrap()
        }),
        ("unknown store without error", {
            let mut d = doc();
            d["stores"][2]["presence"] = "unknown".into();
            d["stores"][2]["error"] = serde_json::Value::Null;
            serde_json::to_vec(&d).unwrap()
        }),
    ];
    for (what, bytes) in cases {
        assert!(
            report::database::parse(&bytes, &expected).is_err(),
            "{what} must be rejected"
        );
    }

    let mut refused = doc();
    refused["status"] = "REFUSED".into();
    refused["binding"] = serde_json::Value::Null;
    refused["stores"] = serde_json::json!([]);
    refused["refusal"] = serde_json::json!({"code": "GENERATION_FROZEN", "detail": "frozen"});
    let document =
        report::database::parse(&serde_json::to_vec(&refused).unwrap(), &expected).unwrap();
    let now = Timestamp::parse("2026-11-30T12:23:00.000Z").unwrap();
    let Outcome::Unobserved(error) = mapping::database_outcome(&document, now) else {
        panic!("a REFUSED document carries no facts");
    };
    assert_eq!(error.code, ObserverErrorCode::CollectionFailed);
    assert!(error.detail.contains("GENERATION_FROZEN"));
}

/// The database subject shares its environment id with the Dependency
/// subjects, yet a succeeded database collection never stands in for the
/// target's Dependency collection: the target still gets its start collection.
#[test]
fn a_collected_database_subject_does_not_suppress_the_dependency_start_collection() {
    let roots = RootSet::new(
        vec![(RootKey::Lane1, PathBuf::from(r"D:\Gepetto_Os"))],
        None,
    );
    let dir = tempfile::tempdir().unwrap();
    let now = Timestamp::parse("2026-11-30T12:23:00.000Z").unwrap();
    let mut store = Store::open(dir.path(), "lane-1", FreshnessPolicy::RULED, now)
        .unwrap()
        .0;
    let key = SubjectKey {
        guard: "database".into(),
        physical_id: "lane_1".into(),
    };
    store.begin(&[mapping::descriptor(&key, "h")], now).unwrap();
    let document =
        report::database::parse(DATABASE_FIXTURE.as_bytes(), &database_expected()).unwrap();
    store
        .complete(
            &[(key.clone(), mapping::database_outcome(&document, now))],
            now,
        )
        .unwrap();
    let current = store.projection().current.clone().unwrap();
    assert!(current.subject(&key).unwrap().last_success_at.is_some());

    let initial = crate::runner::initial_targets(&store, &roots);
    assert_eq!(
        initial.iter().map(|k| k.to_string()).collect::<Vec<_>>(),
        ["uv-world-root@lane_1"],
        "the Dependency target is still never collected"
    );
}

/// A Reporter run whose rows are observed "now", in a Coordinator over a real
/// store, the batch started; returns what the tests below drive.
struct RaceRig {
    _target: tempfile::TempDir,
    _launcher: tempfile::TempDir,
    scratch: tempfile::TempDir,
    _state: tempfile::TempDir,
    store: Store,
    coordinator: crate::coordinator::Coordinator,
    root: SubjectKey,
}

fn race_rig() -> RaceRig {
    use crate::coordinator::{Coordinator, CoordinatorTiming, MutationProbe, Probe, Trigger};

    struct Stable;
    impl MutationProbe for Stable {
        fn check(&mut self, _key: &SubjectKey) -> Probe {
            Probe::Stable { identity: None }
        }
    }

    let target = tempfile::tempdir().unwrap();
    let fixture_path = target.path().join("fixture.json");
    std::fs::write(&fixture_path, FIXTURE).unwrap();
    // The stand-in writes the fixture with the current time as generated_at
    // and as every row's observed_at, as a real run observes "now".
    let main = format!(
        "import re\ntext = open(r'{}', encoding='utf-8').read()\nnow = datetime.now(timezone.utc).isoformat()\ntext = text.replace('__GENERATED_AT__', now).replace('__ROOT__', A['--repo-root'].replace('\\\\', '\\\\\\\\'))\ntext = re.sub(r'\"observed_at\": \"[^\"]*\"', '\"observed_at\": \"' + now + '\"', text)\nopen(os.path.join(A['--reports-dir'], 'latest.json'), 'w', encoding='utf-8').write(text)\nsys.exit(0)",
        fixture_path.display()
    );
    let launcher = stand_in("", &main);
    let scratch = tempfile::tempdir().unwrap();
    let state = tempfile::tempdir().unwrap();
    let start = Timestamp::now();
    let mut store = Store::open(state.path(), "lane-1", FreshnessPolicy::RULED, start)
        .unwrap()
        .0;
    let collector = ReporterCollector::new(settings(
        launcher.path(),
        scratch.path(),
        target.path(),
        Duration::from_secs(60),
    ));
    let mut coordinator = Coordinator::new(
        "host-a",
        CoordinatorTiming::DEFAULT,
        Some(Box::new(collector)),
        Box::new(Stable),
    );
    let root = SubjectKey {
        guard: "uv-world-root".into(),
        physical_id: "lane_1".into(),
    };
    coordinator.enqueue(&store, &root, Trigger::Manual, start);
    coordinator.tick(&mut store, start);
    assert!(coordinator.is_active());
    RaceRig {
        _target: target,
        _launcher: launcher,
        scratch,
        _state: state,
        store,
        coordinator,
        root,
    }
}

impl RaceRig {
    /// The time a run-loop step takes before the Reporter writes, returned
    /// once the Reporter has written its result and exited.
    fn step_time_before_the_write(&self) -> Timestamp {
        let before = Timestamp::now();
        let end = Instant::now() + Duration::from_secs(60);
        loop {
            let written = std::fs::read_dir(self.scratch.path())
                .into_iter()
                .flatten()
                .flatten()
                .any(|e| e.path().join(r"reports\latest.json").is_file());
            if written || Instant::now() > end {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
        // Let the stand-in exit after its write.
        std::thread::sleep(Duration::from_millis(1_000));
        before
    }
}

/// F194-09, pinned (refused whole before): the tick that sees the
/// Reporter's exit began before the Reporter wrote its rows (their
/// `observed_at` is after that tick's time). That tick evaluates the result
/// and delivers nothing; the next tick, whose time is taken after the
/// evaluation as the run loop takes it, delivers it and commits: accepted,
/// observed, no error.
#[test]
fn f194_09_a_reporter_result_observed_after_the_tick_began_is_delivered_on_the_next_tick() {
    let mut rig = race_rig();
    let before = rig.step_time_before_the_write();

    let evaluating = rig.coordinator.tick(&mut rig.store, before);
    assert!(
        !evaluating
            .iter()
            .any(|n| matches!(n, crate::coordinator::Notice::BatchCompleted { .. })),
        "evaluated, not delivered: {evaluating:?}"
    );
    assert!(rig.coordinator.is_active());
    let delivering = rig.coordinator.tick(&mut rig.store, Timestamp::now());
    assert!(
        delivering
            .iter()
            .any(|n| matches!(n, crate::coordinator::Notice::BatchCompleted { .. })),
        "{delivering:?}"
    );

    let current = rig.store.projection().current.clone().unwrap();
    let subject = current.subject(&rig.root).expect("the root world");
    assert!(subject.error.is_none(), "{:?}", subject.error);
    assert!(subject.last_success_at.is_some());
    assert!(
        subject
            .installed
            .as_ref()
            .is_none_or(|fact| fact.as_of > before),
        "the rows were observed after the evaluating tick began"
    );
}

/// A stop between the evaluation and the delivery loses nothing silently:
/// the held result is not committed and every subject of the batch is
/// recorded by the interruption rule (`Coordinator::abort`:
/// `ATTEMPT_INTERRUPTED`), and the attempt is closed (FAILED, as every
/// interrupted batch's), never left RUNNING.
#[test]
fn a_stop_between_evaluation_and_delivery_records_the_interruption() {
    use crate::state::model::AttemptOutcome;
    let mut rig = race_rig();
    let before = rig.step_time_before_the_write();
    rig.coordinator.tick(&mut rig.store, before);
    assert!(rig.coordinator.is_active(), "evaluated, held");

    let notices = rig
        .coordinator
        .abort(&mut rig.store, "stop", Timestamp::now());
    assert!(
        notices
            .iter()
            .any(|n| matches!(n, crate::coordinator::Notice::BatchCompleted { .. })),
        "{notices:?}"
    );
    let current = rig.store.projection().current.clone().unwrap();
    let attempt = current.last_attempt.as_ref().expect("the attempt");
    assert_eq!(attempt.outcome, AttemptOutcome::Failed);
    let error = current
        .subject(&rig.root)
        .and_then(|s| s.error.as_ref())
        .expect("recorded");
    assert_eq!(error.code, ObserverErrorCode::AttemptInterrupted);
    assert!(!rig.coordinator.is_active());
}
