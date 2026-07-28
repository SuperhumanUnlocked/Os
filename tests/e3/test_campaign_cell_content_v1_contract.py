# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Cell Content v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignCellContentV1Tests"
# FilePath: "tests/e3/test_campaign_cell_content_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Campaign Cell content: the six-component Profile Input certified
#   through an ephemeral AP-3 Profile Record, evidence-bound confounders, one-path retry
#   options, the required platform binding and the Derived Assertion lineage closure.
# Version: "0.1.0"
# DocID: "3714006c0e6b042d692d9eecd26741842dec26b321f64585f1f837910ba37169"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.CampaignCellV1", "E3.Llmac.Harvest", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts.campaign_cell_v1 import CampaignCellError

from .campaign_cell_v1_test_support import (
    BASE_GMU,
    ELEVATED_GMU,
    RETRY_GMU,
    RETRY_PATH,
    blocked_cell,
    cell,
    cell_draft,
    confounder,
    dependencies,
    profile_input,
    retry_option,
)
from .corpus_v2_test_support import (
    GEMMA4_CU130,
    NEMOTRON,
    NGC_2606,
    applicability,
    derived_record,
    source_record,
)
from .harvest_preparation_v1_test_support import (
    CANDIDATE,
    COLUMN,
    blocked_completion,
    candidate as candidate_fixture,
    EV_CONTAINER_DOCS,
    EV_DERIVED,
    EV_MODEL_CARD,
    EVIDENCE,
    MANIFEST,
    reaching,
    sealed_manifest,
)
from Gepetto.E3.llmac.harvest import PLATFORMS

from .profile_v1_test_support import GMU, technical_config

class TestProfileInputShape:
    def test_the_six_components_are_exact(self):
        assert content.PROFILE_INPUT_FIELDS == (
            "profile_scope",
            "technical_config",
            "decision_map",
            "risk_controls",
            "validation_expectations",
            "readiness_policy",
        )
        assert sorted(cell()["profile_input"]) == sorted(content.PROFILE_INPUT_FIELDS)

    @pytest.mark.parametrize("field", content.PROFILE_INPUT_FIELDS)
    def test_a_missing_component_refuses(self, field):
        broken = dict(profile_input())
        broken.pop(field)
        with pytest.raises(CampaignCellError, match="missing required field"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken), **dependencies())

    @pytest.mark.parametrize("field", content.FORBIDDEN_PROFILE_INPUT_FIELDS)
    def test_a_profile_identity_or_state_field_refuses(self, field):
        broken = dict(profile_input())
        broken[field] = "x"
        with pytest.raises(CampaignCellError, match="Profile Record identity or state"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken), **dependencies())

    def test_no_identity_is_serialized_into_the_cell(self):
        record = cell()
        for absent in ("profile_record_id", "startup_profile_hash", "profile_schema_version"):
            assert absent not in record["profile_input"]

    def test_an_unknown_component_refuses(self):
        broken = dict(profile_input(), generator_hints={})
        with pytest.raises(CampaignCellError, match="unknown field"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken), **dependencies())


