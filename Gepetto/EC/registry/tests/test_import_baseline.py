# ---
# Header_Standard: "V1.4"
# Title: "Baseline Import Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_import_baseline.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the registry baseline restore: roundtrip fidelity, timestamp synthesis, and the pre-restore guards (BL-054 AP-1d)."
# DocID: "b1c2d3e4f5a6789012345678901bcd11"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["Gepetto.EC.Registry", "Gepetto.Persistence"]
# ---
"""
Tests for ``cmd_import_baseline`` (BL-054 AP-1d).

Roundtrip fidelity is asserted on the **public payload** only: import
synthesizes ``last_updated``/``registered_at`` with ``now()``, so the full DB
state is intentionally NOT identical before vs after. Since those columns are
runtime-never-seed they never appear in the baseline, so a re-export must
equal the original export at the ``tables`` level. Timestamps are checked
separately (timezone-aware, within the import window).

Pre-restore guards each refuse (exit 1) before any write: envelope/format,
non-public columns, unknown tables, missing table, live L0 identity, and
exact schema-version match.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from Gepetto.EC.registry.cli import _MANIFEST_PATH, cmd_import_baseline
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.persistence.baseline import export_baseline
from Gepetto.persistence.classification import load_manifest
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy

MANIFEST = load_manifest(_MANIFEST_PATH)
POLICY = load_resilience_policy().policy
PUBLIC = frozenset({"seedable-public"})


@pytest.fixture(autouse=True)
def _redirect_backups(tmp_path, monkeypatch):
    """Keep _auto_export off the real EC/registry/data/backups directory."""
    monkeypatch.setattr(
        "Gepetto.EC.registry.tooling._BACKUP_DIR", tmp_path / "backups"
    )


def _inst(i: int) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id="internal",
        model_display_name=f"Display {i}",
        worker_status="supported",
    )


def _prepared_db(tmp_path: Path, *, name: str = "registry.db",
                 role: str = "registry", owner: str = "EC",
                 n_rows: int = 2) -> Path:
    db = tmp_path / name
    apply_registry_migrations(db)
    with RegistryStore(db) as store:
        for i in range(n_rows):
            store.add_instance(_inst(i))
    stamp_identity(db, db_role=role, schema_owner=owner)
    return db


def _export(db: Path) -> dict:
    return export_baseline(db, MANIFEST, POLICY, classes=PUBLIC)


def _write(tmp_path: Path, data: dict, name: str = "baseline.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def _ns(db: Path, src: Path) -> argparse.Namespace:
    return argparse.Namespace(db=db, source=src)


# ==========================================================================
# Roundtrip
# ==========================================================================


class TestRoundtrip:
    def test_public_payload_survives(self, tmp_path):
        db = _prepared_db(tmp_path)
        base1 = _export(db)
        src = _write(tmp_path, base1)
        rc = cmd_import_baseline(_ns(db, src))
        assert rc == 0
        base2 = _export(db)
        # Public payload identical; envelope timestamps may differ.
        assert base1["tables"] == base2["tables"]

    def test_pre_restore_backup_written(self, tmp_path):
        db = _prepared_db(tmp_path)
        src = _write(tmp_path, _export(db))
        cmd_import_baseline(_ns(db, src))
        backups = list(
            (tmp_path / "backups").glob("*pre_restore_baseline*.json")
        )
        assert backups  # fail-closed pre-backup ran before the clear

    def test_timestamps_synthesized_approx_now(self, tmp_path):
        db = _prepared_db(tmp_path, n_rows=1)
        src = _write(tmp_path, _export(db))
        before = datetime.now(timezone.utc)
        cmd_import_baseline(_ns(db, src))
        after = datetime.now(timezone.utc)
        with RegistryStore(db) as store:
            inst = store.list_instances()[0]
        ts = datetime.fromisoformat(inst.last_updated)
        assert ts.tzinfo is not None                 # timezone-aware
        assert before <= ts <= after                 # within the import window
        assert inst.last_updated == inst.registered_at  # one value per run


# ==========================================================================
# Pre-restore guards
# ==========================================================================


class TestGuards:
    def test_wrong_db_role_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        base["db_role"] = "governance"
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_wrong_schema_owner_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        base["schema_owner"] = "MK"
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_non_public_column_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        base["tables"]["runtime_instances"]["columns"].append("runtime_status")
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_unknown_table_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        base["tables"]["ghosts"] = {"columns": [], "rows": []}
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_missing_runtime_instances_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        del base["tables"]["runtime_instances"]
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_version_mismatch_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        base = _export(db)
        base["schema_version"] = 999
        assert cmd_import_baseline(_ns(db, _write(tmp_path, base))) == 1

    def test_identity_mismatch_refused(self, tmp_path):
        # Export from a correctly-stamped DB, import into a wrong-stamped one.
        db_ok = _prepared_db(tmp_path, name="ok.db")
        base = _export(db_ok)
        db_wrong = _prepared_db(
            tmp_path, name="wrong.db", role="governance", owner="MK", n_rows=0
        )
        src = _write(tmp_path, base)
        assert cmd_import_baseline(_ns(db_wrong, src)) == 1

    def test_missing_source_refused(self, tmp_path):
        db = _prepared_db(tmp_path)
        assert cmd_import_baseline(_ns(db, tmp_path / "nope.json")) == 1
