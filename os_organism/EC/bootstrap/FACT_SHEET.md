# MainHost Bootstrap — Fact Sheet

**Component:** os_organism.EC.bootstrap (package `__version__` = `0.1.0-dev`)
**Fact Sheet Version:** v1.5.2
**Status:** Active

This sheet is written for an agent arriving cold. Everything below is stated
from the code. Where the two ever disagree, the code is the fact and this sheet
is the defect.

---

## 1. Purpose and Boundaries

Start the managed MainHost services **once**, deterministically, with
every outcome classified. This package is START campaign machinery. Operator
lifecycle verbs `start|status|stop|restart` are owned by
`os_organism.EC.mainhost_lifecycle` and exposed through `os.cmd` (operator address
`<ProdRoot>\os.cmd`; `<ProdRoot>\gepetto.cmd` remains as the way back
to a release without `bin\os.cmd`).

**Managed scope** is exactly six services: the five Workbench services
`access`, `router`, `workerbee`, `m2`, `caddy`, and the optional Epoptis
Observer `epoptis` (BL-192 AP-8, §9). Out of scope by rule: the ChatGPT tunnel and the MCP stdio
adapters (`external_1`, `external_2`). HelperHost Heavy is a separate lifecycle
scope.

**Lifecycle authority exists.** `os stop` / `os restart` /
`os status` are the operator control surface. Window-close is not the
lifecycle mechanism and is not supervision. This package contains no resident
monitor, watchdog, or desired-state loop.

Consequences an agent must not "improve":

- **START does not tear down.** A failed start campaign leaves running
  whatever it already started. The report names those services
  (`report.living`) and `STOP_HINT = "os stop = stop"`.
- **Panes are diagnosis, not stop.** A pane holds itself open after its service
  exits so output stays readable; that hold lives in the pane script, in the
  child. The bootstrap process itself contains **no** interactive read
  anywhere — a `Read-Host` in the bootstrap would be a defect.
- **No resident monitor.** Do not grow a mini-monitor inside this package.

---

## 2. Entry Points

### The stable addresses

| Address | Runs | Owner |
|---|---|---|
| `<repo>\bin\os.cmd` | `-m os_organism.EC.bootstrap` (lifecycle CLI) | release-level entry: holds the start logic and names the release's values literally; owned by this module; verbs owned by MainHost lifecycle |
| `<repo>\bin\os-mcp.cmd` | `-m os_organism.EC.file_service.adapters.mcp_adapter` | release-level entry; S1 Access (adapter); shares the wrapper shape |
| `<ProdRoot>\os.cmd` | forwarder into `<ProdRoot>\current\bin\os[-mcp].cmd` (argument contract below); a missing target is exit 2, no fallback | release tooling (`tools/release/os.cmd`). The first copy is placed and pinned by the operator (`tools/release/README.md`, *Operator pin of `os.cmd`*); after that `materialize.ps1` installs it only when absent and keeps it otherwise |
| `<ProdRoot>\gepetto.cmd` | forwarder for a current release that has no `bin\os.cmd` (the way back to such a release); same verbs | release tooling (`tools/release/gepetto.cmd`) |

There are no package-level entries under `os_organism/`; a caller may name itself in
`OS_ENTRY_NAME` so a refusal reads as the entry the operator typed (the variable is read once
and cleared, no child inherits it).

**Production start goes through the forwarder**, the one file that knows the
ProdRoot layout. It decides exactly two things:

- **the instance directory:** it sets `OS_ORGANISM_INSTANCE_DIR` (and, for a release that
  still reads it, `GEPETTO_INSTANCE_DIR`) to `<ProdRoot>\instance` from its own location.
  That variable places configuration only; it grants no production authority (production
  identity is the release manifest plus the active `current`, `os_organism/persistence`
  FACT_SHEET). The release entry cannot derive the instance directory — cmd resolves `..`
  textually through the `current` junction — and carries no config policy.
- **the entry (argument contract):**
  - a leading `mcp` or `"mcp"` (any case) → `current\bin\os-mcp.cmd`
    with exactly that one argument removed and every other argument forwarded
    as typed (quoting preserved; the cut is at the verb's own spelling, so an
    `mcp` inside a later argument is never touched);
  - every other first argument (including an unbalanced `"mcp`) →
    `current\bin\os.cmd` with the whole line as typed.

  The release flow picks the forwarder of a release from its verified listing
  (`bin/os.cmd` listed → `os.cmd`, else `gepetto.cmd`), never by trial
  (`tools/release/README.md`).

  Neither path uses `call` (it would double carets and expand percent signs
  twice); control passes to the release entry, whose exit code is the
  process's exit code, unchanged. The forwarder prints nothing on any path —
  STDOUT belongs to the MCP client's JSON-RPC stream on the `mcp` verb.

**Location is not ownership.** The entries sit under the release-level `bin/`,
not under `os_organism/EC/bootstrap/`, so the external address never follows
module layout. `os.cmd` is nevertheless owned by this module. Callers bind to
*that path* (`<ProdRoot>\os.cmd`, a dev lane `<LaneRoot>\bin\os.cmd`) and never
to an interpreter, a module spec, or a worktree drive letter.

### Wrapper contract

The wrapper adds **no verbs of its own**: everything after the wrapper name is
forwarded verbatim to the module, and the module's exit code is returned
unchanged. The one decision it owns is whether the entry is mechanically
usable, each refusal exiting `2` with a message on stderr:

| # | Check | Why this form |
|---|---|---|
| 0 | the physical directory of the entry resolves | the entry walks up its own directory; only when a component is a junction or directory symlink does it resolve the links (Windows PowerShell, stdin from NUL), so a start through `<ProdRoot>\current` runs from the release the junction names at that moment. A failed resolution refuses; the textual path is never the fallback |
| 1 | `<repo>\pyproject.toml` exists | the tracked, root-unique marker that also makes `os_organism.*` importable |
| 2 | `<repo>\.venv\Scripts\python.exe` exists | the environment is provisioned |
| 3 | that path is **not** a directory (its `%%~aI` attributes do not start with `d`) | the trailing-backslash idiom (`if exist "…\"`) also answers yes for a FILE reached through a junction, so it would refuse every start through `<ProdRoot>\current` |

`<repo>` is one level above the entry (`%~dp0..` normalised through `%%~fI`, or the resolved
physical directory), so the wrapper is correct from any CWD, any shell, a desktop shortcut, or
`C:\Windows\System32`. Its helper variables are cleared before the child runs.
The wrapper exports `PYTHONPATH=<repo>` and `OS_ORGANISM_ROOT=<repo>\os_organism` (§3)
and sets `PYTHONDONTWRITEBYTECODE=1`: a release root is sealed (precompiled at
materialization), and a dev checkout gains nothing from a second, unsealed
bytecode copy. Both wrappers run `python -P -m …`: plain `-m` puts the CWD
ahead of `PYTHONPATH`, so a CWD holding an `os_organism` package (a worktree) would
run instead of this root's code. For the same reason every `python -m` child
of the bootstrap (dry-run, release identity, mutating preflight, profile
reconcile, pane label) runs with its cwd at the code root.

### Release identity stop

Before START or RESTART takes the lifecycle lock, the productive composition
runs `probes.check_release_identity()`:

- no `release.json` beside the code → a dev checkout, boot on (filesystem
  check, no process);
- a manifest and `python -m os_organism.persistence release-identity` answers exit
  0 **with** the `release | OK |` line → boot on;
