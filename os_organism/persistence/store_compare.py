"""Typed comparison of two SQLite store files: what did a migration preserve?

A release rehearsal migrates a writable scratch copy of a productive snapshot.
``compare_stores(before, after, declaration)`` is the proof over that copy: it
reads both files read-only and reports every difference nobody declared. A
false PASS here is silent data loss in production, so every rule fails closed.

Rules
-----
* Default disposition of every table and schema object: PRESERVE. Any
  difference in a preserved object is a finding, and any finding is BLOCK.
* Rows are matched on a stable key the schema declares -- a primary key whose
  columns are NOT NULL (or a single ``INTEGER PRIMARY KEY``), else the
  narrowest non-partial UNIQUE index over NOT NULL columns. Never the implicit
  rowid: ``VACUUM INTO`` and table rebuilds may renumber it. A table without
  such a key is compared as an unordered multiset of complete rows, so
  duplicate counts matter.
* A value is its SQLite storage class plus its exact payload: integer ``1``,
  real ``1.0`` and text ``'1'`` differ; reals compare bit-exactly
  (``float.hex``); text and blob compare as bytes; NULL equals only NULL.
* Schema objects compare too: the exact stored SQL text of every table, index,
  view and trigger (this carries CHECK, UNIQUE, COLLATE and table options),
  each table's columns (name, declared type, NOT NULL, default, primary-key
  position, hidden), its foreign keys, and each index's unique/origin/partial
  flags and key columns; plus the file's text encoding, ``user_version`` and
  ``application_id``. ``sqlite_stat*`` (ANALYZE output) is ignored.
* ``_schema_version`` gains one row per applied migration, so unless declared
  it is append-only: existing rows are preserved, and added rows must carry a
  version above the highest one before.
* A declared change exempts its objects from PRESERVE only through an owner
  assertion -- a callable over (before, after) read-only connections that
  returns violation strings. No assertion, an assertion that raises or returns
  violations, or a declared name that exists in neither file: BLOCK. A label
  alone never passes. Declaring a table covers its columns, rows, foreign keys,
  ``sqlite_sequence`` row and its automatic (constraint) indexes; named
  indexes, views and triggers are declared by their own names.
* Loss = rows removed, non-NULL values in dropped columns or tables, and values
  overwritten by NULL. Loss inside a change not declared ``intentional_loss``
  is BLOCK; measured loss inside an intentional-loss change yields
  LOSS_CONSENT_REQUIRED (consent itself is not decided here).

Opening
-------
Both files are opened ``mode=ro`` (URI), inside one read transaction each. A
path under a productive-state-root marker (``state_root.productive_marker``,
any marker, valid or not) is refused before any open, as are a missing file
and the same file given twice. A read-only open of a WAL-mode file may leave
empty ``-wal``/``-shm`` sidecars beside it; inputs are scratch copies.

Memory: per table, the before side of a keyed table is held as a dict and the
after side streamed against it; a keyless table is held as two multisets.
"""
from __future__ import annotations

import os
import sqlite3
from collections import Counter
from contextlib import ExitStack, closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator, Optional

from os_organism.persistence.state_root import productive_marker

REPORT_VERSION = 1
DEFAULT_EXAMPLE_CAP = 5
# Longest rendered text/blob value in an example (characters / hex digits).
VALUE_RENDER_CAP = 512

# Verdicts, most severe first.
BLOCK = "BLOCK"
LOSS_CONSENT_REQUIRED = "LOSS_CONSENT_REQUIRED"
PASS = "PASS"

# Refusal codes (raised before a report exists).
STORE_PRODUCTIVE = "STORE_PRODUCTIVE"
STORE_NOT_A_FILE = "STORE_NOT_A_FILE"
SAME_STORE_FILE = "SAME_STORE_FILE"
DECLARATION_INVALID = "DECLARATION_INVALID"

