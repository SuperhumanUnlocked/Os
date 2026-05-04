# ---
# Header_Standard: "V1.4"
# Title: "S2 UI DTO Contract Tests (BL-051 AP-4)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.DtosUi"
# FilePath: "Gepetto/EC/router/tests/test_dtos_ui.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for S2 UI DTOs introduced in BL-051 AP-4. Covers
#   field presence, type stability, sub-DTO composition, the
#   uppercase per-profile RuntimeStatusLiteral, and the
#   json_schema_extra examples that the UI consumes as the
#   authoritative shape contract.
# Version: "1.0.0"
# DocID: "test-bl051-ap4-dtos-ui-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Contract tests for S2 UI DTOs (BL-051 AP-4).

These tests pin the public shape of each DTO. They check field presence,
type stability, sub-DTO composition, and the example payloads that ride
along in ``json_schema_extra``. Drift in any of these surfaces will fail
the test rather than silently break the UI contract.
"""

from typing import get_args, get_type_hints

import pytest
from pydantic import ValidationError

from Gepetto.EC.router.dtos.ui import (
    ActiveProfileDTO,
    ClientRuntimeStatusDTO,
    RuntimeProfileDTO,
    RuntimeStatusUiDTO,
)


# ============================================
# Helpers
# ============================================

def _examples(dto_cls) -> list[dict]:
    """Pull the ``json_schema_extra.examples`` list for a DTO class."""
    schema_extra = dto_cls.model_config.get("json_schema_extra", {})
    return schema_extra.get("examples", [])


# ============================================
# ActiveProfileDTO
# ============================================

class TestActiveProfileDTO:
    """Sub-DTO carried inside ClientRuntimeStatusDTO.active_profiles."""

    EXPECTED_INPUT_FIELDS = {
        "profile_id",
        "runtime_status",
        "runtime_status_since",
    }

    def test_input_fields_match_contract(self):
        assert set(ActiveProfileDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_runtime_status_accepts_canonical_uppercase_values(self):
        for value in ("OFF", "LOADING", "RUNNING", "ERROR"):
            dto = ActiveProfileDTO(
                profile_id="p",
                runtime_status=value,
                runtime_status_since="2026-05-03T12:00:00+00:00",
            )
            assert dto.runtime_status == value

    def test_runtime_status_rejects_lowercase(self):
        """Migration 007 canonicalised states uppercase — lowercase must fail."""
        with pytest.raises(ValidationError):
            ActiveProfileDTO(
                profile_id="p",
                runtime_status="running",
                runtime_status_since="2026-05-03T12:00:00+00:00",
            )

    def test_runtime_status_rejects_unknown_state(self):
        with pytest.raises(ValidationError):
            ActiveProfileDTO(
                profile_id="p",
                runtime_status="STARTING",
                runtime_status_since="2026-05-03T12:00:00+00:00",
            )

    def test_examples_round_trip(self):
        examples = _examples(ActiveProfileDTO)
        assert len(examples) >= 1
        for example in examples:
            dto = ActiveProfileDTO(**example)
            assert dto.model_dump() == example


# ============================================
# RuntimeProfileDTO
# ============================================

class TestRuntimeProfileDTO:
    """Per-profile UI projection (Concept §AP-4 + §2.3 Option D)."""

    EXPECTED_INPUT_FIELDS = {
        "profile_id",
        "client_id",
        "runtime",
        "model_id",
        "model_display_name",
        "kv_cache_budget_ui_value",
        "kv_cache_budget_min",
        "kv_cache_budget_max",
        "kv_cache_budget_step",
        "kv_cache_dtype_ui_value",
        "kv_cache_dtype_allowed",
        "max_context_ui_value",
        "max_context_min",
        "max_context_max",
        "max_context_step",
        "worker_context_ui_value",
        "worker_context_limit",
        "worker_context_step",
        "worker_capable",
        "runtime_status",
        "runtime_status_since",
    }

    def test_input_fields_match_contract(self):
        assert set(RuntimeProfileDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_numeric_field_types(self):
        hints = get_type_hints(RuntimeProfileDTO)
        # KV-cache budget is a fraction — float on all four fields.
        for field in (
            "kv_cache_budget_ui_value",
            "kv_cache_budget_min",
            "kv_cache_budget_max",
            "kv_cache_budget_step",
        ):
            assert hints[field] is float, f"{field} should be float"
        # Context fields are token counts — int.
        for field in (
            "max_context_ui_value",
            "max_context_min",
            "max_context_max",
            "max_context_step",
            "worker_context_ui_value",
            "worker_context_limit",
            "worker_context_step",
        ):
            assert hints[field] is int, f"{field} should be int"

    def test_dtype_allowed_is_list_of_str(self):
        hints = get_type_hints(RuntimeProfileDTO)
        # List[str] resolves to list[str] under get_type_hints; check origin.
        annotation = hints["kv_cache_dtype_allowed"]
        assert get_args(annotation) == (str,)

    def test_worker_capable_is_bool(self):
        hints = get_type_hints(RuntimeProfileDTO)
        assert hints["worker_capable"] is bool

    def test_runtime_status_uses_uppercase_literal(self):
        """Per-profile status uses the AP-2 canonical uppercase set."""
        with pytest.raises(ValidationError):
            self._build(runtime_status="running")
        # Sanity: uppercase succeeds.
        dto = self._build(runtime_status="RUNNING")
        assert dto.runtime_status == "RUNNING"

    def test_examples_round_trip(self):
        examples = _examples(RuntimeProfileDTO)
        assert len(examples) >= 1
        for example in examples:
            dto = RuntimeProfileDTO(**example)
            assert dto.model_dump() == example

    def test_examples_cover_running_and_off(self):
        """The two examples should illustrate at least one RUNNING and one OFF
        state so consumers see both ends of the lifecycle in the schema."""
        statuses = {ex["runtime_status"] for ex in _examples(RuntimeProfileDTO)}
        assert "RUNNING" in statuses
        assert "OFF" in statuses

    # ----- helpers -----

    def _build(self, **overrides):
        defaults = dict(
            profile_id="p",
            client_id="internal_2",
            runtime="vllm",
            model_id="qwen3-8b",
            model_display_name="Qwen3 8B",
            kv_cache_budget_ui_value=0.85,
            kv_cache_budget_min=0.10,
            kv_cache_budget_max=0.95,
            kv_cache_budget_step=0.05,
            kv_cache_dtype_ui_value="auto",
            kv_cache_dtype_allowed=["auto"],
            max_context_ui_value=32768,
            max_context_min=4096,
            max_context_max=32768,
            max_context_step=1024,
            worker_context_ui_value=8192,
            worker_context_limit=16384,
            worker_context_step=1024,
            worker_capable=True,
            runtime_status="RUNNING",
            runtime_status_since="2026-05-03T12:14:08+00:00",
        )
        defaults.update(overrides)
        return RuntimeProfileDTO(**defaults)


# ============================================
# ClientRuntimeStatusDTO
# ============================================

class TestClientRuntimeStatusDTO:
    """Per-client read-only view (Concept §AP-4, §2.5 ChatGPT-Pass-3)."""

    EXPECTED_INPUT_FIELDS = {
        "client_id",
        "display_name",
        "active_profiles",
    }

    def test_input_fields_match_contract(self):
        assert set(ClientRuntimeStatusDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_no_governance_fields_on_dto(self):
        """ChatGPT-Pass-3: no `worker_authorized`, `can_start_runtime`, etc."""
        forbidden = {
            "worker_authorized",
            "can_start_runtime",
            "read_auto_approve",
            "write_auto_approve",
            "governance_authorized",
            "approve_client_ids",
        }
        assert ClientRuntimeStatusDTO.model_fields.keys().isdisjoint(forbidden)

    def test_display_name_is_optional(self):
        hints = get_type_hints(ClientRuntimeStatusDTO)
        assert type(None) in hints["display_name"].__args__

    def test_constructs_with_empty_active_profiles(self):
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[],
        )
        assert dto.active_profiles == []

    def test_active_profiles_compose_active_profile_dto(self):
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[
                {
                    "profile_id": "p1",
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:00:00+00:00",
                }
            ],
        )
        assert isinstance(dto.active_profiles[0], ActiveProfileDTO)
        assert dto.active_profiles[0].profile_id == "p1"

    def test_supports_multiple_active_profiles(self):
        """Backend has no single-active enforcement (Concept §2.5)."""
        dto = ClientRuntimeStatusDTO(
            client_id="internal_2",
            display_name="Spark",
            active_profiles=[
                {
                    "profile_id": "p1",
                    "runtime_status": "RUNNING",
                    "runtime_status_since": "2026-05-03T12:00:00+00:00",
                },
                {
                    "profile_id": "p2",
                    "runtime_status": "LOADING",
                    "runtime_status_since": "2026-05-03T12:05:00+00:00",
                },
            ],
        )
        assert len(dto.active_profiles) == 2

    def test_examples_round_trip(self):
        examples = _examples(ClientRuntimeStatusDTO)
        assert len(examples) >= 2  # explicit: empty + populated
        for example in examples:
            dto = ClientRuntimeStatusDTO(**example)
            assert dto.model_dump() == example

    def test_examples_cover_empty_and_populated(self):
        examples = _examples(ClientRuntimeStatusDTO)
        sizes = {len(ex["active_profiles"]) for ex in examples}
        assert 0 in sizes, "Expected at least one example with empty active_profiles"
        assert any(s > 0 for s in sizes), "Expected at least one populated example"


# ============================================
# RuntimeStatusUiDTO
# ============================================

class TestRuntimeStatusUiDTO:
    """Mediator for /router/api/heavy/status (mirror of HeavyStatusResponse)."""

    EXPECTED_INPUT_FIELDS = {
        "state",
        "active_profile_id",
        "active_runtime",
        "since",
        "last_error",
        "activity",
        "health_checks",
        "warnings",
    }

    def test_input_fields_match_contract(self):
        assert set(RuntimeStatusUiDTO.model_fields.keys()) == self.EXPECTED_INPUT_FIELDS

    def test_state_is_plain_str(self):
        """State stays `str` (not Literal[...]) — see runtime.py docstring."""
        hints = get_type_hints(RuntimeStatusUiDTO)
        assert hints["state"] is str

    def test_optional_string_fields(self):
        hints = get_type_hints(RuntimeStatusUiDTO)
        for field in ("active_profile_id", "active_runtime", "last_error", "activity"):
            assert type(None) in hints[field].__args__, f"{field} should accept None"

    def test_health_checks_is_optional_dict(self):
        hints = get_type_hints(RuntimeStatusUiDTO)
        assert type(None) in hints["health_checks"].__args__

    def test_warnings_default_is_constructible_as_list(self):
        dto = RuntimeStatusUiDTO(
            state="idle",
            active_profile_id=None,
            active_runtime=None,
            since="2026-05-03T09:00:00+00:00",
            last_error=None,
            activity=None,
            health_checks=None,
            warnings=[],
        )
        assert dto.warnings == []

    def test_examples_round_trip(self):
        examples = _examples(RuntimeStatusUiDTO)
        assert len(examples) >= 1
        for example in examples:
            dto = RuntimeStatusUiDTO(**example)
            assert dto.model_dump() == example

    def test_state_field_set_matches_legacy_heavy_status_response(self):
        """Mirror check against the legacy HeavyStatusResponse field set so
        the AP-6 mediator swap stays a pure type swap. If the legacy model
        gains a field, this test fails and AP-4 must follow."""
        from Gepetto.EC.router.config.runtimes_schema import HeavyStatusResponse

        legacy_fields = set(HeavyStatusResponse.model_fields.keys())
        dto_fields = set(RuntimeStatusUiDTO.model_fields.keys())
        assert dto_fields == legacy_fields, (
            f"RuntimeStatusUiDTO ({dto_fields}) must mirror "
            f"HeavyStatusResponse ({legacy_fields})."
        )
