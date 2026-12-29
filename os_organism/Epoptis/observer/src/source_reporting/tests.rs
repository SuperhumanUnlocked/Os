//! The Guard over temporary Git repositories, and its pure parts.

use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use super::git::{Entry, Git, Limits, execute};
use super::*;

mod captures;

/// The Git of this machine, by the test runner's own `PATH`.
pub(super) fn git_exe() -> PathBuf {
    std::env::split_paths(&std::env::var_os("PATH").expect("PATH"))
        .map(|dir| dir.join("git.exe"))
        .find(|exe| exe.is_file())
        .expect("git.exe on PATH")
}

/// A main worktree in a path with a space, and a machine file beside it.
pub(super) struct Rig {
    pub base: tempfile::TempDir,
    pub main: PathBuf,
}

impl Rig {
    /// With one commit of `files` on a detached HEAD.
    pub fn new(files: &[(&str, &str)]) -> Self {
        let base = tempfile::tempdir().unwrap();
        let main = base.path().join("main tree");
        std::fs::create_dir_all(&main).unwrap();
        let rig = Self { base, main };
        rig.git(&["init", "-q"]);
        rig.commit(files);
        rig.git(&["checkout", "-q", "--detach"]);
        rig
    }

    pub fn git(&self, arguments: &[&str]) -> String {
        self.git_with(arguments, b"")
    }

    fn git_with(&self, arguments: &[&str], input: &[u8]) -> String {
        let mut command = Command::new(git_exe());
        command.current_dir(&self.main).args(arguments);
        for role in ["AUTHOR", "COMMITTER"] {
            command
                .env(format!("GIT_{role}_NAME"), "Fixture")
                .env(format!("GIT_{role}_EMAIL"), "fixture@example.invalid");
        }
        let mut child = command
            .env("GIT_CONFIG_GLOBAL", "NUL")
            .env("GIT_CONFIG_NOSYSTEM", "1")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child.stdin.take().unwrap().write_all(input).unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(output.status.success(), "git {arguments:?}: {output:?}");
        String::from_utf8(output.stdout).unwrap().trim().to_string()
    }

    pub fn write(&self, files: &[(&str, &str)]) {
        for (path, text) in files {
            let path = self.main.join(path);
            std::fs::create_dir_all(path.parent().unwrap()).unwrap();
            std::fs::write(path, text).unwrap();
        }
    }

    pub fn commit(&self, files: &[(&str, &str)]) -> String {
        self.write(files);
        self.git(&["add", "-A"]);
        self.git(&["commit", "-q", "--allow-empty", "-m", "fixture"]);
        self.git(&["rev-parse", "HEAD"])
    }

    /// A commit of exactly the `mktree -z` records, and HEAD on it.
    fn commit_tree(&self, records: &[u8]) {
        let tree = self.git_with(&["mktree", "-z", "--missing"], records);
        let commit = self.git(&["commit-tree", &tree, "-m", "fixture"]);
        self.git(&["update-ref", "--no-deref", "HEAD", &commit]);
    }

    pub fn add_worktree(&self, name: &str) -> PathBuf {
        let path = self.base.path().join(name);
        self.git(&["worktree", "add", "-q", "--detach", path.to_str().unwrap()]);
        path
    }

    /// Remove the loose object `oid`.
    fn lose(&self, oid: &str) {
        let path = self
            .main
            .join(".git/objects")
            .join(&oid[..2])
            .join(&oid[2..]);
        let mut permissions = path.metadata().unwrap().permissions();
        #[expect(clippy::permissions_set_readonly_false, reason = "a Windows attribute")]
        permissions.set_readonly(false);
        std::fs::set_permissions(&path, permissions).unwrap();
        std::fs::remove_file(path).unwrap();
    }

