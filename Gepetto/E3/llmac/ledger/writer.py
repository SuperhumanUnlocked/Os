# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Writer"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/writer.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   append_event(): the sole production append path. Validates, canonicalizes, derives both
#   digests, and writes the event row plus every projection row in one transaction. A repeated
#   event_digest is a reported no-op, never a second event.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-writer-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""One transaction, or nothing. An event whose projections failed to write would be truth the
read model cannot see, so the spine row and every projection row commit together or not at all.

Idempotency is structural rather than defensive: identity excludes the clock, so re-ingesting a
fact reproduces its digest, the UNIQUE index catches it, and the caller is told it was already
recorded. Nothing is overwritten to make that true.

`recorded_at` is accepted from the caller so a replay or a test can pin it. It is recording
metadata and never reaches either digest, so pinning it cannot change an identity.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector


class WriterError(RuntimeError):
    """An append could not be performed. `code` names which refusal, when there is one.

    The message keeps the code as its prefix so an operator reading a traceback still sees it;
    the attribute exists so a caller never has to read the message back to find out.
    """

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class AppendResult:
    """What the append did. `inserted=False` is the idempotent no-op, not a failure."""

    event_digest: str
    payload_digest: str
    ledger_seq: int
    inserted: bool
    projection_rows: dict[str, int] = field(default_factory=dict)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _existing_seq(conn: sqlite3.Connection, event_digest: str) -> int | None:
    row = conn.execute(
        f"SELECT ledger_seq FROM {conn_mod.EVENTS_TABLE} WHERE event_digest = ?",
        (event_digest,),
    ).fetchone()
    return None if row is None else int(row[0])


# The ledger moved under this caller: another writer holds the business key it aimed at.
# Only ever claimed from a read that FOUND the holder.
COMMAND_STALE = "COMMAND_STALE"
# The database refused and no conflicting key was found. Says nothing about the caller's work,
# so nothing downstream may record it as an outcome.
LEDGER_INTEGRITY_ERROR = "LEDGER_INTEGRITY_ERROR"
# This database's own class vocabulary does not contain the class -- the schema is behind the
# code. Raised from an explicit check, never inferred from a constraint failure.
EVENT_CLASS_NOT_ADMITTED = "EVENT_CLASS_NOT_ADMITTED"

# A group is written in this order whatever order the caller supplied. Only the pairs that
# genuinely depend on each other are ordered; everything else keeps the caller's sequence.
_MUST_PRECEDE: tuple[tuple[str, str], ...] = (
    # The authorization projection resolves its ordinal from the hypothesis row, inside the
    # same transaction, so the hypothesis has to be inserted first.
    (ev.CLASS_HYPOTHESIS_SEALED, ev.CLASS_HYPOTHESIS_AUTHORIZATION_SEALED),
    # The terminal event anchors an accepted command; accepting after terminating is not a
    # lifecycle this ledger can hold.
    (ev.CLASS_CAMPAIGN_COMMAND_ACCEPTED, ev.CLASS_CAMPAIGN_COMMAND_TERMINATED),
)


@dataclass(frozen=True)
class GroupResult:
    """One transaction's worth of appends. `inserted` counts only what this call wrote."""

    results: tuple[AppendResult, ...]
    inserted: int

    @property
    def event_digests(self) -> tuple[str, ...]:
        return tuple(r.event_digest for r in self.results)


def _order_group(events: list[ev.LedgerEvent]) -> list[ev.LedgerEvent]:
    """Derive the insertion order, or refuse. Refusing beats silently reordering a caller
    that believed its sequence meant something."""
    position = {id(e): index for index, e in enumerate(events)}
    for first, second in _MUST_PRECEDE:
        firsts = [e for e in events if e.event_class == first]
        seconds = [e for e in events if e.event_class == second]
        if not firsts or not seconds:
            continue
        if min(position[id(e)] for e in firsts) > min(position[id(e)] for e in seconds):
            raise WriterError(
                f"group is mis-ordered: {second} precedes {first}, which it depends on. "
                f"The group is refused rather than reordered."
            )
    return events


def _validate_group(events: list[ev.LedgerEvent]) -> None:
    """Every cross-event reference, checked before the first INSERT."""
    if not events:
        raise WriterError("an event group must carry at least one event")
    digests = [e.event_digest for e in events]
    duplicates = sorted({d for d in digests if digests.count(d) > 1})
    if duplicates:
        raise WriterError(
            f"group carries the same event twice: {', '.join(d[:12] for d in duplicates)}"
        )
    within = set(digests)
    for event in events:
        ref = event.supersedes_event_ref
        if ref is not None and ref in within:
            raise WriterError(
                f"{event.event_class} supersedes {ref[:12]}, an event of its own group; "
                f"supersession points at an event the ledger already holds"
            )
    _order_group(events)


