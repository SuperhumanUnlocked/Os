import json
import os
from pathlib import Path

import pytest

from Gepetto.E3.llmac.evidence import (
    EVIDENCE_ROOT_ENV_KEY,
    HASH_INDEX_NAME,
    LAYOUT_DIRS,
    MANIFEST_NAME,
    RAW_DIR_NAME,
    SCAN_ABORTED,
    SCAN_COMPLETED,
    SCAN_CORRUPT,
    SCAN_WORKING,
    TEMP_SUFFIX,
    EvidenceImmutableError,
    EvidenceRootError,
    abort_bundle,
    bundle_path,
    create_working_bundle,
    ensure_layout,
    finalize_bundle,
    read_manifest,
    resolve_root,
    scan,
    update_manifest,
    write_hash_index,
    write_raw_artifact,
)
from Gepetto.E3.llmac.identity import IdValidationError, run_event_id

SUBJECT = "a" * 64
CAMPAIGN = "b" * 64


def manifest(state="PLANNED", event=None):
    return {
        "expanded_subject_id": SUBJECT,
        "run_event_id": event or run_event_id(),
        "run_state": state,
    }


def rooted(tmp_path):
    return ensure_layout(tmp_path / "evidence")


def new_bundle(root, state="PLANNED"):
    event = run_event_id()
    return create_working_bundle(root, SUBJECT, CAMPAIGN, event, manifest(state, event))


class TestRootResolution:
    def test_config_layer_wins_over_env(self, tmp_path):
        config = {"paths": {"llmac_evidence_root": str(tmp_path / "from_config")}}
        env = {EVIDENCE_ROOT_ENV_KEY: str(tmp_path / "from_env")}
        assert resolve_root(config, env) == tmp_path / "from_config"

    def test_env_is_used_when_config_has_no_value(self, tmp_path):
        env = {EVIDENCE_ROOT_ENV_KEY: str(tmp_path / "from_env")}
        assert resolve_root({"paths": {}}, env) == tmp_path / "from_env"

    @pytest.mark.parametrize("blank", ["", "   ", "\t"])
    def test_empty_config_value_is_treated_as_unset(self, tmp_path, blank):
        config = {"paths": {"llmac_evidence_root": blank}}
        env = {EVIDENCE_ROOT_ENV_KEY: str(tmp_path / "from_env")}
        assert resolve_root(config, env) == tmp_path / "from_env"

    @pytest.mark.parametrize("blank", ["", "   "])
    def test_empty_env_value_is_treated_as_unset(self, blank):
        with pytest.raises(EvidenceRootError, match=EVIDENCE_ROOT_ENV_KEY):
            resolve_root(None, {EVIDENCE_ROOT_ENV_KEY: blank})

    def test_missing_everywhere_raises_naming_the_key(self):
        with pytest.raises(EvidenceRootError) as excinfo:
            resolve_root(None, {})
        assert EVIDENCE_ROOT_ENV_KEY in str(excinfo.value)
        assert "no default" in str(excinfo.value)

    @pytest.mark.parametrize("relative", ["evidence", "./evidence", "var/data/evidence"])
    def test_relative_root_is_rejected(self, relative):
        with pytest.raises(EvidenceRootError, match="absolute"):
            resolve_root(None, {EVIDENCE_ROOT_ENV_KEY: relative})

    @pytest.mark.parametrize(
        "hostile",
        [
            str(Path.cwd().anchor) + "evidence" + os.sep + ".." + os.sep + "escaped",
            str(Path.cwd().anchor) + ".." + os.sep + ".." + os.sep + "escaped",
            str(Path.cwd().anchor) + "a" + os.sep + ".." + os.sep + ".." + os.sep + "b",
        ],
    )
    def test_resolved_root_never_retains_a_traversal_segment(self, hostile):
        """normpath collapses most of these; the guard covers whatever survives it."""
        root = resolve_root(None, {EVIDENCE_ROOT_ENV_KEY: hostile})
        assert ".." not in root.parts
        assert root.is_absolute()


class TestLayout:
    def test_layout_creates_every_directory(self, tmp_path):
        root = rooted(tmp_path)
        for name in LAYOUT_DIRS:
            assert (root / name).is_dir()

    def test_layout_creation_is_idempotent(self, tmp_path):
        root = rooted(tmp_path)
        (root / "working" / "sentinel.txt").write_text("keep")
        ensure_layout(root)
        ensure_layout(root)
        assert (root / "working" / "sentinel.txt").read_text() == "keep"


