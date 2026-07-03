# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Identity/Topology Contract"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Identity"
# FilePath: "Gepetto/MK/governance/identity.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Identity/topology contract for MK governance (BL-062 AP-1). Pure types +
#   pure validators: client-kind / binding-kind enums, the IdentityResolution
#   result, client_id-format / binding_value / kind-consistency validators,
#   and the atomic-create invariant. No DB access, no I/O — the store write
#   lands in AP-3.
# DocID: "bca6510a040000000000000000000000"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Identity & client-topology contract for MK governance.

This module is the pure-logic skeleton for BL-062: the enums, the
``IdentityResolution`` result type, and the validators that guard
client_id format, binding values, kind consistency, and the atomic-create
invariant. Nothing here touches the DB — the resolver (AP-4) and the
atomic ``create_client`` store write (AP-3) consume these predicates.

Four axes, never conflated (concept 3.0):
  Identity     — who claims (``client_id``)
  Binding      — anchored to what (``BindingKind`` + ``binding_value``)
  Authorization— may do what (authz flags; not modelled here)
  Lifecycle    — active? (``active`` on a binding; ``status`` on a client)
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence


# ==========================================================================
# Enums
# ==========================================================================


class ClientKind(str, Enum):
    """Topology kind of a client. Mirrors the ``clients.client_kind`` column
    CHECK values and the ``client_id`` prefix."""

    INTERNAL = "internal"
    EXTERNAL = "external"


class LifecycleStatus(str, Enum):
    """Active/inactive lifecycle state, shared by ``clients.status`` and
    ``client_bindings.status`` (concept 3.2 soft-delete model). Mirrors the
    matching column CHECK values."""

    ACTIVE = "active"
    INACTIVE = "inactive"


class BindingKind(str, Enum):
    """Active binding modes — the ONLY accepted values anywhere in the
    contract, matching the ``client_bindings.binding_kind`` CHECK.

    Reserved future crypto seam (concept 3.3, decision "crypto deferred"):
    ``signed_token`` and ``hmac`` are intentionally NOT members here. They
    are a documented seam only — no dead-but-accepted values in a security
    contract. Enabling crypto later = add the enum member, lift the
    migration CHECK, and add a resolver branch. Until then every layer
    (enum, migration CHECK, create-client, resolver) rejects them.
    """

    IP_ALLOWLIST = "ip_allowlist"
    PROCESS_ANCHOR = "process_anchor"


class IdentityFailure(str, Enum):
    """Closed set of identity-resolution failure reasons."""

    UNKNOWN_CLIENT = "UNKNOWN_CLIENT"
    INACTIVE_CLIENT = "INACTIVE_CLIENT"
    KIND_MISMATCH = "KIND_MISMATCH"
    MISSING_BINDING = "MISSING_BINDING"
    BINDING_MISMATCH = "BINDING_MISMATCH"
    INVALID_CLIENT_ID_FORMAT = "INVALID_CLIENT_ID_FORMAT"
    BOOTSTRAP_PROTECTED = "BOOTSTRAP_PROTECTED"


class BindingStatus(str, Enum):
    """Resolution-time binding outcome (distinct from lifecycle active/inactive)."""

    BOUND = "bound"
    UNBOUND = "unbound"
    MISMATCH = "mismatch"


class ResolvedFrom(str, Enum):
    """Which channel supplied the identity anchor."""

    HEADER_IP = "header_ip"
    PROCESS_ENV = "process_env"


class Outcome(str, Enum):
    """Terminal outcome of a resolution attempt."""

    RESOLVED = "resolved"
    FAILED = "failed"


# ==========================================================================
# Result type
# ==========================================================================


