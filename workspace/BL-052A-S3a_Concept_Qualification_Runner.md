# BL-052A-S3-A — Concept: Qualification Runner

**Version:** v1.0 FINAL — operator-approved 2026-07-31 after 2 Triangle rounds (ChatGPT · Gemini · DeepSeek) · **Branch:** `feature/bl-052-campaign`
**Status:** APPROVED. Corrections during implementation fold in place with dated markers.
**Predecessor:** S2b CLOSED (`bl-052a-s2b-done`); G4 closed for computation, start ENFORCEMENT stays `DUE_W8`.
**Normative frame:** `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` v1.5 — I3, I4, I12/§3b.5, I13/§3b.6, §3b.1 · `workspace/BL-052A_Integration_Requirements.md` §5 · frozen measurement contract `assessment-contract@v1` = `Gepetto/E3/llmac/MEASUREMENT_LOGIC.md`.
**IST source:** read-only probe, Windows-CC, 2026-07-31.

---

## §1 What this stage is

S3-A **authors and authorizes the qualification suite, then builds the runner that executes it.** Both halves are load-bearing: a runner without an authorized suite has nothing it may run.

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

## §2 IST (2026-07-31, read-only probe)

**Anchors:** branch clean · five gates in `tests/e3/gates.py` · two demo-scoped catalog specs.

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

## §3 Design

### §3.1 The freeze surface

Frozen: **task identity** (task_id@version, partition, origin class) · **evaluation rules** per task · **result shape** · the **L1 gate-rule matrix** (D-L1 delegates it here: "full matrix authored in BL-052A under this rule") · the **suite/plan specification** binding all of it. Mobile: budgets within contract bounds, ordering, per-cell parameters, image deviations.

Rationale: freezing the measuring instrument is what makes cell 1 and cell 20 comparable. Freezing beyond that is pre-design without evidence — no qualification cell has ever run.

### §3.2 The change path

ML A5: `qualification_id = subject_id + qualification_plan_version + assessment_contract_version`. A suite change raises the **plan version**; prior evidence stays valid under its own version rather than being invalidated. **The plan version does not exist in the codebase** — building it is what makes the frame honest rather than decorative. Precedent: the evidence store enforces "never overwrite" and never built the correction path, which is why two provably wrong records are stuck today.

### §3.3 Three budgets, never one word

| Budget | Unit | Rule |
|---|---|---|
| **Visit / startup** | one authorized model startup | One per cell per visit. Every task authorized for that visit executes before shutdown (I12). A test-mandated restart stays inside the same visit |
| **Measurement trial** | `run_spec` / `run_event` per task | Governed by the frozen contract. **No additional startup while the visit is live** — trials are cheap, startups are not |
| **Hypothesis** | one falsifiable configuration hypothesis | Max three per cell (I12). Each records observed failure, failure class, hypothesis, one load-bearing change, expected counter-observation, remaining budget |

The expensive axis is the startup, not the trial. Three L4 measurements inside one warm visit cost seconds; repeated *visits* are what I12 forbids.

**Criticality is never a cost lever — binding rule.** Complete L1 contains cases the gate-rule matrix will classify, and the contract sets critical contract cases at ≥3 valid runs, L4 at 3 measured runs. Those land inside Visit A. The tempting move is to write the matrix so that few cases come out critical, and thereby buy a smaller budget. **That is forbidden.** Criticality follows from contract relevance, severity and failure consequence. If the desired trial count decides what counts as critical, the measurement no longer measures the system; it measures our willingness to pay, and reports the answer as a property of the model.

Order is fixed: **author the D-L1 matrix cost-blind → compute the resulting trial budget → only then judge it.** If the result is unacceptable, the only legitimate route is an explicit move to `assessment-contract@v2` (ML J2: "Contract change ⇒ v2; results never mixed"). Not a v1.2 agenda item, not a classification choice.

