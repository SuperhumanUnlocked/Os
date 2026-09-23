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
| **Catalog** | `catalog.py:480` `representative_catalog(ctx)` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Assembled in-process from eight modules (`catalog.py:482-494`); there is no catalog file to read. |
| **Ownership inventory** | `Gepetto/E3/devtools/ownership_inventory.json` | The declared debt of nodes no Family claims. Shrink-only. |
| **Timing store** | `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (`gate_timing.py:64-70`) | Rolling gate cost. **Diagnostic only** — never gate-relevant. |

The catalog is content-addressed: `catalog.digest` feeds the ChangeSet, the plan and
every receipt, so a catalog edit invalidates a plan built before it
(`planner.py:207-208`, `execution.py:470`).

**Live shape on this branch** (`catalog.py::representative_catalog`, standard context):
96 Families, 405 declared members (summed across Families), 14 owner boundaries,
6 declared provider contexts (`pytest`, `pytest_elevated`, `full_pytest`,
`powershell_smoke`, `node_test`, `pytest_assessment`); five of them bind members here — `full_pytest`
(`catalog.py::FULL_PYTEST_PROVIDER`) is bound only at T3, so a development plan never
carries it. The one irrelevant surface is `Gepetto/EC/ui/Gepetto.ico`, a decorative
favicon. The two machine-consumed documents are `tools/dev-lanes.FACT_SHEET.md` and
`Gepetto/E3/quality/CATALOG_MAP.md`. The full per-Family map is §10, generated.

Edge quality across those 96: `DERIVABLE_COMPLETE` 47, `INCOMPLETE` 31, `EXPLICIT` 18.
Member roles: `oracle` 230, `wiring` 147, `non_vacuity` 27, `diagnostic` 1
(`catalog.py::representative_catalog`; counts include optional diagnostic members,
not just the members bound by a particular plan).

**Every Family carries an evidence category and an observation scope** (BL-138 AP-10):
`evidence_category` is `product` | `devinfra` | `cross`, re-derived structurally and
refused if it differs (`tests/test_evidence_category.py`); `observation_scope` is
`bounded` | `repo_wide` | `not_assessed`, declared and only ever *refutable*. Live:
product 63 · devinfra 20 · cross 13, and of the devinfra set 15 `bounded` / 5 `repo_wide`.
Only `devinfra` + `bounded` with independent closure proof may be omitted at T3,
when candidate reach is proven product-only and the invocation actually narrows
(`planner.py::omissible_family_ids`, `eligible_for_omission`, `_narrowable`).
Cross/unknown or empty reach, unproven closure and non-narrowable evidence remain
included; candidate-bound product Full pytest remains mandatory under Stage-5.

**Wiring and diagnostic evidence cannot stand in for a proof.** `semantic_proof_required`
demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required`
demands a required `NON_VACUITY` member; a `DIAGNOSTIC` member may never be required, and
a `SELF_DERIVED` member may never be an oracle (`contracts.py:281-284`,
`contracts.py:370-379`). All four are construction-time refusals: a catalog that breaks
them does not load.

**Boundaries with `complete=True`:** `M2`, `EC.Bootstrap`, `EC.Contracts`,
`EC.DeviceAgents`, `EC.MainHostLifecycle`, `EC.Profiles`, `EC.Registry`, `EC.Router`,
`EC.UI`, `EC.WorkerBee`, `Gepetto.Config`, `MK`.
`complete=False`: `S1`, `E3` (`catalog.py::representative_catalog`). Only a
`complete=True` boundary can contain a T2; the rest fall through to GLOBAL (§4).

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

    representative_catalog(required_context)      catalog.py:396
    collect_development_changeset(...)            source.py  (via __init__.py:71)
    plan_development(changeset, catalog)          planner.py:201
    validate_development_plan(plan, catalog)      execution.py:460
    execute_plan_batch(...)                       execution.py:986
    validate_plan_satisfaction(...)               execution.py:1143

