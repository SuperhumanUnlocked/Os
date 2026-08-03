# BL-052A-S3-A — Concept: Qualification Runner

**Version:** v1.3 — parser-evidence ruling and AP-4x contract cut, 2026-08-03 · **Branch:** `feature/bl-052-campaign`
**Status:** OPERATOR-APPROVED CORRECTION. The pilot and same-combination rerun are architecture inputs; corrections continue to fold in place with dated markers.
**Predecessor:** S2b CLOSED (`bl-052a-s2b-done`); G4 closed for computation, start ENFORCEMENT is exercised by the first W8 pilot.
**Normative frame:** `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` v1.6 — I3, I4, I12/§3b.5, I13/§3b.6, §3b.1 · `workspace/BL-052A_Integration_Requirements.md` §5 · frozen historical contract `assessment-contract@v1` = `Gepetto/E3/llmac/MEASUREMENT_LOGIC.md`; J2 requires a new contract version for the parser-evidence semantic correction (§3.5a).
**IST source:** Windows-CC probes 2026-07-31/2026-08-02; W2 capability documents plus Windows/Spark AP-5x parser-evidence probes, adjudicated 2026-08-03.

---

## §1 What this stage is

S3-A builds the **smallest end-to-end qualification loop** that can run one real vLLM/model combination, then lets observed behaviour reshape both the code and the assessment content. It does not attempt to finish a universal Assessment Center before the first measurement.

### §1.1 The three campaign questions (operator ruling 2026-07-31)

The assessment center establishes qualitative suitability. Concretely:

1. **Is the estimated hardware fit real, and how much headroom is there?** Specifically: what is the maximum usable KV-cache headroom for this model on this device?
2. **Does the model start cleanly, and do the tests run through** — tool calling above all?
3. **What is the quality?**

Best case: everything works in one pass. Worst case: the model does not start. Between those lies a wide field of gradations — parser failures from wrong launch parameters, from genuine defects, or from missing support in that runtime version. **Distinguishing these three causes is a primary job of this stage**, not a side effect (§3.4).

### §1.2 How that maps to the frozen layer model

| Operator question | Layer | Note |
|---|---|---|
| 2 — starts cleanly | **L0** feasibility | load, identity, readiness, active parser/backend, clean shutdown+restart |
| 2 — tests run through | **complete L1** contract admission | tool selection and arguments, no-tool-when-none, nonexistent-tool refusal, tool-error handling, reasoning/content separation |
| 3 — quality | **compact common L2** | identical Core Pack for every subject; this is the comparability spine |
| 1 — hardware fit | **warm/steady L4** | startup, TTFT, ITL, throughput, peak + steady memory, UMA watch |
| 1 — KV-cache headroom | **Calibration partition** | §3.10 — a search, not a measurement; per I3 it never shares task instances with Evaluation |

This set is exactly the framework's **Visit A**. The operator ruling and the framework agree.

### §1.3 Practice-guided development — operator ruling 2026-08-02

The development loop is binding:

**Build → Run → Inspect → Correct → Rerun → Expand.**

The first vLLM combination tests the model, runtime, launch profile, instrumentation, evaluators and architecture at the same time. Pilot 1 may justify local corrections after one observed case. A shared abstraction requires either two real cases or a hard invariant that makes delay unsafe. No wider suite, Visit B machinery, derived status model or generic completeness framework is built merely because it may later be useful.

"Quick and dirty" means the smallest coherent vertical path. It does not bypass device provenance, E³→EC ownership, catalog binding, append-only evidence, or refusal on a known mismatch. Pilot 1 is developmental evidence, not a portfolio qualification claim.

## §2 IST (2026-07-31 plus AP-4 probe 2026-08-02)

**Anchors:** branch clean · five gates in `tests/e3/gates.py` · two demo-scoped catalog specs.

**AP-4 probe:** no `QualificationPlan` exists; `layer` and `qualification_layer` represent the same L0–L5 concept under two names; `visit` is forbidden on campaign cells; there is no catalog-wide version; task/evaluator/result-schema identity is not productively bound; the live ledger contains one `CAMPAIGN_COLUMN_SEALED` event and no catalog entries, campaigns, cells or runs.

**The 21-step traversal.** Steps 1, 3–8 and 15–17 exist. The break is the middle and the tail:

| # | Step | State |
|---|---|---|
| 2 | Author + freeze the entry's result schema | **Transport EXISTS.** The catalog is kind-agnostic; `ENTRY_KIND_RESULT_SCHEMA` (`catalog.py:60`) authors, projects, resolves and reads like any other kind, and a test proves it. Missing: a productive producer, and the relational binding of a task or evaluator to a named schema version and digest |
| 9 | Start the runtime from published artifacts | **GAP.** `project-launch` renders a start script + `SCRIPT_READY`; nothing executes it |
| 10 | Plan the run — QUALIFICATION manifest with its layer | **GAP.** `manifest.create_manifest` accepts it; no caller passes it. `adapters/manual_prp_lifecycle.py` is the only lifecycle adapter and hardcodes `RUN_KIND_PRP` (`:28`, `:74`) |
| 11 | Bind run-spec to catalog + task + evaluator, versions AND digests | **GAP.** `create_manifest` takes a bare `run_spec_id`, no catalog reference; no pre-start check |
| 12 | Execute the catalog-bound task | **GAP.** `driver.LlmacDriver.execute` runs two hardcoded `probe_specs.PROBE_SPECS` plans |
| 13 | Select and run the authorized evaluator | **GAP.** `PROBE_SPECS[version]["scorer"] != "fc" → return {}`. One evaluator, hardwired |
| 16 | Ingest as `RUN_RECORDED` | **EXISTS, lossy.** `ledger/bundles._run_block` drops `layer`, `qualification_layer`, `qualification_id`, `judged_results`, `task_reference` |
| 18–21 | Qualification identity, status, evidence-complete, sealed record | **GAP.** `qualification_plan_version`, `qualification_status`, `qualification_evidence_complete` — zero hits in the tree |

