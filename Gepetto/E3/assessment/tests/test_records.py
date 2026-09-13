# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Qualification Record Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentQualificationRecordTests"
# FilePath: "Gepetto/E3/assessment/tests/test_records.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Qualification record, tier fence, and normative test depth derivation tests."
# DocID: "bl134-assessment-qualification-record-tests-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentMeasurementRecords"]
# DependsOn: ["pip:pytest"]
# ---

"""Qualification record, tier fence, and normative test depth derivation tests."""

from __future__ import annotations

import json

import pytest

from Gepetto.E3.assessment.contracts import AssessmentSubject, ContractError
from Gepetto.E3.assessment.records import (
    CANDIDATE_READINESS_CRITERIA,
    SUBJECT_DEPTH_RULES,
    AdoptionRuling,
    DimensionOutcome,
    QualificationRecord,
    RejectionCause,
    TestDepth,
    TestDepthDecision,
    Tier,
    Verdict,
    derive_test_depth,
)

SUBJECT_DIGEST = "sha256:" + "1" * 64
OTHER_DIGEST = "sha256:" + "2" * 64


def subject(**overrides) -> AssessmentSubject:
    values = {
        "runtime_profile_id": "vllm-qwen32b-fp4",
        "device": "device-a",
        "hardware_provenance": {"accelerator": "example-gpu", "driver": "1.2.3"},
        "model_artifact": "vendor/model-32b",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "runtime": "vllm",
        "runtime_version": "0.11.0",
        "container_identity": "registry/runtime@sha256:container-digest",
        "tool_parser": {"name": "parser-a", "strict": True},
        "reasoning_parser": {"name": "reasoning-a", "mode": "tagged"},
        "effective_launch_parameters": {
            "max_context": 32768,
            "kv_cache_budget": 0.8,
            "tokenizer_mode": "auto",
        },
        "sampling_parameters": {"temperature": 0.0, "seed": 7, "max_tokens": 1024},
    }
    values.update(overrides)
    return AssessmentSubject.create(**values)


def outcome(**overrides) -> DimensionOutcome:
    values = {
        "dimension": "capability_quality",
        "output_mode": "free",
        "verdict": Verdict.PASS,
        "metrics": {"pass_rate": 1.0, "tasks": 6},
        "rationale": "every admitted task passed its oracle",
    }
    values.update(overrides)
    return DimensionOutcome(**values)


def readiness(verdict: Verdict = Verdict.PASS) -> dict[str, Verdict]:
    return {name: verdict for name in CANDIDATE_READINESS_CRITERIA}


def depth_decision() -> TestDepthDecision:
    return TestDepthDecision(TestDepth.FULL, (), "prev is None: nothing to regress")


def record(**overrides) -> QualificationRecord:
    values = {
        "subject_identity": SUBJECT_DIGEST,
        "model_artifact": "ocicek/Qwen3.6-27B-NVFP4",
        "dimension_outcomes": (
            outcome(),
            outcome(dimension="tool_agent_capability", output_mode="structured"),
        ),
        "container_image_ref": "registry/vllm:0.11.0",
        "observed_image_id": "sha256:observed-image-id",
        "model_revision": "sha256:model-artifact-revision",
        "quantization": "NVFP4",
        "tool_parser": {"name": "parser-a"},
        "reasoning_parser": {"name": "reasoning-a"},
        "container_id": "container-7f3a",
        "run_id": "run:abc123def456",
        "scratch_dir_name": "abc123def456",
        "purge_status": "purged",
        "candidate_readiness": readiness(),
        "test_depth": depth_decision(),
        "spec_fingerprints": {"assessment_spec": "sha256:spec", "inventory": "2.0.0"},
        "tier": Tier.STACK,
        # AP-8/4: STACK follows the ruling, so the default fixture carries one.
        "adoption_ruling": ruling(),
    }
    values.update(overrides)
    return QualificationRecord.create(**values)


# --- Tier and rejection cause -------------------------------------------------


