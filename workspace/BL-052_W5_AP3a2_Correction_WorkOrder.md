# BL-052 W5 AP-3a2 — Correction Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Harden the completed Evidence v2 single-record contract before commit

## Objective

Keep the current AP-3a2 architecture and tests. Close five deterministic-contract holes only. No new modules, graph/effective-view work, manifests, CLI, profiles, DB, migration, records, I/O, network, or live starts.

## Files

Modify only:

- `Gepetto/E3/llmac/contracts/evidence_v2.py`
- `tests/e3/test_evidence_v2_contract.py`

## Corrections

### 1. Immutable contract behavior

Mappings that change validation semantics must be immutable after import, including:

- `AUTHORITY_NAMESPACES_BY_KIND`;
- `LOCATOR_VARIANTS`, including nested shapes;
- `_STATUS_DEMANDS`;
- `_VARIANTS`.

Use `MappingProxyType` or equivalent immutable structures. Tests must prove insert/replace/delete fail and validation behavior remains unchanged.

### 2. Fail-closed value-contract dispatch

`validate_claim()` currently treats every unrecognized future `value_contract` as `STRUCTURED` through its final `else`.

Change to explicit handling for all six current contracts:

```text
FRACTION · POSITIVE_INT · IDENTIFIER · IDENTIFIER_SET · BOOLEAN · STRUCTURED
```

Any other contract must raise `EvidenceContractError`. Add an exhaustiveness invariant proving the Evidence-v2 handled set equals `targets.VALUE_CONTRACTS`; a later Target-contract extension must fail tests until Evidence v2 explicitly supports it.

### 3. Locator-internal paths

`path_in_repo` and `path_in_image` must be safe relative POSIX paths, not arbitrary text.

Reject:

- absolute paths and drive letters;
- backslashes;
- empty, `.` or `..` segments;
- empty strings.

Allow normal nested paths and leading-underscore segments. Reuse one pure path validator where practical; do not conflate these locator paths with `raw_artifact_ref` ownership.

### 4. Search boundary semantics

A structured absence must not accept `ISSUE_SEARCH + INDEX(value=x)` or every boundary kind with arbitrary `x`.

Enforce method compatibility:

```text
REPOSITORY_SEARCH → HF_REPO | GITHUB_REPOSITORY
ISSUE_SEARCH      → GITHUB_ISSUES
DOC_TREE_SCAN     → CONTAINER_IMAGE | DOC_TREE
INDEX_SCAN        → INDEX
EXACT_GREP        → any declared boundary kind
```

Validate boundary values:

```text
HF_REPO / GITHUB_REPOSITORY → <owner>/<repo>@<40-lowercase-hex>
GITHUB_ISSUES                → <owner>/<repo>
CONTAINER_IMAGE              → sha256:<64-lowercase-hex>
DOC_TREE / INDEX             → safe relative POSIX reference
```

Replace the current tests that accept every method/boundary combination with valid-pair and invalid-pair matrices. Keep query order and hit-count semantics unchanged.

### 5. Source-version meaning

Do not accept `{"kind":"COMMIT","value":"x"}` or a non-timestamp `ISSUE_UPDATED_AT`.

Enforce:

- `COMMIT` → 40 lowercase hex;
- `ISSUE_UPDATED_AT` → UTC RFC3339, second precision, `Z`;
- `ETAG`, `LAST_MODIFIED`, `CAPTURE_ONLY` → non-empty string as currently approved.

Do not invent additional fields or tie `CAPTURE_ONLY` to capture bytes in this slice.

## Deliberate non-change

The validator cannot infer from free-text `reason` whether `SOURCE_NOT_APPLICABLE` is being misused for an unsupported runtime. Keep the approved status vocabulary and positive `FOUND/runtime.support_status=UNSUPPORTED` fixture; do not add prose heuristics or a new reason code.

## Tests

Run scoped plus full standard gate with `--locked`.

Current measured baseline: `5401 passed + 21 skipped`; scoped Evidence-v2 suite: `386`.

## Fences

- CC Windows only; no Spark/device access.
- No edits outside the two files.
- No v1 edits or public-record authoring.
- No graph/relation semantics beyond existing canonical-list fence.
- No git operations.
- Stop if a correction requires changing the approved AP-3 concept.

## Report

Return exact fixes, scoped/full results, files changed, deviations/blockers, and concise diff summary.