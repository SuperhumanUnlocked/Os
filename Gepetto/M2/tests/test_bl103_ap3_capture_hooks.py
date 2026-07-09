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

"""BL-103 AP-3: execute() capture hooks + GET /ui/execute/result rehydrate."""

import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.responses import JSONResponse

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import service
from Gepetto.M2.dtos.ui.execute import ExecuteChatResultDTO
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
                runtime_status="running", runtime_profile_id="p1",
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
    await _run_worker("internal_2", "corr-w", {
        "termination": "final_answer", "final_answer": "the answer",
        "model_id": "nvidia/Qwen3-8B-NVFP4",
        "tool_call_log": [{"tool_name": "read"}], "think_blocks": ["secret"],
        "total_turns": 3, "messages_array_tokens_final": 999,
    })
    row = capture.get("internal_2", "corr-w")
    assert row.status == "completed" and row.kind == "worker"
    payload = json.loads(row.payload_json)
    assert payload["final_answer"] == "the answer"
    assert payload["model_id"] == "nvidia/Qwen3-8B-NVFP4"
    assert payload["termination"] == "final_answer"
    for forbidden in ("diagnostics", "think_blocks", "tool_call_log",
                      "tokens", "total_turns", "messages_array_tokens_final"):
        assert forbidden not in payload


async def test_chat_success_capture_no_tokens(capture):
    await _run_chat("internal_2", "corr-c", {"content": "hello", "model": "m", "tokens": {"total": 5}})
    row = capture.get("internal_2", "corr-c")
    assert row.status == "completed" and row.kind == "chat"
    payload = json.loads(row.payload_json)
    assert payload["content"] == "hello"
    assert "tokens" not in payload


async def test_ollama_success_capture(capture):
    await _run_ollama("internal_2", "corr-o", {"content": "hi", "model": "qwen2.5:32b", "tokens": {}})
    row = capture.get("internal_2", "corr-o")
    assert row.status == "completed" and row.kind == "chat"
    assert json.loads(row.payload_json)["content"] == "hi"


async def test_worker_transport_error_capture(capture):
    resp = await _run_worker("internal_2", "corr-e", {
        "error": "s5_timeout", "error_category": "timeout", "detail": "S5 timed out",
    })
    assert isinstance(resp, JSONResponse) and resp.status_code == 504   # contract unchanged
    row = capture.get("internal_2", "corr-e")
    assert row.status == "completed" and row.kind == "worker"
    assert json.loads(row.payload_json)["error"] == "s5_timeout"


async def test_exception_wrapper_captures_and_reraises(capture):
    req = ExecuteRequest(message="hi", runtime="vllm", model_id="m1",
                         correlation_id="corr-x", client_slot="internal_2")

    async def _boom(_url):
        raise RuntimeError("kaboom")

    with patch.object(service, "_get_fresh_store", return_value=_FakeRegStore()), \
         patch.object(service, "check_s5_available", _boom):
        with pytest.raises(RuntimeError):
            await execute(req)

    row = capture.get("internal_2", "corr-x")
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
        resp = await _run_ollama("internal_2", "corr-fo", {"content": "hi", "model": "m", "tokens": {}})
    assert isinstance(resp, ExecuteChatResultDTO)     # response unchanged
    assert any("arm-pending failed" in r.message for r in caplog.records)


async def test_completion_hook_fail_open(capture, monkeypatch, caplog):
    def _raise(*a, **k):
        raise RuntimeError("complete boom")

    monkeypatch.setattr(capture, "complete", _raise)
    with caplog.at_level("ERROR"):
        resp = await _run_ollama("internal_2", "corr-fc", {"content": "hi", "model": "m", "tokens": {}})
    assert isinstance(resp, ExecuteChatResultDTO)     # response unchanged
    assert any("capture failed" in r.message for r in caplog.records)


# --------------------------------------------------------------------------
# GET rehydrate — 4-status mapping + anti-IDOR indistinguishability
# --------------------------------------------------------------------------

async def test_get_pending(capture):
    capture.upsert_pending("internal_2", "corr-p")
    dto = await execute_result_status("corr-p", client_slot="internal_2")
    assert dto.status == "pending" and dto.result is None
    # BL-105: created_at is echoed top-level while pending (result is null then)
    # so the UI can render true elapsed on a rehydrated worker indicator.
    assert isinstance(dto.created_at, str) and dto.created_at


async def test_get_completed_with_payload(capture):
    capture.complete("internal_2", "corr-c", '{"content": "hi", "kind": "chat"}', kind="chat")
    dto = await execute_result_status("corr-c", client_slot="internal_2")
    assert dto.status == "completed"
    assert dto.result == {"content": "hi", "kind": "chat"}
    assert isinstance(dto.created_at, str) and dto.created_at   # BL-105: present when completed


async def test_get_expired(capture):
    past = datetime(2020, 1, 1, tzinfo=timezone.utc)   # completed long ago -> already past TTL
    capture.complete("internal_2", "corr-e", '{"content": "x"}', kind="chat", now_utc=past)
    dto = await execute_result_status("corr-e", client_slot="internal_2")
    assert dto.status == "expired" and dto.result is None


async def test_get_unknown_absent_and_foreign_are_byte_identical(capture):
    capture.complete("internal_2", "corr-real", '{"content": "x"}', kind="chat")
    absent = await execute_result_status("corr-nope", client_slot="internal_2")
    foreign = await execute_result_status("corr-real", client_slot="internal_9")
    assert absent.status == "unknown" and absent.result is None
    assert foreign.status == "unknown" and foreign.result is None
    assert absent.created_at is None                     # BL-105: no row -> no created_at
    assert absent.model_dump() == foreign.model_dump()   # anti-IDOR: indistinguishable
