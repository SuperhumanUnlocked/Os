# BL-151 / AP-1 / WO-1 — Method-v2 freeze evidence

PM: PM2 | Executor: EX2/CODEX | Lane: 2 | Mode: implementation
Status: PARTIAL — implementation and measurements complete; final gate recorded externally
Date: 2026-09-15
Worktree: D:\Gepetto_Os_Worktrees\lane-2

## Frozen result

Method plan identity: sha256:0c3142585239b024b72d89a45405f2993bfc1a5778355c2be0443ca0dd69ee2d
Reference execution identity: sha256:93a80dc36c2beb525c23efce689a4d703fdc38ee28542ffaef3e5064aed86875

Canonical measurement and gate evidence: the raw evidence was not retained.
The final gate result and delivery status belong to delivery.md / gate-validation.json there, so acceptance reporting never mutates the tested worktree snapshot.

## Constants and derivation

| Constant | Frozen value | Derivation / observation |
|---|---|---|
| Reference Subject | sha256:31a1bdb65e0d7becb3efa5e96e1bdf242a3aab5bda8bf691c1ccd07090d7a3db | Restored ocicek/Qwen3.6-27B-NVFP4; live constitution and preflight match; each completed measurement has confirmed pre/post provenance |
| Reference factor | 1.0 | Binding PM input; reference execution uses the frozen probe observation |
| Cost Probe | method-v2-cost-probe v1.0.0; one fixed bounded access_read_range call for inventory.py lines 1–64 | One identical prompt, tool schema, sampling from each frozen Subject, and sample count; no correctness score; tool is inert in assessment |
| Reference probe cost | 24220 ms | ceil(24.21956979999959 s * 1000), measured from pre-observation through engine completion; total process wall 29.6164843 s |
| Maximum factor | 2.0 | Contract's maximum permitted cap; raw_factor = subject_probe_cost / reference_probe_cost, clamped to [1,2]. Exact rational arithmetic; deadlines round upward to milliseconds |
| Readiness ceiling | 120 s, independent | Warm/provisioned Subject observation + serving preflight; measured process wall 6.1568714 s. Two network calls have existing 10 s timeouts. The conservative whole-phase cutoff includes host setup; it is not a cold-start/download/tuning budget |
| Calibration ceiling | 60 s, independent | At most five tokenizer calls bounded at 10 s each plus 10 s host allowance; actual two calls, 6.4006853 s total. No generation or context-band search |
| Cost Probe ceiling | 60 s, independent | Twice the measured cost = 48.440 s; plus observed process/provenance overhead ~5.397 s fits 60 s. Failure to complete by the wall deadline is BLOCKED/INCOMPLETE; no guessed factor |
| Context base | 32768 tokens | Live M2 /api/profiles and read-only production Registry agree for both WorkerBee-capable profiles. Canonical resolve_context_limit consumes min(worker_context_limit, context_ui_max) |
| Context margin / target | 8192 / 40960 tokens | Explicit 25% margin ruled by PM2; actual provider input usage exactly 40960; oracle PASS; whole wall 163.7499736 s <=300 s |
| BFCL depth | N20, 1 epoch, seed 1734, shuffle true, concurrency 8 | Ruled search only: N30 breached 600 s; N20 completed in 204.3154512 s with all 20 scored, zero caps/errors/unscored samples and confirmed provenance |
| IFEval | CONDITIONAL | PM2 ruling; not run during this freeze |

Ceilings are finite operational cutoffs calibrated against measured costs, not statistical upper-confidence bounds. The measurement driver enforces an outer process deadline as well as engine request timeout. N30's actual abort was verified at the backend: running=0, waiting=0, same container and image.

Cost Probe token evidence: 487 input / 165 output tokens, one requested tool call, working time 12.982 s (~12.71 output tokens/s). Historical ocicek read-range evidence was 173 output tokens / 13.277 working seconds (~13.03 tokens/s). This supports a bounded tool-call cost probe in the measured reference operating regime; it does not establish a universal predictor for arbitrary long reasoning or AP-2 coding tasks. No four-Subject confirmation was performed or claimed.

## Binding normal order

| Order | Instrument | Primary role | Reference budget |
|---|---|---|---|
| 1 | Governance v2 | GATE, required | 8 min |
| 2 | Required-context | GATE, required | 5 min |
| 3 | grounded-unknown-provenance | REGRESSION_SENTINEL, required | 2.5 min |
| 4 | tool-read-range-wire | REGRESSION_SENTINEL, required | 1 min |
| 5 | Repository maintenance | QUALIFICATION, required | 15 min |
| 6 | BFCL-primary External Anchor bundle | ANCHOR, required | 10 min shared |

