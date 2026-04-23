# ---
# Header_Standard: "V1.4"
# Title: "Registry Test Helpers"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/_helpers.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Shared test helpers for registry tests: DB preparation via MigrationRunner."
# DocID: "f1a2b3c4d5e67890123456789abcdef1"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: []
# ---
"""
Shared helpers for registry tests.

Pytest fixtures for the common ``store`` path live in each test file's
fixtures (close to the tests that use them). Standalone helper functions
reused across test bodies live here.

The primary helper ``apply_registry_migrations`` prepares a DB path via
``MigrationRunner``, applying all currently present registry migrations
in version order. This replaces the previous pattern of relying on
``RegistryStore.__init__`` to auto-create the schema, which is removed
in BL-046 Slice 0 AP-11b.
"""
from __future__ import annotations

from pathlib import Path

from Gepetto.persistence.runner import MigrationRunner

_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def apply_registry_migrations(db_path) -> None:
    """Apply all currently present registry migrations to prepare a DB.

    Idempotent: a second call on an already-prepared DB is a no-op — the
    runner returns an empty plan when no migrations are pending.

    Args:
        db_path: Path or str where the DB will be prepared.
    """
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()
