# BL-052 W5 AP-3b — Correction Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Correct dependency closure, effective dependency state, forks, duplicate seal inputs and SemVer comparison

## Objective

Keep the current AP-3b architecture. Close five corpus/seal defects only. No profiles, DB, migration, CLI, I/O, network, records, v1 edits, Spark access or live starts.

## Files

Modify only:

- `Gepetto/E3/llmac/contracts/effective_view.py`
- `Gepetto/E3/llmac/contracts/manifest_v2.py`
- `tests/e3/test_effective_view_contract.py`
- `tests/e3/test_manifest_v2_contract.py`

## Corrections

### 1. Declared dependency closure only

`seal_manifest()` must treat `manifest.dependency_manifests` as the only roots. From `dependency_catalog`, select exactly those roots plus their transitive dependencies.

- unrelated catalog entries must neither block sealing nor make record IDs resolvable;
- a relation targeting an unrelated catalog record must remain dangling;
- missing/unsealed/cyclic descriptors in the reachable closure still refuse sealing;
- reject duplicate catalog `manifest_digest` entries before dictionary insertion;
- dependency descriptor schema version must be one of the supported historical/current versions `(1, 2)`, not any integer.

Do not weaken direct `build_effective_view(records, descriptors)`: its supplied descriptor list may still be treated as the caller-declared closure.

### 2. Effective View includes dependency state

The approved rule is `active = known - superseded`, where `known = local IDs + reachable dependency IDs`.

Compute:

- dependency-superseded IDs = dependency `record_ids - effective_record_ids`;
- additional superseded IDs from local `SUPERSEDES` edges, including dependency targets;
- `active_records` and `superseded_records` over all known IDs.

Symmetric `CONFLICTS_WITH` and `CORROBORATES` declared locally must project when the other endpoint is an active dependency ID. `coverage_map` remains active-local only; dependency records never cover a cell directly. Ensure seal cell matching filters active IDs to supplied local records rather than indexing dependency IDs in `by_id`.

### 3. Fork detection is transitive

Current `_successor_forks()` sees only direct active successors. Detect active descendants through the full local supersedes ancestry.

Required cases:

```text
B SUPERSEDES A
C SUPERSEDES A
D SUPERSEDES B
active = C,D  -> fork at A
```

A later record that supersedes both active branches leaves one active descendant and is not a fork. Direct forks, chains, diamonds and input-order determinism must remain correct. Dependency effective heads may be fork ancestors of local successors.

### 4. Duplicate seal inputs must not collapse

Before `by_id`/catalog dictionary insertion, refuse:

- duplicate supplied local `record_id`, even for byte-identical records;
- duplicate dependency `manifest_digest`.

The seal path must preserve the duplicate protections already present in the Effective View instead of overwriting entries.

### 5. Correct SemVer precedence

`version_in_range(..., scheme="semver")` must implement SemVer precedence, not lexical prerelease comparison:

- compare major/minor/patch numerically;
- release > prerelease;
- prerelease identifiers compare segment-wise;
- numeric identifiers compare numerically and sort below non-numeric;
- after equal prefix, shorter prerelease sorts lower;
- build metadata does not affect precedence.

Pin at least:

```text
1.0.0-rc.2 < 1.0.0-rc.10
1.0.0-alpha < 1.0.0-alpha.1
1.0.0 > 1.0.0-rc.1
1.0.0+build.1 == 1.0.0+build.9
```

Malformed SemVer target tokens remain non-matches, not untyped exceptions. Other schemes unchanged.

## Accepted judgment

Manifest `platform_class` and Runtime Target `runtime_family` remain concrete named values; `ALL` is valid only in evidence applicability, not in a declared campaign axis.

## Tests / gates

Add focused regressions for all five corrections. Run the two scoped AP-3b files and the full standard gate with existing `pytest-scoped` / `pytest-exec` basetemps.

Current baseline: `5733 passed + 21 skipped`; scoped AP-3b: `229`.

## Fences / report

No new modules; every file `<1000` lines. No git operations. Stop if a correction requires changing approved semantics. Report exact fixes, scoped/full results, files/line counts, deviations/blockers and diff summary.