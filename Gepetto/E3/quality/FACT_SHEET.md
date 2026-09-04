# E³ Test Center — operating and recovery reference

Cold-start reference for the agent or executor driving a development gate: what the
Test Center computes, what it refuses, and how to read the refusal.

**This sheet states behaviour, never policy.** `D:\Gepetto_PM\master.md` §6 is normative
for what *may* be run and what a gate *means*; this describes what the library *does*.
Where they disagree, `master.md` wins and this sheet is the thing that is wrong. Runtime
truth is the live catalog, the plan on disk and the receipts; anything printed is a
projection of those, never their source.

Every claim below cites `file:line` on this branch, or the test that proves it.

---

## 1. What this is

`Gepetto/E3/quality/` is a **library**, not a CLI. A gate is three moves: build a
ChangeSet, plan against the catalog, execute the plan's batches through the wrapper.
There is no development-plan command; the owning PM/EX calls the API
(`Gepetto/E3/quality/__init__.py:70-71`) and writes the plan outside the worktree.

The planner emits `T1` or `T2` and **cannot emit a development T3** — `GateLevel` has
exactly `T1`/`T2`/`T3` (`contracts.py:190`), `plan_development` sets only the first two
(`planner.py:305-317`), and `validate_development_plan` refuses anything else
(`execution.py:468-469`). T0 is not a planner concept at all: it appears nowhere in
`GateLevel`, and is a wrapper-only label (`tools/lane-exec.ps1:144-145`).

---

## 2. Boundaries and sources of truth

| Source | Where | What it is authoritative for |
|---|---|---|
| **Catalog** | `catalog.py:362` `representative_catalog(ctx)` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Assembled in-process from eight modules (`catalog.py:365-377`); there is no catalog file to read. |
| **Ownership inventory** | `Gepetto/E3/devtools/ownership_inventory.json` | The declared debt of nodes no Family claims. Shrink-only. |
| **Timing store** | `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (`gate_timing.py:64-70`) | Rolling gate cost. **Diagnostic only** — never gate-relevant. |

The catalog is content-addressed: `catalog.digest` feeds the ChangeSet, the plan and
every receipt, so a catalog edit invalidates a plan built before it
(`planner.py:207-208`, `execution.py:470`).

**Live shape on this branch** (`representative_catalog`, standard context): 88 Families,
353 members, 11 owner boundaries, 4 provider contexts
(`pytest`, `pytest_elevated`, `full_pytest`, `powershell_smoke`), **no** irrelevant
surfaces, and two machine-consumed documents. The full per-Family map is §10, generated.

Edge quality across those 88: `DERIVABLE_COMPLETE` 45, `INCOMPLETE` 31, `EXPLICIT` 12.
Member roles: `oracle` 238, `wiring` 88, `non_vacuity` 26, `diagnostic` 1
(`contracts.py:172-176`).

**Every Family carries an evidence category and an observation scope** (BL-138 AP-10):
`evidence_category` is `product` | `devinfra` | `cross`, re-derived structurally and
refused if it differs (`tests/test_evidence_category.py`); `observation_scope` is
`bounded` | `repo_wide` | `not_assessed`, declared and only ever *refutable*. Live:
product 61 · devinfra 18 · cross 9, and of the devinfra set 14 `bounded` / 4 `repo_wide`.
Only `devinfra` + `bounded` may be omitted at T3, and only when the invocation narrows
with it (§4).

**Wiring and diagnostic evidence cannot stand in for a proof.** `semantic_proof_required`
demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required`
demands a required `NON_VACUITY` member; a `DIAGNOSTIC` member may never be required, and
a `SELF_DERIVED` member may never be an oracle (`contracts.py:281-284`,
`contracts.py:370-379`). All four are construction-time refusals: a catalog that breaks
them does not load.

**Boundaries with `complete=True`:** `M2`, `EC.Bootstrap`, `EC.Contracts`,
`EC.DeviceAgents`, `EC.Registry`, `EC.Router`, `EC.WorkerBee`, `Gepetto.Config`, `MK`.
`complete=False`: `S1`, `E3` (`catalog.py:410-460`). Only a `complete=True` boundary can
contain a T2; the rest fall through to GLOBAL (§4).

**The capability contract** (`catalog_capabilities.py:167-190`): one Family per
capability; its ORACLE member is exactly the module root and exactly one; WIRING members
are permitted, must be `INDEPENDENT`, and must lie **outside** the prefix. Completeness is
structural — prefix trigger plus directory member — so a file added under the prefix is
triggered and executed the day it lands, with no catalog edit
(`catalog_capabilities.py:36-42`). A capability that is also a library needs a second,
cross-domain Family for its outside consumers — `cross.worker_tool_surface`,
`cross.governance_library_surface` (`catalog_capabilities.py:68-77`).

---

## 3. Entry points

    representative_catalog(required_context)      catalog.py:362
    collect_development_changeset(...)            source.py  (via __init__.py:71)
    plan_development(changeset, catalog)          planner.py:201
    validate_development_plan(plan, catalog)      execution.py:460
    execute_plan_batch(...)                       execution.py:986
    validate_plan_satisfaction(...)               execution.py:1143

T3 is a separate lifecycle in the same package: `plan_integration(...)`
(`integration.py:218`) wraps `plan_development` and re-stamps the result as
`GateLevel.T3` / `PlanLifecycle.INTEGRATION` bound to a candidate fingerprint
(`integration.py:228-247`). Under `IntegrationPolicy.REQUIRE_FULL_PYTEST`
(`integration.py:115`) it *drops* every `pytest`/`full_pytest` batch and appends one
`_full_batch` binding the complete catalog (`integration.py:231-237`).

The execution boundary for T0/T1/T2 is `tools\lane-exec.ps1`; T3 runs through the
`dev-lanes` controller (see `tools/dev-lanes.FACT_SHEET.md`).

