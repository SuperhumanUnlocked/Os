# BL-052 — Local Model Assessment and Runtime Renewal Program — Framework

**Version:** v1.4 (2026-07-28: consumer-bound capability gates, W5 architecture-revision track, G3/G4 proof correction, and test-gate partitioning folded in; v1.3 consolidated 2026-07-26) · **Status:** ACTIVE — W5 architecture revision R1–R5 COMPLETE, G3-Spark open pending operator review (activated 2026-07-19; all other BLs postponed) · **Backlog anchor:** BL-052
**Decision source for I9–I13/§3b:** pre-W5 rulings ledger plus operator campaign-process rulings of 2026-07-26 and the operator-approved W5 architecture revision of 2026-07-28. I2/I10 truth-layer amendment: Triangle v1+v2 2026-07-25, operator-approved. I4 traversal amendment: operator ruling 2026-07-25. I12 and visit depth: ChatGPT architecture review + Claude objections incorporated, operator-directed persistence 2026-07-26. I13 and the G3/G4 consumer-bound proof revision: ChatGPT proposal, Claude/Gemini Triangle reviews incorporated, operator-approved 2026-07-28. Program status lives in `master.md`, not here.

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
| Central profile ownership | Correct per-LLM start parameters live once **per stage** — assessed candidate in E³, approved deployment in the central Gepetto LLM DB/Registry — and feed W6 artifact generation; no parallel profile truth within a stage. |
| Device/runtime IST | This framework carries NO device inventory. Live state: `master.md` §4, `BL-052_W2_Runtime_Capability_Matrix_Spark.md`, Registry. |

## 3. Invariants (bind every step)

