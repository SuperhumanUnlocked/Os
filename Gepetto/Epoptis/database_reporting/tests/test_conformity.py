"""Schema and version conformity on synthetic stores built from the real migration chains.

Every store is built under ``tmp_path`` by the owner's ``MigrationRunner`` and
stamped by ``identity.stamp_identity``, exactly as the expected side is; the
scratch rebuilds go to a per-test temporary directory (``tempfile.tempdir``).
Each check runs under ``checked``: ``sqlite3.connect`` is admitted only for the
acquisition module's ``mode=ro`` open and for a scratch database, no ``open``
of a database file is admitted, the store's bytes are compared before and
after, and nothing else in the state tree may change except SQLite's own
``-shm`` and an empty ``-wal``.
"""

from __future__ import annotations

import builtins
import dataclasses
import io
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.Epoptis.database_reporting import acquisition as acq
from Gepetto.Epoptis.database_reporting import conformity as conf
from Gepetto.Epoptis.database_reporting import inventory as inv
from Gepetto.persistence import db_registry
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.runner import MigrationRunner

from .test_inventory import _SIDECARS, _bytes_of, _rest, _roles, lane, observed  # noqa: F401 (fixture)


def _build(path: Path, role: str, version: int | None = None) -> Path:
    """``role``'s store at ``path`` from its real chain, stamped -- what a provisioned store is."""
    for suffix in ("", *_SIDECARS):
        Path(str(path) + suffix).unlink(missing_ok=True)
    spec = db_registry.DEFAULT_DB_REGISTRY[role]
    MigrationRunner(path, spec.migrations_dir).migrate_up(target=version)
    stamp_identity(path, db_role=spec.db_role, schema_owner=spec.schema_owner)
    return path


def _declared(role: str) -> int:
    return db_registry.expected_version(db_registry.DEFAULT_DB_REGISTRY[role])


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """The scratch rebuilds' temporary directory, per test and checkable."""
    directory = tmp_path / "scratch"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


@pytest.fixture
def stores(lane, scratch):  # noqa: F811 (the imported fixture)
    """The lane with every declared store built from its real chain."""
    lane.stores = {role: _build(lane.state / role / db_registry.db_file_name(role), role) for role in _roles()}
    return lane


def checked(instance, role: str, **kwargs) -> conf.StoreConformity:
    """``check_schema`` on a fresh inventory, under the guards (module docstring)."""
    inventory = observed(instance, "lane_1")
    real_connect, real_open = sqlite3.connect, io.open
    target = instance.stores[role]

    def seam_or_scratch(database, *args, **kw):
        caller = sys._getframe(1).f_globals.get("__name__")
        name = os.fspath(database)
        if caller == acq.__name__ and kw.get("uri") and name.endswith("?mode=ro"):
            return real_connect(database, *args, **kw)
        if conf._SCRATCH_PREFIX in name:
            return real_connect(database, *args, **kw)
        raise AssertionError(f"sqlite3.connect({name!r}) from {caller}")

    def guarded_open(file, *args, **kw):
        if isinstance(file, (str, os.PathLike)) and os.fspath(file).lower().endswith(
                inv.DATABASE_SUFFIXES + _SIDECARS):
            raise AssertionError(f"open({file!r})")
        return real_open(file, *args, **kw)

    rest, content = _rest(instance.state), _bytes_of(target)
    with pytest.MonkeyPatch.context() as guard:
        guard.setattr(sqlite3, "connect", seam_or_scratch)
        guard.setattr(builtins, "open", guarded_open)
        guard.setattr(io, "open", guarded_open)
        result = conf.check_schema(inventory, role, **kwargs)
    assert _bytes_of(target) == content
    assert _rest(instance.state) == rest
    return result


def _write(path: Path, *statements: str) -> None:
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        for statement in statements:
            connection.execute(statement)


