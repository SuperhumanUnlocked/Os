"""Lives in EC/workerbee/tests/ (not M2): AD-3.8 forbids M2 importing EC.workerbee, even in tests."""

import pytest

from os_organism.EC.workerbee.http_adapter import RunRequest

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

    @pytest.mark.parametrize(
        ("extra", "expected"),
        [
            ({}, None),
            ({"llm_endpoint": "http://192.168.50.151:8002/v1"}, "http://192.168.50.151:8002/v1"),
            ({"llm_endpoint": ""}, ""),
            ({"llm_endpoint": None}, None),
        ],
        ids=[
            "default_llm_endpoint_is_none",
            "llm_endpoint_accepted",
            "llm_endpoint_empty_string_accepted",
            "llm_endpoint_explicit_none",
        ],
    )
    def test_default_llm_endpoint_is_none(self, extra, expected):
        req = RunRequest(
            task="test",
            model_id="test",
            governance_bundle=_MINIMAL_BUNDLE,
            **extra,
        )
        if expected is None:
            assert req.llm_endpoint is None
        else:
            assert req.llm_endpoint == expected
