# ---
# Header_Standard: "V1.4"
# Title: "HTTP Wire-Format Tests for /ops/sessions/* Endpoints"
# DocType: "Test"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.OpsSessionsWire"
# FilePath: "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py"
# Layer: "Presentation"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Wire-format pin tests for the five /ops/sessions/* endpoints
#   (BL-05Y AP-2b-iii). Verifies that DTO migration preserves the
#   externally observable response shape: status literals, field
#   names, field presence/absence, types. Also pins Pass-3 P2
#   wire-stable 400 (instead of FastAPI default 422) on body
#   validation failure for approve/deny, including extra="forbid"
#   contract hardening for unknown body fields.
# Version: "1.0.0"
# DocID: "bl05y-ap2b-iii-wire-tests-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:fastapi@0.104.1"
# ---

"""
HTTP wire-format pin tests for /ops/sessions/* endpoints.

Pins behavior introduced in BL-05Y AP-2b-iii: response_model on all
five endpoints, model_validate inline pattern for approve/deny with
wire-stable 400 (Pass-3 P2), and extra="forbid" body hardening
(intentional contract change accepted in AP-2b-iii).

Coverage targets per endpoint (Pass-3 P5):
  GET  /ops/sessions/list                  status, sessions, no count
  POST /ops/sessions/revoke                status="ok", revoked:bool
  GET  /ops/sessions/requests              status, count, items shape
  POST /ops/sessions/requests/approve      status="ok", approved=true,
                                           client_id, session,
                                           400 on missing/extra,
                                           404 on unknown
  POST /ops/sessions/requests/deny         status="ok", denied:bool,
                                           400 on missing/extra
"""

from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

try:
    from ..adapters.http_adapter import create_app
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.http_adapter import create_app

from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


# ============================================
# Fixture: app with one pending SessionRequest + one active session
# ============================================

@pytest.fixture
def app_with_session_request(tmp_path):
    """
    App with:
    - One ACTIVE session for ``internal_2`` (for /list and /revoke tests).
    - One PENDING SessionRequest for ``external_1`` (for /requests
      list/approve/deny tests).
    - Ops caller is ``internal_0`` (admin, governance_authorized).

    Returns:
        tuple: (app, client)
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    policies_dir = tmp_path / "policies"
    policies_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"
workspace:
  root: "{str(workspace).replace(chr(92), '/')}"
  allowed_roots:
    - "{str(workspace).replace(chr(92), '/')}"
http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  allowed_ips:
    - "testclient"
  ip_client_binding:
    "testclient":
      - "internal_0"
      - "internal_2"
      - "external_1"
  ops:
    enabled: true
mcp:
  enabled: false
sessions:
  timeout_minutes: 240
confirmations:
  default_timeout_minutes: 60
logging:
  audit_log_path: "{str(data_dir).replace(chr(92), '/')}/test_audit.jsonl"
  level: "INFO"
"""
    (config_dir / "service.yaml").write_text(config_content)

    # Minimal zones.yaml (Phase 2.20 DI requirement; PolicyEngine retired
    # in BL-051 AP-11a but file/dir structure still expected by adapter).
    (policies_dir / "zones.yaml").write_text("""
zones:
  - name: "public"
    path_prefix: ""
    priority: 0
    policies:
      local_remote:
        read: allow
        write: require_confirmation
      external:
        read: allow
        write: require_confirmation
      admin:
        read: allow
        write: allow
""")

    governance_db = make_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_0",
                read_auto_approve=True,
                write_auto_approve=True,
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                read_auto_approve=True,
                write_auto_approve=False,
                governance_authorized=True,
            ),
            SlotActivation(
                slot="external_1",
                display_name="Claude Desktop",
                read_auto_approve=False,
                write_auto_approve=False,
            ),
        ],
        filename="governance_ops_sessions.db",
    )

    app = create_app(
        config_dir,
        policies_dir=policies_dir,
        mk_db_path=governance_db,
    )
    client = TestClient(app)

    # Seed one ACTIVE session for internal_2.
    svc = app.state.access_service
    current_revision = svc.session_store.get_current_root_revision()
    svc.session_manager.create_session("internal_2", current_revision)

    # Seed one PENDING session request for external_1.
    svc.session_request_store.upsert(
        client_id="external_1",
        source_ip="127.0.0.1",
        scopes=["read"],
        reason="MCP read operation",
    )

    return app, client


# ============================================
# GET /ops/sessions/list
# ============================================

