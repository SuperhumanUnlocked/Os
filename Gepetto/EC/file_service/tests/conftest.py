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
                    'read': 'always',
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
    with open(policies_dir / 'clients.yaml', 'w') as f:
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
    }


@pytest.fixture
def mcp_adapter(temp_workspace):
    """Create MCPAdapter instance with test config.
    
    Returns adapter configured for claude_desktop client.
    """
    env_patch = {
        'ACCESS_CLIENT_ID': 'test_client',
        'GEPETTO_POLICIES_DIR': str(temp_workspace['policies_dir'])
    }
    with patch.dict('os.environ', env_patch):
        with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            adapter = MCPAdapter(
                'claude_desktop',
                audit_log_path=temp_workspace['audit_file']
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
    return adapter.access_service.session_manager.create_session('claude_desktop', rev)