| ID | Invariant |
|---|---|
| **I1** | **Assessment unit ≠ deployment identity.** Assessed is the full combination (model revision × quantization × runtime version × parser/mode × startup profile × device × role). Deployed is a **runtime profile = one unique technical configuration** (Registry-owned). One profile may serve multiple roles; multiple profiles per model exist only when roles demand genuinely different technical settings. Target: one production profile per unique technical deployment configuration, referenced by one or more approved role assignments. |
| **I2** | **Epoptis measures; the operator decides.** Epoptis owns raw traces, assessment results, threshold results (`assessment_result`, `measured_role_fit`, `threshold_result`). Production role approval (`approved_for_role`, `conditional_use`, `rejected_for_production`) is an explicit operator decision (later MK asset). The Registry never becomes semantic owner of role approval merely because it stores the referenced profile. Measurements never silently become governance. **AMENDED 2026-07-19 (operator ruling, BL-052A):** candidate-assessment evidence, evaluation, and aggregation are owned by **E³** — the Assessment Center becomes the first E³ resident; Epoptis's charter is the operational observation of production/legacy subjects. The decision rule of this invariant is unchanged. **AMENDED 2026-07-25 (E³ truth layer):** Assessment precedes deployment — EC/Registry is authoritative for the approved, deployed configuration; E³ for assessed candidates not yet promoted. After promotion the Registry owns the deployed profile; E³ retains evidence and is not co-owner of the active configuration. **Comparison is pairwise, never whole-database:** `approved_deployment_ref ↔ assessed_candidate_snapshot_ref` → MATCHES_DEPLOYED_BASELINE · DIFFERS_REVIEW_ELIGIBLE · NOT_COMPARABLE · STALE; divergence establishes review eligibility, never an obligation. The pairwise hash must be computable by both sides from a shared canonical field set (field set = W5 AP-3 / D5). **Promotion state is derived, never stored:** E³ records that a decision was taken (event carrying `decision_ref`) and never carries an "adopted" flag; whether a candidate is deployed is answered by recomputing the comparison. **Promotion pipeline:** (1) discover runtime/model updates · (2) select assessment candidates · (3) compare results against deployed models → promotion decision · (4) apply to EC. Levels 1–3 manual today (later: update agent, UI trigger); level 4 later automatic. **Level 4 executes, never decides** — its trigger is the authorized `decision_ref`, and writes go through the owning store's validated insert path, never directly into the DB. Epoptis contributes a later observed-production-state axis; no topology is fixed here. |
| **I3** | **Calibration ≠ evaluation.** Parameter tuning and comparative evaluation never use the same task instances. Task sets: Boot (loads?), Calibration (tune parser/context/memory/sampling), Evaluation (frozen profile, locked set), Holdout (Gepetto-real tasks unused during tuning). Minimum binding split: Calibration vs. Evaluation. |
| **I4** | **Pairing strategy over combinatorics.** Each model starts with ONE primary runtime path per device (chosen from R2 evidence). Runtime/quantization A/B only with an explicit hypothesis (performance claim, parser problem, strategic reference model, portability as criterion). Never "every model × every compatible runtime". **AMENDED 2026-07-20 (operator ruling):** the renewal campaign runs a FULL Runtime×Model matrix — every campaign LLM on every runtime column, per platform (two matrices: Spark, ProArt; ProArt column set after own WSL2 verification). Explicit hypothesis given: SGLang never tested here, TRT FC flags never used by any installed profile, runtime update cadence (TRT ~3×/mo, vLLM/SGLang ~1×/mo) makes combination knowledge perishable — the matrix is a repeatable dataset. Cost control replaces pairing: every cell receives **Visit A** (L0 + complete L1 + one compact common L2 Core Pack + all warm/steady-state L4 measurements available in that visit); only survivors receive **Visit B** (L3 + discriminating/deep L2 packs + cold/burst/long-context L4 + restart/recovery scenarios + L5); "can't load/build" = a filled cell, not a failure; different quant artifact = different subject. W2 primary paths demote to starting hypotheses. The original I4 pairing logic remains the default OUTSIDE dedicated matrix campaigns. **AMENDED 2026-07-25 (traversal; operator ruling, no Triangle round):** within a platform the matrix is traversed **RUNTIME-MAJOR** — one runtime column at a time, every model within it, before the next column opens. The runtime is the expensive axis (container pull, vendor-playbook lookup, container-docs scan once per image, parser registry, log idiom); the model switch is a `--model` argument. Spark column order: **vLLM → TRT-LLM → SGLang** — vLLM and TRT carry the 16 existing profiles (10/6) that give the Profile Contract real templates and W6 a regeneration baseline; SGLang has none and is new to the system, so greenfield runs last, once the machinery is proven. **Column-opening decision (binding, before the first cell of a column):** the column is fixed to ONE BASELINE image version, recorded with its digest. Per-cell deviations are legitimate but must be NAMED AND LABELED at column open — vendor-required or out-of-vendor-spec — never discovered mid-column. The vLLM column demonstrably needs three images: NGC as baseline, `gemma4-cu130` for Gemma-4 (prefill scheduling), `cu130-nightly` for Nemotron-Super (plugin class). **Evidence does NOT carry across versions:** opening TRT on rc22 rather than rc21 means the H1 cell is re-filled, not inherited. A column is never re-versioned mid-traversal; a new version opens a new column pass. **Headroom check at column start:** nothing is deleted before BL-052 close (operator ruling), so storage grows monotonically across columns — free storage is already an L0 install-feasibility check (I11) and fires at column open, not mid-window. ProArt repeats the same structure as a second matrix after the Spark half closes. |
| **I5** | **Pre-test exclusion is conservative.** Before own tests, exclude only on hardware fit + externally reproducible evidence + missing role hypothesis; "quality dominance" from public benchmarks alone downgrades to reserve (P2), never excludes. Deliberately keep 1–2 uncertainty candidates where external evidence conflicts. |
| **I6** | **ProArt boundary.** This program may bring ProArt combinations to **production-qualified** (tests passed for a role). **Production-activated** (S2/Agent/Registry/UI route productively) is owned by BL-036. G7 cannot activate ProArt. |
| **I7** | **Profiles are derived artifacts** (generator target state: structured data → script + spec). Manual sync is transitional. No assessment data in the Registry; no architecture/schema change without its own concept + Triangle. |
| **I8** | **Evidence discipline.** Findings carry source, date, version, confidence (hierarchy: official docs/releases > reproducible issues/PRs > independent evals > reproducible community reports > forums as leads only). Conflicts stay visible. Test changes after campaign start ⇒ new test version; results never silently mixed. Every comparative run records a manifest (model/runtime/device/profile/request/suite versions/commit); manifests are auto-emitted by the harness — zero manual per-run overhead. |
| **I9** | **Catalog-before-Execution (ruling 4d).** No qualification run without a pre-existing, versioned, immutable-after-use catalog entry for every concrete task AND every task-specific evaluator. Run-specs bind technically to catalog/task/evaluator versions+digests; missing/unauthorized/divergent bindings are refused BEFORE runtime start. Authorization per catalog version: Triangle + operator, then version+digest frozen. Historical S1 PRPs remain non-qualification evidence; I12 permits no new PRP execution. **Detail: §3b.1.** |
| **I10** | **E³ assessment truth is an append-only event ledger in the E³ database (ruling 4a, AMENDED 2026-07-25; scope: LLMAC).** Specification/Observation/Interpretation events are never updated or deleted; corrections append event-type-authorized successors, and effective state is derived. Files are ingestion transport (`PENDING_INGEST`, digest-identified) and raw provenance, purgeable under the retention gate. SEALED = Variant B over events; ledger baseline export + verified restore is binding before campaign start. **Detail: §3b.2.** |
| **I11** | **Device identity — four concepts, never conflated (ruling 4b).** Physical instance identity (`device_id`) ≠ hardware capability profile ≠ versioned execution-platform descriptor ≠ governance authorization. Declared vs. observed is enforced at run preparation (refuse pre-launch) and the validity gate; drift is handled as STALE/COMPATIBLE via immutable impact records. Interim campaign-local descriptor **authority** is `OPERATOR_INTERIM`; when BL-106 lands, new runs cut over — without back-migration — to the Device/EC-Registry descriptor plus MK governance authorization. **Detail: §3b.3.** |
| **I12** | **No Start-Only Runs; retries count hypotheses, not containers.** Every live model startup is either an authorized qualification visit or a documented, falsifiable retry of that same visit. Once readiness is reached, every task authorized for the current visit executes before shutdown, except where the task itself requires restart. Separate startup probes, L0 pre-passes, parser-sanity starts, mechanism-validation starts, and profile-validation starts are forbidden. Model/runtime configuration hypotheses are bounded to three meaningful attempts; harness, wrapper, capture, attach, descriptor, identity, `MANIFEST_MISMATCH`, and `PROFILE_MISMATCH` defects consume no hypothesis attempt and block the cell until corrected. **Detail: §3b.5.** |
| **I13** | **Consumer Proximity.** Every new or materially extended production contract names its production consumer. The consumer exists in the same AP or the immediately following AP, or before the gate that claims the contract-backed capability. A material extension adds, removes, or semantically changes fields, states, refusal conditions, or hash inputs. A contract without a proximal consumer may remain only as explicitly non-binding exploration; it cannot freeze a schema, close a capability gate, or establish operational readiness. Producer/fixture/contract tests alone never prove executable capability. Existing contracts are tracked in the Consumer Ledger (§3b.6); each obligation closes only when its named consumer exists. |

