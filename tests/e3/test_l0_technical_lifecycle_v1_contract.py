# ---
# Header_Standard: "V1.4"
# Title: "L0 Technical Lifecycle V1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L0TechnicalLifecycleContractTests"
# FilePath: "tests/e3/test_l0_technical_lifecycle_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The discriminated observation, the task-owned protocol expectation and the task result:
#   each variant closed to its own fields, stop and streaming contradictions refused, the
#   nested response and startup contracts reused, and no validity or qualification claim.
# Version: "0.1.0"
# DocID: "e3-llmac-l0-technical-lifecycle-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L0TechnicalLifecycleV1", "E3.LlmacContracts.L0StartupBindingV1", "E3.LlmacContracts.ResponseObservationV1"]
# DependsOn: ["pip:pytest"]
# ---

"""A stop that failed and a stream that delivered nothing are both legitimate records -- these
tasks exist to observe exactly that. What is refused is a record that cannot be true: a process
reported absent though the stop command was never accepted, a timeout with no error, more
content deltas than chunks, a terminal event in a stream with no chunks at all.

Nothing here scores. The clean-restart score additionally waits on a VALID nested startup
result, and that result has no evaluator either; the dependency is a declared constant.
"""

import json
import pathlib

import pytest

from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as sb
from Gepetto.E3.llmac.contracts import l0_technical_lifecycle_v1 as tl
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro
from Gepetto.E3.llmac.identity import canonical_bytes

MODULE_PATH = pathlib.Path(tl.__file__)

STREAMING = tl.TASK_MINIMUM_STREAMING
RESTART = tl.TASK_CLEAN_RESTART
BOTH = pytest.mark.parametrize("kind", [STREAMING, RESTART])


def response(kind=STREAMING, **overrides):
    fields = {"task_kind": kind, "content": "the stream is working.", "finish_reason": "stop"}
    fields.update(overrides)
    return ro.build(**fields)


def streaming(kind=STREAMING, **overrides):
    block = {
        "http_status": 200,
        "chunk_count": 7,
        "content_delta_count": 5,
        "terminal_event_seen": True,
        "transport_error": "",
        "response": response(kind),
    }
    block.update(overrides)
    return block


def stop(**overrides):
    block = {"command_accepted": True, "process_absent": True, "timed_out": False, "error": ""}
    block.update(overrides)
    return block


def startup_observation(**overrides):
    block = {
        sb.SCHEMA_FIELD: sb.SCHEMA_V1,
        "readiness": {"reached": True, "polls": 4, "elapsed_s": 9.0, "last_status": 200},
        "identity": {
            "derived_model_id": "nvidia/Model-A",
            "request_model_ids": ["nvidia/Model-A"],
            "advertised_model_ids": ["nvidia/Model-A"],
            "expected_model_resolves": True,
            "negative_control_rejected": True,
        },
        "backend": {"observed": "MARLIN", "evidence_kind": "registration_confirmed"},
        "parser": {"observed": "qwen3_coder", "evidence_kind": "registration_confirmed"},
        "effective_binding": {
            "image_digest": "sha256:" + "a" * 64,
            "startup_profile_hash": "b" * 64,
            "rendered_launch_ref": "launch:node-1/2026-08-03",
            "parser_mode": sb.PARSER_MODE_BUILT_IN,
            "plugin_artifact_digest": None,
            "plugin_load_path": None,
            "capture_complete": True,
        },
    }
    block.update(overrides)
    return block


def observation(kind=STREAMING, **overrides):
    if kind == STREAMING:
        block = {
            tl.SCHEMA_FIELD: tl.SCHEMA_V1,
            "task_kind": STREAMING,
            "streaming": streaming(STREAMING),
        }
    else:
        block = {
            tl.SCHEMA_FIELD: tl.SCHEMA_V1,
            "task_kind": RESTART,
            "initial_stop": stop(),
            "restart_startup_observation": startup_observation(),
            "restart_streaming": streaming(RESTART),
            "final_stop": stop(),
        }
    block.update(overrides)
    return block


def expectation(kind=STREAMING, **overrides):
    block = {
        "task_kind": kind,
        "expected_stream": True,
        "expected_tool_offered": False,
        "expected_min_content_deltas": 1,
        "expected_terminal_event": True,
        "expected_non_empty_content": True,
        "expected_finish_reason": "stop",
        "accepted_answer_channels": ["content", "both"],
    }
    block.update(overrides)
    return block


