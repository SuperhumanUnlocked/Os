# Epoptis Observer — Fact Sheet

**Component:** `os_organism.Epoptis.observer`
**Purpose:** Maintain durable dependency and database observations for one configured Os instance. Publish evidence without granting permission or changing the observed systems.
**Fact Sheet Version:** v2.6.1
**Describes Code Version:** Lane 1 `018eae5e4bf4048070523ecb726d724e2dd50f55`; Dependency collector: BL-207 AP-1d (base `134c93b3f00a703ac32bfad7bcf22e64dbd739f4`); Source inventory: BL-207 AP-2b (base `c682fca3b0b3e3a704b4bcda714a94cc4a50185b`); Source analysis: BL-207 AP-3b (base `9b8099d76a1250315911f7321bdf7419f2ccfd3b`)
**Last Updated:** 2026-12-29
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

## Purpose and boundary

Hints, schedules and governed requests queue observations. Missing, stale or historical evidence cannot establish current conformity. No dependency repair, database intervention or operational admission. One process per configured instance. Two verbs work without an instance: `source-inventory` answers from committed Git objects and keeps nothing (*Source inventory*); `source-analysis` answers from one bound candidate and keeps the current facts of its installation, when asked to publish (*Source analysis*). HTTP publishes snapshots, the local pipe accepts control, a session event signals stop.

Collector contracts in `os_organism/Epoptis/dependency_reporting/FACT_SHEET.md` (*Used By*) and `os_organism/Epoptis/database_reporting/FACT_SHEET.md` (*Result contract*).

**Lifecycle.** MainHost starts, observes and stops the Observer as its optional sixth service `epoptis` (`os_organism/EC/bootstrap/FACT_SHEET.md`, §9 `epoptis`): `os.cmd start` runs the lane command's `check` and then `start` by port (Os port + 820) in a pane, judges it by the port's listener (`epoptis-observer.exe`) and `GET /health`; `stop` runs the lane command's `stop`. A missing binary, receipt, machine file or instance entry, or a lane build that is not current, leaves it unstarted and the start
`DEGRADED_USABLE`; the five other services start regardless. In a release the binary is a sealed tree file built at materialize (*Lane command*, release mode), and the release fence proves it absent with `probe` before a pointer changes (`tools/release/README.md`, Fence). By hand, the lane command starts an instance in the foreground of any terminal.

## Files

Start with `src/main.rs` (verbs, 500 ms foreground step, 200 ms stop check), `src/runner.rs` (instance, scheduling and control), `src/state/{mod,model,batch,freshness,lock}.rs` (Store and closed types). `src/source_reporting/` is the source inventory, `src/source_reporting/analysis/` the source analysis (`contract`, `reader`, `release`, `contexts`, `refresh`, `adapter`, `store`, `compare`; the Guard in `mod.rs`), `src/source_reporting/process.rs` the bounded child run that Git and the adapters share. The adapter packages are in `../language_adapters/`. UTC timestamps use millisecond precision (`src/timestamp.rs`).