## 3b. Consolidated ruling detail (normative)

**Precedence:** §3 is a compact invariant index. §3b contains the complete normative rendering and GOVERNS whenever a §3 summary is incomplete or appears inconsistent. Authoritative decision wordings: the pre-W5 rulings ledger (verbatim German; git history after archival).

### 3b.1 — I9 / Catalog-before-Execution (ruling 4d)

1. Binding for ALL qualification runs. Every concrete qualification task and every task-specific evaluator requires a versioned catalog entry BEFORE implementation and execution; entries are immutable after first use (change = new version).
2. Authorization chain per catalog version: Triangle-approved (ChatGPT + Gemini) → operator approval → version + digest frozen. Catalog entries and result schemas are `SPECIFICATION_AUTHORIZED` events in the E³ ledger (I10), not files; the frozen digest is the event digest. Ordering: S2 builds the ledger/catalog mechanism; S3-A freezes and authorizes the complete two-visit suite and implements Visit A before the first W8 start; S3-B may defer only implementation of already-authorized survivor tasks until vLLM Visit-A survivors are known.
3. The qualification run-spec binds technically to catalog, task, and evaluator including versions AND digests. Missing, unauthorized, or divergent bindings are refused BEFORE runtime start.
4. Historical S1 PRPs were exempt and may NEVER be taken over as qualification evidence. Under I12 there is no future PRP or start-only execution path.
5. Staging: S2 builds the mechanism and refusal checks. S3-A freezes and authorizes all Visit-A and Visit-B catalog entries/result schemas, then implements Visit A. S3-B may implement the already-authorized survivor-only entries after Visit-A survivors are known, but must finish before the first Visit-B start.
6. **KPI result-schema (amendment from 4a):** every catalog entry references an authorized, versioned result schema (inline or shared-referenced): assessment-relevant KPIs, types, units, dimensions, permitted aggregations — authorized per this invariant. An undeclared scoring KPI is inadmissible. Diagnostic telemetry runs through a separate harness-telemetry schema and is not automatically assessment-relevant.