*Stated this heavily because two of three independent reviewers recommended the forbidden shortcut unprompted. When the wrong path is the obvious one, a footnote will not hold.*

**Two aborts, never one name:**

- **Abort on weakness** — about the candidate, rule-driven (I12: an unequivocal unsupported/runtime defect may close the cell early). Eligible input to W10.
- **Abort on saturation** — about *us*: enough suitable candidates are already qualified. **Not** a qualification status and **not** a run abort, because the affected runs never started. Modelled as a campaign command — `CLOSE_COLUMN_EARLY` / `SKIP_REMAINING_CELLS`, reason `PORTFOLIO_SATURATION`, `authority_ref`, structured references to the already-sufficient subjects, rationale. **Affected cells stay `UNASSESSED` and receive no qualification.** W10 reads the campaign decision, never a status value.

### §3.4 Failure attribution — the gradation ladder

Between "works" and "does not start" lies a field of parser failures: from wrong launch parameters, from genuine defects, from missing runtime support. Telling these apart is a primary output.

The framework carries the split (§3b.5, retry accounting): **harness, wrapper, capture, attach, descriptor, identity, `MANIFEST_MISMATCH` and `PROFILE_MISMATCH` defects consume no hypothesis budget and block the cell until corrected.** Only model/runtime configuration hypotheses consume budget.

| Observation | Reading | Cost |
|---|---|---|
| Our setup was wrong (served name, descriptor, wrapper) | `run_validity=INVALID`, `invalid_reason` per C2 | No hypothesis consumed; cell blocked until fixed |
| Plausibly a launch-parameter choice | Hypothesis: one load-bearing change, retry | One of three |
| Runtime version does not support it | `VALID`, `failure_class` per C4 | Cell closes, filled not failed |

**Default is fail-closed against us:** a failed start counts as our defect until the launch-parameter set is demonstrably complete (§3.5). Operator experience and both mis-classified records agree — most early failures trace to incomplete preparation, not to the model. Without this default the campaign measures our research and reports it as a model property.

### §3.5 Launch-parameter obligation set

A hand-authored obligation list is circular: it confirms that what the author thought of is documented, never that something necessary is missing.

**Correction 2026-08-01.** This paragraph previously cited the served-name failure as the instance of that circularity. It is not one. `served_model_name` sits in `FORBIDDEN_TECHNICAL_CONFIG_FIELDS` (`profile_v1.py:113-133`) precisely because EC cannot derive it deterministically and it may never enter the startup hash — so it never travels through `technical_config`, and no obligation check over that map could have caught it.

**The real instance, proven 2026-08-01.** `targets.py:254` registers 33 targets; three resolve to first-class fields where a closed-field check enforces presence, and nineteen live as keys in the free parameters map where **each can be absent while every existing check passes**. Worked case `vllm.gpu_memory_utilization`: present, four checks fire — registry membership, family namespace, the FRACTION value contract and the tiered UMA/KV gate. Absent, `validate_memory_controls:915-917` does `parameters.get(key)` and continues when the result is not a mapping, so the only rule that reasons about the parameter skips it by construction. `_validate_parameters({}, "vllm")` returns `{}`: a profile may set zero runtime parameters and seal.

And the gap is sharper than "a parameter can be missing", though not in the way a first reading suggests. A deliberately chosen runtime default **is** expressible: the parameter is present with `mode: RUNTIME_DEFAULT` and carries no value (`profile_v1.py:141`, `:470`). But at render time that declaration and an absent parameter produce **the same silence** — `render/e3_adapter.py:85` says so outright — and nothing requires the parameter to appear at all. So the record need never state which of the two occurred, and a launch that simply forgot a parameter is indistinguishable from one that deliberately took the runtime's value.

**Correction 2026-08-01 (second).** An earlier version of this paragraph claimed an omission cannot be documented. That was wrong — `mode: RUNTIME_DEFAULT` documents exactly that, and the obligation set must therefore not duplicate it. What is missing is the requirement that the parameter be present at all.

