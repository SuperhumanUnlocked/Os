# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Operator Entry Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentOperatorEntryTests"
# FilePath: "Gepetto/E3/assessment/tests/test_operator_entry.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "New-scope and explicit-resume proofs for the operator entry point."
# DocID: "bl052-assessment-operator-entry-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentOperatorEntry"]
# DependsOn: ["pip:pytest"]
# ---

"""Operator entry delegates one safe new or resumed scope to the runner."""

import json
from pathlib import Path

from Gepetto.E3.assessment.operator_entry import (
    run_operator_assessment,
    select_operator_candidate,
)


def _descriptor(tmp_path: Path) -> Path:
    path = tmp_path / "subject.json"
    path.write_text(json.dumps({"runtime": "vllm"}), encoding="utf-8")
    return path


def test_new_run_allocates_unique_uncreated_scope_and_delegates(
    monkeypatch, tmp_path
):
    captured = {}
    sentinel = object()

    def fake_run(**kwargs):
        captured.update(kwargs)
        assert not Path(kwargs["evidence_root"]).exists()
        return sentinel

    monkeypatch.setattr(
        "Gepetto.E3.assessment.operator_entry.run_v1_assessment", fake_run
    )
    parent = tmp_path / "durable-runs"

    result = run_operator_assessment(
        subject_descriptor=_descriptor(tmp_path),
        endpoint="http://endpoint/v1",
        evidence_parent=parent,
    )

    scope = Path(captured["evidence_root"])
    assert result is sentinel
    assert scope.parent == parent.resolve()
    assert scope.name.startswith("assessment-v1-")
    assert not parent.exists()
    assert captured["subject"] == {"runtime": "vllm"}
    assert captured["endpoint"] == "http://endpoint/v1"


def test_explicit_resume_delegates_existing_scope_without_replacement(
    monkeypatch, tmp_path
):
    captured = {}
    sentinel = object()

    def fake_run(**kwargs):
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        "Gepetto.E3.assessment.operator_entry.run_v1_assessment", fake_run
    )
    scope = tmp_path / "existing-scope"
    scope.mkdir()

    result = run_operator_assessment(
        subject_descriptor=_descriptor(tmp_path),
        endpoint="http://endpoint/v1",
        resume=scope,
    )

    assert result is sentinel
    assert Path(captured["evidence_root"]) == scope.resolve()
    assert "baseline_path" not in captured


def test_a_run_never_receives_a_baseline_path(monkeypatch, tmp_path):
    """A run produces a candidate; only an explicit selection may touch truth."""
    captured = {}
    monkeypatch.setattr(
        "Gepetto.E3.assessment.operator_entry.run_v1_assessment",
        lambda **kwargs: captured.update(kwargs),
    )

    run_operator_assessment(
        subject_descriptor=_descriptor(tmp_path),
        endpoint="http://endpoint/v1",
        evidence_parent=tmp_path / "runs",
    )

    assert set(captured) == {
        "subject",
        "endpoint",
        "api_key",
        "evidence_root",
        "engine",
    }


def test_selection_delegates_the_named_scope_and_baseline(monkeypatch, tmp_path):
    captured = {}
    sentinel = object()

    def fake_select(**kwargs):
        captured.update(kwargs)
        return sentinel

    monkeypatch.setattr(
        "Gepetto.E3.assessment.operator_entry.select_v1_assessment", fake_select
    )
    scope = tmp_path / "decided-scope"
    scope.mkdir()
    baseline = tmp_path / "baseline.jsonl"

    result = select_operator_candidate(select=scope, baseline_path=baseline)

    assert result is sentinel
    assert Path(captured["evidence_root"]) == scope.resolve()
    assert captured["baseline_path"] == baseline