"""The model axis is provenance-qualified: hf:X@sha and local:X@sha are different subjects."""

import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.identity import SUBJECT_DESCRIPTOR_FIELDS, sha256_id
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

# The subject_ids the committed catalog carried while the axis was the bare model_revision.
# This gate is reversed: every one of these MUST now be dead. A match means the repo
# qualification never reached the hash.
PRE_MOVE_SUBJECT_IDS = {
    "h1-qwen332b-trtllm-toolparser-qwen3.json": "480c9ee21ea394bcf96b8a9a64f7447b7c5a899cf54cdcd673d3f6ea7f0ab851",
    "p1-qwen3next80b-sglang.json": "b1c979ae51c1d2a286fcaa43924a9ce06c8f8c08e79da9ddd76f7ce49a1d2837",
    "p1a-qwen3next80b-vllm-marlin.json": "9912405253c2f9ce6b1ccc7b0e8eaac70d9d7fe8cf09c05f1628ae47fc61e174",
    "p1b-qwen3next80b-vllm-b12x.json": "23211533d4a3c1f1188058fc7844669f954ab5f3aa269afa0b66e5394ba5805e",
    "p2-qwen332b-trtllm.json": "c4785a869a103c07099685797307720efd00e671cecd33d2666053daf15df3d5",
    "p2-qwen3next80b-trtllm-FAILED.json": "685806def044837ebae7010a0ea92e859368c12ba83b88d4a06dbdb6f022cd68",
    "p3-gemma431b-vllm-stock.json": "da751b376af5d03d6be58771cde35f3f55c4c62def57d4455876306d62786f85",
    "p3b-gemma431b-vllm-ctxcap.json": "b798f4b410427f04d01c21f836398ebea7636298f89ff568ba81e8aca60af53e",
    "p3c-gemma-vendor.json": "6c6ff11c4f207d1248ec2a791617f98ef3c7d645cf1effe4794615a59866f751",
    "p5-gemma-vllm.json": "fe14ce20ef87c36e346df8f41a9685584773bdf7aa063985f507d4b9d5eb6482",
    "p5-mistral-vllm.json": "e69ac8c168081e5a84338784910178d0dc559b48c6bc1a92edea3bcd49f72893",
    "p5-nemotron-super-vllm.json": "f6d101a9e06d7324e17ca5f5e10fff766cd13d4de2220fc86d4ccdf5a59b89c5",
    "p5-nemotron-vendor.json": "1c367b9833f33faa005e15bd0fd224e33f116e88114cc6bf26320ab79c72c0c8",
    "p5-phi-vllm.json": "80bff0b839f09447285fdc89d7ea1469ded0c8671ca51cda89555a65fcd4a36e",
    "p5-qwen-vllm.json": "a2d79bb806b2cd4224739037e3869e4f38c17d6ac6db4b2bd43264580fa8b1fa",
    "p5-scout-vllm.json": "e09f1bda5c883d8be791fba6da873f7183c73da92289765dd8a1106cc8a01560",
}

