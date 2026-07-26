# BL-052 W5 AP-3a1 — Correction Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Correct AP-3a1 contract defects found in Architecture Lead review

## Objective

Keep the current AP-3a1 design and tests, but close six contract holes before commit. No new modules, CLI, Evidence-v2 records, DB, profiles, or runtime work.

## Files

Modify only:

- `Gepetto/E3/llmac/contracts/targets.py`
- `Gepetto/E3/llmac/contracts/applicability.py`
- `tests/e3/test_target_contract.py`
- `tests/e3/test_applicability_contract.py`

## Required corrections

### 1. Free profile parameters

`require_free_profile_parameter()` must accept **only** definitions whose `profile_destination == "RUNTIME_PARAMETER"`.

Reject both:

- `FIRST_CLASS_FIELD` targets;
- `EVIDENCE_ONLY` targets such as `runtime.known_issue`, `model.lineage`, and `runtime.quantization_detection`.

Tests must prove all three destination classes behave correctly.

### 2. Mixed quantization detections

`runtime.quantization_detection` must not use scalar `IDENTIFIER`.

Add a closed value contract `IDENTIFIER_SET` and assign it to this target. Its semantic contract is a sorted, unique, non-empty list of identifiers; value validation lands in AP-3a2, but the Target Definition must preserve the list shape now.

Tests must prove it differs from the scalar quantization targets and cannot collapse mixed detections.

### 3. Immutable registry inputs

Public mappings that affect contract behavior must be immutable after import:

- `FIRST_CLASS_FIELDS`;
- `REJECTED_ALIASES`;
- registry lookup mapping.

Use immutable mappings such as `MappingProxyType`; keep tuple-returning public APIs. Tests must prove mutation raises and subsequent lookup behavior is unchanged.

### 4. Authority character contract

The WO required the existing safe reference characters minus the `:` separator. Remove `+` from `_AUTHORITY_VALUE_RE`.

Valid example: `rule:kv-budget@v2`.
Invalid example: `rule:kv_budget+v2`.

Do not broaden the concept vocabulary.

### 5. Runtime range syntax

A named range scheme must be semantically validated, not accepted by one generic permissive regex.

Required schemes:

- `pep440`: validate with the existing `packaging` PEP-440 specifier parser;
- `semver`: comma-separated comparison clauses over semantic-version tokens;
- `ngc_yy_mm`: comparison clauses over `YY.MM` with optional `-pyN`;
- `trtllm_rc`: comparison clauses over `N.N.NrcN`.

Reject malformed expressions such as `>==0.22.1`, scheme/token mismatches, empty clauses, and prose. Add at least one valid and two invalid cases per scheme. Do not implement range evaluation or authorization.

### 6. Contradictory ALL selectors

Reject impossible narrowing combinations:

- `runtime.family == "ALL"` with `version.scope` of `EXACT` or `RANGE`;
- `runtime.family == "ALL"` with `image_digest`;
- `platform.device_class == "ALL"` with `hardware_profile_hash` or `device_descriptor_digest`.

`runtime.family=ALL` with `version.scope=ALL` or `UNSPECIFIED` remains valid.

## Accepted implementation choice

The current import of `PLATFORMS` from schema-v1 `harvest.py` is accepted for AP-3a1 to preserve one vocabulary. Record it in the report as a layering debt for AP-F; do not broaden this correction by moving ownership.

## Tests

Run:

```powershell
Set-Location D:\Lab
uv run --locked python -m pytest tests\e3\test_target_contract.py tests\e3\test_applicability_contract.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

Current measured baseline after initial AP-3a1: `4922 passed + 21 skipped`.

## Fences

- CC Windows only; no CC Spark/device access.
- No edits outside the four files.
- No git operations.
- No compatibility aliases or schema broadening.
- Stop if a correction requires changing the approved AP-3 concept.

## Report

Return exact fixes, scoped/full results, files changed, deviations, and concise diff summary.