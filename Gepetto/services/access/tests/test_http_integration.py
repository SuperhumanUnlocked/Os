# ---
# Header_Standard: "V1.4"
# Title: "HTTP Adapter Integration Test"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.HttpAdapter"
# FilePath: "Gepetto/services/access/tests/test_http_integration.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Integration test for HTTP adapter write-approve-execute cycle
#   using real create_app() factory and AccessService components.
# Version: "1.1.0"
# DocID: "f6a7b8c9012345678901234567def012"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.HttpAdapter"
#   - "Gepetto.Services.Access.ConfirmationHub"
#   - "Gepetto.Services.Access.WriteExecutor"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:fastapi@0.104.1"
# ---

"""
Integration Test for HTTP Adapter

Tests the complete write-approve-execute cycle using the REAL adapter stack:
1. HTTP write request → 202 pending
2. ConfirmationHub (from AccessService) has request
3. Admin approves via hub.approve_request()
4. File exists on disk (WriteExecutor integrated in hub)

Key principle: No fake apps, no fake instances. Test the real code path.
"""

import pytest
import tempfile
import shutil
import json
import yaml
from pathlib import Path
from fastapi.testclient import TestClient

# Import the REAL factory
try:
    from ..adapters.http_adapter import create_app
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.http_adapter import create_app


