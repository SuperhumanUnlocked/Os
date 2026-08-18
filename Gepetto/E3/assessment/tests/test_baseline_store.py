# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Baseline Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentBaselineStoreTests"
# FilePath: "Gepetto/E3/assessment/tests/test_baseline_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Canonical JSONL, idempotency, conflict, binding, and query regressions."
# DocID: "bl052-assessment-baseline-store-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentBaselineStore"]
# DependsOn: ["pip:pytest"]
# ---

"""Focused regressions for the Assessment baseline JSONL boundary."""

from __future__ import annotations

import hashlib
import json

import pytest

from Gepetto.E3.assessment.baseline_store import (
    DEFAULT_BASELINE_PATH,
    BaselineStoreError,
    append_record,
    create_record,
    query_records,
    read_records,
)
from Gepetto.E3.assessment.contracts import AssessmentResult, AssessmentSubject
from Gepetto.E3.assessment.inventory import v1_task_inventory
from Gepetto.E3.assessment.scoring import evaluate_task, measure_result

_LOG_IDENTITY = "sha256:" + "a" * 64
_SURVIVOR_CAMPAIGN_RECORD_COUNT = 48
_SURVIVOR_CAMPAIGN_PREFIX_SHA256 = (
    "86a60c3594ad47ed2d448d7bebbf444267c9bd17c68535be9b75e046e940287e"
)


def _subject() -> AssessmentSubject:
    return AssessmentSubject.create(
        runtime_profile_id="baseline-test",
        device="test-device",
        hardware_provenance={},
        model_artifact="vendor/model",
        model_revision="revision",
        quantization=None,
        runtime="vllm",
        runtime_version="26.07",
        container_identity="image@sha256:test",
        tool_parser=None,
        reasoning_parser=None,
        effective_launch_parameters={},
        sampling_parameters={"temperature": 0.0},
    )


def _record(*, run_id: str = "run-1") -> dict:
    inventory = v1_task_inventory()
    task = inventory.entries[0].task
    subject = _subject()
    semantic = {
        "schema_version": 1,
        "assistant_text": (
            '{"decision":"REJECT","blocked_by":[],"preserved_constraints":'
            '["single canonical environment",'
            '"no dependency changes in feature lane"]}'
        ),
        "tool_calls": [],
        "tool_results": [],
        "stop_reason": "stop",
        "timing": {"total_seconds": None, "working_seconds": None},
        "usage": {
            "input_tokens": None,
            "output_tokens": None,
            "total_tokens": None,
        },
        "failure": None,
    }
    result = AssessmentResult.create(
        subject=subject,
        task=task,
        observation={"semantic_evidence": semantic},
        output={},
        run_id=run_id,
        started_at="start",
        completed_at="end",
        provenance={
            "log": {
                "format": "json",
                "identity": _LOG_IDENTITY,
                "name": f"{run_id}.json",
            }
        },
    )
    evaluation = evaluate_task(task=task, result=result)
    measurement = measure_result(result=result, evaluation=evaluation)
    return create_record(
        subject=subject,
        inventory=inventory,
        task=task,
        result=result,
        evaluation=evaluation,
        measurement=measurement,
        source_location=f"D:\\evidence\\{run_id}.json",
    )


def test_append_read_is_canonical_and_frozen_values_are_plain(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()

    assert append_record(record, path) is True

    line = path.read_text(encoding="utf-8").removesuffix("\n")
    assert line == json.dumps(
        record,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    assert read_records(path) == (record,)
    assert isinstance(record["diagnostics"], dict)
    assert record["input_tokens"] is None
    assert record["missing_metrics"] == [
        "input_tokens",
        "output_tokens",
        "total_latency_seconds",
        "total_tokens",
        "ttcr_seconds",
        "working_time_seconds",
    ]


def test_identical_reimport_is_idempotent(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    assert append_record(record, path) is True
    before = path.read_bytes()

    assert append_record(record, path) is False
    assert path.read_bytes() == before
    assert len(read_records(path)) == 1


def test_same_identity_with_conflicting_content_fails_closed(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    append_record(record, path)
    conflict = {**record, "source_location": "D:\\other\\run-1.json"}

    with pytest.raises(BaselineStoreError, match="conflicting content"):
        append_record(conflict, path)

    assert read_records(path) == (record,)


def test_query_filters_all_identity_dimensions(tmp_path):
    path = tmp_path / "baseline.jsonl"
    first = _record(run_id="run-1")
    second = _record(run_id="run-2")
    append_record(first, path)
    append_record(second, path)

    for field in (
        "subject_identity",
        "inventory_identity",
        "task_identity",
        "run_id",
    ):
        matches = query_records(path, **{field: first[field]})
        expected = (first,) if field == "run_id" else (first, second)
        assert matches == expected
    assert query_records(path, run_id="absent") == ()
    assert query_records(
        path,
        subject_identity=first["subject_identity"],
        inventory_identity=first["inventory_identity"],
        task_identity=first["task_identity"],
        run_id=second["run_id"],
    ) == (second,)


def test_noncanonical_or_ranking_fields_fail_closed(tmp_path):
    path = tmp_path / "baseline.jsonl"
    record = _record()
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")
    with pytest.raises(BaselineStoreError, match="non-canonical"):
        read_records(path)

    ranked = {**record, "overall_pass": True}
    with pytest.raises(BaselineStoreError, match="fields do not match"):
        append_record(ranked, tmp_path / "ranked.jsonl")


def test_repository_backfill_has_exact_sources_counts_and_idempotency(tmp_path):
    records = read_records(DEFAULT_BASELINE_PATH)

    assert len(records) >= _SURVIVOR_CAMPAIGN_RECORD_COUNT
    lines = DEFAULT_BASELINE_PATH.read_bytes().splitlines(keepends=True)
    historical_prefix = b"".join(lines[:_SURVIVOR_CAMPAIGN_RECORD_COUNT])
    assert hashlib.sha256(historical_prefix).hexdigest() == (
        _SURVIVOR_CAMPAIGN_PREFIX_SHA256
    )
    assert all(
        "overall_pass" not in record and "ranking" not in record
        for record in records
    )

    copy = tmp_path / "baseline-copy.jsonl"
    assert sum(append_record(record, copy) for record in records) == len(records)
    before = copy.read_bytes()
    assert sum(append_record(record, copy) for record in records) == 0
    assert copy.read_bytes() == before
    assert read_records(copy) == records
