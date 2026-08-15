# ---
# Header_Standard: "V1.4"
# Title: "BL-103 AP-3 execute capture hooks + rehydrate GET"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl103Ap3CaptureHooks"
# FilePath: "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Drives execute() with the result store pointed at a tmp migrated access.db
#   and pins: capture-before-return for worker/chat/ollama/5xx/exception paths
#   (render subset only — diagnostics/think_blocks/tokens absent); fail-open on
#   receipt AND completion hooks (response unchanged, ERROR logged); and the GET
#   rehydrate 4-status mapping incl. anti-IDOR byte-identical 'unknown'.
# DocID: "bl103-ap3-test-capture-hooks-001"
# Visibility: "Visible"
# ---

"""execute() capture hooks + GET /ui/execute/result rehydrate."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.responses import JSONResponse

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import service
from Gepetto.M2.dtos.ui.execute import (
    ExecuteChatResultDTO,
    ExecuteWorkerResultDTO,
    WorkerDiagnosticsDTO,
)
from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from Gepetto.M2.service import ExecuteRequest, execute, execute_result_status


class _FakeRegStore:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def list_instances_for_model(self, model_id):
        return [
            SimpleNamespace(
                model_id=model_id, runtime="vllm",
                runtime_status="RUNNING", runtime_profile_id="p1",
            )
        ]


async def _s5_online(_url):
    return True


@pytest.fixture
def capture(tmp_path, monkeypatch):
    """Result store over a fresh access.db, wired into the service via patch."""
    db = tmp_path / "access.db"
    apply_access_migrations(db)
    store = SQLiteResultStore(db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
    service.app.state.s5_base_url = "http://fake-s5:8300"
    service.app.state.s2_base_url = "http://fake-s2:8000"
    service.app.state.worker_policy = {}
    service.app.state.worker_instructions = None
    return store


async def _run_worker(slot, corr, forward_result):
    req = ExecuteRequest(message="hi", runtime="vllm", model_id="m1",
                         correlation_id=corr, client_slot=slot)
    decision = SimpleNamespace(target="s5", bundle={"profile": {}}, reason="")

    def _forward(**kw):
        return forward_result

    with patch.object(service, "_get_fresh_store", return_value=_FakeRegStore()), \
         patch.object(service, "check_s5_available", _s5_online), \
         patch.object(service, "decide_route", return_value=decision), \
         patch.object(service, "_resolve_llm_endpoint", return_value=None), \
         patch.object(service, "forward_to_s5", _forward):
        return await execute(req)


async def _run_chat(slot, corr, s2_result):
    req = ExecuteRequest(message="hi", runtime="vllm", model_id="m1",
                         correlation_id=corr, client_slot=slot)
    decision = SimpleNamespace(target="s2", bundle=None, reason="")

    async def _fwd_s2(**kw):
        return s2_result

    with patch.object(service, "_get_fresh_store", return_value=_FakeRegStore()), \
         patch.object(service, "check_s5_available", _s5_online), \
         patch.object(service, "decide_route", return_value=decision), \
         patch.object(service, "forward_to_s2", _fwd_s2):
        return await execute(req)


async def _run_ollama(slot, corr, s2_result):
    req = ExecuteRequest(message="hi", runtime="ollama", model_id="qwen2.5:32b",
                         correlation_id=corr, client_slot=slot)

    async def _fwd(**kw):
        return s2_result

    with patch.object(service, "forward_to_s2_ollama", _fwd):
        return await execute(req)


# --------------------------------------------------------------------------
# Hook coverage — capture-before-return, render subset only
# --------------------------------------------------------------------------

async def test_worker_success_capture_render_subset(capture):
    await _run_worker("internal_2", "a1111111-1111-4111-8111-111111111111", {
        "termination": "final_answer", "final_answer": "the answer",
        "model_id": "nvidia/Qwen3-8B-NVFP4",
        "tool_call_log": [{"tool_name": "read"}], "think_blocks": ["secret"],
        "total_turns": 3, "messages_array_tokens_final": 999,
    })
    row = capture.get("internal_2", "a1111111-1111-4111-8111-111111111111")
    assert row.status == "completed" and row.kind == "worker"
    payload = json.loads(row.payload_json)
    assert payload["final_answer"] == "the answer"
    assert payload["model_id"] == "nvidia/Qwen3-8B-NVFP4"
    assert payload["termination"] == "final_answer"
    for forbidden in ("diagnostics", "think_blocks", "tool_call_log",
                      "tokens", "total_turns", "messages_array_tokens_final"):
        assert forbidden not in payload


async def test_chat_success_capture_no_tokens(capture):
    await _run_chat("internal_2", "a2222222-2222-4222-8222-222222222222", {"content": "hello", "model": "m", "tokens": {"total": 5}})
    row = capture.get("internal_2", "a2222222-2222-4222-8222-222222222222")
    assert row.status == "completed" and row.kind == "chat"
    payload = json.loads(row.payload_json)
    assert payload["content"] == "hello"
    assert "tokens" not in payload


# --------------------------------------------------------------------------
# BL-130 AP-2 — the completion contract crosses the capture boundary
#
# Two layers, both mandatory: the field must be TOP-LEVEL on the DTO its path
# builds, and it must be named in _CAPTURE_KEYS. Either one alone captures
# nothing, and the failure is silent -- hence a pin per key rather than one
# lumped assertion.
# --------------------------------------------------------------------------

async def test_worker_capture_carries_budget_cut_summary(capture):
    """Pin 1/5 — the whole nested summary object survives, values intact."""
    corr = "b1111111-1111-4111-8111-111111111111"
    await _run_worker("internal_2", corr, {
        "termination": "final_answer", "final_answer": "the answer",
        "budget_cut_summary": {"requested_max_tokens": 2000,
                               "effective_max_tokens": 500,
                               "affected_turn_count": 3},
    })
    payload = json.loads(capture.get("internal_2", corr).payload_json)
    assert payload["budget_cut_summary"] == {
        "requested_max_tokens": 2000, "effective_max_tokens": 500,
        "affected_turn_count": 3,
    }


async def test_worker_capture_carries_partial_content(capture):
    """Pin 2/5 — the fragment survives byte-for-byte, not summarised."""
    corr = "b2222222-2222-4222-8222-222222222222"
    await _run_worker("internal_2", corr, {
        "termination": "finish_length", "partial_content": "the answer is 4",
        "error": "finish_reason=length (max_tokens exhausted or think-block overflow)",
    })
    payload = json.loads(capture.get("internal_2", corr).payload_json)
    assert payload["partial_content"] == "the answer is 4"
    assert payload["final_answer"] is None      # a fragment is not an answer


async def test_worker_capture_carries_partial_tail_kind(capture):
    """Pin 3/5 — without the kind the UI cannot tell reasoning from an answer."""
    corr = "b3333333-3333-4333-8333-333333333333"
    await _run_worker("internal_2", corr, {
        "termination": "finish_length", "partial_content": "<think>weighing",
        "partial_tail_kind": "reasoning",
    })
    payload = json.loads(capture.get("internal_2", corr).payload_json)
    assert payload["partial_tail_kind"] == "reasoning"


async def test_chat_capture_carries_context_trimmed(capture):
    """Pin 4/5 — the chat lane's own DTO, ExecuteChatResultDTO."""
    corr = "b4444444-4444-4444-8444-444444444444"
    await _run_chat("internal_2", corr, {
        "content": "hello", "model": "m", "tokens": {"total": 5},
        "context_trimmed": True, "messages_dropped": 7,
    })
    payload = json.loads(capture.get("internal_2", corr).payload_json)
    assert payload["context_trimmed"] is True


