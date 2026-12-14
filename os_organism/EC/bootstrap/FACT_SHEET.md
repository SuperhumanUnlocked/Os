# MainHost Bootstrap — Fact Sheet

**Component:** `os_organism.EC.bootstrap` (`__version__` = `0.1.0-dev`)
**Status:** Active. The code is the fact; where this sheet disagrees, the sheet is the defect.

---

## 1. Purpose and Boundaries

Start the managed MainHost services once, deterministically, with every outcome classified.
This package is the START campaign and the operator CLI (`python -m os_organism.EC.bootstrap`).
The lifecycle verbs `start|status|stop|restart` are owned by `os_organism.EC.mainhost_lifecycle`
(`EC/mainhost_lifecycle/FACT_SHEET.md`); START runs this campaign.

**Managed scope** is exactly six services (`facts.SERVICE_FACTS`): `access`, `router`, `workerbee`,
`m2`, `caddy`, and the optional Epoptis Observer `epoptis` (§9). Out of scope: the ChatGPT tunnel,
the MCP stdio adapters, HelperHost Heavy.

Rules an agent must not "improve":

- **START does not tear down.** A failed campaign leaves running whatever it already started; the
  report names them (`report.living`) with `STOP_HINT = "os stop = stop"`.
- **Panes are diagnosis, not stop.** A pane holds itself open after its service exits (the hold is
  in the pane script). The bootstrap process has no interactive read anywhere; a `Read-Host` here is
  a defect.
- **No resident monitor, watchdog or desired-state loop** in this package.

---

## 2. Entry Points

### The stable addresses

