# ---
# Header_Standard: "V1.4"
# Title: "Wire Result Contract - Neutral Requester DTOs"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.WireResult"
# FilePath: "Gepetto/M2/flow/wire_result.py"
# Layer: "Orchestration"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Neutral requester-facing wire DTOs for later adapter renderers:
#   WireResult plus Issue and Signal companions, with compact and
#   operator-detail serialization profiles.
# DocID: "bl069-wire-result-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Neutral requester-facing wire result DTOs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal


WireOutcome = Literal[
    "success",
    "denied",
    "error",
    "session_required",
    "pending_confirmation",
    "approved",
    "rejected",
    "expired",
]

ISSUE_REQUIRED_OUTCOMES = frozenset({"error"})


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    category: str
    message: str

    def to_wire(self) -> dict[str, str]:
        return {
            "code": self.code,
            "class": self.category,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class Signal:
    code: str
    message: str
    continuation: str | None = None

    def to_wire(self) -> dict[str, str]:
        out = {
            "code": self.code,
            "message": self.message,
        }
        if self.continuation is not None:
            out["continuation"] = self.continuation
        return out


@dataclass(frozen=True, slots=True)
class WireResult:
    outcome: WireOutcome
    data: dict[str, Any] | None = None
    issue: Issue | None = None
    signals: tuple[Signal, ...] = ()
    diagnostics: dict[str, Any] | None = None
    meta: dict[str, Any] | None = None
    # Raw legacy/compat failure_class (BL-083 AP-4 Block B). Carried separately
    # so issue.class can hold the coarse taxonomy value while the flattened
    # adapter body (surface_projection) keeps emitting the unchanged raw
    # failure_class. Not part of the structured to_wire() -- consumer-gated.
    failure_class: str | None = None

    def __post_init__(self) -> None:
        if self.outcome in ISSUE_REQUIRED_OUTCOMES:
            if self.issue is None:
                raise ValueError("issue is required for error outcomes")
        elif self.outcome in ("denied", "rejected"):
            # denied may be groundless at the source (see BL-083); rejected (Hub
            # operator refusal, BL-083 AP-4) carries a reason-derived issue.
            # Issue is allowed but not forced for either.
            pass
        elif self.issue is not None:
            raise ValueError(
                "issue is only allowed for error, denied, and rejected outcomes"
            )

        if self.issue is not None and not isinstance(self.issue, Issue):
            raise ValueError("issue must be an Issue instance")

        if not all(isinstance(signal, Signal) for signal in self.signals):
            raise ValueError("signals must contain only Signal instances")

    def to_wire(self, profile: str = "model_compact") -> dict[str, Any]:
        out: dict[str, Any] = {"outcome": self.outcome}
        if self.data is not None:
            out["data"] = self.data
        if self.issue is not None:
            out["issue"] = self.issue.to_wire()
        if self.signals:
            out["signals"] = [signal.to_wire() for signal in self.signals]
        if profile in {"operator_detail", "debug"}:
            if self.diagnostics is not None:
                out["diagnostics"] = self.diagnostics
            if self.meta is not None:
                out["meta"] = self.meta
        return out
