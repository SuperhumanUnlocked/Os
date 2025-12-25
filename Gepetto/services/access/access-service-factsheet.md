# Access Service - Fact Sheet

**Component:** Gepetto.Services.Access  
**Fact Sheet Version:** v1.1.0  
**Describes Code Version:** v1.4.0  
**Last Updated:** 2025-12-13  
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop)
| Tool | Args | Returns | Auth |
|------|------|---------|------|
| `access_list` | `path` | `{files: [...], directories: [...]}` | Session |
| `access_read_preview` | `path, lines=80` | `{content, lines_returned, truncated}` | Session |
| `access_read_tail` | `path, lines=80` | `{content, lines_returned, truncated}` | Session |
| `access_read_range` | `path, start, end` | `{content, lines_returned, truncated}` | Session |
| `access_write` | `path, content` | `{request_id, status: "pending_confirmation"}` | Session |
| `access_append` | `path, content` | `{request_id, status: "pending_confirmation"}` | Session |

### HTTP Endpoints (Spark LLMs)
| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/fs/list` | POST | `{client_id, path}` | `{files, directories}` | IP+ClientID |
| `/fs/read_preview` | POST | `{client_id, path, lines}` | `{content, truncated}` | IP+ClientID |
| `/fs/read_tail` | POST | `{client_id, path, lines}` | `{content, truncated}` | IP+ClientID |
| `/fs/read_range` | POST | `{client_id, path, start, end}` | `{content}` | IP+ClientID |
| `/fs/write` | POST | `{client_id, path, content}` | `{request_id}` | IP+ClientID |
| `/fs/append` | POST | `{client_id, path, content}` | `{request_id}` | IP+ClientID |
| `/health` | GET | - | `{status, version}` | None |

### Admin CLI
```bash
python access_admin.py list                    # List pending requests
python access_admin.py show <request_id>       # Show request details
python access_admin.py approve <request_id>    # Execute write/append
python access_admin.py reject <request_id>     # Reject request
python access_admin.py sessions                # List active sessions
python access_admin.py cleanup                 # Cleanup expired
```

### Quick Examples

**MCP (auto-configured in Claude Desktop):**
```python
# Read file
access_read_preview(path="workspace/Status.md", lines=50)

# Write file (always pending)
access_write(path="workspace/test.md", content="# Test")
# Returns: {request_id: "req_abc123", status: "pending_confirmation"}
```

**HTTP (Spark LLM):**
```bash
# Read
curl -X POST http://localhost:8100/fs/read_preview \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path":"workspace/Status.md","lines":50}'

# Write (always pending)
curl -X POST http://localhost:8100/fs/write \
  -H "X-Access-Client-Id: spark_llm" \
  -d '{"path":"workspace/test.md","content":"# Test"}'
