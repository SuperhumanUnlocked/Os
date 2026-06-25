# ---
# Header_Standard: "V1.4"
# Title: "S5 Result Envelope and Error Types"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.ResultEnvelope"
# FilePath: "Gepetto/EC/workerbee/result_envelope.py"
# Layer: "Execution"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Data contracts for S5 Worker Bee: ToolResultEnvelope (with AD-3.3
#   pipeline fields), WorkerResult, WorkerTaskRequest, GovernanceBundle,
#   and error taxonomy. All domain types are frozen dataclasses.
# DocID: "wb-resultenv-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Result Envelope and Error Types

Data contracts:
  - ToolResultEnvelope: uniform tool result with pipeline metadata (AD-3.3)
  - WorkerResult: final result envelope returned by worker loop
  - WorkerTaskRequest: incoming task from M2 via S5 /run
  - GovernanceBundle: inline governance from M2 (AD-3.6)
  - Error taxonomy: structured categories with recovery actions

Rules:
  - All domain types are frozen (immutable after creation).
  - Reserved pipeline fields are present with value None in Phase 1.
  - A non-null final_answer means the LLM explicitly terminated with stop.
  - Safety aborts return final_answer=None + diagnostic in error field.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from Gepetto.EC.contracts.tool_failure_contract import (
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    canonical_remediation,
    _REJECTED_CLASSES,
)


# ============================================================================
# Termination Reasons
# ============================================================================


class Termination(str, Enum):
    """Why the worker loop ended."""
    FINAL_ANSWER = "final_answer"
    MAX_TURNS = "max_turns"
    CONTEXT_LIMIT = "context_limit"
    STAGNATION = "stagnation"
    LLM_ERROR = "llm_error"
    PREFLIGHT_FAILED = "preflight_failed"
    CONTEXT_BUDGET_MISMATCH = "context_budget_mismatch"
    FINISH_LENGTH = "finish_length"
    WRITE_LIMIT_EXCEEDED = "write_limit_exceeded"
    # BL-075 AP-4 — semantic loop control
    TERMINAL_DENIAL_LOOP = "terminal_denial_loop"  # budget exhausted (BL-060 fix)
    TASK_TERMINAL_DENIAL = "task_terminal_denial"  # terminal_scope=task, turn-1 stop


# ============================================================================
# Error Types
# ============================================================================


class ToolErrorType(str, Enum):
    """Error types for tool execution failures."""
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_JSON = "invalid_json"
    TOOL_HTTP_ERROR = "tool_http_error"
    TOOL_TIMEOUT = "tool_timeout"
    WRITE_APPROVAL_TIMEOUT = "write_approval_timeout"
    READ_SESSION_APPROVAL_TIMEOUT = "read_session_approval_timeout"


class WorkerErrorType(str, Enum):
    """Error types for worker-level failures."""
    PREFLIGHT_FAILED = "preflight_failed"
    CONTEXT_BUDGET_MISMATCH = "context_budget_mismatch"
    LLM_ERROR = "llm_error"
    PARSER_MISMATCH = "parser_mismatch"
    PROFILE_NOT_FOUND = "profile_not_found"
    CONTEXT_LIMIT = "context_limit"
    MAX_TURNS = "max_turns"
    STAGNATION = "stagnation"
    FINISH_LENGTH = "finish_length"


# ============================================================================
# Processing Stages (AD-3.3 Pipeline)
# ============================================================================


class ProcessingStage(str, Enum):
    """Tool result processing stage (AD-3.3)."""
    RAW = "raw"
    RAW_TRUNCATED = "raw_truncated"
    # Phase 3.x — reserved, not implemented
    COMPRESSED = "compressed"
    MEMORY_RETRIEVED = "memory_retrieved"


@dataclass(frozen=True)
class RetryPolicy:
    """Typed retry directive for a failed tool call. `reason` is free text;
    no enum until a consumer switches on it -- machine control runs on
    failure_class + terminal_scope, never on this field."""
    allowed: bool
    kind: str
    max_attempts: int | None = None
    backoff_ms: int | None = None
    reason: str | None = None


# ============================================================================
# Tool Result Envelope
# ============================================================================