def test_rejected_tier_requires_a_cause():
    with pytest.raises(ContractError, match="requires a rejection cause"):
        record(tier=Tier.REJECTED)


@pytest.mark.parametrize("tier", [Tier.STACK, Tier.SECONDARY, Tier.LEGACY])
def test_every_other_tier_forbids_a_cause(tier):
    with pytest.raises(ContractError, match="cannot carry a rejection cause"):
        record(tier=tier, rejection_cause=RejectionCause.RETIRED)


@pytest.mark.parametrize("cause", list(RejectionCause))
def test_rejected_tier_accepts_each_closed_cause(cause):
    assert record(tier=Tier.REJECTED, rejection_cause=cause).rejection_cause is cause


def test_tier_and_rejection_cause_are_closed_sets():
    assert [item.value for item in Tier] == [
        "stack", "secondary", "legacy", "rejected",
    ]
    assert [item.value for item in RejectionCause] == ["retired", "runtime_ineligible"]


# --- The LEGACY fence ---------------------------------------------------------


def test_legacy_admits_unrecorded_measurements():
    legacy = record(
        tier=Tier.LEGACY,
        dimension_outcomes=(
            outcome(
                verdict=Verdict.UNRECORDED,
                metrics={},
                rationale="operator-transcribed profile, never measured here",
            ),
        ),
        candidate_readiness=readiness(Verdict.UNRECORDED),
    )
    assert legacy.tier is Tier.LEGACY


@pytest.mark.parametrize("tier", [Tier.STACK, Tier.SECONDARY, Tier.REJECTED])
def test_no_other_tier_admits_an_unrecorded_dimension(tier):
    cause = RejectionCause.RETIRED if tier is Tier.REJECTED else None
    with pytest.raises(ContractError, match="only a LEGACY qualification"):
        record(
            tier=tier,
            rejection_cause=cause,
            dimension_outcomes=(
                outcome(verdict=Verdict.UNRECORDED, metrics={}, rationale="not run"),
            ),
        )


def test_no_other_tier_admits_an_unrecorded_readiness_criterion():
    mixed = readiness()
    mixed["CR3"] = Verdict.UNRECORDED
    with pytest.raises(ContractError, match="CR3"):
        record(candidate_readiness=mixed)


def test_unrecorded_outcome_cannot_carry_metrics():
    with pytest.raises(ContractError, match="cannot carry metrics"):
        outcome(verdict=Verdict.UNRECORDED, metrics={"pass_rate": 1.0})


def test_recorded_outcome_requires_metrics():
    with pytest.raises(ContractError, match="requires metrics"):
        outcome(metrics={})


# --- DimensionOutcome ---------------------------------------------------------


def test_outcome_is_keyed_by_dimension_and_output_mode():
    free = outcome(output_mode="free")
    structured = outcome(output_mode="structured")
    assert free.key == ("capability_quality", "free")
    assert structured.key != free.key
    assert record(dimension_outcomes=(free, structured)).dimension_outcomes == (
        free,
        structured,
    )


def test_repeated_dimension_output_mode_pair_is_refused():
    with pytest.raises(ContractError, match="repeats a"):
        record(dimension_outcomes=(outcome(), outcome()))


def test_outcome_rationale_must_be_one_non_empty_line():
    with pytest.raises(ContractError, match="single line"):
        outcome(rationale="first line\nsecond line")
    with pytest.raises(ContractError, match="non-empty"):
        outcome(rationale="   ")


def test_qualification_requires_at_least_one_outcome():
    with pytest.raises(ContractError, match="at least one dimension outcome"):
        record(dimension_outcomes=())


# --- Candidate readiness ------------------------------------------------------


def test_candidate_readiness_carries_exactly_cr1_through_cr5():
    assert CANDIDATE_READINESS_CRITERIA == ("CR1", "CR2", "CR3", "CR4", "CR5")
    assert set(record().candidate_readiness) == set(CANDIDATE_READINESS_CRITERIA)


