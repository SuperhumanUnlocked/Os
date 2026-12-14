# M² Governance — Fact Sheet

**Component:** `os_organism.M2` — the execution router of the Workbench (`/execute`) and the
permission authority for every governed capability call (library, see `policy/FACT_SHEET.md`).

## Authority boundaries

| Owner | Owns | M² relation |
|---|---|---|
| MK (`MK/governance`, `MK/policies`) | policy data: the client roster, `clients.grants`, bindings, system permissions; `worker_policy.yaml`, `worker_instructions.yaml` | M² reads it (MK store injected or opened read-only); never writes it |
| EC (`EC/contracts`, `EC/file_service`, `EC/registry`) | what a capability is (catalog, actions, channels), its containment and execution; the Registry rows | M² decides; EC prepares and executes. M² reads `RuntimeInstance` rows, never writes them |
| M² | the decision (`CapabilityGate`), the per-channel projection, the `/execute` route, the Worker governance bundle, sessions and pending approvals | — |

**Thin router (AD-3.8):** `/execute` does 3 lookups + 1 forward. M² MUST NOT parse tasks, inspect
tool history, preflight, or manage Worker loop state, and MUST NOT import `os_organism.EC.workerbee`
(AST scans: `M2/tests/test_execution_router.py`, `EC/workerbee/tests/integration/test_e2e.py`). It
imports `EC.registry`, `EC.contracts` and `EC.file_service`; its one MK import is `MKStore`
(`caller_gate.py`; `capability_gate.py` imports MK for typing only). Edge counts are pinned in
`tools/check_import_boundaries.py`.

**Dual role:** HTTP service AND library. S1 (EC file service) imports `ConfirmationHub`,
`SessionManager`, the SQLite session stores, the action `REGISTRY`, `OperationRouter` and the flow
wire projection/rendering modules; E3 `comms_harness/capture.py` imports `service.load_worker_instructions`.

---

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

DTOs: `dtos/ui/execute.py` (`ExecuteResponse`, `ExecuteErrorDTO`, `ExecuteResultStatusDTO`,
`transport_error_status`), `dtos/ui/profiles.py` (`UnifiedProfileDTO`, `WorkerModelDTO`). The
`/execute` request body (`ExecuteRequest`) is untyped beyond its fields: `message`, `runtime`,
`model_id`, `correlation_id`, `client_slot`, `max_tokens`, `messages`.

**Productive-authority refusals → 503, with one exception.** A store M² reads (Registry, MK governance,
access) that lies on a productive state root this code may not use, is missing there
(`STORE_MISSING`), or is at another schema (`SCHEMA_VERSION_MISMATCH`) raises a refusal that is never
swallowed, never a 403, never cached: the app-level handler answers 503
`{"code": <code>, "detail": "<path> <detail>"}` (`service._PRODUCTIVE_REFUSALS`,
`caller_gate.refusal_payload`). `/health` has its own body: `registry_error` is the refusal's code
(`REGISTRY_MISSING`, `NOT_PRODUCTION_ROOT`, `STORE_MISSING`, `GENERATION_FROZEN`,
`GENERATION_INCOMPLETE`, `FOREIGN_GENERATION`, …; `EC/registry/store.py` `OPEN_REFUSALS`) or
`REGISTRY_UNAVAILABLE` for any other failure (locked/damaged DB). The body carries no path (the
endpoint is unauthenticated); the log line does.

**Exception — Worker projection in `decide_route`.** `flow/execution_router.py` `decide_route` wraps
`worker_tools()` in `except Exception`, so any refusal raised while the Worker capability projection
reads the MK store (a productive refusal included) is logged, leaves the bundle unassembled and is
answered **400** `execution_routing_failed` (`service.py`: 503 only when the routing reason contains
`unavailable`, else 400). Do not read a 400 `execution_routing_failed` on a worker-capable model as
a client error: check the M² log for the projection's refusal.

**`/health` is truthful** — an unreadable Registry is never 200 with count 0. Consumers read the
status code: the boot campaign's startup evidence (`EC/bootstrap/facts.py`, 200 = ready) and
`smoke_test.ps1` (non-2xx = FAIL); the convergence planner classifies a running M² answering 503 as
`BLOCKED` (no second spawn, no restart).

