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
    write("os_organism/Epoptis/observer/Cargo.toml", "[package]\n");
    write("os_organism/Epoptis/observer/Cargo.lock", "version = 4\n");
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
                    r.join("os_organism/Epoptis/observer/Cargo.lock"),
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
                    "os_organism/__pycache__",
                ] {
                    std::fs::create_dir_all(r.join(dir)).unwrap();
                    std::fs::write(r.join(dir).join("x.pyc"), "x").unwrap();
                }
                std::fs::write(r.join("conftest.py"), "x").unwrap();
                std::fs::write(r.join(".coverage"), "x").unwrap();
                std::fs::write(r.join("uv.lock.bak"), "x").unwrap();
                std::fs::write(r.join(".venv/Lib/site-packages/new.py"), "x").unwrap();
                std::fs::write(r.join("os_organism/Epoptis/observer/notes.md"), "x").unwrap();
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
                    r.join("os_organism/Epoptis/observer"),
                    r.join("os_organism/Epoptis/moved"),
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

// --- the database scope (BL-194 B1-D6) -------------------------------------

fn database_hints(changes: &[Change]) -> usize {
    changes
        .iter()
        .filter(
            |change| matches!(change, Change::Hint { scope, .. } if scope.world == DATABASE_WORLD),
        )
        .count()
}

/// A lane root with a state root of four role directories; three stores
/// exist (each with its `-wal` and `-shm`), `assessment.db` does not yet.
fn database_lane() -> (tempfile::TempDir, Vec<PathBuf>) {
    let root = scratch_root();
    let data = root.path().join(r"os_organism\var\data");
    let mut files = Vec::new();
    for role in ["access", "assessment", "governance", "registry"] {
        let dir = data.join(role);
        std::fs::create_dir_all(&dir).unwrap();
        let file = dir.join(format!("{role}.db"));
        if role != "assessment" {
            std::fs::write(&file, b"SQLite format 3\0").unwrap();
            std::fs::write(dir.join(format!("{role}.db-wal")), b"").unwrap();
            std::fs::write(dir.join(format!("{role}.db-shm")), b"").unwrap();
        }
        files.push(file);
    }
    (root, files)
}

/// Ordinary writes to a store, its `-wal` and its `-shm` (appends, rewrites
/// in place, many of them) never hint; a create, a delete, a replace (a
/// rename over the store) and a rename away each give exactly one hint for the
/// database scope, a burst coalesced; the Dependency scopes never hint.
#[test]
fn database_files_hint_on_identity_changes_only() {
    use std::io::Write as _;
    let (root, files) = database_lane();
    let registry = files[3].clone();
    let mut source = start(root.path());
    source.watch_database(RootKey::Lane1, files.clone());
    assert!(collect(&mut source, Duration::from_millis(400)).is_empty());

    for _ in 0..20 {
        let mut db = std::fs::OpenOptions::new()
            .append(true)
            .open(&registry)
            .unwrap();
        db.write_all(b"page").unwrap();
        db.sync_all().unwrap();
        for suffix in ["-wal", "-shm"] {
            let side = registry.with_file_name(format!("registry.db{suffix}"));
            std::fs::write(&side, b"frames").unwrap();
        }
        let mut rewrite = std::fs::OpenOptions::new()
            .write(true)
            .open(&files[2])
            .unwrap();
        rewrite.write_all(b"SQLite format 3\0rewritten").unwrap();
    }
    let changes = collect(&mut source, Duration::from_millis(900));
    assert!(changes.is_empty(), "ordinary writes: {changes:?}");

    type Action = fn(&[PathBuf]);
    let cases: [(&str, Action); 4] = [
        ("create", |f| {
            std::fs::write(&f[1], b"SQLite format 3\0").unwrap()
        }),
        ("delete", |f| std::fs::remove_file(&f[0]).unwrap()),
        ("replace", |f| {
            let staged = f[3].with_file_name("registry.db.restore");
            std::fs::write(&staged, b"SQLite format 3\0restored").unwrap();
            std::fs::rename(&staged, &f[3]).unwrap();
            // a burst: the same file replaced again at once
            std::fs::write(&staged, b"SQLite format 3\0again").unwrap();
            std::fs::rename(&staged, &f[3]).unwrap();
        }),
        ("rename away", |f| {
            std::fs::rename(&f[2], f[2].with_file_name("governance.db.moved")).unwrap();
        }),
    ];
    for (case, action) in cases {
        action(&files);
        let changes = collect(&mut source, Duration::from_millis(700));
        assert_eq!(database_hints(&changes), 1, "{case}: {changes:?}");
        assert_eq!(hints(&changes).len(), 1, "{case}: only the database scope");
    }
}

/// A production generation switch (the `current` pointer resolving to
/// another release) hints the database scope once; a new store set rebinds
/// without a hint, and the retired directories' events count no longer.
#[test]
fn a_generation_switch_hints_and_a_new_store_set_rebinds_quietly() {
    let base = tempfile::tempdir().expect("base");
    for release in ["rel1", "rel2"] {
        std::fs::create_dir_all(base.path().join(release)).unwrap();
    }
    let junction = |target: &str| {
        let _ = std::fs::remove_dir(base.path().join("current"));
        let status = std::process::Command::new("cmd")
            .args(["/c", "mklink", "/J"])
            .arg(base.path().join("current"))
            .arg(base.path().join(target))
            .stdout(std::process::Stdio::null())
            .status()
            .unwrap();
        assert!(status.success(), "mklink /J");
    };
    junction("rel1");
    let (state, files) = database_lane();
    let mut source = ChangeSource::start(
        &RootSet::new(
            vec![(RootKey::Production, base.path().join("current"))],
            None,
        ),
        TIMING,
    )
    .expect("watches");
    source.watch_database(RootKey::Production, files.clone());
    collect(&mut source, Duration::from_millis(400));

    junction("rel2");
    let changes = collect(&mut source, Duration::from_millis(900));
    assert_eq!(
        database_hints(&changes),
        1,
        "generation switch: {changes:?}"
    );

    // A new store set (another generation's directories): no hint by itself;
    // the old directories are no longer watched.
    let (next_state, next_files) = database_lane();
    source.watch_database(RootKey::Production, next_files.clone());
    assert_eq!(source.database_files().len(), next_files.len());
    std::fs::remove_file(&files[3]).unwrap();
    let changes = collect(&mut source, Duration::from_millis(700));
    assert_eq!(database_hints(&changes), 0, "retired: {changes:?}");
    std::fs::remove_file(&next_files[3]).unwrap();
    let changes = collect(&mut source, Duration::from_millis(700));
    assert_eq!(database_hints(&changes), 1, "the new set: {changes:?}");
    drop((state, next_state));
}

