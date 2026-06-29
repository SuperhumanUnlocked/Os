# ---
# Header_Standard: "V1.4"
# Title: "DB Classification Manifest + Enforcement"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.Persistence"
# FilePath: "Gepetto/persistence/classification.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Owner classification-manifest contract + enforcement engine; vocabulary lives in MK policy, persistence only enforces."
# DocID: "a1b2c3d4e5f67890123456789abc000a"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: ["Gepetto.Persistence"]
# ---
"""
DB classification manifest contract + enforcement (BL-054 AP-1b).

Three-tier ownership (concept §2): MK policy owns the approved class
**vocabulary**; DB owners own the factual **classification manifest** of
their own tables/columns; persistence owns the **mechanics** that enforce
the two against the live schema and refuse on disagreement.

This module is the persistence mechanics + the manifest contract. It does
**not** carry the vocabulary — class names are plain strings, validated
strictly against ``policy.classification_vocabulary`` (the single source of
truth in the MK resilience policy). No ``TableClass``/``ColumnClass`` enum
lives here, by design: a second copy of the vocabulary would drift.

``validate_manifest`` enforces, in order, and hard-aborts on the first
fault with a structured ``ClassificationFault`` code:

  1. identity   — the live DB's L0 stamp must confirm the manifest's
                  ``db_role`` + ``schema_owner`` (don't classify a swapped DB).
  2. vocabulary — every table/column class must be in the MK policy vocab.
  3. coverage   — every live domain table and column must be classified
                  (the "unclassified new column -> hard-abort" guard).
  4. staleness  — manifest entries must correspond to live tables/columns.

Framework tables are excluded narrowly: ``sqlite_*``, ``_schema_version``,
``_sys_metadata``. Everything else is domain data and must be classified.

AP-1b scope = contract + parser + engine + synthetic tests. The real
registry/governance manifests and their live-schema sync land at AP-1c /
AP-4.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import yaml

from Gepetto.persistence._db import connect_read
from Gepetto.persistence.identity import IdentityState, verify_identity
from Gepetto.persistence.resilience_policy import ResiliencePolicy

# Tables excluded from classification: SQLite internals + framework metadata.
# Narrow by design — any other table is domain data and must be classified.
_FRAMEWORK_TABLES = frozenset({"_schema_version", "_sys_metadata"})


class ClassificationFault(StrEnum):
    """Structured reason a manifest failed enforcement."""
    IDENTITY_MISMATCH = "identity_mismatch"
    UNKNOWN_TABLE_CLASS = "unknown_table_class"
    UNKNOWN_COLUMN_CLASS = "unknown_column_class"
    UNCLASSIFIED_TABLE = "unclassified_table"
    UNCLASSIFIED_COLUMN = "unclassified_column"
    STALE_MANIFEST_TABLE = "stale_manifest_table"
    STALE_MANIFEST_COLUMN = "stale_manifest_column"


class ManifestParseError(ValueError):
    """The raw manifest mapping is structurally malformed."""


class ClassificationError(RuntimeError):
    """A manifest failed enforcement against schema / policy / identity.

    Attributes:
        code: structured ``ClassificationFault`` for machine handling.
    """

    def __init__(self, message: str, *, code: ClassificationFault):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ColumnClassification:
    column: str
    column_class: str


@dataclass(frozen=True)
class TableClassification:
    table: str
    table_class: str
    columns: tuple[ColumnClassification, ...]


@dataclass(frozen=True)
class DbClassificationManifest:
    """An owner's factual classification of one DB's tables/columns.

    ``db_role`` + ``schema_owner`` declare which L0 identity this manifest
    is for; enforcement verifies the live DB carries that stamp.
    """
    db_role: str
    schema_owner: str
    tables: tuple[TableClassification, ...]


# ==========================================================================
# Parser
# ==========================================================================


def _require_str(value: object, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise ManifestParseError(f"{where} must be a non-empty string")
    return value


def parse_manifest(raw: object) -> DbClassificationManifest:
    """Validate a raw ``classification_manifest`` section into a manifest.

    Raises ``ManifestParseError`` on structural problems (missing keys,
    wrong types, duplicate table or column entries).
    """
    if not isinstance(raw, Mapping):
        raise ManifestParseError("classification_manifest must be a mapping")

    db_role = _require_str(raw.get("db_role"), "db_role")
    schema_owner = _require_str(raw.get("schema_owner"), "schema_owner")

    tables_raw = raw.get("tables")
    if not isinstance(tables_raw, list):
        raise ManifestParseError("tables must be a list")

    seen_tables: set[str] = set()
    tables: list[TableClassification] = []
    for entry in tables_raw:
        if not isinstance(entry, Mapping):
            raise ManifestParseError("each table entry must be a mapping")
        table = _require_str(entry.get("table"), "table")
        if table in seen_tables:
            raise ManifestParseError(f"duplicate table entry: {table!r}")
        seen_tables.add(table)
        table_class = _require_str(
            entry.get("table_class"), f"table_class for {table!r}"
        )

        cols_raw = entry.get("columns")
        if not isinstance(cols_raw, list):
            raise ManifestParseError(f"columns for {table!r} must be a list")
        seen_cols: set[str] = set()
        columns: list[ColumnClassification] = []
        for col in cols_raw:
            if not isinstance(col, Mapping):
                raise ManifestParseError(
                    f"each column entry for {table!r} must be a mapping"
                )
            cname = _require_str(col.get("column"), f"column in {table!r}")
            if cname in seen_cols:
                raise ManifestParseError(
                    f"duplicate column {cname!r} in table {table!r}"
                )
            seen_cols.add(cname)
            cclass = _require_str(
                col.get("column_class"),
                f"column_class for {table!r}.{cname!r}",
            )
            columns.append(ColumnClassification(column=cname, column_class=cclass))

        tables.append(
            TableClassification(
                table=table,
                table_class=table_class,
                columns=tuple(columns),
            )
        )

    return DbClassificationManifest(
        db_role=db_role,
        schema_owner=schema_owner,
        tables=tuple(tables),
    )


def load_manifest(path: str | Path) -> DbClassificationManifest:
    """Load + parse an owner classification manifest from a YAML file.

    Raises:
        ManifestParseError: the file is missing the top-level
            ``classification_manifest`` key or is structurally malformed.
        OSError:            the file cannot be read.
    """
    path = Path(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, Mapping) or "classification_manifest" not in raw:
        raise ManifestParseError(
            "top-level 'classification_manifest' key missing"
        )
    return parse_manifest(raw["classification_manifest"])


# ==========================================================================
# Schema introspection
# ==========================================================================


def introspect_schema(db_path: str | Path) -> dict[str, tuple[str, ...]]:
    """Return ``{domain_table: (column, ...)}`` for the live DB.

    Excludes ``sqlite_*`` and framework metadata tables. Read-only.

    Raises:
        sqlite3.DatabaseError: ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)
    schema: dict[str, tuple[str, ...]] = {}
    with closing(connect_read(db_path)) as conn:
        names = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table'"
            )
        ]
        domain = [
            n for n in names
            if not n.startswith("sqlite_") and n not in _FRAMEWORK_TABLES
        ]
        for name in domain:
            cols = [
                row[1]  # PRAGMA table_info: (cid, name, type, notnull, dflt, pk)
                for row in conn.execute(f'PRAGMA table_info("{name}")')
            ]
            schema[name] = tuple(cols)
    return schema


