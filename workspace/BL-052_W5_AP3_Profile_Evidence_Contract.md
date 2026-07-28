# BL-052 W5 AP-3 — Profile & Evidence Contract — Concept

**Version:** v0.2 · **Date:** 2026-07-26
**Status:** OPERATOR-APPROVED
**Parent:** `workspace/BL-052_W5_Concept.md` v1.9
**Approval frame:** `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` v1.3, I1–I12
**Current program frame:** Framework v1.4, I1–I13. Contract semantics remain preserved; Profile/Resolved Launch production consumption is due in W5-R4 under §3b.6 and is not already discharged by contract tests.
**Branch:** `feature/bl-052-campaign`
**Review:** ChatGPT Architecture Lead draft · Claude live-code review PASS WITH CHANGES · Gemini architecture review PASS WITH CHANGES · findings consolidated in place · operator approved 2026-07-26

---

## Premises

- **AI-for-AI.** This concept is the cold-start contract for implementation. Every semantic boundary, hash input, refusal condition, cutover rule, and ownership decision is explicit.
- **Roles:** ChatGPT owns architecture, planning, document consistency, Work Orders, and Executor review. Claude Code implements. Gemini is the independent Triangle edge. Mirko is final authority and performs all git operations.
- **No live model execution.** AP-3 performs no PRP, startup test, parser test, profile-validation start, or qualification run. Framework I12 applies without exception.
- **Historical evidence remains immutable.** The 161 schema-v1 records and four SEALED v1 manifests are never edited, reopened, normalized, reordered, or silently replaced.
- **No forced full migration.** Schema v2 does not pretend that missing v1 capture metadata or structured search facts can be reconstructed. v1 and v2 coexist through versioned readers and explicit dependencies.
- **No database implementation.** AP-3 builds pure contracts, validators, projections, relation derivation, manifest sealing, and CLI validation. The E³ event ledger remains S2.
- **No renderer implementation.** AP-3 defines the exact input and output contracts. W6 implements runtime renderers.
- **Dependency direction:**

```text
Harvest Evidence Contract v2
        ↓
Profile Record v1
        ↓
Technical Configuration projection
        ↓
Resolved Launch Descriptor v1
        ↓
W6 renderer artifacts
        ↓
S2 authorization and execution binding
        ↓
W8 qualification
```

- **One-owner rule:**
  - source facts, derived assessment constraints, and candidate profiles: E³/LLMAC;
  - executable rendering and runtime lifecycle: W6/EC/S2;
  - authorization and production adoption: operator, later MK;
  - operational production observation: Epoptis;
  - deployed profile truth after promotion: EC Registry.

### Glossary

| Term | Meaning |
|---|---|
| Evidence Record | Immutable source assertion, derived assertion, or harvest-coverage reference |
| Profile Record | Immutable E³ specification of one candidate configuration plus its evidence-backed rationale |
| Technical Configuration | Canonical configuration whose digest is `startup_profile_hash` |
| Deployment Configuration Projection | The same canonical Technical Configuration stored by EC after promotion |
| Resolved Launch Descriptor | Device-bound, renderer-produced exact launch description |
| Target Definition | Stable definition of an evidence target or runtime-native parameter |
| Effective View | Deterministic projection over immutable records and relations |
| Coverage Reference | Record proving where harvest coverage resides without transferring a factual claim |
| Renderer | W6 strategy converting a Profile Record into runtime artifacts |
| Runtime Target | One campaign cell’s exact subject, runtime build, platform, and profile variant binding |

---

## 1. Context

W5 currently has a structurally valid Harvest Schema v1 and a historical S1 snapshot contract. Wave 1 exposed limits that prevent safe S2/W8 use:

- runtime family alone cannot distinguish NGC vLLM, `gemma4-cu130`, and `cu130-nightly`;
- external issues may mention exact, ranged, or no runtime version;
- source location is currently mistaken for factual applicability;
- `NOT_APPLICABLE` conflates source absence and runtime incompatibility;
- excerpts lack a mandatory machine-readable claim;
- `supersedes` exists, but no deterministic effective view does;
- base-model coverage currently depends on Path-Log telemetry;
- URL and issue sources are not structurally versioned;
- generated outputs such as `trtllm-serve serve --help` have no truthful locator;
- search scope is free text;
- authority, target vocabulary, and source-digest semantics are underdefined;
- historical startup hashes mix technical configuration with device and endpoint bindings;
- EC cannot yet independently reproduce the candidate hash after promotion;
- the current UMA/KV safety rule is tied to the historical snapshot contract;
- only two historical PRP descriptors have repository-reproducible launch descriptions.

AP-3 introduces new contracts without rewriting historical identity or claiming evidence that was never captured.

### In scope

1. Target Definition contract.
2. Harvest Evidence Contract v2.
3. Typed applicability, authority, source capture, locator, relations, and search scope.
4. Deterministic effective-state derivation.
5. Manifest v2 and machine-enforced sealing.
6. Profile Record v1.
7. EC-computable `startup_profile_hash`.
8. UMA/KV safety validation and risk controls.
9. Validation Expectations contract.
10. Resolved Launch Descriptor v1.
11. Versioned bridge from SEALED v1 evidence to v2.
12. Pure validators, projections, CLI validation, fixtures, and tests.

---

## 2. IST — Frozen Ground Truth

### 2.1 Harvest Schema v1

