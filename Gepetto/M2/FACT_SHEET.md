# M² Governance - Fact Sheet

**Component:** Gepetto.M2  
**Fact Sheet Version:** v1.3.0
**Describes Code Version:** `fa212594`
**Last Updated:** 2026-11-19
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### HTTP Endpoints (`services.m2.port`: production 8200, Lane 1 18200, Lane 2 28200; via Caddy `/m2/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/execute` | POST | Unified execution — routes to S5 (worker) or S2 (chat) | 200: `ExecuteResponse` union (worker/chat DTOs); 4xx/5xx: `ExecuteErrorDTO` (kind=error) |
| `/ui/execute/result/{correlation_id}` | GET | Rehydrate a captured `/execute` result by `(client_slot, correlation_id)` (`client_slot` query parameter) | `ExecuteResultStatusDTO`: `status` ∈ `unknown` / `pending` / `completed` / `expired` (+ `result` when completed, `created_at` when a row exists); 400 invalid correlation id; 403 caller gate |
| `/api/profiles` | GET | Unified profile view from S0 Registry (+ live Ollama) | `list[UnifiedProfileDTO]`; 503 `{"error": "Registry DB not available"}` when the Registry cannot be opened |
| `/api/worker/models` | GET | Worker-capable models (capabilities + status) | `list[WorkerModelDTO]`; an empty list when the Registry read fails (logged) |
| `/health` | GET | Health check: the Registry is readable, plus its worker-eligible count | 200 `{"status": "healthy", "worker_eligible_count": int}` (0 is a valid count); 503 `{"status": "unhealthy", "worker_eligible_count": null, "registry_error": "REGISTRY_MISSING" \| "NOT_PRODUCTION_ROOT" \| "REGISTRY_UNAVAILABLE"}` when the Registry cannot be read |

### Request gates on the UI rails (`/execute`, `/ui/execute/result/…`)

Both endpoints run in this order, before any store access:

1. **Caller gate** (`caller_gate.resolve`), fail-closed 403 `ExecuteErrorDTO` with a typed `error`: `CALLER_GATE_NO_TRANSPORT`, `CALLER_GATE_STORE_UNAVAILABLE`, `SLOT_UNKNOWN`, `CALLER_BINDING_MISMATCH`. The claimed `client_slot` must be an active MK client with an active `ip_allowlist` binding containing the effective origin. The origin is the last `X-Forwarded-For` entry only when the immediate peer is the trusted Caddy host (`GEPETTO_CADDY_HOST`, default `127.0.0.1`), else the peer address. Externals (process-anchor bindings, no IP binding) never resolve on this rail.
2. **Correlation contract**, 400 `ExecuteErrorDTO`: `/execute` requires a body `correlation_id` (`CORRELATION_REQUIRED`) that is a canonical lowercase UUIDv4 (`CORRELATION_INVALID`); a stray `X-Correlation-Id` header must equal it (`CORRELATION_MISMATCH`). M² never mints or repairs an id; the id is echoed in `X-Correlation-Id`.

**Result capture** (`flow/stores/sqlite_result_store.py`, table `execution_results` in the access DB, `DEFAULT_DB_REGISTRY["access"].db_path`): `/execute` arms a pending row on receipt and captures the render subset of the outcome on completion. Capture is fail-open — it never blocks or alters a response — and is a no-op while the access DB is absent or lacks the `execution_results` table. In the result endpoint a foreign-slot claim and an absent row both answer `unknown`, byte-identical by design.

### Execution Routing

