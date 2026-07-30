# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Transport Ingestion Tests"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.LedgerIngestTests"
# FilePath: "tests/e3/test_ledger_ingest.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Harvest-root validation, reader parity across v1 and v2, the v1-before-v2 dependency
#   refusal, disposition constraints, sidecar quarantine, inventory determinism, and the
#   proof that ingestion leaves every sealed file byte-identical.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-ingest-tests-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: ["pip:pytest"]
# ---

"""The transports are the one thing this system cannot regenerate, so the assertion that
matters most is the negative one: after a full ingest every file under the harvest root still
hashes to what it hashed to before, and the only new files are inventory manifests.
"""

import hashlib
import json
from pathlib import Path

import pytest

from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import ingest as ing
from Gepetto.E3.llmac.ledger import views

from . import ledger_test_support as lts


@pytest.fixture
def harvest(tmp_path):
    return lts.build_harvest(tmp_path / "harvest")


@pytest.fixture
def db(tmp_path):
    return lts.ledger_db(tmp_path)


def _digests(root):
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


class TestHarvestRoot:
    def test_the_config_layer_wins_over_the_env_key(self, tmp_path):
        config = {"paths": {"llmac_harvest_root": str(tmp_path / "from_config")}}
        env = {ing.HARVEST_ROOT_ENV_KEY: str(tmp_path / "from_env")}
        assert ing.resolve_harvest_root(config, env) == tmp_path / "from_config"

    def test_the_env_key_is_the_fallback(self, tmp_path):
        env = {ing.HARVEST_ROOT_ENV_KEY: str(tmp_path / "from_env")}
        assert ing.resolve_harvest_root(None, env) == tmp_path / "from_env"

    def test_an_absent_root_is_a_configuration_error_not_a_default(self):
        with pytest.raises(ing.HarvestRootError, match="no default location"):
            ing.resolve_harvest_root({}, {})

    def test_a_relative_path_is_refused(self):
        with pytest.raises(ing.HarvestRootError, match="absolute path"):
            ing.resolve_harvest_root({"paths": {"llmac_harvest_root": "harvest"}}, {})

    def test_no_traversal_segment_survives_resolution(self, tmp_path):
        """The contract is the outcome, not the spelling: whatever comes in, what comes
        out never contains `..`, and the guard refuses anything normalization leaves."""
        for raw in (
            str(tmp_path / ".." / ".." / "elsewhere"),
            str(tmp_path / "a" / ".." / "b"),
            str(tmp_path) + "\\..\\sibling",
        ):
            resolved = ing.resolve_harvest_root(None, {ing.HARVEST_ROOT_ENV_KEY: raw})
            assert ".." not in resolved.parts

    def test_a_traversal_that_survives_normalization_is_refused(self, monkeypatch):
        monkeypatch.setattr(ing.os.path, "normpath", lambda value: value)
        with pytest.raises(ing.HarvestRootError, match="traversal"):
            ing.resolve_harvest_root(
                None, {ing.HARVEST_ROOT_ENV_KEY: str(Path("C:/lab/../escape"))}
            )

    def test_an_empty_value_counts_as_unset(self, tmp_path):
        with pytest.raises(ing.HarvestRootError):
            ing.resolve_harvest_root({"paths": {"llmac_harvest_root": "   "}}, {})