class TestProfileInputCertification:
    def test_ap3_semantics_are_enforced_through_the_ephemeral_record(self):
        broken = profile_input(
            technical_config=technical_config(
                parameters={GMU: {"mode": "EXPLICIT", "value": ELEVATED_GMU}}
            )
        )
        with pytest.raises(CampaignCellError, match="requires risk_controls.uma_freeze_watch"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken), **dependencies())

    def test_a_malformed_technical_config_refuses(self):
        config = dict(technical_config())
        config.pop("parser_config")
        with pytest.raises(CampaignCellError, match="not AP-3-expressible"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(technical_config=config)), **dependencies()
            )

    def test_a_deployment_local_technical_config_refuses(self):
        config = dict(technical_config(), image_tag="nvcr.io/nvidia/vllm:26.06-py3")
        with pytest.raises(CampaignCellError, match="not AP-3-expressible"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(technical_config=config)), **dependencies()
            )

    def test_a_scope_artifact_mismatch_refuses(self):
        scope = dict(profile_input()["profile_scope"], artifact_identity=NEMOTRON)
        config = technical_config(
            model_binding={
                "artifact_identity": NEMOTRON,
                "quantization_build": "NVFP4",
                "binding_kind": "hf_snapshot",
                "logical_reference": "cache:other",
            }
        )
        with pytest.raises(CampaignCellError, match="artifact_identity .* does not match the cell"):
            cc.seal_campaign_cell(
                cell_draft(
                    profile_input=profile_input(profile_scope=scope, technical_config=config)
                ),
                **dependencies(),
            )

    def test_a_scope_variant_mismatch_refuses(self):
        scope = dict(profile_input()["profile_scope"], profile_variant="default")
        with pytest.raises(CampaignCellError, match="profile_variant .* does not match the cell"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(profile_scope=scope)), **dependencies()
            )

    def test_a_scope_platform_mismatch_refuses(self):
        scope = dict(profile_input()["profile_scope"], platform_class="proart_p16")
        with pytest.raises(CampaignCellError, match="platform_class .* does not match the bound"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(profile_scope=scope)), **dependencies()
            )

    def test_a_runtime_family_mismatch_refuses(self):
        config = technical_config(
            runtime={"family": "sglang", "image_digest": NGC_2606, "launch_mode": "served"},
            parameters={},
        )
        with pytest.raises(CampaignCellError, match="runtime.family .* does not match runtime_target"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(technical_config=config)), **dependencies()
            )

    def test_a_runtime_image_mismatch_refuses(self):
        config = technical_config(
            runtime={"family": "vllm", "image_digest": GEMMA4_CU130, "launch_mode": "served"}
        )
        with pytest.raises(CampaignCellError, match="image_digest .* does not match runtime_target"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(technical_config=config)), **dependencies()
            )

    def test_a_model_binding_that_leaves_the_scope_refuses(self):
        config = technical_config(
            model_binding={
                "artifact_identity": NEMOTRON,
                "quantization_build": "NVFP4",
                "binding_kind": "hf_snapshot",
                "logical_reference": "cache:other",
            }
        )
        with pytest.raises(CampaignCellError, match="not AP-3-expressible"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(technical_config=config)), **dependencies()
            )

    def test_profile_evidence_must_be_manifested(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.06"}),
            target_key=GMU,
            excerpt="--gpu-memory-utilization 0.78 (unmanifested)",
        )
        decision_map = {
            f"parameters.{GMU}": {
                "decision_kind": "GUIDANCE_FACT",
                "evidence_record_ids": [stray["record_id"]],
                "derivation_record_ids": [],
                "rationale": "an unmanifested reading",
            }
        }
        with pytest.raises(CampaignCellError, match="no supplied SEALED manifest carries"):
            cc.seal_campaign_cell(
                cell_draft(profile_input=profile_input(decision_map=decision_map)),
                **dependencies(evidence_records=EVIDENCE + [stray]),
            )

    def test_the_collector_finds_every_binding(self):
        ids = content.profile_input_evidence_ids(
            {"a": {"evidence_record_ids": ["x"]}, "b": [{"derivation_record_ids": ["y"]}]}
        )
        assert ids == ["x", "y"]