def _add_rows(path: Path) -> list[str]:
    """One row in every operational table that takes one with typed placeholder values."""
    changed = []
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        tables = [name for (name,) in connection.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite%' "
            "AND substr(name, 1, 1) != '_'")]
        for table in tables:
            needed = [(name, (kind or "").upper()) for name, kind, notnull, default in connection.execute(
                'SELECT name, type, "notnull", dflt_value FROM pragma_table_xinfo(?)', (table,))
                if notnull and default is None]
            values = [1 if "INT" in kind else 1.0 if "REAL" in kind else "x" for _, kind in needed]
            columns = ", ".join(f'"{name}"' for name, _ in needed)
            statement = (f'INSERT INTO "{table}" ({columns}) VALUES ({", ".join("?" * len(needed))})'
                         if needed else f'INSERT INTO "{table}" DEFAULT VALUES')
            try:
                connection.execute(statement, values)
            except sqlite3.Error:
                continue
            changed.append(table)
    return changed


class TestConformity:
    @pytest.mark.parametrize("role", _roles())
    def test_a_store_built_from_its_chain_conforms(self, stores, scratch, role):
        result = checked(stores, role)

        assert (result.conformity, result.unknown, result.differences, result.truncated) == (
            conf.Conformity.CONFORMING, None, (), 0)
        assert result.version is conf.VersionRelation.EQUAL
        assert result.observed_version == result.declared_version == result.compared_to_version == _declared(role)
        assert result.identity == "ok"
        assert 0 < result.fetched_rows <= acq.MAX_RESULT_ROWS and 0 < result.fetched_bytes <= acq.MAX_RESULT_BYTES
        assert list(scratch.iterdir()) == []          # nothing of the rebuild is left

    @pytest.mark.parametrize("role, drift, expected", [
        ("access", "ALTER TABLE sessions ADD COLUMN drift TEXT",
         conf.Difference("table", "sessions", conf.Change.CHANGED, ("columns", "sql", "column:drift"))),
        ("access", "<drop-index>", None),
        ("registry", "<default>", None),
        ("access", "CREATE TRIGGER drift AFTER INSERT ON sessions BEGIN SELECT 1; END",
         conf.Difference("trigger", "drift", conf.Change.EXTRA)),
    ], ids=["extra-column", "missing-index", "changed-default", "extra-trigger"])
    def test_same_version_drift_is_detected(self, stores, role, drift, expected):
        path = stores.stores[role]
        if drift == "<drop-index>":
            with closing(sqlite3.connect(path, isolation_level=None)) as connection:
                (index,) = connection.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'index' AND sql IS NOT NULL").fetchone()
                connection.execute(f'DROP INDEX "{index}"')
            expected = conf.Difference("index", index, conf.Change.MISSING)
        elif drift == "<default>":
            with closing(sqlite3.connect(path, isolation_level=None)) as connection:
                (table,) = connection.execute(
                    "SELECT name FROM sqlite_schema WHERE type = 'table' AND sql LIKE '%warmup_prompt%'").fetchone()
                connection.execute("PRAGMA writable_schema=ON")
                connection.execute("UPDATE sqlite_schema SET sql = replace(sql, 'DEFAULT ''Hi''', 'DEFAULT ''Ho''') "
                                   "WHERE name = ?", (table,))
            expected = conf.Difference("table", table, conf.Change.CHANGED, ("columns", "sql", "column:warmup_prompt"))
        else:
            _write(path, drift)

        result = checked(stores, role)

        assert result.conformity is conf.Conformity.NONCONFORMING
        assert result.version is conf.VersionRelation.EQUAL
        assert result.differences == (expected,)

    @pytest.mark.parametrize("relation", [conf.VersionRelation.BEHIND, conf.VersionRelation.AHEAD])
    def test_a_version_behind_or_ahead_is_nonconforming(self, stores, relation):
        role, declared = "registry", _declared("registry")
        path = stores.stores[role]
        if relation is conf.VersionRelation.BEHIND:
            _build(path, role, version=declared - 1)
        else:
            _write(path, f"INSERT INTO _schema_version VALUES ({declared + 1}, '2026-11-29T00:00:00Z', 'future')")

        result = checked(stores, role)

        assert (result.conformity, result.version) == (conf.Conformity.NONCONFORMING, relation)
        assert result.declared_version == declared
        if relation is conf.VersionRelation.BEHIND:
            # Clean at its own version: compared with the chain there, nothing else differs.
            assert (result.observed_version, result.compared_to_version, result.differences) == (
                declared - 1, declared - 1, ())
        else:
            assert (result.observed_version, result.compared_to_version) == (declared + 1, declared)
            assert result.differences == (conf.Difference(
                "versions", "_schema_version", conf.Change.CHANGED, (f"extra:{declared + 1}",)),)

    def test_operational_rows_are_neither_read_nor_a_difference(self, stores, monkeypatch):
        changed = _add_rows(stores.stores["access"])
        assert changed, "no operational table took a row"

        assert checked(stores, "access").conformity is conf.Conformity.CONFORMING

        # The schema reader is held to the schema tables: one that strays into rows is refused.
        real = conf._read_schema
        monkeypatch.setattr(conf, "_read_schema",
                            lambda c: (c.execute(f'SELECT * FROM "{changed[0]}"').fetchall(), real(c))[1])
        strayed = checked(stores, "access")
        assert (strayed.conformity, strayed.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.ACQUISITION_FAILED)
        assert strayed.detail.startswith(acq.FailureCode.STATEMENT_REFUSED.value)

    @pytest.mark.parametrize("fault, reason", [
        ("no-chain", conf.UnknownReason.DECLARATION_INVALID),
        ("chain-does-not-build", conf.UnknownReason.EXPECTED_UNBUILDABLE),
        ("changed-after-the-inventory", conf.UnknownReason.DECLARATION_CHANGED),
    ])
    def test_an_invalid_declaration_is_unknown(self, stores, tmp_path, monkeypatch, fault, reason):
        chain = tmp_path / "chain"
        if fault == "chain-does-not-build":
            chain.mkdir()
            (chain / "001_broken.sql").write_text("CREATE TABLE (;\n", encoding="utf-8")
        resolve, build = db_registry._SPEC_SOURCES["access"]

        def redeclare():
            monkeypatch.setitem(db_registry._SPEC_SOURCES, "access",
                                (resolve, lambda path: dataclasses.replace(build(path), migrations_dir=chain)))
            monkeypatch.setattr(db_registry, "_SPEC_CACHE", {})

        if fault != "changed-after-the-inventory":
            redeclare()
        inventory = observed(stores, "lane_1")
        if fault == "changed-after-the-inventory":
            redeclare()

        result = conf.check_schema(inventory, "access")

        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, reason)
        assert result.differences == () and result.observed_version is None

    @pytest.mark.parametrize("bounds", [acq.Bounds(max_result_rows=10), acq.Bounds(max_result_bytes=1024)],
                             ids=["rows", "bytes"])
    def test_a_bound_stops_the_extraction_and_the_answer_is_unknown(self, stores, bounds):
        result = checked(stores, "assessment", bounds=bounds)

        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.ACQUISITION_FAILED)
        assert result.detail.startswith(acq.FailureCode.RESULT_TOO_LARGE.value)

    def test_a_subject_that_is_not_present_is_unknown(self, stores):
        stores.stores["governance"].unlink()
        inventory = observed(stores, "lane_1")
        result = conf.check_schema(inventory, "governance")
        assert (result.conformity, result.unknown) == (conf.Conformity.UNKNOWN, conf.UnknownReason.NOT_ACQUIRABLE)
        assert conf.check_schema(dataclasses.replace(inventory), "access").unknown is conf.UnknownReason.NOT_ACQUIRABLE