T3 is a separate lifecycle in the same package: `integration.py::plan_integration`
wraps `plan_development` and creates `GateLevel.T3` / `PlanLifecycle.INTEGRATION`
evidence bound to a candidate fingerprint. Production admission requires the active
exact prepared candidate (`integration.py::_require_prepared_candidate`). Under
`IntegrationPolicy.REQUIRE_FULL_PYTEST`, ordinary `pytest`/`full_pytest` batches are
replaced by `_full_batch`: it binds ordinary pytest evidence except Families omitted
under §6.7 for this candidate, recording selectors for actual `--deselect` narrowing.
Other selected provider batches, including `node_test` and required elevated evidence,
remain separate. Each dependency world's evidence is likewise replaced by one world
policy batch binding that world's complete catalog (`integration.py::_world_policy_batch`),
so the Full-pytest `--ignore` below never costs a T3 its world tree. Omission does not
replace or waive candidate-bound product Full pytest
(`integration.py::_full_batch`, `plan_integration`, `validate_integration_plan`).

The execution boundary for T0/T1/T2 is `tools\lane-exec.ps1`; T3 runs through the
`dev-lanes` controller (see `tools/dev-lanes.FACT_SHEET.md`).

---

## 4. How a plan is decided

`plan_development` (`planner.py:538`) walks the surfaces of the ChangeSet. Deleted
counterparts of renames are surfaced separately (`planner.py:103-105`); ADDED, RENAMED and
UNTRACKED are marked `introduced` (`planner.py:100`).

**Trigger matching is one function**, shared by planning and by the catalog's own guards:
`trigger_matches` — prefix when the trigger ends `/**`, exact equality otherwise
(`contracts.py:79`).

**Provenance is measured first, outside the loop** (`planner.py:559-566`): every Family
any changed path triggers, computed before the loop can short-circuit on a broadening
surface. Without that, `Gepetto/E3/quality/execution.py` — both a `SHARED_GLOBAL_SURFACE`
and a real trigger — would never be seen as triggered (`planner.py:553-558`).

**Order of decision per surface** (`planner.py::plan_development`):

1. **Validated document** → select and trigger its dedicated oracle Family before
   other surface rules. `tools/dev-lanes.FACT_SHEET.md` maps to
   `dev.lanes_fact_sheet_consistency`; `Gepetto/E3/quality/CATALOG_MAP.md` maps to
   `dev.catalog_map_consistency`. `_document_oracle` requires machine consumption,
   an exact trigger, an `EXPLICIT`/`DERIVABLE_COMPLETE` edge and exactly one required
   pytest ORACLE member naming the declared consumer. Conflicting prose/irrelevant
   declarations or an invalid oracle contract raise instead of silently skipping.
2. **Irrelevant surface** → skipped entirely. The live catalog declares
   `Gepetto/EC/ui/Gepetto.ico`: a decorative favicon with no behavioral contract
   (`catalog.py::representative_catalog`).
3. **Positively declared prose** → skipped before broad infrastructure rules.
   `documentation_only` requires membership in `DECLARED_DOCUMENTATION` and absence
   from both `DOCUMENTATION_ORACLE_FAMILIES` and `machine_consumed_documents`.
   This FACT_SHEET is declared prose. A document extension or lack of an exact
   trigger alone does not exempt an undeclared document from normal planning.
4. **Bounded nested `conftest.py`** → `_scoped_conftest` selects and triggers the
   complete affected Families when ownership has a complete boundary and all
   required pytest/elevated selectors can be interpreted safely. Descendant
   selectors must belong to that same owner and its blocking Families. An ancestor
   or opaque selector, an explicit consumer outside the derived set, inconsistent
   ownership or an empty affected set prevents this narrowing. Families remain
   indivisible; an unsuccessful derivation continues to the global rules.
   **Otherwise, contained by a complete owner** (BL-147 AP-1,
   `_contained_conftest_owner`, `planner.py:193`, applied at `planner.py:586-590`): a nested
   conftest whose directory lies under an owner with `complete=True` records that owner for
   containment with `INCOMPLETE_EDGE` — unless another owner's prefix is nested inside the
   directory or a Family outside the owner's blocking set names the file; the root conftest,
   no owner or an incomplete owner fall through to rule 5 unchanged.
5. **Special global reason** (`planner.py::_special_global_reason`):
   - path is `catalog.py`, `catalog/…` or `catalog_*` under the quality package
     → `CATALOG_CHANGE`
   - any other path under `Gepetto/E3/quality/` → `SHARED_GLOBAL_SURFACE`
   - `pyproject.toml`, `pytest.ini`, root `conftest.py`, `.gitignore`,
     `.gitattributes` or a nested `conftest.py` not bounded above
     → `GLOBAL_TEST_INFRA_CHANGE`

   Each sets the GLOBAL fallback and stops looking at this surface.
