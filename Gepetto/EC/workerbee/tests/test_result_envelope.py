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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Unit tests for result envelope and error types: envelope structure,
#   pipeline fields (AD-3.3), frozen immutability, WorkerResult contract,
#   GovernanceBundle, WorkerTaskRequest, error taxonomy completeness.
# DocID: "wb-test-resultenv-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.ResultEnvelope"
# DependsOn:
#   - "pip:pytest"
# ---

"""
Tests for Result Envelope and Error Types

Coverage:
  - Error envelope uniform structure
  - Success envelope with truncation + pipeline fields
  - WorkerResult frozen
  - Reserved pipeline fields present but null in Phase 1
  - Safety abort → final_answer=null
"""

import time

import pytest

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    Outcome,
    RetryKind,
    TerminalScope,
    canonical_outcome,
    canonical_remediation,
    canonical_terminal_scope,
)
from Gepetto.EC.workerbee.result_envelope import (
    GovernanceBundle,
    Limits,
    Permissions,
    ProfileInfo,
    RetryPolicy,
    Termination,
    ToolErrorType,
    ToolResultEnvelope,
    WorkerErrorType,
    WorkerResult,
    WorkerTaskRequest,
    make_error_envelope,
    make_rejected_envelope,
    make_success_envelope,
    make_worker_result,
)

# ============================================================================
# Helpers
# ============================================================================


def _sample_profile() -> ProfileInfo:
    return ProfileInfo(
        model_display_name="Qwen3-8B-FP4",
        runtime="vllm",
        model_id="nvidia/Qwen3-8B-FP4",
        capabilities=["chat", "worker"],
        context_limit=32768,
        max_tokens=2048,
        temperature=0,
    )


def _sample_bundle() -> GovernanceBundle:
    return GovernanceBundle(
        profile=_sample_profile(),
        permissions=Permissions(
            allowed_tools=["access_list", "access_tree"],
        ),
        limits=Limits(max_turns=15, max_single_tool_result_chars=12000),
    )


def _sample_request() -> WorkerTaskRequest:
    return WorkerTaskRequest(
        task="Read M2 and explain",
        model_id="nvidia/Qwen3-8B-FP4",
        governance_bundle=_sample_bundle(),
        correlation_id="corr-test-001",
    )


# ============================================================================
# Test #4: Error envelope uniform structure
# ============================================================================


