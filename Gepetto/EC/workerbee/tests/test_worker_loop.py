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
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for the worker loop: termination conditions, abort rules,
#   think block extraction, context estimation, tool execution with mocked
#   LLM and S1 services. Tests run offline (no real network calls).
#   BL-032 AP-c1b: fixtures migrated to profile_alias-based schema
#   (11-field ProfileInfo, profile_alias + model_handle in
#   WorkerTaskRequest, run_worker_task now takes profiles_by_alias cache,
#   PreflightResult uses .profile instead of .execution_profile).
# DocID: "wb-test-workerloop-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.WorkerLoop"
#   - "Gepetto.EC.Registry.Models"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.3 — Worker Loop

Testing checklist coverage:
  #15  Safety abort → final_answer=null
  + all termination conditions, think block extraction, context estimation,
    tool execution, stagnation integration, preflight integration
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from Gepetto.EC.registry.models import Profile
from Gepetto.EC.workerbee.preflight import PreflightCheck, PreflightResult
from Gepetto.EC.workerbee.result_envelope import (
    BootstrapSlots,
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    Termination,
    WorkerTaskRequest,
)
from Gepetto.EC.workerbee.worker_loop import (
    WRITE_POLL_INTERVAL,
    WRITE_POLL_MAX,
    estimate_tokens,
    extract_think_block,
    run_worker_task,
)


# ============================================================================
# Helpers (BL-032 AP-c1b: profile_alias-based schema)
# ============================================================================


def _make_profile(
    profile_alias: str = "local2.vllm.qwen38b",
    cli_flags_json: str = '["--max-model-len", "32768"]',
    context_allowed_json: str = "[2048, 8192, 32768]",
) -> Profile:
    """Profile fixture — shape from S0 Registry (JSON-encoded fields)."""
    return Profile(
        profile_id=1,
        profile_alias=profile_alias,
        device_id="local2",
        model_alias="qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        runtime="vllm",
        registered_at="2026-04-20T00:00:00Z",
        cli_flags_json=cli_flags_json,
        context_allowed_json=context_allowed_json,
    )


def _profiles_cache(profile: Profile | None = None) -> dict[str, Profile]:
    """Cache dict shape populated by http_adapter lifespan."""
    p = profile if profile is not None else _make_profile()
    return {p.profile_alias: p}


def _profile_info(
    profile_alias: str = "local2.vllm.qwen38b",
    model_handle: str = "nvidia/Qwen3-8B-FP4",
) -> ProfileInfo:
    """11-field ProfileInfo for GovernanceBundle fixtures."""
    return ProfileInfo(
        profile_alias=profile_alias,
        display_name="Qwen3-8B-FP4",
        runtime="vllm",
        model_handle=model_handle,
        model_alias="qwen38b",
        device_id="local2",
        capabilities=["chat", "worker"],
        selected_context_limit=32768,
        context_allowed=[2048, 8192, 32768],
        max_tokens=2048,
        temperature=0,
    )


def _bundle(max_turns: int = 15) -> GovernanceBundle:
    return GovernanceBundle(
        profile=_profile_info(),
        permissions=Permissions(
            allowed_tools=["access_list", "access_tree"],
            denied_tools=["access_write"],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        profile_alias="local2.vllm.qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle(max_turns),
        correlation_id="corr-test",
    )


def _preflight_pass() -> PreflightResult:
    return PreflightResult(
        passed=True,
        checks=[PreflightCheck("s1_health", True, "ok")],
        profile=_make_profile(),
    )


def _preflight_fail(detail: str = "vLLM down") -> PreflightResult:
    return PreflightResult(
        passed=False,
        checks=[PreflightCheck("vllm_health", False, detail)],
    )


def _llm_tool_call_response(tool_name: str, args: dict, tc_id: str = "tc_1") -> dict:
    """Simulate a vLLM response with a tool call."""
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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "preflight_failed"
        assert result.final_answer is None
        assert result.total_turns == 0
        assert "vLLM not reachable" in result.error

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_context_budget_mismatch(self, mock_preflight):
        """Preflight reports context_budget failure → worker termination maps it."""
        mock_preflight.return_value = PreflightResult(
            passed=False,
            checks=[PreflightCheck(
                "context_budget", False,
                "context_limit_not_in_allowed: selected=32768 allowed=[2048, 8192]"
            )],
        )

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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
        result = run_worker_task(
            _request(max_turns=2), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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
        # Same tool call 3x
        mock_llm.return_value = _llm_tool_call_response("access_list", {"path": "M2/"})
        mock_httpx.return_value = _s1_success_response()

        result = run_worker_task(
            _request(max_turns=10), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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

        result = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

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
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
            debug_think_blocks=True,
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
        r = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )
        assert r.final_answer is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_llm_error_null_answer(self, mock_llm, mock_pf):
        mock_pf.return_value = _preflight_pass()
        mock_llm.return_value = _llm_error_response()
        r = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )
        assert r.final_answer is None

    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    def test_length_null_answer(self, mock_llm, mock_pf):
        mock_pf.return_value = _preflight_pass()
        mock_llm.return_value = _llm_length_response()
        r = run_worker_task(
            _request(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )
        assert r.final_answer is None


# ============================================================================
# AP-5: Blocking Poll for Write Approval (HTTP 202)
# ============================================================================


def _bundle_with_writes(max_turns: int = 15) -> GovernanceBundle:
    """Bundle with write tools allowed (AP-5 tests)."""
    return GovernanceBundle(
        profile=_profile_info(),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_edit", "access_delete"],
            denied_tools=[],
        ),
        limits=Limits(max_turns=max_turns, max_single_tool_result_chars=12000),
    )


def _request_with_writes(max_turns: int = 15) -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Write a test file",
        profile_alias="local2.vllm.qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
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


def _poll_executed_response() -> MagicMock:
    """Simulate poll endpoint returning executed status."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "status": "success",
        "request": {"status": "executed", "request_id": "req-abc123"}
    }
    return resp


def _poll_rejected_response(reason: str = "Not approved") -> MagicMock:
    """Simulate poll endpoint returning rejected status."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "status": "success",
        "request": {"status": "rejected", "reason": reason}
    }
    return resp


