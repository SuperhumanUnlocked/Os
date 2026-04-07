# ---
# Header_Standard: "V1.4"
# Title: "M2 Execution Router Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.ExecutionRouter"
# FilePath: "Gepetto/M2/tests/test_execution_router.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Unit tests for M2 execution routing (WP 3.4x): S0-based routing,
#   fail-closed governance, model mismatch detection, /execute endpoint
#   integration, thin router boundary.
# DocID: "m2-test-execrouter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
#   - "Gepetto.M2.Service"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
#   - "pip:httpx@0.27.0"
# ---

"""
Tests for WP 3.4x — S0-based Execution Router

Testing coverage:
  D-1  Routing based on S0 capabilities.tools
  D-2  tools:true + MK governance → S5
  D-3  tools:true + no MK governance → S2 (fail closed)
  D-4  tools:false → S2, no running instance → error
  AD-3.7  Worker unavailable = explicit error
  AD-3.8  Thin router: no S5 imports in M2 code
  AD-3.10 Bootstrap separate from governance
  Bugfix  forward_to_s2 payload format
"""

import ast
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import InstanceWithModel
from Gepetto.M2.flow.execution_router import (
    RoutingDecision,
    check_s5_available,
    decide_route,
    forward_to_s5,
    forward_to_s2,
)
from Gepetto.M2.service import app


# ============================================================================
# Test Data
# ============================================================================

def _s0_worker(**overrides) -> InstanceWithModel:
    defaults = dict(
        runtime_profile_id="vllm-qwen8b-fp4",
        model_id="nvidia/Qwen3-8B-FP4",
        runtime="vllm",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities='{"openai_chat": true, "tools": true, "json_mode": true}',
        runtime_status="running",
        display_name="Qwen3-8B-FP4 (NVFP4)",
    )
    defaults.update(overrides)
    return InstanceWithModel(**defaults)


def _s0_chat_only(**overrides) -> InstanceWithModel:
    defaults = dict(
        runtime_profile_id="ollama-qwen25-32b",
        model_id="qwen2.5:32b",
        runtime="ollama",
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        capabilities='{"openai_chat": true, "tools": false}',
        runtime_status="running",
        display_name="Qwen2.5-32B (Ollama)",
    )
    defaults.update(overrides)
    return InstanceWithModel(**defaults)


WORKER_GOVERNANCE = {
    "nvidia/Qwen3-8B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
}

WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {
        "spark_llm": {
            "allowed_tools": ["access_list", "access_tree"],
            "denied_tools": ["access_write"],
        },
    },
}

WORKER_INSTRUCTIONS = {
    "version": "1.0.0",
    "system_prompt": "You are a Gepetto Worker Bee — test prompt.",
    "codebase_overview": "Gepetto OS — test overview.",
}