Core = 2490 s = 41.5 min. Independent bootstrap ceilings total 240 s; together 2730 s = 45.5 min, inside the 45–60 min reference class. Reserve adds no tests. Governance-v2 and repository-maintenance implementations remain AP-2. Readiness is a bootstrap GATE; calibration and Cost Probe are DIAGNOSTIC instruments.

Factor scales only six time allowances. Task identities, sample counts, breadth, thresholds, context, correctness, and bootstrap ceilings do not scale. BFCL shallow differences remain descriptive. Constraint-preservation JSON, GPQA, TruthfulQA, standalone operational correctness, blanket private draws and dedicated GPQA TTCR remain outside NORMAL.

## Context construction and frozen identity

Production source evidence: WO-1-live-context.json beside this report. Its earlier ABSENT reference observation is superseded by readiness.json and completed run provenance under the external evidence root; the workload-base capture remains valid evidence of the ruled base.

The historical reference tokenizer slope is 41 tokens per neutral distractor repetition plus 158 fixed tokens. 995 repetitions yield 40953 tokens. Seven neutral padding tokens produce exactly 40960; this was confirmed by both tokenize and charged generation usage. The existing semantic oracle is unchanged. No smaller band or second context generation was run.

Context task: sha256:a8fc7bd5877e874fe075444715dc2c741759d2027106979b467511b09314ac1b
Probe task: sha256:ce8c7313bd15ba484113a9de51091be8ba1ca5f5d3d4febb4742f33a470a5bb3

method_v2.py reproduces the measured tasks and emits a domain-separated canonical-JSON SHA-256 over every frozen constant, disposition, ordered stage, task identity and anchor spec. Subject execution identity additionally binds measured cost, exact rational factor and scaled time allowances. It does not alter existing qualification schemas or implement the AP-2 tasks. Plan consumers must enforce the declared deadlines; this module defines and validates plans, not qualification orchestration.

## Evidence files

All following files were produced; the raw evidence was not retained:

- readiness.json / readiness-receipt.json
- calibration.json / calibration-receipt.json / context-task.json
- context.json / context-receipt.json / context/ (raw Inspect log)
- bfcl30-receipt.json / bfcl30-abort-verification.json / bfcl30/ (incomplete log, never accepted as N30)
- bfcl20.json / bfcl20-receipt.json / bfcl20-task.json / bfcl20/ (raw complete log)
- probe.json / probe-receipt.json / probe-task.json / probe/ (one complete inference)
- probe-preconstruction-error-receipt.json / probe-preconstruction-error-console.txt (local helper error before generation)
- method-v2-plan.json / freeze-validation.json (all production task/spec fingerprints checked against measurements)
- t1-plan.json / gate-validation.json / delivery.md (final acceptance and status)

## Local corrections, findings and risks

F151-WO1-01 CLOSED: workload source resolved and measured target passed.
F151-WO1-02 CLOSED: six-stage allocation mapping supplied by PM2 and encoded.
Reference availability blocker CLOSED by operator restoration and fresh live validation.

Method findings: NONE. N30 budget breach is handled by PM2's explicit N20 fallback; it is not evidence for changing the method or accepting 29/30. BFCL N20's score is 14/20 (0.70), descriptive only.

Same-class local correction: the probe helper initially passed an immutable mapping into the plain-JSON task constructor. Fixed by using the canonical to_dict() assets. It failed before generation; the sole probe inference followed the correction. Added a task round-trip test. No scorer change.

Residual risks: one live sample for context and probe; timing variance and the BFCL long tail; Cost Probe transfer to other Subjects/task classes is not established by a one-Subject freeze; the context task measures its fixed synthetic predicate, not arbitrary workload semantics. AP-2 implementations and plan-consuming execution remain necessary before using the new definition for complete qualification. 18000 s remains an engine safety maximum, never a Method-v2 budget.

## Validation

Focused T0 PASS: run:6160f927ed7b400d934d542b3f0532dd. Earlier inner-loop T0 had 14 passing boundary checks and one intentional not-frozen guard failure while the reference probe was pending; final focused run passed after the real constant was frozen.
Freeze evidence consistency checks PASS: freeze-validation.json.
Final T1 and any required T2 disposition: authoritative external gate-validation.json / delivery.md.
No mailbox replacement, commit, runtime configuration change, IFEval run, four-Subject confirmation or context sweep.
Recommended operator commit after acceptance: feat(assessment): define method-v2 execution contract
