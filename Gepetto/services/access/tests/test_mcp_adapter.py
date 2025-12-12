# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access"
# FilePath: "Gepetto/services/access/tests/test_mcp_adapter.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for MCP adapter including session checks, policy enforcement,
#   and response formatting.
# Version: "0.1.0"
# DocID: "d4e5f6a7b8c9012345678901234567de"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Unit Tests for MCP Adapter

Tests handler functions without running actual MCP server:
- Session check for external clients
- Policy enforcement
- Response formatting
- Audit logging
"""

import pytest
import tempfile
import shutil
import json
from pathlib import Path
from unittest.mock import Mock, patch

# Import with flexible package/script handling
try:
    from ..adapters.mcp_adapter import MCPAdapter
    from ..file_ops import ClientLimits
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).parent.parent))
    from adapters.mcp_adapter import MCPAdapter
    from file_ops import ClientLimits


class TestMCPAdapter:
    """Test MCP Adapter handler functions"""
    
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
        
        # Create minimal configs
        self._create_test_configs()
        
        # Create data directory
        (self.workspace / "data").mkdir()
        
        # Setup audit log in temp workspace
        audit_file = self.workspace / "data" / "access_log.jsonl"
        audit_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Mock environment
        with patch.dict('os.environ', {'ACCESS_CLIENT_ID': 'test_client'}):
            # Initialize adapter with test config
            with patch('adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = self.workspace
                self.adapter = MCPAdapter('claude_desktop', audit_log_path=audit_file)
    
    def teardown_method(self):
        """Cleanup temporary workspace"""
        shutil.rmtree(self.temp_dir)
    
    def _create_test_configs(self):
        """Create minimal test configurations"""
        # service.yaml
        service_config = {
            'service': {
                'name': 'Test Access Service',
                'version': '0.1.0'
            },
            'workspace': {
                'root': str(self.workspace)
            },
            'sessions': {
                'timeout_minutes': 240
            },
            'logging': {
                'audit_log_path': 'data/access_log.jsonl',
                'level': 'INFO',
                'audit': {
                    'store_absolute_paths': False
                }
            }
        }
        
        with open(self.config_dir / 'service.yaml', 'w') as f:
            import yaml
            yaml.dump(service_config, f)
        
        # clients.yaml
        clients_config = {
            'clients': {
                'claude_desktop': {
                    'type': 'external',
                    'limits': {
                        'max_lines': 10,
                        'max_bytes': 1000,
                        'allow_full_file': False
                    },
                    'confirmation': {
                        'read': 'auto',
                        'write': 'always'
                    }
                },
                'local_client': {
                    'type': 'local',
                    'limits': {
                        'max_lines': 0,
                        'max_bytes': 0,
                        'allow_full_file': True
                    },
                    'confirmation': {
                        'read': 'auto',
                        'write': 'require'
                    }
                }
            }
        }
        
        with open(self.config_dir / 'clients.yaml', 'w') as f:
            import yaml
            yaml.dump(clients_config, f)
        
        # zones.yaml
        zones_config = {
            'zones': [
                {
                    'name': 'default',
                    'path_prefix': '',
                    'priority': 0,
                    'policies': {
                        'external': {
                            'read': 'allow',
                            'write': 'deny'
                        },
                        'local_remote': {
                            'read': 'allow',
                            'write': 'require_confirmation'
                        }
                    }
                }
            ]
        }
        
        with open(self.config_dir / 'zones.yaml', 'w') as f:
            import yaml
            yaml.dump(zones_config, f)
    
    def test_adapter_initialization(self):
        """Adapter should initialize with valid client_id"""
        assert self.adapter.client_id == 'claude_desktop'
        assert self.adapter.client_type == 'external'
        assert isinstance(self.adapter.client_limits, ClientLimits)
    
    def test_session_check_external_no_session(self):
        """External client without session should get session_required"""
        result = self.adapter._check_session()
        
        assert result is not None
        assert result['status'] == 'session_required'
        assert 'session_id' in result
    
    def test_session_check_external_with_session(self):
        """External client with active session should pass"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        result = self.adapter._check_session()
        
        assert result is None  # No error = session valid
    
    def test_handle_list_no_session(self):
        """List without session should return session_required"""
        result = self.adapter.handle_list(".")
        
        assert result['status'] == 'session_required'
        assert 'session_id' in result
    
    def test_handle_list_with_session(self):
        """List with active session should work"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        result = self.adapter.handle_list(".")
        
        assert result['status'] == 'success'
        assert 'files' in result
        assert 'directories' in result
    
    def test_handle_read_preview_no_session(self):
        """Read without session should return session_required"""
        result = self.adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'session_required'
    
    def test_handle_read_preview_with_session(self):
        """Read with active session should work"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        result = self.adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']
    
    def test_limit_enforcement(self):
        """Limits should be enforced for external clients"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        # Client has max_lines=10
        result = self.adapter.handle_read_preview("test.txt", lines=100)
        
        assert result['status'] == 'success'
        assert result['lines_returned'] <= 10
    
    def test_path_escape_prevention(self):
        """Path escape attempts should be denied"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        result = self.adapter.handle_read_preview("../etc/passwd", lines=10)
        
        assert result['status'] == 'denied'
        assert 'escape' in result['reason'].lower()
    
    def test_audit_log_written(self):
        """Audit log should be written to file for operations"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        # Perform operation
        self.adapter.handle_read_preview("test.txt", lines=5)
        
        # Verify audit file was written
        assert self.adapter.audit_log_path.exists(), "Audit log file should exist"
        
        lines = self.adapter.audit_log_path.read_text(encoding="utf-8").splitlines()
        assert lines, "At least one audit entry should exist"
        
        # Parse last entry
        last_entry = json.loads(lines[-1])
        
        # Verify audit content
        assert last_entry['client_id'] == 'claude_desktop'
        assert last_entry['tool'] == 'access_read_preview'
        assert last_entry['result'] == 'success'
        assert last_entry['action'] == 'read'
        assert last_entry['path'] == 'test.txt'
    
    def test_response_format(self):
        """Response should follow spec format"""
        # Create active session
        session_id = self.adapter.session_manager.create_session('claude_desktop')
        
        result = self.adapter.handle_read_preview("test.txt", lines=2)
        
        # Check required fields
        assert 'status' in result
        assert 'path' in result
        assert 'content' in result
        assert 'lines_returned' in result
        assert 'total_lines' in result
        assert 'truncated' in result
        
        # Path should be relative (no absolute paths for external)
        assert not result['path'].startswith('D:')
        assert not result['path'].startswith('C:')


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
