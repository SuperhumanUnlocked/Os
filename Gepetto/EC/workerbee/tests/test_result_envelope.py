# ---
# Header_Standard: "V1.4"
# Title: "S5 Result Envelope Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.ResultEnvelope"
# FilePath: "Gepetto/EC/workerbee/tests/test_result_envelope.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for result envelope and error types: envelope structure,
#   pipeline fields (AD-3.3), frozen immutability, WorkerResult contract,
#   GovernanceBundle, WorkerTaskRequest, error taxonomy completeness.
#   BL-032 AP-c1b: fixtures migrated to profile_alias-based schema.
# DocID: "wb-test-resultenv-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.1 §3.2, §3.7, §3.8 — Result Envelope and Error Types

Testing checklist coverage:
  #4   Error envelope uniform structure
  #5   Success envelope with truncation + pipeline fields
  #9   WorkerResult frozen
  #14  Reserved pipeline fields present but null in Phase 1
  #15  Safety abort → final_answer=null
"""

import time

import pytest

from Gepetto.EC.workerbee.result_envelope import (
    BootstrapSlots,
    GovernanceBundle,
    Limits,
    Permissions,
    ProcessingStage,
    ProfileInfo,
    Termination,
    ToolErrorType,
    ToolResultEnvelope,
    WorkerErrorType,
    WorkerResult,
    WorkerTaskRequest,
    make_error_envelope,
    make_success_envelope,
    make_worker_result,
)


# ============================================================================
# Helpers (BL-032 AP-c1b: profile_alias-based schema)
# ============================================================================


def _sample_profile() -> ProfileInfo:
    return ProfileInfo(
        profile_alias="local2.vllm.qwen38b",
        display_name="Qwen3-8B-FP4",
        runtime="vllm",
        model_handle="nvidia/Qwen3-8B-FP4",
        model_alias="qwen38b",
        device_id="local2",
        capabilities=["chat", "worker"],
        selected_context_limit=32768,
        context_allowed=[2048, 8192, 32768],
        max_tokens=2048,
        temperature=0,
    )


def _sample_bundle() -> GovernanceBundle:
    return GovernanceBundle(
        profile=_sample_profile(),
        permissions=Permissions(
            allowed_tools=["access_list", "access_tree"],
            denied_tools=["access_write"],
        ),
        limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
    )


def _sample_request() -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        profile_alias="local2.vllm.qwen38b",
        model_handle="nvidia/Qwen3-8B-FP4",
        governance_bundle=_sample_bundle(),
        correlation_id="corr-test-001",
    )


# ============================================================================
# Test #4: Error envelope uniform structure
# ============================================================================


class TestErrorEnvelope:
    """Error envelopes have status + error_type + message + retryable."""

    def test_error_has_required_fields(self):
        env = make_error_envelope(
            trace_ref="tc-001",
            error_type=ToolErrorType.UNKNOWN_TOOL.value,
            message="Tool 'foo' not found",
            retryable=False,
        )
        assert env.status == "error"
        assert env.error_type == "unknown_tool"
        assert env.message == "Tool 'foo' not found"
        assert env.retryable is False
        assert env.trace_ref == "tc-001"

    def test_error_has_no_success_fields(self):
        env = make_error_envelope(
            trace_ref="tc-002",
            error_type=ToolErrorType.TOOL_TIMEOUT.value,
            message="Timeout",
            retryable=True,
        )
        assert env.data is None
        assert env.processing_stage is None
        assert env.original_chars is None
        assert env.delivered_chars is None

    def test_all_tool_error_types_exist(self):
        expected = {"unknown_tool", "invalid_json", "tool_http_error", "tool_timeout", "write_approval_timeout"}
        actual = {e.value for e in ToolErrorType}
        assert actual == expected

    def test_all_worker_error_types_exist(self):
        expected = {
            "preflight_failed", "context_budget_mismatch", "llm_error",
            "parser_mismatch", "profile_not_found", "context_limit",
            "max_turns", "stagnation", "finish_length",
        }
        actual = {e.value for e in WorkerErrorType}
        assert actual == expected


# ============================================================================
# Test #5: Success envelope with truncation + pipeline fields
# ============================================================================


class TestSuccessEnvelope:
    """Success envelopes carry pipeline metadata (AD-3.3)."""

    def test_raw_no_truncation(self):
        env = make_success_envelope(
            trace_ref="tc-010",
            data="hello world",
            original_chars=11,
            truncated=False,
            max_chars=12000,
        )
        assert env.status == "success"
        assert env.data == "hello world"
        assert env.processing_stage == "raw"
        assert env.original_chars == 11
        assert env.delivered_chars == 11
        assert env.trace_ref == "tc-010"

    def test_truncated_envelope(self):
        long_data = "x" * 15000
        env = make_success_envelope(
            trace_ref="tc-011",
            data=long_data,
            original_chars=15000,
            truncated=True,
            max_chars=12000,
        )
        assert env.status == "success"
        assert env.processing_stage == "raw_truncated"
        assert env.original_chars == 15000
        assert env.delivered_chars < 15000
        assert "[NOTICE: Result truncated" in env.data

    def test_truncated_data_starts_with_original(self):
        data = "A" * 500 + "B" * 500
        env = make_success_envelope(
            trace_ref="tc-012",
            data=data,
            original_chars=1000,
            truncated=True,
            max_chars=600,
        )
        assert env.data.startswith("A" * 500)


# ============================================================================
# Test #14: Reserved pipeline fields present but null in Phase 1
# ============================================================================


class TestReservedPipelineFields:
    """Reserved fields are schema-present with value None in Phase 1."""

    def test_success_has_null_reserved_fields(self):
        env = make_success_envelope(
            trace_ref="tc-020",
            data="ok",
            original_chars=2,
            truncated=False,
            max_chars=12000,
        )
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None

    def test_truncated_has_null_reserved_fields(self):
        env = make_success_envelope(
            trace_ref="tc-021",
            data="x" * 20000,
            original_chars=20000,
            truncated=True,
            max_chars=12000,
        )
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None

    def test_error_has_null_reserved_fields(self):
        env = make_error_envelope(
            trace_ref="tc-022",
            error_type="unknown_tool",
            message="nope",
            retryable=False,
        )
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None


# ============================================================================
# Test #9: WorkerResult frozen (immutable)
# ============================================================================


class TestWorkerResultFrozen:
    """WorkerResult and all domain types are frozen dataclasses."""

    def test_worker_result_immutable(self):
        result = WorkerResult(
            task_id="t-001",
            correlation_id="corr-001",
            profile_alias="local2.vllm.qwen38b",
            model_handle="nvidia/Qwen3-8B-FP4",
            termination=Termination.FINAL_ANSWER.value,
            total_turns=3,
            total_tool_calls=5,
            total_wall_clock_ms=1200,
            messages_array_tokens_final=800,
            tool_call_log=[],
            think_block_count=0,
            think_block_chars_total=0,
            final_answer="The architecture is...",
        )
        with pytest.raises(AttributeError):
            result.final_answer = "modified"

    def test_tool_result_envelope_immutable(self):
        env = make_success_envelope(
            trace_ref="tc-030",
            data="ok",
            original_chars=2,
            truncated=False,
            max_chars=12000,
        )
        with pytest.raises(AttributeError):
            env.data = "modified"

    def test_governance_bundle_immutable(self):
        bundle = _sample_bundle()
        with pytest.raises(AttributeError):
            bundle.limits = Limits(max_turns=99, max_single_tool_result_chars=1)

    def test_profile_info_immutable(self):
        profile = _sample_profile()
        with pytest.raises(AttributeError):
            profile.selected_context_limit = 999


# ============================================================================
# Test #15: Safety abort → final_answer=null
# ============================================================================


class TestSafetyAbort:
    """Safety aborts produce final_answer=None + diagnostic in error."""

    def test_stagnation_abort(self):
        result = WorkerResult(
            task_id="t-010",
            correlation_id="corr-010",
            profile_alias="local2.vllm.qwen38b",
            model_handle="nvidia/Qwen3-8B-FP4",
            termination=Termination.STAGNATION.value,
            total_turns=5,
            total_tool_calls=9,
            total_wall_clock_ms=5000,
            messages_array_tokens_final=3000,
            tool_call_log=[],
            think_block_count=0,
            think_block_chars_total=0,
            final_answer=None,
            error="3x identical: access_list('M2/')",
        )
        assert result.final_answer is None
        assert result.error is not None
        assert result.termination == "stagnation"

    def test_preflight_failed_abort(self):
        result = WorkerResult(
            task_id="t-011",
            correlation_id="corr-011",
            profile_alias="local2.vllm.qwen38b",
            model_handle="nvidia/Qwen3-8B-FP4",
            termination=Termination.PREFLIGHT_FAILED.value,
            total_turns=0,
            total_tool_calls=0,
            total_wall_clock_ms=50,
            messages_array_tokens_final=0,
            tool_call_log=[],
            think_block_count=0,
            think_block_chars_total=0,
            final_answer=None,
            error="vLLM not reachable",
        )
        assert result.final_answer is None
        assert result.termination == "preflight_failed"

    def test_context_budget_mismatch(self):
        result = WorkerResult(
            task_id="t-012",
            correlation_id="corr-012",
            profile_alias="local2.vllm.qwen38b",
            model_handle="nvidia/Qwen3-8B-FP4",
            termination=Termination.CONTEXT_BUDGET_MISMATCH.value,
            total_turns=0,
            total_tool_calls=0,
            total_wall_clock_ms=30,
            messages_array_tokens_final=0,
            tool_call_log=[],
            think_block_count=0,
            think_block_chars_total=0,
            final_answer=None,
            error="governance=32768, runtime=16384",
        )
        assert result.final_answer is None
        assert result.termination == "context_budget_mismatch"


# ============================================================================
# Termination enum completeness
# ============================================================================


class TestTerminationEnum:
    """All termination reasons from WP 3.1 §3.7 are present."""

    def test_all_terminations_exist(self):
        expected = {
            "final_answer", "max_turns", "context_limit", "stagnation",
            "llm_error", "preflight_failed", "context_budget_mismatch",
            "finish_length", "write_limit_exceeded",
        }
        actual = {t.value for t in Termination}
        assert actual == expected


# ============================================================================
# GovernanceBundle + WorkerTaskRequest
# ============================================================================


class TestGovernanceBundle:
    """Governance bundle carries profile + permissions + limits."""

    def test_bundle_fields(self):
        bundle = _sample_bundle()
        assert bundle.profile.profile_alias == "local2.vllm.qwen38b"
        assert bundle.profile.model_handle == "nvidia/Qwen3-8B-FP4"
        assert "access_list" in bundle.permissions.allowed_tools
        assert "access_write" in bundle.permissions.denied_tools
        assert bundle.limits.max_turns == 15
        assert bundle.limits.max_single_tool_result_chars == 12000

    def test_capabilities_present(self):
        bundle = _sample_bundle()
        assert "worker" in bundle.profile.capabilities


class TestWorkerTaskRequest:
    """WorkerTaskRequest is the S5 /run input contract."""

    def test_explicit_correlation_id(self):
        req = _sample_request()
        assert req.correlation_id == "corr-test-001"

    def test_auto_generated_correlation_id(self):
        req = WorkerTaskRequest(
            task="test",
            profile_alias="local2.vllm.qwen38b",
            model_handle="nvidia/Qwen3-8B-FP4",
            governance_bundle=_sample_bundle(),
        )
        assert req.correlation_id.startswith("corr-")
        assert len(req.correlation_id) > 5

    def test_default_bootstrap(self):
        req = _sample_request()
        assert req.bootstrap.system_prompt is not None
        assert req.bootstrap.tool_descriptions is None
        assert req.bootstrap.pre_task_context is None

    def test_request_frozen(self):
        req = _sample_request()
        with pytest.raises(AttributeError):
            req.task = "changed"


# ============================================================================
# make_worker_result factory
# ============================================================================


class TestMakeWorkerResult:
    """Factory function computes wall_clock_ms from start_time."""

    def test_factory_produces_valid_result(self):
        req = _sample_request()
        start = time.time() - 1.5  # 1.5 seconds ago
        result = make_worker_result(
            request=req,
            task_id="t-100",
            termination=Termination.FINAL_ANSWER,
            total_turns=3,
            total_tool_calls=5,
            start_time=start,
            messages_tokens=2000,
            tool_call_log=[{"turn": 1, "tool": "access_list"}],
            final_answer="The answer is 42.",
        )
        assert result.task_id == "t-100"
        assert result.correlation_id == "corr-test-001"
        assert result.profile_alias == "local2.vllm.qwen38b"
        assert result.model_handle == "nvidia/Qwen3-8B-FP4"
        assert result.termination == "final_answer"
        assert result.total_turns == 3
        assert result.total_tool_calls == 5
        assert result.total_wall_clock_ms >= 1400  # at least 1.4s
        assert result.final_answer == "The answer is 42."
        assert result.error is None