| Fact | Live-code basis |
|---|---|
| Applicability contains only `model`, runtime family, and platform class | `Gepetto/E3/llmac/harvest.py`, `APPLICABILITY_FIELDS` |
| Exact model applicability is indirectly inferred from the source locator | `_validate_applicability()` comment |
| Runtime applicability cannot express image or runtime version | `RUNTIMES = RUNTIME_FAMILIES + ("ALL",)` |
| Locator variants are limited to `hf_repo`, `container_image`, and `url` | `LOCATOR_VARIANTS` |
| Generated output has no locator | absence in `LOCATOR_VARIANTS` |
| File spans inside large documents are not structurally addressable | optional path fields only |
| `source_digest`, `retrieved_at`, and `target` are non-empty strings only | `validate_record()` |
| `search_scope` is free text | `_validate_conditionals()` |
| Only `supersedes` exists as a relation | v1 required fields |
| Corpus validation covers duplicate IDs and dangling supersedes only | `validate_corpus()` |
| No cycle, fork, symmetric conflict, or effective-view logic exists | absence in v1 |
| `NOT_APPLICABLE` mixes two different meanings | status model plus Wave-1 findings |
| `FOUND` requires an excerpt but no structured semantic claim | v1 conditionals |

### 2.2 Snapshot and startup hash

| Fact | Live-code basis |
|---|---|
| Historical launch descriptor includes image, parameters, env names, mounts, model path/revision, parser/backend, context, endpoint, and device ID | `subjects.py`, `LAUNCH_DESCRIPTOR_FIELDS` |
| `startup_profile_hash` hashes the complete historical descriptor | `startup_profile_hash()` |
| Device ID therefore contributes both to startup hash and separately to `subject_id` | `LAUNCH_DESCRIPTOR_FIELDS` plus `_subject_id_axes()` |
| Environment values are absent; only names are represented | `validate_environment_names()` |
| Parameter names are unrestricted dictionary keys | `validate_parameter_provenance()` |
| S1 snapshots are `MANUAL_PRP` and never qualification-eligible | `validate_snapshot()` |
| `PROFILE_HASH_AUTHORITIES` contains an unused anticipatory `W5_PROFILE` token | `subjects.py` |
| Current snapshot schema remains historical S1 machinery | S1 closure and W5 v1.1 |

### 2.3 Canonicalization and identity

| Fact | Live-code basis |
|---|---|
| Canonical hashing already exists | `identity.py`, `canonical_bytes()` and `sha256_id()` |
| Canonical JSON sorts keys and rejects unordered or non-finite values | `_check_canonicalizable()` |
| ML A1 fixes `subject_id` axes | `MEASUREMENT_LOGIC.md` A1 |
| API served-model name is derived and not an identity input | `derive_served_model_name()` |

### 2.4 Frozen corpus

- Four schema-v1 manifests are SEALED:
  - Nemotron-Super: 42 records;
  - Qwen3-Next: 23;
  - Gemma-4-31B: 38;
  - Qwen3.6 family: 58.
- Total: 161 records, zero validator-invalid.
- Existing declared harvest coverage: 84/84 family-level cells.
- Some base coverage currently lives in Path-Log telemetry.
- v1 records remain valid historical evidence after v2 lands.
- A v2 successor must target the **effective v1 head**, not a superseded ancestor.

---

## 3. Architecture

## 3.1 Four contracts

| Contract | Purpose | Identity |
|---|---|---|
| **Evidence Record v2** | What a source, observation, or derivation states | `record_id` |
| **Profile Record v1** | Why E³ selected one candidate configuration | `profile_record_id` |
| **Technical Configuration** | What makes two startup configurations technically equivalent | `startup_profile_hash` |
| **Resolved Launch Descriptor v1** | What W6/S2 will execute on a concrete device binding | `resolved_launch_hash` |

A source correction must not automatically create a new technical subject. A changed technical parameter must create a new technical identity. A changed host path or endpoint must be visible without pretending that the model configuration changed.

## 3.2 Target Definition contract

Evidence and Profile Records share one definition registry, but first-class profile fields are not duplicated as free runtime parameters.

### Target classes

```text
TargetDefinition
  key
  kind
  native_name
  semantic_role
  profile_destination
  value_contract
```

`kind`:

```text
RUNTIME_PARAMETER
MODEL_CONFIG
CAPABILITY
SUPPORT
DEFECT
LINEAGE
BEHAVIOR
IDENTITY
DOCUMENTATION
```

`profile_destination`:

```text
RUNTIME_PARAMETER
FIRST_CLASS_FIELD
EVIDENCE_ONLY
```

### Runtime-native targets

Examples:

```text
vllm.gpu_memory_utilization
vllm.max_model_len
vllm.max_num_batched_tokens
vllm.quantization

trtllm.kv_cache_free_gpu_memory_fraction
trtllm.max_seq_len

sglang.mem_fraction_static
sglang.context_length
```

Runtime-native names remain exact. No abbreviations such as `gmu`.

### First-class profile fields

These are represented once in `technical_config`, not again in `parameters`:

```text
technical_config.context_cap
technical_config.parallelism.tensor_parallel_size
technical_config.parser
technical_config.backend
technical_config.execution_mode
```

Evidence may still use native targets such as `vllm.max_model_len`. Its Target Definition maps:

```text
semantic_role: context_cap
profile_destination: FIRST_CLASS_FIELD
```

The Profile Record’s decision map then binds that evidence to `technical_config.context_cap`.

### Non-parameter targets

Examples:

```text
runtime.support_status
runtime.known_issue
runtime.quantization_detection
model.lineage
model.quantization_algorithm
model_config.quant_algo
tool_call.carried_by
runtime.parser_activation
runtime.backend_activation
```

### Quantization dimensions remain separate

| Dimension | Meaning |
|---|---|
| `quantization_build` | Artifact/subject identity |
| `vllm.quantization` | Requested runtime parameter |
| `model_config.quant_algo` | Model configuration declaration |
| `runtime.quantization_detection` | Observed runtime detection |
| `validation_expectations.quantization` | Expected observation contract |

These are related but never merged.

### Definition lifecycle

- Target definitions are append-only.
- A changed meaning requires a new key.
- Adding a key does not require an Evidence Schema version bump.
- Alias spellings are rejected.
- Existing definitions become immutable after first record use.

