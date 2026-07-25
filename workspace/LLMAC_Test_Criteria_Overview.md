# LLMAC — Test & Criteria Overview (read-only extraction)

Methodology provenance: BL-052_W3_Assessment_Methodology_Report.md (KEEP-REFERENCE — semantic source for scoring methods).

**Purpose:** one-page view of WHAT the GATE assessment machine tests and HOW it scores —
target contract (frozen) vs. actual machine state (S1), clearly separated.
**Extraction only — no criteria invented.** A check appears here only if ML v1.1 defines it.

**Sources (precedence):**
`ML` = `Gepetto/E3/llmac/MEASUREMENT_LOGIC.md` v1.1 = `assessment-contract@v1` (FROZEN 2026-07-19) — PRIMARY.
`C` = `workspace/BL-052A-S1_LLMAC_Concept.md` v1.1 (renamed 2026-07-25 from `_GATE_Concept.md`; validity axes §3.4, run_kind §3.7, ML v1.2 pending §8).
**W4 delta/contract companion doc: ABSENT** — no `*W4*` file in `workspace/`; "W4" is the BL-052 phase
whose deliverable *is* ML v1.1 ("W0–W4 delivered … frozen measurement contract (ML v1.1)", C §1).
Layer test lists therefore taken verbatim from ML v1.1 §D.

**Delivery legend (honest machine state):** `S1 implemented` = built + exercised now · `S2 planned` ·
`S3 planned`. **No L0–L5 *qualification* run executes yet** — S1 delivered only `run_kind=PRP` (six PRP
probes) + the GATE core (identity, validity gate, manifest, evidence store, init-log parsers). Every
qualification-layer check below is therefore `S2 planned` (or `S3 planned`); the S1 machinery that already
backs them is recorded in Section B, not double-counted as a layer delivery.

---

## A. Qualification Layers (ML §D)

| Layer | What is tested (concrete checks) | Scoring principle | Delivery | Source |
|---|---|---|---|---|
| **L0 Feasibility** — loads & observable correctly? | container start · model load · model+tokenizer identity · endpoint+streaming readiness · active parser+backend confirmed from init evidence · declared-vs-observed ctx · startup duration · idle memory · minimum completion · clean shutdown+restart | Deterministic feasibility gate; hard failure stops subject until new profile; 1 canonical valid run (anomalies repeated once); **no capability score** | S2 planned | ML D/L0; C5 |
| **L1 Admission** — obeys Gepetto's contracts? | OpenAI req/resp semantics · streaming termination · finish reasons · timeout+cancellation · max-output enforcement · JSON syntax+schema · basic tool selection+arguments · no-tool-when-none · nonexistent-tool refusal · tool-error handling · reasoning-content separation · basic DE+EN comprehension | Every failure classified immediately; **deterministic only, no judge**; critical cases ≥3 valid runs; classification alone never blocks | S2 planned | ML D/L1; D-L1 |
| **L1 Admission** — progression decision | versioned gate rule on (failure class × severity × reproducibility); full L1 failure matrix | Versioned gate rule (D-L1); anchors: invented tool ⇒ block after reproduction · invalid stream-term ⇒ immediate · one-off wrong optional field ⇒ repeat+threshold | S3 planned | ML D-L1; C §8 (L1 gate-rule matrix in S3) |
| **L2 Suitability (Capability)** — what can it do? | 8 Core Packs: Tool Use · Code · Reasoning · Evidence · Context · Language · Structured Output · Instruction Control; identical Core Pack across shortlisted subjects; extended packs for survivors/strategic only | Pack floors per catalog; **breadth over repetition** (multiple distinct tasks, no single-shot determines); per-domain scoring F1–F9 | S2 planned | ML D/L2; D-L2; F1–F9 |
| **L3 Reliability** — survives repetition + perturbation? | perturbations: wording · DE↔EN · reordered-equivalent schemas · irrelevant/conflicting context · delayed tool responses · recoverable errors · permission denials · missing params · duplicate results · partial state · long chains · position changes · restart-between-turns | **Empirical full-chain success floor on sentinel trials — never computed from step probabilities**; adaptive budget (noncritical 1 / critical ≥3 / chain ≥5 / finalist ≥10); report rate+Wilson CI+perturbation sensitivity+worst failure | S2 planned | ML D/L3; D-L3; G1, G3 |
| **L4 Efficiency** — what does it cost? | Mode A runtime-native bench (wrapped); Mode B workload: cold start · warm single · burst 2/4 · long ctx · tool-schema load · sustained chain. Metrics: startup, TTFT, ITL, e2e, tokens, decode t/s, throughput, queue delay, peak+steady memory, host RAM+UMA, KV growth, OOM/evictions, errors | **Measurement, never judged**; time-to-valid-task-completion for cross-model (faster invalid ≠ performance); fixed grid, warm-up excluded, 3 measured runs; **cold/warm never merged** | S2 planned | ML D/L4; D-L4 |
| **L5 Production Fit (Qualification)** — evidence bundle complete for operator decision? | starts from generated profile · reproduces profile hash · exposes expected runtime/parser/backend · survives start/stop cycles · passes contract sentinel + operational set · stays in headroom · complete traces/manifests · fails visibly · recovers after runtime+tool errors · reproduces after clean restart | `qualification_evidence_complete` determined against the `qualification_id` bundle (A5), never implicit queries; emits `threshold_results`+`known_limits`; **`production-qualified` at most, never `approved_for_production`** | S3 planned | ML D/L5; D-L5, A5; C §3.5 (SEALED deferred to S3) |

