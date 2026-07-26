# BL-052 W5 AP-3a1 — Work Order

**Executor:** CC Windows (Claude Code on Windows)
**Branch:** `feature/bl-052-campaign`
**Status:** READY
**Parent:** `workspace/BL-052_W5_AP3_Profile_Evidence_Contract.md` v0.2
**Scope:** Target Definitions, Applicability selectors, authority IDs

## Objective

Implement the first pure contract slice for Harvest Evidence Contract v2. No Evidence-v2 records, relations, manifests, profiles, launch descriptors, CLI, migration, DB, or runtime work.

## Read first

- Parent concept §§3.2, 3.4, 3.6, 4, 5, 7
- `Gepetto/E3/llmac/harvest.py`
- `Gepetto/E3/llmac/subjects.py`
- `Gepetto/E3/llmac/identity.py`
- `Gepetto/E3/llmac/ports/runtime_evidence.py`
- `workspace/Coding_Invariants.md`

Verify live names before editing.

## Deliverables

Create:

- `Gepetto/E3/llmac/contracts/__init__.py`
- `Gepetto/E3/llmac/contracts/targets.py`
- `Gepetto/E3/llmac/contracts/applicability.py`
- `tests/e3/test_target_contract.py`
- `tests/e3/test_applicability_contract.py`

Do not modify `harvest.py` or `subjects.py`. Add a generic helper to `identity.py` only if required to avoid duplicate validation logic.

## Target contract

Implement immutable `TargetDefinition` values:

```text
key · kind · native_name · semantic_role · profile_destination · value_contract

kind = RUNTIME_PARAMETER | MODEL_CONFIG | CAPABILITY | SUPPORT |
       DEFECT | LINEAGE | BEHAVIOR | IDENTITY | DOCUMENTATION

profile_destination = RUNTIME_PARAMETER | FIRST_CLASS_FIELD | EVIDENCE_ONLY
```

Initial keys:

```text
vllm.gpu_memory_utilization
vllm.max_model_len
vllm.max_num_batched_tokens
vllm.quantization
trtllm.kv_cache_free_gpu_memory_fraction
trtllm.max_seq_len
sglang.mem_fraction_static
sglang.context_length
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

Rules:

- key grammar: lowercase `<namespace>.<name>`;
- reject aliases such as `gmu`;
- reject duplicate keys/conflicting definitions;
- preserve runtime-native names;
- native context/parallelism keys map via `semantic_role` to first-class destinations;
- first-class destinations may not later appear as free profile parameters;
- quantization build, runtime flag, model config, runtime detection, and expectation remain distinct;
- expose pure lookup/validation; no I/O or mutable registry.

## Applicability contract

Validate:

```text
subject.scope = EXACT | FAMILY | ALL
runtime.family = imported RUNTIME_FAMILIES | ALL
runtime.version.scope = EXACT | RANGE | ALL | UNSPECIFIED
platform.device_class = dgx_spark | proart_p16 | ALL
```

Rules:

- subject `EXACT` requires canonical `artifact_identity`;
- subject `FAMILY` requires `model_family`;
- mode-incompatible fields are forbidden;
- runtime `EXACT` requires `exact`;
- runtime `RANGE` requires `range` and `scheme`;
- runtime `ALL`/`UNSPECIFIED` forbid exact/range payloads;
- optional image digest is strict `sha256:<64 lowercase hex>`;
- platform may carry strict optional hardware/profile descriptor digests;
- expose a pure classification proving `UNSPECIFIED` is not directly authorization-capable; do not implement authorization.

## Authority IDs

Validate `<namespace>:<canonical-value>` with namespaces:

```text
org | project | github | device | operator | rule
```

Namespace lowercase; value non-empty and restricted to existing non-executable reference characters. Reject prose, whitespace, shell metacharacters, and unknown namespaces.

## Tests

Cover:

- all initial targets;
- alias and duplicate rejection;
- unambiguous first-class/native mapping;
- distinct quantization dimensions;
- every selector mode;
- missing/forbidden conditional fields;
- malformed digest, case variants, typo tokens;
- `UNSPECIFIED` non-authorizing classification;
- valid/invalid authority IDs.

Run:

```powershell
Set-Location D:\Lab
uv run --locked python -m pytest tests\e3\test_target_contract.py tests\e3\test_applicability_contract.py -v --basetemp=D:\Temp\pytest-scoped
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-exec
```

Baseline: `4666 passed + 21 skipped`.

## Fences

- CC Windows only; no CC Spark/device access.
- No live model/container start or network harvest.
- No DB, Registry, CLI, Evidence-v2, graph, manifest, profile, renderer, or v1 evidence edits.
- No edits outside deliverables except a necessary generic identity helper.
- No compatibility aliases.
- No git operations.

## Report

Return files changed, contract choices, scoped/full test results, deviations/blockers, `git diff --stat`, and concise diff summary. Stop rather than broaden scope if implementation requires changing an approved decision.
