# ---
# Header_Standard: "V1.4"
# Title: "RegistryTooling Snapshot-Hook Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_tooling_snapshot_hook.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Injection-contract tests for RegistryTooling's curation-snapshot hook (BL-054 B3-3): trigger fires once post-success, no-op writes do not, hook failure never blocks the write. Spy hook, pure in-memory."
# DocID: "b3c3d2e4f5a6789012345678901b33c3"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["Gepetto.EC.Registry"]
# ---
"""
Injection-contract tests for RegistryTooling's curation-snapshot hook (B3-3).

These assert only the *facade contract*: a durable-curated write fires the
injected hook exactly once, post-success, with the operation name; a no-op
write (missing profile) does not; a hook with no injection is a clean no-op;
and a failing hook never blocks the write (best-effort).

They use a spy hook, so they stay pure in-memory — no real snapshots, no
persistence spec resolution (the facade never resolves specs itself). The
producer + coalesce mechanics live in persistence/tests/test_snapshot.py.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.registry.tooling import RegistryTooling


@pytest.fixture(autouse=True)
def _redirect_backups(tmp_path, monkeypatch):
    """Keep _auto_export (delete/import pre-backup) off the real backups dir."""
    monkeypatch.setattr(
        "Gepetto.EC.registry.tooling._BACKUP_DIR", tmp_path / "backups"
    )


def _inst(i: int) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=f"vllm-test-{i}",
        model_id=f"model-{i}",
        runtime="vllm",
        device="spark",
        last_updated="2020-01-01T00:00:00+00:00",
        registered_at="2020-01-01T00:00:00+00:00",
        client_id="internal",
        model_display_name=f"Display {i}",
        worker_status="supported",
    )


def _store(tmp_path):
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    return RegistryStore(db)


class TestRegistryToolingSnapshotHook:
    """The hook is injected (never resolved by the facade) and fires
    best-effort, post-success, once per real durable-curated write.
    """

    def test_add_fires_hook_once(self, tmp_path):
        events: list[str] = []
        with _store(tmp_path) as store:
            RegistryTooling(store, snapshot_hook=events.append).add_instance(
                _inst(0)
            )
        assert events == ["add_instance"]

    def test_update_fires_only_on_real_update(self, tmp_path):
        events: list[str] = []
        with _store(tmp_path) as store:
            t = RegistryTooling(store, snapshot_hook=events.append)
            t.add_instance(_inst(0))
            events.clear()
            t.update_instance("vllm-test-0", device="spark2")
            assert events == ["update_instance"]
            # A missing profile is a no-op write -> no hook.
            t.update_instance("does-not-exist", device="x")
            assert events == ["update_instance"]

    def test_delete_fires_only_on_real_delete(self, tmp_path):
        events: list[str] = []
        with _store(tmp_path) as store:
            t = RegistryTooling(store, snapshot_hook=events.append)
            t.add_instance(_inst(0))
            events.clear()
            t.delete_instance("does-not-exist")
            assert events == []  # nothing deleted -> no hook
            t.delete_instance("vllm-test-0")
            assert events == ["delete_instance"]

    def test_import_fires_hook(self, tmp_path):
        events: list[str] = []
        with _store(tmp_path) as store:
            RegistryTooling(store, snapshot_hook=events.append).import_instances(
                [_inst(0), _inst(1)], clear_first=True
            )
        assert events == ["import_instances"]

    def test_no_hook_is_a_clean_noop(self, tmp_path):
        with _store(tmp_path) as store:
            RegistryTooling(store).add_instance(_inst(0))  # no snapshot_hook
            assert store.get_instance("vllm-test-0") is not None

    def test_hook_failure_does_not_block_write(self, tmp_path):
        def boom(operation: str) -> None:
            raise RuntimeError("snapshot blew up")

        with _store(tmp_path) as store:
            RegistryTooling(store, snapshot_hook=boom).add_instance(_inst(0))
            # The write committed despite the failing hook (best-effort).
            assert store.get_instance("vllm-test-0") is not None
