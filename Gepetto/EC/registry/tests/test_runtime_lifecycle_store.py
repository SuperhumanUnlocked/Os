# ---
# Header_Standard: "V1.4"
# Title: "RuntimeLifecycleStore Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_runtime_lifecycle_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validate RuntimeLifecycleStore facade: delegation, surface allow-list, idempotency, read helper."
# DocID: "06b7c8d9e0f12345678901234560abcd"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest"]
# ---
"""
Facade over RegistryStore.update_status: tests pin delegation, same-status
idempotency (preserves runtime_status_since), the 3-method public surface,
and read_lifecycle_for_client shape.
"""
from __future__ import annotations

import inspect

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations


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

    def test_off_to_loading(self, lifecycle, store):
        _seed(store, "p1")
        assert lifecycle.update_runtime_lifecycle("p1", "LOADING") is True
        got = store.get_instance("p1")
        assert got.runtime_status == "LOADING"
        assert got.runtime_status_since is not None

    def test_loading_to_running(self, lifecycle, store):
        _seed(store, "p1")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        lifecycle.update_runtime_lifecycle("p1", "RUNNING")
        assert store.get_instance("p1").runtime_status == "RUNNING"

    def test_explicit_since_propagated(self, lifecycle, store):
        _seed(store, "p1")
        ts = "2026-05-03T12:34:56+00:00"
        lifecycle.update_runtime_lifecycle("p1", "LOADING", since=ts)
        assert store.get_instance("p1").runtime_status_since == ts

    def test_invalid_transition_propagates_error(self, lifecycle, store):
        _seed(store, "p1")
        with pytest.raises(ValueError, match="Invalid transition"):
            lifecycle.update_runtime_lifecycle("p1", "RUNNING")

    def test_invalid_status_propagates_error(self, lifecycle, store):
        _seed(store, "p1")
        with pytest.raises(ValueError, match="Invalid status"):
            lifecycle.update_runtime_lifecycle("p1", "running")

    def test_missing_endpoint_blocks_running(self, lifecycle, store):
        _seed(store, "p1", endpoint=None)
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        with pytest.raises(ValueError, match="endpoint is empty"):
            lifecycle.update_runtime_lifecycle("p1", "RUNNING")

    def test_returns_false_for_missing_instance(self, lifecycle):
        assert lifecycle.update_runtime_lifecycle("nope", "LOADING") is False


class TestIdempotency:

    def test_same_status_preserves_since(self, lifecycle, store):
        _seed(store, "p1")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        first_since = store.get_instance("p1").runtime_status_since
        # Same-status: no DB write, since preserved.
        assert lifecycle.update_runtime_lifecycle("p1", "LOADING") is True
        assert store.get_instance("p1").runtime_status_since == first_since

    def test_off_to_off_on_fresh_row_noop(self, lifecycle, store):
        _seed(store, "p1")
        # Default status is OFF; setting to OFF again is a no-op.
        assert lifecycle.update_runtime_lifecycle("p1", "OFF") is True
        # since stays NULL because no transition occurred.
        assert store.get_instance("p1").runtime_status_since is None


# mark_runtime_off

class TestMarkRuntimeOff:

    def test_off_after_running(self, lifecycle, store):
        _seed(store, "p1")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        lifecycle.update_runtime_lifecycle("p1", "RUNNING")
        assert lifecycle.mark_runtime_off("p1") is True
        assert store.get_instance("p1").runtime_status == "OFF"

    def test_off_after_error(self, lifecycle, store):
        _seed(store, "p1")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        lifecycle.update_runtime_lifecycle("p1", "ERROR")
        assert lifecycle.mark_runtime_off("p1") is True
        assert store.get_instance("p1").runtime_status == "OFF"

    def test_already_off_noop(self, lifecycle, store):
        _seed(store, "p1")
        # Default OFF; mark_runtime_off is no-op (idempotent).
        assert lifecycle.mark_runtime_off("p1") is True
        assert store.get_instance("p1").runtime_status == "OFF"

    def test_returns_false_for_missing_instance(self, lifecycle):
        assert lifecycle.mark_runtime_off("nope") is False


# read_lifecycle_for_client

class TestReadLifecycleForClient:

    def test_empty_for_unknown_client(self, lifecycle):
        assert lifecycle.read_lifecycle_for_client("nope") == []

    def test_returns_tuples_for_one_profile(self, lifecycle, store):
        _seed(store, "p1", client_id="internal_2")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        assert len(result) == 1
        pid, status, since = result[0]
        assert pid == "p1"
        assert status == "OFF"
        assert since is None

    def test_returns_tuples_after_lifecycle_write(self, lifecycle, store):
        _seed(store, "p1", client_id="internal_2")
        lifecycle.update_runtime_lifecycle("p1", "LOADING")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        pid, status, since = result[0]
        assert status == "LOADING"
        assert since is not None

    def test_filters_by_client_id(self, lifecycle, store):
        _seed(store, "p-internal2", client_id="internal_2")
        _seed(store, "p-external1", client_id="external_1",
              endpoint="http://127.0.0.1:8002")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        assert {r[0] for r in result} == {"p-internal2"}

    def test_ordered_by_profile_id(self, lifecycle, store):
        _seed(store, "z-profile", client_id="internal_2")
        _seed(store, "a-profile", client_id="internal_2",
              endpoint="http://127.0.0.1:8002")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        assert [r[0] for r in result] == ["a-profile", "z-profile"]

    def test_multiple_profiles_one_client(self, lifecycle, store):
        for i, pid in enumerate(["a", "b", "c"]):
            _seed(store, pid, client_id="internal_2",
                  endpoint=f"http://127.0.0.1:{8001 + i}")
        result = lifecycle.read_lifecycle_for_client("internal_2")
        assert len(result) == 3
        assert all(r[1] == "OFF" for r in result)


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

    @pytest.mark.parametrize("status", ["OFF", "LOADING", "ERROR"])
    def test_converges_to_running(self, lifecycle, store, status):
        pid = self._at(store, lifecycle, "p1", status)
        assert lifecycle.mark_alive_runtime_running(pid) is True
        assert store.get_instance(pid).runtime_status == "RUNNING"

    def test_already_running_is_a_noop_preserving_since(self, lifecycle, store):
        pid = self._at(store, lifecycle, "p1", "RUNNING")
        before = store.get_instance(pid).runtime_status_since
        assert lifecycle.mark_alive_runtime_running(pid) is True
        after = store.get_instance(pid)
        assert after.runtime_status == "RUNNING"
        assert after.runtime_status_since == before

    def test_returns_false_for_missing_instance(self, lifecycle):
        assert lifecycle.mark_alive_runtime_running("nope") is False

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

    def test_no_ui_value_method(self):
        assert not hasattr(RuntimeLifecycleStore, "update_runtime_ui_values")

    def test_no_bounds_method(self):
        assert not hasattr(RuntimeLifecycleStore, "update_runtime_bounds")

    def test_no_trust_method(self):
        # Trust lives in MK Governance; lifecycle store must not surface it.
        for forbidden in ("set_trust", "set_approval", "set_workspace_root"):
            assert not hasattr(RuntimeLifecycleStore, forbidden)

    def test_no_add_or_delete_instance(self):
        assert not hasattr(RuntimeLifecycleStore, "add_instance")
        assert not hasattr(RuntimeLifecycleStore, "delete_instance")
