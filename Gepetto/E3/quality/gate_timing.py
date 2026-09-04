# ---
# Header_Standard: "V1.4"
# Title: "Gate Cost Timing Store"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.E3.QualityGateTiming"
# FilePath: "Gepetto/E3/quality/gate_timing.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "SQLite+WAL rolling store of gate cost: provider-batch wall, node durations folded to members and families, gate total; exactly three runs per basis, and never able to block a gate."
# DocID: "bl138-quality-gate-timing-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.QualityMemberCoverage", "Gepetto.E3.QualityIdentity"]
# DependsOn: []
# ---

"""Record and report what a gate cost, without ever being able to decide one.

The store lives OUTSIDE any worktree. `collect_development_changeset` hashes
untracked non-ignored files and `execute_plan_batch` probes the source identity
before and after the provider runs, so a database written inside a lane root
would change that identity mid-run and turn every gate into an
EXECUTION_ERROR. The root is the sibling of the T3 archive root that
`integration.py` already derives, so there is one temp convention and no new
configuration surface.

P8 is the whole shape of this module: history is diagnostic and never
gate-relevant. `record_batch` and `read_report` are TOTAL -- they answer, or
they answer `no baseline`, and they never raise into the path that decides a
verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .identity import ContractError, digest_payload
from .member_coverage import member_selector, selector_matches_nodeid

SCHEMA_ID = "gepetto-gate-timing-v1"
WINDOW = 3
_SECONDS_PRECISION = 6

#: Statuses a report can carry. `MEASURED` is the only one that has a delta.
MEASURED = "measured"
NO_BASELINE = "no baseline"
BASIS_CHANGED = "basis changed"


def store_root() -> Path:
    """Sibling of `integration.py`'s `gepetto-t3` archive root, by construction."""
    return Path(tempfile.gettempdir()) / "gepetto-gate-timing"


def store_path() -> Path:
    return store_root() / "gate-timing.sqlite3"


