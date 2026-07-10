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
from Gepetto.EC.contracts.governance_diagnostics import GovernanceWrapper
from Gepetto.EC.workerbee.result_envelope import (
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    WorkerTaskRequest,
)
from Gepetto.EC.workerbee.worker_loop import (
    READ_SESSION_POLL_INTERVAL,
    READ_SESSION_POLL_MAX,
    READ_SESSION_POLL_MAX_SERVER_ERRORS,
    WRITE_POLL_INTERVAL,
    WRITE_POLL_MAX,
    _GOVERNANCE_DIAGNOSTIC_FIELDS,
    _envelope_to_result,
    _is_single_read_result,
    _lean_error_message,
    _llm_tool_content,
    _poll_for_read_session,
    _success_envelope_from_200,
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
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_tool_then_stop(self, mock_httpx, mock_llm, mock_preflight):
        """LLM calls tool, then stops → final_answer with tool_call_log."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_stop_response("M2 has policy, flow, identity."),
        ]
        mock_httpx.return_value = _s1_success_response()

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
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_max_turns_exhausted(self, mock_httpx, mock_llm, mock_preflight):
        """Loop runs max_turns times without stop → max_turns."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "."})
        mock_httpx.return_value = _s1_success_response()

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
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_identical_calls_stagnation(self, mock_httpx, mock_llm, mock_preflight):
        """3x identical tool call → stagnation abort."""
        mock_preflight.return_value = _preflight_pass()
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "M2/"})
        mock_httpx.return_value = _s1_success_response()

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


class TestWritePollConstants:

    def test_poll_interval(self):
        assert WRITE_POLL_INTERVAL == 5

    def test_poll_max(self):
        assert WRITE_POLL_MAX == 45

    def test_max_iterations(self):
        """45s / 5s = 9 poll iterations max."""
        assert WRITE_POLL_MAX // WRITE_POLL_INTERVAL == 9


