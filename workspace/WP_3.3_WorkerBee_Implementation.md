# WP 3.3 — S5 Worker Bee Implementation: Concept

**Version:** v0.3 (Review Draft — Final Corrections)  
**Date:** 2026-03-19  
**Author:** Claude (synthesis from Triangle Discussion)  
**Review 1:** ChatGPT — approve with corrections (v0.1), approve with minor corrections (v0.2)  
**Review 2:** Gemini — ✅ approved (v0.1), ✅ approved (v0.2)  
**Implementation:** Claude + Mirko  
**Testing:** Mirko (Spark + Windows)

---

## 1. Context

WP 3.1 (Worker Execution Contract v0.6) is APPROVED by Triangle Review. The contract defines tool schema, worker loop, model execution profiles, governance integration, context management, error handling, and bootstrap injection points. Three architectural decisions are ratified: AD-3.2 (M² Unified Execution Entry Point), AD-3.3 (Tool Result Processing Pipeline), AD-3.4 (Context Budget Contract).

Spike 3.0b APPROVED: vLLM + Qwen3-8B-FP4 is the proven Worker model (5/5 tests, ~35 t/s, ~10 GB). Direction: A-lite (Orchestrator first).

This WP implements the contract. Five pre-implementation decisions were made during a structured discussion (Claude analysis, ChatGPT architecture review, Gemini validation, Mirko final authority).

**In Scope:**
- S5 Worker Bee module (`EC/workerbee/`) — tool schema, result envelope, stagnation detection, execution profiles, preflight, worker loop, HTTP adapter
- S5 HTTP service (Port 8300)
- M² HTTP service (Port 8200) — execution routing (`/execute`), governance bundle delivery, worker discovery, audit extension
- MK policy files — worker_policy.yaml, worker_models.yaml
- Caddy routing extension (`/m2/*`)
- Config layer update (`config/runtime.json` — add M² and S5 services)
- Start script extension (`Start_Gepetto_Workbench.ps1` — add M² and S5 to startup, health checks, monitoring)
- Unit tests, integration tests, smoke test on Spark

**Not in Scope:**
- UI changes (S5 tested via curl/test-script)
- Bootstrap knowledge content (WP 3.2)
- Multi-device routing (Phase 3.x — architecture supports it, not implemented)
- Async task execution (Phase 3.x — sync-first for Phase 3)
- S2 Router changes (stays transport-only per RQ-4)
- Rate limiting (deferred M² backlog)
- Compression pipeline (AD-3.3 Phase 3.x — fields reserved from Phase 1)

---

## 2. Current State (IST Analysis)

### 2.1 What Works

**Spike-proven patterns (D:\Lab\Spike\):** (all 4 files read)
- Two-layer tool schema: canonical semantics + OpenAI formatter (`tool_schema.py`)
- Multi-turn agentic loop: messages array, tool_choice=auto, truncation at 12K chars (`spike_runner.py`)
- Runtime registry: endpoint, model_id, parser, flags per runtime (`config.py`)
- Preflight: health check + FC verification before execution (`preflight.py`)

**Existing HTTP adapter patterns** (code-verified):
- `file_service/http_adapter.py`: FastAPI + `asynccontextmanager` lifespan + `app.state` for config. IP allowlist middleware. Includes M² routers (cross-domain import). Start: `python -m Gepetto.EC.file_service.adapters.http_adapter`.
- `router/service.py`: FastAPI + `create_app()` factory + global singletons. Start: `python -m uvicorn Gepetto.EC.router.service:app --host ... --port ...`.
- Both use V1.4 headers. Both depend on `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pyyaml` — all already in `requirements.txt`. **No new pip dependencies needed for S5 or M² HTTP services.**

**Existing Caddyfile** (code-verified):
- ENV-based config: `{$GEPETTO_ACCESS_HOST}:{$GEPETTO_ACCESS_PORT}` pattern.
- `handle_path /access/*` and `handle_path /router/*` for prefix stripping.
- File_server as fallback handler (MUST BE LAST).

**Existing Start Script** (`Start_Gepetto_Workbench.ps1`, code-verified):
- ~400 lines. Loads config via Python config layer (`config/loader.py` → `runtime.json`).
- Starts Access (8100) + Router (8000) + Caddy (8080).
- Exports `GEPETTO_*` ENV vars for Caddy. Health checks with timeout. Monitoring loop.
- Supports Windows Terminal panes and legacy separate-window mode.

**Existing Config Layer** (code-verified):
- `config/runtime.json`: services `access` (8100), `router` (8000), `caddy` (8080). No M² or S5 entries.
- `config/loader.py`: loads runtime.json + local overrides + ENV.

**Existing M² governance** (code-verified, 82 tests):
- `PolicyEngine` (`M2/policy/policy_engine.py`): zone-based evaluation, client type mapping, action mapping (list→read, tree→read, etc.), longest-prefix matching, case-insensitive for Windows.
- `AuditLogger` (`M2/audit_logger.py`): synchronous JSONL, `log_sync()` and `log_with_context()`, correlation IDs.
- `ConfirmationHub` (`M2/flow/confirmation_hub.py`): pending write approval flow.
- `SessionManager` (`M2/identity/session_manager.py`): session lifecycle for external clients.
- **M² is currently library-only.** No `M2/service.py`, no HTTP endpoints of its own. All M² endpoints are mounted inside `file_service/http_adapter.py` as included routers.

