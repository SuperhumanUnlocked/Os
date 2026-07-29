# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Target Render Metadata Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.TargetRenderMetadataTests"
# FilePath: "tests/e3/test_target_render_metadata_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-29"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the W6-A render metadata on TargetDefinition: flag_token_override,
#   boolean_render and negative_flag_token — their import-time guards, the OMIT_IF_FALSE
#   default, and one flag token per ARGV target within a runtime family.
# Version: "0.1.0"
# DocID: "fb5a97fb7412d3f033fe46e487a9554ea6bbd73ead4ca3218abba79a49196dad"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Targets"]
# DependsOn: ["pip:pytest"]
# ---

"""The flag convention itself is strategy-owned (concept §3.3-G1) and lives in W6-A AP-4,
so it is restated here as test-local data: this file proves the registry is renderable under
a convention, never that the registry owns one.
"""

import pytest

from Gepetto.E3.llmac.contracts import targets
from Gepetto.E3.llmac.contracts.targets import TargetContractError, TargetDefinition

ARGV = targets.RENDER_ARGV
ENVIRONMENT = targets.RENDER_ENVIRONMENT

# Concept §3.3-G1, restated as data. A family with an ARGV target and no entry here fails
# the completeness test below rather than silently rendering under someone else's rule.
DECLARED_CONVENTIONS = {
    "vllm": lambda native: "--" + native.replace("_", "-"),
    "trtllm": lambda native: "--" + native,
}
# SGLang has ARGV targets but no strategy and no concept-declared convention yet. The repo
# evidence is `--mem-fraction-static` (workspace/Spark Playbooks/nvidia/sglang/README.md:168);
# declaring it is the SGLang strategy's job, not the registry's.
CONVENTION_PENDING = ("sglang",)

# The one override the historical evidence requires (trt_qwen32b_start.sh:105 and the five
# sibling trt_*_start.sh scripts all pass `--free_gpu_memory_fraction` to trtllm-serve).
EXPECTED_OVERRIDES = {"trtllm.kv_cache_free_gpu_memory_fraction": "--free_gpu_memory_fraction"}

ARGV_BOOLEAN_KEYS = (
    "vllm.async_scheduling",
    "vllm.enable_chunked_prefill",
    "vllm.trust_remote_code",
)


def family(key):
    return key.split(".", 1)[0]


def argv_definitions():
    return tuple(d for d in targets.definitions() if d.render_target == ARGV)


def flag_token(definition):
    """Override wins verbatim; otherwise the family convention over the native name."""
    if definition.flag_token_override is not None:
        return definition.flag_token_override
    return DECLARED_CONVENTIONS[family(definition.key)](definition.native_name)


class TestTheBooleanVocabularyIsClosed:
    def test_the_three_forms_are_the_whole_vocabulary(self):
        assert targets.BOOLEAN_RENDERS == ("OMIT_IF_FALSE", "PAIRED_FLAGS", "WITH_VALUE")

    def test_the_default_is_omit_if_false(self):
        assert targets.BOOLEAN_RENDER_DEFAULT == targets.BOOLEAN_OMIT_IF_FALSE
        assert targets.BOOLEAN_RENDER_DEFAULT in targets.BOOLEAN_RENDERS

    def test_the_boolean_value_contract_is_a_declared_value_contract(self):
        assert targets.BOOLEAN_VALUE_CONTRACT in targets.VALUE_CONTRACTS

    def test_the_vocabulary_is_a_tuple(self):
        assert isinstance(targets.BOOLEAN_RENDERS, tuple)


class TestFlagTokenOverrideGuards:
    def test_an_override_on_an_environment_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="flag_token_override is legal only"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "IDENTIFIER",
                render_target=ENVIRONMENT, environment_name="VLLM_PROBE",
                flag_token_override="--probe",
            )

    def test_an_override_on_a_first_class_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="flag_token_override is legal only"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", "context_cap", "FIRST_CLASS_FIELD",
                "POSITIVE_INT", flag_token_override="--probe",
            )

    def test_an_override_on_an_evidence_only_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="flag_token_override is legal only"):
            TargetDefinition(
                "runtime.probe", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "IDENTIFIER",
                flag_token_override="--probe",
            )

    @pytest.mark.parametrize(
        "token",
        ["probe", "-probe", "--", "--Probe", "--probe value", "--probe=1", "", "---", "--probe;rm"],
    )
    def test_a_token_that_is_not_a_flag_is_rejected(self, token):
        with pytest.raises(TargetContractError, match="must be a '--' flag token"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
                render_target=ARGV, flag_token_override=token,
            )

    @pytest.mark.parametrize("token", ["--probe", "--probe-flag", "--probe_flag", "--probe.flag"])
    def test_a_well_formed_flag_token_is_accepted(self, token):
        found = TargetDefinition(
            "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
            render_target=ARGV, flag_token_override=token,
        )
        assert found.flag_token_override == token


