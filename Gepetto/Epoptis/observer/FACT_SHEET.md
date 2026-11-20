# Epoptis Observer — Cargo skeleton with frozen dependency lock

## Purpose and boundary

The future Epoptis Observer (BL-192) as a Rust project. Today it holds only the declared direct
dependency set, its own complete `Cargo.lock` and a bounded binary skeleton, so that the
dependency graph, cache and Windows build can be qualified before any behaviour exists.

**No behaviour until BL-192.** `src/main.rs` uses no dependency and does no I/O beyond
stdout/stderr: `epoptis-observer --version` prints `epoptis-observer 0.0.0` and exits 0; any
other invocation prints one usage line to stderr and exits 2. No HTTP, watcher, scheduler,
lifecycle, governance or IPC code. Cargo 1.100 therefore reports `unused dependency` for the
direct crates; that is expected for the skeleton.

| File | Role |
|---|---|
| `Cargo.toml` | Package `epoptis-observer` 0.0.0, edition 2024, `rust-version = "1.100"`, `publish = false`; the 14 direct crates with their features. |
| `Cargo.lock` | The Observer's own complete lock (lockfile version 4), all targets. Not shared with any other Rust project. |
| `rust-toolchain.toml` | Selects toolchain 1.100.0, profile minimal, components rustfmt, clippy, llvm-tools, target `x86_64-pc-windows-msvc` for every cargo command run in this directory. |
| `src/main.rs` | The `--version` skeleton. |

## How versions are owned

| What | Owner | Change path |
|---|---|---|
| Direct crate versions | The frozen BL-183 AP-0 baseline (as-of 2026-11-20T14:47Z): tokio 1.54.1, tokio-util 0.7.20, axum 0.8.9, tower 0.5.3, tower-http 0.7.1, notify 8.2.2, windows-sys 0.61.2, sysinfo 0.40.4, serde 1.0.229, serde_json 1.0.154, arc-swap 1.9.5, tempfile 3.27.0, tracing 0.1.44, tracing-subscriber 0.3.23. | A new version or crate is a Dependency Renewal / BL-192 delta that resolves, reviews, fetches and qualifies it; never an ad-hoc `cargo update`. |
| Resolved graph | `Cargo.lock`; every build runs `--locked` or `--frozen`, so a stale lock refuses. | Regenerated only with an approved version change. |
| Features | `Cargo.toml`, the smallest set per crate: default features off where they add unneeded code, `full` never used. | With the BL-192 code that needs them. |
| Toolchain pin | `rust-toolchain.toml` here, equal to `tools/rust/tool-pins.toml` `[toolchain]`, which the host provisioner installs (`tools/Invoke-RustProvision.ps1`). | MX only, together with `tools/rust/tool-pins.toml`. |

Feature choices: tokio `rt, rt-multi-thread, macros, net, time, sync, process, io-util, signal,
fs`; tokio-util none (`sync::CancellationToken` is ungated); axum `http1, tokio, json` (router
is ungated; `serve` needs `tokio` with `http1`); tower none (`Service`, `Layer`,
`ServiceBuilder` are ungated); tower-http `cors`; notify none (the Windows
`ReadDirectoryChangesWatcher` needs no feature; the default only adds macOS FSEvents); windows-sys
`Win32_Foundation, Win32_System_Threading, Win32_System_JobObjects, Win32_Storage_FileSystem`;
sysinfo `system` (processes); serde default `std` + `derive`; serde_json default `std`;
arc-swap none; tempfile default `getrandom` (OS-seeded temporary names; without it the crate
documents that names may be predictable); tracing `std` (no `attributes` proc-macro);
tracing-subscriber `fmt` (plain formatter: no `ansi`, `env-filter`, `tracing-log`, `smallvec`).

## Commands

Run from `Gepetto/Epoptis/observer`, so `rust-toolchain.toml` selects 1.100.0, with
`RUSTUP_AUTO_INSTALL=0` (a missing toolchain or component refuses instead of installing),
`CARGO_TARGET_DIR` outside the repository (no `target` directory is ignored here), and
`RUSTC_WRAPPER` unset:

```powershell
$env:RUSTUP_AUTO_INSTALL = '0'
$env:CARGO_TARGET_DIR = '<scratch directory outside the repository>'
cargo fetch --locked --target x86_64-pc-windows-msvc
cargo check --offline --frozen --target x86_64-pc-windows-msvc
cargo fmt --all -- --check
cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --frozen --offline
```

`cargo fetch --target x86_64-pc-windows-msvc` caches the Windows graph only; lock entries for
other platforms (inotify, kqueue, objc2, rustix, wasi and similar) are locked but not fetched.
API probes, offline `cargo test --no-run` and release builds are later BL-183 AP-3 work.
