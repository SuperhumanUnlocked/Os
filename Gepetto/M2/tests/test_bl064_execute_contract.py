# ---
# Header_Standard: "V1.4"
# Title: "BL-064 /execute Response Contract — DTO projection tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl064ExecuteContract"
# FilePath: "Gepetto/M2/tests/test_bl064_execute_contract.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for the BL-064 /execute success contract: worker projection
#   (core fields vs. diagnostics block), worker-ran-but-no-answer as a success
#   shape, chat projection, discriminated-union resolution on `kind`, and the
#   AP-3 error contract (transport_error_status mapping + ExecuteErrorDTO).
#   Dict-based projection only — no S5 WorkerResult type import.
# DocID: "bl064-test-execute-contract-001"
# Visibility: "Visible"
# ---

"""Unit tests for the /execute response contract."""

from pydantic import TypeAdapter

from Gepetto.M2.dtos.ui.execute import (
    ExecuteChatResultDTO,
    ExecuteErrorDTO,
    ExecuteResponse,
    ExecuteWorkerResultDTO,
    transport_error_status,
)


class TestWorkerProjection:
    """ExecuteWorkerResultDTO.from_payload — dict-based, defensive."""

    def test_core_and_diagnostics_split(self):
        """Full worker payload projects core top-level + telemetry in diagnostics."""
        payload = {
            "task_id": "t1",
            "correlation_id": "upstream-ignored",
            "model_id": "nvidia/Qwen3-8B-NVFP4",
            "termination": "final_answer",
            "final_answer": "done",
            "total_turns": 3,
            "total_tool_calls": 2,
            "total_wall_clock_ms": 1234,
            "messages_array_tokens_final": 999,
            "tool_call_log": [{"tool_name": "read", "status": "ok"}],
            "think_block_count": 1,
            "think_block_chars_total": 50,
            "think_blocks": ["thinking"],
        }
        dto = ExecuteWorkerResultDTO.from_payload(payload, "corr-handler")

        assert dto.kind == "worker"
        assert dto.final_answer == "done"
        assert dto.termination == "final_answer"
        assert dto.model_id == "nvidia/Qwen3-8B-NVFP4"
        # correlation_id comes from the handler, not the upstream payload
        assert dto.correlation_id == "corr-handler"
        assert dto.diagnostics is not None
        assert dto.diagnostics.total_turns == 3
        assert dto.diagnostics.tool_call_log == [{"tool_name": "read", "status": "ok"}]
        assert dto.diagnostics.think_blocks == ["thinking"]

    def test_context_budget_events_reach_diagnostics(self):
        """BL-077 AP-1: the per-turn anchor/residual series must survive the
        projection — it is the input the calibration work reads."""
        payload = {
            "termination": "final_answer",
            "total_turns": 2,
            "messages_array_tokens_final": 22841,
            "context_budget_events": [
                {"turn": 1, "anchor": None, "delta_tokens": 900,
                 "predicted_input": 1210, "actual_input": 1284,
                 "residual": 74, "completion_tokens": 88},
                {"turn": 2, "anchor": 1284, "delta_tokens": 310,
                 "predicted_input": 1602, "actual_input": 1631,
                 "residual": 29, "completion_tokens": 140},
            ],
        }
        dto = ExecuteWorkerResultDTO.from_payload(payload, "corr-x")

        assert dto.diagnostics is not None
        assert len(dto.diagnostics.context_budget_events) == 2
        assert dto.diagnostics.context_budget_events[1]["anchor"] == 1284
        # One published input quantity, and it is the anchored one.
        assert dto.diagnostics.messages_array_tokens_final == 22841

    def test_context_budget_events_default_empty(self):
        """A payload without the series projects an empty list, never None."""
        dto = ExecuteWorkerResultDTO.from_payload(
            {"termination": "final_answer", "total_turns": 1}, "corr-x",
        )
        assert dto.diagnostics.context_budget_events == []

    def test_internals_not_at_top_level(self):
        """Worker internals live under diagnostics, never on the core surface."""
        payload = {
            "termination": "final_answer",
            "final_answer": "done",
            "tool_call_log": [{"tool_name": "read"}],
            "think_blocks": ["x"],
            "total_turns": 1,
        }
        dumped = ExecuteWorkerResultDTO.from_payload(payload, "c").model_dump()
        for leaked in (
            "tool_call_log",
            "think_blocks",
            "think_block_count",
            "total_turns",
            "total_tool_calls",
            "total_wall_clock_ms",
            "messages_array_tokens_final",
            "task_id",
        ):
            assert leaked not in dumped
        assert dumped["diagnostics"]["tool_call_log"] == [{"tool_name": "read"}]

    def test_no_answer_is_success_not_error(self):
        """termination != stop + final_answer None is a served 200 worker result."""
        payload = {"termination": "max_turns", "final_answer": None, "error": "hit max turns"}
        dto = ExecuteWorkerResultDTO.from_payload(payload, "corr-y")
        assert dto.kind == "worker"
        assert dto.final_answer is None
        assert dto.termination == "max_turns"
        assert dto.error == "hit max turns"

    def test_partial_payload_yields_no_diagnostics(self):
        """A payload without telemetry keys yields diagnostics=None, no crash."""
        dto = ExecuteWorkerResultDTO.from_payload({"termination": "final_answer"}, "c")
        assert dto.diagnostics is None
        assert dto.model_id is None
        assert dto.final_answer is None

    def test_missing_termination_defaults(self):
        """Defensive: a payload without termination does not crash."""
        dto = ExecuteWorkerResultDTO.from_payload({}, "c")
        assert dto.termination == "unknown"