**Existing MK policies** (code-verified):
- `clients.yaml`: `spark_llm` as `local_remote`, `requires_session: false`, read=auto, write=require. 6 clients defined.
- `zones.yaml`: 10 zones with priority-based matching. Default zone (priority 0) as catch-all.

**Existing S1 Access Service** (315 tests):
- 11 HTTP endpoints matching MCP tool surface. Client-ID via `X-Access-Client-Id` header.

**Existing `__init__.py` patterns:**
- `EC/__init__.py`: empty. `EC/file_service/__init__.py`: one-line comment. `EC/router/__init__.py`: V1.4 header + `__version__` + `__all__`. `M2/__init__.py`: empty.

### 2.2 What's Missing / Broken

| Gap | Contract Requirement |
|-----|---------------------|
| No Worker module | S5 under `EC/workerbee/` |
| No parser registry | Execution Profile as formal config |
| No loop / stagnation detection | Stagnation detection in S5 |
| No context management | Phase 1: hard abort + truncation |
| No M² Worker integration | Tool permissions, safety limits, execution routing |
| No M² HTTP service | M² is library-only — all M² endpoints currently mounted inside file_service's HTTP adapter (cross-domain imports). M² has no addressable HTTP surface of its own. |
| No bootstrap context slots | Defined injection points for WP 3.2 |
| No error taxonomy in code | Structured categories with recovery actions |
| No unified execution entry point | M² `/execute` endpoint (AD-3.2) |
| No Worker discovery | Unified capability/status endpoint |
| No result processing pipeline | Pipeline fields from Phase 1 (AD-3.3) |
| No context budget verification | Governance ↔ runtime alignment (AD-3.4) |
| No M²/S5 in runtime.json | Config layer only knows access, router, caddy |
| No M²/S5 in start script | Start script only manages 3 services |

**Key pattern implication:** `file_service` imports M² directly as Python library (cross-domain import). This is the Phase 2 PDP pattern — it works for policy checks. S5 MUST NOT follow this pattern. S5 communicates with M² only via HTTP. This is a deliberate architectural break from the file_service precedent.

### 2.3 Already Completed (Prerequisites)

- ✅ WP 3.1: Worker Execution Contract v0.6 (Triangle Review approved)
- ✅ Spike 3.0b: FC proven with vLLM + Qwen3 (Gate PASSED)
- ✅ WP 3.0c: HTTP Adapter Upgrade (S1 endpoints for S5 consumption)
- ✅ Phase 2.22: Legacy archived, codebase clean
- ✅ Phase 2.20b: MCP Toolset complete (11 tools, 308 tests)
- ✅ M² v1.0.0: Production-ready governance (82 tests)

---

## 3. Design

### 3.1 Approach

Build S5 and M² as **two independent HTTP services** communicating exclusively via HTTP. S5 is the execution owner (loop, tools, state). M² is the flow owner (routing, governance, coordination). No Python imports cross the **M²↔S5** service boundary. Existing library use of M² by S1 (file_service imports PolicyEngine) remains unchanged.

Spike patterns are **design reference, not production source**. All code is written fresh against the WP 3.1 contract, using spike artifacts to validate approach decisions.

WP 3.3 introduces M²'s first native HTTP surface (`M2/service.py`) without removing or refactoring the existing library-based PDP consumption used by S1. Both patterns coexist: S1 imports M² as library, S5 speaks to M² via HTTP.

### 3.2 Key Decisions

#### Decision 1: Module Path — `EC/workerbee/`

Target Architecture (§3) defines `EC/workerbee/`. "S5" is the service number used in architectural documents and V1.4 headers, not a directory prefix.

#### Decision 2: Spike Relationship — Rewrite with Reference

| Spike File | What We Take | What We Don't Take |
|------------|-------------|-------------------|
| `tool_schema.py` | Two-layer pattern, canonical + formatter | `TEST_TOOL_SUBSETS`, test-specific helpers |
| `spike_runner.py` | Multi-turn loop structure, truncation pattern | CLI harness, `TraceLogger`, `TEST_PROMPTS` |
| `config.py` | Runtime registry concept | Hardcoded values (→ YAML profiles) |
| `preflight.py` | Health + FC verification pattern | Direct URL wiring (→ via governance bundle) |

#### Decision 3: Separate HTTP Services

| Service | Port | Responsibility |
|---------|------|---------------|
| M² HTTP Service | 8200 | Execution routing, governance bundle delivery, worker discovery |
| S5 Worker Service | 8300 | Worker execution, health check |
| S1 Access Service | 8100 | File operations (unchanged) |
| S2 Router | 8000 | Chat routing (unchanged) |
| Caddy | 8080 | Reverse proxy (extended) |

**Why separate, not in-process:**
- Physical HTTP boundary enforces M²↔S5 separation. No discipline required — imports across the boundary are structurally impossible.
- Multi-device (Phase 3.x) requires S5 as independent service anyway. Building it now avoids rework.
- Incremental cost is minimal (~50-80 lines FastAPI adapter per service).
- Consistent with existing project patterns (file_service has `http_adapter.py`, router has `service.py`).

