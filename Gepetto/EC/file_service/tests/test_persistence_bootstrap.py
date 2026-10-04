"""
Bootstrap Contract Tests

Locks in the new test/production bootstrap pattern introduced when the
M² store _init_db() methods were removed:

  1. apply_access_migrations(db_path) prepares the access.db schema
     against an empty file via the persistence MigrationRunner.
  2. AccessService starts cleanly against a freshly prepared DB.
  3. A basic routed read (capability gate + executor) works end-to-end
     against the bootstrapped DB.

This test is the canonical proof that fresh deployments and test
fixtures share the same path: migrate first, then construct the
service. There is no longer a hidden lazy-schema-create in the
store constructors.
"""

import sqlite3
from pathlib import Path

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2.flow.operation_params import ReadPreviewParams
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db


def _build_min_config(workspace: Path) -> Path:
    """Create workspace/config and return it.

    No service.yaml is written: AccessService has no file-backed config
    (BL-132 AP-2A). The directory still anchors the ephemeral data dir.
    """
    config_dir = workspace / "config"
    config_dir.mkdir()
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

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="bootstrap_smoke_client",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
    )

    # Must not raise.
    service = AccessService(config_dir=str(config_dir), mk_db_path=governance_db)

    # Smoke: a basic routed read works end-to-end. An auto read grant on an
    # existing file in the per-client workspace_root must succeed.
    router = OperationRouter.compose(service, channel="http")
    result = router.route_read(
        "external_1", "read_preview", ReadPreviewParams(path="sample.txt")
    )
    assert result.outcome == "success"