class TestPathSafety:
    @pytest.mark.parametrize(
        "hostile",
        ["..", "../../etc", "a" * 63, "A" * 64, "", "a" * 62 + "/x", "a" * 62 + "\\x"],
    )
    def test_hostile_subject_id_is_rejected_before_join(self, tmp_path, hostile):
        with pytest.raises(IdValidationError):
            bundle_path(tmp_path, "working", hostile, CAMPAIGN, run_event_id())

    @pytest.mark.parametrize("hostile", ["..", "../x", "", "b" * 63, "B" * 64])
    def test_hostile_campaign_id_is_rejected_before_join(self, tmp_path, hostile):
        with pytest.raises(IdValidationError):
            bundle_path(tmp_path, "working", SUBJECT, hostile, run_event_id())

    @pytest.mark.parametrize("hostile", ["..", "../../x", "not-a-uuid", ""])
    def test_hostile_run_event_id_is_rejected_before_join(self, tmp_path, hostile):
        with pytest.raises(IdValidationError):
            bundle_path(tmp_path, "working", SUBJECT, CAMPAIGN, hostile)

    def test_unknown_state_is_rejected(self, tmp_path):
        with pytest.raises(ValueError, match="unknown bundle state"):
            bundle_path(tmp_path, "elsewhere", SUBJECT, CAMPAIGN, run_event_id())

    def test_valid_components_produce_the_documented_layout(self, tmp_path):
        event = run_event_id()
        path = bundle_path(tmp_path, "working", SUBJECT, CAMPAIGN, event)
        assert path == tmp_path / "working" / SUBJECT / CAMPAIGN / event

    def test_raw_artifact_name_must_be_a_plain_filename(self, tmp_path):
        bundle = new_bundle(rooted(tmp_path))
        for hostile in ["../escape.txt", "sub/dir.txt", ".hidden", ""]:
            with pytest.raises(ValueError, match="plain filename"):
                write_raw_artifact(bundle, hostile, b"x")


