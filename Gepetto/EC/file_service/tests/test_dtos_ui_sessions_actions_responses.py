# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Tests \u2014 Sessions Action Response Wrappers (BL-05Y AP-2b-iii)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUiSessionsActionsResponses"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the seven DTOs introduced in BL-05Y AP-2b-iii for
#   the /ops/sessions/* endpoints: five response wrappers, one item
#   DTO (SessionRequestDTO), and one shared request DTO
#   (SessionRequestActionRequest). Field discipline, extra="forbid"
#   enforcement, Literal pin checks (in particular the
#   action-endpoint "ok" literal vs the GET-endpoint "success"),
#   and the approved=Literal[True] hardening on approve.
# DocID: "bl05y-ap2biii-test-dtos-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRequestDTO"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionsListResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRevokeResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRequestsListResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRequestApproveResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRequestDenyResponse"
#   - "Gepetto.EC.FileService.Dtos.Ui.Sessions.SessionRequestActionRequest"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""Tests for the S1 sessions action response wrapper DTOs (BL-05Y AP-2b-iii).

The five top-level wrappers form the AP-4 discipline-hook surface for
the five /ops/sessions/* endpoints. SessionRequestDTO is a new item
DTO necessary because SessionRequest.to_dict() has different fields
than PendingRequestDTO (different domain: session-request lifecycle
vs write-confirmation lifecycle). SessionRequestActionRequest is the
shared body DTO for approve+deny; the endpoints keep ``req: dict``
and validate inline via ``model_validate`` to preserve wire-stable 400.

extra="forbid" applies to all seven DTOs:
  - For response DTOs: domain-zu-DTO drift (e.g. a new field appearing
    in SessionRequest.to_dict()) raises rather than silently dropping.
  - For the SessionRequestActionRequest body DTO: unknown body fields
    on approve/deny produce 400. This is intentional contract
    hardening, accepted in AP-2b-iii.
"""

import pytest
from pydantic import ValidationError

from Gepetto.EC.file_service.dtos.ui.sessions import (
    ActiveSessionDTO,
    SessionRequestActionRequest,
    SessionRequestApproveResponse,
    SessionRequestDenyResponse,
    SessionRequestDTO,
    SessionRequestsListResponse,
    SessionRevokeResponse,
    SessionsListResponse,
)


# ============================================================================
# Helpers
# ============================================================================


def _session_request_payload() -> dict:
    """IST-shape of a single SessionRequest.to_dict() item.

    Mirrors ``Gepetto/M2/identity/stores/session_request_store.py``
    SessionRequest dataclass (verified Pass-3 P3): source_ip and
    reason are non-nullable str.
    """
    return {
        "client_id": "external_1",
        "requested_at": "2026-05-10T14:22:11.482000+00:00",
        "source_ip": "127.0.0.1",
        "scopes": ["read"],
        "reason": "MCP read operation",
        "status": "pending",
    }


def _active_session_payload() -> dict:
    """IST-shape of a single SessionData.to_dict() item.

    Reused in approve-response tests (nested session field).
    """
    return {
        "session_id": "sess_8f3a2c91",
        "client_id": "external_1",
        "workspace_root_revision": 7,
        "started_at": "2026-05-10T13:18:42.001000+00:00",
        "last_activity": "2026-05-10T14:22:11.482000+00:00",
        "expires_at": "2026-05-10T15:18:42.001000+00:00",
        "status": "active",
    }


# ============================================================================
# SessionRequestDTO \u2014 item DTO for /ops/sessions/requests list
# ============================================================================


class TestSessionRequestDTO:
    """Item DTO mirroring SessionRequest.to_dict()."""

    def test_construction_from_ist_payload(self):
        dto = SessionRequestDTO(**_session_request_payload())
        assert dto.client_id == "external_1"
        assert dto.scopes == ["read"]
        assert dto.reason == "MCP read operation"
        assert dto.status == "pending"

    def test_scopes_must_be_list(self):
        payload = _session_request_payload()
        payload["scopes"] = "read"  # str, not list
        with pytest.raises(ValidationError):
            SessionRequestDTO(**payload)

    def test_status_field_is_open_string(self):
        """Status is intentionally not narrowed to a Literal: store may
        return non-pending rows in future."""
        payload = _session_request_payload()
        payload["status"] = "approved"  # any string accepted
        dto = SessionRequestDTO(**payload)
        assert dto.status == "approved"

    def test_extra_field_forbidden(self):
        payload = _session_request_payload()
        payload["unknown_extra"] = "x"
        with pytest.raises(ValidationError):
            SessionRequestDTO(**payload)


# ============================================================================
# SessionsListResponse \u2014 GET /ops/sessions/list
# ============================================================================


class TestSessionsListResponse:
    """Response wrapper for GET /ops/sessions/list. No count field by IST."""

    def test_construction_with_sessions(self):
        item = ActiveSessionDTO(**_active_session_payload())
        resp = SessionsListResponse(status="success", sessions=[item])
        assert resp.status == "success"
        assert len(resp.sessions) == 1
        assert resp.sessions[0].client_id == "external_1"

    def test_construction_with_empty_list(self):
        resp = SessionsListResponse(status="success", sessions=[])
        assert resp.sessions == []

    def test_status_literal_pin(self):
        """status must be exactly 'success' \u2014 'ok' would be wrong here
        (action endpoints use 'ok', GET endpoints use 'success')."""
        with pytest.raises(ValidationError):
            SessionsListResponse(status="ok", sessions=[])

    def test_extra_field_forbidden(self):
        with pytest.raises(ValidationError):
            SessionsListResponse(status="success", sessions=[], count=0)


# ============================================================================
# SessionRevokeResponse \u2014 POST /ops/sessions/revoke
# ============================================================================


class TestSessionRevokeResponse:
    """Drift D-\u03b7: action endpoints use 'ok', not 'success'.
    Drift D-\u03b2: single-bool revoked, not list[str] of revoked IDs."""

    def test_construction(self):
        resp = SessionRevokeResponse(status="ok", revoked=True)
        assert resp.status == "ok"
        assert resp.revoked is True

    def test_status_literal_pins_ok_against_success(self):
        """Critical drift D-\u03b7 pin: status='success' is INVALID for
        action endpoints \u2014 must be 'ok'."""
        with pytest.raises(ValidationError):
            SessionRevokeResponse(status="success", revoked=True)

    def test_revoked_is_required(self):
        with pytest.raises(ValidationError):
            SessionRevokeResponse(status="ok")

    def test_extra_field_forbidden(self):
        with pytest.raises(ValidationError):
            SessionRevokeResponse(status="ok", revoked=True, message="x")


# ============================================================================
# SessionRequestsListResponse \u2014 GET /ops/sessions/requests
# ============================================================================


class TestSessionRequestsListResponse:
    """Has count field (asymmetry to /list which doesn't)."""

    def test_construction(self):
        item = SessionRequestDTO(**_session_request_payload())
        resp = SessionRequestsListResponse(
            status="success", count=1, requests=[item]
        )
        assert resp.status == "success"
        assert resp.count == 1
        assert len(resp.requests) == 1

    def test_count_is_required(self):
        item = SessionRequestDTO(**_session_request_payload())
        with pytest.raises(ValidationError):
            SessionRequestsListResponse(status="success", requests=[item])

    def test_requests_must_be_session_request_dto_shape(self):
        """Wrong item shape (a PendingRequestDTO-like dict missing
        SessionRequestDTO required fields) should fail."""
        with pytest.raises(ValidationError):
            SessionRequestsListResponse(
                status="success",
                count=1,
                requests=[{"request_id": "r1", "action": "write"}],
            )

    def test_extra_field_forbidden(self):
        with pytest.raises(ValidationError):
            SessionRequestsListResponse(
                status="success", count=0, requests=[], page=1
            )


# ============================================================================
# SessionRequestApproveResponse \u2014 POST /ops/sessions/requests/approve
# ============================================================================


class TestSessionRequestApproveResponse:
    """Drift D-\u03b5: nested ActiveSessionDTO instead of session_id.
    approved is Literal[True] \u2014 the denial path goes through 404,
    not through this DTO."""

    def test_construction_with_session(self):
        session = ActiveSessionDTO(**_active_session_payload())
        resp = SessionRequestApproveResponse(
            status="ok",
            approved=True,
            client_id="external_1",
            session=session,
        )
        assert resp.status == "ok"
        assert resp.approved is True
        assert resp.client_id == "external_1"
        assert resp.session is not None
        assert resp.session.session_id == "sess_8f3a2c91"

    def test_session_can_be_none(self):
        """session: Optional[ActiveSessionDTO] \u2014 None is valid (matches
        'session.to_dict() if session else None' in the endpoint)."""
        resp = SessionRequestApproveResponse(
            status="ok",
            approved=True,
            client_id="external_1",
            session=None,
        )
        assert resp.session is None

    def test_approved_false_rejected(self):
        """approved: Literal[True] \u2014 False is INVALID. The denial
        path returns 404 with hand-built JSONResponse, not this DTO."""
        with pytest.raises(ValidationError):
            SessionRequestApproveResponse(
                status="ok",
                approved=False,
                client_id="external_1",
                session=None,
            )

    def test_status_literal_pin(self):
        with pytest.raises(ValidationError):
            SessionRequestApproveResponse(
                status="success",  # wrong, should be "ok"
                approved=True,
                client_id="external_1",
                session=None,
            )

    def test_extra_field_forbidden(self):
        with pytest.raises(ValidationError):
            SessionRequestApproveResponse(
                status="ok",
                approved=True,
                client_id="external_1",
                session=None,
                session_id="sess_x",  # drift D-\u03b5 attempt: pre-relocation field
            )


# ============================================================================
# SessionRequestDenyResponse \u2014 POST /ops/sessions/requests/deny
# ============================================================================


class TestSessionRequestDenyResponse:
    """Drift D-\u03b6: only denied:bool, no request_id echo."""

    def test_construction(self):
        resp = SessionRequestDenyResponse(status="ok", denied=True)
        assert resp.status == "ok"
        assert resp.denied is True

    def test_status_literal_pin(self):
        with pytest.raises(ValidationError):
            SessionRequestDenyResponse(status="success", denied=True)

    def test_denied_is_required(self):
        with pytest.raises(ValidationError):
            SessionRequestDenyResponse(status="ok")

    def test_extra_field_forbidden(self):
        """request_id was in Concept \u00a73.2 but dropped per IST (drift D-\u03b6).
        Verifying it's actually rejected here."""
        with pytest.raises(ValidationError):
            SessionRequestDenyResponse(
                status="ok", denied=True, request_id="req_x"
            )


# ============================================================================
# SessionRequestActionRequest \u2014 shared body DTO for approve+deny
# ============================================================================


class TestSessionRequestActionRequest:
    """Body DTO. Endpoints keep ``req: dict`` and validate via
    model_validate inline; the wire-stable 400 contract is tested in
    test_ops_sessions_wire.py (here we test the DTO itself)."""

    def test_construction(self):
        body = SessionRequestActionRequest(target_client_id="external_1")
        assert body.target_client_id == "external_1"

    def test_target_client_id_is_required(self):
        with pytest.raises(ValidationError):
            SessionRequestActionRequest()

    def test_extra_field_forbidden_intentional_hardening(self):
        """extra='forbid' is intentional contract hardening for ops
        endpoints (AP-2b-iii). Previously tolerated unknown body
        fields now raise; the endpoint translates the ValidationError
        to a wire-stable 400."""
        with pytest.raises(ValidationError):
            SessionRequestActionRequest(
                target_client_id="external_1", junk="x"
            )
