# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Readiness Policy v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ReadinessPolicyV1Tests"
# FilePath: "tests/e3/test_readiness_policy_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-28"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the closed Readiness Policy: strategy and method vocabularies, the
#   request path grammar, accepted-status list, cadence and budget bounds, and the three
#   response checks with their per-kind field discipline.
# Version: "0.1.0"
# DocID: "a15958fcf6f84449bcdfca4b8dc260b4555ddea1505fa0f531a39316b17ecf1c"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ReadinessPolicyV1", "E3.LlmacContracts.ProfileV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import readiness_policy_v1 as rp
from Gepetto.E3.llmac.contracts.readiness_policy_v1 import ReadinessPolicyError

from .profile_v1_test_support import readiness


def check(kind, **fields):
    block = {"kind": kind, "pattern": None, "pointer": None, "expected": None}
    block.update(fields)
    return block


class TestTheClosedVocabularies:
    def test_the_field_set_is_exact(self):
        assert rp.READINESS_POLICY_FIELDS == (
            "strategy",
            "method",
            "path",
            "success_statuses",
            "initial_delay",
            "poll_interval",
            "fast_window",
            "slow_window",
            "timeout",
            "response_check",
        )

    def test_the_strategy_vocabulary_is_closed(self):
        assert rp.STRATEGIES == ("HTTP_POLL",)

    def test_the_method_vocabulary_is_closed(self):
        assert rp.METHODS == ("GET", "POST")

    def test_the_three_response_checks_are_closed(self):
        assert rp.RESPONSE_CHECK_KINDS == ("JSON_POINTER_EQUALS", "NONE", "REGEX")

    @pytest.mark.parametrize("value", ["TCP_CONNECT", "http_poll", "", None])
    def test_an_unknown_strategy_is_refused(self, value):
        with pytest.raises(ReadinessPolicyError, match="strategy must be one of"):
            rp.validate_readiness_policy(readiness(strategy=value))

    @pytest.mark.parametrize("value", ["HEAD", "get", "", None])
    def test_an_unknown_method_is_refused(self, value):
        with pytest.raises(ReadinessPolicyError, match="method must be one of"):
            rp.validate_readiness_policy(readiness(method=value))

    @pytest.mark.parametrize("name", rp.READINESS_POLICY_FIELDS)
    def test_every_field_is_required(self, name):
        policy = readiness()
        del policy[name]
        with pytest.raises(ReadinessPolicyError, match="missing required field"):
            rp.validate_readiness_policy(policy)

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(ReadinessPolicyError, match="has unknown field"):
            rp.validate_readiness_policy(readiness(retries=3))

    @pytest.mark.parametrize("value", [["/health"], "/health", None, 7])
    def test_the_policy_must_be_a_mapping(self, value):
        with pytest.raises(ReadinessPolicyError, match="must be a mapping"):
            rp.validate_readiness_policy(value)


class TestTheRealRuntimeVariants:
    @pytest.mark.parametrize(
        "path,method", [("/health", "GET"), ("/health_generate", "GET"), ("/health_generate", "POST")]
    )
    def test_the_runtime_families_readiness_shapes_validate(self, path, method):
        policy = readiness(path=path, method=method)
        assert rp.validate_readiness_policy(policy) is policy

    def test_a_models_listing_check_validates(self):
        policy = readiness(
            path="/v1/models",
            response_check=check("JSON_POINTER_EQUALS", pointer="/data/0/object", expected="model"),
        )
        assert rp.validate_readiness_policy(policy)

    def test_a_body_marker_check_validates(self):
        policy = readiness(response_check=check("REGEX", pattern=r"^\{\"status\":\"ok\"\}$"))
        assert rp.validate_readiness_policy(policy)

    def test_a_slow_cold_start_budget_validates(self):
        policy = readiness(initial_delay=30, poll_interval=10, fast_window=60, slow_window=1200, timeout=1800)
        assert rp.validate_readiness_policy(policy)


