# ---
# Header_Standard: "V1.4"
# Title: "S1 UI DTO Tests \u2014 Sessions Action Response Wrappers"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.DtosUiSessionsActionsResponses"
# FilePath: "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for the seven DTOs covering /ops/sessions/* endpoints:
#   five response wrappers, one item DTO (SessionRequestDTO), and one
#   shared request DTO (SessionRequestActionRequest). Field discipline,
#   extra="forbid" enforcement, Literal pin checks (in particular the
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

"""Tests for the S1 sessions action response wrapper DTOs.

The five top-level wrappers form the DTO discipline-hook surface for
the five /ops/sessions/* endpoints. SessionRequestDTO is a new item
DTO necessary because SessionRequest.to_dict() has different fields
than PendingRequestDTO (different domain: session-request lifecycle
vs write-confirmation lifecycle). SessionRequestActionRequest is the
shared body DTO for approve+deny; the endpoints keep ``req: dict``
and validate inline via ``model_validate`` to preserve wire-stable 400.

extra="forbid" applies to all seven DTOs:
  - For response DTOs: domain-to-DTO drift (e.g. a new field appearing
    in SessionRequest.to_dict()) raises rather than silently dropping.
  - For the SessionRequestActionRequest body DTO: unknown body fields
    on approve/deny produce 400. Intentional contract hardening.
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
    SessionRequest dataclass: source_ip and reason are non-nullable str.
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
        payload["scopes"] = "read"
        with pytest.raises(ValidationError):
            SessionRequestDTO(**payload)

    def test_status_field_is_open_string(self):
        """status is intentionally not narrowed to a Literal: the store may return non-pending rows."""
        payload = _session_request_payload()
        payload["status"] = "approved"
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
    """GET /ops/sessions/list response wrapper. status='success', no count field."""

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
        """status must be 'success' on this GET wrapper; action endpoints use 'ok'."""
        with pytest.raises(ValidationError):
            SessionsListResponse(status="ok", sessions=[])

    def test_extra_field_forbidden(self):
        with pytest.raises(ValidationError):
            SessionsListResponse(status="success", sessions=[], count=0)


# ============================================================================
# SessionRevokeResponse \u2014 POST /ops/sessions/revoke
# ============================================================================


class TestSessionRevokeResponse:
    """POST /ops/sessions/revoke response wrapper. status='ok', revoked: single bool (not list of IDs)."""

    def test_construction(self):
        resp = SessionRevokeResponse(status="ok", revoked=True)
        assert resp.status == "ok"
        assert resp.revoked is True

    def test_status_literal_pins_ok_against_success(self):
        """status='ok' is mandatory on action endpoints; 'success' is invalid."""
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
    """GET /ops/sessions/requests response wrapper. status='success', count + requests (SessionRequestDTO items)."""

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
        """Items must be full SessionRequestDTO shape; PendingRequestDTO-like dicts are rejected."""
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
    """POST /ops/sessions/requests/approve response wrapper. approved=Literal[True]; nested ActiveSessionDTO (or None). Denial path returns 404, not this DTO."""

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
        """session: Optional[ActiveSessionDTO] — None is valid (endpoint emits None when session is absent)."""
        resp = SessionRequestApproveResponse(
            status="ok",
            approved=True,
            client_id="external_1",
            session=None,
        )
        assert resp.session is None

    def test_approved_false_rejected(self):
        """approved: Literal[True]; False is invalid. The denial path uses a hand-built 404 JSONResponse."""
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
                status="success",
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
                session_id="sess_x",
            )


# ============================================================================
# SessionRequestDenyResponse \u2014 POST /ops/sessions/requests/deny
# ============================================================================


class TestSessionRequestDenyResponse:
    """POST /ops/sessions/requests/deny response wrapper. status='ok', denied: bool. No request_id echo."""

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
        """request_id is rejected (not in the response shape)."""
        with pytest.raises(ValidationError):
            SessionRequestDenyResponse(
                status="ok", denied=True, request_id="req_x"
            )


# ============================================================================
# SessionRequestActionRequest \u2014 shared body DTO for approve+deny
# ============================================================================


class TestSessionRequestActionRequest:
    """Shared body DTO for approve+deny. Endpoints keep ``req: dict`` and validate inline; wire-stable 400 lives in test_ops_sessions_wire.py."""

    def test_construction(self):
        body = SessionRequestActionRequest(target_client_id="external_1")
        assert body.target_client_id == "external_1"

    def test_target_client_id_is_required(self):
        with pytest.raises(ValidationError):
            SessionRequestActionRequest()

    def test_extra_field_forbidden_intentional_hardening(self):
        """extra='forbid' is intentional contract hardening; the endpoint translates ValidationError to wire-stable 400."""
        with pytest.raises(ValidationError):
            SessionRequestActionRequest(
                target_client_id="external_1", junk="x"
            )
