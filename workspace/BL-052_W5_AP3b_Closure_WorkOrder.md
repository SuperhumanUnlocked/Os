# BL-052 W5 AP-3b — Closure Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Final dependency-catalog and immutable-dispatch closure

## Objective

Keep AP-3b architecture and all current behavior. Close three fail-closed defects only. No new modules, profiles, DB, migration, CLI, I/O, network, v1 edits, Spark access or live starts.

## Files

Modify only:

- `Gepetto/E3/llmac/contracts/effective_view.py`
- `Gepetto/E3/llmac/contracts/manifest_v2.py`
- `tests/e3/test_effective_view_contract.py`
- `tests/e3/test_manifest_v2_contract.py`

## Corrections

### 1. Unrelated catalog entries are truly ignored

`seal_manifest()` currently fully validates every `dependency_catalog` entry before selecting the declared closure. Therefore an unrelated OPEN, unsupported-version, malformed or missing-field descriptor can still block sealing.

Required behavior:

- `manifest.dependency_manifests` remain the only roots;
- only roots and transitively reached descriptors receive full `validate_dependency_descriptor()` validation;
- unrelated descriptors must not block sealing and must not make records resolvable;
- duplicate valid `manifest_digest` keys in the supplied catalog still refuse before overwrite;
- missing/invalid/unsealed/unsupported descriptors inside the reachable closure refuse;
- malformed entries without a usable digest may be ignored when unreachable, but cannot satisfy a declared/reached digest.

Use a shallow catalog-index phase followed by validation during closure traversal. Do not weaken direct `build_effective_view(records, descriptors)`.

Tests: unrelated OPEN descriptor, unsupported schema, malformed body and missing-field entry do not block; the same defects at a declared root or transitive child do block; unrelated record remains dangling.

### 2. Immutable range dispatch

`_SCHEME_KEYS` and `_COMPARISONS` change version/range truth and are mutable after import.

Wrap both in `MappingProxyType` or equivalent. `_OPERATORS` remains derived immutable data. Tests must prove insert/replace/delete raise `TypeError` and failed mutation does not change SemVer or scheme behavior.

### 3. Contradictory dependency effective state fails closed

The same `record_id` may appear in more than one reachable dependency descriptor. If one descriptor lists it effective and another lists it superseded, the current union makes it active silently.

Required behavior:

- overlapping dependency record IDs are allowed only when every containing descriptor agrees on effective vs. superseded status;
- contradictory classification raises `EffectiveViewError` before active/superseded projection;
- agreement in multiple descriptors is accepted and produces one deterministic ID in the view;
- no new serialized manifest field or error vocabulary is required.

This enforces deterministic effective truth; descriptor order must not decide.

## Accepted results

The prior five corrections are accepted unchanged: declared closure, dependency state in view, transitive forks, duplicate seal inputs and SemVer precedence. Concrete platform/runtime axes remain binding.

## Tests / gates

Add focused regressions. Run AP-3b scoped tests and full standard gate with existing `pytest-scoped` / `pytest-exec` basetemps.

Current baseline: `5791 passed + 21 skipped`; scoped AP-3b: `287`.

## Fences / report

No new modules; every file `<1000` lines. No git operations. Stop rather than change approved semantics. Report exact fixes, scoped/full results, files/line counts, deviations/blockers and diff summary.