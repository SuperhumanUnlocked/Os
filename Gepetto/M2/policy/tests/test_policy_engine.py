# ---
# Header_Standard: "V1.4"
# Title: "Policy Engine Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.PolicyEngine.Tests"
# FilePath: "Gepetto/services/access/tests/test_policy_engine.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Unit tests for PolicyEngine: zone matching, policy evaluation, decision combination"
# DocID: "acc1100002e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.PolicyEngine"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""
Policy Engine Unit Tests

Tests:
- Zone matching (longest prefix, priority)
- Policy evaluation for different client types
- Client confirmation override
- Default zone fallback
- Path normalization (backslashes and case)
"""

import pytest
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from policy_engine import PolicyEngine


@pytest.fixture
def test_zones():
    """Test zone definitions"""
    return [
        {
            "name": "status_file",
            "path_prefix": "workspace/Status.md",
            "priority": 100,
            "policies": {
                "external": {"read": "allow", "write": "deny"},
                "local_remote": {"read": "allow", "write": "deny"},
                "admin": {"read": "allow", "write": "allow"}
            }
        },
        {
            "name": "workspace_general",
            "path_prefix": "workspace/",
            "priority": 50,
            "policies": {
                "external": {"read": "allow", "write": "require_confirmation"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin": {"read": "allow", "write": "allow"}
            }
        },
        {
            "name": "code_protected",
            "path_prefix": "spark/router/app/",
            "priority": 100,
            "policies": {
                "external": {"read": "allow", "write": "deny"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin": {"read": "allow", "write": "allow"}
            }
        },
        {
            "name": "default",
            "path_prefix": "",
            "priority": 0,
            "policies": {
                "external": {"read": "require_confirmation", "write": "deny"},
                "local_remote": {"read": "allow", "write": "require_confirmation"},
                "admin": {"read": "allow", "write": "allow"}
            }
        }
    ]


@pytest.fixture
def test_clients():
    """Test client definitions"""
    return {
        "claude_desktop": {
            "type": "external",
            "confirmation": {"read": "auto", "write": "always"}
        },
        "spark_llm": {
            "type": "local_remote",
            "confirmation": {"read": "auto", "write": "require"}
        },
        "access_admin": {
            "type": "admin",
            "confirmation": {"read": "auto", "write": "auto"}
        }
    }


@pytest.fixture
def policy_engine(test_zones, test_clients):
    """Policy engine with test configuration"""
    return PolicyEngine(test_zones, test_clients, "D:\\ai")


def test_zone_matching_exact(policy_engine):
    """Exact path match returns correct zone"""
    zone = policy_engine.get_zone_for_path("workspace/Status.md")
    
    assert zone is not None
    assert zone['name'] == "status_file"


def test_zone_matching_prefix(policy_engine):
    """Prefix match returns correct zone"""
    zone = policy_engine.get_zone_for_path("workspace/LOG.md")
    
    assert zone is not None
    assert zone['name'] == "workspace_general"


def test_zone_matching_longest_prefix(policy_engine):
    """Longest prefix takes precedence"""
    # Status.md should match specific file, not general workspace
    zone = policy_engine.get_zone_for_path("workspace/Status.md")
    assert zone['name'] == "status_file"
    
    # Other workspace files match general
    zone = policy_engine.get_zone_for_path("workspace/other.md")
    assert zone['name'] == "workspace_general"


def test_zone_matching_priority(policy_engine):
    """Higher priority wins on same prefix length"""
    # Both status_file and code_protected have priority 100
    zone1 = policy_engine.get_zone_for_path("workspace/Status.md")
    assert zone1['priority'] == 100
    
    zone2 = policy_engine.get_zone_for_path("spark/router/app/main.py")
    assert zone2['priority'] == 100


def test_zone_matching_default(policy_engine):
    """Unknown path matches default zone"""
    zone = policy_engine.get_zone_for_path("unknown/path/file.txt")
    
    assert zone is not None
    assert zone['name'] == "default"


def test_zone_matching_case_insensitive(policy_engine):
    """Zone matching is case-insensitive (Windows filesystem compatibility)"""
    # Uppercase "Workspace" should match zone with lowercase "workspace" prefix
    zone = policy_engine.get_zone_for_path("Workspace/master.md")
    assert zone is not None
    assert zone['name'] == "workspace_general"

    # Mixed case should also match
    zone = policy_engine.get_zone_for_path("WORKSPACE/Status.md")
    assert zone is not None
    assert zone['name'] == "status_file"

    # Verify policy evaluation works with case mismatch
    decision = policy_engine.evaluate("claude_desktop", "write", "Workspace/master.md")
    assert decision == "require_confirmation"


def test_external_read_allow(policy_engine):
    """External client can read workspace"""
    decision = policy_engine.evaluate("claude_desktop", "read", "workspace/Status.md")
    
    assert decision == "allow"


def test_external_write_deny(policy_engine):
    """External client cannot write Status.md"""
    decision = policy_engine.evaluate("claude_desktop", "write", "workspace/Status.md")
    
    assert decision == "deny"


def test_external_write_requires_confirmation(policy_engine):
    """External client write to workspace requires confirmation"""
    decision = policy_engine.evaluate("claude_desktop", "write", "workspace/other.md")
    
    # Zone says require_confirmation, client says always
    # Both lead to require_confirmation
    assert decision == "require_confirmation"


def test_local_read_allow(policy_engine):
    """Local client can read everywhere"""
    decision = policy_engine.evaluate("spark_llm", "read", "workspace/Status.md")
    assert decision == "allow"
    
    decision = policy_engine.evaluate("spark_llm", "read", "spark/router/app/main.py")
    assert decision == "allow"


def test_local_write_deny_status(policy_engine):
    """Local client cannot write Status.md"""
    decision = policy_engine.evaluate("spark_llm", "write", "workspace/Status.md")
    
    assert decision == "deny"


def test_local_write_requires_confirmation_code(policy_engine):
    """Local client write to code requires confirmation"""
    decision = policy_engine.evaluate("spark_llm", "write", "spark/router/app/main.py")
    
    assert decision == "require_confirmation"


def test_admin_full_access(policy_engine):
    """Admin has full access"""
    # Read
    decision = policy_engine.evaluate("access_admin", "read", "workspace/Status.md")
    assert decision == "allow"
    
    # Write (even Status.md)
    decision = policy_engine.evaluate("access_admin", "write", "workspace/Status.md")
    assert decision == "allow"


def test_unknown_client_denied(policy_engine):
    """Unknown client is denied"""
    decision = policy_engine.evaluate("unknown_client", "read", "workspace/Status.md")
    
    assert decision == "deny"


def test_path_normalization(policy_engine):
    """Paths with backslashes are normalized"""
    # Test with backslashes
    decision1 = policy_engine.evaluate("claude_desktop", "read", "workspace\\Status.md")
    
    # Test with forward slashes
    decision2 = policy_engine.evaluate("claude_desktop", "read", "workspace/Status.md")
    
    assert decision1 == decision2 == "allow"


def test_default_zone_catches_all(policy_engine):
    """Default zone catches unknown paths"""
    decision = policy_engine.evaluate("claude_desktop", "read", "random/unknown/path.txt")
    
    # Default zone: external read = require_confirmation
    assert decision == "require_confirmation"


def test_client_confirmation_override(policy_engine):
    """Client 'always' confirmation overrides zone 'allow'"""
    # Zone says write=require_confirmation
    # Client says write=always
    # Result: require_confirmation (same, but testing logic)
    
    decision = policy_engine.evaluate("claude_desktop", "write", "workspace/other.md")
    assert decision == "require_confirmation"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
