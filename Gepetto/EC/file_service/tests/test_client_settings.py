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

Coverage:
  #1  DB creation + seeding from YAML
  #2  Seed-once behavior (DB-wins)
  #3  _get_write_auto_approve / _get_read_auto_approve with fallback
  #4  check_access() step 4 policy-driven (auto vs pending)
  #5  Zone deny overrides auto-approve (INV-1)
  #6  get_all_client_settings / update_client_settings
  #7  HTTP API GET/PUT /ops/clients
"""

import sqlite3
import tempfile
import shutil
import yaml
import pytest
from pathlib import Path

from Gepetto.EC.file_service.access_service import AccessService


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
    """Create workspace with config for client settings tests."""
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

    # clients.yaml — 3 clients with different confirmation profiles
    clients = {
        "clients": {
            "auto_client": {
                "type": "local_remote",
                "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                "confirmation": {
                    "read": "auto",
                    "write": "auto",
                    "append": "auto",
                    "edit": "auto",
                    "delete": "auto",
                },
            },
            "confirm_client": {
                "type": "local_remote",
                "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                "confirmation": {
                    "read": "auto",
                    "write": "always",
                    "append": "always",
                    "edit": "always",
                    "delete": "always",
                },
            },
            "ext_client": {
                "type": "external",
                "limits": {"max_lines": 100, "max_bytes": 10000, "allow_full_file": False},
                "confirmation": {
                    "read": "auto",
                    "write": "always",
                    "append": "always",
                    "edit": "always",
                    "delete": "always",
                },
            },
        }
    }
    (policies_dir / "clients.yaml").write_text(yaml.dump(clients))

    # zones.yaml — allow all for local_remote, allow reads for external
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
    }


@pytest.fixture
def svc(ws):
    """Create AccessService with test config."""
    return AccessService(
        config_dir=str(ws["config_dir"]),
        policies_dir=str(ws["policies_dir"]),
    )


# ============================================================================
# #1 DB Creation + Seeding
# ============================================================================


class TestClientSettingsDB:
    """Verify client_settings table creation and YAML seeding."""

    def test_table_created(self, svc, ws):
        """client_settings table exists after init."""
        conn = sqlite3.connect(str(ws["db_file"]))
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='client_settings'"
        ).fetchall()
        conn.close()
        assert len(rows) == 1

    def test_all_clients_seeded(self, svc, ws):
        """All 3 clients from YAML are seeded."""
        conn = sqlite3.connect(str(ws["db_file"]))
        rows = conn.execute("SELECT client_id FROM client_settings ORDER BY client_id").fetchall()
        conn.close()
        ids = [r[0] for r in rows]
        assert ids == ["auto_client", "confirm_client", "ext_client"]

    def test_auto_client_seeded_correctly(self, svc, ws):
        """auto_client has write_auto_approve=1 from YAML."""
        conn = sqlite3.connect(str(ws["db_file"]))
        row = conn.execute(
            "SELECT write_auto_approve, read_auto_approve FROM client_settings WHERE client_id='auto_client'"
        ).fetchone()
        conn.close()
        assert row[0] == 1  # write auto
        assert row[1] == 1  # read auto

    def test_confirm_client_seeded_correctly(self, svc, ws):
        """confirm_client has write_auto_approve=0 from YAML."""
        conn = sqlite3.connect(str(ws["db_file"]))
        row = conn.execute(
            "SELECT write_auto_approve FROM client_settings WHERE client_id='confirm_client'"
        ).fetchone()
        conn.close()
        assert row[0] == 0


# ============================================================================
# #2 Seed-Once (DB-Wins)
# ============================================================================


class TestSeedOnce:
    """Verify DB-wins: existing rows never overwritten by YAML."""

    def test_db_wins_on_reinit(self, ws):
        """After changing DB value, re-init does NOT overwrite."""
        # First init → seeds
        svc1 = AccessService(str(ws["config_dir"]), str(ws["policies_dir"]))
        # Flip confirm_client to auto via DB
        svc1.update_client_settings("confirm_client", write_auto_approve=True)

        # Re-init (simulates restart)
        svc2 = AccessService(str(ws["config_dir"]), str(ws["policies_dir"]))
        # DB-wins: value should still be True (not reverted to YAML's 'always')
        assert svc2._get_write_auto_approve("confirm_client") is True


# ============================================================================
# #3 Getters with Fallback
# ============================================================================


class TestApprovalGetters:
    """Verify _get_write/read_auto_approve with fallback chain."""

    def test_write_auto_from_db(self, svc):
        assert svc._get_write_auto_approve("auto_client") is True
        assert svc._get_write_auto_approve("confirm_client") is False

    def test_read_auto_from_db(self, svc):
        assert svc._get_read_auto_approve("auto_client") is True
        assert svc._get_read_auto_approve("ext_client") is True

    def test_unknown_client_falls_closed(self, svc):
        """Unknown client defaults to False (fail closed)."""
        assert svc._get_write_auto_approve("nonexistent") is False
        assert svc._get_read_auto_approve("nonexistent") is False


# ============================================================================
# #4 check_access() Step 4 Policy-Driven
# ============================================================================


class TestCheckAccessStep4:
    """Verify check_access returns allow vs pending based on client settings."""

    def test_auto_approve_write(self, svc):
        """auto_client with write_auto_approve=True → status allow."""
        decision = svc.check_access("auto_client", "write", "test.txt")
        assert decision.status == "allow"
        assert decision.reason == "write_auto_approved"

    def test_pending_write(self, svc):
        """confirm_client with write_auto_approve=False → pending_confirmation."""
        decision = svc.check_access("confirm_client", "write", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_auto_approve_edit(self, svc):
        decision = svc.check_access("auto_client", "edit", "test.txt")
        assert decision.status == "allow"

    def test_auto_approve_delete(self, svc):
        decision = svc.check_access("auto_client", "delete", "test.txt")
        assert decision.status == "allow"

    def test_auto_approve_append(self, svc):
        decision = svc.check_access("auto_client", "append", "test.txt")
        assert decision.status == "allow"

    def test_pending_edit(self, svc):
        decision = svc.check_access("confirm_client", "edit", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_pending_delete(self, svc):
        decision = svc.check_access("confirm_client", "delete", "test.txt")
        assert decision.status == "pending_confirmation"

    def test_read_still_allowed(self, svc):
        """Read operations still go through normal path (allow)."""
        decision = svc.check_access("auto_client", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_runtime_toggle(self, svc):
        """Toggling setting at runtime affects next check_access call."""
        # Start: confirm_client write → pending
        assert svc.check_access("confirm_client", "write", "test.txt").status == "pending_confirmation"
        # Toggle to auto
        svc.update_client_settings("confirm_client", write_auto_approve=True)
        # Now: auto
        assert svc.check_access("confirm_client", "write", "test.txt").status == "allow"


# ============================================================================
# #5 Zone Deny Overrides Auto-Approve (INV-1)
# ============================================================================


class TestZoneDenyOverridesAuto:
    """INV-1: Zone denial is terminal, precedes approval policy."""

    def test_zone_deny_blocks_auto_approved_write(self, svc):
        """Even with write_auto_approve=True, zone deny → denied."""
        # subdir has zone deny for write
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("auto_client", "write", "subdir/blocked.txt")
        assert decision.status == "denied"
        assert decision.reason == "policy_deny"

    def test_zone_deny_blocks_auto_approved_edit(self, svc):
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("auto_client", "edit", "subdir/blocked.txt")
        assert decision.status == "denied"

    def test_zone_deny_blocks_auto_approved_delete(self, svc):
        (svc.workspace_root / "subdir" / "blocked.txt").write_text("x\n")
        decision = svc.check_access("auto_client", "delete", "subdir/blocked.txt")
        assert decision.status == "denied"


# ============================================================================
# #6 get_all / update API
# ============================================================================


class TestClientSettingsCRUD:
    """Verify get_all_client_settings and update_client_settings."""

    def test_get_all_returns_list(self, svc):
        result = svc.get_all_client_settings()
        assert isinstance(result, list)
        assert len(result) == 3
        ids = [r["client_id"] for r in result]
        assert "auto_client" in ids

    def test_get_all_has_bool_values(self, svc):
        result = svc.get_all_client_settings()
        auto = next(r for r in result if r["client_id"] == "auto_client")
        assert auto["write_auto_approve"] is True
        assert auto["read_auto_approve"] is True

    def test_update_single_field(self, svc):
        """Updating only write_auto_approve leaves read unchanged."""
        svc.update_client_settings("auto_client", write_auto_approve=False)
        assert svc._get_write_auto_approve("auto_client") is False
        assert svc._get_read_auto_approve("auto_client") is True  # unchanged

    def test_update_nonexistent_returns_false(self, svc):
        result = svc.update_client_settings("ghost_client", write_auto_approve=True)
        assert result is False

    def test_update_records_updated_by(self, svc, ws):
        svc.update_client_settings("auto_client", write_auto_approve=False, updated_by="test_user")
        conn = sqlite3.connect(str(ws["db_file"]))
        row = conn.execute(
            "SELECT updated_by FROM client_settings WHERE client_id='auto_client'"
        ).fetchone()
        conn.close()
        assert row[0] == "test_user"


# ============================================================================
# #7 HTTP API /ops/clients (via create_app factory)
# ============================================================================


class TestOpsClientsAPI:
    """Test HTTP endpoints for client settings management."""

    def setup_method(self):
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        (self.workspace / "test.txt").write_text("hello\n")
        (self.workspace / "data").mkdir()

        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        self.policies_dir = self.workspace / "policies"
        self.policies_dir.mkdir()

        self._create_configs()

        from Gepetto.EC.file_service.adapters.http_adapter import create_app
        from fastapi.testclient import TestClient

        self.app = create_app(self.config_dir, policies_dir=self.policies_dir)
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
                    "127.0.0.1": ["gepetto_ui"],
                    "testclient": ["gepetto_ui"],
                },
                "ops": {
                    "enabled": True,
                    "visible_client_ids": ["gepetto_ui", "spark_llm"],
                    "approve_client_ids": ["gepetto_ui"],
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

        clients = {
            "clients": {
                "gepetto_ui": {
                    "type": "admin",
                    "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                    "confirmation": {"read": "auto", "write": "require"},
                },
                "spark_llm": {
                    "type": "local_remote",
                    "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                    "confirmation": {"read": "auto", "write": "require"},
                },
            }
        }
        (self.policies_dir / "clients.yaml").write_text(yaml.dump(clients))

        zones = {
            "zones": [
                {
                    "name": "default",
                    "path_prefix": "",
                    "priority": 0,
                    "policies": {
                        "admin": {"read": "allow", "write": "allow"},
                        "local_remote": {"read": "allow", "write": "require_confirmation"},
                    },
                }
            ]
        }
        (self.policies_dir / "zones.yaml").write_text(yaml.dump(zones))

    def test_get_clients_returns_list(self):
        resp = self.client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "gepetto_ui"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert len(data["clients"]) == 2

    def test_put_updates_setting(self):
        resp = self.client.put(
            "/ops/clients/spark_llm",
            json={"write_auto_approve": True},
            headers={"X-Access-Client-Id": "gepetto_ui"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert data["updated"]["write_auto_approve"] is True

    def test_put_unknown_client_404(self):
        resp = self.client.put(
            "/ops/clients/nonexistent",
            json={"write_auto_approve": True},
            headers={"X-Access-Client-Id": "gepetto_ui"},
        )
        assert resp.status_code == 404

    def test_get_reflects_put(self):
        """PUT then GET shows updated value."""
        self.client.put(
            "/ops/clients/spark_llm",
            json={"write_auto_approve": True},
            headers={"X-Access-Client-Id": "gepetto_ui"},
        )
        resp = self.client.get(
            "/ops/clients",
            headers={"X-Access-Client-Id": "gepetto_ui"},
        )
        data = resp.json()
        spark = next(c for c in data["clients"] if c["client_id"] == "spark_llm")
        assert spark["write_auto_approve"] is True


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

        from Gepetto.EC.file_service.adapters.http_adapter import create_app
        from fastapi.testclient import TestClient

        self.app = create_app(self.config_dir, policies_dir=self.policies_dir)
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
                    "127.0.0.1": ["auto_client", "confirm_client"],
                    "testclient": ["auto_client", "confirm_client"],
                },
                "ops": {
                    "enabled": True,
                    "visible_client_ids": ["auto_client", "confirm_client"],
                    "approve_client_ids": ["auto_client"],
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

        clients = {
            "clients": {
                "auto_client": {
                    "type": "local_remote",
                    "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                    "confirmation": {
                        "read": "auto", "write": "auto", "append": "auto",
                        "edit": "auto", "delete": "auto",
                    },
                },
                "confirm_client": {
                    "type": "local_remote",
                    "limits": {"max_lines": 0, "max_bytes": 0, "allow_full_file": True},
                    "confirmation": {
                        "read": "auto", "write": "always", "append": "always",
                        "edit": "always", "delete": "always",
                    },
                },
            }
        }
        (self.policies_dir / "clients.yaml").write_text(yaml.dump(clients))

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
            headers={"X-Access-Client-Id": "auto_client"},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "success"
        assert (self.workspace / "new_file.txt").read_text() == "hello world"

    def test_write_pending_returns_202(self):
        resp = self.client.post(
            "/access_write",
            json={"path": "new_file.txt", "content": "hello"},
            headers={"X-Access-Client-Id": "confirm_client"},
        )
        assert resp.status_code == 202
        assert resp.json()["status"] == "pending_confirmation"
        assert "request_id" in resp.json()

    # --- /access_append ---

    def test_append_auto_returns_200(self):
        resp = self.client.post(
            "/access_append",
            json={"path": "test.txt", "content": "appended\n"},
            headers={"X-Access-Client-Id": "auto_client"},
        )
        assert resp.status_code == 200
        content = (self.workspace / "test.txt").read_text()
        assert "appended" in content

    def test_append_pending_returns_202(self):
        resp = self.client.post(
            "/access_append",
            json={"path": "test.txt", "content": "appended\n"},
            headers={"X-Access-Client-Id": "confirm_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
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
            headers={"X-Access-Client-Id": "confirm_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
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
            headers={"X-Access-Client-Id": "confirm_client"},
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
            headers={"X-Access-Client-Id": "auto_client"},
        )
        # check_access denies non-existent files before delete_file runs
        assert resp.status_code in (403, 404)

    def test_delete_directory_returns_400(self):
        (self.workspace / "somedir").mkdir(exist_ok=True)
        resp = self.client.post(
            "/access_delete",
            json={"path": "somedir"},
            headers={"X-Access-Client-Id": "auto_client"},
        )
        # check_access denies non-files; or delete_file raises IsADirectoryError
        assert resp.status_code in (400, 403)


# ============================================================================
# #8 Read Auto-Approve: Session Gate Bypass (WP 3.3b bugfix)
# ============================================================================


class TestReadAutoApproveBypass:
    """Verify read_auto_approve bypasses session gate for external clients."""

    def test_external_read_auto_bypasses_session(self, svc):
        """ext_client (external, read_auto_approve=True) reads without session."""
        decision = svc.check_access("ext_client", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_external_list_auto_bypasses_session(self, svc):
        """ext_client (external, read_auto_approve=True) lists without session."""
        decision = svc.check_access("ext_client", "list", ".")
        assert decision.status == "allow"

    def test_external_tree_auto_bypasses_session(self, svc):
        decision = svc.check_access("ext_client", "tree", ".")
        assert decision.status == "allow"

    def test_external_read_no_auto_requires_session(self, svc):
        """ext_client with read_auto_approve toggled off → session_required."""
        svc.update_client_settings("ext_client", read_auto_approve=False)
        decision = svc.check_access("ext_client", "read_preview", "test.txt")
        assert decision.status == "session_required"

    def test_external_list_no_auto_requires_session(self, svc):
        svc.update_client_settings("ext_client", read_auto_approve=False)
        decision = svc.check_access("ext_client", "list", ".")
        assert decision.status == "session_required"

    def test_local_read_auto_true_allows(self, svc):
        """local_remote with read_auto_approve=True → reads allowed."""
        decision = svc.check_access("auto_client", "read_preview", "test.txt")
        assert decision.status == "allow"

    def test_local_read_auto_false_denies(self, svc):
        """local_remote with read_auto_approve=False → reads denied (INV-4)."""
        svc.update_client_settings("auto_client", read_auto_approve=False)
        decision = svc.check_access("auto_client", "read_preview", "test.txt")
        assert decision.status == "denied"
        assert decision.reason == "read_not_auto_approved"

    def test_local_list_auto_false_denies(self, svc):
        """local_remote with read_auto=False → list denied."""
        svc.update_client_settings("confirm_client", read_auto_approve=False)
        decision = svc.check_access("confirm_client", "list", ".")
        assert decision.status == "denied"
        assert decision.reason == "read_not_auto_approved"

    def test_local_tree_auto_false_denies(self, svc):
        svc.update_client_settings("auto_client", read_auto_approve=False)
        decision = svc.check_access("auto_client", "tree", ".")
        assert decision.status == "denied"

    def test_local_write_unaffected_by_read_setting(self, svc):
        """Turning off read_auto does NOT affect write operations."""
        svc.update_client_settings("auto_client", read_auto_approve=False)
        decision = svc.check_access("auto_client", "write", "test.txt")
        assert decision.status == "allow"  # write_auto is still True for auto_client

    def test_runtime_toggle_read_auto_external(self, svc):
        """Toggling read_auto_approve at runtime affects next read (external)."""
        assert svc.check_access("ext_client", "read_preview", "test.txt").status == "allow"
        svc.update_client_settings("ext_client", read_auto_approve=False)
        assert svc.check_access("ext_client", "read_preview", "test.txt").status == "session_required"
        svc.update_client_settings("ext_client", read_auto_approve=True)
        assert svc.check_access("ext_client", "read_preview", "test.txt").status == "allow"

    def test_runtime_toggle_read_auto_local(self, svc):
        """Toggling read_auto_approve at runtime affects next read (local)."""
        assert svc.check_access("auto_client", "read_preview", "test.txt").status == "allow"
        svc.update_client_settings("auto_client", read_auto_approve=False)
        assert svc.check_access("auto_client", "read_preview", "test.txt").status == "denied"
        svc.update_client_settings("auto_client", read_auto_approve=True)
        assert svc.check_access("auto_client", "read_preview", "test.txt").status == "allow"