class TestBlockingPollForWrite:
    """S5 blocking poll for HTTP 202 pending writes."""

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_executed(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → executed → success envelope, LLM continues."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("File written successfully."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_executed_response()

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 1
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False
        mock_get.assert_called()

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_404_returns_not_found_error(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → 404 → error envelope (BL-05Y AP-6: the
        pre-BL-05Y inference "404 = executed" is removed; after AP-4b,
        terminal records persist with structured outcome via the 200-path,
        so 404 means truly absent)."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Not found."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_404_response()

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_rejected(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → rejected → rejected envelope (governance decision,
        not a tool error); LLM sees the rejection and stops."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Write was rejected."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_rejected_response("Policy violation")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "rejected"
        assert result.tool_call_log[0]["was_error"] is False

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_three_rejects_varied_paths_no_stagnation(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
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
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_rejected_response("Policy violation")

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3
        assert all(e["status"] == "rejected" for e in result.tool_call_log)
        assert all(e["was_error"] is False for e in result.tool_call_log)

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_timeout(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → always pending → WRITE_APPROVAL_TIMEOUT."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Timed out."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_pending_response()

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        # 45s / 5s = 9 polls
        assert mock_get.call_count == 9

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_write_poll_timeout_failure_class_is_approval_timeout(self, mock_get, mock_sleep):
        """A write-approval poll that never resolves yields
        failure_class=approval_timeout + terminal_scope=task (task-terminal),
        NOT the old `unknown` sentinel that mis-fired the n=1 same_failure_class
        budget as a loop abort. Guards the worker write-timeout typing and the
        projection flow-through via decoded_from_class."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_pending_response()
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_write_poll_expired_failure_class_is_approval_timeout(self, mock_get, mock_sleep):
        """BL-097-WL-AP1 bug fix: a write-poll `expired` terminal record types as
        approval_timeout (task-terminal), NOT the old `unknown` sentinel that
        mis-fired the loop budget. Both pollers now route expired through
        decode_poll_failure, so write and read agree on one class."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_expired_response()
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_persistent_500_fails_fast(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → every tick 500 → fail fast after
        WRITE_POLL_MAX_SERVER_ERRORS (3) consecutive errors, not a 45s
        timeout. Mirrors the delete detail-GET incident where a persistent
        500 was masked as WRITE_APPROVAL_TIMEOUT for the full 9 polls."""
        from Gepetto.EC.workerbee.worker_loop import WRITE_POLL_MAX_SERVER_ERRORS

        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Server error."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_500_response()

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        # Fail fast after WRITE_POLL_MAX_SERVER_ERRORS consecutive 5xx, not the full 9-poll timeout.
        assert mock_get.call_count == WRITE_POLL_MAX_SERVER_ERRORS

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_intermittent_500_resets_counter(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """A healthy 200 between 5xx blips resets the consecutive-error counter:
        500, 500, pending repeated never reaches 3-in-a-row, so the poll runs
        to the normal timeout instead of failing fast — transient blips are
        tolerated."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Timed out."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.side_effect = [
            _poll_500_response(),
            _poll_500_response(),
            _poll_pending_response(),
        ] * 3  # 9 polls, never 3 consecutive 5xx

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        # Each pending-200 resets the counter → no early abort → full 9 polls.
        assert mock_get.call_count == 9

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_no_request_id(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 without request_id → immediate error, no poll."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Error handled."),
        ]
        resp_202_no_id = MagicMock()
        resp_202_no_id.status_code = 202
        resp_202_no_id.json.return_value = {"status": "pending_confirmation"}
        mock_post.return_value = resp_202_no_id

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        mock_get.assert_not_called()

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_failed_integrity(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → outcome=failed + failure_class=integrity →
        error envelope carries the failure class + reason."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Hash mismatch reported."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_failed_response(
            reason="payload hash mismatch",
            failure_class="integrity",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_failed_domain(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → outcome=failed + failure_class=domain →
        error envelope distinguishable from integrity failure."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Domain failure reported."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_failed_response(
            reason="target pre-hash mismatch",
            failure_class="domain",
        )

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_expired(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → outcome=expired → dedicated error envelope."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Expired."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_expired_response()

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


class TestReadSessionPoll:
    """Worker read-session poll-and-repeat over HTTP.

    The original bug: a read that triggered a session approval 202'd with
    status=session_required (no request_id) and was mis-typed UNKNOWN -> the
    n=1 same_failure_class budget aborted the loop instantly. These cover the
    new poll path, the typed terminal outcomes, and the bounded re-issue.
    """

    def test_constants(self):
        assert READ_SESSION_POLL_INTERVAL == 5
        assert READ_SESSION_POLL_MAX == 180
        assert READ_SESSION_POLL_MAX_SERVER_ERRORS == 3

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_approved_reissues_original_call_once(self, mock_get, mock_post, mock_sleep):
        """Matrix #1: approved -> the original tool call is repeated exactly
        once (bounded single-shot) and its success result is returned."""
        mock_get.return_value = _session_poll_response(
            "approved", meta={"repeat_original_call": True})
        mock_post.return_value = _s1_success_response()
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "success"
        assert mock_post.call_count == 1  # exactly one re-issue

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_session_required_until_window_is_approval_timeout(self, mock_get, mock_sleep):
        """Matrix #2: poll stays session_required past READ_SESSION_POLL_MAX ->
        approval_timeout (task), NOT unknown, NOT operator_rejected."""
        mock_get.return_value = _session_poll_response("session_required")
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"
        assert mock_get.call_count == 36  # 180s / 5s

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_denied_is_operator_rejected(self, mock_get, mock_sleep):
        """Matrix #3a: denied -> task-terminal operator_rejected (rejected
        envelope, governance decision)."""
        mock_get.return_value = _session_poll_response("denied")
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "rejected"
        assert result["failure_class"] == "operator_rejected"
        assert result["terminal_scope"] == "task"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_rejected_is_operator_rejected(self, mock_get, mock_sleep):
        """Matrix #3a: rejected -> task-terminal operator_rejected."""
        mock_get.return_value = _session_poll_response("rejected")
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "rejected"
        assert result["failure_class"] == "operator_rejected"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_expired_is_approval_timeout(self, mock_get, mock_sleep):
        """Matrix #3b: expired -> approval_timeout (error, task-terminal)."""
        mock_get.return_value = _session_poll_response("expired")
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["terminal_scope"] == "task"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_reissue_session_required_does_not_repoll(self, mock_get, mock_post, mock_sleep):
        """Matrix #5: approved -> re-issue hits session_required again ->
        approval_timeout, NOT a nested poll window. The single-shot bound
        prevents re-entry into _poll_for_read_session."""
        mock_get.return_value = _session_poll_response("approved")
        mock_post.return_value = _s1_202_session_required()
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert mock_post.call_count == 1  # re-issued exactly once
        assert mock_get.call_count == 1   # the 2nd session_required did NOT re-poll

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_approved_reissue_transient_flows_through(self, mock_get, mock_post, mock_sleep):
        """Matrix #6: approved -> re-issue hits a transient (S1 down) -> a normal
        transient result flows back (s1_unavailable), NOT swallowed, NOT
        crashed. The worker loop's transient budget then owns it."""
        mock_get.return_value = _session_poll_response("approved")
        mock_post.side_effect = RuntimeError("connection refused")
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert mock_post.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_persistent_5xx_fails_fast_as_s1_unavailable(self, mock_get, mock_sleep):
        """Matrix #9: consecutive poll 5xx -> fail fast as s1_unavailable
        (transient) after READ_SESSION_POLL_MAX_SERVER_ERRORS, not a 180s
        timeout."""
        mock_get.return_value = _session_poll_http(503)
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert mock_get.call_count == READ_SESSION_POLL_MAX_SERVER_ERRORS

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_intermittent_5xx_resets_counter(self, mock_get, mock_post, mock_sleep):
        """A healthy 200 between 5xx blips resets the consecutive-error counter,
        so transient blips never reach the fail-fast threshold."""
        mock_get.side_effect = [
            _session_poll_http(503),
            _session_poll_http(503),
            _session_poll_response("session_required"),  # resets the counter
            _session_poll_http(503),
            _session_poll_response("approved"),
        ]
        mock_post.return_value = _s1_success_response()
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "success"
        assert mock_get.call_count == 5

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_403_ownership_is_terminal(self, mock_get, mock_sleep):
        """403 ownership_violation on a self-poll (must not happen for a
        server-derived anchor) -> terminal, not retried."""
        mock_get.return_value = _session_poll_http(403)
        result = _poll_for_read_session(
            "access_read_preview", {"path": "a.txt"}, "http://s1", "tc-1", 10000,
        )
        assert result["status"] == "error"
        assert result["failure_class"] == "ownership_violation"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_full_loop_approved_then_success(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """End-to-end: read -> 202 session_required -> poll approved -> original
        read re-issued -> 200 success -> LLM continues to a final answer. The
        original instant-unknown-abort is gone."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_read_preview", {"path": "a.txt"}),
            _llm_stop_response("Read complete."),
        ]
        mock_post.side_effect = [
            _s1_202_session_required(),   # first read -> session approval
            _s1_success_response(),       # re-issue after approval
        ]
        mock_get.return_value = _session_poll_response(
            "approved", meta={"repeat_original_call": True})

        result = run_worker_task(_request_with_reads(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False
        assert mock_post.call_count == 2  # original + single re-issue

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_full_loop_write_202_unaffected(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """Matrix #4 regression: a pending_confirmation (write) 202 still takes
        the unchanged write-poll path -- status-discrimination must not divert
        it into the read-session branch."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("File written."),
        ]
        mock_post.return_value = _s1_202_response()  # write: top-level request_id
        mock_get.return_value = _poll_executed_response()

        result = run_worker_task(_request_with_writes(), "http://s1", "http://vllm")

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "success"


class TestWriteOpsCounter:
    """Write-ops counter with WRITE_LIMIT_EXCEEDED."""

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_write_limit_triggers(self, mock_post, mock_llm, mock_pf):
        """3 successful writes with max_write_ops=3 → WRITE_LIMIT_EXCEEDED."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_write", {"path": "b.txt", "content": "b"}),
            _llm_tool_call_response("access_write", {"path": "c.txt", "content": "c"}),
        ]
        mock_post.return_value = _s1_success_response()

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
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_read_tools_dont_count(self, mock_post, mock_llm, mock_pf):
        """Read tools (access_list) don't increment write counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_list", {"path": "."}),
            _llm_tool_call_response("access_list", {"path": "M2/"}),
            _llm_tool_call_response("access_list", {"path": "EC/"}),
            _llm_stop_response("Done reading."),
        ]
        mock_post.return_value = _s1_success_response()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 3

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_failed_writes_dont_count(self, mock_post, mock_llm, mock_pf):
        """Failed write tools (HTTP 403) don't increment counter."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_stop_response("Write denied."),
        ]
        error_resp = MagicMock()
        error_resp.status_code = 403
        error_resp.text = '{"status": "denied", "reason": "zone_denied"}'
        mock_post.return_value = error_resp

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["was_error"] is True

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_under_limit_completes_normally(self, mock_post, mock_llm, mock_pf):
        """2 writes with max=3 → no limit, final_answer."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_stop_response("Both files written."),
        ]
        mock_post.return_value = _s1_success_response()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 2

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_polled_success_counts(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """Polled 202→executed counts as a successful write (INV-2)."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_executed_response()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 1
        assert "1/1" in result.error

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_mixed_write_tools_all_count(self, mock_post, mock_llm, mock_pf):
        """Different write tools (write, append, edit, delete) all count."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
            _llm_tool_call_response("access_append", {"path": "a.txt", "content": "b"}),
            _llm_tool_call_response("access_delete", {"path": "old.txt"}),
        ]
        mock_post.return_value = _s1_success_response()

        result = run_worker_task(
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.total_tool_calls == 3
        assert "access_delete" in result.error  # last tool

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    def test_write_limit_null_answer(self, mock_post, mock_llm, mock_pf):
        """WRITE_LIMIT_EXCEEDED → final_answer is None (#15 contract)."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "a.txt", "content": "a"}),
        ]
        mock_post.return_value = _s1_success_response()

        result = run_worker_task(
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm"
        )

        assert result.termination == "write_limit_exceeded"
        assert result.final_answer is None


# ============================================================================
# LLM-Facing Payload Projection
# ============================================================================


class TestLLMToolContentProjection:
    """Lean LLM projection keeps status + payload, drops telemetry."""

    def test_success_keeps_status_and_data_only(self):
        full = {
            "status": "success", "trace_ref": "toolcall-0001",
            "data": "file contents", "processing_stage": "raw",
            "original_chars": 13, "delivered_chars": 13,
        }
        assert _llm_tool_content(full) == {"status": "success", "data": "file contents"}

    def test_error_keeps_status_type_message(self):
        full = {
            "status": "error", "trace_ref": "toolcall-0002",
            "error_type": "tool_timeout", "message": "timed out",
        }
        assert _llm_tool_content(full) == {
            "status": "error", "error_type": "tool_timeout", "message": "timed out",
            "retryable": True,
        }

    def test_rejected_keeps_status_message(self):
        full = {
            "status": "rejected", "trace_ref": "toolcall-0003",
            "message": "Write rejected: operator_rejected",
        }
        assert _llm_tool_content(full) == {
            "status": "rejected", "message": "Write rejected: operator_rejected",
            "retryable": False,
        }


# ============================================================================
# Governance-Wrapper Stripping (LLM body) + Reject Messages
# ============================================================================


class TestGovernanceFieldStripping:
    """S1 governance diagnostics are stripped from the LLM body; the full
    result keeps them for telemetry/log."""

    _GOV = {
        "resolved_path": "D:\\Lab\\a.txt",
        "client_workspace_root": "D:\\Lab",
        "requested_path_kind": "relative",
        "approval_mode": "auto",
        "approval_outcome": "approved",
        "client_id": "external_1",
    }

    def test_denylist_is_exactly_the_governance_wrapper(self):
        # The worker strips exactly the GovernanceWrapper SSoT.
        # Membership is pinned at the leaf (test_governance_diagnostics); here
        # we assert the worker sources that SSoT, not a divergent local copy.
        assert set(_GOVERNANCE_DIAGNOSTIC_FIELDS) == set(
            GovernanceWrapper.field_names()
        )

    def test_strips_governance_fields_keeps_tool_payload(self):
        body = {**self._GOV, "entries": ["a.txt", "b.txt"]}
        full = {"status": "success", "trace_ref": "tc-1", "data": json.dumps(body)}
        cleaned = json.loads(_llm_tool_content(full)["data"])
        assert cleaned == {"entries": ["a.txt", "b.txt"]}

    def test_full_result_data_not_mutated(self):
        original = json.dumps({**self._GOV, "entries": ["a.txt"]})
        full = {"status": "success", "trace_ref": "tc-2", "data": original}
        _llm_tool_content(full)
        assert full["data"] == original  # log keeps the wrapper

    def test_non_json_data_passes_through(self):
        full = {"status": "success", "trace_ref": "tc-3", "data": "plain file contents"}
        assert _llm_tool_content(full)["data"] == "plain file contents"

    def test_json_without_governance_fields_unchanged(self):
        body = {"entries": ["a.txt"], "count": 1}
        full = {"status": "success", "trace_ref": "tc-4", "data": json.dumps(body)}
        assert json.loads(_llm_tool_content(full)["data"]) == body


# ============================================================================
# Option-2: Compact error message + structured retryable hint
# ============================================================================


class TestLeanErrorMessageAndRetryable:
    """The model gets a compact error message (no governance soup) plus a
    structured retryable hint so it stops retrying terminal rejects."""

    def test_error_message_extracts_reason_drops_governance(self):
        body = json.dumps({
            "status": "denied", "reason": "zone_denied",
            "approval_mode": "workflow", "approval_outcome": "denied",
            "client_id": "internal_2", "resolved_path": "D:\\Lab\\x",
        })
        assert _lean_error_message(f"HTTP 403: {body}") == "HTTP 403: zone_denied"

    def test_error_message_strips_governance_when_no_reason(self):
        body = json.dumps({
            "status": "denied", "approval_outcome": "denied", "client_id": "internal_2",
        })
        msg = _lean_error_message(f"HTTP 403: {body}")
        assert "approval_outcome" not in msg
        assert "client_id" not in msg
        assert "denied" in msg

    def test_error_message_plain_passes_through(self):
        assert _lean_error_message("Tool call timed out after 15s") == "Tool call timed out after 15s"

    def test_error_message_none_passes_through(self):
        assert _lean_error_message(None) is None

    def test_error_message_unparseable_body_passes_through(self):
        # Truncated/garbled JSON must not throw — message passes through.
        assert _lean_error_message("HTTP 500: {not valid json") == "HTTP 500: {not valid json"

    def test_reject_is_not_retryable(self):
        full = {"status": "rejected", "trace_ref": "tc-r", "message": "Rejected."}
        assert _llm_tool_content(full)["retryable"] is False

    def test_timeout_error_is_retryable(self):
        full = {"status": "error", "trace_ref": "tc-t",
                "error_type": "tool_timeout", "message": "timed out"}
        assert _llm_tool_content(full)["retryable"] is True

    def test_http_error_is_not_retryable(self):
        full = {"status": "error", "trace_ref": "tc-h",
                "error_type": "tool_http_error", "message": "HTTP 403: denied"}
        assert _llm_tool_content(full)["retryable"] is False

    def test_success_has_no_retryable(self):
        full = {"status": "success", "trace_ref": "tc-s", "data": "ok"}
        assert "retryable" not in _llm_tool_content(full)

    def test_governance_soup_never_reaches_model_on_error(self):
        # The smoke regression: a read error carried approval_mode/outcome into
        # the model context, which the model then confabulated over. Guard: the
        # projected message is clean of every governance field.
        body = json.dumps({
            "reason": "zone_denied", "approval_mode": "workflow",
            "approval_outcome": "denied", "client_id": "internal_2",
            "resolved_path": "D:\\Lab\\x", "client_workspace_root": "D:\\Lab",
            "requested_path_kind": "relative",
        })
        full = {"status": "error", "trace_ref": "tc-g",
                "error_type": "tool_http_error", "message": f"HTTP 403: {body}"}
        projected = _llm_tool_content(full)["message"]
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in projected


    def test_typed_failure_fields_project_to_model(self):
        # The decode layer's typed fields must reach the model projection so it
        # sees the real cause + remediation, not just a raw HTTP string.
        full = {
            "status": "error", "trace_ref": "tc-tf",
            "error_type": "tool_http_error",
            "message": "HTTP 403: workspace_boundary_violation: ../etc",
            "outcome": "denied",
            "failure_class": "workspace_boundary_violation",
            "terminal_scope": "call",
            "remediation": "Use a path inside the workspace root.",
        }
        lean = _llm_tool_content(full)
        assert lean["outcome"] == "denied"
        assert lean["failure_class"] == "workspace_boundary_violation"
        assert lean["terminal_scope"] == "call"
        assert lean["remediation"] == "Use a path inside the workspace root."

    def test_no_budget_state_in_projection(self):
        # The projection must not leak strike counts the model
        # could game.
        full = {
            "status": "error", "trace_ref": "tc-nb",
            "failure_class": "workspace_boundary_violation",
            "outcome": "denied", "terminal_scope": "call",
        }
        lean = _llm_tool_content(full)
        assert not any("budget" in k for k in lean)


# ============================================================================
# AP-A5: Read affordance (single-file reads)
# ============================================================================


class TestReadAffordance:
    """Single-file reads project content as model data; S1 line metadata
    survives worker char-truncation as envelope fields; non-read JSON is
    governance-stripped before truncation (no broken JSON for the model)."""

    _GOV = {
        "resolved_path": "D:\\Lab\\f.txt", "client_workspace_root": "d:\\Lab",
        "requested_path_kind": "relative", "approval_mode": "auto",
        "approval_outcome": "approved", "client_id": "external_1",
    }

    def _read_body(self, content, lines_returned, total_lines, truncated, marker=None):
        return json.dumps({
            "status": "success", "content": content,
            "lines_returned": lines_returned, "total_lines": total_lines,
            "truncated": truncated, "truncation_marker": marker, **self._GOV,
        })

    def test_single_read_data_is_content_not_json(self):
        env = _success_envelope_from_200(
            self._read_body("line1\nline2\n", 2, 2, False), "access_read", "tc-r1", 12000)
        assert env.data == "line1\nline2\n"
        assert env.lines_returned == 2
        assert env.total_lines == 2
        assert env.line_truncated is False
        assert env.content_char_truncated is False

    def test_line_truncated_read_lifts_s1_marker(self):
        marker = "[... 330 more lines, use access_read_range for continuation]"
        env = _success_envelope_from_200(
            self._read_body("first lines", 80, 410, True, marker),
            "access_read_preview", "tc-r2", 12000)
        assert env.line_truncated is True
        assert env.total_lines == 410
        assert env.continuation_hint == marker
        assert env.content_char_truncated is False

    def test_char_cut_replaces_marker_with_worker_note(self):
        # S1 returned 80 lines but the worker char-cut the shown content: S1's
        # "continue at 81" marker would be wrong, so it must not be lifted.
        marker = "[... 330 more lines, use access_read_range for continuation]"
        env = _success_envelope_from_200(
            self._read_body("x" * 1000, 80, 410, True, marker),
            "access_read_range", "tc-r3", 600)
        assert env.content_char_truncated is True
        assert env.continuation_hint != marker
        assert "smaller line range" in env.continuation_hint
        assert env.lines_returned == 80   # S1 line metadata still survives
        assert env.total_lines == 410

    def test_read_tail_marker_lifted(self):
        marker = "[... 12 lines before this, use access_read_range for full content]"
        env = _success_envelope_from_200(
            self._read_body("tail content", 20, 32, True, marker),
            "access_read_tail", "tc-r4", 12000)
        assert env.continuation_hint == marker

    def test_char_cut_whole_file_read_gets_rangeless_hint(self):
        # access_read (whole-file) has no line-range param, so the
        # char-cut hint must NOT tell the model to read a smaller line range
        # (that looped a weak worker); it redirects to a bounded read tool.
        env = _success_envelope_from_200(
            self._read_body("x" * 1000, 1, 1, False, "[... truncated to byte limit]"),
            "access_read", "tc-r-ap6", 600)
        assert env.content_char_truncated is True
        assert "smaller line range" not in env.continuation_hint
        assert "access_read_range" in env.continuation_hint
        # Range-capable read keeps the line-range wording (unchanged path).
        env_range = _success_envelope_from_200(
            self._read_body("x" * 1000, 80, 410, True,
                            "[... 330 more lines, use access_read_range for continuation]"),
            "access_read_range", "tc-r-ap6b", 600)
        assert "smaller line range" in env_range.continuation_hint

    def test_non_read_tool_with_read_shape_not_treated_as_read(self):
        # Right shape, wrong tool name -> the name guard sends it to the
        # whole-body path; it is not read as a file.
        body = json.dumps({"status": "success", "content": "x",
                           "lines_returned": 1, "total_lines": 1, "truncated": False})
        env = _success_envelope_from_200(body, "access_list", "tc-r5", 12000)
        assert env.lines_returned is None
        assert json.loads(env.data)["content"] == "x"

    def test_read_shape_mismatch_not_treated_as_read(self):
        # Right tool name, wrong shape (no line metadata) -> whole-body path.
        body = json.dumps({"status": "success", "content": "x", **self._GOV})
        env = _success_envelope_from_200(body, "access_read", "tc-r6", 12000)
        assert env.lines_returned is None

    def test_non_read_json_governance_stripped_before_truncation(self):
        body = json.dumps({"status": "success", "entries": ["a.txt", "b.txt"], **self._GOV})
        env = _success_envelope_from_200(body, "access_list", "tc-r7", 12000)
        parsed = json.loads(env.data)
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in parsed
        assert parsed["entries"] == ["a.txt", "b.txt"]

    def test_read_governance_not_in_content(self):
        env = _success_envelope_from_200(
            self._read_body("pure file text", 1, 1, False), "access_read", "tc-r8", 12000)
        assert env.data == "pure file text"
        for field in _GOVERNANCE_DIAGNOSTIC_FIELDS:
            assert field not in env.data

    def test_projection_includes_read_fields(self):
        env = _success_envelope_from_200(
            self._read_body("c", 80, 410, True, "[... more]"), "access_read", "tc-r9", 12000)
        lean = _llm_tool_content(_envelope_to_result(env))
        assert lean["data"] == "c"
        assert lean["lines_returned"] == 80
        assert lean["total_lines"] == 410
        assert lean["line_truncated"] is True
        assert lean["continuation_hint"] == "[... more]"

    def test_truncated_read_gives_model_text_not_broken_json(self):
        # The model-facing data for a truncated read is file text, never a
        # half-parsed JSON string (the pre-A5 failure mode).
        env = _success_envelope_from_200(
            self._read_body("y" * 2000, 50, 50, False), "access_read", "tc-r10", 600)
        data = _llm_tool_content(_envelope_to_result(env))["data"]
        assert data.startswith("y")
        assert not data.lstrip().startswith("{")

    def test_is_single_read_result_shape_guard(self):
        assert _is_single_read_result(
            {"content": "x", "lines_returned": 1, "total_lines": 1, "truncated": False})
        assert not _is_single_read_result({"entries": ["a"]})
        assert not _is_single_read_result({"content": "x", "lines_returned": 1})
        assert not _is_single_read_result("not a dict")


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

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_403_terminal_ownership_not_counted(self, mock_get, mock_sleep, caplog):
        """403 -> terminal ownership_violation, one structured line, no freeze.

        Three consecutive 403 cannot trip the S1_UNAVAILABLE freeze: a 403 is
        terminal on the FIRST poll (returns immediately, never accumulates a
        server-error count).
        """
        import logging
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.side_effect = [
            _poll_status_response(403),
            _poll_status_response(403),
            _poll_status_response(403),
        ]
        with caplog.at_level(logging.WARNING):
            result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)

        assert result["status"] == "error"
        assert result["failure_class"] == "ownership_violation"
        # NOT the freeze class, and returned on the first poll (uncounted).
        assert result["failure_class"] != "s1_unavailable"
        assert mock_get.call_count == 1
        # One structured governance/security line was emitted.
        assert any(
            "pre_epoptis_audit" in r.message or "ownership violation (403)" in r.message
            for r in caplog.records
        )

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_three_403_do_not_freeze_via_run_loop(self, mock_get, mock_sleep):
        """A 403 on every poll never yields S1_UNAVAILABLE (regression guard)."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_status_response(403)
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["failure_class"] == "ownership_violation"
        assert result["failure_class"] != "s1_unavailable"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_422_terminal_invalid_tool_args(self, mock_get, mock_sleep):
        """Bare 422 -> terminal invalid_tool_args, not counted."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_status_response(422, {})
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "invalid_tool_args"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_409_body_classed_mapping_fires(self, mock_get, mock_sleep):
        """409 WITH a typed body failure_class -> that class is honored."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_status_response(
            409, {"failure_class": "write_failed"},
        )
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "write_failed"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_409_no_body_class_fail_closed_unknown(self, mock_get, mock_sleep):
        """409 with no typed body -> fail-closed UNKNOWN terminal, not counted."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_status_response(409, {})
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "unknown"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_delete_404_is_success_goal_reached(self, mock_get, mock_sleep):
        """delete-404 -> success terminal (target absent = goal reached)."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_404_response()
        result = _poll_for_write_approval(
            "req-1", "http://s1", "tc-1", 10000, tool_name="access_delete",
        )
        assert result["status"] == "success"
        assert mock_get.call_count == 1

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_edit_404_is_error(self, mock_get, mock_sleep):
        """Non-delete 404 -> error terminal (existing behavior unregressed)."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_404_response()
        result = _poll_for_write_approval(
            "req-1", "http://s1", "tc-1", 10000, tool_name="access_edit",
        )
        assert result["status"] == "error"
        # No tool_name (default None) also stays error.
        mock_get.return_value = _poll_404_response()
        result_none = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result_none["status"] == "error"

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_persistent_500_still_freezes(self, mock_get, mock_sleep):
        """5xx is STILL the only status that reaches the S1_UNAVAILABLE freeze."""
        from Gepetto.EC.workerbee.worker_loop import (
            _poll_for_write_approval, WRITE_POLL_MAX_SERVER_ERRORS,
        )
        mock_get.return_value = _poll_500_response()
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "s1_unavailable"
        assert mock_get.call_count == WRITE_POLL_MAX_SERVER_ERRORS

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_transport_timeout_loops_does_not_escalate(self, mock_get, mock_sleep):
        """Transport (timeout) keeps looping to WRITE_APPROVAL_TIMEOUT, never
        S1_UNAVAILABLE -- the transport path is unchanged."""
        import httpx
        from Gepetto.EC.workerbee.worker_loop import (
            _poll_for_write_approval, WRITE_POLL_MAX, WRITE_POLL_INTERVAL,
        )
        mock_get.side_effect = httpx.TimeoutException("poll timed out")
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] == "approval_timeout"
        assert result["failure_class"] != "s1_unavailable"
        # Looped the full window rather than failing fast on a server error.
        assert mock_get.call_count == WRITE_POLL_MAX // WRITE_POLL_INTERVAL

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    def test_stray_4xx_is_terminal_not_freeze(self, mock_get, mock_sleep):
        """A stray 4xx (e.g. 400) is terminal, never the freeze."""
        from Gepetto.EC.workerbee.worker_loop import _poll_for_write_approval
        mock_get.return_value = _poll_status_response(400, {})
        result = _poll_for_write_approval("req-1", "http://s1", "tc-1", 10000)
        assert result["status"] == "error"
        assert result["failure_class"] != "s1_unavailable"
        assert mock_get.call_count == 1
