# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Hypothesis v1 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.HypothesisV1Tests"
# FilePath: "tests/e3/test_hypothesis_v1_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-27"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for Hypothesis Specification and Hypothesis Authorization: exact fields,
#   identity and digest, ordinal conditionals, H1 bound to the Cell's exact declaration,
#   retries held inside the Cell, evidence closure, and the operator-only gate.
# Version: "0.2.0"
# DocID: "42d26f55ee43ed8cc99b41fa1589f0547106fe2407d2f4bbecb93772986bb249"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.HypothesisV1", "E3.LlmacContracts.CampaignCellContentV1", "E3.LlmacContracts.CampaignCellV1", "E3.LlmacContracts.CampaignPreparationV1", "E3.LlmacContracts.ProfileV1", "E3.Llmac.Validity", "E3.LlmacContracts.HypothesisV1TestSupport", "E3.LlmacContracts.CampaignCellV1TestSupport", "E3.LlmacContracts.HarvestPreparationV1TestSupport", "E3.LlmacContracts.ProfileV1TestSupport", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import campaign_cell_content_v1 as content
from Gepetto.E3.llmac.contracts import campaign_preparation_v1 as cprep
from Gepetto.E3.llmac.contracts import hypothesis_v1 as hy
from Gepetto.E3.llmac.contracts import profile_v1 as pf
from Gepetto.E3.llmac.contracts.hypothesis_v1 import HypothesisError
from Gepetto.E3.llmac.validity import FAILURE_CLASSES

from .campaign_cell_v1_test_support import BASE_GMU, RETRY_GMU, RETRY_PATH, blocked_cell
from .corpus_v2_test_support import (
    GEMMA4_CU130,
    NEMOTRON,
    applicability,
    derived_record,
    source_record,
)
from .harvest_preparation_v1_test_support import (
    EV_CONTAINER_DOCS,
    EV_MODEL_CARD,
    EVIDENCE,
    MANIFEST,
    reaching,
    runtime_target,
    sealed_manifest,
)
from .hypothesis_v1_test_support import (
    AGENT,
    BLOCKED_COMPLETION,
    CELL,
    CELL_ID,
    H1,
    H2,
    OBSERVED_PROBLEM,
    OPERATOR,
    PREPARED_PROFILE,
    RETRY_CHANGE,
    RETRY_PROFILE,
    authorization,
    authorization_draft,
    cell,
    declaring_cell,
    dependencies,
    hypothesis,
    hypothesis_draft,
    moved_platform,
    moved_quantization,
    open_manifest_cell,
    profile_at,
    stamp,
)
from .profile_v1_test_support import GMU, technical_config


def stamped(**kwargs):
    """A structurally perfect, correctly stamped hypothesis that was never certified."""
    draft = hypothesis_draft(**kwargs)
    draft[hy.HYPOTHESIS_ID_FIELD] = hy.compute_hypothesis_id(draft)
    draft[hy.RECORD_DIGEST_FIELD] = hy.compute_record_digest(draft)
    return draft


def _reseal(profile: dict) -> dict:
    """Re-derive both AP-3 stamps after a fixture edit."""
    record = dict(profile)
    record[pf.STARTUP_HASH_FIELD] = pf.startup_profile_hash(record["technical_config"])
    record.pop(pf.PROFILE_RECORD_ID_FIELD, None)
    record[pf.PROFILE_RECORD_ID_FIELD] = pf.compute_profile_record_id(record)
    return record


def stamped_authorization(**kwargs):
    draft = authorization_draft(**kwargs)
    draft[hy.AUTHORIZATION_ID_FIELD] = hy.compute_authorization_id(draft)
    draft[hy.RECORD_DIGEST_FIELD] = hy.compute_record_digest(draft)
    return draft


