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

Data contracts for the S5 worker: ToolResultEnvelope (AD-3.3 pipeline),
WorkerResult, WorkerTaskRequest, GovernanceBundle (AD-3.6), error taxonomy.

Rules:
  - All domain types are frozen (immutable after creation).
  - Reserved pipeline fields are present with value None in Phase 1.
  - A non-null final_answer means the LLM explicitly terminated with stop.
  - Safety aborts return final_answer=None + diagnostic in error field.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from Gepetto.EC.contracts.tool_failure_contract import (
    _REJECTED_CLASSES,
    WORKER_PROJECTION,
    FailureClass,
    Outcome,
    TerminalScope,
    canonical_outcome,
    remediation_for,
)

# ============================================================================
# Termination Reasons
# ============================================================================


class Termination(str, Enum):
    FINAL_ANSWER = "final_answer"
    MAX_TURNS = "max_turns"
    CONTEXT_LIMIT = "context_limit"
    STAGNATION = "stagnation"
    LLM_ERROR = "llm_error"
    PREFLIGHT_FAILED = "preflight_failed"
    CONTEXT_BUDGET_MISMATCH = "context_budget_mismatch"
    FINISH_LENGTH = "finish_length"
    WRITE_LIMIT_EXCEEDED = "write_limit_exceeded"
    TERMINAL_DENIAL_LOOP = "terminal_denial_loop"  # budget exhausted
    TASK_TERMINAL_DENIAL = "task_terminal_denial"  # terminal_scope=task, turn-1 stop


# ============================================================================
# Error Types
# ============================================================================


class ToolErrorType(str, Enum):
    UNKNOWN_TOOL = "unknown_tool"
    INVALID_JSON = "invalid_json"
    TOOL_HTTP_ERROR = "tool_http_error"
    TOOL_TIMEOUT = "tool_timeout"
    WRITE_APPROVAL_TIMEOUT = "write_approval_timeout"
    READ_SESSION_APPROVAL_TIMEOUT = "read_session_approval_timeout"


