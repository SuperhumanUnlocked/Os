# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTOs — Sessions and Pending Surface"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Dtos.Ui.Sessions"
# FilePath: "Gepetto/EC/file_service/dtos/ui/sessions.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the S1 sessions/pending surface (BL-051 AP-3).
#   Field shapes derived from today's M² endpoint responses:
#   PendingRequestDTO mirrors ConfirmationHub.get_pending_requests()
#   (Gepetto/M2/flow/confirmation_hub.py); ActiveSessionDTO mirrors
#   SessionData.to_dict() (Gepetto/M2/identity/stores/session_store.py).
#   The endpoint routers physically live in M² but are mounted on S1
#   (http_adapter.py); DTO ownership stays in S1 per Concept §AP-3.
#   Purely structural at AP-3 — not yet consumed by endpoints.
# Version: "0.1.0"
# DocID: "bl051-ap3-dto-sessions-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""S1 UI DTOs covering the sessions and pending-request surfaces."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict


class PendingRequestDTO(BaseModel):
    """UI projection of a single pending write/append/edit/delete request.

    Mirrors the dict shape produced by
    ``ConfirmationHub.get_pending_requests`` and ``ConfirmationHub.get_request``.
    Carries metadata only — payload content is never exposed via the Ops
    surface (governance principle: preview is sufficient, full content
    requires confirmation flow).

    Datetimes are ISO-8601 strings to match today's wire format
    (``datetime.isoformat()`` server-side). A future AP may upgrade to
    ``datetime`` types with strict serialization; out of scope for AP-3.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "request_id": "req_8f3a2c91d4e5",
                    "status": "pending",
                    "client_id": "external_1",
                    "action": "write",
                    "path": "workspace/notes/draft.md",
                    "created_at": "2026-05-03T14:22:11.482000+00:00",
                    "expires_at": "2026-05-03T14:32:11.482000+00:00",
                    "preview": "# Draft\n\nFirst paragraph of the new note...",
                },
                {
                    "request_id": "req_a1b2c3d4e5f6",
                    "status": "pending",
                    "client_id": "external_2",
                    "action": "delete",
                    "path": "workspace/old/obsolete.txt",
                    "created_at": "2026-05-03T14:25:03.119000+00:00",
                    "expires_at": "2026-05-03T14:35:03.119000+00:00",
                    "preview": None,
                },
            ]
        }
    )

    request_id: str
    status: str
    client_id: str
    action: str
    path: str
    created_at: str
    expires_at: str
    preview: Optional[str]


class ActiveSessionDTO(BaseModel):
    """UI projection of a single active session.

    Mirrors the dict shape produced by ``SessionData.to_dict``
    (``Gepetto/M2/identity/stores/session_store.py``).

    ``workspace_root_revision`` ties the session to the workspace-root
    revision under which it was created — the basis for invalidation on
    root changes (see BL-051 §2.5). ``status`` is the legacy SessionStore
    enum (``active`` / ``expired`` / ``terminated``); a list endpoint
    typically returns only ``active`` rows but the field is preserved
    on the DTO for forward-compat.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "session_id": "sess_8f3a2c91d4e5",
                    "client_id": "external_1",
                    "workspace_root_revision": 7,
                    "started_at": "2026-05-03T13:18:42.001000+00:00",
                    "last_activity": "2026-05-03T14:22:11.482000+00:00",
                    "expires_at": "2026-05-03T15:18:42.001000+00:00",
                    "status": "active",
                }
            ]
        }
    )

    session_id: str
    client_id: str
    workspace_root_revision: int
    started_at: str
    last_activity: str
    expires_at: str
    status: str


# ============================================
# BL-05Y AP-2b-ii — Response wrapper DTOs for /ops/pending/* endpoints
# ============================================
#
# Top-level wrappers (4): used as ``response_model`` on the four
# ops_pending endpoints so OpenAPI exposes typed schemas and the
# AP-4 discipline hook can verify ``response_model`` membership in
# ``Gepetto.EC.file_service.dtos.ui.*``.
#
# Item DTO (1): :class:`PendingRequestDetailDTO` is a separate item
# DTO for the Detail endpoint, which returns more fields than the
# List endpoint (see ConfirmationHub.get_request vs
# get_pending_requests). The List form is :class:`PendingRequestDTO`
# (defined above).
#
# Drift against Concept v2.0 §3.2: AP-2b-ii produces 5 DTO classes
# instead of the planned 4. The Detail-vs-List split was not visible
# until IST-Verification (Step 0 of AP-2b-ii). Approve/Reject inner
# ``status`` values are domain-specific ("executed", "rejected")
# rather than the generic "success" assumed in Concept §3.2.
#
# All five DTOs use ``extra="forbid"`` for Domain-zu-DTO drift
# protection (ChatGPT Pass-3 P1).


class PendingRequestDetailDTO(BaseModel):
    """UI projection of a single pending request — DETAIL form.

    Mirrors ``ConfirmationHub.get_request()`` (different shape than
    ``get_pending_requests()``; see :class:`PendingRequestDTO` for
    the List form). Detail form has hash + bytes fields for forensic
    traceability; no ``preview`` field by IST.
    """

    model_config = ConfigDict(extra="forbid")

    request_id: str
    # Domain status from ConfirmationHub (e.g. "pending", "executed",
    # "rejected"). Intentionally not narrowed to a Literal: the Detail
    # endpoint returns the request regardless of state, so any
    # ConfirmationHub status value is valid here.
    status: str
    client_id: str
    action: str
    path: str
    payload_hash: str
    target_pre_hash: Optional[str]
    created_at: str
    expires_at: str
    payload_bytes: int


