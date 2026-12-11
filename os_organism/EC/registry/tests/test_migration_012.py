"""Migration 012: a pre-drop JSON backup is refused legibly.

012 dropped the five retired BL-051 slider columns. Such a backup is
deliberately not importable (PL: old JSON backups need not stay importable).
Before this migration `import` dropped an unknown key in silence and reported
success, which would have turned "your export predates a migration" into "five
columns quietly went missing".

The schema side of the drop -- surfaces agreeing, the data and a
production-shaped database coming through unchanged -- is asserted at the head
of the chain, in test_migration_013.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from os_organism.EC.registry import cli as cli_mod
from os_organism.EC.registry.cli import _RETIRED_COLUMNS, cmd_import
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import _MIGRATIONS_DIR
from os_organism.MK.governance.testing import scratch_governance_beside
from os_organism.persistence.runner import MigrationRunner

TS = "2026-09-20T00:00:00+00:00"

_RETIRED = (
    "max_context_ui_value",
    "max_context_ui_min",
    "kv_cache_budget_ui_value",
    "kv_cache_budget_ui_min",
    "kv_cache_dtype_ui_value",
)


@pytest.fixture
def migrated_db(tmp_path):
    """Every migration applied — the current schema."""
    db = tmp_path / "registry_012.db"
    MigrationRunner(db, _MIGRATIONS_DIR).migrate_up()
    return db


def _head_version() -> int:
    return MigrationRunner(Path("unused.db"), _MIGRATIONS_DIR).discover_migrations()[-1].version


def _read_all(db_path) -> dict[str, RuntimeInstance]:
    store = RegistryStore(db_path)
    try:
        return {row.runtime_profile_id: row for row in store.list_instances()}
    finally:
        store.close()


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
            db=db, source=str(source), no_reconcile=True,
            governance_db=scratch_governance_beside(db),
        )

    def test_it_refuses_instead_of_importing(self, migrated_db, tmp_path, capsys):
        # The table the refusal reads from must cover the drop it names.
        for column in _RETIRED:
            assert _RETIRED_COLUMNS[column] == 12
        source = self._backup(tmp_path, max_context_ui_value=4096)
        assert cmd_import(self._args(migrated_db, source)) == 1
        assert _read_all(migrated_db) == {}

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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
        source = self._backup(tmp_path, context_ui_max=40960, worker_capable=True)
        assert cmd_import(self._args(migrated_db, source)) == 0
        assert set(_read_all(migrated_db)) == {"vllm-legacy"}
        assert _read_all(migrated_db)["vllm-legacy"].worker_capable is True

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
        from os_organism.persistence.identity import stamp_identity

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
            db, source, reconcile=False,
        )
        assert result.ok is False
        assert "kv_cache_dtype_ui_value" in result.detail
        assert "012" in result.detail
        assert _read_all(db) == {}
