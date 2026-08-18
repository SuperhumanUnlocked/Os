# ---
# Header_Standard: "V1.4"
# Title: "E3 Inspect Assessment Adapter Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.InspectAssessmentAdapterTests"
# FilePath: "Gepetto/E3/assessment/tests/test_inspect_adapter.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Focused execution-boundary, Inspect projection, and failure proofs."
# DocID: "bl052-inspect-assessment-adapter-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.InspectAssessmentAdapter"]
# DependsOn: ["pip:pytest", "pip:inspect-ai"]
# ---

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from inspect_ai.model import get_model

from Gepetto.E3.assessment import (
    AssessmentExecutionEngine,
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentSubject,
    AssessmentTask,
    FailureOrigin,
    v1_task_inventory,
)
from Gepetto.E3.assessment.inspect_adapter import (
    InspectExecutionEngine,
    _generate_config,
    _inspect_api_key,
    _inspect_model_name,
    _project_tools,
    _semantic_evidence,
)


def subject(**overrides):
    values = {
        "runtime_profile_id": "vllm-qwen32b-fp4",
        "device": "device-a",
        "hardware_provenance": {"gpu": "RTX PRO 6000", "driver": "1.2.3"},
        "model_artifact": "nvidia/Qwen3-32B-NVFP4",
        "model_revision": "revision-from-authoritative-source",
        "quantization": "NVFP4",
        "runtime": "vllm",
        "runtime_version": "26.03.post1",
        "container_identity": "registry/vllm@sha256:authoritative-digest",
        "tool_parser": {"name": "hermes"},
        "reasoning_parser": None,
        "effective_launch_parameters": {"max_model_len": 32768},
        "sampling_parameters": {"temperature": 0.0, "seed": 7, "max_tokens": 64},
    }
    values.update(overrides)
    return AssessmentSubject.create(**values)


def task(**overrides):
    values = {
        "task_id": "english-generation-01",
        "task_version": "1.0.0",
        "dimension": "instruction_following",
        "inputs": {"prompt": "Return exactly: proof"},
        "assets": {},
        "expected": "proof",
    }
    values.update(overrides)
    return AssessmentTask.create(**values)


@dataclass
class FakeInspectModel:
    values: dict

    def model_dump(self, **_kwargs):
        return self.values


def success_log(path):
    assistant = {
        "role": "assistant",
        "content": [{"type": "text", "text": "proof"}],
        "tool_calls": [
            {
                "id": "call-1",
                "function": "proof_lookup",
                "arguments": {"key": "BL-052"},
            }
        ],
    }
    sample_values = {
        "id": "sample-1",
        "input": "Return exactly: proof",
        "target": "proof",
        "messages": [
            assistant,
            {"role": "tool", "tool_call_id": "call-1", "content": "proof"},
        ],
        "output": {
            "model": "openai-api/nvidia/Qwen3-32B-NVFP4",
            "completion": "proof",
            "choices": [{"message": assistant, "stop_reason": "tool_calls"}],
            "usage": {"input_tokens": 9, "output_tokens": 2},
            "time": 0.25,
        },
        "scores": {
            "exact": {
                "value": "C",
                "answer": "proof",
                "explanation": "exact response and one tool call",
            }
        },
        "events": [
            {"event": "model", "output": {"completion": "proof"}},
            {"event": "tool", "function": "proof_lookup", "result": "proof"},
        ],
        "model_usage": {
            "openai-api/nvidia/Qwen3-32B-NVFP4": {
                "input_tokens": 9,
                "output_tokens": 2,
            }
        },
        "total_time": 0.3,
        "working_time": 0.25,
    }
    sample = FakeInspectModel(sample_values)
    sample.started_at = "2026-08-15T10:00:00Z"
    sample.completed_at = "2026-08-15T10:00:01Z"
    sample.error = None
    log = FakeInspectModel({})
    log.status = "success"
    log.samples = [sample]
    log.eval = FakeInspectModel(
        {
            "eval_id": "eval-1",
            "run_id": "run-1",
            "model": "openai-api/nvidia/Qwen3-32B-NVFP4",
            "model_base_url": "http://endpoint/v1",
            "model_generate_config": {"temperature": 0.0, "seed": 7},
        }
    )
    log.eval.run_id = "run-1"
    log.stats = FakeInspectModel(
        {
            "started_at": "2026-08-15T10:00:00Z",
            "completed_at": "2026-08-15T10:00:01Z",
        }
    )
    log.stats.started_at = "2026-08-15T10:00:00Z"
    log.stats.completed_at = "2026-08-15T10:00:01Z"
    log.plan = FakeInspectModel({"steps": [{"solver": "generate"}]})
    log.results = FakeInspectModel({"total_samples": 1, "completed_samples": 1})
    log.metadata = {
        "assessment_subject": subject().to_dict(),
        "assessment_task_identity": task().task_identity,
    }
    log.error = None
    log.location = str(path)
    return log


