# BL-052 W5 AP-3b — Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Relations, Effective View, Manifest v2, seal gate

## Objective

Implement the pure corpus/manifest layer over AP-3a1/a2. No profiles, launches, DB, migration, CLI, I/O, network, authoring, v1 edits, Spark access or live starts.

Read parent §§3.9–3.10, 4, 5, 7–9 and current `evidence_v2.py`, `applicability.py`, `targets.py`, `identity.py`.

## Deliverables

Create:

- `Gepetto/E3/llmac/contracts/effective_view.py`
- `Gepetto/E3/llmac/contracts/manifest_v2.py`
- `tests/e3/test_effective_view_contract.py`
- `tests/e3/test_manifest_v2_contract.py`

Modify `contracts/__init__.py` only if required. Every file `<1000` lines; split tests before crossing.

## Relations / Effective View

Relation exact shape:

```text
{kind,target_record_id}
kind=SUPERSEDES|CORROBORATES|CONFLICTS_WITH|RESOLVES|DERIVED_FROM
```

Lists are exact-field, sorted by `(kind,target_record_id)`, unique; targets are strict record IDs.

`build_effective_view(records, dependency_descriptors)` must:

- Evidence-v2 validate local records;
- reject duplicate local IDs and local/dependency collisions;
- resolve edges against local or transitive dependency record IDs;
- reject self-edges and supersedes cycles;
- require a local successor into a dependency to target an effective dependency head, never a superseded ancestor;
- mark targets superseded; active = known minus superseded;
- report `SUCCESSOR_FORK` when one ancestor has >1 incomparable active descendants;
- normalize symmetric conflict/corroboration pairs;
- keep active conflicts sealable;
- return deterministic sorted:

```text
active_records · superseded_records · successor_forks · active_conflicts
corroboration_sets · resolved_relations · coverage_map · dependency_errors
```

Dependency descriptor minimum:

```text
manifest_schema_version · manifest_state=SEALED · manifest_digest
record_ids · effective_record_ids · dependency_manifest_digests
```

ID/digest lists sorted unique; effective IDs subset of record IDs. AP-3e supplies v1 adapters later.

`coverage_map` contains active local terminal SOURCE_ASSERTIONs and COVERAGE_REFERENCEs, keyed by canonical `{applicability,source_class}`. Dependency records never cover cells directly.

## Manifest v2

Exact envelope:

```text
manifest_schema_version=2 · manifest_state=OPEN|SEALED
scope={platform_class,runtime_targets,source_classes}
record_ids · dependency_manifests · sealed_at · manifest_digest
```

Runtime Target:

```text
subject_ref={artifact_identity,model_family}
runtime_family · runtime_version · image_digest · profile_variant
```

Rules:

- canonical artifact identity; strict family/version/profile tokens;
- reuse runtime/platform/source vocabularies; strict image digest;
- targets, source classes, record IDs and dependency digests sorted unique;
- expected cells = runtime-target count × source-class count; never fixed 84;
- OPEN: `sealed_at=null`, `manifest_digest=null`;
- SEALED: UTC RFC3339 second-precision `Z`; digest reproduces from canonical content excluding itself;
- ordering has no semantic effect.

`seal_manifest(open_manifest, records, dependency_catalog, sealed_at)` returns a new SEALED manifest and refuses:

- invalid, unlisted or missing local records;
- dangling edges, supersedes cycles or successor forks;
- missing/unsealed dependencies or dependency cycles;
- any declared cell without an active matching terminal SOURCE_ASSERTION or COVERAGE_REFERENCE;
- Path-Log-only coverage.

Applicability matching:

- subject EXACT/FAMILY/ALL uses `subject_ref`;
- runtime family named/ALL; image digest narrows when present;
- version EXACT/RANGE/ALL; UNSPECIFIED never covers a seal cell;
- evaluate all four approved range schemes deterministically;
- platform named/ALL; hash/digest-narrowed platform selectors cannot satisfy a class-only manifest.

Multiple active conflicting records may cover one cell. Alternative-build records outside declared targets do not enlarge scope.

## Tests

Mandatory negatives: malformed/unsorted/duplicate relations; dangling/self edge; supersedes cycle; fork; absent symmetric projection; input-order variance; successor targeting superseded dependency ancestor; unsealed/missing/cyclic dependency; digest mismatch; missing cell; UNSPECIFIED coverage; Path-Log substitute; fixed-84 assumption.

```powershell
uv run --locked python -m pytest tests\e3\test_effective_view_contract.py tests\e3\test_manifest_v2_contract.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

Baseline: `5504 passed + 21 skipped`.

## Fences / report

No git operations. Stop rather than alter approved semantics. Report files/line counts, choices, scoped/full results, deviations/blockers, diff summary.