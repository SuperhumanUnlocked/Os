"""Backup and recovery evidence and store health on synthetic trees (BL-194 AP B1-3).

Artifacts are synthetic files named the owners' way (their bytes are never read
as a database); every observation runs under ``read_only``: any ``sqlite3``
connection, any ``open`` of a database or sidecar file and any call of a
snapshot producer, restore, revalidation or recovery entry point fails the
test, and the whole tree (state root, generations, receipts) is compared before
and after.
"""
# ruff: noqa: F811 -- pytest fixtures imported from the sibling test modules are redefined as parameters.

from __future__ import annotations

import builtins
import io
import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.Epoptis.database_reporting import backup as bk
from os_organism.Epoptis.database_reporting import conformity as conf
from os_organism.Epoptis.database_reporting import inventory as inv
from os_organism.persistence import (
    connect_write,
    db_registry,
    recovery,
    snapshot,
    snapshot_producer,
)
from os_organism.persistence.store_compare import compare_stores

from .test_conformity import checked, scratch, stores  # noqa: F401 (fixtures)
from .test_inventory import (  # noqa: F401 (fixtures)
    _SIDECARS,
    COMMIT,
    _junction,
    _tree,
    lane,
    observed,
    production,
)

NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
_FORBIDDEN = (
    (snapshot, "snapshot_database"), (snapshot_producer, "produce_validated_snapshot"),
    (snapshot_producer, "produce_auto_snapshot"), (recovery, "revalidate_snapshot"),
    (recovery, "scan_restore_candidates"), (recovery, "restore_from_snapshot"), (recovery, "recover_database"),
    (recovery, "execute_recovery_plan"),
)


def read_only(root: Path, inventory, role: str):
    """``backup.observe`` under the guards (module docstring)."""

    def refuse(name):
        def call(*args, **kwargs):
            raise AssertionError(f"{name} called")
        return call

    real_open = io.open

    def guarded_open(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).lower().endswith(
                inv.DATABASE_SUFFIXES + _SIDECARS):
            raise AssertionError(f"open({file!r})")
        return real_open(file, *args, **kwargs)

    before = _tree(root)
    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(sqlite3, "connect", refuse("sqlite3.connect"))
        guard.setattr(builtins, "open", guarded_open)
        guard.setattr(io, "open", guarded_open)
        for module, name in _FORBIDDEN:
            guard.setattr(module, name, refuse(f"{module.__name__}.{name}"))
        result = bk.observe(inventory, role, now=NOW)
    assert _tree(root) == before
    return result


def _file(path: Path, content: bytes = b"artifact") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _snap(directory: Path, stem: str, stamp: str, tag: str = "manual", version: str = "v13") -> Path:
    return _file(directory / f"{stem}.{stamp}.{version}.{tag}{snapshot.SNAPSHOT_SUFFIX}")


def _kinds(result) -> dict:
    return {loc.kind: loc for loc in result.locations}


