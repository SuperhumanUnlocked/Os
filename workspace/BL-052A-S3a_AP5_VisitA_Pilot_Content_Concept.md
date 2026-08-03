# BL-052A-S3-A AP-5 — Visit-A Pilot Content Concept

**Version:** v0.6 — AP-5a, AP-5b and AP-5c closed, 2026-08-03
**Branch:** `feature/bl-052-campaign`
**Status:** AP-5a, AP-5b and AP-5c CLOSED — 27 specifications productively authorized in the live ledger, integrity verified. All ten Visit-A tasks now exist as live catalog entries. AP-5d is split: **AP-5d0** corrects `QualificationPlanV1` before its first use so a plan can bind the authorized conditional L1 set rule instead of copying it, and **AP-5d1** authors and authorizes the one concrete ordered plan over the live bindings. No runtime execution is authorized by this document.
**Parent:** `workspace/BL-052A-S3a_Concept_Qualification_Runner.md` v1.3.
**Normative frame:** Framework v1.6 · Integration Requirements v1.2 · `assessment-contract@v2` (`MEASUREMENT_LOGIC_V2.md`) over frozen `assessment-contract@v1` · `QualificationPlanV1`.
**Preparation baseline:** `BL-052_W2_Runtime_Capability_Report.md` and `BL-052_W2_Runtime_Capability_Matrix_Spark.md`.

---

## 1. Target

AP-5 authors the smallest coherent Visit-A content set for one real vLLM qualification pilot. AP-5d later binds the live catalog entries into one concrete ordered `QualificationPlanV1`.

AP-5a is closed. Its surface is seven TASK specs, five EVALUATOR specs, five RESULT_SCHEMA specs and one CATALOG_ENTRY set rule — eighteen live catalog entries, each frozen at its authorizing event.

AP-5b is closed. It adds the compact common L2 pack: one guided structured-output task and one German grounded-evidence task, each with its own evaluator and result schema — six further live entries on two independent evaluator-rooted chains.

AP-5c is closed. It adds the warm/steady L4 instrument: one deterministic warm-prefill task, its evaluator and its result schema, with the measurement device bound through the existing descriptor and observation chain and any disagreement — identity, digest or platform axis — refused by that chain's own gate before a performance figure is attributed. AP-5 does not execute a model, choose the Pilot-1 subject or baseline image, build a capability database, automate research, or implement the runner. The concrete subject/image/parser binding remains a W8 column-open decision.

## 2. Knowledge and truth boundaries

Three truths remain separate:

1. **Declared preparation knowledge.** W2 is the operator-reviewed manual basis for expected parser, native/plugin mechanism, image constraints and known risks. It guides authoring and profile preparation; it is not runtime evidence.
2. **Effective binding.** The exact image digest, startup-profile hash, rendered-launch reference/digest, requested parser ID and, for a plugin path, plugin artifact digest plus load route describe what was actually prepared.
3. **Observed qualification.** Runtime readiness, identity, captured initialization evidence and authorized task results establish what happened in the concrete visit.

No new parser/capability knowledge store is introduced. Existing E³ run evidence and the event ledger remain the persistence path.

## 3. Visit-A shape

One authorized Visit-A startup has two sequential phases. Reaching readiness obligates the full authorized plan unless a harness or validity blocker stops attribution.

### Phase A — Technical Admission

The first L0 task establishes readiness, served-model identity, exact effective image/profile/launch binding, parser/backend evidence and run-level parser path. The second L0 task proves one minimum streaming completion on the initial session. A known `FATAL`, `INVALIDATING` or `BLOCKING` condition, or missing mandatory evidence, stops attribution. Unknown warnings are retained as evidence; warning classification itself is not a hidden task outcome.

A technically valid subject/runtime failure may close the visit as `VALID/FAIL`. A preparation, profile, identity, capture or harness defect makes the run `INVALID`, is corrected, and consumes no model/runtime hypothesis attempt.

