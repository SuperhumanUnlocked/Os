//! The ChangeSource against real files and real watches in scratch roots.

use std::path::Path;
use std::sync::{Arc, Condvar, Mutex};
use std::time::{Duration, Instant};

use super::*;

const TIMING: Timing = Timing {
    quiet: Duration::from_millis(150),
    max_delay: Duration::from_secs(2),
    verify_every: Duration::from_millis(300),
};

/// A lane-shaped scratch root with the root uv world and the observer cargo world.
fn scratch_root() -> tempfile::TempDir {
    let root = tempfile::tempdir().expect("scratch root");
    let write = |relative: &str, text: &str| {
        let path = root.path().join(relative);
        std::fs::create_dir_all(path.parent().unwrap()).unwrap();
        std::fs::write(path, text).unwrap();
    };
    write("pyproject.toml", "[project]\nname = \"x\"\n");
    write("uv.lock", "version = 1\n");
    write(".python-version", "3.14\n");
    write(".venv/pyvenv.cfg", "home = C:\\py\n");
    write(".venv/Lib/site-packages/keep.txt", "");
    write("Gepetto/Epoptis/observer/Cargo.toml", "[package]\n");
    write("Gepetto/Epoptis/observer/Cargo.lock", "version = 4\n");
    root
}

fn start(root: &Path) -> ChangeSource {
    ChangeSource::start(
        &RootSet::new(vec![(RootKey::Lane1, root.to_path_buf())], None),
        TIMING,
    )
    .expect("watches start")
}

/// Poll for `span` and return every change seen.
fn collect(source: &mut ChangeSource, span: Duration) -> Vec<Change> {
    let end = Instant::now() + span;
    let mut changes = Vec::new();
    while Instant::now() < end {
        changes.extend(source.poll(Instant::now()));
        std::thread::sleep(Duration::from_millis(25));
    }
    changes
}

fn hints(changes: &[Change]) -> Vec<&'static str> {
    changes
        .iter()
        .filter_map(|change| match change {
            Change::Hint { scope, .. } => Some(scope.world),
            _ => None,
        })
        .collect()
}

fn losses(changes: &[Change]) -> Vec<(&'static str, String)> {
    changes
        .iter()
        .filter_map(|change| match change {
            Change::CoverageLost { scope, reason } => Some((scope.world, reason.clone())),
            _ => None,
        })
        .collect()
}

/// A change of a defining file's bytes, however it is written, gives exactly
/// one hint for its scope; a burst coalesces to one; identical bytes and churn
/// outside the table give none.
#[test]
fn defining_file_changes_hint_once_and_churn_never_hints() {
    type Action = fn(&Path);
    let cases: &[(&str, Action, &[&str])] = &[
        (
            "overwrite",
            |r| std::fs::write(r.join("uv.lock"), "version = 2\n").unwrap(),
            &["uv-world-root"],
        ),
        (
            "rename-replace",
            |r| {
                std::fs::write(r.join("uv.lock.tmp"), "version = 3\n").unwrap();
                std::fs::rename(r.join("uv.lock.tmp"), r.join("uv.lock")).unwrap();
            },
            &["uv-world-root"],
        ),
        (
            "delete and recreate",
            |r| {
                std::fs::remove_file(r.join("pyproject.toml")).unwrap();
                std::fs::write(r.join("pyproject.toml"), "[project]\nname = \"y\"\n").unwrap();
            },
            &["uv-world-root"],
        ),
        (
            "burst of 50 writes",
            |r| {
                for n in 0..50 {
                    std::fs::write(r.join("uv.lock"), format!("version = {n}\n")).unwrap();
                }
            },
            &["uv-world-root"],
        ),
        (
            "venv configuration",
            |r| std::fs::write(r.join(".venv/pyvenv.cfg"), "home = D:\\py\n").unwrap(),
            &["uv-world-root"],
        ),
        (
            "cargo lock",
            |r| {
                std::fs::write(
                    r.join("Gepetto/Epoptis/observer/Cargo.lock"),
                    "version = 5\n",
                )
                .unwrap()
            },
            &["cargo-world-observer"],
        ),
        (
            "same bytes rewritten",
            |r| std::fs::write(r.join("uv.lock"), "version = 1\n").unwrap(),
            &[],
        ),
        (
            "churn: bytecode, caches, sources, installs",
            |r| {
                for dir in [
                    "__pycache__",
                    ".pytest_cache/v/cache",
                    ".ruff_cache",
                    "Gepetto/__pycache__",
                ] {
                    std::fs::create_dir_all(r.join(dir)).unwrap();
                    std::fs::write(r.join(dir).join("x.pyc"), "x").unwrap();
                }
                std::fs::write(r.join("conftest.py"), "x").unwrap();
                std::fs::write(r.join(".coverage"), "x").unwrap();
                std::fs::write(r.join("uv.lock.bak"), "x").unwrap();
                std::fs::write(r.join(".venv/Lib/site-packages/new.py"), "x").unwrap();
                std::fs::write(r.join("Gepetto/Epoptis/observer/notes.md"), "x").unwrap();
                let _ = std::fs::read(r.join("uv.lock")).unwrap();
            },
            &[],
        ),
    ];
    for (name, action, expected) in cases {
        let root = scratch_root();
        let mut source = start(root.path());
        action(root.path());
        let changes = collect(&mut source, Duration::from_millis(900));
        assert_eq!(hints(&changes), *expected, "{name}: {changes:?}");
        assert!(losses(&changes).is_empty(), "{name}: {changes:?}");
    }
}

