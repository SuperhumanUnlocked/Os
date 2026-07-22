"""AP-12a — derive_served_model_name@v1, the schema-v2 field, and the reproduction gate."""

import json
from pathlib import Path

import pytest

from Gepetto.E3.gate.identity import (
    READABLE_SLUG_MAX,
    SERVED_MODEL_NAME_MAX,
    SERVED_MODEL_NAME_RULE,
    SERVED_MODEL_NAME_SOURCE_FIELDS,
    SUBJECT_DESCRIPTOR_FIELDS,
    SUBJECT_ID_PREFIX_WIDTH,
    IdValidationError,
    derive_served_model_name,
    normalize_slug,
    sha256_id,
)
from Gepetto.E3.gate.subjects import (
    API_IDENTITY_FIELD,
    LAUNCH_DESCRIPTOR_FIELDS,
    SNAPSHOT_FIELDS,
    SNAPSHOT_SCHEMA_VERSION,
    SNAPSHOT_SCHEMA_VERSIONS,
    SubjectValidationError,
    derived_api_identity,
    load_snapshot_for_execution,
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
DERIVED = "gate-qwen3-next-80b-a3b-instruct-nvfp4-vllm-9912405253c2"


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

    def test_normalize_no_longer_caps_on_its_own(self):
        # The cap is a name-assembly concern; normalize is pure shape.
        assert normalize_slug("a" * 200) == "a" * 200


class TestQuantAndFamilySurviveTheCap:
    """§4 puts quant and runtime_family in the name for operator legibility; only the repo,
    which the hash suffix already disambiguates, may be spent on the budget."""

    NEMOTRON = {
        "model_repo": "nvidia/NVIDIA-Nemotron-3-Super-120B-A12B-NVFP4",
        "quantization_build": "MIXED_PRECISION",
        "runtime_family": "vllm",
    }
    MISTRAL = {
        "model_repo": "RedHatAI/Mistral-Small-3.2-24B-Instruct-2506-NVFP4",
        "quantization_build": "NVFP4",
        "runtime_family": "vllm",
    }

    @pytest.mark.parametrize("descriptor", [NEMOTRON, MISTRAL, DESCRIPTOR])
    def test_the_name_always_ends_in_quant_then_family_then_suffix(self, descriptor):
        name = derive_served_model_name(descriptor, SUBJECT_ID)
        quant = normalize_slug(descriptor["quantization_build"])
        family = normalize_slug(descriptor["runtime_family"])
        assert name.endswith(f"-{quant}-{family}-{SUBJECT_ID[:SUBJECT_ID_PREFIX_WIDTH]}")

    def test_the_repo_absorbs_the_budget_the_other_components_never_do(self):
        assert derive_served_model_name(self.NEMOTRON, SUBJECT_ID) == (
            "gate-nvidia-nemotron-3-super-mixed-precision-vllm-9912405253c2"
        )

    def test_a_truncated_repo_is_cut_at_a_word_boundary(self):
        name = derive_served_model_name(self.NEMOTRON, SUBJECT_ID)
        assert "-3-super-" in name and "120" not in name

    def test_the_cut_falls_back_to_a_hard_cut_when_no_boundary_is_reachable(self):
        single_token = {**DESCRIPTOR, "model_repo": "z" * 60}
        assert derive_served_model_name(single_token, SUBJECT_ID).startswith(f"gate-{'z' * 37}-")

    def test_an_exactly_repeated_quant_is_said_once(self):
        assert "nvfp4-nvfp4" not in derive_served_model_name(self.MISTRAL, SUBJECT_ID)
        assert derive_served_model_name(self.MISTRAL, SUBJECT_ID) == (
            "gate-mistral-small-3-2-24b-instruct-2506-nvfp4-vllm-9912405253c2"
        )

    def test_a_differing_repo_tail_and_quant_are_two_assertions_and_both_stay(self):
        # nemotron's repo says NVFP4 while the build is MIXED_PRECISION — not the same claim.
        short = {**self.NEMOTRON, "model_repo": "nvidia/Nemotron-NVFP4"}
        assert derive_served_model_name(short, SUBJECT_ID) == (
            "gate-nemotron-nvfp4-mixed-precision-vllm-9912405253c2"
        )

    def test_dedup_is_exact_equality_not_a_substring_search(self):
        # "nvfp4a" merely contains the quant; it is a different token and must survive.
        near = {**DESCRIPTOR, "model_repo": "nvidia/Model-NVFP4A"}
        assert derive_served_model_name(near, SUBJECT_ID).startswith("gate-model-nvfp4a-nvfp4-vllm-")

    def test_a_repo_that_is_only_the_quant_is_not_dedup_ed_into_nothing(self):
        only = {**DESCRIPTOR, "model_repo": "nvidia/NVFP4"}
        assert derive_served_model_name(only, SUBJECT_ID) == "gate-nvfp4-nvfp4-vllm-9912405253c2"


class TestTheNameContractIsEnforced:
    def test_every_derived_name_matches_the_contract_regex(self):
        import re

        pattern = re.compile(r"\Agate-[a-z0-9][a-z0-9-]*-[a-f0-9]{12}\Z")
        assert pattern.fullmatch(derive_served_model_name(DESCRIPTOR, SUBJECT_ID))

    def test_a_slug_that_normalizes_to_nothing_is_refused_not_emitted(self):
        empty = {"model_repo": "///", "quantization_build": "!!!", "runtime_family": "***"}
        with pytest.raises(IdValidationError, match="violates the name contract"):
            derive_served_model_name(empty, SUBJECT_ID)

    def test_an_unbounded_repo_is_capped_at_the_readable_budget(self):
        longest = derive_served_model_name({**DESCRIPTOR, "model_repo": "z" * 300}, SUBJECT_ID)
        assert longest == f"gate-{'z' * 37}-nvfp4-vllm-{SUBJECT_ID[:SUBJECT_ID_PREFIX_WIDTH]}"
        assert len(longest) - len("gate--") - SUBJECT_ID_PREFIX_WIDTH == READABLE_SLUG_MAX
        assert len(longest) <= SERVED_MODEL_NAME_MAX

    def test_an_absurd_quant_string_trips_the_overall_cap_rather_than_silently_truncating(self):
        # Only the repo absorbs the budget, so quant/family can now reach the 80-char guard.
        with pytest.raises(IdValidationError, match="over the 80 cap"):
            derive_served_model_name({**DESCRIPTOR, "quantization_build": "q" * 70}, SUBJECT_ID)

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

    def test_the_subject_id_is_the_seven_axes_and_nothing_else(self):
        # Computed independently of the snapshot reader, so no validation rule can hide a leak.
        snapshot = build_snapshot()
        descriptor = snapshot["subject_descriptor"]
        assert snapshot_subject_id(snapshot) == sha256_id(
            {
                "model_revision": descriptor["model_revision"],
                "artifact_quant": descriptor["quantization_build"],
                "runtime_image_digest": descriptor["runtime_image_digest"],
                "execution_mode": descriptor["execution_mode"],
                "parser_backend": {
                    "parser": descriptor["expected_parser"],
                    "backend": descriptor["expected_backend"],
                },
                "startup_profile_hash": snapshot["startup_profile_hash"],
                "device_id": snapshot["device_id"],
            }
        )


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

    @pytest.mark.parametrize(
        "mutate",
        [
            lambda s: s["subject_descriptor"].update({"quantization_build": "FP8"}),
            lambda s: s["subject_descriptor"].update({"model_repo": "nvidia/Other-Model"}),
            lambda s: s["subject_descriptor"].update({"runtime_family": "sglang"}),
            lambda s: s["subject_descriptor"].update({"expected_backend": "EMULATION"}),
            lambda s: s.update({"device_id": "spark-other"}),
            lambda s: s.update({"startup_profile_hash": "0" * 64}),
        ],
    )
    def test_a_moved_axis_without_a_rederive_is_always_rejected(self, mutate):
        # The guard cannot rot into decoration: every source of the name is watched, and the
        # test helper's rederive() is the only sanctioned way to move one.
        candidate = build_snapshot()
        mutate(candidate)
        with pytest.raises(SubjectValidationError, match="does not reproduce"):
            validate_snapshot(candidate)
        assert validate_snapshot(rederive(candidate)) is not None


class TestSchemaVersionGuard:
    def test_the_current_version_is_two(self):
        assert SNAPSHOT_SCHEMA_VERSION == 2

    def test_api_identity_is_required_at_v2(self):
        assert API_IDENTITY_FIELD in SNAPSHOT_FIELDS
        broken = {k: v for k, v in build_snapshot().items() if k != API_IDENTITY_FIELD}
        with pytest.raises(SubjectValidationError, match=API_IDENTITY_FIELD):
            validate_snapshot(broken)

    @pytest.mark.parametrize("version", [0, 3, 99, "2", None, True, False, 2.0])
    def test_an_unsupported_version_is_refused_rather_than_read_as_the_current_one(self, version):
        with pytest.raises(SubjectValidationError, match="unsupported snapshot_schema_version"):
            validate_snapshot(build_snapshot(snapshot_schema_version=version))

    @pytest.mark.parametrize("field", ["readiness_budget", "context_cap"])
    @pytest.mark.parametrize("bad", [True, False])
    def test_a_bool_never_satisfies_an_int_contract(self, field, bad):
        with pytest.raises(SubjectValidationError, match=field):
            validate_snapshot(build_snapshot(**{field: bad}))

    def test_the_v1_window_is_closed(self):
        # AP-12b migrated every file, so an unmigrated document is now unreadable, not merely
        # unrunnable. Widening this tuple again is what the next migration window would do.
        assert SNAPSHOT_SCHEMA_VERSIONS == (SNAPSHOT_SCHEMA_VERSION,)


class TestTheLegacyDoorIsGone:
    """v1 was readable-but-not-runnable for exactly one AP; now it is neither."""

    def legacy(self):
        snapshot = {k: v for k, v in build_snapshot().items() if k != API_IDENTITY_FIELD}
        snapshot["snapshot_schema_version"] = 1
        return snapshot

    @pytest.mark.parametrize("door", [validate_snapshot, load_snapshot_for_execution])
    def test_both_doors_refuse_a_v1_snapshot(self, door):
        with pytest.raises(SubjectValidationError, match="unsupported snapshot_schema_version"):
            door(self.legacy())

    def test_there_is_no_migration_door_left_to_call(self):
        import Gepetto.E3.gate.subjects as subjects

        assert not hasattr(subjects, "load_snapshot_for_migration")
        assert not hasattr(subjects, "LEGACY_SNAPSHOT_SCHEMA_VERSIONS")

    def test_execution_accepts_the_current_schema(self):
        assert load_snapshot_for_execution(build_snapshot()) is not None

    def test_the_execution_door_still_enforces_the_full_contract(self):
        with pytest.raises(SubjectValidationError, match="never qualification_eligible"):
            load_snapshot_for_execution(build_snapshot(qualification_eligible=True))

    def test_the_driver_refuses_a_legacy_snapshot_and_prepares_a_current_one(self, tmp_path):
        from Gepetto.E3.gate.adapters.local_device_state import LocalDeviceState
        from Gepetto.E3.gate.adapters.manual_prp_lifecycle import ManualPrpLifecycle
        from Gepetto.E3.gate.adapters.manual_runtime_evidence import ManualRuntimeEvidence
        from Gepetto.E3.gate.driver import GateDriver
        from Gepetto.E3.gate.evidence import ensure_layout

        root = ensure_layout(tmp_path / "evidence")
        lifecycle = ManualPrpLifecycle(root, ManualRuntimeEvidence("vllm", "op", LocalDeviceState()))
        driver = GateDriver(root=root, lifecycle=lifecycle, clock=lambda: "2026-07-20T09:00:00Z")
        # v1 now dies at the outer shape gate, before the execution-only check is reached.
        with pytest.raises(SubjectValidationError, match="unsupported snapshot_schema_version"):
            driver.prepare(self.legacy())
        assert driver.prepare(build_snapshot()).run_event_id

    def test_every_committed_snapshot_is_runnable_again(self):
        # The window's purpose, discharged: AP-12b materialized the names, so the machine runs.
        for path in SNAPSHOT_DIR.glob("*.json"):
            committed = json.loads(path.read_text(encoding="utf-8"))
            assert load_snapshot_for_execution(committed) is not None


# §8.3 — the subject_ids as they stood BEFORE AP-12b wrote a single byte. Pinned pre-migration,
# so the committed files still matching them is the proof that api_identity moved no hash.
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

    def test_no_two_committed_subjects_share_a_full_subject_id(self):
        # Stronger than the prefix check: two snapshots identical on all seven axes would
        # collide outright, and model_repo — not an axis — could not tell them apart.
        assert len(set(COMMITTED_SUBJECT_IDS.values())) == len(COMMITTED_SUBJECT_IDS)

    def test_no_two_committed_subjects_are_distinguished_only_by_model_repo(self):
        """ACUTE if this fails: model_revision is repo-unqualified, so two different models
        sharing a revision string and every other axis would be one subject to the gate."""
        by_id = {}
        for name in sorted(COMMITTED_SUBJECT_IDS):
            snapshot = self.snapshot(name)
            by_id.setdefault(snapshot_subject_id(snapshot), []).append(
                (name, snapshot["subject_descriptor"]["model_repo"])
            )
        collisions = {
            key: entries
            for key, entries in by_id.items()
            if len({repo for _, repo in entries}) > 1
        }
        assert not collisions, f"repo-only distinction is live, not theoretical: {collisions}"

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
