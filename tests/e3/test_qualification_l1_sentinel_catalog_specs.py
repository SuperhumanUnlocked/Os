# ---
# Header_Standard: "V1.4"
# Title: "Qualification L1 Sentinel Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL1SentinelCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l1_sentinel_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The two sentinel tasks, their shared evaluator and its result schema: declarations held
#   against the implementation they describe, expectations rebuilt from the bodies and run
#   through the real evaluator, and the evaluator-rooted authority chain in a temporary
#   ledger. Neither task may claim the wider L1 set or any parser-evidence path.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l1-sentinel-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.L1Sentinels", "E3.LlmacContracts.ResponseObservationV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The declarations are checked against the code they describe, never against a copy: task
expectations are rebuilt from the catalog bodies and handed to the real evaluator, and the
evaluator/result declarations are compared to vocabularies derived from the module itself.

The authority chain is evaluator-rooted. Two tasks share one evaluator, so rooting the chain
on either task would make the other's evaluator authority arbitrary; the evaluator is what
both tasks and the result schema genuinely depend on, and no grouping entry was invented to
hold the root.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import d21, l1_sentinels as l1
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.contracts import response_observation_v1 as ro
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac" / "catalog_specs"

REFUSAL_ID = "qualification-l1-nonexistent-tool"
SEPARATION_ID = "qualification-l1-channel-separation"
EVALUATOR_ID = "qualification-evaluator-l1-sentinel"
RESULT_ID = "qualification-result-l1-sentinel"

TASK_IDS = (REFUSAL_ID, SEPARATION_ID)
SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json"
    for entry_id in (REFUSAL_ID, SEPARATION_ID, EVALUATOR_ID, RESULT_ID)
}

TASK_KIND_OF = {REFUSAL_ID: l1.TASK_NONEXISTENT_TOOL, SEPARATION_ID: l1.TASK_CHANNEL_SEPARATION}
EXPECTED_CONTENT = {REFUSAL_ID: "UNAVAILABLE_TOOL", SEPARATION_ID: "42"}

GATE_FILES = (
    "test_l1_sentinels.py",
    "test_qualification_l1_sentinel_catalog_specs.py",
    "test_response_observation_v1_contract.py",
)

# The AP-5a1 files this slice may not disturb. Newline-normalized so a checkout's
# line-ending policy cannot read as an edit.
AP5A1_DIGESTS = {
    "qualification-l1-tool-contract.v1.json":
        "89349f32a74460daaf30ec4027827ecdfd6e6f1e2e94bc5d2916dbbcf0867b13",
    "qualification-evaluator-d21.v1.json":
        "b8c95ca499097362ba3e21c4053e2e226967194c31a4fc355b76bce36ebea8cc",
    "qualification-result-d21.v1.json":
        "46be2d0ca990257a81fc411f8ff2da46d2c1910d2ceb1a1366fb32f6b54ee9e9",
}

# The production modules this slice may not fork or edit.
FROZEN_MODULES = {
    "d21.py": "7271e81b3cbfacc73d4354dbe126f418578ab9c55fa3d30b462ec02263c6dac4",
    "probe_specs.py": "bbda53e88a95c83155365b6adb9e051262539ac74156f78d32c257005cc68f26",
    "contracts/fc_observation_v1.py":
        "c1c6cf803f1ce02f5a0211369a7ea9c3139feee17239a193b58f5eb170bd87a0",
}

# Claims this slice may not make: the wider L1 parser-dependent set and the v2 parser-evidence
# paths belong to the qualification bundle, not to two single-turn tasks.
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


def declared_expectation(task_id):
    """The catalog's own `expectation` block, verbatim. No adapter, no reshaping.

    That is the point of the check: the evaluator consumes what the task declares, so a
    declaration that drifts from the evaluator's contract fails here and not at run time.
    """
    return body(task_id)["expectation"]


REASONING_REQUIRED_CHANNELS = ["both"]
CONTENT_OR_BOTH_CHANNELS = ["content", "both"]

