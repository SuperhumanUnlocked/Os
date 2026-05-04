# ---
# Header_Standard: "V1.4"
# Title: "S2 UI DTO Factory Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.TestDtoFactory"
# FilePath: "Gepetto/EC/router/tests/test_dto_factory.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for runtime_instance_to_profile_dto (BL-051 AP-7 7-β).
#   Covers full mapping, UI step injection from UI_PARAM_STEPS, NULL
#   fallbacks for *_ui_value fields, and skip-with-None semantics for
#   profiles that cannot be safely projected.
# Version: "0.1.0"
# DocID: "bl051-ap7-beta-test-dto-factory-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

"""Tests for the RuntimeInstance → RuntimeProfileDTO factory."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Optional

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router.dtos.ui import RuntimeProfileDTO
from Gepetto.EC.router.dtos.ui.factory import (
    ACTIVE_RUNTIME_STATUSES,
    client_runtime_status_from_sources,
    runtime_instance_to_profile_dto,
)
from Gepetto.EC.router.ui_param_schema import UI_PARAM_STEPS
from Gepetto.MK.governance.models import Client


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_instance(**overrides) -> RuntimeInstance:
    """Build a RuntimeInstance with all DTO-relevant fields populated.

    Defaults are deliberately distinct (not all 0/empty) so missing-field
    bugs surface as obvious mismatches.
    """
    base = dict(
        runtime_profile_id="vllm-qwen3-8b-fp4",
        model_id="qwen3-8b",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03T12:14:08+00:00",
        registered_at="2026-05-01T09:00:00+00:00",
        client_id="internal_2",
        model_display_name="Qwen3 8B",

        max_seq_len=32768,
        worker_capable=True,

        context_max_technical=32768,
        context_ui_max=32768,
        max_context_ui_value=16384,
        max_context_ui_min=4096,

        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_ui_value=0.85,
        kv_cache_budget_ui_min=0.10,

        kv_cache_dtype="fp8_e4m3",
        kv_cache_dtype_allowed=json.dumps(["auto", "fp8_e4m3", "fp8_e5m2"]),
        kv_cache_dtype_ui_value="fp8_e4m3",

        worker_context_limit=16384,
        worker_context_ui_value=8192,

        runtime_status="RUNNING",
        runtime_status_since="2026-05-03T12:14:08+00:00",
    )
    base.update(overrides)
    return RuntimeInstance(**base)


# ---------------------------------------------------------------------------
# 1. Full mapping
# ---------------------------------------------------------------------------

class TestFullMapping:
    """Instance with all fields set maps 1:1 to the DTO."""

    def test_maps_full_runtime_instance_to_dto(self):
        inst = _make_instance()
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert isinstance(dto, RuntimeProfileDTO)
        assert dto.profile_id == "vllm-qwen3-8b-fp4"
        assert dto.client_id == "internal_2"
        assert dto.runtime == "vllm"
        assert dto.model_id == "qwen3-8b"
        assert dto.model_display_name == "Qwen3 8B"
        assert dto.kv_cache_budget_ui_value == 0.85
        assert dto.kv_cache_budget_min == 0.10
        assert dto.kv_cache_budget_max == 0.95
        assert dto.kv_cache_dtype_ui_value == "fp8_e4m3"
        assert dto.kv_cache_dtype_allowed == ["auto", "fp8_e4m3", "fp8_e5m2"]
        assert dto.max_context_ui_value == 16384
        assert dto.max_context_min == 4096
        assert dto.max_context_max == 32768
        assert dto.worker_context_ui_value == 8192
        assert dto.worker_context_limit == 16384
        assert dto.worker_capable is True
        assert dto.runtime_status == "RUNNING"
        assert dto.runtime_status_since == "2026-05-03T12:14:08+00:00"


# ---------------------------------------------------------------------------
# 2. UI step injection
# ---------------------------------------------------------------------------

class TestStepInjection:
    """Step values come from UI_PARAM_STEPS, not from the DB row."""

    def test_step_values_come_from_ui_param_schema(self):
        inst = _make_instance()
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.kv_cache_budget_step == UI_PARAM_STEPS["kv_cache_budget"]
        assert dto.max_context_step == UI_PARAM_STEPS["max_context"]
        assert dto.worker_context_step == UI_PARAM_STEPS["worker_context"]


# ---------------------------------------------------------------------------
# 3. NULL fallbacks for *_ui_value fields
# ---------------------------------------------------------------------------

class TestNullFallbacks:
    """When a UI value is NULL the mapper falls back to the bound."""

    def test_kv_cache_budget_ui_value_null_falls_back_to_ui_max(self):
        inst = _make_instance(kv_cache_budget_ui_value=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.kv_cache_budget_ui_value == inst.kv_cache_budget_ui_max

    def test_max_context_ui_value_null_falls_back_to_context_ui_max(self):
        inst = _make_instance(max_context_ui_value=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.max_context_ui_value == inst.context_ui_max

    def test_worker_context_ui_value_null_falls_back_to_limit(self):
        inst = _make_instance(worker_context_ui_value=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.worker_context_ui_value == inst.worker_context_limit

    def test_kv_cache_dtype_ui_value_null_uses_first_allowed(self):
        inst = _make_instance(kv_cache_dtype_ui_value=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        # First entry of ["auto", "fp8_e4m3", "fp8_e5m2"] is "auto".
        assert dto.kv_cache_dtype_ui_value == "auto"

    def test_model_display_name_null_passes_through_as_none(self):
        # NULL-tolerant by contract — UI falls back to model_id / profile_id.
        inst = _make_instance(model_display_name=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.model_display_name is None


# ---------------------------------------------------------------------------
# 4. Skip-with-None for unrenderable rows
# ---------------------------------------------------------------------------

class TestSkipSemantics:
    """Profiles missing required surface return None (endpoint skips them)."""

    def test_dtype_null_with_empty_allowed_returns_none(self):
        inst = _make_instance(
            kv_cache_dtype_ui_value=None,
            kv_cache_dtype_allowed="[]",
        )
        assert runtime_instance_to_profile_dto(inst) is None

    def test_dtype_null_with_invalid_allowed_json_returns_none(self):
        # kv_cache_dtype_allowed_list raises JSONDecodeError on parse-fail;
        # mapper must catch and skip.
        inst = _make_instance(
            kv_cache_dtype_ui_value=None,
            kv_cache_dtype_allowed="not-json",
        )
        assert runtime_instance_to_profile_dto(inst) is None

    def test_missing_kv_cache_budget_bounds_returns_none(self):
        inst = _make_instance(
            kv_cache_budget_ui_value=None,
            kv_cache_budget_ui_max=None,  # fallback source also missing
        )
        assert runtime_instance_to_profile_dto(inst) is None

    def test_missing_max_context_bounds_returns_none(self):
        inst = _make_instance(
            max_context_ui_value=None,
            context_ui_max=None,
        )
        assert runtime_instance_to_profile_dto(inst) is None

    def test_missing_worker_context_limit_returns_none(self):
        inst = _make_instance(
            worker_context_ui_value=None,
            worker_context_limit=None,
        )
        assert runtime_instance_to_profile_dto(inst) is None


# ---------------------------------------------------------------------------
# 5. runtime_status_since handling
# ---------------------------------------------------------------------------

class TestStatusSince:
    """runtime_status_since defaults to empty string when DB row is NULL."""

    def test_null_runtime_status_since_becomes_empty_string(self):
        inst = _make_instance(runtime_status_since=None)
        dto = runtime_instance_to_profile_dto(inst)

        assert dto is not None
        assert dto.runtime_status_since == ""


# ---------------------------------------------------------------------------
# 6. Per-client status mapper (BL-051 AP-7 7-γ)
# ---------------------------------------------------------------------------

def _make_client(
    client_id: str = "internal_2",
    display_name: Optional[str] = "Spark",
) -> Client:
    """Build a Client dataclass with all fields filled with safe defaults."""
    return Client(
        client_id=client_id,
        display_name=display_name,
        client_type="internal",
        policy_role=None,
        visible_in_ui=True,
        active_profile_id=None,
        max_lines=None,
        max_bytes=None,
        allow_full_file=False,
        read_auto_approve=False,
        write_auto_approve=False,
        ollama_authorized=False,
        worker_authorized=False,
        governance_authorized=False,
        registry_authorized=False,
        description=None,
        workspace_root=None,
    )


class TestActiveStatusesConstant:

    def test_active_set_excludes_off(self):
        assert "OFF" not in ACTIVE_RUNTIME_STATUSES

    def test_active_set_includes_loading_running_error(self):
        assert ACTIVE_RUNTIME_STATUSES == frozenset({"LOADING", "RUNNING", "ERROR"})


class TestClientRuntimeStatusMapping:

    def test_filters_by_client_id(self):
        inst_a = _make_instance(
            runtime_profile_id="vllm-a", client_id="internal_2",
            runtime_status="RUNNING",
        )
        inst_b = _make_instance(
            runtime_profile_id="trt-b", client_id="internal_3",
            runtime_status="RUNNING",
        )
        client = _make_client(client_id="internal_2")

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_a, inst_b], client,
        )

        assert dto.client_id == "internal_2"
        assert dto.display_name == "Spark"
        assert [p.profile_id for p in dto.active_profiles] == ["vllm-a"]

    def test_excludes_off_profiles(self):
        inst_running = _make_instance(
            runtime_profile_id="vllm-a", runtime_status="RUNNING",
        )
        inst_off = _make_instance(
            runtime_profile_id="vllm-b", runtime_status="OFF",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_running, inst_off], client,
        )

        ids = [p.profile_id for p in dto.active_profiles]
        assert ids == ["vllm-a"]
        assert "vllm-b" not in ids

    def test_includes_loading_running_error(self):
        inst_loading = _make_instance(
            runtime_profile_id="vllm-loading", runtime_status="LOADING",
        )
        inst_running = _make_instance(
            runtime_profile_id="vllm-running", runtime_status="RUNNING",
        )
        inst_error = _make_instance(
            runtime_profile_id="vllm-error", runtime_status="ERROR",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_loading, inst_running, inst_error], client,
        )

        statuses = {p.runtime_status for p in dto.active_profiles}
        assert statuses == {"LOADING", "RUNNING", "ERROR"}

    def test_active_profiles_sorted_by_profile_id(self):
        inst_z = _make_instance(
            runtime_profile_id="z-profile", runtime_status="RUNNING",
        )
        inst_a = _make_instance(
            runtime_profile_id="a-profile", runtime_status="RUNNING",
        )
        inst_m = _make_instance(
            runtime_profile_id="m-profile", runtime_status="RUNNING",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_z, inst_a, inst_m], client,
        )

        assert [p.profile_id for p in dto.active_profiles] == [
            "a-profile", "m-profile", "z-profile",
        ]

    def test_unknown_slot_returns_dto_with_none_display_name(self):
        # MK doesn't know the slot → caller passes client=None.
        # Mapper must still return a valid DTO with empty active_profiles.
        dto = client_runtime_status_from_sources(
            "internal_2", [], None,
        )

        assert dto.client_id == "internal_2"
        assert dto.display_name is None
        assert dto.active_profiles == []

    def test_null_runtime_status_since_becomes_empty_string_in_active_profile(self):
        inst = _make_instance(
            runtime_profile_id="vllm-a",
            runtime_status="RUNNING",
            runtime_status_since=None,
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst], client,
        )

        assert dto.active_profiles[0].runtime_status_since == ""

    def test_multi_active_profiles_supported(self):
        # Concept v0.8.4 §2.5: backend allows multi-active per device;
        # single-active is a UI state-machine concern.
        inst_a = _make_instance(
            runtime_profile_id="vllm-a", runtime_status="RUNNING",
        )
        inst_b = _make_instance(
            runtime_profile_id="trt-b", runtime_status="RUNNING",
        )
        client = _make_client()

        dto = client_runtime_status_from_sources(
            "internal_2", [inst_a, inst_b], client,
        )

        assert len(dto.active_profiles) == 2
