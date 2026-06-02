# ---
# Header_Standard: "V1.4"
# Title: "OperationResult Contract — Hub Outcome Vocabulary"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.OperationResult"
# FilePath: "Gepetto/M2/flow/operation_result.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Domain result contract for BL-05Y Outcome Consolidation. Produced by
#   ConfirmationHub and translated by protocol adapters (HTTP, MCP).
#   This module contains domain vocabulary, not HTTP/MCP DTOs.
# DocID: "b1c2d3e4f5a6789012345678901234ab"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Domain result contract for BL-05Y Outcome Consolidation.

Produced by ConfirmationHub and translated by protocol adapters.
This module contains domain vocabulary, not HTTP/MCP DTOs.

See: workspace/BL-05Y_Outcome_Consolidation.md v1.5 §3 TQ-1, §5.1, §6.9
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any, Literal, Mapping


# ---------------------------------------------------------------------------
# Vocabulary literals
# ---------------------------------------------------------------------------

OperationName = Literal[
    "create",
    "approve",
    "reject",
    "execute",
    "get",
    "poll",
]
"""Which Hub operation produced this result.

`get` covers single-request reads; `poll` covers list reads consumed by
MCP polling loops. `cleanup_expired_requests` returns int (count), not
OperationResult — out of scope for this contract.
"""


OperationOutcome = Literal[
    # Productive progress
    "created",
    "approved",
    "executed",
    "pending",
    # Terminal domain outcomes
    "rejected",
    "expired",
    "failed",
    # Lookup / state-violation outcomes
    "not_found",
    "not_pending",
    "not_approved",
]
"""What happened from the operation's perspective.

- `not_pending`:  Race-lost on approve/reject — request resolved by another
                  path before this caller could act.
- `not_approved`: State-machine violation on execute — request was not in
                  approved state when execute was attempted.
- `not_found`:    Request id does not exist (or was cleaned up).

Failures collapse to `outcome="failed"` with `failure_class` distinguishing
domain from integrity. System errors do not appear here — they propagate
as Python exceptions per §5.1.
"""


PendingStatus = Literal[
    "pending",
    "approved",
    "rejected",
    "expired",
    "executed",
    "failed",
]
"""DB-row status. Matches the BL-05X SQLite CHECK constraint exactly.

The persisted state of the request. Authoritative source for terminality
(see TERMINAL_STATUSES + is_terminal()).
"""


FailureClass = Literal[
    "domain",
    "integrity",
]
"""Failure-recovery hint. Populated only when outcome == 'failed'.

- domain:    Caller did something the domain disallows. Re-trying same
             request will fail again. Caller must change the request.
- integrity: Data-integrity failure (hash mismatch, content corruption).
             Caller should re-upload payload.

System errors (DB down, disk full, lock timeout) bypass this entirely
and raise as Python exceptions per §5.1.
"""


# Terminal DB statuses — request will not transition further.
TERMINAL_STATUSES: frozenset[PendingStatus] = frozenset({
    "rejected",
    "expired",
    "executed",
    "failed",
})


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class OperationResult:
    """Outcome of a ConfirmationHub operation.

    Immutable contract artifact:
    - frozen=True blocks attribute reassignment
    - __post_init__ wraps top-level `details` in MappingProxyType

    Constructors pass plain dicts for `details`; the post-init copies and
    wraps the top-level mapping. Nested objects are not deep-frozen.
    """

    operation: OperationName
    outcome: OperationOutcome
    request_id: str
    current_status: PendingStatus | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    reason: str | None = None
    failure_class: FailureClass | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Wrap details in a read-only mapping. Copy first so callers cannot
        # mutate the source dict and reach through to our state.
        if not isinstance(self.details, MappingProxyType):
            object.__setattr__(
                self, "details", MappingProxyType(dict(self.details))
            )

    def is_terminal(self) -> bool:
        """True if the DB row has reached a final, immutable state.

        Evaluated against current_status (DB truth), not outcome, so that
        race-lost cases (outcome='not_pending' but DB row is already
        executed/rejected) correctly report terminal.
        """
        return self.current_status in TERMINAL_STATUSES

    def as_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict (datetime -> ISO 8601 string).

        Field discipline by outcome category (concept §3 TQ-1): only fields
        with informational value for the current outcome are emitted. Pflicht
        fields (operation, outcome, request_id) are always present; optional
        fields are omitted when None; details is omitted when empty.

        Consumers should use ``result.get("field")`` rather than
        ``result["field"]`` for optional fields.

        Adapter-consumable. Returns a fresh dict each call — safe for the
        adapter to mutate downstream without affecting this result.
        """
        out: dict[str, Any] = {
            "operation": self.operation,
            "outcome": self.outcome,
            "request_id": self.request_id,
        }
        if self.current_status is not None:
            out["current_status"] = self.current_status
        if self.resolved_by is not None:
            out["resolved_by"] = self.resolved_by
        if self.resolved_at is not None:
            out["resolved_at"] = self.resolved_at.isoformat()
        if self.reason is not None:
            out["reason"] = self.reason
        if self.failure_class is not None:
            out["failure_class"] = self.failure_class
        if self.details:
            out["details"] = dict(self.details)
        return out
