# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Applicability Contract Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.ApplicabilityTests"
# FilePath: "tests/e3/test_applicability_contract.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-26"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Contract tests for applicability selectors: subject/runtime/platform shapes, range
#   scheme dispatch, contradictory-ALL rejection and authority-id grammar.
# Version: "0.1.0"
# DocID: "32bf7af8d01c3a893c8671bd09052ca2e2a9098c34ee0b58151952ba4d8f4709"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.Applicability", "E3.Llmac.Harvest", "E3.Llmac.RuntimeEvidence"]
# DependsOn: ["pip:pytest"]
# ---

import pytest

from Gepetto.E3.llmac.contracts import applicability
from Gepetto.E3.llmac.contracts.applicability import ApplicabilityError

ARTIFACT = "hf:nvidia/Gemma-4-31B-IT-NVFP4@b5f38c021d5e9ac761943255d7fc07c65adace8e"
DIGEST = "sha256:bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e"
BARE_HASH = "4437ab1acff4d25b9ae494a0ddd6e817e2073ade76e18d8c045cf6757169270b"


def subject(**overrides):
    block = {"scope": "EXACT", "artifact_identity": ARTIFACT}
    block.update(overrides)
    return {k: v for k, v in block.items() if v is not None}


def runtime(**overrides):
    block = {"family": "vllm", "version": {"scope": "EXACT", "exact": "0.22.1"}}
    block.update(overrides)
    return {k: v for k, v in block.items() if v is not None}


def platform(**overrides):
    block = {"device_class": "dgx_spark"}
    block.update(overrides)
    return {k: v for k, v in block.items() if v is not None}


def applicable(**overrides):
    block = {"subject": subject(), "runtime": runtime(), "platform": platform()}
    block.update(overrides)
    return block


class TestSubjectSelector:
    def test_exact_requires_a_canonical_artifact_identity(self):
        assert applicability.validate_subject_selector(subject())["scope"] == "EXACT"

    def test_exact_without_an_artifact_identity_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scope=EXACT requires field: artifact_identity"):
            applicability.validate_subject_selector({"scope": "EXACT"})

    def test_exact_rejects_a_non_canonical_spelling(self):
        with pytest.raises(ApplicabilityError, match="must already be canonical"):
            applicability.validate_subject_selector(
                subject(artifact_identity=ARTIFACT.replace("hf:", "HF:"))
            )

    @pytest.mark.parametrize(
        "bad",
        [
            "nvidia/Gemma-4-31B-IT-NVFP4",                       # no scheme
            "hf:nvidia/Gemma-4-31B-IT-NVFP4",                    # no revision
            "ftp:nvidia/Gemma@abc",                              # unknown scheme
            "hf:@b5f38c02",                                      # empty location
        ],
    )
    def test_a_malformed_artifact_identity_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="not a valid artifact identity"):
            applicability.validate_subject_selector(subject(artifact_identity=bad))

    def test_family_requires_a_model_family(self):
        block = applicability.validate_subject_selector({"scope": "FAMILY", "model_family": "Qwen3.6"})
        assert block["model_family"] == "Qwen3.6"

    def test_family_without_a_model_family_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scope=FAMILY requires field: model_family"):
            applicability.validate_subject_selector({"scope": "FAMILY"})

    def test_all_carries_neither_payload(self):
        assert applicability.validate_subject_selector({"scope": "ALL"})["scope"] == "ALL"

    @pytest.mark.parametrize(
        "block,forbidden",
        [
            ({"scope": "EXACT", "artifact_identity": ARTIFACT, "model_family": "Gemma-4"}, "model_family"),
            ({"scope": "FAMILY", "model_family": "Gemma-4", "artifact_identity": ARTIFACT}, "artifact_identity"),
            ({"scope": "ALL", "artifact_identity": ARTIFACT}, "artifact_identity"),
            ({"scope": "ALL", "model_family": "Gemma-4"}, "model_family"),
        ],
    )
    def test_a_mode_incompatible_field_is_forbidden(self, block, forbidden):
        with pytest.raises(ApplicabilityError, match=f"forbids field\\(s\\): {forbidden}"):
            applicability.validate_subject_selector(block)

    @pytest.mark.parametrize("bad", ["exact", "Exact", "EXACTLY", "FAMILIY", "", None, 7])
    def test_a_typo_or_case_variant_scope_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="subject.scope must be one of|requires field: scope"):
            applicability.validate_subject_selector({"scope": bad} if bad is not None else {})

    def test_an_unknown_subject_field_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="unknown field"):
            applicability.validate_subject_selector(subject(quantization="NVFP4"))