# Returns: {request_id: "req_abc123"}
```

**Admin (approve write):**
```bash
python access_admin.py approve req_abc123
```

---

## State

**DB:** None (in-memory sessions)  
**Sessions:** In-memory store, TTL=4h  
**Pending Writes:** `data/pending_queue.jsonl` (JSONL, append-only)  
**Pending Payloads:** `data/pending_payloads/req_*.txt` (temp files)  
**Audit Log:** `data/access_log.jsonl` (JSONL, append-only)  
**Config:** `config/*.yaml` (service, clients, zones)

---

## Config

| File | Key | Value | Purpose |
|------|-----|-------|---------|
| `service.yaml` | `workspace.root` | `D:\ai` | Workspace root |
| `service.yaml` | `sessions.timeout_minutes` | `240` | Session TTL (4h) |
| `service.yaml` | `confirmations.default_timeout_minutes` | `60` | Pending timeout |
| `service.yaml` | `http.port` | `8100` | HTTP API port |
| `service.yaml` | `http.allowed_ips` | `["127.0.0.1", "192.168.50.197"]` | IP whitelist |
| `service.yaml` | `http.ip_client_binding` | `{IP: [client_ids]}` | IP→Client map |
| `clients.yaml` | `claude_desktop.type` | `external` | Requires session |
| `clients.yaml` | `claude_desktop.limits.max_lines` | `150` | Output limit |
| `clients.yaml` | `spark_llm.type` | `local_remote` | No session |
| `clients.yaml` | `spark_llm.limits.max_lines` | `0` | Unlimited |
| `zones.yaml` | `workspace_status.path_prefix` | `workspace/Status.md` | Zone prefix |
| `zones.yaml` | `workspace_status.priority` | `100` | Match priority |

---

## Dependencies

**Requires:** None (standalone service)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP), Admin CLI

---

## Key Concepts (Nouns only)

- **Session:** External client auth context (TTL=4h, in-memory)
- **Zone:** Path-prefix policy container (11 zones, longest match)
- **Pending Write:** Write request awaiting approval (JSONL queue)
- **Client Type:** `external` (session required), `local_remote` (no session), `admin` (full access)
- **Decision:** `allow`, `denied`, `session_required`, `pending_confirmation`
- **Payload Hash:** SHA256 integrity check for write content
- **Target Pre-Hash:** SHA256 of existing file (race condition prevention)

---

## Gotchas

- **External reads require active session** → First request returns `session_required` with session_id
- **All writes require confirmation** → Even `admin` via MCP (security: external channel = always pending)
- **HTTP admin not allowed** → `access_admin` client_id NOT in `ip_client_binding` (CLI-only)
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403
- **Path normalization** → Backslashes → forward slashes, leading/trailing slashes stripped
- **Zone matching** → Longest prefix wins, priority tie-breaker (higher = precedence)
- **MCP stdout pollution** → Audit writes to file ONLY, never stdout (MCP protocol requirement)
- **Append requires existing file** → Append to non-existent file = denied
- **Payload cleanup** → Success = delete temp file, error = keep for debug

---

## Invariants

- Policy evaluation MUST be deterministic given (client_id, action, path) and config
- Session gate MUST apply only to external + read; it MUST NOT affect policy evaluation
- All write/append requests MUST result in pending_confirmation (no direct writes via API/MCP)
- Audit log MUST be append-only; requests MUST NOT write to stdout (MCP protocol safety)
- Zone matching MUST use longest-prefix; priority MUST break ties deterministically
- Path normalization MUST convert "\\" to "/" before zone matching
- Append MUST require an existing target file; otherwise the request MUST be denied
- HTTP access MUST enforce IP allowlist; non-whitelisted IPs MUST be denied (403)

---

## Test/Smoke

```bash
# Unit tests
cd D:\ai\Gepetto\services\access
pytest tests/ -v  # 120/121 passing (1 skipped - symlink admin)

# Config validation
python access_service.py --test-config

# HTTP smoke test (localhost)
curl http://localhost:8100/health

# HTTP smoke test (network)
curl http://192.168.50.197:8100/health
```

---

## Directory Structure

```
Gepetto/services/access/
├── access_service.py          # Core + Gatekeeper (check_access)
├── session_manager.py         # Session lifecycle
├── policy_engine.py           # Zone matching + policy eval
├── confirmation_hub.py        # Pending queue (JSONL)
├── write_executor.py          # Write execution
├── file_ops.py                # File operations + limits
├── audit_logger.py            # JSONL audit trail
├── access_admin.py            # CLI admin tool
├── adapters/
│   ├── mcp_adapter.py        # MCP stdio (FastMCP)
│   └── http_adapter.py       # FastAPI (port 8100)
├── stores/
│   ├── session_store.py      # Abstract interface
│   └── in_memory_store.py    # In-memory implementation
├── config/
│   ├── service.yaml          # Service config
│   ├── clients.yaml          # Client definitions
│   └── zones.yaml            # Zone policies
├── data/
│   ├── access_log.jsonl      # Audit trail
│   ├── pending_queue.jsonl   # Pending writes
│   └── pending_payloads/     # Temp payload files
└── tests/                    # 120 tests
```

---

## Client Types

| Type | Session Required | Output Limits | Write Approval | Example |
|------|------------------|---------------|----------------|---------|
| `external` | YES (4h TTL) | max_lines=150, max_bytes=15000 | ALWAYS pending | claude_desktop |
| `local_remote` | NO | Unlimited | ALWAYS pending | spark_llm |
| `admin` | NO | Unlimited | Auto via CLI, Pending via MCP | access_admin |

---

## Decision Flow

```
Request → check_access(client_id, action, path)
  ↓
1. Client exists? → NO: denied
  ↓
2. IF external + read → Session exists? → NO: session_required
  ↓
3. Policy eval (zone + client) → deny: denied
  ↓
4. IF write/append → pending_confirmation (ALWAYS)
  ↓
5. Read allowed → allow
```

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

---

## Audit Log Format

**File:** `data/access_log.jsonl` (one JSON object per line)

**Example:**
```jsonl
{"timestamp":"2025-12-13T14:00:00.123Z","client_id":"claude_desktop","action":"read","path":"workspace/Status.md","result":"session_required","session_id":"sess_abc123"}
{"timestamp":"2025-12-13T14:05:00.456Z","client_id":"access_admin","action":"approve_session","result":"success","session_id":"sess_abc123"}
{"timestamp":"2025-12-13T14:05:01.789Z","client_id":"claude_desktop","action":"read","path":"workspace/Status.md","result":"success"}
{"timestamp":"2025-12-13T14:10:00.123Z","client_id":"spark_llm","action":"write","path":"workspace/test.md","result":"pending","request_id":"req_xyz789","client_ip":"192.168.50.197"}
```

**Query:**
```bash
# All requests by claude_desktop
jq 'select(.client_id=="claude_desktop")' < data/access_log.jsonl

# All denied requests
jq 'select(.result=="denied")' < data/access_log.jsonl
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
{"event":"created","request_id":"req_abc123","timestamp":"...","client_id":"spark_llm","action":"write","path":"workspace/test.md","payload_hash":"sha256:..."}
{"event":"approved","request_id":"req_abc123","timestamp":"...","approved_by":"admin"}
{"event":"executed","request_id":"req_abc123","timestamp":"...","result":{"status":"success","bytes_written":123}}
```

---

## Startup

**MCP (Claude Desktop):**
```json
// .config/claude/config.json
{
  "mcpServers": {
    "access": {
      "command": "python",
      "args": ["D:/ai/Gepetto/services/access/adapters/mcp_adapter.py"],
      "env": {
        "ACCESS_CLIENT_ID": "claude_desktop"
      }
    }
  }
}
```

**HTTP (Spark):**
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
| denied | 403 | `{status: "denied"}` | Policy deny or path validation fail |
| session_required | 401 | `{status: "session_required"}` | External client needs session |
| pending_confirmation | 202 | `{status: "pending_confirmation"}` | Write requires approval |
| error | 500 | `{status: "error"}` | Internal error |