def findings(kind=STREAMING, upto=None, last=tl.OUTCOME_PASS):
    """An ordered prefix of the task's criteria; the final verdict is the caller's."""
    criteria = tl.CRITERIA_BY_TASK[kind]
    count = len(criteria) if upto is None else upto
    return [
        {
            "criterion": criterion,
            "verdict": last if index == count - 1 else tl.OUTCOME_PASS,
            "detail": "",
        }
        for index, criterion in enumerate(criteria[:count])
    ]


def result(kind=STREAMING, **overrides):
    """A complete all-PASS walk, which is now the only shape a PASS may take."""
    block = {
        "task_kind": kind,
        "outcome": tl.OUTCOME_PASS,
        "failure_class": None,
        "secondary_failure_classes": [],
        "findings": findings(kind),
    }
    block.update(overrides)
    return block


def failed(kind=STREAMING, upto=3, failure_class=tl.FAIL_STREAMING, **overrides):
    block = result(
        kind,
        outcome=tl.OUTCOME_FAIL,
        failure_class=failure_class,
        findings=findings(kind, upto=upto, last=tl.OUTCOME_FAIL),
    )
    block.update(overrides)
    return block


class TestTheObservationIsDiscriminated:
    @BOTH
    def test_the_variant_validates_and_matches_its_own_field_set(self, kind):
        block = observation(kind)
        assert tl.validate_observation(block) == block
        assert sorted(block) == sorted(tl.OBSERVATION_FIELDS_BY_TASK[kind])

    @BOTH
    def test_the_variant_canonicalizes(self, kind):
        block = tl.validate_observation(observation(kind))
        assert json.loads(canonical_bytes(block).decode("utf-8")) == block

    def test_the_minimum_streaming_variant_carries_only_task_kind_and_streaming(self):
        assert sorted(tl.MINIMUM_STREAMING_FIELDS) == sorted(
            [tl.SCHEMA_FIELD, "task_kind", "streaming"]
        )

    def test_the_clean_restart_variant_carries_the_four_lifecycle_blocks(self):
        assert sorted(tl.CLEAN_RESTART_FIELDS) == sorted(
            [
                tl.SCHEMA_FIELD,
                "task_kind",
                "initial_stop",
                "restart_startup_observation",
                "restart_streaming",
                "final_stop",
            ]
        )

    def test_a_streaming_record_may_not_carry_restart_blocks(self):
        block = observation(STREAMING)
        block["final_stop"] = stop()
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_observation(block)

    def test_a_restart_record_may_not_carry_the_bare_streaming_block(self):
        block = observation(RESTART)
        block["streaming"] = streaming(RESTART)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_observation(block)

    @BOTH
    def test_a_missing_variant_field_is_refused(self, kind):
        for name in tl.OBSERVATION_FIELDS_BY_TASK[kind]:
            block = observation(kind)
            block.pop(name)
            with pytest.raises(tl.L0TechnicalLifecycleError):
                tl.validate_observation(block)

    @pytest.mark.parametrize("bad", ["L0_STARTUP_BINDING", "", None, "streaming"])
    def test_an_unknown_task_kind_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="task_kind must be one of"):
            tl.validate_observation(observation(STREAMING, task_kind=bad))

    @pytest.mark.parametrize("bad", [2, 0, "1", 1.0, True, None])
    def test_any_other_schema_version_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match=tl.SCHEMA_FIELD):
            tl.validate_observation(observation(STREAMING, **{tl.SCHEMA_FIELD: bad}))

    def test_a_non_mapping_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="must be a mapping"):
            tl.validate_observation(["not", "a", "record"])


