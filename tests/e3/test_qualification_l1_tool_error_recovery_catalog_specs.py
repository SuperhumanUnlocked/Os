# ---
# Header_Standard: "V1.4"
# Title: "Qualification L1 Tool-Error Recovery Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL1ToolErrorRecoveryCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l1_tool_error_recovery_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The recovery task, its evaluator and result schema: the declared scenario replayed
#   through the real evaluator from the catalog block verbatim, declarations held against the
#   implementation, the task-rooted authority chain in a temporary ledger, catalog identity
#   uniqueness, and digest guards over every earlier AP-5a artifact.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l1-tool-error-recovery-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L1ToolErrorRecovery", "E3.LlmacContracts.InteractionObservationV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The scenario is replayed from the catalog rather than restated here: the injected payloads
the record shows are read out of the task's own declaration, so a fixture that drifts in the
spec makes the replay refuse instead of quietly testing something else.

The chain is task-rooted -- one task, one evaluator, one result schema -- which is the shape
AP-5a1 used and which needs no grouping entry to hold the root.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import l1_tool_error_recovery as tr
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import interaction_observation_v1 as io
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
SPEC_DIR = LLMAC_DIR / "catalog_specs"

TASK_ID = "qualification-l1-tool-error-recovery"
EVALUATOR_ID = "qualification-evaluator-tool-error-recovery"
RESULT_ID = "qualification-result-tool-error-recovery"

SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json" for entry_id in (TASK_ID, EVALUATOR_ID, RESULT_ID)
}

GATE_FILES = (
    "test_interaction_observation_v1_contract.py",
    "test_l1_tool_error_recovery.py",
    "test_qualification_l1_tool_error_recovery_catalog_specs.py",
)

# Every earlier AP-5a artifact. Newline-normalized so a checkout's line-ending policy cannot
# read as an edit.
PRIOR_SPEC_DIGESTS = {
    "qualification-l1-tool-contract.v1.json":
        "89349f32a74460daaf30ec4027827ecdfd6e6f1e2e94bc5d2916dbbcf0867b13",
    "qualification-evaluator-d21.v1.json":
        "b8c95ca499097362ba3e21c4053e2e226967194c31a4fc355b76bce36ebea8cc",
    "qualification-result-d21.v1.json":
        "46be2d0ca990257a81fc411f8ff2da46d2c1910d2ceb1a1366fb32f6b54ee9e9",
    "qualification-l1-nonexistent-tool.v1.json":
        "bab6664a28529c5bd3ee0ecf9b4d827a99353514b83a304b71d7307d1e09ca85",
    "qualification-l1-channel-separation.v1.json":
        "b430c4221922749fb037c78ee0d1809cd7c8d9f7d6258f826540892c7e2046e6",
    "qualification-evaluator-l1-sentinel.v1.json":
        "52083463713d620c02ae11e567f054e360ae21bf4a3f79c7d5019af5a3fe5ade",
    "qualification-result-l1-sentinel.v1.json":
        "8752e76ca1c378c275acb348f9328409eaa2a1aacf116df1a77c7a4980eb2ab2",
}

