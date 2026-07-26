# BL-052 W5 AP-3a2 — Test Split Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Pure test-structure correction; no contract change

## Objective

Close the AP-3 concept’s explicit rule that no file may exceed the 1000-line refactor threshold. The Evidence-v2 product module is accepted. Split the current 1198-line test file without changing test semantics, test count, fixtures, or production code.

## Files

Modify/create only under `tests/e3/`:

- `test_evidence_v2_contract.py`
- one additional focused Evidence-v2 test module;
- optionally one non-test support module for shared constants/factories if needed to avoid duplication.

Do not modify `Gepetto/E3/llmac/contracts/evidence_v2.py` or any other production file.

## Required structure

Split by cohesive responsibility. Recommended boundary:

1. **Record/claim contract:** variants, required-iff, claims, authority, derived/coverage records, identity, opaque relations, shared-contract integration, cross-variant rejection.
2. **Source contract:** locators, spans, captures, structured search, boundary semantics, source-version rules, path safety, immutable mapping checks.

Shared fixtures/factories must have one owner. Do not copy the large fixture block into both test files. A small `evidence_v2_test_support.py` is acceptable.

## Acceptance

- every resulting file is **<1000 lines**;
- scoped Evidence-v2 count remains exactly **489 passed**;
- all-contract scoped count remains exactly **838 passed**;
- full suite remains **5504 passed + 21 skipped**;
- no test renamed, deleted, weakened, duplicated, skipped, or behaviorally changed unless required solely for imports after the move;
- no production diff.

Report line counts for every resulting file and confirm test-node count equality before/after where available.

## Tests

Run:

```powershell
Set-Location D:\Lab
uv run --locked python -m pytest tests\e3\test_evidence_v2*.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest tests\e3\test_target_contract.py tests\e3\test_applicability_contract.py tests\e3\test_evidence_v2*.py -v --basetemp=D:\Temp\pytest-contracts
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

## Fences

- CC Windows only; no CC Spark/device access.
- No production-code edits.
- No contract, fixture-data, or assertion changes.
- No git operations.
- Stop if the split reveals a real dependency cycle or requires weakening test isolation.

## Report

Return files, line counts, exact test counts, import/support structure, deviations, and confirmation that production code is byte-identical.