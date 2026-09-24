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
(`Gepetto/E3/quality/__init__.py:72-73`) and writes the plan outside the worktree.

The planner emits `T1` or `T2` and **cannot emit a development T3** — `GateLevel` has
exactly `T1`/`T2`/`T3` (`contracts.py:289`), `plan_development` sets only the first two
(`planner.py:1374-1394`), and `validate_development_plan` refuses anything else
(`execution.py:563-564`). T0 is not a planner concept at all: it appears nowhere in
`GateLevel`, and is a wrapper-only label (`tools/lane-exec.ps1:144-145`).

---

## 2. Boundaries and sources of truth

| Source | Where | What it is authoritative for |
|---|---|---|
| **Catalog** | `catalog.py:584` `representative_catalog(ctx)` | Families, triggers, members, provider contexts, owner boundaries, irrelevant surfaces. Assembled in-process from eight modules (`catalog.py:586-598`); there is no catalog file to read. |
| **Ownership inventory** | `Gepetto/E3/devtools/ownership_inventory.json` | The declared debt of nodes no Family claims. Shrink-only. |
| **Timing store** | `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (`gate_timing.py::store_path`) | Rolling gate cost. **Diagnostic** — its only gate-relevant use is the provider **timeout** bound (BL-147 AP-5 R5, §5). |

The catalog is content-addressed: `catalog.digest` feeds the ChangeSet, the plan and
every receipt, so a catalog edit invalidates a plan built before it
(`planner.py:1019-1020`, `execution.py:565`).

**Live shape on this branch** (`catalog.py::representative_catalog`, standard context):
107 Families, 401 declared members (summed across Families), 14 owner boundaries,
6 declared provider contexts (`pytest`, `pytest_elevated`, `full_pytest`,
`powershell_smoke`, `node_test`, `pytest_assessment`); four of them bind members here —
`full_pytest` (`catalog.py::FULL_PYTEST_PROVIDER`) is bound only at T3, so a development
plan never carries it, and `powershell_smoke` binds nothing since BL-147 AP-3 retired its
only Family (`cross.target_smoke`, never batched in 163 runs); the executor still
understands the provider. The two irrelevant surfaces are `Gepetto/EC/ui/Gepetto.ico` and
`Gepetto/Gepetto.ico`, decorative icons. The two machine-consumed documents are `tools/dev-lanes.FACT_SHEET.md` and
`Gepetto/E3/quality/CATALOG_MAP.md`. The full per-Family map is §10, generated.

Edge quality across those 107: `DERIVABLE_COMPLETE` 56, `INCOMPLETE` 31, `EXPLICIT` 20.
Member roles: `oracle` 230, `wiring` 145, `non_vacuity` 26, `diagnostic` 0
(`catalog.py::representative_catalog`; counts include optional diagnostic members,
not just the members bound by a particular plan).

### Evidence domains, observation scope and disposition (BL-147 AP-2)

**Domain.** `EvidenceFamily.evidence_category` (`contracts.py:207-229`) is the Family's
evidence domain: `product` (the Gepetto runtime), `devinfra` (Test Center, lane tooling,
dev tooling), `assessment` (the Assessment Center and its dependency world) or `cross`
— the exception bridge for one oracle that necessarily protects more than one domain
(P6), never a fourth equal world. The domain follows the Family's **ORACLE** (P5):
`tests/test_evidence_category.py::_derive` classifies the paths a Family's ORACLE
members run — WIRING and NON_VACUITY members do not move it — and refuses any declared
value that differs. A path of another domain that must re-run the Family is a
**trigger** (a reach edge), not a domain: `assessment.evaluation_pipeline` triggers on
the nine root modules the Assessment tree imports, `e3.comms_harness_capture` on the
seven product modules the harness measures. Classification of an oracle path: under a
`worlds.WORLD_ROOTS` root → `assessment`; a non-test module or an entry-root declarer →
its import region (declarers: `Gepetto/bin/*` and the bootstrap service table for
product; `tools/*.ps1` and `Gepetto/Epoptis/**/*.ps1` for devinfra); a test file or other
non-module path → the tree it sits in, and where that is only the mixed `Gepetto/` root,
the repository modules and paths it references. The legacy free-form `category` slug is
retired (ruling R-E).
Live: product 68 · devinfra 36 · assessment 2 · cross 1.

**`cross` is declared, never derived by default** (BL-147 AP-3). A P6 oracle is ONE
oracle, so its paths have one role and the oracle rule cannot produce `cross`; the only
`cross` Families are the entries of `catalog_devinfra.P6_CROSS_FAMILIES`, each with its
reason, and `tests/test_evidence_category.py::TestP6CrossIsDeclaredAndRefutable` refutes
an entry that names more than one oracle or whose triggers do not reach two domains.
Today one entry: **`cross.world_lock_parity`** — oracle
`Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`, triggered by the
root and Assessment `pyproject.toml`/`uv.lock`. *Rationale:* one assertion constrains
the root world and the Assessment world together — shared packages resolve to one
version and the root runtime dependencies are declared verbatim in the Assessment world
— so a change on either side breaks it (PL R3b).

**Observation scope** (`contracts.py::ObservationScope`) is `bounded` | `repo_wide` |
`not_assessed`, declared and only ever *refutable* by the detector in
`tests/test_evidence_category.py`. It is assessed — required, and required to be one of
the first two — exactly on `devinfra` and `assessment` Families (`SCOPED_CATEGORIES`,
D-3), and refused anywhere else. Live: devinfra 27 `bounded` / 9 `repo_wide`,
assessment 1 / 1.

**Omission** is unchanged by AP-2: only `devinfra` + `bounded` with independent closure
proof may be omitted at T3, when candidate reach is proven product-only and the
invocation actually narrows (`planner.py::omissible_family_ids`,
`eligible_for_omission`, `_narrowable`). Any reached non-product domain, empty reach,
unproven closure and non-narrowable evidence remain included; candidate-bound product
Full pytest remains mandatory under Stage-5. The domain matrix of the BL-147 concept
(§3.3) is AP-4's.

**Disposition** (`EvidenceFamily.disposition`, `contracts.py::Disposition`) records the
AP-2 ruling per Family: `KEEP`, or `RECLASSIFY` / `SPLIT` / `NARROW` (all applied by
BL-147 AP-3: a surviving parent keeps its record, a dissolved parent leaves the catalog
with it and its successors are `KEEP`); `MERGE` / `RETIRE` leave the catalog, so no live
Family carries them. One declaration, `catalog.py::FAMILY_DISPOSITIONS`
(`catalog.py:533`); an id there naming no live Family refuses the catalog. It is catalog
identity (it moves the digest) and **not a planner input**. Live: KEEP 93 ·
RECLASSIFY 11 · NARROW 2 · SPLIT 1.

**AP-3 reshaping, live.** `dev.lifecycle_drill_surface` is eight `dev.drill_*` Families,
one per drill module, each triggered by the controller scripts whose verbs it drives
(`catalog_scoped.DRILL_FAMILIES`); `dev.integration_candidate_state_machine` no longer
names any drill (22 members out). `dev.quality_engine_surface` is five:
`dev.quality_engine_core` (core modules → whole suite), `dev.quality_catalog`,
`dev.quality_gate_timing`, `dev.quality_node_trace`, `dev.quality_engine_tests`
(`tests/**` → whole suite). Since AP-4 the split selects as well as attributes: a test,
fixture or `worlds.py` edit plans bounded to the Families naming it (§4, R3).
`tools/check_import_boundaries.py`
is gate evidence as a member of `dev.ownership_ratchet`
(`Gepetto/E3/devtools/tests/test_import_boundaries.py`).

**Wiring and diagnostic evidence cannot stand in for a proof.** `semantic_proof_required`
demands a required member that is both `ORACLE` and `INDEPENDENT`; `non_vacuity_required`
demands a required `NON_VACUITY` member; a `DIAGNOSTIC` member may never be required, and
a `SELF_DERIVED` member may never be an oracle (`contracts.py:505-514`,
`contracts.py:384-387`). All four are construction-time refusals: a catalog that breaks
them does not load.

**Boundaries with `complete=True`:** `M2`, `S1`, `EC.Bootstrap`, `EC.Contracts`,
`EC.DeviceAgents`, `EC.MainHostLifecycle`, `EC.Profiles`, `EC.Registry`, `EC.Router`,
`EC.UI`, `EC.WorkerBee`, `Gepetto.Config`, `MK`.
`complete=False`: `E3` (`catalog.py::representative_catalog`). Only a
`complete=True` boundary can contain a T2; the rest fall through to GLOBAL (§4).
`S1` is complete since BL-147 AP-2 over its blocking Families **and** four M2 peers
(`catalog.py:565`, `S1_BOUNDARY_PEERS`): the S1-located evidence of M2 governance
enforcement stays M2's by property, so the S1 partition holds only with it.

**Exact triggers outside a boundary** (BL-160 AP-3, F160-02). `Gepetto/EC/caddy/Caddyfile`
lies under no boundary prefix and is mapped by exact trigger in two Families, one per
thing its bytes are proved for: `ec_bootstrap.start_decision_core` (its `{$GEPETTO_*}`
placeholders == `facts._CADDY_ENV`, `EC/bootstrap/tests/test_facts.py`) and
`ec_ui.runtime` (`UI_EXTERNAL_TRIGGERS`; the runtime Node oracle reads the UI handler's
revalidation header). A Caddyfile edit plans those Families bounded, not
`UNMAPPED_CHANGED_PATH`. Neither boundary's prefixes change; the bootstrap and UI
catalog proofs admit exactly these external triggers.

**The capability contract** (`catalog_capabilities.py:176-204`): one Family per
capability; its ORACLE member is exactly the module root and exactly one; WIRING members
are permitted, must be `INDEPENDENT`, and must lie **outside** the prefix. Completeness is
structural — prefix trigger plus directory member — so a file added under the prefix is
triggered and executed the day it lands, with no catalog edit
(`catalog_capabilities.py:37-42`). A capability that is also a library needs a second,
cross-domain Family for its outside consumers — `cross.worker_tool_surface`,
`cross.governance_library_surface` (`catalog_capabilities.py:68-75`).

---

## 3. Entry points

    representative_catalog(required_context)      catalog.py:584
    collect_development_changeset(...)            source.py  (via __init__.py:73)
    plan_development(changeset, catalog)          planner.py:1000
    validate_development_plan(plan, catalog)      execution.py:555
    execute_plan_batch(...)                       execution.py:2180
    validate_plan_satisfaction(...)               execution.py:2353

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

`plan_development` walks the surfaces of the ChangeSet. The development entry point for
a live worktree is `planner.plan_worktree(root, catalog)`: snapshot, world dependency
deltas (`worlds.production_dependency_deltas`), plan -- and `integration.py plan`
passes the same deltas to T3 planning (BL-147 AP-4 WO-4-D, PL R1). A caller that cannot
compute them passes None, and a world lock in the change set then plans GLOBAL. A
transitive-only lock move resolves through a DIRECT dependent that moved in the same lock
diff and is imported (`DependencyDeltas.parents`, PL R2); without one it is GLOBAL. Deleted
counterparts of renames are surfaced separately (`planner.py:116-118`); ADDED, RENAMED and
UNTRACKED are marked `introduced` (`planner.py:113`).

**Trigger matching is one function**, shared by planning and by the catalog's own guards:
`trigger_matches` — prefix when the trigger ends `/**`, exact equality otherwise
(`contracts.py:79`).

**Provenance is measured first, outside the loop** (`planner.py:1042`): every Family
any changed path triggers, computed before the loop can short-circuit on a broadening
surface. Without that, `Gepetto/E3/quality/execution.py` — both a `SHARED_GLOBAL_SURFACE`
and a real trigger — would never be seen as triggered.

**Order of decision per surface** (`planner.py::plan_development`):

1. **Validated document** → select and trigger its dedicated oracle Family before
   other surface rules. `tools/dev-lanes.FACT_SHEET.md` maps to
   `dev.lanes_fact_sheet_consistency`; `Gepetto/E3/quality/CATALOG_MAP.md` maps to
   `dev.catalog_map_consistency`. `_document_oracle` requires machine consumption,
   an exact trigger, an `EXPLICIT`/`DERIVABLE_COMPLETE` edge and exactly one required
   pytest ORACLE member naming the declared consumer. Conflicting prose/irrelevant
   declarations or an invalid oracle contract raise instead of silently skipping.
2. **Irrelevant surface** → skipped entirely. The live catalog declares
   `Gepetto/EC/ui/Gepetto.ico` and, since BL-147 AP-4 WO-4-C, `Gepetto/Gepetto.ico`:
   decorative icons with no behavioral contract (`catalog.py::representative_catalog`).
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
   `_contained_conftest_owner`, `planner.py:207`): a nested
   conftest whose directory lies under an owner with `complete=True` records that owner for
   containment with `INCOMPLETE_EDGE` — unless another owner's prefix is nested inside the
   directory or a Family outside the owner's blocking set names the file by a bounding
   (non-`**/`) trigger; the root conftest, no owner or an incomplete owner fall through to
   rule 5 unchanged. Both branches also select the `**/<glob>` Families matching the file
   (`dev.consumer_map_parity` on every `.py`, PL R3).
   Rules 1-4 are proofs about the surface, not reasons, and end its evaluation. From rule
   5 on, every rule adds the reasons it finds as *candidates*; none decides alone.
5. **Special global reasons** (`planner.py::_special_global_reasons`, `:418`), each GLOBAL:
   - a catalog module (`catalog.py`, `catalog/…`, `catalog_*`) → `CATALOG_CHANGE`
   - a quality machinery path or an unclassified quality path (R3 below)
     → `SHARED_GLOBAL_SURFACE`
   - `pyproject.toml`, `pytest.ini`, root `conftest.py`, `.gitignore`,
     `.gitattributes` or a nested `conftest.py` not bounded above
     → `GLOBAL_TEST_INFRA_CHANGE`. Root `pyproject.toml` is **section-aware** when the
     plan has `lock_deltas` (BL-147 AP-4 WO-4-C, design §1 #4b): if only
     `[project.dependencies]`/`[project.optional-dependencies]`/`[dependency-groups]`
     and periodic-check tool sections (`tool.ruff|pyright|basedpyright|deptry|importlinter|ty`)
     moved, the reason is dropped and the moved requirements go through the package rule
     below; any other or unknown section keeps it.
   - a world lock (`uv.lock`, `Gepetto/E3/assessment/uv.lock`) with **no** `lock_deltas`
     → `UNMAPPED_CHANGED_PATH` (F-A: an unresolved package set is an unknown one)

   A surface with a special reason selects nothing on its own account; rules 6-7 still
   run on it, for the record only.
6. **Matching Families** (a bounded quality surface takes R3's branch instead):
   - an *introduced* **structural** path with no `EXPLICIT`/`DERIVABLE_COMPLETE` family
     naming it by an **exact** trigger → `STRUCTURAL_EXPANSION` → GLOBAL
     (`_exact_trigger`, `planner.py:123`)
     — **except** under a complete owner whose prefix is not itself structural: then
     `INCOMPLETE_EDGE` + owner containment (design §1 #9; `Gepetto/EC/contracts/` keeps
     the sweep, its prefix is structural)
   - `EXPLICIT` or `DERIVABLE_COMPLETE` → the Family is selected, bounded
   - `fallback == "GLOBAL"` (the `cross.*`/INCOMPLETE fallbacks) → `INCOMPLETE_EDGE`
     **resolved by the consumer closure** (below): the Family and the closure are
     selected, `T2`. A hole, an absent map row or an unavailable map keeps
     `SHARED_GLOBAL_SURFACE` → GLOBAL; owner `Shared` always keeps it
   - no boundary for the owner → `UNKNOWN_SEMANTIC_OWNER` → GLOBAL
   - boundary `complete` → `INCOMPLETE_EDGE`, owner recorded for containment
   - boundary not `complete` → `INCOMPLETE_EDGE` → **domain-GLOBAL** (PL R4): every
     Family of the matching Family's evidence domain, plus the closure, ordinary
     batches, `T2` — never the other domains
7. **No bounding Family**: introduced + structural → `STRUCTURAL_EXPANSION` (or
   containment, as in 6); a complete owner → `INCOMPLETE_EDGE` + containment; otherwise
   a hole-free consumer closure with at least one consumer → `INCOMPLETE_EDGE` resolved
   by that closure (design §2 rule 2: package markers such as `Gepetto/E3/devtools/__init__.py`);
   otherwise an owner → `INCOMPLETE_EDGE` → GLOBAL under the incomplete E3 boundary; no
   owner → `UNMAPPED_CHANGED_PATH` → GLOBAL.

**The consumer map and closure** (BL-147 AP-4 WO-4-C, design §3, PL R1/R3;
`planner.py::consumer_closure`). `catalog_consumers.json` is generated by
`tests/consumer_map.py --write` from the tracked and non-ignored untracked Python files,
the ownership inventory and both world venvs, and pinned by `tests/test_consumer_map.py`
(`dev.consumer_map_parity`, selected by every `.py` change). It is a `catalog_*` file:
regenerating it is a `CATALOG_CHANGE` — **except** a measured diff confined to test
modules' own edges (BL-160 AP-3, F160-01; `planner.py::ConsumerMapDelta`): a test
module's entry in a `tests` list, its own importer-less row, or its entry in a world's
`executed`/`distributions`/`unresolved`/`opaque` data, with every such test module in the
change set. That diff plans only the map's complete exact-trigger Family
(`dev.consumer_map_parity`), so the change plans what the test module plans. The diff is
measured by the caller against HEAD (`production_consumer_map_delta`, passed by
`plan_worktree`); unmeasured, unreadable, or touching `production`/`providers`/any
other key, it stays `CATALOG_CHANGE` (PL R3). `integration.plan_integration` passes no
delta, so T3 is unchanged. Edges: static imports (the `_Graph` rule), every
package `__init__.py` executed on the way, bare `sys.path` imports resolved from the
importing file upward, string literals naming `Gepetto.X` (`-m` launches,
`import_module`), and for an *opaque* file (a non-literal dynamic import) every module
under each Gepetto package it names. The closure of a surface — added to **every**
non-GLOBAL surface (R1), and its Families counted as triggered — is one hop: the Families
running each test module importing it; under each importing `conftest.py`'s directory;
through any other fixture provider (under `tests/`, or declared:
`EC/file_service/test_support.py`, `EC/registry/test_support.py`), that provider's own
importers; the bounding Families of each production importer outside the surface's
owner; and (w) every Family of a dependency world whose executed set holds the surface
(F-B: the Assessment world executes 136 modules outside its tree). A consumer no Family
runs is a **hole**, unless the ownership inventory declares it `unregistered` (the live
smokes). Holes never narrow: the surface keeps the answer it had without the map, but
the (w) reach edge is selected regardless (R2). A disposable mirror carries no map, so
there the planner is the pre-map planner.

**Package rule** (design §5.3 as ruled by PL R4; `plan_development(..., lock_deltas=)`,
`worlds.py::dependency_deltas`). For each package a world lock or pyproject moved,
reported on `<file>#<package>`: `pytest` or a `pytest11` plugin of that world →
`GLOBAL_TEST_INFRA_CHANGE`; imported by the world's executed modules → `INCOMPLETE_EDGE`,
the importers planned as if modified (root world) or the world's own Families (another
world); a declared CLI-only tool → `dev.dependency_surface_preflight`; anything else —
transitive-only, unimported, unresolvable → `UNMAPPED_CHANGED_PATH` → GLOBAL. The
consumed deltas are recorded in the diagnostic, digest-bearing plan field
`EvidencePlan.lock_deltas` (present only when non-empty).

