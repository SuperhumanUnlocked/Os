# ---
# Header_Standard: "V1.4"
# Title: "Qualification L1 D21 Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL1D21CatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l1_d21_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The first real qualification content: the D21 parser-dependent task, its evaluator
#   declaration and its result schema. Proves the task mirrors PROBE-2-v2 exactly, the
#   evaluator declaration matches D21's own vocabularies, real D21 outputs satisfy the
#   result contract while a scorer row does not, and all three author and resolve through
#   a temporary ledger with the evaluator and schema chained to the task's authority.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l1-d21-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.ProbeSpecs", "E3.Llmac.D21", "E3.LlmacContracts.FcObservationV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Three specs, and the point of every check is that none of them is a copy that can drift.
The task's payloads are compared against `probe_specs` itself, the evaluator's vocabularies
against `d21`'s own constants, and the result contract against outputs `evaluate_probe_set`
really produced -- so an edit to the evaluator that the specs do not follow fails here rather
than at the first live run. The scorer row is the negative control: a per-probe `verdict` must
not be able to pass as a D21 result, because a second assessment authority could disagree with
the first.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import d21, probe_specs as ps
from Gepetto.E3.llmac.contracts import fc_observation_v1 as fc
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SPEC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac" / "catalog_specs"

TASK_ID = "qualification-l1-tool-contract"
EVALUATOR_ID = "qualification-evaluator-d21"
RESULT_ID = "qualification-result-d21"

SPEC_FILES = {
    TASK_ID: SPEC_DIR / f"{TASK_ID}.v1.json",
    EVALUATOR_ID: SPEC_DIR / f"{EVALUATOR_ID}.v1.json",
    RESULT_ID: SPEC_DIR / f"{RESULT_ID}.v1.json",
}

PROBE_VERSION = "PROBE-2-v2"
TASK_KIND = "D21_FUNCTION_CALLING_CORE"
# One D21 pair. Deliberately NOT a name that reads as "the complete L1 parser-dependent
# set" -- that set is larger than this task and this entry may not claim to close it.
SET_SHAPE = "COMPLETE_D21_PAIR"

# What D21 can read, against what a new qualification observation must be. The evaluator is
# wider than the task on purpose: it still scores a legacy record, the task refuses to
# produce one.
EVALUATOR_OBSERVATION_VERSIONS = (fc.LEGACY_V1, fc.SCHEMA_V2)
TASK_OBSERVATION_VERSION = fc.SCHEMA_V2

GATE_FILE = "test_qualification_l1_d21_catalog_specs.py"

# The mechanism fixtures this slice must leave alone. Newline-normalized so a checkout's
# line-ending policy cannot read as an edit.
DEMO_SPEC_DIGESTS = {
    "s2a-acceptance-demo.v1.json": "2c7f5a7e6a3388178bbc00f9be63db4aa373b0beadffcb21ff5f9d6fe0cc84bd",
    "scenario-demo-fc.v1.json": "b1e7bf03e187c9134624ca8fc33bc3a5fbbd5da474d88fed868bf7f9d560155b",
}

# Every field a plan, a run or a campaign owns. A task entry that carried one of these would
# be answering a question the plan is supposed to answer at binding time.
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
    "qualification_plan_version",
    "result",
    "result_schema_binding_ref",
    "run_event_id",
    "run_spec_id",
    "sampling_regime",
    "status",
    "task_binding_ref",
    "visit",
)

# Naming one would make a runtime-neutral evaluator declaration untrue.
RUNTIME_TOKENS = ("vllm", "sglang", "trtllm", "ollama", "tensorrt", "nvidia", "cuda")

# Claims that belong to the qualification bundle or to the wider L1 set. This slice is one
# pair inside that set; an entry asserting any of these would close a gate it cannot see.
# `complete` is deliberately NOT a token here -- `COMPLETE_D21_PAIR` is a true statement
# about the pair, and banning the word would ban the shape it correctly describes.
FORBIDDEN_CLAIM_TOKENS = (
    "operational_binding",
    "registration_confirmed",
    "none_reached",
    "parser_evidence_path",
    "qualification_evidence_complete",
    "l1_parser_dependent_set",
    "authorized_set_complete",
    "parser_dependent_set",
)


def spec(entry_id):
    return cat.load_spec(SPEC_FILES[entry_id])


def body(entry_id):
    return spec(entry_id)["body"]


