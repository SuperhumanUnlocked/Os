"""
ConfirmationHub Unit Tests

Tests:
1. create_request → store row + payload file created
2. approve_request success → executes, cleans payload, store status=executed
3. approve_request with payload_hash mismatch → rejects, cleans payload
4. approve_request with target_pre_hash mismatch → failed/integrity, cleans payload
5. reject_request → updates store status, persists reason, cleans payload
6. cleanup_expired_requests → marks expired, cleans payloads
7. content=None (delete) infrastructure
8. get_pending_requests shape + pending filter + client_id filter
9. drift-gate: client_root_changed rejection, two
   client_root_unverifiable triggers (no current root, legacy NULL
   snapshot), and the current_client_root carrier in the executor event
10. capability-gate re-entry (BL-165 D1): approval authorizes the requester
   through the bound gate (PendingRef); its root feeds the drift-gate, a
   denial closes the request; an unbound Hub approves nothing
"""

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from Gepetto.EC.file_service.file_ops import FileOperations
from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.EC.file_service.write_executor import (
    TARGET_GONE_REASON_PREFIX,
    WriteExecutor,
)
from Gepetto.M2.flow.confirmation_hub import (
    CLIENT_ROOT_CHANGED_REASON,
    CLIENT_ROOT_UNVERIFIABLE_REASON,
    EXECUTOR_EXCEPTION_AFTER_APPROVAL,
    OPERATOR_REJECT_REASON,
    STALE_APPROVED_PROJECTION_REASON,
    ConfirmationHub,
)
from Gepetto.M2.flow.stores.pending_store import ApprovalResult
from Gepetto.M2.policy.capability_gate import (
    GateDenial,
    GateReason,
    PendingRef,
    Permit,
)

# Lexical stand-in roots for the drift-gate. The gate is a
# normcase+normpath string compare with NO filesystem access, so these need
# not be real paths — only consistent across create/approve in a pass case.
# A pass case uses CLIENT_ROOT on both sides; OTHER_CLIENT_ROOT drives the
# client_root_changed mismatch test.
CLIENT_ROOT = "/clients/test_client"
OTHER_CLIENT_ROOT = "/clients/other_client"


class _StubGate:
    """The capability gate as the Hub sees it: ``authorize(PendingRef)``
    answers a Permit carrying the requester's CURRENT root, or ``denial``."""

    def __init__(self, root=CLIENT_ROOT, denial=None):
        self.root = root
        self.denial = denial
        self.calls = []

    def authorize(self, ref):
        self.calls.append(ref)
        if self.denial is not None:
            return self.denial
        return Permit(
            client_id=ref.requester, client_type="external", action="write",
            cluster="file_access", kind="write", mode="confirmation",
            workspace_root=self.root, max_lines=0, max_bytes=0,
            approval_mode="workflow",
        )


def _bind(hub, root=CLIENT_ROOT, denial=None):
    gate = _StubGate(root, denial)
    hub.bind_gate(gate)
    return gate


@pytest.fixture
def temp_dir(tmp_path):
    data_dir = tmp_path / "data"
    payload_dir = data_dir / "pending_payloads"
    workspace_root = tmp_path / "workspace"

    data_dir.mkdir(parents=True, exist_ok=True)
    payload_dir.mkdir(parents=True, exist_ok=True)
    workspace_root.mkdir(parents=True, exist_ok=True)

    db_file = data_dir / "access.db"

    # Apply the access.db migrations (001_initial + 002_pending_writes +
    # 003_pending_client_root) so the pending_writes table — including the
    # client_root_at_request column — exists before any store call.
    apply_access_migrations(db_file)

    return {
        "db_file": db_file,
        "payload_dir": payload_dir,
        "workspace_root": workspace_root,
    }


@pytest.fixture
def mock_write_executor():
    executor = Mock(spec=WriteExecutor)
    executor.execute_from_event = Mock(return_value={"status": "success", "bytes_written": 100})
    return executor


@pytest.fixture
def confirmation_hub(temp_dir, mock_write_executor):
    hub = ConfirmationHub(
        db_file=temp_dir["db_file"],
        payload_dir=temp_dir["payload_dir"],
        write_executor=mock_write_executor,
    )
    _bind(hub)
    return hub


