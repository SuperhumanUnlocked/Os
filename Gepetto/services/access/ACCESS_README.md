# Gepetto Access Service - Documentation

**Version:** 1.0.0 (ACCESS-1)  
**Status:** Core Infrastructure Complete  
**Phase:** 2.4 - Filesystem Governance Layer

---

## Overview

The Access Service is the central filesystem governance layer for Gepetto OS. It controls all file system access to the workspace directory through policy-based access control, client-type differentiation, and confirmation flows.

**Key Features:**
- **Variable Workspace Root**: Configurable workspace path (UI-ready for Phase 2.6)
- **Client Types**: `external` (Cloud LLMs), `local_remote` (Spark LLMs), `admin` (Tools)
- **Session-Based Read Confirmation**: External clients require approved session for reads
- **Write Confirmation**: All writes require manual confirmation (until Gepetto can QA)
- **Zone-Based Policies**: Path-prefix matching with priority resolution
- **Audit Logging**: JSONL audit log for all operations

---

## Architecture

```
┌────────────────────────────────────┐
│      Access Service Core           │
│                                    │
│  ┌──────────────────────────────┐ │
│  │   Request Dispatch           │ │
│  └──────────┬───────────────────┘ │
│             │                      │
│             ▼                      │
│  ┌──────────────────────────────┐ │
│  │   Session Gate               │ │
│  │   (External clients only)    │ │
│  └──────────┬───────────────────┘ │
│             │                      │
│             ▼                      │
│  ┌──────────────────────────────┐ │
│  │   Policy Engine              │ │
│  │   (Zone + Client policies)   │ │
│  └──────────┬───────────────────┘ │
│             │                      │
│             ▼                      │
│      allow / deny / confirm        │
└────────────────────────────────────┘
```

**Flow:**
1. Request arrives (client_id, action, path)
2. Resolve client → client_type
3. IF external + read: Session-Gate (return session_required if no session)
4. Policy evaluation (zone matching + policy combination)
5. Return decision: allow, deny, require_confirmation, session_required
6. Log to audit log

---

## Directory Structure

```
Gepetto/services/access/
├── access_service.py          # Main service orchestrator
├── session_manager.py         # Session lifecycle management
├── policy_engine.py           # Zone matching + policy evaluation
├── stores/
│   ├── session_store.py      # Abstract interface
│   └── in_memory_store.py    # In-memory implementation
├── config/
│   ├── service.yaml          # Service configuration
│   ├── clients.yaml          # Client definitions
│   └── zones.yaml            # Zone definitions
├── data/
│   └── access_log.jsonl      # Audit log (auto-created)
├── tests/
│   ├── test_session_manager.py   # 13 tests
│   ├── test_policy_engine.py     # 15 tests
│   └── test_access_gate.py       # 13 tests
└── ACCESS_README.md           # This file
```

---

## Configuration

### 1. service.yaml - Service Settings

```yaml
workspace:
  root: "D:\\ai"              # Current workspace path (configurable)
  allowed_roots:              # Whitelist for UI selection (Phase 2.6)
    - "D:\\ai"
    - "D:\\ai\\Gepetto"
    - "D:\\ai\\spark"

sessions:
  timeout_minutes: 240        # 4 hours session timeout
  cleanup_interval_minutes: 60

confirmations:
  default_timeout_minutes: 60 # Pending request timeout

http:
  enabled: false              # ACCESS-4
  host: "0.0.0.0"
  port: 8100
  allowed_ips: ["127.0.0.1", "192.168.1.100"]

mcp:
  enabled: false              # ACCESS-2

logging:
  audit_log_path: "data/access_log.jsonl"
  level: "INFO"
```

### 2. clients.yaml - Client Definitions

**Client Types:**
- **external**: Cloud LLMs (Claude, ChatGPT) - require sessions, strict limits
- **local_remote**: Spark LLMs - no sessions, no limits
- **admin**: Admin tools - full access

