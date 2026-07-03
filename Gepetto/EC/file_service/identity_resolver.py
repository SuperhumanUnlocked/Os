# ---
# Header_Standard: "V1.4"
# Title: "S1 Identity Resolver (client_bindings)"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.IdentityResolver"
# FilePath: "Gepetto/EC/file_service/identity_resolver.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-062 AP-4 identity resolver: the S1 auth gate that resolves a presented
#   client_id + anchor (header IP for internals, ACCESS_ADAPTER_ANCHOR for
#   externals) against governance.db client_bindings -- the durable SoT after
#   the service.yaml cut. Per-request, NO cache (§4). Fail-closed: anything not
#   RESOLVED is a denial. Enforces client_kind<->binding_kind consistency HERE
#   (the writer and migration stay kind-agnostic, §4).
# DocID: "bca6510a120000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Identity"
# DependsOn: []
# ---

"""S1 identity resolver (BL-062 AP-4).

Resolves a claimed ``client_id`` plus the anchor it presents against the
``client_bindings`` rows in governance.db (the AP-3.5 durable SoT):

  * internal clients present a **request IP** (``resolved_from=header_ip``),
    matched against their active ``ip_allowlist`` bindings (exact IP or
    CIDR containment via stdlib ``ipaddress``);
  * external clients present a separate ``ACCESS_ADAPTER_ANCHOR``
    (``resolved_from=process_env``), matched against their active
    ``process_anchor`` binding_value (equality; instance binding, NOT auth proof).

Reject order (BL-062 §3.3): INVALID_CLIENT_ID_FORMAT -> UNKNOWN_CLIENT ->
INACTIVE_CLIENT -> (kind-consistency) KIND_MISMATCH / MISSING_BINDING ->
BINDING_MISMATCH. The single forward kind map (``expected_binding_kind``) means
a client bound only in the wrong mode (e.g. an external still carrying a
transitional ``ip_allowlist`` row pre-migration) is a KIND_MISMATCH -- kind
consistency is enforced only here, never in the writer or the migration CHECK.

Read discipline: every call reads governance.db through ``MKStore`` (read-only,
narrow interface) with NO cache -- an S1-side cache would go stale on a CLI
``create-client`` / ``deactivate`` in another process (§4). 7 clients + local
SQLite make this cheap; correctness over micro-optimisation is the deliberate
call. Fail-closed everywhere: unresolved -> deny, never open.
"""
from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING

from Gepetto.MK.governance.identity import (
    BindingKind,
    BindingStatus,
    ClientKind,
    IdentityFailure,
    IdentityResolution,
    LifecycleStatus,
    ResolvedFrom,
    expected_binding_kind,
    validate_client_id_format,
)

if TYPE_CHECKING:
    from Gepetto.MK.governance.store import MKStore


def _ip_matches(client_ip: str, binding_value: str) -> bool:
    """True iff ``client_ip`` equals a bare-IP binding or is contained in a CIDR
    binding. Non-strict network parse (a host-bit CIDR still matches its block);
    the writer already rejects host-bit CIDRs at insert, so this only relaxes
    matching, never widens what got stored. Any parse failure -> no match."""
    try:
        ip = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    try:
        if "/" in binding_value:
            return ip in ipaddress.ip_network(binding_value, strict=False)
        return ip == ipaddress.ip_address(binding_value)
    except ValueError:
        return False


def _binding_matches(
    binding_kind: BindingKind, binding_value: str, presented_value: str
) -> bool:
    """Match a presented anchor against one binding of the expected kind."""
    if binding_kind is BindingKind.IP_ALLOWLIST:
        return _ip_matches(presented_value, binding_value)
    if binding_kind is BindingKind.PROCESS_ANCHOR:
        # Instance binding by equality; empty never matches (de-tautologised).
        return bool(presented_value) and presented_value == binding_value
    return False