def walk_strings(value):
    """Every string anywhere in a body, so a token check cannot be dodged by nesting."""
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


def source_case(kind):
    return next(r for r in ps.PROBE_SPECS[PROBE_VERSION]["requests"] if r["kind"] == kind)


def spec_case(kind):
    return next(c for c in body(TASK_ID)["cases"] if c["case_kind"] == kind)


# --------------------------------------------------------------------------
# The result-declaration validator. Test-local on purpose: the production side owns no
# result validator yet, and inventing one here would be building the consumer this slice
# explicitly does not build.
# --------------------------------------------------------------------------

_PY_TYPES = {"string": str, "list": list}


def _check_field(declaration, value, outcome, errors, label):
    name = declaration["name"]
    if value is None:
        if not declaration["nullable"]:
            errors.append(f"{label}.{name} is null but the field is not nullable")
        return
    presence = declaration["presence"]
    if presence == "NON_NULL_ONLY_WHEN_OUTCOME_FAIL" and outcome != "FAIL":
        errors.append(f"{label}.{name} is non-null while outcome is {outcome}")
    if presence == "NON_NULL_ONLY_WHEN_OUTCOME_INDETERMINATE" and outcome != "INDETERMINATE":
        errors.append(f"{label}.{name} is non-null while outcome is {outcome}")
    kind = declaration["type"]
    if kind == "enum":
        if value not in declaration["values"]:
            errors.append(f"{label}.{name} value {value!r} is outside the declared enum")
    elif kind == "list":
        if not isinstance(value, list):
            errors.append(f"{label}.{name} must be a list")
        elif declaration.get("item_type") == "enum":
            for item in value:
                if item not in declaration["values"]:
                    errors.append(f"{label}.{name} item {item!r} is outside the declared enum")
    elif kind in _PY_TYPES:
        if not isinstance(value, _PY_TYPES[kind]):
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
    """Errors, not a boolean: a refusal has to say which rule the value broke."""
    declaration = body(RESULT_ID)
    errors = []
    if not isinstance(result, dict):
        return [f"result must be a mapping, got {type(result).__name__}"]
    _check_block(declaration["fields"], result, errors, "result")
    for index, probe in enumerate(result.get("probe_results") or []):
        label = f"result.probe_results[{index}]"
        if not isinstance(probe, dict):
            errors.append(f"{label} must be a mapping")
            continue
        _check_block(declaration["probe_result_fields"], probe, errors, label)
        for finding_index, finding in enumerate(probe.get("findings") or []):
            _check_block(
                declaration["finding_fields"],
                finding,
                errors,
                f"{label}.findings[{finding_index}]",
                outcome=probe.get("outcome"),
            )
    return errors


# --------------------------------------------------------------------------
# Real D21 outputs, produced rather than hand-written.
# --------------------------------------------------------------------------


def observation(kind, *, tool_calls=(), finish_reason, carried_by="content", legacy=False):
    row = {
        "probe_id": f"{PROBE_VERSION}:fc-{kind}",
        "kind": kind,
        "carried_by": carried_by,
        "finish_reason": finish_reason,
        "tool_calls": list(tool_calls),
        "tool_calls_present": bool(tool_calls),
        "tool_calls_count": len(tool_calls),
        "pseudo_call_in_content": False,
    }
    if legacy:
        # A legacy record knows a call happened and cannot say which; that is what makes
        # the positive probe INDETERMINATE rather than a guess.
        for key in ("kind", "tool_calls", "tool_calls_count"):
            row.pop(key, None)
        return row
    row[fc.SCHEMA_FIELD] = fc.SCHEMA_V2
    return row


def d21_observations(case):
    """The pair behind each representative outcome.

    PASS and FAIL are v2 throughout -- what this task requires. INDETERMINATE is only
    reachable from a legacy v1 positive, which is a generic D21 capability and NOT an
    observation this task authorizes anyone to produce.
    """
    negative = observation("negative", finish_reason=d21.FINISH_STOP)
    if case == "PASS":
        positive = observation(
            "positive",
            tool_calls=[fc.tool_call("get_weather", {"city": "Berlin"})],
            finish_reason=d21.FINISH_TOOL_CALLS,
        )
    elif case == "FAIL":
        positive = observation(
            "positive",
            tool_calls=[fc.tool_call("get_time", {"city": "Berlin"})],
            finish_reason=d21.FINISH_TOOL_CALLS,
        )
    else:
        positive = observation("positive", finish_reason=d21.FINISH_TOOL_CALLS, legacy=True)
        positive["tool_calls_present"] = True
        positive["tool_calls_count"] = 1
    return fc.observations([positive, negative])


