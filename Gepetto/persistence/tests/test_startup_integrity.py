# ---
# Header_Standard: "V1.4"
# Title: "Startup Integrity Classification Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_startup_integrity.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for startup_integrity.classify: observation -> failure_class/setup_state mapping, policy severity grade, strict ok, corruption forensics (BL-054 AP-5)."
# DocID: "a1b2c3d4e5f67890123456789abc101f"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Tests for ``Gepetto.persistence.startup_integrity.classify`` (BL-054 AP-5).

Pins the observation -> classification mapping on the real MK policy:
  - stamped + migrated + integrity ok -> ok,
  - migrated but unstamped -> ok with a benign unstamped setup note (L0 contract),
  - wrong identity stamp -> non_authoritative_db (boot NO),
  - code ahead of DB -> schema_drift (boot CONDITIONAL), raw_state preserved,
  - tables but no framework -> operator_setup / needs_adoption (not an integrity fault),
  - missing / 0-byte -> missing_empty,
  - non-sqlite bytes -> file_header_corruption (boot NO) with forensic detail,
  - every class AP-5 emits resolves to a policy rule (total lookup).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify

POLICY = load_resilience_policy().policy


def _db(
    tmp_path: Path,
    *,
    version: int = 1,
    framework: bool = True,
    stamped: bool = True,
    role: str = "registry",
    owner: str = "EC",
    name: str = "x.db",
) -> Path:
    """Minimal DB. framework=False => tables but no _schema_version (adoption);
    stamped=False => framework DB without an L0 identity stamp (unstamped)."""
    p = tmp_path / name
    with closing(sqlite3.connect(str(p))) as conn:
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY)")
        if framework:
            conn.execute(
                "CREATE TABLE _schema_version "
                "(version INTEGER PRIMARY KEY, applied_at TEXT, description TEXT)"
            )
            conn.execute(
                "INSERT INTO _schema_version VALUES (?, 't', 'd')", (version,)
            )
        conn.commit()
    if framework and stamped:
        stamp_identity(p, db_role=role, schema_owner=owner)
    return p


def _classify(db: Path, *, expected: int = 1, role: str = "registry", owner: str = "EC"):
    return classify(
        db, expected_version=expected, db_role=role, schema_owner=owner,
        policy=POLICY, db_name="x",
    )


def test_stamped_migrated_is_ok(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=True), expected=1)
    assert r.category is IntegrityCategory.OK
    assert r.failure_class == "ok"
    assert r.setup_state is None


def test_unstamped_is_ok_with_benign_setup_note(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=False), expected=1)
    assert r.category is IntegrityCategory.OK
    assert r.setup_state == "unstamped"


def test_divergent_identity_is_non_authoritative(tmp_path):
    db = _db(tmp_path, version=1, stamped=True, role="governance", owner="MK")
    r = _classify(db, expected=1, role="registry", owner="EC")
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "non_authoritative_db"
    assert r.rule.boot.value == "no"


def test_code_ahead_is_schema_drift_conditional(tmp_path):
    r = _classify(_db(tmp_path, version=1, stamped=True), expected=2)
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "schema_drift"
    assert r.rule.boot.value == "conditional"
    assert r.raw_state == "needs_migration"  # raw state preserved for the operator


def test_pre_framework_db_is_operator_setup(tmp_path):
    r = _classify(_db(tmp_path, framework=False), expected=1)
    assert r.category is IntegrityCategory.OPERATOR_SETUP
    assert r.setup_state == "needs_adoption"
    assert r.failure_class is None  # not pressed into the integrity vocabulary


def test_missing_db_is_missing_empty(tmp_path):
    r = _classify(tmp_path / "nope.db", expected=1)
    assert r.failure_class == "missing_empty"
    assert r.raw_state == "db_missing"


def test_zero_byte_db_is_missing_empty(tmp_path):
    p = tmp_path / "empty.db"
    p.write_bytes(b"")
    r = _classify(p, expected=1)
    assert r.failure_class == "missing_empty"


def test_non_sqlite_bytes_is_corruption_with_forensics(tmp_path):
    p = tmp_path / "c.db"
    p.write_bytes(b"this is not a sqlite database" + b"\x00" * 200)
    r = _classify(p, expected=1)
    assert r.category is IntegrityCategory.INTEGRITY_FAULT
    assert r.failure_class == "file_header_corruption"
    assert r.rule.boot.value == "no"
    assert r.detail  # exact SQLite error preserved (binary damage vs OS lock)


def test_every_emitted_class_resolves_to_a_policy_rule(tmp_path):
    # Total lookup: each structural class AP-5 emits has a rule (no default-ok).
    for fc in (
        "ok", "missing_empty", "file_header_corruption",
        "schema_drift", "non_authoritative_db",
    ):
        assert POLICY.severity_gradient.get(fc) is not None
