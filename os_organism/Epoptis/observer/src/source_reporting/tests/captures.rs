//! Owner evidence: the production release and the DevInfra export, each from
//! a capture. No path a capture names exists here, so every accepted one is
//! also a replay without access to the release or the export.

use serde_json::{Value, json};

use super::*;
use crate::source_reporting::evidence::{Capture, bind_export, bind_release, sha256};

/// Vectors the Python owners are held to as well
/// (`source_reporting/tests/test_source_inputs.py`).
const RELEASE_LINES: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../source_reporting/fixtures/release-identity.json"
));
const DOMAINS: &str = include_str!(concat!(
    env!("CARGO_MANIFEST_DIR"),
    "/../source_reporting/fixtures/domains.json"
));

const CURRENT: &str = r"D:\No Prod\current";
const RELEASE: &str = r"D:\No Prod\releases\v2";
const OBSERVED: &str = "2026-12-22T10:11:12.345Z";

fn capture(text: &str) -> Capture {
    Capture::of(text.as_bytes().to_vec()).unwrap()
}

/// `text` with the first `from` as `to`; a case that changes nothing is none.
fn altered(text: &str, from: &str, to: &str) -> String {
    assert!(text.contains(from), "{from} is not in {text}");
    text.replacen(from, to, 1)
}

fn release_line(commit: &str) -> String {
    format!(
        "release | OK | tag=v2 x | commit={commit} | rehearsal=False | root={RELEASE} | production=True"
    )
}

fn release_capture(stdout: &str) -> String {
    json!({"v": 1, "target": "production", "observed_at": OBSERVED,
           "call": {"exit": 0, "stdout": stdout},
           "current": CURRENT, "before": RELEASE, "after": RELEASE})
    .to_string()
}

#[test]
fn a_capture_digest_is_sha_256() {
    for (input, expected) in [
        (
            &b""[..],
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        ),
        (
            b"abc",
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
        ),
        (
            b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
            "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1",
        ),
    ] {
        let digest = sha256(input).unwrap();
        assert_eq!(digest.as_str(), format!("sha256:{expected}"));
    }
}

/// Every line the release owner prints is read as the shared vectors say, with
/// either line end or none.
#[test]
fn the_release_owners_lines_are_read_as_the_shared_vectors_say() {
    let cases: Vec<Value> = serde_json::from_str(RELEASE_LINES).unwrap();
    assert!(cases.len() >= 5);
    for case in cases {
        let line = case["stdout"].as_str().unwrap().replace("<root>", RELEASE);
        let line = line.strip_suffix('\n').unwrap();
        for end in ["", "\n", "\r\n"] {
            let text = release_capture(&format!("{line}{end}"));
            let pin = bind_release(&capture(&text), Path::new(CURRENT));
            let found = pin.map(|pin| json!({"tag": pin.tag, "commit": pin.commit}));
            let expected = match &case["accepted"] {
                Value::Null => Err(GapCode::CaptureInvalid),
                accepted => Ok(accepted.clone()),
            };
            assert_eq!(found, expected, "{} {end:?}", case["name"]);
        }
    }
}

