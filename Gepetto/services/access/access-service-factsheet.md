# Access Service - Fact Sheet

**Component:** Gepetto.Services.Access  
**Fact Sheet Version:** v1.5.0  
**Describes Code Version:** v1.4.3 (Phase 2.10c)  
**Last Updated:** 2026-03-04  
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

#### Filesystem Operations (`/fs/*`)
| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/fs/list` | POST | `{path}` + Header | `{files, directories}` | IP+ClientID |
| `/fs/read_preview` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/fs/read_tail` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/fs/read_range` | POST | `{path, start, end}` + Header | `{content}` | IP+ClientID |
| `/fs/write` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |
| `/fs/append` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |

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
python access_admin.py list                         # List pending write requests
python access_admin.py show <request_id>            # Show request details
python access_admin.py approve <request_id>         # Execute write/append
python access_admin.py reject <request_id>          # Reject request
python access_admin.py sessions                     # List active sessions
python access_admin.py sessions-requests            # List pending session requests
python access_admin.py approve-session <client_id>  # Approve session request
python access_admin.py cleanup                      # Cleanup expired requests
```

---

## State

**DB:** SQLite `data/access.db` (ACID, multi-process safe)  
**Sessions:** SQLite-backed (active sessions + workspace root revision)  
**Session Requests:** SQLite-backed (pending approval requests from external clients)  
**Pending Writes:** `data/pending_queue.jsonl` (JSONL event log) + SQLite-backed request metadata  
**Pending Payloads:** `data/pending_payloads/req_*.txt` (temp files, cleaned on success)  
**Audit Log:** `data/access_log.jsonl` (JSONL, append-only)  
**Config:** `config/*.yaml` (service, clients, zones)

**SQLite Tables:**
- `sessions`: client_id, session_id, workspace_root_revision, status, expires_at
- `session_requests`: client_id, requested_at, scopes, status (pending/approved/denied)
- `workspace_config`: key-value store (root_revision)

---

## Config

### Clients (`clients.yaml`)

| Client | Type | Session | Limits | Write | Append |
|--------|------|---------|--------|-------|--------|
| `claude_desktop` | `external` | Required | 150 lines / 15KB | always | always |
| `chatgpt_desktop` | `external` | Required | 180 lines / 20KB | always | always |
| `spark_llm` | `local_remote` | No | Unlimited | require | auto |
| `gepetto_router` | `local_remote` | No | Unlimited | require | auto |
| `gepetto_ui` | `admin` | No | Unlimited | require | require |
| `access_admin` | `admin` | No | Unlimited | auto | auto |

**`gepetto_ui` security model:** `type: admin` grants session-free access and admin zone policies. `write: require` / `append: require` provides defense-in-depth (UI has no write functionality today). Access restricted to localhost via `ip_client_binding` (127.0.0.1, ::1).

### Service Config (`service.yaml`)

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

**Post-reload reference chain:**
```
AccessService.file_ops       → FileOperations(new_root)     ✅ fresh
AccessService.write_executor → WriteExecutor(new file_ops)  ✅ fresh
AccessService.confirmation_hub.write_executor → same fresh  ✅ re-wired
AccessService.confirmation_hub.workspace_root → new_root    ✅ re-wired
AccessService.policy_engine  → PolicyEngine(fresh configs)  ✅ fresh
```

---

## Dependencies

**Runtime:** Python 3.13+, FastAPI 0.104.1+, FastMCP 2.14.0+, PyYAML 6.0.1+  
**Requires:** None (standalone service)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP), Gepetto UI (HTTP), Admin CLI

---

## Client Types

| Type | Session | Output Limits | Write Approval | Example |
|------|---------|---------------|----------------|---------|
| `external` | YES (4h TTL) | Configurable | ALWAYS pending | claude_desktop, chatgpt_desktop |
| `local_remote` | NO | Configurable/Unlimited | ALWAYS pending | spark_llm, gepetto_router |
| `admin` | NO | Unlimited | Configurable per client | gepetto_ui (require), access_admin (auto) |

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
- **FileOps pass granular actions** → `list`, `read_preview`, `read_tail`, `read_range` (not generic `read`)
- **Workspace root change invalidates ALL sessions** → Root revision increments, all sessions cleared
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403
- **Append requires existing file** → Append to non-existent file = denied
- **`/config/workspace` removed** → Use `/ops/workspace/current` instead
- **InMemorySessionStore** → Default `store_file=None` = pure in-memory (no stray `data/` dirs)
- **MCP tests (9)** → Pre-existing failures due to API mismatch; not blocking

