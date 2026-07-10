# ---
# Header_Standard: "V1.4"
# Title: "S5 Worker Loop Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.WorkerLoop"
# FilePath: "Gepetto/EC/workerbee/tests/test_worker_loop.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for the worker loop: termination conditions, abort rules,
#   think block extraction, context estimation, tool execution with mocked
#   LLM and S1 services. Tests run offline (no real network calls).
# DocID: "wb-test-workerloop-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for Worker Loop

Coverage:
  - Safety abort → final_answer=null
  - All termination conditions, think block extraction, context estimation,
    tool execution, stagnation integration, preflight integration
"""

import json
from unittest.mock import MagicMock, patch

from Gepetto.EC.workerbee.execution_profiles import ExecutionProfile
from Gepetto.EC.workerbee.preflight import PreflightCheck, PreflightResult
from Gepetto.EC.workerbee.result_envelope import (
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    WorkerTaskRequest,
)
from Gepetto.EC.workerbee.worker_loop import (
    estimate_tokens,
    extract_think_block,
    run_worker_task,
)


# ============================================================================
# Helpers
# ============================================================================

_EXEC_PROFILE = ExecutionProfile(
    model_id="nvidia/Qwen3-8B-FP4",
    parser="hermes",
    fc_capability="native",
    vllm_flags=["--max-model-len 32768"],
)


def _bundle(max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_tree"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle(max_turns),
        correlation_id="corr-test",
    )


def _preflight_pass() -> PreflightResult:
    return PreflightResult(
        passed=True,
        checks=[PreflightCheck("s1_health", True, "ok")],
        execution_profile=_EXEC_PROFILE,
    )


def _preflight_fail(detail: str = "vLLM down") -> PreflightResult:
    return PreflightResult(
        passed=False,
        checks=[PreflightCheck("vllm_health", False, detail)],
    )


def _llm_tool_call_response(tool_name: str, args: dict, tc_id: str = "tc_1") -> dict:
    return {
        "choices": [{
            "message": {
                "content": "",
                "tool_calls": [{
                    "id": tc_id,
                    "function": {
                        "name": tool_name,
                        "arguments": json.dumps(args),
                    },
                }],
            },
            "finish_reason": "tool_calls",
        }],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        "_wall_clock_ms": 500,
    }


def _llm_stop_response(content: str) -> dict:
    """Simulate a vLLM response with finish_reason=stop."""
    return {
        "choices": [{
            "message": {"content": content, "tool_calls": []},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 200, "completion_tokens": 50},
        "_wall_clock_ms": 800,
    }


def _llm_length_response() -> dict:
    """Simulate finish_reason=length."""
    return {
        "choices": [{
            "message": {"content": "partial...", "tool_calls": []},
            "finish_reason": "length",
        }],
        "usage": {},
        "_wall_clock_ms": 300,
    }


def _llm_error_response() -> dict:
    return {"error": True, "message": "HTTP 503", "wall_clock_ms": 100}


def _s1_success_response() -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.text = json.dumps({"status": "success", "data": "file listing..."})
    return resp


# ---------------------------------------------------------------------------
# Transport seam fakes. Instead of monkey-patching worker_loop.httpx.* /
# time.sleep module globals, tests pass these as the post_fn/get_fn/sleep_fn
# arguments the production functions now accept. A function move can no longer
# silently unbind a patch target, and no unit test can hit a real socket or
# really sleep. Full-loop tests (which call run_worker_task, no seam params)
# fake the execute_tool_call collaborator instead.
# ---------------------------------------------------------------------------


class _FakeTransport:
    """A post_fn / get_fn stand-in. Returns queued responses in order; the last
    repeats (mirrors mock.return_value for one item, mock.side_effect=[...] for
    many). An Exception item (instance or class) is raised, mirroring an httpx
    transport fault. ``.call_count`` matches what the old mock_get.call_count /
    mock_post.call_count assertions read."""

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
    """A sleep_fn that never blocks -- the unit suite must not really sleep."""
    return None


def _exec_success(data: str = "file listing...") -> dict:
    """The result dict execute_tool_call returns on a 200 success -- used by
    full-loop tests that fake the collaborator instead of the transport."""
    return {
        "status": "success", "data": data, "trace_ref": "tc-x",
        "processing_stage": None, "original_chars": len(data),
        "delivered_chars": len(data),
    }


def _exec_error(
    message: str = "tool failed",
    *,
    error_type: str = "tool_http_error",
    failure_class: str = "unknown",
    terminal_scope: str = "call",
) -> dict:
    """A result dict for an execute_tool_call error outcome."""
    return {
        "status": "error", "trace_ref": "tc-x", "error_type": error_type,
        "message": message, "failure_class": failure_class,
        "terminal_scope": terminal_scope,
    }


def _exec_rejected(
    message: str = "Write rejected: policy",
    *,
    failure_class: str = "operator_rejected",
) -> dict:
    """A result dict for an execute_tool_call rejected (governance) outcome."""
    return {
        "status": "rejected", "trace_ref": "tc-x", "message": message,
        "failure_class": failure_class, "terminal_scope": "task",
    }


# ============================================================================
# Think Block Extraction
# ============================================================================


class TestThinkBlockExtraction:

    def test_no_think_block(self):
        think, remaining = extract_think_block("Hello world")
        assert think is None
        assert remaining == "Hello world"

    def test_with_think_block(self):
        content = "<think>reasoning here</think>The answer is 42."
        think, remaining = extract_think_block(content)
        assert think == "reasoning here"
        assert remaining == "The answer is 42."

    def test_empty_content(self):
        think, remaining = extract_think_block("")
        assert think is None

    def test_none_content(self):
        think, remaining = extract_think_block(None)
        assert think is None

    def test_only_think_block(self):
        think, remaining = extract_think_block("<think>just thinking</think>")
        assert think == "just thinking"
        assert remaining is None


# ============================================================================
# Context Estimation
# ============================================================================


class TestContextEstimation:

    def test_empty_messages(self):
        assert estimate_tokens([]) == 0

    def test_basic_estimate(self):
        msgs = [{"role": "user", "content": "x" * 400}]
        tokens = estimate_tokens(msgs)
        assert 80 < tokens < 150  # rough range


# ============================================================================
# Termination: Final Answer (stop)
# ============================================================================


class TestFinalAnswer:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_immediate_stop(self, mock_llm, mock_preflight):
        """LLM responds with stop on first turn → final_answer."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_stop_response("The M2 architecture is modular.")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "The M2 architecture is modular."
        assert result.total_turns == 1
        assert result.total_tool_calls == 0
        assert result.error is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_tool_then_stop(self, mock_exec, mock_llm, mock_preflight):
        """LLM calls tool, then stops → final_answer with tool_call_log."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("M2 has policy, flow, identity."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "M2 has policy, flow, identity."
        assert result.total_turns == 2
        assert result.total_tool_calls == 1
        assert len(result.tool_call_log) == 1
        assert result.tool_call_log[0]["tool_name"] == "access_list"


# ============================================================================
# Termination: Preflight Failed
# ============================================================================


class TestPreflightFailed:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_preflight_fails(self, mock_preflight):
        mock_preflight.return_value = _preflight_fail("vLLM not reachable")

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "preflight_failed"
        assert result.final_answer is None
        assert result.total_turns == 0
        assert "vLLM not reachable" in result.error

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_context_budget_mismatch(self, mock_preflight):
        mock_preflight.return_value = PreflightResult(
            passed=False,
            checks=[PreflightCheck(
                "context_budget", False,
                "context_budget_mismatch: governance=32768 > runtime=16384"
            )],
        )

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "context_budget_mismatch"
        assert result.final_answer is None


# ============================================================================
# Termination: Max Turns
# ============================================================================


class TestMaxTurns:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_max_turns_exhausted(self, mock_exec, mock_llm, mock_preflight):
        """Loop runs max_turns times without stop → max_turns."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "."})
        mock_exec.return_value = _exec_success()

        # Use max_turns=2 to keep test fast
        result = run_worker_task(_request(max_turns=2), "http://s1", "http://vllm")

        assert result.termination == "max_turns"
        assert result.final_answer is None
        assert result.total_turns == 2
        assert "2/2 turns exhausted" in result.error