### 3b.2 — I10 / E³ assessment truth · LLMAC event ledger (ruling 4a, AMENDED 2026-07-25)

**Scope:** the E³ resident LLMAC; not automatically future E³ use-cases. E³ owns the semantic truth ("what works"); its authoritative persistence is an **append-only, schema-versioned event ledger in the E³ database**. Files are ingestion transport and raw provenance.

**Event classes (append-only; never updated or deleted):**

| Class | Covers |
|---|---|
| `SPECIFICATION_AUTHORIZED` | authorized catalog entries + result schemas, snapshots, run-specs, campaign/suite freeze (I9) |
| `SOURCE_FACT_INGESTED` | harvest excerpts and absence verdicts (FOUND / ABSENT_VERIFIED / NOT_APPLICABLE) |
| `RUN_RECORDED` | every terminal run — PASS, FAIL, INDETERMINATE, INVALID, ABORTED |
| `EXTRACTION_CORRECTED` | an extractor defect changes the reading of an unchanged capture |
| `INTERPRETATION_ADDED` | rulings over observations, never mutation |
| `RECLASSIFICATION_AUTHORIZED` | verdict / validity / failure-class corrections |
| `RETENTION_RECORDED` | raw purge and its verification |

**Write rule.** The gate is **authorized, schema-valid event acceptance — not test success**. No `UPDATE`/`DELETE` on authoritative tables; enforcement is required, mechanism (DB trigger, application guard, or both) = S2 design. Authority is **event-type-specific**; every event carries `authority_ref` (matrix = S2): I9 catalog authority for specifications, trusted importer for source facts, authorized run-spec for runs, Triangle/operator/MK chain for reclassification. Corrections append; measured values are never altered by interpretation events. Effective state is a **derived view** over base plus valid superseding events, with the superseded reading visible beside the new one. Migrations add readers/adapters/views; historical events stay readable under their original schema version and are never reinterpreted in place.

**Raw captures** (init/full logs, device captures, raw dialogs): supporting provenance, semantically classified (not by file size); temporary extraction source, deletable per retention checklist below.

