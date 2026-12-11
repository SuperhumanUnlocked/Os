"""Proofs for the Inspect adapter.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from inspect_ai.log import (
    EvalConfig,
    EvalDataset,
    EvalLog,
    EvalSample,
    EvalSpec,
    EvalStats,
    write_eval_log,
)
from inspect_ai.model import (
    ChatMessageAssistant,
    ChatMessageUser,
    ModelOutput,
    get_model,
)

from os_organism.E3.assessment import (
    INVENTORY_VERSION,
    AssessmentExecutionError,
    AssessmentExecutionTarget,
    AssessmentSubject,
    AssessmentTask,
    FailureOrigin,
    V1TaskInventory,
    private_task_entries,
)
from os_organism.E3.assessment.inspect_adapter import (
    V1_GENERATION_TIMEOUT_SECONDS,
    InspectExecutionEngine,
    _generate_config,
    _inspect_api_key,
    apply_request_overrides,
    _inspect_model_name,
    _project_tools,
    _semantic_evidence,
)
from os_organism.E3.assessment.scoring import evaluate_task, measure_result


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


def inspect_log_name(task_value, marker="aaaaaaaaaaaaaaaaaaaaaa"):
    """Name a log the way Inspect does, so `list_eval_logs` discovers it."""
    return f"2026-08-18T10-00-00-00-00_{task_value.task_id}_{marker}.json"


def durable_log(path, subject_value=None, task_value=None, *, run_id="run-1"):
    """Write one real Inspect log and return the diverging in-memory value."""
    subject_value = subject() if subject_value is None else subject_value
    task_value = task() if task_value is None else task_value
    completion = "proof " * 60
    sample = EvalSample(
        id=task_value.task_identity,
        epoch=1,
        input=[ChatMessageUser(content=task_value.inputs["prompt"])],
        target="proof",
        messages=[
            ChatMessageUser(content=task_value.inputs["prompt"]),
            ChatMessageAssistant(content=completion),
        ],
        output=ModelOutput.from_content(model="vllm/x", content=completion),
        total_time=0.3,
        working_time=0.25,
    )
    sample.started_at = "2026-08-18T10:00:00+00:00"
    sample.completed_at = "2026-08-18T10:00:01+00:00"
    # Inspect persists log metadata through the eval spec, exactly as the
    # adapter supplies it on the Task it evaluates.
    metadata = {
        "assessment_subject": subject_value.to_dict(),
        "assessment_task_identity": task_value.task_identity,
    }
    log = EvalLog(
        eval=EvalSpec(
            created="2026-08-18T10:00:00+00:00",
            task=task_value.task_id,
            dataset=EvalDataset(),
            model="vllm/x",
            config=EvalConfig(),
            run_id=run_id,
            metadata=metadata,
        ),
        stats=EvalStats(
            started_at="2026-08-18T10:00:00+00:00",
            completed_at="2026-08-18T10:00:01+00:00",
        ),
        status="success",
        samples=[sample],
        metadata=metadata,
    )
    write_eval_log(log, str(path))
    log.location = str(path)
    return log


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


@pytest.mark.tier_b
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


def test_a_sampleless_log_without_a_log_error_is_refused(tmp_path):
    """Zero samples is only evidence when Inspect says the log itself failed."""
    log_path = tmp_path / "empty.json"
    log_path.write_bytes(b"empty-log")
    log = FakeInspectModel({})
    log.status = "success"
    log.samples = []
    log.eval = FakeInspectModel({"run_id": "run-empty", "eval_id": "eval-empty"})
    log.eval.run_id = "run-empty"
    log.stats = FakeInspectModel(
        {
            "started_at": "2026-08-15T10:00:00Z",
            "completed_at": "2026-08-15T10:00:02Z",
        }
    )
    log.stats.started_at = "2026-08-15T10:00:00Z"
    log.stats.completed_at = "2026-08-15T10:00:02Z"
    log.error = None
    log.plan = FakeInspectModel({})
    log.results = None
    log.metadata = {}

    with pytest.raises(AssessmentExecutionError, match="one sample"):
        InspectExecutionEngine()._map_result(
            subject=subject(), task=task(), log=log, log_path=log_path
        )


@pytest.mark.tier_b
def test_live_vllm_alias_is_preflight_bound_and_passed_to_inspect(
    monkeypatch, tmp_path
):
    captured = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps(
                {"data": [{"id": "bl052-scout", "max_model_len": 131072}]}
            ).encode()

    def fake_urlopen(request, *, timeout):
        captured["inventory_url"] = request.full_url
        captured["preflight_timeout"] = timeout
        return Response()

    def fake_get_model(name, **_kwargs):
        captured["inspect_model"] = name
        return object()

    def fake_eval(_inspect_task, **_kwargs):
        return [durable_log(tmp_path / "alias-result.json", value, task())]

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.urlopen", fake_urlopen
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.inspect_eval", fake_eval
    )
    value = subject(
        model_artifact="RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4",
        effective_launch_parameters={
            "max_model_len": 131072,
            "served_model_name": "bl052-scout",
        },
    )
    engine = InspectExecutionEngine()
    bound = engine.preflight_target(
        subject=value,
        target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
    )

    engine.execute(
        subject=value,
        task=task(),
        target=bound,
        evidence_dir=tmp_path,
    )

    assert captured["inventory_url"] == "http://endpoint/v1/models"
    assert captured["preflight_timeout"] == 10.0
    assert bound.provider_model_id == "bl052-scout"
    assert captured["inspect_model"] == "vllm/bl052-scout"
    assert value.model_artifact == (
        "RedHatAI/Llama-4-Scout-17B-16E-Instruct-NVFP4"
    )


@pytest.mark.tier_b
def test_http_404_with_timeout_field_is_non_timeout_provider_failure():
    semantic = _semantic_evidence(
        None,
        error={
            "message": "HTTP 404: model does not exist",
            "status_code": 404,
            "timeout": None,
        },
    )

    assert semantic["failure"] == {
        "message": "HTTP 404: model does not exist",
        "origin": "transport_runtime",
        "timeout": False,
    }


def _inventory_response(record):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps({"data": [record]}).encode()

    return Response


@pytest.mark.tier_b
@pytest.mark.parametrize(
    ("live_length", "declared_length", "expected"),
    [
        (131072, None, 131072),
        (131072, 131072, 131072),
        (None, 262144, 262144),
        (None, None, None),
    ],
)
def test_max_model_len_uses_advertised_length_only_when_exposed(
    monkeypatch, live_length, declared_length, expected
):
    record = {"id": "bl052-scout"}
    if live_length is not None:
        record["max_model_len"] = live_length
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.urlopen",
        lambda *_args, **_kwargs: _inventory_response(record)(),
    )
    launch = {"served_model_name": "bl052-scout"}
    if declared_length is not None:
        launch["max_model_len"] = declared_length
    value = subject(effective_launch_parameters=launch)

    bound = InspectExecutionEngine().preflight_target(
        subject=value,
        target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
    )

    assert bound.provider_max_model_len == expected
    assert value.effective_launch_parameters.get("max_model_len") == declared_length


def test_declared_and_live_max_model_len_conflict_fails_closed(monkeypatch):
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.urlopen",
        lambda *_args, **_kwargs: _inventory_response(
            {"id": "bl052-scout", "max_model_len": 131072}
        )(),
    )
    value = subject(
        effective_launch_parameters={
            "max_model_len": 262144,
            "served_model_name": "bl052-scout",
        }
    )

    with pytest.raises(AssessmentExecutionError, match="conflicts with live value"):
        InspectExecutionEngine().preflight_target(
            subject=value,
            target=AssessmentExecutionTarget(endpoint="http://endpoint/v1"),
        )

    assert value.effective_launch_parameters["max_model_len"] == 262144


def test_execution_and_recovery_derive_identical_identities(monkeypatch, tmp_path):
    """Initial execution maps the log Inspect persisted, exactly as recovery does."""
    value = subject()
    # A real V1 task, so evaluation and measurement identities are derivable too.
    task_value = private_task_entries()[0].task
    evidence_dir = tmp_path / task_value.task_id
    evidence_dir.mkdir()
    generate_calls = []

    def fake_eval(_inspect_task, **_kwargs):
        generate_calls.append("execute")
        return [
            durable_log(
                evidence_dir / inspect_log_name(task_value), value, task_value
            )
        ]

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model",
        lambda _name, **_kwargs: object(),
    )
    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval", fake_eval)
    target = AssessmentExecutionTarget(
        endpoint="http://endpoint/v1",
        provider_model_id="nvidia/Qwen3-32B-NVFP4",
    )
    engine = InspectExecutionEngine()

    executed = engine.execute(
        subject=value,
        task=task_value,
        target=target,
        evidence_dir=evidence_dir,
    )
    recovery = engine.recover_completed(
        subject=value,
        task=task_value,
        target=target,
        evidence_dir=evidence_dir,
    )

    assert recovery is not None
    assert generate_calls == ["execute"]
    assert executed.result_identity == recovery.result.result_identity
    assert executed.to_dict() == recovery.result.to_dict()

    executed_evaluation = evaluate_task(task=task_value, result=executed)
    recovered_evaluation = evaluate_task(task=task_value, result=recovery.result)
    assert (
        executed_evaluation.evaluation_identity
        == recovered_evaluation.evaluation_identity
    )
    assert (
        measure_result(result=executed, evaluation=executed_evaluation)
        .measurement_identity
        == measure_result(result=recovery.result, evaluation=recovered_evaluation)
        .measurement_identity
    )


def test_execution_never_maps_the_value_inspect_returned(monkeypatch, tmp_path):
    """The in-memory Inspect value diverges from its own persisted log."""
    value = subject()
    task_value = task()
    log_path = tmp_path / "divergent.json"
    returned = durable_log(log_path, value, task_value)

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model",
        lambda _name, **_kwargs: object(),
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.inspect_eval",
        lambda _inspect_task, **_kwargs: [returned],
    )
    engine = InspectExecutionEngine()

    executed = engine.execute(
        subject=value,
        task=task_value,
        target=AssessmentExecutionTarget(
            endpoint="http://endpoint/v1",
            provider_model_id="nvidia/Qwen3-32B-NVFP4",
        ),
        evidence_dir=tmp_path,
    )
    in_memory = engine._map_result(
        subject=value, task=task_value, log=returned, log_path=log_path
    )

    assert executed.result_identity != in_memory.result_identity


@pytest.mark.tier_b
def test_durable_recovery_resolves_inspect_file_uri_listing(monkeypatch, tmp_path):
    log_path = tmp_path / "uri-listing.json"
    log_path.write_bytes(b"completed-log")
    log = success_log(log_path)
    posix = log_path.resolve().as_posix()
    info = SimpleNamespace(name=f"file://{posix}")
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [info],
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.read_eval_log",
        lambda _location: log,
    )

    recovery = InspectExecutionEngine().recover_completed(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://endpoint/v1",
            provider_model_id="nvidia/Qwen3-32B-NVFP4",
        ),
        evidence_dir=tmp_path,
    )

    assert recovery is not None
    assert recovery.source_location == log_path.resolve()
    assert recovery.result.task_identity == task().task_identity


@pytest.mark.tier_b
def test_durable_recovery_rejects_non_local_evidence(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [SimpleNamespace(name="s3://bucket/run.json")],
    )

    with pytest.raises(AssessmentExecutionError, match="not on a local filesystem"):
        InspectExecutionEngine().recover_completed(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )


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
        return [durable_log(tmp_path / "result.json")]

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval", fake_eval)
    result = InspectExecutionEngine().execute(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://endpoint/v1",
            api_key="secret",
            provider_model_id="nvidia/Qwen3-32B-NVFP4",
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


def test_calibration_overrides_reach_the_request_and_leave_the_subject_alone(monkeypatch, tmp_path):
    # BL-158 WO-4-B (DP28): chat template arguments merge over the Subject's extra_body; max_tokens replaces.
    captured = {}
    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.get_model",
                        lambda name, **kwargs: captured.update(config=kwargs["config"]) or object())
    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval",
                        lambda inspect_task, **kwargs: [durable_log(tmp_path / "result.json")])
    sampling = {"temperature": 1.0, "max_tokens": 8192,
                "extra_body": {"thinking_token_budget": -1, "chat_template_kwargs": {"enable_thinking": True}}}
    bound = subject(sampling_parameters=sampling)
    InspectExecutionEngine(request_overrides={"reasoning_effort": "xhigh", "preserve_thinking": True,
                                              "max_tokens": 16384}).execute(
        subject=bound, task=task(),
        target=AssessmentExecutionTarget(endpoint="http://endpoint/v1", provider_model_id="nvidia/Qwen3-32B-NVFP4"),
        evidence_dir=tmp_path)
    config = captured["config"]
    assert (config.max_tokens, config.temperature) == (16384, 1.0)
    assert config.extra_body == {"thinking_token_budget": -1, "chat_template_kwargs": {
        "enable_thinking": True, "reasoning_effort": "xhigh", "preserve_thinking": True}}
    assert bound.sampling_parameters == sampling and _generate_config(bound).max_tokens == 8192
    assert apply_request_overrides(sampling, None) == sampling
    with pytest.raises(AssessmentExecutionError, match="unknown request overrides"):
        apply_request_overrides(sampling, {"temperature": 0.6})


@pytest.mark.tier_b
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
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )


@pytest.mark.tier_b
def test_pre_log_inspect_failure_is_canonical_adapter_error(monkeypatch, tmp_path):
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model",
        lambda *_args, **_kwargs: object(),
    )

    def fail(*_args, **_kwargs):
        raise RuntimeError("connection refused")

    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval", fail)
    with pytest.raises(AssessmentExecutionError, match="before a durable result"):
        InspectExecutionEngine().execute(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )


@pytest.mark.tier_b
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
        "os_organism.E3.assessment.inspect_adapter.get_model",
        lambda *_args, **_kwargs: object(),
    )

    def fail(*_args, **_kwargs):
        raise RuntimeError(message)

    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval", fail)
    with pytest.raises(AssessmentExecutionError) as captured:
        InspectExecutionEngine().execute(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )
    assert captured.value.failure_origin is origin
    assert captured.value.timeout is timeout


@pytest.mark.tier_b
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
        return [
            durable_log(
                tmp_path / "trt-result.json",
                subject(runtime="TensorRT-LLM", model_artifact="openai/gpt-oss-120b"),
            )
        ]

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr("os_organism.E3.assessment.inspect_adapter.inspect_eval", fake_eval)
    InspectExecutionEngine().execute(
        subject=subject(
            runtime="TensorRT-LLM",
            runtime_profile_id="trt-gptoss120b",
            model_artifact="openai/gpt-oss-120b",
        ),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://trt-endpoint:8000/v1",
            api_key=target_api_key,
            provider_model_id="openai/gpt-oss-120b",
        ),
        evidence_dir=tmp_path,
    )

    assert captured["name"] == "openai-api/tensorrt-llm/openai/gpt-oss-120b"
    assert captured["kwargs"]["base_url"] == "http://trt-endpoint:8000/v1"
    assert captured["kwargs"]["api_key"] == expected_api_key
    assert captured["kwargs"]["memoize"] is False


@pytest.mark.tier_b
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
        endpoint="http://trt-endpoint:8000/v1",
        api_key=target_api_key,
        provider_model_id="openai/gpt-oss-120b",
    )
    model_name = _inspect_model_name(value, target)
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


def test_projected_tool_callable_is_an_inert_safety_backstop(tmp_path):
    inventory = V1TaskInventory.create(
        version=INVENTORY_VERSION, entries=private_task_entries()
    )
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


@pytest.mark.tier_b
def test_projected_read_range_binds_inspect_tool_arguments():
    from inspect_ai.model._call_tools import tool_params

    read_task = next(
        entry.task
        for entry in private_task_entries()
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


@pytest.mark.tier_b
def test_a_tool_result_carrying_an_error_is_failed_not_completed():
    """Only a parse error means the call never ran; any other error means it ran and failed."""
    semantic = _semantic_evidence(
        {
            "messages": [
                {
                    "role": "tool",
                    "tool_call_id": "call-1",
                    "function": "access_read_range",
                    "content": "",
                    "error": {"type": "timeout", "message": "tool timed out"},
                }
            ]
        }
    )

    assert semantic["tool_results"][0]["execution_status"] == "failed"
    assert semantic["tool_results"][0]["content_available"] is False


@pytest.mark.tier_b
def test_usage_is_the_whole_sample_aggregate_not_the_last_generate_call():
    """A multi-turn sample cost every generate call; `output.usage` is only the last."""
    semantic = _semantic_evidence(
        {
            "output": {"usage": {"input_tokens": 9, "output_tokens": 2}},
            "model_usage": {
                "openai-api/nvidia/Qwen3-32B-NVFP4": {
                    "input_tokens": 120,
                    "output_tokens": 40,
                    "reasoning_tokens": 30,
                }
            },
        }
    )

    assert semantic["usage"]["input_tokens"] == 120
    assert semantic["usage"]["output_tokens"] == 40
    assert semantic["usage"]["reasoning_tokens"] == 30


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

@pytest.mark.tier_b
def test_recover_completed_reads_and_maps_one_identity_bound_log(
    monkeypatch,
    tmp_path,
):
    log_path = tmp_path / "completed.json"
    log_path.write_bytes(b"completed-log")
    log = success_log(log_path)
    info = SimpleNamespace(name=str(log_path))
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [info],
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.read_eval_log",
        lambda _location: log,
    )

    recovery = InspectExecutionEngine().recover_completed(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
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
        "os_organism.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: infos,
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.read_eval_log",
        lambda location: logs[str(location)],
    )

    with pytest.raises(AssessmentExecutionError, match="ambiguous"):
        InspectExecutionEngine().recover_completed(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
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
        "os_organism.E3.assessment.inspect_adapter.list_eval_logs",
        lambda *_args, **_kwargs: [info],
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.read_eval_log",
        lambda _location: log,
    )

    with pytest.raises(AssessmentExecutionError, match="conflicts with task scope"):
        InspectExecutionEngine().recover_completed(
            subject=subject(),
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )



# BL-134 AP-11b WO-24: the generation budget on the V1 route. The catalog engine
# closed this defect on the quality route in WO-23 (see
# `test_catalog_engine.py::test_the_generation_budget_reaches_both_deadlines`);
# the six PRIVATE V1 tasks run THIS engine and were left carrying Inspect's 600 s
# client default, so the same wrong-answer-for-a-slow-build failure was still
# reachable by the same endpoint.


@pytest.mark.tier_b
def test_the_v1_budget_is_engine_owned_and_is_the_catalog_value():
    """One budget, two engines: same shape, same value, reachable on both.

    Stated in the adapter rather than imported, because `catalog_engine` imports
    the adapter and the dependency cannot run both ways. Equality is therefore
    not a language guarantee and is asserted here instead -- a value that drifted
    would mean two routes against one endpoint holding two opinions about how
    long a generation of one Subject may take.
    """
    from os_organism.E3.assessment.catalog_engine import (
        QUALITY_GENERATION_TIMEOUT_SECONDS,
    )

    assert V1_GENERATION_TIMEOUT_SECONDS == QUALITY_GENERATION_TIMEOUT_SECONDS
    assert isinstance(V1_GENERATION_TIMEOUT_SECONDS, int)
    assert InspectExecutionEngine().generation_timeout_seconds == (
        V1_GENERATION_TIMEOUT_SECONDS
    )
    # A shorter budget stays reachable: the default is a default, not the only
    # value, so a caller that knows its route is fast can say so.
    assert (
        InspectExecutionEngine(
            generation_timeout_seconds=60
        ).generation_timeout_seconds
        == 60
    )


@pytest.mark.tier_b
@pytest.mark.parametrize("value", [0, -1, 1.5, True, None, "18000"])
def test_a_v1_budget_that_is_not_a_positive_integer_is_refused(value):
    """Refused at construction, so a nonsense budget cannot reach an endpoint."""
    with pytest.raises(AssessmentExecutionError, match="positive integer"):
        InspectExecutionEngine(generation_timeout_seconds=value)


@pytest.mark.tier_b
@pytest.mark.parametrize("remaining", [None, 17.25])
def test_the_v1_budget_reaches_both_deadlines(monkeypatch, tmp_path, remaining):
    """Both routes, because either one alone leaves the defect in place.

    `GenerateConfig.timeout` bounds Inspect's retry loop and never reaches the
    model client; `client_timeout` is the provider-level deadline on the attempt.
    Setting only the first leaves the 600 s HTTP default on the client and the
    `APITimeoutError` still fires; setting only the second lets a timed-out
    attempt be retried into a second full budget. Measured in WO-23.
    """
    captured = {}

    def fake_get_model(_name, **kwargs):
        captured["model_kwargs"] = kwargs
        return object()

    def fake_eval(inspect_task, **_kwargs):
        captured["task_config"] = inspect_task.config
        return [durable_log(tmp_path / "result.json")]

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.inspect_eval", fake_eval
    )
    from os_organism.E3.assessment.execution import ExecutionDeadline
    engine = InspectExecutionEngine(generation_timeout_seconds=1234)
    engine.execute(
        subject=subject(),
        task=task(),
        target=AssessmentExecutionTarget(
            endpoint="http://endpoint/v1",
            provider_model_id="nvidia/Qwen3-32B-NVFP4",
        ),
        evidence_dir=tmp_path,
        **({"deadline": ExecutionDeadline(remaining, lambda: 0)} if remaining is not None else {}),
    )

    assert captured["model_kwargs"]["config"].timeout == (1234 if remaining is None else 18)
    assert captured["model_kwargs"]["client_timeout"] == (1234.0 if remaining is None else remaining)
    assert isinstance(captured["model_kwargs"]["client_timeout"], float)
    assert captured["task_config"].timeout == (1234 if remaining is None else 18)
    assert engine.generation_timeout_seconds == 1234
    # The merge adds the budget and displaces nothing the Subject declared.
    assert captured["model_kwargs"]["config"].temperature == 0.0
    assert captured["model_kwargs"]["config"].seed == 7
    assert captured["model_kwargs"]["config"].max_tokens == 64


@pytest.mark.tier_b
@pytest.mark.parametrize("owned_key", ["timeout", "max_connections"])
def test_a_subject_may_not_declare_an_engine_owned_parameter(
    monkeypatch, tmp_path, owned_key
):
    """Refused, not overridden, and refused before the endpoint is touched.

    The engine's merge would win anyway. That is not the point: a Subject that
    declares one of these is CARRYING it inside `subject_identity`, so two runs
    of one Subject at two budgets would look like two Subjects.

    Both keys, taken from `catalog_engine`'s set rather than restated, so the two
    engines cannot come to refuse different things.
    """
    from os_organism.E3.assessment.catalog_engine import _ENGINE_OWNED_SAMPLING_KEYS

    assert owned_key in _ENGINE_OWNED_SAMPLING_KEYS

    def unreachable(*_args, **_kwargs):
        raise AssertionError("the endpoint was reached by a refused Subject")

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", unreachable
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.inspect_eval", unreachable
    )
    polluted = subject(
        sampling_parameters={"temperature": 0.0, "max_tokens": 64, owned_key: 600}
    )
    with pytest.raises(
        AssessmentExecutionError, match="Gepetto-owned execution parameter"
    ):
        InspectExecutionEngine().execute(
            subject=polluted,
            task=task(),
            target=AssessmentExecutionTarget(
                endpoint="http://endpoint/v1",
                provider_model_id="nvidia/Qwen3-32B-NVFP4",
            ),
            evidence_dir=tmp_path,
        )


# Captured from this engine BEFORE the budget existed, at
# 0cb872e0e64f48699a76d8e6bcda2241ddd2b8fe, and frozen here. These two are the
# identities the store persists and that evidence binds to, and they are pure
# contract digests: no clock, no filesystem and no installed version reaches
# them, so a literal is a real before-value and not an assertion about this
# machine.
V1_FROZEN_TASK_ID = "v1-constraint-preservation-json"
V1_FROZEN_SUBJECT_IDENTITY = (
    "sha256:3fab473d3e450cb8c772509a53e5c5adc20d47e40fda549aaf9e56b9abbf281e"
)
V1_FROZEN_TASK_IDENTITY = (
    "sha256:75fd8f20359a2b42f27e5ffd5af2db2a2eb4c6a3407342d73a37624464ea3c2b"
)


def test_the_v1_budget_never_moves_a_stored_identity(monkeypatch, tmp_path):
    """The budget reaches Inspect and reaches no identity. Proven, not inspected.

    `subject_identity` and `task_identity` are asserted against literals frozen
    from the pre-change engine, which is the whole of the before/after claim for
    the two identities the store actually persists.

    `result_identity` cannot be frozen the same way and is proven by invariance
    instead. It digests the whole result, which includes the durable log's file
    digest and the installed `inspect-ai` version -- and Inspect stamps a fresh
    `eval_id` and fresh message ids into every log it writes, so the same
    execution run twice in two processes produces two different result
    identities for reasons that have nothing to do with this change. A frozen
    literal there would assert this machine's dependency set, not an identity.
    What is asserted instead is the property a literal would only have implied:
    over BYTE-IDENTICAL evidence, two different budgets produce one result
    identity. If the budget had reached the result, they could not.

    The invariance is not vacuous -- the same test asserts that the two budgets
    did reach Inspect, and that they differed.
    """
    value = subject()
    # A real V1 task, so the frozen identities are ones this engine really runs.
    task_value = private_task_entries()[0].task
    assert task_value.task_id == V1_FROZEN_TASK_ID
    evidence_dir = tmp_path / task_value.task_id
    evidence_dir.mkdir()
    # Written once and reused, so both executions map the same bytes. `execute`
    # re-reads the durable log from disk and maps that, never the in-memory value
    # Inspect handed back, so this file is the whole of the evidence.
    log_path = evidence_dir / inspect_log_name(task_value)
    durable_log(log_path, value, task_value)
    seen_budgets = []

    def fake_get_model(_name, **kwargs):
        seen_budgets.append((kwargs["config"].timeout, kwargs["client_timeout"]))
        return object()

    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.get_model", fake_get_model
    )
    monkeypatch.setattr(
        "os_organism.E3.assessment.inspect_adapter.inspect_eval",
        lambda _task, **_kwargs: [SimpleNamespace(location=str(log_path))],
    )
    target = AssessmentExecutionTarget(
        endpoint="http://endpoint/v1",
        provider_model_id="nvidia/Qwen3-32B-NVFP4",
    )

    results = [
        InspectExecutionEngine(generation_timeout_seconds=budget).execute(
            subject=value,
            task=task_value,
            target=target,
            evidence_dir=evidence_dir,
        )
        for budget in (V1_GENERATION_TIMEOUT_SECONDS, 60)
    ]

    assert seen_budgets == [
        (V1_GENERATION_TIMEOUT_SECONDS, float(V1_GENERATION_TIMEOUT_SECONDS)),
        (60, 60.0),
    ]
    assert value.subject_identity == V1_FROZEN_SUBJECT_IDENTITY
    assert task_value.task_identity == V1_FROZEN_TASK_IDENTITY
    for result in results:
        assert result.subject_identity == V1_FROZEN_SUBJECT_IDENTITY
        assert result.task_identity == V1_FROZEN_TASK_IDENTITY
    assert results[0].result_identity == results[1].result_identity
    # And the budget is nowhere in the Subject, which is what carries identity.
    assert "timeout" not in value.sampling_parameters
    assert "max_connections" not in value.sampling_parameters
