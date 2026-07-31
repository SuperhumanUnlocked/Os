# BL-052A-S3-A — Concept: Qualification Runner (framed suite)

**Version:** v0.1 DRAFT · **Date:** 2026-07-31 · **Branch:** `feature/bl-052-campaign`
**Status:** pre-Triangle draft. File name uses `S3a` for sibling consistency; the framework calls this stage **S3-A**.
**Predecessor:** S2b CLOSED (`bl-052a-s2b-done`), G4 closed for computation; start ENFORCEMENT stays `DUE_W8`.
**Normative frame:** `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` §3b.1, §4 (S3-A row) · frozen measurement contract `assessment-contract@v1` = `Gepetto/E3/llmac/MEASUREMENT_LOGIC.md`.
**IST source:** read-only probe, Windows-CC, 2026-07-31 (six probes, 21-step traversal). Rows embedded below — this concept is self-contained.

---

## §1 What this stage is

S3-A builds the **automated qualification runner** and freezes the smallest surface that makes cells comparable. The framework describes the stage primarily as freezing and authorizing; the IST shows the work is the runner. Freezing is what the runner consumes, not what the stage delivers.

**Operator ruling 2026-07-31 (frame, not plan):** the campaign does not pre-set run counts. One run per cell; repeat only on failure, out-of-bound latency, or an INDETERMINATE outcome; plus one start/stop cycle per subject for the start-reliability question. The contract's 3/5/10 tiers attach to "critical contract case", "critical chain" and "finalist sentinel" — categories this campaign does not open. Campaign goals are exactly two: **do the models start reliably**, and **which model suits which hardware platform**. Everything beyond that is deferred to operational use.

## §2 IST (2026-07-31, read-only probe)

**Anchors held:** branch clean · five gates in `tests/e3/gates.py` · two demo-scoped catalog specs.

**The 21-step traversal — where it breaks.** Steps 1 and 3–8 exist (catalog authoring, column/candidate/cell seals, hypothesis + I12 ladder, W6 specification registration, window open with orphan trichotomy). Steps 15–17 exist (finalize, ingest, projection). The break is the middle and the tail:

| # | Step | State |
|---|---|---|
| 2 | Author + freeze the entry's result schema | **GAP.** `catalog.ENTRY_KIND_RESULT_SCHEMA` declared at `catalog.py:60`, zero producers, zero consumers |
| 9 | Start the runtime from published artifacts | **GAP.** `project-launch` renders a start script + `SCRIPT_READY`; nothing executes it. Start is operator-manual |
| 10 | Plan the run — QUALIFICATION manifest with its layer | **GAP.** `manifest.create_manifest` accepts `run_kind="QUALIFICATION"` and a layer; no caller passes either. `adapters/manual_prp_lifecycle.py` is the only lifecycle adapter and hardcodes `RUN_KIND_PRP` (`:28`, `:74`) |
| 11 | Bind run-spec to catalog + task + evaluator, versions AND digests | **GAP.** `create_manifest` takes a bare `run_spec_id` string, no catalog reference. §3b.1 item 3 requires refusal before runtime start; no such check exists |
| 12 | Execute the catalog-bound task | **GAP.** `driver.LlmacDriver.execute` runs `_run_probe_plan` over two hardcoded `probe_specs.PROBE_SPECS` plans. It cannot execute a task defined in a catalog entry |
| 13 | Select and run the authorized evaluator | **GAP.** Selection is `PROBE_SPECS[version]["scorer"] != "fc" → return {}`. One evaluator, hardwired |
| 16 | Ingest as `RUN_RECORDED` | **EXISTS, lossy.** `ledger/bundles._run_block` drops `layer`, `qualification_layer`, `qualification_id`, `judged_results`, `task_reference` |
| 18 | Compute `qualification_id` (ML A5) | **GAP.** `qualification_plan_version` absent from the tree; no `qualification_id` constructor in `identity.py` |
| 19 | Maintain `qualification_status` (ML E6) | **GAP.** Zero hits across `*.py`, `*.sql`, `*.yaml` |
| 20 | Determine `qualification_evidence_complete` (L5) | **GAP.** Zero hits |
| 21 | Seal the qualification record | **GAP.** No qualification-record contract; `campaign/command.COMMAND_MATRIX` holds only SEAL_COLUMN, SEAL_CANDIDATE_DECISION, SEAL_CELL, PROPOSE_HYPOTHESIS, AUTHORIZE_HYPOTHESIS, RECORD_ATTEMPT, OPEN_WINDOW |

**Catalog (P2).** The admission path is complete and works: author → `SPECIFICATION_AUTHORIZED` event → views → binding resolution with four closed refusals. **`qualification_content` is read by nothing** — it appears only inside the two spec JSON bodies. An entry declaring `true` would have to satisfy nothing additional.

**Contract (P3).** The frozen contract fixes A1–A7, B1–B3, C1–C5, D (L0–L5 + D-L1…D-L5), E1–E6, F1–F9, G1–G4, H1–H3, J1–J4. **It contains zero occurrences of "visit"**; it partitions the estate by LAYER only. No code carries a visit structure either. The two-visit split exists in the program document and nowhere else.

