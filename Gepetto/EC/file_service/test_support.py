# ---
# Header_Standard: "V1.4"
# Title: "Access Service Test Support"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService"
# FilePath: "Gepetto/EC/file_service/test_support.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Public test-support helpers for access service tests: DB preparation via MigrationRunner."
# DocID: "a1c2e3s5s7s9s0d2b4t6e8s900112233445566ff"
# Visibility: "Visible"
# Calls: ["Gepetto.Persistence"]
# DependsOn: []
# ---
"""
Public test-support helpers for the Access Service.

This module is the canonical home for cross-module test infrastructure
that prepares an access.db SQLite database via the MigrationRunner.
Introduced by BL-05X AP-2 after _init_db() removal from the M² stores:
once the stores no longer create their schema lazily on construction,
every test that builds AccessService or its stores against a fresh
tmp_path must explicitly apply the migrations first.

Semantics:
  - Public, importable from anywhere in the test tree.
  - NOT production code. Production bootstraps access.db via the
    persistence layer's CLI (``python -m Gepetto.persistence migrate up
    --db access``) prior to Workbench start. The Workbench start-script
    only runs ``persistence status`` as preflight; it does not migrate.
  - Strict scope: only the migration-application helper lives here.
    Other test scaffolding (fixtures, instance builders) stays inline
    in the individual test files.

Mirrors the pattern of:
  - Gepetto/EC/registry/test_support.py
  - Gepetto/MK/governance/testing.py
"""
from __future__ import annotations

from pathlib import Path

from Gepetto.persistence.runner import MigrationRunner

_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def apply_access_migrations(db_path) -> None:
    """Apply all currently present access migrations to prepare a DB.

    Idempotent: a second call on an already-prepared DB is a no-op — the
    runner returns an empty plan when no migrations are pending.

    The parent directory of ``db_path`` must already exist; this helper
    does not create directories (consistent with the registry helper).

    Args:
        db_path: Path or str where the DB will be prepared.
    """
    MigrationRunner(db_path, _MIGRATIONS_DIR).migrate_up()