class TestThePathGrammar:
    @pytest.mark.parametrize("path", ["/health", "/", "/v1/models", "/health_generate", "/a.b~c-d"])
    def test_an_absolute_path_validates(self, path):
        assert rp.validate_readiness_policy(readiness(path=path))

    @pytest.mark.parametrize(
        "path",
        [
            "health",
            "http://127.0.0.1:8001/health",
            "/health?ready=1",
            "/health#frag",
            "/health probe",
            "/../etc",
            "/./health",
            "//health",
            "/health/",
            "",
            7,
            None,
        ],
    )
    def test_a_non_path_is_refused(self, path):
        with pytest.raises(ReadinessPolicyError, match="path"):
            rp.validate_readiness_policy(readiness(path=path))


class TestSuccessStatuses:
    @pytest.mark.parametrize("statuses", [[200], [200, 204], [100, 599]])
    def test_a_sorted_unique_status_list_validates(self, statuses):
        assert rp.validate_readiness_policy(readiness(success_statuses=statuses))

    def test_the_list_must_not_be_empty(self):
        with pytest.raises(ReadinessPolicyError, match="at least one accepted status"):
            rp.validate_readiness_policy(readiness(success_statuses=[]))

    def test_the_list_must_be_sorted(self):
        with pytest.raises(ReadinessPolicyError, match="must be sorted"):
            rp.validate_readiness_policy(readiness(success_statuses=[204, 200]))

    def test_the_list_must_be_unique(self):
        with pytest.raises(ReadinessPolicyError, match="must not repeat a status"):
            rp.validate_readiness_policy(readiness(success_statuses=[200, 200]))

    @pytest.mark.parametrize("status", [99, 600, 0, -200])
    def test_a_status_outside_the_http_range_is_refused(self, status):
        with pytest.raises(ReadinessPolicyError, match="must be a status in"):
            rp.validate_readiness_policy(readiness(success_statuses=[status]))

    @pytest.mark.parametrize("status", ["200", 200.0, True, None])
    def test_a_non_int_status_is_refused(self, status):
        with pytest.raises(ReadinessPolicyError, match="success_statuses"):
            rp.validate_readiness_policy(readiness(success_statuses=[status]))

    def test_the_list_must_be_a_list(self):
        with pytest.raises(ReadinessPolicyError, match="success_statuses must be a list"):
            rp.validate_readiness_policy(readiness(success_statuses=200))


class TestTheCadenceBudget:
    @pytest.mark.parametrize("name", rp.DURATION_FIELDS)
    @pytest.mark.parametrize("value", ["2", None, True, float("nan"), float("inf")])
    def test_a_non_number_duration_is_refused(self, name, value):
        with pytest.raises(ReadinessPolicyError, match=name):
            rp.validate_readiness_policy(readiness(**{name: value}))

    @pytest.mark.parametrize("name", rp.DURATION_FIELDS)
    def test_a_negative_duration_is_refused(self, name):
        with pytest.raises(ReadinessPolicyError, match="must not be negative"):
            rp.validate_readiness_policy(readiness(**{name: -1}))

    @pytest.mark.parametrize("name", rp.POSITIVE_DURATION_FIELDS)
    def test_a_zero_cadence_or_budget_is_refused(self, name):
        with pytest.raises(ReadinessPolicyError, match="must be greater than 0"):
            rp.validate_readiness_policy(readiness(**{name: 0}))

    @pytest.mark.parametrize("name", rp.PHASE_FIELDS)
    def test_a_zero_phase_is_legal(self, name):
        assert rp.validate_readiness_policy(readiness(**{name: 0}))

    def test_a_cadence_larger_than_the_budget_is_refused(self):
        with pytest.raises(ReadinessPolicyError, match="exceeds the whole budget"):
            rp.validate_readiness_policy(readiness(poll_interval=900, timeout=600))

    def test_phases_that_do_not_fit_the_budget_are_refused(self):
        with pytest.raises(ReadinessPolicyError, match="which exceeds"):
            rp.validate_readiness_policy(readiness(initial_delay=30, fast_window=60, slow_window=540, timeout=600))

    def test_phases_that_exactly_fill_the_budget_validate(self):
        assert rp.validate_readiness_policy(
            readiness(initial_delay=0, fast_window=60, slow_window=540, timeout=600)
        )

    def test_a_float_cadence_validates(self):
        assert rp.validate_readiness_policy(readiness(poll_interval=2.5))


