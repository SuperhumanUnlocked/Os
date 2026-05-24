# ---
# Header_Standard: "V1.4"
# Title: "ConfirmationHub Unit Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.ConfirmationHub.Tests"
# FilePath: "Gepetto/M2/flow/tests/test_confirmation_hub.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for ConfirmationHub: SQLite-backed state machine,
#   integrity checks, payload management. Post-BL-05X (AP-6).
# DocID: "a1b2c3d4e5f6789012345678901234567890abcd"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
ConfirmationHub Unit Tests (post-BL-05X)

Tests:
1. create_request → store row + payload file created
2. approve_request success → executes, cleans payload, store status=executed
3. approve_request with payload_hash mismatch → rejects, cleans payload
4. approve_request with target_pre_hash mismatch → rejects, cleans payload
   (BL-05X behavioural drift: legacy kept payload; no retry workflow ever
   existed, so payload is now cleaned for symmetry)
5. reject_request → updates store status, persists reason, cleans payload
6. cleanup_expired_requests → marks expired, cleans payloads
7. content=None (delete) infrastructure
8. get_pending_requests shape + pending filter + client_id filter
"""

import json
import hashlib
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock

import pytest

from Gepetto.M2.flow.confirmation_hub import ConfirmationHub
from Gepetto.EC.file_service.write_executor import WriteExecutor
from Gepetto.EC.file_service.test_support import apply_access_migrations


@pytest.fixture
def temp_dir(tmp_path):
    """Create temporary directory structure for tests"""
    data_dir = tmp_path / "data"
    payload_dir = data_dir / "pending_payloads"
    workspace_root = tmp_path / "workspace"

    data_dir.mkdir(parents=True, exist_ok=True)
    payload_dir.mkdir(parents=True, exist_ok=True)
    workspace_root.mkdir(parents=True, exist_ok=True)

    db_file = data_dir / "access.db"

    # Apply the access.db migrations (001_initial + 002_pending_writes)
    # so the pending_writes table exists before any store call.
    apply_access_migrations(db_file)

    return {
        "db_file": db_file,
        "payload_dir": payload_dir,
        "workspace_root": workspace_root,
    }


@pytest.fixture
def mock_config():
    """Mock configuration"""
    return {
        "confirmations": {
            "default_timeout_minutes": 60
        }
    }


@pytest.fixture
def mock_write_executor():
    """Mock WriteExecutor"""
    executor = Mock(spec=WriteExecutor)
    executor.execute = Mock(return_value={"status": "success", "bytes_written": 100})
    return executor


@pytest.fixture
def confirmation_hub(temp_dir, mock_config, mock_write_executor):
    """Create ConfirmationHub instance for testing (SQLite-backed)."""
    return ConfirmationHub(
        db_file=temp_dir["db_file"],
        payload_dir=temp_dir["payload_dir"],
        workspace_root=temp_dir["workspace_root"],
        config=mock_config,
        write_executor=mock_write_executor,
    )


# ============================================================================
# Test 1: create_request → store row + payload file created
# ============================================================================

def test_create_request_creates_row_and_payload(confirmation_hub, temp_dir):
    """create_request inserts a pending row and writes the payload file."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World",
        target_pre_hash=None,
    )

    # request_id format
    assert request_id.startswith("req_")
    assert len(request_id) == 16  # req_ + 12 hex chars

    # Store row exists and is pending
    record = confirmation_hub.store.get(request_id)
    assert record is not None
    assert record.status == "pending"
    assert record.client_id == "test_client"
    assert record.action == "write"
    assert record.path == "test.txt"
    assert record.payload_bytes == len("Hello World".encode('utf-8'))
    assert record.preview == "Hello World"
    assert record.payload_hash is not None
    assert record.payload_hash.startswith("sha256:")

    # Payload file created
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert payload_file.exists()
    assert payload_file.read_text(encoding='utf-8') == "Hello World"


# ============================================================================
# Test 2: approve_request success → executes, cleans payload
# ============================================================================