**What stays unchanged:** M²'s existing library usage by the Access Service (PolicyEngine imported for PDP decisions) is not affected. M² gains an HTTP surface *in addition to* the library interface.

#### Decision 4: `/execute` is Mandatory Scope

AD-3.2 defines M² as unified execution entry point. Without `/execute`, S5 is only testable via direct curl — that's a spike, not a product.

#### Decision 5: M²↔S5 Boundary via HTTP

M² and S5 communicate exclusively via HTTP. M² knows S5 only through two endpoints:

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `POST /run` | POST | Execute a worker task |
| `GET /health` | GET | S5 health check |

**Governance bundle delivery:** M² assembles the governance bundle (profile, permissions, limits) at routing time and **passes it to S5 in the `/run` request body**. S5 does NOT call back to M² for governance data. This eliminates a circular HTTP dependency and reduces failure surface.

**M² `/execute` MUST NOT:**
- Parse or rewrite task content
- Inspect tool-call history
- Perform preflight logic owned by S5
- Apply semantic task classification
- Manage worker loop state
- Import any Python module from `EC.workerbee`

#### Decision 6: M² Startup Tolerance

M² MUST start and serve requests even if S5 is unavailable. When S5 is down, `/execute` on worker-capable profiles returns a structured `worker_unavailable` response. M² is not only a worker router — it also serves chat routing, discovery, and governance APIs.

### 3.3 Request Flow

**End-to-End:**

```
UI → Caddy(8080) /m2/execute
        → M² Service(8200)
            │
            ├── Profile has capabilities:[worker] + S5 healthy + runtime online?
            │   → M² assembles governance bundle
            │   → HTTP POST → S5 Service(8300) /run (with bundle in body)
            │       → Preflight → Worker Loop → WorkerResult
            │   ← WorkerResult
            │
            ├── Profile has capabilities:[worker] but S5 unavailable or runtime offline?
            │   ← Structured error: worker_unavailable (no silent fallback to chat)
            │
            └── Chat-only profile (no worker capability)?
                → HTTP forward → S2 Router(8000)
                ← Chat response
        ← Response to UI
```

**Worker unavailable policy (Phase 3):** When a worker-capable profile is requested but S5 is down or the runtime is offline, M² returns a structured `worker_unavailable` error. M² does NOT silently fall back to S2 chat. The user must know that they requested worker execution and it was not available. Silent fallbacks would create confusion between worker results and plain chat responses.

**S5 Internal Flow (inside /run):**

```
RECEIVE request (includes governance bundle from M²)
  → Load execution profile (S5-local YAML)
  → Inject bootstrap + task
  → Select tools (under governance constraints from bundle)
  → Preflight (health + FC verify + context budget check AD-3.4)
LOOP
  → Context check → Call LLM → Parse response
  ├── tool_calls → Execute via S1 HTTP → Process result (pipeline) → Stagnation check → Continue
  ├── stop → FINAL ANSWER
  ├── length → ABORT
  └── other → ERROR
TERMINATE
  → Return WorkerResult to M²
```

**Key flow property:** S5 receives everything it needs in the initial `/run` request. No mid-task callbacks to M². S5 speaks outbound only to S1 (tools) and vLLM (LLM calls).

### 3.4 Long-Running Requests

Worker tasks are potentially long-lived (30–120 seconds for complex tasks).

**Phase 3:** Synchronous. M² forwards to S5 and waits. Long HTTP timeout (180s). Acceptable for curl/test-script usage (UI is not in scope).

**Phase 3.x:** Async pattern. M² returns `task_id` immediately, UI polls for status. This is a future change to the `/run` contract, not an architectural change.

---

## 4. Review Questions

| # | Topic | Question | Recommendation |
|---|-------|----------|----------------|
| 1 | Governance Bundle | Should M² pass the bundle to S5 inline, or should S5 fetch it from M²? | **Inline** — M² already has the data at routing time. Eliminates circular HTTP dependency. (ChatGPT correction, adopted) |
| 2 | M² Startup | Should M² fail if S5 is unavailable at startup? | **No** — M² starts independently, reports degraded worker capability. (ChatGPT correction, adopted) |
| 3 | `/execute` Payload | Is the Phase 3 payload the final conversation contract? | **No** — Phase 3 payload is a minimal test contract. Future phases add conversation_id, session context, device routing. Explicitly marked as Phase 3 scope. |
| 4 | S5 Port Exposure | Should S5 (8300) be exposed through Caddy? | **No** — M² is the sole entry point for worker execution (AD-3.2). S5 is internal. |
| 5 | Async Execution | Should Phase 3 support async task execution? | **No** — sync-first. Async deferred to Phase 3.x (UI integration). |

---

## 5. Affected Files (Inventory)

