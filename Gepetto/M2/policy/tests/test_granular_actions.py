# ---
# Header_Standard: "V1.4"
# Title: "Granular Actions Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Policy.GranularActions.Tests"
# FilePath: "Gepetto/M2/policy/tests/test_granular_actions.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: "Unit tests for granular actions (list, read_preview, read_tail, read_range) with existence/type checks"
# Version: "1.0.0"
# DocID: "acc1100003e5f6789012345678901234567890ab"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.AccessService"
# DependsOn:
#   - "pip:pytest@7.4.3"
# ---

"""6 granular-action cases (see per-test 'Case N'). Regression: existence/type checks run BEFORE the session gate, so non-existent paths never create a session request."""

import pytest
from pathlib import Path
import tempfile

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.MK.governance.testing import provision_test_governance_db, SlotActivation


@pytest.fixture
def temp_workspace():
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)

        (workspace / "test_file.txt").write_text("Test content")
        (workspace / "test_dir").mkdir()
        
        yield workspace


@pytest.fixture
def access_service(temp_workspace):
    config_dir = temp_workspace / "config"
    config_dir.mkdir()

    (config_dir / "service.yaml").write_text(f"""
workspace:
  root: {str(temp_workspace).replace(chr(92), '/')}

sessions:
  timeout_minutes: 30

http:
  host: 0.0.0.0
  port: 8100
  allowed_ips: ["127.0.0.1"]

logging:
  level: INFO
""")
    
    # clients.yaml replaced by ephemeral governance.db.
    # Legacy-ID test_external -> external_1 (kanonisch, external semantics).
    governance_db = provision_test_governance_db(
        temp_workspace,
        default_workspace_root=temp_workspace,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="test_external",
                read_auto_approve=False,
                write_auto_approve=False,
            ),
        ],
    )
    
    # BL-05X AP-2: stores no longer self-create schema; apply migrations to access.db first (materialise data/ so the runner has a parent dir).
    data_dir = temp_workspace / "data"
    data_dir.mkdir(exist_ok=True)
    apply_access_migrations(data_dir / "access.db")

    service = AccessService(config_dir, mk_db_path=governance_db)
    yield service


def test_list_missing_path_denied_no_session_request(access_service):
    """Case 1: list on missing path -> denied (no session request)"""

    before_count = access_service.session_request_store.count()

    decision = access_service.check_access(
        client_id="external_1",
        action="list",
        path="non_existent_dir"
    )

    after_count = access_service.session_request_store.count()

    assert decision.status == "denied", "Should deny list on missing path"
    assert decision.reason == "path_not_found", "Reason should be path_not_found"
    assert after_count == before_count, "Should NOT create session request for missing path"


def test_list_on_file_denied(access_service):
    """Case 2: list on file -> denied (not a directory)"""

    before_count = access_service.session_request_store.count()

    decision = access_service.check_access(
        client_id="external_1",
        action="list",
        path="test_file.txt"
    )

    after_count = access_service.session_request_store.count()

    assert decision.status == "denied", "Should deny list on file"
    assert decision.reason == "not_a_directory", "Reason should be not_a_directory"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_missing_file_denied_no_session_request(access_service):
    """Case 3: read_preview missing file -> denied (no session request)"""

    before_count = access_service.session_request_store.count()

    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="non_existent.txt"
    )

    after_count = access_service.session_request_store.count()

    assert decision.status == "denied", "Should deny read_preview on missing file"
    assert decision.reason == "file_not_found", "Reason should be file_not_found"
    assert after_count == before_count, "Should NOT create session request for missing file"


def test_read_preview_on_dir_denied(access_service):
    """Case 4: read_preview dir -> denied (not a file)"""

    before_count = access_service.session_request_store.count()

    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_dir"
    )

    after_count = access_service.session_request_store.count()

    assert decision.status == "denied", "Should deny read_preview on directory"
    assert decision.reason == "not_a_file", "Reason should be not_a_file"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_no_session_creates_request(access_service):
    """Case 5: read_preview existing file, no session -> session_required + request created"""

    before_count = access_service.session_request_store.count()

    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )

    after_count = access_service.session_request_store.count()

    assert decision.status == "session_required", "Should require session for external client"
    assert decision.meta.get("request_created") == True, "Should create session request"
    assert after_count == before_count + 1, "Should increment pending request count"


def test_read_preview_with_session_allowed(access_service):
    """Case 6: read_preview with valid session -> allowed"""

    # flow: request -> approve -> session
    decision_before = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )
    assert decision_before.status == "session_required", "Should create session request"

    approved_request = access_service.session_request_store.approve("external_1")
    assert approved_request is not None, "Session request should be approved"

    # simulates admin CLI session creation
    current_revision = access_service.session_store.get_current_root_revision()
    session_id = access_service.session_manager.create_session("external_1", current_revision)

    # active-by-existence; no status field
    session = access_service.session_store.get("external_1")
    assert session is not None, "Session should exist"

    decision = access_service.check_access(
        client_id="external_1",
        action="read_preview",
        path="test_file.txt"
    )

    assert decision.status == "allow", "Should allow read_preview with valid session"
    assert decision.client_type == "external"
    assert decision.action == "read_preview"


def test_append_requires_existing_file(access_service):
    """Bonus: append on non-existent file -> denied"""

    decision = access_service.check_access(
        client_id="external_1",
        action="append",
        path="non_existent.txt"
    )

    assert decision.status == "denied", "Should deny append on missing file"
    assert "file_not_found" in decision.reason, "Reason should mention file_not_found"


def test_unknown_action_denied(access_service):
    """Defense-in-depth: unknown action -> denied (action whitelist)."""

    decision = access_service.check_access(
        client_id="external_1",
        action="unknown_action",
        path="test_file.txt"
    )

    assert decision.status == "denied", "Unknown action should be denied"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
