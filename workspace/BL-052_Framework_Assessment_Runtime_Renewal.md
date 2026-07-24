# BL-052 — Local Model Assessment and Runtime Renewal Program — Framework

**Version:** v1.0 (APPROVED)
**Date:** 2026-07-19
**Status:** ACTIVE — Triangle-approved 2026-07-19 (ChatGPT · Gemini · Claude); operator-activated as the Strategic Sequence
**Backlog anchor:** BL-052 (card = pointer to this framework)

---

## 1. Purpose & Working Rules

Renew Gepetto's local LLM portfolio, runtime stack, assessment methodology, runtime profiles, and model metadata — evidence-based. **Program axis: hardware platform.** Both devices (Spark, ProArt) get the model + runtime refresh and are assessed; the goal is the optimal LLM/runtime combination set per platform. Far-goal operational roles (Spark: heavy reasoning/coding/toolcalling family; ProArt post-Sequence-3/BL-036: fast orchestration worker) are NOT campaign structure — they serve as the background evaluation lens when the Assessment Center criteria are designed (W4). **Reproducibility is a program requirement:** the select-configure-assess principle must be repeatable, as the operator intends to automate it later (this is what W6, I7, I8 exist for).

- **Framework scope:** this document defines ONLY the step sequence, the cross-cutting invariants, and the gates. Every step is **autonomous**: it answers its own questions, receives operator detail-injection at pull time, and gets its own package (research brief or cold-start concept per lifecycle).
- **Fresh planning:** prior BL-050/BL-052 planning state is historical. This framework replaces it. Only live IST matters as input.
- **Gates = operator checkpoints in chat.** No approval documents. Artifacts exist only with an active consumer (σ-Pivot).
- **Framework approval ≠ sequence activation.** (Both occurred 2026-07-19: approved AND activated; all other BLs postponed until further notice.)

## 2. IST (verified at framework time) — everything else is Phase-0 capture

| Fact | State |
|---|---|
| DGX Spark | 128 GB unified, Linux ARM64, spark-509a live (py3.14.6/uv) — primary large-model device |
| ProArt P16 | RTX 5090 24 GB VRAM, 64 GB RAM, CUDA 13.2 — central dev box; local-inference environment unverified |
| Assessment Center | exists (`Gepetto/Epoptis/assessment/`), scoped as initial admission gate; current test structure to re-inventory |
| Registry | S0 (`EC/registry/data/registry.db`) = SoT for model identity + runtime deployment data |
| Profiles | `Spark/profiles/*.sh` + `Spark/agent/specs/` manually maintained; docs (master.md §4) possibly stale vs. live devices |
| Operator-stated | Spark profiles outdated + too numerous; new model artifacts on device, unassessed; runtimes/containers possibly newer than documented |
| W5 truth reconstruction | Keep **Declared** (Registry), **Effective** (script/spec/container), and **Observed** (live activation) distinct; W5 reconstructs and canonicalizes effective truth rather than filling nominal fields. |
| Central profile ownership | Correct per-LLM start parameters live once in the central Gepetto LLM DB/Registry and feed W6 artifact generation; no parallel profile truth. |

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
| **I8** | **Evidence discipline.** Findings carry source, date, version, confidence (hierarchy: official docs/releases > reproducible issues/PRs > independent evals > reproducible community reports > forums as leads only). Conflicts stay visible. Test changes after campaign start ⇒ new test version; results never silently mixed. Every comparative run records a manifest (model/runtime/device/profile/request/suite versions/commit). |

## 4. Program Sequence — autonomous steps

Each step: own package, own questions, operator detail-injection at pull. Framework fixes only question, main output, gate.

| Step | Core question | Main output | Gate |
|---|---|---|---|
| **W0-A — Live Inventory** (Executor, read-only) | What actually exists and runs on Spark + ProArt? (models, runtimes, containers, profiles, Registry rows, specs, actual consumers incl. Ollama engines, Assessment Center state, drift vs. docs) | Live Inventory + Drift Report = frozen IST for all steps | — |
| **W0-B — Scope & Criteria Ratification** (Architect + Operator in chat) | What does "optimal per platform" mean — which selection criteria govern, with far-goal roles as background lens only? | Ratified program scope (platform axis, both devices) + criteria lens for W4 | **G0:** inventory + scope approved; no shortlist before |
| **W1 — Model Landscape (R1)** | Which current local models are credible candidates per platform envelope (Spark 128GB UMA / ProArt 24GB VRAM)? | Model Landscape Report + Research Shortlist v0 (combination rows per I1/I4, priorities P0–P2, exclusions per I5) | **G1:** shortlist approved with rationale |
| **W2 — Runtime Capabilities (R2)** | What do current vLLM / TensorRT-LLM / SGLang actually support that matters for Gepetto? | Runtime Capability Matrix + primary-path recommendation per model/device (I4) | feeds G1 · **Spark matrix SOLVED FROM BL-052A-S1** (2026-07-21) → `BL-052_W2_Runtime_Capability_Matrix_Spark.md`; ProArt column pending WSL2 verify |
| **W3 — External Methodology (R3)** | How does the field test local models — and what does each method actually prove? | External Assessment Criteria Report + recommended Gepetto test principles | feeds G2 |
| **W4 — Assessment Delta + Contract** | What must our Assessment Center measure (vs. what it measures today), and how is each test scored? | Assessment Delta Report + Assessment Contract v1 (test versions, layers L0 Feasibility → L1 Admission → L2 Suitability → L3 Reliability → L4 Efficiency → L5 Production Fit; deterministic-first scoring; calibration/evaluation split per I3) | **G2:** contract + test shortlist frozen |
| **W5 — Parameter + Profile Contract** | Which startup configurations make the shortlist run well, and what structure describes a profile? | Parameter Research Report + Profile Contract (profile states boot → assessment → tuning variants → production candidate → production; run-manifest schema per I8; generator input requirements) | **G3:** schema expresses every approved candidate without hidden manual settings |
| **W6 — Generator Slice (BL-050)** | Smallest generator that emits assessment-usable scripts + specs from structured profile data? | Minimal productive generator (per-runtime strategies, drift detection, provenance; full scope hardens later from campaign findings) | feeds G4 |
| **W7 — Assessment Center v1** | Implementation of the W4 contract on the existing Epoptis base | Assessment Center v1 (versioned tests, repeated runs, manifests, evidence links; incl. `Epoptis/assessment/config.py:35` IP → ENV channel) | **G4:** one reference candidate runs generated profile → raw trace → versioned summary end-to-end |
| **W8 — New-Model Campaign** | Which new candidates survive L0→L5 per role? | Evidence set + failure classifications + tuning results | **G5:** survivors per role; no production decision |
| **W9 — Legacy Triage + Campaign** | Which existing models/profiles retain a plausible distinct role? | Triage report; full assessment only for plausible legacy; retirement recommendations | **G6:** every retained legacy has demonstrated role or fallback value |
| **W10 — Portfolio Decision** | Which combinations become Gepetto's production portfolio? | Portfolio Decision Record (role · primary · fallback · device · runtime · profile · evidence · limits) — operator decision per I2 | **G7:** operator approval (I6 fence) |
| **W11 — Registry + Production Finalization** | Final data model + production state | Registry delta (test-justified fields only, I1 profile semantics), final generator output, retired legacy, updated docs/Fact Sheets/master.md | **G8:** combinations **activated** by this program start, pass smoke, route correctly, reproduce their registered profile. ProArt combinations approved as **production-qualified only** (I6) reproduce their assessment profile + receive a complete BL-036 handoff; productive routing explicitly not required here |