### Request gates on the UI rails (`/execute`, `/ui/execute/result/…`)

In this order, before any store access other than the gate's own:

1. **Caller gate** (`caller_gate.resolve`), fail-closed 403 `ExecuteErrorDTO`:
   `CALLER_GATE_NO_TRANSPORT`, `CALLER_GATE_STORE_UNAVAILABLE` (dev store absent/unreadable),
   `SLOT_UNKNOWN` (unknown/inactive slot or no active `ip_allowlist` binding),
   `CALLER_BINDING_MISMATCH`. The claimed `client_slot` must be an active MK client with an active
   `ip_allowlist` binding (exact IP or CIDR) containing the effective origin: the last
   `X-Forwarded-For` entry only when the immediate peer is the trusted Caddy host
   (`OS_ORGANISM_CADDY_HOST`, default `127.0.0.1`), else the peer address. Externals
   (process-anchor bindings only) never resolve here. A productive refusal of the MK store is 503,
   not 403.
2. **Correlation contract** (`correlation_contract.py`), 400: `/execute` requires a body
   `correlation_id` (`CORRELATION_REQUIRED`) that is a canonical lowercase UUIDv4
   (`CORRELATION_INVALID`); a stray `X-Correlation-Id` header must equal it
   (`CORRELATION_MISMATCH`). M² never mints or repairs an id (the UI is its single source).

**Result capture** (`flow/stores/sqlite_result_store.py`, table `execution_results` in the access DB,
location via `caller_gate.access_db_path()` = `DEFAULT_DB_REGISTRY["access"].db_path`): `/execute`
arms a pending row on receipt and stores the render subset of the outcome on completion. Ordinary
capture failures are fail-open (logged, response unchanged). On a dev root, an absent access DB or a
missing `execution_results` table makes capture a no-op; on a productive root an absent store is
`STORE_MISSING` and every refusal propagates (503). The opener (`identity/stores/_sqlite_conn.py`)
never creates a productive `access.db` and refuses a schema mismatch with the advice
`PRODUCTIVE_RELEASE_INSTRUCTION` (productive) or `python -m os_organism.persistence migrate up --db access`
(lane). In the result endpoint a foreign-slot claim and an absent row both answer `unknown`,
byte-identical by design (anti-IDOR).

### `/execute` routing

```
POST /execute → caller gate (403) → correlation contract (400) → arm result row
  runtime == "ollama" → S2 Ollama pass-through (no Registry, no governance bundle); missing model_id → 400
  otherwise (vllm | trt | tensorrt | sglang):
    fresh RegistryStore           → 503 registry_unavailable if it cannot be opened
    list_instances_for_model      → 404 model_not_found if empty (400 missing_model_id without model_id)
    select_instance               → RUNNING first, then runtime priority, then runtime_profile_id
    decide_route (flow/execution_router.py) on RuntimeInstance.worker_capable / worker_status / S5 reachability:
      worker_capable=False or worker_status=paused         → S2 chat (/api/heavy/chat)
      worker_capable + S5 online + bundle assembled          → S5 /run with governance bundle + dynamic llm_endpoint
      worker_capable + S5 unreachable                         → 503 execution_routing_failed (no chat fallback)
      bundle not assembled (e.g. capability projection unreadable) → 400 execution_routing_failed
  transport errors (forward_*): timeout 504, unreachable 502, upstream non-200 502
```

- **Instance selection never refuses.** With nothing RUNNING (ordinary during startup and model
  switching) M² routes on the best available row and logs a warning; the bundle states it
  (`runtime_running`). Runtime priority: `vllm` 0, `trt`/`tensorrt` 1, `sglang` 2, unknown last.
- **Ollama is never a Worker target**: runtime `"ollama"` always goes to S2 chat.
- **Dynamic `llm_endpoint`**: resolved per request from a fresh `RegistryStore` (a long-lived
  connection would pin a stale WAL snapshot across processes): the running Heavy on `spark`
  (`get_running_heavy_instance`, deterministic first by `runtime_profile_id` when several run —
  interim single-Heavy routing), projected through the typed runtime-target config, `+ /v1`. No
  running Heavy or a failed lookup → `None`, and S5 uses its default.