| Address | Runs | Owner |
|---|---|---|
| `<repo>\bin\os.cmd` | `python -P -m os_organism.EC.bootstrap` (lifecycle CLI) | this module (release-level entry; names its release's values literally) |
| `<repo>\bin\os-mcp.cmd` | `python -P -m os_organism.EC.file_service.adapters.mcp_adapter` | S1 Access; same wrapper shape |
| `<ProdRoot>\os.cmd` | forwarder into `<ProdRoot>\current` (below) | release tooling (`tools/release/os.cmd`); first copy placed and pinned by the operator (`tools/release/README.md`, *Operator pin of `os.cmd`*); `materialize.ps1` installs it only when absent (`-ForceForwarder` replaces it) |

Callers bind to the path (`<ProdRoot>\os.cmd`, a dev lane `<LaneRoot>\bin\os.cmd`), never to an
interpreter, module spec or drive letter. There is no package-level entry under `os_organism/`. A
caller may set `OS_ENTRY_NAME` so a wrapper refusal names the entry the operator typed (read once,
cleared, never inherited).

**The forwarder `<ProdRoot>\os.cmd`** (`tools/release/os.cmd`):

- sets `OS_ORGANISM_INSTANCE_DIR` and `GEPETTO_INSTANCE_DIR` to `<ProdRoot>\instance` (configuration
  only; it grants no production authority — that is the release manifest plus the active `current`,
  `os_organism/persistence/FACT_SHEET.md`). The release entry cannot derive it: cmd resolves `..`
  textually through the `current` junction;
- routes by the first argument:
  - `mcp` or `"mcp"` (any case) → `current\bin\os-mcp.cmd`, that one argument removed, the rest
    forwarded as typed;
  - `release` or `"release"` (any case) → `pwsh -NoProfile -File
    current\tools\release\release-entry.ps1 -ProdRoot <ProdRoot> <rest>` (`tools/release/README.md`,
    *release: the host entry*);
  - anything else (including an unbalanced `"mcp`) → `current\bin\os.cmd` with the whole line;
- a missing target is exit 2 on stderr, no fallback. Nothing is written to STDOUT (it is the MCP
  client's JSON-RPC stream on `mcp`). No `call` (it would double carets and re-expand `%`); the
  target's exit code is returned unchanged.

### Wrapper contract (`bin\os.cmd`, `bin\os-mcp.cmd`)

No verbs of its own: everything after the entry name is forwarded verbatim; the module's exit code
is returned unchanged. It decides only whether the entry is mechanically usable; each refusal is
exit `2` with a message on stderr:

| # | Check | Why this form |
|---|---|---|
| 0 | the physical directory of the entry resolves | walks up its own directory; only if a component is a junction/dir symlink does Windows PowerShell (stdin from NUL) resolve the links, so a start through `<ProdRoot>\current` runs the release the junction names now. Failure refuses; the textual path is never the fallback |
| 1 | `<repo>\pyproject.toml` exists | tracked, root-unique marker |
| 2 | `<repo>\.venv\Scripts\python.exe` exists | environment provisioned |
| 3 | that path is not a directory (`%%~aI` does not start with `d`) | `if exist "…\"` also answers yes for a FILE reached through a junction |

`<repo>` = one level above the entry, so the wrapper works from any CWD, shell or shortcut
(including `C:\Windows\System32`). It exports `PYTHONPATH=<repo>`, `OS_ORGANISM_ROOT=<repo>\os_organism`
(§3) and `PYTHONDONTWRITEBYTECODE=1` (a release is sealed/precompiled), clears its helper variables,
and runs `python -P -m …`: plain `-m` puts the CWD ahead of `PYTHONPATH`, so a CWD holding an
`os_organism` package would shadow this root. Every `python -m` child of the bootstrap runs with
cwd = the code root for the same reason.

### Boot stops before any lock (START and RESTART)

The productive composition asks two probes before the lifecycle lock; either stop prints its reason
to stderr and exits `1` — nothing locked, stopped or spawned:

1. **Release identity** (`probes.check_release_identity`, 60 s): no `release.json` beside the code →
   dev checkout, boot on (no process). Otherwise `python -m os_organism.persistence release-identity`
   must exit 0 **with** the `release | OK |` line; anything else (INVALID line, other exit, no OK
   line, timeout, missing interpreter, exception) → `os: boot stopped -- the release identity of this
   root could not be proven (R-3); …`. The `production=` field is not read here.
2. **Productive state root** (`probes.check_productive_root`, 60 s): no `release.json` → boot on.
   Otherwise a child asks `persistence.state_root.productive_root_problem()`; exit 0 with
   `state-root | OK |` boots on (this covers rehearsals, inactive releases and a valid marked root);
   the `state-root | REFUSED |` line or anything else → `os: boot stopped -- the active production
   release may not use its configured state root (absent, or no valid marker of its own; …)`. So a
   start never creates `log` under an absent state root.

What a non-production release may then touch is decided by the persistence guard (§5, *Marked
productive state root*).

### CLI verbs

```
os start [--service <id>] [--release]
os status [--service <id>]
os stop [--service <id>]
os restart [--service <id>] [--release]
os --help
os lane-provision <args>
```

Default scope is the six managed services. `--service` takes exactly one identity; unknown
identities, extra arguments, `--force` (there is none) and a second `--release` exit 2. `--help`
takes no argument and exits 0. Dispatch is hand-written (`__main__.parse_argv`), not `argparse`;
the CLI calls `MainHostOperations.run` and returns `OperationResult.exit_code`.

`--release` (START/RESTART only, once, any position after the verb) runs the mutating DB preflight as
`preflight --release`: a planned snapshot/seed restore is not executed, the DB is reported with its
`recover --db <n>` command, and the start ends `FAILED(PREFLIGHT_FAILED)` with nothing spawned. It
travels as argv only (`run_campaign(release=)` → `default_runtime(release=)` →
`default_persistence(release=)`).

`lane-provision` is **not a lifecycle verb**: dispatched before `parse_argv`, it runs
`[sys.executable, "-m", "os_organism.persistence", "lane-provision", <args>]` with cwd = code root,
passes every argument unchanged, lets the child write to this process's stdout/stderr and returns its
exit code. Only a child that cannot be started is exit `1` (one `os:` line). No release check, lock,
preflight, start, probe or log rotation runs. Options, output and refusals:
`os_organism/persistence/FACT_SHEET.md`, *Lane provision*.

### Exit codes

| Code | START/RESTART | STOP | STATUS |
|---|---|---|---|
| `0` | required scope READY | every scoped service STOPPED | all READY or STOPPED |
| `3` | DEGRADED_USABLE; RESTART also when an isolated member was not stopped | only isolated members not stopped/untouched (`ISOLATED_NOT_STOPPED`) | BLOCKED, no CONFLICT/UNKNOWN |
| `1` | failed/refused, incl. a boot stop | any failure/refusal/conflict/unknown of a non-isolated member | CONFLICT/UNKNOWN or observation failure |
| `2` | usage/entry failure | usage/entry failure | usage/entry failure |

`2` belongs to the CLI and the wrappers; lifecycle terminals come from `OperationResult.exit_code`.

---

## 3. Configuration

**Loader only.** Config is read exclusively through `os_organism.config.loader` (import identity
`os_organism.config.loader`). This package owns no ENV precedence, defaulting or config semantics
(`os_organism/config/FACT_SHEET.md`). `probes.load_config_safely()` returns a typed `RuntimeConfig`
or a named config error; unexpected exceptions cross to the internal-failure boundary.

### `OS_ORGANISM_ROOT` is the BundleRoot, not the repo root

```
PYTHONPATH       = <repo>                e.g. <LaneRoot>
OS_ORGANISM_ROOT = <repo>\os_organism    e.g. <LaneRoot>\os_organism
```

The loader requires `config\runtime.json` directly inside `OS_ORGANISM_ROOT`. Exporting the repo
root makes `load_config()` raise; the campaign then fails preflight on `config_loadable` with log and
lock under `crash_log_dir()` (§5) — a failure that looks unrelated to its cause. `_logs_dir()`
always `resolve()`s `paths.logs_dir`, because a shortcut-launched wrapper's CWD is routinely
`C:\Windows\System32`.

### ENV mapping

The required key set is the union of `env_requirements` across `SERVICE_FACTS` — 9 keys, all on
`caddy` (`facts._CADDY_ENV`, the keys the Caddyfile dereferences):
`OS_ORGANISM_ACCESS_HOST` · `OS_ORGANISM_ACCESS_PORT` · `OS_ORGANISM_CADDY_HOST` ·
`OS_ORGANISM_CADDY_PORT` · `OS_ORGANISM_M2_HOST` · `OS_ORGANISM_M2_PORT` · `OS_ORGANISM_ROUTER_HOST` ·
`OS_ORGANISM_ROUTER_PORT` · `OS_ORGANISM_UI_ROOT`. `router` declares none (`facts._ROUTER_ENV`).

Each key resolves via `config.env_registry` `ENV_OVERRIDES[key]` → dotted path → typed config value:
no defaulting, precedence or derivation here. Preflight adds `OS_ORGANISM_CONFIG_FINGERPRINT`
(SHA-256 of the normalized static config). `campaign.export_env` writes only `plan.env_map`, values
unchanged. Every Python child re-hydrates the same sources and verifies the fingerprint; a mismatch
is a named startup failure. Caddy consumes the exported values. Router/runtime-target connectivity
travels in the fingerprinted typed config; the bootstrap exports no Router connectivity ENV and
parses no endpoint URL.

### Derived resolution keys

`facts.with_derived_keys(context)` (pure) adds the keys loader output never carries. Preflight
resolves every fact against `with_derived_keys(config.as_context())` plus `_repo_root`,
`_bundle_root`, `_interpreter`; lifecycle operations and the release flow's services probe
(`tools/release/release-common.ps1`) use the same call. Bare `config.as_context()` cannot resolve
the sixth fact's port.

| Key | Value |
|---|---|
| `_epoptis.port` | `services.caddy.port + 820` (`EPOPTIS_PORT_OFFSET`); no config or ENV key |
| `_epoptis.lane_command` | `<_bundle_root>\Epoptis\dependency_reporting\Invoke-Observer.ps1` (`EPOPTIS_LANE_COMMAND`) |
| `_epoptis.machine_file` | `<paths.machine_config_dir>\observer.local.json` when the instance `runtime.local.json` sets `paths.machine_config_dir` (`os_organism/config/FACT_SHEET.md`), else `""` |

All three always resolve, so the Observer never fails `facts_resolvable`; a missing script, binary,
receipt or machine-file entry is a start-time failure of that optional service. MainHost never reads
the machine file. `""` reaches the lane command as an empty third argument, which it refuses (no
default machine file): with `paths.machine_config_dir` unset the start check refuses (Observer
skipped, START `DEGRADED_USABLE`) and STOP reports `epoptis not stopped: …` beside five stopped
services.

---

## 4. Operating Behavior

### The pipeline

```
probes (impure) -> run_preflight (pure) -> plan (pure) -> apply (impure) -> CampaignReport
```

`plan()` is total and pure (never spawns, touches the OS or calls `exit()`); every impure fact
arrives through `observations.CampaignObservations`.

### Campaign phases (printed as `[*] …` for START/RESTART)

| # | Phase | Emitted by |
|---|---|---|
| 1 | `reading configuration` | `__main__.run_campaign` |
| 2 | `running preflight checks` | `__main__` — runs `-m os_organism.persistence preflight --dry-run` (120 s) |
| 3 | `observing ports and current service state` | `__main__.observe` — skipped when preflight gave no context |
| 4 | `acquiring the campaign lock` | `campaign._apply` — skipped when RESTART already holds the guard |
| 5 | `checking the databases` | mutating `-m os_organism.persistence preflight [--release]` (300 s) |
| 6 | `reconciling device profiles` | `-m os_organism.EC.profiles reconcile --all --json` (600 s) |
| 7 | `checking <service> before its start` — per planned START declaring `launch.start_check` (only `epoptis`) | `campaign._run_start_checks` (`default_start_check`, 60 s) |
| 8 | `starting N service(s)` / `nothing to start; every service is already accounted for` | N excludes refused start checks |
| 9 | `waiting for startup evidence (up to 15s each)` | `DEFAULT_EVIDENCE_TIMEOUT = 15.0`, `DEFAULT_POLL_INTERVAL = 0.5` |

Phase marks (`capture.PhaseMark`) go to `CampaignReport.phases` and `campaign.json` as one timeline.

Order inside `apply` is a constraint: **lock → mutating DB preflight → profile reconcile → ENV export
→ start checks → spawns → bounded evidence waits → report → release**. ENV precedes the Caddy spawn
because the Caddyfile dereferences `OS_ORGANISM_*` at process start. A terminally-failed plan is
answered **before** the lock.

The two persistence runs stay distinct. The dry-run (`probes.collect_persistence_dry_run`) only
informs the plan; exit 0 means every boot-gated DB would boot. It writes nothing of its own, but a
store with sidecars read live (no Windows open-handle probe) can have its `-wal` folded. It proves
neither a seed rebuild, nor a productive store's recovery authority, nor the breaker counter. The
mutating `preflight` runs under the lock; non-zero (timeout/unrunnable = `-1`) is
`FAILED(PREFLIGHT_FAILED)`, nothing spawned.

### The profile reconcile

A subprocess seam, never an import: the campaign holds no `RegistryStore`, deployment binding or
deploy code (`tests/test_campaign_reconcile.py::TestIsolation` checks the import graph). It runs after
the DB preflight (it reads the Registry) and before ENV export and every spawn.

| Exit | `apply` does | Meaning |
|---|---|---|
| `0` | continues | converged |
| `2` | continues; warning `profile reconcile DEGRADED: …` plus a line per client (from the trailing `--json` document) | an absence, not a defect: device offline, host not provisioned, staged row (`PROFILE_COMPLETION_REQUIRED`), or code not the active production release (`NOT_PRODUCTION_ROOT`). Keeps lane, rehearsal and inactive-release boots tolerant |
| `3` | `FAILED(PROFILE_RECONCILE_FAILED)`, nothing spawned | something is wrong: unsupported runtime, name collision, unwritable script column, malformed binding file |
| `-1` / other | same | could not run, or no answer within 600 s (a timeout is not evidence of mere staleness) |

600 s covers generation plus about two clients at `RemoteBudget` 60 s transfer + 180 s activate
each. The `--json` document is read only for the summary; an unparsable shape degrades to its last
line. Exit-class contract: `EC/profiles/FACT_SHEET.md`.

### Observation is cheap on purpose

`observe()` takes a bind **proof** only for `TIME_WAIT > 0 and no listener`, and probes **evidence**
only for ports with a listener (evidence decides only `OWNED_BY_EXPECTED`). Survivors run
concurrently in a `ThreadPoolExecutor`.

| Read | Command, limit | When | Fails closed as |
|---|---|---|---|
| TCP table | `netstat -ano -p TCP`, 30 s | once per observation | every port `unobserved=<reason>` |
| process table | one `Get-CimInstance Win32_Process` via pwsh/powershell, 60 s, cached per process | only when a listener needs an owner | every listener `owner_unknown=<reason>` |

### The campaign lock

`<logs_dir>\bootstrap-campaign.lock` (`guard.LOCK_FILENAME`), JSON, `O_CREAT|O_EXCL`. It is the
lifecycle mutation guard (`mainhost_lifecycle.guard`; `lock.py` re-exports it). One guard serializes
START/STOP/RESTART. Standalone START acquires and releases it; RESTART enters apply with it held and
apply neither reacquires nor releases a caller-owned guard. `lock_path` is on every report.

**Fail-closed identity.** Staleness needs pid **and** `start_marker` (process creation time); no TTL.

| Situation | Result |
|---|---|
| created | acquired |
| holder live (pid live + matching marker) | `FAILED(cause=CONFLICT)` — nothing else touched: no ENV write, DB run, spawn, and never their lock released |
| holder pid absent, or live pid with different marker | cleared once, retried, warning; the next mutation must re-observe |
| holder malformed, or own identity not establishable | `UNKNOWN_LOCK_OWNER`, no reclaim |
| lock file vanished mid-race | retry create |
| file cannot be created (e.g. unwritable dir) | refuse naming the real OS error and path — not contention |

`release()` runs in a `finally` on every terminal outcome of a campaign that acquired the guard, and
never removes a lock that is no longer ours.

**Never `os.kill(pid, 0)` on Windows**: CPython maps signal 0 to `CTRL_C_EVENT`
(`GenerateConsoleCtrlEvent`) and Ctrl+C's the whole console group. A test asserts `os.kill` is never
reached on win32. `process_is_live` reads `sys.platform` per call: win32 `psutil.pid_exists(pid)`
(access denied → live); POSIX `os.kill(pid, 0)` (`EPERM` → live, `ESRCH` → dead). `pid <= 0` and
pids above `2**31-1` answer `False` without raising. `process_start_marker` = `psutil.Process(pid).create_time()`
(Windows only), `""` when unmeasurable; an empty marker classifies the holder unknown, never stale.
`psutil>=6` is a runtime dependency (`pyproject.toml` `[project] dependencies`); the guard imports no
`ctypes`.

### The browser

After the report is printed, a successful START (`SUCCESS`/`DEGRADED`, also one that started zero
services) opens `facts.WORKBENCH_UI` (`http://{services.caddy.host}:{services.caddy.port}/`) unless
`ui.open_browser` is `false`. Failed START, STATUS, STOP and RESTART never open it. A browser that will
not open is a `[!]` warning on stderr, never a failure.

### The `PROCEED` fence

`PROCEED` is an internal planner decision only — never a service state, campaign outcome, persisted,
reported or exposed. `StartPlan.is_terminal` is `False` only for `PROCEED`; `CampaignReport.__post_init__`
raises if handed one. `WAIT_PORT` is likewise a plan action, never a terminal.

---

## 5. Failure and Recovery

### Three vocabularies — do not flatten them

| Level | Values |
|---|---|
| Plan action (per service) | `START` · `WAIT_PORT` · `ALREADY_RUNNING` · `BLOCKED` · `CONFLICT` |
| Service outcome (apply) | `READY` · `ALREADY_RUNNING` · `STARTUP_FAILURE` · `BLOCKED` · `CONFLICT` · `NOT_STARTED` |
| Campaign terminal | `READY` · `DEGRADED_USABLE` · `FAILED(cause)` |

Causes (`planning.CampaignCause`): `NONE · PREFLIGHT_FAILED · CONFLICT · BLOCKED · STARTUP_FAILURE ·
PROFILE_RECONCILE_FAILED · INTERNAL`. `StartPlan.__post_init__` raises `ValueError` unless exactly
`FAILED` carries a cause. The service keeps its finer `BlockReason` (`for_service(...).reason`).

**Exception boundary.** `apply()` wraps `_apply()`: anything escaping is `FAILED(INTERNAL)` with the
lock released. Failures outside apply (config, probes, preflight, runtime construction, the lifecycle
call) become `internal_failure(exc, stage=<verb>)` in `main()`. The operator path never shows a
traceback.

### Marked productive state root

When the instance names a state root carrying `gepetto-productive-state-root.json` and the executing
code is not the active production release (dev checkout, lane, rehearsal, inactive release), the
persistence CLI refuses every store-opening command with `<command> | REFUSED | NOT_PRODUCTION_ROOT | …`
and exit 1 before opening any DB (`os_organism/persistence/FACT_SHEET.md`, productive-state guard).
The campaign stops at the dry-run (`persistence_dry_run` fails → `FAILED(PREFLIGHT_FAILED)`; nothing
locked, spawned or recovered); the mutating preflight refuses the same way. This is a refusal, not a
recovery path; nothing here bypasses it (`tests/test_spawn.py::TestBootPreflightOnAMarkedStateRoot`).

### Startup evidence that answers "not ready"

A non-200 answer does not satisfy evidence. For `m2`, `/health` `200 healthy` is ready (any worker
count); `503 unhealthy` with `registry_error` (`REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`,
`REGISTRY_UNAVAILABLE`) is not ready (`<url> -> HTTP 503`): a freshly spawned M2 still 503 at the end
of the wait is `STARTUP_FAILURE`; an M2 already listening and answering 503 is
`BLOCKED / OWNED_BUT_EVIDENCE_FAILED` — never a second spawn. `m2` is optional, so the campaign is
`DEGRADED_USABLE` (exit 3).

### Diagnosing a pane that never ran

"pane started" is a dispatch claim: `wt.exe` returns 0 once it accepted the request, also for a pane it
then drops (a split too narrow to fit). Every pane script first appends `[pane] running <identity> in
pwsh <PID>` (`spawn.PANE_MARKER`) to the transition log (shared `FileStream`; a write failure shows in
the pane and never stops the service). After the ordinary evidence wait, `_explain_missing_pane` reads
the log tail besides the campaign's own `[bootstrap]` lines:

| Tail | Detail appended to the failed probe |
|---|---|
| service output | nothing: an ordinary startup failure |
| pane marker only | the pane ran but the service wrote nothing before the wait ended |
| nothing | the pane never ran its script; possible reasons: Windows Terminal dropped the pane, or the pane shell/terminal resolved to an App Execution Alias refused from an Explorer or Run-box parent (§7) |

The Windows Terminal window does appear in the failing case; it is the pane's shell that never starts.

### Artefacts and retention

| Artefact | Path | Retention |
|---|---|---|
| Transition log per service | `<logs_dir>\bootstrap\<service>.log` | truncated per campaign (that is the retention) |
| Campaign record (phases, lock path) | `<logs_dir>\bootstrap\campaign.json` | overwritten per campaign |
| Pane scripts | `<logs_dir>\bootstrap\panes\pane-<service>.ps1` | overwritten per campaign |
| Lifecycle lock | `<logs_dir>\bootstrap-campaign.lock` | only while a mutation holds it |

`logs_dir` = config `paths.logs_dir`, always absolute: explicit value, else `<data_dir>\log` when the
instance sets `paths.data_dir` (productive `<state root>\log`), else `<BundleRoot>\var\log` (dev lane).
When config cannot load, the failing campaign writes log and lock under `crash_log_dir()` =
`%LOCALAPPDATA%\Gepetto\log` (system temp off Windows) — never into the checkout or a sealed release.

Caddy's own state (`autosave.json`, `instance.uuid`, `locks/` …) follows `XDG_CONFIG_HOME` /
`XDG_DATA_HOME`, set for the Caddy child only (`facts` `child_state_env`, `campaign.child_env`) to
`<logs_dir>\caddy`, never `%AppData%\Caddy` or the release tree.

Pane scripts tee: output reaches the file and stays live on screen. `capture.tail()` returns the last
`TAIL_LINES = 12` non-empty lines. If `capture.begin()` cannot truncate a log (a live child of a
previous campaign holds it), that service is a classified refusal to start, not a crash.

**Copy the logs before restarting after an incident.** The pane's `[exit] <code>` line is `Write-Host`
only (screen, never the log); a closed pane/tab/window leaves no exit line anywhere, and the next
campaign truncates the transition logs.

---

## 6. Verification

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism/EC/bootstrap -q
```

Evidence families (`<gepetto.devinfraRoot>/os_devinfra/quality/catalog_bootstrap.py`):
`ec_bootstrap.start_decision_core` (triggers `os_organism/EC/bootstrap/**`,
`os_organism/EC/caddy/Caddyfile`, `bin/os.cmd`, `bin/os-mcp.cmd`; whole-tree member, boundary
`complete=True`) and `ec_bootstrap.real_observation_contract` (triggers `lock.py`, `probes.py`,
`spawn.py`; per seam an ORACLE class and a host-guarded `*Live` NON_VACUITY class in
`test_real_observation`, `test_convergence_regression`, `test_preflight`, `test_terminal_launch`,
`test_spawn`). Members and wiring live in that catalog. Tests marked `tier_b` run only in the T3 full
run; T1/T2 plans deselect them.

| Suite | Holds |
|---|---|
| `test_entry_wrappers.py` | wrapper usability checks, MCP stdio purity, shell matrix, CWD independence (incl. a shadowing `os_organism` in the CWD) |
| `test_main.py` | exit-code mapping, verbs, `--service`, `--release` threading, usage errors, `lane-provision` forwarding |
| `test_release_stop.py` | the boot stops of §2 |
| `test_smoke_regression.py` | wrapper exports BundleRoot; `logs_dir` never relative; uncreatable lock names its path |
| `test_convergence_regression.py` | listener-state parse, process-table parse, fail-closed reads, converged stack spawns nothing, held log classified, no traceback, crash-abandoned lock |
| `test_smoke_polish.py` | terminal plan before the lock, browser parity, progress, observe cost |
| `test_terminal_launch.py` | terminal resolution, argv stays a list, missing-pane detail, pane shell never an alias |

**Purity guard.** `test_plan.py::TestPlanProperties::test_the_decision_core_imports_nothing_that_touches_the_machine`
reads `facts.py`, `ports.py`, `planning.py`, `observations.py`, `preflight.py` off disk by name
(renaming one is a `FileNotFoundError`) and fails on any import of `os`, `socket`, `subprocess`,
`shutil`, `pathlib`, `time`, `requests`. `probes.py` is the single sanctioned impure edge of the
decision core. Companion guards: `plan()` never calls `exit()`; no service-name branch outside
`facts.py`.

---

## 7. Material Limits and Traps

- **The WT seam reports `exit_code=None`, always.** `wt.exe` returns as soon as the panes are
  requested; do not invent a code. `DirectSpawner` observes one, for contrast.
- **App Execution Alias (APPEXECLINK) traps.** `wt.exe`/`pwsh` on `PATH` are usually 0-byte reparse
  points (tag `0x8000001B`) resolved by activating a packaged app; activation succeeds from a console
  parent and is refused from an Explorer or Run-box parent, and the visible `PATH` depends on the
  launcher. `spawn.appexeclink_target()` reads the reparse point (`FSCTL_GET_REPARSE_POINT`) and never
  raises. `resolve_terminal()` prefers the packaged executable and falls back to the alias;
  `resolve_shell()` raises `FileNotFoundError` if `pwsh` is absent (a wrong PowerShell edition is the
  worse defect).
- **Never `"powershell.exe"` for a pane or a check.** It would run services under Windows PowerShell
  5.1. The pane shell, the start check and the Observer stop command use a resolved absolute
  PowerShell 7 path; there is no fallback. (Read-only queries may use Windows PowerShell: the wrapper's
  junction resolver in §2, and the process-table read in §4, which takes pwsh or powershell.)
- **`wt.exe` takes an argv list**, never a string through `cmd /c`.
- **ctypes `restype` is not optional.** Default `c_int` truncates a 64-bit `HANDLE`;
  `CreateFileW.restype = wintypes.HANDLE`, and `INVALID_HANDLE_VALUE` is compared as
  `ctypes.c_void_p(-1).value`, never `-1`.
- **`prove_port_usable` does not set `SO_REUSEADDR`** (on Windows it answers a different question than
  the service's own bind).
- **One named Windows Terminal window per instance:** `-w os-organism-<12 hex of
  sha256(normcase(abspath(<logs_dir>)))>` (`spawn.instance_window_name`); positional targets (`0`,
  integers, `new`, `last`) are refused by `windows_terminal_argv`. Production, a rehearsal and a lane
  never share a window; a release switch keeps it.
- **Two tabs, equal panes.** `ServiceFact.pane_group`: tab 1 `core` = router, workerbee, m2; tab 2
  `edge` = access, caddy, epoptis. One `wt` call: per group with members one `new-tab`, then
  `split-pane -V -s (n-i)/(n-i+1)` per further member (`spawn.split_fraction`), then
  `focus-tab --previous` per extra tab. STOP retires a matching childless pane shell; a tab closes with
  its last pane.
- **Pane titles** `<LABEL> [<group>] <Service> :<port>` (`spawn.pane_title`), e.g.
  `PROD [core] Router Service :8000`. `LABEL` (`campaign.instance_label_from`, display only):

  | Code root | `release-identity` answer | `LABEL` |
  |---|---|---|
  | no `release.json` | not asked | `DEV <code-root folder>` |
  | release | OK, `production=True` | `PROD` |
  | release | OK, `rehearsal=True` | `REHEARSAL` |
  | release | OK, both `False` (inactive) | `DEV <tag>` |
  | release | no OK line / failure | `DEV <folder>` |

- **Naming a new module can cost a GLOBAL gate.** The evidence planner raises `STRUCTURAL_EXPANSION`
  for path components or stems matching `adapter(s) · contract(s) · provider(s) · route(s)`; check
  `<gepetto.devinfraRoot>/os_devinfra/quality/planner.py` first. A nested `conftest.py` is global test
  infrastructure unless `planner._contained_conftest_owner` contains it; shared builders live in
  `tests/support.py`.

---

## 8. Module Map

| Module | Purity | Role |
|---|---|---|
| `facts.py` | pure | service knowledge as data (`SERVICE_FACTS`, `KNOWN_IMAGES`, derived keys) |
| `observations.py` | pure | the injection boundary |
| `ports.py` | pure | port classifier, `judge_owner` |
| `preflight.py` | pure | prerequisite verdict incl. the ENV map |
| `planning.py` | pure | plan generation, campaign verdict, enums |
| `probes.py` | impure | sanctioned read-only edge: ports, bind proof, evidence, config, dry-run, boot stops, image/receipt facts |
| `campaign.py` | impure | `apply()` and the productive seams (`default_runtime`, persistence, reconcile, start check, label) |
| `spawn.py` | impure | pane seams, alias resolution |
| `lock.py` | impure | re-export of the lifecycle guard |
| `capture.py` | impure | transition logs, phase marks, `campaign.json` |
| `report.py` | pure | `CampaignReport`, exit-code authority, `render()` |
| `__main__.py` | impure | operator CLI; owns no decision the above own |

Main callables: `plan(*, preflight, observations, facts=None)` → `StartPlan`;
`run_preflight(*, environment, config, persistence, config_error="", facts=None, spark_warning=None)`
→ `PreflightResult`; `classify_port(observation, signature, proof=None, *, installation=None)`;
`judge_owner(holder, parent, signature, installation, receipt=None)` → `(Membership, str)`;
`apply(plan, runtime, *, facts=None)` → `CampaignReport`;
`default_runtime(*, logs_dir, interpreter, evidence_probe, spawner=None, release=False)` → `Runtime`;
`internal_failure(exc, *, runtime=None, stage="campaign")`. `Runtime` bundles every impure seam
(`spawner`, `evidence_probe`, `persistence`, `profile_reconcile`, `environ`, `clock`, `sleep`, `lock`,
`start_check`, `progress`, …); `start_check=None` runs no check, so a test world spawns exactly what it
plans.

### Quick example

```python
from os_organism.EC.bootstrap import probes, run_preflight, plan
from os_organism.EC.bootstrap.observations import CampaignObservations

config, err = probes.load_config_safely()
result = run_preflight(
    environment=probes.observe_environment(config),
    config=config,
    config_error=err,
    persistence=probes.collect_persistence_dry_run(),
    spark_warning=probes.spark_warning(),
)
start = plan(preflight=result, observations=CampaignObservations(ports={}))
print(start.verdict.value, start.cause.value,
      [(s.identity, s.action.value) for s in start.services])
```

---

## 9. Reference Tables

### Managed service set

| Identity | Launch | Port key | Evidence | Required | Tab |
|---|---|---|---|---|---|
| `access` | `-m os_organism.EC.file_service.adapters.http_adapter` | `services.access.port` | `URL /health` | **yes** | `edge` |
| `router` | `-m uvicorn os_organism.EC.router.service:app --host … --port …` | `services.router.port` | `URL /api/health` (200 = process liveness only; not a readiness contract) | **yes** | `core` |
| `workerbee` | `-m os_organism.EC.workerbee.http_adapter` | `services.workerbee.port` | `URL /health` | no | `core` |
| `m2` | `-m os_organism.M2.service` | `services.m2.port` | `URL /health` (503 = not ready, §5) | no | `core` |
| `caddy` | `{paths.caddy_bin} run --config {paths.caddyfile}` | `services.caddy.port` | `URL /` (`WORKBENCH_UI`; no Access prerequisite) | **yes** | `edge` |
| `epoptis` | `{_epoptis.lane_command} start {_epoptis.port} {_epoptis.machine_file}` | `_epoptis.port` (§3) | `URL http://127.0.0.1:<port>/health` | no | `edge` |

Port values per instance: `os_organism/config/FACT_SHEET.md` (runtime.json Keys).

### `epoptis`

Optional: its failure leaves START `DEGRADED_USABLE` (exit 3); `start --service epoptis` that fails is
exit 3 too. The pane runs `Invoke-Observer.ps1 start <port> <machine file>` in the pane's pwsh; port
and machine file are positional (the pane script quotes every argument, and a quoted `-Port` would
arrive as a value). The lane command verifies the build receipt, so MainHost never builds.

- **Owner signature** `epoptis-observer.exe`, through the port's listener; no PID record. A lane's
  Observer runs from machine-local state outside the lane and is owned only when the receipt beside
  the running binary names this lane as `lane_root` and carries that binary's sha256; otherwise
  `OWNER_UNKNOWN`. A running owned Observer with `/health` 200 is `ALREADY_RUNNING` (no second pane).
  The evidence GET sends exactly one `Host: 127.0.0.1:<port>`, no `Origin`, no nonce, which the
  Observer's request gate accepts; `/health` answers 200 in every readiness state.
- **`launch.start_check`** `{_epoptis.lane_command} check {_epoptis.port} {_epoptis.machine_file}` runs
  before spawn (`pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File …`, windowless, 60 s).
  A refusal (no machine file, no instance entry with that port, an instance whose `launcher_root` is
  not this code tree, no binary, refused receipt) gives `[BLOCKED] … -- START_CHECK_REFUSED` with the
  check's last line; no pane, no evidence wait.
- **Machine-file prerequisites.** Production needs `paths.machine_config_dir` in
  `<ProdRoot>\instance\runtime.local.json` and an instance entry `production` in
  `<machine-config>\observer.local.json` (port 8900 = Caddy 8080 + 820, `launcher_root`
  `<ProdRoot>\current`, `state_dir` `<data_dir>\epoptis\observer`), written by the operator outside
  every release; MainHost never reads or writes it. Without the key every production START reports
  `[BLOCKED] epoptis -- START_CHECK_REFUSED` (`no machine file: …`); without the entry
  `port 8900: no instance in … has this port`. Either way START is `DEGRADED_USABLE` and the release
  tools' fence refuses every cut-over (`tools/release/README.md`, *Fence*). A dev lane needs both the
  same way (Caddy port + 820), with the lane root as `launcher_root`.
- An Observer that refuses after start (another live Observer holds the state: exit 3; port taken:
  exit 1) shows only as missing evidence; its `STARTUP_FAILURE` detail ends `last output: <line>`.
  A port held by a foreign/unidentifiable owner follows the ordinary optional `CONFLICT`/`BLOCKED` path.
- **`lifecycle.stop_command`** `{_epoptis.lane_command} stop {_epoptis.port} {_epoptis.machine_file}`:
  the Observer's orderly stop — 0 stopped, 4 not running, 5 not ended within 30 s, 1 error, 2 refused.
  It never kills. STOP runs it instead of CTRL_BREAK (`win_process.stop_with_command`, pwsh 7,
  windowless, `STOP_COMMAND_TIMEOUT_SEC` = 45 s). With no listener it still runs once (exit 4 = nothing
  to do; nothing forced). With a verified listener leaf still present 3 s after the command, the leaf
  is forced by `terminate_if_same` only after the identity/ownership recheck and only while it still
  listens. STOPPED needs exit 0 or 4, the listener gone, and the port exclusive-bind reusable; a leaf
  forced after exit 5 is gone but not STOPPED.
- **`lifecycle.isolated`** (only here; requires `bootstrap_required=False`): STOP and RESTART never let
  the Observer hold the others. Foreign/unverifiable evidence on its port → Observer `UNTOUCHED` and
  named, scope not refused. Not stopped → others STOPPED, STOP `DEGRADED` (`ISOLATED_NOT_STOPPED`,
  exit 3). RESTART starts the others regardless and the Observer follows the START rules; START READY
  with the Observer not stopped is `DEGRADED` (exit 3). Non-isolated members keep every refusal.

### Port classes

| Class | Condition | Final? |
|---|---|---|
| `UNOBSERVED` | the TCP table could not be read | yes |
| `OWNER_UNKNOWN` | process table unreadable, or `judge_owner` = `UNKNOWN` | yes |
| `OWNED_BY_EXPECTED` | listener AND `judge_owner` = `OWNED` | yes |
| `FOREIGN_CONFLICT` | listener, `judge_owner` = `FOREIGN` | yes |
| `TRANSIENT_CANDIDATE` | TIME_WAIT > 0, no listener, no proof | **no** |
| `FREE` | no listener and no TIME_WAIT, or a candidate with `proof.usable=True` | yes |
| `TEMPORARILY_UNAVAILABLE` | proof failed, or observation absent | yes |

**An observation not made is not a free port.** `UNOBSERVED`/`OWNER_UNKNOWN` spawn into, stop and
adopt nothing on that port: a required service ends START/RESTART `FAILED(BLOCKED)` (exit 1), an
optional one `DEGRADED_USABLE` (exit 3). The lifecycle reads `UNOBSERVED` as INDETERMINATE and
`OWNER_UNKNOWN` as ALIVE + UNVERIFIED: STATUS `UNKNOWN` (exit 1), STOP/RESTART refuse naming the failed
read (an isolated member is left untouched instead). Acting on `TRANSIENT_CANDIDATE` without a proof
reintroduces the TIME_WAIT race.

**Ownership** (`ports.judge_owner`, shared by start, status and stop) is service identity **and**
installation membership. The signature (case and slash folded, both package layouts `os_organism` /
`Gepetto`) must sit on the port holder or its **direct parent** (the venv launcher), the parent counting
only with a proven relation (its pid is the holder's parent pid and it started no later). The carrier's
**real executable** (CIM `ExecutablePath` / psutil `exe()`, junctions resolved; never argv0) must be a
known image of this installation: `<tree>\.venv\Scripts\python.exe` for a module signature,
`<tree>\<package>\EC\caddy\runtime\caddy.exe`, `<tree>\<package>\Epoptis\observer\bin\epoptis-observer.exe`
(`facts.KNOWN_IMAGES`). `<tree>` = a materialized release (`release.json`, directly under
`<ProdRoot>\releases`, so a sibling release of the same ProdRoot is owned) or the lane's code root. Any
other path is `FOREIGN`; unreadable executable, unproven parent without another carrier, missing
installation or failed receipt is `UNKNOWN`. STOP re-proves pid, start time, executable and parent on
live facts before ending a process (`StopHooks.image_of`/`receipt_of`, filled by `MainHostOperations`
from `probes.image_facts`/`probes.membership_receipt`).

### Plan actions

| Port class / condition | Action |
|---|---|
| `FREE` | `START` |
| `TRANSIENT_CANDIDATE` | `WAIT_PORT` |
| `TEMPORARILY_UNAVAILABLE` | `BLOCKED` / `PORT_STILL_UNAVAILABLE` |
| `FOREIGN_CONFLICT` | `CONFLICT` / `FOREIGN_OWNER` |
| `UNOBSERVED` | `BLOCKED` / `PORT_UNOBSERVED` |
| `OWNER_UNKNOWN` | `BLOCKED` / `OWNER_UNKNOWN` |
| `OWNED_BY_EXPECTED`, evidence satisfied, `evidence_requires` all `ALREADY_RUNNING` | `ALREADY_RUNNING` |
| `OWNED_BY_EXPECTED`, evidence failed or absent | `BLOCKED` / `OWNED_BUT_EVIDENCE_FAILED` |
| `OWNED_BY_EXPECTED`, `evidence_requires` not evaluable | `BLOCKED` / `EVIDENCE_NOT_EVALUABLE` |
| a `depends_on` entry not `START`/`ALREADY_RUNNING` | `BLOCKED` / `DEPENDENCY_NOT_SATISFIED` |
| in apply: declared `launch.start_check` refused | `BLOCKED` / `START_CHECK_REFUSED` |

Other `BlockReason` values: `PREFLIGHT_FAILED`, `DEPENDENCY_CYCLE`, `UNRESOLVABLE_FACT`. Absent evidence
is not success: `OWNED_BY_EXPECTED` without an evidence observation is `BLOCKED`.

### Verdict precedence (in order)

| # | Condition | Verdict | `cause` |
|---|---|---|---|
| 1 | preflight failed | `FAILED` | `PREFLIGHT_FAILED` |
| 2 | any required service `CONFLICT` | `FAILED` | `CONFLICT` |
| 3 | any required service `BLOCKED` | `FAILED` | `BLOCKED` |
| 4 | any service `START` or `WAIT_PORT` | `PROCEED` | `NONE` |
| 5 | all required running, some optional not | `DEGRADED_USABLE` | `NONE` |
| 6 | all running | `READY` | `NONE` |

`STARTUP_FAILURE` and `PROFILE_RECONCILE_FAILED` come from apply only.

### Preflight checks

| Check | Fails when |
|---|---|
| `bundle_marker` | `config/runtime.json` not under the bundle root |
| `interpreter` | interpreter path missing |
| `caddy_binary` / `caddyfile` | `paths.caddy_bin` / `paths.caddyfile` not a file |
| `windows_terminal` | `wt.exe` not on PATH |
| `config_loadable` | `load_config()` raised |
| `persistence_dry_run` | dry-run exit ≠ 0 (incl. `NOT_PRODUCTION_ROOT`), or not executed |
| `env_derivable` | a required `OS_ORGANISM_*` has no `ENV_OVERRIDES` entry or no value |
| `facts_resolvable` | a fact placeholder (port, launch target/args, owner signature, evidence, stop command; not the start check) does not resolve |
| `spark_provisioning` | never fails; carries the loader's warning into the report |

A failed preflight returns an empty `env_map` and `context`; the campaign is answered without observing.

---

## 10. Dependencies

**Requires:** Python stdlib, `psutil` (via the guard), `os_organism.config` (`loader`, `models`,
`errors`, `env_registry`), `os_organism.EC.mainhost_lifecycle` (`guard`, `operations`, `report`).
`os_organism.persistence` (dry-run, release identity, state-root probe, mutating preflight, pane label,
`lane-provision`) and `os_organism.EC.profiles` (reconcile) are invoked as subprocesses, never imported.

**Used by:** `bin/os.cmd`, reached in production through `<ProdRoot>\os.cmd`. The operator start
contract is this sheet (§2) with `tools/release/README.md` (*Golden Path entries*).