@dataclass(frozen=True)
class ToolResultEnvelope:
    """
    Uniform tool result with pipeline metadata.

    Phase 1: processing_stage is raw or raw_truncated.
    Reserved fields (source_stage, compression_method, compression_model)
    are present with value None — never omitted.
    """
    # --- Always present ---
    status: str                          # "success" | "error" | "rejected"
    trace_ref: str                       # e.g. "toolcall-0042"

    # --- Success fields ---
    data: str | None = None              # Tool result payload (post-processing)
    processing_stage: str | None = None  # ProcessingStage value
    original_chars: int | None = None    # Char count before processing
    delivered_chars: int | None = None   # Char count after processing

    # --- Single-file read affordance (line metadata; distinct from the char
    #     level above. Defaults keep non-read and char-only paths unchanged) ---
    lines_returned: int | None = None    # S1: lines in this payload
    total_lines: int | None = None       # S1: lines in the whole file
    line_truncated: bool | None = None   # S1: read omitted trailing lines
    continuation_hint: str | None = None # S1 marker, or worker note if char-cut
    content_char_truncated: bool | None = None  # worker char-cut the shown text

    # --- Reserved Phase 3.x (schema-present, value=None in Phase 1) ---
    source_stage: str | None = None
    compression_method: str | None = None
    compression_model: str | None = None

    # --- Error fields ---
    error_type: str | None = None        # ToolErrorType value
    message: str | None = None           # Human-readable description

    # --- Typed failure contract (failure fields set by the decode layer) ---
    outcome: str | None = None           # Outcome value; success path set directly
    failure_class: str | None = None     # FailureClass value (None on success)
    terminal_scope: str | None = None    # TerminalScope value
    retry: RetryPolicy | None = None     # Derived from failure_class
    remediation: str | None = None       # Operator/model-facing guidance
    schema_version: str = "1.0"          # Envelope contract version

    def __post_init__(self) -> None:
        # By-construction taxonomy invariants: a task-terminal failure carries
        # no active retry, and a set outcome must match the canonical outcome
        # of a set failure_class -- contradictory envelopes are unconstructible.
        if self.terminal_scope == TerminalScope.TASK.value:
            if self.retry is not None and self.retry.allowed:
                raise ValueError(
                    "terminal_scope=task forbids an active retry policy"
                )
        if self.failure_class is not None and self.outcome is not None:
            expected = canonical_outcome(self.failure_class)
            if self.outcome != expected:
                raise ValueError(
                    f"outcome={self.outcome!r} contradicts "
                    f"failure_class={self.failure_class!r} "
                    f"(canonical {expected!r})"
                )


def make_success_envelope(
    trace_ref: str,
    data: str,
    original_chars: int,
    truncated: bool,
    max_chars: int,
    *,
    lines_returned: int | None = None,
    total_lines: int | None = None,
    line_truncated: bool | None = None,
    continuation_hint: str | None = None,
    content_char_truncated: bool | None = None,
) -> ToolResultEnvelope:
    """Create a success envelope, applying truncation if needed. The optional
    read-metadata fields are set for single-file reads (lifted from S1) and
    left None elsewhere."""
    if truncated:
        notice = (
            f"\n\n[NOTICE: Result truncated from {original_chars} "
            f"to {max_chars} chars]"
        )
        delivered = data[:max_chars] + notice
        stage = ProcessingStage.RAW_TRUNCATED.value
    else:
        delivered = data
        stage = ProcessingStage.RAW.value

    return ToolResultEnvelope(
        status="success",
        trace_ref=trace_ref,
        data=delivered,
        processing_stage=stage,
        original_chars=original_chars,
        delivered_chars=len(delivered),
        source_stage=None,
        compression_method=None,
        compression_model=None,
        outcome=Outcome.SUCCESS.value,
        lines_returned=lines_returned,
        total_lines=total_lines,
        line_truncated=line_truncated,
        continuation_hint=continuation_hint,
        content_char_truncated=content_char_truncated,
    )


def make_error_envelope(
    trace_ref: str,
    error_type: str,
    message: str,
    *,
    failure_class: str | None = None,
    outcome: str | None = None,
    terminal_scope: str | None = None,
    retry: RetryPolicy | None = None,
    remediation: str | None = None,
) -> ToolResultEnvelope:
    """Create an error envelope for a failed tool call. The typed-contract
    fields are populated by the decode layer; callers that omit them get the
    legacy shape (all None), keeping existing call sites unchanged."""
    return ToolResultEnvelope(
        status="error",
        trace_ref=trace_ref,
        error_type=error_type,
        message=message,
        failure_class=failure_class,
        outcome=outcome,
        terminal_scope=terminal_scope,
        retry=retry,
        remediation=remediation,
    )


def make_rejected_envelope(
    trace_ref: str,
    message: str,
    reason_token: str | None = None,
) -> ToolResultEnvelope:
    """Governance-decision envelope: operator/workspace rejection. Terminal at
    task scope -- loop control short-circuits to TASK_TERMINAL_DENIAL with no
    extra LLM turn. reason_token carries the reject-family failure_class
    verbatim (the poll reason IS the class string); an unknown/absent token
    falls back to the generic operator_rejected. message is the path-contextual
    event description; remediation is the canonical projection of the
    failure_class (BL-026), not the message."""
    failure_class = (
        reason_token if reason_token in _REJECTED_CLASSES
        else FailureClass.OPERATOR_REJECTED.value
    )
    return ToolResultEnvelope(
        status="rejected",
        trace_ref=trace_ref,
        message=message,
        outcome=Outcome.REJECTED.value,
        failure_class=failure_class,
        terminal_scope=TerminalScope.TASK.value,
        remediation=canonical_remediation(failure_class),
    )


# ============================================================================
# Governance Bundle (AD-3.6 — inline from M2)
# ============================================================================


