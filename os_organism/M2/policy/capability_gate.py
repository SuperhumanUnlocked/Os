"""Capability gate: the one M2 decision site for capability calls (BL-165 D1).

Two phases around the EC containment step (P9 -- no approval state is created
for a technically invalid call):

  ``precheck(client_id, action, channel=...)``   identity + grant, no I/O on
      files: the two-path guard, ``unknown_action``, client viability
      (``unknown_client`` / ``unoccupied_slot`` / ``no_workspace_assigned``),
      cluster from the catalog descriptors, kind from the cluster's action ->
      kind map (``action_kinds``), mode from ``clients.grants[cluster][kind]``
      (absent -> ``cluster_not_granted``) -- except for a system cluster (below).
  ``authorize(target)``  the FINAL authorization point. Always re-reads the
      client: a grant revoked or a root moved since the precheck is a denial
      (AC2a). ``auto`` -> ``Permit``; ``session`` -> the session gate of today
      (active session -> Permit; recent denial -> denial; else a session
      request is created -> ``GatePending``); ``confirmation`` ->
      ``GatePending`` (the caller stages the pending record). Approvals and
      polls re-enter here with the originating action and the requester's
      identity (``PendingRef`` / ``SessionGrantRef`` / ``PollRef``).

System permissions (BL-194 B0-2a): a cluster MK declares as system policy
(``MKStore.code_declared_system_permissions()``, read from the injected store
once, at construction) is decided from that declaration alone: its declared
mode (always ``auto``) iff the client is the declared holder, the kind is
declared and the composition's channel is the declared channel; otherwise
``cluster_not_granted``. ``clients.grants`` is never read for it -- a stored
entry neither allows nor denies. The branch sits after kind resolution and
client viability, so it grants no client-wide privilege. A store whose
declaration cannot be read (no accessor, or not a valid declaration) fails
closed: no cluster is granted, because no stored grant may be consulted for a
cluster that might be a system one. A declaration with no permission at all
is invalid too (it would turn a system cluster back into an ordinary one).
``system_policy_reason`` names the failed check.

Beside the gate, ``CapabilityProjection`` (BL-165 D3, AP-4) answers what a
client may SEE per channel -- ``resolve_capabilities(client_id, channel)`` from
the live grants, with the same client viability as ``precheck``. It decides no
call: callability stays with ``precheck`` / ``authorize``.

Every reason token is today's wire text (D0, P10) plus ``cluster_not_granted``
(OD3). ``approval_mode`` / ``approval_outcome`` are carried as the
``governance_vocab`` string values the access gate records today.

Import boundary: this module imports no MK and no EC module at runtime -- the
MK store and the catalog manifest are injected (duck-typed), so the pinned
M2->MK cell and the cross-domain total stay at baseline
(``tools/check_import_boundaries.py``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, Optional, Union

from os_organism.M2.flow.action_registry import REGISTRY
from os_organism.M2.identity.session_manager import SessionManager

if TYPE_CHECKING:  # typing only -- excluded from the import-boundary graph
    from os_organism.M2.flow.stores.sqlite_pending_store import SQLitePendingStore
    from os_organism.M2.identity.stores.sqlite_session_request_store import (
        SQLiteSessionRequestStore,
    )
    from os_organism.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
    from os_organism.MK.governance.store import MKStore

logger = logging.getLogger(__name__)

# Grace after a denied read-session request: a call inside it is answered
# session_request_recently_denied instead of re-opening the request.
SESSION_REQUEST_DENY_GRACE_SECONDS = 60

# The MK grant modes (MK.governance.models.GrantMode values).
MODE_AUTO, MODE_SESSION, MODE_CONFIRMATION = "auto", "session", "confirmation"
# Display/validation order of the modes (least to most operator involvement).
GRANT_MODES = (MODE_AUTO, MODE_SESSION, MODE_CONFIRMATION)
_MODES = frozenset({MODE_AUTO, MODE_SESSION, MODE_CONFIRMATION})

# governance_vocab ApprovalMode / ApprovalOutcome values (wire text).
APPROVAL_NONE, APPROVAL_AUTO, APPROVAL_SESSION, APPROVAL_WORKFLOW = (
    "none", "auto", "session", "workflow")
OUTCOME_APPROVED, OUTCOME_DENIED, OUTCOME_PENDING = "approved", "denied", "pending"

# Actions authorized over two paths at once (access_service.TWO_PATH_ACTIONS).
TWO_PATH_ACTIONS = frozenset({"move"})

SESSION_ANCHOR_PREFIX = "session:"

_NOTHING_GRANTED: Mapping[str, str] = MappingProxyType({})


class GateReason(str, Enum):
    """Every token the gate decides with. Values are today's wire text."""

    # access_service.check_access step 0 / _policy_prefix
    MOVE_REQUIRES_TWO_PATH_AUTHORIZATION = "move_requires_two_path_authorization"
    UNKNOWN_ACTION = "unknown_action"
    UNKNOWN_CLIENT = "unknown_client"
    UNOCCUPIED_SLOT = "unoccupied_slot"
    NO_WORKSPACE_ASSIGNED = "no_workspace_assigned"
    # The client's grants hold no mode for this cluster/kind.
    CLUSTER_NOT_GRANTED = "cluster_not_granted"
    # read/session gate (check_access step 2)
    SESSION_REQUEST_RECENTLY_DENIED = "session_request_recently_denied"
    NO_ACTIVE_SESSION_PENDING_APPROVAL = "no_active_session_pending_approval"
    # write gate (check_access step 4, check_move_access governance)
    WRITE_AUTO_APPROVED = "write_auto_approved"
    WRITES_REQUIRE_CONFIRMATION = "writes_require_confirmation"
    # per-client root moved under a running authorization
    REJECTED_WORKSPACE_CHANGE = "rejected_workspace_change"
    # poll / approval re-entry: foreign or unknown request (route_poll anti-IDOR)
    OWNERSHIP_VIOLATION = "ownership_violation"