class TestOpsSessionsList:
    """Wire-format tests for GET /ops/sessions/list."""

    def test_list_happy_returns_success_status_and_sessions(self, app_with_session_request):
        """Wire shape: status='success', sessions:list, NO count field."""
        app, client = app_with_session_request

        response = client.get(
            "/ops/sessions/list",
            headers={"X-Access-Client-Id": "internal_0"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "sessions" in data
        assert isinstance(data["sessions"], list)
        # Asymmetry to /requests: /list has no count by IST.
        assert "count" not in data
        # Seeded one session for internal_2.
        assert len(data["sessions"]) == 1
        item = data["sessions"][0]
        assert item["client_id"] == "internal_2"
        # ActiveSessionDTO fields (7).
        for field in [
            "session_id", "client_id", "workspace_root_revision",
            "started_at", "last_activity", "expires_at", "status",
        ]:
            assert field in item, f"missing field {field!r}"


# ============================================
# POST /ops/sessions/revoke
# ============================================

class TestOpsSessionsRevoke:
    """Wire-format tests for POST /ops/sessions/revoke."""

    def test_revoke_happy_returns_ok_status_and_revoked_true(self, app_with_session_request):
        """Wire shape: status='ok' (NOT 'success'), revoked:bool=true."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/revoke",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"client_id": "internal_2"},
        )

        assert response.status_code == 200
        data = response.json()
        # Drift D-η: action endpoints use "ok", not "success".
        assert data["status"] == "ok"
        assert data["revoked"] is True

    def test_revoke_unknown_client_returns_ok_revoked_false(self, app_with_session_request):
        """Idempotent: revoking a non-existent session returns revoked=false, still 200."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/revoke",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"client_id": "external_99"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["revoked"] is False


# ============================================
# GET /ops/sessions/requests
# ============================================

class TestOpsSessionsRequestsList:
    """Wire-format tests for GET /ops/sessions/requests."""

    def test_requests_list_returns_count_and_items(self, app_with_session_request):
        """Wire shape: status='success', count:int, requests:list with 6-field items."""
        app, client = app_with_session_request

        response = client.get(
            "/ops/sessions/requests",
            headers={"X-Access-Client-Id": "internal_0"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "count" in data
        assert isinstance(data["count"], int)
        assert data["count"] == 1
        assert len(data["requests"]) == 1
        item = data["requests"][0]
        # SessionRequestDTO fields (6) — distinct from PendingRequestDTO.
        for field in [
            "client_id", "requested_at", "source_ip",
            "scopes", "reason", "status",
        ]:
            assert field in item, f"missing field {field!r}"
        assert item["client_id"] == "external_1"
        assert isinstance(item["scopes"], list)


# ============================================
# POST /ops/sessions/requests/approve
# ============================================

class TestOpsSessionsRequestsApprove:
    """Wire-format tests for POST /ops/sessions/requests/approve.

    Pins Pass-3 P2 (wire-stable 400 instead of FastAPI default 422)
    and extra="forbid" body hardening (intentional contract change).
    """

    def test_approve_happy_returns_ok_with_session(self, app_with_session_request):
        """Wire shape: status='ok', approved=True, client_id, session:dict."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["approved"] is True
        assert data["client_id"] == "external_1"
        assert data["session"] is not None
        assert isinstance(data["session"], dict)
        # ActiveSessionDTO shape on nested session.
        assert data["session"]["client_id"] == "external_1"
        assert "session_id" in data["session"]

    def test_approve_unknown_client_returns_404(self, app_with_session_request):
        """No pending request for target_client_id → 404."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_99"},
        )

        assert response.status_code == 404

    def test_approve_missing_target_client_id_returns_400_not_422(self, app_with_session_request):
        """Pass-3 P2: missing target_client_id → 400 (NOT FastAPI default 422)."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={},
        )

        # Pass-3 P2: req: dict signature preserved, model_validate inline,
        # hand-built JSONResponse with 400 — NOT FastAPI's default 422.
        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "BadRequest"

    def test_approve_extra_field_returns_400(self, app_with_session_request):
        """extra='forbid' hardening: unknown body field → 400 (intentional)."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1", "junk_field": "x"},
        )

        # Contract hardening accepted in AP-2b-iii: previously tolerated
        # extra fields now produce 400 due to extra="forbid" on
        # SessionRequestActionRequest.
        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "BadRequest"


# ============================================
# POST /ops/sessions/requests/deny
# ============================================

class TestOpsSessionsRequestsDeny:
    """Wire-format tests for POST /ops/sessions/requests/deny."""

    def test_deny_happy_returns_ok_denied_true(self, app_with_session_request):
        """Wire shape: status='ok', denied:bool=true (drift D-ζ: no request_id echo)."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/deny",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["denied"] is True
        # Drift D-ζ: no request_id field in deny response.
        assert "request_id" not in data

    def test_deny_missing_target_client_id_returns_400_not_422(self, app_with_session_request):
        """Pass-3 P2: missing target_client_id → 400 (NOT 422)."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/deny",
            headers={"X-Access-Client-Id": "internal_0"},
            json={},
        )

        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "BadRequest"

    def test_deny_extra_field_returns_400(self, app_with_session_request):
        """extra='forbid' hardening: unknown body field → 400 (intentional)."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/deny",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1", "extra_thing": True},
        )

        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "BadRequest"
