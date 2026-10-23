"""Unit tests for the Ollama desired-state accessor.

The table is transient-runtime (never seeded), so the accessor's fail-loud
default — absent row / read error => 'running' — is the load-bearing contract:
a fresh or reconstructed DB legitimately has no row and must default to the
safe, observable state.
"""
from __future__ import annotations

import pytest

from Gepetto.EC.registry.ollama_desired_state_store import (
    OLLAMA_RUNTIME_ID,
    OllamaDesiredStateStore,
)
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations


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
