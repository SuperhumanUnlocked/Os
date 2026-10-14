# MainHost Bootstrap — Fact Sheet

**Component:** Gepetto.EC.Bootstrap
**Fact Sheet Version:** v1.3.0
**Describes Code Version:** v0.1.0-dev (`__version__`) · **Verified against:** `df95f5c7` (BL-162: release-root start, R-3 identity stop, state-root logs, instance-bound windows and pane titles)
**Last Updated:** 2026-10-14
**Maintainer:** Mirko Kubin
**Status:** Active — decision core, apply, entry wrappers and operator CLI all delivered. The legacy PowerShell launcher no longer exists.

This sheet is written for an agent arriving cold. Everything below is stated
from the delivered code, not from the concept it was built against. Where the
two ever disagree, the code is the fact and this sheet is the defect.

---

## 1. Purpose and Boundaries

Start the five managed Workbench services **once**, deterministically, with
every outcome classified. This package is START campaign machinery. Operator
lifecycle verbs `start|status|stop|restart` are owned by
`Gepetto.EC.mainhost_lifecycle` and exposed through `gepetto.cmd`.

**Managed scope (D6)** is exactly five services: `access`, `router`,
`workerbee`, `m2`, `caddy`. Out of scope by rule (P7): the ChatGPT tunnel and
the MCP stdio adapters (`external_1`, `external_2`). HelperHost Heavy is a
separate lifecycle scope.

**Lifecycle authority exists.** `gepetto stop` / `gepetto restart` /
`gepetto status` are the operator control surface. Window-close is not the
lifecycle mechanism and is not supervision. This package still does not
contain a resident monitor, watchdog, or desired-state loop.

Consequences an agent must not "improve":

- **START does not tear down.** A failed start campaign leaves running
  whatever it already started. The report names those services
  (`report.living`) and `STOP_HINT = "gepetto stop = stop"`.
- **Panes are diagnosis, not stop.** Panes may hold themselves open after a
  service exits so output stays readable. The bootstrap process itself
  contains **no** interactive read anywhere; a `Read-Host` in the bootstrap
  would be the legacy defect returning.
- **No resident monitor.** Do not grow a mini-monitor inside this package.

---

## 2. Entry Points

### The stable addresses (D1/D7)

| Address | Runs | Owner |
|---|---|---|
| `<repo>\Gepetto\bin\gepetto.cmd` | `-m Gepetto.EC.bootstrap` (lifecycle CLI) | **Gepetto.EC.Bootstrap** entry; verbs owned by MainHost lifecycle |
| `<repo>\Gepetto\bin\gepetto-mcp.cmd` | `-m Gepetto.EC.file_service.adapters.mcp_adapter` | S1 Access (adapter); shares the wrapper shape |
| `<ProdRoot>\gepetto.cmd` (production: `D:\Gepetto_Prod\gepetto.cmd`) | forwarder: `mcp` → `current\Gepetto\bin\gepetto-mcp.cmd <args without mcp>`, every other verb → `current\Gepetto\bin\gepetto.cmd %*` | release tooling (`tools/release/gepetto.cmd`, installed by `materialize.ps1`) |

**Production start (BL-162).** A production host starts through the forwarder,
the one file that knows the ProdRoot layout: it sets
`GEPETTO_INSTANCE_DIR=<ProdRoot>\instance` (configuration placement only) and
calls the release wrapper through the `current` junction. It prints nothing on
any path — STDOUT belongs to the MCP client's JSON-RPC stream on the `mcp`
verb — and returns the wrapper's exit code unchanged. The release wrapper
carries no instance-dir logic: cmd resolves `..` textually through a junction,
so the forwarder is the only place that can name `<ProdRoot>\instance`.

**D7 — location is not ownership.** The wrappers sit under `Gepetto/bin/`, not
under `Gepetto/EC/bootstrap/`, because AC2 requires the external address never
to follow module layout. `gepetto.cmd` is nevertheless owned by this module.
Callers bind to *that path* and never to an interpreter, a module spec, or a
worktree drive letter.

### Wrapper contract

The wrapper adds **no verbs of its own (F4)**: everything after the wrapper
name is forwarded verbatim to the module, and the module's exit code is
returned unchanged. The one decision it owns is **AC6(a)** — is the entry
mechanically usable — as three checks, each exiting `2` on stderr:

| # | Check | Why this form |
|---|---|---|
| 1 | `%GEPETTO_REPO%\pyproject.toml` exists | the tracked, root-unique marker that also makes `Gepetto.*` importable |
| 2 | `%GEPETTO_REPO%\.venv\Scripts\python.exe` exists | the environment is provisioned |
| 3 | that path is **not** a directory (its `%%~aI` attributes do not start with `d`) | the trailing-backslash idiom (`if exist "…\"`) also answers yes for a FILE reached through a junction, which refused every start through `<ProdRoot>\current` (BL-162 AP-3) |

`GEPETTO_REPO` is derived as `%~dp0..\..` normalised through `%%~fI`, so the
wrapper is correct from any CWD, any shell, a desktop shortcut, or
`C:\Windows\System32`. It is unset before the child runs — internal only.
The wrapper sets `PYTHONDONTWRITEBYTECODE=1`: a release root is sealed
(precompiled at materialization), and a dev checkout gains nothing from a
second, unsealed bytecode copy.