**Reason precedence** (BL-147 AP-4 R2; `planner.py:295` `REASON_PRECEDENCE`, data applied
by `resolve_primary`, `:327`). Of a surface's candidates the highest in this table is its
one **primary** reason (`EvidencePlan.reasons`: exactly one per surface, refused
otherwise by `EvidencePlan`); the rest are `EvidencePlan.secondary_reasons`, diagnostic
and without plan-shape effect. Only the primary's effect is applied.

| rank | code | shape |
|---|---|---|
| 1 | `CATALOG_CHANGE` | GLOBAL |
| 2 | `SHARED_GLOBAL_SURFACE` | GLOBAL |
| 3 | `GLOBAL_TEST_INFRA_CHANGE` | GLOBAL |
| 4 | `STRUCTURAL_EXPANSION` | GLOBAL |
| 5 | `UNKNOWN_SEMANTIC_OWNER` | GLOBAL |
| 6 | `UNMAPPED_CHANGED_PATH` | GLOBAL |
| 7 | `INCOMPLETE_EDGE` | containment, or GLOBAL under an incomplete boundary |
| 8 | `DEVINFRA_ONLY_OMITTED` | omission (T3 only; surface = the omitted Family id) |

Every GLOBAL code outranks every other, and `_rank_table` refuses a table that breaks
that, so a losing reason is always under a GLOBAL winner and cannot move the shape.
`secondary_reasons` enters the plan digest when present and is absent from the payload
when empty (uncontested plans keep their identity). Held by
`tests/test_reason_precedence.py`.