**Three directions, only one of which exists.** `validate_decision_map` (`profile_v1.py:769`) iterates `for path in sorted(block)` over the decision map, and its own docstring reads "Every key names a real config leaf". It therefore proves *decision → config path*. It does **not** prove *config value → decision*: a set parameter with no decision passes. Both that direction and *obligation → resolution* are missing, so the gate is two passes, not one.

The escape is to treat the obligation set as **derived, not authored.** It is validated against a versioned `LaunchMechanismObligationProfile` keyed on runtime family + image digest + execution mode + parser/backend class, carrying: mandatory fields declared by the runtime adapter · obligations derived from the four source axes — model card, vendor playbook, container documentation, known-issue sweep — each marked `FOUND / ABSENT_VERIFIED / NOT_APPLICABLE` · explicit conflicts between sources · rule version and digest.

The per-cell set then records, for every obligation the profile raises: chosen value · provenance · status `CONFIRMED / NOT_APPLICABLE / UNRESOLVED` · source and version binding · digest over the whole set. **Cell seal passes only when every obligation of the authorized rule version is closed, with no `UNRESOLVED`, no unhandled source conflict and no missing source axis.**

**The system cannot prove absolute completeness.** No mechanism knows that a runtime silently requires a flag nobody has written down. What it proves is completeness against a **named, versioned knowledge base** — and when that base is later found lacking, the rule version rises and the gap appears as a version delta rather than as a mysterious failed cell. Claiming more would be the self-deception §3.4 exists to prevent.

Forum findings are admissible as pointers under the standing rule (W2 matrix §5, 2026-07-31): external sources generate pointers, never evidence. A pointer closes through local reproduction or an authoritative technical source. Per I13 the productive cell-seal consumer lands in the same AP **or the immediately following one** — the framework admits both, and a same-AP-only reading of this line was wrong.

### §3.6 The runner

Plan → bind → execute → evaluate → persist. Plan constructs a QUALIFICATION manifest carrying its layer, replacing the PRP-only adapter · bind ties run-spec to catalog entry, task and evaluator including versions and digests, refusing before runtime start (§3b.1 item 3) · execute runs the catalog-defined task, not a hardcoded probe plan · evaluate selects from a registry, with `d21` as first registered evaluator under a result contract · persist writes validated results, and ingest carries all five currently dropped fields.

### §3.7 The starter — via the EC boundary, never direct

`BL-052A_Integration_Requirements.md` §5 is explicit: **"E³ never touches devices directly"**; runtime lifecycle is `RuntimeLifecycleAdapter` — GATE requests, **S2 executes**, S2's API must offer non-blocking start/job semantics — and the S1 `ManualPrpLifecyclePort` exception "is closed and may be replayed but never used for new starts". No such adapter exists in the tree today.

Path: E³ runner → `RuntimeLifecycleAdapter` → non-blocking S2 job API → device agent. No agent imports, no agent HTTP from E³. At start time the current catalog, descriptor and admission conditions are re-validated.

**σ-Pivot tension, and the honest label.** The starter cannot execute a model before W8. Counterweight: the manual start is the demonstrated source of both mis-classified records at a handful of pre-runs, and the campaign multiplies that exposure. An inert job proves the control plane and nothing about starting a model, so the obligations are tracked separately:

| Obligation | Closes | Where |
|---|---|---|
| `RuntimeLifecycleAdapter` consumer path | inert job through the productive adapter, real ledger and admission evidence | **S3-A** |
| Live start enforcement | first authorized real model start | **`DUE_W8`** — unchanged |

S3-A therefore never claims campaign readiness for the start path. AP-18 additionally fixes: correlation-ID propagation · job-ID idempotency on repeat · no duplicate process creation after a timeout · S2 as sole lifecycle orchestrator. Being an E³↔EC/S2 contract change, AP-18 carries an explicit T3 gate.

