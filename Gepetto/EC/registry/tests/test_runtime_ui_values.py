# ---
# Header_Standard: "V1.4"
# Title: "Runtime UI Values Tests (BL-051 AP-2)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_runtime_ui_values.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Validate update_runtime_ui_values + update_runtime_bounds: allow-lists, validation, isolation."
# DocID: "f5a6b7c8d9e0123456789012345f0123"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Tests for the new BL-051 AP-2 write surfaces on RegistryStore:

  - update_runtime_ui_values: only UI-value fields, with DType-Allowed
    and Worker-Context-Cap validation.
  - update_runtime_bounds: only bounds fields (Assessment-Center surface).
  - Surfaces are disjoint and neither writes lifecycle columns.
"""
from __future__ import annotations

import json

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "test_ui_values.db"


@pytest.fixture
def store(db_path):
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


def _seed(store, **overrides) -> str:
    """Insert a single test instance with bounds + allowed-list seeded."""
    pid = overrides.pop("runtime_profile_id", "vllm-test")
    # Defaults can be overridden via kwargs (e.g. worker_context_limit=None).
    defaults = dict(
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.85,
        kv_cache_dtype_allowed=json.dumps(["fp8_e5m2", "fp8_e4m3", "auto"]),
        worker_context_limit=16000,
    )
    defaults.update(overrides)
    inst = RuntimeInstance(
        runtime_profile_id=pid,
        model_id="nvidia/Test",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03",
        registered_at="2026-05-03",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        **defaults,
    )
    store.add_instance(inst)
    return pid


# =====================================================================
# update_runtime_ui_values — happy path + allow-list
# =====================================================================

class TestUpdateRuntimeUiValues:

    def test_writes_kv_cache_budget(self, store):
        pid = _seed(store)
        assert store.update_runtime_ui_values(
            pid,
            kv_cache_budget_ui_value=0.7,
            kv_cache_budget_ui_min=0.4,
        ) is True
        got = store.get_instance(pid)
        assert got.kv_cache_budget_ui_value == 0.7
        assert got.kv_cache_budget_ui_min == 0.4

    def test_writes_max_context(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(
            pid, max_context_ui_value=16384, max_context_ui_min=4096,
        )
        got = store.get_instance(pid)
        assert got.max_context_ui_value == 16384
        assert got.max_context_ui_min == 4096

    def test_writes_worker_context(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(pid, worker_context_ui_value=8000)
        assert store.get_instance(pid).worker_context_ui_value == 8000

    def test_writes_dtype_within_allowed(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(pid, kv_cache_dtype_ui_value="fp8_e5m2")
        assert store.get_instance(pid).kv_cache_dtype_ui_value == "fp8_e5m2"

    def test_returns_false_for_missing_instance(self, store):
        assert store.update_runtime_ui_values(
            "does-not-exist", kv_cache_budget_ui_value=0.5,
        ) is False

    def test_no_op_with_empty_kwargs(self, store):
        pid = _seed(store)
        # No fields passed: no write, but instance exists.
        assert store.update_runtime_ui_values(pid) is True


class TestUpdateRuntimeUiValuesAllowList:
    """The method rejects bounds, lifecycle, and unknown fields."""

    def test_rejects_bounds_field_max_technical(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(pid, context_max_technical=99999)

    def test_rejects_bounds_field_ui_max(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(pid, context_ui_max=99999)

    def test_rejects_bounds_field_dtype_allowed(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(
                pid, kv_cache_dtype_allowed='["foo"]',
            )

    def test_rejects_lifecycle_field_runtime_status(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(pid, runtime_status="LOADING")

    def test_rejects_lifecycle_field_runtime_status_since(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(
                pid, runtime_status_since="2026-05-03T00:00:00+00:00",
            )

    def test_rejects_unknown_field(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_ui_values(pid, bogus_field=1)


class TestDtypeAllowedValidation:

    def test_dtype_in_allowed_list_ok(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(pid, kv_cache_dtype_ui_value="auto")
        assert store.get_instance(pid).kv_cache_dtype_ui_value == "auto"

    def test_dtype_not_in_allowed_list_rejected(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="not in"):
            store.update_runtime_ui_values(
                pid, kv_cache_dtype_ui_value="not_an_allowed_dtype",
            )

    def test_dtype_none_allowed(self, store):
        """Setting kv_cache_dtype_ui_value to None bypasses the check."""
        pid = _seed(store)
        # Build a row with a value first
        store.update_runtime_ui_values(pid, kv_cache_dtype_ui_value="auto")
        # Then unset; None is allowed (means "no UI choice yet").
        store.update_runtime_ui_values(pid, kv_cache_dtype_ui_value=None)
        assert store.get_instance(pid).kv_cache_dtype_ui_value is None


class TestWorkerContextCapValidation:

    def test_value_at_cap_ok(self, store):
        pid = _seed(store)  # worker_context_limit=16000
        store.update_runtime_ui_values(pid, worker_context_ui_value=16000)
        assert store.get_instance(pid).worker_context_ui_value == 16000

    def test_value_below_cap_ok(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(pid, worker_context_ui_value=8000)
        assert store.get_instance(pid).worker_context_ui_value == 8000

    def test_value_above_cap_rejected(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="exceeds worker_context_limit"):
            store.update_runtime_ui_values(pid, worker_context_ui_value=99999)

    def test_no_cap_no_check(self, store):
        """If worker_context_limit is NULL, no check applies."""
        pid = _seed(store, worker_context_limit=None,
                    runtime_profile_id="vllm-nocap")
        # No cap → any value accepted.
        store.update_runtime_ui_values(pid, worker_context_ui_value=99999)
        assert store.get_instance(pid).worker_context_ui_value == 99999

    def test_value_none_allowed(self, store):
        pid = _seed(store)
        store.update_runtime_ui_values(pid, worker_context_ui_value=None)
        assert store.get_instance(pid).worker_context_ui_value is None


# =====================================================================
# update_runtime_bounds — surface isolation
# =====================================================================

class TestUpdateRuntimeBounds:

    def test_writes_context_bounds(self, store):
        pid = _seed(store)
        assert store.update_runtime_bounds(
            pid, context_max_technical=65536, context_ui_max=32768,
        ) is True
        got = store.get_instance(pid)
        assert got.context_max_technical == 65536
        assert got.context_ui_max == 32768

    def test_writes_kv_cache_bounds(self, store):
        pid = _seed(store)
        store.update_runtime_bounds(
            pid,
            kv_cache_budget_max_technical=0.99,
            kv_cache_budget_ui_max=0.9,
        )
        got = store.get_instance(pid)
        assert got.kv_cache_budget_max_technical == 0.99
        assert got.kv_cache_budget_ui_max == 0.9

    def test_writes_dtype_allowed(self, store):
        pid = _seed(store)
        new_allowed = json.dumps(["auto", "bf16"])
        store.update_runtime_bounds(pid, kv_cache_dtype_allowed=new_allowed)
        assert store.get_instance(pid).kv_cache_dtype_allowed == new_allowed

    def test_returns_false_for_missing_instance(self, store):
        assert store.update_runtime_bounds(
            "does-not-exist", context_max_technical=1,
        ) is False

    def test_rejects_ui_value_field(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_bounds(pid, kv_cache_budget_ui_value=0.5)

    def test_rejects_lifecycle_field(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_bounds(pid, runtime_status="LOADING")

    def test_rejects_unknown_field(self, store):
        pid = _seed(store)
        with pytest.raises(ValueError, match="forbidden fields"):
            store.update_runtime_bounds(pid, bogus=1)


# =====================================================================
# Surface isolation: UI-values vs Bounds vs Lifecycle
# =====================================================================

class TestSurfaceIsolation:

    def test_ui_values_does_not_touch_bounds(self, store):
        pid = _seed(store)
        # Capture bounds BEFORE
        before = store.get_instance(pid)
        store.update_runtime_ui_values(pid, kv_cache_budget_ui_value=0.7)
        after = store.get_instance(pid)
        # Bounds untouched
        assert before.context_max_technical == after.context_max_technical
        assert before.context_ui_max == after.context_ui_max
        assert before.kv_cache_budget_max_technical == after.kv_cache_budget_max_technical
        assert before.kv_cache_budget_ui_max == after.kv_cache_budget_ui_max
        assert before.kv_cache_dtype_allowed == after.kv_cache_dtype_allowed

    def test_ui_values_does_not_touch_lifecycle(self, store):
        pid = _seed(store)
        before = store.get_instance(pid)
        store.update_runtime_ui_values(pid, kv_cache_budget_ui_value=0.7)
        after = store.get_instance(pid)
        assert before.runtime_status == after.runtime_status
        assert before.runtime_status_since == after.runtime_status_since

    def test_bounds_does_not_touch_ui_values(self, store):
        pid = _seed(store)
        # Seed a UI-value first
        store.update_runtime_ui_values(
            pid, kv_cache_budget_ui_value=0.7, max_context_ui_value=16384,
        )
        before = store.get_instance(pid)
        # Now tighten the bounds
        store.update_runtime_bounds(pid, context_ui_max=8192)
        after = store.get_instance(pid)
        # UI-values not touched (even though they may now exceed the new max
        # — bounds-vs-UI cap enforcement is a separate concern, not this writer's).
        assert before.kv_cache_budget_ui_value == after.kv_cache_budget_ui_value
        assert before.max_context_ui_value == after.max_context_ui_value
        assert before.runtime_status == after.runtime_status

    def test_bounds_does_not_touch_lifecycle(self, store):
        pid = _seed(store)
        before = store.get_instance(pid)
        store.update_runtime_bounds(pid, context_max_technical=99999)
        after = store.get_instance(pid)
        assert before.runtime_status == after.runtime_status
        assert before.runtime_status_since == after.runtime_status_since
