# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Campaign Cell v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.CampaignCellV1Tests"
# FilePath: "tests/e3/test_campaign_cell_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Campaign Cell: identity and digest, reading-ref binding to the exact
#   Column/Candidate/Completion readings, exact baseline and deviation target binding with
#   closed selector matching, and the CELL_READY gate that re-proves the Completion.
# Version: "0.1.0"
# DocID: "6e319aed3f277c1febd1f070717d4fa70adf11b96a32ce840ce5761e536870e5"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.HarvestPreparationV1", "E3.LlmacContracts.CampaignCellV1TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import harvest_preparation_v1 as hp
from Gepetto.E3.llmac.contracts.campaign_cell_v1 import CampaignCellError

from .campaign_cell_v1_test_support import (
    COMPLETION,
    COMPLETION_REF,
    DEVICE_REF,
    HYPOTHESIS_REF,
    blocked_cell,
    cell,
    cell_draft,
    confounder,
    dependencies,
    retry_option,
)
from .campaign_preparation_v1_test_support import column_draft, exact, supplemental_draft
from .campaign_preparation_v1_test_support import column as column_fixture
from .campaign_preparation_v1_test_support import deviation as deviation_fixture
from .corpus_v2_test_support import GEMMA, GEMMA4_CU130, NEMOTRON, NGC_2606
from .harvest_preparation_v1_test_support import (
    AGENT_AUTHORITY,
    CANDIDATE,
    COLUMN,
    EV_MODEL_CARD,
    blocked_completion,
    candidate,
    runtime_target,
)
from .profile_v1_test_support import technical_config

DEVIATION_TARGET = runtime_target(version="gemma4-cu130", digest=GEMMA4_CU130)


def stamped(**kwargs):
    """A structurally perfect, correctly stamped cell that was never certified."""
    draft = cell_draft(**kwargs)
    draft[cc.CELL_ID_FIELD] = cc.compute_cell_id(draft)
    draft[cc.RECORD_DIGEST_FIELD] = cc.compute_record_digest(draft)
    return draft


class TestCampaignCellEnvelope:
    def test_a_valid_ready_cell_validates(self):
        record = cell()
        assert cc.validate_campaign_cell(record, **dependencies()) is record

    def test_the_field_set_carries_both_ids_and_both_reading_refs(self):
        assert cc.CELL_FIELDS == (
            "cell_schema_version",
            "cell_id",
            "record_digest",
            "supersedes",
            "column_id",
            "column_ref",
            "candidate_decision_id",
            "candidate_decision_ref",
            "artifact_identity",
            "runtime_target",
            "profile_variant",
            "effective_evidence_view_ref",
            "harvest_completion_ref",
            "conflict_refs",
            "known_confounders",
            "hypothesis_refs",
            "profile_input",
            "retry_option_set",
            "device_descriptor_ref",
            "storage_observation_ref",
            "verdict",
            "blockers",
        )

    def test_the_cell_verdicts_are_the_v03_preparation_verdicts(self):
        assert cc.CELL_VERDICTS == (cc.CELL_READY,) + cc.CELL_BLOCKERS
        assert set(cc.CELL_BLOCKERS) == {
            "BLOCKED_CANDIDACY",
            "BLOCKED_CATALOG",
            "BLOCKED_CONFLICT",
            "BLOCKED_DESCRIPTOR",
            "BLOCKED_DEVICE",
            "BLOCKED_ENVIRONMENT",
            "BLOCKED_EVIDENCE",
            "BLOCKED_PROFILE",
            "BLOCKED_STORAGE",
        }

    @pytest.mark.parametrize("field", cc.FORBIDDEN_CELL_FIELDS)
    def test_a_downstream_or_lifecycle_field_refuses_by_name(self, field):
        record = dict(cell())
        record[field] = "x"
        with pytest.raises(CampaignCellError, match="downstream or lifecycle"):
            cc.validate_campaign_cell(record)

    @pytest.mark.parametrize(
        "field", ["future_profile_record_id", "future_catalog_binding", "future_handoff"]
    )
    def test_a_future_slot_refuses(self, field):
        record = dict(cell())
        record[field] = None
        with pytest.raises(CampaignCellError, match="future slot"):
            cc.validate_campaign_cell(record)

    def test_the_profile_record_and_handoff_stay_absent(self):
        for absent in ("profile_record_id", "catalog_binding_ref", "resolved_launch_ref", "handoff"):
            assert absent not in cc.CELL_FIELDS
            assert absent in cc.FORBIDDEN_CELL_FIELDS

    def test_a_blocked_cell_validates_without_dependencies(self):
        record = blocked_cell(profile_input=None, hypothesis_refs=(), device_descriptor_ref=None)
        assert cc.validate_campaign_cell(record) is record

    def test_a_blocked_verdict_without_blockers_refuses(self):
        with pytest.raises(CampaignCellError, match="requires at least one blocker"):
            cc.seal_campaign_cell(cell_draft(verdict="BLOCKED_EVIDENCE"))

    def test_tampering_invalidates_the_digest_without_consulting_dependencies(self):
        record = dict(cell(), effective_evidence_view_ref="view:other")
        with pytest.raises(CampaignCellError, match="record_digest does not reproduce"):
            cc.validate_campaign_cell(record)