## 3.3 Evidence Record v2

Evidence Record v2 is a discriminated union.

### Variant A — `SOURCE_ASSERTION`

Represents a direct source statement, structured absence result, or legitimate lack of a source surface.

```text
record_schema_version = 2
record_kind           = SOURCE_ASSERTION
record_id
applicability
source_class
source_locator
source_capture
authority
status
target_key
claim
observation_kind
evidence_tier
confidence
excerpt
search_scope
reason
relations
```

Conditional rules:

| Condition | Required |
|---|---|
| `status=FOUND` | `claim`, `excerpt` |
| `status=ABSENT_VERIFIED` | `search_scope` |
| `status=SOURCE_NOT_APPLICABLE` | `reason` |

Statuses:

| Status | Meaning |
|---|---|
| `FOUND` | Source carries a positive machine-readable assertion |
| `ABSENT_VERIFIED` | Structured search completed without a relevant assertion |
| `SOURCE_NOT_APPLICABLE` | This source class legitimately has no applicable source surface |

An unsupported runtime/model combination is not `SOURCE_NOT_APPLICABLE`. It is a positive assertion:

```text
status: FOUND
target_key: runtime.support_status
claim:
  kind: FACT
  value: UNSUPPORTED
```

### Variant B — `DERIVED_ASSERTION`

Represents a deterministic applicability transfer, constraint, or interpretation derived from other records.

```text
record_schema_version = 2
record_kind           = DERIVED_ASSERTION
record_id
applicability
target_key
claim
derivation_rule
rule_version
input_record_ids
confidence
relations
```

Rules:

- all inputs resolve;
- derivation rule and version are mandatory;
- it carries no source locator, source class, source capture, excerpt, or evidence tier;
- it may broaden applicability only when the derivation rule explicitly justifies that broadening;
- it never impersonates source evidence.

### Variant C — `COVERAGE_REFERENCE`

Represents deliberate harvest coverage without transferring a claim.

```text
record_schema_version = 2
record_kind           = COVERAGE_REFERENCE
record_id
applicability
source_class
covered_by_record_ids
rationale
transfer_claim = false
relations
```

Rules:

- `transfer_claim` is fixed to `false`;
- the record proves where harvest work resides;
- it does not assert that base guidance applies to a derivative;
- factual transfer requires a separate `DERIVED_ASSERTION`.

### Authoring macro

The semantic separation remains. Tooling may author both records atomically:

```text
llmac harvest derive-applicability
```

The command produces:

1. one `COVERAGE_REFERENCE`;
2. one `DERIVED_ASSERTION`;
3. validated cross-references;
4. one authoring report.

This reduces operator repetition without merging two truths.

## 3.4 Applicability contract

Applicability answers **what an assertion applies to**. Locator answers **where it was obtained**. One is never inferred from the other.

### Subject selector

```text
subject:
  scope: EXACT | FAMILY | ALL
  artifact_identity: required for EXACT
  model_family: required for FAMILY
```

Rules:

- `EXACT` uses canonical artifact identity.
- `FAMILY` is legal only where the source itself makes a family-level assertion.
- A base-model statement does not automatically apply to a quant, instruct model, or fine-tune.
- Derived variants use Coverage References until explicit applicability is established.
- `ALL` is restricted to genuinely model-independent assertions.

### Runtime selector

```text
runtime:
  family: vllm | trtllm | sglang | ALL

  version:
    scope: EXACT | RANGE | ALL | UNSPECIFIED
    exact: required for EXACT
    range: required for RANGE
    scheme: required for RANGE

  image_digest: exact sha256 digest | null
```

Semantics:

| Scope | Meaning |
|---|---|
| `EXACT` | Source explicitly binds to one runtime version |
| `RANGE` | Source explicitly states a machine-readable version range |
| `ALL` | Source is genuinely runtime-version-independent |
| `UNSPECIFIED` | Source names no runtime version |

Rules:

- container documentation binds to exact version and exact image digest;
- issue evidence never silently widens to another version;
- `UNSPECIFIED` records are leads or hypotheses only;
- an `UNSPECIFIED` record cannot alone authorize a profile, reject a cell, or prove version-specific incompatibility;
- applying such a record to a concrete build requires a `DERIVED_ASSERTION` or local observation;
- a later confirmation on a concrete version creates a new assertion linked by `CORROBORATES`;
- a documented fix creates a new assertion linked by `RESOLVES`.

### Platform selector

```text
platform:
  device_class: dgx_spark | proart_p16 | ALL
  hardware_profile_hash: optional
  device_descriptor_digest: optional
```

Rules:

- device class is not physical device identity;
- exact local observations carry an observation reference and may include hardware/descriptor digests;
- `device_id` belongs to run/observation binding;
- governance client identity never appears here.

## 3.5 Claim contract

Every `FOUND` Source Assertion contains provenance and a machine-readable semantic projection.

```text
claim:
  kind: FACT | RECOMMENDATION | REQUIREMENT |
        PROHIBITION | OBSERVATION | DEFAULT
  value: canonical JSON scalar, list, or object
  unit: optional
```

The excerpt remains provenance. The claim is the agent-consumable reading.

## 3.6 Authority, tier, and confidence

These are independent axes.

### Authority

```text
authority:
  kind: PUBLISHER | VENDOR | PROJECT_MAINTAINER |
        COMMUNITY_AUTHOR | ISSUE_REPORTER |
        LOCAL_OBSERVATION | OPERATOR | DERIVATION_RULE
  id: stable namespaced actor identifier
```

Allowed ID grammar:

```text
<namespace>:<canonical-value>
```

Allowed namespaces initially:

```text
org
project
github
device
operator
rule
```

Namespace is lowercase. The value uses the provider’s canonical spelling and a strict reference-character allowlist. Free prose is rejected.

### Evidence tier

