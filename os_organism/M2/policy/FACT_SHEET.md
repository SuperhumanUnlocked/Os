# M² Policy — Fact Sheet

**Component:** `os_organism.M2.policy`
**Purpose:** Decide governed calls and project visible capabilities for MCP, HTTP and Worker.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `ee633067950865b57c8111fd6d13d437620db3d2`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

| Module | Responsibility |
|---|---|
| `capability_gate.py` | `CapabilityGate` decides, `CapabilityProjection` lists tools, `CapabilityDescriptor` views the injected EC catalog. |
| `governance_bundle.py` | `WORKER_CLIENT_ID="internal_2"`, `WORKER_CHANNEL="worker"`. `assemble_governance_bundle` binds Worker limits and projected tools per task. Context and token rules → `M2/FACT_SHEET.md`, *Worker governance*. |
| `worker_policy.py` | `evaluate_limits` (`max_turns`, `max_single_tool_result_chars`), `evaluate_loop_policy` (incl. `reason_map`) over `MK/policies/worker_policy.yaml` |

MK owns `clients.grants` and system policy (`MK/governance/FACT_SHEET.md`). EC declares actions, channels and containment and executes (`EC/contracts/FACT_SHEET.md`). Inject catalog and `MKStore` into M². Keep `capability_gate.py` free of runtime MK/EC imports.

## The four steps

| Order in `M2/flow/operation_router.py` | Boundary |
|---|---|
| 1. M² `precheck` | Resolve identity and grant before file I/O. |
| 2. EC `prepare` | Return containment refusal or `PreparedExecution`. Reject unsafe paths before creating session requests or staging approvals. |
| 3. M² `authorize` | Re-read MK after preparation so revocation, vacancy or workspace drift cannot reuse the first decision. |
| 4. EC `execute` | Execute prepared work only with a `Permit`. |

Gate exceptions at steps 1 and 3 fail closed as `s1_unavailable`.

**`precheck`**, in order:
1. two-path guard: a two-path action (move) asked with one endpoint → `move_requires_two_path_authorization`;
2. the action resolves to its catalog cluster and its kind (action→kind map), else `unknown_action`;
3. client viability: `unknown_client`, `unoccupied_slot` (`display_name` NULL), `no_workspace_assigned` (`workspace_root` NULL);
4. mode = `CapabilityProjection.granted(client, cluster, channel)[kind]`; absent or invalid → `cluster_not_granted`.
   For an ordinary cluster that is `client.grants[cluster]`; for a system cluster see below.

**Lifecycle:** Inactive callers receive `unknown_client` and no tool projection. Only administrative target inspection uses `identity(active_only=False)`. `_check_snapshot` reads status, occupancy, root, grants and limits together on each authorization, including approval and owner-matched poll. Existing records and sessions remain stored. The UI caller gate independently requires active status (`M2/caller_gate.py`, `resolve`).

**Final call decision:** repeat `precheck`, reject a changed root with `rejected_workspace_change`, then use the fresh mode.

| Mode | Outcome |
|---|---|
| `auto` | `Permit` (writes carry `write_auto_approved`) |
| `session` | active session → `Permit` (session refreshed); an operator denial within 60 s (`SESSION_REQUEST_DENY_GRACE_SECONDS`) → `session_request_recently_denied`; otherwise a session request is (re)created → `GatePending` (`session_required`) |
| `confirmation` | `GatePending` (`writes_require_confirmation`); the router stages the pending record |

Pending records express intent only. Re-enter `authorize` on every approval and poll.

| Reference | Fresh check |
|---|---|
| `PendingRef` | Match requester to staged write/move, recheck its action. ConfirmationHub retains the root drift check. |
| `SessionGrantRef` | Recheck client viability and read grant. |
| `PollRef` | Check ownership first (foreign and unknown → `ownership_violation`, anti-IDOR), then the originating action or session-anchor read. |

Preserve `GateReason` wire values including `no_active_session_pending_approval`. Worker maps `cluster_not_granted` to `capability_not_granted` (`EC/contracts/tool_failure_contract.py`).

### System permissions

At construction, `read_system_grants` reads `MKStore.code_declared_system_permissions()` once. See `MK/governance/system_permissions.py` for the holder, channel and auto kinds of `observer_control`.

- After action resolution and viability, require declared holder, kind and channel together. Otherwise deny `cluster_not_granted`. Stored system entries are inert. No pending/session path or wider privilege. Operator identity and governance checks still precede the route.
- Missing/raising accessor, non-tuple or empty declaration, invalid cluster, holder, channel or kind IDs, duplicate cluster, empty or non-auto kinds → deny **all** clusters, empty projection and grant vocabulary. Accepting an empty tuple could expose system clusters as ordinary grants.
- Composition starts with one warning naming the failure. `CapabilityGate.system_policy_available` and `system_policy_reason` feed `OperationRouter.system_policy()` → GET `/ops/clients` `{available, reason}` without cluster details (`EC/file_service/FACT_SHEET.md`).

### `route_capability(client_id, action, params, channel)`

Generated MCP/HTTP routes use this entry, as do S1 operator
routes `/ops/observer/*` (`EC/file_service/adapters/http_endpoints_ops_observer.py`).