class TestRuntimeSelector:
    @pytest.mark.parametrize("family", ["vllm", "trtllm", "sglang"])
    def test_every_named_family_is_accepted(self, family):
        assert applicability.validate_runtime_selector(runtime(family=family))["family"] == family

    def test_the_all_family_is_accepted_with_an_unnarrowed_version(self):
        # ALL cannot pin one runtime's build; see TestContradictoryAllSelectors.
        block = applicability.validate_runtime_selector(runtime(family="ALL", version={"scope": "ALL"}))
        assert block["family"] == "ALL"

    def test_the_families_are_the_imported_tuple(self):
        from Gepetto.E3.llmac.ports import runtime_evidence

        assert applicability.RUNTIME_FAMILY_SELECTORS == runtime_evidence.RUNTIME_FAMILIES + ("ALL",)

    @pytest.mark.parametrize("bad", ["all", "vLLM", "tensorrt", "", "vllm-openai"])
    def test_a_family_typo_or_case_variant_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="runtime.family must be one of"):
            applicability.validate_runtime_selector(runtime(family=bad))

    def test_exact_requires_an_exact_version(self):
        block = applicability.validate_runtime_selector(runtime())
        assert block["version"]["exact"] == "0.22.1"

    def test_exact_without_a_version_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scope=EXACT requires field: exact"):
            applicability.validate_runtime_selector(runtime(version={"scope": "EXACT"}))

    def test_range_requires_both_range_and_scheme(self):
        block = applicability.validate_runtime_selector(
            runtime(version={"scope": "RANGE", "range": ">=0.22.1", "scheme": "pep440"})
        )
        assert block["version"]["scheme"] == "pep440"

    def test_range_without_a_scheme_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scope=RANGE requires field: scheme"):
            applicability.validate_runtime_selector(runtime(version={"scope": "RANGE", "range": ">=0.22.1"}))

    def test_range_without_a_range_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scope=RANGE requires field: range"):
            applicability.validate_runtime_selector(runtime(version={"scope": "RANGE", "scheme": "pep440"}))

    def test_an_unknown_range_scheme_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="scheme must be one of"):
            applicability.validate_runtime_selector(
                runtime(version={"scope": "RANGE", "range": ">=1.0.0", "scheme": "guesswork"})
            )

    @pytest.mark.parametrize("scope", ["ALL", "UNSPECIFIED"])
    @pytest.mark.parametrize("payload", [{"exact": "0.22.1"}, {"range": ">=1"}, {"scheme": "pep440"}])
    def test_all_and_unspecified_forbid_version_payloads(self, scope, payload):
        with pytest.raises(ApplicabilityError, match="forbids field"):
            applicability.validate_runtime_selector(runtime(version={"scope": scope, **payload}))

    @pytest.mark.parametrize("scope", ["ALL", "UNSPECIFIED"])
    def test_a_bare_all_or_unspecified_scope_is_accepted(self, scope):
        assert applicability.validate_runtime_selector(runtime(version={"scope": scope}))

    def test_exact_forbids_a_range_payload(self):
        with pytest.raises(ApplicabilityError, match="scope=EXACT forbids field\\(s\\): range"):
            applicability.validate_runtime_selector(
                runtime(version={"scope": "EXACT", "exact": "0.22.1", "range": ">=1"})
            )

    def test_range_forbids_an_exact_payload(self):
        with pytest.raises(ApplicabilityError, match="scope=RANGE forbids field\\(s\\): exact"):
            applicability.validate_runtime_selector(
                runtime(version={"scope": "RANGE", "range": ">=1", "scheme": "pep440", "exact": "0.22.1"})
            )

    @pytest.mark.parametrize("bad", ["exact", "Range", "UNSPEC", "NONE", ""])
    def test_a_version_scope_typo_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="runtime.version.scope must be one of"):
            applicability.validate_runtime_selector(runtime(version={"scope": bad}))

    def test_the_image_digest_is_optional(self):
        assert "image_digest" not in applicability.validate_runtime_selector(runtime())

    def test_a_valid_image_digest_is_accepted(self):
        assert applicability.validate_runtime_selector(runtime(image_digest=DIGEST))["image_digest"] == DIGEST

    @pytest.mark.parametrize(
        "bad",
        [
            "bebcf9576b1720214319ee5c7ee4f7661954cbbf59ed3fcd188cd79a67f1967e",   # no prefix
            "sha256:BEBCF9576B1720214319EE5C7EE4F7661954CBBF59ED3FCD188CD79A67F1967E",  # uppercase
            "sha256:bebcf957",                                                     # too short
            "sha512:" + "a" * 64,                                                  # wrong algorithm
            "sha256:" + "g" * 64,                                                  # not hex
            "sha256:",                                                             # empty
        ],
    )
    def test_a_malformed_image_digest_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="runtime.image_digest"):
            applicability.validate_runtime_selector(runtime(image_digest=bad))

    def test_an_unknown_runtime_field_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="unknown field"):
            applicability.validate_runtime_selector(runtime(image_tag="nvcr.io/nvidia/vllm:26.06-py3"))


