# BL-052 — Local Model Assessment and Runtime Renewal Program — Framework

**Version:** v1.1 (consolidated; Triangle-passed 2026-07-25 with corrections incorporated) · **Status:** ACTIVE (activated 2026-07-19; all other BLs postponed) · **Backlog anchor:** BL-052
**Decision source for I9–I11/§3b:** pre-W5 rulings ledger (verbatim German; git history after archival). Program status lives in `master.md`, not here.

## 1. Purpose & Working Rules

- Renew Gepetto's local LLM portfolio, runtime stack, assessment methodology, runtime profiles, and model metadata — evidence-based. **Program axis: hardware platform** (Spark, ProArt); goal = optimal LLM/runtime combination set per platform.
- Far-goal operational roles are NOT campaign structure — they are the evaluation lens for assessment-criteria design (W4) and Genesis selection (§3b.4). **Role hypotheses used for assessment or portfolio assignment must be operationally concrete; generic capability labels ("coding assistant") are inadmissible** — else W8 results become incomparable.
- **Reproducibility is a program requirement:** select-configure-assess must be repeatable for later automation (W6, I7, I8, I9 exist for this).
- **Framework scope:** ONLY step sequence, cross-cutting invariants, gates. Every step is autonomous: own package, own questions, operator detail-injection at pull time.
- **Gates = operator checkpoints in chat.** No approval documents. Artifacts exist only with an active consumer.
- **Archive-on-Consumption (document lifecycle):** every program document names its consumer; when the consuming step closes, the document is archived in that step's close-out commit (`Z_Archiv/workspace_bl052/`; `Finished/` only at full BL close). The workspace holds only living documents. Per-document lifecycle: §4 tables.
- Prior BL-050/BL-052 planning state is historical; only live IST matters as input.

## 2. Program premises (normative)

| Premise | Content |
|---|---|
| W5 truth reconstruction | Keep **Declared** (Registry), **Effective** (script/spec/container), **Observed** (live activation) distinct; W5 reconstructs and canonicalizes effective truth rather than filling nominal fields. |
| Central profile ownership | Correct per-LLM start parameters live once in the central Gepetto LLM DB/Registry and feed W6 artifact generation; no parallel profile truth. |
| Device/runtime IST | This framework carries NO device inventory. Live state: `master.md` §4, `BL-052_W2_Runtime_Capability_Matrix_Spark.md`, Registry. |

## 3. Invariants (bind every step)

