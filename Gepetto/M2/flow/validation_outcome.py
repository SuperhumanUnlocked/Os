# ---
# Header_Standard: "V1.4"
# Title: "ValidationOutcome Contract — Hub-Internal Validation Result"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ValidationOutcome"
# FilePath: "Gepetto/M2/flow/validation_outcome.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Hub-internal validation result contract returned by ConfirmationHub
#   validation helpers and consumed only by the Hub orchestrator; never
#   crosses the adapter boundary.
# DocID: "d3e4f5a6b7c8901234567890abcdef34"
# Visibility: "Visible"
# Calls: []
# DependsOn: ["Gepetto.M2.flow.operation_result"]
# ---

"""Hub-internal validation result contract.

Returned by ConfirmationHub validation helpers and consumed by the Hub
orchestrator to compose OperationResult. Strictly internal — never crosses
the adapter boundary (HTTP/MCP). Adapter-facing semantics live in
OperationResult.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Mapping

from Gepetto.M2.flow.operation_result import FailureClass


# ---------------------------------------------------------------------------
# Vocabulary literals
# ---------------------------------------------------------------------------

ValidationStatus = Literal[
    "ok",
    "payload_modified",
    "target_modified",
    "path_invalid",
]
"""Outcome of a single validation helper.

- ok:               Validation passed.
- payload_modified: Payload file hash mismatch vs. recorded hash.
- target_modified:  Target file hash mismatch vs. recorded target_pre_hash.
- path_invalid:     Domain-level path validation failure (e.g. path outside
                    workspace). System-level path failures (OSError,
                    PermissionError) bypass this contract entirely and
                    propagate as exceptions.
"""


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    """Outcome of a Hub validation helper.

    Immutable contract artifact:
    - frozen=True blocks attribute reassignment
    - __post_init__ wraps top-level `details` in MappingProxyType
    - `ok` property is the canonical truth-check (status == "ok")

    Constructors pass plain dicts for `details`; the post-init copies and
    wraps the top-level mapping. Nested objects are not deep-frozen.
    """

    status: ValidationStatus
    failure_class: FailureClass | None = None
    reason: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Wrap details in a read-only mapping. Copy first so callers cannot
        # mutate the source dict and reach through to our state.
        if not isinstance(self.details, MappingProxyType):
            object.__setattr__(
                self, "details", MappingProxyType(dict(self.details))
            )

    @property
    def ok(self) -> bool:
        """True iff status == 'ok'. Canonical truth-check."""
        return self.status == "ok"