- anything else (the INVALID line, a non-zero exit, exit 0 without the OK line,
  timeout, missing interpreter, any exception) → stderr
  `os: boot stopped -- the release identity of this root could not be proven (R-3); nothing was locked, stopped or spawned.`
  plus the reason, and exit 1.

This check proves the manifest only. The OK line's `production=` field is not
read here — an inactive release or a rehearsal boots on; what it may then touch
is decided by the persistence guard (§5, *Marked productive state root*).

### CLI verbs

```
os start [--service <id>] [--release]
os status [--service <id>]
os stop [--service <id>]
os restart [--service <id>] [--release]
os --help
os lane-provision <args>
```

Default scope is the six managed services. Unknown identities and invalid
arguments exit 2. There is no `--force`. `--release` (START/RESTART only, once,
any position after the verb) runs the mutating DB preflight as
`preflight --release`: a planned snapshot/seed restore is not executed, the DB
is reported with its `recover --db <n>` command and the start ends
`FAILED(PREFLIGHT_FAILED)` with nothing spawned. It travels as argv only
(`run_campaign(release=)` → `default_runtime(release=)` →
`default_persistence(release=)`); without it every verb is unchanged.
Dispatch is hand-written, deliberately
**not** `argparse`. The CLI invokes `MainHostOperations` and returns
`OperationResult.exit_code`.

`lane-provision` is **not a lifecycle verb** and is a pure forwarder.
`main()` dispatches it before `parse_argv`: `forward_lane_provision` runs
`[sys.executable, "-m", "os_organism.persistence", "lane-provision", <args>]` with
`cwd` = the code root (the same subprocess seam as every persistence child of
this package; no import), passes every argument unchanged, parses, validates
or defaults none, lets the child write to this process's own stdout/stderr and
returns the child's exit code unchanged (`0` / `1` / `2`). Only a child that
cannot be started is this side's failure (exit `1`, one `os:` line). No
lifecycle step runs on this path: no release check, lock, preflight, service
start, health probe or log rotation. The command — options, output, exit codes
and the refusals that keep it off production and other lanes — is documented in
the persistence FACT_SHEET (*Lane provision*).

### Exit codes

| Code | START/RESTART | STOP | STATUS |
|---|---|---|---|
| `0` | required scope READY | every scoped service STOPPED | all scoped states determinate READY or STOPPED |
| `3` | DEGRADED_USABLE; RESTART also when an isolated member was not stopped | only isolated members not stopped or left untouched; the others STOPPED (`ISOLATED_NOT_STOPPED`) | one or more BLOCKED, no CONFLICT/UNKNOWN |
| `1` | failed/refused | any failure/refusal/conflict/unknown of a member that is not isolated | CONFLICT/UNKNOWN or observation failure |
| `2` | usage/entry failure | usage/entry failure | usage/entry failure |

`2` stays on the CLI/wrapper side for argv the entry cannot use, matching the
wrapper's usability checks. Lifecycle terminals are single-sourced on
`OperationResult.exit_code`.

---

## 3. Configuration

**Loader only.** Config is read exclusively through `os_organism.config.loader`
(import identity `os_organism.config.loader`, never `config.loader`). This package
owns no ENV precedence, defaulting, or config semantics.
`probes.load_config_safely()` returns typed `RuntimeConfig` or a named config
error; unexpected incidental exceptions cross to the campaign internal-failure
boundary instead of being mislabeled as config verdicts.

### `OS_ORGANISM_ROOT` is the BundleRoot, not the repo root

They are different directories:

```
PYTHONPATH       = <repo>                e.g. <LaneRoot>
OS_ORGANISM_ROOT = <repo>\os_organism    e.g. <LaneRoot>\os_organism
```

The loader treats `OS_ORGANISM_ROOT` as an override for its marker walk and
requires `config\runtime.json` **directly inside it**. Exporting the repo root
there makes `load_config()` raise, and the campaign fails preflight on
`config_loadable` with its log and lock under `crash_log_dir()` (§5) — a
failure that looks unrelated to its cause.
`_logs_dir()` calls `resolve()` on the configured `paths.logs_dir`: a relative
answer would become a lock path under whatever directory the operator happened
to be in, and a shortcut-launched wrapper is routinely in
`C:\Windows\System32`.

### ENV mapping

The required key set is the union of the declared `env_requirements` across
`SERVICE_FACTS` — **9 keys**, all on `caddy`.

| Owner | Keys |
|---|---|
| `caddy` (`facts._CADDY_ENV`, 9) | `OS_ORGANISM_ACCESS_HOST` · `OS_ORGANISM_ACCESS_PORT` · `OS_ORGANISM_CADDY_HOST` · `OS_ORGANISM_CADDY_PORT` · `OS_ORGANISM_M2_HOST` · `OS_ORGANISM_M2_PORT` · `OS_ORGANISM_ROUTER_HOST` · `OS_ORGANISM_ROUTER_PORT` · `OS_ORGANISM_UI_ROOT` |
| `router` (`facts._ROUTER_ENV`, 0) | none; connectivity travels in the fingerprinted typed config |

Each key resolves via `os_organism.config.loader.ENV_OVERRIDES[key] -> dotted path
-> typed config projection`. **No defaulting, no precedence logic, no derivation.**
Preflight also adds `OS_ORGANISM_CONFIG_FINGERPRINT`, the SHA-256 identity of the
deterministically normalized static config. `campaign.export_env` writes only
the keys in `plan.env_map`, values unchanged; it invents nothing. Re-parsing a
host out of an endpoint URL would be a second ENV-semantics authority and is
not done.

Every Python child independently hydrates the same sources and verifies the
campaign fingerprint before productive config use. Caddy does not rehydrate;
it consumes values derived from that same typed snapshot. A mismatch is a
named startup failure; there is no snapshot store, lock, IPC authority, or
persistent copy.

Runtime-target connectivity is part of the same fingerprinted static config
hydrated by every campaign participant. Bootstrap exports no Router
connectivity ENV and introduces no endpoint parsing or alternate authority.

### Derived resolution keys

`facts.with_derived_keys(context)` is the one place keys that loader output
can never carry are added. It is pure and reads nothing.

- **Preflight** resolves every fact against `with_derived_keys(config.as_context())`
  plus the launch anchors `_repo_root`, `_bundle_root` and `_interpreter`.
- **Lifecycle operations** (`mainhost_lifecycle.operations`: STATUS and the
  mutating verbs) use the same call.
- **The release flow's services probe** (`tools/release/release-common.ps1`)
  uses it too, and falls back to the bare context on an outgoing release that
  predates it.

Bare `config.as_context()` cannot resolve the sixth fact's port.

| Key | Value |
|---|---|
| `_epoptis.port` | `services.caddy.port + 820` (`EPOPTIS_PORT_OFFSET`). This is the pairing the Observer enforces in reverse. It has no config key and no ENV key, and is omitted only when the Caddy port itself is missing. |
| `_epoptis.lane_command` | `<_bundle_root>\Epoptis\dependency_reporting\Invoke-Observer.ps1` (`EPOPTIS_LANE_COMMAND`, joined as a string; `facts.py` stays free of OS access). `_bundle_root` is the loader's `<code root>\os_organism`. |
| `_epoptis.machine_file` | `<paths.machine_config_dir>\observer.local.json` (`EPOPTIS_MACHINE_FILE`) when the instance `runtime.local.json` sets `paths.machine_config_dir` (BL-203; rule: `os_organism/config/FACT_SHEET.md`), else `""`. Always present. |