6. **Matching Families** (`planner.py:598-661`):
   - an *introduced* **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` family
     naming it by an **exact** trigger → `STRUCTURAL_EXPANSION` → GLOBAL
     (`planner.py:648-657`; `_exact_trigger` at `planner.py:109`)
   - `EXPLICIT` or `DERIVABLE_COMPLETE` → the Family is selected, bounded
   - owner `Shared`, or `fallback == "GLOBAL"` → `SHARED_GLOBAL_SURFACE` → GLOBAL
   - no boundary for the owner → `UNKNOWN_SEMANTIC_OWNER` → GLOBAL
   - boundary `complete` → `INCOMPLETE_EDGE`, owner recorded for containment
   - boundary not `complete` → `INCOMPLETE_EDGE` → GLOBAL
7. **No matching Family** (`planner.py:663-672`): introduced + structural →
   `STRUCTURAL_EXPANSION` → GLOBAL; else an owner from `owner_for_path` →
   `INCOMPLETE_EDGE` + containment; else `UNMAPPED_CHANGED_PATH` → GLOBAL.

**Structural** means any path under `Gepetto/E3/quality/`, or a path whose components
include `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or whose stem ends
`_adapter`/`_contract`/`_provider`/`_route` or starts with those prefixes
(`planner.py:246-255`, `planner.py:56-59`).

**Outcome** (`planner.py:693-711`): GLOBAL fallback → every Family selected, `T2`;
otherwise affected owners → the union of their boundaries' `blocking_family_ids`, `T2`;
otherwise `T1`. A recorded owner whose boundary is not `complete` raises rather than
silently narrowing (`planner.py:700`).

**The D26 conservative sweep** (`planner.py:685-691`): if any reason is `CATALOG_CHANGE`,
or any changed path is `contracts.py` / `execution.py` / `integration.py` / `planner.py`
(`planner.py:68-73`), then every Family carrying a required member with a deselected
marker is forced `TRIGGERED`. On this branch that is 6 Families. Finally
`triggered &= selected` (`planner.py:713`).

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

**Full-pytest scope and deselection** (`execution.py::full_pytest_deselected`,
`build_provider_invocation`): scope is the `Gepetto` package (default-include, so a
new tree cannot be silently omitted). Development marker filtering deselects `live`
and `process`; integration marker filtering deselects only `live`. At T3, additional
exact selector deselections implement closure-proven §6.7 devinfra omission, reducing
both execution and claimed members. Required process evidence remains unless that
omission is authorized and executable; candidate-bound product Full pytest remains
binding. Non-pytest evidence such as `node_test` is not attested by this policy batch
(`integration.py::_full_batch`, `plan_integration`).