class TestTheStreamingBlockIsEvidence:
    @pytest.mark.parametrize("name", tl.STREAMING_FIELDS)
    def test_a_missing_streaming_field_is_refused(self, name):
        block = streaming()
        block.pop(name)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="missing required field"):
            tl.validate_streaming(block, STREAMING)

    def test_an_unknown_streaming_field_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_streaming(streaming(ttft_s=0.2), STREAMING)

    @pytest.mark.parametrize("status", [None, 200, 429, 500])
    def test_a_status_or_none_is_admissible(self, status):
        assert tl.validate_streaming(streaming(http_status=status), STREAMING)

    @pytest.mark.parametrize("bad", [99, 600, "200", 200.0, True])
    def test_a_non_http_status_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="http_status"):
            tl.validate_streaming(streaming(http_status=bad), STREAMING)

    @pytest.mark.parametrize("name", ["chunk_count", "content_delta_count"])
    @pytest.mark.parametrize("bad", [-1, 1.5, "3", True, None])
    def test_a_non_count_is_refused(self, name, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match=name):
            tl.validate_streaming(streaming(**{name: bad}), STREAMING)

    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_terminal_flag_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="terminal_event_seen"):
            tl.validate_streaming(streaming(terminal_event_seen=bad), STREAMING)

    @pytest.mark.parametrize("bad", [None, 7, ["x"]])
    def test_a_non_string_transport_error_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="transport_error"):
            tl.validate_streaming(streaming(transport_error=bad), STREAMING)

    def test_more_content_deltas_than_chunks_is_a_contradiction(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="cannot outnumber"):
            tl.validate_streaming(streaming(chunk_count=3, content_delta_count=4), STREAMING)

    def test_a_terminal_event_without_a_chunk_is_a_contradiction(self):
        block = streaming(chunk_count=0, content_delta_count=0, terminal_event_seen=True)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="delivered no chunk"):
            tl.validate_streaming(block, STREAMING)

    def test_a_total_transport_failure_is_a_valid_record(self):
        """The task exists to observe this; refusing it would hide the finding."""
        block = streaming(
            http_status=None,
            chunk_count=0,
            content_delta_count=0,
            terminal_event_seen=False,
            transport_error="connection reset",
            response=response(STREAMING, content="", finish_reason="error"),
        )
        assert tl.validate_streaming(block, STREAMING)

    def test_the_response_goes_through_the_response_contract(self):
        broken = streaming()
        broken["response"]["carried_by"] = "both"
        with pytest.raises(ro.ResponseObservationError, match="contradicts its own channel"):
            tl.validate_streaming(broken, STREAMING)

    def test_the_response_must_name_the_same_task(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="evidence of the task"):
            tl.validate_streaming(streaming(response=response(RESTART)), STREAMING)

    def test_the_module_declares_no_response_vocabulary_of_its_own(self):
        for name in ("CARRIED_BY_VALUES", "build", "channel_of"):
            assert not hasattr(tl, name), name


class TestTheStopBlockRejectsContradictions:
    @pytest.mark.parametrize("name", tl.STOP_FIELDS)
    def test_a_missing_stop_field_is_refused(self, name):
        block = stop()
        block.pop(name)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="missing required field"):
            tl.validate_stop(block)

    def test_an_unknown_stop_field_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_stop(stop(signal="SIGTERM"))

    @pytest.mark.parametrize("name", ["command_accepted", "process_absent", "timed_out"])
    @pytest.mark.parametrize("bad", [1, 0, "true", None])
    def test_a_non_bool_stop_flag_is_refused(self, name, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match=name):
            tl.validate_stop(stop(**{name: bad}))

    @pytest.mark.parametrize("bad", [None, 7, ["x"]])
    def test_a_non_string_stop_error_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="error"):
            tl.validate_stop(stop(error=bad))

    def test_absence_without_an_accepted_command_is_a_contradiction(self):
        block = stop(command_accepted=False, process_absent=True)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="nothing observed the process"):
            tl.validate_stop(block)

    def test_a_timeout_with_a_clean_empty_error_is_a_contradiction(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="records no error"):
            tl.validate_stop(stop(timed_out=True, process_absent=False, error=""))

    def test_a_timeout_with_an_error_is_a_valid_record(self):
        block = stop(timed_out=True, process_absent=False, error="stop did not return in 30s")
        assert tl.validate_stop(block)

    def test_a_refused_command_is_a_valid_record(self):
        block = stop(command_accepted=False, process_absent=False, error="permission denied")
        assert tl.validate_stop(block)

    def test_an_accepted_command_that_left_the_process_running_is_a_valid_record(self):
        assert tl.validate_stop(stop(process_absent=False, error="process still present"))

    @pytest.mark.parametrize("field", ["initial_stop", "final_stop"])
    def test_both_stop_blocks_are_validated_in_the_restart_record(self, field):
        block = observation(RESTART, **{field: stop(command_accepted=False, process_absent=True)})
        with pytest.raises(tl.L0TechnicalLifecycleError, match="nothing observed the process"):
            tl.validate_observation(block)


