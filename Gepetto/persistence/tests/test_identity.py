# ---
# Header_Standard: "V1.4"
# Title: "DB Identity Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_identity.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for the DB identity stamp/verify primitive (BL-054 L0)."
# DocID: "a1b2c3d4e5f67890123456789abc1008"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Unit tests for ``Gepetto.persistence.identity`` (BL-054 L0).

Covers the identity contract:
  - stamp then verify confirms role + owner (OK)
  - an unstamped DB verifies as UNSTAMPED, not OK and not corruption
  - a differing role or owner verifies as DIVERGENT (identity fault)
  - re-stamping the same identity is idempotent (single row, provenance kept)
  - re-stamping a *different* identity is refused (swapped-DB signal)
  - missing file raises IdentityError; corrupt file raises DatabaseError
  - the single-row invariant (CHECK id=1) holds
  - the stamp table is _-prefixed, so adopt's domain fingerprint ignores it
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.adopt import _dump_domain_schema
from Gepetto.persistence.identity import (
    IdentityError,
    IdentityState,
    IdentityStampRefused,
    stamp_identity,
    verify_identity,
)


def _make_db(path: Path) -> Path:
    """Create a valid SQLite DB with one domain table. Returns the path."""
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT)")
        conn.commit()
    return path


@pytest.fixture
def db(tmp_path):
    return _make_db(tmp_path / "thing.db")


# ==========================================================================
# Stamp + verify happy path
# ==========================================================================


class TestStampVerifyOk:
    def test_stamp_then_verify_ok(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        result = verify_identity(db, expected_role="registry", expected_owner="EC")
        assert result.ok
        assert result.state is IdentityState.OK
        assert result.observed_role == "registry"
        assert result.observed_owner == "EC"

    def test_created_from_recorded(self, db):
        stamp_identity(
            db, db_role="registry", schema_owner="EC", created_from="adopt"
        )
        with closing(sqlite3.connect(str(db))) as conn:
            row = conn.execute(
                "SELECT created_from FROM _sys_metadata WHERE id = 1"
            ).fetchone()
        assert row[0] == "adopt"


# ==========================================================================
# Unstamped + divergent
# ==========================================================================


class TestVerifyClassification:
    def test_unstamped_db(self, db):
        result = verify_identity(db, expected_role="registry", expected_owner="EC")
        assert not result.ok
        assert result.state is IdentityState.UNSTAMPED
        assert result.observed_role is None

    def test_divergent_role(self, db):
        stamp_identity(db, db_role="governance", schema_owner="MK")
        result = verify_identity(db, expected_role="registry", expected_owner="MK")
        assert not result.ok
        assert result.state is IdentityState.DIVERGENT
        assert result.observed_role == "governance"

    def test_divergent_owner(self, db):
        stamp_identity(db, db_role="registry", schema_owner="MK")
        result = verify_identity(db, expected_role="registry", expected_owner="EC")
        assert not result.ok
        assert result.state is IdentityState.DIVERGENT
        assert result.observed_owner == "MK"


# ==========================================================================
# Idempotence + refuse-overwrite (validate-before-overwrite)
# ==========================================================================


class TestStampOverwrite:
    def test_idempotent_same_identity(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        # Second identical stamp must not raise and must not duplicate rows.
        stamp_identity(db, db_role="registry", schema_owner="EC")
        with closing(sqlite3.connect(str(db))) as conn:
            count = conn.execute("SELECT COUNT(*) FROM _sys_metadata").fetchone()[0]
        assert count == 1

    def test_idempotent_keeps_first_provenance(self, db):
        stamp_identity(
            db, db_role="registry", schema_owner="EC", created_from="adopt"
        )
        stamp_identity(
            db, db_role="registry", schema_owner="EC", created_from="manual"
        )
        with closing(sqlite3.connect(str(db))) as conn:
            row = conn.execute(
                "SELECT created_from FROM _sys_metadata WHERE id = 1"
            ).fetchone()
        # Idempotent re-stamp is a no-op; first provenance is preserved.
        assert row[0] == "adopt"

    def test_refuse_differing_role(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        with pytest.raises(IdentityStampRefused) as exc:
            stamp_identity(db, db_role="governance", schema_owner="EC")
        assert exc.value.observed_role == "registry"
        assert exc.value.attempted_role == "governance"

    def test_refuse_differing_owner(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        with pytest.raises(IdentityStampRefused):
            stamp_identity(db, db_role="registry", schema_owner="MK")

    def test_refused_stamp_leaves_original_intact(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        with pytest.raises(IdentityStampRefused):
            stamp_identity(db, db_role="governance", schema_owner="MK")
        result = verify_identity(db, expected_role="registry", expected_owner="EC")
        assert result.ok


# ==========================================================================
# Error surfaces: missing file, corrupt file, single-row invariant
# ==========================================================================


class TestErrorSurfaces:
    def test_stamp_missing_file_raises(self, tmp_path):
        with pytest.raises(IdentityError):
            stamp_identity(
                tmp_path / "nope.db", db_role="registry", schema_owner="EC"
            )

    def test_verify_missing_file_raises(self, tmp_path):
        with pytest.raises(IdentityError):
            verify_identity(
                tmp_path / "nope.db", expected_role="registry", expected_owner="EC"
            )

    def test_corrupt_file_raises_databaseerror(self, tmp_path):
        bad = tmp_path / "corrupt.db"
        bad.write_bytes(b"this is not a sqlite database header")
        with pytest.raises(sqlite3.DatabaseError):
            verify_identity(bad, expected_role="registry", expected_owner="EC")

    def test_single_row_invariant(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        # A second row violates the CHECK(id=1) / PK single-row guard.
        with closing(sqlite3.connect(str(db))) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO _sys_metadata "
                    "(id, db_role, schema_owner, stamped_at) "
                    "VALUES (2, 'x', 'y', 'now')"
                )


# ==========================================================================
# No fingerprint break: adopt's domain dump ignores the stamp table
# ==========================================================================


class TestFingerprintNeutral:
    def test_stamp_table_excluded_from_domain_schema(self, db):
        stamp_identity(db, db_role="registry", schema_owner="EC")
        schema = _dump_domain_schema(db)
        joined = "\n".join(schema)
        assert "_sys_metadata" not in joined
        assert "widgets" in joined