---

## 4. How a plan is decided

`plan_development` (`planner.py:201`) walks the surfaces of the ChangeSet. Deleted
counterparts of renames are surfaced separately (`planner.py:86-88`); ADDED, RENAMED and
UNTRACKED are marked `introduced` (`planner.py:83`).

**Trigger matching is one function**, shared by planning and by the catalog's own guards:
`trigger_matches` — prefix when the trigger ends `/**`, exact equality otherwise
(`contracts.py:78-88`).

**Provenance is measured first, outside the loop** (`planner.py:222-228`): every Family
any changed path triggers, computed before the loop can short-circuit on a broadening
surface. Without that, `Gepetto/E3/quality/execution.py` — both a `SHARED_GLOBAL_SURFACE`
and a real trigger — would never be seen as triggered (`planner.py:216-221`).

**Order of decision per surface** (`planner.py:230-284`):

1. **Irrelevant surface** → skipped entirely (`planner.py:231`). The live catalog
   declares none since BL-138 AP-10 WO-D; the rule below replaced the one entry it had.
2. **Documentation-only surface** → skipped entirely, **before** the special global
   reasons. `master.md` §6.1: a document that is non-executable, not machine-consumed and
   not catalogued needs no gate. A `/**` prefix does **not** catalogue it (PL ruling
   2026-09-03) — only an exact trigger, or a named consumer in
   `catalog.machine_consumed_documents`, keeps a document triggerable. Two documents are
   consumed today: `tools/dev-lanes.FACT_SHEET.md` and this sheet, whose §10 is generated
   and guarded. Order matters: `_special_global_reason` would otherwise send every `.md`
   under `Gepetto/E3/quality/` to GLOBAL before any trigger was read.
3. **Special global reason** (`planner.py:108-127`), checked before any trigger:
   - path is `catalog.py`, `catalog/…` or `catalog_*` → `CATALOG_CHANGE`
   - any other path under `Gepetto/E3/quality/` → `SHARED_GLOBAL_SURFACE`
   - `.coveragerc`, `pyproject.toml`, `pytest.ini` or any `*/conftest.py`
     → `GLOBAL_TEST_INFRA_CHANGE` (`planner.py:44-46`)

   Each sets the GLOBAL fallback and stops looking at this surface.
4. **Matching Families** (`planner.py:240-273`):
   - an *introduced* **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` family
     naming it by an **exact** trigger → `STRUCTURAL_EXPANSION` → GLOBAL
     (`planner.py:245-253`; `_exact_trigger` at `planner.py:92`)
   - `EXPLICIT` or `DERIVABLE_COMPLETE` → the Family is selected, bounded
   - owner `Shared`, or `fallback == "GLOBAL"` → `SHARED_GLOBAL_SURFACE` → GLOBAL
   - no boundary for the owner → `UNKNOWN_SEMANTIC_OWNER` → GLOBAL
   - boundary `complete` → `INCOMPLETE_EDGE`, owner recorded for containment
   - boundary not `complete` → `INCOMPLETE_EDGE` → GLOBAL
5. **No matching Family** (`planner.py:275-284`): introduced + structural →
   `STRUCTURAL_EXPANSION` → GLOBAL; else an owner from `owner_for_path` →
   `INCOMPLETE_EDGE` + containment; else `UNMAPPED_CHANGED_PATH` → GLOBAL.

**Structural** means any path under `Gepetto/E3/quality/`, or a path whose components
include `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or whose stem ends
`_adapter`/`_contract`/`_provider`/`_route` or starts with those prefixes
(`planner.py:96-105`, `planner.py:47-50`).

**Outcome** (`planner.py:305-317`): GLOBAL fallback → every Family selected, `T2`;
otherwise affected owners → the union of their boundaries' `blocking_family_ids`, `T2`;
otherwise `T1`. A recorded owner whose boundary is not `complete` raises rather than
silently narrowing (`planner.py:312`).

**The D26 conservative sweep** (`planner.py:293-303`): if any reason is `CATALOG_CHANGE`,
or any changed path is `contracts.py` / `execution.py` / `integration.py` / `planner.py`
(`planner.py:59-64`), then every Family carrying a required member with a deselected
marker is forced `TRIGGERED`. On this branch that is 6 Families. Finally
`triggered &= selected` (`planner.py:319`).

---

## 5. From plan to attestation

**Batching** (`planner.py:142-198`). Members are grouped by
`(provider, digest(execution context))` and one `ProviderBatch` is emitted per group,
id = `batch:` + 20 hex of a domain-separated digest over provider, members and context
(`planner.py:130-139`).

Two rules decide what enters a batch:

- **Binding.** `member_is_bound` (`contracts.py:147-158`) — a required member with a
  deselected marker is claimed **only** when its Family is triggered. Untriggered means
  neither executed nor attested, so the claim and the execution are the same set.
- **Substitution.** A `pytest` member with **no** deselected markers may be replaced by
  the `full_pytest` provider when the plan is a GLOBAL fallback (`planner.py:170-177`,
  `full_pytest_substitution=global_fallback` at `planner.py:332`). A member the full run
  deselects is exempted and stays on an ordinary pytest batch that really runs it.

**Full-pytest scope and deselection** (`execution.py:95`, `execution.py:109-119`):
scope is the `Gepetto` package (default-include, so a new tree cannot be silently
omitted); development deselects `("live", "process")`, integration deselects `("live",)`
only, because T3's policy batch attests the complete catalog.

