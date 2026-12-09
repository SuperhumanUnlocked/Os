from __future__ import annotations

import dataclasses
import json
import shutil
import sqlite3
from argparse import Namespace
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from os_organism.MK.governance.testing import make_test_governance_db
from os_organism.persistence.cli import (
    _baseline_content_equal,
    _prepare_semantic_gate,
    _QuiescenceGuard,
    cmd_export_baseline,
)
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.seed_validation import (
    ExportGateFault,
    GateFault,
    validate_export,
)


def _valid_db(tmp_path, version=1):
    db = tmp_path / "v.db"
    with closing(sqlite3.connect(str(db))) as conn:
        conn.execute("CREATE TABLE _schema_version (version INTEGER)")
        conn.execute("INSERT INTO _schema_version VALUES (?)", (version,))
        conn.commit()
    return db


class _FakeCheck:
    def __init__(self, faults):
        self._faults = faults

    def check(self, ctx):
        return self._faults


class _RaisingCheck:
    def check(self, ctx):
        raise RuntimeError("boom")


def _run(db, **kw):
    return validate_export(db, {}, None, expected_version=1,
                           min_row_fraction=0.8, **kw)


class TestContract:
    def test_semantic_faults_are_appended(self, tmp_path):
        orphan = GateFault(ExportGateFault.CROSS_DB_ORPHAN_REFERENCE, "x")
        faults = _run(_valid_db(tmp_path), semantic_checks=[_FakeCheck([orphan])],
                      semantic_context=None)
        assert orphan in faults

    def test_raising_check_is_fail_closed_unavailable(self, tmp_path):
        faults = _run(_valid_db(tmp_path), semantic_checks=[_RaisingCheck()],
                      semantic_context=None)
        assert any(f.code is ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE
                   for f in faults)

    def test_no_checks_runs_structural_only(self, tmp_path):
        assert _run(_valid_db(tmp_path)) == ()


class TestQuiescenceGuard:
    def test_detects_concurrent_commit(self, tmp_path):
        db = _valid_db(tmp_path)
        guard = _QuiescenceGuard([db])
        with closing(sqlite3.connect(str(db))) as writer:
            writer.execute("INSERT INTO _schema_version VALUES (2)")
            writer.commit()
        assert guard.changed() is True
        guard.close()

    def test_quiet_is_unchanged(self, tmp_path):
        db = _valid_db(tmp_path)
        guard = _QuiescenceGuard([db])
        assert guard.changed() is False
        guard.close()


@pytest.fixture(scope="module")
def governance_template(tmp_path_factory) -> Path:
    """One governance DB per module through the real MK migration + seed chain;
    tests take a byte copy. Safe because the build leaves a single file: the last
    WAL connection folded and removed its sidecars (asserted)."""
    db = make_test_governance_db(tmp_path_factory.mktemp("governance-template"))
    assert not db.with_name(db.name + "-wal").exists() and not db.with_name(db.name + "-shm").exists()
    return db


def _governance_copy(template: Path, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(template, directory / template.name))


@pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.persistence")
@pytest.mark.os_organism_proof("cross.governance_library_surface.non_vacuity")
class TestBindingCompleteness:
    def test_governance_binds_c1_c2_c3(self, tmp_path, governance_template):
        gov = _governance_copy(governance_template, tmp_path)
        reg = tmp_path / "registry.db"
        reg.touch()
        reg_spec = dataclasses.replace(DEFAULT_DB_REGISTRY["registry"], db_path=reg)
        gov_spec = dataclasses.replace(DEFAULT_DB_REGISTRY["governance"], db_path=gov)
        checks, ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
            gov_spec, {"tables": {}}, {"registry": reg_spec, "governance": gov_spec})
        try:
            names = {type(c).__name__ for c in checks}
            assert names == {
                "CrossDbReferenceCheck", "RequiredRowCheck", "ReconstructionDriftCheck"}
            assert ctx.oracle is not None
            assert extra == ()
        finally:
            cleanup()

    def test_governance_missing_registry_counterpart_is_unavailable(self, tmp_path, governance_template):
        gov = _governance_copy(governance_template, tmp_path)
        reg_spec = dataclasses.replace(
            DEFAULT_DB_REGISTRY["registry"], db_path=tmp_path / "absent.db")
        gov_spec = dataclasses.replace(DEFAULT_DB_REGISTRY["governance"], db_path=gov)
        checks, ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
            gov_spec, {"tables": {}}, {"registry": reg_spec, "governance": gov_spec})
        cleanup()
        assert checks == ()
        assert [f.code for f in extra] == [ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE]

    def test_governance_oracle_failure_is_unavailable(self, tmp_path, governance_template, monkeypatch):
        gov = _governance_copy(governance_template, tmp_path)
        reg = tmp_path / "registry.db"
        reg.touch()
        reg_spec = dataclasses.replace(DEFAULT_DB_REGISTRY["registry"], db_path=reg)
        gov_spec = dataclasses.replace(DEFAULT_DB_REGISTRY["governance"], db_path=gov)

        def boom(*a, **k):
            raise RuntimeError("no topology")

        monkeypatch.setattr(
            "os_organism.MK.governance.reconstruction_oracle.build_reconstruction_oracle",
            boom)
        checks, ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
            gov_spec, {"tables": {}}, {"registry": reg_spec, "governance": gov_spec})
        cleanup()
        assert checks == ()
        assert [f.code for f in extra] == [
            ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE]

    def test_registry_binds_c1_with_oracle(self, tmp_path):
        reg_spec = dataclasses.replace(
            DEFAULT_DB_REGISTRY["registry"], db_path=tmp_path / "registry.db")
        checks, ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
            reg_spec, {"tables": {}}, DEFAULT_DB_REGISTRY)
        try:
            assert {type(c).__name__ for c in checks} == {"CrossDbReferenceCheck"}
            assert ctx.oracle is not None
            assert extra == ()
        finally:
            cleanup()

    def test_access_binds_nothing(self, tmp_path):
        acc_spec = dataclasses.replace(
            DEFAULT_DB_REGISTRY["access"], db_path=tmp_path / "access.db")
        checks, ctx, guard_paths, cleanup, extra = _prepare_semantic_gate(
            acc_spec, {"tables": {}}, DEFAULT_DB_REGISTRY)
        cleanup()
        assert checks == () and extra == ()