class TestCampaignCellIdentity:
    def test_identity_is_the_five_stated_inputs(self):
        assert cc.CELL_IDENTITY_FIELDS == (
            "column_id",
            "artifact_identity",
            "runtime_target",
            "profile_variant",
            "cell_schema_version",
        )

    def test_the_reading_refs_stay_out_of_the_business_identity(self):
        for ref in ("column_ref", "candidate_decision_ref", "harvest_completion_ref"):
            assert ref not in cc.CELL_IDENTITY_FIELDS

    def test_the_verdict_and_hypotheses_stay_out_of_identity(self):
        ready = cell()
        blocked = blocked_cell(
            verdict="BLOCKED_PROFILE",
            blockers=["BLOCKED_PROFILE"],
            profile_input=None,
            hypothesis_refs=(),
        )
        assert ready["cell_id"] == blocked["cell_id"]
        assert ready["record_digest"] != blocked["record_digest"]

    def test_another_runtime_target_image_moves_the_cell_id(self):
        first = cell()
        second = blocked_cell(verdict="BLOCKED_DEVICE", runtime_target=DEVIATION_TARGET)
        assert first["cell_id"] != second["cell_id"]


class TestReadingRefBinding:
    def test_the_cell_carries_the_exact_dependency_readings(self):
        record = cell()
        assert record["column_ref"] == COLUMN["record_digest"]
        assert record["candidate_decision_ref"] == CANDIDATE["record_digest"]
        assert record["harvest_completion_ref"] == COMPLETION["record_digest"]

    def test_a_matching_column_id_with_the_wrong_reading_refuses(self):
        record = stamped(column_ref="a" * 64)
        with pytest.raises(CampaignCellError, match="column_ref .* does not match"):
            cc.validate_campaign_cell(record, **dependencies())

    def test_a_matching_candidate_id_with_the_wrong_reading_refuses(self):
        record = stamped(candidate_decision_ref="a" * 64)
        with pytest.raises(CampaignCellError, match="candidate_decision_ref .* does not match"):
            cc.validate_campaign_cell(record, **dependencies())

    def test_a_superseding_column_reading_refuses_the_old_ref(self):
        successor = column_fixture(opened_at="2026-07-27T09:00:00Z")
        assert successor["column_id"] == COLUMN["column_id"]
        assert successor["record_digest"] != COLUMN["record_digest"]
        record = cell()
        with pytest.raises(CampaignCellError, match="column_ref"):
            cc.validate_campaign_cell(record, **dependencies(column=successor))

    def test_the_completion_ref_is_the_reading_not_the_business_id(self):
        record = stamped(completion_ref=COMPLETION["harvest_completion_id"])
        with pytest.raises(CampaignCellError, match="harvest_completion_ref .* does not match"):
            cc.validate_campaign_cell(record, **dependencies())

    def test_a_mismatched_candidate_refuses(self):
        other = candidate(artifact=NEMOTRON)
        record = cell()
        with pytest.raises(CampaignCellError, match="candidate_decision_id .* does not match"):
            cc.validate_campaign_cell(record, **dependencies(candidate=other))


