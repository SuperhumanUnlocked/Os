"""AP-14 — the supersede half of Contract §8: reclassify a run without touching its evidence."""

import json

import pytest

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac.evidence import (
    RECLASSIFICATION_DIR,
    EvidenceImmutableError,
    ReclassificationError,
    effective_verdict,
    ensure_layout,
    read_reclassification,
    reclassification_path,
    write_reclassification,
)
from Gepetto.E3.llmac.identity import run_event_id

TARGET = "019f8a17-9ca3-70ec-b93b-f999f0e25019"
CLEAN = "019f8b04-0ada-77a2-8cf9-dbaed9a8bcc9"
SUBJECT = "1c" * 32
CAMPAIGN = "0e" * 32


def record(**overrides):
    base = {
        "target_run_event_id": TARGET,
        "superseding": {
            "run_validity": "INVALID",
            "invalid_reason": "PROFILE_MISMATCH",
            "fc": "NOT_EVALUATED",
        },
        "reason": "served-model-name mismatch -> HTTP 404, request rejected before FC execution",
        "superseded_by_run_event_id": CLEAN,
        "recorded_at": "2026-07-22T20:00:00+00:00",
        "recorded_by": "operator",
    }
    base.update(overrides)
    return base


def completed_bundle(root, run=TARGET, fc="FAIL"):
    """A finalized bundle with a recorded verdict, built where the store would put it."""
    bundle = store.bundle_path(root, store.STATE_COMPLETED, SUBJECT, CAMPAIGN, run)
    (bundle / store.RAW_DIR_NAME).mkdir(parents=True)
    (bundle / store.RAW_DIR_NAME / "runtime-init.log").write_text("log", encoding="utf-8")
    manifest = {
        "run_event_id": run,
        "run_state": "COMPLETED",
        "run_validity": "VALID",
        "invalid_reasons": [],
        "measured_metrics": {"fc_verdict": fc},
    }
    (bundle / store.MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return bundle


@pytest.fixture
def root(tmp_path):
    return ensure_layout(tmp_path / "evidence")


class TestTheStoreLivesOutsideTheImmutableTrees:
    def test_the_layout_creates_a_sibling_directory(self, root):
        assert (root / RECLASSIFICATION_DIR).is_dir()

    @pytest.mark.parametrize("state", ["working", "completed", "aborted"])
    def test_it_is_not_nested_under_any_bundle_tree(self, root, state):
        assert state not in reclassification_path(root, TARGET).parts

    def test_writing_one_never_trips_the_immutability_guard(self, root):
        completed_bundle(root)
        assert write_reclassification(root, record()).is_file()

    def test_the_guard_would_have_fired_inside_the_bundle(self, root):
        # Why the record cannot live with its target: the guard is path-based.
        bundle = completed_bundle(root)
        with pytest.raises(EvidenceImmutableError):
            store.update_manifest(bundle, {"run_state": "INVALID"})


class TestTheOriginalEvidenceIsNeverTouched:
    def test_the_target_manifest_is_byte_identical_afterwards(self, root):
        bundle = completed_bundle(root)
        manifest = bundle / store.MANIFEST_NAME
        before = manifest.read_bytes()
        write_reclassification(root, record())
        assert manifest.read_bytes() == before

    def test_every_file_in_the_target_bundle_is_byte_identical(self, root):
        bundle = completed_bundle(root)
        before = {p.name: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}
        write_reclassification(root, record())
        after = {p.name: p.read_bytes() for p in bundle.rglob("*") if p.is_file()}
        assert after == before

    def test_the_recorded_verdict_stays_readable_as_it_was(self, root):
        bundle = completed_bundle(root)
        write_reclassification(root, record())
        overlay = effective_verdict(root, bundle, TARGET)
        assert overlay["recorded"] == {
            "run_validity": "VALID",
            "invalid_reasons": [],
            "fc": "FAIL",
        }


class TestKeyedByRunEventIdAlone:
    def test_the_filename_is_the_run_event_id(self, root):
        assert reclassification_path(root, TARGET).name == f"{TARGET}.json"

    def test_a_frozen_subject_id_is_refused(self, root):
        # AP-13 moves subject_ids; a copied one would go stale and quietly mislead.
        with pytest.raises(ReclassificationError, match="run_event_id alone"):
            write_reclassification(root, record(subject_id=SUBJECT))

    def test_a_frozen_campaign_id_is_refused(self, root):
        with pytest.raises(ReclassificationError, match="run_event_id alone"):
            write_reclassification(root, record(campaign_id=CAMPAIGN))

    def test_a_malformed_run_event_id_is_refused(self, root):
        with pytest.raises(Exception):
            write_reclassification(root, record(target_run_event_id="not-a-uuid"))

    def test_the_record_survives_the_bundle_moving(self, root):
        bundle = completed_bundle(root)
        write_reclassification(root, record())
        moved = bundle.parent.parent.parent / "completed" / ("ab" * 32)
        assert read_reclassification(root, TARGET) is not None, moved.name


class TestTheRecordIsHashedLikeAnyArtifact:
    def test_an_index_entry_is_written_with_the_stores_own_algorithm(self, root):
        import hashlib

        path = write_reclassification(root, record())
        index = json.loads((root / RECLASSIFICATION_DIR / store.RECLASSIFICATION_INDEX_NAME).read_text())
        assert index["algorithm"] == "sha256"
        assert index["files"][path.name] == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_the_index_never_hashes_itself(self, root):
        write_reclassification(root, record())
        index = json.loads((root / RECLASSIFICATION_DIR / store.RECLASSIFICATION_INDEX_NAME).read_text())
        assert store.RECLASSIFICATION_INDEX_NAME not in index["files"]

    def test_a_second_record_joins_the_same_index(self, root):
        other = run_event_id()
        write_reclassification(root, record())
        write_reclassification(root, record(target_run_event_id=other, superseded_by_run_event_id=None))
        index = json.loads((root / RECLASSIFICATION_DIR / store.RECLASSIFICATION_INDEX_NAME).read_text())
        assert set(index["files"]) == {f"{TARGET}.json", f"{other}.json"}


class TestTheRecordContract:
    @pytest.mark.parametrize(
        "field",
        ["target_run_event_id", "superseding", "reason", "superseded_by_run_event_id", "recorded_at", "recorded_by"],
    )
    def test_every_field_is_required(self, root, field):
        broken = {k: v for k, v in record().items() if k != field}
        with pytest.raises(ReclassificationError, match="missing required field"):
            write_reclassification(root, broken)

    def test_an_empty_reason_is_refused(self, root):
        with pytest.raises(ReclassificationError, match="non-empty reason"):
            write_reclassification(root, record(reason="   "))

    def test_an_empty_superseding_block_is_refused(self, root):
        with pytest.raises(ReclassificationError, match="non-empty mapping"):
            write_reclassification(root, record(superseding={}))

    def test_a_run_cannot_supersede_itself(self, root):
        with pytest.raises(ReclassificationError, match="cannot supersede itself"):
            write_reclassification(root, record(superseded_by_run_event_id=TARGET))

    def test_a_standalone_reclassification_needs_no_superseding_run(self, root):
        assert write_reclassification(root, record(superseded_by_run_event_id=None)).is_file()


class TestTheReadOverlay:
    def test_an_unsuperseded_run_reads_its_own_verdict(self, root):
        bundle = completed_bundle(root, fc="PASS")
        overlay = effective_verdict(root, bundle, TARGET)
        assert overlay["superseded"] is False
        assert overlay["effective"]["fc"] == "PASS"
        assert overlay["effective"] == overlay["recorded"]

    def test_a_superseded_run_reads_the_reclassification(self, root):
        bundle = completed_bundle(root)
        write_reclassification(root, record())
        overlay = effective_verdict(root, bundle, TARGET)
        assert overlay["superseded"] is True
        assert overlay["effective"]["run_validity"] == "INVALID"
        assert overlay["effective"]["invalid_reasons"] == ["PROFILE_MISMATCH"]
        assert overlay["effective"]["fc"] == "NOT_EVALUATED"

    def test_the_overlay_names_the_run_that_replaced_it(self, root):
        bundle = completed_bundle(root)
        write_reclassification(root, record())
        assert effective_verdict(root, bundle, TARGET)["superseded_by_run_event_id"] == CLEAN

    def test_the_superseded_reading_remains_available_beside_the_new_one(self, root):
        bundle = completed_bundle(root)
        write_reclassification(root, record())
        overlay = effective_verdict(root, bundle, TARGET)
        assert overlay["recorded"]["fc"] == "FAIL"
        assert overlay["effective"]["fc"] == "NOT_EVALUATED"

    def test_one_runs_record_does_not_leak_onto_another(self, root):
        other = run_event_id()
        completed_bundle(root)
        sibling = completed_bundle(root, run=other, fc="PASS")
        write_reclassification(root, record())
        assert effective_verdict(root, sibling, other)["superseded"] is False


class TestTheStatusOverlay:
    def render(self, root):
        from io import StringIO

        from Gepetto.E3.llmac.cli import main

        out = StringIO()
        main(["status"], stdout=out)
        return out.getvalue()

    def test_status_shows_the_reclassified_verdict(self, root, monkeypatch):
        completed_bundle(root)
        write_reclassification(root, record())
        monkeypatch.setenv(store.EVIDENCE_ROOT_ENV_KEY, str(root))
        text = self.render(root)
        assert "INVALID [PROFILE_MISMATCH]" in text
        assert TARGET in text

    def test_status_still_shows_what_the_run_originally_recorded(self, root, monkeypatch):
        completed_bundle(root)
        write_reclassification(root, record())
        monkeypatch.setenv(store.EVIDENCE_ROOT_ENV_KEY, str(root))
        assert "SUPERSEDES VALID fc=FAIL" in self.render(root)

    def test_an_unsuperseded_run_renders_unchanged(self, root, monkeypatch):
        completed_bundle(root, fc="PASS")
        monkeypatch.setenv(store.EVIDENCE_ROOT_ENV_KEY, str(root))
        text = self.render(root)
        assert "VALID fc=PASS" in text
        assert "SUPERSEDES" not in text