**Example Client:**
```yaml
claude_desktop:
  type: external
  description: "Claude via MCP (Anthropic)"
  limits:
    max_lines: 150          # Primary limit
    max_bytes: 15000        # Hard ceiling
    allow_full_file: false
  confirmation:
    read: auto              # After session approved
    write: always           # Always require confirmation
    append: always
```

**Confirmation Values:**
- `auto` - Execute immediately
- `always` - Always require confirmation
- `require` - Require confirmation based on zone policy
- `never` - Deny (not used in v1)

### 3. zones.yaml - Zone Definitions

**Zone Structure:**
```yaml
- name: workspace_status
  path_prefix: "workspace/Status.md"   # Relative to workspace_root
  priority: 100                        # Higher = precedence
  fallback_on_service_down: deny
  policies:
    external:
      read: allow
      write: deny
      append: deny
    local_remote:
      read: allow
      write: deny
      append: deny
    admin:
      read: allow
      write: allow
      append: allow
```

**Key Zones (11 total):**
- `workspace_status` - Status.md (read-only for non-admin)
- `workspace_logs` - LOG.md (append-only)
- `workspace_specs` - Specs (read + confirm write)
- `spark_router_code` - Production code (protected)
- `access_service_config` - Config files (admin-only)
- `default` - Catch-all for unknown paths

**Matching Logic:**
- Longest prefix match wins
- Priority tie-breaker (higher priority wins)
- Paths normalized (backslashes → forward slashes)

---

## Session Flow

### External Clients (Claude, ChatGPT)

**First Read Request:**
```
Client → access_read("workspace/Status.md")

AccessService checks:
1. client_type = "external" (from clients.yaml)
2. action = "read"
3. Session exists? NO

Response: {
  "status": "session_required",
  "session_id": "sess_abc123",
  "message": "Read session required. Awaiting admin approval.",
  "client_id": "claude_desktop"
}
```

**After Admin Approval (ACCESS-3):**
```
Admin → python access_admin.py approve sess_abc123
(Will be implemented in ACCESS-3)

Session becomes active for 4 hours.
```

**Subsequent Reads:**
```
Client → access_read("workspace/Status.md")

AccessService checks:
1. Session exists? YES (sess_abc123)
2. Session active? YES
3. Refresh activity timestamp
4. Evaluate policy

Response: {
  "status": "allow",
  "content": "# Gepetto OS – Status Overview...",
  "path": "workspace/Status.md"
}
```

### Local Clients (Spark LLMs)

**Read Request (No Session Needed):**
```
Client → POST /fs/read
{
  "client_id": "spark_llm",
  "path": "workspace/Status.md",
  "mode": "full"
}

AccessService checks:
1. client_type = "local_remote"
2. requires_session? NO
3. Evaluate policy directly

Response: {
  "status": "allow",
  "content": "...",  # Full file, no limits
  "metadata": {"lines_returned": 156, "truncated": false}
}
```

**Write Request (Confirmation Required):**
```
Client → POST /fs/write
{
  "client_id": "spark_llm",
  "path": "workspace/test.md",
  "content": "# Test"
}

Response: {
  "status": "require_confirmation",
  "request_id": "req_xyz789",
  "message": "Write requires confirmation",
  "expires_at": "2025-12-12T15:30:00Z"
}
```

---

## Testing

### Test Configuration Loading

```powershell
cd D:\ai\Gepetto\services\access
python access_service.py --test-config
```

**Expected Output:**
```
=== Access Service Config Test ===

✅ Service Config Loaded
   Workspace Root: D:\ai
   Session Timeout: 240 minutes

✅ Clients Loaded: 5 clients
   - claude_desktop: external
   - chatgpt_desktop: external
   - spark_llm: local_remote
   - gepetto_router: local_remote
   - access_admin: admin

✅ Zones Loaded: 11 zones
   - workspace_status: workspace/Status.md
   - workspace_logs: workspace/LOG.md
   - workspace_specs: workspace/
   - spark_router_code: spark/router/app/
   - default: (default)

✅ Policy Engine Initialized
   Zone Count: 11

✅ Session Manager Initialized
   Store Type: InMemorySessionStore

=== All Config Tests Passed ===
```

