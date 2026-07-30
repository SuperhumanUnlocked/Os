# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Effective-State Reads"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/views.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   The read API over the effective-state views: what holds now per business identity, with
#   superseded readings still present in the base tables. Read-only throughout; every listing
#   is ordered so two reads of one ledger agree.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-views-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""What holds now is a question with one answer, so it is answered in SQL once (migration 002)
and read here rather than reassembled per caller. Two things make a reading stale -- its event
was superseded, or a later event restated the same identity -- and the views resolve both.

Rows come back as plain dicts, not `sqlite3.Row`: a caller that indexed the driver's row type
would be depending on the storage engine. Structured columns come back as their canonical JSON
text, because that text is what a parity fixture compares; `decode_observation` is offered for
the one column where a typed value is the obvious want.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev

VIEW_SUFFIX = "_effective"

EFFECTIVE_VIEWS = tuple(
    f"{table}{VIEW_SUFFIX}" for table in conn_mod.AUTHORITATIVE_TABLES
)


@dataclass(frozen=True)
class LedgerHead:
    """The spine's current extent. Counted over every event, superseded ones included: a
    backup watermark that skipped superseded events would not be a backup."""

    ledger_seq: int
    event_count: int
    head_event_digest: str | None

    @property
    def is_empty(self) -> bool:
        return self.event_count == 0


