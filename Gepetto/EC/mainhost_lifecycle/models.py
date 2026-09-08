# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Models"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Models"
# FilePath: "Gepetto/EC/mainhost_lifecycle/models.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-143-compatible physical presence plus a separate MainHost ownership
#   axis, derived lifecycle state, and the STATUS-visible projection. CONFLICT
#   is never a presence value. Incarnation identity is present iff ALIVE.
# DocID: "ec-mainhost-lifecycle-models-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Typed MainHost lifecycle observation and state.

Presence values and the identity invariant are the BL-143 physical contract
(`ALIVE | ABSENT | INDETERMINATE`; identity present iff ALIVE). Ownership is a
separate axis used only for control decisions. `CONFLICT` is derived lifecycle
state, never a presence value.

`STARTING` / `STOPPING` / `FAILED` exist only inside a currently executing
bounded operation. Standalone STATUS may expose only
`READY | STOPPED | BLOCKED | CONFLICT | UNKNOWN`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class PresenceState(StrEnum):
    """Whether a live incarnation of the service physically exists.

    ALIVE          — a live incarnation exists AND was identified.
    ABSENT         — proven to have no live incarnation.
    INDETERMINATE  — could not be established. The ONLY legal answer for any
                     failure to observe. Absence is never inferred from failure.
    """

    ALIVE = "ALIVE"
    ABSENT = "ABSENT"
    INDETERMINATE = "INDETERMINATE"


class OwnershipState(StrEnum):
    """Whether the observed incarnation is the expected MainHost owner.

    Independent of presence. FOREIGN on an ALIVE incarnation derives CONFLICT
    at the lifecycle layer; it is never folded into presence.
    """

    EXPECTED = "EXPECTED"
    FOREIGN = "FOREIGN"
    UNVERIFIED = "UNVERIFIED"


class LifecycleState(StrEnum):
    """Full lifecycle vocabulary, including operation-local transients."""

    READY = "READY"
    STOPPED = "STOPPED"
    BLOCKED = "BLOCKED"
    STARTING = "STARTING"
    STOPPING = "STOPPING"
    CONFLICT = "CONFLICT"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class StatusState(StrEnum):
    """Standalone STATUS projection. STARTING/STOPPING/FAILED are excluded."""

    READY = "READY"
    STOPPED = "STOPPED"
    BLOCKED = "BLOCKED"
    CONFLICT = "CONFLICT"
    UNKNOWN = "UNKNOWN"


class LifecycleVerb(StrEnum):
    """The four MainHost lifecycle operations. STATUS does not acquire the guard."""

    START = "START"
    STATUS = "STATUS"
    STOP = "STOP"
    RESTART = "RESTART"


STATUS_STATES: frozenset[str] = frozenset(item.value for item in StatusState)
OPERATION_LOCAL_STATES: frozenset[str] = frozenset(
    {
        LifecycleState.STARTING.value,
        LifecycleState.STOPPING.value,
        LifecycleState.FAILED.value,
    }
)


@dataclass(frozen=True, slots=True)
class ObservationEvidence:
    """Why the observer concluded what it concluded.

    `diagnostic` is always populated for INDETERMINATE so uncertainty is never
    silent.
    """

    facts: dict[str, str] = field(default_factory=dict)
    diagnostic: str | None = None


def _with_reason(existing: str | None, reason: str) -> str:
    return f"{existing}; {reason}" if existing else reason


@dataclass(frozen=True, slots=True)
class MainHostProcessObservation:
    """One typed observation of one managed MainHost service.

    Invariant: an incarnation identity is present iff presence is ALIVE.
    An ALIVE claim without identity is demoted to INDETERMINATE, never ABSENT.
    """

    service_id: str
    presence: PresenceState
    ownership: OwnershipState
    observed_at: str
    instance_id: str | None = None
    evidence: ObservationEvidence = field(default_factory=ObservationEvidence)

    def __post_init__(self) -> None:
        if not self.service_id or not isinstance(self.service_id, str):
            raise ValueError("observation.service_id must be a non-empty string")
        if self.presence is PresenceState.ALIVE and not (self.instance_id or "").strip():
            object.__setattr__(self, "presence", PresenceState.INDETERMINATE)
            object.__setattr__(self, "instance_id", None)
            reason = "ALIVE without incarnation identity is not a legal observation"
            object.__setattr__(
                self,
                "evidence",
                ObservationEvidence(
                    facts=dict(self.evidence.facts),
                    diagnostic=_with_reason(self.evidence.diagnostic, reason),
                ),
            )
        elif self.presence is not PresenceState.ALIVE and self.instance_id is not None:
            object.__setattr__(self, "instance_id", None)
        if (
            self.presence is PresenceState.INDETERMINATE
            and not (self.evidence.diagnostic or "").strip()
        ):
            object.__setattr__(
                self,
                "evidence",
                ObservationEvidence(
                    facts=dict(self.evidence.facts),
                    diagnostic="observation is INDETERMINATE without a diagnostic",
                ),
            )


def new_observation(
    service_id: str,
    presence: PresenceState,
    *,
    ownership: OwnershipState = OwnershipState.UNVERIFIED,
    instance_id: str | None = None,
    observed_at: str = "2026-09-06T00:00:00+00:00",
    diagnostic: str | None = None,
    facts: dict[str, str] | None = None,
) -> MainHostProcessObservation:
    """Build one observation. Demotion of illegal ALIVE is structural."""
    if presence is PresenceState.INDETERMINATE and not diagnostic:
        diagnostic = "observation could not be established"
    return MainHostProcessObservation(
        service_id=service_id,
        presence=presence,
        ownership=ownership,
        observed_at=observed_at,
        instance_id=instance_id,
        evidence=ObservationEvidence(facts=facts or {}, diagnostic=diagnostic),
    )
