# BL-052 W5 AP-3c1 — Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Profile Record v1, Technical Configuration, EC hash comparison, UMA/KV controls

## Objective

Implement profile contract. No launch, DB, CLI, migration, I/O, Spark or live starts. Read parent §§3.11–3.16 and current contracts.

Baseline: `5827 passed + 21 skipped`.

## Files

Create:
- `Gepetto/E3/llmac/contracts/profile_v1.py`
- `tests/e3/test_profile_v1_contract.py`

Edit `contracts/__init__.py` only if needed. Every file `<1000` lines.

## Contract

### Envelope / hashes

Exact fields:

```text
profile_schema_version=1 · profile_record_id · profile_scope
technical_config · startup_profile_hash · decision_map · risk_controls
validation_expectations · readiness_policy
```

`profile_record_id=sha256_id(all except profile_record_id)`.
`startup_profile_hash=sha256_id(technical_config)`; rule `llmac-startup-profile@v1`.

`profile_scope={artifact_identity,quantization_build,platform_class,profile_variant}`: canonical artifact, strict tokens, concrete platform. Artifact/quantization equal model_binding.

`validation_expectations` is canonical; AP-3c2 owns its interior. `readiness_policy` and `resource_limits` are explicitly open canonical mappings. No authoring before AP-3c2.

### Technical Configuration

Exact top level:

```text
hash_rule · runtime · execution_mode · model_binding · parser · backend
context_cap · parallelism · parameters · environment · mounts · resource_limits
```

`execution_mode` is top-level.

- `runtime={family,image_digest,launch_mode}`: named family, strict digest/token.
- `model_binding={artifact_identity,quantization_build,binding_kind,logical_reference}`: canonical artifact, strict references.
- parser/backend/execution_mode strict tokens; context cap positive int or `model_default` via public grammar.
- parallelism exact TP/PP/DP fields, exact ints `>=1`.
- exact closure excludes device, endpoint, served name, image tag, renderer, host path, state, timestamp and commands.

`parameters` maps target key to exact `{mode,value?}`:
- EXPLICIT requires value, validated through existing target/evidence value contract;
- RUNTIME_DEFAULT forbids value;
- require `targets.require_free_profile_parameter()`;
- target namespace equals runtime family.

Environment exact `{literal_values,binding_refs,secret_refs,deliberately_unset}`. First three are env-name maps; literals strings, refs strict IDs; all name sets pairwise disjoint; unset sorted unique. Secret values impossible.

Mounts exact `{source_binding_ref,target,mode}`, sorted unique; strict source/mode, absolute POSIX container target, no host path.

### Decision map

Key = actual technical-config leaf path. Entry exact:

```text
decision_kind · evidence_record_ids · derivation_record_ids · rationale
```

Kinds: `GUIDANCE_FACT|DERIVED_CONSTRAINT|EMPIRICAL_OBSERVATION|OPERATOR_OVERRIDE|CONTRACT_DEFAULT`. IDs are sorted unique and resolve in supplied Evidence-v2 records: evidence→SOURCE_ASSERTION, derivation→DERIVED_ASSERTION. Parameter/first-class paths match the target directly or via `first_class_field`. CONTRACT_DEFAULT may have no IDs; others require matching support. Rationale non-empty.

Decision/risk/expectation/readiness content affects profile ID, never startup hash.

### UMA/KV

Inspect EXPLICIT values for the three registered memory-fraction parameters:
- `<=0.85`: regular;
- `>0.85 <=0.95`: qualifying referenced source evidence + watch;
- `>0.95`: refuse.

Watch exact `{enabled:true,monitored_target_key,abort_policy_ref}`; target equals elevated key.

Qualifying evidence: FOUND SOURCE_ASSERTION, same target and exact fraction, same platform class, runtime version not UNSPECIFIED, plus RECOMMENDATION, same-platform EMPIRICAL_OBSERVATION, or OPERATOR_OVERRIDE with OPERATOR authority. Vendor authority not required.

### EC computability

Return a deep-copy technical_config projection, hash it independently, and compare using:

```text
MATCHES_DEPLOYED_BASELINE · DIFFERS_REVIEW_ELIGIBLE · NOT_COMPARABLE · STALE
```

Rule mismatch/non-canonical projection => NOT_COMPARABLE; deployed hash not reproducing => STALE; equal rule/projection/hash => MATCHES; otherwise valid comparable config => DIFFERS.

## Tests

Pin parent examples plus negatives for closure/hash tamper, scope mismatch, forbidden fields, first-class duplication, wrong namespace, mode/value iff, env collision, mount safety, bad decision refs, rationale-only hash invariance, memory thresholds/evidence classes, UNSPECIFIED refusal, EC outcomes/non-mutation and immutable dispatch.

Run scoped file, then full gate with `pytest-scoped` / `pytest-exec`.

## Fences / report

No AP-3c2 or launch work. No records, dependencies or git operations. Stop rather than alter approved semantics. Report files/lines, test counts, choices and deviations.