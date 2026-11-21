//! The Observer skeleton's command-line contract, run against the built binary.
//! These are the only executed tests of the skeleton (BL-183 AP-3).

use std::process::{Command, Output};

fn run(argument: &str) -> Output {
    Command::new(env!("CARGO_BIN_EXE_epoptis-observer"))
        .arg(argument)
        .output()
        .expect("the built epoptis-observer binary starts")
}

#[test]
fn version_prints_name_and_version_and_exits_zero() {
    let output = run("--version");
    assert_eq!(output.status.code(), Some(0));
    assert_eq!(
        String::from_utf8_lossy(&output.stdout),
        format!("{} {}\n", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"))
    );
    assert!(output.stderr.is_empty());
}

#[test]
fn unknown_argument_exits_two_with_usage() {
    let output = run("--unknown");
    assert_eq!(output.status.code(), Some(2));
    assert!(output.stdout.is_empty());
    assert_eq!(
        String::from_utf8_lossy(&output.stderr),
        format!("usage: {} --version\n", env!("CARGO_PKG_NAME"))
    );
}