### 5.1 S5 Worker Bee (`EC/workerbee/`) — NEW

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `EC/workerbee/__init__.py` | Gepetto | Package-local export surface for internal typing, tests, and the S5 HTTP adapter. Not part of the M² integration boundary. | ~15 |
| `EC/workerbee/http_adapter.py` | Gepetto | FastAPI app: `POST /run`, `GET /health` (Port 8300) | ~80 |
| `EC/workerbee/tool_schema.py` | Gepetto | Canonical tool defs + OpenAI formatter | ~120 |
| `EC/workerbee/result_envelope.py` | Gepetto | ToolResultEnvelope, WorkerResult, WorkerTaskRequest, GovernanceBundle, error types | ~180 |
| `EC/workerbee/stagnation.py` | Gepetto | Identical-call, consecutive-error, empty-turn detection | ~80 |
| `EC/workerbee/execution_profiles.py` | Gepetto | YAML loader, profile dataclass, validation | ~100 |
| `EC/workerbee/preflight.py` | Gepetto | Health, FC verify, profile match, context budget (AD-3.4) | ~120 |
| `EC/workerbee/worker_loop.py` | Gepetto | Core multi-turn agentic loop | ~250 |
| `EC/workerbee/profiles/execution_profiles.yaml` | Gepetto | S5-owned execution profiles (parser, flags, quirks) | ~40 |

### 5.2 M² HTTP Service — NEW + EXTEND

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `M2/service.py` | Gepetto | NEW — FastAPI app: `/execute`, `/api/worker/models`, `/health` (Port 8200) | ~100 |
| `M2/flow/execution_router.py` | Gepetto | NEW — Thin router: 3 lookups + 1 HTTP forward | ~80 |
| `M2/policy/worker_policy.py` | Gepetto | NEW — Worker permission evaluation | ~60 |
| `M2/policy/governance_bundle.py` | Gepetto | NEW — Bundle assembly: profile + permissions + limits | ~80 |
| `M2/audit_logger.py` | Gepetto | EXTEND — Worker audit event types | ~30 |

### 5.3 MK Policies — NEW

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `MK/policies/worker_policy.yaml` | Gepetto | NEW — Safety limits, stagnation thresholds, tool permissions | ~30 |
| `MK/policies/worker_models.yaml` | Gepetto | NEW — Governance profiles with capabilities field | ~40 |

### 5.4 Infrastructure — EXTEND

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `config/runtime.json` | Gepetto | EXTEND — add `m2` (8200) and `workerbee` (8300) to `services` block | ~5 |
| `EC/caddy/Caddyfile` | Gepetto | EXTEND — add `/m2/*` route using `{$GEPETTO_M2_HOST}:{$GEPETTO_M2_PORT}` (follows existing ENV pattern) | ~5 |
| `Start_Gepetto_Workbench.ps1` | Gepetto | EXTEND — start S5 (8300) + M² (8200), export GEPETTO_M2_* and GEPETTO_WORKERBEE_* ENV vars, add health checks, add to port-availability checks and monitoring loop | ~60 |

### 5.5 Tests — NEW

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `EC/workerbee/tests/test_tool_schema.py` | Gepetto | Unit tests: format, subset, governance fields hidden | ~100 |
| `EC/workerbee/tests/test_result_envelope.py` | Gepetto | Unit tests: envelope structure, pipeline fields, frozen | ~120 |
| `EC/workerbee/tests/test_stagnation.py` | Gepetto | Unit tests: detection thresholds, normal sequences | ~80 |
| `EC/workerbee/tests/test_execution_profiles.py` | Gepetto | Unit tests: YAML load, validation, missing profile | ~80 |
| `EC/workerbee/tests/test_preflight.py` | Gepetto | Unit tests: health, FC, budget mismatch | ~100 |
| `EC/workerbee/tests/test_worker_loop.py` | Gepetto | Unit tests: termination conditions, abort rules | ~150 |
| `EC/workerbee/tests/test_http_adapter.py` | Gepetto | Unit tests: endpoint contracts, error responses | ~80 |
| `M2/tests/test_execution_router.py` | Gepetto | Unit tests: routing logic, thin router boundary | ~100 |
| `M2/tests/test_governance_bundle.py` | Gepetto | Unit tests: bundle assembly | ~60 |

### 5.6 Documentation — EXTEND

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `workspace/master.md` §6 | Architecture | Update Current Ops | ~30 |
| `workspace/Phase3_Strategic_Plan.md` | Architecture | Update WP status + §6 + §7 | ~20 |

**Estimated total: ~2,400 lines new/changed code + tests**

---

## 6. Dependencies

```
Tool Schema (Step 2)
   └── independent — no internal dependencies

Result Envelope (Step 3)
   └── independent — defines data contracts used by all others

Stagnation Detection (Step 4)
   └── depends on: Result Envelope (error types)

Execution Profiles (Step 5)
   └── independent — YAML loader, no runtime deps

Preflight (Step 6)
   └── depends on: Execution Profiles, Result Envelope
   └── runtime: S1 health endpoint, vLLM health endpoint

Worker Loop (Step 7)
   └── depends on: Tool Schema, Result Envelope, Stagnation, Execution Profiles, Preflight
   └── runtime: vLLM API, S1 HTTP API

S5 HTTP Adapter (Step 8)
   └── depends on: Worker Loop, Result Envelope
   └── runtime: FastAPI + uvicorn + httpx (already in requirements.txt — no new pip dependencies)

MK Policies (Step 9)
   └── independent — YAML files only

M² HTTP Service (Steps 10-14)
   └── depends on: MK Policies (reads at runtime)
   └── runtime: S5 /run endpoint, S2 /api/heavy/chat endpoint
   └── runtime: FastAPI + uvicorn + httpx + pyyaml (already in requirements.txt — no new pip dependencies)

Config Layer (Step 15, part of Caddy Integration)
   └── depends on: M² and S5 port decisions
   └── changes: runtime.json (add m2 + workerbee services), Caddyfile (add /m2/* route), Start script (add 2 services)
```

