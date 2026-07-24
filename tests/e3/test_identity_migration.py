"""AP-13b — the identity-cutover record + the additive status overlay.

The record maps every old subject_id to its new one across the AP-13a rule change; the overlay
annotates a scanned run without ever re-keying, hiding, or regrouping a bundle.
"""

import json

import pytest

from Gepetto.E3.llmac import evidence as store
from Gepetto.E3.llmac import identity_migration as im
from Gepetto.E3.llmac.evidence import IDENTITY_MIGRATION_DIR, ensure_layout
from Gepetto.E3.llmac.identity import run_event_id

OLD_A = "1c" * 32
NEW_A = "89" * 32
OLD_B = "da" * 32
NEW_B = "3c" * 32
CAMPAIGN = "0e" * 32
MIGRATION_ID = "ab" * 32
RUN = "019f8a17-9ca3-70ec-b93b-f999f0e25019"


def subject_entry(old, new, runs=()):
    return {
        "old_subject_id": old,
        "new_subject_id": new,
        "old_campaign_id": CAMPAIGN,
        "new_campaign_id": "0f" * 32,
        "old_served_model_name": "gate-old-1c1c1c1c1c1c",
        "new_served_model_name": "gate-new-898989898989",
        "snapshot_reference": "p5-nemotron-vendor.json",
        "affected_run_event_ids": list(runs),
    }


def record(**overrides):
    base = {
        "schema": im.IDENTITY_MIGRATION_SCHEMA,
        "migration_id": MIGRATION_ID,
        "old_identity_rule": "gate-subject-identity@v1",
        "new_identity_rule": "gate-subject-identity@v2",
        "effective_from": {"commit": "a341756f", "timestamp": "2026-07-22T16:52:47-06:00"},
        "reason": "AP-13a repo-qualified the model axis; every subject_id and campaign_id re-derived.",
        "subjects": [
            subject_entry(OLD_A, NEW_A, runs=[RUN]),
            subject_entry(OLD_B, NEW_B),
        ],
    }
    base.update(overrides)
    return base


def completed_bundle(root, subject, campaign, run, fc="PASS"):
    bundle = store.bundle_path(root, store.STATE_COMPLETED, subject, campaign, run)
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


class TestTheStoreIsItsOwnSibling:
    def test_layout_creates_the_identity_migrations_directory(self, root):
        assert (root / IDENTITY_MIGRATION_DIR).is_dir()

    def test_it_is_not_the_reclassification_directory(self, root):
        assert IDENTITY_MIGRATION_DIR != store.RECLASSIFICATION_DIR

    def test_the_record_is_written_under_identity_migrations_not_reclassifications(self, root):
        path = im.write_identity_migration(root, record())
        assert path.parent.name == IDENTITY_MIGRATION_DIR
        assert not (root / store.RECLASSIFICATION_DIR / f"{MIGRATION_ID}.json").exists()

    @pytest.mark.parametrize("state", ["working", "completed", "aborted"])
    def test_it_is_not_nested_under_any_bundle_tree(self, root, state):
        assert state not in im.identity_migration_path(root, MIGRATION_ID).parts


class TestTheRecordIsHashedLikeAnyArtifact:
    def test_an_index_entry_uses_the_stores_own_algorithm(self, root):
        import hashlib

        path = im.write_identity_migration(root, record())
        index = json.loads(
            (root / IDENTITY_MIGRATION_DIR / im.IDENTITY_MIGRATION_INDEX_NAME).read_text()
        )
        assert index["algorithm"] == "sha256"
        assert index["files"][path.name] == hashlib.sha256(path.read_bytes()).hexdigest()

    def test_the_index_never_hashes_itself(self, root):
        im.write_identity_migration(root, record())
        index = json.loads(
            (root / IDENTITY_MIGRATION_DIR / im.IDENTITY_MIGRATION_INDEX_NAME).read_text()
        )
        assert im.IDENTITY_MIGRATION_INDEX_NAME not in index["files"]