# Finding codes.
DATABASE_PROPERTY_CHANGED = "DATABASE_PROPERTY_CHANGED"
SCHEMA_OBJECT_ADDED = "SCHEMA_OBJECT_ADDED"
SCHEMA_OBJECT_DROPPED = "SCHEMA_OBJECT_DROPPED"
SCHEMA_OBJECT_ALTERED = "SCHEMA_OBJECT_ALTERED"
UNSUPPORTED_OBJECT = "UNSUPPORTED_OBJECT"
ROW_ADDED = "ROW_ADDED"
ROW_DELETED = "ROW_DELETED"
VALUE_CHANGED = "VALUE_CHANGED"
ROW_MULTISET_CHANGED = "ROW_MULTISET_CHANGED"
SCHEMA_VERSION_NOT_APPENDED = "SCHEMA_VERSION_NOT_APPENDED"
DECLARED_OBJECT_UNKNOWN = "DECLARED_OBJECT_UNKNOWN"
DECLARED_WITHOUT_ASSERTION = "DECLARED_WITHOUT_ASSERTION"
ASSERTION_VIOLATED = "ASSERTION_VIOLATED"
ASSERTION_FAILED = "ASSERTION_FAILED"
UNDECLARED_LOSS = "UNDECLARED_LOSS"

SCHEMA_VERSION_TABLE = "_schema_version"
_SEQUENCE_TABLE = "sqlite_sequence"
_STAT_PREFIX = "sqlite_stat"
_AUTOINDEX_PREFIX = "sqlite_autoindex_"
_DATABASE_PROPERTIES = ("encoding", "user_version", "application_id")

Assertion = Callable[[sqlite3.Connection, sqlite3.Connection], Iterable[str]]


@dataclass(frozen=True)
class DeclaredChange:
    """Objects (``sqlite_master`` names) a migration is allowed to change.

    ``assertion(before, after)`` is the owner's proof and returns violation
    strings (empty = holds). It receives the comparer's read-only connections.
    ``intentional_loss`` declares that the change may lose data; measured loss
    then needs consent instead of blocking.
    """

    objects: frozenset[str]
    assertion: Optional[Assertion] = None
    reason: str = ""
    intentional_loss: bool = False


@dataclass(frozen=True)
class ChangeDeclaration:
    """Everything the caller expects to differ; the rest is PRESERVE."""

    changes: tuple[DeclaredChange, ...] = ()


