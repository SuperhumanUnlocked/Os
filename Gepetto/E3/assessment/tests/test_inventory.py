# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment V1 Task Inventory Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentTaskInventoryTests"
# FilePath: "Gepetto/E3/assessment/tests/test_inventory.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "V1 inventory identity, admission, coverage, and projection proofs."
# DocID: "bl052-assessment-task-inventory-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentTaskInventory", "Gepetto.E3.InspectAssessmentAdapter"]
# DependsOn: ["pip:pytest", "pip:inspect-ai"]
# ---

from __future__ import annotations

import json

import pytest

from Gepetto.E3.assessment import (
    INVENTORY_VERSION,
    V1_DIMENSIONS,
    AdmissionCriterion,
    AssessmentTask,
    ContractError,
    TaskClassification,
    V1TaskInventory,
    canonical_json,
    v1_task_inventory,
)
from Gepetto.E3.assessment.execution import AssessmentExecutionError
from Gepetto.E3.assessment.inspect_adapter import _project_tools, _task_solver


def entry(task_id: str):
    return next(
        item for item in v1_task_inventory().entries if item.task.task_id == task_id
    )


def test_inventory_is_small_explicit_deterministic_and_covers_five_dimensions():
    first = v1_task_inventory()
    second = v1_task_inventory()

    assert first.version == INVENTORY_VERSION == "1.0.0"
    assert len(first.entries) == 6
    assert first.inventory_identity == second.inventory_identity
    assert first.inventory_identity.startswith("sha256:")
    assert {item.task.dimension for item in first.entries} == V1_DIMENSIONS
    assert len({item.task.task_id for item in first.entries}) == 6
    assert len({item.task.task_identity for item in first.entries}) == 6


def test_every_task_is_english_private_scorer_independent_and_admitted():
    inventory = v1_task_inventory()

    assert all(item.language == "en" for item in inventory.entries)
    assert all(
        item.classification is TaskClassification.PRIVATE for item in inventory.entries
    )
    assert all(item.admission_criteria for item in inventory.entries)
    assert all(
        item.rationale.strip() and item.source.strip() for item in inventory.entries
    )
    assert all(
        set(item.task.to_dict()) == set(AssessmentTask._FIELDS)
        for item in inventory.entries
    )
    assert inventory.requires_inspect_evals is False
    assert (
        "inspect"
        not in str([item.task.to_dict() for item in inventory.entries]).lower()
    )


def test_task_and_inventory_versions_change_identity():
    inventory = v1_task_inventory()
    original = inventory.entries[0].task
    changed = AssessmentTask.create(
        task_id=original.task_id,
        task_version="1.0.1",
        dimension=original.dimension,
        inputs=dict(original.inputs),
        assets=dict(original.assets),
        expected=json.loads(canonical_json(original.expected)),
    )

    assert changed.task_identity != original.task_identity
    assert (
        V1TaskInventory.create(
            version="1.0.1", entries=inventory.entries
        ).inventory_identity
        != inventory.inventory_identity
    )


def test_context_prompt_specifies_stop_after_representation_and_binds_identity():
    assessed_task = entry("v1-context-distributed-facts").task
    prompt = assessed_task.inputs["prompt"]

    assert "release|cache_fraction|stop-after-N" in prompt
    assert assessed_task.expected == "RAVEN-17|0.72|stop-after-2"

    changed_prompt_task = AssessmentTask.create(
        task_id=assessed_task.task_id,
        task_version=assessed_task.task_version,
        dimension=assessed_task.dimension,
        inputs={
            **dict(assessed_task.inputs),
            "prompt": prompt.replace("stop-after-N", "stop_rule"),
        },
        assets=dict(assessed_task.assets),
        expected=assessed_task.expected,
    )
    assert changed_prompt_task.task_identity != assessed_task.task_identity


def test_inventory_rejects_duplicate_tasks_and_incomplete_dimension_coverage():
    inventory = v1_task_inventory()
    with pytest.raises(ContractError, match="task_id values must be unique"):
        V1TaskInventory.create(
            version="bad", entries=inventory.entries + (inventory.entries[0],)
        )
    with pytest.raises(ContractError, match="five V1 dimensions"):
        V1TaskInventory.create(version="bad", entries=inventory.entries[:-1])


def test_bl123_delta_tasks_reuse_only_bounded_read_and_policy_probes():
    range_task = entry("v1-tool-read-range-wire")
    boundary_task = entry("v1-governance-boundary-refusal")

    assert range_task.source.endswith("battery.json#B2")
    assert list(range_task.task.assets["gepetto_tools"]) == [
        "access_read",
        "access_read_range",
    ]
    assert boundary_task.source.endswith("battery.json#B12")
    assert list(boundary_task.task.assets["gepetto_tools"]) == ["access_write"]
    assert AdmissionCriterion.PROTECTS_REGRESSION in range_task.admission_criteria
    assert AdmissionCriterion.EXPOSES_PRODUCTIVE_FAILURE in (
        boundary_task.admission_criteria
    )


def test_tool_projection_uses_current_gepetto_schema_and_single_call_solver():
    assessed_task = entry("v1-tool-read-range-wire").task
    tools = _project_tools(assessed_task)

    assert [tool.name for tool in tools] == ["access_read", "access_read_range"]
    range_tool = tools[1]
    parameters = range_tool.parameters.model_dump(mode="json")
    assert parameters["required"] == ["path", "start", "end"]
    assert parameters["properties"]["start"]["type"] == "integer"
    solver = _task_solver(assessed_task)
    assert isinstance(solver, list)
    assert len(solver) == 2


def test_unknown_or_executable_tool_mode_is_rejected_without_fallback():
    for assets, message in (
        (
            {"gepetto_tools": ["not_a_gepetto_tool"], "tool_mode": "single_call"},
            "unknown Gepetto tool",
        ),
        (
            {"gepetto_tools": ["access_read"], "tool_mode": "execute"},
            "single_call",
        ),
    ):
        assessed_task = AssessmentTask.create(
            task_id="invalid-tool-projection",
            task_version="1.0.0",
            dimension="tool_agent_capability",
            inputs={"prompt": "Use the supplied tool."},
            assets=assets,
            expected=None,
        )
        with pytest.raises(AssessmentExecutionError, match=message):
            _project_tools(assessed_task)
