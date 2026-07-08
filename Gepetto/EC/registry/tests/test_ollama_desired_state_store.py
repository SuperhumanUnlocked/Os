# ---
# Header_Standard: "V1.4"
# Title: "Ollama Desired-State Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry.Tests"
# FilePath: "Gepetto/EC/registry/tests/test_ollama_desired_state_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Tests for OllamaDesiredStateStore: fail-loud default, read/write upsert, recovery-sanity (BL-102 AP-1)."
# DocID: "a7b8c9d0e1f2345678901234567ab063"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["Gepetto.EC.Registry", "Gepetto.Persistence"]
# ---
"""Unit tests for the Ollama desired-state accessor (BL-102 AP-1).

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
    """No row yet (freshly migrated DB) => 'running'."""
    assert store.read_desired_state() == "running"


def test_recovery_sanity_fresh_migrate_up_defaults_running(tmp_path):
    """A fresh `migrate up` DB has the table but no row => 'running'.

    Pins the baseline-exclusion decision at the accessor level: because the
    table is never seeded, reconstruction leaves it empty and the default must
    hold. (The probe-gate-level pin lands in AP-2.)
    """
    db = tmp_path / "fresh.db"
    apply_registry_migrations(db)
    reg = RegistryStore(db)
    try:
        acc = OllamaDesiredStateStore(reg)
        assert acc.read_desired_state() == "running"
    finally:
        reg.close()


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
