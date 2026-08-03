# ---
# Header_Standard: "V1.4"
# Title: "Qualification L0 Startup Binding Catalog Spec Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.QualificationL0StartupBindingCatalogSpecTests"
# FilePath: "tests/e3/test_qualification_l0_startup_binding_catalog_specs.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The reusable L0 task, its evaluator declaration and its result schema: expectation
#   ownership held to the run manifest, vocabularies held equal to the contract module, the
#   declaration that no decision function exists yet, the task-rooted authority chain, catalog
#   identity uniqueness, and digest guards over validity.py and every AP-5a artifact.
# Version: "0.1.0"
# DocID: "e3-llmac-qualification-l0-startup-binding-catalog-specs-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L0StartupBindingV1", "Gepetto.E3.LLMAC.Ledger", "E3.Llmac.Validity"]
# DependsOn: ["pip:pytest"]
# ---

"""The task is reusable, so the sharpest checks are about what it must NOT hold: no model, no
backend, no parser, no digest, no hash, no launch reference. Those are per-run values and a
task carrying one would silently bind every subject to a single startup.

Nothing here calls an evaluator, because none exists. What is asserted instead is that the
evaluator entry says so, and names the reason `validity.evaluate_run_validity` cannot stand in.
"""

import hashlib
import json
import pathlib

import pytest

from Gepetto.E3.llmac import validity
from Gepetto.E3.llmac.contracts import l0_startup_binding_v1 as l0
from Gepetto.E3.llmac.ledger import catalog as cat
from Gepetto.E3.llmac.ledger import connection as cx
from Gepetto.E3.llmac.ledger import events as ev

from . import gates
from . import ledger_test_support as lts

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
LLMAC_DIR = REPO_ROOT / "Gepetto" / "E3" / "llmac"
SPEC_DIR = LLMAC_DIR / "catalog_specs"

TASK_ID = "qualification-l0-startup-binding"
EVALUATOR_ID = "qualification-evaluator-l0-startup-binding"
RESULT_ID = "qualification-result-l0-startup-binding"

SPEC_FILES = {
    entry_id: SPEC_DIR / f"{entry_id}.v1.json" for entry_id in (TASK_ID, EVALUATOR_ID, RESULT_ID)
}

GATE_FILES = (
    "test_l0_startup_binding_v1_contract.py",
    "test_qualification_l0_startup_binding_catalog_specs.py",
)

# Every AP-5a artifact plus the base validity gate. Newline-normalized so a checkout's
# line-ending policy cannot read as an edit.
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
}

PRIOR_MODULE_DIGESTS = {
    "validity.py": "870e96ac188e4a2206fc305522ab98eac94d2ed73dcff4dccc5857bf248e9279",
    "d21.py": "7271e81b3cbfacc73d4354dbe126f418578ab9c55fa3d30b462ec02263c6dac4",
    "probe_specs.py": "bbda53e88a95c83155365b6adb9e051262539ac74156f78d32c257005cc68f26",
    "contracts/fc_observation_v1.py":
        "c1c6cf803f1ce02f5a0211369a7ea9c3139feee17239a193b58f5eb170bd87a0",
    "contracts/response_observation_v1.py":
        "f3c3da7a0c069ea937d827109b11967ebbb88572927fc7315e9ac1d1ba45ddd7",
    "contracts/interaction_observation_v1.py":
        "9b5591ec7271902a7bcc4a217f347c4bb1774704439c5356baa324c167f2c6b9",
    "l1_sentinels.py": "cb064d6c3852f4bf9b3f8143d7e3b0e86980e24aeae010a8829db8bb1c0618b7",
    "l1_tool_error_recovery.py":
        "98598c9c7f47f9592d801ab22ddccca4a7b5305a9f43929ac34887f012cf312e",
}