@dataclass(frozen=True)
class ProfileInfo:
    """Model profile from governance (MK/M2)."""
    model_display_name: str
    runtime: str
    model_id: str
    capabilities: list[str]
    context_limit: int
    max_tokens: int
    temperature: float


@dataclass(frozen=True)
class Permissions:
    """Tool permissions from governance."""
    allowed_tools: list[str]
    denied_tools: list[str]


@dataclass(frozen=True)
class Limits:
    """Safety limits from governance."""
    max_turns: int
    max_single_tool_result_chars: int
    max_write_ops_per_task: int = 10


@dataclass(frozen=True)
class TurnDegeneration:
    """Non-semantic loop-degeneration thresholds (§3.4), fed to the
    TurnDegenerationTracker. max_identical_signature caps identical *successful*
    calls (the model hanging on the same read); max_empty_turns caps turns with
    no tool call and no answer. Error repetition is owned by the semantic
    loop-control budgets (failure_class_actions), not here -- zero overlap."""
    max_identical_signature: int = 3
    max_empty_turns: int = 2


@dataclass(frozen=True)
class LoopPolicy:
    """Governed loop-control policy, transported inline from M2 (§3.4) as one
    surface with three sections:
      - reason_map: governed override/extension of the code-level
        tool_decode._REASON_MAP base (consumed by the decode layer).
      - failure_class_actions: failure_class -> {retry, budget}; transported
        here, consumed in AP-4 (kept opaque until the consumer types it).
      - turn_degeneration: TurnDegenerationTracker thresholds.
    """
    reason_map: dict[str, str] = field(default_factory=dict)
    failure_class_actions: dict[str, Any] = field(default_factory=dict)
    turn_degeneration: TurnDegeneration = field(default_factory=TurnDegeneration)


@dataclass(frozen=True)
class GovernanceBundle:
    """
    Complete governance context passed inline from M2 to S5 (AD-3.6).
    S5 does NOT call back to M2 for this data.
    """
    profile: ProfileInfo
    permissions: Permissions
    limits: Limits
    loop_policy: LoopPolicy = field(default_factory=LoopPolicy)


# ============================================================================
# Bootstrap Slots
# ============================================================================


@dataclass(frozen=True)
class BootstrapSlots:
    """
    Three bootstrap slots for injected content.
    All are dummy/None in Phase 1.
    """
    system_prompt: str = "You are a Gepetto Worker Bee."
    tool_descriptions: str | None = None
    pre_task_context: str | None = None


# ============================================================================
# Worker Task Request (S5 POST /run input)
# ============================================================================


@dataclass(frozen=True)
class WorkerTaskRequest:
    """
    Incoming task request from M2 via S5 POST /run.
    Phase 3 minimal test contract (Appendix B.2).
    """
    task: str
    model_id: str
    governance_bundle: GovernanceBundle
    correlation_id: str = ""
    bootstrap: BootstrapSlots = field(default_factory=BootstrapSlots)

    def __post_init__(self):
        if not self.correlation_id:
            object.__setattr__(
                self, "correlation_id",
                f"corr-{uuid.uuid4().hex[:12]}"
            )


# ============================================================================
# Worker Result
# ============================================================================


@dataclass(frozen=True)
class WorkerResult:
    """
    Final result envelope returned by the worker loop.

    termination = what happened (enum).
    error = why (diagnostic detail, free-form).
    final_answer is non-null ONLY when LLM terminated with finish_reason=stop.
    """
    task_id: str
    correlation_id: str
    model_id: str
    termination: str                       # Termination enum value
    total_turns: int
    total_tool_calls: int
    total_wall_clock_ms: int
    messages_array_tokens_final: int
    tool_call_log: list[dict[str, Any]]
    think_block_count: int
    think_block_chars_total: int
    final_answer: str | None = None
    error: str | None = None
    think_blocks: list[str] | None = None  # Debug mode only


def make_worker_result(
    request: WorkerTaskRequest,
    task_id: str,
    termination: Termination,
    total_turns: int,
    total_tool_calls: int,
    start_time: float,
    messages_tokens: int,
    tool_call_log: list[dict[str, Any]],
    think_block_count: int = 0,
    think_block_chars_total: int = 0,
    final_answer: str | None = None,
    error: str | None = None,
    think_blocks: list[str] | None = None,
) -> WorkerResult:
    """Factory for WorkerResult with computed fields."""
    return WorkerResult(
        task_id=task_id,
        correlation_id=request.correlation_id,
        model_id=request.model_id,
        termination=termination.value,
        total_turns=total_turns,
        total_tool_calls=total_tool_calls,
        total_wall_clock_ms=int((time.time() - start_time) * 1000),
        messages_array_tokens_final=messages_tokens,
        tool_call_log=tool_call_log,
        think_block_count=think_block_count,
        think_block_chars_total=think_block_chars_total,
        final_answer=final_answer,
        error=error,
        think_blocks=think_blocks,
    )