class TestEvidence:
    def test_present_artifacts_are_counted_by_kind_with_time_age_scope_and_unverified_integrity(self, lane):
        role_dir = lane.state / "registry"
        snaps = role_dir / "snapshots"
        _snap(snaps, "registry", "20261128T120000Z", "manual")
        newest = _snap(snaps, "registry", "20261129T060000Z", "auto")
        _file(snaps / "governance.20261129T060000Z.v7.manual.snapshot.db")      # another stem
        _file(snaps / "notes.txt")
        _file(role_dir / "backups" / "registry_20261129_070000_pre_delete_x.json", b"{}")
        _file(role_dir / "backups" / "other.json", b"{}")

        result = read_only(lane.code, observed(lane, "lane_1"), "registry")

        assert (result.policy, result.declarations) == (bk.BackupPolicy.NOT_DECLARED, bk.DECLARATIONS)
        assert (result.environment_id, result.generation_id, result.restore_evidence) == ("lane_1", None,
                                                                                         "none recorded")
        located = _kinds(result)
        full, partial = located[bk.ArtifactKind.DATABASE_SNAPSHOT], located[bk.ArtifactKind.PARTIAL_EXPORT]
        assert (full.state, full.count, full.unrecognized) == (bk.LocationState.PRESENT, 2, 2)
        assert full.newest_time == "2026-11-29T06:00:00+00:00" and full.newest_age_s == 6 * 3600
        assert [a.name for a in full.artifacts] == [newest.name, "registry.20261128T120000Z.v13.manual.snapshot.db"]
        assert {(a.label, a.schema_version, a.integrity, a.integrity_source) for a in full.artifacts} == {
            ("auto", 13, bk.Integrity.UNVERIFIED, None), ("manual", 13, bk.Integrity.UNVERIFIED, None)}
        assert full.artifacts[0].path == "registry/snapshots/" + newest.name and "whole" in full.scope
        assert (partial.state, partial.count, partial.unrecognized) == (bk.LocationState.PRESENT, 1, 1)
        assert partial.artifacts[0].label == "pre_delete_x" and partial.scope.startswith("partial")
        assert partial.newest_age_s == 5 * 3600
        assert result.receipts.state == "not_applicable" and result.foreign == ()

    @pytest.mark.parametrize("arrange, state", [
        (lambda d: None, bk.LocationState.ABSENT),
        (lambda d: d.mkdir(), bk.LocationState.EMPTY),
    ], ids=["absent", "empty"])
    def test_a_missing_artifact_is_no_deviation(self, lane, arrange, state):
        arrange(lane.state / "governance" / "snapshots")

        result = read_only(lane.code, observed(lane, "lane_1"), "governance")

        (only,) = result.locations
        assert (only.kind, only.state, only.count, only.newest_time) == (bk.ArtifactKind.DATABASE_SNAPSHOT, state, 0,
                                                                         None)
        assert result.policy is bk.BackupPolicy.NOT_DECLARED

    def test_a_partial_store_reports_its_uncovered_adjunct(self, lane):
        _file(lane.state / "access" / db_registry.ACCESS_PAYLOAD_DIR_NAME / "p1.bin")

        result = read_only(lane.code, observed(lane, "lane_1"), "access")

        assert len(result.adjuncts_not_covered) == 1
        assert result.adjuncts_not_covered[0].startswith(db_registry.ACCESS_PAYLOAD_DIR_NAME)
        assert [loc.kind for loc in result.locations] == [bk.ArtifactKind.DATABASE_SNAPSHOT]

    def test_a_location_reached_through_a_link_is_foreign_and_not_counted(self, lane, tmp_path):
        elsewhere = tmp_path / "elsewhere"
        _snap(elsewhere, "registry", "20261129T060000Z")
        (lane.state / "registry" / "snapshots").rmdir()        # the lane fixture's empty directory
        _junction(lane.state / "registry" / "snapshots", elsewhere)

        result = read_only(lane.code, observed(lane, "lane_1"), "registry")

        full = _kinds(result)[bk.ArtifactKind.DATABASE_SNAPSHOT]
        assert (full.state, full.count, full.artifacts) == (bk.LocationState.FOREIGN, 0, ())
        assert [f.path for f in result.foreign] == [str(lane.state / "registry" / "snapshots")]


def _receipt(prod: Path, name: str, snapshots: list, *, prod_root: Path | None = None, version: int = 1) -> Path:
    return _file(prod / "release-ops" / f"{name}.json", json.dumps({
        "receipt_version": version, "attempt_id": name, "tag": "v9", "commit": COMMIT,
        "prod_root": str(prod_root or prod), "phase": "DONE", "snapshots": snapshots, "rehearsals": []}).encode())


