# Epoptis Observer — Fact Sheet

## Purpose and boundary

The Epoptis Observer (`os_organism/Epoptis/observer`, Rust crate `epoptis-observer`) keeps the
durable dependency and database observation state of one Os instance (production or a lane).
One process per instance, selected in the machine file, which it reads once:

- **State:** one state directory with `current.json`, `schedule.json` and, once set,
  `schedule_database.json`; one complete generation per commit, atomic replacement, a
  single-writer lock, fail-closed start recovery.
- **Triggers:** the ChangeSource watches the files that define each dependency world in every
  configured root (hints and coverage, never facts) and the instance's own database store files;
  the schedule makes a (guard, environment) due Daily, Weekly or Monthly at 03:00 local time;
  operators request scans over the control pipe.
- **Collection:** the Coordinator records hinted subjects dirty/STALE once, queues them and runs
  at most one batch per instance, waiting out mutations with bounded backoff. A batch runs the
  unchanged Dependency Reporter (one target per batch) or the Database Guard collector (own
  environment) as a contained child in a kill-on-close Job Object, validates its result against
  closed types and commits it as one generation.
- **Serving:** reads only (GET `/health`, `/current`, `/batch`, `/schedule`, `/databases` on
  `127.0.0.1:<port>`, one paired browser origin, not authenticated); the other instances' own
  database observations are relayed in memory; control (status, scan, recovery, schedule) goes
  over a per-instance local named pipe, never over the read listener; an orderly stop over a
  per-instance named event.

The Reporter is documented in `os_organism/Epoptis/dependency_reporting/FACT_SHEET.md`; the
Database Guard collector and its result contract in
`os_organism/Epoptis/database_reporting/FACT_SHEET.md`. This sheet owns the Observer side only.

**Lifecycle.** MainHost starts, observes and stops the Observer as its optional sixth service
`epoptis` (`os_organism/EC/bootstrap/FACT_SHEET.md`, §9 `epoptis`): `os.cmd start` runs the lane
command's `check` and then `start` by port (Os port + 820) in a pane, judges it by the port's
listener (`epoptis-observer.exe`) and `GET /health`; `stop` runs the lane command's `stop`. A
missing binary, receipt, machine file or instance entry leaves it unstarted and the start
`DEGRADED_USABLE`; the five other services start regardless. In a release the binary is a sealed
tree file built at materialize (*Lane command*, release mode), and the release fence proves it
absent with `probe` before a pointer changes (`tools/release/README.md`, Fence). By hand, the
lane command starts an instance in the foreground of any terminal.

## Files

