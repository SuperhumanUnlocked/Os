# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTOs — Governance Surface"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Dtos.Ui.Governance"
# FilePath: "Gepetto/EC/file_service/dtos/ui/governance.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the S1 governance surface (BL-051 AP-3).
#   GovernanceClientDTO is the curated projection of MK Governance client
#   state for the Ops UI; WorkspaceRootChangePreviewDTO is the response
#   shape of POST /ops/clients/{slot_id}/workspace_root/preview.
#   Purely structural at AP-3 — not yet consumed by endpoints.
# Version: "0.1.0"
# DocID: "bl051-ap3-dto-governance-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""S1 UI DTOs covering the governance surface (clients + workspace root)."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, computed_field


class GovernanceClientDTO(BaseModel):
    """Curated UI projection of an MK Governance client.

    Field set follows BL-051 Concept §AP-3. Trust + boundary fields only —
    runtime/profile fields belong to the EC Registry surface and are
    exposed via S2 DTOs (RuntimeProfileDTO, ClientRuntimeStatusDTO).

    `is_bound` is derived from `display_name` (not a DB column): a slot
    is bound when an operator has assigned a display name to it. The
    derivation lives in the DTO so it appears in `model_dump()` /
    serialized JSON without a separate computation step at the call site.

    `visible_in_ui` (BL-051 AP-10.5b G3) is mirrored from the DB
    ``clients.visible_in_ui`` column. It is orthogonal to ``is_bound``:
    a slot can be bound (carries a display name) yet hidden from the
    governance UI because it is a system client (e.g. ``internal_0``
    Gepetto UI) or a placeholder (e.g. ``external_2`` ChatGPT not yet
    activated). The UI filters with ``is_bound && visible_in_ui``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "client_id": "external_1",
                    "display_name": "Claude (MCP)",
                    "client_type": "external",
                    "is_bound": True,
                    "visible_in_ui": True,
                    "read_auto_approve": True,
                    "write_auto_approve": False,
                    "workspace_root": "D:\\Lab",
                },
                {
                    "client_id": "external_3",
                    "display_name": None,
                    "client_type": "external",
                    "is_bound": False,
                    "visible_in_ui": True,
                    "read_auto_approve": False,
                    "write_auto_approve": False,
                    "workspace_root": None,
                },
            ]
        }
    )

    client_id: str
    display_name: Optional[str]
    client_type: str
    visible_in_ui: bool
    read_auto_approve: bool
    write_auto_approve: bool
    workspace_root: Optional[str]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def is_bound(self) -> bool:
        """A slot is considered bound when it carries a display name."""
        return self.display_name is not None


class WorkspaceRootChangePreviewDTO(BaseModel):
    """Response shape for POST /ops/clients/{slot_id}/workspace_root/preview.

    Returned before the operator commits a per-client workspace-root
    change. Exposes exactly the side-effects the UI must surface across
    the three orthogonal pending-state stores affected by a root change
    (per BL-051 §2.5 workflow rules — Gemini Pass-1 #4 patch, AP-6
    extension):

    1. ``affected_session_ids`` — active sessions in ``SessionStore``
       (one row per client_id; list will hold 0 or 1 entry for a
       per-client preview).
    2. ``would_invalidate_session_request`` — flag for pending
       read-session-approval requests in ``SQLiteSessionRequestStore``
       (PRIMARY KEY client_id; structurally 0..1 per slot, hence a
       boolean rather than an ID list).
    3. ``affected_pending_request_ids`` — pending write-confirmation
       requests in ``ConfirmationHub`` JSONL (0..N per slot; rejected
       on apply with reason ``rejected_workspace_change``).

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


# ============================================
# BL-05Y AP-2b-i — Response wrapper DTOs for /ops/clients/* endpoints
# ============================================
#
# Top-level wrappers (4): used as ``response_model`` on the four
# ops_clients endpoints so OpenAPI exposes typed schemas and the
# AP-4 discipline hook can verify ``response_model`` membership in
# ``Gepetto.EC.file_service.dtos.ui.*``.
#
# Inner helpers (2): ``GovernanceClientUpdateEcho`` and
# ``WorkspaceRootChangeResult`` are component types of the wrappers;
# they exist so verschachtelte JSON-Strukturen typisiert sind statt
# als anonyme dicts. Not part of the AP-4 allowlist (only top-level
# wrappers are checked).
#
# All six DTOs use ``extra="forbid"`` to fail loud on Domain-zu-DTO-
# Drift: if the underlying source dict (e.g.
# ``apply_workspace_root_change_for_client``'s return) gains a field
# that is not modelled here, ``Model(**source)`` raises rather than
# silently dropping or echoing it.


class GovernanceClientUpdateEcho(BaseModel):
    """Echo of the fields applied by PUT /ops/clients/{slot_id}.

    Mirrors the request payload (`UpdateClientSettingsRequest`) — both
    fields optional, both always present in the response (None when
    not supplied). The endpoint enforces ``at least one not None``
    via a 400 before reaching this echo.
    """

    model_config = ConfigDict(extra="forbid")

    read_auto_approve: Optional[bool] = None
    write_auto_approve: Optional[bool] = None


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
    """Response shape for GET /ops/clients."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    clients: List[GovernanceClientDTO]


class GovernanceClientUpdateResponse(BaseModel):
    """Response shape for PUT /ops/clients/{slot_id}."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    slot_id: str
    updated: GovernanceClientUpdateEcho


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