async def test_chat_capture_carries_messages_dropped(capture):
    """Pin 5/5 — the count, not just the flag: "trimmed" alone says nothing."""
    corr = "b5555555-5555-4555-8555-555555555555"
    await _run_chat("internal_2", corr, {
        "content": "hello", "model": "m", "tokens": {"total": 5},
        "context_trimmed": True, "messages_dropped": 7,
    })
    payload = json.loads(capture.get("internal_2", corr).payload_json)
    assert payload["messages_dropped"] == 7


async def test_all_five_survive_end_to_end_while_diagnostics_does_not(capture):
    """The full projection, both lanes: source payload -> DTO -> model_dump()
    -> capture subset -> SQLite -> back.

    The worker call carries diagnostics telemetry alongside the new fields, so
    this also proves the render-subset rule still holds where it must: the five
    cross, the telemetry does not.
    """
    worker_corr = "b6666666-6666-4666-8666-666666666666"
    await _run_worker("internal_2", worker_corr, {
        "termination": "finish_length",
        "budget_cut_summary": {"requested_max_tokens": 4000,
                               "effective_max_tokens": 1200,
                               "affected_turn_count": 2},
        "partial_content": "<think>a</think>partial answer<think>more",
        "partial_tail_kind": "reasoning",
        "error": "finish_reason=length (max_tokens exhausted or think-block overflow)",
        # Telemetry that must NOT cross, riding the same response.
        "tool_call_log": [{"tool_name": "read"}], "think_blocks": ["secret"],
        "total_turns": 5, "messages_array_tokens_final": 999,
    })
    worker = json.loads(capture.get("internal_2", worker_corr).payload_json)
    assert worker["budget_cut_summary"]["effective_max_tokens"] == 1200
    assert worker["budget_cut_summary"]["affected_turn_count"] == 2
    assert worker["partial_content"] == "<think>a</think>partial answer<think>more"
    assert worker["partial_tail_kind"] == "reasoning"
    for forbidden in ("diagnostics", "think_blocks", "tool_call_log",
                      "tokens", "total_turns", "messages_array_tokens_final"):
        assert forbidden not in worker

    chat_corr = "b7777777-7777-4777-8777-777777777777"
    await _run_chat("internal_2", chat_corr, {
        "content": "hello", "model": "m", "tokens": {"total": 5},
        "context_trimmed": True, "messages_dropped": 12,
    })
    chat = json.loads(capture.get("internal_2", chat_corr).payload_json)
    assert chat["context_trimmed"] is True
    assert chat["messages_dropped"] == 12
    assert "tokens" not in chat


