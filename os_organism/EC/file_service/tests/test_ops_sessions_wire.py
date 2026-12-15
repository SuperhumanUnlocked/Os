"""
HTTP wire-format pin tests for /ops/sessions/* endpoints.

Coverage targets per endpoint:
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

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

try:
    from ..adapters.http_adapter import create_app
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.http_adapter import create_app

from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.MK.governance.tooling import GovernanceTooling

pytestmark = [
    pytest.mark.os_organism_proof("governance.session_approval_poll.oracle"),
    pytest.mark.os_organism_proof("m2.displaced_s1_evidence.oracle"),
]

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
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    apply_access_migrations(data_dir / "access.db")

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).
    # Ops routers mount unconditionally, as production does.

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_0",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
            SlotActivation(
                slot="external_1",
                display_name="Claude Desktop",
                grants={"file_access": {"read": "session", "write": "confirmation"}},
            ),
        ],
        filename="governance_ops_sessions.db",
    )
    # resolver reads IP bindings from governance.db, not service.yaml.
    # internal callers bind to loopback; external_1 stays MCP-only (unbound).
    seed_ip_bindings(
        governance_db,
        {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]},
    )

    app = create_app(
        config_dir,
        mk_db_path=governance_db,
        data_dir=data_dir,
    )
    client = TestClient(app, client=TESTCLIENT_ADDR)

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

@pytest.mark.tier_b
class TestOpsSessionsList:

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
        # ActiveSessionDTO fields (6).
        for field in [
            "session_id", "client_id", "workspace_root_revision",
            "started_at", "last_activity", "expires_at",
        ]:
            assert field in item, f"missing field {field!r}"


# ============================================
# POST /ops/sessions/revoke
# ============================================

class TestOpsSessionsRevoke:

    @pytest.mark.parametrize(
        "target_client_id,expected_revoked",
        [
            # Wire shape: status='ok' (NOT 'success'), revoked:bool=true.
            ("internal_2", True),
            # Idempotent: revoking a non-existent session returns
            # revoked=false, still 200.
            ("external_99", False),
        ],
        ids=[
            "test_revoke_happy_returns_ok_status_and_revoked_true",
            "revoke_unknown_client_returns_ok_revoked_false",
        ],
    )
    def test_revoke_happy_returns_ok_status_and_revoked_true(
        self, app_with_session_request, target_client_id, expected_revoked
    ):
        """Wire shape: status='ok' (NOT 'success'), revoked:bool."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/revoke",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"client_id": target_client_id},
        )

        assert response.status_code == 200
        data = response.json()
        # Action endpoints use "ok", not "success".
        assert data["status"] == "ok"
        assert data["revoked"] is expected_revoked


# ============================================
# GET /ops/sessions/requests
# ============================================

@pytest.mark.tier_b
class TestOpsSessionsRequestsList:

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

    Pins wire-stable 400 (instead of FastAPI default 422) and
    extra="forbid" body hardening for unknown fields.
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

    def test_deactivated_requester_cannot_receive_session(self, app_with_session_request):
        app, client = app_with_session_request
        svc = app.state.access_service
        GovernanceTooling(svc.mk_db_path).deactivate_client("external_1", actor="operator")
        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1"},
        )
        assert response.status_code == 403
        assert response.json() == {"status": "denied", "reason": "unknown_client"}
        assert svc.session_store.get("external_1") is None
        assert svc.session_request_store.get("external_1") is not None

    def test_approve_unknown_client_returns_404(self, app_with_session_request):
        """No pending request for target_client_id → 404."""
        app, client = app_with_session_request

        response = client.post(
            "/ops/sessions/requests/approve",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_99"},
        )

        assert response.status_code == 404

    @pytest.mark.parametrize(
        "endpoint,body",
        [
            # extra='forbid' hardening: unknown body field -> 400 (intentional).
            # Contract hardening: previously tolerated extra fields now produce
            # 400 due to extra="forbid" on SessionRequestActionRequest.
            ("approve", {"target_client_id": "external_1", "junk_field": "x"}),
            # Missing target_client_id -> 400 (NOT FastAPI default 422).
            # req: dict signature preserved, model_validate inline,
            # hand-built JSONResponse with 400 -- NOT FastAPI's default 422.
            ("approve", {}),
            ("deny", {}),
            ("deny", {"target_client_id": "external_1", "extra_thing": True}),
        ],
        ids=[
            "test_approve_extra_field_returns_400",
            "approve_missing_target_client_id_returns_400_not_422",
            "deny_missing_target_client_id_returns_400_not_422",
            "deny_extra_field_returns_400",
        ],
    )
    def test_approve_extra_field_returns_400(self, app_with_session_request, endpoint, body):
        """Bad action body (missing target_client_id or unknown field) -> 400."""
        app, client = app_with_session_request

        response = client.post(
            f"/ops/sessions/requests/{endpoint}",
            headers={"X-Access-Client-Id": "internal_0"},
            json=body,
        )

        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "BadRequest"


# ============================================
# POST /ops/sessions/requests/deny
# ============================================

class TestOpsSessionsRequestsDeny:

    def test_deny_happy_returns_ok_denied_true(self, app_with_session_request):
        """Wire shape: status='ok', denied:bool=true (no request_id echo)."""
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
        # No request_id field in deny response.
        assert "request_id" not in data

    def test_denied_request_is_no_longer_pending(self, app_with_session_request):
        """denied:true must mean the request left the pending list, so the
        operator cannot approve it later by accident."""
        app, client = app_with_session_request

        client.post(
            "/ops/sessions/requests/deny",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"target_client_id": "external_1"},
        )

        response = client.get(
            "/ops/sessions/requests",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        data = response.json()
        assert data["count"] == 0
        assert [r["client_id"] for r in data["requests"]] == []
