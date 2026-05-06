# ---
# Header_Standard: "V1.4"
# Title: "Access Service Workspace Management Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.Services.Access.Tests"
# FilePath: "Gepetto/services/access/tests/test_workspace_management.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Tests for workspace root change orchestration (WP-2.7.2).
#   Verify hot reload, config persistence, session revocation.
# DocID: "test000008e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Services.Access.Core"
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
Tests for workspace root change orchestration (WP-2.7.2)

Purpose: Verify hot reload, config persistence, session revocation
Tests: Wirkungstests (boundary-focused, deterministic)
"""

import pytest
import tempfile
import os
from pathlib import Path
import yaml

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


# =============================================================================
# ENV Isolation Fixture
# =============================================================================

@pytest.fixture(autouse=True)
def clean_workspace_env():
    """Prevent GEPETTO_WORKSPACE_ROOT leak between tests.
    
    apply_workspace_root_change() sets os.environ['GEPETTO_WORKSPACE_ROOT'].
    Without cleanup, later tests (e.g. test_granular_actions) pick up the
    stale ENV pointing to a deleted temp dir, causing path_not_found failures.
    
    Uses explicit os.environ.pop() instead of monkeypatch because
    monkeypatch restores the pre-setup state, which may already be
    contaminated from a previous test's production code (not test code).
    """
    os.environ.pop('GEPETTO_WORKSPACE_ROOT', None)
    yield
    os.environ.pop('GEPETTO_WORKSPACE_ROOT', None)


# =============================================================================
# Helper Functions (NO FIXTURES - keep it simple!)
# =============================================================================

def create_test_service():
    """Create AccessService with temp config"""
    workspace = Path(tempfile.mkdtemp()) / "workspace"
    workspace.mkdir()
    (workspace / "test.md").write_text("# Test")
    
    config_dir = workspace.parent / "config"
    config_dir.mkdir()
    
    # service.yaml (with allowed_roots for cleanup test)
    service_config = {
        'workspace': {
            'root': str(workspace),
            'allowed_roots': [str(workspace), '/tmp/other']  # Will be cleaned
        },
        'sessions': {'timeout_minutes': 240},
        'logging': {'audit_log_path': 'data/audit.jsonl'}
    }
    
    # BL-046 Slice 1 C-2: ephemeral governance.db replaces clients.yaml.
    # Legacy-ID → slot mapping for this helper:
    #   test_client → internal_2 (local_remote, read auto, write pending)
    #   admin       → internal_0 (admin, both auto; seed-default identity)
    governance_db = make_test_governance_db(
        workspace.parent,
        default_workspace_root=workspace,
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
        filename="governance_workspace_mgmt.db",
    )
    
    # zones.yaml
    zones_config = {
        'zones': [{
            'name': 'default',
            'path_prefix': '',
            'priority': 0,
            'fallback_on_service_down': 'deny',
            'policies': {
                'local_remote': {'read': 'allow', 'write': 'require_confirmation', 'append': 'auto'},
                'admin': {'read': 'allow', 'write': 'allow', 'append': 'allow'}
            }
        }]
    }
    
    policies_dir = workspace.parent / "policies"
    policies_dir.mkdir()
    
    with open(config_dir / 'service.yaml', 'w') as f:
        yaml.dump(service_config, f)
    with open(policies_dir / 'zones.yaml', 'w') as f:
        yaml.dump(zones_config, f)
    
    return AccessService(
        config_dir=str(config_dir),
        policies_dir=str(policies_dir),
        mk_db_path=str(governance_db),
    )


def create_temp_workspace():
    """Create empty temp workspace"""
    workspace = Path(tempfile.mkdtemp()) / "workspace"
    workspace.mkdir()
    return workspace


# =============================================================================
# Tests (Schlank, Deterministisch, Boundary-focused!)
# =============================================================================

def test_workspace_root_change_flow():
    """Complete workspace root change with session revocation"""
    service = create_test_service()
    
    # Create session
    current_rev = service.session_store.get_current_root_revision()
    session_id = service.session_manager.create_session("internal_2", current_rev)
    assert service.session_manager.check_session("internal_2", current_rev) == session_id
    
    # Change root
    new_root = create_temp_workspace()
    result = service.apply_workspace_root_change(str(new_root))
    
    # Verify
    assert result['status'] == 'ok'
    assert Path(result['new_root']) == new_root
    assert result['sessions_revoked'] == 1
    assert service.workspace_root == new_root
    
    # Session revoked (revision changed, so old revision returns None)
    new_rev = service.session_store.get_current_root_revision()
    assert service.session_manager.check_session("internal_2", new_rev) is None


def test_workspace_root_validation_errors():
    """Validation rejects invalid paths"""
    service = create_test_service()
    
    # Relative (CRITICAL: Check absolute BEFORE resolve!)
    with pytest.raises(ValueError, match="must be absolute"):
        service.apply_workspace_root_change("relative/path")
    
    # Non-existent absolute path (Windows-compatible)
    import platform
    if platform.system() == "Windows":
        nonexistent = "C:/nonexistent_test_path_12345"
    else:
        nonexistent = "/nonexistent_test_path_12345"
    
    with pytest.raises(ValueError, match="does not exist"):
        service.apply_workspace_root_change(nonexistent)
    
    # File instead of dir
    temp_file = Path(tempfile.mktemp())
    temp_file.touch()
    try:
        with pytest.raises(ValueError, match="not a directory"):
            service.apply_workspace_root_change(str(temp_file))
    finally:
        temp_file.unlink()


def test_config_cleanup_removes_allowed_roots():
    """Config update removes allowed_roots automatically"""
    service = create_test_service()
    config_path = Path(service.config_dir) / "service.yaml"
    
    # Verify allowed_roots exists initially
    with open(config_path) as f:
        config = yaml.safe_load(f)
    assert 'allowed_roots' in config['workspace']
    
    # Change root
    new_root = create_temp_workspace()
    service.apply_workspace_root_change(str(new_root))
    
    # Verify allowed_roots removed
    with open(config_path) as f:
        config = yaml.safe_load(f)
    assert 'allowed_roots' not in config['workspace']
    assert config['workspace']['root'] == str(new_root)


def test_hot_reload_updates_boundary_check():
    """
    Hot reload updates boundary check (DETERMINISTIC!)
    
    Strategy: Create files in both old and new root,
    then verify boundary check uses new root.
    """
    service = create_test_service()
    old_root = service.workspace_root
    
    # Create file in old root
    old_file = old_root / "old_file.md"
    old_file.write_text("# Old")
    
    # Change to new root
    new_root = create_temp_workspace()
    new_file = new_root / "new_file.md"
    new_file.write_text("# New")
    
    service.apply_workspace_root_change(str(new_root))
    
    # DETERMINISTIC TEST: Absolute path to old file now outside boundary
    is_valid, resolved, error = service._is_within_workspace(str(old_file))
    assert is_valid == False
    assert "outside workspace" in error.lower()
    
    # DETERMINISTIC TEST: Relative path to new file inside boundary
    is_valid, resolved, error = service._is_within_workspace("new_file.md")
    assert is_valid == True
    assert resolved == new_file


@pytest.mark.skip(
    reason="BL-051 AP-11a: service.policy_engine retired. Test will be "
           "retired in AP-11d together with global apply_workspace_root_change."
)
def test_component_roots_updated_after_workspace_change():
    """
    Bug 2.10b.1: After apply_workspace_root_change(), all sub-components
    must reflect the new root (not the old one from init).

    Behavioral test (no mocks): Creates real dirs, changes root, asserts
    that check_access() uses the NEW boundary for file operations.
    The bug was: file_ops/policy_engine/write_executor/confirmation_hub
    kept their old workspace_root because reload_config() was never called.
    """
    service = create_test_service()
    old_root = service.workspace_root

    # Create a file in old root (proves old root was valid)
    old_file = old_root / "secret.md"
    old_file.write_text("# Secret")

    # Change to new root
    new_root = create_temp_workspace()
    new_file = new_root / "public.md"
    new_file.write_text("# Public")

    service.apply_workspace_root_change(str(new_root))

    # 1. Sub-component workspace_root attributes must reflect new root
    new_root_resolved = new_root.resolve()
    assert service.file_ops.workspace_root.resolve() == new_root_resolved, \
        f"file_ops still has old root: {service.file_ops.workspace_root}"
    assert Path(service.policy_engine.workspace_root).resolve() == new_root_resolved, \
        f"policy_engine still has old root: {service.policy_engine.workspace_root}"
    assert service.write_executor.workspace_root.resolve() == new_root_resolved, \
        f"write_executor still has old root: {service.write_executor.workspace_root}"
    assert service.confirmation_hub.workspace_root.resolve() == new_root_resolved, \
        f"confirmation_hub still has old root: {service.confirmation_hub.workspace_root}"

    # 2. ENV must reflect new root (so a subsequent reload won't revert)
    assert os.environ.get('GEPETTO_WORKSPACE_ROOT') == str(new_root_resolved), \
        "GEPETTO_WORKSPACE_ROOT ENV not updated after root change"

    # NOTE (BL-051 AP-6, β-light trim): the legacy behavioural blocks
    # ("old path denied / new path allowed via check_access") were
    # removed. AP-6 routes check_access through ``client.workspace_root``
    # (per-client DB column), not through ``self.workspace_root``
    # (global). The global ``apply_workspace_root_change`` no longer
    # influences check_access decisions — it is on the AP-11d retirement
    # path. The sub-component-root assertions above remain valid and
    # continue to guard the original Bug 2.10b.1 fix.


# =============================================================================
# Run Tests
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