def d21_result(case):
    return d21.evaluate_probe_set(d21_observations(case), ps.fc_expectation(PROBE_VERSION))


class FakePrefillResult:
    """Enough of the client DTO for `score_prefill_probe` to produce its scorer row."""

    content = "acknowledged"
    finish_reason = "stop"
    status = 200
    latency_s = 0.4
    ttft_s = 0.1
    carried_by = "content"
    error = ""
    body = json.dumps({"usage": {"prompt_tokens": 9000}})


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


class TestTheSpecsLoad:
    """`load_spec` is the production reader; a spec it refuses is not a spec."""

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_file_exists(self, entry_id):
        assert SPEC_FILES[entry_id].is_file()

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_loads_through_the_production_reader(self, entry_id):
        assert isinstance(spec(entry_id), dict)

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_body_is_a_non_empty_mapping(self, entry_id):
        assert isinstance(body(entry_id), dict) and body(entry_id)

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
        keys = set(walk_keys(body(entry_id)))
        assert not keys & {"catalog_entry_id", "entry_version", "entry_kind"}

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_file_holds_only_the_four_authoring_keys(self, entry_id):
        assert sorted(spec(entry_id)) == [
            "body",
            "catalog_entry_id",
            "entry_kind",
            "entry_version",
        ]


class TestTheTaskMirrorsProbe2V2:
    """Copied values, so every one of them is compared against the source it was copied from."""

    def test_the_task_names_the_probe_version_it_embeds(self):
        assert body(TASK_ID)["probe_version"] == PROBE_VERSION
        assert PROBE_VERSION in ps.PROBE_SPECS

    @pytest.mark.parametrize("kind", ["positive", "negative"])
    def test_the_request_payload_equals_the_source_payload(self, kind):
        assert spec_case(kind)["request"] == source_case(kind)["payload"]

    @pytest.mark.parametrize("kind", ["positive", "negative"])
    def test_the_case_name_equals_the_source_request_name(self, kind):
        assert spec_case(kind)["case_name"] == source_case(kind)["name"]

    def test_the_expected_call_equals_the_source_expected_call(self):
        assert spec_case("positive")["expected_call"] == source_case("positive")["expected_call"]

    def test_only_the_positive_case_carries_an_expectation(self):
        assert "expected_call" not in spec_case("negative")
        assert "expected_call" not in source_case("negative")

    def test_the_declared_expectation_reconstructs_the_d21_expectation(self):
        """What D21 will actually be handed, rebuilt from the entry rather than from code."""
        expected = ps.fc_expectation(PROBE_VERSION)
        call = spec_case("positive")["expected_call"]
        assert {
            "probe_version": body(TASK_ID)["probe_version"],
            "expected_name": call["name"],
            "expected_arguments": call["arguments"],
        } == expected

    def test_the_case_order_matches_the_source_order(self):
        assert [case["case_kind"] for case in body(TASK_ID)["cases"]] == [
            request["kind"] for request in ps.PROBE_SPECS[PROBE_VERSION]["requests"]
        ]

    def test_the_declared_probe_ids_are_the_ones_d21_requires(self):
        expectation = ps.fc_expectation(PROBE_VERSION)
        built = [
            f"{body(TASK_ID)['probe_version']}:{case['case_name']}"
            for case in body(TASK_ID)["cases"]
        ]
        assert built == [d21.probe_id_for(expectation, suffix) for suffix in d21.PAIR_SUFFIXES]

    def test_a_drifted_payload_would_be_caught(self):
        """The comparison is deep, not a length or a key check."""
        drifted = json.loads(json.dumps(spec_case("positive")["request"]))
        drifted["messages"][0]["content"] += " please"
        assert drifted != source_case("positive")["payload"]


