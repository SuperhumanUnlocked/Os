//! The Observer's command-line contract, run against the built binary.

use std::io::Write;
use std::process::{Command, Output};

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

/// Anything but `--version` or a complete `run` is usage, exit 2, nothing started.
#[test]
fn every_other_invocation_exits_two_with_usage() {
    let usage = format!(
        "usage: {name} --version | {name} run --config <path> --instance <id>\n",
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
             "instances":{"lane-1":{"port":70000}}}"#,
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