class TestTheRestartRecordReusesTheStartupContract:
    def test_the_nested_startup_observation_validates_through_the_l0_contract(self):
        block = tl.validate_observation(observation(RESTART))
        nested = block["restart_startup_observation"]
        assert sb.validate_observation(nested) == nested

    def test_a_malformed_nested_startup_is_refused_by_that_contract(self):
        nested = startup_observation()
        nested["effective_binding"]["parser_mode"] = "NATIVE"
        with pytest.raises(sb.L0StartupBindingError, match="parser_mode must be one of"):
            tl.validate_observation(observation(RESTART, restart_startup_observation=nested))

    def test_a_nested_startup_contradiction_is_refused(self):
        nested = startup_observation()
        nested["readiness"]["polls"] = 0
        with pytest.raises(sb.L0StartupBindingError, match="observed at least once"):
            tl.validate_observation(observation(RESTART, restart_startup_observation=nested))

    def test_the_module_redeclares_no_startup_vocabulary(self):
        for name in ("PARSER_MODES", "EFFECTIVE_BINDING_FIELDS", "READINESS_FIELDS"):
            assert not hasattr(tl, name), name

    def test_a_failed_restart_startup_is_still_a_valid_record(self):
        """Whether that fails the task is a decision, and no decision lives here."""
        nested = startup_observation()
        nested["readiness"] = {"reached": False, "polls": 30, "elapsed_s": 90.0, "last_status": 503}
        assert tl.validate_observation(observation(RESTART, restart_startup_observation=nested))

    def test_the_scoring_precondition_is_declared(self):
        assert tl.RESTART_SCORING_PRECONDITION == "RESTART_STARTUP_RESULT_VALID"

    def test_the_precondition_is_declared_not_implemented(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        assert "NO DECISION FUNCTION LIVES HERE" in source
        assert "AP-6b" in source and "AP-7" in source


class TestTheExpectationIsTaskOwned:
    @BOTH
    def test_the_expectation_validates_and_matches_its_field_set(self, kind):
        block = expectation(kind)
        assert tl.validate_expectation(block) == block
        assert sorted(block) == sorted(tl.EXPECTATION_FIELDS)

    @pytest.mark.parametrize("name", tl.EXPECTATION_FIELDS)
    def test_a_missing_expectation_field_is_refused(self, name):
        block = expectation()
        block.pop(name)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="missing required field"):
            tl.validate_expectation(block)

    def test_an_unknown_expectation_field_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_expectation(expectation(expected_model_id="nvidia/Model-A"))

    def test_the_stream_flag_must_be_true(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="must be True"):
            tl.validate_expectation(expectation(expected_stream=False))

    def test_no_tool_may_be_offered(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="must be False"):
            tl.validate_expectation(expectation(expected_tool_offered=True))

    @pytest.mark.parametrize("bad", [0, -1, 1.0, "1", True, None])
    def test_at_least_one_content_delta_is_required(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="expected_min_content_deltas"):
            tl.validate_expectation(expectation(expected_min_content_deltas=bad))

    def test_a_terminal_event_is_expected(self):
        assert expectation()["expected_terminal_event"] is True

    def test_non_empty_visible_content_is_expected(self):
        assert expectation()["expected_non_empty_content"] is True

    def test_a_terminal_event_is_required_not_merely_expected(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="never observed to finish"):
            tl.validate_expectation(expectation(expected_terminal_event=False))

    def test_non_empty_visible_content_is_required(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="delivered nothing"):
            tl.validate_expectation(expectation(expected_non_empty_content=False))

    def test_the_expected_finish_is_a_clean_stop(self):
        assert expectation()["expected_finish_reason"] == tl.EXPECTED_FINISH_REASON == "stop"

    @pytest.mark.parametrize("bad", ["", "  ", None, 7, "length", "tool_calls", "STOP"])
    def test_any_other_expected_finish_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="expected_finish_reason"):
            tl.validate_expectation(expectation(expected_finish_reason=bad))

    @pytest.mark.parametrize("bad", [[], ["content", "content"], "content", None])
    def test_a_malformed_accepted_channel_list_is_refused(self, bad):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="accepted_answer_channels"):
            tl.validate_expectation(expectation(accepted_answer_channels=bad))

    @pytest.mark.parametrize(
        "bad",
        [
            ["reasoning"],
            ["neither"],
            ["content", "reasoning"],
            ["content", "both", "reasoning"],
            ["content"],
            ["both"],
            ["shouted"],
        ],
    )
    def test_any_channel_set_but_the_content_bearing_pair_is_refused(self, bad):
        """Missing, extra, reasoning-only and neither are all the same defect."""
        with pytest.raises(tl.L0TechnicalLifecycleError, match="accepted_answer_channels"):
            tl.validate_expectation(expectation(accepted_answer_channels=bad))

    def test_the_accepted_channels_are_exactly_the_content_bearing_vocabulary(self):
        assert tl.ACCEPTED_ANSWER_CHANNELS is ro.CONTENT_BEARING
        assert set(expectation()["accepted_answer_channels"]) == set(ro.CONTENT_BEARING)

    @BOTH
    def test_the_fixed_protocol_holds_for_both_task_kinds(self, kind):
        for override in (
            {"expected_stream": False},
            {"expected_tool_offered": True},
            {"expected_terminal_event": False},
            {"expected_non_empty_content": False},
            {"expected_finish_reason": "length"},
            {"accepted_answer_channels": ["content"]},
            {"expected_min_content_deltas": 0},
        ):
            with pytest.raises(tl.L0TechnicalLifecycleError):
                tl.validate_expectation(expectation(kind, **override))

    def test_the_expectation_scores_no_answer_text(self):
        """A transport admission task judges delivery, never wording."""
        for name in tl.EXPECTATION_FIELDS:
            assert "content_text" not in name
            assert name != "expected_content"

    def test_the_expectation_holds_no_manifest_value(self):
        for name in (
            "expected_model_id",
            "expected_backend",
            "expected_parser",
            "image_digest",
            "startup_profile_hash",
            "rendered_launch_ref",
        ):
            assert name not in tl.EXPECTATION_FIELDS

    def test_the_manifest_expectation_stays_the_startup_contract_s(self):
        """Clean restart consumes it by reference; this contract redeclares none of it."""
        assert not set(tl.EXPECTATION_FIELDS) & set(sb.EXPECTATION_FIELDS)