**Dependency worlds** (BL-147 AP-1b, `worlds.py`). A tree whose imports the root venv
does not carry runs in its own uv world; today one: `Gepetto/E3/assessment` (own
`pyproject.toml`/`uv.lock`/`.python-version`/`.venv`). A world is a **provider**
(`pytest_assessment`, member prefix `pytest-assessment:`) whose catalog context is the
root context with `interpreter_identity` derived from the root interpreter's location
(`<X>\.venv\Scripts\python.exe` → `<X>\Gepetto\E3\assessment\.venv\Scripts\python.exe`;
lane 2 therefore binds the primary's world venv, D23). No contract schema changed. The
executor always runs in the root world; a world batch's interpreter is **measured**
(`execution.py::measure_world_identity`, via `world_batch_context`) and must equal the
batch context exactly, so a missing or foreign world venv is BLOCKED. Placement is a
catalog invariant (`catalog.py::_require_world_placement`): no `pytest`/`pytest_elevated`
selector under a world root, no world selector outside it. Full pytest `--ignore`s every
world root — the root interpreter cannot collect it — and `require_world_coverage` refuses
any plan holding a Full-pytest batch without a world batch selecting that whole root
(PL R2). `Gepetto` is installed in no world; it comes from `PYTHONPATH`. The root lock and
the Assessment lock must agree on every shared package, and the root runtime
dependencies appear verbatim in the Assessment world
(`Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`); a root `uv.lock`
change re-runs `assessment.evaluation_pipeline` through an exact trigger (PL R3).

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

**Pinned dev binaries, and the POSIX `sh` the hook tests need.** `tools/bin/manifest.toml`
pins every dev binary by digest; `tools/fetch_dev_binaries.py` fetches and verifies them
and is collected by Family `dev.dev_binary_channel`. Two entry shapes: a SINGLE-FILE entry
names one `exe` + `exe_sha256`; a BUNDLE entry names `bundle_dir` + `archive_members`, each
member carrying its own `sha256` and **no** `exe_sha256` — every digest lives exactly once.
A bundle's `exe` is a path relative to `tools/bin/` and **must itself be one of the
digest-verified members**; a manifest naming anything else is refused as a manifest defect
(`MISMATCH exe … is not a verified member`, exit 2), not reported as a missing file, because
no re-fetch can repair it. Members keep their archive-relative paths and are never
flattened: msys derives its virtual root two levels above `msys-2.0.dll`, so only
`<bundle_dir>/usr/bin/` puts the shell where it can find its own `date`/`tr`/`cat`/`uname`.

`dev_lanes_harness._posix_sh()` prefers that pinned bundle over the ambient PATH, then
`which("sh")`, then a git-adjacent `bin/sh.exe`, and returns `None` if none resolves.
**`_posix_sh_env()` is part of the same contract, not an optional extra:** MinGit ships no
launcher to set up its own environment, so when the pinned shell is the one chosen the
caller must run it under the env this returns (it prepends `<bundle_dir>/usr/bin` to PATH).
It returns `None` for the two ambient fallbacks, which prepare themselves. Take the shell
without the env and the hooks' utilities are simply not found — `pre-push` then writes a
break-glass audit line with an empty timestamp and an empty reason **while still exiting
0**. If the bundle has not been fetched, the hook tests still run, against a different
shell: green here does not prove the pinned bundle works.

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
T3 basetemps `gepetto-t3/<plan>-<batch>` (`integration.py:581-586`), timing store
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

- `tests/test_m2_catalog.py::TestM2CompletenessPartition` (M2, `catalog.py:469-472`)
- `tests/test_bootstrap_catalog.py::TestCompletenessPartition` (`catalog.py:515-518`)
- `tests/test_capability_catalog.py::TestCompletenessPartition` (`catalog.py:421-430`)

**Ownership ratchet** — `Gepetto/E3/devtools/tests/test_ownership_ratchet.py::TestOwnershipRatchet`.
Two set inclusions asserted separately, because their failure messages mean opposite
things: `unowned ⊆ inventory` (new undeclared debt) and `inventory ⊆ unowned` (stale debt,
the half that makes the ratchet monotone). Ownership is resolved with the gate's own
matcher, `member_coverage.selector_matches_nodeid` (`member_coverage.py:130`), and
collection is a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`, not a parse
(`test_ownership_ratchet.py:45-47`) — since BL-147 AP-1b two collections that partition
the tree: the root interpreter with every world root ignored, and each world's own
interpreter over its root; a missing world venv fails the ratchet rather than skipping. Live state (`ownership_inventory.json`, recorded
2026-09-03, 6508 collected): **exempt 0, unregistered 11**, all under `Gepetto/Epoptis/`.

**Write boundary** — `Gepetto/E3/tests/test_write_boundary.py::TestWriteBoundary`, plus
`TestSentinelCoverage` proving the guard would notice. Databases are compared by
**logical** state, not by file bytes (BL-050 AP-3 WO-3-B2b): `*.db` is projected through
a read-only `iterdump()` (WAL applied by the open), `*-shm` is skipped, and `*-wal` is
skipped only while its database is present — a stray `-wal` is hashed and reported. Byte
hashing put `registry.db-wal`/`-shm` inside the proof when the DB moved onto the state
root at WO-3-B1, and a checkpoint then looked identical to a test writing live state. In
the library,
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

**A WO that changes T3 planning runs `-m process` in its inner loop** (BL-138 AP-10
WO-D). The drills that exercise T3 orchestration end to end —
`Gepetto/E3/tests/test_t3_orchestration_drills.py` — are `process`-marked and live
*outside* `Gepetto/E3/quality/`, so a T0 loop scoped to the module being changed never
reaches them. Worse, a development Full-pytest batch runs
`-m "not live and not process"` (`execution.py:108-110`), so the substituting run does
not reach them either; the planner keeps them on their own `pytest` batch, which means
the first thing that executes them is the acceptance gate. `-m process` is 325 nodes and
about 8 minutes — cheap against discovering a T3 planning defect at integration.

**Drill harness** — `Gepetto/E3/tests/drill_harness.py` builds disposable git universes
under `tmp_path`. Containment is structural: no builder changes cwd or environment, and
every git call runs with `-C` plus a sanitized env whose global config is redirected into
that same `tmp_path` (`drill_harness.py:27-38`). `mirror_lane_root` reads the live lane
root and copies out only.

---

## 9. Documented limits and hard-won rules

Real limits, so nobody rediscovers them under a red gate — and beside them the rules
that were bought by discovering one. An entry naming a `F138-*` finding with
*AP-X-3-FIX* is the second kind: the defect is closed, and what remains is the invariant
that keeps it closed and the test that holds it.

- **T0 makes no completeness claim and no plan.** It is a wrapper label with a basetemp
  and a heuristic, nothing more. It cannot satisfy T1/T2.
- **`peer_family_ids` is read but never populated.** `planner.py:582` unions it into the
  selection, and every `OwnerBoundary` the live catalog constructs passes `()`
  (`catalog.py:444`, `:469`, `:496`, `:515`, and `catalog.py:422` for the seven capability
  boundaries). It is dead weight today, not a second containment mechanism.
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
- **The write-boundary guard also watches the three `%TEMP%` roots** (BL-138 AP-X-3-FIX,
  F138-06). `gepetto-node-trace`, `gepetto-t3` and `gepetto-gate-timing` are
  machine-global and outside every worktree, so the in-repo snapshot could not see them.
  The guard now snapshots them too, one-directionally: a new entry is an alarm, a
  disappearing one is not, since a real gate running on the same host prunes its own
  timing window. It reads them at `tempfile.gettempdir()`, which the package conftest has
  already redirected, so the check is safe to run beside a real gate.
- **The `tempfile.tempdir` redirect covers all three E3 test packages, environment
  included.** It was declared only in `E3/quality/tests/`; `E3/tests/` and
  `devtools/tests/` now import the same fixture rather than restating it. Patching
  `tempfile.tempdir` alone redirects the interpreter and nothing it spawns —
  `devtools/tests/test_lane_exec.py` drove three real gate batches per run whose children
  resolved the true `%TEMP%`, writing six node traces and three rows into the operator's
  timing store, and evicting three real rows because the store keeps a window of 3. The
  fixture sets `TMPDIR`/`TEMP`/`TMP` as well; a test whose subject is the true root opts
  out by requesting `real_temp_root`.
- **`dev.basetemp_privilege_isolation` attests more than its property text names**: the T0
  parallel heuristic tests live in a class that family owns (F138-07).
- **A Family's declared fallback owner must be an owner `owner_for_path` can return for
  the subtree it claims** (BL-138 AP-X-3-FIX, F138-08). Two E3-owned families declared
  `OWNER:E3` over trees the boundary listed no prefix for; writing the rule down found
  three more. The E3 boundary now names `Gepetto/Epoptis/`, `Gepetto/persistence/`,
  `Gepetto/E3/tests/` and `Gepetto/E3/comms_harness/` as well. `complete` is untouched
  and no plan moved — every added path is bound by a Family trigger, which
  `owner_for_path` is never reached for; what changed is that the reason code and the
  owner are true if a binding ever narrows. A surface with no owner declares
  `fallback=GLOBAL`, which is how `Gepetto/E3/quality/` stays deliberately unmapped
  without an exemption list. Held by
  `test_devinfra_catalog.py::TestFallbackOwnersAreReachable`.
- **Reviewed material consumer relations have terminal dispositions and required
  foreign assertions execute.** The consumer-containment ledger covers Bootstrap →
  MainHost, Registry, DeviceAgents, MainHostLifecycle, Profiles and `M2/service.py`.
  Live import-edge parity detects new unreviewed relations; producer plans bind the
  required foreign assertions without widening consumer-root triggers. Lost-member
  controls keep this closure enforceable in `tests/test_consumer_containment.py`:
  `test_no_new_external_production_relation_can_hide_behind_complete_true`,
  `test_every_reviewed_relation_selects_its_foreign_assertion`,
  `test_foreign_members_never_widen_consumer_root_triggers`,
  `test_losing_foreign_assertions_is_red`.
- **The ledger questions a boundary; it does not certify one** (BL-152 AP-4, F152-09).
  BL-152 shipped eight unreviewed edges across four APs and none surfaced, because every
  one of those APs planned bounded T1 and T1 never selects the devinfra Families that
  hold the ledgers — `master.md` §6.1's named failure mode, observed. At PL review two of
  the eight were the WRONG boundary and were **narrowed rather than reviewed**: the
  Router had imported `generator/{vllm,tensorrt}.py` by name (the generator package owns
  registration now, so the Router asks the package and names no emitter, CI-4/CI-9), and
  the D6 route had imported `device_agents/deploy/binding.py` to classify a binding
  failure (one `EC.profiles` bundle entry owns that composition now). Six rows in
  `BL152_RELATIONS`, three stale rows out, two `CONSUMERS` rows `NOT_MATERIAL`. The
  standing rule the finding leaves: a WO that adds an import across a capability root
  runs these two tests in its T0 loop and justifies the edge as the right boundary, not
  merely as the one its concept produced.
- **A Family claim on another owner's test file is a real cost, and must be a real
  consumer** (BL-138 AP-X-3-FIX, F138-10). `m2.config_dynamic_endpoint` named
  `EC/bootstrap/tests/test_ports.py` as trigger and WIRING member; that module imports
  nothing from `Gepetto.M2`, so it could not fail for an M2 reason, while the trigger
  made one bootstrap test plan T2 over 36 Families and 2107 nodes where every sibling
  planned T1 over 2. Both were removed; the M2 half of the port contract stays proven by
  `test_service_config.py`, an ORACLE of the same Family. Held by
  `test_m2_catalog.py::TestPortsIsNoLongerAnM2Surface`.
- **`epoptis.dependency_reporting` selects its whole offline test directory** (BL-138
  AP-X-3-FIX, F138-11). It used to enumerate eight modules and twenty-six node ids,
  because `test_world_state.py` mixed three `live` tests among its offline ones and a
  file-level member of a mixed module is credited with evidence the gate never runs
  (D22-b). The mixing was removed rather than described: every `live` node in the package
  now sits in `dependency_reporting/live_tests/`, so the offline directory can be claimed
  by one member the way the persistence and drill trees are, and a test written later is
  covered the day it lands. The 11 unregistered nodes in the inventory are that live
  directory, and no required member claims them. Held by
  `test_devinfra_catalog.py::TestDirectoryScopedFamilies` (partition, both directions)
  and `::TestLiveDeselectionInteraction::test_no_module_mixes_live_and_offline_tests_any_more`.
- **`PYTEST_XDIST_AUTO_NUM_WORKERS` is not guarded by the wrapper**, and it overrides
  `-n auto`. Provider children are protected only incidentally, by the `PYTEST_XDIST_`
  prefix sweep in `provider_environment` (`member_coverage.py:485-487`), whose stated
  purpose is a different one. A T0 `-Command` child is not protected at all.
- **Timing is never evidence.** The store is diagnostic by design (`gate_timing.py:31-34`);
  a `no baseline` or `basis changed` report (`gate_timing.py:59-61`) is an answer, not a
  failure, and the window is exactly 3 runs per basis (`gate_timing.py:55`).

---

## 10. Catalog map

The map is `Gepetto/E3/quality/CATALOG_MAP.md`: every Family in the live catalog, one row
each, grouped by owner, with its evidence category, observation scope, edge quality,
fallback, trigger surface and declared property.

It is **generated, never written** — `tests/catalog_map.py` renders it and
`tests/test_catalog_map.py` regenerates it and refuses any difference — and it is
therefore machine-consumed, so an edit to it is gated:

    python -m Gepetto.E3.quality.tests.catalog_map --write

It sat in this section until BL-138 AP-X-4, and that guard made **this sheet**
machine-consumed too: §6.1 keeps such a document triggerable, `_special_global_reason`
sends anything under `Gepetto/E3/quality/` to GLOBAL, and a line of prose here therefore
cost a ~245 s sweep. This sheet is documentation-only now (`planner.documentation_only`),
and the map keeps the gate it earns.