**R-3 identity stop (BL-162 AP-2).** Before START or RESTART takes the
lifecycle lock, the productive composition runs
`probes.check_release_identity()`: no `release.json` beside the code → a dev
checkout, boot on; a manifest proven by `python -m Gepetto.persistence
release-identity` (exit 0 with the OK line) → boot on; anything else (invalid
manifest, failed probe, timeout) → `gepetto: boot stopped -- the release
identity of this root could not be proven (R-3)` and exit 1, with nothing
locked, stopped or spawned.

### CLI verbs

```
gepetto start [--service <id>]
gepetto status [--service <id>]
gepetto stop [--service <id>]
gepetto restart [--service <id>]
gepetto --help
```

Default scope is the five managed services. Unknown identities and invalid
arguments exit 2. There is no `--force`. Dispatch is hand-written, deliberately
**not** `argparse`. The CLI invokes `MainHostOperations` and returns
`OperationResult.exit_code`.

### Exit codes (D7)

| Code | START/RESTART | STOP | STATUS |
|---|---|---|---|
| `0` | required scope READY | every scoped service STOPPED | all scoped states determinate READY or STOPPED |
| `3` | DEGRADED_USABLE | n/a | one or more BLOCKED, no CONFLICT/UNKNOWN |
| `1` | failed/refused | any scoped failure/refusal/conflict/unknown | CONFLICT/UNKNOWN or observation failure |
| `2` | usage/entry failure | usage/entry failure | usage/entry failure |

`2` stays on the CLI/wrapper side for argv the entry cannot use, matching the
wrapper's AC6(a) check. Lifecycle terminals are single-sourced on
`OperationResult.exit_code`.

---

## 3. Configuration

**AC8 — loader only.** Config is read exclusively through
`Gepetto.config.loader` (import identity `Gepetto.config.loader`, never
`config.loader`). This package owns no ENV precedence, defaulting, or config
semantics. `probes.load_config_safely()` returns typed `RuntimeConfig` or a
named config error; unexpected incidental exceptions cross to the campaign
internal-failure boundary instead of being mislabeled as config verdicts.

### `GEPETTO_ROOT` is the BundleRoot, not the repo root

This is the trap that cost a whole smoke campaign (AP-4 Addendum C). They are
different directories:

```
PYTHONPATH   = <repo>            e.g. D:\Gepetto_Os
GEPETTO_ROOT = <repo>\Gepetto    e.g. D:\Gepetto_Os\Gepetto
```

The loader treats `GEPETTO_ROOT` as an override for its marker walk and
requires `config\runtime.json` **directly inside it**. Exporting the repo root
there makes `load_config()` raise; the logs directory then falls back to a
relative path, and the resulting unwritable lock was reported to the operator
as a *lock conflict* — a failure two steps away from its cause.
`_logs_dir()` calls `resolve()` for exactly this reason: a relative answer
becomes a lock path under whatever directory the operator happened to be in,
and a shortcut-launched wrapper is routinely in `C:\Windows\System32`.

### L3 ENV mapping

The required key set is the union of the declared `env_requirements` across
`SERVICE_FACTS` — currently **10 keys**: nine on `caddy` plus one on `router`.

| Owner | Keys |
|---|---|
| `caddy` (`facts._CADDY_ENV`, 9) | `GEPETTO_ACCESS_HOST` · `GEPETTO_ACCESS_PORT` · `GEPETTO_CADDY_HOST` · `GEPETTO_CADDY_PORT` · `GEPETTO_M2_HOST` · `GEPETTO_M2_PORT` · `GEPETTO_ROUTER_HOST` · `GEPETTO_ROUTER_PORT` · `GEPETTO_UI_ROOT` |
| `router` (`facts._ROUTER_ENV`, 0) | none; connectivity travels in the fingerprinted typed config |

Each key resolves via `Gepetto.config.loader.ENV_OVERRIDES[key] -> dotted path
-> typed config projection`. **No defaulting, no precedence logic, no derivation.**
Preflight also adds `GEPETTO_CONFIG_FINGERPRINT`, the SHA-256 identity of the
deterministically normalized static config. `campaign.export_env` writes only
the keys in `plan.env_map`, values unchanged;
it invents nothing. The legacy launcher's habit of re-parsing a host out of an
endpoint URL was a *second ENV-semantics authority* and is not reproduced here.

Every Python child independently hydrates the same sources and verifies the
campaign fingerprint before productive config use. Caddy does not rehydrate;
it consumes values derived from that same typed snapshot. A mismatch is a
named startup failure; there is no snapshot store, lock, IPC authority, or
persistent copy.

Runtime-target connectivity is part of the same fingerprinted static config
hydrated by every campaign participant. Bootstrap exports no Router
connectivity ENV and introduces no endpoint parsing or alternate authority.

---

## 4. Operating Behavior

### The pipeline

```
probes (impure) -> run_preflight (pure) -> plan (pure) -> apply (impure) -> CampaignReport
```

`plan()` is total and pure: it never spawns, never touches the OS, never calls
`exit()`. Every impure fact it consumes arrives through
`observations.CampaignObservations`, which is the injection boundary.

### Campaign phases (the operator sees each as `[*] …`)

| # | Phase | Emitted by |
|---|---|---|
| 1 | `reading configuration` | `__main__.run_campaign` |
| 2 | `running preflight checks` | `__main__` — the slow one; it runs the persistence dry-run as a subprocess |
| 3 | `observing ports and current service state` | `__main__.observe` — skipped when preflight produced no context |
| 4 | `acquiring the campaign lock` | `campaign._apply` |
| 5 | `checking the databases` | `campaign._run` — the **mutating** `-m Gepetto.persistence preflight` |
| 6 | `reconciling device profiles` | `campaign._run` — `-m Gepetto.EC.profiles reconcile --all --json` (BL-050 AP-3) |
| 7 | `starting N service(s)` / `nothing to start; every service is already accounted for` | `campaign._run` |
| 8 | `waiting for startup evidence (up to 15s each)` | `campaign._run` (`DEFAULT_EVIDENCE_TIMEOUT = 15.0`, `DEFAULT_POLL_INTERVAL = 0.5`) |