All three always resolve, so the Observer can never fail `facts_resolvable`. A
missing script, binary, receipt or machine-file entry is a start-time failure
of that optional service, never a preflight failure. MainHost never reads the
machine file: it only names it, and the lane command selects the instance by
port. `""` reaches the lane command as an empty third argument, which it reads
as not given and refuses: it has no default machine file (F203-02). With
`paths.machine_config_dir` unset the start check therefore refuses (the
Observer is skipped, the campaign ends `DEGRADED_USABLE`), and the stop command
exits 2, which STOP reports as `epoptis not stopped: …` beside the five stopped
services.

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
| 2 | `running preflight checks` | `__main__` — the slow one; it runs `-m os_organism.persistence preflight --dry-run` as a subprocess |
| 3 | `observing ports and current service state` | `__main__.observe` — skipped when preflight produced no context |
| 4 | `acquiring the campaign lock` | `campaign._apply` — skipped when the caller (RESTART) already holds the guard |
| 5 | `checking the databases` | `campaign._run` — the **mutating** `-m os_organism.persistence preflight` |
| 6 | `reconciling device profiles` | `campaign._run` — `-m os_organism.EC.profiles reconcile --all --json` |
| 7 | `checking <service> before its start` — once per planned START whose fact declares `launch.start_check` (today only `epoptis`) | `campaign._run_start_checks` (`default_start_check`, 60 s bound) |
| 8 | `starting N service(s)` / `nothing to start; every service is already accounted for` | `campaign._run` (N excludes services whose start check refused) |
| 9 | `waiting for startup evidence (up to 15s each)` | `campaign._run` (`DEFAULT_EVIDENCE_TIMEOUT = 15.0`, `DEFAULT_POLL_INTERVAL = 0.5`) |

Phase marks (`capture.PhaseMark`: name, wall-clock, elapsed) are carried onto
`CampaignReport.phases` and written into `campaign.json`. One recorder spans
the CLI and apply halves, so the record is one timeline rather than two that
cannot be compared.

Order inside `apply` is a constraint, not a preference: **lock → mutating DB
preflight → profile reconcile → ENV export → spawns → bounded evidence waits →
report → release**. ENV must precede the Caddy spawn because the Caddyfile
dereferences `OS_ORGANISM_*` at process start. Caddy's startup evidence is a direct
`URL` of `WORKBENCH_UI` (`/`) — the static Workbench HTTP entrypoint. Access
keeps its own independent `/health` evidence. A terminally-failed plan is
answered **before** the lock is taken.

The two persistence runs are distinct steps and must stay so: the dry-run
(`probes.collect_persistence_dry_run`, 120 s) only informs the plan: it
recovers, snapshots and writes nothing of its own. A store at rest with sidecars
is diagnosed from a byte copy; without the Windows open-handle probe a store with
sidecars is read live, and that read can fold its `-wal`. Its exit 0 means every
boot-gated DB would boot (a restore plan only with a restore source).
`preflight.py` reports exit 0 as "all managed DBs bootable (dry-run, nothing
mutated)"; "nothing mutated" holds for the dry run's own writes, not for the live
read without the Windows probe. The dry run proves neither a seed rebuild, nor a
productive store's recovery authority, nor the breaker counter. The mutating `preflight` (`campaign.default_persistence`, 300 s) runs
under the lock. A non-zero exit of the mutating run (a timeout or an
unrunnable step is `-1`) is `FAILED(cause=PREFLIGHT_FAILED)`, nothing spawned.

### The profile reconcile

`runtime.profile_reconcile` is a subprocess seam, not an import, and that is
the design rather than an implementation detail: the campaign holds **no**
`RegistryStore`, no deployment binding and no deploy code, and a process
boundary is the only way to guarantee that instead of merely intending it.
`tests/test_campaign_reconcile.py::TestIsolation` asserts it against the import
graph.

Its position is bounded on both sides. It runs **after** the DB preflight
because it reads the Registry, and running it against databases that just
failed their preflight would report a fault that is really the preflight's. It
runs **before** ENV export and every spawn, because a service coming up against
profiles the devices do not have is exactly the divergence the step closes.

Exit classes are the whole interface, and the branch on them is the operator's
next action:

| Exit | `apply` does | Why |
|---|---|---|
| `0` | continues, silently | converged |
| `2` | continues, appends a `profile reconcile DEGRADED: …` warning plus a line per client (both read from the `--json` document that ends the reconcile's stdout, after any deploy progress lines) | an absence, not a defect: a device is offline, a host is not provisioned yet, a Registry row was staged and never finished (`PROFILE_COMPLETION_REQUIRED`), or the executing code is not the active production release (`NOT_PRODUCTION_ROOT`: the `EC/profiles` gate refuses before any binding or Registry read). Nothing was generated and no device can diverge, so the boot continues and the warning names the rows and columns. This is what keeps a lane, rehearsal or inactive-release boot tolerant |
| `3` | `FAILED`, `cause=PROFILE_RECONCILE_FAILED`, nothing spawned | something is WRONG rather than merely absent: a release refused on a defect (an unsupported runtime, a name collision, a script column naming a file the generator will not write), or a malformed binding file. Waiting does not fix any of them |
| `-1` | `FAILED`, same cause | the step could not be run, or did not answer within 600 s. A timeout is FAILED and not degraded on purpose — a step that never answered is not evidence that the devices are merely stale |

Every exit other than `0` and `2` is `FAILED(cause=PROFILE_RECONCILE_FAILED)`.
`PROFILE_RECONCILE_FAILED` is distinct from `PREFLIGHT_FAILED` although the two
steps sit next to each other: same verdict, different thing to go and fix.

The 600 s budget: the reconcile generates a release and then walks its clients
sequentially, each bounded by `RemoteBudget` at 60 s transfer + 180 s activate
(~240 s per client). 600 s covers generation plus roughly two clients without
letting a hung run hold a boot open.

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
costs one timeout rather than the sum. Concurrency changes when answers arrive,
never what they say.

| Read | Command, limit | Read when | Fails closed as |
|---|---|---|---|
| TCP table | `netstat -ano -p TCP`, 30 s | once per observation | every port `unobserved=<reason>` |
| process table | one `Win32_Process` CIM query via pwsh/powershell (pid, parent pid, creation time, executable, command line), 60 s, cached per process | only when a listener needs an owner | every listener `owner_unknown=<reason>` |

The reason names the failure: the command could not run, gave no answer within
its limit, exited non-zero, or answered without a readable row.

### The campaign lock

Path: `<logs_dir>/bootstrap-campaign.lock` (`lock.LOCK_FILENAME`). JSON,
created with `O_CREAT|O_EXCL`. Implementation is the MainHost lifecycle
mutation guard (`os_organism.EC.mainhost_lifecycle.guard`); `lock.py` re-exports it
and keeps the filename and START import path. One guard serializes mutating
START/STOP/RESTART. Standalone START acquires and releases it. RESTART may
enter apply with the guard already held; apply must not reacquire or release a
caller-owned guard. `LockOutcome.path` is carried onto every report as
`lock_path` and printed — an operator cannot act on a lock failure that does
not name the file.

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

`process_is_live` (guard; re-exported as `lock.process_is_live`) splits on
platform, and reads `sys.platform` **per call** rather than at import — a
module constant would freeze the branch and make the other one untestable:

| Platform | Probe | Access denied |
|---|---|---|
| win32 | `psutil.pid_exists(pid)` | reported **live** — psutil answers `True` when it may not open the process |
| POSIX | `os.kill(pid, 0)` | `EPERM` → **live**; `ESRCH` → dead |

`psutil>=6` is a **runtime** dependency (`pyproject.toml` `[project]
dependencies`, not a group). It has no transitive dependencies and ships wheels
for the pinned interpreter. The guard holds no `ctypes` liveness binding and
does not import `ctypes` at all; `tests/test_lock.py` asserts it. `ctypes`
elsewhere in this package (`spawn.py`, reparse points) is unrelated.

Two degradations, both fail-safe and both `False`/`""` rather than an
exception — raising here would wedge every future campaign:

- `pid <= 0` is refused before the platform split. Windows reports pid 0 (the
  System Idle Process) as existing, but no campaign is ever held by it, so a
  lockfile naming it is corrupt, not live.
- psutil hands the pid to the OS as a C `long`, so on Windows anything above
  `2**31-1` raises instead of answering. Such a pid cannot name a live process.

`process_start_marker` reads the same way — `psutil.Process(pid)
.create_time()` as epoch seconds, Windows-only, `""` when it cannot be
measured; an empty marker classifies the holder as unknown, never as stale.

### The browser

Opened **after** the report is on screen, so the operator reads the verdict
rather than a browser stealing focus. Explicit successful `START`
(`SUCCESS`/`DEGRADED`, or campaign `READY`/`DEGRADED_USABLE`) opens the
Workbench when `ui.open_browser` is true, **including a converged START that
started zero services**. Failed START does not open. STATUS, STOP and RESTART
do not open. The address comes from `facts.WORKBENCH_UI`
(`http://{services.caddy.host}:{services.caddy.port}/`);
`ui.open_browser: false` in config suppresses it entirely — the operator's
setting. A browser that will not open is a warning on stderr, never a failed
campaign.

### The `PROCEED` fence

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
| **Campaign terminal** | `READY` · `DEGRADED_USABLE` · `FAILED(cause)` — and nothing else |

There is no campaign-level `CONFLICT` or `BLOCKED`. Causes are
`NONE · PREFLIGHT_FAILED · CONFLICT · BLOCKED · STARTUP_FAILURE · PROFILE_RECONCILE_FAILED · INTERNAL`.

**Classified-cause invariant**, enforced in `StartPlan.__post_init__`:
`FAILED` requires a cause and only `FAILED` may carry one; constructing a
violation raises `ValueError`. The campaign `cause` is service-state level —
the offending service keeps its finer `BlockReason`, so `FAILED(cause=BLOCKED)`
still resolves to e.g. `PORT_STILL_UNAVAILABLE` through
`for_service(...).reason`. Nothing is flattened.

**Exception boundary.** `apply()` wraps `_apply()`; anything escaping becomes
`FAILED(cause=INTERNAL)` with the lock released and the failure noted into the
capture. Failures *outside* apply — config, probes, preflight, or building the
runtime itself — are caught in `main()` and turned into
`internal_failure(exc, stage=<verb>)`. **The operator path never shows a
traceback.**

### Marked productive state root

When the instance configuration names a state root carrying
`gepetto-productive-state-root.json` and the executing code is not the active
production release (`is_production_root()` false: a dev checkout, a lane, a
rehearsal, an inactive release), the persistence CLI refuses every store-opening
command with `<command> | REFUSED | NOT_PRODUCTION_ROOT | …` and exit 1, before
any DB is opened (`os_organism/persistence` FACT_SHEET, productive-state guard). The
campaign therefore stops at the dry-run: preflight check `persistence_dry_run`
fails, the plan is `FAILED(cause=PREFLIGHT_FAILED)`, and nothing is locked,
spawned or recovered. The mutating `preflight` inside apply refuses the same
way if it is ever reached. This is a refusal, not a recovery path, and nothing
in this package bypasses it. `tests/test_spawn.py::TestBootPreflightOnAMarkedStateRoot`
holds it end to end against the real subprocesses (the state tree is
unchanged).

### Startup evidence that answers "not ready"

The bootstrap defines no readiness contract of its own; it reads each service's
declared evidence and a non-200 answer is not satisfied. For `m2` this means
M2's `/health`: `200 healthy` is ready whatever the worker count (0 included);
`503 unhealthy` with a `registry_error` (`REGISTRY_MISSING`,
`NOT_PRODUCTION_ROOT`, `REGISTRY_UNAVAILABLE`) is **not** ready
(`<url> -> HTTP 503`) — never a silent "ready" for an unreadable Registry.

- a freshly spawned M2 that answers 503 until the evidence wait ends is
  `STARTUP_FAILURE`;
- an M2 already listening on its port that answers 503 is
  `BLOCKED / OWNED_BUT_EVIDENCE_FAILED` — a classified failure, **never a
  second spawn**.

`m2` is not bootstrap-required, so either way the campaign is
`DEGRADED_USABLE` (exit 3), not `FAILED`.

### Diagnosing a pane that never ran

"pane started" is a dispatch claim, not a truth: the seam reports what `wt.exe`
was *asked* to do, and `wt.exe` returns as soon as it has accepted the request.
It also exits 0 for a pane it then does not create: a split too narrow to fit
is dropped silently (WO-8-F, the sixth of six halving splits in a 120-column
window). A pane that never runs leaves its service failing its evidence wait.

**The pane marker.** Before it starts the service, every pane script with a
transition log appends one line `[pane] running <identity> in pwsh <PID>`
(`spawn.PANE_MARKER`), through a `FileStream` that shares the file with the
campaign's own concurrent notes. A failure to write it is shown in the pane and
never stops the service. The marker is not service output: neither the
explanation below nor the `last output:` enrichment of a declared
`launch.start_check` counts it.

`_explain_missing_pane` runs only after the ordinary evidence wait, and only
reads the transition log; evidence timing and verdicts do not change. The
campaign has noted its own `[bootstrap] …` lines into that file by then. The
pane script's banner and `[exit]` line are `Write-Host` (screen only).

| Log tail besides `[bootstrap]` lines | Detail appended to the failed probe |
|---|---|
| service-authored output | nothing: an **ordinary** startup failure |
| the pane marker only | "the pane ran (its marker is in the transition log), but the service wrote nothing before the wait ended." |
| nothing | "the service wrote nothing to its transition log, and the pane never ran its script: its pane marker is missing too …" followed by the **possible** reasons: Windows Terminal did not create the pane (it drops a pane it cannot fit and still reports success), or the pane shell or terminal resolved to an App Execution Alias, whose activation is refused from an Explorer or Run-box parent (§7) |

A log carrying real service output plus a failed probe is an **ordinary**
startup failure and is left to say so. The window itself is not the signal: the
Windows Terminal window does appear in the failing case; it is the pane's shell
that never starts.

### Artefacts and retention

| Artefact | Path | Retention |
|---|---|---|
| Per-service transition log | `<logs_dir>/bootstrap/<service>.log` | **truncated per campaign** — that truncation *is* the retention policy (known limitation: an incident's log survives only until the next start; the pane's `[exit]` line never reaches it, §7) |
| Machine-readable campaign record (phase timings, lock path) | `<logs_dir>/bootstrap/campaign.json` | overwritten per campaign |
| Pane scripts | `<logs_dir>/bootstrap/panes/` | overwritten per campaign; kept so a failed spawn stays inspectable |
| Lifecycle mutation lock | `<logs_dir>/bootstrap-campaign.lock` | exists only while a mutating START/STOP/RESTART holds it |

`logs_dir` comes from config `paths.logs_dir` and is always resolved absolute:
an explicit `paths.logs_dir` wins; otherwise `<data_dir>/log` on an instance
that sets `paths.data_dir` (productive `<StateRoot>\log`), else
`<BundleRoot>/var/log` (a dev lane). When config itself cannot load, the
campaign that is about to fail preflight writes its log and lock under
`crash_log_dir()` = `%LOCALAPPDATA%\Gepetto\log` (system temp off Windows) —
never into the checkout or a sealed release.

**Caddy runtime state.** Caddy's own persistent files (`autosave.json`,
`instance.uuid`, `last_clean.json`, `locks/`) follow `XDG_CONFIG_HOME` /
`XDG_DATA_HOME`, which the campaign sets for the Caddy child only
(`facts` `child_state_env`, applied by `campaign.child_env`) to
`<logs_dir>\caddy` — productive `<StateRoot>\log\caddy`, never the
operator's `%AppData%\Caddy` and never the release tree.