**Evaluators (P4).** `d21.py` consumes v2 FC observations plus a three-field expectation and emits an ad-hoc dict — no contract module, only three strippable asserts. Seventeen other evaluation/judgement surfaces exist. Exactly one task evaluator, selected by a hardcoded scorer string.

**Tests (P6).** CORE 21 · RUNTIME 8 · CONTRACT 35 · LEGACY 12 · STAGE_CLOSE 2. **A new test file gets no automatic gate — undeclared files are a hard error at STAGE_CLOSE.**

**Historical evidence bearing on this stage.** Runs `019f8a17` and `019f84f4` both terminated with HTTP 404 from a served-name mismatch — our configuration, not the candidate. Both stand in the store as `run_validity=VALID`. Both await reclassification. One of them carried a wrong mechanism conclusion in the W2 matrix for ten days.

## §3 Design

### §3.1 The freeze surface, minimal

Frozen at S3-A: **task identity** (task_id@version, partition, origin class) · **evaluation rules** per task · **result shape**. Nothing else. Budgets, ordering, per-cell parameters and image deviations stay mobile.

Rationale: freezing the measuring instrument is what makes cell 1 and cell 20 comparable. Freezing anything beyond that is pre-design without evidence — we have never run a qualification cell.

### §3.2 The change path is already in the contract

ML A5: `qualification_id = subject_id + qualification_plan_version + assessment_contract_version`. A suite change raises the **plan version**; prior evidence stays valid under its own plan version rather than being invalidated. This is the sanctioned way to fold campaign findings back into the suite without a silent edit — and the direct answer to "do not freeze before you have measured".

**The plan version does not exist in the codebase.** Building it is the precondition for the frame being honest rather than decorative. Precedent for why this matters: the evidence store enforces "never overwrite" and never built "supersede", which is why two provably mis-classified records are stuck today.

### §3.3 Budget frame and the two aborts

