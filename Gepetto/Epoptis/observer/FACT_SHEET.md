# Epoptis Observer — foundation (BL-192 AP-1)

## Purpose and boundary

The Epoptis Observer (BL-192) as a Rust project. AP-1 delivers the foundation: a lane-built
binary that reads its machine configuration file once, runs in the foreground of a visible
terminal and exits cleanly. It observes nothing yet. There is no listener, watcher,
scheduler, state file, collector, child process or Job Object code; the declared port is
reported, not bound. MainHost does not start the Observer: it is lane-started by hand
(below) and is not a service.

| File | Role |
|---|---|
| `Cargo.toml` | Package `epoptis-observer` 0.0.0, edition 2024, `rust-version = "1.100"`, `publish = false`; the 14 direct crates with their features. `[lints.cargo] unused_dependencies = "allow"`: the frozen baseline declares crates that later APs use, and Cargo 1.100 reports each unused one; remove the allow once every declared crate is used. |
| `Cargo.lock` | The Observer's own complete lock (lockfile version 4), all targets. Not shared with any other Rust project. Unchanged by AP-1. |
| `rust-toolchain.toml` | Selects toolchain 1.100.0, profile minimal, components rustfmt, clippy, llvm-tools, target `x86_64-pc-windows-msvc` for every cargo command run in this directory. Maintenance-guarded. |
| `src/main.rs` | Command line, start facts, foreground wait for the shutdown events (tokio current-thread runtime, `tokio::signal::windows`). |
| `src/config.rs` | The closed configuration schema and its refusals (serde_json `Value`, no derive, no generic loader); its unit tests. |
| `src/timestamp.rs` | UTC timestamps for console lines (`YYYY-MM-DDTHH:MM:SS.mmmZ`), no date-time crate. |
| `tests/api_probes.rs` | Seven compile-only API probes (below); compiled by `cargo test --no-run`, never run. |
| `tests/cli.rs` | The command-line contract against the built binary (`CARGO_BIN_EXE_epoptis-observer`): `--version`; usage and exit 2 for every other invocation; a refused configuration exits 1 with nothing printed on stdout. |

## Command line

| Invocation | Behaviour | Exit |
|---|---|---|
| `epoptis-observer --version` | Prints `epoptis-observer 0.0.0`. | 0 |
| `epoptis-observer run --config <path> --instance <id>` | Reads and validates `<path>` once for instance `<id>`. On success it installs the shutdown handlers, prints the timestamped start facts (instance, port, the three roots, the config path) and waits. Ctrl+C, Ctrl+Break or closing the console prints `<time> epoptis-observer shutdown (ctrl_c\|ctrl_break\|console_close)`. Writes to a console that has gone away are ignored, so a close still exits 0. | 0 |
| the same, invalid configuration | One refusal line on stderr (below); no start fact, no runtime, nothing started. | 1 |
| anything else (no argument, unknown or repeated option, missing value, empty instance, extra argument) | `usage: epoptis-observer --version \| epoptis-observer run --config <path> --instance <id>` on stderr. | 2 |

The two `run` options may come in either order; each must appear exactly once.

## Configuration file

One JSON file per machine, `D:\Gepetto_Local\machine-config\observer.local.json` on this
host. It sits beside the lane-provision inputs, which read only their own two named files
(`client_topology.local.json`, `registry_placement.local.json`), so this file does not affect
them. The schema is closed and typed:

```json
{
  "roots": { "production": "D:\\Gepetto_Prod\\current", "lane_1": "D:\\Gepetto_Os", "lane_2": "D:\\Gepetto_Os_Worktrees\\lane-2" },
  "instances": { "lane-1": { "port": 18900 }, "lane-2": { "port": 28900 } }
}
```

- `roots` holds exactly `production`, `lane_1` and `lane_2`. Each is an absolute Windows path,
  or `null` when that root does not exist on this machine.
- `instances` maps an instance id to exactly `{ "port": <integer 1..65535> }`.
- The file is read once at start. There is no reload, overlay, environment override or
  fallback. The Observer neither imports nor reads `Gepetto/config`.

Every refusal is one line naming the file, the entry (a dotted path) and its value:
`observer configuration refused: <file>: <entry> = <value>: <reason>`. The checks run in this
order, and the first failure is reported:

| Refusal | Entry / value shown |
|---|---|
| file unreadable; not JSON; top level not an object | `<file>` / `<unread>`; `<document>` / `<unparsed>`; `<document>` / the value |
| unknown key (top level, in `roots`, in an instance) | e.g. `roots.lane_3` / `"D:\\X"` |
| required key missing | e.g. `roots.lane_2` / `<absent>` |
| a root that is neither a string nor null | e.g. `roots.production` / `7` |
| relative root (also drive-relative `D:x`) | e.g. `roots.lane_1` / `"Gepetto_Os"` |
| duplicate non-null root (compared case-insensitively, either separator, trailing separator ignored) | the later root / its value, naming the earlier one |
| instance declaration that is not an object; port that is not an integer | e.g. `instances.lane-1.port` / `"18900"` |
| port outside 1..65535 | e.g. `instances.lane-1.port` / `70000` |
| duplicate port | the later instance in key order / its port, naming the earlier one |
| requested instance not declared | `instances.<id>` / `<absent>` |

## Lane command

`Gepetto/Epoptis/dependency_reporting/Invoke-Observer.ps1` builds and starts the Observer of
the lane it lives in (three levels above it). It sits in the Epoptis reporter package, whose
prefix the `epoptis.dependency_reporting` Family bounds, and not under `observer/**`, which has
no Family and plans GLOBAL.