class TestBooleanRenderGuards:
    def test_an_unknown_form_is_rejected(self):
        with pytest.raises(TargetContractError, match="boolean_render must be one of"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
                render_target=ARGV, boolean_render="MAYBE",
            )

    def test_a_non_boolean_argv_target_may_not_declare_a_form(self):
        with pytest.raises(TargetContractError, match="boolean_render is legal only"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
                render_target=ARGV, boolean_render=targets.BOOLEAN_WITH_VALUE,
            )

    def test_a_boolean_environment_target_may_not_declare_a_form(self):
        with pytest.raises(TargetContractError, match="boolean_render is legal only"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", None, None, "RUNTIME_PARAMETER", "BOOLEAN",
                render_target=ENVIRONMENT, environment_name="VLLM_PROBE",
                boolean_render=targets.BOOLEAN_OMIT_IF_FALSE,
            )

    def test_an_evidence_only_boolean_may_not_declare_a_form(self):
        with pytest.raises(TargetContractError, match="boolean_render is legal only"):
            TargetDefinition(
                "runtime.probe", "BEHAVIOR", None, None, "EVIDENCE_ONLY", "BOOLEAN",
                boolean_render=targets.BOOLEAN_OMIT_IF_FALSE,
            )

    @pytest.mark.parametrize("form", targets.BOOLEAN_RENDERS)
    def test_every_declared_form_is_constructible_on_an_argv_boolean(self, form):
        negative = "--no-probe" if form == targets.BOOLEAN_PAIRED_FLAGS else None
        found = TargetDefinition(
            "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
            render_target=ARGV, boolean_render=form, negative_flag_token=negative,
        )
        assert found.boolean_render == form


class TestNegativeFlagTokenIsPairedFlagsOnly:
    def test_paired_flags_without_a_negative_token_is_rejected(self):
        with pytest.raises(TargetContractError, match="negative_flag_token is set exactly for"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
                render_target=ARGV, boolean_render=targets.BOOLEAN_PAIRED_FLAGS,
            )

    @pytest.mark.parametrize(
        "form", [None, targets.BOOLEAN_OMIT_IF_FALSE, targets.BOOLEAN_WITH_VALUE]
    )
    def test_a_negative_token_without_paired_flags_is_rejected(self, form):
        with pytest.raises(TargetContractError, match="negative_flag_token is set exactly for"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
                render_target=ARGV, boolean_render=form, negative_flag_token="--no-probe",
            )

    def test_a_negative_token_on_a_non_boolean_target_is_rejected(self):
        with pytest.raises(TargetContractError, match="negative_flag_token is set exactly for"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
                render_target=ARGV, negative_flag_token="--no-probe",
            )

    @pytest.mark.parametrize("token", ["no-probe", "-probe", "--NO", "--no probe", ""])
    def test_a_malformed_negative_token_is_rejected(self, token):
        with pytest.raises(TargetContractError, match="flag token"):
            TargetDefinition(
                "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
                render_target=ARGV, boolean_render=targets.BOOLEAN_PAIRED_FLAGS,
                negative_flag_token=token,
            )

    def test_a_paired_target_carries_two_distinct_tokens(self):
        found = TargetDefinition(
            "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
            render_target=ARGV, boolean_render=targets.BOOLEAN_PAIRED_FLAGS,
            flag_token_override="--probe", negative_flag_token="--no-probe",
        )
        assert found.flag_token_override != found.negative_flag_token


class TestTheEffectiveBooleanForm:
    @pytest.mark.parametrize("key", ARGV_BOOLEAN_KEYS)
    def test_an_undeclared_argv_boolean_defaults_to_omit_if_false(self, key):
        found = targets.definition(key)
        assert found.boolean_render is None
        assert found.effective_boolean_render == targets.BOOLEAN_OMIT_IF_FALSE

    def test_a_declared_form_is_returned_unchanged(self):
        found = TargetDefinition(
            "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "BOOLEAN",
            render_target=ARGV, boolean_render=targets.BOOLEAN_WITH_VALUE,
        )
        assert found.effective_boolean_render == targets.BOOLEAN_WITH_VALUE

    @pytest.mark.parametrize(
        "key",
        [
            "vllm.gpu_memory_utilization",
            "vllm.speculative_config",
            "vllm.use_flashinfer_moe_fp4",
            "vllm.allow_long_max_model_len",
            "vllm.max_model_len",
            "runtime.known_issue",
        ],
    )
    def test_a_target_that_is_not_an_argv_boolean_has_no_effective_form(self, key):
        assert targets.definition(key).effective_boolean_render is None

    def test_every_definition_answers_the_property_without_raising(self):
        for found in targets.definitions():
            assert found.effective_boolean_render in (None,) + targets.BOOLEAN_RENDERS

    def test_exactly_the_argv_booleans_carry_an_effective_form(self):
        carried = {d.key for d in targets.definitions() if d.effective_boolean_render is not None}
        assert carried == set(ARGV_BOOLEAN_KEYS)


