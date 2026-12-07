# Epoptis Observer — Fact Sheet

## Purpose and boundary

The Epoptis Observer is a Rust binary: one instance per Os instance (production, each lane),
selected in the machine configuration file. It reads that file once and keeps the instance's
durable current state: one state directory holding exactly `current.json` and `schedule.json`,
a batch API that publishes one complete generation per commit, crash-safe atomic replacement, a
single-writer lock and fail-closed start recovery. The ChangeSource watches the files that define
each dependency world in every configured root and yields hints and coverage (never facts); the
Coordinator records hinted subjects dirty/STALE once and queues them, runs at most one batch per
instance and waits out mutations with bounded backoff; the schedule makes each (guard, physical
environment) due Daily, Weekly or Monthly at 03:00 local time. A batch runs the unchanged
Dependency Reporter as a contained child (a kill-on-close Job Object), one target per batch,
validates its `latest.json` against closed types and commits the Reporter's verdicts, renamed,
as one generation with dependency rows per subject. The instance serves reads (GET `/health`,
`/current`, `/batch`, `/schedule`, `/databases` on `127.0.0.1:<port>`, one paired browser
origin; not authenticated), relays the other instances' own database observations in memory
(Relay, BL-194 B1-D7), stops in order on its per-instance named event (`stop`), and takes typed control
requests (status, scan, recovery, schedule) over a per-instance local named pipe, never over the
read listener.

**Lifecycle.** MainHost starts, observes and stops the Observer as its sixth, optional service
`epoptis` (`Gepetto/EC/bootstrap/FACT_SHEET.md`): `gepetto.cmd start` runs the lane command's
`check` and then `start` by port (Os port + 820) in a pane of the instance window, judges it by
the port's listener (the Observer binary) and `GET /health`, and `stop` runs the lane command's
`stop`. A missing binary, receipt or instance entry leaves it unstarted and the start
`DEGRADED_USABLE`; the five other services start regardless. In a release the binary is a sealed
tree file built at materialize (Lane command, release mode), and the release tools prove it
absent with `probe` before a pointer changes (`tools/release/README.md`, Fence). By hand, the
lane command starts an instance in the foreground of any terminal.

