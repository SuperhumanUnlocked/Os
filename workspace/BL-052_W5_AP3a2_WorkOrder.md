# BL-052 W5 AP-3a2 — Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Evidence v2 variants, claims, locators, capture, structured absence search

## Objective

Implement the pure single-record Harvest Evidence v2 contract. No graph/effective view, manifest, CLI, profile, DB, migration, renderer, runtime, network, or live-model work.

Read parent §§3.3, 3.5–3.8, 3.18, 4, 5, 7 plus current `targets.py`, `applicability.py`, `harvest.py`, `identity.py`.

## Deliverables

Create:

- `Gepetto/E3/llmac/contracts/evidence_v2.py`
- `tests/e3/test_evidence_v2_contract.py`

Modify `contracts/__init__.py` only for a needed public export. Do not modify v1 `harvest.py` or `subjects.py`.

## Envelope

Pure validation plus reproducible `record_id` over canonical content excluding `record_id`:

```text
record_schema_version = 2
record_kind = SOURCE_ASSERTION | DERIVED_ASSERTION | COVERAGE_REFERENCE
record_id · applicability · relations
```

`relations` is required and hashed, but this AP validates only a canonicalizable list. AP-3b owns relation shape/targets/graph/effective state. No v2 records are authored before AP-3b closes.

## Shared contracts

Reuse applicability, target lookup/value contracts, authority-ID validation and canonical hashing.

`claim.kind = FACT | RECOMMENDATION | REQUIREMENT | PROHIBITION | OBSERVATION | DEFAULT`.

Claim value by target:

- `FRACTION`: numeric, not bool, `0..1`;
- `POSITIVE_INT`: int, not bool, `>0`;
- `IDENTIFIER`: strict reference token;
- `IDENTIFIER_SET`: sorted, unique, non-empty identifier list;
- `BOOLEAN`: exact bool;
- `STRUCTURED`: canonicalizable dict/list.

Optional `unit` is a strict token.

Authority `kind` uses the parent vocabulary. Enforce ID namespace: `org` for PUBLISHER/VENDOR; `project|github` for PROJECT_MAINTAINER; `github` for COMMUNITY_AUTHOR/ISSUE_REPORTER; `device` for LOCAL_OBSERVATION; `operator` for OPERATOR; `rule` for DERIVATION_RULE.

Import v1 `SOURCE_CLASSES`, `EVIDENCE_TIERS`, `CONFIDENCES`; do not re-list them. `observation_kind` = v1 provenance vocabulary minus `DERIVED_CONSTRAINT`.

## SOURCE_ASSERTION

Required: source class, locator, capture, authority, status, target key, observation kind, tier, confidence.

Required-iff:

- `FOUND` → claim + non-empty excerpt; forbid search/reason.
- `ABSENT_VERIFIED` → structured search; forbid claim/excerpt/reason.
- `SOURCE_NOT_APPLICABLE` → non-empty reason; forbid claim/excerpt/search.

Unsupported runtime/model support is `FOUND` on `runtime.support_status`; never restore `NOT_APPLICABLE`.

## Locator / capture

Locator union:

- `hf_repo`: repo ID, immutable revision, optional path;
- `container_image`: strict digest, optional path;
- `url_capture`: URL + source version (`COMMIT | ETAG | LAST_MODIFIED | ISSUE_UPDATED_AT | CAPTURE_ONLY`);
- `generated_output`: producer digest, non-empty ordered argv, `stdout|stderr`.

Optional span:

- `LINES`: positive start/end, start ≤ end;
- `TEXT_ANCHOR`: non-empty value;
- `JSON_POINTER`: value starts `/`.

Reject shape/discriminator mismatch and unknown fields.

`source_capture`: bare lowercase 64-hex sha256; byte length ≥0; MIME media type; UTC RFC3339 second-precision `Z`; safe evidence-root-relative POSIX ref—no drive/absolute path, backslash, `.` or `..` segment.

## Search scope

Exact fields:

```text
method = EXACT_GREP | REPOSITORY_SEARCH | ISSUE_SEARCH | DOC_TREE_SCAN | INDEX_SCAN
boundary = {kind, value}
queries = ordered non-empty strings
searched_fields = ordered unique tokens
candidate_hit_count >= 0
0 <= inspected_hit_count <= candidate_hit_count
exclusions = optional ordered unique non-empty strings
searched_at = UTC RFC3339 second-precision Z
```

Boundary kind: `HF_REPO | GITHUB_REPOSITORY | GITHUB_ISSUES | CONTAINER_IMAGE | DOC_TREE | INDEX`.

## Other variants

`DERIVED_ASSERTION`: applicability, target, claim, `derivation_rule` as `rule:` authority ID, strict `rule_version`, sorted unique non-empty `input_record_ids`, confidence, relations. Forbid source/tier/excerpt/search fields.

`COVERAGE_REFERENCE`: applicability, source class, sorted unique non-empty `covered_by_record_ids`, rationale, `transfer_claim` exactly `false`, relations. Forbid claim transfer.

## Tests / gates

Cover all variants; required-iff both directions; all claim shapes including mixed quantization; authority mismatch; locator/span variants; timestamp/path/digest rules; search counts/order/duplicates; record-ID determinism/mismatch; unknown and cross-variant fields; opaque canonical relations.

Run scoped test plus full standard gate with `--locked`; baseline `5015 passed + 21 skipped`.

## Fences / report

CC Windows only. No Spark/device access, I/O, network, CLI, persistence, graph semantics, v1 edits, authoring, or git operations. Stop rather than invent if the approved contract cannot express a required case. Report files, choices, scoped/full results, deviations/blockers, diff summary.