def _poll_pending_response() -> MagicMock:
    """Simulate poll endpoint returning still-pending status."""
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "status": "success",
        "request": {"status": "pending"}
    }
    return resp


def _poll_404_response() -> MagicMock:
    """Simulate poll returning 404 (request gone = executed)."""
    resp = MagicMock()
    resp.status_code = 404
    return resp


class TestWritePollConstants:
    """AP-5: Verify polling constants."""

    def test_poll_interval(self):
        assert WRITE_POLL_INTERVAL == 5

    def test_poll_max(self):
        assert WRITE_POLL_MAX == 45

    def test_max_iterations(self):
        """45s / 5s = 9 poll iterations max."""
        assert WRITE_POLL_MAX // WRITE_POLL_INTERVAL == 9


class TestBlockingPollForWrite:
    """AP-5: S5 blocking poll for HTTP 202 pending writes."""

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

        result = run_worker_task(
            _request_with_writes(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "final_answer"
        assert result.total_tool_calls == 1
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False
        mock_get.assert_called()  # Poll was invoked

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_404_treated_as_executed(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → 404 (request gone) → treated as executed."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Done."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_404_response()

        result = run_worker_task(
            _request_with_writes(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "success"
        assert result.tool_call_log[0]["was_error"] is False

    @patch("Gepetto.EC.workerbee.worker_loop.time.sleep")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.get")
    @patch("Gepetto.EC.workerbee.worker_loop.httpx.post")
    @patch("Gepetto.EC.workerbee.worker_loop.call_llm")
    @patch("Gepetto.EC.workerbee.worker_loop.run_preflight")
    def test_202_poll_rejected(self, mock_pf, mock_llm, mock_post, mock_get, mock_sleep):
        """HTTP 202 → poll → rejected → error envelope, LLM sees rejection."""
        mock_pf.return_value = _preflight_pass()
        mock_llm.side_effect = [
            _llm_tool_call_response("access_write", {"path": "test.txt", "content": "hello"}),
            _llm_stop_response("Write was rejected."),
        ]
        mock_post.return_value = _s1_202_response()
        mock_get.return_value = _poll_rejected_response("Policy violation")

        result = run_worker_task(
            _request_with_writes(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True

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
        mock_get.return_value = _poll_pending_response()  # Always pending

        result = run_worker_task(
            _request_with_writes(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        # 45s / 5s = 9 polls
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

        result = run_worker_task(
            _request_with_writes(), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "final_answer"
        assert result.tool_call_log[0]["status"] == "error"
        assert result.tool_call_log[0]["was_error"] is True
        mock_get.assert_not_called()  # No poll attempted


# ============================================================================
# AP-6: Write-Ops Counter (INV-2)
# ============================================================================


def _bundle_write_limit(max_write_ops: int = 3, max_turns: int = 15) -> GovernanceBundle:
    """Bundle with configurable write limit for AP-6 tests."""
    return GovernanceBundle(
        profile=_profile_info(),
        permissions=Permissions(
            allowed_tools=["access_list", "access_write", "access_append",
                           "access_edit", "access_delete"],
            denied_tools=[],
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
        profile_alias="local2.vllm.qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        governance_bundle=_bundle_write_limit(max_write_ops, max_turns),
        correlation_id="corr-test-limit",
    )


class TestWriteOpsCounter:
    """AP-6: Write-ops counter with WRITE_LIMIT_EXCEEDED."""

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
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=3), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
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
            _request_write_limit(max_write_ops=1), "http://s1", "http://vllm",
            profiles_by_alias=_profiles_cache(),
        )

        assert result.termination == "write_limit_exceeded"
        assert result.final_answer is None
