"""Typed domain models for MK/governance.db; the frozen Client dataclass
matches the clients-table row schema.

``clients.grants`` holds the per-client capability grants as JSON
``{cluster_id: {action_kind: mode}}`` (BL-165 D2). ``parse_grants`` is the one
strict reader and ``grants_to_json`` the one writer form; ``GrantMode`` is the
closed mode vocabulary. Modes are MK policy -- cluster IDs and action kinds
stay opaque strings here and are validated against the EC declarations
elsewhere (gate on read, startup validation).
"""

import json
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Mapping, Optional

Grants = Mapping[str, Mapping[str, str]]


class GrantMode(Enum):
    """HOW a granted action kind is authorized (MK policy, concept D2)."""

    AUTO = "auto"                  # no approval step
    SESSION = "session"            # an active operator-approved session
    CONFIRMATION = "confirmation"  # per-request operator confirmation


_MODES = frozenset(m.value for m in GrantMode)

EMPTY_GRANTS: Grants = MappingProxyType({})


class GrantsParseError(ValueError):
    """``clients.grants`` text that is not a valid grants object. ``reason`` is a
    stable machine token; the message carries the specifics."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def freeze_grants(grants: Mapping[str, Mapping[str, str]]) -> Grants:
    """Read-only two-level view of a grants mapping (copies; never aliases)."""
    return MappingProxyType({
        cluster: MappingProxyType(dict(kinds)) for cluster, kinds in grants.items()
    })


def grants_to_json(grants: Mapping[str, Mapping[str, str]]) -> str:
    """Canonical stored text: sorted keys, no whitespace -- byte-identical to the
    migration 007 backfill for the same content."""
    return json.dumps(
        {cluster: dict(kinds) for cluster, kinds in grants.items()},
        sort_keys=True,
        separators=(",", ":"),
    )


def _is_id(value: Any) -> bool:
    return isinstance(value, str) and bool(value) and value == value.strip()


def parse_grants(text: Any) -> Grants:
    """Strictly parse stored grants text into a frozen view.

    Valid: a JSON object whose keys are non-empty cluster IDs, each mapping to
    an object of non-empty action-kind keys and ``GrantMode`` values. Anything
    else raises ``GrantsParseError`` -- callers decide the fallback (the store
    fails closed to "no grants").
    """
    if not isinstance(text, str):
        raise GrantsParseError("not_text", f"grants must be TEXT, got {type(text).__name__}")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise GrantsParseError("invalid_json", f"grants is not valid JSON: {e}") from e
    if not isinstance(raw, dict):
        raise GrantsParseError("not_object", "grants must be a JSON object")
    for cluster, kinds in raw.items():
        if not _is_id(cluster):
            raise GrantsParseError("invalid_cluster", f"invalid cluster id {cluster!r}")
        if not isinstance(kinds, dict):
            raise GrantsParseError(
                "kinds_not_object", f"grants[{cluster!r}] must be a JSON object")
        for kind, mode in kinds.items():
            if not _is_id(kind):
                raise GrantsParseError(
                    "invalid_kind", f"invalid action kind {kind!r} in {cluster!r}")
            if mode not in _MODES:
                raise GrantsParseError(
                    "invalid_mode",
                    f"invalid mode {mode!r} for {cluster!r}/{kind!r}; "
                    f"must be one of {sorted(_MODES)}",
                )
    return freeze_grants(raw)


# The default every file-access slot carries when nothing else was granted --
# the meaning of the retired flags at 0/0 (PL ruling R3). Written explicitly by
# the seed, ``create_client`` and ``clear_slot``; a row written any other way
# keeps the column default ``{}`` = nothing granted.
DEFAULT_GRANTS: Grants = freeze_grants({
    "file_access": {
        "read": GrantMode.SESSION.value,
        "write": GrantMode.CONFIRMATION.value,
    },
})


@dataclass(frozen=True)
class Client:
    """Typed row representation of MK/governance.db ``clients``.

    Field set is the closed surface exposed to consumers. DB-housekeeping
    columns (``created_at``, ``updated_at``, ``updated_by``) are intentionally
    not mirrored here — they are write-internal to GovernanceTooling.

    ``grants`` is a read-only view; it is excluded from ``hash`` because a
    mapping view is unhashable.
    """

    client_id: str
    display_name: Optional[str]
    client_type: str
    client_kind: str
    visible_in_ui: bool
    max_lines: Optional[int]
    max_bytes: Optional[int]
    grants: Grants = field(hash=False)
    worker_authorized: bool
    governance_authorized: bool
    registry_authorized: bool
    status: str
    description: Optional[str]
    workspace_root: Optional[str]


@dataclass(frozen=True)
class ClientBinding:
    """Typed row representation of MK/governance.db ``client_bindings``.

    A client's network/anchor binding (1:N per client). ``binding_kind`` is
    one of the two active modes (``ip_allowlist`` / ``process_anchor``);
    ``binding_value`` is store-validated at write time. ``status`` is the
    soft-delete lifecycle flag (``active`` / ``inactive``).
    """

    client_id: str
    binding_kind: str
    binding_value: str
    status: str