**R3: the `Gepetto/E3/quality/**` refinement** (BL-147 AP-4; `planner.py:401`
`quality_surface_class`, `:456` `_quality_bounded`). GLOBAL is kept where gate semantics
change; the rest is bounded.

| class | paths | plans |
|---|---|---|
| `MACHINERY` | `planner.py`, `execution.py`, `integration.py`, `contracts.py` | `SHARED_GLOBAL_SURFACE` + D26 sweep |
| `CATALOG` | `catalog.py`, `catalog/…`, `catalog_*` | `CATALOG_CHANGE` + D26 sweep (`catalog_consumers.json`: bounded for a measured tests-only diff, F160-01) |
| `BOUNDED` | `tests/**` except `conftest.py`; `FACT_SHEET.md`; `CATALOG_MAP.md`; `gate_timing.py` (BL-147 AP-4 WO-4-C: diagnostic, cannot alter a receipt) | the Families whose bounding trigger matches or whose required member runs the path, plus any `**/<glob>` Family matching it (the two documents keep rules 1/3) |
| `DIGEST_BOUND` | `worlds.py` | bounded as above while the catalog digest is unchanged, else `CATALOG_CHANGE` |
| `UNKNOWN` | anything else: `__init__`, `identity`, `source`, `node_test`, `member_coverage`, `gepetto_node_trace`, `tests/**/conftest.py`, any new module | `SHARED_GLOBAL_SURFACE` (fail-closed) |