**Catalog.** Admission path complete and working (author → `SPECIFICATION_AUTHORIZED` → views → binding resolution, four closed refusals), and deliberately kind-agnostic: it checks shape and does not interpret body content. **`qualification_content` is not a field of this contract** — it appears only as a hand-written key in two demo fixture bodies.

**Frozen contract.** Fixes A1–A7, B1–B3, C1–C5, D (L0–L5 + D-L1…D-L5), E1–E6, F1–F9, G1–G4, H1–H3, J1–J4. Zero occurrences of "visit" — it partitions by LAYER only. **This is an ownership boundary, not an omission:** the contract governs measurement semantics; the visit split is program sequencing and lives in the framework (§3.8).

**Evaluators.** `d21.py` emits an ad-hoc dict, no contract module. Seventeen other evaluation surfaces. One task evaluator, selected by a hardcoded scorer string.

**Tests.** CORE 21 · RUNTIME 8 · CONTRACT 35 · LEGACY 12 · STAGE_CLOSE 2. Undeclared test files are a hard error at STAGE_CLOSE.

**Two mis-classified records.** `019f8a17` and `019f84f4` both ended in HTTP 404 from a served-name mismatch — our configuration, not the candidate — and both stand as `run_validity=VALID`. One carried a wrong mechanism conclusion in the W2 matrix for ten days.

**Parser capability baseline and evidence gap (adjudicated 2026-08-03).** `BL-052_W2_Runtime_Capability_Report.md` and `BL-052_W2_Runtime_Capability_Matrix_Spark.md` remain the manual capability/preparation basis. They already distinguish model-specific built-in parsers, plugin-only paths (`super_v3`, `nano_v3`), image constraints and one validated plugin-class mechanism. They are curated guidance, not runtime evidence; BL-052 adds no parser-capability database or automated research system.

The retained real vLLM fixtures prove only requested parser arguments (`requested_args_echo`), which current QUALIFICATION validity rejects. Installed-source inspection across the five local vLLM images found no normal-init, identity-bearing selection record for the native parser IDs inspected; the same ID may also map to a different implementation across image versions. This establishes a parser-telemetry contract gap, not missing parser support. Plugin capability remains governed by W2 and the concrete bound artifact; the Spark census did not inspect or refute it. Backend evidence is separate: runtime-originated attention/MoE/GEMM selection exists on conditional paths, and the current extractor misses at least one active-attention form.

## §3 Design

### §3.1 The freeze surface

Before Pilot 1, freeze only what is required to reproduce that pilot: `assessment_contract_version`, task/evaluator/result-schema bindings, task inputs, layer/partition/pack/regime/visit labels, the subject/runtime/profile identities and the produced result shape. Trial counts, wider packs, Visit B, derived qualification status and generalized completeness remain provisional.

`QualificationPlanV1.layer` is the canonical plan spelling because the frozen measurement contract names `layer`. The existing manifest's validated `qualification_layer` remains a pilot adapter field; AP-6a maps it from plan `layer` and refuses divergence. Retirement of either manifest field is deferred until the rerun proves the stable shape.

The same combination is rerun after corrections. Only then may the stable part of the instrument become a reusable contract. This preserves comparability without pretending that an unexecuted design is already mature.

### §3.2 The change path

ML A5: `qualification_id = subject_id + qualification_plan_version + assessment_contract_version`. A suite change raises the **plan version**; prior evidence stays valid under its own version rather than being invalidated. **The plan version does not exist in the codebase** — building it is what makes the frame honest rather than decorative. Precedent: the evidence store enforces "never overwrite" and never built the correction path, which is why two provably wrong records are stuck today.

### §3.3 Pilot economy and claim boundary

Pilot 1 executes one complete pass of the small Visit-A pack during one authorized startup wherever the task does not itself require restart. It records exactly which tasks ran and which contract obligations remain unmet. It does **not** claim final qualification, full statistical confidence or campaign completeness.

The same model/runtime/profile combination is rerun after instrument corrections. Trial repetition, criticality classes and wider budgets are decided from the observed run shape before expansion, never used to delay the first run. I12 still applies: no start-only run, and every task authorized for the current pilot visit executes before shutdown unless a harness defect blocks the visit.

Abort meanings stay separate: candidate/runtime weakness may end a visit; an instrument or configuration defect blocks attribution and triggers correction. Portfolio saturation remains a later campaign decision, outside the pilot build.

### §3.4 Failure attribution — the gradation ladder

Between "works" and "does not start" lies a field of parser failures: from wrong launch parameters, from genuine defects, from missing runtime support. Telling these apart is a primary output.

The framework carries the split (§3b.5, retry accounting): **harness, wrapper, capture, attach, descriptor, identity, `MANIFEST_MISMATCH` and `PROFILE_MISMATCH` defects consume no hypothesis budget and block the cell until corrected.** Only model/runtime configuration hypotheses consume budget.

| Observation | Reading | Cost |
|---|---|---|
| Our setup was wrong (served name, descriptor, wrapper) | `run_validity=INVALID`, `invalid_reason` per C2 | No hypothesis consumed; cell blocked until fixed |
| Plausibly a launch-parameter choice | Hypothesis: one load-bearing change, retry | One of three |
| Runtime version does not support it | `VALID`, `failure_class` per C4 | Cell closes, filled not failed |