# ============================================================================
# Termination: LLM Error
# ============================================================================


class TestLLMError:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_llm_error_after_retry(self, mock_llm, mock_preflight):
        """LLM fails twice (1 retry) → llm_error."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_error_response()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "llm_error"
        assert result.final_answer is None
        assert "503" in result.error


# ============================================================================
# Termination: finish_reason=length
# ============================================================================


class TestFinishLength:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_length_abort(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_length_response()

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "finish_length"
        assert result.final_answer is None


# ============================================================================
# Termination: Stagnation
# ============================================================================


class TestStagnation:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_identical_calls_stagnation(self, mock_exec, mock_llm, mock_preflight):
        """3x identical tool call → stagnation abort."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "M2/"})
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request(max_turns=10), "http://s1", "http://vllm")

        assert result.termination == "stagnation"
        assert result.final_answer is None
        assert "identical" in result.error


# ============================================================================
# Think Blocks in Result
# ============================================================================


class TestThinkBlocksInResult:

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_think_block_metadata(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = {
            "choices": [{
                "message": {
                    "content": "<think>deep thoughts</think>The answer.",
                    "tool_calls": [],
                },
                "finish_reason": "stop",
            }],
            "usage": {},
            "_wall_clock_ms": 500,
        }

        result = run_worker_task(_request(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.final_answer == "The answer."
        assert result.think_block_count == 1
        assert result.think_block_chars_total == len("deep thoughts")
        assert result.think_blocks is None  # debug_think_blocks=False

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_think_blocks_debug_mode(self, mock_llm, mock_preflight):
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = {
            "choices": [{
                "message": {
                    "content": "<think>debug content</think>Answer.",
                    "tool_calls": [],
                },
                "finish_reason": "stop",
            }],
            "usage": {},
            "_wall_clock_ms": 500,
        }

        result = run_worker_task(
            _request(), "http://s1", "http://vllm", debug_think_blocks=True
        )

        assert result.think_blocks is not None
        assert "debug content" in result.think_blocks[0]


# ============================================================================
# #15 Safety abort → final_answer=null
# ============================================================================


class TestSafetyAbortContract:
    """All non-normal terminations have final_answer=None."""

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_preflight_null_answer(self, mock_pf):
        mock_pf.return_value = _preflight_fail()
        r = run_worker_task(_request(), "http://s1", "http://vllm")
        assert r.final_answer is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_llm_error_null_answer(self, mock_llm, mock_pf):
        mock_pf.return_value = _preflight_pass()
        mock_llm.return_value = _llm_error_response()
        r = run_worker_task(_request(), "http://s1", "http://vllm")
        assert r.final_answer is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_length_null_answer(self, mock_llm, mock_pf):
        mock_pf.return_value = _preflight_pass()
        mock_llm.return_value = _llm_length_response()
        r = run_worker_task(_request(), "http://s1", "http://vllm")
        assert r.final_answer is None


# ============================================================================
# Blocking Poll for Write Approval (HTTP 202)
# ============================================================================


def _bundle_with_writes(max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_edit", "access_delete"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request_with_writes(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Write a test file",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_with_writes(max_turns),
        correlation_id="corr-test-write",
    )


def _s1_202_response(request_id: str = "req-abc123") -> MagicMock:
    """Simulate S1 returning 202 for a pending write."""
    resp = MagicMock()
    resp.status_code = 202
    resp.json.return_value = {
        "status": "pending_confirmation",
        "request_id": request_id,
        "message": "Write requires confirmation."
    }
    return resp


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
    """Build a 200 poll response mirroring ``PendingRequestDetailDTO``
    (wire shape: current_status always populated,
    outcome terminal-only, failure_class/reason/resolved_by/resolved_at
    populated for terminal records). Optional fields default to None so
    the Hub-side ``response_model_exclude_none=False`` discipline is
    preserved in the mock.
    """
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
    """Simulate poll endpoint returning executed terminal record."""
    return _poll_detail_response(
        current_status="executed",
        outcome="executed",
        resolved_by="operator_test",
        resolved_at="2026-05-24T22:00:00Z",
    )


def _poll_rejected_response(reason: str = "Not approved") -> MagicMock:
    """Simulate poll endpoint returning rejected terminal record."""
    return _poll_detail_response(
        current_status="rejected",
        outcome="rejected",
        reason=reason,
        resolved_by="operator_test",
        resolved_at="2026-05-24T22:00:00Z",
    )


def _poll_pending_response() -> MagicMock:
    """Simulate poll endpoint returning still-pending record."""
    return _poll_detail_response(
        current_status="pending",
        outcome=None,
    )


def _poll_failed_response(
    reason: str = "hash mismatch",
    failure_class: str = "integrity",
) -> MagicMock:
    """Simulate poll endpoint returning failed terminal record."""
    return _poll_detail_response(
        current_status="failed",
        outcome="failed",
        reason=reason,
        failure_class=failure_class,
        resolved_by="operator_test",
        resolved_at="2026-05-24T22:00:00Z",
    )


def _poll_expired_response() -> MagicMock:
    """Simulate poll endpoint returning expired terminal record."""
    return _poll_detail_response(
        current_status="expired",
        outcome="expired",
    )


def _poll_404_response() -> MagicMock:
    """Simulate poll returning 404 (request truly not found; the
    pre-BL-05Y inference "404 = executed" is removed by AP-6)."""
    resp = MagicMock()
    resp.status_code = 404
    return resp


def _poll_500_response() -> MagicMock:
    """Simulate poll endpoint returning a server error (5xx), used to verify
    consecutive-error fail-fast vs. masking a persistent 500 as a timeout."""
    resp = MagicMock()
    resp.status_code = 500
    return resp


def _poll_status_response(status_code: int, body: dict | None = None) -> MagicMock:
    """Simulate a poll GET returning an arbitrary HTTP status + JSON body.

    Used by governance-status tests (403/409/422 and stray codes).
    """
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = body if body is not None else {}
    return resp


class TestExecuteToolCallWritePoll:
    """execute_tool_call handling of an HTTP 202 pending write (full-loop via the
    faked execute_tool_call collaborator, plus the 202-without-request_id
    dispatch). The poller itself is covered in test_approval_polling."""

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_executed(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → executed → success envelope, LLM continues. The
        poll cadence is pinned by the direct poll tests in test_approval_polling; here
        the collaborator returns the executed=success outcome."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("File written successfully."),
        ]
        mock_exec.return_value = _exec_success("Write operation approved and executed.")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 1
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_404_returns_not_found_error(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → 404 → error envelope (BL-05Y AP-6: the
        pre-BL-05Y inference "404 = executed" is removed; after AP-4b,
        terminal records persist with structured outcome via the 200-path,
        so 404 means truly absent)."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Not found."),
        ]
        mock_exec.return_value = _exec_error("Write request not found during poll")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_rejected(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → rejected → rejected envelope (governance decision,
        not a tool error); LLM sees the rejection and stops."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Write was rejected."),
        ]
        mock_exec.return_value = _exec_rejected("Write rejected: Policy violation")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "rejected"
        assert result.tool_call_log[0]["was_error"] is False

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_three_rejects_varied_paths_no_stagnation(self, mock_exec, mock_pf, mock_llm):
        """Three consecutive rejected writes with varied paths are governance
        decisions, not tool errors — they must not trip consecutive-errors
        stagnation. Mirrors the live incident where a worker varied the path
        after each reject and aborted on the third."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "x"}),
            _llm_tool_call_response("access_write", {"path": "b.txt", "content": "x"}),
            _llm_tool_call_response("access_write", {"path": "c.txt", "content": "x"}),
            _llm_stop_response("All three writes were rejected; stopping."),
        ]
        mock_exec.return_value = _exec_rejected("Write rejected: Policy violation")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3
        assert all(e["status"] == "rejected" for e in result.tool_call_log)
        assert all(e["was_error"] is False for e in result.tool_call_log)

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_timeout(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → always pending → WRITE_APPROVAL_TIMEOUT. The 9-poll
        cadence is pinned directly by test_transport_timeout_loops_does_not_escalate;
        here the collaborator returns the timeout error outcome."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Timed out."),
        ]
        mock_exec.return_value = _exec_error(
            "Write approval timed out after 45s",
            error_type="write_approval_timeout",
            failure_class="approval_timeout", terminal_scope="task",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_persistent_500_fails_fast(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → every tick 500 → fail fast as s1_unavailable. The
        consecutive-error fail-fast cadence is pinned directly by
        test_persistent_500_still_freezes; here the collaborator returns the
        s1_unavailable outcome it produces."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Server error."),
        ]
        mock_exec.return_value = _exec_error(
            "Poll endpoint returned HTTP 500 repeatedly",
            failure_class="s1_unavailable", terminal_scope="none",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    def test_202_no_request_id(self):
        """HTTP 202 without request_id → immediate error, no poll. Direct
        execute_tool_call test: the get_fn seam proves the poll was never
        entered (call_count 0), exactly as the old mock_get.assert_not_called."""
        from Gepetto.EC.workerbee.worker_loop import execute_tool_call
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

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_failed_integrity(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → outcome=failed + failure_class=integrity →
        error envelope carries the failure class + reason."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Hash mismatch reported."),
        ]
        mock_exec.return_value = _exec_error(
            "Write failed (integrity): payload hash mismatch",
            failure_class="write_integrity_error",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_failed_domain(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → outcome=failed + failure_class=domain →
        error envelope distinguishable from integrity failure."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Domain failure reported."),
        ]
        mock_exec.return_value = _exec_error(
            "Write failed (domain): target pre-hash mismatch",
            failure_class="write_failed",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_202_poll_expired(self, mock_exec, mock_pf, mock_llm):
        """HTTP 202 → poll → outcome=expired → dedicated error envelope."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Expired."),
        ]
        mock_exec.return_value = _exec_error(
            "Write request expired before approval",
            failure_class="approval_timeout", terminal_scope="task",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True


# ============================================================================
# Write-Ops Counter (INV-2)
# ============================================================================


def _bundle_write_limit(max_write_ops: int = 3, max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_append",
                           "access_edit", "access_delete"],
        ),
        limits=Limits(
            max_turns=max_turns,
            max_single_tool_result_chars=12000,
            max_write_ops_per_task=max_write_ops,
        ),
    )