# Test 1: create_request → store row + payload file created

def test_create_request_creates_row_and_payload(confirmation_hub, temp_dir):
    """create_request inserts a pending row and writes the payload file."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World",
        target_pre_hash=None,
        # Supplied, not derived: since BL-084 AP-2 the Hub stores the preview
        # the Router projected and computes none of its own, so a test that
        # wants one on the record has to pass one -- exactly as the Router does.
        preview="Hello World",
        client_root_at_request=CLIENT_ROOT,
    )

    # request_id format
    assert request_id.startswith("req_")
    assert len(request_id) == 16  # req_ + 12 hex chars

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

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert payload_file.exists()
    assert payload_file.read_text(encoding='utf-8') == "Hello World"


# Test 2: approve_request success → executes, cleans payload

def test_approve_request_success_executes_and_cleans(confirmation_hub, temp_dir, mock_write_executor):
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    mock_write_executor.execute_from_event.return_value = {
        "status": "success",
        "bytes_written": 12,
    }

    result = confirmation_hub.approve_request(
        request_id, approved_by="admin"
    )

    assert result.outcome == "executed"
    assert result.current_status == "executed"
    assert result.details["written_bytes"] == 12
    assert mock_write_executor.execute_from_event.called

    record = confirmation_hub.store.get(request_id)
    assert record.status == "executed"
    assert record.resolved_by == "admin"
    assert record.resolved_at is not None
    # result_json carries execution metadata as valid JSON
    rj = json.loads(record.result_json)
    assert rj["written_bytes"] == 12

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


def test_approve_request_propagates_approved_by_to_result(
    confirmation_hub, temp_dir, mock_write_executor
):
    """Pin: approve success path re-reads the record after mark_executed so
    result.resolved_by reflects the approving actor (else HTTP/MCP callers
    cannot tell who approved). Mirrors reject_request."""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    mock_write_executor.execute_from_event.return_value = {
        "status": "success",
        "bytes_written": 12,
    }

    result = confirmation_hub.approve_request(
        request_id, approved_by="internal_0"
    )

    assert result.outcome == "executed"
    # Truth-flow: the approving actor surfaces on the result, not just in
    # the store. Mirrors the reject_request behaviour.
    assert result.resolved_by == "internal_0"
    assert result.resolved_at is not None


# Test 3: approve_request with payload_hash mismatch → rejects, cleans payload

def test_approve_request_payload_hash_mismatch_rejects(confirmation_hub, temp_dir):
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Original Content",
        client_root_at_request=CLIENT_ROOT,
    )

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("Modified Content", encoding='utf-8')

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.failure_class == "integrity"
    assert result.current_status == "failed"
    assert "hash mismatch" in (result.reason or "").lower()

    # Ordering invariant: hash-mismatch after store.approve
    # transitions via mark_failed → status='failed', result_json carries 'error',
    # NOT 'reason' (mark_failed schema).
    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert "hash mismatch" in rj["error"].lower()

    assert not payload_file.exists()


# Test 4: executor-reported target integrity failure → hub maps to failed/
# integrity and cleans payload. The target pre-hash check itself moved into
# the WriteExecutor; end-to-end detection lives in
# test_write_executor.py — this pins the Hub's mapping of the executor result.

def test_approve_request_target_hash_mismatch_rejects_and_cleans(
    confirmation_hub, temp_dir, mock_write_executor
):
    """Executor 'integrity' failure → hub maps to failed/integrity + cleans payload."""

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="append",
        path="test.txt",
        content="Append Content",
        target_pre_hash="sha256:recorded_at_request",
        client_root_at_request=CLIENT_ROOT,
    )

    # The WriteExecutor owns the target pre-hash check now and
    # reports a classified integrity failure; the Hub must surface it verbatim
    # as failed/integrity with the executor's reason.
    mock_write_executor.execute_from_event.return_value = {
        "status": "error",
        "failure_class": "integrity",
        "error": "Target file changed since request (retry with new request)",
        "details": {
            "expected": "sha256:recorded_at_request",
            "actual": "sha256:actual_now",
            "path": "/clients/test_client/test.txt",
        },
    }

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.failure_class == "integrity"
    assert result.current_status == "failed"
    assert "target file changed" in (result.reason or "").lower()

    # mark_failed → status='failed', result_json carries 'error'.
    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert "target file changed" in rj["error"].lower()

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


def test_approve_mixed_newlines_stores_domain_and_token(
    confirmation_hub, temp_dir, mock_write_executor
):
    """A FileOps token is not a FailureClass. The row keeps domain, the
    token, and the human message; a later read returns the first two."""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="append",
        path="mixed.txt",
        content="tail\n",
        client_root_at_request=CLIENT_ROOT,
    )
    message = "Cannot append to file with mixed line endings: mixed.txt"
    mock_write_executor.execute_from_event.return_value = {
        "status": "error",
        "failure_class": "mixed_newlines",
        "reason_code": "mixed_newlines",
        "reason": message,
        "error": message,
    }

    result = confirmation_hub.approve_request(
        request_id
    )

    assert result.outcome == "failed"
    assert result.failure_class == "domain"
    assert result.reason == "mixed_newlines"
    assert result.details["executor_reason"] == message

    record = confirmation_hub.store.get(request_id)
    stored = json.loads(record.result_json)
    assert stored["failure_class"] == "domain"
    assert stored["reason_code"] == "mixed_newlines"
    assert stored["error"] == message

    fresh = confirmation_hub.get_request(request_id)
    assert fresh.failure_class == "domain"
    assert fresh.reason == "mixed_newlines"
    assert fresh.current_status == "failed"


# Test 5: reject_request → updates state, cleans payload

def test_reject_request_updates_state_and_cleans(confirmation_hub, temp_dir):
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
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

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


def test_reject_request_defaults_reason_when_omitted(confirmation_hub):
    """A reject with no supplied reason falls back to OPERATOR_REJECT_REASON.

    A manual reject must never surface reason=None to the consumer; the
    operator's UI decline IS the reason. The default lands on both the direct
    result and the persisted result_json (the poll path reads the latter).
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    result = confirmation_hub.reject_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == OPERATOR_REJECT_REASON

    record = confirmation_hub.store.get(request_id)
    rj = json.loads(record.result_json)
    assert rj["reason"] == OPERATOR_REJECT_REASON


