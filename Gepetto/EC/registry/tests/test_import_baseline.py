"""
Tests for ``cmd_import_baseline``.

Roundtrip fidelity is asserted on the **public payload** only: import
synthesizes ``last_updated``/``registered_at`` with ``now()``, so the full DB
state is intentionally NOT identical before vs after. Since those columns are
runtime-never-seed they never appear in the baseline, so a re-export must
equal the original export at the ``tables`` level. Timestamps are checked
separately (timezone-aware, within the import window).

Pre-restore guards each refuse (exit 1) before any write: envelope/format,
non-public columns, unknown tables, missing table, live L0 identity, and
exact schema-version match.

AP-2b adds the write-surface guard + seed-refresh contract: a restore cannot
inject rows that bypass validation (the validated batch import precedes the
clear, so a bad row leaves the DB untouched), and the export reads live
state so it reflects writes made through the raw store too.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from Gepetto.EC.registry import cli as cli_mod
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


class _AnyActiveClient:
    """MK read-double: every client_id exists and is active.

    BL-050 AP-3 WO-3-B1b wired the productive CLI write composition to
    MKStore (R20), and `import-baseline` is one of those writes. Without a
    double this suite would open the operator's real governance.db and
    require its rows to name a client that happens to be provisioned
    there -- a live-state dependency in a suite that is otherwise entirely
    tmp_path-hermetic, and one that would fail on a fresh checkout.

    The FK rule itself is not left untested by this: accept and reject are
    pinned in test_tooling_client_fk.py against the real Client shape. What
    this double buys is that a baseline-payload test fails for a
    baseline-payload reason.
    """

    class _Client:
        status = "active"

    def get_client(self, client_id: str):
        return self._Client()


@pytest.fixture(autouse=True)
def _mk_double(monkeypatch):
    monkeypatch.setattr(cli_mod, "MKStore", lambda _path: _AnyActiveClient())


# Roundtrip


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


# Pre-restore guards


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


# Write-surface guard + seed-refresh contract


class TestWriteSurfaceGuard:
    """A restore must not inject rows that bypass validation.

    cmd_import_baseline restores only via the validated tooling import, which
    validates the whole batch (InstanceWriteModel + cross-DB FK) before any
    clear. A baseline row that passes the envelope guard but violates a field
    invariant is rejected with no partial write.
    """

    def test_invalid_row_rejected_no_partial_write(self, tmp_path):
        db = _prepared_db(tmp_path, n_rows=2)
        base = _export(db)
        # Tamper a seedable-public value: passes the envelope/column guard,
        # fails InstanceWriteModel inside the validated import.
        base["tables"]["runtime_instances"]["rows"][0]["worker_status"] = "bogus"
        rc = cmd_import_baseline(_ns(db, _write(tmp_path, base)))
        assert rc == 1
        # Batch validation precedes the clear -> the original rows survive.
        with RegistryStore(db) as store:
            assert store.count_instances() == 2

    def test_duplicate_profile_id_refused_no_partial_write(self, tmp_path):
        """F168-18: a baseline naming one profile twice used to clear the
        table and die on the primary key at the second copy."""
        db = _prepared_db(tmp_path, n_rows=2)
        base = _export(db)
        rows = base["tables"]["runtime_instances"]["rows"]
        rows.append(dict(rows[0]))
        with RegistryStore(db) as store:
            before = store.list_instances()

        rc = cmd_import_baseline(_ns(db, _write(tmp_path, base)))

        assert rc == 1
        with RegistryStore(db) as store:
            assert store.list_instances() == before
        # restore_baseline_into's own gate ran; the import refused before its.
        assert list((tmp_path / "backups").glob("*pre_restore_baseline*"))
        assert not list((tmp_path / "backups").glob("*pre_import*"))

    def test_failed_pre_import_backup_refused_no_partial_write(
        self, tmp_path, monkeypatch
    ):
        """The restore's own backup succeeds, the import's pre_import one
        fails: the clearing import is fail-closed on it as well."""
        db = _prepared_db(tmp_path, n_rows=2)
        src = _write(tmp_path, _export(db))
        with RegistryStore(db) as store:
            before = store.list_instances()
        # The tooling module, reached through the CLI that composes it.
        tooling_mod = sys.modules[cli_mod.RegistryTooling.__module__]
        real_export = tooling_mod._auto_export

        def no_pre_import(store, operation, **kwargs):
            if operation == "pre_import":
                return None
            return real_export(store, operation, **kwargs)

        monkeypatch.setattr(tooling_mod, "_auto_export", no_pre_import)

        assert cmd_import_baseline(_ns(db, src)) == 1
        with RegistryStore(db) as store:
            assert store.list_instances() == before


class TestSeedRefreshContract:
    """The git seed is operator-refreshed via export-baseline (a live read).

    export-baseline reads live state, so a row written via the raw
    RegistryStore (the S2 bypass path, not RegistryTooling) is captured at the
    next refresh. Nothing auto-refreshes the seed; closing the raw-store
    bypass entirely is a separate BL.
    """

    def test_reexport_tracks_live_mutation_via_raw_store(self, tmp_path):
        db = _prepared_db(tmp_path, n_rows=1)
        before = {
            r["runtime_profile_id"]
            for r in _export(db)["tables"]["runtime_instances"]["rows"]
        }
        with RegistryStore(db) as store:  # raw write, bypasses tooling
            store.add_instance(_inst(9))
        after = {
            r["runtime_profile_id"]
            for r in _export(db)["tables"]["runtime_instances"]["rows"]
        }
        assert "vllm-test-9" not in before
        assert "vllm-test-9" in after