| ID | Invariant |
|---|---|
| **I1** | **Assessment unit ≠ deployment identity.** Assessed is the full combination (model revision × quantization × runtime version × parser/mode × startup profile × device × role). Deployed is a **runtime profile = one unique technical configuration** (Registry-owned). One profile may serve multiple roles; multiple profiles per model exist only when roles demand genuinely different technical settings. Target: one production profile per unique technical deployment configuration, referenced by one or more approved role assignments. |
| **I2** | **Epoptis measures; the operator decides.** Epoptis owns raw traces, assessment results, threshold results (`assessment_result`, `measured_role_fit`, `threshold_result`). Production role approval (`approved_for_role`, `conditional_use`, `rejected_for_production`) is an explicit operator decision (later MK asset). The Registry never becomes semantic owner of role approval merely because it stores the referenced profile. Measurements never silently become governance. **AMENDED 2026-07-19 (operator ruling, BL-052A):** candidate-assessment evidence, evaluation, and aggregation are owned by **E³** — the Assessment Center becomes the first E³ resident; Epoptis's charter is the operational observation of production/legacy subjects. The decision rule of this invariant is unchanged. |
| **I3** | **Calibration ≠ evaluation.** Parameter tuning and comparative evaluation never use the same task instances. Task sets: Boot (loads?), Calibration (tune parser/context/memory/sampling), Evaluation (frozen profile, locked set), Holdout (Gepetto-real tasks unused during tuning). Minimum binding split: Calibration vs. Evaluation. |
| **I4** | **Pairing strategy over combinatorics.** Each model starts with ONE primary runtime path per device (chosen from R2 evidence). Runtime/quantization A/B only with an explicit hypothesis (performance claim, parser problem, strategic reference model, portability as criterion). Never "every model × every compatible runtime". **AMENDED 2026-07-20 (operator ruling):** the renewal campaign runs a FULL Runtime×Model matrix — every campaign LLM on every runtime column, per platform (two matrices: Spark, ProArt; ProArt column set after own WSL2 verification). Explicit hypothesis given: SGLang never tested here, TRT FC flags never used by any installed profile, runtime update cadence (TRT ~3×/mo, vLLM/SGLang ~1×/mo) makes combination knowledge perishable — the matrix is a repeatable dataset. Cost control replaces pairing: L0 cheap fill per cell → L1 deep only on survivors; "can't load/build" = a filled cell, not a failure; different quant artifact = different subject. W2 primary paths demote to starting hypotheses. The original I4 pairing logic remains the default OUTSIDE dedicated matrix campaigns. |
| **I5** | **Pre-test exclusion is conservative.** Before own tests, exclude only on hardware fit + externally reproducible evidence + missing role hypothesis; "quality dominance" from public benchmarks alone downgrades to reserve (P2), never excludes. Deliberately keep 1–2 uncertainty candidates where external evidence conflicts. |
| **I6** | **ProArt boundary.** This program may bring ProArt combinations to **production-qualified** (tests passed for a role). **Production-activated** (S2/Agent/Registry/UI route productively) is owned by BL-036. G7 cannot activate ProArt. |
| **I7** | **Profiles are derived artifacts** (generator target state: structured data → script + spec). Manual sync is transitional. No assessment data in the Registry; no architecture/schema change without its own concept + Triangle. |
| **I8** | **Evidence discipline.** Findings carry source, date, version, confidence (hierarchy: official docs/releases > reproducible issues/PRs > independent evals > reproducible community reports > forums as leads only). Conflicts stay visible. Test changes after campaign start ⇒ new test version; results never silently mixed. Every comparative run records a manifest (model/runtime/device/profile/request/suite versions/commit); manifests are auto-emitted by the harness — zero manual per-run overhead. |
| **I9** | **Catalog-before-Execution (ruling 4d).** No qualification run without a pre-existing, versioned, immutable-after-use catalog entry for every concrete task AND every task-specific evaluator. Run-specs bind technically to catalog/task/evaluator versions+digests; missing/unauthorized/divergent bindings are refused BEFORE runtime start. Authorization per catalog version: Triangle + operator, then version+digest frozen. PRPs exempt, never qualification evidence. **Detail: §3b.1.** |
| **I10** | **E³ records are truth; the DB is a projection (ruling 4a; scope: LLMAC).** Immutable Specification/Observation/Interpretation records are the sole original truth (never deleted); raw captures are temporary extraction sources (deletable under strict conditions); the SQLite `--db e3` is a fully reconstructable query projection reusing existing identities — no new surrogate identity. SEALED = Variant B; independent backup of the record layer is binding before campaign start. **Detail: §3b.2.** |
| **I11** | **Device identity — four concepts, never conflated (ruling 4b).** Physical instance identity (`device_id`) ≠ hardware capability profile ≠ versioned execution-platform descriptor ≠ governance authorization. Declared vs. observed is enforced at run preparation (refuse pre-launch) and the validity gate; drift is handled as STALE/COMPATIBLE via immutable impact records. Interim campaign-local descriptor **authority** is `OPERATOR_INTERIM`; when BL-106 lands, new runs cut over — without back-migration — to the Device/EC-Registry descriptor plus MK governance authorization. **Detail: §3b.3.** |

## 3b. Consolidated ruling detail (normative)

