import json

import pytest

from Gepetto.E3.llmac import cli, harvest
from Gepetto.E3.llmac.harvest import HarvestValidationError

DROP = object()

REVISION = "b5f38c021d5e9ac761943255d7fc07c65adace8e"
IMAGE_DIGEST = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"

HF_REPO = {"locator_type": "hf_repo", "repo_id": "nvidia/Gemma-4-31B-IT-NVFP4", "revision": REVISION}
CONTAINER_IMAGE = {"locator_type": "container_image", "image_digest": IMAGE_DIGEST}
URL = {"locator_type": "url", "url": "https://example.invalid/notes"}

BASE = {
    "record_schema_version": 1,
    "applicability": {
        "model": "nvidia/Gemma-4-31B-IT-NVFP4",
        "runtime": "vllm",
        "platform": "dgx_spark",
    },
    "source_class": "model_card",
    "source_locator": HF_REPO,
    "source_digest": "sha256:11ee6c6c0b2a4d2f9b1c8e7a5d3f0a9b8c7d6e5f4a3b2c1d0e9f8a7b6c5d4e3f",
    "retrieved_at": "2026-07-25T10:00:00Z",
    "status": "FOUND",
    "excerpt": "Recommended --gpu-memory-utilization is 0.9 for this checkpoint.",
    "target": "kv_budget",
    "provenance_kind": "GUIDANCE_FACT",
    "evidence_tier": "OFFICIAL_DOC",
    "confidence": "HIGH",
    "supersedes": None,
}


def make(**overrides):
    """A valid record unless an override breaks it; record_id is sealed last."""
    record = {key: value for key, value in BASE.items()}
    record.update(overrides)
    record = {key: value for key, value in record.items() if value is not DROP}
    if "record_id" not in overrides:
        record["record_id"] = harvest.compute_record_id(record)
    return record


def absent_verified(**overrides):
    return make(**{
        "status": "ABSENT_VERIFIED",
        "excerpt": DROP,
        "search_scope": "model card README + config.json, full text",
        **overrides,
    })


def not_applicable(**overrides):
    return make(**{
        "status": "NOT_APPLICABLE",
        "excerpt": DROP,
        "reason": "Gemma-4 is not supported on this runtime (W2)",
        **overrides,
    })


def derived(**overrides):
    return make(**{
        "provenance_kind": "DERIVED_CONSTRAINT",
        "derivation_rule": "kv_budget = min(vendor_ceiling, physical_max)",
        "rule_version": "v1",
        **overrides,
    })


def runtime(value):
    return make(applicability={**BASE["applicability"], "runtime": value})


def platform(value):
    return make(applicability={**BASE["applicability"], "platform": value})


class TestTheBaselineRecordIsValid:
    @pytest.mark.parametrize("factory", [make, absent_verified, not_applicable, derived])
    def test_each_status_and_provenance_shape_validates(self, factory):
        record = factory()
        assert harvest.validate_record(record) is record

    def test_the_validator_returns_the_record_unchanged(self):
        record = make()
        before = json.dumps(record, sort_keys=True)
        harvest.validate_record(record)
        assert json.dumps(record, sort_keys=True) == before


class TestChange1ProvenanceKindRename:
    """Change 1: the field is `provenance_kind`; `parameter_provenance` is subjects.py's."""

    def test_the_field_is_named_provenance_kind(self):
        assert "provenance_kind" in harvest.REQUIRED_FIELDS
        assert harvest.validate_record(make())["provenance_kind"] == "GUIDANCE_FACT"

    def test_the_old_name_is_now_an_unknown_field(self):
        record = make(provenance_kind=DROP)
        record["parameter_provenance"] = "GUIDANCE_FACT"
        record["record_id"] = harvest.compute_record_id(record)
        with pytest.raises(HarvestValidationError, match="missing required field"):
            harvest.validate_record(record)

    def test_the_values_are_unchanged_by_the_rename(self):
        assert harvest.PROVENANCE_KINDS == (
            "GUIDANCE_FACT",
            "DERIVED_CONSTRAINT",
            "EMPIRICAL_OBSERVATION",
            "OPERATOR_OVERRIDE",
            "CONTRACT_DEFAULT",
        )

    def test_it_does_not_collide_with_the_subjects_module_name(self):
        from Gepetto.E3.llmac import subjects

        # Same domain, different shape: subjects owns a block, this owns a scalar. The
        # serialized record has no module to disambiguate it, so the names must differ.
        assert hasattr(subjects, "validate_parameter_provenance")
        assert "parameter_provenance" not in harvest.ALL_FIELDS