**Default is fail-closed against us:** a failed start is not attributed to the model until the known harness, identity, rendered-profile and runtime-support checks have been inspected (§3.5). If the cause remains unclear, it stays unresolved and drives the correction loop. Operator experience and both mis-classified records agree — most early failures trace to incomplete preparation, not to the model.

### §3.5 Launch parameters in Pilot 1

The full `LaunchMechanismObligationProfile` is deferred with AP-3. Its present knowledge base is too sparse to improve the first run. W2 remains the manual authoring basis for expected parser, known native/plugin mechanism, image constraints and preparation risks; it is never promoted into observed runtime truth.

Pilot 1 uses one operator-reviewed startup profile and records: every explicitly set parameter, every declared `RUNTIME_DEFAULT`, the rendered launch artifact, the runtime-reported effective configuration available at startup, and the exact image/parser/backend identities. For a plugin path it additionally binds the plugin artifact digest and load/mount path. Missing comprehensive guidance does not block the pilot.

Attribution remains fail-closed against the instrument: a start or parser failure is not called model weakness until the known harness, identity, rendered-profile, plugin preparation and runtime-support checks have been inspected. An unresolved cause stays unresolved and feeds the post-pilot correction loop. Pilot observations are the evidence used to decide whether AP-3 is worth building.

### §3.5a Parser truth and admissible evidence — operator ruling 2026-08-03

Parser truth has three levels and no new store:

| Level | Meaning | Source |
|---|---|---|
| **Declared requirement** | parser expected for the model; built-in or plugin preparation path | operator-reviewed W2/profile preparation |
| **Effective binding** | exact image digest, startup-profile hash, rendered launch, requested parser ID and plugin artifact/load path where applicable | existing Profile/Resolved Launch/manifest artifacts |
| **Observed qualification** | readiness, runtime evidence where available, and authorized L1 parser-dependent results | existing capture and E³ `RUN_RECORDED` path |

`assessment-contract@v1` C5/H2 requires a directly confirmed active parser. The AP-5x probes show that current vLLM native parser paths cannot satisfy that requirement at normal initialization. J2 therefore requires a new contract version before AP-5a. `assessment-contract@v1` remains frozen for historical evidence; AP-4x authors `assessment-contract@v2` with only the bounded parser-evidence correction below. No v2 qualification run may start before that amendment is authorized and consumed.

The v2 contract permits two parser-evidence paths:

1. **`registration_confirmed`** — runtime-originated evidence directly identifies the selected parser implementation.
2. **`operational_binding_confirmed`** — the exact effective binding is mismatch-free, the runtime reaches readiness, and the complete authorized positive and negative L1 parser-dependent set passes. This proves the operational binding of the named parser configuration, not direct observation of its internal class.

Validity and outcome remain separate. Constituent L1 runs are not made valid by passing themselves: their run validity uses the exact effective binding, successful readiness and absence of a known mismatch. `operational_binding_confirmed` is derived only after the required L1 set completes; it never rewrites a task FAIL into INVALID or a task PASS into VALID.

| Observation | Reading |
|---|---|
| required plugin/parser omitted, wrong ID, wrong digest or broken load path | `INVALID`; use the existing cause-specific `PROFILE_MISMATCH` or `HARNESS_DEFECT` |
| capture cannot establish a required available evidence path | `INVALID / TELEMETRY_INCOMPLETE` |
| exact preparation is present and the runtime explicitly lacks both native support and an applicable plugin mechanism | `VALID / FAIL`; `RUNTIME_START` or `PARSER` by observed phase |
| exact preparation and readiness, but required L1 set incomplete or not all PASS | no `operational_binding_confirmed`; preserve each task's own validity/outcome and keep qualification evidence incomplete |
| direct registration evidence, or exact binding + readiness + complete green L1 set | parser evidence requirement satisfied by the corresponding path |

The concrete Pilot-1 model, baseline image and any named per-cell deviation remain W8 Column-Open decisions. AP-5 authors runtime-neutral task/result contracts that can represent built-in and plugin preparation; it does not repeat the W2 inventory or preselect the pilot.

### §3.6 The vertical pilot runner

The first productive path is deliberately small: resolve one concrete plan against the live catalog → construct a QUALIFICATION manifest → refuse missing/divergent bindings before start → execute the bound tasks → evaluate under their bound result schemas → append the raw and judged run evidence. Existing `RUN_RECORDED` truth is reused; no derived qualification-status stack is required before Pilot 1.

The runner is successful only when changing a real catalog binding changes or refuses execution. A hardcoded task list behind a plan-shaped facade does not count.

### §3.7 Runtime lifecycle — via the EC boundary, never direct

`BL-052A_Integration_Requirements.md` §5 remains binding: E³ never touches devices directly. Path: E³ runner → `RuntimeLifecycleAdapter` → S2 job API → device agent. No agent imports and no direct agent HTTP from E³.

The build phase proves the control path with an inert job. The immediately following W8 Pilot 1 performs the first real vLLM start and closes live enforcement for that path. Only the mechanics required to start once safely are prebuilt: correlation, repeat-safe job identity, timeout visibility and prevention of duplicate process creation. General scheduler features wait for evidence.

### §3.8 Visit model

Visit A is the development unit for Pilot 1. The plan names exactly one visit; every bound task names exactly one layer. Campaign cells remain unchanged and carry neither `visit` nor suite bindings.

The Layer→Visit-A mapping is authored only for the small pilot pack: L0 startup/readiness, complete essential L1 tool-contract cases, one compact common L2 quality pack and warm/steady L4 measurements. Visit B is neither authored nor authorized before the pilot rerun. It is opened only for a demonstrated survivor and only after Pilot 1 has shown which deeper tasks are useful.

