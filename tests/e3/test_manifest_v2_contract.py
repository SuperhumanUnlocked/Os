# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Manifest v2 Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ManifestV2Tests"
# FilePath: "tests/e3/test_manifest_v2_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for the Manifest v2 envelope, Runtime Targets, range-scheme cell
#   matching, dependency catalog indexing and the seal gate.
# Version: "0.1.0"
# DocID: "27e0b168d5cfa34891daaebf4924e4b28c4829b47431dcd4597af53b99e3743d"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.ManifestV2", "E3.LlmacContracts.CorpusV2TestSupport"]
# DependsOn: ["pip:pytest"]
# ---

import copy

import pytest

from Gepetto.E3.llmac.contracts import manifest_v2 as mf
from Gepetto.E3.llmac.contracts.manifest_v2 import ManifestContractError

from .corpus_v2_test_support import (
    GEMMA,
    GEMMA4_CU130,
    NEMOTRON,
    NGC_2606,
    SEALED_AT,
    applicability,
    coverage_record,
    dependency,
    derived_record,
    open_manifest,
    relations,
    runtime_target,
    source_record,
)

RECORD_A = "a" * 64


def sealed_from(manifest, records, catalog=()):
    return mf.seal_manifest(manifest, records, catalog, SEALED_AT)


class TestManifestEnvelope:
    def test_a_valid_open_manifest_validates(self):
        assert mf.validate_manifest(open_manifest())["manifest_state"] == "OPEN"

    @pytest.mark.parametrize("version", [1, 3, "2", 2.0, True, None])
    def test_only_schema_version_two_is_supported(self, version):
        manifest = open_manifest()
        manifest["manifest_schema_version"] = version
        with pytest.raises(ManifestContractError, match="manifest_schema_version"):
            mf.validate_manifest(manifest)

    @pytest.mark.parametrize("state", ["open", "Sealed", "CLOSED", "", None])
    def test_an_unknown_state_is_rejected(self, state):
        manifest = open_manifest()
        manifest["manifest_state"] = state
        with pytest.raises(ManifestContractError, match="manifest_state must be one of"):
            mf.validate_manifest(manifest)

    @pytest.mark.parametrize("field", mf.MANIFEST_FIELDS)
    def test_every_envelope_field_is_required(self, field):
        manifest = open_manifest()
        del manifest[field]
        with pytest.raises(ManifestContractError, match="missing required field"):
            mf.validate_manifest(manifest)

    def test_an_unknown_envelope_field_is_rejected(self):
        manifest = open_manifest()
        manifest["notes"] = "why"
        with pytest.raises(ManifestContractError, match="unknown field"):
            mf.validate_manifest(manifest)

    @pytest.mark.parametrize("field,value", [("sealed_at", SEALED_AT), ("manifest_digest", "a" * 64)])
    def test_an_open_manifest_carries_neither_seal_field(self, field, value):
        manifest = open_manifest()
        manifest[field] = value
        with pytest.raises(ManifestContractError, match=f"OPEN manifest must carry {field}"):
            mf.validate_manifest(manifest)

    def test_unsorted_record_ids_are_rejected(self):
        manifest = open_manifest(record_ids=["b" * 64, "a" * 64])
        manifest["record_ids"] = ["b" * 64, "a" * 64]
        with pytest.raises(ManifestContractError, match="must be sorted"):
            mf.validate_manifest(manifest)

    def test_duplicate_record_ids_are_rejected(self):
        manifest = open_manifest()
        manifest["record_ids"] = [RECORD_A, RECORD_A]
        with pytest.raises(ManifestContractError, match="must not repeat"):
            mf.validate_manifest(manifest)


