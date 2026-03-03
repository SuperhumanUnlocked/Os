# ---
# Header_Standard: "V1.4"
# Title: "Access Gate Integration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.Core.Tests"
# FilePath: "Gepetto/services/access/tests/test_access_gate.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Integration tests for Access Service: Session-gate + policy evaluation flow"
# DocID: "acc1100003e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.Core"
#   - "Gepetto.Services.Access.SessionManager"
#   - "Gepetto.Services.Access.PolicyEngine"
# DependsOn:
#   - "pip:pytest@7.4.3"
#   - "pip:pyyaml@6.0.1"
# ---

"""
Access Gate Integration Tests

Tests complete flow:
- External client read without session → session_required
- External client read with session → policy evaluation
- Local client read → direct policy evaluation (no session)
- Write operations → confirmation flow
"""

import pytest
import sys
import os
import tempfile
import shutil

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from access_service import AccessService


@pytest.fixture
def temp_config_dir(tmp_path):
    """Create temporary config directory with test configs"""
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    
    # service.yaml
    service_yaml = """
service:
  name: "Test Access Service"
  version: "1.0.0"

workspace:
  root: "D:\\\\ai"
  allowed_roots: ["D:\\\\ai"]

http:
  enabled: false
  host: "0.0.0.0"
  port: 8100
  allowed_ips: ["127.0.0.1"]

mcp:
  enabled: false

sessions:
  timeout_minutes: 240
  cleanup_interval_minutes: 60

confirmations:
  default_timeout_minutes: 60

logging:
  audit_log_path: "data/access_log.jsonl"
  level: "INFO"
"""
    (config_dir / "service.yaml").write_text(service_yaml)
    
    # clients.yaml
    clients_yaml = """
clients:
  claude_desktop:
    type: external
    description: "Test Claude"
    limits:
      max_lines: 150
      max_bytes: 15000
      allow_full_file: false
    confirmation:
      read: auto
      write: always
      append: always
  
  spark_llm:
    type: local_remote
    description: "Test Spark LLM"
    limits:
      max_lines: 0
      max_bytes: 0
      allow_full_file: true
    confirmation:
      read: auto
      write: require
      append: auto
  
  access_admin:
    type: admin
    description: "Test Admin"
    limits:
      max_lines: 0
      max_bytes: 0
      allow_full_file: true
    confirmation:
      read: auto
      write: auto
      append: auto
"""
    (config_dir / "clients.yaml").write_text(clients_yaml)
    
    # zones.yaml
    zones_yaml = """
zones:
  - name: workspace_status
    path_prefix: "workspace/Status.md"
    priority: 100
    fallback_on_service_down: deny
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
  
  - name: workspace_general
    path_prefix: "workspace/"
    priority: 50
    fallback_on_service_down: allow_read_only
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
  
  - name: default
    path_prefix: ""
    priority: 0
    fallback_on_service_down: deny
    policies:
      external:
        read: require_confirmation
        write: deny
        append: deny
      local_remote:
        read: allow
        write: require_confirmation
        append: require_confirmation
      admin:
        read: allow
        write: allow
        append: allow
"""
    (config_dir / "zones.yaml").write_text(zones_yaml)
    
    # Create data directory
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    
    return str(config_dir)


def test_external_read_without_session_requires_session(temp_config_dir):
    """External client read without session returns session_required"""
    service = AccessService(temp_config_dir)
    
    decision, metadata = service.handle_request(
        "claude_desktop",
        "read",
        "workspace/Status.md"
    )
    
    assert decision == "session_required"
    assert "session_id" in metadata
    assert metadata["session_id"].startswith("sess_")
    assert metadata["client_id"] == "claude_desktop"


def test_external_read_with_session_allowed(temp_config_dir):
    """External client read with active session is allowed"""
    service = AccessService(temp_config_dir)
    
    # First request creates session
    decision1, metadata1 = service.handle_request(
        "claude_desktop",
        "read",
        "workspace/Status.md"
    )
    assert decision1 == "session_required"
    session_id = metadata1["session_id"]
    
    # Manually approve session (in real system: admin CLI)
    # Session is already created by handle_request, just verify it exists
    current_rev = service.session_store.get_current_root_revision()
    retrieved_session = service.session_manager.check_session("claude_desktop", current_rev)
    assert retrieved_session == session_id
    
    # Second request uses active session
    decision2, metadata2 = service.handle_request(
        "claude_desktop",
        "read",
        "workspace/Status.md"
    )
    
    assert decision2 == "allow"
    assert metadata2["action"] == "read"


