# Access Service - Fact Sheet

**Component:** Gepetto.EC.FileService  
**Fact Sheet Version:** v4.0.2
**Describes Code Version:** `c5764141`
**Last Updated:** 2026-09-19
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready (full suite green, 1715 tests)

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop)

| Tool | Args | Returns | Mutating |
|------|------|---------|----------|
| `access_list` | `path` | `{files, directories, total_items, returned_items, reduction?}` | No |
| `access_read_preview` | `path, lines=80` | `{content, lines_returned, total_lines, reduction?}` | No |
| `access_read_tail` | `path, lines=80` | `{content, lines_returned, total_lines, reduction?}` | No |
| `access_read_range` | `path, start, end` | `{content, lines_returned, total_lines, reduction?}` | No |
| `access_tree` | `path=".", max_depth=3, exclude_patterns=[]` | `{tree, entry_count, reduction?}` | No |
| `access_search_content` | `query, path=".", file_pattern="*", max_results=20, context_lines=2` | `{matches, match_count, total_matches, total_matches_known, reduction?}` | No |
| `access_read_multi` | `paths[], lines=80` | `{results[] (each may carry reduction), total_success}` | No |
| `access_write` | `path, content` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_append` | `path, content` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_edit` | `path, edits[{old_text, new_text}], dry_run=false` | `{status: "success"|"pending_confirmation", diff}` | Yes |
| `access_delete` | `path` | `{status: "success"|"pending_confirmation", ...}` | Yes |

**Auth:** External clients with `read_auto_approve=false` require an active session for read operations; sessions are created by operator approval via `/ops/sessions/requests/approve`. Clients with `read_auto_approve=true` bypass the session gate. Write operations resolve per `write_auto_approve`: when True, the tool executes directly and returns `"success"`; when False, it creates a pending request and returns `"pending_confirmation"`.

### HTTP Endpoints (Spark LLMs + UI)

#### Filesystem Operations (`/access_*`)

| Endpoint | Method | Request | Response | Auth |
|----------|--------|---------|----------|------|
| `/access_list` | POST | `{path}` | `{files, directories}` | IP+ClientID |
| `/access_read_preview` | POST | `{path, lines}` | `{content, lines_returned, total_lines, reduction?}` | IP+ClientID |
| `/access_read_tail` | POST | `{path, lines}` | `{content, lines_returned, total_lines, reduction?}` | IP+ClientID |
| `/access_read_range` | POST | `{path, start, end}` | `{content, lines_returned, total_lines, reduction?}` | IP+ClientID |
| `/access_tree` | POST | `{path, max_depth, exclude_patterns}` | `{tree, entry_count}` | IP+ClientID |
| `/access_search_content` | POST | `{query, path, file_pattern, max_results, context_lines}` | `{matches, match_count}` | IP+ClientID |
| `/access_read_multi` | POST | `{paths, lines}` | `{results[], total_success}` | IP+ClientID |
| `/access_write` | POST | `{path, content}` | `{request_id}` | IP+ClientID |
| `/access_append` | POST | `{path, content}` | `{request_id}` | IP+ClientID |
| `/access_edit` | POST | `{path, edits[{old_text, new_text}], dry_run}` | `{status, diff}` or `{request_id}` | IP+ClientID |
| `/access_delete` | POST | `{path}` | `{request_id}` | IP+ClientID |

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

#### Result reduction (`reduction`, BL-128)

A read or collection result carries `reduction: {"events": [...]}` **only when information was actually reduced**; an unreduced result has no `reduction` key. MCP and HTTP pass it through unchanged. The type lives in `Gepetto/EC/contracts/domains/fileops.py` (`ReductionEvent`).

