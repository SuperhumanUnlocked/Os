"""
Tests for Client Settings & Approval Policy.

Coverage:
  #4  capability-gate write policy (auto vs pending), BL-165 AP-3
  #5  Zone deny overrides auto-approve
  #8  Dual-Path Write Endpoints
  #8  Read Auto-Approve: Session Gate Bypass
"""

import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.file_ops import EditOperation
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from Gepetto.M2.flow.operation_params import EditDryRunParams
from Gepetto.M2.flow.operation_router import OperationRouter
from Gepetto.M2.policy.capability_gate import GateDenial
from Gepetto.MK.governance.testing import SlotActivation, provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling

# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def ws(tmp_path):
    """Create workspace with config + ephemeral governance.db for client settings tests.

    Legacy-ID -> slot mapping (canonical):
      auto_client    -> internal_2 (local_remote, read+write auto)
      confirm_client -> internal_3 (local_remote, read auto, write pending)
      ext_client     -> external_1 (external, read auto, write pending)
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "test.txt").write_text("hello\n")
    (workspace / "subdir").mkdir()
    (workspace / "data").mkdir()

    config_dir = workspace / "config"
    config_dir.mkdir()

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).
    # config_dir still anchors the ephemeral data dir holding access.db.

    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="auto_client",
                grants={"file_access": {"read": "auto", "write": "auto"}},
            ),
            SlotActivation(
                slot="internal_3",
                display_name="confirm_client",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
            SlotActivation(
                slot="external_1",
                display_name="ext_client",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
    )

    # AccessService no longer creates schema on construction
    # (the M² store _init_db() methods were removed). Tests must prepare
    # access.db via the persistence framework before AccessService runs
    # its startup cleanup queries against the new tables.
    data_dir = workspace / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "access.db"
    apply_access_migrations(db_file)

    return {
        "workspace": workspace,
        "config_dir": config_dir,
        "db_file": db_file,
        "data_dir": data_dir,
        "governance_db": governance_db,
    }


@pytest.fixture
def svc(ws):
    return AccessService(
        config_dir=str(ws["config_dir"]),
        mk_db_path=ws["governance_db"],
        data_dir=ws["data_dir"],
    )


@pytest.fixture
def gov_tooling(ws):
    """Change grants at runtime against the test governance.db."""
    return GovernanceTooling(ws["governance_db"])


def _decide(svc: AccessService, client_id: str, action: str) -> SimpleNamespace:
    """The capability gate's policy decision for ``action`` (precheck, then
    authorize -- BL-165 AP-3): status (allow / pending_confirmation /
    session_required / denied) and the reason token, read fresh from MK."""
    gate = OperationRouter.compose(svc, channel="http").gate
    decision = gate.precheck(client_id, action, channel="http")
    if not isinstance(decision, GateDenial):
        decision = gate.authorize(decision)
    reason = decision.reason.value if decision.reason is not None else None
    return SimpleNamespace(status=decision.status, reason=reason)


def _route_dry_run(svc: AccessService, client_id: str, path: str):
    """An edit dry-run through the router's four-step read route."""
    router = OperationRouter.compose(svc, channel="http")
    params = EditDryRunParams(path=path, edits=(EditOperation("hello", "bye"),))
    return router.route_read(client_id, "edit_dry_run", params)


# ============================================================================
# #4 Capability-gate write policy
# ============================================================================


class TestCheckAccessStep4:
    """The gate answers allow vs pending from the client's write grant."""

    def test_auto_approve_write(self, svc):
        """auto_client (internal_2) with an auto write grant -> status allow."""
        decision = _decide(svc, "internal_2", "write")
        assert decision.status == "allow"
        assert decision.reason == "write_auto_approved"

    def test_pending_write(self, svc):
        """confirm_client (internal_3) with a confirmation write grant -> pending_confirmation."""
        decision = _decide(svc, "internal_3", "write")
        assert decision.status == "pending_confirmation"

    def test_auto_approve_edit(self, svc):
        decision = _decide(svc, "internal_2", "edit")
        assert decision.status == "allow"

    def test_auto_approve_delete(self, svc):
        decision = _decide(svc, "internal_2", "delete")
        assert decision.status == "allow"

    def test_auto_approve_append(self, svc):
        decision = _decide(svc, "internal_2", "append")
        assert decision.status == "allow"

    def test_pending_edit(self, svc):
        decision = _decide(svc, "internal_3", "edit")
        assert decision.status == "pending_confirmation"

    def test_pending_delete(self, svc):
        decision = _decide(svc, "internal_3", "delete")
        assert decision.status == "pending_confirmation"

    def test_read_still_allowed(self, svc):
        """Read operations still go through normal path (allow)."""
        decision = _decide(svc, "internal_2", "read_preview")
        assert decision.status == "allow"

    def test_runtime_toggle(self, svc, gov_tooling):
        """Changing the grant at runtime affects the next gate decision."""
        assert _decide(svc, "internal_3", "write").status == "pending_confirmation"
        gov_tooling.set_grant("internal_3", "file_access", "write", "auto", actor="test")
        assert _decide(svc, "internal_3", "write").status == "allow"