class TestChatProjection:
    """ExecuteChatResultDTO.from_normalized — typed normalize_s2_response output."""

    def test_chat_shape(self):
        normalized = {
            "content": "hi",
            "model": "qwen2.5:32b",
            "runtime": "ollama",
            "tokens": {},
            "correlation_id": "c",
        }
        dto = ExecuteChatResultDTO.from_normalized(normalized)
        assert dto.kind == "chat"
        assert dto.content == "hi"
        assert dto.runtime == "ollama"
        assert dto.context_trimmed is None

    def test_chat_passes_optional_heavy_fields(self):
        normalized = {
            "content": "hi",
            "model": "m",
            "runtime": "vllm",
            "tokens": {"total": 10},
            "correlation_id": "c",
            "context_trimmed": True,
            "messages_dropped": 2,
        }
        dto = ExecuteChatResultDTO.from_normalized(normalized)
        assert dto.context_trimmed is True
        assert dto.messages_dropped == 2


class TestDiscriminatedUnion:
    """ExecuteResponse resolves members on the `kind` discriminator."""

    def test_union_resolves_on_kind(self):
        ta = TypeAdapter(ExecuteResponse)
        worker = ta.validate_python(
            {"kind": "worker", "termination": "final_answer", "correlation_id": "c"}
        )
        assert isinstance(worker, ExecuteWorkerResultDTO)
        chat = ta.validate_python(
            {"kind": "chat", "content": "x", "model": "m", "runtime": "ollama", "correlation_id": "c"}
        )
        assert isinstance(chat, ExecuteChatResultDTO)


class TestErrorContract:
    """ExecuteErrorDTO + transport_error_status — unified error shape & mapping."""

    def test_status_mapping_total(self):
        assert transport_error_status("timeout") == 504
        assert transport_error_status("unreachable") == 502
        assert transport_error_status("upstream_error") == 502

    def test_status_mapping_fails_closed(self):
        # Unknown / missing category -> 502, never a silent 200.
        assert transport_error_status(None) == 502
        assert transport_error_status("") == 502
        assert transport_error_status("something_new") == 502

    def test_from_transport_maps_detail_to_reason(self):
        result = {"error": "s5_timeout", "error_category": "timeout", "detail": "S5 timed out"}
        dto = ExecuteErrorDTO.from_transport(result, "corr-handler")
        assert dto.kind == "error"
        assert dto.error == "s5_timeout"
        assert dto.reason == "S5 timed out"
        # S5 forward dict carries no correlation_id -> handler value is used
        assert dto.correlation_id == "corr-handler"

    def test_from_transport_prefers_upstream_correlation_id(self):
        # S2/Ollama errors already carry correlation_id via normalize_s2_response.
        result = {
            "error": "s2_timeout", "error_category": "timeout",
            "detail": "x", "correlation_id": "corr-upstream",
        }
        dto = ExecuteErrorDTO.from_transport(result, "corr-handler")
        assert dto.correlation_id == "corr-upstream"

    def test_from_transport_defensive_on_missing_fields(self):
        dto = ExecuteErrorDTO.from_transport({}, "c")
        assert dto.error == "transport_error"
        assert dto.reason == ""
        assert dto.correlation_id == "c"