---

## Test/Smoke

```bash
# Unit tests (169 passing, 9 pre-existing MCP failures)
cd D:\ai\Gepetto\services
..\venv\Scripts\python.exe -m pytest access\tests\ -v

# Config validation
python access_service.py --test-config

# HTTP smoke tests
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/workspace/current | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Client-Id: gepetto_ui" -d '{"path": "workspace"}' http://127.0.0.1:8100/fs/list | python -m json.tool
```

---

## Directory Structure

```
Gepetto/services/access/
├── access_service.py          # Core + Gatekeeper (check_access, reload_config)
├── session_manager.py         # Session lifecycle
├── policy_engine.py           # Zone matching + policy eval + action mapping
├── confirmation_hub.py        # Pending queue (JSONL + reload)
├── write_executor.py          # Write execution
├── file_ops.py                # File operations + limits
├── audit_logger.py            # JSONL audit trail
├── access_admin.py            # CLI admin tool
├── adapters/
│   ├── mcp_adapter.py                 # MCP stdio (FastMCP)
│   ├── http_adapter.py                # FastAPI (port 8100)
│   ├── http_common.py                 # Shared HTTP helpers
│   ├── http_deps.py                   # FastAPI dependency injection
│   ├── http_endpoints_fileops.py      # /fs/* endpoints
│   ├── http_endpoints_ops_pending.py  # /ops/pending/* endpoints
│   ├── http_endpoints_ops_workspace.py # /ops/workspace/* endpoints
│   └── http_endpoints_ops_sessions.py # /ops/sessions/* endpoints
├── stores/
│   ├── session_store.py                   # Abstract interface
│   ├── in_memory_store.py                 # In-memory (store_file=None default)
│   ├── sqlite_session_store.py            # SQLite (sessions + root_revision)
│   └── sqlite_session_request_store.py    # SQLite (session requests)
├── config/
│   ├── service.yaml           # Service config (workspace.root, ENV-overridable)
│   ├── service.yaml.template  # Template for new installs
│   ├── clients.yaml           # Client definitions (incl. gepetto_ui admin)
│   └── zones.yaml             # Zone policies
├── data/
│   ├── access.db              # SQLite database
│   ├── access_log.jsonl       # Audit trail
│   ├── pending_queue.jsonl    # Pending write events
│   └── pending_payloads/      # Temp payload files
└── tests/                     # 178 tests (169 passing, 9 pre-existing MCP)
```

---

## Recent Changes

### Phase 2.10c — Access Service Stabilization (2026-03-04)

| WP | Change | Impact |
|----|--------|--------|
| 2.10c.1 | Added `gepetto_ui` as `admin` client to `clients.yaml` | UI operations no longer fail with `unknown_client` |
| 2.10c.2 | FileOps endpoints pass granular actions (`list`, `read_preview`, etc.) instead of generic `read` | Step 0.5 existence checks now execute correctly |
| 2.10c.3 | `reload_config()` reloads all YAMLs, ENV-first, fresh WriteExecutor | No stale references after workspace root change |
| 2.10c.3 | `InMemorySessionStore` default `store_file=None` | No stray `data/` directories at CWD |
| 2.10c.4 | Removed legacy `/config/workspace` endpoint | Use `/ops/workspace/current` instead |
| 2.10c.5 | Fact Sheet updated to v1.5.0 | Current documentation |

### Phase 2.10b — Bug Fixes (2026-03-04)

| WP | Change |
|----|--------|
| 2.10b.1 | Fixed `apply_workspace_root_change()` stale refs + behavioral test |
| 2.10b.2 | Export `GEPETTO_WORKSPACE_ROOT` (resolved, non-empty) in start script |

### Phase 2.10 — Portability (2026-03-03)

Config Layer, ENV-first portability, BundleRoot resolution via marker file. Tagged `v2.10.0`.

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)  
**Last Review:** 2026-03-04
