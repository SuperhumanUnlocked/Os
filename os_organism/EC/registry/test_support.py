"""
Public test-support helpers for the EC registry — cross-module test
infrastructure that prepares a registry SQLite database via the MigrationRunner.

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

from os_organism.persistence.runner import MigrationRunner

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def apply_registry_migrations(db_path) -> None:
    """Idempotent: a second call on an already-prepared DB is a no-op — runner
    returns an empty plan when no migrations pending."""
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()
