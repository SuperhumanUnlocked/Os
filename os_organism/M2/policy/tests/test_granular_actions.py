"""6 granular-action cases (see per-test 'Case N'), through the router's
four steps (gate.precheck -> prepare -> gate.authorize -> execute, BL-165
AP-3). Regression: existence/type checks (prepare) run BEFORE the session
gate (authorize), so non-existent paths never create a session request."""

import hashlib
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import pytest

from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2.flow.operation_params import (
    ListParams,
    ReadPreviewParams,
    WriteContentParams,
)
from os_organism.M2.flow.operation_router import OperationRouter
from os_organism.MK.governance.testing import (
    SlotActivation,
    provision_test_governance_db,
)

pytestmark = [
    pytest.mark.os_organism_proof("m2.action_vocabulary.wiring"),
    pytest.mark.os_organism_proof("m2.worker_policy_actions.oracle"),
]


@pytest.fixture
def temp_workspace():
    with tempfile.TemporaryDirectory() as tmpdir:
        workspace = Path(tmpdir)

        (workspace / "test_file.txt").write_text("Test content")
        (workspace / "test_dir").mkdir()
        
        yield workspace


_SIDECARS = ("-wal", "-shm", "-journal")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_no_sidecars(*dbs: Path) -> None:
    """A byte copy is the same database only when nothing lives beside the file."""
    for db in dbs:
        leftovers = [s for s in _SIDECARS if db.with_name(db.name + s).exists()]
        assert not leftovers, f"{db.name} left {leftovers} beside the template"


@pytest.fixture(scope="module")
def _templates(tmp_path_factory):
    """One provisioned governance DB and one migrated access.db per module."""
    root = tmp_path_factory.mktemp("granular-templates")
    # clients.yaml replaced by ephemeral governance.db.
    # Legacy-ID test_external -> external_1 (kanonisch, external semantics).
    governance_db = provision_test_governance_db(
        root,
        default_workspace_root=root,
        activate=[
            SlotActivation(
                slot="external_1",
                display_name="test_external",
                grants={"file_access": {"read": "session", "write": "confirmation"}},
            ),
        ],
    )
    access = root / "access.db"
    apply_access_migrations(access)
    _assert_no_sidecars(governance_db, access)
    digests = {governance_db: _digest(governance_db), access: _digest(access)}
    yield governance_db, access, str(root)
    for path, digest in digests.items():
        assert _digest(path) == digest, f"a test changed the shared template {path.name}"


@pytest.fixture
def access_service(temp_workspace, _templates):
    template_gov, template_access, template_root = _templates
    config_dir = temp_workspace / "config"
    config_dir.mkdir()

    # No service.yaml: AccessService has no file-backed config (BL-132 AP-2A).
    # config_dir still anchors the ephemeral data dir holding access.db.
    governance_db = temp_workspace / template_gov.name
    shutil.copyfile(template_gov, governance_db)
    with closing(sqlite3.connect(governance_db)) as conn:
        conn.execute(
            "UPDATE clients SET workspace_root = ? WHERE workspace_root = ?",
            (str(temp_workspace), template_root),
        )
        conn.commit()

    data_dir = temp_workspace / "data"
    data_dir.mkdir(exist_ok=True)
    shutil.copyfile(template_access, data_dir / "access.db")

    service = AccessService(config_dir, mk_db_path=governance_db, data_dir=data_dir)
    yield service


@pytest.fixture
def router(access_service):
    return OperationRouter.compose(access_service, channel="http")


def _read(router, action, params):
    return router.route_read("external_1", action, params)


def test_list_missing_path_denied_no_session_request(access_service, router):
    """Case 1: list on missing path -> denied (no session request)"""

    before_count = access_service.session_request_store.count()

    result = _read(router, "list", ListParams(path="non_existent_dir"))

    after_count = access_service.session_request_store.count()

    assert result.outcome == "denied", "Should deny list on missing path"
    assert result.reason == "path_not_found", "Reason should be path_not_found"
    assert after_count == before_count, "Should NOT create session request for missing path"


