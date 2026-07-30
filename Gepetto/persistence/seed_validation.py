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
Seed export validation gate.

Sits between ``export_baseline`` producing the export dict and the CLI
writing it over the committed git seed. Purpose: stop an obviously broken
or massively shrunk source DB from overwriting a good seed (seed-poisoning).

Scope is deliberately the *structural / mechanic floor*:

  - ``PRAGMA integrity_check`` on the source DB,
  - ``PRAGMA foreign_key_check`` (SQLite's INTERNAL, same-DB FK check only),
  - schema version == code expectation,
  - min-row-shrink guard of the *exported data* against the last seed.

Cross-DB FK consistency, required singletons and owner invariants are
semantic and owner-owned: they live in the owner domains (EC/registry,
MK/governance) as pure ``SemanticCheck`` validators and run here via the
optional ``semantic_checks`` param, bound by the CLI's hardcoded matrix.
This module stays owner-free (it only names the contract) and is NOT a plugin
framework — no registry, no discovery; the CLI bind list is the only seam.

``--force`` semantics live with the caller: only ``MIN_ROW_SHRINK`` is
forceable (legitimate mass-delete / profile cleanup). Physical/structural
faults are never forceable — ``--force`` must not turn a broken DB into a
committed seed.
"""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from Gepetto.persistence._db import applied_schema_version, connect_read


class ExportGateFault(StrEnum):
    """A reason the export must not overwrite the committed seed."""
    INTEGRITY_CHECK_FAILED = "integrity_check_failed"
    FOREIGN_KEY_CHECK_FAILED = "foreign_key_check_failed"
    SCHEMA_VERSION_MISMATCH = "schema_version_mismatch"
    MIN_ROW_SHRINK = "min_row_shrink"
    # Owner-semantic subcodes (checks live in the owner domains; run here).
    CROSS_DB_ORPHAN_REFERENCE = "cross_db_orphan_reference"
    REQUIRED_ROW_MISSING = "required_row_missing"
    REQUIRED_FIELD_MISMATCH = "required_field_mismatch"
    ROSTER_MEMBER_UNEXPECTED = "roster_member_unexpected"
    ROSTER_MEMBER_MISSING = "roster_member_missing"
    FIELD_DRIFT = "field_drift"
    LEDGER_INTEGRITY_FAILED = "ledger_integrity_failed"
    SEMANTIC_VALIDATION_UNAVAILABLE = "semantic_validation_unavailable"


# Only this fault is overridable by --force-min-row-shrink. Everything else
# (structural AND semantic) is never forceable.
_FORCEABLE: frozenset[ExportGateFault] = frozenset({ExportGateFault.MIN_ROW_SHRINK})


class SemanticOperation(StrEnum):
    """The gate slice a semantic check runs under."""
    EXPORT = "export"
    STARTUP = "startup"


@dataclass(frozen=True)
class FaultDetail:
    """Machine-readable semantic-fault detail (no JSON-string payloads)."""
    check: str
    owner: str
    db: str
    table: str
    row_id: str
    field: str | None = None
    expected: str | None = None
    actual: str | None = None
    expected_source: str | None = None


@dataclass(frozen=True)
class GateFault:
    """One export-gate fault: code, human detail, forceability, optional struct."""
    code: ExportGateFault
    detail: str
    structured: FaultDetail | None = None

    @property
    def forceable(self) -> bool:
        """True iff an operator override flag may bypass this fault."""
        return self.code in _FORCEABLE


@dataclass(frozen=True)
class SemanticValidationContext:
    """Subject-neutral input to a semantic check.

    ``subject`` is the export CANDIDATE (the projected rows to be written), NOT
    the live DB. ``counterparts`` maps a db_role to a read surface (a DB path);
    ``oracle`` is an optional reconstructed-governance handle exposing ``db_path``.
    """
    operation: SemanticOperation
    target_db: str
    subject: Mapping[str, Any]
    counterparts: Mapping[str, Any] = field(default_factory=dict)
    oracle: Any | None = None


class SemanticCheck(Protocol):
    """Owner-supplied semantic validator. Pure over the context; no writes."""
    def check(self, ctx: SemanticValidationContext) -> Sequence[GateFault]: ...


def _check_integrity(conn: sqlite3.Connection) -> GateFault | None:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    if rows == [("ok",)]:
        return None
    detail = "; ".join(str(r[0]) for r in rows[:5])
    return GateFault(ExportGateFault.INTEGRITY_CHECK_FAILED, detail)


def _check_foreign_keys(conn: sqlite3.Connection) -> GateFault | None:
    # SQLite checks only same-DB declared FKs here. Cross-DB references are
    # validated by the semantic checks (C1), not this structural pass.
    rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if not rows:
        return None
    return GateFault(
        ExportGateFault.FOREIGN_KEY_CHECK_FAILED,
        f"{len(rows)} internal FK violation(s); "
        "cross-DB references are validated separately by the semantic checks",
    )


def _check_schema_version(applied: int | None, expected: int) -> GateFault | None:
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
    semantic_checks: Sequence[SemanticCheck] = (),
    semantic_context: SemanticValidationContext | None = None,
) -> tuple[GateFault, ...]:
    """Run the export gate: structural floor, then any bound semantic checks.

    Structural order: ``integrity_check`` -> internal ``foreign_key_check`` ->
    schema version -> min-row-shrink. Then each ``semantic_checks`` entry runs
    over ``semantic_context``; a check that raises becomes a blocking
    ``semantic_validation_unavailable`` (fail-closed, never a silent skip).
    Returns every fault; the caller decides which are forceable.
    """
    faults: list[GateFault] = []
    with closing(connect_read(Path(db_path))) as conn:
        for fault in (_check_integrity(conn), _check_foreign_keys(conn)):
            if fault is not None:
                faults.append(fault)
        applied = applied_schema_version(conn)

    sv = _check_schema_version(applied, expected_version)
    if sv is not None:
        faults.append(sv)

    mr = _check_min_row(exported_data, last_seed, min_row_fraction)
    if mr is not None:
        faults.append(mr)

    for check in semantic_checks:
        try:
            faults.extend(check.check(semantic_context))
        except Exception as e:
            faults.append(GateFault(
                ExportGateFault.SEMANTIC_VALIDATION_UNAVAILABLE,
                f"{type(check).__name__} raised: {e}",
            ))

    return tuple(faults)