**Pre-S2 staging.** Harvest files produced before the ledger exists are `PENDING_INGEST` transport envelopes, immutable by content digest. W5 may consume them provisionally and references their digest. S2 ingests transactionally, retaining the transport digest. G4 requires complete ingest and digest reconciliation of all staged W5 records. No transport file is purged before ingest, baseline export and restore verification.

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
- SourceArtifacts: transport-envelope reference — path/locator, sha256, schema/version, ingest-event reference, indexer-version, indexed_at.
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
8. Ledger baseline export executed AND restore verified.

**Residual risk (accepted, stated not implied):** after raw purge, historical events can never be re-extracted. A later extractor defect produces a correction or invalidation event and, where possible, a new harvest or run; it never rewrites the old event. Before purge the DB must hold the decisive canonical payload — source excerpt with context, immutable locator plus revision/digest, retrieval timestamp, request/result/evaluator canonics, extractor and derivation-rule versions, caveats and failure semantics — not summary values.

**SEALED = Variant B:** SEALED protects exclusively the canonical Specification/Observation/Interpretation **events**; raw is explicitly a temporary extraction source. Integration Requirements §4 is amended accordingly.

**Backup contract (binding before campaign start):** docks into the BL-054 machinery (`export-baseline`, generic across DBs) — no separate contract. **Every column of an authoritative event must resolve to an exported class.** `export-baseline` emits only `seedable-public`; the class vocabulary is policy-configurable but the export selection is hardcoded, so adding a class alone does not export it. A column that cannot be exported is not truth — either S2 extends the export selection, or the content does not belong in the ledger. Per-column classification = S2 design, deliberately not fixed here. **Export: manual trigger, mandatory execution.** Forbidden without a successful logical baseline export: raw purge · stage closure while unexported authoritative events exist · promotion (level-4 automation would otherwise push single-disk content into production). Export records manifest, event count, digest set, restore verification. `llmac status` reports the unexported count; purge and stage-closure commands refuse while it is non-zero. Ledger-integrity verification (event digests, counts, supersedes chains, authority references) replaces file reconciliation after restore. Loss of the ledger irreversibly destroys historical truth (a new run makes new evidence, does not reconstruct the old; accepted last catastrophe tier).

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
- Interim = cutover, not ownership migration: until BL-106 lands, the descriptor is staged transport ingested as a `SPECIFICATION_AUTHORIZED` event with `authority=OPERATOR_INTERIM` (no global device registry). After BL-106, NEW runs bind to registry-descriptor + governance-authorization; existing E³ records stay immutable (no back-migration, no rewriting, no dual-write — AP-13b cutover pattern). BL-106 un-parking is NOT a prerequisite for the Spark campaign.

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

### 3b.5 — I12 / No Start-Only Runs · visit and retry contract

**Live-start rule.** A device startup is admissible only as (a) an authorized qualification visit or (b) a hypothesis-bound retry of that visit after recorded analysis. Reaching readiness obligates execution of every task authorized for the current visit before shutdown. A test-mandated restart remains part of the same visit; it is not a separate viability pass.

**Visit depth.** The campaign uses two planned depths, frozen before the first qualification start:

| Visit | Population | Authorized depth |
|---|---|---|
| **Visit A — admission** | every matrix cell | L0 · complete L1 · one identical compact L2 Core Pack · warm/steady-state L4 available without a separate benchmark startup |
| **Visit B — survivor** | Visit-A survivors only | L3 · discriminating/deep L2 packs · cold/burst/long-context L4 · restart/recovery scenarios · L5 evidence completion |

A survivor's second visit is permitted only because it executes different repetition-, perturbation-, cold-start-, restart-, recovery-, or qualification-completion tasks. It never repeats Visit A merely to make earlier evidence count.