class TestRuntimeTargets:
    def test_a_valid_target_validates(self):
        assert mf.validate_runtime_target(runtime_target())

    def test_a_non_canonical_artifact_identity_is_rejected(self):
        target = runtime_target(artifact=GEMMA.replace("hf:", "HF:"))
        with pytest.raises(ManifestContractError, match="must already be canonical"):
            mf.validate_runtime_target(target)

    @pytest.mark.parametrize("artifact", ["nvidia/Gemma-4", "hf:nvidia/Gemma-4", "ftp:x@abc"])
    def test_a_malformed_artifact_identity_is_rejected(self, artifact):
        with pytest.raises(ManifestContractError, match="artifact_identity is invalid"):
            mf.validate_runtime_target(runtime_target(artifact=artifact))

    @pytest.mark.parametrize("family", ["ALL", "vLLM", "tensorrt", "", None])
    def test_a_target_family_must_be_a_named_runtime(self, family):
        with pytest.raises(ManifestContractError, match="runtime_family must be one of"):
            mf.validate_runtime_target(runtime_target(runtime_family=family))

    @pytest.mark.parametrize("digest", ["bebcf957", "sha256:short", "a" * 64, ""])
    def test_a_target_image_digest_must_be_strict(self, digest):
        with pytest.raises(ManifestContractError, match="image_digest"):
            mf.validate_runtime_target(runtime_target(image_digest=digest))

    @pytest.mark.parametrize("token", ["", "  ", "two words", "semi;colon", 7, None])
    def test_version_and_variant_must_be_strict_tokens(self, token):
        with pytest.raises(ManifestContractError, match="runtime_version"):
            mf.validate_runtime_target(runtime_target(runtime_version=token))
        with pytest.raises(ManifestContractError, match="profile_variant"):
            mf.validate_runtime_target(runtime_target(profile_variant=token))

    @pytest.mark.parametrize("field", mf.RUNTIME_TARGET_FIELDS)
    def test_every_target_field_is_required(self, field):
        target = runtime_target()
        del target[field]
        with pytest.raises(ManifestContractError, match="missing required field"):
            mf.validate_runtime_target(target)

    def test_duplicate_targets_are_rejected(self):
        manifest = open_manifest(targets=[runtime_target(), runtime_target()])
        with pytest.raises(ManifestContractError, match="must not repeat a target"):
            mf.validate_manifest(manifest)

    def test_unsorted_targets_are_rejected(self):
        manifest = open_manifest(targets=[runtime_target(), runtime_target(artifact=NEMOTRON)])
        manifest["scope"]["runtime_targets"] = list(reversed(manifest["scope"]["runtime_targets"]))
        with pytest.raises(ManifestContractError, match="runtime_targets must be sorted"):
            mf.validate_manifest(manifest)

    def test_an_empty_target_list_is_rejected(self):
        manifest = open_manifest()
        manifest["scope"]["runtime_targets"] = []
        with pytest.raises(ManifestContractError, match="must not be empty"):
            mf.validate_manifest(manifest)

    @pytest.mark.parametrize("platform", ["ALL", "dgx-spark", "spark", "", None])
    def test_platform_class_must_be_a_named_platform(self, platform):
        manifest = open_manifest()
        manifest["scope"]["platform_class"] = platform
        with pytest.raises(ManifestContractError, match="platform_class must be one of"):
            mf.validate_manifest(manifest)

    @pytest.mark.parametrize("source_class", ["cards", "MODEL_CARD", "", None])
    def test_an_unknown_source_class_is_rejected(self, source_class):
        manifest = open_manifest(source_classes=(source_class,))
        with pytest.raises(ManifestContractError, match="source_classes"):
            mf.validate_manifest(manifest)


class TestCellCounting:
    def test_cells_are_targets_times_source_classes(self):
        manifest = open_manifest(
            targets=[runtime_target(), runtime_target(artifact=NEMOTRON)],
            source_classes=("model_card", "vendor_playbook", "known_issues"),
        )
        assert mf.expected_cell_count(manifest) == 6
        assert len(mf.declared_cells(manifest)) == 6

    def test_a_single_cell_scope_is_legal(self):
        assert mf.expected_cell_count(open_manifest()) == 1

    def test_the_count_is_never_a_fixed_eighty_four(self):
        for target_count in (1, 2, 5):
            targets = [
                runtime_target(runtime_version=f"0.22.{index}") for index in range(target_count)
            ]
            manifest = open_manifest(targets=targets, source_classes=("model_card", "known_issues"))
            assert mf.expected_cell_count(manifest) == target_count * 2
            assert mf.expected_cell_count(manifest) != 84


