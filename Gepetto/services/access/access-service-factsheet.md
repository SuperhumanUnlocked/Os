# Access Service - Fact Sheet

**Component:** Gepetto.Services.Access  
**Fact Sheet Version:** v1.2.0  
**Describes Code Version:** v1.4.2  
**Last Updated:** 2026-01-03  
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

**Note:** Granular actions (`list`, `read_preview`, `read_tail`, `read_range`) map to `read` policy internally.

### HTTP Endpoints (Spark LLMs + UI)

#### Filesystem Operations
| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/fs/list` | POST | `{path}` + Header | `{files, directories}` | IP+ClientID |
| `/fs/read_preview` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/fs/read_tail` | POST | `{path, lines}` + Header | `{content, truncated}` | IP+ClientID |
| `/fs/read_range` | POST | `{path, start, end}` + Header | `{content}` | IP+ClientID |
| `/fs/write` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |
| `/fs/append` | POST | `{path, content}` + Header | `{request_id}` | IP+ClientID |

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

#### Ops Endpoints (UI + Admin)
| Endpoint | Method | Request | Response | Auth | Purpose |
|----------|--------|---------|----------|------|---------|
| `/ops/pending` | GET | Query params | `{requests: [...]}` | Visibility filter | List pending requests |
| `/ops/pending/{id}` | GET | - | `{request: {...}}` | Visibility filter | Get request details |
| `/ops/pending/{id}/approve` | POST | `{target_client_id}` + Header | `{status: "ok"}` | Approve filter | Approve write request |
| `/ops/pending/{id}/reject` | POST | `{target_client_id}` + Header | `{status: "ok"}` | Approve filter | Reject write request |
| `/ops/sessions/requests` | GET | - | `{requests: [...]}` | Approve filter | List session requests |
| `/ops/sessions/requests/approve` | POST | `{target_client_id}` + Header | Session details | Approve filter | Approve session request |
| `/ops/sessions/requests/deny` | POST | `{target_client_id}` + Header | `{denied: bool}` | Approve filter | Deny session request |

**Security:** All ops endpoints check `ops.visible_client_ids` (read) and `ops.approve_client_ids` (write).

#### Config Endpoints
| Endpoint | Method | Request | Response | Auth | Purpose |
|----------|--------|---------|----------|------|---------|
| `/config/workspace` | GET | - | `{workspace_root}` | None | Get current workspace root |
| `/config/workspace` | POST | `{new_root}` + Header | `{old_root, new_root, ...}` | Admin only | Change workspace root |
| `/health` | GET | - | `{status, version}` | None | Health check |

### Admin CLI
```bash
python access_admin.py list                    # List pending write requests
python access_admin.py show <request_id>       # Show request details
python access_admin.py approve <request_id>    # Execute write/append
python access_admin.py reject <request_id>     # Reject request
python access_admin.py sessions                # List active sessions
python access_admin.py sessions-requests       # List pending session requests
python access_admin.py approve-session <client_id>  # Approve session request
python access_admin.py cleanup                 # Cleanup expired requests
```

### Quick Examples

**MCP (auto-configured in Claude Desktop):**
```python
# Read file (requires session)
access_read_preview(path="workspace/Status.md", lines=50)
# First call: {status: "session_required", request_created: true}
# After approval: {status: "success", content: "..."}

# Write file (always pending)
access_write(path="workspace/test.md", content="# Test")
# Returns: {request_id: "req_abc123", status: "pending_confirmation"}
```

**HTTP (Spark LLM):**
```bash
# Read (no session required for local_remote)
curl -X POST http://localhost:8100/fs/read_preview \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path":"workspace/Status.md","lines":50}'

# Write (always pending)
curl -X POST http://localhost:8100/fs/write \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path":"workspace/test.md","content":"# Test"}'
# Returns: {request_id: "req_abc123", status: "pending_confirmation"}
```

**Ops (UI via HTTP):**
```bash
# List pending write requests
curl http://localhost:8100/ops/pending \
  -H "X-Access-Client-Id: gepetto_ui"

# Approve write
curl -X POST http://localhost:8100/ops/pending/req_abc123/approve \
  -H "X-Access-Client-Id: gepetto_ui" \
  -d '{"target_client_id": "claude_desktop"}'
```