Order: W0 → (W1‖W2‖W3) → W4/W5 → W6/W7 → W8 → W9 → W10 → W11. W1–W3 are research briefs (Claude drafts, operator dispatches — no Claude web research). W6/W7 are DEVELOPMENT (full lifecycle each). W8/W9 are OPS on the new harness.

**Staging note / W↔S crosswalk (added 2026-07-20, sharpened same day; one-truth):** `BL-052A` (frame: `BL-052A_Integration_Requirements.md`) is the BUILD TRACK for the assessment machinery. Its stages S1/S2/S3 do NOT nest inside W7 — they INTERLEAVE with the W-sequence (S2 trigger requires W5 frozen + W6 minimal generator; S3 serves W8/W9→W10). Effective merged order: **W4 → S1 → W5 → W6 (=BL-050 generator slice) → S2 → W8-L0/L1 matrix round → S3 → W8/W9 full → W10 → W11.** The original single W7 row is REPLACED by this track (Assessment Center built as E³/GATE per amended I2, not on the Epoptis base). Approved sequence inversion: S1 (GATE core + PRP harness, concept `BL-052A-S1_GATE_Concept.md`) before W5/W6, because the PRP probes produce the runtime empirics W5's Profile Contract consumes. **G4 maps to the S2 exit demonstration:** one reference candidate through the S2 harness on a W6-generated profile → raw trace → versioned summary. Naming ladder: BL-052 program · W = program phases · letter-suffix BLs = docked build tracks (BL-050=W6, BL-052A=machinery) · S = track stages · AP = work packages inside a stage concept · WO = executor orders. Status 2026-07-22: **S1 COMPLETE+CLOSED** (tag `bl-052a-s1`; four launch-mechanism classes validated; identity hardening AP-12/13/13b/14; W2 Spark matrix solved). Pre-W5 cleanup + four pending rulings (including Catalog-before-Execution) consolidate as Framework v1.1 BEFORE W5; the document version remains unchanged until that step-4 consolidation.

## 5. Deferred (reopen triggers)

Auto model download · auto discovery/assessment · continuous regression monitoring · auto model replacement · multi-node inference · fine-tuning/LoRA · benchmark publication · full ProArt production integration (→ BL-036) · auto parameter optimization · config-loader empty-string semantics for the remaining GATE env keys (only the evidence-root opt-in is fixed) · Registry KV-cap SQL CHECK hardening (ordering invariant is Python-only) · FP4/NVFP4 cache-twin dedup (~130 GB; alias-name A/B is a no-op; deletion ruling still applies).

## 6. Triangle Watch-Points (carried into steps)

1. **W0-B role sharpness:** roles must be operationally concrete ("Python refactoring agent, large context"), not generic ("coding assistant") — else W8 assessments become incomparable. (Gemini)
2. **W6 modularity:** generator slice must tolerate parameter requirements W8 discovers later. (Gemini)
3. **I8 automation:** run manifests auto-emitted by W7, zero manual per-run overhead. (Gemini)

## 7. Handoff

- **Closed:** framework structure (sequence + invariants + gates); I1–I8; step autonomy; I6/G8 two-class finalization; activation (2026-07-19, all other BLs postponed).
- **Open:** all step content (deliberately); role taxonomy (W0-B); model-role assignment storage target (W10/W11 + later MK concept).
- **Next:** W0-A work order (Executor, read-only) + W0-B role discussion in chat, opened by operator detail-injection.
- **References:** `workspace/master.md` · `workspace/BacklogMaster.md` (BL-052 card = pointer + andock collector) · `WP_4.1.1_Assessment_Center.md` · `WP_4.1_Second_Node.md`.
