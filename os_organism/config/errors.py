"""Named failures exposed by the runtime-configuration contract."""

from __future__ import annotations

from dataclasses import dataclass


class RuntimeConfigError(Exception):
    """Base class for an expected runtime-configuration failure."""


class ConfigSourceError(RuntimeConfigError):
    """A named source could not be located, parsed, or structurally assembled."""

    def __init__(self, source: str, reason: str, *, path: str = "") -> None:
        self.source = source
        self.reason = reason
        self.path = path
        location = f" at {path}" if path else ""
        super().__init__(f"CONFIG_SOURCE_ERROR[{source}]{location}: {reason}")


@dataclass(frozen=True, slots=True)
class ConfigIssue:
    path: str
    kind: str
    message: str


class ConfigValidationError(RuntimeConfigError):
    """One domain-scoped typed projection rejected assembled source data."""

    def __init__(self, domain: str, issues: tuple[ConfigIssue, ...]) -> None:
        self.domain = domain
        self.issues = issues
        detail = "; ".join(
            f"{issue.path or '<root>'} ({issue.kind}): {issue.message}"
            for issue in issues
        )
        super().__init__(f"CONFIG_VALIDATION_ERROR[{domain}]: {detail}")


class ConfigSnapshotMismatchError(RuntimeConfigError):
    """A process hydrated a different static config than its campaign."""

    def __init__(self) -> None:
        super().__init__(
            "CONFIG_SNAPSHOT_MISMATCH: hydrated static configuration does not "
            "match the originating Bootstrap campaign"
        )


class RuntimeEndpointProjectionError(RuntimeConfigError):
    """A runtime capability endpoint could not be projected safely."""

    def __init__(self, capability: str, reason: str) -> None:
        self.capability = capability
        self.reason = reason
        super().__init__(
            f"RUNTIME_ENDPOINT_PROJECTION_ERROR[{capability}]: {reason}"
        )
