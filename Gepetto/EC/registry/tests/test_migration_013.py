"""Migration 013: the dead `capabilities` column leaves the schema (F157-05).

BL-157 AP-3B (F152-15) made `worker_capable` the one worker-eligibility fact;
from then on nothing read the four flags in `capabilities`. A retained column
with no reader is a worse contract than an absent one -- `tools: true` reads
like a worker grant and grants nothing -- so 013 drops it, as 011 and 012
dropped theirs.

What is claimed here:

  * the column is gone, exactly it, and the surrounding data is intact;
  * every surface that describes a row agrees -- live table, `RuntimeInstance`,
    `_INSTANCE_COLUMNS`, the updatable set, the intake allowlist, the backup
    DTO, the classification manifest and the committed seed;
  * a production-shaped database comes through with every surviving value,
    every `profile_revision` and the generated client bundle unchanged;
  * the migration runs once through the persistence migrate CLI (pre-migration
    snapshot first) and a second run is a no-op;
  * a pre-013 JSON export is refused by name;
  * a v12 database under v13 code is classified, not silently used: the
    launcher's `preflight` reports schema drift with the operator `migrate up`
    command and refuses to boot, and changes nothing.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import fields, replace
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.registry.cli import _RETIRED_COLUMNS, cmd_import
from Gepetto.EC.registry.generator import generate_client_release
from Gepetto.EC.registry.intake import JSON_OBJECT_COLUMNS
from Gepetto.EC.registry.launch_schema import (
    INTAKE_WRITABLE_COLUMNS,
    profile_revision,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import (
    _INSTANCE_COLUMNS,
    _UPDATABLE_INSTANCE_FIELDS,
    RegistryStore,
)
from Gepetto.EC.registry.test_support import _MIGRATIONS_DIR
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db
from Gepetto.persistence.cli import main as persistence_main
from Gepetto.persistence.db_registry import DbSpec, expected_version
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.runner import MigrationRunner

TS = "2026-10-06T00:00:00+00:00"
_REGISTRY = Path(__file__).resolve().parent.parent
_RETIRED = "capabilities"

#: The four flags the 2026-10-06 census found on the productive rows.
#: `tools` equals `worker_capable` on every row; `json_mode` was true on two.
_JSON_MODE_TRUE = {"vllm-nemotron-nano30b", "vllm-qwen32b-fp4"}


def _census_flags(profile_id: str, worker_capable: bool) -> str:
    return json.dumps({
        "openai_chat": True,
        "openai_models": True,
        "tools": bool(worker_capable),
        "json_mode": profile_id in _JSON_MODE_TRUE,
    })


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def db_at_012(tmp_path):
    """The schema immediately before this migration."""
    db = tmp_path / "registry_012.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
    return db


@pytest.fixture
def db_at_013(tmp_path):
    """The schema immediately after this migration and nothing later."""
    db = tmp_path / "registry_013.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=13)
    return db


@pytest.fixture
def migrated_db(tmp_path):
    """Every migration applied -- the current schema."""
    db = tmp_path / "registry_head.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
    return db


def _columns(db_path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(runtime_instances)")}
    finally:
        conn.close()


def _version(db_path) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()[0]
    finally:
        conn.close()


# =====================================================================
# The column
# =====================================================================

class TestTheColumnIsGone:

    def test_it_was_there_at_012(self, db_at_012):
        """Non-vacuity: a migration that dropped nothing would pass the rest."""
        assert _RETIRED in _columns(db_at_012)

    def test_it_is_gone_after_013(self, migrated_db):
        assert _RETIRED not in _columns(migrated_db)

    def test_column_count_is_fifty_four(self, db_at_013):
        assert len(_columns(db_at_013)) == 54

    def test_exactly_this_column_was_removed(self, db_at_012, db_at_013):
        assert _columns(db_at_012) - _columns(db_at_013) == {_RETIRED}
        assert _columns(db_at_013) - _columns(db_at_012) == set()

    def test_no_index_or_view_references_it(self, migrated_db):
        conn = sqlite3.connect(str(migrated_db))
        try:
            rows = conn.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE tbl_name = 'runtime_instances' AND sql IS NOT NULL"
            ).fetchall()
        finally:
            conn.close()
        assert not [name for name, sql in rows
                    if name != "runtime_instances" and _RETIRED in sql]
        table_sql = next(sql for name, sql in rows if name == "runtime_instances")
        assert _RETIRED not in table_sql


# =====================================================================
# The data
# =====================================================================

class TestDataSurvivesTheDrop:

    def test_surrounding_values_are_not_shifted(self, tmp_path):
        """A row written at 012 -- flags and all -- reads back intact at 013."""
        db = tmp_path / "carry.db"
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
        conn = sqlite3.connect(str(db))
        try:
            conn.execute(
                "INSERT INTO runtime_instances "
                "(runtime_profile_id, model_id, runtime, device, last_updated,"
                " registered_at, client_id, start_script, stop_script,"
                " capabilities, warmup_prompt, worker_capable, context_ui_max)"
                " VALUES ('vllm-legacy', 'nvidia/X', 'vllm', 'spark', ?, ?,"
                "         'internal_2', 'a_start.sh', 'vllm_stop.sh', ?, 'Hey',"
                "         1, 40960)",
                (TS, TS, _census_flags("vllm-legacy", True)),
            )
            conn.commit()
        finally:
            conn.close()

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        store = RegistryStore(db)
        try:
            got = store.get_instance("vllm-legacy")
        finally:
            store.close()
        assert got is not None
        # The neighbours on both sides of the dropped column in table order.
        assert got.stop_script == "vllm_stop.sh"
        assert got.warmup_prompt == "Hey"
        assert got.worker_capable is True
        assert got.context_ui_max == 40960
        assert got.client_id == "internal_2"
        assert got.last_updated == TS

    def test_a_row_round_trips_through_the_store(self, migrated_db):
        store = RegistryStore(migrated_db)
        try:
            store.add_instance(RuntimeInstance(
                runtime_profile_id="vllm-new", model_id="nvidia/Y",
                runtime="vllm", device="spark", last_updated=TS,
                registered_at=TS, client_id="internal_2", worker_capable=True,
            ))
            assert store.get_instance("vllm-new").worker_capable is True
        finally:
            store.close()


# =====================================================================
# The surfaces
# =====================================================================

class TestEverySurfaceAgrees:

    def test_dataclass_matches_the_column_list(self):
        assert {f.name for f in fields(RuntimeInstance)} == set(_INSTANCE_COLUMNS)

    def test_live_schema_matches_the_column_list(self, migrated_db):
        assert _columns(migrated_db) == set(_INSTANCE_COLUMNS)

    def test_the_column_is_absent_from_every_surface(self, migrated_db):
        surfaces = {
            "live schema": _columns(migrated_db),
            "dataclass": {f.name for f in fields(RuntimeInstance)},
            "_INSTANCE_COLUMNS": set(_INSTANCE_COLUMNS),
            "_UPDATABLE_INSTANCE_FIELDS": set(_UPDATABLE_INSTANCE_FIELDS),
            "INTAKE_WRITABLE_COLUMNS": set(INTAKE_WRITABLE_COLUMNS),
            "intake JSON_OBJECT_COLUMNS": set(JSON_OBJECT_COLUMNS),
            "classification manifest": _manifest_columns(),
            "seed baseline columns": _seed_columns(),
            "seed baseline rows": {
                key for row in _seed_rows() for key in row
            },
        }
        still_there = [name for name, cols in surfaces.items() if _RETIRED in cols]
        assert not still_there, (
            f"{_RETIRED} was dropped from the table but survives in: {still_there}"
        )

    def test_no_capability_accessor_survives(self):
        """`capabilities_dict` parsed the flags; with the column gone it has
        nothing to parse and must not linger as a reader-shaped API."""
        assert not hasattr(RuntimeInstance, "capabilities_dict")

    def test_the_backup_dto_does_not_carry_it(self):
        source = (_REGISTRY / "tooling.py").read_text(encoding="utf-8")
        assert f'"{_RETIRED}"' not in source
        assert f"{_RETIRED}:" not in source

    def test_the_seed_declares_the_head_version(self):
        head = MigrationRunner(Path("unused.db"), _MIGRATIONS_DIR).discover_migrations()[-1].version
        assert head == 13
        assert _seed_doc()["schema_version"] == head

    def test_the_seed_rows_match_the_seed_column_list(self):
        width = len(_seed_columns())
        assert all(len(row) == width for row in _seed_rows())


# =====================================================================
# A production-shaped database
# =====================================================================

def _production_shaped_db(tmp_path) -> Path:
    """The committed public baseline at schema 12, flags in census shape.

    Raw SQL, because the point is to write each row as it really was before
    the dataclass lost the field. The locally assigned columns a generatable
    row needs are filled the way test_migration_012 fills them.
    """
    rows = _seed_rows()
    order = sorted(row["runtime_profile_id"] for row in rows)
    db = tmp_path / "production_shaped.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
    conn = sqlite3.connect(str(db))
    try:
        for row in rows:
            profile_id = row["runtime_profile_id"]
            payload = dict(row)
            payload[_RETIRED] = _census_flags(profile_id, row["worker_capable"])
            payload["last_updated"] = TS
            payload["registered_at"] = TS
            payload["container_name"] = profile_id.replace("-", "_")
            payload["port"] = 8001 + order.index(profile_id)
            payload["start_script"] = f"{payload['container_name']}_start.sh"
            payload["stop_script"] = (
                "vllm_stop.sh" if row["runtime"] == "vllm" else "trt_stop.sh"
            )
            conn.execute(
                "INSERT INTO runtime_instances ({}) VALUES ({})".format(
                    ", ".join(payload), ", ".join("?" * len(payload))
                ),
                list(payload.values()),
            )
        conn.commit()
    finally:
        conn.close()
    return db


def _read_all(db_path) -> dict[str, RuntimeInstance]:
    store = RegistryStore(db_path)
    try:
        return {row.runtime_profile_id: row for row in store.list_instances()}
    finally:
        store.close()


class TestTheProductionShapedDatabase:

    def test_every_surviving_value_is_unchanged(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        before = _read_all(db)
        assert len(before) == len(_seed_rows())

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        assert _read_all(db) == before

    def test_the_column_count_goes_fifty_five_to_fifty_four(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        assert len(_columns(db)) == 55
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=13)
        assert len(_columns(db)) == 54

    def test_no_profile_revision_moves(self, tmp_path):
        """`capabilities` was never generator-relevant, so no device may look
        out of date because of this migration."""
        db = _production_shaped_db(tmp_path)
        before = {pid: profile_revision(row) for pid, row in _read_all(db).items()}
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
        after = {pid: profile_revision(row) for pid, row in _read_all(db).items()}
        assert after == before

    def test_the_generated_bundle_is_identical(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        before = generate_client_release(
            list(_read_all(db).values()), tmp_path / "before", dry_run=True
        )
        assert not before.refusals, before.refusals
        assert len(before.generated_profiles) == len(_seed_rows()), "non-vacuity"

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        after = generate_client_release(
            list(_read_all(db).values()), tmp_path / "after", dry_run=True
        )
        assert after.generated_profiles == before.generated_profiles
        assert after.profile_bundle_id == before.profile_bundle_id


# =====================================================================
# The release-tail mechanics: migrate CLI, idempotence, boot refusal
# =====================================================================

def _spec(db_path: Path) -> DbSpec:
    """A registry DbSpec on a tmp file with the real migrations.

    baseline_path=None keeps the recovery context snapshot-only, so nothing
    here reads the committed seed or the configured state root.
    """
    return DbSpec(
        name="registry", db_path=db_path, migrations_dir=_MIGRATIONS_DIR,
        seeds_dir=None, db_role="registry", schema_owner="EC",
    )


@pytest.fixture
def stamped_v12(tmp_path) -> dict[str, DbSpec]:
    db = tmp_path / "state" / "registry.db"
    db.parent.mkdir()
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
    stamp_identity(db, db_role="registry", schema_owner="EC")
    return {"registry": _spec(db)}


class TestTheReleaseTail:

    def test_expected_version_is_thirteen(self, stamped_v12):
        assert expected_version(stamped_v12["registry"]) == 13

    def test_preflight_refuses_a_v12_database_with_a_classified_reason(
        self, stamped_v12, capsys,
    ):
        """What the launcher sees before any service starts: schema drift,
        the operator command, exit 1 -- and nothing migrated behind its back."""
        db = stamped_v12["registry"].db_path
        before = db.read_bytes()

        assert persistence_main(["preflight", "--dry-run"], db_registry=stamped_v12) == 1
        out = capsys.readouterr().out
        assert "registry | DRY-RUN | action=migrate | boots=False" in out
        assert "migrate up --db registry" in out

        assert persistence_main(["preflight"], db_registry=stamped_v12) == 1
        captured = capsys.readouterr()
        assert "registry | recovery migrate | success=False" in captured.out
        assert "schema drift" in captured.out
        assert "migrate up --db registry" in captured.err

        assert _version(db) == 12
        assert _RETIRED in _columns(db)
        assert db.read_bytes() == before

    def test_status_classifies_the_v12_database(self, stamped_v12, capsys):
        assert persistence_main(["status"], db_registry=stamped_v12) == 1
        out = capsys.readouterr().out
        assert "registry" in out and "12" in out and "13" in out

    def test_migrate_up_snapshots_then_migrates_once(self, stamped_v12, capsys):
        spec = stamped_v12["registry"]
        assert persistence_main(
            ["migrate", "up", "--db", "registry"], db_registry=stamped_v12
        ) == 0
        out = capsys.readouterr().out
        assert "pre-migration snapshot" in out
        assert "applied 013" in out
        snapshots = list((spec.db_path.parent / "snapshots").glob("*pre_migration*"))
        assert len(snapshots) == 1
        assert _RETIRED in _columns(snapshots[0]), "the snapshot is the pre-drop file"
        assert _version(spec.db_path) == 13
        assert _RETIRED not in _columns(spec.db_path)

        # Idempotence: a second run applies nothing and takes no snapshot.
        assert persistence_main(
            ["migrate", "up", "--db", "registry"], db_registry=stamped_v12
        ) == 0
        assert "no pending migrations" in capsys.readouterr().out
        assert len(list((spec.db_path.parent / "snapshots").glob("*"))) == 1

        assert persistence_main(["preflight", "--dry-run"], db_registry=stamped_v12) == 0

    def test_the_sql_applied_twice_by_hand_is_refused(self, db_at_013):
        sql = (_MIGRATIONS_DIR / "013_bl157_drop_capabilities.sql").read_text(encoding="utf-8")
        conn = sqlite3.connect(str(db_at_013))
        try:
            with pytest.raises(sqlite3.OperationalError, match="no such column"):
                conn.executescript(sql)
        finally:
            conn.close()


# =====================================================================
# The pre-drop backup
# =====================================================================

class TestThePreDropBackupIsRefused:

    def _backup(self, tmp_path, **extra) -> Path:
        path = tmp_path / "pre_013.json"
        row = {
            "runtime_profile_id": "vllm-legacy", "model_id": "nvidia/X",
            "runtime": "vllm", "device": "spark", "last_updated": TS,
            "registered_at": TS, "client_id": "internal_2",
        }
        row.update(extra)
        path.write_text(json.dumps({"instances": [row]}), encoding="utf-8")
        return path

    def _args(self, db, source) -> argparse.Namespace:
        # The client FK is checked against a scratch governance DB beside the
        # backup -- never the DbSpec default (the live store; BL-162 WO-1a-B).
        governance_dir = Path(source).parent / "governance"
        governance_dir.mkdir(exist_ok=True)
        governance_db = provision_test_governance_db(
            governance_dir,
            activate=[SlotActivation(slot="internal_2", display_name="import client")],
        )
        return argparse.Namespace(
            db=db, source=str(source), no_reconcile=True, allow_dev_root=True,
            governance_db=governance_db,
        )

    def test_the_retired_name_is_registered(self):
        assert _RETIRED_COLUMNS[_RETIRED] == 13

    def test_it_refuses_by_name(self, migrated_db, tmp_path, capsys):
        source = self._backup(tmp_path, capabilities="{}")
        assert cmd_import(self._args(migrated_db, source)) == 1
        err = capsys.readouterr().err
        assert _RETIRED in err
        assert "013" in err
        assert "snapshot" in err
        assert _read_all(migrated_db) == {}

    def test_a_current_export_still_imports(self, migrated_db, tmp_path):
        source = self._backup(tmp_path, worker_capable=True)
        assert cmd_import(self._args(migrated_db, source)) == 0
        assert _read_all(migrated_db)["vllm-legacy"].worker_capable is True


# =====================================================================
# What is NOT dropped
# =====================================================================

def test_worker_capable_survives(migrated_db):
    """The one worker-eligibility fact the dropped flags duplicated."""
    assert "worker_capable" in _columns(migrated_db)
    assert "worker_capable" in _INSTANCE_COLUMNS
    row = RuntimeInstance(
        runtime_profile_id="p", model_id="m", runtime="vllm", device="spark",
        last_updated=TS, registered_at=TS, client_id="internal_2",
    )
    assert replace(row, worker_capable=True).worker_capable is True


# --- surface readers -------------------------------------------------------


def _manifest_columns() -> set[str]:
    doc = yaml.safe_load(
        (_REGISTRY / "classification_manifest.yaml").read_text(encoding="utf-8")
    )
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if "column" in node and isinstance(node["column"], str):
                found.add(node["column"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(doc)
    return found


def _seed_doc() -> dict:
    return json.loads(
        (_REGISTRY / "seeds" / "registry_baseline.json").read_text(encoding="utf-8")
    )


def _seed_columns() -> set[str]:
    return set(_seed_doc()["tables"]["runtime_instances"]["columns"])


def _seed_rows() -> list[dict]:
    return _seed_doc()["tables"]["runtime_instances"]["rows"]
