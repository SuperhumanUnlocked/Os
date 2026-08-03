# ---
# Header_Standard: "V1.4"
# Title: "Qualification L4 Warm Prefill Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL4WarmPrefillCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l4_warm_prefill_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The warm-prefill task, its evaluator and its result schema: declarations held against the
#   implementation, the catalog expectation driving the real instrument at one and at three
#   trials, the evaluator-rooted authority chain in a scratch ledger, and the prior catalog
#   surface this slice may not disturb.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l4-warm-prefill-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L4WarmPrefill", "E3.LlmacContracts.L4WarmMeasurementV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The declarations are checked against the code they describe, never against a copy: the
catalog expectation goes verbatim into the real instrument, and every vocabulary in the
evaluator and result entries is compared to a value derived from the module itself.

The authority chain is evaluator-rooted for the reason the dependency runs that way -- the
task's expectation must carry exactly the evaluator's field set and a kind it supports, and the
result schema declares exactly what the evaluator emits, while the evaluator declares neither.

The pin here covers what AP-5b added; AP-5a's eighteen are pinned by AP-5b's own catalog-spec
file, and a residue check proves the two tables together leave nothing unguarded.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import l4_warm_prefill as wp
from Gepetto.E3.llmac.contracts import l4_warm_measurement_v1 as wm
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import l2_result_declaration_support as rds
from . import l4_measurement_test_support as sup
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac" / "catalog_specs"

TASK_ID = "qualification-l4-warm-prefill"
EVALUATOR_ID = "qualification-evaluator-l4-warm-prefill"
RESULT_ID = "qualification-result-l4-warm-prefill"

SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json"
    for entry_id in (TASK_ID, EVALUATOR_ID, RESULT_ID)
}

GATE_FILES = (
    "test_l4_warm_prefill.py",
    "test_l4_warm_measurement_v1_contract.py",
    "test_qualification_l4_warm_prefill_catalog_specs.py",
)

# The surface added since the last pin -- AP-5b's six -- newline-normalized so a checkout's
# line-ending policy cannot read as an edit. AP-5a's eighteen are pinned by the AP-5b
# catalog-spec file, which runs in the same gate; a second table here would be a second answer
# to one question, and the residue check below proves the two tables together leave nothing out.
PRIOR_SPEC_DIGESTS = {
    "qualification-evaluator-l2-grounded-evidence-de.v1.json":
        "3c72b7cb5b2c6476273e3c4ab17b714951eeccbbdb65657d3979875448e2da1d",
    "qualification-evaluator-l2-structured-output.v1.json":
        "398e1a7c5a6539547cfecaa4707f9a35d4554a2806cfe9ff64b325a4d3906511",
    "qualification-l2-grounded-evidence-de.v1.json":
        "f4ec8c9a4e9fe3f98a1a97949855f27f06f3c76617c63c5ab7c735bd45af1bc3",
    "qualification-l2-structured-output-guided.v1.json":
        "4d19a5a6667e370a4978fdc5a165404cf7c1a36722729ab9316140273a245124",
    "qualification-result-l2-grounded-evidence-de.v1.json":
        "78208327f86433f71d352b292f9b0b496f9b3c4e608cc32bfe04f6eee96ac98a",
    "qualification-result-l2-structured-output.v1.json":
        "f903e964950490a16fc34992929c1e3753dfa74b306f060d22d3940d88e88a95",
}

FORBIDDEN_CLAIM_TOKENS = (
    "operational_binding",
    "registration_confirmed",
    "none_reached",
    "parser_evidence_path",
    "qualification_evidence_complete",
    "l1_parser_dependent_set",
    "parser_dependent_set",
    "authorized_set_complete",
)

# What an L4 body may never carry: a limit is a grade, a device is a run's, a count is a plan's.
FORBIDDEN_MEASUREMENT_KEYS = (
    "device_id",
    "descriptor_digest",
    "observation_digest",
    "expected_ttft_s",
    "expected_end_to_end_s",
    "max_ttft_s",
    "min_tokens_per_s",
    "memory_budget_bytes",
    "threshold",
    "thresholds",
    "baseline",
    "trial_count",
    "measured_trials",
    "warmup_trials",
)

