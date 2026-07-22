"""AP-12a — derive_served_model_name@v1, the schema-v2 field, and the reproduction gate."""

import json
from pathlib import Path

import pytest

from Gepetto.E3.gate.identity import (
    SERVED_MODEL_NAME_MAX,
    SERVED_MODEL_NAME_RULE,
    SERVED_MODEL_NAME_SLUG_MAX,
    SERVED_MODEL_NAME_SOURCE_FIELDS,
    SUBJECT_DESCRIPTOR_FIELDS,
    SUBJECT_ID_PREFIX_WIDTH,
    IdValidationError,
    derive_served_model_name,
    normalize_slug,
)
from Gepetto.E3.gate.subjects import (
    API_IDENTITY_FIELD,
    LAUNCH_DESCRIPTOR_FIELDS,
    LEGACY_SNAPSHOT_SCHEMA_VERSIONS,
    SNAPSHOT_FIELDS,
    SNAPSHOT_FIELDS_V1,
    SNAPSHOT_SCHEMA_VERSION,
    SubjectValidationError,
    derived_api_identity,
    snapshot_subject_id,
    validate_snapshot,
)

from .snapshot_builders import build_snapshot, rederive

SNAPSHOT_DIR = Path(__file__).resolve().parents[2] / "Gepetto" / "E3" / "gate" / "snapshots" / "prp"

DESCRIPTOR = {
    "model_repo": "nvidia/Qwen3-Next-80B-A3B-Instruct-NVFP4",
    "quantization_build": "NVFP4",
    "runtime_family": "vllm",
}
SUBJECT_ID = "9912405253c2f9ce6b1ccc7b0e8eaac70d9d7fe8cf09c05f1628ae47fc61e174"
DERIVED = "gate-qwen3-next-80b-a3b-instruct-nvfp4-nvfp4-vllm-9912405253c2"


class TestDerivationIsDeterministic:
    def test_a_fixed_descriptor_and_subject_id_give_a_byte_stable_name(self):
        assert derive_served_model_name(DESCRIPTOR, SUBJECT_ID) == DERIVED
        assert derive_served_model_name(dict(reversed(list(DESCRIPTOR.items()))), SUBJECT_ID) == DERIVED

    def test_only_the_repo_basename_enters_the_slug(self):
        bare = {**DESCRIPTOR, "model_repo": "Qwen3-Next-80B-A3B-Instruct-NVFP4"}
        assert derive_served_model_name(bare, SUBJECT_ID) == DERIVED

    def test_the_suffix_is_the_first_twelve_hex_of_the_subject_id(self):
        assert derive_served_model_name(DESCRIPTOR, SUBJECT_ID).endswith(
            SUBJECT_ID[:SUBJECT_ID_PREFIX_WIDTH]
        )

    def test_the_rule_tag_is_pinned(self):
        assert SERVED_MODEL_NAME_RULE == "gate-served-model-name@v1"

    def test_an_unknown_rule_is_refused_rather_than_silently_treated_as_v1(self):
        with pytest.raises(IdValidationError, match="unknown served_model_name rule"):
            derive_served_model_name(DESCRIPTOR, SUBJECT_ID, rule="gate-served-model-name@v2")

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("NVIDIA/Qwen3_32B.NVFP4", "nvidia-qwen3-32b-nvfp4"),
            ("--leading--and--trailing--", "leading-and-trailing"),
            ("a   b___c", "a-b-c"),
            ("Mixed_Precision", "mixed-precision"),
        ],
    )
    def test_normalize_lowercases_and_collapses_every_separator_run(self, raw, expected):
        assert normalize_slug(raw) == expected

    @pytest.mark.parametrize("raw", ["NVIDIA/Qwen3_32B.NVFP4", "x" * 200, "--a--", "9" * 47 + "-b"])
    def test_normalize_is_a_fixed_point(self, raw):
        once = normalize_slug(raw)
        assert normalize_slug(once) == once

    def test_the_slug_cap_never_leaves_a_dangling_separator(self):
        # Truncation lands mid-separator here; a trailing dash would put "--" in the name.
        long_repo = {**DESCRIPTOR, "model_repo": "a" * 41}
        assert normalize_slug("a" * 41 + "-NVFP4-vllm") == "a" * 41 + "-nvfp4"
        assert "--" not in derive_served_model_name(long_repo, SUBJECT_ID)