1. `OFFICIAL_DOC`
2. `REPRODUCIBLE_ISSUE`
3. `INDEPENDENT_EVAL`
4. `COMMUNITY_REPORT`
5. `FORUM_LEAD`

### Confidence

```text
HIGH
MEDIUM
LOW
```

Confidence means applicability confidence. It is not source prestige. No effective-view algorithm automatically chooses a winner by authority, tier, or confidence.

## 3.7 Source locator and capture

### Locator variants

| Variant | Required content |
|---|---|
| `hf_repo` | repo ID, immutable revision, optional path |
| `container_image` | image digest, optional path |
| `url_capture` | URL plus source-version metadata |
| `generated_output` | producer image digest, ordered argv, output stream |

The validator treats generated `argv` as captured data and never executes it.

### Structured source span

Every locator may carry:

```text
span:
  kind: LINES | TEXT_ANCHOR | JSON_POINTER
  start: ...
  end: ...
  value: ...
```

### Source capture

```text
source_capture:
  sha256: lowercase 64-hex
  byte_length: non-negative integer
  media_type: stable token
  captured_at: UTC RFC3339, second precision, Z
  raw_artifact_ref: evidence-root-relative reference
```

Rules:

- digest covers exact captured bytes;
- no line-ending or Unicode normalization;
- no reserialization before hashing;
- excerpt content remains part of `record_id`;
- raw capture is purgeable only under Framework I10.

### URL source version

```text
source_version:
  kind: COMMIT | ETAG | LAST_MODIFIED |
        ISSUE_UPDATED_AT | CAPTURE_ONLY
  value: non-empty string
```

`CAPTURE_ONLY` is explicit when no immutable publisher-side version exists.

## 3.8 Structured search scope

`ABSENT_VERIFIED` requires:

```text
search_scope:
  method: EXACT_GREP | REPOSITORY_SEARCH | ISSUE_SEARCH |
          DOC_TREE_SCAN | INDEX_SCAN
  boundary: structured source/tracker/repository selector
  queries: ordered non-empty list
  searched_fields: ordered list
  candidate_hit_count: integer
  inspected_hit_count: integer
  exclusions: optional ordered list
  searched_at: UTC RFC3339 Z
```

Rules:

- free-text search scope is rejected;
- candidate and inspected counts remain distinct;
- absence is version-bound;
- Path Logs remain process telemetry but are not evidence and are never seal inputs.

There is no `LEGACY_V1_FREETEXT` exception in v2. v1 absences without reconstructable structured search data stay v1 evidence.

## 3.9 Relations and effective view

### Relation types

| Relation | Direction |
|---|---|
| `SUPERSEDES` | directed |
| `CORROBORATES` | semantically symmetric |
| `CONFLICTS_WITH` | semantically symmetric |
| `RESOLVES` | directed |
| `DERIVED_FROM` | directed |

Because older immutable records cannot be edited, `CORROBORATES` and `CONFLICTS_WITH` may be declared by only the newer record. The Effective View exposes both relations bidirectionally.

### Validation rules

- all relation targets resolve within the corpus or declared sealed dependencies;
- self-relations are rejected;
- `SUPERSEDES` is acyclic;
- a record may have multiple historical ancestors;
- two active successors of the same head that do not supersede one another create `SUCCESSOR_FORK`;
- `SUCCESSOR_FORK` blocks sealing;
- active conflicts remain valid evidence and do not block sealing;
- file order, manifest order, timestamp, source tier, and confidence never choose an effective winner.

### Effective View

```text
active_records
superseded_records
successor_forks
active_conflicts
corroboration_sets
resolved_relations
coverage_map
dependency_errors
```

The view is deterministic and independent of input order. S2 later persists and indexes these semantics; it does not redefine them.

## 3.10 Manifest v2 and sealing

Manifest v2 declares concrete evidence-cell Runtime Targets rather than a global Cartesian product over runtime builds. A manifest Runtime Target binds one exact subject/runtime/image axis for evidence coverage; it does **not** by itself designate a device-resident artifact, authorize a launch, or admit the subject to W8. Campaign candidacy remains an independent W8/column-opening decision.

```text
manifest_schema_version = 2
manifest_state          = OPEN | SEALED

scope:
  platform_class

  runtime_targets:
    - subject_ref
      runtime_family
      runtime_version
      image_digest
      profile_variant

  source_classes

record_ids
dependency_manifests
sealed_at
manifest_digest
```

Examples:

- Gemma × vLLM → `gemma4-cu130`;
- Nemotron × vLLM → `cu130-nightly`;
- regular vLLM cells → NGC 26.06;
- TRT cells → rc22;
- SGLang cells → 26.06.

Alternative-build evidence may remain in the corpus without automatically enlarging the campaign matrix.

### Cell key

```text
runtime_target × source_class
```

The expected cell count is derived from the declared scope. It is never hardcoded as `84`.

### Seal conditions

Every declared cell contains either:

1. an effective terminal `SOURCE_ASSERTION`; or
2. an effective `COVERAGE_REFERENCE`.

Additional requirements:

- all records validate;
- all relations resolve;
- no supersedes cycle;
- no successor fork;
- all dependencies are SEALED;
- no dependency cycle;
- record IDs are sorted;
- digest reproduces;
- Path Logs are not consulted.

### Historical manifests

- v1 manifests stay unchanged.
- v2 manifests may depend on SEALED-v1 manifests.
- v2 never overwrites v1 filenames or digests.
- Manifest order has no semantic meaning.

## 3.11 Profile Record v1

```text
profile_schema_version = 1
profile_record_id
profile_scope
technical_config
startup_profile_hash
decision_map
risk_controls
validation_expectations
readiness_policy
```

### Profile scope

```text
profile_scope:
  artifact_identity
  quantization_build
  platform_class
  profile_variant
```

`profile_variant` is explicit. Gemma text-only is therefore a named variant, not a hidden workaround.