def test_every_capture_key_is_top_level_on_the_dto_that_carries_it():
    """The half of the contract the tuple cannot state.

    _capture_payload reads top-level keys of model_dump(); a key that only
    exists nested inside diagnostics would be filtered out in silence. This
    asserts the five new keys are declared where the filter can see them, and
    that none of them leaked into WorkerDiagnosticsDTO instead.
    """
    worker_fields = set(ExecuteWorkerResultDTO.model_fields)
    chat_fields = set(ExecuteChatResultDTO.model_fields)
    assert {"budget_cut_summary", "partial_content",
            "partial_tail_kind"} <= worker_fields
    assert {"context_trimmed", "messages_dropped"} <= chat_fields
    assert not ({"budget_cut_summary", "partial_content", "partial_tail_kind"}
                & set(WorkerDiagnosticsDTO.model_fields))
    # Every new key is reachable on at least one capture-path DTO.
    for key in ("budget_cut_summary", "partial_content", "partial_tail_kind",
                "context_trimmed", "messages_dropped"):
        assert key in service._CAPTURE_KEYS
        assert key in (worker_fields | chat_fields)


async def test_ollama_success_capture(capture):
    await _run_ollama("internal_2", "a3333333-3333-4333-8333-333333333333", {"content": "hi", "model": "qwen2.5:32b", "tokens": {}})
    row = capture.get("internal_2", "a3333333-3333-4333-8333-333333333333")
    assert row.status == "completed" and row.kind == "chat"
    assert json.loads(row.payload_json)["content"] == "hi"


async def test_worker_transport_error_capture(capture):
    resp = await _run_worker("internal_2", "a4444444-4444-4444-8444-444444444444", {
        "error": "s5_timeout", "error_category": "timeout", "detail": "S5 timed out",
    })
    assert isinstance(resp, JSONResponse) and resp.status_code == 504   # contract unchanged
    row = capture.get("internal_2", "a4444444-4444-4444-8444-444444444444")
    assert row.status == "completed" and row.kind == "worker"
    assert json.loads(row.payload_json)["error"] == "s5_timeout"