@dataclass(frozen=True)
class IdentityResolution:
    """Frozen result of an identity-resolution attempt.

    Coupling invariant (enforced in ``__post_init__``):
      outcome == RESOLVED  <=>  failure is None
      outcome == FAILED    <=>  failure is not None

    Fields other than ``client_id`` / ``outcome`` may be ``None`` on an early
    failure (e.g. a malformed ``client_id`` fails before a kind is known).
    """

    client_id: str
    client_kind: Optional[ClientKind]
    binding_kind: Optional[BindingKind]
    binding_status: Optional[BindingStatus]
    resolved_from: Optional[ResolvedFrom]
    outcome: Outcome
    failure: Optional[IdentityFailure]

    def __post_init__(self) -> None:
        if self.outcome is Outcome.RESOLVED and self.failure is not None:
            raise ValueError(
                "IdentityResolution: outcome=resolved must carry failure=None "
                f"(got {self.failure!r})."
            )
        if self.outcome is Outcome.FAILED and self.failure is None:
            raise ValueError(
                "IdentityResolution: outcome=failed must carry a non-None failure."
            )

    @classmethod
    def resolved(
        cls,
        *,
        client_id: str,
        client_kind: ClientKind,
        binding_kind: BindingKind,
        resolved_from: ResolvedFrom,
        binding_status: BindingStatus = BindingStatus.BOUND,
    ) -> "IdentityResolution":
        """Construct a successful resolution (failure fixed to None)."""
        return cls(
            client_id=client_id,
            client_kind=client_kind,
            binding_kind=binding_kind,
            binding_status=binding_status,
            resolved_from=resolved_from,
            outcome=Outcome.RESOLVED,
            failure=None,
        )

    @classmethod
    def failed(
        cls,
        failure: IdentityFailure,
        *,
        client_id: str,
        client_kind: Optional[ClientKind] = None,
        binding_kind: Optional[BindingKind] = None,
        binding_status: Optional[BindingStatus] = None,
        resolved_from: Optional[ResolvedFrom] = None,
    ) -> "IdentityResolution":
        """Construct a failed resolution (outcome fixed to FAILED)."""
        return cls(
            client_id=client_id,
            client_kind=client_kind,
            binding_kind=binding_kind,
            binding_status=binding_status,
            resolved_from=resolved_from,
            outcome=Outcome.FAILED,
            failure=failure,
        )


# ==========================================================================
# Binding specification (create-time input to the atomic invariant)
# ==========================================================================


@dataclass(frozen=True)
class BindingSpec:
    """A proposed binding for the atomic-create invariant.

    ``status`` mirrors ``client_bindings.status`` (active|inactive); only
    ``ACTIVE`` bindings satisfy the "at least one valid active binding"
    requirement.
    """

    binding_kind: BindingKind
    binding_value: str
    status: LifecycleStatus = LifecycleStatus.ACTIVE


# ==========================================================================
# Format / value validators (pure — no DB access)
# ==========================================================================

# client_id format: prefix (kind) + '_' + non-empty lowercase-alnum/underscore tail.
CLIENT_ID_PATTERN = r"^(internal|external)_[a-z0-9_]+$"
_CLIENT_ID_RE = re.compile(CLIENT_ID_PATTERN)

# process_anchor: non-empty, printable non-space ASCII (0x21..0x7E).
_ANCHOR_RE = re.compile(r"^[\x21-\x7E]+$")

# internal <=> ip_allowlist, external <=> process_anchor.
_KIND_TO_BINDING = {
    ClientKind.INTERNAL: BindingKind.IP_ALLOWLIST,
    ClientKind.EXTERNAL: BindingKind.PROCESS_ANCHOR,
}


def validate_client_id_format(client_id: str) -> Optional[IdentityFailure]:
    """Return ``INVALID_CLIENT_ID_FORMAT`` if ``client_id`` fails the format
    rule, else ``None``."""
    if _CLIENT_ID_RE.match(client_id):
        return None
    return IdentityFailure.INVALID_CLIENT_ID_FORMAT


def parse_client_kind(client_id: str) -> Optional[ClientKind]:
    """Derive the ``ClientKind`` from a well-formed ``client_id`` prefix, or
    ``None`` if the id is malformed."""
    m = _CLIENT_ID_RE.match(client_id)
    if m is None:
        return None
    return ClientKind(m.group(1))


def validate_prefix_matches_kind(
    client_id: str, client_kind: ClientKind
) -> Optional[IdentityFailure]:
    """Return ``INVALID_CLIENT_ID_FORMAT`` if the ``client_id`` prefix does not
    match the declared ``client_kind`` (or the id is malformed), else ``None``.

    Concept 7: prefix != kind is rejected as INVALID_CLIENT_ID_FORMAT (the id
    is not a valid identifier for that kind). Kind-vs-binding mismatch is a
    separate concern (KIND_MISMATCH).
    """
    parsed = parse_client_kind(client_id)
    if parsed is None or parsed is not client_kind:
        return IdentityFailure.INVALID_CLIENT_ID_FORMAT
    return None