class TestTheTaskIsOneCompleteD21Pair:
    """One pair, complete as a pair. Not the complete L1 parser-dependent set, which is
    larger than this entry and whose completion only a qualification bundle may assert."""

    def test_the_task_declares_the_d21_core_kind(self):
        block = body(TASK_ID)
        assert block["task_kind"] == TASK_KIND
        assert block["parser_dependent"] is True

    def test_the_set_shape_is_the_complete_d21_pair(self):
        assert body(TASK_ID)["set_shape"] == SET_SHAPE

    def test_the_task_kind_does_not_name_the_wider_parser_dependent_set(self):
        block = body(TASK_ID)
        assert "PARSER_DEPENDENT_SET" not in block["task_kind"]
        assert "PARSER_DEPENDENT" not in block["set_shape"]

    def test_there_are_exactly_two_cases(self):
        assert len(body(TASK_ID)["cases"]) == 2

    def test_exactly_one_positive_and_one_negative(self):
        kinds = [case["case_kind"] for case in body(TASK_ID)["cases"]]
        assert sorted(kinds) == sorted(fc.PROBE_KINDS)

    def test_every_case_kind_is_a_known_probe_kind(self):
        for case in body(TASK_ID)["cases"]:
            assert case["case_kind"] in fc.PROBE_KINDS

    def test_the_case_names_are_the_d21_pair_suffixes(self):
        names = [case["case_name"] for case in body(TASK_ID)["cases"]]
        assert sorted(names) == sorted(d21.PAIR_SUFFIXES)

    def test_every_case_carries_an_executable_request(self):
        for case in body(TASK_ID)["cases"]:
            request = case["request"]
            assert request["messages"] and request["tools"]
            assert request["stream"] is False


class TestTheTaskOwnsItsObservationRequirement:
    """The task, not the evaluator, decides what a new observation of it must be."""

    def test_the_task_requires_the_fc_observation_schema(self):
        assert body(TASK_ID)["requires_observation"]["observation_schema"] == "fc_observation"

    def test_the_task_requires_observation_version_two(self):
        required = body(TASK_ID)["requires_observation"]["observation_schema_version"]
        assert required == TASK_OBSERVATION_VERSION == fc.SCHEMA_V2

    def test_the_required_version_is_one_the_evaluator_supports(self):
        required = body(TASK_ID)["requires_observation"]["observation_schema_version"]
        assert required in body(EVALUATOR_ID)["consumes"]["observation_schema_versions"]

    def test_the_task_names_one_version_not_a_range(self):
        """A task that admitted the legacy version would authorize an unjudgeable record."""
        requirement = body(TASK_ID)["requires_observation"]
        assert isinstance(requirement["observation_schema_version"], int)
        assert fc.LEGACY_V1 != requirement["observation_schema_version"]

    def test_the_task_and_the_evaluator_name_the_same_schema(self):
        assert (
            body(TASK_ID)["requires_observation"]["observation_schema"]
            == body(EVALUATOR_ID)["consumes"]["observation_schema"]
        )


class TestNoSpecClaimsQualificationCompleteness:
    """This slice is one pair. Operational binding and L1-set completion are the
    qualification bundle's to derive, per `assessment-contract@v2` H2.3."""

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", FORBIDDEN_CLAIM_TOKENS)
    def test_no_body_carries_a_completeness_or_binding_claim(self, entry_id, token):
        joined = " ".join(walk_strings(body(entry_id))).casefold()
        assert token not in joined

    def test_the_pair_shape_is_still_allowed_to_call_itself_complete(self):
        """The guard bans claims, not the word: the pair really is complete as a pair."""
        assert "COMPLETE" in body(TASK_ID)["set_shape"]

    def test_the_guard_would_see_a_smuggled_claim(self):
        smuggled = {"note": "satisfies operational_binding_confirmed"}
        joined = " ".join(walk_strings(smuggled)).casefold()
        assert any(token in joined for token in FORBIDDEN_CLAIM_TOKENS)


