# ---
# Header_Standard: "V1.4"
# Title: "Registry Test Support"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/test_support.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Public test-support helpers for registry tests: DB preparation via MigrationRunner."
# DocID: "e5f6a7b8c9d0123456789012345ef047"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: []
# ---
"""
Public test-support helpers for the EC registry.

This module is the canonical home for cross-module test infrastructure
that prepares a registry SQLite database via the MigrationRunner. It
replaces the former private location ``Gepetto/EC/registry/tests/_helpers.py``
which lied about its status by carrying an underscore prefix while being
imported across module boundaries (M², router).

Semantics:
  - Public, importable from anywhere in the test tree.
  - NOT production code. Production bootstraps the registry DB via the
    persistence layer's runner directly, not through this helper.
  - Strict scope: only the migration-application helper lives here.
    Other registry test scaffolding (fixtures, instance builders) stays
    inline in the individual test files.
"""
from __future__ import annotations

from pathlib import Path

from Gepetto.persistence.runner import MigrationRunner

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def apply_registry_migrations(db_path) -> None:
    """Apply all currently present registry migrations to prepare a DB.

    Idempotent: a second call on an already-prepared DB is a no-op — the
    runner returns an empty plan when no migrations are pending.

    Args:
        db_path: Path or str where the DB will be prepared.
    """
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()