### §3.9 What the pre-pilot build authorizes

Only the concrete Visit-A pilot entries, their evaluators/result schemas and the exact plan that binds them. The operator authorizes each development AP by participating in its acceptance; AP-8 is not a separate source of development authority. The first live start remains an explicit operator go/no-go because it changes device state.

### §3.10 KV-cache headroom in the pilot

Pilot 1 does not wait for a separate optimization campaign. It starts from the safe operator-reviewed profile and captures any runtime-reported KV capacity, token capacity, concurrency, context cap, KV dtype and memory reserve during the same authorized visit.

If the runtime does not expose enough information, Pilot 1 records the gap; a bounded calibration experiment is then designed from the observation. Deliberately driving unified memory into a device freeze remains forbidden. Any parameter change after Pilot 1 creates a new profile/subject version and is exercised by the same-combination rerun; calibration tasks never become L2 quality evidence.

### §3.11 Status and completeness — deferred

I10 remains binding: measured truth is append-only and any future status is derived, never mutable. Pilot 1 and its rerun need only the exact plan plus terminal raw and judged `RUN_RECORDED` evidence. No `qualification_status`, completeness view or new projection is built before the rerun proves an operational query that needs one.

### §3.12 Event-class decision — CLOSED 2026-08-01

S2b ruled that the enumerating `events.event_class` CHECK stays, authorized `writable_schema` **only** for exact expansion of that CHECK under the migration-006 procedure, and deferred the referential-class-registry question with an explicit trigger: **the first new event class after S2b.**

This stage introduces new persistent qualification and campaign semantics. **The trigger fires here.** Without a decision the executor would either repeat the schema exception, invent a registry design on the spot, or park qualification state outside the authoritative event model — each an unauthorized architecture decision.

It ran as its own breakout, 14 packages, closed 2026-08-01: `workspace/BL-052A_Concept_Ledger_Baseline_Collapse.md`.

**Outcome — the registry-versus-CHECK framing dissolved.** Migrations 001–008 were collapsed into one baseline, which removed `PRAGMA writable_schema` from the codebase entirely rather than only from future migrations. Admitted classes now live in a table with a foreign key proven to fire, seeded by a hand-written list held equal to `EVENT_SPECS` by a conformance check — independent declaration, not derivation (`Coding_Invariants.md` §1a). Class properties are declared once in `EVENT_SPECS`; everything else derives.

**What this stage inherits:** adding an event class is one spec declaration, one baseline seed row and one projection dispatch entry — and the projector now refuses at runtime if the dispatch entry is missing, so the silent-commit failure mode is gone.

Sequencing: the event-class mechanism is available, but the pilot path adds no new event class unless a real consumer proves it necessary.

## §4 Fences

- The build phase ends with the inert lifecycle control path; the immediately following **W8 Pilot 1 is a required real-run gate**, not a distant final acceptance.
- The safe operator-reviewed profile is frozen for Pilot 1; no separate headroom-search precondition exists. A parameter correction after the run creates a new plan/profile version and is tested by the same-combination rerun.
- Visit B, generalized completeness and derived qualification status remain deferred until the Pilot-1 rerun provides evidence.
- Harvest **authoring** stays manual (framework ruling 2026-07-31); automation stays out of BL-052. W2 remains the parser/runtime capability-preparation basis; no duplicate parser inventory, capability DB or automated research path is built here.
- `operational_binding_confirmed` is a qualification-level assertion over existing bound artifacts and L1 evidence, not a new persistent truth store and not a claim about an unobserved internal parser class.
- Rendering instrument and script projector stay EC-owned; runtime lifecycle stays EC/S2-owned. S3-A consumes through adapters, never imports across the boundary.
- No changes to the sealed S2b command spine except additive command types.
- **Reclassification of the two records runs through `RECLASSIFICATION_AUTHORIZED` overlays** — the mechanism that exists and already carries a live `legacy:` example in the baseline. The original `RUN_RECORDED` events stay; only their effective reading changes. Full event replacement (`supersedes_event_ref`) is not the mechanism here and has no productive writer.

## §5 Work packages

Numbering follows execution order, so a handoff and a commit range mean the same thing.

**Phase 0 — pre-cleanup (added 2026-08-01).** `projector.py` carries three responsibilities in one module. A read-only audit measured comment bloat at 4.6 % and found the row builders irreducible — each carries a distinct per-class rule — so the size is structural, not narrative. Every later phase writes into this file and each one adds callers, so the cost of moving it rises with every package that lands first. Behaviour-preserving throughout: no semantics change in Phase 0.

| AP | Content | Depends on |
|---|---|---|
| AP-0A | **Text only, no structure.** Comment and docstring corrections in both files: `events.py:244-247` project history, `:286-289` retirement post-mortem, `:90-91` self-restatement, `:586` stale AP reference · `projector.py:484-485` and `:554-555` restating the code, `:569-572` the stale rule count (says two, the body has three loops), `:646-647` which cites migration 004 — a migration the collapse slice removed. Module docstrings compressed to ~11 and ~12, value-preserving | — |
| AP-0B | **Safe removals and deduplication.** Dead symbols `VALUE_KINDS` / `NUMERIC_VALUE_KINDS` (`events.py:225-234`, zero consumers repo-wide) · the twice-verbatim field-lifting comprehension (`projector.py:515-519`, `:556-561`) · the shared loop preamble of `_observation_rows` and `_source_artifact_rows` (`:372-378`, `:400-406`) · the fivefold event column list (`:847-857`, `:873-883`, `:892-904`, `:966-977`, `events.py:888-897`) · the duplicated payload openers (`events.py:621-626`, `:775-780`) | AP-0A |
| AP-0C | Rebuild, replay and parity to `ledger/projection_rebuild.py`. **No facade** — the dependency runs rebuild → projector, so a re-export would close a cycle. External surface is `integrity.py:97` and `:210` plus six test files; `TableDifference` and `RebuildReport` never cross the boundary. The projector test file moves or splits, with its gate mapping in the same commit | AP-0B |
| AP-0D | **Closing package for AP-0C**, confined to the two files that move touched: `DIFFERENCE_SAMPLE` to its one consumer, and a comment at the import site recording the lost monkeypatch seam | AP-0C |
| AP-0E | **Shared file-digest helper.** `_file_digest` exists byte-identically twice — `campaign/window.py:387` and in `ledger/projection_rebuild.py`, six lines each, sha256 over 1 MiB chunks. One public home both may call | AP-0D |