# ==========================================================================
# Enforcement
# ==========================================================================


def validate_manifest(
    db_path: str | Path,
    manifest: DbClassificationManifest,
    policy: ResiliencePolicy,
) -> None:
    """Enforce a manifest against the live DB, the MK policy, and L0 identity.

    Hard-aborts on the first fault with a structured ``ClassificationError``.
    Order: identity -> vocabulary -> coverage -> staleness.

    Raises:
        ClassificationError:   on any enforcement fault (see ``.code``).
        sqlite3.DatabaseError: ``db_path`` is not a valid SQLite database.
    """
    db_path = Path(db_path)

    # 1. Identity: the live DB must carry the L0 stamp this manifest targets.
    identity = verify_identity(
        db_path,
        expected_role=manifest.db_role,
        expected_owner=manifest.schema_owner,
    )
    if identity.state is not IdentityState.OK:
        raise ClassificationError(
            f"Manifest targets role={manifest.db_role!r} "
            f"owner={manifest.schema_owner!r}, but the DB identity is "
            f"{identity.state.value}: {identity.reason}",
            code=ClassificationFault.IDENTITY_MISMATCH,
        )

    table_vocab = set(policy.classification_vocabulary.table_classes)
    column_vocab = set(policy.classification_vocabulary.column_classes)

    # 2. Vocabulary: every class name must be MK-approved.
    for t in manifest.tables:
        if t.table_class not in table_vocab:
            raise ClassificationError(
                f"table {t.table!r} uses table_class {t.table_class!r} "
                f"not in the MK vocabulary {sorted(table_vocab)}",
                code=ClassificationFault.UNKNOWN_TABLE_CLASS,
            )
        for c in t.columns:
            if c.column_class not in column_vocab:
                raise ClassificationError(
                    f"{t.table!r}.{c.column!r} uses column_class "
                    f"{c.column_class!r} not in the MK vocabulary "
                    f"{sorted(column_vocab)}",
                    code=ClassificationFault.UNKNOWN_COLUMN_CLASS,
                )

    schema = introspect_schema(db_path)
    by_table = {t.table: t for t in manifest.tables}

    # 3. Coverage: every live table + column must be classified.
    for table, columns in schema.items():
        mt = by_table.get(table)
        if mt is None:
            raise ClassificationError(
                f"live table {table!r} is not classified in the manifest",
                code=ClassificationFault.UNCLASSIFIED_TABLE,
            )
        classified_cols = {c.column for c in mt.columns}
        for col in columns:
            if col not in classified_cols:
                raise ClassificationError(
                    f"live column {table!r}.{col!r} is not classified "
                    f"(new column? add it to the manifest)",
                    code=ClassificationFault.UNCLASSIFIED_COLUMN,
                )

    # 4. Staleness: manifest entries must correspond to live schema.
    for t in manifest.tables:
        if t.table not in schema:
            raise ClassificationError(
                f"manifest table {t.table!r} does not exist in the live schema",
                code=ClassificationFault.STALE_MANIFEST_TABLE,
            )
        live_cols = set(schema[t.table])
        for c in t.columns:
            if c.column not in live_cols:
                raise ClassificationError(
                    f"manifest column {t.table!r}.{c.column!r} does not "
                    f"exist in the live schema",
                    code=ClassificationFault.STALE_MANIFEST_COLUMN,
                )
