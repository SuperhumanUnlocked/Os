"""Containment contract: the typed facts a boundary check establishes.

A dumb container (PL R1-R3, BL-165 AP-2): types and their invariants only. It
touches no filesystem and imports no runtime package -- the resolver in
EC/file_service produces these facts (AP-3 extraction); this module only
declares their shape.

Containment is a FACT about where a requested path lands relative to the
client's root, established after the caller passed the identity/approval
precheck. Reasons that belong to that precheck (unknown_client,
unoccupied_slot, no_workspace_assigned, unknown_action, session_*, write_*,
move_requires_two_path_authorization, rejected_workspace_change,
s1_unavailable) are gate reasons, not containment, and are not members here.

Field sources (``EC/file_service/path_resolver.py``):
  ``ResolvedPath``        absolute -> ``resolved_path``, relative ->
                          ``relative_path``, client_root -> ``client_root``.
  ``PathResolutionError`` code -> ``reason``, requested_path ->
                          ``requested_path``, client_root -> ``client_root``,
                          resolved (outside_client_root) -> ``resolved_path``.
  The resolver's free-text ``detail`` is deliberately NOT carried: everything
  it says is one of the structured fields above.
Paths are carried as strings; nothing here resolves or stats them.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ContainmentReason(str, Enum):
    """Why a requested path is NOT contained. Values are the wire tokens the
    access gate already emits (reason text unchanged, D0)."""

    WORKSPACE_ROOT_INVALID = "workspace_root_invalid"
    WORKSPACE_ROOT_NOT_FOUND = "workspace_root_not_found"
    WORKSPACE_ROOT_NOT_DIRECTORY = "workspace_root_not_directory"
    WORKSPACE_BOUNDARY_VIOLATION = "workspace_boundary_violation"
    SYMLINK_ENDPOINT = "symlink_endpoint"
    INVALID_PATH = "invalid_path"
    PATH_NOT_FOUND = "path_not_found"
    FILE_NOT_FOUND = "file_not_found"
    NOT_A_DIRECTORY = "not_a_directory"
    NOT_A_FILE = "not_a_file"


# Reasons that describe the client root itself, not a requested endpoint. A
# root fault means no endpoint could be resolved at all.
ROOT_REASONS: frozenset[ContainmentReason] = frozenset({
    ContainmentReason.WORKSPACE_ROOT_INVALID,
    ContainmentReason.WORKSPACE_ROOT_NOT_FOUND,
    ContainmentReason.WORKSPACE_ROOT_NOT_DIRECTORY,
})
ENDPOINT_REASONS: frozenset[ContainmentReason] = frozenset(ContainmentReason) - ROOT_REASONS


class TargetKind(str, Enum):
    """What a resolved endpoint names on disk, as observed by the producer."""

    FILE = "file"
    DIRECTORY = "directory"
    ABSENT = "absent"
    OTHER = "other"


class EndpointRole(str, Enum):
    """Which endpoint of an operation a record describes. Single-path actions
    have one TARGET; a move has a SOURCE and a DESTINATION, in that order."""

    TARGET = "target"
    SOURCE = "source"
    DESTINATION = "destination"


_ENDPOINT_SHAPES: frozenset[tuple[EndpointRole, ...]] = frozenset({
    (EndpointRole.TARGET,),
    (EndpointRole.SOURCE, EndpointRole.DESTINATION),
})


def _require_text(owner: str, name: str, value: object, *, optional: bool = False) -> None:
    if value is None and optional:
        return
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{owner}: {name} must be a non-empty string, got {value!r}")


@dataclass(frozen=True, slots=True)
class EndpointEvidence:
    """Containment facts for one requested path.

    Contained (``reason is None``): ``resolved_path``, ``relative_path`` and
    ``target_kind`` are all known. Not contained: ``reason`` is an endpoint
    reason; ``resolved_path`` may still name where the path escaped to
    (outside_client_root), ``relative_path`` is absent.
    """

    role: EndpointRole
    requested_path: str
    resolved_path: str | None = None
    relative_path: str | None = None
    target_kind: TargetKind | None = None
    reason: ContainmentReason | None = None

    def __post_init__(self) -> None:
        owner = "EndpointEvidence"
        if not isinstance(self.role, EndpointRole):
            raise ValueError(f"{owner}: role must be an EndpointRole, got {self.role!r}")
        if not isinstance(self.requested_path, str):
            raise ValueError(f"{owner}: requested_path must be a string")
        if self.target_kind is not None and not isinstance(self.target_kind, TargetKind):
            raise ValueError(f"{owner}: target_kind must be a TargetKind, got {self.target_kind!r}")
        if self.reason is None:
            _require_text(owner, "resolved_path", self.resolved_path)
            if not isinstance(self.relative_path, str):
                raise ValueError(f"{owner}: a contained endpoint needs relative_path")
            if self.target_kind is None:
                raise ValueError(f"{owner}: a contained endpoint needs target_kind")
            return
        if not isinstance(self.reason, ContainmentReason):
            raise ValueError(f"{owner}: reason must be a ContainmentReason, got {self.reason!r}")
        if self.reason in ROOT_REASONS:
            raise ValueError(
                f"{owner}: {self.reason.value} describes the root, not an endpoint"
            )
        if self.relative_path is not None:
            raise ValueError(f"{owner}: an uncontained endpoint has no relative_path")
        _require_text(owner, "resolved_path", self.resolved_path, optional=True)

    @property
    def contained(self) -> bool:
        return self.reason is None


@dataclass(frozen=True, slots=True)
class ContainmentEvidence:
    """Containment facts for one operation: the client root it was judged
    against and one record per endpoint.

    ``root_reason`` is set only for a root fault (one of ``ROOT_REASONS``);
    then no endpoint was resolved and ``endpoints`` is ``()``. Otherwise the
    endpoints are ``(target,)`` or ``(source, destination)``.
    ``reason`` and ``contained`` are derived,
    never stored: the root fault if any, else the first uncontained endpoint
    in endpoint order.
    """

    client_root: str
    endpoints: tuple[EndpointEvidence, ...]
    root_reason: ContainmentReason | None = None

    def __post_init__(self) -> None:
        owner = "ContainmentEvidence"
        _require_text(owner, "client_root", self.client_root)
        if not isinstance(self.endpoints, tuple) or not all(
            isinstance(e, EndpointEvidence) for e in self.endpoints
        ):
            raise ValueError(f"{owner}: endpoints must be a tuple of EndpointEvidence")
        if self.root_reason is not None:
            if not isinstance(self.root_reason, ContainmentReason) or (
                self.root_reason not in ROOT_REASONS
            ):
                raise ValueError(f"{owner}: root_reason must be one of the root reasons")
            if self.endpoints:
                raise ValueError(f"{owner}: a root fault resolves no endpoint; endpoints must be ()")
            return
        roles = tuple(e.role for e in self.endpoints)
        if roles not in _ENDPOINT_SHAPES:
            raise ValueError(
                f"{owner}: endpoint roles {[r.value for r in roles]} are not "
                "(target) or (source, destination)"
            )

    @property
    def reason(self) -> ContainmentReason | None:
        if self.root_reason is not None:
            return self.root_reason
        return next((e.reason for e in self.endpoints if e.reason is not None), None)

    @property
    def contained(self) -> bool:
        return self.reason is None