class TestHTTPIntegration:
    """Integration tests for HTTP adapter + confirmation flow using real stack"""
    
    def setup_method(self):
        """Create temporary workspace and configs"""
        self.temp_dir = tempfile.mkdtemp()
        self.workspace = Path(self.temp_dir)
        
        # Create test structure
        (self.workspace / "existing.txt").write_text("Original content\n")
        
        # Create config directory
        self.config_dir = self.workspace / "config"
        self.config_dir.mkdir()
        
        # Create data directory (for audit logs and pending queue)
        self.data_dir = self.workspace / "data"
        self.data_dir.mkdir()
        
        # Create pending_payloads directory
        (self.data_dir / "pending_payloads").mkdir()
        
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
                    "testclient"  # FastAPI TestClient uses this as IP
                ],
                "ip_client_binding": {
                    "127.0.0.1": ["spark_llm"],
                    "testclient": ["spark_llm"]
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
                }
            }
        }
        
        with open(self.config_dir / "clients.yaml", 'w') as f:
            yaml.dump(clients_config, f)
    
    # ============================================
    # Integration Test: Write-Approve-Execute
    # ============================================
    
    def test_write_approve_execute_cycle(self):
        """
        Test complete write cycle using REAL stack:
        1. POST /fs/write → 202 pending
        2. ConfirmationHub (from AccessService) has request
        3. Approve request via hub
        4. File exists with content (WriteExecutor integrated)
        """
        target_path = "integration_test.md"
        test_content = "# Integration Test\n\nHTTP → Confirm → Execute"
        
        # Step 1: Send write request via HTTP
        response = self.client.post(
            "/fs/write",
            json={
                "client_id": "spark_llm",
                "path": target_path,
                "content": test_content
            }
        )
        
        assert response.status_code == 202
        data = response.json()
        assert data["status"] == "pending_confirmation"
        assert "request_id" in data
        request_id = data["request_id"]
        
        # Step 2: Verify file NOT written yet
        assert not (self.workspace / target_path).exists()
        
        # Step 3: Get hub from REAL AccessService (not fake instance!)
        svc = self.app.state.access_service
        hub = svc.confirmation_hub
        
        # Verify request exists in hub
        pending_requests = hub.get_pending_requests()
        assert len(pending_requests) > 0
        assert any(r["request_id"] == request_id for r in pending_requests)
        
        # Step 4: Approve (WriteExecutor is integrated in hub)
        approve_result = hub.approve_request(request_id, approved_by="test_admin")
        assert approve_result["status"] == "success"
        
        # Step 5: Verify file written
        assert (self.workspace / target_path).exists()
        content = (self.workspace / target_path).read_text(encoding='utf-8')
        assert content == test_content
    
    # ============================================
    # Integration Test: Append
    # ============================================
    
    def test_append_approve_execute_cycle(self):
        """
        Test complete append cycle:
        1. POST /fs/append → 202 pending
        2. Approve request
        3. File content updated
        """
        target_path = "existing.txt"
        append_content = "Appended line\n"
        
        # Step 1: Send append request
        response = self.client.post(
            "/fs/append",
            json={
                "client_id": "spark_llm",
                "path": target_path,
                "content": append_content
            }
        )
        
        assert response.status_code == 202
        data = response.json()
        request_id = data["request_id"]
        
        # Step 2: Verify original content unchanged
        original = (self.workspace / target_path).read_text(encoding='utf-8')
        assert original == "Original content\n"
        
        # Step 3: Approve via real hub
        svc = self.app.state.access_service
        hub = svc.confirmation_hub
        
        approve_result = hub.approve_request(request_id, approved_by="test_admin")
        assert approve_result["status"] == "success"
        
        # Step 4: Verify content appended
        final = (self.workspace / target_path).read_text(encoding='utf-8')
        assert final == "Original content\nAppended line\n"
    
    # ============================================
    # Integration Test: Reject Flow
    # ============================================
    
    def test_write_reject_no_execution(self):
        """
        Test reject flow:
        1. POST /fs/write → 202 pending
        2. Reject request
        3. File NOT created
        """
        target_path = "reject_test.txt"
        
        # Step 1: Send write request
        response = self.client.post(
            "/fs/write",
            json={
                "client_id": "spark_llm",
                "path": target_path,
                "content": "Should not be written"
            }
        )
        
        assert response.status_code == 202
        request_id = response.json()["request_id"]
        
        # Step 2: Reject via real hub
        svc = self.app.state.access_service
        hub = svc.confirmation_hub
        
        reject_result = hub.reject_request(request_id, reason="Test rejection")
        assert reject_result["status"] == "success"
        
        # Step 3: Verify file NOT created
        assert not (self.workspace / target_path).exists()
    
    # ============================================
    # Integration Test: Audit Trail
    # ============================================
    
    def test_audit_trail_complete(self):
        """
        Verify complete audit trail for write cycle:
        - pending event (via HTTP)
        - approved/executed event (via ConfirmationHub)
        """
        target_path = "audit_test.txt"
        
        # Step 1: Write request
        response = self.client.post(
            "/fs/write",
            json={
                "client_id": "spark_llm",
                "path": target_path,
                "content": "Audit test"
            }
        )
        request_id = response.json()["request_id"]
        
        # Step 2: Approve
        svc = self.app.state.access_service
        hub = svc.confirmation_hub
        hub.approve_request(request_id, approved_by="test_admin")
        
        # Step 3: Verify audit log exists and has entries
        audit_file = self.data_dir / "access_log.jsonl"
        assert audit_file.exists()
        
        with open(audit_file) as f:
            entries = [json.loads(line) for line in f if line.strip()]
        
        # Should have at least pending and executed entries
        assert len(entries) >= 2
        
        # Find entries for this request
        related = [e for e in entries if e.get("request_id") == request_id]
        assert len(related) >= 1  # At least the executed event
    
    # ============================================
    # Integration Test: Multiple Pending Requests
    # ============================================
    
    def test_multiple_pending_requests(self):
        """
        Test multiple pending requests in queue:
        1. Create 3 write requests
        2. All pending in hub
        3. Approve first, reject second, leave third
        4. Only first file exists
        """
        # Create 3 requests
        request_ids = []
        for i in range(3):
            response = self.client.post(
                "/fs/write",
                json={
                    "client_id": "spark_llm",
                    "path": f"multi_test_{i}.txt",
                    "content": f"Content {i}"
                }
            )
            assert response.status_code == 202
            request_ids.append(response.json()["request_id"])
        
        # Get hub
        svc = self.app.state.access_service
        hub = svc.confirmation_hub
        
        # Verify all 3 pending
        pending = hub.get_pending_requests()
        assert len(pending) >= 3
        
        # Approve first
        hub.approve_request(request_ids[0], approved_by="test_admin")
        assert (self.workspace / "multi_test_0.txt").exists()
        
        # Reject second
        hub.reject_request(request_ids[1], reason="Test")
        assert not (self.workspace / "multi_test_1.txt").exists()
        
        # Third still pending (not executed)
        assert not (self.workspace / "multi_test_2.txt").exists()
        
        # Verify pending count reduced
        pending_after = hub.get_pending_requests()
        pending_ids = [r["request_id"] for r in pending_after]
        assert request_ids[0] not in pending_ids  # Approved → removed
        assert request_ids[1] not in pending_ids  # Rejected → removed
        assert request_ids[2] in pending_ids      # Still pending


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