Pane scripts **tee**, so service output reaches the file *and* stays live on
screen — the tee is an addition to the live pane display, never a replacement
for it. `capture.tail()` returns the last `TAIL_LINES = 12` non-empty lines.

If `capture.begin()` cannot truncate a log — on Windows, because a live child
of a previous campaign holds it — that is a **classified refusal to start** for
that service, not a crash. It is reachable only if a service was planned
`START` while already running, which the port classifier is supposed to
prevent; keeping it survivable is what stops the next classifier bug from
ending in a traceback.

---

## 6. Verification

### Family containment

The package is covered by **two** EC.Bootstrap-owned evidence families
(`<gepetto.devinfraRoot>/os_devinfra/quality/catalog_bootstrap.py`), boundary `complete=True`:

| Family | Triggers | Members |
|---|---|---|
| `ec_bootstrap.start_decision_core` | `os_organism/EC/bootstrap/**`, `os_organism/EC/caddy/Caddyfile` | `pytest:os_organism/EC/bootstrap` (ORACLE, INDEPENDENT) + four `os_organism/EC/mainhost_lifecycle/tests/` modules as WIRING (`test_controller`, `test_inventory`, `test_operations`, `test_win_process`) |
| `ec_bootstrap.real_observation_contract` | `lock.py`, `probes.py`, `spawn.py` | per real-observation seam one ORACLE class and one host-guarded `*Live` NON_VACUITY class (`test_real_observation`, `test_convergence_regression`, `test_preflight`, `test_terminal_launch`, `test_spawn`) |

The second family adds no node to a run — every selector is already inside
`pytest:os_organism/EC/bootstrap`; it names the property and, through its
NON_VACUITY members, refuses on a host where every live half skipped.

A change confined to `os_organism/EC/bootstrap/**` therefore plans a bounded T1
with no GLOBAL reason. That containment is why this module is cheap to change —
and why a stray edit outside the prefix is expensive. The release-level `bin/**` is
**not** catalogued: any wrapper edit is `UNMAPPED_CHANGED_PATH` → GLOBAL
(accepted, because wrapper edits are rare).

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3 full run; T1/T2 plans deselect them.

### Real-observation contract tests

Injected-seam tests prove the *decisions*; the regression suites hold the
machine-facing half — the class of defect that lives in *observations*
(`LISTENING` vs `LISTEN`, a CIM field separator that must be a real tab, a
`PATH` that differs by parent process, an unset ctypes `restype`):

| Suite | Holds |
|---|---|
| `test_entry_wrappers.py` | wrapper single-place discipline, usability-check failure modes, MCP stdio purity, shell matrix, CWD independence (incl. a shadowing `os_organism` package in the CWD), and that the wrapper actually reaches the interpreter |
| `test_main.py` | exit-code mapping, public verbs, `--service`, `--release` threading, usage errors, entry discipline, `lane-provision` forwarded verbatim with the child's exit code and no lifecycle step |
| `test_smoke_regression.py` | wrapper exports BundleRoot; `logs_dir` is never relative; an uncreatable lock is honest and names its path |
| `test_convergence_regression.py` | listener-state detection, the process-table parse, fail-closed TCP and process-table reads (`UNOBSERVED` / `OWNER_UNKNOWN`), converged stack spawns nothing, held log is classified not crashed, internal-failure boundary, no traceback on the operator path, crash-abandoned lock |
| `test_smoke_polish.py` | terminal plan answered before the lock, browser parity, progress visibility, observe cost |
| `test_terminal_launch.py` | terminal resolution, argv stays a list, missing-pane detail, **pane shell is never an alias** |

### The purity guard

`test_plan.py::TestPlanProperties::test_the_decision_core_imports_nothing_that_touches_the_machine`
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
cannot observe a service's exit code, and an exit code is reported only when
the process has terminated and the code is observable. Do not "fix" it by
inventing a code. `DirectSpawner` does observe one and exists for exactly that
contrast.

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
  start; a wrong PowerShell edition is the worse defect. Only one of the two
  may guess.
- The terminal dispatch is not the failure point: from an Explorer parent the
  `wt.exe` dispatch is identical and returns `rc=0` either way; the pane runs
  with the resolved shell path and never runs with the alias.

**Never `"powershell.exe"`.** That literal runs every service under Windows
PowerShell 5.1 regardless of the invoking edition. The pane shell is a resolved
absolute PowerShell 7 path, and there is deliberately no fallback to Windows
PowerShell.

**`wt.exe` takes an argv list, never a command string through `cmd /c`.** With
no shell in the middle, no quoting layer can reinterpret a path.

**One named Windows Terminal window per instance.** The argv targets
`-w os-organism-<12 hex of sha256(normcase(abspath(<logs_dir>)))>`
(`spawn.instance_window_name`), never a positional target: WT's window `0`
(most recently used), any integer id, `new` and `last` are refused by
`windows_terminal_argv`. `wt -w <name>` reuses the window of that name and
creates it otherwise. The name derives from the logs root, which is already per
instance (productive `<StateRoot>\log`, a rehearsal its own state root, a
lane `<BundleRoot>\var\log`) and never from the release, so a release switch
keeps the window and production, a rehearsal and a lane never share one.

**Two tabs, equal panes (BL-192 AP-8 WO-8-G).** Each fact declares its tab as
`ServiceFact.pane_group` (`facts.PaneGroup`); declaration order is tab order:

| Tab | `PaneGroup` | Services (inventory order) |
|---|---|---|
| 1 | `core` | router, workerbee, m2 |
| 2 | `edge` | access, caddy, epoptis |

- Still **one** `wt` call. Per group that has a member to start: one
  `new-tab`, then `split-pane -V -s (n-i)/(n-i+1)` per further member, so every
  pane of a tab ends at `1/n` of its width (`spawn.split_fraction`). Halving
  splits starved the newest pane until Windows Terminal dropped the sixth.
- With more than one tab the call ends with `focus-tab --previous` per extra
  tab, so the window shows the first group's tab. Not `focus-tab -t 0`: the
  instance window may already hold the operator's own tabs. Measured for two
  tabs in a new window and in one with an existing tab (WO-8-G).
- A group without members gets no tab; a single service is one tab with one
  pane, as before. The spawn logic reads only `ServiceLaunch.pane_group` /
  `pane_rank`, never a service name; launches without a group form one tab.
- STOP's pane retirement is unchanged: it retires the matching childless pane
  shell, so a tab closes when its last pane is retired.

**Pane titles** are `<LABEL> [<group>] <Service> :<port>` (`spawn.pane_title`)
on `--title`, `WindowTitle` and the pane header; without a group the `[…]`
part is left out. A tab shows its active pane's title, so every tab reads as
instance label plus group. `LABEL` (`instance_label_from`):

| Code root | `release-identity` answer | `LABEL` |
|---|---|---|
| no `release.json` (dev checkout, lane) | not asked | `DEV <code-root folder>` |
| release root | OK line with `production=True` (`is_production_root()`: the active `current`) | `PROD` |
| release root | OK line with `rehearsal=True` | `REHEARSAL` |
| release root | OK line with both `False` — an inactive release | `DEV <tag>` (its folder `releases\<tag>`) |
| release root | no OK line, non-zero exit, probe failure | `DEV <folder>` |