class TestTheResultIsATaskOutcome:
    @BOTH
    def test_a_complete_all_pass_result_validates(self, kind):
        block = result(kind)
        assert tl.validate_result(block) == block
        assert [entry["criterion"] for entry in block["findings"]] == list(
            tl.CRITERIA_BY_TASK[kind]
        )

    @pytest.mark.parametrize("name", tl.RESULT_FIELDS)
    def test_a_missing_result_field_is_refused(self, name):
        block = result()
        block.pop(name)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="missing required field"):
            tl.validate_result(block)

    def test_an_unknown_result_field_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_result(result(latency_s=0.4))

    def test_the_four_admitted_failure_classes(self):
        assert sorted(tl.TASK_FAILURE_CLASSES) == sorted(
            ["API_PROTOCOL", "RUNTIME_START", "STREAMING", "TIMEOUT"]
        )

    def test_every_admitted_class_is_one_the_base_contract_already_has(self):
        assert set(tl.TASK_FAILURE_CLASSES) <= set(validity.FAILURE_CLASSES)

    @pytest.mark.parametrize("name", tl.TASK_FAILURE_CLASSES)
    def test_each_admitted_class_can_be_primary(self, name):
        assert tl.validate_result(failed(failure_class=name))

    @pytest.mark.parametrize(
        "outside", ["HARNESS_DEFECT", "MANIFEST_MISMATCH", "PROFILE_MISMATCH", "PARSER", "OOM"]
    )
    def test_a_class_outside_this_task_is_refused(self, outside):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="failure_class"):
            tl.validate_result(failed(failure_class=outside))

    def test_a_pass_carries_no_failure_class(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="is PASS and names failure class"):
            tl.validate_result(result(failure_class=tl.FAIL_STREAMING))

    def test_a_fail_carries_exactly_one_primary_class(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="names no primary failure class"):
            tl.validate_result(failed(failure_class=None))

    def test_a_pass_carries_no_secondary_class(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="names secondary failure class"):
            tl.validate_result(result(secondary_failure_classes=[tl.FAIL_TIMEOUT]))

    def test_a_fail_may_carry_secondary_classes(self):
        assert tl.validate_result(failed(secondary_failure_classes=[tl.FAIL_TIMEOUT]))

    def test_the_primary_class_is_excluded_from_the_secondary_list(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="repeats its primary class"):
            tl.validate_result(failed(secondary_failure_classes=[tl.FAIL_STREAMING]))

    def test_a_repeated_secondary_class_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="lists a class twice"):
            tl.validate_result(
                failed(secondary_failure_classes=[tl.FAIL_TIMEOUT, tl.FAIL_TIMEOUT])
            )

    def test_a_secondary_class_outside_the_four_is_refused(self):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="secondary_failure_classes"):
            tl.validate_result(failed(secondary_failure_classes=["HARNESS_DEFECT"]))

    def test_no_criterion_is_mapped_to_a_failure_class(self):
        """Which class a failure belongs to is the evaluator's, not a table here."""
        for criterion in tl.RESTART_CRITERIA:
            for name in tl.TASK_FAILURE_CLASSES:
                assert not hasattr(tl, f"{criterion.upper()}_CLASS")
                assert f'"{criterion}": "{name}"' not in MODULE_PATH.read_text(encoding="utf-8")


