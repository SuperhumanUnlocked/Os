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
#   never imported. Error responses are a separate shape (BL-064 AP-3), not in
#   this success union.
# Version: "0.1.0"
# DocID: "bl064-dto-execute-001"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pydantic@>=2.0,<3.0"
# ---

"""M2 UI response contract for POST /execute (discriminated success union)."""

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
    messages_array_tokens_final: int = 0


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
            )
        return cls(
            final_answer=payload.get("final_answer"),
            termination=str(payload.get("termination") or "unknown"),
            model_id=payload.get("model_id"),
            correlation_id=correlation_id,
            error=payload.get("error"),
            diagnostics=diagnostics,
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


# 200 success response: discriminated union on `kind`. Error responses are a
# separate shape (AP-3) returned via JSONResponse, not part of this union.
ExecuteResponse = Annotated[
    Union[ExecuteWorkerResultDTO, ExecuteChatResultDTO],
    Field(discriminator="kind"),
]