def test_reject_request_propagates_rejected_by(
    confirmation_hub, temp_dir
):
    """reject_request passes rejected_by to the store and back through the result.

    Pin-test for Hub-API truth-flow: rejected_by propagates the caller's
    identity end-to-end (not a hardcoded "admin").
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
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


# Test 6: cleanup_expired_requests → marks expired, cleans payloads

def test_cleanup_expired_marks_and_cleans(confirmation_hub, temp_dir):
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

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

    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    assert not payload_file.exists()


# content=None (delete) infrastructure

def test_create_request_content_none_no_payload_file(confirmation_hub, temp_dir):
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None,
        target_pre_hash="sha256:abc123",
        client_root_at_request=CLIENT_ROOT,
    )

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
        preview="Hello World",
        client_root_at_request=CLIENT_ROOT,
    )

    payload_files = list(temp_dir["payload_dir"].iterdir())
    assert len(payload_files) == 1

    record = confirmation_hub.store.get(request_id)
    assert record.payload_hash is not None
    assert record.preview == "Hello World"
    assert record.payload_bytes == len("Hello World".encode('utf-8'))


def test_create_request_stores_the_supplied_preview_verbatim(confirmation_hub):
    """The Hub is storage, not text policy (BL-084 AP-2).

    It must not re-slice, re-cap or otherwise improve on what it is handed:
    the projection already happened once, at the Router, against the client's
    byte budget. A Hub that adjusted it would be the second cut this AP exists
    to remove.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="edit",
        path="test.txt",
        content="the whole post-edit file, which is NOT the preview",
        preview="--- a/test.txt\n+++ b/test.txt\n-old\n+new\n",
        client_root_at_request=CLIENT_ROOT,
    )
    record = confirmation_hub.store.get(request_id)
    assert record.preview == "--- a/test.txt\n+++ b/test.txt\n-old\n+new\n"


def test_create_request_without_a_preview_stores_none(confirmation_hub):
    """No silent fallback to slicing content: a caller that supplies no
    preview gets none, rather than a second rule quietly filling it in."""
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Hello World",
        client_root_at_request=CLIENT_ROOT,
    )
    assert confirmation_hub.store.get(request_id).preview is None


