"""M2 caller gate — effective-origin derivation + roster-validated slot claim."""

from __future__ import annotations

import ipaddress
import logging
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from os_organism.M2.identity.stores._sqlite_conn import AccessSchemaMismatch
from os_organism.MK.governance.store import GOVERNANCE_REFUSALS, MKStore
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY
from os_organism.persistence.state_root import admit_state_path

logger = logging.getLogger(__name__)

# Typed gate reason codes — carried in ExecuteErrorDTO.error; all map to HTTP 403.
SLOT_UNKNOWN = "SLOT_UNKNOWN"
CALLER_BINDING_MISMATCH = "CALLER_BINDING_MISMATCH"
CALLER_GATE_STORE_UNAVAILABLE = "CALLER_GATE_STORE_UNAVAILABLE"
CALLER_GATE_NO_TRANSPORT = "CALLER_GATE_NO_TRANSPORT"

# Peer whose appended X-Forwarded-For entry we trust. Config/ENV only
# (Invariant #9), never a code literal beyond the safe loopback default.
DEFAULT_TRUSTED_PROXY_PEER = "127.0.0.1"

_IP_ALLOWLIST = "ip_allowlist"


#: Productive-authority refusals: the store this process would read lies on a
#: productive state root it may not use, is absent there, or is at another
#: schema. Not a policy outcome -- never a 403, never swallowed; every M2 HTTP
#: surface answers 503 with ``refusal_payload``, direct callers get the error.
PRODUCTIVE_REFUSALS = (*GOVERNANCE_REFUSALS, AccessSchemaMismatch)


def refusal_payload(error: Exception) -> dict[str, str]:
    """The 503 body for a productive-authority refusal: its code and where."""
    path = getattr(error, "path", None) or getattr(error, "db_path", "")
    detail = getattr(error, "detail", None) or str(error)
    return {"code": error.code, "detail": f"{path} {detail}".strip()}


class GateError(Exception):
    """Fail-closed gate rejection. `code` is the typed reason; status is 403."""

    def __init__(self, code: str, reason: str = ""):
        super().__init__(reason or code)
        self.code = code
        self.reason = reason or code
        self.status_code = 403


def _trusted_proxy_peer() -> str:
    """Trusted Caddy peer from OS_ORGANISM_CADDY_HOST (services.caddy.host); loopback default."""
    return os.environ.get("OS_ORGANISM_CADDY_HOST") or DEFAULT_TRUSTED_PROXY_PEER


def _governance_db_path() -> Path:
    # The governance DbSpec on the state root -- the same derivation S1
    # (access_service.py) resolves. Called lazily, never at import.
    return DEFAULT_DB_REGISTRY["governance"].db_path


def access_db_path() -> Path:
    """The live access DB (shared with S1 via WAL): the access DbSpec path.

    M2's one seam onto the persistence registry; ``service`` reads the
    result-capture store's location through it rather than deriving its own.
    """
    return DEFAULT_DB_REGISTRY["access"].db_path


def admit_access_db() -> bool:
    """Whether the access DB lies on a productive state root this code may use.

    Raises ``MarkedStateRefused`` when admission refuses it. A ``True`` with
    the file absent is a lost productive store; a ``False`` is a dev root.
    """
    return admit_state_path(access_db_path()) is not None


_mk_store: Optional[MKStore] = None


def _get_mk_store() -> MKStore:
    """Lazy read-only MK store handle (mirrors S1's MKStore(mk_db_path)); not
    cached on failure so a later bootstrap heals without a restart. Test seam."""
    global _mk_store
    if _mk_store is None:
        _mk_store = MKStore(_governance_db_path())
    return _mk_store


def governance_store() -> MKStore:
    """The M2 service's read-only MK store (uncached reads per call) -- also
    the source of the per-task Worker capability projection (BL-165 AP-4)."""
    return _get_mk_store()


def test_transport(host: str = "127.0.0.1", xff: Optional[str] = None):
    """Minimal Request stand-in for direct-call tests: exposes .client.host and
    .headers.get('x-forwarded-for'). None is fail-closed by construction, so a
    direct-call test must pass this rather than rely on a bypass."""
    headers: dict[str, str] = {}
    if xff is not None:
        headers["x-forwarded-for"] = xff
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers)


def _effective_origin(request, trusted_peer: str) -> Optional[str]:
    """The IP the gate authenticates against. If the immediate peer is our
    trusted proxy AND an X-Forwarded-For is present, take the LAST entry (the one
    our proxy appended — client-forged prefixes are ignored); else the peer host."""
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    headers = getattr(request, "headers", None)
    xff = headers.get("x-forwarded-for") if headers is not None else None
    if host is not None and host == trusted_peer and xff:
        return xff.split(",")[-1].strip()
    return host


def _ip_matches(origin: str, binding_value: str) -> bool:
    """Exact IP or CIDR containment (mirrors MK's ip_allowlist semantics)."""
    try:
        addr = ipaddress.ip_address(origin)
    except ValueError:
        return False
    try:
        if "/" in binding_value:
            return addr in ipaddress.ip_network(binding_value, strict=False)
        return addr == ipaddress.ip_address(binding_value)
    except ValueError:
        return False


def resolve(claimed_slot: str, request) -> None:
    """Fail-closed claim resolution (D16). Returns None on RESOLVED; raises a
    typed GateError otherwise. Ordering: transport -> store -> roster -> binding.

    RESOLVED = the claimed slot exists, is active, and has an active ip_allowlist
    binding containing the effective origin. Externals (process_anchor, no ip
    binding) and unknown/inactive slots never resolve on this rail.
    """
    if request is None:
        raise GateError(CALLER_GATE_NO_TRANSPORT, "no request transport available")

    origin = _effective_origin(request, _trusted_proxy_peer())

    try:
        store = _get_mk_store()
        client = store.get_client(claimed_slot)
        bindings = store.list_bindings(claimed_slot, active_only=True) if client else []
    except PRODUCTIVE_REFUSALS:
        raise
    except (OSError, sqlite3.Error):
        # An absent dev store or an unreadable file: the gate cannot verify
        # the claim, so it refuses as policy. Anything else is a defect and
        # propagates rather than being worded as one.
        logger.error(
            "%s: MK governance store unreachable during gating (slot=%s)",
            CALLER_GATE_STORE_UNAVAILABLE, claimed_slot, exc_info=True,
        )
        raise GateError(CALLER_GATE_STORE_UNAVAILABLE, "governance store unavailable") from None

    if client is None or getattr(client, "status", None) != "active":
        raise GateError(SLOT_UNKNOWN, f"slot '{claimed_slot}' unknown or inactive")

    ip_bindings = [b for b in bindings if b.binding_kind == _IP_ALLOWLIST]
    if not ip_bindings:
        raise GateError(SLOT_UNKNOWN, f"slot '{claimed_slot}' has no active internal binding")

    if origin is None or not any(_ip_matches(origin, b.binding_value) for b in ip_bindings):
        raise GateError(
            CALLER_BINDING_MISMATCH,
            f"origin '{origin}' not in allowlist for slot '{claimed_slot}'",
        )
    # RESOLVED — authenticated host-bound slot claim.