Phase marks (`capture.PhaseMark`: name, wall-clock, elapsed) are carried onto
`CampaignReport.phases` and written into `campaign.json`. One recorder spans
the CLI and apply halves, so the record is one timeline rather than two that
cannot be compared.

Order inside `apply` is a constraint, not a preference: **lock → mutating DB
preflight → profile reconcile → ENV export → spawns → bounded evidence waits →
report → release**. ENV must precede the Caddy spawn (P5) because the Caddyfile
dereferences `GEPETTO_*` at process start. Caddy's startup evidence is a direct
`URL` of `WORKBENCH_UI` (`/`) — the static Workbench HTTP entrypoint. Access
keeps its own independent `/health` evidence. A terminally-failed plan is
answered **before** the lock is taken (L1, v1.4).

### The profile reconcile (BL-050 AP-3 WO-3-B3)

`runtime.profile_reconcile` is a subprocess seam, not an import, and that is
the design rather than an implementation detail: the campaign holds **no**
`RegistryStore`, no deployment binding and no deploy code (concept D5/R17), and
a process boundary is the only way to guarantee that instead of merely
intending it. `tests/test_campaign_reconcile.py::TestIsolation` asserts it
against the import graph.

Its position is bounded on both sides. It runs **after** the DB preflight
because it reads the Registry, and running it against databases that just
failed their preflight would report a fault that is really the preflight's. It
runs **before** ENV export and every spawn, because a service coming up against
profiles the devices do not have is exactly the divergence the step closes.

Exit classes are the whole interface (R17), and the branch on them is the
operator's next action:

| Exit | `apply` does | Why |
|---|---|---|
| `0` | continues, silently | converged |
| `2` | continues, appends a `profile reconcile DEGRADED: …` warning plus a line per client | a device is offline, the host is not provisioned yet, or a Registry row was staged and never finished (BL-152 AP-7 `PROFILE_COMPLETION_REQUIRED`). All three are absences, not defects: nothing was generated and no device can diverge, so the boot continues and the warning names the rows and columns. Refusing to boot a MainHost because one device is unreachable — or because one unfinished row exists — is the opposite of resilient |
| `3` | `FAILED`, `cause=PROFILE_RECONCILE_FAILED`, nothing spawned | something is WRONG rather than merely absent: a release refused on a defect (an unsupported runtime, a name collision, a script column naming a file the generator will not write), or a malformed binding file. Waiting does not fix any of them |
| `-1` | `FAILED`, same cause | the step could not be run, or did not answer within 600 s. A timeout is FAILED and not degraded on purpose — a step that never answered is not evidence that the devices are merely stale |

`PROFILE_RECONCILE_FAILED` is distinct from `PREFLIGHT_FAILED` although the two
steps sit next to each other: same verdict, different thing to go and fix.

The 600 s budget: the reconcile generates a release and then walks its clients
sequentially, each bounded by `RemoteBudget` at 60 s transfer + 180 s activate.
One Agent is the current scope (R18), so ~240 s of remote work plus generation;
600 leaves room for a second client without letting a hung run hold a boot open.

The `--json` document is read **only** for the summary line. A shape that moved
degrades to the document's last line rather than raising: the exit code is the
contract, and a JSON change is not worth failing a startup over.

### Observation is cheap on purpose

`observe()` filters twice before paying for anything:

- a usability **proof** is taken only for `TIME_WAIT > 0 and no listener` —
  every other shape is already decidable, and binding a port we do not need to
  bind is a side effect for nothing;
- **evidence** is probed only for ports that actually have a listener, because
  evidence decides exactly one case (`OWNED_BY_EXPECTED`) and that class is
  unreachable without a listener.

Whatever survives runs concurrently in a `ThreadPoolExecutor`, so the phase
costs one timeout rather than the sum. Five unfiltered serial probes was the
measured **10.06s** `observing ports` phase on a fresh start, against 0.68s
converged. Concurrency changes when answers arrive, never what they say.

### The campaign lock (L1)

Path: `<logs_dir>/bootstrap-campaign.lock` (`lock.LOCK_FILENAME`). JSON,
created with `O_CREAT|O_EXCL`. Implementation is the MainHost lifecycle
mutation guard (`Gepetto.EC.mainhost_lifecycle.guard`); this package keeps the
filename and START import path. One guard serializes mutating START/STOP/RESTART.
Standalone START acquires and releases it. RESTART may enter apply with the
guard already held; apply must not reacquire or release a caller-owned guard.
`LockOutcome.path` is carried onto every report as `lock_path` and printed —
an operator cannot act on a lock failure that does not name the file.

**Fail-closed identity.** Staleness needs **pid + `start_marker`** (process
creation time), because the OS reuses pids. There is no TTL. A boolean live/dead
probe cannot represent an unverifiable holder:

| Situation | Result |
|---|---|
| created | acquired |
| existing holder confirmed live (pid live + matching marker) | `FAILED(cause=CONFLICT)` — **nothing else is touched**: no ENV write, no DB run, no spawn, and above all no release of their lock |
| existing holder pid absent, or live pid with marker mismatch | cleared once, retried, reported as a warning; the next mutation must re-observe |
| holder malformed or current identity cannot be established | `UNKNOWN_LOCK_OWNER` — no reclaim |
| lock file vanished mid-race | retry create |
| the *file* could not be created at all (e.g. unwritable directory) | refuse and **name the real OS error and the path** — this is not contention, and none of the contention handling applies |

