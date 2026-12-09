# Access Service - Fact Sheet

**Component:** Gepetto.EC.FileService  
**Fact Sheet Version:** v6.3.0
**Describes Code Version:** `fa212594`
**Last Updated:** 2026-11-19
**Maintainer:** Mirko Kubin  
**Status:** Production-Ready

---

## Interface

### MCP Tools (Claude Desktop, ChatGPT Desktop over stdio; Grok over HTTP)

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

**Auth:** each tool call is authorized by the client's grant for the action's cluster/kind (see Decision Flow). A kind granted `session` requires an active session; sessions are created by operator approval via `/ops/sessions/requests/approve`. A kind granted `auto` executes directly and returns `"success"`; a kind granted `confirmation` creates a pending request and returns `"pending_confirmation"`; a kind not granted is denied `capability_not_granted`.

### MCP over HTTP (`--http` origin)

A loopback origin for exactly one slot, `external_3` (server-fixed, never request-supplied). It serves the same FastMCP server as stdio (`mcp_adapter.build_mcp_server`, the client's grant projection taken at start) as streamable HTTP on exactly `/mcp`: stateless, JSON responses, GET/POST/DELETE. One process, one uvicorn worker (h11, no websockets, no proxy headers, no server header), logging to stderr only. Its modules (`mcp_http_entry`, `mcp_http_auth`, `mcp_http_config`) load only in the `--http` branch of `mcp_adapter.main`; a stdio start never imports them. Behind the guard, authorization is the ordinary Decision Flow on `external_3`'s grants, MCP channel.

**Start:** `bin\os-mcp.cmd --http [--candidate-state-root <root>]` (or the pass-through `Gepetto\bin\gepetto-mcp.cmd`) with `ACCESS_ADAPTER_ANCHOR` set; `ACCESS_CLIENT_ID` may be unset, and if set it must be `external_3`.

| Store mode | Allowed from | Stores |
|---|---|---|
| no flag | the active production release only (`is_production_root()`) | the canonical DbSpecs on the state root |
| `--candidate-state-root <root>` | a development checkout only | `<root>\governance\governance.db` and `<root>\access\access.db` (+ `pending_payloads\`), nothing else; an invalid root never falls back to a DbSpec |

A candidate root is refused when it is relative, absent, not a directory, missing either store, has a store path resolving outside itself, or lies under productive state, and also when the configured instance points at productive state.

**Config:** `mcp_http.local.json` in the instance dir, beside `runtime.local.json` (dev lane `Gepetto\config\`, gitignored; template `config/mcp_http.local.json.template`). Fields, closed and strict: `host` (exactly `127.0.0.1`), `port` (1–65535; must not be the port of a managed service — access, router, m2, workerbee, caddy), `access_issuer` (`https://<team>.cloudflareaccess.com`, bare origin), `access_audience` (the Access application AUD tag), `principal_email`. No ENV override. The shared runtime contract (`load_config()`) does not know the file, so a missing or broken one refuses only this start. Refusal: `MCP_HTTP_CONFIG_REFUSED[<reason>]`, reason one of `runtime_config`, `missing`, `unreadable`, `invalid_json`, `not_object`, `invalid_fields`, `port_collision`.

**Start refusals:** every one happens before the socket is bound, prints `FATAL: MCP_HTTP_START_REFUSED[<reason>]: <detail>` to stderr and exits 2 (uvicorn's own bind failure exits 3).

| Reason | Cause |
|---|---|
| `argv` | an argument other than `--http` / `--candidate-state-root <path>`, or the flag without its value |
| `client_id` | `ACCESS_CLIENT_ID` set to a slot other than `external_3` |
| `anchor` | `ACCESS_ADAPTER_ANCHOR` unset or blank |
| `config` | `mcp_http.local.json` refused (reasons above) |
| `policy` | issuer, audience or email malformed |
| `mode` | no flag outside the active production release, or the flag outside a development checkout |
| `candidate_root` | the candidate root refused (above) |
| `fastmcp_settings` | `FASTMCP_DEBUG` on, or the FastMCP server carrying its own auth |
| `adapter` | the adapter could not be built on the selected stores |

**Guard (`CloudflareMcpGuard`, per request, in this order):**

| Step | Check | Refusal |
|---|---|---|
| Shape | path exactly `/mcp`; method GET, POST or DELETE | 404; 405 with `Allow: GET, POST, DELETE` |
| Assertion | exactly one `Cf-Access-Jwt-Assertion` header, at most 8192 bytes, compact JWS; verified RS256 with exact issuer and audience against `<issuer>/cdn-cgi/access/certs` | 401 |
| Claims | `exp` in the future; `nbf` not in the future; `iat` at most 60 s ahead; `type` = `app`; `sub` non-empty; `iss` and `aud` checked again | 401 |
| Principal | the `email` claim, trimmed and lower-cased, equals `principal_email` | 403 |
| Binding | `resolve_identity(external_3, process anchor)` resolves | 403 (also on an MK read error) |

Refusal bodies are fixed (`{"error":"unauthorized"|"forbidden"|"not_found"|"method_not_allowed"}`, `Cache-Control: no-store`) and never echo request content; a websocket is closed 1008. There is no Host or Origin allowlist: the assertion is the only admission evidence. The guard keeps no auth state between requests, so a deactivated client or binding is refused on its next request. It never logs the assertion, the anchor or the body, and the JWT verifier's own logger is held at ERROR (its lines carry `sub`/`iss`/`aud`).

**Public route:** a Cloudflare Named Tunnel and an Access application forward to the configured loopback port. Both are operator-owned and outside every repository; the host-installed `cloudflared` is observed by Epoptis dependency reporting.

**Candidate provisioning (dev only):** `python tools/provision_mcp_http_candidate.py <root> --anchor dummy-<8+ chars>` creates, under an absent or empty absolute `<root>`, `governance\governance.db` with `external_3` ("Grok") active (file_access read=`session`, write=`confirmation`, workspace `<root>\workspace`, the dummy anchor as its `process_anchor`), `access\access.db` and `workspace\`. It refuses outside a development checkout, a non-dummy anchor, a relative or non-empty root, and productive state (`REFUSED: …`, exit 2).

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

**Write body:** `success` → `{status: "success", ...data}`; `pending_confirmation` (HTTP 202) → `{status, request_id, ...data, meta}`; `denied` → 403 with `reason`; `error` → `{status: "error", reason, failure_class}` (`reason` always present: the router's, else the class, else `operation_failed`). HTTP does not run the MCP fast-path poll; the client polls `/ops/pending`.

**Error status (`http_common.refusal_http_status`, one table `REFUSAL_HTTP_STATUS` for file and generic capability routes):** `stale_base` / `mixed_newlines` 409, `invalid_range` / `edit_invalid` / `edit_validation_failed` 422, `s1_unavailable` / `hub_unavailable` / `hash_unavailable` 503, `unsupported_action` 400, anything else 500 (an unmapped failure is internal, never a silent 200). A request-model violation (e.g. `access_edit` with an empty `edits` list) is FastAPI 422 `{detail}`.

**Channel differences** (HTTP vs MCP vs Worker, rows R1–R34) are pinned as today's behaviour by `Gepetto/EC/contracts/tests/test_transport_pins.py` against the real adapters, one test per row.

**Header:** `X-Access-Client-Id: <client_id>` OR `X-Client-Id: <client_id>` (fallback)

**Granular action mapping:** each endpoint routes its specific action (e.g. `list`, `read_preview`, `tree`, `search_content`, `write`, `edit`, `delete`) through the `OperationRouter`'s four steps (see Decision Flow).

**Generated vs explicit:** on both adapters every tool is exactly once *generated* or *explicit*. Generated routes/handlers (14 per adapter) are built from the catalog manifest: HTTP `build_router()` adds one POST route per `http_endpoint` over its pinned request model (`STANDARD_REQUEST_MODELS`), MCP binds `handle_<action>`; both hand the validated arguments to `OperationRouter.route_capability`. Explicit handlers are adapter-local (`EXPLICIT_HANDLERS`, not the catalog `special` flag): MCP `access_edit`, `access_read_multi`, `access_poll`; HTTP `access_edit`, `access_read_multi` (poll is realized by the Ops GET bindings). Every MCP handler -- generated or explicit, wire or direct call -- validates its arguments through the tool's synthetic signature, so an out-of-bound direct call raises the same `ValidationError` FastMCP refuses a wire call with. The action's kind (`read` / `write`, from the M² `REGISTRY`) and its cluster (`file_access`, from the catalog manifest) select the client's grant `grants[cluster][kind]`, whose mode decides how it is authorized.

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
| `/ops/clients` | GET | Ops authz | List every slot row in `governance.db` (reserved/empty ones included) with its grants, plus the grant vocabulary (declared clusters/kinds, modes), the session TTL and `system_policy` (BL-194 B0-3: the gate's system policy state `{available, reason}`, read only; see Observer control, Permission) |
| `/ops/clients/{slot_id}/grants` | PUT | Ops authz | Set one grant `{cluster, kind, mode}` (400 on an undeclared pair or unknown mode) |
| `/ops/clients/{slot_id}/grants/{cluster}/{kind}` | DELETE | Ops authz | Revoke one grant (idempotent; every slot's grants are revocable, `internal_0` included) |
| `/ops/clients/{slot_id}/workspace_root` | PUT | Ops authz | Change per-client workspace root |
| `/ops/clients/{slot_id}/workspace_root/preview` | POST | Ops authz | Preview side-effects of a workspace-root change |

**Security:** Ops authz runs via `extract_and_validate_ops_client` — three layers: header (`X-Access-Client-Id`), IP binding, and `MKStore.governance_authorized` lookup against `MK/governance.db`. Actor≠Actor invariant prevents self-approval on `/ops/pending/{id}/approve|reject`.

**`/ops/sessions/self/poll`:** the session anchor is derived server-side as `session:<authenticated_client_id>` and is never wire-supplied. A worker-only slot (e.g. `internal_2`) reaches `/self/poll` but is denied on `/list`, `/revoke`, `/requests*`. It returns a multi-shape body keyed on `outcome` (approved / session_required / denied / rejected / expired) via `routed_poll_to_http`, so it has no `response_model` and is intentionally absent from the DTO-discipline allowlist (`Gepetto/tests/test_dto_discipline.py`). Poll errors: ownership_violation → 403, s1_unavailable → 503, else 500. All other `/ops/*` routes declare a `response_model` from `dtos/ui/*` (`extra="forbid"`).

#### Other Endpoints

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/health` | GET | None | Liveness: `{status, service, version, http_enabled, ip_allowlist_count}`. The IP allowlist does not apply. A caller that authenticates as itself through the worker-self gate (header → IP binding → `worker_authorized`) additionally gets its OWN `workspace_root`; a failed or absent authentication only omits that key, never a non-200 (consumer: S5 preflight `check_s1_health`) |

---

## Read result contract

Every read tool answers the same way on MCP and HTTP: the Router shapes one result, both adapters project it with `project_status_body` (`Gepetto/M2/flow/surface_projection.py`). Audit diagnostics never reach an HTTP body (the `access_edit` dry-run body included); an MCP adapter carries them only when `GEPETTO_MCP_DEBUG` is on. The Router sets the requested `path` on every single-path read result that omits it (`operation_router._execute_read`), so neither adapter adds it.

### Per-tool result

| Tool | Fields (besides `status`) | Reasons it can emit (tool stage) |
|------|---------------------------|----------------------------------|
| `access_read` | `content, lines_returned, total_lines, file_sha256, path` | `byte_limit` |
| `access_read_preview` | `content, lines_returned, total_lines, file_sha256` (always `null`), `path` | `line_window`, `byte_limit` |
| `access_read_tail` | `content, lines_returned, total_lines, file_sha256` (always `null`), `path` | `line_window`, `byte_limit` |
| `access_read_range` | `content, lines_returned, total_lines, file_sha256, path` | `line_window`, `byte_limit` |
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
- A symlinked or junction directory is listed but never opened (no `children` key): its target may lie outside the client root.

### Search

- Directories in `DEFAULT_EXCLUDED_DIRS` are not walked, nor are symlinked or junction directories.
- `files_skipped` counts files the search could not cover: larger than 1 MiB, unstat-able, binary (NUL byte in the first 1024 bytes), or unreadable at open. It is coverage information, not a cut, and records no event: `files_skipped > 0` means coverage of those files is unknown, never that the result is complete for them. `files_searched` counts only files whose content was actually scanned, so `files_searched + files_skipped` = the files considered after `file_pattern` and exclusion filtering (up to the point a cut stopped the walk).
- `total_matches` is the exact total only when the search finished within `max_results` (`total_matches_known: true`); on a cut it is `null` with `total_matches_known: false` — the service never walks past the cap to count.

### Find

- `result_limit` needs an N+1 match: the walk continues past N until it finds one more match, which is not returned. `scanned_entries` counts the entries actually scanned, the proof entry included, so it can exceed what the returned matches alone would need.
- The depth limit is fixed (`bounds.MAX_DEPTH[1]` = 10), not a parameter. The scan ceiling is `MAX_SCANNED_ENTRIES` (1000, env `GEPETTO_FIND_MAX_SCANNED_ENTRIES`).
- Symlinks and junctions are never followed. Directories in `DEFAULT_EXCLUDED_DIRS` are neither matched nor traversed.

### Read range past EOF

A range reaching past EOF is not a reduction: lines that do not exist were never available. `lines_returned` counts the existing lines delivered (0 when `start` is past EOF) and `total_lines` is the file's line count.

### read_multi

Preview mode routes each path as `read_preview`. `full=true` runs a fail-fast batch pre-flight against `BATCH_BYTE_CEILING` (64 MiB, env `GEPETTO_BATCH_BYTE_CEILING`) and rejects the whole call when it would exceed it (HTTP 413; a denied path → 403) before reading any byte; otherwise each path is read whole. A missing or denied file is a per-entry failure.

---

## State

**DB:** SQLite `<data_dir>\access\access.db` on the state root (`state_root.store_dir("access")`; productive `<StateRoot>\access\`, dev lane `<BundleRoot>\var\data\access\`), resolved via `DEFAULT_DB_REGISTRY["access"].db_path` (ACID, multi-process safe). `AccessService(data_dir=...)` is the one override; it redirects `access.db` and `pending_payloads/` together  
**Writers:** the Access HTTP service, every MCP adapter process (one per MCP client, unmanaged; the `--http` origin included) and M2 (`execution_results`, through `caller_gate.access_db_path()`). Startup pending-store maintenance (stale-approved reconciliation, orphan-payload sweep) runs only in the HTTP service (`run_startup_maintenance=True`), never in an MCP adapter, so the payload directory has one maintenance owner  
**Productive-state guard:** every state path (access.db, governance.db, `pending_payloads/`) is admitted through `persistence.state_root.admit_state_path` before anything is written, and every access connection is opened the same way. Code other than the active production release is refused `NOT_PRODUCTION_ROOT`; an absent productive access.db is `STORE_MISSING`, never created at start (`restore --db access --snapshot <path>`; Access has no recovery arm)  
**Governance DB:** SQLite `<data_dir>\governance\governance.db` (productive `<StateRoot>\governance\`) — single source of truth for client slots, identity, capability grants (`grants`), workspace_root, governance_authorized, visible_in_ui.  
**Sessions:** SQLite-backed in `access.db` (active sessions + workspace_root_revision)  
**Session Requests:** SQLite-backed in `access.db` (pending approval requests from external clients)  
**Pending Writes:** SQLite-backed in `access.db` (table `pending_writes`) + payload files (see below)  
**Pending Payloads:** `<data_dir>\access\pending_payloads\req_*.txt` (beside `access.db`; `db_registry.access_payload_dir`) (temp files, cleaned on every terminal state — rejected/expired/executed/failed)  
**Configuration boundary:** no Access-local runtime config file and no local MainHost topology authority. Network topology is a typed projection of canonical `Gepetto.config`; invalid/missing config and campaign-fingerprint mismatch fail startup. Identity/auth/workspace comes from `governance.db`; timing defaults are Access/M² code contracts. Registered process-boundary ENV supplies MCP identity/debug and safety ceilings; it does not redefine shared runtime topology.

**SQLite Tables (access.db, migrations `Gepetto/EC/file_service/migrations/`):**
- `sessions`: client_id (PK), session_id, workspace_root_revision, started_at, last_activity, expires_at — a row is an active session; there is no status column
- `session_requests`: client_id (PK), requested_at, source_ip, scopes, reason, status (pending/approved/denied/expired)
- `executed_requests`: request_id, client_id, action, executed_at, result
- `workspace_config`: key-value store (root_revision)
- `pending_writes`: request_id, client_id, action, path, payload_hash, payload_bytes, preview, target_pre_hash, status (pending/approved/rejected/expired/executed/failed), created_at, expires_at, resolved_at/by, result_json, client_root_at_request, plus the move columns (destination path, overwrite, source/destination file identity). State-machine integrity via SQL CHECK + transactional row-count.
- `execution_results`: client_slot + correlation_id (PK), kind (worker/chat), status (pending/completed), payload_json, created_at, expires_at — written by M2, not by this service

**SQLite Tables (governance.db) — owned by MK, read by S1:**
- `clients`: client_id (the slot id), display_name, client_type, client_kind, visible_in_ui, grants (JSON `{cluster: {kind: mode}}`), workspace_root, worker/governance/registry authorization flags. `client_kind` ∈ `internal`/`external` and must match the id prefix (`internal_*` / `external_*`, SQL CHECK).
- `client_bindings`: the identity bindings the auth gate resolves (`ip_allowlist`, `process_anchor`).
- See MK Governance Fact Sheet for full schema and tooling (GovernanceTooling is the sole writer).

---

## Config

### Clients (`MK/governance.db.clients`)

Client slots are rows in `governance.db` on the state root (`<data_dir>\governance\`). The portable seed holds only `internal_0` (the Bootstrap-Admin); the rest of the roster is created by `python -m Gepetto.MK.governance apply-topology` from the machine-local `client_topology.local.json` and `MK/governance/authz_manifest.json`. The manifest's roles are `internal_0` (required; governance + registry), `internal_2` (worker) and `external_2`, and it is the only grant step. Per-slot configuration is mutable via `/ops/clients/{slot_id}/grants` (PUT / DELETE) for capability grants and `/ops/clients/{slot_id}/workspace_root` (PUT) for workspace root.

| Slot ID | Kind | Typical Use |
|---------|------|-------------|
| `external_1` | `external` | Claude Desktop (MCP) |
| `external_2` | `external` | ChatGPT Desktop (MCP) |
| `external_3` | `external` | Grok (MCP over HTTP; the only slot the `--http` origin serves) |
| `internal_0` | `internal` | Gepetto UI (governance operator; `governance_authorized`, `registry_authorized`, not a worker) |
| `internal_1` | `internal` | Reserved |
| `internal_2` | `internal` | Spark LLMs (HTTP; the worker slot) |
| `internal_3` | `internal` | Reserved (internal client) |

Per-slot governance read from `governance.db.clients`:
- `grants` (`{cluster: {kind: mode}}`) — what the slot may do and how it is authorized. Mode `auto` = no approval step; `session` = an operator-approved read session; `confirmation` = each request is approved by an operator. An absent cluster/kind is "not granted" (`capability_not_granted`). Default for a new slot: `{"file_access": {"read": "session", "write": "confirmation"}}`
- `workspace_root` (str, nullable) — per-client filesystem root; there is no global fallback root
- `governance_authorized` (bool) — enables Ops endpoints (`/ops/*`) for this slot
- `visible_in_ui` (bool) — controls visibility in Governance Panel

Grants and roots are mutated through `GovernanceTooling` (the sole writer for governance.db; `set_grant` / `revoke_grant`) — via the `/ops/clients/*` endpoints or the MK admin CLI. Changes apply to new operations only.

### Configuration Sources

There is no Access-local runtime config file. Access still has legitimate
domain-local and process-boundary configuration; every value has one named
owner:

| Value | Owner |
|-------|-------|
| Access host/port | typed `load_config().services.access`; source precedence remains base → local → registered ENV |
| Client identity, auth, per-slot `workspace_root` | `governance.db` (`clients`, `client_bindings`) |
| Session TTL (240 min) | `Gepetto.M2.identity.session_manager.DEFAULT_SESSION_TIMEOUT_MINUTES` (the `SessionManager` `timeout_minutes` default) |
| Confirmation timeout (60 min) | `Gepetto.M2.flow.confirmation_hub.DEFAULT_CONFIRMATION_TIMEOUT_MINUTES` |
| Stale-approved grace (300 s) | `Gepetto.EC.file_service.pending_maintenance.DEFAULT_STALE_APPROVED_GRACE_SECONDS` |
| Default traversal exclusions | `Gepetto.EC.contracts.domains.fileops.DEFAULT_EXCLUDED_DIRS` (Catalog default and all three walks derive from it) |

| Process/domain input | Owner and lifetime |
|-------|-------|
| `GEPETTO_FIND_MAX_SCANNED_ENTRIES`, `GEPETTO_READ_BYTE_CEILING`, `GEPETTO_BATCH_BYTE_CEILING` | Access-owned safety ceilings, registered as `PROCESS_BOUNDARY`; parsed once when `bounds` imports, invalid/empty integer text fails import |
| `GEPETTO_MCP_DEBUG` | MCP-adapter diagnostic switch, registered as `PROCESS_BOUNDARY`; read once per adapter construction and true only for `1/true/yes/on` |
| `ACCESS_CLIENT_ID` | MCP process identity slot, registered as `PROCESS_BOUNDARY`; stdio: required, missing/empty fails adapter startup; `--http`: optional, anything but `external_3` refuses the start |
| `ACCESS_ADAPTER_ANCHOR` | External-client process binding, registered as `PROCESS_BOUNDARY`, read once in `mcp_adapter.process_anchor_from_env` for both transports; missing/mismatch fails identity closed (`--http`: refusal `anchor` before bind) |
| `config/claude_desktop_mcp.json.template` | Host-launch template for machine-local MCP client configuration; not an Access runtime config source |
| `mcp_http.local.json` (instance dir; template `config/mcp_http.local.json.template`) | The `--http` origin's endpoint and Access policy, read only by `mcp_http_config.load_mcp_http_config`; no other service reads it |
| `AccessService(config_dir=..., mk_db_path=..., data_dir=...)` | Dependency-injection seams for tests; none loads a config file. `data_dir` relocates the access data tree (`access.db` + `pending_payloads/`); `config_dir` does **not** imply it. `mk_db_path` points at a governance.db. Each accepts a `str` or a `Path`; `None` — the default — means the state-root location. `create_app(config_dir, mk_db_path, *, data_dir)` takes the same three, same meaning. |

The bind is `services.access.host` — `127.0.0.1` in `config/runtime.json`. Config does not restrict the Access host the way it pins Router and Caddy to loopback.

**Ports** (`services.access.port`): production 8100 (the `runtime.json` default), Lane 1 18100, Lane 2 28100 (each lane's `Gepetto\config\runtime.local.json`).

Ops routes (`/ops/*`) are mounted unconditionally. Authorization is enforced per request.

**Identity/auth:** the auth gate resolves identity from `governance.db` `client_bindings` (internal = `ip_allowlist`, external/MCP = `process_anchor` via `ACCESS_ADAPTER_ANCHOR`). Provision via `python -m Gepetto.MK.governance apply-topology`.

---

## Decision Flow

```
Request -> OperationRouter.route_capability(client_id, action, params, channel)
           (file actions -> route_read / route_write; other actions -> generic route, auto grants only)
  1. gate.precheck     M² CapabilityGate: identity, cluster/kind, grant mode
  2. executor.prepare  EC FileActionExecutor: containment, existence/type
  3. gate.authorize    M² CapabilityGate: session / confirmation / auto
  4. executor.execute  EC FileActionExecutor (or the Hub stages a pending record)
```

**1. Precheck (M² `CapabilityGate.precheck`).** The gate resolves the client from `governance.db` (unknown slot -> `unknown_client`, unoccupied slot -> `unoccupied_slot`, no root -> `no_workspace_assigned`), maps the action to its cluster (catalog manifest) and kind (`REGISTRY`), and looks up `grants[cluster][kind]`. No grant -> denied `capability_not_granted`. A two-path action (`move`) is only prechecked with both endpoints. Nothing is created or written in this step.

**2. Prepare (EC `FileActionExecutor.prepare`).** The executor resolves the path(s) against the client's root from the precheck and checks containment, existence and type: outside the root -> `workspace_boundary_violation`, missing -> `file_not_found`, wrong type -> `is_directory` / `not_a_directory` / `not_a_file`; `move` checks both endpoints in one plan. A refusal here ends the request — in particular no session request is ever created for a path that would not be served (existence before the session gate).

**3. Authorize (M² `CapabilityGate.authorize`).** The grant mode decides: `auto` -> a `Permit` (writes: `write_auto_approved`); `session` -> an active session is refreshed, otherwise a session request is created and the caller gets `session_required` (a recent operator denial answers `session_request_recently_denied`); `confirmation` -> `GatePending`. The Permit carries the client's current limits and root. The same gate re-enters for an operator approval (`PendingRef`), a read-session grant (`SessionGrantRef`) and every poll (`PollRef`, ownership first).

**4. Execute (EC `FileActionExecutor.execute` / ConfirmationHub).** A `Permit` executes under its root and limits; `GatePending` stages the request in the ConfirmationHub (`pending_confirmation`, same record shape as before) and the operator's later approval re-authorizes through the gate before the `WriteExecutor` runs it, after the drift-gate compared the request's root with the gate's current one. `read_multi` runs one precheck and one authorize for the batch and steps 2/4 per path.

There is a single decision path (the gate) and a single execution seam (the `file_access` executor registry, required at composition). `access_service.py` holds facts and orchestration only.

### Governed Observer actions: `observer_control` (BL-192 AP-6b)

The Os page reaches the Observer only through S1, never through `/m2` and never browser → Observer: operator route → capability gate with the MK system permission → the `observer_control` executor → the Observer's control pipe.

- **Routes** (`adapters/http_endpoints_ops_observer.py`, mounted in both HTTP apps):
  - `POST /ops/observer/request-scan`, body `{scope, mode}`;
  - `POST /ops/observer/configure-schedule`, body `{scope, cadence[, guard]}`.

  Each runs the operator check first (`extract_and_validate_ops_client`: identity, binding, `governance_authorized`). It then passes the JSON body (≤ 4096 bytes, one object) as the payload to `route_capability` (precheck, `prepare`, `authorize`, `execute`), in a worker thread (`asyncio.to_thread`).
- **Answer:** `ObserverActionResponse` (`dtos/ui/observer.py`), always all ten keys: `status`, `outcome`, `targets`, `instance`, `start_id`, `action_id`, `failure`, `reason`, `detail`, `failure_class`. The body's `status` decides:

  | `status` | HTTP | Meaning |
  |---|---|---|
  | `success` | 200 | `outcome` `QUEUED`/`SCHEDULED`/`RECOVERED`, `targets` |
  | `refused` | 200 | `failure` one of the five executor reasons below; `reason`/`detail` the Observer's when given; an invalid body or payload is `observer_request_invalid` with `detail`, nothing sent |
  | `denied` | 403 | the gate's `reason` (`cluster_not_granted`, `no_workspace_assigned`, …); the operator check's own 403 (`not_governance_authorized`) keeps its existing shape |
  | `error` | 409/503/500 | `failure_class`: `unsupported_action` (the grant's mode is not `auto`), `s1_unavailable`, anything else |

- **Composition** (`adapters/http_adapter.compose_http_router`): the HTTP composition registers the executor (Caddy port from the typed config) and injects its kinds (`ACTION_KINDS`: one kind per action, `request_scan` and `configure_schedule`) through `OperationRouter.compose(..., extra_action_kinds=)`. The MCP composition gets neither, so MCP decides these actions `unknown_action`.
- **Exposure:** the catalog entries are on no channel (MCP and Worker: `not-exposed`) and have no fileops route; HTTP exposure is `operator-route`.
- **Permission:** `observer_control` is an MK system permission (BL-194): `internal_0` may run `request_scan` and `configure_schedule` (`auto`) on the HTTP channel. The gate decides from the MK declaration only. A stored `clients.grants` entry, such as the one the seed still writes, neither allows nor denies. The cluster is not in `grant_vocabulary`, so `/ops/clients` grant writes for it answer 400 `undeclared_cluster`.
- **Served policy state** (BL-194 B0-3): GET `/ops/clients` carries `system_policy` (`SystemPolicyDTO`, `dtos/ui/governance.py`): `{available, reason}` only, filled from `OperationRouter.system_policy()` (the gate's own state, no store read). Available: `reason` `null` (`tests/test_observer_control_governed.py` `test_ops_clients_serves_the_system_policy_of_the_mk_declaration`). Unreadable or invalid declaration (an empty one included): `available` false, `reason` the gate's failed check (the text it logs at composition); the DTO refuses any other combination and any extra field (`test_ops_clients_shows_the_fail_closed_policy_with_the_gate_reason`, `tests/test_dtos_ui_governance_responses.py` `TestSystemPolicyDTO`). The system-managed clusters are not served; internal system permissions are displayed nowhere. The one reader is the Os Actions bell (the UI's status summary), which warns while it is unavailable. `grant_vocabulary` never carries a system cluster: the gate builds it from `grantable_clusters()` (pinned by `test_the_operator_permission_is_policy_not_grant_vocabulary` and the HTTP body checks here, and `M2/policy/tests/test_capability_gate.py`). `clients[].grants` stays the raw stored row (an inert `observer_control` entry included); the UI renders grant groups from `grant_vocabulary` only. `internal_0` is served `visible_in_ui: false`.

**The executor** (`observer_control_executor.py`, `ObserverControlExecutor`):

- **Actions** (generic route, `auto` only): `request_scan` `{scope, mode}` and `configure_schedule` `{scope, cadence[, guard]}`.
  - `scope` is `production|lane_1|lane_2|development|all` (`development` = both lanes, `all` = every configured environment of the Observer; passed unchanged, the Observer resolves the targets, WO-7-F), `mode` is `normal|recovery`, `cadence` is `No|Daily|Weekly|Monthly`, and `guard` is ≤ 64 printable ASCII (empty = every world).
  - `prepare` refuses anything else, an instance id included, as `observer_request_invalid`.
- **Binding**, on every `execute`; the caller never names an instance:
  1. Observer port = `services.caddy.port` (passed at construction) + `OS_PORT_OFFSET` (820, pinned to the Observer's Rust constant by a contract test).
  2. `GET http://127.0.0.1:<port>/health` with a fresh `X-Epoptis-Nonce`. It proceeds only when the nonce is echoed and `origin == http://127.0.0.1:<caddy port>`, and takes `start_id` and `control` from that answer only.
  3. One pipe request with a fresh `action_id` (`s1-<24 hex>`). The answer must carry the same `action_id` and `start_id`. The request is sent once; only opening a busy pipe is retried.
- **Results:**

  | Situation | Result |
  |---|---|
  | `QUEUED`, `SCHEDULED`, `RECOVERED` | success, payload `{outcome, instance, start_id, action_id, targets}` |
  | Observer `BUSY` | `observer_busy` `{reason, detail}` |
  | Observer `REFUSED` | `observer_refused` `{reason, detail}` |
  | `/health` unreachable or timed out; pipe absent, busy past its wait, broken, no or incomplete answer; another `action_id` or an unexpected outcome | `observer_unavailable` `{detail}` |
  | nonce not echoed, foreign origin, non-200 or no `start_id`/`control` in `/health`; another `start_id` on the pipe | `observer_wrong_instance` `{detail}` |

- **Limits:** `/health` 2 s, busy pipe 2 s, pipe answer 15 s (the Observer bounds its own answer at 10 s), line ≤ 4096 bytes. A timed-out read is cancelled with `CancelSynchronousIo`.
- **Threading:** `execute` is synchronous and holds no shared state. A route on the event loop must call it in a worker thread (`asyncio.to_thread`, as `adapters/mcp_http_auth.py` does), so the bounded waits never stall other requests.

---

## Dependencies

**Runtime:** Python 3.14 (`>=3.14,<3.15`), FastAPI 0.118.3+, FastMCP 4.0.3+ (<5), uvicorn 0.38+ (the `--http` origin), Pydantic 2.12+ (root `pyproject.toml`)  
**Requires:** MK Governance (governance.db read via MKStore); for the `--http` origin, Cloudflare Access (assertion and JWKS) and the operator's tunnel  
**Used By:** Claude Desktop (MCP stdio), ChatGPT Desktop (MCP stdio), Grok (MCP over HTTP), Spark LLMs (HTTP via S5), Gepetto UI (HTTP), MK Admin CLI

---

## Invariants

- Every routed action MUST pass `gate.precheck` -> `prepare` -> `gate.authorize` -> `execute`; the decision MUST be deterministic given the inputs and governance.db/access.db state
- The session gate MUST apply only to a kind granted in `session` mode; it MUST NOT affect a kind granted `auto` or `confirmation`
- Per-slot grants and `workspace_root` are read from `governance.db.clients` on every request (precheck and again at authorize)
- Containment/existence checks (prepare) MUST occur BEFORE authorize (prevents spurious session requests)
- A write kind granted `confirmation` MUST produce pending_confirmation; granted `auto` MUST execute directly; not granted MUST be denied `capability_not_granted`
- An operator approval, a read-session grant and a poll MUST re-enter the gate (`PendingRef` / `SessionGrantRef` / `PollRef`)
- Workspace root change via `/ops/clients/{slot_id}/workspace_root` MUST scope side-effects to that slot only: increment root_revision, revoke that slot's session, reject that slot's pending writes, cancel that slot's pending session request
- Per-client `workspace_root` has no global fallback; there is no service-wide root
- `GovernanceTooling` MUST be the sole writer to `governance.db`; all other code (including S1) reads via `MKStore`
- Audit log MUST be append-only; MCP MUST NOT write to stdout
- The `--http` origin MUST serve only `external_3`, admit only `/mcp`, and pass a request on only with a verified Access assertion for the configured principal and a resolving `external_3` binding, checked on every request; every start refusal MUST precede the bind
- HTTP MUST answer only the local host names (BL-194 B0-2, DNS rebinding): `LocalHostGuard`, the one implementation in `Gepetto.EC.contracts.local_host` that Router, Workerbee and M2 apply too, is the outermost layer of the module-level `app` and admits a request only when the host part of its single `Host` header is exactly `127.0.0.1`, `localhost` or `[::1]` (case-insensitive, any port). A foreign name gets 421 `{"status": "denied", "reason": "host_not_allowed", "host": <received>, "allowed_hosts": ["127.0.0.1", "localhost", "[::1]"]}`; a missing, repeated or malformed `Host` gets 400 with reason `host_invalid`. Every path is guarded, `/health` included. The names are a constant (`ALLOWED_HOST_NAMES`), with no configuration. Only the in-process test factory `create_app()` also admits the FastAPI TestClient host `testserver` (`test_host=TEST_CLIENT_HOST`); it is never listed and never served on a socket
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

- **Reads granted in `session` mode** → first request creates a session REQUEST → governance-authorized operator approves via `/ops/sessions/requests/approve` (re-checked by the gate) → Session active
- **Writes granted in `confirmation` mode** → write/append/edit/delete go through ConfirmationHub regardless of channel (MCP or HTTP); the approval re-authorizes through the gate, so a grant revoked meanwhile rejects the request (`capability_not_granted`)
- **Not granted ≠ needs approval** → a missing grant is a denial (`capability_not_granted`), never a pending request
- **Edit dry_run is free** → No confirmation needed, returns diff preview
- **Delete is files only** → Directory delete = denied
- **Per-slot `workspace_root` scoping** → Each slot has its own root; there is no global fallback root
- **Workspace root change is per-slot, not global** → Only the target slot's session/pending state is invalidated; other slots untouched
- **Existence checks BEFORE session gate** → Read non-existent file = denied (no session request)
- **IP whitelist strict** → HTTP requests from unlisted IPs = 403; a request with no resolvable peer address is denied the same way, not served and not crashed on
- **Append requires existing file** → Append to non-existent file = denied
- **Ops endpoints require `governance_authorized`** → Layer 3 check in `extract_and_validate_ops_client`; not all slots may access `/ops/*`
- **MCP clients bind a wrapper, never the module** → production: command `<ProdRoot>\os.cmd`, args `["mcp"]` (the forwarder sets `GEPETTO_INSTANCE_DIR` and `OS_ORGANISM_INSTANCE_DIR` to `<ProdRoot>\instance` and runs `current\bin\os-mcp.cmd`, i.e. the release's own interpreter and code; an activate needs no client edit; a release without `bin\os-mcp.cmd` is reached through `<ProdRoot>\gepetto.cmd mcp`, BL-205); a dev lane: `<lane root>\bin\os-mcp.cmd` without args (the pass-through `<lane root>\Gepetto\bin\gepetto-mcp.cmd` reaches the same entry). The entry ends in `python -m Gepetto.EC.file_service.adapters.mcp_adapter` with `PYTHONPATH` = its own root; the client sets `ACCESS_CLIENT_ID=<slot_id>` (and `ACCESS_ADAPTER_ANCHOR`). Template: `config/claude_desktop_mcp.json.template`. The adapter is an unmanaged writer of `access.db`, outside the services the bootstrap manages: the MCP client spawns it and `gepetto stop` does not end it — close the MCP clients before any store copy or restore
- **The `--http` origin is unmanaged too** → started by the operator, not by the bootstrap; `gepetto stop` does not end it, and it writes `access.db` like any MCP adapter. It runs no startup pending-store maintenance (`run_startup_maintenance=False`, as every MCP origin). Stop it before any store copy or restore, and before a dev gate run (its WAL sidecars on the dev stores trip the dev-store guard)
- **No listening origin, no route** → with the origin stopped, the tunnel stays up and the public hostname answers 502; nothing in the repository starts it
- **Unknown request fields are ignored** → e.g. `max_entries` sent to `/access_tree` is dropped silently (200); the tree cap stays 1000
- **`file_sha256` on preview/tail is `null`** → only a whole read or a range read yields the edit operand

---

## Test/Smoke

```powershell
# Module test suite (component-scoped, a dev lane)
cd <lane root>
$env:PYTHONPATH = "<lane root>"
.\.venv\Scripts\python.exe -m pytest Gepetto\EC\file_service -q

# HTTP smoke tests -- port per instance: production 8100 (<ProdRoot>\instance\runtime.local.json),
# Lane 1 18100, Lane 2 28100 (<lane root>\Gepetto\config\runtime.local.json); 8100 shown
curl.exe -s http://127.0.0.1:8100/health | python -m json.tool
curl.exe -s -H "X-Access-Client-Id: internal_0" http://127.0.0.1:8100/ops/clients | python -m json.tool
curl.exe -s -X POST -H "Content-Type: application/json" -H "X-Access-Client-Id: internal_0" -d '{"path": "Gepetto"}' http://127.0.0.1:8100/access_list | python -m json.tool
```
Plan-bound gates and basetemp authority: master.md §6. Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3 full run; T1/T2 plans deselect them. A manual run like the one above includes them.

---

## Directory Structure

```
Gepetto/EC/file_service/                # S1: File Operations
├── access_service.py                   # Composition: stores, Hub, FileOperations, WriteExecutor, file_access registry (facts only)
├── file_action_executor.py             # FileActionExecutor: prepare (containment) + execute; registry builder
├── observer_control_executor.py        # ObserverControlExecutor (observer_control; HTTP composition only)
├── file_ops.py                         # File operations + limits + edit logic + reduction events
├── bounds.py                           # Catalog bounds re-export + process-boundary safety ceilings
├── write_executor.py                   # Write/append/edit/delete execution
├── path_resolver.py                    # Per-client boundary + requested path → resolved path
├── identity_resolver.py                # client_id + presented anchor → governance.db client_bindings
├── pending_maintenance.py              # Startup pending-store maintenance (HTTP service only)
├── test_support.py                     # Public test-support helpers
├── migrations/                         # access.db schema (001–006, Persistence framework)
├── adapters/
│   ├── mcp_adapter.py                  # MCP (FastMCP) — 17 tools (14 generated, 3 explicit); stdio, or --http → mcp_http_entry
│   ├── mcp_http_entry.py               # --http origin: argv/mode/store checks, guarded app, uvicorn serve
│   ├── mcp_http_auth.py                # CloudflareMcpGuard + CloudflarePolicy (Access assertion, claims, binding)
│   ├── mcp_http_config.py              # mcp_http.local.json loader (McpHttpEndpoint, McpHttpConfigError)
│   ├── http_adapter.py                 # FastAPI (services.access.port: prod 8100 / L1 18100 / L2 28100) — app + middleware
│   ├── http_common.py                  # Shared HTTP helpers (extract_client_id, gate-backed identity/ops authz, routed → HTTP)
│   ├── http_deps.py                    # FastAPI dependency injection
│   ├── http_endpoints_fileops.py       # /access_* endpoints (16: 14 generated, 2 explicit)
│   ├── http_endpoints_ops_pending.py   # /ops/pending/* (4 endpoints)
│   ├── http_endpoints_ops_sessions.py  # /ops/sessions/* (6 endpoints, incl. worker-self /self/poll)
│   ├── http_endpoints_ops_clients.py   # /ops/clients/* (5 endpoints: list, grant set/revoke, workspace_root + preview)
│   └── http_endpoints_ops_observer.py  # /ops/observer/* (2 endpoints: request-scan, configure-schedule; BL-192 AP-6b)
├── dtos/
│   └── ui/
│       ├── governance.py               # GovernanceClientDTO + GrantVocabularyDTO + SystemPolicyDTO + GrantChangeEcho + response wrappers for /ops/clients/*
│       ├── observer.py                 # ObserverActionResponse for /ops/observer/*
│       └── sessions.py                 # PendingRequestDTO + ActiveSessionDTO + 11 response wrappers for /ops/pending/* and /ops/sessions/*
├── config/
│   ├── claude_desktop_mcp.json.template
│   └── mcp_http.local.json.template    # the --http origin's endpoint (copy into the instance dir)
└── tests/
```

The candidate provisioning tool for the `--http` origin lives outside this tree: `tools/provision_mcp_http_candidate.py`.

`access.db` and `pending_payloads/` are not in this tree: they live on the state root (see State). A `data/` directory here is gitignored and read by nothing.

The reduction contract (`ReductionEvent`, vocabulary, `DEFAULT_EXCLUDED_DIRS`) lives in `Gepetto/EC/contracts/domains/fileops.py`. **Governance layer:** `M2/` (SessionManager, ConfirmationHub, OperationRouter) and `MK/governance/` (MKStore, GovernanceTooling, governance.db) are separate components — see the M² and MK Governance Fact Sheets.

---

**Maintainer:** Mirko Kubin  
**Contributors:** ChatGPT (Triangle Review), Claude (Implementation), Gemini (Review)
