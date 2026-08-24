# ---
# Header_Standard: "V1.4"
# Title: "S5 Approval Polling Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ApprovalPolling"
# FilePath: "Gepetto/EC/workerbee/tests/test_approval_polling.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Beta"
# Status: "Active"
# Summary: >
#   Unit tests for the approval pollers and the ApprovalDecision DTO: write-poll
#   terminal outcomes + governance-status vocabulary, read-session terminal
#   outcomes, the approved-session REISSUE decision (the poller never re-issues
#   itself), and DTO constructor/validation. Transport is injected via the
#   get_fn/sleep_fn seams -- no real network, no real sleep.
# DocID: "wb-test-approvalpolling-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ApprovalPolling"
# DependsOn:
#   - "pip:pytest"
# ---

from dataclasses import FrozenInstanceError
from unittest.mock import MagicMock

import pytest

from Gepetto.EC.workerbee.approval_polling import (
    READ_SESSION_POLL_INTERVAL,
    READ_SESSION_POLL_MAX,
    READ_SESSION_POLL_MAX_SERVER_ERRORS,
    WRITE_POLL_INTERVAL,
    WRITE_POLL_MAX,
    WRITE_POLL_MAX_SERVER_ERRORS,
    ApprovalAction,
    ApprovalDecision,
    poll_read_session,
    poll_write_approval,
)

# ---------------------------------------------------------------------------
# Transport seam fakes + poll response builders (mirrors of the worker-loop
# test helpers; duplicated here so this module needs no cross-file import).
# ---------------------------------------------------------------------------


class _FakeTransport:
    """A get_fn stand-in: returns queued responses in order (last repeats),
    raising any Exception item. .call_count matches the old mock_get.call_count."""

    def __init__(self, *responses):
        self._queue = list(responses)
        self.call_count = 0

    def __call__(self, *args, **kwargs):
        self.call_count += 1
        item = self._queue.pop(0) if len(self._queue) > 1 else self._queue[0]
        if isinstance(item, BaseException) or (
            isinstance(item, type) and issubclass(item, BaseException)
        ):
            raise item
        return item


def _no_sleep(_seconds: float = 0) -> None:
    return None