# ============================================================================
# #8 Dual-Path Write Endpoints
# ============================================================================


class TestDualPathWriteEndpoints:
    """Test /access_write, /access_append, /access_edit dual-path (200 vs 202)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        (self.workspace / "test.txt").write_text("line one\nline two\nline three\n")
        (self.workspace / "data").mkdir()

        # Prepare access.db schema via persistence framework
        # before create_app() instantiates AccessService internally.
        apply_access_migrations(self.workspace / "data" / "access.db")

        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()


        # Slot mapping: auto_client -> internal_2, confirm_client -> internal_3.
        self.governance_db = provision_test_governance_db(
            self.workspace,
            default_workspace_root=self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_2",
                    display_name="auto_client",
                    grants={"file_access": {"read": "auto", "write": "auto"}},
                ),
                SlotActivation(
                    slot="internal_3",
                    display_name="confirm_client",
                    grants={"file_access": {"read": "auto", "write": "confirmation"}},
                ),
            ],
        )

        from fastapi.testclient import TestClient

        from Gepetto.EC.file_service.adapters.http_adapter import create_app

        # resolver reads IP bindings from governance.db, not service.yaml.
        seed_ip_bindings(
            self.governance_db,
            {"internal_2": ["127.0.0.1"], "internal_3": ["127.0.0.1"]},
        )
        self.app = create_app(
            self.config_dir,
            mk_db_path=self.governance_db,
            data_dir=self.workspace / "data",
        )
        self.client = TestClient(self.app, client=TESTCLIENT_ADDR)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    # --- /access_write ---

    def test_write_auto_returns_200(self):
        resp = self.client.post(
            "/access_write",
            json={"path": "new_file.txt", "content": "hello world"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "success"
        assert (self.workspace / "new_file.txt").read_text() == "hello world"

    def test_write_pending_returns_202(self):
        resp = self.client.post(
            "/access_write",
            json={"path": "new_file.txt", "content": "hello"},
            headers={"X-Access-Client-Id": "internal_3"},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "pending_confirmation"
        assert "request_id" in resp.json()

    # --- /access_append ---

    def test_append_auto_returns_200(self):
        resp = self.client.post(
            "/access_append",
            json={"path": "test.txt", "content": "appended\n"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        content = (self.workspace / "test.txt").read_text()
        assert "appended" in content

    def test_append_pending_returns_202(self):
        resp = self.client.post(
            "/access_append",
            json={"path": "test.txt", "content": "appended\n"},
            headers={"X-Access-Client-Id": "internal_3"},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "pending_confirmation"

    # --- /access_edit ---

    def test_edit_auto_returns_200(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "test.txt",
                "edits": [{"old_text": "line two", "new_text": "line TWO"}],
            },
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert data["edits_applied"] == 1
        assert "line TWO" in (self.workspace / "test.txt").read_text()

    def test_edit_pending_returns_202(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "test.txt",
                "edits": [{"old_text": "line two", "new_text": "line TWO"}],
            },
            headers={"X-Access-Client-Id": "internal_3"},
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["status"] == "pending_confirmation"
        assert data["edits_applied"] == 1
        assert "diff" in data
        # File unchanged (pending)
        assert "line two" in (self.workspace / "test.txt").read_text()

    def test_edit_dry_run_returns_200_no_write(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "test.txt",
                "edits": [{"old_text": "line two", "new_text": "REPLACED"}],
                "dry_run": True,
            },
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["dry_run"] is True
        assert data["edits_applied"] == 1
        # File unchanged (dry run)
        assert "line two" in (self.workspace / "test.txt").read_text()

    def test_edit_validation_error_returns_422(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "test.txt",
                "edits": [{"old_text": "nonexistent text", "new_text": "x"}],
            },
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 422
        assert resp.json()["failure_class"] == "edit_validation_failed"

    def test_edit_file_not_found_returns_400(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "ghost.txt",
                "edits": [{"old_text": "x", "new_text": "y"}],
            },
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # containment refuses a non-existent file
        assert resp.status_code in (400, 403)

    # --- /access_delete ---

    def test_delete_auto_returns_200(self):
        target = self.workspace / "to_delete.txt"
        target.write_text("delete me\n")
        resp = self.client.post(
            "/access_delete",
            json={"path": "to_delete.txt"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "success"
        assert resp.json()["bytes_deleted"] > 0
        assert not target.exists()

    def test_delete_pending_returns_202(self):
        target = self.workspace / "to_delete2.txt"
        target.write_text("delete me\n")
        resp = self.client.post(
            "/access_delete",
            json={"path": "to_delete2.txt"},
            headers={"X-Access-Client-Id": "internal_3"},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "pending_confirmation"
        assert "request_id" in resp.json()
        # File still exists (pending)
        assert target.exists()

    def test_delete_not_found_returns_404(self):
        resp = self.client.post(
            "/access_delete",
            json={"path": "ghost.txt"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # containment refuses a non-existent file before delete_file runs
        assert resp.status_code in (403, 404)

    def test_delete_directory_returns_400(self):
        (self.workspace / "somedir").mkdir(exist_ok=True)
        resp = self.client.post(
            "/access_delete",
            json={"path": "somedir"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # containment refuses non-files; or delete_file raises IsADirectoryError
        assert resp.status_code in (400, 403)


# ============================================================================
# #8 Read Auto-Approve: Session Gate Bypass
# ============================================================================


class TestReadAutoApproveBypass:
    """Verify an auto read grant bypasses the session gate uniformly across client_types."""

    def test_external_read_auto_bypasses_session(self, svc):
        """ext_client (external_1, external, read grant auto) reads without session."""
        decision = _decide(svc, "external_1", "read_preview")
        assert decision.status == "allow"

    def test_external_list_auto_bypasses_session(self, svc):
        """ext_client (external_1) lists without session."""
        decision = _decide(svc, "external_1", "list")
        assert decision.status == "allow"

    def test_external_tree_auto_bypasses_session(self, svc):
        decision = _decide(svc, "external_1", "tree")
        assert decision.status == "allow"

    def test_external_read_no_auto_requires_session(self, svc, gov_tooling):
        """ext_client with its read grant switched to session -> session_required."""
        gov_tooling.set_grant("external_1", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "external_1", "read_preview")
        assert decision.status == "session_required"

    def test_external_list_no_auto_requires_session(self, svc, gov_tooling):
        gov_tooling.set_grant("external_1", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "external_1", "list")
        assert decision.status == "session_required"

    def test_local_read_auto_true_allows(self, svc):
        """local_remote (internal_2) with read grant auto -> reads allowed."""
        decision = _decide(svc, "internal_2", "read_preview")
        assert decision.status == "allow"

    def test_local_read_auto_false_requires_session(self, svc, gov_tooling):
        """internal_2 with read grant session -> session_required.

        Symmetry with external: client_type is no longer a read-policy axis.
        """
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_2", "read_preview")
        assert decision.status == "session_required"
        assert decision.reason == "no_active_session_pending_approval"

    def test_local_list_auto_false_requires_session(self, svc, gov_tooling):
        """internal with read_auto=False -> list session_required."""
        gov_tooling.set_grant("internal_3", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_3", "list")
        assert decision.status == "session_required"
        assert decision.reason == "no_active_session_pending_approval"

    def test_local_tree_auto_false_requires_session(self, svc, gov_tooling):
        """internal with read_auto=False -> tree session_required."""
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_2", "tree")
        assert decision.status == "session_required"

    def test_local_write_unaffected_by_read_setting(self, svc, gov_tooling):
        """Turning off read_auto does NOT affect write operations."""
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_2", "write")
        assert decision.status == "allow"  # write_auto is still True for internal_2

    def test_runtime_toggle_read_auto_external(self, svc, gov_tooling):
        """Switching the read grant mode at runtime affects the next read (external)."""
        assert _decide(svc, "external_1", "read_preview").status == "allow"
        gov_tooling.set_grant("external_1", "file_access", "read", "session", actor="test")
        assert _decide(svc, "external_1", "read_preview").status == "session_required"
        gov_tooling.set_grant("external_1", "file_access", "read", "auto", actor="test")
        assert _decide(svc, "external_1", "read_preview").status == "allow"

    def test_runtime_toggle_read_auto_local(self, svc, gov_tooling):
        """Switching the read grant mode at runtime affects the next read (local).

        Internal client toggles through session_required (symmetric to
        external).
        """
        assert _decide(svc, "internal_2", "read_preview").status == "allow"
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        assert _decide(svc, "internal_2", "read_preview").status == "session_required"
        gov_tooling.set_grant("internal_2", "file_access", "read", "auto", actor="test")
        assert _decide(svc, "internal_2", "read_preview").status == "allow"


class TestEditDryRunGovernance:
    """The gate treats edit_dry_run as a read action.

    edit_dry_run is state-less from the target's perspective, so its policy
    follows the read grant mode + session state — symmetric to read_preview.
    """

    def test_edit_dry_run_read_grant_auto_allows(self, svc):
        """read grant auto → allow without session."""
        decision = _decide(svc, "internal_2", "edit_dry_run")
        assert decision.status == "allow"

    def test_edit_dry_run_read_grant_session_requires_session(self, svc, gov_tooling):
        """read grant session, no session → session_required."""
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_2", "edit_dry_run")
        assert decision.status == "session_required"
        assert decision.reason == "no_active_session_pending_approval"

    def test_edit_dry_run_file_not_found_denied(self, svc):
        """Missing target → denied/file_not_found (Step 0.5 pre-check)."""
        routed = _route_dry_run(svc, "internal_2", "does_not_exist.txt")
        assert routed.outcome == "denied"
        assert routed.reason == "file_not_found"

    def test_edit_dry_run_boundary_violation_denied(self, svc):
        """Path outside workspace → denied at boundary check."""
        routed = _route_dry_run(svc, "internal_2", "../escape.txt")
        assert routed.outcome == "denied"
        assert "workspace_boundary_violation" in routed.reason
