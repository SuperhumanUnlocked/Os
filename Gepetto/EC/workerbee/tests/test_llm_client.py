from unittest.mock import MagicMock

import httpx2

from Gepetto.EC.workerbee.llm_client import LLM_REQUEST_TIMEOUT, call_llm


def _ok_response(body: dict) -> MagicMock:
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = body
    return resp


class TestCallLlmRequestShape:

    def test_builds_openai_compatible_payload(self):
        """URL is <base>/chat/completions; payload carries model/temperature/
        max_tokens/messages/tools and tool_choice=auto; timeout is the module
        constant."""
        captured: dict = {}

        def fake_post(url, **kwargs):
            captured["url"] = url
            captured["json"] = kwargs["json"]
            captured["timeout"] = kwargs["timeout"]
            return _ok_response({"choices": []})

        messages = [{"role": "user", "content": "hi"}]
        tools = [{"type": "function", "function": {"name": "access_list"}}]
        call_llm(messages, tools, "http://vllm", "model-1", 0.0, 2048, post_fn=fake_post)

        assert captured["url"] == "http://vllm/chat/completions"
        assert captured["timeout"] == LLM_REQUEST_TIMEOUT
        payload = captured["json"]
        assert payload["model"] == "model-1"
        assert payload["temperature"] == 0.0
        assert payload["max_tokens"] == 2048
        assert payload["messages"] == messages
        assert payload["tools"] == tools
        assert payload["tool_choice"] == "auto"


class TestCallLlmSuccess:

    def test_returns_data_with_wall_clock_stamp(self):
        body = {"choices": [{"message": {"content": "answer"}, "finish_reason": "stop"}]}

        def fake_post(url, **kwargs):
            return _ok_response(body)

        result = call_llm([], [], "http://vllm", "m", 0.0, 10, post_fn=fake_post)
        assert result["choices"] == body["choices"]
        assert "_wall_clock_ms" in result
        assert isinstance(result["_wall_clock_ms"], int)
        assert "error" not in result


class TestCallLlmFailures:

    def test_non_200_is_error_envelope(self):
        def fake_post(url, **kwargs):
            resp = MagicMock()
            resp.status_code = 503
            resp.text = "service unavailable"
            return resp

        result = call_llm([], [], "http://vllm", "m", 0.0, 10, post_fn=fake_post)
        assert result["error"] is True
        assert "503" in result["message"]
        assert "wall_clock_ms" in result

    def test_timeout_is_error_envelope(self):
        def fake_post(url, **kwargs):
            raise httpx2.TimeoutException("read timed out")

        result = call_llm([], [], "http://vllm", "m", 0.0, 10, post_fn=fake_post)
        assert result["error"] is True
        assert "LLM timeout" in result["message"]
        assert "wall_clock_ms" in result

    def test_transport_exception_is_error_envelope(self):
        def fake_post(url, **kwargs):
            raise RuntimeError("connection refused")

        result = call_llm([], [], "http://vllm", "m", 0.0, 10, post_fn=fake_post)
        assert result["error"] is True
        assert "connection refused" in result["message"]
        assert "wall_clock_ms" in result