class TestRangeSchemesAreSemanticallyValidated:
    VALID = [
        ("pep440", ">=0.22.1"),
        ("pep440", ">=0.22.1,<0.23"),
        ("pep440", "==0.22.1"),
        ("semver", ">=1.3.0"),
        ("semver", ">=1.3.0,<2.0.0"),
        ("semver", ">=1.3.0-rc.1"),
        ("ngc_yy_mm", ">=26.06"),
        ("ngc_yy_mm", ">=26.06-py3"),
        ("ngc_yy_mm", ">=26.03,<=26.06"),
        ("trtllm_rc", ">=1.3.0rc21"),
        ("trtllm_rc", ">=1.3.0rc21,<1.3.0rc22"),
        ("trtllm_rc", "==1.3.0rc22"),
    ]
    INVALID = [
        # malformed operator
        ("pep440", ">==0.22.1"),
        ("semver", ">==1.3.0"),
        ("ngc_yy_mm", ">==26.06"),
        ("trtllm_rc", ">==1.3.0rc21"),
        # scheme / token mismatch
        ("semver", ">=26.06"),
        ("semver", ">=1.3.0rc21"),
        ("ngc_yy_mm", ">=1.3.0"),
        ("ngc_yy_mm", ">=1.3.0rc21"),
        ("trtllm_rc", ">=26.06"),
        ("trtllm_rc", ">=1.3.0"),
        # empty clause
        ("pep440", ">=0.22.1,"),
        ("semver", ">=1.3.0,,<2.0.0"),
        ("ngc_yy_mm", ",>=26.06"),
        ("trtllm_rc", ">=1.3.0rc21,"),
        # missing operator
        ("semver", "1.3.0"),
        ("ngc_yy_mm", "26.06"),
        ("trtllm_rc", "1.3.0rc21"),
        # prose
        ("pep440", "anything after 0.22.1"),
        ("semver", "newer than 1.3.0"),
        ("ngc_yy_mm", "the june release"),
        ("trtllm_rc", "rc21 or later"),
        # empty
        ("pep440", ""),
        ("semver", "   "),
    ]

    @pytest.mark.parametrize("scheme,spec", VALID, ids=lambda v: str(v))
    def test_a_valid_range_is_accepted(self, scheme, spec):
        assert applicability.validate_range(spec, scheme) == spec
        assert applicability.validate_runtime_selector(
            runtime(version={"scope": "RANGE", "range": spec, "scheme": scheme})
        )

    @pytest.mark.parametrize("scheme,spec", INVALID, ids=lambda v: str(v))
    def test_a_malformed_range_is_rejected(self, scheme, spec):
        with pytest.raises(ApplicabilityError):
            applicability.validate_range(spec, scheme)
        with pytest.raises(ApplicabilityError):
            applicability.validate_runtime_selector(
                runtime(version={"scope": "RANGE", "range": spec, "scheme": scheme})
            )

    @pytest.mark.parametrize("scheme", applicability._RANGE_SCHEMES)
    def test_every_scheme_has_valid_and_invalid_coverage(self, scheme):
        assert sum(1 for s, _ in self.VALID if s == scheme) >= 1
        assert sum(1 for s, _ in self.INVALID if s == scheme) >= 2

    def test_pep440_uses_the_real_specifier_parser(self):
        # A pep440-legal spelling that the hand-written token schemes would refuse.
        assert applicability.validate_range(">=0.22.1.dev0", "pep440")
        with pytest.raises(ApplicabilityError):
            applicability.validate_range(">=0.22.1.dev0", "semver")

    def test_a_non_string_range_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="must be str"):
            applicability.validate_range(22, "pep440")

    def test_a_direct_call_with_an_unknown_scheme_is_a_typed_failure(self):
        with pytest.raises(ApplicabilityError, match="scheme must be one of"):
            applicability.validate_range(">=1.0.0", "unknown")

    @pytest.mark.parametrize("scheme", ["", None, 7, "PEP440", "semver ", "Semver"])
    def test_no_unknown_scheme_leaks_an_untyped_error(self, scheme):
        # The token table is a dict; an unguarded lookup would surface KeyError to callers.
        with pytest.raises(ApplicabilityError, match="scheme must be one of"):
            applicability.validate_range(">=1.0.0", scheme)

    def test_the_scheme_is_checked_before_the_spec(self):
        # Both are wrong; the scheme failure is the one a caller must see first.
        with pytest.raises(ApplicabilityError, match="scheme must be one of"):
            applicability.validate_range(22, "unknown")

    @pytest.mark.parametrize("scheme", applicability._RANGE_SCHEMES)
    def test_every_declared_scheme_dispatches_without_a_key_error(self, scheme):
        try:
            applicability.validate_range(">=1.0.0", scheme)
        except ApplicabilityError:
            pass

    def test_one_generic_regex_no_longer_governs_all_schemes(self):
        assert not hasattr(applicability, "_RANGE_RE")