# ---------------------------------------------------------------------------
# Catalog descriptors (M2-owned view of the EC declarations)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CapabilityDescriptor:
    capability_id: str
    cluster: str
    actions: frozenset[str]
    special: bool
    channels: frozenset[str]


def descriptors_from_manifest(manifest: Mapping[str, Any]) -> dict[str, CapabilityDescriptor]:
    """Export ``CapabilityDescriptor``s from the EC catalog manifest
    (``capability_manifest.MANIFEST``), passed in by the composition root so
    this module never imports EC."""
    return {
        name: CapabilityDescriptor(
            capability_id=name,
            cluster=cap.cluster,
            actions=frozenset(cap.actions),
            special=bool(cap.special),
            channels=frozenset(cap.channels),
        )
        for name, cap in manifest.items()
    }


def _action_index(descriptors: Mapping[str, CapabilityDescriptor]) -> dict[str, CapabilityDescriptor]:
    index: dict[str, CapabilityDescriptor] = {}
    for desc in descriptors.values():
        for action in desc.actions:
            if action in index:
                raise ValueError(
                    f"action {action!r} declared by both {index[action].capability_id!r} "
                    f"and {desc.capability_id!r}"
                )
            index[action] = desc
    return index


def registry_action_kinds(
    descriptors: Mapping[str, CapabilityDescriptor],
) -> dict[str, dict[str, str]]:
    """``action_kinds[cluster] = {action: kind}`` for every declared cluster
    (BL-165 D4 v1.2). An action of the M2 vocabulary takes the kind of its
    ``action_registry.ActionCategory`` (``edit_dry_run`` -> ``read``); an
    action outside ``REGISTRY`` has no kind here and so is never granted. A
    cluster whose actions route elsewhere supplies its own map to the gate /
    projection instead of this derivation."""
    kinds: dict[str, dict[str, str]] = {}
    for desc in descriptors.values():
        bucket = kinds.setdefault(desc.cluster, {})
        for action in sorted(desc.actions):
            spec = REGISTRY.get(action)
            if spec is not None:
                bucket[action] = spec.category.value
    return kinds


@dataclass(frozen=True)
class SystemGrant:
    """The gate's view of one MK system permission: who holds it, its kinds
    with their (``auto``) modes, and the one channel it is exercised on."""

    holder: str
    kinds: Mapping[str, str]
    channel: str


_DECLARATION_ACCESSOR = "code_declared_system_permissions"


