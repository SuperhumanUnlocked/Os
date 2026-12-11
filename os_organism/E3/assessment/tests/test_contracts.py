"""The Assessment contracts: Subject, Task and Result identity and their closed shapes.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""
from __future__ import annotations

import json

import pytest

from os_organism.E3.assessment import (
    AssessmentResult,
    AssessmentSubject,
    AssessmentTask,
    ContractError,
    serialize,
)

pytestmark = pytest.mark.os_organism_proof("assessment.contracts.oracle")


def subject(**overrides):
    values = {
        "runtime_profile_id": "vllm-qwen32b-fp4",
        "device": "device-a",
        "hardware_provenance": {
            "accelerator": "example-gpu",
            "memory_bytes": 128_000_000_000,
            "driver": "1.2.3",
        },
        "model_artifact": "vendor/model-32b",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "runtime": "vllm",
        "runtime_version": "26.03.post1",
        "container_identity": "registry/runtime@sha256:container-digest",
        "tool_parser": {"name": "parser-a", "strict": True},
        "reasoning_parser": {"name": "reasoning-a", "mode": "tagged"},
        "effective_launch_parameters": {
            "max_context": 32768,
            "kv_cache_budget": 0.8,
            "flags": ["--example", "value"],
        },
        "sampling_parameters": {"temperature": 0.0, "seed": 7, "max_tokens": 1024},
    }
    values.update(overrides)
    return AssessmentSubject.create(**values)


def task(**overrides):
    values = {
        "task_id": "tool-selection-01",
        "task_version": "1.0.0",
        "dimension": "tool_use",
        "inputs": {"prompt": "Inspect the supplied fixture."},
        "assets": {"fixtures": [{"name": "input.txt", "sha256": "abc"}]},
        "expected": {"oracle": {"required_fact": "present"}},
    }
    values.update(overrides)
    return AssessmentTask.create(**values)


def result(subject_value=None, task_value=None, **overrides):
    values = {
        "observation": {"tool_calls": 1, "events": ["read"]},
        "output": {"text": "present"},
        "run_id": "run-001",
        "started_at": "2026-08-12T12:00:00Z",
        "completed_at": "2026-08-12T12:00:01Z",
        "provenance": {"executor": "contract-test", "attempt": 1},
    }
    values.update(overrides)
    return AssessmentResult.create(
        subject=subject_value or subject(), task=task_value or task(), **values
    )


def test_subject_identity_is_deterministic_and_key_order_independent():
    first = subject(
        effective_launch_parameters={"max_context": 32768, "nested": {"b": 2, "a": 1}}
    )
    second = subject(
        effective_launch_parameters={"nested": {"a": 1, "b": 2}, "max_context": 32768}
    )
    assert first.subject_identity == second.subject_identity
    assert serialize(first) == serialize(second)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("runtime_profile_id", "vllm-qwen14b-fp4"),
        ("device", "device-b"),
        ("hardware_provenance", {"accelerator": "other-gpu"}),
        ("model_artifact", "vendor/other-model"),
        ("model_revision", "sha256:other-revision"),
        ("quantization", "FP8"),
        ("runtime", "tensorrt"),
        ("runtime_version", "1.3.0"),
        ("container_identity", "registry/runtime@sha256:other"),
        ("tool_parser", {"name": "parser-b"}),
        ("reasoning_parser", {"name": "reasoning-b"}),
        ("effective_launch_parameters", {"max_context": 16384}),
        ("sampling_parameters", {"temperature": 0.2, "seed": 7}),
    ],
)
def test_every_subject_field_participates_in_identity(field, replacement):
    assert subject().subject_identity != subject(**{field: replacement}).subject_identity


@pytest.mark.parametrize("field", ["quantization", "tool_parser", "reasoning_parser"])
@pytest.mark.tier_b
def test_explicit_absence_is_valid_and_identity_relevant(field):
    configured = subject()
    absent = subject(**{field: None})
    assert absent.subject_identity != configured.subject_identity
    assert absent.to_dict()[field] is None
    restored = AssessmentSubject.from_dict(json.loads(serialize(absent)))
    assert restored == absent
    assert restored.subject_identity == absent.subject_identity


@pytest.mark.parametrize(("field", "empty", "match"), [
    pytest.param("tool_parser", {}, "null or a non-empty JSON object", id="tool_parser"),
    pytest.param("reasoning_parser", {}, "null or a non-empty JSON object", id="reasoning_parser"),
    pytest.param("quantization", "", "non-empty", id="empty_quantization_is_not_an_absence_encoding"),
])
@pytest.mark.tier_b
def test_empty_parser_mapping_is_not_an_absence_encoding(field, empty, match):
    with pytest.raises(ContractError, match=match):
        subject(**{field: empty})


@pytest.mark.tier_b
def test_run_ephemera_does_not_change_subject_identity():
    assessed = subject()
    first = result(subject_value=assessed, run_id="run-a", started_at="2026-01-01T00:00:00Z")
    second = result(subject_value=assessed, run_id="run-b", started_at="2027-01-01T00:00:00Z")
    assert first.subject_identity == second.subject_identity == assessed.subject_identity
    assert first.result_identity != second.result_identity


def test_task_version_participates_in_task_identity():
    assert task(task_version="1.0.0").task_identity != task(task_version="1.0.1").task_identity


@pytest.mark.tier_b
def test_result_binds_one_subject_and_one_task_exactly():
    assessed = subject()
    assessed_task = task()
    captured = result(subject_value=assessed, task_value=assessed_task)
    assert captured.subject_identity == assessed.subject_identity
    assert captured.task_identity == assessed_task.task_identity
    assert "task_id" not in captured.to_dict()
    assert "task_version" not in captured.to_dict()


@pytest.mark.parametrize("duplicate", ["task_id", "task_version"])
@pytest.mark.tier_b
def test_result_rejects_reintroduced_duplicate_task_truth(duplicate):
    payload = result().to_dict()
    payload[duplicate] = "contradictory"
    with pytest.raises(ContractError, match="unknown"):
        AssessmentResult.from_dict(payload)


@pytest.mark.parametrize(
    ("factory", "payload"),
    [
        (AssessmentSubject.from_dict, lambda: subject().to_dict()),
        (AssessmentTask.from_dict, lambda: task().to_dict()),
        (AssessmentResult.from_dict, lambda: result().to_dict()),
    ],
)
@pytest.mark.tier_b
def test_unknown_and_missing_contract_fields_reject(factory, payload):
    unknown = payload()
    unknown["future_field"] = True
    with pytest.raises(ContractError, match="unknown"):
        factory(unknown)

    missing = payload()
    missing.pop(next(iter(missing)))
    with pytest.raises(ContractError, match="missing"):
        factory(missing)


@pytest.mark.parametrize(
    ("value", "factory"),
    [
        ({"bad": {1, 2}}, lambda value: subject(sampling_parameters=value)),
        ({"bad": float("nan")}, lambda value: task(inputs=value)),
        ({1: "not-a-string-key"}, lambda value: result(observation=value)),
    ],
)
@pytest.mark.tier_b
def test_malformed_or_non_json_payloads_reject(value, factory):
    with pytest.raises(ContractError):
        factory(value)


@pytest.mark.parametrize(
    ("value", "loader"),
    [
        (subject(), AssessmentSubject.from_dict),
        (task(), AssessmentTask.from_dict),
        (result(), AssessmentResult.from_dict),
    ],
)
@pytest.mark.tier_b
def test_serialize_deserialize_serialize_is_stable(value, loader):
    encoded = serialize(value)
    restored = loader(json.loads(encoded))
    assert serialize(restored) == encoded
    assert restored == value


@pytest.mark.tier_b
def test_model_only_and_incomplete_subjects_reject():
    with pytest.raises(ContractError, match="missing"):
        AssessmentSubject.create(model_artifact="vendor/model")
    with pytest.raises(ContractError, match="non-empty"):
        subject(device="")


def test_schema_and_identity_tampering_reject():
    wrong_schema = subject().to_dict()
    wrong_schema["schema_version"] = 2
    with pytest.raises(ContractError, match="schema_version"):
        AssessmentSubject.from_dict(wrong_schema)

    wrong_identity = task().to_dict()
    wrong_identity["task_identity"] = "sha256:" + "0" * 64
    with pytest.raises(ContractError, match="does not match"):
        AssessmentTask.from_dict(wrong_identity)


@pytest.mark.tier_b
def test_result_factory_rejects_untyped_subject_or_task():
    with pytest.raises(ContractError, match="AssessmentSubject"):
        AssessmentResult.create(
            subject=subject().to_dict(),
            task=task(),
            observation={},
            output=None,
            run_id="run",
            started_at="start",
            completed_at="end",
            provenance={},
        )