def test_approve_request_content_none_skips_payload_hash(confirmation_hub, temp_dir):
    """approve_request for content=None skips payload hash verification."""
    target_file = temp_dir["workspace_root"] / "doomed.txt"
    target_file.write_text("delete me", encoding='utf-8')

    confirmation_hub.write_executor.execute_from_event = Mock(
        return_value={"status": "success", "action": "delete", "bytes_deleted": 9}
    )

    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="delete",
        path="doomed.txt",
        content=None,
        client_root_at_request=CLIENT_ROOT,
    )

    result = confirmation_hub.approve_request(request_id)
    assert result.outcome == "executed"
    assert result.current_status == "executed"
    assert result.details["written_bytes"] == 9

    record = confirmation_hub.store.get(request_id)
    assert record.status == "executed"


# get_pending_requests() — shape, pending filter, client_id filter

def test_get_pending_requests_shape_and_pending_filter(confirmation_hub):
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1",
        client_root_at_request=CLIENT_ROOT,
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2",
        client_root_at_request=CLIENT_ROOT,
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
    confirmation_hub.create_request(
        client_id="claude_desktop",
        action="write",
        path="test1.txt",
        content="Content 1",
        client_root_at_request=CLIENT_ROOT,
    )
    confirmation_hub.create_request(
        client_id="chatgpt_desktop",
        action="append",
        path="test2.txt",
        content="Content 2",
        client_root_at_request=CLIENT_ROOT,
    )

    all_pending = confirmation_hub.get_pending_requests()
    assert len(all_pending) == 2

    claude_pending = confirmation_hub.get_pending_requests(client_id="claude_desktop")
    assert len(claude_pending) == 1
    assert claude_pending[0]["client_id"] == "claude_desktop"

    chatgpt_pending = confirmation_hub.get_pending_requests(client_id="chatgpt_desktop")
    assert len(chatgpt_pending) == 1
    assert chatgpt_pending[0]["client_id"] == "chatgpt_desktop"


# get_request Read-Path-Wahrheit
#
# Verifies that terminal records reconstruct reason + failure_class from
# result_json into the returned OperationResult.

def test_get_request_rejected_reconstructs_reason(confirmation_hub):
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="reject_test.txt",
        content="Some content",
        client_root_at_request=CLIENT_ROOT,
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
        client_root_at_request=CLIENT_ROOT,
    )
    # Force a failed terminal state via payload tampering.
    payload_file = temp_dir["payload_dir"] / f"{request_id}.txt"
    payload_file.write_text("Tampered Content", encoding='utf-8')
    approve_result = confirmation_hub.approve_request(request_id)
    assert approve_result.outcome == "failed"
    assert approve_result.failure_class == "integrity"

    # Now read it back via get_request — the Read-Path must reconstruct
    # both failure_class and reason from result_json.
    result = confirmation_hub.get_request(request_id)

    assert result.outcome == "failed"
    assert result.current_status == "failed"
    assert result.failure_class == "integrity"
    assert result.reason is not None
    assert "hash mismatch" in result.reason.lower()


def test_get_request_pending_has_no_outcome(confirmation_hub):
    """get_request on a pending record returns outcome=None (terminal-only on Read-Path).

    Outcome is set only for terminal records.
    Pending and approved records leave outcome=None because the operation
    has not yet produced an outcome.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="pending_test.txt",
        content="Some content",
        client_root_at_request=CLIENT_ROOT,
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

    Future-drift safety net: a worker-bee that
    writes via an older code path could leave non-JSON in result_json.
    The Read-Path remains usable.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="malformed_test.txt",
        content="Some content",
        client_root_at_request=CLIENT_ROOT,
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


# Approval-time drift-gate
#
# A pending whose per-client workspace root cannot be confirmed equal to the
# request-time snapshot must NOT execute. The gate runs before store.approve
# (record still pending), reuses reject_request, and produces a REJECTION
# (status 'rejected', failure_class None) — never a 'failed' integrity/domain
# outcome. Two unverifiable triggers are distinguished from a genuine change.

def test_approve_drift_changed_rejects(confirmation_hub, mock_write_executor):
    """Approval-time root mismatch rejects deterministically (no execution).

    The request-time snapshot no longer equals the current per-client root.
    Outcome is a rejection (rejection class, not failure); the WriteExecutor
    is never reached because the gate precedes store.approve.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    # The requester's root moved since the request: the gate reads it fresh.
    _bind(confirmation_hub, root=OTHER_CLIENT_ROOT)
    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == CLIENT_ROOT_CHANGED_REASON
    assert result.current_status == "rejected"
    # Rejection class, not a failure: a drift rejection carries no failure_class.
    assert result.failure_class is None
    # Executor never reached — the gate runs before store.approve.
    assert not mock_write_executor.execute_from_event.called

    record = confirmation_hub.store.get(request_id)
    assert record.status == "rejected"