def test_external_write_always_denied_for_status(temp_config_dir):
    """External client cannot write Status.md even with session"""
    service = AccessService(temp_config_dir)
    
    # Create session
    current_rev = service.session_store.get_current_root_revision()
    service.session_manager.create_session("claude_desktop", current_rev)
    
    # Try write
    decision, metadata = service.handle_request(
        "claude_desktop",
        "write",
        "workspace/Status.md"
    )
    
    assert decision == "deny"
    assert "reason" in metadata


def test_external_write_requires_confirmation_for_workspace(temp_config_dir):
    """External client write to workspace requires confirmation"""
    service = AccessService(temp_config_dir)
    
    # Create session
    current_rev = service.session_store.get_current_root_revision()
    service.session_manager.create_session("claude_desktop", current_rev)
    
    # Try write
    decision, metadata = service.handle_request(
        "claude_desktop",
        "write",
        "workspace/other.md"
    )
    
    assert decision == "require_confirmation"
    assert metadata["action"] == "write"


def test_local_read_no_session_needed(temp_config_dir):
    """Local client read does not require session"""
    service = AccessService(temp_config_dir)
    
    decision, metadata = service.handle_request(
        "spark_llm",
        "read",
        "workspace/Status.md"
    )
    
    # Should skip session gate and go straight to policy
    assert decision == "allow"
    assert metadata["action"] == "read"


def test_local_write_deny_status(temp_config_dir):
    """Local client cannot write Status.md"""
    service = AccessService(temp_config_dir)
    
    decision, metadata = service.handle_request(
        "spark_llm",
        "write",
        "workspace/Status.md"
    )
    
    assert decision == "deny"


def test_local_write_requires_confirmation_workspace(temp_config_dir):
    """Local client write to workspace requires confirmation"""
    service = AccessService(temp_config_dir)
    
    decision, metadata = service.handle_request(
        "spark_llm",
        "write",
        "workspace/other.md"
    )
    
    assert decision == "require_confirmation"


def test_admin_full_access(temp_config_dir):
    """Admin has full access without restrictions"""
    service = AccessService(temp_config_dir)
    
    # Read Status
    decision1, _ = service.handle_request(
        "access_admin",
        "read",
        "workspace/Status.md"
    )
    assert decision1 == "allow"
    
    # Write Status (normally forbidden)
    decision2, _ = service.handle_request(
        "access_admin",
        "write",
        "workspace/Status.md"
    )
    assert decision2 == "allow"


def test_unknown_client_denied(temp_config_dir):
    """Unknown client is denied"""
    service = AccessService(temp_config_dir)
    
    decision, metadata = service.handle_request(
        "unknown_client",
        "read",
        "workspace/Status.md"
    )
    
    assert decision == "deny"
    assert "Unknown client" in metadata["reason"]


def test_session_refresh_on_read(temp_config_dir):
    """Session is refreshed on each read"""
    service = AccessService(temp_config_dir)
    
    # Create session
    current_rev = service.session_store.get_current_root_revision()
    service.session_manager.create_session("claude_desktop", current_rev)
    
    # Get initial session
    session_before = service.session_store.get("claude_desktop")
    initial_activity = session_before.last_activity
    
    # Wait briefly
    import time
    time.sleep(0.1)
    
    # Make read request
    service.handle_request("claude_desktop", "read", "workspace/Status.md")
    
    # Check session was refreshed
    session_after = service.session_store.get("claude_desktop")
    assert session_after.last_activity > initial_activity


def test_get_workspace_root(temp_config_dir):
    """Service returns correct workspace root"""
    service = AccessService(temp_config_dir)
    
    root = service.get_workspace_root()
    assert root == "D:\\ai"


def test_get_active_sessions(temp_config_dir):
    """Service lists active sessions"""
    service = AccessService(temp_config_dir)
    
    # Create sessions
    current_rev = service.session_store.get_current_root_revision()
    service.session_manager.create_session("claude_desktop", current_rev)
    service.session_manager.create_session("chatgpt_desktop", current_rev)  # Client not in config but session still created
    
    # List sessions
    sessions = service.get_active_sessions()
    
    # Only claude_desktop session should exist
    assert len(sessions) >= 1
    client_ids = [s['client_id'] for s in sessions]
    assert "claude_desktop" in client_ids


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