class TestContradictoryAllSelectors:
    @pytest.mark.parametrize(
        "version",
        [
            {"scope": "EXACT", "exact": "0.22.1"},
            {"scope": "RANGE", "range": ">=0.22.1", "scheme": "pep440"},
        ],
    )
    def test_family_all_cannot_narrow_the_version(self, version):
        with pytest.raises(ApplicabilityError, match="runtime.family=ALL contradicts version.scope"):
            applicability.validate_runtime_selector(runtime(family="ALL", version=version))

    def test_family_all_cannot_carry_an_image_digest(self):
        with pytest.raises(ApplicabilityError, match="contradicts an image_digest"):
            applicability.validate_runtime_selector(
                runtime(family="ALL", version={"scope": "ALL"}, image_digest=DIGEST)
            )

    @pytest.mark.parametrize("scope", ["ALL", "UNSPECIFIED"])
    def test_family_all_stays_valid_with_an_unnarrowed_version(self, scope):
        assert applicability.validate_runtime_selector(
            runtime(family="ALL", version={"scope": scope})
        )["family"] == "ALL"

    def test_a_named_family_may_still_pin_a_version_and_digest(self):
        assert applicability.validate_runtime_selector(runtime(image_digest=DIGEST))

    @pytest.mark.parametrize(
        "field,value",
        [("hardware_profile_hash", BARE_HASH), ("device_descriptor_digest", DIGEST)],
    )
    def test_device_class_all_cannot_carry_a_descriptor(self, field, value):
        with pytest.raises(ApplicabilityError, match=f"device_class=ALL contradicts field\\(s\\): {field}"):
            applicability.validate_platform_selector(platform(device_class="ALL", **{field: value}))

    def test_device_class_all_reports_both_contradictions_at_once(self):
        with pytest.raises(ApplicabilityError, match="device_descriptor_digest, hardware_profile_hash"):
            applicability.validate_platform_selector(
                platform(device_class="ALL", hardware_profile_hash=BARE_HASH, device_descriptor_digest=DIGEST)
            )

    def test_device_class_all_stays_valid_without_descriptors(self):
        assert applicability.validate_platform_selector(platform(device_class="ALL"))

    def test_a_named_device_class_may_still_carry_descriptors(self):
        assert applicability.validate_platform_selector(
            platform(hardware_profile_hash=BARE_HASH, device_descriptor_digest=DIGEST)
        )

    def test_an_explicit_null_is_not_a_contradiction(self):
        # The concept allows image_digest: null; only a real digest narrows.
        assert applicability.validate_runtime_selector(
            {"family": "ALL", "version": {"scope": "ALL"}, "image_digest": None}
        )

    def test_the_contradiction_surfaces_through_the_whole_block(self):
        block = applicable(runtime=runtime(family="ALL"))
        with pytest.raises(ApplicabilityError, match="runtime.family=ALL contradicts"):
            applicability.validate_applicability(block)


