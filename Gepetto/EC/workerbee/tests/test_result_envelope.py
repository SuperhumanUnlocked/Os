"""
Tests for Result Envelope and Error Types

Coverage:
  - Error envelope uniform structure
  - Success envelope with truncation + pipeline fields
  - WorkerResult frozen
  - Reserved pipeline fields present but null in Phase 1

Tests marked `tier_b` protect shape/format only; the marker is inert until the gates declare it (then they run at integration only).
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

pytestmark = pytest.mark.tier_b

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
        assert env.reduction_events is None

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


# ============================================================================
# Test #14: Reserved pipeline fields present but null in Phase 1
# ============================================================================


class TestReservedPipelineFields:
    """Reserved fields are schema-present with value None in Phase 1."""

    @pytest.mark.parametrize("make_env", [
        lambda: make_success_envelope(
            trace_ref="tc-020",
            data="ok",
            original_chars=2,
        ),
        lambda: make_success_envelope(
            trace_ref="tc-021",
            data="x" * 12000,
            original_chars=20000,
            processing_stage="raw_truncated",
        ),
        lambda: make_error_envelope(
            trace_ref="tc-022",
            error_type="unknown_tool",
            message="nope",
        ),
    ], ids=[
        "success_has_null_reserved_fields",
        "truncated_has_null_reserved_fields",
        "error_has_null_reserved_fields",
    ])
    def test_success_has_null_reserved_fields(self, make_env):
        env = make_env()
        assert env.source_stage is None
        assert env.compression_method is None
        assert env.compression_model is None


# ============================================================================
# Test #9: WorkerResult frozen (immutable)
# ============================================================================


class TestWorkerResultFrozen:
    """WorkerResult and all domain types are frozen dataclasses."""

    @pytest.mark.parametrize("make_obj,attr,value", [
        (
            lambda: WorkerResult(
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
            ),
            "final_answer",
            "modified",
        ),
        (
            lambda: make_success_envelope(
                trace_ref="tc-030",
                data="ok",
                original_chars=2,
            ),
            "data",
            "modified",
        ),
        (
            _sample_bundle,
            "limits",
            Limits(max_turns=99, max_single_tool_result_chars=1),
        ),
        (_sample_profile, "context_limit", 999),
        (_sample_request, "task", "changed"),
    ], ids=[
        "worker_result_immutable",
        "tool_result_envelope_immutable",
        "governance_bundle_immutable",
        "profile_info_immutable",
        "request_frozen",
    ])
    def test_worker_result_immutable(self, make_obj, attr, value):
        obj = make_obj()
        with pytest.raises(AttributeError):
            setattr(obj, attr, value)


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


class TestWorkerTaskRequest:
    """WorkerTaskRequest is the S5 /run input contract."""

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


@pytest.mark.parametrize("enum_cls,expected,sentinel", [
    (Outcome, {"success", "denied", "error", "rejected"}, None),
    (TerminalScope, {"none", "call", "task"}, None),
    (RetryKind, {
        "none", "immediate", "backoff", "after_operator_action",
    }, None),
    # Closed taxonomy: pinning the membership guards against silent drift.
    (FailureClass, {
        "operator_rejected",
        "client_root_changed",
        "client_root_unverifiable",
        "rejected_workspace_change",
        "ownership_violation",
        "workspace_boundary_violation",
        "capability_not_granted",  # BL-165 AP-3 (OD3)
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
        "hash_unavailable",
        "tool_timeout",
        "approval_timeout",
        "unknown",
    }, ("UNKNOWN", "unknown")),
], ids=[
    "outcome_enum_values",
    "terminal_scope_enum_values",
    "retry_kind_enum_values",
    "failure_class_closed_set",
])
def test_outcome_enum_values(enum_cls, expected, sentinel):
    assert {m.value for m in enum_cls} == expected
    if sentinel is not None:
        name, value = sentinel
        assert enum_cls[name].value == value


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


@pytest.mark.parametrize("kwargs,field,expected", [
    ({
        "status": "rejected",
        "trace_ref": "toolcall-0002",
        "outcome": Outcome.REJECTED.value,
        "failure_class": FailureClass.OPERATOR_REJECTED.value,
        "terminal_scope": TerminalScope.TASK.value,
        "retry": RetryPolicy(allowed=False, kind=RetryKind.NONE.value),
    }, "terminal_scope", "task"),
    ({
        "status": "rejected",
        "trace_ref": "toolcall-0003",
        "outcome": Outcome.REJECTED.value,
        "failure_class": FailureClass.OPERATOR_REJECTED.value,
        "terminal_scope": TerminalScope.TASK.value,
    }, "retry", None),
    ({
        "status": "error",
        "trace_ref": "toolcall-0005",
        "outcome": Outcome.DENIED.value,
        "failure_class": FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
        "terminal_scope": TerminalScope.CALL.value,
    }, "outcome", "denied"),
], ids=[
    "task_terminal_allows_inactive_retry",
    "task_terminal_allows_no_retry",
    "outcome_consistent_with_failure_class_ok",
])
def test_task_terminal_allows_inactive_retry(kwargs, field, expected):
    env = ToolResultEnvelope(**kwargs)
    if expected is None:
        assert getattr(env, field) is None
    else:
        assert getattr(env, field) == expected


def test_outcome_must_match_failure_class():
    with pytest.raises(ValueError):
        ToolResultEnvelope(
            status="error",
            trace_ref="toolcall-0004",
            outcome=Outcome.ERROR.value,  # boundary must resolve to denied
            failure_class=FailureClass.WORKSPACE_BOUNDARY_VIOLATION.value,
            terminal_scope=TerminalScope.CALL.value,
        )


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