`release()` runs in a `finally` on **every** terminal outcome of a campaign
that acquired the guard itself, and never removes a lock that is no longer
ours. A caller-owned (pre-held) guard is left in place.

**Never use `os.kill(pid, 0)` on Windows** to test liveness. CPython maps
signal 0 to `CTRL_C_EVENT` and calls `GenerateConsoleCtrlEvent`, delivering a
Ctrl+C to the whole console process group — it interrupts the caller's own
toolchain instead of answering the question. A regression test asserts
`os.kill` is never reached on win32.

`lock.process_is_live` splits on platform, and reads `sys.platform` **per
call** rather than at import — a module constant would freeze the branch and
make the other one untestable:

| Platform | Probe | Access denied |
|---|---|---|
| win32 | `psutil.pid_exists(pid)` | reported **live** — psutil answers `True` when it may not open the process |
| POSIX | `os.kill(pid, 0)` | `EPERM` → **live**; `ESRCH` → dead |

`psutil>=6` is a **runtime** dependency (`pyproject.toml` `[project]
dependencies`, not a group). It has no transitive dependencies and ships
wheels for the pinned interpreter; it was already installed as a dev dependency
and is what `pytest -n auto` resolves workers through. The stdlib `ctypes`
`OpenProcess`/`GetExitCodeProcess` binding that first repaired this
(BL-085) was declared temporary and is **gone**; a test asserts each of its
symbols is absent from the module. `ctypes` elsewhere in this package
(`spawn.py`, reparse points) is unrelated and stays.

Two degradations, both fail-safe and both `False`/`""` rather than an
exception — raising here would wedge every future campaign:

- `pid <= 0` is refused before the platform split. Windows reports pid 0 (the
  System Idle Process) as existing, but no campaign is ever held by it, so a
  lockfile naming it is corrupt, not live.
- psutil hands the pid to the OS as a C `long`, so on Windows anything above
  `2**31-1` raises instead of answering. Such a pid cannot name a live process.

`lock.process_start_marker` reads the same way — `psutil.Process(pid)
.create_time()`, Windows-only, `""` when it cannot be measured. Reading it
through psutil **widened** what is measurable: the handle-based form had to
answer "cannot tell" for every process this user cannot open, which downgraded
those locks to a bare pid check. The marker's *format* changed with it (epoch
seconds, not a Win32 `FILETIME` integer), so a lockfile written by a
pre-promotion build compares unequal and reads as stale. That only matters for
a lock left behind by a crash whose pid was since reused — the ordinary case
is a dead pid, which was already stale.

### The browser

