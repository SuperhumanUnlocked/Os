# M² Policy — Fact Sheet

**Component:** `os_organism.M2.policy` — the one permission decision for every governed capability
call, on every channel (MCP, HTTP, Worker), and the projection of what a client may see.

| Module | Responsibility |
|---|---|
| `capability_gate.py` | `CapabilityGate` (`precheck` + `authorize`, the one decision site); `CapabilityProjection` (what a client may see per channel); `CapabilityDescriptor` view of the EC catalog; the action→kind map; `read_system_grants`; the startup grant-declaration check; `compose_capability_gate` |
| `governance_bundle.py` | the Worker's per-task bundle: `permissions.allowed_tools` = the Worker client's projection, `limits` = the safety limits; `WORKER_CLIENT_ID = "internal_2"`, `WORKER_CHANNEL = "worker"` |
| `worker_policy.py` | `evaluate_limits` (`max_turns`, `max_single_tool_result_chars`), `evaluate_loop_policy` (incl. `reason_map`) over `MK/policies/worker_policy.yaml` |

**Boundaries.** MK owns policy data: grants are the JSON column `clients.grants`
(`{cluster: {kind: mode}}`, mode `auto`/`session`/`confirmation`) in MK `governance.db`
(`os_organism/MK/governance/FACT_SHEET.md`). EC declares what a capability is (catalog cluster,
actions, channels, `special`; `os_organism/EC/contracts/FACT_SHEET.md`) and executes it. M² decides
and enforces. `capability_gate.py` imports no MK and no EC module at runtime (MK only under
`TYPE_CHECKING`): the MK store and the catalog manifest are injected, and MK's system-permission
declaration reaches the gate through the injected store (`MKStore.code_declared_system_permissions()`),
never by an import.

---

## The four steps (`M2/flow/operation_router.py`)

Every governed call, on every channel:

```text
1. gate.precheck(client, action, channel)   M2: identity + grant, no file I/O
2. executor.prepare(...)                    EC: containment facts only (typed refusal or PreparedExecution)
3. gate.authorize(precheck)                 M2: FINAL point, re-reads the client every time
4. executor.execute(prepared)               EC: only after a Permit
```

Any exception in step 1 or 3 → `s1_unavailable` (fail-closed). Containment failures (step 2) end the
call before any approval state exists.

**`precheck`**, in order:
1. two-path guard: a two-path action (move) asked with one endpoint → `move_requires_two_path_authorization`;
2. the action resolves to its catalog cluster and its kind (action→kind map), else `unknown_action`;
3. client viability: `unknown_client`, `unoccupied_slot` (`display_name` NULL), `no_workspace_assigned` (`workspace_root` NULL);
4. mode = `CapabilityProjection.granted(client, cluster, channel)[kind]`; absent → `cluster_not_granted`.
   For an ordinary cluster that is `client.grants[cluster]`; for a system cluster see below.

**`authorize`** re-runs `precheck` (MK re-read): a grant revoked or a client vacated since the
precheck is a denial; a moved `workspace_root` is `rejected_workspace_change`. Outcome by mode:

| Mode | Outcome |
|---|---|
| `auto` | `Permit` (writes carry `write_auto_approved`) |
| `session` | active session → `Permit` (session refreshed); an operator denial within 60 s (`SESSION_REQUEST_DENY_GRACE_SECONDS`) → `session_request_recently_denied`; otherwise a session request is (re)created → `GatePending` (`session_required`) |
| `confirmation` | `GatePending` (`writes_require_confirmation`); the router stages the pending record |

Approvals and polls re-enter `authorize` with the originating action: `PendingRef` (operator
approves a pending write), `SessionGrantRef` (operator grants a read session), `PollRef` (every
`access_poll`: ownership first — `ownership_violation`, anti-IDOR — then the current grant via a
fresh precheck). A pending request is intent, never a durable authorization.

**Reason tokens** (`GateReason`, values are the access-service wire text): `move_requires_two_path_authorization`,
`unknown_action`, `unknown_client`, `unoccupied_slot`, `no_workspace_assigned`, `cluster_not_granted`,
`session_request_recently_denied`, `no_active_session_pending_approval`, `write_auto_approved`,
`writes_require_confirmation`, `rejected_workspace_change`, `ownership_violation`. The Worker
decodes `cluster_not_granted` as failure class `capability_not_granted`
(`EC/contracts/tool_failure_contract.py`).

### System permissions

MK declares some clusters as immutable policy (`MK/governance/system_permissions.py`; today
`observer_control`: holder `internal_0`, kinds `request_scan` and `configure_schedule` both `auto`,
channel `http`). `CapabilityProjection` reads the declaration once, at construction, from the store
it holds (`read_system_grants` → `{cluster: SystemGrant}`, or `None` plus the failed check).

- For a system cluster the mode is the declared one iff the client is the holder, the kind is
  declared and the call's channel is the declared channel; otherwise `cluster_not_granted`. A stored
  `clients.grants` entry of that cluster neither allows nor denies (inert).