The bounded branch selects the naming Families **regardless of their declared edge**:
`dev.quality_engine_core` and `dev.quality_catalog` declare INCOMPLETE/GLOBAL because the
machinery and the catalog can change what every trigger means, and those paths keep
their GLOBAL through rule 5. "Digest unchanged" is decided from the changeset: the map
pins the map-context catalog digest (`Catalog digest (map context)` in `CATALOG_MAP.md`,
rendered by `tests/catalog_map.py`, refused stale by `tests/test_catalog_map.py`), so a
digest move cannot land without `CATALOG_MAP.md` in the same change. `worlds.py` beside a
changed `CATALOG_MAP.md`, or with no selected member running `test_catalog_map.py`, is
`CATALOG_CHANGE`. An introduced file keeps rule 6's `STRUCTURAL_EXPANSION` (a new test
module still sweeps). Held by `tests/test_quality_refinement.py`, which also replays the
AP-2/AP-3 commit (`tests/fixtures/bl147_ap2_ap3_dirty_set.txt`).

**Structural** means any path under `Gepetto/E3/quality/`, or a path whose components
include `adapter(s)`/`contract(s)`/`provider(s)`/`route(s)`, or whose stem ends
`_adapter`/`_contract`/`_provider`/`_route` or starts with those prefixes
(`planner.py:262`, `planner.py:70`).

**Outcome** (`planner.py::plan_development`): GLOBAL fallback → every Family selected, `T2`;
otherwise affected owners → the union of their boundaries' `blocking_family_ids`, `T2`;
otherwise an `INCOMPLETE_EDGE` resolved by closure, package rule or domain → `T2`;
otherwise `T1`. A recorded owner whose boundary is not `complete` raises rather than
silently narrowing.

**The D26 conservative sweep** (`planner.py:1366`): if any primary reason is
`CATALOG_CHANGE`, or any changed path is `contracts.py` / `execution.py` /
`integration.py` / `planner.py` (`planner.py:82`), then every Family carrying a required member with a deselected
marker is forced `TRIGGERED`. On this branch that is 13 Families. Finally
`triggered &= selected` (`planner.py:1396`).

---

## 5. From plan to attestation

**Batching** (`planner.py:906-962`). Members are grouped by
`(provider, digest(execution context))` and one `ProviderBatch` is emitted per group,
id = `batch:` + 20 hex of a domain-separated digest over provider, members and context
(`planner.py:883-903`).

Two rules decide what enters a batch:

- **Binding.** `member_is_bound` (`contracts.py:164-175`) — a required member with a
  deselected marker is claimed **only** when its Family is triggered. Untriggered means
  neither executed nor attested, so the claim and the execution are the same set.