**Execution authority belongs to the batch, not the gate number.** The context is checked
three times — batch vs. live provider context at plan validation (`execution.py:498`),
actual vs. required before running (`execution.py:1025`, diagnosed field-by-field by
`context_field_diff`, `execution.py:378`), and the receipt's recorded context vs. required
at satisfaction (`execution.py:1172`). Each is an exact equality on the **whole**
`ExecutionContext` — privilege, lane, worktree, interpreter, execution owner,
serialization and target identity together, never privilege alone. An execution in the
wrong context therefore cannot become evidence. `validate_plan_satisfaction` also refuses
any batch whose outcome is not `PASS` (`execution.py:1175-1176`).

**Execution.** `execute_plan_batch` (`execution.py:986`) resolves the basetemp, builds the
invocation, runs it, probes the source before and after, attests one `Attestation` per
member (`execution.py:1095-1105`), and returns an `ExecutionReceipt`.
`ProviderOutcome` is closed: `PASS` / `FAIL` / `EXECUTION_ERROR` (`contracts.py:212-215`).

**Member coverage.** Every pytest-family batch runs with the `gepetto_node_trace` plugin
(`TRACE_OPTION = --gepetto-node-trace`, `TRACE_SCHEMA = gepetto-node-trace-v3`,
`gepetto_node_trace.py:36-37`). The v3 trace carries outcome **and** duration per node;
`load_node_trace` fails closed on any shape that is not exactly v3 — a v1 or v2 file is
rejected, not upgraded (`member_coverage.py:239-252`).

**Timing** is written after the receipt exists and outside everything that decides it
(`execution.py:1123-1131`), wrapped so a timing failure can never change a verdict
(`execution.py:1138-1139`).

**Canonical bytes.** Every digest and every written payload goes through `canonical_json`
— sorted keys, no NaN, no whitespace — and **floats are refused outright**
(`identity.py:43-44`, `identity.py:57-66`). Digests are domain-separated
(`identity.py:68-74`); `digest_content` hashes exact bytes, so LF and CRLF are
deliberately different identities (`identity.py:76-80`).

---

## 6. Configuration and dependencies

**Markers.** `DESELECTABLE_MARKERS = ("live", "process")` (`contracts.py:47`) — the only
two a member may declare. They are registered **beside their tests**, not in the root
`pytest.ini`, because the root config is a global test-infrastructure surface and every
edit to it broadens to GLOBAL: `Gepetto/E3/tests/conftest.py:39`,
`Gepetto/E3/devtools/tests/conftest.py:51`,
`Gepetto/Epoptis/dependency_reporting/tests/conftest.py:46`. Registration only removes the
unknown-marker warning; `-m "not process"` selects against the marker either way
(`Gepetto/E3/devtools/tests/conftest.py:41-50`).

**`PYTEST_ADDOPTS` is wrapper-owned.** The wrapper writes `--basetemp="<path>"` — quoted,
because pytest reads the variable through POSIX `shlex.split`, where an unquoted
`D:\Temp\…` arrives as `D:Temp…` (`tools/lane-exec.ps1:531-534`).
`resolve_provider_basetemp` (`execution.py:714`) takes an explicit caller basetemp,
otherwise the wrapper's, otherwise **refuses** rather than falling back to pytest's shared
root (`execution.py:729-735`). Two directories and only two are rejected: the system temp
root itself and `<tmp>/pytest-of-<user>` — the trees pytest rotates
(`execution.py:684-712`).

**Basetemp map** (`tools/lane-exec.ps1:495-504`), one leaf per gate, lane and privilege:

| gate | leaf under `D:\Temp` |
|---|---|
| `T0` | `pytest-scoped-lane-<Lane>` |
| `T1` | `pytest-exec-t1-lane-<Lane>` |
| `T2` | `pytest-exec-t2-lane-<Lane>` |
| `NoTest` | none; `PYTEST_ADDOPTS` untouched |

An elevated caller gets the same name with `-elevated` appended
(`tools/lane-exec.ps1:503`). The wrapper **deletes the leaf before the run**
(`tools/lane-exec.ps1:502-517`), which is why T1 and T2 must not share one.

**xdist.** T1/T2 always get `-n auto` from the wrapper (`tools/lane-exec.ps1:535`). T0 is
caller-selected, so its policy is the D12 heuristic `Get-T0ParallelDecision`
(`tools/lane-exec.ps1:167`) and the wrapper **says which way it went** on a line of its
own (`tools/lane-exec.ps1:542-545`):

| `-Command` targets | `-n auto`? |
|---|---|
| no path at all — pytest collects the whole rootdir | yes (`:229`) |
| more than one path | yes (`:232`) |
| a directory | yes |
| a single file or node id | no |
| an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no (`:205-209`) |
| not a pytest command | no (`:194-197`) |

`-Command` is never rewritten; the wrapper only appends to a variable it already owns
(`tools/lane-exec.ps1:177-181`).

**Child environment.** `provider_environment` (`member_coverage.py:479`) drops
`PYTEST_ADDOPTS` unless inherited deliberately and sweeps every `PYTEST_XDIST_*` key, so a
child never inherits an outer worker id; `PYTHONPATH` is set quality-dir-first so
`-p gepetto_node_trace` resolves (`member_coverage.py:470-477`).

**Temp roots**, all under `tempfile.gettempdir()`: node traces (`member_coverage.py:59`),
T3 basetemps `gepetto-t3/<plan>-<batch>` (`integration.py:487-490`), timing store
`gepetto-gate-timing` (`gate_timing.py:64-66`).

**Dependencies** (`pyproject.toml:5-24`): runtime `psutil>=6`; dev group `pytest>=9.0`,
`pytest-asyncio>=1.0`, `pytest-xdist>=3.8.0`, `ruff>=0.16.1`. Python `>=3.14,<3.15`.
`drill_harness` imports `psutil` defensively so it stays importable if the dev group ever
drops it (`Gepetto/E3/tests/drill_harness.py:57-60`).

---