Per cell: **one run.** Repeat on failure, out-of-bound latency, or INDETERMINATE (this is the contract's own noncritical rule, D-L3). Additionally **one start/stop cycle** per subject — start reliability is a claim about repetition and a single start cannot support it.

Two aborts, and they must never share a name:

- **Abort on weakness** — a statement about the candidate, rule-driven. The contract already has it: two reproducible hard failures early ⇒ stop and classify. Eligible input to the W10 portfolio decision.
- **Abort on saturation** — a statement about *us*: enough suitable candidates are already qualified, so further cells do not earn their cost. An **operator act**, recorded in the ledger with authority reference, exactly like the G4 candidate admission. It must never render as "worse" anywhere downstream.

`qualification_status ∈ {UNASSESSED, IN_PROGRESS, EVIDENCE_COMPLETE, STALE, INVALIDATED}` has no value for the saturation case → ML v1.2 agenda (§3.9).

The rule is fixed at column open and may be revised **between** columns, never within one, with a visible predecessor — same discipline as the column baseline.

### §3.4 Attribution is fail-closed against us

A failed start is booked as **our defect until the opposite is shown**: `run_validity=INVALID`, `invalid_reason=PROFILE_MISMATCH` (or the fitting C2 value). A candidate is booked as start-incapable — `VALID` with `failure_class=RUNTIME_START` — only when the launch-parameter set is demonstrably complete and it still failed.

Operator experience, corroborated by both mis-classified records: the large majority of early failed starts trace to incomplete parameter research, not to the model. The default must reflect that, or the campaign measures our preparation and calls it a model property.

### §3.5 Research completeness is checked for content, not existence

The cell-seal gate already refuses a cell without a harvest completion (proven at G4 acceptance: a well-formed cell was REFUSED, zero domain events). Today it verifies **that** a completion is referenced, not **whether it covers this cell's launch parameters**. S3-A adds the content check: the referenced harvest must carry the launch-parameter set the cell intends to use.

User-forum findings are in scope as harvest input under the standing rule (matrix §5, 2026-07-31): **external sources are pointer generators, never sources.** A pointer is verified locally or discarded.

### §3.6 The runner

Plan → bind → execute → evaluate → persist:

1. **Plan** — construct a QUALIFICATION manifest carrying its layer. Replaces the PRP-only lifecycle adapter.
2. **Bind** — run-spec to catalog entry, task and evaluator including versions and digests. Missing, unauthorized or divergent bindings are refused **before** runtime start (§3b.1 item 3).
3. **Execute** — run the task as defined in the catalog entry, not from a hardcoded probe plan.
4. **Evaluate** — select the authorized evaluator from a registry. `d21` becomes the first registered evaluator and gets a result contract instead of an ad-hoc dict.
5. **Persist** — validated result into the manifest; ingest carries all five currently dropped fields and validates them.

### §3.7 The starter

`project-launch` renders a start script and a `SCRIPT_READY` manifest; nothing executes it. S3-A builds execution over the existing device-agent channel.

**Tension, named:** σ-Pivot forbids infrastructure without an active consumer, and the starter cannot be exercised for real before W8. Counterweight: the manual start is the demonstrated source of both mis-classified records, at a handful of pre-runs — the campaign multiplies that exposure. **Resolution proposed:** build in S3-A, **acceptance deferred to the first authorized W8 start.** Marked `CONSUMER_PENDING` with due-date W8, in the S2b manner. Triangle question Q2.

### §3.8 Visit model

The two-visit split is a program-sequencing construct with no contract and no code behind it (§2, P3). Under the operator frame ruling it also loses its purpose: intensity is no longer pre-partitioned into two passes but decided per cell by rule. **Proposal: retire the visit model; S3-A authors ONE framed suite over the frozen layer model.** Consequence: S3-B in its current form has no remaining content. Triangle question Q1; operator confirmation required before the AP cut is final.

Layer scope for this campaign: **L0** feasibility · **L1** contract admission · a compact common **L2** · **L4** warm/steady (this is the hardware-fit comparison — startup, TTFT, ITL, throughput, peak and steady memory). **L3 and L5 are not built.** Consequence recorded honestly: the W10 portfolio decision rests on thinner evidence and is therefore **revisable in operation**, not final.

### §3.9 ML v1.2 agenda — trigger fires now

The frozen contract parks a v1.2 agenda with trigger "before the first qualification run of any runtime". That is now. Items: (1) parser-telemetry ruling · (2) `DEVICE_MISMATCH` as a first-class `invalid_reason` · **(3) NEW: the budget frame replacing the 3/5/10 tiers for this campaign class** · **(4) NEW: a `qualification_status` value for saturation abort**.

## §4 Fences

- No live model start as an acceptance criterion. The starter is built; it is not exercised before W8.
- L3 and L5 are not built. No perturbation matrix, no scenario suite.
- Harvest **authoring** stays manual (framework ruling 2026-07-31); harvest automation stays out of BL-052.
- The rendering instrument and script projector stay EC-owned. S3-A consumes, never edits them.
- No changes to the sealed S2b command spine except additive command types.
- The two mis-classified records are reclassified through the supersede path, never by hand-edit.

## §5 Work packages (draft cut — size to 1–2 CC responses each)

| AP | Content | Depends on |
|---|---|---|
| AP-1 | Catalog hardening: enforce `qualification_content`; activate `ENTRY_KIND_RESULT_SCHEMA` end to end | — |
| AP-2 | Ingest loss repair: carry and validate the five dropped fields | — |
| AP-3 | Harvest content check at cell seal (parameter coverage, not mere reference) | — |
| AP-4 | QUALIFICATION manifest + layer + run-spec binding with pre-start refusal | AP-1 |
| AP-5 | Evaluator registry; `d21` registered with a result contract | AP-1 |
| AP-6 | Catalog-bound task execution in the driver | AP-4, AP-5 |
| AP-7 | Qualification identity tail: plan version, status, evidence-complete, record contract + seal command | AP-4 |
| AP-8 | Budget frame + two abort kinds (rule + operator command with authority reference) | AP-7 |
| AP-9 | Starter over the device-agent channel; `CONSUMER_PENDING` due W8 | AP-6 |

AP-1, AP-2, AP-3 are independent and may run in any order. Every AP embeds its IST rows verbatim in its Work Order; no WO instructs anyone to read this concept.

## §6 Triangle questions

- **Q1** Retire the visit model and with it S3-B's current content? (§3.8)
- **Q2** Starter in scope with deferred acceptance, or out of scope on σ-Pivot grounds? (§3.7)
- **Q3** Saturation abort: which status value, and where does W10 read it so it can never be mistaken for weakness? (§3.3)
- **Q4** Saturation needs a notion of "enough good candidates" — pull a rough role sketch forward from W10, or leave it to operator discretion with a logging duty? **Proposal: discretion with logging** — cheaper, honest, and viable while the operator runs the campaign personally. Unconfirmed.
- **Q5** Does the frame ruling need to reach W9 legacy triage, or is it campaign-scoped?

## §7 Testing

AP end: full suite once under xdist. Iteration: affected estate plus mapped gates. Slice close: five gates grouped, elevated, plus elevated T3, with new baselines captured.

**Gate declaration is mandatory:** a new test file that is not declared in the gate mapping is a hard error at STAGE_CLOSE. Every AP that adds test files declares them in the same commit.

Real-run duty per AP: every AP exercises its production path against real data. AP-9 is the exception by construction — its real run is the first authorized W8 start.

## §8 Handoff

Next step after Triangle and operator approval: fresh Leg-0 probe for AP-1, then the AP-1 Work Order to Windows-CC (self-contained, ≤5 KiB, target instance on line 1). Report channel `workspace/Info_Transfer.md`. Commits operator-only, single line, `--no-verify`, ≤72 chars. Corrections fold in place with dated markers on the same day.