**Precedence:** §3 is a compact invariant index. §3b contains the complete normative rendering and GOVERNS whenever a §3 summary is incomplete or appears inconsistent. Authoritative decision wordings: the pre-W5 rulings ledger (verbatim German; git history after archival).

### 3b.1 — I9 / Catalog-before-Execution (ruling 4d)

1. Binding for ALL qualification runs. Every concrete qualification task and every task-specific evaluator requires a versioned catalog entry BEFORE implementation and execution; entries are immutable after first use (change = new version).
2. Authorization chain per catalog version: Triangle-approved (ChatGPT + Gemini) → operator approval → version + digest frozen.
3. The qualification run-spec binds technically to catalog, task, and evaluator including versions AND digests. Missing, unauthorized, or divergent bindings are refused BEFORE runtime start.
4. PRPs are exempt but may NEVER be taken over as qualification evidence.
5. Staging: S2 builds the mechanism + the L0/L1 entries; S3 authorizes the L2–L5 entries, each before its implementation and execution.
6. **KPI result-schema (amendment from 4a):** every catalog entry references an authorized, versioned result schema (inline or shared-referenced): assessment-relevant KPIs, types, units, dimensions, permitted aggregations — authorized per this invariant. An undeclared scoring KPI is inadmissible. Diagnostic telemetry runs through a separate harness-telemetry schema and is not automatically assessment-relevant.

### 3b.2 — I10 / E³ Database · LLMAC record model (ruling 4a)

**Scope:** the E³ resident LLMAC; not automatically future E³ use-cases. Deliberate TA refinement: E³ owns the semantic truth ("what works"); its authoritative persistence is immutable file-records; the SQLite DB is the reconstructable query projection.

**Record classes (permanent truth — never deleted, sole original truth):**

| Class | Content | Semantics |
|---|---|---|
| Specification | authorized catalog entries + result schemas, snapshots, run-specs, campaign/suite freeze | expected/planned |
| Observation | terminal run-manifests, canonical result records incl. validator/judge canonics (version, criterion, result, disagreement/review outcome) | confirmed/measured; Declared/Expected ≠ Observed stays sharp |
| Interpretation | reclassifications, identity-migrations, retention/purge records, qualification summaries | rulings over observations, never mutation |

**Raw captures** (init/full logs, device captures, raw dialogs): supporting provenance, semantically classified (not by file size); temporary extraction source, deletable per retention checklist below.

**DB = derived projection:**
- Fully reconstructable from all three record classes; never holds original truth; every row references its source (SourceArtifacts).
- DB ↔ records divergence ⇒ records win; deterministic full rebuild (runtime is an operative property, not contract).
- `--db e3` persistence integration with standard snapshots as acceleration; mandatory file-reconciliation after every restore; no export-baseline (the record layer IS the baseline).

**Identity:**
- Reuses existing business identities/axes: `subject_id`, `artifact_identity`, image tag+digest (incl. TRT dual-identity), `startup_profile_hash`, `run_event_id`, `campaign_id`, `device_id`.
- No new externally-visible surrogate identity (internal rowids = implementation detail, never externally referenced).
- Canonical descriptor blob + schema version stored permanently; hot fields as indexed projections; new identity axes (e.g. future `content_digest`) force no table reconstruction.