def test_partial_candidate_readiness_is_refused():
    partial = readiness()
    partial.pop("CR5")
    with pytest.raises(ContractError, match="missing=\\['CR5'\\]"):
        record(candidate_readiness=partial)


def test_unknown_candidate_readiness_criterion_is_refused():
    extra = readiness()
    extra["CR6"] = Verdict.PASS
    with pytest.raises(ContractError, match="unknown=\\['CR6'\\]"):
        record(candidate_readiness=extra)


# --- AdoptionRuling -----------------------------------------------------------


def ruling(**overrides) -> AdoptionRuling:
    values = {
        "subject_identity": SUBJECT_DIGEST,
        "ruled_on": "2026-09-12T09:30:00+00:00",
        "ruled_by": "Mirko Kubin",
        "rationale": "clears every dimension and the readiness block",
    }
    values.update(overrides)
    return AdoptionRuling.create(**values)


def test_adoption_ruling_derives_and_verifies_its_identity():
    built = ruling()
    assert built.ruling_identity.startswith("sha256:")
    assert AdoptionRuling.from_dict(built.to_dict()) == built


def test_adoption_ruling_identity_covers_every_field():
    assert ruling().ruling_identity != ruling(ruled_by="Somebody Else").ruling_identity
    assert ruling().ruling_identity != ruling(rationale="different reason").ruling_identity
    assert (
        ruling().ruling_identity
        != ruling(ruled_on="2026-09-12T09:30:01+00:00").ruling_identity
    )


def test_adoption_ruling_refuses_a_tampered_identity():
    data = ruling().to_dict()
    data["ruled_by"] = "Somebody Else"
    with pytest.raises(ContractError, match="does not match the complete ruling"):
        AdoptionRuling.from_dict(data)


@pytest.mark.parametrize(
    "field",
    ["subject_identity", "ruled_on", "ruled_by", "rationale"],
)
def test_every_adoption_ruling_field_is_mandatory_and_non_empty(field):
    with pytest.raises(ContractError):
        ruling(**{field: "   "})


@pytest.mark.parametrize(
    "moment",
    ["2026-09-12T09:30:00", "2026-09-12T09:30:00+02:00", "12.09.2026"],
)
def test_adoption_ruling_requires_an_iso_utc_instant(moment):
    with pytest.raises(ContractError, match="ISO-8601"):
        ruling(ruled_on=moment)


def test_adoption_ruling_accepts_the_zulu_spelling():
    assert ruling(ruled_on="2026-09-12T09:30:00Z").ruled_on == "2026-09-12T09:30:00Z"


def test_adoption_ruling_must_name_the_qualified_subject():
    with pytest.raises(ContractError, match="different subject"):
        record(adoption_ruling=ruling(subject_identity=OTHER_DIGEST))


def test_adoption_ruling_is_optional_below_stack_and_required_at_stack():
    """AP-8/4: the ruling comes first and the tier follows it."""
    assert record(tier=Tier.SECONDARY, adoption_ruling=None).adoption_ruling is None
    assert record().adoption_ruling == ruling()
    with pytest.raises(ContractError, match="requires a persisted adoption ruling"):
        record(adoption_ruling=None)


# --- QualificationRecord identity and serialization ---------------------------


def test_qualification_identity_is_derived_and_stable():
    assert record().qualification_identity == record().qualification_identity
    assert record().qualification_identity.startswith("sha256:")