@pytest.fixture
def client():
    app.state.worker_governance = WORKER_GOVERNANCE
    app.state.worker_policy = WORKER_POLICY
    app.state.worker_instructions = WORKER_INSTRUCTIONS
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    # Patch _get_fresh_store to return mock (per-request pattern, WAL fix)
    mock_store = MagicMock()
    mock_store.get_running_heavy_instance.return_value = _s0_worker()
    # AP-9: Primary path uses get_instances_by_model_id
    mock_store.get_instances_by_model_id.side_effect = (
        lambda mid, **kw: [_s0_worker()] if mid == "nvidia/Qwen3-8B-FP4" else []
    )
    with patch("Gepetto.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(app)


# ============================================================================
# D-1/D-2: S0-based routing → S5 Worker
# ============================================================================


class TestDecideRouteWorker:

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_tools_true_with_governance_routes_to_s5(self, mock_s5):
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.target == "s5"
        assert decision.bundle is not None

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_bundle_has_profile_permissions_limits(self, mock_s5):
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert "profile" in decision.bundle
        assert "permissions" in decision.bundle
        assert "limits" in decision.bundle
        assert decision.bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert decision.bundle["profile"]["max_tokens"] == 4096
        assert "access_list" in decision.bundle["permissions"]["allowed_tools"]
        assert decision.bundle["limits"]["max_turns"] == 15


# ============================================================================
# D-3: Fail-closed — tools:true but no governance → S2
# ============================================================================


class TestDecideRouteFailClosed:

    def test_tools_true_no_governance_routes_to_s2(self):
        """D-3: tool-capable model without MK governance → chat (fail closed)."""
        decision = decide_route(_s0_worker(), {}, WORKER_POLICY, "http://s5")
        assert decision.target == "s2"
        assert "no governance entry" in decision.reason
        assert "worker execution requires governance overlay" in decision.reason

    def test_paused_model_routes_to_s2(self):
        gov = {"nvidia/Qwen3-8B-FP4": {"status": "paused", "max_tokens": 4096}}
        decision = decide_route(_s0_worker(), gov, WORKER_POLICY, "http://s5")
        assert decision.target == "s2"
        assert "paused" in decision.reason


# ============================================================================
# D-4: tools:false → S2, no instance → error
# ============================================================================


class TestDecideRouteChatAndError:

    def test_tools_false_routes_to_s2(self):
        decision = decide_route(_s0_chat_only(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.target == "s2"
        assert "tools=false" in decision.reason

    def test_no_running_instance_is_error(self):
        """D-4: No running instance → error (not silent S2 fallback)."""
        decision = decide_route(None, WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.target == "error"
        assert "no Heavy instance" in decision.reason


# ============================================================================
# AD-3.7: Worker unavailable = explicit error
# ============================================================================


class TestDecideRouteS5Unavailable:

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=False)
    def test_worker_s5_down_is_error(self, mock_s5):
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.target == "error"
        assert "worker_unavailable" in decision.reason


# ============================================================================
# S5 Health Check
# ============================================================================


class TestS5HealthCheck:

    def test_healthy(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("Gepetto.M2.flow.execution_router.httpx.get", return_value=mock_resp):
            assert check_s5_available("http://s5") is True

    def test_unhealthy(self):
        with patch("Gepetto.M2.flow.execution_router.httpx.get", side_effect=Exception("down")):
            assert check_s5_available("http://s5") is False


# ============================================================================
# /execute endpoint integration (WP 3.4x)
# ============================================================================


class TestExecuteEndpoint:

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_worker_routes_to_s5(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer", "final_answer": "done"}

        resp = client.post("/execute", json={"message": "test", "model_id": "nvidia/Qwen3-8B-FP4"})
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

    @patch("Gepetto.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("Gepetto.M2.service.decide_route")
    def test_chat_routes_to_s2(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"content": "Hello from S2", "model": "test", "tokens": {}}

        resp = client.post("/execute", json={"message": "test", "model_id": "nvidia/Qwen3-8B-FP4"})
        assert resp.status_code == 200

    @patch("Gepetto.M2.service.decide_route")
    def test_worker_unavailable_returns_503(self, mock_decide, client):
        mock_decide.return_value = RoutingDecision(
            target="error", reason="worker_unavailable: S5 service not reachable", bundle=None
        )
        resp = client.post("/execute", json={"message": "test", "model_id": "nvidia/Qwen3-8B-FP4"})
        assert resp.status_code == 503

    def test_unknown_model_returns_404(self, client):
        """Unknown model_id → 404 (AP-9: replaces old 409 model_mismatch)."""
        resp = client.post("/execute", json={"message": "test", "model_id": "nvidia/WRONG-MODEL"})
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
            "model_id": "nvidia/Qwen3-8B-FP4",
            "max_tokens": 99999,
        })
        assert resp.status_code == 200
        # Verify the bundle was capped
        call_kwargs = mock_fwd.call_args
        bundle = call_kwargs.kwargs.get("bundle") or call_kwargs[1].get("bundle")
        assert bundle["profile"]["max_tokens"] == 32768  # capped at context_limit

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
            "model_id": "nvidia/Qwen3-8B-FP4",
            "max_tokens": 8192,
        })
        assert resp.status_code == 200
        call_kwargs = mock_fwd.call_args
        bundle = call_kwargs.kwargs.get("bundle") or call_kwargs[1].get("bundle")
        assert bundle["profile"]["max_tokens"] == 8192


# ============================================================================
# Governance bundle content validation
# ============================================================================


class TestGovernanceBundleContent:

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_bundle_capabilities_are_semantic(self, mock_s5):
        """Bundle capabilities should be ['chat', 'worker'], not raw S0 keys."""
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.bundle["profile"]["capabilities"] == ["chat", "worker"]

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_bundle_status_from_governance(self, mock_s5):
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.bundle["profile"]["status"] == "recommended"

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_bundle_display_name_from_s0(self, mock_s5):
        decision = decide_route(_s0_worker(), WORKER_GOVERNANCE, WORKER_POLICY, "http://s5")
        assert decision.bundle["profile"]["display_name"] == "Qwen3-8B-FP4 (NVFP4)"


class TestForwardToS5Errors:

    def test_s5_timeout_returns_error(self):
        import httpx as _httpx
        with patch("Gepetto.M2.flow.execution_router.httpx.post", side_effect=_httpx.TimeoutException("timeout")):
            result = forward_to_s5("http://s5", "test", "nvidia/X", "corr", {"profile": {}})
            assert result["error"] == "s5_timeout"

    def test_s5_500_returns_error(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        with patch("Gepetto.M2.flow.execution_router.httpx.post", return_value=mock_resp):
            result = forward_to_s5("http://s5", "test", "nvidia/X", "corr", {"profile": {}})
            assert result["error"] == "s5_error"


# ============================================================================
# AD-3.10: Bootstrap separate from governance
# ============================================================================


class TestBootstrapInForward:

    def test_forward_includes_bootstrap(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("Gepetto.M2.flow.execution_router.httpx.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_key="nvidia/Qwen3-8B-FP4",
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

        with patch("Gepetto.M2.flow.execution_router.httpx.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_key="nvidia/Qwen3-8B-FP4",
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
    """AP-9: forward_to_s2 is async with httpx.AsyncClient."""

    def test_payload_matches_heavy_chat_request_schema(self):
        import asyncio

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hello"}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(
                forward_to_s2("http://localhost:8000", "Test message", "some_profile", "corr-123")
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

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(
                forward_to_s2("http://localhost:8000", "Test", "some_profile", "corr-456")
            )
        assert result["error"] == "s2_error"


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


# ============================================================================
# Worker Governance Loading (WP 3.4x)
# ============================================================================


class TestWorkerGovernanceLoading:

    def test_load_valid_governance(self, tmp_path):
        from Gepetto.M2.service import load_worker_governance
        yaml_content = (
            'worker_governance:\n'
            '  "nvidia/Qwen3-8B-FP4":\n'
            '    status: recommended\n'
            '    max_tokens: 4096\n'
            '    temperature: 0\n'
            '    context_limit: 32768\n'
        )
        (tmp_path / "worker_governance.yaml").write_text(yaml_content, encoding="utf-8")
        result = load_worker_governance(tmp_path)
        assert "nvidia/Qwen3-8B-FP4" in result
        assert result["nvidia/Qwen3-8B-FP4"]["max_tokens"] == 4096

    def test_load_missing_file_returns_empty(self, tmp_path):
        from Gepetto.M2.service import load_worker_governance
        result = load_worker_governance(tmp_path)
        assert result == {}
