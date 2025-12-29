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
        
        # Create minimal configs
        self._create_test_configs()
        
        # Create app using the REAL adapter factory
        self.app = create_app(self.config_dir)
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
                    "127.0.0.1": ["spark_llm", "gepetto_router"],
                    "192.168.50.197": ["spark_llm", "gepetto_router"],
                    "testclient": ["spark_llm", "gepetto_router"]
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
        
        with open(self.config_dir / "zones.yaml", 'w') as f:
            yaml.dump(zones_config, f)
        
        # clients.yaml
        clients_config = {
            "clients": {
                "spark_llm": {
                    "type": "local_remote",
                    "description": "Spark-based LLMs",
                    "limits": {
                        "max_lines": 1000,
                        "max_bytes": 10485760,
                        "allow_full_file": False
                    }
                },
                "gepetto_router": {
                    "type": "local_remote",
                    "description": "Gepetto Router",
                    "limits": {
                        "max_lines": 1000,
                        "max_bytes": 10485760,
                        "allow_full_file": False
                    }
                }
            }
        }
        
        with open(self.config_dir / "clients.yaml", 'w') as f:
            yaml.dump(clients_config, f)
    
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
            "/fs/read_preview",
            json={"client_id": "spark_llm", "path": "test.txt", "lines": 10}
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
            "/fs/write",
            json={
                "client_id": "spark_llm",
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
            "/fs/read_preview",
            json={"client_id": "unknown_client", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "not allowed for IP" in data["reason"]
    
    def test_client_id_mismatch_returns_403(self):
        """Test that mismatched header and body client_id is rejected"""
        response = self.client.post(
            "/fs/read_preview",
            headers={"X-Access-Client-Id": "spark_llm"},
            json={"client_id": "gepetto_router", "path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 403
        data = response.json()
        assert data["status"] == "denied"
        assert "Identity mismatch" in data["reason"]
    
    def test_header_only_client_id_works(self):
        """Test that X-Access-Client-Id header alone is sufficient"""
        response = self.client.post(
            "/fs/read_preview",
            headers={"X-Access-Client-Id": "spark_llm"},
            json={"path": "test.txt", "lines": 10}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    
    def test_path_traversal_returns_400(self):
        """Test that path traversal attempts are blocked"""
        response = self.client.post(
            "/fs/read_preview",
            json={"client_id": "spark_llm", "path": "../../../etc/passwd", "lines": 10}
        )
        
        assert response.status_code == 400
        data = response.json()
        assert data["status"] == "error"
        assert "PathValidationError" in data.get("error", "")
    
    def test_list_directory(self):
        """Test directory listing"""
        response = self.client.post(
            "/fs/list",
            json={"client_id": "spark_llm", "path": ""}
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
    
    def test_workspace_endpoint(self):
        """Test /config/workspace endpoint"""
        response = self.client.get("/config/workspace")
        
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert "workspace_root" in data
        assert "allowed_roots" not in data  # Security: not exposed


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
      - "gepetto_ui"
      - "claude_desktop"
      - "hidden_client"
  ops:
    enabled: true
    visible_client_ids:
      - "gepetto_ui"
      - "claude_desktop"
    approve_client_ids:
      - "gepetto_ui"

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
        (config_dir / "zones.yaml").write_text(zones_content)
        
        # Create clients.yaml (Dict format - PolicyEngine expects clients.get(client_id))
        clients_content = """
clients:
  gepetto_ui:
    type: local_remote
  claude_desktop:
    type: external
        """
        (config_dir / "clients.yaml").write_text(clients_content)
        
        return config_dir
    
    def test_ops_routes_mounted_when_enabled(self, config_with_ops_enabled):
        """[SEMANTIC] All 5 Ops routes are mounted when ops.enabled: true."""
        from adapters.http_adapter import create_app
        
        app = create_app(config_with_ops_enabled)
        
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
        from adapters.http_adapter import create_app
        
        # Config with ops.enabled: false
        config_dir = tmp_path / "config_ops_disabled"
        config_dir.mkdir()
        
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
      - "gepetto_ui"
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
        (config_dir / "zones.yaml").write_text(zones_content)
        (config_dir / "clients.yaml").write_text("clients: []")
        
        app = create_app(config_dir)
        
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


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