## 7. Failure and recovery

**The result block.** Every terminal path emits four lines —
`RESULT=` / `EXIT_CODE=` / `RUN_ID=` / `RECEIPT_PATH=` (`execution.py:350-374`,
`tools/lane-exec.ps1:298`, `:351`). `EXIT_ERROR = 3` exists so a crash is never mistaken
for a red batch (`execution.py:326-328`). The gate total is printed **above** the block,
never inside it (`tools/lane-exec.ps1:340`).

| Symptom | What it means | What to do |
|---|---|---|
| `bound pytest-family members reported no pytest node` | A bound member's selector matched nothing in the trace (`member_coverage.py:373-377`). | The selector is wrong, or the node was deselected. Fix the member, not the gate. |
| `bound pytest-family members reported only SKIPPED pytest nodes` | Every node of a member skipped; pytest still exits 0 (`member_coverage.py:377-381`). | The rule is deliberately coarse — **one** non-skipped node settles a member (`member_coverage.py:363-367`). Narrowing needs plan-time applicability, not a stricter count. |
| catalog digest mismatch | Either an argument differs or the catalog content moved. `catalog_digest_causes` (`execution.py:411`) separates the two; `DEVELOPMENT_CONTEXT_ARGUMENTS` (`execution.py:334`) names the CLI flag behind each context field. | Read the named cause before re-planning. |
| `T3 plan is stale before provider execution` | The candidate fingerprint moved between planning and execution (`integration.py:486`). | Re-prepare; never re-point an old plan. |
| `provider … has no owned basetemp` | Run outside the wrapper (`execution.py:729-735`). | Run through `tools\lane-exec.ps1`, or pass `pytest_basetemp` explicitly. |
| `Basetemp removal failed` | Something still holds the leaf open. Names are privilege- and lane-separated, so this is **not** a foreign owner (`tools/lane-exec.ps1:518-526`). | Close the holder. The command is not executed. |
| `PYTEST_ADDOPTS is not parseable` | Inherited garbage in the variable (`execution.py:655-681`). | Clear it and re-run through the wrapper. |

**Corrupt timing store.** `quarantine` (`gate_timing.py:283`) *renames* the store aside —
a corrupt store is the only evidence of what corrupted it — drops the `-wal`/`-shm`
companions, and the next run rebuilds an empty one (`gate_timing.py:283-308`). This never
raises into a verdict: `record_batch` and `read_report` are total, answering `no baseline`
rather than failing (`gate_timing.py:31-34`, `gate_timing.py:59-61`).

---

## 8. Verification

**Partition proofs** — two-directional, measured rather than declared, each failing the
moment either half stops holding:

- `tests/test_m2_catalog.py::TestM2CompletenessPartition` (M2, `catalog.py:417-419`)
- `tests/test_bootstrap_catalog.py::TestCompletenessPartition` (`catalog.py:446-449`)
- `tests/test_capability_catalog.py::TestCompletenessPartition` (`catalog.py:453-458`)