**Schema skeleton (binding minimum; detail = S2 concept):**
- Subjects (technical identity) separate from SubjectSnapshots; runs reference the actually-used snapshot record/digest, never just `subject_id`.
- Campaigns/Qualifications: `campaign_id`/`qualification_id`, catalog/suite freeze, state, opened/closed, `decision_ref`.
- Runs: `run_event_id`, FKs snapshot + campaign, run_kind, layer, catalog binding entry@version+digest (I9), base validity/outcome from the UNCHANGED manifest, timestamps, `assessment_code_version`.
- Run Observations (long-format: `run_event_id`, `metric_schema_id@version`, `kpi_id`, dimensions, value_type, value, unit) SEPARATE from Aggregates (pass^k, rates, Wilson-CI — views/materialized caches, never run truth).
- Overlay Records (from reclassification files; may change verdict/validity/invalid_reason/outcome/failure_class); `effective_*` = derived view over base + valid overlay order, never mutable truth.
- SourceArtifacts: path/locator, sha256, schema/version, record-locator, indexer-version, indexed_at.
- Devices: `device_id` · `hardware_profile_hash` + indexed assessment-relevant hardware projections · `device_descriptor_id@version` + `descriptor_digest` (concept scope = I11).
- Views replace the empirical campaign tables; research parts of the W2 matrix (guidance, conflicts, hypotheses) are not run-regenerable and stay document content.

**Retention — raw deletion, ALL conditions cumulative:**
1. Run terminal + structurally valid.
2. Raw + canonical record hashed.
3. Parser/extractor + result schema versioned.
4. Extraction-Replay: re-extraction from the raw yields identical structural values.
5. No open reclassification/investigation/OPERATOR_REVIEW_REQUIRED.
6. Campaign/qualification retention-state permits deletion (campaign raw not before W10; PRP raw: "until W5 absorbed + S2 closed" stays).
7. Deletion record written atomically, absence verified.
8. Record layer independently backed up (backup contract below).

**SEALED = Variant B:** SEALED protects exclusively the canonical Specification/Observation/Interpretation records; raw is explicitly a temporary extraction source. Integration Requirements §4 is amended accordingly at this v1.1 consolidation.

**Backup contract (binding before campaign start):** record layer backed up to an independent target — hash-manifest co-backed, append-only/versioned, restore tested, backup state documented in the Evidence Store. Loss of the record layer irreversibly destroys historical truth (a new run makes new evidence, does not reconstruct the old — re-run = new measurement; accepted last catastrophe tier). This closes the former pre-campaign point "evidence-root versioning."

**Ownership:** E³-Persistence-Slice (DB schema, indexer, reconciliation, views) = BL-052A-S2 (own concept/Triangle cycle). W6 stays exclusively Profile Contract → executable artifacts. Operator decision data are NOT this DB's measurement truth: device authorization decisions follow I11; Genesis and role decisions are MK-owned per ruling 4c / I2. No implementation before the S2 concept.

### 3b.3 — I11 / Device identity, hardware declaration & drift (ruling 4b)

**Four concepts, never conflated:**

| # | Concept | Content | Semantics |
|---|---|---|---|
| 1 | `device_id` | opaque, provisioned identity of the physical device INSTANCE | physical swap ⇒ new `device_id` even for an identical profile; lineage via `supersedes_device_id`; stays the subject_id axis |
| 2 | Hardware profile | `hardware_profile_hash`: CPU model+arch (aarch64/x86_64), GPU model/count/compute-capability/topology, separated memory pools (UMA, VRAM, host-RAM), accelerator/interconnect properties | capability fingerprint, NOT identity; `device_class` (Spark, Mac Studio, …) = descriptive metadata, no hash axis |
| 3 | Execution-platform descriptor | versioned `device_descriptor_id@version` + `descriptor_digest`: OS+kernel, native/WSL2/virtualization mode, GPU driver, firmware, relevant container runtime, host-CUDA | every change = new authorized version; container-CUDA stays separate (already runtime-image identity) |
| 4 | Governance authorization | MK/governance record referencing the `descriptor_digest` | HW/platform change is a governance-obligated process; governance is NOT the semantic owner of the technical facts (One-Owner; I2 pattern) |

**Ownership & interim:**
- Technical descriptor → future Device/EC-Registry (BL-106); authorization → MK/governance; the E³ run-binding references both. BL-106 may implement both tables in one physical DB; semantic ownership stays explicitly separated.
- Interim = cutover, not ownership migration: until BL-106 lands, the descriptor lives as a campaign-local E³ Specification Record with `authority=OPERATOR_INTERIM` (no global device registry). After BL-106, NEW runs bind to registry-descriptor + governance-authorization; existing E³ records stay immutable (no back-migration, no rewriting, no dual-write — AP-13b cutover pattern). BL-106 un-parking is NOT a prerequisite for the Spark campaign.

