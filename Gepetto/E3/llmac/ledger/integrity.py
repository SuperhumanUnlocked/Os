# ---
# Header_Standard: "V1.4"
# Title: "LLMAC Ledger Integrity Verification"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Ledger"
# FilePath: "Gepetto/E3/llmac/ledger/integrity.py"
# Layer: "Domain"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-30"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Six ledger-integrity checks -- digests, uniqueness, sequence, supersession, authority,
#   projection parity via scratch rebuild -- and the SemanticCheck adapter the persistence
#   export gate binds for the llmac_ledger role.
# Version: "0.1.0"
# DocID: "e3-llmac-ledger-integrity-001"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""A restored ledger looks exactly like a sound one until you ask it to reproduce itself.
These six checks ask, and each asks something the others cannot.

Digests catch content that changed under an identity. Uniqueness catches two events claiming
one identity. Sequence catches a gap where an event was removed. Supersession catches a chain
pointing at nothing. Authority catches an event the contract would refuse today. Parity catches
a projection that no longer follows from the events it claims to derive from -- the one failure
the first five are all blind to, because every event can be individually perfect while the
derived rows are wrong.

Parity runs through the existing two-database rebuild, so the live file is opened read-only and
verification never becomes the thing that damages what it verifies.
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from Gepetto.E3.llmac.ledger import connection as conn_mod
from Gepetto.E3.llmac.ledger import events as ev
from Gepetto.E3.llmac.ledger import projection_rebuild

CHECK_EVENT_DIGESTS = "event_digests"
CHECK_DIGEST_UNIQUENESS = "digest_uniqueness"
CHECK_SEQUENCE_CONTINUITY = "sequence_continuity"
CHECK_SUPERSEDES_CHAINS = "supersedes_chains"
CHECK_AUTHORITY_REFS = "authority_refs"
CHECK_PROJECTION_PARITY = "projection_parity"

CHECKS = (
    CHECK_EVENT_DIGESTS,
    CHECK_DIGEST_UNIQUENESS,
    CHECK_SEQUENCE_CONTINUITY,
    CHECK_SUPERSEDES_CHAINS,
    CHECK_AUTHORITY_REFS,
    CHECK_PROJECTION_PARITY,
)

# How many failing instances a report carries per check; counts stay exact.
FAILURE_SAMPLE = 10


@dataclass(frozen=True)
class CheckOutcome:
    name: str
    passed: bool
    examined: int
    failures: tuple[str, ...] = ()
    detail: str = ""


@dataclass
class IntegrityReport:
    db_path: Path
    event_count: int = 0
    outcomes: list[CheckOutcome] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(outcome.passed for outcome in self.outcomes)

    @property
    def failed(self) -> tuple[CheckOutcome, ...]:
        return tuple(o for o in self.outcomes if not o.passed)


def _stored_events(conn: sqlite3.Connection) -> list[ev.StoredEvent]:
    return list(projection_rebuild.iter_stored_events(conn))


def _check_digests(events: list[ev.StoredEvent]) -> CheckOutcome:
    failures = []
    for stored in events:
        try:
            ev.verify_stored_identity(stored)
        except ev.EventContractError as exc:
            failures.append(str(exc))
    return CheckOutcome(
        name=CHECK_EVENT_DIGESTS,
        passed=not failures,
        examined=len(events),
        failures=tuple(failures[:FAILURE_SAMPLE]),
        detail=f"{len(events) - len(failures)}/{len(events)} events reproduce both digests",
    )


def _check_uniqueness(conn: sqlite3.Connection, events: list[ev.StoredEvent]) -> CheckOutcome:
    rows = conn.execute(
        "SELECT event_digest, COUNT(*) n FROM events GROUP BY event_digest HAVING n > 1"
    ).fetchall()
    failures = [f"{row['event_digest']} appears {row['n']} times" for row in rows]
    # A column-level UNIQUE builds an auto-index whose sqlite_schema.sql is NULL, so the
    # index list is the only place the constraint is actually visible.
    protected = any(
        index["unique"]
        and [c["name"] for c in conn.execute(f"PRAGMA index_info('{index['name']}')")]
        == ["event_digest"]
        for index in conn.execute("PRAGMA index_list('events')")
    )
    if not protected:
        failures.append("no UNIQUE index protects events.event_digest")
    return CheckOutcome(
        name=CHECK_DIGEST_UNIQUENESS,
        passed=not failures,
        examined=len(events),
        failures=tuple(failures[:FAILURE_SAMPLE]),
        detail="every event_digest occurs once and the UNIQUE index is present",
    )


def _check_sequence(events: list[ev.StoredEvent]) -> CheckOutcome:
    """Contiguous from 1. A gap is an event that was removed from an append-only store."""
    failures = []
    for position, stored in enumerate(events, start=1):
        if stored.ledger_seq != position:
            failures.append(
                f"expected ledger_seq {position}, found {stored.ledger_seq}"
            )
            break
    return CheckOutcome(
        name=CHECK_SEQUENCE_CONTINUITY,
        passed=not failures,
        examined=len(events),
        failures=tuple(failures),
        detail=f"ledger_seq runs 1..{len(events)} without a gap",
    )