@pytest.mark.parametrize(
    "override",
    [
        {"container_image_ref": "registry/vllm:0.11.1"},
        {"observed_image_id": "sha256:another-image-id"},
        {"model_revision": "sha256:another-revision"},
        {"quantization": None},
        {"tool_parser": None},
        {"reasoning_parser": {"name": "reasoning-b"}},
        {"container_id": "container-0000"},
        {"run_id": "run:def456abc123", "scratch_dir_name": "def456abc123"},
        {"run_id": "operator-entry", "scratch_dir_name": None},
        {"purge_status": "retained"},
        {"candidate_readiness": {**readiness(), "CR2": Verdict.FAIL}},
        {"spec_fingerprints": {"assessment_spec": "sha256:other"}},
        {"tier": Tier.SECONDARY},
        {
            "subject_identity": OTHER_DIGEST,
            # The ruling names its subject, so it moves with it.
            "adoption_ruling": ruling(subject_identity=OTHER_DIGEST),
        },
        {"adoption_ruling": ruling(rationale="a different reason")},
        {
            "test_depth": TestDepthDecision(
                TestDepth.REGRESSION, (), "container_identity changed"
            )
        },
    ],
)
def test_every_recorded_fact_moves_the_qualification_identity(override):
    assert record(**override).qualification_identity != record().qualification_identity


def test_outcome_order_does_not_move_the_identity():
    first = outcome()
    second = outcome(dimension="tool_agent_capability", output_mode="structured")
    assert (
        record(dimension_outcomes=(first, second)).qualification_identity
        == record(dimension_outcomes=(second, first)).qualification_identity
    )


def test_qualification_round_trips_through_plain_json():
    built = record(adoption_ruling=ruling())
    restored = QualificationRecord.from_dict(
        json.loads(json.dumps(built.to_dict()))
    )
    assert restored == built
    assert restored.to_dict() == built.to_dict()


def test_qualification_refuses_a_tampered_record():
    data = record().to_dict()
    data["purge_status"] = "retained"
    with pytest.raises(ContractError, match="does not match the complete record"):
        QualificationRecord.from_dict(data)


def test_qualification_from_dict_is_field_strict():
    data = record().to_dict()
    data["extra"] = 1
    with pytest.raises(ContractError, match="unknown=\\['extra'\\]"):
        QualificationRecord.from_dict(data)
    data = record().to_dict()
    data.pop("observed_image_id")
    with pytest.raises(ContractError, match="missing=\\['observed_image_id'\\]"):
        QualificationRecord.from_dict(data)


@pytest.mark.parametrize(
    "field",
    [
        "container_image_ref", "observed_image_id", "model_revision",
        "container_id", "run_id", "purge_status",
    ],
)
def test_launch_and_provenance_facts_are_mandatory(field):
    with pytest.raises(ContractError, match=field):
        record(**{field: "   "})


def test_optional_launch_facts_mirror_the_subject():
    empty = record(quantization=None, tool_parser=None, reasoning_parser=None)
    assert empty.quantization is None
    assert empty.tool_parser is None
    with pytest.raises(ContractError, match="non-empty object"):
        record(tool_parser={})


def test_spec_fingerprints_must_be_present_and_named():
    with pytest.raises(ContractError, match="spec_fingerprints"):
        record(spec_fingerprints={})
    with pytest.raises(ContractError, match="spec_fingerprints"):
        record(spec_fingerprints={"assessment_spec": ""})


def test_subject_identity_must_be_a_canonical_digest():
    with pytest.raises(ContractError, match="canonical sha256 digest"):
        record(subject_identity="model-32b")


# --- scratch_dir_name (WO-6-B1) -----------------------------------------------


def test_a_matching_run_id_and_scratch_dir_name_pair_is_accepted():
    built = record(run_id="run:0123456789abcdef", scratch_dir_name="0123456789abcdef")
    assert built.scratch_dir_name == "0123456789abcdef"
    assert QualificationRecord.from_dict(built.to_dict()) == built


def test_a_bare_hex_run_id_is_its_own_scratch_dir_name():
    assert record(
        run_id="0123456789abcdef", scratch_dir_name="0123456789abcdef"
    ).scratch_dir_name == "0123456789abcdef"


