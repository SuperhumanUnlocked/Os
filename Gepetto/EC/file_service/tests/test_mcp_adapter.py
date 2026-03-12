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
        
        # Create policies directory (Phase 2.20 DI)
        self.policies_dir = self.workspace / "policies"
        self.policies_dir.mkdir()
        
        # Create minimal configs
        self._create_test_configs()
        
        # Create data directory
        (self.workspace / "data").mkdir()
        
        # Setup audit log in temp workspace
        audit_file = self.workspace / "data" / "access_log.jsonl"
        audit_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Mock environment (GEPETTO_POLICIES_DIR for DI)
        env_patch = {
            'ACCESS_CLIENT_ID': 'test_client',
            'GEPETTO_POLICIES_DIR': str(self.policies_dir)
        }
        with patch.dict('os.environ', env_patch):
            # Initialize adapter with test config
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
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
                    'type': 'local_remote',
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
        
        with open(self.policies_dir / 'clients.yaml', 'w') as f:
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
                            'write': 'require_confirmation',  # Changed from 'deny' for write tests
                            'append': 'require_confirmation'
                        },
                        'local_remote': {
                            'read': 'allow',
                            'write': 'require_confirmation'
                        }
                    }
                }
            ]
        }
        
        with open(self.policies_dir / 'zones.yaml', 'w') as f:
            import yaml
            yaml.dump(zones_config, f)
    
    def test_adapter_initialization(self):
        """Adapter should initialize with valid client_id"""
        assert self.adapter.client_id == 'claude_desktop'
        assert self.adapter.client_type == 'external'
        assert isinstance(self.adapter.client_limits, ClientLimits)
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_session_enforcement_list_no_session(self, mock_sleep):
        """External client without session gets session_required via handle_list"""
        result = self.adapter.handle_list(".")
        
        assert result['status'] == 'session_required'
        assert 'session_id' in result
    
    def _create_session(self, adapter=None):
        """Helper: create session with current root_revision"""
        a = adapter or self.adapter
        rev = a.access_service.session_store.get_current_root_revision()
        return a.access_service.session_manager.create_session('claude_desktop', rev)
    
    def test_session_enforcement_read_preview_with_session(self):
        """External client with active session can use handle_read_preview"""
        # Create session via AccessService
        session_id = self._create_session()
        
        result = self.adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_handle_list_no_session(self, mock_sleep):
        """List without session should return session_required"""
        result = self.adapter.handle_list(".")
        
        assert result['status'] == 'session_required'
        assert 'session_id' in result
    
    def test_handle_list_with_session(self):
        """List with active session should work"""
        # Create active session
        session_id = self._create_session()
        
        result = self.adapter.handle_list(".")
        
        assert result['status'] == 'success'
        assert 'files' in result
        assert 'directories' in result
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_handle_read_preview_no_session(self, mock_sleep):
        """Read without session should return session_required"""
        result = self.adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'session_required'
    
    def test_handle_read_preview_with_session(self):
        """Read with active session should work"""
        # Create active session
        session_id = self._create_session()
        
        result = self.adapter.handle_read_preview("test.txt", lines=5)
        
        assert result['status'] == 'success'
        assert 'content' in result
        assert 'Line 1' in result['content']
    
    def test_limit_enforcement(self):
        """Limits should be enforced for external clients"""
        # Create session first
        self._create_session()
        
        # Client has max_lines=10
        result = self.adapter.handle_read_preview("test.txt", lines=100)
        
        assert result['status'] == 'success'
        assert result['lines_returned'] <= 10
    
    def test_path_escape_prevention(self):
        """Path escape attempts should be denied"""
        # Create session first
        self._create_session()
        
        result = self.adapter.handle_read_preview("../etc/passwd", lines=10)
        
        assert result['status'] == 'denied'
        assert 'boundary' in result['reason'].lower() or 'escape' in result['reason'].lower()
    
    def test_audit_log_written(self):
        """Audit log should be written to file for operations"""
        # Create session first
        self._create_session()
        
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
        # Create session first
        self._create_session()
        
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


    # ============================================================================
    # ACCESS-3: Write-Tool Tests
    # ============================================================================
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_external_client_pending(self, mock_sleep):
        """Test that access_write with external client creates pending request"""
        result = self.adapter.handle_write("test_write.txt", "New Content")
        
        # External clients should get pending (NEVER direct execution!)
        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        assert result['request_id'].startswith('req_')
        assert 'expires_in_minutes' in result
        
        # Verify audit log
        lines = self.adapter.audit_log_path.read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'write'
        assert last_entry['result'] == 'pending'
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_admin_client_also_pending(self, mock_sleep):
        """Test that even admin via MCP gets pending (no direct execution!)"""
        # NOTE: This is CRITICAL security - even admin via MCP must go through confirmation
        
        # Create local_client adapter (which could be admin-like)
        audit_file = self.workspace / "data" / "local_access_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(self.policies_dir)}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = self.workspace
                local_adapter = MCPAdapter('local_client', audit_log_path=audit_file)
        
        result = local_adapter.handle_write("test_admin.txt", "Admin Content")
        
        # EVEN local_client should get pending via MCP!
        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_denied_zone(self, mock_sleep):
        """Write to denied zone must be rejected by policy (never reach pending)"""
        # Add a denied zone to config
        zones_config = {
            'zones': [
                {
                    'name': 'denied_zone',
                    'path_prefix': 'secrets/',
                    'priority': 100,
                    'policies': {
                        'external': {'read': 'deny', 'write': 'deny'},
                        'local_remote': {'read': 'deny', 'write': 'deny'}
                    }
                },
                {
                    'name': 'default',
                    'path_prefix': '',
                    'priority': 0,
                    'policies': {
                        'external': {'read': 'allow', 'write': 'deny'},
                        'local_remote': {'read': 'allow', 'write': 'require_confirmation'}
                    }
                }
            ]
        }
        
        with open(self.policies_dir / 'zones.yaml', 'w') as f:
            import yaml
            yaml.dump(zones_config, f)
        
        # Reinitialize adapter with updated config
        audit_file = self.workspace / "data" / "denied_access_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(self.policies_dir)}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = self.workspace
                adapter = MCPAdapter('claude_desktop', audit_log_path=audit_file)
        
        result = adapter.handle_write("secrets/password.txt", "Secret Content")
        
        # Should be denied by policy — must NEVER reach pending_confirmation
        assert result['status'] == 'denied'
        assert 'policy_deny' in result.get('reason', '').lower() or 'denied' in result.get('reason', '').lower()
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_write_allowed_zone_still_pending(self, mock_sleep):
        """Write in allowed zone must still go through pending_confirmation"""
        # Default zone already allows writes (require_confirmation)
        result = self.adapter.handle_write("test_allowed.txt", "Content")
        
        # Should be pending, NOT direct execution
        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_append_denied_zone(self, mock_sleep):
        """Append to denied zone must be rejected by policy"""
        # Create target file
        secrets_dir = self.workspace / "secrets"
        secrets_dir.mkdir(exist_ok=True)
        (secrets_dir / "log.txt").write_text("existing content", encoding='utf-8')
        
        # Add denied zone
        zones_config = {
            'zones': [
                {
                    'name': 'denied_zone',
                    'path_prefix': 'secrets/',
                    'priority': 100,
                    'policies': {
                        'external': {'read': 'deny', 'write': 'deny', 'append': 'deny'},
                        'local_remote': {'read': 'deny', 'write': 'deny', 'append': 'deny'}
                    }
                },
                {
                    'name': 'default',
                    'path_prefix': '',
                    'priority': 0,
                    'policies': {
                        'external': {'read': 'allow', 'write': 'require_confirmation', 'append': 'require_confirmation'},
                        'local_remote': {'read': 'allow', 'write': 'require_confirmation'}
                    }
                }
            ]
        }
        
        with open(self.policies_dir / 'zones.yaml', 'w') as f:
            import yaml
            yaml.dump(zones_config, f)
        
        # Reinitialize adapter with denied zone
        audit_file = self.workspace / "data" / "denied_append_log.jsonl"
        env_patch = {'GEPETTO_POLICIES_DIR': str(self.policies_dir)}
        with patch.dict('os.environ', env_patch):
            with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
                mock_path.return_value.parent.parent = self.workspace
                adapter = MCPAdapter('claude_desktop', audit_log_path=audit_file)
        
        result = adapter.handle_append("secrets/log.txt", "\nappended")
        
        # Should be denied by policy — must NEVER reach pending_confirmation
        assert result['status'] == 'denied'
        assert 'policy_deny' in result.get('reason', '').lower() or 'denied' in result.get('reason', '').lower()
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_access_append_external_client_pending(self, mock_sleep):
        """Test that access_append with external client creates pending request"""
        # Create target file first
        target_file = self.workspace / "append_test.txt"
        target_file.write_text("Original Content", encoding='utf-8')
        
        result = self.adapter.handle_append("append_test.txt", "\nAppended Content")
        
        # Should get pending
        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        
        # Verify audit log
        lines = self.adapter.audit_log_path.read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'append'
        assert last_entry['result'] == 'pending'
    
    def test_access_append_nonexistent_file_denied(self):
        """Test that append to non-existent file is denied"""
        result = self.adapter.handle_append("nonexistent.txt", "Content")
        
        # Should be denied (append requires existing file)
        assert result['status'] == 'denied'
        assert 'file_not_found' in result['reason'].lower() or 'non-existent' in result['reason'].lower() or 'not found' in result['reason'].lower()
        
        # Verify audit log
        lines = self.adapter.audit_log_path.read_text(encoding="utf-8").splitlines()
        last_entry = json.loads(lines[-1])
        assert last_entry['action'] == 'append'
        assert last_entry['result'] == 'denied'
    
    @patch('time.sleep')  # B1: prevent real polling delay
    def test_target_pre_hash_calculated_for_write(self, mock_sleep):
        """Test that target_pre_hash is calculated when file exists for write"""
        # Create existing target file
        target_file = self.workspace / "existing.txt"
        target_file.write_text("Existing Content", encoding='utf-8')
        
        # Mock confirmation_hub to capture request
        requests_captured = []
        original_create = self.adapter.confirmation_hub.create_request
        
        def capture_request(*args, **kwargs):
            requests_captured.append(kwargs)
            return original_create(*args, **kwargs)
        
        self.adapter.confirmation_hub.create_request = capture_request
        
        # Write to existing file
        result = self.adapter.handle_write("existing.txt", "New Content")
        
        # Verify target_pre_hash was set
        assert len(requests_captured) == 1
        assert 'target_pre_hash' in requests_captured[0]
        assert requests_captured[0]['target_pre_hash'] is not None
        assert requests_captured[0]['target_pre_hash'].startswith('sha256:')


    # ============================================================================
    # Phase 2.10d: JIT Config Freshness Tests
    # ============================================================================
    
    def test_jit_reload_on_workspace_root_change(self):
        """Config change in service.yaml triggers reload on next tool call"""
        import yaml
        
        # Create session so we get past session gate
        self._create_session()
        
        # Verify initial root
        original_root = str(self.adapter.access_service.workspace_root)
        assert original_root == str(self.workspace)
        
        # Create a new workspace directory
        new_workspace = Path(self.temp_dir) / "new_root"
        new_workspace.mkdir()
        (new_workspace / "marker.txt").write_text("I am new root")
        
        # Modify service.yaml to point to new root
        service_yaml = self.config_dir / "service.yaml"
        with open(service_yaml, 'r') as f:
            config = yaml.safe_load(f)
        config['workspace']['root'] = str(new_workspace)
        with open(service_yaml, 'w') as f:
            yaml.dump(config, f)
        
        # Next tool call should pick up the change via JIT check
        # (session will be invalid after reload, so we get session_required)
        result = self.adapter.handle_list(".")
        
        # Verify the adapter reloaded — workspace_root should be new
        assert str(self.adapter.access_service.workspace_root) == str(new_workspace)
        # file_ops should also point to new root
        assert str(self.adapter.file_ops.workspace_root) == str(new_workspace)
    
    def test_jit_no_reload_when_config_unchanged(self):
        """No reload triggered when service.yaml has not changed"""
        import yaml
        
        # Record initial signature
        initial_sig = self.adapter._last_config_sig
        
        # Call ensure_config_freshness
        self.adapter._ensure_config_freshness()
        
        # Signature should be unchanged (no reload happened)
        assert self.adapter._last_config_sig == initial_sig
    
    def test_jit_fail_open_on_bad_config(self):
        """Bad config file should not crash adapter (fail-open)"""
        # Write invalid YAML to service.yaml
        service_yaml = self.config_dir / "service.yaml"
        service_yaml.write_text("{{{{ invalid yaml !@#$", encoding='utf-8')
        
        # Record current root before bad reload attempt
        old_root = str(self.adapter.access_service.workspace_root)
        
        # Should not raise — fail-open keeps old config
        self.adapter._ensure_config_freshness()
        
        # Root should be unchanged (old config kept)
        assert str(self.adapter.access_service.workspace_root) == old_root
    
    def test_all_handlers_call_ensure_config_freshness(self):
        """Every handle_* method must call _ensure_config_freshness as first action.
        
        Enforcement test: prevents regression when new handlers are added.
        """
        import inspect
        
        handler_methods = [
            name for name in dir(self.adapter)
            if name.startswith('handle_') and callable(getattr(self.adapter, name))
        ]
        
        # Must have at least the 6 known handlers
        assert len(handler_methods) >= 6, (
            f"Expected at least 6 handle_* methods, found {len(handler_methods)}: {handler_methods}"
        )
        
        for method_name in handler_methods:
            method = getattr(self.adapter, method_name)
            source = inspect.getsource(method)
            assert '_ensure_config_freshness()' in source, (
                f"{method_name} does not call _ensure_config_freshness()! "
                f"All handlers must check config freshness before execution."
            )


    # ============================================================================
    # B1: Approval Polling Tests (Phase 2.20b)
    # ============================================================================
    
    @patch('time.sleep')
    def test_session_poll_approved(self, mock_sleep):
        """T1: Session approved within polling timeout returns file content"""
        from Gepetto.EC.file_service.access_service import AccessDecision
        
        self._create_session()  # will be found on 3rd check_access call
        
        # First call (real): session_required. Then mock to simulate approval.
        call_count = [0]
        original_check = self.adapter.access_service.check_access
        
        def mock_check_access(client_id, action, path):
            call_count[0] += 1
            if call_count[0] <= 2:
                return AccessDecision(
                    status="session_required",
                    client_id=client_id,
                    client_type="external",
                    action=action,
                    path=path,
                    reason="no_active_session",
                    meta={"request_created": True}
                )
            return original_check(client_id, action, path)
        
        self.adapter.access_service.check_access = mock_check_access
        
        result = self.adapter.handle_read_preview("test.txt")
        
        assert result['status'] == 'success'
        assert 'content' in result
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(3)  # SESSION_POLL_INTERVAL
    
    @patch('time.sleep')
    def test_session_poll_timeout(self, mock_sleep):
        """T2: Session not approved within timeout returns session_required"""
        from Gepetto.EC.file_service.access_service import AccessDecision
        
        # Always return session_required
        self.adapter.access_service.check_access = Mock(
            return_value=AccessDecision(
                status="session_required",
                client_id="claude_desktop",
                client_type="external",
                action="read_preview",
                path="test.txt",
                reason="no_active_session",
                meta={"request_created": True}
            )
        )
        
        result = self.adapter.handle_read_preview("test.txt")
        
        assert result['status'] == 'session_required'
        # Should have polled SESSION_POLL_MAX / SESSION_POLL_INTERVAL times
        expected_polls = self.adapter.SESSION_POLL_MAX // self.adapter.SESSION_POLL_INTERVAL
        assert mock_sleep.call_count == expected_polls
    
    @patch('time.sleep')
    def test_session_poll_denied_during_poll(self, mock_sleep):
        """T3: Session check returns denied during poll (not infinite loop)"""
        from Gepetto.EC.file_service.access_service import AccessDecision
        
        call_count = [0]
        
        def mock_check_access(client_id, action, path):
            call_count[0] += 1
            if call_count[0] <= 1:
                return AccessDecision(
                    status="session_required",
                    client_id=client_id,
                    client_type="external",
                    action=action,
                    path=path,
                    reason="no_active_session",
                    meta={"request_created": True}
                )
            return AccessDecision(
                status="denied",
                client_id=client_id,
                client_type="external",
                action=action,
                path=path,
                reason="policy_deny"
            )
        
        self.adapter.access_service.check_access = mock_check_access
        
        result = self.adapter.handle_read_preview("test.txt")
        
        assert result['status'] == 'denied'
        assert mock_sleep.call_count == 1  # Resolved on first poll
    
    @patch('time.sleep')
    def test_write_poll_approved(self, mock_sleep):
        """T4: Write approved during polling returns executed"""
        # Let the real create_request happen, then mock the poll
        poll_count = [0]
        original_reload = self.adapter.confirmation_hub.reload
        original_get = self.adapter.confirmation_hub.get_request
        
        def mock_reload():
            original_reload()
        
        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return None  # Cleaned up after execution
            return {"status": "pending", "request_id": request_id}
        
        self.adapter.confirmation_hub.reload = mock_reload
        self.adapter.confirmation_hub.get_request = mock_get_request
        
        result = self.adapter.handle_write("test_poll.txt", "Content")
        
        assert result['status'] == 'executed'
        assert 'request_id' in result
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(5)  # WRITE_POLL_INTERVAL
    
    @patch('time.sleep')
    def test_write_poll_rejected(self, mock_sleep):
        """T5: Write rejected during polling returns rejected with reason"""
        poll_count = [0]
        
        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return {
                    "status": "rejected",
                    "request_id": request_id,
                    "reason": "manually_rejected"
                }
            return {"status": "pending", "request_id": request_id}
        
        self.adapter.confirmation_hub.reload = Mock()
        self.adapter.confirmation_hub.get_request = mock_get_request
        
        result = self.adapter.handle_write("test_reject.txt", "Content")
        
        assert result['status'] == 'rejected'
        assert result['reason'] == 'manually_rejected'
    
    @patch('time.sleep')
    def test_write_poll_timeout(self, mock_sleep):
        """T6: Write not approved within timeout returns pending_confirmation"""
        self.adapter.confirmation_hub.reload = Mock()
        self.adapter.confirmation_hub.get_request = Mock(
            return_value={"status": "pending"}
        )
        
        result = self.adapter.handle_write("test_timeout.txt", "Content")
        
        assert result['status'] == 'pending_confirmation'
        assert 'request_id' in result
        expected_polls = self.adapter.WRITE_POLL_MAX // self.adapter.WRITE_POLL_INTERVAL
        assert mock_sleep.call_count == expected_polls
    
    @patch('time.sleep')
    def test_write_poll_expired(self, mock_sleep):
        """T7: Write request expired during polling returns expired"""
        poll_count = [0]
        
        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return {"status": "expired", "request_id": request_id}
            return {"status": "pending", "request_id": request_id}
        
        self.adapter.confirmation_hub.reload = Mock()
        self.adapter.confirmation_hub.get_request = mock_get_request
        
        result = self.adapter.handle_write("test_expired.txt", "Content")
        
        assert result['status'] == 'expired'
    
    @patch('time.sleep')
    def test_no_polling_on_denied(self, mock_sleep):
        """T8: Denied read does NOT trigger polling (DR-1)"""
        from Gepetto.EC.file_service.access_service import AccessDecision
        
        self.adapter.access_service.check_access = Mock(
            return_value=AccessDecision(
                status="denied",
                client_id="claude_desktop",
                client_type="external",
                action="read_preview",
                path="test.txt",
                reason="policy_deny"
            )
        )
        
        result = self.adapter.handle_read_preview("test.txt")
        
        assert result['status'] == 'denied'
        mock_sleep.assert_not_called()  # No polling for terminal errors
    
    @patch('time.sleep')
    def test_append_poll_approved(self, mock_sleep):
        """T9: Append approved during polling returns executed"""
        # Create target file (append requires existing file)
        (self.workspace / "append_poll.txt").write_text("Original", encoding='utf-8')
        
        poll_count = [0]
        
        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return None  # Cleaned up after execution
            return {"status": "pending", "request_id": request_id}
        
        self.adapter.confirmation_hub.reload = Mock()
        self.adapter.confirmation_hub.get_request = mock_get_request
        
        result = self.adapter.handle_append("append_poll.txt", "\nAppended")
        
        assert result['status'] == 'executed'
        assert mock_sleep.call_count >= 1
        mock_sleep.assert_called_with(5)  # WRITE_POLL_INTERVAL
    
    @patch('time.sleep')
    def test_write_poll_execution_failed(self, mock_sleep):
        """T10: Write execution_failed during polling returns terminal state"""
        poll_count = [0]
        
        def mock_get_request(request_id):
            poll_count[0] += 1
            if poll_count[0] >= 2:
                return {
                    "status": "execution_failed",
                    "request_id": request_id
                }
            return {"status": "pending", "request_id": request_id}
        
        self.adapter.confirmation_hub.reload = Mock()
        self.adapter.confirmation_hub.get_request = mock_get_request
        
        result = self.adapter.handle_write("test_fail.txt", "Content")
        
        assert result['status'] == 'execution_failed'


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
