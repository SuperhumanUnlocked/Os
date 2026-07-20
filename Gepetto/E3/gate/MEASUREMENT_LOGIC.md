# Gepetto Assessment Measurement Logic (assessment-contract v1)

**Version:** v1.1 — **FROZEN as `assessment-contract@v1`** (G2 2026-07-19; Triangle: 2× ChatGPT + Gemini). v1.1 amendment 2026-07-19 (operator): ownership nouns neutralized — the Assessment Center is an **E³ resident** (candidate qualification), Epoptis's charter = operational observation of production/legacy. Measurement semantics unchanged (see J4); physical relocation of this document to the E³ tree happens with BL-052A Stage 1.
**Nature:** Normative document of the Assessment Center. Defines the MEASUREMENT LOGIC only: what is measured, how it is scored, what a result means. Contains NO implementation, placement, or ownership decisions — those live in the BL-052A Integration Requirements / concept.
**Rule IDs stable for reference/audit.**

---

## A — Identities

| ID | Rule |
|---|---|
| A1 | `subject_id` = model revision + artifact/quant + runtime image digest + execution mode + parser/constrained-output backend + startup profile hash + device. Tested is always a subject, never "a model". |
| A2 | `campaign_id` = subject_id + suite version + capability pack + sampling regime. |
| A3 | `run_spec_id` = campaign_id + task_id@version + trial index + seed + controlled runtime params (timestamp-independent planned trial). |
| A4 | `run_event_id` = run_spec_id + attempt/timestamp (UUID acceptable). One spec may have multiple events (attempt 1 INVALID → attempt 2 VALID); events reference their spec. |
| A5 | `qualification_id` = subject_id + qualification_plan_version + assessment_contract_version. References ALL campaign_ids required by the plan (core packs, both sampling regimes, reliability sentinels, performance, holdout) plus their completeness status. L5's `qualification_evidence_complete` is determined against this bundle, never by implicit queries. |
| A6 | Results bind to run_event_id; aggregations name their campaign; cross-subject claims name subjects; qualification claims name the qualification_id. |
| A7 | Platform axis settled: results per device; cross-device numbers = characterization, never ranking; role fit = characterization dimension. |

## B — Two Cycles

| ID | Rule |
|---|---|
| B1 | **Calibration Cycle** may change: runtime flags, memory fraction, context cap, KV dtype, batching, parser, structured-output backend, sampling, spec-decode, compat options. Uses ONLY Boot + Calibration Set. Never sees Evaluation/Holdout. |
| B2 | Calibration output: frozen assessment profile + profile hash + parameter-rationale reference. Calibration evidence (runs, sweeps, traces, measurements) stays in the **assessment evidence store** (owner: Integration doc), never in the production DB. |
| B3 | **Qualification Cycle:** runtime profile, system prompt, tool schema, task versions, sampling params immutable. Failures diagnosed, never repaired in-campaign. Any change ⇒ new profile/campaign ID + restart of affected layers. |

## C — Run Validity (axis 1) vs. Assessment Outcome (axis 2)

| ID | Rule |
|---|---|
| C1 | Every run passes the validity gate first. `run_validity ∈ {VALID, INVALID, ABORTED}`. |
| C2 | `invalid_reason ∈ {HARNESS_DEFECT, MANIFEST_MISMATCH, PROFILE_MISMATCH, FOREIGN_LOAD, DEVICE_PRECONDITION, BACKEND_SUBSTITUTION, TELEMETRY_INCOMPLETE, FIXTURE_INVALID, UNCONTROLLED_RESTART}`. Triggers: loaded revision ≠ manifest · active parser ≠ requested · silent kernel/backend substitution · digest mismatch · unintended warm state · foreign resource load · thermal/memory precondition violated at start (DEVICE_PRECONDITION) · harness truncation · unplanned restart. |
| C3 | INVALID/ABORTED runs: retained as evidence, excluded from all capability/reliability statistics. INVALID is never a model failure. |
| C4 | VALID runs receive `assessment_outcome ∈ {PASS, FAIL, INDETERMINATE}`. FAIL carries exactly one primary `failure_class ∈ {API_PROTOCOL, STREAMING, PARSER, SCHEMA, TOOL_SELECTION, TOOL_ARGUMENT, TOOL_EXECUTION, CHAIN_CONTROL, CONTEXT_UTILIZATION, UNSUPPORTED_CLAIM, CODE_EXECUTION, RESOURCE_LIMIT, TIMEOUT, OOM, RUNTIME_START, MODEL_LOAD}` (secondary classes attachable). INDETERMINATE carries `indeterminate_reason ∈ {JUDGE_DISAGREEMENT, AMBIGUOUS_GROUND_TRUTH, INSUFFICIENT_EVIDENCE, OPERATOR_REVIEW_REQUIRED}` — an undecidable judge finding is never a FAIL. |
| C5 | Active backend + parser must be confirmed from runtime initialization evidence, not from API metadata alone. (Implementation: Integration doc.) |