class StoreCompareRefused(RuntimeError):
    """The comparison did not run; ``code`` is the machine contract."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


# ==========================================================================
# Typed values
# ==========================================================================

# A cell is (rank, payload): rank orders storage classes, payload is exact.
_RANK = {"null": 0, "integer": 1, "real": 2, "text": 3, "blob": 4}
_CODEC = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}
_NULL = (0, 0)

Cell = tuple[int, Any]


def _cell(kind: str, value: Any) -> Cell:
    rank = _RANK[kind]
    if rank == 0:
        return _NULL
    if rank == 2:
        return (2, float(value).hex())
    if rank == 1:
        return (1, int(value))
    return (rank, bytes(value))


def _render(cell: Cell, codec: str) -> dict[str, Any]:
    rank, payload = cell
    if rank == 0:
        return {"type": "null"}
    if rank == 1:
        return {"type": "integer", "value": payload}
    if rank == 2:
        return {"type": "real", "value": repr(float.fromhex(payload))}
    if rank == 3:
        text = payload.decode(codec, errors="backslashreplace")
        out: dict[str, Any] = {"type": "text", "value": text[:VALUE_RENDER_CAP]}
    else:
        text = payload.hex()
        out = {"type": "blob", "hex": text[:VALUE_RENDER_CAP]}
    if len(text) > VALUE_RENDER_CAP:
        out["truncated_from"] = len(text)
    return out


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _typed_select(columns: list[str]) -> str:
    parts = []
    for column in columns:
        q = _quote(column)
        parts.append(
            f"typeof({q}), CASE WHEN typeof({q}) = 'text' "
            f"THEN CAST({q} AS BLOB) ELSE {q} END"
        )
    return ", ".join(parts) if parts else "NULL, NULL"


def _rows(
    conn: sqlite3.Connection, table: str, columns: list[str],
    order_by: Optional[list[str]] = None,
) -> Iterator[tuple[Cell, ...]]:
    sql = f"SELECT {_typed_select(columns)} FROM {_quote(table)}"
    if order_by:
        sql += " ORDER BY " + ", ".join(_quote(c) for c in order_by)
    for raw in conn.execute(sql):
        if not columns:
            yield ()
            continue
        yield tuple(_cell(raw[i], raw[i + 1]) for i in range(0, len(raw), 2))


# ==========================================================================
# Schema facts
# ==========================================================================


@dataclass
class _Side:
    path: Path
    conn: sqlite3.Connection
    codec: str
    properties: dict[str, Any]
    objects: dict[str, dict[str, Any]]


def _columns(conn: sqlite3.Connection, table: str) -> list[list[Any]]:
    return [
        [r[1], r[2], r[3], r[4], r[5], r[6]]
        for r in conn.execute("SELECT * FROM pragma_table_xinfo(?)", (table,))
    ]


def _foreign_keys(conn: sqlite3.Connection, table: str) -> list[list[Any]]:
    groups: dict[int, list[list[Any]]] = {}
    for r in conn.execute(
        "SELECT * FROM pragma_foreign_key_list(?) ORDER BY id, seq", (table,)
    ):
        groups.setdefault(r[0], []).append([r[2], r[3], r[4], r[5], r[6], r[7]])
    return sorted(groups.values())


def _index_facts(conn: sqlite3.Connection, table: str, name: str) -> dict[str, Any]:
    flags = None
    for r in conn.execute("SELECT * FROM pragma_index_list(?)", (table,)):
        if r[1] == name:
            flags = {"unique": r[2], "origin": r[3], "partial": r[4]}
    keys = [
        list(r) for r in conn.execute(
            "SELECT * FROM pragma_index_xinfo(?) ORDER BY seqno", (name,)
        )
    ]
    return {"flags": flags, "key_columns": keys}


def _schema(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    objects: dict[str, dict[str, Any]] = {}
    for kind, name, table, sql in conn.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY name"
    ):
        if name.startswith(_STAT_PREFIX):
            continue
        facts: dict[str, Any] = {"type": kind, "table": table, "sql": sql}
        if kind == "table":
            facts["virtual"] = bool(sql) and sql.lstrip().upper().startswith(
                "CREATE VIRTUAL"
            )
            if not facts["virtual"]:
                facts["columns"] = _columns(conn, name)
                facts["foreign_keys"] = _foreign_keys(conn, name)
        elif kind == "index":
            facts.update(_index_facts(conn, table, name))
        objects[name] = facts
    return objects


def _refuse_path(path: Path, label: str) -> None:
    marker = productive_marker(path)
    if marker is not None:
        raise StoreCompareRefused(
            STORE_PRODUCTIVE,
            f"{label} {path} lies under a productive state root ({marker.path}, "
            f"marker {marker.detail}); compare scratch copies only",
        )
    if not path.is_file():
        raise StoreCompareRefused(STORE_NOT_A_FILE, f"{label} {path} is not a file")


def _open(stack: ExitStack, path: Path) -> _Side:
    uri = path.resolve().as_uri() + "?mode=ro"
    conn = stack.enter_context(closing(sqlite3.connect(uri, uri=True)))
    conn.isolation_level = None
    conn.execute("BEGIN")
    properties = {
        name: conn.execute(f"PRAGMA {name}").fetchone()[0]
        for name in _DATABASE_PROPERTIES
    }
    return _Side(
        path=path, conn=conn, codec=_CODEC.get(properties["encoding"], "utf-8"),
        properties=properties, objects=_schema(conn),
    )


# ==========================================================================
# Findings
# ==========================================================================


@dataclass
class _Group:
    finding: dict[str, Any]
    examples: list[Any] = field(default_factory=list)


class _Sink:
    """Collects findings grouped by (code, object, column), examples capped."""

    def __init__(self, cap: int) -> None:
        self.cap = cap
        self.groups: dict[tuple[str, str, str], _Group] = {}

    def add(
        self, code: str, obj: str, *, column: Optional[str] = None,
        example: Any = None, count: int = 1, **detail: Any,
    ) -> None:
        key = (code, obj, column or "")
        group = self.groups.get(key)
        if group is None:
            finding: dict[str, Any] = {"code": code, "object": obj}
            if column is not None:
                finding["column"] = column
            finding.update(detail)
            finding["count"] = 0
            group = self.groups[key] = _Group(finding)
        group.finding["count"] += count
        if example is not None and len(group.examples) < self.cap:
            group.examples.append(example)

    def render(self) -> list[dict[str, Any]]:
        out = []
        for key in sorted(self.groups):
            group = self.groups[key]
            finding = dict(group.finding)
            if group.examples:
                finding["examples"] = group.examples
            out.append(finding)
        return out


@dataclass
class _Loss:
    rows_removed: int = 0
    dropped_values: int = 0
    values_nulled: int = 0

    def total(self) -> int:
        return self.rows_removed + self.dropped_values + self.values_nulled

    def as_dict(self) -> dict[str, int]:
        return {
            "rows_removed": self.rows_removed,
            "dropped_non_null_values": self.dropped_values,
            "values_overwritten_by_null": self.values_nulled,
        }


# ==========================================================================
# Schema comparison
# ==========================================================================


def _altered(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    aspects = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    detail: dict[str, Any] = {"kind": after["type"], "aspects": aspects}
    if before.get("sql") != after.get("sql"):
        detail["before_sql"] = before.get("sql")
        detail["after_sql"] = after.get("sql")
    if "columns" in aspects:
        fields = ("type", "notnull", "default", "pk", "hidden")
        old = {c[0]: c for c in before.get("columns") or []}
        new = {c[0]: c for c in after.get("columns") or []}
        changes = []
        for name in sorted(set(old) | set(new)):
            if old.get(name) == new.get(name):
                continue
            changes.append({
                "column": name,
                "before": dict(zip(fields, old[name][1:], strict=True)) if name in old else None,
                "after": dict(zip(fields, new[name][1:], strict=True)) if name in new else None,
            })
        detail["columns"] = changes
    return detail


def _compare_schema(
    before: _Side, after: _Side, sink_for: Callable[[str], _Sink],
) -> None:
    for name in sorted(set(before.objects) | set(after.objects)):
        if name == _SEQUENCE_TABLE:
            continue  # created by SQLite itself; its rows are compared instead
        old, new = before.objects.get(name), after.objects.get(name)
        sink = sink_for(name)
        if new is None:
            sink.add(SCHEMA_OBJECT_DROPPED, name, kind=old["type"])
        elif old is None:
            sink.add(SCHEMA_OBJECT_ADDED, name, kind=new["type"], after_sql=new["sql"])
        elif old != new:
            sink.add(SCHEMA_OBJECT_ALTERED, name, **_altered(old, new))
        if new is not None and new.get("virtual") or old is not None and old.get("virtual"):
            sink.add(
                UNSUPPORTED_OBJECT, name,
                detail="virtual table: rows cannot be compared reliably",
            )


# ==========================================================================
# Row comparison
# ==========================================================================


def _stable_key(facts: dict[str, Any], conn: sqlite3.Connection, table: str) -> Optional[list[str]]:
    columns = facts["columns"]
    notnull = {c[0]: bool(c[2]) for c in columns}
    pk = [c for c in sorted(columns, key=lambda c: c[4]) if c[4] > 0]
    if pk:
        names = [c[0] for c in pk]
        rowid_alias = len(pk) == 1 and (pk[0][1] or "").upper() == "INTEGER"
        if rowid_alias or all(notnull[n] for n in names):
            return names
    candidates = []
    for r in conn.execute("SELECT * FROM pragma_index_list(?)", (table,)):
        if not r[2] or r[4]:
            continue
        keys = [
            k[2] for k in conn.execute(
                "SELECT * FROM pragma_index_xinfo(?) ORDER BY seqno", (r[1],)
            ) if k[5]
        ]
        if keys and all(k is not None and notnull.get(k) for k in keys):
            candidates.append((len(keys), r[1], keys))
    return min(candidates)[2] if candidates else None


def _data_columns(facts: dict[str, Any]) -> list[str]:
    return [c[0] for c in facts["columns"] if c[5] != 1]


def _render_row(columns: list[str], row: tuple[Cell, ...], codec: str) -> dict[str, Any]:
    return {c: _render(v, codec) for c, v in zip(columns, row, strict=True)}


def _compare_multiset(
    table: str, columns: list[str], before: _Side, after: _Side, sink: _Sink,
    loss: _Loss,
) -> tuple[int, int]:
    old = Counter(_rows(before.conn, table, columns))
    new = Counter(_rows(after.conn, table, columns))
    for row in sorted(set(old) | set(new)):
        if old[row] == new[row]:
            continue
        loss.rows_removed += max(0, old[row] - new[row])
        sink.add(
            ROW_MULTISET_CHANGED, table, count=abs(old[row] - new[row]),
            example={
                "row": _render_row(columns, row, before.codec),
                "before_count": old[row], "after_count": new[row],
            },
            key=None,
        )
    return sum(old.values()), sum(new.values())


def _compare_keyed(
    table: str, key: list[str], columns: list[str], before: _Side, after: _Side,
    sink: _Sink, loss: _Loss, added_keys: Optional[list[tuple[Cell, ...]]],
) -> Optional[tuple[int, int]]:
    """Keyed diff; ``None`` when a key turns out not unique (caller falls back)."""
    at = [columns.index(k) for k in key]
    old: dict[tuple[Cell, ...], tuple[Cell, ...]] = {}
    for row in _rows(before.conn, table, columns, key):
        k = tuple(row[i] for i in at)
        if k in old:
            return None
        old[k] = row
    rows_before = len(old)
    matched: set[tuple[Cell, ...]] = set()
    rows_after = 0
    for row in _rows(after.conn, table, columns, key):
        k = tuple(row[i] for i in at)
        rows_after += 1
        shown = _render_row(key, k, after.codec)
        prior = old.pop(k, None)
        if prior is None:
            if k in matched:
                return None
            matched.add(k)
            if added_keys is not None:
                added_keys.append(k)
            sink.add(ROW_ADDED, table, key=key, example={
                "key": shown, "row": _render_row(columns, row, after.codec),
            })
            continue
        matched.add(k)
        for i, column in enumerate(columns):
            if prior[i] == row[i]:
                continue
            if prior[i] != _NULL and row[i] == _NULL:
                loss.values_nulled += 1
            sink.add(VALUE_CHANGED, table, column=column, key=key, example={
                "key": shown,
                "before": _render(prior[i], before.codec),
                "after": _render(row[i], after.codec),
            })
    for k, row in old.items():
        loss.rows_removed += 1
        sink.add(ROW_DELETED, table, key=key, example={
            "key": _render_row(key, k, before.codec),
            "row": _render_row(columns, row, before.codec),
        })
    return rows_before, rows_after


def _count(conn: sqlite3.Connection, table: str, column: Optional[str] = None) -> int:
    what = f"count({_quote(column)})" if column else "count(*)"
    return conn.execute(f"SELECT {what} FROM {_quote(table)}").fetchone()[0]


def _compare_table(
    table: str, before: _Side, after: _Side, sink: _Sink, loss: _Loss,
    added_keys: Optional[list[tuple[Cell, ...]]] = None,
) -> dict[str, Any]:
    old, new = before.objects.get(table), after.objects.get(table)
    if old is None or new is None:
        if old is not None and not old.get("virtual"):
            removed = _count(before.conn, table)
            loss.rows_removed += removed
            return {"key": None, "rows_before": removed, "rows_after": 0}
        rows = _count(after.conn, table) if new is not None and not new.get("virtual") else 0
        return {"key": None, "rows_before": 0, "rows_after": rows}
    if old.get("virtual") or new.get("virtual"):
        return {"key": None, "rows_before": None, "rows_after": None}
    old_columns, new_columns = _data_columns(old), _data_columns(new)
    for column in old_columns:
        if column not in new_columns:
            loss.dropped_values += _count(before.conn, table, column)
    columns = [c for c in old_columns if c in new_columns]
    key = _stable_key(old, before.conn, table)
    if key is not None and all(k in columns for k in key):
        probe = _Sink(sink.cap)
        probe_loss = _Loss()
        counts = _compare_keyed(
            table, key, columns, before, after, probe, probe_loss, added_keys,
        )
        if counts is not None:
            for k, group in probe.groups.items():
                sink.groups.setdefault(k, group)
            loss.rows_removed += probe_loss.rows_removed
            loss.values_nulled += probe_loss.values_nulled
            return {"key": key, "rows_before": counts[0], "rows_after": counts[1]}
        if added_keys is not None:
            added_keys.clear()
    rows_before, rows_after = _compare_multiset(table, columns, before, after, sink, loss)
    return {"key": None, "rows_before": rows_before, "rows_after": rows_after}


def _sequence_rows(side: _Side) -> dict[bytes, Cell]:
    if _SEQUENCE_TABLE not in side.objects:
        return {}
    return {
        name[1]: seq
        for name, seq in _rows(side.conn, _SEQUENCE_TABLE, ["name", "seq"])
    }


# ==========================================================================
# Public entry point
# ==========================================================================


def _validate(declaration: ChangeDeclaration) -> dict[str, int]:
    owner: dict[str, int] = {}
    for index, change in enumerate(declaration.changes):
        if not isinstance(change, DeclaredChange):
            raise StoreCompareRefused(DECLARATION_INVALID, f"change {index} is not a DeclaredChange")
        if not change.objects or not all(isinstance(n, str) and n for n in change.objects):
            raise StoreCompareRefused(DECLARATION_INVALID, f"change {index} names no object")
        if change.assertion is not None and not callable(change.assertion):
            raise StoreCompareRefused(DECLARATION_INVALID, f"change {index} assertion is not callable")
        for name in change.objects:
            if name in owner:
                raise StoreCompareRefused(
                    DECLARATION_INVALID,
                    f"{name!r} is declared by change {owner[name]} and change {index}",
                )
            owner[name] = index
    return owner


def _run_assertion(change: DeclaredChange, before: _Side, after: _Side) -> tuple[str, list[str]]:
    factories = [(s.conn, s.conn.row_factory, s.conn.text_factory) for s in (before, after)]
    try:
        result = change.assertion(before.conn, after.conn)  # type: ignore[misc]
        if isinstance(result, (str, bytes)) or result is None:
            raise TypeError("an assertion returns an iterable of violation strings")
        violations = [str(v) for v in result]
    except Exception as error:  # fail closed: an assertion that breaks never holds
        return ASSERTION_FAILED, [f"{type(error).__name__}: {error}"]
    finally:
        # The next owner's assertion sees the connections as this one did.
        for conn, rows, text in factories:
            conn.row_factory, conn.text_factory = rows, text
    return (ASSERTION_VIOLATED if violations else "held"), violations


def compare_stores(
    before: str | Path,
    after: str | Path,
    declaration: ChangeDeclaration = ChangeDeclaration(),
    *,
    example_cap: int = DEFAULT_EXAMPLE_CAP,
) -> dict[str, Any]:
    """Compare two scratch store files; return a JSON-serializable report.

    ``report["verdict"]`` is ``BLOCK`` (any finding), else
    ``LOSS_CONSENT_REQUIRED`` (measured loss inside an intentional-loss
    change), else ``PASS``. Raises ``StoreCompareRefused`` before opening
    anything for a productive, missing or identical path or an invalid
    declaration. The same inputs always give the same report.
    """
    if type(example_cap) is not int or example_cap < 0:
        raise ValueError("example_cap must be a non-negative int")
    before_path, after_path = Path(os.path.abspath(before)), Path(os.path.abspath(after))
    _refuse_path(before_path, "before")
    _refuse_path(after_path, "after")
    if os.path.samefile(before_path, after_path):
        raise StoreCompareRefused(SAME_STORE_FILE, f"{before_path} is given as both sides")
    owner = _validate(declaration)

    findings = _Sink(example_cap)
    change_sinks = [_Sink(example_cap) for _ in declaration.changes]
    change_loss = [_Loss() for _ in declaration.changes]

    with ExitStack() as stack:
        b = _open(stack, before_path)
        a = _open(stack, after_path)

        def change_of(name: str) -> Optional[int]:
            if name in owner:
                return owner[name]
            facts = b.objects.get(name) or a.objects.get(name)
            if facts and facts["type"] == "index" and name.startswith(_AUTOINDEX_PREFIX):
                return owner.get(facts["table"])
            return None

        def sink_for(name: str) -> _Sink:
            index = change_of(name)
            return findings if index is None else change_sinks[index]

        for prop in _DATABASE_PROPERTIES:
            if b.properties[prop] != a.properties[prop]:
                findings.add(
                    DATABASE_PROPERTY_CHANGED, prop,
                    before=b.properties[prop], after=a.properties[prop],
                )
        _compare_schema(b, a, sink_for)

        tables: dict[str, dict[str, Any]] = {}
        names = sorted(
            n for n in set(b.objects) | set(a.objects)
            if (b.objects.get(n) or a.objects.get(n))["type"] == "table"
            and n != _SEQUENCE_TABLE
        )
        for name in names:
            index = change_of(name)
            if index is not None:
                info = _compare_table(name, b, a, change_sinks[index], change_loss[index])
                info["disposition"] = "declared"
            elif name == SCHEMA_VERSION_TABLE:
                added: list[tuple[Cell, ...]] = []
                probe = _Sink(example_cap)
                info = _compare_table(name, b, a, probe, _Loss(), added)
                for key, group in probe.groups.items():
                    if key[0] != ROW_ADDED:
                        findings.groups.setdefault(key, group)
                if info["key"] is None:
                    for key, group in probe.groups.items():
                        findings.groups.setdefault(key, group)
                else:
                    top = max((r[0] for r in _rows(b.conn, name, info["key"])), default=None)
                    for k in added:
                        if top is not None and not (k[0][0] == 1 and k[0] > top):
                            findings.add(
                                SCHEMA_VERSION_NOT_APPENDED, name,
                                example={"key": _render_row(info["key"], k, a.codec)},
                                highest_before=_render(top, b.codec),
                            )
                    info["rows_appended"] = len(added)
                info["disposition"] = "append_only"
            else:
                info = _compare_table(name, b, a, findings, _Loss())
                info["disposition"] = "preserve"
            tables[name] = info

        old_seq, new_seq = _sequence_rows(b), _sequence_rows(a)
        for seq_name in sorted(set(old_seq) | set(new_seq)):
            if old_seq.get(seq_name) == new_seq.get(seq_name):
                continue
            label = seq_name.decode(b.codec, errors="backslashreplace")
            index = owner.get(label)
            sink = findings if index is None else change_sinks[index]
            sink.add(VALUE_CHANGED, _SEQUENCE_TABLE, column="seq", key=["name"], example={
                "key": {"name": {"type": "text", "value": label}},
                "before": _render(old_seq.get(seq_name, _NULL), b.codec),
                "after": _render(new_seq.get(seq_name, _NULL), a.codec),
            })

        changes_out = []
        for index, change in enumerate(declaration.changes):
            blocks = []
            unknown = sorted(n for n in change.objects if n not in b.objects and n not in a.objects)
            if unknown:
                blocks.append({"code": DECLARED_OBJECT_UNKNOWN, "objects": unknown})
            if change.assertion is None:
                status, violations = DECLARED_WITHOUT_ASSERTION, []
            else:
                status, violations = _run_assertion(change, b, a)
            if status != "held":
                blocks.append({
                    "code": status, "violation_count": len(violations),
                    "violations": violations[:example_cap],
                })
            loss = change_loss[index]
            if loss.total() and not change.intentional_loss:
                blocks.append({"code": UNDECLARED_LOSS, **loss.as_dict()})
            label = ",".join(sorted(change.objects))
            for block in blocks:
                detail = {k: v for k, v in block.items() if k != "code"}
                findings.add(block["code"], label, change=index, **detail)
            changes_out.append({
                "index": index,
                "objects": sorted(change.objects),
                "reason": change.reason,
                "intentional_loss": change.intentional_loss,
                "assertion": status,
                "blocked": bool(blocks),
                "differences": change_sinks[index].render(),
                "loss": loss.as_dict(),
            })

        rendered = findings.render()
        if rendered:
            verdict = BLOCK
        elif any(
            c.intentional_loss and change_loss[i].total()
            for i, c in enumerate(declaration.changes)
        ):
            verdict = LOSS_CONSENT_REQUIRED
        else:
            verdict = PASS
        return {
            "report_version": REPORT_VERSION,
            "verdict": verdict,
            "before": {"path": str(before_path), **b.properties},
            "after": {"path": str(after_path), **a.properties},
            "example_cap": example_cap,
            "counts": {
                "findings": len(rendered),
                "tables": len(tables),
                "rows_before": sum(t["rows_before"] or 0 for t in tables.values()),
                "rows_after": sum(t["rows_after"] or 0 for t in tables.values()),
            },
            "findings": rendered,
            "changes": changes_out,
            "tables": tables,
        }


# ==========================================================================
# Public names of the connection-taking schema reads (BL-194 AP B1-2)
# ==========================================================================
# For a reader that holds its own read-only connection (Epoptis
# database_reporting): the same objects, so the same behaviour as the
# comparison above.

#: The database properties a comparison reads (``PRAGMA <name>``).
DATABASE_PROPERTIES = _DATABASE_PROPERTIES
#: The table SQLite creates for AUTOINCREMENT; its schema is not compared.
SEQUENCE_TABLE = _SEQUENCE_TABLE
#: ``schema_objects(conn)``: name -> facts of every schema object but ``sqlite_stat*``.
schema_objects = _schema
#: ``object_alteration(before, after)``: the aspects (and column changes) of one altered object.
object_alteration = _altered
