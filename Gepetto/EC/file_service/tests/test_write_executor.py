# ---
# Header_Standard: "V1.4"
# Title: "WriteExecutor Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests.WriteExecutor"
# FilePath: "Gepetto/EC/file_service/tests/test_write_executor.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for WriteExecutor: workspace-stateless executor
#   that resolves the target against current_client_root (real PathResolver),
#   verifies target pre-hash, then mutates via file_ops. file_ops is mocked;
#   path resolution uses the real resolver against a real temp workspace.
#   These tests exercise both adapters (execute_from_event +
#   execute_from_content), the shared core, and the typed reason_code the
#   router maps on.
# DocID: "b2c3d4e5f6a789012345678901234567890abcde"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest"
# ---

"""
WriteExecutor Unit Tests

The executor takes only file_ops; it resolves the target via
the real PathResolver against event['current_client_root']. file_ops
methods receive a ResolvedPath (not a raw path string). Tests drive both
adapters: execute_from_event (pending) and execute_from_content (auto).
"""

import hashlib
from unittest.mock import Mock

import pytest

from Gepetto.EC.contracts.domains import fileops as _fileops
from Gepetto.EC.file_service.file_ops import EditReasonError, FileOperations
from Gepetto.EC.file_service.write_executor import (
    STALE_BASE_REASON,
    TARGET_GONE_REASON_PREFIX,
    WriteExecutor,
)


@pytest.fixture
def temp_dir(tmp_path):
    workspace_root = tmp_path / "workspace"
    workspace_root.mkdir(parents=True, exist_ok=True)
    
    payload_dir = tmp_path / "payloads"
    payload_dir.mkdir(parents=True, exist_ok=True)
    
    return {
        "workspace_root": workspace_root,
        "payload_dir": payload_dir
    }


@pytest.fixture
def mock_file_ops(temp_dir):
    """Mock FileOperations.

    The executor resolves the target via the real PathResolver, then calls
    these stateless file_ops methods with a ResolvedPath. write_file /
    append_file just record the call; delete_file emulates the real
    semantics (operating on resolved.absolute) so the delete test can assert
    the file is actually removed.
    """
    file_ops = Mock(spec=FileOperations)

    file_ops.write_file = Mock(return_value={"status": "success"})
    file_ops.append_file = Mock(return_value={"status": "success"})

    def delete_file_side_effect(resolved):
        abs_path = resolved.absolute
        if not abs_path.exists():
            raise FileNotFoundError(f"File not found: {resolved.relative}")
        if abs_path.is_dir():
            raise IsADirectoryError(f"Cannot delete directory: {resolved.relative}")
        size = abs_path.stat().st_size
        abs_path.unlink()
        return {"path": resolved.relative, "bytes_deleted": size}

    file_ops.delete_file = Mock(side_effect=delete_file_side_effect)

    # The drift guard is the one thing that must NOT be faked: since M3 both
    # the auto and the pending path run it, so a stub return value would mean
    # the tests below prove nothing about whether drift is actually detected.
    # Delegated to the real implementation; the mutations stay mocked.
    file_ops.calculate_file_hash = Mock(side_effect=FileOperations.calculate_file_hash)

    return file_ops


@pytest.fixture
def write_executor(mock_file_ops):
    return WriteExecutor(file_ops=mock_file_ops)


def test_execute_write_calls_file_ops(write_executor, mock_file_ops, temp_dir):
    
    payload_file = temp_dir["payload_dir"] / "req_test123.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "success"
    assert result["bytes_written"] == len("Test Content".encode('utf-8'))
    
    assert mock_file_ops.write_file.called
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0].relative == "test.txt"
    assert call_args[1] == "Test Content"