Line references in this Phase-0 table are as of the 2026-08-01 audit baseline. Each package shifts them for the next, so every work order re-reads its anchors against live HEAD; the table names the findings, not their current coordinates.

**Phase 0 CLOSED 2026-08-01**, five packages, every one behaviour-preserving. Measured: `projector.py` 1144 → 932 with one responsibility, `events.py` 921 → 887, and two modules carved out — `projection_rebuild.py` at 230, `digests.py` at 45. Fourteen duplicated digest lines became one definition. The audit that opened the phase earned its keep by falsifying the obvious diagnosis: comment bloat was 4.6 % of the projector, so a cleanup-only approach would have failed and the size was structural. The test baseline moved once, by +3, and only because AP-0C added a test file — `gates.py` generates three parameterized checks per file.

**Convention finding, handed on.** The fine-grained `Calls` form (`E3.Llmac.Ledger.Projector`) is not a house convention; it entered the tree in AP-0C. Six `ledger/` modules declare intra-package siblings coarsely as `Gepetto.E3.LLMAC.Ledger`, two omit them entirely, none use the per-module form. AP-0E set `projection_rebuild.py` to the house form, which closed its undeclared `events` dependency as a side effect. **The two modules that omit intra-`ledger/` declarations are a header gap outside this slice** and belong to a header sweep, not to S3-A.

**AP-0D deferred 2026-08-01 — a coupling found before the order was written.** All twelve validators fail only through `_fail` (`projector.py:94`), which raises `ProjectorError` (`:69`). A separate `fieldcheck` module would have to import that class back from `projector`, closing exactly the cycle AP-0C exists to avoid. Three ways out: a shared `ledger/errors.py`, which layers cleanly but has no precedent — every module in `ledger/` owns its own error type today · moving the error classes into `fieldcheck`, which has no cycle and preserves the three external catch sites (`cli.py:625`, `:694`, `runner.py:554`, all module-attribute access) but houses the error under a name that does not describe it · or not moving the validators. The error's own docstring — a projection could not be derived, written or verified — says their failure semantics belong to the projector even where their type logic is generic, which under the one-responsibility criterion argues for the third.

**The validator extraction is closed as NO (2026-08-01).** Measured after AP-0C: `projector.py` = 935, `projection_rebuild.py` = 233, `events.py` = 887. The projector is under the threshold with one responsibility, the coupling above says the validators are its field-checking layer rather than a responsibility of their own, and the roughly 85 lines a move would recover are lines Phase 4 takes back either way. No benefit, real cost, so no move. The minimal cut recommended in review was the right one and the second cut was over-argued here.

**AP-0E — why it is its own package and not a fold-in.** The two `_file_digest` copies are never compared against each other, so divergence produces no false match today; that was the reason to leave them and it does not hold. Digests are identity in this system, and S3-A adds evidence bundles, cell seals and obligation digests — the next person looking for the file-digest function finds two answers to the one question the campaign rests on. The duplication predates Phase 0: AP-0C only moved one copy and made it visible. It gets its own package because its blast radius differs from AP-0D's — a shared home and an edit in `campaign/`, against two files already touched.

**Correction 2026-08-01, IST over concept.** An earlier version of this entry said the fix must not create a `campaign → ledger` dependency. That direction already exists and is sanctioned: `campaign/window.py` imports `ledger.events` and `ledger.writer`, and its V1.4 header declares `E3.Llmac.Ledger` under `Calls`. The constraint is privacy, not direction — Invariant 1 forbids consuming another module's *internal* name, so the helper needs a public name in a module both may already call. The declared `Calls` directions in the V1.4 headers are the authority on which module that is.

**Two loose ends AP-0C created, both small, both real.** `DIFFERENCE_SAMPLE` stayed in `projector.py` but now has exactly one consumer, in `projection_rebuild.py` — the same wrong-home condition that forced the `EVENT_COLUMNS` rename, caught one move too late. And `replay_into` now holds imported function objects where it previously resolved four names as module globals, so `monkeypatch.setattr(projector, …)` no longer reaches it for `require_projection_version`, `insert_stored_event`, `project_event` and `insert_projections`. All nine live monkeypatch sites were audited and none depends on the changed mechanism, so nothing is broken today — but a future test author will reasonably assume the seam still works and it will fail silently. That belongs in a comment at the import site, not in a document.

Explicitly out of Phase 0, each for its own reason: the `_sealed_record_rows` / `_command_rows` forwarder duplication is coupled to a fail-closed guard test that monkeypatches the seam (`test_ledger_projection_modes.py:324`) and may only move together with it · `_opt_str` is unified only after its own behaviour proof, since its divergent null handling may be deliberate · the `producer` axis stays, because `events.py:280-281` declares it recorded-but-never-acted-on by design and retiring it is a schema decision on both sides · `SPEC_BY_CLASS` looks dead to any grep but its `_index_specs()` call is the import-time duplicate-class guard, so the line is not touched. The trailing `# type: ignore` and `# noqa` pragmas are tool directives, not comments; a sweep that treats them as prose changes type-check behaviour.