### Technical Configuration

```text
technical_config:
  hash_rule: llmac-startup-profile@v1

  runtime:
    family
    image_digest
    launch_mode

  execution_mode

  model_binding:
    artifact_identity
    quantization_build
    binding_kind
    logical_reference

  parser
  backend
  context_cap

  parallelism:
    tensor_parallel_size
    pipeline_parallel_size
    data_parallel_size

  parameters:
    <runtime-native-target-key>:
      mode: EXPLICIT | RUNTIME_DEFAULT
      value: required for EXPLICIT

  environment:
    literal_values
    binding_refs
    secret_refs
    deliberately_unset

  mounts:
    - source_binding_ref
      target
      mode

  resource_limits
```

### Technical-configuration rules

**Architecture clarification 2026-07-26:** `execution_mode` is the first-class path `technical_config.execution_mode`, matching §3.2 and the committed Target Definition registry. Its earlier indentation beneath `runtime` was a structural typo; `runtime` owns `family`, `image_digest`, and `launch_mode`.

- no shell command strings;
- no secret values;
- no physical `device_id`;
- no concrete device descriptor;
- no resolved host path;
- no endpoint allocation;
- no served-model-name projection;
- no renderer implementation reference;
- no runtime state;
- first-class fields are not duplicated in `parameters`;
- `RUNTIME_DEFAULT` records intentional omission;
- set-like arrays are sorted;
- runtime-native parameter keys are validated against Target Definitions.

### Environment validation

- environment names use the existing strict env-name grammar;
- `literal_values`, `binding_refs`, `secret_refs`, and `deliberately_unset` are pairwise disjoint;
- literal values must be strings;
- binding and secret references use strict non-executable reference grammar;
- secret values are structurally impossible;
- the environment block is part of `startup_profile_hash`.

### Decision map

```text
decision_map:
  <technical-config-path>:
    decision_kind: GUIDANCE_FACT | DERIVED_CONSTRAINT |
                   EMPIRICAL_OBSERVATION |
                   OPERATOR_OVERRIDE | CONTRACT_DEFAULT
    evidence_record_ids
    derivation_record_ids
    rationale
```

Decision evidence and rationale are not part of `startup_profile_hash`. They are part of `profile_record_id`.

## 3.12 UMA/KV safety contract

Runtime-native memory-fraction parameters are startup-hash inputs.

| Value | Rule |
|---|---|
| `≤ 0.85` | regular admissible range |
| `> 0.85 and ≤ 0.95` | requires qualifying evidence plus explicit risk control |
| `> 0.95` | unconditional REFUSE |

Qualifying evidence above 0.85 must target the exact parameter or semantic role, apply to the same platform class, not rely solely on `version.scope=UNSPECIFIED`, and be a source-backed recommendation, same-platform empirical observation, or explicit operator override.

Publisher/Vendor authority is not mandatory. This preserves the operator ruling that reproducible Spark-specific community evidence may be more useful than a generic multi-GPU vendor recipe.

```text
risk_controls:
  uma_freeze_watch:
    enabled: true
    monitored_target_key
    abort_policy_ref
```

Risk controls are Profile Record content, not startup-hash inputs. Missing controls above 0.85 refuse profile authorization.

## 3.13 Validation Expectations

```text
validation_expectations:
  parser
  backend
  quantization
  served_model_name_rule
```

### Parser and backend

```text
parser:
  requested_value
  confirmation_mode: REQUIRED | KNOWN_UNOBSERVABLE | NOT_APPLICABLE
  evidence_record_ids

backend:
  requested_value
  confirmation_mode: REQUIRED | KNOWN_UNOBSERVABLE | NOT_APPLICABLE
  evidence_record_ids
```

Under frozen ML v1.1, `KNOWN_UNOBSERVABLE` does not become PASS. A qualification run remains INVALID or blocked under the applicable telemetry rule. Final resolution belongs to the ML-v1.2 agenda.

### Quantization expectation

```text
quantization:
  expected_values: sorted unique list
  match_mode: EXACT_SET | CONTAINS_ALL | ANY
```

Default: `EXACT_SET`.

### Gemma text-only ruling

Gemma-4 is a BL-052 text candidate. Text-only or multimodal-neutralizing flags are explicit technical parameters and startup-hash inputs. No multimodal conclusion may be inferred.

## 3.14 Hash rules

### `profile_record_id`

Rule: `llmac-profile-record@v1`.

Hash over complete canonical Profile Record content excluding the ID field itself.

### `startup_profile_hash`

Rule: `llmac-startup-profile@v1`.

Hash only over canonical `technical_config`.

| Included | Excluded |
|---|---|
| artifact identity | evidence references |
| quantization build | rationale |
| runtime family | profile state |
| runtime image digest | image tag |
| execution mode | renderer ID/code digest |
| launch mode | physical device ID |
| parser/backend | device descriptor |
| context cap | resolved host paths |
| parallelism | endpoint allocation |
| explicit runtime parameters | served-model-name projection |
| explicit runtime-default modes | readiness timeout |
| environment literals | safety monitoring controls |
| binding references | sampling/request parameters |
| secret reference names | timestamps |
| logical mount bindings | generated script/spec bytes |
| resource limits | raw observations |

### `resolved_launch_hash`

Rule: `llmac-resolved-launch@v1`.

Hash over the exact Resolved Launch Descriptor excluding its own hash and secret values.

### Generated artifact digest

Hash over exact script/spec bytes. It verifies rendering and is not a `subject_id` axis.

### Historical hash rules

- MANUAL_PRP startup hashes remain unchanged.
- The historical `W5_PROFILE` token in `subjects.py` remains untouched and unused.
- It is documented as an obsolete anticipatory hook and added to AP-F.
- New W5 profiles use only `llmac-startup-profile@v1`.

## 3.15 EC computability mapping