class TestRetryOptionClosure:
    def test_one_path_maps_to_its_replacement(self):
        option = cell()["retry_option_set"][0]
        assert list(option["load_bearing_change"]) == [RETRY_PATH]
        assert option["load_bearing_change"][RETRY_PATH] == {"mode": "EXPLICIT", "value": RETRY_GMU}

    def test_two_paths_in_one_option_refuse(self):
        option = retry_option(
            change={
                RETRY_PATH: {"mode": "EXPLICIT", "value": RETRY_GMU},
                "context_cap": "model_default",
            }
        )
        with pytest.raises(CampaignCellError, match="exactly one technical_config path"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    def test_a_path_that_does_not_exist_refuses(self):
        option = retry_option(change={"parameters.vllm.max_num_batched_tokens": 4096})
        with pytest.raises(CampaignCellError, match="is not a path in the cell"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    def test_an_invalid_replacement_refuses(self):
        option = retry_option(change={RETRY_PATH: {"mode": "EXPLICIT", "value": 1.5}})
        with pytest.raises(CampaignCellError, match="does not produce a valid technical_config"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    def test_a_change_that_changes_nothing_refuses(self):
        option = retry_option(change={RETRY_PATH: {"mode": "EXPLICIT", "value": BASE_GMU}})
        with pytest.raises(CampaignCellError, match="leaves .* at its current value"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    @pytest.mark.parametrize("frozen", content.RETRY_FROZEN_PATHS)
    def test_a_change_to_an_identity_axis_refuses(self, frozen):
        replacements = {
            "model_binding.artifact_identity": NEMOTRON,
            "model_binding.quantization_build": "FP8",
            "runtime.family": "sglang",
            "runtime.image_digest": GEMMA4_CU130,
        }
        option = retry_option(change={frozen: replacements[frozen]})
        with pytest.raises(
            CampaignCellError,
            match="cell identity axis|does not produce a valid technical_config",
        ):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    def test_evidence_must_target_the_changed_path(self):
        option = retry_option(evidence_record_ids=[EV_CONTAINER_DOCS["record_id"]])
        with pytest.raises(CampaignCellError, match="do not target .* Target Definition registry"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]), **dependencies())

    def test_the_registry_decides_what_supports_a_path(self):
        assert content.evidence_targets_path({"target_key": GMU}, RETRY_PATH)
        assert not content.evidence_targets_path({"target_key": "vllm.max_model_len"}, RETRY_PATH)
        assert not content.evidence_targets_path({}, RETRY_PATH)
        assert content.evidence_targets_path({"target_key": "vllm.max_model_len"}, "context_cap")

    def test_retry_evidence_must_be_manifested(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.06"}),
            target_key=GMU,
            excerpt="--gpu-memory-utilization 0.78 (unmanifested)",
        )
        option = retry_option(evidence_record_ids=[stray["record_id"]])
        with pytest.raises(CampaignCellError, match="no supplied SEALED manifest carries"):
            cc.seal_campaign_cell(
                cell_draft(retry_option_set=[option]),
                **dependencies(evidence_records=EVIDENCE + [stray]),
            )

    def test_an_empty_option_set_is_valid(self):
        assert cell(retry_option_set=[])["retry_option_set"] == []

    def test_options_without_a_profile_input_refuse(self):
        with pytest.raises(CampaignCellError, match="a profile_input the cell does not carry"):
            cc.seal_campaign_cell(
                cell_draft(
                    verdict="BLOCKED_PROFILE",
                    blockers=["BLOCKED_PROFILE"],
                    profile_input=None,
                    hypothesis_refs=(),
                ),
                **dependencies(),
            )


class TestConfounderBinding:
    def test_an_unmanifested_confounder_record_refuses(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.06"}),
            excerpt="--gpu-memory-utilization 0.77 (an unmanifested reading)",
        )
        broken = dict(confounder(), evidence_record_ids=[stray["record_id"]])
        draft = cell_draft(
            verdict="BLOCKED_DEVICE",
            blockers=["BLOCKED_DEVICE"],
            profile_input=None,
            retry_option_set=[],
            hypothesis_refs=(),
            known_confounders=[broken],
        )
        with pytest.raises(CampaignCellError, match="no supplied SEALED manifest carries"):
            cc.seal_campaign_cell(
                draft, column=COLUMN, evidence_records=EVIDENCE + [stray], manifests=[MANIFEST]
            )

    def test_an_unreachable_confounder_record_refuses(self):
        """Checked on a blocked cell, so the reach rule is what refuses rather than the
        Completion's own stricter manifest closure."""
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.05"}),
            excerpt="--gpu-memory-utilization 0.77 (another build)",
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [stray["record_id"]]
        )
        broken = dict(confounder(), evidence_record_ids=[stray["record_id"]])
        draft = cell_draft(
            verdict="BLOCKED_DEVICE",
            blockers=["BLOCKED_DEVICE"],
            profile_input=None,
            retry_option_set=[],
            hypothesis_refs=(),
            known_confounders=[broken],
        )
        with pytest.raises(CampaignCellError, match="does not reach runtime_target"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [stray],
                manifests=[manifest],
            )

    def test_an_unsupplied_confounder_record_refuses(self):
        broken = dict(confounder(), evidence_record_ids=["a" * 64])
        with pytest.raises(CampaignCellError, match="not supplied as an Evidence Record"):
            cc.seal_campaign_cell(cell_draft(known_confounders=[broken]), **dependencies())

    def test_the_confounder_field_set_stays_two(self):
        assert content.CONFOUNDER_FIELDS == ("description", "evidence_record_ids")


class TestBlockedCellPartialClaims:
    @pytest.mark.parametrize("field", ["known_confounders", "retry_option_set", "profile_input"])
    def test_a_carried_claim_without_an_evidence_corpus_refuses(self, field):
        values = {
            "known_confounders": [confounder()],
            "retry_option_set": [retry_option()],
            "profile_input": profile_input(),
        }
        bare = {
            "verdict": "BLOCKED_DEVICE",
            "blockers": ["BLOCKED_DEVICE"],
            "profile_input": None,
            "known_confounders": [],
            "retry_option_set": [],
            "hypothesis_refs": (),
        }
        bare[field] = values[field]
        draft = cell_draft(**bare)
        with pytest.raises(CampaignCellError, match="bind evidence, but no evidence_records"):
            cc.seal_campaign_cell(draft)

    def test_a_blocked_cell_with_dependencies_is_held_to_the_same_truth(self):
        broken = dict(confounder(), evidence_record_ids=["a" * 64])
        draft = cell_draft(
            verdict="BLOCKED_DEVICE",
            blockers=["BLOCKED_DEVICE"],
            profile_input=None,
            retry_option_set=[],
            hypothesis_refs=(),
            known_confounders=[broken],
        )
        with pytest.raises(CampaignCellError, match="not supplied as an Evidence Record"):
            cc.seal_campaign_cell(draft, **dependencies())

    def test_a_bare_blocked_cell_needs_nothing(self):
        record = blocked_cell()
        assert record["profile_input"] is None
        assert record["known_confounders"] == []
        assert record["retry_option_set"] == []
        assert cc.validate_campaign_cell(record) is record


class TestCertificationDoesNotMutate:
    def test_certifying_leaves_the_cell_and_dependencies_untouched(self):
        record = cell()
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(deps))
        cc.validate_campaign_cell(record, **deps)
        assert (record, deps) == before

    def test_applying_a_change_leaves_the_base_untouched(self):
        record = cell()
        base = copy.deepcopy(record["profile_input"]["technical_config"])
        cc.validate_campaign_cell(record, **dependencies())
        assert record["profile_input"]["technical_config"] == base


