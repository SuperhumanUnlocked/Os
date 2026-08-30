# ---
# Header_Standard: "V1.4"
# Title: "MainHost Bootstrap — Fact Sheet"
# DocType: "Spec"
# System: "Gepetto"
# Component: "Gepetto.EC.Bootstrap"
# FilePath: "Gepetto/EC/bootstrap/FACT_SHEET.md"
# Layer: "Execution"
# C4_Level: "Container"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "MainHost bootstrap decision core — service facts, preflight, port classifier, plan."
# DocID: "ec-bootstrap-sheet-001"
# Visibility: "Visible"
# ---

# MainHost Bootstrap — Fact Sheet

**Component:** Gepetto.EC.Bootstrap
**Fact Sheet Version:** v0.1.0
**Describes Code Version:** v0.1.0-dev
**Last Updated:** 2026-08-29
**Maintainer:** Mirko Kubin
**Status:** Draft — decision core (AP-1) + apply (AP-2). Entry wrappers NOT present (AP-3).

---

## Interface

| Callable | Purity | Purpose | Returns |
|---|---|---|---|
| `plan(*, preflight, observations, facts=None)` | pure | Generate the campaign plan | `StartPlan` |
| `run_preflight(*, environment, config, persistence, config_error="", facts=None, spark_warning=None)` | pure | Prerequisite verdict + L3 ENV map | `PreflightResult` |
| `classify_port(observation, signature, proof=None)` | pure | Classify one port | `PortClassification` |
| `owner_signature(fact, context)` | pure | Resolve declared execution identity | `str` |
| `expected_port(fact, context)` | pure | Resolve declared port | `int` |
| `launch_argv(fact, context, interpreter)` | pure | Resolve full argv | `tuple[str, ...]` |
| `resolve_placeholders(template, context)` | pure | Substitute `{dotted.path}` | `str` |
| `fact_for(identity, facts=None)` | pure | Look up one service fact | `ServiceFact` |
| `required_env_keys(facts=None)` | pure | Declared `GEPETTO_*` requirement set | `tuple[str, ...]` |
| `probes.load_config_safely()` | **impure** | `load_config()` without raising | `(config, error)` |
| `probes.observe_environment(config, *, interpreter=None)` | **impure** | Filesystem/PATH facts | `EnvironmentObservation` |
| `probes.collect_persistence_dry_run(interpreter=None, *, timeout=120.0)` | **impure** | Run `preflight --dry-run` | `PersistenceDryRun` |
| `probes.prove_port_usable(port, host="127.0.0.1", *, attempts=3, timeout=0.25)` | **impure** | Bounded bind proof | `PortUsabilityProof` |
| `probes.spark_warning()` | **impure** | Loader degraded-provisioning signal | `str \| None` |
| `apply(plan, runtime, *, facts=None)` | **impure** | Execute the plan; terminal report | `CampaignReport` |
| `campaign_outcome(transitions, facts=None)` | pure | Aggregate per-service outcomes (L4) | `(verdict, cause, detail)` |
| `export_env(env_map, environ)` | **impure** | Write the L3 map; invents nothing | `dict[str, str]` |
| `render(report)` | pure | Final report text | `str` |
| `default_runtime(...)` | **impure** | Wire WT panes + real DB preflight | `Runtime` |
| `probes.probe_startup_evidence(fact, context)` | **impure** | Declared evidence, read-only | `(bool, str)` |
| `probes.observe_ports(ports)` | **impure** | Listeners + TIME_WAIT, tree-aware | `dict[int, PortObservation]` |

