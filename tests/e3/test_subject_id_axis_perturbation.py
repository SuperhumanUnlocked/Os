# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Subject-Id Axis Perturbation Contract"
# DocType: "Test"
# System: "E3"
# Component: "E3.LlmacContracts.SubjectIdAxisPerturbation"
# FilePath: "tests/e3/test_subject_id_axis_perturbation.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-02"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Proves the subject-id composition by perturbation over generated input: moving exactly one
#   identity axis moves the id, moving a context field does not, and moving nothing is stable.
#   Owns no stored hash, reads no snapshot.
# Version: "0.1.0"
# DocID: "1b7d5c3e9a4f206d8c1e5b0a7f39d24c6e8b1a0f5d3c7924e6b8a1d0f5c3e792"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Subjects", "E3.Llmac.Identity", "E3.LlmacContracts.SnapshotBuilders"]
# DependsOn: ["pip:pytest"]
# ---

"""A stored hash proves a past run reproduced; it cannot say WHICH axis carried the identity.
Perturbation answers that directly and survives every re-quant, so nothing here needs an
artifact to stay true.
"""

import pytest

from Gepetto.E3.llmac.identity import SUBJECT_DESCRIPTOR_FIELDS, sha256_id
from Gepetto.E3.llmac.subjects import _subject_id_axes, snapshot_subject_id, validate_snapshot

from .snapshot_builders import build_snapshot, rederive


def subject_id(snapshot):
    """Rederived first: an axis move that left the API projection behind would be refused by
    the derived-field validator before the hash could be compared."""
    return snapshot_subject_id(rederive(snapshot))


def _descriptor(field, value):
    def apply(snapshot):
        snapshot["subject_descriptor"] = {**snapshot["subject_descriptor"], field: value}
        return snapshot

    return apply


def _top_level(field, value):
    def apply(snapshot):
        snapshot[field] = value
        return snapshot

    return apply


# One perturbation per axis of `_subject_id_axes`, each a legal value for its field so a moved
# id is the composition speaking and never a validator refusing.
AXIS_PERTURBATIONS = {
    "artifact_identity": _descriptor("artifact_identity", "hf:RedHatAI/Qwen3-32B-NVFP4@abc123"),
    "artifact_quant": _descriptor("quantization_build", "MXFP4"),
    "runtime_image_digest": _descriptor("runtime_image_digest", "sha256:bbbb"),
    "execution_mode": _descriptor("execution_mode", "offline"),
    "parser_backend": _descriptor("expected_parser", "hermes"),
    "startup_profile_hash": _top_level("startup_profile_hash", "0" * 64),
    "device_id": _top_level("device_id", "spark-509a"),
}

# The composite axis carries two members; covering only one would leave the other free to be
# dropped from the composition unnoticed.
PARSER_BACKEND_MEMBERS = {
    "parser": _descriptor("expected_parser", "hermes"),
    "backend": _descriptor("expected_backend", "marlin"),
}

# Descriptor and snapshot context: present, validated, and deliberately NOT identifying.
CONTEXT_PERTURBATIONS = {
    "model_revision": _descriptor("model_revision", "deadbeef"),
    "model_repo": _descriptor("model_repo", "RedHatAI/Qwen3-32B-NVFP4"),
    "runtime_image_tag": _descriptor("runtime_image_tag", "vllm:26.07"),
    "local_artifact_reference": _descriptor("local_artifact_reference", "local:somewhere-else"),
    "readiness_budget": _top_level("readiness_budget", 900),
    "profile_reference": _top_level("profile_reference", "profile:prp-999"),
    "launch_reference": _top_level("launch_reference", "PRP-2026-08-02-z9"),
}


class TestTheAxisSetIsFullyCovered:
    """A new axis with no perturbation would be a hole this file exists to refuse."""

    def test_every_declared_axis_has_a_perturbation(self):
        assert set(AXIS_PERTURBATIONS) == set(SUBJECT_DESCRIPTOR_FIELDS)

    def test_every_computed_axis_has_a_perturbation(self):
        assert set(AXIS_PERTURBATIONS) == set(_subject_id_axes(build_snapshot()))

    def test_no_context_perturbation_names_an_axis(self):
        assert not set(CONTEXT_PERTURBATIONS) & set(SUBJECT_DESCRIPTOR_FIELDS)


class TestMovingOneAxisMovesTheId:
    @pytest.mark.parametrize("axis", sorted(AXIS_PERTURBATIONS))
    def test_the_id_moves(self, axis):
        assert subject_id(AXIS_PERTURBATIONS[axis](build_snapshot())) != subject_id(build_snapshot())

    @pytest.mark.parametrize("axis", sorted(AXIS_PERTURBATIONS))
    def test_the_perturbed_snapshot_is_still_valid(self, axis):
        assert validate_snapshot(rederive(AXIS_PERTURBATIONS[axis](build_snapshot()))) is not None

    @pytest.mark.parametrize("member", sorted(PARSER_BACKEND_MEMBERS))
    def test_both_members_of_the_composite_axis_carry_identity(self, member):
        moved = PARSER_BACKEND_MEMBERS[member](build_snapshot())
        assert subject_id(moved) != subject_id(build_snapshot())

    def test_two_axes_moved_separately_do_not_land_on_each_other(self):
        ids = {axis: subject_id(apply(build_snapshot())) for axis, apply in AXIS_PERTURBATIONS.items()}
        assert len(set(ids.values())) == len(ids), ids


class TestMovingContextDoesNotMoveTheId:
    @pytest.mark.parametrize("field", sorted(CONTEXT_PERTURBATIONS))
    def test_the_id_holds(self, field):
        assert subject_id(CONTEXT_PERTURBATIONS[field](build_snapshot())) == subject_id(build_snapshot())


class TestMovingNothingMovesNothing:
    def test_two_builds_of_the_same_input_agree(self):
        assert subject_id(build_snapshot()) == subject_id(build_snapshot())

    def test_recomputing_one_snapshot_is_idempotent(self):
        snapshot = build_snapshot()
        assert snapshot_subject_id(snapshot) == snapshot_subject_id(snapshot)

    def test_the_public_id_is_the_hash_of_the_declared_axes(self):
        snapshot = build_snapshot()
        assert snapshot_subject_id(snapshot) == sha256_id(_subject_id_axes(snapshot))