def test_append_mixed_newlines_is_not_flattened(write_executor, mock_file_ops, temp_dir):
    """An append-side mixed_newlines refusal stays that token on both adapters.

    The generic mutate handler files unknown exceptions as
    operation_failed/domain. This refusal is typed and must not take that path.
    """
    mock_file_ops.append_file.side_effect = EditReasonError(
        _fileops.MIXED_NEWLINES.name,
        "Cannot append to file with mixed line endings: test.txt",
    )
    root = str(temp_dir["workspace_root"])
    auto = write_executor.execute_from_content(
        action="append",
        path="test.txt",
        current_client_root=root,
        content="z\n",
    )
    assert auto["status"] == "error"
    assert auto["failure_class"] == _fileops.MIXED_NEWLINES.name
    assert auto["reason_code"] == _fileops.MIXED_NEWLINES.name
    assert auto["reason"] == auto["error"]

    payload = temp_dir["payload_dir"] / "req_mixed.txt"
    payload.write_bytes(b"z\n")
    pending = write_executor.execute_from_event({
        "action": "append",
        "path": "test.txt",
        "current_client_root": root,
        "payload_file": str(payload),
    })
    assert pending["failure_class"] == _fileops.MIXED_NEWLINES.name
    assert pending["reason_code"] == _fileops.MIXED_NEWLINES.name
    assert pending["reason_code"] != "operation_failed"


