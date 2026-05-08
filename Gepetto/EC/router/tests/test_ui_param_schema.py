# ---
# Header_Standard: "V1.4"
# Title: "S2 UI Parameter Schema Tests (BL-051 AP-4)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.UiParamSchema"
# FilePath: "Gepetto/EC/router/tests/test_ui_param_schema.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for `Gepetto/EC/router/ui_param_schema.py` (BL-051 AP-4,
#   v0.8.4 Option D). Pins the constant values and the lookup helper, and
#   reflects the constant keys against `RuntimeProfileDTO` field names so
#   any rename on either side fails the suite.
# Version: "1.0.0"
# DocID: "test-bl051-ap4-ui-param-schema-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""Contract tests for the S2 UI parameter schema constants (BL-051 AP-4).

These tests are deliberately strict: drift in either the constants or the
DTO field names should surface here before it reaches the UI.
"""

import pytest

from Gepetto.EC.router.dtos.ui import RuntimeProfileDTO
from Gepetto.EC.router.ui_param_schema import UI_PARAM_STEPS, get_step


# ============================================
# Constant values
# ============================================

class TestUiParamSteps:
    """Pin the published step values."""

    def test_keys_are_exactly_the_three_known_parameters(self):
        assert set(UI_PARAM_STEPS.keys()) == {
            "kv_cache_budget",
            "max_context",
            "worker_context",
        }

    def test_kv_cache_budget_step_is_5_percent(self):
        assert UI_PARAM_STEPS["kv_cache_budget"] == 0.05

    def test_max_context_step_is_1024_tokens(self):
        assert UI_PARAM_STEPS["max_context"] == 1024

    def test_worker_context_step_is_1024_tokens(self):
        assert UI_PARAM_STEPS["worker_context"] == 1024

    def test_value_types_match_parameter_kind(self):
        """Float for fractional parameter, int for token-counted parameters."""
        assert isinstance(UI_PARAM_STEPS["kv_cache_budget"], float)
        assert isinstance(UI_PARAM_STEPS["max_context"], int)
        assert isinstance(UI_PARAM_STEPS["worker_context"], int)


# ============================================
# get_step helper
# ============================================

class TestGetStep:
    """Pin the lookup helper behaviour."""

    @pytest.mark.parametrize(
        "param_name,expected",
        [
            ("kv_cache_budget", 0.05),
            ("max_context", 1024),
            ("worker_context", 1024),
        ],
    )
    def test_returns_step_for_known_parameter(self, param_name, expected):
        assert get_step(param_name) == expected

    def test_raises_key_error_for_unknown_parameter(self):
        with pytest.raises(KeyError) as excinfo:
            get_step("does_not_exist")
        # Error message should help the caller — list known parameters.
        msg = str(excinfo.value)
        assert "does_not_exist" in msg
        assert "kv_cache_budget" in msg


# ============================================
# Reflection: constant keys vs RuntimeProfileDTO field names
# ============================================

class TestConstantKeysReflectDtoFields:
    """Each UI_PARAM_STEPS key must match a `*_step` field on RuntimeProfileDTO.

    This binds the constant to the contract: rename a key without touching
    the DTO (or vice versa) and the suite fails.
    """

    def test_each_key_has_matching_step_field_on_dto(self):
        dto_fields = set(RuntimeProfileDTO.model_fields.keys())
        for key in UI_PARAM_STEPS:
            expected_field = f"{key}_step"
            assert expected_field in dto_fields, (
                f"UI_PARAM_STEPS key {key!r} expects field "
                f"{expected_field!r} on RuntimeProfileDTO but it is missing."
            )

    def test_no_step_field_on_dto_lacks_a_constant(self):
        """Reverse direction: every `*_step` field on the DTO must be backed
        by a UI_PARAM_STEPS entry."""
        dto_fields = set(RuntimeProfileDTO.model_fields.keys())
        step_fields = {f for f in dto_fields if f.endswith("_step")}
        expected_step_fields = {f"{k}_step" for k in UI_PARAM_STEPS}
        assert step_fields == expected_step_fields, (
            f"RuntimeProfileDTO has step fields {step_fields} but "
            f"UI_PARAM_STEPS only covers {expected_step_fields}."
        )