## D — Qualification Layers

| Layer | Question | Tests (compact) | Kill rule | Budget |
|---|---|---|---|---|
| **L0 Feasibility** | Loads and observable correctly? | container start · model load · model+tokenizer identity · endpoint+streaming readiness · active parser+backend (C5) · declared-vs-observed ctx · startup duration · idle memory · minimum completion · clean shutdown+restart | hard failure stops subject until new profile | 1 canonical valid run; anomalies repeated once; no capability score |
| **L1 Contract Admission** | Obeys Gepetto's technical contracts? | OpenAI req/resp semantics · streaming termination · finish reasons · timeout+cancellation · max-output enforcement · JSON syntax+schema · basic tool selection+arguments · no-tool-when-none · nonexistent-tool refusal · tool-error handling · reasoning-content separation · basic DE+EN comprehension | versioned gate rule (D-L1) | critical cases ≥3 valid runs; deterministic only; no judge |
| **L2 Capability** | What can it do? | 8 Core Packs: Tool Use · Code · Reasoning · Evidence · Context · Language · Structured Output · Instruction Control; identical Core Pack for all shortlisted subjects; extended packs for survivors/strategic only | pack floors per catalog | breadth over repetition (D-L2) |
| **L3 Reliability** | Survives repetition + perturbation? | perturbations: wording · DE↔EN · reordered-equivalent schemas · irrelevant/conflicting context · delayed tool responses · recoverable errors · permission denials · missing params · duplicate results · partial state · long chains · position changes · restart-between-turns | **empirical full-chain success floor on sentinel trials** (D-L3) | adaptive budget (D-L3) |
| **L4 Efficiency** | What does it cost? | Mode A runtime-native bench (wrapped); Mode B workload perf: cold start · warm single · burst 2/4 · long ctx · tool-schema load · sustained chain. Metrics: startup, TTFT, ITL, e2e duration, tokens, decode t/s, throughput, queue delay, peak+steady memory, host RAM + UMA watch, KV growth, OOM/evictions, errors | outside platform envelope | fixed grid, warm-up excluded, 3 measured runs; cold/warm never merged |
| **L5 Production Qualification** | Evidence bundle complete for operator decision? | starts from generated profile · reproduces profile hash · exposes expected runtime/parser/backend · survives start/stop cycles · passes contract sentinel + operational set · stays in headroom · complete traces/manifests · fails visibly · recovers after runtime+tool errors · reproduces after clean restart | evidence incomplete (vs. qualification_id bundle, A5) | scenario-based |

**D-L1:** every L1 failure is classified immediately; progression decided by a **versioned gate rule** on (failure class × severity × reproducibility); classification alone never blocks. Anchors: invented tool ⇒ block after reproducible confirmation · invalid stream termination ⇒ immediate · one-off wrong optional field ⇒ repeat+threshold · slight DE imprecision ⇒ no L1 block, L2 characterization. Full matrix authored in BL-052A under this rule.
**D-L2:** *L2 breadth comes from multiple distinct tasks; L3 depth comes from repeated and perturbed trials.* Packs contain enough independent tasks that no single-shot result determines characterization; task repetition may start at 1 for noncritical tasks.
**D-L3:** A sentinel chain passes only when the configured number of complete end-to-end trials succeeds per the versioned gate rule. **No chain probability is ever derived from step probabilities.** Adaptive budget: noncritical 1 run (repeat on any failure, latency beyond bound, or any INDETERMINATE outcome) · critical deterministic contract ≥3 · critical chain ≥5 · finalist sentinel ≥10 · close finalist decisions extend only discriminating scenarios · two reproducible hard failures early ⇒ stop and classify.
**D-L4:** cross-model operational comparison additionally uses time-to-valid-task-completion; a faster invalid answer is not performance. Readiness waits are decoupled from test timeouts and budgeted per subject.
**D-L5:** ProArt subjects reach `production-qualified` at most (activation = BL-036). Emits `qualification_evidence_complete`, `threshold_results`, `known_limits`; never `approved_for_production`. PRP spikes remain outside all layers, never portfolio evidence.