# --- the observation ------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchTiming:
    """One completed provider batch, as the attestation path saw it.

    `node_*` and the folded maps are empty for a provider that runs no pytest
    (the PowerShell smoke member has one wall time and nothing else), which is
    exactly why the wall time is the level every provider carries.
    """

    run_id: str
    gate: str
    lane_id: str
    privilege: str
    serialized: bool
    batch_id: str
    provider: str
    basis: str
    plan_digest: str
    catalog_digest: str
    invocation_identity: str
    receipt_digest: str
    outcome: str
    wall_seconds: float
    workers: int = 0
    member_count: int = 0
    node_seconds: float | None = None
    node_count: int | None = None
    families: Mapping[str, tuple[float, int]] = field(default_factory=dict)
    members: Mapping[tuple[str, str], tuple[float, int]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Delta:
    seconds: float
    percent: float


@dataclass(frozen=True, slots=True)
class FamilyReport:
    family_id: str
    seconds: float
    previous_seconds: float | None
    delta: Delta | None


@dataclass(frozen=True, slots=True)
class BatchReport:
    """What the operator is shown: current, delta to the most recent, trend.

    `comparable` is false when the execution SHAPE differs from the entry being
    compared against -- a serial run against a parallel one is a real 4.5x that
    says nothing about the code. The basis fixes the member set and the batch
    form (contract D6); the comparability rule is where execution shape is
    refused, because putting it in the basis would fragment the window instead.
    """

    status: str
    wall_seconds: float
    previous_seconds: float | None
    delta: Delta | None
    trend: tuple[float, ...]
    comparable: bool
    reason: str
    families: tuple[FamilyReport, ...]
    detail: str = ""


def _round(value: float) -> float:
    return round(float(value), _SECONDS_PRECISION)


def _delta(current: float, previous: float | None) -> Delta | None:
    if previous is None:
        return None
    change = _round(current - previous)
    percent = _round(100.0 * change / previous) if previous else 0.0
    return Delta(change, percent)


# --- basis, and the node -> member -> family fold -------------------------


def basis_fingerprint(
    *,
    provider: str,
    members: Iterable[tuple[str, str]],
    scope: Sequence[str] = (),
    deselected: Sequence[str] = (),
) -> str:
    """Member set and batch form, and deliberately nothing else.

    NOT the batch id. `planner._batch_id` hashes the ExecutionContext too, so it
    changes with lane, execution owner, privilege AND serialization -- a window
    keyed on it would fragment into one-entry windows and never produce a trend.
    Execution shape is recorded on the row and handled by the comparability
    rule instead.
    """
    identity = digest_payload("gate-timing-basis-v1", {
        "deselected": sorted(deselected),
        "members": sorted([list(item) for item in members]),
        "provider": provider,
        "scope": list(scope),
    })
    return identity.partition(":")[2][:20]


def fold_durations(
    members: Iterable[tuple[str, str]],
    durations: Mapping[str, float],
) -> tuple[dict[str, tuple[float, int]], dict[tuple[str, str], tuple[float, int]], float, int]:
    """Node durations attributed to members and families.

    Uses the production mapping unchanged -- `member_selector` then
    `selector_matches_nodeid` -- never a reimplementation, because that is the
    rule the gate itself enforces.

    A node can match SEVERAL members, legitimately and across families:
    `test_lane_exec.py` feeds both `dev.gate_declaration` and
    `dev.basetemp_privilege_isolation`. Attribution therefore FANS OUT -- each
    member really did wait for that node -- while the batch total counts each
    node ONCE. The gap between them is the overlap, and the invariant
    `sum(family) >= node_seconds` stays visible rather than being hidden by a
    "most specific match" rule that would silently discard a second family's
    real evidence.

    Returns ``(families, members, distinct_node_seconds, distinct_node_count)``.
    """
    families: dict[str, tuple[float, int]] = {}
    per_member: dict[tuple[str, str], tuple[float, int]] = {}
    seen: set[str] = set()
    for family_id, member_id in members:
        try:
            selector = member_selector(member_id)
        except ContractError:
            # A non-pytest member (the PowerShell smoke provider) reports no
            # nodes at all. It is carried by the batch's wall time, not here.
            continue
        total = 0.0
        count = 0
        for nodeid, seconds in durations.items():
            if not selector_matches_nodeid(selector, nodeid):
                continue
            total += seconds
            count += 1
            seen.add(nodeid)
        per_member[(family_id, member_id)] = (_round(total), count)
        family_total, family_count = families.get(family_id, (0.0, 0))
        families[family_id] = (_round(family_total + total), family_count + count)
    distinct = _round(sum(durations[nodeid] for nodeid in seen))
    return families, per_member, distinct, len(seen)


# --- storage --------------------------------------------------------------

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS schema_meta ("
    " key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS run ("
    " run_id TEXT PRIMARY KEY,"
    " started_utc TEXT NOT NULL,"
    " gate TEXT NOT NULL,"
    " lane_id TEXT NOT NULL,"
    " privilege TEXT NOT NULL,"
    " serialized INTEGER NOT NULL,"
    " gate_seconds REAL)",
    "CREATE TABLE IF NOT EXISTS batch_run ("
    " batch_run_id INTEGER PRIMARY KEY AUTOINCREMENT,"
    " run_id TEXT NOT NULL REFERENCES run(run_id) ON DELETE CASCADE,"
    " completed_utc TEXT NOT NULL,"
    " gate TEXT NOT NULL,"
    " batch_id TEXT NOT NULL,"
    " provider TEXT NOT NULL,"
    " basis TEXT NOT NULL,"
    " plan_digest TEXT NOT NULL,"
    " catalog_digest TEXT NOT NULL,"
    " invocation_identity TEXT NOT NULL,"
    " receipt_digest TEXT NOT NULL,"
    " outcome TEXT NOT NULL,"
    " wall_seconds REAL NOT NULL,"
    " node_seconds REAL,"
    " node_count INTEGER,"
    " member_count INTEGER NOT NULL,"
    " workers INTEGER NOT NULL,"
    " serialized INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS batch_run_window ON batch_run(basis, batch_run_id)",
    "CREATE INDEX IF NOT EXISTS batch_run_lineage ON batch_run(gate, provider, batch_run_id)",
    "CREATE TABLE IF NOT EXISTS family_seconds ("
    " batch_run_id INTEGER NOT NULL REFERENCES batch_run(batch_run_id) ON DELETE CASCADE,"
    " family_id TEXT NOT NULL,"
    " attributed_seconds REAL NOT NULL,"
    " node_count INTEGER NOT NULL,"
    " PRIMARY KEY (batch_run_id, family_id))",
    "CREATE INDEX IF NOT EXISTS family_window ON family_seconds(family_id, batch_run_id)",
    "CREATE TABLE IF NOT EXISTS member_seconds ("
    " batch_run_id INTEGER NOT NULL REFERENCES batch_run(batch_run_id) ON DELETE CASCADE,"
    " family_id TEXT NOT NULL,"
    " member_id TEXT NOT NULL,"
    " seconds REAL NOT NULL,"
    " node_count INTEGER NOT NULL,"
    " PRIMARY KEY (batch_run_id, family_id, member_id))",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def quarantine(path: Path) -> Path | None:
    """Move a store that cannot be read aside, exactly once, and rebuild after.

    Renamed rather than deleted: a corrupt store is the only evidence of
    whatever corrupted it, and the next run rebuilds an empty one either way.
    """
    if not path.exists():
        return None
    target = path.with_name(f"{path.name}.corrupt-{_utc_now().replace(':', '')}")
    try:
        os.replace(path, target)
    except OSError:
        try:
            path.unlink()
        except OSError:
            return None
        return None
    for suffix in ("-wal", "-shm"):
        companion = path.with_name(path.name + suffix)
        try:
            if companion.exists():
                companion.unlink()
        except OSError:
            pass
    return target


def connect(path: Path | None = None, *, create: bool = True) -> sqlite3.Connection:
    """A WAL connection with the schema applied. Raises; callers guard."""
    target = store_path() if path is None else Path(path)
    if create:
        target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target, timeout=5.0, isolation_level=None)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=5000")
        for statement in _SCHEMA:
            connection.execute(statement)
        connection.execute(
            "INSERT OR IGNORE INTO schema_meta(key, value) VALUES('schema', ?)",
            (SCHEMA_ID,),
        )
        row = connection.execute(
            "SELECT value FROM schema_meta WHERE key='schema'"
        ).fetchone()
        if row is None or row[0] != SCHEMA_ID:
            raise sqlite3.DatabaseError(
                f"gate timing store declares schema {row and row[0]!r}, not {SCHEMA_ID!r}"
            )
    except Exception:
        connection.close()
        raise
    return connection


def _open_or_rebuild(path: Path | None) -> sqlite3.Connection:
    target = store_path() if path is None else Path(path)
    try:
        return connect(target)
    except sqlite3.DatabaseError:
        quarantine(target)
        return connect(target)


# --- write ----------------------------------------------------------------


def _keep_ids(connection: sqlite3.Connection, basis: str) -> set[int]:
    """The batch_run rows the window rules keep, as a union of two windows.

    Per basis, and per (family, basis): a family's members can be split across
    providers -- `dev.gate_evidence_verified` keeps its `process` members on the
    `pytest` provider while other families' members are substituted into
    full-pytest -- so a family's window can outlive the batch window it started
    in, and dropping it would break "exactly the last 3 per family".
    """
    keep = {
        row[0] for row in connection.execute(
            "SELECT batch_run_id FROM batch_run WHERE basis=?"
            " ORDER BY batch_run_id DESC LIMIT ?",
            (basis, WINDOW),
        )
    }
    families = [
        row[0] for row in connection.execute(
            "SELECT DISTINCT f.family_id FROM family_seconds f"
            " JOIN batch_run b ON b.batch_run_id = f.batch_run_id WHERE b.basis=?",
            (basis,),
        )
    ]
    for family_id in families:
        keep |= {
            row[0] for row in connection.execute(
                "SELECT f.batch_run_id FROM family_seconds f"
                " JOIN batch_run b ON b.batch_run_id = f.batch_run_id"
                " WHERE f.family_id=? AND b.basis=?"
                " ORDER BY f.batch_run_id DESC LIMIT ?",
                (family_id, basis, WINDOW),
            )
        }
    return keep


def record_batch_unguarded(
    timing: BatchTiming, *, path: Path | None = None,
) -> BatchReport:
    """Persist one completed batch and return its report. May raise."""
    connection = _open_or_rebuild(path)
    try:
        # The report is read BEFORE the insert: the comparison is against the
        # window as it stood, not against a window this run has already joined.
        report = _read_report(connection, timing)
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                "INSERT OR IGNORE INTO run(run_id, started_utc, gate, lane_id,"
                " privilege, serialized) VALUES(?,?,?,?,?,?)",
                (
                    timing.run_id, _utc_now(), timing.gate, timing.lane_id,
                    timing.privilege, int(timing.serialized),
                ),
            )
            cursor = connection.execute(
                "INSERT INTO batch_run(run_id, completed_utc, gate, batch_id, provider,"
                " basis, plan_digest, catalog_digest, invocation_identity, receipt_digest,"
                " outcome, wall_seconds, node_seconds, node_count, member_count, workers,"
                " serialized) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    timing.run_id, _utc_now(), timing.gate, timing.batch_id,
                    timing.provider, timing.basis, timing.plan_digest,
                    timing.catalog_digest, timing.invocation_identity,
                    timing.receipt_digest, timing.outcome, _round(timing.wall_seconds),
                    None if timing.node_seconds is None else _round(timing.node_seconds),
                    timing.node_count, timing.member_count, int(timing.workers),
                    int(timing.serialized),
                ),
            )
            batch_run_id = int(cursor.lastrowid or 0)
            connection.executemany(
                "INSERT INTO family_seconds(batch_run_id, family_id, attributed_seconds,"
                " node_count) VALUES(?,?,?,?)",
                [
                    (batch_run_id, family_id, _round(seconds), count)
                    for family_id, (seconds, count) in sorted(timing.families.items())
                ],
            )
            connection.executemany(
                "INSERT INTO member_seconds(batch_run_id, family_id, member_id, seconds,"
                " node_count) VALUES(?,?,?,?,?)",
                [
                    (batch_run_id, family_id, member_id, _round(seconds), count)
                    for (family_id, member_id), (seconds, count)
                    in sorted(timing.members.items())
                ],
            )
            # Insert first, evict second, one transaction -- "the oldest is
            # evicted AFTER completion", literally.
            keep = _keep_ids(connection, timing.basis)
            doomed = [
                row[0] for row in connection.execute(
                    "SELECT batch_run_id FROM batch_run WHERE basis=?", (timing.basis,)
                )
                if row[0] not in keep
            ]
            if doomed:
                connection.executemany(
                    "DELETE FROM batch_run WHERE batch_run_id=?",
                    [(item,) for item in doomed],
                )
            connection.execute(
                "DELETE FROM run WHERE run_id NOT IN (SELECT run_id FROM batch_run)"
            )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise
        return report
    finally:
        connection.close()


