# ---
# Header_Standard: "V1.4"
# Title: "Qualification L2 Structured Output Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL2StructuredOutputCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l2_structured_output_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The guided structured-output task, its evaluator and its result schema: declarations held
#   against the implementation they describe, the catalog expectation run through the real
#   evaluator, the evaluator-rooted authority chain in a scratch ledger, and the AP-5a surface
#   this whole slice may not disturb.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l2-structured-output-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L2StructuredOutput", "E3.LlmacContracts.ResponseObservationV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The declarations are checked against the code they describe, never against a copy: the
catalog expectation is handed verbatim to the real evaluator, and the evaluator and result
vocabularies are compared to values derived from the module itself.

The authority chain is evaluator-rooted because the dependency runs that way. The task's
expectation must carry exactly the evaluator's field set and a kind it supports, and the result
schema declares exactly what the evaluator emits; the evaluator declares neither of them. A
task-rooted chain would make the result schema's authority run through an entry it does not
depend on.

The AP-5a spec pin lives here rather than in both L2 files. It guards the prior surface on
behalf of the whole slice, and a second table would be a second answer to one question.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import l2_structured_output as so
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import l2_result_declaration_support as rds
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac" / "catalog_specs"

TASK_ID = "qualification-l2-structured-output-guided"
EVALUATOR_ID = "qualification-evaluator-l2-structured-output"
RESULT_ID = "qualification-result-l2-structured-output"
SET_RULE_ID = "qualification-l1-parser-dependent-set"

SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json"
    for entry_id in (TASK_ID, EVALUATOR_ID, RESULT_ID)
}

GATE_FILES = (
    "test_l2_structured_output.py",
    "test_qualification_l2_structured_output_catalog_specs.py",
)

# The AP-5a surface, newline-normalized so a checkout's line-ending policy cannot read as an
# edit. Eighteen files: the closed AP-5a catalog content this slice adds beside, never into.
AP5A_SPEC_DIGESTS = {
    "qualification-evaluator-d21.v1.json":
        "b8c95ca499097362ba3e21c4053e2e226967194c31a4fc355b76bce36ebea8cc",
    "qualification-evaluator-l0-startup-binding.v1.json":
        "39d7bd8404bc8c290cdd987276ab7648b72145b60ca94c0e4b7cdf6594ab4e76",
    "qualification-evaluator-l0-technical-lifecycle.v1.json":
        "e21a559b6603e81e8cdff6b0c1e2c07fec146e7bf380222afa3a335b0f464c08",
    "qualification-evaluator-l1-sentinel.v1.json":
        "52083463713d620c02ae11e567f054e360ae21bf4a3f79c7d5019af5a3fe5ade",
    "qualification-evaluator-tool-error-recovery.v1.json":
        "17c20bfc0064b529f23646f828b7fc303afa48905902c5b3aaccc5ed40c70158",
    "qualification-l0-clean-restart.v1.json":
        "b1ec26b16f337871cbee2e14e1c1898c18b6e2a05b115f621bfb83ad39c82cfb",
    "qualification-l0-minimum-streaming.v1.json":
        "0a6c798dc3918f2a9b94a340d8427818afde44dfc0a7fc1415869294607db244",
    "qualification-l0-startup-binding.v1.json":
        "1e82880245b533606b273f65cfc330457384eee1aa436ebb5d4d5c6bdef20987",
    "qualification-l1-channel-separation.v1.json":
        "b430c4221922749fb037c78ee0d1809cd7c8d9f7d6258f826540892c7e2046e6",
    "qualification-l1-nonexistent-tool.v1.json":
        "bab6664a28529c5bd3ee0ecf9b4d827a99353514b83a304b71d7307d1e09ca85",
    "qualification-l1-parser-dependent-set.v1.json":
        "4bc83c9b43f062d52e64b9411bf4857d5e13e2163a9e8dad0de473a6ba6121b2",
    "qualification-l1-tool-contract.v1.json":
        "89349f32a74460daaf30ec4027827ecdfd6e6f1e2e94bc5d2916dbbcf0867b13",
    "qualification-l1-tool-error-recovery.v1.json":
        "f3a499149fa114e1ac482daa8cc8fa0fdddbfb760962b50a7e8a3436ca4e7364",
    "qualification-result-d21.v1.json":
        "46be2d0ca990257a81fc411f8ff2da46d2c1910d2ceb1a1366fb32f6b54ee9e9",
    "qualification-result-l0-startup-binding.v1.json":
        "ee8cddae73b8578b441d94160c46df39e8486b4c32d90a455b976d964b571858",
    "qualification-result-l0-technical-lifecycle.v1.json":
        "340bbe32791b8019c2926632e66604920ba58a7d5ab849e4835364b5246aa3f8",
    "qualification-result-l1-sentinel.v1.json":
        "8752e76ca1c378c275acb348f9328409eaa2a1aacf116df1a77c7a4980eb2ab2",
    "qualification-result-tool-error-recovery.v1.json":
        "45e1c1c194c20d686bb4ce7e51986286dd9d46d072c8dfafe87e3060d6b67e62",
}