class TestTheFindingsAreAnOrderedFirstFailurePrefix:
    """`CRITERIA_BY_TASK` is walked in order and stops at the first failure, so a result shows
    a prefix of it -- never a gap, a repeat, a reordering, or anything after the failure."""

    @BOTH
    def test_a_complete_all_pass_walk_validates(self, kind):
        assert tl.validate_result(result(kind))

    @BOTH
    def test_an_ordered_fail_prefix_validates(self, kind):
        for upto in range(1, len(tl.CRITERIA_BY_TASK[kind]) + 1):
            assert tl.validate_result(failed(kind, upto=upto))

    @BOTH
    def test_empty_findings_are_refused(self, kind):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="records no finding at all"):
            tl.validate_result(result(kind, findings=[]))

    @BOTH
    def test_a_partial_pass_is_refused(self, kind):
        count = len(tl.CRITERIA_BY_TASK[kind])
        for upto in range(1, count):
            with pytest.raises(tl.L0TechnicalLifecycleError, match="pass is only known"):
                tl.validate_result(result(kind, findings=findings(kind, upto=upto)))

    @BOTH
    def test_a_pass_containing_a_fail_is_refused(self, kind):
        block = result(kind, findings=findings(kind, last=tl.OUTCOME_FAIL))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="is PASS but records verdict"):
            tl.validate_result(block)

    @BOTH
    def test_a_fail_with_only_pass_findings_is_refused(self, kind):
        block = failed(kind, upto=len(tl.CRITERIA_BY_TASK[kind]))
        block["findings"] = findings(kind)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="its last finding"):
            tl.validate_result(block)

    @BOTH
    def test_a_duplicate_criterion_is_refused(self, kind):
        walk = findings(kind, upto=3)
        walk[2] = dict(walk[0])
        with pytest.raises(tl.L0TechnicalLifecycleError, match="records a criterion twice"):
            tl.validate_result(failed(kind, upto=3, findings=walk))

    @BOTH
    def test_a_skipped_criterion_is_refused(self, kind):
        walk = findings(kind, upto=4)
        del walk[1]
        walk[-1]["verdict"] = tl.OUTCOME_FAIL
        with pytest.raises(tl.L0TechnicalLifecycleError, match="not an ordered prefix"):
            tl.validate_result(failed(kind, findings=walk))

    @BOTH
    def test_a_reordered_walk_is_refused(self, kind):
        walk = list(reversed(findings(kind)))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="not an ordered prefix"):
            tl.validate_result(result(kind, findings=walk))

    @BOTH
    def test_a_finding_after_the_first_failure_is_refused(self, kind):
        """Two failures in one walk: the earlier one should have ended it."""
        walk = findings(kind, upto=4, last=tl.OUTCOME_FAIL)
        walk[2]["verdict"] = tl.OUTCOME_FAIL
        with pytest.raises(tl.L0TechnicalLifecycleError, match="after its first failure"):
            tl.validate_result(failed(kind, findings=walk))

    @BOTH
    def test_a_walk_that_continued_past_a_failure_is_refused_either_way(self, kind):
        """A trailing PASS after the failure trips the last-verdict rule instead."""
        walk = findings(kind, upto=4)
        walk[2]["verdict"] = tl.OUTCOME_FAIL
        with pytest.raises(tl.L0TechnicalLifecycleError, match="its last finding"):
            tl.validate_result(failed(kind, findings=walk))

    def test_the_first_criterion_alone_may_carry_a_failure(self):
        block = failed(STREAMING, upto=1)
        assert tl.validate_result(block)
        assert block["findings"][0]["criterion"] == tl.CRITERIA_BY_TASK[STREAMING][0]

    def test_the_restart_walk_opens_on_the_lifecycle_criteria(self):
        block = failed(RESTART, upto=2)
        assert [entry["criterion"] for entry in block["findings"]] == [
            "initial_stop",
            "restart_startup",
        ]
        assert tl.validate_result(block)