def bare_blocked_draft(**overrides):
    """A blocked cell that carries nothing unless a test hands it something."""
    draft = {
        "verdict": "BLOCKED_DEVICE",
        "blockers": ["BLOCKED_DEVICE"],
        "profile_input": None,
        "known_confounders": [],
        "retry_option_set": [],
        "hypothesis_refs": (),
    }
    draft.update(overrides)
    return cell_draft(**draft)


class TestPlatformBinding:
    def test_carried_content_without_a_column_or_candidate_refuses(self):
        draft = bare_blocked_draft(known_confounders=[confounder()])
        with pytest.raises(CampaignCellError, match="no valid Column or Candidate was supplied"):
            cc.seal_campaign_cell(draft, evidence_records=EVIDENCE, manifests=[MANIFEST])

    def test_an_all_platform_record_still_needs_a_bound_platform(self):
        """An ALL record reaches every target, so without a platform it would certify anything."""
        anywhere = source_record(
            source_class="model_card",
            applicability=applicability(
                version={"scope": "ALL"}, device_class="ALL", subject_scope="ALL"
            ),
            excerpt="--gpu-memory-utilization 0.70 (platform-independent)",
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [anywhere["record_id"]]
        )
        broken = dict(confounder(), evidence_record_ids=[anywhere["record_id"]])
        draft = bare_blocked_draft(known_confounders=[broken])
        with pytest.raises(CampaignCellError, match="no valid Column or Candidate was supplied"):
            cc.seal_campaign_cell(
                draft,
                evidence_records=EVIDENCE + [anywhere],
                manifests=[manifest],
            )

    def test_a_column_alone_binds_the_platform(self):
        draft = bare_blocked_draft(known_confounders=[confounder()])
        record = cc.seal_campaign_cell(
            draft, column=COLUMN, evidence_records=EVIDENCE, manifests=[MANIFEST]
        )
        assert record["known_confounders"] == [confounder()]

    def test_a_candidate_alone_binds_the_platform(self):
        draft = bare_blocked_draft(known_confounders=[confounder()])
        record = cc.seal_campaign_cell(
            draft, candidate=CANDIDATE, evidence_records=EVIDENCE, manifests=[MANIFEST]
        )
        assert record["known_confounders"] == [confounder()]

    def test_a_completion_alone_does_not_bind_the_platform(self):
        """A blocked completion needs no candidate, so this isolates the platform rule."""
        blocked = blocked_completion()
        draft = bare_blocked_draft(
            known_confounders=[confounder()], completion_ref=blocked["record_digest"]
        )
        with pytest.raises(CampaignCellError, match="does not substitute for one"):
            cc.seal_campaign_cell(
                draft,
                completion=blocked,
                evidence_records=EVIDENCE,
                manifests=[MANIFEST],
            )

    def test_a_disagreeing_column_and_candidate_refuse(self):
        elsewhere = candidate_fixture(platform_class="proart_p16")
        draft = bare_blocked_draft(
            known_confounders=[confounder()],
            candidate_decision_id=elsewhere["candidate_decision_id"],
            candidate_decision_ref=elsewhere["record_digest"],
        )
        with pytest.raises(CampaignCellError, match="disagree on platform_class"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                candidate=elsewhere,
                evidence_records=EVIDENCE,
                manifests=[MANIFEST],
            )

    def test_a_bare_blocked_cell_still_needs_nothing(self):
        record = blocked_cell()
        assert cc.validate_campaign_cell(record) is record

    def test_the_certifier_refuses_a_null_platform_directly(self):
        with pytest.raises(content.CampaignCellContentError, match="bound platform_class"):
            content.certify_cell_content(cell(), EVIDENCE, [MANIFEST], None)


