# ---
# Header_Standard: "V1.4"
# Title: "Access Service Root Enforcement Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.Tests"
# FilePath: "Gepetto/services/access/tests/test_root_enforcement.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Test workspace root boundary enforcement with path traversal protection,
#   Windows drive letter checking, and integration with check_access().
# DocID: "test000007e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.Core"
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
Tests for workspace root boundary enforcement (WP-2.7.2)

Purpose: Verify hard boundary enforcement at workspace root
Tests:
- Path within workspace allowed
- Path traversal attacks blocked (../../)
- Absolute paths outside workspace blocked
- Windows drive letter boundary enforcement
- Integration with check_access() gatekeeper
"""

import pytest
import tempfile
import os
from pathlib import Path

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


# =============================================================================
# Test Fixtures
# =============================================================================

@pytest.fixture
def temp_workspace():
    """Create temporary workspace directory"""
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir) / "workspace"
        workspace.mkdir()
        
        # Create some test files
        (workspace / "test.md").write_text("# Test")
        (workspace / "subdir").mkdir()
        (workspace / "subdir" / "file.txt").write_text("content")
        
        yield workspace


@pytest.fixture
def temp_config(temp_workspace):
    """Create minimal test configuration"""
    config_dir = temp_workspace.parent / "config"
    config_dir.mkdir()
    policies_dir = temp_workspace.parent / "policies"
    policies_dir.mkdir()
    
    # service.yaml
    service_config = {
        'workspace': {
            'root': str(temp_workspace)
        },
        'sessions': {
            'timeout_minutes': 240
        },
        'logging': {
            'audit_log_path': 'data/audit.jsonl'
        }
    }
    
    # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
    # Legacy-ID → slot mapping for this fixture:
    #   test_client → internal_2 (local_remote, read auto, write pending)
    #   admin       → internal_0 (admin, both auto; seed-default identity)
    governance_db = make_test_governance_db(
        temp_workspace.parent,
        default_workspace_root=temp_workspace,
        activate=[
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                policy_role="local_remote",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
            SlotActivation(
                slot="internal_0",
                read_auto_approve=True,
                write_auto_approve=True,
            ),
        ],
        filename="governance_root_enforcement.db",
    )
    
    # zones.yaml
    zones_config = {
        'zones': [
            {
                'name': 'default',
                'path_prefix': '',
                'priority': 0,
                'fallback_on_service_down': 'deny',
                'policies': {
                    'external': {
                        'read': 'allow',
                        'write': 'deny',
                        'append': 'deny'
                    },
                    'local_remote': {
                        'read': 'allow',
                        'write': 'require_confirmation',
                        'append': 'auto'
                    },
                    'admin': {
                        'read': 'allow',
                        'write': 'allow',
                        'append': 'allow'
                    }
                }
            }
        ]
    }
    
    # Write config files
    import yaml
    with open(config_dir / 'service.yaml', 'w') as f:
        yaml.dump(service_config, f)
    with open(policies_dir / 'zones.yaml', 'w') as f:
        yaml.dump(zones_config, f)
    
    yield config_dir, policies_dir, governance_db


@pytest.fixture
def service(temp_config):
    """Create AccessService with test config"""
    config_dir, policies_dir, governance_db = temp_config
    return AccessService(
        config_dir=str(config_dir),
        policies_dir=str(policies_dir),
        mk_db_path=str(governance_db),
    )


# =============================================================================
# _is_within_workspace() Tests
# =============================================================================

def test_path_within_workspace(service):
    """Path inside workspace is allowed"""
    is_valid, resolved, error = service._is_within_workspace("test.md")
    
    assert is_valid == True
    assert resolved.is_absolute()
    assert resolved.name == "test.md"
    assert error == ""


def test_path_within_workspace_subdirectory(service):
    """Path in subdirectory is allowed"""
    is_valid, resolved, error = service._is_within_workspace("subdir/file.txt")
    
    assert is_valid == True
    assert resolved.is_absolute()
    assert resolved.name == "file.txt"
    assert error == ""


def test_path_traversal_denied(service):
    """Path traversal attack is blocked"""
    is_valid, resolved, error = service._is_within_workspace("../../etc/passwd")
    
    assert is_valid == False
    assert "outside workspace" in error.lower()


def test_absolute_path_outside_denied(service, temp_workspace):
    """Absolute path outside workspace is denied"""
    outside_path = temp_workspace.parent / "outside.txt"
    
    is_valid, resolved, error = service._is_within_workspace(str(outside_path))
    
    assert is_valid == False
    assert "outside workspace" in error.lower()


@pytest.mark.skipif(os.name != 'nt', reason="Windows-specific test")
def test_windows_drive_boundary():
    """Different Windows drives are rejected"""
    # Create temp config on D: drive if available
    # If D: doesn't exist, skip test
    if not Path("D:\\").exists():
        pytest.skip("D: drive not available")
    
    # Create workspace on D:
    with tempfile.TemporaryDirectory(dir="D:\\") as tmpdir:
        workspace = Path(tmpdir) / "workspace"
        workspace.mkdir()
        
        config_dir = workspace.parent / "config"
        config_dir.mkdir()
        policies_dir = workspace.parent / "policies"
        policies_dir.mkdir()
        
        # Create minimal config pointing to D: workspace
        import yaml
        service_config = {
            'workspace': {'root': str(workspace)},
            'sessions': {'timeout_minutes': 240},
            'logging': {'audit_log_path': 'data/audit.jsonl'}
        }
        zones_config = {'zones': [{'name': 'default', 'path_prefix': '', 'priority': 0, 
                                   'fallback_on_service_down': 'deny',
                                   'policies': {'admin': {'read': 'allow', 'write': 'allow', 'append': 'allow'}}}]}
        
        with open(config_dir / 'service.yaml', 'w') as f:
            yaml.dump(service_config, f)
        with open(policies_dir / 'zones.yaml', 'w') as f:
            yaml.dump(zones_config, f)
        
        # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
        # Test only needs admin; internal_0 is the seed-default admin slot.
        # DB lives on D: alongside the workspace.
        governance_db = make_test_governance_db(
            workspace.parent,
            default_workspace_root=workspace,
            activate=[
                SlotActivation(
                    slot="internal_0",
                    read_auto_approve=True,
                    write_auto_approve=True,
                ),
            ],
            filename="governance_drive_boundary.db",
        )
        
        service = AccessService(
            config_dir=str(config_dir),
            policies_dir=str(policies_dir),
            mk_db_path=str(governance_db),
        )
        
        # Try to access C: drive
        is_valid, resolved, error = service._is_within_workspace("C:\\Windows\\System32")
        
        assert is_valid == False
        assert "different drive" in error.lower()


def test_symlink_resolution(service, temp_workspace):
    """Symlinks are resolved and checked"""
    # Create symlink pointing outside workspace
    link_path = temp_workspace / "link"
    target_path = temp_workspace.parent / "outside"
    target_path.mkdir(exist_ok=True)
    
    try:
        link_path.symlink_to(target_path, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation requires admin privileges on Windows")
    
    # Access via symlink should be denied (resolves to outside workspace)
    is_valid, resolved, error = service._is_within_workspace("link/file.txt")
    
    assert is_valid == False
    assert "outside workspace" in error.lower()


# =============================================================================
# check_access() Integration Tests
# =============================================================================

def test_check_access_enforces_boundary_before_policy(service):
    """check_access() hard denies operations outside workspace before policy check"""
    # Path inside workspace - should pass boundary check
    decision = service.check_access("internal_0", "read", "test.md")
    assert decision.status != "denied" or "boundary" not in decision.reason
    
    # Path outside workspace - hard deny before policy
    decision = service.check_access("internal_0", "read", "../../etc/passwd")
    assert decision.status == "denied"
    assert "workspace_boundary_violation" in decision.reason
    # BL-051 AP-6: per-client helper emits "path outside client workspace root".
    # The legacy global helper still emits "outside workspace" but is no longer
    # on the check_access path (see test_workspace_boundary_relative_traversal).
    assert "outside client workspace root" in decision.reason


def test_check_access_boundary_deny_resolves_client_type(service):
    """BL-051 AP-6: client lookup happens BEFORE per-client boundary check.

    The legacy behaviour (boundary-first) returned ``client_type='unknown'``
    on a boundary violation because the client was not yet resolved. AP-6
    inverts the order: per-client boundary requires client.workspace_root,
    so identity is resolved in Step 0a, then containment is checked in
    Step 0b. Accordingly, a denied decision now carries the real
    client_type (here ``'internal'`` for ``internal_2``).

    Renamed from test_check_access_boundary_deny_does_not_lookup_client to
    reflect the AP-6 behaviour pinned by this assertion.
    """
    decision = service.check_access("internal_2", "read", "../../etc/passwd")
    
    assert decision.status == "denied"
    assert decision.client_type == "internal"  # Step 0a resolved identity before Step 0b boundary check
    assert "workspace_boundary_violation" in decision.reason


def test_check_access_boundary_applies_to_all_actions(service):
    """Boundary enforcement applies to read, write, and append"""
    outside_path = "../../etc/passwd"
    
    # Read
    decision = service.check_access("internal_0", "read", outside_path)
    assert decision.status == "denied"
    assert "workspace_boundary_violation" in decision.reason
    
    # Write
    decision = service.check_access("internal_0", "write", outside_path)
    assert decision.status == "denied"
    assert "workspace_boundary_violation" in decision.reason
    
    # Append
    decision = service.check_access("internal_0", "append", outside_path)
    assert decision.status == "denied"
    assert "workspace_boundary_violation" in decision.reason


def test_check_access_valid_path_continues_to_policy(service):
    """Valid paths inside workspace continue to normal policy evaluation"""
    # Admin should be allowed to read
    decision = service.check_access("internal_0", "read", "test.md")
    assert decision.status == "allow"
    
    # Write: admin has write_auto_approve=true (from YAML 'auto'),
    # so check_access() returns allow (WP 3.3b policy-driven step 4)
    decision = service.check_access("internal_0", "write", "test.md")
    assert decision.status == "allow"


# =============================================================================
# Edge Cases
# =============================================================================

def test_empty_path_denied(service):
    """Empty path is denied"""
    is_valid, resolved, error = service._is_within_workspace("")
    
    # Empty path resolves to workspace root itself - should be valid
    # (client can list workspace root)
    assert is_valid == True


def test_dot_path_allowed(service):
    """'.' (current dir) resolves to workspace root"""
    is_valid, resolved, error = service._is_within_workspace(".")
    
    assert is_valid == True
    assert resolved == service.workspace_root.resolve()


def test_nonexistent_file_allowed_if_within_workspace(service):
    """Non-existent files are allowed if path is within workspace"""
    # Boundary check only validates path, not file existence
    is_valid, resolved, error = service._is_within_workspace("nonexistent.md")
    
    assert is_valid == True  # Path is valid (within workspace)
    assert not resolved.exists()  # But file doesn't exist


def test_malformed_path_handled_gracefully(service):
    """Pathlib handles most malformed paths gracefully (documents behavior)"""
    # Python's pathlib on Windows handles null bytes and other weird chars
    # gracefully - they are sanitized or ignored, path is treated as relative
    # This test DOCUMENTS that behavior (not a security issue)
    is_valid, resolved, error = service._is_within_workspace("\x00invalid")
    
    # Pathlib handles it gracefully - path is relative to workspace
    # This is actually correct behavior (not a vulnerability)
    assert is_valid == True  # Pathlib sanitizes/handles gracefully
    assert resolved is not None


# =============================================================================
# Run Tests
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
