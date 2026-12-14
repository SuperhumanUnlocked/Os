# Access Service — Fact Sheet

**Component:** `os_organism.EC.file_service` (S1, the Access Service): governed filesystem access for
MCP clients (Claude Desktop, ChatGPT Desktop, Grok), the Spark Worker (HTTP) and the Workbench UI,
plus the operator (`/ops/*`) surface.

Owners this document points to instead of restating:

| Topic | Canonical source |
|---|---|
| Capability gate, `OperationRouter`, SessionManager, ConfirmationHub | `os_organism/M2/FACT_SHEET.md` (*Authority boundaries*), `os_organism/M2/policy/FACT_SHEET.md` |
| `governance.db` schema, roster, system permissions, `GovernanceTooling`, MK CLI | `os_organism/MK/governance/FACT_SHEET.md` (*Client Roster*, *Client Schema*, *Operator CLI*) |
| Tool arguments, defaults, bounds, descriptions | `os_organism/EC/contracts/tool_catalog.py` |
| Reduction vocabulary (`ReductionEvent`, `DEFAULT_EXCLUDED_DIRS`) | `os_organism/EC/contracts/domains/fileops.py` |
| Lifecycle (`os.cmd start/stop`), wrappers, panes | `os_organism/EC/bootstrap/FACT_SHEET.md` |
| Store snapshot / restore / recover | `os_organism/persistence/FACT_SHEET.md` (*CLI*, *Restore — operator rollback*) |
| UI reading of `/ops/clients` | `os_organism/EC/ui/FACT_SHEET.md` §6 *Header status* |

---

## 1. Start and stop

| Origin | Started by | Managed by `os stop`? | Writes `access.db` |
|---|---|---|---|
| HTTP service (`python -m os_organism.EC.file_service.adapters.http_adapter`, `services.access.port`) | the bootstrap campaign (`<ProdRoot>\os.cmd start`, dev `<LaneRoot>\bin\os.cmd start`); health probe `GET /health` | yes | yes; the only origin that runs startup pending-store maintenance |
| MCP stdio adapter (one process per MCP client) | the MCP client (Claude/ChatGPT Desktop) | **no** | yes |
| MCP over HTTP (`--http`, slot `external_3`) | the operator, by hand | **no** | yes |

**MCP client binding.** Clients bind a wrapper, never the module. Production: command
`<ProdRoot>\os.cmd`, args `["mcp"]` (the forwarder sets `GEPETTO_INSTANCE_DIR` and
`OS_ORGANISM_INSTANCE_DIR` to `<ProdRoot>\instance` and runs `current\bin\os-mcp.cmd`, so an activate
or switch-back needs no client edit; the legacy `gepetto.cmd mcp` is retired). Dev lane:
`<LaneRoot>\bin\os-mcp.cmd` without args. The entry runs
`python -P -m os_organism.EC.file_service.adapters.mcp_adapter` with the release's own interpreter
and `PYTHONPATH` = its root. The client sets `ACCESS_CLIENT_ID=<slot_id>` and
`ACCESS_ADAPTER_ANCHOR`. Template (with the real Claude Desktop config location):
`os_organism/EC/file_service/config/claude_desktop_mcp.json.template`. MCP never writes to stdout.

**Unmanaged writers — shut them down before any store operation.** Before a store copy, snapshot
restore, migration or a dev gate run: close every MCP client (Claude Desktop, ChatGPT Desktop) and
stop the `--http` origin, then `os.cmd stop`. `restore` refuses while any process holds the DB; during a dev gate, a
running writer changes the lane's `os_organism/**/data` stores, which the DevInfra gate's state
bracket reports as drift. With the `--http` origin
stopped, the Cloudflare tunnel stays up and the public hostname answers 502; nothing in the
repository starts the origin.

---

## 2. Tools and HTTP endpoints

17 MCP tools; 16 of them are also HTTP `POST /<tool>` endpoints (`access_poll` is MCP-only; HTTP
clients poll `/ops/pending`). Arguments and defaults: Tool Catalog. Read bodies: §4.

| Tool | Args (catalog defaults) | Kind |
|---|---|---|
| `access_read` | `path` | read |
| `access_read_preview` / `access_read_tail` | `path, lines=80` | read |
| `access_read_range` | `path, start, end` | read |
| `access_read_multi` | `paths[], lines=80, full=false` | read |
| `access_list` | `path` | read |
| `access_tree` | `path=".", max_depth=3, exclude_patterns=DEFAULT_EXCLUDED_DIRS` | read |
| `access_search_content` | `query, path=".", file_pattern="*", max_results=20, context_lines=2` | read |
| `access_find` | `path=".", pattern="*", type="any", max_results=20` | read |
| `access_stat` | `path` → `{path, exists, type, size_bytes, modified_at}` | read |
| `access_poll` | `request_id` (MCP only) | — |
| `access_write` / `access_append` | `path, content` | write |
| `access_edit` | `path, edits[{old_text, new_text}], dry_run=false` | write |
| `access_edit_range` | `path, start, end, replacement, base_sha256, dry_run=false` | write |
| `access_move` | `source_path, destination_path, overwrite=false, dry_run=false` | write |
| `access_delete` | `path` (files only) | write |

