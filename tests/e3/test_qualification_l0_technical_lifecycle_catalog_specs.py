# ---
# Header_Standard: "V1.4"
# Title: "Qualification L0 Technical Lifecycle Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL0TechnicalLifecycleCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l0_technical_lifecycle_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The two lifecycle tasks, their shared evaluator and result schema: expectations consumed
#   verbatim, vocabularies held equal to the contract module, the manifest expectation taken
#   by reference only, the evaluator-rooted authority chain, catalog identity uniqueness, and
#   digest guards over every prior AP-5a artifact plus client and driver.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l0-technical-lifecycle-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L0TechnicalLifecycleV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""Two tasks share one evaluator, so the chain is evaluator-rooted -- the same shape AP-5a2a
used and for the same reason: rooting on either task would make the other's evaluator authority
arbitrary.

The clean-restart entry is the one to watch. It needs the manifest's model, image, profile and
parser to judge its restart startup, and it must take all of them by reference: a single
concrete value in that body would bind every future subject to one run.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as sb
from Gepetto.E3.llmac.contracts import l0_technical_lifecycle_v1 as tl
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
SPEC_DIR = LLMAC_DIR / "catalog_specs"

STREAMING_ID = "qualification-l0-minimum-streaming"
RESTART_ID = "qualification-l0-clean-restart"
EVALUATOR_ID = "qualification-evaluator-l0-technical-lifecycle"
RESULT_ID = "qualification-result-l0-technical-lifecycle"
STARTUP_TASK_ID = "qualification-l0-startup-binding"

TASK_IDS = (STREAMING_ID, RESTART_ID)
SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json"
    for entry_id in (STREAMING_ID, RESTART_ID, EVALUATOR_ID, RESULT_ID)
}
TASK_KIND_OF = {STREAMING_ID: tl.TASK_MINIMUM_STREAMING, RESTART_ID: tl.TASK_CLEAN_RESTART}

GATE_FILES = (
    "test_l0_technical_lifecycle_v1_contract.py",
    "test_qualification_l0_technical_lifecycle_catalog_specs.py",
)

# Every prior AP-5a artifact, plus the two run-machinery modules this AP may not touch.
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
    "qualification-l1-tool-error-recovery.v1.json":
        "f3a499149fa114e1ac482daa8cc8fa0fdddbfb760962b50a7e8a3436ca4e7364",
    "qualification-evaluator-tool-error-recovery.v1.json":
        "17c20bfc0064b529f23646f828b7fc303afa48905902c5b3aaccc5ed40c70158",
    "qualification-result-tool-error-recovery.v1.json":
        "45e1c1c194c20d686bb4ce7e51986286dd9d46d072c8dfafe87e3060d6b67e62",
    "qualification-l0-startup-binding.v1.json":
        "1e82880245b533606b273f65cfc330457384eee1aa436ebb5d4d5c6bdef20987",
    "qualification-evaluator-l0-startup-binding.v1.json":
        "39d7bd8404bc8c290cdd987276ab7648b72145b60ca94c0e4b7cdf6594ab4e76",
    "qualification-result-l0-startup-binding.v1.json":
        "ee8cddae73b8578b441d94160c46df39e8486b4c32d90a455b976d964b571858",
}

PRIOR_MODULE_DIGESTS = {
    "validity.py": "870e96ac188e4a2206fc305522ab98eac94d2ed73dcff4dccc5857bf248e9279",
    "d21.py": "7271e81b3cbfacc73d4354dbe126f418578ab9c55fa3d30b462ec02263c6dac4",
    "probe_specs.py": "bbda53e88a95c83155365b6adb9e051262539ac74156f78d32c257005cc68f26",
    "client.py": "1b682b05a4d7e6f74a9f7dfd59adf6b467b8cf7ef430bb9ec59f8ef3dd51ce0a",
    "driver.py": "cdc1ef91b8f989e0e4c25753d4c7f14faa7acf71f89113aafd9554228240143d",
    "contracts/fc_observation_v1.py":
        "c1c6cf803f1ce02f5a0211369a7ea9c3139feee17239a193b58f5eb170bd87a0",
    "contracts/response_observation_v1.py":
        "f3c3da7a0c069ea937d827109b11967ebbb88572927fc7315e9ac1d1ba45ddd7",
    "contracts/interaction_observation_v1.py":
        "9b5591ec7271902a7bcc4a217f347c4bb1774704439c5356baa324c167f2c6b9",
    "contracts/l0_startup_binding_v1.py":
        "68e0e0e18dcb002a3c202a0c190cb04a2ad6f5cb2deab147d1f393ed34d42291",
    "l1_sentinels.py": "cb064d6c3852f4bf9b3f8143d7e3b0e86980e24aeae010a8829db8bb1c0618b7",
    "l1_tool_error_recovery.py":
        "98598c9c7f47f9592d801ab22ddccca4a7b5305a9f43929ac34887f012cf312e",
}