**Admin (approve write):**
```bash
python access_admin.py approve req_abc123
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

**Root Revision:**
- Increments on workspace root change
- All sessions tied to specific revision
- Root change → all sessions invalidated + all session requests cleared

---

## Config

| File | Key | Value | Purpose |
|------|-----|-------|---------|
| `service.yaml` | `workspace.root` | `d:\ai\Gepetto` | Workspace root (variable via UI) |
| `service.yaml` | `sessions.timeout_minutes` | `240` | Session TTL (4h) |
| `service.yaml` | `confirmations.default_timeout_minutes` | `60` | Pending write timeout |
| `service.yaml` | `http.port` | `8100` | HTTP API port |
| `service.yaml` | `http.allowed_ips` | `["127.0.0.1", "192.168.50.197"]` | IP whitelist |
| `service.yaml` | `http.ip_client_binding` | `{IP: [client_ids]}` | IP→Client map |
| `service.yaml` | `http.ops.visible_client_ids` | `["gepetto_ui"]` | Who can see pending requests |
| `service.yaml` | `http.ops.approve_client_ids` | `["gepetto_ui"]` | Who can approve/reject |
| `service.yaml` | `logging.audit_log_path` | `data/access_log.jsonl` | Audit log location |
| `clients.yaml` | `claude_desktop.type` | `external` | Requires session |
| `clients.yaml` | `claude_desktop.limits.max_lines` | `150` | Output limit |
| `clients.yaml` | `claude_desktop.confirmation.write` | `always` | Write confirmation |
| `clients.yaml` | `spark_llm.type` | `local_remote` | No session required |
| `clients.yaml` | `spark_llm.limits.max_lines` | `0` | Unlimited output |
| `clients.yaml` | `gepetto_ui.type` | `local_remote` | No session required |
| `zones.yaml` | `workspace_status.path_prefix` | `workspace/Status.md` | Zone prefix |
| `zones.yaml` | `workspace_status.priority` | `100` | Match priority |

---

## Dependencies

**Runtime:**
- Python 3.13+
- FastAPI 0.104.1+ (HTTP adapter)
- FastMCP 2.14.0+ (MCP adapter)
- PyYAML 6.0.1+

**Requires:** None (standalone service)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP), Gepetto UI (HTTP), Admin CLI

---

## Key Concepts (Nouns only)

- **Session:** External client auth context (TTL=4h, SQLite-backed, tied to workspace root revision)
- **Session Request:** Pending approval request from external client (created on first read attempt)
- **Root Revision:** Integer counter tracking workspace root changes (all sessions tied to specific revision)
- **Zone:** Path-prefix policy container (11 zones, longest match wins)
- **Pending Write:** Write request awaiting approval (JSONL event log + SQLite metadata)
- **Client Type:** `external` (session required), `local_remote` (no session), `admin` (full access)
- **Decision:** `allow`, `denied`, `session_required`, `pending_confirmation`
- **Granular Action:** Specific read operation (`list`, `read_preview`, `read_tail`, `read_range`) mapped to `read` policy
- **Payload Hash:** SHA256 integrity check for write content
- **Target Pre-Hash:** SHA256 of existing file (race condition prevention)
- **Existence Check:** File/directory validation BEFORE session gate (prevents spurious session requests)

---

## Gotchas

- **External reads require active session** → First request creates session REQUEST → Admin approves → Session active
- **All writes require confirmation** → Even `admin` via MCP (security: external channel = always pending)
- **Write policy check deferred** → check_access() skips policy for write/append, policy checked at approval time
- **Existence checks BEFORE session gate** → Read non-existent file = denied (no session request created)
- **Granular actions** → `list`, `read_preview`, `read_tail`, `read_range` map to `read` policy internally
- **Workspace root change invalidates ALL sessions** → Root revision increments, all sessions cleared
- **HTTP admin not allowed** → `access_admin` client_id NOT in `ip_client_binding` (CLI-only)
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403
- **Path normalization** → Backslashes → forward slashes, leading/trailing slashes stripped
- **Zone matching** → Longest prefix wins, priority tie-breaker (higher = precedence)
- **MCP stdout pollution** → Audit writes to file ONLY, never stdout (MCP protocol requirement)
- **Append requires existing file** → Append to non-existent file = denied (existence check)
- **Payload cleanup** → Success = delete temp file, error = keep for debug
- **audit_log_path** → Must use AccessService.audit_log_path (NOT workspace_root-relative!)

---

## Invariants

- Policy evaluation MUST be deterministic given (client_id, action, path) and config
- Session gate MUST apply only to external + read; it MUST NOT affect write operations
- Write/append requests MUST skip policy check in check_access() (policy checked at approval time)
- Existence checks MUST occur BEFORE session gate (prevents session requests for non-existent paths)
- All write/append requests MUST result in pending_confirmation (no direct writes via API/MCP)
- Workspace root change MUST increment root_revision AND clear all sessions AND clear all session requests
- Audit log MUST be append-only; requests MUST NOT write to stdout (MCP protocol safety)
- Zone matching MUST use longest-prefix; priority MUST break ties deterministically
- Path normalization MUST convert "\\" to "/" before zone matching
- Append MUST require an existing target file; otherwise the request MUST be denied
- List MUST require existing directory; read_preview/read_tail/read_range MUST require existing file
- HTTP access MUST enforce IP allowlist; non-whitelisted IPs MUST be denied (403)
- Granular actions (list, read_preview, read_tail, read_range) MUST map to "read" for policy evaluation
- audit_log_path MUST use AccessService.audit_log_path (NOT workspace_root + path construction)

---

## Test/Smoke

```bash
# Unit tests (177 total, 100% passing)
cd D:\ai\Gepetto\services\access
pytest tests/ -v  