`context_lines` and `exclude_patterns` exist on MCP and HTTP, not on the Worker channel.

**Identity header (HTTP):** `X-Access-Client-Id: <slot_id>` (fallback `X-Client-Id`).

**Generated vs explicit.** On each adapter every tool is exactly once *generated* (14 per adapter,
from the catalog manifest: HTTP `build_router()` adds one POST route per `http_endpoint` over
`STANDARD_REQUEST_MODELS`; MCP binds `handle_<action>`) or *explicit* (`EXPLICIT_HANDLERS`: MCP
`access_edit`, `access_read_multi`, `access_poll`; HTTP `access_edit`, `access_read_multi`). All hand
validated arguments to `OperationRouter.route_capability`. Every MCP handler, wire or direct call,
validates through the tool's synthetic signature (same `ValidationError` FastMCP gives a wire call).

**HTTP answers** (`adapters/http_common.py`):

| Outcome | HTTP | Body |
|---|---|---|
| success | 200 | `{status: "success", ...}` |
| read `session_required` | 202 | session request created; operator must approve |
| write `pending_confirmation` | 202 | `{status, request_id, ...data, meta}` |
| `denied` | **403** | `{status: "denied", reason}` — every gate/containment refusal, including `file_not_found`, `workspace_boundary_violation`, `capability_not_granted` (anti-enumeration: never 404; key on `reason`) |
| `error` | per `REFUSAL_HTTP_STATUS` | `{status: "error", reason, failure_class}`; `reason` is the router's, else the class, else `operation_failed` |

`REFUSAL_HTTP_STATUS` (one table for file and generic capability routes, `refusal_http_status`):

| Failure class / refusal token | HTTP |
|---|---|
| `stale_base`, `mixed_newlines` | 409 |
| `invalid_range`, `edit_invalid`, `edit_validation_failed` | 422 |
| `s1_unavailable`, `hub_unavailable`, `hash_unavailable` | 503 |
| `unsupported_action` | 400 |
| anything else (unmapped = internal, never a silent 200) | 500 |

A request-model violation (e.g. `access_edit` with empty `edits`) is FastAPI 422 `{detail}`.
`read_multi` with `full=true` over `BATCH_BYTE_CEILING` is 413. Unknown request fields are dropped
silently on HTTP (e.g. `max_entries` on `/access_tree`, 200) but refused on MCP. Audit diagnostics
never reach an HTTP body.

**Channel differences** (HTTP vs MCP vs Worker) are pinned as today's behaviour, one test per pinned
row (R4–R28 subset plus the F165-07 status rows), by
`os_organism/EC/contracts/tests/test_transport_pins.py`.

---

## 3. MCP over HTTP (`--http` origin, Grok)

A loopback origin for exactly one slot, `external_3` (server-fixed, never request-supplied). Same
FastMCP server as stdio (`mcp_adapter.build_mcp_server`), served as streamable HTTP on exactly
`/mcp` (stateless, JSON responses, GET/POST/DELETE); one process, one uvicorn worker (h11, no
websockets, no proxy headers, no server header), logs to stderr only. `mcp_http_entry`,
`mcp_http_auth`, `mcp_http_config` load only in the `--http` branch; a stdio start never imports
them. Behind the guard, authorization is the ordinary decision flow (§5) on `external_3`'s grants.

**Start:** `bin\os-mcp.cmd --http [--candidate-state-root <root>]` with `ACCESS_ADAPTER_ANCHOR` set;
`ACCESS_CLIENT_ID` may be unset, and if set must be `external_3`.

| Store mode | Allowed from | Stores |
|---|---|---|
| no flag | the active production release only (`is_production_root()`) | canonical DbSpecs on the state root |
| `--candidate-state-root <root>` | a development checkout only | `<root>\governance\governance.db`, `<root>\access\access.db` (+ `pending_payloads\`); an invalid root never falls back to a DbSpec |

A candidate root is refused when relative, absent, not a directory, missing either store, with a
store path resolving outside itself, or under productive state — and when the configured instance
points at productive state.

**Candidate provisioning (dev only):**

```powershell
cd <LaneRoot>
.\.venv\Scripts\python.exe tools\provision_mcp_http_candidate.py <root> --anchor dummy-<8+ chars>
```

Creates, under an absent or empty absolute `<root>`: `governance\governance.db` with `external_3`
("Grok") active (file_access read=`session`, write=`confirmation`, workspace `<root>\workspace`, the
dummy anchor as `process_anchor`), `access\access.db` and `workspace\`. Refuses (`REFUSED: …`,
exit 2) outside a development checkout, a non-dummy anchor (`dummy-[A-Za-z0-9._-]{8,}`), a relative
or non-empty root, and productive state.

**Config:** `mcp_http.local.json` in the instance dir beside `runtime.local.json` (dev lane
`os_organism\config\`, gitignored; template `os_organism/EC/file_service/config/mcp_http.local.json.template`).
Closed, strict fields: `host` (exactly `127.0.0.1`), `port` (1–65535, not the port of a managed
service: access, router, m2, workerbee, caddy), `access_issuer` (`https://<team>.cloudflareaccess.com`,
bare origin), `access_audience` (Access application AUD tag), `principal_email`. No ENV override;
`load_config()` does not know the file, so a broken one refuses only this start:
`MCP_HTTP_CONFIG_REFUSED[<reason>]`, reason `runtime_config` | `missing` | `unreadable` |
`invalid_json` | `not_object` | `invalid_fields` | `port_collision`.