class WorkerErrorType(str, Enum):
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
    # S1: sha256 of the file the read observed. Lifted for the same reason the
    # line metadata is -- it is the operand of the NEXT call (access_edit_range
    # takes it as base_sha256), so leaving it in the payload where a char cut
    # can eat it, or dropping it entirely, costs the model the one value it
    # cannot compute for itself (BL-084 AP-X-2).
    file_sha256: str | None = None
    # BL-128 D6: the complete reduction chain for this result, in occurrence
    # order -- the tool's own events as the producer recorded them, then the
    # Worker's, if it cut. Wire-shaped dicts. Consumed by the guidance and kept
    # for the log; never projected to the model (llm_tool_content).
    reduction_events: tuple[dict[str, Any], ...] | None = None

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
    *,
    processing_stage: str = ProcessingStage.RAW.value,
    lines_returned: int | None = None,
    total_lines: int | None = None,
    line_truncated: bool | None = None,
    continuation_hint: str | None = None,
    content_char_truncated: bool | None = None,
    file_sha256: str | None = None,
    reduction_events: tuple[dict[str, Any], ...] | None = None,
) -> ToolResultEnvelope:
    """Create a success envelope around data that is already final.

    Every budget cut happens BEFORE this call (tool_result_projection, where
    the cut is structural and recorded as a Worker reduction event), so this
    builder never cuts and never appends text into the payload; a caller that
    did cut says so through `processing_stage`. The optional read-metadata
    fields are set for single-file reads and left None elsewhere."""
    return ToolResultEnvelope(
        status="success",
        trace_ref=trace_ref,
        data=data,
        processing_stage=processing_stage,
        original_chars=original_chars,
        delivered_chars=len(data),
        source_stage=None,
        compression_method=None,
        compression_model=None,
        outcome=Outcome.SUCCESS.value,
        lines_returned=lines_returned,
        total_lines=total_lines,
        line_truncated=line_truncated,
        continuation_hint=continuation_hint,
        content_char_truncated=content_char_truncated,
        file_sha256=file_sha256,
        reduction_events=reduction_events,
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
    failure_class, not the message."""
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
        remediation=remediation_for(WORKER_PROJECTION, failure_class),
    )


# ============================================================================
# Governance Bundle (AD-3.6 — inline from M2)
# ============================================================================


@dataclass(frozen=True)
class ProfileInfo:
    model_display_name: str
    runtime: str
    model_id: str
    capabilities: list[str]
    context_limit: int
    max_tokens: int
    temperature: float
    # --- BL-077 AP-3: additive diagnostics, carried from the registry row the
    # bundle was assembled from. Nothing in the loop consumes them yet.
    # runtime_profile_id: which row this is; a diagnostics record needs to be
    #   able to name its own source.
    # runtime_context_ceiling: socket for a ceiling bound to the launched
    #   runtime (BL-052 fills it). None here is the point, not an omission.
    # runtime_running: the row may not be running -- M2 returns best-available
    #   when nothing is RUNNING. None means the caller did not state it.
    runtime_profile_id: str | None = None
    runtime_context_ceiling: int | None = None
    runtime_running: bool | None = None


@dataclass(frozen=True)
class Permissions:
    allowed_tools: list[str]


@dataclass(frozen=True)
class Limits:
    max_turns: int
    max_single_tool_result_chars: int
    max_write_ops_per_task: int = 10


@dataclass(frozen=True)
class TurnDegeneration:
    """Non-semantic loop-degeneration thresholds, fed to the
    TurnDegenerationTracker. max_identical_signature caps identical *successful*
    calls (the model hanging on the same read); max_empty_turns caps turns with
    no tool call and no answer. Error repetition is owned by the semantic
    loop-control budgets (failure_class_actions), not here -- zero overlap."""
    max_identical_signature: int = 3
    max_empty_turns: int = 2


@dataclass(frozen=True)
class LoopPolicy:
    """Governed loop-control policy, transported inline from M2 as one
    surface with three sections:
      - reason_map: governed override/extension of the code-level
        tool_decode._REASON_MAP base (consumed by the decode layer).
      - failure_class_actions: failure_class -> {retry, budget}; transported
        here, consumed later (kept opaque until the consumer types it).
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
# Context Budget (BL-077 AP-4a)
# The loop consumes ContextBudgetParams without knowing where any value came
# from. Resolution happens once, here; nothing downstream resolves a ceiling.
# ============================================================================


class CeilingProvenance(str, Enum):
    """How the effective ceiling was arrived at.

    Derived from field presence, never transmitted: a transmitted provenance
    would be a second authority, able to contradict the value it describes.

    QUALIFIED means a runtime ceiling was *measured and recorded* -- NOT that it
    belongs to the process currently serving. There is deliberately no PROVEN
    state: a state with no producer is the defect this BL repairs elsewhere.
    """
    QUALIFIED = "qualified"  # runtime_context_ceiling present
    DECLARED = "declared"    # only the governed budget was stated


class ContextBudgetError(ValueError):
    """Resolution refused: the budget is not structurally usable.

    D3 trust-only. Raised, not defaulted -- inventing a usable number out of an
    unusable one is the fabrication this BL removes.
    """


# Corridor rungs (BL-077). Only *window-dependent* values scale along this
# grid; MIN_OUTPUT is model-bound and the anchored MARGIN is error-bound, so
# neither does.
CONTEXT_CORRIDOR: tuple[int, ...] = (
    8192, 16384, 32768, 65536, 131072, 262144, 524288, 1048576,
)

# Provisional defaults -- recalibrated at BL-077 close-out.
# MIN_OUTPUT is a MEASURED floor, not a guess, and it is deliberately generous:
# PL ruling -- partial output beats refusal. A turn that returns a truncated
# answer is recoverable; one refused for want of output budget is not, and the
# INFEASIBLE branch spends the whole turn to say nothing.
DEFAULT_MIN_OUTPUT = 1024              # model-bound: does not scale
# BL-077 D9 cut this 512 -> 256 on AP-7 bench data (residual max +36 tokens
# over 20 anchored turns). Live evidence partially reverts that ruling. Two
# BL-130 smoke runs on 2026-08-15 (corr=6bcd45aa, corr=c8e52af0, reproduced)
# drifted 257 tokens at ~27.3k predicted input -- ~0.94% relative, and exactly
# ONE token past a 256 margin, so CONTEXT_BUDGET_BREACH fired. The guard failed
# closed correctly; what the runs proved is that the AP-7 bench residual does
# not bound real multi-read drift, and that 256 carries zero reserve against it.
# PL ruling 2026-08-15: restore 512 ahead of the BL-052 test campaign. Further
# tuning is decided on BL-052 campaign evidence, not here -- do not re-trim this
# to a fresh worst-case measurement without it. Anchored margin corrects the
# error in an estimate made against a server-measured anchor, so it remains
# tokenizer-independent: it does not scale with the window (see CORRIDOR).
DEFAULT_MARGIN_ANCHORED = 512          # error-bound: does not scale
DEFAULT_MARGIN_ANCHORLESS = 2048       # cold-estimate error, window-dependent
DEFAULT_FRAMING_TOKENS_PER_MESSAGE = 4  # per message: does not scale

# Measured per-rung overrides, keyed by corridor rung, each a partial mapping of
# ContextBudgetParams value names.
#
# EMPTY BY DESIGN, and it must ship empty. An empty rung is a measurement order
# for the calibration run; a pre-filled one is invented precision wearing the
# costume of data. Populate only from measurement.
#
# This table, not the global default, is where a window-dependent value belongs.
# MARGIN_ANCHORLESS is the case in point: its error is a cold estimate made
# without a server anchor, so it is model- and tokenizer-bound and its right
# value differs per rung. Tightening the GLOBAL constant to fit one measured
# model would silently mis-budget every other one. A measurement that says
# "2048 is too loose here" is an entry below, not an edit above.
CORRIDOR_OVERRIDES: dict[int, dict[str, int]] = {}


def corridor_rung(ceiling: int) -> int:
    """The corridor rung a ceiling sits on: the largest rung <= ceiling.

    A ceiling below the grid maps to the lowest rung -- the grid describes the
    windows that exist, and a smaller one is governed by the smallest of them
    rather than by nothing.
    """
    below = [rung for rung in CONTEXT_CORRIDOR if rung <= ceiling]
    return below[-1] if below else CONTEXT_CORRIDOR[0]


@dataclass(frozen=True)
class ContextBudgetParams:
    """Everything the loop needs in order to reason about context size.

    The loop reads these values and never asks where they came from: each is a
    measured corridor override for this rung if one exists, otherwise the
    default. `clamped`/`clamped_from` record that the governed budget was cut
    down to a lower runtime ceiling -- capacity was costed, availability was not.
    """
    ceiling: int
    ceiling_provenance: str
    corridor_rung: int
    min_output: int
    margin_anchored: int
    margin_anchorless: int
    framing_tokens_per_message: int
    clamped: bool = False
    clamped_from: int | None = None

    def margin(self, *, anchored: bool) -> int:
        """The margin for an anchored or anchor-less prediction. An anchor-less
        prediction re-counts the whole history locally, so it carries the larger
        error and the larger margin."""
        return self.margin_anchored if anchored else self.margin_anchorless


def _positive_int(value: Any, field_name: str) -> int:
    """D3: structurally valid and positive, or refuse."""
    # `isinstance(value, bool)` first, and it is not defensive noise: bool is a
    # subclass of int in Python, so a bare isinstance(int) check admits True --
    # which is positive, passes every downstream test, and resolves to a
    # one-token ceiling. That is a fabricated budget of exactly the shape D3
    # exists to refuse, and the failure would surface as an unservable turn far
    # from here rather than as a rejected input.
    if isinstance(value, bool) or not isinstance(value, int):
        raise ContextBudgetError(
            f"{field_name} must be an integer, got {type(value).__name__}: {value!r}"
        )
    if value <= 0:
        raise ContextBudgetError(f"{field_name} must be positive, got {value}")
    return value


def resolve_context_budget(
    context_limit: Any,
    runtime_context_ceiling: Any = None,
) -> ContextBudgetParams:
    """Resolve the effective ceiling from the two quantities and derive its
    provenance. The single ceiling resolution in the system.

    The two inputs are different facts, not two readings of one:
      - context_limit is a *governed worker budget* (M2 policy).
      - runtime_context_ceiling is a ceiling bound to the *actually launched
        runtime* (BL-052 fills it; empty on every row today).

    Provenance is derived from presence alone:
      ceiling present -> QUALIFIED, min(budget, ceiling)
      ceiling absent  -> DECLARED, the budget as stated

    A governed budget *above* a present runtime ceiling is clamped to the
    runtime ceiling, never rejected: with a safe value in hand the right cost is
    capacity, not availability. The caller raises the alarm; the clamp is
    recorded here so it cannot happen silently.

    No fallback constant exists for a missing budget. A bundle without
    context_limit is rejected by Pydantic before the loop is entered (AP-3), so
    UNKNOWN is not a state this function can be asked to represent, and it must
    not invent one.
    """
    budget = _positive_int(context_limit, "context_limit")

    clamped = False
    clamped_from: int | None = None
    if runtime_context_ceiling is None:
        ceiling = budget
        provenance = CeilingProvenance.DECLARED.value
    else:
        runtime_ceiling = _positive_int(
            runtime_context_ceiling, "runtime_context_ceiling"
        )
        ceiling = min(budget, runtime_ceiling)
        provenance = CeilingProvenance.QUALIFIED.value
        if budget > runtime_ceiling:
            clamped = True
            clamped_from = budget

    rung = corridor_rung(ceiling)
    overrides = CORRIDOR_OVERRIDES.get(rung, {})
    return ContextBudgetParams(
        ceiling=ceiling,
        ceiling_provenance=provenance,
        corridor_rung=rung,
        min_output=overrides.get("min_output", DEFAULT_MIN_OUTPUT),
        margin_anchored=overrides.get("margin_anchored", DEFAULT_MARGIN_ANCHORED),
        margin_anchorless=overrides.get(
            "margin_anchorless", DEFAULT_MARGIN_ANCHORLESS
        ),
        framing_tokens_per_message=overrides.get(
            "framing_tokens_per_message", DEFAULT_FRAMING_TOKENS_PER_MESSAGE
        ),
        clamped=clamped,
        clamped_from=clamped_from,
    )


class BudgetBranch(str, Enum):
    """Which arm of the pre-call cascade a turn took."""
    FULL = "full"              # the whole requested output budget fits
    REDUCED = "reduced"        # output clamped to what is left
    INFEASIBLE = "infeasible"  # not even MIN_OUTPUT is left -- no call is made


@dataclass(frozen=True)
class CallBudgetDecision:
    """The pre-call feasibility judgement for one turn.

    `effective_max_tokens` is None on INFEASIBLE precisely because no call is
    made: there is no output budget to state.
    """
    branch: str
    ceiling: int
    predicted_input: int
    margin: int
    available: int
    requested_max_tokens: int
    effective_max_tokens: int | None
    anchored: bool

    @property
    def feasible(self) -> bool:
        return self.branch != BudgetBranch.INFEASIBLE.value


def decide_call_budget(
    params: ContextBudgetParams,
    predicted_input: int,
    requested_max_tokens: int,
    *,
    anchored: bool,
) -> CallBudgetDecision:
    """Decide whether the next call fits, and with how much output budget.

    The runtime constraint binds input and output together -- vLLM refuses on
    ``input + max_tokens > context_length``, and a production death overshot by
    exactly one token. Output is therefore the free variable: reserving the full
    requested ``max_tokens`` unconditionally throws away capacity that is
    actually usable.

        available = ceiling - predicted_input - margin
        available >= requested_max_tokens -> FULL,       proceed unchanged
        available >= min_output           -> REDUCED,    proceed with `available`
        otherwise                         -> INFEASIBLE, no call

    Three branches and nothing else. There is no recovery arm and no retry: a
    turn that does not fit cannot be made to fit by trying again, because the
    message array only ever grows. Within MARGIN of the ceiling the judgement is
    fail-closed by construction.

    ``anchored`` selects the margin. An anchor-less prediction re-counts the
    whole history locally and carries the larger measured error, so it gets the
    larger margin; only a turn with no anchor at all is anchor-less.

    Nothing here is invented. The ceiling, the margins and the output floor all
    come from `params` as resolved in AP-4a; `predicted_input` comes from the
    anchor chain. This function computes no ceiling of its own.

    Two fields it is handed are deliberately NOT read (D1), and their absence is
    the decision rather than an oversight:

      ``params.ceiling_provenance`` -- DECLARED and QUALIFIED describe where the
        number came from, not how far it can be trusted. Branching on provenance
        would mean spending a different margin against an equally binding
        ceiling: the runtime refuses at the same token either way.
      ``runtime_running`` -- liveness is a routing question, settled before a
        turn is budgeted. A cascade that consulted it would be deciding whether
        to call at all, which is not its job, and a row that stopped serving
        mid-run would not be caught here anyway.

    The absence is asserted at source level in the AP-4b tests, so re-adding a
    read is a test failure rather than a silent policy change.
    """
    margin = params.margin(anchored=anchored)
    available = params.ceiling - predicted_input - margin

    if available >= requested_max_tokens:
        branch = BudgetBranch.FULL.value
        effective: int | None = requested_max_tokens
    elif available >= params.min_output:
        branch = BudgetBranch.REDUCED.value
        effective = available
    else:
        branch = BudgetBranch.INFEASIBLE.value
        effective = None

    return CallBudgetDecision(
        branch=branch,
        ceiling=params.ceiling,
        predicted_input=predicted_input,
        margin=margin,
        available=available,
        requested_max_tokens=requested_max_tokens,
        effective_max_tokens=effective,
        anchored=anchored,
    )


class BreachClass(str, Enum):
    """Who owns a context-budget breach that arrived despite the guard.

    The guard asserted three things when it authorised the call: the ceiling it
    used, the input it predicted, and the output budget it sent. A 400 falsifies
    at least one of them, and which one decides who is sent after it. Attributing
    every breach to the ceiling would dispatch BL-052 after a configuration
    defect when the margin may simply be too small.
    """
    CEILING_CONTRACT = "ceiling_contract_breach"    # owner: BL-052
    PREDICTION = "prediction_breach"                # owner: D9 calibration
    REQUEST_PLUMBING = "request_plumbing_breach"    # owner: this BL
    UNCLASSIFIED = "unclassified"                   # numbers unreadable


@dataclass(frozen=True)
class ContextBudgetBreach:
    """A refused call, attributed against what the guard asserted.

    `classification` is a tuple because causes are not exclusive: a ceiling that
    was wrong AND a prediction that was short is two findings for two owners,
    not a precedence contest.
    """
    classification: tuple[str, ...]
    reported_input: int | None
    reported_output: int | None
    reported_context_length: int | None

    def as_record(self) -> dict[str, Any]:
        """The diagnostic as it travels on the per-turn budget entry.

        Only the *reported* numbers and the verdict: the three asserted values
        are already on that entry (ceiling, predicted_input + margin,
        effective_max_tokens), so repeating them here would create a second
        place for them to disagree.
        """
        return {
            "classification": list(self.classification),
            "reported_input": self.reported_input,
            "reported_output": self.reported_output,
            "reported_context_length": self.reported_context_length,
        }


def classify_context_breach(
    overflow: dict[str, Any],
    decision: CallBudgetDecision,
) -> ContextBudgetBreach:
    """Attribute a context-overflow refusal to what it falsified.

    Compares the runtime's own numbers against the three things the guard
    asserted when it let the call through. Every value on both sides is either
    reported by the runtime or already held by the guard -- nothing is invented,
    and no number is derived to fill a gap.

        reported_context_length < ceiling  -> the ceiling was not the real one
        reported_input > predicted + margin -> the prediction, margin included,
                                               did not cover the true input
        reported_output != effective        -> the value sent was not the value
                                               decided

    A reported context length at or **above** the ceiling used is never a
    breach: a governed budget below the container window is legitimate and
    expected, and is in fact the normal configuration.

    An unreadable quantity simply cannot fire its rule. When no rule fires --
    because the numbers were missing, or because all three agree and the refusal
    is a genuine puzzle -- the verdict is UNCLASSIFIED rather than silence. The
    call was still refused; something is wrong and saying nothing would hide it.
    """
    reported_input = overflow.get("reported_input")
    reported_output = overflow.get("reported_output")
    reported_context_length = overflow.get("reported_context_length")

    flags: list[str] = []
    if (
        reported_context_length is not None
        and reported_context_length < decision.ceiling
    ):
        flags.append(BreachClass.CEILING_CONTRACT.value)
    if (
        reported_input is not None
        and reported_input > decision.predicted_input + decision.margin
    ):
        flags.append(BreachClass.PREDICTION.value)
    if (
        reported_output is not None
        and reported_output != decision.effective_max_tokens
    ):
        flags.append(BreachClass.REQUEST_PLUMBING.value)

    if not flags:
        flags.append(BreachClass.UNCLASSIFIED.value)

    return ContextBudgetBreach(
        classification=tuple(flags),
        reported_input=reported_input,
        reported_output=reported_output,
        reported_context_length=reported_context_length,
    )


# ============================================================================
# Bootstrap Slots
# ============================================================================


@dataclass(frozen=True)
class BootstrapSlots:
    # `tool_descriptions` was removed in BL-123 AP-3 (D10-h) -- accepted at the
    # boundary, never read by worker_loop. The tools array is projected from the
    # catalog (tool_schema.format_openai_tools), never from the bootstrap.
    system_prompt: str = "You are a Gepetto Worker Bee."
    pre_task_context: str | None = None


# ============================================================================
# Worker Task Request (S5 POST /run input)
# ============================================================================


@dataclass(frozen=True)
class WorkerTaskRequest:
    task: str
    model_id: str
    governance_bundle: GovernanceBundle
    correlation_id: str = ""
    bootstrap: BootstrapSlots = field(default_factory=BootstrapSlots)

    def __post_init__(self):
        # Correlation is required — no server-side mint. A missing id at the S5
        # boundary is a contract breach the caller must surface, not repair.
        if not self.correlation_id:
            raise ValueError("WorkerTaskRequest requires a non-empty correlation_id")


# ============================================================================
# Completion Contract (BL-130 AP-1)
#
# Two questions a caller could not answer before: was this run's output budget
# cut, and what did a length-truncated turn manage to write before the ceiling
# hit. Both are reported as diagnostics beside the termination; neither one
# promotes anything to final_answer.
# ============================================================================

# One CLOSED reasoning pair, non-greedy, newline-spanning.
#
# Deliberately NOT extract_think_block: that helper matches the FIRST pair only,
# so a fragment carrying two closed pairs would keep a stray "<think>" and get
# filed as an unterminated tail it does not have. Here every closed pair must
# go, because what is left over is precisely what the cut interrupted.
_CLOSED_THINK_PAIR = re.compile(r"<think>.*?</think>", re.DOTALL)

PARTIAL_TAIL_PROSE = "prose"
PARTIAL_TAIL_REASONING = "reasoning"


def classify_partial_tail(content: str | None) -> tuple[str | None, str | None]:
    """Describe WHERE a length-truncated turn was cut, as (partial_content, kind).

    The question is not what the payload contains but what the model was in the
    middle of writing when the ceiling hit:

      - every closed ``<think>...</think>`` pair is removed first;
      - a "<think>" surviving that removal is an unterminated reasoning block,
        so the cut landed inside reasoning -> kind="reasoning", and the fragment
        is returned RAW, markup included. Stripping the open block would mean
        guessing where the reasoning was going to end, and there is nothing in
        the text that says;
      - otherwise the cut landed in prose -> kind="prose", and the closed
        reasoning pairs stay stripped out of the fragment.

    A cut inside the opening tag itself ("...<thi") leaves no "<think>" to find
    and is therefore classified prose. That is the benign direction: a few
    characters of a broken tag surface as prose, whereas the opposite error
    would file a real partial answer under "reasoning" and hide it.

    Returns (None, None) for empty content -- no fragment, nothing to describe.
    """
    if not content:
        return None, None
    stripped = _CLOSED_THINK_PAIR.sub("", content)
    if "<think>" in stripped:
        return content, PARTIAL_TAIL_REASONING
    return stripped, PARTIAL_TAIL_PROSE


def summarize_budget_cut(
    events: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """The one output-budget cut worth reporting for a run, or None.

    Present iff at least one turn took the REDUCED branch. A ceiling clamp is
    NOT a cut here: clamping records that capacity was costed lower, while this
    summary answers "how much of the output I asked for did I not get".

    Selection when several turns were cut -- the deepest by RELATIVE reduction,
    because 400 tokens taken off 500 hurts the answer more than 400 off 4000.
    Ties fall to the largest absolute reduction, then to the first occurrence,
    so the result is total and order-stable rather than arbitrary.

    ``affected_turn_count`` counts every reduced turn, including any that could
    not be ranked -- it answers "how often", not "how deep".
    """
    reduced = [
        event for event in (events or [])
        if event.get("branch") == BudgetBranch.REDUCED.value
    ]
    rankable = [
        event for event in reduced
        if isinstance(event.get("requested_max_tokens"), int)
        and isinstance(event.get("effective_max_tokens"), int)
        and event["requested_max_tokens"] > 0
    ]
    if not rankable:
        # No cut at all, or none that can be ranked (a zero requested budget has
        # no relative reduction to speak of). Reporting a cut whose size cannot
        # be stated would be worse than reporting none.
        return None

    def _depth(item: tuple[int, dict[str, Any]]) -> tuple[float, int, int]:
        index, event = item
        absolute = event["requested_max_tokens"] - event["effective_max_tokens"]
        # -index so that max() resolves a full tie to the EARLIEST turn.
        return (absolute / event["requested_max_tokens"], absolute, -index)

    _, selected = max(enumerate(rankable), key=_depth)
    return {
        "requested_max_tokens": selected["requested_max_tokens"],
        "effective_max_tokens": selected["effective_max_tokens"],
        "affected_turn_count": len(reduced),
    }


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

    messages_array_tokens_final is the ONE published input-token quantity: the
    anchored prediction (server-measured prompt_tokens + estimate of what was
    appended since) of what the next call would cost, not a whole-history local
    estimate. It is the same arithmetic the context_budget_events series
    records, so the two can never contradict each other.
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
    # Per-turn context-budget observations (BL-077 AP-1). Diagnostic only:
    # anchor, delta, prediction, residual, completion_tokens -- no ceiling, no
    # provenance, no instance identity. Empty when no LLM call was measured.
    context_budget_events: list[dict[str, Any]] = field(default_factory=list)
    # --- Completion contract (BL-130 AP-1). All three default to absent and
    # none of them touches the final_answer invariant stated above.
    #
    # Derived, not passed: make_worker_result builds this from
    # context_budget_events, so no call site can announce a cut the series does
    # not contain. None when no turn was reduced.
    budget_cut_summary: dict[str, Any] | None = None
    # What a finish_reason=length turn had written when the ceiling hit, and
    # where it was cut. Populated on that path only. This is NOT an answer:
    # final_answer stays None there, because the model never terminated with
    # stop -- reporting the fragment is what makes the loss visible instead of
    # silently discarding it.
    partial_content: str | None = None
    partial_tail_kind: str | None = None   # PARTIAL_TAIL_PROSE | ..._REASONING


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
    context_budget_events: list[dict[str, Any]] | None = None,
    partial_content: str | None = None,
    partial_tail_kind: str | None = None,
) -> WorkerResult:
    # Copied, not aliased: the loop keeps appending to its live list after this
    # frozen result is built (retry paths), and a shared reference would let a
    # returned result mutate underneath its consumer. The summary is built from
    # the same snapshot, so the two can never disagree.
    events = list(context_budget_events or [])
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
        context_budget_events=events,
        budget_cut_summary=summarize_budget_cut(events),
        partial_content=partial_content,
        partial_tail_kind=partial_tail_kind,
    )
