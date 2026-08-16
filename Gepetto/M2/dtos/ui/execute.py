# ---
# Header_Standard: "V1.4"
# Title: "M2 UI DTOs — /execute Response Contract"
# DocType: "Code"
# CodeType: "Component"
# System: "Gepetto"
# Component: "Gepetto.M2.Dtos.Ui.Execute"
# FilePath: "Gepetto/M2/dtos/ui/execute.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   UI-facing response contract for POST /execute (BL-064). Discriminated
#   success union on `kind`: ExecuteWorkerResultDTO ("worker", S5) and
#   ExecuteChatResultDTO ("chat", S2 heavy + Ollama). Worker telemetry lives
#   in an explicit WorkerDiagnosticsDTO block (display-only), separate from the
#   stable core. Projection is dict-based — S5's internal WorkerResult type is
#   never imported. Error responses use ExecuteErrorDTO (kind="error"),
#   returned via JSONResponse with the corrected HTTP status (BL-064 AP-3),
#   separate from this success union.
# Version: "0.1.0"
# DocID: "bl064-dto-execute-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic"
# ---

from __future__ import annotations

from typing import Annotated, Any, List, Literal, Mapping, Optional, Union

from pydantic import BaseModel, Field

# Upstream telemetry keys that signal a worker payload carries diagnostics.
# Presence of any of these (production WorkerResult always carries them) drives
# population of the diagnostics block; partial payloads (e.g. test stubs) omit
# them and yield diagnostics=None.
_DIAGNOSTIC_KEYS = (
    "tool_call_log",
    "think_blocks",
    "think_block_count",
    "think_block_chars_total",
    "total_turns",
    "total_tool_calls",
    "total_wall_clock_ms",
    "messages_array_tokens_final",
    "context_budget_events",
)


class WorkerDiagnosticsDTO(BaseModel):
    """Worker-loop telemetry — display-only.

    The UI renders the think-block panel, tool-call panel, and telemetry bar
    from this block. It is intentionally separated from the worker result core
    (final_answer/termination/model_id): worker internals may evolve here
    without breaking the stable contract surface UI consumers depend on.
    """

    tool_call_log: List[dict] = Field(default_factory=list)
    think_blocks: Optional[List[str]] = None
    think_block_count: int = 0
    think_block_chars_total: int = 0
    total_turns: int = 0
    total_tool_calls: int = 0
    total_wall_clock_ms: int = 0
    # The one published input-token quantity (BL-077 AP-1). Upstream this is now
    # the anchored figure -- the server's own prompt_tokens plus an estimate of
    # what was appended since -- not a whole-history local estimate. The field
    # name and meaning ("context the next call would carry") are unchanged, so
    # the UI telemetry bar keeps rendering it; only its accuracy changed.
    messages_array_tokens_final: int = 0
    # Per-turn anchor/prediction/residual observations. Diagnostic series for
    # later calibration; carries no ceiling, provenance or instance identity.
    context_budget_events: List[dict] = Field(default_factory=list)


class ExecuteWorkerResultDTO(BaseModel):
    """S5 worker result, projected at M2's layer from the upstream payload.

    The projection is dict-based: S5's internal WorkerResult dataclass is never
    imported (no cross-service type coupling). `final_answer` is None when the
    worker terminated without a stop (e.g. max turns) — that is still a served
    request (HTTP 200), distinguished by `termination`. `error` is the worker's
    own free-form diagnostic (rendered by the UI for the could-not-complete
    case); it is distinct from the transport error shape (different `kind`).
    """

    kind: Literal["worker"] = "worker"
    final_answer: Optional[str] = None
    termination: str
    model_id: Optional[str] = None
    correlation_id: str
    error: Optional[str] = None
    diagnostics: Optional[WorkerDiagnosticsDTO] = None
    # --- Completion contract (BL-130). Top level by necessity, not by taste:
    # capture filters TOP-LEVEL keys of this model_dump() only, so anything
    # nested in `diagnostics` can never be persisted for rehydrate no matter
    # what the capture tuple names. These three describe the completion itself
    # -- how much output budget was taken away, and what a length-truncated run
    # had written when it was cut -- so they belong beside termination anyway.
    budget_cut_summary: Optional[dict[str, Any]] = None
    partial_content: Optional[str] = None
    partial_tail_kind: Optional[str] = None   # "prose" | "reasoning"

    @classmethod
    def from_payload(
        cls, payload: Mapping[str, Any], correlation_id: str
    ) -> "ExecuteWorkerResultDTO":
        """Project from the S5 /run payload (dict-like), defensively.

        Missing/unknown fields are tolerated. The diagnostics block is populated
        only when the payload carries telemetry; otherwise it is None.
        """
        diagnostics = None
        if any(k in payload for k in _DIAGNOSTIC_KEYS):
            diagnostics = WorkerDiagnosticsDTO(
                tool_call_log=list(payload.get("tool_call_log") or []),
                think_blocks=payload.get("think_blocks"),
                think_block_count=payload.get("think_block_count") or 0,
                think_block_chars_total=payload.get("think_block_chars_total") or 0,
                total_turns=payload.get("total_turns") or 0,
                total_tool_calls=payload.get("total_tool_calls") or 0,
                total_wall_clock_ms=payload.get("total_wall_clock_ms") or 0,
                messages_array_tokens_final=payload.get("messages_array_tokens_final") or 0,
                context_budget_events=list(payload.get("context_budget_events") or []),
            )
        return cls(
            final_answer=payload.get("final_answer"),
            termination=str(payload.get("termination") or "unknown"),
            model_id=payload.get("model_id"),
            correlation_id=correlation_id,
            error=payload.get("error"),
            diagnostics=diagnostics,
            budget_cut_summary=payload.get("budget_cut_summary"),
            partial_content=payload.get("partial_content"),
            partial_tail_kind=payload.get("partial_tail_kind"),
        )


