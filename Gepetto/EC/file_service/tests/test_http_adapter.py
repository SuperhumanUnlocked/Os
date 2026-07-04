# ---
# Header_Standard: "V1.4"
# Title: "HTTP Adapter Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.HttpAdapter"
# FilePath: "Gepetto/EC/file_service/tests/test_http_adapter.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for HTTP adapter using create_app() factory.
#   Tests IP allowlist, client-ID binding, policy enforcement, and write confirmation.
# Version: "1.1.0"
# DocID: "e5f6a7b8c9012345678901234567def0"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.HttpAdapter"
# DependsOn:
#   - "pip:pytest@9.1.1"
#   - "pip:fastapi@0.138.2"
# ---

"""
Unit Tests for HTTP Adapter

Tests HTTP API endpoints using the real http_adapter via create_app() factory.
No more inline FastAPI apps - tests the actual production code.

Tests:
- IP allowlist enforcement
- IP→Client-ID binding
- Header-first identity extraction
- Read operations (no session required for local_remote)
- Write operations (ALWAYS pending)
- Policy enforcement
"""

import pytest
import tempfile
import shutil
import yaml
from pathlib import Path
from fastapi.testclient import TestClient

# Import the factory from the real adapter
try:
    from ..adapters.http_adapter import create_app
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.http_adapter import create_app

# Test governance.db factory
from Gepetto.EC.file_service.test_support import (
    TESTCLIENT_ADDR,
    apply_access_migrations,
    seed_anchor_binding,
    seed_ip_bindings,
)
from Gepetto.MK.governance.testing import provision_test_governance_db, SlotActivation