class TestChange2EvidenceTier:
    """Change 2: source rank is its own ordered field, implementing I8's hierarchy."""

    def test_the_tiers_are_i8s_hierarchy_in_order(self):
        assert harvest.EVIDENCE_TIERS == (
            "OFFICIAL_DOC",
            "REPRODUCIBLE_ISSUE",
            "INDEPENDENT_EVAL",
            "COMMUNITY_REPORT",
            "FORUM_LEAD",
        )

    def test_the_rank_order_is_strictly_descending_in_strength(self):
        ranks = [harvest.tier_rank(tier) for tier in harvest.EVIDENCE_TIERS]
        assert ranks == sorted(ranks)
        assert ranks == list(range(len(harvest.EVIDENCE_TIERS)))

    @pytest.mark.parametrize(
        "stronger,weaker",
        [
            ("OFFICIAL_DOC", "REPRODUCIBLE_ISSUE"),
            ("REPRODUCIBLE_ISSUE", "INDEPENDENT_EVAL"),
            ("INDEPENDENT_EVAL", "COMMUNITY_REPORT"),
            ("COMMUNITY_REPORT", "FORUM_LEAD"),
            ("OFFICIAL_DOC", "FORUM_LEAD"),
        ],
    )
    def test_a_consumer_can_compare_two_tiers(self, stronger, weaker):
        assert harvest.tier_rank(stronger) < harvest.tier_rank(weaker)

    def test_the_rank_is_an_ordinal_not_a_score(self):
        # Positions only; nothing claims OFFICIAL_DOC is "5x" a FORUM_LEAD.
        assert all(isinstance(harvest.tier_rank(t), int) for t in harvest.EVIDENCE_TIERS)

    def test_an_unknown_tier_has_no_rank(self):
        with pytest.raises(HarvestValidationError, match="evidence_tier must be one of"):
            harvest.tier_rank("BLOG_POST")

    @pytest.mark.parametrize("tier", list(harvest.EVIDENCE_TIERS))
    def test_every_tier_is_accepted_on_a_record(self, tier):
        assert harvest.validate_record(make(evidence_tier=tier))["evidence_tier"] == tier

    def test_tier_is_not_an_applicability_axis(self):
        # Change 2 splits source rank OUT of applicability; it must not creep back in.
        assert "evidence_tier" not in harvest.APPLICABILITY_FIELDS
        block = {**BASE["applicability"], "evidence_tier": "OFFICIAL_DOC"}
        with pytest.raises(HarvestValidationError, match="applicability has unknown"):
            harvest.validate_record(make(applicability=block))


class TestChange3Confidence:
    """Change 3: confidence is closed, and it answers a different question than the tier."""

    def test_confidence_is_a_closed_tuple(self):
        assert harvest.CONFIDENCES == ("HIGH", "MEDIUM", "LOW")

    @pytest.mark.parametrize("confidence", list(harvest.CONFIDENCES))
    def test_every_confidence_is_accepted(self, confidence):
        assert harvest.validate_record(make(confidence=confidence))["confidence"] == confidence

    def test_a_free_text_confidence_is_no_longer_accepted(self):
        with pytest.raises(HarvestValidationError, match="confidence must be one of"):
            harvest.validate_record(make(confidence="fairly sure"))

    @pytest.mark.parametrize(
        "tier,confidence",
        [
            ("OFFICIAL_DOC", "HIGH"),
            ("OFFICIAL_DOC", "LOW"),
            ("REPRODUCIBLE_ISSUE", "HIGH"),
            ("REPRODUCIBLE_ISSUE", "LOW"),
        ],
    )
    def test_tier_and_confidence_vary_independently(self, tier, confidence):
        # All four corners are legal: an official card can state TP=4 for a single-GPU
        # platform (OFFICIAL_DOC + LOW); one reproducible observation can be decisive for
        # one image (REPRODUCIBLE_ISSUE + HIGH).
        record = make(evidence_tier=tier, confidence=confidence)
        assert harvest.validate_record(record)

    def test_the_four_corners_are_four_distinct_records(self):
        corners = {
            harvest.compute_record_id(make(evidence_tier=tier, confidence=confidence))
            for tier in ("OFFICIAL_DOC", "REPRODUCIBLE_ISSUE")
            for confidence in ("HIGH", "LOW")
        }
        assert len(corners) == 4


