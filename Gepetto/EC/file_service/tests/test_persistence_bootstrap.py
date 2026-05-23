# ---
# Header_Standard: "V1.4"
# Title: "Persistence Bootstrap Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.PersistenceBootstrap"
# FilePath: "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Verifies the BL-05X AP-2 contract: AccessService consumes a
#   migrated access.db prepared via the persistence framework
#   (apply_access_migrations). The M² stores no longer create their
#   schema in _init_db(); the schema must come from the migration
#   baseline. This test locks in the new bootstrap pattern.
# Version: "1.0.0"
# DocID: "bl05xboot01e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
#   - "Gepetto.EC.FileService.TestSupport"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:pyyaml@6.0.1"
# ---

"""
BL-05X AP-2 Bootstrap Contract Tests

Locks in the new test/production bootstrap pattern introduced when the
M² store _init_db() methods were removed:

  1. apply_access_migrations(db_path) prepares the access.db schema
     against an empty file via the persistence MigrationRunner.
  2. AccessService starts cleanly against a freshly prepared DB.
  3. Basic check_access() works end-to-end against the bootstrapped DB.

This test is the canonical proof that fresh deployments and test
fixtures share the same path: migrate first, then construct the
service. There is no longer a hidden lazy-schema-create in the
store constructors.
"""

from pathlib import Path

import pytest
import sqlite3
import yaml

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """Prevent GEPETTO_WORKSPACE_ROOT leaks between tests."""
    monkeypatch.delenv("GEPETTO_WORKSPACE_ROOT", raising=False)
    yield


def _build_min_config(workspace: Path) -> Path:
    """Write a minimal service.yaml inside workspace/config and return config_dir."""
    config_dir = workspace / "config"
    config_dir.mkdir()
    svc = {
        "service": {"name": "Bootstrap Test", "version": "1.0.0"},
        "workspace": {"root": str(workspace)},
        "sessions": {"timeout_minutes": 240},
        "logging": {"level": "INFO"},
    }
    (config_dir / "service.yaml").write_text(yaml.dump(svc))
    return config_dir


def test_apply_access_migrations_creates_schema_on_empty_db(tmp_path):
    """Contract 1: apply_access_migrations against a non-existent DB file
    materialises the access schema (sessions, session_requests,
    executed_requests, workspace_config) and the _schema_version marker.
    """
    db_path = tmp_path / "access.db"
    assert not db_path.exists()

    apply_access_migrations(db_path)

    assert db_path.exists()
    with sqlite3.connect(str(db_path)) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
    # Domain tables that the M² stores expect.
    assert "sessions" in tables
    assert "session_requests" in tables
    assert "executed_requests" in tables
    assert "workspace_config" in tables
    # Persistence framework marker.
    assert "_schema_version" in tables


def test_apply_access_migrations_is_idempotent(tmp_path):
    """Contract 2: re-applying migrations on an already-prepared DB is a
    no-op. The runner returns an empty plan when no migrations are pending.
    """
    db_path = tmp_path / "access.db"
    apply_access_migrations(db_path)
    # Second call must not raise.
    apply_access_migrations(db_path)


def test_access_service_starts_against_freshly_bootstrapped_db(tmp_path):
    """Contract 3: AccessService constructs cleanly against a DB prepared
    via apply_access_migrations — no AttributeError, no OperationalError
    from the startup cleanup queries (cleanup_old_executed,
    cleanup_expired). This is the regression guard for the original
    _init_db()-removal Failure mode.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "sample.txt").write_text("hello\n")

    config_dir = _build_min_config(workspace)

    # Prepare access.db via the persistence framework (production-equivalent).
    data_dir = workspace / "data"
    data_dir.mkdir()
    apply_access_migrations(data_dir / "access.db")

    governance_db = make_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="bootstrap_smoke_client",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
    )

    # Must not raise.
    service = AccessService(config_dir=str(config_dir), mk_db_path=governance_db)

    # Smoke: a basic check_access call works end-to-end. read_auto_approve=True
    # on an existing file in the per-client workspace_root must return allow.
    decision = service.check_access(
        client_id="external_1",
        action="read_preview",
        path="sample.txt",
    )
    assert decision.status == "allow"