    fn context(&self, lane_2: Option<&Path>) -> ScanContext {
        let config = self.base.path().join("observer.local.json");
        let document = serde_json::json!({
            "roots": { "production": null, "lane_1": self.main, "lane_2": lane_2 }
        });
        std::fs::write(&config, document.to_string()).unwrap();
        ScanContext::new(self.main.as_os_str(), git_exe().as_os_str(), Some(&config)).unwrap()
    }

    fn collect(&self, lane_2: Option<&Path>, targets: &str) -> Snapshot {
        SourceGuard::new(self.context(lane_2))
            .collect(os(targets))
            .unwrap()
    }
}

/// A request for the comma-separated Product `targets`.
fn os(targets: &str) -> Request {
    let targets: Vec<&str> = targets.split(',').collect();
    let text = serde_json::json!({"schema_version": 1, "repository": "Os",
                                  "scope": "committed", "targets": targets});
    Request::parse(text.to_string().as_bytes()).unwrap()
}

/// `target CODE path` of every gap.
fn gaps(snapshot: &Snapshot) -> Vec<String> {
    snapshot
        .gaps
        .iter()
        .map(|gap| {
            let path = gap.path.as_deref().unwrap_or("-");
            format!("{} {} {path}", gap.target, gap.code.as_str())
        })
        .collect()
}

const PRODUCT: &[(&str, &str)] = &[
    ("os_organism/__init__.py", ""),
    ("os_organism/E3/store.sql", "SELECT 1;\n"),
];