class TestChange4AuthorityRemoved:
    """Change 4: `authority` is gone by operator ruling, not by oversight."""

    def test_authority_is_not_a_field(self):
        assert "authority" not in harvest.ALL_FIELDS

    def test_a_record_carrying_authority_is_rejected(self):
        record = make()
        record["authority"] = "publisher"
        record["record_id"] = harvest.compute_record_id(record)
        with pytest.raises(HarvestValidationError, match="unknown field\\(s\\): authority"):
            harvest.validate_record(record)

    def test_a_record_without_authority_is_complete(self):
        assert harvest.validate_record(make())

    def test_source_class_still_carries_the_speaker(self):
        # The reason authority could go: three of four classes name their speaker.
        assert harvest.SOURCE_CLASSES == (
            "model_card",
            "vendor_playbook",
            "container_docs",
            "known_issues",
        )


class TestChange5LocatorUnion:
    """Change 5: discriminated union — the type selects the shape, and both must agree."""

    @pytest.mark.parametrize("locator", [HF_REPO, CONTAINER_IMAGE, URL])
    def test_each_variant_is_accepted(self, locator):
        assert harvest.validate_record(make(source_locator=locator))

    @pytest.mark.parametrize(
        "locator,optional,value",
        [
            (HF_REPO, "path_in_repo", "README.md"),
            (CONTAINER_IMAGE, "path_in_image", "/opt/nvidia/entrypoint.d/99-banner.txt"),
            (URL, "fragment", "#gpu-memory-utilization"),
        ],
    )
    def test_each_variant_accepts_its_optional_key(self, locator, optional, value):
        record = make(source_locator={**locator, optional: value})
        assert harvest.validate_record(record)["source_locator"][optional] == value

    def test_the_discriminator_is_required(self):
        bare = {key: value for key, value in HF_REPO.items() if key != "locator_type"}
        with pytest.raises(HarvestValidationError, match="missing required field: locator_type"):
            harvest.validate_record(make(source_locator=bare))

    def test_an_unlisted_locator_type_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="locator_type must be one of"):
            harvest.validate_record(make(source_locator={"locator_type": "ftp", "url": "x"}))

    @pytest.mark.parametrize(
        "locator,missing",
        [
            ({"locator_type": "hf_repo", "repo_id": "nvidia/x"}, "revision"),
            ({"locator_type": "hf_repo", "revision": REVISION}, "repo_id"),
            ({"locator_type": "container_image"}, "image_digest"),
            ({"locator_type": "url"}, "url"),
        ],
    )
    def test_a_missing_required_key_is_rejected(self, locator, missing):
        with pytest.raises(HarvestValidationError, match=f"missing required field\\(s\\): {missing}"):
            harvest.validate_record(make(source_locator=locator))

    def test_a_foreign_key_is_rejected(self):
        # url inside hf_repo: the key is real, but it belongs to another variant.
        locator = {**HF_REPO, "url": "https://example.invalid/x"}
        with pytest.raises(HarvestValidationError, match="belongs to locator_type 'url'"):
            harvest.validate_record(make(source_locator=locator))

    def test_a_foreign_optional_key_is_rejected_too(self):
        locator = {**HF_REPO, "path_in_image": "/opt/x"}
        with pytest.raises(HarvestValidationError, match="belongs to locator_type 'container_image'"):
            harvest.validate_record(make(source_locator=locator))

    def test_an_unknown_key_is_rejected(self):
        locator = {**HF_REPO, "branch": "main"}
        with pytest.raises(HarvestValidationError, match="unknown field: 'branch'"):
            harvest.validate_record(make(source_locator=locator))

    def test_discriminator_says_hf_repo_but_shape_is_container_image(self):
        locator = {"locator_type": "hf_repo", "image_digest": IMAGE_DIGEST}
        with pytest.raises(HarvestValidationError) as exc:
            harvest.validate_record(make(source_locator=locator))
        assert "hf_repo" in str(exc.value)

    def test_discriminator_says_container_image_but_shape_is_hf_repo(self):
        locator = {"locator_type": "container_image", "repo_id": "nvidia/x", "revision": REVISION}
        with pytest.raises(HarvestValidationError) as exc:
            harvest.validate_record(make(source_locator=locator))
        assert "container_image" in str(exc.value)

    def test_retrieved_at_is_no_longer_a_locator_key(self):
        # It is top-level only; source_digest is what pins the retrieved bytes.
        locator = {**URL, "retrieved_at": "2026-07-25T10:00:00Z"}
        with pytest.raises(HarvestValidationError, match="unknown field: 'retrieved_at'"):
            harvest.validate_record(make(source_locator=locator))
        assert "retrieved_at" in harvest.REQUIRED_FIELDS

    def test_key_set_equality_is_not_the_rule(self):
        # The whole point of change 5: a variant with its optional key is still that variant.
        assert harvest.validate_record(make(source_locator={**HF_REPO, "path_in_repo": "README.md"}))

    def test_an_empty_locator_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="missing required field: locator_type"):
            harvest.validate_record(make(source_locator={}))