class TestRangeEvaluation:
    @pytest.mark.parametrize(
        "version,spec,scheme,expected",
        [
            ("0.22.1", ">=0.22.1", "pep440", True),
            ("0.22.0", ">=0.22.1", "pep440", False),
            ("0.22.1", ">=0.22.1,<0.23", "pep440", True),
            ("0.23.0", ">=0.22.1,<0.23", "pep440", False),
            ("1.3.0", ">=1.3.0", "semver", True),
            ("1.2.9", ">=1.3.0", "semver", False),
            ("1.3.0", ">=1.0.0,<2.0.0", "semver", True),
            ("2.0.0", ">=1.0.0,<2.0.0", "semver", False),
            ("26.06", ">=26.06", "ngc_yy_mm", True),
            ("26.03", ">=26.06", "ngc_yy_mm", False),
            ("26.06-py3", ">=26.06", "ngc_yy_mm", True),
            ("26.06", ">=26.03,<=26.06", "ngc_yy_mm", True),
            ("1.3.0rc22", ">=1.3.0rc21", "trtllm_rc", True),
            ("1.3.0rc20", ">=1.3.0rc21", "trtllm_rc", False),
            ("1.3.0rc21", "==1.3.0rc21", "trtllm_rc", True),
            ("1.3.0rc21", "!=1.3.0rc21", "trtllm_rc", False),
        ],
        ids=lambda v: str(v),
    )
    def test_every_scheme_evaluates_deterministically(self, version, spec, scheme, expected):
        assert mf.version_in_range(version, spec, scheme) is expected

    @pytest.mark.parametrize("scheme", ["semver", "ngc_yy_mm", "trtllm_rc", "pep440"])
    def test_a_version_of_the_wrong_shape_is_a_non_match(self, scheme):
        assert mf.version_in_range("not-a-version!!", ">=1.0.0", scheme) is False

    def test_a_scheme_mismatch_is_a_non_match_not_a_crash(self):
        assert mf.version_in_range("26.06", ">=1.3.0", "semver") is False

    def test_an_unknown_scheme_is_a_typed_failure(self):
        with pytest.raises(ManifestContractError, match="unknown range scheme"):
            mf.version_in_range("1.0.0", ">=1.0.0", "guesswork")

    def test_evaluation_is_repeatable(self):
        for _ in range(5):
            assert mf.version_in_range("1.3.0rc22", ">=1.3.0rc21", "trtllm_rc") is True


class TestApplicabilityMatching:
    TARGET = runtime_target()

    def _covers(self, block):
        return mf.applicability_covers_target(block, self.TARGET, "dgx_spark")

    def test_an_exact_subject_matches_its_artifact(self):
        assert self._covers(applicability())

    def test_an_exact_subject_does_not_match_another_artifact(self):
        assert not self._covers(applicability(artifact=NEMOTRON))

    def test_a_family_subject_matches_the_targets_family(self):
        assert self._covers(applicability(subject_scope="FAMILY", model_family="Gemma-4"))

    def test_a_family_subject_does_not_match_a_different_family(self):
        assert not self._covers(applicability(subject_scope="FAMILY", model_family="Qwen3.6"))

    def test_an_all_subject_matches(self):
        assert self._covers(applicability(subject_scope="ALL"))

    def test_a_named_family_must_equal_the_target(self):
        assert self._covers(applicability(family="vllm"))
        assert not self._covers(applicability(family="sglang"))

    def test_an_all_family_matches(self):
        assert self._covers(applicability(family="ALL", version={"scope": "ALL"}))

    def test_an_image_digest_narrows_when_present(self):
        assert self._covers(applicability(image_digest=NGC_2606))
        assert not self._covers(applicability(image_digest=GEMMA4_CU130))

    def test_an_absent_image_digest_does_not_narrow(self):
        assert self._covers(applicability())

    def test_an_exact_version_must_equal_the_target(self):
        assert self._covers(applicability(version={"scope": "EXACT", "exact": "0.22.1"}))
        assert not self._covers(applicability(version={"scope": "EXACT", "exact": "0.21.0"}))

    def test_a_range_version_is_evaluated(self):
        assert self._covers(
            applicability(version={"scope": "RANGE", "range": ">=0.22.0", "scheme": "pep440"})
        )
        assert not self._covers(
            applicability(version={"scope": "RANGE", "range": ">=0.23", "scheme": "pep440"})
        )

    def test_an_all_version_matches(self):
        assert self._covers(applicability(version={"scope": "ALL"}))

    def test_an_unspecified_version_never_covers(self):
        assert not self._covers(applicability(version={"scope": "UNSPECIFIED"}))

    def test_a_named_platform_must_equal_the_class(self):
        assert self._covers(applicability(device_class="dgx_spark"))
        assert not self._covers(applicability(device_class="proart_p16"))

    def test_an_all_platform_matches(self):
        assert self._covers(applicability(device_class="ALL"))

    @pytest.mark.parametrize(
        "narrowing",
        [{"hardware_profile_hash": "a" * 64}, {"device_descriptor_digest": NGC_2606}],
    )
    def test_a_narrowed_platform_cannot_satisfy_a_class_only_manifest(self, narrowing):
        assert not self._covers(applicability(**narrowing))


