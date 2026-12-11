"""Regression: the rehearsal store comparer never passes an undeclared change.

Failure mechanism guarded: a migration of a scratch copy silently changes,
retypes, drops or adds data or schema, and the comparer reports PASS, so the
release migrates production with that loss. Each fault below must BLOCK; the
benign copies a rehearsal really produces (byte copy, ``VACUUM INTO``, a
renumbered keyless table, the runner's own ``_schema_version`` row, an
asserted change) must PASS, or every release is blocked.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Callable, Optional

import pytest

from os_organism.persistence import store_compare as sc
from os_organism.persistence.state_root import PRODUCTIVE_MARKER_NAME

_DDL = """
CREATE TABLE _schema_version (
    version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL, description TEXT NOT NULL);
CREATE TABLE clients (
    client_id TEXT PRIMARY KEY NOT NULL,
    display_name TEXT NOT NULL,
    flag INTEGER NOT NULL DEFAULT 0 CHECK (flag IN (0, 1)),
    raw,
    note TEXT);
CREATE INDEX ix_clients_name ON clients(display_name);
CREATE TABLE tags (id INTEGER PRIMARY KEY, label TEXT NOT NULL UNIQUE);
CREATE TABLE events (kind TEXT, value INTEGER);
CREATE VIEW v_clients AS SELECT client_id FROM clients;
INSERT INTO _schema_version VALUES (1, 't1', 'init'), (2, 't2', 'second');
INSERT INTO clients VALUES
    ('c1', 'One', 0, 1, 'n1'), ('c2', 'Two', 1, X'00ff', 'n2'), ('c3', 'Three', 0, NULL, NULL);