class TestHTTPAdapter:
    """Test HTTP Adapter endpoints using create_app() factory"""
    
    def setup_method(self):
        """Create temporary workspace and configs"""
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        
        # Create test structure
        (self.workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
        (self.workspace / "subdir").mkdir()
        
        # Create config directory
        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        
        # Create data directory
        (self.workspace / "data").mkdir()

        # Prepare access.db schema via persistence framework
        # before AccessService instantiates the M² stores (which no longer
        # create their schema in _init_db()).
        apply_access_migrations(self.workspace / "data" / "access.db")
        
        # Create minimal configs
        self._create_test_configs()
        
        # Build ephemeral governance.db.
        # Legacy-ID → slot mapping:
        #   spark_llm   → internal_2 (local_remote, read auto)
        #   gepetto_ui  → internal_0 (admin, both auto)
        # Bodies/headers send slot IDs directly (internal_2 / internal_0);
        # legacy display names preserved for traceability.
        self.governance_db = provision_test_governance_db(
            self.workspace,
            default_workspace_root=self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
                # internal_0 is already seeded with display_name='Gepetto_UI'
                # (Seed 001 + Migration 002). We
                # only need to toggle auto-approve flags for test behaviour.
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance.db",
        )
        
        # AP-4: resolver reads IP bindings from governance.db, not service.yaml.
        seed_ip_bindings(
            self.governance_db,
            {"internal_0": ["127.0.0.1"], "internal_2": ["127.0.0.1"]},
        )
        # Create app using the REAL adapter factory (with DI for governance DB).
        self.app = create_app(
            self.config_dir,
            mk_db_path=self.governance_db,
        )
        self.client = TestClient(self.app, client=TESTCLIENT_ADDR)
    
    def teardown_method(self):
        """Cleanup temporary workspace"""
        shutil.rmtree(self.temp_dir)
    
    def _create_test_configs(self):
        """Create minimal config files for testing"""
        # service.yaml
        service_config = {
            "service": {
                "name": "Test Access Service",
                "version": "1.0.0"
            },
            "http": {
                "enabled": True,
                "host": "0.0.0.0",
                "port": 8100,
            },
            "logging": {
                "level": "INFO"
            },
            "sessions": {
                "timeout_minutes": 240
            },
            "confirmations": {
                "default_timeout_minutes": 60
            }
        }
        
        with open(self.config_dir / "service.yaml", 'w') as f:
            yaml.dump(service_config, f)
        
    # ============================================
    # Tests
    # ============================================
    
    def test_health_works(self):
        """Test that /health endpoint works"""
        response = self.client.get("/health")
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "healthy"
        assert "service" in data
    
    def test_read_preview_returns_content(self):
        """Test that read_preview returns file content for local_remote"""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "test.txt", "lines": 10}
        )
        
        # Debug: print response on failure
        if response.status_code != 200:
            print(f"DEBUG: {response.status_code} - {response.json()}")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data
        assert "Line 1" in data["content"]

    def test_access_read_returns_full_content(self):
        """/access_read returns the whole file (route_read('read'))."""
        response = self.client.post(
            "/access_read",
            json={"client_id": "internal_2", "path": "test.txt"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data
        assert "Line 1" in data["content"]
    
    def test_stat_file_returns_metadata(self):
        """/access_stat on a file: exists + type=file + size + mtime."""
        response = self.client.post(
            "/access_stat",
            json={"client_id": "internal_2", "path": "test.txt"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["exists"] is True
        assert data["type"] == "file"
        assert isinstance(data["size_bytes"], int)
        assert data["modified_at"] is not None

    def test_stat_directory_has_null_size(self):
        """/access_stat on a directory: type=directory, size_bytes null."""
        response = self.client.post(
            "/access_stat",
            json={"client_id": "internal_2", "path": "subdir"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["exists"] is True
        assert data["type"] == "directory"
        assert data["size_bytes"] is None

    def test_stat_missing_inside_root_is_exists_false(self):
        """Missing path INSIDE the root -> 200 success, exists=false (not denied,
        not 404 — stat is not a boundary prober)."""
        response = self.client.post(
            "/access_stat",
            json={"client_id": "internal_2", "path": "does_not_exist.txt"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["exists"] is False
        assert data["type"] is None
        assert data["size_bytes"] is None

    def test_stat_outside_root_is_denied(self):
        """A path escaping the client root -> governed denied (403), never
        exists=false — otherwise stat leaks whether outside files exist."""
        response = self.client.post(
            "/access_stat",
            json={"client_id": "internal_2", "path": "../../etc/passwd"},
        )
        assert response.status_code == 403, response.json()
        data = response.json()
        assert data["status"] == "denied"
        assert "exists" not in data

    def test_find_by_pattern_returns_matches(self):
        """/access_find with a glob returns matching relative paths."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": ".",
                  "pattern": "*.txt", "type": "any"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "test.txt" in data["matches"]
        assert data["truncated"] is False
        assert "scanned_entries" in data

    def test_find_type_directory(self):
        """type=directory returns only directory entries."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": ".",
                  "pattern": "subdir", "type": "directory"},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["matches"] == ["subdir"]

    def test_find_outside_root_is_denied(self):
        """A search root escaping the client jail -> governed denied (403)."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": "../..",
                  "pattern": "*", "type": "any"},
        )
        assert response.status_code == 403, response.json()
        assert response.json()["status"] == "denied"

    def test_find_invalid_type_is_422(self):
        """An out-of-enum type is rejected by the DTO with 422 (parity with the
        MCP structured-error rejection)."""
        response = self.client.post(
            "/access_find",
            json={"client_id": "internal_2", "path": ".",
                  "pattern": "*", "type": "bogus"},
        )
        assert response.status_code == 422

    def test_read_multi_full_returns_whole_files(self):
        """full=true reads complete files (relational per-file shape)."""
        (self.workspace / "a.txt").write_text("AAA\nBBB\nCCC\n")
        (self.workspace / "b.txt").write_text("hello world\n")
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["a.txt", "b.txt"],
                  "full": True},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 2
        contents = {r["path"]: r.get("content", "") for r in data["results"]}
        assert "CCC" in contents["a.txt"]           # whole file, not first-N
        assert "hello world" in contents["b.txt"]

    def test_read_multi_full_batch_ceiling_rejected(self, monkeypatch):
        """Aggregate over BATCH_BYTE_CEILING -> atomic whole-call rejection with
        per-file sizes; no file content is read (no 'results')."""
        (self.workspace / "a.txt").write_text("some content here\n")
        monkeypatch.setattr(
            "Gepetto.EC.file_service.bounds.BATCH_BYTE_CEILING", 2
        )
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["a.txt"], "full": True},
        )
        assert response.status_code == 413, response.json()
        data = response.json()
        assert data["status"] == "error"
        assert data["reason"] == "batch_byte_ceiling_exceeded"
        assert data["batch_byte_ceiling"] == 2
        assert data["requested_bytes_total"] >= 1
        assert data["files"][0]["path"] == "a.txt"
        assert "results" not in data  # nothing was read

    def test_read_multi_full_missing_file_is_relational_not_batch(self):
        """A single missing file stays a per-file failure (relational shape),
        NOT a whole-call batch rejection; the present file still reads whole."""
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2",
                  "paths": ["test.txt", "does_not_exist.txt"], "full": True},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 1  # test.txt ok, missing one failed
        by_path = {r["path"]: r for r in data["results"]}
        assert by_path["test.txt"]["status"] == "success"
        assert by_path["does_not_exist.txt"]["status"] != "success"

    def test_read_multi_preview_mode_unchanged(self):
        """Default (full absent/false) still returns first-N-lines per file."""
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["test.txt"], "lines": 2},
        )
        assert response.status_code == 200, response.json()
        assert response.json()["status"] == "success"

    def test_write_returns_pending_not_executed(self):
        """Test that write operation returns 202 pending, never executes directly"""
        target_path = "http_write_test.txt"
        
        response = self.client.post(
            "/access_write",
            json={
                "client_id": "internal_2",
                "path": target_path,
                "content": "Test content"
            }
        )
        
        # Debug: print response on failure
        if response.status_code != 202:
            print(f"DEBUG WRITE: {response.status_code} - {response.json()}")
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "pending_confirmation"
        assert "request_id" in data
        
        # Verify file was NOT written
        assert not (self.workspace / target_path).exists()
    
    def test_wrong_client_id_for_ip_returns_403(self):
        """Test that a client_id with no matching binding is rejected (AP-4)."""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_9", "path": "test.txt", "lines": 10}
        )

        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "not resolved" in data["reason"]
    
    def test_client_id_mismatch_returns_403(self):
        """Test that mismatched header and body client_id is rejected"""
        response = self.client.post(
            "/access_read_preview",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"client_id": "internal_0", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "Identity mismatch" in data["reason"]
    
    def test_header_only_client_id_works(self):
        """Test that X-Access-Client-Id header alone is sufficient"""
        response = self.client.post(
            "/access_read_preview",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    
    def test_path_traversal_returns_400(self):
        """Test that path traversal attempts are blocked"""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "../../../etc/passwd", "lines": 10}
        )
        
        # Path traversal is caught by workspace boundary check → denied (403)
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
    
    def test_list_directory(self):
        """Test directory listing"""
        response = self.client.post(
            "/access_list",
            json={"client_id": "internal_2", "path": ""}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    


    def test_access_tree_returns_tree(self):
        """Test that access_tree returns directory tree."""
        response = self.client.post(
            "/access_tree",
            json={"client_id": "internal_2", "path": "."}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "tree" in data
        assert "entry_count" in data

    def test_access_search_content_finds_text(self):
        """Test that access_search_content finds text in files."""
        response = self.client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "Line 1", "path": "."}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["match_count"] >= 1

    def test_access_read_multi_returns_results(self):
        """Test that access_read_multi returns multiple file contents."""
        response = self.client.post(
            "/access_read_multi",
            json={"client_id": "internal_2", "paths": ["test.txt"], "lines": 10}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert len(data["results"]) == 1
        assert data["results"][0]["status"] == "success"
        assert data["results"][0]["content"].startswith("Line 1")
        # AP-7: per-file entries omit audit diagnostics on the default body.
        assert "resolved_path" not in data["results"][0]
        assert "approval_mode" not in data["results"][0]
        assert data["total_success"] == 1

    def test_access_read_multi_partial_failure(self):
        """Test that read_multi returns partial results on per-file errors."""
        response = self.client.post(
            "/access_read_multi",
            json={
                "client_id": "internal_2",
                "paths": ["test.txt", "nonexistent.txt"],
                "lines": 10
            }
        )
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["total_requested"] == 2
        assert data["total_success"] == 1
        failed = [r for r in data["results"] if r["status"] != "success"][0]
        assert failed["path"] == "nonexistent.txt"
        assert failed["status"] == "denied"
        assert failed["failure_class"] == "file_not_found"
        assert failed["reason"] == "file_not_found"
        # AP-7: resolved_path is audit-only, omitted from the default body.
        assert "resolved_path" not in failed

    def test_access_tree_wrong_client_rejected(self):
        """Test that access_tree rejects unknown client."""
        response = self.client.post(
            "/access_tree",
            json={"client_id": "unknown_client", "path": "."}
        )
        assert response.status_code == 403

    def test_access_search_content_path_traversal_blocked(self):
        """Test that search_content blocks path traversal."""
        response = self.client.post(
            "/access_search_content",
            json={"client_id": "internal_2", "query": "test", "path": "../../etc"}
        )
        assert response.status_code in [400, 403]

    def test_access_tree_constraint_max_depth(self):
        """Test that max_depth constraint is enforced by Pydantic."""
        response = self.client.post(
            "/access_tree",
            json={"client_id": "internal_2", "path": ".", "max_depth": 99}
        )
        assert response.status_code == 422  # Pydantic validation


class TestOpsEndpointsStubs:
    """Smoke tests for Ops endpoints."""
    
    @pytest.fixture
    def config_with_ops_enabled(self, tmp_path):
        """Test config with Ops endpoints enabled."""
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  ops:
    enabled: true

mcp:
  enabled: false

sessions:
  timeout_minutes: 240
  cleanup_interval_minutes: 60

confirmations:
  default_timeout_minutes: 60

logging:
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Ephemeral governance.db.
        # Legacy-ID → slot mapping (bodies use slot IDs directly):
        #   gepetto_ui     → internal_0 (admin, both auto)
        #   claude_desktop → external_1 (external, no auto)
        #   hidden_client  → external_2 (external, no auto) — defensive
        #                    activation to match ip_client_binding above;
        #                    unused by test_ops_routes_mounted_when_enabled,
        #                    but keeps the fixture reusable.
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                    read_auto_approve=False,
                    write_auto_approve=False,
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    read_auto_approve=False,
                    write_auto_approve=False,
                ),
            ],
            filename="governance_ops_enabled.db",
        )
        seed_ip_bindings(governance_db, {"internal_0": ["127.0.0.1"]})

        return config_dir, governance_db
    
    def test_ops_routes_mounted_when_enabled(self, config_with_ops_enabled):
        """[SEMANTIC] All 4 Ops routes are mounted when ops.enabled: true."""
        config_dir, governance_db = config_with_ops_enabled
        
        app = create_app(
            config_dir,
            mk_db_path=governance_db,
        )
        
        # Included routes no longer appear flat in app.routes (FastAPI 0.138 wraps
        # them), so verify mounting functionally. raise_server_exceptions=False so a
        # handler-level error still yields a response: only 404 means "not mounted".
        client = TestClient(app, raise_server_exceptions=False, client=TESTCLIENT_ADDR)
        assert client.get("/health").status_code != 404
        assert client.get("/ops/pending").status_code != 404, "/ops/pending not mounted when enabled"
    
    def test_ops_routes_not_mounted_when_disabled(self, tmp_path):
        """[SEMANTIC] No Ops routes are mounted when ops.enabled: false."""
        # Config with ops.enabled: false
        config_dir = tmp_path / "config_ops_disabled"
        config_dir.mkdir()
        
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  ops:
    enabled: false

mcp:
  enabled: false

sessions:
  timeout_minutes: 240

confirmations:
  default_timeout_minutes: 60

logging:
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Ephemeral governance.db.
        # This test only checks route mounting; gepetto_ui (→ internal_0)
        # is activated so AccessService can start cleanly.
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance_ops_disabled.db",
        )
        seed_ip_bindings(governance_db, {"internal_0": ["127.0.0.1"]})

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
        )
        
        # Functional check (see enabled test): app serves, but /ops is not mounted.
        client = TestClient(app, raise_server_exceptions=False, client=TESTCLIENT_ADDR)
        assert client.get("/health").status_code != 404
        assert client.get("/ops/pending").status_code == 404, "/ops/pending should not be mounted when disabled"


class TestOpsReadEndpoints:
    """
    Tests for Ops Read endpoints.
    
    GET /ops/pending (list)
    GET /ops/pending/{request_id} (detail)
    """
    
    @pytest.fixture
    def app_with_pending(self, tmp_path):
        """Test app with ops enabled and some pending requests."""
        # Setup config
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  ops:
    enabled: true

mcp:
  enabled: false

sessions:
  timeout_minutes: 240

confirmations:
  default_timeout_minutes: 60

logging:
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Ephemeral governance.db.
        # Slot mapping for this fixture:
        #   internal_0 (admin, auto)    -- Ops caller (governance_authorized=1 by seed)
        #   internal_2 (local_remote)   -- second pending source (write require_confirmation)
        #   external_1 (external)       -- first pending source (write require_confirmation)
        #   external_2 (external)       -- hidden client for visibility tests
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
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
                    # BL-088: seed used to grant internal_2 worker_authorized;
                    # set it explicitly now that the roster is create_client'd.
                    worker_authorized=True,
                ),
                SlotActivation(
                    slot="internal_1",
                    display_name="Local",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
            ],
            filename="governance_ops_read.db",
        )
        # AP-4: resolver reads IP bindings from governance.db, not service.yaml.
        # internal_1 replaces external_1 as the first pending source (externals
        # cannot authenticate over HTTP).
        seed_ip_bindings(governance_db, {
            "internal_0": ["127.0.0.1"], "internal_1": ["127.0.0.1"],
            "internal_2": ["127.0.0.1"],
        })

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
        )
        client = TestClient(app, client=TESTCLIENT_ADDR)
        
        # Create test file for append (append requires existing file)
        (tmp_path / "test2.txt").write_text("Existing content\n")
        
        # Create some pending requests
        # Request 1: from external_1 (visible, external, write require_confirmation)
        response1 = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "internal_1"},
            json={"path": "test1.txt", "content": "Test content 1"}
        )
        assert response1.status_code == 202
        request_id_1 = response1.json()["request_id"]
        
        # Request 2: from internal_2 (visible, local_remote, append require_confirmation).
        # NOTE: internal_0 (admin) cannot be used as second source -- admin
        # zone policy is 'allow', which would auto-execute the append (200)
        # instead of yielding pending (202). Local_remote slot keeps the
        # require_confirmation path active.
        response2 = client.post(
            "/access_append",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "test2.txt", "content": "Test content 2"}
        )
        assert response2.status_code == 202
        request_id_2 = response2.json()["request_id"]
        
        return app, client, [request_id_1, request_id_2]
    
    def test_ops_pending_list_returns_request_metadata(self, app_with_pending):
        """GET /ops/pending returns metadata for all pending requests (no payload)."""
        app, client, request_ids = app_with_pending
        
        response = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["count"] == 2
        assert len(data["pending_requests"]) == 2
        
        # Check that requests have expected fields (no payload)
        for req in data["pending_requests"]:
            assert "request_id" in req
            assert "client_id" in req
            assert "action" in req
            assert "path" in req
            assert "created_at" in req
            assert "expires_at" in req
            assert "status" in req
            # List form carries `preview` (Detail form does not).
            assert "preview" in req
            # MUST NOT have payload content
            assert "content" not in req
            assert "payload" not in req
    
    def test_ops_pending_list_empty_when_no_requests(self, tmp_path):
        """GET /ops/pending returns empty list when no pending requests."""
        # Setup minimal config (no requests created)
        config_dir = tmp_path / "config_empty"
        config_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        apply_access_migrations(tmp_path / "data" / "access.db")
        
        config_content = f"""
service:
  name: "Test"
  version: "1.0.0"
http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  ops:
    enabled: true
mcp:
  enabled: false
sessions:
  timeout_minutes: 240
confirmations:
  default_timeout_minutes: 60
logging:
  level: "INFO"
        """
        (config_dir / "service.yaml").write_text(config_content)
        
        # Ephemeral governance.db.
        # This test verifies /ops/pending returns empty list; gepetto_ui
        # (→ internal_0) is the admin slot issuing the ops call.
        governance_db = provision_test_governance_db(
            tmp_path,
            default_workspace_root=tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance_ops_empty.db",
        )
        seed_ip_bindings(governance_db, {"internal_0": ["127.0.0.1"]})

        app = create_app(
            config_dir,
            mk_db_path=governance_db,
        )
        client = TestClient(app, client=TESTCLIENT_ADDR)
        
        response = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["count"] == 0
        assert data["pending_requests"] == []
    
    def test_ops_pending_detail_returns_metadata(self, app_with_pending):
        """GET /ops/pending/{id} returns metadata without payload."""
        app, client, request_ids = app_with_pending
        
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        
        req = data["request"]
        assert req["request_id"] == request_ids[0]
        assert req["client_id"] == "internal_1"
        assert req["action"] == "write"
        assert "path" in req
        assert "created_at" in req
        assert "expires_at" in req
        assert "current_status" in req
        # Pending phase — outcome is terminal-only (Option 2): the Hub returns
        # outcome=None for pending records, the operation has no outcome yet.
        # Required-nullable wire discipline: all fields
        # always present, null when not populated.
        assert req["outcome"] is None
        assert req["failure_class"] is None
        assert req["reason"] is None
        assert req["resolved_by"] is None
        assert req["resolved_at"] is None
        # Detail form has hash + bytes fields (List form does not).
        assert isinstance(req["payload_hash"], str)
        assert req["payload_hash"]  # non-empty
        assert "target_pre_hash" in req  # required-nullable, may be None
        assert isinstance(req["payload_bytes"], int)
        # Detail form does NOT carry `preview` (preview is List-form only).
        assert "preview" not in req
        # MUST NOT have payload content
        assert "content" not in req
        assert "payload" not in req

    def test_ops_pending_detail_terminal_rejected_carries_outcome(self, app_with_pending):
        """Rejected request's detail-poll returns outcome + reason +
        resolved_by/_at fields.
        """
        app, client, request_ids = app_with_pending
        # Reject the first pending request.
        reject_response = client.post(
            f"/ops/pending/{request_ids[0]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"reason": "operator declined"},
        )
        assert reject_response.status_code == 200

        # Poll detail.
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response.status_code == 200
        req = response.json()["request"]
        assert req["current_status"] == "rejected"
        assert req["outcome"] == "rejected"
        assert req["reason"] == "operator declined"
        assert req["resolved_by"] == "internal_0"
        assert req["resolved_at"] is not None
        # failure_class stays null for rejected (only set on failed).
        assert req["failure_class"] is None

    def test_ops_pending_detail_not_found_returns_404(self, app_with_pending):
        """GET /ops/pending/{id} returns 404 for non-existent request."""
        app, client, request_ids = app_with_pending
        
        response = client.get(
            "/ops/pending/REQ-nonexistent",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 404
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "NotFound"

    # ------------------------------------------------------------------
    # Worker-Self-Read on GET /ops/pending/{id}
    # Fixture capabilities (canonical seed): internal_2 = pure worker
    # (worker=1, gov=0, owns request_ids[1]); external_1 = non-cap
    # (owns request_ids[0]); internal_0 = dual (worker=1, gov=1).
    # ------------------------------------------------------------------

    def test_worker_reads_own_request_returns_200(self, app_with_pending):
        """(a) Pure worker (internal_2) reads its OWN request via the
        worker-self-read path, without governance."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[1]}",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 200
        req = response.json()["request"]
        assert req["request_id"] == request_ids[1]
        assert req["client_id"] == "internal_2"

    def test_worker_reads_foreign_request_returns_403(self, app_with_pending):
        """(b) Pure worker reads a foreign request → 403 (owner-match fails,
        governance fallback denies)."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 403

    def test_worker_unknown_id_identical_to_foreign(self, app_with_pending):
        """(c) Anti-IDOR: a pure worker reading an unknown id gets a response
        identical to reading a foreign id — no existence leak, never 404."""
        app, client, request_ids = app_with_pending
        foreign = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        unknown = client.get(
            "/ops/pending/REQ-nonexistent",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert foreign.status_code == 403
        assert unknown.status_code == foreign.status_code
        assert unknown.json() == foreign.json()

    def test_non_worker_non_gov_returns_403(self, app_with_pending):
        """(d) A non-worker, non-governance client (external_1) is denied
        regardless of ownership."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[1]}",
            headers={"X-Access-Client-Id": "internal_1"},
        )
        assert response.status_code == 403

    def test_dual_carrier_reads_foreign_via_governance(self, app_with_pending):
        """(e) A dual carrier (internal_0: worker + governance) whose
        owner-match fails still reads a foreign request via the governance
        fallback → 200."""
        app, client, request_ids = app_with_pending
        response = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"},
        )
        assert response.status_code == 200
        assert response.json()["request"]["client_id"] == "internal_1"

    def test_worker_cannot_approve_returns_403(self, app_with_pending):
        """(f) Worker-self-read does not extend to approval: a worker
        (internal_2) attempting to approve is denied by the governance gate.
        Self-approval stays impossible."""
        app, client, request_ids = app_with_pending
        response = client.post(
            f"/ops/pending/{request_ids[1]}/approve",
            headers={"X-Access-Client-Id": "internal_2"},
        )
        assert response.status_code == 403


@pytest.fixture
def app_with_pending(tmp_path):
    """
    Fixture: App with pre-created pending requests.
    
    Returns:
        tuple: (app, client, request_ids)
        - app: FastAPI app instance
        - client: TestClient
        - request_ids: List of 2 pending request IDs [write, append]
    """
    # Setup workspace
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    
    # Setup config
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    apply_access_migrations(data_dir / "access.db")
    
    # service.yaml with Ops config
    config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"
http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  ops:
    enabled: true
mcp:
  enabled: false
sessions:
  timeout_minutes: 240
confirmations:
  default_timeout_minutes: 60
logging:
  level: "INFO"
    """
    (config_dir / "service.yaml").write_text(config_content)
    
    # Ephemeral governance.db.
    # Slot mapping for this fixture (Action endpoints):
    #   internal_0 (admin, auto, governance_authorized=1 by seed)
    #     -- Ops caller (approve/reject) and same-actor self-test source
    #   internal_2 (local_remote, write pending, governance_authorized=1)
    #     -- pending request source for both pending [write, append]
    #     -- governance_authorized=1 enables Actor!=Actor self-tests
    #        without colliding with admin's auto-approve zone policy.
    #   external_2 (external) -- hidden client for visibility tests
    governance_db = provision_test_governance_db(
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
                slot="external_2",
                display_name="Hidden",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
            # internal_1: occupied but NOT governance_authorized -- the AP-4
            # replacement for the external_2 non-governance approve/reject
            # caller (externals cannot authenticate over HTTP).
            SlotActivation(
                slot="internal_1",
                display_name="Local Non-Gov",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
        filename="governance_ops_action.db",
    )
    # AP-4: resolver reads IP bindings from governance.db, not service.yaml.
    seed_ip_bindings(governance_db, {
        "internal_0": ["127.0.0.1"], "internal_1": ["127.0.0.1"],
        "internal_2": ["127.0.0.1"],
    })

    # Create app
    app = create_app(
        config_dir,
        mk_db_path=governance_db,
    )
    client = TestClient(app, client=TESTCLIENT_ADDR)
    
    # Create test file for append (append requires existing file)
    (workspace / "pending_append.txt").write_text("Existing content\n")

    # Create 2 pending requests
    request_ids = []

    # Request 1: Write from internal_2 (local_remote, write require_confirmation)
    response1 = client.post(
        "/access_write",
        headers={"X-Access-Client-Id": "internal_2"},
        json={"path": "pending_write.txt", "content": "Test write content"}
        )
    assert response1.status_code == 202
    request_ids.append(response1.json()["request_id"])

    # Request 2: Append from internal_2 (file must exist)
    response2 = client.post(
        "/access_append",
        headers={"X-Access-Client-Id": "internal_2"},
        json={"path": "pending_append.txt", "content": "Test append content"}
    )
    assert response2.status_code == 202
    request_ids.append(response2.json()["request_id"])
    
    return app, client, request_ids


class TestOpsActionEndpoints:
    """Test Ops action endpoints (approve/reject)."""
    
    # ========================================
    # APPROVE TESTS
    # ========================================
    
    def test_ops_approve_success(self, app_with_pending):
        """Approve executes request and returns 200 with OperationResult shape."""
        app, client, request_ids = app_with_pending
        
        # Approve first pending request (internal_2 write)
        response = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        # Wire shape: OperationResult mirror
        assert data["outcome"] == "executed"
        assert data["operation"] == "approve"
        assert data["request_id"] == request_ids[0]
        # resolved_by reflects actual approver, not hardcoded "admin"
        assert data["resolved_by"] == "internal_0"
        # correlation_id moved from body to X-Request-ID response header
        assert "X-Request-ID" in response.headers
        assert "correlation_id" not in data
    
    def test_ops_approve_unauthorized_client(self, app_with_pending):
        """Client without governance_authorized returns 403 (Layer 3 authz)."""
        app, client, request_ids = app_with_pending
        
        # internal_1 is occupied but not governance_authorized (AP-4: externals
        # cannot authenticate over HTTP, so the non-gov caller is an internal).
        response = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "internal_1"}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["reason"] == "not_governance_authorized"
    
    def test_ops_approve_request_not_found(self, app_with_pending):
        """Approve non-existent request returns 404."""
        app, client, request_ids = app_with_pending
        
        response = client.post(
            "/ops/pending/REQ-nonexistent/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 404
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "NotFound"
    
    def test_ops_approve_same_actor_denied(self, app_with_pending):
        """Client cannot approve own request (Actor!=Actor invariant).
        
        Uses internal_2 (governance_authorized=True, local_remote) as both
        request source and Ops caller. internal_0 (admin) cannot serve as
        self-actor because admin zone policy 'allow' would auto-execute
        the write (200) instead of yielding pending (202).
        """
        app, client, request_ids = app_with_pending
        
        # Create request from internal_2 (governance_authorized)
        response_create = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "self.txt", "content": "Self-created"}
        )
        assert response_create.status_code == 202
        self_request_id = response_create.json()["request_id"]
        
        # Try to approve own request as internal_2
        response = client.post(
            f"/ops/pending/{self_request_id}/approve",
            headers={"X-Access-Client-Id": "internal_2"}
        )
        
        # MUST return 403 (Actor!=Actor)
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["error"] == "Forbidden"
        assert "Actor\u2260Actor" in data["reason"]
    
    def test_ops_approve_writes_file(self, app_with_pending, tmp_path):
        """Approve actually executes the write operation."""
        app, client, request_ids = app_with_pending
        
        # Get path of first pending request
        response_detail = client.get(
            f"/ops/pending/{request_ids[0]}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_detail.status_code == 200
        pending_path = response_detail.json()["request"]["path"]
        
        # Approve
        response_approve = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_approve.status_code == 200
        
        # Verify file exists
        workspace_root = tmp_path / "workspace"
        full_path = Path(workspace_root) / pending_path.lstrip('/')
        assert full_path.exists(), f"File should exist after approve: {full_path}"
        assert full_path.read_text() == "Test write content"
    
    # ========================================
    # REJECT TESTS
    # ========================================
    
    def test_ops_reject_success(self, app_with_pending):
        """Reject removes request and returns 200."""
        app, client, request_ids = app_with_pending
        
        # Reject second pending request (internal_2 append)
        response = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        # Wire shape: OperationResult mirror
        assert data["outcome"] == "rejected"
        assert data["operation"] == "reject"
        assert data["request_id"] == request_ids[1]
        # resolved_by reflects actual rejecter, not hardcoded "admin"
        assert data["resolved_by"] == "internal_0"
        # correlation_id moved from body to X-Request-ID response header
        assert "X-Request-ID" in response.headers
        assert "correlation_id" not in data
    
    def test_ops_reject_with_reason_body_propagates(self, app_with_pending):
        """Reject with structured reason body propagates reason through to result.

        The reject endpoint accepts an optional PendingRejectRequest body so
        operators (UI / Worker Bee) can attach a structured rejection reason.
        """
        app, client, request_ids = app_with_pending

        response = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
            json={"reason": "Stale draft, superseded by req X"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["outcome"] == "rejected"
        # The operator's reason propagates end-to-end through the result.
        assert data["reason"] == "Stale draft, superseded by req X"
        assert data["resolved_by"] == "internal_0"

    def test_ops_reject_without_body_defaults_reason(self, app_with_pending):
        """Reject without a body still works and now carries a default reason.

        PendingRejectRequest body stays optional on the endpoint (bodyless
        POST → 200, the backwards-compat the UI relies on). With no operator
        text supplied, the Hub fills in OPERATOR_REJECT_REASON so the consumer
        never sees a null reason; a body-supplied reason still wins.
        """
        app, client, request_ids = app_with_pending

        # POST with no body at all
        response = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["outcome"] == "rejected"
        # Bodyless reject → Hub-supplied default reason (a human declined via
        # the UI), never null.
        assert data["reason"] == "operator_rejected"


    def test_ops_reject_unauthorized_client(self, app_with_pending):
        """Client without governance_authorized returns 403 (Layer 3 authz)."""
        app, client, request_ids = app_with_pending
        
        # internal_1 is occupied but not governance_authorized (AP-4: externals
        # cannot authenticate over HTTP, so the non-gov caller is an internal).
        response = client.post(
            f"/ops/pending/{request_ids[0]}/reject",
            headers={"X-Access-Client-Id": "internal_1"}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["reason"] == "not_governance_authorized"
    
    def test_ops_reject_request_not_found(self, app_with_pending):
        """Reject non-existent request returns 404."""
        app, client, request_ids = app_with_pending
        
        response = client.post(
            "/ops/pending/REQ-nonexistent/reject",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 404
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "NotFound"
    
    def test_ops_reject_same_actor_denied(self, app_with_pending):
        """Client cannot reject own request (Actor!=Actor invariant).
        
        Uses internal_2 (governance_authorized=True, local_remote) as both
        request source and Ops caller. See test_ops_approve_same_actor_denied
        for rationale (admin's auto-approve zone policy precludes its use).
        """
        app, client, request_ids = app_with_pending
        
        # Create request from internal_2 (governance_authorized)
        response_create = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "internal_2"},
            json={"path": "self.txt", "content": "Self-created"}
        )
        assert response_create.status_code == 202
        self_request_id = response_create.json()["request_id"]
        
        # Try to reject own request as internal_2
        response = client.post(
            f"/ops/pending/{self_request_id}/reject",
            headers={"X-Access-Client-Id": "internal_2"}
        )
        
        # MUST return 403 (Actor!=Actor)
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert data["error"] == "Forbidden"
        assert "Actor\u2260Actor" in data["reason"]
    
    def test_ops_reject_removes_request(self, app_with_pending):
        """Reject actually removes the pending request."""
        app, client, request_ids = app_with_pending
        
        # Reject
        response_reject = client.post(
            f"/ops/pending/{request_ids[1]}/reject",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_reject.status_code == 200
        
        # Verify request is gone
        response_list = client.get(
            "/ops/pending",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        assert response_list.status_code == 200
        data = response_list.json()
        
        # Should only have 1 request left (we rejected request_ids[1])
        assert data["count"] == 1
        remaining_ids = [r["request_id"] for r in data["pending_requests"]]
        assert request_ids[1] not in remaining_ids
        assert request_ids[0] in remaining_ids  # First one still pending


# ============================================
# TestHttpResponseDiagnostics
# HTTP responses carry the 5 diagnostic fields
# (resolved_path, client_workspace_root, requested_path_kind,
# approval_mode, approval_outcome) on success AND non-success paths.
# ============================================


# Audit diagnostic keys suppressed from the default requester body (AP-7),
# sourced from the EC/contracts SSoT (AP-11): now 7 = the 6 S1 wrapper fields +
# race_after_access_check. race is absent on the success/pending bodies asserted
# below, so asserting it absent is vacuously true (behaviour-neutral).
from Gepetto.EC.contracts.governance_diagnostics import (  # noqa: E402
    AUDIT_DIAGNOSTIC_KEYS as _AUDIT_DIAGNOSTIC_KEYS,
)


class TestHttpDefaultOmitsDiagnostics(TestHTTPAdapter):
    """AP-7: the default HTTP requester body OMITS the audit diagnostic fields
    (HTTP has no debug surface). The functional `meta` poll/pending contract
    STAYS. Inherits TestHTTPAdapter's internal_2 fixture (read_auto_approve=True,
    write_auto_approve=False).
    """

    def test_read_success_omits_diagnostics(self):
        """A successful read (200) carries its data but none of the 6 audit
        diagnostic keys."""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "internal_2", "path": "test.txt", "lines": 10},
        )
        assert response.status_code == 200, response.json()
        data = response.json()
        assert data["status"] == "success"
        assert "content" in data  # functional payload retained
        for key in _AUDIT_DIAGNOSTIC_KEYS:
            assert key not in data, f"{key} must be suppressed on default body"

    def test_pending_write_omits_diagnostics_but_keeps_functional_meta(self):
        """A pending write (202) omits the 6 audit keys but RETAINS the
        functional contract: top-level request_id + meta.expires_in_minutes
        (the meta-stays invariant)."""
        response = self.client.post(
            "/access_write",
            json={
                "client_id": "internal_2",
                "path": "new_file.md",
                "content": "hello",
            },
        )
        assert response.status_code == 202, response.json()
        data = response.json()
        assert data["status"] == "pending_confirmation"
        # Functional fields stay.
        assert "request_id" in data
        assert "meta" in data
        assert "expires_in_minutes" in data["meta"]
        # Audit diagnostics gone.
        for key in _AUDIT_DIAGNOSTIC_KEYS:
            assert key not in data, f"{key} must be suppressed on default body"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