def _poll_detail_response(
    *,
    current_status: str,
    outcome: str | None = None,
    reason: str | None = None,
    failure_class: str | None = None,
    resolved_by: str | None = None,
    resolved_at: str | None = None,
    request_id: str = "req-abc123",
) -> MagicMock:
    """A 200 write-poll response mirroring ``PendingRequestDetailDTO``."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "status": "success",
        "request": {
            "request_id": request_id,
            "current_status": current_status,
            "outcome": outcome,
            "reason": reason,
            "failure_class": failure_class,
            "resolved_by": resolved_by,
            "resolved_at": resolved_at,
        },
    }
    return resp


def _poll_executed_response() -> MagicMock:
    return _poll_detail_response(
        current_status="executed", outcome="executed",
        resolved_by="operator_test", resolved_at="2026-05-24T22:00:00Z",
    )


def _poll_rejected_response(reason: str = "Not approved") -> MagicMock:
    return _poll_detail_response(
        current_status="rejected", outcome="rejected", reason=reason,
        resolved_by="operator_test", resolved_at="2026-05-24T22:00:00Z",
    )


def _poll_pending_response() -> MagicMock:
    return _poll_detail_response(current_status="pending", outcome=None)


def _poll_expired_response() -> MagicMock:
    return _poll_detail_response(current_status="expired", outcome="expired")


def _poll_404_response() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 404
    return resp


def _poll_500_response() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 500
    return resp


def _poll_status_response(status_code: int, body: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body if body is not None else {}
    return resp


def _session_poll_response(outcome: str, *, meta: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    body: dict = {"outcome": outcome}
    if meta is not None:
        body["meta"] = meta
    resp.json.return_value = body
    return resp


def _session_poll_http(status_code: int) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = {"outcome": "error"}
    return resp


# ============================================================================
# ApprovalDecision DTO
# ============================================================================


class TestApprovalDecision:
    """The decision DTO: valid constructors, unconstructible invalid combos."""

    def test_return_result_carries_the_dict(self):
        d = ApprovalDecision.return_result({"status": "success"})
        assert d.action == ApprovalAction.RETURN_RESULT
        assert d.result == {"status": "success"}

    def test_reissue_carries_no_result(self):
        d = ApprovalDecision.reissue_original_call()
        assert d.action == ApprovalAction.REISSUE_ORIGINAL_CALL
        assert d.result is None

    def test_return_result_requires_non_none(self):
        with pytest.raises(ValueError):
            ApprovalDecision(action=ApprovalAction.RETURN_RESULT, result=None)

    def test_reissue_forbids_a_result(self):
        with pytest.raises(ValueError):
            ApprovalDecision(action=ApprovalAction.REISSUE_ORIGINAL_CALL, result={"x": 1})

    def test_frozen_is_immutable(self):
        d = ApprovalDecision.reissue_original_call()
        with pytest.raises(FrozenInstanceError):
            d.result = {"status": "success"}  # type: ignore[misc]


# ============================================================================
# Write poll constants
# ============================================================================


class TestWritePollConstants:

    def test_poll_interval(self):
        assert WRITE_POLL_INTERVAL == 5

    def test_poll_max(self):
        assert WRITE_POLL_MAX == 45

    def test_max_iterations(self):
        """45s / 5s = 9 poll iterations max."""
        assert WRITE_POLL_MAX // WRITE_POLL_INTERVAL == 9


# ============================================================================
# Write approval poll — direct terminal outcomes
# ============================================================================


class TestWritePollDirect:
    """Direct poll_write_approval outcomes over the injected get_fn seam."""

    def test_write_poll_timeout_failure_class_is_approval_timeout(self):
        """A write-approval poll that never resolves yields
        failure_class=approval_timeout + terminal_scope=task (task-terminal),
        NOT the old `unknown` sentinel that mis-fired the n=1 same_failure_class
        budget as a loop abort."""
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_poll_pending_response()), sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    def test_write_poll_expired_failure_class_is_approval_timeout(self):
        """A write-poll `expired` terminal record types as approval_timeout
        (task-terminal); both pollers route expired through decode_poll_failure,
        so write and read agree on one class."""
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_poll_expired_response()), sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    def test_write_poll_executed_is_success(self):
        """outcome=executed -> success envelope."""
        fake_get = _FakeTransport(_poll_executed_response())
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "success"
        assert fake_get.call_count == 1

    def test_write_poll_rejected_is_rejected_envelope(self):
        """outcome=rejected -> rejected envelope (governance decision, not error)."""
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_poll_rejected_response("Policy violation")),
            sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "rejected"

    def test_write_poll_intermittent_500_resets_counter(self):
        """A healthy 200 between 5xx blips resets the consecutive-error counter:
        500, 500, pending repeated never reaches 3-in-a-row, so the poll runs to
        the normal timeout instead of failing fast — transient blips tolerated."""
        fake_get = _FakeTransport(*([
            _poll_500_response(), _poll_500_response(), _poll_pending_response(),
        ] * 3))  # 9 polls, never 3 consecutive 5xx
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        # Each pending-200 resets the counter → no early abort → full 9 polls.
        assert fake_get.call_count == 9


# ============================================================================
# Worker poll governance outcome vocabulary (3a)
#
# 403/409/422 are STRUCTURED TERMINALS, not server errors: they must not feed
# the consecutive-error counter / S1_UNAVAILABLE freeze. Only 5xx escalates.
# 404 is operation-dependent: access_delete -> success (goal reached), other
# write ops -> error. The transport/timeout path is unchanged.
# ============================================================================


class TestWritePollGovernanceVocabulary:
    """Governance/validation statuses at the write-approval poll."""

    def test_403_terminal_ownership_not_counted(self, caplog):
        """403 -> terminal ownership_violation, one structured line, no freeze.

        Three consecutive 403 cannot trip the S1_UNAVAILABLE freeze: a 403 is
        terminal on the FIRST poll (returns immediately, never accumulates a
        server-error count).
        """
        import logging
        fake_get = _FakeTransport(
            _poll_status_response(403),
            _poll_status_response(403),
            _poll_status_response(403),
        )
        with caplog.at_level(logging.WARNING):
            result = poll_write_approval(
                "req-1", "http://s1", "tc-1", 10000,
                get_fn=fake_get, sleep_fn=_no_sleep,
            ).result

        assert result["status"] == "error"
        assert result["failure_class"] == "ownership_violation"
        # NOT the freeze class, and returned on the first poll (uncounted).
        assert result["failure_class"] != "s1_unavailable"
        assert fake_get.call_count == 1
        # One structured governance/security line was emitted.
        assert any(
            "pre_epoptis_audit" in r.message or "ownership violation (403)" in r.message
            for r in caplog.records
        )

    def test_three_403_do_not_freeze_via_run_loop(self):
        """A 403 on every poll never yields S1_UNAVAILABLE (regression guard)."""
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_poll_status_response(403)), sleep_fn=_no_sleep,
        ).result
        assert result["failure_class"] == "ownership_violation"
        assert result["failure_class"] != "s1_unavailable"

    def test_422_terminal_invalid_tool_args(self):
        """Bare 422 -> terminal invalid_tool_args, not counted."""
        fake_get = _FakeTransport(_poll_status_response(422, {}))
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "invalid_tool_args"
        assert fake_get.call_count == 1

    def test_409_body_classed_mapping_fires(self):
        """409 WITH a typed body failure_class -> that class is honored."""
        fake_get = _FakeTransport(_poll_status_response(
            409, {"failure_class": "write_failed"},
        ))
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "write_failed"
        assert fake_get.call_count == 1

    def test_409_no_body_class_fail_closed_unknown(self):
        """409 with no typed body -> fail-closed UNKNOWN terminal, not counted."""
        fake_get = _FakeTransport(_poll_status_response(409, {}))
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "unknown"
        assert fake_get.call_count == 1

    def test_delete_404_is_success_goal_reached(self):
        """delete-404 -> success terminal (target absent = goal reached)."""
        fake_get = _FakeTransport(_poll_404_response())
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, tool_name="access_delete",
            get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "success"
        assert fake_get.call_count == 1

    def test_edit_404_is_error(self):
        """Non-delete 404 -> error terminal (existing behavior unregressed)."""
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, tool_name="access_edit",
            get_fn=_FakeTransport(_poll_404_response()), sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        # No tool_name (default None) also stays error.
        result_none = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_poll_404_response()), sleep_fn=_no_sleep,
        ).result
        assert result_none["status"] == "error"

    def test_persistent_500_still_freezes(self):
        """5xx is STILL the only status that reaches the S1_UNAVAILABLE freeze."""
        fake_get = _FakeTransport(_poll_500_response())
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert fake_get.call_count == WRITE_POLL_MAX_SERVER_ERRORS

    def test_transport_timeout_loops_does_not_escalate(self):
        """Transport (timeout) keeps looping to WRITE_APPROVAL_TIMEOUT, never
        S1_UNAVAILABLE -- the transport path is unchanged."""
        import httpx2
        fake_get = _FakeTransport(httpx2.TimeoutException("poll timed out"))
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["failure_class"] != "s1_unavailable"
        # Looped the full window rather than failing fast on a server error.
        assert fake_get.call_count == WRITE_POLL_MAX // WRITE_POLL_INTERVAL

    def test_stray_4xx_is_terminal_not_freeze(self):
        """A stray 4xx (e.g. 400) is terminal, never the freeze."""
        fake_get = _FakeTransport(_poll_status_response(400, {}))
        result = poll_write_approval(
            "req-1", "http://s1", "tc-1", 10000, get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] != "s1_unavailable"
        assert fake_get.call_count == 1


# ============================================================================
# Read-session approval poll — direct terminal outcomes + REISSUE decision
# ============================================================================


class TestReadSessionPoll:
    """poll_read_session terminal outcomes. On approved it returns a REISSUE
    decision -- it never calls the executor (no recursion); the single bounded
    re-issue is owned by execute_tool_call (tested in test_worker_loop)."""

    def test_constants(self):
        assert READ_SESSION_POLL_INTERVAL == 5
        assert READ_SESSION_POLL_MAX == 180
        assert READ_SESSION_POLL_MAX_SERVER_ERRORS == 3

    def test_approved_returns_reissue_decision(self):
        """Matrix #1: approved -> REISSUE_ORIGINAL_CALL decision (no result, no
        POST from the poller). The re-issue itself is the executor's job."""
        fake_get = _FakeTransport(_session_poll_response(
            "approved", meta={"repeat_original_call": True}))
        decision = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert decision.action == ApprovalAction.REISSUE_ORIGINAL_CALL
        assert decision.result is None
        assert fake_get.call_count == 1  # approved on the first poll

    def test_session_required_until_window_is_approval_timeout(self):
        """Matrix #2: poll stays session_required past READ_SESSION_POLL_MAX ->
        approval_timeout (task), NOT unknown, NOT operator_rejected."""
        fake_get = _FakeTransport(_session_poll_response("session_required"))
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"
        assert fake_get.call_count == 36  # 180s / 5s

    def test_denied_is_operator_rejected(self):
        """Matrix #3a: denied -> task-terminal operator_rejected."""
        fake_get = _FakeTransport(_session_poll_response("denied"))
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "rejected"
        assert result["failure_class"] == "operator_rejected"
        assert result["terminal_scope"] == "task"
        assert fake_get.call_count == 1

    def test_rejected_is_operator_rejected(self):
        """Matrix #3a: rejected -> task-terminal operator_rejected."""
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_session_poll_response("rejected")), sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "rejected"
        assert result["failure_class"] == "operator_rejected"

    def test_expired_is_approval_timeout(self):
        """Matrix #3b: expired -> approval_timeout (error, task-terminal)."""
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=_FakeTransport(_session_poll_response("expired")), sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    def test_persistent_5xx_fails_fast_as_s1_unavailable(self):
        """Matrix #9: consecutive poll 5xx -> fail fast as s1_unavailable
        (transient) after READ_SESSION_POLL_MAX_SERVER_ERRORS, not a 180s
        timeout."""
        fake_get = _FakeTransport(_session_poll_http(503))
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert fake_get.call_count == READ_SESSION_POLL_MAX_SERVER_ERRORS

    def test_intermittent_5xx_resets_counter_then_reissues(self):
        """A healthy 200 between 5xx blips resets the consecutive-error counter,
        so transient blips never reach the fail-fast threshold; the approved poll
        then yields a REISSUE decision."""
        fake_get = _FakeTransport(
            _session_poll_http(503),
            _session_poll_http(503),
            _session_poll_response("session_required"),  # resets the counter
            _session_poll_http(503),
            _session_poll_response("approved"),
        )
        decision = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert decision.action == ApprovalAction.REISSUE_ORIGINAL_CALL
        assert fake_get.call_count == 5

    def test_403_ownership_is_terminal(self):
        """403 ownership_violation on a self-poll (must not happen for a
        server-derived anchor) -> terminal, not retried."""
        fake_get = _FakeTransport(_session_poll_http(403))
        result = poll_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
            get_fn=fake_get, sleep_fn=_no_sleep,
        ).result
        assert result["status"] == "error"
        assert result["failure_class"] == "ownership_violation"
        assert fake_get.call_count == 1