def record_batch(timing: BatchTiming, *, path: Path | None = None) -> BatchReport:
    """Total wrapper. A store defect can slow a gate down, never decide it.

    The broad catch is the point, not carelessness: an exception escaping here
    would turn a green batch into an EXECUTION_ERROR, which is exactly the
    failure -- measurement history deciding a verdict -- that P8 forbids and
    that this whole store exists downstream of.
    """
    try:
        return record_batch_unguarded(timing, path=path)
    except Exception as error:  # noqa: BLE001 - see docstring
        return BatchReport(
            status=NO_BASELINE,
            wall_seconds=_round(timing.wall_seconds),
            previous_seconds=None,
            delta=None,
            trend=(),
            comparable=False,
            reason="store unavailable",
            families=(),
            detail=f"{type(error).__name__}: {error}",
        )


def close_run(run_id: str, seconds: float, *, path: Path | None = None) -> bool:
    """Record the gate total (L4). Separate from every batch's wall time.

    The gate total covers provenance, shell resolution and basetemp removal,
    which no batch owns, so it is never summed into `batch_run.wall_seconds`.
    """
    try:
        connection = _open_or_rebuild(path)
    except Exception:
        return False
    try:
        with connection:
            connection.execute(
                "UPDATE run SET gate_seconds=? WHERE run_id=?",
                (_round(seconds), run_id),
            )
        return True
    except Exception:
        return False
    finally:
        connection.close()