- **A file action** (`file_access`, actions in `M2/flow/action_registry.py` `REGISTRY`) takes its file
  form: `route_read` / `route_write` (composed channel, same four steps), answering `RoutedReadResult` /
  `RoutedWriteResult`; a single-path read result always carries the requested `path`.
- **Any other action** takes the generic route with the supplied channel over the `Executor` protocol and answers a
  `RoutedCapabilityResult`. Only an `auto` grant executes there (`operation_router._GENERIC_MODES`);
  any other mode is refused `unsupported_action`, because an approval wait (read session, staged Hub
  record) has shape-specific state only the file routes hold. Production consumer: the
  `observer_control` actions in the S1 HTTP composition; the test-only `tests/run` executor
  (`EC/contracts/tests/fixtures/run_tests_executor.py`) proves a second shape.

## Projection — `CapabilityProjection.resolve_capabilities(client, channel)`

Re-read the client and apply precheck viability. Project a channel-declared tool if any action kind is granted, or `special` `access_poll` for any grant in its cluster. Listing never authorizes execution.

| Channel | When | Where |
|---|---|---|
| MCP | once at adapter spawn; registered for the process lifetime | `MCPAdapter.projected_tools()` |
| Worker | every task | `M2/service.py` `_resolve_worker_tools` → `resolve_capabilities("internal_2", "worker")` → bundle `permissions.allowed_tools` |
| HTTP | — | routes are static; every call is gated |

Reconnect MCP to refresh its list. Each governed call rechecks the grant for the originating action. Deactivation alone does not revoke that grant.

## Action → kind map

`action_kinds[cluster] = {action: kind}`; `declared_kinds(cluster)` = its value set.

- `file_access`: derived from `action_registry.ActionCategory` (`registry_action_kinds`), e.g.
  `edit_dry_run → read`.
- A cluster whose actions route outside the file vocabulary passes its own map:
  `OperationRouter.compose(..., extra_action_kinds=)` merges it with the derived one. Only the S1
  HTTP composition passes `observer_control`'s map (`OBSERVER_ACTION_KINDS`,
  `EC/file_service/adapters/http_adapter.py`), so the MCP composition decides those actions
  `unknown_action`. `compose_capability_gate(action_kinds=)` takes a whole map (test fixture:
  `{"tests": {"run": "run"}}`).
- The gate decides with the actually routed action. A multi-action tool is projected when any of its
  actions is granted, then checked per action: a read-only grant allows an `access_edit` dry run and
  denies the real edit.

**Startup check.** `compose_capability_gate` lists grants naming an undeclared cluster or kind in one
non-fatal warning (they are already fail-closed: an undeclared pair is never looked up). A stored
entry of a system cluster is inert and not reported; a declared cluster with no kinds in this
composition is skipped.

**Grant vocabulary.** `grant_vocabulary()` lists every declared cluster except a system cluster
(policy, not grantable), and nothing while the declaration is unreadable. The catalog view
(`clusters()`, `declared_kinds`, the descriptors) stays complete.

## Catalog `special` vs adapter `EXPLICIT_HANDLERS`

- **`special`** (`EC/contracts/tool_catalog.py`): a catalog fact — a meta tool without an action.
  Only `access_poll`.
- **`EXPLICIT_HANDLERS`**: adapter-local, tools whose handler is hand-written. MCP
  (`EC/file_service/adapters/mcp_adapter.py`): `access_edit`, `access_read_multi`, `access_poll`.
  HTTP (`http_endpoints_fileops.py`): `access_edit`, `access_read_multi`; poll is realized by the
  Ops GET routes.

`EC/contracts/tests/test_adapter_parity.py` pins generated versus explicit coverage. Poll rechecks its originating action.

## Composition

`OperationRouter.compose(access_service, channel=..., extra_action_kinds=None)` binds one router per adapter (`mcp` or `http`) to the AccessService executor registry, MK and approval stores. It installs the gate on ConfirmationHub for approval re-entry. Worker projection obtains MK via `caller_gate.governance_store()`.

## Verification

```powershell
Set-Location D:\Os\Dev_Lane1
.\.venv\Scripts\python.exe -m pytest os_organism\M2\policy\tests os_organism\M2\flow\tests -q
.\.venv\Scripts\python.exe -m pytest os_organism\EC\contracts\tests\test_module_admission.py os_organism\EC\contracts\tests\test_transport_pins.py -q
.\.venv\Scripts\python.exe -m pytest os_organism\MK\governance\tests\test_d0_preservation.py -q
```

| Property | Test |
|---|---|
| each gate status and reason, TOCTOU, projection, system permissions | `M2/policy/tests/test_capability_gate.py` |
| Worker projection per task | `M2/tests/test_execution_router.py::TestWorkerProjectionPerTask` |
| second executor shape and its removal order | `EC/contracts/tests/test_module_admission.py` |
| channel differences | `EC/contracts/tests/test_transport_pins.py` |
| preservation of effective authorization | `MK/governance/tests/test_d0_preservation.py` |

DevInfra proof marks and `tier_b` selection → `M2/FACT_SHEET.md`, *Test / smoke* (`test_capability_gate.py`, `test_granular_actions.py`).
