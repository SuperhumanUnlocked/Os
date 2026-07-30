# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Reconciliation Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerReconcileTests"
# FilePath: "tests/e3/test_ledger_reconcile.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The zero-unaccounted exit contract and one injected gap per detection path: a removed
#   file, an extra file, tampered content, a broken seal, a registration with nothing behind
#   it, and a tree with no inventory.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-reconcile-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""A reconciliation that only ever runs against a clean tree proves nothing, so every gap
class below is produced by actually breaking something after a green ingest. The clean case
is asserted once, and then each perturbation must move exactly the accounting it should.
"""

import json

import pytest

from Gepetto.E3.llmac.ledger import ingest as ing
from Gepetto.E3.llmac.ledger import reconcile as rec

from . import ledger_test_support as lts


@pytest.fixture
def ingested(tmp_path):
    """A harvest root and a ledger that already holds all of it."""
    harvest = lts.build_harvest(tmp_path / "harvest")
    db = lts.ledger_db(tmp_path)
    ing.ingest(db, harvest["root"])
    return db, harvest


def _kinds(report):
    return [gap.kind for gap in report.gaps]


class TestCleanRun:
    def test_a_fully_ingested_harvest_has_zero_unaccounted_files(self, ingested):
        db, harvest = ingested
        report = rec.reconcile(db, harvest["root"])
        assert report.gaps == []
        assert report.unaccounted == 0
        assert report.clean

    def test_each_class_is_counted_separately(self, ingested):
        db, harvest = ingested
        report = rec.reconcile(db, harvest["root"])
        assert report.records_ingested == 5
        assert report.records_expected == 5
        assert report.quarantined == 1
        assert report.manifests_registered == 2
        assert report.standalone_registered == 1
        assert [t.root_ref for t in report.trees] == ["wave-a/_raw"]

    def test_the_tree_is_reported_with_its_own_numbers(self, ingested):
        db, harvest = ingested
        tree = rec.reconcile(db, harvest["root"]).trees[0]
        assert tree.file_count == 2
        assert tree.byte_size > 0
        assert len(tree.aggregate_digest) == 64
        assert tree.registered
        assert tree.inventory_present

    def test_every_file_on_disk_is_accounted(self, ingested):
        db, harvest = ingested
        report = rec.reconcile(db, harvest["root"])
        assert report.files_accounted == report.files_seen

    def test_reconciliation_is_read_only(self, ingested):
        db, harvest = ingested
        before = {
            p.relative_to(harvest["root"]).as_posix(): p.read_bytes()
            for p in harvest["root"].rglob("*")
            if p.is_file()
        }
        rec.reconcile(db, harvest["root"])
        after = {
            p.relative_to(harvest["root"]).as_posix(): p.read_bytes()
            for p in harvest["root"].rglob("*")
            if p.is_file()
        }
        assert after == before


class TestInjectedGaps:
    def test_a_removed_record_is_reported_as_missing(self, ingested):
        db, harvest = ingested
        harvest["v2_records"][0].unlink()
        with pytest.raises(ing.IngestError, match="have no file"):
            rec.reconcile(db, harvest["root"])

    def test_a_removed_standalone_file_leaves_a_registration_behind(self, ingested):
        db, harvest = ingested
        harvest["standalone"].unlink()
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_MISSING_ON_DISK in _kinds(report)
        assert not report.clean

    def test_an_extra_file_in_a_tree_is_reported(self, ingested):
        db, harvest = ingested
        (harvest["tree"] / "injected.txt").write_text("new\n", encoding="utf-8")
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_TREE_EXTRA in _kinds(report)
        assert rec.GAP_TREE_DIGEST in _kinds(report)
        assert not report.clean

    def test_a_file_missing_from_a_tree_is_reported(self, ingested):
        db, harvest = ingested
        harvest["tree_files"][0].unlink()
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_TREE_MISSING in _kinds(report)

    def test_tampered_tree_content_is_reported(self, ingested):
        db, harvest = ingested
        harvest["tree_files"][0].write_text("tampered\n", encoding="utf-8")
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_DIGEST_MISMATCH in _kinds(report)
        assert rec.GAP_TREE_DIGEST in _kinds(report)

    def test_a_tampered_sidecar_is_reported_against_the_ledger(self, ingested):
        db, harvest = ingested
        harvest["sidecars"][0].write_text('{"steps": [99]}\n', encoding="utf-8")
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_DIGEST_MISMATCH in _kinds(report)

    def test_a_broken_manifest_seal_is_reported(self, ingested):
        db, harvest = ingested
        manifest = json.loads(harvest["v1_manifest"].read_text(encoding="utf-8"))
        manifest["candidate"] = "renamed"
        harvest["v1_manifest"].write_text(json.dumps(manifest), encoding="utf-8")
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_MANIFEST_DIGEST in _kinds(report)
        assert rec.GAP_DIGEST_MISMATCH in _kinds(report)

    def test_a_tree_without_an_inventory_is_reported(self, tmp_path):
        harvest = lts.build_harvest(tmp_path / "harvest")
        db = lts.ledger_db(tmp_path)
        report = rec.reconcile(db, harvest["root"])
        assert rec.GAP_INVENTORY_MISSING in _kinds(report)
        assert rec.GAP_NOT_REGISTERED in _kinds(report)

    def test_an_uningested_harvest_reports_every_file_unregistered(self, tmp_path):
        harvest = lts.build_harvest(tmp_path / "harvest")
        db = lts.ledger_db(tmp_path)
        report = rec.reconcile(db, harvest["root"])
        assert report.records_ingested == 0
        assert report.records_expected == 5
        assert report.manifests_registered == 0
        assert not report.clean

    def test_a_new_unmanifested_file_is_quarantined_not_ignored(self, ingested):
        db, harvest = ingested
        (harvest["v1_dir"] / "99-late.json").write_text('{"x": 1}', encoding="utf-8")
        report = rec.reconcile(db, harvest["root"])
        # It is classified (quarantine), so the only complaint is that nothing ingested it.
        assert rec.GAP_NOT_REGISTERED in _kinds(report)
        assert report.unaccounted == 0

    def test_a_gap_names_the_artifact_and_the_reason(self, ingested):
        db, harvest = ingested
        harvest["standalone"].unlink()
        gap = rec.reconcile(db, harvest["root"]).gaps[0]
        assert gap.artifact_ref
        assert gap.detail
        assert gap.kind in {
            rec.GAP_NOT_REGISTERED,
            rec.GAP_MISSING_ON_DISK,
            rec.GAP_DIGEST_MISMATCH,
        }


class TestExitContract:
    def test_the_report_never_renders_a_flat_sum(self, ingested):
        db, harvest = ingested
        text = "\n".join(rec.render(rec.reconcile(db, harvest["root"])))
        assert "sealed records ingested" in text
        assert "sidecars quarantined + accounted" in text
        assert "manifests registered" in text
        assert "raw tree wave-a/_raw" in text
        assert "ZERO UNACCOUNTED FILES" in text

    def test_a_raw_tree_reports_count_bytes_and_digest_separately(self, ingested):
        db, harvest = ingested
        line = [
            entry
            for entry in rec.render(rec.reconcile(db, harvest["root"]))
            if entry.startswith("raw tree")
        ][0]
        assert "2 files" in line
        assert "bytes" in line
        assert "aggregate_digest" in line
        assert "registered yes" in line

    def test_gaps_are_listed_not_summarized_away(self, ingested):
        db, harvest = ingested
        harvest["tree_files"][0].unlink()
        text = "\n".join(rec.render(rec.reconcile(db, harvest["root"])))
        assert "ZERO UNACCOUNTED FILES" not in text
        assert "GAPS:" in text
        assert rec.GAP_TREE_MISSING in text

    def test_a_missing_root_is_refused(self, tmp_path):
        db = lts.ledger_db(tmp_path)
        with pytest.raises(ing.HarvestRootError, match="not a directory"):
            rec.reconcile(db, tmp_path / "absent")


class TestRootIsolation:
    """One ledger, two roots. Neither section may report the other's files as missing."""

    def test_gate_artifacts_do_not_surface_as_harvest_gaps(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        harvest = lts.build_harvest(tmp_path / "harvest")
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        ing.ingest(db, harvest["root"])
        bnd.ingest_bundles(db, gate["root"])

        harvest_report = rec.reconcile(db, harvest["root"])
        assert harvest_report.clean, [g.artifact_ref for g in harvest_report.gaps]

    def test_harvest_artifacts_do_not_surface_as_gate_gaps(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        harvest = lts.build_harvest(tmp_path / "harvest")
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        ing.ingest(db, harvest["root"])
        bnd.ingest_bundles(db, gate["root"])

        gate_report = rec.reconcile_gate(db, gate["root"])
        assert gate_report.clean, [g.artifact_ref for g in gate_report.gaps]

    def test_a_removed_gate_file_is_still_caught(self, tmp_path):
        from Gepetto.E3.llmac.ledger import bundles as bnd

        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        bnd.ingest_bundles(db, gate["root"])
        (gate["root"] / "outbox" / "audit-events.jsonl").unlink()

        report = rec.reconcile_gate(db, gate["root"])
        assert rec.GAP_MISSING_ON_DISK in [g.kind for g in report.gaps]
        assert not report.clean

    def test_an_observation_artifact_belongs_to_neither_sweep(self, tmp_path):
        """It lives outside both transport roots, so neither may call it missing."""
        from Gepetto.E3.llmac.ledger import bundles as bnd
        from Gepetto.E3.llmac.ledger import descriptor as desc

        harvest = lts.build_harvest(tmp_path / "harvest")
        gate = lts.build_gate(tmp_path / "gate")
        db = lts.ledger_db(tmp_path)
        ing.ingest(db, harvest["root"])
        bnd.ingest_bundles(db, gate["root"])
        desc.ingest_observation(
            db,
            lts.device_observation(),
            artifact_ref="Gepetto/E3/llmac/observations/probe.observation.json",
            recorded_at="t",
        )
        assert desc.OBSERVATION_ARTIFACT_KIND not in rec.HARVEST_ARTIFACT_KINDS
        assert desc.OBSERVATION_ARTIFACT_KIND not in rec.GATE_ARTIFACT_KINDS
        assert rec.reconcile(db, harvest["root"]).clean
        assert rec.reconcile_gate(db, gate["root"]).clean