class TestManifestReaders:
    def test_v1_reads_entries_with_their_own_hashes(self, harvest):
        manifest = ing.read_manifest(harvest["v1_manifest"], harvest["root"])
        assert manifest.schema_version == 1
        assert len(manifest.records) == 3
        assert manifest.state == "SEALED"
        assert all(len(r.content_digest) == 64 for r in manifest.records)

    def test_v2_reads_record_ids_and_its_dependency(self, harvest):
        manifest = ing.read_manifest(harvest["v2_manifest"], harvest["root"])
        assert manifest.schema_version == 2
        assert len(manifest.records) == 2
        assert manifest.dependency_digests == (harvest["v1_manifest_digest"],)

    def test_both_readers_produce_the_same_record_shape(self, harvest):
        v1 = ing.read_manifest(harvest["v1_manifest"], harvest["root"]).records[0]
        v2 = ing.read_manifest(harvest["v2_manifest"], harvest["root"]).records[0]
        assert set(vars(v1)) == set(vars(v2))
        for record in (v1, v2):
            assert len(record.record_id) == 64
            assert record.byte_size > 0
            assert not record.artifact_ref.startswith("/")

    def test_a_modified_sealed_record_is_refused_by_v1(self, harvest):
        target = harvest["v1_records"][0]
        target.write_text(target.read_text(encoding="utf-8") + " ", encoding="utf-8")
        with pytest.raises(ing.IngestError, match="a sealed record was modified"):
            ing.read_manifest(harvest["v1_manifest"], harvest["root"])

    def test_a_missing_file_named_by_v1_is_refused(self, harvest):
        harvest["v1_records"][0].unlink()
        with pytest.raises(ing.IngestError, match="missing file"):
            ing.read_manifest(harvest["v1_manifest"], harvest["root"])

    def test_a_record_id_that_disagrees_with_the_seal_is_refused(self, harvest):
        manifest = json.loads(harvest["v1_manifest"].read_text(encoding="utf-8"))
        manifest["entries"][0]["record_id"] = "9" * 64
        harvest["v1_manifest"].write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ing.IngestError, match="record_id disagrees"):
            ing.read_manifest(harvest["v1_manifest"], harvest["root"])

    def test_a_missing_file_named_by_v2_is_refused(self, harvest):
        harvest["v2_records"][0].unlink()
        with pytest.raises(ing.IngestError, match="have no file"):
            ing.read_manifest(harvest["v2_manifest"], harvest["root"])

    def test_a_duplicated_record_id_in_v2_is_refused(self, harvest):
        source = harvest["v2_records"][0]
        (source.parent / "99-copy.json").write_text(
            source.read_text(encoding="utf-8"), encoding="utf-8"
        )
        with pytest.raises(ing.IngestError, match="appears in two files"):
            ing.read_manifest(harvest["v2_manifest"], harvest["root"])

    def test_an_unknown_manifest_version_is_refused(self, harvest):
        manifest = json.loads(harvest["v1_manifest"].read_text(encoding="utf-8"))
        manifest["manifest_schema_version"] = 3
        harvest["v1_manifest"].write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ing.IngestError, match="not one of"):
            ing.read_manifest(harvest["v1_manifest"], harvest["root"])

    def test_a_record_without_a_schema_version_is_refused(self, harvest):
        target = harvest["v2_records"][0]
        payload = json.loads(target.read_text(encoding="utf-8"))
        del payload["record_schema_version"]
        target.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ing.IngestError, match="record_schema_version"):
            ing.read_manifest(harvest["v2_manifest"], harvest["root"])


class TestManifestDigest:
    def test_a_sealed_manifest_digest_reproduces_from_its_own_body(self, harvest):
        for path in (harvest["v1_manifest"], harvest["v2_manifest"]):
            manifest = ing.read_manifest(path, harvest["root"])
            assert manifest.digest_reproduces

    def test_a_tampered_body_stops_reproducing(self, harvest):
        manifest = json.loads(harvest["v1_manifest"].read_text(encoding="utf-8"))
        manifest["candidate"] = "renamed"
        harvest["v1_manifest"].write_text(json.dumps(manifest), encoding="utf-8")
        assert not ing.read_manifest(harvest["v1_manifest"], harvest["root"]).digest_reproduces

    def test_the_digest_never_covers_itself(self, harvest):
        """Replacing the carried digest cannot change the digest that is recomputed."""
        manifest = json.loads(harvest["v1_manifest"].read_text(encoding="utf-8"))
        recomputed = ing.compute_manifest_digest({**manifest, "manifest_digest": "0" * 64})
        assert recomputed == manifest["manifest_digest"]


class TestPlanning:
    def test_the_plan_classifies_every_file(self, harvest):
        plan = ing.plan_ingest(harvest["root"])
        assert plan.record_count == 5
        assert plan.quarantined_count == 1
        assert len(plan.manifests) == 2
        assert len(plan.trees) == 1
        assert plan.standalone_count == 1

    def test_a_v1_manifest_is_planned_before_the_v2_that_depends_on_it(self, harvest):
        plan = ing.plan_ingest(harvest["root"])
        versions = [m.schema_version for m in plan.manifests]
        assert versions == sorted(versions)

    def test_planning_writes_nothing(self, harvest):
        before = _digests(harvest["root"])
        ing.plan_ingest(harvest["root"])
        assert _digests(harvest["root"]) == before

    def test_the_plan_is_deterministic(self, harvest):
        first = [(e.kind, e.label, e.payload) for e in ing.plan_ingest(harvest["root"]).events]
        second = [(e.kind, e.label, e.payload) for e in ing.plan_ingest(harvest["root"]).events]
        assert first == second

    def test_no_payload_carries_an_absolute_path(self, harvest):
        blob = json.dumps(
            [e.payload for e in ing.plan_ingest(harvest["root"]).events], sort_keys=True
        )
        assert str(harvest["root"]) not in blob
        assert "\\\\" not in blob

    def test_a_missing_root_is_refused(self, tmp_path):
        with pytest.raises(ing.HarvestRootError, match="not a directory"):
            ing.plan_ingest(tmp_path / "absent")