---

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Two new HTTP services increase operational complexity | Medium | Minimal FastAPI apps (~80-100 lines each). Health endpoints. Start script manages lifecycle. |
| Long-running synchronous `/run` requests (30-120s) | Medium | 180s timeout. Phase 3 = curl testing only. Async deferred to Phase 3.x. |
| M² thin router scope creep | High | MUST NOT list in §3.2 Decision 5. Code review gate. `execution_router.py` = separate file, no S5 imports. |
| Context budget mismatch (governance ≠ runtime) | High | AD-3.4 preflight check. Fail fast, fail loud. |
| `/execute` Phase 3 payload mistaken for final contract | Medium | Explicitly marked as minimal test contract. Future fields documented but not implemented. |

---

## 8. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| M² service too complex | Strip to absolute minimum: `/execute` + `/health`. Discovery and audit deferred. |
| S5 HTTP adapter overhead unacceptable | Measure. If negligible (expected: <5ms per request), keep. If problematic, re-evaluate. |
| Governance bundle too large for inline delivery | Unlikely (bundle is ~1KB). If it grows, split into reference + fetch. |
| vLLM unavailable during smoke test | S5 preflight catches this cleanly. Test preflight error path instead. |
| Phase 3 payload needs conversation context sooner than Phase 3.x | Add `conversation_id` field to `/execute` request. WorkerTaskRequest gains optional field. No architectural change. |
| S5 Worker never completes (hangs) | M² 180s timeout kills the connection. S5 internal max_turns limit (15) prevents infinite loops. |

---

## 9. Implementation Order

### Step 0: Git Branches

Open feature branches in both repos before any code work.

```powershell
# Gepetto repo
cd D:\Lab\Gepetto
git checkout -b feature/wp-3.3-workerbee

# Architecture repo
cd D:\Lab
git checkout -b feature/wp-3.3-workerbee
```

No commit. Branches are the workspace for all following steps.

---

### WP-3.3.1: Scaffold + Data Contracts (Steps 1–3)

**Scope:** Module structure, tool schema, all data types (envelopes, errors, request/response contracts). After this WP, every data structure used by the rest of S5 exists and is testable.

**Files created:**
- `EC/workerbee/__init__.py` — package surface
- `EC/workerbee/tool_schema.py` — canonical tool defs + OpenAI formatter
- `EC/workerbee/result_envelope.py` — ToolResultEnvelope, WorkerResult, WorkerTaskRequest, GovernanceBundle, error types, pipeline fields (AD-3.3)
- `EC/workerbee/tests/__init__.py`
- `EC/workerbee/tests/test_tool_schema.py`
- `EC/workerbee/tests/test_result_envelope.py`

**Testable after this WP:**
- `format_openai_tools()` produces valid JSON Schema
- Tool subset filtering works
- Governance fields excluded from LLM output
- All envelope types instantiable and frozen
- Pipeline fields present with null for reserved
- Error taxonomy complete

**Commits:**
| # | What | Message |
|---|------|---------|
| 1 | Scaffold module structure + `__init__.py` with V1.4 headers | `feat(workerbee): scaffold module` |
| 2 | Tool schema: canonical defs + OpenAI formatter + tests | `feat(workerbee): add tool schema contract` |
| 3 | Result envelope + errors + pipeline fields + tests | `feat(workerbee): add result envelope and errors` |

---

### WP-3.3.2: Worker Internals (Steps 4–7)

**Scope:** All S5-internal logic: stagnation, execution profiles, preflight, worker loop. After this WP, S5 can execute a task end-to-end as a Python function call (not yet as HTTP service).

**Depends on:** WP-3.3.1 (data contracts)

**Files created:**
- `EC/workerbee/stagnation.py`
- `EC/workerbee/execution_profiles.py`
- `EC/workerbee/profiles/execution_profiles.yaml`
- `EC/workerbee/preflight.py`
- `EC/workerbee/worker_loop.py`
- `EC/workerbee/tests/test_stagnation.py`
- `EC/workerbee/tests/test_execution_profiles.py`
- `EC/workerbee/tests/test_preflight.py`
- `EC/workerbee/tests/test_worker_loop.py`

**Testable after this WP:**
- Stagnation detection: identical-call, consecutive-error, empty-turn triggers
- Profile YAML loads and validates correctly
- Missing profile → `profile_not_found`
- Context budget mismatch → `preflight_failed` (AD-3.4)
- Worker loop terminates on all conditions (stop, max_turns, stagnation, length, error)
- Safety aborts → `final_answer=null`
- `run_worker_task(request, bundle) → WorkerResult` callable directly in tests (mocked LLM + S1)