class TestExactColumnBinding:
    def test_the_baseline_target_binds(self):
        record = cell()
        assert cc.matches_baseline(COLUMN, record["runtime_target"])

    def test_the_same_digest_under_another_runtime_version_refuses(self):
        record = blocked_cell(
            verdict="BLOCKED_DEVICE", runtime_target=runtime_target(version="26.05", digest=NGC_2606)
        )
        with pytest.raises(CampaignCellError, match="is neither the column baseline"):
            cc.validate_campaign_cell(record, column=COLUMN)

    def test_the_same_version_under_another_digest_refuses(self):
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=runtime_target(version="26.06", digest=GEMMA4_CU130),
        )
        with pytest.raises(CampaignCellError, match="is neither the column baseline"):
            cc.validate_campaign_cell(record, column=COLUMN)

    def test_a_column_family_mismatch_refuses(self):
        other = column_fixture(runtime_family="trtllm", baseline_runtime_version="1.3.0rc22")
        record = cell()
        with pytest.raises(CampaignCellError, match="does not match the supplied column"):
            cc.validate_campaign_cell(record, **dependencies(column=other))

    def test_a_base_pass_may_use_an_applicable_frozen_deviation(self):
        column = column_fixture(deviations=[deviation_fixture()])
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        assert cc.validate_campaign_cell(record, column=column) is record

    def test_a_deviation_for_another_subject_refuses(self):
        column = column_fixture(
            deviations=[deviation_fixture(subject_selectors=[exact(NEMOTRON)])]
        )
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        with pytest.raises(CampaignCellError, match="nor an applicable frozen deviation"):
            cc.validate_campaign_cell(record, column=column)

    def test_a_deviation_at_another_runtime_version_refuses(self):
        column = column_fixture(deviations=[deviation_fixture(runtime_version="gemma4-cu129")])
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        with pytest.raises(CampaignCellError, match="nor an applicable frozen deviation"):
            cc.validate_campaign_cell(record, column=column)


class TestSelectorMatching:
    def test_exact_matches_only_the_named_artifact(self):
        assert cc.subject_matches_selector({"scope": "EXACT", "artifact_identity": GEMMA}, GEMMA, "Gemma-4")
        assert not cc.subject_matches_selector(
            {"scope": "EXACT", "artifact_identity": NEMOTRON}, GEMMA, "Gemma-4"
        )

    def test_family_matches_the_model_family(self):
        selector = {"scope": "FAMILY", "model_family": "Gemma-4"}
        assert cc.subject_matches_selector(selector, GEMMA, "Gemma-4")
        assert not cc.subject_matches_selector(selector, GEMMA, "Qwen3.6")

    def test_all_matches_anything(self):
        assert cc.subject_matches_selector({"scope": "ALL"}, NEMOTRON, "anything")

    def test_the_scope_set_is_closed(self):
        assert cc.SUBJECT_SCOPES == ("ALL", "EXACT", "FAMILY")

    def test_a_family_deviation_admits_the_family_member(self):
        column = column_fixture(
            deviations=[deviation_fixture(subject_selectors=[{"scope": "FAMILY", "model_family": "Gemma-4"}])]
        )
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        assert cc.validate_campaign_cell(record, column=column) is record


