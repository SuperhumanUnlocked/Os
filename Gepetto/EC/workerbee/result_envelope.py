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
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Data contracts for S5 Worker Bee: ToolResultEnvelope (with AD-3.3
#   pipeline fields), WorkerResult, WorkerTaskRequest, GovernanceBundle,
#   and error taxonomy. All domain types are frozen dataclasses.
#   BL-032 AP-c1b: ProfileInfo migrated to profile_alias-based schema
#   (11 fields). WorkerTaskRequest and WorkerResult now use
#   profile_alias + model_handle instead of model_id.
# DocID: "wb-resultenv-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""
Result Envelope and Error Types (WP 3.1 §3.2, §3.7, §3.8; BL-032 AP-c1b)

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
  - Identity: profile_alias = primary identifier (S0 Registry lookup key);
    model_handle = OpenAI /v1 'model' field (HF-style handle).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


# ============================================================================
# Termination Reasons (WP 3.1 §3.7)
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


# ============================================================================
# Error Types (WP 3.1 §3.8)
# ============================================================================


class ToolErrorType(str, Enum):
    """Error types for tool execution failures."""
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_JSON = "invalid_json"
    TOOL_HTTP_ERROR = "tool_http_error"
    TOOL_TIMEOUT = "tool_timeout"
    WRITE_APPROVAL_TIMEOUT = "write_approval_timeout"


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


# ============================================================================
# Tool Result Envelope (WP 3.1 §3.2)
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
    status: str                          # "success" or "error"
    trace_ref: str                       # e.g. "toolcall-0042"

    # --- Success fields ---
    data: str | None = None              # Tool result payload (post-processing)
    processing_stage: str | None = None  # ProcessingStage value
    original_chars: int | None = None    # Char count before processing
    delivered_chars: int | None = None   # Char count after processing

    # --- Reserved Phase 3.x (schema-present, value=None in Phase 1) ---
    source_stage: str | None = None
    compression_method: str | None = None
    compression_model: str | None = None

    # --- Error fields ---
    error_type: str | None = None        # ToolErrorType value
    message: str | None = None           # Human-readable description
    retryable: bool | None = None        # Guides loop: retry or pass to LLM


def make_success_envelope(
    trace_ref: str,
    data: str,
    original_chars: int,
    truncated: bool,
    max_chars: int,
) -> ToolResultEnvelope:
    """Create a success envelope, applying truncation if needed."""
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
    )


def make_error_envelope(
    trace_ref: str,
    error_type: str,
    message: str,
    retryable: bool,
) -> ToolResultEnvelope:
    """Create an error envelope for a failed tool call."""
    return ToolResultEnvelope(
        status="error",
        trace_ref=trace_ref,
        error_type=error_type,
        message=message,
        retryable=retryable,
    )


# ============================================================================
# Governance Bundle (AD-3.6 — inline from M2)
# BL-032 AP-c1b: ProfileInfo rewritten for profile_alias-based schema
# ============================================================================


@dataclass(frozen=True)
class ProfileInfo:
    """
    Model profile from governance (M2 via S0 Registry).

    BL-032 AP-c1b schema (Concept §3.4):
      - profile_alias: primary identifier (S0 lookup key)
      - model_handle: OpenAI /v1 'model' field (HF-style handle)
      - selected_context_limit: active value, must be in context_allowed
      - context_allowed: whitelist from profile; used by S5 preflight
        (defense-in-depth Enum check + cross-check against cli_flags)
    """
    profile_alias: str              # Primary identifier (S0 lookup key)
    display_name: str
    runtime: str
    model_handle: str               # OpenAI 'model' field (was model_id)
    model_alias: str                # UI/audit grouping (BL-032 AP-c1b)
    device_id: str                  # Audit/debug (BL-032 AP-c1b)
    capabilities: list[str]         # ["chat", "worker"] | ["chat"]
    selected_context_limit: int     # Active value (was context_limit)
    context_allowed: list[int]      # Whitelist (defense-in-depth in preflight)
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
class GovernanceBundle:
    """
    Complete governance context passed inline from M2 to S5 (AD-3.6).
    S5 does NOT call back to M2 for this data.
    """
    profile: ProfileInfo
    permissions: Permissions
    limits: Limits


# ============================================================================
# Bootstrap Slots (WP 3.1 §3.6 — injection points for WP 3.2)
# ============================================================================


@dataclass(frozen=True)
class BootstrapSlots:
    """
    Three bootstrap slots for WP 3.2 content.
    All are dummy/None in Phase 1.
    """
    system_prompt: str = "You are a Gepetto Worker Bee."
    tool_descriptions: str | None = None
    pre_task_context: str | None = None


# ============================================================================
# Worker Task Request (S5 POST /run input)
# BL-032 AP-c1b: model_id replaced by profile_alias + model_handle
# ============================================================================


@dataclass(frozen=True)
class WorkerTaskRequest:
    """
    Incoming task request from M2 via S5 POST /run.

    BL-032 AP-c1b (Concept §3.3):
      - profile_alias: primary lookup key (S0 Registry cache)
      - model_handle: OpenAI 'model' field for vLLM calls
    Both are mandatory — no legacy model_id fallback (Concept §2.4).
    """
    task: str
    profile_alias: str
    model_handle: str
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
# Worker Result (WP 3.1 §3.7)
# BL-032 AP-c1b: model_id replaced by profile_alias + model_handle
# ============================================================================


@dataclass(frozen=True)
class WorkerResult:
    """
    Final result envelope returned by the worker loop.

    BL-032 AP-c1b (Concept §3.9):
      - profile_alias: primary identifier for audit/analytics
      - model_handle: analytics context (HF-style handle)

    termination = what happened (enum).
    error = why (diagnostic detail, free-form).
    final_answer is non-null ONLY when LLM terminated with finish_reason=stop.
    """
    task_id: str
    correlation_id: str
    profile_alias: str                     # Primary identifier (was model_id)
    model_handle: str                      # Analytics context (BL-032 AP-c1b)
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
        profile_alias=request.profile_alias,
        model_handle=request.model_handle,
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
