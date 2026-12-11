# EC Contracts — Fact Sheet

**Component:** EC contracts (declaration authority)
**Path:** `os_organism/EC/contracts/`

---

## What it is

A pure library with no service, no state and no I/O: the declarations every channel and runtime layer projects from. It imports nothing outside itself except the standard library. The tests enforce this direction.

| Module | Declares |
|---|---|
| `tool_catalog.py` | The tool set, per-tool text and parameter schemas, and channel membership (MCP, HTTP, Worker); since BL-192 AP-6b also the two `observer_control` entries (`observer_request_scan`, `observer_configure_schedule`), which are on no channel and carry an `operator_route`; their `scope` enum is `production`, `lane_1`, `lane_2`, `development`, `all` (WO-7-F), equal to the executor's `SCOPES` |
| `capability_manifest.py` | One typed, validated record per tool, built from the catalog (actions, cluster, exposure, bounds keys, poll binding, operator route, MCP signature). Declared clusters: `file_access`, `observer_control`. Exposure tokens: `tool`, `ops-route`, `internal-loop`, `not-exposed`, `operator-route` (HTTP only: the entry's one realization is an S1 operator route; the validator refuses such an entry with a channel, an `http_endpoint` or `special`). `write_tool_names()` counts worker-channel tools only |
| `facet_model.py` | The closed set of schema facets and how each projection carries or omits them |
| `domains/fileops.py` | The file_access values: input constraints, the find-type set, refusal reasons, reduction events |
| `tool_failure_contract.py` | Failure classes, issue codes, remediation texts and the per-projection emission policy |
| `governance_diagnostics.py`, `governance_vocab.py` | The governance diagnostic DTO and its value enums |
| `containment.py`, `execution.py`, `executor_registry.py` | Containment evidence, the prepare/execute contract, and the action → executor map |
| `local_host.py` | The local Host guard every HTTP service adds outermost (BL-194 B0-2, DNS rebinding): the closed name set `ALLOWED_HOST_NAMES` (`127.0.0.1`, `localhost`, `[::1]`), the `Host` parser `host_name()`, the ASGI class `LocalHostGuard` (421 `host_not_allowed` / 400 `host_invalid`, the body names the received host and the three names) and `TEST_CLIENT_HOST`, admitted only by the Access in-process factory `create_app()`. Standard library only, no state, no I/O of its own. Access, Router and Workerbee import it inside EC; M2's import is the one PL-certified M2→EC edge of the import-boundary baseline |

Consumers (file service adapters, Worker, M2) import these values; they do not re-type them.

---

## Tests and the property each protects

`os_organism/EC/contracts/tests/`, run with the repo interpreter:

```
.\.venv\Scripts\python.exe -m pytest os_organism/EC/contracts -q
```

About 600 cases, about 14 s; most of that is `test_module_admission.py`.

### Consequential properties (a failure lets something inadmissible happen)

| Property | Where |
|---|---|
| Every channel registers exactly the catalog's tools; assembly refuses an unknown or model-less tool | `test_adapter_parity.py`, `test_tool_catalog.py` (`TestChannelMembership`, `TestWorkerProjection`) |
| Manifest and M2 action registry agree: same actions and parameters, and read/write classification matches the MCP hint | `test_capability_manifest.py` (cross-layer section) |
| An enforced bound or enum is one object from contract to runtime; no seam file re-types a declared value | `test_conformance_matrix.py` (`test_enforced_bound_…`), `test_runtime_alignment.py` (identity and seam scans), `test_domain_fileops.py` (string-length site, file_ops bindings) |
| The host path (`resolved_path`) never leaves through the Worker body or the default HTTP body | `test_governance_diagnostics.py::TestResolvedPathNotLeaked` |
| Containment and execution invariants: an uncontained operation is never prepared, scope must match the client, the first failing endpoint wins, refusals name their endpoint | `test_containment.py`, `test_execution_contracts.py` |
| Executor routing: a duplicate action is refused and the map stays unchanged; unregistration is by binding and identity | `test_executor_registry.py` |
| A second, non-file executor shape is admitted, gated, executed, timed out (process tree killed) and removed through the production seams; a denial runs nothing | `test_module_admission.py` |
| Only a local Host reaches an app: the Host table (allowed names with and without port, foreign, LAN IP, machine name, lookalikes, missing, repeated, malformed) with exact refusal bodies; the test host passes only a guard given it; Router, Workerbee and M2 refuse a foreign Host and answer their health route with an allowed one | `test_local_host.py` (which served apps carry the guard outermost: `EC/bootstrap/tests/test_facts.py::test_every_served_app_has_the_local_host_guard_outermost`) |

### Shape, vocabulary and text (a failure gives a wrong schema, text or classification, not a critical state)

| Property | Where |
|---|---|
| Declared facets reach both model projections; holes are justified by declared topology | `test_conformance_matrix.py` |
| Declared defaults reach every runtime layer (MCP handler, HTTP model, M2 params, file_ops) | `test_runtime_alignment.py::test_layer_default_is_the_declared_object` |
| Facet meta-model is closed and self-consistent; lookups fail closed | `test_facet_model.py` |
| Manifest validator refuses malformed records; declared exposure shapes | `test_capability_manifest.py` |
| Failure taxonomy is total and specific; emission follows the declared policy; terminal denials carry no retry directive | `test_tool_failure_contract.py` |
| Governance DTO field sets, serialisation and enums; consumers use the DTO | `test_governance_diagnostics.py` |
| fileops domain vocabulary, refusal reasons and the reduction-event wire contract | `test_domain_fileops.py` |
| MCP docstrings follow the house rules; the MCP text is a verbatim subset of the canonical text; no tool text assumes a root | `test_tool_catalog.py::TestMcpText`, `test_d10_canonical_text.py` |
| Structural refusals of malformed contract objects; contracts import no forbidden package | `test_execution_contracts.py`, `test_containment.py`, `test_executor_registry.py` |
| Today's channel differences (HTTP vs MCP vs Worker, rows R4–R28) over the real adapters | `test_transport_pins.py` |

Several of these modules also exercise code outside this directory (file service adapters, Worker tool schema, M2 action registry and gate, MK governance testing). Their failures can come from there.

---

## Tier rule

Tests marked `tier_b` (input-variant and lookup tables, mostly) run only in the T3 full run; T1/T2 plans deselect them (`-m "not tier_b"`). The marker is registered in the root `pytest.ini`. A manual run like the one above includes them. A pinned module must keep at least one test without the marker, or it collects nothing at T1/T2.

---

## DevInfra selectors

DevInfra's catalogs name selectors in this tree: the directory itself, and specific modules, classes and functions. Before renaming or deleting a test module, class or function here, grep both the product tree and the active DevInfra export catalogs (`catalog_shared.py`, `catalog_s1.py`, `catalog_m2.py`, `catalog_capabilities.py`). Any file added under this directory plans a GLOBAL run.

---

## Known skip

`test_module_admission.py::test_d_timeout_kills_the_process_tree` is parametrized per platform. On Windows the `posix` case is skipped (and on POSIX the `nt` case), so one skip is normal.
