# ---
# Header_Standard: "V1.4"
# Title: "HTTP Adapter Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpAdapter"
# FilePath: "Gepetto/services/access/tests/test_http_adapter.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for HTTP adapter using create_app() factory.
#   Tests IP allowlist, client-ID binding, policy enforcement, and write confirmation.
# Version: "1.1.0"
# DocID: "e5f6a7b8c9012345678901234567def0"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.HttpAdapter"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:fastapi@0.104.1"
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

# BL-046 Slice 1 C-2: test governance.db factory
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation
from Gepetto.MK.governance.tooling import GovernanceTooling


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
        
        # Create policies directory (Phase 2.20 DI)
        self.policies_dir = self.workspace / "policies"
        self.policies_dir.mkdir()
        
        # Create minimal configs
        self._create_test_configs()
        
        # BL-046 Slice 1 C-2: build ephemeral governance.db.
        # Legacy-ID → slot mapping (identical to migrate_from_yaml):
        #   spark_llm   → internal_2 (local_remote, read auto)
        #   gepetto_ui  → internal_0 (admin, both auto)
        # BL-046 Slice 1 C-4a: bodies/headers now send slot IDs directly
        # (internal_2 / internal_0). Comments preserved for traceability.
        self.governance_db = make_test_governance_db(
            self.workspace,
            activate=[
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    policy_role="local_remote",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
                # internal_0 is already seeded with display_name='Gepetto_UI'
                # and policy_role='admin' (Seed 001 + Migration 002). We
                # only need to toggle auto-approve flags for test behaviour.
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance.db",
        )
        
        # Create app using the REAL adapter factory (with DI for
        # policies_dir AND governance DB — BL-046 Slice 1 C-2)
        self.app = create_app(
            self.config_dir,
            policies_dir=self.policies_dir,
            mk_db_path=self.governance_db,
        )
        self.client = TestClient(self.app)
    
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
            "workspace": {
                "root": str(self.workspace),
                "allowed_roots": [str(self.workspace)]
            },
            "http": {
                "enabled": True,
                "host": "0.0.0.0",
                "port": 8100,
                "allowed_ips": [
                    "127.0.0.1",
                    "192.168.50.197",
                    "testclient"  # FastAPI TestClient uses this as IP
                ],
                "ip_client_binding": {
                    "127.0.0.1": ["internal_2", "internal_0"],
                    "192.168.50.197": ["internal_2", "internal_0"],
                    "testclient": ["internal_2", "internal_0"]
                }
            },
            "logging": {
                "audit_log_path": "data/access_log.jsonl",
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
        
        # zones.yaml - uses 'policies' with client TYPES
        zones_config = {
            "zones": [
                {
                    "name": "workspace",
                    "path_prefix": "",
                    "priority": 0,
                    "policies": {
                        "local_remote": {
                            "read": "allow",
                            "write": "require_confirmation",
                            "append": "require_confirmation"
                        },
                        "admin": {
                            "read": "allow",
                            "write": "allow",
                            "append": "allow"
                        }
                    }
                }
            ]
        }
        
        with open(self.policies_dir / "zones.yaml", 'w') as f:
            yaml.dump(zones_config, f)
        
        # BL-046 Slice 1 C-2: clients.yaml no longer written here.
        # Client data is now seeded directly into the ephemeral
        # governance.db by setup_method() via make_test_governance_db.
    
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
        """Test that client_id not in ip_client_binding is rejected"""
        response = self.client.post(
            "/access_read_preview",
            json={"client_id": "unknown_client", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "not allowed for IP" in data["reason"]
    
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
    """
    Smoke tests for Ops endpoints (Phase 2.6 - WP-C1).
    
    Commit 1: Stubs return 501 when enabled.
    Commit 2: Full implementation.
    """
    
    @pytest.fixture
    def config_with_ops_enabled(self, tmp_path):
        """Test config with Ops endpoints enabled."""
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        policies_dir = tmp_path / "policies_ops"
        policies_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

workspace:
  root: "{str(tmp_path).replace(chr(92), '/')}"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  allowed_ips:
    - "127.0.0.1"
    - "testclient"  # For FastAPI TestClient
  ip_client_binding:
    "testclient":  # TestClient uses "testclient" as IP
      - "internal_0"
      - "external_1"
      - "external_2"
  ops:
    enabled: true
    visible_client_ids:
      - "internal_0"
      - "external_1"
    approve_client_ids:
      - "internal_0"

mcp:
  enabled: false

sessions:
  timeout_minutes: 240
  cleanup_interval_minutes: 60

confirmations:
  default_timeout_minutes: 60

logging:
  audit_log_path: "{str(tmp_path).replace(chr(92), '/')}/data/test_audit.jsonl"
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Create zones.yaml (correct PolicyEngine schema)
        zones_content = """
zones:
  - name: "public"
    path_prefix: ""
    description: "Default catch-all zone"
    priority: 0
    policies:
      external:
        read: allow
        write: require_confirmation
        append: require_confirmation
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation
      admin:
        read: allow
        write: allow
        append: allow
        """
        (policies_dir / "zones.yaml").write_text(zones_content)
        
        # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
        # Legacy-ID → slot mapping (post C-4a, bodies use slot IDs directly):
        #   gepetto_ui     → internal_0 (admin, both auto)
        #   claude_desktop → external_1 (external, no auto)
        #   hidden_client  → external_2 (external, no auto) — defensive
        #                    activation to match ip_client_binding above;
        #                    unused by test_ops_routes_mounted_when_enabled,
        #                    but keeps the fixture reusable.
        governance_db = make_test_governance_db(
            tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                    policy_role="external",
                    read_auto_approve=False,
                    write_auto_approve=False,
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    policy_role="external",
                    read_auto_approve=False,
                    write_auto_approve=False,
                ),
            ],
            filename="governance_ops_enabled.db",
        )
        
        return config_dir, policies_dir, governance_db
    
    def test_ops_routes_mounted_when_enabled(self, config_with_ops_enabled):
        """[SEMANTIC] All 5 Ops routes are mounted when ops.enabled: true."""
        config_dir, policies_dir, governance_db = config_with_ops_enabled
        
        app = create_app(
            config_dir,
            policies_dir=policies_dir,
            mk_db_path=governance_db,
        )
        
        # Collect all route paths
        route_paths = [route.path for route in app.routes]
        
        # All 5 Ops endpoints must be present
        expected_ops_routes = [
            "/ops/pending",
            "/ops/pending/{request_id}",
            "/ops/pending/{request_id}/approve",
            "/ops/pending/{request_id}/reject",
            "/ops/audit"
        ]
        
        for expected_route in expected_ops_routes:
            assert expected_route in route_paths, f"Route {expected_route} not mounted"
    
    def test_ops_routes_not_mounted_when_disabled(self, tmp_path):
        """[SEMANTIC] No Ops routes are mounted when ops.enabled: false."""
        # Config with ops.enabled: false
        config_dir = tmp_path / "config_ops_disabled"
        config_dir.mkdir()
        policies_dir = tmp_path / "policies_ops_disabled"
        policies_dir.mkdir()
        
        (tmp_path / "data").mkdir(exist_ok=True)
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

workspace:
  root: "{str(tmp_path).replace(chr(92), '/')}"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  allowed_ips:
    - "127.0.0.1"
    - "testclient"
  ip_client_binding:
    "testclient":
      - "internal_0"
  ops:
    enabled: false

mcp:
  enabled: false

sessions:
  timeout_minutes: 240

confirmations:
  default_timeout_minutes: 60

logging:
  audit_log_path: "{str(tmp_path).replace(chr(92), '/')}/data/test_audit.jsonl"
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Correct zones.yaml schema
        zones_content = """
zones:
  - name: "public"
    path_prefix: ""
    description: "Default zone"
    priority: 0
    policies:
      external:
        read: allow
        write: deny
        append: deny
      local_remote:
        read: allow
        write: deny
        append: deny
      admin:
        read: allow
        write: allow
        append: allow
        """
        (policies_dir / "zones.yaml").write_text(zones_content)
        
        # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
        # This test only checks route mounting; gepetto_ui (→ internal_0)
        # is activated so AccessService can start cleanly.
        governance_db = make_test_governance_db(
            tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance_ops_disabled.db",
        )
        
        app = create_app(
            config_dir,
            policies_dir=policies_dir,
            mk_db_path=governance_db,
        )
        
        # Collect all route paths
        route_paths = [route.path for route in app.routes]
        
        # NO Ops routes should be present
        ops_routes = [
            "/ops/pending",
            "/ops/pending/{request_id}",
            "/ops/pending/{request_id}/approve",
            "/ops/pending/{request_id}/reject",
            "/ops/audit"
        ]
        
        for ops_route in ops_routes:
            assert ops_route not in route_paths, f"Route {ops_route} should not be mounted when disabled"


class TestOpsReadEndpoints:
    """
    Tests for Ops Read endpoints (Phase 2.6 - WP-C1.2 Phase 1).
    
    GET /ops/pending (list)
    GET /ops/pending/{request_id} (detail)
    """
    
    @pytest.fixture
    def app_with_pending(self, tmp_path):
        """Test app with ops enabled and some pending requests."""
        # Setup config
        config_dir = tmp_path / "config_ops"
        config_dir.mkdir()
        policies_dir = tmp_path / "policies_ops"
        policies_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        
        config_content = f"""
service:
  name: "Test Access Service"
  version: "1.0.0"

workspace:
  root: "{str(tmp_path).replace(chr(92), '/')}"

http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  allowed_ips:
    - "127.0.0.1"
    - "testclient"
  ip_client_binding:
    "testclient":
      - "internal_0"
      - "internal_2"
      - "external_1"
  ops:
    enabled: true
    visible_client_ids:
      - "internal_0"
      - "internal_2"
      - "external_1"
    approve_client_ids:
      - "internal_0"

mcp:
  enabled: false

sessions:
  timeout_minutes: 240

confirmations:
  default_timeout_minutes: 60

logging:
  audit_log_path: "{str(tmp_path).replace(chr(92), '/')}/data/test_audit.jsonl"
  level: "INFO"
        """
        
        (config_dir / "service.yaml").write_text(config_content)
        
        # Zones
        zones_content = """
zones:
  - name: "public"
    path_prefix: ""
    description: "Default zone"
    priority: 0
    policies:
      external:
        read: allow
        write: require_confirmation
        append: require_confirmation
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation
      admin:
        read: allow
        write: allow
        append: allow
        """
        (policies_dir / "zones.yaml").write_text(zones_content)
        
        # BL-046 Slice 1 C-4d: ephemeral governance.db.
        # Slot mapping for this fixture:
        #   internal_0 (admin, auto)    -- Ops caller (governance_authorized=1 by seed)
        #   internal_2 (local_remote)   -- second pending source (write require_confirmation)
        #   external_1 (external)       -- first pending source (write require_confirmation)
        #   external_2 (external)       -- hidden client for visibility tests
        governance_db = make_test_governance_db(
            tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
                SlotActivation(
                    slot="internal_2",
                    display_name="Spark",
                    policy_role="local_remote",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
                SlotActivation(
                    slot="external_1",
                    display_name="Claude",
                    policy_role="external",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
                SlotActivation(
                    slot="external_2",
                    display_name="Hidden",
                    policy_role="external",
                    read_auto_approve=True,
                    write_auto_approve=False,
                ),
            ],
            filename="governance_ops_read.db",
        )
        
        app = create_app(
            config_dir,
            policies_dir=policies_dir,
            mk_db_path=governance_db,
        )
        client = TestClient(app)
        
        # Create test file for append (append requires existing file)
        (tmp_path / "test2.txt").write_text("Existing content\n")
        
        # Create some pending requests
        # Request 1: from external_1 (visible, external, write require_confirmation)
        response1 = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "external_1"},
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
    
    def test_ops_pending_list_returns_filtered_requests(self, app_with_pending):
        """GET /ops/pending returns only visible requests."""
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
            # MUST NOT have payload content
            assert "content" not in req
            assert "payload" not in req
    
    def test_ops_pending_list_empty_when_no_requests(self, tmp_path):
        """GET /ops/pending returns empty list when no pending requests."""
        # Setup minimal config (no requests created)
        config_dir = tmp_path / "config_empty"
        config_dir.mkdir()
        policies_dir = tmp_path / "policies_empty"
        policies_dir.mkdir()
        (tmp_path / "data").mkdir(exist_ok=True)
        
        config_content = f"""
service:
  name: "Test"
  version: "1.0.0"
workspace:
  root: "{str(tmp_path).replace(chr(92), '/')}"
http:
  enabled: true
  host: "127.0.0.1"
  port: 8100
  allowed_ips:
    - "127.0.0.1"
    - "testclient"
  ip_client_binding:
    "testclient":
      - "internal_0"
  ops:
    enabled: true
    visible_client_ids:
      - "internal_0"
    approve_client_ids:
      - "internal_0"
mcp:
  enabled: false
sessions:
  timeout_minutes: 240
confirmations:
  default_timeout_minutes: 60
logging:
  audit_log_path: "{str(tmp_path).replace(chr(92), '/')}/data/test_audit.jsonl"
  level: "INFO"
        """
        (config_dir / "service.yaml").write_text(config_content)
        (policies_dir / "zones.yaml").write_text("""
zones:
  - name: "public"
    path_prefix: ""
    priority: 0
    policies:
      external:
        read: allow
        write: deny
      local_remote:
        read: allow
        write: deny
      admin:
        read: allow
        write: allow
""")
        
        # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
        # This test verifies /ops/pending returns empty list; gepetto_ui
        # (→ internal_0) is the admin slot issuing the ops call.
        governance_db = make_test_governance_db(
            tmp_path,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance_ops_empty.db",
        )
        
        app = create_app(
            config_dir,
            policies_dir=policies_dir,
            mk_db_path=governance_db,
        )
        client = TestClient(app)
        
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
        assert req["client_id"] == "external_1"
        assert req["action"] == "write"
        assert "path" in req
        assert "created_at" in req
        # MUST NOT have payload content
        assert "content" not in req
        assert "payload" not in req
    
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
    
    def test_ops_pending_detail_not_visible_returns_404(self, app_with_pending):
        """GET /ops/pending/{id} returns 404 if not visible (security - no leak)."""
        app, client, request_ids = app_with_pending
        
        # Create request from external_2 (not in visible_client_ids)
        # First, we need to add external_2 to IP binding for this test
        app.state.config['http']['ip_client_binding']['testclient'].append('external_2')
        
        # Create pending from external_2
        response_hidden = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "external_2"},
            json={"path": "hidden.txt", "content": "Hidden content"}
        )
        assert response_hidden.status_code == 202
        hidden_request_id = response_hidden.json()["request_id"]
        
        # Try to access as internal_0
        response = client.get(
            f"/ops/pending/{hidden_request_id}",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        # MUST return 404 (not 403) to avoid leaking existence
        assert response.status_code == 404
        data = response.json()
        assert data["status"] == "error"
        assert data["error"] == "NotFound"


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
    policies_dir = tmp_path / "policies"
    policies_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    
    # service.yaml with Ops config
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
  ops:
    enabled: true
    visible_client_ids:
      - "internal_2"
    approve_client_ids:
      - "internal_0"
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
    
    # zones.yaml
    (policies_dir / "zones.yaml").write_text("""
zones:
  - name: "public"
    path_prefix: ""
    priority: 0
    policies:
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation
      external:
        read: allow
        write: require_confirmation
        append: require_confirmation
      admin:
        read: allow
        write: allow
""")
    
    # BL-046 Slice 1 C-4d: ephemeral governance.db.
    # Slot mapping for this fixture (Action endpoints):
    #   internal_0 (admin, auto, governance_authorized=1 by seed)
    #     -- Ops caller (approve/reject) and same-actor self-test source
    #   internal_2 (local_remote, write pending, governance_authorized=1)
    #     -- pending request source for both pending [write, append]
    #     -- governance_authorized=1 enables Actor!=Actor self-tests
    #        without colliding with admin's auto-approve zone policy.
    #   external_2 (external) -- hidden client for visibility tests
    governance_db = make_test_governance_db(
        tmp_path,
        activate=[
            SlotActivation(
                slot="internal_0",
                read_auto_approve=True,
                write_auto_approve=True,
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                policy_role="local_remote",
                read_auto_approve=True,
                write_auto_approve=False,
                governance_authorized=True,
            ),
            SlotActivation(
                slot="external_2",
                display_name="Hidden",
                policy_role="external",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
        filename="governance_ops_action.db",
    )
    
    # Create app
    app = create_app(
        config_dir,
        policies_dir=policies_dir,
        mk_db_path=governance_db,
    )
    client = TestClient(app)
    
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
    """Test Ops action endpoints (approve/reject) - Phase 2."""
    
    # ========================================
    # APPROVE TESTS
    # ========================================
    
    def test_ops_approve_success(self, app_with_pending):
        """Approve executes request and returns 200."""
        app, client, request_ids = app_with_pending
        
        # Approve first pending request (internal_2 write)
        response = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "executed"
        assert data["request_id"] == request_ids[0]
        assert "correlation_id" in data
        assert data["message"] == "Request approved and executed"
    
    def test_ops_approve_unauthorized_client(self, app_with_pending):
        """Client without governance_authorized returns 403 (Layer 3 authz, BL-046 C-3)."""
        app, client, request_ids = app_with_pending
        
        # Mutate IP binding to allow external_2 (governance_authorized=0 by seed default)
        app.state.config['http']['ip_client_binding']['testclient'].append('external_2')
        
        # Try to approve with external_2 (not governance_authorized)
        response = client.post(
            f"/ops/pending/{request_ids[0]}/approve",
            headers={"X-Access-Client-Id": "external_2"}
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
    
    def test_ops_approve_request_not_visible(self, app_with_pending):
        """Approve request from external_2 returns 404 (no leak)."""
        app, client, request_ids = app_with_pending
        
        # IP binding mutation: allow external_2 to send requests from
        # the TestClient IP. (Governance registration of external_2 as
        # external slot happens in the app_with_pending fixture; BL-046
        # Slice 1 C-2 removed the clients_config mutation that used to
        # live here.)
        app.state.config['http']['ip_client_binding']['testclient'].append('external_2')
        
        # Create pending from external_2
        response_hidden = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "external_2"},
            json={"path": "hidden.txt", "content": "Hidden content"}
        )
        assert response_hidden.status_code == 202
        hidden_request_id = response_hidden.json()["request_id"]
        
        # Try to approve as internal_0 (request not visible)
        response = client.post(
            f"/ops/pending/{hidden_request_id}/approve",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        # MUST return 404 (not 403) to avoid leaking existence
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
        
        # Create request from internal_2 (already in visible_client_ids, governance_authorized)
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
    
    def test_ops_approve_writes_file(self, app_with_pending):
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
        workspace_root = app.state.config["workspace"]["root"]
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
        assert data["status"] == "rejected"
        assert data["request_id"] == request_ids[1]
        assert "correlation_id" in data
        assert data["message"] == "Request rejected and removed"
    
    def test_ops_reject_unauthorized_client(self, app_with_pending):
        """Client without governance_authorized returns 403 (Layer 3 authz, BL-046 C-3)."""
        app, client, request_ids = app_with_pending
        
        # Mutate IP binding to allow external_2 (governance_authorized=0 by seed default)
        app.state.config['http']['ip_client_binding']['testclient'].append('external_2')
        
        # Try to reject with external_2 (not governance_authorized)
        response = client.post(
            f"/ops/pending/{request_ids[0]}/reject",
            headers={"X-Access-Client-Id": "external_2"}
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
    
    def test_ops_reject_request_not_visible(self, app_with_pending):
        """Reject request from external_2 returns 404 (no leak)."""
        app, client, request_ids = app_with_pending
        
        # IP binding mutation: allow external_2 to send requests from
        # the TestClient IP. (Governance registration of external_2 as
        # external slot happens in the app_with_pending fixture; BL-046
        # Slice 1 C-2 removed the clients_config mutation that used to
        # live here.)
        app.state.config['http']['ip_client_binding']['testclient'].append('external_2')
        
        # Create pending from external_2
        response_hidden = client.post(
            "/access_write",
            headers={"X-Access-Client-Id": "external_2"},
            json={"path": "hidden.txt", "content": "Hidden content"}
        )
        assert response_hidden.status_code == 202
        hidden_request_id = response_hidden.json()["request_id"]
        
        # Try to reject as internal_0 (request not visible)
        response = client.post(
            f"/ops/pending/{hidden_request_id}/reject",
            headers={"X-Access-Client-Id": "internal_0"}
        )
        
        # MUST return 404 (not 403) to avoid leaking existence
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
        
        # Create request from internal_2 (already in visible_client_ids, governance_authorized)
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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