class TestTheLocatorIsPartOfTheIdentity:
    def test_locator_type_is_committed_to_by_the_record_id(self):
        content = harvest.content_of(make())
        assert content["source_locator"]["locator_type"] == "hf_repo"

    def test_changing_an_optional_key_changes_the_record_id(self):
        without = harvest.compute_record_id(make(source_locator=HF_REPO))
        with_path = harvest.compute_record_id(
            make(source_locator={**HF_REPO, "path_in_repo": "README.md"})
        )
        assert without != with_path

    def test_changing_an_optional_keys_value_changes_the_record_id(self):
        readme = harvest.compute_record_id(
            make(source_locator={**HF_REPO, "path_in_repo": "README.md"})
        )
        config = harvest.compute_record_id(
            make(source_locator={**HF_REPO, "path_in_repo": "config.json"})
        )
        assert readme != config

    @pytest.mark.parametrize(
        "left,right",
        [(HF_REPO, CONTAINER_IMAGE), (HF_REPO, URL), (CONTAINER_IMAGE, URL)],
    )
    def test_switching_between_two_valid_locators_changes_the_record_id(self, left, right):
        assert harvest.compute_record_id(make(source_locator=left)) != harvest.compute_record_id(
            make(source_locator=right)
        )


class TestNearMissesOnEveryClosedVocabulary:
    """Every closed vocabulary must reject a case variant and a typo, not absorb them."""

    CASES = [
        ("status", "found", "Found"),
        ("source_class", "MODEL_CARD", "model_cart"),
        ("provenance_kind", "guidance_fact", "GUIDENCE_FACT"),
        ("evidence_tier", "official_doc", "OFFICAL_DOC"),
        ("confidence", "high", "HIGHH"),
    ]

    @pytest.mark.parametrize("field,case_variant,typo", CASES)
    def test_a_case_variant_is_rejected(self, field, case_variant, typo):
        with pytest.raises(HarvestValidationError, match=f"{field} must be one of"):
            harvest.validate_record(make(**{field: case_variant}))

    @pytest.mark.parametrize("field,case_variant,typo", CASES)
    def test_a_typo_is_rejected(self, field, case_variant, typo):
        with pytest.raises(HarvestValidationError, match=f"{field} must be one of"):
            harvest.validate_record(make(**{field: typo}))

    def test_a_locator_type_case_variant_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="locator_type must be one of"):
            harvest.validate_record(make(source_locator={**HF_REPO, "locator_type": "HF_REPO"}))

    def test_the_runtime_all_sentinel_is_case_sensitive_too(self):
        # `all` is not `ALL`, and the validator says so — differing record_ids would only
        # prove the two spellings are distinct, not that the wrong one is refused.
        assert harvest.RUNTIME_ALL == "ALL"
        with pytest.raises(HarvestValidationError, match="applicability.runtime must be one of"):
            harvest.validate_record(runtime("all"))
        assert harvest.validate_record(runtime("ALL"))


class TestRule1ConditionalRequirements:
    """Validator rule 1: excerpt / search_scope / derivation_rule are required-iff."""

    def test_found_without_an_excerpt_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'excerpt'"):
            harvest.validate_record(make(excerpt=DROP))

    def test_absent_verified_without_a_search_scope_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'search_scope'"):
            harvest.validate_record(absent_verified(search_scope=DROP))

    def test_derived_constraint_without_a_derivation_rule_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'derivation_rule'"):
            harvest.validate_record(derived(derivation_rule=DROP))

    def test_derived_constraint_without_a_rule_version_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="requires 'rule_version'"):
            harvest.validate_record(derived(rule_version=DROP))

    def test_an_excerpt_on_an_absent_verified_record_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="'excerpt' is not permitted"):
            harvest.validate_record(absent_verified(excerpt="something"))

    def test_a_search_scope_on_a_found_record_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="'search_scope' is not permitted"):
            harvest.validate_record(make(search_scope="everywhere"))

    def test_a_derivation_rule_without_derived_constraint_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="'derivation_rule' is not permitted"):
            harvest.validate_record(make(derivation_rule="x", rule_version="v1"))

    def test_the_conditional_message_names_the_renamed_field(self):
        with pytest.raises(HarvestValidationError, match="provenance_kind="):
            harvest.validate_record(make(excerpt=DROP))

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_conditional_does_not_satisfy_the_requirement(self, blank):
        with pytest.raises(HarvestValidationError, match="excerpt"):
            harvest.validate_record(make(excerpt=blank))