@pytest.mark.parametrize(
    "run_id,scratch_dir_name",
    [
        ("run:abc123def456", "abc123def457"),          # a different run's directory
        ("run:abc123def456", "run:abc123def456"),      # the prefix left on
        ("run:abc123def456", "ABC123DEF456"),          # not lowercase
        ("run:abc123def456", "abc"),                   # too short
        ("run:abc123def456", "abc123def456" * 6),      # too long
        ("run:abc123def456", "abc123def45g"),          # not hex
        ("run:abc123def456", "../escape"),
    ],
)
def test_a_mismatched_pair_raises(run_id, scratch_dir_name):
    with pytest.raises(ContractError, match="scratch_dir_name"):
        record(run_id=run_id, scratch_dir_name=scratch_dir_name)


def test_a_run_id_that_names_a_directory_may_not_omit_it():
    with pytest.raises(ContractError, match="scratch_dir_name is required"):
        record(run_id="run:abc123def456", scratch_dir_name=None)


def test_a_run_id_that_names_no_directory_may_omit_it():
    """An operator-entered legacy profile has no run, so no directory exists."""
    assert record(run_id="operator-entry", scratch_dir_name=None).scratch_dir_name is None


def test_scratch_dir_name_moves_the_qualification_identity():
    assert (
        record(run_id="run:0123456789abcdef", scratch_dir_name="0123456789abcdef")
        .qualification_identity
        != record().qualification_identity
    )


# --- TestDepthDecision --------------------------------------------------------


def test_test_depth_is_a_closed_set():
    assert [item.value for item in TestDepth] == ["full", "regression", "probe"]


def test_probe_must_name_its_dimensions():
    with pytest.raises(ContractError, match="must name its dimensions"):
        TestDepthDecision(TestDepth.PROBE, (), "sampling_parameters.top_p changed")


@pytest.mark.parametrize("depth", [TestDepth.FULL, TestDepth.REGRESSION])
def test_only_probe_carries_dimensions(depth):
    with pytest.raises(ContractError, match="names no dimensions"):
        TestDepthDecision(depth, ("capability_quality",), "device changed")


def test_probe_dimensions_must_be_unique_and_non_empty():
    with pytest.raises(ContractError, match="unique"):
        TestDepthDecision(TestDepth.PROBE, ("a", "a"), "x changed")
    with pytest.raises(ContractError, match="non-empty"):
        TestDepthDecision(TestDepth.PROBE, ("",), "x changed")


def test_decision_reason_is_one_mandatory_line():
    with pytest.raises(ContractError, match="non-empty"):
        TestDepthDecision(TestDepth.FULL, (), "")
    with pytest.raises(ContractError, match="single line"):
        TestDepthDecision(TestDepth.FULL, (), "device changed\nand so did the model")


def test_decision_round_trips():
    decision = TestDepthDecision(
        TestDepth.PROBE, ("capability_quality",), "sampling_parameters.top_p changed"
    )
    assert TestDepthDecision.from_dict(decision.to_dict()) == decision


# --- derive_test_depth: the normative table -----------------------------------


def test_no_predecessor_is_full():
    decision = derive_test_depth(None, subject())
    assert decision.depth is TestDepth.FULL
    assert decision.dimensions == ()
    assert "prev is None" in decision.reason


@pytest.mark.parametrize(
    "override",
    [
        {"model_artifact": "vendor/model-70b"},
        {"model_revision": "sha256:another-revision"},
        {"quantization": "FP8"},
        {"quantization": None},
        {"device": "device-b"},
        {"hardware_provenance": {"accelerator": "other-gpu", "driver": "1.2.3"}},
    ],
)
def test_model_and_hardware_fields_force_full(override):
    decision = derive_test_depth(subject(), subject(**override))
    assert decision.depth is TestDepth.FULL
    assert next(iter(override)) in decision.reason


def test_runtime_family_forces_full():
    decision = derive_test_depth(subject(), subject(runtime="sglang"))
    assert decision.depth is TestDepth.FULL
    assert "runtime changed" in decision.reason