Opened **after** the report is on screen, so the operator reads the verdict
rather than a browser stealing focus. Explicit successful `START`
(`SUCCESS`/`DEGRADED`, or campaign `READY`/`DEGRADED_USABLE`) opens the
Workbench when `ui.open_browser` is true, **including a converged START that
started zero services**. Failed START does not open. STATUS and STOP do not
open. RESTART behavior is unchanged (it does not open). The address comes from
`facts.WORKBENCH_UI` (`http://{services.caddy.host}:{services.caddy.port}/`);
`ui.open_browser: false` in config suppresses it entirely (the legacy
`-NoBrowser` switch, still the operator's setting). A browser that will not
open is a warning on stderr, never a failed campaign.

### The `PROCEED` fence (L4)

`PROCEED` is an **internal planner decision only**. It is never a service
state, never a campaign outcome, never persisted, reported, or exposed as
lifecycle state. `StartPlan.is_terminal` is the guard (`False` only for
`PROCEED`), and `CampaignReport.__post_init__` **raises** if a `PROCEED` is
handed to it. `WAIT_PORT` is likewise a plan action, never a terminal state.

---

## 5. Failure and Recovery

### Three distinct vocabularies — do not flatten them

| Level | Values |
|---|---|
| **Plan action** (per service, planner output) | `START` · `WAIT_PORT` · `ALREADY_RUNNING` · `BLOCKED` · `CONFLICT` |
| **Service outcome** (per service, apply result) | `READY` · `ALREADY_RUNNING` · `STARTUP_FAILURE` · `BLOCKED` · `CONFLICT` · `NOT_STARTED` |
| **Campaign terminal (L4)** | `READY` · `DEGRADED_USABLE` · `FAILED(cause)` — and nothing else |

There is no campaign-level `CONFLICT` or `BLOCKED`. Causes are
`NONE · PREFLIGHT_FAILED · CONFLICT · BLOCKED · STARTUP_FAILURE · PROFILE_RECONCILE_FAILED · INTERNAL`.

**Classified-cause invariant (P10)**, enforced in `StartPlan.__post_init__`:
`FAILED` requires a cause and only `FAILED` may carry one; constructing a
violation raises `ValueError`. The campaign `cause` is service-state level —
the offending service keeps its finer `BlockReason`, so `FAILED(cause=BLOCKED)`
still resolves to e.g. `PORT_STILL_UNAVAILABLE` through
`for_service(...).reason`. Nothing is flattened.

**Exception boundary.** `apply()` wraps `_apply()`; anything escaping becomes
`FAILED(cause=INTERNAL)` with the lock released and the failure noted into the
capture. Failures *earlier* than apply — config, probes, preflight, or building
the runtime itself — are caught in `main()` and turned into
`internal_failure(exc, stage="start")`. **The operator path never shows a
traceback.**

### Diagnosing a pane that never ran (F3)

"pane started" is a dispatch claim, not a truth: the seam reports what `wt.exe`
was *asked* to do, and `wt.exe` returns as soon as it has accepted the request.
A pane that then fails to start its own shell leaves every service failing its
evidence wait, and the operator holding five probe timeouts describing a
symptom two steps downstream of the cause.

`_explain_missing_pane` reads the transition log — but only the part the
**service** wrote. The campaign has already noted its own
`[bootstrap] spawn: …` line into that file by then, so "the file is non-empty"
is *always* true and would never fire. The pane script writes a banner before
it runs anything, so the absence of any non-`[bootstrap]` line means the script
never ran. When that holds, the report says the pane never ran its script, the
service was never reached, and names the known cause: a pane shell or terminal
resolving to an App Execution Alias instead of a real executable — activation
is refused from an Explorer or Run-box parent while succeeding from a console,
which is why it can appear only on a double-click start (§7).

A log carrying real service output plus a failed probe is an **ordinary**
startup failure and is left to say so. The window itself is not the signal: the
Windows Terminal window does appear in the failing case; it is the pane's shell
that never starts.

### Artefacts and retention

| Artefact | Path | Retention |
|---|---|---|
| Per-service transition log | `<logs_dir>/bootstrap/<service>.log` | **truncated per campaign** — that truncation *is* the current retention policy (known limitation F162-38: an incident's log survives only until the next start; the pane's `[exit]` line never reaches it, §7) |
| Machine-readable campaign record (phase timings, lock path) | `<logs_dir>/bootstrap/campaign.json` | overwritten per campaign |
| Pane scripts | `<logs_dir>/bootstrap/panes/` | overwritten per campaign; kept so a failed spawn stays inspectable |
| Lifecycle mutation lock | `<logs_dir>/bootstrap-campaign.lock` | exists only while a mutating START/STOP/RESTART holds it |

`logs_dir` comes from config `paths.logs_dir` and is always resolved absolute:
`<data_dir>/log` on an instance that sets `paths.data_dir` (productive
`D:\Gepetto_State\log`), `<BundleRoot>/var/log` on a dev lane. When config
itself cannot load, the campaign that is about to fail preflight writes its
log and lock under `crash_log_dir()` = `%LOCALAPPDATA%\Gepetto\log` — never
into the checkout or a sealed release (GM-3).

**Caddy runtime state.** Caddy's own persistent files (`autosave.json`,
`instance.uuid`, `last_clean.json`, `locks/`) follow `XDG_CONFIG_HOME` /
`XDG_DATA_HOME`, which the campaign sets for the Caddy child only
(`facts` `child_state_env`) to `<logs_dir>\caddy` — productive
`D:\Gepetto_State\log\caddy`, never the operator's `%AppData%\Caddy` and never
the release tree (proved in the BL-162 AP-4 rehearsal).
Pane scripts **tee**, so output reaches the file *and* stays live on screen —
the tee is an addition to P2, never a replacement for it. `capture.tail()`
returns the last `TAIL_LINES = 12` lines.

If `capture.begin()` cannot truncate a log — on Windows, because a live child
of a previous campaign holds it — that is a **classified refusal to start** for
that service, not a crash. It is reachable only if a service was planned
`START` while already running, which the port classifier is supposed to
prevent; keeping it survivable is what stops the next classifier bug from
ending in a traceback.

---

## 6. Verification

### Family containment (T1)

The whole package is covered by **one** owned evidence family:

```
id       ec_bootstrap.start_decision_core
owner    EC.Bootstrap                       boundary complete=True
triggers Gepetto/EC/bootstrap/**
member   pytest:Gepetto/EC/bootstrap        ORACLE / INDEPENDENT
```

A change confined to `Gepetto/EC/bootstrap/**` therefore plans **T1, 1 of 90
families, no GLOBAL reason**. That containment is why this module is cheap to
change — and why a stray edit outside the prefix is expensive.
`Gepetto/bin/**` is **not** catalogued: any wrapper edit is
`UNMAPPED_CHANGED_PATH` → GLOBAL. Accepted interim, because the wrapper edit
rate is ≈ zero.

### Real-observation contract tests

Injected-seam tests proved the *decisions*; a repeated class of defect lived in
the *observations* instead — `LISTENING` vs `LISTEN`, a CIM field separator
that had to be a real tab, a `PATH` that differs by parent process, an unset
ctypes `restype`. The regression suites hold the machine-facing half:

| Suite | Holds |
|---|---|
| `test_entry_wrappers.py` | wrapper single-place discipline, AC6(a) failure modes, MCP stdio purity, shell matrix, CWD independence, and that the wrapper actually reaches the interpreter |
| `test_main.py` | exit-code mapping, public verbs, `--service`, usage errors, entry discipline |
| `test_smoke_regression.py` | wrapper exports BundleRoot; `logs_dir` is never relative; an uncreatable lock is honest and names its path |
| `test_convergence_regression.py` | listener-state detection, the process-table parse, converged stack spawns nothing, held log is classified not crashed, internal-failure boundary, no traceback on the operator path, crash-abandoned lock |
| `test_smoke_polish.py` | terminal plan answered before the lock, browser parity, progress visibility, observe cost |
| `test_terminal_launch.py` | terminal resolution, argv stays a list, missing-pane detail, **pane shell is never an alias** |

### The purity guard

`test_plan.py::test_the_decision_core_imports_nothing_that_touches_the_machine`
parses the AST of `facts.py`, `ports.py`, `planning.py`, `observations.py` and
`preflight.py`, and fails on any import of `os`, `socket`, `subprocess`,
`shutil`, `pathlib`, `time`, `requests`.