class TestSupplementalPassBinding:
    def _column(self, **kwargs):
        return cprep.seal_column_preparation(supplemental_draft(**kwargs))

    def test_a_supplemental_pass_binds_its_own_deviation(self):
        column = self._column()
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        assert cc.validate_campaign_cell(record, column=column) is record

    def test_a_supplemental_pass_refuses_a_baseline_target(self):
        column = self._column()
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        with pytest.raises(CampaignCellError, match="matches the column baseline"):
            cc.validate_campaign_cell(record, column=column)

    def test_a_supplemental_pass_refuses_a_subject_outside_its_scope(self):
        column = self._column(
            selectors=[exact(NEMOTRON)],
            deviations=[deviation_fixture(subject_selectors=[exact(NEMOTRON)])],
        )
        record = blocked_cell(
            verdict="BLOCKED_DEVICE",
            runtime_target=DEVIATION_TARGET,
            column_id=column["column_id"],
            column_ref=column["record_digest"],
        )
        with pytest.raises(CampaignCellError, match="outside the supplemental pass_scope"):
            cc.validate_campaign_cell(record, column=column)


class TestCellReadyGate:
    def test_cell_ready_demands_every_dependency_record(self):
        record = cell()
        with pytest.raises(CampaignCellError, match="without the dependency record"):
            cc.validate_campaign_cell(record)

    @pytest.mark.parametrize("missing", cc.CELL_DEPENDENCY_KINDS)
    def test_cell_ready_names_the_missing_dependency(self, missing):
        record = cell()
        deps = dependencies()
        deps[missing] = None
        with pytest.raises(CampaignCellError, match=missing):
            cc.validate_campaign_cell(record, **deps)

    def test_the_dependency_set_is_the_seven_stated_classes(self):
        assert cc.CELL_DEPENDENCY_KINDS == (
            "candidate",
            "column",
            "completion",
            "evidence_records",
            "issue_sweep",
            "manifests",
            "steps",
        )

    @pytest.mark.parametrize("decision", [cprep.DEFERRED, cprep.EVIDENCE_ONLY])
    def test_a_non_admitted_candidate_cannot_yield_cell_ready(self, decision):
        proposal = candidate(decision=decision, authority=AGENT_AUTHORITY)
        with pytest.raises(CampaignCellError, match="requires an ADMITTED candidate"):
            cc.seal_campaign_cell(
                cell_draft(
                    candidate_decision_id=proposal["candidate_decision_id"],
                    candidate_decision_ref=proposal["record_digest"],
                ),
                **dependencies(candidate=proposal),
            )

    def test_a_blocked_harvest_completion_cannot_yield_cell_ready(self):
        blocked = blocked_completion()
        record = stamped(completion_ref=blocked["record_digest"])
        with pytest.raises(CampaignCellError, match="requires a COMPLETE harvest completion"):
            cc.validate_campaign_cell(record, **dependencies(completion=blocked))

    def test_cell_ready_cannot_bypass_the_completion_proof(self):
        """A stamped COMPLETE whose summary lies must not carry a cell to CELL_READY."""
        lying = dict(COMPLETION)
        lying["source_class_results"] = copy.deepcopy(COMPLETION["source_class_results"])
        lying["source_class_results"]["known_issues"]["status"] = hp.STATUS_ASSERTED
        lying[hp.RECORD_DIGEST_FIELD] = hp.compute_record_digest(lying)
        record = stamped(completion_ref=lying[hp.RECORD_DIGEST_FIELD])
        with pytest.raises(CampaignCellError, match="claims ASSERTED but .* carries status"):
            cc.validate_campaign_cell(record, **dependencies(completion=lying))

    def test_cell_ready_re_proves_the_completion_against_the_same_records(self):
        record = cell()
        with pytest.raises(CampaignCellError, match="does not supply referenced record"):
            cc.validate_campaign_cell(record, **dependencies(evidence_records=[EV_MODEL_CARD]))

    def test_cell_ready_requires_a_hypothesis(self):
        with pytest.raises(CampaignCellError, match="requires at least one hypothesis_ref"):
            cc.seal_campaign_cell(cell_draft(hypothesis_refs=()), **dependencies())

    def test_cell_ready_requires_a_profile_input(self):
        with pytest.raises(CampaignCellError, match="requires a profile_input"):
            cc.seal_campaign_cell(cell_draft(profile_input=None), **dependencies())

    def test_cell_ready_forbids_open_conflicts(self):
        with pytest.raises(CampaignCellError, match="forbids unresolved conflict_refs"):
            cc.seal_campaign_cell(
                cell_draft(conflict_refs=[EV_MODEL_CARD["record_id"]]), **dependencies()
            )

    def test_cell_ready_forbids_blockers(self):
        with pytest.raises(CampaignCellError, match="forbids blockers"):
            cc.seal_campaign_cell(cell_draft(blockers=["BLOCKED_DEVICE"]), **dependencies())

    @pytest.mark.parametrize("field", cc.CELL_READY_REQUIRED_REFS)
    def test_cell_ready_requires_the_bound_device_and_storage_refs(self, field):
        with pytest.raises(CampaignCellError, match="requires bound reference"):
            cc.seal_campaign_cell(cell_draft(**{field: None}), **dependencies())

    def test_a_complete_harvest_with_h1_and_profile_input_permits_cell_ready(self):
        record = cell()
        assert record["verdict"] == cc.CELL_READY
        assert record["hypothesis_refs"] == [HYPOTHESIS_REF]
        assert record["device_descriptor_ref"] == DEVICE_REF
        assert record["harvest_completion_ref"] == COMPLETION_REF


