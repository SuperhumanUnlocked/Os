"""
---
Header_Standard: "V1.4"
Title: "S2 Heavy resolve-preview Endpoint Contract Test"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestApiHeavyResolvePreview"
FilePath: "Gepetto/EC/router/tests/test_api_heavy_resolve_preview.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Stabilizing"
Status: "Active"
Summary: >
  Endpoint contract test for POST /api/heavy/resolve-preview (BL-064 AP-4).
  Pins the typed HeavyResolvePreviewResponse across all three agent states
  (ok / agent_down / agent_error), all HTTP 200, disambiguated by `status`.
  Includes a pass-through guard: the two opaque Device-Agent blocks survive
  the S2 projection untouched. Only ui_schema.constraints.kv_cache_budget.allowed
  reaches the operator (as the selector's allowed list); effective_launch is
  internal data with no operator presentation.
DocID: "bl064-ap4-test-resolve-preview-001"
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
from Gepetto.EC.router.core._agent_helpers import AgentResolveResult
from Gepetto.EC.router.dtos.ui import HeavyResolvePreviewResponse

# Realistic Spark-Agent /resolve ok-payload (wire shape). S2 passes both
# third-party blocks through opaquely, so both must survive the projection
# unchanged: ui_schema feeds the UI selector, effective_launch stays internal.
_OK_PAYLOAD = {
    "validated": True,
    "errors": [],
    "warnings": [
        {"code": "CLAMPED", "field": "kv_cache_budget",
         "from": 0.95, "to": 0.85, "message": "clamped to spec limit"},
    ],
    "effective_launch": {
        "preview": {
            "profile_id": "vllm-qwen3-8b-fp4",
            "runtime": "vllm",
            "requested": {"kv_cache_budget": 0.95},
            "effective": {"kv_cache_budget": 0.85, "max_context": 32768},
            "runtime_expansion": {},
            "flags_human": ["--gpu-memory-utilization 0.85"],
            "notes": [],
        },
        "exec": {"abi_version": "argv_v1", "argv_order": [],
                 "script_name": "launch.sh", "argv": []},
    },
    "ui_schema": {
        "overridables": ["kv_cache_budget"],
        "constraints": {
            "kv_cache_budget": {"type": "numeric", "allowed": [0.8, 0.85]},
        },
    },
}


class _FakeRuntimeManager:
    """Stand-in for RuntimeManager exposing only resolve_via_agent()."""

    def __init__(self, result: AgentResolveResult) -> None:
        self._result = result

    async def resolve_via_agent(self, profile_id: str, overrides: dict) -> AgentResolveResult:
        return self._result


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(heavy_module.router)
    return app


def _post(result: AgentResolveResult):
    heavy_module.set_runtime_manager(_FakeRuntimeManager(result))
    client = TestClient(_make_app())
    return client.post(
        "/api/heavy/resolve-preview",
        json={"profile_id": "vllm-qwen3-8b-fp4", "overrides": {}},
    )


@pytest.fixture(autouse=True)
def _reset_module_di():
    heavy_module.set_runtime_manager(None)
    yield
    heavy_module.set_runtime_manager(None)


class TestResolvePreviewContract:
    """All three agent states return HTTP 200 with the typed envelope."""

    def test_ok_returns_200_typed_envelope(self):
        resp = _post(AgentResolveResult(ok=True, payload=_OK_PAYLOAD))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["validated"] is True
        assert body["agent_down"] is False
        # Field set is exactly the DTO surface.
        assert set(body.keys()) == set(HeavyResolvePreviewResponse.model_fields.keys())

    def test_ok_passes_through_third_party_blocks(self):
        """Both opaque Agent blocks survive the projection byte-for-byte."""
        resp = _post(AgentResolveResult(ok=True, payload=_OK_PAYLOAD))
        body = resp.json()
        # The sole operator-facing path: allowed values for the kv_cache_budget
        # selector. RuntimeLaunch reads nothing else out of this response.
        assert body["ui_schema"]["constraints"]["kv_cache_budget"]["allowed"] == [0.8, 0.85]
        # effective_launch travels intact for RuntimeManager's Registry/Spec
        # conformance check. It is internal data, never operator presentation.
        effective = body["effective_launch"]["preview"]["effective"]
        assert effective["kv_cache_budget"] == 0.85
        assert effective["max_context"] == 32768
        # Warning alias fields (from/to) survive untouched.
        assert body["warnings"][0]["from"] == 0.95
        assert body["warnings"][0]["to"] == 0.85

    def test_agent_down_returns_200_degraded(self):
        resp = _post(AgentResolveResult(ok=False, agent_down=True, error="connection refused"))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "agent_down"
        assert body["agent_down"] is True
        assert body["validated"] is False
        assert body["errors"][0]["code"] == "AGENT_DOWN"
        assert body["errors"][0]["message"] == "connection refused"
        assert body["effective_launch"] is None
        assert body["ui_schema"] is None

    def test_agent_error_returns_200_degraded(self):
        resp = _post(AgentResolveResult(ok=False, agent_down=False, error="Agent HTTP 500"))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "agent_error"
        assert body["agent_down"] is False
        assert body["validated"] is False
        assert body["errors"][0]["code"] == "AGENT_ERROR"
        assert body["errors"][0]["message"] == "Agent HTTP 500"