class TestSealGate:
    def _sealable(self):
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        return manifest, [record]

    def test_a_complete_manifest_seals(self):
        manifest, records = self._sealable()
        sealed = sealed_from(manifest, records)
        assert sealed["manifest_state"] == "SEALED"
        assert sealed["sealed_at"] == SEALED_AT
        assert sealed["manifest_digest"] == mf.compute_manifest_digest(sealed)

    def test_sealing_does_not_mutate_the_open_manifest(self):
        manifest, records = self._sealable()
        before = copy.deepcopy(manifest)
        sealed_from(manifest, records)
        assert manifest == before

    def test_the_digest_reproduces_and_excludes_itself(self):
        manifest, records = self._sealable()
        sealed = sealed_from(manifest, records)
        assert "manifest_digest" not in mf.content_of(sealed)
        assert mf.validate_manifest(sealed)

    def test_a_tampered_sealed_manifest_is_refused(self):
        manifest, records = self._sealable()
        sealed = sealed_from(manifest, records)
        sealed["scope"]["source_classes"] = ["vendor_playbook"]
        with pytest.raises(ManifestContractError, match="does not reproduce"):
            mf.validate_manifest(sealed)

    def test_a_wrong_digest_is_refused(self):
        manifest, records = self._sealable()
        sealed = sealed_from(manifest, records)
        sealed["manifest_digest"] = "0" * 64
        with pytest.raises(ManifestContractError, match="does not reproduce"):
            mf.validate_manifest(sealed)

    def test_an_already_sealed_manifest_cannot_be_resealed(self):
        manifest, records = self._sealable()
        sealed = sealed_from(manifest, records)
        with pytest.raises(ManifestContractError, match="expects an OPEN manifest"):
            sealed_from(sealed, records)

    @pytest.mark.parametrize("stamp", ["2026-07-26", "2026-07-26T12:00:00+00:00", "later", None])
    def test_a_malformed_sealed_at_is_refused(self, stamp):
        manifest, records = self._sealable()
        with pytest.raises(ManifestContractError, match="sealed_at"):
            mf.seal_manifest(manifest, records, (), stamp)

    def test_a_record_the_manifest_does_not_list_is_refused(self):
        manifest, records = self._sealable()
        extra = source_record(source_class="vendor_playbook")
        with pytest.raises(ManifestContractError, match="does not list"):
            sealed_from(manifest, records + [extra])

    def test_a_listed_record_that_is_missing_is_refused(self):
        manifest, records = self._sealable()
        manifest["record_ids"] = sorted(manifest["record_ids"] + [RECORD_A])
        with pytest.raises(ManifestContractError, match="not supplied"):
            sealed_from(manifest, records)

    def test_an_invalid_record_is_refused(self):
        manifest, records = self._sealable()
        records[0]["confidence"] = "LOW"
        with pytest.raises(ManifestContractError, match="not a valid Evidence v2 record"):
            sealed_from(manifest, records)