After promotion, EC Registry stores the same canonical Deployment Configuration Projection as E³’s `technical_config` and computes the hash independently.

| Hash input | EC source |
|---|---|
| artifact identity | deployed profile |
| quantization build | deployed profile |
| runtime family | deployed profile |
| image digest | deployed profile |
| execution mode | deployed profile |
| launch mode | deployed profile |
| parser/backend | deployed profile |
| context cap | deployed profile |
| parallelism | deployed profile |
| runtime-native parameters and explicit defaults | deployed profile |
| environment literals | deployed profile |
| binding references | deployed profile |
| secret-reference names | deployed profile |
| logical mount bindings | deployed profile |
| resource limits | deployed profile |

Rules:

- EC stores the canonical structured projection, not only the hash.
- EC computes the hash using the same rule and canonicalizer.
- E³ and EC compare rule ID, canonical projection, and digest.
- A field EC cannot store or derive deterministically is not permitted in `technical_config`.
- Device paths, endpoint allocations, and renderer details remain outside the comparison.

Required comparison outcomes:

```text
MATCHES_DEPLOYED_BASELINE
DIFFERS_REVIEW_ELIGIBLE
NOT_COMPARABLE
STALE
```

## 3.16 Profile state

Profile state is not mutable Profile Record content. Separate append-only events reference `profile_record_id`:

```text
DRAFT
AUTHORIZED
SUPERSEDED
REJECTED
```

W5 creates DRAFT records. S2 later stores authorization as an authorized specification event.

## 3.17 Resolved Launch Descriptor v1

```text
resolved_launch_schema_version = 1
profile_record_id
startup_profile_hash

renderer:
  renderer_id
  renderer_version
  renderer_code_digest

device_binding:
  device_id
  device_descriptor_ref

runtime_identity:
  image_tag
  image_digest
  runtime_version
  trt_dual_identity

entrypoint_argv
command_argv

environment:
  literal_values
  resolved_binding_values
  secret_refs

mounts
resource_limits
endpoint
derived_api_identity

resolved_launch_hash
generated_artifact_refs
```

Rules:

- entrypoint and command are ordered string arrays;
- shell command strings are forbidden;
- image tag and digest are present;
- TRT dual identity is present when applicable;
- non-secret environment values are resolved;
- secret references remain references only;
- mount source paths are resolved here;
- device and descriptor bindings are explicit;
- endpoint is explicit;
- API identity is derived;
- renderer code and version are pinned;
- generated artifact digests are referenced.

S2 verifies Profile Record ID, startup-profile hash, resolved-launch hash, image digest, device descriptor reference, and generated artifact digest before start.

## 3.18 Versioned v1→v2 bridge

AP-3 does not claim that all 161 v1 records can be honestly rewritten as fully structured v2 records.

Rules:

- all v1 records and manifests remain byte-identical;
- versioned readers support v1 and v2;
- v2 records are created only where required facts are available, a correction is needed, exact Runtime Target binding is needed, Coverage References replace Path-Log-only coverage, or Derived Assertions express explicit applicability;
- no v2 field is invented;
- no hidden re-harvest occurs under the name migration;
- v1 absences without structured search data stay v1 evidence;
- v2 manifests depend on SEALED-v1 manifests where required;
- every v2 successor targets the effective v1 head;
- a superseded v1 ancestor is never selected directly.

---

## 4. Binding decisions

| ID | Decision |
|---|---|
| **D1** | Evidence, Profile, Technical Configuration, and Resolved Launch are separate contracts |
| **D2** | Applicability never derives from Source Locator |
| **D3** | Runtime applicability uses `EXACT`, `RANGE`, `ALL`, or `UNSPECIFIED`; no invented version |
| **D4** | `UNSPECIFIED` evidence is hypothesis material, not direct authorization or rejection evidence |
| **D5** | Runtime fixes use new assertions plus `RESOLVES`; historical defects remain visible |
| **D6** | `SOURCE_NOT_APPLICABLE` replaces ambiguous `NOT_APPLICABLE` |
| **D7** | Every `FOUND` Source Assertion carries a typed claim |
| **D8** | Authority, tier, and confidence remain independent |
| **D9** | Target definitions are shared; first-class fields are not duplicated as runtime parameters |
| **D10** | Quantization build, runtime flag, model config, runtime detection, and expectation remain separate |
| **D11** | Base coverage never transfers factual applicability |
| **D12** | Coverage plus derivation may be authored by one macro but remain two records |
| **D13** | File order, timestamp, tier, and confidence never choose effective truth |
| **D14** | Conflict and corroboration are exposed symmetrically by the Effective View |
| **D15** | Active conflicts remain sealable; successor forks do not |
| **D16** | Source digest hashes exact captured bytes |
| **D17** | Generated command output gets its own locator |
| **D18** | Full v1→v2 conversion is not required and missing facts are never invented |
| **D19** | Manifest scope uses concrete Runtime Targets |
| **D20** | Profile rationale changes do not change startup identity |
| **D21** | KV/memory fractions are startup-hash inputs |
| **D22** | Values above 0.85 require evidence and monitoring; values above 0.95 are refused |
| **D23** | Physical device, endpoint, renderer, and resolved paths are not startup-hash inputs |
| **D24** | EC stores the same canonical Technical Configuration and computes the hash independently |
| **D25** | Parser/backend observability gaps may be represented but never converted into false PASS evidence |
| **D26** | Quantization expectations have explicit match semantics |
| **D27** | Gemma-4 is text-only within BL-052; limiting flags are explicit hash inputs |
| **D28** | Historical MANUAL_PRP identities and the unused `W5_PROFILE` hook remain untouched |
| **D29** | Profile state is append-only and separate from specification |
| **D30** | Wave-1 bridge work is cut per manifest, not treated as one bulk package |

---

## 5. Module layout

