"""Registry bounds writer contracts."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from os_organism.EC.registry.models import RuntimeInstance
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
def store(tmp_path):
    path = tmp_path / "test_runtime_bounds.db"
    apply_registry_migrations(path)
    result = RegistryStore(path)
    yield result
    result.close()


def _seed(store: RegistryStore) -> str:
    profile_id = "vllm-test"
    store.add_instance(RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id="nvidia/Test",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03",
        registered_at="2026-05-03",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        context_max_technical=32768,
        context_ui_max=32768,
        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.85,
        kv_cache_dtype_allowed=json.dumps(["fp8_e5m2", "auto"]),
        worker_context_ui_value=8000,
        runtime_status="OFF",
    ))
    return profile_id


def test_bounds_writer_updates_only_admitted_bounds(store):
    profile_id = _seed(store)
    assert store.update_runtime_bounds(
        profile_id,
        context_max_technical=65536,
        context_ui_max=49152,
        kv_cache_budget_max_technical=0.99,
        kv_cache_budget_ui_max=0.9,
        kv_cache_dtype_allowed='["auto"]',
    ) is True
    got = store.get_instance(profile_id)
    assert got.context_max_technical == 65536
    assert got.context_ui_max == 49152
    assert got.kv_cache_budget_max_technical == 0.99
    assert got.kv_cache_budget_ui_max == 0.9
    assert got.kv_cache_dtype_allowed == '["auto"]'


def test_bounds_writer_does_not_touch_the_ui_value_column_or_lifecycle(store):
    """The bounds writer moves bounds and nothing adjacent.

    Two of the four columns this used to compare were dropped by migration
    012; the surviving `_ui_value` column and the lifecycle column still
    state the property, which is that a bounds write is not a general write.
    """
    profile_id = _seed(store)
    before = store.get_instance(profile_id)
    store.update_runtime_bounds(profile_id, context_ui_max=24576)
    after = store.get_instance(profile_id)
    assert after.worker_context_ui_value == before.worker_context_ui_value
    assert after.runtime_status == before.runtime_status


# The first three are no longer columns (migration 012). They stay in this
# table deliberately: the writer refuses a field because it is not a bound,
# not because it is not a column, and `bogus` below proves that is the rule
# being exercised. A name that once had a write path is the one most likely
# to be handed back to this writer by mistake.
@pytest.mark.parametrize("field,value", [
    ("kv_cache_budget_ui_value", 0.5),
    ("max_context_ui_value", 8192),
    ("kv_cache_dtype_ui_value", "auto"),
    ("worker_context_ui_value", 4096),
    ("runtime_status", "LOADING"),
    ("bogus", 1),
])
def test_bounds_writer_rejects_non_bound_fields(store, field, value):
    profile_id = _seed(store)
    with pytest.raises(ValueError, match="forbidden fields"):
        store.update_runtime_bounds(profile_id, **{field: value})


def test_bounds_writer_returns_false_for_missing_instance(store):
    assert store.update_runtime_bounds(
        "does-not-exist", context_max_technical=1,
    ) is False