**Ownership ratchet** — `Gepetto/E3/devtools/tests/test_ownership_ratchet.py::TestOwnershipRatchet`.
Two set inclusions asserted separately, because their failure messages mean opposite
things: `unowned ⊆ inventory` (new undeclared debt) and `inventory ⊆ unowned` (stale debt,
the half that makes the ratchet monotone). Ownership is resolved with the gate's own
matcher, `member_coverage.selector_matches_nodeid` (`member_coverage.py:130`), and
collection is a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`, not a parse
(`test_ownership_ratchet.py:45-47`). Live state (`ownership_inventory.json`, recorded
2026-09-03, 6508 collected): **exempt 0, unregistered 11**, all under `Gepetto/Epoptis/`.

**Write boundary** — `Gepetto/E3/tests/test_write_boundary.py::TestWriteBoundary`, plus
`TestSentinelCoverage` proving the guard would notice. In the library,
`_external_output` (`execution.py:1202`) refuses to write any output *inside* the lane
root, and `_write_atomic` routes every write through it (`execution.py:1213-1214`).

**Mirror parity** — `Gepetto/E3/devtools/tests/test_mirror_parity.py::TestMirrorParity`
asserts the three hand-maintained mirror lists agree with the collected
`Gepetto/E3/quality` module set: `drill_harness.MIRRORED_MODULES`
(`Gepetto/E3/tests/drill_harness.py:91`), `dev_lanes_harness._MIRRORED`
(`Gepetto/E3/devtools/tests/dev_lanes_harness.py:119`), `test_lane_exec._MIRRORED`
(`Gepetto/E3/devtools/tests/test_lane_exec.py:125`). Both halves are checked — parity, and
**closure**: every intra-`Gepetto` import of a mirrored module must itself be mirrored,
measured by AST (`test_mirror_parity.py:45-55`). Closure is the half that matters; parity
alone passes a list that mirrors a module whose import is missing.

**Drill harness** — `Gepetto/E3/tests/drill_harness.py` builds disposable git universes
under `tmp_path`. Containment is structural: no builder changes cwd or environment, and
every git call runs with `-C` plus a sanitized env whose global config is redirected into
that same `tmp_path` (`drill_harness.py:27-38`). `mirror_lane_root` reads the live lane
root and copies out only.

---

## 9. Documented limits

Real limits, so nobody rediscovers them under a red gate.

- **T0 makes no completeness claim and no plan.** It is a wrapper label with a basetemp
  and a heuristic, nothing more. It cannot satisfy T1/T2.
- **`peer_family_ids` is read but never populated.** `planner.py:314` unions it into the
  selection, and every `OwnerBoundary` the live catalog constructs passes `()`
  (`catalog.py:412`, `:437`, `:441`, `:451`, and `catalog.py:392` for the seven capability
  boundaries). It is dead weight today, not a second containment mechanism.
- **`ReasonCode.POLICY_REQUIRED_GLOBAL_FALLBACK` is declared and never emitted.** It
  exists in the closed enum (`contracts.py:209`) and appears only in that enum's own
  round-trip test; no planner path produces it.
- **A prefix trigger can never satisfy the introduced-completeness check**, which demands
  an *exact* trigger (`planner.py:245-249`). A new **structural** file under a capability
  prefix still broadens to GLOBAL — and under `Gepetto/EC/contracts/` that is total, since
  `contracts` is itself a structural component (`catalog_capabilities.py:76-84`).
- **Every edit under `Gepetto/E3/quality/` is GLOBAL by construction**
  (`planner.py:123-124`). The Test Center cannot bound a change to itself; a catalog edit
  additionally forces the D26 sweep. Budget a sweep for any AP that touches this package.
- **`live` is deselected from every development and integration gate**
  (`execution.py:109-119`). Evidence that only runs under `live` is asserted by no gate —
  the Epoptis OS-observation seam is currently in exactly that position (F138-09).
- **`epoptis.dependency_reporting` is closed to new evidence in both directions**: an
  equality ratchet over its covered set means any Epoptis test addition costs a
  `CATALOG_CHANGE` sweep rather than a T1 (F138-11). The 11 unregistered nodes in the
  inventory sit under the same prefix.
- **The write-boundary guard does not see the process-temp roots.** It snapshots inside
  the repo; node traces, T3 basetemps and the timing store are all machine-global under
  `%TEMP%`, and only `E3/quality/tests/` redirects `tempfile.tempdir` — `E3/tests/` and
  `devtools/tests/` do not (F138-06).
- **`dev.basetemp_privilege_isolation` attests more than its property text names**: the T0
  parallel heuristic tests live in a class that family owns (F138-07).
- **Two E3-owned families have no matching E3 boundary prefix.** Latent only — both are
  bounded, so the planner never reaches the boundary test (F138-08).
- **Some bounded families do not execute their consumers.** `DERIVABLE_COMPLETE` is a
  claim that has not been audited by import analysis across the board (F138-05); a green
  bounded gate on those modules can still hide consumer breakage.
- **`test_ports.py` carries an M2 cross-claim**, so one `EC/bootstrap/` file plans T2
  where every sibling plans T1 (F138-10).
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper**, and it overrides
  `-n auto`. Provider children are protected only incidentally, by the `PYTEST_XDIST_`
  prefix sweep in `provider_environment` (`member_coverage.py:485-487`), whose stated
  purpose is a different one. A T0 `-Command` child is not protected at all.
- **Timing is never evidence.** The store is diagnostic by design (`gate_timing.py:31-34`);
  a `no baseline` or `basis changed` report (`gate_timing.py:59-61`) is an answer, not a
  failure, and the window is exactly 3 runs per basis (`gate_timing.py:55`).

---

## 10. Catalog map

<!-- BEGIN GENERATED CATALOG MAP -->
*Generated by `Gepetto/E3/quality/tests/catalog_map.py`; regenerate with
`python -m Gepetto.E3.quality.tests.catalog_map --write`. Never edit by hand --
`tests/test_catalog_map.py` regenerates this section and refuses any difference.*

**The protected-property column is a declaration, not a proof.** It is what each
Family says about itself. BL-138 AP-10 WO-1 measured all 88 as substantive
statements, and found 32 that attest evidence their own text never names; the map
reports the text, it does not assert that the text is complete. `evidence
category` and `observation scope` are different in kind: the category is
re-derived structurally and the scope is refutable, both by
`tests/test_evidence_category.py`.


88 Families over 353 members and 11 owner boundaries.


### E3 — boundary incomplete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `assessment.contracts` | cross | — | EXPLICIT | OWNER:E3 | 3 exact | Assessment V1 subjects, tasks, and results remain closed, deterministic, and exactly identity-bound. |
| `assessment.evaluation_pipeline` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/E3/assessment/**` | The assessment pipeline turns declared evals into recorded, scored, comparable baselines: discovery, adapter projection, scoring and inventory are one contract. |
| `cross.target_smoke` | cross | — | INCOMPLETE | GLOBAL | `Gepetto/smoke_test.ps1` | Configured Workbench targets expose the declared health endpoints; reachability is diagnostic only. |
| `dev.basetemp_privilege_isolation` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | Gate basetemps are isolated by lane and privilege and cannot be caller-selected or reused dirty. |
| `dev.child_sequencing` | devinfra | **bounded** | EXPLICIT | OWNER:E3 | 2 exact | Provenance, interpreter binding, shell resolution, and child execution occur in fail-closed order. |
| `dev.dependency_surface_preflight` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/E3/tests/**` · 18 exact | Dependency-contract changes are detected from the intended branch and require declared maintenance authority; a dependency-contract artifact re-proves that control surface, never the consumer impact of the change it carries. |
| `dev.environment_mutation` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | Central environment fingerprints detect lock, interpreter configuration, and installed-surface mutation without mutating state. |
| `dev.gate_declaration` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | Every test execution declares a supported gate and applicable lane before any basetemp or child work. |
| `dev.gate_evidence_verified` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 12 exact | VERIFIED is reached only after candidate identity remains stable and declared gate evidence has been accepted. |
| `dev.integration_candidate_state_machine` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 12 exact | Integration candidates move only through the declared lock, prepare, verify, abort, and release phases. |
| `dev.lane_provenance` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | Development commands execute from the assigned lane and canonical package origin. |
| `dev.lanes_fact_sheet_consistency` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 10 exact | The operating FACT_SHEET command, result, phase, recovery, and reference contracts match the live controller. |
| `dev.lifecycle_drill_surface` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/E3/tests/**` | Lane-lifecycle drills reproduce every guarded git state in disposable repositories built under tmp_path from a partial mirror of the lane root, observing nothing outside that mirror and never touching live lane state. |
| `dev.master_guard_hooks` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | `.githooks/**` · `Gepetto/E3/tests/**` · 2 exact | Repository hooks enforce the master guard for real, report activation in self-test mode, and write audit evidence only when they are not self-testing. |
| `dev.mirror_parity` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 4 exact | The three hand-maintained mirror lists name every Gepetto/E3/quality module a disposable lane root will import, and every listed module closes its imports inside the list. |
| `dev.mutation_sentinel` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 11 exact | Tracked, untracked, staged-candidate, and upstream-master mutation after evidence invalidates verification. |
| `dev.ownership_ratchet` | devinfra | **repo_wide** | DERIVABLE_COMPLETE | OWNER:E3 | `**/test_*.py` · 2 exact | Every collected pytest node is either claimed by a catalog Family member or listed in the shrink-only ownership inventory with a disposition. |
| `dev.quality_engine_surface` | devinfra | **repo_wide** | INCOMPLETE | GLOBAL | `Gepetto/E3/quality/**` | A change to the evidence engine is attested by the engine suite that proves catalog, planner, execution and integration behaviour, instead of running unclaimed inside the conservative sweep. |
| `dev.run_result_contract` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | Every wrapper run ends in exactly one terminal, uncoloured result block naming its verdict, exit code, run id and receipt, and no earlier line can be read as that verdict. |
| `dev.session_write_boundary` | devinfra | **repo_wide** | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/E3/tests/**` | No test session writes outside its basetemp: every file under the live data directories is hashed, the whole development-gate scope is run in a subprocess, and any difference is refused -- an observation of every session repo-wide, not of the drill tree that hosts it. |
| `dev.shell_python_identity` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | The lane wrapper binds canonical Python and a resolved PowerShell 7 child without fallback. |
| `dev.t0_parallel_policy` | devinfra | **bounded** | DERIVABLE_COMPLETE | OWNER:E3 | 2 exact | The wrapper owns PYTEST_ADDOPTS for T0: it decides parallel or serial from the command it is given, states the reason, emits exactly the tokens that decision implies, and never rewrites the caller's command. |
| `dev.worktree_mode_observation` | devinfra | **repo_wide** | EXPLICIT | OWNER:E3 | 2 exact | The development snapshot translates live inode state into Git's mode vocabulary exactly as this host reports it: an untracked regular file is 100644, an untracked executable is 100755, a tracked path keeps the mode Git recorded, a deletion carries no mode at all, and an ignored path is not observed. |
| `e3.comms_harness_capture` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/E3/comms_harness/**` | The comms harness captures, tokenizes and diffs a real S1/M2/worker exchange without changing what it observes. |
| `epoptis.dependency_reporting` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/Epoptis/dependency_reporting/**` · 2 exact | Dependency observation, declaration loading, world state, and rendering stay contract-bound and free of observation interference; a lockfile change re-proves declaration truth, lock currency, environment population and interpreter conformity in both worlds, and proves nothing about the consumer impact of the versions it moved. |
| `epoptis.real_observation_contract` | cross | — | DERIVABLE_COMPLETE | OWNER:E3 | 3 exact | The reporter's readings of the live host are proved against it rather than against a transcript: argv is resolved through the real PATH before it is spawned, a process that never started is typed apart from one that exited non-zero, installed metadata is parsed from the environment's own `*.dist-info` and agrees with an independent reader, a declared interpreter is located on the real filesystem, and the cache three offline suites replay is a cache of a real observation and not a fake. |
| `persistence.managed_database_lifecycle` | product | — | DERIVABLE_COMPLETE | OWNER:E3 | `Gepetto/persistence/**` | The managed-database lifecycle stays contract-bound end to end: migrations apply linearly, one transaction per file, and never below the SQLite version floor; bootstrap, identity and classification read a DB without mutating it; seed and baseline round-trip only through the export gate; snapshot and recovery restore a verified DB under the MK resilience policy; and every framework connection carries the floor, the FK pragma and the WAL journal mode that the single-file copy paths depend on. |

### EC.Bootstrap — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_bootstrap.real_observation_contract` | product | — | EXPLICIT | OWNER:EC.Bootstrap | 3 exact | Every reading of the live OS this package makes -- TCP state, the process table and its parent chain, PATH and App Execution Alias resolution, pid liveness, environment presence and the argv of the persistence dry-run -- is proved against the real host rather than an injected transcript of it: the parse matches what the tool actually emits, and a value the observation calls present is one the system can actually use. |
| `ec_bootstrap.start_decision_core` | product | — | DERIVABLE_COMPLETE | OWNER:EC.Bootstrap | `Gepetto/EC/bootstrap/**` | The MainHost bootstrap turns service facts, preflight results and injected observations into a deterministic, classified start plan: port classes, per-service actions and the campaign verdict are pure functions of their inputs, and no outcome is unexplained. |

### EC.Contracts — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_contracts.declaration_authority` | product | — | DERIVABLE_COMPLETE | OWNER:EC.Contracts | `Gepetto/EC/contracts/**` | The contracts package is the single declaration authority for tool, domain, capability, governance and failure vocabulary: what it declares is what every adapter, worker and router projects. |

### EC.DeviceAgents — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_device_agents.target_launch_contract` | product | — | DERIVABLE_COMPLETE | OWNER:EC.DeviceAgents | `Gepetto/EC/device_agents/**` | The device agent turns a qualified launch request into a target operation: spec resolution, override validation and failure reporting are deterministic in the request and the target's declared specs, and no outcome is unexplained. |

### EC.Registry — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_registry.instance_lifecycle_authority` | product | — | DERIVABLE_COMPLETE | OWNER:EC.Registry | `Gepetto/EC/registry/**` | The Registry is the single enforcing writer of runtime instance identity and lifecycle status: membership, transitions, idempotency and the RUNNING endpoint invariant hold for every write, and the schema its migrations produce is the one its stores read. |

### EC.Router — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_router.runtime_orchestration` | product | — | DERIVABLE_COMPLETE | OWNER:EC.Router | `Gepetto/EC/router/**` | The Router turns runtime configuration and API requests into deterministic orchestration decisions: profile resolution, launch and stop transitions, health projection and the UI-facing DTOs it returns are pure functions of configuration and observed state. |

### EC.WorkerBee — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `ec_workerbee.tool_execution_contract` | product | — | DERIVABLE_COMPLETE | OWNER:EC.WorkerBee | `Gepetto/EC/workerbee/**` | WorkerBee projects the canonical tool catalogue into worker calls and projects worker results back: the schema it exposes, the subset it filters, the governance fields it strips and the retry semantics it reports are all functions of the declared catalogue. |

### Gepetto.Config — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `config.runtime_configuration_contract` | product | — | DERIVABLE_COMPLETE | OWNER:Gepetto.Config | `Gepetto/config/**` | Runtime configuration loading obeys declared precedence, validates against its schema, and resolves every declared environment key to one value or a refusal - never to a silent default. |

### M2 — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `cross.action_parameter_parity` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 4 exact | M2 action vocabulary and parameter contracts agree with canonical declarations and runtime request seams. |
| `cross.failure_vocabulary` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 4 exact | M2 failure classes, issue codes, remediation, and projection policy remain total and fail closed across S1 and worker seams. |
| `cross.governance_diagnostics` | product | — | INCOMPLETE | GLOBAL | 4 exact | M2 governance diagnostics are retained for audit/debug seams and excluded from default model-facing payloads. |
| `cross.governance_library_surface` | product | — | INCOMPLETE | GLOBAL | 7 exact | The MK governance modules consumed across S1, M2, the Router, persistence and E3 keep the identity, binding and reconstruction contract those consumers read. |
| `cross.ui_dto_discipline` | product | — | INCOMPLETE | GLOBAL | 6 exact | M2 orchestration-facing UI DTOs preserve required fields, types, examples, and domain separation across producer peers. |
| `cross.ui_endpoint_dto_discipline` | cross | — | DERIVABLE_COMPLETE | OWNER:M2 | 10 exact | Every UI-stable endpoint across S1, the Router and M2 declares a response_model resolving to an allowed dtos.ui DTO. |
| `governance.ops_authorization` | product | — | INCOMPLETE | GLOBAL | 3 exact | Governance settings and operations authorize S1 actions and preserve denial semantics. |
| `governance.session_approval_poll` | product | — | INCOMPLETE | GLOBAL | 3 exact | Session requests, approvals, denials, revocation, and poll outcomes form one governed lifecycle. |
| `m2.action_vocabulary` | product | — | EXPLICIT | OWNER:M2 | 2 exact | M2 maintains one closed action vocabulary and classification for routable file operations. |
| `m2.batch_preflight` | product | — | INCOMPLETE | OWNER:M2 | 3 exact | M2 validates every batch item before dispatch and preserves whole-read batch constraints. |
| `m2.caller_gate` | product | — | EXPLICIT | OWNER:M2 | 2 exact | M2 UI execution and result endpoints fail closed unless effective origin and governed caller binding agree. |
| `m2.component_journey` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | The M2 execute component journey preserves routing, governance, response, and unavailable-state behavior. |
| `m2.config_dynamic_endpoint` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | M2 configuration and dynamic endpoint resolution obey precedence, normalization, and deterministic selection. |
| `m2.confirmation_lifecycle` | product | — | EXPLICIT | OWNER:M2 | 2 exact | M2 confirmation requests transition deterministically through pending, execution, rejection, and expiry. |
| `m2.correlation` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 3 exact | M2 requires canonical correlation identity and preserves it across execute and result boundaries. |
| `m2.discovery` | product | — | INCOMPLETE | OWNER:M2 | 2 exact | M2 worker discovery filters runtime capability and carries governed worker metadata without legacy sources. |
| `m2.displaced_s1_evidence` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | S1-located identity, authorization, and approval evidence continues to protect M2 enforcement semantics. |
| `m2.execute_dto` | product | — | EXPLICIT | OWNER:M2 | 2 exact | M2 execute DTOs expose a discriminated, fail-closed UI response and error contract. |
| `m2.governance_bundle` | product | — | EXPLICIT | OWNER:M2 | 3 exact | M2 assembles the governed worker profile, permissions, limits, and loop policy without bootstrap leakage. |
| `m2.identity_binding` | product | — | INCOMPLETE | GLOBAL | 3 exact | Process-anchor and IP bindings resolve an S1 request to the governed M2 client identity. |
| `m2.instance_selection` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 3 exact | Instance selection is deterministic over observed registry state, and the token ceiling it derives is capped from a real ceiling or omitted, never fabricated. |
| `m2.package_surface` | product | — | INCOMPLETE | OWNER:M2 | 13 exact | The M2 surfaces that carry no behaviour of their own - the package re-exports its callers import, and the fact sheet that documents them - stay claimed by M2 evidence instead of falling through the boundary unnamed. |
| `m2.poll_projection` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | M2 poll routing and surface projection preserve ownership, continuation, and terminal outcomes. |
| `m2.profile_dto` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 3 exact | M2 profile DTOs preserve unified runtime and governed worker profile shapes. |
| `m2.result_capture` | product | — | INCOMPLETE | OWNER:M2 | 2 exact | M2 capture hooks persist exactly one terminal result for the governed correlation and caller slot. |
| `m2.result_store_durability` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | `Gepetto/M2/flow/stores/**` · 4 exact | The pending and result stores keep a submitted execution recoverable: retention, lock contracts and the downstream status a caller reads survive a process restart. |
| `m2.result_wire_contracts` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 7 exact | M2 result models and wire renderers preserve outcomes, issues, signals, diagnostics, and metadata. |
| `m2.routing` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | M2 routes reads, writes, polls, and unsupported operations to the correct fail-closed outcome. |
| `m2.s2_forwarding` | product | — | INCOMPLETE | OWNER:M2 | 3 exact | M2 forwards chat requests and message history to S2 with bounded transport-failure projection. |
| `m2.s5_forwarding` | product | — | INCOMPLETE | OWNER:M2 | 4 exact | M2 forwards worker execution to S5 with governance, endpoint, bootstrap, and transport semantics intact. |
| `m2.sessions` | product | — | INCOMPLETE | OWNER:M2 | 9 exact | M2 session and request stores preserve creation, approval, denial, expiry, refresh, and revocation semantics. |
| `m2.thin_boundary_sentinel` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 4 exact | M2 boundaries remain thin and do not import worker execution internals across the orchestration seam. |
| `m2.validation_outcome` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 2 exact | A rejected or repaired execution request yields one declared validation outcome, never a silent pass-through. |
| `m2.worker_policy_actions` | product | — | DERIVABLE_COMPLETE | OWNER:M2 | 2 exact | Worker policy resolves a granular action to one authorization outcome that the access service and the governance bundle agree on. |

### MK — boundary complete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `mk.governance_authority` | product | — | DERIVABLE_COMPLETE | OWNER:MK | `Gepetto/MK/**` | MK governance is the single authority for client identity, bindings, approvals and their reconstruction: every stored decision is derivable from its recorded inputs, and the export it produces reconstructs the state it came from. |

### S1 — boundary incomplete

| family | evidence category | observation scope | edge quality | fallback | trigger surface | protected property |
|---|---|---|---|---|---|---|
| `cross.adapter_parity` | product | — | INCOMPLETE | GLOBAL | 9 exact | S1 MCP, HTTP, and worker adapter inventories preserve declared exposure and route topology. |
| `cross.capability_manifest` | product | — | INCOMPLETE | GLOBAL | 4 exact | S1 capability declarations retain tool, action, parameter, facet, and dispatch meaning across projections. |
| `cross.contract_declaration_surface` | product | — | INCOMPLETE | GLOBAL | 3 exact | The declaration modules consumed outside the contracts package keep the vocabulary, domain and package surface their S1, M2, WorkerBee and comms-harness consumers import. |
| `cross.persistence_library_surface` | product | — | INCOMPLETE | GLOBAL | 8 exact | The persistence modules consumed outside Gepetto/persistence keep the database registry, identity, classification, seed and baseline contracts their S1, Registry, M2 and MK consumers depend on. |
| `cross.runtime_config_surface` | product | — | INCOMPLETE | GLOBAL | 4 exact | The runtime-configuration modules consumed outside Gepetto/config keep the precedence, schema and environment-key resolution their bootstrap, Router, WorkerBee, M2 and S1 consumers depend on. |
| `cross.tool_catalog` | product | — | INCOMPLETE | GLOBAL | 4 exact | S1 tool names and channel membership agree across canonical declarations and worker/MCP consumers. |
| `cross.tool_failure_surface` | product | — | INCOMPLETE | GLOBAL | `Gepetto/EC/contracts/tool_failure_contract.py` | The failure-contract module consumed outside the contracts package keeps the issue code, failure class, remediation and projection vocabulary its WorkerBee, M2 and S1 consumers read. |
| `cross.worker_tool_surface` | product | — | INCOMPLETE | GLOBAL | 4 exact | The WorkerBee modules consumed outside its boundary keep the tool-catalogue and result-projection contract their consumers read. |
| `s1.file_io_search_resource_bounds` | product | — | INCOMPLETE | OWNER:S1 | 6 exact | S1 file operations and search enforce content, result, path, and resource bounds. |
| `s1.http_projection` | product | — | EXPLICIT | OWNER:S1 | 4 exact | S1 HTTP routes preserve file-operation request, response, and failure semantics. |
| `s1.mcp_projection` | product | — | INCOMPLETE | OWNER:S1 | 6 exact | S1 MCP tools preserve file-operation inputs, outputs, errors, and write dispatch. |
| `s1.pending_write_integrity` | product | — | DERIVABLE_COMPLETE | OWNER:S1 | 5 exact | Pending and automatic writes preserve pre-hash, staged content, and final-file integrity. |
| `s1.persistence_bootstrap` | product | — | DERIVABLE_COMPLETE | OWNER:S1 | 4 exact | S1 persistence bootstrap and startup maintenance produce a usable current schema. |
| `s1.ui_dto_response_shape` | product | — | DERIVABLE_COMPLETE | OWNER:S1 | 6 exact | S1 UI-facing governance and session DTOs reject drift and preserve response shapes. |
| `s1.workspace_path_containment` | product | — | EXPLICIT | OWNER:S1 | 2 exact | S1 path resolution keeps requested resources inside the bound workspace root. |
| `s1.workspace_root_isolation` | product | — | EXPLICIT | OWNER:S1 | 3 exact | Concurrent clients retain isolated workspace roots across S1 request handling. |
| `shared.input_bound_parity` | product | — | DERIVABLE_COMPLETE | GLOBAL | 3 exact | Canonical file-operation input bounds agree across declarations and runtime seams. |
| `shared.tool_catalog_contract` | product | — | INCOMPLETE | GLOBAL | 6 exact | Capability manifest, MCP schema, and dispatch surfaces agree with canonical tool declarations. |

<!-- END GENERATED CATALOG MAP -->
