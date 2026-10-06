"""
Tests for S0-based Execution Router

Testing coverage:
  D-1  Routing based on S0 worker_capable (the one source, F152-15)
  D-2  worker_capable + MK governance → S5
  D-3  worker_capable + no MK governance → S2 (fail closed)
  D-4  not worker_capable → S2, no running instance → error
  AD-3.7  Worker unavailable = explicit error
  AD-3.8  Thin router: no S5 imports in M2 code
  AD-3.10 Bootstrap separate from governance
  Bugfix  forward_to_s2 payload format
"""

import ast
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RUNNING_STATUS
from Gepetto.M2.flow.execution_router import (
    RoutingDecision,
    check_s5_available,
    decide_route,
    forward_to_s2,
    forward_to_s5,
)
from Gepetto.M2.service import app

# Canonical UUIDv4 for /execute bodies (the contract now hard-rejects non-canonical).
CANON = "11111111-1111-4111-8111-111111111111"


# ============================================================================
# Test Data
# ============================================================================

def _ri_worker(**overrides) -> RuntimeInstance:
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        capabilities='{}',
        runtime_status=RUNNING_STATUS,
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )
    defaults.update(overrides)
    return RuntimeInstance(**defaults)


def _ri_chat_only(**overrides) -> RuntimeInstance:
    """Ollama (worker_capable=False)."""
    defaults = dict(
        runtime_profile_id="ollama-qwen25-32b",
        model_id="qwen2.5:32b",
        runtime="ollama",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        client_id="internal_2",
        capabilities='{}',
        runtime_status=RUNNING_STATUS,
        model_display_name="Qwen2.5-32B (Ollama)",
        worker_capable=False,
    )
    defaults.update(overrides)
    return RuntimeInstance(**defaults)


WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}

# The Worker client's projection for one task (BL-165 AP-4: from MK grants).
WORKER_TOOLS = ["access_list", "access_tree"]


def _tools() -> list[str]:
    return list(WORKER_TOOLS)


WORKER_INSTRUCTIONS = {
    "version": "1.0.0",
    "system_prompt": "You are a Gepetto Worker Bee — test prompt.",
    "codebase_overview": "Gepetto OS — test overview.",
}


