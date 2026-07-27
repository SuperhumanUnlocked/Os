# BL-052 W5 AP-3c1 — Correction Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Close Decision Map, UMA classification/control and EC-comparison defects

## Objective

Keep the AP-3c1 architecture and current two files. Correct five fail-open behaviours only. No AP-3c2, launch, DB, CLI, migration, I/O, Spark, live starts or git operations.

Modify only:

- `Gepetto/E3/llmac/contracts/profile_v1.py`
- `tests/e3/test_profile_v1_contract.py`

Every file `<1000` lines. Baseline: scoped `243`; full `6070 passed + 21 skipped`.

## 1. Decision kind must match its support

Current code accepts every `decision_kind` against a generic `GUIDANCE_FACT` record. Enforce:

- `GUIDANCE_FACT` requires at least one matching SOURCE_ASSERTION with `observation_kind=GUIDANCE_FACT`;
- `EMPIRICAL_OBSERVATION` requires matching SOURCE_ASSERTION with that observation kind;
- `OPERATOR_OVERRIDE` requires matching SOURCE_ASSERTION with `observation_kind=OPERATOR_OVERRIDE` and `authority.kind=OPERATOR`;
- `DERIVED_CONSTRAINT` requires at least one matching DERIVED_ASSERTION;
- `CONTRACT_DEFAULT` may have no IDs; any supplied IDs must still be type- and target-correct.

For target-bound paths, **every** referenced evidence/derivation record must target that parameter or mapped first-class field; one matching record must not launder unrelated references. A referenced DERIVED_ASSERTION is usable only when all its `input_record_ids` resolve in the supplied record set.

## 2. Non-target paths fail closed

A non-default decision on `runtime.image_digest` or any path without a Target Definition mapping currently accepts arbitrary evidence.

- If a path has no parameter/first-class Target mapping, only `CONTRACT_DEFAULT` with empty ID lists is valid.
- Do not invent implicit path↔target mappings in this slice.
- Parameter paths and mapped first-class paths keep the existing exact matching rules.

## 3. Memory parameters are a semantic subset

Do not derive memory safety from every target whose value shape is `FRACTION`; a future non-memory fraction would inherit UMA limits incorrectly.

Define an immutable, explicit set containing exactly:

```text
vllm.gpu_memory_utilization
trtllm.kv_cache_free_gpu_memory_fraction
sglang.mem_fraction_static
```

At import/test time assert each key is registered, free-profile, and `FRACTION`. Adding another memory-budget parameter requires an explicit contract change; adding an unrelated fraction must not alter UMA policy.

## 4. Validate freeze watch whenever present

A malformed `uma_freeze_watch` currently passes whenever no value is elevated.

- If absent and no elevated value: valid.
- If present: always enforce exact fields, `enabled is true`, strict abort reference, and a monitored key from the explicit memory-target set.
- The monitored key must name an EXPLICIT parameter present in this technical config.
- If an elevated value exists, the watch must name that exact key as today.
- Unknown risk controls remain refused.

Pin malformed/disabled/wrong-key watch below or at `0.85`; these must fail.

## 5. EC comparison requires valid comparable configs

`compare_with_deployed()` currently returns `DIFFERS_REVIEW_ELIGIBLE` for a canonical and self-hashed but structurally invalid deployment projection.

Before comparison:

- local `technical_config` must validate and its stated startup hash must reproduce; otherwise `NOT_COMPARABLE`;
- deployed projection must pass `validate_technical_config`; otherwise `NOT_COMPARABLE`;
- rule mismatch/non-mapping/non-canonical remains `NOT_COMPARABLE`;
- only a valid projection whose supplied hash reproduces may become MATCHES or DIFFERS;
- a valid comparable projection with a non-reproducing deployed hash remains `STALE`.

No mutation of profile or projection.

## Tests / gates

Replace the current “every decision kind accepts generic evidence” test with exact positive/negative matrices. Add regressions for unrelated bundled refs, unresolved derived inputs, non-target evidence decisions, explicit memory subset, malformed regular-range watches, invalid local/deployed comparable configs and all four EC outcomes.

Run scoped file, then the standard full gate with existing `pytest-scoped` / `pytest-exec` basetemps.

## Report

No new modules or tracked-file edits outside the two files. Stop rather than alter approved semantics. Report exact fixes, test counts, line counts, deviations/blockers and diff summary.