class TestHypothesisEnvelope:
    def test_a_valid_h1_validates(self):
        assert hy.validate_hypothesis(H1, **dependencies()) is H1

    def test_a_valid_h2_validates(self):
        assert hy.validate_hypothesis(H2, **dependencies(profile=RETRY_PROFILE)) is H2

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert hy.HYPOTHESIS_FIELDS == (
            "hypothesis_schema_version",
            "hypothesis_id",
            "record_digest",
            "supersedes",
            "cell_id",
            "ordinal",
            "observed_problem_ref",
            "failure_class",
            "falsifiable_hypothesis",
            "load_bearing_change",
            "expected_counter_observation",
            "startup_profile_hash",
            "evidence_record_ids",
        )

    def test_an_unknown_field_refuses(self):
        with pytest.raises(HypothesisError, match="unknown field"):
            hy.validate_hypothesis(dict(H1, notes="x"), **dependencies())

    def test_a_missing_field_refuses(self):
        record = dict(H1)
        record.pop("expected_counter_observation")
        with pytest.raises(HypothesisError, match="missing required field"):
            hy.validate_hypothesis(record, **dependencies())

    @pytest.mark.parametrize("field", hy.FORBIDDEN_HYPOTHESIS_FIELDS)
    def test_an_authorization_or_lifecycle_field_refuses(self, field):
        with pytest.raises(HypothesisError, match="authorization or lifecycle"):
            hy.validate_hypothesis(dict(H1, **{field: "x"}), **dependencies())

    def test_a_foreign_schema_version_refuses(self):
        with pytest.raises(HypothesisError, match="hypothesis_schema_version"):
            hy.seal_hypothesis(hypothesis_draft(hypothesis_schema_version=2), **dependencies())

    def test_tampering_invalidates_the_digest(self):
        record = dict(H1, falsifiable_hypothesis="quietly rewritten")
        with pytest.raises(HypothesisError, match="record_digest does not reproduce"):
            hy.validate_hypothesis(record, **dependencies())

    def test_a_malformed_supersedes_refuses(self):
        with pytest.raises(HypothesisError, match="supersedes"):
            hy.seal_hypothesis(hypothesis_draft(supersedes="earlier"), **dependencies())

    def test_a_predecessor_digest_is_accepted(self):
        successor = hypothesis(
            supersedes=H1["record_digest"],
            falsifiable_hypothesis="a sharper reading of the same test",
        )
        assert successor["hypothesis_id"] == H1["hypothesis_id"]
        assert successor["record_digest"] != H1["record_digest"]


class TestHypothesisIdentity:
    def test_identity_is_the_four_stated_inputs(self):
        assert hy.HYPOTHESIS_IDENTITY_FIELDS == (
            "cell_id",
            "ordinal",
            "startup_profile_hash",
            "hypothesis_schema_version",
        )

    def test_prose_and_evidence_stay_out_of_identity(self):
        for content_only in (
            "falsifiable_hypothesis",
            "expected_counter_observation",
            "evidence_record_ids",
            "observed_problem_ref",
            "failure_class",
            "load_bearing_change",
        ):
            assert content_only not in hy.HYPOTHESIS_IDENTITY_FIELDS

    def test_the_ordinal_moves_the_identity(self):
        assert H1["hypothesis_id"] != H2["hypothesis_id"]

    def test_the_startup_hash_moves_the_identity(self):
        assert PREPARED_PROFILE["startup_profile_hash"] != RETRY_PROFILE["startup_profile_hash"]
        assert H1["startup_profile_hash"] != H2["startup_profile_hash"]

    def test_a_stated_id_that_does_not_reproduce_refuses(self):
        record = dict(H1, hypothesis_id="0" * 64)
        record["record_digest"] = hy.compute_record_digest(record)
        with pytest.raises(HypothesisError, match="hypothesis_id does not reproduce"):
            hy.validate_hypothesis(record, **dependencies())

    def test_the_business_id_differs_from_the_digest(self):
        assert H1["hypothesis_id"] != H1["record_digest"]