### Run Unit Tests

```powershell
cd D:\ai\Gepetto\services\access
pytest tests/ -v
```

**Expected Output:**
```
tests/test_session_manager.py::test_requires_session_external PASSED
tests/test_session_manager.py::test_create_session PASSED
tests/test_session_manager.py::test_check_session_active PASSED
... (13 tests in session_manager)

tests/test_policy_engine.py::test_zone_matching_exact PASSED
tests/test_policy_engine.py::test_external_read_allow PASSED
... (15 tests in policy_engine)

tests/test_access_gate.py::test_external_read_without_session_requires_session PASSED
tests/test_access_gate.py::test_external_read_with_session_allowed PASSED
... (13 tests in access_gate)

======================== 41 passed in 2.34s ========================
```

### Run Specific Test Suite

```powershell
pytest tests/test_session_manager.py -v     # Session tests only
pytest tests/test_policy_engine.py -v       # Policy tests only
pytest tests/test_access_gate.py -v         # Integration tests only
```

### Test with Coverage

```powershell
pytest tests/ --cov=. --cov-report=term-missing
```

---

## API Reference (Internal)

### AccessService.handle_request()

```python
from access_service import AccessService

service = AccessService()

decision, metadata = service.handle_request(
    client_id="claude_desktop",
    action="read",              # "read", "write", "append"
    path="workspace/Status.md"  # Relative to workspace_root
)
```

**Return Values:**

**1. Allow:**
```python
("allow", {
    "path": "workspace/Status.md",
    "action": "read"
})
```

**2. Deny:**
```python
("deny", {
    "reason": "External clients cannot write to spark/router/app/",
    "path": "spark/router/app/main.py",
    "action": "write"
})
```

**3. Require Confirmation:**
```python
("require_confirmation", {
    "message": "Write operation requires confirmation",
    "path": "workspace/LOG.md",
    "action": "write"
})
```

**4. Session Required:**
```python
("session_required", {
    "session_id": "sess_abc123",
    "message": "Read session required. Awaiting admin approval.",
    "client_id": "claude_desktop"
})
```

---

## Implementation Status

### ✅ ACCESS-1 Complete (v1.0.0)

**Deliverables:**
- [x] Core service infrastructure (`access_service.py`)
- [x] Session manager with in-memory store
- [x] Policy engine with zone matching
- [x] Configuration system (3 YAML files)
- [x] 41 unit/integration tests (100% passing)
- [x] Audit logging (JSONL format)
- [x] Documentation (this file)

**Definition of Done:**
- [x] Service starts without errors
- [x] `workspace_root` loads correctly from config
- [x] Policy engine: 15+ test cases passing
- [x] Session manager: 13+ test cases passing
- [x] Integration tests: 13+ test cases passing
- [x] V1.4 headers in all modules
- [x] README documentation complete

### ⏳ Future Work Packages

**ACCESS-2: MCP Adapter** (Phase 2.4)
- MCP Server for Claude/ChatGPT (localhost stdio)
- Tools: `access_list`, `access_read_preview`, `access_read_tail`, `access_read_range`
- Session flow integration

**ACCESS-3: Confirmation Hub** (Phase 2.4)
- Pending queue management (`pending_queue.jsonl`)
- Admin CLI (`access_admin.py`): list, show, approve, reject, sessions
- Write tools: `access_write`, `access_append`
- Timeout handling

**ACCESS-4: HTTP Adapter** (Phase 2.4)
- FastAPI REST endpoints for Spark LLMs
- IP whitelist enforcement
- Endpoints: `/fs/read`, `/fs/write`, `/fs/append`, `/fs/list`, `/health`
- Config endpoints: `/config/workspace` (GET/PUT) for UI

---

## Key Design Decisions

### 1. In-Memory Sessions (ACCESS-1)