/// Only the closed v1 object is a request; a field repeated with an equal
/// value or under an escaped spelling is refused as well.
#[test]
fn a_request_outside_the_contract_is_refused() {
    let valid =
        r#"{"schema_version":1,"repository":"Os","scope":"committed","targets":["lane_1"]}"#;
    assert!(Request::parse(valid.as_bytes()).is_ok());
    let devinfra =
        r#"{"schema_version":1,"repository":"Os-DevInfra","scope":"run","targets":["export"]}"#;
    assert!(Request::parse(devinfra.as_bytes()).is_ok());
    for (name, from, to) in [
        ("version", "n\":1", "n\":2"),
        ("version text", "n\":1", "n\":\"1\""),
        ("unknown field", "{", r#"{"capture":null,"#),
        ("repeated field", "{", r#"{"scope":"committed","#),
        ("escaped alias", "{", r#"{"\u0073cope":"committed","#),
        ("missing field", r#""scope":"committed","#, ""),
        ("scope of DevInfra", "committed", "selected"),
        (
            "DevInfra with a Product target",
            "\"Os\"",
            "\"Os-DevInfra\"",
        ),
        ("export of the Product", "lane_1", "export"),
        ("unknown target", "lane_1", "master"),
        ("no target", "\"lane_1\"", ""),
        ("repeated target", "\"lane_1\"", "\"lane_1\",\"lane_1\""),
        ("trailing data", "}", "}{}"),
    ] {
        let text = valid.replacen(from, to, 1);
        assert_ne!(text, valid, "{name}");
        assert!(Request::parse(text.as_bytes()).is_err(), "{name}: {text}");
    }
    let array = br#"[1,"Os","committed",["lane_1"]]"#;
    assert!(Request::parse(array).is_err(), "fields in order, no object");
    let padded = format!("{valid}{}", " ".repeat(8 << 20));
    assert!(Request::read(padded.as_bytes()).is_err(), "over 8 MiB");
}

/// A bad root costs its own environment, a collision both of its sides, and
/// an ambiguous projection all of them.
#[test]
fn a_defective_root_costs_no_more_than_it_must() {
    let usable = |text: &str| {
        roots::parse(text.as_bytes()).map(|roots| {
            roots
                .entries()
                .into_iter()
                .filter_map(|(key, root)| root.map(|_| key))
                .collect::<Vec<_>>()
        })
    };
    let all = Some(vec!["production", "lane_1", "lane_2"]);
    for (roots, expected) in [
        (
            r#"{"production":"D:\\P","lane_1":"D:\\1","lane_2":"D:\\2"}"#,
            all,
        ),
        (
            r#"{"production":"D:\\P","lane_1":"D:\\1"}"#,
            Some(vec!["production", "lane_1"]),
        ),
        (
            r#"{"production":null,"lane_1":["D:\\1"],"lane_2":"D:\\2"}"#,
            Some(vec!["lane_2"]),
        ),
        (
            r#"{"production":{"a":1,"a":1},"lane_1":7,"lane_2":"D:\\2"}"#,
            Some(vec!["lane_2"]),
        ),
        (
            r#"{"production":"D:\\P","lane_1":"D:x","lane_2":"y"}"#,
            Some(vec!["production"]),
        ),
        (
            r#"{"production":"D:\\P","lane_1":"D:\\1","lane_2":"d:/1/"}"#,
            Some(vec!["production"]),
        ),
        (
            r#"{"lane_1":"D:\\1","lane_2":"D:\\2","lane_2":"D:\\2"}"#,
            None,
        ),
        (
            r#"{"lane_1":"D:\\1","lane_2":"D:\\2","\u006cane_2":"D:\\2"}"#,
            None,
        ),
        (r#"{"lane_1":"D:\\1","lane_3":"D:\\3"}"#, None),
        (r#"["D:\\P","D:\\1","D:\\2"]"#, None),
    ] {
        let text = format!(r#"{{"instances":{{"x":1,"x":1}},"roots":{roots}}}"#);
        assert_eq!(usable(&text), expected, "{roots}");
    }
    let twice = r#"{"roots":{"lane_1":"D:\\1"},"roots":{"lane_1":"D:\\1"}}"#;
    assert_eq!(usable(twice), None);
}

fn entry(path: &str, mode: &str, size: u64, header: Option<&str>) -> Entry {
    Entry {
        path: path.into(),
        mode: mode.into(),
        blob: mode != "160000",
        oid: Oid::parse(&"a".repeat(40)).unwrap(),
        size,
        header: header.map(|text| text.as_bytes().to_vec()),
    }
}

/// (path, mode, size, header) → class, label, evidence.
#[test]
fn every_rule_gives_its_class_label_and_reason() {
    let long = format!("#!/usr/bin/{}python3", " ".repeat(110));
    let cut = &format!("#!{}/bin/sh", "/".repeat(119))[..];
    assert_eq!((long.len(), cut.len()), (128, 128));
    let file = "100644";
    let rows: &[(&str, &str, u64, Option<&str>, &str)] = &[
        ("a/x.PY", file, 1, None, "language Python .py"),
        ("a/x.rs", "100755", 1, None, "language Rust .rs"),
        ("a/x.mjs", file, 1, None, "language JavaScript .mjs"),
        ("a/x.cmd", file, 1, None, "language Batch .cmd"),
        ("x.yml", file, 1, None, "format YAML .yml"),
        ("uv.lock", file, 1, None, "format TOML uv.lock"),
        ("a/caddy.lock", file, 1, None, "format JSON caddy.lock"),
        ("other.lock", file, 1, None, "unknown - no-rule"),
        ("NOTICE", file, 1, None, "format PlainText NOTICE"),
        (
            "a/.gitattributes",
            file,
            1,
            None,
            "format Git attributes .gitattributes",
        ),
        (
            ".python-version",
            file,
            1,
            None,
            "format Version pin .python-version",
        ),
        (
            "a/x.yaml.template",
            file,
            1,
            None,
            "format YAML .yaml.template",
        ),
        ("a/x.service.template", file, 1, None, "unknown - no-rule"),
        (
            "a/x.py.template.template",
            file,
            1,
            None,
            "unknown - no-rule",
        ),
        ("a/x.png", file, 1, None, "excluded - binary-asset"),
        ("a/.gitkeep", file, 0, None, "excluded - empty-placeholder"),
        ("a/x.sql", file, 0, None, "excluded - empty-placeholder"),
        ("a/__init__.py", file, 0, None, "language Python .py"),
        ("a/x.py", "120000", 1, None, "unknown - symlink"),
        ("a/x.py", "160000", 0, None, "unknown - no-regular-file"),
        (
            "run",
            file,
            9,
            Some("#!/bin/sh\n"),
            "language Shell shebang:sh",
        ),
        (
            "run",
            file,
            9,
            Some("#!/usr/bin/env -S A=1 python3.14 -u\r\n"),
            "language Python shebang:python",
        ),
        (
            "run",
            file,
            9,
            Some("#! C:\\n\\node.exe"),
            "language JavaScript shebang:node",
        ),
        ("run", file, 9, Some("#!/bin/shell\n"), "unknown - no-rule"),
        ("run", file, 9, Some("plain"), "unknown - no-rule"),
        ("run", file, 999, Some(cut), "unknown - no-rule"),
        ("run", file, 999, Some(&long), "unknown - no-rule"),
    ];
    for (path, mode, size, header, expected) in rows {
        let entry = entry(path, mode, *size, *header);
        assert_eq!(classify::needs_header(&entry), header.is_some(), "{path}");
        let row = classify::classify(&entry, None);
        let label = row.label.map_or("-", Label::as_str);
        let found = format!("{} {label} {}", row.class.as_str(), row.evidence);
        assert_eq!(&found, expected, "{path} {header:?}");
        assert_eq!(row.blob.is_some(), *mode != "160000", "{path}");
    }
}

/// Either package marker alone gives the domains; both, or none, leaves every
/// path unassigned.
#[test]
fn a_domain_needs_exactly_one_package_marker() {
    let entry = |path: &str| entry(path, "100644", 1, None);
    for (markers, path, expected) in [
        (
            &["os_organism"][..],
            "os_organism/M2/a/b.py",
            "M2 os_organism/M2",
        ),
        (&["Gepetto"], "Gepetto/MK/b.py", "MK Gepetto/MK"),
        (
            &["os_organism"],
            "os_organism/persistence/b.py",
            "Shared os_organism/persistence",
        ),
        (
            &["os_organism"],
            "os_organism/config/b.json",
            "Shared os_organism/config",
        ),
        (
            &["os_organism"],
            "os_organism/tests/b.py",
            "Unassigned unmapped-directory",
        ),
        (
            &["os_organism"],
            "os_organism/setup.ps1",
            "Unassigned package-root",
        ),
        (
            &["os_organism"],
            "Gepetto/MK/b.py",
            "Unassigned outside-package",
        ),
        (
            &["os_organism"],
            "os_organism_x/MK/b.py",
            "Unassigned outside-package",
        ),
        (
            &["os_organism", "Gepetto"],
            "Gepetto/MK/b.py",
            "Unassigned no-layout",
        ),
        (&[], "os_organism/MK/b.py", "Unassigned no-layout"),
    ] {
        let mut tree: Vec<Entry> = markers
            .iter()
            .map(|package| entry(&format!("{package}/__init__.py")))
            .collect();
        tree.push(entry(path));
        let row = classify::classify(&entry(path), classify::layout(&tree));
        let found = format!("{} {}", row.domain.as_str(), row.domain_evidence);
        assert_eq!(found, expected, "{markers:?} {path}");
    }
}

/// An overflow on either stream, a child that does not end and a descendant
/// that keeps the pipe after its parent ended are each `LIMIT` in bounded
/// time (an overflow long before its deadline of 50 s), with the whole tree gone and nothing of the output returned.
#[test]
fn a_process_over_its_limits_is_ended_with_its_tree() {
    let dir = tempfile::tempdir().unwrap();
    let system = std::env::var("SystemRoot").unwrap();
    let cmd = format!(r#""{system}\System32\cmd.exe" /d /c "#);
    let ping = format!(r"{system}\System32\PING.EXE -n 60 127.0.0.1");
    let limits = Limits {
        deadline: Duration::from_secs(30),
        bytes: 1000,
    };
    let done = execute(
        &format!("{cmd}\"echo out& echo err>&2& exit 3\""),
        dir.path(),
        &[],
        limits,
    );
    assert_eq!(done, Ok((3, b"out\r\n".to_vec())));
    assert_eq!(
        execute(r#""C:\no such\git.exe" x"#, dir.path(), &[], limits),
        Err(GapCode::ReadFailed)
    );

    let flood = "(for /L %i in (1,1,400) do @echo 0123456789)";
    for (name, command, seconds) in [
        ("stdout", format!("\"{flood}& {ping} >held\""), 50),
        ("stderr", format!("\"{flood} 1>&2& {ping} >held\""), 50),
        ("no end", format!("\"{ping} >held\""), 1),
        (
            "descendant",
            format!("\"echo out& start /b cmd /d /c \"{ping} >held\"\""),
            1,
        ),
    ] {
        let limits = Limits {
            deadline: Duration::from_secs(seconds),
            ..limits
        };
        let started = Instant::now();
        let done = execute(&format!("{cmd}{command}"), dir.path(), &[], limits);
        let took = started.elapsed();
        assert_eq!(done, Err(GapCode::Limit), "{name}");
        assert!(took < Duration::from_secs(25), "{name}: {took:?}");
        // While `ping` lives, its output file cannot be removed.
        let held = dir.path().join("held");
        let patience = Instant::now() + Duration::from_secs(5);
        while held.exists() && std::fs::remove_file(&held).is_err() {
            assert!(Instant::now() < patience, "{name}: the tree is alive");
            std::thread::sleep(Duration::from_millis(50));
        }
    }
}

/// O1 and the read costs: a reference nobody asked for is not looked up, a
/// shared commit is listed once, and only a file its name leaves open is read,
/// each content once. Uncommitted changes do not count.
#[test]
fn targets_on_one_commit_share_one_listing_and_only_open_files_are_read() {
    let script = "#!/usr/bin/env python3\n";
    let rig = Rig::new(&[PRODUCT, &[("tools/run", script), ("tools/run2", script)]].concat());
    let lane_2 = rig.add_worktree("lane two");
    rig.write(&[("staged.rs", "x"), ("os_organism/E3/store.sql", "changed")]);
    rig.git(&["add", "staged.rs"]);
    rig.write(&[("untracked.rs", "x")]);

    let guard = SourceGuard::new(rig.context(Some(&lane_2)));
    let collect = |targets: &str| {
        let git = Git::new(&guard.context);
        let snapshot = guard.collect_with(&git, os(targets)).unwrap();
        (snapshot, git.calls.into_inner())
    };
    let count = |calls: &[String], text: &str| calls.iter().filter(|c| c.contains(text)).count();

    let (snapshot, calls) = collect("lane_1,lane_2");
    assert_eq!(gaps(&snapshot), [""; 0]);
    assert_eq!(count(&calls, "origin"), 0, "{calls:?}");
    assert_eq!(count(&calls, "ls-tree"), 1, "{calls:?}");
    assert_eq!(count(&calls, "cat-file blob"), 1, "{calls:?}");
    let [inventory] = &snapshot.inventories.values().collect::<Vec<_>>()[..] else {
        panic!("{snapshot:?}")
    };
    let paths: Vec<&str> = inventory.rows.iter().map(|row| row.path.as_str()).collect();
    assert_eq!(
        paths,
        [
            "os_organism/E3/store.sql",
            "os_organism/__init__.py",
            "tools/run",
            "tools/run2"
        ]
    );
    assert_eq!(inventory.totals.classes[&Class::Language], 4);

    let (snapshot, _) = collect("lane_1,origin/master");
    assert_eq!(gaps(&snapshot), ["origin/master REF_UNAVAILABLE -"]);
    assert_eq!(snapshot.bindings.keys().collect::<Vec<_>>(), [&"lane_1"]);

    rig.git(&["update-ref", "refs/remotes/origin/master", "HEAD"]);
    let (snapshot, calls) = collect("origin/master,lane_1");
    assert_eq!(gaps(&snapshot), [""; 0]);
    assert_eq!(
        (snapshot.bindings.len(), snapshot.inventories.len()),
        (2, 1)
    );
    assert_eq!(count(&calls, "ls-tree"), 1, "{calls:?}");
    assert_eq!(
        snapshot.bindings["origin/master"].reference,
        "refs/remotes/origin/master"
    );
}

/// EC's first SQL file is a language gained by EC, and its removal one lost,
/// while the repository has SQL all along (E³'s).
#[test]
fn a_domain_gains_and_loses_a_language_the_repository_keeps() {
    let rig = Rig::new(PRODUCT);
    let sql = || {
        let snapshot = rig.collect(None, "lane_1");
        let inventory = snapshot.inventories.into_values().next().unwrap();
        let mut domains: Vec<&str> = inventory
            .rows
            .iter()
            .filter(|row| row.label == Some(Label::Sql))
            .map(|row| row.domain.as_str())
            .collect();
        domains.dedup();
        domains.join(" ")
    };
    assert_eq!(sql(), "E3");
    rig.commit(&[("os_organism/EC/first.sql", "SELECT 2;\n")]);
    assert_eq!(sql(), "E3 EC");
    std::fs::remove_file(rig.main.join("os_organism/EC/first.sql")).unwrap();
    rig.commit(&[]);
    assert_eq!(sql(), "E3");
}

/// What does not match its requested target is refused for that target alone.
#[test]
fn a_target_that_is_not_what_was_configured_gets_no_result() {
    let rig = Rig::new(PRODUCT);
    rig.git(&["update-ref", "refs/remotes/origin/master", "HEAD"]);
    let linked = rig.add_worktree("lane two");
    let gone = rig.add_worktree("gone");
    std::fs::remove_dir_all(&gone).unwrap();
    let unregistered = rig.base.path().join("elsewhere");
    std::fs::create_dir(&unregistered).unwrap();
    for (name, lane_2, expected) in [
        ("linked", Some(&linked), None),
        ("null", None, Some("lane_2 ROOT_INVALID -")),
        ("prunable", Some(&gone), Some("lane_2 ROOT_INVALID -")),
        (
            "unregistered",
            Some(&unregistered),
            Some("lane_2 ROOT_INVALID -"),
        ),
    ] {
        let snapshot = rig.collect(lane_2.map(PathBuf::as_path), "lane_2,origin/master");
        assert_eq!(gaps(&snapshot), Vec::from_iter(expected), "{name}");
        assert!(snapshot.bindings.contains_key("origin/master"), "{name}");
    }

    // A configured lane 1 that is not the approved main worktree.
    let mut context = rig.context(None);
    let config = rig.base.path().join("other.json");
    let roots = serde_json::json!({"roots": {"lane_1": unregistered}});
    std::fs::write(&config, roots.to_string()).unwrap();
    context.machine_config = Some(config.clone());
    let snapshot = SourceGuard::new(context.clone())
        .collect(os("lane_1,origin/master"))
        .unwrap();
    assert_eq!(gaps(&snapshot), ["lane_1 ROOT_INVALID -"]);

    // A machine file that cannot be used, and none at all.
    std::fs::write(&config, "{").unwrap();
    let guard = SourceGuard::new(context.clone());
    let snapshot = guard
        .collect(os("lane_1,production,origin/master"))
        .unwrap();
    assert_eq!(
        gaps(&snapshot),
        ["lane_1 ROOT_INVALID -", "production ROOT_INVALID -"]
    );
    assert_eq!(snapshot.inventories.len(), 1);
    context.machine_config = None;
    let guard = SourceGuard::new(context.clone());
    assert!(guard.collect(os("lane_1,origin/master")).is_err());
    assert!(guard.collect(os("origin/master")).unwrap().gaps.is_empty());

    // A linked worktree, or a directory inside the main one, is no main worktree.
    for root in [linked, rig.main.join("os_organism")] {
        context.repo_root = root;
        let guard = SourceGuard::new(context.clone());
        let snapshot = guard.collect(os("origin/master")).unwrap();
        assert_eq!(gaps(&snapshot), ["origin/master ROOT_INVALID -"]);
        assert!(snapshot.inventories.is_empty());
    }

    // The verified export is DevInfra's own evidence: never read from Git.
    let export = br#"{"schema_version":1,"repository":"Os-DevInfra","scope":"selected","targets":["export"]}"#;
    let snapshot = guard.collect(Request::parse(export).unwrap()).unwrap();
    assert_eq!(gaps(&snapshot), ["export CAPTURE_MISSING -"]);
}

/// A missing object, a path that cannot be represented and a file too large
/// to probe withhold the whole inventory; a link and a submodule are listed.
#[test]
fn an_incomplete_tree_is_withheld_and_an_unsupported_entry_is_listed() {
    let rig = Rig::new(PRODUCT);
    rig.git(&["update-ref", "refs/remotes/origin/master", "HEAD"]);
    let lane_2 = rig.add_worktree("lane two");
    let blob = rig.git(&["rev-parse", "HEAD:os_organism/E3/store.sql"]);
    let commit = rig.git(&["rev-parse", "HEAD"]);

    let records = format!("120000 blob {blob}\tlink\0160000 commit {commit}\tmodule\0");
    rig.commit_tree(records.as_bytes());
    let snapshot = rig.collect(Some(&lane_2), "lane_1,lane_2");
    assert_eq!(
        gaps(&snapshot),
        [
            "lane_1 LAYOUT -",
            "lane_1 UNSUPPORTED_ENTRY link",
            "lane_1 UNSUPPORTED_ENTRY module"
        ]
    );
    let rows = &snapshot.inventories[&snapshot.bindings["lane_1"].commit].rows;
    let blobs: Vec<bool> = rows.iter().map(|row| row.blob.is_some()).collect();
    assert_eq!(blobs, [true, false]);

    rig.commit_tree(&[format!("100644 blob {blob}\t").as_bytes(), b"\xff.py\0"].concat());
    let snapshot = rig.collect(Some(&lane_2), "lane_1,lane_2");
    assert_eq!(gaps(&snapshot), ["lane_1 READ_FAILED -"]);
    assert_eq!(snapshot.bindings.keys().collect::<Vec<_>>(), [&"lane_2"]);

    rig.commit_tree(format!("100644 blob {}\tx.py\0", "b".repeat(40)).as_bytes());
    let snapshot = rig.collect(None, "lane_1");
    assert_eq!(gaps(&snapshot), ["lane_1 READ_FAILED -"]);

    rig.git(&["checkout", "-q", "-f", &commit]);
    let large = rig.commit(&[("data", &"x".repeat(2000)), ("os_organism/EC/a.py", "x")]);
    let mut context = rig.context(None);
    context.limits.bytes = 1000;
    let guard = SourceGuard::new(context);
    let snapshot = guard.collect(os("lane_1,origin/master")).unwrap();
    assert_eq!(gaps(&snapshot), ["lane_1 LIMIT data"]);
    assert_eq!(
        snapshot.bindings.keys().collect::<Vec<_>>(),
        [&"origin/master"]
    );
    assert_eq!(snapshot.inventories.len(), 1);

    // Two targets on one commit whose object is lost: a gap for each.
    rig.git(&["update-ref", "refs/remotes/origin/master", &large]);
    rig.git(&[
        "-C",
        lane_2.to_str().unwrap(),
        "checkout",
        "-q",
        "--detach",
        &large,
    ]);
    rig.git(&["checkout", "-q", "--detach", &commit]);
    rig.lose(&large);
    let snapshot = rig.collect(Some(&lane_2), "lane_1,lane_2");
    assert_eq!(gaps(&snapshot), ["lane_2 COMMIT_UNAVAILABLE -"]);
    assert_eq!(snapshot.bindings.keys().collect::<Vec<_>>(), [&"lane_1"]);
}