def test_approve_request_success_executes_and_cleans(confirmation_hub, temp_dir, mock_write_executor):
    """Successful approval executes the operation and cleans the payload."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
    )

    mock_write_executor.execute.return_value = {
        "status": "success",
        "bytes_written": 12,
    }

    result = confirmation_hub.approve_request(request_id, approved_by="admin")

    assert result.outcome == "executed"
    assert result.current_status == "executed"
    assert result.details["written_bytes"] == 12
    assert mock_write_executor.execute.called

    # Store state transitioned to executed
    record = confirmation_hub.store.get(request_id)
    assert record.status == "executed"
    assert record.resolved_by == "admin"
    assert record.resolved_at is not None
    # result_json carries execution metadata as valid JSON
    rj = json.loads(record.result_json)
    assert rj["written_bytes"] == 12

    # Payload cleaned on success
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


def test_approve_request_propagates_approved_by_to_result(
    confirmation_hub, temp_dir, mock_write_executor
):
    """approve_request passes approved_by to the store and back through the result.

    Pin-test for BL-05Y AP-4a IST-Revision D (Hub-API truth-flow symmetry):
    the approve_request success path re-reads the record after mark_executed
    so OperationResult.resolved_by reflects the actual approving actor rather
    than being silently dropped. Without this, HTTP/MCP callers cannot tell
    who approved a write — the AP-2b mechanical migration left this hole.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
    )

    mock_write_executor.execute.return_value = {
        "status": "success",
        "bytes_written": 12,
    }

    result = confirmation_hub.approve_request(request_id, approved_by="internal_0")

    assert result.outcome == "executed"
    # Truth-flow: the approving actor surfaces on the result, not just in
    # the store. Mirrors the reject_request behaviour.
    assert result.resolved_by == "internal_0"
    assert result.resolved_at is not None


# ============================================================================
# Test 3: approve_request with payload_hash mismatch → rejects, cleans payload
# ============================================================================

def test_approve_request_payload_hash_mismatch_rejects(confirmation_hub, temp_dir):
    """Payload hash mismatch causes rejection and payload cleanup."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Original Content",
    )

    # Modify payload file to break hash
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("Modified Content", encoding='utf-8')

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.failure_class == "integrity"
    assert result.current_status == "failed"
    assert "hash mismatch" in (result.reason or "").lower()

    # BL-05X TQ-3 ordering (AP-2b correction): hash-mismatch after store.approve
    # transitions via mark_failed → status='failed', result_json carries 'error',
    # NOT 'reason' (mark_failed schema).
    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert "hash mismatch" in rj["error"].lower()

    # Payload cleaned
    assert not payload_file.exists()


# ============================================================================
# Test 4: approve_request with target_pre_hash mismatch → rejects, cleans payload
# (BL-05X behavioural drift: legacy kept payload "for retry"; no retry
# workflow exists, so payload is now cleaned for symmetry)
# ============================================================================

def test_approve_request_target_hash_mismatch_rejects_and_cleans(confirmation_hub, temp_dir):
    """Target hash mismatch rejects and cleans payload (post-BL-05X drift)."""

    target_file = temp_dir["workspace_root"] / "test.txt"
    target_file.write_text("Original Target", encoding='utf-8')

    sha256 = hashlib.sha256()
    with target_file.open('rb') as f:
        sha256.update(f.read())
    target_pre_hash = f"sha256:{sha256.hexdigest()}"

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="append",
        path="test.txt",
        content="Append Content",
        target_pre_hash=target_pre_hash,
    )

    # Modify target file (break pre-hash)
    target_file.write_text("Modified Target", encoding='utf-8')

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.failure_class == "integrity"
    assert result.current_status == "failed"
    assert "target file changed" in (result.reason or "").lower()

    # BL-05X TQ-3 ordering (AP-2b correction): target-mismatch after store.approve
    # transitions via mark_failed → status='failed', result_json carries 'error'.
    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert "target file changed" in rj["error"].lower()

    # BL-05X drift: payload is NOW cleaned (legacy kept it)
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


# ============================================================================
# Test 5: reject_request → updates state, cleans payload
# ============================================================================

def test_reject_request_updates_state_and_cleans(confirmation_hub, temp_dir):
    """reject_request transitions to rejected, persists reason, cleans payload."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
    )

    result = confirmation_hub.reject_request(request_id, reason="manual rejection")

    assert result.outcome == "rejected"
    assert result.current_status == "rejected"

    record = confirmation_hub.store.get(request_id)
    assert record.status == "rejected"
    assert record.resolved_by == "admin"
    assert record.resolved_at is not None
    rj = json.loads(record.result_json)
    assert rj["reason"] == "manual rejection"

    # Payload cleaned
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