def test_approve_unverifiable_missing_current_root_rejects(
    confirmation_hub, mock_write_executor
):
    """No current root at approval → unverifiable rejection.

    With no current per-client root to compare against (the capability gate
    refuses the requester as having no workspace), the Hub cannot confirm
    the snapshot and rejects with client_root_unverifiable rather than
    guessing.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    _bind(confirmation_hub, denial=GateDenial(
        GateReason.NO_WORKSPACE_ASSIGNED, "test_client", "external"))
    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == CLIENT_ROOT_UNVERIFIABLE_REASON
    assert result.current_status == "rejected"
    assert not mock_write_executor.execute_from_event.called


def test_approve_unverifiable_legacy_null_snapshot_rejects(
    confirmation_hub, temp_dir, mock_write_executor
):
    """Legacy row with NULL snapshot → unverifiable rejection.

    Migration 003 adds client_root_at_request with no backfill, so rows that
    predate it carry NULL. Such a row has no request-time snapshot to compare,
    so approval rejects with client_root_unverifiable even when a valid current
    root is supplied. Simulated by nulling the column directly — store.create
    guards against NULL/empty on insert, so this can only arise as legacy data.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )

    import sqlite3
    conn = sqlite3.connect(temp_dir["db_file"])
    try:
        conn.execute(
            "UPDATE pending_writes SET client_root_at_request = NULL WHERE request_id = ?",
            (request_id,),
        )
        conn.commit()
    finally:
        conn.close()

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == CLIENT_ROOT_UNVERIFIABLE_REASON
    assert result.current_status == "rejected"
    assert not mock_write_executor.execute_from_event.called


def test_approve_carries_current_client_root_to_executor_event(
    confirmation_hub, mock_write_executor
):
    """Successful approval carries the validated current root into the executor event.

    Carrier: _record_to_executor_event injects current_client_root into the
    dict handed to WriteExecutor.execute_from_event, which resolves the target path
    against this root. This pins the carrier's presence on the event.
    """
    request_id = confirmation_hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )
    mock_write_executor.execute_from_event.return_value = {
        "status": "success",
        "bytes_written": 12,
    }

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "executed"
    event = mock_write_executor.execute_from_event.call_args.args[0]
    assert event["current_client_root"] == CLIENT_ROOT


# ============================================================================
# capability-gate re-entry (BL-165 D1)
# ============================================================================


def _write_request(hub):
    return hub.create_request(
        client_id="test_client",
        action="write",
        path="test.txt",
        content="Test Content",
        client_root_at_request=CLIENT_ROOT,
    )


def test_approve_authorizes_the_requester_through_the_gate(
    confirmation_hub, mock_write_executor
):
    """Approval re-enters the gate for the RECORD's requester and action
    (PendingRef), never for the approving operator."""
    gate = _bind(confirmation_hub)
    request_id = _write_request(confirmation_hub)

    result = confirmation_hub.approve_request(request_id, approved_by="internal_0")

    assert result.outcome == "executed"
    assert gate.calls == [PendingRef(request_id, "test_client")]


@pytest.mark.parametrize("reason", [
    GateReason.CLUSTER_NOT_GRANTED,
    GateReason.OWNERSHIP_VIOLATION,
])
def test_approve_gate_denial_rejects_with_its_token(
    confirmation_hub, mock_write_executor, reason
):
    """A grant revoked (or a record no longer the requester's) since the
    request closes it as rejected with the gate's token; nothing executes."""
    _bind(confirmation_hub, denial=GateDenial(reason, "test_client", "external"))
    request_id = _write_request(confirmation_hub)

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == reason.value
    assert result.failure_class is None
    assert not mock_write_executor.execute_from_event.called
    assert confirmation_hub.store.get(request_id).status == "rejected"