```
POST /execute {message, runtime, model_id, correlation_id, client_slot, ...}
  → caller gate (403) → correlation contract (400)
  → runtime == "ollama"  → S2 Ollama pass-through (no DB, no governance)
  → otherwise (vllm|trt|tensorrt|sglang):
      → fresh RegistryStore (503 registry_unavailable if it cannot be opened)
      → list_instances_for_model (404 model_not_found if empty)
      → select_instance: RUNNING first, then runtime priority, then runtime_profile_id
      → decide_route on RuntimeInstance.worker_capable + worker_status + S5 reachability
          → worker_capable=False or worker_status=paused → S2 Chat
          → worker_capable + S5 online + bundle assembled → S5 Worker (/run) with governance bundle + dynamic llm_endpoint
          → worker_capable + S5 unreachable → 503 execution_routing_failed (no chat fallback)
          → governance bundle not assembled (e.g. capability projection unreadable) → 400 execution_routing_failed
  → transport errors: timeout 504, unreachable / upstream non-200 502
```

**Instance selection never refuses.** With nothing RUNNING (ordinary during startup and model switching) M² routes on the best available row and logs a warning; the governance bundle states which it is (`runtime_running`). Runtime priority: `vllm` 0, `trt`/`tensorrt` 1, `sglang` 2, unknown last.

**M² is a thin structural router** — 3 lookups + 1 forward. MUST NOT parse tasks, inspect tool history, preflight, manage worker loop state, or import `EC.workerbee` (AD-3.8).

---

## Architecture

### Subdomains

| Domain | Path | Purpose |
|--------|------|---------|
| Flow | `flow/` | OperationRouter (the four governed steps, `route_capability`), ExecutionRouter (routing decision + forwards), ConfirmationHub (S1 pending writes and moves), pending and result stores, wire projection/rendering for the S1 adapters |
| Identity | `identity/` | SessionManager, session stores (SQLite + in-memory), SessionRequestStore |
| Policy | `policy/` | CapabilityGate + CapabilityProjection (the permission decision, see `policy/FACT_SHEET.md`), WorkerPolicy evaluation, GovernanceBundle assembly |
| Boundary | `boundary/` | Reserved (no current components) |

### Key Components

| Component | Purpose |
|-----------|---------|
| `service.py` | FastAPI app, `services.m2.port` (prod 8200 / L1 18200 / L2 28200), lifespan loads policies + service URLs, mandatory Registry DB |
| `caller_gate.py` | Fail-closed caller gate on the UI rails (effective origin + MK roster/binding); `access_db_path()` is M²'s one seam onto the access DB location |
| `correlation_contract.py` | Correlation-id validation (canonical lowercase UUIDv4) |
| `flow.ExecutionRouter` | S0-based routing decision (decide_route) + forwards (forward_to_s5, forward_to_s2, forward_to_s2_ollama) |
| `flow.OperationRouter` | The four governed steps (precheck, containment, authorize, execute) for every read, write, move, poll and generic capability call; the capability gate is consulted on each, and a gate fault fails closed. `compose(..., extra_action_kinds=)` adds the kind map of a cluster routed outside the file vocabulary to the derived one: only the S1 HTTP composition passes it (`observer_control`, BL-192 AP-6b), so the MCP composition decides those actions `unknown_action`. `system_policy()` (BL-194 B0-3) reads the gate's system policy state for the ops grant surface: `{available, reason}` from `gate.system_policy_available` / `gate.system_policy_reason`; the system clusters are not served |
| `flow.ConfirmationHub` | S1 pending write and move queue lifecycle (create / approve / reject / cleanup); approval re-authorizes the requester through the gate; approve/reject/get return typed `OperationResult` |
| `flow.OperationResult` | Frozen dataclass for Hub call results (`outcome`, `current_status`, `failure_class`, `reason`, `resolved_by`, `resolved_at`, `details`); shared vocabulary between Hub and HTTP/MCP adapters |
| `flow.ValidationOutcome` | Frozen result of the Hub's payload check before an approved request executes; `ok` false refuses the execution |
| `policy.GovernanceBundle` | Assembles MK policy + RuntimeInstance fields into S5 `/run` request body |
| `policy.WorkerPolicy` | Evaluates the safety limits and loop policy of `worker_policy.yaml` |
| `policy.CapabilityGate` / `CapabilityProjection` | The capability decision (`precheck`/`authorize`) and, beside it, the per-channel projection `resolve_capabilities(client, channel)` from MK grants; the Worker bundle's `permissions.allowed_tools` is `internal_2`'s Worker projection, resolved per task |
| `identity.SessionManager` | External client session lifecycle (create, validate, expire) |
| `identity.stores.*` | SQLite + in-memory backends for sessions and session requests |
| `dtos.ui.*` | `UnifiedProfileDTO`, `WorkerModelDTO` (`profiles.py`); `ExecuteResponse`, `ExecuteErrorDTO`, `ExecuteResultStatusDTO`, `transport_error_status` (`execute.py`) — wire contract of the HTTP endpoints |

