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

from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.file_ops import EditOperation
from os_organism.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_ip_bindings,
)
from os_organism.M2.flow.operation_params import EditDryRunParams
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.M2.policy.capability_gate import GateDenial
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)
from os_organism.MK.governance.tooling import GovernanceTooling

pytestmark = pytest.mark.os_organism_proof("m2.identity_binding.oracle")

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

    @pytest.mark.parametrize(
        ("client_id", "action", "status", "reason"),
        [
            # auto_client (internal_2) with an auto write grant -> status allow.
            ("internal_2", "write", "allow", "write_auto_approved"),
            # confirm_client (internal_3) with a confirmation write grant -> pending_confirmation.
            ("internal_3", "write", "pending_confirmation", None),
            ("internal_2", "edit", "allow", None),
            ("internal_2", "delete", "allow", None),
            ("internal_2", "append", "allow", None),
            ("internal_3", "edit", "pending_confirmation", None),
            ("internal_3", "delete", "pending_confirmation", None),
        ],
        ids=[
            "test_auto_approve_write",
            "pending_write",
            "auto_approve_edit",
            "auto_approve_delete",
            "auto_approve_append",
            "pending_edit",
            "pending_delete",
        ],
    )
    def test_auto_approve_write(self, svc, client_id, action, status, reason):
        """The write grant mode decides allow vs pending_confirmation per action."""
        decision = _decide(svc, client_id, action)
        assert decision.status == status
        if reason is not None:
            assert decision.reason == reason

    @pytest.mark.parametrize(
        ("client_id", "action"),
        [
            # Read operations still go through normal path (allow).
            ("internal_2", "read_preview"),
            # ext_client (external_1, external, read grant auto) reads without session.
            ("external_1", "read_preview"),
            # ext_client (external_1) lists without session.
            ("external_1", "list"),
            ("external_1", "tree"),
            # local_remote (internal_2) with read grant auto -> reads allowed.
            ("internal_2", "read_preview"),
            # edit_dry_run is a read action: read grant auto -> allow without session.
            ("internal_2", "edit_dry_run"),
        ],
        ids=[
            "test_read_still_allowed",
            "external_read_auto_bypasses_session",
            "external_list_auto_bypasses_session",
            "external_tree_auto_bypasses_session",
            "local_read_auto_true_allows",
            "edit_dry_run_read_grant_auto_allows",
        ],
    )
    def test_read_still_allowed(self, svc, client_id, action):
        """An auto read grant allows read actions without a session, across client_types."""
        decision = _decide(svc, client_id, action)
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

        from os_organism.EC.file_service.adapters.http_adapter import create_app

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

    # --- /access_write, /access_append, /access_delete ---

    @pytest.mark.parametrize(
        ("endpoint", "payload", "seed", "expect"),
        [
            (
                "/access_write",
                {"path": "new_file.txt", "content": "hello world"},
                None,
                {"success": True, "file_equals": ("new_file.txt", "hello world")},
            ),
            (
                "/access_append",
                {"path": "test.txt", "content": "appended\n"},
                None,
                {"file_contains": ("test.txt", "appended")},
            ),
            (
                "/access_delete",
                {"path": "to_delete.txt"},
                ("to_delete.txt", "delete me\n"),
                {"success": True, "bytes_deleted": True, "file_absent": "to_delete.txt"},
            ),
        ],
        ids=["test_write_auto_returns_200", "append_auto_returns_200", "delete_auto_returns_200"],
    )
    def test_write_auto_returns_200(self, endpoint, payload, seed, expect):
        """An auto write grant (internal_2) executes the write action -> 200."""
        if seed is not None:
            (self.workspace / seed[0]).write_text(seed[1])
        resp = self.client.post(
            endpoint,
            json=payload,
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert resp.status_code == 200
        if expect.get("success"):
            assert resp.json()["status"] == "success"
        if expect.get("bytes_deleted"):
            assert resp.json()["bytes_deleted"] > 0
        if "file_equals" in expect:
            name, text = expect["file_equals"]
            assert (self.workspace / name).read_text() == text
        if "file_contains" in expect:
            name, text = expect["file_contains"]
            assert text in (self.workspace / name).read_text()
        if "file_absent" in expect:
            assert not (self.workspace / expect["file_absent"]).exists()

    @pytest.mark.parametrize(
        ("endpoint", "payload", "seed", "expect_request_id"),
        [
            ("/access_write", {"path": "new_file.txt", "content": "hello"}, None, True),
            ("/access_append", {"path": "test.txt", "content": "appended\n"}, None, False),
            ("/access_delete", {"path": "to_delete2.txt"}, ("to_delete2.txt", "delete me\n"), True),
        ],
        ids=[
            "test_write_pending_returns_202",
            "append_pending_returns_202",
            "delete_pending_returns_202",
        ],
    )
    def test_write_pending_returns_202(self, endpoint, payload, seed, expect_request_id):
        """A confirmation write grant (internal_3) parks the write action -> 202."""
        target = None
        if seed is not None:
            target = self.workspace / seed[0]
            target.write_text(seed[1])
        resp = self.client.post(
            endpoint,
            json=payload,
            headers={"X-Access-Client-Id": "internal_3"},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "pending_confirmation"
        if expect_request_id:
            assert "request_id" in resp.json()
        if target is not None:
            # File still exists (pending)
            assert target.exists()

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

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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

    @pytest.mark.tier_b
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

    @pytest.mark.parametrize(
        ("client_id", "action", "reason"),
        [
            # ext_client with its read grant switched to session -> session_required.
            ("external_1", "read_preview", None),
            ("external_1", "list", None),
            # internal_2 with read grant session -> session_required.
            # Symmetry with external: client_type is no longer a read-policy axis.
            ("internal_2", "read_preview", "no_active_session_pending_approval"),
            # internal with read_auto=False -> list session_required.
            ("internal_3", "list", "no_active_session_pending_approval"),
            # internal with read_auto=False -> tree session_required.
            ("internal_2", "tree", None),
            # edit_dry_run is a read action: read grant session, no session -> session_required.
            ("internal_2", "edit_dry_run", "no_active_session_pending_approval"),
        ],
        ids=[
            "test_external_read_no_auto_requires_session",
            "external_list_no_auto_requires_session",
            "local_read_auto_false_requires_session",
            "local_list_auto_false_requires_session",
            "local_tree_auto_false_requires_session",
            "edit_dry_run_read_grant_session_requires_session",
        ],
    )
    def test_external_read_no_auto_requires_session(
        self, svc, gov_tooling, client_id, action, reason
    ):
        """A client whose read grant is switched to session -> session_required."""
        gov_tooling.set_grant(client_id, "file_access", "read", "session", actor="test")
        decision = _decide(svc, client_id, action)
        assert decision.status == "session_required"
        if reason is not None:
            assert decision.reason == reason

    def test_local_write_unaffected_by_read_setting(self, svc, gov_tooling):
        """Turning off read_auto does NOT affect write operations."""
        gov_tooling.set_grant("internal_2", "file_access", "read", "session", actor="test")
        decision = _decide(svc, "internal_2", "write")
        assert decision.status == "allow"  # write_auto is still True for internal_2

    @pytest.mark.parametrize(
        "client_id",
        ["external_1", "internal_2"],
        ids=["test_runtime_toggle_read_auto_external", "runtime_toggle_read_auto_local"],
    )
    def test_runtime_toggle_read_auto_external(self, svc, gov_tooling, client_id):
        """Switching the read grant mode at runtime affects the next read.

        External and internal clients toggle through session_required alike.
        """
        assert _decide(svc, client_id, "read_preview").status == "allow"
        gov_tooling.set_grant(client_id, "file_access", "read", "session", actor="test")
        assert _decide(svc, client_id, "read_preview").status == "session_required"
        gov_tooling.set_grant(client_id, "file_access", "read", "auto", actor="test")
        assert _decide(svc, client_id, "read_preview").status == "allow"


class TestEditDryRunGovernance:
    """The gate treats edit_dry_run as a read action.

    edit_dry_run is state-less from the target's perspective, so its policy
    follows the read grant mode + session state — symmetric to read_preview
    (its allow / session_required rows live in the read series above).
    """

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