### §3.8 Visit model

The frozen measurement contract is silent on visits because sequencing is not its business. In the framework the visits are binding:

- **I4** (amended 2026-07-20): "every cell receives **Visit A** (L0 + complete L1 + one compact common L2 Core Pack + all warm/steady-state L4 measurements available in that visit); only survivors receive **Visit B**".
- **§3b.5** carries the visit-depth table, "frozen before the first qualification start", plus: a survivor's second visit is permitted only because it executes *different* tasks, never to make earlier evidence count again.

Retiring visits would silently change I4, I12, the W8 sequence, S3-B, and the Genesis/W10 admission threshold — a framework change with its own decision, not a paragraph in a stage concept. It is also unnecessary: **Visit A is the lean pass the operator ruling describes** (§1.2), and the heavy repetition sits in Visit B, which only survivors receive.

**S3-B retains content:** implementation of the survivor-only entries. Their **authorization** happens here.

### §3.9 What S3-A authorizes

Visit A **and** Visit B catalog entries and result schemas — authorization for both, implementation for Visit A only (§3b.1 item 5). Deferring Visit-B *authorization* would mean deciding what to measure after seeing who survived, which is the one thing the freeze exists to prevent.

### §3.10 KV-cache headroom — calibration, completed BEFORE the visit

B3 is plain: during the qualification cycle the runtime profile, system prompt, tool schema, task versions and sampling params are immutable, and **any change ⇒ new profile/campaign ID + restart of affected layers**. A search that varies context cap or memory fraction changes the startup profile hash, which makes it a different subject — not a trial of the same one.

Sequence: **calibration runs first and finishes → a final profile/subject snapshot is frozen → only then does Visit A begin.** A parameter change requiring a restart produces a new profile/subject candidate; it is never a trial inside a running qualification.

**"Raise until the device refuses" is not a method here.** On unified memory the refusal is a whole-node freeze requiring a physical power cycle; provoking it as a search bound is not acceptable. Instead: first check whether the runtime already reports KV capacity, token capacity and max concurrency at init — if it does, one start may answer the question outright. Only otherwise a **bounded** search with a defined safety reserve.

The result must be precise enough to use: not an abstract "KV ceiling" but **safe KV token capacity under a stated concurrency, KV dtype, context cap and memory reserve.** That value is recorded in the frozen profile — it defines the conditions under which the visit runs — and never enters an L2 quality comparison (I3).

### §3.11 Qualification status is derived, never stored

Per I10 the ledger is append-only and **effective state is derived**; I2 sets the precedent explicitly for promotion state ("derived, never stored"). `qualification_status` follows: there is no current-status field to mutate.

Derivation: no record → `UNASSESSED` · started, incomplete → `IN_PROGRESS` · complete → `EVIDENCE_COMPLETE` · qualification-relevant drift → `STALE` (E6: never erased back to `UNASSESSED`) · authorized invalidation → `INVALIDATED`.

Consequence for ordering: the completeness view needs the authorized plan, its required campaign set, and the effective runs — so the **record contract comes first**, then the seal producer, then the projection, then `qualification_evidence_complete` as a view, and only then the derived status. Building the view first would invent a second truth ahead of the records it describes.

### §3.12 Event-class decision — CLOSED 2026-08-01

S2b ruled that the enumerating `events.event_class` CHECK stays, authorized `writable_schema` **only** for exact expansion of that CHECK under the migration-006 procedure, and deferred the referential-class-registry question with an explicit trigger: **the first new event class after S2b.**

This stage introduces new persistent qualification and campaign semantics. **The trigger fires here.** Without a decision the executor would either repeat the schema exception, invent a registry design on the spot, or park qualification state outside the authoritative event model — each an unauthorized architecture decision.

It ran as its own breakout, 14 packages, closed 2026-08-01: `workspace/BL-052A_Concept_Ledger_Baseline_Collapse.md`.