**Declared vs. observed (retention-consistent with I10):** `device-observation.json` = normalized, schema-versioned, permanently-retained Observation Record; the run-manifest binds to its digest. The raw dumps/command outputs it is generated from are raw-layer, purgeable per I10 (verified extraction incl. replay).

**Enforcement (ML v1.1 stays frozen):** run preparation refuses on a known descriptor mismatch BEFORE runtime start; post-launch mismatch ⇒ run INVALID. Interim encoding without ML change: `run_validity=INVALID`, `invalid_reason=MANIFEST_MISMATCH`, `mismatch_axis=DEVICE_DESCRIPTOR`. Promotion of `DEVICE_MISMATCH` to a first-class reason = ML-v1.2 agenda (§5).

**Drift — validity ≠ currency:**
- Historical runs stay valid for their bound descriptor; each descriptor change makes a new version.
- Effect on existing results: unknown/relevant impact ⇒ `STALE`; demonstrably irrelevant change ⇒ `COMPATIBLE` with an authorized impact record; hardware-profile change ⇒ default `STALE`.
- Status is derived from immutable drift/impact records (DB view), never a mutable flag.
- Re-test scope = campaign policy (guideline: new `device_id` = full re-assessment; version bump = targeted L0 revalidation + samples) — detail S2/S3.

**Volatile state** (free storage, load, processes): neither identity nor descriptor; observed per run/preflight. Free storage for first install = L0/install-feasibility check.

**Cardinality & subjects:** one device : many clients (prospectively m:n with validity intervals). No re-migration of the 16 subjects for descriptor-version binding; a future physical swap (new `device_id`) naturally yields new `subject_id`s — intended semantics, not a migration.

**Implementation:** descriptor schema/canonicalization/digest, observation schema, gate check, drift/impact records = S2 concept. First Spark descriptor seeded from existing captures only if schema-conformant, else fresh capture in S2. ProArt's first descriptor at the I4/WSL2 verification — timing per §4 staging note: during or after S2 descriptor capability.

### 3b.4 — GenesisEngine / Ruling 4c (consumed by W10/W11)

**Core (Triangle):** the GenesisEngine is an MK-authorized, E³-evidenced set of platform-specific, independently qualified bootstrap routes; Registry and inventory expose projections; availability, presence, and replacement are modeled separately. Purpose: a curated, redundant bootstrap + recovery set intended to preserve at least one viable execution route; Genesis models must carry the future Phase-5 update-agent processes. Two separate goals: operational recovery (≥ 1 already-present route stays startable) vs. clean install (resilience target, NOT a guarantee — phase 1 creates the designation, not clean-install capability). Default 3 LLMs per runtime per platform = planning default, no availability proof. **Naming closure:** "GenesisEngine" REPLACES the earlier working titles "LegacyLLMs" and "Anchor-Set" everywhere; a Genesis combination = one qualified route within the set.