def _is_id(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def read_system_grants(
    store: Any,
) -> tuple[Optional[Mapping[str, SystemGrant]], Optional[str]]:
    """The MK system-permission declaration, read through the store's
    ``code_declared_system_permissions()``: ``({cluster: SystemGrant}, None)``
    when valid, else ``(None, reason)`` -- ``reason`` names the check that
    failed (and the cluster, where one applies). Invalid: no accessor, the
    accessor raises, not a tuple, no permission at all, a non-string id, an
    empty or non-``auto`` kind map, a repeated cluster. Never raises: the
    caller fails closed on ``None``."""
    accessor = getattr(store, _DECLARATION_ACCESSOR, None)
    if accessor is None:
        return None, f"the store has no {_DECLARATION_ACCESSOR}()"
    try:
        declared = accessor()
    except Exception as e:  # noqa: BLE001 - any failure to read is "unavailable"
        return None, f"{_DECLARATION_ACCESSOR}() raised {type(e).__name__}: {e}"
    if not isinstance(declared, tuple):
        return None, f"the declaration is a {type(declared).__name__}, not a tuple"
    if not declared:
        return None, "the declaration declares no system permission"
    grants: dict[str, SystemGrant] = {}
    for index, permission in enumerate(declared):
        cluster = getattr(permission, "cluster", None)
        if not _is_id(cluster):
            return None, f"permission #{index} has no cluster id"
        for name in ("holder", "channel"):
            if not _is_id(getattr(permission, name, None)):
                return None, f"cluster {cluster!r}: no {name}"
        if cluster in grants:
            return None, f"cluster {cluster!r} is declared twice"
        kinds = getattr(permission, "kinds", None)
        if not isinstance(kinds, Mapping) or not kinds:
            return None, f"cluster {cluster!r}: no kinds"
        for kind, mode in kinds.items():
            if not _is_id(kind):
                return None, f"cluster {cluster!r}: a kind is not an id ({kind!r})"
            if mode != MODE_AUTO:
                return None, f"cluster {cluster!r}: kind {kind!r} has mode {mode!r}, not 'auto'"
        grants[cluster] = SystemGrant(
            permission.holder, MappingProxyType(dict(kinds)), permission.channel)
    return MappingProxyType(grants), None


def grant_declaration_issues(
    clients: Iterable[Any],
    descriptors: Mapping[str, CapabilityDescriptor],
    action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
    system_clusters: frozenset[str] = frozenset(),
) -> list[str]:
    """AC7 startup check: every ``clients.grants`` cluster is declared and
    every kind is one its actions route with (``action_kinds``, default
    ``registry_action_kinds``). One line per offending entry; modes are
    already validated by MK on read (unreadable -> ``{}``).

    A stored entry of a ``system_clusters`` cluster is inert (the gate never
    reads it) and so is no grant problem: it is skipped.

    A declared cluster with no kind in ``action_kinds`` (its actions route
    outside ``REGISTRY`` and this composition does not inject its kinds, as
    ``observer_control`` on MCP) cannot be judged here and is skipped: it can
    grant nothing in this composition, so it stays fail-closed."""
    if action_kinds is None:
        action_kinds = registry_action_kinds(descriptors)
    kinds = {
        cluster: frozenset(by_action.values())
        for cluster, by_action in action_kinds.items()
    }
    issues: list[str] = []
    for client in clients:
        for cluster, granted in sorted(client.grants.items()):
            if cluster in system_clusters:
                continue
            if cluster not in kinds:
                issues.append(f"{client.client_id}: cluster {cluster!r} is not declared")
                continue
            if not kinds[cluster]:
                continue
            for kind in sorted(granted):
                if kind not in kinds[cluster]:
                    issues.append(
                        f"{client.client_id}: kind {kind!r} is not an action kind of "
                        f"cluster {cluster!r}"
                    )
    return issues


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------


def _frozen(meta: Optional[Mapping[str, Any]]) -> Mapping[str, Any]:
    return MappingProxyType(dict(meta or {}))


@dataclass(frozen=True)
class GateDenial:
    """``status=denied``. ``client_type`` as the access gate reports it
    (``unknown`` before the client was read)."""

    reason: GateReason
    client_id: str
    client_type: str = "unknown"
    approval_mode: str = APPROVAL_NONE
    approval_outcome: str = OUTCOME_DENIED
    meta: Mapping[str, Any] = field(default_factory=lambda: _frozen(None))
    status: Literal["denied"] = "denied"


@dataclass(frozen=True)
class Precheck:
    """Identity + grant, read once; what ``authorize`` revalidates."""

    client_id: str
    client_type: str
    action: str
    capability_id: str
    cluster: str
    kind: str
    mode: str
    workspace_root: str
    channel: str


@dataclass(frozen=True)
class Permit:
    """``status=allow``: execute now, inside ``workspace_root`` with these
    (freshly read) limits."""

    client_id: str
    client_type: str
    action: str
    cluster: str
    kind: str
    mode: str
    workspace_root: str
    max_lines: int
    max_bytes: int
    approval_mode: str
    reason: Optional[GateReason] = None
    approval_outcome: str = OUTCOME_APPROVED
    status: Literal["allow"] = "allow"


@dataclass(frozen=True)
class GatePending:
    """``status=session_required`` (a read-session request now exists) or
    ``pending_confirmation`` (the caller stages the pending record)."""

    status: Literal["session_required", "pending_confirmation"]
    reason: GateReason
    client_id: str
    client_type: str
    action: str
    workspace_root: str
    max_lines: int
    max_bytes: int
    meta: Mapping[str, Any] = field(default_factory=lambda: _frozen(None))
    approval_mode: str = APPROVAL_WORKFLOW
    approval_outcome: str = OUTCOME_PENDING


@dataclass(frozen=True)
class PendingRef:
    """Re-entry of a staged pending write/move at operator approval: the hub
    record and the requester it must belong to."""

    request_id: str
    requester: str


@dataclass(frozen=True)
class SessionGrantRef:
    """Re-entry of an operator approving a read-session request."""

    client_id: str


@dataclass(frozen=True)
class PollRef:
    """``access_poll``: ``session:<cid>`` anchor or a hub request id."""

    requester: str
    request_id: str


AuthorizeTarget = Union[Precheck, PendingRef, SessionGrantRef, PollRef]
Decision = Union[Permit, GatePending, GateDenial]


class CapabilityGate:
    """The M2 capability gate. Holds no state of its own; every call reads MK
    and the approval stores fresh."""

    def __init__(
        self,
        store: "MKStore",
        session_store: "SQLiteSessionStore",
        pending_store: "SQLitePendingStore",
        descriptors: Mapping[str, CapabilityDescriptor],
        *,
        session_request_store: "SQLiteSessionRequestStore",
        session_manager: Optional[SessionManager] = None,
        action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> None:
        self._store = store
        self._session_store = session_store
        self._session_requests = session_request_store
        self._sessions = session_manager or SessionManager(session_store)
        self._pending = pending_store
        self._descriptors = MappingProxyType(dict(descriptors))
        self._by_action = _action_index(self._descriptors)
        # One action -> kind map for deciding and for projecting, so what a
        # client sees and what it may call can never be read off two maps.
        self._projection = CapabilityProjection(
            store, self._descriptors, action_kinds=action_kinds
        )

    @property
    def descriptors(self) -> Mapping[str, CapabilityDescriptor]:
        return self._descriptors

    @property
    def projection(self) -> "CapabilityProjection":
        return self._projection

    def resolve_capabilities(
        self, client_id: str, channel: str
    ) -> tuple[CapabilityDescriptor, ...]:
        """The client's projection on ``channel`` (``CapabilityProjection``)."""
        return self._projection.resolve_capabilities(client_id, channel)

    # -- precheck ----------------------------------------------------------

    def precheck(
        self, client_id: str, action: str, *, channel: str, endpoints: int = 1
    ) -> Union[Precheck, GateDenial]:
        """Identity and grant, in today's order (two-path guard, then
        ``unknown_action``, then the client). ``endpoints`` is how many paths
        the caller authorizes with; a two-path action asked over one is
        refused before anything is read."""
        decision, _ = self._check_snapshot(client_id, action, channel=channel, endpoints=endpoints)
        return decision

    def _check_snapshot(
        self, client_id: str, action: str, *, channel: str, endpoints: int
    ) -> tuple[Union[Precheck, GateDenial], Any]:
        """Keep lifecycle, workspace, grant and limits on one MK read per decision."""
        if action in TWO_PATH_ACTIONS and endpoints != 2:
            return GateDenial(GateReason.MOVE_REQUIRES_TWO_PATH_AUTHORIZATION, client_id), None
        desc = self._by_action.get(action)
        kind = (
            self._projection.action_kinds(desc.cluster).get(action)
            if desc is not None else None
        )
        if kind is None:
            return GateDenial(GateReason.UNKNOWN_ACTION, client_id), None
        client = self._store.get_client(client_id)
        denial = self._viability(client_id, client)
        if denial is not None:
            return denial, None
        # The one grant read: the system declaration for a system cluster,
        # else the client's stored grants (CapabilityProjection.granted).
        mode = self._projection.granted(client, desc.cluster, channel).get(kind)
        if mode not in _MODES:
            return GateDenial(GateReason.CLUSTER_NOT_GRANTED, client_id, client.client_type), None
        return Precheck(
            client_id=client_id, client_type=client.client_type, action=action,
            capability_id=desc.capability_id, cluster=desc.cluster, kind=kind,
            mode=mode, workspace_root=client.workspace_root, channel=channel,
        ), client

    @staticmethod
    def _active(client: Any) -> bool:
        return getattr(client, "status", None) == "active"

    def identity(self, client_id: str, *, active_only: bool = True) -> Any:
        """Identity only (no capability): the client row of an existing,
        occupied slot (active unless inspecting an administrative target), or a ``GateDenial`` (``unknown_client`` /
        ``unoccupied_slot``). For callers whose authorization is an MK authz
        flag rather than a capability grant (ops / worker-self gates, the MCP
        process identity, root-change operations); they read the flag from
        the returned snapshot."""
        client = self._store.get_client(client_id)
        if client is None or (active_only and not self._active(client)):
            return GateDenial(GateReason.UNKNOWN_CLIENT, client_id)
        if client.display_name is None:
            return GateDenial(GateReason.UNOCCUPIED_SLOT, client_id, client.client_type)
        return client

    @staticmethod
    def _viability(client_id: str, client: Any) -> Optional[GateDenial]:
        if not CapabilityGate._active(client):
            return GateDenial(GateReason.UNKNOWN_CLIENT, client_id)
        if client.display_name is None:
            return GateDenial(GateReason.UNOCCUPIED_SLOT, client_id, client.client_type)
        if client.workspace_root is None:
            return GateDenial(GateReason.NO_WORKSPACE_ASSIGNED, client_id, client.client_type)
        return None

    # -- authorize ---------------------------------------------------------

    def authorize(self, target: AuthorizeTarget) -> Decision:
        """The final authorization point; re-reads MK on every call."""
        if isinstance(target, Precheck):
            return self._authorize_call(target)
        if isinstance(target, PendingRef):
            return self._authorize_pending(target)
        if isinstance(target, SessionGrantRef):
            return self._authorize_session_grant(target)
        if isinstance(target, PollRef):
            return self._authorize_poll(target)
        raise TypeError(f"cannot authorize {type(target).__name__}")

    def _recheck(
        self, client_id: str, action: str, *, channel: str
    ) -> tuple[Union[Precheck, GateDenial], Any]:
        """A fresh precheck plus the client row it read (for limits)."""
        endpoints = 2 if action in TWO_PATH_ACTIONS else 1
        return self._check_snapshot(client_id, action, channel=channel, endpoints=endpoints)

    @staticmethod
    def _limits(client: Any) -> tuple[int, int]:
        return (
            client.max_lines if client.max_lines is not None else 0,
            client.max_bytes if client.max_bytes is not None else 0,
        )

    def _authorize_call(self, pre: Precheck) -> Decision:
        fresh, client = self._recheck(pre.client_id, pre.action, channel=pre.channel)
        if isinstance(fresh, GateDenial):
            return fresh  # revoked / vacated / unbound since the precheck (AC2a)
        if fresh.workspace_root != pre.workspace_root:
            return GateDenial(
                GateReason.REJECTED_WORKSPACE_CHANGE, pre.client_id, fresh.client_type)
        max_lines, max_bytes = self._limits(client)

        def permit(approval_mode: str, reason: Optional[GateReason] = None) -> Permit:
            return Permit(
                client_id=fresh.client_id, client_type=fresh.client_type,
                action=fresh.action, cluster=fresh.cluster, kind=fresh.kind,
                mode=fresh.mode, workspace_root=fresh.workspace_root,
                max_lines=max_lines, max_bytes=max_bytes,
                approval_mode=approval_mode, reason=reason,
            )

        def pending(status, reason: GateReason, meta=None) -> GatePending:
            return GatePending(
                status=status, reason=reason, client_id=fresh.client_id,
                client_type=fresh.client_type, action=fresh.action,
                workspace_root=fresh.workspace_root, max_lines=max_lines,
                max_bytes=max_bytes, meta=_frozen(meta),
            )

        if fresh.mode == MODE_AUTO:
            return permit(
                APPROVAL_AUTO,
                GateReason.WRITE_AUTO_APPROVED if fresh.kind == "write" else None,
            )
        if fresh.mode == MODE_CONFIRMATION:
            return pending("pending_confirmation", GateReason.WRITES_REQUIRE_CONFIRMATION)
        return self._session_gate(fresh, permit, pending)

    def _session_gate(self, pre: Precheck, permit, pending) -> Decision:
        """check_access step 2, verbatim: active session -> allow (refreshed);
        a denial within the grace window -> denied; else (re)create the
        session request -> session_required."""
        revision = self._session_store.get_current_root_revision()
        if self._sessions.check_session(pre.client_id, revision):
            self._sessions.refresh_session(pre.client_id)
            return permit(APPROVAL_SESSION)
        last_denial = self._session_requests.get_latest_denial(pre.client_id)
        if last_denial is not None:
            elapsed = (datetime.now(timezone.utc) - last_denial).total_seconds()
            if elapsed < SESSION_REQUEST_DENY_GRACE_SECONDS:
                return GateDenial(
                    GateReason.SESSION_REQUEST_RECENTLY_DENIED, pre.client_id,
                    pre.client_type, approval_mode=APPROVAL_WORKFLOW,
                    meta=_frozen({
                        "denied_at": last_denial.isoformat(),
                        "grace_seconds": SESSION_REQUEST_DENY_GRACE_SECONDS,
                        "retry_after_seconds": int(
                            SESSION_REQUEST_DENY_GRACE_SECONDS - elapsed),
                    }),
                )
            self._session_requests.delete(pre.client_id)
        request = self._session_requests.upsert(
            client_id=pre.client_id, source_ip="unknown",
            scopes=["read"], reason="read operation",
        )
        return pending(
            "session_required", GateReason.NO_ACTIVE_SESSION_PENDING_APPROVAL,
            {"request_created": True, "requested_at": request.requested_at.isoformat()},
        )

    def _approved(self, fresh: Precheck, client: Any) -> Permit:
        max_lines, max_bytes = self._limits(client)
        return Permit(
            client_id=fresh.client_id, client_type=fresh.client_type,
            action=fresh.action, cluster=fresh.cluster, kind=fresh.kind,
            mode=fresh.mode, workspace_root=fresh.workspace_root,
            max_lines=max_lines, max_bytes=max_bytes,
            approval_mode=APPROVAL_WORKFLOW,
        )

    def _authorize_pending(self, ref: PendingRef) -> Decision:
        """Operator approval of a staged write/move: the record must belong to
        the requester, and the requester must still hold a grant for the
        record's own action. The hub's root drift-gate stays where it is."""
        record = self._pending.get(ref.request_id)
        if record is None or record.client_id != ref.requester:
            return GateDenial(GateReason.OWNERSHIP_VIOLATION, ref.requester)
        fresh, client = self._recheck(record.client_id, record.action, channel="approval")
        if isinstance(fresh, GateDenial):
            return fresh
        return self._approved(fresh, client)

    def _authorize_session_grant(self, ref: SessionGrantRef) -> Decision:
        """Operator approval of a read-session request: the client must still
        be viable and hold a read grant."""
        fresh, client = self._recheck(ref.client_id, "read", channel="approval")
        if isinstance(fresh, GateDenial):
            return fresh
        return self._approved(fresh, client)

    def _authorize_poll(self, ref: PollRef) -> Decision:
        """``access_poll`` (special, no kind of its own): ownership first --
        foreign and unknown collapse to one answer (anti-IDOR) -- then the
        current grant of the polled request's ORIGINATING action."""
        if ref.request_id.startswith(SESSION_ANCHOR_PREFIX):
            owner = ref.request_id[len(SESSION_ANCHOR_PREFIX):]
            action = "read"
        else:
            record = self._pending.get(ref.request_id)
            owner = record.client_id if record is not None else None
            action = record.action if record is not None else None
        if owner != ref.requester or action is None:
            return GateDenial(GateReason.OWNERSHIP_VIOLATION, ref.requester)
        fresh, client = self._recheck(ref.requester, action, channel="poll")
        if isinstance(fresh, GateDenial):
            return fresh
        return self._approved(fresh, client)

    # -- composition -------------------------------------------------------

    def grant_vocabulary(self) -> dict[str, Any]:
        """What an operator can grant (concept D2/D5): every declared cluster
        with the action kinds its actions route with, and the grant modes --
        the same declarations ``precheck`` decides against, so an ops surface
        renders and validates exactly the grantable pairs. A system cluster is
        policy, not grantable, and is omitted; with an unreadable system
        declaration nothing is grantable."""
        projection = self._projection
        return {
            "clusters": {
                cluster: tuple(sorted(projection.declared_kinds(cluster)))
                for cluster in projection.grantable_clusters()
            },
            "modes": GRANT_MODES,
        }

    def grant_issues(self) -> list[str]:
        """AC7 over every client row (see ``grant_declaration_issues``)."""
        return grant_declaration_issues(
            self._store.list_clients(), self._descriptors,
            self._projection.kind_map(), self._projection.system_clusters(),
        )

    @property
    def system_policy_available(self) -> bool:
        """Whether the store's system-permission declaration was readable
        (False: every capability is denied, fail closed)."""
        return self._projection.system_grants is not None

    @property
    def system_policy_reason(self) -> Optional[str]:
        """Why the declaration is unavailable (the failed check); ``None``
        when it is available."""
        return self._projection.system_policy_reason


class CapabilityProjection:
    """What a client may SEE per channel (BL-165 D3) -- the one projection
    input of every channel (MCP registration at spawn, the Worker bundle per
    task).

    A pure read over the MK store and the catalog descriptors: it re-reads the
    client on every call (no cache) and decides no call -- a tool it projects
    is still gated by ``precheck`` / ``authorize``, and one it omits is still
    refused there (``cluster_not_granted``). Viability is the gate's own
    (``CapabilityGate._viability``): an unknown, inactive, unoccupied or rootless client
    projects nothing.

    Projection rule (frozen, PL 2026-10-02): a tool is projected on a channel
    it declares when at least one of its actions has a grant for that action's
    kind; a ``special`` tool (no actions: ``access_poll``) when the client
    holds any grant in the tool's cluster. "Grant" is ``granted``: for a
    system cluster the MK declaration (holder + channel), never the stored
    entry; with an unreadable declaration nothing.
    """

    def __init__(
        self,
        store: "MKStore",
        descriptors: Mapping[str, CapabilityDescriptor],
        *,
        action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
    ) -> None:
        self._store = store
        self._descriptors = MappingProxyType(dict(descriptors))
        kinds = registry_action_kinds(self._descriptors) if action_kinds is None else action_kinds
        self._kinds = MappingProxyType(
            {cluster: MappingProxyType(dict(by_action)) for cluster, by_action in kinds.items()}
        )
        # Read once from the store this projection holds; the declaration is
        # code (immutable), so there is nothing to re-read per call.
        self._system, self._system_reason = read_system_grants(store)

    @property
    def system_grants(self) -> Optional[Mapping[str, SystemGrant]]:
        """``{cluster: SystemGrant}``; ``None`` when unreadable (fail closed)."""
        return self._system

    @property
    def system_policy_reason(self) -> Optional[str]:
        """The failed check when ``system_grants`` is ``None``, else ``None``."""
        return self._system_reason

    def system_clusters(self) -> frozenset[str]:
        """The system clusters (empty when the declaration is unreadable)."""
        return frozenset(self._system or ())

    def grantable_clusters(self) -> tuple[str, ...]:
        """The declared clusters an operator may grant, sorted: every one but
        a system cluster; none when the system declaration is unreadable."""
        if self._system is None:
            return ()
        return tuple(c for c in self.clusters() if c not in self._system)

    def granted(self, client: Any, cluster: str, channel: str) -> Mapping[str, str]:
        """``{kind: mode}`` the viable ``client`` holds in ``cluster`` on
        ``channel``: for a system cluster its declared kinds iff ``client`` is
        the holder and ``channel`` the declared channel (else nothing), with
        ``client.grants`` never read; for any other cluster the stored grants.
        Nothing at all when the system declaration is unreadable."""
        if self._system is None:
            return _NOTHING_GRANTED
        system = self._system.get(cluster)
        if system is not None:
            if client.client_id == system.holder and channel == system.channel:
                return system.kinds
            return _NOTHING_GRANTED
        return client.grants.get(cluster, _NOTHING_GRANTED)

    def kind_map(self) -> Mapping[str, Mapping[str, str]]:
        """``action_kinds[cluster] = {action: kind}`` for every cluster."""
        return self._kinds

    def clusters(self) -> tuple[str, ...]:
        """The declared clusters, sorted."""
        return tuple(sorted(self._kinds))

    def action_kinds(self, cluster: str) -> Mapping[str, str]:
        """``{action: kind}`` of ``cluster`` (empty for an undeclared one)."""
        return self._kinds.get(cluster, MappingProxyType({}))

    def declared_kinds(self, cluster: str) -> frozenset[str]:
        """The grantable kinds of ``cluster``: the value set of its map."""
        return frozenset(self.action_kinds(cluster).values())

    def resolve_capabilities(
        self, client_id: str, channel: str
    ) -> tuple[CapabilityDescriptor, ...]:
        """The descriptors ``client_id`` may see on ``channel``, in catalog
        order, from the client's grants as they are now."""
        client = self._store.get_client(client_id)
        if CapabilityGate._viability(client_id, client) is not None:
            return ()
        projected: list[CapabilityDescriptor] = []
        for desc in self._descriptors.values():
            if channel not in desc.channels:
                continue
            granted = self.granted(client, desc.cluster, channel)
            if desc.special:
                visible = any(mode in _MODES for mode in granted.values())
            else:
                kinds = self.action_kinds(desc.cluster)
                visible = any(
                    granted.get(kinds[action]) in _MODES
                    for action in desc.actions if action in kinds
                )
            if visible:
                projected.append(desc)
        return tuple(projected)


def compose_capability_gate(
    *,
    store: "MKStore",
    session_store: "SQLiteSessionStore",
    session_request_store: "SQLiteSessionRequestStore",
    pending_store: "SQLitePendingStore",
    manifest: Mapping[str, Any],
    session_manager: Optional[SessionManager] = None,
    action_kinds: Optional[Mapping[str, Mapping[str, str]]] = None,
) -> CapabilityGate:
    """Build the gate at a composition root and run the AC7 startup check
    once: undeclared clusters/kinds are listed in ONE non-fatal warning (they
    are already fail-closed, since a grant for an undeclared pair is never
    looked up). A check that cannot run is itself one warning, never a crash.
    ``action_kinds`` defaults to ``registry_action_kinds`` over the manifest's
    descriptors; a cluster whose actions route elsewhere passes its own map."""
    gate = CapabilityGate(
        store, session_store, pending_store, descriptors_from_manifest(manifest),
        session_request_store=session_request_store, session_manager=session_manager,
        action_kinds=action_kinds,
    )
    if not gate.system_policy_available:
        logger.warning(
            "capability gate: the store's system-permission declaration is "
            "unreadable (%s); every capability is denied (fail closed)",
            gate.system_policy_reason,
        )
    try:
        issues = gate.grant_issues()
    except Exception as e:  # noqa: BLE001 - diagnostic only, never fatal
        logger.warning("capability gate: grant declaration check unavailable: %s", e)
        return gate
    if issues:
        logger.warning(
            "capability gate: %d grant(s) name undeclared clusters/kinds "
            "(treated as not granted): %s", len(issues), "; ".join(issues),
        )
    return gate