def _require_admission(
    conn: sqlite3.Connection, events: list[ev.LedgerEvent]
) -> None:
    """What this database will accept, asked before the first insert rather than inferred from
    the constraint failure afterwards. SQLite answers UNIQUE, CHECK, FK and NOT NULL with one
    exception type, so a class the schema does not know is unrecognisable once it is thrown."""
    admitted = projector.admitted_event_classes(conn)
    unadmitted = sorted({e.event_class for e in events if e.event_class not in admitted})
    if unadmitted:
        raise WriterError(
            f"{EVENT_CLASS_NOT_ADMITTED}: this ledger does not admit event class(es) "
            f"{', '.join(unadmitted)}; the schema is behind the code and nothing was attempted",
            EVENT_CLASS_NOT_ADMITTED,
        )

    wanted: set[str] = set()
    for event in events:
        wanted |= projector.projected_tables(event)
    unregistered = sorted(wanted - set(conn_mod.PROJECTION_TABLES))
    if unregistered:
        raise WriterError(
            f"{LEDGER_INTEGRITY_ERROR}: no such projection table(s): "
            f"{', '.join(unregistered)}",
            LEDGER_INTEGRITY_ERROR,
        )
    present = {
        row["name"]
        for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
    }
    missing = sorted(wanted - present)
    if missing:
        raise WriterError(
            f"{LEDGER_INTEGRITY_ERROR}: this ledger carries no projection table "
            f"{', '.join(missing)}; the schema is behind the code",
            LEDGER_INTEGRITY_ERROR,
        )


@dataclass(frozen=True)
class _UniqueIndex:
    name: str
    columns: tuple[str, ...]
    predicate: str | None


# Everything after the index's own WHERE is its partial predicate. Read from the schema rather
# than restated here: the partial indexes ARE the business keys that can legitimately conflict.
_PARTIAL_INDEX_RE = re.compile(r"\bWHERE\b(?P<predicate>.+)$", re.IGNORECASE | re.DOTALL)


def _unique_indexes(conn: sqlite3.Connection, table: str) -> list[_UniqueIndex]:
    found: list[_UniqueIndex] = []
    for row in conn.execute(f"PRAGMA index_list({table})").fetchall():
        if not row["unique"]:
            continue
        columns = tuple(
            info["name"]
            for info in conn.execute(f"PRAGMA index_info({row['name']})").fetchall()
            if info["name"] is not None
        )
        if not columns:
            continue
        definition = conn.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'index' AND name = ?", (row["name"],)
        ).fetchone()
        predicate = None
        if definition is not None and definition["sql"] is not None:
            match = _PARTIAL_INDEX_RE.search(definition["sql"])
            predicate = None if match is None else match.group("predicate").strip()
        found.append(_UniqueIndex(row["name"], columns, predicate))
    return found


def _index_holder(
    conn: sqlite3.Connection, table: str, index: _UniqueIndex, row: dict
) -> str | None:
    """The origin event of a row already occupying this key, or None."""
    # A NULL never collides in a SQLite unique index, and a column the row does not carry
    # cannot be compared at all -- neither is a demonstration.
    if any(column not in row or row[column] is None for column in index.columns):
        return None
    where = " AND ".join(f"{column} = ?" for column in index.columns)
    if index.predicate:
        where = f"{where} AND ({index.predicate})"
    found = conn.execute(
        f"SELECT origin_event_digest FROM {table} WHERE {where} LIMIT 1",
        tuple(row[column] for column in index.columns),
    ).fetchone()
    return None if found is None else found["origin_event_digest"]


def _demonstrate_conflict(
    db_path: str | Path, events: list[ev.LedgerEvent]
) -> str | None:
    """Find the row that refused this group, or return None and let the caller say so.

    Read on a second connection: the append surface denies PRAGMA, and the index metadata is
    what makes the demonstration schema-derived rather than a restated key list.
    """
    try:
        with conn_mod.read_session(Path(db_path)) as conn:
            for event in events:
                seq = _existing_seq(conn, event.event_digest)
                if seq is not None:
                    return (
                        f"{event.event_class} {event.event_digest[:12]} is already at "
                        f"ledger_seq {seq}"
                    )
            for event in events:
                try:
                    rows = projector.project_event(event, 0)
                except Exception:  # noqa: BLE001 - an underivable row demonstrates nothing
                    continue
                for table, table_rows in rows.items():
                    for row in table_rows:
                        for index in _unique_indexes(conn, table):
                            holder = _index_holder(conn, table, index, row)
                            if holder is not None and holder != event.event_digest:
                                key = ", ".join(
                                    f"{column}={row[column]!r}" for column in index.columns
                                )
                                return (
                                    f"{table}.{index.name} already holds {key} for event "
                                    f"{holder[:12]}"
                                )
    except sqlite3.Error:
        return None
    return None