class TestSealRefusals:
    def test_a_missing_cell_is_refused(self):
        record = source_record(source_class="model_card")
        manifest = open_manifest(
            record_ids=[record["record_id"]], source_classes=("model_card", "known_issues")
        )
        with pytest.raises(ManifestContractError, match="declared cell"):
            sealed_from(manifest, [record])

    def test_the_refusal_names_how_many_cells_were_declared(self):
        record = source_record()
        manifest = open_manifest(
            record_ids=[record["record_id"]], source_classes=("model_card", "known_issues")
        )
        with pytest.raises(ManifestContractError, match="1 of 2 declared cell"):
            sealed_from(manifest, [record])

    def test_a_coverage_reference_satisfies_a_cell(self):
        base = source_record()
        cover = coverage_record(covered_by=[base["record_id"]], source_class="known_issues")
        manifest = open_manifest(
            record_ids=sorted([base["record_id"], cover["record_id"]]),
            source_classes=("known_issues", "model_card"),
        )
        assert sealed_from(manifest, [base, cover])["manifest_state"] == "SEALED"

    def test_a_derived_assertion_alone_cannot_cover_a_cell(self):
        base = source_record()
        derived = derived_record(inputs=[base["record_id"]], applicability=applicability())
        manifest = open_manifest(
            record_ids=sorted([base["record_id"], derived["record_id"]]),
            source_classes=("model_card", "known_issues"),
        )
        with pytest.raises(ManifestContractError, match="declared cell"):
            sealed_from(manifest, [base, derived])

    def test_path_log_style_coverage_is_not_a_substitute(self):
        # Only the two record kinds cover a cell; nothing else is consulted.
        base = source_record()
        manifest = open_manifest(
            record_ids=[base["record_id"]], source_classes=("model_card", "vendor_playbook")
        )
        with pytest.raises(ManifestContractError, match="declared cell"):
            sealed_from(manifest, [base])

    def test_an_unspecified_version_record_cannot_seal_a_cell(self):
        record = source_record(applicability=applicability(version={"scope": "UNSPECIFIED"}))
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="declared cell"):
            sealed_from(manifest, [record])

    def test_a_successor_fork_refuses_the_seal(self):
        ancestor = source_record()
        left = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        right = source_record(
            claim={"kind": "FACT", "value": 0.8},
            relations=relations(("SUPERSEDES", ancestor["record_id"])),
        )
        ids = sorted([ancestor["record_id"], left["record_id"], right["record_id"]])
        manifest = open_manifest(record_ids=ids)
        with pytest.raises(ManifestContractError, match="successor fork"):
            sealed_from(manifest, [ancestor, left, right])

    def test_a_dangling_relation_refuses_the_seal(self):
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="DANGLING_TARGET"):
            sealed_from(manifest, [record])

    def test_an_active_conflict_still_seals(self):
        first = source_record()
        second = source_record(
            claim={"kind": "FACT", "value": 0.85},
            relations=relations(("CONFLICTS_WITH", first["record_id"])),
        )
        manifest = open_manifest(record_ids=sorted([first["record_id"], second["record_id"]]))
        assert sealed_from(manifest, [first, second])["manifest_state"] == "SEALED"


class TestSealDependencies:
    def _with_dependency(self, dep):
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(
            record_ids=[record["record_id"]], dependencies=[dep["manifest_digest"]]
        )
        return manifest, [record]

    def test_a_sealed_dependency_is_accepted(self):
        dep = dependency(record_ids=[RECORD_A])
        manifest, records = self._with_dependency(dep)
        assert sealed_from(manifest, records, [dep])["manifest_state"] == "SEALED"

    def test_a_missing_dependency_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        manifest, records = self._with_dependency(dep)
        with pytest.raises(ManifestContractError, match="not present in the dependency catalog"):
            sealed_from(manifest, records, [])

    def test_an_unsealed_dependency_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        manifest, records = self._with_dependency(dep)
        dep = copy.deepcopy(dep)
        dep["manifest_state"] = "OPEN"
        with pytest.raises(ManifestContractError, match="manifest_state must be SEALED"):
            sealed_from(manifest, records, [dep])

    def test_a_dependency_cycle_is_refused(self):
        left = dependency(record_ids=[RECORD_A], depends_on=["d" * 64], digest="c" * 64)
        right = dependency(record_ids=["b" * 64], depends_on=["c" * 64], digest="d" * 64)
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(
            record_ids=[record["record_id"]], dependencies=[left["manifest_digest"]]
        )
        with pytest.raises(ManifestContractError, match="DEPENDENCY_CYCLE"):
            sealed_from(manifest, [record], [left, right])

    def test_a_successor_targeting_a_superseded_dependency_ancestor_is_refused(self):
        dep = dependency(record_ids=[RECORD_A, "b" * 64], effective_record_ids=["b" * 64])
        manifest, records = self._with_dependency(dep)
        with pytest.raises(ManifestContractError, match="SUPERSEDED_DEPENDENCY_TARGET"):
            sealed_from(manifest, records, [dep])

    def test_a_successor_targeting_the_effective_head_seals(self):
        dep = dependency(record_ids=[RECORD_A, "b" * 64], effective_record_ids=["b" * 64])
        record = source_record(relations=relations(("SUPERSEDES", "b" * 64)))
        manifest = open_manifest(
            record_ids=[record["record_id"]], dependencies=[dep["manifest_digest"]]
        )
        assert sealed_from(manifest, [record], [dep])["manifest_state"] == "SEALED"