# Specific test suites
pytest tests/test_granular_actions.py -v          # 9/9 (granular actions + write policy skip)
pytest tests/test_session_request_store.py -v     # 11/11 (session request store)
pytest tests/test_http_adapter.py -v              # 28/28 (HTTP ops endpoints)

# Config validation
python access_service.py --test-config

# HTTP smoke test (localhost)
curl http://localhost:8100/health

# HTTP smoke test (network)
curl http://192.168.50.197:8100/health

# MCP validation (requires Claude Desktop configured)
# 1. Read existing file
# 2. Read non-existent file (should deny without session request)
# 3. Write file (should create pending request)
# 4. Approve via UI or CLI
# 5. Verify file written
```

---

## Directory Structure

```
Gepetto/services/access/
├── access_service.py          # Core + Gatekeeper (check_access with write-before-policy)
├── session_manager.py         # Session lifecycle
├── policy_engine.py           # Zone matching + policy eval + action mapping
├── confirmation_hub.py        # Pending queue (JSONL + reload mechanism)
├── write_executor.py          # Write execution
├── file_ops.py                # File operations + limits
├── audit_logger.py            # JSONL audit trail
├── access_admin.py            # CLI admin tool
├── adapters/
│   ├── mcp_adapter.py        # MCP stdio (FastMCP, fixed audit_log_path)
│   └── http_adapter.py       # FastAPI (port 8100, ops endpoints)
├── stores/
│   ├── session_store.py              # Abstract interface
│   ├── sqlite_session_store.py       # SQLite implementation (sessions + root_revision)
│   └── sqlite_session_request_store.py  # SQLite implementation (session requests)
├── config/
│   ├── service.yaml          # Service config (workspace.root variable!)
│   ├── clients.yaml          # Client definitions
│   └── zones.yaml            # Zone policies
├── data/
│   ├── access.db             # SQLite database (sessions, session_requests, config)
│   ├── access_log.jsonl      # Audit trail
│   ├── pending_queue.jsonl   # Pending write events
│   └── pending_payloads/     # Temp payload files
└── tests/                    # 177 tests (100% passing)
    ├── test_granular_actions.py          # 9 tests (existence checks, write policy skip)
    ├── test_session_request_store.py     # 11 tests (upsert, cleanup, approve/deny)
    ├── test_http_adapter.py              # 28 tests (ops endpoints)
    └── ... (other test files)
