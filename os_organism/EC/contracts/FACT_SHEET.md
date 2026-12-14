# EC Contracts — Fact Sheet

**Component:** `os_organism.EC.contracts` (`os_organism/EC/contracts/`)
**Purpose:** The declaration authority: a pure library (no service, state or I/O, standard-library imports only) holding the tool, capability, failure, containment and execution declarations every channel and runtime layer projects from. Consumers (File Service adapters, Workerbee, M²) import these values and never re-type them.
**Fact Sheet Version:** v2.0.0
**Describes Code Version:** Lane 1 `5788da1a34b46b3348c999976146178c34628912`
**Last Updated:** 2026-12-14
**Maintainer:** PM2 (BL-205 review stream)
**Status:** Production-Ready

---

## Interface

| Module | Declares (sole owner) |
|---|---|
| `tool_catalog.py` | the tool set, per-tool text and parameter schemas, channel membership (MCP, HTTP, Worker). The two `observer_control` entries (`observer_request_scan`, `observer_configure_schedule`) are on no channel, each with an `operator_route` (`POST /ops/observer/request-scan`, `/configure-schedule`); their `scope` enum (`production`, `lane_1`, `lane_2`, `development`, `all`) must equal the executor's `SCOPES` (`EC/file_service/tests/test_observer_control_governed.py`) |
| `capability_manifest.py` | one typed, validated record per tool, built from the catalog: actions, cluster, exposure, bounds keys, poll binding, operator route, MCP signature. Clusters: `file_access`, `observer_control`. Exposure tokens: `tool`, `ops-route`, `internal-loop`, `not-exposed`, `operator-route` (HTTP only: the entry's one realization is an S1 operator route; the validator refuses such an entry with a channel, an `http_endpoint` or `special`). `write_tool_names()` counts Worker-channel tools only |
| `facet_model.py` | the closed set of schema facets and how each projection carries or omits them |
| `domains/fileops.py` | `file_access` values: input constraints, find-type set, refusal reasons, reduction events (`ReductionEvent`), `DEFAULT_EXCLUDED_DIRS`, `MAX_RESULTS` |
| `tool_failure_contract.py` | failure classes, issue codes, remediation texts, per-projection emission policy (e.g. wire `cluster_not_granted` → class `capability_not_granted`) |
| `governance_diagnostics.py`, `governance_vocab.py` | the governance diagnostic DTO and its value enums |
| `containment.py`, `execution.py`, `executor_registry.py` | containment evidence, the prepare/execute contract, the action → executor map |
| `local_host.py` | the local Host guard (below) |

How M² decides with these declarations: `os_organism/M2/policy/FACT_SHEET.md`.

### `LocalHostGuard` (`local_host.py`)

The DNS-rebinding defence added **outermost** by the Access HTTP service, Router, Workerbee and M² (`M2/service.py`; the M²→EC edge is counted in `tools/check_import_boundaries.py`). It is not authentication and checks only the `Host` header, not the peer address. The MCP-over-HTTP origin does not use it (its admission is the Cloudflare assertion: `EC/file_service/FACT_SHEET.md` §3).

| Input `Host` | Answer |
|---|---|
| host part exactly one of `ALLOWED_HOST_NAMES` (`127.0.0.1`, `localhost`, `[::1]`), case-insensitive, any port | admitted |
| any other name (foreign, LAN IP, machine name, lookalike) | 421 `host_not_allowed`; body names the received host and the three names |
| missing, repeated or malformed | 400 `host_invalid` |

Parser `host_name()`. Names are a constant, not configuration. `TEST_CLIENT_HOST` (`testserver`) is admitted only by a guard given it explicitly: the Access in-process factory `create_app()`, never a served socket. No route (health included) runs before the guard.

---

## Consequential properties

A failure here lets something inadmissible happen. Tests in `os_organism/EC/contracts/tests/`.

| Property | Where |
|---|---|
| Every channel registers exactly the catalog's tools; assembly refuses an unknown or model-less tool | `test_adapter_parity.py`, `test_tool_catalog.py` (`TestChannelMembership`, `TestWorkerProjection`) |
| Manifest and M² action registry agree: same actions and parameters; read/write classification matches the MCP hint | `test_capability_manifest.py` (cross-layer section) |
| An enforced bound or enum is one object from contract to runtime; no seam file re-types a declared value | `test_conformance_matrix.py` (`test_enforced_bound_…`), `test_runtime_alignment.py`, `test_domain_fileops.py` |
| The host path (`resolved_path`) never leaves through the Worker body or the default HTTP body | `test_governance_diagnostics.py::TestResolvedPathNotLeaked` |
| Containment and execution: an uncontained operation is never prepared, scope must match the client, the first failing endpoint wins, refusals name their endpoint | `test_containment.py`, `test_execution_contracts.py` |
| Executor routing: a duplicate action is refused and the map stays unchanged; unregistration is by binding and identity | `test_executor_registry.py` |
| A second, non-file executor shape is admitted, gated, executed, timed out (process tree killed) and removed through the production seams; a denial runs nothing | `test_module_admission.py` (fixture `tests/fixtures/run_tests_executor.py`, action `tests/run`) |
| Only a local Host reaches an app, with exact refusal bodies; Router, Workerbee and M² refuse a foreign Host and answer health with an allowed one | `test_local_host.py`; outermost in every Python HTTP app the bootstrap campaign serves (derived from its service table): `EC/bootstrap/tests/test_facts.py::test_every_served_app_has_the_local_host_guard_outermost` |
| Terminal denials carry no retry directive; emission follows the declared policy | `test_tool_failure_contract.py` |
| Today's channel differences (HTTP vs MCP vs Worker) over the real adapters, one test per pinned row | `test_transport_pins.py` |

Shape, vocabulary and text properties (facets, defaults per layer, manifest validator, governance DTO, fileops vocabulary, MCP text rules) live in the module named after each declaration file (`test_<module>.py`, plus `test_d10_canonical_text.py`). Several tests exercise code outside this directory (File Service adapters, Worker tool schema, M² action registry and gate, MK governance `testing`); a failure can originate there.

---

## Dependencies

**Requires:** the standard library only (enforced by its tests).
**Used By:** `EC/file_service` (adapters, executors, bounds), `EC/workerbee` (`tool_schema.py`, `tool_result_projection.py`), `M2` (policy, action registry, gate, `M2/service.py`), `EC/router` (`LocalHostGuard`).

---

## DevInfra selectors — read before renaming, moving or deleting anything here

DevInfra (Families, planner, catalogs) is not in the product tree; read its selected export (`.git/gepetto-devinfra/<sha>/`, `os_devinfra/quality/`). It binds this tree three ways:

1. **Family triggers name source files** here: `catalog_shared.py` (`tool_catalog.py`, `facet_model.py`, `tool_failure_contract.py`, `governance_diagnostics.py`, `governance_vocab.py`, `__init__.py`, `domains/__init__.py`), `catalog_s1.py` (`domains/fileops.py`, `capability_manifest.py`, `tool_catalog.py`), `catalog_scoped.py`; `catalog_capabilities.py` owns the `os_organism/EC/contracts` root.
2. **Proof slots bind tests by tag:** a test carries `pytest.mark.os_organism_proof("<slot>")`; `catalog_slots.py` defines each slot and its allowed roots (many allow only `os_organism/EC/contracts`). Slot `ec_contracts.declaration_authority.oracle` is a root slot: every collected node under this directory. A tag outside its allowed roots is refused (`SLOT_OUTSIDE_ROOT`); a slot left with no collected node fails the catalog build (`SLOT_EMPTY`).
3. **Every file added under this directory plans a GLOBAL run:** `contracts` is a structural path component of the planner (`planner._STRUCTURAL_COMPONENTS`).

Before renaming or deleting a source module, a test module, class or function, or a proof mark here, grep both the product tree and the export's `os_devinfra/quality/catalog_*.py` for the path and the slot id.

---

## Gotchas

- **`tier_b` deselection:** tests marked `tier_b` run only in the T3 full run; T1/T2 plans deselect them (`-m "not tier_b"`, marker registered in the root `pytest.ini`). Keep at least one non-`tier_b` test in every DevInfra-bound module, or it collects nothing at T1/T2.
- **One skip is normal:** `test_module_admission.py::test_d_timeout_kills_the_process_tree` is parametrized `nt`/`posix`; the other platform's case skips.

---

## Test/Smoke

```powershell
.\.venv\Scripts\python.exe -m pytest os_organism/EC/contracts -q
```

From `<LaneRoot>` with the repo interpreter; a manual run includes `tier_b`. Most of the runtime is `test_module_admission.py`.