**Settled 2026-08-01 by the AP-0A count.** `EVENT_SPECS` holds fifteen entries (5 BASE, 8 CAMPAIGN_RECORD, 2 CAMPAIGN_COMMAND) and the baseline seed at `001_llmac_ledger_baseline.sql:68-82` admits the same fifteen. The two producerless classes were retired outright, not reserved — nothing declares them on either side. `CLASSES_WITHOUT_PRODUCER` is therefore empty by construction, not by defect, which is what `events.py:280-281` describes. The axis needs no further decision.

Also out of Phase 0: per-function docstring compression at roughly thirteen further sites (`ProjectorError`, `ProjectorDefect`, `project_event`, `rebuild`, `__post_init__` and others), worth about −29 lines. The criterion is one responsibility per module, not a line count, and AP-0C does the structural work. This rides along only if a later AP touches those functions for its own reasons.

Success is not a target line count. Pressing a file just under the refactor threshold is rule optimisation; the criterion is one responsibility per module, no new cycles, and identical projection and rebuild results. **`events.py` is not split:** 921 lines under the threshold, one coherent responsibility — definition, identity, registry and validation of a ledger event. No generic row-builder framework: the eight builders share a two-line preamble and nothing else, each carrying a per-class rule that genuinely differs.

**Phase 1 — prerequisites (independent, any order).**

| AP | Content | Depends on |
|---|---|---|
| AP-2 | **Ingest loss repair, payload-only.** All five manifest fields carried into the `RUN_RECORDED` payload and admitted by `_RUN_KEYS`; none projected. `NON_PROJECTED_RUN_FIELDS` declares the non-projection machine-readably | — |
| AP-2b | **Free the tests from their artifacts.** The identity tests pin sixteen golden hashes held only by the PRP snapshots. Classify each: a live property, or a completed one-off migration. Replace the latter with checks that build their own descriptor and prove the property by perturbation — change one axis, the hash must move. Establish whether any stored value is genuinely still required | AP-2 |
| AP-2c | **One stability pin, then dissolve the intermediate stores.** Build the composition-stability pin first (see below), then delete the PRP snapshots, the ProArt device-capture tree and `workspace/transfer/`; carry the relocation manifest forward; correct paths and process documentation. Two stragglers ride along: the sixteen goldens are pinned **twice**, byte-identical, as `POST_MOVE_SUBJECT_IDS` and `COMMITTED_SUBJECT_IDS` in two files · and `test_prp_snapshots.py:342 test_stored_startup_profile_hash_is_reproducible` reproduces nothing — its body is a 64-hex regex while its name and comment promise a reproduction | AP-2b |
| AP-3 | **DEFERRED to after the pilot run (2026-08-02).** `LaunchMechanismObligationProfile` + per-cell obligation set + cell-seal consumer, cut into AP-3a (contract) and AP-3b (admission consumer); contract agreed in `workspace/BL-052A-S3a_AP3_Launch_Obligation_Contract.md`. The obligation list must be derived from documented knowledge, and that knowledge does not exist yet: **two** obligation-grade statements in the verbatim archive, four in the summaries, the two sets disjoint, and two of the four source classes absent entirely. A gate checking two obligations while twenty parameters stay unwatched looks like coverage and is none. Nothing depends on AP-3 — it is a leaf. The first real run answers what research cannot: which parameters have effect and which paper claims hold | pilot run |

**AP-2b / AP-2c — why the cleanup exists (operator ruling 2026-08-02).** Three intermediate stores hold the same knowledge in different forms: `workspace/transfer/toplist-doc-scan.md`, the device capture under `.evidence/harvest/`, and sixteen PRP snapshots. Each was a stage between device and ledger. Because the condensation into records never ran, each became load-bearing by accident — first evidence, then a blocker. Drift followed: the vendor playbooks sat on two machines in different states for three and a half months unnoticed.

The ruling is **one source per device**. Raw material lives where it is produced; E³ holds condensed results; defaults pass to EC by operator decision. A second copy is not redundancy, it is a second truth that can diverge.

What the identity tests actually assert made the cleanup cheaper than expected. `test_artifact_identity_axis.py` carries two tables of sixteen hashes — the values the catalog held "while the axis was the bare model_revision", and the values after. Its own comment: *"This gate is reversed: every one of these MUST now be dead."* That is a **migration proof with an expired duty**, not a standing guard. It compels sixteen artefacts to survive so that sixteen numbers remain quotable, and fourteen of those snapshots have no reproducer at all (W5 AP-F finding 6, accepted residual). The property worth keeping — that the identity axis carries all seven components and that changing one moves the hash — needs no stored artefact: build a descriptor, perturb one axis, assert the movement. The same perturbation discipline AP-0B applied to the column conformance check.

**Accepted loss.** Three of the five captured images no longer exist on the device — `rc22`, `sglang-26.06` and `26.05`. For those the capture is the last copy of their documentation, and deleting it is final. Under the standing rule — images that do not become defaults are retired — this is the intended outcome: `rc22` is superseded by `rc23`, SGLang opens at `26.07`.

**Four rules so this does not recur.** A capture carries an expiry condition, not an address: it lives until its statements stand in E³, then it goes · a record binds by digest, never by path — the estate already prefers this, 169 identity-based references against 50 literal · an image is not deleted while its statements exist only in a capture · golden values are test results, renewed with the estate, not relics that may never be touched.