class TestOrdinalConditionals:
    def test_the_ordinals_are_closed(self):
        assert hy.ORDINALS == (1, 2, 3)
        assert hy.ORDINAL_FIRST == 1
        assert hy.RETRY_ORDINALS == (2, 3)

    @pytest.mark.parametrize("ordinal", [0, 4, "1", True, None])
    def test_an_out_of_range_ordinal_refuses(self, ordinal):
        with pytest.raises(HypothesisError, match="ordinal"):
            hy.seal_hypothesis(hypothesis_draft(ordinal=ordinal), **dependencies())

    def test_h1_carries_no_observed_problem(self):
        assert H1["observed_problem_ref"] is None
        assert H1["failure_class"] is None
        assert H1["load_bearing_change"] == {}

    def test_h1_with_an_observed_problem_refuses(self):
        with pytest.raises(HypothesisError, match="forbids an observed_problem_ref"):
            hy.seal_hypothesis(
                hypothesis_draft(observed_problem_ref=OBSERVED_PROBLEM), **dependencies()
            )

    def test_h1_with_a_failure_class_refuses(self):
        with pytest.raises(HypothesisError, match="forbids a failure_class"):
            hy.seal_hypothesis(hypothesis_draft(failure_class="OOM"), **dependencies())

    def test_h1_with_a_load_bearing_change_refuses(self):
        with pytest.raises(HypothesisError, match="forbids a load_bearing_change"):
            hy.seal_hypothesis(
                hypothesis_draft(load_bearing_change=dict(RETRY_CHANGE)), **dependencies()
            )

    @pytest.mark.parametrize("ordinal", hy.RETRY_ORDINALS)
    def test_a_retry_ordinal_requires_an_observed_problem(self, ordinal):
        with pytest.raises(HypothesisError, match="observed_problem_ref"):
            hy.seal_hypothesis(
                hypothesis_draft(ordinal=ordinal, observed_problem_ref=None),
                **dependencies(profile=RETRY_PROFILE),
            )

    @pytest.mark.parametrize("ordinal", hy.RETRY_ORDINALS)
    def test_a_retry_ordinal_requires_a_known_failure_class(self, ordinal):
        with pytest.raises(HypothesisError, match="failure_class must be one of"):
            hy.seal_hypothesis(
                hypothesis_draft(ordinal=ordinal, failure_class="SOMETHING_ELSE"),
                **dependencies(profile=RETRY_PROFILE),
            )

    def test_the_failure_vocabulary_is_the_shared_one(self):
        assert H2["failure_class"] in FAILURE_CLASSES

    def test_a_retry_with_two_paths_refuses(self):
        change = dict(RETRY_CHANGE, context_cap="model_default")
        with pytest.raises(HypothesisError, match="exactly one technical_config path"):
            hy.seal_hypothesis(
                hypothesis_draft(ordinal=2, load_bearing_change=change),
                **dependencies(profile=RETRY_PROFILE),
            )

    def test_a_retry_with_no_change_refuses(self):
        with pytest.raises(HypothesisError, match="exactly one technical_config path"):
            hy.seal_hypothesis(
                hypothesis_draft(ordinal=2, load_bearing_change={}),
                **dependencies(profile=RETRY_PROFILE),
            )

    @pytest.mark.parametrize("field", ["falsifiable_hypothesis", "expected_counter_observation"])
    def test_empty_prose_refuses(self, field):
        with pytest.raises(HypothesisError, match=field):
            hy.seal_hypothesis(hypothesis_draft(**{field: "   "}), **dependencies())

    def test_empty_evidence_refuses(self):
        with pytest.raises(HypothesisError, match="must not be empty"):
            hy.seal_hypothesis(hypothesis_draft(evidence_record_ids=[]), **dependencies())

    def test_unsorted_evidence_refuses(self):
        record = stamped(evidence_record_ids=None)
        record["evidence_record_ids"] = ["b" * 64, "a" * 64]
        with pytest.raises(HypothesisError, match="must be sorted"):
            hy.validate_hypothesis(record, **dependencies())


