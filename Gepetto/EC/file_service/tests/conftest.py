# ---
# Header_Standard: "V1.4"
# Title: "MCP Adapter Test Fixtures"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/conftest.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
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
from Gepetto.MK.governance.testing import make_test_governance_db, SlotActivation


@pytest.fixture(autouse=True)
def clean_workspace_env(monkeypatch):
    """Prevents GEPETTO_WORKSPACE_ROOT leaks between tests."""
    monkeypatch.delenv("GEPETTO_WORKSPACE_ROOT", raising=False)
    yield


@pytest.fixture
def temp_workspace(tmp_path):
    """Create temporary workspace with test structure and config files.
    
    Provides a dict with keys:
        workspace: Path to workspace root
        config_dir: Path to config directory
        policies_dir: Path to policies directory
        audit_file: Path to audit log file
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    
    # Test structure
    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    (workspace / "subdir").mkdir()
    
    # Config directory
    config_dir = workspace / "config"
    config_dir.mkdir()
    
    # Policies directory (Phase 2.20 DI)
    policies_dir = workspace / "policies"
    policies_dir.mkdir()
    
    # Data directory + audit log
    (workspace / "data").mkdir()
    audit_file = workspace / "data" / "access_log.jsonl"
    
    # service.yaml
    service_config = {
        'service': {
            'name': 'Test Access Service',
            'version': '0.1.0'
        },
        'workspace': {
            'root': str(workspace)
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
    with open(config_dir / 'service.yaml', 'w') as f:
        yaml.dump(service_config, f)
    
    # BL-046 Slice 1 C-2: clients.yaml replaced by governance.db.
    # Build an ephemeral governance.db with slot activations that
    # mirror the legacy conftest client fixtures:
    #   claude_desktop -> external_1 (limits 10/1000, no auto-approve)
    #   local_client   -> internal_2 (unlimited, read=auto, write=require)
    # BL-046 Slice 1 C-4a: test bodies/headers now carry slot IDs
    # directly (e.g. 'external_1', 'internal_2') per canonical mapping
    # in Tracker §"Canonical Legacy-ID -> Slot-Mapping". The legacy-ID
    # rewrite has been completed; tests no longer assert against
    # 'claude_desktop' / 'spark_llm' / etc.
    governance_db = make_test_governance_db(
        tmp_path,
        default_workspace_root=workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="Claude",
                policy_role="external",
                read_auto_approve=False,
                write_auto_approve=False,
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                policy_role="local_remote",
                read_auto_approve=True,
                write_auto_approve=False,
            ),
        ],
    )
    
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
                        'write': 'require_confirmation',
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
    with open(policies_dir / 'zones.yaml', 'w') as f:
        yaml.dump(zones_config, f)
    
    return {
        'workspace': workspace,
        'config_dir': config_dir,
        'policies_dir': policies_dir,
        'audit_file': audit_file,
        'governance_db': governance_db,
    }


@pytest.fixture
def mcp_adapter(temp_workspace):
    """Create MCPAdapter instance with test config.
    
    Returns adapter configured for the external_1 slot (formerly the
    'claude_desktop' fixture client, now seeded as slot external_1
    with display_name='Claude' by make_test_governance_db).
    
    BL-046 Slice 1 C-4a: test bodies/headers carry slot IDs directly.
    Tests now instantiate MCPAdapter with slot IDs ('external_1',
    'internal_2') per canonical mapping. Legacy-ID instantiation
    (e.g. 'claude_desktop') would fail with 'Unknown or unoccupied
    client_id' — but no tests do this anymore post-C-4a.
    """
    env_patch = {
        'ACCESS_CLIENT_ID': 'external_1',
        'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir']),
        'GEPETTO_WORKSPACE_ROOT': str(temp_workspace['workspace']),
    }
    with patch.dict('os.environ', env_patch):
        with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            adapter = MCPAdapter(
                'external_1',
                audit_log_path=temp_workspace['audit_file'],
                mk_db_path=temp_workspace['governance_db'],
            )
    return adapter


def create_session(adapter):
    """Helper: create session with current root_revision.
    
    Args:
        adapter: MCPAdapter instance
    
    Returns:
        session_id string
    """
    rev = adapter.access_service.session_store.get_current_root_revision()
    return adapter.access_service.session_manager.create_session(
        adapter.client_id, rev
    )
