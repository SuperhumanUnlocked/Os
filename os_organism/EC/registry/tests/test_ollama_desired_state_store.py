"""Unit tests for the Ollama desired-state accessor.

The table is transient-runtime (never seeded), so the accessor's fail-loud
default — absent row / read error => 'running' — is the load-bearing contract:
a fresh or reconstructed DB legitimately has no row and must default to the
safe, observable state.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from os_organism.EC.registry.ollama_desired_state_store import (
    OLLAMA_RUNTIME_ID,
    OllamaDesiredStateStore,
)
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
    db = tmp_path / "registry.db"
    apply_registry_migrations(db)
    reg = RegistryStore(db)
    try:
        yield OllamaDesiredStateStore(reg)
    finally:
        reg.close()


def test_absent_row_defaults_to_running(store):
    """A freshly migrated DB has the table but no row => 'running'.

    The table is never seeded, so reconstruction leaves it empty and this
    default is what a recovered registry reads.
    """
    assert store.read_desired_state() == "running"


def test_write_then_read_stopped(store):
    store.write_desired_state(OLLAMA_RUNTIME_ID, "stopped")
    assert store.read_desired_state() == "stopped"


def test_write_upserts_not_duplicates(store):
    store.write_desired_state(OLLAMA_RUNTIME_ID, "stopped")
    store.write_desired_state(OLLAMA_RUNTIME_ID, "running")
    assert store.read_desired_state() == "running"


def test_write_rejects_invalid_value(store):
    with pytest.raises(ValueError):
        store.write_desired_state(OLLAMA_RUNTIME_ID, "paused")  # type: ignore[arg-type]


def test_read_error_defaults_to_running(store):
    """Any read error resolves to 'running' rather than propagating."""
    store.write_desired_state(OLLAMA_RUNTIME_ID, "stopped")
    # Force a read error: close the underlying connection so execute() raises.
    store._conn.close()
    assert store.read_desired_state() == "running"