def resolve_identity(
    mk_store: "MKStore",
    *,
    client_id: str,
    presented_value: str,
    resolved_from: ResolvedFrom,
) -> IdentityResolution:
    """Resolve ``client_id`` + ``presented_value`` against client_bindings.

    Returns a RESOLVED ``IdentityResolution`` only when the client exists, is
    active, and presents a value matching an active binding of the kind its
    ``client_kind`` requires. Every other path returns a FAILED resolution with
    the precise ``IdentityFailure`` -- the caller denies on any non-RESOLVED
    (fail-closed).
    """
    # 0. Format (cheap, pre-DB): a malformed id is a distinct failure, not a
    #    silent UNKNOWN. Precedes the reject order proper.
    fmt = validate_client_id_format(client_id)
    if fmt is not None:
        return IdentityResolution.failed(
            fmt, client_id=client_id, resolved_from=resolved_from
        )

    # 1. Existence.
    client = mk_store.get_client(client_id)
    if client is None:
        return IdentityResolution.failed(
            IdentityFailure.UNKNOWN_CLIENT,
            client_id=client_id,
            resolved_from=resolved_from,
        )

    client_kind = ClientKind(client.client_kind)

    # 2. Lifecycle.
    if client.status != LifecycleStatus.ACTIVE.value:
        return IdentityResolution.failed(
            IdentityFailure.INACTIVE_CLIENT,
            client_id=client_id,
            client_kind=client_kind,
            resolved_from=resolved_from,
        )

    # 3. The binding kind this client_kind must present. Consistency is
    #    enforced here (writer/migration are kind-agnostic, §4).
    want_kind = expected_binding_kind(client_kind)

    active = mk_store.list_bindings(client_id, active_only=True)
    of_kind = [b for b in active if b.binding_kind == want_kind.value]

    # 4. No binding of the expected kind. A client bound only in the WRONG mode
    #    (e.g. an external still on ip_allowlist pre-migration, or a reserved
    #    kind that slipped the CHECK) is a KIND_MISMATCH; no active binding at
    #    all is MISSING_BINDING.
    if not of_kind:
        if active:
            return IdentityResolution.failed(
                IdentityFailure.KIND_MISMATCH,
                client_id=client_id,
                client_kind=client_kind,
                binding_kind=want_kind,
                binding_status=BindingStatus.MISMATCH,
                resolved_from=resolved_from,
            )
        return IdentityResolution.failed(
            IdentityFailure.MISSING_BINDING,
            client_id=client_id,
            client_kind=client_kind,
            binding_kind=want_kind,
            binding_status=BindingStatus.UNBOUND,
            resolved_from=resolved_from,
        )

    # 5. Match the presented anchor against an active expected-kind binding.
    for b in of_kind:
        if _binding_matches(want_kind, b.binding_value, presented_value):
            return IdentityResolution.resolved(
                client_id=client_id,
                client_kind=client_kind,
                binding_kind=want_kind,
                resolved_from=resolved_from,
                binding_status=BindingStatus.BOUND,
            )
    return IdentityResolution.failed(
        IdentityFailure.BINDING_MISMATCH,
        client_id=client_id,
        client_kind=client_kind,
        binding_kind=want_kind,
        binding_status=BindingStatus.MISMATCH,
        resolved_from=resolved_from,
    )


def ip_allowlisted(mk_store: "MKStore", client_ip: str) -> bool:
    """Layer-1 coarse pre-filter: is ``client_ip`` bound to ANY active client?

    True iff ``client_ip`` matches (exact or CIDR-contained) any active
    ``ip_allowlist`` binding across all clients. Sourced from client_bindings
    (not service.yaml), per-request, no cache. Coarse by design -- it never
    checks the claimed client_id (that is Layer 2 / ``resolve_identity``); it
    only keeps unbound IPs out of the handler path. Fail-closed: no bindings ->
    nothing allowlisted."""
    try:
        ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    for b in mk_store.list_all_active_bindings():
        if b.binding_kind == BindingKind.IP_ALLOWLIST.value and _ip_matches(
            client_ip, b.binding_value
        ):
            return True
    return False