# --- read -----------------------------------------------------------------


def _read_report(connection: sqlite3.Connection, timing: BatchTiming) -> BatchReport:
    rows = connection.execute(
        "SELECT batch_run_id, wall_seconds, workers, serialized FROM batch_run"
        " WHERE basis=? ORDER BY batch_run_id DESC LIMIT ?",
        (timing.basis, WINDOW),
    ).fetchall()
    current = _round(timing.wall_seconds)

    if not rows:
        # No window for this basis. Whether that is a first sighting or a
        # changed member set is decided by the LINEAGE -- same gate, same
        # provider -- because the basis and the batch id both move when the
        # member set does, so a batch-keyed test could never fire.
        prior = connection.execute(
            "SELECT basis, member_count FROM batch_run WHERE gate=? AND provider=?"
            " ORDER BY batch_run_id DESC LIMIT 1",
            (timing.gate, timing.provider),
        ).fetchone()
        if prior is None:
            return BatchReport(
                NO_BASELINE, current, None, None, (), False, "no stored run", (),
            )
        return BatchReport(
            BASIS_CHANGED, current, None, None, (), False,
            f"members {prior[1]} -> {timing.member_count}", (),
            detail=f"previous basis {prior[0]}",
        )

    trend = tuple(_round(row[1]) for row in reversed(rows))
    latest_id, previous_seconds, workers, serialized = rows[0]
    previous_seconds = _round(previous_seconds)

    # Comparability: the basis fixes WHAT ran, this fixes HOW. A serial run
    # against a parallel one is a real multiple that says nothing about the code.
    if int(serialized) != int(timing.serialized):
        return BatchReport(
            MEASURED, current, previous_seconds, None, trend, False,
            f"serialized {bool(serialized)} -> {timing.serialized}", (),
        )
    if int(workers) != int(timing.workers):
        return BatchReport(
            MEASURED, current, previous_seconds, None, trend, False,
            f"workers {workers} -> {timing.workers}", (),
        )

    previous_families = {
        row[0]: _round(row[1]) for row in connection.execute(
            "SELECT family_id, attributed_seconds FROM family_seconds WHERE batch_run_id=?",
            (latest_id,),
        )
    }
    families = tuple(sorted(
        (
            FamilyReport(
                family_id,
                _round(seconds),
                previous_families.get(family_id),
                _delta(_round(seconds), previous_families.get(family_id)),
            )
            for family_id, (seconds, _count) in timing.families.items()
        ),
        key=lambda item: (-item.seconds, item.family_id),
    ))
    return BatchReport(
        MEASURED, current, previous_seconds, _delta(current, previous_seconds),
        trend, True, "", families,
    )


