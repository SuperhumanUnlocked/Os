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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   UI-facing DTOs for the S1 sessions/pending surface.
#   Field shapes derived from M² endpoint responses:
#   PendingRequestDTO mirrors ConfirmationHub.get_pending_requests()
#   (write/append/edit/delete plus the two-endpoint move)
#   (Gepetto/M2/flow/confirmation_hub.py); ActiveSessionDTO mirrors
#   SessionData.to_dict() (Gepetto/M2/identity/stores/session_store.py).
#   The endpoint routers physically live in M² but are mounted on S1
#   (http_adapter.py); DTO ownership stays in S1.
# Version: "0.1.0"
# DocID: "bl051-ap3-dto-sessions-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic"
# ---

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict

from Gepetto.M2.flow.operation_result import (
    FailureClass,
    OperationName,
    OperationOutcome,
    PendingStatus,
)


class PendingRequestDTO(BaseModel):
    """UI projection of a single pending write/append/edit/delete/move request.

    Mirrors the dict shape produced by
    ``ConfirmationHub.get_pending_requests`` and ``ConfirmationHub.get_request``.
    Carries metadata only — payload content is never exposed via the Ops
    surface (governance principle: preview is sufficient, full content
    requires confirmation flow).

    Move is ONE request over TWO endpoints (BL-084/D5), so the four Move
    fields travel together: ``path`` holds the SOURCE (unchanged meaning, so
    every existing consumer keeps working) and ``destination_path`` /
    ``overwrite`` / ``destination_was_present`` carry the rest. All three are
    ``None`` for a single-path action -- not "unknown", but "this operation
    has no second endpoint". A row is a Move iff ``destination_path`` is set.

    ``preview_truncated`` says whether ``preview`` was CUT. Before BL-084 AP-3
    the flag existed but reached only the requester, so the operator — the one
    actually approving what the preview shows — was shown a possibly-cut diff
    with nothing saying so. ``None`` means the flag was never recorded (a row
    created before the column existed), which is not the same as ``False``.

    Datetimes are ISO-8601 strings (``datetime.isoformat()``
    server-side).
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
                {
                    "request_id": "req_c7d8e9f0a1b2",
                    "status": "pending",
                    "client_id": "external_1",
                    "action": "move",
                    "path": "workspace/notes/draft.md",
                    "created_at": "2026-05-03T14:31:44.207000+00:00",
                    "expires_at": "2026-05-03T14:41:44.207000+00:00",
                    "preview": None,
                    "destination_path": "workspace/notes/final.md",
                    "overwrite": True,
                    "destination_was_present": True,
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
    preview_truncated: Optional[bool] = None
    destination_path: Optional[str] = None
    overwrite: Optional[bool] = None
    destination_was_present: Optional[bool] = None


class ActiveSessionDTO(BaseModel):
    """UI projection of a single active session.

    Mirrors the dict shape produced by ``SessionData.to_dict``
    (``Gepetto/M2/identity/stores/session_store.py``).

    ``workspace_root_revision`` ties the session to the workspace-root
    revision under which it was created — the basis for invalidation on
    root changes.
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