@pytest.fixture
def client():
    app.state.worker_policy = WORKER_POLICY
    app.state.worker_instructions = WORKER_INSTRUCTIONS
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    # Patch _get_fresh_store to return mock (per-request pattern, WAL fix)
    mock_store = MagicMock()
    mock_store.list_instances_for_model.side_effect = (
        lambda mid, **kw: [_ri_worker()] if mid == "nvidia/Qwen3-8B-NVFP4" else []
    )
    mock_store.get_running_heavy_instance.return_value = _ri_worker()
    with patch("Gepetto.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(app)


# ============================================================================
# D-1/D-2: S0-based routing → S5 Worker
# ============================================================================


class TestDecideRouteWorker:

    def test_worker_capable_routes_to_s5(self):
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.target == "s5"
        assert decision.bundle is not None

    def test_bundle_has_profile_permissions_limits(self):
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert "profile" in decision.bundle
        assert "permissions" in decision.bundle
        assert "limits" in decision.bundle
        assert decision.bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-NVFP4"
        assert decision.bundle["profile"]["max_tokens"] == 4096
        assert decision.bundle["permissions"]["allowed_tools"] == WORKER_TOOLS
        assert decision.bundle["limits"]["max_turns"] == 15

    def test_bundle_assembly_none_is_error(self):
        """Bundle assembly returning None → error."""
        inst = _ri_worker()
        with patch(
            "Gepetto.M2.flow.execution_router.assemble_governance_bundle",
            return_value=None,
        ):
            decision = decide_route(inst, WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.target == "error"
        assert inst.model_id in decision.reason
        assert decision.bundle is None

    def test_unreadable_projection_fails_the_bundle_closed(self):
        """BL-165 AP-4: no grants readable -> no tools invented, no worker run."""
        def _unreadable():
            raise OSError("governance.db unavailable")

        inst = _ri_worker()
        decision = decide_route(inst, WORKER_POLICY, s5_online=True, worker_tools=_unreadable)
        assert decision.target == "error"
        assert inst.model_id in decision.reason
        assert decision.bundle is None

    def test_chat_route_reads_no_projection(self):
        """The projection is resolved for an S5 route only."""
        def _must_not_run():
            raise AssertionError("projection read on a chat route")

        decision = decide_route(
            _ri_chat_only(), WORKER_POLICY, s5_online=True, worker_tools=_must_not_run,
        )
        assert decision.target == "s2"


# ============================================================================
# Worker_capable=False or paused → S2
# ============================================================================


class TestDecideRouteWorkerCapableFalse:

    def test_worker_capable_false_routes_to_s2(self):
        """worker_capable=False → chat path."""
        inst = _ri_worker(worker_capable=False)
        decision = decide_route(inst, WORKER_POLICY, s5_online=False, worker_tools=_tools)
        assert decision.target == "s2"
        assert "worker_capable=False" in decision.reason

    def test_paused_model_routes_to_s2(self):
        inst = _ri_worker(worker_status="paused")
        decision = decide_route(inst, WORKER_POLICY, s5_online=False, worker_tools=_tools)
        assert decision.target == "s2"
        assert "paused" in decision.reason

    def test_ollama_routes_to_s2(self):
        """Ollama → chat path, never worker."""
        decision = decide_route(_ri_chat_only(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.target == "s2"
        assert "Ollama" in decision.reason or "ollama" in decision.reason.lower()

    def test_no_running_instance_is_error(self):
        """No running instance → error (not silent S2 fallback)."""
        decision = decide_route(None, WORKER_POLICY, s5_online=False, worker_tools=_tools)
        assert decision.target == "error"
        assert "no Heavy instance" in decision.reason


# ============================================================================
# AD-3.7: Worker unavailable = explicit error
# ============================================================================


class TestDecideRouteS5Unavailable:

    def test_worker_s5_down_is_error(self):
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=False, worker_tools=_tools)
        assert decision.target == "error"
        assert "worker_unavailable" in decision.reason


# ============================================================================
# S5 Health Check
# ============================================================================


class TestS5HealthCheck:

    @pytest.mark.asyncio
    async def test_healthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_client = AsyncMock()
        mock_client.get.return_value = mock_resp
        with patch("Gepetto.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is True

    @pytest.mark.asyncio
    async def test_unhealthy(self):
        mock_client = AsyncMock()
        mock_client.get.side_effect = Exception("down")
        with patch("Gepetto.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is False


# ============================================================================
# /execute endpoint integration
# ============================================================================


class TestExecuteEndpoint:

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_worker_routes_to_s5(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer", "final_answer": "done"}

        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_worker_success_with_error_field_is_200(self, mock_decide, mock_fwd, client):
        """Regression: a WorkerResult ALWAYS carries an `error` field (None on
        success). Its mere presence must NOT be read as a transport error —
        only `error_category` (forward_* marker) denotes transport failure.
        """
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker",
            bundle={"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}},
        )
        mock_fwd.return_value = {
            "termination": "final_answer", "final_answer": "file contents here",
            "error": None, "correlation_id": "c", "model_id": "nvidia/Qwen3-8B-NVFP4",
        }
        resp = client.post("/execute", json={"message": "read a file", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200
        body = resp.json()
        assert body["kind"] == "worker"
        assert body["final_answer"] == "file contents here"

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_worker_safety_abort_with_error_diagnostic_is_200(self, mock_decide, mock_fwd, client):
        """Regression: worker safety-abort (final_answer None + populated `error`
        diagnostic, no error_category) is a served result — 200 worker member,
        not 5xx. The diagnostic is surfaced on the worker member's `error`.
        """
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker",
            bundle={"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}},
        )
        mock_fwd.return_value = {
            "termination": "max_turns", "final_answer": None,
            "error": "hit max turns", "correlation_id": "c",
        }
        resp = client.post("/execute", json={"message": "read a file", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200
        body = resp.json()
        assert body["kind"] == "worker"
        assert body["final_answer"] is None
        assert body["error"] == "hit max turns"

    @patch("Gepetto.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("Gepetto.M2.service.decide_route")
    def test_chat_routes_to_s2(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"content": "Hello from S2", "model": "test", "tokens": {}}

        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200

    @patch("Gepetto.M2.service.decide_route")
    def test_worker_unavailable_returns_503(self, mock_decide, client):
        mock_decide.return_value = RoutingDecision(
            target="error", reason="worker_unavailable: S5 service not reachable", bundle=None
        )
        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 503

    def test_unknown_model_returns_404(self, client):
        """Unknown model_id → 404 model_not_found."""
        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/WRONG-MODEL", "correlation_id": CANON})
        assert resp.status_code == 404
        assert resp.json()["error"] == "model_not_found"

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_max_tokens_override_capped(self, mock_decide, mock_fwd, client):
        """UI max_tokens override is capped at context_limit."""
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker",
            bundle={"profile": {"context_limit": 32768, "max_tokens": 4096}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer"}

        resp = client.post("/execute", json={
            "message": "test",
            "runtime": "vllm",
            "model_id": "nvidia/Qwen3-8B-NVFP4",
            "max_tokens": 99999,
            "correlation_id": CANON,
        })
        assert resp.status_code == 200
        call_kwargs = mock_fwd.call_args
        bundle = call_kwargs.kwargs.get("bundle")
        assert bundle["profile"]["max_tokens"] == 32768  # capped at context_limit

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_an_omitted_max_tokens_keeps_the_profile_default(self, mock_decide, mock_fwd, client):
        """BL-157 AP-4-pre: the Worker rule is unchanged. The bundle carries the
        profile's `default_max_tokens` (8192) and a request without max_tokens
        leaves it as it is."""
        mock_decide.return_value = decide_route(
            _ri_worker(default_max_tokens=8192), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert mock_decide.return_value.bundle["profile"]["max_tokens"] == 8192
        mock_fwd.return_value = {"termination": "final_answer"}

        resp = client.post("/execute", json={
            "message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 200
        assert mock_fwd.call_args.kwargs.get("bundle")["profile"]["max_tokens"] == 8192

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_max_tokens_override_accepted(self, mock_decide, mock_fwd, client):
        """UI max_tokens within range is passed through."""
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker",
            bundle={"profile": {"context_limit": 32768, "max_tokens": 4096}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer"}

        resp = client.post("/execute", json={
            "message": "test",
            "runtime": "vllm",
            "model_id": "nvidia/Qwen3-8B-NVFP4",
            "max_tokens": 8192,
            "correlation_id": CANON,
        })
        assert resp.status_code == 200
        call_kwargs = mock_fwd.call_args
        bundle = call_kwargs.kwargs.get("bundle")
        assert bundle["profile"]["max_tokens"] == 8192


# ============================================================================
# transport-error unification + HTTP status correction
# ============================================================================


class TestExecuteTransportErrors:
    """Transport errors return the unified ExecuteErrorDTO + corrected 5xx.

    Pre-AP-3 these returned on HTTP 200. Each test asserts BOTH the corrected
    status and the unified body shape. Coverage spans all three forward
    families (S5, S2-heavy, S2-Ollama) per the IST-widened error surface.
    """

    _S5_BUNDLE = {"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}}

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_s5_timeout_returns_504(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s5", reason="worker", bundle=self._S5_BUNDLE)
        mock_fwd.return_value = {
            "error": "s5_timeout", "error_category": "timeout", "detail": "S5 /run timed out",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 504
        body = resp.json()
        assert body["kind"] == "error"
        assert body["error"] == "s5_timeout"
        assert body["reason"] == "S5 /run timed out"
        # S5 forward dict has no correlation_id -> handler value is injected
        assert body["correlation_id"] == CANON

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_s5_unreachable_returns_502(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s5", reason="worker", bundle=self._S5_BUNDLE)
        mock_fwd.return_value = {
            "error": "s5_unreachable", "error_category": "unreachable", "detail": "conn refused",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 502
        assert resp.json()["error"] == "s5_unreachable"

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_s5_upstream_error_returns_502(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s5", reason="worker", bundle=self._S5_BUNDLE)
        mock_fwd.return_value = {
            "error": "s5_error", "error_category": "upstream_error", "detail": "HTTP 500",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 502
        assert resp.json()["kind"] == "error"

    @patch("Gepetto.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("Gepetto.M2.service.decide_route")
    def test_s2_timeout_returns_504(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat", bundle=None)
        mock_fwd.return_value = {
            "error": "s2_timeout", "error_category": "timeout", "detail": "S2 timed out",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 504
        body = resp.json()
        assert body["kind"] == "error"
        assert body["error"] == "s2_timeout"
        # S2 errors carry correlation_id via normalize_s2_response
        assert body["correlation_id"]

    @patch("Gepetto.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("Gepetto.M2.service.decide_route")
    def test_s2_unreachable_returns_502(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat", bundle=None)
        mock_fwd.return_value = {
            "error": "s2_unreachable", "error_category": "unreachable", "detail": "x",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
        })
        assert resp.status_code == 502
        assert resp.json()["error"] == "s2_unreachable"

    @patch("Gepetto.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_timeout_returns_504(self, mock_fwd, client):
        mock_fwd.return_value = {
            "error": "s2_ollama_timeout", "error_category": "timeout", "detail": "ollama timed out",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "ollama", "model_id": "qwen2.5:32b",
            "correlation_id": CANON,
        })
        assert resp.status_code == 504
        body = resp.json()
        assert body["kind"] == "error"
        assert body["error"] == "s2_ollama_timeout"

    @patch("Gepetto.M2.service.forward_to_s2_ollama", new_callable=AsyncMock)
    def test_ollama_unreachable_returns_502(self, mock_fwd, client):
        mock_fwd.return_value = {
            "error": "s2_ollama_unreachable", "error_category": "unreachable", "detail": "x",
        }
        resp = client.post("/execute", json={
            "message": "t", "runtime": "ollama", "model_id": "qwen2.5:32b",
            "correlation_id": CANON,
        })
        assert resp.status_code == 502
        assert resp.json()["error"] == "s2_ollama_unreachable"


# ============================================================================
# Governance bundle content validation
# ============================================================================


class TestGovernanceBundleContent:

    def test_bundle_capabilities_are_semantic(self):
        """Bundle capabilities should be ['chat', 'worker'], not raw S0 keys."""
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.bundle["profile"]["capabilities"] == ["chat", "worker"]

    def test_bundle_status_from_governance(self):
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.bundle["profile"]["status"] == "recommended"

    def test_bundle_model_display_name_from_runtime_instance(self):
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.bundle["profile"]["model_display_name"] == "Qwen3-8B-NVFP4"

class TestForwardToS5Errors:

    def test_s5_timeout_returns_error(self):
        import httpx2 as _httpx2
        with patch("Gepetto.M2.flow.execution_router.httpx2.post", side_effect=_httpx2.TimeoutException("timeout")):
            result = forward_to_s5("http://s5", "test", "nvidia/X", "corr", {"profile": {}})
            assert result["error"] == "s5_timeout"
            assert result["error_category"] == "timeout"

    def test_s5_500_returns_error(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        with patch("Gepetto.M2.flow.execution_router.httpx2.post", return_value=mock_resp):
            result = forward_to_s5("http://s5", "test", "nvidia/X", "corr", {"profile": {}})
            assert result["error"] == "s5_error"
            assert result["error_category"] == "upstream_error"


# ============================================================================
# AD-3.10: Bootstrap separate from governance
# ============================================================================


class TestBootstrapInForward:

    def test_forward_includes_bootstrap(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("Gepetto.M2.flow.execution_router.httpx2.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                model_id="nvidia/Qwen3-8B-FP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=WORKER_INSTRUCTIONS,
            )
            payload = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1].get("json")
            assert "bootstrap" in payload
            assert "governance_bundle" in payload
            assert "bootstrap" not in payload["governance_bundle"]

    def test_forward_without_instructions_has_no_bootstrap(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("Gepetto.M2.flow.execution_router.httpx2.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                model_id="nvidia/Qwen3-8B-FP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=None,
            )
            payload = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1].get("json")
            assert "bootstrap" not in payload


# ============================================================================
# BUGFIX 2026-03-22: forward_to_s2 payload format
# ============================================================================


class TestForwardToS2Payload:
    """forward_to_s2 is async with httpx2.AsyncClient."""

    def test_payload_matches_heavy_chat_request_schema(self):
        import asyncio

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hello"}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            asyncio.run(
                forward_to_s2("http://localhost:8000", "Test message", "corr-123")
            )

        payload = mock_client.post.call_args.kwargs.get("json")
        assert "messages" in payload
        assert isinstance(payload["messages"], list)
        assert payload["messages"][0]["role"] == "user"
        assert payload["messages"][0]["content"] == "Test message"
        assert "message" not in payload  # old broken key

    def test_s2_error_returns_error_dict(self):
        import asyncio

        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_resp.text = "Heavy runtime not ready"

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(
                forward_to_s2("http://localhost:8000", "Test", "corr-456")
            )
        assert result["error"] == "s2_error"
        assert result["error_category"] == "upstream_error"


# ============================================================================
# AD-3.8: Thin router boundary — no EC.workerbee imports
# ============================================================================


class TestThinRouterBoundary:

    def _scan_imports(self, filepath: Path) -> list[str]:
        source = filepath.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        return imports

    def test_service_no_workerbee_imports(self):
        path = Path(__file__).parent.parent / "service.py"
        imports = self._scan_imports(path)
        violations = [i for i in imports if "workerbee" in i.lower()]
        assert violations == [], f"AD-3.8 violation: M2/service.py imports {violations}"

    def test_execution_router_no_workerbee_imports(self):
        path = Path(__file__).parent.parent / "flow" / "execution_router.py"
        imports = self._scan_imports(path)
        violations = [i for i in imports if "workerbee" in i.lower()]
        assert violations == [], f"AD-3.8 violation: execution_router.py imports {violations}"

    def test_governance_bundle_no_workerbee_imports(self):
        path = Path(__file__).parent.parent / "policy" / "governance_bundle.py"
        imports = self._scan_imports(path)
        violations = [i for i in imports if "workerbee" in i.lower()]
        assert violations == [], f"AD-3.8 violation: governance_bundle.py imports {violations}"


# ============================================================================
# Worker Instructions Loading (AD-3.10)
# ============================================================================


class TestWorkerInstructionsLoading:

    def test_load_valid_instructions(self, tmp_path):
        from Gepetto.M2.service import load_worker_instructions
        yaml_content = (
            "worker_instructions:\n"
            "  version: \"1.0.0\"\n"
            "  system_prompt: |\n"
            "    Test prompt.\n"
            "  codebase_overview: |\n"
            "    Test overview.\n"
        )
        (tmp_path / "worker_instructions.yaml").write_text(yaml_content, encoding="utf-8")
        result = load_worker_instructions(tmp_path)
        assert result["version"] == "1.0.0"

    def test_load_missing_file_returns_empty(self, tmp_path):
        from Gepetto.M2.service import load_worker_instructions
        result = load_worker_instructions(tmp_path)
        assert result == {}


# worker-governance fields are columns on runtime_instances


# ============================================================================
# BL-165 AP-4 (AC2b): the Worker's tools are its grants, read per task
# ============================================================================


@pytest.mark.real_worker_projection
class TestWorkerProjectionPerTask:
    """The M2 service resolves the Worker client's tools from MK at every S5
    route: a grant revoked between two tasks is missing from the next task's
    bundle, with no restart and no cache in between."""

    @pytest.fixture
    def governance(self, tmp_path, monkeypatch):
        from Gepetto.M2 import caller_gate
        from Gepetto.M2.policy.governance_bundle import WORKER_CLIENT_ID
        from Gepetto.MK.governance.store import MKStore
        from Gepetto.MK.governance.testing import (
            SlotActivation,
            provision_test_governance_db,
        )
        from Gepetto.MK.governance.tooling import GovernanceTooling

        gov = provision_test_governance_db(
            tmp_path, default_workspace_root=tmp_path,
            activate=[SlotActivation(
                slot=WORKER_CLIENT_ID, display_name="Spark",
                grants={"file_access": {"read": "auto", "write": "confirmation"}},
            )],
        )
        monkeypatch.setattr(caller_gate, "_get_mk_store", lambda: MKStore(gov))
        return GovernanceTooling(gov)

    @staticmethod
    def _bundle_tools():
        from Gepetto.M2 import service
        decision = decide_route(
            _ri_worker(), WORKER_POLICY, s5_online=True,
            worker_tools=service._resolve_worker_tools,
        )
        assert decision.target == "s5"
        return decision.bundle["permissions"]["allowed_tools"]

    def test_full_grant_is_the_whole_worker_channel(self, governance):
        from Gepetto.M2 import service
        assert self._bundle_tools() == service.worker_channel_tools()

    def test_revoked_grant_leaves_the_next_task(self, governance):
        first = self._bundle_tools()
        assert "access_write" in first and "access_move" in first
        governance.revoke_grant("internal_2", "file_access", "write", actor="t")
        second = self._bundle_tools()
        assert "access_write" not in second and "access_move" not in second
        assert "access_read" in second
        assert set(second) < set(first)
        governance.set_grant("internal_2", "file_access", "write", "auto", actor="t")
        assert self._bundle_tools() == first

    def test_no_grant_runs_the_worker_with_no_tools(self, governance):
        governance.revoke_grant("internal_2", "file_access", "read", actor="t")
        governance.revoke_grant("internal_2", "file_access", "write", actor="t")
        assert self._bundle_tools() == []

    def test_an_injected_manifest_and_kind_map_reach_the_projection(self, governance):
        """BL-165 AP-5 seam: a test manifest + kind map project a non-file
        Worker tool only with its grant; the defaults stay production."""
        from dataclasses import replace

        from Gepetto.EC.contracts.capability_manifest import MANIFEST
        from Gepetto.M2 import service
        from Gepetto.M2.policy.capability_gate import (
            descriptors_from_manifest,
            registry_action_kinds,
        )

        manifest = {
            **MANIFEST,
            "x_run": replace(MANIFEST["access_list"], name="x_run", cluster="tests",
                             actions=("run",), channels=("worker",)),
        }
        kinds = {
            **registry_action_kinds(descriptors_from_manifest(MANIFEST)),
            "tests": {"run": "run"},
        }
        assert "x_run" in service.worker_channel_tools(manifest)
        assert "x_run" not in service._resolve_worker_tools(manifest, action_kinds=kinds)
        governance.set_grant("internal_2", "tests", "run", "auto", actor="t")
        assert "x_run" in service._resolve_worker_tools(manifest, action_kinds=kinds)
        assert "x_run" not in service._resolve_worker_tools()