def read_report(timing: BatchTiming, *, path: Path | None = None) -> BatchReport:
    """The report this batch would get, without writing anything. Total."""
    try:
        connection = _open_or_rebuild(path)
    except Exception as error:  # noqa: BLE001 - never blocks a gate
        return BatchReport(
            NO_BASELINE, _round(timing.wall_seconds), None, None, (), False,
            "store unavailable", (), detail=f"{type(error).__name__}: {error}",
        )
    try:
        return _read_report(connection, timing)
    except Exception as error:  # noqa: BLE001 - never blocks a gate
        return BatchReport(
            NO_BASELINE, _round(timing.wall_seconds), None, None, (), False,
            "store unreadable", (), detail=f"{type(error).__name__}: {error}",
        )
    finally:
        connection.close()


def _trend_value(seconds: float) -> str:
    """One stored trend entry, printed so that a real measurement never reads as
    a missing one.

    BL-138 AP-6 WO-5: an ELEVATED line printed `trend 0.00 / 0.00 / 0.00`
    beside `not comparable`. The three rows were real -- 0.002519, 0.002040 and
    0.002202 s, stored at the six decimals the store keeps -- and `.2f`
    flattened every one of them to a value the store uses for nothing. An
    operator reading that block cannot tell a sub-millisecond window from an
    empty one, which is the single thing the trend exists to show.

    So the two-decimal form is kept for everything a gate can feel, and
    anything below a centisecond falls back to significant digits. The line is
    either absent (no window) or the stored numbers; it is never a row of
    zeros.
    """
    return f"{seconds:.2f}" if abs(seconds) >= 0.01 else f"{seconds:.3g}"