| File | Role |
|---|---|
| `Cargo.toml` | Package `epoptis-observer` 0.0.0, edition 2024, `rust-version = "1.100"`, `publish = false`; the 9 direct crates with their features and `tempfile` as the one dev-dependency (tests only). `cargo::unused_dependencies` reports none. |
| `Cargo.lock` | The Observer's own complete lock (lockfile version 4), all targets. Not shared with any other Rust project. |
| `rust-toolchain.toml` | Selects toolchain 1.100.0, profile minimal, components rustfmt, clippy, llvm-tools, target `x86_64-pc-windows-msvc` for every cargo command run in this directory. Maintenance-guarded. |
| `src/lib.rs` | Library crate `epoptis_observer` (Cargo's automatic `src/lib.rs` target): `change`, `collector`, `config`, `console`, `coordinator`, `port_contract`, `relay`, `runner`, `schedule`, `serve`, `state`, `stop`, `timestamp`. |
| `src/main.rs` | Command line, start facts with the state and watch summary, the foreground loop (tokio current-thread runtime, a 500 ms step, a 200 ms stop-event check, `tokio::signal::windows` shutdown events, Ctrl+C re-enabled at start), snapshot publication after every step, `stop`, `rebuild-state`. |
| `src/port_contract.rs` | **The port contract:** `OS_PORT_OFFSET = 820` (Observer port = Os port + 820), the paired origin. The one place the offset is written. |
| `src/serve.rs` | The read listener: binding, the request rules (Host, Origin, body, routes, preflight, query), the five routes (`/databases` from the relay board), the connection bound and idle close, on its own thread. |
| `src/relay.rs` | The relay of database observations between Observers (BL-194 B1-D7): the peers from the machine file, the one read-only request with its bounds, the admission, the in-memory `Board` and the `/databases` view, one thread per peer. |
| `src/relay/tests.rs`, `src/relay/fixtures/database-subject.json` | Admission (the peer's own observation; every inadmissible answer), the HTTP bounds against stand-in peers on loopback (redirect, status, oversize, chunked, wrong type, short body, garbage, closed, refused, hanging, stop), the board's states and times, the peers' source, the pace and stop of the threads. The fixture is `database@lane_1` as Lane 1's Observer committed it (generation 128, 2026-12-01). |
| `src/serve/tests.rs` | The listener on real loopback ports in raw HTTP/1.1: the CORS/preflight table, the Host table, the nonce table, routes and input bounds, reads equal to the committed state, the connection bound. |
| `src/stop.rs` | The per-instance stop event: its name, creation by the running instance, `request` (open, set, wait for the lock to be released); the shared vector of the name rule. |
| `src/control.rs` | The control intake: pipe name, the explicit pipe DACL, framing, request parsing (closed fields and values), the pipe server thread, repeated-id memory, the blocking client (`send`). Applying a request is `Runner::apply_control` (`src/runner.rs`); recovery is `Store::rebuild` (`src/state/mod.rs`). |
| `src/control/tests.rs` | The request table (every refusal with its reason); a real pipe: its DACL read back (exactly the user and SYSTEM, read+write), the first-instance claim, a remote-path open refused, oversize and incomplete requests refused, the pipe gone after shutdown. |
| `src/change/mod.rs` | The ChangeSource: the watch table, the notify watches, hints, coverage loss and rebind; the database scope (the own store files, BL-194 B1-4-D). |
| `src/change/identity.rs` | Read-only identities: file content (length + FNV-1a 64), scope identity, directory identity (volume serial + file index). |
| `src/change/tests.rs` | The ChangeSource on real files and watches in scratch roots, including a real overflow. |
| `src/coordinator.rs` | The Coordinator: queue, one active batch, the `Collector` seam, `MutationProbe` and the file-system probe, backoff. |
| `src/coordinator/tests.rs` | The Coordinator with a collector double, a real store and the real probe on scratch roots. |
| `src/console.rs` | Rate-limited terminal lines. |
| `src/runner.rs` | One running instance: store + ChangeSource + Coordinator + schedule, stepped by the loop; the start recheck; the initial collections; the shutdown. |
| `src/collector/mod.rs` | The Reporter bridge: invocation, deadline, identity comparison, validation, attempt folders. |
| `src/collector/job.rs`, `src/collector/job/tests.rs` | The kill-on-close Job Object a run's process tree lives in (the child created inside it, its membership verified before it runs); its CPU and peak memory. Tested with real processes: a child is in the job before its resume; the lane's `.venv` python is created inside the job (no fallback); a holder killed outright between the child's creation and its resume (a test-only seam stops it there) leaves no child; a child outside the job is ended and the spawn fails; the forced fallback still contains its child. |
| `src/collector/database.rs`, `src/collector/database/tests.rs` | The database collector (launch, envelope, deadline, result) and `Dispatch`, the one collector the Coordinator holds; tested with real stand-in processes (envelope under poisoned ambient values, every exit and document, the deadline and a shutdown ending the whole tree). |
| `src/collector/launcher.rs` | The launcher script and its identity (interpreter, reporter sources, distributions). |
| `src/collector/report.rs` | `latest.json` as closed types; validation of a result. `report::database`: the Database Guard's result document (`gepetto.database-guard.result` v1) as closed types and `parse` (below). |
| `src/collector/mapping.rs` | A validated result → one outcome per subject of the target; `database_outcome`: a validated database document → one outcome for the database subject. |
| `src/collector/tests.rs`, `src/collector/fixtures/report.json` | The bridge with real processes (stand-in launcher roots: a copy of the lane venv interpreter and a stand-in Reporter module; real trees), the precondition and exit table, the environment rule on a real child, the parity test against the launcher script, and a fixture trimmed from a real production report (10 rows; edits: assessment's environment check `violates`, the seed world `not-applicable`, placeholders for root and time); `src/collector/fixtures/database-result.json`: a document written by the real Python collector on a synthetic lane (root replaced by `D:\Gepetto_Os`), kept the collector's shape by `database_reporting/tests/test_result.py`. |
| `src/schedule.rs` | Slots per cadence in local time (injected `LocalClock`; `SystemLocalClock` in the binary), due scopes, catch-up. |
| `src/schedule/tests.rs` | Slots, mixed cadences over simulated days with downtime, coalescing, with fixed-offset clocks. |
| `src/config.rs` | The closed configuration schema and its refusals (serde_json `Value`, no derive, no generic loader); its unit tests. `Config::peers`: every other declared instance (id, port, `launcher_root`), in key order, for the relay. |
| `src/timestamp.rs` | `Timestamp` (UTC, milliseconds) and its one text form `YYYY-MM-DDTHH:MM:SS.mmmZ`, for console lines and state files; no date-time crate. |
| `src/state/mod.rs` | `Store`: open and start recovery, batch commits, schedule commits (`schedule.json` and `schedule_database.json`), the atomic write, `rebuild_state`, `repair_database_schedule`. |
| `src/state/model.rs` | The two documents as closed serde types (`deny_unknown_fields`, enums with fixed spellings). |
| `src/state/batch.rs` | The pure generation transitions (`begin`, `complete`, `mark`, `mark_unobservable`, `interrupt`, `rebuilt`) and the structural check of a loaded `current.json`. |
| `src/state/freshness.rs` | The freshness policy (the PM/PL ruling). |
| `src/state/lock.rs` | The single-writer lock (named mutex); `is_held` (does a live process hold it). |
| `src/state/fault.rs` | Crash-test pause points; empty outside the crate's unit-test build. |
| `src/state/tests.rs` | The state contract on real files, including the crash matrix with real killed processes. |
| `tests/cli.rs` | The command-line contract against the built binary (`CARGO_BIN_EXE_epoptis-observer`): `--version`; usage and exit 2 for every other invocation; a refused configuration exits 1 with nothing printed on stdout; `run` and `rebuild-state` on a real state directory (summary, second-writer refusal, corrupt file, pause cleared); every test Observer still running at its test's end is stopped in order (`stop`, at most 30 s for the exit), and killed only as a fallback, named on stderr (`Running::drop: FALLBACK KILL`); `run` watching a scratch lane root with a sleeping stand-in launcher (the initial collection starts; churn prints and writes nothing; a changed lock is recorded dirty/STALE once); `set-schedule` (an entry written; development, null root, unknown guard or cadence refused; exit 3 while live); `stop` of one of two running instances (the other keeps running and answering; a double start still exit 3; not running exit 4 with no event left behind); `stop` during a stand-in collection (its tree ends, subjects `ATTEMPT_INTERRUPTED`); a burst of 400 reads during a collection queues and writes nothing; a port in use refuses the start; Ctrl+C after an inherited ignore flag (a helper on its own windowless console); control over the real pipe with a stand-in Reporter that fails after 2 s: the scan table (status, unknown scope, unconfigured target, unknown key, wrong `start_id`, recovery while not paused, `all` queues every configured root, BUSY while queued (a lane, development), a repeated `action_id` answers the first answer, the verb's exit codes 0/6/7 (`--scope all` included), each lane collected once), the schedule (every key of the scope written with the CLI semantics, development writes both lanes, `all` writes every configured key in one commit, an unknown guard writes nothing), recovery (paused: scan and schedule refused, for a lane and for `all`, and the file untouched; recovery clears it, every target collected once; then NOT_PAUSED); two instances have distinct pipes, and the pipe is gone after `stop`. Every test instance listens on a free port. |

## Command line

| Invocation | Behaviour | Exit |
|---|---|---|
| `epoptis-observer --version` | Prints `epoptis-observer 0.0.0`. | 0 |
| `epoptis-observer run --config <path> --instance <id>` | Reads and validates `<path>` once for instance `<id>`, re-enables Ctrl+C (`SetConsoleCtrlHandler(NULL, FALSE)`: a process started in a new process group or by a parent that ignores Ctrl+C inherits the ignore flag), installs the shutdown handlers, opens the instance's `state_dir` (created when absent) and recovers it (below), creates the instance's stop event and its control pipe (below; a pipe that cannot be created refuses the start, exit 1) and binds the read listener before printing anything; a port that cannot be bound refuses the start (`epoptis-observer: start refused: cannot listen on 127.0.0.1:<port>: <error>`, exit 1; the lock is taken first, so a second `run` of a live instance still exits 3). Then prints the timestamped start facts (instance, `listen   http://127.0.0.1:<port> (GET /health, /current, /batch, /schedule, /databases; reads only)`, `origin   http://127.0.0.1:<port - 820> (the paired Os instance: port - 820)`, `stop     Local\epoptis-observer-stop-<hash> (set by: epoptis-observer stop --config <path> --instance <id>)`, `control  \\.\pipe\epoptis-observer-control-<hash> (current user and SYSTEM only; …)`, the three roots, the config path, the state directory, `current  generation <n>, <m> subject(s), schema <v>` (schema 3 or 4: `… (read as is; the next commit writes schema 5)`) or `current  not loaded`, `pause    none` or `pause    AUTO_PAUSED <reason>: <detail>`, a `recovery` line when it recorded an interrupted attempt or removed leftover temporary files, `watch    <n> scope(s) in <m> root(s): <w> directories watched, <a> absent, <l> lost, <s> scope(s) without coverage` (distinct directories; the production pointer counts once), `collect  <launcher_root>\.venv\Scripts\python.exe -m Gepetto.Epoptis.dependency_reporting.report (started directly, as Invoke-DependencyReport.ps1 would; deadline 900 s), scratch <dir>`, `database <python> -m Gepetto.Epoptis.database_reporting --environment <own> (own environment; deadline 120 s; GEPETTO_ROOT=<root>\Gepetto, GEPETTO_INSTANCE_DIR=<dir>)` (or `database none: …` without an own environment), `relay    <n> peer(s), GET /current?guard=database every 15 s (at most 2000 ms, 512 KiB; memory only): <instance> 127.0.0.1:<port> (<environment>), …` (`relay    no peer` without one; `; not asked (no environment): <ids>` for declared instances whose `launcher_root` is no configured root), a `hint` line per subject the start recheck found changed, and a `queue` line per target queued for its initial collection (and, at every unpaused start, `queue    database@<own> start collection queued (at every start; …)` or `… was never collected: initial collection queued`)), then runs the loop and prints the terminal lines below. At Ctrl+C, Ctrl+Break, console close or a set stop event a running collection's tree is ended and its subjects recorded `ATTEMPT_INTERRUPTED`, control requests are refused (`SHUTTING_DOWN`), the relay threads end (`relay    stopped`), the listener and the control pipe close (`listen   closed`, `control  closed`; open connections get at most 2 s each), and it prints `<time> epoptis-observer shutdown (ctrl_c\|ctrl_break\|console_close\|stop)`. Writes to a console that has gone away are ignored, so a close still exits 0. | 0 |
| `epoptis-observer stop --config <path> --instance <id>` | Opens the instance's stop event (never creates it), sets it, and waits until the instance is gone (its state lock released), at most 30 s. Prints `stop <id>: stopped`. | 0 |
| `stop`, no instance running (no event; also when `state_dir` does not exist) | `stop <id>: not running (no Observer holds <state_dir>)` on stderr; no event is created or left behind. | 4 |
| `stop`, the instance did not end within 30 s | `stop <id>: signalled, but it did not end within 30 s` on stderr. | 5 |
| `epoptis-observer control --config <path> --instance <id> --action <status\|request_scan\|configure_schedule> [--scope <production\|lane_1\|lane_2\|development\|all>] [--mode <normal\|recovery>] [--cadence <No\|Daily\|Weekly\|Monthly>] [--guard <world\|dependency\|database>]` | Reads the instance's `start_id` with a `status` request, sends one request (`action_id` `cli-<ms>-<pid>`, the given fields; `--mode` defaults to `normal` for `request_scan`) and prints the answer as one JSON line on stdout. | 0 for `OK`, `QUEUED`, `SCHEDULED`, `RECOVERED`; 6 `BUSY`; 7 `REFUSED` |
| `control`, no instance running (no pipe, or no `state_dir`) | `control <id>: not running (no control pipe for <state_dir>)` on stderr. | 4 |
| `epoptis-observer rebuild-state --config <path> --instance <id>` | The operator verb that clears a pause: writes a fresh, empty, unpaused `current.json` (numbered after the previous generation when that one is a loadable document of this instance, else 1), resets `schedule.json` and `schedule_database.json` each to its default only when that file is not loadable (a loadable or absent `schedule_database.json` is left byte for byte), prints what it wrote and what pause it cleared. | 0 |
| `epoptis-observer repair-database-schedule --config <path> --instance <id>` | The operator verb that repairs an unloadable `schedule_database.json` without a hand edit: replaces it atomically by an empty database schedule of the instance and prints `… replaced by an empty database schedule (was <reason> <detail>; <n> bytes, fnv1a64 <hex>)`; a loadable or absent file is left as it is (`… is LOADED\|ABSENT; nothing to repair, nothing written`). Nothing else is touched; the pause and `current.json` are not its business. Exit 3 while the instance runs (the lock), 1 on a file failure. | 0 |
| `epoptis-observer set-schedule --config <path> --instance <id> --guard <world\|database> --environment <production\|lane_1\|lane_2> --cadence <No\|Daily\|Weekly\|Monthly>` | Sets the schedule entry of (guard, environment), a world's in `schedule.json`, `database`'s (own environment only) in `schedule_database.json`: the cadence; `last_due` to the latest slot before now, so it is first due at the next slot; `catchup` on; `last_run` kept. Prints `set-schedule <guard>@<environment>: <cadence>, next due <time>`. | 0 |
| `set-schedule` with `--environment development` (Development is no scope), another unknown environment, an environment whose root is `null`, a guard that is not a watch-table world or `database`, or another cadence; `database` for any environment but the instance's own (`… only this instance's own environment (<own\|none>) …`), and for the own one while database schedules are not enabled (`database schedules of <own> are not enabled in this build; schedule.json is not written`) | `set-schedule refused: <reason>` on stderr; nothing written. | 2 |
| any verb, invalid configuration | One refusal line on stderr (below); no start fact, no runtime, nothing started. | 1 |
| any verb, a state file operation failed | One `observer state failed: <action> <path>: <error>` line on stderr. | 1 |
| any verb, the state directory is held by another live Observer, `rebuild-state` or `set-schedule` | `observer state refused: <dir>: another live Observer holds it (<mutex name>)` on stderr; nothing touched. | 3 |
| anything else (no argument, unknown verb or option, repeated option, missing value, empty instance, extra argument) | `usage: epoptis-observer --version \| epoptis-observer run --config <path> --instance <id> \| epoptis-observer stop --config <path> --instance <id> \| epoptis-observer rebuild-state --config <path> --instance <id> \| epoptis-observer set-schedule --config <path> --instance <id> --guard <world> --environment <production\|lane_1\|lane_2> --cadence <No\|Daily\|Weekly\|Monthly>` on stderr. | 2 |

The options may come in any order; each must appear exactly once, with a non-empty value.

## Configuration file

One JSON file per machine, `<machine-config>\observer.local.json`: the file an instance's
`paths.machine_config_dir` names (the lane command has no default, F203-02; *Lane command*). It sits beside the lane-provision inputs, which read only their own two named files
(`client_topology.local.json`, `registry_placement.local.json`), so this file does not affect
them. The schema is closed and typed:

```json
{
  "roots": { "production": "D:\\Gepetto_Prod\\current", "lane_1": "D:\\Gepetto_Os", "lane_2": "D:\\Gepetto_Os_Worktrees\\lane-2" },
  "production_context": { "tools_root": "D:\\Gepetto_Prod\\tools", "instance_root": "D:\\Gepetto_Prod\\instance" },
  "instances": {
    "production": { "port": 8900, "state_dir": "D:\\Gepetto_State\\epoptis\\observer",
                    "launcher_root": "D:\\Gepetto_Prod\\current", "scratch_dir": "D:\\Gepetto_State\\epoptis\\collector\\production" },
    "lane-1": { "port": 18900, "state_dir": "D:\\Gepetto_Os\\Gepetto\\var\\data\\epoptis\\observer",
                "launcher_root": "D:\\Gepetto_Os", "scratch_dir": "D:\\Gepetto_Local\\epoptis-observer\\d580e23db668\\collector" },
    "lane-2": { "port": 28900, "state_dir": "D:\\Gepetto_Os_Worktrees\\lane-2\\Gepetto\\var\\data\\epoptis\\observer",
                "launcher_root": "D:\\Gepetto_Os_Worktrees\\lane-2", "scratch_dir": "D:\\Gepetto_Local\\epoptis-observer\\93c1cf08dc25\\collector" }
  }
}
```

- `roots` holds exactly `production`, `lane_1` and `lane_2`. Each is an absolute Windows path,
  or `null` when that root does not exist on this machine.
- `production_context` `{tools_root, instance_root}` (absolute) is required when
  `roots.production` is set: the Reporter's `--tools-root` / `--instance-root` for production,
  and the base of watch rows on the tools root.
- `instances` maps an instance id to exactly `{port, state_dir, launcher_root, scratch_dir}`.
  A lane's `state_dir` is `<lane root>\Gepetto\var\data\epoptis\observer` (ignored by Git
  through `Gepetto/var/`); production's is `D:\Gepetto_State\epoptis\observer`.
  `launcher_root` is the root whose Dependency Reporter (and `.venv`) collects: a lane root, or
  for production `D:\Gepetto_Prod\current` (the active release).
  `scratch_dir` holds the collector's attempt reports and shared cache; it is never a configured
  root, a `state_dir` or a `launcher_root` or inside one, never shared by two instances, and
  outside `Gepetto/var/data` (gate bracket). A top-level `launcher_root` is an unknown key.
  On this host (BL-194 B0-E) a lane's is `D:\Gepetto_Local\epoptis-observer\<lane key>\collector`
  (beside its `bin\` and `target\`, see the lane command), production's
  `D:\Gepetto_State\epoptis\collector\production`; none lies under `D:\Temp`, which the
  operator empties. The collector recreates a missing `scratch_dir` on every run.
- The file is read once at start. There is no reload, overlay, environment override or
  fallback. The Observer neither imports nor reads `Gepetto/config`.

Every refusal is one line naming the file, the entry (a dotted path) and its value:
`observer configuration refused: <file>: <entry> = <value>: <reason>`. The checks run in this
order, and the first failure is reported:

| Refusal | Entry / value shown |
|---|---|
| file unreadable; not JSON; top level not an object | `<file>` / `<unread>`; `<document>` / `<unparsed>`; `<document>` / the value |
| unknown key (top level, in `roots`, in an instance) | e.g. `roots.lane_3` / `"D:\\X"` |
| required key missing (also `instances.<id>.state_dir`) | e.g. `roots.lane_2` / `<absent>` |
| a root that is neither a string nor null | e.g. `roots.production` / `7` |
| relative root (also drive-relative `D:x`) | e.g. `roots.lane_1` / `"Gepetto_Os"` |
| duplicate non-null root (compared case-insensitively, either separator, trailing separator ignored) | the later root / its value, naming the earlier one |
| instance declaration that is not an object; port that is not an integer | e.g. `instances.lane-1.port` / `"18900"` |
| port outside 1..65535 | e.g. `instances.lane-1.port` / `70000` |
| port whose paired Os port (port − 820) is not in 1..65535 | e.g. `instances.lane-1.port` / `820` |
| duplicate port | the later instance in key order / its port, naming the earlier one |
| `state_dir` not a string; relative | e.g. `instances.lane-1.state_dir` / `"var\\data"` |
| `state_dir` equal to `roots.production` or inside it (same textual comparison as roots) | e.g. `instances.lane-1.state_dir` / `"D:\\Prod\\var"` |
| `state_dir` shared by two instances | the later instance in key order / its value, naming the earlier one |
| `production_context` missing while `roots.production` is set; one of its paths relative | `production_context` / `<absent>`; e.g. `production_context.tools_root` / `"tools"` |
| `launcher_root` or `scratch_dir` missing, not a string, relative | e.g. `instances.lane-1.scratch_dir` / `"Temp"` |
| `scratch_dir` equal to or inside a configured root, a `state_dir` or a `launcher_root` | e.g. `instances.lane-1.scratch_dir` / `"D:\Os2\scratch"`, naming the place |
| `scratch_dir` shared by two instances | the later instance / its value |
| requested instance not declared | `instances.<id>` / `<absent>` |

## State directory

### Files

Two files, and a third once a database schedule was set, all pretty-printed JSON, UTF-8
without BOM, LF, trailing newline, each with `schema_version`, `writer{name,version}` and
`instance`. `current.json` is written as
schema 5 (5 added `database_rows`, 4 `world_checks`, 3 `rows` and `NOT_DECLARED`, 2 `dirty`, `stale_reason`, `source_identity`);
`schedule.json` stays schema 3 (its format is unchanged). **Read-upgrade rule:** a schema-3 or
schema-4 `current.json` is no pause: it is loaded as it is (schema-3 subjects have no
`world_checks`, i.e. `null` until their target is collected again; neither has
`database_rows`), left byte for byte, and the next commit (any: a begin, a hint, a recovery)
writes schema 5. Readable: `READABLE_SCHEMA_VERSIONS` = [3, 4, 5]. Any other version (older
than 3, or newer than this build knows) starts AUTO_PAUSED `UNKNOWN_SCHEMA`, cleared by
`rebuild-state`, which writes schema 5; a schema-3 document that carries `world_checks`, or a
schema-3/4 document that carries `database_rows`, is `CORRUPT_STATE`.
**Older binaries:** a schema-4 build (v1.8.0) on a schema-5 file starts AUTO_PAUSED
`UNKNOWN_SCHEMA` with the file left byte for byte; its `rebuild-state` writes an empty schema-4
generation, which this build reads as is (proved in WO-B1-4-A on copies, port 47900):

- `current.json`: one complete generation (`model::Current`).
- `schedule.json`: the cadence per (world, physical environment) (`model::Schedule`). It never
  holds a database entry (PL ruling 2026-11-30: an Observer of v1.8.0 loops on one, see
  Schedule); no code path writes one (`Store::set_schedule_entries` refuses it).
- `schedule_database.json` (BL-194 B1-4-D): the database schedule, the same shape, schema,
  validation (sorted, each pair once), atomic write and leftover cleanup as `schedule.json`;
  only `database` entries (`Store::set_database_schedule_entries`). **Absent:** no database
  schedule; the file is not created until one is set. **Unloadable** (not JSON, unknown schema,
  another instance, a failed check): never a store pause; database schedules are disabled
  (`DatabaseSchedule::Unloadable`), the file is left byte for byte and reported (a `schedule`
  start-fact line and `/schedule`'s `database_schedule`); Dependency schedules, Dependency scans
  and manual database scans keep working; `repair-database-schedule` (or `rebuild-state`)
  replaces it. An Observer of v1.8.0 ignores this file (WO-B1-4-D lifecycle proof).

No database, history, shard or lock file. A file is written only when it changes, so
a new instance's directory stays empty until its first commit. During a write a temporary
file `.<name>.<pid>.<nanos>.tmp` exists beside the target; a killed writer's leftover is
removed at the next start.

### `current.json`

| Field | Content |
|---|---|
| `schema_version`, `writer`, `instance` | 5 (3 and 4 read, see above); this build's name and version; the owning instance id |
| `generation`, `committed_at` | +1 per commit (generation 0 is the empty state that was never written); commit time |
| `recovery` | `{state: NORMAL\|AUTO_PAUSED, pause: null \| {reason, detail, since}}`, `pause` set exactly when paused |
| `last_attempt` | `null` or `{id, scope[{guard,physical_id}], per_subject_status[{guard,physical_id,status: RUNNING\|SUCCEEDED\|FAILED\|INTERRUPTED}], outcome: RUNNING\|SUCCEEDED\|PARTIAL\|FAILED\|INTERRUPTED, started_at, finished_at}` |
| `subjects[]` | Sorted by (guard, physical_id), each pair once. `physical_id`, `host_id`, `environment_aliases[]`, optional `client_refs[]`, `guard`; `applicability: APPLICABLE\|NOT_APPLICABLE`; `installed`, `declared`, `latest`, each `null` or `{value, source{kind: LOCAL_INSPECTION\|DECLARATION\|UPSTREAM_REGISTRY, reference}, as_of}` (kind fixed per slot, in that order); `historical`; `dirty` (a hint, a gap or a changed source since the last success); `stale_reason` (`null` or `{code: CHANGE_HINT\|COVERAGE_LOST\|SOURCE_CHANGED_AT_START\|MUTATION_TIMEOUT, detail, at}`); `source_identity` (the scope identity when the facts were collected); `last_success_at`; `conformity: CONFORMS\|DRIFT\|UNKNOWN\|NOT_DECLARED`; `freshness: FRESH\|STALE\|UNKNOWN`; `activity: IDLE\|QUEUED\|RUNNING\|FAILED`; `coverage: FULL\|PARTIAL\|NONE` (which of the three facts are present); `error`; `world_checks` (below); `rows[]` (below); `database_rows[]` (below; omitted when empty) |
| `world_checks` (schema 4) | uv world subjects only, else `null`: `{lock_currency, environment, interpreter_conformity}`, each `{check, verdict: conforms\|violates\|unknown, observation_status: ok\|source-unavailable\|parse-failed\|manager-failed, detail}`, the Reporter's `world_state` check of the last success verbatim (its `evidence` is not kept; `detail` is the Reporter's reason). `conformity` stays derived from the three verdicts. Replaced by every success, `null` after a NOT_APPLICABLE outcome, kept (with `historical`) after a failed collection like the rows; `null` for a subject not collected since schema 4. |
| `rows[]` (schema 3) | One dependency row each: `row_id` (the Reporter's row id, `<world>/<package>` or `<world>/crate:<name>`), `kind: PACKAGE\|CRATE\|TOOL`, `name`, `location`, `installed`/`declared`/`latest` facts (source + `as_of`; `latest.as_of` = observed_at − the Reporter's cache age), `state: CONFORMS\|DRIFT\|UNKNOWN\|NOT_DECLARED\|NOT_APPLICABLE\|OBSERVED`, the Reporter's verdicts verbatim (`observation_status`, `comparison_declared`, `comparison_upstream`, kebab-case), `reason`; host rows also `per_root[{root, declared, comparison_declared, state, as_of}]` |
| `database_rows[]` (schema 5) | Database guard subjects only (`guard` `database`; refused on any other subject and in schema 3/4): one row per store role, sorted by role, each role once: `role`, `path`, `presence: EXPECTED_PRESENT\|EXPECTED_MISSING\|UNKNOWN`, `identity` (`null` or `{volume, file_id, size, modified_ns}`), `binding` (the result's binding text `environment\|content_digest\|state_root\|active_store_root\|release\|generation`; the subject's `source_identity` belongs to the Coordinator), `observed_at` (`null` when the store could not be read), `freshness`, `historical`, `conformity: CONFORMS\|DRIFT\|UNKNOWN`, `schema` (`{conformity, unknown, declared_version, observed_version, version, compared_to_version, identity, differences[] as "kind name change (aspects)", truncated}`), `reference` (`{status, unknown, binding_differences, missing_keys, extra_keys, changed_keys[] as "key: fields", truncated}`), `backup` (`{policy, locations[{kind, state, count, newest_time}], adjuncts_not_covered, retained_generations, foreign}`), `health` (`{reachable, readable}`), `extraction_truncated`, `error` (`null` or `{code, detail}`). **Merge per role:** a read role replaces its row; a role that failed keeps its previous row as `historical` with the new error, its conformity UNKNOWN when it has no `observed_at` or when the binding or the file identity (volume, file id) changed; a role the result does not name is kept as `historical`, conformity UNKNOWN on a changed binding. The subject's conformity: any DRIFT → DRIFT, all CONFORMS → CONFORMS, else UNKNOWN. Qualified only with no Dependency facts, at least one row, unique roles, no historical row, an error row without `observed_at` and with UNKNOWN, no time after the commit, no NOT_DECLARED. A NOT_APPLICABLE outcome clears them. |
| `error` | `null` or the Observer's own envelope `{origin: "OBSERVER", code: COLLECTION_FAILED\|COLLECTION_TIMED_OUT\|ATTEMPT_INTERRUPTED\|MUTATION_DURING_COLLECTION\|MUTATION_IN_PROGRESS\|RESULT_REJECTED\|LAUNCHER_CHANGED\|NOT_REPORTED, detail, at}`. The fixed `origin` keeps it a separate type from collector facts. |

`NOT_APPLICABLE` is the collector's qualified statement that the guard does not apply to
that environment: no facts, `conformity` and `freshness` `UNKNOWN`, `last_success_at` set.
Readers check `applicability` before reading the verdicts.

### Batch API (`Store`)

- `begin(selection)` refuses while paused, while an attempt is RUNNING, for an empty
  selection, an empty identity, a repeated subject or a known subject on another host. It
  then commits, before any work, a generation with the attempt RUNNING over the selected
  ids; new subjects enter with no facts; selected subjects become `RUNNING`.
- `complete(outcomes)` needs exactly one outcome per selected subject: `Observed` (qualified
  facts and the collector's conformity), `NotApplicable`, or `Unobserved(ObserverError)`.
  A missing, extra or repeated outcome, or an unqualified one, commits nothing and leaves the
  attempt RUNNING. Qualified means: at least one fact; every value and source reference
  non-empty; the source kind of its slot; `as_of` not after the commit time; `CONFORMS` or
  `DRIFT` only with both `installed` and `declared`.
- One commit then publishes one full generation. `Observed` replaces the facts, sets
  `last_success_at`, clears the error. `Unobserved` keeps the previous facts and
  `last_success_at`, marks the facts `historical` (STALE, never FRESH; UNKNOWN when there
  were none), sets `conformity` UNKNOWN, `activity` FAILED and the error; it never sets a last
  success. Unselected subjects are copied unchanged; only their freshness is re-evaluated
  against their own clocks. The attempt's outcome is SUCCEEDED, PARTIAL or FAILED.
- `mark(marks)` records subjects dirty and QUEUED with a stale reason (a subject not yet known
  enters with no facts); a subject already dirty and QUEUED or RUNNING is not written again,
  so a burst persists once. `mark_unobservable(keys, reason, error)` records the mutation
  timeout: facts kept as historical, conformity UNKNOWN, FAILED, dirty. `recheck_sources`
  marks `SOURCE_CHANGED_AT_START` exactly the subjects whose stored `source_identity` differs
  from their files. All of them commit only when something changed, and none pauses.
- `schedule_entry(guard_id, physical_environment_id)` returns the entry, or the default (cadence
  `No`); `set_schedule_entry(entry)` commits `schedule.json` the same atomic way.

### Freshness

The PM/PL ruling: `installed` and `declared`
facts have no time expiry. They stay valid while the coverage of their scope is unbroken and
turn STALE on a change hint, a coverage gap or a changed source at start (all set `dirty`).
The upstream `latest` expires after 8 days. A subject is UNKNOWN without facts; STALE when it
is dirty, its facts are historical, or its `latest` expired; FRESH otherwise. A subject without facts of its own (the host subject) is judged by its rows' facts. A database subject is judged by its `database_rows`: UNKNOWN when no row was ever observed; STALE when it is dirty, a row is historical or a row is not FRESH (a row without `observed_at` is UNKNOWN; historical or dirty → STALE); FRESH otherwise; no time expiry. It is evaluated
at each commit and stored as of `committed_at`. Freshness never changes conformity: an expired
upstream `latest` makes the subject STALE, never DRIFT.

| Source kind | Expiry (`FreshnessPolicy::RULED`) |
|---|---|
| `LOCAL_INSPECTION` | none (STALE only on hint, gap or changed source) |
| `DECLARATION` | none (same) |
| `UPSTREAM_REGISTRY` | 8 days |

### `schedule.json`

`entries[]`, sorted by (guard_id, physical_environment_id), each pair once:
`{guard_id, physical_environment_id, cadence: No|Daily|Weekly|Monthly, last_due, last_run,
catchup}`. A pair without an entry is cadence `No`. The pair's `physical_environment_id` is
`production`, `lane_1` or `lane_2`; its subject is `{guard: guard_id, physical_id:
physical_environment_id}`. The schedule (below) advances `last_due` and sets `last_run` when a
batch completed the subject.

### Commit, single writer and the Windows guarantee

- **Commit:** the next document goes to the temporary file in the same directory, is flushed
  to disk (`File::sync_all`, `FlushFileBuffers`) and closed, then replaces the target with
  `MoveFileExW(MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`. A replace refused with
  `ERROR_ACCESS_DENIED` or `ERROR_SHARING_VIOLATION` (a reader holding the target without
  delete sharing) is retried 20 times, 25 ms apart. The in-memory projection is replaced only
  after the replace returned. Any failure is returned as an error, the temporary file is
  removed, and file and projection stay as they were.
- **Guarantee (tested on Windows/NTFS):** atomic visibility. A reader, or the next start after a
  killed process, sees the old or the new document whole, never a mix or a truncated file.
  It is not power-loss durability: NTFS does not promise which of the two survives a power
  cut, and no test covers one.
- **Single writer:** a named mutex `Global\epoptis-observer-state-<FNV-1a-64 of the
  canonical, lowercased directory path>`, created when the store opens and held for the
  process's life. A second `run` or `rebuild-state` on the same directory finds it existing
  (or, created by another account, cannot open it) and exits 3. The kernel closes the
  handle when the process ends, however it ends: there is no lock file and no stale lock.
  Two spellings that canonicalize to the same directory share the lock.

### Start recovery

Run first in `run` (and in `rebuild-state` for leftovers), with the lock held:

1. Remove leftover `.current.json.*.tmp` / `.schedule.json.*.tmp` files.
2. No `current.json`: the empty generation 0. No `schedule.json`: the empty schedule.
3. A complete valid file of a readable schema (5, or 3 and 4 by the read-upgrade rule) and this
   instance: loaded. A durable pause in it stays.
4. Its attempt is RUNNING: before anything else, a new generation is committed with the
   attempt INTERRUPTED, its RUNNING subjects FAILED with `ATTEMPT_INTERRUPTED` (facts kept as
   historical), and `recovery` AUTO_PAUSED `INTERRUPTED_ATTEMPT`. Durable: every later start
   stays paused.
5. Not JSON, typed parse failure (unknown field or value, bad timestamp), a structural check
   failure (unsorted or repeated subjects, coverage or source kind inconsistent with the facts,
   attempt scope not among the subjects, pause inconsistent with the state) → AUTO_PAUSED
   `CORRUPT_STATE`; another `schema_version` → `UNKNOWN_SCHEMA`; another `instance` →
   `FOREIGN_INSTANCE`. These pauses are in memory only and the file is left byte for byte;
   the same applies to `schedule.json`.

A paused store refuses every commit. Only `rebuild-state` clears a pause.

### Crash matrix (tests)

`state::tests::a_writer_killed_at_any_commit_step_recovers_to_one_coherent_generation`
re-runs its own test binary as a child (`crash_child`, ignored otherwise) that holds the lock
and runs a two-subject batch on a seeded directory. The child pauses at a named step through
`fault::point`, which exists only in the crate's unit-test build, and the parent kills it
(`TerminateProcess`) and starts again:

| Killed at | Found on disk | After the next start |
|---|---|---|
| `begin:before_temp` (before RUNNING is persisted) | seed generation 2 | generation 2, unpaused |
| `begin:after_publish` (after it) | RUNNING generation 3 | generation 4 INTERRUPTED, AUTO_PAUSED, durable |
| `complete:after_temp` (between temp write and replace) | generation 3 + one temp file | temp removed; generation 4 INTERRUPTED, AUTO_PAUSED |
| `complete:after_replace` (before the in-memory publish) | completed generation 4 | generation 4, unpaused |

In every row the lock of the killed process is free, the directory holds `current.json`
only, and a second start changes nothing.

## Change triggers

### Database scope (BL-194 B1-D6, WO-B1-4-D)

`ChangeSource::watch_database`: the own store files as the last committed database result
names them (`database_rows[].path`), set at start and after every completed database batch; the
Observer opens no database and asks nothing else. Their directories are watched
non-recursively (the same notify watcher). Only an event naming a store file itself counts
(never its `-wal`, `-shm` or another name); after the quiet window the scope's identity is
compared: the own root's directory identity (a production `current` pointer resolving to
another release: a generation switch; a pointer event also marks the scope) and, per file,
`absent` or `file:<volume>:<file index>` (`identity::file_index_identity`, a handle without
read or write access, sharing everything; no content, no hash). A create, delete, replace (a
rename over it) or rename away changes it: one coalesced `Change::Hint` for `database@<own>`,
which the Runner turns into the usual dirty/STALE `CHANGE_HINT` mark and one queued refresh. An
ordinary write to a `.db`, `-wal` or `-shm` keeps the identity: nothing is queued. A lost
directory loses the scope's coverage once (`COVERAGE_LOST`, STALE or UNKNOWN by the existing
rule), then it is settled as absent or rebound and restored once; no retry loop. A new store
set (another generation's directories) retires the old directories (indexes kept) without a
hint. The Dependency watch table is unchanged.

### Watch table

The ChangeSource watches, for every non-null configured root, the directory of each row,
non-recursively, plus, for the production root, its parent (for the `current` pointer entry).
Worlds are the Reporter manifest's world rows; the table carries no package knowledge.

| World (subject `guard`) | Directory (relative to the root) | Defining files |
|---|---|---|
| `uv-world-root` | `.` | `pyproject.toml`, `uv.lock`, `.python-version`, `release.json` |
| `uv-world-root` | `.venv` | `pyvenv.cfg` |
| `uv-world-device-agents` | `Gepetto/EC/device_agents` | `pyproject.toml`, `uv.lock`, `.python-version` |
| `uv-world-device-agents` | `Gepetto/EC/device_agents/.venv` | `pyvenv.cfg` |
| `uv-world-assessment` | `Gepetto/E3/assessment` | `pyproject.toml`, `uv.lock`, `.python-version` |
| `uv-world-assessment` | `Gepetto/E3/assessment/.venv` | `pyvenv.cfg` |
| `cargo-world-observer` | `Gepetto/Epoptis/observer` | `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` |
| `cargo-world-seed` | `tools/rust/seed` | `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` |
| `caddy` (root-scoped tool) | `Gepetto/EC/caddy/runtime` | `caddy.exe` |
| `tunnel-client` (production only, base = `production_context.tools_root`) | `OpenAITunnelclient` | `tunnel-client.exe` |
| (pointer, production only) | the production root's parent | the root's own entry (`current`) |

Files above 1 MiB (the binaries) are identified by length and last-write time, not by their
bytes.

A scope is one world in one root; its subject is `{guard: <world>, physical_id:
production|lane_1|lane_2}`. The scope identity is one FNV-1a 64 over every defining file's
length and content (or `absent`), read-only.

### Hints, churn and coverage

- **Hint:** an event naming a defining file in its row's directory starts (or extends) the
  scope's quiet window. When the window has passed (or the maximum delay since the first
  event), the scope identity is recomputed and only a changed identity is a hint. Overwrite,
  rename-replace and delete+recreate are hints; a burst coalesces to one per scope; the same
  bytes rewritten are none.
- **Churn is not a change:** only the table's directories are watched, non-recursively, so
  nothing below them (bytecode, `__pycache__`, `.pytest_cache`, tool caches, site-packages)
  is seen, and an event naming any other file in a watched directory is dropped. A read never
  produces an event (notify's filter has no last-access flag).
- **Coverage lost:** a watcher error; an overflow (notify's Rescan flag, kernel buffer of
  64 KiB); the watched directory removed (notify's `Remove(Folder)`), or moved, replaced or
  deleted and recreated (its file index differs at the next verify, or its parent's watch named
  it); the production pointer entry changing (all production scopes). The scope's subject then
  becomes dirty and STALE with `COVERAGE_LOST`; there is no lossless claim. The directory is
  unwatched and rebound at once when it exists; when every directory of the scope is bound
  again (or confirmed absent) the scope's identity is re-read and coverage is restored.
- **Absent directories** (a root without that world) are retried every verify interval; one
  that appears is compared like a hint.

| Timing (`change::Timing::DEFAULT`) | Value |
|---|---|
| quiet window per scope | 2 s |
| maximum delay after the first event | 30 s |
| verify interval (re-identify bound directories, retry unbound ones) | 30 s |

### Coordinator

- **Queue:** keyed by subject; an environment alias resolves to the known subject that
  carries it, so one physical subject is queued once. A hint or coverage gap first records the
  subject dirty/STALE (once) and then queues it, due a quiet window after its last hint and at
  the latest a maximum delay after its first. Manual and scheduled requests are due at once.
- **One batch per instance:** a batch starts only when none is active and a collector is
  attached. A manual request while one is active answers `BUSY`. The collector is a seam
  (`coordinator::Collector`: `batch_for(due)`, `start(selection)`, `poll(current)`,
  `committed`, `shutdown`). The binary attaches the Reporter bridge (below): `batch_for`
  expands the first due subject to its whole target (its worlds, tools and the host subject),
  so every hint, coverage recovery or due schedule of a target queues ONE batch for it. At
  shutdown an active batch is ended and its subjects recorded `ATTEMPT_INTERRUPTED` (no
  attempt is left RUNNING).
- **Mutation awareness:** before a batch and again on its result, `MutationProbe` checks each
  subject. The file-system probe (`FsMutationProbe`) is a heuristic, not universal detection:
  two scope identities 1 s apart must agree, and neither the scope's venv directories nor their
  `Lib\site-packages` nor the launcher's `.venv` and its `site-packages` may have been written
  within the last 10 s (one settle for the whole batch); an installer that writes elsewhere, or pauses longer, is not seen. The identity after
  the batch must equal the identity before. Otherwise the subject is `WAITING_FOR_MUTATION`
  (in memory; the persisted subject stays QUEUED, or FAILED with
  `MUTATION_DURING_COLLECTION` when its facts were discarded) and retried with exponential
  backoff; past the wait limit it is recorded STALE (with earlier facts) or UNKNOWN (without)
  with `MUTATION_TIMEOUT`. Other subjects continue.
- **Failure classes:** subject and coverage problems never pause the instance. Only Observer
  integrity failures do: a corrupt, unknown-schema or foreign state file, or an interrupted
  RUNNING attempt (start recovery). A failed commit returns an error with nothing moved, so it
  is not uncertain and does not pause.

| Timing (`CoordinatorTiming::DEFAULT`) | Value |
|---|---|
| quiet window per subject | 5 s |
| maximum delay after the first hint | 60 s |
| backoff | 5 s, doubled per retry, at most 60 s |
| wait limit | 10 min |
| probe settle / recent-write window | 1 s / 10 s |

### Start recheck

After start recovery (and only when not paused), every subject with a stored
`source_identity` is compared with its files now: a changed one becomes dirty, STALE and
queued with `SOURCE_CHANGED_AT_START`; unchanged ones are not touched and nothing is written
for them.

### Terminal lines

Timestamped like the start facts: `hint` (a changed scope; a subject recorded dirty/STALE),
`coverage` (lost, watched again), `wait` (WAITING_FOR_MUTATION with the evidence and retry
delay; wait expired), `queue` (queued, BUSY, batch started/completed, a store refusal),
`schedule`. At most one line per kind and subject every 10 s; suppressed lines are counted on
the next one. Every control request but `status` prints `control  <action_id> <action>: <outcome>[ <reason>]` in the
pipe's wire spelling (`control  d2 request_scan: BUSY BATCH_ACTIVE`), refusals included;
`collect  <target> failed (<code>)` names the Observer error code as stored (`COLLECTION_FAILED`).

### Operating rule: gate batches

A lane's `state_dir` lies under `Gepetto/var/data`, one of the `Gepetto/**/data` directories
that the DevInfra session state bracket snapshots before and after every T1–T3 batch,
file by file by content (`execution.py` `state_data_directories`, `state_snapshot`,
`block_on_state_drift`). Any Observer write during a batch (a commit, the start recovery, a
temporary file appearing or disappearing, `rebuild-state`) makes that batch `state_drift` →
`EXECUTION_ERROR`, reported BLOCKED. A running Observer writes when a hint, a coverage gap,
a due schedule or a recheck changes a subject and when a collection begins and completes
(each target batch, the initial collections at start included); an ordinary test run in an
observed root gives none of these (measured). Its scratch
directory is outside the lane. Therefore: **do not start or rebuild a lane's Observer during a
gate batch of that lane, and stop it before a batch that changes a defining file (`uv sync`,
a lock or toolchain edit) or runs at a scheduled time.** Nothing in the gate enforces this.

## Schedule

Per (guard, physical environment), from its `schedule.json` entry; checked every loop step.

| Cadence | Slots (local time) |
|---|---|
| `No` | none: periodic work is off; hints still queue |
| `Daily` | every day 03:00 |
| `Weekly` | every Sunday 03:00 |
| `Monthly` | day 1 of every month 03:00 |

- **Database schedules** live in `schedule_database.json`. One due check: the entries of both
  files go through the same `schedule::due` (slots, catch-up, `last_due`/`last_run`, the 120 s
  grace), each file advanced in its own commit; a due `(database, <own>)` queues
  `database@<own>` (`SCHEDULED`) in the one queue, and its `last_run` is recorded in
  `schedule_database.json` when that batch completes. A due database entry whose subject is already in the active batch (a start or manual collection that began after the slot) is advanced but not queued a second time: that batch serves the slot and records its `last_run` (Dependency entries are queued as before). Only `(database, <own environment>)` is
  ever due from that file (`Runner::database_schedulable`); any other entry there, and any
  `database` entry found in `schedule.json`, is never due, never advanced, migrated or deleted,
  and reported (start facts `  schedule <file> holds database@<env>: never due …`, and
  `/schedule`'s `database_schedule.findings`).
- **v1.8.0 and older (WO-B1-4-B proof).** Such a binary treats a `database` entry as a
  Dependency scope: due, it queues `database@<env>`, its collector turns the key into a batch of
  `<env>`'s Dependency subjects without dequeuing the key, so batches of `<env>` follow each
  other until the process stops (every operator scan `BUSY`; no `database` subject is written;
  the Dependency entries still run and record `last_run`). Its `set-schedule` refuses the guard,
  `configure_schedule` refuses it `UNKNOWN_GUARD`, `all` leaves it, and `rebuild-state` keeps it.
  This build never writes such an entry; its database schedules are in
  `schedule_database.json`, which v1.8.0 ignores.
- A scope is due when its latest slot at or before now is later than `last_due`. Only that
  latest slot counts, so after downtime over several slots at most ONE missed run is caught
  up, and only with `catchup` set; without it the missed slot is recorded as passed and
  nothing runs. A slot noticed within 120 s is a regular run. `last_due` is persisted in one
  `schedule.json` commit per check.
- Scopes due in the same check are queued together (manual/scheduled requests are due at
  once), so their subjects share one batch; a subject due twice is queued once.
- `Development` is no scope: only `production`, `lane_1`, `lane_2`.
- The clock is injected. The binary's `SystemLocalClock` applies the Windows time zone's
  bias in force now (`FileTimeToLocalFileTime`) to every instant, so a slot across a
  daylight-saving change is off by that hour until the change has happened.
- A due scope is queued like any other trigger and collected by the next batch.

## Collector (Reporter bridge)

| Step | Behaviour |
|---|---|
| Unit | One target per batch: its five worlds, its root-scoped tools (`caddy`; `tunnel-client` for production) and the host subject `host@host`. |
| Invocation | Direct, no PowerShell in the path: the collector does what the operator's launcher `Invoke-DependencyReport.ps1` does. From `launcher_root`: `.venv` absent → precondition 64; `.venv\Scripts\python.exe` absent → 65; `python -c "import Gepetto.Epoptis.dependency_reporting.report"` (in its own kill-on-close job, at most 120 s) failing → 66, with the last stderr line. Each is an Observer outcome (`COLLECTION_FAILED`, naming the code and the path) for every subject of the target, never a pause. Then `<launcher_root>\.venv\Scripts\python.exe -m Gepetto.Epoptis.dependency_reporting.report --repo-root <target> --reports-dir <scratch_dir>\attempt-<ms>\reports --cache-dir <scratch_dir>\cache`, for production also `--tools-root <tools_root> --instance-root <instance_root>`; cwd `launcher_root`; stdout/stderr into the attempt folder. **Envelope:** the Observer's environment, minus `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, `UV_PROJECT`, `UV_PROJECT_ENVIRONMENT`, `PYTHONDONTWRITEBYTECODE` (removed, never set empty; names compared case-insensitively), plus `PYTHONDONTWRITEBYTECODE=1`; everything else inherited. The Reporter and the script are unchanged; the script stays the operator's manual entry. **Binding:** the test `collector::tests::the_direct_start_matches_the_launcher_script` reads the script and fails when its interpreter path, module, removed-variable list or set variable differ from the Observer's constants (`collector::launcher`). |
| Containment | Preflight and run are each created suspended and inside a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`PROC_THREAD_ATTRIBUTE_JOB_LIST`: the child never exists outside the job, so an Observer killed outright at any instant of the spawn leaves no child), their membership verified (a child not in the job is ended and the start fails), then resumed (no descendant can start outside the job). Only a creation refused because of the job list (`ERROR_ACCESS_DENIED`, as for an App Execution Alias) takes the fallback: created suspended outside the job, assigned, verified, resumed; it keeps the old window (an Observer killed between that creation and the assign leaves a suspended child that nothing ends). The launcher's `.venv\Scripts\python.exe`, which every start runs, accepts the job list: no start takes the fallback. The child inherits only its three standard handles and gets the envelope above as its environment block; it runs in its own process group on the Observer's console. The deadline (15 min), a shutdown (Ctrl+C, Ctrl+Break, console close, `stop`) and the Observer's death end the job; nothing outside the tree is touched. Descendants started by a packaged (MSIX) program outside its package are not in any job; the collector tracks every descendant (parent chain, each poll: image name, in the job or not at first sight, CPU, working set) as the safety net and the measurement, and ends the tracked ones too at the deadline and at shutdown; an Observer killed outright ends only the job's members. Each run line names the descendants by image and any outside the job. |
| Identity | Before and after: FNV-1a 64 over `.venv\pyvenv.cfg`, `.venv\Scripts\python.exe`, the reporter directory's `*.py`/`*.yaml`/`*.ps1`, and the `RECORD` of the `packaging` and `PyYAML` distributions. Different → every subject of the target `LAUNCHER_CHANGED`. Recent writes in the launcher's `.venv` or `site-packages` make the batch wait (Coordinator). |
| Validation | Exit 0; `latest.json` parses against closed types (every read object refuses unknown keys, every mapped vocabulary is a closed enum: `observation_status`, `comparison_declared`, `comparison_upstream`, world verdict, origin kind, cargo applicability, crate status); `run.status` `SUCCESS`; `run.observed_roots.%GEPETTO_OS_ROOT%.path` = the target; `row_count` = rows; `generated_at` inside the run window. Any failure → `RESULT_REJECTED`; a non-zero exit → `COLLECTION_FAILED` with the exit code and the first stderr line; the deadline → `COLLECTION_TIMED_OUT`; for every subject of the target, never a pause. |
| Mapping | World subject: all three world checks `conforms` → CONFORMS, any `violates` → DRIFT, else UNKNOWN; its packages (`direct_declarations`) or crates as rows. Cargo `not-applicable` → NOT_APPLICABLE. A subject the result does not report → `NOT_REPORTED`. |
| Row states | A row's state follows its declared comparison only; `observation_status` and the upstream side never decide it: an unavailable or unknown upstream leaves `latest` `null`, `comparison_upstream` says why (`unknown`), the state stays. UNKNOWN only when the installed fact or the declared comparison could not be established. Tool (and tool subject): `installed_probe_error` set or `manager-failed` → UNKNOWN (`reason` the probe error); else `comparison_declared` `conforms`→CONFORMS, `violates`→DRIFT, `no-declaration`→NOT_DECLARED (never a deviation), `unknown`→UNKNOWN (`reason` the Reporter's `comparison_declared_reasons`, else "the declared comparison could not be established"). Host row: its own `state` UNKNOWN when the installed fact is not established, else OBSERVED; `per_root[].state` as a tool. Package: not expected installed → NOT_APPLICABLE; no `installed_version` → UNKNOWN (the Reporter's `upstream_error`); else OBSERVED. Crate: `not-applicable` → NOT_APPLICABLE; locked → OBSERVED (an upstream reason kept); not locked → UNKNOWN. Subject and host conformity follow from these rows. |
| Host | `host@host` holds every host-global row once (key: row id + resolved location; a row is host-global when it is no world, no watch-table tool, not under the target root and not an unexpanded token): installed/latest from the latest run, the declared verdict per root in `per_root`. Its conformity summarizes the per-root verdicts: any DRIFT, else any UNKNOWN, else any CONFORMS, else NOT_DECLARED. |
| Delivery | An evaluated result (exit, identity, `latest.json`, mapping) is held and handed to the Coordinator on the **next** poll, not on the poll that saw the exit (F194-09, WO-B1-4-E; the database collector does the same since B1-4c): the Coordinator commits with the time its tick began, and a row's facts carry the row's `observed_at` as `as_of`, so a result delivered on the evaluating poll could post-date that commit time and be refused whole. The next tick's time is taken after the evaluation. A stop or shutdown in between drops the held result and records every subject of the batch by the interruption rule (`ATTEMPT_INTERRUPTED`, the attempt closed). Deadline, batch forming, exit mapping and shutdown are unchanged. |
| After commit | Subjects FRESH, dirty cleared, source identity stored (Coordinator); every attempt folder but the last is removed; the cache stays (the Reporter's 24 h floor). |
| Triggers | A hint, a coverage loss or recovery, a due schedule or a manual request of any subject queues its target once. At start, every target none of whose Dependency subjects was ever collected is queued once (a `database` subject never counts for the target); they run one after another. Nothing else collects. |
| Terminal | `collect  <target> started: reporter pid <n>, <attempt>`; `collect  <target> collected\|failed (<code>)\|ended at the deadline\|ended by shutdown in <s> s: exit <c>, <n> processes, cpu <s> s (peak <x> cores), peak memory <m> MiB` (the job's accounting; `peak` is the highest mean core use over one whole 2 s window, or the run's mean when it was shorter: CPU time arrives in scheduler quanta and a finished child's time at once, so shorter windows reported impossible bursts); `collect  tree: <d> descendant(s), <o> outside the job; tree cpu <s> s, peak tree working set <m> MiB; <image> x<n>[ (+<k> OUTSIDE)], …` (tracking). |

### Database collector (BL-194 B1-4c)

`collector::database`. The Coordinator holds one collector, `Dispatch`: one queue, one active
batch for both kinds. A batch whose first due key (queue key order: `caddy@…` < `cargo-…@…` <
`database@…` < `host@host` < `uv-world-…@…`) is a `database` key is that key alone, for the
`DatabaseCollector`; every other batch is the Reporter's, formed from the due keys without any
`database` key (so a database key never reaches the Reporter and never forms a Dependency batch;
it stays queued and runs as its own batch).

| Step | Behaviour |
|---|---|
| Subject | `database@<own>`: the instance's own environment (`control::own_environment`); no own environment → no database collector (`database none: …`). |
| Triggers | **Every start of an unpaused Observer** (PL ruling 2026-11-30, WO-B1-4-E), collected before or not: `queue    database@<own> start collection queued (at every start; the last observation stays published until it commits)`, or `… was never collected: initial collection queued`; also a recovery request (`Runner::queue_initial_collections`, trigger `MANUAL`). A paused store queues nothing. The earlier result stays published (facts, rows, `last_success_at`) until the new one commits. A due schedule or a change hint at start coalesces with it: one collection (the queue holds a key once; a due entry whose subject is running is served by that run). The Dependency start rule is unchanged: a target is queued at start only when none of its Dependency subjects was ever collected; a manual `request_scan` with guard `database` (`control::DATABASE_SCANS_ENABLED`); a due `(database, <own>)` entry of `schedule_database.json` (`control::DATABASE_SCHEDULES_ENABLED`, Schedule); and a create, delete, replace or rename of an own store file or a generation switch (the database scope of the ChangeSource, Change triggers). Each queues `database@<own>` in the one queue; it runs as its own batch. |
| Invocation | As the Reporter: from `launcher_root`, `.venv` absent → precondition 64, interpreter absent → 65, `python -c "import Gepetto.Epoptis.database_reporting"` failing → 66 (at most 120 s); then `<launcher_root>\.venv\Scripts\python.exe -m Gepetto.Epoptis.database_reporting --environment <own> --machine-config <the Observer's own configuration file, absolute> --output-dir <scratch_dir>\db-attempt-<ms>\out`; cwd `launcher_root`; stdout/stderr into the attempt folder; a kill-on-close Job (the same containment and tracking). Every attempt folder but the last is removed after a commit (the Reporter's `attempt-*` are its own). |
| Binding | The envelope is the launcher's (seven variables removed, `PYTHONDONTWRITEBYTECODE=1`) **without every ambient `GEPETTO_*` variable** (any spelling), plus `GEPETTO_ROOT=<own root>\Gepetto` (the configuration's BundleRoot) and `GEPETTO_INSTANCE_DIR` = production's `production_context.instance_root`, a lane's `<root>\Gepetto\config`. Nothing ambient can choose another bundle or another `runtime.local.json` (state root); the collector's inventory also refuses a root that is not its own code and a development state root outside its tree. |
| Own root | Resolved at the launch (`database::resolve_root`: links followed, `\\?\` stripped) and kept for the run; the collector reports the code root it resolved, so the binding is checked against this resolution (BL-194a). Production is bound through its `current` pointer: resolved again at the evaluation, another directory → `RESULT_REJECTED` "the production root switched during the run: …" (checked before the identity). A development root resolving to another spelling (bound through a link) → not started, `COLLECTION_FAILED` "a development root is bound through a link: …", as the collector's `ALIAS`. |
| Deadline | 120 s (`database::DEADLINE`): a run is bounded by the acquisition bounds (per store a few reads of at most 3 s) plus the scratch builds of the migration chains and the interpreter start; Lane 1's real run takes about 1 s; 120 s is far above that and keeps a hung collector from holding the single queue as long as the Reporter's 15 min may. At the deadline the tree is ended, `COLLECTION_TIMED_OUT`. |
| Result | `database-result.json` is read whenever it was written, for every exit: larger than 256 KiB → `RESULT_REJECTED` before reading; `report::database::parse` (below); the exit must agree with the status (0 EVALUATED, 3 REFUSED, 4 FAILED) else `RESULT_REJECTED`; no document: exit 0/3/4 → `RESULT_REJECTED`, another exit → `COLLECTION_FAILED` with the last stderr line. **Identity:** FNV-1a 64 over `.venv\pyvenv.cfg`, `.venv\Scripts\python.exe` and every `*.py` directly in `Gepetto\Epoptis\database_reporting` and `Gepetto\persistence`, before and after; a difference → `LAUNCHER_CHANGED`. The outcome is evaluated on the poll that sees the exit (or the deadline) and handed to the Coordinator on the next one: it commits with the time its tick began, so no observation time can post-date the commit. It is published through the one Store (per-role merge, schema 5). |
| Stop | A shutdown (Ctrl+C, Ctrl+Break, console close, `stop`) ends the collector's tree and records the subject `ATTEMPT_INTERRUPTED`. |
| Terminal | `collect  database@<own> started: database collector pid <n>, <attempt>`; `collect  database@<own> collected\|failed (<code>)\|ended at the deadline\|ended by shutdown in <s> s: exit <c>, <n> processes, cpu <s> s, peak memory <m> MiB`. |

### Database Guard result (WO-B1-4-A)

| Step | Behaviour |
|---|---|
| Size | `report::database::parse(bytes, expected)` refuses a document larger than `MAX_RESULT_BYTES` (256 KiB, the writer's limit) before parsing. |
| Types | Closed: every object refuses unknown keys, every vocabulary is an enum (status, binding kind, presence, verdict, schema conformity, version relation, stamp, reference status, backup policy, location kind and state). |
| Checks | `schema` `gepetto.database-guard.result`, `schema_version` 1, `guard` `database`; `environment_id` the expected one; `started_at` ≤ `finished_at`, both inside the attempt window; `stores_truncated` 0; status consistency (EVALUATED: a binding and stores, no refusal or failure; REFUSED or FAILED: its own problem, not the other, no stores); binding environment and `source_root` the target's root as the Observer resolved it at the launch (same path); unique roles; each `observed_at` inside the document's run; presence UNKNOWN only with an error; `newest_time` ISO. Any failure rejects the whole document, never a partial row set. |
| Mapping | REFUSED → `Unobserved` `COLLECTION_FAILED` "binding refused: <code>: <detail>"; FAILED → "collector failed: <code>: <detail>"; EVALUATED → `Observed` with one row per store (an error store: `observed_at` `null`, conformity UNKNOWN). |

## Read listener

**Port contract (PL ruling).** Observer port = Os (Caddy) port + `OS_PORT_OFFSET` (820, `src/port_contract.rs`, the one place it is written): production 8080 → 8900, lane-1 18080 → 18900, lane-2 28080 → 28900. The one browser origin served is the paired Os page, `http://127.0.0.1:<port − 820>`; there is no configuration key for either, and the Os page derives the Observer port the same way. Config load refuses a port whose paired Os port is no valid port.

**Serving.** `run` binds `127.0.0.1:<port>` only (plain `std::net::TcpListener::bind`, before any start fact) and serves on a thread of its own with its own current-thread runtime (axum on hyper HTTP/1.1). Every request is answered from the last published snapshot: the store's committed projection (the same `Arc` the store holds) plus the coordinator's activity and the watch counts, published by the run loop at start, after every step and after the shutdown. A request never touches the store, the coordinator, the collector or an observed root, and the listener's thread never blocks the run loop.

**Rules**, applied in this order to every request (`serve::answer`):

| # | Rule | Refusal |
|---|---|---|
| 1 | `Host` is exactly one header, exactly `127.0.0.1:<port>` (DNS-rebinding defence; `localhost:<port>` refused) | 421 `{"error":"host"}` |
| 2 | `Origin`, when present, is exactly one header, exactly the paired origin (`http://localhost:<os port>` refused). Requests without `Origin` (no browser) pass. Origin, Host and `X-Client-Id` are not authentication. | 403 `{"error":"origin"}`, no `Access-Control-*` header |
| 3 | A declared `Content-Length` above 4096; bodies are never read | 413 |
| 4 | Path is `/health`, `/current`, `/batch`, `/schedule` or `/databases` (exact) | 404 |
| 5 | OPTIONS from the paired origin is a CORS preflight: `Access-Control-Request-Method: GET` and every `Access-Control-Request-Headers` entry within `content-type`, `x-client-id`, `x-epoptis-nonce` → 204 with `Access-Control-Allow-Origin: <paired>`, `-Allow-Methods: GET, OPTIONS`, `-Allow-Headers: content-type, x-client-id, x-epoptis-nonce`, `-Max-Age: 600`, `Vary: Origin, Access-Control-Request-Method, Access-Control-Request-Headers`. OPTIONS without `Origin` → 204 `Allow: GET, OPTIONS`. A preflight has no effect on observation. | 403 `{"error":"preflight"}`, no allow headers |
| 6 | Method GET (or OPTIONS above) | 405 `Allow: GET, OPTIONS` |
| 7 | Query: `_` (cache buster, ignored) on every route; `guard`, `physical_id` on `/current` and `/schedule`; each once; values ≤ 128 of `A-Z a-z 0-9 - _ . @`; no percent-encoding | 400 `{"error":"query"}` |
| 8 | `/health`: `X-Epoptis-Nonce`, when sent, once, 1..=64 of `A-Z a-z 0-9 - _` | 400 `{"error":"nonce"}` |

Every response: `Content-Type: application/json` (except 204), `Cache-Control: no-store`, `Vary: Origin`, `X-Content-Type-Options: nosniff`; `Access-Control-Allow-Origin: <paired>` only on answers to the paired origin; never a wildcard, never `Access-Control-Allow-Credentials`.

**Routes** (GET, 200):

| Route | Body |
|---|---|
| `/health` | `service` (`epoptis-observer`), `version`, `instance`, `start_id` (`<start ms>-<pid>`, unique per process start), `started_at`, `origin` (the paired origin), `control` (the control pipe name), `roots` (the configured environments of this instance, in the order `production`, `lane_1`, `lane_2`, e.g. `["lane_1","lane_2"]`), `nonce` (the echoed nonce or `null`), `readiness` (`READY` \| `PAUSED` \| `NOT_LOADED`), `recovery` (`NORMAL` \| `AUTO_PAUSED` \| `null` when not loaded), `pause` (`{reason, detail}` or `null`), `watch` (`{scopes, roots, watched, absent, lost, uncovered}`), `collector` (`{active, queued, waiting}`), `last_collection_at` (the last attempt's `finished_at`), `generation`, `schema_version` (5: the schema this build writes), `published_at` |
| `/current` | `{instance, pause, current, published_at}`: `current` is the committed `current.json` document (its `schema_version` as loaded or committed: 3 or 4 until the first commit after an upgrade, then 5), with `subjects` filtered by `guard` / `physical_id` when given; `null` when not loaded |
| `/batch` | `{instance, generation, active, queued: [{guard, physical_id, trigger}], waiting: [{guard, physical_id}], last_attempt, published_at}` |
| `/schedule` | `{instance, entries, published_at}`: `entries` is one entry per configured (world, environment) pair, defaults included (a pair without a stored entry is cadence `No`, `last_due`/`last_run` `null`, `catchup` false), sorted by (`guard_id`, `physical_environment_id`), filtered by `guard` / `physical_id` when given: `{guard_id, physical_environment_id, cadence: No\|Daily\|Weekly\|Monthly, last_due, last_run, catchup, next_due}`; the own environment's `database` entry comes from `schedule_database.json` (default `No`); `database_schedule` `{state: ABSENT\|LOADED\|UNLOADABLE, findings[]}` reports that file and every entry of either file that is never due; `next_due` is the cadence's first slot after `published_at` (`null` for `No`). Computed by the run loop when it publishes, from the published schedule; `entries` is `null` while `schedule.json` is not loaded. The host subject has no schedule entry. |

**Limits.** At most 16 connections at once (further ones wait in the listen backlog); a connection without read or write progress for 10 s is closed; declared bodies ≤ 4096 bytes, never read; nonce ≤ 64, query values ≤ 128; preflight max-age 600 s; request head size is hyper's default limit. A shutdown closes the listener and gives open connections at most 2 s.

## Relay of database observations (BL-194 B1-D7, WO-B1-6-A)

**Purpose.** The Database Guard shows every configured environment while acquisition stays
instance-local. No Observer opens a database or a state file of another instance. Each
Observer instead asks every other instance of the machine file for that instance's **own**
published database observation, server side, read-only, and keeps what it admits **in memory
only**. PL admitted this read across the production boundary, for these observations only, in
both directions (2026-12-01).

**Peers** (`relay::peers`, `config::Config::peers`). Every other declared instance of the machine
file, in key order, with its `port` and its environment: the configured root equal to its
`launcher_root` (the same rule as `control::own_environment`). There is no peer from any other
source. A declared instance without an environment is not asked (start fact `not asked (no
environment)`). Per environment one peer is relayed, the first in key order; the own
environment is never relayed.

**Request** (`relay::fetch`). One `GET /current?guard=database` (`PEER_TARGET`) on
`127.0.0.1:<peer port>` with `Host: 127.0.0.1:<port>`, `Connection: close` and **no `Origin`**:
the peer's read listener admits it as a non-browser request (Read listener, rule 2), and the
browser origin rule is unchanged. The peer answers from its last published snapshot (Read
listener, Serving), which triggers no collection, no refresh and no further request there. The
client is a plain HTTP/1.1 exchange on `std::net::TcpStream` (no new crate). Only a `200` with
`Content-Type: application/json` and one `Content-Length` is read. A redirect (3xx) is never
followed, and a transfer encoding, another status, a short body or a non-HTTP answer is
rejected.

**Bounds** (named constants in `src/relay.rs`):

| Constant | Value | Why |
|---|---|---|
| `PEER_TIMEOUT` | 2 s | The whole exchange. A peer answers from memory within milliseconds; 2 s tolerates a busy machine and frees a hanging peer's thread well within one interval. |
| `PEER_CONNECT_TIMEOUT` | 500 ms | The connect, within `PEER_TIMEOUT`. A closed loopback port refuses at once, so this only bounds an overloaded one. |
| `PEER_MAX_BYTES` | 512 KiB | Head and body together. The database result is bounded at 256 KiB by its producer (about 160 KiB worst case); the served rows are a projection of it, a real Lane 1 subject is about 5.5 KiB. A larger answer is refused and not read further. |
| `PEER_INTERVAL` | 15 s | From the start of one request to the start of the next, per peer. An observation changes only with a collection, and the own page reads every 5 s: a new one shows within three page reads, at four requests a minute per peer. |
| `STOP_SLICE` | 100 ms | How often a waiting or reading thread checks for a stop. |

**Admission** (`relay::admit`). An answer is admitted only when all of these hold:
- It is the `/current` contract: exactly the keys `current`, `instance`, `pause`, `published_at`.
- Its `instance` **and** the document's `instance` equal the configured peer. Loopback is not identity.
- `current` parses as this build's closed `Current` type (`deny_unknown_fields`, closed enums, so an inner value in another spelling is refused) with a readable state schema (3, 4, 5).
- It carries only `database` subjects, at most one, whose `physical_id` is the peer's environment.
- Every row's binding names that environment.
- Its times are consistent: a subject needs a `committed_at`, and neither `last_success_at` nor a row's `observed_at` is after it.

Schema 3 or 4 without database rows is a verified older Observer (`NOT_SUPPORTED`); with rows it
is refused. Everything else is `NOT_VERIFIABLE` with the reason, and a held observation of that
peer is dropped.

**States** (`/databases`, one per environment, in the order production, lane_1, lane_2):

| State | When | `subject` | `conformity` |
|---|---|---|---|
| `OBSERVED` | own: a database subject with `last_success_at`; peer: the same in an admitted answer | the subject | the subject's |
| `NOT_CURRENT` | a peer that answered before no longer answers | the last admitted one, with its times | `null` |
| `UNREACHABLE` | a peer that has not answered since this Observer started (`not asked yet` before the first request) | `null` | `null` |
| `PAUSED` | the source's store is paused (`pause` set) | its frozen facts when it has a document | `null` |
| `NOT_SUPPORTED` | a verified state schema 3/4 Observer without Database Guard | `null` | `null` |
| `NOT_OBSERVED_YET` | no database subject yet, never collected, or the state not loaded | `null` | `null` |
| `OBSERVATION_FAILED` | a subject without facts whose collection failed (`error`) | `null` | `null` |
| `NOT_VERIFIABLE` | an answer that is not the configured peer's own observation (with `reason`) | `null` | `null` |
| `NOT_CONFIGURED` | no root for the environment, or no instance of the machine file observes it | `null` | `null` |

**Served shape** (`GET /databases`, query `_` only): `{instance, environments[], published_at}`.
Each entry has `environment`, `source` (`own` | `peer` | `null`), `instance` (the source), `state`,
`reason`, `conformity`, `schema_version`, `generation`, `committed_at` (the source's commit),
`received_at` (a peer: when the admitted answer arrived), `checked_at` (a peer: the last request's
end) and `subject` (the source's database subject as it committed it: its rows keep their own
`observed_at`). Example, a relayed environment:

```json
{"environment": "lane_2", "source": "peer", "instance": "lane-2", "state": "OBSERVED",
 "reason": null, "conformity": "CONFORMS", "schema_version": 5, "generation": 131,
 "committed_at": "2026-12-01T10:02:11.418Z", "received_at": "2026-12-01T10:02:20.007Z",
 "checked_at": "2026-12-01T10:02:20.007Z", "subject": {"physical_id": "lane_2", "guard": "database", "…": "…"}}
```

**Memory only, no recursion.** The board (`relay::Board`) lives in memory. Nothing relayed is
written to `current.json`, `schedule.json`, `schedule_database.json` or any other file, and the
state and schedule contracts are unchanged. Relayed observations appear only on `/databases`,
never in `/current`, so what a peer reads from this Observer (`/current?guard=database`) is only
its own subject. `/health`, `/current`, `/batch` and `/schedule` keep their fields and meaning.

**Isolation.** Each relayed peer has its own thread (`epoptis-relay-<instance>`), which only
writes its record on the board under a short lock (no I/O under it). The run loop, the store,
the collectors, the schedule, the control pipe and the read listener never wait on it. A slow,
hanging, oversized or absent peer costs its own thread at most `PEER_TIMEOUT` per interval and
changes nothing in local operation. A stop sets the flag; every thread ends within one
`STOP_SLICE` (a connect within `PEER_CONNECT_TIMEOUT`), and the shutdown prints `relay    stopped`
before the listener closes.

**Freshness.** A relayed observation keeps its source, its `committed_at`, its generation and its
rows' `observed_at`. The last admitted one is kept while this Observer runs and turns
`NOT_CURRENT` (no conformity, reason `no answer since <received_at>: …`) once its peer no longer
answers.

**Control unchanged.** Scan, schedule and recovery of another environment stay `REFUSED
FOREIGN_SCOPE` (Control intake, guard selector).

**Tests.**
- `src/relay/tests.rs` (above).
- `tests/cli.rs`, with real binaries on scratch ports:
  - `three_observers_exchange_their_own_database_observations`: three instances relay each other; `/current` holds only the own subject; no file beyond the state contract.
  - `a_stopped_peer_turns_not_current_and_its_observation_keeps_its_time`: two instances; one stops.
  - `a_hanging_peer_delays_no_local_work`: the own collection and commit, a due database schedule, control, `/health`, a schedule commit and the `FOREIGN_SCOPE` refusal in time; one request per interval; a prompt stop.
  - `a_paused_peer_and_an_older_peer_are_named_as_such`: a real paused peer; a stand-in v1.8.0 peer with state schema 4.

## Orderly stop

A running instance creates the manual-reset event `Local\epoptis-observer-stop-<hash>` right after taking its state lock; `<hash>` is the lock's FNV-1a 64 of the canonical, lowercased `state_dir`, so the name is bound to exactly one instance (two instances never share a `state_dir`), and `Local\` keeps it inside the logon session. An event that already exists (a `stop` still holding a handle from an earlier run) is reset at creation. The run loop checks the event every 200 ms and, when set, runs the same orderly shutdown as Ctrl+C (an active collection is ended and recorded `ATTEMPT_INTERRUPTED`); the shutdown line names `stop`.

`stop --config <file> --instance <id>` only opens the event (`OpenEventW(EVENT_MODIFY_STATE)`): no event means not running (exit 4), and nothing is left behind. After `SetEvent` it polls every 100 ms until the instance's single-writer mutex no longer exists (the kernel releases it when the Observer process ends): exit 0; still held after 30 s: exit 5. It addresses only the named instance; it ends no process itself. This is a technical mechanism, not authentication; MainHost stays the lifecycle owner.

## Control intake

**Pipe.** After taking its state lock the instance creates `\\.\pipe\epoptis-observer-control-<hash>` (`<hash>`: the lock's FNV-1a 64 of the canonical, lowercased `state_dir`, as the stop event's) with `FILE_FLAG_FIRST_PIPE_INSTANCE` (a name already held refuses the start), `PIPE_REJECT_REMOTE_CLIENTS` and an explicit DACL built with Win32 security calls: two ACCESS_ALLOWED entries, the process token's user and SYSTEM, each `FILE_GENERIC_READ | FILE_GENERIC_WRITE`; nobody else. It is served on a thread of its own and closed in the orderly shutdown (`control  closed`, at most 2 s for open connections). Start facts and `/health` (`control`) name it. **Accepted residual (PL ruling):** any process of the same Windows user can open the pipe and send requests; there is no secret and no caller identification.

**Framing and limits.**
- One request per connection: one UTF-8 JSON object terminated by `\n`, at most 4096 bytes, arriving within 2 s; then one answer object terminated by `\n`; then the connection closes.
- At most 4 connections are handled at once; a further one is answered `REFUSED OVERLOADED`. At most 4 requests wait for the run loop (`OVERLOADED` beyond).
- A connection waits at most 10 s for the run loop's answer (`NO_ANSWER`).
- Requests are parsed and checked on the pipe thread, then applied in the run loop (`Runner::apply_control`), serialized with the coordinator. A scan only queues; the coordinator runs the collection on later steps, never inline.
- After the run loop ends (shutdown) every request is answered `REFUSED SHUTTING_DOWN`.

**Request** (closed: an unknown field or value is `REFUSED` with a reason and has no effect):

| Field | Values | Required |
|---|---|---|
| `action_id` | 1..=64 of `A-Z a-z 0-9 - _ . :` | always |
| `action` | `status` \| `request_scan` \| `configure_schedule` | always |
| `start_id` | the `start_id` of `/health` / `status` (≤ 64 printable ASCII); another value → `WRONG_INSTANCE` | `request_scan`, `configure_schedule` (optional for `status`) |
| `scope` | `production` \| `lane_1` \| `lane_2` \| `development` (= `lane_1` + `lane_2`, never a fourth target) \| `all` (every configured root of the instance, in the order `production`, `lane_1`, `lane_2`) | `request_scan`, `configure_schedule` |
| `mode` | `normal` \| `recovery` | `request_scan` |
| `cadence` | `No` \| `Daily` \| `Weekly` \| `Monthly` | `configure_schedule` |
| `guard` | `configure_schedule`: a watch-table world of every target of the scope, or `database`; `request_scan`: `dependency` or `database` (another value → `UNKNOWN_GUARD`, on the pipe thread); ≤ 64 printable ASCII | optional (`request_scan`, `configure_schedule`) |

A field the action does not take is `UNEXPECTED_FIELD`.

**Answer:** `{action_id, start_id, instance, outcome, reason, detail, targets}`:
- `action_id`: echoed, `null` when none was readable.
- `start_id` and `instance`: this process's.
- `outcome`: `OK` \| `QUEUED` \| `BUSY` \| `SCHEDULED` \| `RECOVERED` \| `REFUSED`.
- `reason`: `null`, or `MALFORMED` \| `UNKNOWN_FIELD` \| `MISSING_FIELD` \| `UNEXPECTED_FIELD` \| `INVALID_VALUE` \| `WRONG_INSTANCE` \| `NOT_CONFIGURED` \| `UNKNOWN_GUARD` \| `FOREIGN_SCOPE` \| `GUARD_NOT_ENABLED` \| `PAUSED` \| `NOT_PAUSED` \| `BATCH_ACTIVE` (with `BUSY`) \| `STORE_FAILED` \| `SHUTTING_DOWN` \| `OVERLOADED` \| `NO_ANSWER`.
- `detail`: a human sentence or `null`.
- `targets`: `[{target}]` for `OK` (the configured targets), `QUEUED` and `RECOVERED` (every configured target); `[{target, next_due}]` for `SCHEDULED` (`next_due` `null` for `No`).

**Rules.**

| Action | Effect |
|---|---|
| `status` | `OK` with the configured targets; nothing changes. |
| `request_scan` `normal` | Every target of the scope must be a configured root (else `NOT_CONFIGURED`, nothing done). Paused → `REFUSED PAUSED` (a normal scan never clears a pause). Any batch active, queued or waiting → `BUSY BATCH_ACTIVE`, nothing queued. Else every target is queued (`MANUAL`, one batch each, sequential) → `QUEUED`. |
| `request_scan` `recovery` | Only while paused (else `REFUSED NOT_PAUSED`). In-process, under the lock the instance holds, the same transition `rebuild-state` performs (`Store::rebuild`: a fresh unpaused generation, `schedule.json` reset only when unloadable), committed; then every configured target is queued once, as a start after `rebuild-state` does → `RECOVERED`. The only request that clears a pause. |
| `configure_schedule` | Paused → `REFUSED PAUSED`. Else one `schedule.json` commit for every (guard, target) key of the scope (the given guard, or every world of each target), with the CLI semantics: the cadence, `last_due` = the latest slot before now, `catchup` on, `last_run` kept → `SCHEDULED` with `next_due`. |

**Guard selector (BL-194 B1-D5, WO-B1-4-B).** Without `guard`, or with `dependency` on a scan,
every rule above is unchanged (the Dependency behaviour of every scope). `database` names the
Database Guard, whose one subject is `database@<own>`: `<own>` is the instance's **own
environment**, the configured root that equals its `launcher_root` (compared case-insensitively,
either separator, no trailing separator; `control::own_environment`, set once at start from the
configuration, never from a request). A database request (scan, recovery or schedule) is checked
in this order:

1. no own environment (the launcher is no configured root) → `REFUSED NOT_CONFIGURED`;
2. a scope other than `all` or the own one (`development`, another root, configured or not) →
   `REFUSED FOREIGN_SCOPE`; `all` maps to the own environment only;
3. the switch of the request's kind is `false` in this build → `REFUSED GUARD_NOT_ENABLED`
   (`database scans of <own> are not enabled …; nothing queued` or `database schedules of <own>
   are not enabled …; schedule_database.json is not written`); `current.json` is not written either.
   Two switches (PM1, WO-B1-4-B), **both `true`**: `control::DATABASE_SCANS_ENABLED` (a scan or
   recovery with guard `database`; since B1-4c, with the launch) and
   `control::DATABASE_SCHEDULES_ENABLED` (`configure_schedule` / `set-schedule` with guard
   `database`, and whether the database entry is ever due; since B1-4-D, after the PL ruling of
   2026-11-30 that database schedules live in `schedule_database.json`).

The same rules queue `database@<own>` (`MANUAL`) and write the one `schedule_database.json` entry
`(database, <own>)`; each switch opens only its own kind. A schedule request is refused
`STORE_FAILED` while `schedule_database.json` is unloadable (the detail names the repair). A
`database` entry in `schedule.json` is never due (`Runner::schedulable`). `configure_schedule` without a guard, and `all`,
still mean the worlds only. The gate (MK system policy, M² capability gate) decides
`request_scan` / `configure_schedule` as before: a guard value is no action kind.

A repeated `action_id` within 600 s (at most 256 remembered, oldest dropped) returns the first answer again and has no second effect. That holds for every request that reached the run loop, BUSY and refusals there included, so a retry needs a new id. Requests refused on the pipe thread (parse, `WRONG_INSTANCE`) are not remembered.

## Lane command

`Gepetto/Epoptis/dependency_reporting/Invoke-Observer.ps1` builds, checks, probes, starts, stops
and rebuilds the state of the Observer of the root it lives in (three levels above it). It needs
PowerShell 7.1 or later (`pwsh`; the lane key uses .NET 5 `SHA256.HashData`): on an older host
every verb refuses first with one line, exit 2, naming the required and the found version, e.g.
`[BLOCKED] Invoke-Observer.ps1 needs PowerShell 7.1 or later (pwsh); this is Desktop PowerShell 5.1.26100.9818`.
The receipt is read with `ConvertFrom-Json -AsHashtable` alone (no 7.5-only `-DateKind`). It sits
in the Epoptis reporter package, whose prefix the `epoptis.dependency_reporting` Family bounds,
and not under `observer/**`, which has no Family and plans GLOBAL. Its tests are
`Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py` (`TestLaneCommand*`): the real
script from a scratch root with a stand-in binary and a stand-in `cargo` on PATH; nothing builds,
and every machine file is a scratch file.

**Instance selection.** `check`, `probe`, `start`, `stop` and `rebuild-state` take exactly one
of `-Instance <id>` or a port (positional after the verb): the one entry under `instances` in
`-Config` whose `port` is that port. No entry, or more than one, with that port is a refusal
naming the port (`port <n>: no instance in <file> has this port`). `-Config` has no default
(F203-02); it is given by name or positionally after the port, and an empty value (`''`) is the
same as not given: every verb but `build -ReleaseCommit` then refuses, exit 2, changing nothing:
`[BLOCKED] no machine file: name -Config <machine-config>\observer.local.json (MainHost and the
release tools take it from paths.machine_config_dir)`. MainHost uses
the port form: it knows its Os port and the Observer port is Os + 820, and it never reads the
machine file. It passes `<paths.machine_config_dir>\observer.local.json` as the third positional
argument when its instance `runtime.local.json` sets `paths.machine_config_dir` (BL-203, rule in
`Gepetto/config/FACT_SHEET.md`), else `''`. The release fence's `probe` gets the same file as
`-Config` (`tools/release/README.md`, Fence). An operator call names `-Config` explicitly, e.g.
`Invoke-Observer.ps1 check -Instance lane-1 -Config <machine-config>\observer.local.json`.

**Instance ownership (F203-02).** `check`, `start`, `stop` and `rebuild-state` act only on an
instance of the script's own code tree, by `-Instance` or by port alike: the instance's
`launcher_root` and the root three levels above the script (from `$PSScriptRoot`, never the
working directory) must be the same directory once both are resolved physically
(GetFinalPathNameByHandle, so production's `<ProdRoot>\current` names the release it points
at). A missing, invalid or unresolvable `launcher_root` refuses as well. The check reads only
`-Config` and runs before the binary is touched: `[BLOCKED] instance <id> belongs to
<launcher_root>, not to this tree <code root>; nothing was changed`, exit 2. `build` is not
concerned; `probe` is exempt from this comparison alone (the release fence asks the running
tool's own lane command about the outgoing release's instance), its other checks stay.

**Two modes**, decided by the root (three levels above the script):

| | Lane (no `release.json` at the root) | Release (`release.json` at the root) |
|---|---|---|
| Binary and receipt | `<machine-local root>\epoptis-observer\<12 hex>\bin\` (beside the `machine-config` directory of the named `-Config`) | `<release>\Gepetto\Epoptis\observer\bin\epoptis-observer.exe` and `epoptis-observer.receipt.json`, ordinary tree files listed in `release.files.sha256` |
| `build` | builds (below) | refused, exit 2: a sealed release never builds |
| `check` / `probe` / `start` / `stop` / `rebuild-state` | the receipt checks below | the same, plus the receipt's `commit` = `release.json`'s `commit`; a refusal names "materialize it again", never `run: build` |

- `build` follows the Commands rules below. It runs the release profile from this
  directory, with `RUSTUP_AUTO_INSTALL=0`, `CARGO_NET_OFFLINE=true`, `RUSTC_WRAPPER` and
  `RUSTFLAGS` removed (not set empty: cargo prefers an empty `RUSTFLAGS` to the target-specific
  flags), `CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS=-Clink-arg=/Brepro` (PL ruling H1; no path
  remapping), and `--offline --frozen --target x86_64-pc-windows-msvc`. Two clean builds of one
  commit on this host are byte-identical; the crate's own source paths are relative, dependency
  paths under `CARGO_HOME` are embedded. The lane's Observer lives under the machine-local
  root, the directory that holds `machine-config` (the parent of `-Config`'s directory; there
  is no default `-Config`, F203-02; in a lane `-Config` must lie in a directory named
  `machine-config`, else every verb refuses with exit 2), in
  `<machine-local root>\epoptis-observer\<lane key>\` with `<lane key>` = the first 12 hex of
  sha256(lowercase lane root): `target\` is `CARGO_TARGET_DIR` (disposable, outside the
  repository, short), `bin\` holds binary and receipt. Nothing lies under a temporary
  directory (BL-194 B0-E). The caller's environment is restored afterwards. Only after cargo,
  the lock check and `--version` succeed is the pair promoted: binary and receipt (atomic,
  UTF-8 without BOM) are written to `bin.staging\`, `bin\` is moved to `bin.previous\`,
  `bin.staging\` becomes `bin\` and `bin.previous\` is removed. A reader finds the previous
  pair, no pair, or the new pair, never a mix; any failure before the promotion leaves the
  previous pair untouched (a `bin\` whose binary still runs cannot be moved: the build fails
  and keeps it); a failed second move puts the previous pair back. `binary_sha256` is that of
  the promoted binary, checked again after the move. Every other verb reads only `bin\`: no
  fallback to cargo's output or an old location. The receipt has exactly these keys:
  - `schema` (1), `crate`, `version` (the binary's `--version` output);
  - `commit` (HEAD) and `dirty`: any porcelain entry under `Gepetto/Epoptis/observer`;
  - `cargo_lock_sha256`, checked unchanged across the build, and `binary_sha256`;
  - `toolchain{rustc,cargo}` (`-V` output), `target`, `profile`, `lane_root`, `built_at` (UTC).
- `build -ReleaseCommit <40 hex>` is the release build form; materialize step 6c runs it on the
  extracted release tree before the inventory (`tools/release/README.md`). It builds the tree's
  own sources with the same cargo arguments and environment, without git; it refuses on a git
  checkout (`.git` at the root), on a malformed commit and with any verb other than `build`. It
  places the binary and a schema-1 receipt in the tree (`commit` = the given commit, `dirty` =
  false, `lane_root` = the release directory) and removes its target directory, which belongs to
  that release root alone: `<tree drive>\Temp\epoptis-observer\<12 hex of the tree root>`,
  unchanged by B0-E, gone when the build ends; the form reads no machine file.
- `check` starts and builds nothing: the instance selection and the receipt checks of `start`,
  then `[OK] check: instance=<id> port=<n> binary verified`, exit 0, or the refusal, exit 2.
  MainHost runs it before it opens the Observer pane.
- `start` never builds. It refuses with exit 2 when the instance cannot be selected, the binary
  or the receipt is missing, the receipt is not JSON or its key set differs, the receipt's
  `cargo_lock_sha256` differs from the crate's `Cargo.lock`, or the binary's sha256 differs from
  the receipt. Otherwise it runs `epoptis-observer run --config <Config> --instance <id>` in the
  foreground of the calling terminal and returns the Observer's exit code. Its banner names both
  ways to end the instance: `(end it with Ctrl+C here, or from another terminal: Invoke-Observer.ps1 stop -Instance <id>)`.
- `stop` never builds, refuses exactly as `start` does, then runs `epoptis-observer stop --config
  <Config> --instance <id>`, prints its line and returns its exit code unchanged: 0 stopped,
  4 not running, 5 did not end within 30 s, 1 configuration or OS error. No retry, no kill, no
  fallback.
- `rebuild-state` never builds, refuses exactly as `start` does, and then runs `epoptis-observer
  rebuild-state --config <Config> --instance <id>` and returns its exit code (3 while a live
  Observer holds the state directory).
- `probe` is the release fence's absence proof. It is read-only: it starts, builds, signals and
  writes nothing, in lane and in release mode. It has the same instance selection and refusals
  as `start` (exit 2), then answers:

  | Exit | Answer | Evidence |
  |---|---|---|
  | 0 | running | the binary's `control --action status` answered over the instance's control pipe (an Observer without its listener included), or there is no pipe but the instance's stop event exists (starting or shutting down) |
  | 4 | not running | no control pipe and no stop event, or no state directory: the evidence on which `stop` reports "not running" |
  | 5 | cannot tell | no `state_dir` for the instance in the machine file, `control` failed otherwise, or the event cannot be looked up |

  The stop event is opened for `SYNCHRONIZE` only, never set, under the Observer's own name for
  it (*Orderly stop*). The script restates that rule; one shared vector pins both
  (`stop.rs` and `test_world_state.py`).
- Exit codes: 0 success (`start`, `stop`, `rebuild-state`: the Observer's own code), 1 build
  or tool failure, 2 refused (also PowerShell older than 7.1), and `probe`'s 0/4/5 above.

## How versions are owned

| What | Owner | Change path |
|---|---|---|
| Direct crate versions | The BL-183 baseline frozen at 2026-11-20T14:47Z, with notify raised to 9.0.0 by PL ruling (2026-11-21), less the four crates no code used (tokio-util, tower-http, tracing, tracing-subscriber): tokio 1.54.1, axum 0.8.9, tower 0.5.3, notify 9.0.0, windows-sys 0.61.2, sysinfo 0.40.4, serde 1.0.229, serde_json 1.0.154, arc-swap 1.9.5, tempfile 3.27.0. | A new version or crate is a Dependency Renewal / BL-192 delta that resolves, reviews, fetches and qualifies it; never an ad-hoc `cargo update`. |
| Resolved graph | `Cargo.lock`; every build runs `--locked` or `--frozen`, so a stale lock refuses. | Regenerated only with an approved version change. |
| Features | `Cargo.toml`, the smallest set per crate: default features off where they add unneeded code, `full` never used. | With the code that needs them. |
| Toolchain pin | `rust-toolchain.toml` here, equal to `tools/rust/tool-pins.toml` `[toolchain]`, which the host provisioner installs (`tools/Invoke-RustProvision.ps1`). | MX only, together with `tools/rust/tool-pins.toml`. |

Feature choices: tokio `rt, macros, net, time, sync, io-util, signal` (a current-thread
runtime; child processes are created with `CreateProcessW`, files with std); axum `http1, tokio, json` (router is ungated; `serve` needs `tokio` with `http1`); tower
none (`Service`, `Layer`, `ServiceBuilder` are ungated); notify none (the Windows
`ReadDirectoryChangesWatcher` needs no feature; in 9.0.0 the default still only adds macOS
FSEvents, and the new `futures`/`tokio` handler features are not enabled); windows-sys
`Win32_Foundation, Win32_System_Threading, Win32_System_JobObjects, Win32_Storage_FileSystem,
Win32_Security` (`Win32_Security` because windows-sys compiles `CreateJobObjectW`, whose first
parameter is `*const SECURITY_ATTRIBUTES`, only with it);
sysinfo `system` (processes); serde default `std` + `derive`; serde_json default `std`;
arc-swap none; tempfile default `getrandom` (OS-seeded temporary names; without it the crate
documents that names may be predictable).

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
`CARGO_TARGET_DIR`, `RUSTFLAGS` absent:

```powershell
$env:CARGO_NET_OFFLINE = 'true'
$env:HTTP_PROXY = $env:HTTPS_PROXY = $env:ALL_PROXY = $env:CARGO_HTTP_PROXY = 'http://127.0.0.1:9'
# two independent release builds, compared byte for byte
cargo build --release --offline --frozen --target x86_64-pc-windows-msvc
# counter-proof: an empty CARGO_HOME must refuse without downloading
#   (toolchain cargo.exe/rustc.exe called by path, RUSTUP_HOME the real one)
cargo test --offline --frozen --target x86_64-pc-windows-msvc
cargo nextest run --offline --frozen --target x86_64-pc-windows-msvc
cargo llvm-cov nextest --summary-only --offline --frozen --target x86_64-pc-windows-msvc
```

`cargo fmt --all` (write mode) rewrites the files it formats with CRLF on this host, while
`.gitattributes` checks them out LF; after it, convert them back to LF (Git stores LF either
way). `cargo fmt --all -- --check` accepts the LF files.

`cargo fetch --target x86_64-pc-windows-msvc` caches the Windows graph only; lock entries for
other platforms (inotify, kqueue, objc2, rustix, wasi and similar) are locked but not fetched.
