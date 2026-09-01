# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Runtime Lifecycle Store"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/runtime_lifecycle_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "RuntimeLifecycleStore: facade over RegistryStore.update_status for S2 lifecycle writes."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
RuntimeLifecycleStore — facade over RegistryStore.update_status for
S2 lifecycle writes.

Lifecycle writes are restricted to this facade: Gepetto.MK.** and
Gepetto.EC.file_service.** must not import it (enforced by
tests/test_import_guard.py).

Delegates to RegistryStore.update_status, which enforces the canonical status
set {OFF, LOADING, RUNNING, ERROR}, valid transitions, idempotency on
same-status writes, and the endpoint invariant for RUNNING.
"""
from __future__ import annotations

from typing import Optional

from Gepetto.EC.registry.store import RegistryStore


class RuntimeLifecycleStore:

    def __init__(self, registry_store: RegistryStore) -> None:
        self._registry_store = registry_store

    def update_runtime_lifecycle(
        self,
        runtime_profile_id: str,
        status: str,
        since: Optional[str] = None,
    ) -> bool:
        """Write a lifecycle transition for a runtime profile (delegates to
        update_status). runtime_status_since comes from `since` if provided,
        else the store's UTC clock. Returns True if the instance existed (updated
        or already in the requested state); raises ValueError on invalid status
        or transition."""
        return self._registry_store.update_status(
            runtime_profile_id, status, status_since=since,
        )

    def mark_runtime_off(self, runtime_profile_id: str) -> bool:
        """Convenience helper: transition a profile to OFF.

        Returns True if the instance existed. No-op if already OFF
        (idempotency in update_status).
        """
        return self.update_runtime_lifecycle(runtime_profile_id, "OFF")

    def mark_dead_runtime_off(self, runtime_profile_id: str) -> bool:
        """Converge a runtime whose container is confirmed absent to OFF.

        The caller states the physical fact ("this container is gone"); which
        existing edges that requires is the lifecycle layer's business, so a
        stale LOADING is not the caller's problem to encode. Atomic: the row
        ends at OFF or stays exactly as it was.

        Returns True if the instance existed. Raises ValueError if the current
        status has no defined dead-runtime path.
        """
        return self._registry_store.reconcile_dead_runtime_to_off(
            runtime_profile_id
        )

    def read_lifecycle_for_client(
        self, client_id: str
    ) -> list[tuple[str, str, Optional[str]]]:
        """Return per-profile lifecycle tuples for one client.

        Each tuple: (runtime_profile_id, runtime_status, runtime_status_since).
        Ordered by runtime_profile_id. Read-only.
        """
        return self._registry_store.read_lifecycle_for_client(client_id)