# Concrete per-run values a reusable task may never carry.
PER_RUN_VALUE_KEYS = (
    "expected_model_id",
    "expected_backend",
    "expected_parser",
    "expected_parser_mode",
    "expected_plugin_artifact_digest",
    "expected_plugin_load_path",
    "image_digest",
    "startup_profile_hash",
    "rendered_launch_ref",
    "model_revision",
    "device_id",
    "endpoint_reference",
)

FORBIDDEN_TASK_KEYS = (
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


def declared_expectation(task_id):
    """The catalog's own `expectation` block, verbatim. No adapter, no reshaping."""
    return body(task_id)["expectation"]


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


def _findings(kind=tl.TASK_MINIMUM_STREAMING, upto=None, last=tl.OUTCOME_PASS):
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


def _result(kind=tl.TASK_MINIMUM_STREAMING, **overrides):
    block = {
        "task_kind": kind,
        "outcome": tl.OUTCOME_PASS,
        "failure_class": None,
        "secondary_failure_classes": [],
        "findings": _findings(kind),
    }
    block.update(overrides)
    return block


def _failed(kind=tl.TASK_MINIMUM_STREAMING, failure_class=tl.FAIL_STREAMING, **overrides):
    block = _result(
        kind,
        outcome=tl.OUTCOME_FAIL,
        failure_class=failure_class,
        findings=_findings(kind, upto=3, last=tl.OUTCOME_FAIL),
    )
    block.update(overrides)
    return block


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


class TestTheFourSpecsLoad:
    def test_exactly_four_entries_are_declared(self):
        assert len(SPEC_FILES) == 4

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_the_spec_loads_through_the_production_reader(self, entry_id):
        assert SPEC_FILES[entry_id].is_file()
        assert isinstance(spec(entry_id), dict)

    @pytest.mark.parametrize(
        "entry_id,kind",
        [
            (STREAMING_ID, cat.ENTRY_KIND_CATALOG),
            (RESTART_ID, cat.ENTRY_KIND_CATALOG),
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
            (STREAMING_ID, "TASK"),
            (RESTART_ID, "TASK"),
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


class TestTheTasksDeclareTheProtocol:
    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_kind_is_one_the_contract_supports(self, task_id):
        assert body(task_id)["task_kind"] == TASK_KIND_OF[task_id]
        assert body(task_id)["task_kind"] in tl.TASK_KINDS

    def test_the_two_tasks_name_different_kinds(self):
        assert body(STREAMING_ID)["task_kind"] != body(RESTART_ID)["task_kind"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_requires_the_lifecycle_observation_contract(self, task_id):
        requirement = body(task_id)["requires_observation"]
        assert requirement["observation_schema"] == "l0_technical_lifecycle_observation"
        assert requirement["observation_schema_version"] == tl.SCHEMA_V1

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_owns_its_protocol_expectation(self, task_id):
        assert body(task_id)["expectation_owner"] == "TASK"

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_request_is_a_deterministic_streamed_no_tool_call(self, task_id):
        request = body(task_id)["request"]
        assert request["stream"] is True
        assert request["temperature"] == 0.0
        assert "tools" not in request
        assert "tool_choice" not in request
        assert request["messages"][0]["role"] == "user"

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_expectation_carries_exactly_the_contract_field_set(self, task_id):
        assert sorted(declared_expectation(task_id)) == sorted(tl.EXPECTATION_FIELDS)

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_catalog_block_passes_unchanged_into_validate_expectation(self, task_id):
        declared = declared_expectation(task_id)
        assert tl.validate_expectation(declared) == declared
        assert declared == body(task_id)["expectation"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_expectation_names_its_own_task(self, task_id):
        assert declared_expectation(task_id)["task_kind"] == body(task_id)["task_kind"]

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_protocol_is_the_one_the_ap_fixes(self, task_id):
        declared = declared_expectation(task_id)
        assert declared["expected_stream"] is True
        assert declared["expected_tool_offered"] is False
        assert declared["expected_min_content_deltas"] >= 1
        assert declared["expected_terminal_event"] is True
        assert declared["expected_non_empty_content"] is True
        assert declared["expected_finish_reason"] == "stop"

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_declared_stream_flag_matches_the_request(self, task_id):
        assert declared_expectation(task_id)["expected_stream"] == body(task_id)["request"]["stream"]

    def test_the_restart_task_declares_its_lifecycle_sequence(self):
        assert body(RESTART_ID)["sequence"] == [
            "initial_stop",
            "restart_startup",
            "restart_streaming",
            "final_stop",
        ]

    def test_the_streaming_task_declares_no_lifecycle_sequence(self):
        assert "sequence" not in body(STREAMING_ID)


class TestTheManifestExpectationIsTakenByReference:
    def test_the_restart_task_names_the_manifest_as_the_owner(self):
        block = body(RESTART_ID)["manifest_expectation"]
        assert block["owner"] == "RUN_MANIFEST"
        assert block["contract"] == "l0_startup_binding"

    def test_it_points_at_the_existing_startup_entry(self):
        block = body(RESTART_ID)["manifest_expectation"]
        assert block["same_as_entry"] == STARTUP_TASK_ID
        assert (SPEC_DIR / f"{STARTUP_TASK_ID}.v1.json").is_file()

    def test_the_referenced_entry_really_declares_that_owner(self):
        referenced = cat.load_spec(SPEC_DIR / f"{STARTUP_TASK_ID}.v1.json")["body"]
        assert referenced["expectation_owner"] == "RUN_MANIFEST"

    def test_the_streaming_task_needs_no_manifest_expectation(self):
        assert "manifest_expectation" not in body(STREAMING_ID)

    def test_the_reference_says_why_the_values_are_not_copied(self):
        reason = body(RESTART_ID)["manifest_expectation"]["reason"]
        assert "consumed by reference, never copied" in reason
        assert "bind every subject to one run" in reason

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("key", PER_RUN_VALUE_KEYS)
    def test_no_concrete_manifest_binding_enters_either_task(self, task_id, key):
        assert key not in set(walk_keys(body(task_id)))

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_no_placement_plan_or_state_key_appears(self, task_id, key):
        assert key not in set(walk_keys(body(task_id)))

    @pytest.mark.parametrize("task_id", TASK_IDS)
    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_neither_task_names_a_runtime(self, task_id, token):
        assert token not in " ".join(walk_strings(body(task_id))).casefold()

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_neither_task_names_a_digest_shaped_literal(self, task_id):
        for value in walk_strings(body(task_id)):
            assert not value.startswith("sha256:"), value
            assert len(value) != 64 or not all(c in "0123456789abcdef" for c in value), value

    @pytest.mark.parametrize("task_id", TASK_IDS)
    def test_the_task_declares_no_startup_expectation_field(self, task_id):
        keys = set(walk_keys(body(task_id)))
        assert not keys & set(sb.EXPECTATION_FIELDS)


class TestTheEvaluatorDeclarationMatchesTheContract:
    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L0_TECHNICAL_LIFECYCLE"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_evaluator_names_no_runtime(self, token):
        assert token not in " ".join(walk_strings(body(EVALUATOR_ID))).casefold()

    def test_the_declared_task_kinds_are_exactly_the_supported_ones(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(tl.TASK_KINDS)

    def test_the_declared_task_kinds_are_the_ones_the_tasks_name(self):
        assert sorted(body(EVALUATOR_ID)["consumes"]["task_kinds"]) == sorted(
            body(task_id)["task_kind"] for task_id in TASK_IDS
        )

    def test_the_observation_schema_is_the_one_the_contract_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "l0_technical_lifecycle_observation"
        assert consumes["observation_schema_versions"] == [tl.SCHEMA_V1]

    def test_the_expectation_owner_is_the_task(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "TASK"

    def test_the_expectation_fields_are_exactly_the_ones_the_contract_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == tl.EXPECTATION_FIELDS

    @pytest.mark.parametrize("kind", tl.TASK_KINDS)
    def test_the_declared_observation_fields_match_the_discriminated_contract(self, kind):
        declared = body(EVALUATOR_ID)["consumes"]["observation_fields_by_task"][kind]
        expected = [name for name in tl.OBSERVATION_FIELDS_BY_TASK[kind] if name != tl.SCHEMA_FIELD]
        assert declared == expected

    def test_the_nested_contracts_are_named(self):
        nested = body(EVALUATOR_ID)["consumes"]["nested_contracts"]
        assert nested["response"] == "response_observation_v1"
        assert nested["restart_startup_observation"] == "l0_startup_binding_v1"

    def test_the_manifest_expectation_applies_only_to_the_restart_task(self):
        block = body(EVALUATOR_ID)["consumes"]["manifest_expectation"]
        assert block["applies_to_task_kinds"] == [tl.TASK_CLEAN_RESTART]
        assert block["owner"] == "RUN_MANIFEST"

    def test_the_manifest_expectation_fields_are_the_startup_contract_s(self):
        block = body(EVALUATOR_ID)["consumes"]["manifest_expectation"]
        assert tuple(block["expectation_fields"]) == sb.EXPECTATION_FIELDS
        assert block["contract"] == "l0_startup_binding_v1"

    def test_the_declared_result_fields_are_exactly_the_contract_s(self):
        assert tuple(body(EVALUATOR_ID)["emits"]["result_fields"]) == tl.RESULT_FIELDS

    def test_the_outcome_vocabulary_is_exactly_the_contract_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["outcome"]) == sorted(tl.OUTCOMES)

    def test_the_failure_vocabulary_is_exactly_the_four_task_classes(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["failure_class"]) == sorted(
            tl.TASK_FAILURE_CLASSES
        )

    @pytest.mark.parametrize("kind", tl.TASK_KINDS)
    def test_the_declared_criteria_match_the_contract_per_task(self, kind):
        assert tuple(body(EVALUATOR_ID)["emits"]["criteria_by_task"][kind]) == (
            tl.CRITERIA_BY_TASK[kind]
        )

    def test_the_evaluator_declares_no_indeterminate_outcome(self):
        assert "INDETERMINATE" not in body(EVALUATOR_ID)["emits"]["outcome"]

    def test_the_never_emits_block_matches_the_contract_s_forbidden_set(self):
        assert tuple(body(EVALUATOR_ID)["never_emits"]["fields"]) == tl.FORBIDDEN_RESULT_FIELDS

    def test_the_outside_this_outcome_block_names_the_defect_classes(self):
        block = body(EVALUATOR_ID)["outside_this_outcome"]
        for name in ("HARNESS_DEFECT", "BINDING_DEFECT", "IDENTITY_DEFECT", "MALFORMED_EVIDENCE"):
            assert name in block["defect_classes"]
        assert "attributing our defect to it" in block["reason"].replace("attribute", "attributing")

    def test_no_defect_class_leaks_into_the_emitted_failure_vocabulary(self):
        outside = set(body(EVALUATOR_ID)["outside_this_outcome"]["defect_classes"])
        assert not outside & set(body(EVALUATOR_ID)["emits"]["failure_class"])


class TestTheRestartStartupDependency:
    """One owner for startup validity: AP-6a produces it, AP-6b consumes it, nobody repeats it."""

    def test_the_dependency_applies_only_to_the_restart_task(self):
        block = body(EVALUATOR_ID)["restart_startup_dependency"]
        assert block["applies_to_task_kinds"] == [tl.TASK_CLEAN_RESTART]

    def test_the_requirement_is_the_contract_s_declared_token(self):
        assert body(EVALUATOR_ID)["restart_startup_dependency"]["requirement"] == (
            tl.RESTART_SCORING_PRECONDITION
        )

    def test_the_producer_is_ap6a(self):
        assert body(EVALUATOR_ID)["restart_startup_dependency"]["producer_owner"] == "AP-6a"

    def test_the_consumer_is_ap6b(self):
        assert body(EVALUATOR_ID)["restart_startup_dependency"]["consumer_owner"] == "AP-6b"

    def test_the_input_is_the_nested_observation_and_the_manifest_expectation(self):
        block = body(EVALUATOR_ID)["restart_startup_dependency"]["input"]
        assert block["observation"] == "restart_startup_observation"
        assert block["observation"] in tl.CLEAN_RESTART_FIELDS
        assert block["expectation_owner"] == "RUN_MANIFEST"
        assert block["expectation_contract"] == "l0_startup_binding_v1"

    def test_the_produced_contract_is_the_existing_startup_result(self):
        block = body(EVALUATOR_ID)["restart_startup_dependency"]
        assert block["produced_contract"] == "l0_startup_binding_v1.validate_result"
        assert callable(sb.validate_result)

    def test_the_requirement_names_a_valid_run(self):
        reason = body(EVALUATOR_ID)["restart_startup_dependency"]["reason"]
        assert "run_validity is VALID" in reason
        assert "VALID" in sb.__dict__.get("RUN_VALIDITY", ("VALID",))

    def test_ap6b_may_not_reimplement_startup_validity(self):
        block = body(EVALUATOR_ID)["restart_startup_dependency"]
        assert "must not duplicate or reimplement startup validity" in block["consumer_rule"]
        assert "exactly one owner" in block["reason"]

    def test_this_contract_owns_no_startup_validity_vocabulary(self):
        """The consumer rule, held against the module: nothing here decides validity."""
        for name in ("RUN_VALIDITY", "INVALID_REASONS", "validate_startup_result"):
            assert not hasattr(tl, name), name

    def test_the_findings_order_is_declared_first_failure(self):
        block = body(EVALUATOR_ID)["findings_order"]
        assert block["ordered_first_failure"] is True
        assert block["sequence_source"] == "emits.criteria_by_task"
        assert "stops at the first failing one" in block["reason"]

    def test_the_decision_function_is_unimplemented_and_ap6b_owned(self):
        block = body(EVALUATOR_ID)["decision_function"]
        assert block["implemented"] is False
        assert block["owner"] == "AP-6b"

    def test_lifecycle_execution_stays_ap7_owned(self):
        assert body(EVALUATOR_ID)["decision_function"]["lifecycle_execution_owner"] == "AP-7"

    def test_no_lifecycle_evaluator_module_exists(self):
        for name in ("l0_technical_lifecycle.py", "lifecycle.py", "streaming.py"):
            assert not (LLMAC_DIR / name).exists(), name

    def test_the_contract_module_exposes_no_decision(self):
        for name in ("evaluate", "decide", "score"):
            assert not hasattr(tl, name), name


class TestTheResultSchemaMatchesTheContract:
    def test_the_declaration_is_closed_and_discriminated(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["discriminator"] == "task_kind"
        assert block["authoritative_outcome_field"] == "outcome"

    def test_the_declared_fields_are_exactly_the_contract_s(self):
        declared = [entry["name"] for entry in body(RESULT_ID)["fields"]]
        assert tuple(declared) == tl.RESULT_FIELDS

    def test_the_declared_finding_fields_are_exactly_the_contract_s(self):
        declared = [entry["name"] for entry in body(RESULT_ID)["finding_fields"]]
        assert tuple(declared) == tl.FINDING_FIELDS

    def test_the_declared_task_enum_is_the_contract_s(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "task_kind")
        assert sorted(field["values"]) == sorted(tl.TASK_KINDS)

    def test_the_declared_outcome_enum_is_the_contract_s(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "outcome")
        assert sorted(field["values"]) == sorted(tl.OUTCOMES)

    @pytest.mark.parametrize("name", ["failure_class", "secondary_failure_classes"])
    def test_the_declared_failure_enums_are_the_four_task_classes(self, name):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == name)
        assert sorted(field["values"]) == sorted(tl.TASK_FAILURE_CLASSES)

    @pytest.mark.parametrize("kind", tl.TASK_KINDS)
    def test_the_declared_criteria_are_discriminated_by_task(self, kind):
        field = next(e for e in body(RESULT_ID)["finding_fields"] if e["name"] == "criterion")
        assert tuple(field["values_by_task"][kind]) == tl.CRITERIA_BY_TASK[kind]

    def test_the_primary_class_rules_are_declared(self):
        rules = body(RESULT_ID)["primary_class_rules"]
        assert rules["pass_carries_none"] is True
        assert rules["fail_carries_exactly_one"] is True
        assert rules["primary_excluded_from_secondary"] is True

    def test_the_declared_rules_match_what_the_validator_enforces(self):
        """Declaration held against behaviour, not against another declaration."""
        assert tl.validate_result(_result())
        with pytest.raises(tl.L0TechnicalLifecycleError, match="names failure class"):
            tl.validate_result(_result(failure_class=tl.FAIL_STREAMING))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="names no primary failure class"):
            tl.validate_result(_result(outcome=tl.OUTCOME_FAIL))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="repeats its primary class"):
            tl.validate_result(
                _failed(failure_class=tl.FAIL_TIMEOUT, secondary_failure_classes=[tl.FAIL_TIMEOUT])
            )

    def test_the_declared_sequence_rules_match_what_the_validator_enforces(self):
        rules = body(RESULT_ID)["finding_sequence_rules"]
        assert rules["ordered_first_failure"] is True
        assert rules["criterion_to_failure_class_mapping"] is False
        with pytest.raises(tl.L0TechnicalLifecycleError, match="records no finding at all"):
            tl.validate_result(_result(findings=[]))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="pass is only known"):
            tl.validate_result(_result(findings=_findings(upto=2)))
        with pytest.raises(tl.L0TechnicalLifecycleError, match="not an ordered prefix"):
            tl.validate_result(_result(findings=list(reversed(_findings()))))
        assert tl.validate_result(_failed())

    @pytest.mark.parametrize(
        "flag",
        [
            "non_empty",
            "criterion_appears_at_most_once",
            "ordered_prefix_of_task_criteria",
            "pass_requires_complete_sequence",
            "pass_requires_all_verdicts_pass",
            "fail_requires_final_verdict_fail",
            "fail_requires_preceding_verdicts_pass",
            "no_finding_after_first_failure",
        ],
    )
    def test_every_declared_sequence_invariant_is_asserted_true(self, flag):
        assert body(RESULT_ID)["finding_sequence_rules"][flag] is True

    def test_the_sequence_rules_point_at_the_declared_criteria(self):
        rules = body(RESULT_ID)["finding_sequence_rules"]
        assert rules["sequence_source"] == "finding_fields.criterion.values_by_task"
        field = next(e for e in body(RESULT_ID)["finding_fields"] if e["name"] == "criterion")
        assert set(field["values_by_task"]) == set(tl.TASK_KINDS)

    def test_the_declared_forbidden_fields_are_the_contract_s(self):
        assert tuple(body(RESULT_ID)["forbidden_fields"]["names"]) == tl.FORBIDDEN_RESULT_FIELDS

    def test_the_forbidden_declaration_says_why(self):
        reason = body(RESULT_ID)["forbidden_fields"]["reason"]
        assert "second authority" in reason

    def test_the_schema_records_that_defects_are_outside_this_outcome(self):
        reason = body(RESULT_ID)["outside_this_outcome"]["reason"]
        assert "never a value of failure_class" in reason

    def test_the_schema_records_why_there_is_no_indeterminate(self):
        reason = body(RESULT_ID)["no_indeterminate"]["reason"]
        assert "refused at validation, never scored" in reason
        assert "indeterminate_reason" not in {e["name"] for e in body(RESULT_ID)["fields"]}

    def test_no_declared_field_is_also_forbidden(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert not declared & set(body(RESULT_ID)["forbidden_fields"]["names"])


class TestNoSpecClaimsValidityOrQualification:
    FORBIDDEN_CLAIM_TOKENS = (
        "run_validity",
        "operational_binding",
        "qualification_evidence_complete",
        "candidate_attribution",
        "parser_evidence_path",
    )

    # Three blocks name a claim for a reason other than making it: two enumerate what is
    # REFUSED, and the dependency block describes the startup decision this evaluator
    # CONSUMES rather than produces.
    DECLARATION_BLOCKS = ("never_emits", "forbidden_fields", "restart_startup_dependency")

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", FORBIDDEN_CLAIM_TOKENS)
    def test_no_body_asserts_such_a_claim(self, entry_id, token):
        block = json.loads(json.dumps(body(entry_id)))
        for name in self.DECLARATION_BLOCKS:
            block.pop(name, None)
        assert token not in " ".join(walk_strings(block)).casefold()

    def test_the_refusal_blocks_really_are_where_those_tokens_live(self):
        assert "candidate_attribution" in body(EVALUATOR_ID)["never_emits"]["fields"]
        assert "run_validity" in body(RESULT_ID)["forbidden_fields"]["names"]

    def test_the_dependency_block_names_validity_because_it_consumes_one(self):
        """Not a claim: it says which decision AP-6a hands over, and who owns it."""
        block = body(EVALUATOR_ID)["restart_startup_dependency"]
        assert "run_validity" in block["reason"]
        assert block["producer_owner"] == "AP-6a"
        assert "must not duplicate or reimplement" in block["consumer_rule"]

    def test_the_result_schema_still_forbids_the_field_outright(self):
        """Consuming a validity decision never becomes a field on this result."""
        assert "run_validity" in tl.FORBIDDEN_RESULT_FIELDS
        assert "run_validity" not in tl.RESULT_FIELDS

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_carries_a_binding_ref_of_its_own(self, entry_id):
        for value in walk_strings(body(entry_id)):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value


class TestTheEvaluatorRootedAuthorityChain:
    """Two tasks share one evaluator, so the evaluator is the root -- the AP-5a2a precedent."""

    OPERATION = "ap5a3b-author"
    STAMP = "2026-08-03T13:00:00+00:00"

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
            (STREAMING_ID, cat.ENTRY_KIND_CATALOG),
            (RESTART_ID, cat.ENTRY_KIND_CATALOG),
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

    @pytest.mark.parametrize("entry_id", [STREAMING_ID, RESTART_ID, RESULT_ID])
    def test_the_dependent_entry_chains_to_the_evaluator_digest(self, db, entry_id):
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

    @pytest.mark.parametrize("entry_id", [STREAMING_ID, RESTART_ID, RESULT_ID])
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

    def test_a_changed_protocol_expectation_is_a_version_conflict(self, db):
        _authored, chain = self._author_all(db)
        drifted = json.loads(json.dumps(body(STREAMING_ID)))
        drifted["expectation"]["expected_min_content_deltas"] = 2
        with pytest.raises(cat.CatalogError) as refused:
            cat.author_entry(
                db,
                catalog_entry_id=STREAMING_ID,
                entry_version="v1",
                entry_kind=cat.ENTRY_KIND_CATALOG,
                body=drifted,
                authority_ref=chain,
                operation_id=f"{self.OPERATION}-protocol",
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

    @pytest.mark.parametrize("name", ["client.py", "driver.py", "validity.py", "probe_specs.py"])
    def test_the_run_machinery_this_ap_may_not_touch_is_pinned(self, name):
        assert name in PRIOR_MODULE_DIGESTS

    def test_the_evaluator_kinds_across_the_estate_stay_distinct(self):
        kinds = {
            cat.load_spec(SPEC_DIR / name)["body"]["evaluator_kind"]
            for name in (
                "qualification-evaluator-d21.v1.json",
                "qualification-evaluator-l1-sentinel.v1.json",
                "qualification-evaluator-tool-error-recovery.v1.json",
                "qualification-evaluator-l0-startup-binding.v1.json",
                f"{EVALUATOR_ID}.v1.json",
            )
        }
        assert len(kinds) == 5


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize("name", GATE_FILES)
    def test_the_new_test_file_gates_with_the_contracts(self, name):
        assert gates.gate_of(name) == gates.GATE_CONTRACT
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gates.GATE_CONTRACT)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