class PendingListResponse(BaseModel):
    """Response shape for GET /ops/pending.

    The ``count`` field mirrors ``len(pending_requests)`` and is
    preserved from the IST hand-built dict shape (existing HTTP tests
    assert it explicitly).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    count: int
    pending_requests: List[PendingRequestDTO]


class PendingDetailResponse(BaseModel):
    """Response shape for GET /ops/pending/{request_id}."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    request: PendingRequestDetailDTO


class PendingApproveResponse(BaseModel):
    """Response shape for POST /ops/pending/{request_id}/approve.

    Inner ``status`` is the domain-specific ``"executed"`` rather
    than the generic ``"success"`` (matches IST and existing HTTP
    tests).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["executed"]
    request_id: str
    correlation_id: str
    message: str


class PendingRejectResponse(BaseModel):
    """Response shape for POST /ops/pending/{request_id}/reject.

    Inner ``status`` is the domain-specific ``"rejected"`` rather
    than the generic ``"success"`` (matches IST and existing HTTP
    tests).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["rejected"]
    request_id: str
    correlation_id: str
    message: str


# ============================================
# BL-05Y AP-2b-iii — Response wrapper DTOs for /ops/sessions/* endpoints
# ============================================
#
# Top-level wrappers (5): used as response_model on the five
# ops_sessions endpoints.
#
# Item DTO (1): SessionRequestDTO is necessary because
# SessionRequest.to_dict() (M2/identity/stores/session_request_store.py)
# has different fields than PendingRequestDTO (write-confirmation
# domain in M2/flow/confirmation_hub.py). Different domain, separate
# DTO.
#
# Request DTO (1): SessionRequestActionRequest typing the body of
# approve+deny (today: req: dict untyped — OQ-A β from Concept §A.4).
# Note: The endpoint signatures keep ``req: dict`` and use
# ``model_validate`` internally, to preserve the wire-stable 400 error
# response shape (Pass-3 P2 explicit choice).
#
# Drift against Concept v2.0 §3.2: AP-2b-iii produces 7 DTOs instead
# of the planned 6 (SessionRequestDTO is new). Action-endpoint inner
# status is "ok" rather than "success" (matches IST, drift D-η).
# Approve returns nested ActiveSessionDTO instead of session_id
# (drift D-ε); deny returns only denied:bool (drift D-ζ).
#
# All seven DTOs use extra="forbid".


class SessionRequestDTO(BaseModel):
    """UI projection of a single pending session request.

    Mirrors ``SessionRequest.to_dict()`` in
    ``Gepetto/M2/identity/stores/session_request_store.py``.
    Domain != PendingRequestDTO (write-confirmation).

    ``source_ip`` and ``reason`` are non-nullable per IST (verified
    Pass-3 P3): SessionRequest dataclass declares them as str without
    Optional, with reason carrying a default value.
    """

    model_config = ConfigDict(extra="forbid")

    client_id: str
    requested_at: str  # ISO-8601
    source_ip: str
    scopes: List[str]
    reason: str
    # Domain status from SessionRequestStore. Intentionally not
    # narrowed: store may return non-pending rows in future.
    status: str


class SessionsListResponse(BaseModel):
    """Response shape for GET /ops/sessions/list.

    No ``count`` field by IST (asymmetry to /requests-endpoint
    in the same file).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    sessions: List[ActiveSessionDTO]


class SessionRevokeResponse(BaseModel):
    """Response shape for POST /ops/sessions/revoke.

    Inner ``status`` is the domain-specific ``"ok"`` rather than
    the generic ``"success"`` (matches IST, drift D-η). Single-client
    by IST (drift D-β: §3.2 had revoked_session_ids: list[str]).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    revoked: bool


class SessionRequestsListResponse(BaseModel):
    """Response shape for GET /ops/sessions/requests.

    Has ``count`` field per IST.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["success"]
    count: int
    requests: List[SessionRequestDTO]


class SessionRequestApproveResponse(BaseModel):
    """Response shape for POST /ops/sessions/requests/approve.

    Inner ``status`` is ``"ok"`` per IST (drift D-η). Returns
    nested ``session: ActiveSessionDTO | None`` rather than
    ``session_id: str`` (drift D-ε against §3.2). ``approved`` is
    hardcoded True in the endpoint (denial path uses 404 with
    JSONResponse, not this DTO).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    approved: Literal[True]
    client_id: str
    session: Optional[ActiveSessionDTO]


class SessionRequestDenyResponse(BaseModel):
    """Response shape for POST /ops/sessions/requests/deny.

    Inner ``status`` is ``"ok"`` per IST (drift D-η). Drift D-ζ:
    only ``denied: bool``, no request_id-Echo (§3.2 had request_id: str).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    denied: bool


class SessionRequestActionRequest(BaseModel):
    """Shared request body for approve+deny (OQ-A β).

    Today: ``req: dict`` untyped at the endpoint. Validated via
    ``model_validate`` internally — endpoint signature keeps ``dict``
    to preserve wire-stable 400 error shape (Pass-3 P2).
    """

    model_config = ConfigDict(extra="forbid")

    target_client_id: str