- **Substitution.** A `pytest` member with **no** deselected markers may be replaced by
  the `full_pytest` provider when the plan is a GLOBAL fallback (`planner.py:934-941`,
  `full_pytest_substitution=global_fallback` at `planner.py:1397`). A member the full run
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
batch context exactly, so a missing or foreign world venv is BLOCKED. The identity is
`<interpreter>|<major>.<minor>`: another minor is refused, another patch is not. Placement is a
catalog invariant (`catalog.py::_require_world_placement`): no `pytest`/`pytest_elevated`
selector under a world root, no world selector outside it. Full pytest `--ignore`s every
world root — the root interpreter cannot collect it — and `require_world_coverage` refuses
any plan holding a Full-pytest batch without a world batch selecting that whole root
(PL R2). `Gepetto` is installed in no world; it comes from `PYTHONPATH`. The root lock and
the Assessment lock must agree on every shared package, and the root runtime
dependencies appear verbatim in the Assessment world
(`Gepetto/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity`). A root `uv.lock`
change reaches the Assessment world only through the package rule (§4) -- a moved package
that world's executed modules import -- no longer through a blanket trigger (BL-147 AP-4
WO-4-C, design §5.4); without `lock_deltas` any world lock plans GLOBAL. A package moved
in a non-root world selects every Family of that world (`planner.py::world_family_ids`),
not a per-importer subset. The lane dependency guard does not require `Maintenance` for
the Assessment world's contract files (`devtools/dep_surface.py` `DEPENDENCY_WORLDS`,
`maintenance_required=False`, BL-147 AP-X); the parity tripwire is what keeps a
shared-package move MX. The Assessment side of this contract:
`Gepetto/E3/assessment/FACT_SHEET.md` §12.

**Execution authority belongs to the batch, not the gate number.** The context is checked
three times — batch vs. live provider context at plan validation (`execution.py:593`),
actual vs. required before running (`execution.py:2238`, diagnosed field-by-field by
`context_field_diff`, `execution.py:473`), and the receipt's recorded context vs. required
at satisfaction (`execution.py:2382`). Each is an exact equality on the **whole**
`ExecutionContext` — privilege, lane, worktree, interpreter, execution owner,
serialization and target identity together, never privilege alone. An execution in the
wrong context therefore cannot become evidence. `validate_plan_satisfaction` also refuses
any batch whose outcome is not `PASS` (`execution.py:2385-2386`).

**Execution.** `execute_plan_batch` (`execution.py:2180`) resolves the basetemp, builds the
invocation, runs it, probes the source before and after, attests one `Attestation` per
member (`execution.py:2110-2124`), and returns an `ExecutionReceipt`.

**Session state bracket** (BL-147 AP-3, `execution.py:1092` `StateBracket`; T3 since
AP-4 R1). Every batch either executor runs, at T1, T2 and T3 alike (`execute_plan_batch`, and
`integration.py::execute_integration_batch` at `:650`), whatever the provider (`pytest`,
`full_pytest`, world, elevated, `node_test`, process), is bracketed through one callable,
`execution.run_bracketed_batch` (`:1224`); the verdict `block_on_state_drift` (`:1286`)
is applied last, after each executor's own identity probe. The snapshot of the declared
state roots is taken just before the provider starts and just after it ends: every `Gepetto/**/data` directory of the lane
(discovered, `.venv`/`.git`/`__pycache__`/`node_modules` pruned; `*.db` by logical
`iterdump()` content, `-shm` never, `-wal` only when its database is absent, everything
else by bytes) and the three `%TEMP%` roots `gepetto-node-trace`, `gepetto-t3`,
`gepetto-gate-timing` (by entry name, created and removed). Since BL-147 AP-4 WO-4-D
(PL R4) the roots are **per lane**: a batch observes its own `lane-<id>[-elevated]`
subtree entry by entry plus every top-level entry that is not a `lane-*` subtree;
another lane's subtree is excluded **by rule**, and the shared timing store (the store,
its `-wal`/`-shm`/`-journal` sidecars and its `.corrupt-*` copies) is DECLARED_PERSISTENT
and not observed. The only other exclusions are exact: this batch's own node trace and
its `.progress`/`.collected.*`/`.shard.*` companions, and, on T3 only, this batch's own
basetemp `gepetto-t3/<lane>/<plan16>-<batch>`; a sibling batch's basetemp is drift.
Any difference — or a snapshot that could not be taken — makes the outcome
`EXECUTION_ERROR`, is recorded in `ExecutionReceipt.state_drift`
(`execution.py:217`; part of the receipt digest; never beside `PASS`), and the CLI reports
the batch **BLOCKED** (exit 2) with the receipt path; the T3 `execute` CLI does the same
after its `RECEIPT_DIGEST`/`OUTCOME` lines. A drifted T3 receipt is non-`PASS` and never
enters a bundle. Per batch, never per batch group: each batch is its own process with its
own before/after, so a write is attributed to exactly the batch that made it. There is
no off switch.
`ProviderOutcome` is closed: `PASS` / `FAIL` / `EXECUTION_ERROR` (`contracts.py:315-318`).

**Member coverage.** Every pytest-family batch runs with the `gepetto_node_trace` plugin
(`TRACE_OPTION = --gepetto-node-trace`, `TRACE_SCHEMA = gepetto-node-trace-v3`,
`gepetto_node_trace.py:37-38`). The v3 trace carries outcome **and** duration per node;
`load_node_trace` fails closed on any shape that is not exactly v3 — a v1 or v2 file is
rejected, not upgraded (`member_coverage.py:345-389`).

**Timing** is written after the receipt exists and outside everything that decides it
(`execution.py::record_timing`, shared by both executors), wrapped so a timing failure can
never change a verdict.

**Bounded runs, full output, phases, live line, closure** (BL-147 AP-5, PL R1-R6). One
implementation serves `execute_plan_batch` and `integration.execute_integration_batch`:
`provider_launch` (bounded run), `assemble_receipt` (coverage, full output, short text,
attestations, phases) and `record_timing`. The source checks stay per executor.

- **Timeouts.** `execution.TIMEOUT_TABLE` is the one table: provider rows (`pytest`
  family and `full_pytest` 3600 s, `node_test` and PowerShell smoke 600 s floors) are
  bounded by max(floor, 3 x the slowest comparable PASS wall); `git` 120 s; the
  `wrapper:*` rows are restated in `tools/lane-exec.ps1` (`$WrapperTimeouts`, parity
  asserted by a test), and the wrapper's execution child gets the batch's provider bound
  plus a 900 s margin (`gate_timing --timeout-for`). Comparable = same gate, provider,
  catalog digest **and basis** (member set), PASS only (`gate_timing.comparable_walls`).
  Expiry kills the whole process tree (`execution._ProcessTree`: a Job Object on Windows,
  `taskkill /T /F` as fallback) and keeps the partial output. The wrapper's own bound
  (`tools/lane-exec.ps1` `Stop-ChildTree`, BL-147 AP-X) enumerates the descendants from one
  `Win32_Process` snapshot **before** killing any, then kills each: `Process.Kill($true)`
  walks the tree while killing it and was measured leaving a venv launcher's interpreter
  alive (drill: `test_lane_exec.py::TestWrapperContract::test_a_timed_out_child_is_killed_with_its_whole_tree`). Providers write to **files**, not pipes, so a leaked grandchild cannot
  hold the reader open.
