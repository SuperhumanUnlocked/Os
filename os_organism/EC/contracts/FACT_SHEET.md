# EC Contracts — Fact Sheet

**Component:** EC contracts — the declaration authority
**Path:** `os_organism/EC/contracts/`

---

## What it is

A pure library with no service, no state and no I/O: the declarations every channel and runtime
layer projects from. It imports nothing outside itself except the standard library (enforced by its
tests). Consumers (file service adapters, Worker, M²) import these values; they never re-type them.

## Interface ownership

| Module | Declares (sole owner) |
|---|---|
| `tool_catalog.py` | the tool set, per-tool text and parameter schemas, channel membership (MCP, HTTP, Worker). Also the two `observer_control` entries (`observer_request_scan`, `observer_configure_schedule`): on no channel, each with an `operator_route` (`POST /ops/observer/request-scan`, `/configure-schedule`); their `scope` enum (`production`, `lane_1`, `lane_2`, `development`, `all`) must equal the executor's `SCOPES` (bound in `EC/file_service/tests/test_observer_control_governed.py`) |
| `capability_manifest.py` | one typed, validated record per tool, built from the catalog (actions, cluster, exposure, bounds keys, poll binding, operator route, MCP signature). Declared clusters: `file_access`, `observer_control`. Exposure tokens: `tool`, `ops-route`, `internal-loop`, `not-exposed`, `operator-route` (HTTP only: the entry's one realization is an S1 operator route; the validator refuses such an entry with a channel, an `http_endpoint` or `special`). `write_tool_names()` counts Worker-channel tools only |
| `facet_model.py` | the closed set of schema facets and how each projection carries or omits them |
| `domains/fileops.py` | the `file_access` values: input constraints, find-type set, refusal reasons, reduction events (`ReductionEvent`) |
| `tool_failure_contract.py` | failure classes, issue codes, remediation texts, per-projection emission policy (e.g. wire `cluster_not_granted` → class `capability_not_granted`) |
| `governance_diagnostics.py`, `governance_vocab.py` | the governance diagnostic DTO and its value enums |
| `containment.py`, `execution.py`, `executor_registry.py` | containment evidence, the prepare/execute contract, the action → executor map |
| `local_host.py` | the local Host guard every HTTP service adds outermost (DNS-rebinding defence): `ALLOWED_HOST_NAMES` (`127.0.0.1`, `localhost`, `[::1]`), parser `host_name()`, ASGI class `LocalHostGuard` (421 `host_not_allowed` / 400 `host_invalid`; the body names the received host and the three names), `TEST_CLIENT_HOST` (`testserver`, admitted only by the Access in-process factory `create_app()`). Imported by Access, Router, Workerbee and M² (`M2/service.py`; an M²→EC edge counted in `tools/check_import_boundaries.py`) |

How M² decides with these declarations: `os_organism/M2/policy/FACT_SHEET.md`.

---

## Tests and the property each protects

`os_organism/EC/contracts/tests/`, run with the repo interpreter from `<LaneRoot>`:

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/contracts -q
```

Most of the runtime is `test_module_admission.py`.

### Consequential properties (a failure lets something inadmissible happen)

| Property | Where |
|---|---|
| Every channel registers exactly the catalog's tools; assembly refuses an unknown or model-less tool | `test_adapter_parity.py`, `test_tool_catalog.py` (`TestChannelMembership`, `TestWorkerProjection`) |
| Manifest and M² action registry agree: same actions and parameters; read/write classification matches the MCP hint | `test_capability_manifest.py` (cross-layer section) |
| An enforced bound or enum is one object from contract to runtime; no seam file re-types a declared value | `test_conformance_matrix.py` (`test_enforced_bound_…`), `test_runtime_alignment.py` (identity and seam scans), `test_domain_fileops.py` (string-length site, file_ops bindings) |
| The host path (`resolved_path`) never leaves through the Worker body or the default HTTP body | `test_governance_diagnostics.py::TestResolvedPathNotLeaked` |
| Containment and execution: an uncontained operation is never prepared, scope must match the client, the first failing endpoint wins, refusals name their endpoint | `test_containment.py`, `test_execution_contracts.py` |
| Executor routing: a duplicate action is refused and the map stays unchanged; unregistration is by binding and identity | `test_executor_registry.py` |
| A second, non-file executor shape is admitted, gated, executed, timed out (process tree killed) and removed through the production seams; a denial runs nothing | `test_module_admission.py` (fixture `tests/fixtures/run_tests_executor.py`, action `tests/run`) |
| Only a local Host reaches an app: the Host table (allowed names with/without port, foreign, LAN IP, machine name, lookalikes, missing, repeated, malformed) with exact refusal bodies; the test host passes only a guard given it; Router, Workerbee and M² refuse a foreign Host and answer health with an allowed one | `test_local_host.py`; guard outermost in every served app: `EC/bootstrap/tests/test_facts.py::test_every_served_app_has_the_local_host_guard_outermost` |

### Shape, vocabulary and text (a failure gives a wrong schema, text or classification)

| Property | Where |
|---|---|
| Declared facets reach both model projections; holes are justified by declared topology | `test_conformance_matrix.py` |
| Declared defaults reach every runtime layer (MCP handler, HTTP model, M² params, file_ops) | `test_runtime_alignment.py::test_layer_default_is_the_declared_object` |
| Facet meta-model is closed and self-consistent; lookups fail closed | `test_facet_model.py` |
| Manifest validator refuses malformed records; declared exposure shapes | `test_capability_manifest.py` |
| Failure taxonomy is total and specific; emission follows the declared policy; terminal denials carry no retry directive | `test_tool_failure_contract.py` |
| Governance DTO field sets, serialisation and enums; consumers use the DTO | `test_governance_diagnostics.py` |
| fileops vocabulary, refusal reasons, reduction-event wire contract | `test_domain_fileops.py` |
| MCP docstrings follow the house rules; MCP text is a verbatim subset of the canonical text; no tool text assumes a root | `test_tool_catalog.py::TestMcpText`, `test_d10_canonical_text.py` |
| Structural refusals of malformed contract objects; contracts import no forbidden package | `test_execution_contracts.py`, `test_containment.py`, `test_executor_registry.py` |
| Today's channel differences (HTTP vs MCP vs Worker) over the real adapters, one test per pinned row | `test_transport_pins.py` |

Several modules also exercise code outside this directory (file service adapters, Worker tool
schema, M² action registry and gate, MK governance `testing`); their failures can originate there.

---

## Tier rule

Tests marked `tier_b` (input-variant and lookup tables, mostly) run only in the T3 full run; T1/T2
plans deselect them (`-m "not tier_b"`). The marker is registered in the root `pytest.ini`. A manual
run like the one above includes them. Keep at least one non-`tier_b` test in every DevInfra-bound
module, or it collects nothing at T1/T2.

---

## DevInfra selectors — read before renaming, moving or deleting anything here

DevInfra (Test Center: Families, planner, catalogs) is not in the product tree; read its selected
export (`.git/gepetto-devinfra/<sha>/`, `os_devinfra/quality/`). It binds this tree in three ways:

1. **Family triggers name source files** here: `catalog_shared.py` (`tool_catalog.py`,
   `facet_model.py`, `tool_failure_contract.py`, `governance_diagnostics.py`, `governance_vocab.py`,
   `__init__.py`, `domains/__init__.py`), `catalog_s1.py` (`domains/fileops.py`,
   `capability_manifest.py`, `tool_catalog.py`), `catalog_scoped.py`; `catalog_capabilities.py`
   owns the `os_organism/EC/contracts` root.
2. **Proof slots bind tests by tag**: a test carries `pytest.mark.os_organism_proof("<slot>")`;
   `catalog_slots.py` defines each slot and its allowed roots (many slots allow only
   `os_organism/EC/contracts`). Slot `ec_contracts.declaration_authority.oracle` is a root slot:
   every collected node under this directory. A tag outside its allowed roots is refused
   (`SLOT_OUTSIDE_ROOT`); a slot left with no collected node fails the catalog build (`SLOT_EMPTY`).
3. **Every file added under this directory plans a GLOBAL run** (`contracts` is a structural path
   component of the planner: an introduction here always broadens to GLOBAL).

Before renaming or deleting a source module, a test module, class or function, or a proof mark here,
grep both the product tree and the export's `os_devinfra/quality/catalog_*.py` for the path and the
slot id.

---

## Known skip

`test_module_admission.py::test_d_timeout_kills_the_process_tree` is parametrized `nt`/`posix`; the
other platform's case is skipped, so one skip is normal.
