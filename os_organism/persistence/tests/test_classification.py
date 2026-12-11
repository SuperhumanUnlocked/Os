"""
Synthetic tests for ``os_organism.persistence.classification``.

Covers the parser (structure + duplicates), schema introspection (framework
tables excluded narrowly), and every enforcement fault code in order:
identity -> vocabulary -> coverage -> staleness, plus the positive pass
against the real MK resilience policy vocabulary.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.persistence.classification import (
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
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.resilience_policy import load_resilience_policy

# Real MK vocabulary: table durable-curated/transient-runtime;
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


# Parser


def _raw() -> dict:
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


def _without_role(raw):
    del raw["db_role"]


def _tables_as_mapping(raw):
    raw["tables"] = {}


def _duplicate_table(raw):
    raw["tables"].append(raw["tables"][0])


def _duplicate_column(raw):
    raw["tables"][0]["columns"].append({"column": "id", "column_class": "seedable-local"})


class TestParser:
    @pytest.mark.tier_b
    @pytest.mark.parametrize(("damage", "refused"), [
        pytest.param(None, False, id="valid-roundtrip"),
        pytest.param(_without_role, True, id="missing-db_role"),
        pytest.param(_tables_as_mapping, True, id="tables-not-a-list"),
        pytest.param(_duplicate_table, True, id="duplicate-table"),
        pytest.param(_duplicate_column, True, id="duplicate-column"),
    ])
    def test_a_raw_manifest_is_parsed_or_refused(self, damage, refused):
        raw = _raw()
        if damage is not None:
            damage(raw)
        if refused:
            with pytest.raises(ManifestParseError):
                parse_manifest(raw)
        else:
            m = parse_manifest(raw)
            assert m.db_role == "registry"
            assert m.tables[0].table == "widgets"
            assert m.tables[0].columns[0].column_class == "seedable-public"


# Introspection


class TestIntrospection:
    def test_excludes_framework_tables(self, db):
        # db is stamped -> has _sys_metadata; it must not appear.
        schema = introspect_schema(db)
        assert set(schema) == {"widgets", "secrets"}
        assert "_sys_metadata" not in schema

    def test_columns_reported(self, db):
        schema = introspect_schema(db)
        assert schema["widgets"] == ("id", "name")


# Enforcement — fault by fault, in order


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


def _widgets(table_class: str = "durable-curated", *extra: ColumnClassification,
             name_class: str = "seedable-public") -> TableClassification:
    return TableClassification(
        table="widgets", table_class=table_class,
        columns=(ColumnClassification("id", "seedable-public"),
                 ColumnClassification("name", name_class), *extra),
    )


def _with_widgets(widgets: TableClassification) -> DbClassificationManifest:
    m = _full_manifest()
    return DbClassificationManifest(m.db_role, m.schema_owner, (widgets, m.tables[1]))


def _with_ghost_table() -> DbClassificationManifest:
    m = _full_manifest()
    ghost = TableClassification(
        table="ghosts", table_class="durable-curated",
        columns=(ColumnClassification("x", "seedable-public"),),
    )
    return DbClassificationManifest(m.db_role, m.schema_owner, m.tables + (ghost,))


class TestVocabularyAndStaleness:
    """The real MK vocabulary, and no manifest entry the schema no longer has.
    `None` = the full manifest validates."""

    @pytest.mark.tier_b
    @pytest.mark.parametrize(("manifest", "fault"), [
        pytest.param(lambda: _with_widgets(_widgets("bogus-class")),
                     ClassificationFault.UNKNOWN_TABLE_CLASS, id="unknown-table-class"),
        pytest.param(lambda: _with_widgets(_widgets(name_class="bogus-col-class")),
                     ClassificationFault.UNKNOWN_COLUMN_CLASS, id="unknown-column-class"),
        pytest.param(_with_ghost_table, ClassificationFault.STALE_MANIFEST_TABLE, id="stale-table"),
        pytest.param(lambda: _with_widgets(_widgets("durable-curated",
                                                    ColumnClassification("ghost_col", "seedable-public"))),
                     ClassificationFault.STALE_MANIFEST_COLUMN, id="stale-column"),
        pytest.param(_full_manifest, None, id="full-valid-manifest"),
    ])
    def test_a_manifest_is_validated_against_vocabulary_and_schema(self, db, manifest, fault):
        if fault is None:
            assert validate_manifest(db, manifest(), POLICY) is None
        else:
            with pytest.raises(ClassificationError) as exc:
                validate_manifest(db, manifest(), POLICY)
            assert exc.value.code is fault