- **BLOCKED.** A timeout, a provider error or a source change is `EXECUTION_ERROR` with a
  `reason:` line in the receipt text, and both CLIs report it **BLOCKED (exit 2)** with
  the receipt path (`execution.receipt_blocks`). No new outcome exists.
- **Full output.** The complete provider output is written beside the receipt as
  `<receipt>.output.txt` (`output_text_path`); the receipt text carries
  `full_output=<path> sha256=<hex> bytes=<n>` and, for a non-PASS, the head facts plus
  the **last** 19 lines / 4000 characters (`_tail_diagnostic`). Retention = the receipt's.
- **Phases.** `ExecutionReceipt.phases` = (phase, start us, us) in order: `validate`,
  `probe_before`, `bracket_open`, `collect` (launch to first node report; pytest family
  only), `run`, `bracket_close`, `probe_after`, `receipt`. In the digest only when present,
  so a receipt without phases keeps its digest. Plan building runs outside the gate and
  is not a receipt phase.
- **Live line** (`_BatchProgress`, stderr): `gate | domain | provider | completed/total |
  elapsed | phase [| plan N s]`. Plugin progress v2 counts a node **completed** at its
  call report (at teardown when there was no call), never at setup, and names the oldest
  nodes still in flight. A node is in flight from its **start** (`pytest_runtest_logstart`,
  replayed on the xdist controller), and a controller-side ticker refreshes the progress
  file while nothing reports, so a node in a long setup is visible (BL-147 AP-X, AP-5a F1).
  The plan value appears only when a comparable history row exists, with 0.1 s precision
  below 10 s (`plan 0.4 s`, never `plan 0 s`). No remainder is estimated.
- **Store** (`gate_timing.py`, schema id unchanged, additive columns applied in place):
  `family_seconds.allocated_seconds` = each node's seconds split 1/k over its k Families
  (sums to node work; the fan-out `attributed_seconds` stays), `family_seconds.domain`,
  `batch_phase`, `run.started_utc` = executor start, `run.finished_utc`; T3 accumulates
  `gate_seconds` per run id.
- **Closure** (PL R3): `gate_timing --close --sidecar` writes `<receipt>.closure.json`
  and prints it at gate close; `gate_timing --closure --sidecar …` builds one over a
  plan's batches. Schema `gepetto-gate-closure-v1`, built from each batch's
  `<receipt>.timing.json` sidecar (`gepetto-gate-timing-sidecar-v2`). Per batch
  `plan_us`/`actual_us`/`gate_us`, the measured `phases` and `unmeasured_us`; Family and
  domain rows carry `allocated_us` and `share_bp`, basis points of allocated node work
  summing to exactly 10 000 (largest remainder; all 0 when there is no node work). Only
  owned nodes are allocated, so 100 % is of attributed work. (`allocated_seconds` is the
  store column, not a closure field.) The closure is written at the close of a
  **development** gate by `tools\lane-exec.ps1`. A T3 batch writes its receipt,
  `<receipt>.output.txt` and the timing sidecar, but no closure report
  (`integration.py` calls `record_timing` and `close_run` only).

**Canonical bytes.** Every digest and every written payload goes through `canonical_json`
— sorted keys, no NaN, no whitespace — and **floats are refused outright**
(`identity.py:43-44`, `identity.py:57-66`). Digests are domain-separated
(`identity.py:68-74`); `digest_content` hashes exact bytes, so LF and CRLF are
deliberately different identities (`identity.py:76-80`).

---

## 6. Configuration and dependencies

**Markers.** `DESELECTABLE_MARKERS = ("live", "process")` (`contracts.py:48`) — the only
two a member may declare. They are registered **beside their tests**, not in the root
`pytest.ini`, because the root config is a global test-infrastructure surface and every
edit to it broadens to GLOBAL: `Gepetto/E3/tests/conftest.py:52`,
`Gepetto/E3/devtools/tests/conftest.py:64`,
`Gepetto/Epoptis/dependency_reporting/tests/conftest.py:45`. Registration only removes the
unknown-marker warning; `-m "not process"` selects against the marker either way
(`Gepetto/E3/devtools/tests/conftest.py:55-62`).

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
`D:\Temp\…` arrives as `D:Temp…` (`tools/lane-exec.ps1:670-673`).
`resolve_provider_basetemp` (`execution.py:922`) takes an explicit caller basetemp,
otherwise the wrapper's, otherwise **refuses** rather than falling back to pytest's shared
root (`execution.py:938-943`). Two directories and only two are rejected: the system temp
root itself and `<tmp>/pytest-of-<user>` — the trees pytest rotates
(`execution.py:892-919`).

**Basetemp map** (`tools/lane-exec.ps1:634-643`), one leaf per gate, lane and privilege:

| gate | leaf under `D:\Temp` |
|---|---|
| `T0` | `pytest-scoped-lane-<Lane>` |
| `T1` | `pytest-exec-t1-lane-<Lane>` |
| `T2` | `pytest-exec-t2-lane-<Lane>` |
| `NoTest` | none; `PYTEST_ADDOPTS` untouched |

An elevated caller gets the same name with `-elevated` appended
(`tools/lane-exec.ps1:642`). The wrapper **deletes the leaf before the run**
(`tools/lane-exec.ps1:653-668`), which is why T1 and T2 must not share one.

**xdist.** T1/T2 always get `-n auto` from the wrapper (`tools/lane-exec.ps1:674`). T0 is
caller-selected, so its policy is the D12 heuristic `Get-T0ParallelDecision`
(`tools/lane-exec.ps1:284`) and the wrapper **says which way it went** on a line of its
own (`tools/lane-exec.ps1:680-685`):

| `-Command` targets | `-n auto`? |
|---|---|
| no path at all — pytest collects the whole rootdir | yes (`:346`) |
| more than one path | yes (`:349`) |
| a directory | yes |
| a single file or node id | no |
| an explicit `-n` / `--numprocesses` / `--dist` / `-p no:xdist` | no (`:322-326`) |
| not a pytest command | no (`:311-314`) |

`-Command` is never rewritten; the wrapper only appends to a variable it already owns
(`tools/lane-exec.ps1:294-297`).

**Child environment.** `provider_environment` (`member_coverage.py:638`) drops
`PYTEST_ADDOPTS` unless inherited deliberately and sweeps every `PYTEST_XDIST_*` key, so a
child never inherits an outer worker id; `PYTHONPATH` is set quality-dir-first so
`-p gepetto_node_trace` resolves (`member_coverage.py:629-635`).

**Temp roots** (BL-147 AP-4 WO-4-D, PL R3), each with one producer and one class:

| root | class | cleanup point | retention |
|---|---|---|---|
| `%TEMP%\gepetto-node-trace\lane-<id>[-elevated]\<plan16>-<batch>.nodeids` (+ companions) — `member_coverage.node_trace_path` | TRANSIENT on PASS / RETAINED_ON_FAIL | retired after durable PASS publication; the next run of the lane key prunes older FAIL traces (`prune_retained_traces`) | newest `RETAINED_FAIL_TRACES = 3` per lane key |
| `%TEMP%\gepetto-t3\lane-<id>[-elevated]\<plan16>-<batch>` — `integration.t3_basetemp` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed after PASS publication (`retire_t3_basetemp`); the next T3 batch of the lane key prunes (`prune_retained_basetemps`) | newest `RETAINED_FAIL_BASETEMPS = 3` per lane key |
| `%TEMP%\gepetto-gate-timing\gate-timing.sqlite3` (+ sidecars) | DECLARED_PERSISTENT | window of 3 rows per basis | the store |
| `…\gate-timing.sqlite3.corrupt-<ts>` — `gate_timing.quarantine` | DECLARED_PERSISTENT | none by design: the only evidence of what corrupted the store | all (0 today) |
| `D:\Temp\pytest-{scoped,exec-t1,exec-t2}-lane-<n>[-elevated]` — `lane-exec.ps1` | TRANSIENT on PASS / RETAINED_ON_FAIL | removed at gate close after PASS; after any other result kept until the next same-leaf run removes it before starting | the one leaf (N=1) |

Cleanup is producer-owned and exact: only entries shaped like the producer's are pruned
(`<hex16>-<hex20>` batch dirs, `<x>.nodeids` groups), anything else in a subtree is left,
and an entry this privilege cannot remove is left and reported, never an error. Proved by
`tests/test_transient_roots.py` (AC11) and `test_lane_exec.py::TestBasetempOwnership`.

**Dependencies** (root `pyproject.toml`): Python `>=3.14,<3.15` (`:4`); runtime
dependencies `:5-14`, of which the Test Center itself needs only `psutil>=6`; the dev
group (`:16` ff.) carries `pytest>=9.0`, `pytest-asyncio>=1.0`, `pytest-xdist>=3.8.0` and
`ruff>=0.16.1` among the pinned tooling. The Assessment world declares its own
(`Gepetto/E3/assessment/pyproject.toml`, §5 *Dependency worlds*).
`drill_harness` imports `psutil` defensively so it stays importable if the dev group ever
drops it (`Gepetto/E3/tests/drill_harness.py:57-60`).

---

## 7. Failure and recovery

**The result block.** Every terminal path emits four lines —
`RESULT=` / `EXIT_CODE=` / `RUN_ID=` / `RECEIPT_PATH=` (`execution.py:405-470`,
`tools/lane-exec.ps1:415`, `:489`). `EXIT_ERROR = 3` exists so a crash is never mistaken
for a red batch (`execution.py:422`). The gate total is printed **above** the block,
never inside it (`tools/lane-exec.ps1:469`).

| Symptom | What it means | What to do |
|---|---|---|
| `bound pytest-family members reported no pytest node` | A bound member's selector matched nothing in the trace (`member_coverage.py:519-523`). | The selector is wrong, or the node was deselected. Fix the member, not the gate. |
| `bound pytest-family members reported only SKIPPED pytest nodes` | Every node of a member skipped; pytest still exits 0 (`member_coverage.py:524-528`). | The rule is deliberately coarse — **one** non-skipped node settles a member (`member_coverage.py:509-514`). Narrowing needs plan-time applicability, not a stricter count. |
| catalog digest mismatch | Either an argument differs or the catalog content moved. `catalog_digest_causes` (`execution.py:506`) separates the two; `DEVELOPMENT_CONTEXT_ARGUMENTS` (`execution.py:428`) names the CLI flag behind each context field. | Read the named cause before re-planning. |
| `T3 plan is stale before provider execution` | The candidate fingerprint moved between planning and execution (`integration.py:709`). | Re-prepare; never re-point an old plan. |
| `provider … has no owned basetemp` | Run outside the wrapper (`execution.py:938-943`). | Run through `tools\lane-exec.ps1`, or pass `pytest_basetemp` explicitly. |
| `Basetemp removal failed` | Something still holds the leaf open. Names are privilege- and lane-separated, so this is **not** a foreign owner (`tools/lane-exec.ps1:660-667`). | Close the holder. The command is not executed. |
| `PYTEST_ADDOPTS is not parseable` | Inherited garbage in the variable (`execution.py:863-889`). | Clear it and re-run through the wrapper. |

**Locked or corrupt timing store** (BL-147 AP-5 R1). A lock is not corruption:
`database is locked` is retried for at most `BUSY_BUDGET_SECONDS` (30 s) and then
answered `store blocked` with its reason — nothing is renamed. `quarantine` *renames* the
store aside only when `verified_unusable` proves it bad (not a regular file, not a SQLite
database, `quick_check` damage, or a foreign schema id), and its `-wal`/`-shm` move with
the copy. An up-to-date store is opened without taking the write lock, and the history
reads (`connect_readonly`) cannot write at all. None of this raises into a verdict:
`record_batch` and `read_report` are total.

---

## 8. Verification

**Partition proofs** — two-directional, measured rather than declared, each failing the
moment either half stops holding:

- `tests/test_m2_catalog.py::TestM2CompletenessPartition` (M2, `catalog.py:673-676`)
- `tests/test_s1_catalog.py::TestS1CompletenessPartition` (S1, `catalog.py:648-651`) —
  over blocking **and** peer Families; asserts the peers are M2 evidence located under
  the S1 prefix and load-bearing together, and that exactly 102 nodes in five files are
  M2's alone (BL-147 AP-2)
- `tests/test_bootstrap_catalog.py::TestCompletenessPartition` (`catalog.py:719-722`)
- `tests/test_capability_catalog.py::TestCompletenessPartition` (`catalog.py:609-616`)

**Ownership ratchet** — `Gepetto/E3/devtools/tests/test_ownership_ratchet.py::TestOwnershipRatchet`.
Two set inclusions asserted separately, because their failure messages mean opposite
things: `unowned ⊆ inventory` (new undeclared debt) and `inventory ⊆ unowned` (stale debt,
the half that makes the ratchet monotone). Ownership is resolved with the gate's own
matcher, `member_coverage.selector_matches_nodeid` (`member_coverage.py:237`), and
collection is a real `--collect-only` over `execution._FULL_PYTEST_SCOPE`, not a parse
(`test_ownership_ratchet.py:45-47`) — since BL-147 AP-1b two collections that partition
the tree: the root interpreter with every world root ignored, and each world's own
interpreter over its root; a missing world venv fails the ratchet rather than skipping. Live state (`ownership_inventory.json`, recorded
2026-09-04, 6620 collected): **exempt 0, unregistered 11**, all under `Gepetto/Epoptis/`.