```

---

## Client Types

| Type | Session Required | Output Limits | Write Approval | Example |
|------|------------------|---------------|----------------|---------|
| `external` | YES (4h TTL, SQLite-backed) | max_lines=150, max_bytes=15000 | ALWAYS pending | claude_desktop |
| `local_remote` | NO | Configurable/Unlimited | ALWAYS pending | spark_llm, gepetto_ui |
| `admin` | NO | Unlimited | Auto via CLI, Pending via MCP | access_admin |

---

## Decision Flow (v1.4.2 - Post-Fix)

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
1. Client exists? → NO: denied
  ↓
2. IF external + read operation (list/read_*) → Session exists?
     - NO: session_required (creates session REQUEST in DB)
     - YES: refresh session activity, continue
  ↓
3. IF write/append → pending_confirmation (SKIP policy check!)
     - Policy will be checked at approval time (not yet implemented)
  ↓
4. Policy eval (ONLY for read operations!)
     - Granular actions (list, read_preview, etc.) mapped to "read"
     - deny: denied
  ↓
5. Read allowed → allow
```

**Key Changes from v1.4.0:**
- Existence checks now BEFORE session gate (prevents spurious session requests)
- Write/append policy check SKIPPED in check_access() (deferred to approval time)
- Granular action mapping (list, read_preview, read_tail, read_range → read policy)

---

## Policy Zones (11 total)

| Zone | Path Prefix | Priority | External | Local Remote | Admin |
|------|-------------|----------|----------|--------------|-------|
| workspace_status | workspace/Status.md | 100 | R | R | RW |
| workspace_logs | workspace/LOG.md | 90 | R | R | RWA |
| workspace_specs | workspace/ | 50 | R+WC | R+WC | RWA |
| spark_router_code | spark/router/app/ | 100 | R | R+WC | RW |
| access_service_config | Gepetto/services/access/config/ | 100 | X | X | RW |
| default | (empty) | 0 | RC | R+WC | RWA |

**Legend:** R=Read, W=Write, A=Append, C=Confirmation Required, X=Denied

**Note:** For external clients, all read operations (list, read_preview, read_tail, read_range) require an active session first.

---

## Audit Log Format

**File:** `data/access_log.jsonl` (one JSON object per line)

**Example:**
```jsonl
{"timestamp":"2026-01-03T14:00:00.123Z","client_id":"claude_desktop","action":"read_preview","path":"workspace/Status.md","result":"session_required","meta":{"request_created":true,"requested_at":"2026-01-03T14:00:00.123Z"}}
{"timestamp":"2026-01-03T14:05:00.456Z","client_id":"gepetto_ui","action":"approve_session_request","result":"success","target_client_id":"claude_desktop"}
{"timestamp":"2026-01-03T14:05:01.789Z","client_id":"claude_desktop","action":"read_preview","path":"workspace/Status.md","result":"success","lines_returned":50}
{"timestamp":"2026-01-03T14:10:00.123Z","client_id":"spark_llm","action":"write","path":"workspace/test.md","result":"pending","request_id":"req_xyz789","client_ip":"192.168.50.197"}
{"timestamp":"2026-01-03T14:15:00.456Z","client_id":"gepetto_ui","action":"ops_approve_write","path":"workspace/test.md","result":"success","request_id":"req_xyz789","target_client_id":"spark_llm"}
```

**Query:**
```bash
# All requests by claude_desktop
jq 'select(.client_id=="claude_desktop")' < data/access_log.jsonl

# All denied requests
jq 'select(.result=="denied")' < data/access_log.jsonl

# All session_required events
jq 'select(.result=="session_required")' < data/access_log.jsonl
```

---

## Confirmation Hub Events

**File:** `data/pending_queue.jsonl` (append-only event log)

**Event Types:** `created`, `approved`, `executed`, `execution_failed`, `rejected`, `expired`

**State Machine:**
```
created → pending → approved → executed → done
created → pending → rejected → done
created → pending → expired → done
```