class TestRule2RuntimeAll:
    """Validator rule 2: runtime=ALL is legal and means reusable across runtime columns."""

    def test_runtime_all_is_legal(self):
        record = make(applicability={**BASE["applicability"], "runtime": harvest.RUNTIME_ALL})
        assert harvest.validate_record(record)["applicability"]["runtime"] == "ALL"

    @pytest.mark.parametrize("runtime", ["vllm", "sglang", "trtllm"])
    def test_a_named_runtime_binds_the_record_to_that_column(self, runtime):
        record = make(applicability={**BASE["applicability"], "runtime": runtime})
        assert harvest.validate_record(record)["applicability"]["runtime"] == runtime

    def test_all_and_a_named_runtime_are_different_records(self):
        bound = make(applicability={**BASE["applicability"], "runtime": "vllm"})
        reusable = make(applicability={**BASE["applicability"], "runtime": harvest.RUNTIME_ALL})
        assert bound["record_id"] != reusable["record_id"]

    @pytest.mark.parametrize("field", ["model", "runtime", "platform"])
    def test_every_applicability_axis_is_required(self, field):
        block = {k: v for k, v in BASE["applicability"].items() if k != field}
        with pytest.raises(HarvestValidationError, match="applicability missing"):
            harvest.validate_record(make(applicability=block))

    def test_an_unknown_applicability_axis_is_rejected(self):
        block = {**BASE["applicability"], "gpu": "GB10"}
        with pytest.raises(HarvestValidationError, match="applicability has unknown"):
            harvest.validate_record(make(applicability=block))


class TestTheApplicabilityVocabularyIsClosed:
    """Two of the three axes are closed sets; a typo must not become a bound value."""

    def test_the_runtime_families_are_the_imported_ones(self):
        from Gepetto.E3.llmac.ports import runtime_evidence

        # One vocabulary, imported — a private copy here would drift from the runtimes.
        assert harvest.RUNTIMES == runtime_evidence.RUNTIME_FAMILIES + (harvest.RUNTIME_ALL,)

    def test_the_platforms_are_the_two_campaign_classes(self):
        assert harvest.PLATFORMS == ("dgx_spark", "proart_p16")

    @pytest.mark.parametrize("value", ["vllm", "sglang", "trtllm", "ALL"])
    def test_an_accepted_runtime(self, value):
        assert harvest.validate_record(runtime(value))["applicability"]["runtime"] == value

    @pytest.mark.parametrize("value", ["all", "vLLM", "tensorrt", "", "   "])
    def test_a_rejected_runtime(self, value):
        with pytest.raises(HarvestValidationError, match="applicability.runtime must be one of"):
            harvest.validate_record(runtime(value))

    @pytest.mark.parametrize("value", ["dgx_spark", "proart_p16"])
    def test_an_accepted_platform(self, value):
        assert harvest.validate_record(platform(value))["applicability"]["platform"] == value

    @pytest.mark.parametrize(
        "value", ["dgx-spark", "spark", "Spark", "dgx spark", "spark-509a", "internal_2", ""]
    )
    def test_a_rejected_platform(self, value):
        # spark-509a is a device instance and internal_2 a governance slot; the axis holds
        # neither, it holds the hardware class.
        with pytest.raises(HarvestValidationError, match="applicability.platform must be one of"):
            harvest.validate_record(platform(value))

    def test_the_runtime_message_names_the_permitted_set(self):
        with pytest.raises(HarvestValidationError) as exc:
            harvest.validate_record(runtime("tensorrt"))
        assert all(name in str(exc.value) for name in harvest.RUNTIMES)

    def test_the_platform_message_names_the_permitted_set(self):
        with pytest.raises(HarvestValidationError) as exc:
            harvest.validate_record(platform("dgx-spark"))
        assert all(name in str(exc.value) for name in harvest.PLATFORMS)

    def test_the_model_axis_stays_open(self):
        # New candidates arrive continuously; exactness binds through the source locator.
        record = make(
            applicability={**BASE["applicability"], "model": "some-lab/Unseen-9B-Instruct-FP8"}
        )
        assert harvest.validate_record(record)["applicability"]["model"].startswith("some-lab/")

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_a_blank_model_is_still_rejected(self, blank):
        with pytest.raises(HarvestValidationError, match="applicability.model must be a non-empty"):
            harvest.validate_record(make(applicability={**BASE["applicability"], "model": blank}))