class TestDependencyCertification:
    def test_the_nine_dependency_classes_are_declared(self):
        assert hy.HYPOTHESIS_DEPENDENCY_KINDS == (
            "candidate",
            "cell",
            "column",
            "completion",
            "evidence_records",
            "issue_sweep",
            "manifests",
            "profile",
            "steps",
        )

    @pytest.mark.parametrize("missing", hy.HYPOTHESIS_DEPENDENCY_KINDS)
    def test_a_missing_dependency_class_refuses(self, missing):
        with pytest.raises(HypothesisError, match=f"dependency class\\(es\\): {missing}"):
            hy.validate_hypothesis(H1, **dependencies(**{missing: None}))

    def test_a_bare_hypothesis_cannot_be_certified(self):
        with pytest.raises(HypothesisError, match="cannot be certified without"):
            hy.validate_hypothesis(H1)

    def test_the_cell_is_revalidated_through_its_own_contract(self):
        broken = dict(CELL, effective_evidence_view_ref="view:other")
        with pytest.raises(HypothesisError, match="campaign_cell is invalid"):
            hy.validate_hypothesis(H1, **dependencies(cell=broken))

    def test_a_wrong_cell_id_refuses(self):
        other = blocked_cell(
            profile_variant="vision", runtime_target=runtime_target(variant="vision")
        )
        assert other["cell_id"] != CELL_ID
        record = stamped(cell_id=other["cell_id"])
        with pytest.raises(HypothesisError, match="cell_id .* does not match the supplied cell"):
            hy.validate_hypothesis(record, **dependencies())

    def test_the_profile_is_revalidated_through_ap3(self):
        broken = dict(PREPARED_PROFILE, readiness_policy=[])
        with pytest.raises(HypothesisError, match="profile is invalid"):
            hy.validate_hypothesis(H1, **dependencies(profile=broken))

    def test_a_profile_for_another_artifact_refuses(self):
        scope = dict(PREPARED_PROFILE["profile_scope"], artifact_identity=NEMOTRON)
        config = technical_config(
            parameters={GMU: {"mode": "EXPLICIT", "value": BASE_GMU}},
            model_binding={
                "artifact_identity": NEMOTRON,
                "quantization_build": "NVFP4",
                "binding_kind": "hf_snapshot",
                "logical_reference": "cache:other",
            },
        )
        other = pf.validate_profile(
            _reseal(dict(PREPARED_PROFILE, profile_scope=scope, technical_config=config)),
            records=EVIDENCE,
        )
        record = stamped(startup_profile_hash=other["startup_profile_hash"])
        with pytest.raises(HypothesisError, match="artifact_identity .* does not match the cell"):
            hy.validate_hypothesis(record, **dependencies(profile=other))

    def test_a_profile_for_another_image_refuses(self):
        config = technical_config(
            parameters={GMU: {"mode": "EXPLICIT", "value": BASE_GMU}},
            runtime={"family": "vllm", "image_digest": GEMMA4_CU130, "launch_mode": "served"},
        )
        other = _reseal(dict(PREPARED_PROFILE, technical_config=config))
        record = stamped(startup_profile_hash=other["startup_profile_hash"])
        with pytest.raises(HypothesisError, match="image_digest .* does not match runtime_target"):
            hy.validate_hypothesis(record, **dependencies(profile=other))

    def test_a_startup_hash_that_is_not_the_profiles_refuses(self):
        record = stamped(startup_profile_hash=RETRY_PROFILE["startup_profile_hash"])
        with pytest.raises(HypothesisError, match="does not match the supplied Profile Record"):
            hy.validate_hypothesis(record, **dependencies())


class TestFirstOrdinalRunsThePreparedProfile:
    def test_h1_matches_the_ephemeral_profile_of_the_cell_input(self):
        prepared = content.ephemeral_profile(CELL["profile_input"])
        assert PREPARED_PROFILE[pf.PROFILE_RECORD_ID_FIELD] == prepared[pf.PROFILE_RECORD_ID_FIELD]
        assert PREPARED_PROFILE[pf.STARTUP_HASH_FIELD] == prepared[pf.STARTUP_HASH_FIELD]

    def test_h1_on_another_profile_refuses(self):
        other = profile_at(RETRY_GMU)
        record = stamped(startup_profile_hash=other["startup_profile_hash"])
        with pytest.raises(HypothesisError, match="must run the cell's prepared profile_input"):
            hy.validate_hypothesis(record, **dependencies(profile=other))

    def test_h1_on_a_cell_without_a_profile_input_refuses(self):
        bare = blocked_cell(runtime_target=CELL["runtime_target"])
        record = stamped(cell_id=bare["cell_id"])
        with pytest.raises(HypothesisError, match="requires the cell to carry a profile_input"):
            hy.validate_hypothesis(record, **dependencies(cell=bare))

    def test_a_retry_is_not_held_to_the_prepared_profile(self):
        assert H2["startup_profile_hash"] == RETRY_PROFILE["startup_profile_hash"]
        assert hy.validate_hypothesis(H2, **dependencies(profile=RETRY_PROFILE)) is H2


