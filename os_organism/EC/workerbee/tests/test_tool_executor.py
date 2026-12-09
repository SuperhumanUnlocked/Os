import json
from unittest.mock import MagicMock

import pytest

from os_organism.EC.workerbee.tool_executor import execute_tool_call
from os_organism.EC.workerbee.tool_result_projection import llm_tool_content

# ---------------------------------------------------------------------------
# Transport seam fakes + response builders (mirrors of the worker-loop test
# helpers; duplicated here so this module needs no cross-file import).
# ---------------------------------------------------------------------------


class _FakeTransport:
    """A post_fn / get_fn stand-in: returns queued responses in order (last
    repeats), raising any Exception item. .call_count matches the old
    mock_post/mock_get.call_count."""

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


def _s1_success_response() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.text = json.dumps({"status": "success", "data": "file listing..."})
    return resp


def _s1_202_session_required() -> MagicMock:
    """S1 returns 202 session_required (read approval); NO top-level request_id."""
    resp = MagicMock()
    resp.status_code = 202
    resp.json.return_value = {
        "status": "session_required",
        "meta": {"reason": "read approval required"},
    }
    return resp


def _session_poll_response(outcome: str, *, meta: dict | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    body: dict = {"outcome": outcome}
    if meta is not None:
        body["meta"] = meta
    resp.json.return_value = body
    return resp


def _poll_pending_response() -> MagicMock:
    """A still-pending write-poll response: a poll that must keep polling, or a
    get that must never fire."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "status": "success",
        "request": {"request_id": "req-abc123", "current_status": "pending",
                    "outcome": None, "reason": None, "failure_class": None},
    }
    return resp


# ============================================================================
# Endpoint dispatch
# ============================================================================


class TestExecuteToolCallDispatch:
    """execute_tool_call resolves the endpoint from the catalog and projects the
    S1 response; no HTTP happens for an unknown tool."""

    def test_unknown_tool_is_unknown_tool_error(self):
        """No endpoint for the tool -> unknown_tool error, short-circuit BEFORE
        any POST (the post_fn would raise if called)."""
        fake_post = _FakeTransport(RuntimeError("POST must not be reached"))
        result = execute_tool_call(
            "no_such_tool", {}, "http://s1", "tc-1", 12000,
            post_fn=fake_post, get_fn=_FakeTransport(_poll_pending_response()),
            sleep_fn=_no_sleep,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "unknown_tool"
        assert fake_post.call_count == 0

    def test_success_dispatch_projects_result(self):
        """A known tool with a 200 body -> success result dict."""
        result = execute_tool_call(
            "access_list", {"path": "."}, "http://s1", "tc-1", 12000,
            post_fn=_FakeTransport(_s1_success_response()),
            get_fn=_FakeTransport(_poll_pending_response()), sleep_fn=_no_sleep,
        )
        assert result["status"] == "success"


# ============================================================================
# HTTP 202 write path — no request_id
# ============================================================================


class TestExecuteToolCallWrite202:

    def test_202_no_request_id(self):
        """HTTP 202 without request_id → immediate error, no poll. The get_fn
        seam proves the poll was never entered (call_count 0)."""
        resp_202_no_id = MagicMock()
        resp_202_no_id.status_code = 202
        resp_202_no_id.json.return_value = {"status": "pending_confirmation"}
        fake_get = _FakeTransport(_poll_pending_response())  # must never be called

        result = execute_tool_call(
            "access_write", {"path": "test.txt", "content": "hello"},
            "http://s1", "tc-1", 12000,
            post_fn=_FakeTransport(resp_202_no_id), get_fn=fake_get, sleep_fn=_no_sleep,
        )

        assert result["status"] == "error"
        assert fake_get.call_count == 0  # no poll without request_id

    @pytest.mark.parametrize(
        "outcome, failure_class, reason, status, model_failure_class",
        [
            ("executed", None, None, "success", None),
            ("rejected", None, "operator declined", "rejected", "operator_rejected"),
            ("expired", None, None, "error", "approval_timeout"),
            ("failed", "integrity", "payload hash mismatch", "error", "write_integrity_error"),
        ],
        ids=["executed", "rejected", "expired", "failed_integrity"],
    )
    def test_terminal_write_poll_reaches_the_model_as_decided(
        self, outcome, failure_class, reason, status, model_failure_class,
    ):
        """A write that was not executed must never read as executed to the
        model: the real poller decodes the real S1 detail wire, and only what
        llm_tool_content projects is asserted."""
        accepted = MagicMock()
        accepted.status_code = 202
        accepted.json.return_value = {"status": "pending_confirmation", "request_id": "req-abc123"}
        terminal = MagicMock()
        terminal.status_code = 200
        # Field names are S1's PendingDetailResponse.request, not the poller's guesses.
        terminal.json.return_value = {
            "status": "success",
            "request": {"request_id": "req-abc123", "current_status": outcome,
                        "outcome": outcome, "failure_class": failure_class,
                        "reason": reason, "resolved_by": "internal_0",
                        "resolved_at": "2026-10-29T12:00:00+00:00"},
        }
        polls = _FakeTransport(_poll_pending_response(), terminal)
        polled_urls = []

        def get_fn(url, **kwargs):
            polled_urls.append(url)
            return polls(url, **kwargs)

        result = execute_tool_call(
            "access_write", {"path": "test.txt", "content": "hello"},
            "http://s1", "tc-1", 12000,
            post_fn=_FakeTransport(accepted), get_fn=get_fn, sleep_fn=_no_sleep,
        )
        seen = llm_tool_content(result)

        assert polled_urls == ["http://s1/ops/pending/req-abc123"] * 2
        assert seen["status"] == status
        assert seen.get("failure_class") == model_failure_class
        if outcome == "executed":
            assert seen["data"] == "Write operation approved and executed."
        else:
            assert seen["retryable"] is False
            assert "executed" not in json.dumps(seen).lower()


# ============================================================================
# HTTP 202 read-session path — the executor-owned bounded re-issue
# ============================================================================


class TestExecuteToolCallReadSessionReissue:
    """execute_tool_call owns the single bounded re-issue after an approved read
    session (the poller only returns a REISSUE decision, never POSTs)."""

    def test_approved_session_reissues_once_to_success(self):
        """Approved session -> execute_tool_call re-issues the original call
        exactly once (2 POSTs: initial 202 + the re-issue) and returns its
        success. The poller never POSTs; the executor owns the re-issue."""
        fake_post = _FakeTransport(_s1_202_session_required(), _s1_success_response())
        fake_get = _FakeTransport(_session_poll_response("approved"))
        result = execute_tool_call(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 12000,
            post_fn=fake_post, get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert result["status"] == "success"
        assert fake_post.call_count == 2   # original + single re-issue
        assert fake_get.call_count == 1     # one approved poll

    def test_reissue_second_session_required_fails_closed(self):
        """The re-issued read hits session_required again -> fail closed to
        approval_timeout, NOT a second poll window (single-shot bound)."""
        fake_post = _FakeTransport(_s1_202_session_required(), _s1_202_session_required())
        fake_get = _FakeTransport(_session_poll_response("approved"))
        result = execute_tool_call(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 12000,
            post_fn=fake_post, get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert fake_post.call_count == 2   # re-issued exactly once
        assert fake_get.call_count == 1     # the 2nd session_required did NOT re-poll

    def test_reissue_transient_flows_through(self):
        """The re-issue hits a transient (S1 down) -> a normal transient result
        flows back (s1_unavailable), not swallowed, not crashed."""
        fake_post = _FakeTransport(_s1_202_session_required(), RuntimeError("connection refused"))
        fake_get = _FakeTransport(_session_poll_response("approved"))
        result = execute_tool_call(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 12000,
            post_fn=fake_post, get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert fake_post.call_count == 2