**Commits:**
| # | What | Message |
|---|------|---------|
| 4 | Stagnation detection + tests | `feat(workerbee): add stagnation detection` |
| 5 | Execution profiles YAML + loader + tests | `feat(workerbee): add execution profiles` |
| 6 | Preflight verification + tests | `feat(workerbee): add preflight` |
| 7 | Worker loop (core multi-turn cycle) + tests | `feat(workerbee): add worker loop` |

---

### WP-3.3.3: S5 HTTP Service (Step 8)

**Scope:** Wrap S5 in a FastAPI HTTP adapter. After this WP, S5 is a standalone service callable via `curl http://127.0.0.1:8300/run`.

**Depends on:** WP-3.3.2 (worker internals)

**Files created:**
- `EC/workerbee/http_adapter.py` — FastAPI app: `POST /run`, `GET /health`
- `EC/workerbee/tests/test_http_adapter.py`

**Testable after this WP:**
- `GET /health` → `{"status": "healthy"}`
- `POST /run` with valid payload → WorkerResult JSON
- `POST /run` with invalid payload → structured error
- S5 independently startable: `python -m uvicorn EC.workerbee.http_adapter:app --port 8300`
- Direct curl test against S5 (with mocked or real vLLM)

**Commits:**
| # | What | Message |
|---|------|---------|
| 8 | S5 HTTP adapter (FastAPI, Port 8300) + tests | `feat(workerbee): add http adapter` |

---

### WP-3.3.4: MK Policies + M² Service (Steps 9–14)

**Scope:** All governance and routing: MK policy files, M² HTTP service, governance bundle assembly, `/execute` routing, worker discovery, audit extension. After this WP, the full flow `M² /execute → S5 /run` works.

**Depends on:** WP-3.3.3 (S5 must be running for M² to forward to it)

**Files created:**
- `MK/policies/worker_policy.yaml`
- `MK/policies/worker_models.yaml`
- `M2/service.py` — FastAPI app: `/execute`, `/api/worker/models`, `/health`
- `M2/flow/execution_router.py` — thin router
- `M2/policy/worker_policy.py` — permission evaluation
- `M2/policy/governance_bundle.py` — bundle assembly
- `M2/tests/test_execution_router.py`
- `M2/tests/test_governance_bundle.py`

**Files extended:**
- `M2/audit_logger.py` — worker event types

**Testable after this WP:**
- MK YAML files valid and loadable
- M² `/health` → healthy
- M² `/execute` with worker profile → forwards to S5 `/run` → WorkerResult
- M² `/execute` with chat-only profile → forwards to S2
- M² `/execute` with worker profile + S5 unavailable → `worker_unavailable` (not crash, not silent S2 fallback)
- M² `/execute` passes governance bundle inline in `/run` request (S5 does not call back to M²)
- M² `/api/worker/models` → correct capabilities + status
- Governance bundle correctly assembled (profile + permissions + limits)
- Audit log contains worker events
- Thin router boundary: static import scan confirms no `EC.workerbee` imports in M² code

**Commits:**
| # | What | Message |
|---|------|---------|
| 9 | MK policies: worker_policy.yaml + worker_models.yaml | `feat(mk): add worker policies` |
| 10 | M² HTTP service scaffold (Port 8200, /health) | `feat(m2): scaffold http service` |
| 11 | M² governance bundle assembly | `feat(m2): add governance bundle api` |
| 12 | M² /execute routing (thin router → S5 or S2) + tests | `feat(m2): add execution routing` |
| 13 | M² worker discovery endpoint + tests | `feat(m2): add worker discovery` |
| 14 | M² audit extension for worker events | `feat(m2): add worker audit events` |

---

### WP-3.3.5: Infrastructure + Integration (Steps 15–19)

**Scope:** Wire everything together: Caddy, start script, config layer, integration tests, docs, smoke test, tag. After this WP, `Start_Gepetto_Workbench.ps1` launches all 5 services and E2E tests pass.

**Depends on:** WP-3.3.4 (M² + S5 both operational)

**Files changed:**
- `config/runtime.json` — add `m2` (8200) and `workerbee` (8300)
- `EC/caddy/Caddyfile` — add `/m2/*` route
- `Start_Gepetto_Workbench.ps1` — add S5 + M² to startup, health checks, monitoring
- `workspace/master.md` §6
- `workspace/Phase3_Strategic_Plan.md`

**Files created:**
- Integration test files (E2E through Caddy → M² → S5 → S1)

**Testable after this WP:**
- `Start_Gepetto_Workbench.ps1` starts all 5 services
- Caddy `/m2/execute` reaches M²
- E2E: Caddy → M² → S5 → S1 → vLLM → WorkerResult
- Smoke test on Spark with Qwen3-8B-FP4: real task completes

**Commits:**
| # | What | Message |
|---|------|---------|
| 15 | Config layer + Caddy + start script extension | `feat(caddy): add m2 routing` |
| 16 | Integration tests (E2E) | `test(workerbee): add integration tests` |
| 17 | Docs update (master.md, Strategic Plan) | `docs(workspace): update for WP 3.3` |
| 18 | Smoke test on Spark | — |
| 19 | Tag `v3.3.0` | Both repos |

