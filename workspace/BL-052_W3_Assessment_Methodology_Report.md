# BL-052 W3 — External Assessment Methodology Report

**Version:** v1.0 (persisted companion of `Z_Archiv/workspace_bl052/workspace/BL-052_Baseline_IST_Before_Assessment.md`)
**Date:** 2026-07-19
**Sources:** R3-P (Perplexity), R3-X (Grok), R3-G (Gemini) on Research Brief R3. Unlike W1/W2, the three sources show **strong convergence** — divergences are design choices (flagged §8), not empirical conflicts; no probes required.
**Feeds:** W4 Assessment Contract (Triangle-mandatory) → BL-052A Epoptis refactor concept (W7).

---

## 1. Framework verdict (Q6) — the structural decision

**Consensus: EXTEND the own harness (Epoptis); do NOT adopt lm-evaluation-harness/lighteval/HELM as core.** Reason, unanimous: every major framework assumes *the model* is the test subject; none natively carries per-combination provenance (runtime version, container digest, parser, flags, device) as a first-class result dimension — our I1 requirement. Retrofitting provenance into a foreign harness costs more than extending Epoptis, which already produces JSONL traces.
**Hybrid element (P+X):** harvest task *data* from public benchmarks where licensed (BFCL tool-call cases, IFEval instruction patterns) as raw material for own versioned tasks — adopt datasets, not harnesses. **Sanity-check element (G):** occasional lm-eval runs on a public benchmark solely to verify our numbers aren't systematically insane; never as portfolio evidence.

## 2. Category map (Q1) — what proves what

| Category | Current field standard | Proves | Blind spots | Transfer to Gepetto |
|---|---|---|---|---|
| Agent/tool-use | BFCL-class (single/multi/parallel/irrelevance), tau-bench-class (multi-turn, pass^k) | schema-correct invocation; chain control; irrelevance resistance | contamination on public sets; single-turn ≠ chain competence | YES — core; harvest BFCL patterns + own multi-step chains against real Gepetto tools |
| Instruction following | IFEval-class (verifiable constraints) | deterministic compliance with checkable constraints | narrow constraint types | YES — cheap deterministic layer |
| Structured output | JSON-schema validation, xgrammar-era constrained decoding tests | parseability under schema; runtime-parser interplay | guided decoding can mask model weakness — test both guided AND unguided | YES — both modes, per combination |
| Code | HumanEval-class saturated/burned; SWE-bench-class = agentic standard, but heavy | execution-verified correctness | repo-scale harness cost; contamination on classics | PARTIAL — own execution-based tasks (small, sandboxed); no SWE-bench clone |
| Reasoning | public sets (MMLU/GSM8K/…) considered burned | — | contamination; memorization vs. reasoning | via private tasks only |
| Long-context | NIAH considered weak/saturated; RULER/NoLiMa-class (multi-fact, aggregation, distraction, semantic non-literal match) | genuine context *utilization* | synthetic; position effects | YES — multi-fact + distractor tasks at graded lengths inside per-combination ctx envelope |
| Hallucination/faithfulness | grounded-QA with refusal options; evidence-citation checks | evidence discipline; negative honesty | judge dependence for free text | YES — maps to our evidence-discipline dimension |
| German | **no credible off-the-shelf German agentic benchmark exists** (consensus) | — | translation artifacts in translated sets | **build DE task twins:** parallel DE/EN versions of the same private tasks → delta per combination |

## 3. Contamination + private set (Q2)

Public classics = burned (assume training exposure). **Strongest unanimous recommendation of the round: build the private Gepetto task set from real operational tasks** (tool chains against S1/S2/M², doc refactors, code tasks, DB work). Design rules: version every task (task-id + version, results bind to both) · calibration/evaluation/holdout split (= our I3, independently confirmed) · refresh cadence: retire/replace a slice per campaign cycle · perturbation twins (paraphrased variants) to detect memorization-style brittleness · leakage discipline: eval tasks never appear in non-eval interactions with candidate models · canary strings optional. Private-set weakness (named honestly by all three): no external comparability — accepted; public sanity-check covers it.

## 4. Scoring decision table (Q3)