**W10 — selection lens:**
1. Hard admission floors across ALL layers, each designated combination meeting them INDEPENDENTLY: L0 load/start/resource feasibility · L1 protocol/parser/schema correctness · L2 required Genesis capability packs (document understanding/constraint extraction, structured output for launch descriptors, toolcall reliability, instruction control, comparative reasoning) · L3 repeated full-chain reliability + recovery.
2. Only after the floors: ranking by role-fit, efficiency, limits.
3. Failure-domain duty: evaluate correlated failure domains — distinct model families/artifacts (FP4-twins count as ONE), distinct runtime families/images, distinct sources, license + continued obtainability, platform compatibility.
4. The Genesis role profile is a selection lens, not a campaign reversal (campaign stays platform-optimized). Role profile = W10 input; measuring packs = regular catalog authorization per I9.
5. Authorization chain: E³ evidence-backed proposal → Triangle → operator → MK-owned Genesis Decision Record (interim file-backed, `authority=OPERATOR_INTERIM`, semantically MK; cutover to the MK Synthesis Ledger — no back-migration; this ANSWERS the former open question "model-role assignment storage target"). E³-DB and Registry carry only projections with `decision_ref`.
6. Replacement, two paths, same authorization chain: **Upgrade** (contemporaneous comparison under the same authorized catalog + relevant device descriptor + equivalent conditions; all floors preserved; failure-domain diversity not reduced; catalog change requires bridge assessment or incumbent re-run) · **Protective** (triggered by availability/compatibility/security/license/reproducibility failure; successor meets the floors but need not outperform the failed incumbent; any downgrade/reduced diversity explicit in the decision record). Capable non-superior models: regular portfolio admission without Genesis status.
7. Availability strategy (operator ruling): no local weight archives; redundancy + failure-domain diversity + presence visibility (device-to-device copy while any Gepetto device holds the combination). Explicitly accepted residual risk: clean-install availability is probabilistic (external obtainability), not absolute.

**W11 — designation ≠ presence (three separate truths):**
1. Designation projection: platform · qualified `subject_id` · reference to the FULL validated subject/profile combination ("LLM+runtime" alone is too weak) · `decision_ref@version` · designation status + validity interval.
2. Observed artifact/profile presence: `device_id` · artifact/profile digest · observation time + source.
3. Derived compliance view: designated-but-absent · present-but-stale · ready · unavailable. "Must be loaded" is derived action-need, never stored presence truth (phase 1: display/manual).

## 4. Program Sequence — autonomous steps

Completed steps (outputs live in workspace; single-line for reference):

| Step | State | Output |
|---|---|---|
| W0-A Live Inventory · W0-B Scope | DONE — **G0 held:** inventory + scope approved; no shortlist before | frozen IST + platform-axis scope — superseded by live docs; source docs already archived (step-1 triage) |
| W1 Model Landscape | DONE — **G1 held:** shortlist approved with rationale | `BL-052_W1_Model_Landscape_Report.md` — consumer: **W5** (candidate shortlist input) → archive at W5 close |
| W2 Runtime Capabilities | DONE (Spark) | `BL-052_W2_Runtime_Capability_Matrix_Spark.md` — ACTIVE (guidance + empirics; empirical tables → DB views in S2, research parts stay doc) · `BL-052_W2_Runtime_Capability_Report.md` — consumer: **W5** (watch-outs) → archive at W5 close. ProArt column pending WSL2 verify (timing: staging note) |
| W3 External Methodology | DONE | `BL-052_W3_Assessment_Methodology_Report.md` — **methodological provenance reference** for catalog authoring; NEVER folded into frozen ML v1.1; consumer: **S2/S3** → archive at S3 close |
| W4 Assessment Contract | DONE — **G2 held:** contract + test shortlist frozen | ML v1.1 = `assessment-contract@v1` (FROZEN; lives in-module, not workspace) |
| S1 build track | DONE — CLOSED (tag `bl-052a-s1`) | `BL-052A-S1_LLMAC_Concept.md` + `_API_Identity_Contract.md` — live machine-truth citations until the **S2 FACT_SHEET** absorbs them → then historical, archive at S2 close · `_PRP_Launch_Procedures.md` + `_Window_Mechanics.md` — consumers: **W5 descent runs + S2** → archive when S2 automation supersedes · `LLMAC_Test_Criteria_Overview.md` — consumer: operator + S2 → superseded by **catalog v1**, archive then · `BL-052A_Integration_Requirements.md` — program frame S1–S3 → archive at BL close |
| W7 | REPLACED | by the BL-052A build track (staging note); carried item: `Epoptis/assessment/config.py:35` IP → ENV channel migrates into S2 scope |

