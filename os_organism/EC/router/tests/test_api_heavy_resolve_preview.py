"""Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from os_organism.EC.router.api import heavy as heavy_module
from os_organism.EC.router.core import _agent_helpers
from os_organism.EC.router.core._agent_helpers import AgentResolveResult
from os_organism.EC.router.dtos.ui import HeavyResolvePreviewResponse

pytestmark = pytest.mark.tier_b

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

    @pytest.mark.parametrize(
        ("agent_down", "error", "status", "code", "blocks_are_null"),
        [
            (True, "connection refused", "agent_down", "AGENT_DOWN", True),
            (False, "Agent HTTP 500", "agent_error", "AGENT_ERROR", False),
        ],
        ids=["agent_down_returns_200_degraded", "agent_error_returns_200_degraded"],
    )
    def test_agent_down_returns_200_degraded(
        self, agent_down, error, status, code, blocks_are_null,
    ):
        resp = _post(AgentResolveResult(ok=False, agent_down=agent_down, error=error))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == status
        assert body["agent_down"] is agent_down
        assert body["validated"] is False
        assert body["errors"][0]["code"] == code
        assert body["errors"][0]["message"] == error
        if blocks_are_null:
            assert body["effective_launch"] is None
            assert body["ui_schema"] is None

    def test_spec_missing_has_its_own_code(self):
        """F157-06: the Agent's "no Spec" answer is classified, not AGENT_ERROR."""
        resp = _post(AgentResolveResult(
            ok=False, spec_missing=True,
            error="Device holds no Spec for profile: vllm-qwen3-8b-fp4",
        ))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "agent_error"
        assert body["agent_down"] is False
        assert body["validated"] is False
        assert body["errors"] == [{
            "code": "AGENT_SPEC_NOT_FOUND",
            "message": "Device holds no Spec for profile: vllm-qwen3-8b-fp4",
        }]
        assert heavy_module.AGENT_SPEC_NOT_FOUND == "AGENT_SPEC_NOT_FOUND"


# =====================================================================
# The Agent's HTTP answer -> AgentResolveResult (F157-06)
# =====================================================================

def _resolve_against(monkeypatch, status: int, body) -> AgentResolveResult:
    """Run the real `resolve_via_agent` against a scripted Agent answer.

    Only `_agent_helpers`' own view of httpx2 is swapped, for this call, so
    the rest of the Router keeps the shipped client.
    """
    def handler(request):
        assert request.url.path == "/resolve"
        return httpx2.Response(status, json=body)

    def client(*args, **kwargs):
        return httpx2.AsyncClient(*args, transport=httpx2.MockTransport(handler), **kwargs)

    monkeypatch.setattr(_agent_helpers, "httpx2", SimpleNamespace(
        AsyncClient=client, RequestError=httpx2.RequestError,
    ))
    return asyncio.run(_agent_helpers.resolve_via_agent(
        "http://agent.invalid", "vllm-qwen3-8b-fp4", {},
    ))


class TestAgentAnswerClassification:

    def test_the_agents_no_spec_answer_is_spec_missing(self, monkeypatch):
        result = _resolve_against(
            monkeypatch, 404, {"detail": "Profile not found: vllm-qwen3-8b-fp4"},
        )
        assert result.ok is False
        assert result.spec_missing is True
        assert result.agent_down is False
        assert "vllm-qwen3-8b-fp4" in result.error

    @pytest.mark.parametrize(
        ("status", "body"),
        [
            (404, {"detail": "Not Found"}),
            (500, {"detail": "Internal agent error"}),
        ],
        ids=[
            "a_404_without_that_answer_stays_a_generic_agent_error",
            "a_500_stays_a_generic_agent_error",
        ],
    )
    def test_a_404_without_that_answer_stays_a_generic_agent_error(
        self, monkeypatch, status, body,
    ):
        """An Agent with no /resolve route answers 404 "Not Found": that is not
        a missing Spec, and calling it one would send the operator to deploy."""
        result = _resolve_against(monkeypatch, status, body)
        assert (result.ok, result.spec_missing, result.agent_down) == (False, False, False)
        assert result.error == f"Agent error: HTTP {status}"

    def test_an_ok_answer_is_unchanged(self, monkeypatch):
        result = _resolve_against(monkeypatch, 200, {"validated": True})
        assert result.ok is True
        assert result.spec_missing is False
        assert result.payload == {"validated": True}