class TestDeclaredDependencyClosureOnly:
    def _unrelated(self):
        return dependency(record_ids=["e" * 64], digest="f" * 64)

    def test_an_unrelated_catalog_entry_does_not_block_sealing(self):
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        assert sealed_from(manifest, [record], [self._unrelated()])["manifest_state"] == "SEALED"

    def test_an_unrelated_catalog_entry_does_not_make_its_records_resolvable(self):
        unrelated = self._unrelated()
        record = source_record(relations=relations(("SUPERSEDES", "e" * 64)))
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="DANGLING_TARGET"):
            sealed_from(manifest, [record], [unrelated])

    def test_an_unrelated_cyclic_pair_does_not_block_sealing(self):
        left = dependency(record_ids=["e" * 64], depends_on=["f" * 64], digest="e" * 64)
        right = dependency(record_ids=["d" * 64], depends_on=["e" * 64], digest="f" * 64)
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        assert sealed_from(manifest, [record], [left, right])["manifest_state"] == "SEALED"

    def test_a_cycle_inside_the_declared_closure_still_refuses(self):
        left = dependency(record_ids=[RECORD_A], depends_on=["d" * 64], digest="c" * 64)
        right = dependency(record_ids=["b" * 64], depends_on=["c" * 64], digest="d" * 64)
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(record_ids=[record["record_id"]], dependencies=["c" * 64])
        with pytest.raises(ManifestContractError, match="DEPENDENCY_CYCLE"):
            sealed_from(manifest, [record], [left, right])

    def test_a_missing_transitive_dependency_inside_the_closure_still_refuses(self):
        root = dependency(record_ids=[RECORD_A], depends_on=["9" * 64])
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(
            record_ids=[record["record_id"]], dependencies=[root["manifest_digest"]]
        )
        with pytest.raises(ManifestContractError, match="MISSING_DEPENDENCY"):
            sealed_from(manifest, [record], [root])

    def test_a_transitive_dependency_record_resolves(self):
        leaf = dependency(record_ids=[RECORD_A], digest="1" * 64)
        root = dependency(record_ids=["b" * 64], depends_on=["1" * 64], digest="2" * 64)
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(record_ids=[record["record_id"]], dependencies=["2" * 64])
        assert sealed_from(manifest, [record], [leaf, root])["manifest_state"] == "SEALED"

    def test_a_duplicate_catalog_digest_is_refused(self):
        dep = dependency(record_ids=[RECORD_A])
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="duplicate manifest_digest"):
            sealed_from(manifest, [record], [dep, copy.deepcopy(dep)])


class TestUnrelatedCatalogEntriesAreIgnored:
    """A broken descriptor nobody declared must not decide whether this manifest seals."""

    def _sealable(self):
        record = source_record()
        return open_manifest(record_ids=[record["record_id"]]), [record]

    def _broken(self, kind):
        dep = dependency(record_ids=["e" * 64], digest="f" * 64)
        if kind == "open":
            dep["manifest_state"] = "OPEN"
        elif kind == "version":
            dep["manifest_schema_version"] = 7
        elif kind == "missing_field":
            del dep["effective_record_ids"]
        elif kind == "unsorted":
            dep["record_ids"] = ["e" * 64, "d" * 64]
        return dep

    @pytest.mark.parametrize("kind", ["open", "version", "missing_field", "unsorted"])
    def test_an_unrelated_broken_descriptor_does_not_block_sealing(self, kind):
        manifest, records = self._sealable()
        assert sealed_from(manifest, records, [self._broken(kind)])["manifest_state"] == "SEALED"

    @pytest.mark.parametrize("body", [None, 7, "descriptor", [], {}, {"manifest_digest": "short"}])
    def test_a_malformed_unrelated_entry_does_not_block_sealing(self, body):
        manifest, records = self._sealable()
        assert sealed_from(manifest, records, [body])["manifest_state"] == "SEALED"

    def test_an_unrelated_entry_does_not_make_its_records_resolvable(self):
        record = source_record(relations=relations(("SUPERSEDES", "e" * 64)))
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="DANGLING_TARGET"):
            sealed_from(manifest, [record], [self._broken("open")])

    @pytest.mark.parametrize("kind", ["open", "version", "missing_field", "unsorted"])
    def test_the_same_defect_at_a_declared_root_blocks_sealing(self, kind):
        broken = self._broken(kind)
        record = source_record()
        manifest = open_manifest(
            record_ids=[record["record_id"]], dependencies=[broken["manifest_digest"]]
        )
        with pytest.raises(ManifestContractError):
            sealed_from(manifest, [record], [broken])

    @pytest.mark.parametrize("kind", ["open", "version", "missing_field"])
    def test_the_same_defect_at_a_transitive_child_blocks_sealing(self, kind):
        child = self._broken(kind)
        root = dependency(
            record_ids=[RECORD_A], depends_on=[child["manifest_digest"]], digest="2" * 64
        )
        record = source_record(relations=relations(("SUPERSEDES", RECORD_A)))
        manifest = open_manifest(record_ids=[record["record_id"]], dependencies=["2" * 64])
        with pytest.raises(ManifestContractError):
            sealed_from(manifest, [record], [root, child])

    def test_a_malformed_entry_cannot_satisfy_a_declared_root(self):
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]], dependencies=["f" * 64])
        with pytest.raises(ManifestContractError, match="not present in the dependency catalog"):
            sealed_from(manifest, [record], [{"manifest_digest": "not-a-digest"}])

    def test_duplicate_valid_digests_still_refuse_before_overwrite(self):
        manifest, records = self._sealable()
        dep = dependency(record_ids=[RECORD_A])
        with pytest.raises(ManifestContractError, match="duplicate manifest_digest"):
            sealed_from(manifest, records, [dep, copy.deepcopy(dep)])

    def test_two_malformed_entries_do_not_collide_as_duplicates(self):
        manifest, records = self._sealable()
        assert sealed_from(manifest, records, [{"a": 1}, {"b": 2}])["manifest_state"] == "SEALED"