class TestPlatformSelector:
    @pytest.mark.parametrize("device_class", ["dgx_spark", "proart_p16", "ALL"])
    def test_every_device_class_is_accepted(self, device_class):
        assert applicability.validate_platform_selector(platform(device_class=device_class))

    def test_the_device_classes_are_the_imported_platforms(self):
        from Gepetto.E3.llmac import harvest

        assert applicability.DEVICE_CLASSES == harvest.PLATFORMS + ("ALL",)

    @pytest.mark.parametrize("bad", ["dgx-spark", "spark", "Spark", "all", "spark-509a", "internal_2", ""])
    def test_a_device_class_typo_or_instance_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="platform.device_class must be one of"):
            applicability.validate_platform_selector(platform(device_class=bad))

    def test_the_optional_digests_are_optional(self):
        block = applicability.validate_platform_selector(platform())
        assert "hardware_profile_hash" not in block

    def test_a_valid_hardware_profile_hash_is_accepted(self):
        assert applicability.validate_platform_selector(platform(hardware_profile_hash=BARE_HASH))

    def test_a_valid_device_descriptor_digest_is_accepted(self):
        assert applicability.validate_platform_selector(platform(device_descriptor_digest=DIGEST))

    @pytest.mark.parametrize("bad", [DIGEST, BARE_HASH.upper(), "abc", ""])
    def test_a_malformed_hardware_profile_hash_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="hardware_profile_hash"):
            applicability.validate_platform_selector(platform(hardware_profile_hash=bad))

    @pytest.mark.parametrize("bad", [BARE_HASH, "sha256:abc", "sha256:" + "A" * 64])
    def test_a_malformed_device_descriptor_digest_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError, match="device_descriptor_digest"):
            applicability.validate_platform_selector(platform(device_descriptor_digest=bad))

    def test_governance_client_identity_is_not_a_platform_field(self):
        with pytest.raises(ApplicabilityError, match="unknown field"):
            applicability.validate_platform_selector(platform(client_id="internal_2"))

    def test_device_id_is_not_a_platform_field(self):
        with pytest.raises(ApplicabilityError, match="unknown field"):
            applicability.validate_platform_selector(platform(device_id="spark-509a"))


class TestApplicabilityBlock:
    def test_a_complete_block_validates(self):
        assert applicability.validate_applicability(applicable())

    @pytest.mark.parametrize("missing", ["subject", "runtime", "platform"])
    def test_every_selector_is_required(self, missing):
        block = {k: v for k, v in applicable().items() if k != missing}
        with pytest.raises(ApplicabilityError, match=f"missing required selector\\(s\\): {missing}"):
            applicability.validate_applicability(block)

    def test_an_unknown_selector_is_rejected(self):
        with pytest.raises(ApplicabilityError, match="unknown field"):
            applicability.validate_applicability({**applicable(), "locator": {}})

    @pytest.mark.parametrize("value", [None, [], "applicability", 7])
    def test_a_non_mapping_is_a_typed_failure(self, value):
        with pytest.raises(ApplicabilityError, match="must be a mapping"):
            applicability.validate_applicability(value)


class TestUnspecifiedIsNotAuthorizationCapable:
    def test_an_unspecified_version_requires_derivation(self):
        block = applicable(runtime=runtime(version={"scope": "UNSPECIFIED"}))
        assert applicability.classify_authorization(block) == applicability.REQUIRES_DERIVATION

    @pytest.mark.parametrize(
        "version",
        [
            {"scope": "EXACT", "exact": "0.22.1"},
            {"scope": "RANGE", "range": ">=0.22.1", "scheme": "pep440"},
            {"scope": "ALL"},
        ],
    )
    def test_every_other_scope_is_authorization_capable(self, version):
        block = applicable(runtime=runtime(version=version))
        assert applicability.classify_authorization(block) == applicability.AUTHORIZATION_CAPABLE

    def test_unspecified_stays_non_authorizing_whatever_else_is_exact(self):
        # A pinned image digest does not rescue an unnamed version.
        block = applicable(runtime=runtime(version={"scope": "UNSPECIFIED"}, image_digest=DIGEST))
        assert applicability.classify_authorization(block) == applicability.REQUIRES_DERIVATION

    def test_classification_validates_before_it_classifies(self):
        with pytest.raises(ApplicabilityError):
            applicability.classify_authorization(applicable(runtime=runtime(family="vLLM")))

    def test_the_two_classes_are_the_whole_vocabulary(self):
        assert applicability.AUTHORIZATION_CAPABLE != applicability.REQUIRES_DERIVATION

    def test_classification_does_not_authorize(self):
        # The module reports capability only; no authorize/reject entry point exists here.
        assert not hasattr(applicability, "authorize")
        assert not hasattr(applicability, "reject_cell")