def _append_group(
    db_path: str | Path, events: list[ev.LedgerEvent], stamp: str
) -> GroupResult:
    """The one mechanism. Validate everything, then one transaction, then commit or nothing."""
    _validate_group(events)
    ordered = _order_group(events)

    with conn_mod.append_session(db_path) as conn:
        projector.require_projection_version(conn)
        _require_admission(conn, ordered)
        conn.execute("BEGIN IMMEDIATE")
        results: list[AppendResult] = []
        try:
            for event in ordered:
                existing = _existing_seq(conn, event.event_digest)
                if existing is not None:
                    results.append(AppendResult(
                        event_digest=event.event_digest,
                        payload_digest=event.payload_digest,
                        ledger_seq=existing,
                        inserted=False,
                    ))
                    continue
                if event.supersedes_event_ref is not None:
                    if _existing_seq(conn, event.supersedes_event_ref) is None:
                        raise WriterError(
                            f"supersedes_event_ref {event.supersedes_event_ref} names no event "
                            f"in this ledger; supersession points backwards only"
                        )
                ledger_seq = projector.insert_event(conn, event, stamp)
                written = projector.insert_projections(
                    conn, projector.project_event(event, ledger_seq)
                )
                results.append(AppendResult(
                    event_digest=event.event_digest,
                    payload_digest=event.payload_digest,
                    ledger_seq=ledger_seq,
                    inserted=True,
                    projection_rows=written,
                ))
            conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            if len(ordered) == 1:
                # Single-event race: the ledger already holds this fact.
                duplicate = _existing_seq(conn, ordered[0].event_digest)
                if duplicate is not None:
                    return GroupResult(
                        results=(AppendResult(
                            event_digest=ordered[0].event_digest,
                            payload_digest=ordered[0].payload_digest,
                            ledger_seq=duplicate,
                            inserted=False,
                        ),),
                        inserted=0,
                    )
            # One exception type covers UNIQUE, CHECK, FK and NOT NULL, so `exc` cannot say
            # which happened: it is carried for diagnosis, and the code comes from the read.
            demonstration = _demonstrate_conflict(db_path, ordered)
            if demonstration is not None:
                raise WriterError(
                    f"{COMMAND_STALE}: the ledger moved under this group and wrote no row; "
                    f"{demonstration}",
                    COMMAND_STALE,
                ) from exc
            raise WriterError(
                f"{LEDGER_INTEGRITY_ERROR}: the ledger refused the group and wrote no row, and "
                f"no conflicting business key was found, so this is not a lost race: {exc}",
                LEDGER_INTEGRITY_ERROR,
            ) from exc
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    return GroupResult(
        results=tuple(results), inserted=sum(1 for r in results if r.inserted)
    )


def _stamp_of(recorded_at: str | None) -> str:
    if recorded_at is None:
        return _now_iso()
    if isinstance(recorded_at, str) and recorded_at:
        return recorded_at
    raise WriterError(f"recorded_at must be a non-empty string, got {recorded_at!r}")


def append_event(
    db_path: str | Path,
    *,
    event_class: str,
    authority_ref: object,
    payload: object,
    event_schema_version: int = ev.EVENT_SCHEMA_VERSION,
    supersedes_event_ref: object | None = None,
    operation_id: object | None = None,
    recorded_at: str | None = None,
) -> AppendResult:
    """Append one event and all of its projections atomically.

    The single-event special case of `append_event_group`. `operation_id` is the caller's,
    generated at the top of the execution stack and passed down, so an automatic retry
    appends the same decision rather than a second one.
    """
    event = ev.build_event(
        event_class=event_class,
        authority_ref=authority_ref,
        payload=payload,
        event_schema_version=event_schema_version,
        supersedes_event_ref=supersedes_event_ref,
        operation_id=operation_id,
    )
    return _append_group(db_path, [event], _stamp_of(recorded_at)).results[0]


def append_event_group(
    db_path: str | Path,
    events: list[dict],
    *,
    recorded_at: str | None = None,
) -> GroupResult:
    """Append several events and every projection they produce, in ONE transaction.

    Each entry is the keyword set `append_event` takes. Every event is built and every
    cross-event reference checked before the first INSERT, the insertion order is derived
    or the group is refused, and a fault anywhere leaves zero rows behind.
    """
    built = [
        ev.build_event(
            event_class=entry["event_class"],
            authority_ref=entry["authority_ref"],
            payload=entry["payload"],
            event_schema_version=entry.get(
                "event_schema_version", ev.EVENT_SCHEMA_VERSION
            ),
            supersedes_event_ref=entry.get("supersedes_event_ref"),
            operation_id=entry.get("operation_id"),
        )
        for entry in events
    ]
    return _append_group(db_path, built, _stamp_of(recorded_at))