**Outcome — the registry-versus-CHECK framing dissolved.** Migrations 001–008 were collapsed into one baseline, which removed `PRAGMA writable_schema` from the codebase entirely rather than only from future migrations. Admitted classes now live in a table with a foreign key proven to fire, seeded by a hand-written list held equal to `EVENT_SPECS` by a conformance check — independent declaration, not derivation (`Coding_Invariants.md` §1a). Class properties are declared once in `EVENT_SPECS`; everything else derives.

**What this stage inherits:** adding an event class is one spec declaration, one baseline seed row and one projection dispatch entry — and the projector now refuses at runtime if the dispatch entry is missing, so the silent-commit failure mode is gone.

Sequencing: **AP-13 is unblocked.**

## §4 Fences

- No live model start as an acceptance criterion. The adapter control path closes in S3-A; **live start enforcement stays `DUE_W8`** as a separate obligation.
- Calibration completes and the profile is frozen **before** Visit A opens. No parameter change inside a running qualification.
- Visit B is authorized here, implemented in S3-B.
- Harvest **authoring** stays manual (framework ruling 2026-07-31); automation stays out of BL-052.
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

**AP-1 is CANCELLED (2026-08-01), its number not reused.** A fresh probe falsified both premises. `ENTRY_KIND_RESULT_SCHEMA` needed no activation: the catalog path is kind-agnostic — nothing branches on `entry_kind` anywhere — and a test already authors and resolves one. What is missing is not transport but the **relational binding**: a task or evaluator naming an authorized schema by version and digest, refused before start, validated at evaluation. Those duties belong to AP-4, AP-7, AP-10 and AP-11 and are named there.

`qualification_content` was never a declared field either — it is one of five hand-written keys inside `body` in two demo fixtures, and the catalog checks shape without interpreting content. It is **not** introduced, because membership is not an intrinsic property of an entry: an entry is qualification content of a plan exactly when that authorized plan binds it by role, version and digest. A stored flag could contradict the binding in both directions, and storing it would repeat §3.11's error one level down, where I10 already holds that effective state is derived and never stored. The generic catalog stays kind-agnostic; qualification-specific body validation belongs to the contract modules AP-4 and AP-6 build, not to `ledger/catalog.py`.

**AP-2 is payload-only (decided 2026-08-01 after Triangle).** The event is the truth and `runs` is a derived view: `replay_into` rebuilds every projection from the spine, and `require_projection_version` already states that a version change is a migration plus a full rebuild. No column therefore has to exist before its consumer — a later migration projects historical AP-2 events out of the spine. And none of the five has a productive ledger consumer today: `qualification_layer` and `qualification_id` are contractually `null` for PRP runs (`manifest.py:88`, `:201`), `task_reference`'s present shape `{task_id, partition, origin}` is not the I9 binding contract AP-10 will define, and `judged_results` has no result contract until AP-11. Columns for any of them now would fossilise a transitional form. **The new migration epoch opens at its first real schema consumer, not here.**

The non-projection is declared, never silent — the collapse slice closed that failure mode for events and it must not reopen one level down. `NON_PROJECTED_RUN_FIELDS` names the five, and a conformance check holds `_RUN_KEYS` equal to the union of the keys `_run_row` actually emits and that set. Three independently written things, so the check asserts something; proven by perturbation per the independent-declaration discipline in `Coding_Invariants.md` §1a.

AP-2 invents no semantics. `validate_layer` is reused, `task_reference` and `judged_results` are checked as mappings and nothing more, `layer` keeps its existing admissible type with no new vocabulary, and the PRP `qualification_id` rule is preserved rather than extended. Tightening happens at each field's own contract. Probe findings that bound the package: `CLASS_RUN_RECORDED` is appended from exactly one site (`bundles.py:349`), and `events.py` constrains permitted **blocks**, not the fields inside them — so the field set lives solely in `_RUN_KEYS` and `events.py` is not touched.