`production` is read before `rehearsal`. The label is display only and grants
nothing. It crosses the process boundary (`campaign.default_instance_label`):
EC/bootstrap takes no import edge on persistence.

**Known limitation — what a lost pane leaves behind.** The `[exit] <code>` line
is `Write-Host` only — on screen, never in the transition log. If the pane's
shell itself dies (its tab or window closed), there is no exit line anywhere
and Windows Terminal keeps no close log; the per-service log then ends with the
last service output and is reset by the next campaign (§5 Artefacts). Copy the
logs before restarting after an incident.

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
against `<gepetto.devinfraRoot>/os_devinfra/quality/planner.py` before committing to it; `planning.py`
was chosen partly for this reason.

**A `conftest.py` under `tests/` is not free.** `conftest.py` is global test
infrastructure to the evidence planner; a nested one is planned as contained
only under the narrow conditions of `planner._contained_conftest_owner`
(complete owner boundary, no foreign prefix or non-blocking Family on the path)
and goes GLOBAL otherwise. Shared builders live in `tests/support.py`, which
needs none of that.

**`prove_port_usable` does not set `SO_REUSEADDR`.** On Windows that would
answer a different question than the service's own bind.

---

## 8. Module Map

| Module | Purity | Role |
|---|---|---|
| `facts.py` | pure | service knowledge as data — no orchestration branches |
| `observations.py` | pure | the injection boundary: what the impure edge must supply |
| `ports.py` | pure | port classifier |
| `preflight.py` | pure | prerequisite verdict incl. the ENV mapping |
| `planning.py` | pure | plan generation + campaign verdict |
| `probes.py` | **impure** | the sanctioned read-only edge: port table, bind proof, evidence, config, persistence dry-run, release identity |
| `campaign.py` | **impure** | `apply()` — lock, DB preflight, profile reconcile, ENV export, spawn, evidence waits, report; productive seam builders |
| `spawn.py` | **impure** | pane spawn seams + alias resolution |
| `lock.py` | **impure** | re-export of the lifecycle mutation guard (lock, process liveness) |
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
| `run_preflight(*, environment, config, persistence, config_error="", facts=None, spark_warning=None)` | pure | Prerequisite verdict + ENV map | `PreflightResult` |
| `classify_port(observation, signature, proof=None, *, installation=None)` | pure | Classify one port; ownership judged against `installation` (none → `OWNER_UNKNOWN`) | `PortClassification` |
| `judge_owner(holder, parent, signature, installation, receipt=None)` | pure | Ownership of one listener: `OWNED` / `FOREIGN` / `UNKNOWN` + why (BL-205 E-18/E-19) | `(Membership, str)` |
| `owner_signature(fact, context)` | pure | Resolve declared execution identity | `str` |
| `expected_port(fact, context)` | pure | Resolve declared port | `int` |
| `resolve_placeholders(template, context)` | pure | Substitute `{dotted.path}` | `str` |
| `fact_for(identity, facts=None)` | pure | Look up one service fact | `ServiceFact` |
| `with_derived_keys(context)` | pure | Context plus the derived `_epoptis` keys (§3) | `dict` |
| `required_env_keys(facts=None)` | pure | Declared `OS_ORGANISM_*` requirement set | `tuple[str, ...]` |
| `campaign_outcome(transitions, facts=None)` | pure | Aggregate per-service outcomes | `(verdict, cause, detail)` |
| `render(report)` | pure | Final report text | `str` |
| `apply(plan, runtime, *, facts=None)` | **impure** | Execute the plan; terminal report | `CampaignReport` |
| `export_env(env_map, environ)` | **impure** | Write the ENV map; invents nothing | `dict[str, str]` |
| `default_runtime(*, logs_dir, interpreter, evidence_probe, spawner=None, release=False)` | **impure** | Wire WT panes (window bound to `logs_dir`, lazy label via `default_instance_label`) + real DB preflight (`--release` when set) + real profile reconcile + real start checks + real clock | `Runtime` |
| `default_start_check(*, shell=None, timeout=60.0)` | **impure** | `pwsh -NoProfile -NonInteractive -ExecutionPolicy Bypass -File <argv…>` (pwsh 7 via `resolve_shell`), windowless, captured; answers (exit 0, last output line); a shell that cannot run or a timeout is a refusal | `Callable[[tuple[str, ...]], (bool, str)]` |
| `default_instance_label(interpreter, *, root=None, timeout=60.0)` | **impure** | Lazy pane-title label: no `release.json` → `DEV <folder>` without a process; else one `-m os_organism.persistence release-identity` subprocess | `Callable[[], str]` |
| `instance_label_from(manifest_present, identity_lines, root_name)` | pure | Label truth table (§7) | `str` |
| `spawn.instance_window_name(instance_root)` | pure | `os-organism-` (`WINDOW_PREFIX`) + 12 hex of `sha256(normcase(abspath(root)))` | `str` |
| `spawn.pane_title(launch, label="")` | pure | `<LABEL> [<group>] <Service> :<port>`; unknown parts omitted | `str` |
| `spawn.pane_tabs(launches)` | pure | Launch indices per tab, by `pane_group`, tabs by `pane_rank` | `tuple[tuple[int, ...], ...]` |
| `spawn.split_fraction(index, count)` | pure | `-s` value giving `count` equal panes | `str` |
| `spawn.windows_terminal_argv(scripts, launches, *, shell, window, terminal="wt.exe", label="")` | pure | `wt -w <window>`, per tab `new-tab … ; split-pane -V -s …`, then `focus-tab --previous` per extra tab; refuses a positional window target | `tuple[str, ...]` |
| `spawn.WindowsTerminalSpawner(script_dir, *, instance_root=None, instance_label="", shell=None, terminal=None, runner=…)` | **impure** | Productive pane seam; `window_name` fixed at construction (default `script_dir`), label (str or callable) resolved once per spawn and only with work | `Spawner` |
| `internal_failure(exc, *, runtime=None, stage="campaign")` | **impure** | Crash → classified `FAILED(INTERNAL)` | `CampaignReport` |
| `probes.load_config_safely()` | **impure** | `load_config()` without raising | `(config, error)` |
| `probes.observe_environment(config, *, interpreter=None)` | **impure** | Filesystem/PATH facts, incl. this checkout's `installation` | `EnvironmentObservation` |
| `probes.own_installation(code_root=None)` | **impure** | Release (`release.json` under `releases\`; anchor `<ProdRoot>\releases`) or lane (anchor = code root), junctions resolved | `Installation` |
| `probes.image_facts(executable)` | **impure** | The real image (junctions resolved) and the materialized release holding it (`release.json`, directly under `releases\`); never the command line (E-21) | `ImageFacts` |
| `probes.receipt_facts(executable, receipt_name)` | **impure** | Read-only verdict on the build receipt beside a lane binary: `lane_root` and a fresh sha256 of the running image; never cached | `ReceiptFacts` |
| `probes.observe_ports(ports)` | **impure** | Listeners + TIME_WAIT, tree-aware; fail-closed: a TCP table (netstat) that cannot run, exits non-zero or has no readable row gives every port `unobserved=<reason>`; a process table (Win32_Process) that fails the same ways gives every listener `owner_unknown=<reason>` | `dict[int, PortObservation]` |
| `probes.prove_port_usable(port, host="127.0.0.1", *, attempts=3, timeout=0.25)` | **impure** | Bounded bind proof | `PortUsabilityProof` |
| `probes.probe_startup_evidence(fact, context)` | **impure** | Declared evidence, read-only | `(bool, str)` |
| `probes.collect_persistence_dry_run(interpreter=None, *, timeout=120.0)` | **impure** | Run `preflight --dry-run` | `PersistenceDryRun` |
| `probes.check_release_identity(interpreter=None, *, timeout=60.0, root=None)` | **impure** | Release identity stop: `None` to boot on, else the reason | `str \| None` |
| `probes.spark_warning()` | **impure** | Loader degraded-provisioning signal | `str \| None` |
| `spawn.appexeclink_target(path)` | **impure** | Resolve an App Execution Alias; never raises | `str \| None` |

`Runtime` is the seam bundle: `logs_dir`, `spawner`, `evidence_probe`,
`persistence`, `profile_reconcile`, `environ`, `clock`, `sleep`, `lock`,
`evidence_timeout`, `poll_interval`, `interpreter`, `run_id`, `progress`,
`start_check`. `start_check` is `None` by default, which runs no check, so a
test world spawns exactly what it plans; `default_runtime` wires
`default_start_check()`. Every impure act in apply goes through one of them, which is why the campaign
is testable without spawning anything.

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

| Identity | Launch | Port key | Evidence | Required | evidence_requires | Tab |
|---|---|---|---|---|---|---|
| `access` | `-m os_organism.EC.file_service.adapters.http_adapter` | `services.access.port` | `URL /health` | **yes** | — | `edge` |
| `router` | `-m uvicorn os_organism.EC.router.service:app --host --port` | `services.router.port` | `URL /api/health` | **yes** | — | `core` |
| `workerbee` | `-m os_organism.EC.workerbee.http_adapter` | `services.workerbee.port` | `URL /health` | no | — | `core` |
| `m2` | `-m os_organism.M2.service` | `services.m2.port` | `URL /health` (503 = not ready, §5) | no | — | `core` |
| `caddy` | `{paths.caddy_bin} run --config {paths.caddyfile}` | `services.caddy.port` | `URL /` | **yes** | — | `edge` |
| `epoptis` | `{_epoptis.lane_command} start {_epoptis.port} {_epoptis.machine_file}` | `_epoptis.port` (derived, §3) | `URL http://127.0.0.1:<port>/health` | no | — | `edge` |

`router` evidence returns 200 for process liveness only; the backend verdict is
in the body and is **not** a readiness contract — the bootstrap defines none of
its own.

`caddy` evidence is a direct `URL` of `WORKBENCH_UI` (`/`). It proves the static
Workbench HTTP entrypoint is served and has no Access prerequisite. Access
remains independently bootstrap-required with its own `URL /health`.

`epoptis` (BL-192 AP-8) is optional, so its failure leaves START
DEGRADED_USABLE. Its pane runs the lane command, `Invoke-Observer.ps1 start
<port> <machine file>`, through the pane's own pwsh. Port and machine file
(`-Config`, `''` when unset) are positional because the pane script quotes
every argument, and a quoted `-Port` would arrive as a value. The check and
stop commands below carry the same third argument.
The lane command verifies the build receipt, so MainHost never builds.

- **Owner signature:** `epoptis-observer.exe`, found through the port's
  listener like every other service. No PID record is kept. A lane's
  Observer runs from machine-local state, outside the lane: it is owned only
  when the receipt beside the running binary is readable, names this lane as
  `lane_root` and carries the sha256 of that binary; anything else is
  `OWNER_UNKNOWN` (BL-205 E-19). A release Observer follows the release rule. A running Observer
  of this instance (listener owned, `/health` 200) is `ALREADY_RUNNING`: no
  second pane. The evidence probe's plain `urllib` GET satisfies the
  Observer's request gate: exactly one `Host: 127.0.0.1:<port>` (http.client
  adds the non-default port), no `Origin`, no nonce. `/health` answers 200 in
  every readiness state, so MainHost has no nonce logic.
