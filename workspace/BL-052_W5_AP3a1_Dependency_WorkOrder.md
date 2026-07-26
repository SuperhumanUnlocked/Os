# BL-052 W5 AP-3a1 — Dependency Closure Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Close the final AP-3a1 production-dependency and typed-failure defects

## Objective

Make the accepted AP-3a1 implementation production-installable and ensure every public range-validation failure is typed. Do not broaden the contract or touch runtime/device code.

## Files

Modify only:

- `pyproject.toml`
- `uv.lock`
- `Gepetto/E3/llmac/contracts/applicability.py`
- `tests/e3/test_applicability_contract.py`

## Required changes

### 1. Declare `packaging` as a production dependency

`contracts/applicability.py` imports `packaging.specifiers`, but root `pyproject.toml` currently receives `packaging` only transitively through dev-only `pytest`.

Add to `[project].dependencies`:

```toml
"packaging>=24,<27",
```

Regenerate the root `uv.lock`. The resolved version should remain compatible with the currently locked `26.2`; do not modify the device-agent project or its lockfile.

### 2. Typed unknown-scheme failure

`validate_range(spec, scheme)` is a public validator. A direct call with an unknown scheme must raise `ApplicabilityError`, not leak `KeyError` from `_SCHEME_TOKENS`.

Validate `scheme` against `_RANGE_SCHEMES` inside `validate_range()` before dispatch. Add a direct negative test such as:

```python
with pytest.raises(ApplicabilityError, match="scheme must be one of"):
    applicability.validate_range(">=1.0.0", "unknown")
```

Do not change the accepted scheme vocabulary or range semantics.

## Verification

Run from `D:\Lab`:

```powershell
uv lock
uv run --locked --no-dev python -c "from packaging.specifiers import SpecifierSet; from Gepetto.E3.llmac.contracts.applicability import validate_range; assert validate_range('>=0.22.1','pep440')"
uv run --locked python -m pytest tests\e3\test_target_contract.py tests\e3\test_applicability_contract.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

Current baseline: `5003 passed + 21 skipped`.

## Fences

- CC Windows only; no CC Spark/device access.
- No contract vocabulary changes.
- No changes outside the four listed files.
- No git operations.
- Stop if lock regeneration changes unrelated direct dependencies.

## Report

Return exact dependency/lock changes, production-only import result, scoped/full results, files changed, deviations, and concise diff summary.