**The extra run is NOT needed — settled by AP-2b, 2026-08-02.** The classification found 50 expired assertions across two closed transitions, 67 live properties replaceable from generated input, and exactly **one** property that genuinely requires a literal expected value. `tests/e3/test_subject_id_axis_perturbation.py` now proves all seven identity axes plus both members of the composite parser/backend axis, with seven context fields proved *not* to identify, determinism, and a coverage guard that fails when an axis is added without a perturbation — nine deliberate breaks, nine red.

The remaining property is **hash-composition stability**, and it is the one perturbation cannot reach: perturbation compares hashes to each other, so a uniform shift — a digest swap, a canonical-encoding change, an axis reorder — passes every perturbation test while breaking every stored subject id in the ledger. Only a literal expected value catches it. The input is generated; the expected value is a **self-pin from the current implementation**, and it therefore proves stability, not correctness — that distinction must stay written down, or a later reader will take it for a correctness check. One pin suffices where thirty-two goldens stood, and it needs no snapshot.

**Ordering inside AP-2c is load-bearing: the pin is built before anything is deleted.** Otherwise a window opens in which neither the old tables nor the new pin would catch a uniform shift — precisely the failure class this cleanup exists to close.

**AP-1 is CANCELLED (2026-08-01), its number not reused.** A fresh probe falsified both premises. `ENTRY_KIND_RESULT_SCHEMA` needed no activation: the catalog path is kind-agnostic — nothing branches on `entry_kind` anywhere — and a test already authors and resolves one. What is missing is the **relational binding** of plan, task, evaluator and result schema. The recut assigns that to AP-4 through AP-6.

`qualification_content` was never a declared field either — it is one of five hand-written keys inside `body` in two demo fixtures, and the catalog checks shape without interpreting content. It is **not** introduced, because membership is not an intrinsic property of an entry: an entry is qualification content of a plan exactly when that authorized plan binds it by role, version and digest. A stored flag could contradict the binding in both directions, and storing it would repeat §3.11's error one level down, where I10 already holds that effective state is derived and never stored. The generic catalog stays kind-agnostic; qualification-specific body validation belongs to the contract modules AP-4 and AP-6 build, not to `ledger/catalog.py`.

**AP-2 is payload-only (decided 2026-08-01 after Triangle).** The event is the truth and `runs` is a derived view: `replay_into` rebuilds every projection from the spine, and `require_projection_version` already states that a version change is a migration plus a full rebuild. No column therefore has to exist before its consumer. The recut gives `task_reference` and `judged_results` their first productive meaning in the AP-6 vertical runner; no projection column is added unless Pilot 1 proves a query need.

The non-projection is declared, never silent — the collapse slice closed that failure mode for events and it must not reopen one level down. `NON_PROJECTED_RUN_FIELDS` names the five, and a conformance check holds `_RUN_KEYS` equal to the union of the keys `_run_row` actually emits and that set. Three independently written things, so the check asserts something; proven by perturbation per the independent-declaration discipline in `Coding_Invariants.md` §1a.

AP-2 invents no semantics. `validate_layer` is reused, `task_reference` and `judged_results` are checked as mappings and nothing more, `layer` keeps its existing admissible type with no new vocabulary, and the PRP `qualification_id` rule is preserved rather than extended. Tightening happens at each field's own contract. Probe findings that bound the package: `CLASS_RUN_RECORDED` is appended from exactly one site (`bundles.py:349`), and `events.py` constrains permitted **blocks**, not the fields inside them — so the field set lives solely in `_RUN_KEYS` and `events.py` is not touched.

**Delivered 2026-08-01, with two rulings the implementation forced.** `RUN_RECORDED` is a BASE class, so `reject_nulls` runs over the whole payload and an explicit `null` makes the event unappendable. "Null stays null" is therefore implemented as **omit**, which is lossless under `.get()` because every one of the five is an H2-mandatory manifest key and the null/absent mapping is total. `judged_results: {}` is carried rather than omitted — an empty mapping is a value, and dropping it would be the reinterpretation the invariant forbids.

**Open question handed to AP-4.** `layer` turned out to have no validator, no consumer and a single producer that writes `None`; it is carried untouched because imposing a type would have been new vocabulary. But `QualificationPlanV1` names *layer, partition, pack*, so AP-4 must settle what `layer` means beside `qualification_layer` — two manifest fields, one validated by `run_kind` and one not, both empty today.

**Phase 2 — Iteration 0: build the smallest vertical pilot.** These are implementation slices, not design gates. If one Work Order exceeds 5 KiB, it splits without changing the outcome.

| AP | Content | Depends on |
|---|---|---|
| AP-4 | **CLOSED 2026-08-02.** Minimal `QualificationPlanV1`: schema version, plan version, `assessment_contract_version`, one visit, task/evaluator/result-schema `binding_ref`s, canonical `layer`, partition, capability pack and sampling regime. Consumer-pending at `S3A_AP5D`; 84 mapped E3 test files after delivery | — |
| AP-4x | **Parser-evidence contract correction.** Author and authorize `assessment-contract@v2`: preserve v1, amend only C5/H2 and the evidence vocabulary required by §3.5a; prove direct-registration and operational-binding paths, validity/outcome separation, and native/plugin preparation refusals. No catalog content or runtime start | AP-4 |
| AP-5a | Real L0 + essential complete L1 pilot tasks, evaluators and result schemas; authored as live catalog entries against `assessment-contract@v2`, including the positive/negative set required for `operational_binding_confirmed` | AP-4x |
| AP-5b | Compact common L2 quality pack: instruction following, grounded reasoning over supplied material, structured output and multi-step consistency; live entries | AP-5a |
| AP-5c | Warm/steady L4 instrumentation with explicit measurement-device identity and mismatch refusal; live entries | AP-5b |
| AP-5d | Produce the concrete Visit-A plan over the exact live bindings and prove missing/divergent/unauthorized resolution against the live catalog | AP-5c |
| AP-6a | QUALIFICATION manifest + run identity + pre-start plan/binding refusal | AP-5d |
| AP-6b | Catalog-bound task execution, evaluator dispatch, result-schema validation and append of raw + judged `RUN_RECORDED` evidence | AP-6a |
| AP-7 | `RuntimeLifecycleAdapter` + minimal S2 job binding; inert control-path run; explicit T3 because E³↔EC/S2 changes | AP-6b |