class TestCampaignCellAxes:
    def test_the_runtime_target_subject_must_match_the_artifact(self):
        with pytest.raises(CampaignCellError, match="does not match artifact_identity"):
            cc.seal_campaign_cell(cell_draft(runtime_target=runtime_target(artifact=NEMOTRON)))

    def test_the_runtime_target_variant_must_match_the_profile_variant(self):
        with pytest.raises(CampaignCellError, match="does not match profile_variant"):
            cc.seal_campaign_cell(cell_draft(runtime_target=runtime_target(variant="default")))

    def test_the_runtime_target_is_validated_by_the_manifest_contract(self):
        broken = dict(runtime_target())
        broken.pop("image_digest")
        with pytest.raises(CampaignCellError, match="runtime_target"):
            cc.seal_campaign_cell(cell_draft(runtime_target=broken))

    def test_a_mismatched_completion_scope_refuses(self):
        record = cell()
        other = blocked_completion(runtime_target=runtime_target(version="26.05"))
        with pytest.raises(CampaignCellError, match="harvest_completion_ref .* does not match"):
            cc.validate_campaign_cell(record, **dependencies(completion=other))


class TestProfileInputAndRetryOptions:
    def test_profile_input_is_validated_by_the_ap3_helper(self):
        broken = dict(technical_config())
        broken.pop("parser")
        with pytest.raises(CampaignCellError, match="not AP-3-expressible"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken))

    def test_a_deployment_local_profile_input_refuses(self):
        broken = dict(technical_config(), image_tag="nvcr.io/nvidia/vllm:26.06-py3")
        with pytest.raises(CampaignCellError, match="not AP-3-expressible"):
            cc.seal_campaign_cell(cell_draft(profile_input=broken))

    def test_profile_input_carries_no_profile_record_identity(self):
        record = cell()
        assert "profile_record_id" not in record["profile_input"]
        assert "startup_profile_hash" not in record["profile_input"]

    def test_a_retry_option_must_bind_evidence(self):
        option = dict(retry_option(), evidence_record_ids=[])
        with pytest.raises(CampaignCellError, match="must not be empty"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]))

    def test_an_empty_load_bearing_change_refuses(self):
        option = dict(retry_option(), load_bearing_change={})
        with pytest.raises(CampaignCellError, match="at least one change"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]))

    @pytest.mark.parametrize("field", cc.FORBIDDEN_RETRY_OPTION_FIELDS)
    def test_a_retry_option_carrying_hypothesis_state_refuses(self, field):
        option = dict(retry_option())
        option[field] = "x"
        with pytest.raises(CampaignCellError, match="hypothesis or attempt field"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[option]))

    def test_retry_options_must_be_canonically_sorted(self):
        one = retry_option()
        two = retry_option(change={"vllm.max_model_len": 32768}, rationale="context floor")
        ordered = sorted([one, two], key=cprep.selector_order)
        with pytest.raises(CampaignCellError, match="sorted by canonical form"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=list(reversed(ordered))))

    def test_a_repeated_retry_option_refuses(self):
        with pytest.raises(CampaignCellError, match="must not repeat"):
            cc.seal_campaign_cell(cell_draft(retry_option_set=[retry_option(), retry_option()]))

    def test_a_confounder_must_bind_evidence(self):
        broken = dict(confounder(), evidence_record_ids=[])
        with pytest.raises(CampaignCellError, match="must not be empty"):
            cc.seal_campaign_cell(cell_draft(known_confounders=[broken]))

    def test_a_confounder_field_set_is_exact(self):
        broken = dict(confounder(), severity="high")
        with pytest.raises(CampaignCellError, match="unknown field"):
            cc.seal_campaign_cell(cell_draft(known_confounders=[broken]))

    def test_confounders_may_be_empty(self):
        record = cell(known_confounders=[])
        assert record["known_confounders"] == []