**Write boundary** — since BL-147 AP-3 the executor's per-batch state bracket (§5), not
a test. `dev.session_write_boundary` binds the evidence that the bracket decides a batch:
`Gepetto/E3/tests/test_write_boundary.py::TestTheBracketBlocksAWrite` (ORACLE: a planted
write in a declared temp root or data dir BLOCKS the batch and the receipt names it) and
`::TestACleanBatchPasses` (NON_VACUITY: a batch writing only its basetemp and its own
trace passes). The child replica that re-ran the whole non-process `Gepetto` scope
(~280 s, never seeing a `process`, elevated or Assessment session) is retired. The
snapshot mechanics — logical DB projection (BL-050 AP-3 WO-3-B2b: a checkpoint is not
drift, a row in the WAL is), sidecars, temp entries, the exact own-trace exclusion,
fail-closed snapshots, the receipt contract — are proved in
`Gepetto/E3/quality/tests/test_state_bracket.py`. In the library, `_external_output`
(`execution.py:2412`) refuses to write any output *inside* the lane root, and
`_write_atomic` routes every write through it (`execution.py:2423-2424`).

**Mirror parity** — `Gepetto/E3/devtools/tests/test_mirror_parity.py::TestMirrorParity`
asserts the three hand-maintained mirror lists agree with the collected
`Gepetto/E3/quality` module set: `drill_harness.MIRRORED_MODULES`
(`Gepetto/E3/tests/drill_harness.py:91`), `dev_lanes_harness._MIRRORED`
(`Gepetto/E3/devtools/tests/dev_lanes_harness.py:121`), `test_lane_exec._MIRRORED`
(`Gepetto/E3/devtools/tests/test_lane_exec.py:129`). Both halves are checked — parity, and
**closure**: every intra-`Gepetto` import of a mirrored module must itself be mirrored,
measured by AST (`test_mirror_parity.py:118-144`). Closure is the half that matters; parity
alone passes a list that mirrors a module whose import is missing.

**A WO that changes T3 planning runs `-m process` in its inner loop** (BL-138 AP-10
WO-D). The drills that exercise T3 orchestration end to end —
`Gepetto/E3/tests/test_t3_orchestration_drills.py` — are `process`-marked and live
*outside* `Gepetto/E3/quality/`, so a T0 loop scoped to the module being changed never
reaches them. Worse, a development Full-pytest batch runs
`-m "not live and not process"` (`execution.py:142-144`), so the substituting run does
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
- **`peer_family_ids` is populated for `S1` only.** `planner.py:1389` unions a contained
  owner's peers into the selection. Since BL-147 AP-2 the S1 boundary names four M2
  Families whose evidence lives under its prefix (`catalog.py:565`,
  `S1_BOUNDARY_PEERS`); every other `OwnerBoundary` passes `()` (`catalog.py:609` for the
  nine capability boundaries, `:673`, `:700`, `:719`, `:724`). A peer is evidence
  located in the owner, never borrowed coverage — `TestS1CompletenessPartition` asserts
  it.
- **A prefix trigger can never satisfy the introduced-completeness check**, which demands
  an *exact* trigger (`planner.py:1159-1163`). A new **structural** file under a capability
  prefix still broadens to GLOBAL — and under `Gepetto/EC/contracts/` that is total, since
  `contracts` is itself a structural component (`catalog_capabilities.py:76-84`).
- **The Test Center bounds a change to itself only outside its machinery and catalog**
  (BL-147 AP-4 R3, §4). The four machinery modules, the catalog and every unclassified
  module still plan GLOBAL (machinery and catalog with the D26 sweep); tests, fixtures,
  the two documents and a digest-neutral `worlds.py` plan bounded. Budget a sweep for any
  AP that touches the machinery or the catalog.
- **`live` is deselected from every development and integration gate**
  (`execution.py:131-145`). Evidence that only runs under `live` is asserted by no gate —
  the Epoptis OS-observation seam is currently in exactly that position (F138-09).
- **The state bracket watches the three `%TEMP%` roots too, in both directions**
  (BL-138 AP-X-3-FIX F138-06, BL-147 AP-3). `gepetto-node-trace`, `gepetto-t3` and
  `gepetto-gate-timing` are machine-global and outside every worktree. Until BL-147 AP-4
  WO-4-D another lane's gate running at the same moment BLOCKED a batch (WO-3-A E2).
  Since then the machinery writes only into `lane-<id>[-elevated]` subtrees and the
  bracket excludes other lanes' subtrees by rule (PL R4). Accepted residual: a TEST that
  writes into another lane's subtree goes unseen; a top-level entry is still drift.
- **T3 brackets the primary worktree.** Since AP-4 a T3 batch snapshots the candidate
  worktree's `Gepetto/**/data`, where the services run from; a service writing there
  during a T3 batch BLOCKS it, exactly as another lane's gate does on the `%TEMP%` roots.
  Re-run, or stop the writer, rather than widen the bracket.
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
  prefix sweep in `provider_environment` (`member_coverage.py:643-645`), whose stated
  purpose is a different one. A T0 `-Command` child is not protected at all.
- **Timing is never evidence.** The store is diagnostic by design (`gate_timing.py` module
  docstring); a `no baseline`, `basis changed` or `store blocked` report is an answer, not a
  failure, and the window is exactly 3 runs per basis (`gate_timing.WINDOW`). The one
  gate-relevant use is the provider timeout bound (BL-147 AP-5 R5), and it only ever
  raises a bound above its floor.

---

## 10. Catalog map

The map is `Gepetto/E3/quality/CATALOG_MAP.md`: every Family in the live catalog, one row
each, grouped by owner, with its evidence category, observation scope, disposition, edge
quality, fallback, trigger surface and declared property.

It is **generated, never written** — `tests/catalog_map.py` renders it and
`tests/test_catalog_map.py` regenerates it and refuses any difference — and it is
therefore machine-consumed, so an edit to it is gated:

    python -m Gepetto.E3.quality.tests.catalog_map --write

It sat in this section until BL-138 AP-X-4, and that guard made **this sheet**
machine-consumed too: §6.1 keeps such a document triggerable, `_special_global_reason`
sends anything under `Gepetto/E3/quality/` to GLOBAL, and a line of prose here therefore
cost a ~245 s sweep. This sheet is documentation-only now (`planner.documentation_only`),
and the map keeps the gate it earns.