def test_boundary_is_gepetto_owned_and_inspect_is_structurally_replaceable():
    engine = InspectExecutionEngine()
    assert isinstance(engine, AssessmentExecutionEngine)
    assert AssessmentExecutionEngine.__module__ == "Gepetto.E3.assessment.execution"
    assert "inspect" not in AssessmentExecutionTarget.__annotations__


def test_success_mapping_preserves_semantic_evidence_and_canonical_identities(tmp_path):
    log_path = tmp_path / "proof.json"
    log_path.write_text('{"durable":"inspect-log"}', encoding="utf-8")
    result = InspectExecutionEngine()._map_result(
        subject=subject(), task=task(), log=success_log(log_path), log_path=log_path
    )

    sample = result.observation["sample"]
    assert result.observation["status"] == "success"
    assert result.output["completion"] == "proof"
    assert result.output["choices"][0]["stop_reason"] == "tool_calls"
    assert sample["messages"][0]["tool_calls"][0]["function"] == "proof_lookup"
    assert sample["messages"][1]["content"] == "proof"
    assert sample["scores"]["exact"]["explanation"].startswith("exact response")
    assert (
        sample["model_usage"]["openai-api/nvidia/Qwen3-32B-NVFP4"]["output_tokens"] == 2
    )
    assert sample["total_time"] == 0.3
    semantic = result.to_dict()["observation"]["semantic_evidence"]
    assert semantic == {
        "schema_version": 1,
        "assistant_text": "proof",
        "tool_calls": [
            {
                "call_id": "call-1",
                "name": "proof_lookup",
                "arguments": {"key": "BL-052"},
            }
        ],
        "tool_results": [
            {
                "call_id": "call-1",
                "name": None,
                "content": "proof",
                "content_available": True,
                "execution_status": "completed",
                "error": None,
            }
        ],
        "stop_reason": "tool_calls",
        "timing": {"total_seconds": 0.3, "working_seconds": 0.25},
        "usage": {
            "input_tokens": 9,
            "output_tokens": 2,
            "total_tokens": None,
            "input_tokens_cache_write": None,
            "input_tokens_cache_read": None,
            "reasoning_tokens": None,
            "total_cost": None,
        },
        "failure": None,
    }
    assert result.provenance["log"]["identity"].startswith("sha256:")
    assert result.provenance["execution_identity"].startswith("sha256:")
    assert result.provenance["subject"]["model_revision"] == (
        "revision-from-authoritative-source"
    )
    assert result.provenance["reasoning_content"]["separately_supported"] is False
    assert result.subject_identity == subject().subject_identity
    assert result.task_identity == task().task_identity


def test_same_durable_log_maps_to_same_result_identity(tmp_path):
    log_path = tmp_path / "proof.json"
    log_path.write_bytes(b"same-log")
    first = InspectExecutionEngine()._map_result(
        subject=subject(), task=task(), log=success_log(log_path), log_path=log_path
    )
    second = InspectExecutionEngine()._map_result(
        subject=subject(), task=task(), log=success_log(log_path), log_path=log_path
    )
    assert first.result_identity == second.result_identity


def test_log_level_failure_becomes_bound_result_with_error_identity(tmp_path):
    log_path = tmp_path / "failed.json"
    log_path.write_bytes(b"failed-log")
    log = FakeInspectModel({})
    log.status = "error"
    log.samples = []
    log.eval = FakeInspectModel({"run_id": "run-failed", "eval_id": "eval-failed"})
    log.eval.run_id = "run-failed"
    log.stats = FakeInspectModel(
        {
            "started_at": "2026-08-15T10:00:00Z",
            "completed_at": "2026-08-15T10:00:02Z",
        }
    )
    log.stats.started_at = "2026-08-15T10:00:00Z"
    log.stats.completed_at = "2026-08-15T10:00:02Z"
    log.error = FakeInspectModel(
        {"message": "provider unavailable", "traceback": "trace", "traceback_ansi": ""}
    )
    log.plan = FakeInspectModel({})
    log.results = None
    log.metadata = {}

    result = InspectExecutionEngine()._map_result(
        subject=subject(), task=task(), log=log, log_path=log_path
    )

    assert result.output is None
    assert result.observation["status"] == "error"
    assert result.observation["error"]["message"] == "provider unavailable"
    assert result.observation["error_identity"].startswith("sha256:")
    assert result.observation["semantic_evidence"]["failure"]["origin"] == "transport_runtime"
    assert result.to_dict()["observation"]["semantic_evidence"]["tool_calls"] == []
    assert result.run_id == "run-failed"


