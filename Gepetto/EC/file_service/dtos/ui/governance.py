"""UI-facing DTOs for the S1 governance surface: the Ops UI client projection
and the workspace-root change preview.
"""

from datetime import timedelta
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, computed_field, model_validator


def session_ttl_text(validity: timedelta) -> str:
    """Human-readable session validity for ``GovernanceClientListResponse``.

    Whole minutes, largest unit first: ``4 hours``, ``1 hour 30 minutes``,
    ``45 minutes``. The value is whatever the caller passes -- the endpoint
    hands in the issuing ``SessionManager.timeout_delta``, so the UI never
    states a validity of its own.
    """
    hours, minutes = divmod(int(validity.total_seconds()) // 60, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'' if hours == 1 else 's'}")
    if minutes or not parts:
        parts.append(f"{minutes} minute{'' if minutes == 1 else 's'}")
    return " ".join(parts)


class GovernanceClientDTO(BaseModel):
    """Curated UI projection of an MK Governance client.

    Trust + boundary fields only — runtime/profile fields belong to the
    EC Registry surface and are exposed via S2 DTOs (RuntimeProfileDTO,
    ClientRuntimeStatusDTO).

    `is_bound` is derived from `display_name` (not a DB column): a slot
    is bound when an operator has assigned a display name to it. The
    derivation lives in the DTO so it appears in `model_dump()` /
    serialized JSON without a separate computation step at the call site.

    `visible_in_ui` is mirrored from the DB ``clients.visible_in_ui``
    column. It is orthogonal to ``is_bound``: a slot can be bound
    (carries a display name) yet hidden from the governance UI because
    it is a system client (e.g. ``internal_0`` Gepetto UI). The UI
    filters with ``is_bound && visible_in_ui``.

    ``grants`` is the client's capability grants:
    ``{cluster: {kind: mode}}``, mode one of ``auto`` / ``session`` /
    ``confirmation``. An absent cluster or kind means "not granted". What can
    be granted at all is the list response's ``grant_vocabulary``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "client_id": "external_1",
                    "display_name": "Claude",
                    "client_type": "external",
                    "is_bound": True,
                    "visible_in_ui": True,
                    "grants": {"file_access": {"read": "auto", "write": "auto"}},
                    "workspace_root": "d:\\",
                },
                {
                    "client_id": "external_2",
                    "display_name": "ChatGPT",
                    "client_type": "external",
                    "is_bound": True,
                    "visible_in_ui": True,
                    "grants": {"file_access": {"read": "auto", "write": "auto"}},
                    "workspace_root": "d:\\",
                },
                {
                    "client_id": "external_3",
                    "display_name": "Grok",
                    "client_type": "external",
                    "is_bound": True,
                    "visible_in_ui": True,
                    "grants": {
                        "file_access": {"read": "session", "write": "confirmation"}
                    },
                    "workspace_root": "d:\\",
                },
            ]
        }
    )

    client_id: str
    display_name: Optional[str]
    client_type: str
    visible_in_ui: bool
    grants: Dict[str, Dict[str, str]]
    workspace_root: Optional[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_bound(self) -> bool:
        return self.display_name is not None


class WorkspaceRootChangePreviewDTO(BaseModel):
    """Response shape for POST /ops/clients/{slot_id}/workspace_root/preview.

    Returned before the operator commits a per-client workspace-root
    change. Exposes exactly the side-effects the UI must surface across
    the three orthogonal pending-state stores affected by a root change:

    1. ``affected_session_ids`` — active sessions in ``SessionStore``
       (one row per client_id; list will hold 0 or 1 entry for a
       per-client preview).
    2. ``would_invalidate_session_request`` — flag for pending
       read-session-approval requests in ``SQLiteSessionRequestStore``
       (PRIMARY KEY client_id; structurally 0..1 per slot, hence a
       boolean rather than an ID list).
    3. ``affected_pending_request_ids`` — pending write-confirmation
       requests in ``ConfirmationHub`` SQLite-backed pending store
       (0..N per slot; rejected on apply with reason
       ``rejected_workspace_change``).

    Preview is **advisory**. Apply recomputes affected sessions and
    pending requests at commit time — no snapshot token is exchanged
    between preview and apply. Operator-side UI should treat preview
    as informative, not contractual.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "current_root": "D:\\Lab",
                    "proposed_root": "D:\\Projects\\Gepetto",
                    "would_invalidate_active_session": True,
                    "affected_session_ids": ["sess_8f3a2c91"],
                    "would_invalidate_session_request": True,
                    "would_invalidate_pending_writes": True,
                    "affected_pending_request_ids": ["req_a1b2c3", "req_d4e5f6"],
                },
                {
                    "current_root": "D:\\Lab",
                    "proposed_root": "D:\\Lab",
                    "would_invalidate_active_session": False,
                    "affected_session_ids": [],
                    "would_invalidate_session_request": False,
                    "would_invalidate_pending_writes": False,
                    "affected_pending_request_ids": [],
                },
            ]
        }
    )

    current_root: Optional[str]
    proposed_root: str
    would_invalidate_active_session: bool
    affected_session_ids: List[str]
    would_invalidate_session_request: bool
    would_invalidate_pending_writes: bool
    affected_pending_request_ids: List[str]


# Every DTO below uses ``extra="forbid"`` to fail loud on Domain->DTO drift.