Tests in module `tests.rs` files, `tests/cli.rs` and `tests/adapters.rs` exercise real files, ports, pipes and the built binary. The source inventory and analysis tests build temporary repositories with the `git.exe` on the runner's `PATH`. The adapter tests (`analysis/tests/external.rs`, `analysis/tests/pinned.rs`, `analysis/tests/scripts.rs`, `tests/adapters.rs`, shared `tests/support/lane.rs`) also need `pwsh` and this lane's root `.venv`, and `pinned.rs` and `scripts.rs` the pinned ZIP in `<parent of the checkout>\Local\epoptis-observer\cache\` (*Language adapters*; it fails without it and fetches nothing): they stage a copy of the package with the lane command in a temporary lane, and one builds, seals and switches a temporary release with the owner's functions. `../language_adapters/tests/` tests what the Python adapter resolves: `test_python_adapter.py` imports and origins, `test_python_depth.py` the deeper relations with the installed `ty` (it fails without it). Wire fixtures in `src/collector/fixtures/` and `src/relay/fixtures/`. Cross-check database-result.json with `database_reporting/tests/test_result.py`. The vectors in `../source_reporting/fixtures/` (release line, domains) are shared: `src/source_reporting/tests/captures.rs` reads them, `source_reporting/tests/test_source_inputs.py` holds the Python owners to them. A changed vector needs both.

## Command line

All verbs but `source-inventory` and `source-analysis` take `--config <path> --instance <id>`; options in any order, each exactly once, non-empty.

| Invocation | Behaviour | Exit |
|---|---|---|
| `epoptis-observer --version` | Prints `epoptis-observer 0.0.0`. | 0 |
| `run` | Validate config, re-enable inherited Ctrl+C handling, lock and recover state, create stop event and pipe, then bind listener before publishing start facts. See *Orderly stop*. | 0 orderly, 1 bind/pipe failure, 3 locked |
| `stop` | Signal only this instance, wait ≤30 s for lock release. | 0 stopped, 4 absent, 5 timed out |
| `control --action <status\|request_scan\|configure_schedule> [--scope <production\|lane_1\|lane_2\|development\|all>] [--mode <normal\|recovery>] [--cadence <No\|Daily\|Weekly\|Monthly>] [--guard <world\|dependency\|database>]` | Reads the instance's `start_id` with a `status` request, sends one request (`action_id` `cli-<ms>-<pid>`; `--mode` defaults to `normal` for `request_scan`), prints the answer as one JSON line (*Control*). | 0 `OK`/`QUEUED`/`SCHEDULED`/`RECOVERED`; 6 `BUSY`; 7 `REFUSED`; 4 not running (`control <id>: not running (no control pipe for <state_dir>)`); 1 pipe I/O error |
| `rebuild-state` | **Clears a pause.** Writes a fresh, empty, unpaused `current.json` (numbered after the previous generation when that is a loadable document of this instance, else 1); resets `schedule.json` and `schedule_database.json` each to its default only when that file is not loadable (a loadable or absent `schedule_database.json` is left byte for byte); prints the generation, the pause it cleared and any reset. | 0 |
| `repair-database-schedule` | Replaces an unloadable `schedule_database.json` atomically by an empty database schedule: `… replaced by an empty database schedule (was <reason> <detail>; <n> bytes, fnv1a64 <hex>)`; a loadable or absent file is left (`… is LOADED\|ABSENT; nothing to repair, nothing written`). Touches nothing else (not the pause, not `current.json`). | 0 |
| `set-schedule --guard <world\|database> --environment <production\|lane_1\|lane_2> --cadence <No\|Daily\|Weekly\|Monthly>` | Sets one entry: a world's in `schedule.json`, `database` (own environment only) in `schedule_database.json`; `last_due` = latest slot before now (first due at the next slot), `catchup` on, `last_run` kept. `set-schedule <guard>@<environment>: <cadence>, next due <time>`. | 0 |
| `set-schedule` refused | `set-schedule refused: <reason>`, nothing written: `development` ("Development is no scope"), unknown environment, a root that is `null`, a guard that is no watch-table world nor `database`, an unknown cadence; `database` for any environment but the own one, or while database schedules are disabled. | 2 |
| `source-inventory --repo-root <main worktree> --git-exe <git.exe> [--machine-config <path>] [--capture <production\|export>=<file>]...` | One request on stdin, one snapshot on stdout (*Source inventory*). | 0 complete; 5 with gaps; 2 `REQUEST_INVALID: …` on stderr, stdout empty; 1 stdout not writable |
| `source-analysis --machine-config <path> --installation <lane_1\|lane_2\|production> [--repo-root <main worktree> --git-exe <git.exe>] [--manifest <file>]` | One request on stdin, one result on stdout (*Source analysis*). Ctrl+C cancels. | 0 `COMPLETE`; 5 `PARTIAL`; 1 `FAILED`, `CANCELLED` or stdout not writable; 2 `REQUEST_INVALID: …` on stderr, stdout empty |
| any instance verb, invalid machine file | One `observer configuration refused: …` line (*Configuration file*); nothing started. | 1 |
| any instance verb, state file operation failed | `observer state failed: <action> <path>: <error>`. | 1 |
| `run`, `rebuild-state`, `repair-database-schedule`, `set-schedule` while another live Observer holds the state directory | `observer state refused: <dir>: another live Observer holds it (<mutex name>)`; nothing touched. | 3 |
| anything else (no/unknown verb or option, repeated option, missing value, empty instance, extra argument) | The usage line (every verb above) on stderr. | 2 |

Start diagnostics identify instance, listener, paired origin, pipe/event, paths, generation/read schema, pause/recovery, schedule findings, watch coverage, collectors/deadlines, peer eligibility and initial queue. See `src/main.rs` for exact output.

## Configuration file

Read `<paths.machine_config_dir>\observer.local.json` once. No default, reload, overlay, ambient override or import of Product config. MainHost supplies the path. Keep provisioning inputs separate. `<MachineLocal>` denotes the parent of machine-config.

| Closed key in `src/config.rs` | Contract |
|---|---|
| `roots` | Exactly production, lane_1, lane_2. Absolute Windows paths or null for absent environments. Production points through current. |
| `production_context` | Required for non-null production. Absolute `tools_root` and `instance_root` supply Reporter flags and tools watch location. |
| `instances.<id>` | Exactly port, state_dir, launcher_root, scratch_dir. Configured root matching launcher_root determines own environment. No match → no own database collector. |
| `state_dir` | Lane `<LaneRoot>\os_organism\var\data\epoptis\observer`, production `<StateRoot>\epoptis\observer` (shared across store generations). |
| `launcher_root` | Lane root or `<ProdRoot>\current`. Supplies code and .venv. |
| `scratch_dir` | Per-instance attempts and cache, recreated as needed. Lane `<MachineLocal>\epoptis-observer\<lane key>\collector`, production `<StateRoot>\epoptis\collector\production`. Keep outside gate data and operator cleanup locations. |

First failure → `observer configuration refused` with file, entry, value and reason.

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

All files are pretty-printed JSON, UTF-8 without BOM, LF, trailing newline, each with `schema_version`, `writer{name,version}` and `instance`. No database, history, shard or lock file. A file is written only when it changes (a new instance's directory stays empty until its first commit). During a write a temporary `.<name>.<pid>.<nanos>.tmp` exists beside the target; a killed writer's leftover is removed at the next start.

| File | Content | Schema |
|---|---|---|
| `current.json` | One complete generation (`model::Current`). | writes 5; reads 3, 4, 5 (`READABLE_SCHEMA_VERSIONS`) |
| `schedule.json` | Cadence per (world, environment) (`model::Schedule`). Never holds a `database` entry: no code path writes one (`Store::set_schedule_entries` refuses it), because v1.8.0 loops on one (below). | 3 |
| `schedule_database.json` | The database schedule: same shape, schema, validation, atomic write and leftover cleanup as `schedule.json`, only `database` entries. Absent until one is set. | 3 |

Read upgrade only at next commit. Schema 3 lacks world_checks, 3/4 lack database_rows. Leave bytes unchanged until then. Premature fields → CORRUPT_STATE. Unknown schema → AUTO_PAUSED. A schema-4 binary pauses on 5. Its rebuild discards facts and writes 4. Keep database schedules separate for rollback (*Schedule*).

**Unloadable `schedule_database.json`** (not JSON, unknown schema, another instance, failed check) never pauses the store: database schedules are disabled (`DatabaseSchedule::Unloadable`), the file is left byte for byte and reported (start fact `schedule`, `/schedule`'s `database_schedule`); Dependency schedules and scans and manual database scans keep working; `repair-database-schedule` (or `rebuild-state`) replaces it.

### `current.json`

Use `src/state/model.rs` for exact fields and enums. Generation 0 is unwritten. Each commit increments generation and sets committed_at. Recovery holds a pause exactly in AUTO_PAUSED. last_attempt records scope, per-subject status, outcome and times.

- Subjects unique and sorted by guard/physical_id. Preserve host, aliases, client references, activity, coverage, source identity, dirty/stale reason, success time and independent conformity/freshness.
- Installed, declared and latest bind LOCAL_INSPECTION, DECLARATION and UPSTREAM_REGISTRY respectively with source reference and as_of. Rows preserve Reporter comparisons. Latest time subtracts cache age. uv world_checks keep the three verdicts, status and detail without evidence. Observer errors carry origin OBSERVER.
- Check applicability first. NOT_APPLICABLE clears facts and checks, records success and leaves freshness and conformity UNKNOWN. Database merge rules below.

### Batch API (`Store`)

- `begin(selection)` refuses while paused, while an attempt is RUNNING, for an empty selection or identity, a repeated subject or a known subject on another host; then commits, before any work, a generation with the attempt RUNNING (selected subjects `RUNNING`, new ones without facts).
- `complete(outcomes)` needs exactly one outcome per selected subject: `Observed` (qualified facts), `NotApplicable` or `Unobserved(ObserverError)`; otherwise nothing is committed and the attempt stays RUNNING. Qualified: at least one fact; values and references non-empty; the slot's source kind; `as_of` not after the commit time; `CONFORMS`/`DRIFT` only with both `installed` and `declared`. Database rows additionally: no Dependency facts, ≥ 1 row, unique
  roles, no historical row, an error row without `observed_at` and UNKNOWN, no NOT_DECLARED.
- One commit publishes one full generation. `Observed` replaces facts, sets `last_success_at`, clears the error. `Unobserved` keeps previous facts as `historical` (STALE, or UNKNOWN without facts), `conformity` UNKNOWN, `activity` FAILED, sets the error, never a last success. Unselected subjects are copied; only their freshness is re-evaluated. Outcome SUCCEEDED, PARTIAL or FAILED.
- `mark(marks)` records subjects dirty and QUEUED with a stale reason (once: a subject already dirty and QUEUED/RUNNING is not rewritten, so a burst persists once). `mark_unobservable` records the mutation timeout. `recheck_sources` marks `SOURCE_CHANGED_AT_START` exactly the subjects whose stored `source_identity` differs. These commit only on change and never pause.
- `schedule_entry` / `set_schedule_entry` and their `database_` twins read (default cadence `No`) and commit the schedule files the same atomic way.

### Freshness

| Source kind | Expiry (`FreshnessPolicy::RULED`) |
|---|---|
| `LOCAL_INSPECTION`, `DECLARATION` | none: STALE only on a change hint, a coverage gap or a changed source at start (all set `dirty`) |
| `UPSTREAM_REGISTRY` | 8 days |

A subject is UNKNOWN without facts; STALE when dirty, historical or its `latest` expired; FRESH otherwise. The host subject is judged by its rows' facts. A database subject is judged by its rows: UNKNOWN when none was ever observed; STALE when dirty or a row is historical or not FRESH; no time expiry. Evaluated at each commit as of `committed_at`. Freshness never changes conformity: an expired `latest` is STALE, never DRIFT.

### `schedule.json` / `schedule_database.json`

`entries[]` sorted by (guard_id, physical_environment_id), each pair once:
`{guard_id, physical_environment_id, cadence: No|Daily|Weekly|Monthly, last_due, last_run, catchup}`. A missing pair is cadence `No`. `physical_environment_id` is `production`, `lane_1` or `lane_2`; the subject is `{guard: guard_id, physical_id: physical_environment_id}`. The schedule advances `last_due`; a completed batch sets `last_run`.

### Commit, single writer and the Windows guarantee

- **Commit:** write the temp file in the same directory, flush (`File::sync_all` → `FlushFileBuffers`), close, then `MoveFileExW(MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`. A replace refused with `ERROR_ACCESS_DENIED` or `ERROR_SHARING_VIOLATION` (a reader without delete sharing) gets at most 20 attempts, 25 ms apart. The in-memory projection changes only after the replace returned; any failure removes the temp
  file and leaves file and projection unchanged.
- **Atomicity (tested on Windows/NTFS):** a reader, or the next start after a killed process, sees the old or the new document whole, never a mix or a truncated file.
- **Power-loss limit:** this is not power-loss durability; NTFS does not promise which of the two survives a power cut, and no test covers one.
- **Single writer:** named mutex `Global\epoptis-observer-state-<FNV-1a 64 of the canonical, lowercased state_dir>`, created when the store opens, held for the process's life. A second writer finds it existing (or, created by another account, cannot open it) and exits 3. The kernel releases it however the process ends: no lock file, no stale lock. Spellings that canonicalize to the same directory share the lock.

### Start recovery

Runs first in `run` (and `rebuild-state` for leftovers), with the lock held:

1. Remove leftover `.current.json.*.tmp`, `.schedule.json.*.tmp`, `.schedule_database.json.*.tmp`.
2. No `current.json`: empty generation 0. No `schedule.json`: empty schedule.
3. A valid file of a readable schema and this instance: loaded; a durable pause in it stays.
4. Its attempt is RUNNING: first a new generation is committed with the attempt INTERRUPTED, its RUNNING subjects FAILED `ATTEMPT_INTERRUPTED` (facts kept historical) and `recovery` AUTO_PAUSED `INTERRUPTED_ATTEMPT`. Durable: every later start stays paused.
5. Not JSON, typed parse failure, structural check failure (unsorted/repeated subjects, coverage or source kind inconsistent with facts, attempt scope not among subjects, pause inconsistent) → `CORRUPT_STATE`; another `schema_version` → `UNKNOWN_SCHEMA`; another `instance` → `FOREIGN_INSTANCE`. These pauses are in memory only; the file is left byte for byte (same for `schedule.json`).

A paused store refuses every commit. Only `rebuild-state` (or a control `request_scan` with `mode recovery`, the same transition in-process) clears a pause. Subject and coverage problems never pause; a failed commit moves nothing and does not pause.

Crash proof in `src/state/tests.rs` `a_writer_killed_at_any_commit_step_recovers_to_one_coherent_generation` exercises old, interrupted and completed generations, lock release and idempotent restart.

## Change triggers

### Watch table

For every non-null configured root the ChangeSource watches the directory of each row, non-recursively, plus production root's parent (for the `current` pointer entry). Rows come from the Reporter manifest's worlds; no package knowledge. `<package>` is the root's package directory from its validated layout (`change/layout.rs`): `os_organism` without `release.json`; a release manifest v2 names its `package` (`os_organism` or the legacy `Gepetto`, listed in
`release.files.sha256`); a v1 manifest is `Gepetto`. A root whose layout does not validate gets no `<package>` rows.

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

A scope is one world in one root; its subject is `{guard: <world>, physical_id: production|lane_1|lane_2}`. Scope identity: one FNV-1a 64 over every defining file's length and content (or `absent`), read-only; files above 1 MiB (binaries) by length and last-write time.

### Database scope

`ChangeSource::watch_database` refreshes the own store set from committed database_rows paths on startup and after database batches. Nonrecursive directory watches, store names only. Compare root directory identity and per-file absence or volume/file index without opening SQLite or hashing content. Coalesce create/delete/replace/rename and production pointer switches. Ordinary DB writes and WAL/SHM churn do not queue. Retire old directories without hint. Lost directories produce one coverage gap then settle absent or rebind.

### Hints, churn and coverage

Watch hints require changed identity after 2 s quiet or 30 s from first event. Ignore unrelated names and cache churn. Verify absent directories every 30 s. Watch error, Rescan/overflow (64 KiB buffer), directory replacement/loss or production pointer switch → COVERAGE_LOST (all production scopes for pointer). Mark dirty/STALE, rebind, recompute identity once directories are bound or confirmed absent. No lossless watch guarantee.

### Coordinator

Queue by subject, collapse aliases. Persist dirty once. Due after 5 s quiet or 60 s maximum, manual and scheduled immediately. `src/coordinator.rs` `batch_for` expands one target. One active batch across both collectors. Shutdown interrupts its tree.

Before collection and at result, `FsMutationProbe` requires matching identities 1 s apart, unchanged across collection and no writes within 10 s to scope/launcher venvs or Lib/site-packages. Heuristic only (other paths and long installer pauses escape). Discard changed results as MUTATION_DURING_COLLECTION. WAITING_FOR_MUTATION is memory only, durable QUEUED or FAILED. Retry after 5 s doubling to 60 s, after 10 min mark MUTATION_TIMEOUT, STALE/UNKNOWN. Other subjects continue.

### Start recheck

After start recovery, only when unpaused: every subject with a stored `source_identity` is compared with its files; a changed one becomes dirty, STALE and queued `SOURCE_CHANGED_AT_START`; unchanged ones are not written.

### Terminal lines

Timestamped: `hint`, `coverage` (lost, watched again), `wait` (with evidence and retry delay; expired), `queue` (queued, BUSY, batch started/completed, store refusal), `schedule`, `collect` (*Collector*), `control  <action_id> <action>: <outcome>[ <reason>]` for every control request but `status` (e.g. `control  d2 request_scan: BUSY BATCH_ACTIVE`). At most one line per kind and subject every 10 s; suppressed lines are counted on the next.

### Operating rule: gate batches

DevInfra `os_devinfra/quality/execution.py` (`state_data_directories`, `state_snapshot`, `block_on_state_drift`) brackets T1–T3 with lane data snapshots including Observer state. Detected drift, even a temporary file, → EXECUTION_ERROR/BLOCKED. Never start or rebuild during the lane batch. Stop beforehand if a defining file changes, a schedule falls due or collection may write. Initial collection, hints and recovery can all write. No automatic exclusion. Keep scratch outside the lane.

## Schedule

Check each loop. Missing pair or No disables time triggers only. Local 03:00 daily, Sunday weekly, day 1 monthly. Use newest slot ≤ now after last_due. Within 120 s run normally, later catch up at most once when catchup enabled, otherwise advance without running. Persist last_due once per file per check. Coalesce by target. `src/schedule.rs` uses the current timezone bias, so a future DST crossing can shift by an hour.

Only database@own in schedule_database.json may become due. Advance without requeue if already active. Report misplaced entries as never due without migrating, advancing or deleting them. Never put database in schedule.json. v1.8.0 ignores the separate file but loops on a due database key in the world file, leaving scans BUSY even after rebuild.

## Collector (Reporter bridge)

Shared execution rules in `src/collector/`. No PowerShell. Preflight 64 missing .venv, 65 missing interpreter, 66 failed import (≤120 s; the last line of at most the last 64 KiB of its stderr is quoted). Fail target without pause. Use launcher-root cwd and interpreter. See Dependency Reporting *Child envelope* and `launcher.rs`, pinned by `collector::tests::the_direct_start_matches_the_launcher_script`.

- `job.rs` creates suspended in a kill-on-close Job Object, verifies membership before resume and inherits only standard handles in its own process group. Job-list access denied permits suspended creation then assignment (abrupt death in that gap can strand the suspended child). Track descendants including escaped packaged processes on polls. Deadline/shutdown end tracked tree. Abrupt death covers only job members.
- Deliver on next poll so observations cannot postdate the coordinator tick’s commit time. Stop before delivery → ATTEMPT_INTERRUPTED. After commit retain last attempt and cache. Collect lines include PID, outcome, elapsed time, CPU, peak cores (2 s window), memory and escaped descendants.

| Step | Behaviour |
|---|---|
| Unit | One target per batch: its five worlds, its root-scoped tools (`caddy`; `tunnel-client` for production) and `host@host`. |
| Triggers | A hint, coverage loss/recovery, a due schedule or a manual request of any subject queues its target once. At start, every target none of whose Dependency subjects was ever collected is queued once (a `database` subject never counts); they run one after another. Nothing else collects. |
| Invocation | `os_organism.Epoptis.dependency_reporting.report` with target --repo-root, --reports-dir under scratch attempt-<ms>/reports, --cache-dir scratch/cache. Production adds --tools-root and --instance-root. Capture stdout/stderr per attempt. Deadline 900 s. |
| Identity | Before and after: FNV-1a 64 over `.venv\pyvenv.cfg`, `.venv\Scripts\python.exe`, the reporter directory's `*.py`/`*.yaml`/`*.ps1`, and the `RECORD` of `packaging` and `PyYAML`. Different → `LAUNCHER_CHANGED` for the target. |
| Validation | Exit 0; `latest.json` parses against closed types (unknown keys refused, every mapped vocabulary a closed enum; a cargo `fault` is null or `{file, reason}` and excludes `not-applicable`, `state`, `cache_population` and `crates`; a crate's `requirement` key is required and null only when `not-applicable`); `run.status` `SUCCESS`; `run.observed_roots.%OS_ORGANISM_OS_ROOT%.path` = the target; `row_count` = rows; `generated_at` inside the run window. A `latest.json` above 8 MiB is refused unread; of `stderr.txt` the first 64 KiB are read. Failure → `RESULT_REJECTED`; non-zero exit → `COLLECTION_FAILED` (exit code, first stderr line); deadline → `COLLECTION_TIMED_OUT`; for every subject of the target, never a pause. |
| Mapping | World subject: all three world checks `conforms` → CONFORMS, any `violates` → DRIFT, else UNKNOWN; packages (`direct_declarations`) or crates as rows. Cargo `not-applicable` → NOT_APPLICABLE. A cargo `fault` → `NOT_REPORTED` with its file and reason for that subject only; its held rows stay and every other subject is mapped. A crate without a requirement has no `declared` fact. A subject not reported → `NOT_REPORTED`. |
| Row states | Follow the declared comparison only (`observation_status` and the upstream side never decide; an unavailable upstream, or a winget row with `NO_UPDATE_OFFERED`, leaves `latest` `null`; read the offer outcome from the report). Tool: probe error, or `manager-failed` without an installed version → UNKNOWN (with one, only `latest` is missing and `reason` names the manager's failure); else `conforms`→CONFORMS, `violates`→DRIFT, `no-declaration`→NOT_DECLARED (never a deviation), `unknown`→UNKNOWN. Host row: UNKNOWN when installed is not established, else OBSERVED; `per_root[].state` as a tool. Package: not expected installed → NOT_APPLICABLE; no `installed_version` → UNKNOWN; else OBSERVED. Crate: `not-applicable` → NOT_APPLICABLE; locked → OBSERVED; else UNKNOWN. |
| Host | `host@host` holds every host-global row once (no world, no watch-table tool, not under the target root, no unexpanded token): installed/latest from the latest run, declared verdict per root in `per_root`. Conformity: any DRIFT, else any UNKNOWN, else any CONFORMS, else NOT_DECLARED. |

### Database collector

`Dispatch` selects by first due key. A database key runs alone. Dependency batches exclude database keys. No own root → no database collection. Queue on every unpaused start and recovery (old result stays until commit), explicit own scan, due slot or identity hint.

| Step | Behaviour |
|---|---|
| Invocation | As the Reporter's preconditions (64/65/66 with `import os_organism.Epoptis.database_reporting`), then `<launcher_root>\.venv\Scripts\python.exe -m os_organism.Epoptis.database_reporting --environment <own> --machine-config <the Observer's own machine file, absolute> --output-dir <scratch_dir>\db-attempt-<ms>\out`; same containment and tracking; old `db-attempt-*` folders removed after a commit. |
| Binding | The Reporter envelope **minus every ambient `GEPETTO_*` and `OS_ORGANISM_*` variable** (`STRIPPED_PREFIXES`), plus `OS_ORGANISM_ROOT=<own root>\os_organism` and `OS_ORGANISM_INSTANCE_DIR` = production's `production_context.instance_root`, a lane's `<root>\os_organism\config`. Nothing ambient can choose another bundle or state root. |
| Own root | Resolved at launch (links followed, `\\?\` stripped) and checked against the root the collector reports. Production's `current` is resolved again at evaluation; another directory → `RESULT_REJECTED` "the production root switched during the run". A development root bound through a link → not started, `COLLECTION_FAILED`. |
| Deadline | 120 s, then terminate tree and record COLLECTION_TIMED_OUT. |
| Result | `database-result.json`, read for every exit: > 256 KiB → `RESULT_REJECTED` unread; `report::database::parse` (below); exit must match status (0 EVALUATED, 3 REFUSED, 4 FAILED) else `RESULT_REJECTED`; no document: exit 0/3/4 → `RESULT_REJECTED`, other → `COLLECTION_FAILED`, with the last line of at most the last 64 KiB of `stderr.txt`. **Identity:** FNV-1a 64 over `.venv\pyvenv.cfg`, the interpreter and every `*.py` directly in `os_organism\Epoptis\database_reporting` and `os_organism\persistence`, before and after → `LAUNCHER_CHANGED`. Delivered on the next poll (as the Reporter's), published through the one Store (per-role merge). |

### Database Guard result

`report::database::parse(bytes, expected)`: refuses > `MAX_RESULT_BYTES` (256 KiB) before parsing; closed types (unknown keys refused, every vocabulary an enum). Checks: `schema` `gepetto.database-guard.result` v1, `guard` `database`, the expected `environment_id`; `started_at` ≤ `finished_at`, both inside the attempt window; `stores_truncated` 0; status consistency (EVALUATED: binding and stores, no problem; REFUSED/FAILED: its own problem, no
stores); binding environment and `source_root` = the root resolved at launch; unique roles; each `observed_at` inside the run; presence UNKNOWN only with an error. Any failure rejects the whole document. Mapping: REFUSED → `Unobserved COLLECTION_FAILED` "binding refused: <code>: <detail>"; FAILED → "collector failed: …"; EVALUATED → `Observed`, one row per store (an error store:
`observed_at` `null`, UNKNOWN). The document itself: `database_reporting` FACT_SHEET, *Result contract*.

Merge by role. Read success replaces, failed read keeps earlier evidence historical with new error (UNKNOWN without observation or after binding/file identity change). Omitted roles remain historical, UNKNOWN after rebinding. Any DRIFT dominates, all CONFORMS required for CONFORMS, else UNKNOWN. NOT_APPLICABLE clears rows.

## Source inventory

`source_reporting::SourceGuard::collect` lists the languages and formats of committed revisions per target (BL-207 AP-2). The verb runs it once without an instance: no state, no control traffic, no Python, no file written. Wire types in `src/source_reporting/contract.rs`, rule table in `classify.rs`.

**Options.** `--repo-root` is the approved main worktree, `--git-exe` a trusted Git outside every configured root: both absolute and Unicode. `--machine-config` is the Observer's machine file, required when a target is `lane_1`, `lane_2` or `production` and ignored otherwise. Each at most once. `--capture <target>=<file>` (split at the first `=`) names owner evidence for `production` or `export`; another target or an empty part is exit 2, a capture for a target the request does not name is ignored, two for one target are `CAPTURE_INVALID`.

**Request** (≤ 8 MiB, closed, a repeated key refused): `{"schema_version":1,"repository":"Os","scope":"committed","targets":[…]}` with unique `lane_1`, `lane_2`, `production`, `origin/master`; or `Os-DevInfra`, `selected` or `run`, `["export"]`.

| Target | Pinned once from the main worktree |
|---|---|
| `lane_1` | `HEAD`, when the configured root is that worktree |
| `lane_2` | The `HEAD` of the one linked worktree registered at the configured root (not bare, not prunable) |
| `origin/master` | The local remote-tracking ref as recorded, only when requested |
| `production` | The commit its release capture proves, read from the Product's Git |
| `export` | The revision and the file list of its export capture. Nothing is read from Git except that `--repo-root` is a main worktree |

**Captures.** The caller runs the owner's tool, writes one UTF-8 JSON file (≤ 8 MiB, closed, a repeated key refused at every level) and keeps it: the same file gives the same answer later. The Guard starts no owner tool and touches no path a capture names. Paths are absolute and compared by spelling, case and separators aside. Common fields: `v` 1, `target`, `observed_at` (`YYYY-MM-DDTHH:MM:SS.mmmZ`), `call` `{exit, stdout}` with the owner's own output.

| | `production` | `export` |
|---|---|---|
| Owner call | `current\.venv\Scripts\python.exe -B -m os_organism.persistence release-identity` in `current`, with `OS_ORGANISM_INSTANCE_DIR` = the production instance. Without it the owner answers `production=False` | `python -I -B <export>\os_devinfra\revisions.py resolve --repo-root <main>` of the verified export, `--require-run` for scope `run` |
| Own fields | `current`; `before`, `after`: where it led around the call | `repo_root`, `executing_export`, `require_run`; `marker`: the export's `.gepetto-export.json`, unchanged around the call; `headers`: path → the first 128 bytes (all of a shorter file) as an array of integers, for exactly the nonempty files that no name or suffix rule decides |
| Accepted | Exit 0; the one line `release \| OK \| tag=… \| commit=… \| rehearsal=False \| root=… \| production=True` with at most one line end; `current` = the configured root; `before` = `after` = the reported root | Exit 0; `repo_root` = `--repo-root`; `require_run` only and always for scope `run`; `executing_export` = `export` = `<main>\.git\gepetto-devinfra\<revision>`; marker revision and identity = the binding's; no binaries |

**Snapshot.** One line of compact JSON with sorted keys and a final LF, the same bytes for the same input: `bindings` per target, `inventories` per commit (one listing for targets that share it), `gaps`. A binding's `ref` is the Git name or the SHA-256 of the capture's bytes; a captured one also has `observed_at`, and `tag` (production) or `export_identity` (export). Export rows are all in domain `DevInfra`. Staged, unstaged and untracked changes are not seen.

| Gap | Effect |
|---|---|
| `ROOT_INVALID` | Machine file unusable or ambiguous (every environment), one root missing, relative or colliding, a root that is not the worktree it must be, or `--repo-root` no main worktree (every target). Target withheld |
| `REF_UNAVAILABLE`, `COMMIT_UNAVAILABLE`, `READ_FAILED`, `LIMIT` | Target withheld; targets on another commit stay. `READ_FAILED` includes a missing object, a path that is no UTF-8, and an unreadable or unhashable capture; `LIMIT` a capture above 8 MiB; `COMMIT_UNAVAILABLE` a released commit the Product's Git does not have |
| `CAPTURE_MISSING` | No capture given, or its file does not exist. Target withheld |
| `CAPTURE_INVALID` | Not the closed form, a value or path against its rule, missing or extra headers, or no proof of an active release (development checkout, inactive release, rehearsal, switched pointer). Target withheld |
| `EXPORT_INVALID` | A well-formed export capture with a failed resolution or facts that do not agree. Target withheld |
| `LAYOUT` | Not exactly one of `os_organism/__init__.py` and `Gepetto/__init__.py`: rows stay, all `Unassigned` |
| `UNSUPPORTED_ENTRY` | A symbolic link or submodule: its row stays as unknown, not followed |

**Classification.** Empty files except `__init__.py` are excluded, then exact name, suffix (inner one of `*.template`), shebang within 128 bytes for names without a suffix. Anything else is unknown. A rule change needs a new `RULES_VERSION`.

**Git.** One contained process at a time (`collector/job.rs`) with a fixed environment: no ambient `GIT_*`, no system or user configuration, no replace objects, optional locks or fetch. 60 s for exit and both streams together, 8 MiB per stream; beyond → tree ended, `LIMIT`.

## Source analysis

`source_reporting::analysis::run` answers which source of one bound candidate depends on which provider, and what is not known about it (BL-207 AP-3). Two language adapters exist, both with depth `L1` to `L4`: *Python adapter* and *PowerShell adapter*. Every other language in scope, and one whose adapter is not staged, is an `ADAPTER_MISSING` gap: `PARTIAL` with files and identities, never with links. The Observer never installs, builds or stages an adapter.

**Trusted binding (options).** `--machine-config` is absolute and lies in a directory `machine-config`; its parent is the machine directory. `--installation` is the one this process works for, and the request's `environment` must be it. A lane needs `--repo-root` and `--git-exe` as for `source-inventory`; production takes neither and starts no Git. `--manifest` is the owner's evidence for a worktree, staged or release source. Each at most once. None can come from the request.

**Request** (≤ 8 MiB, closed, a repeated key refused): `schema_version` 1, `request_id`, `repository` `Os`, `environment` `lane_1`, `lane_2` or `production`, `source`, `operation`, `scope` (`{"kind":"all"}` or `{"kind":"paths","paths":[…]}`, a directory ends in `/`), `depth` `L1`–`L4`, `profiles` (only `default` exists; another is a gap), optional `base_id`, `delivery`, `publish`.

| `source.kind` | Fields | Bytes and assurance |
|---|---|---|
| `commit` | `commit`; optional `base`, `target` (`lane_1`, `lane_2`, `origin/master`: must point at the commit, before and after) | Git blobs, `STABLE` |
| `staged` | `base`, `candidate`, `manifest`, `target` (a commit) | The blobs the manifest names, never the working files, `STABLE` |
| `worktree` | `base`, `candidate`, `manifest` | Working files, compared with the manifest before and after, `PROVISIONAL` |
| `release` (only and always with `production`) | `commit`, `candidate` (the release's `tree_digest`), `manifest` | The active release's sealed files, read in place and compared with `release.files.sha256`, `STABLE` |
| `export`, repository `Os-DevInfra` | | Refused, exit 2 |

**Owner manifest** (≤ 8 MiB, closed; its SHA-256 is `source.manifest`): `schema_version` 1, `kind`, `repository`, `environment`, `root`, `base`, `candidate`, `target` (staged), and either `files` (the whole view: `path`, `mode`, `size`, `content` `{"blob":…}` or `{"sha256":…}`; `stage` 0 when staged, optional `area` otherwise) or, for a worktree, `changes` on `base` (`area` `INDEX`/`WORKTREE`/`UNTRACKED`, `kind` `ADDED`/`MODIFIED`/`DELETED`/`RENAMED` with `old_path`). `HEAD` must be `base`. The owner's fingerprint is carried, not recomputed. Converted line ends are accepted for a file its owner lists as unchanged or from the index, not for one listed by its working bytes.

**Release evidence** (`--manifest` for `release`, closed): the line `Invoke-Observer.ps1 release-evidence -Config <machine file>` prints: `schema_version` 1, `kind`, `repository`, `environment`, `current`, `root`, `tag`, `commit`, `tree_digest`, `state_root`. The verdict is the release owner's (`tools/release/release-common.ps1`: pointer, manifest, full integrity check), made when the command ran. The Observer repeats none of it. It binds commit, digest and pointer to the request, requires that the sealed list still has that digest and each file it reads its listed one, and checks the pointer last: a release switched meanwhile is `CANDIDATE_DRIFT`, never a mixture. The list has no file modes: all read as `100644`, stated as `limitation`. Generated files (`observer/adapters/`, `observer/bin/`) are no sources.

| Operation | Behaviour |
|---|---|
| `COMPARE` | Last analyzed state against the candidate, by identity: changes with their prior consumers. `depth` must be the published one, else `REFERENCE_MISMATCH`. Takes neither `publish` nor `delivery`. Starts no adapter, writes nothing. `COMPLETE` says nothing about analysis coverage. |
| `ANALYZE` | Not for `staged`. `publish` true by default: takes the writer lock, refreshes, publishes, answers `DELTA` on the scope's last result (`base_id`, when given, must be it) or `FULL`. |
| `ANALYZE`, `publish` false | `FULL` only, without `base_id`. No lock; the store is neither created, repaired nor changed. The only `ANALYZE` of a `staged` source, and it must be stated: `true`, `null` or no `publish` is refused, exit 2, before any source is read. |

**Depth.** The requested depth decides, not what the adapter could do: an `L1` run of a deeper adapter reports, depends on and refreshes as `L1`. A relation counts from its level on: `IMPORTS` `L1`; `CONTAINS`, `DEFINES`, `IMPLEMENTS`, `INHERITS` `L3`; `CALLS`, `OVERRIDES`, `PATCHES`, `USES_FIXTURE`, `USES_TYPE` `L4`. One claimed below it, or a target symbol nobody defines, costs the context its facts. An installation holds one published depth. A deeper `ANALYZE` that covers every stored scope with its profiles replaces all of it and is answered `FULL`. Any other depth with `publish` true (a shallower one, or a deeper one of a part) is `FAILED`, `UNSUPPORTED_DEPTH`, before any source is read; with `publish` false it is answered `FULL` and the store stays. The same code ends a deeper `ANALYZE` that has no facts of a file the store has some of, as after a failed run; its `detail` has the reason, and nothing is written. A store that an older build filled at several depths accepts only a request for all of it at its deepest level or a deeper one.

**Contexts** (`contexts.rs`, `contexts/cases.rs`). A resolution context is the set of files whose names are looked up in one way: `<namespace>[#<view>]`. Links stay inside a namespace; what a context cannot resolve is its own gap, and no other namespace, basename or Product file is tried. Derived from the candidate's own metadata, statically:

| Evidence | Context | Lookup roots |
|---|---|---|
| Python, no nearer `pyproject.toml` than the repository's | `Python` | Repository root, and the first directory above the file that is no package; two hits are a gap |
| Nearest `pyproject.toml` in a directory that packages (`__init__.py`) lead to from the root | `Python#<directory>`, the repository's namespace | The same |
| Nearest `pyproject.toml` in any other directory | `Python:<directory>`, a namespace of its own | That directory, and the first above the file that is no package |
| Case that `coding/pool.json` names and `cases/<id>/case.json` describes | `Python:<case>#public`, `#hidden`, one namespace per case: `fixture.files` | Public: the start directory of `unittest discover`, then `fixture.root`. Hidden program: `fixture.root`, by its own `sys.path` line. In this order, the first hit counts |
| `Cargo.toml`, `package.json` | `Rust#<directory>`, `JavaScript#<directory>` | Membership only: nothing shows such a project to be apart |
| PowerShell | `PowerShell` | |

A coding case must hold together as `sandbox/contract.py` demands (schema, keys, id, image, sorted plain paths, listed files present), and `items.py`, `contract.py`, `driver.py` and `compose.yaml` must still have the statements the rule was read from (`OWNERS`). Otherwise `MANIFEST_INVALID` per view: its files stay listed without facts, in both views when the manifest itself does not hold. A source no manifest lists is `UNLISTED_INPUT` and in no context. **When an owner's launch statement changes, `OWNERS` and the rule must follow**; until then every case is a gap. Not bound: `repository/` and `repository_maintenance/` cases (their hidden programs keep unresolved sites) and hidden material of kind `tests`.

**Environments** (`environment.rs`). What a name outside the candidate means is decided by an installed environment. The Guard reads those of the installation, as files only: nothing is imported, started or followed through a link. Three contexts have one, `Python` (Root), `Python#os_organism/E3/assessment` (Assessment) and `Python#os_organism/EC/device_agents` (Device), each its own project's `.venv`; no other context has any, and none stands in for another. Read once per request when a Python adapter is bound and the context has sources, and again before the result or the publication: a difference is `CANDIDATE_DRIFT`.

| Found | Effect |
|---|---|
| No `.venv`, or one behind a link; `pyproject.toml`, `uv.lock` or `.python-version` not the candidate's (line ends aside); another Python than pinned; an installed distribution its `uv.lock` does not have; an unreadable file | The world is missing: nothing is known from it, every external origin in its contexts is `UNKNOWN` |
| A `.pth` line that runs code or names a directory outside, `sitecustomize`, `usercustomize`, a link inside, packages of the base included, a library archive or `._pth` file of the base, a Python version without its built-in names in `BUILTINS` | Its files are known, and still every external origin is `UNKNOWN`. So today in Root and Assessment (`a1_coverage.pth`, `pywin32.pth`) |
| Neither | Names are decided in lookup order: built-in, `DLLs`, `Lib`, base, `.venv`, `site-packages`, its `.pth` directories |

The record holds relative path and SHA-256 of every `.py`, `.pyi`, `.pyw`, `py.typed` and `.pth`, and the names of `.pyd` and `.pyc` files, beside the interpreter's and the dependency inputs' digests. Its identity, without a machine path, is part of the context hash: an installed stub that changes under an unchanged lock has the whole context analyzed again. The three worlds of a lane (2026-12-31: 28,000 files, 27,500 hashed) take about 0.55 s per reading, within `metrics.snapshot_ms`. **A new Python minor version needs its row in `BUILTINS`.**

**Origins** (`origin.rs`). An adapter states for every relation site where its target comes from: `INTERNAL` (a file of the candidate), `EXTERNAL` (an environment's file or a built-in module) or `UNKNOWN`, with the proof. The Guard checks that each site has its origins and each link an internal one; that an internal file is visible (a file always sees itself, also a program nobody can import) and lies where its name is looked up; that an external one is the first entry of its own context's world and no module of the candidate comes before it. A false statement is `ADAPTER_FAILED`; one the world does not decide becomes `UNKNOWN`. A stub alone, a directory without a marker and a name a module makes at run time (`os.path`) prove nothing. Origins stay in memory: no result and no store has them.

**Refresh** (`refresh.rs`). The context hash covers rule and adapter versions, language, profile, rule and roots, members, the names visible in the namespace, the metadata used, the environment, and the bytes that decide lookups: at `L1`, or for an adapter that does no more, the `__init__.py` files, else every visible source. A file keeps its facts when its path, mode, content, domain and role, the context hash and the depth are the same and the assurance suffices (provisional facts never answer for a stable source), and when no `ADAPTER_FAILED` gap of the file says that the adapter's own tool failed: such files are analyzed again by the next request, on unchanged inputs too. So a changed body has only its file analyzed again; a changed member, provider name, marker, setting, environment, rule or adapter its whole context, unchanged users included. One adapter run per language and request answers for all open files. An empty source file, excluded by the inventory, counts here: it can be imported.

**Changes.** `consumers` are the prior users of a path in its namespace, also of one that was removed or moved. `consumers_complete` holds per namespace, and only when one analysis covered all of it at full depth, without a gap, an unanalyzed language that could reach it or a file of an unsupported language anywhere, and every stored fact still rests on the same context hash; never for an added path. A deleted import is `CHANGED` with aspect `FACTS`; a file nobody answered for is `INVALIDATED` and has no depth. A claim that does not hold costs its context, a failed run its language; facts that were kept stay.

**Structure store.** `<machine directory>\epoptis-observer\<lane key>\structure\current.json`, lane key as in *Lane command*; production `<StateRoot>\epoptis\structure\current.json`. Never inside a configured root and never through a link. Not the *State directory*: other lock, no effect on `run`, schedules or state files. One line of compact JSON `{payload, schema_version, sha256}` (≤ 256 MiB), valid only in the exact spelling this build writes. Current facts only, no history; consumers are derived on load. One writer per installation (named mutex of the directory); readers take no lock. Written to `.current.json.<pid>.<nanos>.tmp`, validated, bindings checked again, then replaced atomically, and only when something differs. The next writer removes the leftover of a killed one and names it in `metrics.recovery`.

| Found | Reader | Publisher |
|---|---|---|
| none | `REFERENCE_MISSING` (`COMPARE`) | creates it, `FULL` |
| damaged, older schema version | `REFERENCE_DAMAGED`, `REFERENCE_INCOMPATIBLE` | rebuilds it from the source, `FULL` |
| newer schema version, by the `schema_version` field alone | `REFERENCE_INCOMPATIBLE` | `FAILED`, `REFERENCE_INCOMPATIBLE`, left byte for byte; no analysis |
| of another installation | `REFERENCE_FOREIGN` | `FAILED`, left as it is |
| held by another writer | answers from the committed document | `FAILED`, `BUSY`, at once |

**Adapter launch.** One approved package per language, compiled in with its host: Python → `python` on the root interpreter, PowerShell → `powershell` on the pinned PowerShell 7. A lane's lies in `<machine directory>\epoptis-observer\<lane key>\adapters\<id>\`, a release's in its tree under `os_organism\Epoptis\observer\adapters\<id>\`. `adapter.json` (closed, `schema_version` 3) names `id`, `version`, `protocol_version` 4, `languages`, `analysis_levels`, `relations`, `executable`, `host` (`kind`, `id`) and, only for the root interpreter and optional, `tool` (`id`, `path` below `.venv`, `settings`), the analyzer it may start: `ty`; `adapter.receipt.json` (schema 3) binds it to this installation's root (and a release's commit) and to the SHA-256 of its files, of its host and of the tool, with the tool's version and settings. Another schema or protocol (named with its number), another host than the approved one, a receipt of another installation, a changed file of the package, a link, or a second package that claims the language → `ADAPTER_MISSING` with the reason, zero starts, no fallback to a peer. Package identity, without machine paths, is part of the context hash: another adapter means new facts, and equal ones agree across installations.

- **Identity at reuse, integrity at launch.** Every request reads the manifest, the receipt and the package's own files, and takes the identity of host and tool from the receipt. What the files of host and tool hold, and whether the host's folder has more or fewer, is checked immediately before a start, and again after it together with the package. Facts on file are therefore answered whatever became of the executables. A refused start is `ADAPTER_FAILED` (`it was not started: …`), not counted in `adapter_starts`; its files stay without facts, so the next request checks again. A change during the run costs the answer.
- **Host kinds.** What runs the executable, in `host.kind`:

  | Kind | Host | Bound by the receipt |
  |---|---|---|
  | `ROOT_INTERPRETER` | `<root>\.venv\Scripts\python.exe` | launcher, `pyvenv.cfg`, base `python.exe` and DLL, by absolute path; `root` null |
  | `PINNED` | `host\pwsh.exe` in the package's directory, its own copy of the distribution `../language_adapters/<host id>-host.json` pins | every file of `host\`, relative to `root`, its absolute path |

  A pinned host loads what lies beside it by name, so a missing, changed or unlisted file, a link or an App Execution Alias in its folder refuses the start. A `root` that is not the package's own `host\`, or one below `WindowsApps`, refuses the package: a Job neither starts nor contains a packaged program. One verification reads 810 files, 269 MB, in about 0.3 s, twice per start; the first after extraction or a restart of Windows takes longer.
- **Start.** In a kill-on-close Job Object, stdin NUL, environment only `SystemRoot`, `TEMP`, `TMP` and what the kind adds. `ROOT_INTERPRETER`: `<python.exe> -I -S -B -X utf8 -W ignore <adapter.py> <job.json>`. `PINNED`: `<pwsh.exe> -NoLogo -NoProfile -NonInteractive -File <adapter.ps1> <job.json>` with six variables of the Guard (`PINNED_ENVIRONMENT`; the lane command stages with the same): without them every start writes its startup profile, and module discovery its cache, into the user's profile, and opens a diagnostic pipe. With them no file is written there; .NET still makes the folder `%LOCALAPPDATA%\Microsoft\PowerShell` where it is missing. PowerShell takes the user's folders from Windows, not from the environment: its module path starts with the user's own modules, so an adapter sets `PSModulePath` to `$PSHOME\Modules` first.
- **Processes.** One start per language and request; of the Python adapter two processes (the venv's launcher starts the base interpreter) and above `L1` one `ty` per context, one after the other; of the PowerShell adapter one, and no child; none on reuse, `COMPARE` or `BUSY`.
- **Job** (protocol 4). `job.json`: `contexts` (`name`, `namespace`, `rule` `PROJECT` or `LAUNCH`, `roots`, `environment` or null), `environments` (`name`, `identity`, `open`: why nothing external follows, `installed`: interpreter, built-in names and the files of each lookup root, null when missing), `host` (`kind`, `id`, `version`), `tool` (path, SHA-256, version, settings; null without one), `reference_origins` (the relations whose origins are asked for) and `entries` (`path`, `mode`, `content`; `namespace` a lookup finds it in; `context` that asks about it, or null; `at`, offset and size in the second file, null where only the name can matter). Both in `<…>\scratch\run-<pid>-<nanos>` beside the store, removed after the run; the next run removes what a killed one left.
- **Answer.** One JSON document on stdout (≤ 256 MiB): it must name the job, its candidate, the adapter and per target the SHA-256 it read, with `reference_origins` beside `facts`; `definitions` has the nodes that links mean in files not asked about, `host` the program it ran on (`id`, `version`, which must be the bound one), `tool` the analyzer's version and how many sessions it had (not in the result; absent without one). stderr (≤ 1 MiB) is for people and ends up in `metrics.adapters[].diagnostics`. Package, host and tool are verified again after the run. Anything else is `ADAPTER_FAILED` for the language, and other languages keep their facts.
- **Deadlines.** 300 s per adapter run (`ADAPTER_FAILED`), 900 s for the whole operation (`LIMIT`, `FAILED`); the whole process tree ends with either and with a cancellation (`CANCELLED`).
- **`metrics.adapters[]`**: `prepare_ms`, `wall_ms`, `result_ms` (Guard), `read_ms`, `analysis_ms` (stated by the adapter), `cpu_ms`, `peak_memory_bytes`, `processes` (whole Job), `input_bytes`, `output_bytes`. `metrics.batch_ms` is the time to read the bytes.

**Limits.** `PYTHONPATH` and other settings of a later program are not part of an environment. An edit undone between the two checks of a worktree, or a new file in a directory without a listed source, is not seen; the candidate's `limitation` says so and its facts stay provisional. A source beside listed ones that the manifest lacks is `UNLISTED_INPUT`. A persistent edit, a moved target or `HEAD` and a changed manifest are `CANDIDATE_DRIFT`: `FAILED`, nothing published. A file above 8 MiB is `LIMIT`. Blobs come from `git cat-file --batch`, ids on its stdin: up to 4096 and 8 MiB of output per process, each blob checked by id, type and length; one too large to share a process is read alone. A first Python analysis of a lane (2026-12-29: 1,039 sources, 13.1 MB) takes about 3.9 s, 0.2 s of it reading and 3.2 s the adapter; one process per blob took 40.6 s. The same at `L4` (2026-12-31: 920 Python files in 56 contexts, 56 `ty` sessions, 92,657 call sites) takes about 57 s, 52 s of it the adapter, 1.2 GB at the peak of its Job, an answer of 125 MB and a store of 62 MB; a repeat 5 s. The adapter is contained against leftovers and mistakes, not against malice: it runs with the user's rights, and the Job does not limit files, network or memory.

### Python adapter

`../language_adapters/python/` (`adapter.json`, `adapter.py`; standard library only) parses the job's bytes once per file with `ast.parse` of the root interpreter. Declarations and every site come from there. From `L3` on `ty` is asked about the same bytes. It imports and executes no candidate code, collects no test and looks up no file itself. It has no `IMPLEMENTS` and no `USES_TYPE`: a request at their depth gets the other relations.

| Import | Answer |
|---|---|
| relative | From the file's package: link, `EXACT`. Leaving the repository → gap |
| absolute | At the roots of its context and, unless a command fixes them, at the first directory above the file without `__init__.py`; exactly one file, or the first of a known order, → link, `INFERRED` (`sys.path` is not known) |
| `from package import name` | The package, and `name` as submodule where only that can be meant. The package's file mentions `name`, `*` or `__getattr__` → gap with the candidates |
| `from package import *` | The package, and a gap: it can load submodules |
| more than one file, a name the standard library has too | Gap with the candidates |
| nothing in the candidate (standard library, third party) | Gap `UNRESOLVED`; its origin is `EXTERNAL` where the environment decides it |

A link's `expression` is one alias; its `conditions` are the `if`, `try`, `except`, loop, `match` and function around it. Spans count lines and UTF-8 bytes from 1, end exclusive. An unreadable file is one `PARSE_FAILED`. Installed files are known from the job's list alone.

**Deeper relations.** Nodes are `Os:<path>#<qualified name>`; a second definition of the same name in one file is `…@2`.

| Relation | From → to | Rule |
|---|---|---|
| `DEFINES`, `CONTAINS` (`L3`) | File → its functions and classes; class or function → what is declared in it | Source alone |
| `INHERITS` (`L3`) | Class → base | Source and `ty` |
| `CALLS` (`L4`) | Surrounding definition, or the file → function, method or class | Source and `ty`. The site is the callee's expression; a decorator is a call; a constructor is its class |
| `OVERRIDES` (`L4`) | Method → the next one in the order of the declared bases | A base that is not known → `PARTIAL_TARGET` |
| `USES_FIXTURE` (`L4`) | Test or fixture → fixture function | Class, module, each `conftest.py` upwards, `pytest_plugins`; also autouse, `usefixtures`, indirect parameters, `getfixturevalue`, and the names of the signature table of `test_manifest_loader.py`, per row. A direct parameter is no fixture. A fixture that several tests see differently has one link per provider with `used in …` |
| `PATCHES` (`L4`) | Surrounding definition → the name in the module or class where it is looked up | `monkeypatch` and `mock.patch`. When that name comes from elsewhere the link ends at the file, with `the name is <original>`. The replacement is a second evidence record (`patch replacement`). A patch is no call |

**Two witnesses.** `method` names them: `ast`, `ty definition`, or both.

| Found | Answer |
|---|---|
| Both name the target, or only `ty` can | Link |
| `ty` names a target and an unknown or outside one | Link with the condition `one of several targets`, and `PARTIAL_TARGET` |
| Nothing known of the receiver, or a callee without a name (`f()()`) | `UNRESOLVED` alone |
| They name different targets | `UNRESOLVED` with both files, no link |
| Outside the candidate (standard library, package, a plugin's fixture such as `tmp_path`) | `UNRESOLVED`; the origin is stated apart |
| `ty` fails, ends or exceeds 240 s | What the source names stays, as `ast` with a `PARTIAL_TARGET` gap; the rest is `UNRESOLVED` with the reason. Every file of the context also gets the gap `ADAPTER_FAILED` with that reason. Published like any result, and asked again by the next request |
| `ty` answers a single question with an error | The same for that site: `ty failed a question` |
| `ty` has another version than the receipt, or names a file outside its environment | The run fails (`ADAPTER_FAILED`) |

**`ty` launch.** One `ty server` per context with something to ask, one after the other, closed after its questions. It sees a copy of the namespace's sources in the run's scratch directory, a `ty.toml` there (lookup roots, Python version, platform, `return-type-inference = "always"`), its own bundled stubs, and a scratch environment whose only content is a `.pth` file with the `site-packages` directories of this context's world. So a module of the candidate hides an installed package of the same name, as at run time; `extra-paths` would turn that around, and without a named environment `ty` looks for one on the machine. A context without a world gets an empty one. The base's `Lib` is never named. `APPDATA`, `LOCALAPPDATA`, cache and log lie in scratch. **`ty` writes a stub into its cache at first use and drops that place from answers it gives at the same moment**, an Unknown beside a target included, and names the file before it is whole: the questions are repeated until a pass wrote no stub, only that pass counts, and no stub is read earlier.

**Not observed:** dynamic imports (`importlib`, `__import__`), the parent packages an import loads on its way, `sys.path` changes, installed packages that hide a candidate's module, fixtures requested under a computed name, hooks, and what a decorator makes of a function (one wrapped by `functools` is `PARTIAL_TARGET`). Since a standard library import is a gap, an analysis of real code is normally `PARTIAL` and its consumers are not claimed complete.

### PowerShell adapter

`../language_adapters/powershell/` (`adapter.json`, `adapter.ps1`) parses the job's bytes with `Parser.ParseInput` of its own pinned host. It loads no module, starts no process, and runs, imports and dot-sources none of the sources. All `.ps1` files of the repository are one context, so a change of one asks about all again. Spans count lines and UTF-8 bytes from 1, end exclusive; a byte order mark does not count.

| Relation | From → to | Site |
|---|---|---|
| `IMPORTS` (`L1`) | File → the file a static dot-source names | The path expression |
| `DEFINES`, `CONTAINS` (`L3`) | File → its functions and filters; function → what is defined in it | The name |
| `CALLS` (`L4`) | Surrounding function, or the file → function | The command's name |

**Static dot-source.** Its path follows from the place of the file alone: `$PSScriptRoot` and literal text, as a string, a bare word or `Join-Path`. Anything else is computed, a relative path too (it starts at the working directory). Dot-sources are followed transitively, the functions of each file in the order of the source.

**Scope.** A command is looked up where it stands, then outwards, as PowerShell does; names ignore case. In its own scope, what the source has brought in before it counts, and the last one wins; of the scopes around it, every definition counts. A function that a caller defines for itself can be the one a function it reaches means. A function of the same name in a file that is not in scope is no target and no candidate.

| Found | Answer |
|---|---|
| One definition that is always in effect there | Link, `INFERRED`: a script that dot-sources this one can redefine it |
| One function, made or dot-sourced under a condition (also a chain, `try`, a part of a script with `begin` or `process`, an earlier round of a loop, or `script:` inside a function) | Link with the further condition `definition under: …`, and `PARTIAL_TARGET`. Plain only for a call after it in the same block: the same words in another `if` prove nothing |
| More than one, and the source does not decide (a condition, a later redefinition, a caller's own) | `UNRESOLVED` with all of them, no link |
| Defined in a script block whose scope may have ended; an alias of the host has the name and comes first | `UNRESOLVED` with the candidate |
| None: cmdlets, programs, functions of files not in scope | One `UNRESOLVED` per command, origin `UNKNOWN`. No list of names |
| `& $x`, `& { … }` | `UNRESOLVED`, no static name |
| A dot-source that is computed, names no file of the candidate, or names one without facts | The first two: `UNRESOLVED`. Every command after it in its scope, and in the functions reached from there: `UNRESOLVED`, with the definitions it would have otherwise |
| A class or enum | `UNRESOLVED` (`DEFINES`): its members are no nodes; the commands in its methods are calls like any other |
| `using module`, `using assembly`, a DSC configuration | `PARSE_FAILED`, not parsed, since the parser would load what they name. Found in the text, conservatively: a comment or string that reads like one counts as well |
| A parse error, other text than UTF-8, a lone carriage return | `PARSE_FAILED`, no facts of the file |

**Not observed:** aliases a script makes, functions made through the `function:` drive or `Invoke-Expression`, and scripts started as programs (`-File`, `& $path`). Since every cmdlet is a gap, an analysis of real code is `PARTIAL`.

## Read listener

**Port contract.** Observer port = Os (Caddy) port + `OS_PORT_OFFSET` (820, `src/port_contract.rs`): production 8080 → 8900, lane-1 18080 → 18900, lane-2 28080 → 28900. The one browser origin served is the paired Os page `http://127.0.0.1:<port − 820>`; no configuration key for either; the Os page derives the Observer port the same way.

Serve loopback HTTP/1.1 on a separate thread from published snapshots only (startup, each step and shutdown). No request accesses stores, roots or collectors. Browser pairing requires a fresh echoed nonce and matching origin (`os_organism/EC/ui/FACT_SHEET.md` §5).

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

Every response: `Content-Type: application/json` (except 204), `Cache-Control: no-store`, `Vary: Origin`, `X-Content-Type-Options: nosniff`; `Access-Control-Allow-Origin: <paired>` only to the paired origin; never a wildcard or `Access-Control-Allow-Credentials`.

**Routes** (GET, 200):

| Route | Body |
|---|---|
| `/health` | `service` (`epoptis-observer`), `version`, `instance`, `start_id` (`<start ms>-<pid>`), `started_at`, `origin`, `control` (pipe name), `roots` (configured environments, order production, lane_1, lane_2), `nonce` (echo or `null`), `readiness` (`READY`\|`PAUSED`\|`NOT_LOADED`), `recovery` (`NORMAL`\|`AUTO_PAUSED`\|`null`), `pause` (`{reason, detail}` or `null`), `watch` `{scopes, roots, watched, absent, lost, uncovered}`, `collector` `{active, queued, waiting}`, `last_collection_at`, `generation`, `schema_version` (5, the written schema), `published_at` |
| `/current` | Own committed subjects only, filterable. Loaded schema may still be 3/4. Null current when not loaded. |
| `/batch` | Generation, active, queued with trigger, waiting and last_attempt. |
| `/schedule` | Filtered configured worlds and own database with defaults and next_due after publication. No host. Null entries when world schedule unloaded. database_schedule reports ABSENT/LOADED/UNLOADABLE and findings. |
| `/databases` | Relay below. |

**Limits.** ≤ 16 connections at once (more wait in the backlog); a connection without progress for 10 s is closed; declared bodies ≤ 4096 bytes; nonce ≤ 64, query values ≤ 128; preflight max-age 600 s; head size hyper's default. Shutdown gives open connections ≤ 2 s.

## Relay of database observations

Cross production boundaries only for each configured instance’s own published database observation. `relay::peers` reads `Config.peers` and uses the first other instance per environment in key order, excluding own and unbound instances. Never open another instance’s state or database. One isolated thread per peer. Memory-only `relay::Board` appears only on /databases, preventing recursion.

`src/relay.rs` `relay::fetch` asks loopback GET `/current?guard=database` with exact Host, Connection close, no Origin. Require HTTP/1.1 200 JSON, one Content-Length and complete body. No redirects or transfer encodings. Every 15 s start-to-start, 2 s total including 500 ms connect, 512 KiB head plus body, stop checks every 100 ms.

**Admission** (`relay::admit`), all required: exactly the `/current` keys `current`, `instance`, `pause`, `published_at`; the answer's and the document's `instance` equal the configured peer (loopback is not identity); `current` parses as this build's closed `Current` with a readable schema (3, 4, 5); only `database` subjects, at most one, `physical_id` = the peer's environment; every row's binding names that environment; times consistent (`committed_at` present, no
`last_success_at` or row `observed_at` after it). Schema 3/4 without database rows = verified older Observer (`NOT_SUPPORTED`); with rows refused. Everything else is `NOT_VERIFIABLE` with the reason, and a held observation of that peer is dropped.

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

**Served shape** (`GET /databases`, query `_` only): `{instance, environments[], published_at}`; each entry `{environment, source: own|peer|null, instance, state, reason, conformity, schema_version, generation, committed_at, received_at, checked_at, subject}` (`received_at`: when the admitted answer arrived; `checked_at`: the last request's end; `subject` as the source committed it, rows keep their `observed_at`).

## Orderly stop

Ctrl+C, Ctrl+Break, console close and `stop` end the active collection tree (`ATTEMPT_INTERRUPTED`). Refuse control with `SHUTTING_DOWN`, end relay threads before closing the listener and pipe (≤2 s for open connections), then log the shutdown cause. A vanished console still permits exit 0.

A running instance creates the manual-reset event `Local\epoptis-observer-stop-<hash>` right after taking its state lock (`<hash>`: the lock's FNV-1a 64 of the canonical, lowercased `state_dir`, so the name is bound to one instance; `Local\` keeps it in the logon session). An existing event (a `stop` still holding a handle) is reset at creation. The loop checks it every 200 ms and, when set, runs the same orderly shutdown as Ctrl+C (shutdown line names `stop`).

`stop` only opens the event (`OpenEventW(EVENT_MODIFY_STATE)`): none means not running (exit 4, nothing left behind). After `SetEvent` it polls every 100 ms until the instance's mutex is gone (exit 0), else exit 5 after 30 s. It ends no process itself. A technical mechanism, not authentication; MainHost stays the lifecycle owner.

## Control

The control intake: typed requests over a per-instance named pipe, never over the read listener.

**Pipe.** After taking its state lock the instance creates `\\.\pipe\epoptis-observer-control-<hash>` (same `<hash>` as the stop event) with `FILE_FLAG_FIRST_PIPE_INSTANCE` (a held name refuses the start), `PIPE_REJECT_REMOTE_CLIENTS` and an explicit DACL: the process token's user and SYSTEM, each `FILE_GENERIC_READ | FILE_GENERIC_WRITE`, nobody else. Own thread; closed in the orderly shutdown. Start facts and
`/health` (`control`) name it. **Accepted residual:** any process of the same Windows user can open the pipe and send requests; there is no secret and no caller identification.

**Framing and limits.**
- One request per connection: one UTF-8 JSON object terminated by `\n`, ≤ 4096 bytes, within 2 s; one answer object + `\n`; close.
- ≤ 4 connections handled at once, ≤ 4 requests waiting for the run loop; beyond → `REFUSED OVERLOADED`. A connection waits ≤ 10 s for the answer (`NO_ANSWER`).
- Parsed and checked on the pipe thread, applied in the run loop (`Runner::apply_control`), serialized with the coordinator. A scan only queues; collection runs on later steps.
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

Return action_id (null if unreadable), process start_id, instance, outcome, reason, detail and targets. SCHEDULED targets include next_due (null for No). See `src/control.rs` for closed reason codes including MALFORMED, UNKNOWN_FIELD, MISSING_FIELD and INVALID_VALUE. CLI waits up to 5 s for a busy pipe.

**Rules.**

| Action | Effect |
|---|---|
| `status` | `OK` with the configured targets; nothing changes. |
| `request_scan` `normal` | Every target of the scope must be configured (else `NOT_CONFIGURED`). Paused → `REFUSED PAUSED` (never clears a pause). Any batch active, queued or waiting → `BUSY BATCH_ACTIVE`, nothing queued. Else every target queued (`MANUAL`, one batch each) → `QUEUED`. |
| `request_scan` `recovery` | Only while paused (else `REFUSED NOT_PAUSED`). In-process, under the held lock, the `rebuild-state` transition (`Store::rebuild`), committed; then every configured target queued once → `RECOVERED`. The only request that clears a pause. |
| `configure_schedule` | Paused → `REFUSED PAUSED`. Else one commit for every (guard, target) key of the scope (the given guard, or every world of each target), CLI semantics (cadence, `last_due` = latest slot before now, `catchup` on, `last_run` kept) → `SCHEDULED`. |

**Guard selector.** Without `guard` (or `dependency` on a scan) every rule above is the Dependency behaviour; `configure_schedule` without a guard, and `all`, mean the worlds only. `database` names the one subject `database@<own>` (own environment from the configuration, never from a request). A database request is checked in order: (1) no own environment → `REFUSED NOT_CONFIGURED`; (2) a scope other than `all` or the own one → `REFUSED FOREIGN_SCOPE` (`all` maps to the own environment only);
(3) the kind's switch is `false` → `REFUSED GUARD_NOT_ENABLED`, nothing written. Switches, **both `true`** in this build: `control::DATABASE_SCANS_ENABLED` (scan or recovery with guard `database`) and `control::DATABASE_SCHEDULES_ENABLED` (`configure_schedule` / `set-schedule` with guard `database`, and whether that entry is ever due). A database schedule request is refused `STORE_FAILED` while `schedule_database.json` is unloadable (the detail names the repair). The
gate in front of the pipe (MK system policy, M² capability gate) decides `request_scan` / `configure_schedule`; a guard value is no action kind.

**Repeated ids.** A repeated `action_id` within 600 s (≤ 256 remembered) returns the first answer with no second effect — for every request that reached the run loop, BUSY and refusals included, so a retry needs a new id. Requests refused on the pipe thread (parse, `WRONG_INSTANCE`) are not remembered.

## Lane command

`os_organism/Epoptis/dependency_reporting/Invoke-Observer.ps1` derives tree three levels above script. Requires pwsh ≥7.1. Tool/build failure 1, refusal 2. `release-evidence` reads the machine file only. Every verb except build -ReleaseCommit requires nonempty -Config, in a machine-config directory for lanes. MainHost supplies the path after the paired port.

- Except build, stage-adapters and release-evidence, require exactly one -Instance ID or positional port with one matching instance. Before binary access require physical launcher_root equal to script root, resolving current. Missing or unresolvable root refuses. Only probe waives the ownership comparison for outgoing-release checks.
- `check` verifies selection and binary/receipt without starting. `start` never builds. Missing binary, unreadable or wrong-key receipt, Cargo.lock or binary SHA mismatch → refuse. Release also requires receipt commit equal to release.json. Rematerialize sealed releases.
- **Build currency** (lane mode, `check` and `start`): refuse, exit 2, unless the receipt commit is known in the lane's repository, `dirty` is false, and no input below differs between that commit and HEAD or the working tree (staged, unstaged, untracked). The one refusal line gives the reason and ends with the lane's exact `build` command. Nothing is built, Git only reads. `stop`, `rebuild-state` and `probe` do not ask, so a stale Observer can still be stopped before its rebuild. Consequence: uncommitted input changes cannot run through this command. Commit them, then build.

| Build input (`$BUILD_INPUTS`) | Reason |
|---|---|
| Crate `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml`, `src/` | What cargo compiles, resolves and selects the toolchain from. `src/` is whole: its `tests.rs` and fixtures are not in the binary, but no file rule proves that, and a rebuild is cheaper than a false "current" |
| Crate `build.rs`, `.cargo/` in the crate and each directory above it in the lane | Absent today. Cargo would use them unasked |
| `dependency_reporting/Invoke-DependencyReport.ps1` | The collector launch contract outside the crate: `collector/launcher.rs` compiles in its interpreter, module and environment names |

Not inputs: Reporter and `database_reporting` Python, `.venv` and the machine file (read at run time), `tests/` and this sheet (never compiled), `Invoke-Observer.ps1` (its build flags are not Observer sources: rebuild by hand after changing them).
- `start`, `stop`, `rebuild-state` pass through binary run, stop and rebuild exits. Stop before rebuild or use in-process recovery. No retry or kill.
- `probe` applies receipt checks, sends status and only opens stop event for SYNCHRONIZE. No signal or writes. Pipe response or extant event → 0 running. Neither or directory absent → 4 absent. Missing state_dir value, other pipe failure or indeterminate event → 5 unknown. Only 4 proves absence. Shared event vector in `src/stop.rs` and `dependency_reporting/tests/test_world_state.py` (`TestLaneCommand*`).

**Two modes**, decided by `release.json` at the root:

| | Lane (no `release.json`) | Release (`release.json`) |
|---|---|---|
| Binary and receipt | `<MachineLocal>\epoptis-observer\<lane key>\bin\` (`<lane key>` = first 12 hex of sha256(lowercase lane root)) | `<release>\os_organism\Epoptis\observer\bin\epoptis-observer.exe` + `epoptis-observer.receipt.json`, ordinary tree files listed in `release.files.sha256` |
| `build` | builds, then stages the adapters (below) | refused, exit 2: a sealed release never builds |
| Language adapters | `<MachineLocal>\epoptis-observer\<lane key>\adapters\<id>\`, by `build` or `stage-adapters` | `<release>\os_organism\Epoptis\observer\adapters\<id>\`, sealed with the tree; `stage-adapters` refused, exit 2 |
| other verbs | receipt checks above, and for `check` and `start` build currency. After a refusal: stop, build, check, start | the same, plus receipt `commit` = `release.json` `commit`; a refusal says "materialize it again", never `run: build` |

Lane build uses offline frozen release target below, RUSTFLAGS and RUSTC_WRAPPER removed, target-specific `CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS=-Clink-arg=/Brepro`, target beside bin, environment restored. Stop running binary first. Verify lock unchanged and --version before promotion. Schema-1 receipt binds crate, version, commit, crate dirty flag, lock and binary hashes, toolchain, target/profile, lane root and UTC build time (exact keys in launcher). Stage pair, move old aside then promote, restore on failed second move. Readers may see absence but no mixed pair.

Materialization step 6c uses build -ReleaseCommit (40 lowercase hex), with -HostCache when the tree pins a host, on extracted tree only, no Git checkout, other verb or machine input. Same flags, clean receipt with supplied commit, temporary target under drive Temp removed on exit.

**Language adapters.** `stage-adapters -Config <file>` copies each package of `../language_adapters/` (its `adapter.json` and executable) beside `adapters\`, starts it once with `--version`, writes `adapter.receipt.json` (package files, host and the `.venv\Scripts\ty.exe` its `tool` names by SHA-256, `ty` with the version it prints; commit and dirty flag as information) and moves it into place; a failure leaves the previous one. No cargo, no change of `bin\` or its receipt. Run it after a change of the package or a new root interpreter or `ty`: until then the adapter is refused as changed. The adapters are no build inputs. The release form stages them before the binary, so a tree without them gets no Observer; it needs the tree's `.venv` and, for a package with a pinned host, `-HostCache <directory>`.

**Pinned host.** `../language_adapters/<host id>-host.json` (closed: `version`, `url`, `zip_sha256`, `file_count`, `exe_sha256`) is the only place that names a distribution; renewing it means changing the pin. The lane command takes the ZIP from `<MachineLocal>\epoptis-observer\cache\<ZIP name of the URL>`, which the lanes share, checks its digest each time and extracts it into the package it stages: one private copy per lane and package, replaced together with it, about 269 MB. A ZIP there with another digest is discarded; a missing one is downloaded once from the pinned URL (`https://`, or `file:///` as an offline mirror) and kept only when its digest is right. This is the only step of `build` and `stage-adapters` that can use the network, and only for a package with a pinned host. When the machine cannot supply the host, that package is not staged and its previous one stays; the Observer and every other package are in place, and the command ends with exit 1 and the reason. No installer, no `PATH` change.

**Pinned host of a release.** Materialize step 6a puts the ZIP into `<ProdRoot>\tools\cache\`, by the same rule as Caddy's: verified in the cache, or exactly one download. `build -ReleaseCommit <commit> -HostCache <that directory>` reads `<ZIP name of the URL>` there and extracts it into the tree's own package before the inventory, so the host's files are listed and sealed like any other. It fetches, changes and discards nothing: without `-HostCache`, without the ZIP or with another one it ends with exit 1 and the reason before the binary is placed, and materialize removes the partial release.

Lane 1 examples, separate operations. Start runs in foreground. Use another terminal for stop. Reserve rebuild for deliberate state loss.

```powershell
pwsh -NoProfile -File D:\Os\Dev_Lane1\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 build -Config D:\Os\Local\machine-config\observer.local.json
pwsh -NoProfile -File D:\Os\Dev_Lane1\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 stage-adapters -Config D:\Os\Local\machine-config\observer.local.json
pwsh -NoProfile -File D:\Os\Dev_Lane1\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 start -Instance lane-1 -Config D:\Os\Local\machine-config\observer.local.json
pwsh -NoProfile -File D:\Os\Dev_Lane1\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 stop 18900 D:\Os\Local\machine-config\observer.local.json
pwsh -NoProfile -File D:\Os\Dev_Lane1\os_organism\Epoptis\dependency_reporting\Invoke-Observer.ps1 rebuild-state -Instance lane-1 -Config D:\Os\Local\machine-config\observer.local.json
```

## How versions are owned

Cargo.toml owns epoptis-observer 0.0.0 (edition 2024, MSRV 1.100, publish=false), nine direct crates and dev tempfile. Own Cargo.lock v4 covers all targets. Keep dependency features minimal. Renew direct versions and lock only through approved Dependency Renewal. No ad hoc cargo update. Crate, wire schema and toolchain versions are independent of Product release identity.

Dependency and toolchain changes need explicit authority in the Work Order (`master.md` §§2.8, 3.2). A toolchain change moves `rust-toolchain.toml` (1.100.0 minimal, rustfmt/clippy/llvm-tools, x86_64-pc-windows-msvc), `tools/rust/tool-pins.toml`, seed pin and Reporter paths together (*Rust rows* in Dependency Reporting). Provisioning owner `tools/Invoke-RustProvision.ps1`. Functional crate changes have no dedicated native Cargo Family. GLOBAL selection does not run Cargo.

## Commands

For a lane build and start use the *Lane command*. The commands below are the qualification set. Run them from `os_organism/Epoptis/observer` (so `rust-toolchain.toml` selects 1.100.0), with `RUSTUP_AUTO_INSTALL=0` (a missing toolchain or component refuses instead of installing), `RUSTC_WRAPPER` unset, and `CARGO_TARGET_DIR` outside the repository and **short** (`observer/.gitignore` ignores `/target/` as a safeguard only): `link.exe` fails with LNK1104 at a 260-character path, and
`cargo llvm-cov` adds a level (`llvm-cov-target`) below `CARGO_TARGET_DIR`. LNK1104 also appears when the executable being relinked is still running (an Observer started from that target directory): stop it, then rebuild.

Use a fresh PowerShell session. Fetch only in authorized cache preparation before offline qualification.

```powershell
$env:RUSTUP_AUTO_INSTALL = '0'
Set-Location D:\Os\Dev_Lane1\os_organism\Epoptis\observer
Remove-Item Env:RUSTC_WRAPPER,Env:RUSTFLAGS -ErrorAction SilentlyContinue
$env:CARGO_TARGET_DIR = Join-Path D:\Temp ([guid]::NewGuid().ToString('N').Substring(0,12))
cargo fetch --locked --target x86_64-pc-windows-msvc
```

With the cache prepared and the same shell settings, run the offline checks.

```powershell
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
# Use a new target for each independent release build.
$env:CARGO_TARGET_DIR = Join-Path D:\Temp ([guid]::NewGuid().ToString('N').Substring(0,12))
cargo build --release --offline --frozen --target x86_64-pc-windows-msvc

cargo test --offline --frozen --target x86_64-pc-windows-msvc
cargo nextest run --offline --frozen --target x86_64-pc-windows-msvc
cargo llvm-cov nextest --summary-only --offline --frozen --target x86_64-pc-windows-msvc
```

Repeat release build in a fresh target and compare executable bytes. Keep CARGO_HOME stable (dependency paths embedded). Separately require offline refusal with empty CARGO_HOME using real RUSTUP_HOME and direct toolchain cargo.exe and rustc.exe paths.

The lane build and the byte comparison link with `CARGO_TARGET_X86_64_PC_WINDOWS_MSVC_RUSTFLAGS=-Clink-arg=/Brepro` (*Lane command*). Set it in PowerShell: Git Bash (MSYS) rewrites `/Brepro` into a Windows path.

The analysis alone: `cargo test --offline --frozen --target x86_64-pc-windows-msvc --lib analysis`, `… --test adapters` and `… --test cli -- source_analysis`. The Python adapter's resolution with the `.venv`'s `ty`, from the lane root with `PYTHONPATH` = lane root: `.venv\Scripts\python.exe -m pytest os_organism/Epoptis/language_adapters/tests -q`.

**cargo fmt EOL trap.** `cargo fmt --all` (write mode) rewrites formatted files with CRLF on this host, while `.gitattributes` pins `*.rs`, `Cargo.toml`, `Cargo.lock`, `rust-toolchain.toml` to `eol=lf`; normalise them back to LF afterwards. `cargo fmt --all -- --check` accepts the LF files.

`cargo fetch --target x86_64-pc-windows-msvc` caches the Windows graph only; lock entries for other platforms (inotify, kqueue, objc2, rustix, wasi …) are locked but not fetched.