**Start refusals** — all before the socket is bound; stderr `FATAL: MCP_HTTP_START_REFUSED[<reason>]: <detail>`,
exit 2 (uvicorn's own bind failure exits 3):

| Reason | Cause |
|---|---|
| `argv` | `--http` missing, another argument, or `--candidate-state-root` without a value |
| `client_id` | `ACCESS_CLIENT_ID` set to a slot other than `external_3` |
| `anchor` | `ACCESS_ADAPTER_ANCHOR` unset or blank |
| `fastmcp_settings` | `FASTMCP_DEBUG` on, or the FastMCP server carrying its own auth |
| `config` | `mcp_http.local.json` refused (above) |
| `policy` | issuer, audience or email malformed |
| `mode` | no flag outside the active production release, or the flag outside a development checkout |
| `candidate_root` | candidate root refused (above) |
| `adapter` | the adapter could not be built on the selected stores |

**Guard (`CloudflareMcpGuard`, per request, in order):**

| Step | Check | Refusal |
|---|---|---|
| Shape | path exactly `/mcp`; GET, POST or DELETE | 404; 405 with `Allow: GET, POST, DELETE` |
| Assertion | exactly one `Cf-Access-Jwt-Assertion`, ≤ 8192 bytes, compact JWS, RS256 with exact issuer and audience against `<issuer>/cdn-cgi/access/certs` | 401 |
| Claims | `exp` future; `nbf` not future; `iat` ≤ 60 s ahead; `type` = `app`; `sub` non-empty; `iss`/`aud` rechecked | 401 |
| Principal | `email` claim, trimmed and lower-cased, equals `principal_email` | 403 |
| Binding | `resolve_identity(external_3, process anchor)` resolves | 403 (also on an MK read error) |

Refusal bodies are fixed (`{"error":"unauthorized"|"forbidden"|"not_found"|"method_not_allowed"}`,
`Cache-Control: no-store`), never echo the request; a websocket is closed 1008. No Host/Origin
allowlist: the assertion is the only admission evidence. No auth state is kept between requests, so a
deactivated client or binding is refused on its next request. The assertion, anchor and body are
never logged; the JWT verifier's logger is held at ERROR (its lines carry `sub`/`iss`/`aud`).

**Public route:** a Cloudflare Named Tunnel plus an Access application forward to the configured
loopback port; both are operator-owned outside every repository. The host-installed `cloudflared`
is observed by Epoptis dependency reporting.

---

## 4. Read result contract

Both adapters project the Router's one result with `project_status_body`
(`os_organism/M2/flow/surface_projection.py`). Audit diagnostics reach an MCP body only when
`OS_ORGANISM_MCP_DEBUG` is on, never an HTTP body. The Router sets `path` on every single-path read
(`operation_router._execute_read`).

| Tool | Fields besides `status` | Reduction reasons (stage `tool`) |
|---|---|---|
| `access_read` | `content, lines_returned, total_lines, file_sha256, path` | `byte_limit` |
| `access_read_preview` / `_tail` | same, `file_sha256` always `null` | `line_window`, `byte_limit` |
| `access_read_range` | `content, lines_returned, total_lines, file_sha256, path` | `line_window`, `byte_limit` |
| `access_read_multi` | `results[], total_requested, total_success`; each entry `status`, `path` + the preview body (`full=true`: the read body) or its failure body | per entry |
| `access_list` | `path, files[{name, path, type, size}], directories[{name, path, type}], total_items, returned_items` | `entry_limit` |
| `access_search_content` | `path, query, matches[{path, line_number, line_content, context_before, context_after}], match_count, files_searched, files_skipped, total_matches, total_matches_known` | `result_limit` |
| `access_tree` | `path, tree[{name, path, type, size (files), children (opened dirs)}], entry_count, max_depth, max_entries` | `depth_limit`, `entry_limit` |
| `access_find` | `path, pattern, type, matches[path], match_count, scanned_entries` | `depth_limit`, `scan_ceiling`, `result_limit` |

Only `access_read`, `access_read_range` (and `read_multi` entries with `full=true`) carry a sha — the
`base_sha256` operand of `access_edit_range`. Counts (`total_items`, `match_count`, `files_searched`,
…) are domain facts. `truncated`, `truncated_reason`, `truncation_marker` and search `has_more` no
longer exist; the only truncation contract is `reduction`.

**`reduction`:** `{"events": [...]}`, present **only when at least one event was recorded** (never
`null`, never empty), passed unchanged through Router, MCP and HTTP. Event fields: `stage` (`tool`
here; `worker` is the Worker's own cut, never on this wire), `reason`, optional `unit`, `limit`,
`delivered`, `available` (omitted when unknown, never `null`). Events are in cut order; facts only,
no continuation advice. An event requires evidence that eligible information was omitted:

| Reason | Unit · fields | Evidence |
|---|---|---|
| `line_window` | lines · limit, delivered, available | client `max_lines` withheld existing lines (preview/tail `min(lines, max_lines)`; range capped at `max_lines`) |
| `byte_limit` | bytes · limit, delivered, available | content over the effective byte cap (client `max_bytes`; 0 → `DEFAULT_BYTE_CEILING` 32 MiB, env `OS_ORGANISM_READ_BYTE_CEILING`); UTF-8-safe cut at the end |
| `result_limit` | matches · limit, delivered | an existing match beyond `max_results` (N+1); total not measured |
| `entry_limit` | entries · limit, delivered (+ available for list) | list: `total_items` above client `max_lines`; tree: another eligible entry beyond the cap |
| `depth_limit` | depth · limit | a boundary directory whose one-level probe found an eligible child |
| `scan_ceiling` | entries · limit, delivered | find stopped with an eligible entry unscanned |

Reaching a cap exactly, a range past EOF, an excluded next entry or an unreadable depth boundary
records no event.

**Case policy.** Search compares `query` and lines casefolded; `file_pattern` matches the casefolded
path with `PurePath.match` forced case-sensitive (right-anchored: `src/*.py` selects only files whose
parent is `src`); find matches names with `fnmatchcase` on casefolded operands. Returned paths and
`line_content` keep on-disk casing; path resolution stays native.

**Tree.** Entry cap fixed at 1000 (`max_entries`; not a parameter on any channel). Level-order walk,
alphabetical within a directory; `entry_count` counts every recorded node. Root entries are depth 0;
a directory at `max_depth` is not opened (no `children`) but probed once non-recursively for an
eligible child (→ one `depth_limit` event). `DEFAULT_EXCLUDED_DIRS` = `__pycache__`, `.git`,
`node_modules`, `venv`, `.venv` (exact names); excluded dirs are neither listed, counted nor
evidence. An explicit `exclude_patterns` replaces the default (`[]` = exclude nothing). Symlinked or
junction directories are listed but never opened.

**Search.** Excluded, symlinked and junction directories are not walked. `files_skipped` counts files
not covered (> 1 MiB, unstat-able, binary = NUL in the first 1024 bytes, unreadable) — coverage, not
a cut, no event. `files_searched + files_skipped` = files considered after filtering (up to a cut).
`total_matches` is exact only with `total_matches_known: true`; on a cut it is `null` — the service
never walks past the cap to count.

**Find.** `result_limit` needs an N+1 match (not returned); `scanned_entries` includes it. Depth fixed
at `bounds.MAX_DEPTH[1]` = 10; scan ceiling `MAX_SCANNED_ENTRIES` 1000 (env
`OS_ORGANISM_FIND_MAX_SCANNED_ENTRIES`). Symlinks/junctions never followed; excluded dirs neither
matched nor traversed.

**Range past EOF** is not a reduction: `lines_returned` counts delivered existing lines (0 when
`start` is past EOF), `total_lines` the file's line count.

**read_multi.** Preview mode routes each path as `read_preview`. `full=true` pre-flights the batch
against `BATCH_BYTE_CEILING` (64 MiB, env `OS_ORGANISM_BATCH_BYTE_CEILING`) and rejects the whole call
(413; a denied path → 403) before reading a byte. A missing or denied file is otherwise a per-entry
failure.

---

## 5. Decision flow

```
Request -> OperationRouter.route_capability(client_id, action, params, channel)
           (file actions -> route_read / route_write; other actions -> generic route, auto grants only)
  1. gate.precheck     M2 CapabilityGate: identity, cluster/kind, grant
  2. executor.prepare  EC FileActionExecutor: containment, existence/type
  3. gate.authorize    M2 CapabilityGate: session / confirmation / auto
  4. executor.execute  EC FileActionExecutor (or the ConfirmationHub stages a pending record)
```

1. **Precheck.** Resolves the client from `governance.db` (`unknown_client`, `unoccupied_slot`,
   `no_workspace_assigned`), maps the action to its cluster (catalog manifest, `file_access`) and
   kind (M2 `REGISTRY`: `read`/`write`), looks up `grants[cluster][kind]`. No grant → denied
   `capability_not_granted` (never a pending request). `move` is prechecked with both endpoints.
   Nothing is written.
2. **Prepare.** Resolves path(s) against the client root: `workspace_boundary_violation`,
   `file_not_found`, `is_directory` / `not_a_directory` / `not_a_file`. A refusal ends the request —
   no session request is ever created for a path that would not be served.
3. **Authorize.** `auto` → Permit (writes: `write_auto_approved`); `session` → active session
   refreshed, else a session request is created and the caller gets `session_required` (a recent
   operator denial: `session_request_recently_denied`); `confirmation` → `GatePending`. The Permit
   carries the client's current limits and root. Operator approval (`PendingRef`), read-session grant
   (`SessionGrantRef`) and every poll (`PollRef`, ownership first) re-enter the gate.
4. **Execute.** A Permit executes under its root and limits; `GatePending` stages the request in the
   ConfirmationHub (`pending_confirmation`). On operator approval the gate re-authorizes (a grant
   revoked meanwhile rejects with `capability_not_granted`) and a drift check compares the request's
   root with the current one before `WriteExecutor` runs. `read_multi` runs one precheck and one
   authorize for the batch and steps 2/4 per path.

Single decision path (the gate), single execution seam (the `file_access` executor registry,
required at composition). `access_service.py` holds composition and facts only.

**Behaviour rules:** session mode applies only to kinds granted `session`. Edit `dry_run` never
creates a pending request (free diff preview). Delete is files only. Append requires an existing
file. A workspace-root change (`/ops/clients/{slot_id}/workspace_root`) affects that slot only:
increments `root_revision`, revokes its session, rejects its pending writes, cancels its pending
session request. There is no global/fallback root.

---

## 6. Ops endpoints (`/ops/*`)

Mounted unconditionally; authorized per request.

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/ops/pending` | GET | Ops | list pending writes |
| `/ops/pending/{id}` | GET | worker self-read of its OWN request, else Ops | details, no payload; a non-governance caller gets 403 for foreign and unknown ids alike |
| `/ops/pending/{id}/approve` | POST | Ops + Actor≠Actor | approve and execute |
| `/ops/pending/{id}/reject` | POST | Ops + Actor≠Actor | reject and remove |
| `/ops/sessions/list` | GET | Ops | active sessions |
| `/ops/sessions/revoke` | POST | Ops | revoke a client's session (idempotent) |
| `/ops/sessions/requests` | GET | Ops | pending session requests |
| `/ops/sessions/requests/approve` | POST | Ops | approve → session created |
| `/ops/sessions/requests/deny` | POST | Ops | deny |
| `/ops/sessions/self/poll` | GET | worker-self (`worker_authorized`, not Ops) | worker polls its own read session |
| `/ops/clients` | GET | Ops | every slot row (reserved/empty included) with grants, `grant_vocabulary` (clusters/kinds, modes), `session_ttl`, `system_policy` |
| `/ops/clients/{slot_id}/grants` | PUT | Ops | set one grant `{cluster, kind, mode}` |
| `/ops/clients/{slot_id}/grants/{cluster}/{kind}` | DELETE | Ops | revoke one grant (idempotent; `internal_0` included) |
| `/ops/clients/{slot_id}/workspace_root` | PUT | Ops | change the slot's root |
| `/ops/clients/{slot_id}/workspace_root/preview` | POST | Ops | preview its side effects |
| `/ops/observer/request-scan`, `/ops/observer/configure-schedule` | POST | Ops + gate | §7 |

**Ops authz** (`extract_and_validate_ops_client`): header (missing → 400) → IP binding (403) → gate
identity (`unknown_client` / `unoccupied_slot`, 403) → `governance_authorized` (403
`not_governance_authorized`). A governance-DB error propagates as 500 (fail closed, never masked as
403). Approve/reject enforce Actor≠Actor (no self-approval, `check_actor_non_identity`).

**Grant writes:** 404 unknown slot, 409 unoccupied slot, 400 `undeclared_cluster` / `undeclared_kind` /
`invalid_grant_mode` / `invalid_grant`, revoke refused 409 `grant_revoke_refused`. Writes go through
`GovernanceTooling` (sole `governance.db` writer) with an auto-snapshot hook, audited with the caller
as actor; they apply to new operations only. Setting a write grant to `auto` reports
`pending_remaining_manual` (already-pending writes stay manual).

**`/ops/sessions/self/poll`:** the anchor is derived server-side as `session:<authenticated_client_id>`
(anti-IDOR). A worker-only slot (`internal_2`) reaches it but is denied the other session routes.
Body keyed on `outcome` (approved / session_required / denied / rejected / expired), 200 for every
non-error state; errors `ownership_violation` 403, `s1_unavailable` 503, else 500. It has no
`response_model` (multi-shape) and is deliberately absent from the DTO-discipline allowlist
(`os_organism/tests/test_dto_discipline.py`); every other `/ops/*` route declares a `dtos/ui/*`
response model (`extra="forbid"`).

**Served policy state.** `GET /ops/clients` carries `system_policy` (`SystemPolicyDTO`,
`dtos/ui/governance.py`): `{available, reason}` only, from `OperationRouter.system_policy()` (the
gate's own state, no store read). The DTO admits exactly two shapes: `available: true` with
`reason: null`, or `available: false` with a non-empty `reason` (the gate's failed check of the MK
declaration — unreadable, invalid or empty — as logged at composition); anything else, or an extra
field, is refused. Unavailable means fail closed: the gate denies every capability. The UI's Actions
bell is the one reader and derives three states (available / unavailable / unknown for a failed or
malformed read; `os_organism/EC/ui/FACT_SHEET.md` §6). System clusters are never served:
`grant_vocabulary` comes from `grantable_clusters()`, so the UI renders grant groups from it only;
`clients[].grants` stays the raw stored row (an inert `observer_control` entry included);
`internal_0` is served `visible_in_ui: false`. The system permission itself is declared in
`os_organism/MK/governance/system_permissions.py` (`os_organism/MK/governance/FACT_SHEET.md`,
*Client Roster*).

---

## 7. Governed Observer actions (`observer_control`)

The Os page reaches the Observer only through S1 (never `/m2`, never browser → Observer): operator
route → capability gate with the MK system permission → `ObserverControlExecutor`
(`observer_control_executor.py`) → the Observer's control pipe.

- **Routes** (`adapters/http_endpoints_ops_observer.py`, HTTP only): `POST /ops/observer/request-scan`
  `{scope, mode[, guard]}`; `POST /ops/observer/configure-schedule` `{scope, cadence[, guard]}`. Ops
  authz first, then the JSON body (≤ 4096 bytes, one object) as payload to `route_capability`, run in
  `asyncio.to_thread` (the executor blocks up to ~19 s).
- **Payload** (closed; anything else, an instance id included, is `observer_request_invalid`):
  `scope` `production|lane_1|lane_2|development|all` (passed unchanged; the Observer resolves
  targets), `mode` `normal|recovery`, `cadence` `No|Daily|Weekly|Monthly`, `guard` 1–64 printable
  non-space ASCII (empty = absent; judged by the Observer).
- **Permission:** MK system permission: `internal_0`, both actions `auto`, HTTP channel. The gate
  decides from the MK declaration only; a stored `clients.grants` entry neither allows nor denies.
  The cluster is not in `grant_vocabulary`, so `/ops/clients` grant writes for it answer 400
  `undeclared_cluster`. Only the HTTP composition registers the executor and its kinds
  (`extra_action_kinds`); MCP decides these actions `unknown_action`. Catalog exposure: MCP/Worker
  `not-exposed`, HTTP `operator-route`.
- **Binding** on every `execute` (the caller never names an instance): Observer port =
  `services.caddy.port` + `OS_PORT_OFFSET` (820); `GET http://127.0.0.1:<port>/health` with a fresh
  `X-Epoptis-Nonce`, accepted only when the nonce is echoed and `origin == http://127.0.0.1:<caddy port>`;
  `start_id` and the pipe name come from that answer only; one pipe request with a fresh `action_id`
  (`s1-<24 hex>`), answer must echo `action_id` and `start_id`. Sent once; only opening a busy pipe is
  retried. Limits: `/health` 2 s, busy pipe 2 s, answer 15 s, line ≤ 4096 bytes; a timed-out read is
  cancelled with `CancelSynchronousIo`.
- **Answer** `ObserverActionResponse` (`dtos/ui/observer.py`), always ten keys (`status, outcome,
  targets, instance, start_id, action_id, failure, reason, detail, failure_class`):

| `status` | HTTP | Meaning |
|---|---|---|
| `success` | 200 | `outcome` `QUEUED` / `SCHEDULED` / `RECOVERED`, `targets` |
| `refused` | 200 | `failure`: `observer_request_invalid` (nothing sent), `observer_busy`, `observer_refused` (Observer's `reason`/`detail`), `observer_unavailable` (health unreachable, pipe absent/busy/broken, no or mismatched answer), `observer_wrong_instance` (nonce/origin/`start_id` mismatch, non-200 health) |
| `denied` | 403 | the gate's `reason`; the Ops check's own 403 keeps its shape |
| `error` | 409 / 503 / 500 | `failure_class` `unsupported_action` (grant mode not `auto`) / `s1_unavailable` / other |

---

## 8. State

| Store | Location | Notes |
|---|---|---|
| `access.db` (SQLite) | `state_root.store_dir("access")`: productive `<StateRoot>\access\access.db`, dev lane `<BundleRoot>\var\data\access\access.db` (`DEFAULT_DB_REGISTRY["access"]`) | schema `os_organism/EC/file_service/migrations/` (001–006) |
| `pending_payloads\req_*.txt` | beside `access.db` (`db_registry.access_payload_dir`) | removed on every terminal state |
| `governance.db` | `<StateRoot>\governance\governance.db` | owned by MK; read here via `MKStore`; written only by `GovernanceTooling` |

`access.db` tables: `sessions` (a row = an active session; no status column), `session_requests`
(pending/approved/denied/expired), `executed_requests`, `workspace_config` (`root_revision`),
`pending_writes` (status pending/approved/rejected/expired/executed/failed, payload hash, target
pre-hash, `client_root_at_request`, move columns; state machine via SQL CHECK + transactional
row-count), `execution_results` (written by M2 through `caller_gate.access_db_path()`, not by this
service).

Writers of `access.db`: the HTTP service, every MCP adapter (stdio and `--http`), and M2. Startup
pending-store maintenance (stale-approved reconciliation after 300 s grace, orphan-payload sweep) runs
only in the HTTP service (`run_startup_maintenance=True`).

**Productive-state guard.** Every state path (`access.db`, `governance.db`, `pending_payloads\`) is
admitted through `persistence.state_root.admit_state_path` before anything is written, and every
access connection opens the same way. Code other than the active production release is refused
`NOT_PRODUCTION_ROOT`.

**`STORE_MISSING` recovery.** An absent productive `access.db` is never created at start (refusal
`STORE_MISSING`). Access has no recovery arm (no seed/recover); the operator restores a named
snapshot, after stopping every writer (§1):

```powershell
<ProdRoot>\os.cmd stop        # plus: close MCP clients, stop any --http origin
<interpreter> -m os_organism.persistence restore --db access --snapshot <path> --dry-run
<interpreter> -m os_organism.persistence restore --db access --snapshot <path>
```

`<interpreter>`: production the release's own interpreter, a lane `<LaneRoot>\.venv\Scripts\python.exe`
(`os_organism/persistence/FACT_SHEET.md` *CLI*). `restore` validates the snapshot, refuses while a
release holds the lock or any process holds the DB or its `-wal`/`-shm`, takes a `pre_restore`
snapshot and never migrates; an older snapshot needs `--allow-downgrade` (*Restore — operator
rollback*).

`AccessService(config_dir=..., mk_db_path=..., data_dir=...)` and `create_app(...)` are test/DI seams
(`str` or `Path`; `None` = state-root location). `data_dir` relocates `access.db` and
`pending_payloads\` together; `config_dir` does not imply it; none loads a config file.

---

## 9. Configuration

No Access-local runtime config file and no local topology authority; invalid or missing typed config
fails startup.

| Value | Owner |
|---|---|
| Access host/port | `load_config().services.access` (`runtime.json` → `runtime.local.json` → registered ENV); host `127.0.0.1` in `config/runtime.json` (not pinned to loopback by the model, unlike Router and Caddy) |
| Ports | production 8100 (runtime.json default); a dev lane its own port (`<LaneRoot>\os_organism\config\runtime.local.json`) |
| Identity, auth, per-slot `workspace_root`, grants, limits | `governance.db` (`clients`, `client_bindings`) |
| Session TTL 240 min | `M2.identity.session_manager.DEFAULT_SESSION_TIMEOUT_MINUTES` |
| Confirmation timeout 60 min | `M2.flow.confirmation_hub.DEFAULT_CONFIRMATION_TIMEOUT_MINUTES` |
| Stale-approved grace 300 s | `EC.file_service.pending_maintenance.DEFAULT_STALE_APPROVED_GRACE_SECONDS` |
| Traversal exclusions | `EC.contracts.domains.fileops.DEFAULT_EXCLUDED_DIRS` |

Process-boundary ENV (registered `PROCESS_BOUNDARY`):

| Variable | Meaning |
|---|---|
| `OS_ORGANISM_FIND_MAX_SCANNED_ENTRIES`, `OS_ORGANISM_READ_BYTE_CEILING`, `OS_ORGANISM_BATCH_BYTE_CEILING` | safety ceilings, parsed once when `bounds` imports; invalid/empty integer text fails import |
| `OS_ORGANISM_MCP_DEBUG` | MCP audit diagnostics; true only for `1/true/yes/on`, read once per adapter |
| `ACCESS_CLIENT_ID` | MCP slot; stdio: required (missing → `FATAL`); `--http`: optional, only `external_3` |
| `ACCESS_ADAPTER_ANCHOR` | external-client process binding, read once in `mcp_adapter.process_anchor_from_env`; missing/mismatch fails identity closed |

**Clients.** Slots are `governance.db` rows. The portable seed holds only `internal_0`; the rest is
created by `python -m os_organism.MK.governance apply-topology` from the machine-local
`client_topology.local.json` plus `MK/governance/authz_manifest.json` (the only grant step). New-slot
default grants: `{"file_access": {"read": "session", "write": "confirmation"}}`. Modes: `auto` (no
approval), `session` (operator-approved read session), `confirmation` (each request approved); absent
= not granted.

| Slot | Kind | Typical use |
|---|---|---|
| `external_1` | external | Claude Desktop (MCP stdio) |
| `external_2` | external | ChatGPT Desktop (MCP stdio) |
| `external_3` | external | Grok (MCP over HTTP; the only `--http` slot) |
| `internal_0` | internal | Workbench UI operator (`governance_authorized`, `registry_authorized`, not a worker) |
| `internal_1`, `internal_3` | internal | reserved |
| `internal_2` | internal | Spark Worker (HTTP; `worker_authorized`) |

Identity resolution (`identity_resolver.py`): `client_bindings` — internal slots by `ip_allowlist`,
external/MCP slots by `process_anchor` (`ACCESS_ADAPTER_ANCHOR`).

---

## 10. HTTP perimeter

Layers, outermost first (`adapters/http_adapter.py`):

1. **`LocalHostGuard`** (`os_organism.EC.contracts.local_host`, the one implementation Router,
   Workerbee and M2 apply too; DNS-rebinding defence). Admits a request only when the host part of
   its single `Host` header is exactly `127.0.0.1`, `localhost` or `[::1]` (case-insensitive, any
   port). Foreign name → 421 `{"status": "denied", "reason": "host_not_allowed", "host": <received>,
   "allowed_hosts": [...]}`; missing, repeated or malformed `Host` → 400 `host_invalid`. Every path,
   `/health` included. Names are the constant `ALLOWED_HOST_NAMES`, not configurable. Only the
   in-process test factory `create_app()` also admits the TestClient host `testserver`; it is never
   served on a socket.
2. **IP allowlist** (exact match, no CIDR; source `governance.db` `client_bindings` kind
   `ip_allowlist`, no cache). Unlisted peer → 403 `IP <ip> not in allowlist`; an unresolvable peer
   address → 403 `{"status": "denied", "reason": "client address unavailable"}` (fail closed, same in
   the module app and `create_app()`). `/health` is the only path exempt. Uses the direct peer
   address; behind a proxy this would need rework.
3. **IP → client-id binding** of the claimed header, then the gate (§5), then write confirmation.

**`GET /health`:** `{status, service, version, http_enabled, ip_allowlist_count}`; no allowlist. A
caller that authenticates through the worker-self gate (header → IP binding → `worker_authorized`)
also gets its own `workspace_root`; failed or absent authentication only omits that key, never a
non-200 (consumer: S5 preflight `check_s1_health`).

---

## 11. Verification

```powershell
# Module tests (dev lane)
cd <LaneRoot>
$env:PYTHONPATH = "<LaneRoot>"
.\.venv\Scripts\python.exe -m pytest os_organism\EC\file_service -q
```

Tests marked `tier_b` (shape/format only) run only in the T3 full run; T1/T2 plans deselect them; a
manual run like the one above includes them.

Smoke (port: production 8100, a dev lane its `services.access.port`; the caller's IP must be allowlisted for
the slot; a read may answer 202 `session_required` or 403 `no_workspace_assigned` depending on the
slot's grants and root):

```powershell
$base = "http://127.0.0.1:8100"
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/ops/clients" -Headers @{ "X-Access-Client-Id" = "internal_0" } | ConvertTo-Json -Depth 6
Invoke-RestMethod "$base/access_list" -Method Post -ContentType "application/json" -Headers @{ "X-Access-Client-Id" = "internal_0" } -Body '{"path": "."}' -SkipHttpErrorCheck | ConvertTo-Json -Depth 6
```

---

## 12. Module map

```
os_organism/EC/file_service/
├── access_service.py            # composition: stores, Hub, FileOperations, WriteExecutor, file_access registry; startup path admission
├── file_action_executor.py      # FileActionExecutor: prepare (containment/existence) + execute; registry builder
├── observer_control_executor.py # ObserverControlExecutor (HTTP composition only)
├── file_ops.py                  # file operations, limits, edit logic, reduction events
├── bounds.py                    # catalog bounds re-export + process-boundary ceilings
├── write_executor.py            # write/append/edit/move/delete execution
├── path_resolver.py             # client root + requested path → resolved path
├── identity_resolver.py         # client_id + IP/anchor → client_bindings
├── pending_maintenance.py       # startup pending-store maintenance (HTTP service only)
├── test_support.py              # public test-support helpers
├── contracts/                   # transport-neutral vocabularies / maps
├── migrations/                  # access.db schema 001–006
├── adapters/
│   ├── mcp_adapter.py           # FastMCP, 17 tools; stdio, or --http → mcp_http_entry
│   ├── mcp_http_entry.py        # --http: argv/mode/store checks, guarded app, uvicorn
│   ├── mcp_http_auth.py         # CloudflareMcpGuard + CloudflarePolicy
│   ├── mcp_http_config.py       # mcp_http.local.json loader
│   ├── http_adapter.py          # FastAPI app + middleware (host guard, IP allowlist, request id), /health
│   ├── http_common.py           # client-id extraction, ops/worker-self authz, routed → HTTP, REFUSAL_HTTP_STATUS
│   ├── http_deps.py             # FastAPI dependencies
│   ├── http_endpoints_fileops.py      # /access_* (16: 14 generated, 2 explicit)
│   ├── http_endpoints_ops_pending.py  # /ops/pending/* (4)
│   ├── http_endpoints_ops_sessions.py # /ops/sessions/* (6, incl. /self/poll)
│   ├── http_endpoints_ops_clients.py  # /ops/clients/* (5)
│   └── http_endpoints_ops_observer.py # /ops/observer/* (2)
├── dtos/ui/                     # governance.py (incl. SystemPolicyDTO), observer.py, sessions.py
├── config/                      # claude_desktop_mcp.json.template, mcp_http.local.json.template
└── tests/
```

`tools/provision_mcp_http_candidate.py` lives outside this tree. `access.db` and `pending_payloads\`
live on the state root, never here; a local `data/` directory is gitignored and read by nothing.