@pytest.mark.parametrize("reason", [
    GateReason.UNKNOWN_CLIENT,
    GateReason.UNOCCUPIED_SLOT,
    GateReason.NO_WORKSPACE_ASSIGNED,
])
def test_approve_identity_denial_is_root_unverifiable(
    confirmation_hub, mock_write_executor, reason
):
    """Owner gone / unoccupied / unbound: no current root can be read, which
    is the drift-gate's own unverifiable answer (as before the gate)."""
    _bind(confirmation_hub, denial=GateDenial(reason, "test_client"))
    request_id = _write_request(confirmation_hub)

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "rejected"
    assert result.reason == CLIENT_ROOT_UNVERIFIABLE_REASON
    assert not mock_write_executor.execute_from_event.called


def test_unbound_hub_approves_nothing(temp_dir, mock_write_executor):
    hub = ConfirmationHub(
        db_file=temp_dir["db_file"],
        payload_dir=temp_dir["payload_dir"],
        write_executor=mock_write_executor,
    )
    request_id = _write_request(hub)

    with pytest.raises(RuntimeError, match="no capability gate bound"):
        hub.approve_request(request_id)

    assert not mock_write_executor.execute_from_event.called
    assert hub.store.get(request_id).status == "pending"


def test_approve_unknown_request_needs_no_gate(confirmation_hub):
    gate = _bind(confirmation_hub)
    result = confirmation_hub.approve_request("req_does_not_exist")
    assert result.outcome == "not_found"
    assert gate.calls == []


# ============================================================================
# terminal-on-exception + no-txn-over-I/O
#
# Scope note: DD-2's "lazy stale-approved recovery" is NOT implemented here.
# Phase B surfaced a pre-existing stable reaper
# (EC/file_service/pending_maintenance.reconcile_stale_approved, grace 300s,
# wired flag-gated single-owner into AccessService). Building a parallel M2
# recovery collided with that discipline (IST-first: code wins) and was
# deferred to Mirko's ruling. These tests cover only the mandatory
# terminal-on-exception net + the no-txn-over-I/O rule + the collapse.
# ============================================================================


def test_approve_executor_raises_lands_terminal_failed(
    confirmation_hub, temp_dir, mock_write_executor
):
    """Executor raising mid-approve => terminal 'failed', never stuck 'approved'.

    The row is already 'approved' when the executor raises. Without the
    terminal-on-exception net the exception would propagate and strand the row,
    hanging every consumer. Assert: outcome failed,
    failure_class=EXECUTOR_EXCEPTION_AFTER_APPROVAL, effect_unknown set, DB row
    terminal 'failed', payload cleaned, exception NOT propagated.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="boom.txt",
        content="Content",
        client_root_at_request=CLIENT_ROOT,
    )
    mock_write_executor.execute_from_event.side_effect = RuntimeError("executor blew up")

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.current_status == "failed"
    assert result.failure_class == EXECUTOR_EXCEPTION_AFTER_APPROVAL
    assert result.details.get("effect_unknown") is True
    assert "executor blew up" in (result.reason or "")

    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert rj["failure_class"] == EXECUTOR_EXCEPTION_AFTER_APPROVAL
    assert rj["effect_unknown"] is True

    # Payload cleaned even on the exception path.
    assert not (temp_dir["payload_dir"] / f"{request_id}.txt").exists()


def test_approve_executor_prehash_oserror_lands_terminal_failed(
    confirmation_hub, mock_write_executor
):
    """Explicit throw-path: OSError/PermissionError on the pre-hash read => failed.

    Phase A pinned the sole residual throw: OSError/PermissionError while
    reading the target pre-hash of an existing file propagates out of the
    executor (outside its P2 try). The terminal-on-exception net must catch it
    just like any other executor raise and land 'failed', not 'approved'.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_2",
        action="edit",
        path="locked.txt",
        content="new text",
        target_pre_hash="sha256:deadbeef",
        client_root_at_request=CLIENT_ROOT,
    )
    mock_write_executor.execute_from_event.side_effect = PermissionError(
        "pre-hash read denied"
    )

    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "failed"
    assert result.current_status == "failed"
    assert result.failure_class == EXECUTOR_EXCEPTION_AFTER_APPROVAL
    assert result.details.get("effect_unknown") is True

    record = confirmation_hub.store.get(request_id)
    assert record.status == "failed"