class TestTheRegistryDeclaresNoSpeculativeMetadata:
    def test_no_definition_declares_a_boolean_form(self):
        assert [d.key for d in targets.definitions() if d.boolean_render is not None] == []

    def test_no_definition_declares_a_negative_token(self):
        assert [d.key for d in targets.definitions() if d.negative_flag_token is not None] == []

    def test_the_overrides_are_exactly_the_evidence_backed_set(self):
        found = {
            d.key: d.flag_token_override
            for d in targets.definitions()
            if d.flag_token_override is not None
        }
        assert found == EXPECTED_OVERRIDES

    def test_a_structured_target_declares_no_render_field(self):
        # G3 is strategy-owned canonical JSON; no per-target field exists to carry it.
        for found in targets.definitions():
            if found.value_contract == "STRUCTURED":
                assert found.boolean_render is None
                assert found.negative_flag_token is None


class TestOneFlagTokenPerArgvTarget:
    def test_every_argv_family_has_a_convention_or_is_declared_pending(self):
        families = {family(d.key) for d in argv_definitions()}
        assert families - set(DECLARED_CONVENTIONS) == set(CONVENTION_PENDING)

    def test_no_pending_family_secretly_has_a_convention(self):
        assert not set(CONVENTION_PENDING) & set(DECLARED_CONVENTIONS)

    @pytest.mark.parametrize(
        "definition",
        [d for d in argv_definitions() if family(d.key) in DECLARED_CONVENTIONS],
        ids=lambda d: d.key,
    )
    def test_an_argv_target_resolves_to_exactly_one_flag_token(self, definition):
        token = flag_token(definition)
        assert token.startswith("--")
        assert flag_token(definition) == token

    def test_no_two_targets_of_one_family_resolve_to_the_same_token(self):
        seen = {}
        for definition in argv_definitions():
            if family(definition.key) not in DECLARED_CONVENTIONS:
                continue
            token = (family(definition.key), flag_token(definition))
            assert token not in seen, f"{definition.key} collides with {seen.get(token)}"
            seen[token] = definition.key

    def test_the_vllm_convention_dashes_the_native_name(self):
        assert flag_token(targets.definition("vllm.gpu_memory_utilization")) == (
            "--gpu-memory-utilization"
        )
        assert flag_token(targets.definition("vllm.kv_cache_dtype")) == "--kv-cache-dtype"

    def test_the_trt_override_wins_over_the_underscore_convention(self):
        found = targets.definition("trtllm.kv_cache_free_gpu_memory_fraction")
        assert flag_token(found) == "--free_gpu_memory_fraction"
        assert flag_token(found) != "--" + found.native_name

    def test_the_short_trt_spelling_stays_a_rejected_key(self):
        # The override renders the short flag; it never readmits it as a target key.
        with pytest.raises(TargetContractError, match="rejected alias"):
            targets.validate_key("trtllm.free_gpu_memory_fraction")


class TestTheNewFieldsChangeNothingForExistingConsumers:
    def test_the_registry_still_holds_the_same_keys(self):
        assert len(targets.keys()) == len(targets.definitions())

    def test_the_new_fields_are_optional(self):
        found = TargetDefinition(
            "vllm.probe", "RUNTIME_PARAMETER", "probe", None, "RUNTIME_PARAMETER", "FRACTION",
            render_target=ARGV,
        )
        assert found.flag_token_override is None
        assert found.boolean_render is None
        assert found.negative_flag_token is None

    def test_the_new_fields_are_immutable(self):
        found = targets.definition("trtllm.kv_cache_free_gpu_memory_fraction")
        for name in ("flag_token_override", "boolean_render", "negative_flag_token"):
            with pytest.raises(Exception):
                setattr(found, name, "--other")

    def test_render_metadata_participates_in_definition_equality(self):
        base = dict(
            key="vllm.probe", kind="RUNTIME_PARAMETER", native_name="probe", semantic_role=None,
            profile_destination="RUNTIME_PARAMETER", value_contract="FRACTION", render_target=ARGV,
        )
        assert TargetDefinition(**base) != TargetDefinition(**base, flag_token_override="--probe")

    def test_a_differing_override_is_a_conflicting_redefinition(self):
        one = targets.definition("trtllm.kv_cache_free_gpu_memory_fraction")
        other = TargetDefinition(
            one.key, one.kind, one.native_name, one.semantic_role, one.profile_destination,
            one.value_contract, render_target=one.render_target,
            flag_token_override="--kv_cache_free_gpu_memory_fraction",
        )
        with pytest.raises(TargetContractError, match="conflicting definition"):
            targets._build_registry((one, other))