INSERT INTO tags VALUES (1, 'red'), (2, 'blue');
INSERT INTO events VALUES ('gap', 0), ('a', 1), ('a', 1), ('b', NULL);
DELETE FROM events WHERE kind = 'gap';
"""

_REBUILD_TAGS_NULLABLE = """
CREATE TABLE tags_new (id INTEGER PRIMARY KEY, label TEXT UNIQUE);
INSERT INTO tags_new SELECT id, label FROM tags;
DROP TABLE tags;
ALTER TABLE tags_new RENAME TO tags;
"""

_REVERSE_EVENTS = """
CREATE TEMP TABLE held AS SELECT kind, value FROM events ORDER BY rowid DESC;
DELETE FROM events;
INSERT INTO events SELECT kind, value FROM held;
"""


def _build(path: Path) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_DDL)
        conn.commit()


def _mutate(path: Path, sql: str) -> None:
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(sql)
        conn.commit()


def _clients(conn: sqlite3.Connection, columns: str) -> list[tuple]:
    return conn.execute(
        f"SELECT {columns}, typeof(raw) FROM clients ORDER BY client_id"
    ).fetchall()


def _extra_added(before: sqlite3.Connection, after: sqlite3.Connection) -> list[str]:
    old = "client_id, display_name, flag, raw, note"
    violations = []
    if _clients(before, old) != _clients(after, old):
        violations.append("existing client values changed")
    if {r[0] for r in after.execute("SELECT extra FROM clients")} != {"x"}:
        violations.append("extra not populated with 'x'")
    return violations


def _note_dropped(before: sqlite3.Connection, after: sqlite3.Connection) -> list[str]:
    kept = "client_id, display_name, flag, raw"
    columns = {r[1] for r in after.execute("SELECT * FROM pragma_table_info('clients')")}
    return [] if _clients(before, kept) == _clients(after, kept) and "note" not in columns else [
        "note not dropped cleanly"
    ]


def _declare(objects: set[str], assertion=None, *, loss: bool = False) -> sc.ChangeDeclaration:
    return sc.ChangeDeclaration(
        (sc.DeclaredChange(frozenset(objects), assertion, "test", intentional_loss=loss),)
    )


def _compare(tmp_path: Path, after_sql: Optional[str],
             declaration: sc.ChangeDeclaration = sc.ChangeDeclaration(),
             vacuum: bool = False) -> dict:
    before, after = tmp_path / "before.db", tmp_path / "after.db"
    _build(before)
    if vacuum:
        with closing(sqlite3.connect(before)) as conn:
            conn.execute("VACUUM INTO ?", (str(after),))
    else:
        shutil.copyfile(before, after)
    if after_sql:
        _mutate(after, after_sql)
    report = sc.compare_stores(before, after, declaration)
    assert json.loads(json.dumps(report)) == report
    assert sc.compare_stores(before, after, declaration) == report  # deterministic
    return report


_KEYS = {
    "clients": {"client_id": {"type": "text", "value": "c1"}},
    "_schema_version": {"version": {"type": "integer", "value": 1}},
}
ADD_EXTRA = "ALTER TABLE clients ADD COLUMN extra TEXT NOT NULL DEFAULT 'x';"

# (id, after mutation, declaration, finding code, object, column)
BLOCK_CASES: list[tuple[str, str, Callable[[], sc.ChangeDeclaration], str, str, Optional[str]]] = [
    ("changed_value", "UPDATE clients SET display_name = 'Uno' WHERE client_id = 'c1';",
     sc.ChangeDeclaration, sc.VALUE_CHANGED, "clients", "display_name"),
    ("integer_to_text", "UPDATE clients SET raw = '1' WHERE client_id = 'c1';",
     sc.ChangeDeclaration, sc.VALUE_CHANGED, "clients", "raw"),
    ("integer_to_real", "UPDATE clients SET raw = 1.0 WHERE client_id = 'c1';",
     sc.ChangeDeclaration, sc.VALUE_CHANGED, "clients", "raw"),
    ("deleted_row", "DELETE FROM clients WHERE client_id = 'c3';",
     sc.ChangeDeclaration, sc.ROW_DELETED, "clients", None),
    ("added_row", "INSERT INTO tags VALUES (3, 'green');",
     sc.ChangeDeclaration, sc.ROW_ADDED, "tags", None),
    ("keyless_duplicate_count",
     "DELETE FROM events WHERE rowid = (SELECT min(rowid) FROM events WHERE kind = 'a');",
     sc.ChangeDeclaration, sc.ROW_MULTISET_CHANGED, "events", None),
    ("dropped_index", "DROP INDEX ix_clients_name;",
     sc.ChangeDeclaration, sc.SCHEMA_OBJECT_DROPPED, "ix_clients_name", None),
    ("altered_column_constraint", _REBUILD_TAGS_NULLABLE,
     sc.ChangeDeclaration, sc.SCHEMA_OBJECT_ALTERED, "tags", None),
    ("dropped_table", "DROP TABLE events;",
     sc.ChangeDeclaration, sc.SCHEMA_OBJECT_DROPPED, "events", None),
    ("undeclared_added_column", ADD_EXTRA,
     sc.ChangeDeclaration, sc.SCHEMA_OBJECT_ALTERED, "clients", None),
    ("schema_version_row_rewritten",
     "UPDATE _schema_version SET description = 'rewritten' WHERE version = 1;",
     sc.ChangeDeclaration, sc.VALUE_CHANGED, "_schema_version", "description"),
    ("declared_without_assertion", ADD_EXTRA,
     lambda: _declare({"clients"}), sc.DECLARED_WITHOUT_ASSERTION, "clients", None),
    ("declared_assertion_violated", ADD_EXTRA,
     lambda: _declare({"clients"}, lambda b, a: ["owner rule broken"]),
     sc.ASSERTION_VIOLATED, "clients", None),
    ("loss_in_change_not_declared_as_loss",
     ADD_EXTRA + "DELETE FROM clients WHERE client_id = 'c3';",
     lambda: _declare({"clients"}, lambda b, a: []), sc.UNDECLARED_LOSS, "clients", None),
]


@pytest.mark.parametrize(
    "after_sql, declaration, code, obj, column",
    [case[1:] for case in BLOCK_CASES], ids=[case[0] for case in BLOCK_CASES],
)
def test_undeclared_or_unproven_change_blocks(tmp_path, after_sql, declaration, code, obj, column):
    report = _compare(tmp_path, after_sql, declaration())
    assert report["verdict"] == sc.BLOCK
    hits = [f for f in report["findings"] if f["code"] == code and f["object"] == obj]
    assert hits, report["findings"]
    if column is not None:  # a value finding names table, column and the row key
        assert hits[0]["column"] == column
        assert hits[0]["examples"][0]["key"] == _KEYS[obj]


PASS_CASES = [
    ("identical_copy", None, sc.ChangeDeclaration, False),
    ("vacuum_into_copy", None, sc.ChangeDeclaration, True),
    ("keyless_rows_renumbered", _REVERSE_EVENTS, sc.ChangeDeclaration, False),
    ("schema_version_appended", "INSERT INTO _schema_version VALUES (3, 't3', 'third');",
     sc.ChangeDeclaration, False),
    ("declared_change_assertion_holds", ADD_EXTRA,
     lambda: _declare({"clients"}, _extra_added), False),
]


@pytest.mark.parametrize(
    "after_sql, declaration, vacuum",
    [case[1:] for case in PASS_CASES], ids=[case[0] for case in PASS_CASES],
)
def test_preserved_or_proven_change_passes(tmp_path, after_sql, declaration, vacuum):
    report = _compare(tmp_path, after_sql, declaration(), vacuum=vacuum)
    assert report["verdict"] == sc.PASS, report["findings"]
    assert report["tables"]["clients"]["key"] == ["client_id"]
    assert report["tables"]["events"]["key"] is None


def test_declared_intentional_loss_needs_consent_with_measured_loss(tmp_path):
    report = _compare(
        tmp_path, "ALTER TABLE clients DROP COLUMN note;",
        _declare({"clients"}, _note_dropped, loss=True),
    )
    assert report["verdict"] == sc.LOSS_CONSENT_REQUIRED, report["findings"]
    change = report["changes"][0]
    assert change["assertion"] == "held"
    assert change["loss"] == {
        "rows_removed": 0, "dropped_non_null_values": 2, "values_overwritten_by_null": 0,
    }


@pytest.mark.parametrize("case", ["productive_marker", "same_file"])
def test_refuses_productive_path_and_self_comparison(tmp_path, case):
    if case == "productive_marker":
        root = tmp_path / "state"
        root.mkdir()
        (root / PRODUCTIVE_MARKER_NAME).write_text(
            '{"kind": "gepetto.productive-state-root", "schema_version": 1}', encoding="utf-8"
        )
        before, after, code = root / "registry.db", tmp_path / "after.db", sc.STORE_PRODUCTIVE
        _build(after)
        shutil.copyfile(after, before)
    else:
        before = after = tmp_path / "store.db"
        code = sc.SAME_STORE_FILE
        _build(before)
    with pytest.raises(sc.StoreCompareRefused) as refused:
        sc.compare_stores(before, after)
    assert refused.value.code == code