**Retry accounting.** The bounded dead-cell rule counts **model/runtime configuration hypotheses**, not `docker run` invocations. Each counted retry records observed failure, failure class, one falsifiable hypothesis, one load-bearing change, expected counter-observation, and remaining budget. Maximum → documented/vendor default → floor is an upper bound, not a mandatory ladder; an unequivocal unsupported/runtime defect may close the cell earlier. Harness/identity defects are infrastructure blockers and do not consume the three-hypothesis budget.

**Runtime-major completion.** Within a platform, each runtime column is completed through both visits for all applicable survivors before the next runtime opens: vLLM → TRT-LLM → SGLang. JIT harvest and profile preparation happen before the relevant maintenance window, never during device time.

**Mechanism verification without new live starts.** Before the first W8 startup, launch generation, attachment, evidence ingestion, catalog binding, evaluator execution, and recovery paths are verified without starting a model. Existing real S1 bundles, repository-owned Profiles and Resolved Launch records, fixtures, controlled transports, fake endpoints, command/descriptor reproduction, and restore tests may be used. Fixtures prove structural coverage only. At least one production vertical slice must additionally consume the relevant contracts and emit a real assessment result from existing S1 evidence. A previously unseen live launch mechanism (for example TRT AutoDeploy) enters through its first authorized qualification visit; wrapper/harness defects remain infrastructure retries under this invariant.

### 3b.6 — I13 / Consumer Ledger

A contract obligation closes only when the named production consumer exists before the gate claiming that capability. A later named stage is not proof that the current gate has consumed the contract.

| Contract / capability | Named production consumer | Due stage | Gate allowed to claim capability |
|---|---|---|---|
| Profile + Resolved Launch | R4 vLLM reference adapter and replay binding, executable via the R5-4 `assess-replay` command | W5-R4/R5 | G3-Spark |
| Runtime-neutral D21 L1 evaluator | R4 evaluator over real vLLM and TRT VALID S1 bundles | W5-R4 | G3-Spark |
| Evidence Manifest + Effective View | S2 ingestion, projection, and derived-view path | S2 | G4 |
| Campaign Cell + Hypothesis + Attempt + Window Handoff | S2/S3 campaign-window machinery | S2/S3 | G4 / campaign-readiness gate |
| Harvest Procedure | Column/cell preparation agent | first runtime Column Open | W8 column-open gate |
| Catalog + evaluators | S3 runner | S3-A | first W8 qualification start |

The R4 reference adapter is production seed code, not a disposable proof. W6 assumes ownership when W6 opens and extends it into the productive vLLM runtime strategy.

**Consumer-pending obligations remain open, and stay open.** The campaign-workflow contracts (Campaign Cell + Content, Campaign/Harvest Preparation, Harvest Step, Issue Sweep, Hypothesis + Attempt + History, Window Handoff) have no production consumer today. Their obligations fall due at **S2/S3** for the campaign-window machinery and at the **first runtime Column Open** for the harvest/preparation surface, per the ledger above. Until then they are explicitly non-binding exploration under I13: **G3-Spark claims no capability from any of them.** The authorized set is fenced mechanically in the E³ test estate so it cannot grow unnoticed; that fence is a guard over the current membership, never a second ledger.

## 4. Program Sequence — autonomous steps

Completed steps (outputs live in workspace; single-line for reference):

