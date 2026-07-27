# BL-052 W5 AP-3c1 — Test Split Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3c1_Correction_WorkOrder.md`
**Scope:** Test structure only; no product semantics

## Objective

Restore the `<1000`-line invariant without changing AP-3c1 production code, assertions, parameters, node count or behavior.

Current gates: scoped `291 passed`; full `6118 passed + 21 skipped`.

## Allowed files

Modify:
- `tests/e3/test_profile_v1_contract.py`

Create:
- `tests/e3/test_profile_v1_memory_ec_contract.py`
- `tests/e3/profile_v1_test_support.py`

Do not modify `Gepetto/E3/llmac/contracts/profile_v1.py` or any other file.

## Required split

1. Move shared constants/builders from the current test module into `profile_v1_test_support.py`:
   - `RECORD_A`, `GMU`
   - `technical_config`, `evidence`, `decision`, `profile`
   - only imports required by those helpers.

2. Both collected test modules import those helpers from the support module. The support filename must not match pytest collection patterns and must contain no test classes/functions.

3. Move these classes intact to `test_profile_v1_memory_ec_contract.py`:
   - `TestMemoryControls`
   - `TestFreezeWatchIsAlwaysValidated`
   - `TestEcComputability`

4. Keep all remaining classes in `test_profile_v1_contract.py`, including `TestOpenBlocks`.

5. Remove obsolete/duplicate imports after the move. Do not duplicate fixtures, helper implementations, tests or assertions.

## Invariants

- Every resulting file `<1000` lines.
- Production diff is empty.
- Scoped collection remains exactly `291` tests.
- No test lost, added, renamed, weakened, skipped or parametrically changed.
- Compare normalized node identities before/after by stripping only the module path; class/function/parameter IDs must be identical.
- Relative imports only inside `tests/e3`.

Capture the pre-split collection before editing. After editing, prove:

```text
before normalized nodes = after normalized nodes
missing = 0
added = 0
duplicates = 0
```

## Gates

Use only the approved basetemps:

```powershell
uv run --locked python -m pytest tests\e3\test_profile_v1_contract.py tests\e3\test_profile_v1_memory_ec_contract.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

Expected exact results:

```text
scoped: 291 passed
full:   6118 passed + 21 skipped
```

## Fences / report

No product edits, semantic edits, git operations, new dependencies or unrelated cleanup. Stop if exact node preservation requires changing a test.

Report file/line counts, helper ownership, before/after normalized-node comparison, scoped/full results, production diff confirmation and deviations.