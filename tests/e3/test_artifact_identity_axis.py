"""The model axis is provenance-qualified: hf:X@sha and local:X@sha are different subjects."""

import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.identity import SUBJECT_DESCRIPTOR_FIELDS
from Gepetto.E3.llmac.subjects import (
    ARTIFACT_SCHEMES,
    SubjectValidationError,
    _subject_id_axes,
    canonical_artifact_identity,
    parse_artifact_identity,
    snapshot_subject_id,
    validate_snapshot,
)

from .snapshot_builders import build_snapshot, rederive

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "llmac" / "snapshots" / "prp"

# Discovered, never tabulated: a pinned id per snapshot proved a completed axis move and is
# retired. The composition is proven by perturbation and pinned once, both from generated input.
COMMITTED_SNAPSHOT_NAMES = sorted(path.name for path in SNAPSHOT_DIR.glob("*.json"))

MALFORMED = [
    ("hf:nvidia/Qwen3@", "revision must be non-empty"),
    ("hf:@abc123", "location must be non-empty"),
    ("nvidia/Qwen3@abc123", "exactly one ':'"),
    ("hf:nvidia/Qwen3", "exactly one '@'"),
    ("hf:nvidia:Qwen3@abc123", "exactly one ':'"),
    ("hf:nvidia/Qwen3@abc@123", "exactly one '@'"),
    ("ftp:nvidia/Qwen3@abc123", "scheme must be one of"),
    ("hf:nvidia/../Qwen3@abc123", "must not contain '..'"),
    ("hf:/nvidia/Qwen3@abc123", "empty path segment"),
    ("hf:nvidia/Qwen3@abc 123", "must not contain whitespace"),
    ("hf:nvidia/Qwen3@abc/123", "revision contains disallowed characters"),
    ("hf:nvidia/Qwen 3@abc123", "must not contain whitespace"),
]


def snapshot_file(name):
    return json.loads((SNAPSHOT_DIR / name).read_text(encoding="utf-8"))


def with_artifact_identity(value):
    snapshot = build_snapshot()
    snapshot["subject_descriptor"] = {
        **snapshot["subject_descriptor"],
        "artifact_identity": value,
    }
    return snapshot


class TestTheAxisContract:
    def test_the_count_stays_seven(self):
        assert len(SUBJECT_DESCRIPTOR_FIELDS) == 7

    def test_the_model_axis_is_the_qualified_identity_not_the_bare_revision(self):
        assert "artifact_identity" in SUBJECT_DESCRIPTOR_FIELDS
        assert "model_revision" not in SUBJECT_DESCRIPTOR_FIELDS

    def test_the_axes_computed_from_a_snapshot_match_the_declared_contract(self):
        assert set(_subject_id_axes(build_snapshot())) == set(SUBJECT_DESCRIPTOR_FIELDS)

    def test_the_bare_revision_stays_snapshot_context(self):
        # Dropping it from the axis set must not drop it from the descriptor: the log
        # reconciler still compares the runtime's reported revision against it.
        assert build_snapshot()["subject_descriptor"]["model_revision"]