class TestValidatorsDoNotMutate:
    def test_cell_validation_leaves_the_record_and_dependencies_untouched(self):
        record = cell()
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(deps))
        cc.validate_campaign_cell(record, **deps)
        assert (record, deps) == before

    def test_sealing_a_cell_never_touches_the_draft(self):
        draft = cell_draft(verdict="BLOCKED_DEVICE", blockers=["BLOCKED_DEVICE"])
        before = copy.deepcopy(draft)
        sealed = cc.seal_campaign_cell(draft)
        assert draft == before
        assert "cell_id" not in draft
        assert sealed is not draft

    def test_a_rejected_seal_leaves_the_draft_untouched(self):
        draft = cell_draft(conflict_refs=[EV_MODEL_CARD["record_id"]])
        before = copy.deepcopy(draft)
        with pytest.raises(CampaignCellError):
            cc.seal_campaign_cell(draft, **dependencies())
        assert draft == before

    def test_a_non_mapping_record_refuses(self):
        with pytest.raises(CampaignCellError, match="must be a mapping"):
            cc.validate_campaign_cell(["not", "a", "record"])


class TestSharedRules:
    def test_the_digest_rule_is_shared_across_the_ap4_contracts(self):
        assert cc.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE == hp.RECORD_DIGEST_RULE
        assert cc.compute_record_digest is cprep.compute_record_digest

    def test_the_completion_reaches_only_the_blockers_a_harvest_can_conclude(self):
        assert set(hp.COMPLETION_TERMINAL_BLOCKERS) < set(cc.CELL_BLOCKERS)
        assert hp.COMPLETION_TERMINAL_BLOCKERS == (
            "BLOCKED_CONFLICT",
            "BLOCKED_ENVIRONMENT",
            "BLOCKED_EVIDENCE",
        )

    def test_the_cell_id_rule_is_named_and_versioned(self):
        assert cc.CELL_ID_RULE == "llmac-cell-id@v1"

    def test_the_business_id_differs_from_the_digest(self):
        record = cell()
        assert record["cell_id"] != record["record_digest"]

    def test_the_artifact_fixture_stays_shared(self):
        assert cell()["artifact_identity"] == GEMMA
        assert column_draft()["baseline_image_digest"] == NGC_2606
