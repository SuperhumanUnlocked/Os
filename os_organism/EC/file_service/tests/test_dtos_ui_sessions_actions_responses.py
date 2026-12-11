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

from os_organism.EC.file_service.dtos.ui.sessions import (
    ActiveSessionDTO,
    SessionRequestActionRequest,
    SessionRequestApproveResponse,
    SessionRequestDenyResponse,
    SessionRequestDTO,
    SessionRequestsListResponse,
    SessionRevokeResponse,
    SessionsListResponse,
)

pytestmark = pytest.mark.os_organism_proof("s1.ui_dto_response_shape.oracle")


def _session_request_payload() -> dict:
    """IST-shape of a single SessionRequest.to_dict() item.

    Mirrors ``os_organism/M2/identity/stores/session_request_store.py``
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
    }


@pytest.mark.tier_b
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


@pytest.mark.tier_b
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

    @pytest.mark.parametrize(
        "build",
        [
            # status must be 'success' on this GET wrapper; action endpoints use 'ok'.
            lambda: SessionsListResponse(status="ok", sessions=[]),
            # status='ok' is mandatory on action endpoints; 'success' is invalid.
            lambda: SessionRevokeResponse(status="success", revoked=True),
            lambda: SessionRequestApproveResponse(
                status="success",
                approved=True,
                client_id="external_1",
                session=None,
            ),
            lambda: SessionRequestDenyResponse(status="success", denied=True),
        ],
        ids=[
            "status_literal_pin",
            "status_literal_pins_ok_against_success",
            "TestSessionRequestApproveResponse_status_literal_pin",
            "TestSessionRequestDenyResponse_status_literal_pin",
        ],
    )
    def test_status_literal_pin(self, build):
        with pytest.raises(ValidationError):
            build()


@pytest.mark.tier_b
class TestSessionRevokeResponse:
    """POST /ops/sessions/revoke response wrapper. status='ok', revoked: single bool (not list of IDs)."""

    def test_construction(self):
        resp = SessionRevokeResponse(status="ok", revoked=True)
        assert resp.status == "ok"
        assert resp.revoked is True

    @pytest.mark.parametrize(
        "dto_cls, make_kwargs",
        [
            (SessionRevokeResponse, lambda: dict(status="ok")),
            # the item is built outside the raises block: only the missing
            # count may fail.
            (SessionRequestsListResponse, lambda: dict(
                status="success",
                requests=[SessionRequestDTO(**_session_request_payload())],
            )),
            (SessionRequestDenyResponse, lambda: dict(status="ok")),
            (SessionRequestActionRequest, dict),
        ],
        ids=[
            "revoked_is_required",
            "count_is_required",
            "denied_is_required",
            "target_client_id_is_required",
        ],
    )
    def test_revoked_is_required(self, dto_cls, make_kwargs):
        kwargs = make_kwargs()
        with pytest.raises(ValidationError):
            dto_cls(**kwargs)


@pytest.mark.tier_b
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

    def test_requests_must_be_session_request_dto_shape(self):
        """Items must be full SessionRequestDTO shape; PendingRequestDTO-like dicts are rejected."""
        with pytest.raises(ValidationError):
            SessionRequestsListResponse(
                status="success",
                count=1,
                requests=[{"request_id": "r1", "action": "write"}],
            )


class TestSessionRequestApproveResponse:
    """POST /ops/sessions/requests/approve response wrapper. approved=Literal[True]; nested ActiveSessionDTO (or None). Denial path returns 404, not this DTO."""

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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


@pytest.mark.tier_b
class TestSessionRequestDenyResponse:
    """POST /ops/sessions/requests/deny response wrapper. status='ok', denied: bool. No request_id echo."""

    def test_construction(self):
        resp = SessionRequestDenyResponse(status="ok", denied=True)
        assert resp.status == "ok"
        assert resp.denied is True


@pytest.mark.tier_b
class TestSessionRequestActionRequest:
    """Shared body DTO for approve+deny. Endpoints keep ``req: dict`` and validate inline; wire-stable 400 lives in test_ops_sessions_wire.py."""

    def test_construction(self):
        body = SessionRequestActionRequest(target_client_id="external_1")
        assert body.target_client_id == "external_1"

    @pytest.mark.parametrize(
        "build",
        [
            lambda: SessionRequestDTO(**{**_session_request_payload(), "unknown_extra": "x"}),
            lambda: SessionsListResponse(status="success", sessions=[], count=0),
            lambda: SessionRevokeResponse(status="ok", revoked=True, message="x"),
            lambda: SessionRequestsListResponse(
                status="success", count=0, requests=[], page=1
            ),
            lambda: SessionRequestApproveResponse(
                status="ok",
                approved=True,
                client_id="external_1",
                session=None,
                session_id="sess_x",
            ),
            # request_id is rejected (not in the response shape).
            lambda: SessionRequestDenyResponse(
                status="ok", denied=True, request_id="req_x"
            ),
            lambda: SessionRequestActionRequest(
                target_client_id="external_1", junk="x"
            ),
        ],
        ids=[
            "TestSessionRequestDTO_extra_field_forbidden",
            "TestSessionsListResponse_extra_field_forbidden",
            "TestSessionRevokeResponse_extra_field_forbidden",
            "TestSessionRequestsListResponse_extra_field_forbidden",
            "TestSessionRequestApproveResponse_extra_field_forbidden",
            "TestSessionRequestDenyResponse_extra_field_forbidden",
            "extra_field_forbidden_intentional_hardening",
        ],
    )
    def test_extra_field_forbidden_intentional_hardening(self, build):
        """extra='forbid' is intentional contract hardening; the endpoint translates ValidationError to wire-stable 400."""
        with pytest.raises(ValidationError):
            build()