- It reads those files **off disk by name**. Renaming a core module without
  updating that list is a `FileNotFoundError`, not a silent skip.
- `probes.py` is the single sanctioned impure edge of the decision core. Apply
  (`campaign` / `spawn` / `lock` / `capture`) is impure by design and excluded.

Companion guards: `plan()` never calls `exit()`, and no service-name-specific
branch exists outside `facts.py` — asserted by reading `campaign.py`'s own
source.

---

## 7. Material Limits and Traps

**The WT seam reports `exit_code=None`, always.** That is honest, not missing:
`wt.exe` is a launcher and returns as soon as the panes exist, so the seam
cannot observe a service's exit code. AC5 asks for an exit code *when the
process has terminated and the code is observable*, and here it is not. Do not
"fix" it by inventing a code. `DirectSpawner` does observe one and exists for
exactly that contrast.

**App Execution Alias (APPEXECLINK) traps — the double-click failure class.**
`wt.exe` and `pwsh` on `PATH` are usually 0-byte reparse points (tag
`0x8000001B`) that Windows resolves by *activating a packaged app*, not by
executing a file. Activation is **context-sensitive**: it succeeds from a
console parent and is refused from an Explorer or Run-box parent. Worse, *which*
`PATH` is visible depends on who launched the process, so the same command
behaves differently from a shortcut than from a terminal.

- `spawn.appexeclink_target()` reads the reparse point directly
  (`FSCTL_GET_REPARSE_POINT`) and returns the real target, or `None`. It never
  raises — resolution is best-effort by contract.
- `resolve_terminal()` prefers the packaged executable and **falls back to the
  alias**: a machine whose layout it does not understand behaves as before.
- `resolve_shell()` deliberately does the opposite and **raises**
  `FileNotFoundError` if `pwsh` is absent. A missing terminal is a degraded
  start; a wrong PowerShell edition is the genesis defect. Only one of the two
  may guess.
- Measured, from a real Explorer parent: the terminal dispatch was **never** at
  fault — identical `wt.exe` dispatch, `rc=0` either way; the pane ran with the
  resolved shell path and never ran with the alias.

**Never `"powershell.exe"`.** That literal is why every legacy service ran
under 5.1 regardless of the invoking edition. The pane shell is a resolved
absolute PowerShell 7 path, and there is deliberately no fallback to Windows
PowerShell.

**`wt.exe` takes an argv list, never a command string through `cmd /c`.** The
string form is where the genesis quoting defect lived; with no shell in the
middle, no quoting layer can reinterpret a path.

**One named Windows Terminal window per instance (F162-29, WO-4-G).** The argv
targets `-w gepetto-<12 hex of sha256(normcase(abspath(<logs_dir>)))>`
(`spawn.instance_window_name`), never a positional target: WT's window `0`
(most recently used), any integer id, `new` and `last` are refused by
`windows_terminal_argv`. `wt -w <name>` reuses the window of that name and
creates it otherwise. The name derives from the logs root, which is already per
instance (productive `D:\Gepetto_State\log`, a rehearsal its own state root, a
lane `<BundleRoot>\var\log`) and never from the release, so a release switch
keeps the window and production, a rehearsal and a lane never share one —
measured with real WT in WO-4-G (two roots → two windows, same root → reused,
two release paths with one logs root → one window). Pane titles are
`<LABEL> <Service> :<port>` (`spawn.pane_title`) on `--title`, `WindowTitle`
and the pane header; `LABEL` is `PROD` iff the persistence OK line says
`production=True` (`is_production_root()`), `REHEARSAL` iff it says
`rehearsal=True`, else `DEV <code-root folder>`. The label crosses the process
boundary (`campaign.default_instance_label`): EC/bootstrap still takes no
import edge on persistence. A production started by pre-WO-4-G code keeps its
unnamed window until its first start on this code.

**Known limitation — what a lost pane leaves behind (F162-29/38).** The
`[exit] <code>` line is `Write-Host` only — on screen, never in the transition
log. If the pane's shell itself dies (its tab or window closed), there is no
exit line anywhere and Windows Terminal keeps no close log; the per-service log
then ends with the last service output and is reset by the next campaign
(§5 Artefacts). Copy the logs before restarting after an incident.

**ctypes `restype` is not optional.** ctypes defaults a foreign function's
return to `c_int`, which silently truncates a 64-bit `HANDLE` to 32 bits.
`CreateFileW.restype = wintypes.HANDLE` is load-bearing — and with a `HANDLE`
restype the value is unsigned, so `INVALID_HANDLE_VALUE` must be compared as
`ctypes.c_void_p(-1).value`, never a bare `-1`.

**Naming a new file here can cost a GLOBAL gate.** The evidence planner raises
`STRUCTURAL_EXPANSION` for path components or stems matching
`adapter(s) · contract(s) · provider(s) · route(s)` — as a path component, an
`_adapter`-style suffix, or an `adapter_`-style prefix. A new module in this
package that trips that rule turns a bounded T1 into a GLOBAL. Check the name
against `Gepetto/E3/quality/planner.py` before committing to it; `planning.py`
was chosen partly for this reason.

**Do not add a `conftest.py` under `tests/`.** It marks this module as global
test infrastructure to the evidence planner. Shared builders live in
`tests/support.py` for that reason.

**`prove_port_usable` does not set `SO_REUSEADDR`.** On Windows that would
answer a different question than the service's own bind.

---

## 8. Module Map

