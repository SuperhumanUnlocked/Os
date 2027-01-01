# M² Governance — Fact Sheet

**Component:** `os_organism.M2`
**Purpose:** Route Workbench execution and decide governed capability calls across channels.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ee633067950865b57c8111fd6d13d437620db3d2`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

## Authority boundaries

| Owner | Owns | M² relation |
|---|---|---|
| MK (`MK/governance`, `MK/policies`) | policy data: the client roster, `clients.grants`, bindings, system permissions; `worker_policy.yaml`, `worker_instructions.yaml` | M² reads it (MK store injected or opened read-only); never writes it |
| EC (`EC/contracts`, `EC/file_service`, `EC/registry`) | what a capability is (catalog, actions, channels), its containment and execution; the Registry rows | M² decides; EC prepares and executes. M² reads `RuntimeInstance` rows, never writes them |
| M² | the decision (`CapabilityGate`), the per-channel projection, the `/execute` route, the Worker governance bundle, sessions and pending approvals | — |

**Thin router (AD-3.8):** `/execute` does three lookups and one forward. M² MUST NOT parse tasks, inspect
tool history, preflight, or manage Worker loop state, and MUST NOT import `os_organism.EC.workerbee`
(AST scans: `M2/tests/test_execution_router.py`, `EC/workerbee/tests/integration/test_e2e.py`). It
imports `EC.registry`, `EC.contracts` and `EC.file_service`. Runtime MK imports include `MKStore` and `GOVERNANCE_REFUSALS`
(`caller_gate.py`; `capability_gate.py` imports MK for typing only). Edge counts are pinned in
`tools/check_import_boundaries.py`.

**Library consumers:** S1 (EC file service) imports `ConfirmationHub`,
`SessionManager`, the SQLite session stores, the action `REGISTRY`, `OperationRouter` and the flow
wire projection/rendering modules; E3 `comms_harness/capture.py` imports `service.load_worker_instructions`.

## HTTP interface

Port `services.m2.port` (per-instance table: `os_organism/config/FACT_SHEET.md`; production 8200),
reached by the UI through Caddy `/m2/*`. S5 (Worker) is not Caddy-exposed: M² is the only entry to
Worker execution.

| Endpoint | Method | Purpose | Response |
|---|---|---|---|
| `/execute` | POST | Route one chat/Worker request | 200 `ExecuteResponse` (worker/chat union); 4xx/5xx `ExecuteErrorDTO` (`kind=error`). Echoes `X-Correlation-Id` |
| `/ui/execute/result/{correlation_id}?client_slot=` | GET | Rehydrate a captured `/execute` result | `ExecuteResultStatusDTO`: `status` ∈ `unknown`/`pending`/`completed`/`expired` (+ `result` when completed, `created_at` when a row exists); 400 invalid id; 403 caller gate |
| `/api/profiles` | GET | Registry profiles + live Ollama list (Agent `/runtime/ollama/models`, best-effort) | `list[UnifiedProfileDTO]`; 503 `{"error": "Registry DB not available"}` when the Registry cannot be opened |
| `/api/worker/models` | GET | Worker-capable, non-Ollama Registry rows | `list[WorkerModelDTO]`; empty list on an ordinary Registry read failure (logged) |
| `/health` | GET | Registry readable + worker-eligible count | 200 `{"status":"healthy","worker_eligible_count":int}` (0 is valid); 503 `{"status":"unhealthy","worker_eligible_count":null,"registry_error":<code>}` |

`service.ExecuteRequest` requires `message` and `runtime`. Other fields are `model_id`, `correlation_id`, `client_slot`, `max_tokens`, `messages`. See `dtos/ui/execute.py` for response types and `transport_error_status`, `dtos/ui/profiles.py` for model DTOs.

### Refusals and readiness

| Surface | Contract |
|---|---|
| Registry, governance or access | Propagate `service._PRODUCTIVE_REFUSALS` uncached to HTTP 503 with `code` and path-bearing `detail` (`caller_gate.refusal_payload`). Includes productive admission, missing store and schema refusals. Never translate to caller denial or absent result. |
| Worker projection | `flow/execution_router.py:decide_route` re-raises `caller_gate.PRODUCTIVE_REFUSALS` from `worker_tools()` before either forward. Ordinary projection errors log and leave the bundle absent. |
| Public health | Log path privately. Return only the `EC/registry/store.py` `OPEN_REFUSALS` code in `registry_error` (including `REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`, `STORE_MISSING`, `GENERATION_FROZEN`, `GENERATION_INCOMPLETE`, `FOREIGN_GENERATION`) or `REGISTRY_UNAVAILABLE` for other failures. |
| Consumers | `EC/bootstrap/facts.py` requires 200. Running with 503 → convergence `BLOCKED`, no respawn/restart. `os_organism/smoke_test.ps1` fails non-2xx. |

### Request gates on the UI rails (`/execute`, `/ui/execute/result/…`)

In this order, before any store access other than the gate's own:

1. **Caller gate** (`caller_gate.resolve`), fail-closed 403 `ExecuteErrorDTO`:
   `CALLER_GATE_NO_TRANSPORT`, `CALLER_GATE_STORE_UNAVAILABLE` (dev store absent/unreadable),
   `SLOT_UNKNOWN` (unknown/inactive slot or no active `ip_allowlist` binding),
   `CALLER_BINDING_MISMATCH`. The claimed `client_slot` must be an active MK client with an active
   `ip_allowlist` binding (exact IP or CIDR) containing the effective origin: the last
   `X-Forwarded-For` entry only when the immediate peer is the trusted Caddy host
   (`OS_ORGANISM_CADDY_HOST`, default `127.0.0.1`), else the peer address. Process-anchor bindings alone never resolve here. A productive refusal of the MK store is 503,
   not 403.
2. **Correlation contract** (`correlation_contract.py`), 400: `/execute` requires a body
   `correlation_id` (`CORRELATION_REQUIRED`) that is a canonical lowercase UUIDv4
   (`CORRELATION_INVALID`); a stray `X-Correlation-Id` header must equal it
   (`CORRELATION_MISMATCH`). M² never mints or repairs an id (the UI is its single source).

### Result capture

`service._get_result_store` → `flow/stores/sqlite_result_store.py` → access DB `execution_results`. Arm pending after both gates, then capture the render subset. Ordinary arm/completion failure logs without changing the response. An absent dev DB or missing table disables capture. Productive SQLite errors during the initial readiness probe propagate.

GET validates the path UUID after caller resolution. Lookup by slot and ID makes absent and foreign rows byte-identical (`unknown`, anti-IDOR). Ordinary lookup errors also yield `unknown`. Expiry overrides completion. Invalid completed JSON yields a null result.

### `/execute` routing

| Ordered branch in `service.execute` | Action |
|---|---|
| Request runtime `ollama` | Require model ID (400). Forward directly to S2 Ollama without Registry or bundle. |
| Otherwise | Fresh Registry or 503 `registry_unavailable`. Missing ID → 400 `missing_model_id`. Empty `list_instances_for_model` → 404 `model_not_found`. |
| `select_instance` → `decide_route` | Ollama row, non-Worker or paused → S2 `/api/heavy/chat`. |
| Eligible Worker | S5 unreachable → 503 `execution_routing_failed`, no chat fallback. Absent bundle → 400 `execution_routing_failed`. Otherwise S5 `/run` with bundle and dynamic endpoint. |
| Forward failure | Timeout → 504, unreachable or upstream non-200 → 502. For S2 chat an upstream 504 retains the existing timeout code in the captured error while the outer HTTP status remains 502. For an eligible running vLLM Heavy long chat only, bound the enclosing forward to 1860 seconds and pass the selected profile and correlation to the Router. Trial stays direct. Forward only locally generated failure details, excluding response bodies and exception text. |

- **Selection:** RUNNING first, then runtime priority, then `runtime_profile_id`. With nothing RUNNING (ordinary during startup and model
  switching) M² routes on the best available row and logs a warning; the bundle states it
  (`runtime_running`). Runtime priority: `vllm` 0, `trt`/`tensorrt` 1, `sglang` 2, unknown last.

- **Dynamic `llm_endpoint`**: resolved per request from a fresh `RegistryStore` (a long-lived
  connection would pin a stale WAL snapshot across processes): the running Heavy on `spark`
  (`get_running_heavy_instance`, deterministic first by `runtime_profile_id` when several run —
  interim single-Heavy routing), projected through the typed runtime-target config, `+ /v1`. No
  running Heavy or an ordinary lookup failure → `None`, and S5 uses its default. `RuntimeConfigError` propagates.
- **Messages passthrough** (S2 path): M² forwards `messages` as received (never to S5). The `{role, content}`
  sanitization and the 50 messages / 100 000 chars cut are the Workbench UI's
  (`EC/ui/js/views/chat/chat-session.js`), so they hold only for UI callers.

## Worker governance

`policy/governance_bundle.py` combines MK policy with per-request Registry `runtime_instances` values. `resolve_context_limit` takes the smaller of `worker_context_limit` and `context_ui_max`, the sole available value, or omits `context_limit` if both are absent.

- **One eligibility source, `worker_capable`:** routing and the bundle's semantic `capabilities`
  (`["chat","worker"]` / `["chat"]`) both read it.
- **Tools:** rebuild `permissions.allowed_tools` per task from MK grants for `internal_2` on `worker` (`policy/FACT_SHEET.md`).
- **Temperature:** `forward_to_s2` sends none, so S2 applies the active profile's
  `default_temperature`; the Ollama forward sends `0.7`.
- **`profile.runtime_context_ceiling`** = the Registry row's `context_ui_max`, only while that row is
  `RUNNING` (Router records RUNNING after validated resolve, exec, health and warmup); else `None`.
  The legacy `max_seq_len` column is not read; `UnifiedProfileDTO.max_seq_len` keeps its wire name
  but carries `context_ui_max`.

**`max_tokens` resolution: request value > profile `default_max_tokens` > path fallback.**

| Path | Rule |
|---|---|
| Heavy chat (S2) | `forward_to_s2` sends `max_tokens` only when the request states one; else the Router resolves the profile value, then 2048 (`os_organism/EC/router/FACT_SHEET.md`, `/api/heavy/chat`) |
| Worker (S5) | bundle `max_tokens` = `default_max_tokens or 4096`; a truthy request value replaces it, capped at the bundle's `context_limit`; with no `context_limit` the request value is dropped with a warning (and S5 refuses such a bundle 422 `missing_context_limit`). The Worker's own context-fit cut then applies (`EC/workerbee/result_envelope.py`; `os_organism/EC/workerbee/FACT_SHEET.md`) |
| Ollama | no Registry row: `max_tokens or 2048` |

The UI's "Profile default" max-tokens entry sends no `max_tokens`
(`os_organism/EC/ui/FACT_SHEET.md`; source `EC/ui/js/views/chat/chat-view.js`).

## Configuration

**MK policy files** (`MK/policies/`, read once in the lifespan through
`config.yaml_strict.strict_safe_load`):

| File | Holds |
|---|---|
| `worker_policy.yaml` | Worker safety limits and loop policy (reason map, failure-class budgets, turn degeneration). The Worker's tools are its MK grants, not listed here |
| `worker_instructions.yaml` | approved Worker instruction bundle (system prompt, codebase overview, AD-3.10); absent → S5 defaults |

An absent file logs a warning and yields `{}` (degraded path). A malformed file — including a
mapping that declares one key twice — fails M² startup: a duplicated `limits`/`permissions` key
resolved last-wins would silently govern every Worker run.

**Service URLs** come from typed projections of `os_organism.config.loader.load_config()`
(`os_organism/config/FACT_SHEET.md`): `services.workerbee` (S5), `services.router` (S2), the
runtime-target Agent endpoint (Ollama discovery) and the Heavy projection (Registry keeps port/path
authority). Missing or invalid config fails explicitly — never `{}`, never loopback defaults; no
direct runtime-target env read. A Bootstrap child also verifies `OS_ORGANISM_CONFIG_FINGERPRINT`.

**Bind:** Keep `services.m2.host` on loopback (`127.0.0.1`, default). Use a forwarded local port for remote access. `LocalHostGuard` checks only the HTTP `Host` header. It neither restricts the network peer nor validates the bind address. A non-loopback listener can still accept requests carrying an allowed `Host` (`os_organism/EC/contracts/FACT_SHEET.md`, *LocalHostGuard*).

**Host guard:** `EC.contracts.local_host.LocalHostGuard` is the outermost layer: a `Host` other than
`127.0.0.1` / `localhost` / `[::1]` (any port, case-insensitive) → 421 `host_not_allowed`; missing,
repeated or malformed → 400 `host_invalid`; no test host is admitted (in-process tests use
`http://127.0.0.1`). Any later middleware must be added before it in `service.py`
(`EC/bootstrap/tests/test_facts.py::test_every_served_app_has_the_local_host_guard_outermost`).

### Store admission and startup

Use `state_root.registry_db_path()` and `caller_gate` (`access_db_path`, `governance_store`) via persistence. Lane stores use `os_organism/var/data/<role>/<role>.db`. Productive generation releases use `<StateRoot>/generations/<release id>/<role>/<role>.db`, older base releases omit the generation segment.

`os_organism/persistence/FACT_SHEET.md` (*Store generations*, *Release build*) owns admission. Identity follows executing code (`state_root.release_identity()`). Normal productive access requires the active release and admitted stores. A rechecked `BuildContext` admits only its authorized BUILDING target, never a lane service pointed at productive state.

- Lifespan requires Registry. Missing DB or refused root → fatal with code, no empty creation. `_get_fresh_store` returns `None` only on ordinary open failure.
- `identity/stores/_sqlite_conn.py` never creates productive access state. Schema mismatch → `PRODUCTIVE_RELEASE_INSTRUCTION` or lane `python -m os_organism.persistence migrate up --db access`.
- S5 optional at startup. Offline → `worker_ready=false` on both profile/model lists. Chat remains available independently.

## Layout

| Path | Holds |
|---|---|
| `flow/execution_router.py` | `decide_route`, `forward_to_s5` / `forward_to_s2` / `forward_to_s2_ollama`, `normalize_s2_response` |
| `flow/operation_router.py` | `OperationRouter.compose`, `route_capability`, `route_read`, `route_read_multi`, `route_write`, `route_poll`, `system_policy` → `policy/FACT_SHEET.md` |
| `flow/confirmation_hub.py`, `operation_result.py`, `validation_outcome.py` | S1 pending write/move lifecycle (approval re-authorizes through the gate); typed `OperationResult`; payload check before an approved request executes |
| `flow/action_registry.py`, `operation_params.py`, `routed_results.py`, `surface_projection.py`, `wire_renderers.py`, `wire_result.py` | action `REGISTRY`, params, routed results and wire projection for the S1 adapters |
| `flow/stores/` | pending store (SQLite) and result store |
| `identity/` | `SessionManager`; session and session-request stores (SQLite + in-memory); `stores/_sqlite_conn.py` (guarded access-DB opener) |

## Start

Production stack entry `D:\Os\Prod\os.cmd start` (pane `PROD [core] M2 Service :8200`) runs `python -m os_organism.M2.service` from the release root with its interpreter and instance config. Lane stack entry `D:\Os\Dev_Lane1\bin\os.cmd start`.

Standalone Lane 1 debug from the worktree root (`package = false`). Never use bare `uv run`, which can resync the shared environment under running processes.

```powershell
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m os_organism.M2.service
```

## Test / smoke

```powershell
Set-Location D:\Os\Dev_Lane1
$scratch = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
.\.venv\Scripts\python.exe -m pytest os_organism\M2 -q --basetemp=$scratch

# port = services.m2.port of the instance (production 8200; lanes: os_organism/config/FACT_SHEET.md)
curl.exe http://127.0.0.1:8200/health
curl.exe http://127.0.0.1:8200/api/profiles
curl.exe http://127.0.0.1:8200/api/worker/models
```

Manual pytest includes `tier_b` shape/format tests. T1/T2 deselect them, T3 full includes them. See `tests/test_execution_router.py::TestWorkerProjectionPerTask` for the productive 503/no-forward contract.

DevInfra binds tests by `pytest.mark.os_organism_proof("<slot>")` marks (slot ids are defined in the
DevInfra export's `os_devinfra/quality/catalog_slots.py`). Here: `policy/tests/test_capability_gate.py`
(`m2.capability_gate.oracle`), `policy/tests/test_granular_actions.py`
(`m2.worker_policy_actions.oracle`, `m2.action_vocabulary.wiring`),
`identity/tests/test_session_manager.py` and `identity/tests/test_session_request_store.py`
(`m2.sessions.oracle`). Renaming, moving or untagging them can leave a slot empty (`SLOT_EMPTY`).
