# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L4 Warm Measurement v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L4WarmMeasurementV1ContractTests"
# FilePath: "tests/e3/test_l4_warm_measurement_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The closed warm-measurement record: warm-up separation and the WARM-only phase, the
#   present-or-explained telemetry rule, finite and ordered numeric rules, the device block's
#   four identities, and the binding grammar held equal to the ledger's.
# Version: "0.1.0"
# DocID: "e3-llmac-l4-warm-measurement-v1-contract-tests-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L4WarmMeasurementV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Shape only, so every test here is about what the record may say -- never about what it means.

Two rules carry most of the weight. Warm-up lives in its own list and the phase admits one
value, so a warm-up cannot reach a measured aggregate by way of a forgotten flag; and telemetry
is present or explained by a visible error, so a forgotten reading and a failed request can
never look the same.
"""

import ast
import math
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import l4_warm_measurement_v1 as wm
from Gepetto.E3.llmac.ledger import catalog as cat

from . import l4_measurement_test_support as sup


def record(**overrides):
    return sup.record(**overrides)


class TestTheRecordIsClosed:
    def test_the_reference_record_validates(self):
        block = record()
        assert wm.validate(block) == block

    def test_an_unknown_field_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="unknown field"):
            wm.validate(record(summary={"ttft_s": 0.2}))

    @pytest.mark.parametrize("name", wm.RECORD_FIELDS)
    def test_a_missing_field_is_refused(self, name):
        block = record()
        del block[name]
        with pytest.raises(wm.L4WarmMeasurementError, match="is missing"):
            wm.validate(block)

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_a_wrong_schema_version_is_refused(self, version):
        block = record()
        block[wm.SCHEMA_FIELD] = version
        with pytest.raises(wm.L4WarmMeasurementError, match=wm.SCHEMA_FIELD):
            wm.validate(block)

    def test_the_builder_stamps_the_current_version(self):
        assert record()[wm.SCHEMA_FIELD] == wm.SCHEMA_V1


class TestWarmUpIsSeparatedByStructure:
    def test_the_phase_admits_only_warm(self):
        assert wm.MEASUREMENT_PHASES == (wm.MEASUREMENT_PHASE_WARM,)

    @pytest.mark.parametrize("phase", ["COLD", "COLD_START", "warm", "", None])
    def test_another_phase_is_refused(self, phase):
        with pytest.raises(wm.L4WarmMeasurementError, match="measurement_phase"):
            wm.validate(record(measurement_phase=phase))

    def test_the_refusal_says_why_a_cold_value_is_not_admitted(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="aggregate together"):
            wm.validate(record(measurement_phase="COLD"))

    def test_a_measurement_without_a_warm_up_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="warmup_trials must carry at least"):
            wm.validate(record(warmup=[]))

    def test_a_measurement_without_a_measured_trial_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="measured_trials must carry at least"):
            wm.validate(record(measured=[]))

    def test_the_two_lists_are_separate_fields_and_never_one(self):
        block = wm.validate(record())
        assert block["warmup_trials"] is not block["measured_trials"]
        assert "trials" not in block

    def test_a_warm_up_trial_is_held_to_the_same_shape(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="warmup_trials\\[0\\]"):
            wm.validate(record(warmup=[sup.trial(0, ttft_s=None)]))

    def test_each_list_indexes_from_zero_on_its_own(self):
        """Continuous numbering across the two would invite reading them as one sequence."""
        block = wm.validate(record(warmup=[sup.trial(0), sup.trial(1)]))
        assert [t["trial_index"] for t in block["warmup_trials"]] == [0, 1]
        assert [t["trial_index"] for t in block["measured_trials"]] == [0, 1, 2]


class TestTrialOrderIsClosed:
    def test_a_trial_out_of_its_own_place_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="trial_index must be 1"):
            wm.validate(record(measured=[sup.trial(0), sup.trial(5)]))

    def test_a_reordered_list_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="trial_index must be 0"):
            wm.validate(record(measured=[sup.trial(1), sup.trial(0)]))

    @pytest.mark.parametrize("name", ["measured_trials", "warmup_trials"])
    def test_a_trial_list_that_is_not_a_list_is_refused(self, name):
        """Built past the authoring helper on purpose: the validator is what must refuse it."""
        with pytest.raises(wm.L4WarmMeasurementError, match="must be a list"):
            wm.validate({**record(), name: {"0": sup.trial(0)}})


class TestTelemetryIsPresentOrExplained:
    @pytest.mark.parametrize("name", wm.MEASURED_FIELDS)
    def test_a_missing_reading_without_a_visible_error_is_refused(self, name):
        with pytest.raises(wm.L4WarmMeasurementError, match="names no visible error"):
            wm.validate(record(measured=[sup.trial(0, **{name: None})]))

    def test_the_refusal_names_every_absent_reading(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="end_to_end_s, ttft_s"):
            wm.validate(record(measured=[sup.trial(0, ttft_s=None, end_to_end_s=None)]))

    def test_a_visibly_failed_trial_carries_no_readings_and_validates(self):
        failed = wm.build_trial(trial_index=0, visible_error="upstream connection reset")
        block = wm.validate(record(measured=[failed]))
        assert block["measured_trials"][0]["visible_error"]

    @pytest.mark.parametrize("name", wm.MEASURED_FIELDS)
    def test_a_visibly_failed_trial_that_still_reports_is_refused(self, name):
        failed = wm.build_trial(trial_index=0, visible_error="boom", **{name: sup.trial(0)[name]})
        with pytest.raises(wm.L4WarmMeasurementError, match="measured nothing"):
            wm.validate(record(measured=[failed]))

    @pytest.mark.parametrize("error", ["", "   ", 7, [], {}])
    def test_a_malformed_visible_error_is_refused(self, error):
        with pytest.raises(wm.L4WarmMeasurementError, match="visible_error"):
            wm.validate(record(measured=[sup.trial(0, visible_error=error)]))

    def test_an_error_is_retained_verbatim_and_not_parsed(self):
        text = "HTTP 503: upstream connection reset by peer"
        failed = wm.build_trial(trial_index=0, visible_error=text)
        assert wm.validate(record(measured=[failed]))["measured_trials"][0]["visible_error"] == text


class TestTheNumericRulesAreClosed:
    @pytest.mark.parametrize("name", wm.DURATION_FIELDS)
    @pytest.mark.parametrize("value", [0, -1.0, float("nan"), float("inf"), "0.2", True, None])
    def test_a_non_finite_or_non_positive_duration_is_refused(self, name, value):
        with pytest.raises(wm.L4WarmMeasurementError):
            wm.validate(record(measured=[sup.trial(0, **{name: value})]))

    @pytest.mark.parametrize("name", wm.COUNT_FIELDS)
    @pytest.mark.parametrize("value", [0, -1, 1.5, True, "12", None])
    def test_a_non_positive_or_non_integer_count_is_refused(self, name, value):
        with pytest.raises(wm.L4WarmMeasurementError):
            wm.validate(record(measured=[sup.trial(0, **{name: value})]))

    def test_a_bool_is_never_a_count(self):
        """`True == 1` in Python; a record that says True tokens is a producer defect."""
        with pytest.raises(wm.L4WarmMeasurementError, match="must be an integer"):
            wm.validate(record(measured=[sup.trial(0, output_tokens=True)]))

    def test_nan_would_survive_a_naive_comparison(self):
        assert not (float("nan") > 0)
        assert not math.isfinite(float("nan"))

    def test_steady_memory_above_peak_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="steady memory above peak"):
            wm.validate(
                record(measured=[sup.trial(0, steady_accelerator_memory_bytes=99_000_000_000)])
            )

    def test_steady_memory_equal_to_peak_is_admitted(self):
        peak = sup.trial(0)["peak_accelerator_memory_bytes"]
        assert wm.validate(
            record(measured=[sup.trial(0, steady_accelerator_memory_bytes=peak)])
        )

    def test_an_end_before_its_first_token_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="ends before its first token"):
            wm.validate(record(measured=[sup.trial(0, ttft_s=3.0, end_to_end_s=2.0)]))

    def test_many_tokens_in_no_decode_window_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="no decode window"):
            wm.validate(record(measured=[sup.trial(0, ttft_s=2.0, end_to_end_s=2.0)]))

    def test_a_single_token_may_arrive_at_the_end(self):
        assert wm.validate(
            record(measured=[sup.trial(0, ttft_s=2.0, end_to_end_s=2.0, output_tokens=1)])
        )

    def test_every_duration_field_ends_in_its_unit(self):
        for name in wm.DURATION_FIELDS:
            assert name.endswith("_s"), name

    def test_every_memory_field_ends_in_its_unit(self):
        for name in wm.COUNT_FIELDS:
            if "memory" in name:
                assert name.endswith("_bytes"), name


class TestTheMeasurementDeviceBlock:
    def test_the_reference_block_validates(self):
        block = sup.device_block()
        assert wm.validate_device(block) == block

    def test_the_four_identities_are_exactly_the_declared_ones(self):
        assert sorted(sup.device_block()) == sorted(wm.DEVICE_FIELDS)

    @pytest.mark.parametrize("name", wm.DEVICE_FIELDS)
    def test_a_missing_identity_is_refused(self, name):
        block = sup.device_block()
        del block[name]
        with pytest.raises(wm.L4WarmMeasurementError, match="is missing"):
            wm.validate_device(block)

    def test_an_extra_identity_is_refused(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="unknown field"):
            wm.validate_device(sup.device_block(gpu_index=0))

    @pytest.mark.parametrize("value", ["", " spark", "a b", 7, None])
    def test_a_malformed_device_id_is_refused(self, value):
        with pytest.raises(wm.L4WarmMeasurementError, match="device_id is malformed"):
            wm.validate_device(sup.device_block(device_id=value))

    @pytest.mark.parametrize(
        "value",
        [
            "test-platform/v1/" + "a" * 64,
            "catalog:test-platform@v1#" + "a" * 64,
            "catalog:test-platform/v1/" + "A" * 64,
            "catalog:test-platform/v1/" + "a" * 63,
            "catalog:../etc/v1/" + "a" * 64,
            None,
        ],
    )
    def test_a_malformed_binding_ref_is_refused(self, value):
        with pytest.raises(wm.L4WarmMeasurementError, match="device_descriptor_binding_ref"):
            wm.validate_device(sup.device_block(device_descriptor_binding_ref=value))

    @pytest.mark.parametrize("name", ["descriptor_digest", "observation_digest"])
    @pytest.mark.parametrize("value", ["", "a" * 63, "A" * 64, "z" * 64, 7, None])
    def test_a_malformed_digest_is_refused(self, name, value):
        with pytest.raises(wm.L4WarmMeasurementError, match=name):
            wm.validate_device(sup.device_block(**{name: value}))

    def test_the_record_refuses_a_broken_device_block(self):
        with pytest.raises(wm.L4WarmMeasurementError, match="measurement_device"):
            wm.validate(record(measurement_device={"device_id": sup.DEVICE_ID}))


class TestTheBindingGrammarAgreesWithTheLedger:
    """Declared independently and proven interoperable, per the independent-declaration rule."""

    SAMPLES = (
        f"catalog:test-platform/v1/{'a' * 64}",
        f"catalog:qualification-l4-warm-prefill/v1/{'0' * 64}",
        f"catalog:a/b/{'f' * 64}",
        "catalog:test-platform/v1/" + "a" * 63,
        "catalog:test-platform/v1/" + "A" * 64,
        "catalog:test-platform@v1#" + "a" * 64,
        "catalog:/v1/" + "a" * 64,
        "catalog:test platform/v1/" + "a" * 64,
    )

    @pytest.mark.parametrize("sample", SAMPLES)
    def test_both_grammars_agree_on_the_sample(self, sample):
        assert bool(wm.BINDING_RE.fullmatch(sample)) is bool(cat.BINDING_RE.fullmatch(sample))

    def test_the_scheme_is_the_ledger_s(self):
        assert wm.BINDING_SCHEME == cat.BINDING_SCHEME

    def test_a_reference_produced_by_the_ledger_parses_here(self):
        ref = cat.binding_ref("test-platform", "v1", "a" * 64)
        assert wm.parse_device_binding_ref(ref) == ("test-platform", "v1", "a" * 64)

    def test_the_parse_is_a_read_and_never_a_lookup(self):
        entry, version, frozen = wm.parse_device_binding_ref(f"catalog:never-authored/v9/{'b' * 64}")
        assert (entry, version, frozen) == ("never-authored", "v9", "b" * 64)

    @pytest.mark.parametrize("value", ["catalog:x/v1/short", 7, None, ""])
    def test_a_malformed_reference_does_not_parse(self, value):
        with pytest.raises(wm.L4WarmMeasurementError):
            wm.parse_device_binding_ref(value)


class TestTheContractResolvesNothing:
    @staticmethod
    def _imports():
        tree = ast.parse(pathlib.Path(wm.__file__).read_text(encoding="utf-8"))
        reached = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                reached.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                reached.add(node.module)
        return reached

    def test_the_contract_reaches_no_ledger_module(self):
        """It checks a reference and never resolves one, so it needs nothing that could."""
        assert not [name for name in self._imports() if "ledger" in name]

    def test_the_contract_imports_only_the_standard_library(self):
        assert self._imports() == {"__future__", "math", "re"}

    def test_the_contract_derives_no_rate(self):
        for name in ("inter_token_latency_s", "decode_tokens_per_s", "end_to_end_tokens_per_s"):
            assert name not in wm.TRIAL_FIELDS
            assert not hasattr(wm, name)