| Path | Role |
|---|---|
| `Cargo.toml` | Package `epoptis-observer` 0.0.0, edition 2024, `rust-version = "1.100"`, `publish = false`; 9 direct crates, `tempfile` the one dev-dependency (*How versions are owned*). |
| `Cargo.lock` | The Observer's own complete lock (v4), all targets; shared with no other Rust project. |
| `rust-toolchain.toml` | Toolchain 1.100.0, profile minimal, rustfmt/clippy/llvm-tools, target `x86_64-pc-windows-msvc`, for every cargo command run in this directory. |
| `src/main.rs` | Command line, start facts, the foreground loop (tokio current-thread runtime, 500 ms step, 200 ms stop-event check, Ctrl+C re-enabled at start), snapshot publication after every step, `stop`, `control`, `rebuild-state`, `repair-database-schedule`, `set-schedule`. |
| `src/lib.rs` | Library `epoptis_observer`: `change`, `collector`, `config`, `console`, `control`, `coordinator`, `port_contract`, `relay`, `runner`, `schedule`, `serve`, `state`, `stop`, `timestamp`. |
| `src/port_contract.rs` | `OS_PORT_OFFSET = 820` and the paired origin; the one place the offset is written. |
| `src/config.rs` | The closed machine-file schema and its refusals (serde_json `Value`, no derive); `Config::peers` for the relay. |
| `src/state/` | `mod.rs` `Store` (open + start recovery, commits, atomic write, `rebuild_state`, `repair_database_schedule`); `model.rs` closed serde types; `batch.rs` pure generation transitions and the structural check; `freshness.rs`; `lock.rs` single-writer mutex; `fault.rs` crash-test pause points (unit-test build only). |
| `src/change/` | `mod.rs` ChangeSource (`WATCH_TABLE`, notify watches, hints, coverage, database scope); `identity.rs` read-only identities (content FNV-1a 64, scope, directory/file index); `layout.rs` the package directory of a watched tree. |
| `src/coordinator.rs` | Queue, one active batch, the `Collector` seam (`batch_for`, `start`, `poll`, `committed`, `shutdown`), `MutationProbe` / `FsMutationProbe`, backoff. |
| `src/runner.rs` | One running instance: store + ChangeSource + Coordinator + schedule; start recheck; initial collections; `apply_control`; shutdown. |
| `src/collector/` | `mod.rs` Reporter bridge; `job.rs` kill-on-close Job Object and descendant tracking; `launcher.rs` launcher constants bound to `Invoke-DependencyReport.ps1`; `report.rs` closed `latest.json` and `report::database` types; `mapping.rs` result → outcomes; `database.rs` database collector and `Dispatch`. |
| `src/schedule.rs` | Slots per cadence in local time (injected `LocalClock`), due check, catch-up. |
| `src/serve.rs` | The read listener (rules, routes, limits) on its own thread. |
| `src/relay.rs` | Peers, the one read-only peer request, admission, the in-memory `Board`, `/databases`. |
| `src/control.rs` | Control pipe: name, DACL, framing, closed request parsing, repeated-id memory, the client `send`; the database switches. |
| `src/stop.rs` | The per-instance stop event: name, creation, `request`; the shared name vector (pinned with the lane command). |
| `src/console.rs`, `src/timestamp.rs` | Rate-limited terminal lines; `Timestamp` (UTC ms, `YYYY-MM-DDTHH:MM:SS.mmmZ`, no date-time crate). |
| `src/*/tests.rs`, `src/*/fixtures/`, `tests/cli.rs` | Unit tests per module on real files, pipes, ports and processes; `tests/cli.rs` runs the built binary (`CARGO_BIN_EXE_epoptis-observer`) end to end. Fixtures: `collector/fixtures/report.json` (trimmed real Reporter report), `collector/fixtures/database-result.json` (kept in the Python collector's shape by `database_reporting/tests/test_result.py`), `relay/fixtures/database-subject.json`. |

## Command line

All instance verbs take `--config <path> --instance <id>`; options in any order, each exactly
once, non-empty.

| Invocation | Behaviour | Exit |
|---|---|---|
| `epoptis-observer --version` | Prints `epoptis-observer 0.0.0`. | 0 |
| `run` | Validates the machine file, re-enables Ctrl+C (`SetConsoleCtrlHandler(NULL, FALSE)`: a child of a new process group inherits the ignore flag), installs the shutdown handlers, takes the state lock, opens/recovers `state_dir` (created when absent), creates the stop event and the control pipe, binds the read listener, then prints the start facts (below) and runs the loop. Ends on Ctrl+C, Ctrl+Break, console close or the stop event: an active collection's tree is ended (subjects `ATTEMPT_INTERRUPTED`), control answers `SHUTTING_DOWN`, relay threads end (`relay    stopped`), listener and pipe close (`listen   closed`, `control  closed`; open connections get ≤ 2 s), then `<time> epoptis-observer shutdown (ctrl_c\|ctrl_break\|console_close\|stop)`. Writes to a vanished console are ignored, so a close still exits 0. | 0 |
| `run`, pipe or port cannot be created/bound | `epoptis-observer: start refused: cannot listen on 127.0.0.1:<port>: <error>` (or the pipe error). The lock is taken first, so a second `run` of a live instance still exits 3. | 1 |
| `stop` | Opens the instance's stop event (never creates it), sets it, waits until the state lock is released, ≤ 30 s. `stop <id>: stopped`. | 0 |
| `stop`, not running (no event, or no `state_dir`) | `stop <id>: not running (no Observer holds <state_dir>)` on stderr; no event left behind. | 4 |
| `stop`, still running after 30 s | `stop <id>: signalled, but it did not end within 30 s`. | 5 |
| `control --action <status\|request_scan\|configure_schedule> [--scope <production\|lane_1\|lane_2\|development\|all>] [--mode <normal\|recovery>] [--cadence <No\|Daily\|Weekly\|Monthly>] [--guard <world\|dependency\|database>]` | Reads the instance's `start_id` with a `status` request, sends one request (`action_id` `cli-<ms>-<pid>`; `--mode` defaults to `normal` for `request_scan`), prints the answer as one JSON line (*Control*). | 0 `OK`/`QUEUED`/`SCHEDULED`/`RECOVERED`; 6 `BUSY`; 7 `REFUSED`; 4 not running (`control <id>: not running (no control pipe for <state_dir>)`); 1 pipe I/O error |
| `rebuild-state` | **Clears a pause.** Writes a fresh, empty, unpaused `current.json` (numbered after the previous generation when that is a loadable document of this instance, else 1); resets `schedule.json` and `schedule_database.json` each to its default only when that file is not loadable (a loadable or absent `schedule_database.json` is left byte for byte); prints the generation, the pause it cleared and any reset. | 0 |
| `repair-database-schedule` | Replaces an unloadable `schedule_database.json` atomically by an empty database schedule: `… replaced by an empty database schedule (was <reason> <detail>; <n> bytes, fnv1a64 <hex>)`; a loadable or absent file is left (`… is LOADED\|ABSENT; nothing to repair, nothing written`). Touches nothing else (not the pause, not `current.json`). | 0 |
| `set-schedule --guard <world\|database> --environment <production\|lane_1\|lane_2> --cadence <No\|Daily\|Weekly\|Monthly>` | Sets one entry: a world's in `schedule.json`, `database` (own environment only) in `schedule_database.json`; `last_due` = latest slot before now (first due at the next slot), `catchup` on, `last_run` kept. `set-schedule <guard>@<environment>: <cadence>, next due <time>`. | 0 |
| `set-schedule` refused | `set-schedule refused: <reason>`, nothing written: `development` ("Development is no scope"), unknown environment, a root that is `null`, a guard that is no watch-table world nor `database`, an unknown cadence; `database` for any environment but the own one, or while database schedules are disabled. | 2 |
| any verb, invalid machine file | One `observer configuration refused: …` line (*Configuration file*); nothing started. | 1 |
| any verb, state file operation failed | `observer state failed: <action> <path>: <error>`. | 1 |
| `run`, `rebuild-state`, `repair-database-schedule`, `set-schedule` while another live Observer holds the state directory | `observer state refused: <dir>: another live Observer holds it (<mutex name>)`; nothing touched. | 3 |
| anything else (no/unknown verb or option, repeated option, missing value, empty instance, extra argument) | The usage line (every verb above) on stderr. | 2 |

**Start facts** (timestamped, before the loop): instance; `listen` (address and routes); `origin`
(paired Os page); `stop` (event name and the `stop` command); `control` (pipe name); the three
roots, config path, state directory; `current  generation <n>, <m> subject(s), schema <v>` (a
schema-3/4 file adds `read as is; the next commit writes schema 5`) or `not loaded`; `pause`
(`none` or `AUTO_PAUSED <reason>: <detail>`); `recovery` when an interrupted attempt or leftover
temp files were handled; `schedule` findings; `watch` counts (scopes, roots, directories watched,
absent, lost, uncovered); `collect` (Reporter command line, deadline 900 s, scratch dir);
`database` (collector command line, deadline 120 s, `OS_ORGANISM_ROOT`/`OS_ORGANISM_INSTANCE_DIR`)
or `database none: …`; `relay` (peers, interval and bounds, or `no peer`, plus `not asked (no
environment): <ids>`); one `hint` line per subject the start recheck found changed; one `queue`
line per initial collection.

## Configuration file

One JSON file per machine, `<machine-config>\observer.local.json`: the file an instance's
`paths.machine_config_dir` names (`os_organism/config/FACT_SHEET.md`; there is no default). It sits
beside the lane-provision inputs, which read only their own named files
(`client_topology.local.json`, `registry_placement.local.json`). Placeholder used below:
`<MachineLocal>` = the machine-local root, the parent of the `machine-config` directory.

```json
{
  "roots": { "production": "<ProdRoot>\\current", "lane_1": "<LaneRoot of lane-1>", "lane_2": "<LaneRoot of lane-2>" },
  "production_context": { "tools_root": "<ProdRoot>\\tools", "instance_root": "<ProdRoot>\\instance" },
  "instances": {
    "production": { "port": 8900, "state_dir": "<StateRoot>\\epoptis\\observer",
                    "launcher_root": "<ProdRoot>\\current", "scratch_dir": "<StateRoot>\\epoptis\\collector\\production" },
    "lane-1": { "port": 18900, "state_dir": "<LaneRoot of lane-1>\\os_organism\\var\\data\\epoptis\\observer",
                "launcher_root": "<LaneRoot of lane-1>", "scratch_dir": "<MachineLocal>\\epoptis-observer\\<lane key>\\collector" },
    "lane-2": { "port": 28900, "state_dir": "<LaneRoot of lane-2>\\os_organism\\var\\data\\epoptis\\observer",
                "launcher_root": "<LaneRoot of lane-2>", "scratch_dir": "<MachineLocal>\\epoptis-observer\\<lane key>\\collector" }
  }
}
```

- `roots` holds exactly `production`, `lane_1`, `lane_2`: an absolute Windows path, or `null`
  when that root does not exist on this machine.
- `production_context {tools_root, instance_root}` (absolute) is required when
  `roots.production` is set: the Reporter's `--tools-root` / `--instance-root` for production and
  the base of tools-root watch rows.
- `instances.<id>` is exactly `{port, state_dir, launcher_root, scratch_dir}`.
  - `state_dir`: a lane's is `<LaneRoot>\os_organism\var\data\epoptis\observer` (Git-ignored via
    `os_organism/var/`); production's `<StateRoot>\epoptis\observer`.
  - `launcher_root`: the root whose Reporter and `.venv` collect — a lane root, or production's
    `<ProdRoot>\current`. The configured root equal to it is the instance's **own environment**.
  - `scratch_dir`: attempt reports and the shared cache. Never a configured root, `state_dir` or
    `launcher_root` or inside one, never shared. Keep it outside `os_organism/var/data` (*Operating
    rule: gate batches*) and outside any scratch directory an operator empties: a lane's is
    `<MachineLocal>\epoptis-observer\<lane key>\collector` (beside the lane command's `bin\` and
    `target\`), production's `<StateRoot>\epoptis\collector\production`. Recreated on every run.
- Read once at start: no reload, overlay, environment override or fallback. The Observer neither
  imports nor reads `os_organism/config`.

Every refusal is one line, `observer configuration refused: <file>: <entry> = <value>: <reason>`;
checks run in this order, the first failure is reported:

| Refusal | Entry / value shown |
|---|---|
| file unreadable; not JSON; top level not an object | `<file>` / `<unread>`; `<document>` / `<unparsed>`; `<document>` / the value |
| unknown key (top level, in `roots`, in an instance; e.g. a top-level `launcher_root`) | e.g. `roots.lane_3` / `"D:\\X"` |
| required key missing | e.g. `roots.lane_2` / `<absent>` |
| root neither string nor null; relative (also drive-relative `D:x`) | e.g. `roots.production` / `7` |
| duplicate non-null root (case-insensitive, either separator, trailing separator ignored) | the later root, naming the earlier |
| instance not an object; port not an integer, outside 1..65535, or paired Os port (port − 820) outside 1..65535 | e.g. `instances.lane-1.port` / `820` |
| duplicate port; `state_dir` shared | the later instance in key order, naming the earlier |
| `state_dir` not a string, relative, equal to or inside `roots.production` | e.g. `instances.lane-1.state_dir` / `"var\\data"` |
| `production_context` missing while `roots.production` is set; a relative path in it | `production_context` / `<absent>` |
| `launcher_root` / `scratch_dir` missing, not a string, relative | e.g. `instances.lane-1.scratch_dir` / `"Temp"` |
| `scratch_dir` equal to or inside a root, a `state_dir` or a `launcher_root`; shared | naming the place / the earlier instance |
| requested instance not declared | `instances.<id>` / `<absent>` |

## State directory

### Files and schema versions

All files are pretty-printed JSON, UTF-8 without BOM, LF, trailing newline, each with
`schema_version`, `writer{name,version}` and `instance`. No database, history, shard or lock
file. A file is written only when it changes (a new instance's directory stays empty until its
first commit). During a write a temporary `.<name>.<pid>.<nanos>.tmp` exists beside the target;
a killed writer's leftover is removed at the next start.

| File | Content | Schema |
|---|---|---|
| `current.json` | One complete generation (`model::Current`). | writes 5; reads 3, 4, 5 (`READABLE_SCHEMA_VERSIONS`) |
| `schedule.json` | Cadence per (world, environment) (`model::Schedule`). Never holds a `database` entry: no code path writes one (`Store::set_schedule_entries` refuses it), because v1.8.0 loops on one (below). | 3 |
| `schedule_database.json` | The database schedule: same shape, schema, validation, atomic write and leftover cleanup as `schedule.json`, only `database` entries. Absent until one is set. | 3 |

**Schema upgrades (read-upgrade rule).** Schema 5 added `database_rows`, 4 `world_checks`, 3
`rows` and `NOT_DECLARED`. A schema-3 or schema-4 `current.json` is no pause: it is loaded as is
(schema-3 subjects have `world_checks` `null` until collected again; neither has
`database_rows`), left byte for byte, and the next commit of any kind writes schema 5. Any other
version starts AUTO_PAUSED `UNKNOWN_SCHEMA` (cleared by `rebuild-state`, which writes schema 5). A
schema-3 document carrying `world_checks`, or a 3/4 document carrying `database_rows`, is
`CORRUPT_STATE`.

**Older binaries.** A schema-4 build (v1.8.0) on a schema-5 file starts AUTO_PAUSED
`UNKNOWN_SCHEMA`, file left byte for byte; its `rebuild-state` writes an empty schema-4
generation, which this build reads as is. v1.8.0 ignores `schedule_database.json`. A `database`
entry in `schedule.json` would make v1.8.0 loop: due, it queues `database@<env>`, its collector
turns the key into a Dependency batch of `<env>` without dequeuing the key, so batches follow each
other until the process stops (every scan `BUSY`); v1.8.0's `set-schedule` and
`configure_schedule` refuse the guard, its `rebuild-state` keeps such an entry.

**Unloadable `schedule_database.json`** (not JSON, unknown schema, another instance, failed
check) never pauses the store: database schedules are disabled (`DatabaseSchedule::Unloadable`),
the file is left byte for byte and reported (start fact `schedule`, `/schedule`'s
`database_schedule`); Dependency schedules and scans and manual database scans keep working;
`repair-database-schedule` (or `rebuild-state`) replaces it.

### `current.json`

| Field | Content |
|---|---|
| `generation`, `committed_at` | +1 per commit (generation 0 is the never-written empty state); commit time |
| `recovery` | `{state: NORMAL\|AUTO_PAUSED, pause: null \| {reason, detail, since}}`, `pause` set exactly when paused |
| `last_attempt` | `null` or `{id, scope[{guard,physical_id}], per_subject_status[{guard,physical_id,status: RUNNING\|SUCCEEDED\|FAILED\|INTERRUPTED}], outcome: RUNNING\|SUCCEEDED\|PARTIAL\|FAILED\|INTERRUPTED, started_at, finished_at}` |
| `subjects[]` | Sorted by (guard, physical_id), each once: `physical_id`, `host_id`, `environment_aliases[]`, optional `client_refs[]`, `guard`; `applicability: APPLICABLE\|NOT_APPLICABLE`; `installed`, `declared`, `latest`, each `null` or `{value, source{kind: LOCAL_INSPECTION\|DECLARATION\|UPSTREAM_REGISTRY, reference}, as_of}` (kind fixed per slot, in that order); `historical`; `dirty`; `stale_reason` (`null` or `{code: CHANGE_HINT\|COVERAGE_LOST\|SOURCE_CHANGED_AT_START\|MUTATION_TIMEOUT, detail, at}`); `source_identity` (scope identity when collected); `last_success_at`; `conformity: CONFORMS\|DRIFT\|UNKNOWN\|NOT_DECLARED`; `freshness: FRESH\|STALE\|UNKNOWN`; `activity: IDLE\|QUEUED\|RUNNING\|FAILED`; `coverage: FULL\|PARTIAL\|NONE`; `error`; `world_checks`; `rows[]`; `database_rows[]` (omitted when empty) |
| `world_checks` | uv world subjects only, else `null`: `{lock_currency, environment, interpreter_conformity}`, each `{check, verdict: conforms\|violates\|unknown, observation_status: ok\|source-unavailable\|parse-failed\|manager-failed, detail}` — the Reporter's `world_state` of the last success (without `evidence`). Replaced by every success, `null` after NOT_APPLICABLE, kept (historical) after a failure. |
| `rows[]` | One dependency row each: `row_id` (`<world>/<package>` or `<world>/crate:<name>`), `kind: PACKAGE\|CRATE\|TOOL`, `name`, `location`, `installed`/`declared`/`latest` facts (`latest.as_of` = observed_at − the Reporter's cache age), `state: CONFORMS\|DRIFT\|UNKNOWN\|NOT_DECLARED\|NOT_APPLICABLE\|OBSERVED`, the Reporter's verdicts verbatim (`observation_status`, `comparison_declared`, `comparison_upstream`), `reason`; host rows also `per_root[{root, declared, comparison_declared, state, as_of}]` |
| `database_rows[]` | `database` subjects only: one row per store role, sorted, unique: `role`, `path`, `presence: EXPECTED_PRESENT\|EXPECTED_MISSING\|UNKNOWN`, `identity` (`null` or `{volume, file_id, size, modified_ns}`), `binding`, `observed_at` (`null` when unreadable), `freshness`, `historical`, `conformity: CONFORMS\|DRIFT\|UNKNOWN`, `schema`, `reference`, `backup`, `health {reachable, readable}`, `extraction_truncated`, `error` (`null` or `{code, detail}`). Field meanings: `database_reporting` FACT_SHEET. **Merge per role:** a read role replaces its row; a failed role keeps its previous row as `historical` with the new error (conformity UNKNOWN without `observed_at` or when binding or file identity changed); a role the result does not name is kept historical (UNKNOWN on a changed binding). Subject conformity: any DRIFT → DRIFT, all CONFORMS → CONFORMS, else UNKNOWN. NOT_APPLICABLE clears them. |
| `error` | `null` or `{origin: "OBSERVER", code: COLLECTION_FAILED\|COLLECTION_TIMED_OUT\|ATTEMPT_INTERRUPTED\|MUTATION_DURING_COLLECTION\|MUTATION_IN_PROGRESS\|RESULT_REJECTED\|LAUNCHER_CHANGED\|NOT_REPORTED, detail, at}`; the fixed `origin` keeps it apart from collector facts. |

`NOT_APPLICABLE` is the collector's qualified statement that the guard does not apply there: no
facts, `conformity` and `freshness` UNKNOWN, `last_success_at` set. Readers check
`applicability` before reading verdicts.

### Batch API (`Store`)

- `begin(selection)` refuses while paused, while an attempt is RUNNING, for an empty selection or
  identity, a repeated subject or a known subject on another host; then commits, before any work,
  a generation with the attempt RUNNING (selected subjects `RUNNING`, new ones without facts).
- `complete(outcomes)` needs exactly one outcome per selected subject: `Observed` (qualified
  facts), `NotApplicable` or `Unobserved(ObserverError)`; otherwise nothing is committed and the
  attempt stays RUNNING. Qualified: at least one fact; values and references non-empty; the
  slot's source kind; `as_of` not after the commit time; `CONFORMS`/`DRIFT` only with both
  `installed` and `declared`. Database rows additionally: no Dependency facts, ≥ 1 row, unique
  roles, no historical row, an error row without `observed_at` and UNKNOWN, no NOT_DECLARED.
- One commit publishes one full generation. `Observed` replaces facts, sets `last_success_at`,
  clears the error. `Unobserved` keeps previous facts as `historical` (STALE, or UNKNOWN without
  facts), `conformity` UNKNOWN, `activity` FAILED, sets the error, never a last success.
  Unselected subjects are copied; only their freshness is re-evaluated. Outcome SUCCEEDED, PARTIAL
  or FAILED.
- `mark(marks)` records subjects dirty and QUEUED with a stale reason (once: a subject already
  dirty and QUEUED/RUNNING is not rewritten, so a burst persists once). `mark_unobservable`
  records the mutation timeout. `recheck_sources` marks `SOURCE_CHANGED_AT_START` exactly the
  subjects whose stored `source_identity` differs. These commit only on change and never pause.
- `schedule_entry` / `set_schedule_entry` and their `database_` twins read (default cadence `No`)
  and commit the schedule files the same atomic way.

### Freshness

| Source kind | Expiry (`FreshnessPolicy::RULED`) |
|---|---|
| `LOCAL_INSPECTION`, `DECLARATION` | none: STALE only on a change hint, a coverage gap or a changed source at start (all set `dirty`) |
| `UPSTREAM_REGISTRY` | 8 days |

A subject is UNKNOWN without facts; STALE when dirty, historical or its `latest` expired; FRESH
otherwise. The host subject is judged by its rows' facts. A database subject is judged by its
rows: UNKNOWN when none was ever observed; STALE when dirty or a row is historical or not FRESH;
no time expiry. Evaluated at each commit as of `committed_at`. Freshness never changes
conformity: an expired `latest` is STALE, never DRIFT.

### `schedule.json` / `schedule_database.json`

`entries[]` sorted by (guard_id, physical_environment_id), each pair once:
`{guard_id, physical_environment_id, cadence: No|Daily|Weekly|Monthly, last_due, last_run,
catchup}`. A missing pair is cadence `No`. `physical_environment_id` is `production`, `lane_1` or
`lane_2`; the subject is `{guard: guard_id, physical_id: physical_environment_id}`. The schedule
advances `last_due`; a completed batch sets `last_run`.

### Commit, single writer and the Windows guarantee

- **Commit:** write the temp file in the same directory, flush (`File::sync_all` →
  `FlushFileBuffers`), close, then `MoveFileExW(MOVEFILE_REPLACE_EXISTING |
  MOVEFILE_WRITE_THROUGH)`. A replace refused with `ERROR_ACCESS_DENIED` or
  `ERROR_SHARING_VIOLATION` (a reader without delete sharing) is retried 20 times, 25 ms apart.
  The in-memory projection changes only after the replace returned; any failure removes the temp
  file and leaves file and projection unchanged.
- **Atomicity (tested on Windows/NTFS):** a reader, or the next start after a killed process,
  sees the old or the new document whole, never a mix or a truncated file.
- **Power-loss limit:** this is not power-loss durability; NTFS does not promise which of the two
  survives a power cut, and no test covers one.
- **Single writer:** named mutex `Global\epoptis-observer-state-<FNV-1a 64 of the canonical,
  lowercased state_dir>`, created when the store opens, held for the process's life. A second
  writer finds it existing (or, created by another account, cannot open it) and exits 3. The
  kernel releases it however the process ends: no lock file, no stale lock. Spellings that
  canonicalize to the same directory share the lock.

### Start recovery

Runs first in `run` (and `rebuild-state` for leftovers), with the lock held:

1. Remove leftover `.current.json.*.tmp`, `.schedule.json.*.tmp`, `.schedule_database.json.*.tmp`.
2. No `current.json`: empty generation 0. No `schedule.json`: empty schedule.
3. A valid file of a readable schema and this instance: loaded; a durable pause in it stays.
4. Its attempt is RUNNING: first a new generation is committed with the attempt INTERRUPTED, its
   RUNNING subjects FAILED `ATTEMPT_INTERRUPTED` (facts kept historical) and `recovery`
   AUTO_PAUSED `INTERRUPTED_ATTEMPT`. Durable: every later start stays paused.
5. Not JSON, typed parse failure, structural check failure (unsorted/repeated subjects, coverage or
   source kind inconsistent with facts, attempt scope not among subjects, pause inconsistent) →
   `CORRUPT_STATE`; another `schema_version` → `UNKNOWN_SCHEMA`; another `instance` →
   `FOREIGN_INSTANCE`. These pauses are in memory only; the file is left byte for byte (same for
   `schedule.json`).

A paused store refuses every commit. Only `rebuild-state` (or a control `request_scan` with
`mode recovery`, the same transition in-process) clears a pause. Subject and coverage problems
never pause; a failed commit moves nothing and does not pause.

Proof: `state::tests::a_writer_killed_at_any_commit_step_recovers_to_one_coherent_generation`
kills a real writer at each commit step (`fault::point`): before RUNNING is persisted → old
generation, unpaused; after it, or between temp write and replace → INTERRUPTED and AUTO_PAUSED
(temp removed); after the replace → completed generation, unpaused. The lock is always free
afterwards and a second start changes nothing.

## Change triggers

### Watch table

For every non-null configured root the ChangeSource watches the directory of each row,
non-recursively, plus production root's parent (for the `current` pointer entry). Rows come from
the Reporter manifest's worlds; no package knowledge. `<package>` is the root's package directory
from its validated layout (`change/layout.rs`): `os_organism` without `release.json`; a release
manifest v2 names its `package` (`os_organism` or the legacy `Gepetto`, listed in
`release.files.sha256`); a v1 manifest is `Gepetto`. A root whose layout does not validate gets no
`<package>` rows.

| World (subject `guard`) | Directory | Defining files |
|---|---|---|
| `uv-world-root` | `<root>` | `pyproject.toml`, `uv.lock`, `.python-version`, `release.json` |
| `uv-world-root` | `<root>\.venv` | `pyvenv.cfg` |
| `uv-world-device-agents` | `<package>\EC\device_agents` (+ `\.venv`) | `pyproject.toml`, `uv.lock`, `.python-version` (`.venv`: `pyvenv.cfg`) |
| `uv-world-assessment` | `<package>\E3\assessment` (+ `\.venv`) | same |
| `cargo-world-observer` | `<package>\Epoptis\observer` | `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` |
| `cargo-world-seed` | `<root>\tools\rust\seed` | same |
| `caddy` (root-scoped tool) | `<package>\EC\caddy\runtime` | `caddy.exe` |
| `tunnel-client` (production only) | `<tools_root>\OpenAITunnelclient` | `tunnel-client.exe` |
| (pointer, production only) | the production root's parent | the root's own entry (`current`) |

A scope is one world in one root; its subject is `{guard: <world>, physical_id:
production|lane_1|lane_2}`. Scope identity: one FNV-1a 64 over every defining file's length and
content (or `absent`), read-only; files above 1 MiB (binaries) by length and last-write time.

### Database scope

`ChangeSource::watch_database`: the own store files as the last committed database result names
them (`database_rows[].path`), set at start and after every completed database batch; the Observer
opens no database. Their directories are watched non-recursively; only an event naming a store
file itself counts (never `-wal`, `-shm` or other names). After the quiet window the identity is
compared: the own root's directory identity (a production `current` pointer resolving to another
release is a generation switch) and per file `absent` or `file:<volume>:<file index>` (a handle
without read/write access; no content, no hash). A create, delete, replace or rename away is one
coalesced hint for `database@<own>` (dirty/STALE `CHANGE_HINT`, one queued refresh); an ordinary
write to `.db`/`-wal`/`-shm` keeps the identity and queues nothing. A lost directory loses
coverage once (`COVERAGE_LOST`), then is settled absent or rebound; no retry loop. A new store set
retires the old directories without a hint.

### Hints, churn and coverage

- **Hint:** an event naming a defining file starts or extends the scope's quiet window; when it
  has passed (or the maximum delay since the first event), the identity is recomputed and only a
  change is a hint. Overwrite, rename-replace and delete+recreate are hints; a burst coalesces to
  one; identical bytes rewritten are none.
- **Churn is not a change:** only the table's directories are watched, non-recursively, so
  bytecode, `__pycache__`, `.pytest_cache`, tool caches and site-packages are never seen; events
  for other files are dropped; reads produce no event.
- **Coverage lost:** a watcher error; an overflow (notify Rescan, 64 KiB kernel buffer); a watched
  directory removed, moved, replaced or recreated (file index differs, or the parent's watch named
  it); the production pointer changing (all production scopes). The subject becomes dirty/STALE
  `COVERAGE_LOST` (no lossless claim); the directory is rebound at once when it exists, and when
  every directory of the scope is bound again (or confirmed absent) the identity is re-read and
  coverage restored.
- **Absent directories** are retried every verify interval; one that appears is compared like a
  hint.

| Timing (`change::Timing::DEFAULT`) | Value |
|---|---|
| quiet window per scope / max delay after first event / verify interval | 2 s / 30 s / 30 s |

### Coordinator

- **Queue:** keyed by subject (an environment alias resolves to the known subject, so a subject is
  queued once). A hint or coverage gap first records dirty/STALE (once), then queues, due a quiet
  window after the last hint and at the latest a max delay after the first. Manual and scheduled
  requests are due at once.
- **One batch per instance**, only when none is active. `batch_for` expands the first due subject
  to its whole target (worlds, tools, host subject), so every trigger of a target queues ONE batch.
  At shutdown an active batch is ended and its subjects recorded `ATTEMPT_INTERRUPTED`.
- **Mutation awareness** (`FsMutationProbe`, a heuristic, not universal detection): before a batch
  and on its result, two scope identities 1 s apart must agree, and neither the scope's venv
  directories, their `Lib\site-packages`, nor the launcher's `.venv`/`site-packages` may have been
  written within 10 s; the identity after must equal the one before. An installer writing elsewhere
  or pausing longer is not seen. Otherwise the subject is `WAITING_FOR_MUTATION` (in memory;
  persisted QUEUED, or FAILED `MUTATION_DURING_COLLECTION` when its facts were discarded), retried
  with backoff; past the wait limit recorded STALE/UNKNOWN `MUTATION_TIMEOUT`. Others continue.

| Timing (`CoordinatorTiming::DEFAULT`) | Value |
|---|---|
| quiet window / max delay | 5 s / 60 s |
| backoff | 5 s, doubled per retry, ≤ 60 s |
| wait limit | 10 min |
| probe settle / recent-write window | 1 s / 10 s |

### Start recheck

After start recovery, only when unpaused: every subject with a stored `source_identity` is
compared with its files; a changed one becomes dirty, STALE and queued `SOURCE_CHANGED_AT_START`;
unchanged ones are not written.

### Terminal lines

Timestamped: `hint`, `coverage` (lost, watched again), `wait` (with evidence and retry delay;
expired), `queue` (queued, BUSY, batch started/completed, store refusal), `schedule`, `collect`
(*Collector*), `control  <action_id> <action>: <outcome>[ <reason>]` for every control request but
`status` (e.g. `control  d2 request_scan: BUSY BATCH_ACTIVE`). At most one line per kind and
subject every 10 s; suppressed lines are counted on the next.

### Operating rule: gate batches

A lane's `state_dir` lies under `os_organism/var/data`, one of the `os_organism/**/data`
directories the DevInfra session state bracket snapshots before and after every T1–T3 batch
(`os_devinfra/quality/execution.py`: `state_data_directories`, `state_snapshot`,
`block_on_state_drift`). Any Observer write during a batch (commit, start recovery, a temp file
appearing or vanishing, `rebuild-state`) makes it `EXECUTION_ERROR` → BLOCKED. A running Observer
writes on a hint, coverage gap, due schedule or recheck change and when a collection begins and
completes (initial collections at start included); an ordinary test run in an observed root
causes none of these. Its scratch directory is outside the lane. Therefore: **do not start or
rebuild a lane's Observer during a gate batch of that lane, and stop it before a batch that changes
a defining file (`uv sync`, a lock or toolchain edit) or runs across a scheduled time.** Nothing in
the gate enforces this.

## Schedule

Per (guard, environment) entry, checked every loop step; `Development` is no scope.

| Cadence | Slots (local time) |
|---|---|
| `No` | none (hints still queue) |
| `Daily` | every day 03:00 |
| `Weekly` | every Sunday 03:00 |
| `Monthly` | day 1 of every month 03:00 |

- Due when the latest slot at or before now is later than `last_due`. Only that slot counts:
  after downtime over several slots at most ONE missed run is caught up, and only with `catchup`
  set (else the slot is recorded as passed). A slot noticed within 120 s is a regular run.
  `last_due` is persisted in one commit per check per file.
- Scopes due in one check are queued together and share a batch per target; a subject due twice
  is queued once.
- **Database entries** come from `schedule_database.json` through the same `schedule::due`; a
  due `(database, <own>)` queues `database@<own>` (`SCHEDULED`); its `last_run` is recorded when
  that batch completes. A due entry whose subject is already in the active batch is advanced, not
  queued again (that batch serves the slot). Only `(database, <own environment>)` is ever due
  (`Runner::database_schedulable`); any other entry there, and any `database` entry in
  `schedule.json` (`Runner::schedulable`), is never due, never advanced, migrated or deleted, and
  is reported (start fact `schedule <file> holds database@<env>: never due …`,
  `/schedule` `database_schedule.findings`).
- The clock is injected; the binary's `SystemLocalClock` applies the time-zone bias in force now
  (`FileTimeToLocalFileTime`), so a slot across a DST change is off by that hour until the change
  has happened.

## Collector (Reporter bridge)

| Step | Behaviour |
|---|---|
| Unit | One target per batch: its five worlds, its root-scoped tools (`caddy`; `tunnel-client` for production) and `host@host`. |
| Triggers | A hint, coverage loss/recovery, a due schedule or a manual request of any subject queues its target once. At start, every target none of whose Dependency subjects was ever collected is queued once (a `database` subject never counts); they run one after another. Nothing else collects. |
| Invocation | Direct, no PowerShell, doing what `Invoke-DependencyReport.ps1` does. From `launcher_root`: `.venv` absent → precondition 64; `.venv\Scripts\python.exe` absent → 65; `python -c "import os_organism.Epoptis.dependency_reporting.report"` (own kill-on-close job, ≤ 120 s) failing → 66 with the last stderr line. Each is `COLLECTION_FAILED` for every subject of the target, never a pause. Then `<launcher_root>\.venv\Scripts\python.exe -m os_organism.Epoptis.dependency_reporting.report --repo-root <target> --reports-dir <scratch_dir>\attempt-<ms>\reports --cache-dir <scratch_dir>\cache` (production adds `--tools-root <tools_root> --instance-root <instance_root>`); cwd `launcher_root`; stdout/stderr into the attempt folder. |
| Envelope | The Observer's environment minus `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `VIRTUAL_ENV`, `UV_PROJECT`, `UV_PROJECT_ENVIRONMENT`, `PYTHONDONTWRITEBYTECODE` (removed, never set empty; case-insensitive), plus `PYTHONDONTWRITEBYTECODE=1`. Bound to the script: `collector::tests::the_direct_start_matches_the_launcher_script` fails when the script's interpreter path, module, removed list or set variable differ from `collector::launcher`. |
| Containment | Preflight and run are created suspended inside a Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`PROC_THREAD_ATTRIBUTE_JOB_LIST`: the child never exists outside the job, so an Observer killed at any instant of the spawn leaves no child), membership verified (else ended, start fails), then resumed. Only a creation refused for the job list (`ERROR_ACCESS_DENIED`, e.g. an App Execution Alias) falls back to create-suspended + assign (an Observer killed in that window leaves a suspended child); the `.venv` interpreter never needs it. The child inherits only its three standard handles, runs in its own process group on the Observer's console. Deadline (15 min), shutdown and the Observer's death end the job. Descendants a packaged (MSIX) program starts outside its package escape every job: the collector tracks all descendants (parent chain each poll) and ends the tracked ones at deadline and shutdown; an Observer killed outright ends only job members. |
| Identity | Before and after: FNV-1a 64 over `.venv\pyvenv.cfg`, `.venv\Scripts\python.exe`, the reporter directory's `*.py`/`*.yaml`/`*.ps1`, and the `RECORD` of `packaging` and `PyYAML`. Different → `LAUNCHER_CHANGED` for the target. |
| Validation | Exit 0; `latest.json` parses against closed types (unknown keys refused, every mapped vocabulary a closed enum); `run.status` `SUCCESS`; `run.observed_roots.%OS_ORGANISM_OS_ROOT%.path` = the target; `row_count` = rows; `generated_at` inside the run window. Failure → `RESULT_REJECTED`; non-zero exit → `COLLECTION_FAILED` (exit code, first stderr line); deadline → `COLLECTION_TIMED_OUT`; for every subject of the target, never a pause. |
| Mapping | World subject: all three world checks `conforms` → CONFORMS, any `violates` → DRIFT, else UNKNOWN; packages (`direct_declarations`) or crates as rows. Cargo `not-applicable` → NOT_APPLICABLE. A subject not reported → `NOT_REPORTED`. |
| Row states | Follow the declared comparison only (`observation_status` and the upstream side never decide; an unavailable upstream leaves `latest` `null`). Tool: probe error or `manager-failed` → UNKNOWN; else `conforms`→CONFORMS, `violates`→DRIFT, `no-declaration`→NOT_DECLARED (never a deviation), `unknown`→UNKNOWN. Host row: UNKNOWN when installed is not established, else OBSERVED; `per_root[].state` as a tool. Package: not expected installed → NOT_APPLICABLE; no `installed_version` → UNKNOWN; else OBSERVED. Crate: `not-applicable` → NOT_APPLICABLE; locked → OBSERVED; else UNKNOWN. |
| Host | `host@host` holds every host-global row once (no world, no watch-table tool, not under the target root, no unexpanded token): installed/latest from the latest run, declared verdict per root in `per_root`. Conformity: any DRIFT, else any UNKNOWN, else any CONFORMS, else NOT_DECLARED. |
| Delivery | An evaluated result is handed to the Coordinator on the **next** poll, not the one that saw the exit: the Coordinator commits with the time its tick began, and a row's `as_of` is its `observed_at`, so delivery on the evaluating poll could post-date the commit time and be refused whole. A stop in between drops the held result (`ATTEMPT_INTERRUPTED`). |
| After commit | Subjects FRESH, dirty cleared, source identity stored; every attempt folder but the last removed; the cache stays (the Reporter's 24 h floor). |
| Terminal | `collect  <target> started: reporter pid <n>, <attempt>`; `collect  <target> collected\|failed (<code>)\|ended at the deadline\|ended by shutdown in <s> s: exit <c>, <n> processes, cpu <s> s (peak <x> cores), peak memory <m> MiB` (`peak` = highest mean core use over a 2 s window); `collect  tree: <d> descendant(s), <o> outside the job; …`. |

### Database collector

`collector::database`. The Coordinator holds one collector, `Dispatch`: one queue, one active
batch for both kinds. A batch whose first due key (order `caddy@…` < `cargo-…@…` < `database@…` <
`host@host` < `uv-world-…@…`) is a `database` key is that key alone; every other batch is the
Reporter's without any `database` key.

| Step | Behaviour |
|---|---|
| Subject | `database@<own>` (`control::own_environment`); no own environment → no database collector (`database none: …`). |
| Triggers | **Every unpaused start**, collected before or not (`queue    database@<own> start collection queued …` / `… was never collected: initial collection queued`); the earlier result stays published until the new one commits. Also: recovery (`Runner::queue_initial_collections`), `request_scan` with guard `database`, a due `(database, <own>)` schedule entry, a database-scope hint. All coalesce in the one queue. |
| Invocation | As the Reporter's preconditions (64/65/66 with `import os_organism.Epoptis.database_reporting`), then `<launcher_root>\.venv\Scripts\python.exe -m os_organism.Epoptis.database_reporting --environment <own> --machine-config <the Observer's own machine file, absolute> --output-dir <scratch_dir>\db-attempt-<ms>\out`; same containment and tracking; old `db-attempt-*` folders removed after a commit. |
| Binding | The Reporter envelope **minus every ambient `GEPETTO_*` and `OS_ORGANISM_*` variable** (`STRIPPED_PREFIXES`), plus `OS_ORGANISM_ROOT=<own root>\os_organism` and `OS_ORGANISM_INSTANCE_DIR` = production's `production_context.instance_root`, a lane's `<root>\os_organism\config`. Nothing ambient can choose another bundle or state root. |
| Own root | Resolved at launch (links followed, `\\?\` stripped) and checked against the root the collector reports. Production's `current` is resolved again at evaluation; another directory → `RESULT_REJECTED` "the production root switched during the run". A development root bound through a link → not started, `COLLECTION_FAILED`. |
| Deadline | 120 s (`database::DEADLINE`; a real lane run takes ~1 s), so a hung collector cannot hold the single queue for the Reporter's 15 min. Then the tree is ended, `COLLECTION_TIMED_OUT`. |
| Result | `database-result.json`, read for every exit: > 256 KiB → `RESULT_REJECTED` unread; `report::database::parse` (below); exit must match status (0 EVALUATED, 3 REFUSED, 4 FAILED) else `RESULT_REJECTED`; no document: exit 0/3/4 → `RESULT_REJECTED`, other → `COLLECTION_FAILED`. **Identity:** FNV-1a 64 over `.venv\pyvenv.cfg`, the interpreter and every `*.py` directly in `os_organism\Epoptis\database_reporting` and `os_organism\persistence`, before and after → `LAUNCHER_CHANGED`. Delivered on the next poll (as the Reporter's), published through the one Store (per-role merge). |
| Stop / Terminal | Shutdown ends the tree, subject `ATTEMPT_INTERRUPTED`. `collect  database@<own> started: database collector pid <n>, <attempt>` / `… collected\|failed (<code>)\|…`. |

### Database Guard result

`report::database::parse(bytes, expected)`: refuses > `MAX_RESULT_BYTES` (256 KiB) before
parsing; closed types (unknown keys refused, every vocabulary an enum). Checks: `schema`
`gepetto.database-guard.result` v1, `guard` `database`, the expected `environment_id`;
`started_at` ≤ `finished_at`, both inside the attempt window; `stores_truncated` 0; status
consistency (EVALUATED: binding and stores, no problem; REFUSED/FAILED: its own problem, no
stores); binding environment and `source_root` = the root resolved at launch; unique roles; each
`observed_at` inside the run; presence UNKNOWN only with an error. Any failure rejects the whole
document. Mapping: REFUSED → `Unobserved COLLECTION_FAILED` "binding refused: <code>: <detail>";
FAILED → "collector failed: …"; EVALUATED → `Observed`, one row per store (an error store:
`observed_at` `null`, UNKNOWN). The document itself: `database_reporting` FACT_SHEET, *Result
contract*.

## Read listener

**Port contract.** Observer port = Os (Caddy) port + `OS_PORT_OFFSET` (820,
`src/port_contract.rs`): production 8080 → 8900, lane-1 18080 → 18900, lane-2 28080 → 28900. The
one browser origin served is the paired Os page `http://127.0.0.1:<port − 820>`; no configuration
key for either; the Os page derives the Observer port the same way.

**Serving.** `run` binds `127.0.0.1:<port>` only (before any start fact) and serves on its own
thread with its own current-thread runtime (axum, hyper HTTP/1.1). Every request is answered from
the last published snapshot (the store's committed projection plus coordinator activity and watch
counts, published at start, after every step and after shutdown). A request never touches the
store, coordinator, collector or an observed root, and never blocks the run loop.

**Rules**, in this order (`serve::answer`); refusal bodies are `{"error": <code>, "detail": …}`:

| # | Rule | Refusal |
|---|---|---|
| 1 | `Host`: exactly one header, exactly `127.0.0.1:<port>` (DNS-rebinding defence; `localhost:<port>` refused) | 421 `host` |
| 2 | `Origin`, when present: one header, exactly the paired origin (`http://localhost:<os port>` refused). No `Origin` (non-browser) passes. Origin, Host and `X-Client-Id` are not authentication. | 403 `origin`, no `Access-Control-*` |
| 3 | Declared `Content-Length` > 4096; bodies are never read | 413 |
| 4 | Path exactly `/health`, `/current`, `/batch`, `/schedule` or `/databases` | 404 |
| 5 | OPTIONS from the paired origin = preflight: `Access-Control-Request-Method: GET`, request headers within `content-type`, `x-client-id`, `x-epoptis-nonce` → 204 with `Access-Control-Allow-Origin: <paired>`, `-Allow-Methods: GET, OPTIONS`, `-Allow-Headers: content-type, x-client-id, x-epoptis-nonce`, `-Max-Age: 600`, `Vary: Origin, Access-Control-Request-Method, Access-Control-Request-Headers`. OPTIONS without `Origin` → 204 `Allow: GET, OPTIONS`. | 403 `preflight` |
| 6 | Method GET (or OPTIONS above) | 405 `Allow: GET, OPTIONS` |
| 7 | Query: `_` (cache buster) everywhere; `guard`, `physical_id` on `/current` and `/schedule`; each once; values ≤ 128 of `A-Z a-z 0-9 - _ . @`; no percent-encoding | 400 `query` |
| 8 | `/health`: `X-Epoptis-Nonce`, when sent, once, 1..=64 of `A-Z a-z 0-9 - _` | 400 `nonce` |

Every response: `Content-Type: application/json` (except 204), `Cache-Control: no-store`,
`Vary: Origin`, `X-Content-Type-Options: nosniff`; `Access-Control-Allow-Origin: <paired>` only to
the paired origin; never a wildcard or `Access-Control-Allow-Credentials`.

**Routes** (GET, 200):

| Route | Body |
|---|---|
| `/health` | `service` (`epoptis-observer`), `version`, `instance`, `start_id` (`<start ms>-<pid>`), `started_at`, `origin`, `control` (pipe name), `roots` (configured environments, order production, lane_1, lane_2), `nonce` (echo or `null`), `readiness` (`READY`\|`PAUSED`\|`NOT_LOADED`), `recovery` (`NORMAL`\|`AUTO_PAUSED`\|`null`), `pause` (`{reason, detail}` or `null`), `watch` `{scopes, roots, watched, absent, lost, uncovered}`, `collector` `{active, queued, waiting}`, `last_collection_at`, `generation`, `schema_version` (5, the written schema), `published_at` |
| `/current` | `{instance, pause, current, published_at}`: the committed `current.json` (its `schema_version` as loaded: 3/4 until the first commit after an upgrade), `subjects` filtered by `guard`/`physical_id`; `null` when not loaded. Holds only this instance's own subjects. |
| `/batch` | `{instance, generation, active, queued: [{guard, physical_id, trigger}], waiting: [{guard, physical_id}], last_attempt, published_at}` |
| `/schedule` | `{instance, entries, database_schedule, published_at}`: one entry per configured (world, environment) pair plus the own `database` entry (from `schedule_database.json`), defaults included (`No`, `last_due`/`last_run` `null`, `catchup` false), sorted, filterable: `{guard_id, physical_environment_id, cadence, last_due, last_run, catchup, next_due}` (`next_due` the first slot after `published_at`, `null` for `No`); `database_schedule` `{state: ABSENT\|LOADED\|UNLOADABLE, findings[]}`; `entries` `null` while `schedule.json` is not loaded. No entry for the host subject. |
| `/databases` | *Relay of database observations* |

**Limits.** ≤ 16 connections at once (more wait in the backlog); a connection without progress for
10 s is closed; declared bodies ≤ 4096 bytes; nonce ≤ 64, query values ≤ 128; preflight max-age
600 s; head size hyper's default. Shutdown gives open connections ≤ 2 s.

## Relay of database observations

**Purpose.** The Database Guard shows every configured environment while acquisition stays
instance-local: no Observer opens a database or a state file of another instance. Each Observer
asks every other instance of the machine file for that instance's **own** published database
observation, server side, read-only, and keeps what it admits **in memory only**. This read
crosses the production boundary, in both directions, for these observations only.

**Peers** (`Config::peers`): every other declared instance, in key order, with its `port` and its
environment (the configured root equal to its `launcher_root`). No other source. An instance
without an environment is not asked (start fact `not asked (no environment)`). Per environment
the first peer in key order is relayed; the own environment never.

**Request** (`relay::fetch`): one `GET /current?guard=database` on `127.0.0.1:<peer port>` with
`Host: 127.0.0.1:<port>`, `Connection: close` and **no `Origin`** (admitted by rule 2 as a
non-browser request). The peer answers from its snapshot, triggering nothing there. Plain HTTP/1.1
on `std::net::TcpStream`; only a `200` with `Content-Type: application/json` and one
`Content-Length` is read; redirects are never followed; transfer encodings, other statuses, short
bodies and non-HTTP answers are rejected.

| Bound (`src/relay.rs`) | Value | Why |
|---|---|---|
| `PEER_TIMEOUT` | 2 s | Whole exchange; a peer answers from memory in ms. |
| `PEER_CONNECT_TIMEOUT` | 500 ms | Within the timeout; a closed loopback port refuses at once. |
| `PEER_MAX_BYTES` | 512 KiB | Head + body; the result is ≤ 256 KiB at its producer, a real subject ~5.5 KiB. |
| `PEER_INTERVAL` | 15 s | Start to start, per peer; a change shows within three 5 s page reads. |
| `STOP_SLICE` | 100 ms | Stop check while waiting or reading. |

**Admission** (`relay::admit`), all required: exactly the `/current` keys `current`, `instance`,
`pause`, `published_at`; the answer's and the document's `instance` equal the configured peer
(loopback is not identity); `current` parses as this build's closed `Current` with a readable
schema (3, 4, 5); only `database` subjects, at most one, `physical_id` = the peer's environment;
every row's binding names that environment; times consistent (`committed_at` present, no
`last_success_at` or row `observed_at` after it). Schema 3/4 without database rows = verified
older Observer (`NOT_SUPPORTED`); with rows refused. Everything else is `NOT_VERIFIABLE` with the
reason, and a held observation of that peer is dropped.