class TestDispositions:
    def _artifacts(self, harvest, kind):
        return [
            artifact
            for event in ing.plan_ingest(harvest["root"]).events
            if event.kind == kind
            for artifact in event.payload["source_artifacts"]
        ]

    def test_a_sealed_record_is_accepted_evidence(self, harvest):
        for artifact in self._artifacts(harvest, ing.KIND_RECORD):
            assert artifact["provenance_status"] == ev.PROVENANCE_SEALED
            assert artifact["evidence_eligible"] is True
            assert artifact["ingest_disposition"] == ev.DISPOSITION_FACT_ACCEPTED

    def test_a_quarantined_sidecar_is_registered_and_never_evidence(self, harvest):
        artifacts = self._artifacts(harvest, ing.KIND_SIDECAR)
        assert artifacts
        for artifact in artifacts:
            assert artifact["provenance_status"] == ev.PROVENANCE_UNMANIFESTED
            assert artifact["evidence_eligible"] is False
            assert artifact["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY

    def test_a_manifest_registers_itself_without_becoming_evidence(self, harvest):
        for artifact in self._artifacts(harvest, ing.KIND_MANIFEST):
            assert artifact["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY
            assert artifact["evidence_eligible"] is False
            assert len(artifact["aggregate_digest"]) == 64

    def test_a_raw_tree_is_registered_only(self, harvest):
        artifacts = self._artifacts(harvest, ing.KIND_RAW_TREE)
        assert [a["artifact_kind"] for a in artifacts] == [
            ing.KIND_RAW_TREE,
            ing.KIND_INVENTORY,
        ]
        for artifact in artifacts:
            assert artifact["provenance_status"] == ev.PROVENANCE_RAW_REGISTERED
            assert artifact["evidence_eligible"] is False

    def test_every_planned_artifact_satisfies_the_ledger_constraint(self, harvest):
        for event in ing.plan_ingest(harvest["root"]).events:
            for artifact in event.payload["source_artifacts"]:
                if artifact["ingest_disposition"] == ev.DISPOSITION_REGISTER_ONLY:
                    assert artifact["evidence_eligible"] is False


class TestExecution:
    def test_a_full_ingest_lands_every_artifact(self, db, harvest):
        report = ing.ingest(db, harvest["root"])
        assert report.appended == 10
        assert report.no_ops == 0
        with views.open_ledger(db) as conn:
            artifacts = views.effective_source_artifacts(conn)
            eligible = views.effective_source_artifacts(conn, evidence_eligible=True)
        assert len(artifacts) == 11  # 10 events, the raw-tree event carries two rows
        assert len(eligible) == 5

    def test_a_second_run_is_all_no_ops(self, db, harvest):
        first = ing.ingest(db, harvest["root"])
        second = ing.ingest(db, harvest["root"])
        assert second.appended == 0
        assert second.no_ops == first.appended
        with views.open_ledger(db) as conn:
            assert views.ledger_head(conn).event_count == first.appended

    def test_every_event_is_a_source_fact(self, db, harvest):
        ing.ingest(db, harvest["root"])
        with views.open_ledger(db) as conn:
            classes = {row["event_class"] for row in views.effective_events(conn)}
        assert classes == {ev.CLASS_SOURCE_FACT_INGESTED}

    def test_the_importer_authority_is_versioned(self, db, harvest):
        ing.ingest(db, harvest["root"])
        with views.open_ledger(db) as conn:
            refs = {row["authority_ref"] for row in views.effective_events(conn)}
        assert refs == {ing.IMPORTER_AUTHORITY}
        assert ev.authority_scheme(ing.IMPORTER_AUTHORITY) == ev.SCHEME_IMPORTER

    def test_no_ingest_event_carries_an_operation_id(self, db, harvest):
        ing.ingest(db, harvest["root"])
        with views.open_ledger(db) as conn:
            ids = {row["operation_id"] for row in views.effective_events(conn)}
        assert ids == {None}

    def test_ingestion_leaves_every_transport_file_byte_identical(self, db, harvest):
        before = _digests(harvest["root"])
        ing.ingest(db, harvest["root"])
        after = _digests(harvest["root"])
        for ref, digest in before.items():
            assert after[ref] == digest, ref
        added = set(after) - set(before)
        assert all(ref.startswith(ing.INVENTORY_DIR_NAME + "/") for ref in added)


class TestDependencyOrder:
    def test_v2_is_refused_before_its_v1_dependency_is_ingested(self, db, harvest):
        v2_only = ing.plan_ingest(harvest["root"])
        v2_only.events = [
            e for e in v2_only.events if e.label.startswith("wave-b")
        ]
        with pytest.raises(ing.IngestError, match="depends on manifest"):
            ing.execute_plan(db, v2_only)

    def test_v2_is_accepted_once_its_dependency_is_present(self, db, harvest):
        ing.ingest(db, harvest["root"])
        with views.open_ledger(db) as conn:
            refs = {row["artifact_ref"] for row in views.effective_source_artifacts(conn)}
        assert "wave-b/cand-1/manifest.json" in refs

    def test_a_dependency_the_ledger_never_saw_is_refused(self, db, harvest):
        manifest = json.loads(harvest["v2_manifest"].read_text(encoding="utf-8"))
        manifest["dependency_manifests"] = ["7" * 64]
        harvest["v2_manifest"].write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ing.IngestError, match="which this ledger does not hold"):
            ing.ingest(db, harvest["root"])


class TestInventory:
    def test_the_same_tree_always_yields_the_same_aggregate_digest(self, harvest):
        first = ing.build_inventory(harvest["tree"], harvest["root"])
        second = ing.build_inventory(harvest["tree"], harvest["root"])
        assert first["aggregate_digest"] == second["aggregate_digest"]
        assert first == second

    def test_an_injected_file_changes_the_aggregate_digest(self, harvest):
        before = ing.build_inventory(harvest["tree"], harvest["root"])["aggregate_digest"]
        (harvest["tree"] / "injected.txt").write_text("new\n", encoding="utf-8")
        after = ing.build_inventory(harvest["tree"], harvest["root"])["aggregate_digest"]
        assert after != before

    def test_changed_content_changes_the_aggregate_digest(self, harvest):
        before = ing.build_inventory(harvest["tree"], harvest["root"])["aggregate_digest"]
        target = harvest["tree_files"][0]
        target.write_text("different\n", encoding="utf-8")
        after = ing.build_inventory(harvest["tree"], harvest["root"])["aggregate_digest"]
        assert after != before

    def test_the_inventory_carries_no_clock_and_no_absolute_path(self, harvest):
        inventory = ing.build_inventory(harvest["tree"], harvest["root"])
        blob = json.dumps(inventory, sort_keys=True)
        assert str(harvest["root"]) not in blob
        assert "captured_at" not in inventory and "generated_at" not in inventory
        assert inventory["inventory_schema_version"] == ing.INVENTORY_SCHEMA_VERSION

    def test_paths_are_sorted_and_root_relative(self, harvest):
        inventory = ing.build_inventory(harvest["tree"], harvest["root"])
        paths = [entry["path"] for entry in inventory["files"]]
        assert paths == sorted(paths)
        assert not any(p.startswith("/") or ":" in p for p in paths)

    def test_the_aggregate_digest_covers_the_manifest_and_nothing_else(self, harvest):
        inventory = ing.build_inventory(harvest["tree"], harvest["root"])
        body = {k: v for k, v in inventory.items() if k != "aggregate_digest"}
        from Gepetto.E3.llmac.identity import canonical_bytes

        assert (
            hashlib.sha256(canonical_bytes(body)).hexdigest()
            == inventory["aggregate_digest"]
        )

    def test_an_existing_matching_inventory_is_left_alone(self, db, harvest):
        ing.ingest(db, harvest["root"])
        target = ing.inventory_path(harvest["root"], "wave-a/_raw")
        before = target.read_bytes()
        ing.ingest(db, harvest["root"])
        assert target.read_bytes() == before

    def test_a_diverging_inventory_is_never_rewritten(self, db, harvest):
        ing.ingest(db, harvest["root"])
        (harvest["tree"] / "injected.txt").write_text("new\n", encoding="utf-8")
        with pytest.raises(ing.IngestError, match="is not rewritten"):
            ing.ingest(db, harvest["root"])

    def test_no_staging_file_survives_a_write(self, db, harvest):
        ing.ingest(db, harvest["root"])
        leftovers = list((harvest["root"] / ing.INVENTORY_DIR_NAME).glob("*" + ing.TEMP_SUFFIX))
        assert leftovers == []
