# ---
# Header_Standard: "V1.4"
# Title: "Client Settings Tests (WP 3.3b)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.ClientSettings"
# FilePath: "Gepetto/EC/file_service/tests/test_client_settings.py"
# Layer: "Test"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for WP 3.3b client settings DB, approval policy wiring,
#   and /ops/clients API endpoints.
# Version: "1.0.0"
# DocID: "test-client-settings-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
# ---

"""
Tests for WP 3.3b — Client Settings & Approval Policy

Coverage (post BL-046 C-4b/c — obsolete client_settings/CRUD tests dropped):
  #4  check_access() step 4 policy-driven (auto vs pending)
  #5  Zone deny overrides auto-approve (INV-1)
  #8  Dual-Path Write Endpoints (WP 3.3b AP-3a)
  #8  Read Auto-Approve: Session Gate Bypass (WP 3.3b bugfix)
"""

import sqlite3
import tempfile
import shutil
import yaml
import pytest
from pathlib import Path

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation
from Gepetto.MK.governance.tooling import GovernanceTooling


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Prevent env leaks."""
    monkeypatch.delenv("GEPETTO_WORKSPACE_ROOT", raising=False)
    monkeypatch.delenv("GEPETTO_POLICIES_DIR", raising=False)
    yield


@pytest.fixture
def ws(tmp_path):
    """Create workspace with config for client settings tests.
    
    BL-046 Slice 1 C-4d: clients.yaml replaced by ephemeral governance.db.
    Legacy-ID -> slot mapping (canonical, see Tracker):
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

    policies_dir = workspace / "policies"
    policies_dir.mkdir()

    # service.yaml
    svc = {
        "service": {"name": "Test", "version": "1.0.0"},
        "workspace": {"root": str(workspace)},
        "sessions": {"timeout_minutes": 240},
        "logging": {
            "audit_log_path": "data/access_log.jsonl",
            "level": "INFO",
            "audit": {"store_absolute_paths": False},
        },
    }
    (config_dir / "service.yaml").write_text(yaml.dump(svc))

    # Build ephemeral governance.db with three slot activations.
    # internal_3 used as second local_remote slot (no ProArt reservation;
    # internal_1 stays NULL during BL-046 per Tracker).
    governance_db = make_test_governance_db(
        tmp_path,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="auto_client",
                policy_role="local_remote",
                read_auto_approve=True,
                write_auto_approve=True,
            ),
            SlotActivation(
                slot="internal_3",
                display_name="confirm_client",
                policy_role="local_remote",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
            SlotActivation(
                slot="external_1",
                display_name="ext_client",
                policy_role="external",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
    )

    # zones.yaml -- allow all for local_remote, allow reads for external
    zones = {
        "zones": [
            {
                "name": "default",
                "path_prefix": "",
                "priority": 0,
                "policies": {
                    "local_remote": {
                        "read": "allow",
                        "write": "require_confirmation",
                        "append": "require_confirmation",
                        "edit": "require_confirmation",
                        "delete": "require_confirmation",
                    },
                    "external": {
                        "read": "allow",
                        "write": "require_confirmation",
                        "append": "require_confirmation",
                        "edit": "require_confirmation",
                        "delete": "require_confirmation",
                    },
                },
            },
            {
                "name": "forbidden",
                "path_prefix": "subdir",
                "priority": 10,
                "policies": {
                    "local_remote": {
                        "read": "allow",
                        "write": "deny",
                        "edit": "deny",
                        "delete": "deny",
                    },
                },
            },
        ]
    }
    (policies_dir / "zones.yaml").write_text(yaml.dump(zones))

    return {
        "workspace": workspace,
        "config_dir": config_dir,
        "policies_dir": policies_dir,
        "db_file": workspace / "data" / "access.db",
        "governance_db": governance_db,
    }


@pytest.fixture
def svc(ws):
    """Create AccessService with test config + governance.db."""
    return AccessService(
        config_dir=str(ws["config_dir"]),
        policies_dir=str(ws["policies_dir"]),
        mk_db_path=ws["governance_db"],
    )


@pytest.fixture
def gov_tooling(ws):
    """GovernanceTooling instance bound to the test governance.db.
    
    Used by tests that toggle approval flags at runtime (replaces the
    legacy svc.update_client_settings() AccessService method removed in
    BL-046 Slice 1 C-2).
    """
    return GovernanceTooling(ws["governance_db"])


# ============================================================================
# #4 check_access() Step 4 Policy-Driven
# ============================================================================


class TestCheckAccessStep4:
    """Verify check_access returns allow vs pending based on client settings."""

    def test_auto_approve_write(self, svc):
        """auto_client (internal_2) with write_auto_approve=True -> status allow."""
        decision = svc.check_access("internal_2", "write", "test.txt")
        assert decision.status == "allow"
        assert decision.reason == "write_auto_approved"

    def test_pending_write(self, svc):
        """confirm_client (internal_3) with write_auto_approve=False -> pending_confirmation."""
        decision = svc.check_access("internal_3", "write", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_auto_approve_edit(self, svc):
        decision = svc.check_access("internal_2", "edit", "test.txt")
        assert decision.status == "allow"

    def test_auto_approve_delete(self, svc):
        decision = svc.check_access("internal_2", "delete", "test.txt")
        assert decision.status == "allow"

    def test_auto_approve_append(self, svc):
        decision = svc.check_access("internal_2", "append", "test.txt")
        assert decision.status == "allow"

    def test_pending_edit(self, svc):
        decision = svc.check_access("internal_3", "edit", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_pending_delete(self, svc):
        decision = svc.check_access("internal_3", "delete", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_read_still_allowed(self, svc):
        """Read operations still go through normal path (allow)."""
        decision = svc.check_access("internal_2", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_runtime_toggle(self, svc, gov_tooling):
        """Toggling setting at runtime affects next check_access call."""
        # Start: confirm_client (internal_3) write -> pending
        assert svc.check_access("internal_3", "write", "test.txt").status == "pending_confirmation"
        # Toggle to auto via GovernanceTooling
        gov_tooling.set_approval("internal_3", write=True, actor="test")
        # Now: auto
        assert svc.check_access("internal_3", "write", "test.txt").status == "allow"


# ============================================================================
# #5 Zone Deny Overrides Auto-Approve (INV-1)
# ============================================================================


class TestZoneDenyOverridesAuto:
    """INV-1: Zone denial is terminal, precedes approval policy."""

    def test_zone_deny_blocks_auto_approved_write(self, svc):
        """Even with write_auto_approve=True, zone deny -> denied."""
        # subdir has zone deny for write
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("internal_2", "write", "subdir/blocked.txt")
        assert decision.status == "denied"
        assert decision.reason == "policy_deny"

    def test_zone_deny_blocks_auto_approved_edit(self, svc):
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("internal_2", "edit", "subdir/blocked.txt")
        assert decision.status == "denied"

    def test_zone_deny_blocks_auto_approved_delete(self, svc):
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("internal_2", "delete", "subdir/blocked.txt")
        assert decision.status == "denied"


# ============================================================================
# #8 Dual-Path Write Endpoints (WP 3.3b AP-3a)
# ============================================================================


class TestDualPathWriteEndpoints:
    """Test /access_write, /access_append, /access_edit dual-path (200 vs 202)."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        (self.workspace / "test.txt").write_text("line one\nline two\nline three\n")
        (self.workspace / "data").mkdir()

        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        self.policies_dir = self.workspace / "policies"
        self.policies_dir.mkdir()

        self._create_configs()

        # BL-046 Slice 1 C-4d: clients.yaml replaced by ephemeral governance.db.
        # Slot mapping: auto_client -> internal_2, confirm_client -> internal_3.
        self.governance_db = make_test_governance_db(
            self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_2",
                    display_name="auto_client",
                    policy_role="local_remote",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
                SlotActivation(
                    slot="internal_3",
                    display_name="confirm_client",
                    policy_role="local_remote",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
            ],
        )

        from Gepetto.EC.file_service.adapters.http_adapter import create_app
        from fastapi.testclient import TestClient

        self.app = create_app(
            self.config_dir,
            policies_dir=self.policies_dir,
            mk_db_path=self.governance_db,
        )
        self.client = TestClient(self.app)

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _create_configs(self):
        svc = {
            "service": {"name": "Test", "version": "1.0.0"},
            "workspace": {"root": str(self.workspace)},
            "http": {
                "enabled": True,
                "host": "0.0.0.0",
                "port": 8100,
                "allowed_ips": ["127.0.0.1", "testclient"],
                "ip_client_binding": {
                    "127.0.0.1": ["internal_2", "internal_3"],
                    "testclient": ["internal_2", "internal_3"],
                },
                "ops": {
                    "enabled": True,
                    "visible_client_ids": ["internal_2", "internal_3"],
                    "approve_client_ids": ["internal_2"],
                },
            },
            "sessions": {"timeout_minutes": 240},
            "confirmations": {"default_timeout_minutes": 60},
            "logging": {
                "audit_log_path": "data/access_log.jsonl",
                "level": "INFO",
            },
        }
        (self.config_dir / "service.yaml").write_text(yaml.dump(svc))

        # BL-046 Slice 1 C-4d: clients.yaml no longer written here.
        # Client data now seeded directly into ephemeral governance.db
        # in setup_method() via make_test_governance_db.

        zones = {
            "zones": [
                {
                    "name": "default",
                    "path_prefix": "",
                    "priority": 0,
                    "policies": {
                        "local_remote": {
                            "read": "allow",
                            "write": "require_confirmation",
                            "append": "require_confirmation",
                            "edit": "require_confirmation",
                            "delete": "require_confirmation",
                        },
                    },
                }
            ]
        }
        (self.policies_dir / "zones.yaml").write_text(yaml.dump(zones))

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
        assert resp.json()["error"] == "edit_validation_failed"

    def test_edit_file_not_found_returns_400(self):
        resp = self.client.post(
            "/access_edit",
            json={
                "path": "ghost.txt",
                "edits": [{"old_text": "x", "new_text": "y"}],
            },
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # check_access returns denied for non-existent file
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
        # check_access denies non-existent files before delete_file runs
        assert resp.status_code in (403, 404)

    def test_delete_directory_returns_400(self):
        (self.workspace / "somedir").mkdir(exist_ok=True)
        resp = self.client.post(
            "/access_delete",
            json={"path": "somedir"},
            headers={"X-Access-Client-Id": "internal_2"},
        )
        # check_access denies non-files; or delete_file raises IsADirectoryError
        assert resp.status_code in (400, 403)


# ============================================================================
# #8 Read Auto-Approve: Session Gate Bypass (WP 3.3b bugfix)
# ============================================================================


class TestReadAutoApproveBypass:
    """Verify read_auto_approve bypasses session gate for external clients."""

    def test_external_read_auto_bypasses_session(self, svc):
        """ext_client (external_1, external, read_auto_approve=True) reads without session."""
        decision = svc.check_access("external_1", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_external_list_auto_bypasses_session(self, svc):
        """ext_client (external_1) lists without session."""
        decision = svc.check_access("external_1", "list", ".")
        assert decision.status == "allow"

    def test_external_tree_auto_bypasses_session(self, svc):
        decision = svc.check_access("external_1", "tree", ".")
        assert decision.status == "allow"

    def test_external_read_no_auto_requires_session(self, svc, gov_tooling):
        """ext_client with read_auto_approve toggled off -> session_required."""
        gov_tooling.set_approval("external_1", read=False, actor="test")
        decision = svc.check_access("external_1", "read_preview", "test.txt")
        assert decision.status == "session_required"

    def test_external_list_no_auto_requires_session(self, svc, gov_tooling):
        gov_tooling.set_approval("external_1", read=False, actor="test")
        decision = svc.check_access("external_1", "list", ".")
        assert decision.status == "session_required"

    def test_local_read_auto_true_allows(self, svc):
        """local_remote (internal_2) with read_auto_approve=True -> reads allowed."""
        decision = svc.check_access("internal_2", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_local_read_auto_false_denies(self, svc, gov_tooling):
        """local_remote with read_auto_approve=False -> reads denied (INV-4)."""
        gov_tooling.set_approval("internal_2", read=False, actor="test")
        decision = svc.check_access("internal_2", "read_preview", "test.txt")
        assert decision.status == "denied"
        assert decision.reason == "read_not_auto_approved"

    def test_local_list_auto_false_denies(self, svc, gov_tooling):
        """local_remote with read_auto=False -> list denied."""
        gov_tooling.set_approval("internal_3", read=False, actor="test")
        decision = svc.check_access("internal_3", "list", ".")
        assert decision.status == "denied"
        assert decision.reason == "read_not_auto_approved"

    def test_local_tree_auto_false_denies(self, svc, gov_tooling):
        gov_tooling.set_approval("internal_2", read=False, actor="test")
        decision = svc.check_access("internal_2", "tree", ".")
        assert decision.status == "denied"

    def test_local_write_unaffected_by_read_setting(self, svc, gov_tooling):
        """Turning off read_auto does NOT affect write operations."""
        gov_tooling.set_approval("internal_2", read=False, actor="test")
        decision = svc.check_access("internal_2", "write", "test.txt")
        assert decision.status == "allow"  # write_auto is still True for internal_2

    def test_runtime_toggle_read_auto_external(self, svc, gov_tooling):
        """Toggling read_auto_approve at runtime affects next read (external)."""
        assert svc.check_access("external_1", "read_preview", "test.txt").status == "allow"
        gov_tooling.set_approval("external_1", read=False, actor="test")
        assert svc.check_access("external_1", "read_preview", "test.txt").status == "session_required"
        gov_tooling.set_approval("external_1", read=True, actor="test")
        assert svc.check_access("external_1", "read_preview", "test.txt").status == "allow"

    def test_runtime_toggle_read_auto_local(self, svc, gov_tooling):
        """Toggling read_auto_approve at runtime affects next read (local)."""
        assert svc.check_access("internal_2", "read_preview", "test.txt").status == "allow"
        gov_tooling.set_approval("internal_2", read=False, actor="test")
        assert svc.check_access("internal_2", "read_preview", "test.txt").status == "denied"
        gov_tooling.set_approval("internal_2", read=True, actor="test")
        assert svc.check_access("internal_2", "read_preview", "test.txt").status == "allow"