class TestFirstOrdinalIsTheCellDeclaration:
    def test_the_exact_reading_passes(self):
        assert H1[hy.RECORD_DIGEST_FIELD] in CELL["hypothesis_refs"]
        assert hy.validate_hypothesis(H1, **dependencies()) is H1

    def test_an_absent_reading_refuses(self):
        with pytest.raises(HypothesisError, match="must be a hypothesis the cell declares"):
            hy.validate_hypothesis(H1, **dependencies(cell=cell()))

    def test_the_business_id_does_not_satisfy_the_reference(self):
        """hypothesis_id names the object across H1 readings; only a digest names a reading."""
        assert H1["hypothesis_id"] != H1[hy.RECORD_DIGEST_FIELD]
        declared = cell(hypothesis_refs=[H1["hypothesis_id"]])
        with pytest.raises(HypothesisError, match="must be a hypothesis the cell declares"):
            hy.validate_hypothesis(H1, **dependencies(cell=declared))

    def test_another_reading_of_the_same_hypothesis_does_not_satisfy_it(self):
        successor = stamp(
            hypothesis_draft(
                supersedes=H1[hy.RECORD_DIGEST_FIELD],
                falsifiable_hypothesis="a sharper reading of the same test",
            )
        )
        assert successor["hypothesis_id"] == H1["hypothesis_id"]
        with pytest.raises(HypothesisError, match="must be a hypothesis the cell declares"):
            hy.validate_hypothesis(successor, **dependencies())
        assert hy.validate_hypothesis(successor, **dependencies(cell=declaring_cell(successor)))

    def test_a_retry_need_not_be_declared(self):
        assert H2[hy.RECORD_DIGEST_FIELD] not in CELL["hypothesis_refs"]
        assert hy.validate_hypothesis(H2, **dependencies(profile=RETRY_PROFILE)) is H2


class TestRetryClaimMatchesItsProfile:
    def test_the_exact_replacement_passes(self):
        change = H2["load_bearing_change"]
        path = next(iter(change))
        assert content.resolve_config_path(RETRY_PROFILE["technical_config"], path) == (
            True,
            change[path],
        )
        assert hy.validate_hypothesis(H2, **dependencies(profile=RETRY_PROFILE)) is H2

    def test_a_path_the_profile_does_not_have_refuses(self):
        change = {"parameters.vllm.max_num_batched_tokens": 4096}
        record = stamped(ordinal=2, load_bearing_change=change)
        with pytest.raises(HypothesisError, match="is not a path in the supplied Profile Record"):
            hy.validate_hypothesis(record, **dependencies(profile=RETRY_PROFILE))

    def test_a_profile_carrying_another_value_refuses(self):
        change = {RETRY_PATH: {"mode": "EXPLICIT", "value": 0.70}}
        record = stamped(ordinal=2, load_bearing_change=change)
        with pytest.raises(HypothesisError, match="but the Profile Record this hypothesis names"):
            hy.validate_hypothesis(record, **dependencies(profile=RETRY_PROFILE))

    def test_the_prepared_value_is_not_the_replacement(self):
        """The claim is read against the post-change Profile, so pointing the hypothesis at
        the cell's prepared Profile refuses even though the path exists in both."""
        record = stamped(ordinal=2, startup_profile_hash=PREPARED_PROFILE["startup_profile_hash"])
        with pytest.raises(HypothesisError, match="but the Profile Record this hypothesis names"):
            hy.validate_hypothesis(record, **dependencies(profile=PREPARED_PROFILE))