class TestTheNameContractIsEnforced:
    def test_every_derived_name_matches_the_contract_regex(self):
        import re

        pattern = re.compile(r"\Agate-[a-z0-9][a-z0-9-]*-[a-f0-9]{12}\Z")
        assert pattern.fullmatch(derive_served_model_name(DESCRIPTOR, SUBJECT_ID))

    def test_a_slug_that_normalizes_to_nothing_is_refused_not_emitted(self):
        empty = {"model_repo": "///", "quantization_build": "!!!", "runtime_family": "***"}
        with pytest.raises(IdValidationError, match="violates the name contract"):
            derive_served_model_name(empty, SUBJECT_ID)

    def test_the_slug_is_capped_so_the_name_can_never_reach_the_overall_cap(self):
        longest = derive_served_model_name({**DESCRIPTOR, "model_repo": "z" * 300}, SUBJECT_ID)
        assert len(longest) == len("gate-") + SERVED_MODEL_NAME_SLUG_MAX + 1 + SUBJECT_ID_PREFIX_WIDTH
        assert len(longest) <= SERVED_MODEL_NAME_MAX

    @pytest.mark.parametrize("bad", ["", "not-hex", "A" * 64, SUBJECT_ID[:63], None])
    def test_a_subject_id_that_is_not_a_full_hex_id_is_refused(self, bad):
        with pytest.raises(IdValidationError):
            derive_served_model_name(DESCRIPTOR, bad)

    @pytest.mark.parametrize("missing", SERVED_MODEL_NAME_SOURCE_FIELDS)
    def test_a_missing_source_field_is_named_rather_than_defaulted(self, missing):
        partial = {k: v for k, v in DESCRIPTOR.items() if k != missing}
        with pytest.raises(IdValidationError, match=missing):
            derive_served_model_name(partial, SUBJECT_ID)


class TestCatalogCollisionsAreRefused:
    """12 hex is a legibility choice; a real clash must stop, not alias two subjects."""

    A = "ab" * 6 + "0" * 52
    B = "ab" * 6 + "1" * 52

    def test_a_shared_prefix_in_the_catalog_raises(self):
        with pytest.raises(IdValidationError, match="collides with"):
            derive_served_model_name(DESCRIPTOR, self.A, catalog=[self.B])

    def test_the_collision_message_is_deterministic_across_catalog_order(self):
        third = "ab" * 6 + "2" * 52
        messages = []
        for catalog in ([self.B, third], [third, self.B]):
            with pytest.raises(IdValidationError) as exc:
                derive_served_model_name(DESCRIPTOR, self.A, catalog=catalog)
            messages.append(str(exc.value))
        assert messages[0] == messages[1]

    def test_the_subjects_own_id_in_the_catalog_is_not_a_collision(self):
        assert derive_served_model_name(DESCRIPTOR, SUBJECT_ID, catalog=[SUBJECT_ID]) == DERIVED

    def test_a_catalog_without_a_shared_prefix_passes(self):
        name = derive_served_model_name(DESCRIPTOR, self.A, catalog=["cd" * 6 + "0" * 52])
        assert name.endswith(self.A[:SUBJECT_ID_PREFIX_WIDTH])


class TestApiIdentityStaysOutsideEveryHash:
    def test_it_is_not_a_launch_descriptor_field(self):
        assert API_IDENTITY_FIELD not in LAUNCH_DESCRIPTOR_FIELDS

    def test_it_is_not_a_subject_id_axis(self):
        assert API_IDENTITY_FIELD not in SUBJECT_DESCRIPTOR_FIELDS

    def test_a_snapshot_with_and_without_the_field_share_one_subject_id(self):
        with_field = build_snapshot()
        without = {k: v for k, v in with_field.items() if k != API_IDENTITY_FIELD}
        without["snapshot_schema_version"] = LEGACY_SNAPSHOT_SCHEMA_VERSIONS[0]
        assert snapshot_subject_id(without) == snapshot_subject_id(with_field)


class TestTheDerivedFieldValidator:
    def test_a_correct_block_validates(self):
        assert validate_snapshot(build_snapshot()) is not None

    def test_a_hand_edited_name_is_rejected(self):
        broken = build_snapshot()
        broken[API_IDENTITY_FIELD] = {**broken[API_IDENTITY_FIELD], "served_model_name": "gate-anything-0123456789ab"}
        with pytest.raises(SubjectValidationError, match="does not reproduce"):
            validate_snapshot(broken)

    def test_a_name_left_behind_by_a_moved_identity_axis_is_rejected(self):
        stale = build_snapshot()
        stale["device_id"] = "spark-other"
        with pytest.raises(SubjectValidationError, match="does not reproduce"):
            validate_snapshot(stale)

    def test_a_foreign_rule_tag_is_rejected(self):
        broken = build_snapshot()
        broken[API_IDENTITY_FIELD] = {**broken[API_IDENTITY_FIELD], "rule": "gate-served-model-name@v0"}
        with pytest.raises(SubjectValidationError, match="rule must be"):
            validate_snapshot(broken)

    @pytest.mark.parametrize("field", ["rule", "served_model_name"])
    def test_a_half_populated_block_is_rejected(self, field):
        broken = build_snapshot()
        broken[API_IDENTITY_FIELD] = {k: v for k, v in broken[API_IDENTITY_FIELD].items() if k != field}
        with pytest.raises(SubjectValidationError, match=f"missing required field.*{field}"):
            validate_snapshot(broken)

    def test_a_malformed_descriptor_surfaces_as_a_snapshot_error_not_an_id_error(self):
        broken = rederive(build_snapshot())
        del broken["subject_descriptor"]["model_repo"]
        with pytest.raises(SubjectValidationError, match="missing required field"):
            validate_snapshot(broken)