class TestTheRecordContract:
    @pytest.mark.parametrize("field", im.MIGRATION_FIELDS)
    def test_every_top_level_field_is_required(self, root, field):
        broken = {k: v for k, v in record().items() if k != field}
        with pytest.raises(im.IdentityMigrationError, match="missing required field"):
            im.write_identity_migration(root, broken)

    def test_the_schema_tag_is_pinned(self, root):
        with pytest.raises(im.IdentityMigrationError, match="schema must be"):
            im.write_identity_migration(root, record(schema="gate-identity-migration@v0"))

    def test_the_rule_must_actually_change(self, root):
        with pytest.raises(im.IdentityMigrationError, match="change the identity rule"):
            im.write_identity_migration(
                root, record(new_identity_rule="gate-subject-identity@v1")
            )

    def test_an_empty_reason_is_refused(self, root):
        with pytest.raises(im.IdentityMigrationError, match="non-empty reason"):
            im.write_identity_migration(root, record(reason="   "))

    def test_effective_from_needs_commit_and_timestamp(self, root):
        with pytest.raises(im.IdentityMigrationError, match="effective_from.commit"):
            im.write_identity_migration(root, record(effective_from={"timestamp": "t"}))

    @pytest.mark.parametrize("field", im.SUBJECT_FIELDS)
    def test_every_subject_field_is_required(self, root, field):
        rec = record()
        del rec["subjects"][0][field]
        with pytest.raises(im.IdentityMigrationError, match="subject entry missing"):
            im.write_identity_migration(root, rec)

    def test_the_mapping_must_be_bijective_on_the_new_side(self, root):
        rec = record()
        rec["subjects"][1]["new_subject_id"] = NEW_A
        with pytest.raises(im.IdentityMigrationError, match="non-bijective"):
            im.write_identity_migration(root, rec)

    def test_a_duplicate_old_id_is_refused(self, root):
        rec = record()
        rec["subjects"][1]["old_subject_id"] = OLD_A
        with pytest.raises(im.IdentityMigrationError, match="duplicate old_subject_id"):
            im.write_identity_migration(root, rec)

    def test_an_id_cannot_be_its_own_successor_across_entries(self, root):
        rec = record()
        rec["subjects"][1]["new_subject_id"] = OLD_A
        with pytest.raises(im.IdentityMigrationError, match="overlap"):
            im.write_identity_migration(root, rec)

    def test_a_malformed_run_event_id_is_refused(self, root):
        with pytest.raises(im.IdentityMigrationError):
            im.write_identity_migration(
                root, record(subjects=[subject_entry(OLD_A, NEW_A, runs=["not-a-uuid"])])
            )


class TestTheRecordIsImmutable:
    def test_rewriting_identical_content_is_idempotent(self, root):
        first = im.write_identity_migration(root, record())
        before = first.read_bytes()
        im.write_identity_migration(root, record())
        assert first.read_bytes() == before

    def test_a_conflicting_rewrite_is_refused(self, root):
        im.write_identity_migration(root, record())
        with pytest.raises(im.IdentityMigrationError, match="immutable"):
            im.write_identity_migration(root, record(reason="a different reason entirely"))


class TestResolutionOfASingleHop:
    def imap(self):
        return im.build_identity_map([record()])

    def test_an_old_id_is_superseded_and_names_its_successor(self):
        overlay = im.resolve_identity(self.imap(), OLD_A)
        assert overlay["identity_status"] == im.IDENTITY_SUPERSEDED
        assert overlay["superseded_by"] == NEW_A
        assert overlay["current_subject_id"] == NEW_A
        assert overlay["identity_rule"] == "gate-subject-identity@v1"

    def test_a_new_id_is_current(self):
        overlay = im.resolve_identity(self.imap(), NEW_A)
        assert overlay["identity_status"] == im.IDENTITY_CURRENT
        assert overlay["current_subject_id"] == NEW_A
        assert overlay["identity_rule"] == "gate-subject-identity@v2"

    def test_an_unknown_id_is_legacy_unmapped_never_guessed(self):
        overlay = im.resolve_identity(self.imap(), "ff" * 32)
        assert overlay["identity_status"] == im.IDENTITY_LEGACY_UNMAPPED
        assert overlay["superseded_by"] is None
        assert overlay["current_subject_id"] is None
        assert overlay["identity_rule"] is None


class TestResolutionOfAChain:
    def chain_records(self):
        # v1 -> v2 -> v3, authored as two cutover records.
        r1 = record(
            migration_id="a1" * 32,
            subjects=[subject_entry(OLD_A, NEW_A)],
        )
        r2 = record(
            migration_id="a2" * 32,
            old_identity_rule="gate-subject-identity@v2",
            new_identity_rule="gate-subject-identity@v3",
            subjects=[subject_entry(NEW_A, NEW_B)],
        )
        return [r1, r2]

    def test_the_head_resolves_to_the_terminal_but_names_the_immediate_hop(self):
        imap = im.build_identity_map(self.chain_records())
        overlay = im.resolve_identity(imap, OLD_A)
        assert overlay["identity_status"] == im.IDENTITY_SUPERSEDED
        assert overlay["superseded_by"] == NEW_A
        assert overlay["current_subject_id"] == NEW_B

    def test_the_terminal_is_current(self):
        imap = im.build_identity_map(self.chain_records())
        assert im.resolve_identity(imap, NEW_B)["identity_status"] == im.IDENTITY_CURRENT

    def test_a_cycle_is_detected_not_looped(self):
        r1 = record(migration_id="a1" * 32, subjects=[subject_entry(OLD_A, NEW_A)])
        r2 = record(
            migration_id="a2" * 32,
            old_identity_rule="gate-subject-identity@v2",
            new_identity_rule="gate-subject-identity@v3",
            subjects=[subject_entry(NEW_A, OLD_A)],
        )
        imap = im.build_identity_map([r1, r2])
        with pytest.raises(im.IdentitySupersessionCycle, match="cycle"):
            im.resolve_identity(imap, OLD_A)