class TestDerivationLineage:
    def _derived_decision(self, derived_id):
        return {
            "context_cap": {
                "decision_kind": "DERIVED_CONSTRAINT",
                "evidence_record_ids": [],
                "derivation_record_ids": [derived_id],
                "rationale": "the context floor follows from the native window",
            }
        }

    def test_a_fully_closed_derivation_passes(self):
        record = cell(
            profile_input=profile_input(
                decision_map=self._derived_decision(EV_DERIVED["record_id"])
            )
        )
        assert cc.validate_campaign_cell(record, **dependencies()) is record

    def test_an_unmanifested_derivation_input_refuses(self):
        orphan = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.71 (never manifested)",
        )
        derived = derived_record(inputs=[orphan["record_id"]], applicability=reaching())
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [derived["record_id"]]
        )
        draft = bare_blocked_draft(
            profile_input=profile_input(
                decision_map=self._derived_decision(derived["record_id"])
            )
        )
        with pytest.raises(CampaignCellError, match="derivation input of .* no supplied SEALED manifest carries"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [orphan, derived],
                manifests=[manifest],
            )

    def test_a_missing_derivation_input_refuses(self):
        absent = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.72 (never supplied)",
        )
        derived = derived_record(inputs=[absent["record_id"]], applicability=reaching())
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [derived["record_id"], absent["record_id"]]
        )
        draft = bare_blocked_draft(
            profile_input=profile_input(
                decision_map=self._derived_decision(derived["record_id"])
            )
        )
        # AP-3 owns resolvability of a derivation's inputs and refuses first.
        with pytest.raises(CampaignCellError, match=r"whose input\(s\) do not resolve"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [derived],
                manifests=[manifest],
            )

    def test_an_unreachable_derivation_input_refuses(self):
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.05"}),
            excerpt="--gpu-memory-utilization 0.73 (another build)",
        )
        derived = derived_record(inputs=[stray["record_id"]], applicability=reaching())
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [derived["record_id"], stray["record_id"]]
        )
        draft = bare_blocked_draft(
            profile_input=profile_input(
                decision_map=self._derived_decision(derived["record_id"])
            )
        )
        with pytest.raises(CampaignCellError, match="derivation input of .* does not reach runtime_target"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [stray, derived],
                manifests=[manifest],
            )

    def test_a_transitive_derivation_is_followed_to_its_root(self):
        orphan = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.74 (never manifested root)",
        )
        inner = derived_record(inputs=[orphan["record_id"]], applicability=reaching())
        outer = derived_record(
            inputs=[inner["record_id"]],
            applicability=reaching(),
            claim={"kind": "FACT", "value": 131072},
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [inner["record_id"], outer["record_id"]]
        )
        draft = bare_blocked_draft(
            profile_input=profile_input(
                decision_map=self._derived_decision(outer["record_id"])
            )
        )
        with pytest.raises(CampaignCellError, match="derivation input of .* no supplied SEALED manifest carries"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [orphan, inner, outer],
                manifests=[manifest],
            )

    def test_the_closure_reports_what_it_reached(self):
        evidence = content.index_evidence(EVIDENCE)
        covered = content.manifested_record_ids([MANIFEST])
        reached = content.close_derivation_lineage(
            [EV_DERIVED["record_id"]],
            "profile_input evidence",
            cell()["runtime_target"],
            evidence,
            covered,
            "dgx_spark",
        )
        assert reached == [EV_MODEL_CARD["record_id"]]

    def test_a_non_derived_record_needs_no_closure(self):
        evidence = content.index_evidence(EVIDENCE)
        covered = content.manifested_record_ids([MANIFEST])
        assert content.close_derivation_lineage(
            [EV_MODEL_CARD["record_id"]],
            "profile_input evidence",
            cell()["runtime_target"],
            evidence,
            covered,
            "dgx_spark",
        ) == []