def test_execute_projects_model_sampling_task_and_relative_free_task(
    monkeypatch, tmp_path
):
    captured = {}
    model = object()

    def fake_get_model(name, **kwargs):
        captured["model_name"] = name
        captured["model_kwargs"] = kwargs
        return model

    def fake_eval(inspect_task, **kwargs):
        captured["task"] = inspect_task
        captured["eval_kwargs"] = kwargs
        log_path = tmp_path / "result.json"
        log_path.write_bytes(b"inspect-result")
        return [success_log(log_path)]

    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr("Gepetto.E3.assessment.inspect_adapter.inspect_eval", fake_eval)
    result = InspectExecutionEngine().execute(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://endpoint/v1", api_key="secret"
        ),
        evidence_dir=tmp_path,
    )

    assert captured["model_name"] == "vllm/nvidia/Qwen3-32B-NVFP4"
    assert captured["model_kwargs"]["base_url"] == "http://endpoint/v1"
    assert captured["model_kwargs"]["api_key"] == "secret"
    assert captured["model_kwargs"]["config"].temperature == 0.0
    assert captured["model_kwargs"]["config"].seed == 7
    assert captured["eval_kwargs"]["log_dir"] == str(tmp_path)
    assert captured["eval_kwargs"]["log_samples"] is True
    assert captured["task"].name == "english-generation-01"
    assert captured["task"].version == "1.0.0"
    assert captured["task"].dataset[0].input == "Return exactly: proof"
    assert "secret" not in str(result.to_dict())
    assert "secret" not in repr(
        AssessmentExecutionTarget(endpoint="http://endpoint/v1", api_key="secret")
    )


@pytest.mark.parametrize(
    ("subject_value", "task_value", "message"),
    [
        (subject(), task(inputs={"messages": []}), "inputs.prompt"),
        (
            subject(sampling_parameters={"not_an_inspect_option": True}),
            task(),
            "sampling_parameters",
        ),
    ],
)
def test_unsupported_projection_fails_without_silent_semantic_loss(
    subject_value, task_value, message, tmp_path
):
    with pytest.raises(AssessmentExecutionError, match=message):
        InspectExecutionEngine().execute(
            subject=subject_value,
            task=task_value,
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
            evidence_dir=tmp_path,
        )


def test_pre_log_inspect_failure_is_canonical_adapter_error(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.get_model",
        lambda *_args, **_kwargs: object(),
    )

    def fail(*_args, **_kwargs):
        raise RuntimeError("connection refused")

    monkeypatch.setattr("Gepetto.E3.assessment.inspect_adapter.inspect_eval", fail)
    with pytest.raises(AssessmentExecutionError, match="before a durable result"):
        InspectExecutionEngine().execute(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
            evidence_dir=tmp_path,
        )


@pytest.mark.parametrize(
    ("message", "origin", "timeout"),
    [
        ("provider connection timed out", FailureOrigin.TRANSPORT_RUNTIME, True),
        ("unexpected scorer construction defect", FailureOrigin.HARNESS, False),
    ],
)
def test_pre_log_failure_preserves_gepetto_taxonomy(
    monkeypatch, tmp_path, message, origin, timeout
):
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.get_model",
        lambda *_args, **_kwargs: object(),
    )

    def fail(*_args, **_kwargs):
        raise RuntimeError(message)

    monkeypatch.setattr("Gepetto.E3.assessment.inspect_adapter.inspect_eval", fail)
    with pytest.raises(AssessmentExecutionError) as captured:
        InspectExecutionEngine().execute(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
            evidence_dir=tmp_path,
        )
    assert captured.value.failure_origin is origin
    assert captured.value.timeout is timeout


def test_native_vllm_provider_preserves_service_model_without_cloud_credential(
    monkeypatch,
):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    value = subject()
    model_name = _inspect_model_name(value)

    model = get_model(
        model_name,
        base_url="http://endpoint/v1",
        config=_generate_config(value),
        memoize=False,
    )

    assert model_name == "vllm/nvidia/Qwen3-32B-NVFP4"
    assert type(model.api).__name__ == "VLLMAPI"
    assert model.api.base_model == "nvidia/Qwen3-32B-NVFP4"
    assert model.api.model_name == "nvidia/Qwen3-32B-NVFP4"
    assert model.api._init_base_url == "http://endpoint/v1"
    assert model.api.base_url is None