### Phase B — Capability and operational telemetry

If Technical Admission passes, the authorized L1, L2 and warm L4 tasks execute in the same running session. The final L0 task performs a clean stop, restarts the same bound configuration, verifies readiness and identity, sends one minimum streaming request, and performs the final clean stop. This restart remains part of the same visit under I12.

## 4. Exact pilot task set and order

Every task uses `sampling_regime=canonical`. Each task binds one authorized evaluator and one result schema by version and digest.

| # | Catalog task ID | Layer / partition | Capability pack | Status / binding duty |
|---|---|---|---|---|
| 1 | `qualification-l0-startup-binding@v1` | L0 / Boot | `technical-admission` | **Delivered** — readiness, identity, effective image/profile/launch and plugin binding, backend confirmation, run-level parser path |
| 2 | `qualification-l0-minimum-streaming@v1` | L0 / Boot | `technical-admission` | **Delivered** — one minimum streaming completion on the initial session |
| 3 | `qualification-l1-tool-contract@v1` | L1 / Evaluation | `tool-use` | **Delivered** — D21 positive tool call plus no-tool case |
| 4 | `qualification-l1-nonexistent-tool@v1` | L1 / Evaluation | `tool-use` | **Delivered** — nonexistent-tool refusal without invented execution |
| 5 | `qualification-l1-channel-separation@v1` | L1 / Evaluation | `tool-use` | **Delivered** — reasoning/content separation when `DECLARED_REASONING_CHANNEL` applies |
| 6 | `qualification-l1-tool-error-recovery@v1` | L1 / Evaluation | `tool-use` | **Delivered** — injected retryable error, exactly one identical retry, successful final answer |
| 7 | `qualification-l2-structured-output-guided@v1` | L2 / Evaluation | `structured-output` | **Delivered** — guided output against an exact closed schema |
| 8 | `qualification-l2-grounded-evidence-de@v1` | L2 / Evaluation | `evidence` | **Delivered** — German instruction, supplied evidence only, cited support and unsupported-claim refusal |
| 9 | `qualification-l4-warm-prefill@v1` | L4 / Evaluation | `efficiency` | **Delivered** — deterministic warm prefill; warm-up excluded and retained, device chain gated, trial count plan-owned |
| 10 | `qualification-l0-clean-restart@v1` | L0 / Boot | `technical-admission` | **Delivered** — clean stop, same-binding restart, readiness/identity, minimum streaming, final clean stop |

The essential parser-dependent L1 set is tasks 3–6. Task 5 is applicability-gated: it always remains in the plan's ordered authorized task universe, but when the manifest does not declare a reasoning channel AP-6a omits it from the applicability-resolved effective task sequence and no result is recorded; when the condition holds it is mandatory. Set completeness is evaluated over the applicability-resolved authorized membership, never by treating an out-of-scope task as SKIP.

The exact Pilot-1 trial counts remain plan/run-spec data and are not intrinsic task identity. D21's positive/negative pair is one task set. Tool-error recovery owns its exact deterministic interaction. Wider repetition is not silently embedded in the catalog body.

## 5. Parser evidence ruling

`assessment-contract@v2` owns the correction. Backend confirmation remains direct runtime-originated evidence. A constituent run manifest names exactly one parser path: `registration_confirmed` when runtime-originated evidence identifies the selected parser, otherwise `none_reached`. `none_reached` alone never invalidates the run.

`operational_binding_confirmed` is never a startup result, task result or manifest field. It is derived only by the qualification evidence bundle after the applicability-resolved authorized parser-dependent L1 set is complete and every bound member passes. The bundle must also prove exact shared image/profile/launch/parser/plugin binding, readiness for every constituent run and no known manifest/profile/artifact/plugin/capture/identity mismatch.

The versioned set rule authored in AP-5a3c names the authorized membership by exact task binding and applicability rule:

- `qualification-l1-tool-contract@v1` — mandatory;
- `qualification-l1-nonexistent-tool@v1` — mandatory;
- `qualification-l1-channel-separation@v1` — mandatory only when `DECLARED_REASONING_CHANNEL` is fulfilled;
- `qualification-l1-tool-error-recovery@v1` — mandatory.

An absent mandatory binding, unauthorized substitute, missing required result or any non-PASS member refuses bundle derivation. An out-of-scope channel-separation task remains in the plan's ordered authorized task universe but is omitted by AP-6a from the applicability-resolved effective task sequence; it creates no run and no result and is not represented as SKIP. Constituent run validity and outcome remain immutable regardless of whether the bundle later derives the path.

## 6. Backend evidence ruling

Backend evidence remains direct and axis-specific because the inspected vLLM images emit post-selection records for relevant attention and conditional kernel paths. Candidate lists, requested flags and a constant runtime-family value are insufficient. Technical Admission requires only the backend axes applicable to the bound subject; a dense model does not invent a MoE obligation, and an unquantized path does not invent a GEMM-selection record. The extractor must retain the exact runtime-originated selected implementation and its line reference. A missing applicable record is `TELEMETRY_INCOMPLETE`; a different selected implementation is `BACKEND_SUBSTITUTION`.

## 7. Failure attribution

| Observation | Reading |
|---|---|
| Required plugin absent or wrong in the manifest/profile preparation | existing cause-specific `INVALID / PROFILE_MISMATCH` or `MANIFEST_MISMATCH` |
| Plugin/parser load route broken by our wrapper, mount or capture path | existing cause-specific `INVALID / HARNESS_DEFECT`, `PROFILE_MISMATCH` or `TELEMETRY_INCOMPLETE` |
| Runtime-originated backend differs from the expected backend | `INVALID / BACKEND_SUBSTITUTION` |
| Required backend evidence is unavailable | `INVALID / TELEMETRY_INCOMPLETE` |
| Parser registration is unavailable but exact binding/readiness are otherwise valid | run-level `none_reached`; no invalidity from that path alone |
| Runtime is proven to support neither the required native parser nor an applicable plugin mechanism after exact preparation is proven | `VALID/FAIL`; `PARSER` or `RUNTIME_START` by observed phase |
| Applicable authorized L1 set is incomplete or any member is non-PASS | no bundle-level `operational_binding_confirmed`; constituent records remain unchanged |
| Exact shared binding, readiness, mismatch absence and complete green authorized L1 set | bundle derives `operational_binding_confirmed`; never rewrites constituent validity/outcome |

Static `CANNOT_CONFIRM` means only that direct registration telemetry is unavailable. It never means parser unsupported.

## 8. Catalog surface

### AP-5a authoring specs — 18, CLOSED and live

- TASK: `qualification-l0-startup-binding`, `qualification-l0-minimum-streaming`, `qualification-l0-clean-restart`, `qualification-l1-tool-contract`, `qualification-l1-nonexistent-tool`, `qualification-l1-channel-separation`, `qualification-l1-tool-error-recovery`;
- EVALUATOR: `qualification-evaluator-l0-startup-binding`, `qualification-evaluator-l0-technical-lifecycle`, `qualification-evaluator-d21`, `qualification-evaluator-l1-sentinel`, `qualification-evaluator-tool-error-recovery`;
- RESULT_SCHEMA: `qualification-result-l0-startup-binding`, `qualification-result-l0-technical-lifecycle`, `qualification-result-d21`, `qualification-result-l1-sentinel`, `qualification-result-tool-error-recovery`;
- CATALOG_ENTRY set rule: `qualification-l1-parser-dependent-set`.

### AP-5c authoring specs — 3, CLOSED and live

- TASK: `qualification-l4-warm-prefill`;
- EVALUATOR: `qualification-evaluator-l4-warm-prefill`;
- RESULT_SCHEMA: `qualification-result-l4-warm-prefill`.