| Module | Purity | Role |
|---|---|---|
| `facts.py` | pure | service knowledge as data (D3) — no orchestration branches |
| `observations.py` | pure | the injection boundary: what the impure edge must supply |
| `ports.py` | pure | port classifier (AC4 + L2) |
| `preflight.py` | pure | prerequisite verdict incl. the L3 ENV mapping |
| `planning.py` | pure | plan generation + campaign verdict (L4) |
| `probes.py` | **impure** | the sanctioned read-only edge: port table, bind proof, evidence, config, persistence dry-run |
| `campaign.py` | **impure** | `apply()` — lock, DB preflight, profile reconcile, ENV export, spawn, evidence waits, report |
| `spawn.py` | **impure** | pane spawn seams + alias resolution |
| `lock.py` | **impure** | campaign lock, process liveness |
| `capture.py` | **impure** | transition logs, phase marks, `campaign.json` |
| `report.py` | pure | `CampaignReport`, the exit-code authority, `render()` |
| `__main__.py` | **impure** | the operator CLI; composes the above and owns no decision they already own |

> `planning.py` is named for the activity, not the noun: the package exports a
> function called `plan`, and a module of the same name in the same namespace
> makes every import a question.

### Interface

| Callable | Purity | Purpose | Returns |
|---|---|---|---|
| `plan(*, preflight, observations, facts=None)` | pure | Generate the campaign plan | `StartPlan` |
| `run_preflight(*, environment, config, persistence, config_error="", facts=None, spark_warning=None)` | pure | Prerequisite verdict + L3 ENV map | `PreflightResult` |
| `classify_port(observation, signature, proof=None)` | pure | Classify one port | `PortClassification` |
| `owner_signature(fact, context)` | pure | Resolve declared execution identity | `str` |
| `expected_port(fact, context)` | pure | Resolve declared port | `int` |
| `resolve_placeholders(template, context)` | pure | Substitute `{dotted.path}` | `str` |
| `fact_for(identity, facts=None)` | pure | Look up one service fact | `ServiceFact` |
| `required_env_keys(facts=None)` | pure | Declared `GEPETTO_*` requirement set | `tuple[str, ...]` |
| `campaign_outcome(transitions, facts=None)` | pure | Aggregate per-service outcomes (L4) | `(verdict, cause, detail)` |
| `render(report)` | pure | Final report text | `str` |
| `apply(plan, runtime, *, facts=None)` | **impure** | Execute the plan; terminal report | `CampaignReport` |
| `export_env(env_map, environ)` | **impure** | Write the L3 map; invents nothing | `dict[str, str]` |
| `default_runtime(...)` | **impure** | Wire WT panes (window bound to `logs_dir`, lazy label via `default_instance_label`) + real DB preflight + real clock | `Runtime` |
| `default_instance_label(interpreter, *, root=None, timeout=60.0)` | **impure** | Lazy pane-title label: no `release.json` → `DEV <folder>` without a process; else one `-m Gepetto.persistence release-identity` subprocess | `Callable[[], str]` |
| `instance_label_from(manifest_present, identity_lines, root_name)` | pure | Label truth table: `production=True` → `PROD`, `rehearsal=True` → `REHEARSAL`, else `DEV <root_name>` | `str` |
| `spawn.instance_window_name(instance_root)` | pure | `gepetto-` + 12 hex of `sha256(normcase(abspath(root)))` | `str` |
| `spawn.pane_title(launch, label="")` | pure | `<LABEL> <Service> :<port>`; unknown parts omitted | `str` |
| `spawn.windows_terminal_argv(scripts, launches, *, shell, window, terminal="wt.exe", label="")` | pure | `wt -w <window> new-tab … ; split-pane …`; refuses a positional window target | `tuple[str, ...]` |
| `spawn.WindowsTerminalSpawner(script_dir, *, instance_root=None, instance_label="", shell=None, terminal=None, runner=…)` | **impure** | Productive pane seam; `window_name` fixed at construction (default `script_dir`), label (str or callable) resolved once per spawn and only with work | `Spawner` |
| `internal_failure(exc, *, stage)` | **impure** | Pre-apply crash → classified `FAILED(INTERNAL)` | `CampaignReport` |
| `probes.load_config_safely()` | **impure** | `load_config()` without raising | `(config, error)` |
| `probes.observe_environment(config, *, interpreter=None)` | **impure** | Filesystem/PATH facts | `EnvironmentObservation` |
| `probes.observe_ports(ports)` | **impure** | Listeners + TIME_WAIT, tree-aware | `dict[int, PortObservation]` |
| `probes.prove_port_usable(port, host="127.0.0.1", *, attempts=3, timeout=0.25)` | **impure** | Bounded bind proof | `PortUsabilityProof` |
| `probes.probe_startup_evidence(fact, context)` | **impure** | Declared evidence, read-only | `(bool, str)` |
| `probes.collect_persistence_dry_run(interpreter=None, *, timeout=120.0)` | **impure** | Run `preflight --dry-run` | `PersistenceDryRun` |
| `probes.spark_warning()` | **impure** | Loader degraded-provisioning signal | `str \| None` |
| `spawn.appexeclink_target(path)` | **impure** | Resolve an App Execution Alias; never raises | `str \| None` |

`Runtime` is the seam bundle: `logs_dir`, `spawner`, `evidence_probe`,
`persistence`, `profile_reconcile`, `environ`, `clock`, `sleep`, `lock`,
`evidence_timeout`, `poll_interval`, `interpreter`, `run_id`, `progress`.
Every impure act in apply goes through one of them, which is why the campaign
is testable without spawning anything.