class TestTheResponseCheck:
    @pytest.mark.parametrize("name", rp.RESPONSE_CHECK_FIELDS)
    def test_every_check_field_is_required(self, name):
        block = check("NONE")
        del block[name]
        with pytest.raises(ReadinessPolicyError, match="missing required field"):
            rp.validate_readiness_policy(readiness(response_check=block))

    def test_an_unknown_check_field_is_refused(self):
        with pytest.raises(ReadinessPolicyError, match="has unknown field"):
            rp.validate_readiness_policy(readiness(response_check=check("NONE", timeout=1)))

    @pytest.mark.parametrize("kind", ["CONTAINS", "regex", "", None])
    def test_an_unknown_check_kind_is_refused(self, kind):
        with pytest.raises(ReadinessPolicyError, match="response_check.kind must be one of"):
            rp.validate_readiness_policy(readiness(response_check=check(kind)))

    @pytest.mark.parametrize("field", ["pattern", "pointer", "expected"])
    def test_kind_none_carries_nothing(self, field):
        block = check("NONE", **{field: "x"})
        with pytest.raises(ReadinessPolicyError, match=f"response_check.{field} must be null"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("pattern", ["([", "a{2,1}", "(?P<n>x)(?P<n>y)", "*"])
    def test_a_pattern_that_is_not_a_pattern_is_refused(self, pattern):
        block = check("REGEX", pattern=pattern)
        with pytest.raises(ReadinessPolicyError, match="not a valid regular expression"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("pattern", ["", None, 7, True])
    def test_a_missing_pattern_is_refused(self, pattern):
        block = check("REGEX", pattern=pattern)
        with pytest.raises(ReadinessPolicyError, match="pattern must be a non-empty string"):
            rp.validate_readiness_policy(readiness(response_check=block))

    def test_an_oversized_pattern_is_refused(self):
        block = check("REGEX", pattern="a" * (rp.MAX_PATTERN_LENGTH + 1))
        with pytest.raises(ReadinessPolicyError, match="at most"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("field", ["pointer", "expected"])
    def test_a_regex_check_carries_no_pointer_fields(self, field):
        block = check("REGEX", pattern="ok", **{field: "x"})
        with pytest.raises(ReadinessPolicyError, match=f"response_check.{field} must be null"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("pointer", ["", "/data", "/data/0/id", "/a~0b", "/a~1b"])
    def test_a_valid_json_pointer_is_accepted(self, pointer):
        block = check("JSON_POINTER_EQUALS", pointer=pointer, expected="model")
        assert rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("pointer", ["data", "/a~2b", "/a~", "/a b", 7, None])
    def test_a_malformed_json_pointer_is_refused(self, pointer):
        block = check("JSON_POINTER_EQUALS", pointer=pointer, expected="model")
        with pytest.raises(ReadinessPolicyError, match="pointer"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("expected", ["model", 1, 1.5, True, False])
    def test_a_scalar_expectation_is_accepted(self, expected):
        block = check("JSON_POINTER_EQUALS", pointer="/data/0/object", expected=expected)
        assert rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("expected", [None, {"id": "x"}, ["x"]])
    def test_a_non_scalar_expectation_is_refused(self, expected):
        block = check("JSON_POINTER_EQUALS", pointer="/data/0/object", expected=expected)
        with pytest.raises(ReadinessPolicyError, match="expected"):
            rp.validate_readiness_policy(readiness(response_check=block))

    def test_a_pointer_check_carries_no_pattern(self):
        block = check("JSON_POINTER_EQUALS", pointer="/data", expected="x", pattern="ok")
        with pytest.raises(ReadinessPolicyError, match="response_check.pattern must be null"):
            rp.validate_readiness_policy(readiness(response_check=block))

    @pytest.mark.parametrize("value", [["kind"], "NONE", None, 7])
    def test_the_check_must_be_a_mapping(self, value):
        with pytest.raises(ReadinessPolicyError, match="response_check must be a mapping"):
            rp.validate_readiness_policy(readiness(response_check=value))


class TestNothingIsExecuted:
    def test_a_pattern_that_would_match_everything_is_still_only_compiled(self):
        policy = readiness(response_check=check("REGEX", pattern=".*"))
        assert rp.validate_readiness_policy(policy) is policy

    def test_the_validator_returns_the_same_object_it_was_given(self):
        policy = readiness()
        assert rp.validate_readiness_policy(policy) is policy