- `build` follows the Commands rules below. It runs the release profile from this
  directory, with `RUSTUP_AUTO_INSTALL=0`, `CARGO_NET_OFFLINE=true`, `RUSTC_WRAPPER` and
  `RUSTFLAGS` unset, and `--offline --frozen --target x86_64-pc-windows-msvc`. The target
  directory is `<lane drive>\Temp\epoptis-observer\<first 12 hex of sha256(lowercase lane root)>`,
  outside the repository and short. The caller's environment is restored afterwards. It then
  writes `epoptis-observer.receipt.json` beside
  `x86_64-pc-windows-msvc\release\epoptis-observer.exe`, atomically, UTF-8 without BOM. The
  receipt has exactly these keys:
  - `schema` (1), `crate`, `version` (the binary's `--version` output);
  - `commit` (HEAD) and `dirty`: any porcelain entry under `Gepetto/Epoptis/observer`;
  - `cargo_lock_sha256`, checked unchanged across the build, and `binary_sha256`;
  - `toolchain{rustc,cargo}` (`-V` output), `target`, `profile`, `lane_root`, `built_at` (UTC).
- `start -Instance <id> [-Config <path>]` never builds. `-Config` defaults to the machine file.
  It refuses with exit 2 when any of these holds:
  - `-Instance` is missing;
  - the binary or the receipt is missing;
  - the receipt is not JSON or its key set differs;
  - the receipt's `cargo_lock_sha256` differs from the lane's `Cargo.lock`;
  - the binary's sha256 differs from the receipt.

  Otherwise it runs `epoptis-observer run --config <Config> --instance <id>` in the foreground
  of the calling terminal and returns the Observer's exit code.
- Exit codes: 0 success, 1 build or tool failure, 2 refused.

## How versions are owned

## How versions are owned

| What | Owner | Change path |
|---|---|---|
| Direct crate versions | The BL-183 baseline frozen at 2026-11-20T14:47Z, with notify raised to 9.0.0 by PL ruling (2026-11-21): tokio 1.54.1, tokio-util 0.7.20, axum 0.8.9, tower 0.5.3, tower-http 0.7.1, notify 9.0.0, windows-sys 0.61.2, sysinfo 0.40.4, serde 1.0.229, serde_json 1.0.154, arc-swap 1.9.5, tempfile 3.27.0, tracing 0.1.44, tracing-subscriber 0.3.23. | A new version or crate is a Dependency Renewal / BL-192 delta that resolves, reviews, fetches and qualifies it; never an ad-hoc `cargo update`. |
| Resolved graph | `Cargo.lock`; every build runs `--locked` or `--frozen`, so a stale lock refuses. | Regenerated only with an approved version change. |
| Features | `Cargo.toml`, the smallest set per crate: default features off where they add unneeded code, `full` never used. | With the BL-192 code that needs them. |
| Toolchain pin | `rust-toolchain.toml` here, equal to `tools/rust/tool-pins.toml` `[toolchain]`, which the host provisioner installs (`tools/Invoke-RustProvision.ps1`). | MX only, together with `tools/rust/tool-pins.toml`. |

Feature choices: tokio `rt, rt-multi-thread, macros, net, time, sync, process, io-util, signal,
fs`; tokio-util none (`sync::CancellationToken` is ungated); axum `http1, tokio, json` (router
is ungated; `serve` needs `tokio` with `http1`); tower none (`Service`, `Layer`,
`ServiceBuilder` are ungated); tower-http `cors`; notify none (the Windows
`ReadDirectoryChangesWatcher` needs no feature; in 9.0.0 the default still only adds macOS
FSEvents, and the new `futures`/`tokio` handler features are not enabled); windows-sys
`Win32_Foundation, Win32_System_Threading, Win32_System_JobObjects, Win32_Storage_FileSystem,
Win32_Security` (`Win32_Security` because windows-sys compiles `CreateJobObjectW`, whose first
parameter is `*const SECURITY_ATTRIBUTES`, only with it);
sysinfo `system` (processes); serde default `std` + `derive`; serde_json default `std`;
arc-swap none; tempfile default `getrandom` (OS-seeded temporary names; without it the crate
documents that names may be predictable); tracing `std` (no `attributes` proc-macro);
tracing-subscriber `fmt` (plain formatter: no `ansi`, `env-filter`, `tracing-log`, `smallvec`).

## Compile-only API probes

`tests/api_probes.rs` checks that the frozen graph offers the API and feature combinations
BL-192 needs. Each probe is a plain function carrying only `#[allow(dead_code)]`; there is no
`#[test]`, so nothing is executed and no listener, watcher, process, timer, job object or file is
created.

- **Type and feature admission** is proved by the normal build: a missing feature or a changed
  API in a locked version fails `cargo test --no-run` (shown once: without tower-http `cors` the
  import of `tower_http::cors` fails with E0432). The normal build does **not** link the probes:
  rustc generates no code for uncalled functions, so their Win32 imports are absent from that
  test binary.
- **Link proof** is a separate build with `RUSTFLAGS=-Clink-dead-code` (Commands below): it
  generates and links every probe, and the probe binary then imports the Win32 functions named by
  P3, P4 and P7.

| Probe | BL-192 responsibility guarded | APIs referenced | Features relied on |
|---|---|---|---|
| P1 `p1_http_router_cors` | Local HTTP/JSON surface with CORS | axum `Router`, `routing::get().post()`, `Json` extractor/response, `axum::serve` on `tokio::net::TcpListener`; tower `ServiceBuilder::layer`; tower-http `CorsLayer`, `AllowOrigin::exact`, `http::{HeaderValue, Method}` | axum `tokio`, `http1`, `json`; tokio `net`; tower-http `cors`; serde `derive` |
| P2 `p2_process_cancellation` | Child-process supervision and shutdown | `runtime::Builder::new_multi_thread().enable_all()`, `process::Command` (`kill_on_drop`, `spawn`), `Child::{wait, kill, start_kill}`, `select!`, `time::sleep`; tokio-util `CancellationToken::{child_token, cancelled}` | tokio `rt-multi-thread`, `process`, `time`, `macros` |
| P3 `p3_job_object` | Windows process ownership (kill on close) | `OpenProcess` (`PROCESS_SET_QUOTA`, `PROCESS_TERMINATE`), `CloseHandle`, `CreateJobObjectW`, `SetInformationJobObject` with `JobObjectExtendedLimitInformation` / `JOBOBJECT_EXTENDED_LIMIT_INFORMATION` / `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`, `AssignProcessToJobObject`; tokio `Child::raw_handle` as `HANDLE` | windows-sys `Win32_Foundation`, `Win32_System_Threading`, `Win32_System_JobObjects`, `Win32_Security` |
| P4 `p4_watcher` | File observation (every call it makes is unchanged in notify 9.0.0 per its changelog and migration guide) | `notify::recommended_watcher` typed as `ReadDirectoryChangesWatcher` (the Windows backend), `Watcher::watch` with `RecursiveMode::Recursive`, `Event`/`EventKind`/`ModifyKind::Name`; tokio `mpsc::UnboundedSender` | notify none; tokio `sync`; tracing `std` |
| P5 `p5_publish_and_persist` | State publication and atomic persistence | `ArcSwap::{store, load_full, load}` of `Arc<Snapshot>`; `serde_json::{to_writer_pretty, from_slice}`; `NamedTempFile::{new_in, as_file, persist}` (replace in the target directory) | serde `derive`; serde_json default; tempfile default `getrandom`; arc-swap none |
| P6 `p6_tracing` | Diagnostics | `info_span!`, `info!`, `debug!`, `warn!` (P4), `subscriber::with_default`; tracing-subscriber `fmt()` with `with_ansi(false)`, `with_target`, `with_max_level`, `with_writer`, `finish`, `try_init` | tracing `std`; tracing-subscriber `fmt` |
| P7 `p7_process_inspection`, `p7_signal_and_files`, `p7_replace_file` | Process inspection, shutdown signal, async file I/O, Win32 atomic replace | sysinfo `System::new` (returns `Result` in 0.40), `refresh_processes(ProcessesToUpdate::All, ..)`, `refresh_processes_specifics(ProcessesToUpdate::Some, .., ProcessRefreshKind::nothing().with_exe(UpdateKind::OnlyIfNotSet))`, `Process::{pid, parent, exe, start_time}`; `tokio::signal::ctrl_c`; `tokio::fs::{write, OpenOptions, File}` with `AsyncReadExt::read_to_end`, `AsyncWriteExt::{write_all, flush}`, `File::sync_all`; `MoveFileExW` with `MOVEFILE_REPLACE_EXISTING \| MOVEFILE_WRITE_THROUGH` | sysinfo `system`; tokio `signal`, `fs`, `io-util`; windows-sys `Win32_Storage_FileSystem` |

**Compile-only until replaced.** The probes are not regression tests and are never run. A
BL-192 AP removes a probe once real code uses that probe's API, and covers the code with its own
tests. Every declared direct crate and feature is still referenced by at least one probe.

AP-1 removed none. Its real code uses `tokio::signal::windows::{ctrl_c, ctrl_break, ctrl_close}`
on a current-thread runtime, not P7's `tokio::signal::ctrl_c` or P2's multi-thread runtime. It
reads `serde_json::from_slice` into an untyped `Value`, not P5's typed `Snapshot`. No probe's API
is wholly in use.

## Commands

For a lane build and start use the lane command above. The commands below are the
qualification set. Run them from `Gepetto/Epoptis/observer`, so `rust-toolchain.toml` selects 1.100.0, with
`RUSTUP_AUTO_INSTALL=0` (a missing toolchain or component refuses instead of installing),
`CARGO_TARGET_DIR` outside the repository (no `target` directory is ignored here) and short
(for example `D:\Temp\<name>`), and `RUSTC_WRAPPER` unset. A short target path is required:
`link.exe` fails with LNK1104 at a 260-character path, and `cargo llvm-cov` adds a directory
level (`llvm-cov-target`) below `CARGO_TARGET_DIR`.

```powershell
$env:RUSTUP_AUTO_INSTALL = '0'
$env:CARGO_TARGET_DIR = '<scratch directory outside the repository>'
cargo fetch --locked --target x86_64-pc-windows-msvc
cargo check --offline --frozen --target x86_64-pc-windows-msvc
cargo test --no-run --offline --frozen --target x86_64-pc-windows-msvc
cargo clippy --all-targets --offline --frozen --target x86_64-pc-windows-msvc
cargo fmt --all -- --check
cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --frozen --offline
```

Qualification runs in the offline form, each build in its own fresh
`CARGO_TARGET_DIR`, `RUSTFLAGS` absent except for the link proof:

```powershell
$env:CARGO_NET_OFFLINE = 'true'
$env:HTTP_PROXY = $env:HTTPS_PROXY = $env:ALL_PROXY = $env:CARGO_HTTP_PROXY = 'http://127.0.0.1:9'
# link proof: generates and links the uncalled probes
$env:RUSTFLAGS = '-Clink-dead-code'
cargo test --no-run --offline --frozen --target x86_64-pc-windows-msvc
Remove-Item Env:RUSTFLAGS
# two independent release builds, compared byte for byte
cargo build --release --offline --frozen --target x86_64-pc-windows-msvc
# counter-proof: an empty CARGO_HOME must refuse without downloading
#   (toolchain cargo.exe/rustc.exe called by path, RUSTUP_HOME the real one)
cargo test --offline --frozen --target x86_64-pc-windows-msvc
cargo nextest run --offline --frozen --target x86_64-pc-windows-msvc
cargo llvm-cov nextest --summary-only --offline --frozen --target x86_64-pc-windows-msvc
```

`cargo fetch --target x86_64-pc-windows-msvc` caches the Windows graph only; lock entries for
other platforms (inotify, kqueue, objc2, rustix, wasi and similar) are locked but not fetched.