async def test_exception_wrapper_captures_and_reraises(capture):
    req = ExecuteRequest(message="hi", runtime="vllm", model_id="m1",
                         correlation_id="a5555555-5555-4555-8555-555555555555", client_slot="internal_2")

    async def _boom(_url):
        raise RuntimeError("kaboom")

    with patch.object(service, "_get_fresh_store", return_value=_FakeRegStore()), \
         patch.object(service, "check_s5_available", _boom):
        with pytest.raises(RuntimeError):
            await execute(req)

    row = capture.get("internal_2", "a5555555-5555-4555-8555-555555555555")
    assert row is not None and row.status == "completed"
    assert json.loads(row.payload_json)["error"] == "internal_error"


# --------------------------------------------------------------------------
# Fail-open — receipt AND completion hooks never alter the response
# --------------------------------------------------------------------------

async def test_receipt_hook_fail_open(capture, monkeypatch, caplog):
    def _raise(*a, **k):
        raise RuntimeError("arm boom")

    monkeypatch.setattr(capture, "upsert_pending", _raise)
    with caplog.at_level("ERROR"):
        resp = await _run_ollama("internal_2", "a6666666-6666-4666-8666-666666666666", {"content": "hi", "model": "m", "tokens": {}})
    assert isinstance(resp, ExecuteChatResultDTO)     # response unchanged
    assert any("arm-pending failed" in r.message for r in caplog.records)


async def test_completion_hook_fail_open(capture, monkeypatch, caplog):
    def _raise(*a, **k):
        raise RuntimeError("complete boom")

    monkeypatch.setattr(capture, "complete", _raise)
    with caplog.at_level("ERROR"):
        resp = await _run_ollama("internal_2", "a7777777-7777-4777-8777-777777777777", {"content": "hi", "model": "m", "tokens": {}})
    assert isinstance(resp, ExecuteChatResultDTO)     # response unchanged
    assert any("capture failed" in r.message for r in caplog.records)


# --------------------------------------------------------------------------
# GET rehydrate — 4-status mapping + anti-IDOR indistinguishability
# --------------------------------------------------------------------------

async def test_get_pending(capture):
    capture.upsert_pending("internal_2", "a8888888-8888-4888-8888-888888888888")
    dto = await execute_result_status("a8888888-8888-4888-8888-888888888888", client_slot="internal_2")
    assert dto.status == "pending" and dto.result is None
    # created_at is echoed top-level while pending (result is null then)
    # so the UI can render true elapsed on a rehydrated worker indicator.
    assert isinstance(dto.created_at, str) and dto.created_at


async def test_get_completed_with_payload(capture):
    capture.complete("internal_2", "a2222222-2222-4222-8222-222222222222", '{"content": "hi", "kind": "chat"}', kind="chat")
    dto = await execute_result_status("a2222222-2222-4222-8222-222222222222", client_slot="internal_2")
    assert dto.status == "completed"
    assert dto.result == {"content": "hi", "kind": "chat"}
    assert isinstance(dto.created_at, str) and dto.created_at   # present when completed


async def test_get_expired(capture):
    past = datetime(2020, 1, 1, tzinfo=timezone.utc)   # completed long ago -> already past TTL
    capture.complete("internal_2", "a4444444-4444-4444-8444-444444444444", '{"content": "x"}', kind="chat", now_utc=past)
    dto = await execute_result_status("a4444444-4444-4444-8444-444444444444", client_slot="internal_2")
    assert dto.status == "expired" and dto.result is None


async def test_get_unknown_absent_and_foreign_are_byte_identical(capture):
    capture.complete("internal_2", "a9999999-9999-4999-8999-999999999999", '{"content": "x"}', kind="chat")
    absent = await execute_result_status("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", client_slot="internal_2")
    foreign = await execute_result_status("a9999999-9999-4999-8999-999999999999", client_slot="internal_9")
    assert absent.status == "unknown" and absent.result is None
    assert foreign.status == "unknown" and foreign.result is None
    assert absent.created_at is None                     # no row -> no created_at
    assert absent.model_dump() == foreign.model_dump()   # anti-IDOR: indistinguishable
