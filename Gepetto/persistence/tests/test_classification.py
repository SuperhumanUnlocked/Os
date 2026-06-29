# ---
# Header_Standard: "V1.4"
# Title: "Classification Manifest Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Persistence.Tests"
# FilePath: "Gepetto/persistence/tests/test_classification.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Synthetic tests for the classification manifest parser + enforcement engine (BL-054 AP-1b)."
# DocID: "a1b2c3d4e5f67890123456789abc100a"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
Synthetic tests for ``Gepetto.persistence.classification`` (BL-054 AP-1b).

Covers the parser (structure + duplicates), schema introspection (framework
tables excluded narrowly), and every enforcement fault code in order:
identity -> vocabulary -> coverage -> staleness, plus the positive pass
against the real MK resilience policy vocabulary (AP-1a).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from Gepetto.persistence.classification import (
    ClassificationError,
    ClassificationFault,
    ColumnClassification,
    DbClassificationManifest,
    ManifestParseError,
    TableClassification,
    introspect_schema,
    parse_manifest,
    validate_manifest,
)
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.resilience_policy import load_resilience_policy

# Real MK vocabulary (AP-1a): table durable-curated/transient-runtime;
# column seedable-public/seedable-local/secret-never-seed/runtime-never-seed.
POLICY = load_resilience_policy().policy


def _make_db(path: Path, *, role: str = "registry", owner: str = "EC",
             stamp: bool = True) -> Path:
    """Two domain tables (widgets, secrets); optionally L0-stamped."""
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute("CREATE TABLE widgets (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("CREATE TABLE secrets (id INTEGER PRIMARY KEY, token TEXT)")
        conn.commit()
    if stamp:
        stamp_identity(path, db_role=role, schema_owner=owner)
    return path


def _full_manifest(role: str = "registry", owner: str = "EC"
                   ) -> DbClassificationManifest:
    """A manifest that fully + validly classifies the _make_db schema."""
    return DbClassificationManifest(
        db_role=role,
        schema_owner=owner,
        tables=(
            TableClassification(
                table="widgets",
                table_class="durable-curated",
                columns=(
                    ColumnClassification("id", "seedable-public"),
                    ColumnClassification("name", "seedable-public"),
                ),
            ),
            TableClassification(
                table="secrets",
                table_class="transient-runtime",
                columns=(
                    ColumnClassification("id", "seedable-public"),
                    ColumnClassification("token", "secret-never-seed"),
                ),
            ),
        ),
    )


@pytest.fixture
def db(tmp_path):
    return _make_db(tmp_path / "registry.db")


# ==========================================================================
# Parser
# ==========================================================================


class TestParser:
    def _raw(self):
        return {
            "db_role": "registry",
            "schema_owner": "EC",
            "tables": [
                {
                    "table": "widgets",
                    "table_class": "durable-curated",
                    "columns": [
                        {"column": "id", "column_class": "seedable-public"},
                    ],
                }
            ],
        }

    def test_valid_roundtrip(self):
        m = parse_manifest(self._raw())
        assert m.db_role == "registry"
        assert m.tables[0].table == "widgets"
        assert m.tables[0].columns[0].column_class == "seedable-public"

    def test_missing_db_role(self):
        raw = self._raw()
        del raw["db_role"]
        with pytest.raises(ManifestParseError):
            parse_manifest(raw)

    def test_tables_must_be_list(self):
        raw = self._raw()
        raw["tables"] = {}
        with pytest.raises(ManifestParseError):
            parse_manifest(raw)

    def test_duplicate_table(self):
        raw = self._raw()
        raw["tables"].append(raw["tables"][0])
        with pytest.raises(ManifestParseError):
            parse_manifest(raw)

    def test_duplicate_column(self):
        raw = self._raw()
        raw["tables"][0]["columns"].append(
            {"column": "id", "column_class": "seedable-local"}
        )
        with pytest.raises(ManifestParseError):
            parse_manifest(raw)


# ==========================================================================
# Introspection
# ==========================================================================


class TestIntrospection:
    def test_excludes_framework_tables(self, db):
        # db is stamped -> has _sys_metadata; it must not appear.
        schema = introspect_schema(db)
        assert set(schema) == {"widgets", "secrets"}
        assert "_sys_metadata" not in schema

    def test_columns_reported(self, db):
        schema = introspect_schema(db)
        assert schema["widgets"] == ("id", "name")


# ==========================================================================
# Enforcement — fault by fault, in order
# ==========================================================================


class TestIdentity:
    def test_unstamped_db_is_identity_mismatch(self, tmp_path):
        path = _make_db(tmp_path / "r.db", stamp=False)
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(path, _full_manifest(), POLICY)
        assert exc.value.code is ClassificationFault.IDENTITY_MISMATCH

    def test_wrong_role_is_identity_mismatch(self, db):
        # db stamped registry/EC; manifest claims governance/MK.
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, _full_manifest("governance", "MK"), POLICY)
        assert exc.value.code is ClassificationFault.IDENTITY_MISMATCH


class TestVocabulary:
    def test_unknown_table_class(self, db):
        m = _full_manifest()
        bad = TableClassification(
            table="widgets", table_class="bogus-class",
            columns=m.tables[0].columns,
        )
        m = DbClassificationManifest(m.db_role, m.schema_owner, (bad, m.tables[1]))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.UNKNOWN_TABLE_CLASS

    def test_unknown_column_class(self, db):
        m = _full_manifest()
        bad = TableClassification(
            table="widgets", table_class="durable-curated",
            columns=(
                ColumnClassification("id", "seedable-public"),
                ColumnClassification("name", "bogus-col-class"),
            ),
        )
        m = DbClassificationManifest(m.db_role, m.schema_owner, (bad, m.tables[1]))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.UNKNOWN_COLUMN_CLASS


class TestCoverage:
    def test_unclassified_table(self, db):
        m = _full_manifest()
        # Drop the secrets table entry entirely.
        m = DbClassificationManifest(m.db_role, m.schema_owner, (m.tables[0],))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.UNCLASSIFIED_TABLE

    def test_unclassified_column(self, db):
        m = _full_manifest()
        # widgets missing the 'name' column.
        widgets = TableClassification(
            table="widgets", table_class="durable-curated",
            columns=(ColumnClassification("id", "seedable-public"),),
        )
        m = DbClassificationManifest(m.db_role, m.schema_owner,
                                     (widgets, m.tables[1]))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.UNCLASSIFIED_COLUMN


class TestStaleness:
    def test_stale_manifest_table(self, db):
        m = _full_manifest()
        ghost = TableClassification(
            table="ghosts", table_class="durable-curated",
            columns=(ColumnClassification("x", "seedable-public"),),
        )
        m = DbClassificationManifest(m.db_role, m.schema_owner,
                                     m.tables + (ghost,))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.STALE_MANIFEST_TABLE

    def test_stale_manifest_column(self, db):
        m = _full_manifest()
        widgets = TableClassification(
            table="widgets", table_class="durable-curated",
            columns=m.tables[0].columns + (
                ColumnClassification("ghost_col", "seedable-public"),
            ),
        )
        m = DbClassificationManifest(m.db_role, m.schema_owner,
                                     (widgets, m.tables[1]))
        with pytest.raises(ClassificationError) as exc:
            validate_manifest(db, m, POLICY)
        assert exc.value.code is ClassificationFault.STALE_MANIFEST_COLUMN


class TestPositive:
    def test_full_valid_manifest_passes(self, db):
        # No raise: stamped DB, real vocab, full coverage, no stale entries.
        validate_manifest(db, _full_manifest(), POLICY)