---

## Config

### MK Policy Files (read by M²)

| File | Purpose |
|------|---------|
| `MK/policies/worker_policy.yaml` | Worker safety limits, loop policy (reason map, failure-class budgets, turn degeneration). The Worker's tools are its MK grants, not listed here |
| `MK/policies/worker_instructions.yaml` | Approved worker instruction bundle (system prompt, codebase overview) — AD-3.10 |

Both are read once in the lifespan through `strict_safe_load`, so a mapping
that declares one key twice fails M² startup instead of resolving last-wins.
An absent file is not an error — it logs a warning and yields `{}`, which is
the documented degraded path; a *malformed* file is, because a policy whose
duplicated `limits` or `permissions` key silently lost its first value would
govern every worker run from then on. A missing instruction bundle leaves S5 on
its defaults.

Worker-governance fields (`worker_status`, `default_max_tokens`, `default_temperature`, `worker_context_limit`, `worker_capable`) live on `runtime_instances` columns in the Registry DB (`state_root.registry_db_path()` = `<data_dir>\registry\registry.db`, productive `D:\Gepetto_State\registry\`) — read at request time.

Worker eligibility has ONE source, `worker_capable`: routing and the governance bundle's semantic `capabilities` (`["chat", "worker"]` / `["chat"]`) both read it; the retired `capabilities.tools` flag is not read anywhere. `forward_to_s2` sends no `temperature`, so S2 applies the active profile's qualified `default_temperature`; the Ollama forward keeps its explicit `0.7`.

**`max_tokens` resolution, same rule on both Registry paths: request value > profile `default_max_tokens` > path fallback.**
- **Heavy chat (S2):** `forward_to_s2` sends `max_tokens` only when the request states one; omitted, S2 resolves the profile's `default_max_tokens`, then its own 2048 (`EC/router` FACT_SHEET, `/api/heavy/chat`).
- **Worker (S5):** the governance bundle carries `default_max_tokens` (`or 4096`, `policy/governance_bundle.py`); a request value replaces it, capped at `context_limit` (`service.py`); when the row states no `context_limit` the request value is dropped with a warning and the profile value stands. The Worker's own context-fit cut (`EC/workerbee` `result_envelope`) then applies to that resolved value.
- **Ollama:** no Registry row, no profile value; `forward_to_s2_ollama` keeps `max_tokens or 2048`.
- The UI's "Profile default" dropdown entry sends no `max_tokens` (`EC/ui` FACT_SHEET).

The governance bundle's `profile.runtime_context_ceiling` is a derived
launch-conformance projection: M² emits the Registry-owned ceiling
`context_ui_max` only when that same row is `RUNNING`; for OFF/LOADING/ERROR
rows it emits `None`. Router records RUNNING only after validated Agent
resolve, successful exec, health, and warmup. The legacy `max_seq_len` column
is retained for backup round-trip and is not read by M²;
`UnifiedProfileDTO.max_seq_len` keeps its wire name but carries the
`context_ui_max` value.

### Runtime Service URLs (`Gepetto/config/runtime.json`)

M² consumes immutable typed projections from `Gepetto.config.loader.load_config()`.
Missing/invalid source or typed data fails explicitly; M² never converts a
config failure to `{}` or to local loopback service defaults. A Bootstrap child
also verifies `GEPETTO_CONFIG_FINGERPRINT` during hydration.

| Key | Used For |
|-----|----------|
| `services.workerbee.{host,port}` | S5 base URL (forward target for worker execution) |
| `services.router.{host,port}` | S2 base URL (forward target for chat passthrough) |
| Typed runtime-target Agent projection | Agent URL for live Ollama discovery (`/runtime/ollama/models`) |
| Typed Heavy projection + Registry row | MainHost-routable Heavy endpoint; Registry retains port/path authority |

There is no direct runtime-target ENV read. A missing Registry/running target
returns unavailable; malformed static or Registry endpoint data raises a named
configuration failure.

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| S0 Registry DB (local SQLite) | Profile lookup, endpoint resolution | FATAL at startup; at runtime `/health` 503 `unhealthy` + `registry_error`, `/execute` 503 `registry_unavailable`, `/api/profiles` 503 |
| MK governance DB (`DEFAULT_DB_REGISTRY["governance"]`) | Caller gate roster/bindings; Worker capability projection | Caller gate 403 `CALLER_GATE_STORE_UNAVAILABLE`; an unreadable projection fails the Worker bundle closed |
| Access DB (`DEFAULT_DB_REGISTRY["access"]`) | `execution_results` capture/rehydration | Capture no-ops (fail-open); the opener (`identity/stores/_sqlite_conn.py`) never creates a productive `access.db` (`STORE_MISSING`, advice `restore --db access --snapshot <path>`) and refuses a schema mismatch with `SCHEMA_VERSION_MISMATCH` (productive: the release instruction; lane: `migrate up --db access`) |
| S5 Worker (localhost `services.workerbee.port`: prod 8300 / L1 18300 / L2 28300) | Worker execution (`/run`) | Degraded: `worker_ready=false` on `/api/profiles` and `/api/worker/models`; a worker-capable model's `/execute` answers 503 (no chat fallback); non-worker models keep chat |
| S2 Router (localhost `services.router.port`: prod 8000 / L1 18000 / L2 28000) | Chat passthrough | Chat execution fails |
| Agent (Spark) | Live Ollama model list | Best-effort (Ollama profiles empty if unreachable) |

**Used By:**
- UI (via Caddy `/m2/*`) — primary HTTP consumer
- S1 AccessService and its adapters — import `ConfirmationHub`, `SessionManager`, `SQLiteSessionStore`, `SQLiteSessionRequestStore`, the action `REGISTRY`, `OperationRouter` and the flow wire projection/rendering modules as a Python library
- Tests outside M² (EC/workerbee integration, EC/file_service, EC/contracts, E3/comms_harness) — import `service.app`, `flow.execution_router`, `policy.*` for end-to-end coverage

**AD-3.8 (amended):** M² may import `EC.registry`. M² MUST NOT import `EC.workerbee`.

---

## Invariants

- `/execute` MUST route on `req.runtime` first (Ollama short-circuits before DB)
- Heavy routing MUST go via S0 `RuntimeInstance` columns — no hardcoded runtime/model rules
- M² MUST NOT parse tasks, inspect tool history, or manage worker loop state (AD-3.8)
- S5 not Caddy-exposed — M² is sole entry point for worker execution
- Governance bundle MUST be assembled from MK policy files + `runtime_instances` columns, not hardcoded
- M² MUST start without S5 and report degraded capability (AD-3.9)
- Dynamic `llm_endpoint` MUST be resolved from Registry per-request (fresh `RegistryStore` for WAL cross-process freshness)
- Messages passthrough (S2 path): M² forwards `messages` as received; it neither filters keys nor truncates. The `{role, content}` sanitization and the 50 msgs / 100k chars truncation are the Workbench UI's (`EC/ui` ChatView `truncateHistory`), so they hold only for UI callers
- Ollama is never a worker target — runtime `"ollama"` routes exclusively to S2 chat
- HTTP MUST answer only the local host names: `Gepetto.EC.contracts.local_host.LocalHostGuard` (BL-194 B0-2), the outermost layer: a request whose `Host` host part is not exactly `127.0.0.1`, `localhost` or `[::1]` (case-insensitive, any port) gets 421 `host_not_allowed` (400 `host_invalid` for a missing, repeated or malformed `Host`) before any route runs; no test host is admitted. A middleware added later must be added before it, or the guard is no longer outermost (`EC/bootstrap/tests/test_facts.py` binds this). In-process tests address the app as `http://127.0.0.1`
- A non-loopback bind (`services.m2.host`, e.g. `0.0.0.0` or a LAN address) is accepted by the configuration but serves nothing: a request sent to that address carries it as `Host` and gets 421 `host_not_allowed` from the Host guard. Keep `services.m2.host` on loopback (`127.0.0.1`, the default); a client on another machine reaches it through a forwarded local port (for example an SSH tunnel to `127.0.0.1`), so its requests arrive with a local `Host`.

---

## Gotchas

- **Dual role:** M² is both HTTP service (`services.m2.port`) AND library (imported by S1 for identity/audit/pending-hub)
- **S5 not Caddy-exposed:** All worker requests go through M² — never directly to S5
- **Registry DB mandatory:** M² fails fast at startup when `RegistryStore()` refuses or fails. The FATAL line carries the refusal code: `REGISTRY_MISSING` for an absent DB, which is never created empty; `NOT_PRODUCTION_ROOT` for a marked productive state root opened by non-production code.
- **`/health` is truthful:** an unreadable Registry answers 503 `unhealthy` with `registry_error`, never 200 `healthy` with count 0.
  - Consumers read the HTTP status: the boot campaign's startup evidence (`EC/bootstrap` `probe_startup_evidence`, 200 = ready) and `smoke_test.ps1` (non-2xx = FAIL).
  - A 503 therefore reads as not ready. The convergence planner classifies a running M² in that state as `BLOCKED` (no second spawn, no restart).
  - `registry_error` is the `RegistryStore` refusal code (`REGISTRY_MISSING` / `NOT_PRODUCTION_ROOT`), or `REGISTRY_UNAVAILABLE` for any other failure (e.g. a locked or damaged DB).
  - The body carries no path (the endpoint is unauthenticated); the log line does.
  - Per-request opens (`_get_fresh_store`) answer `None`; the warning carries the refusal message, which leads with its code.
- **MK policy YAML is parsed strictly:** a duplicate mapping key is a startup failure, not a last-wins merge — missing files degrade, malformed ones refuse
- **`llm_endpoint` dynamic:** Resolved from Registry per-request via fresh `RegistryStore` (WAL snapshot freshness across processes); no running Heavy or a failed lookup → `None`, and S5 uses its default
- **Multi-active Heavies:** Registry permits multiple RUNNING Heavies per device; `get_running_heavy_instance` returns deterministic first by `runtime_profile_id` (interim single-Heavy routing — per-client routing is a future architectural step)
- **/execute: response typed, input not:** the response is the `ExecuteResponse` discriminated union (worker/chat) on 200 + `ExecuteErrorDTO` (kind=error) on 4xx/5xx; `ExecuteRequest` input stays untyped. `/api/profiles` and `/api/worker/models` also use DTOs

---

## Directory Structure

```
Gepetto/M2/
├── service.py                  # FastAPI app (`services.m2.port`), /execute, /ui/execute/result, /api/profiles, /api/worker/models, /health
├── caller_gate.py              # UI-rail caller gate; access/governance DB locations
├── correlation_contract.py     # correlation-id validation
├── flow/
│   ├── execution_router.py     # decide_route + forward_to_s5/s2/s2_ollama + normalize_s2_response
│   ├── confirmation_hub.py     # S1 pending write and move queue (create/approve/reject lifecycle)
│   ├── operation_result.py     # Hub call-result dataclass (outcome / current_status / failure_class / reason / ...)
│   ├── operation_router.py     # the four governed steps; route_capability / route_read / route_write / route_poll
│   ├── action_registry.py      # action REGISTRY (imported by S1)
│   ├── operation_params.py, routed_results.py, validation_outcome.py
│   ├── surface_projection.py, wire_renderers.py, wire_result.py   # wire projection for the S1 adapters
│   ├── stores/                 # pending_store, sqlite_pending_store, sqlite_result_store
│   └── tests/
├── identity/
│   ├── session_manager.py      # Session lifecycle (create, validate, expire)
│   ├── stores/
│   │   ├── _sqlite_conn.py
│   │   ├── session_store.py
│   │   ├── sqlite_session_store.py
│   │   ├── session_request_store.py
│   │   ├── sqlite_session_request_store.py
│   │   └── in_memory_store.py
│   └── tests/
├── policy/
│   ├── capability_gate.py      # CapabilityGate (precheck/authorize), CapabilityProjection, action->kind map
│   ├── worker_policy.py        # WorkerPolicy evaluation (safety limits, loop policy)
│   ├── governance_bundle.py    # S5 /run bundle assembly (MK + RuntimeInstance)
│   ├── FACT_SHEET.md           # gate, projection, route_capability
│   └── tests/
├── dtos/
│   └── ui/
│       ├── execute.py          # ExecuteResponse, ExecuteErrorDTO, ExecuteResultStatusDTO, transport_error_status
│       └── profiles.py         # UnifiedProfileDTO, WorkerModelDTO
├── boundary/                   # Reserved (empty)
└── tests/                      # Service-level tests (execute, profiles, worker discovery, ...)
```

---

## Start

Production: `D:\Gepetto_Prod\gepetto.cmd start` starts it with the stack (pane
`PROD M2 Service :8200`, `D:\Gepetto_Prod\current\.venv\Scripts\python.exe -m Gepetto.M2.service`,
config `D:\Gepetto_Prod\instance`, Registry/governance under `D:\Gepetto_State`). A dev lane
starts it with `<lane root>\Gepetto\bin\gepetto.cmd start`, or standalone for debugging on the
lane interpreter — the direct call, never `uv run` (`--locked` silently resyncs the `.venv`):

```powershell
cd <lane root>\Gepetto
$env:PYTHONPATH = "<lane root>"
<lane root>\.venv\Scripts\python.exe -m Gepetto.M2.service
```

A lane M2 opens the lane's dev Registry; pointed at the productive state root (instance config
or `GEPETTO_INSTANCE_DIR`) every Registry open is refused `NOT_PRODUCTION_ROOT` — fatal at
startup, and at runtime `/health` answers 503 `unhealthy` with `registry_error`.

## Test / Smoke

```powershell
cd <lane root>
.\.venv\Scripts\python.exe -m pytest Gepetto\M2 -v --basetemp=D:\Temp\pytest-manual

# port = services.m2.port: production 8200, Lane 1 18200, Lane 2 28200
curl http://127.0.0.1:8200/health
curl http://127.0.0.1:8200/api/profiles
curl http://127.0.0.1:8200/api/worker/models
```
Basetemp authority is master.md §3 (lane-private names); the value above is the lane-1 example.

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them. A manual run like the one above includes them.

Policy and identity tests are Family evidence in the DevInfra catalog:
`policy/tests/test_capability_gate.py` (`m2.capability_gate`),
`policy/tests/test_granular_actions.py` (`m2.worker_policy_actions`; WIRING of
`m2.action_vocabulary`), and `identity/tests/test_session_manager.py` +
`identity/tests/test_session_request_store.py` (`m2.sessions`).