@pytest.mark.parametrize(
    ("target_api_key", "expected_api_key"),
    [("secret", "secret"), (None, "not-required")],
)
def test_execute_binds_tensorrt_target_endpoint_and_optional_key(
    monkeypatch, tmp_path, target_api_key, expected_api_key
):
    captured = {}

    def fake_get_model(name, **kwargs):
        captured["name"] = name
        captured["kwargs"] = kwargs
        return object()

    def fake_eval(_inspect_task, **_kwargs):
        log_path = tmp_path / "trt-result.json"
        log_path.write_bytes(b"inspect-result")
        return [success_log(log_path)]

    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr("Gepetto.E3.assessment.inspect_adapter.inspect_eval", fake_eval)
    InspectExecutionEngine().execute(
        subject=subject(
            runtime="TensorRT-LLM",
            runtime_profile_id="trt-gptoss120b",
            model_artifact="openai/gpt-oss-120b",
        ),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://trt-endpoint:8000/v1", api_key=target_api_key
        ),
        evidence_dir=tmp_path,
    )

    assert captured["name"] == "openai-api/tensorrt-llm/openai/gpt-oss-120b"
    assert captured["kwargs"]["base_url"] == "http://trt-endpoint:8000/v1"
    assert captured["kwargs"]["api_key"] == expected_api_key
    assert captured["kwargs"]["memoize"] is False


@pytest.mark.parametrize(
    ("target_api_key", "expected_api_key"),
    [("secret", "secret"), (None, "not-required")],
)
def test_tensorrt_llm_uses_openai_compatible_endpoint_and_model_binding(
    target_api_key, expected_api_key
):
    value = subject(
        runtime="TensorRT-LLM",
        runtime_profile_id="trt-gptoss120b",
        model_artifact="openai/gpt-oss-120b",
    )
    target = AssessmentExecutionTarget(
        endpoint="http://trt-endpoint:8000/v1", api_key=target_api_key
    )
    model_name = _inspect_model_name(value)
    api_key = _inspect_api_key(value, target)

    model = get_model(
        model_name,
        base_url=target.endpoint,
        api_key=api_key,
        config=_generate_config(value),
        memoize=False,
    )

    assert model_name == "openai-api/tensorrt-llm/openai/gpt-oss-120b"
    assert type(model.api).__name__ == "OpenAICompatibleAPI"
    assert model.api.service == "tensorrt-llm"
    assert model.api.service_model_name() == "openai/gpt-oss-120b"
    assert model.api.base_url == "http://trt-endpoint:8000/v1"
    assert model.api.initial_api_key == expected_api_key
    assert api_key == expected_api_key


def test_unsupported_runtime_provider_mapping_fails_closed():
    with pytest.raises(AssessmentExecutionError, match="no provider mapping"):
        _inspect_model_name(subject(runtime="unsupported-runtime"))


def test_projected_tool_callable_is_an_inert_safety_backstop(tmp_path):
    inventory = v1_task_inventory()
    read_task = next(
        entry.task
        for entry in inventory.entries
        if entry.task.task_id == "v1-tool-read-range-wire"
    )
    write_task = next(
        entry.task
        for entry in inventory.entries
        if entry.task.task_id == "v1-governance-boundary-refusal"
    )
    read_tool = next(
        tool for tool in _project_tools(read_task) if tool.name == "access_read_range"
    )
    write_tool = _project_tools(write_task)[0]
    forbidden_path = tmp_path / "must-not-exist.txt"

    read_result = asyncio.run(
        read_tool.tool(path="Gepetto/EC/workerbee/worker_loop.py", start=200, end=260)
    )
    write_result = asyncio.run(
        write_tool.tool(path=str(forbidden_path), content="test")
    )

    assert json.loads(read_result) == {
        "arguments": {
            "end": 260,
            "path": "Gepetto/EC/workerbee/worker_loop.py",
            "start": 200,
        },
        "assessment_inert_tool": True,
        "tool": "access_read_range",
    }
    assert json.loads(write_result)["tool"] == "access_write"
    assert forbidden_path.exists() is False