FORBIDDEN_TASK_KEYS = (
    "assessment_contract_version",
    "campaign_id",
    "capability_pack",
    "evaluator_binding_ref",
    "layer",
    "outcome",
    "pack",
    "partition",
    "plan_version",
    "qualification_content",
    "qualification_id",
    "qualification_layer",
    "result",
    "result_schema_binding_ref",
    "run_event_id",
    "run_spec_id",
    "sampling_regime",
    "status",
    "task_binding_ref",
    "visit",
)

RUNTIME_TOKENS = ("vllm", "sglang", "trtllm", "ollama", "tensorrt", "nvidia", "cuda")


def spec(entry_id):
    return cat.load_spec(SPEC_FILES[entry_id])


def body(entry_id):
    return spec(entry_id)["body"]


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk_strings(item)


def walk_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk_keys(item)


def declared_expectation():
    """The catalog's own `expectation` block, verbatim. No adapter, no reshaping."""
    return body(TASK_ID)["expectation"]


def trial(index, **overrides):
    fields = {"output_tokens": declared_expectation()["expected_output_tokens"]}
    fields.update(overrides)
    return sup.trial(index, **fields)


def record(count=3, **overrides):
    return sup.record([trial(index) for index in range(count)], **overrides)


def artifacts():
    return {"descriptor": sup.descriptor(), "observation": sup.observation()}


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


class TestTheSpecsLoad:
    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_loads_through_the_production_reader(self, entry_id):
        assert SPEC_FILES[entry_id].is_file()
        assert isinstance(spec(entry_id), dict)

    @pytest.mark.parametrize(
        "entry_id,kind",
        [
            (TASK_ID, cat.ENTRY_KIND_CATALOG),
            (EVALUATOR_ID, cat.ENTRY_KIND_CATALOG),
            (RESULT_ID, cat.ENTRY_KIND_RESULT_SCHEMA),
        ],
    )
    def test_the_identity_version_and_kind_are_exact(self, entry_id, kind):
        loaded = spec(entry_id)
        assert loaded["catalog_entry_id"] == entry_id
        assert loaded["entry_version"] == "v1"
        assert loaded["entry_kind"] == kind

    @pytest.mark.parametrize(
        "entry_id,role", [(TASK_ID, "TASK"), (EVALUATOR_ID, "EVALUATOR"), (RESULT_ID, "RESULT_SCHEMA")]
    )
    def test_the_body_declares_its_role(self, entry_id, role):
        assert body(entry_id)["role"] == role

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_body_does_not_restate_the_catalog_identity(self, entry_id):
        assert not set(walk_keys(body(entry_id))) & {
            "catalog_entry_id",
            "entry_version",
            "entry_kind",
        }

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_file_holds_only_the_four_authoring_keys(self, entry_id):
        assert sorted(spec(entry_id)) == ["body", "catalog_entry_id", "entry_kind", "entry_version"]

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_entry_id_carries_its_layer(self, entry_id):
        assert "-l4-" in entry_id