def _request_write_limit(max_write_ops: int = 3, max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Write multiple files",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_write_limit(max_write_ops, max_turns),
        correlation_id="corr-test-limit",
    )


# ============================================================================
# Read-Session Approval Poll
# ============================================================================


def _bundle_with_reads(max_turns: int = 15) -> GovernanceBundle:
    """Bundle with read tools allowed (read-session approval path)."""
    return GovernanceBundle(
        profile=ProfileInfo(
            model_display_name="Qwen3-8B-FP4",
            runtime="vllm",
            model_id="nvidia/Qwen3-8B-FP4",
            capabilities=["chat", "worker"],
            context_limit=32768,
            max_tokens=2048,
            temperature=0,
        ),
        permissions=Permissions(
            allowed_tools=["access_read_preview", "access_list", "access_search_content"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request_with_reads(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read a file",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_with_reads(max_turns),
        correlation_id="corr-test-read",
    )


def _s1_202_session_required() -> MagicMock:
    """S1 returns 202 session_required (read approval); NO top-level
    request_id -- the asymmetry that the original bug mis-handled."""
    resp = MagicMock()
    resp.status_code = 202
    resp.json.return_value = {
        "status": "session_required",
        "meta": {"reason": "read approval required"},
    }
    return resp


def _session_poll_response(outcome: str, *, meta: dict | None = None) -> MagicMock:
    """A 200 read-session poll response (routed_poll_to_http shape: the
    governance state lives in `outcome`)."""
    resp = MagicMock()
    resp.status_code = 200
    body: dict = {"outcome": outcome}
    if meta is not None:
        body["meta"] = meta
    resp.json.return_value = body
    return resp


def _session_poll_http(status_code: int) -> MagicMock:
    """A non-200 read-session poll response (403 ownership / 5xx transient)."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = {"outcome": "error"}
    return resp


class TestExecuteToolCallReadSession:
    """execute_tool_call's read-session handling: it owns the single bounded
    re-issue after an approved session (the poller only returns a REISSUE
    decision, never POSTs). Plus the two full-loop regressions. Poller-internal
    terminal outcomes are covered in test_approval_polling."""

    def test_approved_session_reissues_once_to_success(self):
        """Approved session -> execute_tool_call re-issues the original call
        exactly once (2 POSTs: initial 202 + the re-issue) and returns its
        success. The poller never POSTs; the executor owns the re-issue."""
        from Gepetto.EC.workerbee.worker_loop import execute_tool_call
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
        from Gepetto.EC.workerbee.worker_loop import execute_tool_call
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
        from Gepetto.EC.workerbee.worker_loop import execute_tool_call
        fake_post = _FakeTransport(_s1_202_session_required(), RuntimeError("connection refused"))
        fake_get = _FakeTransport(_session_poll_response("approved"))
        result = execute_tool_call(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 12000,
            post_fn=fake_post, get_fn=fake_get, sleep_fn=_no_sleep,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert fake_post.call_count == 2

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_full_loop_approved_then_success(self, mock_exec, mock_pf, mock_llm):
        """End-to-end: read -> 202 session_required -> poll approved -> original
        read re-issued -> 200 success -> LLM continues to a final answer. The
        re-issue cadence is pinned by test_approved_reissues_original_call_once;
        here the collaborator returns the re-issued success outcome."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_read_preview", {"path": "a.txt"}),
            _llm_stop_response("Read complete."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(_request_with_reads(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_full_loop_write_202_unaffected(self, mock_exec, mock_pf, mock_llm):
        """Matrix #4 regression: a pending_confirmation (write) 202 still takes
        the unchanged write-poll path -- status-discrimination must not divert
        it into the read-session branch (covered directly by the write-poll
        tests). Here the collaborator returns the executed=success outcome."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("File written."),
        ]
        mock_exec.return_value = _exec_success("Write operation approved and executed.")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "success"


class TestWriteOpsCounter:
    """Write-ops counter with WRITE_LIMIT_EXCEEDED."""

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_write_limit_triggers(self, mock_exec, mock_llm, mock_pf):
        """3 successful writes with max_write_ops=3 → WRITE_LIMIT_EXCEEDED."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_write", {"path": "b.txt", "content": "b"}),
            _llm_tool_call_response("access_write", {"path": "c.txt", "content": "c"}),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.final_answer is None
        assert result.total_tool_calls == 3
        assert "3/3" in result.error
        assert "access_write" in result.error

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_read_tools_dont_count(self, mock_exec, mock_llm, mock_pf):
        """Read tools (access_list) don't increment write counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "."}),
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_tool_call_response("access_list", {"path": "EC/"}),
            _llm_stop_response("Done reading."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_failed_writes_dont_count(self, mock_exec, mock_llm, mock_pf):
        """Failed write tools (HTTP 403) don't increment counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_stop_response("Write denied."),
        ]
        mock_exec.return_value = _exec_error(
            "Write denied", failure_class="workspace_boundary_violation",
        )

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_under_limit_completes_normally(self, mock_exec, mock_llm, mock_pf):
        """2 writes with max=3 → no limit, final_answer."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_stop_response("Both files written."),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 2

    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_polled_success_counts(self, mock_exec, mock_pf, mock_llm):
        """Polled 202→executed counts as a successful write (INV-2). The poll
        path itself is covered by the direct poll tests in test_approval_polling; here
        the collaborator returns the executed=success outcome it produces."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
        ]
        mock_exec.return_value = _exec_success("Write operation approved and executed.")

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 1
        assert "1/1" in result.error

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_mixed_write_tools_all_count(self, mock_exec, mock_llm, mock_pf):
        """Different write tools (write, append, edit, delete) all count."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_tool_call_response("access_delete", {"path": "old.txt"}),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 3
        assert "access_delete" in result.error  # last tool

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.execute_tool_call")
    def test_write_limit_null_answer(self, mock_exec, mock_llm, mock_pf):
        """WRITE_LIMIT_EXCEEDED → final_answer is None (#15 contract)."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
        ]
        mock_exec.return_value = _exec_success()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.final_answer is None