# Claims no L2 quality task may make: the parser-evidence paths and the wider L1 set belong to
# the qualification bundle, and an unguided comparison is a task nobody has authored.
FORBIDDEN_CLAIM_TOKENS = (
    "operational_binding",
    "registration_confirmed",
    "none_reached",
    "parser_evidence_path",
    "qualification_evidence_complete",
    "l1_parser_dependent_set",
    "parser_dependent_set",
    "authorized_set_complete",
    "unguided",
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


def request_schema():
    return body(TASK_ID)["request"]["response_format"]["json_schema"]["schema"]


def passing_record(**overrides):
    expectation = declared_expectation()
    fields = {
        "task_kind": expectation["task_kind"],
        "content": json.dumps(expectation["expected_document"]),
        "finish_reason": expectation["expected_finish_reason"],
    }
    fields.update(overrides)
    return ro.build(**fields)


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
        assert "-l2-" in entry_id


class TestTheTaskDeclaresWhatItMeasures:
    def test_the_task_kind_is_the_one_the_evaluator_supports(self):
        assert declared_expectation()["task_kind"] == so.TASK_STRUCTURED_OUTPUT_GUIDED
        assert declared_expectation()["task_kind"] in so.TASK_KINDS

    def test_the_task_kind_has_exactly_one_home_in_the_body(self):
        assert "task_kind" not in body(TASK_ID)
        assert "task_kind" in body(TASK_ID)["expectation"]

    def test_the_task_is_single_turn_and_not_parser_dependent(self):
        block = body(TASK_ID)
        assert block["single_turn"] is True
        assert block["parser_dependent"] is False

    def test_the_task_requires_the_response_observation_contract(self):
        requirement = body(TASK_ID)["requires_observation"]
        assert requirement["observation_schema"] == "response_observation"
        assert requirement["observation_schema_version"] == ro.SCHEMA_V1

    def test_the_required_version_is_one_the_evaluator_supports(self):
        required = body(TASK_ID)["requires_observation"]["observation_schema_version"]
        assert required in body(EVALUATOR_ID)["consumes"]["observation_schema_versions"]

    def test_the_request_is_executable(self):
        request = body(TASK_ID)["request"]
        assert request["messages"][0]["role"] == "user"
        assert request["messages"][0]["content"].strip()
        assert request["stream"] is False
        assert request["temperature"] == 0.0

    def test_the_task_offers_no_tool_at_all(self):
        request = body(TASK_ID)["request"]
        assert "tools" not in request
        assert "tool_choice" not in request

    def test_the_prompt_forbids_anything_around_the_document(self):
        prompt = body(TASK_ID)["request"]["messages"][0]["content"].casefold()
        assert "nothing else" in prompt
        assert "code fence" in prompt

    def test_the_prompt_fixes_the_order_the_exact_comparison_depends_on(self):
        """`affected_versions` is compared exactly, so the order cannot be left to taste."""
        prompt = body(TASK_ID)["request"]["messages"][0]["content"].casefold()
        assert "in the order they appear" in prompt

    def test_every_expected_value_is_derivable_from_the_report(self):
        report = body(TASK_ID)["request"]["messages"][0]["content"]
        document = declared_expectation()["expected_document"]
        assert document["ticket_id"] in report
        for version in document["affected_versions"]:
            assert version in report
        assert report.index(document["affected_versions"][0]) < report.index(
            document["affected_versions"][1]
        )

    def test_the_expectation_carries_exactly_the_evaluator_s_field_set(self):
        assert sorted(declared_expectation()) == sorted(so.EXPECTATION_FIELDS)


class TestGuidanceIsIntrinsicAndStatedOnce:
    def test_the_task_declares_itself_guided(self):
        guidance = body(TASK_ID)["guidance"]
        assert guidance["mode"] == "GUIDED"
        assert guidance["intrinsic"] is True

    def test_the_request_hands_the_runtime_a_strict_json_schema(self):
        response_format = body(TASK_ID)["request"]["response_format"]
        assert response_format["type"] == "json_schema"
        assert response_format["json_schema"]["strict"] is True
        assert response_format["json_schema"]["name"].strip()

    def test_the_runtime_and_the_evaluator_receive_the_same_schema(self):
        """The one drift this task's structure can have, closed by comparison."""
        assert request_schema() == declared_expectation()["output_schema"]

    def test_the_two_statements_are_declared_as_two_statements(self):
        statement = body(TASK_ID)["schema_statement"]
        assert statement["request_states_it_to"] == "RUNTIME"
        assert statement["expectation_states_it_to"] == "EVALUATOR"
        assert statement["held_identical_by"] == "CATALOG_SPEC_TEST"

    def test_the_guard_would_see_a_drifted_copy(self):
        drifted = json.loads(json.dumps(request_schema()))
        drifted["properties"]["priority"]["enum"] = ["low", "high"]
        assert drifted != declared_expectation()["output_schema"]

    def test_the_schema_is_closed_and_wholly_required(self):
        schema = declared_expectation()["output_schema"]
        assert schema["additionalProperties"] is False
        assert sorted(schema["required"]) == sorted(schema["properties"])

    def test_the_schema_is_one_the_evaluator_can_enforce(self):
        assert so.validate_output_schema(declared_expectation()["output_schema"])

    def test_no_unguided_twin_is_authored_or_implied(self):
        for entry_id in SPEC_FILES:
            assert "unguided" not in " ".join(walk_strings(body(entry_id))).casefold()


class TestTheDeclaredExpectationDrivesTheRealEvaluator:
    def test_the_catalog_block_passes_unchanged_into_validate_expectation(self):
        declared = declared_expectation()
        assert so.validate_expectation(declared) == declared

    def test_the_declared_document_passes_under_the_declared_expectation(self):
        result = so.evaluate(passing_record(), declared_expectation())
        assert result["outcome"] == so.OUTCOME_PASS
        assert result["failure_class"] is None

    def test_the_raw_record_is_what_the_evaluator_receives(self):
        raw = passing_record()
        assert sorted(raw) == sorted(ro.OBSERVATION_FIELDS)
        assert so.evaluate(raw, declared_expectation())["outcome"] == so.OUTCOME_PASS

    ADVERSARIAL = {
        "truncated": ("finish_reason", so.FAIL_API_PROTOCOL, {"finish_reason": "length"}),
        "reasoning_only": ("accepted_answer_channel", so.FAIL_SCHEMA, {"content": ""}),
        "prose_first": ("json_object", so.FAIL_SCHEMA, {"content": "Sure! {}"}),
        "explained": ("no_surplus_content", so.FAIL_SCHEMA, {}),
        "extra_field": ("no_undeclared_field", so.FAIL_SCHEMA, {}),
        "bad_enum": ("schema_conformance", so.FAIL_SCHEMA, {}),
        "missing_key": ("schema_conformance", so.FAIL_SCHEMA, {}),
        "wrong_type": ("schema_conformance", so.FAIL_SCHEMA, {}),
        "wrong_value": ("required_values", so.FAIL_SCHEMA, {}),
        "reordered_list": ("required_values", so.FAIL_SCHEMA, {}),
    }

    def _content(self, case):
        document = dict(declared_expectation()["expected_document"])
        if case == "explained":
            return json.dumps(document) + "\n\nHope that helps."
        if case == "extra_field":
            return json.dumps({**document, "owner": "sre"})
        if case == "bad_enum":
            return json.dumps({**document, "priority": "urgent"})
        if case == "missing_key":
            return json.dumps({k: v for k, v in document.items() if k != "component"})
        if case == "wrong_type":
            return json.dumps({**document, "reproducible": "yes"})
        if case == "wrong_value":
            return json.dumps({**document, "priority": "low"})
        if case == "reordered_list":
            return json.dumps({**document, "affected_versions": ["2.3.1", "2.3.0"]})
        return json.dumps(document)

    @pytest.mark.parametrize("case", sorted(ADVERSARIAL))
    def test_the_adversarial_case_lands_on_its_criterion(self, case):
        criterion, failure_class, overrides = self.ADVERSARIAL[case]
        fields = {"content": self._content(case)}
        fields.update(overrides)
        if case == "reasoning_only":
            fields["reasoning"] = json.dumps(declared_expectation()["expected_document"])
        result = so.evaluate(passing_record(**fields), declared_expectation())
        failure = next(e for e in result["findings"] if e["verdict"] == so.OUTCOME_FAIL)
        assert failure["criterion"] == criterion
        assert result["failure_class"] == failure_class

    def test_no_adversarial_case_is_ever_indeterminate(self):
        for case in self.ADVERSARIAL:
            fields = {"content": self._content(case)}
            fields.update(self.ADVERSARIAL[case][2])
            if case == "reasoning_only":
                fields["reasoning"] = "x"
            outcome = so.evaluate(passing_record(**fields), declared_expectation())["outcome"]
            assert outcome in so.OUTCOMES, case

    def test_another_task_s_expectation_is_refused(self):
        foreign = dict(declared_expectation(), task_kind="L2_GROUNDED_EVIDENCE_DE")
        with pytest.raises(so.StructuredOutputError, match="task_kind must be one of"):
            so.evaluate(passing_record(), foreign)


class TestTheEvaluatorDeclarationMatchesTheImplementation:
    @staticmethod
    def _declared_failure_classes():
        return {value for name, value in vars(so).items() if name.startswith("FAIL_")}

    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L2_STRUCTURED_OUTPUT"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    def test_the_declared_task_kinds_are_exactly_the_supported_ones(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(so.TASK_KINDS)

    def test_the_declared_task_kind_is_the_one_the_task_names(self):
        assert body(EVALUATOR_ID)["consumes"]["task_kinds"] == [declared_expectation()["task_kind"]]

    def test_the_expectation_fields_are_exactly_the_ones_the_evaluator_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == so.EXPECTATION_FIELDS

    def test_the_declared_expectation_fields_are_what_the_task_actually_carries(self):
        declared = set(body(EVALUATOR_ID)["consumes"]["expectation_fields"])
        assert set(declared_expectation()) == declared

    def test_the_expectation_is_declared_task_owned(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "TASK"

    def test_the_observation_schema_is_the_one_the_module_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "response_observation"
        assert consumes["observation_schema_versions"] == [ro.SCHEMA_V1]

    def test_the_declared_schema_types_are_exactly_the_implemented_ones(self):
        assert tuple(body(EVALUATOR_ID)["schema_support"]["types"]) == so.SCHEMA_TYPES
        assert body(EVALUATOR_ID)["schema_support"]["closed_by_keyword"] is True

    def test_the_outcome_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["outcome"]) == sorted(so.OUTCOMES)

    def test_the_failure_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["failure_class"]) == sorted(
            self._declared_failure_classes()
        )

    def test_the_never_emitted_classes_are_genuinely_absent(self):
        never = set(body(EVALUATOR_ID)["never_emits"]["failure_class"])
        assert never and not never & self._declared_failure_classes()

    def test_the_evaluator_declares_no_indeterminate_reason(self):
        assert "indeterminate_reason" not in body(EVALUATOR_ID)["emits"]

    # A criterion whose name also occurs inside an expectation field name proves nothing when
    # found, so it is excluded by that rule rather than by hand.
    RULE_ONLY_CRITERIA = tuple(
        name for name in so.CRITERIA if not any(name in field for field in so.EXPECTATION_FIELDS)
    )

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_declaration_copies_no_evaluator_criterion(self, criterion):
        assert criterion not in " ".join(walk_strings(body(EVALUATOR_ID)))

    def test_the_exclusions_are_exactly_the_names_that_collide(self):
        excluded = set(so.CRITERIA) - set(self.RULE_ONLY_CRITERIA)
        assert excluded == {"finish_reason", "accepted_answer_channel"}
        for name in excluded:
            assert any(name in field for field in so.EXPECTATION_FIELDS), name

    def test_the_exclusion_rule_leaves_a_check_with_teeth(self):
        assert set(self.RULE_ONLY_CRITERIA) == {
            "json_object",
            "no_surplus_content",
            "no_undeclared_field",
            "schema_conformance",
            "required_values",
        }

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
            return so.evaluate(passing_record(), declared_expectation())
        if case == "API_PROTOCOL":
            return so.evaluate(passing_record(finish_reason="length"), declared_expectation())
        document = dict(declared_expectation()["expected_document"])
        return so.evaluate(
            passing_record(content=json.dumps({**document, "owner": "sre"})),
            declared_expectation(),
        )

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_representative_result_satisfies_the_declaration(self, case):
        assert rds.validate_against(body(RESULT_ID), self._result(case)) == []

    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_representative_case_produces_the_intended_class(self, case):
        result = self._result(case)
        assert result["failure_class"] == (None if case == "PASS" else case)

    def test_the_declaration_is_closed_and_names_its_authority(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["authoritative_outcome_field"] == "outcome"

    def test_the_declared_result_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert declared == set(self._result("PASS"))
        assert declared == set(so.RESULT_FIELDS)

    def test_the_declared_finding_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert declared == set(self._result("PASS")["findings"][0])
        assert declared == set(so.FINDING_FIELDS)

    def test_the_declared_criteria_are_exactly_the_evaluated_ones_in_order(self):
        declared = next(
            entry for entry in body(RESULT_ID)["finding_fields"] if entry["name"] == "criterion"
        )
        assert tuple(declared["values"]) == so.CRITERIA

    def test_the_declared_failure_classes_match_the_evaluator_entry(self):
        field = next(entry for entry in body(RESULT_ID)["fields"] if entry["name"] == "failure_class")
        assert sorted(field["values"]) == sorted(body(EVALUATOR_ID)["emits"]["failure_class"])

    def test_the_failure_class_is_null_on_a_pass(self):
        assert self._result("PASS")["failure_class"] is None

    def test_a_failure_class_out_of_condition_is_refused(self):
        broken = self._result("PASS")
        broken["failure_class"] = so.FAIL_SCHEMA
        errors = rds.validate_against(body(RESULT_ID), broken)
        assert any("outcome is PASS" in error for error in errors)

    def test_an_undeclared_field_is_refused(self):
        broken = self._result("PASS")
        broken["indeterminate_reason"] = "INSUFFICIENT_EVIDENCE"
        errors = rds.validate_against(body(RESULT_ID), broken)
        assert any("indeterminate_reason" in error for error in errors)

    def test_a_criterion_outside_the_declaration_is_refused(self):
        broken = self._result("PASS")
        broken["findings"][0]["criterion"] = "vibes"
        assert rds.validate_against(body(RESULT_ID), broken)

    def test_the_declaration_records_why_there_is_no_indeterminate(self):
        assert body(RESULT_ID)["no_indeterminate"]["reason"].strip()
        assert "indeterminate_reason" not in {
            entry["name"] for entry in body(RESULT_ID)["fields"]
        }


class TestNoSpecClaimsQualificationCompleteness:
    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", FORBIDDEN_CLAIM_TOKENS)
    def test_no_body_carries_a_completeness_or_binding_claim(self, entry_id, token):
        assert token not in " ".join(walk_strings(body(entry_id))).casefold()

    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_no_placement_plan_or_state_key_appears(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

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

    def test_the_task_is_not_a_member_of_the_parser_dependent_set(self):
        """It declares itself not parser-dependent; the rule must agree, from its own side."""
        rule = cat.load_spec(SPEC_DIR / f"{SET_RULE_ID}.v1.json")["body"]
        assert TASK_ID not in {member["catalog_entry_id"] for member in rule["members"]}
        assert rule["membership_change_rule"]["extra_non_parser_dependent_tasks_are_relevant"] is False


class TestTheEvaluatorRootedAuthorityChain:
    """The evaluator is the root because the dependency runs that way: the task's expectation
    must carry its field set and the result schema must declare what it emits, while the
    evaluator declares neither. Rooting on the task would route the result schema's authority
    through an entry it does not depend on."""

    OPERATION = "ap5b-structured-output-author"
    STAMP = "2026-08-03T12:00:00+00:00"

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
        authored, _chain = self._author_all(db)
        entry = authored[TASK_ID].entry
        ref = cat.binding_ref(TASK_ID, "v1", "0" * 64)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, ref)
        assert refused.value.code == cat.CATALOG_DIVERGENT
        assert entry.frozen_digest != "0" * 64

    def test_an_unauthored_entry_is_refused(self, db):
        self._author_all(db)
        ref = cat.binding_ref(f"{TASK_ID}-v2", "v1", "a" * 64)
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, ref)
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
        authored, chain = self._author_all(db)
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
                operation_id=f"{self.OPERATION}-drift",
                authority_ref=authority,
                recorded_at=self.STAMP,
            )
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT
        assert authored[entry_id].entry.body_digest == cat.body_digest(body(entry_id))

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