/// A removed role directory loses the database scope's coverage once, it is
/// settled as absent and restored once; then nothing more (no retry loop).
#[test]
fn lost_database_coverage_is_reported_once_and_settles() {
    let (root, files) = database_lane();
    let mut source = start(root.path());
    source.watch_database(RootKey::Lane1, files.clone());
    collect(&mut source, Duration::from_millis(400));

    std::fs::remove_dir_all(files[0].parent().unwrap()).unwrap();
    let changes = collect(&mut source, Duration::from_millis(1500));
    let lost = changes
        .iter()
        .filter(
            |c| matches!(c, Change::CoverageLost { scope, .. } if scope.world == DATABASE_WORLD),
        )
        .count();
    let restored = changes
        .iter()
        .filter(
            |c| matches!(c, Change::CoverageRestored { scope } if scope.world == DATABASE_WORLD),
        )
        .count();
    assert_eq!((lost, restored), (1, 1), "{changes:?}");
    let quiet = collect(&mut source, Duration::from_millis(1500));
    assert!(quiet.is_empty(), "no loop: {quiet:?}");
}

const V1_MANIFEST_KEYS: &str = r#""tag":"t","commit":"c","source_digest":"s","tree_digest":"t","lock_digest":"l","python":"p","uv_version":"u","materializer_version":"m","caddy":{},"venv_digest":"v","rehearsal":false,"materialized_at":"a""#;

/// A root's package-relative rows follow its validated layout (BL-205 O-2):
/// a checkout and a v2 `os_organism` release under `os_organism`, a v1 release
/// under `Gepetto`; a manifest that does not validate applies none of them.
#[test]
fn package_rows_follow_the_validated_layout_of_the_root() {
    let rows = |root: &Path| {
        let set = RootSet::new(vec![(RootKey::Lane1, root.to_path_buf())], None);
        set.rows(RootKey::Lane1)
            .into_iter()
            .filter(|(_, row, _)| row.world == "cargo-world-observer")
            .map(|(_, _, dir)| dir)
            .collect::<Vec<_>>()
    };
    let manifest =
        |root: &Path, text: String| std::fs::write(root.join("release.json"), text).unwrap();
    let listing = |root: &Path, package: &str| {
        std::fs::write(
            root.join("release.files.sha256"),
            format!("{}  {package}/__init__.py\n", "0".repeat(64)),
        )
        .unwrap()
    };

    let checkout = tempfile::tempdir().unwrap();
    assert_eq!(
        rows(checkout.path()),
        [checkout.path().join(r"os_organism\Epoptis\observer")]
    );
    assert_eq!(layout::package_dir(checkout.path()), Some("os_organism"));

    let v1 = tempfile::tempdir().unwrap();
    manifest(
        v1.path(),
        format!(r#"{{"schema_version":1,{V1_MANIFEST_KEYS}}}"#),
    );
    assert_eq!(
        rows(v1.path()),
        [v1.path().join(r"Gepetto\Epoptis\observer")]
    );

    let v2 = tempfile::tempdir().unwrap();
    manifest(
        v2.path(),
        format!(r#"{{"schema_version":2,"package":"os_organism",{V1_MANIFEST_KEYS}}}"#),
    );
    assert!(
        rows(v2.path()).is_empty(),
        "a package the listing does not confirm validates nothing"
    );
    listing(v2.path(), "os_organism");
    assert_eq!(
        rows(v2.path()),
        [v2.path().join(r"os_organism\Epoptis\observer")]
    );

    for refused in [
        format!(r#"{{"schema_version":2,"package":"Elsewhere",{V1_MANIFEST_KEYS}}}"#),
        format!(r#"{{"schema_version":1,"package":"Gepetto",{V1_MANIFEST_KEYS}}}"#),
        format!(r#"{{"schema_version":3,{V1_MANIFEST_KEYS}}}"#),
        r#"{"schema_version":1}"#.to_string(),
        "not json".to_string(),
    ] {
        let root = tempfile::tempdir().unwrap();
        manifest(root.path(), refused.clone());
        listing(root.path(), "Elsewhere");
        assert!(rows(root.path()).is_empty(), "{refused}");
        assert_eq!(layout::package_dir(root.path()), None, "{refused}");
    }

    // The identity input keeps the full root-relative path, so a v1 release's
    // identity is the one the fixed `Gepetto/...` table gave before.
    let set = RootSet::new(vec![(RootKey::Lane1, v1.path().to_path_buf())], None);
    let row = WATCH_TABLE
        .iter()
        .find(|row| row.world == "cargo-world-observer")
        .unwrap();
    assert_eq!(
        set.relative_dir(RootKey::Lane1, row).as_deref(),
        Some("Gepetto/Epoptis/observer")
    );
}
