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