def test_runtime_version_major_jump_forces_full():
    decision = derive_test_depth(subject(), subject(runtime_version="1.0.0"))
    assert decision.depth is TestDepth.FULL
    assert "major versions" in decision.reason


def test_runtime_version_minor_and_patch_jumps_are_regression():
    for version in ("0.11.1", "0.12.0", "0.11.0.post1"):
        decision = derive_test_depth(subject(), subject(runtime_version=version))
        assert decision.depth is TestDepth.REGRESSION, version
        assert "runtime_version" in decision.reason


def test_runtime_version_major_is_parsed_not_string_compared():
    # "9.1.0" sorts above "10.0.0" as a string and below it as a version.
    decision = derive_test_depth(
        subject(runtime_version="9.1.0"), subject(runtime_version="10.0.0")
    )
    assert decision.depth is TestDepth.FULL
    decision = derive_test_depth(
        subject(runtime_version="10.0.0"), subject(runtime_version="10.2.0")
    )
    assert decision.depth is TestDepth.REGRESSION


def test_unparseable_runtime_version_fails_closed_to_full():
    decision = derive_test_depth(
        subject(runtime_version="0.11.0"), subject(runtime_version="nightly")
    )
    assert decision.depth is TestDepth.FULL
    assert "not parseable" in decision.reason


@pytest.mark.parametrize(
    "override",
    [
        {"container_identity": "registry/runtime@sha256:other-digest"},
        {"tool_parser": {"name": "parser-b", "strict": True}},
        {"tool_parser": None},
        {"reasoning_parser": {"name": "reasoning-b", "mode": "tagged"}},
    ],
)
def test_container_and_parser_fields_are_regression(override):
    decision = derive_test_depth(subject(), subject(**override))
    assert decision.depth is TestDepth.REGRESSION
    assert next(iter(override)) in decision.reason


@pytest.mark.parametrize(
    "key",
    ["tokenizer_mode", "tokenizer", "chat_template", "chat-template", "CHAT_TEMPLATE"],
)
def test_tokenizer_and_chat_template_keys_are_regression(key):
    before = subject(effective_launch_parameters={key: "auto"})
    after = subject(effective_launch_parameters={key: "custom"})
    decision = derive_test_depth(before, after)
    assert decision.depth is TestDepth.REGRESSION
    assert "tokenizer/chat-template identity" in decision.reason


def test_tokenizer_identity_outranks_an_affects_entry():
    before = subject(effective_launch_parameters={"tokenizer_mode": "auto"})
    after = subject(effective_launch_parameters={"tokenizer_mode": "slow"})
    decision = derive_test_depth(
        before, after, affects={"tokenizer_mode": ("capability_quality",)}
    )
    assert decision.depth is TestDepth.REGRESSION


@pytest.mark.parametrize(
    "field", ["effective_launch_parameters", "sampling_parameters"]
)
def test_an_undeclared_key_is_regression(field):
    before = subject(**{field: {"knob": 1}})
    after = subject(**{field: {"knob": 2}})
    decision = derive_test_depth(before, after)
    assert decision.depth is TestDepth.REGRESSION
    assert f"{field}.knob" in decision.reason


@pytest.mark.parametrize(
    "field", ["effective_launch_parameters", "sampling_parameters"]
)
def test_an_added_or_removed_key_counts_as_changed(field):
    before = subject(**{field: {"knob": 1}})
    after = subject(**{field: {"knob": 1, "extra": 2}})
    assert derive_test_depth(before, after).depth is TestDepth.REGRESSION
    assert derive_test_depth(after, before).depth is TestDepth.REGRESSION


@pytest.mark.parametrize(
    "field", ["effective_launch_parameters", "sampling_parameters"]
)
def test_a_declared_key_narrows_to_a_probe(field):
    before = subject(**{field: {"top_p": 1.0}})
    after = subject(**{field: {"top_p": 0.9}})
    decision = derive_test_depth(
        before, after, affects={"top_p": ("capability_quality",)}
    )
    assert decision.depth is TestDepth.PROBE
    assert decision.dimensions == ("capability_quality",)
    assert f"{field}.top_p" in decision.reason