## E — Test Sets, Provenance, Refresh, Qualification Status

| ID | Rule |
|---|---|
| E1 | Five partitions: Boot (tuning: yes) · Calibration (yes) · Evaluation (**no**) · Holdout (**no**) · Regression Sentinels (fixed rerun set). No task in two partitions; membership recorded. |
| E2 | `task_id@vN`; any change to prompt/tools/schema/scoring ⇒ new version; results never mixed across versions; catalog frozen per campaign (`catalog@vN`). |
| E3 | Origin: `PRIVATE_OPERATIONAL` · `PUBLIC_DERIVED` · `PUBLIC_VERBATIM`. Only PRIVATE_OPERATIONAL is decisive for production fit. PUBLIC_DERIVED = reference set. PUBLIC_VERBATIM = sanity anchor, labeled `public_reference_result`, strictly separate from `private_gepetto_result`. |
| E4 | Refresh event-driven (exposure during tuning · prompt iteration against a task · workflow change · loss of discrimination · plausible containment in new model generation · unrepresented failure class · obsolescence). Historical versions immutable. |
| E5 | catalog-v0 results = immutable archival observations, marked `LEGACY_COMPARABLE / LEGACY_PARTIAL_PROVENANCE / LEGACY_ARCHIVAL_ONLY`; never qualification evidence for v1 subjects. |
| E6 | `qualification_status ∈ {UNASSESSED, IN_PROGRESS, EVIDENCE_COMPLETE, STALE, INVALIDATED}`. Qualification-relevant change without green Regression Sentinels ⇒ **STALE** (never erased to UNASSESSED); proven manifest/harness defect in the original campaign ⇒ INVALIDATED. Qualification-relevant changes: model revision/quantization · runtime image · parser · profile · system prompt · tool schema · assessment code · driver/CUDA/kernel where relevant. |

## F — Scoring

| ID | Rule |
|---|---|
| F1 | Tool calling — eight levels: Selection · Syntax · Arguments · Execution · State · Chain · Efficiency · Safety. Names+identifiers exact; arguments schema-aware structural, numeric tolerance only where semantically valid; NO fuzzy matching for paths, IDs, enums, security-relevant fields. |
| F2 | Simulators score **state transitions**, not expected strings: a call is correct iff the mock environment reaches the correct state and returns the correct follow-up object, independent of valid syntactic variants. |
| F3 | Code — C1 isolated (unit tests, malformed input) · C2 frozen mini-repos (hidden regression tests, patching, correction after failure) · C3 Gepetto-like operational repos (invariants, tool-mediated access, no historical solutions). Score: tests pass + required behavior + no regression; secondary observations never override. |
| F4 | Context — two curves: absolute bands (4k→8k→16k→32k→higher where relevant) AND relative bands (25/50/75/90% of qualified cap). Per band: correctness, evidence use, unsupported claims, latency, memory, tool-call quality, degradation. Record document bytes AND model-tokenized length. No single max-context number; useful limit = where quality/cost crosses the accepted boundary. |
| F5 | Language — paired independently-authored DE/EN scenarios (never translations), incl. German instruction + English tool names/schemas, mixed-language code+docs, ambiguous compounds, identifier preservation. Primary score = task outcome + contract compliance; language quality = separate semantic observation; no BLEU/ROUGE. |
| F6 | Structured output: guided AND unguided = separate results. |
| F7 | Judge policy: deterministic wherever possible; one pinned primary judge for genuinely semantic criteria; structured rubric (criterion · cited candidate evidence · categorical label · uncertainty); labels Unsupported/Materially Incorrect/Partially Supported/Fully Supported/Indeterminate; no pseudo-numerics. Second cross-family judge only for borderline/disagreement/finalists/random audit; unresolved ⇒ operator (outcome INDETERMINATE, reason OPERATOR_REVIEW_REQUIRED). Judges never decide deterministic correctness, never override deterministic results, never merge numerically with measurements. Judge identity/version/prompt/rubric/output = run evidence. |
| F8 | Judge data boundary: externalizable-classified data only, mandatory redaction; no private repo content, secrets, personal data, unrestricted traces. Non-externalizable ⇒ local judge or operator. (Routing/governance mechanics: Integration doc.) |
| F9 | Sampling — two regimes, results separate: canonical comparison (low/deterministic, fixed) and production (intended production/vendor-recommended, identical across trials). Neither substitutes for the other. Seeds recorded where supported; never bit-determinism proof. |