class TestTheGrammar:
    def test_a_well_formed_identity_parses_into_its_three_parts(self):
        assert parse_artifact_identity("hf:nvidia/Qwen3-32B-NVFP4@abc123") == {
            "scheme": "hf",
            "location": "nvidia/Qwen3-32B-NVFP4",
            "revision": "abc123",
        }

    @pytest.mark.parametrize("scheme", ARTIFACT_SCHEMES)
    def test_every_enum_scheme_is_accepted(self, scheme):
        assert parse_artifact_identity(f"{scheme}:nvidia/Qwen3@abc123")["scheme"] == scheme

    def test_the_scheme_enum_is_closed(self):
        assert ARTIFACT_SCHEMES == ("hf", "local", "registry")

    def test_the_scheme_is_lowercased_into_the_canonical_form(self):
        assert canonical_artifact_identity("HF:nvidia/Qwen3@abc123") == "hf:nvidia/Qwen3@abc123"

    def test_only_the_scheme_is_lowercased(self):
        # A repo path and a revision are case-sensitive upstream; folding them would merge
        # two artifacts the hub keeps apart.
        assert canonical_artifact_identity("hf:nvidia/Qwen3-32B@ABC123") == "hf:nvidia/Qwen3-32B@ABC123"

    def test_the_canonical_form_is_a_fixed_point(self):
        once = canonical_artifact_identity("HF:nvidia/Qwen3@abc123")
        assert canonical_artifact_identity(once) == once

    def test_a_case_variant_scheme_hashes_to_the_same_subject(self):
        lower = with_artifact_identity("hf:nvidia/Qwen3-32B-NVFP4@abc123")
        upper = with_artifact_identity("HF:nvidia/Qwen3-32B-NVFP4@abc123")
        assert snapshot_subject_id(rederive(lower)) == snapshot_subject_id(rederive(upper))

    @pytest.mark.parametrize("value,message", MALFORMED, ids=[v for v, _ in MALFORMED])
    def test_a_malformed_identity_is_rejected(self, value, message):
        with pytest.raises(SubjectValidationError, match=message):
            parse_artifact_identity(value)

    @pytest.mark.parametrize("value", [None, 42, "", ["hf:x@y"]], ids=repr)
    def test_a_non_string_identity_is_rejected(self, value):
        with pytest.raises(SubjectValidationError, match="must be a non-empty string"):
            parse_artifact_identity(value)

    @pytest.mark.parametrize("value,message", MALFORMED, ids=[v for v, _ in MALFORMED])
    def test_validate_snapshot_rejects_a_malformed_identity_before_hashing(self, value, message):
        with pytest.raises(SubjectValidationError, match=message):
            validate_snapshot(with_artifact_identity(value))


class TestSchemeSensitivity:
    def descriptor_pair(self):
        return (
            with_artifact_identity("hf:nvidia/Qwen3-32B-NVFP4@abc123"),
            with_artifact_identity("local:nvidia/Qwen3-32B-NVFP4@abc123"),
        )

    def test_two_subjects_differing_only_in_scheme_are_different_subjects(self):
        hub, local = self.descriptor_pair()
        assert (
            hub["subject_descriptor"]["model_revision"]
            == local["subject_descriptor"]["model_revision"]
        )
        assert snapshot_subject_id(rederive(hub)) != snapshot_subject_id(rederive(local))

    def test_two_subjects_differing_only_in_repo_are_different_subjects(self):
        # The gap the bare revision left open: same commit string, different publisher.
        first = with_artifact_identity("hf:nvidia/Qwen3-32B-NVFP4@abc123")
        second = with_artifact_identity("hf:RedHatAI/Qwen3-32B-NVFP4@abc123")
        assert snapshot_subject_id(rederive(first)) != snapshot_subject_id(rederive(second))

    def test_the_bare_revision_alone_no_longer_moves_a_subject_id(self):
        moved = build_snapshot()
        moved["subject_descriptor"] = {
            **moved["subject_descriptor"],
            "model_revision": "deadbeef",
        }
        assert snapshot_subject_id(rederive(moved)) == snapshot_subject_id(build_snapshot())


class TestTheCommittedCorpusStillReads:
    """Corpus integrity, not a value pin. The composition itself is proven by perturbation in
    test_subject_id_axis_perturbation.py and pinned once in test_subject_id_stability_pin.py."""

    @pytest.mark.parametrize("name", COMMITTED_SNAPSHOT_NAMES)
    def test_the_committed_api_identity_reproduces_from_its_id(self, name):
        # validate_snapshot rederives the name, so a snapshot whose served_model_name no
        # longer reproduces from its axes cannot even be read.
        assert validate_snapshot(snapshot_file(name)) is not None
