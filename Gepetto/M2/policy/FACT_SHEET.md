# M² Policy — Fact Sheet

**Component:** Gepetto.M2.Policy
**Fact Sheet Version:** v1.1.0
**Describes Code Version:** `faab39ce`
**Last Updated:** 2026-10-17
**Maintainer:** Mirko Kubin
**Status:** Production-Ready

---

## Purpose

M² is the sole permission authority for every governed capability call (Target Architecture §5). This package holds the decision site and the channel projection:

| Module | Responsibility |
|---|---|
| `capability_gate.py` | `CapabilityGate` — the one decision site (`precheck` + `authorize`); `CapabilityProjection` — what a client may see per channel; `CapabilityDescriptor` export from the EC catalog; the action→kind map; the startup grant-declaration check |
| `governance_bundle.py` | the Worker's per-task bundle: `permissions.allowed_tools` = the Worker client's projection, `limits` = the safety limits |
| `worker_policy.py` | `evaluate_limits` (`max_turns`, `max_single_tool_result_chars`), `evaluate_loop_policy` (incl. `reason_map`) from `MK/policies/worker_policy.yaml` |

Boundaries: MK owns policy data (`governance.db` `clients.grants`, see `MK/governance/FACT_SHEET.md`). EC declares what a capability is (catalog cluster, actions, channels, `special`) and executes it. M² decides and enforces. `capability_gate.py` imports no MK and no EC module at runtime: the MK store and the catalog manifest are injected (import-boundary baseline `tools/check_import_boundaries.py`). MK's system-permission declaration reaches the gate the same way: through the injected store (`MKStore.code_declared_system_permissions()`), never by an import.

---

## The four steps (`M2/flow/operation_router.py`)

Every governed call, on every channel:

```text
1. gate.precheck(client, action, channel)   M2: identity + grant, no file I/O
2. executor.prepare(...)                    EC: containment facts only (typed refusal or PreparedExecution)
3. gate.authorize(precheck)                 M2: FINAL point, re-reads the client every time
4. executor.execute(prepared)               EC: only after a Permit
```

**`precheck`** checks, in order:
- two-path guard (`move_requires_two_path_authorization`);
- `unknown_action`;
- client viability: `unknown_client`, `unoccupied_slot`, `no_workspace_assigned`;
- cluster from the descriptors, kind from the action→kind map;
- mode = `client.grants[cluster][kind]`. Absent → `cluster_not_granted`.
- for a **system cluster** (below) the mode comes from the MK declaration instead, and `client.grants` is not read.

Containment failures (step 2) end the call before any approval state exists.

**System permissions** (BL-194 B0-2a). MK declares some clusters as immutable policy (`MK/governance/system_permissions.py`; today `observer_control`: holder `internal_0`, `request_scan` and `configure_schedule` `auto`, channel `http`). `CapabilityProjection` reads the declaration once, at construction, from the store it holds (`system_grants_from_store` → `{cluster: SystemGrant}`).
- For a system cluster the mode is the declared mode iff the client is the holder, the kind is declared and the composition's channel is the declared channel; otherwise `cluster_not_granted`. A stored `clients.grants` entry of the cluster neither allows nor denies.
- The branch comes after kind resolution and client viability. It grants no client-wide privilege: the operator route's identity and governance checks run first, unchanged.
- A declared mode is always `auto` (anything else invalidates the declaration), so a system permission is never pending and never needs a session. `authorize` recomputes the same decision through its fresh `precheck`.
- Fail closed: a store whose declaration is unreadable (no accessor, an exception, not a tuple, no permission at all, a missing id, an empty or non-`auto` kind map, a repeated cluster) grants nothing on any cluster, projects nothing and offers no grant vocabulary. An empty declaration is refused too, because it would make a system cluster ordinary again. `read_system_grants` names the failed check (with the cluster where one applies); `CapabilityGate.system_policy_reason` carries it read-only next to `system_policy_available`, and `compose_capability_gate` logs it in one warning, e.g. `capability gate: the store's system-permission declaration is unreadable (the declaration declares no system permission); every capability is denied (fail closed)`. The gate still starts.
- Every gate composition holds an `MKStore`: HTTP and MCP through `OperationRouter.compose` (`access_service.mk_store`), the Worker projection through `caller_gate.governance_store()` (`M2/tests/test_execution_router.py::TestWorkerProjectionPerTask::test_full_grant_is_the_whole_worker_channel`).

**`authorize`** re-reads MK, so a grant revoked or a root moved since the precheck is a denial. Its outcome by mode:

| Mode | Outcome |
|---|---|
| `auto` | `Permit` (writes: `write_auto_approved`) |
| `session` | an active session → `Permit`; a recent operator denial → `session_request_recently_denied`; otherwise a session request is created → `GatePending` (`session_required`) |
| `confirmation` | `GatePending`; the router stages the pending record |

Approvals and polls re-enter the same method with the originating action:
- `PendingRef`: an operator approves a pending write.
- `SessionGrantRef`: an operator grants a read session.
- `PollRef`: every `access_poll`. Ownership is checked first (`ownership_violation`, anti-IDOR), then the current grant via a fresh `precheck`.

A pending request is intent, never a durable authorization.

**Reason tokens.** `GateReason` values are the access-service wire tokens (`unknown_action`, `unknown_client`, `unoccupied_slot`, `no_workspace_assigned`, `session_request_recently_denied`, `no_active_session_pending_approval`, `write_auto_approved`, `writes_require_confirmation`, `rejected_workspace_change`, `ownership_violation`, `move_requires_two_path_authorization`) plus `cluster_not_granted`. The Worker decodes `cluster_not_granted` as `capability_not_granted` (`EC/contracts/tool_failure_contract.py`). Any exception in steps 1 or 3 → `s1_unavailable` (fail-closed).