@contextmanager
def open_ledger(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """A read-only ledger connection for the read API."""
    with conn_mod.read_session(db_path) as conn:
        yield conn


def _rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _one(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return None if row is None else dict(row)


def ledger_head(conn: sqlite3.Connection) -> LedgerHead:
    row = conn.execute(
        f"SELECT ledger_seq, event_digest FROM {conn_mod.EVENTS_TABLE} "
        f"ORDER BY ledger_seq DESC LIMIT 1"
    ).fetchone()
    count = int(
        conn.execute(f"SELECT COUNT(*) FROM {conn_mod.EVENTS_TABLE}").fetchone()[0]
    )
    if row is None:
        return LedgerHead(ledger_seq=0, event_count=count, head_event_digest=None)
    return LedgerHead(
        ledger_seq=int(row["ledger_seq"]),
        event_count=count,
        head_event_digest=row["event_digest"],
    )


# ==========================================================================
# Events
# ==========================================================================


def effective_events(
    conn: sqlite3.Connection, *, event_class: str | None = None
) -> list[dict]:
    """Events no later event superseded, oldest first."""
    if event_class is None:
        return _rows(conn, "SELECT * FROM events_effective ORDER BY ledger_seq")
    return _rows(
        conn,
        "SELECT * FROM events_effective WHERE event_class = ? ORDER BY ledger_seq",
        (event_class,),
    )


def superseded_events(conn: sqlite3.Connection) -> list[dict]:
    """The other side of the same coin: history, still fully readable."""
    return _rows(
        conn,
        f"SELECT * FROM {conn_mod.EVENTS_TABLE} e WHERE EXISTS ("
        f"  SELECT 1 FROM {conn_mod.EVENTS_TABLE} s "
        f"  WHERE s.supersedes_event_ref = e.event_digest) ORDER BY e.ledger_seq",
    )


def event_by_digest(conn: sqlite3.Connection, event_digest: str) -> dict | None:
    return _one(
        conn,
        f"SELECT * FROM {conn_mod.EVENTS_TABLE} WHERE event_digest = ?",
        (event_digest,),
    )


def is_superseded(conn: sqlite3.Connection, event_digest: str) -> bool:
    row = conn.execute(
        f"SELECT 1 FROM {conn_mod.EVENTS_TABLE} WHERE supersedes_event_ref = ? LIMIT 1",
        (event_digest,),
    ).fetchone()
    return row is not None


# ==========================================================================
# Projections
# ==========================================================================


def effective_subjects(conn: sqlite3.Connection) -> list[dict]:
    return _rows(conn, "SELECT * FROM subjects_effective ORDER BY subject_id")


def effective_subject(conn: sqlite3.Connection, subject_id: str) -> dict | None:
    return _one(
        conn, "SELECT * FROM subjects_effective WHERE subject_id = ?", (subject_id,)
    )


def effective_subject_snapshot(
    conn: sqlite3.Connection, subject_id: str
) -> dict | None:
    return _one(
        conn,
        "SELECT * FROM subject_snapshots_effective WHERE subject_id = ?",
        (subject_id,),
    )


def effective_campaigns(
    conn: sqlite3.Connection, *, subject_id: str | None = None
) -> list[dict]:
    if subject_id is None:
        return _rows(conn, "SELECT * FROM campaigns_effective ORDER BY campaign_id")
    return _rows(
        conn,
        "SELECT * FROM campaigns_effective WHERE subject_id = ? ORDER BY campaign_id",
        (subject_id,),
    )


def effective_campaign(conn: sqlite3.Connection, campaign_id: str) -> dict | None:
    return _one(
        conn, "SELECT * FROM campaigns_effective WHERE campaign_id = ?", (campaign_id,)
    )


def effective_runs(
    conn: sqlite3.Connection,
    *,
    campaign_id: str | None = None,
    subject_id: str | None = None,
) -> list[dict]:
    clauses, params = [], []
    if campaign_id is not None:
        clauses.append("campaign_id = ?")
        params.append(campaign_id)
    if subject_id is not None:
        clauses.append("subject_id = ?")
        params.append(subject_id)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return _rows(
        conn,
        f"SELECT * FROM runs_effective{where} ORDER BY ledger_seq, run_event_id",
        tuple(params),
    )


def effective_run(conn: sqlite3.Connection, run_event_id: str) -> dict | None:
    return _one(
        conn, "SELECT * FROM runs_effective WHERE run_event_id = ?", (run_event_id,)
    )


def effective_observations(
    conn: sqlite3.Connection, run_event_id: str
) -> list[dict]:
    """Every key's current reading for one run, key order."""
    return _rows(
        conn,
        "SELECT * FROM run_observations_effective WHERE run_event_id = ? "
        "ORDER BY observation_key",
        (run_event_id,),
    )


def decode_observation(row: dict) -> object:
    """The typed value behind a stored reading. Text is text; the rest round-trips
    through the canonical form it was written in."""
    kind = row["value_kind"]
    text = row["value_text"]
    if kind == ev.VALUE_KIND_TEXT:
        return text
    if kind == ev.VALUE_KIND_BOOLEAN:
        return text == "true"
    if kind == ev.VALUE_KIND_INTEGER:
        return int(text)
    if kind == ev.VALUE_KIND_REAL:
        return float(text)
    return json.loads(text)


def effective_source_artifacts(
    conn: sqlite3.Connection,
    *,
    evidence_eligible: bool | None = None,
    provenance_status: str | None = None,
) -> list[dict]:
    clauses, params = [], []
    if evidence_eligible is not None:
        clauses.append("evidence_eligible = ?")
        params.append(1 if evidence_eligible else 0)
    if provenance_status is not None:
        clauses.append("provenance_status = ?")
        params.append(provenance_status)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return _rows(
        conn,
        f"SELECT * FROM source_artifacts_effective{where} ORDER BY artifact_ref",
        tuple(params),
    )


def effective_devices(conn: sqlite3.Connection) -> list[dict]:
    return _rows(conn, "SELECT * FROM devices_effective ORDER BY device_id")


def effective_device(conn: sqlite3.Connection, device_id: str) -> dict | None:
    return _one(
        conn, "SELECT * FROM devices_effective WHERE device_id = ?", (device_id,)
    )


def effective_overlays(
    conn: sqlite3.Connection,
    *,
    target_kind: str | None = None,
    target_ref: str | None = None,
    overlay_kind: str | None = None,
) -> list[dict]:
    """Overlays that currently hold. Different kinds on one target all stand."""
    clauses, params = [], []
    for column, value in (
        ("target_kind", target_kind),
        ("target_ref", target_ref),
        ("overlay_kind", overlay_kind),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return _rows(
        conn,
        f"SELECT * FROM overlay_records_effective{where} "
        f"ORDER BY target_kind, target_ref, overlay_kind",
        tuple(params),
    )
