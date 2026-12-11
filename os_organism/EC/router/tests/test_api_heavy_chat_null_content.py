from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.router.api import heavy as heavy_module


class _Profile:
    """The fields `chat` reads off the active profile."""

    id = "vllm-qwen32b-fp4"
    endpoint = "http://spark-509a.local:8001"
    model_name = "nvidia/Qwen3-32B-NVFP4"
    max_seq_len = 40960
    default_temperature = None
    default_max_tokens = None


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


class TestTemperatureResolution:
    """E-2: sent temperature > profile `default_temperature` > 0.7.

    "Sent" is read from `model_fields_set`, so an explicit 0.0 is a choice and
    not a missing value. Asserted on the body the Router actually sends to the
    runtime, not on the request model.
    """

    def _sent_temperature(self, monkeypatch, *, profile_default, body_extra):
        sent = {}

        class _Capture(_FakeAsyncClient):
            async def post(self, url, json=None):
                sent.update(json)
                return _FakeResponse(self._payload)

        manager = _FakeRuntimeManager()
        manager._profile.default_temperature = profile_default
        heavy_module.set_runtime_manager(manager)
        monkeypatch.setattr(heavy_module.httpx2, "AsyncClient",
                            lambda **kwargs: _Capture(_upstream("ok", finish_reason="stop")))
        app = FastAPI()
        app.include_router(heavy_module.router)
        resp = TestClient(app).post("/api/heavy/chat", json={
            "messages": [{"role": "user", "content": "hi"}], "max_tokens": 16, **body_extra})
        assert resp.status_code == 200, resp.text
        return sent["temperature"]

    @pytest.mark.parametrize(
        ("field", "profile_default", "body_extra", "expected"),
        [
            ("temperature", 0.3, {"temperature": 0.0}, 0.0),
            ("temperature", 0.3, {"temperature": 1.1}, 1.1),
            ("temperature", 0.3, {}, 0.3),
            ("temperature", None, {}, 0.7),
            ("max_tokens", 8192, {"max_tokens": 96}, 96),
            ("max_tokens", 8192, {"max_tokens": 16384}, 16384),
            ("max_tokens", 8192, {}, 8192),
            ("max_tokens", None, {}, 2048),
        ],
        ids=[
            "an_explicit_temperature_wins_even_zero-0.0",
            "an_explicit_temperature_wins_even_zero-1.1",
            "an_omitted_temperature_takes_the_profile_default",
            "without_a_profile_default_the_fallback_is_0_7",
            "an_explicit_max_tokens_wins_over_the_profile-96",
            "an_explicit_max_tokens_wins_over_the_profile-16384",
            "an_omitted_max_tokens_takes_the_profile_default",
            "without_a_profile_default_the_fallback_is_2048",
        ],
    )
    def test_an_explicit_temperature_wins_even_zero(
        self, monkeypatch, field, profile_default, body_extra, expected,
    ):
        if field == "temperature":
            sent_value = self._sent_temperature(
                monkeypatch, profile_default=profile_default, body_extra=body_extra)
        else:
            sent, _ = TestMaxTokensResolution()._send(
                monkeypatch, profile_default=profile_default, body_extra=body_extra)
            sent_value = sent["max_tokens"]
        assert sent_value == expected


class TestMaxTokensResolution:
    """BL-157 AP-4-pre, the E-2 rule for the output budget: sent `max_tokens` >
    profile `default_max_tokens` > 2048. Asserted on the body sent to the runtime."""

    def _send(self, monkeypatch, *, profile_default, body_extra, messages=None, max_seq=40960):
        sent = {}

        class _Capture(_FakeAsyncClient):
            async def post(self, url, json=None):
                sent.update(json)
                return _FakeResponse(self._payload)

        manager = _FakeRuntimeManager()
        manager._profile.default_max_tokens = profile_default
        manager.get_effective_max_seq_len = lambda: max_seq
        heavy_module.set_runtime_manager(manager)
        monkeypatch.setattr(heavy_module.httpx2, "AsyncClient",
                            lambda **kwargs: _Capture(_upstream("ok", finish_reason="stop")))
        app = FastAPI()
        app.include_router(heavy_module.router)
        resp = TestClient(app).post("/api/heavy/chat", json={
            "messages": messages or [{"role": "user", "content": "hi"}], **body_extra})
        assert resp.status_code == 200, resp.text
        return sent, resp.json()

    def test_the_context_fit_cut_uses_the_resolved_default(self, monkeypatch):
        """BL-077: history is trimmed to `max_seq - max_tokens - margin`. The
        resolved profile default is that max_tokens, so an omitted value budgets
        8192 and drops history an explicit small value would have kept."""
        history = [{"role": "user", "content": "x" * 4000}, {"role": "assistant", "content": "y" * 4000},
                   {"role": "user", "content": "now"}]
        kept, kept_body = self._send(monkeypatch, profile_default=8192, body_extra={"max_tokens": 64},
                                     messages=history, max_seq=10000)
        cut, cut_body = self._send(monkeypatch, profile_default=8192, body_extra={},
                                   messages=history, max_seq=10000)
        assert (kept_body["messages_dropped"], len(kept["messages"])) == (0, 3)
        assert cut_body["context_trimmed"] is True and len(cut["messages"]) < 3
        assert cut["max_tokens"] == 8192
