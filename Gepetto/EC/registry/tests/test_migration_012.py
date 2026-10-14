"""Migration 012: the last of the BL-051 slider model leaves the schema.

007 added six UI columns so the RuntimeLaunch panel could remember an
operator's choice and where the sliders stopped. BL-050 AP-2 R5 removed their
writer; BL-152 AP-4 finished the reader side. What was left was five columns
no code decided anything from — and a retained column with no reader is a
worse contract than an absent one, because it is the obvious thing to set
when a budget needs setting and setting it changes nothing that launches.

Four claims are made here, in increasing order of what they would cost to get
wrong:

  * the columns are gone and the surrounding data is intact;
  * **the surfaces that describe a row all agree** — the live table,
    `RuntimeInstance`, `_INSTANCE_COLUMNS`, the backup DTO in `tooling.py`,
    the classification manifest and the committed seed. Dropping a column
    from five of six and forgetting the sixth is this change's failure mode,
    and it surfaces as a `KeyError` in a restore path months later;
  * **a production-shaped database comes through unchanged** — six rows in
    the shape the census found, every surviving value equal before and after,
    every `profile_revision` equal, and the generated client bundle identical
    byte for byte. That last one is the operator-visible claim: applying this
    migration must not make a single device look out of date;
  * **a pre-drop JSON backup is refused legibly.** Such a file is
    deliberately not importable (PL: old JSON backups need not stay
    importable). Before this migration `import` dropped an unknown key in
    silence and reported success, which would have turned "your export
    predates a migration" into "five columns quietly went missing".

`worker_context_ui_value` is NOT dropped and the last class says so. It
shares the `_ui_value` suffix with three of the five and nothing else: it is
worker-governance truth with live readers, and a suffix is not a semantics.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from dataclasses import fields
from pathlib import Path

import pytest
import yaml

from Gepetto.EC.registry import cli as cli_mod
from Gepetto.EC.registry.cli import _RETIRED_COLUMNS, cmd_import
from Gepetto.EC.registry.generator import generate_client_release
from Gepetto.EC.registry.launch_schema import profile_revision
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import _INSTANCE_COLUMNS, RegistryStore
from Gepetto.EC.registry.test_support import _MIGRATIONS_DIR
from Gepetto.MK.governance.testing import scratch_governance_beside
from Gepetto.persistence.runner import MigrationRunner

TS = "2026-09-20T00:00:00+00:00"
_REGISTRY = Path(__file__).resolve().parent.parent

_RETIRED = (
    "max_context_ui_value",
    "max_context_ui_min",
    "kv_cache_budget_ui_value",
    "kv_cache_budget_ui_min",
    "kv_cache_dtype_ui_value",
)

#: What the WO-6-0 census found on the productive database, on every row.
#: Four of the five are constants — retired slider positions that distinguish
#: no profile from any other.
_CENSUS_CONSTANTS = {
    "max_context_ui_value": 4096,
    "max_context_ui_min": 2048,
    "kv_cache_budget_ui_min": 0.1,
    "kv_cache_dtype_ui_value": "auto",
}

#: The fifth, which is the only one that carried per-profile information:
#: 0.15 on two rows, 0.7 on three, 0.85 on one. Assigned here by sorted
#: profile id so the fixture is deterministic without claiming to know which
#: productive profile held which value.
_CENSUS_BUDGETS = (0.15, 0.15, 0.7, 0.7, 0.7, 0.85)


# =====================================================================
# Fixtures
# =====================================================================

@pytest.fixture
def db_at_011(tmp_path):
    """The schema immediately before this migration."""
    db = tmp_path / "registry_011.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=11)
    return db


@pytest.fixture
def db_at_012(tmp_path):
    """The schema immediately after this migration and nothing later.

    Pinned so the counts below stay a claim about 012: 013 dropped
    `capabilities` (BL-157 AP-5) and the head of the chain moved on. What the
    current schema holds is test_migration_013's subject.
    """
    db = tmp_path / "registry_012_only.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
    return db


@pytest.fixture
def migrated_db(tmp_path):
    """Every migration applied — the current schema."""
    db = tmp_path / "registry_012.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
    return db


def _head_version() -> int:
    return MigrationRunner(Path("unused.db"), _MIGRATIONS_DIR).discover_migrations()[-1].version


def _columns(db_path) -> set[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        return {row[1] for row in conn.execute("PRAGMA table_info(runtime_instances)")}
    finally:
        conn.close()


# =====================================================================
# The columns
# =====================================================================

class TestTheColumnsAreGone:

    @pytest.mark.parametrize("column", _RETIRED)
    def test_it_was_there_at_011(self, db_at_011, column):
        """Non-vacuity: without this, a migration that dropped nothing would
        satisfy every assertion below."""
        assert column in _columns(db_at_011)

    @pytest.mark.parametrize("column", _RETIRED)
    def test_it_is_gone_after_012(self, migrated_db, column):
        assert column not in _columns(migrated_db)

    def test_column_count_is_fifty_five(self, db_at_012):
        """55 is what 012 leaves behind, measured at 012."""
        assert len(_columns(db_at_012)) == 55

    def test_exactly_five_columns_were_removed(self, db_at_011, db_at_012):
        """Stated as a difference rather than two counts, so a migration that
        dropped a sixth column somewhere else in the file would fail here and
        not merely shift a number. Measured 011 -> 012, not to the head."""
        assert _columns(db_at_011) - _columns(db_at_012) == set(_RETIRED)
        assert _columns(db_at_012) - _columns(db_at_011) == set()

    def test_no_index_or_view_referenced_them(self, migrated_db):
        """The precondition the native DROP COLUMN needed. Asserted after the
        fact too, because a later migration adding an index on a dropped
        column would fail here rather than at the next migration run."""
        conn = sqlite3.connect(str(migrated_db))
        try:
            rows = conn.execute(
                "SELECT name, sql FROM sqlite_master "
                "WHERE tbl_name = 'runtime_instances' AND sql IS NOT NULL"
            ).fetchall()
        finally:
            conn.close()
        offenders = [
            (name, column)
            for name, sql in rows
            for column in _RETIRED
            if column in sql
        ]
        assert not offenders, offenders


# =====================================================================
# The data
# =====================================================================

class TestDataSurvivesTheDrop:

    def test_surrounding_values_are_not_shifted(self, tmp_path):
        """A row written while the columns existed comes back intact.

        SQLite's native DROP COLUMN rewrites the table, and five of them
        rewrite it five times; the risk that carries is values landing one
        field over. Written through raw SQL at 011 — i.e. in the shape a
        pre-migration row really had, all five columns and all — then read
        back through the current dataclass after 012.
        """
        db = tmp_path / "carry.db"
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=11)
        conn = sqlite3.connect(str(db))
        try:
            conn.execute(
                "INSERT INTO runtime_instances "
                "(runtime_profile_id, model_id, runtime, device, last_updated,"
                " registered_at, client_id, context_ui_max,"
                " kv_cache_budget_ui_max, kv_cache_budget_default,"
                " kv_cache_dtype, worker_context_ui_value, port,"
                " max_context_ui_value, max_context_ui_min,"
                " kv_cache_budget_ui_value, kv_cache_budget_ui_min,"
                " kv_cache_dtype_ui_value) "
                "VALUES ('vllm-legacy', 'nvidia/X', 'vllm', 'spark', ?, ?,"
                "        'internal_2', 131072, 0.85, 0.7, 'fp8_e4m3', 8192,"
                "        8001, 4096, 2048, 0.15, 0.1, 'auto')",
                (TS, TS),
            )
            conn.commit()
        finally:
            conn.close()

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        store = RegistryStore(db)
        try:
            got = store.get_instance("vllm-legacy")
            assert got is not None
            assert got.model_id == "nvidia/X"
            assert got.runtime == "vllm"
            assert got.device == "spark"
            assert got.client_id == "internal_2"
            assert got.port == 8001
            assert got.context_ui_max == 131072
            # The two that neighbour the dropped budget columns, and the one
            # the launch path actually reads.
            assert got.kv_cache_budget_ui_max == 0.85
            assert got.kv_cache_budget_default == 0.7
            assert got.kv_cache_dtype == "fp8_e4m3"
            # The _ui_value column that was NOT dropped, sitting among three
            # that were.
            assert got.worker_context_ui_value == 8192
            assert got.last_updated == TS
            assert got.registered_at == TS
        finally:
            store.close()

    def test_a_row_still_round_trips_through_the_store(self, migrated_db):
        store = RegistryStore(migrated_db)
        try:
            store.add_instance(RuntimeInstance(
                runtime_profile_id="vllm-new",
                model_id="nvidia/Y",
                runtime="vllm",
                device="spark",
                last_updated=TS,
                registered_at=TS,
                client_id="internal_2",
                context_ui_max=40960,
                kv_cache_budget_default=0.7,
            ))
            got = store.get_instance("vllm-new")
            assert got.context_ui_max == 40960
            assert got.kv_cache_budget_default == 0.7
        finally:
            store.close()


# =====================================================================
# The surfaces
# =====================================================================

class TestEverySurfaceAgrees:
    """The six descriptions of a row must not diverge."""

    def test_dataclass_matches_the_column_list(self):
        assert {f.name for f in fields(RuntimeInstance)} == set(_INSTANCE_COLUMNS)

    def test_live_schema_matches_the_column_list(self, migrated_db):
        """Both directions. A column in the DB but not the list is never
        selected; one in the list but not the DB raises at the first SELECT."""
        assert _columns(migrated_db) == set(_INSTANCE_COLUMNS)

    @pytest.mark.parametrize("column", _RETIRED)
    def test_the_retired_column_is_absent_from_every_surface(
        self, migrated_db, column,
    ):
        surfaces = {
            "live schema": _columns(migrated_db),
            "dataclass": {f.name for f in fields(RuntimeInstance)},
            "_INSTANCE_COLUMNS": set(_INSTANCE_COLUMNS),
            "classification manifest": _manifest_columns(),
            "seed baseline": _seed_columns(),
        }
        still_there = [name for name, cols in surfaces.items() if column in cols]
        assert not still_there, (
            f"{column} was dropped from the table but survives in: "
            f"{still_there}. All of these describe one row; a leftover here "
            "becomes a KeyError in a restore path, not a test failure."
        )

    def test_the_backup_dto_does_not_carry_them(self):
        """`tooling.py`'s export dict and its Pydantic write model both used
        to name all five. Read as source rather than executed: building a real
        export needs a store, and the question here is only whether the
        identifier is still written down."""
        source = (_REGISTRY / "tooling.py").read_text(encoding="utf-8")
        offenders = [column for column in _RETIRED if column in source]
        assert not offenders, (
            f"tooling.py still names {offenders}; a backup export or a "
            "validated write would carry a field the table does not have."
        )

    def test_the_seed_rows_match_the_seed_column_list(self):
        """Internal consistency of the committed seed, independent of the DB:
        an `import-baseline` zips these together."""
        table = _seed_doc()["tables"]["runtime_instances"]
        width = len(table["columns"])
        assert all(len(row) == width for row in table["rows"])

    def test_the_seed_declares_the_new_schema_version(self):
        """The seed is refused outright on a version mismatch, so a seed left
        at 11 would take the restore path down with it. It follows the head
        of the chain (13 since BL-157 AP-5), not this migration."""
        assert _seed_doc()["schema_version"] == _head_version()


# =====================================================================
# A production-shaped database
# =====================================================================

def _production_shaped_db(tmp_path) -> Path:
    """Six rows at schema 11, in the shape the AP-6 census found.

    Built from the committed public baseline — the same six profiles the
    productive Registry holds — plus the five retired columns carrying their
    census values, plus the two runtime-never-seed timestamps and the two
    locally-assigned columns a generatable row needs. Raw SQL, because the
    point is to write the row as it really was BEFORE the dataclass stopped
    having those fields.
    """
    rows = _seed_doc()["tables"]["runtime_instances"]["rows"]
    order = sorted(row["runtime_profile_id"] for row in rows)
    assert len(rows) == 6, "the census shape is six rows"

    db = tmp_path / "production_shaped.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=11)
    conn = sqlite3.connect(str(db))
    try:
        for row in rows:
            profile_id = row["runtime_profile_id"]
            payload = dict(row)
            payload.update(_CENSUS_CONSTANTS)
            payload["kv_cache_budget_ui_value"] = _CENSUS_BUDGETS[
                order.index(profile_id)
            ]
            payload["last_updated"] = TS
            payload["registered_at"] = TS
            # Locally assigned, so never in a public baseline — and without
            # them every row is refused for a NULL required field and the
            # bundle comparison below would compare two empty releases.
            payload["container_name"] = profile_id.replace("-", "_")
            payload["port"] = 8001 + order.index(profile_id)
            # Same reason, since F152-14: a script column that does not name
            # what the emitter writes refuses the row too.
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
    """What the operator will actually run the migration against."""

    def test_every_surviving_value_is_unchanged(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        before = _read_all(db)
        assert len(before) == 6

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        after = _read_all(db)
        assert set(after) == set(before)
        for profile_id, row in before.items():
            assert after[profile_id] == row, (
                f"{profile_id} changed across the drop; the migration moved a "
                "value it was only supposed to remove a column beside."
            )

    def test_the_row_count_does_not_move(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
        conn = sqlite3.connect(str(db))
        try:
            assert conn.execute(
                "SELECT COUNT(*) FROM runtime_instances"
            ).fetchone()[0] == 6
        finally:
            conn.close()

    def test_the_column_count_goes_sixty_to_fifty_five(self, tmp_path):
        db = _production_shaped_db(tmp_path)
        assert len(_columns(db)) == 60
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up(target=12)
        assert len(_columns(db)) == 55

    def test_no_profile_revision_moves(self, tmp_path):
        """The operator-facing half of D5.

        `profile_revision` answers "would the generated artefacts differ?".
        None of the five was ever in `GENERATOR_RELEVANT_PROFILE_FIELDS`, so
        dropping them must leave every digest where it was — otherwise
        applying this migration would mark all six profiles as changed and
        invite a redeploy that changes nothing.
        """
        db = _production_shaped_db(tmp_path)
        before = {pid: profile_revision(row) for pid, row in _read_all(db).items()}

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        after = {pid: profile_revision(row) for pid, row in _read_all(db).items()}
        assert after == before

    def test_the_generated_bundle_is_identical(self, tmp_path):
        """And the bytes themselves, not just the digest of the inputs.

        `profile_bundle_id` is a sha256 over every generated path and its
        content, and a dry run reports the id the written release would carry.
        Equal ids before and after mean no device is owed anything.
        """
        db = _production_shaped_db(tmp_path)
        before = generate_client_release(
            list(_read_all(db).values()), tmp_path / "before", dry_run=True
        )
        assert not before.refusals, before.refusals
        assert len(before.generated_profiles) == 6, (
            "non-vacuity: an all-refused release digests to the empty sha256 "
            "on both sides and would compare equal for the wrong reason"
        )

        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()

        after = generate_client_release(
            list(_read_all(db).values()), tmp_path / "after", dry_run=True
        )
        assert after.generated_profiles == before.generated_profiles
        assert after.profile_bundle_id == before.profile_bundle_id


# =====================================================================
# The pre-drop backup
# =====================================================================

class TestThePreDropBackupIsRefused:
    """A JSON export taken before the drop is not importable, and says so."""

    def _backup(self, tmp_path, **extra) -> Path:
        path = tmp_path / "pre_drop.json"
        row = {
            "runtime_profile_id": "vllm-legacy",
            "model_id": "nvidia/X",
            "runtime": "vllm",
            "device": "spark",
            "last_updated": TS,
            "registered_at": TS,
            "client_id": "internal_2",
        }
        row.update(extra)
        path.write_text(json.dumps({"instances": [row]}), encoding="utf-8")
        return path

    def _args(self, db, source) -> argparse.Namespace:
        # The client FK is checked against a scratch governance DB beside the
        # Registry -- never the live governance DbSpec (BL-162 F162-23).
        return argparse.Namespace(
            db=db, source=str(source), no_reconcile=True, allow_dev_root=True,
            governance_db=scratch_governance_beside(db),
        )

    def test_the_retired_names_are_all_registered(self):
        """The table the refusal reads from must cover the drop it names."""
        for column in _RETIRED:
            assert _RETIRED_COLUMNS[column] == 12

    def test_it_refuses_instead_of_importing(self, migrated_db, tmp_path, capsys):
        source = self._backup(tmp_path, max_context_ui_value=4096)
        assert cmd_import(self._args(migrated_db, source)) == 1
        assert _read_all(migrated_db) == {}

    def test_the_refusal_names_every_retired_key_it_found(
        self, migrated_db, tmp_path, capsys,
    ):
        source = self._backup(
            tmp_path,
            max_context_ui_value=4096,
            kv_cache_budget_ui_value=0.7,
            kv_cache_dtype_ui_value="auto",
        )
        cmd_import(self._args(migrated_db, source))
        err = capsys.readouterr().err
        for column in ("max_context_ui_value", "kv_cache_budget_ui_value",
                       "kv_cache_dtype_ui_value"):
            assert column in err
        assert "max_context_ui_min" not in err, (
            "the refusal reports what the file carries, not the whole table"
        )

    def test_the_refusal_names_the_migration_and_the_way_back(
        self, migrated_db, tmp_path, capsys,
    ):
        """What makes this legible rather than merely correct. An operator who
        reads it has to learn three things: that the file is old, which change
        made it old, and what to restore from instead."""
        source = self._backup(tmp_path, kv_cache_budget_ui_min=0.1)
        cmd_import(self._args(migrated_db, source))
        err = capsys.readouterr().err
        assert "012" in err
        assert "predates" in err
        assert "snapshot" in err

    def test_it_does_not_refuse_a_current_export(self, migrated_db, tmp_path):
        """The other side, so the rule cannot pass by refusing everything."""
        source = self._backup(tmp_path, context_ui_max=40960)
        assert cmd_import(self._args(migrated_db, source)) == 0
        assert set(_read_all(migrated_db)) == {"vllm-legacy"}

    def test_an_unknown_key_that_was_never_a_column_is_still_dropped(
        self, migrated_db, tmp_path,
    ):
        """The refusal is about RETIRED names, not unknown ones. `import` has
        always tolerated a stray key, and widening that into a refusal is a
        different change with a different blast radius — a retired name is
        singled out because it once meant something.
        """
        source = self._backup(tmp_path, never_was_a_column="x")
        assert cmd_import(self._args(migrated_db, source)) == 0
        assert set(_read_all(migrated_db)) == {"vllm-legacy"}

    def test_the_baseline_path_refuses_by_name_too(self, tmp_path):
        """`import-baseline` has two guards in front of this one, and neither
        catches the case below.

        A pre-012 baseline is refused on the schema_version guard. A baseline
        that DECLARES a retired column is refused by the envelope guard, as a
        non-public column. What reaches the row loop is a baseline stamped at
        the current version whose declared columns are all public but whose
        rows carry a retired key anyway — a hand-edited file, or one
        assembled by a tool that was updated in one place and not the other.
        Without this check that file dies on `RuntimeInstance(**row)` with a
        TypeError about a keyword argument.
        """
        from Gepetto.persistence.identity import stamp_identity

        db = tmp_path / "registry.db"
        MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
        stamp_identity(db, db_role="registry", schema_owner="EC")

        baseline = {
            "db_role": "registry",
            "schema_owner": "EC",
            # The head version: the guard in front refuses anything else,
            # and this test is about what lies behind it.
            "schema_version": _head_version(),
            "tables": {
                "runtime_instances": {
                    # All public, all still columns: the envelope guard has
                    # nothing to object to.
                    "columns": ["runtime_profile_id", "model_id", "runtime",
                                "device", "client_id"],
                    "rows": [{
                        "runtime_profile_id": "vllm-legacy",
                        "model_id": "nvidia/X",
                        "runtime": "vllm",
                        "device": "spark",
                        "client_id": "internal_2",
                        # ...and the row carries one anyway.
                        "kv_cache_dtype_ui_value": "auto",
                    }],
                },
            },
        }
        source = tmp_path / "baseline.json"
        source.write_text(json.dumps(baseline), encoding="utf-8")

        result = cli_mod.restore_baseline_into(
            db, source, reconcile=False, allow_dev_root=True,
        )
        assert result.ok is False
        assert "kv_cache_dtype_ui_value" in result.detail
        assert "012" in result.detail
        assert _read_all(db) == {}


# =====================================================================
# The suffix is not the semantics
# =====================================================================

class TestTheSuffixIsNotTheSemantics:

    def test_worker_context_ui_value_survives(self, migrated_db):
        """Three of the five dropped columns end in `_ui_value`. This one does
        too and stays: it is worker-governance truth with live readers, and a
        sweep of the suffix would have taken it out with them.
        """
        assert "worker_context_ui_value" in _columns(migrated_db)
        assert "worker_context_ui_value" in _INSTANCE_COLUMNS

    def test_chat_template_survives(self, migrated_db):
        """PL disposition 2026-09-20. It has a live writer in
        manifest_ingest.py and is dormant rather than retired — the change
        that teaches an emitter to read it is the change that activates it,
        and a dropped column could not be activated at all.
        """
        assert "chat_template" in _columns(migrated_db)
        assert "chat_template" in _INSTANCE_COLUMNS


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