/// Every way of losing events loses the scope's coverage with a reason, and
/// the watch is rebound: renaming or deleting and recreating a watched
/// directory, a watcher error, the production pointer being replaced.
#[test]
fn every_gap_loses_coverage_with_a_reason_and_rebinds() {
    type Action = fn(&Path, &ChangeSource);
    let cases: &[(&str, Action, &str)] = &[
        (
            "watched directory deleted and recreated",
            |r, _| {
                std::fs::remove_dir_all(r.join(".venv")).unwrap();
                std::fs::create_dir_all(r.join(".venv")).unwrap();
                std::fs::write(r.join(".venv/pyvenv.cfg"), "home = C:\\py\n").unwrap();
            },
            "uv-world-root",
        ),
        (
            "watched directory renamed away",
            |r, _| {
                std::fs::rename(
                    r.join("Gepetto/Epoptis/observer"),
                    r.join("Gepetto/Epoptis/moved"),
                )
                .unwrap()
            },
            "cargo-world-observer",
        ),
        (
            "watcher error (injected through the handler path)",
            |_, source| {
                let error = notify::Error::generic("injected").set_user_data(0);
                source.inject(Err(error));
            },
            "uv-world-root",
        ),
    ];
    for (name, action, world) in cases {
        let root = scratch_root();
        let mut source = start(root.path());
        action(root.path(), &source);
        let changes = collect(&mut source, Duration::from_millis(1_200));
        let lost = losses(&changes);
        assert!(lost.iter().any(|(w, _)| w == world), "{name}: {changes:?}");
        assert!(
            changes
                .iter()
                .any(|c| matches!(c, Change::CoverageRestored { scope } if scope.world == *world)),
            "{name}: rebound and restored: {changes:?}"
        );
        let scope = Scope {
            env: RootKey::Lane1,
            world,
        };
        assert!(
            matches!(source.coverage(scope), ScopeCoverage::Watched { .. }),
            "{name}"
        );
    }

    // The production pointer: `current` is a real directory junction to a
    // release; re-pointing it at another release loses the coverage of every
    // production scope, the watches rebind through the new target, and a
    // change in the new release then hints.
    let parent = tempfile::tempdir().expect("scratch parent");
    for release in ["rel1", "rel2"] {
        let dir = parent.path().join(release);
        std::fs::create_dir_all(dir.join(".venv")).unwrap();
        std::fs::write(dir.join("uv.lock"), format!("version = {release}\n")).unwrap();
        std::fs::write(dir.join(".venv").join("pyvenv.cfg"), "home = C:\\py\n").unwrap();
    }
    let current = parent.path().join("current");
    let junction = |target: &str| {
        let status = std::process::Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .arg(&current)
            .arg(parent.path().join(target))
            .stdout(std::process::Stdio::null())
            .status()
            .unwrap();
        assert!(status.success(), "mklink /J");
    };
    junction("rel1");
    let roots = RootSet::new(vec![(RootKey::Production, current.clone())], None);
    let mut source = ChangeSource::start(&roots, TIMING).unwrap();
    std::fs::remove_dir(&current).unwrap();
    junction("rel2");
    let changes = collect(&mut source, Duration::from_millis(1_500));
    let lost: BTreeSet<&str> = losses(&changes).into_iter().map(|(w, _)| w).collect();
    assert!(lost.contains("uv-world-root"), "pointer flip: {changes:?}");
    assert!(
        changes.iter().any(
            |c| matches!(c, Change::CoverageRestored { scope } if scope.world == "uv-world-root")
        ),
        "{changes:?}"
    );
    std::fs::write(parent.path().join("rel2").join("uv.lock"), "version = 3\n").unwrap();
    let changes = collect(&mut source, Duration::from_millis(900));
    assert_eq!(
        hints(&changes),
        ["uv-world-root"],
        "the new release is watched: {changes:?}"
    );
    std::fs::remove_dir(&current).unwrap();
}

/// A real overflow: once the watches are bound, the watcher thread is held
/// inside the handler (at the first event) while 3000 long-named files are
/// created in a watched directory, so the kernel's change buffer overflows; the
/// scope's coverage is then lost as an overflow.
#[test]
fn a_real_watch_overflow_loses_coverage() {
    let root = scratch_root();
    let gate = Arc::new((Mutex::new(true), Condvar::new()));
    let mut source = ChangeSource::start_gated(
        &RootSet::new(vec![(RootKey::Lane1, root.path().to_path_buf())], None),
        TIMING,
        gate.clone(),
    )
    .unwrap();
    *gate.0.lock().unwrap() = false;
    let long = "x".repeat(180);
    for n in 0..3_000 {
        std::fs::write(root.path().join(format!("{long}{n:05}")), "").unwrap();
    }
    {
        let (lock, open) = &*gate;
        *lock.lock().unwrap() = true;
        open.notify_all();
    }
    let changes = collect(&mut source, Duration::from_millis(2_000));
    assert!(
        losses(&changes)
            .iter()
            .any(|(world, reason)| *world == "uv-world-root" && reason.contains("overflow")),
        "{:?}",
        losses(&changes)
    );
    assert!(
        hints(&changes).is_empty(),
        "the files are churn: {changes:?}"
    );
}