- **`launch.start_check`** (the isolation marker):
  `{_epoptis.lane_command} check {_epoptis.port} {_epoptis.machine_file}`, run before spawn. The lane
  command's `check` verb selects the instance and verifies the binary and its
  receipt, and starts nothing.
  - A refusal (no machine file because `paths.machine_config_dir` is unset, no
    instance entry with that port, an instance whose `launcher_root` is not
    this code tree, no binary, a refused receipt) makes the transition
    `[BLOCKED] … -- START_CHECK_REFUSED` with the check's last line. No pane
    opens and there is no evidence wait.
  - Production needs `paths.machine_config_dir` in its instance and its
    instance entry `production` in `<machine-config>\observer.local.json`
    (port 8900 = Caddy 8080 + 820, `launcher_root` `<ProdRoot>\current`,
    `state_dir` `<data_dir>\epoptis\observer`), written by the operator
    outside every release; MainHost never reads or writes that file. Without
    the key every production START reports `[BLOCKED] epoptis --
    START_CHECK_REFUSED` with `[BLOCKED] no machine file: …`, without the entry
    with `port 8900: no instance in … has this port`; either way it ends
    `DEGRADED_USABLE` (exit 3), and the release tools' fence refuses every
    cut-over (`tools/release/README.md`, Fence). A dev lane needs both the
    same way (18900, 28900), its entry's `launcher_root` being the lane root.
  - An Observer that refuses after start (another live Observer holds the
    state: exit 3; port taken: exit 1) is seen only as missing evidence, since
    panes record no pid. It costs the evidence wait, and its
    `STARTUP_FAILURE` detail ends with `last output: <the Observer's own
    line>`.
  - In every case the five start, and START is `DEGRADED_USABLE` (exit 3).
    `start --service epoptis` alone that fails is exit 3 as well.
  - A port held by a foreign or unidentifiable owner is the ordinary optional
    `CONFLICT` / `BLOCKED` plan path: not started, named, `DEGRADED_USABLE`.
  - workerbee and m2 declare no check and are unchanged.
- **`lifecycle.stop_command`:** `{_epoptis.lane_command} stop {_epoptis.port} {_epoptis.machine_file}`.
  It is the Observer's own orderly stop: 0 stopped, 4 not running, 5 not ended
  within 30 s, 1 error, 2 refused by the lane command. It never kills.
  - STOP runs it as the graceful step in place of CTRL_BREAK
    (`win_process.stop_with_command`): `pwsh -NoProfile -NonInteractive
    -ExecutionPolicy Bypass -File <argv…>` (pwsh 7 via `resolve_shell`, as the
    start check), windowless,
    captured, bounded by `STOP_COMMAND_TIMEOUT_SEC` = 45 s.
  - With no listener it still runs once (an Observer may live without one):
    exit 4 = nothing to do. Nothing is ever forced in that case.
  - With a verified listener leaf, a leaf still present 3 s after the command
    is forced by the generic `terminate_if_same`, only after the identity
    and ownership recheck and only while that leaf is still the port's listener. A leaf
    that no longer listens is reported, not forced.
  - STOPPED needs all three: exit 0 or 4, the listener gone, the port
    exclusive-bind reusable. A leaf forced after exit 5 is gone but **not**
    STOPPED. The pane is retired by the generic rule (childless matching pwsh).
  - The five other services declare none and keep the generic stop.
