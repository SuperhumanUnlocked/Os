# ---
# Header_Standard: "V1.4"
# Title: "Seed Export Validation Gate Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_seed_validation.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for the validate-before-overwrite export gate: structural faults block and are not forceable; min-row-shrink is forceable; cross-DB is out of scope (BL-054)."
# DocID: "a1b2c3d4e5f67890123456789abc100e"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``Gepetto.persistence.seed_validation``.

The gate's job is the structural floor: stop a broken or massively shrunk
source DB from overwriting a good seed. These tests pin:
  - a clean DB at the expected version yields no faults,
  - schema-version mismatch and internal FK violations block and are NOT
    forceable,
  - min-row-shrink (exported data vs last seed) blocks and IS forceable,
  - the first export (no prior seed) passes,
  - cross-DB consistency is explicitly NOT part of this gate.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from Gepetto.persistence.seed_validation import (
    ExportGateFault,
    GateFault,
    validate_export,
)


def _db(tmp_path: Path, *, version: int = 1, fk_violation: bool = False) -> Path:
    """A minimal DB with a tracked schema version and optional FK orphan."""
    p = tmp_path / "g.db"
    with closing(sqlite3.connect(str(p))) as conn:
        conn.execute(
            "CREATE TABLE _schema_version "
            "(version INTEGER PRIMARY KEY, applied_at TEXT, description TEXT)"
        )
        conn.execute(
            "INSERT INTO _schema_version VALUES (?, 't', 'd')", (version,)
        )
        if fk_violation:
            conn.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
            conn.execute(
                "CREATE TABLE child "
                "(id INTEGER PRIMARY KEY, pid INTEGER REFERENCES parent(id))"
            )
            # FK enforcement is OFF on a plain connection, so the orphan
            # inserts cleanly; PRAGMA foreign_key_check finds it afterwards.
            conn.execute("INSERT INTO child (id, pid) VALUES (1, 999)")
        conn.commit()
    return p


def _data(n_rows: int) -> dict:
    return {
        "tables": {
            "widgets": {
                "columns": ["id"],
                "rows": [{"id": i} for i in range(n_rows)],
            }
        }
    }


def _codes(faults) -> set[str]:
    return {f.code for f in faults}


def test_clean_db_no_faults(tmp_path):
    db = _db(tmp_path, version=1)
    faults = validate_export(
        db, _data(2), _data(2), expected_version=1, min_row_fraction=0.8
    )
    assert faults == ()


def test_schema_version_mismatch_blocks_and_not_forceable(tmp_path):
    db = _db(tmp_path, version=1)
    faults = validate_export(
        db, _data(2), _data(2), expected_version=2, min_row_fraction=0.8
    )
    assert ExportGateFault.SCHEMA_VERSION_MISMATCH in _codes(faults)
    sv = next(
        f for f in faults
        if f.code is ExportGateFault.SCHEMA_VERSION_MISMATCH
    )
    assert sv.forceable is False


def test_internal_fk_violation_blocks_and_not_forceable(tmp_path):
    db = _db(tmp_path, version=1, fk_violation=True)
    faults = validate_export(
        db, _data(2), _data(2), expected_version=1, min_row_fraction=0.8
    )
    fk = next(
        f for f in faults
        if f.code is ExportGateFault.FOREIGN_KEY_CHECK_FAILED
    )
    assert fk.forceable is False
    # The structural pass covers same-DB FKs; cross-DB is the semantic checks'.
    assert "cross-DB references are validated separately" in fk.detail


def test_min_row_shrink_blocks_and_is_forceable(tmp_path):
    db = _db(tmp_path, version=1)
    faults = validate_export(
        db, _data(1), _data(2), expected_version=1, min_row_fraction=0.8
    )
    assert _codes(faults) == {ExportGateFault.MIN_ROW_SHRINK}
    assert faults[0].forceable is True


def test_first_export_no_prior_seed_passes(tmp_path):
    db = _db(tmp_path, version=1)
    faults = validate_export(
        db, _data(0), None, expected_version=1, min_row_fraction=0.8
    )
    assert faults == ()


def test_integrity_fault_is_not_forceable():
    # Built directly: a corrupt file is fiddly to fabricate, but the
    # forceability contract is the security-relevant property to pin.
    assert (
        GateFault(ExportGateFault.INTEGRITY_CHECK_FAILED, "x").forceable
        is False
    )


def test_semantic_subcodes_are_in_the_gate_and_non_forceable():
    # The gate now carries owner-semantic subcodes (cross-DB refs, required
    # rows, unavailable); all are blocking and never --force-able.
    codes = {c.value for c in ExportGateFault}
    assert {"cross_db_orphan_reference", "required_row_missing",
            "required_field_mismatch", "semantic_validation_unavailable"} <= codes
    for c in ExportGateFault:
        if c is not ExportGateFault.MIN_ROW_SHRINK:
            assert not GateFault(c, "x").forceable
