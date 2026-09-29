# Access Service - Fact Sheet

**Component:** Gepetto.EC.FileService  
**Fact Sheet Version:** v5.0.0
**Describes Code Version:** `67014a7d`
**Last Updated:** 2026-09-29
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop)

17 tools. Argument defaults come from the Tool Catalog (`Gepetto/EC/contracts/tool_catalog.py`); read results follow the [read result contract](#read-result-contract).

| Tool | Args | Returns | Mutating |
|------|------|---------|----------|
| `access_read` | `path` | read body | No |
| `access_read_preview` | `path, lines=80` | read body | No |
| `access_read_tail` | `path, lines=80` | read body | No |
| `access_read_range` | `path, start, end` | read body | No |
| `access_read_multi` | `paths[], lines=80, full=false` | `{results[], total_requested, total_success}` | No |
| `access_list` | `path` | `{path, files, directories, total_items, returned_items, reduction?}` | No |
| `access_tree` | `path=".", max_depth=3, exclude_patterns=DEFAULT_EXCLUDED_DIRS` | `{path, tree, entry_count, max_depth, max_entries, reduction?}` | No |
| `access_search_content` | `query, path=".", file_pattern="*", max_results=20, context_lines=2` | `{path, query, matches, match_count, files_searched, files_skipped, total_matches, total_matches_known, reduction?}` | No |
| `access_find` | `path=".", pattern="*", type="any", max_results=20` | `{path, pattern, type, matches, match_count, scanned_entries, reduction?}` | No |
| `access_stat` | `path` | `{path, exists, type, size_bytes, modified_at}` | No |
| `access_poll` | `request_id` | poll outcome of a pending operation (MCP only) | No |
| `access_write` | `path, content` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_append` | `path, content` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_edit` | `path, edits[{old_text, new_text}], dry_run=false` | `{status: "success"|"pending_confirmation", diff}` | Yes |
| `access_edit_range` | `path, start, end, replacement, base_sha256, dry_run=false` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_move` | `source_path, destination_path, overwrite=false, dry_run=false` | `{status: "success"|"pending_confirmation", ...}` | Yes |
| `access_delete` | `path` | `{status: "success"|"pending_confirmation", ...}` | Yes |

`context_lines` and `exclude_patterns` are MCP-only parameters; the Worker channel does not expose them.

**Auth:** External clients with `read_auto_approve=false` require an active session for read operations; sessions are created by operator approval via `/ops/sessions/requests/approve`. Clients with `read_auto_approve=true` bypass the session gate. Write operations resolve per `write_auto_approve`: when True, the tool executes directly and returns `"success"`; when False, it creates a pending request and returns `"pending_confirmation"`.

### HTTP Endpoints (Spark LLMs + UI)

#### Filesystem Operations (`/access_*`)

16 endpoints. Every body is status-keyed (`status` first); reads carry the same fields as MCP.

| Endpoint | Method | Request | Response (200) | Auth |
|----------|--------|---------|----------|------|
| `/access_read` | POST | `{path}` | read body | IP+ClientID |
| `/access_read_preview` | POST | `{path, lines}` | read body | IP+ClientID |
| `/access_read_tail` | POST | `{path, lines}` | read body | IP+ClientID |
| `/access_read_range` | POST | `{path, start, end}` | read body | IP+ClientID |
| `/access_read_multi` | POST | `{paths, lines, full}` | `{status, results[], total_requested, total_success}` | IP+ClientID |
| `/access_list` | POST | `{path}` | `{status, path, files, directories, total_items, returned_items, reduction?}` | IP+ClientID |
| `/access_tree` | POST | `{path, max_depth, exclude_patterns}` | `{status, path, tree, entry_count, max_depth, max_entries, reduction?}` | IP+ClientID |
| `/access_search_content` | POST | `{query, path, file_pattern, max_results, context_lines}` | `{status, path, query, matches, match_count, files_searched, files_skipped, total_matches, total_matches_known, reduction?}` | IP+ClientID |
| `/access_find` | POST | `{path, pattern, type, max_results}` | `{status, path, pattern, type, matches, match_count, scanned_entries, reduction?}` | IP+ClientID |
| `/access_stat` | POST | `{path}` | `{status, path, exists, type, size_bytes, modified_at}` | IP+ClientID |
| `/access_write` | POST | `{path, content}` | write body | IP+ClientID |
| `/access_append` | POST | `{path, content}` | write body | IP+ClientID |
| `/access_edit` | POST | `{path, edits[{old_text, new_text}], dry_run}` | write body; `dry_run` → `{status, dry_run: true, ...}` | IP+ClientID |
| `/access_edit_range` | POST | `{path, start, end, replacement, base_sha256, dry_run}` | write body | IP+ClientID |
| `/access_move` | POST | `{source_path, destination_path, overwrite, dry_run}` | write body | IP+ClientID |
| `/access_delete` | POST | `{path}` | write body | IP+ClientID |

**Write body:** `success` → `{status: "success", ...data}`; `pending_confirmation` (HTTP 202) → `{status, request_id, ...data, meta}`; `denied` → 403 with `reason`. HTTP does not run the MCP fast-path poll; the client polls `/ops/pending`.

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

**Granular action mapping:** each endpoint passes its specific action (e.g. `list`, `read_preview`, `tree`, `search_content`, `write`, `edit`, `delete`) to `check_access()`. Read actions resolve against per-client `read_auto_approve`; write actions resolve against `write_auto_approve`.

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

**`/ops/sessions/self/poll`:** the session anchor is derived server-side as `session:<authenticated_client_id>` and is never wire-supplied. A worker-only slot (e.g. `internal_2`) reaches `/self/poll` but is denied on `/list`, `/revoke`, `/requests*`. It returns a multi-shape body keyed on `outcome` (approved / session_required / denied / rejected / expired) via `routed_poll_to_http`, so it has no `response_model` and is intentionally absent from the DTO-discipline allowlist (`Gepetto/tests/test_dto_discipline.py`). Poll errors: ownership_violation → 403, s1_unavailable → 503, else 500. All other `/ops/*` routes declare a `response_model` from `dtos/ui/*` (`extra="forbid"`).

#### Other Endpoints

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | None | Health check |

---

## Read result contract

Every read tool answers the same way on MCP and HTTP: the Router shapes one result, both adapters project it with `project_status_body` (`Gepetto/M2/flow/surface_projection.py`). Audit diagnostics are dropped unless `GEPETTO_MCP_DEBUG` is on for an MCP adapter.

### Per-tool result

| Tool | Fields (besides `status`) | Reasons it can emit (tool stage) |
|------|---------------------------|----------------------------------|
| `access_read` | `content, lines_returned, total_lines, file_sha256` | `byte_limit` |
| `access_read_preview` | `content, lines_returned, total_lines, file_sha256` (always `null`) | `line_window`, `byte_limit` |
| `access_read_tail` | `content, lines_returned, total_lines, file_sha256` (always `null`) | `line_window`, `byte_limit` |
| `access_read_range` | `content, lines_returned, total_lines, file_sha256` | `line_window`, `byte_limit` |
| `access_read_multi` | `results[], total_requested, total_success`; each entry = `status`, `path` + the single-read body (`access_read_preview` body; with `full=true` the `access_read` body) or that path's failure body | none of its own; each entry carries its own `reduction` |
| `access_list` | `path, files[{name, path, type, size}], directories[{name, path, type}], total_items, returned_items` | `entry_limit` |
| `access_search_content` | `path, query, matches[{path, line_number, line_content, context_before, context_after}], match_count, files_searched, files_skipped, total_matches, total_matches_known` | `result_limit` |
| `access_tree` | `path, tree[{name, path, type, size (files), children (opened directories)}], entry_count, max_depth, max_entries` | `depth_limit`, `entry_limit` |
| `access_find` | `path, pattern, type, matches[path], match_count, scanned_entries` | `depth_limit`, `scan_ceiling`, `result_limit` |

`file_sha256` on preview and tail is `null` at every layer: the producer does not hash a partial read, and neither the Router nor the adapters fill it in. Only `access_read` and `access_read_range` (and `read_multi` entries with `full=true`) carry a sha — the `base_sha256` operand of `access_edit_range`.

`total_items`, `returned_items`, `entry_count`, `match_count`, `files_searched`, `files_skipped`, `total_matches`, `total_matches_known`, `scanned_entries`, `lines_returned`, `total_lines`, `max_depth` and `max_entries` are domain facts. `truncated`, `truncated_reason`, `truncation_marker` and Search `has_more` are removed; the only truncation contract is `reduction`.

### `reduction`

A result carries `reduction: {"events": [...]}` **only when at least one event was recorded**; an unreduced result has no `reduction` key (never `null`, never an empty list). The type is `ReductionEvent` in `Gepetto/EC/contracts/domains/fileops.py`.

| Field | Values |
|-------|--------|
| `stage` | `tool` (this service) · `worker` (the Worker's own cut, never on this wire) |
| `reason` | `line_window` · `byte_limit` · `result_limit` · `entry_limit` · `depth_limit` · `scan_ceiling` · `worker_char_budget` · `worker_structural_budget` |
| `unit` (optional) | `lines` · `bytes` · `matches` · `entries` · `depth` · `chars` |
| `limit`, `delivered`, `available` (optional) | non-negative integers; omitted when unknown, never `null` |

Events are listed in the order the cuts occurred. The wire carries facts only — no continuation advice. Each event requires evidence that eligible information was omitted:

| Reason | Unit · fields | Evidence |
|--------|---------------|----------|
| `line_window` | lines · limit, delivered, available | the client's `max_lines` withheld existing lines (preview/tail: `min(lines, max_lines)`; range: the requested range capped at `max_lines`) |
| `byte_limit` | bytes · limit, delivered, available | the content exceeded the effective byte cap (client `max_bytes`, or `DEFAULT_BYTE_CEILING` 32 MiB when 0, env `GEPETTO_READ_BYTE_CEILING`); the cut is UTF-8 safe and trims the end |
| `result_limit` | matches · limit, delivered | an existing match beyond `max_results` (N+1); the total is not measured |
| `entry_limit` | entries · limit, delivered (+ available for list) | list: `total_items` above the client `max_lines` cap; tree: another eligible (non-excluded) entry beyond the cap |
| `depth_limit` | depth · limit | a boundary directory whose one-level probe found an eligible child |
| `scan_ceiling` | entries · limit, delivered | find stopped with an eligible entry unscanned |

### Case policy

- `access_search_content` compares `query` and each line casefolded.
- `file_pattern` matches the casefolded path with `PurePath.match` forced case-sensitive: case-insensitive on every platform, same right-anchored component semantics (`src/*.py` still selects only files whose parent is `src`).
- `access_find` matches `pattern` against entry names with `fnmatchcase` on casefolded operands (unchanged).
- Returned paths and `line_content` keep their on-disk casing. Path resolution itself stays native filesystem semantics.

### Tree

- The entry cap is fixed at 1000 (`max_entries` in the body). It is not a caller parameter on any channel.
- The walk is level order: every entry at one depth is recorded before any deeper one; entries within a directory are alphabetical. `entry_count` counts every recorded node, nested ones included.
- Root entries are depth 0. A directory at depth `max_depth` is not opened (no `children` key). Depth probe: one non-recursive listing of such a boundary directory, stopping at the first eligible child (a file or a non-excluded directory). An eligible child → one `depth_limit` event for the result; an empty, excluded-only or unreadable boundary → no event. The walk stops at the entry cap, so boundaries it never reaches are not probed.
- Default exclusions: `DEFAULT_EXCLUDED_DIRS` = `__pycache__`, `.git`, `node_modules`, `venv`, `.venv` (exact names, not patterns). An excluded directory is neither listed, counted, nor evidence of a cut. An explicit `exclude_patterns` replaces the default entirely (`[]` = exclude nothing).

### Search

- Directories in `DEFAULT_EXCLUDED_DIRS` are not walked.
- `files_skipped` counts files the search could not cover: larger than 1 MiB, unstat-able, binary (NUL byte in the first 1024 bytes), or unreadable at open. It is coverage information, not a cut, and records no event: `files_skipped > 0` means coverage of those files is unknown, never that the result is complete for them. `files_searched` counts only files whose content was actually scanned, so `files_searched + files_skipped` = the files considered after `file_pattern` and exclusion filtering (up to the point a cut stopped the walk).
- `total_matches` is the exact total only when the search finished within `max_results` (`total_matches_known: true`); on a cut it is `null` with `total_matches_known: false` — the service never walks past the cap to count.

### Find

- `result_limit` needs an N+1 match: the walk continues past N until it finds one more match, which is not returned. `scanned_entries` counts the entries actually scanned, the proof entry included, so it can exceed what the returned matches alone would need.
- The depth limit is fixed (`bounds.MAX_DEPTH[1]` = 10), not a parameter. The scan ceiling is `MAX_SCANNED_ENTRIES` (1000, env `GEPETTO_FIND_MAX_SCANNED_ENTRIES`).
- Symlinked directories are never followed. Directories in `DEFAULT_EXCLUDED_DIRS` are neither matched nor traversed.

### Read range past EOF

A range reaching past EOF is not a reduction: lines that do not exist were never available. `lines_returned` counts the existing lines delivered (0 when `start` is past EOF) and `total_lines` is the file's line count.

### read_multi

Preview mode routes each path as `read_preview`. `full=true` runs a fail-fast batch pre-flight against `BATCH_BYTE_CEILING` (64 MiB, env `GEPETTO_BATCH_BYTE_CEILING`) and rejects the whole call when it would exceed it (HTTP 413; a denied path → 403) before reading any byte; otherwise each path is read whole. A missing or denied file is a per-entry failure.

---

## State

**DB:** SQLite `EC/file_service/data/access.db` (ACID, multi-process safe)  
**Governance DB:** SQLite `MK/governance/data/governance.db` — single source of truth for client slots, identity, trust (read_auto_approve, write_auto_approve, workspace_root, governance_authorized, visible_in_ui).  
**Sessions:** SQLite-backed in `access.db` (active sessions + workspace_root_revision)  
**Session Requests:** SQLite-backed in `access.db` (pending approval requests from external clients)  
**Pending Writes:** SQLite-backed in `access.db` (table `pending_writes`) + payload files (see below)  
**Pending Payloads:** `EC/file_service/data/pending_payloads/req_*.txt` (temp files, cleaned on every terminal state — rejected/expired/executed/failed)  
**Configuration boundary:** no Access-local runtime config file and no local MainHost topology authority. Network topology is a typed projection of canonical `Gepetto.config`; invalid/missing config and campaign-fingerprint mismatch fail startup. Identity/auth/workspace comes from `governance.db`; timing defaults are Access/M² code contracts. Registered process-boundary ENV supplies MCP identity/debug and safety ceilings; it does not redefine shared runtime topology.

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

Client slots are fixed (7 total) and live in `MK/governance/data/governance.db`. Per-slot configuration is mutable via `/ops/clients/{slot_id}` (PUT) for approval flags and `/ops/clients/{slot_id}/workspace_root` (PUT) for workspace root.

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
- `workspace_root` (str, nullable) — per-client filesystem root; there is no global fallback root
- `governance_authorized` (bool) — enables Ops endpoints (`/ops/*`) for this slot
- `visible_in_ui` (bool) — controls visibility in Governance Panel

Flags are mutated through `GovernanceTooling` (the sole writer for governance.db) — via the `/ops/clients/*` endpoints or the MK admin CLI. Changes apply to new operations only (INV-4).

### Configuration Sources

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
| Default traversal exclusions | `Gepetto.EC.contracts.domains.fileops.DEFAULT_EXCLUDED_DIRS` (Catalog default and all three walks derive from it) |

| Process/domain input | Owner and lifetime |
|-------|-------|
| `GEPETTO_FIND_MAX_SCANNED_ENTRIES`, `GEPETTO_READ_BYTE_CEILING`, `GEPETTO_BATCH_BYTE_CEILING` | Access-owned safety ceilings, registered as `PROCESS_BOUNDARY`; parsed once when `bounds` imports, invalid/empty integer text fails import |
| `GEPETTO_MCP_DEBUG` | MCP-adapter diagnostic switch, registered as `PROCESS_BOUNDARY`; read once per adapter construction and true only for `1/true/yes/on` |
| `ACCESS_CLIENT_ID` | Required MCP process identity slot, registered as `PROCESS_BOUNDARY`; missing/empty fails adapter startup |
| `ACCESS_ADAPTER_ANCHOR` | External-client process binding, registered as `PROCESS_BOUNDARY`; missing/mismatch fails identity closed |
| `config/claude_desktop_mcp.json.template` | Host-launch template for machine-local MCP client configuration; not an Access runtime config source |
| `AccessService(config_dir=...)` | Legacy-named dependency-injection seam that relocates the Access data tree for tests; it loads no config file. `config_dir` and `mk_db_path` each accept a `str` or a `Path`, and `None` — the default — means the production tree. `create_app()` takes the same two, same meaning. |

The production bind is therefore `services.access.host` — loopback `127.0.0.1` today.

Ops routes (`/ops/*`) are mounted unconditionally. Authorization is enforced per request.

**Identity/auth:** the auth gate resolves identity from `governance.db` `client_bindings` (internal = `ip_allowlist`, external/MCP = `process_anchor` via `ACCESS_ADAPTER_ANCHOR`). Provision via `python -m Gepetto.MK.governance apply-topology`.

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

Decision flow uses a single governance source (governance.db via MKStore) for all per-client flags. There is no zone policy layer. Auto-approval is a binary per-slot decision; granularity per action is achieved through separate read/write flags.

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
- A `ReductionEvent` MUST mean evidenced omitted eligible information; reaching a cap exactly, a range past EOF, an excluded next entry or an unreadable depth boundary records no event
- `reduction` MUST be absent when no event was recorded, and MUST travel unchanged through Router, MCP and HTTP; this service never emits a `worker`-stage event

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
- **Unknown request fields are ignored** → e.g. `max_entries` sent to `/access_tree` is dropped silently (200); the tree cap stays 1000
- **`file_sha256` on preview/tail is `null`** → only a whole read or a range read yields the edit operand

---

## Test/Smoke

```powershell
# Module test suite (component-scoped)
cd D:\Gepetto_Os
$env:PYTHONPATH = "D:\Gepetto_Os"
.\.venv\Scripts\python.exe -m pytest Gepetto\EC\file_service -q

# HTTP smoke tests
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Access-Client-Id: internal_0" http://127.0.0.1:8100/ops/clients | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Access-Client-Id: internal_0" -d '{"path": "Gepetto"}' http://127.0.0.1:8100/access_list | python -m json.tool
```
Plan-bound gates and basetemp authority: master.md §6.

---

## Directory Structure

```
Gepetto/EC/file_service/                # S1: File Operations
├── access_service.py                   # Core + Gatekeeper (check_access)
├── file_ops.py                         # File operations + limits + edit logic + reduction events
├── bounds.py                           # Catalog bounds re-export + process-boundary safety ceilings
├── write_executor.py                   # Write/append/edit/delete execution
├── adapters/
│   ├── mcp_adapter.py                  # MCP stdio (FastMCP) — 17 tools
│   ├── http_adapter.py                 # FastAPI (port 8100) — app + middleware
│   ├── http_common.py                  # Shared HTTP helpers (extract_client_id, decision_to_http, ops authz, routed → HTTP)
│   ├── http_deps.py                    # FastAPI dependency injection
│   ├── http_endpoints_fileops.py       # /access_* endpoints (16)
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

The reduction contract (`ReductionEvent`, vocabulary, `DEFAULT_EXCLUDED_DIRS`) lives in `Gepetto/EC/contracts/domains/fileops.py`. **Governance layer:** `M2/` (SessionManager, ConfirmationHub, OperationRouter) and `MK/governance/` (MKStore, GovernanceTooling, governance.db) are separate components — see the M² and MK Governance Fact Sheets.

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)