class TestModuleOwnership:
    def test_the_content_contract_owns_its_constants(self):
        for name in (
            "PROFILE_INPUT_FIELDS",
            "FORBIDDEN_PROFILE_INPUT_FIELDS",
            "PROFILE_INPUT_EVIDENCE_KEYS",
            "CONFOUNDER_FIELDS",
            "RETRY_OPTION_FIELDS",
            "FORBIDDEN_RETRY_OPTION_FIELDS",
            "RETRY_FROZEN_PATHS",
        ):
            assert hasattr(content, name)

    @pytest.mark.parametrize(
        "name",
        [
            "CONFOUNDER_FIELDS",
            "RETRY_OPTION_FIELDS",
            "FORBIDDEN_RETRY_OPTION_FIELDS",
            "PROFILE_INPUT_FIELDS",
            "FORBIDDEN_PROFILE_INPUT_FIELDS",
            "RETRY_FROZEN_PATHS",
        ],
    )
    def test_the_envelope_re_exports_nothing(self, name):
        """One owner per constant: a second name is a second contract waiting to drift."""
        assert not hasattr(cc, name)

    def test_the_content_error_surfaces_as_a_cell_error(self):
        assert content.CampaignCellContentError is not CampaignCellError
        with pytest.raises(CampaignCellError, match="exactly one technical_config path"):
            cc.seal_campaign_cell(
                cell_draft(retry_option_set=[dict(retry_option(), load_bearing_change={})]),
                **dependencies(),
            )