def test_list_on_file_denied(access_service, router):
    """Case 2: list on file -> denied (not a directory)"""

    before_count = access_service.session_request_store.count()

    result = _read(router, "list", ListParams(path="test_file.txt"))

    after_count = access_service.session_request_store.count()

    assert result.outcome == "denied", "Should deny list on file"
    assert result.reason == "not_a_directory", "Reason should be not_a_directory"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_missing_file_denied_no_session_request(access_service, router):
    """Case 3: read_preview missing file -> denied (no session request)"""

    before_count = access_service.session_request_store.count()

    result = _read(router, "read_preview", ReadPreviewParams(path="non_existent.txt"))

    after_count = access_service.session_request_store.count()

    assert result.outcome == "denied", "Should deny read_preview on missing file"
    assert result.reason == "file_not_found", "Reason should be file_not_found"
    assert after_count == before_count, "Should NOT create session request for missing file"


def test_read_preview_on_dir_denied(access_service, router):
    """Case 4: read_preview dir -> denied (not a file)"""

    before_count = access_service.session_request_store.count()

    result = _read(router, "read_preview", ReadPreviewParams(path="test_dir"))

    after_count = access_service.session_request_store.count()

    assert result.outcome == "denied", "Should deny read_preview on directory"
    assert result.reason == "not_a_file", "Reason should be not_a_file"
    assert after_count == before_count, "Should NOT create session request for type mismatch"


def test_read_preview_no_session_creates_request(access_service, router):
    """Case 5: read_preview existing file, no session -> session_required + request created"""

    before_count = access_service.session_request_store.count()

    result = _read(router, "read_preview", ReadPreviewParams(path="test_file.txt"))

    after_count = access_service.session_request_store.count()

    assert result.outcome == "session_required", "Should require session for external client"
    assert result.meta.get("request_created") is True, "Should create session request"
    assert after_count == before_count + 1, "Should increment pending request count"


def test_read_preview_with_session_allowed(access_service, router):
    """Case 6: read_preview with valid session -> allowed"""

    # flow: request -> approve -> session
    result_before = _read(router, "read_preview", ReadPreviewParams(path="test_file.txt"))
    assert result_before.outcome == "session_required", "Should create session request"

    approved_request = access_service.session_request_store.approve("external_1")
    assert approved_request is not None, "Session request should be approved"

    # simulates admin CLI session creation
    current_revision = access_service.session_store.get_current_root_revision()
    access_service.session_manager.create_session("external_1", current_revision)

    # active-by-existence; no status field
    session = access_service.session_store.get("external_1")
    assert session is not None, "Session should exist"

    pre = router.gate.precheck("external_1", "read_preview", channel="http")
    decision = router.gate.authorize(pre)
    assert decision.status == "allow", "Should allow read_preview with valid session"
    assert decision.client_type == "external"
    assert decision.action == "read_preview"

    result = _read(router, "read_preview", ReadPreviewParams(path="test_file.txt"))
    assert result.outcome == "success"


def test_append_requires_existing_file(router):
    """Bonus: append on non-existent file -> denied"""

    result = router.route_write(
        "external_1", "append",
        WriteContentParams(path="non_existent.txt", content="x"),
    )

    assert result.outcome == "denied", "Should deny append on missing file"
    assert "file_not_found" in result.reason, "Reason should mention file_not_found"


def test_unknown_action_denied(router):
    """Defense-in-depth: unknown action -> denied (action whitelist)."""

    decision = router.gate.precheck("external_1", "unknown_action", channel="http")
    assert decision.status == "denied", "Unknown action should be denied"
    assert decision.reason.value == "unknown_action"

    result = router.route_read(
        "external_1", "unknown_action", ReadPreviewParams(path="test_file.txt")
    )
    assert result.outcome == "denied"
    assert result.reason == "unknown_action"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