class PendingRequestDetailDTO(BaseModel):
    """UI projection of a single pending request — DETAIL form.

    Mirrors ``ConfirmationHub.get_request()`` (different shape than
    ``get_pending_requests()``; see :class:`PendingRequestDTO` for
    the List form). Detail form has hash + bytes fields for forensic
    traceability.

    It now also carries ``preview`` + ``preview_truncated``. The IST decision
    that kept preview out of this form ("hash + bytes here, preview on the
    List form") held while the two forms served different readers; BL-084 AP-3
    ends it, because this IS the pre-approval detail an operator reads and a
    decision to approve should not require reading two shapes to see the thing
    being approved. ``preview_truncated`` is what the List form gained at the
    same time and for the same reason: a cut projection has to say so.

    Move is ONE request over TWO endpoints (BL-084/D5), so the four Move
    fields travel together: ``path`` holds the SOURCE (unchanged meaning, so
    every existing consumer keeps working) and ``destination_path`` /
    ``overwrite`` / ``destination_was_present`` carry the rest. All three are
    ``None`` for a single-path action -- not "unknown", but "this operation
    has no second endpoint". A row is a Move iff ``destination_path`` is set.

    Outcome fields layer onto the pending-phase metadata. ``current_status``
    is always populated (the DB has a status for every record). ``outcome``
    is terminal-only: the Hub returns it set only for terminal states
    (executed / rejected / expired / failed); for pending and approved
    records it stays None — the operation has no outcome yet. Terminal-only
    fields (``failure_class``, ``reason``, ``resolved_by``, ``resolved_at``)
    follow the same rule. Wire shape: all fields always present on the
    wire, ``null`` when not populated. HTTP polling clients (Worker Bee) check ``outcome`` against
    None to determine whether the operation has terminated.

    ``current_status`` is named for symmetry with
    :class:`PendingOperationResultDTO` (no vocabulary doubling).
    """

    model_config = ConfigDict(extra="forbid")

    request_id: str
    current_status: PendingStatus
    client_id: str
    action: str
    path: str
    payload_hash: Optional[str]
    target_pre_hash: Optional[str]
    created_at: str
    expires_at: str
    payload_bytes: int
    preview: Optional[str] = None
    preview_truncated: Optional[bool] = None
    destination_path: Optional[str] = None
    overwrite: Optional[bool] = None
    destination_was_present: Optional[bool] = None
    outcome: Optional[OperationOutcome] = None
    failure_class: Optional[FailureClass] = None
    reason: Optional[str] = None
    resolved_by: Optional[str] = None
    resolved_at: Optional[datetime] = None


class PendingOperationResultDTO(BaseModel):
    """HTTP wire representation of ``OperationResult`` for mutation endpoints.

    Mirrors ``Gepetto.M2.flow.operation_result.OperationResult`` 1:1 — the
    domain result of ConfirmationHub.approve_request / reject_request
    translated to the HTTP boundary. Adapter-specific tracking (correlation
    id) lives in HTTP headers, not in this DTO:
    the existing ``X-Request-ID`` response header (set by
    ``request_id_middleware`` in ``http_adapter.py``) is the canonical source.

    Field discipline: emitted only when populated. Endpoints
    use ``response_model=PendingOperationResultDTO`` with
    ``response_model_exclude_none=True`` so the wire output stays compact and
    consistent with ``OperationResult.as_dict()``-filtered shape.

    HTTP status code is set via ``operation_result_to_pending_dto``
    in ``http_common.py`` (single source of truth for status mapping).
    """

    model_config = ConfigDict(extra="forbid")

    operation: OperationName
    outcome: OperationOutcome
    request_id: str
    current_status: Optional[PendingStatus] = None
    resolved_by: Optional[str] = None
    resolved_at: Optional[datetime] = None
    reason: Optional[str] = None
    failure_class: Optional[FailureClass] = None
    details: Optional[Dict[str, Any]] = None


class PendingRejectRequest(BaseModel):
    """Optional request body for ``POST /ops/pending/{id}/reject``.

    Accepts a structured rejection reason from the operator (UI / Worker Bee).
    Body itself is optional on the endpoint — callers without a reason can
    omit the body entirely; FastAPI then synthesizes a default instance with
    ``reason=None``. This preserves backwards compatibility with existing
    HTTP clients that POST without a body.
    """

    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = None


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


class SessionRequestDTO(BaseModel):
    """UI projection of a single pending session request.

    Mirrors ``SessionRequest.to_dict()`` in
    ``Gepetto/M2/identity/stores/session_request_store.py``.
    Domain != PendingRequestDTO (write-confirmation).

    ``source_ip`` and ``reason`` are non-nullable per IST: SessionRequest
    dataclass declares them as str without Optional, with reason carrying
    a default value.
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
    """Response shape for POST /ops/sessions/revoke."""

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

    ``approved`` is hardcoded True in the endpoint (denial path uses
    404 with JSONResponse, not this DTO).
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    approved: Literal[True]
    client_id: str
    session: Optional[ActiveSessionDTO]


class SessionRequestDenyResponse(BaseModel):
    """Response shape for POST /ops/sessions/requests/deny."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    denied: bool


class SessionRequestActionRequest(BaseModel):
    """Shared request body for approve+deny.

    Endpoint signature is ``req: dict``, validated via ``model_validate``
    internally to preserve the wire-stable 400 error shape.
    """

    model_config = ConfigDict(extra="forbid")

    target_client_id: str