class TestGovernanceExportEndToEnd:
    def _registry_stub(self, tmp_path, client_id):
        db = tmp_path / "registry.db"
        with closing(sqlite3.connect(str(db))) as conn:
            conn.execute("CREATE TABLE runtime_instances "
                         "(runtime_profile_id TEXT PRIMARY KEY, client_id TEXT)")
            conn.execute("INSERT INTO runtime_instances VALUES ('vllm-a', ?)", (client_id,))
            conn.commit()
        return db

    def _registry_dict(self, tmp_path, ref_client):
        # The governance candidate IS a reconstruction, so C3 is clean and the
        # end-to-end isolates C1 (the gate builds its oracle the same way).
        workdir = tmp_path / "gov"
        workdir.mkdir()
        gov = build_reconstruction_oracle(workdir).db_path
        stamp_identity(gov, db_role="governance", schema_owner="MK")
        gov_spec = dataclasses.replace(
            DEFAULT_DB_REGISTRY["governance"], db_path=gov,
            baseline_path=tmp_path / "gov_baseline.json")
        reg_spec = dataclasses.replace(
            DEFAULT_DB_REGISTRY["registry"],
            db_path=self._registry_stub(tmp_path, ref_client))
        return {"governance": gov_spec, "registry": reg_spec}, gov_spec

    def test_orphan_ref_blocks_and_writes_nothing(self, tmp_path, capsys):
        # Live registry references external_9, absent from the reconstruction
        # roster -> C1 orphan blocks the export; no baseline written.
        registry, gov_spec = self._registry_dict(tmp_path, "external_9")
        rc = cmd_export_baseline(
            Namespace(db="governance", force_min_row_shrink=False), registry)
        assert rc == 1
        assert not gov_spec.baseline_path.exists()
        assert "cross_db_orphan_reference" in capsys.readouterr().err

    def test_clean_candidate_passes(self, tmp_path):
        # Registry references internal_0 (always reconstructed) -> gate passes.
        registry, gov_spec = self._registry_dict(tmp_path, "internal_0")
        rc = cmd_export_baseline(
            Namespace(db="governance", force_min_row_shrink=False), registry)
        assert rc == 0
        assert gov_spec.baseline_path.exists()

    def test_governance_still_selects_seedable_public(self, tmp_path):
        # Governance stays curated content and keeps exporting through the
        # generic path; a reclassification elsewhere must not sweep it.
        registry, gov_spec = self._registry_dict(tmp_path, "internal_0")
        rc = cmd_export_baseline(
            Namespace(db="governance", force_min_row_shrink=False), registry)
        assert rc == 0
        data = json.loads(gov_spec.baseline_path.read_text(encoding="utf-8"))
        assert data["classes"] == ["seedable-public"]
        assert data["tables"]


class TestBaselineWriteSkip:
    @pytest.mark.tier_b
    @pytest.mark.parametrize(("new", "existing", "equal"), [
        pytest.param({"exported_at": "T1", "tables": {"c": {"rows": [1]}}},
                     {"exported_at": "T2", "tables": {"c": {"rows": [1]}}}, True, id="exported_at-ignored"),
        pytest.param({"exported_at": "T1", "tables": {"c": {"rows": [1]}}},
                     {"exported_at": "T1", "tables": {"c": {"rows": [2]}}}, False, id="rows-differ"),
        pytest.param({"tables": {}}, None, False, id="no-existing-file"),
    ])
    def test_content_equality_ignores_only_the_timestamp(self, new, existing, equal):
        assert _baseline_content_equal(new, existing) is equal

    def test_a_baseline_is_written_kept_and_rewritten_by_content(self, tmp_path, capsys):
        e2e = TestGovernanceExportEndToEnd()
        registry, gov_spec = e2e._registry_dict(tmp_path, "internal_0")
        args = Namespace(db="governance", force_min_row_shrink=False)

        assert cmd_export_baseline(args, registry) == 0          # absent -> written
        first = gov_spec.baseline_path.read_bytes()
        capsys.readouterr()

        assert cmd_export_baseline(args, registry) == 0          # unchanged -> kept
        assert gov_spec.baseline_path.read_bytes() == first
        assert "unchanged" in capsys.readouterr().out

        stale = json.loads(gov_spec.baseline_path.read_text())
        stale["tables"]["clients"]["rows"][0]["status"] = "STALE"
        gov_spec.baseline_path.write_text(json.dumps(stale))
        assert cmd_export_baseline(args, registry) == 0          # changed -> rewritten
        assert "STALE" not in gov_spec.baseline_path.read_text()