class TestRetryStaysInsideTheCell:
    def test_another_platform_refuses(self):
        other = moved_platform(RETRY_PROFILE)
        assert other["startup_profile_hash"] == RETRY_PROFILE["startup_profile_hash"]
        with pytest.raises(HypothesisError, match="supplied Profile Record profile_scope"):
            hy.validate_hypothesis(H2, **dependencies(profile=other))

    def test_another_quantization_build_refuses(self):
        other = moved_quantization(RETRY_GMU)
        record = stamped(ordinal=2, startup_profile_hash=other["startup_profile_hash"])
        with pytest.raises(
            HypothesisError, match="moves model_binding.quantization_build .* not a retry"
        ):
            hy.validate_hypothesis(record, **dependencies(profile=other))

    def test_a_cell_without_a_prepared_profile_input_refuses(self):
        bare = blocked_cell()
        record = stamped(ordinal=2)
        with pytest.raises(HypothesisError, match="requires the cell to carry a profile_input"):
            hy.validate_hypothesis(record, **dependencies(cell=bare, profile=RETRY_PROFILE))

    def test_the_platform_is_read_off_a_validated_column(self):
        broken = dict(dependencies()["column"], platform_class="proart_p16")
        with pytest.raises(HypothesisError, match="column_preparation is invalid"):
            hy.validate_hypothesis(H2, **dependencies(column=broken, profile=RETRY_PROFILE))

    def test_the_frozen_axes_are_the_cell_contracts(self):
        assert content.RETRY_FROZEN_PATHS == (
            "model_binding.artifact_identity",
            "model_binding.quantization_build",
            "runtime.family",
            "runtime.image_digest",
        )


class TestEvidenceBinding:
    def test_an_unsupplied_evidence_record_refuses(self):
        record = stamped(evidence_record_ids=["a" * 64])
        with pytest.raises(HypothesisError, match="not supplied as an Evidence Record"):
            hy.validate_hypothesis(record, **dependencies(cell=declaring_cell(record)))

    def test_an_unmanifested_evidence_record_refuses(self):
        stray = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.81 (never manifested)",
        )
        record = stamped(evidence_record_ids=[stray["record_id"]])
        with pytest.raises(HypothesisError, match="no supplied SEALED manifest carries"):
            hy.validate_hypothesis(
                record,
                **dependencies(
                    cell=declaring_cell(record), evidence_records=EVIDENCE + [stray]
                ),
            )

    def test_an_unreachable_evidence_record_refuses(self):
        """An extra manifest needs a cell whose Completion is BLOCKED; a COMPLETE one closes
        its manifest set exactly and would report the surplus manifest instead."""
        stray = source_record(
            source_class="model_card",
            applicability=applicability(version={"scope": "EXACT", "exact": "26.05"}),
            excerpt="--gpu-memory-utilization 0.82 (another build)",
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [stray["record_id"]]
        )
        records = EVIDENCE + [stray]
        record = stamped(evidence_record_ids=[stray["record_id"]])
        open_cell = open_manifest_cell(
            hypothesis_refs=[record[hy.RECORD_DIGEST_FIELD]],
            evidence_records=records,
            manifests=[MANIFEST, manifest],
        )
        with pytest.raises(HypothesisError, match="does not reach runtime_target"):
            hy.validate_hypothesis(
                record,
                **dependencies(
                    cell=open_cell,
                    completion=BLOCKED_COMPLETION,
                    evidence_records=records,
                    manifests=[MANIFEST, manifest],
                ),
            )

    def test_a_derivation_is_followed_to_its_root(self):
        orphan = source_record(
            source_class="model_card",
            applicability=reaching(),
            excerpt="--gpu-memory-utilization 0.83 (unmanifested root)",
        )
        derived = derived_record(
            inputs=[orphan["record_id"]],
            applicability=reaching(),
            target_key=GMU,
            claim={"kind": "FACT", "value": 0.79},
        )
        manifest = sealed_manifest(
            [entry["record_id"] for entry in EVIDENCE] + [derived["record_id"]]
        )
        records = EVIDENCE + [orphan, derived]
        record = stamped(evidence_record_ids=[derived["record_id"]])
        open_cell = open_manifest_cell(
            hypothesis_refs=[record[hy.RECORD_DIGEST_FIELD]],
            evidence_records=records,
            manifests=[MANIFEST, manifest],
        )
        with pytest.raises(HypothesisError, match="no supplied SEALED manifest carries"):
            hy.validate_hypothesis(
                record,
                **dependencies(
                    cell=open_cell,
                    completion=BLOCKED_COMPLETION,
                    evidence_records=records,
                    manifests=[MANIFEST, manifest],
                ),
            )

    def test_evidence_of_any_source_class_is_accepted(self):
        """No kind or class rule is added here; only reach and manifest coverage."""
        record = hypothesis(evidence_record_ids=[EV_CONTAINER_DOCS["record_id"]])
        assert record["evidence_record_ids"] == [EV_CONTAINER_DOCS["record_id"]]