- It is decided after kind resolution and client viability, and grants no client-wide privilege:
  the operator route's own identity and governance checks run first.
- A declared mode is always `auto` (anything else invalidates the declaration), so a system
  permission never pends and never needs a session.
- **Fail closed:** an unreadable declaration (no accessor, the accessor raises, not a tuple, empty,
  an id missing, an empty or non-`auto` kind map, a repeated cluster) grants nothing on ANY
  cluster, projects nothing and offers no grant vocabulary. An empty declaration is refused too (it
  would make a system cluster ordinary again). The gate still starts;
  `compose_capability_gate` logs one warning naming the failed check, e.g.
  `capability gate: the store's system-permission declaration is unreadable (the declaration declares no system permission); every capability is denied (fail closed)`.
- `CapabilityGate.system_policy_available` / `system_policy_reason` expose that state read-only;
  `OperationRouter.system_policy()` serves it as `{available, reason}` on GET `/ops/clients`
  (`os_organism/EC/file_service/FACT_SHEET.md`). The system clusters themselves are not served.
- Every gate composition holds an `MKStore`: HTTP and MCP through `OperationRouter.compose`
  (`access_service.mk_store`), the Worker projection through `caller_gate.governance_store()`.

### `route_capability(client, action, params, channel)`

The one entry of the generated adapter routes (MCP handlers, HTTP routes) and of the S1 operator
routes `/ops/observer/*` (`EC/file_service/adapters/http_endpoints_ops_observer.py`).

- **A file action** (`file_access`, every action in `flow/action_registry.REGISTRY`) takes its file
  form: `route_read` / `route_write` (same four steps), answering `RoutedReadResult` /
  `RoutedWriteResult`; a single-path read result always carries the requested `path`.
- **Any other action** takes the generic route over the `Executor` protocol and answers a
  `RoutedCapabilityResult`. Only an `auto` grant executes there (`operation_router._GENERIC_MODES`);
  any other mode is refused `unsupported_action`, because an approval wait (read session, staged Hub
  record) has shape-specific state only the file routes hold. Production consumer: the
  `observer_control` actions in the S1 HTTP composition; the test-only `tests/run` executor
  (`EC/contracts/tests/fixtures/run_tests_executor.py`) proves a second shape.

---

## Projection — `CapabilityProjection.resolve_capabilities(client, channel)`

The only projection input. It re-reads the client on each call, applies the same viability as
`precheck`, and decides no call: a projected tool is still gated, an omitted one is still refused.

Rule: a tool is projected on a channel it declares when at least one of its actions holds a grant
for that action's kind (`granted`, so system clusters follow the declaration). A `special` tool (no
actions; only `access_poll`) is projected when the client holds any grant in its cluster.

| Channel | When | Where |
|---|---|---|
| MCP | once at adapter spawn; registered for the process lifetime | `MCPAdapter.projected_tools()` |
| Worker | every task | `M2/service.py` `_resolve_worker_tools` → `resolve_capabilities("internal_2", "worker")` → bundle `permissions.allowed_tools` |
| HTTP | — | routes are static; every call is gated |

A grant change reaches an MCP tool list only when the client reconnects (new adapter process). A
revocation is enforced at the next call on every channel (`cluster_not_granted`), listed or not.

---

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

---

## Catalog `special` vs adapter `EXPLICIT_HANDLERS`

Two unrelated sets:

- **`special`** (`EC/contracts/tool_catalog.py`): a catalog fact — a meta tool without an action.
  Only `access_poll`.
- **`EXPLICIT_HANDLERS`**: adapter-local, tools whose handler is hand-written. MCP
  (`EC/file_service/adapters/mcp_adapter.py`): `access_edit`, `access_read_multi`, `access_poll`.
  HTTP (`http_endpoints_fileops.py`): `access_edit`, `access_read_multi`; poll is realized by the
  Ops GET routes.

Every channel tool is exactly once generated or explicit (`EC/contracts/tests/test_adapter_parity.py`),
and every one reaches `precheck`.

---

## Composition

`OperationRouter.compose(access_service, channel=..., extra_action_kinds=None)` is the composition
root's one call. It builds the gate over the AccessService's MK store and approval stores
(`compose_capability_gate`), binds it to the ConfirmationHub (approvals re-enter it), and holds the
AccessService's populated executor registry. Each adapter composes one router: MCP `channel="mcp"`,
HTTP `channel="http"`.

---

## Verification

```powershell
Set-Location <LaneRoot>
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

DevInfra binds `tests/test_capability_gate.py` to slot `m2.capability_gate.oracle` and
`tests/test_granular_actions.py` to `m2.worker_policy_actions.oracle` and
`m2.action_vocabulary.wiring` (`pytest.mark.os_organism_proof` marks; see `M2/FACT_SHEET.md`,
*Test / smoke*). Tests marked `tier_b` run only in the T3 full run; T1/T2 plans deselect them.