| Step | State | Output |
|---|---|---|
| W0-A Live Inventory · W0-B Scope | DONE — **G0 held:** inventory + scope approved; no shortlist before | frozen IST + platform-axis scope — superseded by live docs; source docs already archived (step-1 triage) |
| W1 Model Landscape | DONE — **G1 held:** shortlist approved with rationale | `BL-052_W1_Model_Landscape_Report.md` — consumer: **W5** (candidate shortlist input) → archive at W5 close |
| W2 Runtime Capabilities | DONE (Spark) | `BL-052_W2_Runtime_Capability_Matrix_Spark.md` — ACTIVE (guidance + empirics; empirical tables → DB views in S2, research parts stay doc) · `BL-052_W2_Runtime_Capability_Report.md` — consumer: **W5** (watch-outs) → archive at W5 close. ProArt column pending WSL2 verify (timing: staging note) |
| W3 External Methodology | DONE | `BL-052_W3_Assessment_Methodology_Report.md` — **methodological provenance reference** for catalog authoring; NEVER folded into frozen ML v1.1; consumer: **S2/S3** → archive at S3 close |
| W4 Assessment Contract | DONE — **G2 held:** contract + test shortlist frozen | ML v1.1 = `assessment-contract@v1` (FROZEN; lives in-module, not workspace) |
| S1 build track | DONE — CLOSED (tag `bl-052a-s1`) | `BL-052A-S1_LLMAC_Concept.md` + `_API_Identity_Contract.md` — live machine-truth citations until the **S2 FACT_SHEET** absorbs them → then historical, archive at S2 close · `_PRP_Launch_Procedures.md` + `_Window_Mechanics.md` — historical launch-mechanism and replay inputs for **S2/S3 only; no future PRP queue** → archive when S2 automation supersedes · `LLMAC_Test_Criteria_Overview.md` — consumer: operator + S2/S3 → superseded by **catalog v1**, archive then · `BL-052A_Integration_Requirements.md` — program frame S1–S3 → archive at BL close |
| W7 | REPLACED | by the BL-052A build track (staging note); carried item: `Epoptis/assessment/config.py:35` IP → ENV channel migrates into S2 scope |

Active and future steps:

| Step | Core question | Main output | Gate |
|---|---|---|---|
| **W5 — Profile Contract Cutover** | What canonical profile/evidence contract can be proven through a real consuming assessment path without hidden manual settings or pre-campaign live starts? | Completed AP-0–AP-4 plus AP-5a–AP-5c are preserved; the architecture revision R1–R5 is complete. Concrete candidate profiles and guidance remain JIT before their runtime column/cell window. No new live model execution. | **G3-Spark — Consumer-bound contract readiness:** known Spark mechanism/parameter classes are structurally covered; a production vLLM reference path consumes an existing Profile + Resolved Launch **through an executable operator command over real S1 evidence**, not only through tests; a runtime-neutral D21 evaluator processes real VALID vLLM and TRT S1 bundles and emits contract-valid results; no hidden manual input; test gates separated. Fixture and contract tests alone remain insufficient. **No new live start is required or permitted for G3.** |
| **W6 — Generator Slice (BL-050)** | Smallest generator that emits assessment-usable scripts + specs from structured profile data? | Minimal productive generator (per-runtime strategies, drift detection, provenance; must tolerate parameter requirements W8 discovers later; full scope hardens from campaign findings) | feeds G4 |
| **W8 — New-Model Campaign** | Which new candidates survive the authorized Visit-A/Visit-B assessment, runtime-major, without redundant starts? | Per-column evidence set + failure classifications + tuning results. vLLM completes before TRT-LLM; TRT-LLM completes before SGLang. Every live start obeys I12. | **G5:** survivors per role; no production decision |
| **W9 — Legacy Triage + Campaign** | Which existing models/profiles retain a plausible distinct role? | Triage report; full assessment only for plausible legacy; retirement recommendations | **G6:** every retained legacy has demonstrated role or fallback value |
| **W10 — Portfolio Decision** | Which combinations become Gepetto's production portfolio? | Portfolio Decision Record (role · primary · fallback · device · runtime · profile · evidence · limits) — operator decision per I2. Includes the **GenesisEngine designation** (selection lens + failure-domain duty: §3b.4) | **G7:** portfolio decision = operator approval per I2 (I6 fence); Genesis designation/replacement = Triangle review followed by operator approval (§3b.4) |
| **W11 — Registry + Production Finalization** | Final data model + production state | Registry delta (test-justified fields only, I1 profile semantics), final generator output, retired legacy, updated docs/Fact Sheets/master.md. Includes the **Genesis designation/presence projections** (three separate truths: §3b.4) | **G8:** combinations **activated** by this program start, pass smoke, route correctly, reproduce their registered profile. ProArt combinations approved as **production-qualified only** (I6) reproduce their assessment profile + receive a complete BL-036 handoff; productive routing explicitly not required here |

