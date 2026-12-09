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

AP-2b adds the write-surface guard: a restore cannot inject rows that bypass
validation (the validated batch import precedes the clear, so a bad row leaves
the DB untouched). That the export reads live state is persistence's contract
and tested there.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from os_organism.EC.registry import cli as cli_mod
from os_organism.EC.registry.cli import _MANIFEST_PATH, cmd_import_baseline
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.persistence.baseline import export_baseline
from os_organism.persistence.classification import load_manifest
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.resilience_policy import load_resilience_policy

pytestmark = pytest.mark.os_organism_proof("persistence.managed_database_lifecycle.wiring.registry")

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


@pytest.fixture(scope="module")
def registry_template(tmp_path_factory):
    """The head schema, migrated once for this module and copied per test."""
    template = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(template)
    pristine = template.read_bytes()
    yield template
    assert template.read_bytes() == pristine, "a test wrote to the shared registry template"


@pytest.fixture(autouse=True)
def _migrate_from_template(registry_template, monkeypatch):
    """Every `apply_registry_migrations` in this module copies the template.

    A path that already holds a database still goes through the real runner,
    which keeps the helper's idempotent contract for a second call.
    """
    migrate = apply_registry_migrations

    def copy_or_migrate(db_path):
        db_path = Path(db_path)
        if db_path.exists():
            migrate(db_path)
            return
        sidecars = sorted(p.name for p in registry_template.parent.iterdir() if p != registry_template)
        assert not sidecars, f"registry template has sidecars: {sidecars}"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_template, db_path)

    monkeypatch.setattr(f"{__name__}.apply_registry_migrations", copy_or_migrate)


@pytest.fixture(autouse=True)
def _mk_double(monkeypatch):
    monkeypatch.setattr(cli_mod, "MKStore", lambda _path: _AnyActiveClient())


# Roundtrip


class TestRoundtrip:
    def test_public_payload_survives(self, tmp_path):
        db = _prepared_db(tmp_path)
        base1 = _export(db)
        src = _write(tmp_path, base1)
        before = datetime.now(timezone.utc)
        rc = cmd_import_baseline(_ns(db, src))
        after = datetime.now(timezone.utc)
        assert rc == 0
        base2 = _export(db)
        # Public payload identical; envelope timestamps may differ.
        assert base1["tables"] == base2["tables"]
        # The runtime-never-seed timestamps are synthesized: timezone-aware,
        # within the import window, one value per run.
        with RegistryStore(db) as store:
            for inst in store.list_instances():
                ts = datetime.fromisoformat(inst.last_updated)
                assert ts.tzinfo is not None
                assert before <= ts <= after
                assert inst.last_updated == inst.registered_at

    def test_pre_restore_backup_written(self, tmp_path):
        db = _prepared_db(tmp_path)
        src = _write(tmp_path, _export(db))
        cmd_import_baseline(_ns(db, src))
        backups = list(
            (tmp_path / "backups").glob("*pre_restore_baseline*.json")
        )
        assert backups  # fail-closed pre-backup ran before the clear


# Pre-restore guards


@pytest.mark.os_organism_proof("cross.persistence_library_surface.wiring.registry")
class TestGuards:
    @pytest.mark.parametrize("case", [
        "db_role", "schema_owner", "non_public_column", "unknown_table",
        "missing_runtime_instances", "schema_version", "identity", "missing_source",
    ])
    def test_a_bad_baseline_is_refused_before_any_write(self, tmp_path, case):
        db = _prepared_db(tmp_path)
        base = _export(db)
        target = db
        if case == "db_role":
            base["db_role"] = "governance"
        elif case == "schema_owner":
            base["schema_owner"] = "MK"
        elif case == "non_public_column":
            base["tables"]["runtime_instances"]["columns"].append("runtime_status")
        elif case == "unknown_table":
            base["tables"]["ghosts"] = {"columns": [], "rows": []}
        elif case == "missing_runtime_instances":
            del base["tables"]["runtime_instances"]
        elif case == "schema_version":
            base["schema_version"] = 999
        elif case == "identity":
            # Export from a correctly-stamped DB, import into a wrong-stamped one.
            target = _prepared_db(tmp_path, name="wrong.db", role="governance", owner="MK", n_rows=0)
        src = tmp_path / "nope.json" if case == "missing_source" else _write(tmp_path, base)
        with RegistryStore(target) as store:
            before = store.list_instances()
        assert cmd_import_baseline(_ns(target, src)) == 1
        with RegistryStore(target) as store:
            assert store.list_instances() == before


# Write-surface guard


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