**States** (`/databases`, one per environment, order production, lane_1, lane_2):

| State | When | `subject` | `conformity` |
|---|---|---|---|
| `OBSERVED` | own or admitted peer database subject with `last_success_at` | the subject | the subject's |
| `NOT_CURRENT` | a peer that answered before no longer answers (reason `no answer since <received_at>: …`) | the last admitted one | `null` |
| `UNREACHABLE` | a peer that has not answered since this Observer started (`not asked yet` before the first request) | `null` | `null` |
| `PAUSED` | the source's store is paused | its frozen facts, if any | `null` |
| `NOT_SUPPORTED` | verified schema-3/4 Observer without Database Guard | `null` | `null` |
| `NOT_OBSERVED_YET` | no database subject yet, never collected, or state not loaded | `null` | `null` |
| `OBSERVATION_FAILED` | a subject without facts whose collection failed | `null` | `null` |
| `NOT_VERIFIABLE` | not the configured peer's own observation (with `reason`) | `null` | `null` |
| `NOT_CONFIGURED` | no root for the environment, or no instance observes it | `null` | `null` |

**Served shape** (`GET /databases`, query `_` only): `{instance, environments[], published_at}`;
each entry `{environment, source: own|peer|null, instance, state, reason, conformity,
schema_version, generation, committed_at, received_at, checked_at, subject}` (`received_at`: when
the admitted answer arrived; `checked_at`: the last request's end; `subject` as the source
committed it, rows keep their `observed_at`). Example:

```json
{"environment": "lane_2", "source": "peer", "instance": "lane-2", "state": "OBSERVED",
 "reason": null, "conformity": "CONFORMS", "schema_version": 5, "generation": 131,
 "committed_at": "2026-12-01T10:02:11.418Z", "received_at": "2026-12-01T10:02:20.007Z",
 "checked_at": "2026-12-01T10:02:20.007Z", "subject": {"physical_id": "lane_2", "guard": "database", "…": "…"}}
```

**Memory only, no recursion.** The board (`relay::Board`) is never written to any file; relayed
observations appear only on `/databases`, never in `/current`, so a peer reading this Observer gets
only its own subject. **Isolation:** one thread per peer (`epoptis-relay-<instance>`), writing its
record under a short lock without I/O; nothing local waits on it; a bad peer costs only its own
thread ≤ `PEER_TIMEOUT` per interval. A stop ends every thread within one `STOP_SLICE` (a connect
within `PEER_CONNECT_TIMEOUT`); `relay    stopped` precedes the listener's close. Scan, schedule
and recovery of another environment stay `REFUSED FOREIGN_SCOPE` (*Control*, guard selector).

## Orderly stop

A running instance creates the manual-reset event `Local\epoptis-observer-stop-<hash>` right after
taking its state lock (`<hash>`: the lock's FNV-1a 64 of the canonical, lowercased `state_dir`, so
the name is bound to one instance; `Local\` keeps it in the logon session). An existing event (a
`stop` still holding a handle) is reset at creation. The loop checks it every 200 ms and, when set,
runs the same orderly shutdown as Ctrl+C (shutdown line names `stop`).

`stop` only opens the event (`OpenEventW(EVENT_MODIFY_STATE)`): none means not running (exit 4,
nothing left behind). After `SetEvent` it polls every 100 ms until the instance's mutex is gone
(exit 0), else exit 5 after 30 s. It ends no process itself. A technical mechanism, not
authentication; MainHost stays the lifecycle owner.

## Control

The control intake: typed requests over a per-instance named pipe, never over the read listener.

**Pipe.** After taking its state lock the instance creates
`\\.\pipe\epoptis-observer-control-<hash>` (same `<hash>` as the stop event) with
`FILE_FLAG_FIRST_PIPE_INSTANCE` (a held name refuses the start), `PIPE_REJECT_REMOTE_CLIENTS` and
an explicit DACL: the process token's user and SYSTEM, each `FILE_GENERIC_READ |
FILE_GENERIC_WRITE`, nobody else. Own thread; closed in the orderly shutdown. Start facts and
`/health` (`control`) name it. **Accepted residual:** any process of the same Windows user can open
the pipe and send requests; there is no secret and no caller identification.

**Framing and limits.**
- One request per connection: one UTF-8 JSON object terminated by `\n`, ≤ 4096 bytes, within 2 s;
  one answer object + `\n`; close.
- ≤ 4 connections handled at once, ≤ 4 requests waiting for the run loop; beyond →
  `REFUSED OVERLOADED`. A connection waits ≤ 10 s for the answer (`NO_ANSWER`).
- Parsed and checked on the pipe thread, applied in the run loop (`Runner::apply_control`),
  serialized with the coordinator. A scan only queues; collection runs on later steps.
- After the run loop ends every request is `REFUSED SHUTTING_DOWN`.

**Request** (closed: unknown field or value → `REFUSED` with a reason, no effect):

| Field | Values | Required |
|---|---|---|
| `action_id` | 1..=64 of `A-Z a-z 0-9 - _ . :` | always |
| `action` | `status` \| `request_scan` \| `configure_schedule` | always |
| `start_id` | the `start_id` of `/health` / `status` (≤ 64 printable ASCII); another → `WRONG_INSTANCE` | `request_scan`, `configure_schedule` (optional for `status`) |
| `scope` | `production` \| `lane_1` \| `lane_2` \| `development` (= `lane_1` + `lane_2`) \| `all` (every configured root, order production, lane_1, lane_2) | `request_scan`, `configure_schedule` |
| `mode` | `normal` \| `recovery` | `request_scan` |
| `cadence` | `No` \| `Daily` \| `Weekly` \| `Monthly` | `configure_schedule` |
| `guard` | `configure_schedule`: a watch-table world of every target of the scope, or `database`; `request_scan`: `dependency` or `database` (else `UNKNOWN_GUARD`) | optional |

A field the action does not take is `UNEXPECTED_FIELD`.

**Answer** `{action_id, start_id, instance, outcome, reason, detail, targets}`:
- `action_id` echoed (`null` when unreadable); `start_id`, `instance` this process's.
- `outcome`: `OK` \| `QUEUED` \| `BUSY` \| `SCHEDULED` \| `RECOVERED` \| `REFUSED`.
- `reason`: `null` or `MALFORMED` \| `UNKNOWN_FIELD` \| `MISSING_FIELD` \| `UNEXPECTED_FIELD` \|
  `INVALID_VALUE` \| `WRONG_INSTANCE` \| `NOT_CONFIGURED` \| `UNKNOWN_GUARD` \| `FOREIGN_SCOPE` \|
  `GUARD_NOT_ENABLED` \| `PAUSED` \| `NOT_PAUSED` \| `BATCH_ACTIVE` (with `BUSY`) \| `STORE_FAILED` \|
  `SHUTTING_DOWN` \| `OVERLOADED` \| `NO_ANSWER`.
- `detail`: a sentence or `null`.
- `targets` (target naming): `[{target}]` for `OK` (configured targets), `QUEUED` and `RECOVERED`;
  `[{target, next_due}]` for `SCHEDULED` (`next_due` `null` for `No`).

**Rules.**

| Action | Effect |
|---|---|
| `status` | `OK` with the configured targets; nothing changes. |
| `request_scan` `normal` | Every target of the scope must be configured (else `NOT_CONFIGURED`). Paused → `REFUSED PAUSED` (never clears a pause). Any batch active, queued or waiting → `BUSY BATCH_ACTIVE`, nothing queued. Else every target queued (`MANUAL`, one batch each) → `QUEUED`. |
| `request_scan` `recovery` | Only while paused (else `REFUSED NOT_PAUSED`). In-process, under the held lock, the `rebuild-state` transition (`Store::rebuild`), committed; then every configured target queued once → `RECOVERED`. The only request that clears a pause. |
| `configure_schedule` | Paused → `REFUSED PAUSED`. Else one commit for every (guard, target) key of the scope (the given guard, or every world of each target), CLI semantics (cadence, `last_due` = latest slot before now, `catchup` on, `last_run` kept) → `SCHEDULED`. |

**Guard selector.** Without `guard` (or `dependency` on a scan) every rule above is the Dependency
behaviour; `configure_schedule` without a guard, and `all`, mean the worlds only. `database` names
the one subject `database@<own>` (own environment from the configuration, never from a request). A
database request is checked in order: (1) no own environment → `REFUSED NOT_CONFIGURED`; (2) a scope
other than `all` or the own one → `REFUSED FOREIGN_SCOPE` (`all` maps to the own environment only);
(3) the kind's switch is `false` → `REFUSED GUARD_NOT_ENABLED`, nothing written. Switches, **both
`true`** in this build: `control::DATABASE_SCANS_ENABLED` (scan or recovery with guard `database`)
and `control::DATABASE_SCHEDULES_ENABLED` (`configure_schedule` / `set-schedule` with guard
`database`, and whether that entry is ever due). A database schedule request is refused
`STORE_FAILED` while `schedule_database.json` is unloadable (the detail names the repair). The
gate in front of the pipe (MK system policy, M² capability gate) decides `request_scan` /
`configure_schedule`; a guard value is no action kind.

**Repeated ids.** A repeated `action_id` within 600 s (≤ 256 remembered) returns the first answer
with no second effect — for every request that reached the run loop, BUSY and refusals included,
so a retry needs a new id. Requests refused on the pipe thread (parse, `WRONG_INSTANCE`) are not
remembered.

## Lane command

`os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1` builds, checks, probes, starts,
stops and rebuilds the state of the Observer of the root it lives in (three levels above it,
from `$PSScriptRoot`). Verbs: `build`, `check`, `probe`, `start`, `stop`, `rebuild-state`. It
needs PowerShell 7.1+ (`pwsh`; the lane key uses .NET 5 `SHA256.HashData`); older hosts get one
`[BLOCKED] Invoke-Observer.ps1 needs PowerShell 7.1 or later (pwsh); this is …` line, exit 2. It
sits in the Reporter package for bounded test routing: its tests are
`os_organism/Epoptis/dependency_reporting/tests/test_world_state.py` (`TestLaneCommand*`: the real
script with stand-in binary and `cargo`; nothing builds). The crate `observer/**` has no DevInfra
Family, so a change there plans GLOBAL.

**Machine file.** `-Config <machine-config>\observer.local.json` has no default. It is given by name
or positionally after the port; `''` equals not given: every verb but `build -ReleaseCommit` then
refuses, exit 2: `[BLOCKED] no machine file: name -Config <machine-config>\observer.local.json
(MainHost and the release tools take it from paths.machine_config_dir)`. In lane mode `-Config`
must lie in a directory named `machine-config` (else exit 2).

**Instance selection.** `check`, `probe`, `start`, `stop`, `rebuild-state` take exactly one of
`-Instance <id>` or a port (positional after the verb): the one `instances` entry with that
`port`; none or several → `port <n>: no instance in <file> has this port`-style refusal. MainHost
uses the port form (Os port + 820; it never reads the machine file) and passes
`<paths.machine_config_dir>\observer.local.json` (or `''`) as the third positional argument
(`os_organism/config/FACT_SHEET.md`, `paths.machine_config_dir`). The release fence's `probe` gets
the same file.

**Instance ownership.** `check`, `start`, `stop`, `rebuild-state` act only on an instance of the
script's own tree: the instance's `launcher_root` and the script's root must be the same directory
once both are resolved physically (`GetFinalPathNameByHandle`; production's `<ProdRoot>\current`
names the release it points at). Missing, invalid or unresolvable `launcher_root` refuses too. The
check reads only `-Config`, runs before the binary is touched: `[BLOCKED] instance <id> belongs to
<launcher_root>, not to this tree <code root>; nothing was changed`, exit 2. `build` is not
concerned; `probe` is exempt from this comparison alone (the fence asks the running tool's lane
command about the outgoing release's instance).

**Two modes**, decided by `release.json` at the root:

| | Lane (no `release.json`) | Release (`release.json`) |
|---|---|---|
| Binary and receipt | `<MachineLocal>\epoptis-observer\<lane key>\bin\` (`<lane key>` = first 12 hex of sha256(lowercase lane root)) | `<release>\os_organism\Epoptis\observer\bin\epoptis-observer.exe` + `epoptis-observer.receipt.json`, ordinary tree files listed in `release.files.sha256` |
| `build` | builds (below) | refused, exit 2: a sealed release never builds |
| other verbs | the receipt checks below | the same, plus receipt `commit` = `release.json` `commit`; a refusal says "materialize it again", never `run: build` |

- **`build`** (lane): from the crate directory, with `RUSTUP_AUTO_INSTALL=0`,
  `CARGO_NET_OFFLINE=true`, `RUSTC_WRAPPER` and `RUSTFLAGS` removed (not empty: cargo prefers an
  empty `RUSTFLAGS` to target flags), `CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS=-Clink-arg=/Brepro`,
  `cargo build --release --offline --frozen --target x86_64-pc-windows-msvc`; `CARGO_TARGET_DIR` =
  `<MachineLocal>\epoptis-observer\<lane key>\target\` (disposable, outside the repository and any
  temp directory). Two clean builds of one commit are byte-identical (crate paths relative;
  dependency paths under `CARGO_HOME` embedded). The caller's environment is restored. Only after
  cargo, the lock check and `--version` succeed is the pair promoted: written to `bin.staging\`,
  `bin\` → `bin.previous\`, `bin.staging\` → `bin\`, `bin.previous\` removed; a reader sees old,
  none or new, never a mix; any earlier failure keeps the old pair; a failed second move restores
  it. **Locked binary:** a `bin\` whose binary is still running cannot be moved, so the build
  fails and keeps it — stop the instance before rebuilding (LNK1104: *Commands*). Other verbs read only `bin\`.
  Receipt keys, exactly: `schema` (1), `crate`, `version` (`--version` output), `commit` (HEAD),
  `dirty` (any porcelain entry under `os_organism/Epoptis/observer`), `cargo_lock_sha256` (checked
  unchanged across the build), `binary_sha256` (re-checked after the move), `toolchain{rustc,cargo}`,
  `target`, `profile`, `lane_root`, `built_at` (UTC).
- **`build -ReleaseCommit <40 lowercase hex>`**: materialize step 6c runs it on the extracted
  release tree (`tools/release/README.md`). Same cargo arguments and environment, no git; refuses
  on a git checkout (`.git` at the root), a malformed commit, or with another verb. Places the
  binary and a schema-1 receipt in the tree (`commit` given, `dirty` false, `lane_root` the release
  directory); its target dir `<tree drive>\Temp\epoptis-observer\<12 hex of the tree root>` is
  removed when the build ends; reads no machine file.
- **`check`**: instance selection and the receipt checks of `start`, starts and builds nothing:
  `[OK] check: instance=<id> port=<n> binary verified`, exit 0, or the refusal, exit 2. MainHost
  runs it before opening the pane.
- **`start`** never builds. Refuses (exit 2) when the instance cannot be selected, binary or
  receipt is missing, the receipt is not JSON or its key set differs, `cargo_lock_sha256` differs
  from the crate's `Cargo.lock`, or the binary's sha256 differs from the receipt. Otherwise runs
  `epoptis-observer run --config <Config> --instance <id>` in the foreground and returns its exit
  code. Banner: `(end it with Ctrl+C here, or from another terminal: Invoke-Observer.ps1 stop
  -Instance <id>)`.
- **`stop`**: refuses as `start`, then `epoptis-observer stop …`, returning its code unchanged: 0
  stopped, 4 not running, 5 did not end within 30 s, 1 configuration or OS error. No retry, no
  kill, no fallback.
- **`rebuild-state`**: refuses as `start`, then `epoptis-observer rebuild-state …`, returning its
  code (3 while a live Observer holds the state directory). Stop the instance first, or use the
  control `request_scan --mode recovery` on a running one.
- **`probe`** — the release fence's absence proof; read-only (starts, builds, signals, writes
  nothing) in both modes. Same selection and refusals as `start` (exit 2, ownership excepted), then:

  | Exit | Answer | Evidence |
  |---|---|---|
  | 0 | running | the binary's `control --action status` answered over the instance's pipe (also an Observer without its listener), or no pipe but the stop event exists (starting or shutting down) |
  | 4 | not running | no control pipe and no stop event, or no state directory — the evidence on which `stop` reports "not running" |
  | 5 | cannot tell | no `state_dir` for the instance, `control` failed otherwise, or the event cannot be looked up |

  The event is opened for `SYNCHRONIZE` only, never set, under the Observer's own name rule
  (*Orderly stop*); one shared vector pins both (`src/stop.rs`, `test_world_state.py`).
- **Exit codes:** 0 success (`check`; `start`, `stop`, `rebuild-state` pass the Observer's own
  code), 1 build or tool failure, 2 refused (also PowerShell < 7.1), and `probe`'s 0/4/5.

Examples (from any directory):

```powershell
pwsh -NoProfile -File <LaneRoot>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -Config <machine-config>\observer.local.json
pwsh -NoProfile -File <LaneRoot>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 start -Instance lane-1 -Config <machine-config>\observer.local.json
pwsh -NoProfile -File <LaneRoot>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 stop <instance port> <machine-config>\observer.local.json
pwsh -NoProfile -File <LaneRoot>\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 rebuild-state -Instance lane-1 -Config <machine-config>\observer.local.json
```

## How versions are owned

| What | Owner | Change path |
|---|---|---|
| Direct crate versions | tokio 1.54.1, axum 0.8.9, tower 0.5.3, notify 9.0.0, windows-sys 0.61.2, sysinfo 0.40.4, serde 1.0.229, serde_json 1.0.154, arc-swap 1.9.5; dev: tempfile 3.27.0 (`Cargo.toml`). | A new version or crate is a Dependency Renewal delta that resolves, reviews, fetches and qualifies it; never an ad-hoc `cargo update`. |
| Resolved graph | `Cargo.lock`; every build runs `--locked` or `--frozen`, so a stale lock refuses. | Regenerated only with an approved version change. |
| Features | `Cargo.toml`, the smallest set per crate; default features off where they add unneeded code; `full` never used. | With the code that needs them. |
| Toolchain pin | `rust-toolchain.toml`, equal to `tools/rust/tool-pins.toml` `[toolchain]`, which `tools/Invoke-RustProvision.ps1` installs. | MX only, together with `tools/rust/tool-pins.toml`. |

Feature choices: tokio `rt, macros, net, time, sync, io-util, signal` (current-thread runtime;
child processes via `CreateProcessW`, files via std); axum `http1, tokio, json`; tower none;
notify none (the Windows `ReadDirectoryChangesWatcher` needs none; 9.0.0's defaults only add macOS
FSEvents); windows-sys `Win32_Foundation, Win32_System_Threading, Win32_System_JobObjects,
Win32_Storage_FileSystem, Win32_Security` (`Win32_Security` because `CreateJobObjectW` takes
`*const SECURITY_ATTRIBUTES`; `SetConsoleCtrlHandler` is declared locally since
`Win32_System_Console` is not in the baseline); sysinfo `system`; serde `std` + `derive`;
serde_json `std`; arc-swap none; tempfile default `getrandom` (OS-seeded temp names).

## Commands

For a lane build and start use the *Lane command*. The commands below are the qualification set.
Run them from `os_organism/Epoptis/observer` (so `rust-toolchain.toml` selects 1.100.0), with
`RUSTUP_AUTO_INSTALL=0` (a missing toolchain or component refuses instead of installing),
`RUSTC_WRAPPER` unset, and `CARGO_TARGET_DIR` outside the repository (no `target` directory is
ignored here) and **short**: `link.exe` fails with LNK1104 at a 260-character path, and
`cargo llvm-cov` adds a level (`llvm-cov-target`) below `CARGO_TARGET_DIR`. LNK1104 also appears
when the executable being relinked is still running (an Observer started from that target
directory): stop it, then rebuild.

```powershell
$env:RUSTUP_AUTO_INSTALL = '0'
$env:CARGO_TARGET_DIR = '<short scratch directory outside the repository>'
cargo fetch --locked --target x86_64-pc-windows-msvc
cargo check --offline --frozen --target x86_64-pc-windows-msvc
cargo test --no-run --offline --frozen --target x86_64-pc-windows-msvc
cargo clippy --all-targets --offline --frozen --target x86_64-pc-windows-msvc
cargo fmt --all -- --check
cargo metadata --format-version 1 --filter-platform x86_64-pc-windows-msvc --frozen --offline
```

Qualification runs offline, each build in its own fresh `CARGO_TARGET_DIR`, `RUSTFLAGS` absent:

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

**cargo fmt EOL trap.** `cargo fmt --all` (write mode) rewrites formatted files with CRLF on this
host, while `.gitattributes` pins `*.rs`, `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` to
`eol=lf`; normalise them back to LF afterwards. `cargo fmt --all -- --check` accepts the LF files.

`cargo fetch --target x86_64-pc-windows-msvc` caches the Windows graph only; lock entries for other
platforms (inotify, kqueue, objc2, rustix, wasi …) are locked but not fetched.