```text
Gepetto/E3/llmac/contracts/
  __init__.py
  targets.py
  applicability.py
  evidence_v2.py
  effective_view.py
  manifest_v2.py
  profile_v1.py
  resolved_launch_v1.py
```

| Module | Responsibility |
|---|---|
| `targets.py` | Target definitions and naming |
| `applicability.py` | Subject/runtime/platform selectors |
| `evidence_v2.py` | Three Evidence Record variants |
| `effective_view.py` | Relation graph and deterministic effective state |
| `manifest_v2.py` | Runtime Target scope and seal gate |
| `profile_v1.py` | Profile Record, safety, expectations, EC projection |
| `resolved_launch_v1.py` | Device-bound launch contract |

Existing modules:

| File | Treatment |
|---|---|
| `harvest.py` | remains schema-v1 reader/validator |
| `subjects.py` | remains historical S1 contract |
| `identity.py` | canonical hashing reused; only generic validation helpers may be added |
| `cli.py` | dispatch for versioned validation and sealing |

No file may exceed the 1000-line refactor threshold.

---

## 6. Execution packages

| Package | Executor | Content |
|---|---|---|
| **AP-3a1** | **CC Windows** | Target Definitions, applicability selectors, strict actor IDs |
| **AP-3a2** | **CC Windows** | Evidence variants, claims, locators, source capture, structured search |
| **AP-3b** | **CC Windows** | Relations, symmetric view projection, cycles/forks, Manifest v2, seal gate |
| **AP-3c1** | **CC Windows** | Profile Record, Technical Configuration, EC computability, UMA/KV controls |
| **AP-3c2** | **CC Windows** | Validation Expectations and Resolved Launch Descriptor |
| **AP-3e1** | **CC Windows** | Nemotron v1/v2 bridge |
| **AP-3e2** | **CC Windows** | Qwen3-Next v1/v2 bridge |
| **AP-3e3** | **CC Windows** | Gemma v1/v2 bridge |
| **AP-3e4** | **CC Windows** | Qwen3.6-family v1/v2 bridge |

No AP-3 package requires CC Spark. Device-side byte acquisition is outside AP-3 unless a later bridge package discovers genuinely missing source material; such a discovery must stop rather than silently launch a new harvest.

Every package receives one ≤5 KiB Work Order, one bounded target, the applicable T0/T1/T2/T3 gate from `master.md` §2, Architecture Lead review, and operator commit.

---

## 7. Acceptance criteria

### AP-3a1

- every selector field has a closed or explicitly open contract;
- `UNSPECIFIED` runtime version has tested consumer restrictions;
- target aliases are rejected;
- first-class profile fields cannot also appear as runtime parameters;
- quantization dimensions remain distinct;
- authority IDs use strict namespaced grammar.

### AP-3a2

- all three Evidence variants validate;
- `FOUND` without a typed claim is rejected;
- generated output is reproducibly locatable;
- exact-byte capture digest is enforced;
- free-text search scope is rejected.

### AP-3b

Seal refuses missing Runtime Target cells, dangling relations, cycles, successor forks, unsealed dependencies, dependency cycles, and Path-Log-only coverage. Effective View is input-order independent and exposes conflict/corroboration symmetrically.

### AP-3c1

```text
same technical config + different rationale
→ same startup_profile_hash
→ different profile_record_id

different gpu_memory_utilization
→ different startup_profile_hash
→ different profile_record_id

same Profile Record projected into EC
→ identical independently computed startup_profile_hash
```

Memory validation:

- `0.85` accepted without elevated controls;
- `0.92` accepted only with qualifying evidence and freeze watch;
- `0.96` refused;
- version-unspecified evidence alone cannot authorize `0.92`.

### AP-3c2

```text
resolved host path change
→ same startup_profile_hash
→ different resolved_launch_hash

endpoint change
→ same startup_profile_hash
→ different resolved_launch_hash

technical parameter change
→ different startup_profile_hash
→ different resolved_launch_hash
```

Validation Expectations:

- `EXACT_SET`, `CONTAINS_ALL`, and `ANY` tested;
- `KNOWN_UNOBSERVABLE` never evaluates as confirmed;
- env namespaces are pairwise disjoint;
- secret values cannot enter either contract.

### AP-3e1–e4

Across all four packages:

```text
v1 files modified:                    0
v1 records reachable:              161
v1 manifests reachable:              4
invented v2 fields:                   0
v2 successors target effective head: 100 %
successor forks:                      0
declared Runtime Target cells:        100 % resolvable
```

No fixed `84` is embedded in validator logic. Actual counts come from each v2 manifest scope.

---

## 8. Hash-boundary test matrix

| Change | Profile Record ID | Startup Profile Hash | Resolved Launch Hash |
|---|:---:|:---:|:---:|
| Evidence rationale | changes | stable | stable |
| Evidence reference | changes | stable | stable |
| `gpu_memory_utilization` | changes | changes | changes |
| Parser/backend | changes | changes | changes |
| Context cap | changes | changes | changes |
| Runtime image digest | changes | changes | changes |
| Image tag only, same digest | changes | stable | changes |
| Validation expectation only | changes | stable | stable |
| Readiness timeout | changes | stable | changes if rendered |
| Risk-control policy | changes | stable | changes if rendered |
| Device ID | stable | stable | changes |
| Device descriptor | stable | stable | changes |
| Host cache path | stable | stable | changes |
| Endpoint port | stable | stable | changes |
| Renderer code version | stable | stable | changes |
| Secret value | impossible | impossible | impossible |
| Secret reference name | changes | changes | changes |
| Served-model-name projection | stable | stable | changes |
| Text-only Gemma limiting flag | changes | changes | changes |

---

## 9. Test gate

