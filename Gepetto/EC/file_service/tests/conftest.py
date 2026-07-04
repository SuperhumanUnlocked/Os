# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Test Fixtures"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/conftest.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Shared fixtures for MCP adapter tests. Provides temp workspace,
#   config files, adapter instance, and session helper.
# Version: "0.1.0"
# DocID: "e5f6a7b8c9d0123456789012345678ef"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

import pytest
import tempfile
import shutil
import yaml
from pathlib import Path
from unittest.mock import patch

from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.file_ops import ClientLimits
from Gepetto.EC.file_service.test_support import (
    apply_access_migrations,
    seed_anchor_binding,
)
from Gepetto.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
    seed_unbound_client_for_resolver_test,
)

# AP-4: the anchor an external MCP client presents (ACCESS_ADAPTER_ANCHOR),
# matched against its seeded process_anchor binding.
_EXTERNAL_1_ANCHOR = "test-anchor-external-1"


@pytest.fixture
def temp_workspace(tmp_path):
    """Temp workspace + config dir + governance.db.
    
    Returns dict: workspace, config_dir, governance_db.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    
    # Test structure
    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    (workspace / "subdir").mkdir()
    
    # Config directory
    config_dir = workspace / "config"
    config_dir.mkdir()
    
    # Data directory
    (workspace / "data").mkdir()

    # Prepare access.db schema via persistence framework before any
    # AccessService / MCPAdapter / TestClient instantiates the stores. The
    # M² stores no longer create their schema in _init_db().
    apply_access_migrations(workspace / "data" / "access.db")
    
    # service.yaml
    service_config = {
        'service': {
            'name': 'Test Access Service',
            'version': '0.1.0'
        },
        'sessions': {
            'timeout_minutes': 240
        },
        'logging': {
            'level': 'INFO',
        }
    }
    with open(config_dir / 'service.yaml', 'w') as f:
        yaml.dump(service_config, f)
    
    # Ephemeral governance.db with slot activations for fixture clients:
    #   external_1 = Claude  (no auto-approve, read+write require confirmation)
    #   internal_2 = Spark   (read auto-approve, write requires confirmation)
    governance_db = provision_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="Claude",
                read_auto_approve=False,
                write_auto_approve=False,
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
    )
    # BL-088 AP-2a: create_client gives external_1 a dummy process_anchor, but
    # test_mcp_governance::test_external_without_anchor_binding_denied needs it
    # genuinely UNBOUND (asserts the MISSING_BINDING resolver path). Strip it
    # back to unbound; the mcp_adapter fixture / anchor tests re-bind via
    # seed_anchor_binding (delete+insert) where they need a real anchor.
    seed_unbound_client_for_resolver_test(governance_db, "external_1")

    return {
        'workspace': workspace,
        'config_dir': config_dir,
        'governance_db': governance_db,
    }


@pytest.fixture
def mcp_adapter(temp_workspace):
    """MCPAdapter on slot external_1 (Claude, no auto-approve)."""
    env_patch = {
        'ACCESS_CLIENT_ID': 'external_1',
        'ACCESS_ADAPTER_ANCHOR': _EXTERNAL_1_ANCHOR,
    }
    # AP-4: an external client resolves via a process_anchor binding matching
    # ACCESS_ADAPTER_ANCHOR (sourced from client_bindings, not service.yaml).
    seed_anchor_binding(
        temp_workspace['governance_db'], 'external_1', _EXTERNAL_1_ANCHOR,
    )
    with patch.dict('os.environ', env_patch):
        with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            adapter = MCPAdapter(
                'external_1',
                mk_db_path=temp_workspace['governance_db'],
            )
    return adapter


def create_session(adapter):
    """Session helper bound to the adapter's client_id at current root_revision."""
    rev = adapter.access_service.session_store.get_current_root_revision()
    return adapter.access_service.session_manager.create_session(
        adapter.client_id, rev
    )


def approve_session_request(adapter):
    """Simulate the full operator-approval workflow for a pending session_request.

    Mirrors the two-step contract of the ops HTTP endpoint
    (Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py):

      1. session_request_store.approve(client_id) — removes the pending row
         and logs an executed_requests entry with result='approved'. This is
         what makes check_request_status() return 'approved' to route_poll.
      2. session_manager.create_session(client_id, revision) — activates
         the session so the consumer's repeated tool call succeeds.

    Used by consumer-poll cycle tests that need the workflow-store
    side-effects, not just an active auth session.
    """
    svc = adapter.access_service
    session_req = svc.session_request_store.approve(adapter.client_id)
    rev = svc.session_store.get_current_root_revision()
    svc.session_manager.create_session(adapter.client_id, rev)
    return session_req