**Decision:** Use in-memory session storage for ACCESS-1.

**Rationale:**
- Simple, no file I/O complexity
- Sufficient for single-instance deployment
- Clear interface (`SessionStore`) allows future replacement

**Trade-off:**
- Sessions lost on service restart (acceptable for v1)
- Not suitable for multi-instance deployments (not needed yet)

**Note:** *Persistent session storage is intentionally out of scope for Phase 2.4 and will be addressed as a dedicated subsystem in a later phase.*

### 2. Session-Gate Before Policy

**Decision:** External clients must have active session BEFORE policy evaluation.

**Flow:**
```
Request → Resolve Client Type → IF external+read: Session-Gate → Policy Engine
```

**Rationale:**
- Prevents unnoticed read access by external LLMs
- Clear separation of concerns (session vs policy logic)
- Policy engine remains deterministic (no session state)
- MCP and HTTP adapters use same core logic

### 3. Zone-Based Policies (Not File-Level)

**Decision:** Use path-prefix zones instead of per-file permissions.

**Rationale:**
- Scales better (11 zones vs thousands of files)
- Easier to reason about and maintain
- Matches typical access patterns
- Sufficient granularity for governance

**Example:** `workspace/` zone covers all specs, not individual files.

### 4. Hybrid Limits (Lines + Bytes)

**Decision:** Use `max_lines` as primary limit, `max_bytes` as hard ceiling.

**Rationale:**
- Lines more intuitive for text-heavy files
- Bytes prevent context explosion on minified/dense files
- Both checked, most restrictive wins

**Only for External Clients:** Local clients have no limits (trusted).

---

## Troubleshooting

### Config Not Loading

**Symptom:** `FileNotFoundError` or `yaml.scanner.ScannerError`

**Check:**
```powershell
# Verify config files exist
ls D:\ai\Gepetto\services\access\config\

# Expected:
# service.yaml
# clients.yaml
# zones.yaml

# Test config loading
python access_service.py --test-config
```

**Common Issues:**
- YAML syntax error (indentation, colons)
- File encoding (must be UTF-8)
- Path separators (use `\\` in YAML for Windows paths)

### Tests Failing

**Symptom:** Import errors or test failures

**Diagnose:**
```powershell
# Single test with verbose output
pytest tests/test_session_manager.py::test_create_session -v -s

# Check pytest installation
pip list | Select-String pytest
```

**Common Issues:**
- Missing `__init__.py` in `tests/` (not required for pytest, but good practice)
- Python path issues (tests use `sys.path.insert`)
- Config files missing or malformed

### Sessions Not Working

**Symptom:** External client gets "deny" instead of "session_required"

**Check:**
```python
# In Python REPL
from access_service import AccessService
service = AccessService()

# Check client type
client = service.clients_config['clients']['claude_desktop']
print(client['type'])  # Should be "external"

# Check session manager
print(service.session_manager.requires_session("external"))  # Should be True
```

**Common Issues:**
- Client type not "external" in `clients.yaml`
- Session timeout too short (check `service.yaml`)
- Session already expired (check timestamps)

### Path Matching Not Working

**Symptom:** Wrong zone matched or default zone always used

**Diagnose:**
```python
from policy_engine import PolicyEngine
import yaml

# Load configs
with open('config/zones.yaml') as f:
    zones = yaml.safe_load(f)['zones']
with open('config/clients.yaml') as f:
    clients = yaml.safe_load(f)['clients']

engine = PolicyEngine(zones, clients, "D:\\ai")

# Test zone matching
zone = engine.get_zone_for_path("workspace/Status.md")
print(zone['name'])  # Should be "workspace_status"

# Check decision
decision = engine.evaluate("claude_desktop", "read", "workspace/Status.md")
print(decision)  # Should be "allow"
```

**Common Issues:**
- Path separators (use forward slashes `/`)
- Leading/trailing slashes in path
- Zone prefix typo in `zones.yaml`
- Priority not set (defaults to 0)