#[test]
fn a_release_capture_that_proves_no_active_release_is_refused() {
    let line = release_line(&"1".repeat(40));
    let bind = |text: &str| bind_release(&capture(text), Path::new("d:/no prod/CURRENT/"));
    let valid = release_capture(&line);
    let pin = bind(&valid).unwrap();
    assert_eq!(pin.tag.as_deref(), Some("v2 x"));
    assert_eq!(
        Some(pin.reference),
        sha256(valid.as_bytes()).map(|d| d.as_str().into())
    );

    for (name, from, to) in [
        ("two line ends", "production=True", "production=True\n\n"),
        ("a line before", "release |", "note\nrelease |"),
        ("a field missing", " | rehearsal=False", ""),
        (
            "a field twice",
            " | rehearsal=False",
            " | rehearsal=False | rehearsal=False",
        ),
        ("a field more", "production=True", "production=True | x=1"),
        ("another order", "OK | tag=v2 x", "tag=v2 x | OK"),
        ("no tag", "tag=v2 x", "tag="),
        ("a short commit", "commit=1", "commit="),
        ("an upper-case commit", "commit=1", "commit=A"),
        ("a relative root", "root=D:", "root=D"),
    ] {
        let text = release_capture(&altered(&line, from, to));
        assert_eq!(bind(&text), Err(GapCode::CaptureInvalid), "{name}");
    }
    let other = r#""D:\\No Prod\\releases\\v1""#;
    let physical = r#""D:\\No Prod\\releases\\v2""#;
    for (name, from, to) in [
        ("exit 1", r#""exit":0"#, r#""exit":1"#),
        ("another version", r#""v":1"#, r#""v":2"#),
        ("another target", r#""production""#, r#""export""#),
        ("a local time", "12.345Z", "12.345+01:00"),
        (
            "a switch after",
            &format!(r#""after":{physical}"#),
            &format!(r#""after":{other}"#),
        ),
        (
            "a switch before",
            &format!(r#""before":{physical}"#),
            &format!(r#""before":{other}"#),
        ),
        ("another alias", r"No Prod\\current", r"Other\\current"),
        (
            "a relative path",
            r#""D:\\No Prod\\current""#,
            r#""current""#,
        ),
        ("a field missing", r#","v":1"#, ""),
        ("an unknown field", "{", r#"{"note":1,"#),
        ("a repeated field", "{", r#"{"v":1,"#),
        ("an escaped repeated field", "{", r#"{"\u0076":1,"#),
        (
            "a repeated field of the call",
            r#""call":{"#,
            r#""call":{"exit":0,"#,
        ),
        ("a second document", "}", "}{}"),
    ] {
        let text = altered(&valid, from, to);
        assert_eq!(bind(&text), Err(GapCode::CaptureInvalid), "{name}: {text}");
    }
}

/// A release of either layout, and the older one again after a rollback: its
/// own commit from the Product's Git, whatever the lane is on.
#[test]
fn production_is_the_captured_commit_of_the_products_git() {
    let rig = Rig::new(&[("Gepetto/__init__.py", ""), ("Gepetto/MK/a.py", "x")]);
    let v1 = rig.git(&["rev-parse", "HEAD"]);
    std::fs::remove_dir_all(rig.main.join("Gepetto")).unwrap();
    let v2 = rig.commit(&[
        ("os_organism/__init__.py", ""),
        ("os_organism/M2/a.py", "x"),
    ]);

    let base = rig.base.path();
    let context = rig.context(None);
    let config = context.machine_config.clone().unwrap();
    let roots = json!({"roots": {"production": CURRENT, "lane_1": rig.main}});
    std::fs::write(config, roots.to_string()).unwrap();
    let file = base.join("release capture.json");
    let collect = |files: &[&Path]| {
        let context = files.iter().fold(context.clone(), |context, file| {
            context
                .with_capture("production", file.to_path_buf())
                .unwrap()
        });
        let guard = SourceGuard::new(context);
        let git = Git::new(&guard.context);
        let snapshot = guard.collect_with(&git, os("lane_1,production")).unwrap();
        (snapshot, git.calls.into_inner())
    };

    for (commit, domain, listings) in [(&v2, "M2", 1), (&v1, "MK", 2)] {
        let text = release_capture(&format!("{}\r\n", release_line(commit)));
        std::fs::write(&file, &text).unwrap();
        let (snapshot, calls) = collect(&[&file]);
        assert_eq!(gaps(&snapshot), [""; 0]);
        let binding = serde_json::to_value(&snapshot.bindings["production"]).unwrap();
        let expected = json!({"commit": commit, "observed_at": OBSERVED, "tag": "v2 x",
            "ref": sha256(text.as_bytes()), "tree": rig.git(&["rev-parse", &format!("{commit}^{{tree}}")])});
        assert_eq!(binding, expected);
        let rows = &snapshot.inventories[&Oid::parse(commit).unwrap()].rows;
        assert!(
            rows.iter().any(|row| row.domain.as_str() == domain),
            "{rows:?}"
        );
        let listed = calls.iter().filter(|call| call.contains("ls-tree")).count();
        assert_eq!(listed, listings, "one listing for a shared commit");
        assert_eq!(collect(&[&file]).0.to_json(), snapshot.to_json());
    }

    // What fails costs production alone.
    let absent = base.join("absent.json");
    let large = base.join("large.json");
    std::fs::File::create(&large)
        .unwrap()
        .set_len((8 << 20) + 1)
        .unwrap();
    let foreign = base.join("foreign.json");
    std::fs::write(&foreign, release_capture(&release_line(&"9".repeat(40)))).unwrap();
    let broken = base.join("broken.json");
    std::fs::write(&broken, "{").unwrap();
    for (files, code) in [
        (&[][..], "CAPTURE_MISSING"),
        (&[&absent], "CAPTURE_MISSING"),
        (&[&file, &file], "CAPTURE_INVALID"),
        (&[&broken], "CAPTURE_INVALID"),
        (&[&large], "LIMIT"),
        (&[&foreign], "COMMIT_UNAVAILABLE"),
        (&[&rig.main], "READ_FAILED"),
    ] {
        let files: Vec<&Path> = files.iter().map(|file| file.as_path()).collect();
        let (snapshot, _) = collect(&files);
        assert_eq!(gaps(&snapshot), [format!("production {code} -")]);
        assert_eq!(snapshot.bindings.keys().collect::<Vec<_>>(), [&"lane_1"]);
        assert_eq!(snapshot.inventories.len(), 1);
    }
    let refused = context.with_capture("lane_1", file.clone());
    assert!(refused.is_err(), "a Git target takes no capture");
}

const REVISION: &str = "abababababababababababababababababababab";
const HOST: &str = r"D:\No Product";

/// An export capture of `run` for the Product at `main`, with a script, an
/// empty file, a package marker and a document.
fn export_capture(main: &str, run: bool) -> String {
    let digest = "c".repeat(64);
    let identity = format!("sha256:{}", "d".repeat(64));
    let export = format!(r"{main}\.git\gepetto-devinfra\{REVISION}");
    let blob = "b".repeat(40);
    let empty = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391";
    let resolved = json!({
        "binding": {"source_root": r"D:\No DevInfra", "revision": REVISION, "export_identity": identity},
        "export": export, "binaries": {}});
    json!({"v": 1, "target": "export", "observed_at": OBSERVED,
        "call": {"exit": 0, "stdout": format!("{resolved}\r\n")},
        "repo_root": main, "executing_export": export, "require_run": run,
        "marker": {"schema_version": 1, "revision": REVISION, "tree": "e".repeat(40), "identity": identity,
            "files": [["hooks/run", "100755", blob, digest], ["hooks/keep", "100644", empty, digest],
                      ["os_devinfra/__init__.py", "100644", empty, digest], ["README.md", "100644", blob, digest]]},
        "headers": {"hooks/run": b"#!/bin/sh\n"}})
    .to_string()
}

fn devinfra(scope: &str) -> Request {
    let text = json!({"schema_version": 1, "repository": "Os-DevInfra", "scope": scope, "targets": ["export"]});
    Request::parse(text.to_string().as_bytes()).unwrap()
}

/// The export is listed from its capture alone: a retained run whose revision
/// no activation names and an export that is not on disk are both accepted,
/// and Git only confirms the Product root.
#[test]
fn an_export_is_listed_from_its_capture_alone() {
    let rig = Rig::new(PRODUCT);
    let main = rig.main.canonicalize().unwrap();
    let main = main.to_str().unwrap().strip_prefix(r"\\?\").unwrap();
    let file = rig.base.path().join("export.json");
    for (scope, run) in [("selected", false), ("run", true)] {
        let text = export_capture(main, run);
        std::fs::write(&file, &text).unwrap();
        let context = rig
            .context(None)
            .with_capture("export", file.clone())
            .unwrap();
        let guard = SourceGuard::new(context);
        let git = Git::new(&guard.context);
        let snapshot = guard.collect_with(&git, devinfra(scope)).unwrap();
        assert_eq!(gaps(&snapshot), [""; 0]);
        assert_eq!(git.calls.borrow().len(), 1, "{:?}", git.calls);
        assert_eq!(
            serde_json::to_value(&snapshot.bindings["export"]).unwrap(),
            json!({"commit": REVISION, "tree": "e".repeat(40), "ref": sha256(text.as_bytes()),
                   "observed_at": OBSERVED, "export_identity": format!("sha256:{}", "d".repeat(64))})
        );
        let rows: Vec<String> = snapshot.inventories[&Oid::parse(REVISION).unwrap()]
            .rows
            .iter()
            .map(|row| {
                format!(
                    "{} {} {} {}",
                    row.path,
                    row.class.as_str(),
                    row.evidence,
                    row.domain.as_str()
                )
            })
            .collect();
        assert_eq!(
            rows,
            [
                "README.md format .md DevInfra",
                "hooks/keep excluded empty-placeholder DevInfra",
                "hooks/run language shebang:sh DevInfra",
                "os_devinfra/__init__.py language .py DevInfra",
            ]
        );
    }
    // The last capture is of a run: no answer for the selected export.
    let context = rig.context(None).with_capture("export", file).unwrap();
    let snapshot = SourceGuard::new(context)
        .collect(devinfra("selected"))
        .unwrap();
    assert_eq!(gaps(&snapshot), ["export EXPORT_INVALID -"]);
    assert!(snapshot.bindings.is_empty() && snapshot.inventories.is_empty());
}

#[test]
fn an_export_capture_that_breaks_a_rule_or_disagrees_is_refused() {
    let common = format!(r"{HOST}\.git").to_lowercase();
    let bind = |text: &str| {
        bind_export(&capture(text), &[HOST.to_lowercase()], &common, Scope::Run)
            .map(|(_, _, entries)| entries.into_iter().find_map(|entry| entry.header))
    };
    let valid = export_capture(HOST, true);
    assert!(bind(&valid).is_ok());
    let header = serde_json::to_string(b"#!/bin/sh\n").unwrap();
    let bytes = |count: usize| serde_json::to_string(&vec![255_u8; count]).unwrap();
    assert_eq!(
        bind(&altered(&valid, &header, &bytes(128))),
        Ok(Some(vec![255; 128]))
    );
    assert_eq!(bind(&altered(&valid, &header, "[0]")), Ok(Some(vec![0])));

    let other = &"1".repeat(40)[..];
    let entry = r#"["README.md","#;
    let invalid = GapCode::CaptureInvalid;
    let disagrees = GapCode::ExportInvalid;
    for (name, from, to, code) in [
        ("129 bytes", &header[..], &bytes(129)[..], invalid),
        ("no byte", &header, "[]", invalid),
        ("256", &header, "[256]", invalid),
        ("a negative byte", &header, "[-1]", invalid),
        ("a fraction", &header, "[35.0]", invalid),
        ("a text element", &header, r##"["#"]"##, invalid),
        ("a text header", &header, r##""#!/bin/sh""##, invalid),
        (
            "a missing header",
            r#""headers":{"hooks/run""#,
            r#""headers":{"hooks/ran""#,
            invalid,
        ),
        (
            "a header too many",
            r#""headers":{"#,
            r#""headers":{"README.md":[1],"#,
            invalid,
        ),
        (
            "a repeated header",
            r#""headers":{"#,
            r#""headers":{"hooks/run":[1],"#,
            invalid,
        ),
        (
            "an escaped header",
            r#""headers":{"#,
            r#""headers":{"hooks\/\u0072un":[1],"#,
            invalid,
        ),
        ("a repeated field", "{", r#"{"require_run":true,"#, invalid),
        (
            "a repeated marker field",
            r#""marker":{"#,
            r#""marker":{"schema_version":1,"#,
            invalid,
        ),
        (
            "an escaped marker field",
            r#""marker":{"#,
            &format!(r#""marker":{{"\u0074ree":"{}","#, "e".repeat(40)),
            invalid,
        ),
        (
            "a repeated owner field",
            r#"{\"export_identity"#,
            &format!(r#"{{\"revision\":\"{REVISION}\",\"export_identity"#),
            invalid,
        ),
        (
            "an owner field more",
            r#"{\"export_identity"#,
            r#"{\"x\":1,\"export_identity"#,
            invalid,
        ),
        (
            "a binary",
            r#"\"binaries\":{"#,
            r#"\"binaries\":{\"rg\":\"x\""#,
            invalid,
        ),
        (
            "another marker version",
            r#""schema_version":1"#,
            r#""schema_version":2"#,
            invalid,
        ),
        (
            "an unusable digest",
            &"c".repeat(64),
            &"C".repeat(64),
            invalid,
        ),
        ("a link", "100755", "120000", invalid),
        (
            "a tuple too long",
            r#""hooks/run","#,
            r#""x","hooks/run","#,
            invalid,
        ),
        ("an absolute path", entry, r#"["/README.md","#, invalid),
        ("a drive", entry, r#"["C:README.md","#, invalid),
        ("a parent", entry, r#"["a/../README.md","#, invalid),
        ("a backslash", entry, r#"["..\\README.md","#, invalid),
        ("one path twice", entry, r#"["hooks/run","#, invalid),
        (
            "one path in another case",
            entry,
            r#"["OS_devinfra/__init__.py","#,
            invalid,
        ),
        (
            "a relative export",
            r#""executing_export":"D:"#,
            r#""executing_export":"D"#,
            invalid,
        ),
        // Well formed, and not one export.
        (
            "a failed resolution",
            r#""exit":0"#,
            r#""exit":2"#,
            disagrees,
        ),
        (
            "no required run",
            r#""require_run":true"#,
            r#""require_run":false"#,
            disagrees,
        ),
        (
            "another Product",
            r#""repo_root":"D:"#,
            r#""repo_root":"E:"#,
            disagrees,
        ),
        (
            "another executing export",
            r#""executing_export":"D:"#,
            r#""executing_export":"E:"#,
            disagrees,
        ),
        (
            "another selected export",
            r#"\"export\":\"D:"#,
            r#"\"export\":\"E:"#,
            disagrees,
        ),
        (
            "a changed marker",
            &format!(r#""identity":"sha256:{}"#, "d".repeat(64)),
            &format!(r#""identity":"sha256:{}"#, "f".repeat(64)),
            disagrees,
        ),
        (
            "a marker of another revision",
            &format!(r#""revision":"{REVISION}""#),
            &format!(r#""revision":"{other}""#),
            disagrees,
        ),
        (
            "a binding of another revision",
            &format!(r#"\"revision\":\"{REVISION}"#),
            &format!(r#"\"revision\":\"{other}"#),
            disagrees,
        ),
    ] {
        let text = altered(&valid, from, to);
        assert_eq!(bind(&text), Err(code), "{name}: {text}");
    }
}

/// The directory → domain table is the one `tools/check_import_boundaries.py`
/// uses, by the vectors both are held to.
#[test]
fn the_domains_are_those_of_the_shared_vectors() {
    let cases: Vec<Value> = serde_json::from_str(DOMAINS).unwrap();
    assert!(cases.len() >= 11);
    let marker = entry("os_organism/__init__.py", "100644", 0, None);
    let layout = classify::layout(&[marker]);
    for case in cases {
        let path = case["path"].as_str().unwrap();
        let row = classify::classify(&entry(path, "100644", 1, None), layout);
        assert_eq!(row.domain.as_str(), case["domain"], "{path}");
    }
}