### `route_capability(client, action, params, channel)`

The generated adapter routes (MCP handlers, HTTP routes) call this one entry.

- **A file action** (`file_access`, every action in `action_registry.REGISTRY`) takes its file form: `route_read` / `route_write`, which share the four steps. It answers a `RoutedReadResult` or `RoutedWriteResult`. A single-path read result always carries the requested `path`.
- **Any other action** takes the generic route. It runs the same four steps over the `Executor` protocol and answers a `RoutedCapabilityResult`.
  - Only an `auto` grant executes there (`operation_router._GENERIC_MODES`); any other mode is refused `unsupported_action`. An approval wait (session / confirmation) has shape-specific state — a read-session request, a staged Hub record — that only the file routes know how to hold.
  - The generic route is proven by the test-only `tests/run` fixture and has no production consumer.

---

## Projection — `CapabilityProjection.resolve_capabilities(client, channel)`

The only projection input. It re-reads the client on each call, applies the same viability as `precheck`, and decides no call.

Rule:
- A tool is projected on a channel it declares when at least one of its actions holds a grant for that action's kind.
- A `special` tool (no actions; only `access_poll`) is projected when the client holds any grant in its cluster.

| Channel | When | Where |
|---|---|---|
| MCP | once at adapter spawn; the server registers that snapshot for the process lifetime | `MCPAdapter.projected_tools()` |
| Worker | every task | `M2/service.py` → `resolve_capabilities(WORKER_CLIENT_ID, WORKER_CHANNEL)` (`internal_2`, `"worker"`; both constants in `governance_bundle.py`) → bundle `permissions.allowed_tools` |
| HTTP | — | routes are static; every call is gated |

A grant change reaches an MCP tool list only when the client reconnects (new adapter process). A revocation is enforced at the next call on every channel (`cluster_not_granted`), listed or not.

---

## Action → kind map

`action_kinds[cluster] = {action: kind}`; `declared_kinds(cluster)` = its value set.

- For `file_access` it is derived from `action_registry.ActionCategory` (`registry_action_kinds`), e.g. `edit_dry_run → read`.
- A cluster whose actions route elsewhere passes its own map to `compose_capability_gate` (the test fixture: `{"tests": {"run": "run"}}`).
- The gate decides with the actually routed action. A multi-action tool is projected when any of its actions is granted. The call is then checked per action: a read-only grant allows an `access_edit` dry run and denies the real edit.

**Startup check.** `compose_capability_gate` lists grants naming an undeclared cluster or kind in one non-fatal warning. They are already fail-closed: a grant for an undeclared pair is never looked up. A stored entry of a system cluster is inert, so it is not reported.

**Grant vocabulary.** `grant_vocabulary()` lists every declared cluster except a system cluster, which is policy and not grantable. The catalog view (`clusters()`, `declared_kinds`, the descriptors) stays complete.

**Policy state, read only** (BL-194 B0-3; WO-SP-1). `system_policy_available` and `system_policy_reason` are read by `flow.OperationRouter.system_policy()` for GET `/ops/clients` (`system_policy`, `{available, reason}`); the gate gains no accessor and decides nothing for it. Unavailable: the reason is the same text the composition warning logs. The system clusters themselves (`projection.system_grants`) are not served.

---

## Catalog `special` vs adapter `EXPLICIT_HANDLERS`

These are two unrelated sets:

- **`special`** (`EC/contracts/tool_catalog.py`) is a catalog fact: a meta tool without an action. Only `access_poll` has it.
- **`EXPLICIT_HANDLERS`** is adapter-local: tools whose handler is hand-written because a generated route cannot carry their logic.
  - MCP: `access_edit`, `access_read_multi`, `access_poll`.
  - HTTP: `access_edit`, `access_read_multi`. Poll is realized by the Ops GET routes.

Every channel tool is exactly once generated or explicit (`EC/contracts/tests/test_adapter_parity.py`). Every one reaches `precheck`.

---

## Composition

`OperationRouter.compose(access_service, channel=...)` is the composition root's one call. It:
- builds the gate over the AccessService's MK store and approval stores (`compose_capability_gate`);
- binds it to the ConfirmationHub, so approvals re-enter it;
- holds the AccessService's populated executor registry.

Each adapter composes one router: MCP `channel="mcp"`, HTTP `channel="http"`.

---

## Verification

```powershell
cd <lane root>
.venv\Scripts\python.exe -m pytest Gepetto\M2\policy\tests Gepetto\M2\flow\tests -q
.venv\Scripts\python.exe -m pytest Gepetto\EC\contracts\tests\test_module_admission.py Gepetto\EC\contracts\tests\test_transport_pins.py -q
.venv\Scripts\python.exe -m pytest Gepetto\MK\governance\tests\test_d0_preservation.py -q
```

- **Gate units:** `M2/policy/tests/test_capability_gate.py`, covering each status and reason, TOCTOU and projection.
- **Second shape + removal order:** `EC/contracts/tests/test_module_admission.py`.
- **Channel differences:** `EC/contracts/tests/test_transport_pins.py`.
- **Preservation of effective authorization:** `MK/governance/tests/test_d0_preservation.py`.

The two policy test modules are Family evidence in the DevInfra catalog:
`tests/test_capability_gate.py` is the oracle of `m2.capability_gate`;
`tests/test_granular_actions.py` is the oracle of `m2.worker_policy_actions` and a
WIRING member of `m2.action_vocabulary`.

Tests marked `tier_b` (shape or format only, no consequential fault) run only in the T3
full run; T1/T2 plans deselect them.