**Phase 3 — W8 vLLM pilot loop.**

| AP | Content | Depends on |
|---|---|---|
| AP-8 | Operator go/no-go, then the first real vLLM/model Pilot-1 run on Spark. Execute the whole small Visit-A plan in one startup where possible. Record model, runtime, profile, device, task, evaluator, result and harness telemetry | AP-7 |
| AP-9 | Inspect Pilot 1. Classify every material finding as model, runtime, launch configuration, harness, evaluator, instrumentation or architecture. No speculative correction | AP-8 |
| AP-10x | One bounded correction AP per confirmed defect family. Correct code and/or assessment content; raise plan/entry version where semantics changed | AP-9 |
| AP-11 | Rerun the same model/runtime/profile intent with corrected versions; compare task-by-task and prove whether each correction worked | AP-10x |
| AP-12 | Operator expansion decision: extend Visit A, add the next model, open Visit B for a survivor, or revise architecture. No automatic progression | AP-11 |

**Deferred until the rerun supplies evidence:** the obligation profile AP-3, generalized completeness, derived qualification status/projections, Visit B, portfolio-saturation commands and historical-record reclassification. They are not cancelled; they no longer block the first operational learning loop.

**BL-119 pause ruling amended 2026-08-02.** The pause no longer occurs merely before the first live start. BL-052 reaches Pilot 1, applies confirmed instrument corrections and completes the same-combination rerun first. Only then is there a stable evidence seam for deciding whether BL-119 should interrupt the campaign. `master.md` and the BL-119 concept must carry the same amended seam.

**Work orders are self-contained.** The PM chat already holds the concepts; if the executor reads them too, the same context is paid for twice against a shared token budget. The executor receives a cut order carrying exactly the slice its AP needs: affected IST rows with file and line, design instruction, fences, acceptance criteria. **No order instructs anyone to read a document.** Hard 5 KiB cap; if a self-contained order will not fit, the AP splits — pointers are not the fallback.

## §6 Decisions of record

### §6.1 Superseded pre-pilot decisions

The cost-blind full-matrix budget exercise, complete two-visit preauthorization and fixed AP-9–AP-19 architecture were valid attempts to protect comparability, but they produced too much theory before a single qualification run. Operator ruling 2026-08-02 supersedes them for the pilot path.

### §6.2 Parser evidence — CLOSED 2026-08-03

W2 remains manual capability/preparation guidance, not runtime evidence. BL-052 builds no replacement knowledge store. The parser truth split and two admissible evidence paths are §3.5a. Because the change alters measurement semantics, historical `assessment-contract@v1` stays frozen and AP-4x creates `assessment-contract@v2`; no silent in-place reinterpretation is permitted. Pilot subject/image selection remains at W8 Column Open.

### §6.3 Open after the rerun

- Which Pilot-1 structures generalize beyond one vLLM/model combination.
- Required trial counts and statistical confidence for final qualification claims.
- Visit B content and whether it remains a distinct stage.
- Whether generalized completeness/status projections provide operational value.
- Whether AP-3's obligation profile is supported by real launch evidence.

## §7 Testing

AP end: full suite once under xdist. Iteration: affected estate plus mapped gates. Slice close: five LLMAC gates grouped. Global elevated T3 at WP merge/tag or on a concrete T3 trigger. **AP-7 is the named T3 trigger** because it changes the E³↔EC/S2 contract.

Undeclared test files are a hard error at STAGE_CLOSE; every AP adding test files declares them in the same commit.

Real-run duty is outcome-specific: AP-5d resolves against the live ledger; AP-7 executes the inert lifecycle path; AP-8 is the first real model run; AP-11 repeats the same combination after corrections. A green unit suite never substitutes for AP-8 or AP-11.

## §8 Handoff

Current state: Phase 0 and Phase 1 are closed. AP-3 is deferred. AP-4 is CLOSED: the pure Visit-A `QualificationPlanV1` contract binds ordered task/evaluator/result-schema references and remains consumer-pending until AP-5d resolves a concrete plan against the live catalog. The AP-5x probes are consumed as deltas against W2; no further generic parser/image census is authorized.

Next: AP-4x authors and authorizes the bounded `assessment-contract@v2` parser-evidence correction in §3.5a. AP-5a then authors the real L0 and essential L1 pilot content as live catalog entries, reusing the existing D21 function-calling core instead of creating a parallel evaluator. AP-5b adds the compact common L2 pack, AP-5c adds device-bound L4 instrumentation, and AP-5d binds the concrete plan. AP-6a/b then make that exact catalog content executable.

Claude Code appends full reports to the gitignored `workspace/Info_Transfer.md`; terminal output is limited to ruling, report heading, files changed and test totals. Work Orders are self-contained, ≤5 KiB, name the target instance on line 1 and explicitly permit only that reporting write. Commits remain operator-only, single line, `--no-verify`, ≤72 chars.