class ExecuteChatResultDTO(BaseModel):
    """S2 heavy-chat and Ollama result, typed from normalize_s2_response output.

    Field surface mirrors the existing normalized shape the UI already consumes
    (`content/model/runtime/tokens/correlation_id` + optional context fields);
    only the `kind` discriminator is added.
    """

    kind: Literal["chat"] = "chat"
    content: str
    model: str
    runtime: str
    tokens: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str
    context_trimmed: Optional[bool] = None
    messages_dropped: Optional[int] = None

    @classmethod
    def from_normalized(cls, normalized: Mapping[str, Any]) -> "ExecuteChatResultDTO":
        """Type the dict returned by normalize_s2_response (success case only)."""
        return cls(
            content=normalized.get("content", ""),
            model=normalized.get("model", ""),
            runtime=normalized.get("runtime", ""),
            tokens=dict(normalized.get("tokens") or {}),
            correlation_id=normalized.get("correlation_id", ""),
            context_trimmed=normalized.get("context_trimmed"),
            messages_dropped=normalized.get("messages_dropped"),
        )


# Transport-error -> HTTP status. error_category is set by the M2 forward
# helpers (execution_router) at the point the failure is caught (timeout vs.
# unreachable vs. upstream-non-200), so the status is selected from a typed
# signal rather than reconstructed by parsing the error string downstream.
# Total mapping; unknown categories fall closed to 502 (Bad Gateway).
_TRANSPORT_ERROR_STATUS = {
    "timeout": 504,         # upstream did not answer in time -> Gateway Timeout
    "unreachable": 502,     # could not reach upstream -> Bad Gateway
    "upstream_error": 502,  # upstream answered non-200 -> Bad Gateway
}


def transport_error_status(error_category: Optional[str]) -> int:
    """Map a transport error_category to its HTTP status (fail-closed 502)."""
    return _TRANSPORT_ERROR_STATUS.get(error_category or "", 502)


class ExecuteErrorDTO(BaseModel):
    """Unified /execute error contract (4xx/5xx).

    One shape for every error the endpoint returns -- handler errors
    (missing_model_id, registry_unavailable, model_not_found,
    execution_routing_failed) and transport errors (S5/S2/Ollama timeout,
    unreachable, upstream-non-200). `error` is a stable machine code, `reason`
    a human-readable string; the HTTP status conveys the category (see
    transport_error_status). EC's tool-failure taxonomy is intentionally NOT
    imported here -- different layer.
    """

    kind: Literal["error"] = "error"
    error: str
    reason: str = ""
    correlation_id: str

    @classmethod
    def from_transport(
        cls, result: Mapping[str, Any], correlation_id: str
    ) -> "ExecuteErrorDTO":
        """Build from a forward-helper error dict ({error, detail, ...}).

        `detail` maps to `reason`. correlation_id falls back to the
        handler-supplied value (the S5 forward path omits it).
        """
        return cls(
            error=str(result.get("error") or "transport_error"),
            reason=str(result.get("detail") or result.get("reason") or ""),
            correlation_id=str(result.get("correlation_id") or correlation_id),
        )


# 200 success response: discriminated union on `kind`. Error responses use
# ExecuteErrorDTO, returned via JSONResponse, and are not part of this union.
ExecuteResponse = Annotated[
    Union[ExecuteWorkerResultDTO, ExecuteChatResultDTO],
    Field(discriminator="kind"),
]


class ExecuteResultStatusDTO(BaseModel):
    """Rehydrate response for GET /ui/execute/result/{correlation_id}.

    status:
      - pending    — a run is in flight for the (client_slot, correlation_id) key
      - completed  — a captured result is available (see `result`)
      - expired    — a row exists but is past its TTL
      - unknown    — no row for the asserted slot (absent OR foreign-slot; the two
                     are indistinguishable by design — anti-IDOR)
    `result` is the captured render subset, populated ONLY when completed.
    """

    status: Literal["pending", "completed", "expired", "unknown"]
    result: Optional[dict[str, Any]] = None
    # Row creation time (UTC ISO-8601), top-level so it is available while
    # `pending` (result is null then). Lets the UI show true elapsed on a
    # rehydrated worker indicator. None when there is no row (unknown).
    created_at: Optional[str] = None