def test_execute_append_prehash_absent_target_gone(write_executor, mock_file_ops, temp_dir):
    """append carrying target_pre_hash whose target is absent at exec
    fails target_gone (integrity) BEFORE any mutate — no recreate."""
    payload_file = temp_dir["payload_dir"] / "req_test456.txt"
    payload_file.write_text("Append Content", encoding='utf-8')

    # target does not exist on disk + pre_hash present -> drift, not a create.
    request = {
        "action": "append",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:def456",
        "target_pre_hash": "sha256:original123"
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["reason_code"] == "target_gone"
    assert result["reason"].startswith(TARGET_GONE_REASON_PREFIX)
    assert not mock_file_ops.append_file.called
    assert not (temp_dir["workspace_root"] / "test.txt").exists()


@pytest.mark.parametrize("action", ["edit", "write"])
def test_prehash_absent_target_gone_per_carrier(action, write_executor, mock_file_ops, temp_dir):
    """any pre-hash carrier whose target vanished before exec fails
    target_gone (integrity) before mutate; nothing is written."""
    payload_file = temp_dir["payload_dir"] / f"req_{action}.txt"
    payload_file.write_text("stale content", encoding="utf-8")

    request = {
        "action": action,
        "path": "gone_target.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:payload",
        "target_pre_hash": "sha256:recorded_at_request",
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["reason_code"] == "target_gone"
    assert result["reason"].startswith(TARGET_GONE_REASON_PREFIX)
    assert not mock_file_ops.write_file.called
    assert not mock_file_ops.append_file.called
    assert not (temp_dir["workspace_root"] / "gone_target.txt").exists()


def test_path_resolution_failure_domain_error(write_executor, mock_file_ops, temp_dir):
    """A path escaping the client root is rejected by the PathResolver before
    any mutation; the executor surfaces it as a domain failure."""
    
    payload_file = temp_dir["payload_dir"] / "req_test789.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    request = {
        "action": "write",
        "path": "../../../etc/passwd",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "error"
    assert result["failure_class"] == "domain"
    assert "Path validation failed" in result["error"]
    assert not mock_file_ops.write_file.called


def test_file_ops_error_propagation(write_executor, mock_file_ops, temp_dir):
    """file_ops error -> failure_class=domain."""
    
    payload_file = temp_dir["payload_dir"] / "req_error123.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    mock_file_ops.write_file.side_effect = Exception("Disk full")
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "error"
    assert result["failure_class"] == "domain"
    assert "Disk full" in result["error"]


def test_utf8_content_handling(write_executor, mock_file_ops, temp_dir):
    
    content_utf8 = "Hello 世界 🌍 Ümläüt"
    payload_file = temp_dir["payload_dir"] / "req_utf8.txt"
    payload_file.write_text(content_utf8, encoding='utf-8')
    
    request = {
        "action": "write",
        "path": "utf8_test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "success"
    
    expected_bytes = len(content_utf8.encode('utf-8'))
    assert result["bytes_written"] == expected_bytes
    
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[1] == content_utf8


def test_unknown_action_type(write_executor, temp_dir):
    
    payload_file = temp_dir["payload_dir"] / "req_unknown.txt"
    payload_file.write_text("Test Content", encoding='utf-8')
    
    request = {
        "action": "rename",  # Not supported
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:abc123"
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "error"
    assert "Unknown action" in result["error"]


# Delete Branch + Defensive Assertion Tests

def test_execute_delete_removes_file(write_executor, temp_dir):
    """Execute with action=delete removes file and returns bytes_deleted."""
    target_file = temp_dir["workspace_root"] / "to_delete.txt"
    target_file.write_text("delete me", encoding='utf-8')
    file_size = target_file.stat().st_size
    
    request = {
        "action": "delete",
        "path": "to_delete.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "success"
    assert result["action"] == "delete"
    assert result["bytes_deleted"] == file_size
    assert not target_file.exists()


def test_execute_write_with_payload_none_hard_error(write_executor, temp_dir):
    """Write action with payload_file=None returns hard error."""
    request = {
        "action": "write",
        "path": "test.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": None,
        "payload_hash": None
    }
    
    result = write_executor.execute_from_event(request)
    
    assert result["status"] == "error"
    assert "requires payload" in result["error"]
    assert "payload_file is None" in result["error"]


def test_execute_edit_writes_content_after(write_executor, mock_file_ops, temp_dir):
    """Edit action writes payload (== content_after) to target."""
    payload_file = temp_dir["payload_dir"] / "req_edit01.txt"
    payload_file.write_text("materialized content", encoding="utf-8")

    request = {
        "action": "edit",
        "path": "edit_target.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:cafe",
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "success"
    assert result["bytes_written"] == len("materialized content".encode("utf-8"))
    # Edit dispatches to file_ops.write_file with the payload content.
    # WO-1-A routed it through a separate write_file_exact because write_file
    # still translated newlines; M4 made write_file itself byte-exact, so the
    # two collapsed back into one primitive.
    mock_file_ops.write_file.assert_called_once()
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0].relative == "edit_target.txt"
    assert call_args[1] == "materialized content"


# Target pre-hash check (owned by the executor)

def test_target_pre_hash_mismatch_integrity_failure(write_executor, mock_file_ops, temp_dir):
    """A recorded target_pre_hash that no longer matches the on-disk target
    yields an integrity failure BEFORE any mutation.

    Since M3 the pending path runs the SAME guard as the auto path, so it
    reports the same typed reason and -- like the auto path -- withholds the
    current sha rather than echoing it back to the caller."""
    # Create the target so the pre-hash check actually runs.
    target_file = temp_dir["workspace_root"] / "drifted.txt"
    target_file.write_text("current content", encoding="utf-8")

    payload_file = temp_dir["payload_dir"] / "req_drift.txt"
    payload_file.write_text("new content", encoding="utf-8")

    # The mock reports a hash that differs from the recorded target_pre_hash.
    mock_file_ops.calculate_file_hash = Mock(return_value="a" * 64)

    request = {
        "action": "write",
        "path": "drifted.txt",
        "current_client_root": str(temp_dir["workspace_root"]),
        "payload_file": str(payload_file),
        "payload_hash": "sha256:payload",
        "target_pre_hash": "b" * 64,
    }

    result = write_executor.execute_from_event(request)

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["reason_code"] == STALE_BASE_REASON
    # The current sha is NOT handed back: a caller must re-read to satisfy the
    # guard, not copy the value out of the refusal.
    assert ("a" * 64) not in repr(result)
    assert set(result["details"]) == {"path"}
    # No mutation on integrity failure.
    assert not mock_file_ops.write_file.called


# Auto adapter: execute_from_content (content in memory, target_pre_hash=None)

def test_execute_from_content_write_carries_path(write_executor, mock_file_ops, temp_dir):
    """Auto write: success result carries the canonical rel path + bytes_written."""
    result = write_executor.execute_from_content(
        action="write",
        path="auto.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="hello",
    )
    assert result["status"] == "success"
    assert result["path"] == "auto.txt"
    assert result["bytes_written"] == len("hello".encode("utf-8"))
    call_args = mock_file_ops.write_file.call_args[0]
    assert call_args[0].relative == "auto.txt"
    assert call_args[1] == "hello"


def test_execute_from_content_delete_carries_path(write_executor, temp_dir):
    """Auto delete: success carries action=delete + path + bytes_deleted."""
    target = temp_dir["workspace_root"] / "del.txt"
    target.write_text("bye", encoding="utf-8")
    result = write_executor.execute_from_content(
        action="delete",
        path="del.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content=None,
    )
    assert result["status"] == "success"
    assert result["action"] == "delete"
    assert result["path"] == "del.txt"
    assert result["bytes_deleted"] == len("bye".encode("utf-8"))
    assert not target.exists()


def test_execute_from_content_never_checks_pre_hash(write_executor, mock_file_ops, temp_dir):
    """Auto path uses target_pre_hash=None: no drift check even when the target
    already exists (the invariant the router relies on)."""
    target = temp_dir["workspace_root"] / "exists.txt"
    target.write_text("old", encoding="utf-8")
    mock_file_ops.calculate_file_hash = Mock()
    result = write_executor.execute_from_content(
        action="write",
        path="exists.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="new",
    )
    assert result["status"] == "success"
    assert not mock_file_ops.calculate_file_hash.called


# Typed reason_code production (the discriminator the router maps on, 3.3)

def test_reason_code_path_validation(write_executor, temp_dir):
    """Boundary escape -> reason_code=path_validation."""
    result = write_executor.execute_from_content(
        action="write",
        path="../../etc/passwd",
        current_client_root=str(temp_dir["workspace_root"]),
        content="x",
    )
    assert result["status"] == "error"
    assert result["reason_code"] == "path_validation"


def test_reason_code_file_not_found_on_delete(write_executor, temp_dir):
    """Delete of a missing target -> reason_code=file_not_found."""
    result = write_executor.execute_from_content(
        action="delete",
        path="missing.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content=None,
    )
    assert result["status"] == "error"
    assert result["reason_code"] == "file_not_found"


def test_reason_code_is_directory_on_delete(write_executor, temp_dir):
    """Delete of a directory -> reason_code=is_directory."""
    (temp_dir["workspace_root"] / "subdir").mkdir()
    result = write_executor.execute_from_content(
        action="delete",
        path="subdir",
        current_client_root=str(temp_dir["workspace_root"]),
        content=None,
    )
    assert result["status"] == "error"
    assert result["reason_code"] == "is_directory"


def test_reason_code_operation_failed_on_file_ops_error(write_executor, mock_file_ops, temp_dir):
    """A generic file_ops error -> reason_code=operation_failed."""
    mock_file_ops.write_file.side_effect = RuntimeError("disk full")
    result = write_executor.execute_from_content(
        action="write",
        path="x.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="x",
    )
    assert result["status"] == "error"
    assert result["reason_code"] == "operation_failed"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# ---------------------------------------------------------------------------
# Snapshot pre-hash on the auto path (BL-084 AP-1 M5)
# ---------------------------------------------------------------------------
#
# Bare 64-hex over the target's raw bytes, checked immediately before the write.
# Distinct carrier from target_pre_hash, which is the pending path's
# "sha256:<hex>" and stays exactly as it was.


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def test_expected_sha256_matching_lets_the_write_through(
    write_executor, mock_file_ops, temp_dir
):
    target = temp_dir["workspace_root"] / "stable.txt"
    target.write_bytes(b"current\n")

    result = write_executor.execute_from_content(
        action="edit",
        path="stable.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="edited\n",
        expected_sha256=_sha(b"current\n"),
    )

    assert result["status"] == "success"
    mock_file_ops.write_file.assert_called_once()


def test_expected_sha256_drift_is_refused_before_any_mutation(
    write_executor, mock_file_ops, temp_dir
):
    """The window this AP closes: the target changed between materialization and
    the write. Refused as integrity, and NOT as operation_failed -- a drifted
    target is a correctly refused operation, not a failed one."""
    target = temp_dir["workspace_root"] / "drifting.txt"
    target.write_bytes(b"content at snapshot time\n")
    stale_base = _sha(b"content at snapshot time\n")

    # Someone else writes between the snapshot and the execute.
    target.write_bytes(b"content someone else wrote\n")

    result = write_executor.execute_from_content(
        action="edit",
        path="drifting.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="edited from the stale view\n",
        expected_sha256=stale_base,
    )

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["reason_code"] == STALE_BASE_REASON
    assert result["reason_code"] != "operation_failed"
    assert not mock_file_ops.write_file.called
    # The other writer's content is intact.
    assert target.read_bytes() == b"content someone else wrote\n"


def test_expected_sha256_drift_never_echoes_the_current_sha(
    write_executor, temp_dir
):
    """Same rule the contract declares for stale_base in file_ops: handing back
    the current sha would let a caller satisfy the guard by echo instead of by
    re-reading."""
    target = temp_dir["workspace_root"] / "drifting.txt"
    target.write_bytes(b"now\n")
    current = _sha(b"now\n")

    result = write_executor.execute_from_content(
        action="edit",
        path="drifting.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="x",
        expected_sha256=_sha(b"then\n"),
    )

    assert result["reason_code"] == STALE_BASE_REASON
    assert current not in repr(result)
    assert set(result["details"]) == {"path"}


def test_expected_sha256_reason_code_is_the_declared_contract_token():
    assert STALE_BASE_REASON == _fileops.STALE_BASE.name
    assert _fileops.STALE_BASE.data_fields == ()


def test_expected_sha256_missing_target_is_target_gone_not_a_create(
    write_executor, mock_file_ops, temp_dir
):
    """A base sha asserts a known prior state; an absent target is drift, not a
    create opportunity. Reuses the existing target_gone family."""
    result = write_executor.execute_from_content(
        action="edit",
        path="vanished.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="edited\n",
        expected_sha256=_sha(b"was here\n"),
    )

    assert result["status"] == "error"
    assert result["failure_class"] == "integrity"
    assert result["reason_code"] == "target_gone"
    assert result["reason"].startswith(TARGET_GONE_REASON_PREFIX)
    assert not mock_file_ops.write_file.called


def test_omitting_expected_sha256_keeps_todays_behaviour(
    write_executor, mock_file_ops, temp_dir
):
    """M5's compatibility half: a caller with no drift window passes nothing,
    and no hash is read even though the target exists."""
    target = temp_dir["workspace_root"] / "exists.txt"
    target.write_bytes(b"old\n")
    mock_file_ops.calculate_file_hash = Mock()

    result = write_executor.execute_from_content(
        action="write",
        path="exists.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="new",
    )

    assert result["status"] == "success"
    assert not mock_file_ops.calculate_file_hash.called


def test_expected_sha256_is_not_the_calculate_file_hash_spelling(
    write_executor, temp_dir
):
    """The two carriers use two spellings on purpose; passing the prefixed form
    into the bare-hex parameter must fail closed, not match by accident."""
    target = temp_dir["workspace_root"] / "t.txt"
    target.write_bytes(b"content\n")

    result = write_executor.execute_from_content(
        action="edit",
        path="t.txt",
        current_client_root=str(temp_dir["workspace_root"]),
        content="x",
        expected_sha256="sha256:" + _sha(b"content\n"),
    )

    assert result["status"] == "error"
    assert result["reason_code"] == STALE_BASE_REASON


# ============================================================================
# BL-154 M4 — uniform refusal keys across the drift guard's two branches
# ============================================================================


def test_stale_base_and_target_gone_carry_the_same_keys(write_executor, temp_dir):
    """Both branches of the expected_sha256 drift guard are refusals of the same
    kind and must hand back the same key set.

    stale_base used to omit `reason` while its target_gone sibling carried it.
    The hub's `reason or error` fallback hid that, so the hole was invisible
    rather than harmless: any consumer reading `reason` alone got a populated
    payload from one branch and nothing from the other. The assertion is on the
    key sets being EQUAL, not on `reason` being present, so the two branches
    cannot drift apart again in either direction.
    """
    root = temp_dir["workspace_root"]

    # Branch 1: the target drifted -> stale_base.
    drifted = root / "drifted.txt"
    drifted.write_bytes(b"content at snapshot time\n")
    stale_base = _sha(b"content at snapshot time\n")
    drifted.write_bytes(b"content someone else wrote\n")
    stale = write_executor.execute_from_content(
        action="edit",
        path="drifted.txt",
        current_client_root=str(root),
        content="edited from the stale view\n",
        expected_sha256=stale_base,
    )

    # Branch 2: the target vanished -> target_gone.
    gone = write_executor.execute_from_content(
        action="edit",
        path="never_existed.txt",
        current_client_root=str(root),
        content="edited from the stale view\n",
        expected_sha256=_sha(b"anything\n"),
    )

    assert stale["reason_code"] == STALE_BASE_REASON
    assert gone["reason_code"] == "target_gone"
    assert set(stale) == set(gone)

    # `reason` and `error` are the same single string on both branches: one
    # refusal, one sentence, whichever field the consumer happens to read.
    for result in (stale, gone):
        assert result["reason"] == result["error"]
        assert result["reason"]

    # The stale_base sentence still tells the caller what to do about it, and
    # still withholds the current sha (the guard exists to demand a re-read).
    assert "re-read the file" in stale["reason"]
    assert _sha(b"content someone else wrote\n") not in repr(stale)