class TestTheFindingsAreDiscriminatedByTask:
    def test_the_streaming_criteria_are_the_seven_protocol_checks(self):
        assert tl.STREAMING_CRITERIA == (
            "stream_accepted",
            "chunks_received",
            "content_deltas",
            "terminal_event",
            "visible_content",
            "finish_reason",
            "no_tool_call",
        )

    def test_the_restart_criteria_wrap_the_streaming_ones_in_the_lifecycle(self):
        assert tl.RESTART_CRITERIA[:2] == ("initial_stop", "restart_startup")
        assert tl.RESTART_CRITERIA[-1] == "final_stop"
        assert tl.RESTART_CRITERIA[2:-1] == tl.STREAMING_CRITERIA

    @BOTH
    def test_every_streaming_criterion_is_walked_by_both_tasks(self, kind):
        walked = [entry["criterion"] for entry in result(kind)["findings"]]
        assert set(tl.STREAMING_CRITERIA) <= set(walked)

    @pytest.mark.parametrize("criterion", ["initial_stop", "restart_startup", "final_stop"])
    def test_a_lifecycle_criterion_is_refused_on_a_streaming_result(self, criterion):
        walk = findings(STREAMING, upto=1)
        walk[0]["criterion"] = criterion
        with pytest.raises(tl.L0TechnicalLifecycleError, match="for a L0_MINIMUM_STREAMING"):
            tl.validate_result(failed(STREAMING, upto=1, findings=walk))

    @pytest.mark.parametrize("criterion", ["initial_stop", "restart_startup", "final_stop"])
    def test_a_lifecycle_criterion_is_admitted_on_a_restart_result(self, criterion):
        assert criterion in tl.CRITERIA_BY_TASK[RESTART]
        assert criterion not in tl.CRITERIA_BY_TASK[STREAMING]

    def test_an_invented_criterion_is_refused(self):
        walk = findings(STREAMING, upto=1)
        walk[0]["criterion"] = "vibes"
        with pytest.raises(tl.L0TechnicalLifecycleError, match="criterion must be one of"):
            tl.validate_result(failed(STREAMING, upto=1, findings=walk))

    @pytest.mark.parametrize("name", tl.FINDING_FIELDS)
    def test_a_missing_finding_field_is_refused(self, name):
        walk = findings(STREAMING, upto=1)
        walk[0].pop(name)
        with pytest.raises(tl.L0TechnicalLifecycleError, match="missing required field"):
            tl.validate_result(failed(STREAMING, upto=1, findings=walk))

    def test_an_unknown_finding_field_is_refused(self):
        walk = findings(STREAMING, upto=1)
        walk[0]["weight"] = 1
        with pytest.raises(tl.L0TechnicalLifecycleError, match="unknown field"):
            tl.validate_result(failed(STREAMING, upto=1, findings=walk))

    @pytest.mark.parametrize("bad", ["INDETERMINATE", "ok", "", None])
    def test_a_finding_verdict_outside_pass_fail_is_refused(self, bad):
        walk = findings(STREAMING, upto=1)
        walk[0]["verdict"] = bad
        with pytest.raises(tl.L0TechnicalLifecycleError, match="verdict must be one of"):
            tl.validate_result(failed(STREAMING, upto=1, findings=walk))


