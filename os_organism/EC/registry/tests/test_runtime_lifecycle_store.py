"""
Facade over RegistryStore: tests pin delegation of status and since, the
reconcile mirror contracts, the public surface and read_lifecycle_for_client
shape. Edge rules themselves are the store's and tested there.
"""
from __future__ import annotations

import inspect
import shutil
from pathlib import Path

import pytest

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations


@pytest.fixture(scope="module")
def registry_template(tmp_path_factory):
    """The head schema, migrated once for this module and copied per test."""
    template = tmp_path_factory.mktemp("registry-template") / "registry.db"
    apply_registry_migrations(template)
    pristine = template.read_bytes()
    yield template
    assert template.read_bytes() == pristine, "a test wrote to the shared registry template"


@pytest.fixture(autouse=True)
def _migrate_from_template(registry_template, monkeypatch):
    """Every `apply_registry_migrations` in this module copies the template.

    A path that already holds a database still goes through the real runner,
    which keeps the helper's idempotent contract for a second call.
    """
    migrate = apply_registry_migrations

    def copy_or_migrate(db_path):
        db_path = Path(db_path)
        if db_path.exists():
            migrate(db_path)
            return
        sidecars = sorted(p.name for p in registry_template.parent.iterdir() if p != registry_template)
        assert not sidecars, f"registry template has sidecars: {sidecars}"
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(registry_template, db_path)

    monkeypatch.setattr(f"{__name__}.apply_registry_migrations", copy_or_migrate)


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_lifecycle.db"


@pytest.fixture
def store(db_path):
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


@pytest.fixture
def lifecycle(store):
    return RuntimeLifecycleStore(store)


def _seed(store, profile_id: str, client_id: str = "internal_2",
          endpoint: str = "http://127.0.0.1:8001") -> None:
    inst = RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id=f"model-{profile_id}",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03",
        registered_at="2026-05-03",
        client_id=client_id,
        endpoint=endpoint,
    )
    store.add_instance(inst)


# Delegation + write behaviour

class TestUpdateRuntimeLifecycle:

    def test_invalid_transition_propagates_error(self, lifecycle, store):
        _seed(store, "p1")
        with pytest.raises(ValueError, match="Invalid transition"):
            lifecycle.update_runtime_lifecycle("p1", "RUNNING")

    def test_missing_endpoint_blocks_running(self, lifecycle, store):
        _seed(store, "p1", endpoint=None)
        ts = "2026-05-03T12:34:56+00:00"
        assert lifecycle.update_runtime_lifecycle("p1", "LOADING", since=ts) is True
        assert store.get_instance("p1").runtime_status_since == ts
        with pytest.raises(ValueError, match="endpoint is empty"):
            lifecycle.update_runtime_lifecycle("p1", "RUNNING")
        assert lifecycle.update_runtime_lifecycle("nope", "LOADING") is False


# read_lifecycle_for_client

class TestReadLifecycleForClient:

    def test_returns_tuples_after_lifecycle_write(self, lifecycle, store):
        _seed(store, "p1", client_id="internal_2")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        pid, status, since = result[0]
        assert status == "LOADING"
        assert since is not None

    def test_filters_by_client_id(self, lifecycle, store):
        _seed(store, "z-internal2", client_id="internal_2")
        _seed(store, "a-internal2", client_id="internal_2",
              endpoint="http://127.0.0.1:8003")
        _seed(store, "p-external1", client_id="external_1",
              endpoint="http://127.0.0.1:8002")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        assert result == [("a-internal2", "OFF", None), ("z-internal2", "OFF", None)]
        assert lifecycle.read_lifecycle_for_client("nope") == []


# mark_alive_runtime_running (BL-143 AP-2B, concept D5b)

class TestMarkAliveRuntimeRunning:
    """The facade states a verified physical fact; the store owns the edges."""

    def _at(self, store, lifecycle, profile_id, status, **seed_kw):
        _seed(store, profile_id, **seed_kw)
        for step in {
            "OFF": (),
            "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"),
            "ERROR": ("LOADING", "ERROR"),
        }[status]:
            lifecycle.update_runtime_lifecycle(profile_id, step)
        assert store.get_instance(profile_id).runtime_status == status
        return profile_id

    def test_delegates_to_the_store_contract(self, lifecycle, store, monkeypatch):
        """Thin by design: the facade must add no logic of its own, or the two
        mirror contracts could drift apart."""
        seen = []
        monkeypatch.setattr(
            store, "reconcile_alive_runtime_to_running",
            lambda pid: seen.append(pid) or True,
        )
        assert lifecycle.mark_alive_runtime_running("p1") is True
        assert seen == ["p1"]

    def test_endpoint_invariant_propagates_and_leaves_the_row(self, lifecycle, store):
        """A Heavy row that cannot serve must not be marked RUNNING, however
        alive its container is — and the refusal must not park it mid-walk."""
        pid = self._at(store, lifecycle, "p-noep", "ERROR", endpoint="")
        with pytest.raises(ValueError, match="endpoint is empty"):
            lifecycle.mark_alive_runtime_running(pid)
        assert store.get_instance(pid).runtime_status == "ERROR"

    def test_mirrors_mark_dead_runtime_off(self, lifecycle, store):
        """Round-trip through both facade contracts."""
        pid = self._at(store, lifecycle, "p1", "OFF")
        lifecycle.mark_alive_runtime_running(pid)
        assert store.get_instance(pid).runtime_status == "RUNNING"
        lifecycle.mark_dead_runtime_off(pid)
        assert store.get_instance(pid).runtime_status == "OFF"


# Public surface allow-list (method-encapsulation test)

class TestPublicSurface:
    """RuntimeLifecycleStore exposes exactly the documented methods.

    The class must not surface UI-value, bounds, or trust write methods.
    Reflection enforces this mechanically.
    """

    EXPECTED_METHODS = {
        "update_runtime_lifecycle",
        "mark_runtime_off",
        "mark_dead_runtime_off",
        "mark_alive_runtime_running",
        "read_lifecycle_for_client",
    }

    def test_public_methods_match_allow_list(self):
        public = {
            name for name, _ in inspect.getmembers(
                RuntimeLifecycleStore, predicate=inspect.isfunction,
            )
            if not name.startswith("_")
        }
        assert public == self.EXPECTED_METHODS, (
            f"RuntimeLifecycleStore public surface drifted. "
            f"Expected {self.EXPECTED_METHODS}, got {public}."
        )
        # UI values and bounds belong to their own writers, trust to MK
        # Governance, instance rows to the tooling facade.
        for forbidden in ("update_runtime_ui_values", "update_runtime_bounds", "set_trust",
                          "set_approval", "set_workspace_root", "add_instance", "delete_instance"):
            assert not hasattr(RuntimeLifecycleStore, forbidden)
