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

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projector


class WriterError(RuntimeError):
    """An append could not be performed."""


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

    `operation_id` is the caller's, generated at the top of the execution stack and passed
    down, so an automatic retry appends the same decision rather than a second one.
    """
    event = ev.build_event(
        event_class=event_class,
        authority_ref=authority_ref,
        payload=payload,
        event_schema_version=event_schema_version,
        supersedes_event_ref=supersedes_event_ref,
        operation_id=operation_id,
    )
    if recorded_at is None:
        stamp = _now_iso()
    elif isinstance(recorded_at, str) and recorded_at:
        stamp = recorded_at
    else:
        raise WriterError(f"recorded_at must be a non-empty string, got {recorded_at!r}")

    with conn_mod.append_session(db_path) as conn:
        projector.require_projection_version(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing = _existing_seq(conn, event.event_digest)
            if existing is not None:
                conn.execute("COMMIT")
                return AppendResult(
                    event_digest=event.event_digest,
                    payload_digest=event.payload_digest,
                    ledger_seq=existing,
                    inserted=False,
                )
            if event.supersedes_event_ref is not None:
                target = _existing_seq(conn, event.supersedes_event_ref)
                if target is None:
                    raise WriterError(
                        f"supersedes_event_ref {event.supersedes_event_ref} names no event "
                        f"in this ledger; supersession points backwards only"
                    )
            ledger_seq = projector.insert_event(conn, event, stamp)
            written = projector.insert_projections(
                conn, projector.project_event(event, ledger_seq)
            )
            conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            # A concurrent writer won the race; the ledger already holds this fact.
            duplicate = _existing_seq(conn, event.event_digest)
            if duplicate is not None:
                return AppendResult(
                    event_digest=event.event_digest,
                    payload_digest=event.payload_digest,
                    ledger_seq=duplicate,
                    inserted=False,
                )
            raise WriterError(f"the ledger refused the event: {exc}") from exc
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    return AppendResult(
        event_digest=event.event_digest,
        payload_digest=event.payload_digest,
        ledger_seq=ledger_seq,
        inserted=True,
        projection_rows=written,
    )