Order (effective, incl. build track): W0 → (W1‖W2‖W3) → W4 → S1 → **W5 AP-0–AP-5c** → **W5 Revision R1–R5** → G3-Spark → AP-F/AP-7 → W6 → S2 → **S3-A (suite freeze + Visit-A machinery)** → W8 vLLM Visit A → **S3-B (implement already-authorized survivor suite)** → W8 vLLM Visit B → W8 TRT Visit A/B → W8 SGLang Visit A/B → W9 → W10 → W11. R3 is a non-binding, falsifiable working hypothesis; no schema or module freezes there. S3-B must complete before the vLLM column closes; no next runtime opens while the current runtime has unresolved survivors. W6 and BL-052A-S2/S3 are DEVELOPMENT. W8/W9 are OPS on the new harness.

**Staging note / W↔S crosswalk:**
- **Build track:** `BL-052A` (frame: `BL-052A_Integration_Requirements.md`) builds the assessment machinery. Its stages S1/S2/S3 INTERLEAVE with the W-sequence (S2 trigger requires W5 frozen + W6 minimal generator; S3 serves W8/W9→W10). The Assessment Center is built as E³/LLMAC per amended I2, not on the Epoptis base.
- **Approved sequence inversion:** S1 (LLMAC core + PRP harness, concept `BL-052A-S1_LLMAC_Concept.md` — historical stage record) ran before W5/W6, because the PRP probes produce the runtime empirics W5's Profile Contract consumes. S1 is COMPLETE+CLOSED (tag `bl-052a-s1`).
- **G4** maps to the S2 exit demonstration **without a new live LLM startup**: a W6-generated representative profile and launch artifact traverse validation, catalog binding, a production S2 consumer path over controlled transport, real S1-bundle replay/ingest, ledger projection, baseline export, and verified restore. Fake endpoints and replay remain test inputs, but cannot alone prove the S2 operational capability under I13. **G4 campaign readiness additionally requires (I9–I13) before W8 starts:** catalog mechanism live · E³-persistence slice operational (ledger, indexer, derived views) · campaign/window records consumed by production machinery · ledger baseline export executed + restore tested · W5 transport-digest reconciliation complete · device descriptor/observation schema + pre-launch gate check active · I12 retry/visit state machine enforced.
- **ProArt descriptor timing:** the ProArt I4/WSL2 verification and its first schema-conformant device descriptor occur during or after S2 descriptor capability (the ProArt chapter follows the Spark half per operator ruling); any earlier capture is a non-authoritative probe, not a descriptor.
- **Catalog + persistence staging:** per I9, S2 builds the ledger/catalog mechanism and generic cell runner. Before the first qualification start, S3-A freezes the full two-visit suite and authorizes all result schemas/evaluators; it implements Visit A (L0, full L1, compact common L2, warm/steady L4). S3-B may defer implementation—but not authorization—of survivor-only L2/L3/L4/L5 tasks until vLLM Visit-A survivors are known; it completes before any vLLM Visit-B start. Per I10, the E³-Persistence-Slice = S2; W6 stays exclusively Profile Contract → executable artifacts.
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
- **Closed by this consolidation:** evidence-root versioning — closed by the I10 backup contract (ledger baseline export + verified restore; loss is the accepted last catastrophe tier).
- **BL-106 scope note (ruling 4b):** BL-106 owns the technical Device Descriptor (Device/EC-Registry) as a table SEPARATE from the governance authorization record (MK/governance). One physical DB is permitted; semantic owners stay distinct — technology describes, governance authorizes (I2 / One-Owner). BL-106 un-parking is not a prerequisite for the Spark campaign (I11).