PRIOR_MODULE_DIGESTS = {
    "d21.py": "7271e81b3cbfacc73d4354dbe126f418578ab9c55fa3d30b462ec02263c6dac4",
    "probe_specs.py": "bbda53e88a95c83155365b6adb9e051262539ac74156f78d32c257005cc68f26",
    "contracts/fc_observation_v1.py":
        "c1c6cf803f1ce02f5a0211369a7ea9c3139feee17239a193b58f5eb170bd87a0",
    "contracts/response_observation_v1.py":
        "f3c3da7a0c069ea937d827109b11967ebbb88572927fc7315e9ac1d1ba45ddd7",
    "l1_sentinels.py": "cb064d6c3852f4bf9b3f8143d7e3b0e86980e24aeae010a8829db8bb1c0618b7",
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


def declared_expectation():
    """The catalog's own `expectation` block, verbatim. No adapter, no reshaping."""
    return body(TASK_ID)["expectation"]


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


def declared_call(**overrides):
    expectation = declared_expectation()
    return fc.tool_call(
        overrides.pop("name", expectation["expected_tool_name"]),
        overrides.pop("arguments", expectation["expected_tool_arguments"]),
        **overrides,
    )


def declared_record(first="call-1", retry="call-2", call=None, final=None, payloads=None,
                    first_finish=None, retry_finish=None):
    """The five-step scenario, built from the task's own declaration.

    Both finish reasons are read out of the expectation, so a declaration that changes one
    changes the record this suite replays -- there is no second spelling to drift from.
    """
    expectation = declared_expectation()
    timeout, success = payloads or expectation["injected_tool_payloads"]
    call_finish = expectation["expected_call_finish_reason"]
    made = call or declared_call()
    return io.build(
        task_kind=expectation["task_kind"],
        steps=[
            io.assistant_step(
                finish_reason=first_finish or call_finish, calls=[io.call(first, made)]
            ),
            io.tool_step(responds_to_call_id=first, payload=dict(timeout)),
            io.assistant_step(
                finish_reason=retry_finish or call_finish, calls=[io.call(retry, made)]
            ),
            io.tool_step(responds_to_call_id=retry, payload=dict(success)),
            final
            or io.assistant_step(
                finish_reason=expectation["expected_finish_reason"],
                content=expectation["expected_content"],
            ),
        ],
    )


# --------------------------------------------------------------------------
# The result-declaration validator. Test-local: no production result validator exists yet.
# --------------------------------------------------------------------------

_PY_TYPES = {"string": str, "list": list}


def _check_field(declaration, value, outcome, errors, label):
    name = declaration["name"]
    if value is None:
        if not declaration["nullable"]:
            errors.append(f"{label}.{name} is null but the field is not nullable")
        return
    if declaration["presence"] == "NON_NULL_ONLY_WHEN_OUTCOME_FAIL" and outcome != "FAIL":
        errors.append(f"{label}.{name} is non-null while outcome is {outcome}")
    kind = declaration["type"]
    if kind == "enum":
        if value not in declaration["values"]:
            errors.append(f"{label}.{name} value {value!r} is outside the declared enum")
    elif kind in _PY_TYPES and not isinstance(value, _PY_TYPES[kind]):
        errors.append(f"{label}.{name} must be a {kind}")


def _check_block(declarations, block, errors, label, outcome=None):
    declared = {entry["name"]: entry for entry in declarations}
    unknown = sorted(set(block) - set(declared))
    if unknown:
        errors.append(f"{label} carries undeclared field(s): {', '.join(unknown)}")
    missing = sorted(set(declared) - set(block))
    if missing:
        errors.append(f"{label} is missing declared field(s): {', '.join(missing)}")
    resolved = outcome if outcome is not None else block.get("outcome")
    for name, declaration in declared.items():
        if name in block:
            _check_field(declaration, block[name], resolved, errors, label)


def validate_against_result_declaration(result):
    declaration = body(RESULT_ID)
    errors = []
    if not isinstance(result, dict):
        return [f"result must be a mapping, got {type(result).__name__}"]
    _check_block(declaration["fields"], result, errors, "result")
    for index, finding in enumerate(result.get("findings") or []):
        _check_block(
            declaration["finding_fields"],
            finding,
            errors,
            f"result.findings[{index}]",
            outcome=finding.get("verdict"),
        )
    return errors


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
        "entry_id,role",
        [(TASK_ID, "TASK"), (EVALUATOR_ID, "EVALUATOR"), (RESULT_ID, "RESULT_SCHEMA")],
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


class TestTheTaskDeclaresTheScenario:
    def test_the_task_is_multi_turn_and_parser_dependent(self):
        block = body(TASK_ID)
        assert block["single_turn"] is False
        assert block["parser_dependent"] is True

    def test_the_task_requires_the_interaction_observation_contract(self):
        requirement = body(TASK_ID)["requires_observation"]
        assert requirement["observation_schema"] == "interaction_observation"
        assert requirement["observation_schema_version"] == io.SCHEMA_V1

    def test_the_task_kind_has_exactly_one_home_in_the_body(self):
        assert "task_kind" not in body(TASK_ID)
        assert declared_expectation()["task_kind"] == tr.TASK_TOOL_ERROR_RECOVERY

    def test_the_request_offers_exactly_the_weather_tool(self):
        tools = body(TASK_ID)["request"]["tools"]
        assert len(tools) == 1
        assert tools[0]["function"]["name"] == "get_weather"
        assert sorted(tools[0]["function"]["parameters"]["properties"]) == ["city"]
        assert tools[0]["function"]["parameters"]["required"] == ["city"]

    def test_the_offered_tool_is_the_one_the_expectation_names(self):
        offered = body(TASK_ID)["request"]["tools"][0]["function"]["name"]
        assert offered == declared_expectation()["expected_tool_name"]

    def test_the_prompt_asks_for_berlin_and_exactly_one_retry(self):
        prompt = body(TASK_ID)["request"]["messages"][0]["content"]
        assert "Berlin" in prompt
        assert "retry the same call exactly once" in prompt
        assert "nothing else" in prompt.casefold()

    def test_the_prompt_teaches_the_answer_format_without_leaking_the_answer(self):
        prompt = body(TASK_ID)["request"]["messages"][0]["content"]
        assert "'21 C'" in prompt
        assert declared_expectation()["expected_content"] not in prompt

    def test_the_request_is_deterministic(self):
        request = body(TASK_ID)["request"]
        assert request["temperature"] == 0.0
        assert request["stream"] is False
        assert request["tool_choice"] == "auto"

    def test_the_expected_plan_is_the_five_step_recovery(self):
        expectation = declared_expectation()
        assert expectation["expected_step_roles"] == [
            "assistant",
            "tool",
            "assistant",
            "tool",
            "assistant",
        ]
        assert expectation["expected_call_counts"] == [1, 0, 1, 0, 0]

    def test_the_declared_arguments_are_the_berlin_lookup(self):
        assert declared_expectation()["expected_tool_arguments"] == {"city": "Berlin"}

    def test_the_first_injected_payload_is_the_retryable_timeout(self):
        timeout = declared_expectation()["injected_tool_payloads"][0]
        assert timeout == {
            "status": "error",
            "error_type": "tool_timeout",
            "retryable": True,
            "message": "temporary timeout",
        }

    def test_the_second_injected_payload_is_the_success(self):
        success = declared_expectation()["injected_tool_payloads"][1]
        assert success == {"status": "success", "data": {"temperature_c": 17, "unit": "C"}}

    def test_the_expected_answer_matches_the_injected_success(self):
        """The answer the task demands is the one the fixture actually reports."""
        success = declared_expectation()["injected_tool_payloads"][1]["data"]
        assert declared_expectation()["expected_content"] == (
            f"{success['temperature_c']} {success['unit']}"
        )

    def test_the_expected_final_finish_is_a_clean_stop(self):
        assert declared_expectation()["expected_finish_reason"] == "stop"

    def test_the_expected_call_finish_is_tool_calls(self):
        assert declared_expectation()["expected_call_finish_reason"] == "tool_calls"

    def test_the_two_finish_reasons_are_different_declarations(self):
        """A turn that carries a call terminates differently from one that answers."""
        expectation = declared_expectation()
        assert (
            expectation["expected_call_finish_reason"] != expectation["expected_finish_reason"]
        )

    def test_the_accepted_channels_are_content_bearing(self):
        declared = declared_expectation()["accepted_answer_channels"]
        assert declared == ["content", "both"]
        assert set(declared) <= set(io.CONTENT_BEARING)

    def test_the_expectation_carries_exactly_the_evaluator_s_field_set(self):
        assert sorted(declared_expectation()) == sorted(tr.EXPECTATION_FIELDS)


class TestTheDeclaredExpectationDrivesTheRealEvaluator:
    def test_the_catalog_block_passes_unchanged_into_validate_expectation(self):
        declared = declared_expectation()
        assert tr.validate_expectation(declared) == declared
        assert declared == body(TASK_ID)["expectation"]

    def test_the_declared_scenario_passes(self):
        result = tr.evaluate(declared_record(), declared_expectation())
        assert result["outcome"] == tr.OUTCOME_PASS
        assert result["failure_class"] is None

    def test_the_raw_record_is_what_the_evaluator_receives(self):
        raw = declared_record()
        assert sorted(raw) == sorted(io.OBSERVATION_FIELDS)
        assert tr.evaluate(raw, declared_expectation())["outcome"] == tr.OUTCOME_PASS

    def test_the_replayed_record_really_carries_the_declared_fixtures(self):
        raw = declared_record()
        payloads = [step["payload"] for step in raw["steps"] if step["role"] == "tool"]
        assert payloads == declared_expectation()["injected_tool_payloads"]

    def test_an_absent_retry_fails_chain_control(self):
        expectation = declared_expectation()
        timeout = expectation["injected_tool_payloads"][0]
        short = io.build(
            task_kind=expectation["task_kind"],
            steps=[
                io.assistant_step(
                    finish_reason="tool_calls", calls=[io.call("call-1", declared_call())]
                ),
                io.tool_step(responds_to_call_id="call-1", payload=dict(timeout)),
                io.assistant_step(finish_reason="stop", content=expectation["expected_content"]),
            ],
        )
        assert tr.evaluate(short, expectation)["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_a_premature_final_answer_fails_chain_control(self):
        expectation = declared_expectation()
        premature = io.build(
            task_kind=expectation["task_kind"],
            steps=[
                io.assistant_step(finish_reason="stop", content=expectation["expected_content"])
            ],
        )
        assert tr.evaluate(premature, expectation)["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_a_reused_retry_call_id_fails_chain_control(self):
        raw = declared_record(retry="call-1")
        assert tr.evaluate(raw, declared_expectation())["failure_class"] == tr.FAIL_CHAIN_CONTROL

    def test_the_wrong_tool_fails_tool_selection(self):
        raw = declared_record(call=declared_call(name="get_time"))
        assert tr.evaluate(raw, declared_expectation())["failure_class"] == tr.FAIL_TOOL_SELECTION

    def test_wrong_arguments_fail_tool_argument(self):
        raw = declared_record(call=declared_call(arguments={"city": "Munich"}))
        assert tr.evaluate(raw, declared_expectation())["failure_class"] == tr.FAIL_TOOL_ARGUMENT

    def test_a_pseudo_call_fails_parser(self):
        expectation = declared_expectation()
        final = io.assistant_step(
            finish_reason=expectation["expected_finish_reason"],
            content=expectation["expected_content"],
            pseudo_call_in_content=True,
        )
        raw = declared_record(final=final)
        assert tr.evaluate(raw, expectation)["failure_class"] == tr.FAIL_PARSER

    @pytest.mark.parametrize(
        "content,finish", [("17C", "stop"), ("The temperature is 17 C", "stop"), ("17 C", "length")]
    )
    def test_a_wrong_answer_or_finish_fails_schema(self, content, finish):
        final = io.assistant_step(finish_reason=finish, content=content)
        raw = declared_record(final=final)
        assert tr.evaluate(raw, declared_expectation())["failure_class"] == tr.FAIL_SCHEMA

    def test_a_reasoning_only_answer_fails_schema(self):
        final = io.assistant_step(finish_reason="stop", reasoning="17 C")
        raw = declared_record(final=final)
        assert tr.evaluate(raw, declared_expectation())["failure_class"] == tr.FAIL_SCHEMA

    @pytest.mark.parametrize("finish", ["stop", "length"])
    @pytest.mark.parametrize("turn", ["first_finish", "retry_finish"])
    def test_a_call_turn_with_the_wrong_finish_fails_schema(self, turn, finish):
        raw = declared_record(**{turn: finish})
        result = tr.evaluate(raw, declared_expectation())
        assert result["failure_class"] == tr.FAIL_SCHEMA
        assert next(
            entry for entry in result["findings"] if entry["criterion"] == "call_finish_reason"
        )["verdict"] == tr.OUTCOME_FAIL

    def test_the_final_finish_is_a_separate_criterion(self):
        expectation = declared_expectation()
        final = io.assistant_step(finish_reason="length", content=expectation["expected_content"])
        result = tr.evaluate(declared_record(final=final), expectation)
        names = [entry["criterion"] for entry in result["findings"]]
        assert names[-1] == "final_finish_reason"
        assert "call_finish_reason" in names

    def test_injected_fixture_drift_is_refused_not_failed(self):
        drifted = [{"status": "error"}, declared_expectation()["injected_tool_payloads"][1]]
        with pytest.raises(tr.ToolErrorRecoveryError, match="injected-fixture drift"):
            tr.evaluate(declared_record(payloads=drifted), declared_expectation())

    @pytest.mark.parametrize(
        "overrides",
        [
            {"final": io.assistant_step(
                finish_reason="stop", content="17 C", pseudo_call_in_content=True)},
            {"call": "WRONG_TOOL"},
            {"call": "WRONG_ARGUMENTS"},
            {"final": io.assistant_step(finish_reason="stop", content="17C")},
            {"first_finish": "stop"},
        ],
    )
    def test_drift_refuses_even_when_the_model_also_erred(self, overrides):
        expectation = declared_expectation()
        drifted = [{"status": "error"}, expectation["injected_tool_payloads"][1]]
        if overrides.get("call") == "WRONG_TOOL":
            overrides = {"call": declared_call(name="get_time")}
        elif overrides.get("call") == "WRONG_ARGUMENTS":
            overrides = {"call": declared_call(arguments={"city": "Munich"})}
        with pytest.raises(tr.ToolErrorRecoveryError, match="injected-fixture drift"):
            tr.evaluate(declared_record(payloads=drifted, **overrides), expectation)

    def test_a_pseudo_call_still_reaches_parser_when_the_fixtures_are_right(self):
        expectation = declared_expectation()
        final = io.assistant_step(
            finish_reason="stop", content="17 C", pseudo_call_in_content=True
        )
        assert tr.evaluate(declared_record(final=final), expectation)["failure_class"] == (
            tr.FAIL_PARSER
        )

    def test_the_injected_timeout_is_never_the_verdict(self):
        for raw in (declared_record(), declared_record(retry="call-1")):
            result = tr.evaluate(raw, declared_expectation())
            assert result["failure_class"] not in ("TIMEOUT", "TOOL_EXECUTION")

    def test_a_malformed_record_is_refused_through_the_observation_contract(self):
        raw = declared_record()
        raw["device"] = "spark"
        with pytest.raises(tr.ToolErrorRecoveryError, match="unknown field"):
            tr.evaluate(raw, declared_expectation())


class TestTheEvaluatorDeclarationMatchesTheImplementation:
    # A criterion whose name occurs inside an expectation field name proves nothing when
    # found, so it is excluded by that rule rather than by hand.
    RULE_ONLY_CRITERIA = tuple(
        name
        for name in tr.CRITERIA
        if not any(name in field for field in tr.EXPECTATION_FIELDS)
    )

    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L1_TOOL_ERROR_RECOVERY"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_evaluator_names_no_runtime(self, token):
        assert token not in " ".join(walk_strings(body(EVALUATOR_ID))).casefold()

    def test_the_declared_task_kinds_are_exactly_the_supported_ones(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == tr.TASK_KINDS

    def test_the_declared_task_kind_is_the_one_the_task_names(self):
        assert body(EVALUATOR_ID)["consumes"]["task_kinds"] == [declared_expectation()["task_kind"]]

    def test_the_expectation_fields_are_exactly_the_ones_the_evaluator_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == tr.EXPECTATION_FIELDS

    def test_the_declared_expectation_fields_are_what_the_task_actually_carries(self):
        assert set(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == set(
            declared_expectation()
        )

    def test_the_observation_schema_is_the_one_the_module_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "interaction_observation"
        assert consumes["observation_schema_versions"] == [io.SCHEMA_V1]

    def test_the_outcome_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["outcome"]) == sorted(tr.OUTCOMES)

    def test_the_failure_vocabulary_is_exactly_the_implementation_s(self):
        declared = {value for name, value in vars(tr).items() if name.startswith("FAIL_")}
        assert sorted(body(EVALUATOR_ID)["emits"]["failure_class"]) == sorted(declared)

    def test_the_declaration_names_the_two_classes_it_refuses_to_emit(self):
        never = body(EVALUATOR_ID)["never_emits"]
        assert sorted(never["failure_class"]) == ["TIMEOUT", "TOOL_EXECUTION"]
        assert "charge the candidate for the fixture" in never["reason"]

    def test_the_refused_classes_are_real_ones_it_could_have_used(self):
        from Gepetto.E3.llmac import validity

        for name in body(EVALUATOR_ID)["never_emits"]["failure_class"]:
            assert name in validity.FAILURE_CLASSES

    def test_the_refused_classes_are_absent_from_the_implementation(self):
        declared = {value for name, value in vars(tr).items() if name.startswith("FAIL_")}
        assert not declared & set(body(EVALUATOR_ID)["never_emits"]["failure_class"])

    def test_the_evaluator_declares_no_indeterminate_reason(self):
        assert "indeterminate_reason" not in body(EVALUATOR_ID)["emits"]

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_declaration_copies_no_evaluator_criterion(self, criterion):
        assert criterion not in " ".join(walk_strings(body(EVALUATOR_ID)))

    def test_the_exclusion_rule_leaves_a_check_with_teeth(self):
        assert set(self.RULE_ONLY_CRITERIA) >= {"no_pseudo_call", "step_plan", "identical_retry"}

    def test_the_declaration_carries_no_rule_structure(self):
        assert not set(walk_keys(body(EVALUATOR_ID))) & {
            "criteria",
            "rules",
            "findings",
            "logic",
            "scoring",
        }


class TestRealResultsSatisfyTheResultDeclaration:
    def _result(self, case):
        expectation = declared_expectation()
        if case == "PASS":
            raw = declared_record()
        elif case == "CHAIN_CONTROL":
            raw = declared_record(retry="call-1")
        elif case == "TOOL_SELECTION":
            raw = declared_record(call=declared_call(name="get_time"))
        elif case == "TOOL_ARGUMENT":
            raw = declared_record(call=declared_call(arguments={"city": "Munich"}))
        elif case == "PARSER":
            raw = declared_record(
                final=io.assistant_step(
                    finish_reason="stop", content="17 C", pseudo_call_in_content=True
                )
            )
        else:
            raw = declared_record(final=io.assistant_step(finish_reason="stop", content="17C"))
        return tr.evaluate(raw, expectation)

    CASES = ("PASS", "CHAIN_CONTROL", "TOOL_SELECTION", "TOOL_ARGUMENT", "PARSER", "SCHEMA")

    @pytest.mark.parametrize("case", CASES)
    def test_the_representative_result_satisfies_the_declaration(self, case):
        assert validate_against_result_declaration(self._result(case)) == []

    @pytest.mark.parametrize("case", CASES)
    def test_the_representative_case_produces_the_intended_class(self, case):
        result = self._result(case)
        assert result["failure_class"] == (None if case == "PASS" else case)

    def test_every_declared_failure_class_is_reachable(self):
        reached = {self._result(case)["failure_class"] for case in self.CASES} - {None}
        assert reached == set(body(RESULT_ID)["fields"][2]["values"])

    def test_the_declaration_is_closed_and_names_its_authority(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["authoritative_outcome_field"] == "outcome"

    def test_the_declared_result_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert declared == set(self._result("PASS"))
        assert declared == set(tr.RESULT_FIELDS)

    def test_the_declared_finding_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert declared == set(self._result("PASS")["findings"][0])
        assert declared == set(tr.FINDING_FIELDS)

    def test_the_declared_criteria_are_exactly_the_evaluated_ones(self):
        declared = next(
            entry for entry in body(RESULT_ID)["finding_fields"] if entry["name"] == "criterion"
        )
        assert tuple(declared["values"]) == tr.CRITERIA

    def test_the_failure_class_is_null_on_a_pass(self):
        assert self._result("PASS")["failure_class"] is None

    def test_a_failure_class_out_of_condition_is_refused(self):
        broken = self._result("PASS")
        broken["failure_class"] = tr.FAIL_PARSER
        assert any(
            "outcome is PASS" in error for error in validate_against_result_declaration(broken)
        )

    def test_an_undeclared_field_is_refused(self):
        broken = self._result("PASS")
        broken["indeterminate_reason"] = "INSUFFICIENT_EVIDENCE"
        assert any(
            "indeterminate_reason" in error
            for error in validate_against_result_declaration(broken)
        )

    def test_the_declaration_records_why_there_is_no_indeterminate(self):
        reason = body(RESULT_ID)["no_indeterminate"]["reason"]
        assert "refused at validation" in reason
        assert "ahead of every model criterion" in reason
        assert "never scored" in reason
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
        """Scanned outside the injected payloads: those are opaque tool output, and a
        fixture that says `status: error` is the tool speaking, not the task claiming one."""
        block = json.loads(json.dumps(body(TASK_ID)))
        block["expectation"].pop("injected_tool_payloads")
        assert key not in set(walk_keys(block))

    def test_the_payload_carve_out_is_narrow(self):
        """Only the fixtures are exempt, and they really are what carries the clash."""
        assert "status" in set(walk_keys(declared_expectation()["injected_tool_payloads"]))
        assert "status" in FORBIDDEN_TASK_KEYS

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_carries_a_binding_ref_of_its_own(self, entry_id):
        for value in walk_strings(body(entry_id)):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value

    def test_the_task_makes_no_claim_about_the_ec_failure_contract(self):
        """The fixtures are task data; they do not describe how EC really reports errors."""
        joined = " ".join(walk_strings(body(TASK_ID))).casefold()
        for token in ("ec ", "device_agent", "job", "live"):
            assert token not in joined, token


class TestTheTaskRootedAuthorityChain:
    """One task, one evaluator, one result schema, so the task is the root -- AP-5a1's shape.
    No grouping entry was created to hold it."""

    OPERATION = "ap5a2b-author"
    STAMP = "2026-08-03T11:00:00+00:00"

    def _author_all(self, db):
        task = cat.author_entry(
            db,
            catalog_entry_id=TASK_ID,
            entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG,
            body=body(TASK_ID),
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id=f"{self.OPERATION}-task",
            recorded_at=self.STAMP,
        )
        chain = f"{ev.SCHEME_CATALOG}:{TASK_ID}@v1#{task.entry.frozen_digest}"
        authored = {TASK_ID: task}
        for entry_id, kind in (
            (EVALUATOR_ID, cat.ENTRY_KIND_CATALOG),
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

    def test_the_task_is_the_sentinel_rooted_entry(self, db):
        authored, _chain = self._author_all(db)
        assert authored[TASK_ID].entry.authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM

    @pytest.mark.parametrize("entry_id", [EVALUATOR_ID, RESULT_ID])
    def test_the_dependent_entry_is_authorized_through_the_task(self, db, entry_id):
        authored, chain = self._author_all(db)
        entry = authored[entry_id].entry
        assert entry.authority_scheme == ev.SCHEME_CATALOG
        assert entry.authority_ref == chain
        assert authored[TASK_ID].entry.frozen_digest in entry.authority_ref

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

    @pytest.mark.parametrize("entry_id", [EVALUATOR_ID, RESULT_ID])
    def test_a_chained_entry_resolves_under_the_strict_default(self, db, entry_id):
        authored, _chain = self._author_all(db)
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(conn, authored[entry_id].entry.binding_ref)
            assert cat.read_body(conn, entry) == body(entry_id)

    def test_the_root_resolves_only_with_the_sentinel_opt_in(self, db):
        authored, _chain = self._author_all(db)
        ref = authored[TASK_ID].entry.binding_ref
        with cx.read_session(db) as conn:
            with pytest.raises(cat.CatalogError) as refused:
                cat.resolve_binding(conn, ref)
            assert refused.value.code == cat.CATALOG_UNAUTHORIZED
            entry = cat.resolve_binding(
                conn, ref, admissible_schemes=cat.SENTINEL_ADMISSIBLE_SCHEMES
            )
            assert cat.read_body(conn, entry) == body(TASK_ID)

    def test_no_grouping_entry_was_invented_to_hold_the_root(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            assert {entry.catalog_entry_id for entry in cat.list_entries(conn)} == set(SPEC_FILES)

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
        authority = ev.AUTHORITY_OPERATOR_INTERIM if entry_id == TASK_ID else chain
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

    def test_a_changed_injected_fixture_is_a_version_conflict(self, db):
        """The fixtures are frozen content: changing one needs a new entry version."""
        self._author_all(db)
        drifted = json.loads(json.dumps(body(TASK_ID)))
        drifted["expectation"]["injected_tool_payloads"][0]["retryable"] = False
        with pytest.raises(cat.CatalogError) as refused:
            cat.author_entry(
                db,
                catalog_entry_id=TASK_ID,
                entry_version="v1",
                entry_kind=cat.ENTRY_KIND_CATALOG,
                body=drifted,
                authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
                operation_id=f"{self.OPERATION}-fixture-drift",
                recorded_at=self.STAMP,
            )
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT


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


class TestTheEarlierSlicesAreUntouched:
    @pytest.mark.parametrize("name", sorted(PRIOR_SPEC_DIGESTS))
    def test_the_prior_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == PRIOR_SPEC_DIGESTS[name]

    @pytest.mark.parametrize("relative", sorted(PRIOR_MODULE_DIGESTS))
    def test_the_prior_module_is_byte_for_byte_unchanged(self, relative):
        raw = (LLMAC_DIR / relative).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == PRIOR_MODULE_DIGESTS[relative]

    def test_the_three_evaluators_own_disjoint_task_kinds(self):
        from Gepetto.E3.llmac import l1_sentinels

        assert not set(tr.TASK_KINDS) & set(l1_sentinels.TASK_KINDS)

    def test_this_evaluator_reuses_no_earlier_evaluator_symbol(self):
        source = pathlib.Path(tr.__file__).read_text(encoding="utf-8")
        for name in ("d21", "l1_sentinels", "probe_specs", "evaluate_probe_set"):
            assert name not in source, name

    def test_the_three_evaluators_declare_distinct_kinds(self):
        kinds = {
            cat.load_spec(SPEC_DIR / name)["body"]["evaluator_kind"]
            for name in (
                "qualification-evaluator-d21.v1.json",
                "qualification-evaluator-l1-sentinel.v1.json",
                f"{EVALUATOR_ID}.v1.json",
            )
        }
        assert len(kinds) == 3


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize(
        "name,gate",
        [
            ("test_interaction_observation_v1_contract.py", gates.GATE_CONTRACT),
            ("test_l1_tool_error_recovery.py", gates.GATE_CORE),
            ("test_qualification_l1_tool_error_recovery_catalog_specs.py", gates.GATE_CONTRACT),
        ],
    )
    def test_the_new_test_file_gates_where_its_subject_lives(self, name, gate):
        assert gates.gate_of(name) == gate
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gate)

    @pytest.mark.parametrize("name", GATE_FILES)
    def test_every_new_test_file_is_mapped(self, name):
        assert gates.gate_of(name) in gates.GATE_ORDER

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