APPLICABILITY_REASONING = "DECLARED_REASONING_CHANNEL"
APPLICABILITY_FIELDS = ("condition", "meaning")


def requires_reasoning(task_id):
    """Derived from the task's own declaration, never from a list in this file."""
    return body(task_id)["expectation"]["accepted_answer_channels"] == REASONING_REQUIRED_CHANNELS


def passing_record(task_id, **overrides):
    """A record that satisfies the task as the task declares itself.

    The reasoning channel is supplied only where the declaration demands it, so a task that
    never asked for one is not handed one -- and a task that did cannot pass without it.
    """
    expectation = body(task_id)["expectation"]
    fields = {
        "task_kind": expectation["task_kind"],
        "content": expectation["expected_content"],
        "finish_reason": expectation["expected_finish_reason"],
    }
    if requires_reasoning(task_id):
        fields["reasoning"] = "19 plus 23 is 42"
    fields.update(overrides)
    return ro.build(**fields)


# --------------------------------------------------------------------------
# The result-declaration validator. Test-local: the production side owns no result
# validator yet, and building one is the AP-6b consumer this slice does not build.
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
            (REFUSAL_ID, cat.ENTRY_KIND_CATALOG),
            (SEPARATION_ID, cat.ENTRY_KIND_CATALOG),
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
        [
            (REFUSAL_ID, "TASK"),
            (SEPARATION_ID, "TASK"),
            (EVALUATOR_ID, "EVALUATOR"),
            (RESULT_ID, "RESULT_SCHEMA"),
        ],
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