class TestAuthorizationEnvelope:
    def test_a_valid_authorization_validates(self):
        record = authorization()
        assert (
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())
            is record
        )

    def test_the_field_set_is_exact_and_ordered_as_specified(self):
        assert hy.AUTHORIZATION_FIELDS == (
            "authorization_schema_version",
            "hypothesis_authorization_id",
            "record_digest",
            "supersedes",
            "hypothesis_id",
            "hypothesis_ref",
            "cell_id",
            "startup_profile_hash",
            "authority_ref",
            "authorized_at",
        )

    def test_identity_is_the_hypothesis_plus_schema(self):
        assert hy.AUTHORIZATION_IDENTITY_FIELDS == (
            "hypothesis_id",
            "authorization_schema_version",
        )

    def test_a_re_reading_keeps_the_authorization_id(self):
        later = authorization(authorized_at="2026-07-27T10:00:00Z")
        first = authorization()
        assert later["hypothesis_authorization_id"] == first["hypothesis_authorization_id"]
        assert later["record_digest"] != first["record_digest"]

    def test_authorizing_another_hypothesis_moves_the_id(self):
        assert (
            authorization(record=H2)["hypothesis_authorization_id"]
            != authorization()["hypothesis_authorization_id"]
        )

    @pytest.mark.parametrize("field", hy.FORBIDDEN_AUTHORIZATION_FIELDS)
    def test_a_decision_or_lifecycle_field_refuses(self, field):
        record = dict(authorization(), **{field: "x"})
        with pytest.raises(HypothesisError, match="decision or lifecycle"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())

    def test_an_unknown_field_refuses(self):
        record = dict(authorization(), notes="x")
        with pytest.raises(HypothesisError, match="unknown field"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())

    def test_tampering_invalidates_the_digest(self):
        record = dict(authorization(), authorized_at="2026-07-27T11:00:00Z")
        with pytest.raises(HypothesisError, match="record_digest does not reproduce"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())


class TestAuthorizationBinding:
    def test_the_hypothesis_is_required(self):
        with pytest.raises(HypothesisError, match="without the hypothesis it authorizes"):
            hy.validate_hypothesis_authorization(authorization(), **dependencies())

    def test_the_hypothesis_is_recertified(self):
        broken = dict(H1, falsifiable_hypothesis="quietly rewritten")
        with pytest.raises(HypothesisError, match="record_digest does not reproduce"):
            hy.validate_hypothesis_authorization(
                authorization(), hypothesis=broken, **dependencies()
            )

    def test_a_wrong_reading_ref_refuses(self):
        record = stamped_authorization(hypothesis_ref="a" * 64)
        with pytest.raises(HypothesisError, match="hypothesis_ref .* does not match"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())

    def test_a_wrong_hypothesis_id_refuses(self):
        record = stamped_authorization(record=H2, hypothesis_ref=H1["record_digest"])
        with pytest.raises(HypothesisError, match="hypothesis_id .* does not match the supplied"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())

    @pytest.mark.parametrize("field", ["cell_id", "startup_profile_hash"])
    def test_a_disagreeing_axis_refuses(self, field):
        record = stamped_authorization(**{field: "c" * 64})
        with pytest.raises(HypothesisError, match=f"{field} does not match the supplied"):
            hy.validate_hypothesis_authorization(record, hypothesis=H1, **dependencies())

    def test_authorizing_a_retry_carries_its_own_hash(self):
        record = authorization(record=H2, profile=RETRY_PROFILE)
        assert record["startup_profile_hash"] == H2["startup_profile_hash"]