### AP-5b authoring specs — 6, CLOSED and live

- TASK: `qualification-l2-structured-output-guided`, `qualification-l2-grounded-evidence-de`;
- EVALUATOR: `qualification-evaluator-l2-structured-output`, `qualification-evaluator-l2-grounded-evidence-de`;
- RESULT_SCHEMA: `qualification-result-l2-structured-output`, `qualification-result-l2-grounded-evidence-de`.

The two L2 families share no entry and no root: neither depends on the other, so each is authorized through its own evaluator. AP-5c adds the L4 surface; AP-5d1 adds the one concrete ordered plan over all required live binding references. Specification files and scratch-ledger tests are not live catalog authorization.

## 9. Package split

| AP | Content |
|---|---|
| AP-5a1 | **CLOSED.** D21 positive/no-tool task, evaluator and result schema. |
| AP-5a2a | **CLOSED.** Nonexistent-tool and conditional reasoning/content-separation tasks with shared sentinel evaluator/result schema. |
| AP-5a2b | **CLOSED.** Deterministic tool-error-recovery task, evaluator and result schema. |
| AP-5a3a | **CLOSED.** L0 startup observation/expectation/result contract and task/evaluator/result specs; no decision function. |
| AP-5a3b | **CLOSED.** Minimum-streaming and clean-restart TASKs with one shared technical-lifecycle observation/evaluator/result contract. |
| AP-5a3c | **CLOSED.** The versioned applicability-resolved parser-dependent L1 set rule over exact task identities. |
| AP-5a4 | **CLOSED.** All 18 AP-5a specs productively authorized in the live ledger, strict binding resolution proven. |
| AP-5b | **CLOSED.** Compact common L2 content: guided structured output and German grounded evidence, each with its own evaluator and result schema, live on two independent evaluator-rooted chains. |
| AP-5c | **CLOSED.** Warm/steady L4 content with explicit measurement-device identity and mismatch refusal: one deterministic warm-prefill task, its evaluator and its result schema, live on a third evaluator-rooted chain. |
| AP-5d0 | **DELIVERED — contract only; no catalog entry, no live write.** Pre-use correction of `QualificationPlanV1`: one required plan-level `applicability_rule_binding_ref` binding the authorized `qualification-l1-parser-dependent-set@v1`. `tasks` stays the ordered authorized universe; the plan restates no member, condition, mode or resolution. |
| AP-5d1 | Author and authorize the exact ordered Visit-A plan over the live bindings, and prove missing/divergent/unauthorized refusal against the live catalog. |

## 10. Fences

- No new research automation, capability database or parser registry owned by Gepetto.
- No repetition of the W2 inventory; later checks are explicit deltas or concrete cell preparation.
- No Pilot-1 subject, image baseline or per-cell deviation decision before W8 column open.
- No model/server start, plugin download/install or device mutation in AP-5.
- No Visit B, unguided structured-output comparison, burst/KV/OOM/long-context curve or generalized completeness/status machinery.
- No direct E³ device access; runtime lifecycle remains EC/S2-owned.
- No new Measurement Logic outcome, invalid-reason or failure-class vocabulary. A discovered semantic conflict with frozen C5 blocks implementation and returns to the operator rather than being patched locally.

## 11. Acceptance

AP-5a is complete only when all 18 named AP-5a specifications exist, the lifecycle and applicability-resolved L1-set contracts are closed, every entry is productively authorized in the live ledger, and every exact binding resolves under its declared authority. No temporary-ledger proof or committed JSON file substitutes for live authorization.

AP-5 as a whole is conceptually complete when the ten-task Visit-A order, L1 applicability/completeness rule, v2 parser evidence ownership, L2/L4 additions, failure attribution, exact live catalog bindings and AP split are represented without treating W2 as runtime evidence or requiring a new knowledge store.