Active and future steps:

| Step | Core question | Main output | Gate |
|---|---|---|---|
| **W5 — Parameter + Profile Contract** | Which startup configurations make the shortlist run well, and what structure describes a profile? | Parameter Research Report + Profile Contract (profile states boot → assessment → tuning variants → production candidate → production; run-manifest schema per I8; generator input requirements; records agent-consumable per §5 design duty). Lifecycle: consumed by W6/S2/W8 → contract content persists into generator + records; report archives at S2 close. **W5 close-out archives:** W1 report, W2 report | **G3:** schema expresses every approved candidate without hidden manual settings |
| **W6 — Generator Slice (BL-050)** | Smallest generator that emits assessment-usable scripts + specs from structured profile data? | Minimal productive generator (per-runtime strategies, drift detection, provenance; must tolerate parameter requirements W8 discovers later; full scope hardens from campaign findings) | feeds G4 |
| **W8 — New-Model Campaign** | Which new candidates survive L0→L5 per role? | Evidence set + failure classifications + tuning results | **G5:** survivors per role; no production decision |
| **W9 — Legacy Triage + Campaign** | Which existing models/profiles retain a plausible distinct role? | Triage report; full assessment only for plausible legacy; retirement recommendations | **G6:** every retained legacy has demonstrated role or fallback value |
| **W10 — Portfolio Decision** | Which combinations become Gepetto's production portfolio? | Portfolio Decision Record (role · primary · fallback · device · runtime · profile · evidence · limits) — operator decision per I2. Includes the **GenesisEngine designation** (selection lens + failure-domain duty: §3b.4) | **G7:** portfolio decision = operator approval per I2 (I6 fence); Genesis designation/replacement = Triangle review followed by operator approval (§3b.4) |
| **W11 — Registry + Production Finalization** | Final data model + production state | Registry delta (test-justified fields only, I1 profile semantics), final generator output, retired legacy, updated docs/Fact Sheets/master.md. Includes the **Genesis designation/presence projections** (three separate truths: §3b.4) | **G8:** combinations **activated** by this program start, pass smoke, route correctly, reproduce their registered profile. ProArt combinations approved as **production-qualified only** (I6) reproduce their assessment profile + receive a complete BL-036 handoff; productive routing explicitly not required here |

Order (effective, incl. build track): W0 → (W1‖W2‖W3) → W4 → S1 → W5 → W6 → S2 → W8-L0/L1 → S3 → W8/W9 full → W10 → W11. W6 and BL-052A-S2/S3 are DEVELOPMENT (full lifecycle each). W8/W9 are OPS on the new harness.

**Staging note / W↔S crosswalk:**
- **Build track:** `BL-052A` (frame: `BL-052A_Integration_Requirements.md`) builds the assessment machinery. Its stages S1/S2/S3 INTERLEAVE with the W-sequence (S2 trigger requires W5 frozen + W6 minimal generator; S3 serves W8/W9→W10). The Assessment Center is built as E³/LLMAC per amended I2, not on the Epoptis base.
- **Approved sequence inversion:** S1 (LLMAC core + PRP harness, concept `BL-052A-S1_LLMAC_Concept.md` — historical stage record) ran before W5/W6, because the PRP probes produce the runtime empirics W5's Profile Contract consumes. S1 is COMPLETE+CLOSED (tag `bl-052a-s1`).
- **G4** maps to the S2 exit demonstration: one reference candidate through the S2 harness on a W6-generated profile → raw trace → versioned summary. **G4 campaign readiness additionally requires (I9–I11) before W8 starts:** catalog mechanism live + authorized L0/L1 entries · E³-persistence slice operational (DB, indexer, reconciliation) · record-layer backup executed + restore tested · device descriptor/observation schema + pre-launch gate check active.
- **ProArt descriptor timing:** the ProArt I4/WSL2 verification and its first schema-conformant device descriptor occur during or after S2 descriptor capability (the ProArt chapter follows the Spark half per operator ruling); any earlier capture is a non-authoritative probe, not a descriptor.
- **Catalog + persistence staging:** per I9, S2 builds the catalog mechanism + the L0/L1 entries; S3 authorizes the L2–L5 catalog entries, each before its implementation and execution. Per I10, the E³-Persistence-Slice = S2 (own concept/Triangle cycle); W6 stays exclusively Profile Contract → executable artifacts.
- **Component documentation:** S2 deliverables include `Gepetto/E3/llmac/FACT_SHEET.md` + the master.md §4 component row — the living LLMAC component reference. `BL-052A-S1_LLMAC_Concept.md` then demotes to historical stage record (cited for provenance only).
- **Naming ladder:** BL-052 program · W = program phases · letter-suffix BLs = docked build tracks (BL-050=W6, BL-052A=machinery) · S = track stages · AP = work packages inside a stage concept · WO = executor orders.