---

## Future Improvements

See `workspace/WP-2.4-Access-Service.md` Section 8 for complete list.

**High Priority:**
- **FI-1**: Session Context (temporary auto-allow for active WPs to reduce confirmation spam)
- **FI-3**: TUI Confirmation (permanent TUI instead of CLI for better UX)
- **FI-9**: HTTP Admin Endpoints (for UI integration in Phase 2.6)

**Medium Priority:**
- **FI-2**: Rate Limits (reads/writes per minute per client)
- **FI-4**: Desktop Notifications (toast on pending requests)
- **FI-7**: Summary Mode (local LLMs summarize large files)

**Low Priority:**
- **FI-5**: DocType-Aware Writes (header-parsing for finer policies)
- **FI-6**: Token-based Auth (API keys for remote clients)
- **FI-8**: Log Rotation (automatic rotation after size/age)

---

## Audit Log Format

**File:** `data/access_log.jsonl` (JSONL format, one JSON object per line)

**Example Entries:**
```jsonl
{"timestamp": "2025-12-12T14:00:00.123Z", "client_id": "claude_desktop", "action": "read", "path": "workspace/Status.md", "result": "session_required", "metadata": "sess_abc123"}
{"timestamp": "2025-12-12T14:05:00.456Z", "client_id": "access_admin", "action": "approve_session", "result": "success", "metadata": "sess_abc123"}
{"timestamp": "2025-12-12T14:05:01.789Z", "client_id": "claude_desktop", "action": "read", "path": "workspace/Status.md", "result": "allow"}
{"timestamp": "2025-12-12T14:10:00.123Z", "client_id": "claude_desktop", "action": "write", "path": "workspace/test.md", "result": "require_confirmation", "metadata": "req_xyz789"}
```

**Query with jq:**
```powershell
# All requests by claude_desktop
Get-Content data/access_log.jsonl | jq 'select(.client_id=="claude_desktop")'

# All denied requests
Get-Content data/access_log.jsonl | jq 'select(.result=="deny")'

# Requests in last hour
Get-Content data/access_log.jsonl | jq 'select(.timestamp > "2025-12-12T13:00:00Z")'
```

---

## Development Notes

### Adding New Client

1. Add to `config/clients.yaml`:
```yaml
new_client:
  type: local_remote  # or external, admin
  description: "New client description"
  limits: { max_lines: 0, max_bytes: 0, allow_full_file: true }
  confirmation: { read: auto, write: require, append: auto }
```

2. No code changes needed (config-driven)
3. Restart service to reload config

### Adding New Zone

1. Add to `config/zones.yaml`:
```yaml
- name: new_zone
  path_prefix: "new/path/"
  priority: 50
  fallback_on_service_down: deny
  policies:
    external: { read: allow, write: deny, append: deny }
    local_remote: { read: allow, write: require_confirmation, append: auto }
    admin: { read: allow, write: allow, append: allow }
```

2. No code changes needed
3. Restart service to reload config

### Changing Workspace Root

**Option A: Edit config**
```yaml
# config/service.yaml
workspace:
  root: "D:\\newpath"
```

**Option B: HTTP API (Phase 2.6)**
```http
PUT /config/workspace
{"root": "D:\\newpath"}
```

Must be in `allowed_roots` list!

---

## Maintainer

**Owner:** Mirko Kubin  
**Component:** Gepetto.Services.Access  
**Version:** 1.0.0 (ACCESS-1)  
**Last Updated:** 2025-12-12  
**Spec:** workspace/WP-2.4-Access-Service.md (v0.5.0)  
**Phase:** 2.4 - Filesystem Governance Layer

---

## Related Documentation

- **Workspace README:** `workspace/readme.md` (General collaboration process)
- **Status:** `workspace/Status.md` (Project roadmap and milestones)
- **Spec:** `workspace/WP-2.4-Access-Service.md` (Detailed technical specification)
- **Header Standard:** `workspace/Header_Template.md` (V1.4 header requirements)