### Quick Example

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
print(start.verdict.value, start.cause.value, [(s.identity, s.action.value) for s in start.services])
```

---

## Managed Service Set (D6)

| Identity | Launch | Port key | Evidence | Required | depends_on | evidence_requires |
|---|---|---|---|---|---|---|
| `access` | `-m Gepetto.EC.file_service.adapters.http_adapter` | `services.access.port` | `URL /health` | **yes** | — | — |
| `router` | `-m uvicorn Gepetto.EC.router.service:app --host --port` | `services.router.port` | `URL /api/health` | **yes** | — | — |
| `workerbee` | `-m Gepetto.EC.workerbee.http_adapter` | `services.workerbee.port` | `URL /health` | no | — | — |
| `m2` | `-m Gepetto.M2.service` | `services.m2.port` | `URL /health` | no | — | — |
| `caddy` | `{paths.caddy_bin} run --config {paths.caddyfile}` | `services.caddy.port` | `PROXIED_URL /access/health` | **yes** | — | `access` |

OUT of managed scope (P7): ChatGPT tunnel, MCP stdio adapters (`external_1`, `external_2`).

`router` evidence returns 200 for process liveness only; the backend verdict is in the body and is not a readiness contract (D3 fence).

---

## Port Classes (AC4)

| Class | Condition | Final? |
|---|---|---|
| `OWNED_BY_EXPECTED` | listener present AND signature matches listener or an ancestor | yes |
| `FOREIGN_CONFLICT` | listener present, no signature match | yes |
| `TRANSIENT_CANDIDATE` | TIME_WAIT > 0, no listener, no proof | **no** |
| `FREE` | no listener + no TIME_WAIT, or candidate with `proof.usable=True` | yes |
| `TEMPORARILY_UNAVAILABLE` | proof failed, or observation absent | yes |

Owner match folds path case and slash direction. Matching walks `command_line` then `ancestor_command_lines` (uv trampoline: the socket owner is the grandchild).

---

## Plan Actions and Verdict (L4)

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

Campaign terminals are exactly `READY | DEGRADED_USABLE | FAILED` (L4, concept v1.2). There is no campaign-level `CONFLICT` or `BLOCKED`.

Verdict precedence, evaluated in order:

| # | Condition | Verdict | `cause` |
|---|---|---|---|
| 1 | preflight failed | `FAILED` | `PREFLIGHT_FAILED` |
| 2 | any required service `CONFLICT` | `FAILED` | `CONFLICT` |
| 3 | any required service `BLOCKED` | `FAILED` | `BLOCKED` |
| 4 | any service `START` or `WAIT_PORT` | `PROCEED` | `NONE` |
| 5 | all required running, some non-required not | `DEGRADED_USABLE` | `NONE` |
| 6 | all running | `READY` | `NONE` |

`STARTUP_FAILURE` is declared in `CampaignCause` for AP-2 apply; the planner never produces it.

**Classified-cause invariant (P10), enforced in `StartPlan.__post_init__`:** `FAILED` requires a cause, and only `FAILED` may carry one. Constructing a violation raises `ValueError`. The campaign `cause` is service-state level; the offending service keeps its finer `BlockReason`, so `FAILED(cause=BLOCKED)` still resolves to e.g. `PORT_STILL_UNAVAILABLE` via `for_service(...).reason`. Nothing is flattened.

### PROCEED fence (L4, concept v1.2)

`PROCEED` is an **internal planner decision only**. It is:

- never a service state;
- never a campaign outcome;
- never persisted, reported, or exposed as lifecycle state.

`StartPlan.is_terminal` is the guard (`False` only for `PROCEED`). Any consumer that reports a campaign result must treat a `PROCEED` plan as "not yet run", not as an outcome. `WAIT_PORT` is likewise a plan action, never a terminal state.

---

## Preflight Checks (AC6b)

| Check | Fails when |
|---|---|
| `bundle_marker` | `config/runtime.json` not found under bundle root |
| `interpreter` | interpreter path missing |
| `caddy_binary` / `caddyfile` | `paths.caddy_bin` / `paths.caddyfile` not a file |
| `windows_terminal` | `wt.exe` not on PATH (prerequisite, not an assumption) |
| `config_loadable` | `load_config()` raised |
| `persistence_dry_run` | dry-run exit != 0, or not executed |
| `env_derivable` | a required `GEPETTO_*` has no `ENV_OVERRIDES` entry or no config value |
| `facts_resolvable` | a service-fact placeholder does not resolve |
| `spark_provisioning` | never fails — carries the loader warning into the report |

A failed preflight returns an **empty** `env_map` and `context`. AC6(a) — interpreter existence at entry — belongs to the wrapper (AP-3), not here.

### L3 ENV Mapping

Required keys = union of declared `env_requirements` (currently `caddy` only, 9 keys). Each key resolves via `Gepetto.config.loader.ENV_OVERRIDES[key] -> dotted path -> config value`. No defaulting, no precedence logic. `GEPETTO_SPARK_HOST` is deliberately NOT required (the legacy launcher invented it by re-parsing the endpoint URL).

---

## Dependencies

**Requires:** Python stdlib + `Gepetto.config.loader` (import identity `Gepetto.config.loader`, never `config.loader`).
**Used By:** nothing yet — AP-2 apply, AP-3 wrappers.

---

## Ownership Note (D7)

Module is EC-owned at `Gepetto/EC/bootstrap/`. The stable entry wrappers (AP-3) live at `Gepetto/bin/` and are **owned by this module** despite that location: AC2 requires the external address never to follow module layout. Location != ownership.

---

## Apply (AP-2)

Fixed order in `campaign.apply`, every step a constraint:

| # | Step | Why it sits here |
|---|---|---|
| 1 | acquire campaign lock | before anything mutates, so a second invocation refuses instead of racing (L1) |
| 2 | mutating `Gepetto.persistence preflight` | the pre-spawn DB step, semantics unchanged, relocated into apply where mutation belongs |
| 3 | ENV export from `plan.env_map` | P5: the Caddyfile dereferences `GEPETTO_*` at process start |
| 4 | pane spawns for `PlanAction.START` only | one `wt.exe` argv list, all panes, no shell |
| 5 | bounded startup-evidence waits | `evidence_requires` gated; no monitor, no unbounded poll |
| 6 | final report → release lock → return | release on **every** terminal outcome |

**Service outcomes** (Frame §9 state concepts, a third vocabulary distinct from plan actions and campaign terminals): `READY`, `ALREADY_RUNNING`, `STARTUP_FAILURE`, `BLOCKED`, `CONFLICT`, `NOT_STARTED`.

**Campaign lock**: `<logs_dir>/bootstrap-campaign.lock`, JSON, created with `O_CREAT|O_EXCL`. Stale = recorded pid not live → cleared and reported as a warning. Live foreign holder → `FAILED(cause=CONFLICT)` with nothing else touched. `release()` never removes a lock that is no longer ours.

**Capture**: `<logs_dir>/bootstrap/<service>.log` (truncated per campaign — that truncation *is* the current/last retention policy) plus `<logs_dir>/bootstrap/campaign.json`. Pane scripts tee, so output reaches the file **and** stays live on screen.

**Exit codes**: `CampaignReport.exit_code` is 0 for `READY` and `DEGRADED_USABLE`, 1 for `FAILED`. A service exit code is recorded only when the seam can observe one — the WT seam cannot (`wt.exe` returns before the service does) and honestly reports `None`.

---

## Constraints

| ID | Constraint |
|---|---|
| D2 | No resident monitor, no STOP/RESTART lifecycle. After campaign exit **no lifecycle authority exists**; window-close is uncategorized operator destruction, not a `REQUESTED` transition. No later AP may grow a mini-monitor here. |
| D2 | **Nothing is ever torn down.** A failed campaign leaves what it started running; the report names those services, their ports and `window-close = stop`. There is no teardown path in this module and adding one is a design change, not a fix. |
| P2 | Panes hold themselves open after a service exits, and the bootstrap process contains **no** interactive read. The pane-side hold is the service-lifetime model; a `Read-Host` in the bootstrap would be the legacy defect returning. |
| P5 | config -> ENV export **before** Caddy spawn; Caddy verified **after** backends |
| P6 | Caddy keeps no admin endpoint; evidence is proxied |
| AC8 | Config read only via the three loader callables; no ENV precedence knowledge |
| L3 | Apply writes only the keys in `plan.env_map`, values unchanged. It derives nothing. |
| — | `plan()` never calls `exit()`, never spawns, never touches the OS |
| — | No service-name-specific branch outside `facts.py` — asserted by test over `campaign.py`'s source |

---

## Gotchas

- `TRANSIENT_CANDIDATE` is **not** a decision. Acting on it without a proof reintroduces the F5 race.
- Absent evidence is **not** success: `OWNED_BY_EXPECTED` without an evidence observation is `BLOCKED`, never `ALREADY_RUNNING`.
- `prove_port_usable` does **not** set `SO_REUSEADDR` — on Windows that would answer a different question than the service's own bind.
- Adding a `conftest.py` under `tests/` would mark this module as global test infrastructure to the evidence planner; shared builders live in `tests/support.py` for that reason.
- **Never use `os.kill(pid, 0)` on Windows.** CPython maps signal 0 to `CTRL_C_EVENT` and calls
  `GenerateConsoleCtrlEvent`, delivering a Ctrl+C to the whole console process group — it does not
  ask whether a process exists, it interrupts the caller's own toolchain. `lock.process_is_live`
  splits on platform: Win32 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `GetExitCodeProcess`
  via stdlib `ctypes`. No `psutil` — it is dev-group only and promoting it touches the MX surface.
  A regression test asserts `os.kill` is never reached on win32.
- Lock staleness needs **pid + `start_marker`** (process creation time). Pid alone is reused by the
  OS. When identity cannot be confirmed the lock reads as **live**: one refused campaign is the
  safe failure, two concurrent campaigns is not.
- `probes.py` is the only module here that touches the machine **in the decision core**. Keep it that way or the purity test in `test_plan.py` fails. Apply (`campaign`/`spawn`/`lock`/`capture`) is impure by design and is excluded from that guard.
- The pane seam reports `exit_code=None` **always**. That is honest, not missing: `wt.exe` returns as soon as the panes exist. Do not "fix" it by inventing a code.
- `wt.exe` is invoked with an **argv list**, never a command string through `cmd /c`. The string form is where the genesis quoting defect lived.
- Pane shell is a resolved absolute `pwsh` (PowerShell 7), never the literal `"powershell.exe"` — that literal is why every legacy service ran under 5.1 regardless of the invoking edition.