def test_approve_stranded_row_is_readable_terminal_no_hang(
    confirmation_hub, mock_write_executor
):
    """A consumer polling get_request after an executor raise sees a terminal.

    Closes the 'hangs any consumer' loop: the post-exception row is terminal
    'failed', so get_request returns an outcome (not None), so a poll loop stops.
    """
    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="hang.txt",
        content="Content",
        client_root_at_request=CLIENT_ROOT,
    )
    mock_write_executor.execute_from_event.side_effect = RuntimeError("boom")
    confirmation_hub.approve_request(request_id)

    polled = confirmation_hub.get_request(request_id)
    assert polled.outcome == "failed"
    assert polled.is_terminal() is True


def test_no_db_transaction_spans_executor_call(
    confirmation_hub, temp_dir, mock_write_executor
):
    """HARD RULE: no DB transaction is held open across the executor/file-I/O call.

    During execute_from_event, a *separate* connection must be able to acquire a
    write lock (BEGIN IMMEDIATE) immediately. If the Hub held a write txn across
    the executor call, this BEGIN IMMEDIATE would block and time out with
    'database is locked'. A short timeout makes the failure mode fast + explicit.
    """
    import sqlite3

    lock_acquired = {"ok": False}

    def probe_lock(_event):
        probe = sqlite3.connect(
            temp_dir["db_file"], timeout=0.5, isolation_level=None
        )
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.execute("COMMIT")
            lock_acquired["ok"] = True
        finally:
            probe.close()
        return {"status": "success", "bytes_written": 7}

    mock_write_executor.execute_from_event.side_effect = probe_lock

    request_id = confirmation_hub.create_request(
        client_id="external_1",
        action="write",
        path="notxn.txt",
        content="content",
        client_root_at_request=CLIENT_ROOT,
    )
    result = confirmation_hub.approve_request(request_id)

    assert result.outcome == "executed"
    assert lock_acquired["ok"] is True, "a write lock was held across the executor call"


def test_d4_concurrent_edit_vs_delete_deterministic_terminals(temp_dir):
    """Concurrent edit+delete on one target => deterministic terminals, no crash.

    Uses a REAL WriteExecutor (file_ops emulated) so the actual P0/P1/P2 path
    runs. delete commits first (target removed -> executed). The edit then hits
    a vanished target: pre_hash present + absent -> target_gone (integrity),
    BEFORE any write (guard; the former recreate-on-edit bug). Both
    requests reach a terminal outcome, neither raises/hangs.
    """
    workspace_root = temp_dir["workspace_root"]
    target = workspace_root / "shared.txt"
    target.write_text("original", encoding="utf-8")

    file_ops = Mock(spec=FileOperations)
    file_ops.write_file = Mock(return_value={"status": "success"})

    def delete_side_effect(resolved):
        abs_path = resolved.absolute
        if not abs_path.exists():
            raise FileNotFoundError(resolved.relative)
        size = abs_path.stat().st_size
        abs_path.unlink()
        return {"path": resolved.relative, "bytes_deleted": size}

    file_ops.delete_file = Mock(side_effect=delete_side_effect)
    file_ops.calculate_file_hash = Mock(return_value="sha256:whatever")

    hub = ConfirmationHub(
        db_file=temp_dir["db_file"],
        payload_dir=temp_dir["payload_dir"],
        write_executor=WriteExecutor(file_ops=file_ops),
    )

    root = str(workspace_root)
    _bind(hub, root=root)
    delete_id = hub.create_request(
        client_id="external_2", action="delete", path="shared.txt",
        content=None, client_root_at_request=root,
    )
    edit_id = hub.create_request(
        client_id="external_1", action="edit", path="shared.txt",
        content="edited text", target_pre_hash="sha256:pre",
        client_root_at_request=root,
    )

    # Delete wins the race.
    delete_result = hub.approve_request(delete_id)
    assert delete_result.outcome == "executed"
    assert not target.exists()

    # Edit hits the vanished target: pre_hash present + absent -> target_gone,
    # no recreate. No crash/hang; deterministic terminal.
    edit_result = hub.approve_request(edit_id)
    assert edit_result.outcome == "failed"
    assert edit_result.failure_class == "integrity"
    assert edit_result.reason.startswith(TARGET_GONE_REASON_PREFIX)
    assert not file_ops.write_file.called
    assert not target.exists()

    # Both rows are terminal; neither stranded at 'approved'.
    assert hub.store.get(delete_id).status == "executed"
    assert hub.store.get(edit_id).status == "failed"