class TestAuthorityIds:
    @pytest.mark.parametrize(
        "value",
        [
            "org:nvidia",
            "project:vllm-project/vllm",
            "github:sgl-project/sglang",
            "github:foloumi",
            "device:spark-509a",
            "operator:mirko",
            "rule:gate-served-model-name@v1",
            "org:NVIDIA",
            "project:TensorRT-LLM",
            "rule:kv-budget@v2",
            "org:hugging.face",
            "rule:kv_budget_v2",
        ],
    )
    def test_a_valid_authority_id_is_accepted(self, value):
        assert applicability.validate_authority_id(value) == value

    def test_plus_is_outside_the_reference_character_set(self):
        # The contract is the existing safe reference characters minus the ':' separator;
        # '+' was never in that set.
        assert applicability.validate_authority_id("rule:kv-budget@v2")
        with pytest.raises(ApplicabilityError, match="disallowed characters"):
            applicability.validate_authority_id("rule:kv_budget+v2")

    @pytest.mark.parametrize("namespace", applicability.AUTHORITY_NAMESPACES)
    def test_every_namespace_is_usable(self, namespace):
        assert applicability.validate_authority_id(f"{namespace}:actor")

    @pytest.mark.parametrize(
        "bad",
        [
            "nvidia",                       # no namespace
            "vendor:nvidia",                # unknown namespace
            "Org:nvidia",                   # namespace must be lowercase
            "ORG:nvidia",
            "org:",                         # empty value
            ":nvidia",                      # empty namespace
            "org:the nvidia corporation",   # prose / whitespace
            "org:nvidia corp",
            "org:nvidia;rm -rf /",          # shell metacharacters
            "org:nvidia|cat",
            "org:$(whoami)",
            "org:`id`",
            "org:nvidia&",
            "org:nvidia>out",
            "org:nvidia*",
            "org:nvidia\\x",
            "org:nvidia\n",
            "org:a:b",                      # ambiguous second separator
            "org:'quoted'",
            "rule:kv_budget+v2",            # '+' is outside the reference set
            "org:nvidia+corp",
        ],
    )
    def test_an_invalid_authority_id_is_rejected(self, bad):
        with pytest.raises(ApplicabilityError):
            applicability.validate_authority_id(bad)

    @pytest.mark.parametrize("value", [None, 7, [], {}])
    def test_a_non_string_authority_id_is_rejected(self, value):
        with pytest.raises(ApplicabilityError, match="must be str"):
            applicability.validate_authority_id(value)

    def test_the_namespace_set_is_the_concept_set(self):
        assert applicability.AUTHORITY_NAMESPACES == (
            "org", "project", "github", "device", "operator", "rule",
        )


class TestDeviceClassReach:
    """Reach, asked against one real machine class. It reports no authority of any kind."""

    def test_the_same_concrete_class_matches(self):
        assert applicability.matches_device_class(applicable(), "dgx_spark") is True

    def test_a_selector_for_every_class_matches_a_concrete_one(self):
        selector = applicable(platform=platform(device_class=applicability.DEVICE_CLASS_ALL))
        assert applicability.matches_device_class(selector, "dgx_spark") is True
        assert applicability.matches_device_class(selector, "proart_p16") is True

    def test_another_concrete_class_does_not_match(self):
        selector = applicable(platform=platform(device_class="proart_p16"))
        assert applicability.matches_device_class(selector, "dgx_spark") is False

    @pytest.mark.parametrize("asked", ["ALL", "spark", "", None, 7])
    def test_a_non_concrete_requested_class_is_refused(self, asked):
        with pytest.raises(ApplicabilityError, match="one concrete class"):
            applicability.matches_device_class(applicable(), asked)

    def test_the_selector_itself_is_validated_first(self):
        with pytest.raises(ApplicabilityError):
            applicability.matches_device_class(
                applicable(platform=platform(device_class="dgx-spark")), "dgx_spark"
            )

    def test_reach_says_nothing_about_authorization(self):
        """An UNSPECIFIED version still reaches the class; only capability is withheld."""
        selector = applicable(runtime=runtime(version={"scope": "UNSPECIFIED"}))
        assert applicability.matches_device_class(selector, "dgx_spark") is True
        assert applicability.classify_authorization(selector) == applicability.REQUIRES_DERIVATION