class TestRule3NotApplicableIsFirstClass:
    """Validator rule 3: NOT_APPLICABLE states unsupported-ness; it is not a gap."""

    def test_not_applicable_is_a_valid_status(self):
        assert harvest.validate_record(not_applicable())["status"] == "NOT_APPLICABLE"

    def test_it_requires_a_reason(self):
        with pytest.raises(HarvestValidationError, match="requires 'reason'"):
            harvest.validate_record(not_applicable(reason=DROP))

    def test_it_forbids_an_excerpt(self):
        with pytest.raises(HarvestValidationError, match="'excerpt' is not permitted"):
            harvest.validate_record(not_applicable(excerpt="quoted text"))

    def test_a_reason_is_not_permitted_on_the_other_statuses(self):
        with pytest.raises(HarvestValidationError, match="'reason' is not permitted"):
            harvest.validate_record(make(reason="because"))

    def test_the_w2_case_records_cleanly_on_both_unsupported_runtimes(self):
        for runtime in ("trtllm", "sglang"):
            record = not_applicable(applicability={**BASE["applicability"], "runtime": runtime})
            assert harvest.validate_record(record)["status"] == "NOT_APPLICABLE"


class TestRule4Determinism:
    """Validator rule 4: same content -> same record_id, key order irrelevant."""

    def test_the_same_content_yields_the_same_id(self):
        assert harvest.compute_record_id(make()) == harvest.compute_record_id(make())

    def test_key_order_does_not_change_the_id(self):
        record = make()
        shuffled = {key: record[key] for key in reversed(list(record))}
        assert harvest.compute_record_id(shuffled) == harvest.compute_record_id(record)
        assert harvest.validate_record(shuffled)

    def test_nested_key_order_does_not_change_the_id(self):
        record = make()
        flipped = dict(record)
        flipped["source_locator"] = {
            key: record["source_locator"][key] for key in reversed(list(record["source_locator"]))
        }
        assert harvest.compute_record_id(flipped) == harvest.compute_record_id(record)

    def test_a_content_change_changes_the_id(self):
        assert harvest.compute_record_id(make(target="context_cap")) != harvest.compute_record_id(make())

    def test_the_id_does_not_commit_to_itself(self):
        assert harvest.RECORD_ID_FIELD not in harvest.content_of(make())

    def test_a_stated_id_that_does_not_reproduce_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="does not reproduce"):
            harvest.validate_record(make(record_id="0" * 64))

    def test_editing_a_field_without_resealing_the_id_is_caught(self):
        tampered = make()
        tampered["confidence"] = "LOW"
        with pytest.raises(HarvestValidationError, match="does not reproduce"):
            harvest.validate_record(tampered)


class TestRule5UnknownFieldsAreRejected:
    """Validator rule 5: a typo must not silently become a new field."""

    def test_an_unknown_field_is_rejected(self):
        with pytest.raises(HarvestValidationError, match="unknown field\\(s\\): notes"):
            harvest.validate_record(make(notes="freeform"))

    def test_a_misspelled_known_field_is_rejected_rather_than_absorbed(self):
        with pytest.raises(HarvestValidationError, match="unknown field\\(s\\): exerpt"):
            harvest.validate_record(make(excerpt=DROP, exerpt="typo"))

    @pytest.mark.parametrize("field", sorted(harvest.REQUIRED_FIELDS))
    def test_every_required_field_is_actually_required(self, field):
        if field == harvest.RECORD_ID_FIELD:
            record = {k: v for k, v in make().items() if k != field}
        else:
            record = make(**{field: DROP})
        with pytest.raises(HarvestValidationError):
            harvest.validate_record(record)


class TestRule6Supersedes:
    """Validator rule 6: supersedes may only point at an existing record_id."""

    def test_null_supersedes_is_the_normal_case(self):
        assert harvest.validate_record(make())["supersedes"] is None

    def test_a_resolvable_pointer_passes(self):
        original = make()
        replacement = make(confidence="MEDIUM", supersedes=original["record_id"])
        assert [v.ok for v in harvest.validate_corpus([original, replacement])] == [True, True]

    def test_a_dangling_pointer_fails(self):
        verdicts = harvest.validate_corpus([make(supersedes="a" * 64)])
        assert verdicts[0].ok is False
        assert "not a record_id in this corpus" in verdicts[0].reason

    def test_the_superseded_record_is_not_edited_in_place(self):
        original = make()
        before = dict(original)
        replacement = make(confidence="MEDIUM", supersedes=original["record_id"])
        harvest.validate_corpus([original, replacement])
        assert original == before
        assert replacement["record_id"] != original["record_id"]

    def test_a_duplicate_record_id_is_rejected(self):
        record = make()
        verdicts = harvest.validate_corpus([record, dict(record)])
        assert verdicts[0].ok is True
        assert verdicts[1].ok is False
        assert "duplicate record_id" in verdicts[1].reason

    def test_order_does_not_matter_for_resolution(self):
        original = make()
        replacement = make(confidence="MEDIUM", supersedes=original["record_id"])
        assert all(v.ok for v in harvest.validate_corpus([replacement, original]))


