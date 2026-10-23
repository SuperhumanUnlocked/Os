"""Shared M2 test fixtures — permissive caller-gate bypass and a fixed Worker
projection (marker opt-outs)."""

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "real_caller_gate: run against the real M2 caller gate (no permissive bypass)",
    )
    config.addinivalue_line(
        "markers",
        "real_worker_projection: resolve the Worker's tools from MK grants "
        "(the test supplies the governance store)",
    )
    # Inert until the gate machinery declares it: today no lifecycle deselects
    # `tier_b`, so these tests still run at every level.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


@pytest.fixture(autouse=True)
def _bypass_caller_gate(request, monkeypatch):
    """Bypass the caller gate unless the test opts into the real one. Patches the
    service-level facade so both direct-call and TestClient suites pass without a
    transport/roster. Production `_run_caller_gate` is never affected."""
    if request.node.get_closest_marker("real_caller_gate"):
        return
    from Gepetto.M2 import service
    monkeypatch.setattr(service, "_run_caller_gate", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _fixed_worker_projection(request, monkeypatch):
    """BL-165 AP-4. The Worker's tools are read per task from the live MK
    governance DB (`service._resolve_worker_tools`). A routing test must never
    read the operator's governance.db, so unless it opts into the real
    projection -- and then hands in its own store -- the resolver answers the
    maximal Worker projection (every declared Worker tool), which is what the
    retired allowlist granted."""
    if request.node.get_closest_marker("real_worker_projection"):
        return
    from Gepetto.M2 import service
    monkeypatch.setattr(service, "_resolve_worker_tools", service.worker_channel_tools)


@pytest.fixture(scope="session")
def _isolated_result_db(tmp_path_factory):
    """One migrated access.db under the session basetemp, for capture to land in."""
    from Gepetto.EC.file_service.test_support import apply_access_migrations
    db = tmp_path_factory.mktemp("m2-result-store") / "access.db"
    apply_access_migrations(db)
    return db


@pytest.fixture(autouse=True)
def _isolate_result_store(monkeypatch, _isolated_result_db):
    """BL-138 FI-1. Never let a test reach the operator's live `access.db`.

    `service._get_result_store()` resolves its path CODE-relative
    (`service._ACCESS_DB_PATH`), so any test that reaches an execute/result path
    without patching it writes the real workbench database. Five modules did
    patch it — but each from a fixture, so only the tests that REQUESTED that
    fixture were covered; every sibling case in the same module went live.
    Measured before this fixture existed: one `pytest Gepetto/M2` run rewrote
    `execution_results` (8 rows -> 4), all of them test residue, and no other
    table.

    Autouse and unconditional, because the invariant is not "capture is tested
    correctly" but "no test writes outside its tmp_path" — an opt-in cannot carry
    that. Tests that want their own store still patch it in their own fixture and
    win: they set the same attribute later, and monkeypatch restores the real one
    either way.
    """
    from Gepetto.M2 import service
    from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
    store = SQLiteResultStore(_isolated_result_db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
