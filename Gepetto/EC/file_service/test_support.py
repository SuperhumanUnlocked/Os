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


# Loopback IP the FastAPI TestClient must present so the AP-4 resolver (which
# needs a real IP, not the TestClient default host "testclient") can match an
# ip_allowlist binding. Pass to TestClient(app, client=TESTCLIENT_ADDR).
TESTCLIENT_ADDR = ("127.0.0.1", 50000)


def seed_ip_bindings(governance_db, mapping) -> None:
    """Seed ip_allowlist client_bindings for HTTP auth tests (BL-062 AP-4).

    After the service.yaml cut, the resolver reads IP bindings from
    governance.db, so HTTP tests must bind their internal caller slots here
    (previously service.yaml ``ip_client_binding`` did this). Writes via the
    real ``GovernanceTooling.replace_active_client_bindings`` (delete+insert).

    Args:
        governance_db: Path to the ephemeral governance.db.
        mapping: ``dict[client_id, list[ip_or_cidr]]`` — each client's active
                 bindings are replaced with those ip_allowlist values.
    """
    from Gepetto.MK.governance.identity import BindingKind, BindingSpec
    from Gepetto.MK.governance.tooling import GovernanceTooling

    tooling = GovernanceTooling(governance_db)
    for client_id, ips in mapping.items():
        tooling.replace_active_client_bindings(
            client_id,
            [BindingSpec(BindingKind.IP_ALLOWLIST, ip) for ip in ips],
            actor="test",
        )


def seed_anchor_binding(governance_db, client_id, anchor) -> None:
    """Seed a process_anchor binding for an external client (BL-062 AP-4 MCP path).

    Replaces ``client_id``'s active bindings with a single process_anchor whose
    value is ``anchor`` (what the MCP adapter presents via ACCESS_ADAPTER_ANCHOR).
    """
    from Gepetto.MK.governance.identity import BindingKind, BindingSpec
    from Gepetto.MK.governance.tooling import GovernanceTooling

    GovernanceTooling(governance_db).replace_active_client_bindings(
        client_id,
        [BindingSpec(BindingKind.PROCESS_ANCHOR, anchor)],
        actor="test",
    )