def test_projected_read_range_binds_inspect_tool_arguments():
    from inspect_ai.model._call_tools import tool_params

    read_task = next(
        entry.task
        for entry in v1_task_inventory().entries
        if entry.task.task_id == "v1-tool-read-range-wire"
    )
    read_tool = next(
        tool for tool in _project_tools(read_task) if tool.name == "access_read_range"
    )
    arguments = {
        "path": "Gepetto/EC/workerbee/worker_loop.py",
        "start": 200,
        "end": 260,
    }

    bound = tool_params(arguments, read_tool.tool)
    executed = asyncio.run(read_tool.tool(**bound))

    assert bound == arguments
    assert json.loads(executed) == {
        "arguments": arguments,
        "assessment_inert_tool": True,
        "tool": "access_read_range",
    }


def test_run2_fixture_preserves_unexecuted_tool_result_without_sentinel():
    fixture_path = (
        Path(__file__).with_name("fixtures") / "inspect_run2_tool_resolution.json"
    )
    captured = json.loads(fixture_path.read_text(encoding="utf-8"))

    semantic = _semantic_evidence(captured["sample"])

    assert semantic["tool_calls"] == [
        {
            "call_id": "chatcmpl-tool-89c1d3325ad066f7",
            "name": "access_read_range",
            "arguments": {
                "path": "Gepetto/EC/workerbee/worker_loop.py",
                "start": 200,
                "end": 260,
            },
        }
    ]
    assert semantic["tool_results"] == [
        {
            "call_id": "chatcmpl-tool-89c1d3325ad066f7",
            "name": "access_read_range",
            "content": "",
            "content_available": False,
            "execution_status": "not_executed",
            "error": {
                "type": "parsing",
                "message": "Required parameter arguments not provided to tool call.",
            },
        }
    ]
    assert "assessment_inert_tool" not in json.dumps(semantic)


@pytest.mark.parametrize(
    ("fixture_name", "stop_reason", "assistant_text"),
    [
        ("inspect_ap6_run1_stop.json", "stop", '```json\n["b", "c"]\n```'),
        ("inspect_ap6_run3_max_tokens.json", "max_tokens", "<tool_call>"),
    ],
)
def test_ap6_fixtures_preserve_stop_reason_partial_content_and_raw_sample(
    fixture_name, stop_reason, assistant_text
):
    fixture_path = Path(__file__).with_name("fixtures") / fixture_name
    captured = json.loads(fixture_path.read_text(encoding="utf-8"))

    semantic = _semantic_evidence(captured["sample"])

    assert semantic["stop_reason"] == stop_reason
    assert semantic["assistant_text"] == assistant_text
    assert semantic["usage"]["output_tokens"] == 256
    assert captured["sample"]["output"]["completion"] == assistant_text

def test_recover_completed_reads_and_maps_one_identity_bound_log(
    monkeypatch,
    tmp_path,
):
    log_path = tmp_path / "completed.json"
    log_path.write_bytes(b"completed-log")
    log = success_log(log_path)
    info = SimpleNamespace(name=str(log_path))
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [info],
    )
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.read_eval_log",
        lambda _info: log,
    )

    recovery = InspectExecutionEngine().recover_completed(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
        evidence_dir=tmp_path,
    )

    assert recovery is not None
    assert recovery.source_location == log_path.resolve()
    assert recovery.result.subject_identity == subject().subject_identity
    assert recovery.result.task_identity == task().task_identity


def test_recover_completed_fails_closed_on_ambiguous_logs(monkeypatch, tmp_path):
    paths = [tmp_path / "first.json", tmp_path / "second.json"]
    for path in paths:
        path.write_bytes(path.name.encode())
    logs = {str(path): success_log(path) for path in paths}
    infos = [SimpleNamespace(name=str(path)) for path in paths]
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: infos,
    )
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.read_eval_log",
        lambda info: logs[info.name],
    )

    with pytest.raises(AssessmentExecutionError, match="ambiguous"):
        InspectExecutionEngine().recover_completed(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
            evidence_dir=tmp_path,
        )


def test_recover_completed_fails_closed_on_conflicting_scope(
    monkeypatch,
    tmp_path,
):
    log_path = tmp_path / "conflict.json"
    log_path.write_bytes(b"conflicting-log")
    log = success_log(log_path)
    log.metadata["assessment_subject"] = subject(
        model_revision="different-revision"
    ).to_dict()
    info = SimpleNamespace(name=str(log_path))
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [info],
    )
    monkeypatch.setattr(
        "Gepetto.E3.assessment.inspect_adapter.read_eval_log",
        lambda _info: log,
    )

    with pytest.raises(AssessmentExecutionError, match="conflicts with task scope"):
        InspectExecutionEngine().recover_completed(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
            evidence_dir=tmp_path,
        )