class TestProduction:
    def test_a_receipt_records_integrity_and_a_generation_is_not_a_backup(self, production):
        own = production.state / "generations" / "v9" / "registry" / "snapshots"
        recorded = _snap(own, "registry", "20261129T060000Z")
        plain = _snap(own, "registry", "20261128T060000Z")
        old = production.state / "generations" / "v8"
        _file(old / "registry" / "registry.db")
        outgoing = _snap(old / "registry" / "snapshots", "registry", "20261129T050000Z")
        _file(old / "generation.json", json.dumps({"state": "COMPLETE"}).encode())
        _receipt(production.prod, "20261129T055900Z-v9-aaaa", [
            {"db": "registry", "path": str(recorded), "integrity": "ok", "bytes": 8, "sha256": "a" * 64,
             "at": "2026-11-29T06:00:01Z"},
            {"db": "registry", "path": str(outgoing), "integrity": "ok", "bytes": 8, "sha256": "b" * 64,
             "at": "2026-11-29T05:00:01Z"},
            {"db": "registry", "path": str(own / "registry.20261127T000000Z.v13.manual.snapshot.db"),
             "integrity": "ok", "bytes": 8, "sha256": "c" * 64, "at": "2026-11-27T00:00:01Z"}])
        _receipt(production.prod, "20261128T000000Z-other", [], prod_root=production.prod.parent / "elsewhere")

        result = read_only(production.prod.parent, observed(production, "production"), "registry")

        full = _kinds(result)[bk.ArtifactKind.DATABASE_SNAPSHOT]
        assert full.count == 2 and full.path == "registry/snapshots"
        integrity = {a.name: (a.integrity, a.integrity_source) for a in full.artifacts}
        assert integrity[plain.name] == (bk.Integrity.UNVERIFIED, None)
        assert integrity[recorded.name][0] is bk.Integrity.RECORDED_OK
        assert "integrity=ok" in integrity[recorded.name][1] and "a" * 64 in integrity[recorded.name][1]
        # The retained generation is reported apart and holds a store, but nothing of it is counted.
        assert [(g.generation_id, g.record_state, g.holds_store) for g in result.retained_generations] == [
            ("v8", "COMPLETE", True)]
        reasons = {f.path: f.reason for f in result.foreign}
        assert "another generation" in reasons[str(outgoing)]
        assert "another ProdRoot" in reasons[str(production.prod / "release-ops" / "20261128T000000Z-other.json")]
        assert result.receipts.state == "read" and result.receipts.read == 2
        assert result.receipts.recorded_missing == ("registry/snapshots/registry.20261127T000000Z.v13.manual"
                                                    ".snapshot.db",)
        assert result.generation_id == "v9" and result.policy is bk.BackupPolicy.NOT_DECLARED

    @pytest.mark.parametrize("receipt, integrity", [
        ("not json", bk.Integrity.UNKNOWN),                                   # unreadable: proof unavailable
        ({"integrity": "ok"}, bk.Integrity.UNKNOWN),                          # malformed record (no sha256)
        ({"integrity": "failed: page 3", "sha256": "d" * 64}, bk.Integrity.RECORDED_NOT_OK),
    ], ids=["unreadable-receipt", "malformed-record", "recorded-not-ok"])
    def test_unavailable_or_failed_proof_is_never_unverified(self, production, receipt, integrity):
        snap = _snap(production.state / "generations" / "v9" / "governance" / "snapshots", "governance",
                     "20261129T060000Z", version="v7")
        if receipt == "not json":
            _file(production.prod / "release-ops" / "20261129T055900Z-v9-bbbb.json", b"{not json")
        else:
            _receipt(production.prod, "20261129T055900Z-v9-bbbb",
                     [dict(receipt, db="governance", path=str(snap), at="2026-11-29T06:00:01Z")])

        result = read_only(production.prod.parent, observed(production, "production"), "governance")

        (artifact,) = _kinds(result)[bk.ArtifactKind.DATABASE_SNAPSHOT].artifacts
        assert artifact.integrity is integrity

    def test_cutover_and_thaw_records_beside_the_receipts_are_no_receipts(self, production):
        """release-ops also holds the release tools' cut-over and thaw records
        (every adoption and standalone cut-over writes one). Failure mechanism:
        read as receipts they fail the receipt_version check, and the receipt
        evidence of a healthy ProdRoot reports itself partly unreadable."""
        _receipt(production.prod, "20261129T055900Z-v9-cccc", [])
        for name in ("cutover-20261129T060000Z-activate-0a1b2c3d", "thaw-20261129T061000Z-thaw-0a1b2c3d"):
            _file(production.prod / "release-ops" / f"{name}.json",
                  json.dumps({"record_id": name, "operation": "activate", "outcome": "CONFIRMED"}).encode())

        result = read_only(production.prod.parent, observed(production, "production"), "registry")

        assert (result.receipts.state, result.receipts.read, result.receipts.problems) == ("read", 1, ())

    def test_a_changed_binding_reads_nothing(self, production):
        inventory = observed(production, "production")
        record = production.prod / "release-ops" / "generation-frozen" / "v9.json"
        _file(record, b"{}")

        result = read_only(production.prod.parent, inventory, "registry")

        assert result.locations == () and result.detail.startswith("binding changed")


class TestHealthAndCycle:
    def test_health_is_reachable_and_readable_from_the_inventory_and_the_acquisition(self, stores):
        assert checked(stores, "registry").health == conf.StoreHealth(True, True, "read")
        stores.stores["access"].write_bytes(b"not a database " * 64)
        assert checked(stores, "access").health.readable is False
        stores.stores["governance"].unlink()
        inventory = observed(stores, "lane_1")
        missing = conf.check_store(inventory, "governance")
        assert (missing.health.reachable, missing.health.readable) == (False, None)
        assert missing.backup is not None and missing.backup.policy is bk.BackupPolicy.NOT_DECLARED

    def test_an_owner_starts_writes_checkpoints_and_closes_after_an_acquisition(self, stores, tmp_path):
        """The cycle behind the 0-byte -wal ruling: a store read at rest by the
        collector, then used by an owner (persistence connect_write, per-operation), ends equal
        to a control store that saw the same writes without the acquisition, sidecar-free."""
        store = stores.stores["assessment"]
        control = tmp_path / "control" / store.name
        control.parent.mkdir()
        shutil.copyfile(store, control)

        assert checked(stores, "assessment").conformity is conf.Conformity.CONFORMING
        assert {s: os.path.getsize(str(store) + s) for s in ("-wal", "-shm")} == {"-wal": 0, "-shm": 32768}

        for path in (store, control):
            for n in range(20):
                with closing(connect_write(path)) as owner:
                    owner.execute("BEGIN IMMEDIATE")
                    owner.execute("INSERT INTO instrument_snapshots (snapshot_id, payload_json) VALUES (?, ?)",
                                  (f"sha256:{n:064d}", "{}"))
                    owner.execute("COMMIT")
            with closing(connect_write(path)) as owner:
                assert tuple(owner.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone())[0] == 0
        assert not any(os.path.exists(str(store) + s) for s in _SIDECARS)
        assert compare_stores(control, store)["verdict"] == "PASS"