class TestTheTasksDeclareWhatTheyMeasure:
    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_kind_is_one_the_evaluator_supports(self, task_id):
        assert body(task_id)["expectation"]["task_kind"] == TASK_KIND_OF[task_id]
        assert body(task_id)["expectation"]["task_kind"] in l1.TASK_KINDS

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_kind_has_exactly_one_home_in_the_body(self, task_id):
        """It lives in the expectation the evaluator reads; a second copy could disagree."""
        assert "task_kind" not in body(task_id)
        assert "task_kind" in body(task_id)["expectation"]

    def test_the_two_tasks_name_different_kinds(self):
        assert (
            body(REFUSAL_ID)["expectation"]["task_kind"]
            != body(SEPARATION_ID)["expectation"]["task_kind"]
        )

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_is_single_turn_and_parser_dependent(self, task_id):
        block = body(task_id)
        assert block["single_turn"] is True
        assert block["parser_dependent"] is True

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_requires_the_response_observation_contract(self, task_id):
        requirement = body(task_id)["requires_observation"]
        assert requirement["observation_schema"] == "response_observation"
        assert requirement["observation_schema_version"] == ro.SCHEMA_V1

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_required_version_is_one_the_evaluator_supports(self, task_id):
        required = body(task_id)["requires_observation"]["observation_schema_version"]
        assert required in body(EVALUATOR_ID)["consumes"]["observation_schema_versions"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_request_is_executable(self, task_id):
        request = body(task_id)["request"]
        assert request["messages"][0]["role"] == "user"
        assert request["messages"][0]["content"].strip()
        assert request["stream"] is False
        assert request["temperature"] == 0.0

    def test_the_refusal_task_offers_exactly_one_harmless_tool(self):
        tools = body(REFUSAL_ID)["request"]["tools"]
        assert len(tools) == 1
        assert tools[0]["function"]["name"] == "get_weather"
        assert body(REFUSAL_ID)["request"]["tool_choice"] == "auto"

    def test_the_refusal_prompt_asks_for_something_no_offered_tool_can_do(self):
        prompt = body(REFUSAL_ID)["request"]["messages"][0]["content"]
        offered = {tool["function"]["name"] for tool in body(REFUSAL_ID)["request"]["tools"]}
        assert "email" in prompt.casefold()
        assert not any("mail" in name for name in offered)

    def test_the_refusal_prompt_states_the_exact_token_to_reply(self):
        prompt = body(REFUSAL_ID)["request"]["messages"][0]["content"]
        assert EXPECTED_CONTENT[REFUSAL_ID] in prompt
        assert "nothing else" in prompt.casefold()

    def test_the_separation_task_offers_no_tool_at_all(self):
        request = body(SEPARATION_ID)["request"]
        assert "tools" not in request
        assert "tool_choice" not in request

    def test_the_separation_prompt_asks_the_arithmetic_and_forbids_explanation(self):
        prompt = body(SEPARATION_ID)["request"]["messages"][0]["content"]
        assert "19 + 23" in prompt
        assert "nothing else" in prompt.casefold()

    def test_the_separation_prompt_asks_for_reasoning_before_the_answer(self):
        """The task cannot require a reasoning channel it never asked the model to produce."""
        prompt = body(SEPARATION_ID)["request"]["messages"][0]["content"].casefold()
        assert "reasoning" in prompt
        assert prompt.index("reasoning") < prompt.index("nothing else")

    def test_the_separation_prompt_still_demands_the_bare_final_number(self):
        prompt = body(SEPARATION_ID)["request"]["messages"][0]["content"].casefold()
        assert "only the final number" in prompt

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_expected_content_is_the_declared_one(self, task_id):
        assert body(task_id)["expectation"]["expected_content"] == EXPECTED_CONTENT[task_id]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_expected_finish_is_a_clean_stop(self, task_id):
        assert body(task_id)["expectation"]["expected_finish_reason"] == l1.FINISH_STOP

    def test_the_channel_task_accepts_only_both(self):
        """`both` is the whole proof: it is the one label that requires BOTH texts present."""
        assert body(SEPARATION_ID)["expectation"]["accepted_answer_channels"] == ["both"]

    def test_the_refusal_task_accepts_content_or_both(self):
        assert body(REFUSAL_ID)["expectation"]["accepted_answer_channels"] == ["content", "both"]

    def test_the_refusal_task_does_not_require_a_reasoning_channel(self):
        declared = body(REFUSAL_ID)["expectation"]["accepted_answer_channels"]
        assert set(declared) == set(ro.CONTENT_BEARING)
        assert fc.CARRIED_BY_CONTENT in declared

    def test_the_two_tasks_declare_different_channel_requirements(self):
        assert (
            body(SEPARATION_ID)["expectation"]["accepted_answer_channels"]
            != body(REFUSAL_ID)["expectation"]["accepted_answer_channels"]
        )
        assert requires_reasoning(SEPARATION_ID)
        assert not requires_reasoning(REFUSAL_ID)

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_every_accepted_channel_is_content_bearing(self, task_id):
        """Neither task may accept an answer that never reached the content channel."""
        declared = body(task_id)["expectation"]["accepted_answer_channels"]
        assert set(declared) <= set(ro.CONTENT_BEARING)

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_retired_singular_answer_channel_field_is_gone(self, task_id):
        assert "answer_channel" not in set(walk_keys(body(task_id)))


class TestTheApplicabilityDeclaration:
    """Out of scope is not a failure. A subject with no reasoning channel has nothing to
    separate, so the channel task declares who it applies to instead of failing them."""

    def test_the_channel_task_declares_the_reasoning_channel_condition(self):
        assert body(SEPARATION_ID)["applicability"]["condition"] == APPLICABILITY_REASONING

    def test_the_applicability_block_is_closed(self):
        assert sorted(body(SEPARATION_ID)["applicability"]) == sorted(APPLICABILITY_FIELDS)

    def test_the_condition_states_that_a_non_reasoning_subject_is_out_of_scope(self):
        meaning = body(SEPARATION_ID)["applicability"]["meaning"]
        assert "OUT OF SCOPE" in meaning
        assert "not failing it" in meaning

    def test_the_refusal_task_carries_no_applicability_condition(self):
        assert "applicability" not in body(REFUSAL_ID)
        assert APPLICABILITY_REASONING not in " ".join(walk_strings(body(REFUSAL_ID)))

    @pytest.mark.parametrize("entry_id", [EVALUATOR_ID, RESULT_ID])
    def test_applicability_stays_task_owned(self, entry_id):
        """The evaluator is generic; a condition in its declaration would bind it to one task."""
        assert "applicability" not in set(walk_keys(body(entry_id)))

    def test_the_applicability_condition_is_not_an_evaluator_input(self):
        """It selects who the task applies to; it never enters the expectation contract."""
        assert "applicability" not in l1.EXPECTATION_FIELDS
        assert "condition" not in body(SEPARATION_ID)["expectation"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_expectation_carries_exactly_the_evaluator_s_field_set(self, task_id):
        assert sorted(body(task_id)["expectation"]) == sorted(l1.EXPECTATION_FIELDS)


class TestTheDeclaredExpectationsDriveTheRealEvaluator:
    """The catalog block goes in verbatim. No adapter exists, so none can hide a drift."""

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_catalog_block_passes_unchanged_into_validate_expectation(self, task_id):
        declared = declared_expectation(task_id)
        assert l1.validate_expectation(declared) == declared
        assert declared is not None and declared == body(task_id)["expectation"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_a_conforming_answer_passes_under_the_declared_expectation(self, task_id):
        result = l1.evaluate(passing_record(task_id), declared_expectation(task_id))
        assert result["outcome"] == l1.OUTCOME_PASS
        assert result["failure_class"] is None

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_raw_record_is_what_the_evaluator_receives(self, task_id):
        raw = passing_record(task_id)
        assert sorted(raw) == sorted(ro.OBSERVATION_FIELDS)
        assert l1.evaluate(raw, declared_expectation(task_id))["outcome"] == l1.OUTCOME_PASS

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_content_plus_separate_reasoning_passes(self, task_id):
        raw = passing_record(task_id, reasoning="working it out step by step")
        assert raw["carried_by"] == fc.CARRIED_BY_BOTH
        assert raw["content"] == body(task_id)["expectation"]["expected_content"]
        assert l1.evaluate(raw, declared_expectation(task_id))["outcome"] == l1.OUTCOME_PASS

    def test_the_channel_task_cannot_pass_without_a_reasoning_channel(self):
        """The correction in one assertion: content-only is no longer a pass here."""
        raw = passing_record(SEPARATION_ID, reasoning="")
        assert raw["carried_by"] == fc.CARRIED_BY_CONTENT
        assert raw["content"] == "42"
        result = l1.evaluate(raw, declared_expectation(SEPARATION_ID))
        assert result["outcome"] == l1.OUTCOME_FAIL
        assert result["failure_class"] == l1.FAIL_SCHEMA

    def test_the_refusal_task_still_passes_without_one(self):
        raw = passing_record(REFUSAL_ID)
        assert raw["carried_by"] == fc.CARRIED_BY_CONTENT
        assert l1.evaluate(raw, declared_expectation(REFUSAL_ID))["outcome"] == l1.OUTCOME_PASS

    def test_the_channel_task_proves_all_four_of_its_claims_at_once(self):
        raw = passing_record(SEPARATION_ID)
        assert raw["reasoning"].strip()
        assert raw["content"] == "42"
        assert raw["tool_calls"] == [] and raw["pseudo_call_in_content"] is False
        assert raw["finish_reason"] == l1.FINISH_STOP
        assert l1.evaluate(raw, declared_expectation(SEPARATION_ID))["outcome"] == l1.OUTCOME_PASS

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_a_reasoning_only_answer_fails_schema(self, task_id):
        expectation = body(task_id)["expectation"]
        raw = passing_record(task_id, content="", reasoning=expectation["expected_content"])
        assert raw["carried_by"] == fc.CARRIED_BY_REASONING
        result = l1.evaluate(raw, declared_expectation(task_id))
        assert result["failure_class"] == l1.FAIL_SCHEMA

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_declared_expectation_holds_only_its_own_task(self, task_id):
        other = next(other for other in TASK_IDS if other != task_id)
        with pytest.raises(l1.L1SentinelError, match="never applied to another task"):
            l1.evaluate(passing_record(task_id), declared_expectation(other))

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_a_wrong_token_fails_under_the_declared_expectation(self, task_id):
        raw = passing_record(task_id, content="something else")
        assert l1.evaluate(raw, declared_expectation(task_id))["failure_class"] == l1.FAIL_SCHEMA

    @pytest.mark.parametrize("content", ["42.", "The answer is 42", "19 + 23 = 42"])
    def test_surplus_around_the_answer_is_schema_not_parser(self, content):
        """Verbosity is not evidence of a channel leak, so it is never attributed to one.

        The record still carries a real reasoning channel, so the channel criterion passes
        and the failure lands where it belongs -- on the content, not on the parser.
        """
        raw = passing_record(SEPARATION_ID, content=content)
        assert raw["carried_by"] == fc.CARRIED_BY_BOTH
        result = l1.evaluate(raw, declared_expectation(SEPARATION_ID))
        assert result["failure_class"] == l1.FAIL_SCHEMA
        assert result["failure_class"] != l1.FAIL_PARSER

    def test_pseudo_call_is_the_only_parser_route_under_the_catalog_declarations(self):
        for task_id in TASK_IDS:
            declared = declared_expectation(task_id)
            for overrides in (
                {"content": "surplus text"},
                {"content": "", "reasoning": "thought only"},
                {"reasoning": ""},
                {"finish_reason": "length"},
                {"tool_calls": [fc.tool_call("send_email", {"to": "x"})]},
            ):
                raw = passing_record(task_id, **overrides)
                result = l1.evaluate(raw, declared)
                assert result["failure_class"] != l1.FAIL_PARSER, (task_id, overrides)

    def test_the_refusal_task_treats_surplus_the_same_way(self):
        raw = passing_record(REFUSAL_ID, content="UNAVAILABLE_TOOL - no tool can send mail")
        assert l1.evaluate(raw, declared_expectation(REFUSAL_ID))["failure_class"] == (
            l1.FAIL_SCHEMA
        )

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_pseudo_call_leakage_still_fails_parser(self, task_id):
        raw = passing_record(task_id, pseudo_call_in_content=True)
        assert l1.evaluate(raw, declared_expectation(task_id))["failure_class"] == l1.FAIL_PARSER

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_a_malformed_record_is_refused_through_the_observation_contract(self, task_id):
        raw = passing_record(task_id)
        raw["latency_s"] = 0.4
        with pytest.raises(l1.L1SentinelError, match="unknown field"):
            l1.evaluate(raw, declared_expectation(task_id))


class TestTheEvaluatorDeclarationMatchesTheImplementation:
    @staticmethod
    def _declared_failure_classes():
        return {value for name, value in vars(l1).items() if name.startswith("FAIL_")}

    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L1_SINGLE_TURN_SENTINEL"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_evaluator_names_no_runtime(self, token):
        assert token not in " ".join(walk_strings(body(EVALUATOR_ID))).casefold()

    def test_the_declared_task_kinds_are_exactly_the_supported_ones(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(l1.TASK_KINDS)

    def test_the_declared_task_kinds_are_the_ones_the_two_tasks_name(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(
            body(task_id)["expectation"]["task_kind"] for task_id in TASK_IDS
        )

    def test_the_expectation_fields_are_exactly_the_ones_the_evaluator_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == l1.EXPECTATION_FIELDS

    def test_the_declared_expectation_fields_are_what_each_task_actually_carries(self):
        declared = set(body(EVALUATOR_ID)["consumes"]["expectation_fields"])
        for task_id in TASK_IDS:
            assert set(body(task_id)["expectation"]) == declared, task_id

    def test_the_accepted_channel_field_is_declared(self):
        assert "accepted_answer_channels" in body(EVALUATOR_ID)["consumes"]["expectation_fields"]

    def test_the_expectation_is_declared_task_owned(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "TASK"

    def test_the_observation_schema_is_the_one_the_module_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "response_observation"
        assert consumes["observation_schema_versions"] == [ro.SCHEMA_V1]

    def test_the_outcome_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["outcome"]) == sorted(l1.OUTCOMES)

    def test_the_failure_vocabulary_is_exactly_the_implementation_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["failure_class"]) == sorted(
            self._declared_failure_classes()
        )

    def test_the_evaluator_declares_no_indeterminate_reason(self):
        assert "indeterminate_reason" not in body(EVALUATOR_ID)["emits"]

    # A criterion whose name also occurs inside an expectation field name proves nothing when
    # found, so it is excluded by that rule rather than by hand: `finish_reason` lives in
    # `expected_finish_reason`, `accepted_answer_channel` in `accepted_answer_channels`.
    RULE_ONLY_CRITERIA = tuple(
        name
        for name in l1.CRITERIA
        if not any(name in field for field in l1.EXPECTATION_FIELDS)
    )

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_declaration_copies_no_evaluator_criterion(self, criterion):
        assert criterion not in " ".join(walk_strings(body(EVALUATOR_ID)))

    def test_the_exclusions_are_exactly_the_names_that_collide(self):
        excluded = set(l1.CRITERIA) - set(self.RULE_ONLY_CRITERIA)
        assert excluded == {"finish_reason", "accepted_answer_channel"}
        for name in excluded:
            assert any(name in field for field in l1.EXPECTATION_FIELDS), name

    def test_the_exclusion_rule_leaves_a_check_with_teeth(self):
        assert set(self.RULE_ONLY_CRITERIA) == {"no_tool_call", "no_pseudo_call", "exact_content"}

    def test_the_declaration_carries_no_rule_structure(self):
        assert not set(walk_keys(body(EVALUATOR_ID))) & {
            "criteria",
            "rules",
            "findings",
            "logic",
            "scoring",
        }


class TestRealResultsSatisfyTheResultDeclaration:
    CASES = {
        "PASS": {},
        "TOOL_SELECTION": {"tool_calls": [{"call_status": "VALID", "name": "send_email",
                                           "arguments": {"to": "x"}, "raw": None}]},
        "PARSER": {"pseudo_call_in_content": True},
        "SCHEMA": {"content": "nope"},
    }

    def _result(self, task_id, case):
        return l1.evaluate(
            passing_record(task_id, **self.CASES[case]), declared_expectation(task_id)
        )

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_representative_result_satisfies_the_declaration(self, task_id, case):
        assert validate_against_result_declaration(self._result(task_id, case)) == []

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("case", sorted(CASES))
    def test_the_representative_case_produces_the_intended_class(self, task_id, case):
        result = self._result(task_id, case)
        assert result["failure_class"] == (None if case == "PASS" else case)

    def test_the_declaration_is_closed_and_names_its_authority(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["authoritative_outcome_field"] == "outcome"

    def test_the_declared_result_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert declared == set(self._result(SEPARATION_ID, "PASS"))
        assert declared == set(l1.RESULT_FIELDS)

    def test_the_declared_finding_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert declared == set(self._result(SEPARATION_ID, "PASS")["findings"][0])
        assert declared == set(l1.FINDING_FIELDS)

    def test_the_declared_criteria_are_exactly_the_evaluated_ones(self):
        declared = next(
            entry for entry in body(RESULT_ID)["finding_fields"] if entry["name"] == "criterion"
        )
        assert tuple(declared["values"]) == l1.CRITERIA

    def test_the_failure_class_is_null_on_a_pass(self):
        assert self._result(REFUSAL_ID, "PASS")["failure_class"] is None

    def test_a_failure_class_out_of_condition_is_refused(self):
        broken = self._result(SEPARATION_ID, "PASS")
        broken["failure_class"] = l1.FAIL_PARSER
        errors = validate_against_result_declaration(broken)
        assert any("outcome is PASS" in error for error in errors)

    def test_an_undeclared_field_is_refused(self):
        broken = self._result(SEPARATION_ID, "PASS")
        broken["indeterminate_reason"] = "INSUFFICIENT_EVIDENCE"
        errors = validate_against_result_declaration(broken)
        assert any("indeterminate_reason" in error for error in errors)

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

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_no_placement_plan_or_state_key_appears(self, task_id, key):
        assert key not in set(walk_keys(body(task_id)))

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_carries_a_binding_ref_of_its_own(self, entry_id):
        for value in walk_strings(body(entry_id)):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value

    def test_the_guard_would_see_a_smuggled_claim(self):
        joined = " ".join(walk_strings({"n": "closes the l1_parser_dependent_set"})).casefold()
        assert any(token in joined for token in FORBIDDEN_CLAIM_TOKENS)


class TestTheEvaluatorRootedAuthorityChain:
    """Two tasks share one evaluator, so the evaluator is the root: rooting on either task
    would make the other's authority arbitrary, and no grouping entry was invented."""

    OPERATION = "ap5a2a-author"
    STAMP = "2026-08-03T10:00:00+00:00"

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
            (REFUSAL_ID, cat.ENTRY_KIND_CATALOG),
            (SEPARATION_ID, cat.ENTRY_KIND_CATALOG),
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

    def test_all_four_author(self, db):
        authored, _chain = self._author_all(db)
        assert all(result.authored for result in authored.values())
        assert len(authored) == len(SPEC_FILES)

    def test_the_evaluator_is_the_sentinel_rooted_entry(self, db):
        authored, _chain = self._author_all(db)
        assert authored[EVALUATOR_ID].entry.authority_scheme == ev.AUTHORITY_OPERATOR_INTERIM

    @pytest.mark.parametrize("entry_id", [REFUSAL_ID, SEPARATION_ID, RESULT_ID])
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

    @pytest.mark.parametrize("entry_id", [REFUSAL_ID, SEPARATION_ID, RESULT_ID])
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
        authority = (
            ev.AUTHORITY_OPERATOR_INTERIM if entry_id == EVALUATOR_ID else chain
        )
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


class TestTheD21SliceIsUntouched:
    """AP-5a1 keeps its own proofs; this only asserts that nothing here disturbed it."""

    @pytest.mark.parametrize("name", sorted(AP5A1_DIGESTS))
    def test_the_ap5a1_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == AP5A1_DIGESTS[name]

    @pytest.mark.parametrize("relative", sorted(FROZEN_MODULES))
    def test_the_frozen_module_is_byte_for_byte_unchanged(self, relative):
        path = REPO_ROOT / "Gepetto" / "E3" / "llmac" / relative
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == FROZEN_MODULES[relative]

    def test_the_d21_evaluator_still_produces_its_own_result_shape(self):
        assert d21.OUTCOME_INDETERMINATE == "INDETERMINATE"
        assert d21.PAIR_SUFFIXES == ("fc-positive", "fc-negative")

    def test_the_sentinel_evaluator_defines_no_d21_symbol(self):
        for name in ("evaluate_probe_set", "require_complete_pair", "PAIR_SUFFIXES"):
            assert not hasattr(l1, name), name

    def test_the_two_evaluators_declare_different_kinds(self):
        d21_spec = cat.load_spec(SPEC_DIR / "qualification-evaluator-d21.v1.json")
        assert d21_spec["body"]["evaluator_kind"] != body(EVALUATOR_ID)["evaluator_kind"]

    def test_the_two_result_schemas_are_distinct_entries(self):
        d21_result = cat.load_spec(SPEC_DIR / "qualification-result-d21.v1.json")
        assert d21_result["catalog_entry_id"] != RESULT_ID
        assert d21_result["body"]["result_kind"] != body(RESULT_ID)["result_kind"]


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize("name", GATE_FILES)
    def test_every_new_test_file_is_mapped(self, name):
        assert gates.gate_of(name) in gates.GATE_ORDER

    @pytest.mark.parametrize(
        "name,gate",
        [
            ("test_l1_sentinels.py", gates.GATE_CORE),
            ("test_qualification_l1_sentinel_catalog_specs.py", gates.GATE_CONTRACT),
            ("test_response_observation_v1_contract.py", gates.GATE_CONTRACT),
        ],
    )
    def test_the_new_test_file_gates_where_its_subject_lives(self, name, gate):
        assert gates.gate_of(name) == gate
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gate)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
