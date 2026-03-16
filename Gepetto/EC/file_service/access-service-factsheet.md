# Access Service - Fact Sheet

**Component:** Gepetto.EC.FileService  
**Fact Sheet Version:** v1.6.0  
**Describes Code Version:** v1.5.0 (Phase 2.20)  
**Last Updated:** 2026-03-12  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop)
| Tool | Args | Returns | Auth |
|------|------|---------|------|
| `access_list` | `path` | `{files: [...], directories: [...]}` | Session (external only) |
| `access_read_preview` | `path, lines=80` | `{content, lines_returned, truncated}` | Session (external only) |
| `access_read_tail` | `path, lines=80` | `{content, lines_returned, truncated}` | Session (external only) |
| `access_read_range` | `path, start, end` | `{content, lines_returned, truncated}` | Session (external only) |
| `access_write` | `path, content` | `{request_id, status: "pending_confirmation"}` | Session (external only) |
| `access_append` | `path, content` | `{request_id, status: "pending_confirmation"}` | Session (external only) |

### HTTP Endpoints (Spark LLMs + UI)

#### Filesystem Operations (`/access_*`)
| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/access_list` | POST | `{path}` + Header | `{files, directories}` | IP+ClientID |
| `/access_read_preview` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/access_read_tail` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/access_read_range` | POST | `{path, start, end}` + Header | `{content}` | IP+ClientID |
| `/access_tree` | POST | `{path, max_depth, exclude_patterns}` + Header | `{tree, entry_count}` | IP+ClientID |
| `/access_search_content` | POST | `{query, path, file_pattern, max_results, context_lines}` + Header | `{matches, match_count}` | IP+ClientID |
| `/access_read_multi` | POST | `{paths, lines}` + Header | `{results[], total_success}` | IP+ClientID |
| `/access_write` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |
| `/access_append` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

**Granular action mapping:** Each FileOps endpoint passes its specific action (`list`, `read_preview`, `read_tail`, `read_range`) to `check_access()`. These map to `read` policy internally via PolicyEngine.

#### Ops Endpoints (`/ops/*`)
| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/ops/pending` | GET | Visibility filter | List pending write requests |
| `/ops/pending/{id}` | GET | Visibility filter | Get request details (no payload) |
| `/ops/pending/{id}/approve` | POST | Approve filter + Actor≠Actor | Approve and execute write |
| `/ops/pending/{id}/reject` | POST | Approve filter + Actor≠Actor | Reject and remove write |
| `/ops/sessions/requests` | GET | Approve filter | List session requests |
| `/ops/sessions/requests/approve` | POST | Approve filter | Approve session request |
| `/ops/sessions/requests/deny` | POST | Approve filter | Deny session request |
| `/ops/workspace/current` | GET | Visibility filter | Get current workspace root |
| `/ops/workspace/change` | POST | Approve filter | Change workspace root |

**Security:** Ops endpoints use `ops.visible_client_ids` (read) and `ops.approve_client_ids` (write). Actor≠Actor invariant prevents self-approval.

#### Other Endpoints
| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | None | Health check |

### Admin CLI
```bash
cd D:\Lab\Gepetto
.\venv\Scripts\python.exe M2/admin.py list                         # List pending write requests
.\venv\Scripts\python.exe M2/admin.py show <request_id>            # Show request details
.\venv\Scripts\python.exe M2/admin.py approve <request_id>         # Execute write/append
.\venv\Scripts\python.exe M2/admin.py reject <request_id>          # Reject request
.\venv\Scripts\python.exe M2/admin.py sessions                     # List active sessions
.\venv\Scripts\python.exe M2/admin.py sessions-requests            # List pending session requests
.\venv\Scripts\python.exe M2/admin.py approve-session <client_id>  # Approve session request
.\venv\Scripts\python.exe M2/admin.py cleanup                      # Cleanup expired requests
```

---

## State

**DB:** SQLite `EC/file_service/data/access.db` (ACID, multi-process safe)  
**Sessions:** SQLite-backed (active sessions + workspace root revision)  
**Session Requests:** SQLite-backed (pending approval requests from external clients)  
**Pending Writes:** `EC/file_service/data/pending_queue.jsonl` (JSONL event log) + SQLite-backed request metadata  
**Pending Payloads:** `EC/file_service/data/pending_payloads/req_*.txt` (temp files, cleaned on success)  
**Audit Log:** `EC/file_service/data/access_log.jsonl` (JSONL, append-only)  
**Config:** `EC/file_service/config/service.yaml` (runtime), `MK/policies/clients.yaml`, `MK/policies/zones.yaml`

**SQLite Tables:**
- `sessions`: client_id, session_id, workspace_root_revision, status, expires_at
- `session_requests`: client_id, requested_at, scopes, status (pending/approved/denied)
- `workspace_config`: key-value store (root_revision)

---

## Config

### Clients (`MK/policies/clients.yaml`)

| Client | Type | Session | Limits | Write | Append |
|--------|------|---------|--------|-------|--------|
| `claude_desktop` | `external` | Required | 150 lines / 15KB | always | always |
| `chatgpt_desktop` | `external` | Required | 180 lines / 20KB | always | always |
| `spark_llm` | `local_remote` | No | Unlimited | require | auto |
| `gepetto_router` | `local_remote` | No | Unlimited | require | auto |
| `gepetto_ui` | `admin` | No | Unlimited | require | require |
| `access_admin` | `admin` | No | Unlimited | auto | auto |

### Service Config (`EC/file_service/config/service.yaml`)

| Key | Purpose |
|-----|---------|
| `workspace.root` | Workspace root (overridden by `GEPETTO_WORKSPACE_ROOT` ENV) |
| `sessions.timeout_minutes` | Session TTL (default: 240 = 4h) |
| `confirmations.default_timeout_minutes` | Pending write timeout (default: 60) |
| `http.port` | HTTP API port (default: 8100) |
| `http.allowed_ips` | IP whitelist for HTTP access |
| `http.ip_client_binding` | IP→Client-ID mapping |
| `http.ops.visible_client_ids` | Who can see pending requests |
| `http.ops.approve_client_ids` | Who can approve/reject |

### ENV Overrides

| ENV Variable | Overrides | Purpose |
|--------------|-----------|---------|
| `GEPETTO_WORKSPACE_ROOT` | `service.yaml → workspace.root` | Portability (Phase 2.10) |
| `GEPETTO_POLICIES_DIR` | `MK/policies/ auto-resolve` | Deployment portability (Phase 2.20) |

---

## Decision Flow

```
Request → check_access(client_id, action, path)
  ↓
0. Workspace boundary check → Outside root: denied
  ↓
0.5. Existence + Type check (BEFORE session gate!)
     - read_preview/read_tail/read_range: require existing FILE
     - list: require existing DIRECTORY
     - append: require existing FILE
     - If missing/wrong type: denied (NO session request created)
  ↓
1. Client exists? → NO: denied (unknown_client)
  ↓
2. IF external + read operation → Session exists?
     - NO: session_required (creates session REQUEST in DB)
     - YES: refresh session, continue
  ↓
3. IF write/append → pending_confirmation (SKIP policy!)
  ↓
4. Policy eval (ONLY for reads) → deny: denied
  ↓
5. allow
```

---

## reload_config() Behavior (Phase 2.10c.3)

Full reload of all config files with fresh component instances:

1. Reloads `service.yaml`, `clients.yaml`, `zones.yaml`
2. ENV-first root resolution (`GEPETTO_WORKSPACE_ROOT` > `service.yaml`)
3. Re-instantiates: PolicyEngine, FileOperations, WriteExecutor
4. Re-wires ConfirmationHub (preserves in-flight queue state)
5. Audit log entry for config_reloaded

---

## Dependencies

**Runtime:** Python 3.14+, FastAPI 0.104.1+, FastMCP 2.14.0+, PyYAML 6.0.1+  
**Requires:** None (standalone service)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP), Gepetto UI (HTTP), Admin CLI

---

## Invariants

- Policy evaluation MUST be deterministic given (client_id, action, path) and config
- Session gate MUST apply only to external + read; MUST NOT affect write operations
- Write/append MUST skip policy in check_access() (policy checked at approval time)
- Existence checks MUST occur BEFORE session gate (prevents spurious session requests)
- All write/append via API/MCP MUST result in pending_confirmation (no direct writes)
- Workspace root change MUST increment root_revision AND clear all sessions + requests
- reload_config() MUST reload ALL three YAMLs, use ENV-first root, re-instantiate WriteExecutor
- ConfirmationHub MUST NOT be re-instantiated on reload (preserves queue state)
- Audit log MUST be append-only; MCP MUST NOT write to stdout
- Zone matching MUST use longest-prefix; priority breaks ties
- HTTP MUST enforce IP allowlist; non-whitelisted IPs = 403
- Ops approve/reject MUST enforce Actor≠Actor (no self-approval)
- `gepetto_ui` MUST be bound to localhost only (127.0.0.1, ::1)

---

## Gotchas

- **External reads require active session** → First request creates session REQUEST → Admin approves → Session active
- **All writes require confirmation** → Even `admin` via MCP (security: external channel = always pending)
- **Write policy check deferred** → check_access() skips policy for write/append
- **Existence checks BEFORE session gate** → Read non-existent file = denied (no session request)
- **Workspace root change invalidates ALL sessions** → Root revision increments, all sessions cleared
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403
- **Append requires existing file** → Append to non-existent file = denied
- **MCP uses module invocation** → `python -m Gepetto.EC.file_service.adapters.mcp_adapter` with `PYTHONPATH=D:\Lab`

---

## Test/Smoke

```powershell
# Unit tests (236 passing, 1 xfail)
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 -v

# HTTP smoke tests
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/workspace/current | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Access-Client-Id: gepetto_ui" -d '{"path": "workspace"}' http://127.0.0.1:8100/access_list | python -m json.tool
```

---

## Directory Structure (Phase 2.20)

```
Gepetto/
├── EC/file_service/                    # S1: File Operations
│   ├── access_service.py              # Core + Gatekeeper (check_access, reload_config)
│   ├── file_ops.py                    # File operations + limits
│   ├── write_executor.py             # Write execution
│   ├── adapters/
│   │   ├── mcp_adapter.py            # MCP stdio (FastMCP)
│   │   ├── http_adapter.py           # FastAPI (port 8100)
│   │   ├── http_common.py            # Shared HTTP helpers
│   │   ├── http_deps.py              # FastAPI dependency injection
│   │   ├── http_endpoints_fileops.py  # /fs/* endpoints
│   │   ├── http_endpoints_ops_pending.py   # /ops/pending/*
│   │   ├── http_endpoints_ops_workspace.py # /ops/workspace/*
│   │   └── http_endpoints_ops_sessions.py  # /ops/sessions/*
│   ├── config/
│   │   ├── service.yaml               # Runtime config (gitignored)
│   │   ├── service.yaml.template      # Template for new installs
│   │   └── claude_desktop_mcp.json.template
│   ├── data/                          # Runtime (gitignored)
│   │   ├── access.db
│   │   ├── access_log.jsonl
│   │   ├── pending_queue.jsonl
│   │   └── pending_payloads/
│   └── tests/                         # 124 tests
├── M2/                                # Governance
│   ├── identity/                      # SessionManager + Stores
│   ├── policy/                        # PolicyEngine
│   ├── flow/                          # ConfirmationHub
│   ├── boundary/                      # Workspace root enforcement
│   ├── audit_logger.py
│   ├── admin.py                       # Admin CLI
│   └── tests/                         # 82 tests
└── MK/policies/                       # Policy configs
    ├── clients.yaml
    └── zones.yaml
```

---

## Recent Changes

### Phase 2.20 — Structural Realignment (2026-03-12)

Decomposed `services/access/` into Target Architecture structure:
- `EC/file_service/`: Core file ops, adapters, write executor
- `M2/`: Governance (sessions, policy, confirmation, audit)
- `MK/policies/`: Policy YAMLs (clients, zones)
- Added `policies_dir` DI parameter to AccessService (test seam)
- MCP adapter: module invocation with PYTHONPATH
- 236 tests passing, live smoke test 6/6

### Phase 2.10c — Access Service Stabilization (2026-03-04)

- Added `gepetto_ui` as `admin` client
- FileOps endpoints pass granular actions
- `reload_config()` full reload with fresh components
- Removed legacy `/config/workspace` endpoint

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)  
**Last Review:** 2026-03-12