class TestASupersessionWithNoTarget:
    def imap(self):
        rec = record(subjects=[subject_entry(OLD_A, None)])
        return im.build_identity_map([rec])

    def test_a_retired_id_without_a_target_is_flagged_not_dropped(self):
        overlay = im.resolve_identity(self.imap(), OLD_A)
        assert overlay["identity_status"] == im.IDENTITY_TARGET_MISSING
        assert overlay["current_subject_id"] is None

    def test_a_chain_that_runs_into_a_retired_id_reports_target_missing(self):
        r1 = record(migration_id="a1" * 32, subjects=[subject_entry(OLD_A, NEW_A)])
        r2 = record(
            migration_id="a2" * 32,
            old_identity_rule="gate-subject-identity@v2",
            new_identity_rule="gate-subject-identity@v3",
            subjects=[subject_entry(NEW_A, None)],
        )
        overlay = im.resolve_identity(im.build_identity_map([r1, r2]), OLD_A)
        assert overlay["identity_status"] == im.IDENTITY_TARGET_MISSING
        assert overlay["superseded_by"] == NEW_A


class TestToleranceToAMissingOrCorruptRecord:
    def test_no_record_yields_an_empty_map_with_no_warnings(self, root):
        imap = im.load_identity_map(root)
        assert not imap.has_records
        assert imap.warnings == []

    def test_a_corrupt_record_is_skipped_with_a_warning(self, root):
        (root / IDENTITY_MIGRATION_DIR / f"{MIGRATION_ID}.json").write_text(
            "{ not json", encoding="utf-8"
        )
        imap = im.load_identity_map(root)
        assert not imap.has_records
        assert any("unreadable" in w for w in imap.warnings)

    def test_a_schema_invalid_record_is_skipped_with_a_warning(self, root):
        im.write_identity_migration(root, record())
        path = root / IDENTITY_MIGRATION_DIR / f"{MIGRATION_ID}.json"
        path.write_text(json.dumps({"schema": "wrong"}), encoding="utf-8")
        imap = im.load_identity_map(root)
        assert not imap.has_records
        assert any("unreadable" in w for w in imap.warnings)


class TestTheStatusOverlayIsAdditive:
    def render(self, root, monkeypatch):
        from io import StringIO

        from Gepetto.E3.llmac.cli import main

        monkeypatch.setenv(store.EVIDENCE_ROOT_ENV_KEY, str(root))
        out = StringIO()
        main(["status"], stdout=out)
        return out.getvalue()

    def test_a_superseded_bundle_is_annotated_and_names_the_new_id(self, root, monkeypatch):
        completed_bundle(root, OLD_A, CAMPAIGN, RUN)
        im.write_identity_migration(root, record())
        text = self.render(root, monkeypatch)
        assert RUN in text
        assert "SUPERSEDED -> " + NEW_A[:12] in text

    def test_an_unmapped_old_id_is_legacy_not_guessed(self, root, monkeypatch):
        unknown = "77" * 32
        completed_bundle(root, unknown, CAMPAIGN, run_event_id())
        im.write_identity_migration(root, record())
        text = self.render(root, monkeypatch)
        assert im.IDENTITY_LEGACY_UNMAPPED in text
        # Its successor is never invented.
        assert "SUPERSEDED -> " not in text.split(unknown[:16])[-1].splitlines()[0]

    def test_the_scan_is_unbroken_when_the_record_is_absent(self, root, monkeypatch):
        completed_bundle(root, OLD_A, CAMPAIGN, RUN)
        text = self.render(root, monkeypatch)
        # Bundle still listed, and with no record present no identity column is added.
        assert RUN in text
        assert "IDENTITY" not in text

    def test_the_scan_is_unbroken_when_the_record_is_corrupt(self, root, monkeypatch):
        completed_bundle(root, OLD_A, CAMPAIGN, RUN)
        (root / IDENTITY_MIGRATION_DIR / f"{MIGRATION_ID}.json").write_text(
            "{ broken", encoding="utf-8"
        )
        text = self.render(root, monkeypatch)
        assert RUN in text

    def test_the_bundle_is_never_re_keyed_by_the_overlay(self, root, monkeypatch):
        bundle = completed_bundle(root, OLD_A, CAMPAIGN, RUN)
        im.write_identity_migration(root, record())
        self.render(root, monkeypatch)
        # The overlay reads; the bundle stays exactly where the scan found it.
        assert bundle.is_dir()
        assert OLD_A in str(bundle)
        assert not (root / store.STATE_COMPLETED / NEW_A).exists()