**Delivered 2026-08-01, with two rulings the implementation forced.** `RUN_RECORDED` is a BASE class, so `reject_nulls` runs over the whole payload and an explicit `null` makes the event unappendable. "Null stays null" is therefore implemented as **omit**, which is lossless under `.get()` because every one of the five is an H2-mandatory manifest key and the null/absent mapping is total. `judged_results: {}` is carried rather than omitted — an empty mapping is a value, and dropping it would be the reinterpretation the invariant forbids.

**Open question handed to AP-4.** `layer` turned out to have no validator, no consumer and a single producer that writes `None`; it is carried untouched because imposing a type would have been new vocabulary. But `QualificationPlanV1` names *layer, partition, pack*, so AP-4 must settle what `layer` means beside `qualification_layer` — two manifest fields, one validated by `run_kind` and one not, both empty today.

**Phase 2 — author and authorize the suite.** The plan instance is produced *after* the entries exist, so it binds real digests instead of freezing an empty shell.

| AP | Content | Depends on |
|---|---|---|
| AP-4 | `QualificationPlanV1` **contract** (schema only): contract version, catalog version, task/evaluator/schema digests, layer, partition, pack, sampling regime, visit, required-campaign set, completeness rule | — |
| AP-5 | D-L1 gate-rule matrix, authored cost-blind (§3.3); resulting trial budget computed and reported | AP-4 |
| AP-6 | Author the Visit-A and Visit-B tasks, evaluators and result schemas | AP-4, AP-5 |
| AP-7 | Produce the concrete plan **instance** over the exact versions and digests from AP-6 | AP-6 |
| AP-8 | Triangle review of suite + plan, then operator authorization as a ledger event. **Acceptance: Visit-B entries are authorized, implementation deferred to S3-B** | AP-7 |

**Phase 3 — build the runner.**

| AP | Content | Depends on |
|---|---|---|
| AP-9 | `qualification_plan_version` + `qualification_id` constructor | AP-8 |
| AP-10 | QUALIFICATION manifest + layer + run-spec binding with pre-start refusal | AP-9 |
| AP-11 | Evaluator registry; `d21` registered with a result contract. The evaluator validates its result against the **authorized** schema, resolved by version and digest — not against a shape it carries itself | AP-6 |
| AP-12 | Catalog-bound task execution in the driver | AP-10, AP-11 |

**Phase 4 — qualification persistence.** Order per §3.11: record before view, view before status.

| AP | Content | Depends on |
|---|---|---|
| AP-13 | Qualification record contract + event semantics + seal producer | AP-9, breakout |
| AP-14 | Projection of the immutable qualification records | AP-13 |
| AP-15 | `qualification_evidence_complete` as a view over plan obligations and effective run evidence | AP-14 |
| AP-16 | `qualification_status` fully derived (§3.11) — no stored field | AP-15 |
| AP-17 | Campaign decision commands: early column close / cell skip with `PORTFOLIO_SATURATION` | AP-13 |

**Phase 5 — start path and corrections.**

| AP | Content | Depends on |
|---|---|---|
| AP-18 | `RuntimeLifecycleAdapter` + non-blocking S2 job API binding; inert-job control path; explicit T3 gate | AP-12 |
| AP-19 | Reclassification of the two records. **First an IST step:** if the existing overlay import already permits an authorized productive correction, no new command is built | AP-2 |

AP-19 carries that IST condition deliberately — a new `RECLASSIFY_RUN` command would be infrastructure without new consumer value if the existing path already suffices.