class TestTheClosedVocabularies:
    @pytest.mark.parametrize("source_class", list(harvest.SOURCE_CLASSES))
    def test_each_mandatory_source_class_is_accepted(self, source_class):
        assert harvest.validate_record(make(source_class=source_class))

    @pytest.mark.parametrize("provenance", list(harvest.PROVENANCE_KINDS))
    def test_each_provenance_kind_is_accepted(self, provenance):
        factory = derived if provenance == harvest.PROVENANCE_DERIVED else make
        assert harvest.validate_record(factory(provenance_kind=provenance))

    @pytest.mark.parametrize("version", [0, 2, "1", 1.0, True, None])
    def test_only_schema_version_one_is_supported(self, version):
        with pytest.raises(HarvestValidationError, match="record_schema_version"):
            harvest.validate_record(make(record_schema_version=version))


class TestItReusesTheOneCanonicalizer:
    def test_the_record_id_is_the_identity_modules_digest(self):
        from Gepetto.E3.llmac import identity

        record = make()
        assert record["record_id"] == identity.sha256_id(harvest.content_of(record))

    def test_the_id_is_a_valid_gate_identifier(self):
        from Gepetto.E3.llmac import identity

        assert identity.validate_id(make()["record_id"])

    def test_a_non_canonicalizable_value_is_refused_by_the_shared_checker(self):
        from Gepetto.E3.llmac.identity import CanonicalizationError

        with pytest.raises(CanonicalizationError):
            harvest.compute_record_id({"target": {"a", "b"}})


class TestNonRecords:
    @pytest.mark.parametrize("value", [None, [], "record", 7])
    def test_a_non_mapping_is_a_typed_failure(self, value):
        with pytest.raises(HarvestValidationError, match="must be a mapping"):
            harvest.validate_record(value)

    @pytest.mark.parametrize("value", [None, [], "record", 7])
    def test_verdict_for_never_raises(self, value):
        verdict = harvest.verdict_for(value)
        assert verdict.ok is False
        assert verdict.record_id == "-"

    def test_an_empty_corpus_is_vacuously_valid(self):
        assert harvest.validate_corpus([]) == []