class TestAuthorizationAuthority:
    def test_the_operator_may_authorize(self):
        assert authorization()["authority_ref"] == OPERATOR

    def test_an_agent_cannot_authorize(self):
        with pytest.raises(HypothesisError, match="requires an authority kind"):
            hy.seal_hypothesis_authorization(
                authorization_draft(authority=AGENT), hypothesis=H1, **dependencies()
            )

    def test_a_vendor_cannot_authorize(self):
        vendor = {"kind": "VENDOR", "id": "org:nvidia"}
        with pytest.raises(HypothesisError, match="requires an authority kind"):
            hy.seal_hypothesis_authorization(
                authorization_draft(authority=vendor), hypothesis=H1, **dependencies()
            )

    def test_the_authorizing_kinds_are_the_shared_ones(self):
        assert cprep.AUTHORIZING_AUTHORITY_KINDS == ("OPERATOR",)

    def test_a_kind_and_namespace_mismatch_refuses(self):
        bad = {"kind": "OPERATOR", "id": "github:someone"}
        with pytest.raises(HypothesisError, match="authority_ref is invalid"):
            hy.seal_hypothesis_authorization(
                authorization_draft(authority=bad), hypothesis=H1, **dependencies()
            )

    @pytest.mark.parametrize(
        "stamp",
        ["2026-07-27T09:00:00+02:00", "2026-07-27 09:00:00Z", "2026-07-27T09:00Z", "2026-02-30T09:00:00Z"],
    )
    def test_a_non_utc_authorized_at_refuses(self, stamp):
        with pytest.raises(HypothesisError, match="authorized_at"):
            hy.seal_hypothesis_authorization(
                authorization_draft(authorized_at=stamp), hypothesis=H1, **dependencies()
            )


class TestValidatorsDoNotMutate:
    def test_hypothesis_validation_leaves_record_and_dependencies_untouched(self):
        deps = dependencies()
        before = (copy.deepcopy(H1), copy.deepcopy(deps))
        hy.validate_hypothesis(H1, **deps)
        assert (H1, deps) == before

    def test_authorization_validation_leaves_everything_untouched(self):
        record = authorization()
        deps = dependencies()
        before = (copy.deepcopy(record), copy.deepcopy(H1), copy.deepcopy(deps))
        hy.validate_hypothesis_authorization(record, hypothesis=H1, **deps)
        assert (record, H1, deps) == before

    def test_sealing_never_touches_the_draft(self):
        draft = hypothesis_draft()
        before = copy.deepcopy(draft)
        sealed = hy.seal_hypothesis(draft, **dependencies())
        assert draft == before
        assert "hypothesis_id" not in draft
        assert sealed is not draft

    def test_sealing_an_authorization_never_touches_the_draft(self):
        draft = authorization_draft()
        before = copy.deepcopy(draft)
        sealed = hy.seal_hypothesis_authorization(draft, hypothesis=H1, **dependencies())
        assert draft == before
        assert "hypothesis_authorization_id" not in draft
        assert sealed is not draft

    @pytest.mark.parametrize(
        "validator", [hy.validate_hypothesis, hy.validate_hypothesis_authorization]
    )
    def test_a_non_mapping_record_refuses(self, validator):
        with pytest.raises(HypothesisError, match="must be a mapping"):
            validator(["not", "a", "record"])


class TestSharedRules:
    def test_the_digest_rule_is_shared_across_the_ap4_contracts(self):
        assert hy.RECORD_DIGEST_RULE == cprep.RECORD_DIGEST_RULE
        assert hy.compute_record_digest is cprep.compute_record_digest

    def test_the_id_rules_are_named_and_versioned(self):
        assert hy.HYPOTHESIS_ID_RULE == "llmac-hypothesis-id@v1"
        assert hy.AUTHORIZATION_ID_RULE == "llmac-hypothesis-authorization-id@v1"

    def test_the_cell_dependency_set_is_the_cell_contracts(self):
        from Gepetto.E3.llmac.contracts import campaign_cell_v1 as cc

        assert hy.CELL_DEPENDENCY_KINDS is cc.CELL_DEPENDENCY_KINDS

    def test_applying_a_config_change_stays_private_to_the_cell_contract(self):
        """Only retry-option certification applies a change; a hypothesis names a Profile
        Record that already embodies one, so it has nothing to apply."""
        assert not hasattr(content, "apply_config_change")
        assert not hasattr(hy, "apply_config_change")

    def test_no_budget_or_attempt_vocabulary_is_declared(self):
        """AP-4c2 owns attempts, history eligibility and the three-hash budget."""
        for absent in ("ATTEMPT_DISPOSITIONS", "BUDGET_MAX", "CAUSAL_ATTEMPT"):
            assert not hasattr(hy, absent)

    def test_both_ordinals_sit_in_one_cell(self):
        assert H1["cell_id"] == H2["cell_id"] == CELL_ID
        assert EV_MODEL_CARD["record_id"] in H1["evidence_record_ids"]
