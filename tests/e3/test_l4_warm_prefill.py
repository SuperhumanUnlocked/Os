# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L4 Warm Prefill Evaluator Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L4WarmPrefillTests"
# FilePath: "tests/e3/test_l4_warm_prefill.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The warm-prefill instrument on its own terms: device agreement against real artifacts,
#   the refusals that keep instrument faults out of the verdict, the two-criterion ladder,
#   trial cardinality from one to five, and summaries that derive without erasing.
# Version: "0.1.0"
# DocID: "e3-llmac-l4-warm-prefill-tests-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L4WarmPrefill", "E3.LlmacContracts.L4WarmMeasurementV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The expectation is built here rather than read from the catalog: the authored task has its
own contract test, and an instrument exercisable only through one workload would be a
workload-shaped instrument.

The line this file defends hardest is the one between a refusal and a FAIL. A device that
disagrees with its own descriptor, trials of two different workloads, a runtime contradicting
its own token accounting: each must raise, and none may reach the findings list, because a
synthetic failing outcome would be aggregated later as though it were a measurement.
"""

import pathlib

import pytest

from Gepetto.E3.llmac import l4_warm_prefill as wp
from Gepetto.E3.llmac.contracts import l4_warm_measurement_v1 as wm
from Gepetto.E3.llmac.ledger import descriptor as device
from Gepetto.E3.llmac.validity import ASSESSMENT_OUTCOMES, FAILURE_CLASSES

from . import l4_measurement_test_support as sup


def expectation(**overrides):
    block = {
        "task_kind": wp.TASK_WARM_PREFILL,
        "expected_finish_reason": "length",
        "expected_output_tokens": sup.DEFAULT_OUTPUT_TOKENS,
    }
    block.update(overrides)
    return block


def failing(result):
    return next(entry for entry in result["findings"] if entry["verdict"] == wp.OUTCOME_FAIL)


def artifacts(**overrides):
    return {"descriptor": sup.descriptor(), "observation": sup.observation(), **overrides}


class TestTheExpectationContract:
    def test_the_reference_expectation_is_accepted(self):
        block = expectation()
        assert wp.validate_expectation(block) == block

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(wp.WarmPrefillError, match="unknown field"):
            wp.validate_expectation(expectation(max_ttft_s=0.5))

    @pytest.mark.parametrize("name", wp.EXPECTATION_FIELDS)
    def test_a_missing_field_is_refused(self, name):
        block = expectation()
        del block[name]
        with pytest.raises(wp.WarmPrefillError, match="missing required field"):
            wp.validate_expectation(block)

    def test_another_task_kind_is_refused(self):
        with pytest.raises(wp.WarmPrefillError, match="task_kind must be one of"):
            wp.validate_expectation(expectation(task_kind="L2_STRUCTURED_OUTPUT_GUIDED"))

    @pytest.mark.parametrize("value", [0, -1, 1.5, True, "128", None])
    def test_a_malformed_token_budget_is_refused(self, value):
        with pytest.raises(wp.WarmPrefillError, match="expected_output_tokens"):
            wp.validate_expectation(expectation(expected_output_tokens=value))

    def test_the_expectation_carries_no_device_and_no_limit(self):
        """The device is per-run and a limit would make this a graded task."""
        assert "device_id" not in wp.EXPECTATION_FIELDS
        assert not [name for name in wp.EXPECTATION_FIELDS if "max_" in name or "_s" in name]

    def test_the_expectation_carries_no_trial_count(self):
        assert not [name for name in wp.EXPECTATION_FIELDS if "trial" in name]


class TestDeviceAgreement:
    def test_the_reference_record_agrees_with_its_artifacts(self):
        block = wp.require_device_agreement(sup.record(), **artifacts())
        assert block["device_id"] == sup.DEVICE_ID

    def test_a_wrong_descriptor_digest_is_refused(self):
        record = sup.record(measurement_device=sup.device_block(descriptor_digest="b" * 64))
        with pytest.raises(wp.WarmPrefillError, match="names descriptor digest"):
            wp.require_device_agreement(record, **artifacts())

    def test_a_wrong_observation_digest_is_refused(self):
        record = sup.record(measurement_device=sup.device_block(observation_digest="c" * 64))
        with pytest.raises(wp.WarmPrefillError, match="names observation digest"):
            wp.require_device_agreement(record, **artifacts())

    def test_a_reference_naming_another_descriptor_is_refused(self):
        record = sup.record(
            measurement_device=sup.device_block(
                device_descriptor_binding_ref=f"catalog:other-platform/v1/{'a' * 64}"
            )
        )
        with pytest.raises(wp.WarmPrefillError, match="binds descriptor other-platform"):
            wp.require_device_agreement(record, **artifacts())

    def test_a_reference_naming_another_version_is_refused(self):
        record = sup.record(
            measurement_device=sup.device_block(
                device_descriptor_binding_ref=f"catalog:{sup.DESCRIPTOR_ID}/v2/{'a' * 64}"
            )
        )
        with pytest.raises(wp.WarmPrefillError, match="binds descriptor"):
            wp.require_device_agreement(record, **artifacts())

    def test_an_observation_from_another_device_is_refused(self):
        """Reachable because `device_id` is outside the observation digest: two machines with
        identical readings hash the same, and only the identity comparison separates them."""
        other = sup.observation(device_id="other-509a")
        assert device.observation_digest(other) == device.observation_digest(sup.observation())
        with pytest.raises(wp.WarmPrefillError, match="observation describes 'other-509a'"):
            wp.require_device_agreement(sup.record(), descriptor=sup.descriptor(), observation=other)

    def test_a_descriptor_for_another_device_is_caught_by_its_own_digest(self):
        """Stated rather than duplicated: `device_id` is inside the descriptor digest, so a
        renamed descriptor cannot reach the identity comparison -- it fails hashing first."""
        other = sup.descriptor(device_id="other-509a")
        assert device.descriptor_digest(other) != device.descriptor_digest(sup.descriptor())
        with pytest.raises(wp.WarmPrefillError, match="names descriptor digest"):
            wp.require_device_agreement(sup.record(), descriptor=other, observation=sup.observation())

    def test_an_unusable_artifact_is_refused_as_this_module_s_error(self):
        with pytest.raises(wp.WarmPrefillError, match="not usable"):
            wp.require_device_agreement(
                sup.record(), descriptor={"descriptor_schema_version": 1}, observation=sup.observation()
            )

    def test_the_artifact_refusal_stays_the_cause(self):
        with pytest.raises(wp.WarmPrefillError) as refused:
            wp.require_device_agreement(
                sup.record(), descriptor={"descriptor_schema_version": 1}, observation=sup.observation()
            )
        assert isinstance(refused.value.__cause__, device.DescriptorError)

    def test_agreement_is_never_a_finding(self):
        """The whole point of invariant four: a mismatch raises and never becomes a verdict."""
        record = sup.record(measurement_device=sup.device_block(descriptor_digest="b" * 64))
        with pytest.raises(wp.WarmPrefillError):
            wp.attribute(record, expectation(), **artifacts())
        assert "device" not in " ".join(wp.CRITERIA)


class TestTheDescriptorGateDecidesTheChain:
    """Matching digests prove the record named these two artifacts; they prove nothing about
    whether the two agree with each other. That answer is the descriptor gate's, and the
    attributable path has to ask it -- otherwise a genuine descriptor and a genuine observation
    that describe different machines would attribute a performance figure to either of them."""

    @staticmethod
    def _drift(axis):
        return "wsl2" if axis == "platform_mode" else "drifted-value"

    def _record_naming(self, descriptor_block, observation_block):
        """A record that names this pair truthfully, so only the gate can refuse it."""
        return sup.record(
            measurement_device=sup.device_block_for(descriptor_block, observation_block)
        )

    def test_a_descriptor_bound_to_another_observation_is_refused(self):
        other = sup.observation_reading("os_version", "22.04")
        bound = sup.descriptor(derived_from_observation_digest=device.observation_digest(other))
        record = self._record_naming(bound, sup.observation())
        with pytest.raises(wp.WarmPrefillError) as refused:
            wp.require_device_agreement(record, descriptor=bound, observation=sup.observation())
        assert "descriptor gate refused" in str(refused.value)
        assert "is bound to observation" in str(refused.value)

    def test_the_binding_marker_does_not_move_the_descriptor_digest(self):
        """Which is why the record still names it truthfully and the gate is what refuses."""
        other = sup.observation_reading("os_version", "22.04")
        bound = sup.descriptor(derived_from_observation_digest=device.observation_digest(other))
        assert device.descriptor_digest(bound) == device.descriptor_digest(sup.descriptor())

    def test_one_changed_platform_axis_is_refused_and_stays_visible(self):
        drifted = sup.observation_reading("gpu_driver_version", "999.99.99")
        record = self._record_naming(sup.descriptor(), drifted)
        with pytest.raises(wp.WarmPrefillError) as refused:
            wp.require_device_agreement(record, descriptor=sup.descriptor(), observation=drifted)
        cause = str(refused.value)
        assert "gpu_driver_version" in cause
        assert "999.99.99" in cause
        assert sup.RAW_CAPTURE["gpu_driver"] in cause

    @pytest.mark.parametrize("axis", device.PLATFORM_AXES)
    def test_every_axis_the_descriptor_names_is_covered_by_the_gate(self, axis):
        drifted = sup.observation_reading(axis, self._drift(axis))
        record = self._record_naming(sup.descriptor(), drifted)
        with pytest.raises(wp.WarmPrefillError, match=axis):
            wp.require_device_agreement(record, descriptor=sup.descriptor(), observation=drifted)

    def test_the_axis_rules_are_not_copied_into_this_module(self):
        """The gate owns the comparison; a second copy would be a second set of rules."""
        source = pathlib.Path(wp.__file__).read_text(encoding="utf-8")
        assert "PLATFORM_AXES" not in source
        for axis in device.PLATFORM_AXES:
            assert axis not in source, axis

    def test_attribute_returns_neither_a_verdict_nor_a_measurement_after_a_chain_refusal(self):
        drifted = sup.observation_reading("kernel_release", "9.9.9-drift")
        record = self._record_naming(sup.descriptor(), drifted)
        # The measurement itself is sound, so the refusal is the chain's and nothing else's.
        assert wp.evaluate(record, expectation())["outcome"] == wp.OUTCOME_PASS
        with pytest.raises(wp.WarmPrefillError, match="descriptor gate refused"):
            wp.attribute(record, expectation(), descriptor=sup.descriptor(), observation=drifted)

    def test_a_chain_refusal_never_becomes_a_finding_or_a_summary(self):
        drifted = sup.observation_reading("firmware_version", "9.9.9")
        record = self._record_naming(sup.descriptor(), drifted)
        result = wp.evaluate(record, expectation())
        assert result["outcome"] == wp.OUTCOME_PASS
        assert [entry["criterion"] for entry in result["findings"]] == list(wp.CRITERIA)
        assert not [name for name in wp.CRITERIA if "device" in name or "gate" in name]

    def test_the_valid_reference_chain_still_attributes_and_summarizes(self):
        full = wp.attribute(sup.record(), expectation(), **artifacts())
        assert full["result"]["outcome"] == wp.OUTCOME_PASS
        assert full["measurement"] == wp.summarize(sup.record())
        assert full["measurement"]["measured_trial_count"] == 3

    def test_the_reference_pair_passes_the_gate_on_every_axis(self):
        gate = device.gate_check(sup.descriptor(), sup.observation())
        assert gate.passed
        assert gate.mismatch_axes == ()


class TestTheInstrumentRefusesRatherThanScores:
    def test_two_workloads_in_one_measurement_are_refused(self):
        measured = [sup.trial(0), sup.trial(1, input_tokens=200)]
        with pytest.raises(wp.WarmPrefillError, match="not trials of one workload"):
            wp.evaluate(sup.record(measured), expectation())

    def test_a_finish_contradicting_its_own_token_count_is_refused(self):
        measured = [sup.trial(0, output_tokens=sup.DEFAULT_OUTPUT_TOKENS - 10)]
        with pytest.raises(wp.WarmPrefillError, match="contradicted itself"):
            wp.evaluate(sup.record(measured), expectation())

    def test_a_malformed_record_is_refused_as_this_module_s_error(self):
        with pytest.raises(wp.WarmPrefillError, match="unknown field"):
            wp.evaluate(sup.record(summary={}), expectation())

    def test_the_record_refusal_stays_the_cause(self):
        with pytest.raises(wp.WarmPrefillError) as refused:
            wp.evaluate(sup.record(warmup=[]), expectation())
        assert isinstance(refused.value.__cause__, wm.L4WarmMeasurementError)

    def test_another_task_s_record_is_refused(self):
        with pytest.raises(wp.WarmPrefillError, match="task_kind must be one of"):
            wp.evaluate(sup.record(task_kind="L2_STRUCTURED_OUTPUT_GUIDED"), expectation())

    def test_the_cross_task_guard_fires_when_a_second_kind_is_admitted(self, monkeypatch):
        assert len(wp.TASK_KINDS) == 1
        monkeypatch.setattr(wp, "TASK_KINDS", (*wp.TASK_KINDS, "L4_SECOND_KIND"))
        with pytest.raises(wp.WarmPrefillError, match="never applied to another task"):
            wp.evaluate(sup.record(task_kind="L4_SECOND_KIND"), expectation())

    def test_a_refusal_produces_no_result_at_all(self):
        measured = [sup.trial(0), sup.trial(1, input_tokens=200)]
        with pytest.raises(wp.WarmPrefillError) as refused:
            wp.evaluate(sup.record(measured), expectation())
        assert "PASS" not in str(refused.value) and "FAIL" not in str(refused.value)


class TestTheCriterionLadder:
    def test_a_conforming_warm_measurement_passes(self):
        result = wp.evaluate(sup.record(), expectation())
        assert result["outcome"] == wp.OUTCOME_PASS
        assert result["failure_class"] is None
        assert [entry["criterion"] for entry in result["findings"]] == list(wp.CRITERIA)

    def test_a_visible_error_fails_the_exchange(self):
        measured = [sup.trial(0), wm.build_trial(trial_index=1, visible_error="upstream reset")]
        result = wp.evaluate(sup.record(measured), expectation())
        assert failing(result)["criterion"] == "no_visible_error"
        assert result["failure_class"] == wp.FAIL_API_PROTOCOL

    def test_the_error_text_reaches_the_finding_and_is_not_parsed(self):
        text = "HTTP 503: upstream connection reset by peer"
        measured = [wm.build_trial(trial_index=0, visible_error=text)]
        result = wp.evaluate(sup.record(measured), expectation())
        assert text in failing(result)["detail"]
        assert result["failure_class"] == wp.FAIL_API_PROTOCOL

    def test_an_early_stop_is_the_wrong_workload_and_reads_as_schema(self):
        measured = [sup.trial(0), sup.trial(1, finish_reason="stop", output_tokens=40)]
        result = wp.evaluate(sup.record(measured), expectation())
        assert failing(result)["criterion"] == "finish_reason"
        assert result["failure_class"] == wp.FAIL_SCHEMA

    def test_the_finish_finding_records_how_much_work_arrived(self):
        measured = [sup.trial(0, finish_reason="stop", output_tokens=40)]
        assert "40 output token" in failing(wp.evaluate(sup.record(measured), expectation()))["detail"]

    def test_a_visible_error_outranks_a_wrong_finish(self):
        measured = [
            wm.build_trial(trial_index=0, visible_error="boom"),
            sup.trial(1, finish_reason="stop", output_tokens=40),
        ]
        result = wp.evaluate(sup.record(measured), expectation())
        assert failing(result)["criterion"] == "no_visible_error"

    def test_exactly_one_criterion_fails_and_it_is_the_last_finding(self):
        measured = [sup.trial(0, finish_reason="stop", output_tokens=40)]
        result = wp.evaluate(sup.record(measured), expectation())
        failures = [e for e in result["findings"] if e["verdict"] == wp.OUTCOME_FAIL]
        assert len(failures) == 1
        assert result["findings"][-1] is failures[0]

    def test_no_number_decides_the_outcome(self):
        """A tenfold slower, hungrier warm measurement is still a PASS: L4 measures."""
        slow = sup.trial(0, ttft_s=9.9, end_to_end_s=99.0, peak_accelerator_memory_bytes=90_000_000_000,
                         steady_accelerator_memory_bytes=89_000_000_000, host_memory_bytes=80_000_000_000)
        assert wp.evaluate(sup.record([slow]), expectation())["outcome"] == wp.OUTCOME_PASS


class TestTrialCardinalityIsNotTaskIdentity:
    @pytest.mark.parametrize("count", [1, 2, 3, 4, 5])
    def test_any_measured_trial_count_evaluates(self, count):
        measured = [sup.trial(index) for index in range(count)]
        assert wp.evaluate(sup.record(measured), expectation())["outcome"] == wp.OUTCOME_PASS

    def test_the_visit_a_three_trial_case(self):
        measured = [sup.trial(index) for index in range(3)]
        result = wp.evaluate(sup.record(measured), expectation())
        assert result["outcome"] == wp.OUTCOME_PASS
        summary = wp.summarize(sup.record(measured))
        assert summary["measured_trial_count"] == 3
        assert len(summary["measured_trials"]) == 3
        assert len(summary["derived_per_trial"]) == 3

    @pytest.mark.parametrize("warmups", [1, 2, 3])
    def test_any_warm_up_count_evaluates_and_never_enters_the_measurement(self, warmups):
        warmup = [sup.trial(index) for index in range(warmups)]
        summary = wp.summarize(sup.record(warmup=warmup))
        assert summary["warmup_trial_count"] == warmups
        assert summary["measured_trial_count"] == 3
        assert len(summary["measured_trials"]) == 3

    def test_a_warm_up_value_never_reaches_a_distribution(self):
        odd = sup.trial(0, ttft_s=99.0, end_to_end_s=199.0)
        summary = wp.summarize(sup.record(warmup=[odd]))
        assert summary["distribution"]["ttft_s"]["max"] < 99.0
        assert 99.0 not in [trial["ttft_s"] for trial in summary["measured_trials"]]


class TestTheDerivation:
    def test_the_rates_are_exact_functions_of_the_readings(self):
        trial = sup.trial(0)
        derived = wp.derive_trial(trial)
        window = trial["end_to_end_s"] - trial["ttft_s"]
        assert derived["inter_token_latency_s"] == window / (trial["output_tokens"] - 1)
        assert derived["decode_tokens_per_s"] == (trial["output_tokens"] - 1) / window
        assert derived["end_to_end_tokens_per_s"] == trial["output_tokens"] / trial["end_to_end_s"]

    def test_a_single_token_trial_has_no_inter_token_latency(self):
        trial = sup.trial(0, output_tokens=1)
        derived = wp.derive_trial(trial)
        assert derived["inter_token_latency_s"] is None
        assert derived["decode_tokens_per_s"] is None
        assert derived["end_to_end_tokens_per_s"] is not None

    def test_a_trial_that_measured_nothing_has_no_rate(self):
        with pytest.raises(wp.WarmPrefillError, match="measured nothing"):
            wp.derive_trial(wm.build_trial(trial_index=0, visible_error="boom"))

    def test_the_derivation_is_deterministic(self):
        assert wp.summarize(sup.record()) == wp.summarize(sup.record())

    def test_the_raw_trials_survive_the_summary_verbatim(self):
        record = sup.record()
        summary = wp.summarize(record)
        assert summary["measured_trials"] == record["measured_trials"]

    def test_the_summary_does_not_alias_the_record(self):
        record = sup.record()
        summary = wp.summarize(record)
        summary["measured_trials"][0]["ttft_s"] = 99.0
        assert record["measured_trials"][0]["ttft_s"] != 99.0

    @pytest.mark.parametrize("metric", wp.DISTRIBUTION_METRICS)
    def test_every_declared_metric_is_summarized(self, metric):
        assert wp.summarize(sup.record())["distribution"][metric] is not None

    @pytest.mark.parametrize("metric", wp.DISTRIBUTION_METRICS)
    def test_every_statistic_is_a_value_some_trial_produced(self, metric):
        summary = wp.summarize(sup.record([sup.trial(index) for index in range(4)]))
        observed = [entry[metric] for entry in summary["measured_trials"]] if metric in wm.MEASURED_FIELDS else [
            entry[metric] for entry in summary["derived_per_trial"]
        ]
        for name in wp.DISTRIBUTION_STATISTICS:
            assert summary["distribution"][metric][name] in observed, (metric, name)

    def test_no_mean_is_reported(self):
        summary = wp.summarize(sup.record())
        assert sorted(summary["distribution"]["ttft_s"]) == sorted(wp.DISTRIBUTION_STATISTICS)
        assert "mean" not in summary["distribution"]["ttft_s"]

    def test_the_median_of_an_even_count_is_the_lower_observed_value(self):
        measured = [sup.trial(index) for index in range(4)]
        summary = wp.summarize(sup.record(measured))
        values = sorted(trial["ttft_s"] for trial in measured)
        assert summary["distribution"]["ttft_s"]["median"] == values[1]

    def test_a_metric_no_trial_could_produce_is_reported_as_absent(self):
        summary = wp.summarize(sup.record([sup.trial(0, output_tokens=1)]))
        assert summary["distribution"]["inter_token_latency_s"] is None
        assert summary["distribution"]["decode_tokens_per_s"] is None

    def test_a_measurement_that_visibly_failed_has_no_distribution(self):
        measured = [sup.trial(0), wm.build_trial(trial_index=1, visible_error="boom")]
        with pytest.raises(wp.WarmPrefillError, match="a number about nothing"):
            wp.summarize(sup.record(measured))

    def test_the_summary_carries_the_device_it_was_measured_on(self):
        assert wp.summarize(sup.record())["measurement_device"] == sup.device_block()

    def test_the_summary_names_its_phase(self):
        assert wp.summarize(sup.record())["measurement_phase"] == wm.MEASUREMENT_PHASE_WARM


class TestAttributeIsTheOnlyPathToAMeasurement:
    def test_a_passing_measurement_yields_a_summary(self):
        full = wp.attribute(sup.record(), expectation(), **artifacts())
        assert full["result"]["outcome"] == wp.OUTCOME_PASS
        assert full["measurement"]["measured_trial_count"] == 3

    def test_a_failing_measurement_yields_none(self):
        measured = [sup.trial(0, finish_reason="stop", output_tokens=40)]
        full = wp.attribute(sup.record(measured), expectation(), **artifacts())
        assert full["result"]["outcome"] == wp.OUTCOME_FAIL
        assert full["measurement"] is None

    def test_device_agreement_is_proven_before_the_verdict(self):
        """A record that would FAIL on its own still refuses first on the device."""
        measured = [sup.trial(0, finish_reason="stop", output_tokens=40)]
        record = sup.record(measured, measurement_device=sup.device_block(descriptor_digest="b" * 64))
        with pytest.raises(wp.WarmPrefillError, match="descriptor digest"):
            wp.attribute(record, expectation(), **artifacts())


class TestTheResultStaysInsideTheFrozenVocabulary:
    def test_the_result_carries_exactly_its_declared_fields(self):
        assert sorted(wp.evaluate(sup.record(), expectation())) == sorted(wp.RESULT_FIELDS)

    def test_every_finding_carries_exactly_its_declared_fields(self):
        for entry in wp.evaluate(sup.record(), expectation())["findings"]:
            assert sorted(entry) == sorted(wp.FINDING_FIELDS)

    def test_the_outcomes_are_frozen_assessment_outcomes(self):
        assert set(wp.OUTCOMES) <= set(ASSESSMENT_OUTCOMES)

    def test_the_failure_classes_are_frozen_failure_classes(self):
        declared = {value for name, value in vars(wp).items() if name.startswith("FAIL_")}
        assert declared <= set(FAILURE_CLASSES)
        assert declared == {wp.FAIL_API_PROTOCOL, wp.FAIL_SCHEMA}

    def test_no_resource_or_stream_class_is_reached_without_reading_the_error(self):
        for name in ("STREAMING", "RESOURCE_LIMIT", "OOM", "TIMEOUT"):
            assert name not in {v for k, v in vars(wp).items() if k.startswith("FAIL_")}

    def test_the_schema_version_is_the_record_s_own(self):
        assert wp.evaluate(sup.record(), expectation())["schema_version"] == wm.SCHEMA_V1

    def test_the_criteria_are_unique(self):
        assert len(set(wp.CRITERIA)) == len(wp.CRITERIA)

    def test_no_judge_or_threshold_vocabulary_is_defined(self):
        for name in ("JUDGE", "RUBRIC", "THRESHOLD", "LIMITS", "INDETERMINATE_REASONS"):
            assert not hasattr(wp, name), name