---

## 10. Testing Checklist

### Unit Tests

| # | Test | Expected Result | Status |
|---|------|-----------------|--------|
| 1 | `format_openai_tools` → valid JSON Schema | type/function/parameters present | ⬜ |
| 2 | Subset filtering excludes denied tools | Only allowed tools in output | ⬜ |
| 3 | Governance fields not in LLM output | client_id absent from formatted tools | ⬜ |
| 4 | Error envelope uniform structure | status + error_type + message + retryable | ⬜ |
| 5 | Success envelope with truncation + pipeline fields | processing_stage=raw_truncated + audit fields | ⬜ |
| 6 | 3x identical call → stagnation | Abort triggered | ⬜ |
| 7 | 3x consecutive errors → stagnation | Abort triggered | ⬜ |
| 8 | Normal sequence → no stagnation | All checks pass | ⬜ |
| 9 | WorkerResult frozen | Cannot mutate | ⬜ |
| 10 | Truncation > max_single_tool_result_chars | Notice appended, processing_stage=raw_truncated | ⬜ |
| 11 | Execution Profile loads from YAML | All fields populated | ⬜ |
| 12 | Missing execution profile → preflight error | profile_not_found | ⬜ |
| 13 | Context budget mismatch → preflight_failed | context_budget_mismatch (AD-3.4) | ⬜ |
| 14 | Reserved pipeline fields present but null in Phase 1 | source_stage=null, compression_method=null | ⬜ |
| 15 | Safety abort → final_answer=null | Diagnostic in error field | ⬜ |
| 16 | S5 `/run` returns valid WorkerResult JSON | Correct structure | ⬜ |
| 17 | S5 `/health` returns healthy | `{"status": "healthy"}` | ⬜ |
| 18 | M² `/execute` forwards worker profile to S5 | HTTP call to S5 `/run` | ⬜ |
| 19 | M² `/execute` forwards chat-only profile to S2 | HTTP call to S2 | ⬜ |
| 20 | M² `/execute` with S5 unavailable → degraded response | `worker_unavailable`, not crash, not silent S2 fallback | ⬜ |
| 21 | M² governance bundle assembly | Profile + permissions + limits correct | ⬜ |
| 22 | M² `/execute` includes governance bundle in forwarded `/run` request | Bundle present in S5 request body | ⬜ |
| 23 | S5 does not call M² during task execution | No outbound HTTP to port 8200 during `/run` | ⬜ |
| 24 | Thin router: no S5 imports in M² code | Static import scan of `M2/flow/execution_router.py` — assert no imports from `EC.workerbee` | ⬜ |

### Integration Tests (Spark)

| # | Test | Expected Result | Status |
|---|------|-----------------|--------|
| 25 | Preflight: S1 health | Healthy | ⬜ |
| 26 | Preflight: vLLM health via Spark | Model info returned | ⬜ |
| 27 | Preflight: context_limit ≤ max-model-len | Passes | ⬜ |
| 28 | Loop: Spike Test A (tree + list) | Final answer with structure | ⬜ |
| 29 | Loop: Spike Test D (CI/CD search) | Reports only file-supported evidence | ⬜ |
| 30 | Forced stagnation → detection | Abort, final_answer=null, diagnostic | ⬜ |
| 31 | M² → S5 → S1 full flow | Task completes through all services | ⬜ |
| 32 | Caddy → M² → S5 E2E | Same result via Caddy proxy | ⬜ |

### Smoke Test (Spark, Qwen3-8B-FP4)

```bash
# Health checks
curl http://127.0.0.1:8300/health        # S5 direct
curl http://127.0.0.1:8200/health        # M² direct
curl http://127.0.0.1:8080/m2/health     # M² via Caddy

# Worker Discovery
curl http://127.0.0.1:8200/api/worker/models | jq .

# Execute a task (via M²)
curl -X POST http://127.0.0.1:8200/execute \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Read the M2 directory structure and explain the architecture",
    "model_profile": "qwen3_8b_fp4"
  }'
```

---

## 11. Handoff Information

**General orientation:** See `workspace/master.md` (Repos, Git Workflow, Golden Paths)

### Key Files for This Concept

**Spike Reference (design input, not code source):**
- `D:\Lab\Spike\tool_schema.py` — Two-layer schema pattern
- `D:\Lab\Spike\spike_runner.py` — Multi-turn loop, truncation
- `D:\Lab\Spike\config.py` — Runtime registry concept
- `D:\Lab\Spike\preflight.py` — Health + FC verification
- `D:\Lab\Spike\SPIKE_REPORT.md` — Spike results (v1.1)

**Integration Points (existing code):**
- `Gepetto/EC/file_service/adapters/http_adapter.py` — S1 API (tool target for S5)
- `Gepetto/M2/policy/policy_engine.py` — Existing PDP (extend for worker policies)
- `Gepetto/M2/audit_logger.py` — Existing audit (extend for worker events)
- `Gepetto/MK/policies/clients.yaml` — `spark_llm` client definition
- `Gepetto/MK/policies/zones.yaml` — Zone policies

