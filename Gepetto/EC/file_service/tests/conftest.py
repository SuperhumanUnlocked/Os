from unittest.mock import patch

import pytest

from Gepetto.EC.file_service.adapters.mcp_adapter import MCPAdapter
from Gepetto.EC.file_service.test_support import (
    prepare_access_data_dir,
    seed_anchor_binding,
)
from Gepetto.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
    seed_unbound_client_for_resolver_test,
)
from Gepetto.persistence import state_root


def pytest_configure(config):
    # Inert until the gate machinery declares it: today no lifecycle deselects
    # `tier_b`, so these tests still run at every level.
    config.addinivalue_line(
        "markers",
        "tier_b: shape/format-only evidence (no consequential fault); meant for "
        "integration (T3) only",
    )


# the anchor an external MCP client presents (ACCESS_ADAPTER_ANCHOR),
# matched against its seeded process_anchor binding.
_EXTERNAL_1_ANCHOR = "test-anchor-external-1"


@pytest.fixture(autouse=True)
def _no_live_access_store(tmp_path_factory, monkeypatch):
    """No test here may resolve the default access data dir.

    The ambient state root is seeded to a scratch dir, so a missed
    ``data_dir=`` override can never reach the operator's store -- and the
    teardown fails the test that let AccessService fall back to it.
    """
    ambient = tmp_path_factory.mktemp("ambient-state")
    monkeypatch.setitem(state_root._CACHE, None, ambient)
    yield
    assert not (ambient / "access").exists(), (
        "an AccessService resolved the default access data dir; pass data_dir="
    )


@pytest.fixture
def temp_workspace(tmp_path):
    """Temp workspace + config dir + governance.db.
    
    Returns dict: workspace, config_dir, governance_db.
    """
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    (workspace / "test.txt").write_text("Line 1\nLine 2\nLine 3\n")
    (workspace / "subdir").mkdir()

    config_dir = workspace / "config"
    config_dir.mkdir()

    # Prepare access.db schema via persistence framework before any
    # AccessService / MCPAdapter / TestClient instantiates the stores. The
    # M² stores no longer create their schema in _init_db().
    data_dir = workspace / "data"
    prepare_access_data_dir(data_dir)

    # No service.yaml is written: AccessService has no file-backed config
    # (BL-132 AP-2A). config_dir no longer implies the data dir: every
    # AccessService / create_app / MCPAdapter here passes data_dir explicitly.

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
                grants={"file_access": {"read": "session", "write": "confirmation"}},
            ),
            SlotActivation(
                slot="internal_2",
                display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            ),
        ],
    )
    # create_client gives external_1 a dummy process_anchor, but
    # test_mcp_governance::test_external_without_anchor_binding_denied needs it
    # genuinely UNBOUND (asserts the MISSING_BINDING resolver path). Strip it
    # back to unbound; the mcp_adapter fixture / anchor tests re-bind via
    # seed_anchor_binding (delete+insert) where they need a real anchor.
    seed_unbound_client_for_resolver_test(governance_db, "external_1")

    return {
        'workspace': workspace,
        'config_dir': config_dir,
        'data_dir': data_dir,
        'governance_db': governance_db,
    }


@pytest.fixture
def mcp_adapter(temp_workspace):
    """MCPAdapter on slot external_1 (Claude, no auto-approve)."""
    env_patch = {
        'ACCESS_CLIENT_ID': 'external_1',
        'ACCESS_ADAPTER_ANCHOR': _EXTERNAL_1_ANCHOR,
    }
    # an external client resolves via a process_anchor binding matching
    # ACCESS_ADAPTER_ANCHOR (sourced from client_bindings).
    seed_anchor_binding(
        temp_workspace['governance_db'], 'external_1', _EXTERNAL_1_ANCHOR,
    )
    with patch.dict('os.environ', env_patch):
        with patch('Gepetto.EC.file_service.adapters.mcp_adapter.Path') as mock_path:
            mock_path.return_value.parent.parent = temp_workspace['workspace']
            adapter = MCPAdapter(
                'external_1',
                mk_db_path=temp_workspace['governance_db'],
                data_dir=temp_workspace['data_dir'],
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
