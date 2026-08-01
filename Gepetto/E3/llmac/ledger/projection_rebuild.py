# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Projection Rebuild"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/projection_rebuild.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-01"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Reading the spine back, and the two-database rebuild contract: replay a live ledger into a
#   fresh scratch database and prove parity there. Never rebuilds in place. The projector owns
#   the transform and the write path; this module drives them over a whole ledger.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-projection-rebuild-001"
# Visibility: "Visible"
# Calls: ["E3.Llmac.Ledger.Projector", "E3.Llmac.Ledger.Connection"]
# DependsOn: []
# ---

"""Rebuild is a two-database operation on purpose: the live ledger opens read-only and stays
the event source, a fresh `.scratch.db` receives the replay, parity is proven there. A projector
that could write the database it is verifying could not verify it.

Imports run one way -- this module imports the projector, never the reverse. Replay needs the
version gate, the spine insert and the row transform, so it reaches into `projector` for them;
a re-export pointing back would close a cycle. There is deliberately no facade.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
# Bound here at import, so monkeypatch.setattr(projector, ...) does not reach
# this module; a test that needs to replace one of these patches it here.
from Gepetto.E3.llmac.ledger.projector import (
    AUTHORITATIVE_TABLES,
    EVENT_COLUMNS,
    ProjectorError,
    insert_projections,
    insert_stored_event,
    project_event,
    require_projection_version,
)


def iter_stored_events(conn: sqlite3.Connection) -> Iterator[ev.StoredEvent]:
    """Every event in ledger_seq order -- the one replay order there is."""
    cursor = conn.execute(
        f"SELECT ledger_seq, {', '.join(EVENT_COLUMNS)} "
        f"FROM {conn_mod.EVENTS_TABLE} ORDER BY ledger_seq"
    )
    for row in cursor:
        values = {column: row[column] for column in EVENT_COLUMNS}
        values["event_schema_version"] = int(values["event_schema_version"])
        values["payload"] = json.loads(values["payload"])
        yield ev.StoredEvent(ledger_seq=int(row["ledger_seq"]), **values)


def _stored_as_event(stored: ev.StoredEvent) -> ev.LedgerEvent:
    return ev.LedgerEvent(
        event_class=stored.event_class,
        event_schema_version=stored.event_schema_version,
        authority_ref=stored.authority_ref,
        payload=stored.payload,
        payload_digest=stored.payload_digest,
        event_digest=stored.event_digest,
        supersedes_event_ref=stored.supersedes_event_ref,
        operation_id=stored.operation_id,
    )


# Parity


@dataclass(frozen=True)
class TableDifference:
    table: str
    only_in_source: tuple[tuple, ...]
    only_in_target: tuple[tuple, ...]
    source_count: int
    target_count: int


@dataclass(frozen=True)
class RebuildReport:
    scratch_path: Path
    event_count: int
    projection_schema_version: int
    parity_ok: bool
    differences: tuple[TableDifference, ...]
    source_file_digest_before: str
    source_file_digest_after: str

    @property
    def source_untouched(self) -> bool:
        return self.source_file_digest_before == self.source_file_digest_after


def _row_sort_key(row: tuple) -> str:
    """Total and type-stable: None next to a string is a TypeError under plain sorting."""
    return json.dumps(list(row), sort_keys=True, default=str)


def _table_rows(conn: sqlite3.Connection, table: str) -> list[tuple]:
    cursor = conn.execute(f"SELECT * FROM {table}")
    columns = [d[0] for d in cursor.description]
    ordered = sorted(range(len(columns)), key=lambda i: columns[i])
    rows = [tuple(row[i] for i in ordered) for row in cursor.fetchall()]
    return sorted(rows, key=_row_sort_key)


# How many differing rows a parity report carries per table; the count is always exact.
DIFFERENCE_SAMPLE = 10


def compare_tables(
    source: sqlite3.Connection,
    target: sqlite3.Connection,
    tables: tuple[str, ...] = AUTHORITATIVE_TABLES,
) -> tuple[TableDifference, ...]:
    """Multiset comparison per table: a duplicated row is a difference, not a match."""
    differences: list[TableDifference] = []
    for table in tables:
        left = _table_rows(source, table)
        right = _table_rows(target, table)
        if left == right:
            continue
        remaining = list(right)
        only_left: list[tuple] = []
        for row in left:
            if row in remaining:
                remaining.remove(row)
            else:
                only_left.append(row)
        differences.append(
            TableDifference(
                table=table,
                only_in_source=tuple(only_left[:DIFFERENCE_SAMPLE]),
                only_in_target=tuple(remaining[:DIFFERENCE_SAMPLE]),
                source_count=len(left),
                target_count=len(right),
            )
        )
    return tuple(differences)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replay_into(
    scratch_path: Path, stored_events: list[ev.StoredEvent]
) -> dict[str, int]:
    """Replay events into an already-migrated scratch database, in one transaction."""
    written: dict[str, int] = {}
    with conn_mod.rebuild_session(scratch_path) as conn:
        require_projection_version(conn)
        conn.execute("BEGIN")
        try:
            for stored in stored_events:
                # Replay is also verification: a row whose identity does not reproduce
                # would otherwise be copied forward as though it were sound.
                ev.verify_stored_identity(stored)
                insert_stored_event(conn, stored)
                rows = project_event(_stored_as_event(stored), stored.ledger_seq)
                for table, count in insert_projections(conn, rows).items():
                    written[table] = written.get(table, 0) + count
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return written


def rebuild(
    live_db_path: str | Path,
    scratch_dir: str | Path,
    *,
    migrations_dir: str | Path | None = None,
    target_version: int | None = None,
) -> RebuildReport:
    """Replay the live ledger into a fresh scratch database and prove parity there.

    The live database is opened read-only and its file digest is taken before and after, so
    "no cutover happened" is a measured fact rather than a claim. No caller can turn this
    into an in-place rebuild.
    """
    live = Path(live_db_path)
    if not live.is_file():
        raise ProjectorError(f"ledger database not found: {live}")
    digest_before = _file_digest(live)

    scratch = conn_mod.scratch_db_path(scratch_dir)
    if scratch.exists():
        raise ProjectorError(
            f"scratch database already exists: {scratch}; a rebuild starts empty"
        )
    scratch.parent.mkdir(parents=True, exist_ok=True)

    with conn_mod.read_session(live) as source:
        require_projection_version(source)
        stored_events = list(iter_stored_events(source))

    conn_mod.apply_migrations(
        scratch, migrations_dir=migrations_dir, target=target_version
    )
    replay_into(scratch, stored_events)

    with conn_mod.read_session(live) as source, conn_mod.read_session(scratch) as target:
        differences = compare_tables(source, target)
        version = require_projection_version(target)

    return RebuildReport(
        scratch_path=scratch,
        event_count=len(stored_events),
        projection_schema_version=version,
        parity_ok=not differences,
        differences=differences,
        source_file_digest_before=digest_before,
        source_file_digest_after=_file_digest(live),
    )