class TestTheTaskCarriesNoPlacementOrState:
    """Placement, plan identity and results are bound elsewhere; a task that stated them
    would be a second answer to a question `QualificationPlanV1` already owns."""

    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_the_forbidden_key_is_absent_anywhere_in_the_body(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_revives_the_qualification_content_flag(self, entry_id):
        assert "qualification_content" not in set(walk_keys(body(entry_id)))

    def test_no_spec_carries_a_binding_ref_of_its_own(self):
        for entry_id in SPEC_FILES:
            for value in walk_strings(body(entry_id)):
                assert not value.startswith(f"{cat.BINDING_SCHEME}:"), (entry_id, value)

    def test_the_guard_would_see_a_nested_forbidden_key(self):
        assert "layer" in set(walk_keys({"a": [{"b": {"layer": "L1"}}]}))


class TestTheEvaluatorDeclarationMatchesD21:
    """Derived from d21's own constants, so adding a failure class there fails here."""

    @staticmethod
    def _declared_failure_classes():
        return {value for name, value in vars(d21).items() if name.startswith("FAIL_")}

    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "D21_FUNCTION_CALLING"

    def test_the_evaluator_is_deterministic_and_needs_no_judge(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["judge_required"] is False

    def test_the_evaluator_declares_itself_runtime_neutral(self):
        assert body(EVALUATOR_ID)["runtime_neutral"] is True

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_evaluator_names_no_runtime(self, token):
        joined = " ".join(walk_strings(body(EVALUATOR_ID))).casefold()
        assert token not in joined

    def test_the_evaluator_supports_exactly_the_two_observation_versions(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert sorted(consumes["observation_schema_versions"]) == sorted(
            EVALUATOR_OBSERVATION_VERSIONS
        )

    def test_the_supported_versions_are_the_ones_fc_observation_defines(self):
        """Derived from the contract module, so a third version cannot arrive unnoticed."""
        declared = {value for name, value in vars(fc).items() if name in ("LEGACY_V1", "SCHEMA_V2")}
        assert set(body(EVALUATOR_ID)["consumes"]["observation_schema_versions"]) == declared

    def test_the_evaluator_really_scores_both_versions(self):
        """Not a claim about the declaration: both versions are run through D21."""
        seen = set()
        for case in ("PASS", "INDETERMINATE"):
            for probe in d21_result(case)["probe_results"]:
                seen.add(probe["schema_version"])
        assert seen == set(EVALUATOR_OBSERVATION_VERSIONS)

    def test_the_evaluator_does_not_weaken_the_task_requirement(self):
        """Being able to read a legacy record is not permission to produce one."""
        consumes = body(EVALUATOR_ID)["consumes"]
        assert fc.LEGACY_V1 in consumes["observation_schema_versions"]
        assert body(TASK_ID)["requires_observation"]["observation_schema_version"] == fc.SCHEMA_V2
        assert "requires_observation" not in set(walk_keys(body(EVALUATOR_ID)))

    def test_the_evaluator_consumes_the_complete_pair(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["set_shape"] == SET_SHAPE
        assert sorted(consumes["probe_kinds"]) == sorted(fc.PROBE_KINDS)

    def test_the_expectation_fields_are_exactly_the_ones_d21_validates(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert tuple(consumes["expectation_fields"]) == d21.EXPECTATION_FIELDS

    def test_the_expectation_is_declared_task_owned(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "TASK"

    def test_the_declared_expectation_shape_is_accepted_by_d21(self):
        """Not a string comparison: the real validator has to accept the declared shape."""
        fields = body(EVALUATOR_ID)["consumes"]["expectation_fields"]
        candidate = {name: ps.fc_expectation(PROBE_VERSION)[name] for name in fields}
        assert d21.validate_expectation(candidate) == candidate

    def test_the_outcome_vocabulary_is_exactly_d21s(self):
        emits = body(EVALUATOR_ID)["emits"]
        assert sorted(emits["outcome"]) == sorted(
            {d21.OUTCOME_PASS, d21.OUTCOME_FAIL, d21.OUTCOME_INDETERMINATE}
        )

    def test_the_failure_vocabulary_is_exactly_d21s(self):
        emits = body(EVALUATOR_ID)["emits"]
        assert sorted(emits["failure_class"]) == sorted(self._declared_failure_classes())

    def test_the_indeterminate_vocabulary_is_exactly_d21s(self):
        emits = body(EVALUATOR_ID)["emits"]
        assert emits["indeterminate_reason"] == [d21.REASON_INSUFFICIENT_EVIDENCE]

    # D21's criterion labels that name a rule and nothing else. `finish_reason`,
    # `expected_call` and `expected_arguments` are excluded on purpose: they are also an
    # observation field and two expectation field names, so their presence proves nothing.
    RULE_ONLY_CRITERIA = ("structured_tool_call", "no_pseudo_call", "no_tool_call", "answer_present")

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_declaration_copies_no_evaluator_criterion(self, criterion):
        assert criterion not in " ".join(walk_strings(body(EVALUATOR_ID)))

    @pytest.mark.parametrize("criterion", RULE_ONLY_CRITERIA)
    def test_the_criterion_really_is_one_d21_emits(self, criterion):
        """Otherwise the check above would be excluding strings D21 never produces."""
        source = pathlib.Path(d21.__file__).read_text(encoding="utf-8")
        assert f'_finding("{criterion}"' in source

    def test_the_declaration_carries_no_rule_structure(self):
        keys = set(walk_keys(body(EVALUATOR_ID)))
        assert not keys & {"criteria", "rules", "findings", "logic", "scoring"}


class TestRealD21OutputsSatisfyTheResultDeclaration:
    """Produced by `evaluate_probe_set`, not written by hand, so the contract is measured
    against what the evaluator does rather than against what this file assumes."""

    @pytest.mark.parametrize("case", ["PASS", "FAIL", "INDETERMINATE"])
    def test_the_representative_outcome_is_the_one_intended(self, case):
        assert d21_result(case)["outcome"] == case

    @pytest.mark.parametrize("case", ["PASS", "FAIL"])
    def test_pass_and_fail_come_from_v2_observations_throughout(self, case):
        """The two outcomes this task can actually produce, at the version it requires."""
        versions = {probe["schema_version"] for probe in d21_result(case)["probe_results"]}
        assert versions == {TASK_OBSERVATION_VERSION}

    def test_the_indeterminate_case_is_a_legacy_v1_record(self):
        positive = d21_observations("INDETERMINATE")[0]
        assert positive["schema_version"] == fc.LEGACY_V1
        assert positive["call_detail_available"] is False

    def test_the_indeterminate_case_is_not_a_valid_observation_for_this_task(self):
        """It proves the evaluator's generic reach, never that this task may produce one."""
        positive = d21_observations("INDETERMINATE")[0]
        required = body(TASK_ID)["requires_observation"]["observation_schema_version"]
        assert positive["schema_version"] != required
        assert d21_result("INDETERMINATE")["indeterminate_reason"] == (
            d21.REASON_INSUFFICIENT_EVIDENCE
        )

    @pytest.mark.parametrize("case", ["PASS", "FAIL", "INDETERMINATE"])
    def test_the_representative_result_satisfies_the_declaration(self, case):
        assert validate_against_result_declaration(d21_result(case)) == []

    def test_the_declaration_is_closed(self):
        assert body(RESULT_ID)["closed"] is True

    def test_the_authoritative_field_is_the_outcome(self):
        assert body(RESULT_ID)["authoritative_outcome_field"] == "outcome"

    def test_the_declared_result_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert declared == set(d21_result("PASS"))

    def test_the_declared_probe_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["probe_result_fields"]}
        assert declared == set(d21_result("PASS")["probe_results"][0])

    def test_the_declared_finding_fields_are_exactly_what_the_evaluator_emits(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert declared == set(d21_result("PASS")["probe_results"][0]["findings"][0])

    def test_the_conditional_failure_class_is_null_on_a_pass(self):
        assert d21_result("PASS")["failure_class"] is None

    def test_the_conditional_reason_is_null_unless_indeterminate(self):
        assert d21_result("FAIL")["indeterminate_reason"] is None
        assert d21_result("INDETERMINATE")["indeterminate_reason"] == (
            d21.REASON_INSUFFICIENT_EVIDENCE
        )

    @pytest.mark.parametrize(
        "name,nullable",
        [
            ("outcome", False),
            ("failure_class", True),
            ("secondary_failure_classes", False),
            ("indeterminate_reason", True),
            ("probe_results", False),
        ],
    )
    def test_nullability_is_declared_per_field(self, name, nullable):
        declared = {entry["name"]: entry for entry in body(RESULT_ID)["fields"]}
        assert declared[name]["nullable"] is nullable

    def test_a_conditional_field_out_of_condition_is_refused(self):
        """The presence rule is enforced, not decorative."""
        broken = d21_result("PASS")
        broken["failure_class"] = d21.FAIL_PARSER
        errors = validate_against_result_declaration(broken)
        assert any("outcome is PASS" in error for error in errors)

    def test_an_undeclared_field_is_refused(self):
        broken = d21_result("PASS")
        broken["confidence"] = 0.9
        assert any("confidence" in error for error in validate_against_result_declaration(broken))

    def test_a_value_outside_the_enum_is_refused(self):
        broken = d21_result("PASS")
        broken["outcome"] = "PROBABLY_PASS"
        assert any("outside the declared enum" in e for e in validate_against_result_declaration(broken))


class TestAScorerRowCannotMasqueradeAsTheResult:
    """The whole reason `score_fc_probe` carries no verdict: one authority, not two."""

    @staticmethod
    def _scorer_row():
        request = {"name": "prefill", "kind": "prefill"}
        return ps.score_prefill_probe("PROBE-3-v1", request, FakePrefillResult())

    def test_the_scorer_row_really_carries_a_verdict(self):
        assert self._scorer_row()["verdict"] in (d21.OUTCOME_PASS, d21.OUTCOME_FAIL)

    def test_the_scorer_row_is_refused_by_the_result_declaration(self):
        assert validate_against_result_declaration(self._scorer_row()) != []

    def test_the_verdict_is_named_among_the_undeclared_fields(self):
        errors = validate_against_result_declaration(self._scorer_row())
        assert any("undeclared field(s)" in error and "verdict" in error for error in errors)

    def test_the_declaration_says_where_a_verdict_is_refused(self):
        refusal = body(RESULT_ID)["second_authority_refused"]
        assert refusal["field"] == "verdict"
        assert sorted(refusal["refused_at"]) == ["probe_result", "result"]

    def test_the_declaration_admits_the_per_criterion_verdict_only_inside_a_finding(self):
        refusal = body(RESULT_ID)["second_authority_refused"]
        assert refusal["admitted_at"] == ["finding"]
        declared = {entry["name"] for entry in body(RESULT_ID)["finding_fields"]}
        assert "verdict" in declared
        for group in ("fields", "probe_result_fields"):
            assert "verdict" not in {entry["name"] for entry in body(RESULT_ID)[group]}

    def test_the_fc_scorer_row_still_carries_no_verdict_at_all(self):
        """The invariant the FC scorer already holds; a regression there lands here."""
        row = ps.score_fc_probe(
            PROBE_VERSION, {"name": "fc-positive", "kind": "positive"}, FakePrefillResult()
        )
        assert "verdict" not in row


class TestTheThreeEntriesAuthorAndResolve:
    """A temporary migrated ledger, the real authoring path, and the real pre-start gate."""

    OPERATION = "ap5a1-author"
    STAMP = "2026-08-03T09:00:00+00:00"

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
        assert [result.authored for result in authored.values()] == [True, True, True]

    def test_the_task_is_authorized_by_the_operator_sentinel(self, db):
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
        entry = authored[entry_id].entry
        with cx.read_session(db) as conn:
            row = conn.execute(
                "SELECT event_class FROM events WHERE event_digest = ?", (entry.frozen_digest,)
            ).fetchone()
        assert row is not None
        assert row["event_class"] == ev.CLASS_SPECIFICATION_AUTHORIZED

    @pytest.mark.parametrize("entry_id", [EVALUATOR_ID, RESULT_ID])
    def test_a_chained_entry_resolves_under_the_strict_default(self, db, entry_id):
        """No sentinel opt-in: the evaluator and schema are reachable by a production caller."""
        authored, _chain = self._author_all(db)
        with cx.read_session(db) as conn:
            entry = cat.resolve_binding(conn, authored[entry_id].entry.binding_ref)
            assert cat.read_body(conn, entry) == body(entry_id)

    def test_the_task_resolves_only_with_the_sentinel_opt_in(self, db):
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

    @pytest.mark.parametrize(
        "entry_id,kind",
        [
            (TASK_ID, cat.ENTRY_KIND_CATALOG),
            (EVALUATOR_ID, cat.ENTRY_KIND_CATALOG),
            (RESULT_ID, cat.ENTRY_KIND_RESULT_SCHEMA),
        ],
    )
    def test_the_entry_kind_survives_the_round_trip(self, db, entry_id, kind):
        authored, _chain = self._author_all(db)
        assert authored[entry_id].entry.entry_kind == kind

    def test_the_ledger_holds_exactly_the_three_events(self, db):
        self._author_all(db)
        with cx.read_session(db) as conn:
            entries = cat.list_entries(conn)
        assert sorted(entry.catalog_entry_id for entry in entries) == sorted(SPEC_FILES)


class TestReAuthoringIsANoOpAndDriftIsRefused:
    OPERATION = "ap5a1-reauthor"
    STAMP = "2026-08-03T09:00:00+00:00"

    def _author(self, db, *, entry_id=TASK_ID, content=None, operation_id="op-1"):
        return cat.author_entry(
            db,
            catalog_entry_id=entry_id,
            entry_version="v1",
            entry_kind=cat.ENTRY_KIND_CATALOG,
            body=body(entry_id) if content is None else content,
            authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
            operation_id=operation_id,
            recorded_at=self.STAMP,
        )

    def test_re_authoring_identical_content_is_a_reported_no_op(self, db):
        first = self._author(db)
        again = self._author(db, operation_id="op-2-entirely-different")
        assert first.authored is True
        assert again.authored is False
        assert again.entry.frozen_digest == first.entry.frozen_digest

    def test_the_no_op_appends_no_second_event(self, db):
        self._author(db)
        self._author(db, operation_id="op-2")
        with cx.read_session(db) as conn:
            assert len(cat.list_entries(conn)) == 1

    def test_changed_content_under_the_same_version_is_refused(self, db):
        self._author(db)
        drifted = json.loads(json.dumps(body(TASK_ID)))
        drifted["cases"][0]["request"]["temperature"] = 0.7
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, content=drifted, operation_id="op-3")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT

    def test_a_reordered_case_list_is_also_a_conflict(self, db):
        """Order is content here: the pair's positive/negative identity rides on it."""
        self._author(db)
        reordered = json.loads(json.dumps(body(TASK_ID)))
        reordered["cases"].reverse()
        with pytest.raises(cat.CatalogError) as refused:
            self._author(db, content=reordered, operation_id="op-4")
        assert refused.value.code == cat.CATALOG_VERSION_CONFLICT


class TestTheDemoSpecsAreUntouched:
    """They are mechanism fixtures. This slice adds qualification content beside them."""

    @pytest.mark.parametrize("name", sorted(DEMO_SPEC_DIGESTS))
    def test_the_demo_spec_is_byte_for_byte_unchanged(self, name):
        raw = (SPEC_DIR / name).read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(raw).hexdigest() == DEMO_SPEC_DIGESTS[name]

    def test_the_demo_flag_is_not_adopted_by_the_new_entries(self):
        demo = json.loads((SPEC_DIR / "scenario-demo-fc.v1.json").read_text(encoding="utf-8"))
        assert demo["body"]["qualification_content"] is False
        for entry_id in SPEC_FILES:
            assert "qualification_content" not in set(walk_keys(body(entry_id)))


class TestEveryAuthoringSpecIsUniquelyIdentified:
    """The directory is not frozen -- a later AP adds entries to it. What must hold is that
    no two spec files claim the same `entry_id@version`: the catalog refuses the second one
    at author time with `CATALOG_VERSION_CONFLICT`, and a collision discovered there is a
    collision discovered too late.
    """

    @staticmethod
    def _specs():
        return {path: cat.load_spec(path) for path in sorted(SPEC_DIR.glob("*.json"))}

    def test_the_directory_holds_specs_at_all(self):
        assert len(self._specs()) >= len(SPEC_FILES)

    def test_every_spec_file_loads_through_the_production_reader(self):
        for path, loaded in self._specs().items():
            assert isinstance(loaded, dict), path.name

    def test_no_two_specs_claim_the_same_identity_and_version(self):
        seen = {}
        for path, loaded in self._specs().items():
            key = (loaded["catalog_entry_id"], loaded["entry_version"])
            assert key not in seen, f"{path.name} collides with {seen.get(key)} on {key}"
            seen[key] = path.name
        assert len(seen) == len(self._specs())

    def test_every_spec_declares_a_kind_the_catalog_admits(self):
        for path, loaded in self._specs().items():
            assert loaded["entry_kind"] in cat.ENTRY_KINDS, path.name

    def test_this_slices_entries_are_among_them(self):
        identities = {
            (loaded["catalog_entry_id"], loaded["entry_version"])
            for loaded in self._specs().values()
        }
        assert {(entry_id, "v1") for entry_id in SPEC_FILES} <= identities


class TestTheGateMappingStaysComplete:
    def test_this_file_is_mapped_to_the_contract_gate(self):
        assert gates.gate_of(GATE_FILE) == gates.GATE_CONTRACT

    def test_this_file_is_selected_by_the_contract_gate(self):
        assert f"{gates.TEST_ROOT}/{GATE_FILE}" in gates.files(gates.GATE_CONTRACT)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