class TestHarvestValidateCli:
    def write(self, path, name, payload):
        target = path / name
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    def run(self, capsys, *argv):
        code = cli.main(list(argv))
        return code, capsys.readouterr().out

    def test_a_valid_file_exits_zero_and_reports_pass(self, tmp_path, capsys):
        record = make()
        self.write(tmp_path, "one.json", record)
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "one.json"))
        assert code == cli.EXIT_OK
        assert record["record_id"] in out
        assert "FOUND" in out and "PASS" in out

    def test_an_invalid_record_exits_non_zero_with_a_reason(self, tmp_path, capsys):
        self.write(tmp_path, "bad.json", make(notes="typo"))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "bad.json"))
        assert code != cli.EXIT_OK
        assert "FAIL" in out and "unknown field" in out

    def test_a_directory_is_accepted_and_every_record_gets_a_line(self, tmp_path, capsys):
        self.write(tmp_path, "a.json", make())
        self.write(tmp_path, "b.json", absent_verified())
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert out.count("PASS") == 2
        assert "2 record(s), 0 invalid" in out

    def test_one_bad_record_in_a_directory_fails_the_whole_run(self, tmp_path, capsys):
        self.write(tmp_path, "good.json", make())
        self.write(tmp_path, "bad.json", make(status="MAYBE"))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code != cli.EXIT_OK
        assert "1 invalid" in out

    def test_a_file_may_carry_a_list_of_records(self, tmp_path, capsys):
        original = make()
        replacement = make(confidence="MEDIUM", supersedes=original["record_id"])
        self.write(tmp_path, "pack.json", [original, replacement])
        code, out = self.run(capsys, "harvest-validate", str(tmp_path / "pack.json"))
        assert code == cli.EXIT_OK
        assert "2 record(s), 0 invalid" in out

    def test_supersession_resolves_across_files_in_a_directory(self, tmp_path, capsys):
        original = make()
        self.write(tmp_path, "1-original.json", original)
        self.write(
            tmp_path, "2-replacement.json", make(confidence="MEDIUM", supersedes=original["record_id"])
        )
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK, out

    def test_an_empty_directory_is_reported_not_crashed(self, tmp_path, capsys):
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert "no harvest records found" in out

    def test_a_missing_path_is_a_clean_failure(self, tmp_path, capsys):
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path / "nope.json"))
        assert code == cli.EXIT_FAILED

    def test_malformed_json_is_a_clean_failure_not_a_traceback(self, tmp_path, capsys):
        (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_FAILED

    def test_validation_writes_nothing(self, tmp_path, capsys):
        target = self.write(tmp_path, "one.json", make())
        before = {p: p.read_bytes() for p in tmp_path.rglob("*")}
        self.run(capsys, "harvest-validate", str(tmp_path))
        after = {p: p.read_bytes() for p in tmp_path.rglob("*")}
        assert after == before
        assert list(after) == [target]

    def test_the_mandated_candidate_layout_validates_cleanly(self, tmp_path, capsys):
        # records flat, plus the two sidecars the concept puts beside them
        self.write(tmp_path, "01-record.json", make())
        self.write(tmp_path, "02-record.json", absent_verified())
        self.write(tmp_path, "manifest.json", {"manifest_schema_version": 1, "entries": []})
        self.write(tmp_path, "path-log-vllm.json", {"schema_version": 1, "steps": []})
        self.write(tmp_path, "path-log-trtllm.json", {"schema_version": 1, "steps": []})
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK, out
        assert "2 record(s), 0 invalid" in out

    def test_the_skipped_sidecars_are_reported_not_silent(self, tmp_path, capsys):
        self.write(tmp_path, "01-record.json", make())
        self.write(tmp_path, "manifest.json", {"manifest_schema_version": 1})
        self.write(tmp_path, "path-log-vllm.json", {"schema_version": 1})
        _, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert "skipped 2 non-record file(s)" in out
        assert "manifest.json" in out and "path-log-vllm.json" in out

    def test_a_malformed_record_still_fails_beside_the_sidecars(self, tmp_path, capsys):
        # The skip must not become a hiding place: this record is missing its version.
        self.write(tmp_path, "01-record.json", make())
        self.write(tmp_path, "manifest.json", {"manifest_schema_version": 1})
        self.write(tmp_path, "02-broken.json", make(record_schema_version=DROP))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code != cli.EXIT_OK
        assert "unsupported record_schema_version" in out
        assert "1 invalid" in out

    def test_an_explicitly_named_sidecar_is_still_processed(self, tmp_path, capsys):
        # Skipping is a directory-scan rule, not a global ban on the name.
        target = self.write(tmp_path, "manifest.json", {"manifest_schema_version": 1, "entries": []})
        code, out = self.run(capsys, "harvest-validate", str(target))
        assert code != cli.EXIT_OK
        assert "unsupported record_schema_version" in out
        assert "skipped" not in out

    def test_a_record_named_like_a_sidecar_is_skipped_by_name_not_content(self, tmp_path, capsys):
        # A valid record wearing a sidecar name is skipped: the rule is the filename.
        self.write(tmp_path, "01-record.json", make())
        self.write(tmp_path, "path-log-sglang.json", make(target="context_cap"))
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert "1 record(s), 0 invalid" in out
        assert "skipped 1 non-record file(s): path-log-sglang.json" in out

    def test_the_directory_scan_is_flat(self, tmp_path, capsys):
        # A neighbouring capture tree must not be adopted as records.
        self.write(tmp_path, "01-record.json", make())
        nested = tmp_path / "_device-capture"
        nested.mkdir()
        (nested / "not-a-record.json").write_text(json.dumps({"image": "x"}), encoding="utf-8")
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK, out
        assert "1 record(s), 0 invalid" in out

    def test_a_directory_of_only_sidecars_reports_both_the_skip_and_the_emptiness(
        self, tmp_path, capsys
    ):
        self.write(tmp_path, "manifest.json", {"manifest_schema_version": 1})
        code, out = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
        assert "skipped 1 non-record file(s)" in out
        assert "no harvest records found" in out

    def test_the_skip_list_is_a_shared_constant(self):
        assert cli.NON_RECORD_FILES == ("manifest.json", "path-log-*.json")

    def test_it_does_not_need_an_evidence_root(self, tmp_path, capsys, monkeypatch):
        def explode(*args, **kwargs):
            raise AssertionError("harvest-validate must not resolve the evidence root")

        monkeypatch.setattr(cli, "resolve_root", explode)
        self.write(tmp_path, "one.json", make())
        code, _ = self.run(capsys, "harvest-validate", str(tmp_path))
        assert code == cli.EXIT_OK