class TestImmutableRangeDispatch:
    def test_the_scheme_table_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            mf._SCHEME_KEYS["semver"] = lambda token: (0,)
        assert mf.version_in_range("1.0.0-rc.2", "<1.0.0-rc.10", "semver") is True

    def test_a_new_scheme_cannot_be_injected(self):
        with pytest.raises(TypeError):
            mf._SCHEME_KEYS["calver"] = lambda token: (0,)
        with pytest.raises(ManifestContractError, match="unknown range scheme"):
            mf.version_in_range("2026.07", ">=2026.01", "calver")

    def test_a_scheme_cannot_be_deleted(self):
        with pytest.raises(TypeError):
            del mf._SCHEME_KEYS["trtllm_rc"]
        assert mf.version_in_range("1.3.0rc22", ">=1.3.0rc21", "trtllm_rc") is True

    def test_the_comparison_table_cannot_be_mutated(self):
        with pytest.raises(TypeError):
            mf._COMPARISONS[">="] = lambda a, b: False
        assert mf.version_in_range("0.22.1", ">=0.22.1", "pep440") is True

    def test_a_new_operator_cannot_be_injected(self):
        with pytest.raises(TypeError):
            mf._COMPARISONS["~="] = lambda a, b: True
        assert mf.version_in_range("1.0.0", "~=1.0.0", "semver") is False

    def test_a_comparison_cannot_be_deleted(self):
        with pytest.raises(TypeError):
            del mf._COMPARISONS["<"]
        assert mf.version_in_range("1.0.0", "<2.0.0", "semver") is True

    def test_the_operator_tuple_is_derived_immutable_data(self):
        assert isinstance(mf._OPERATORS, tuple)
        assert set(mf._OPERATORS) == set(mf._COMPARISONS)
        assert mf._OPERATORS[0] in (">=", "<=", "==", "!=")  # two-character forms first


class TestDuplicateSealInputs:
    def test_a_duplicate_supplied_record_is_refused(self):
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="duplicate record_id"):
            sealed_from(manifest, [record, copy.deepcopy(record)])

    def test_a_byte_identical_duplicate_does_not_collapse(self):
        # Two supplied records, one manifest entry: the count mismatch must surface.
        record = source_record()
        manifest = open_manifest(record_ids=[record["record_id"]])
        with pytest.raises(ManifestContractError, match="duplicate record_id"):
            sealed_from(manifest, [record, dict(record)])

    def test_distinct_records_still_seal(self):
        one = source_record()
        two = source_record(source_class="known_issues", target_key="runtime.known_issue",
                            claim={"kind": "OBSERVATION", "value": {"issue": 1}})
        manifest = open_manifest(
            record_ids=sorted([one["record_id"], two["record_id"]]),
            source_classes=("known_issues", "model_card"),
        )
        assert sealed_from(manifest, [one, two])["manifest_state"] == "SEALED"