def test_probe_dimensions_are_the_sorted_union_of_the_declared_keys():
    before = subject(sampling_parameters={"top_p": 1.0, "top_k": 50})
    after = subject(sampling_parameters={"top_p": 0.9, "top_k": 20})
    decision = derive_test_depth(
        before,
        after,
        affects={
            "top_p": ("reliability_faithfulness", "capability_quality"),
            "top_k": ("capability_quality",),
        },
    )
    assert decision.depth is TestDepth.PROBE
    assert decision.dimensions == ("capability_quality", "reliability_faithfulness")


def test_an_affects_entry_with_no_dimensions_is_refused():
    before = subject(sampling_parameters={"top_p": 1.0})
    after = subject(sampling_parameters={"top_p": 0.9})
    with pytest.raises(ContractError, match="names no dimensions"):
        derive_test_depth(before, after, affects={"top_p": ()})


def test_full_outranks_regression_and_probe():
    before = subject(sampling_parameters={"top_p": 1.0})
    after = subject(
        device="device-b",
        container_identity="registry/runtime@sha256:other",
        sampling_parameters={"top_p": 0.9},
    )
    decision = derive_test_depth(
        before, after, affects={"top_p": ("capability_quality",)}
    )
    assert decision.depth is TestDepth.FULL


def test_regression_outranks_probe():
    before = subject(sampling_parameters={"top_p": 1.0})
    after = subject(
        container_identity="registry/runtime@sha256:other",
        sampling_parameters={"top_p": 0.9},
    )
    decision = derive_test_depth(
        before, after, affects={"top_p": ("capability_quality",)}
    )
    assert decision.depth is TestDepth.REGRESSION


def test_derived_subject_identity_is_never_compared():
    assert SUBJECT_DEPTH_RULES["subject_identity"] == "derived"


def test_an_unchanged_subject_is_refused_rather_than_re_derived():
    with pytest.raises(ContractError, match="prev and new are identical"):
        derive_test_depth(subject(), subject())


def test_affects_defaults_to_empty_and_ships_no_register():
    """PL ruling: there is no AFFECTS_REGISTER, so PROBE has no case today."""
    default = derive_test_depth.__kwdefaults__["affects"]
    assert len(default) == 0
    before = subject(sampling_parameters={"top_p": 1.0})
    after = subject(sampling_parameters={"top_p": 0.9})
    assert derive_test_depth(before, after).depth is TestDepth.REGRESSION


# --- Fail-closed coverage of the table ----------------------------------------


def test_every_subject_field_is_classified_for_test_depth():
    """A field added to AssessmentSubject later must turn this red.

    Not amber, and not a silent FULL: the table's last row covers fields the
    normative table considered and left unnamed, never fields nobody has looked
    at yet.
    """
    unclassified = sorted(set(AssessmentSubject._FIELDS) - set(SUBJECT_DEPTH_RULES))
    assert unclassified == []
    stale = sorted(set(SUBJECT_DEPTH_RULES) - set(AssessmentSubject._FIELDS))
    assert stale == []


def test_the_table_classifies_each_field_exactly_as_the_work_order_states():
    assert dict(SUBJECT_DEPTH_RULES) == {
        "subject_identity": "derived",
        "model_artifact": "full",
        "model_revision": "full",
        "quantization": "full",
        "device": "full",
        "hardware_provenance": "full",
        "runtime": "full",
        "schema_version": "full",
        "runtime_profile_id": "full",
        "runtime_version": "runtime_version",
        "container_identity": "regression",
        "tool_parser": "regression",
        "reasoning_parser": "regression",
        "effective_launch_parameters": "keyed",
        "sampling_parameters": "keyed",
    }