def test_reject_request_propagates_rejected_by(
    confirmation_hub, temp_dir
):
    """reject_request passes rejected_by to the store and back through the result.

    Pin-test for BL-05Y AP-4a IST-Revision D (Hub-API truth-flow):
    rejected_by is the new parameter on reject_request. Previously the Hub
    hardcoded resolved_by="admin" regardless of caller — HTTP rejects always
    looked like admin rejected. Now the caller's identity propagates end-to-end.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
    )

    result = confirmation_hub.reject_request(
        request_id,
        reason="stale draft",
        rejected_by="internal_0",
    )

    assert result.outcome == "rejected"
    assert result.current_status == "rejected"
    # Truth-flow: rejected_by surfaces on the result, not just in the store.
    assert result.resolved_by == "internal_0"
    assert result.resolved_at is not None
    assert result.reason == "stale draft"

    # Store record reflects the actual rejecter, not hardcoded "admin".
    record = confirmation_hub.store.get(request_id)
    assert record.resolved_by == "internal_0"


# ============================================================================
# Test 6: cleanup_expired_requests → marks expired, cleans payloads
# ============================================================================

def test_cleanup_expired_marks_and_cleans(confirmation_hub, temp_dir):
    """Expired requests are transitioned to expired and their payloads removed."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
    )

    # Force expiry directly in the DB
    past_iso = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    import sqlite3
    conn = sqlite3.connect(temp_dir["db_file"])
    try:
        conn.execute(
            "UPDATE pending_writes SET expires_at = ? WHERE request_id = ?",
            (past_iso, request_id),
        )
        conn.commit()
    finally:
        conn.close()

    count = confirmation_hub.cleanup_expired_requests()
    assert count == 1

    record = confirmation_hub.store.get(request_id)
    assert record.status == "expired"
    assert record.resolved_by == "system"
    assert record.resolved_at is not None

    # Payload cleaned
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


# ============================================================================
# content=None (delete) infrastructure
# ============================================================================

def test_create_request_content_none_no_payload_file(confirmation_hub, temp_dir):
    """create_request with content=None creates no payload file on disk."""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None,
        target_pre_hash="sha256:abc123",
    )

    # No payload file
    payload_files = list(temp_dir["payload_dir"].iterdir())
    assert len(payload_files) == 0

    # Store row has the expected None fields
    record = confirmation_hub.store.get(request_id)
    assert record.payload_hash is None
    assert record.preview is None
    assert record.payload_bytes == 0
    assert record.action == "delete"
    assert record.target_pre_hash == "sha256:abc123"


def test_create_request_with_content_still_works(confirmation_hub, temp_dir):
    """create_request with content still creates a payload file (regression guard)."""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World",
    )

    payload_files = list(temp_dir["payload_dir"].iterdir())
    assert len(payload_files) == 1

    record = confirmation_hub.store.get(request_id)
    assert record.payload_hash is not None
    assert record.preview == "Hello World"
    assert record.payload_bytes == len("Hello World".encode('utf-8'))


def test_approve_request_content_none_skips_payload_hash(confirmation_hub, temp_dir):
    """approve_request for content=None skips payload hash verification."""
    target_file = temp_dir["workspace_root"] / "doomed.txt"
    target_file.write_text("delete me", encoding='utf-8')

    confirmation_hub.write_executor.execute = Mock(
        return_value={"status": "success", "action": "delete", "bytes_deleted": 9}
    )

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None,
    )

    result = confirmation_hub.approve_request(request_id)
    assert result.outcome == "executed"
    assert result.current_status == "executed"
    assert result.details["written_bytes"] == 9

    record = confirmation_hub.store.get(request_id)
    assert record.status == "executed"


# ============================================================================
# get_pending_requests() — shape, pending filter, client_id filter
# ============================================================================

def test_get_pending_requests_shape_and_pending_filter(confirmation_hub):
    """get_pending_requests() returns required fields and filters non-pending out."""
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1",
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2",
    )

    pending = confirmation_hub.get_pending_requests()
    assert len(pending) == 2

    for req in pending:
        assert req["status"] == "pending"
        assert "request_id" in req
        assert "client_id" in req
        assert "action" in req
        assert "path" in req
        assert "created_at" in req
        assert "expires_at" in req
        assert "preview" in req

    request_id = pending[0]["request_id"]
    confirmation_hub.approve_request(request_id)

    pending_after = confirmation_hub.get_pending_requests()
    assert len(pending_after) == 1
    assert pending_after[0]["request_id"] != request_id