**Slice-close item: preparation for the BL-052 pause (operator ruling 2026-08-01).** S3-A's close is the seam at which BL-052 pauses for BL-119, because it is the last point before a live model start. W8 fills the ledger with campaign evidence, grows `harvest/` and puts runtime state on Spark; relocating a ledger that holds one column event is trivial, relocating a half-run Visit-A column is data risk. The closing packages therefore carry an explicit preparation item, not an afterthought: name it a **pause after S3-A, never a BL-052 closure**, since BL-119's own premise reads "not authorized before BL-052 closure" and that reading must be amended by ruling rather than by practice · record the ruling in `master.md` and in the BL-119 concept · and sweep this concept and its handoff for `D:\Lab` paths, the `Info_Transfer.md` channel and the current basetemps, none of which survive the relocation and none of which are in BL-119's scope. AP-18 lands before the pause by design: carrying a fresh E³↔EC/S2 adapter contract across a root move would be gratuitous risk.

**Work orders are self-contained.** The PM chat already holds the concepts; if the executor reads them too, the same context is paid for twice against a shared token budget. The executor receives a cut order carrying exactly the slice its AP needs: affected IST rows with file and line, design instruction, fences, acceptance criteria. **No order instructs anyone to read a document.** Hard 5 KiB cap; if a self-contained order will not fit, the AP splits — pointers are not the fallback.

## §6 Decisions of record

### §6.1 Rejected during review

**Classify L1 criticality so that few cases come out critical.** Recommended by two of three independent reviewers, forbidden in §3.3. Criticality follows contract relevance and failure consequence, never the desired budget — it is the one route by which a measurement system starts reporting cost preferences as model properties.

**Make catalog-bound task execution depend on the starter.** Until the starter exists, task execution runs against a manually started endpoint, which is today's situation. Making the dependency real would force the whole runner to wait on an AP whose acceptance is deferred to W8. The dependency runs the other way.

### §6.2 Open at approval

- **Trial budget** *(operator)* — AP-5 authors the matrix cost-blind and reports the resulting budget. If that budget is unacceptable, the operator decides then whether to open `assessment-contract@v2`. **Decision point sits after AP-5, before AP-8.**
- **Event-class breakout** (§3.12) — **CLOSED 2026-08-01.** AP-13 is unblocked.
- **Pre-implementation duties** — affected-files surface, closed decision table, Coding-Invariants check. Due before the first Work Order, not before AP-1's Leg-0 probe.

## §7 Testing

AP end: full suite once under xdist. Iteration: affected estate plus mapped gates. Slice close: five LLMAC gates grouped. Global elevated T3 at WP merge/tag or on a concrete T3 trigger — not routinely added at slice close. **AP-18 is a named T3 trigger** (E³↔EC/S2 contract change).

Undeclared test files are a hard error at STAGE_CLOSE; every AP adding test files declares them in the same commit.

Real-run duty per AP. AP-0C's real run is a rebuild parity execution proving identical projection output across the move; AP-18's real run is the inert-job control path; the live model start is W8.

## §8 Handoff

Current state: Phase 0 and Phase 1 are closed. AP-1 was cancelled after its premises were falsified; AP-2 landed payload-only; AP-2b/AP-2c removed dissolved PRP snapshots, the obsolete device capture and transfer scan, and five rc22 records. The AP-3 obligation-profile contract is agreed but deferred until after the first qualification pilot because the current harvest basis cannot author the first profile.

Next: a read-only Leg-0 probe for AP-4. It must classify every proposed qualification-plan field as authoritative reuse, alias requiring decision, new requirement, or undefined; distinguish catalog entry/version/body/frozen-event/binding identities; and name the first productive consumer required by Framework I13. The probe does not draft or implement the contract. Its report determines the smallest AP-4 boundary; only then is the AP-4 plan contract and implementation Work Order authored. AP-5 follows cost-blind, with the operator trial-budget decision after AP-5 and before AP-8.

Report channel remains `workspace/Info_Transfer.md` until BL-119 relocates the PM repository after S3-A. Work Orders are self-contained, ≤5 KiB, and name the target instance on line 1. Commits remain operator-only, single line, `--no-verify`, ≤72 chars.