class TestAtomicChain:
    def test_bundle_is_born_with_a_manifest(self, tmp_path):
        bundle = new_bundle(rooted(tmp_path))
        assert (bundle / MANIFEST_NAME).is_file()
        assert (bundle / RAW_DIR_NAME).is_dir()

    def test_hash_index_is_absent_until_step_three(self, tmp_path):
        bundle = new_bundle(rooted(tmp_path))
        assert not (bundle / HASH_INDEX_NAME).exists()
        write_raw_artifact(bundle, "init.log", b"hello")
        assert not (bundle / HASH_INDEX_NAME).exists()
        write_hash_index(bundle)
        assert (bundle / HASH_INDEX_NAME).is_file()

    def test_hash_index_records_sha256_per_file(self, tmp_path):
        import hashlib

        bundle = new_bundle(rooted(tmp_path))
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        index = json.loads((bundle / HASH_INDEX_NAME).read_text(encoding="utf-8"))
        assert index["algorithm"] == "sha256"
        assert index["files"]["raw/init.log"] == hashlib.sha256(b"hello").hexdigest()

    def test_no_temp_files_survive_a_completed_chain(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        update_manifest(bundle, manifest("COMPLETED"))
        final = finalize_bundle(root, bundle)
        assert not any(p.name.endswith(TEMP_SUFFIX) for p in final.rglob("*"))

    def test_staging_never_leaves_the_evidence_root(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        seen = []
        real_replace = os.replace

        def spy(src, dst, *args, **kwargs):
            seen.append(Path(src))
            return real_replace(src, dst, *args, **kwargs)

        os.replace = spy
        try:
            write_raw_artifact(bundle, "init.log", b"hello")
            write_hash_index(bundle)
            update_manifest(bundle, manifest("COMPLETED"))
        finally:
            os.replace = real_replace
        assert seen, "expected atomic replaces"
        for src in seen:
            assert root in src.parents, f"temp file staged outside evidence root: {src}"

    def test_finalize_moves_the_bundle_to_completed(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_hash_index(bundle)
        final = finalize_bundle(root, bundle)
        assert final.parts[-4] == "completed"
        assert not bundle.exists()
        assert (final / MANIFEST_NAME).is_file()

    def test_finalize_refuses_to_clobber_an_existing_destination(self, tmp_path):
        root = rooted(tmp_path)
        event = run_event_id()
        bundle = create_working_bundle(root, SUBJECT, CAMPAIGN, event, manifest(event=event))
        write_hash_index(bundle)
        finalize_bundle(root, bundle)
        again = create_working_bundle(root, SUBJECT, CAMPAIGN, event, manifest(event=event))
        write_hash_index(again)
        with pytest.raises(EvidenceImmutableError, match="already exists"):
            finalize_bundle(root, again)


class TestImmutability:
    def completed(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_hash_index(bundle)
        return root, finalize_bundle(root, bundle)

    def test_raw_write_to_a_completed_bundle_raises(self, tmp_path):
        _, final = self.completed(tmp_path)
        with pytest.raises(EvidenceImmutableError, match="never modified"):
            write_raw_artifact(final, "late.log", b"x")

    def test_manifest_update_on_a_completed_bundle_raises(self, tmp_path):
        _, final = self.completed(tmp_path)
        with pytest.raises(EvidenceImmutableError, match="never modified"):
            update_manifest(final, manifest("COMPLETED"))

    def test_hash_index_rewrite_on_a_completed_bundle_raises(self, tmp_path):
        _, final = self.completed(tmp_path)
        with pytest.raises(EvidenceImmutableError, match="never modified"):
            write_hash_index(final)

    def test_refinalizing_a_completed_bundle_raises(self, tmp_path):
        root, final = self.completed(tmp_path)
        with pytest.raises(EvidenceImmutableError, match="never modified"):
            finalize_bundle(root, final)

    def test_aborted_bundles_are_also_immutable(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        aborted = abort_bundle(root, bundle, manifest("ABORTED"))
        with pytest.raises(EvidenceImmutableError, match="never modified"):
            update_manifest(aborted, manifest("ABORTED"))


class TestAbort:
    def test_abort_lands_in_aborted_with_a_consistent_manifest(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root, state="AWAITING_EVIDENCE")
        aborted = abort_bundle(root, bundle, manifest("ABORTED"))
        assert aborted.parts[-4] == "aborted"
        assert not bundle.exists()
        assert read_manifest(aborted)["run_state"] == "ABORTED"

    def test_abort_preserves_bundle_addressing(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        aborted = abort_bundle(root, bundle, manifest("ABORTED"))
        assert aborted.parts[-3:] == bundle.parts[-3:]


class TestScan:
    def test_healthy_working_bundle(self, tmp_path):
        root = rooted(tmp_path)
        new_bundle(root)
        assert [f["classification"] for f in scan(root)] == [SCAN_WORKING]

    def test_healthy_completed_bundle(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        finalize_bundle(root, bundle)
        assert [f["classification"] for f in scan(root)] == [SCAN_COMPLETED]

    def test_healthy_aborted_bundle(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_hash_index(bundle)
        abort_bundle(root, bundle, manifest("ABORTED"))
        assert [f["classification"] for f in scan(root)] == [SCAN_ABORTED]

    def test_corrupt_manifest_missing(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        (bundle / MANIFEST_NAME).unlink()
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_indexed_file_missing(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        (bundle / RAW_DIR_NAME / "init.log").unlink()
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_indexed_file_mismatched(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        (bundle / RAW_DIR_NAME / "init.log").write_bytes(b"tampered")
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_index_missing_but_manifest_claims_finalized(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        update_manifest(bundle, manifest("COMPLETED"))
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_leftover_temp_artifact(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        (bundle / (MANIFEST_NAME + TEMP_SUFFIX)).write_text("half-written")
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_completed_bundle_failing_hash_verification(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        final = finalize_bundle(root, bundle)
        (final / RAW_DIR_NAME / "init.log").write_bytes(b"tampered-after-the-fact")
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_completed_bundle_missing_its_index(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_hash_index(bundle)
        final = finalize_bundle(root, bundle)
        (final / HASH_INDEX_NAME).unlink()
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_corrupt_unparseable_manifest(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        (bundle / MANIFEST_NAME).write_text("{not json")
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]

    def test_scan_is_read_only(self, tmp_path):
        root = rooted(tmp_path)
        bundle = new_bundle(root)
        write_raw_artifact(bundle, "init.log", b"hello")
        write_hash_index(bundle)
        before = {str(p): p.stat().st_mtime_ns for p in sorted(root.rglob("*"))}
        scan(root)
        after = {str(p): p.stat().st_mtime_ns for p in sorted(root.rglob("*"))}
        assert before == after

    def test_scan_reports_every_bundle_across_states(self, tmp_path):
        root = rooted(tmp_path)
        healthy = new_bundle(root)
        write_hash_index(healthy)
        finalize_bundle(root, healthy)
        aborted = new_bundle(root)
        write_hash_index(aborted)
        abort_bundle(root, aborted, manifest("ABORTED"))
        new_bundle(root)
        classifications = sorted(f["classification"] for f in scan(root))
        assert classifications == [SCAN_ABORTED, SCAN_COMPLETED, SCAN_WORKING]

    def test_scan_on_an_empty_root_returns_nothing(self, tmp_path):
        assert scan(rooted(tmp_path)) == []


class TestCrashPoints:
    """A crash after any step must leave a bundle the scan can classify."""

    def build_to(self, root, step):
        bundle = new_bundle(root)
        if step >= 2:
            write_raw_artifact(bundle, "init.log", b"hello")
        if step >= 3:
            write_hash_index(bundle)
        if step >= 4:
            update_manifest(bundle, {**manifest("RUNNING"), "run_state": "RUNNING"})
        if step >= 5:
            return finalize_bundle(root, bundle)
        return bundle

    @pytest.mark.parametrize(
        "step,expected",
        [
            (1, SCAN_WORKING),
            (2, SCAN_WORKING),
            (3, SCAN_WORKING),
            (4, SCAN_WORKING),
            (5, SCAN_COMPLETED),
        ],
    )
    def test_crash_after_each_step_is_classifiable(self, tmp_path, step, expected):
        root = rooted(tmp_path)
        self.build_to(root, step)
        assert [f["classification"] for f in scan(root)] == [expected]

    def test_crash_mid_replace_leaves_a_corrupt_marker(self, tmp_path):
        root = rooted(tmp_path)
        bundle = self.build_to(root, 3)
        (bundle / (HASH_INDEX_NAME + TEMP_SUFFIX)).write_bytes(b"half")
        assert [f["classification"] for f in scan(root)] == [SCAN_CORRUPT]
