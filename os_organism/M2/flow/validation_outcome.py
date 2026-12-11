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

from os_organism.M2.flow.operation_result import FailureClass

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


@dataclass(frozen=True, slots=True)
class ValidationOutcome:
    """Outcome of a Hub validation helper.

    __post_init__ copies + wraps top-level `details` in MappingProxyType
    (callers can't reach through); nested objects are NOT deep-frozen.
    `ok` == (status == "ok").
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
        return self.status == "ok"