def _check_supersedes(events: list[ev.StoredEvent]) -> CheckOutcome:
    known = {stored.event_digest for stored in events}
    by_digest = {stored.event_digest: stored for stored in events}
    failures = []
    checked = 0
    for stored in events:
        target = stored.supersedes_event_ref
        if target is None:
            continue
        checked += 1
        if target not in known:
            failures.append(
                f"ledger_seq {stored.ledger_seq} supersedes {target[:12]}, which is absent"
            )
            continue
        if by_digest[target].ledger_seq >= stored.ledger_seq:
            failures.append(
                f"ledger_seq {stored.ledger_seq} supersedes {target[:12]} at "
                f"ledger_seq {by_digest[target].ledger_seq}; supersession points backwards only"
            )
    return CheckOutcome(
        name=CHECK_SUPERSEDES_CHAINS,
        passed=not failures,
        examined=checked,
        failures=tuple(failures[:FAILURE_SAMPLE]),
        detail=f"{checked} supersession(s) resolve to an earlier event",
    )


def _check_authority(events: list[ev.StoredEvent]) -> CheckOutcome:
    failures = []
    for stored in events:
        try:
            ev.validate_authority_ref(stored.event_class, stored.authority_ref)
            ev.validate_operation_id(stored.event_class, stored.operation_id)
        except ev.EventContractError as exc:
            failures.append(f"ledger_seq {stored.ledger_seq}: {exc}")
    return CheckOutcome(
        name=CHECK_AUTHORITY_REFS,
        passed=not failures,
        examined=len(events),
        failures=tuple(failures[:FAILURE_SAMPLE]),
        detail="every authority ref and operation_id still satisfies the event contract",
    )


def _check_parity(db_path: Path) -> CheckOutcome:
    """The one check the other five cannot stand in for: do the projections still
    follow from the events? Answered by rebuilding into scratch, never in place."""
    scratch_root = Path(tempfile.mkdtemp(prefix="llmac-integrity-"))
    try:
        try:
            report = projection_rebuild.rebuild(db_path, scratch_root)
        except (ev.EventContractError, sqlite3.DatabaseError, OSError) as exc:
            # A replay that cannot even run is a parity failure, not an exception for
            # the caller to handle: verification reports, it does not throw.
            return CheckOutcome(
                name=CHECK_PROJECTION_PARITY,
                passed=False,
                examined=0,
                failures=(str(exc),),
                detail="the replay could not complete",
            )
        failures = [
            f"{diff.table}: {diff.source_count} live rows vs {diff.target_count} rebuilt"
            for diff in report.differences
        ]
        if not report.source_untouched:
            failures.append("the live database changed during verification")
        return CheckOutcome(
            name=CHECK_PROJECTION_PARITY,
            passed=report.parity_ok and report.source_untouched,
            examined=report.event_count,
            failures=tuple(failures[:FAILURE_SAMPLE]),
            detail=(
                f"{report.event_count} events replayed into a scratch database; "
                f"projections identical; live file digest unchanged"
            ),
        )
    finally:
        shutil.rmtree(scratch_root, ignore_errors=True)


def verify_ledger(db_path: str | Path) -> IntegrityReport:
    """Run all six checks against a ledger file. Read-only throughout."""
    db_path = Path(db_path)
    report = IntegrityReport(db_path=db_path)
    with conn_mod.read_session(db_path) as conn:
        events = _stored_events(conn)
        report.event_count = len(events)
        report.outcomes.append(_check_digests(events))
        report.outcomes.append(_check_uniqueness(conn, events))
        report.outcomes.append(_check_sequence(events))
        report.outcomes.append(_check_supersedes(events))
        report.outcomes.append(_check_authority(events))
    report.outcomes.append(_check_parity(db_path))
    return report


def render(report: IntegrityReport) -> list[str]:
    lines = [f"ledger         {report.db_path}", f"events         {report.event_count}"]
    for outcome in report.outcomes:
        mark = "PASS" if outcome.passed else "FAIL"
        lines.append(f"  {mark}  {outcome.name:22s} examined {outcome.examined:>5}  {outcome.detail}")
        for failure in outcome.failures:
            lines.append(f"        {failure}")
    lines.append(
        "INTEGRITY PASS" if report.passed else f"INTEGRITY FAILED ({len(report.failed)} check(s))"
    )
    return lines


class LedgerIntegrityCheck:
    """The persistence export gate's semantic arm for the llmac_ledger role.

    Pure over the context in the sense the gate requires: it writes nothing to the live
    database, and its scratch rebuild happens in a temporary directory it removes.
    """

    def __init__(self, db_path: str | Path):
        self._db_path = Path(db_path)

    def check(self, ctx):
        from Gepetto.persistence.seed_validation import (
            ExportGateFault,
            FaultDetail,
            GateFault,
        )

        report = verify_ledger(self._db_path)
        faults = []
        for outcome in report.failed:
            faults.append(
                GateFault(
                    code=ExportGateFault.LEDGER_INTEGRITY_FAILED,
                    detail=f"{outcome.name}: {'; '.join(outcome.failures) or outcome.detail}",
                    structured=FaultDetail(
                        check=outcome.name,
                        owner="E3",
                        db=ctx.target_db,
                        table="events",
                        row_id="-",
                    ),
                )
            )
        return faults
