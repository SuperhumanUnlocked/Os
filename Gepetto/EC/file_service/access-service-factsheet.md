# Access Service - Fact Sheet

**Component:** Gepetto.EC.FileService  
**Fact Sheet Version:** v2.0.0  
**Describes Code Version:** v1.8.0 (Post WP 3.3b)  
**Last Updated:** 2026-04-12  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (315 tests)

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop)

| Tool | Args | Returns | Mutating |
|------|------|---------|----------|
| `access_list` | `path` | `{files, directories}` | No |
| `access_read_preview` | `path, lines=80` | `{content, lines_returned, truncated}` | No |
| `access_read_tail` | `path, lines=80` | `{content, lines_returned, truncated}` | No |
| `access_read_range` | `path, start, end` | `{content, lines_returned, truncated}` | No |
| `access_tree` | `path=".", max_depth=3, exclude_patterns=[]` | `{tree, entry_count}` | No |
| `access_search_content` | `query, path=".", file_pattern="*", max_results=20, context_lines=2` | `{matches, match_count}` | No |
| `access_read_multi` | `paths[], lines=80` | `{results[], total_success}` | No |
| `access_write` | `path, content` | `{request_id, status: "pending_confirmation"}` | Yes |
| `access_append` | `path, content` | `{request_id, status: "pending_confirmation"}` | Yes |
| `access_edit` | `path, edits[{old_text, new_text}], dry_run=false` | `{status, diff}` or `{request_id}` | Yes |
| `access_delete` | `path` | `{request_id, status: "pending_confirmation"}` | Yes |

**Auth:** All MCP tools require active session (external clients only).

### HTTP Endpoints (Spark LLMs + UI)

#### Filesystem Operations (`/access_*`)

| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/access_list` | POST | `{path}` | `{files, directories}` | IP+ClientID |
| `/access_read_preview` | POST | `{path, lines}` | `{content, truncated}` | IP+ClientID |
| `/access_read_tail` | POST | `{path, lines}` | `{content, truncated}` | IP+ClientID |
| `/access_read_range` | POST | `{path, start, end}` | `{content}` | IP+ClientID |
| `/access_tree` | POST | `{path, max_depth, exclude_patterns}` | `{tree, entry_count}` | IP+ClientID |
| `/access_search_content` | POST | `{query, path, file_pattern, max_results, context_lines}` | `{matches, match_count}` | IP+ClientID |
| `/access_read_multi` | POST | `{paths, lines}` | `{results[], total_success}` | IP+ClientID |
| `/access_write` | POST | `{path, content}` | `{request_id}` | IP+ClientID |
| `/access_append` | POST | `{path, content}` | `{request_id}` | IP+ClientID |
| `/access_edit` | POST | `{path, edits[{old_text, new_text}], dry_run}` | `{status, diff}` or `{request_id}` | IP+ClientID |
| `/access_delete` | POST | `{path}` | `{request_id}` | IP+ClientID |

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

**Granular action mapping:** Each endpoint passes its specific action (`list`, `read_preview`, `read_tail`, `read_range`, `write`, `append`, `edit`, `delete`) to `check_access()`. Read actions map to `read` policy; write actions map to their specific confirmation mode.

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
| `/ops/clients` | GET | Approve filter | List client settings (AD-3.15) |
| `/ops/clients/{id}` | PUT | Approve filter | Update client confirmation modes |

**Security:** Ops endpoints use `ops.visible_client_ids` (read) and `ops.approve_client_ids` (write). Actor≠Actor invariant prevents self-approval.

#### Other Endpoints

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | None | Health check |

### Admin CLI

```bash
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.M2.admin list                         # List pending write requests
.\venv\Scripts\python.exe -m Gepetto.M2.admin show <request_id>            # Show request details
.\venv\Scripts\python.exe -m Gepetto.M2.admin approve <request_id>         # Execute write/append/edit/delete
.\venv\Scripts\python.exe -m Gepetto.M2.admin reject <request_id>          # Reject request
.\venv\Scripts\python.exe -m Gepetto.M2.admin sessions                     # List active sessions
.\venv\Scripts\python.exe -m Gepetto.M2.admin sessions-requests            # List pending session requests
.\venv\Scripts\python.exe -m Gepetto.M2.admin approve-session <client_id>  # Approve session request
.\venv\Scripts\python.exe -m Gepetto.M2.admin cleanup                      # Cleanup expired requests
```

---

## State

**DB:** SQLite `EC/file_service/data/access.db` (ACID, multi-process safe)  
**Client Settings DB:** SQLite `EC/file_service/data/client_settings.db` (AD-3.15, WP 3.3b) — runtime-mutable confirmation modes per client  
**Sessions:** SQLite-backed (active sessions + workspace root revision)  
**Session Requests:** SQLite-backed (pending approval requests from external clients)  
**Pending Writes:** `EC/file_service/data/pending_queue.jsonl` (JSONL event log) + SQLite-backed request metadata  
**Pending Payloads:** `EC/file_service/data/pending_payloads/req_*.txt` (temp files, cleaned on success)  
**Audit Log:** `EC/file_service/data/access_log.jsonl` (JSONL, append-only)  
**Config:** `EC/file_service/config/service.yaml` (runtime), `MK/policies/clients.yaml`, `MK/policies/zones.yaml`

**SQLite Tables (access.db):**
- `sessions`: client_id, session_id, workspace_root_revision, status, expires_at
- `session_requests`: client_id, requested_at, scopes, status (pending/approved/denied)
- `workspace_config`: key-value store (root_revision)

**SQLite Tables (client_settings.db):**
- `client_settings`: client_id, write_mode, append_mode, edit_mode, delete_mode, read_mode, updated_by, updated_at

---

## Config

### Clients (`MK/policies/clients.yaml`)

| Client | Type | Session | Limits | Write | Append | Edit | Delete |
|--------|------|---------|--------|-------|--------|------|--------|
| `claude_desktop` | `external` | Required | 150 lines / 15KB | always | always | always | always |
| `chatgpt_desktop` | `external` | Required | 180 lines / 20KB | always | always | always | always |
| `spark_llm` | `local_remote` | No | Unlimited | require | auto | require | require |
| `gepetto_ui` | `admin` | No | Unlimited | require | require | require | require |

**Runtime override (AD-3.15):** `client_settings.db` overrides `clients.yaml` confirmation modes at runtime. Seeded from YAML on first boot; DB wins on subsequent starts. Toggled via `/ops/clients/{id}` PUT or Governance Panel UI.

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
     - delete: require existing FILE
     - edit: require existing FILE (+ dry_run bypasses confirmation)
     - If missing/wrong type: denied (NO session request created)
  ↓
1. Client exists? → NO: denied (unknown_client)
  ↓
2. IF external + read operation → Session exists?
     - NO: session_required (creates session REQUEST in DB)
     - YES: refresh session, continue
  ↓
3. IF write/append/edit/delete → check confirmation mode (AD-3.15)
     - client_settings.db lookup (runtime override)
     - "auto": execute immediately (zone policy still applies)
     - "always"/"require": pending_confirmation
  ↓
4. Policy eval (reads) / Zone eval (auto-approved writes) → deny: denied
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
5. Client settings DB NOT re-seeded (DB is authoritative after first boot)
6. Audit log entry for config_reloaded

---

## Dependencies

**Runtime:** Python 3.14+, FastAPI 0.104.1+, FastMCP 2.14.0+, PyYAML 6.0.1+  
**Requires:** None (standalone service)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP via S5), Gepetto UI (HTTP), Admin CLI

---

## Invariants

- Policy evaluation MUST be deterministic given (client_id, action, path) and config
- Session gate MUST apply only to external + read; MUST NOT affect write operations
- Confirmation mode from `client_settings.db` overrides `clients.yaml` (AD-3.15)
- Existence checks MUST occur BEFORE session gate (prevents spurious session requests)
- All write/append/edit/delete via MCP MUST result in pending_confirmation (external = always)
- Workspace root change MUST increment root_revision AND clear all sessions + requests
- reload_config() MUST reload ALL three YAMLs, use ENV-first root, re-instantiate WriteExecutor
- ConfirmationHub MUST NOT be re-instantiated on reload (preserves queue state)
- Audit log MUST be append-only; MCP MUST NOT write to stdout
- Zone matching MUST use longest-prefix; priority breaks ties
- HTTP MUST enforce IP allowlist; non-whitelisted IPs = 403
- Ops approve/reject MUST enforce Actor≠Actor (no self-approval)
- `gepetto_ui` MUST be bound to localhost only (127.0.0.1, ::1)
- Edit dry_run MUST NOT create pending request (preview only)
- Delete MUST NOT support directories (files only)

---

## Gotchas

- **External reads require active session** → First request creates session REQUEST → Admin approves → Session active
- **All writes require confirmation** → Even `admin` via MCP (security: external channel = always pending)
- **Edit dry_run is free** → No confirmation needed, returns diff preview
- **Delete is files only** → Directory delete = denied
- **client_settings.db wins over YAML** → Runtime toggle via Governance Panel; YAML is seed-only
- **Existence checks BEFORE session gate** → Read non-existent file = denied (no session request)
- **Workspace root change invalidates ALL sessions** → Root revision increments, all sessions cleared
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403
- **Append requires existing file** → Append to non-existent file = denied
- **MCP uses module invocation** → `python -m Gepetto.EC.file_service.adapters.mcp_adapter` with `PYTHONPATH=D:\Lab`

---

## Test/Smoke

```powershell
# Full test suite (315 tests)
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\EC\file_service -v

