# M² Governance - Fact Sheet

**Component:** Gepetto.M2  
**Fact Sheet Version:** v1.0.0  
**Describes Code Version:** v1.0.0  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (82+55 tests)

---

## Interface

### HTTP Endpoints (Port 8200, via Caddy `/m2/*`)

| Endpoint | Method | Purpose | Response |
|----------|--------|---------|----------|
| `/execute` | POST | Unified execution — routes to S5 (worker) or S2 (chat) | S5 WorkerResult or S2 chat response |
| `/api/profiles` | GET | Unified profile view from S0 Registry | `{"profiles": [...], "source": "registry"}` |
| `/api/worker/models` | GET | Worker-capable models (capabilities + status) | `{"models": [...]}` |
| `/health` | GET | Health check (includes S5 reachability) | `{"status": "ok", "s5_reachable": bool}` |

### Execution Routing (S0-based, AD-3.2)

```
POST /execute {model_id, messages, ...}
  → S0 lookup: capabilities.tools?
    → tools:true + MK governance entry → S5 Worker (/run)
    → tools:true + no MK governance → S2 Chat (fail closed)
    → tools:false → S2 Chat (messages passthrough)
    → no running instance → error
```

**M² is a thin structural router** — 3 lookups + 1 forward. MUST NOT parse tasks, inspect tool history, preflight, manage worker loop state, or import `EC.workerbee` (AD-3.8).

### Admin CLI (for S1 pending writes)

```powershell
$env:PYTHONPATH = "D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.M2.admin list
.\Gepetto\venv\Scripts\python.exe -m Gepetto.M2.admin approve <request_id>
.\Gepetto\venv\Scripts\python.exe -m Gepetto.M2.admin reject <request_id>
```

---

## Architecture

### Subdomains

| Domain | Path | Purpose |
|--------|------|---------|
| Flow | `flow/` | ExecutionRouter, ConfirmationHub, pending ops endpoints |
| Identity | `identity/` | SessionManager, session stores (SQLite + in-memory) |
| Policy | `policy/` | PolicyEngine, WorkerPolicy, GovernanceBundle |
| Boundary | `boundary/` | Workspace management endpoints |
| Clients | `clients/` | S2ProfilesClient (HTTP) |

### Key Components

| Component | Purpose |
|-----------|---------|
| `ExecutionRouter` | S0-based routing: S5 or S2. Passes governance bundle + dynamic `llm_endpoint` to S5 |
| `GovernanceBundle` | Assembles MK policy data for S5: system prompt, tool config, constraints |
| `PolicyEngine` | Evaluates client access (read/write) against `clients.yaml` + `zones.yaml` |
| `WorkerPolicy` | Loads `worker_policy.yaml` + `worker_governance.yaml` for S5 authorization |
| `ConfirmationHub` | Manages S1 pending write queue (approve/reject lifecycle) |
| `SessionManager` | External client session lifecycle (create, validate, expire) |
| `S2ProfilesClient` | HTTP client to S2 for profile data (fallback, legacy) |

---

## Config

MK policy files at `MK/policies/`:

| File | Purpose |
|------|---------|
| `clients.yaml` | Client definitions (type, limits, confirmation modes) |
| `zones.yaml` | Filesystem zone access rules (path prefixes, actions) |
| `worker_policy.yaml` | Worker authorization rules |
| `worker_governance.yaml` | Worker system prompt, tool config, constraints |

---

## Dependencies

| Dependency | Purpose | Failure Mode |
|------------|---------|--------------|
| S0 Registry DB (local SQLite) | Profile lookup, endpoint resolution | FATAL at startup |
| S5 Worker (localhost:8300) | Worker execution (`/run`) | Degraded (worker models unavailable) |
| S2 Router (localhost:8000) | Chat passthrough | Chat execution fails |
| S1 Access (localhost:8100) | File operations (via S5) | Write tools unavailable |

**Used By:** UI (via Caddy `/m2/*`), S1 AccessService (imports M2 library directly for governance)

**AD-3.8 (amended):** M² may import `EC.registry`. M² MUST NOT import `EC.workerbee`.

---

## Invariants

- `/execute` MUST route on S0 `capabilities.tools` — no hardcoded routing
- M² MUST NOT parse tasks, inspect tool history, or manage worker loop state (AD-3.8)
- S5 not Caddy-exposed — M² is sole entry point for worker execution
- Governance bundle MUST be assembled from MK policy files, not hardcoded
- M² MUST start without S5 and report degraded capability (AD-3.9)
- Dynamic `llm_endpoint` MUST be resolved from Registry per-request (AP-5)
- Messages passthrough (S2 path): only `{role, content}` forwarded, sanitized

---

## Gotchas

- **Dual role:** M² is both HTTP service (port 8200) AND library (imported by S1 for governance)
- **S5 not Caddy-exposed:** All worker requests go through M² — never directly to S5
- **Registry DB mandatory:** M² fails fast at startup if `registry.db` missing
- **`llm_endpoint` dynamic:** Resolved from Registry per-request, not cached
- **Messages passthrough sanitization:** History truncated to 50 msgs / 100k chars, only `{role, content}`

---

## Directory Structure

```
Gepetto/M2/
├── service.py                  # FastAPI app (port 8200), /execute, /api/profiles, /health
├── admin.py                    # Admin CLI (list, approve, reject pending writes)
├── audit_logger.py             # Audit log for governance actions
├── flow/
│   ├── execution_router.py     # S0-based routing: S5 or S2
│   ├── confirmation_hub.py     # Pending write queue
│   └── http_endpoints_ops_pending.py
├── identity/
│   ├── session_manager.py      # Session lifecycle
│   ├── stores/                 # SQLite + in-memory session stores
│   └── http_endpoints_ops_sessions.py
├── policy/
│   ├── policy_engine.py        # Client access evaluation
│   ├── worker_policy.py        # Worker authorization
│   └── governance_bundle.py    # MK policy assembly for S5
├── boundary/
│   └── http_endpoints_ops_workspace.py
├── clients/
│   └── s2_profiles_client.py   # S2 HTTP client
└── tests/                      # 82+55 tests across subdomains
```

---

## Start

```powershell
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.M2.service
```

## Test/Smoke

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\M2 -v

curl http://127.0.0.1:8200/health
curl http://127.0.0.1:8200/api/profiles
```