## 5. Deferred (reopen triggers)

- **Auto model download** — deferred; capabilities banked; W5/S2 design duty bound:
  - *Deferred trigger:* installer download automation stays deferred.
  - *Banked capabilities* (ruling 4c §7, architecture unbound): discover candidates · fetch + bind versioned guidance · generate launch hypotheses · run authorized assessments · verify artifact equality before device-to-device transfer (package manifest + payload digest) · propose Genesis replacement · obtain human/MK authorization. Cadence, UX, transfer process NOT bound. **Payload digest proves transfer equality only; whether `content_digest` ever becomes a `subject_id` axis remains separately parked.** Taxonomy mapping (already congruent with the built machinery): source facts = harvest excerpts · derived constraints = `parameter_provenance` rules · launch hypotheses = snapshots · validated profiles = W5 profiles.
  - *W5/S2 design duty* (binding, Phase-1): structure all Specification/Observation records agent-consumable (machine-readable, source- and version-bound).
- **ML v1.2 agenda (recorded, not opened; ML v1.1 stays frozen until then).** Trigger: before the first qualification run of any runtime. Items: (1) parser-telemetry ruling for non-confirmable parser-activation evidence; (2) promotion of `DEVICE_MISMATCH` to a first-class `invalid_reason` (interim: `MANIFEST_MISMATCH` + `mismatch_axis=DEVICE_DESCRIPTOR`, per I11).
- Auto discovery/assessment · continuous regression monitoring · auto model replacement · multi-node inference · fine-tuning/LoRA · benchmark publication · full ProArt production integration (→ BL-036) · auto parameter optimization.
- Config-loader empty-string semantics for the remaining config-loader env keys (only the evidence-root opt-in is fixed) · Registry KV-cap SQL CHECK hardening (ordering invariant is Python-only) · **FP4/NVFP4 cache-twin dedup (revised 2026-07-25 after W5-CLEAN-1):** the twin sides are NOT free duplicates — TRT profiles load the `-FP4` repo ids, vLLM profiles the `-NVFP4` ids (both load-bearing for the full I4 matrix). Only orphaned sides are deletable (Scout NVFP4 done, 61 GB). Remaining 3 pairs (69.1 GB) stay until W8 measures + W10 decides; real fix = cache aliasing (link, not copy) — engineering deferred.
- **Closed by this consolidation:** evidence-root versioning — closed by the I10 backup contract (the immutable record layer is the backup baseline; loss is the accepted last catastrophe tier).
- **BL-106 scope note (ruling 4b):** BL-106 owns the technical Device Descriptor (Device/EC-Registry) as a table SEPARATE from the governance authorization record (MK/governance). One physical DB is permitted; semantic owners stay distinct — technology describes, governance authorizes (I2 / One-Owner). BL-106 un-parking is not a prerequisite for the Spark campaign (I11).
