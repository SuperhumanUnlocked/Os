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
#   Hub-internal validation result contract for BL-05Y AP-2a/AP-2b.
#   Returned by ConfirmationHub validation helpers (_verify_payload_hash,
#   _verify_target_pre_hash). Consumed only by the Hub orchestrator;
#   never crosses the adapter boundary.
# DocID: "d3e4f5a6b7c8901234567890abcdef34"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Hub-internal validation result contract for BL-05Y.

Returned by ConfirmationHub validation helpers and consumed by the Hub
orchestrator to compose OperationResult. This contract is strictly
internal — it never crosses the adapter boundary (HTTP/MCP). Adapter-
facing semantics live in OperationResult.

See: workspace/BL-05Y_Outcome_Consolidation.md v1.6 §5.1
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, Mapping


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
                    propagate as exceptions per §5.1.
"""


ValidationFailureClass = Literal[
    "domain",
    "integrity",
]
"""Failure category for non-ok validations. Mirrors OperationResult.FailureClass
vocabulary but is internal contract only.

- domain:    Caller did something the domain disallows. Maps to
             OperationResult.failure_class="domain".
- integrity: Data-integrity failure (hash mismatch). Maps to
             OperationResult.failure_class="integrity".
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
    failure_class: ValidationFailureClass | None = None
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