**Architecture (quality gates):**
- `workspace/Target_Architecture.md` (v1.0) — System constitution
- `workspace/Legacy_Patterns.md` — Anti-patterns to avoid
- `workspace/WP_3.1_Worker_Execution_Contract.md` (v0.6) — The contract being implemented

**Context:**
- This Concept: `D:\Lab\workspace\WP_3.3_WorkerBee_Implementation.md`

---

## Appendix A: Service Configuration

### Ports (Phase 3)

| Service | Port | Host | Health |
|---------|------|------|--------|
| S1 Access Service | 8100 | Windows | `GET /health` |
| S2 Router | 8000 | Windows | `GET /api/health` |
| **M² Service** | **8200** | **Windows** | **`GET /health`** |
| **S5 Worker** | **8300** | **Windows** | **`GET /health`** |
| Caddy | 8080 | Windows | routes all |
| Ollama | 11434 | Spark | `GET /api/tags` |
| vLLM | 8001 | Spark | `GET /v1/models` |

### Start Sequence

```powershell
# Existing
Start Access Service (8100)
Start Router (8000)
# New — no hard dependency between M² and S5
Start S5 Worker (8300)
Start M² Service (8200)       # tolerates S5 being unavailable
# Existing
Start Caddy (8080)
```

### Caddy Routes

```
# Existing
/access/*  → 127.0.0.1:8100
/router/*  → 127.0.0.1:8000
# New
/m2/*      → 127.0.0.1:8200
```

S5 (8300) is NOT exposed through Caddy. M² is the sole entry point (AD-3.2).

---

## Appendix B: API Contracts (Phase 3 — Minimal Test Payload)

**Note:** These are Phase 3 minimal test contracts. Future phases will extend with `conversation_id`, session context, `device` routing, and async execution. Fields marked `(future)` are documented for architectural awareness but NOT implemented in WP 3.3.

### B.1 M² `POST /execute`

```json
{
  "message": "Read the M2 code and explain the architecture",
  "model_profile": "qwen3_8b_fp4",
  "correlation_id": "corr-2026-0319-001"
}
```

Future extensions (not in Phase 3):
- `conversation_id` — session continuity
- `device` — multi-device routing
- `client_context` — UI state

### B.2 S5 `POST /run`

```json
{
  "task": "Read the M2 code and explain the architecture",
  "model_profile": "qwen3_8b_fp4",
  "correlation_id": "corr-2026-0319-001",
  "governance_bundle": {
    "profile": {
      "display_name": "Qwen3-8B-FP4 (NVFP4)",
      "runtime": "vllm",
      "model_id": "nvidia/Qwen3-8B-FP4",
      "capabilities": ["chat", "worker"],
      "context_limit": 32768,
      "max_tokens": 2048,
      "temperature": 0
    },
    "permissions": {
      "allowed_tools": ["access_list", "access_read_preview", "access_read_multi", "access_tree", "access_search_content"],
      "denied_tools": ["access_write", "access_append", "access_delete"]
    },
    "limits": {
      "max_turns": 15,
      "max_single_tool_result_chars": 12000
    }
  },
  "bootstrap": {
    "system_prompt": "You are a Gepetto worker...",
    "tool_descriptions": null,
    "pre_task_context": null
  }
}
```

Response: `WorkerResult` as defined in WP 3.1 §3.7.

### B.3 M² `GET /api/worker/models`

Response as defined in WP 3.1 §3.9.

---

## Appendix C: Git Workflow

**Branches (created in Step 0, before any code):**
- `feature/wp-3.3-workerbee` in Gepetto repo (`D:\Lab\Gepetto`)
- `feature/wp-3.3-workerbee` in Architecture repo (`D:\Lab`)

**Work Packages:**
- WP-3.3.1 (Scaffold + Data Contracts) — Steps 1–3, 3 commits
- WP-3.3.2 (Worker Internals) — Steps 4–7, 4 commits
- WP-3.3.3 (S5 HTTP Service) — Step 8, 1 commit
- WP-3.3.4 (MK + M² Service) — Steps 9–14, 6 commits
- WP-3.3.5 (Infrastructure + Integration) — Steps 15–19, 5 commits

Each WP is self-contained: after completion, all new code is tested and the system is in a stable state. Chat interruptions between WPs are safe.

**Commit convention:** One commit per step. Conventional Commits format. `--no-verify`.

**Tag:** `v3.3.0` on both repos after smoke test passes (Step 19).

---

## Appendix D: Decision Summary

| # | Question | Decision | Source |
|---|----------|----------|--------|
| 1 | Module path | `EC/workerbee/` | Target Architecture §3 |
| 2 | Spike relationship | Rewrite with reference | Triangle consensus |
| 3 | Service architecture | M² (8200) + S5 (8300) separate HTTP services | Mirko decision |
| 4 | `/execute` scope | Mandatory in WP 3.3 | AD-3.2, Mirko decision |
| 5 | M²↔S5 boundary | HTTP-only, governance bundle passed inline | ChatGPT correction |
| 6 | M² startup tolerance | Starts without S5, reports degraded capability | ChatGPT correction |
| 7 | Worker unavailable policy | `worker_unavailable` error, no silent S2 fallback | ChatGPT recommendation, Phase 3 |
