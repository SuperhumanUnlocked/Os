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

import asyncio
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi import FastAPI

from os_organism.EC.file_service import access_service as access_service_mod
from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.adapters.http_adapter import lifespan
from os_organism.EC.file_service.adapters.mcp_adapter import MCPAdapter
from os_organism.EC.file_service.test_support import (
    apply_access_migrations,
    prepare_access_data_dir,
)
from os_organism.M2.flow.operation_params import ReadPreviewParams
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.persistence import state_root
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY
from os_organism.persistence.tests.test_state_root import (
    active_release,
    mark_state_root,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.persistence_bootstrap.oracle"),
    pytest.mark.os_organism_proof("m2.sessions.wiring"),
    pytest.mark.os_organism_proof("cross.persistence_library_surface.wiring"),
]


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
    service = AccessService(config_dir=str(config_dir), mk_db_path=governance_db, data_dir=data_dir)

    # Smoke: a basic routed read works end-to-end. An auto read grant on an
    # existing file in the per-client workspace_root must succeed.
    router = OperationRouter.compose(service, channel="http")
    result = router.route_read(
        "external_1", "read_preview", ReadPreviewParams(path="sample.txt")
    )
    assert result.outcome == "success"


# BL-162 WO-1a-B: the access data dir is resolved ONCE; access.db and
# pending_payloads both hang off it, and one override moves the pair.


def _governance(tmp_path):
    return provision_test_governance_db(tmp_path, activate=[])


def test_the_data_dir_override_redirects_access_db_and_payloads_together(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    config_dir = _build_min_config(workspace)
    data_dir = tmp_path / "elsewhere" / "access-data"
    prepare_access_data_dir(data_dir)

    service = AccessService(
        config_dir=str(config_dir), mk_db_path=_governance(tmp_path), data_dir=data_dir
    )

    assert service.data_dir == data_dir
    assert service.db_file.parent == data_dir
    assert service.confirmation_hub.payload_dir.parent == data_dir
    assert service.confirmation_hub.payload_dir.is_dir()
    # config_dir no longer implies a data dir beside it.
    assert not (config_dir.parent / "data").exists()


def test_the_default_data_dir_is_the_access_dbspec_directory(tmp_path, monkeypatch):
    """No override: the access DbSpec on the (scratch-seeded) state root."""
    root = tmp_path / "state-root"
    monkeypatch.setitem(state_root._CACHE, None, root)
    access_db = DEFAULT_DB_REGISTRY["access"].db_path
    assert access_db == root / "access" / "access.db"
    prepare_access_data_dir(access_db.parent)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    service = AccessService(
        config_dir=str(_build_min_config(workspace)), mk_db_path=_governance(tmp_path)
    )

    assert service.data_dir == access_db.parent
    assert service.db_file == access_db
    assert service.confirmation_hub.payload_dir == access_db.parent / "pending_payloads"


# --- every startup surface admits its state paths before touching them ---------------



def _entries(root: Path) -> list:
    return sorted((p.relative_to(root).as_posix(), p.read_bytes() if p.is_file() else None)
                  for p in root.rglob("*"))


def _marked_state(root: Path, workspace: Path) -> Path:
    """A state root with current access and governance stores, then marked:
    stores are built before the operator marks the root."""
    prepare_access_data_dir(root / "access")
    (root / "governance").mkdir(parents=True)
    provision_test_governance_db(
        root / "governance", default_workspace_root=workspace,
        activate=[SlotActivation(slot="internal_2", display_name="Spark",
                                 grants={"file_access": {"read": "auto", "write": "confirmation"}})],
    )
    mark_state_root(root)
    return root


def _production(tmp_path, monkeypatch, state: Path) -> None:
    """This code as the active release of a scratch ProdRoot, configured for ``state``."""
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    assert state_root.is_production_root()


def _point_defaults_at(monkeypatch, root: Path) -> None:
    """The default DbSpecs as a misconfigured surface would see them: on ``root``."""
    specs = {name: replace(DEFAULT_DB_REGISTRY[name], db_path=root / name / f"{name}.db")
             for name in ("access", "governance")}
    monkeypatch.setattr(access_service_mod, "DEFAULT_DB_REGISTRY", specs)


def _start_http(app: FastAPI) -> None:
    async def run():
        async with lifespan(app):
            pass
    asyncio.run(run())


def _surfaces(root: Path):
    """Each startup surface, started against the access/governance stores on ``root``."""
    return {
        "http-lifespan": lambda: _start_http(FastAPI()),
        "mcp-direct": lambda: MCPAdapter(
            "internal_2", mk_db_path=root / "governance" / "governance.db", data_dir=root / "access"),
        "test-config": access_service_mod.test_config_loading,
    }


@pytest.mark.parametrize("surface", ["http-lifespan", "mcp-direct", "test-config"])
def test_each_startup_surface_refuses_a_foreign_marked_root_untouched(
    tmp_path, monkeypatch, capsys, surface
):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    own = _marked_state(tmp_path / "own-state", workspace)
    foreign = _marked_state(tmp_path / "rehearsal-state", workspace)
    _production(tmp_path, monkeypatch, own)
    _point_defaults_at(monkeypatch, foreign)
    before = _entries(foreign)

    start = _surfaces(foreign)[surface]
    if surface == "test-config":
        assert start() is False
        assert "NOT_PRODUCTION_ROOT" in capsys.readouterr().out
    else:
        with pytest.raises(state_root.MarkedStateRefused) as exc:
            start()
        assert exc.value.code == "NOT_PRODUCTION_ROOT"
        assert "configured state root" in exc.value.detail
    assert _entries(foreign) == before


@pytest.mark.parametrize("surface", ["http-lifespan", "mcp-direct", "test-config"])
def test_each_startup_surface_starts_on_its_healthy_marked_root(tmp_path, monkeypatch, surface):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    own = _marked_state(tmp_path / "own-state", workspace)
    _production(tmp_path, monkeypatch, own)
    result = _surfaces(own)[surface]()
    assert result is not False


def test_a_missing_productive_access_store_is_never_created_at_start(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    own = _marked_state(tmp_path / "own-state", workspace)
    _production(tmp_path, monkeypatch, own)
    for path in (own / "access").iterdir():
        path.unlink()
    (own / "access").rmdir()
    before = _entries(own)
    with pytest.raises(state_root.MarkedStoreMissing) as exc:
        AccessService(mk_db_path=own / "governance" / "governance.db", data_dir=own / "access")
    assert "restore --db access --snapshot <path>" in exc.value.detail
    assert "migrate up" not in exc.value.detail
    assert _entries(own) == before