class TestSchemaVersionGuard:
    def test_the_current_version_is_two(self):
        assert SNAPSHOT_SCHEMA_VERSION == 2

    def test_api_identity_is_required_at_v2(self):
        assert API_IDENTITY_FIELD in SNAPSHOT_FIELDS
        assert API_IDENTITY_FIELD not in SNAPSHOT_FIELDS_V1
        broken = {k: v for k, v in build_snapshot().items() if k != API_IDENTITY_FIELD}
        with pytest.raises(SubjectValidationError, match=API_IDENTITY_FIELD):
            validate_snapshot(broken)

    @pytest.mark.parametrize("version", [0, 3, 99, "2", None, True])
    def test_an_unsupported_version_is_refused_rather_than_read_as_the_current_one(self, version):
        with pytest.raises(SubjectValidationError, match="unsupported snapshot_schema_version"):
            validate_snapshot(build_snapshot(snapshot_schema_version=version))

    def test_the_v1_window_is_open_only_until_ap_12b_migrates_the_files(self):
        # Pinned so closing the window is a deliberate edit, not a silent drift.
        assert LEGACY_SNAPSHOT_SCHEMA_VERSIONS == (1,)
        legacy = {k: v for k, v in build_snapshot().items() if k != API_IDENTITY_FIELD}
        legacy["snapshot_schema_version"] = 1
        assert validate_snapshot(legacy) is not None


# §8.3 — every committed subject_id as it stands before AP-12b touches a single file.
COMMITTED_SUBJECT_IDS = {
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


class TestReproductionGate:
    """BLOCKING (contract §8.3). If any subject_id here moves, the API projection leaked into
    an identity hash and AP-12b must not migrate anything. The contract names H1 + P-3 + PRP-1;
    the whole catalog is pinned because that is strictly stronger and PRP-1 is ambiguous
    (the committed launch references are P-1A, P-1B and B3 — there is no plain P-1)."""

    def snapshot(self, name):
        return json.loads((SNAPSHOT_DIR / name).read_text(encoding="utf-8"))

    def test_every_committed_snapshot_is_covered(self):
        assert {path.name for path in SNAPSHOT_DIR.glob("*.json")} == set(COMMITTED_SUBJECT_IDS)

    @pytest.mark.parametrize("name", sorted(COMMITTED_SUBJECT_IDS))
    def test_the_committed_subject_id_reproduces(self, name):
        assert snapshot_subject_id(self.snapshot(name)) == COMMITTED_SUBJECT_IDS[name]

    @pytest.mark.parametrize("name", sorted(COMMITTED_SUBJECT_IDS))
    def test_adding_api_identity_moves_no_subject_id(self, name):
        committed = self.snapshot(name)
        migrated = {**committed, API_IDENTITY_FIELD: derived_api_identity(committed)}
        migrated["snapshot_schema_version"] = SNAPSHOT_SCHEMA_VERSION
        assert snapshot_subject_id(migrated) == COMMITTED_SUBJECT_IDS[name]

    @pytest.mark.parametrize("name", sorted(COMMITTED_SUBJECT_IDS))
    def test_adding_api_identity_moves_no_startup_profile_hash(self, name):
        committed = self.snapshot(name)
        migrated = {**committed, API_IDENTITY_FIELD: derived_api_identity(committed)}
        assert migrated["startup_profile_hash"] == committed["startup_profile_hash"]

    def test_no_two_committed_subjects_share_a_twelve_hex_prefix(self):
        prefixes = [value[:SUBJECT_ID_PREFIX_WIDTH] for value in COMMITTED_SUBJECT_IDS.values()]
        assert len(set(prefixes)) == len(prefixes)

    @pytest.mark.parametrize("name", sorted(COMMITTED_SUBJECT_IDS))
    def test_every_subject_derives_a_name_against_the_live_catalog(self, name):
        committed = self.snapshot(name)
        derived = derive_served_model_name(
            committed["subject_descriptor"],
            COMMITTED_SUBJECT_IDS[name],
            catalog=COMMITTED_SUBJECT_IDS.values(),
        )
        assert derived == derived_api_identity(committed)["served_model_name"]
