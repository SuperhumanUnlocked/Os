# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Runtime Lifecycle Store (BL-051 AP-2)"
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
# Summary: "RuntimeLifecycleStore: lifecycle write/read surface for S2; AP-2 facade over RegistryStore.update_status."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
RuntimeLifecycleStore — lifecycle surface for S2 (BL-051 AP-2).

Concept v0.8.4 §2.5 declares S2 as Single-Writer for runtime lifecycle
state, with the write surface owned by EC Registry. AP-2 introduces the
class without disrupting the Phase-1 "additive" rule: the actual SQL
write logic stays in RegistryStore.update_status(), and this class
delegates to it. AP-7 cuts S2 over to this class as the produktive
write surface, at which point RegistryStore.update_status() is either
privatised or retired.

The facade pattern preserves the §2.5 single-writer guarantee at the
SQL layer (one implementation, two surfaces) while surfacing the new
shape early enough for tests, import-guards, and DTO composition to
target it.

Surface (allow-list, enforced by tests/test_runtime_lifecycle_store.py):
    update_runtime_lifecycle(runtime_profile_id, status, since=None) -> bool
    mark_runtime_off(runtime_profile_id) -> bool
    read_lifecycle_for_client(client_id) -> list[tuple[str, str, Optional[str]]]

Disallowed: any UI-value, bounds, or trust write method on this class.
Cross-DB import isolation enforced by tests/test_import_guard.py:
    Gepetto.MK.**         must not import RuntimeLifecycleStore.
    Gepetto.EC.file_service.** must not import RuntimeLifecycleStore.

AP-7 7-α (Concept v0.8.4 §AP-7, 2026-05-03): the Exclusive-Slot
side-effect in RegistryStore.update_status() was removed. update_status
now writes only the target instance; this facade therefore preserves
the §2.5 multi-active backend invariant by construction. AP-7 7-δ
will complete the cutover by wiring S2's lifecycle writer through
this class instead of calling RegistryStore.update_status directly.
"""
from __future__ import annotations

from typing import Optional

from Gepetto.EC.registry.store import RegistryStore


class RuntimeLifecycleStore:
    """Facade over RegistryStore for lifecycle reads and writes.

    AP-2: thin delegation, no own SQL.
    AP-7: produktive consumer surface for S2; underlying implementation
          may move into this class once update_status() is retired.
    """

    def __init__(self, registry_store: RegistryStore) -> None:
        self._registry_store = registry_store

    def update_runtime_lifecycle(
        self,
        runtime_profile_id: str,
        status: str,
        since: Optional[str] = None,
    ) -> bool:
        """Write a lifecycle transition for a runtime profile.

        Delegates to RegistryStore.update_status, which enforces:
          - Canonical status set {OFF, LOADING, RUNNING, ERROR}.
          - Valid transitions per VALID_TRANSITIONS.
          - Idempotency on same-status writes (no DB write, since preserved).
          - runtime_status_since written from `since` if provided, else
            from the store's UTC clock.
          - Endpoint invariant for RUNNING (non-empty endpoint required).

        Returns True if the instance existed (and was updated or already
        in the requested state). Raises ValueError on invalid status or
        transition.
        """
        return self._registry_store.update_status(
            runtime_profile_id, status, status_since=since,
        )

    def mark_runtime_off(self, runtime_profile_id: str) -> bool:
        """Convenience helper: transition a profile to OFF.

        Used by S2 bootstrap stale-cleanup (Concept §2.5) at AP-7. AP-2
        introduces the surface so AP-7 has a stable call site to wire up.

        Returns True if the instance existed. No-op if already OFF
        (idempotency in update_status).
        """
        return self.update_runtime_lifecycle(runtime_profile_id, "OFF")

    def read_lifecycle_for_client(
        self, client_id: str
    ) -> list[tuple[str, str, Optional[str]]]:
        """Return per-profile lifecycle tuples for one client.

        Each tuple: (runtime_profile_id, runtime_status, runtime_status_since).
        Ordered by runtime_profile_id. Read-only.

        Used by S2 to compose ClientRuntimeStatusDTO (AP-4) and to drive
        bootstrap stale-cleanup (AP-7).
        """
        return self._registry_store.read_lifecycle_for_client(client_id)