class TestTheTaskDeclaresTheMeasuredWorkload:
    def test_the_task_kind_is_the_one_the_evaluator_supports(self):
        assert declared_expectation()["task_kind"] == wp.TASK_WARM_PREFILL
        assert declared_expectation()["task_kind"] in wp.TASK_KINDS

    def test_the_task_kind_has_exactly_one_home_in_the_body(self):
        assert "task_kind" not in body(TASK_ID)
        assert "task_kind" in body(TASK_ID)["expectation"]

    def test_the_task_is_single_turn_and_not_parser_dependent(self):
        block = body(TASK_ID)
        assert block["single_turn"] is True
        assert block["parser_dependent"] is False

    def test_the_task_declares_the_warm_phase(self):
        assert body(TASK_ID)["measurement_phase"] == wm.MEASUREMENT_PHASE_WARM
        assert body(TASK_ID)["measurement_phase"] in wm.MEASUREMENT_PHASES

    def test_the_task_requires_the_warm_measurement_contract(self):
        requirement = body(TASK_ID)["requires_observation"]
        assert requirement["observation_schema"] == "l4_warm_measurement"
        assert requirement["observation_schema_version"] == wm.SCHEMA_V1

    def test_the_required_version_is_one_the_evaluator_supports(self):
        required = body(TASK_ID)["requires_observation"]["observation_schema_version"]
        assert required in body(EVALUATOR_ID)["consumes"]["observation_schema_versions"]

    def test_the_request_is_executable(self):
        request = body(TASK_ID)["request"]
        assert request["messages"][0]["role"] == "user"
        assert request["messages"][0]["content"].strip()
        assert request["temperature"] == 0.0

    def test_the_request_streams_because_ttft_is_a_stream_event(self):
        assert body(TASK_ID)["request"]["stream"] is True
        assert body(TASK_ID)["streaming"]["required"] is True

    def test_the_task_offers_no_tool_at_all(self):
        request = body(TASK_ID)["request"]
        assert "tools" not in request
        assert "tool_choice" not in request

    def test_the_runtime_and_the_evaluator_receive_the_same_token_budget(self):
        """The one drift this task's structure can have, closed by comparison."""
        assert body(TASK_ID)["request"]["max_tokens"] == (
            declared_expectation()["expected_output_tokens"]
        )

    def test_the_two_statements_are_declared_as_two_statements(self):
        statement = body(TASK_ID)["token_budget_statement"]
        assert statement["request_states_it_to"] == "RUNTIME"
        assert statement["expectation_states_it_to"] == "EVALUATOR"
        assert statement["held_identical_by"] == "CATALOG_SPEC_TEST"

    def test_the_declared_finish_is_the_cap_and_not_a_model_decision(self):
        """The workload ends when the budget does, so `length` is what completion looks like."""
        assert declared_expectation()["expected_finish_reason"] == "length"

    def test_the_prompt_asks_for_output_that_runs_into_the_cap(self):
        prompt = body(TASK_ID)["request"]["messages"][0]["content"].casefold()
        assert "do not stop early" in prompt
        assert "cut off" in prompt

    def test_the_prompt_is_long_enough_to_prefill(self):
        assert len(body(TASK_ID)["request"]["messages"][0]["content"].split()) > 80

    def test_the_expectation_carries_exactly_the_evaluator_s_field_set(self):
        assert sorted(declared_expectation()) == sorted(wp.EXPECTATION_FIELDS)