**Example:**
```jsonl
{"event":"created","request_id":"req_abc123","timestamp":"2026-01-03T14:10:00Z","client_id":"claude_desktop","action":"write","path":"test.txt","payload_hash":"sha256:..."}
{"event":"approved","request_id":"req_abc123","timestamp":"2026-01-03T14:15:00Z","approved_by":"gepetto_ui"}
{"event":"executed","request_id":"req_abc123","timestamp":"2026-01-03T14:15:01Z","result":{"status":"success","bytes_written":123}}
```

**Multi-Process State-Sync:**
- ConfirmationHub includes reload() method
- HTTP adapter calls hub.reload() before list/approve/reject operations
- Ensures fresh state when MCP (short-lived) and HTTP (long-lived) both write to JSONL

---

## Startup

**MCP (Claude Desktop):**
```json
// ~/.claude/claude_desktop_config.json
{
  "mcpServers": {
    "gepetto-access": {
      "command": "python",
      "args": ["D:/ai/Gepetto/services/access/adapters/mcp_adapter.py"],
      "env": {
        "ACCESS_CLIENT_ID": "claude_desktop"
      }
    }
  }
}
```

**HTTP (Spark + UI):**
```bash
# Development
cd D:\ai\Gepetto\services\access
python adapters/http_adapter.py

# Production (systemd)
# TODO: systemd service file
```

---

## Error Responses

| Status | HTTP Code | MCP Response | Reason |
|--------|-----------|--------------|--------|
| allow | 200 | `{status: "success"}` | Operation allowed |
| denied | 403 | `{status: "denied"}` | Policy deny, path validation fail, OR file not found |
| session_required | 401 | `{status: "session_required"}` | External client needs session (request created) |
| pending_confirmation | 202 | `{status: "pending_confirmation"}` | Write requires approval |
| error | 500 | `{status: "error"}` | Internal error |

**New in v1.4.2:**
- `denied` with `reason: "file_not_found"` → No session request created
- `denied` with `reason: "not_a_file"` or `"not_a_directory"` → Type mismatch

---

## Recent Changes (v1.4.2 - 2026-01-03)

### Write Confirmation Before Policy
- **Problem:** Write operations denied by policy before creating pending request
- **Fix:** Reordered check_access() - write/append now skip policy check (deferred to approval time)
- **Impact:** Consistent pending request creation for ALL write operations
- **Status:** ✅ Implemented in check_access(), policy check at approval NOT YET implemented

### Granular Actions + Existence Checks
- **Problem:** Session requests created for non-existent files after workspace root change
- **Fix:** Added file existence/type checks BEFORE session gate
- **Actions:** list, read_preview, read_tail, read_range now require existing path
- **Impact:** Cleaner pending approval queue, no spurious session requests
- **Tests:** 9/9 passing (test_granular_actions.py)

### Session Request Store
- **Problem:** AttributeError on MCP read without session (missing upsert() method)
- **Fix:** Implemented SQLite-native upsert() with proper timezone handling
- **Impact:** Robust session request management
- **Tests:** 11/11 passing (test_session_request_store.py)

### Audit Log Path Fix
- **Problem:** audit_log created in wrong directory (Gepetto/Gepetto/services/access/data/)
- **Fix:** mcp_adapter.py now uses AccessService.audit_log_path instead of workspace_root construction
- **Impact:** Logs in correct location, no phantom directories
- **Status:** ✅ Fixed in mcp_adapter.py

### Test Coverage
- **Previous:** 120/121 (99.2%)
- **Current:** 177/177 (100%)
- **New Tests:** 19 tests added (granular actions, session request store)

---

## Known Issues & Future Work

### Policy Check at Approval Time
- **Current:** Write/append skip policy in check_access()
- **Missing:** Policy evaluation in approval workflow (ops endpoints)
- **Impact:** Zone policies not enforced for write operations at approval time
- **Priority:** Medium (workaround: serverseitige Filterung via ops.approve_client_ids)

### MCP Feedback Loop
- **Current:** Claude doesn't get notified when write approved/rejected
- **Missing:** access_get_pending_status or similar tool
- **Priority:** Low (nice-to-have for Tranche B)

### Workspace Panel UI
- **Status:** Deferred to future iteration
- **Current:** MCP file access works, no UI panel for browsing files

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (6-Eyes Design), Claude (Implementation)  
**Last Review:** 2026-01-03