- **Messages passthrough** (S2 path): M² forwards `messages` as received. The `{role, content}`
  sanitization and the 50 messages / 100 000 chars cut are the Workbench UI's
  (`EC/ui/js/views/chat/chat-session.js`), so they hold only for UI callers.

---

## Worker governance

The bundle (`policy/governance_bundle.py`) is assembled from MK policy files + `runtime_instances`
columns, never hardcoded. Worker-governance columns (`worker_status`, `default_max_tokens`,
`default_temperature`, `worker_context_limit`, `worker_capable`) are read from the Registry DB at
request time (`state_root.registry_db_path()`).

- **One eligibility source, `worker_capable`:** routing and the bundle's semantic `capabilities`
  (`["chat","worker"]` / `["chat"]`) both read it.
- **Tools:** `permissions.allowed_tools` is the Worker client's projection
  `resolve_capabilities("internal_2", "worker")` from its MK grants, resolved per task (a revoked
  grant leaves the next task's tools without a restart). An unreadable projection fails the bundle
  closed (400 above). Detail: `policy/FACT_SHEET.md`.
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
| Worker (S5) | bundle `max_tokens` = `default_max_tokens or 4096`; a request value replaces it, capped at the bundle's `context_limit`; with no `context_limit` the request value is dropped with a warning (and S5 refuses such a bundle 422 `missing_context_limit`). The Worker's own context-fit cut then applies (`EC/workerbee/result_envelope.py`; `os_organism/EC/workerbee/FACT_SHEET.md`) |
| Ollama | no Registry row: `max_tokens or 2048` |

The UI's "Profile default" max-tokens entry sends no `max_tokens`
(`os_organism/EC/ui/FACT_SHEET.md`; source `EC/ui/js/views/chat/chat-view.js`).

---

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

**Bind:** keep `services.m2.host` on loopback (`127.0.0.1`, default). A non-loopback bind is
accepted by the config but serves nothing: requests to it carry that address as `Host` and the
Host guard answers 421. Remote clients come through a forwarded local port (e.g. an SSH tunnel to
`127.0.0.1`).

**Host guard:** `EC.contracts.local_host.LocalHostGuard` is the outermost layer: a `Host` other than
`127.0.0.1` / `localhost` / `[::1]` (any port, case-insensitive) → 421 `host_not_allowed`; missing,
repeated or malformed → 400 `host_invalid`; no test host is admitted (in-process tests use
`http://127.0.0.1`). Any later middleware must be added before it in `service.py`
(`EC/bootstrap/tests/test_facts.py::test_every_served_app_has_the_local_host_guard_outermost`).

---

## Dependencies

| Dependency | Use | Failure |
|---|---|---|
| Registry DB (`EC/registry`, local SQLite) | profiles, routing, endpoint | startup FATAL; runtime: `/health` 503, `/execute` 503 `registry_unavailable`, `/api/profiles` 503 |
| MK governance DB (`DEFAULT_DB_REGISTRY["governance"]`) | caller-gate roster/bindings; Worker projection | gate 403 `CALLER_GATE_STORE_UNAVAILABLE` (dev); productive refusal 503, except in the Worker projection (`decide_route`: 400 `execution_routing_failed`, see above); unreadable projection → bundle fails closed |
| Access DB (`DEFAULT_DB_REGISTRY["access"]`) | `execution_results` | see *Result capture* |
| S5 Worker (`services.workerbee`) | `/run` | degraded: `worker_ready=false` on `/api/profiles` and `/api/worker/models`; a worker-capable model's `/execute` → 503 (no chat fallback); chat models unaffected. M² starts without S5 (AD-3.9) |
| S2 Router (`services.router`) | chat passthrough | chat execution fails (502/504) |
| Agent (Spark) | live Ollama list | best-effort; Ollama profiles empty |

Registry DB is mandatory at startup: the lifespan opens `RegistryStore()` and raises on any failure;
the FATAL line leads with the refusal code (`REGISTRY_MISSING` — an absent DB, never created empty;
`NOT_PRODUCTION_ROOT` — a marked productive state root opened by non-production code). Per-request
opens (`_get_fresh_store`) return `None` on ordinary failures and re-raise productive refusals.

---

## Layout

| Path | Holds |
|---|---|
| `service.py` | FastAPI app, lifespan (policies, service URLs, Registry check), endpoints, instance selection, refusal handler |
| `caller_gate.py` | UI-rail caller gate; `access_db_path()` / `governance_store()` — M²'s seams onto the access and governance DB locations |
| `correlation_contract.py` | correlation-id validation |
| `flow/execution_router.py` | `decide_route`, `forward_to_s5` / `forward_to_s2` / `forward_to_s2_ollama`, `normalize_s2_response` |
| `flow/operation_router.py` | `OperationRouter`: the four governed steps (`route_capability`, `route_read`, `route_write`, `route_poll`), `compose`, `system_policy()` — see `policy/FACT_SHEET.md` |
| `flow/confirmation_hub.py`, `operation_result.py`, `validation_outcome.py` | S1 pending write/move lifecycle (approval re-authorizes through the gate); typed `OperationResult`; payload check before an approved request executes |
| `flow/action_registry.py`, `operation_params.py`, `routed_results.py`, `surface_projection.py`, `wire_renderers.py`, `wire_result.py` | action `REGISTRY`, params, routed results and wire projection for the S1 adapters |
| `flow/stores/` | pending store (SQLite) and result store |
| `identity/` | `SessionManager`; session and session-request stores (SQLite + in-memory); `_sqlite_conn.py` (guarded access-DB opener) |
| `policy/` | `CapabilityGate`, `CapabilityProjection`, `WorkerPolicy`, `GovernanceBundle` (`policy/FACT_SHEET.md`) |
| `dtos/ui/` | HTTP wire DTOs |
| `boundary/` | reserved, empty |

---

## Start

Production starts M² with the stack: `<ProdRoot>\os.cmd start` (pane `PROD [core] M2 Service :8200`,
`python -m os_organism.M2.service` on the release interpreter, cwd the code root, config
`<ProdRoot>\instance`, stores under `<StateRoot>`). A dev lane: `<LaneRoot>\bin\os.cmd start`.

Standalone on a lane (debugging) — call the lane interpreter directly, **never bare `uv run`**:
`uv run` syncs the shared lane `.venv` to the lock before Python starts, changing the environment
under every other process of the lane. The project is `package = false`, so the cwd (the worktree
root) is what makes `os_organism` importable:

```powershell
Set-Location <LaneRoot>
<LaneRoot>\.venv\Scripts\python.exe -m os_organism.M2.service
```

A lane M² opens the lane's dev Registry (`<LaneRoot>\os_organism\var\data\registry\registry.db`).
Pointed at the productive state root (instance config or `OS_ORGANISM_INSTANCE_DIR`), every
Registry open is refused `NOT_PRODUCTION_ROOT` — fatal at startup; at runtime `/health` 503 with
`registry_error`. Only the active production release may open productive stores.

## Test / smoke

```powershell
Set-Location <LaneRoot>
.\.venv\Scripts\python.exe -m pytest os_organism\M2 -q --basetemp=<scratch-dir>

# port = services.m2.port of the instance (production 8200; lanes: os_organism/config/FACT_SHEET.md)
curl http://127.0.0.1:8200/health
curl http://127.0.0.1:8200/api/profiles
curl http://127.0.0.1:8200/api/worker/models
```

`<scratch-dir>` is a basetemp private to the lane. Tests marked `tier_b` (shape/format only) run
only in the T3 full run; T1/T2 plans deselect them; a manual run includes them.

DevInfra binds tests by `pytest.mark.os_organism_proof("<slot>")` marks (slot ids are defined in the
DevInfra export's `os_devinfra/quality/catalog_slots.py`). Here: `policy/tests/test_capability_gate.py`
(`m2.capability_gate.oracle`), `policy/tests/test_granular_actions.py`
(`m2.worker_policy_actions.oracle`, `m2.action_vocabulary.wiring`),
`identity/tests/test_session_manager.py` and `identity/tests/test_session_request_store.py`
(`m2.sessions.oracle`). Renaming, moving or untagging them can leave a slot empty (`SLOT_EMPTY`).