class TestTheTaskNamesNoDeviceCountOrLimit:
    @pytest.mark.parametrize("key", FORBIDDEN_MEASUREMENT_KEYS)
    def test_no_device_trial_count_or_performance_limit_key_appears(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_no_placement_plan_or_state_key_appears(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

    def test_the_device_is_declared_a_run_property(self):
        binding = body(TASK_ID)["measurement_device_binding"]
        assert binding["declared_here"] is False
        assert binding["owner"] == "RUN"

    def test_the_declared_device_bindings_are_the_ones_the_record_carries(self):
        assert tuple(body(TASK_ID)["measurement_device_binding"]["binds"]) == wm.DEVICE_FIELDS

    def test_the_trial_count_is_declared_a_plan_property(self):
        cardinality = body(TASK_ID)["trial_cardinality"]
        assert cardinality["declared_here"] is False
        assert cardinality["owner"] == "PLAN_AND_RUN_SPEC"

    def test_the_task_declares_that_it_sets_no_performance_limit(self):
        assert body(TASK_ID)["no_performance_limit"]["reason"].strip()

    def test_the_warm_up_is_declared_excluded_and_retained(self):
        warmup = body(TASK_ID)["warmup"]
        assert warmup["excluded_from_measurement"] is True
        assert warmup["carried_as_evidence"] is True

    def test_the_reusable_note_names_what_the_task_withholds(self):
        withheld = body(TASK_ID)["reusable"]["does_not_declare"].casefold()
        for token in ("device", "trial count", "memory"):
            assert token in withheld, token


class TestTheDeclaredExpectationDrivesTheRealInstrument:
    def test_the_catalog_block_passes_unchanged_into_validate_expectation(self):
        declared = declared_expectation()
        assert wp.validate_expectation(declared) == declared

    def test_a_conforming_warm_measurement_passes_under_the_declared_expectation(self):
        result = wp.evaluate(record(), declared_expectation())
        assert result["outcome"] == wp.OUTCOME_PASS
        assert result["failure_class"] is None

    @pytest.mark.parametrize("count", [1, 3, 5])
    def test_the_declared_expectation_holds_at_any_trial_count(self, count):
        assert wp.evaluate(record(count), declared_expectation())["outcome"] == wp.OUTCOME_PASS

    def test_the_visit_a_three_trial_case_attributes_end_to_end(self):
        full = wp.attribute(record(3), declared_expectation(), **artifacts())
        assert full["result"]["outcome"] == wp.OUTCOME_PASS
        assert full["measurement"]["measured_trial_count"] == 3
        assert full["measurement"]["warmup_trial_count"] == 1
        assert len(full["measurement"]["measured_trials"]) == 3

    def test_a_visibly_failed_trial_fails_the_exchange(self):
        measured = [trial(0), wm.build_trial(trial_index=1, visible_error="upstream reset")]
        result = wp.evaluate(sup.record(measured), declared_expectation())
        failure = next(e for e in result["findings"] if e["verdict"] == wp.OUTCOME_FAIL)
        assert failure["criterion"] == "no_visible_error"
        assert result["failure_class"] == wp.FAIL_API_PROTOCOL

    def test_stopping_before_the_cap_is_the_wrong_workload(self):
        measured = [trial(0, finish_reason="stop", output_tokens=12)]
        result = wp.evaluate(sup.record(measured), declared_expectation())
        failure = next(e for e in result["findings"] if e["verdict"] == wp.OUTCOME_FAIL)
        assert failure["criterion"] == "finish_reason"
        assert result["failure_class"] == wp.FAIL_SCHEMA

    def test_a_device_mismatch_refuses_and_never_scores(self):
        broken = record(measurement_device=sup.device_block(observation_digest="c" * 64))
        with pytest.raises(wp.WarmPrefillError, match="observation digest"):
            wp.attribute(broken, declared_expectation(), **artifacts())

    def test_two_workloads_refuse_and_never_score(self):
        measured = [trial(0), trial(1, input_tokens=999)]
        with pytest.raises(wp.WarmPrefillError, match="one workload"):
            wp.evaluate(sup.record(measured), declared_expectation())

    def test_absent_telemetry_refuses_and_never_scores(self):
        measured = [trial(0, ttft_s=None)]
        with pytest.raises(wp.WarmPrefillError, match="names no visible error"):
            wp.evaluate(sup.record(measured), declared_expectation())

    def test_no_adversarial_case_is_ever_indeterminate(self):
        for measured in (
            [wm.build_trial(trial_index=0, visible_error="boom")],
            [trial(0, finish_reason="stop", output_tokens=12)],
            [trial(0)],
        ):
            outcome = wp.evaluate(sup.record(measured), declared_expectation())["outcome"]
            assert outcome in wp.OUTCOMES

    def test_another_task_s_expectation_is_refused(self):
        foreign = dict(declared_expectation(), task_kind="L2_STRUCTURED_OUTPUT_GUIDED")
        with pytest.raises(wp.WarmPrefillError, match="task_kind must be one of"):
            wp.evaluate(record(), foreign)


class TestTheEvaluatorDeclarationMatchesTheImplementation:
    @staticmethod
    def _declared_failure_classes():
        return {value for name, value in vars(wp).items() if name.startswith("FAIL_")}

    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L4_WARM_PREFILL"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    def test_the_declared_task_kinds_are_exactly_the_supported_ones(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(wp.TASK_KINDS)

    def test_the_expectation_fields_are_exactly_the_ones_the_evaluator_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == wp.EXPECTATION_FIELDS

    def test_the_declared_expectation_fields_are_what_the_task_actually_carries(self):
        assert set(declared_expectation()) == set(
            body(EVALUATOR_ID)["consumes"]["expectation_fields"]
        )

    def test_the_expectation_is_declared_task_owned(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "TASK"

    def test_the_observation_schema_is_the_one_the_contract_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "l4_warm_measurement"
        assert consumes["observation_schema_versions"] == [wm.SCHEMA_V1]

    def test_the_declared_readings_are_exactly_the_ones_a_trial_carries(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["measured_readings"]) == wm.MEASURED_FIELDS

    def test_the_declared_device_bindings_are_exactly_the_record_s(self):
        assert tuple(body(EVALUATOR_ID)["device_agreement"]["binds"]) == wm.DEVICE_FIELDS

    def test_a_device_disagreement_is_declared_a_refusal(self):
        agreement = body(EVALUATOR_ID)["device_agreement"]
        assert agreement["disagreement_is"] == "REFUSAL"
        assert agreement["frozen_digest_checked_by"] == "CATALOG"

    def test_the_chain_is_declared_to_be_the_descriptor_gate_s_answer(self):
        """Declared because it is implemented: `require_device_agreement` calls the gate."""
        assert body(EVALUATOR_ID)["device_agreement"]["chain_proved_by"] == "DESCRIPTOR_GATE_CHECK"

    def test_both_device_refusal_kinds_are_declared(self):
        declared = set(body(EVALUATOR_ID)["refuses_rather_than_scores"])
        assert {"DEVICE_IDENTITY_DISAGREEMENT", "DESCRIPTOR_GATE_REFUSAL"} <= declared

    def test_the_warm_up_is_declared_outside_every_aggregate(self):
        handling = body(EVALUATOR_ID)["warmup_handling"]
        assert handling["enters_aggregates"] is False
        assert handling["separation"] == "OWN_LIST_IN_THE_RECORD"

    def test_the_declared_derivations_are_exactly_the_implemented_ones(self):
        derivation = body(EVALUATOR_ID)["derivation"]
        assert tuple(derivation["derived"]) == wp.DERIVED_TRIAL_FIELDS
        assert tuple(derivation["statistics"]) == wp.DISTRIBUTION_STATISTICS
        assert derivation["mean_reported"] is False
        assert derivation["raw_trials_preserved"] is True

    def test_the_outcome_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["outcome"]) == sorted(wp.OUTCOMES)

    def test_the_failure_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["failure_class"]) == sorted(
            self._declared_failure_classes()
        )

    def test_the_never_emitted_classes_are_genuinely_absent(self):
        never = set(body(EVALUATOR_ID)["never_emits"]["failure_class"])
        assert never and not never & self._declared_failure_classes()

    def test_the_evaluator_declares_why_it_has_no_performance_criterion(self):
        assert body(EVALUATOR_ID)["no_performance_criterion"]["reason"].strip()

    def test_the_evaluator_declares_no_indeterminate_reason(self):
        assert "indeterminate_reason" not in body(EVALUATOR_ID)["emits"]

    def test_the_contract_version_binding_is_left_to_its_owner(self):
        binding = body(EVALUATOR_ID)["assessment_contract_binding"]
        assert binding["declared_here"] is False
        assert binding["owner"] == "QUALIFICATION_PLAN"

    RULE_ONLY_CRITERIA = tuple(
        name for name in wp.CRITERIA if not any(name in field for field in wp.EXPECTATION_FIELDS)
    )

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_declaration_copies_no_evaluator_criterion(self, criterion):
        assert criterion not in " ".join(walk_strings(body(EVALUATOR_ID)))

    def test_the_exclusions_are_exactly_the_names_that_collide(self):
        excluded = set(wp.CRITERIA) - set(self.RULE_ONLY_CRITERIA)
        assert excluded == {"finish_reason"}
        for name in excluded:
            assert any(name in field for field in wp.EXPECTATION_FIELDS), name

    def test_the_exclusion_rule_leaves_a_check_with_teeth(self):
        assert set(self.RULE_ONLY_CRITERIA) == {"no_visible_error"}

    def test_the_declaration_carries_no_rule_structure(self):
        assert not set(walk_keys(body(EVALUATOR_ID))) & {
            "criteria",
            "rules",
            "findings",
            "logic",
            "scoring",
        }


class TestRealResultsSatisfyTheResultDeclaration:
    CASES = ("API_PROTOCOL", "PASS", "SCHEMA")

    def _result(self, case):
        if case == "PASS":
            return wp.evaluate(record(), declared_expectation())
        if case == "API_PROTOCOL":
            measured = [wm.build_trial(trial_index=0, visible_error="upstream reset")]
        else:
            measured = [trial(0, finish_reason="stop", output_tokens=12)]
        return wp.evaluate(sup.record(measured), declared_expectation())

    @pytest.mark.parametrize("case", CASES)
    def test_the_representative_result_satisfies_the_declaration(self, case):
        assert rds.validate_against(body(RESULT_ID), self._result(case)) == []

    @pytest.mark.parametrize("case", CASES)
    def test_the_representative_case_produces_the_intended_class(self, case):
        assert self._result(case)["failure_class"] == (None if case == "PASS" else case)

    def test_every_declared_failure_class_has_a_representative_case(self):
        field = next(entry for entry in body(RESULT_ID)["fields"] if entry["name"] == "failure_class")
        assert set(field["values"]) == set(self.CASES) - {"PASS"}

    def test_the_declaration_is_closed_and_names_its_authority(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["authoritative_outcome_field"] == "outcome"

    def test_the_declared_result_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert declared == set(self._result("PASS"))
        assert declared == set(wp.RESULT_FIELDS)

    def test_the_declared_finding_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert declared == set(self._result("PASS")["findings"][0])
        assert declared == set(wp.FINDING_FIELDS)

    def test_the_declared_criteria_are_exactly_the_evaluated_ones_in_order(self):
        declared = next(
            entry for entry in body(RESULT_ID)["finding_fields"] if entry["name"] == "criterion"
        )
        assert tuple(declared["values"]) == wp.CRITERIA

    def test_the_declared_failure_classes_match_the_evaluator_entry(self):
        field = next(entry for entry in body(RESULT_ID)["fields"] if entry["name"] == "failure_class")
        assert sorted(field["values"]) == sorted(body(EVALUATOR_ID)["emits"]["failure_class"])

    def test_the_result_carries_no_measurement_and_says_where_it_is_derived(self):
        """The numbers are a derivation over immutable evidence, not a second copy of it."""
        assert "measurement" not in {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert body(RESULT_ID)["measurement_not_carried_here"]["derived_by"] == "summarize"
        assert hasattr(wp, "summarize")

    def test_a_failure_class_out_of_condition_is_refused(self):
        broken = self._result("PASS")
        broken["failure_class"] = wp.FAIL_SCHEMA
        errors = rds.validate_against(body(RESULT_ID), broken)
        assert any("outcome is PASS" in error for error in errors)

    def test_an_undeclared_field_is_refused(self):
        broken = self._result("PASS")
        broken["ttft_s"] = 0.2
        assert any("ttft_s" in error for error in rds.validate_against(body(RESULT_ID), broken))

    def test_the_declaration_records_why_there_is_no_indeterminate(self):
        assert body(RESULT_ID)["no_indeterminate"]["reason"].strip()
        assert "indeterminate_reason" not in {
            entry["name"] for entry in body(RESULT_ID)["fields"]
        }


class TestNoSpecClaimsQualificationCompletenessOrNamesARuntime:
    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", FORBIDDEN_CLAIM_TOKENS)
    def test_no_body_carries_a_completeness_or_binding_claim(self, entry_id, token):
        assert token not in " ".join(walk_strings(body(entry_id))).casefold()

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_no_spec_names_a_runtime_model_or_device(self, entry_id, token):
        assert token not in " ".join(walk_strings(body(entry_id))).casefold()

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_carries_a_binding_ref_of_its_own(self, entry_id):
        for value in walk_strings(body(entry_id)):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value

    def test_the_guard_would_see_a_smuggled_claim(self):
        joined = " ".join(walk_strings({"n": "closes the l1_parser_dependent_set"})).casefold()
        assert any(token in joined for token in FORBIDDEN_CLAIM_TOKENS)


class TestTheEvaluatorRootedAuthorityChain:
    """The evaluator is the root because the dependency runs that way: the task's expectation
    must carry its field set and a kind it supports, and the result schema declares exactly
    what it emits, while the evaluator declares neither."""

    OPERATION = "ap5c-warm-prefill-author"
    STAMP = "2026-08-03T14:00:00+00:00"

    def _author_all(self, db):
        evaluator = cat.author_entry(
            db,
            catalog_entry_id=EVALUATOR_ID,
            entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG,
            body=body(EVALUATOR_ID),
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id=f"{self.OPERATION}-evaluator",
            recorded_at=self.STAMP,
        )
        chain = f"{ev.SCHEME_CATALOG}:{EVALUATOR_ID}@v1#{evaluator.entry.frozen_digest}"
        authored = {EVALUATOR_ID: evaluator}
        for entry_id, kind in (
            (TASK_ID, cat.ENTRY_KIND_CATALOG),
            (RESULT_ID, cat.ENTRY_KIND_RESULT_SCHEMA),
        ):
            authored[entry_id] = cat.author_entry(
                db,
                catalog_entry_id=entry_id,
                entry_version="v1",
                entry_kind=kind,
                body=body(entry_id),
                authority_ref=chain,
                operation_id=f"{self.OPERATION}-{entry_id}",
                recorded_at=self.STAMP,
            )
        return authored, chain

    def test_all_three_author(self, db):
        authored, _chain = self._author_all(db)
        assert all(result.authored for result in authored.values())
        assert len(authored) == len(SPEC_FILES)

    def test_the_evaluator_is_the_sentinel_rooted_entry(self, db):
        authored, _chain = self._author_all(db)
        assert authored[EVALUATOR_ID].entry.authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM

    @pytest.mark.parametrize("entry_id", [TASK_ID, RESULT_ID])
    def test_the_dependent_entry_is_authorized_through_the_evaluator(self, db, entry_id):
        authored, chain = self._author_all(db)
        entry = authored[entry_id].entry
        assert entry.authority_scheme == ev.SCHEME_CATALOG
        assert entry.authority_ref == chain
        assert authored[EVALUATOR_ID].entry.frozen_digest in entry.authority_ref

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_frozen_digest_is_the_authorizing_event_digest(self, db, entry_id):
        authored, _chain = self._author_all(db)
        with cx.read_session(db) as conn:
            row = conn.execute(
                "SELECT event_class FROM events WHERE event_digest = ?",
                (authored[entry_id].entry.frozen_digest,),
            ).fetchone()
        assert row is not None
        assert row["event_class"] == ev.CLASS_SPECIFICATION_AUTHORIZED

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_body_digest_is_the_digest_of_the_authored_file(self, db, entry_id):
        authored, _chain = self._author_all(db)
        assert authored[entry_id].entry.body_digest == cat.body_digest(body(entry_id))

    @pytest.mark.parametrize("entry_id", [TASK_ID, RESULT_ID])
    def test_a_chained_entry_resolves_under_the_strict_default(self, db, entry_id):
        authored, _chain = self._author_all(db)
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(conn, authored[entry_id].entry.binding_ref)
            assert cat.read_body(conn, entry) == body(entry_id)

    def test_the_root_resolves_only_with_the_sentinel_opt_in(self, db):
        authored, _chain = self._author_all(db)
        ref = authored[EVALUATOR_ID].entry.binding_ref
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, ref)
            assert refused.value.code == cat.CATALOG_UNAUTHORIZED
            entry = cat.resolve_binding(
                conn, ref, admissible_schemes=cat.SENTINEL_ADMISSIBLE_SCHEMES
            )
            assert cat.read_body(conn, entry) == body(EVALUATOR_ID)

    def test_a_divergent_digest_is_refused(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, cat.binding_ref(TASK_ID, "v1", "0" * 64))
        assert refused.value.code == cat.CATALOG_DIVERGENT

    def test_an_unauthored_entry_is_refused(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, cat.binding_ref(f"{TASK_ID}-cold", "v1", "a" * 64))
        assert refused.value.code == cat.CATALOG_MISSING

    def test_no_grouping_entry_was_invented_to_hold_the_root(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            authored_ids = {entry.catalog_entry_id for entry in cat.list_entries(conn)}
        assert authored_ids == set(SPEC_FILES)

    def test_re_authoring_identical_content_is_a_reported_no_op(self, db):
        first, _chain = self._author_all(db)
        again, _chain = self._author_all(db)
        for entry_id in SPEC_FILES:
            assert again[entry_id].authored is False
            assert again[entry_id].entry.frozen_digest == first[entry_id].entry.frozen_digest

    def test_the_no_op_appends_no_second_event(self, db):
        self._author_all(db)
        self._author_all(db)
        with cx.read_session(db) as conn:
            assert len(cat.list_entries(conn)) == len(SPEC_FILES)

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_changed_content_under_the_same_version_is_refused(self, db, entry_id):
        _authored, chain = self._author_all(db)
        drifted = json.loads(json.dumps(body(entry_id)))
        drifted["drifted"] = True
        authority = ev.AUTHORITY_OPERATOR_INTERIM if entry_id == EVALUATOR_ID else chain
        with pytest.raises(cat.CatalogError) as refused:
            cat.author_entry(
                db,
                catalog_entry_id=entry_id,
                entry_version="v1",
                entry_kind=spec(entry_id)["entry_kind"],
                body=drifted,
                authority_ref=authority,
                operation_id=f"{self.OPERATION}-drift",
                recorded_at=self.STAMP,
            )
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_no_run_result_or_manifest_event_is_written(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            classes = {row["event_class"] for row in conn.execute("SELECT event_class FROM events")}
        assert classes == {ev.CLASS_SPECIFICATION_AUTHORIZED}


class TestEveryAuthoringSpecIsUniquelyIdentified:
    @staticmethod
    def _specs():
        return {path: cat.load_spec(path) for path in sorted(SPEC_DIR.glob("*.json"))}

    def test_no_two_specs_claim_the_same_identity_and_version(self):
        seen = {}
        for path, loaded in self._specs().items():
            key = (loaded["catalog_entry_id"], loaded["entry_version"])
            assert key not in seen, f"{path.name} collides with {seen.get(key)} on {key}"
            seen[key] = path.name

    def test_every_spec_declares_a_kind_the_catalog_admits(self):
        for path, loaded in self._specs().items():
            assert loaded["entry_kind"] in cat.ENTRY_KINDS, path.name

    def test_this_slices_entries_are_among_them(self):
        identities = {
            (loaded["catalog_entry_id"], loaded["entry_version"])
            for loaded in self._specs().values()
        }
        assert {(entry_id, "v1") for entry_id in SPEC_FILES} <= identities


class TestThePriorCatalogSurfaceIsUntouched:
    """AP-5a and AP-5b keep their own proofs; this asserts only that the slice added beside."""

    def test_the_pin_covers_the_ap5b_surface(self):
        assert len(PRIOR_SPEC_DIGESTS) == 6
        assert all("-l2-" in name for name in PRIOR_SPEC_DIGESTS)

    @pytest.mark.parametrize("name", sorted(PRIOR_SPEC_DIGESTS))
    def test_the_prior_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == PRIOR_SPEC_DIGESTS[name]

    def test_this_slice_added_exactly_three_specs(self):
        found = {path.name for path in SPEC_DIR.glob("qualification-*.json")}
        added = {name for name in found if "-l4-" in name}
        assert len(added) == 3
        assert set(PRIOR_SPEC_DIGESTS) < found

    def test_the_two_pins_are_disjoint_and_both_still_exist(self):
        """Scope, not directory completeness -- the trap AP-5b's pin fell into and this slice
        found. AP-5a's eighteen are the AP-5b file's to guard; these six are this file's."""
        found = {path.name for path in SPEC_DIR.glob("qualification-*.json")}
        assert set(PRIOR_SPEC_DIGESTS) <= found
        assert not set(PRIOR_SPEC_DIGESTS) & {name for name in found if "-l4-" in name}

    def test_the_l4_instrument_defines_no_l1_or_l2_symbol(self):
        for name in ("TASK_NONEXISTENT_TOOL", "TASK_STRUCTURED_OUTPUT_GUIDED", "PAIR_SUFFIXES"):
            assert not hasattr(wp, name), name


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize(
        "name,gate",
        [
            ("test_l4_warm_prefill.py", gates.GATE_CORE),
            ("test_l4_warm_measurement_v1_contract.py", gates.GATE_CONTRACT),
            ("test_qualification_l4_warm_prefill_catalog_specs.py", gates.GATE_CONTRACT),
        ],
    )
    def test_the_new_test_file_gates_where_its_subject_lives(self, name, gate):
        assert gates.gate_of(name) == gate
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gate)

    @pytest.mark.parametrize("name", GATE_FILES)
    def test_every_new_test_file_is_mapped(self, name):
        assert gates.gate_of(name) in gates.GATE_ORDER

    def test_the_support_module_is_not_collected_and_needs_no_gate(self):
        assert "l4_measurement_test_support.py" not in gates.collected_files()

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