# HTTP smoke tests
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Client-Id: gepetto_ui" http://127.0.0.1:8100/ops/workspace/current | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Access-Client-Id: gepetto_ui" -d '{"path": "workspace"}' http://127.0.0.1:8100/access_list | python -m json.tool
```

---

## Directory Structure

```
Gepetto/EC/file_service/                # S1: File Operations
├── access_service.py                   # Core + Gatekeeper (check_access, reload_config)
├── file_ops.py                         # File operations + limits + edit logic
├── write_executor.py                   # Write/append/edit/delete execution
├── adapters/
│   ├── mcp_adapter.py                  # MCP stdio (FastMCP) — 11 tools
│   ├── http_adapter.py                 # FastAPI (port 8100)
│   ├── http_common.py                  # Shared HTTP helpers
│   ├── http_deps.py                    # FastAPI dependency injection
│   ├── http_endpoints_fileops.py       # /access_* endpoints (11)
│   ├── http_endpoints_ops_pending.py   # /ops/pending/*
│   ├── http_endpoints_ops_workspace.py # /ops/workspace/*
│   ├── http_endpoints_ops_sessions.py  # /ops/sessions/*
│   └── http_endpoints_ops_clients.py   # /ops/clients/* (AD-3.15)
├── config/
│   ├── service.yaml                    # Runtime config (gitignored)
│   ├── service.yaml.template           # Template for new installs
│   └── claude_desktop_mcp.json.template
├── data/                               # Runtime (gitignored)
│   ├── access.db                       # Sessions, requests, workspace
│   ├── client_settings.db              # Confirmation modes (AD-3.15)
│   ├── access_log.jsonl
│   ├── pending_queue.jsonl
│   └── pending_payloads/
└── tests/                              # 315 tests
```

**Governance layer:** `M2/` (SessionManager, PolicyEngine, ConfirmationHub, AuditLogger) and `MK/policies/` (clients.yaml, zones.yaml) are separate components — see M² Fact Sheet.

---

## Recent Changes

### WP 3.3b — Worker Write Access (2026-03-24)

- Added 4 write tools: `access_edit` (search-replace with dry_run), `access_delete` (file only)
- Dual-path HTTP+MCP for all 11 tools
- `client_settings.db` (AD-3.15): runtime-mutable confirmation modes per client
- Governance Panel UI for toggling write permissions
- Unified read gate (INV-4): single check_access path for reads
- Write-ops counter (AD-3.16) for audit

### Phase 2.20 — Structural Realignment (2026-03-12)

- Decomposed `services/access/` into Target Architecture structure
- `EC/file_service/`: Core file ops, adapters, write executor
- `M2/`: Governance (sessions, policy, confirmation, audit)
- `MK/policies/`: Policy YAMLs (clients, zones)
- Added `policies_dir` DI parameter to AccessService (test seam)
- MCP adapter: module invocation with PYTHONPATH

### Phase 2.10c — Access Service Stabilization (2026-03-04)

- Added `gepetto_ui` as `admin` client
- FileOps endpoints pass granular actions
- `reload_config()` full reload with fresh components

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)  
**Last Review:** 2026-04-12