| Field | Values |
|-------|--------|
| `stage` | `tool` (this service) · `worker` (the Worker's own cut, never on this wire) |
| `reason` | `line_window` · `byte_limit` · `result_limit` · `entry_limit` · `depth_limit` · `scan_ceiling` · `worker_char_budget` · `worker_structural_budget` |
| `unit` (optional) | `lines` · `bytes` · `matches` · `entries` · `depth` · `chars` |
| `limit`, `delivered`, `available` (optional) | non-negative integers; omitted when unknown, never `null` |

Events are listed in the order the cuts occurred, and each needs evidence of omitted eligible information: Search/Find `result_limit` an existing N+1 match; List a total above the cap; Tree `entry_limit` another eligible (non-excluded) entry; Find `scan_ceiling` an unscanned eligible entry; `depth_limit` a boundary directory whose one-level probe found an eligible child (unreadable = no event). A range past EOF is not a reduction. The wire carries facts only -- no continuation advice; `access_read_multi` has no event of its own (its batch ceiling rejects the call), each entry carries its own. The former `truncated`, `truncated_reason`, `truncation_marker` and Search `has_more` fields are removed; counts (`total_items`, `returned_items`, `entry_count`, `match_count`, `total_matches`, `total_matches_known`, `scanned_entries`, `files_skipped`, `lines_returned`, `total_lines`) remain as domain facts.

**Granular action mapping:** Each endpoint passes its specific action (`list`, `read_preview`, `read_tail`, `read_range`, `tree`, `search_content`, `write`, `append`, `edit`, `delete`) to `check_access()`. Read actions resolve against per-client `read_auto_approve`; write actions resolve against `write_auto_approve`.

#### Ops Endpoints (`/ops/*`)

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/ops/pending` | GET | Ops authz | List pending write requests |
| `/ops/pending/{id}` | GET | Ops authz | Get request details (no payload) |
| `/ops/pending/{id}/approve` | POST | Ops authz + Actor≠Actor | Approve and execute write |
| `/ops/pending/{id}/reject` | POST | Ops authz + Actor≠Actor | Reject and remove write |
| `/ops/sessions/list` | GET | Ops authz | List active sessions |
| `/ops/sessions/revoke` | POST | Ops authz | Revoke session for a client (idempotent) |
| `/ops/sessions/requests` | GET | Ops authz | List pending session requests |
| `/ops/sessions/requests/approve` | POST | Ops authz | Approve session request → create session |
| `/ops/sessions/requests/deny` | POST | Ops authz | Deny session request |
| `/ops/sessions/self/poll` | GET | **Worker-self** (worker_authorized, NOT Ops authz) | Worker polls its OWN read-session status; anchor server-derived (Anti-IDOR) |
| `/ops/clients` | GET | Ops authz | List all 7 governance slots |
| `/ops/clients/{slot_id}` | PUT | Ops authz | Update read/write auto-approve flags |
| `/ops/clients/{slot_id}/workspace_root` | PUT | Ops authz | Change per-client workspace root |
| `/ops/clients/{slot_id}/workspace_root/preview` | POST | Ops authz | Preview side-effects of a workspace-root change |

**Security:** Ops authz runs via `extract_and_validate_ops_client` — three layers: header (`X-Access-Client-Id`), IP binding, and `MKStore.governance_authorized` lookup against `MK/governance.db`. Actor≠Actor invariant prevents self-approval on `/ops/pending/{id}/approve|reject`.

#### Other Endpoints

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | None | Health check |

---

## State

**DB:** SQLite `EC/file_service/data/access.db` (ACID, multi-process safe)  
**Governance DB:** SQLite `MK/governance/data/governance.db` — single source of truth for client slots, identity, trust (read_auto_approve, write_auto_approve, workspace_root, governance_authorized, visible_in_ui). Replaces the retired `MK/policies/clients.yaml` and `EC/file_service/data/client_settings.db`.  
**Sessions:** SQLite-backed in `access.db` (active sessions + workspace_root_revision)  
**Session Requests:** SQLite-backed in `access.db` (pending approval requests from external clients)  
**Pending Writes:** SQLite-backed in `access.db` (table `pending_writes`, BL-05X) + payload files (see below)  
**Pending Payloads:** `EC/file_service/data/pending_payloads/req_*.txt` (temp files, cleaned on every terminal state — rejected/expired/executed/failed)  
**Configuration boundary:** no Access-local runtime config file and no local MainHost topology authority. Network topology is a typed projection of canonical `Gepetto.config`; invalid/missing config and campaign-fingerprint mismatch fail startup. Identity/auth/workspace comes from `governance.db`; timing defaults are Access/M² code contracts. Registered process-boundary ENV supplies MCP identity/debug and safety ceilings; it does not redefine shared runtime topology (BL-132 AP-2A retired `service.yaml`).

**SQLite Tables (access.db):**
- `sessions`: client_id, session_id, workspace_root_revision, status, expires_at
- `session_requests`: client_id, requested_at, scopes, status (pending/approved/denied)
- `workspace_config`: key-value store (root_revision)
- `pending_writes`: request_id, client_id, action, path, payload_hash, status (pending/approved/rejected/expired/executed/failed), resolved_at/by, result_json. State-machine integrity via SQL CHECK + transactional row-count.

**SQLite Tables (governance.db) — owned by MK, read by S1:**
- `clients`: slot_id, display_name, client_type, visible_in_ui, read_auto_approve, write_auto_approve, workspace_root, governance_authorized + identity columns. 7 fixed slots (`external_1..3`, `internal_0/2/3`).
- See MK Governance Fact Sheet for full schema and tooling (GovernanceTooling is the sole writer).

---

## Config

### Clients (`MK/governance.db.clients`)

Client slots are fixed (7 total) and live in `MK/governance/data/governance.db`. Per-slot configuration is mutable via `/ops/clients/{slot_id}` (PUT) for approval flags and `/ops/clients/{slot_id}/workspace_root` (PUT) for workspace root. The legacy `MK/policies/clients.yaml` was retired in BL-046 Slice 1 E-1.

| Slot ID | Type | Typical Use |
|---------|------|-------------|
| `external_1` | `external` | Claude Desktop (MCP) |
| `external_2` | `external` | ChatGPT Desktop (MCP) |
| `external_3` | `external` | Reserved (external MCP client) |
| `internal_0` | `admin` | Gepetto UI (governance operator) |
| `internal_2` | `local_remote` | Spark LLMs (HTTP) |
| `internal_3` | `local_remote` | Reserved (internal client) |

Per-slot flags read from `governance.db.clients`:
- `read_auto_approve` (bool) — if True, bypasses session gate for read operations
- `write_auto_approve` (bool) — if True, write/append/edit/delete execute directly; otherwise pending_confirmation
- `workspace_root` (str, nullable) — per-client filesystem root; there is no global fallback root (the global root and its config block are retired)
- `governance_authorized` (bool) — enables Ops endpoints (`/ops/*`) for this slot
- `visible_in_ui` (bool) — controls visibility in Governance Panel

Flags are mutated through `GovernanceTooling` (the sole writer for governance.db) — via the `/ops/clients/*` endpoints or the MK admin CLI. Changes apply to new operations only (INV-4).

### Configuration Sources (BL-132 AP-2A — `service.yaml` fully retired)

There is no Access-local runtime config file. Access still has legitimate
domain-local and process-boundary configuration; every value has one named
owner:

| Value | Owner |
|-------|-------|
| Access host/port | typed `load_config().services.access`; source precedence remains base → local → registered ENV |
| Client identity, auth, per-slot `workspace_root` | `governance.db` (`clients`, `client_bindings`) |
| Session TTL (240 min) | `Gepetto.M2.identity.session_manager.SessionManager` default `timeout_minutes` |
| Confirmation timeout (60 min) | `Gepetto.M2.flow.confirmation_hub.DEFAULT_CONFIRMATION_TIMEOUT_MINUTES` |
| Stale-approved grace (300 s) | `Gepetto.EC.file_service.pending_maintenance.DEFAULT_STALE_APPROVED_GRACE_SECONDS` |

| Process/domain input | Owner and lifetime |
|-------|-------|
| `GEPETTO_FIND_MAX_SCANNED_ENTRIES`, `GEPETTO_READ_BYTE_CEILING`, `GEPETTO_BATCH_BYTE_CEILING` | Access-owned safety ceilings, registered as `PROCESS_BOUNDARY`; parsed once when `bounds` imports, invalid/empty integer text fails import |
| `GEPETTO_MCP_DEBUG` | MCP-adapter diagnostic switch, registered as `PROCESS_BOUNDARY`; read once per adapter construction and true only for `1/true/yes/on` |
| `ACCESS_CLIENT_ID` | Required MCP process identity slot, registered as `PROCESS_BOUNDARY`; missing/empty fails adapter startup |
| `ACCESS_ADAPTER_ANCHOR` | External-client process binding, registered as `PROCESS_BOUNDARY`; missing/mismatch fails identity closed |
| `config/claude_desktop_mcp.json.template` | Host-launch template for machine-local MCP client configuration; not an Access runtime config source |
| `AccessService(config_dir=...)` | Legacy-named dependency-injection seam that relocates the Access data tree for tests; it loads no config file. `config_dir` and `mk_db_path` each accept a `str` or a `Path`, and `None` — the default — means the production tree. `create_app()` takes the same two, same meaning. |

The production bind is therefore `services.access.host` — loopback `127.0.0.1` today, not the wildcard the retired file carried.

Ops routes (`/ops/*`) are mounted unconditionally, which is what the production app always did; the retired `http.ops.enabled` flag never gated it. Authorization is unchanged and enforced per request.

**Identity/auth (BL-062 AP-4):** the auth gate resolves identity from `governance.db` `client_bindings` (internal = `ip_allowlist`, external/MCP = `process_anchor` via `ACCESS_ADAPTER_ANCHOR`). Provision via `python -m Gepetto.MK.governance apply-topology`.

---

## Decision Flow

```
Request → check_access(client_id, action, path)
  ↓
0. Per-client workspace_root resolution → NULL: denied (no_workspace_assigned)
   Workspace boundary check → Outside root: denied
  ↓
0.5. Existence + Type check (BEFORE session gate!)
     - read_preview/read_tail/read_range: require existing FILE
     - list/tree: require existing DIRECTORY
     - append: require existing FILE
     - delete: require existing FILE
     - edit: require existing FILE (+ dry_run bypasses write governance)
     - If missing/wrong type: denied (NO session request created)
  ↓
1. Client exists? (governance.db.clients lookup via MKStore)
   - Unknown slot_id: denied
   - Unoccupied slot (display_name IS NULL): denied
  ↓
2. IF external + read operation → read_auto_approve check
     - read_auto_approve=True: bypass session gate, continue
     - read_auto_approve=False: session required?
         - No session: session_required (creates session REQUEST in DB)
         - Active session: refresh, continue
  ↓
3. IF write/append/edit/delete → write_auto_approve check
     - write_auto_approve=True: allow (execute directly)
     - write_auto_approve=False: pending_confirmation
  ↓
4. allow
```

Decision flow uses a single governance source (governance.db via MKStore) for all per-client flags. No zone policy layer (PolicyEngine retired in BL-051 AP-11a). Auto-approval is a binary per-slot decision; granularity per action is achieved through separate read/write flags.

---

## Dependencies

**Runtime:** Python 3.14+, FastAPI 0.104.1+, FastMCP 4.0.3+ (<5), Pydantic 2.5+  
**Requires:** MK Governance (governance.db read via MKStore)  
**Used By:** Claude Desktop (MCP), ChatGPT Desktop (MCP), Spark LLMs (HTTP via S5), Gepetto UI (HTTP), MK Admin CLI

---

## Invariants

- `check_access(client_id, action, path)` MUST be deterministic given the inputs and governance.db state
- Session gate MUST apply only to external clients + read operations with `read_auto_approve=False`; MUST NOT affect write operations
- Per-slot flags (`read_auto_approve`, `write_auto_approve`, `workspace_root`) are read from `governance.db.clients` on every `check_access`
- Existence checks MUST occur BEFORE session gate (prevents spurious session requests)
- Write/append/edit/delete with `write_auto_approve=False` MUST produce pending_confirmation; with `write_auto_approve=True` MUST execute directly
- Workspace root change via `/ops/clients/{slot_id}/workspace_root` MUST scope side-effects to that slot only: increment root_revision, revoke that slot's session, reject that slot's pending writes, cancel that slot's pending session request
- Per-client `workspace_root` has no global fallback; there is no service-wide root
- `GovernanceTooling` MUST be the sole writer to `governance.db`; all other code (including S1) reads via `MKStore`
- Audit log MUST be append-only; MCP MUST NOT write to stdout
- HTTP MUST enforce IP allowlist; non-whitelisted IPs = 403
- A request whose peer address cannot be resolved MUST be denied 403 (`{"status": "denied", "reason": "client address unavailable"}`) — an unidentifiable peer cannot be on an allowlist, so it is refused rather than allowed or raised on. Both the module-level middleware and the one `create_app()` installs enforce this identically; `/health` is the only path either lets past unchecked
- Ops endpoints MUST verify governance_authorized (Layer 3 in `extract_and_validate_ops_client`)
- Ops approve/reject on `/ops/pending/*` MUST enforce Actor≠Actor (no self-approval)
- Edit dry_run MUST NOT create pending request (preview only)
- Delete MUST NOT support directories (files only)
- Append requires existing file (denied otherwise)

---

## Gotchas

- **External reads gated by `read_auto_approve`** → If False, first request creates session REQUEST → governance-authorized operator approves via `/ops/sessions/requests/approve` → Session active
- **Writes gated by `write_auto_approve`** → If False, write/append/edit/delete go through ConfirmationHub regardless of channel (MCP or HTTP)
- **Edit dry_run is free** → No confirmation needed, returns diff preview
- **Delete is files only** → Directory delete = denied
- **Per-slot `workspace_root` scoping** → Each slot has its own root; there is no global fallback root
- **Workspace root change is per-slot, not global** → Only the target slot's session/pending state is invalidated; other slots untouched
- **Existence checks BEFORE session gate** → Read non-existent file = denied (no session request)
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403; a request with no resolvable peer address is denied the same way, not served and not crashed on
- **Append requires existing file** → Append to non-existent file = denied
- **Ops endpoints require `governance_authorized`** → Layer 3 check in `extract_and_validate_ops_client`; not all slots may access `/ops/*`
- **MCP uses module invocation** → `python -m Gepetto.EC.file_service.adapters.mcp_adapter` with `PYTHONPATH=D:\Gepetto_Os` and `ACCESS_CLIENT_ID=<slot_id>`

---

## Test/Smoke

```powershell
# Module test suite (component-scoped)
cd D:\Gepetto_Os
uv run --frozen --no-sync python -m pytest Gepetto\EC\file_service -v

# Full repo suite — baseline 1715 tests green (master.md §3)
uv run --frozen --no-sync python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=D:\Temp\pytest-manual

# HTTP smoke tests
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Access-Client-Id: internal_0" http://127.0.0.1:8100/ops/clients | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Access-Client-Id: internal_0" -d '{"path": "Gepetto"}' http://127.0.0.1:8100/access_list | python -m json.tool
```
Basetemp authority is master.md §3 (lane-private names); the value above is the lane-1 example.


---

## Directory Structure

```
Gepetto/EC/file_service/                # S1: File Operations
├── access_service.py                   # Core + Gatekeeper (check_access)
├── file_ops.py                         # File operations + limits + edit logic
├── write_executor.py                   # Write/append/edit/delete execution
├── adapters/
│   ├── mcp_adapter.py                  # MCP stdio (FastMCP) — 15 tools
│   ├── http_adapter.py                 # FastAPI (port 8100) — app + middleware
│   ├── http_common.py                  # Shared HTTP helpers (extract_client_id, decision_to_http, ops authz)
│   ├── http_deps.py                    # FastAPI dependency injection
│   ├── http_endpoints_fileops.py       # /access_* endpoints (11)
│   ├── http_endpoints_ops_pending.py   # /ops/pending/* (4 endpoints)
│   ├── http_endpoints_ops_sessions.py  # /ops/sessions/* (6 endpoints, incl. worker-self /self/poll)
│   └── http_endpoints_ops_clients.py   # /ops/clients/* (4 endpoints incl. workspace_root + preview)
├── dtos/
│   └── ui/
│       ├── governance.py               # GovernanceClientDTO + 5 response wrappers for /ops/clients/*
│       └── sessions.py                 # PendingRequestDTO + ActiveSessionDTO + 11 response wrappers for /ops/pending/* and /ops/sessions/*
├── config/
│   └── claude_desktop_mcp.json.template
├── data/                               # Runtime (gitignored)
│   ├── access.db                       # Sessions, session_requests, workspace_config, pending_writes
│   └── pending_payloads/
└── tests/
```

**Governance layer:** `M2/` (SessionManager, ConfirmationHub) and `MK/governance/` (MKStore, GovernanceTooling, governance.db) are separate components — see M² and MK Governance Fact Sheets. The retired PolicyEngine (BL-051 AP-11a) was removed; zone-based policy enforcement no longer applies.

---

## Recent Changes

### BL-075 — Worker Read-Session Approval over HTTP (Repair)

- New endpoint `GET /ops/sessions/self/poll`: lets a local worker poll the
  status of its OWN pending read-session after an HTTP 202 (`session_required`).
  The session anchor is derived server-side as `session:<authenticated_client_id>`
  and is never wire-supplied — Anti-IDOR by construction.
- **Auth exception:** gated on `worker_authorized` (header → IP → capability),
  NOT the governance_authorized Ops gate that fronts the other `/ops/sessions/*`
  management routes. A worker-only slot (e.g. `internal_2`) can reach `/self/poll`
  but is still denied on `/list`, `/revoke`, `/requests*`.
- **Class-C endpoint (deliberate):** returns a multi-shape body keyed on
  `outcome` (approved / session_required / denied / rejected / expired) via the
  `routed_poll_to_http` mapper + `JSONResponse`, mirroring the fileops
  `/access_*` reads rather than the DTO-typed management routes. It therefore
  has NO `response_model` and is intentionally absent from the DTO discipline
  allowlist (`Gepetto/tests/test_dto_discipline.py`). Poll-error mapping:
  ownership_violation → 403 (Anti-IDOR), s1_unavailable → 503, else 500.

### BL-05W — Legacy Profile-Binding Retire (2026-05-11)

- Dropped `governance.db.clients.active_profile_id` column (Migration 005). Static client→profile binding model retired; runtime lifecycle lives in `registry.db.runtime_instances.runtime_status` since BL-046 Slice 2 + BL-051.
- Test impact: 1732 → 1715.

### BL-05Y — UI DTO Contract Normalization (2026-05-11)

- 18 wrapper DTOs introduced for S1 ops endpoints (`/ops/clients/*`, `/ops/pending/*`, `/ops/sessions/*`). All endpoints now declare `response_model=...` for OpenAPI typing.
- DTOs live in `dtos/ui/governance.py` and `dtos/ui/sessions.py`. Owned by S1 (despite the routers being physically in M² in earlier iterations).
- `extra="forbid"` discipline across all DTOs: Domain-to-DTO drift fails loud rather than silently dropping fields.
- AP-4 DTO discipline hook (`Gepetto/tests/test_dto_discipline.py`, AST-based) verifies every Class-A endpoint has a `response_model` pointing to `Gepetto.EC.file_service.dtos.ui.*`. 27 endpoints + 1 count guard.

### BL-051 — Per-Client Workspace Roots, PolicyEngine Retire (2026-05-08)

- Per-client `workspace_root` (AP-6): each slot has its own filesystem root, mutable via `/ops/clients/{slot_id}/workspace_root`. Side-effects scoped to the target slot only.
- `WorkspaceRootChangePreviewDTO` and the preview endpoint (`POST /ops/clients/{slot_id}/workspace_root/preview`) expose exactly which sessions / pending requests / session requests would be invalidated.
- PolicyEngine retired (AP-11a): zone-based policy layer removed; governance reduced to per-slot `read_auto_approve` / `write_auto_approve` flags from `governance.db`.
- AccessDecision diagnostic fields (AP-10.5b): `resolved_path`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome` flow through to HTTP responses and MCP results.
- Session and pending state per-slot invalidation: workspace root change cleans only the affected slot, not the global pool.

### BL-046 — Governance.db Consolidation (2026-04-26)

- `MK/policies/clients.yaml` retired (Slice 1 E-1). Client state — identity, trust, boundary — lives in `MK/governance/data/governance.db` as the single source of truth.
- `client_settings.db` (AD-3.15) absorbed into `governance.db`: confirmation modes simplified to `read_auto_approve` / `write_auto_approve` booleans on `clients` table.
- `GovernanceTooling` introduced as the sole writer to `governance.db`. All other code (including S1) reads via `MKStore`.
- Ops authorization layer 3 (`MKStore.governance_authorized`) replaces the earlier `clients.yaml` visible/approve allowlists.

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)  
**Last Review:** 2026-05-12 (BL-053 AP-I-9)
