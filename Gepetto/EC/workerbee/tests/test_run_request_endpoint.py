# ---
# Header_Standard: "V1.4"
# Title: "AP-5 S5 RunRequest LLM Endpoint Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.RunRequestEndpoint"
# FilePath: "Gepetto/EC/workerbee/tests/test_run_request_endpoint.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for AP-5: S5 RunRequest accepts optional llm_endpoint field.
#   Separated from M2 tests to respect AD-3.8 import boundary.
#   BL-032 AP-c1b: migrated to profile_alias + model_handle schema
#   (11-field ProfileInfoModel in governance_bundle).
# DocID: "s5-test-runreq-endpoint-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.HttpAdapter.RunRequest"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for AP-5: S5 RunRequest llm_endpoint field.

Lives in EC/workerbee/tests/ because AD-3.8 forbids M2 from importing
EC.workerbee — even in test code.
"""

from Gepetto.EC.workerbee.http_adapter import RunRequest


_MINIMAL_BUNDLE = {
    "profile": {
        "profile_alias": "test.vllm.test",
        "display_name": "Test",
        "runtime": "vllm",
        "model_handle": "test/model",
        "model_alias": "test",
        "device_id": "test",
        "capabilities": ["chat"],
        "selected_context_limit": 32768,
        "context_allowed": [32768],
        "max_tokens": 2048,
        "temperature": 0.7,
    },
    "permissions": {"allowed_tools": [], "denied_tools": []},
    "limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}


class TestRunRequestLlmEndpoint:
    """S5 RunRequest Pydantic model accepts llm_endpoint."""

    def test_default_llm_endpoint_is_none(self):
        req = RunRequest(
            task="test",
            profile_alias="test.vllm.test",
            model_handle="test/model",
            governance_bundle=_MINIMAL_BUNDLE,
        )
        assert req.llm_endpoint is None

    def test_llm_endpoint_accepted(self):
        req = RunRequest(
            task="test",
            profile_alias="test.vllm.test",
            model_handle="test/model",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint="http://192.168.50.151:8002/v1",
        )
        assert req.llm_endpoint == "http://192.168.50.151:8002/v1"

    def test_llm_endpoint_empty_string_accepted(self):
        req = RunRequest(
            task="test",
            profile_alias="test.vllm.test",
            model_handle="test/model",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint="",
        )
        assert req.llm_endpoint == ""

    def test_llm_endpoint_explicit_none(self):
        req = RunRequest(
            task="test",
            profile_alias="test.vllm.test",
            model_handle="test/model",
            governance_bundle=_MINIMAL_BUNDLE,
            llm_endpoint=None,
        )
        assert req.llm_endpoint is None