| Output type | Method | Conditions |
|---|---|---|
| Tool call | **AST/semantic match as standard** (name exact; args structurally compared, order-insensitive, type-aware); **execution-based where side-effect-free/sandboxed** (mock endpoints for state-changing tools) | exact string match = too brittle (consensus); log raw call for audit |
| Structured output | schema validation + semantic field checks | test guided AND unguided modes |
| Code | execution against tests (sandboxed) | deterministic; timeout budget |
| Constraint following | deterministic checkers (IFEval-style) | — |
| Free text / reasoning quality | **judge-model with rubric** — only where determinism impossible | judge = pinned versioned combination itself; temp 0; position-swap on comparisons; verbosity-bias control; never same model/family as candidate; judge scores stored as `judged_*`, never mixed with measured metrics (= I2-adjacent) |
| Evidence/citation claims | existence + reference validation (deterministic) | — |

## 5. Reliability recipe (Q4)

**pass^k as the agent-reliability metric** (k consecutive/independent successes; tau-bench semantics) for tool-chain tasks — pass@1 alone overstates reliability. Repetitions: **n≥5 per test for reliability claims** (P: 5–10; X/G: k=5 pass^k) — L3 layer; L1/L2 may run n=1–3 for triage with explicit "provisional" flag. Report **distributions, not means** (success rate + variance; latency percentiles). Sampling: test at **production/vendor-recommended settings** as primary (greedy only as secondary determinism check — modern reasoning models degrade at temp 0, consensus nuance); pin all sampling params in the manifest; seeds where runtime supports (vLLM seed support noted; determinism still not guaranteed → repetitions stay mandatory). Prompt-sensitivity: perturbation variants on a task subsample per combination.

## 6. Perf/resource recipe (Q5) — adopt-vs-build: ADOPT

**Adopt runtime bench tooling** (`vllm bench serve`, genai-perf, sglang bench) for load generation — do not rebuild; wrap results into our manifests. Conventions (consensus): exclude warm-up (first request + n warm iterations) · TTFT measured streaming (first token event) · fixed prompt/output length grid per test id · tokenizer normalization: count in the *candidate's own* tokens AND report chars/sec for cross-model comparability · regimes: single-user latency + small-burst concurrency (our real profile), no cloud-scale load tests · memory: peak + steady sampling via nvidia-smi/DCGM; **on UMA additionally system-level memory watch** (the freeze mode lives outside GPU counters) · perf numbers are per-combination facts, never cross-device "rankings" (per-device characterization only — BV-3-compatible).

## 7. Parameter-derivation practice (Q7)

Field practice matches our design: **calibration tasks ≠ evaluation tasks** (I3 confirmed as standard); tune on calibration set → freeze profile → evaluate frozen → holdout for final confidence. Profile provenance records which calibration evidence produced each parameter. **Regression pack:** small fixed suite (smoke + a quality slice + perf baseline) re-run after ANY runtime/container upgrade — upgrade without regression pass = unassessed combination again. This regression pack is the later automation seed (operator far-goal).

## 8. Design choices left open for W4/Triangle (divergences, not conflicts)

D1: repetition budget exact values (n=5 vs 5–10; per-layer differentiation). · D2: greedy secondary check — always or spot-sample. · D3: harvest scope from public sets (BFCL/IFEval data: how much, which license notes). · D4: judge model choice + where it runs (must itself be a pinned combination; candidate-family exclusion rule makes this non-trivial with a Qwen-heavy shortlist). · D5: DE/EN twin coverage (all tasks or a defined subset). · D6: public sanity-check benchmark choice + cadence.

## 9. Top-10 principles (synthesized from all three sources)

1. Test combinations, not models (provenance in every result row). 2. Deterministic-first; judges last resort, flagged, bias-controlled. 3. Private operational tasks over burned public benchmarks; version everything. 4. pass^k + distributions for reliability; single runs prove nothing. 5. Calibration/evaluation/holdout separation — never tune on the eval set. 6. Cheap layers kill early; expensive layers only for survivors. 7. Test at production sampling settings; pin every parameter in the manifest. 8. Guided and unguided structured output are different capabilities — test both. 9. Perf via adopted runtime tooling under fixed conventions; UMA needs system-level memory watch. 10. Every runtime upgrade re-earns trust through the regression pack.