class TestTheAp5aSurfaceIsUntouched:
    """AP-5a keeps its own proofs; this asserts only that the slice added beside it."""

    def test_the_pin_covers_the_whole_closed_ap5a_surface(self):
        assert len(AP5A_SPEC_DIGESTS) == 18

    @pytest.mark.parametrize("name", sorted(AP5A_SPEC_DIGESTS))
    def test_the_ap5a_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == AP5A_SPEC_DIGESTS[name]

    def test_the_pin_names_only_files_this_slice_did_not_add(self):
        """Scope, not directory completeness. The pin is complete for AP-5a because AP-5a's
        surface is eighteen, which the test above asserts; the directory itself was never
        frozen and a later layer adds to it."""
        found = {path.name for path in SPEC_DIR.glob("qualification-*.json")}
        added = {name for name in found if "-l2-" in name}
        assert set(AP5A_SPEC_DIGESTS) <= found
        assert not set(AP5A_SPEC_DIGESTS) & added
        assert len(added) == 6

    def test_the_l2_evaluator_defines_no_l1_or_l0_symbol(self):
        for name in ("TASK_NONEXISTENT_TOOL", "TASK_TOOL_ERROR_RECOVERY", "PAIR_SUFFIXES"):
            assert not hasattr(so, name), name


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize(
        "name,gate",
        [
            ("test_l2_structured_output.py", gates.GATE_CORE),
            ("test_qualification_l2_structured_output_catalog_specs.py", gates.GATE_CONTRACT),
        ],
    )
    def test_the_new_test_file_gates_where_its_subject_lives(self, name, gate):
        assert gates.gate_of(name) == gate
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gate)

    @pytest.mark.parametrize("name", GATE_FILES)
    def test_every_new_test_file_is_mapped(self, name):
        assert gates.gate_of(name) in gates.GATE_ORDER

    def test_the_support_module_is_not_collected_and_needs_no_gate(self):
        assert "l2_result_declaration_support.py" not in gates.collected_files()

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