def render(report: BatchReport, *, label: str = "") -> str:
    """The operator-facing block. Plain text, no ANSI: it goes to stderr next to
    a D8 result block whose bytes are asserted, and an escape sequence anywhere
    near that stream is a defect."""
    head = f"[*] {label}" if label else "[*] batch"
    lines = [f"{head}  wall {report.wall_seconds:.2f} s"]
    if report.status == NO_BASELINE:
        lines[0] += f"  ({NO_BASELINE}: {report.reason})"
        return "\n".join(lines)
    if report.status == BASIS_CHANGED:
        lines[0] += f"  ({BASIS_CHANGED} - window reset; {report.reason})"
        return "\n".join(lines)
    if not report.comparable:
        lines[0] += f"  (not comparable: {report.reason})"
    elif report.delta is not None and report.previous_seconds is not None:
        lines[0] += (
            f"  (prev {report.previous_seconds:.2f} s"
            f"  {report.delta.seconds:+.2f} s  {report.delta.percent:+.1f} %)"
        )
    if report.trend:
        lines.append(
            "    trend " + " / ".join(_trend_value(item) for item in report.trend)
        )
    for item in report.families[:5]:
        line = f"      {item.family_id:<42} {item.seconds:8.2f} s"
        if item.delta is not None:
            line += f"  ({item.delta.seconds:+.2f} s  {item.delta.percent:+.1f} %)"
        lines.append(line)
    return "\n".join(lines)


# --- CLI ------------------------------------------------------------------


def _cli(argv: Sequence[str] | None = None) -> int:
    """`--close` is called by the wrapper from inside its own exit path, so it
    reports failure by exit code and never by an exception."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--close", action="store_true")
    parser.add_argument("--run-id")
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--db", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.close:
        if not arguments.run_id or arguments.seconds is None:
            print("--close needs --run-id and --seconds", file=sys.stderr)
            return 2
        return 0 if close_run(arguments.run_id, arguments.seconds, path=arguments.db) else 1
    if arguments.report:
        payload: dict[str, Any] = {"schema": SCHEMA_ID, "path": str(arguments.db or store_path())}
        try:
            connection = _open_or_rebuild(arguments.db)
        except Exception as error:  # noqa: BLE001
            payload["error"] = f"{type(error).__name__}: {error}"
            print(json.dumps(payload, sort_keys=True))
            return 1
        try:
            payload["batches"] = [
                # `strict` is not decoration: the key tuple and the SELECT
                # below are two hand-kept lists of the same five columns, and
                # a silent `zip` would answer a widened SELECT by dropping
                # the extra column from every row of a diagnostic report
                # nobody re-derives. Refusing is the cheaper failure.
                dict(zip(
                    ("basis", "gate", "provider", "wall_seconds", "workers"),
                    row,
                    strict=True,
                ))
                for row in connection.execute(
                    "SELECT basis, gate, provider, wall_seconds, workers FROM batch_run"
                    " ORDER BY batch_run_id DESC LIMIT 30"
                )
            ]
        finally:
            connection.close()
        print(json.dumps(payload, sort_keys=True))
        return 0
    parser.print_usage(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(_cli())