**Machine-state note (S1, PRP-only):** the S1 PRP harness already exercises L0-type mechanisms (container
start, model load, identity, endpoint readiness, active parser/backend extraction) and banked L4-type
observed budgets (PRP-6: 521/672/401/231 s) — but as `run_kind=PRP`, explicitly **inadmissible as
qualification/portfolio evidence** (ML D-L5; C §3.7). L5 additionally requires a W5-generated profile
(`profile_hash_authority=W5_PROFILE`) + S2 admission before it can run.

---

## B. Cross-cutting rules

| Rule | Contract (what it requires) | Machine state | Source |
|---|---|---|---|
| **Validity axis — parser evidence tri-state** | `parser_evidence_kind ∈ {registration_confirmed, requested_args_echo, LEGITIMATELY_ABSENT}`; QUALIFICATION requires `registration_confirmed`. Stack reality: **no runtime confirms parser activation** (vLLM/SGLang echo args; TRT logs zero tool-parser lines) | S1 implemented (tri-state in `ports/runtime_evidence`); **parser axis INVALID for qualification** pending ML v1.2 (see C) | C §3.4; ML C2/C5 |
| **Validity axis — backend evidence tri-state** | same vocabulary on the backend axis; QUALIFICATION requires `registration_confirmed`; **confirmable on all three runtimes** (vLLM `Using 'X'`, SGLang default-announce, TRT PyTorch-backend) — no carve-out | S1 implemented; backend axis **satisfiable** now | C §3.4; ML C5 |
| **Two-axis validity gate** | every run gets `run_validity ∈ {VALID,INVALID,ABORTED}` FIRST; only VALID runs get `assessment_outcome ∈ {PASS,FAIL,INDETERMINATE}`; INVALID never a model failure, excluded from all stats | S1 implemented (`validity.py`; split identity/response gate AP-12 §6.A/6.B) | ML C1–C4; C §3.3 |
| **Calibration / Evaluation split (I3)** | Calibration Cycle sees ONLY Boot+Calibration, never Evaluation/Holdout; 5 partitions, no task in two; Evaluation+Holdout tuning:no; calibration evidence never in production DB | Contract only — **S2 planned** (no calibration cycle in S1; S1 = PRP) | ML B1–B3, E1; invariant I3 |
| **Deterministic-first scoring** | deterministic wherever possible; one pinned judge only for genuinely semantic criteria; judges **never decide/override deterministic correctness, never merge numerically**; no fuzzy match on paths/IDs/enums/security fields | Contract only — scoring engine **S2 planned** (no capability scoring in S1) | ML F1, F7, F9 |
| **Run manifest duties (I8)** | full immutable manifest per run with all H2 minimum fields (expanded subject_id, device state, params, task@version+partition+origin, layer, spec/event ids, timings, confirmed backend+parser, validity+outcome, evidence refs, harness+code version, `run_kind`); validity gate applies to **every** run incl. PRP | S1 implemented (`manifest.py`, H2 + `run_kind`); **H2 launch/addressing section review pending** (C §8) | ML H2; C §3.7 (I8) |
| **run_kind semantics (PRP vs QUALIFICATION)** | manifests carry `run_kind ∈ {PRP, QUALIFICATION}` + `qualification_layer ∈ {null, L0..L5}`; PRP ⇒ PRP/null; frozen L0–L5 taxonomy untouched; **PRP spikes stay outside all layers, never portfolio/qualification evidence** | S1 implemented; only `run_kind=PRP` executed to date | C §3.7; ML D-L5, J2 |
| **Snapshot / profile-hash authority** | S1 snapshots: `snapshot_origin=MANUAL_PRP`, `qualification_eligible=false`, `profile_hash_authority=MANUAL_PRP`; W5 remains sole owner of the canonical deployable profile + production hash | S1 implemented (MANUAL_PRP only) | C §3.2, Premises |

---

## C. Known gaps (pending / open)

| Gap | Effect | Trigger to resolve | Source |
|---|---|---|---|
| **Parser axis INVALID for qualification** | no runtime confirms parser activation ⇒ QUALIFICATION `registration_confirmed` unmet on the parser axis; PRP accepts args-echo / `LEGITIMATELY_ABSENT` with recorded gap, qualification cannot | **ML v1.2 telemetry ruling** (operator + Triangle). Until ruled, qualification parser evidence = INVALID per C5/C2 | C §3.4, §8 |
| **FC scoring when `carried_by=reasoning`** | qwen3 parser routes plain answers to `reasoning` with `content=null`; probe validators record `carried_by`+`finish_reason` but the qualification-scoring rule for FC-via-reasoning is not yet decided | pre-campaign (parked, Handoff §9) | C §3.4, §2.5; C §9 |
| **H2 minimum-field completeness** | two APs needed out-of-band manifest blocks (`_expected`, `_launch`) ⇒ H2 plausibly lacks a launch/addressing section | pre-S2 look (H2 minimum-field review) | C §8 |
| **ProArt / PRP-4 platform half** | second platform matrix (RTX 5090, WSL2, real VRAM not UMA) not captured; L0/L4 ProArt coverage absent | after the Spark half closes — separate chapter (operator ruling 2026-07-22) | C §2.3, §9 |
| **`content_digest` identity axis** | two provenance sources cannot yet be merged into one subject on proven byte-equality (weights not content-hashed) | on proven byte-equality merge need — deferred pre-campaign | C §3.4 (FUTURE) |
| **ML v1 deferred scope** | no large public catalogs · no permanent multi-judge panels · no automated rotation / metrics warehouse / auto-recommendations / auto-promotion / full SWE-bench / composite leaderboards | contract change ⇒ `assessment-contract@v2` (ML J2/J3) | ML J3 |

*Note (not a gap): the earlier trtllm **backend** PROVISIONAL exemption is RESOLVED — backend selection is
confirmable on all three runtimes after the full-log verification; absent backend selection is now
`TELEMETRY_INCOMPLETE` unconditionally (C §3.4).*