class TestErrorEnvelope:
    """Error envelopes have status + error_type + message."""

    def test_error_has_required_fields(self):
        env = make_error_envelope(
            trace_ref="tc-001",
            error_type=ToolErrorType.UNKNOWN_TOOL.value,
            message="Tool 'foo' not found",
        )
        assert env.status == "error"
        assert env.error_type == "unknown_tool"
        assert env.message == "Tool 'foo' not found"
        assert env.trace_ref == "tc-001"

    def test_error_has_no_success_fields(self):
        env = make_error_envelope(
            trace_ref="tc-002",
            error_type=ToolErrorType.TOOL_TIMEOUT.value,
            message="Timeout",
        )
        assert env.data is None
        assert env.processing_stage is None
        assert env.original_chars is None
        assert env.delivered_chars is None

    def test_all_tool_error_types_exist(self):
        expected = {"unknown_tool", "invalid_json", "tool_http_error", "tool_timeout", "write_approval_timeout", "read_session_approval_timeout"}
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
        )
        assert env.status == "success"
        assert env.data == "hello world"
        assert env.processing_stage == "raw"
        assert env.original_chars == 11
        assert env.delivered_chars == 11
        assert env.trace_ref == "tc-010"

    def test_a_cut_is_stated_by_the_caller_never_made_here(self):
        """BL-128 AP-3: the builder never cuts and never appends a
        '[NOTICE: ...]' string into the payload. The projection cuts first,
        records its Worker event, and hands over final data plus the stage."""
        env = make_success_envelope(
            trace_ref="tc-011",
            data="x" * 12000,
            original_chars=15000,
            processing_stage="raw_truncated",
            reduction_events=({"stage": "worker",
                               "reason": "worker_char_budget"},),
        )
        assert env.status == "success"
        assert env.processing_stage == "raw_truncated"
        assert env.original_chars == 15000
        assert env.delivered_chars == 12000
        assert env.data == "x" * 12000
        assert env.reduction_events[0]["reason"] == "worker_char_budget"

    def test_the_default_stage_is_raw_and_the_chain_empty(self):
        env = make_success_envelope(trace_ref="tc-012", data="ok", original_chars=2)
        assert env.processing_stage == "raw"
        assert env.reduction_events is None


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
        )
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None

    def test_truncated_has_null_reserved_fields(self):
        env = make_success_envelope(
            trace_ref="tc-021",
            data="x" * 12000,
            original_chars=20000,
            processing_stage="raw_truncated",
        )
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None

    def test_error_has_null_reserved_fields(self):
        env = make_error_envelope(
            trace_ref="tc-022",
            error_type="unknown_tool",
            message="nope",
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
            model_id="nvidia/Qwen3-8B-FP4",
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
            profile.context_limit = 999


# ============================================================================
# Test #15: Safety abort → final_answer=null
# ============================================================================


class TestSafetyAbort:
    """Safety aborts produce final_answer=None + diagnostic in error."""

    def test_stagnation_abort(self):
        result = WorkerResult(
            task_id="t-010",
            correlation_id="corr-010",
            model_id="nvidia/Qwen3-8B-FP4",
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
            model_id="nvidia/Qwen3-8B-FP4",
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
            model_id="nvidia/Qwen3-8B-FP4",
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
    """All termination reasons are present."""

    def test_all_terminations_exist(self):
        expected = {
            "final_answer", "max_turns", "context_limit", "stagnation",
            "llm_error", "preflight_failed", "context_budget_mismatch",
            "finish_length", "write_limit_exceeded",
            "terminal_denial_loop", "task_terminal_denial",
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
        assert bundle.profile.model_id == "nvidia/Qwen3-8B-FP4"
        assert "access_list" in bundle.permissions.allowed_tools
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

    def test_missing_correlation_id_is_rejected(self):
        # No server-side mint: an absent correlation is a construction-time
        # contract breach (the caller must supply the id).
        with pytest.raises(ValueError):
            WorkerTaskRequest(
                task="test",
                model_id="test_profile",
                governance_bundle=_sample_bundle(),
            )

    def test_default_bootstrap(self):
        req = _sample_request()
        assert req.bootstrap.system_prompt is not None
        # tool_descriptions removed in BL-123 AP-3 (D10-h).
        assert not hasattr(req.bootstrap, "tool_descriptions")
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
        assert result.model_id == "nvidia/Qwen3-8B-FP4"
        assert result.termination == "final_answer"
        assert result.total_turns == 3
        assert result.total_tool_calls == 5
        assert result.total_wall_clock_ms >= 1400  # at least 1.4s
        assert result.final_answer == "The answer is 42."
        assert result.error is None


# ============================================================================
# Typed Tool-Result Contract (failure taxonomy, retry, by-construction)
# ============================================================================


def test_outcome_enum_values():
    assert {o.value for o in Outcome} == {"success", "denied", "error", "rejected"}


def test_terminal_scope_enum_values():
    assert {s.value for s in TerminalScope} == {"none", "call", "task"}


def test_retry_kind_enum_values():
    assert {k.value for k in RetryKind} == {
        "none", "immediate", "backoff", "after_operator_action",
    }


def test_failure_class_closed_set():
    # Closed taxonomy: pinning the membership guards against silent drift.
    assert {fc.value for fc in FailureClass} == {
        "operator_rejected",
        "client_root_changed",
        "client_root_unverifiable",
        "rejected_workspace_change",
        "ownership_violation",
        "workspace_boundary_violation",
        "file_not_found",
        "path_not_found",
        "path_validation_error",
        "invalid_path",
        "not_a_directory",
        "is_directory",
        "not_a_file",
        "session_recently_denied",
        "unsupported_action",
        "unknown_tool",
        "invalid_json",
        "invalid_tool_args",
        "write_failed",
        "write_integrity_error",
        "s1_unavailable",
        "hub_unavailable",
        "limits_unavailable",
        "hash_unavailable",
        "tool_timeout",
        "approval_timeout",
        "unknown",
    }


def test_failure_class_has_unknown_sentinel():
    assert FailureClass.UNKNOWN.value == "unknown"


@pytest.mark.parametrize("failure_class,expected", [
    (FailureClass.OPERATOR_REJECTED, Outcome.REJECTED),
    (FailureClass.CLIENT_ROOT_CHANGED, Outcome.REJECTED),
    (FailureClass.CLIENT_ROOT_UNVERIFIABLE, Outcome.REJECTED),
    (FailureClass.REJECTED_WORKSPACE_CHANGE, Outcome.REJECTED),
    (FailureClass.WORKSPACE_BOUNDARY_VIOLATION, Outcome.DENIED),
    (FailureClass.FILE_NOT_FOUND, Outcome.ERROR),
    (FailureClass.INVALID_PATH, Outcome.ERROR),
    (FailureClass.UNKNOWN_TOOL, Outcome.ERROR),
    (FailureClass.S1_UNAVAILABLE, Outcome.ERROR),
    (FailureClass.TOOL_TIMEOUT, Outcome.ERROR),
    (FailureClass.APPROVAL_TIMEOUT, Outcome.ERROR),
    (FailureClass.UNKNOWN, Outcome.ERROR),
])
def test_canonical_outcome_projection(failure_class, expected):
    assert canonical_outcome(failure_class.value) == expected.value


def test_canonical_outcome_covers_every_failure_class():
    # No class falls through the projection undefined.
    valid = {Outcome.REJECTED.value, Outcome.DENIED.value, Outcome.ERROR.value}
    for fc in FailureClass:
        assert canonical_outcome(fc.value) in valid


def test_retry_policy_construction():
    policy = RetryPolicy(
        allowed=True,
        kind=RetryKind.BACKOFF.value,
        max_attempts=3,
        backoff_ms=500,
        reason="transient backend outage",
    )
    assert policy.allowed is True
    assert policy.kind == "backoff"
    assert policy.max_attempts == 3
    assert policy.backoff_ms == 500
    assert policy.reason == "transient backend outage"


def test_retry_policy_defaults():
    policy = RetryPolicy(allowed=False, kind=RetryKind.NONE.value)
    assert policy.max_attempts is None
    assert policy.backoff_ms is None
    assert policy.reason is None


def test_task_terminal_forbids_active_retry():
    with pytest.raises(ValueError):
        ToolResultEnvelope(
            status="rejected",
            trace_ref="toolcall-0001",
            outcome=Outcome.REJECTED.value,
            failure_class=FailureClass.OPERATOR_REJECTED.value,
            terminal_scope=TerminalScope.TASK.value,
            retry=RetryPolicy(allowed=True, kind=RetryKind.IMMEDIATE.value),
        )


def test_task_terminal_allows_inactive_retry():
    env = ToolResultEnvelope(
        status="rejected",
        trace_ref="toolcall-0002",
        outcome=Outcome.REJECTED.value,
        failure_class=FailureClass.OPERATOR_REJECTED.value,
        terminal_scope=TerminalScope.TASK.value,
        retry=RetryPolicy(allowed=False, kind=RetryKind.NONE.value),
    )
    assert env.terminal_scope == "task"


def test_task_terminal_allows_no_retry():
    env = ToolResultEnvelope(
        status="rejected",
        trace_ref="toolcall-0003",
        outcome=Outcome.REJECTED.value,
        failure_class=FailureClass.OPERATOR_REJECTED.value,
        terminal_scope=TerminalScope.TASK.value,
    )
    assert env.retry is None


def test_outcome_must_match_failure_class():
    with pytest.raises(ValueError):
        ToolResultEnvelope(
            status="error",
            trace_ref="toolcall-0004",
            outcome=Outcome.ERROR.value,  # boundary must resolve to denied
            failure_class=FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
            terminal_scope=TerminalScope.CALL.value,
        )


def test_outcome_consistent_with_failure_class_ok():
    env = ToolResultEnvelope(
        status="error",
        trace_ref="toolcall-0005",
        outcome=Outcome.DENIED.value,
        failure_class=FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
        terminal_scope=TerminalScope.CALL.value,
    )
    assert env.outcome == "denied"


def test_unset_typed_fields_skip_invariant():
    # Legacy-shaped envelope (new fields unset) constructs without raising.
    env = ToolResultEnvelope(status="error", trace_ref="toolcall-0006")
    assert env.outcome is None
    assert env.failure_class is None
    assert env.terminal_scope is None
    assert env.retry is None
    assert env.remediation is None
    assert env.schema_version == "1.0"


def test_make_success_sets_outcome():
    env = make_success_envelope(
        trace_ref="toolcall-0007",
        data="hello",
        original_chars=5,
    )
    assert env.outcome == Outcome.SUCCESS.value
    assert env.failure_class is None


def test_make_rejected_sets_outcome():
    env = make_rejected_envelope(trace_ref="toolcall-0008", message="nope")
    assert env.status == "rejected"
    assert env.outcome == Outcome.REJECTED.value
    # A rejection is now task-terminal so loop control short-circuits it.
    assert env.terminal_scope == TerminalScope.TASK.value
    assert env.failure_class == FailureClass.OPERATOR_REJECTED.value
    # Remediation is the canonical projection of the class, not the
    # message; message stays the path-contextual event description.
    assert env.message == "nope"
    assert env.remediation == canonical_remediation(FailureClass.OPERATOR_REJECTED.value)
    assert env.remediation != env.message


def test_make_rejected_reason_token_routes_to_reject_family():
    env = make_rejected_envelope(
        trace_ref="tc-1", message="m", reason_token="client_root_changed",
    )
    assert env.failure_class == FailureClass.CLIENT_ROOT_CHANGED.value
    assert env.terminal_scope == TerminalScope.TASK.value
    assert env.outcome == Outcome.REJECTED.value


def test_make_rejected_unknown_token_falls_back_to_operator_rejected():
    env = make_rejected_envelope(trace_ref="tc-2", message="m", reason_token="not_a_reject")
    assert env.failure_class == FailureClass.OPERATOR_REJECTED.value
    assert env.terminal_scope == TerminalScope.TASK.value


def test_make_error_leaves_outcome_unset():
    # denied vs error depends on failure_class, supplied by the decode layer.
    env = make_error_envelope(
        trace_ref="toolcall-0009",
        error_type=ToolErrorType.TOOL_TIMEOUT.value,
        message="timeout",
    )
    assert env.outcome is None
    assert env.failure_class is None


def test_canonical_terminal_scope_projection():
    cases = [
        (FailureClass.OPERATOR_REJECTED, TerminalScope.TASK),
        (FailureClass.CLIENT_ROOT_UNVERIFIABLE, TerminalScope.TASK),
        (FailureClass.WORKSPACE_BOUNDARY_VIOLATION, TerminalScope.CALL),
        (FailureClass.FILE_NOT_FOUND, TerminalScope.CALL),
        (FailureClass.INVALID_PATH, TerminalScope.CALL),
        (FailureClass.UNKNOWN, TerminalScope.CALL),
        (FailureClass.S1_UNAVAILABLE, TerminalScope.NONE),
        (FailureClass.TOOL_TIMEOUT, TerminalScope.NONE),
        # Write-domain members
        (FailureClass.WRITE_FAILED, TerminalScope.CALL),
        (FailureClass.WRITE_INTEGRITY_ERROR, TerminalScope.CALL),
        (FailureClass.OWNERSHIP_VIOLATION, TerminalScope.TASK),
        # Approval timeout is task-terminal, but an error
        # outcome (not a reject) -- distinct projection path.
        (FailureClass.APPROVAL_TIMEOUT, TerminalScope.TASK),
    ]
    for fc, expected in cases:
        assert canonical_terminal_scope(fc.value) == expected.value


def test_canonical_terminal_scope_covers_every_failure_class():
    valid = {
        TerminalScope.NONE.value, TerminalScope.CALL.value, TerminalScope.TASK.value,
    }
    for fc in FailureClass:
        assert canonical_terminal_scope(fc.value) in valid


def test_canonical_outcome_write_domain_members():
    # write_failed/write_integrity_error are error/call; ownership_violation
    # is a task-terminal rejection.
    assert canonical_outcome(FailureClass.WRITE_FAILED.value) == Outcome.ERROR.value
    assert canonical_outcome(FailureClass.WRITE_INTEGRITY_ERROR.value) == Outcome.ERROR.value
    assert canonical_outcome(FailureClass.OWNERSHIP_VIOLATION.value) == Outcome.REJECTED.value
