"""
---
Header_Standard: "V1.4"
Title: "S2 Heavy chat null-content Regression Test"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestApiHeavyChatNullContent"
FilePath: "Gepetto/EC/router/tests/test_api_heavy_chat_null_content.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Stabilizing"
Status: "Active"
Summary: >
  POST /api/heavy/chat must return 200 with an empty string when the upstream
  answers 200 with message.content = null, which is the normal shape for a
  reasoning-parser profile whose generation was cut off inside the reasoning
  block. Regression for BL-050 AP-5 WO-5-B1 (ruling F5): the handler used a
  .get default that never fires on a present-but-null key, so the typed
  response model rejected its own payload and the caller saw 502.
DocID: "bl050-apx-test-heavy-chat-null-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
  - "pip:fastapi"
---
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.router.api import heavy as heavy_module


class _Profile:
    """The fields `chat` reads off the active profile."""

    id = "vllm-qwen32b-fp4"
    endpoint = "http://spark-509a.local:8001"
    model_name = "nvidia/Qwen3-32B-NVFP4"
    max_seq_len = 40960


class _FakeRuntimeManager:
    def __init__(self) -> None:
        self._profile = _Profile()

    def get_active_profile(self):
        return self._profile

    def get_effective_max_seq_len(self):
        return 40960

    def get_status(self):
        return {"state": "READY", "activity": None}


def _upstream(content, *, finish_reason="length"):
    """One OpenAI-shaped completion, with `content` exactly as given.

    `content=None` is written by vLLM and TensorRT-LLM when a reasoning parser
    is configured and the answer never left the reasoning channel -- the key is
    present, its value is null. That distinction is the whole bug: a `.get`
    default only fires on a MISSING key.
    """
    return {
        "model": "nvidia/Qwen3-32B-NVFP4",
        "choices": [{
            "index": 0,
            "finish_reason": finish_reason,
            "message": {"role": "assistant", "content": content,
                        "reasoning_content": "...thinking..."},
        }],
        "usage": {"prompt_tokens": 15, "completion_tokens": 96,
                  "total_tokens": 111},
    }


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self):
        return self._payload


class _FakeAsyncClient:
    """Minimal stand-in for httpx2.AsyncClient used as an async CM."""

    def __init__(self, payload, **_kwargs):
        self._payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None):
        return _FakeResponse(self._payload)


def _post_chat(monkeypatch, upstream_payload):
    heavy_module.set_runtime_manager(_FakeRuntimeManager())
    monkeypatch.setattr(
        heavy_module.httpx2, "AsyncClient",
        lambda **kwargs: _FakeAsyncClient(upstream_payload),
    )
    app = FastAPI()
    app.include_router(heavy_module.router)
    client = TestClient(app)
    return client.post(
        "/api/heavy/chat",
        json={"messages": [{"role": "user", "content": "hi"}],
              "temperature": 0.0, "max_tokens": 96},
    )


@pytest.fixture(autouse=True)
def _reset_module_di():
    heavy_module.set_runtime_manager(None)
    yield
    heavy_module.set_runtime_manager(None)


class TestNullContentIsNotAnUpstreamError:

    def test_null_content_returns_200_with_empty_string(self, monkeypatch):
        """The regression. Upstream answered 200; the caller must not see 502.

        WO-5-B1 hit this live on both qwen3 profiles: the Router logged
        `HTTP/1.1 200 OK` from the runtime and then raised
        `ValidationError: content Input should be a valid string` out of its
        own response model, which the handler's catch-all reported as
        `502 Upstream error: ValidationError`.
        """
        resp = _post_chat(monkeypatch, _upstream(None))
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["content"] == ""
        assert body["model"] == "nvidia/Qwen3-32B-NVFP4"
        assert body["tokens"]["total"] == 111

    def test_a_missing_content_key_also_returns_200(self, monkeypatch):
        """The case the old `.get` default did cover. Kept so a fix that
        swapped one shape for the other cannot pass."""
        payload = _upstream(None)
        del payload["choices"][0]["message"]["content"]
        resp = _post_chat(monkeypatch, payload)
        assert resp.status_code == 200, resp.text
        assert resp.json()["content"] == ""

    def test_real_content_is_unchanged(self, monkeypatch):
        """`or ""` must not swallow a genuine answer -- and must leave a
        falsy-but-real one alone, which for a string means only `""` itself."""
        resp = _post_chat(monkeypatch, _upstream("ACK", finish_reason="stop"))
        assert resp.status_code == 200
        assert resp.json()["content"] == "ACK"

    def test_an_upstream_non_200_is_still_a_502(self, monkeypatch):
        """The fix must not turn a real upstream failure into a success."""
        heavy_module.set_runtime_manager(_FakeRuntimeManager())

        class _Failing(_FakeAsyncClient):
            async def post(self, url, json=None):
                return _FakeResponse({"error": "boom"}, status_code=500)

        monkeypatch.setattr(
            heavy_module.httpx2, "AsyncClient", lambda **kw: _Failing(None)
        )
        app = FastAPI()
        app.include_router(heavy_module.router)
        resp = TestClient(app).post(
            "/api/heavy/chat",
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
        assert resp.status_code == 502