class TestTheResultMakesNoValidityOrQualificationClaim:
    @pytest.mark.parametrize("name", tl.FORBIDDEN_RESULT_FIELDS)
    def test_a_forbidden_field_is_refused_by_name(self, name):
        with pytest.raises(tl.L0TechnicalLifecycleError, match="may never state"):
            tl.validate_result(result(**{name: "anything"}))

    def test_the_forbidden_set_names_the_claims_that_matter(self):
        for name in (
            "run_validity",
            "invalid_reasons",
            "parser_evidence_path",
            "operational_binding_confirmed",
            "qualification_evidence_complete",
            "candidate_attribution",
        ):
            assert name in tl.FORBIDDEN_RESULT_FIELDS

    def test_no_forbidden_field_is_also_a_declared_field(self):
        assert not set(tl.FORBIDDEN_RESULT_FIELDS) & set(tl.RESULT_FIELDS)

    def test_the_result_declares_no_run_validity_vocabulary(self):
        for name in ("RUN_VALIDITY", "INVALID_REASONS", "ABORTED"):
            assert not hasattr(tl, name), name

    def test_the_result_has_no_indeterminate_outcome(self):
        assert sorted(tl.OUTCOMES) == sorted(["FAIL", "PASS"])
        assert "INDETERMINATE" not in MODULE_PATH.read_text(encoding="utf-8")


class TestNoDecisionFunctionLivesHere:
    @pytest.mark.parametrize("name", ["evaluate", "evaluate_streaming", "decide", "score"])
    def test_the_module_exposes_no_evaluator(self, name):
        assert not hasattr(tl, name), name

    def test_the_module_exports_only_validators_and_vocabularies(self):
        functions = sorted(
            name
            for name, value in vars(tl).items()
            if not name.startswith("_")
            and callable(value)
            and not isinstance(value, type)
            and getattr(value, "__module__", "") == tl.__name__
        )
        assert functions == [
            "validate_expectation",
            "validate_observation",
            "validate_result",
            "validate_stop",
            "validate_streaming",
        ]

    def test_the_only_exported_type_is_the_refusal(self):
        types = sorted(
            name
            for name, value in vars(tl).items()
            if not name.startswith("_")
            and isinstance(value, type)
            and getattr(value, "__module__", "") == tl.__name__
        )
        assert types == ["L0TechnicalLifecycleError"]

    def test_no_lifecycle_evaluator_module_exists(self):
        llmac = MODULE_PATH.parents[1]
        for name in ("l0_technical_lifecycle.py", "lifecycle.py", "streaming.py"):
            assert not (llmac / name).exists(), name


class TestTheContractIsRuntimeNeutral:
    @pytest.mark.parametrize(
        "token", ["vllm", "sglang", "trtllm", "ollama", "127.0.0.1", "spark", "docker", "systemctl"]
    )
    def test_no_runtime_or_host_token_appears(self, token):
        assert token not in MODULE_PATH.read_text(encoding="utf-8").casefold()

    @pytest.mark.parametrize(
        "module",
        ["driver", "client", "evidence", "ledger", "manifest", "d21", "probe_specs", "adapters"],
    )
    def test_the_module_reaches_no_run_or_lifecycle_machinery(self, module):
        assert f"llmac.{module}" not in MODULE_PATH.read_text(encoding="utf-8")

    def test_the_only_llmac_imports_are_the_two_contracts_it_reuses(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        imports = sorted(line.strip() for line in source.splitlines() if "Gepetto.E3.llmac" in line)
        assert imports == [
            "from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as startup",
            "from Gepetto.E3.llmac.contracts import response_observation_v1 as ro",
        ]

    def test_the_module_names_no_transport_or_control_verb(self):
        source = MODULE_PATH.read_text(encoding="utf-8").casefold()
        for token in ("requests.", "httpx", "subprocess", "asyncio", "socket"):
            assert token not in source, token