# Concrete per-run values a reusable task may never carry.
PER_RUN_VALUE_KEYS = (
    "expected_model_id",
    "expected_backend",
    "expected_parser",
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


def _readiness(**overrides):
    block = {"reached": True, "polls": 4, "elapsed_s": 9.0, "last_status": 200}
    block.update(overrides)
    return block


def _valid_result(**overrides):
    """A result the contract accepts, so a coherence refusal is the only thing under test."""
    block = {
        "assessment_contract_version": l0.ASSESSMENT_CONTRACT_VERSION,
        "run_kind": l0.RUN_KIND_QUALIFICATION,
        "run_validity": "VALID",
        "invalid_reasons": [],
        "observability_gaps": [],
        "readiness_metrics": _readiness(),
        "identity_control_detail": "",
        "parser_evidence_path": l0.PARSER_PATH_REGISTRATION,
        "backend_confirmed": True,
    }
    block.update(overrides)
    return block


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


class TestTheTaskIsReusable:
    def test_the_task_kind_is_the_stable_token(self):
        assert body(TASK_ID)["task_kind"] == "L0_STARTUP_BINDING"

    def test_the_task_is_startup_scoped_and_parser_dependent(self):
        block = body(TASK_ID)
        assert block["startup_scoped"] is True
        assert block["parser_dependent"] is True

    def test_the_task_requires_the_l0_observation_contract(self):
        requirement = body(TASK_ID)["requires_observation"]
        assert requirement["observation_schema"] == "l0_startup_observation"
        assert requirement["observation_schema_version"] == l0.SCHEMA_V1

    def test_the_task_declares_the_required_checks(self):
        assert sorted(body(TASK_ID)["required_checks"]) == sorted(l0.STARTUP_CHECKS)

    def test_the_required_checks_cover_readiness_identity_backend_and_parser(self):
        assert sorted(body(TASK_ID)["required_checks"]) == sorted(
            ["backend_binding", "identity", "parser_binding", "readiness"]
        )

    def test_the_task_names_the_run_manifest_as_the_expectation_owner(self):
        assert body(TASK_ID)["expectation_owner"] == "RUN_MANIFEST"

    @pytest.mark.parametrize("key", PER_RUN_VALUE_KEYS)
    def test_the_task_carries_no_per_run_value(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

    @pytest.mark.parametrize("key", FORBIDDEN_TASK_KEYS)
    def test_no_placement_plan_or_state_key_appears(self, key):
        assert key not in set(walk_keys(body(TASK_ID)))

    def test_the_task_carries_no_expectation_block_at_all(self):
        """The manifest owns it; a task-side copy would be a second source per run."""
        assert "expectation" not in body(TASK_ID)

    def test_the_task_records_why_it_holds_no_concrete_value(self):
        note = body(TASK_ID)["reusable"]
        assert "reusable across every subject" in note["does_not_declare"]
        assert "immutable QUALIFICATION manifest" in note["does_not_declare"]

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_task_names_no_runtime(self, token):
        assert token not in " ".join(walk_strings(body(TASK_ID))).casefold()

    def test_no_spec_declares_a_mismatch_domain_vocabulary(self):
        """The retired table, gone from every side."""
        for entry_id in SPEC_FILES:
            keys = set(walk_keys(body(entry_id)))
            assert "mismatch_invalid_reasons" not in keys
            assert "mismatches" not in keys
            assert "mismatch_domains" not in keys

    def test_the_retired_contract_symbols_are_gone(self):
        for name in ("MISMATCH_DOMAINS", "MISMATCH_INVALID_REASONS"):
            assert not hasattr(l0, name), name

    def test_the_task_names_no_digest_shaped_literal(self):
        for value in walk_strings(body(TASK_ID)):
            assert not value.startswith("sha256:"), value
            assert len(value) != 64 or not all(c in "0123456789abcdef" for c in value), value


class TestTheEvaluatorDeclarationMatchesTheContract:
    def test_the_evaluator_kind_is_the_stable_token(self):
        assert body(EVALUATOR_ID)["evaluator_kind"] == "L0_STARTUP_BINDING"

    def test_the_evaluator_is_deterministic_runtime_neutral_and_judge_free(self):
        block = body(EVALUATOR_ID)
        assert block["determinism"] == "DETERMINISTIC"
        assert block["runtime_neutral"] is True
        assert block["judge_required"] is False

    @pytest.mark.parametrize("token", RUNTIME_TOKENS)
    def test_the_evaluator_names_no_runtime(self, token):
        assert token not in " ".join(walk_strings(body(EVALUATOR_ID))).casefold()

    def test_the_contract_version_and_run_kind_are_the_contract_s(self):
        block = body(EVALUATOR_ID)
        assert block["assessment_contract_version"] == l0.ASSESSMENT_CONTRACT_VERSION
        assert block["run_kind"] == l0.RUN_KIND_QUALIFICATION

    def test_the_expectation_owner_is_the_run_manifest(self):
        assert body(EVALUATOR_ID)["consumes"]["expectation_owner"] == "RUN_MANIFEST"

    def test_the_expectation_owner_agrees_with_the_task(self):
        assert (
            body(EVALUATOR_ID)["consumes"]["expectation_owner"]
            == body(TASK_ID)["expectation_owner"]
        )

    def test_the_expectation_fields_are_exactly_the_ones_the_contract_validates(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["expectation_fields"]) == l0.EXPECTATION_FIELDS

    def test_the_observation_schema_is_the_one_the_contract_defines(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert consumes["observation_schema"] == "l0_startup_observation"
        assert consumes["observation_schema_versions"] == [l0.SCHEMA_V1]

    def test_the_declared_observation_blocks_are_the_contract_s(self):
        assert tuple(body(EVALUATOR_ID)["consumes"]["observation_blocks"]) == tuple(
            name for name in l0.OBSERVATION_FIELDS if name != l0.SCHEMA_FIELD
        )

    def test_the_evaluator_consumes_the_effective_binding_evidence(self):
        consumes = body(EVALUATOR_ID)["consumes"]
        assert "effective_binding" in consumes["observation_blocks"]
        assert tuple(consumes["effective_binding_fields"]) == l0.EFFECTIVE_BINDING_FIELDS

    def test_the_emitted_invalid_reasons_are_the_whole_frozen_enum(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["invalid_reasons"]) == sorted(
            validity.INVALID_REASONS
        )

    @pytest.mark.parametrize("reason", ["DEVICE_PRECONDITION", "BACKEND_SUBSTITUTION"])
    def test_the_non_preparation_l0_causes_are_declared_emittable(self, reason):
        """A preparation-only vocabulary would have lost exactly these."""
        assert reason in body(EVALUATOR_ID)["emits"]["invalid_reasons"]

    def test_the_emitted_vocabulary_agrees_with_the_result_schema(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "invalid_reasons")
        assert sorted(body(EVALUATOR_ID)["emits"]["invalid_reasons"]) == sorted(field["values"])

    def test_the_preparation_block_is_explicitly_scoped(self):
        block = body(EVALUATOR_ID)["preparation_fault_reason_selection"]
        assert block["scope"] == "PREPARATION_AND_EVIDENCE_FAULTS_ONLY"
        assert "Scoped, not complete." in block["reason"]

    def test_the_preparation_candidates_are_the_four_c5_names(self):
        block = body(EVALUATOR_ID)["preparation_fault_reason_selection"]
        assert sorted(block["candidate_reasons"]) == sorted(
            ["PROFILE_MISMATCH", "MANIFEST_MISMATCH", "HARNESS_DEFECT", "TELEMETRY_INCOMPLETE"]
        )
        assert set(block["candidate_reasons"]) < set(validity.INVALID_REASONS)

    def test_the_preparation_block_does_not_present_itself_as_the_whole_vocabulary(self):
        block = body(EVALUATOR_ID)["preparation_fault_reason_selection"]
        assert "admissible_reasons" not in block
        assert "`emits.invalid_reasons`, not this list" in block["reason"]
        assert "DEVICE_PRECONDITION" in block["reason"]
        assert "BACKEND_SUBSTITUTION" in block["reason"]

    def test_the_evaluator_declares_no_fixed_mismatch_mapping(self):
        block = body(EVALUATOR_ID)["preparation_fault_reason_selection"]
        assert block["fixed_mapping"] is False
        assert "C5-R2" in block["reason"] and "C5-R3" in block["reason"]
        assert "no fixed domain-to-reason table" in block["reason"]

    def test_the_declared_identity_control_vocabulary_is_the_contract_s(self):
        assert tuple(body(EVALUATOR_ID)["emits"]["identity_control_detail"]) == (
            l0.IDENTITY_CONTROL_DETAILS
        )

    def test_the_evaluator_declares_the_one_way_validity_coherence(self):
        block = body(EVALUATOR_ID)["valid_requires"]
        assert block["readiness_reached"] is True
        assert block["backend_confirmed"] is True
        assert block["identity_control_detail_empty"] is True
        assert block["converse_enforced"] is False
        assert "converse does not hold" in block["reason"]

    def test_the_evaluator_says_why_the_disabled_detail_cannot_be_valid(self):
        reason = body(EVALUATOR_ID)["valid_requires"]["reason"]
        assert "MODEL_NAME_VALIDATION_DISABLED" in reason
        assert "never addressed to a confirmed subject" in reason

    def test_the_declared_task_kind_is_the_task_s(self):
        assert body(EVALUATOR_ID)["consumes"]["task_kinds"] == [body(TASK_ID)["task_kind"]]

    def test_the_declared_result_fields_are_exactly_the_contract_s(self):
        assert tuple(body(EVALUATOR_ID)["emits"]["result_fields"]) == l0.RESULT_FIELDS

    def test_the_declared_validity_vocabulary_is_the_base_contract_s(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["run_validity"]) == sorted(validity.RUN_VALIDITY)

    def test_the_declared_parser_paths_are_exactly_the_run_level_two(self):
        assert sorted(body(EVALUATOR_ID)["emits"]["parser_evidence_path"]) == sorted(
            l0.PARSER_RUN_LEVEL_PATHS
        )

    def test_the_backend_evidence_declaration_matches_the_contract(self):
        block = body(EVALUATOR_ID)["backend_evidence"]
        assert tuple(block["confirming_evidence_kinds"]) == l0.BACKEND_CONFIRMING_EVIDENCE_KINDS
        assert tuple(block["insufficient_evidence_kinds"]) == l0.BACKEND_INSUFFICIENT_EVIDENCE_KINDS

    def test_the_backend_declaration_says_why_an_echo_is_not_enough(self):
        reason = body(EVALUATOR_ID)["backend_evidence"]["reason"]
        assert "repeating the request back" in reason
        assert "never confirms" in reason

    def test_the_parser_declaration_states_both_run_level_paths(self):
        block = body(EVALUATOR_ID)["parser_evidence"]
        assert sorted(block["run_level_paths"]) == sorted(l0.PARSER_RUN_LEVEL_PATHS)
        assert tuple(block["paths_that_do_not_invalidate"]) == l0.PATHS_THAT_DO_NOT_INVALIDATE

    def test_the_parser_declaration_excludes_the_derived_path(self):
        block = body(EVALUATOR_ID)["parser_evidence"]
        assert "operational_binding_confirmed" not in block["run_level_paths"]
        assert "qualification-bundle claim" in block["reason"]

    def test_the_never_emits_block_names_the_claims_it_refuses(self):
        never = body(EVALUATOR_ID)["never_emits"]["fields"]
        for name in (
            "assessment_outcome",
            "operational_binding_confirmed",
            "qualification_evidence_complete",
            "candidate_attribution",
        ):
            assert name in never
        assert set(never) <= set(l0.FORBIDDEN_RESULT_FIELDS)


class TestTheDeclarationClaimsNoImplementation:
    def test_the_evaluator_declares_its_decision_function_unimplemented(self):
        block = body(EVALUATOR_ID)["decision_function"]
        assert block["implemented"] is False
        assert block["owner"] == "AP-6a"

    def test_the_declaration_names_why_the_existing_gate_cannot_stand_in(self):
        reason = body(EVALUATOR_ID)["decision_function"]["reason"]
        assert "evaluate_run_validity" in reason
        assert "TELEMETRY_INCOMPLETE" in reason
        assert "removed at run level" in reason

    def test_that_stated_divergence_is_real(self):
        """The declaration is checked against the function it describes, not trusted."""
        from Gepetto.E3.llmac.ports.runtime_evidence import (
            EVIDENCE_KIND_REGISTRATION,
            LEGITIMATELY_ABSENT,
        )

        verdict = validity.evaluate_run_validity(
            {
                "run_kind": validity.QUALIFICATION_RUN_KIND,
                "runtime": "vllm",
                "expected_backend": "MARLIN",
                "observed_backend": "MARLIN",
                "backend_evidence_kind": EVIDENCE_KIND_REGISTRATION,
                "expected_parser": "qwen3_coder",
                "observed_parser": None,
                "parser_evidence_kind": LEGITIMATELY_ABSENT,
            }
        )
        assert verdict["run_validity"] == "INVALID"
        assert "TELEMETRY_INCOMPLETE" in verdict["invalid_reasons"]

    def test_no_l0_evaluator_module_exists(self):
        assert not (LLMAC_DIR / "l0_startup_binding.py").exists()
        assert not (LLMAC_DIR / "l0_startup.py").exists()

    def test_the_contract_module_exposes_no_decision(self):
        for name in ("evaluate", "evaluate_startup", "decide"):
            assert not hasattr(l0, name), name


class TestTheResultSchemaMatchesTheContract:
    def test_the_declaration_is_closed_and_names_its_authority(self):
        block = body(RESULT_ID)
        assert block["closed"] is True
        assert block["authoritative_validity_field"] == "run_validity"

    def test_the_declared_fields_are_exactly_the_contract_s(self):
        declared = [entry["name"] for entry in body(RESULT_ID)["fields"]]
        assert tuple(declared) == l0.RESULT_FIELDS

    def test_the_declared_readiness_fields_are_exactly_the_contract_s(self):
        declared = [entry["name"] for entry in body(RESULT_ID)["readiness_fields"]]
        assert tuple(declared) == l0.READINESS_FIELDS

    def test_the_declared_validity_enum_is_the_base_contract_s(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "run_validity")
        assert sorted(field["values"]) == sorted(validity.RUN_VALIDITY)

    def test_the_declared_invalid_reason_enum_is_the_base_contract_s(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "invalid_reasons")
        assert sorted(field["values"]) == sorted(validity.INVALID_REASONS)

    def test_the_declared_parser_path_enum_is_the_run_level_two(self):
        field = next(e for e in body(RESULT_ID)["fields"] if e["name"] == "parser_evidence_path")
        assert sorted(field["values"]) == sorted(l0.PARSER_RUN_LEVEL_PATHS)

    def test_the_result_schema_declares_no_fixed_mismatch_mapping(self):
        assert "mismatch_invalid_reasons" not in body(RESULT_ID)
        assert body(RESULT_ID)["invalid_reason_selection"]["fixed_mapping"] is False

    def test_the_result_schema_says_why_no_mapping_is_declared(self):
        reason = body(RESULT_ID)["invalid_reason_selection"]["reason"]
        assert "C5-R2" in reason and "C5-R3" in reason
        assert "only that comparison can know" in reason

    def test_the_last_status_is_nullable_in_either_direction(self):
        field = next(
            e for e in body(RESULT_ID)["readiness_fields"] if e["name"] == "last_status"
        )
        assert field["nullable"] is True
        assert field["presence"] == "ALWAYS"
        assert "READINESS_REACHED" not in field["presence"]

    def test_the_declared_identity_detail_enum_is_the_contract_s(self):
        field = next(
            e for e in body(RESULT_ID)["fields"] if e["name"] == "identity_control_detail"
        )
        assert field["type"] == "enum"
        assert tuple(field["values"]) == l0.IDENTITY_CONTROL_DETAILS

    def test_the_identity_detail_declaration_sends_a_missing_control_to_the_gaps(self):
        field = next(
            e for e in body(RESULT_ID)["fields"] if e["name"] == "identity_control_detail"
        )
        assert "recorded in observability_gaps" in field["note"]
        assert validity.CONTROL_NOT_PERFORMED not in field["values"]

    def test_the_result_schema_declares_the_one_way_validity_coherence(self):
        block = body(RESULT_ID)["valid_requires"]
        assert block["readiness_reached"] is True
        assert block["backend_confirmed"] is True
        assert block["identity_control_detail_empty"] is True
        assert block["converse_enforced"] is False

    @pytest.mark.parametrize(
        "key",
        ["readiness_reached", "backend_confirmed", "identity_control_detail_empty",
         "converse_enforced"],
    )
    def test_the_two_specs_declare_the_same_coherence_rule(self, key):
        assert body(RESULT_ID)["valid_requires"][key] == (
            body(EVALUATOR_ID)["valid_requires"][key]
        )

    def test_the_two_specs_declare_the_same_coherence_keys(self):
        assert sorted(body(RESULT_ID)["valid_requires"]) == sorted(
            body(EVALUATOR_ID)["valid_requires"]
        )

    def test_the_declared_coherence_matches_what_the_validator_enforces(self):
        """Declaration held against behaviour, not against another declaration."""
        with pytest.raises(l0.L0StartupBindingError, match="readiness was never reached"):
            l0.validate_result(_valid_result(readiness_metrics=_readiness(reached=False)))
        with pytest.raises(l0.L0StartupBindingError, match="backend was not confirmed"):
            l0.validate_result(_valid_result(backend_confirmed=False))
        with pytest.raises(l0.L0StartupBindingError, match="states MODEL_NAME_VALIDATION_DISABLED"):
            l0.validate_result(
                _valid_result(identity_control_detail=validity.IDENTITY_CONTROL_DISABLED)
            )
        assert l0.validate_result(
            _valid_result(
                run_validity="INVALID",
                invalid_reasons=["DEVICE_PRECONDITION"],
                backend_confirmed=True,
                identity_control_detail="",
            )
        )

    def test_the_declared_converse_is_absent_from_the_validator_too(self):
        """`converse_enforced: false` held against behaviour: an INVALID may carry all three."""
        assert l0.validate_result(
            _valid_result(
                run_validity="INVALID",
                invalid_reasons=["FOREIGN_LOAD"],
                readiness_metrics=_readiness(reached=True),
                backend_confirmed=True,
                identity_control_detail="",
            )
        )

    def test_the_result_schema_notes_the_full_enum_is_the_only_constraint(self):
        reason = body(RESULT_ID)["invalid_reason_selection"]["reason"]
        assert "The full enum above stays the only constraint" in reason
        assert "are not the L0 vocabulary" in reason

    def test_the_last_status_declaration_says_a_failed_poll_may_carry_one(self):
        field = next(
            e for e in body(RESULT_ID)["readiness_fields"] if e["name"] == "last_status"
        )
        assert "may still record the last status" in field["note"]

    def test_the_declared_forbidden_fields_are_the_contract_s(self):
        assert tuple(body(RESULT_ID)["forbidden_fields"]["names"]) == l0.FORBIDDEN_RESULT_FIELDS

    def test_the_forbidden_declaration_says_why(self):
        reason = body(RESULT_ID)["forbidden_fields"]["reason"]
        assert "whether a run counts as evidence" in reason
        assert "second authority" in reason

    def test_the_schema_records_that_none_reached_does_not_invalidate(self):
        note = body(RESULT_ID)["none_reached_note"]["reason"]
        assert "never invalidates a constituent run" in note
        assert "H2-10" in note

    def test_no_declared_field_is_also_forbidden(self):
        declared = {entry["name"] for entry in body(RESULT_ID)["fields"]}
        assert not declared & set(body(RESULT_ID)["forbidden_fields"]["names"])


class TestNoSpecClaimsQualificationCompleteness:
    FORBIDDEN_CLAIM_TOKENS = (
        "qualification_evidence_complete",
        "l1_parser_dependent_set",
        "authorized_set_complete",
        "candidate_attribution",
    )

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    @pytest.mark.parametrize("token", FORBIDDEN_CLAIM_TOKENS)
    def test_no_body_asserts_a_completeness_claim(self, entry_id, token):
        """Naming a claim in a `never_emits` or `forbidden_fields` list is a refusal, so the
        scan skips exactly the two blocks whose job is to name what is refused."""
        block = json.loads(json.dumps(body(entry_id)))
        block.pop("never_emits", None)
        block.pop("forbidden_fields", None)
        assert token not in " ".join(walk_strings(block)).casefold()

    def test_the_refusal_blocks_really_are_where_those_tokens_live(self):
        assert "candidate_attribution" in body(EVALUATOR_ID)["never_emits"]["fields"]
        assert "qualification_evidence_complete" in body(RESULT_ID)["forbidden_fields"]["names"]

    @pytest.mark.parametrize("entry_id", sorted(SPEC_FILES))
    def test_no_spec_carries_a_binding_ref_of_its_own(self, entry_id):
        for value in walk_strings(body(entry_id)):
            assert not value.startswith(f"{cat.BINDING_SCHEME}:"), value


class TestTheTaskRootedAuthorityChain:
    """One task, one evaluator, one result schema, so the task is the root. No grouping entry."""

    OPERATION = "ap5a3a-author"
    STAMP = "2026-08-03T12:00:00+00:00"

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

    def test_a_changed_required_check_list_is_a_version_conflict(self, db):
        self._author_all(db)
        drifted = json.loads(json.dumps(body(TASK_ID)))
        drifted["required_checks"].remove("parser_binding")
        with pytest.raises(cat.CatalogError) as refused:
            cat.author_entry(
                db,
                catalog_entry_id=TASK_ID,
                entry_version="v1",
                entry_kind=cat.ENTRY_KIND_CATALOG,
                body=drifted,
                authority_ref=ev.AUTHORITY_OPERATOR_INTERIM,
                operation_id=f"{self.OPERATION}-checks",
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

    def test_validity_is_among_the_pinned_modules(self):
        """The AP forbids editing it and forbids reusing its gate; both are asserted."""
        assert "validity.py" in PRIOR_MODULE_DIGESTS

    def test_the_evaluator_kinds_across_the_estate_stay_distinct(self):
        kinds = {
            cat.load_spec(SPEC_DIR / name)["body"]["evaluator_kind"]
            for name in (
                "qualification-evaluator-d21.v1.json",
                "qualification-evaluator-l1-sentinel.v1.json",
                "qualification-evaluator-tool-error-recovery.v1.json",
                f"{EVALUATOR_ID}.v1.json",
            )
        }
        assert len(kinds) == 4


class TestTheGateMappingStaysComplete:
    @pytest.mark.parametrize("name", GATE_FILES)
    def test_the_new_test_file_gates_with_the_contracts(self, name):
        assert gates.gate_of(name) == gates.GATE_CONTRACT
        assert f"{gates.TEST_ROOT}/{name}" in gates.files(gates.GATE_CONTRACT)

    def test_the_whole_mapping_still_validates(self):
        assert gates.validate() is True