def test_get_pending_requests_client_id_filter(confirmation_hub):
    """get_pending_requests(client_id=...) filters by client."""
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1",
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2",
    )

    all_pending = confirmation_hub.get_pending_requests()
    assert len(all_pending) == 2

    claude_pending = confirmation_hub.get_pending_requests(client_id="claude_desktop")
    assert len(claude_pending) == 1
    assert claude_pending[0]["client_id"] == "claude_desktop"

    chatgpt_pending = confirmation_hub.get_pending_requests(client_id="chatgpt_desktop")
    assert len(chatgpt_pending) == 1
    assert chatgpt_pending[0]["client_id"] == "chatgpt_desktop"


# ============================================================================
# BL-05Y AP-4b Revision F: get_request Read-Path-Wahrheit
#
# Verifies that terminal records reconstruct reason + failure_class from
# result_json into the returned OperationResult.
# ============================================================================

def test_get_request_rejected_reconstructs_reason(confirmation_hub):
    """get_request on a rejected record surfaces the operator reason."""
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="reject_test.txt",
        content="Some content",
    )
    confirmation_hub.reject_request(
        request_id, reason="operator declined", rejected_by="admin"
    )

    result = confirmation_hub.get_request(request_id)

    assert result.outcome == "rejected"
    assert result.current_status == "rejected"
    assert result.reason == "operator declined"
    assert result.resolved_by == "admin"
    assert result.resolved_at is not None
    # failure_class stays None for rejected; it only applies to failed.
    assert result.failure_class is None


def test_get_request_failed_reconstructs_failure_class(confirmation_hub, temp_dir):
    """get_request on a failed record surfaces failure_class + reason from result_json."""
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="fail_test.txt",
        content="Original Content",
    )
    # Force a failed terminal state via payload tampering.
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("Tampered Content", encoding='utf-8')
    approve_result = confirmation_hub.approve_request(request_id)
    assert approve_result.outcome == "failed"
    assert approve_result.failure_class == "integrity"

    # Now read it back via get_request — the Read-Path must reconstruct
    # both failure_class and reason from result_json (BL-05Y AP-4b Revision F).
    result = confirmation_hub.get_request(request_id)

    assert result.outcome == "failed"
    assert result.current_status == "failed"
    assert result.failure_class == "integrity"
    assert result.reason is not None
    assert "hash mismatch" in result.reason.lower()


def test_get_request_pending_has_no_outcome(confirmation_hub):
    """get_request on a pending record returns outcome=None (terminal-only on Read-Path).

    BL-05Y AP-4b Revision F: outcome is set only for terminal records.
    Pending and approved records leave outcome=None because the operation
    has not yet produced an outcome.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="pending_test.txt",
        content="Some content",
    )

    result = confirmation_hub.get_request(request_id)

    assert result.outcome is None
    assert result.current_status == "pending"
    assert result.reason is None
    assert result.failure_class is None
    assert result.resolved_by is None
    assert result.resolved_at is None


def test_get_request_tolerates_malformed_result_json(confirmation_hub, monkeypatch):
    """Read-Path helper returns (None, None) on malformed result_json instead of raising.

    Future-drift safety net (BL-05Y AP-4b Revision F): a worker-bee that
    writes via an older code path could leave non-JSON in result_json.
    The Read-Path remains usable.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="malformed_test.txt",
        content="Some content",
    )
    confirmation_hub.reject_request(request_id, reason="will be corrupted", rejected_by="admin")

    # Monkeypatch the store to return a malformed result_json on get().
    original_get = confirmation_hub.store.get

    def corrupt_get(req_id):
        rec = original_get(req_id)
        if rec is None:
            return None
        from dataclasses import replace
        return replace(rec, result_json="{ not valid json }")

    monkeypatch.setattr(confirmation_hub.store, "get", corrupt_get)

    result = confirmation_hub.get_request(request_id)

    assert result.outcome == "rejected"
    assert result.current_status == "rejected"
    # Tolerant read: malformed JSON yields None for both fields.
    assert result.reason is None
    assert result.failure_class is None
