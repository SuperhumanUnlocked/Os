//! Epoptis Observer: behaviour-free skeleton (BL-183 AP-3). No behaviour until BL-192.
//!
//! `--version` prints the package name and version and exits 0; any other
//! invocation prints one usage line and exits 2. No dependency is used.

use std::process::ExitCode;

fn main() -> ExitCode {
    let args: Vec<std::ffi::OsString> = std::env::args_os().skip(1).collect();
    if args.len() == 1 && args[0] == "--version" {
        println!("{} {}", env!("CARGO_PKG_NAME"), env!("CARGO_PKG_VERSION"));
        ExitCode::SUCCESS
    } else {
        eprintln!("usage: {} --version", env!("CARGO_PKG_NAME"));
        ExitCode::from(2)
    }
}
