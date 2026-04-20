# ---
# Header_Standard: "V1.4"
# Title: "M2 Dynamic LLM Endpoint Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.DynamicEndpoint"
# FilePath: "Gepetto/M2/tests/test_dynamic_endpoint.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for M2 dynamic LLM endpoint resolution (BL-032 AP-c1a).
#   _resolve_llm_endpoint is a pure function of InstanceWithProfile —
#   no Registry coupling. _get_spark_host covers ENV and runtime.json.
#   forward_to_s5 payload shape moved to test_execution_router.py.
# DocID: "m2-test-dynendpoint-002"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._resolve_llm_endpoint"
#   - "Gepetto.M2.Service._get_spark_host"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for M2 dynamic LLM endpoint resolution (BL-032 AP-c1a).

Coverage:
  - _resolve_llm_endpoint: pure function over InstanceWithProfile
      * None instance → None
      * Instance with null/empty endpoint → None
      * No Spark host override → pass-through (endpoint + /v1)
      * With GEPETTO_SPARK_HOST → host substitution, port preserved
      * TRT (port 8002) host substitution preserves port
      * Trailing slash on endpoint → normalized
      * Malformed endpoint → None (fire-and-forget)
  - _get_spark_host: ENV > runtime.json > None

forward_to_s5 payload tests (llm_endpoint inclusion) live in
test_execution_router.py::TestForwardToS5Payload — single source of truth.
"""

from unittest.mock import mock_open, patch

import pytest

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.M2.service import _get_spark_host, _resolve_llm_endpoint


# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-04-19T00:00:00Z"


def _make_instance(
    endpoint: str | None = "http://127.0.0.1:8001",
    **overrides,
) -> InstanceWithProfile:
    """Construct a minimal running Heavy InstanceWithProfile for endpoint tests.

    Only fields _resolve_llm_endpoint actually reads are meaningful; the rest
    satisfy the dataclass contract.
    """
    defaults = dict(
        profile_id=1,
        last_updated=TS,
        registered_at=TS,
        endpoint=endpoint,
        runtime_status="running",
        profile_alias="local2.vllm.qwen332b",
        profile_registered_at=TS,
        device_id="local2",
        model_alias="qwen332b",
        model_handle="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


# =====================================================================
# _resolve_llm_endpoint
# =====================================================================


class TestResolveLlmEndpoint:
    """Pure-function resolution over InstanceWithProfile (BL-032 AP-c1a §3)."""

    def test_none_instance_returns_none(self):
        assert _resolve_llm_endpoint(None) is None

    def test_instance_without_endpoint_returns_none(self):
        inst = _make_instance(endpoint=None)
        assert _resolve_llm_endpoint(inst) is None

    def test_instance_with_empty_endpoint_returns_none(self):
        inst = _make_instance(endpoint="")
        assert _resolve_llm_endpoint(inst) is None

    @patch("Gepetto.M2.service._get_spark_host", return_value=None)
    def test_without_spark_host_pass_through(self, _mock):
        """No host override → endpoint pass-through, /v1 appended."""
        inst = _make_instance(endpoint="http://127.0.0.1:8001")
        assert _resolve_llm_endpoint(inst) == "http://127.0.0.1:8001/v1"

    @patch("Gepetto.M2.service._get_spark_host", return_value="192.168.50.151")
    def test_with_spark_host_substitutes(self, _mock):
        """GEPETTO_SPARK_HOST substitutes 127.0.0.1 but preserves port."""
        inst = _make_instance(endpoint="http://127.0.0.1:8001")
        assert _resolve_llm_endpoint(inst) == "http://192.168.50.151:8001/v1"

    @patch("Gepetto.M2.service._get_spark_host", return_value="192.168.50.151")
    def test_trt_port_preserved(self, _mock):
        """TRT endpoint on port 8002 keeps its port across host substitution."""
        inst = _make_instance(endpoint="http://127.0.0.1:8002", runtime="trt")
        assert _resolve_llm_endpoint(inst) == "http://192.168.50.151:8002/v1"

    @patch("Gepetto.M2.service._get_spark_host", return_value=None)
    def test_trailing_slash_normalized(self, _mock):
        """Trailing slash on endpoint is stripped before appending /v1."""
        inst = _make_instance(endpoint="http://127.0.0.1:8001/")
        assert _resolve_llm_endpoint(inst) == "http://127.0.0.1:8001/v1"

    @patch("Gepetto.M2.service._get_spark_host", return_value="192.168.50.151")
    def test_malformed_endpoint_returns_none(self, _mock):
        """Defective endpoint → None (fire-and-forget; see service.py try/except).

        ``urlsplit`` itself is remarkably tolerant, so we drive the failure
        through a value that breaks the ``parsed._replace(netloc=...)`` path:
        a non-string port already on the endpoint would crash. Simpler path:
        patch ``urlsplit`` to raise, confirming the except-block catches.
        """
        with patch(
            "Gepetto.M2.service.urlsplit",
            side_effect=ValueError("malformed"),
        ):
            inst = _make_instance(endpoint="http://127.0.0.1:8001")
            assert _resolve_llm_endpoint(inst) is None


# =====================================================================
# _get_spark_host
# =====================================================================


class TestGetSparkHost:
    """Spark host resolution precedence: ENV > runtime.json > None."""

    def test_env_override_takes_priority(self):
        """GEPETTO_SPARK_HOST wins over any runtime.json content."""
        with patch.dict("os.environ", {"GEPETTO_SPARK_HOST": "10.0.0.1"}):
            assert _get_spark_host() == "10.0.0.1"

    def test_runtime_json_used_when_env_unset(self):
        """Without ENV, runtime.json spark.endpoint provides the host."""
        runtime_json = '{"spark": {"endpoint": "http://192.168.50.151:8000"}}'
        with patch.dict("os.environ", {}, clear=True), \
             patch("Gepetto.M2.service.Path") as MockPath:
            MockPath.return_value.parent.parent.__truediv__.return_value \
                .__truediv__.return_value.exists.return_value = True
            with patch("builtins.open", mock_open(read_data=runtime_json)):
                assert _get_spark_host() == "192.168.50.151"

    def test_no_env_no_config_returns_none(self):
        """Fresh install (no ENV, no runtime.json) → None; callers fall back."""
        with patch.dict("os.environ", {}, clear=True), \
             patch("Gepetto.M2.service.Path") as MockPath:
            # exists() returns False → runtime.json path skipped
            MockPath.return_value.parent.parent.__truediv__.return_value \
                .__truediv__.return_value.exists.return_value = False
            assert _get_spark_host() is None