### Quick example

```python
from Gepetto.EC.bootstrap import probes, run_preflight, plan
from Gepetto.EC.bootstrap.observations import CampaignObservations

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

### Managed service set (D6)

| Identity | Launch | Port key | Evidence | Required | evidence_requires |
|---|---|---|---|---|---|
| `access` | `-m Gepetto.EC.file_service.adapters.http_adapter` | `services.access.port` | `URL /health` | **yes** | — |
| `router` | `-m uvicorn Gepetto.EC.router.service:app --host --port` | `services.router.port` | `URL /api/health` | **yes** | — |
| `workerbee` | `-m Gepetto.EC.workerbee.http_adapter` | `services.workerbee.port` | `URL /health` | no | — |
| `m2` | `-m Gepetto.M2.service` | `services.m2.port` | `URL /health` | no | — |
| `caddy` | `{paths.caddy_bin} run --config {paths.caddyfile}` | `services.caddy.port` | `URL /` | **yes** | — |

`router` evidence returns 200 for process liveness only; the backend verdict is
in the body and is **not** a readiness contract (D3 fence).

`caddy` evidence is a direct `URL` of `WORKBENCH_UI` (`/`). It proves the static
Workbench HTTP entrypoint is served and has no Access prerequisite. Access
remains independently bootstrap-required with its own `URL /health`.

### Port classes (AC4)

| Class | Condition | Final? |
|---|---|---|
| `OWNED_BY_EXPECTED` | listener present AND signature matches listener or an ancestor | yes |
| `FOREIGN_CONFLICT` | listener present, no signature match | yes |
| `TRANSIENT_CANDIDATE` | TIME_WAIT > 0, no listener, no proof | **no** |
| `FREE` | no listener + no TIME_WAIT, or a candidate with `proof.usable=True` | yes |
| `TEMPORARILY_UNAVAILABLE` | proof failed, or observation absent | yes |

Owner match folds path case and slash direction, and walks `command_line` then
`ancestor_command_lines` — under a uv trampoline the socket owner is the
grandchild. `TRANSIENT_CANDIDATE` is **not** a decision; acting on it without a
proof reintroduces the F5 race.

### Plan actions

| Port class | Extra condition | Action |
|---|---|---|
| `FREE` | — | `START` |
| `TRANSIENT_CANDIDATE` | — | `WAIT_PORT` |
| `TEMPORARILY_UNAVAILABLE` | — | `BLOCKED` / `PORT_STILL_UNAVAILABLE` |
| `FOREIGN_CONFLICT` | — | `CONFLICT` / `FOREIGN_OWNER` |
| `OWNED_BY_EXPECTED` | evidence satisfied AND `evidence_requires` all `ALREADY_RUNNING` | `ALREADY_RUNNING` |
| `OWNED_BY_EXPECTED` | evidence failed or absent | `BLOCKED` / `OWNED_BUT_EVIDENCE_FAILED` |
| `OWNED_BY_EXPECTED` | `evidence_requires` not evaluable | `BLOCKED` / `EVIDENCE_NOT_EVALUABLE` |
| any | a `depends_on` entry is not `START`/`ALREADY_RUNNING` | `BLOCKED` / `DEPENDENCY_NOT_SATISFIED` |

**Absent evidence is not success:** `OWNED_BY_EXPECTED` without an evidence
observation is `BLOCKED`, never `ALREADY_RUNNING`.

### Verdict precedence (evaluated in order)

| # | Condition | Verdict | `cause` |
|---|---|---|---|
| 1 | preflight failed | `FAILED` | `PREFLIGHT_FAILED` |
| 2 | any required service `CONFLICT` | `FAILED` | `CONFLICT` |
| 3 | any required service `BLOCKED` | `FAILED` | `BLOCKED` |
| 4 | any service `START` or `WAIT_PORT` | `PROCEED` | `NONE` |
| 5 | all required running, some non-required not | `DEGRADED_USABLE` | `NONE` |
| 6 | all running | `READY` | `NONE` |

`STARTUP_FAILURE` and `PROFILE_RECONCILE_FAILED` are declared in
`CampaignCause` for apply; the planner never produces them.

### Preflight checks (AC6b)

| Check | Fails when |
|---|---|
| `bundle_marker` | `config/runtime.json` not found under bundle root |
| `interpreter` | interpreter path missing |
| `caddy_binary` / `caddyfile` | `paths.caddy_bin` / `paths.caddyfile` not a file |
| `windows_terminal` | `wt.exe` not on PATH (a prerequisite, not an assumption) |
| `config_loadable` | `load_config()` raised |
| `persistence_dry_run` | dry-run exit != 0, or not executed |
| `env_derivable` | a required `GEPETTO_*` has no `ENV_OVERRIDES` entry or no config value |
| `facts_resolvable` | a service-fact placeholder does not resolve |
| `spark_provisioning` | never fails — carries the loader warning into the report |

A failed preflight returns an **empty** `env_map` and `context`, and the
campaign is answered without observing anything. AC6(a) — interpreter existence
at entry — belongs to the wrapper, not here.

---

## 10. Dependencies

**Requires:** Python stdlib + `Gepetto.config.loader`. `Gepetto.persistence` is
invoked as a subprocess (dry-run in preflight, mutating inside apply), never
imported.

**Used by:** `Gepetto/bin/gepetto.cmd` — the operator entry — and
`D:\Gepetto_PM\Core\Runbook.md` § *Golden Path: Start Gepetto*, which documents
this module's operator-facing contract and must be reviewed whenever that
contract changes.