def is_valid_binding_value(binding_kind: BindingKind, binding_value: str) -> bool:
    """True iff ``binding_value`` is well-formed for ``binding_kind``.

    ip_allowlist  — a bare IP (v4/v6) OR a *clean* CIDR network via stdlib
                    ``ipaddress`` with ``strict=True``: host bits must be zero,
                    so ``192.168.50.0/24`` is accepted but ``192.168.50.197/24``
                    is rejected (BL-062 AP-3, §4). Bare IP still required for the
                    live ``internal_2`` = ``192.168.50.197`` case.
    process_anchor— non-empty, printable non-space ASCII identifier.
    """
    if binding_kind is BindingKind.IP_ALLOWLIST:
        return _is_ip_or_cidr(binding_value)
    if binding_kind is BindingKind.PROCESS_ANCHOR:
        return bool(_ANCHOR_RE.match(binding_value))
    # Unreachable for the two active kinds; reserved kinds never reach here.
    return False


def _is_ip_or_cidr(value: str) -> bool:
    """Bare IP via ``ip_address``; CIDR via ``ip_network(strict=True)`` so a
    network with host bits set (e.g. ``192.168.50.197/24``) is rejected."""
    try:
        if "/" in value:
            ipaddress.ip_network(value, strict=True)
        else:
            ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


# ==========================================================================
# Kind-consistency validators (pure)
# ==========================================================================


def kind_binding_consistent(
    client_kind: ClientKind, binding_kind: BindingKind
) -> bool:
    """True iff the binding mode matches the client kind
    (internal<->ip_allowlist, external<->process_anchor)."""
    return _KIND_TO_BINDING[client_kind] is binding_kind


def validate_kind_binding_consistency(
    client_kind: ClientKind, binding_kind: BindingKind
) -> Optional[IdentityFailure]:
    """Return ``KIND_MISMATCH`` if the binding mode is inconsistent with the
    client kind, else ``None``."""
    if kind_binding_consistent(client_kind, binding_kind):
        return None
    return IdentityFailure.KIND_MISMATCH


def expected_binding_kind(client_kind: ClientKind) -> BindingKind:
    """The binding mode a client of this kind MUST present
    (internal -> ip_allowlist, external -> process_anchor).

    The single forward map behind kind-consistency; the AP-4 resolver uses it
    to pick which binding kind to match a presented anchor against. The writer
    and migration stay kind-agnostic (BL-062 §4) -- consistency is enforced
    only here, at the resolver read face."""
    return _KIND_TO_BINDING[client_kind]


# ==========================================================================
# Atomic-create invariant (pure logic; the store write lands in AP-3)
# ==========================================================================


def check_atomic_create_invariant(
    client_id: str,
    client_kind: ClientKind,
    bindings: Sequence[BindingSpec],
) -> Optional[IdentityFailure]:
    """Validate that a would-be client can be created: a well-formed id whose
    prefix matches its kind, plus at least one valid, active, kind-consistent
    binding. Returns the first ``IdentityFailure`` that applies, or ``None``
    when the create is admissible.

    Logic only — AP-3's ``create_client()`` calls this before writing the row
    + binding(s) in one transaction. Reject mapping (concept 3.2 / 7):
      malformed id / prefix!=kind          -> INVALID_CLIENT_ID_FORMAT
      no active binding at all             -> MISSING_BINDING
      an active binding of the wrong kind  -> KIND_MISMATCH
      no active binding with a valid value -> MISSING_BINDING
    """
    fmt = validate_client_id_format(client_id)
    if fmt is not None:
        return fmt

    prefix = validate_prefix_matches_kind(client_id, client_kind)
    if prefix is not None:
        return prefix

    active = [b for b in bindings if b.status is LifecycleStatus.ACTIVE]
    if not active:
        return IdentityFailure.MISSING_BINDING

    # A wrong-kind active binding is a malformed create (concept 7:
    # "internal client + process_anchor binding -> KIND_MISMATCH").
    for b in active:
        mismatch = validate_kind_binding_consistency(client_kind, b.binding_kind)
        if mismatch is not None:
            return mismatch

    # Need at least one active binding whose value is well-formed.
    if not any(
        is_valid_binding_value(b.binding_kind, b.binding_value) for b in active
    ):
        return IdentityFailure.MISSING_BINDING

    return None