class TestContentCertificationDoesNotMutate:
    def test_certifying_leaves_the_cell_and_dependencies_untouched(self):
        record = cell(
            profile_input=profile_input(
                decision_map={
                    "context_cap": {
                        "decision_kind": "DERIVED_CONSTRAINT",
                        "evidence_record_ids": [],
                        "derivation_record_ids": [EV_DERIVED["record_id"]],
                        "rationale": "the context floor follows from the native window",
                    }
                }
            )
        )
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(deps))
        cc.validate_campaign_cell(record, **deps)
        assert (record, deps) == before

    def test_the_closure_does_not_mutate_the_evidence_index(self):
        evidence = content.index_evidence(EVIDENCE)
        before = copy.deepcopy(evidence)
        content.close_derivation_lineage(
            [EV_DERIVED["record_id"]],
            "profile_input evidence",
            cell()["runtime_target"],
            evidence,
            content.manifested_record_ids([MANIFEST]),
            "dgx_spark",
        )
        assert evidence == before


class TestCarriedDerivationClosure:
    """Every evidence-bound structure goes through one binding path, so a derivation named
    by a confounder or a retry option is followed exactly as one named by a Profile Input."""

    def _orphaned_derivation(self, *, reaching_root=True, target_key=None):
        """A manifested derivation whose root is supplied but never manifested."""
        root = source_record(
            source_class="model_card",
            applicability=(
                reaching() if reaching_root else applicability(version={"scope": "EXACT", "exact": "26.05"})
            ),
            excerpt=f"--gpu-memory-utilization 0.6{int(reaching_root)} (root)",
            target_key=GMU,
        )
        derived = derived_record(
            inputs=[root["record_id"]],
            applicability=reaching(),
            target_key=GMU if target_key is None else target_key,
            claim={"kind": "FACT", "value": 0.79},
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [derived["record_id"]]
        )
        return root, derived, manifest

    def _manifested_derivation(self, *, target_key=None, claim=None):
        """A derivation whose root is supplied, manifested and reaching."""
        root = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.68 (closed root)",
            target_key=GMU,
        )
        derived = derived_record(
            inputs=[root["record_id"]],
            applicability=reaching(),
            target_key=GMU if target_key is None else target_key,
            claim={"kind": "FACT", "value": 0.78} if claim is None else claim,
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [root["record_id"], derived["record_id"]]
        )
        return root, derived, manifest

    def test_a_retry_option_derivation_with_an_unmanifested_root_refuses(self):
        root, derived, manifest = self._orphaned_derivation()
        option = retry_option(evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(
            profile_input=profile_input(), retry_option_set=[option]
        )
        with pytest.raises(
            CampaignCellError,
            match=r"retry_option_set\[0\].evidence_record_ids derivation input of .* no supplied "
            "SEALED manifest carries",
        ):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [root, derived],
                manifests=[manifest],
            )

    def test_a_confounder_derivation_with_an_unmanifested_root_refuses(self):
        root, derived, manifest = self._orphaned_derivation()
        broken = dict(confounder(), evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(known_confounders=[broken])
        with pytest.raises(
            CampaignCellError,
            match=r"known_confounders\[0\].evidence_record_ids derivation input of .* no supplied "
            "SEALED manifest carries",
        ):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [root, derived],
                manifests=[manifest],
            )

    def test_a_retry_option_derivation_with_an_unreachable_root_refuses(self):
        root, derived, manifest = self._orphaned_derivation(reaching_root=False)
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [root["record_id"], derived["record_id"]]
        )
        option = retry_option(evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(
            profile_input=profile_input(), retry_option_set=[option]
        )
        with pytest.raises(
            CampaignCellError, match="derivation input of .* does not reach runtime_target"
        ):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [root, derived],
                manifests=[manifest],
            )

    def test_a_confounder_derivation_with_an_unreachable_root_refuses(self):
        root, derived, manifest = self._orphaned_derivation(reaching_root=False)
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE]
            + [root["record_id"], derived["record_id"]]
        )
        broken = dict(confounder(), evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(known_confounders=[broken])
        with pytest.raises(
            CampaignCellError, match="derivation input of .* does not reach runtime_target"
        ):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [root, derived],
                manifests=[manifest],
            )

    def test_a_fully_closed_retry_derivation_passes(self):
        root, derived, manifest = self._manifested_derivation()
        option = retry_option(evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(
            profile_input=profile_input(), retry_option_set=[option]
        )
        record = cc.seal_campaign_cell(
            draft,
            column=COLUMN,
            evidence_records=EVIDENCE + [root, derived],
            manifests=[manifest],
        )
        assert record["retry_option_set"] == [option]

    def test_a_fully_closed_confounder_derivation_passes(self):
        root, derived, manifest = self._manifested_derivation()
        bound = dict(confounder(), evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(known_confounders=[bound])
        record = cc.seal_campaign_cell(
            draft,
            column=COLUMN,
            evidence_records=EVIDENCE + [root, derived],
            manifests=[manifest],
        )
        assert record["known_confounders"] == [bound]

    def test_a_derivation_may_back_a_retry_option_without_a_kind_rule(self):
        """No record-kind restriction was added: a Derived Assertion supports a path the
        same way a Source Assertion does, through the Target Definition registry."""
        root, derived, manifest = self._manifested_derivation()
        assert derived["record_kind"] == "DERIVED_ASSERTION"
        assert content.evidence_targets_path(derived, RETRY_PATH)

    def test_a_derivation_targeting_another_path_still_refuses(self):
        root, derived, manifest = self._manifested_derivation(
            target_key="vllm.max_num_batched_tokens", claim={"kind": "FACT", "value": 4096}
        )
        option = retry_option(evidence_record_ids=[derived["record_id"]])
        draft = bare_blocked_draft(
            profile_input=profile_input(), retry_option_set=[option]
        )
        with pytest.raises(CampaignCellError, match="do not target .* Target Definition registry"):
            cc.seal_campaign_cell(
                draft,
                column=COLUMN,
                evidence_records=EVIDENCE + [root, derived],
                manifests=[manifest],
            )

    def test_one_binding_path_serves_every_structure(self):
        evidence = content.index_evidence(EVIDENCE)
        covered = content.manifested_record_ids([MANIFEST])
        reached = content.bind_evidence(
            [EV_DERIVED["record_id"]],
            "any structure",
            cell()["runtime_target"],
            evidence,
            covered,
            "dgx_spark",
        )
        assert reached == [EV_MODEL_CARD["record_id"]]


class TestDirectCertifierBoundary:
    @pytest.mark.parametrize("platform_class", ["dgx-spark", "DGX_SPARK", "", "ALL", 1])
    def test_an_invalid_platform_class_refuses(self, platform_class):
        with pytest.raises(content.CampaignCellContentError, match="platform_class must be one of"):
            content.certify_cell_content(cell(), EVIDENCE, [MANIFEST], platform_class)

    def test_a_null_platform_class_refuses(self):
        with pytest.raises(content.CampaignCellContentError, match="bound platform_class"):
            content.certify_cell_content(cell(), EVIDENCE, [MANIFEST], None)

    @pytest.mark.parametrize("platform_class", PLATFORMS)
    def test_the_closed_vocabulary_is_the_shared_one(self, platform_class):
        assert platform_class in PLATFORMS
        assert content.PLATFORMS is PLATFORMS

    def test_a_valid_platform_class_certifies(self):
        assert content.certify_cell_content(cell(), EVIDENCE, [MANIFEST], "dgx_spark") is None