POST_MOVE_SUBJECT_IDS = {
    "h1-qwen332b-trtllm-toolparser-qwen3.json": "19646397bf2164e0e520e127e81ae3f0307b4c7ba2406c1b52f68e74fc0a3e84",
    "p1-qwen3next80b-sglang.json": "662b722f56b96b5973947b7caa080b0f10cce85a2dcfcc7fc3c714a9aefb719f",
    "p1a-qwen3next80b-vllm-marlin.json": "5c3bc0b64b99fb349d02b977685a169619b640e74205e670c632285a57c87bf1",
    "p1b-qwen3next80b-vllm-b12x.json": "1accb068e090ffc19a3db525746b2c338d937607661791d4740d87f9257d8204",
    "p2-qwen332b-trtllm.json": "6f4f6c8ddd45181139b9799da7dff7cc311ef4acf8547ec732c53ca991aa5d35",
    "p2-qwen3next80b-trtllm-FAILED.json": "aa063cde5941f8e06a7adc4823e8f35220755852f89c485e986fada99cebe3e6",
    "p3-gemma431b-vllm-stock.json": "3c485fdb73d85b4459de0fbbb2efcd11c52686c0b32cc8e53dd6524d66f6c35c",
    "p3b-gemma431b-vllm-ctxcap.json": "d6df5600096419802d66aff4ad212fff9b2ddef0fe715bebbe1a4bf019f04360",
    "p3c-gemma-vendor.json": "a67045ed141bb03ae6d5254d15eb4336233050ce4a2ad93ac614f3cf4e5957c4",
    "p5-gemma-vllm.json": "32788a8fa4e9078eddddb23ca921e805fac242058b1d4530cce44f9e115f1890",
    "p5-mistral-vllm.json": "e0b9c9e2eed013c232518b6da70ca56ba8f3052aba01742a932e54ad76773464",
    "p5-nemotron-super-vllm.json": "209df06b0faf47a38cca67bf0db63ace81272360c7550342001365d2b8d416d6",
    "p5-nemotron-vendor.json": "891489aef247174d76ba375ac787b0b039c46bda21b63e89c42e89eb08ac77b3",
    "p5-phi-vllm.json": "d2fbdf200057903700043a0c53f1f7f096efbd40e652c0c98663afb54458cbc6",
    "p5-qwen-vllm.json": "6833c5cb336f08541e9f02a439b5b53f911387e27df85a5585c2d7bcefa1b633",
    "p5-scout-vllm.json": "d5e1dd197980907a8161b067d77796e97ba7c4814c31ac4d2e10e91ed7ec393a",
}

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


class TestReversedReproductionGate:
    """BLOCKING. The forward gate in test_api_identity.py proves the new ids hold; this one
    proves they are new — a snapshot still reproducing its pre-move id means the axis swap
    never reached the hash."""

    def test_every_committed_snapshot_is_covered_on_both_sides(self):
        names = {path.name for path in SNAPSHOT_DIR.glob("*.json")}
        assert names == set(PRE_MOVE_SUBJECT_IDS) == set(POST_MOVE_SUBJECT_IDS)

    @pytest.mark.parametrize("name", sorted(PRE_MOVE_SUBJECT_IDS))
    def test_the_subject_id_moved(self, name):
        assert snapshot_subject_id(snapshot_file(name)) != PRE_MOVE_SUBJECT_IDS[name]

    @pytest.mark.parametrize("name", sorted(POST_MOVE_SUBJECT_IDS))
    def test_the_moved_subject_id_is_the_pinned_one(self, name):
        assert snapshot_subject_id(snapshot_file(name)) == POST_MOVE_SUBJECT_IDS[name]

    @pytest.mark.parametrize("name", sorted(POST_MOVE_SUBJECT_IDS))
    def test_recomputing_is_idempotent(self, name):
        snapshot = snapshot_file(name)
        assert snapshot_subject_id(snapshot) == snapshot_subject_id(snapshot)

    @pytest.mark.parametrize("name", sorted(POST_MOVE_SUBJECT_IDS))
    def test_the_pinned_id_is_the_hash_of_the_declared_axes(self, name):
        snapshot = snapshot_file(name)
        assert sha256_id(_subject_id_axes(snapshot)) == POST_MOVE_SUBJECT_IDS[name]

    def test_the_sixteen_stay_pairwise_distinct(self):
        computed = {name: snapshot_subject_id(snapshot_file(name)) for name in POST_MOVE_SUBJECT_IDS}
        assert len(set(computed.values())) == len(computed), computed

    def test_no_new_id_lands_on_any_old_id(self):
        assert not set(POST_MOVE_SUBJECT_IDS.values()) & set(PRE_MOVE_SUBJECT_IDS.values())

    @pytest.mark.parametrize("name", sorted(POST_MOVE_SUBJECT_IDS))
    def test_the_committed_api_identity_reproduces_from_the_moved_id(self, name):
        # validate_snapshot rederives the name, so a snapshot left on its pre-move
        # served_model_name cannot even be read.
        assert validate_snapshot(snapshot_file(name)) is not None
