"""Lives in EC/workerbee/tests/ (not M2): AD-3.8 forbids M2 importing EC.workerbee, even in tests."""

from Gepetto.EC.workerbee.http_adapter import RunRequest

_MINIMAL_BUNDLE = {
    "profile": {
        "model_display_name": "Test",
        "runtime": "vllm",
        "model_id": "test/model",
        "capabilities": ["chat"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0.7,
    },
    "permissions": {"allowed_tools": []},
    "limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}


class TestRunRequestLlmEndpoint:
    """S5 RunRequest Pydantic model accepts llm_endpoint."""

    def test_default_llm_endpoint_is_none(self):
        req = RunRequest(
            task="test",
            model_id="test",
            governance_bundle=_MINIMAL_BUNDLE,
        )
        assert req.llm_endpoint is None

    def test_llm_endpoint_accepted(self):
        req = RunRequest(
            task="test",
            model_id="test",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint="http://192.168.50.151:8002/v1",
        )
        assert req.llm_endpoint == "http://192.168.50.151:8002/v1"

    def test_llm_endpoint_empty_string_accepted(self):
        req = RunRequest(
            task="test",
            model_id="test",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint="",
        )
        assert req.llm_endpoint == ""

    def test_llm_endpoint_explicit_none(self):
        req = RunRequest(
            task="test",
            model_id="test",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint=None,
        )
        assert req.llm_endpoint is None