def test_an_unclassified_field_is_refused_at_runtime(monkeypatch):
    # Built before the patch: `create` reads `_FIELDS` too, and the point here
    # is the derivation's refusal, not the constructor's.
    before, after = subject(), subject(device="device-b")
    monkeypatch.setattr(
        AssessmentSubject, "_FIELDS", AssessmentSubject._FIELDS + ("future_field",)
    )
    with pytest.raises(ContractError, match="not classified for test depth"):
        derive_test_depth(before, after)
    with pytest.raises(ContractError, match="not classified for test depth"):
        derive_test_depth(None, after)


# --- OBSERVED_UPSTREAM and the judgement rule (WO-7-B1) -----------------------


def upstream_outcome(**overrides) -> DimensionOutcome:
    # A pair the default `record()` does not already occupy.
    values = {
        "dimension": "context_capability",
        "output_mode": "free",
        "verdict": Verdict.OBSERVED_UPSTREAM,
        "metrics": {"upstream": {"inspect_evals/gpqa_diamond": {"accuracy": 0.6}}},
        "rationale": "1 standardized task measured upstream, not judged by Gepetto",
    }
    values.update(overrides)
    return DimensionOutcome(**values)


def test_the_verdict_set_is_the_three_plus_the_upstream_observation():
    assert [item.value for item in Verdict] == [
        "pass",
        "fail",
        "unrecorded",
        "observed_upstream",
    ]


def test_observed_upstream_is_recorded_and_therefore_requires_metrics():
    """The existing invariant is untouched: recorded verdicts carry numbers."""
    assert upstream_outcome().metrics
    with pytest.raises(ContractError, match="requires metrics"):
        upstream_outcome(metrics={})


def test_a_stack_record_may_carry_an_observed_upstream_cell():
    """The LEGACY fence keys on UNRECORDED, and OBSERVED_UPSTREAM is not that."""
    built = record(
        tier=Tier.STACK,
        dimension_outcomes=(outcome(), upstream_outcome()),
    )
    assert built.tier is Tier.STACK
    assert {item.verdict for item in built.dimension_outcomes} == {
        Verdict.PASS,
        Verdict.OBSERVED_UPSTREAM,
    }


@pytest.mark.parametrize("tier", [Tier.STACK, Tier.SECONDARY])
def test_a_non_legacy_record_with_unrecorded_is_still_refused(tier):
    """The fence this WO must not move."""
    with pytest.raises(ContractError, match="only a LEGACY qualification"):
        record(
            tier=tier,
            dimension_outcomes=(
                outcome(verdict=Verdict.UNRECORDED, metrics={}, rationale="not run"),
            ),
        )


@pytest.mark.parametrize("tier", [Tier.STACK, Tier.SECONDARY, Tier.REJECTED])
def test_a_record_with_only_upstream_cells_is_not_a_qualification(tier):
    """Measured by somebody else, judged by nobody here: a report, not a verdict."""
    from Gepetto.E3.assessment.records import QualificationJudgementError

    cause = RejectionCause.RETIRED if tier is Tier.REJECTED else None
    with pytest.raises(
        QualificationJudgementError, match="at least one cell judged by Gepetto"
    ):
        record(
            tier=tier,
            rejection_cause=cause,
            dimension_outcomes=(
                upstream_outcome(),
                upstream_outcome(output_mode="structured"),
            ),
        )


def test_one_judged_cell_is_enough():
    built = record(dimension_outcomes=(outcome(), upstream_outcome()))
    assert built.qualification_identity.startswith("sha256:")


def test_a_legacy_record_of_only_upstream_cells_is_admitted():
    """LEGACY is the tier for things this Assessment did not judge."""
    built = record(tier=Tier.LEGACY, dimension_outcomes=(upstream_outcome(),))
    assert built.tier is Tier.LEGACY


def test_an_upstream_cell_moves_the_qualification_identity():
    assert (
        record(dimension_outcomes=(outcome(), upstream_outcome())).qualification_identity
        != record(dimension_outcomes=(outcome(),)).qualification_identity
    )
