# ---
# Header_Standard: "V1.4"
# Title: "Seed Export Validation Gate"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/seed_validation.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validate-before-overwrite gate for baseline export: read-only structural checks that stop a broken or shrunk DB from overwriting a good seed."
# DocID: "a1b2c3d4e5f67890123456789abc000e"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Seed export validation gate (BL-054).

Sits between ``export_baseline`` producing the export dict and the CLI
writing it over the committed git seed. Purpose: stop an obviously broken
or massively shrunk source DB from overwriting a good seed (seed-poisoning).

Scope is deliberately the *structural / mechanic floor*:

  - ``PRAGMA integrity_check`` on the source DB,
  - ``PRAGMA foreign_key_check`` (SQLite's INTERNAL, same-DB FK check only),
  - schema version == code expectation,
  - min-row-shrink guard of the *exported data* against the last seed.

Cross-DB FK consistency, required singletons (bootstrap operator / default
routing) and owner-specific invariants are NOT checked here. They are
semantic, owner-owned, and overlap the boot-time classification — they
belong to AP-5/6. Per the seed-poisoning contract they will be built there
as pure validators and re-hooked into THIS gate (append more ``_check_*``
results below) so a semantic fault cannot silently flow into the seed on the
next export. The discrete-function shape is that seam; this is not a plugin
framework and must not grow into one before there is a real consumer.

``--force`` semantics live with the caller: only ``MIN_ROW_SHRINK`` is
forceable (legitimate mass-delete / profile cleanup). Physical/structural
faults are never forceable — ``--force`` must not turn a broken DB into a
committed seed.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from Gepetto.persistence._db import connect_read


class ExportGateFault(StrEnum):
    """A reason the export must not overwrite the committed seed."""
    INTEGRITY_CHECK_FAILED = "integrity_check_failed"
    FOREIGN_KEY_CHECK_FAILED = "foreign_key_check_failed"
    SCHEMA_VERSION_MISMATCH = "schema_version_mismatch"
    MIN_ROW_SHRINK = "min_row_shrink"


# Only this fault is overridable by --force-min-row-shrink. Everything else
# is a physical/structural problem that --force must never paper over.
_FORCEABLE: frozenset[ExportGateFault] = frozenset({ExportGateFault.MIN_ROW_SHRINK})


@dataclass(frozen=True)
class GateFault:
    """One export-gate fault: its code, a human detail, and forceability."""
    code: ExportGateFault
    detail: str

    @property
    def forceable(self) -> bool:
        """True iff an operator override flag may bypass this fault."""
        return self.code in _FORCEABLE


def _applied_schema_version(conn: sqlite3.Connection) -> int:
    """Highest applied schema version, or 0 if untracked (mirrors runner)."""
    row = conn.execute(
        "SELECT name FROM sqlite_schema "
        "WHERE type='table' AND name='_schema_version'"
    ).fetchone()
    if row is None:
        return 0
    row = conn.execute("SELECT MAX(version) FROM _schema_version").fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def _check_integrity(conn: sqlite3.Connection) -> GateFault | None:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    if rows == [("ok",)]:
        return None
    detail = "; ".join(str(r[0]) for r in rows[:5])
    return GateFault(ExportGateFault.INTEGRITY_CHECK_FAILED, detail)


def _check_foreign_keys(conn: sqlite3.Connection) -> GateFault | None:
    # SQLite checks only same-DB declared FKs here. Cross-DB references are
    # NOT validated by the export gate; the message says so explicitly so the
    # gate never overstates its reach.
    rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if not rows:
        return None
    return GateFault(
        ExportGateFault.FOREIGN_KEY_CHECK_FAILED,
        f"{len(rows)} internal FK violation(s); "
        "cross-DB references are not validated by the export gate",
    )


def _check_schema_version(applied: int, expected: int) -> GateFault | None:
    if applied == expected:
        return None
    return GateFault(
        ExportGateFault.SCHEMA_VERSION_MISMATCH,
        f"DB schema version {applied} != code expectation {expected}",
    )


def _check_min_row(
    exported: Mapping[str, Any],
    last_seed: Mapping[str, Any] | None,
    fraction: float,
) -> GateFault | None:
    """Block if any durable table shrank below ``fraction`` of the last seed.

    Compares the *exported data* (what would be written) against the last
    committed seed — never against the live DB row count. First export
    (no prior seed) passes: there is nothing to shrink against.
    """
    if last_seed is None:
        return None
    old_tables = last_seed.get("tables", {}) or {}
    new_tables = exported.get("tables", {}) or {}
    shrunk: list[str] = []
    for table, old in old_tables.items():
        old_n = len(old.get("rows", []))
        if old_n == 0:
            continue
        new_n = len(new_tables.get(table, {}).get("rows", []))
        if new_n < old_n * fraction:
            shrunk.append(f"{table}: {new_n} rows < {old_n} x {fraction}")
    if not shrunk:
        return None
    return GateFault(ExportGateFault.MIN_ROW_SHRINK, "; ".join(shrunk))


def validate_export(
    db_path: str | Path,
    exported_data: Mapping[str, Any],
    last_seed: Mapping[str, Any] | None,
    *,
    expected_version: int,
    min_row_fraction: float,
) -> tuple[GateFault, ...]:
    """Run the structural export gate. Read-only; never raises on a fault.

    Order: ``integrity_check`` -> internal ``foreign_key_check`` ->
    schema version == ``expected_version`` -> min-row-shrink of
    ``exported_data`` vs ``last_seed`` at ``min_row_fraction``.

    Returns every fault found (the caller decides which are forceable).
    Cross-DB / owner-semantic invariants are NOT run here (AP-5/6 re-hook).
    """
    faults: list[GateFault] = []
    with closing(connect_read(Path(db_path))) as conn:
        for fault in (_check_integrity(conn), _check_foreign_keys(conn)):
            if fault is not None:
                faults.append(fault)
        applied = _applied_schema_version(conn)

    sv = _check_schema_version(applied, expected_version)
    if sv is not None:
        faults.append(sv)

    mr = _check_min_row(exported_data, last_seed, min_row_fraction)
    if mr is not None:
        faults.append(mr)

    return tuple(faults)
