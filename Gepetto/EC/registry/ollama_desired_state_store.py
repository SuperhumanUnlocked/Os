# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Ollama Desired-State Store"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/ollama_desired_state_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "OllamaDesiredStateStore: S2 sole-writer accessor for the operator's desired Ollama lifecycle intent in registry.db."
# DocID: "f6a7b8c9d0e1234567890123456ef052"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
OllamaDesiredStateStore — accessor over the ``runtime_desired_state`` table
(BL-102 AP-1). Records whether the operator wants the Ollama daemon running or
stopped, so a later probe-gate (AP-2) can suppress benign health noise when the
operator deliberately stopped it.

Ownership: EC Registry owns the table; S2 (router) is the sole writer, via this
facade. Mirrors the RuntimeLifecycleStore pattern (thin facade over the shared
RegistryStore connection), but targets its own table — Ollama is not modelled in
runtime_instances (see migration 008), so this is a separate concern with its
own accessor rather than a method on RegistryStore.

Fail-loud default invariant: an absent row OR any read error resolves to
'running'. Desired-state is transient operator intent, deliberately excluded
from the curated baseline (classification_manifest.yaml: transient-runtime), so
a reconstructed or fresh DB legitimately has no row and must default to running
— the safe state that keeps Ollama observable.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from Gepetto.EC.registry.store import RegistryStore

DesiredState = Literal["running", "stopped"]

# Single logical Ollama runtime; Gepetto runs one daemon lane.
OLLAMA_RUNTIME_ID = "ollama"

_VALID: frozenset[str] = frozenset({"running", "stopped"})
_DEFAULT_DESIRED: DesiredState = "running"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class OllamaDesiredStateStore:
    """Read/write the operator's desired Ollama lifecycle intent.

    Shares the RegistryStore SQLite connection (single connection per S2
    process). Method names deliberately avoid the RegistryStore raw-mutator
    names so the write-surface guard does not conflate this table's writes with
    runtime_instances writes.
    """

    def __init__(self, registry_store: RegistryStore) -> None:
        self._conn = registry_store.connection

    def read_desired_state(self, runtime_id: str = OLLAMA_RUNTIME_ID) -> DesiredState:
        """Return 'running' | 'stopped'.

        Absent row OR any read error resolves to the fail-loud default
        'running' (see module docstring). An unexpected stored value (not in
        the closed set) also resolves to 'running' rather than propagating a
        corrupt state to the gate.
        """
        try:
            cur = self._conn.execute(
                "SELECT desired FROM runtime_desired_state WHERE runtime_id = ?",
                (runtime_id,),
            )
            row = cur.fetchone()
        except Exception:
            return _DEFAULT_DESIRED

        if row is None:
            return _DEFAULT_DESIRED

        value = row["desired"]
        return value if value in _VALID else _DEFAULT_DESIRED

    def write_desired_state(
        self, runtime_id: str, desired: DesiredState
    ) -> None:
        """Upsert ``desired`` for ``runtime_id`` with a fresh ``updated_at``.

        Raises ValueError on an out-of-set value (caller bug). Propagates any
        sqlite error to the caller, which owns the masking-proof handling
        (start: abort before Agent2; stop: 200 + warning after a real stop).
        """
        if desired not in _VALID:
            raise ValueError(
                f"invalid desired state {desired!r}; must be one of {sorted(_VALID)}"
            )
        self._conn.execute(
            "INSERT INTO runtime_desired_state (runtime_id, desired, updated_at) "
            "VALUES (?, ?, ?) "
            "ON CONFLICT(runtime_id) DO UPDATE SET "
            "  desired = excluded.desired, "
            "  updated_at = excluded.updated_at",
            (runtime_id, desired, _now_iso()),
        )
        self._conn.commit()