# ============================================================================
# read-path stale-approved projection (no-write)
#
# get_request presents a row stranded at 'approved' past the INJECTED grace as
# terminal 'failed' WITHOUT mutating the DB (physical terminalization is the EC
# startup reaper's single-owner job). Projection is disabled when no grace was
# injected (self._stale_approved_grace_seconds is None).
# ============================================================================


def _hub_with_grace(temp_dir, grace_seconds):
    return ConfirmationHub(
        db_file=temp_dir["db_file"],
        payload_dir=temp_dir["payload_dir"],
        write_executor=Mock(spec=WriteExecutor),
        stale_approved_grace_seconds=grace_seconds,
    )


def _strand_approved(hub, request_id, *, seconds_ago):
    """Move a created request pending->approved with resolved_at in the past.

    store.approve(now_utc=past) stamps resolved_at at (now - seconds_ago)
    WITHOUT executing -- the crash-mid-execute state the projection must catch.
    """
    past = hub._now() - timedelta(seconds=seconds_ago)
    result = hub.store.approve(request_id, resolved_by="admin", now_utc=past)
    assert result is ApprovalResult.SUCCESS
    assert hub.store.get(request_id).status == "approved"


def test_get_request_projects_stale_approved_without_writing(temp_dir):
    """Stale 'approved' -> terminal 'failed' projection on get_request, no DB write."""
    hub = _hub_with_grace(temp_dir, grace_seconds=60)
    request_id = hub.create_request(
        client_id="external_1", action="write", path="stale.txt",
        content="content", client_root_at_request=CLIENT_ROOT,
    )
    _strand_approved(hub, request_id, seconds_ago=120)  # past the 60 s grace

    result = hub.get_request(request_id)

    assert result.outcome == "failed"
    assert result.current_status == "failed"
    assert result.failure_class == "domain"
    assert result.reason == STALE_APPROVED_PROJECTION_REASON
    assert result.details.get("physically_terminalized") is False
    assert result.is_terminal() is True

    # NO write happened: the DB row is still physically 'approved'.
    assert hub.store.get(request_id).status == "approved"


def test_get_request_fresh_approved_not_projected(temp_dir):
    """An 'approved' row within grace keeps outcome=None (not projected)."""
    hub = _hub_with_grace(temp_dir, grace_seconds=300)
    request_id = hub.create_request(
        client_id="external_1", action="write", path="fresh.txt",
        content="content", client_root_at_request=CLIENT_ROOT,
    )
    _strand_approved(hub, request_id, seconds_ago=10)  # within the 300 s grace

    result = hub.get_request(request_id)
    assert result.outcome is None
    assert result.current_status == "approved"


def test_get_request_projection_disabled_without_injected_grace(
    confirmation_hub, mock_write_executor
):
    """No grace injected (default fixture) => stale 'approved' is NOT projected.

    The Hub carries no stale-approved default of its own; without an injected
    grace the read path keeps its plain outcome=None behavior for 'approved'.
    """
    # confirmation_hub fixture builds without a grace value -> None.
    assert confirmation_hub._stale_approved_grace_seconds is None
    request_id = confirmation_hub.create_request(
        client_id="external_1", action="write", path="nograce.txt",
        content="content", client_root_at_request=CLIENT_ROOT,
    )
    _strand_approved(confirmation_hub, request_id, seconds_ago=100000)

    result = confirmation_hub.get_request(request_id)
    assert result.outcome is None
    assert result.current_status == "approved"