```powershell
Set-Location D:\Lab

uv run --locked python -m pytest `
  Gepetto\config\tests `
  Gepetto\EC `
  Gepetto\M2 `
  Gepetto\persistence\tests `
  Gepetto\MK `
  Gepetto\tests `
  tests\e3 `
  -v `
  --basetemp=D:\Temp\pytest-exec
```

Latest documented baseline before AP-3: **4666 passed + 21 skipped**.

Mirko’s elevated commit gate retains `D:\Temp\pytest-gepetto`.

Mandatory negative tests include Applicability inferred from Locator, version-less issue treated as exact evidence, `SOURCE_NOT_APPLICABLE` used for unsupported runtime, `FOUND` without claim, free-text search scope, CRLF/LF conflation, successor fork, missing symmetric conflict projection, target alias, first-class field duplicated as parameter, env collisions, secret values, `KNOWN_UNOBSERVABLE` treated as PASS, `0.92` without evidence/watch, and a v2 successor targeting a superseded v1 ancestor.

---

## 10. Coding Invariants

| # | Invariant | Verdict |
|---|---|:---:|
| 1 | Interface First | PASS |
| 2 | Semantic Ownership | PASS |
| 3 | Observable Encapsulation | PASS |
| 4 | No Cross-Domain Shortcuts | PASS |
| 5 | Adapter at Boundaries | PASS |
| 6 | Thin Orchestration | PASS |
| 7 | Local Cohesion | PASS |
| 8 | Deterministic Contracts | PASS |
| 9 | Replaceable Implementations | PASS |
| 10 | Architecture Before Convenience | PASS |

Target Architecture alignment:

- E³ owns candidate evidence and candidate profiles.
- EC owns deployed profiles and independently computes deployment equivalence.
- W6 renders; it does not decide.
- S2 executes and validates; it does not reinterpret evidence.
- Operator/MK authorizes.
- Epoptis observes production; it does not approve candidate profiles.
- Registry never becomes co-owner of assessment evidence.
- No domain stores only an opaque foreign hash where canonical structured truth is required.

---

## 11. Deferred

| Item | Trigger |
|---|---|
| E³ ledger schema and SQL projections | S2 concept |
| Qualification Snapshot consuming Profile Record v1 | S2 concept |
| Runtime renderer implementations | W6 |
| Device binding and descriptor gate | S2 |
| Automated source acquisition | AP-4/S2 |
| Profile authorization UI | later UI stage |
| ProArt target/evidence extension | ProArt chapter |
| `content_digest` as `subject_id` axis | proven byte-equality need |
| Generic arbitrary-schema migration engine | second real migration |
| Multimodal Gemma profile | concrete Gepetto need |
| Parser/backend unobservability semantics change | ML v1.2 trigger |
| Removal of historical `W5_PROFILE` hook | AP-F disposition |
| Automatic conflict winner selection | explicitly rejected unless future ruling changes I8 |

---

## 12. Fences

- ML v1.1 remains frozen.
- No live LLM starts.
- No PRPs.
- No qualification runs.
- No Registry writes.
- No DB implementation.
- No W6 renderer implementation.
- No v1 record or manifest mutation.
- No invented migration metadata.
- No silent runtime-version widening.
- No secret values in contracts or hashes.
- No shell command strings in technical configuration.
- WOs ≤5 KiB.
- One implementation target per WO.
- Claude Code does not commit.
- Mirko performs all git operations.

---

## 13. Handoff

- **Status:** AP-3 COMPLETE; operator-approved contract plus AP-3a1/AP-3a2/AP-3b/AP-3c1/AP-3c2/AP-3e1/AP-3e2/AP-3e3/AP-3e4 DONE.
- **Next:** AP-4 Campaign Cell Preparation Contract, Architecture Lead + operator before CC formalization.
- **Branch:** `feature/bl-052-campaign`.
- **Baseline:** latest T2 E3 `3481 passed + 17 skipped`; latest T3 Full Gate `6118 passed + 21 skipped`.
- **AP-3e1:** Nemotron v2 manifest `74437a561a3b89ce3239f7f66f6b3dbf7b6179ca2bbcebe7a54495c6d67a6c4e`, 15 local records, 12 resolved cells, SEALED-v1 dependency `71cc8faf461db336db10fc5c1765980453af385b21cd646955f74405a58c7960`.
- **AP-3e2:** Qwen3-Next v2 manifest `804066b8d2cd85dfd76da00d0f55529ca0339da8d933503c5797bd960fc4ea2f`, 12 Coverage References, 0 transferred claims, 12 resolved cells, SEALED-v1 dependency `323f63e842898d6b1b91da36073128250a5d4d5e6db6eb9ed12d453a6e3bb837`; generic bridge reused with zero code changes.
- **AP-3e3:** Gemma v2 manifest `eddaf070277293930eacee07a4c495c347e2db21c0bf4698bd6eef776a6158b8`, 2 Source Assertions + 17 Coverage References, 16 resolved cells over four exact Runtime Targets, SEALED-v1 dependency `0c65bfc9f48f82efbb07add87eea5eff8913afe6ca9c082fbf1556c588b7299b`; generic bridge reused with zero code changes.
- **AP-3e4:** Qwen3.6 v2 manifest `cec6b89e10639fa9c7b5adc4bf6b2ac8b22f26f3ef8fe7a472183a68b7ac217f`, 2 Source Assertions + 48 Coverage References, 48 resolved cells over 12 exact evidence Runtime Targets, SEALED-v1 dependency `7bcc12f1badeef56f878a5b200e52774218f23648740e03a9be1951db95ef7a8`; four exact subjects preserved, including separate ThinkingCap lineage; generic bridge reused with zero code changes. The base subject's Runtime Targets express evidence scope only, not W8 launch candidacy.
- **No model start before W8.**
- **Sequence:** AP-3a1 → AP-3a2 → AP-3b → AP-3c1 → AP-3c2 → AP-3e1 → AP-3e2 → AP-3e3 → AP-3e4.