class TestSemVerPrecedence:
    @pytest.mark.parametrize(
        "lower,higher",
        [
            ("1.0.0-rc.2", "1.0.0-rc.10"),
            ("1.0.0-alpha", "1.0.0-alpha.1"),
            ("1.0.0-rc.1", "1.0.0"),
            ("1.0.0-alpha.1", "1.0.0-alpha.beta"),
            ("1.0.0-alpha.beta", "1.0.0-beta"),
            ("1.0.0-beta.2", "1.0.0-beta.11"),
            ("1.0.0", "1.0.1"),
            ("1.9.0", "1.10.0"),
        ],
        ids=lambda v: str(v),
    )
    def test_precedence_is_semver_not_lexical(self, lower, higher):
        assert mf.version_in_range(higher, f">{lower}", "semver") is True
        assert mf.version_in_range(lower, f">{higher}", "semver") is False
        assert mf.version_in_range(lower, f"<{higher}", "semver") is True

    def test_rc_2_is_below_rc_10(self):
        assert mf.version_in_range("1.0.0-rc.2", "<1.0.0-rc.10", "semver") is True
        assert mf.version_in_range("1.0.0-rc.10", "<1.0.0-rc.2", "semver") is False

    def test_a_release_outranks_its_prerelease(self):
        assert mf.version_in_range("1.0.0", ">1.0.0-rc.1", "semver") is True
        assert mf.version_in_range("1.0.0-rc.1", ">=1.0.0", "semver") is False

    def test_a_shorter_prerelease_sorts_lower(self):
        assert mf.version_in_range("1.0.0-alpha", "<1.0.0-alpha.1", "semver") is True

    def test_a_numeric_identifier_sorts_below_an_alphanumeric_one(self):
        assert mf.version_in_range("1.0.0-1", "<1.0.0-alpha", "semver") is True

    def test_build_metadata_does_not_affect_precedence(self):
        assert mf.version_in_range("1.0.0+build.1", "==1.0.0+build.9", "semver") is True
        assert mf.version_in_range("1.0.0+build.1", "==1.0.0", "semver") is True
        assert mf.version_in_range("1.0.0", "==1.0.0+build.9", "semver") is True

    @pytest.mark.parametrize(
        "token", ["1.0", "1.0.0.0", "1.0.x", "", "v1.0.0", "1.0.0-", "1.0.0-alpha..1"]
    )
    def test_a_malformed_semver_token_is_a_non_match_not_an_exception(self, token):
        assert mf.version_in_range(token, ">=1.0.0", "semver") is False
        assert mf.version_in_range("1.0.0", f">={token}", "semver") is False

    @pytest.mark.parametrize(
        "version,spec,scheme,expected",
        [
            ("26.06", ">=26.03", "ngc_yy_mm", True),
            ("1.3.0rc22", ">=1.3.0rc21", "trtllm_rc", True),
            ("0.22.1", ">=0.22.1", "pep440", True),
        ],
    )
    def test_the_other_schemes_are_unchanged(self, version, spec, scheme, expected):
        assert mf.version_in_range(version, spec, scheme) is expected


class TestScopeAndOrdering:
    def test_ordering_has_no_semantic_effect(self):
        one = source_record()
        two = source_record(source_class="known_issues", target_key="runtime.known_issue",
                            claim={"kind": "OBSERVATION", "value": {"issue": 1}})
        ids = sorted([one["record_id"], two["record_id"]])
        manifest = open_manifest(record_ids=ids, source_classes=("known_issues", "model_card"))
        forward = sealed_from(manifest, [one, two])
        backward = sealed_from(copy.deepcopy(manifest), [two, one])
        assert forward["manifest_digest"] == backward["manifest_digest"]

    def test_an_alternative_build_record_does_not_enlarge_scope(self):
        declared = source_record()
        alternative = source_record(
            applicability=applicability(image_digest=GEMMA4_CU130),
            claim={"kind": "FACT", "value": 0.8},
        )
        ids = sorted([declared["record_id"], alternative["record_id"]])
        manifest = open_manifest(record_ids=ids)
        sealed = sealed_from(manifest, [declared, alternative])
        assert mf.expected_cell_count(sealed) == 1
        assert len(sealed["scope"]["runtime_targets"]) == 1

    def test_two_targets_need_coverage_for_both(self):
        gemma = source_record()
        manifest = open_manifest(
            targets=[runtime_target(), runtime_target(artifact=NEMOTRON, model_family="Nemotron-3")],
            record_ids=[gemma["record_id"]],
        )
        with pytest.raises(ManifestContractError, match="1 of 2 declared cell"):
            sealed_from(manifest, [gemma])

    def test_both_targets_covered_seals(self):
        gemma = source_record()
        nemotron = source_record(applicability=applicability(artifact=NEMOTRON))
        manifest = open_manifest(
            targets=[runtime_target(), runtime_target(artifact=NEMOTRON, model_family="Nemotron-3")],
            record_ids=sorted([gemma["record_id"], nemotron["record_id"]]),
        )
        assert sealed_from(manifest, [gemma, nemotron])["manifest_state"] == "SEALED"