class GrantVocabularyDTO(BaseModel):
    """What an operator can grant (concept D2/D5), from the capability gate's
    declarations: every declared cluster with its action kinds, and the grant
    modes in display order. The UI renders one group per cluster and one mode
    selector per kind from this alone, so a newly declared cluster appears
    without a UI change."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "clusters": {"file_access": ["read", "write"]},
                    "modes": ["auto", "session", "confirmation"],
                }
            ]
        },
    )

    clusters: Dict[str, List[str]]
    modes: List[str]


class SystemPermissionDTO(BaseModel):
    """One system-managed cluster as the capability gate holds it from the MK
    declaration (``system_permissions``): its one holder, its kinds with
    their modes (``{kind: mode}``, always ``auto``; for ``observer_control``
    each kind is the action of the same name) and the one channel it is
    exercised on. Policy, not a grant: no Governance path changes it."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "cluster": "observer_control",
                    "holder": "internal_0",
                    "channel": "http",
                    "kinds": {"configure_schedule": "auto", "request_scan": "auto"},
                }
            ]
        },
    )

    cluster: str
    holder: str
    channel: str
    kinds: Dict[str, str]


class SystemPolicyDTO(BaseModel):
    """The system policy state of the capability gate (BL-194 B0-3), served
    read only on GET /ops/clients: ``available`` -- the MK declaration was
    readable; ``reason`` -- the failed check when it was not (the text the
    gate logs at composition), else ``None``; ``permissions`` -- the
    system-managed clusters in effect. Fail closed: unavailable means every
    capability is denied and no permission is in effect, so ``permissions``
    is then empty and ``reason`` is set."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "available": True,
                    "reason": None,
                    "permissions": [SystemPermissionDTO.model_config["json_schema_extra"]["examples"][0]],
                },
                {
                    "available": False,
                    "reason": "the declaration declares no system permission",
                    "permissions": [],
                },
            ]
        },
    )

    available: bool
    reason: Optional[str]
    permissions: List[SystemPermissionDTO]

    @model_validator(mode="after")
    def _fail_closed(self) -> "SystemPolicyDTO":
        if self.available and self.reason is not None:
            raise ValueError("an available system policy carries no reason")
        if not self.available and (not self.reason or self.permissions):
            raise ValueError("an unavailable system policy names its reason and no permission")
        return self


class GrantChangeEcho(BaseModel):
    """Echo of one grant change: the pair, and the mode set (``None`` on a
    revoke)."""

    model_config = ConfigDict(extra="forbid")

    cluster: str
    kind: str
    mode: Optional[str] = None


class WorkspaceRootChangeResult(BaseModel):
    """Per-client workspace_root change result.

    Mirrors the dict shape returned by
    ``AccessService.apply_workspace_root_change_for_client``. See that
    method's docstring for field-by-field semantics.

    Inner ``status`` is ``"ok"`` for an applied change and ``"noop"``
    for an idempotent call (``new_root == client.workspace_root``).
    The outer HTTP-level ``status: "success"`` lives on the wrapping
    :class:`WorkspaceRootChangeResponse`.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "noop"]
    slot_id: str
    old_root: Optional[str]
    new_root: str
    pending_writes_rejected: int
    session_requests_cleared: int
    sessions_revoked: int
    correlation_id: Optional[str]


class GovernanceClientListResponse(BaseModel):
    """Response shape for GET /ops/clients: every slot plus the grant
    vocabulary the UI renders the per-cluster groups from.

    ``session_ttl`` is how long an operator-approved session stays valid,
    human-readable (``session_ttl_text``), read from the SessionManager that
    issues the sessions. The UI interpolates it into the grant-mode
    explanation and never states a validity of its own.

    ``system_policy`` (BL-194 B0-3) is the gate's system policy state and the
    system-managed clusters it holds (``SystemPolicyDTO``); the UI shows it
    read only and never states a declaration of its own."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    clients: List[GovernanceClientDTO]
    grant_vocabulary: GrantVocabularyDTO
    session_ttl: str
    system_policy: SystemPolicyDTO


class GovernanceGrantUpdateResponse(BaseModel):
    """Response shape for PUT /ops/clients/{slot_id}/grants (one grant set).

    ``grants`` is the slot's full grant map after the change.
    ``pending_remaining_manual``: the count of that client's still-pending
    write requests when a ``write`` kind is set to ``auto``. A grant change is
    a birth-gate change and never touches those rows (they stay manual; the
    new mode applies to new requests only) -- the count tells the operator so.
    ``None`` for every other change.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    slot_id: str
    updated: GrantChangeEcho
    grants: Dict[str, Dict[str, str]]
    pending_remaining_manual: Optional[int] = None


class GovernanceGrantRevokeResponse(BaseModel):
    """Response shape for DELETE /ops/clients/{slot_id}/grants/{cluster}/{kind}.

    ``revoked`` is ``False`` when the pair was not granted (idempotent: no
    write, no audit stamp); ``grants`` is the slot's grant map afterwards.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    slot_id: str
    updated: GrantChangeEcho
    revoked: bool
    grants: Dict[str, Dict[str, str]]


class WorkspaceRootChangeResponse(BaseModel):
    """Response shape for PUT /ops/clients/{slot_id}/workspace_root."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    slot_id: str
    result: WorkspaceRootChangeResult


class WorkspaceRootChangePreviewResponse(BaseModel):
    """Response shape for POST /ops/clients/{slot_id}/workspace_root/preview."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    slot_id: str
    preview: WorkspaceRootChangePreviewDTO