## G — Statistics & Reporting

| ID | Rule |
|---|---|
| G1 | Chain reliability measured empirically on full chains; never computed from step probabilities. |
| G2 | Numerator + denominator next to every rate/CI (`4/5, rate 0.80, Wilson 95% CI …`). Small-n intervals = descriptive evidence, not population guarantees. |
| G3 | Reliability reporting: empirical task success rate · full-chain success rate · failure-class distribution · Wilson CI · perturbation sensitivity · worst observed failure. |
| G4 | pass@k only where multi-attempt + external verifier is operationally realistic (code with tests). |

## H — Result Model & Manifest Semantics

| ID | Rule |
|---|---|
| H1 | No composite score. Per subject: contract · capability · reliability · efficiency · context curves · language · failure distribution · known limits · evidence completeness. Comparison: hard gates, side-by-side vectors, Pareto per platform, operator priorities at W10. |
| H2 | Manifest per run (emission mechanics: Integration doc). Minimum fields: expanded subject_id · device state at start · request params (regime+values, ctx limits, guided mode) · task_id@version + partition + origin class + suite version + pack · layer · run_spec_id + run_event_id + attempt + seed · timestamps (queue/start/first-token/end) · confirmed active backend+parser · run_validity + invalid_reason · assessment_outcome + failure_class/indeterminate_reason · measured metrics · `judged_*` separate · evidence refs · harness commit + assessment-code version · qualification_id where applicable. |
| H3 | The central LLM DB / Registry stores ONLY: selected structured profile, profile hash, model/runtime identity, stable references to assessment evidence, and the operator decision record. Run manifests, traces, measurements, campaign summaries, and assessment results remain exclusively in the assessment evidence store (owner: Integration doc). |

## J — Freeze & Versioning

| ID | Rule |
|---|---|
| J1 | **Frozen 2026-07-19** by operator approval as `assessment-contract@v1`; operator special requirements attach to the integration side (BL-052A). Task instances are authored under this contract. |
| J2 | PRP outcomes may adjust subject flags/backends, never this contract. Contract change ⇒ v2; results never mixed. |
| J3 | v1 scope: identities incl. qualification_id · spec/event split · immutable manifests · two-axis validity gate · calibration/qualification separation · L0+L1 hard gates · private Core Evaluation Set · state-transition tool validators · C1+C2 code execution · dual context curves · DE+EN tasks · adaptive repetition · runtime-native perf wrappers · typed outcome semantics · qualification_status lifecycle · vector summaries · complete evidence bundles. Deferred: large public catalogs · permanent multi-judge panels · automated rotation · metrics warehouse · auto-recommendations · auto-parameter-optimization · auto-promotion · full SWE-bench · composite leaderboards. |
| J4 | **Change note v1.0→v1.1 (2026-07-19):** ownership nouns "Epoptis-owned" removed from B2/H3, header, and TITLE ("Epoptis Assessment…" → "Gepetto Assessment…") — boundary leak of integration content into the measurement doc, surfaced by the operator's E³ placement decision. Zero measurement-semantic change; therefore v1.1, not v2. Triangle notified via BL-052A concept review. |