- **`lifecycle.isolated`** (`True` only here; requires `bootstrap_required=False`):
  STOP and RESTART never let the Observer hold the others.
  - Foreign or unverifiable evidence on its port: `decide_mutation` does not
    refuse the scope; the Observer is `UNTOUCHED` (nothing runs, nothing is
    signalled) and named.
  - Not stopped: the others count as STOPPED and STOP is `DEGRADED`
    (`ISOLATED_NOT_STOPPED`, exit 3), with the hint to close its pane.
    `stop --service epoptis` that fails is exit 3 as well.
  - RESTART starts the others whatever the Observer's stop result, presence
    or port state; the Observer then follows the START rules. A RESTART whose
    START is READY but whose Observer was not stopped is `DEGRADED` (exit 3).
  - A member that is not isolated keeps every refusal: its CONFLICT/UNKNOWN
    still refuses the whole STOP/RESTART, its failed stop is still exit 1.

### Port classes

| Class | Condition | Final? |
|---|---|---|
| `UNOBSERVED` | the observation carries `unobserved` (the TCP table could not be read) | yes |
| `OWNER_UNKNOWN` | a listener carries `owner_unknown` (the process table could not be read), or `judge_owner` = `UNKNOWN` (membership not provable) — neither ours nor foreign | yes |
| `OWNED_BY_EXPECTED` | listener present AND `judge_owner` = `OWNED` | yes |
| `FOREIGN_CONFLICT` | listener present, `judge_owner` = `FOREIGN` (no carrier, or a carrier outside the installation) | yes |
| `TRANSIENT_CANDIDATE` | TIME_WAIT > 0, no listener, no proof | **no** |
| `FREE` | no listener + no TIME_WAIT, or a candidate with `proof.usable=True` | yes |
| `TEMPORARILY_UNAVAILABLE` | proof failed, or observation absent | yes |

The lifecycle projection reads `UNOBSERVED` as INDETERMINATE and `OWNER_UNKNOWN`
as ALIVE + UNVERIFIED: STATUS reports `UNKNOWN` (exit 1), STOP and RESTART
refuse, and the refusal line carries the failed read's reason. An isolated
member (`lifecycle.isolated`) is instead left untouched and reported (§9).

Ownership (BL-205 E-18) is service identity **and** installation membership,
proven in one chain. The signature (path case and slash direction folded,
both package layouts per D-24) must sit on the port holder or its **direct
parent** — the venv launcher of a base-interpreter child — never further up.
The parent counts only with a **proven relation**: its pid is the holder's
parent pid and it started no later than the holder (CIM `CreationDate` for
start/status, psutil create time for stop); a younger "parent" is a reused
pid and proves nothing. Membership (E-21) rests on that carrier's **real
executable** (CIM `ExecutablePath` / psutil `exe()`, junctions resolved) —
never on argv0 — being a **known image** of this installation:
`<tree>\.venv\Scripts\python.exe` for a module or script signature,
`<tree>\<package>\EC\caddy\runtime\caddy.exe` for Caddy and
`<tree>\<package>\Epoptis\observer\bin\epoptis-observer.exe` for the
Observer (`facts.KNOWN_IMAGES`, both package layouts per D-24). `<tree>` is a
**materialized release** (`release.json` in it, directly under
`<ProdRoot>\releases`, so a sibling release of the same ProdRoot is owned)
for a release, the code root for a lane. Any other path — also one merely
below `releases\` or the lane — is `FOREIGN`; an unreadable executable, an
unproven parent relation without another carrier, a missing installation or
a failed receipt is `UNKNOWN`. Start, status and stop share this judgement;
STOP re-proves pid, start time, executable and the parent incarnation on live
facts right before it ends a process. Its evidence (real images with their
materialized release, the lane Observer's receipt) reaches `win_process`
through `StopHooks.image_of` / `receipt_of`, which `MainHostOperations` fills
from `probes.image_facts` / `probes.membership_receipt`; left empty, images
carry no release (a release owns nothing) and a lane Observer is never owned. `TRANSIENT_CANDIDATE` is **not** a decision; acting on it without a
proof reintroduces the TIME_WAIT race the proof exists to close.

### Plan actions

| Port class | Extra condition | Action |
|---|---|---|
| `FREE` | — | `START` |
| `TRANSIENT_CANDIDATE` | — | `WAIT_PORT` |
| `TEMPORARILY_UNAVAILABLE` | — | `BLOCKED` / `PORT_STILL_UNAVAILABLE` |
| `FOREIGN_CONFLICT` | — | `CONFLICT` / `FOREIGN_OWNER` |
| `UNOBSERVED` | — | `BLOCKED` / `PORT_UNOBSERVED` |
| `OWNER_UNKNOWN` | — | `BLOCKED` / `OWNER_UNKNOWN` |
| `OWNED_BY_EXPECTED` | evidence satisfied AND `evidence_requires` all `ALREADY_RUNNING` | `ALREADY_RUNNING` |
| `OWNED_BY_EXPECTED` | evidence failed or absent | `BLOCKED` / `OWNED_BUT_EVIDENCE_FAILED` |
| `OWNED_BY_EXPECTED` | `evidence_requires` not evaluable | `BLOCKED` / `EVIDENCE_NOT_EVALUABLE` |
| any | a `depends_on` entry is not `START`/`ALREADY_RUNNING` | `BLOCKED` / `DEPENDENCY_NOT_SATISFIED` |
| `START` (in apply) | the fact's declared `launch.start_check` refused | `BLOCKED` / `START_CHECK_REFUSED` (not spawned, no evidence wait) |

**Absent evidence is not success:** `OWNED_BY_EXPECTED` without an evidence
observation is `BLOCKED`, never `ALREADY_RUNNING`.

**An observation not made is not a free port:** `UNOBSERVED` and `OWNER_UNKNOWN`
spawn into, stop and adopt nothing on that port. A required service ends START /
RESTART `FAILED(cause=BLOCKED)` (exit 1), a non-required one `DEGRADED_USABLE`
(exit 3).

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

### Preflight checks

| Check | Fails when |
|---|---|
| `bundle_marker` | `config/runtime.json` not found under bundle root |
| `interpreter` | interpreter path missing |
| `caddy_binary` / `caddyfile` | `paths.caddy_bin` / `paths.caddyfile` not a file |
| `windows_terminal` | `wt.exe` not on PATH (a prerequisite, not an assumption) |
| `config_loadable` | `load_config()` raised |
| `persistence_dry_run` | dry-run exit != 0 (incl. `NOT_PRODUCTION_ROOT` on a marked state root, exit 3 on a resilience-policy fallback), or not executed |
| `env_derivable` | a required `OS_ORGANISM_*` has no `ENV_OVERRIDES` entry or no config value |
| `facts_resolvable` | a service-fact placeholder (launch, owner signature, evidence or `lifecycle.stop_command`) does not resolve; the derived `_epoptis` keys always do |
| `spark_provisioning` | never fails — present only when the loader reports a warning, which it carries into the report |

A failed preflight returns an **empty** `env_map` and `context`, and the
campaign is answered without observing anything. Interpreter existence at entry
belongs to the wrapper, not here.

---

## 10. Dependencies

**Requires:** Python stdlib, `psutil` (through the guard),
`os_organism.config` (`loader`, `models`, `errors`, `env_registry`) and
`os_organism.EC.mainhost_lifecycle` (`guard`, `operations`, `report`).
`os_organism.persistence` (dry-run and release identity in probes, mutating
preflight inside apply, pane label, the `lane-provision` forwarder) and `os_organism.EC.profiles` (reconcile) are
invoked as subprocesses, never imported.

**Used by:** `bin/os.cmd` — the operator entry, reached in production through
`<ProdRoot>\os.cmd` (a release without `bin\os.cmd`: `<ProdRoot>\gepetto.cmd`). The operator-facing
start contract is this sheet (§2) together with `tools/release/README.md` (Golden Path entries).
