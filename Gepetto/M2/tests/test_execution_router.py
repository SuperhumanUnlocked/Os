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
#   Unit tests for M2 execution routing: worker routing, chat routing,
#   worker unavailable error, thin router boundary (no EC.workerbee imports),
#   /execute endpoint integration via TestClient.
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
Tests for WP 3.3 Step 12 — Execution Router

Testing checklist coverage:
  #18  M2 /execute forwards worker profile to S5
  #19  M2 /execute forwards chat-only profile to S2
  #20  M2 /execute with S5 unavailable → degraded response (AD-3.7)
  #22  M2 /execute includes governance bundle in forwarded /run request
  #24  Thin router: no S5 imports in M2 code (AD-3.8)
"""

import ast
import importlib
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.M2.flow.execution_router import (
    RoutingDecision,
    check_s5_available,
    decide_route,
    forward_to_s5,
)
from Gepetto.M2.service import app


# ============================================================================
# Test Data
# ============================================================================

WORKER_MODELS = {
    "qwen3_8b_fp4": {
        "display_name": "Qwen3-8B-FP4",
        "runtime": "vllm",
        "model_id": "nvidia/Qwen3-8B-FP4",
        "capabilities": ["chat", "worker"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0,
    },
    "qwen2_5_32b_ollama": {
        "display_name": "Qwen2.5-32B (Ollama)",
        "runtime": "ollama",
        "model_id": "qwen2.5:32b",
        "capabilities": ["chat"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0.7,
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


def _execute_payload(profile: str = "qwen3_8b_fp4") -> dict:
    return {
        "message": "Read M2 and explain",
        "model_profile": profile,
        "correlation_id": "corr-test-exec",
    }


@pytest.fixture
def client():
    app.state.worker_models = WORKER_MODELS
    app.state.worker_policy = WORKER_POLICY
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    app.state.execution_profiles = {}
    return TestClient(app)


# ============================================================================
# Routing Decision Logic
# ============================================================================


class TestDecideRoute:
    """Test the 3-lookup routing decision."""

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_worker_profile_routes_to_s5(self, mock_s5):
        decision = decide_route("qwen3_8b_fp4", WORKER_MODELS, WORKER_POLICY, "http://s5")
        assert decision.target == "s5"
        assert decision.bundle is not None

    def test_chat_only_routes_to_s2(self):
        decision = decide_route("qwen2_5_32b_ollama", WORKER_MODELS, WORKER_POLICY, "http://s5")
        assert decision.target == "s2"
        assert "chat-only" in decision.reason

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=False)
    def test_worker_profile_s5_down_is_error(self, mock_s5):
        """AD-3.7: worker unavailable = explicit error, NOT silent S2 fallback."""
        decision = decide_route("qwen3_8b_fp4", WORKER_MODELS, WORKER_POLICY, "http://s5")
        assert decision.target == "error"
        assert "worker_unavailable" in decision.reason

    def test_unknown_profile_is_error(self):
        decision = decide_route("nonexistent", WORKER_MODELS, WORKER_POLICY, "http://s5")
        assert decision.target == "error"
        assert "not found" in decision.reason


# ============================================================================
# #22: Governance bundle included in S5 forward
# ============================================================================


class TestGovernanceBundleInForward:

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    def test_bundle_has_profile_permissions_limits(self, mock_s5):
        decision = decide_route("qwen3_8b_fp4", WORKER_MODELS, WORKER_POLICY, "http://s5")
        assert decision.bundle is not None
        assert "profile" in decision.bundle
        assert "permissions" in decision.bundle
        assert "limits" in decision.bundle
        assert decision.bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert "access_list" in decision.bundle["permissions"]["allowed_tools"]
        assert decision.bundle["limits"]["max_turns"] == 15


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
# #18: /execute forwards worker profile to S5
# ============================================================================


class TestExecuteWorkerProfile:

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_forwards_to_s5(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer", "final_answer": "done"}

        resp = client.post("/execute", json=_execute_payload())
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"
        mock_fwd.assert_called_once()


# ============================================================================
# #19: /execute forwards chat-only profile to S2
# ============================================================================


class TestExecuteChatProfile:

    @patch("Gepetto.M2.service.forward_to_s2")
    @patch("Gepetto.M2.service.decide_route")
    def test_forwards_to_s2(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"response": "Hello from S2"}

        resp = client.post("/execute", json=_execute_payload("qwen2_5_32b_ollama"))
        assert resp.status_code == 200
        assert resp.json()["response"] == "Hello from S2"
        mock_fwd.assert_called_once()


# ============================================================================
# #20: /execute with S5 unavailable → worker_unavailable
# ============================================================================


class TestExecuteWorkerUnavailable:

    @patch("Gepetto.M2.service.decide_route")
    def test_returns_503(self, mock_decide, client):
        mock_decide.return_value = RoutingDecision(
            target="error", reason="worker_unavailable: S5 service not reachable", bundle=None
        )

        resp = client.post("/execute", json=_execute_payload())
        assert resp.status_code == 503
        data = resp.json()
        assert data["error"] == "execution_routing_failed"
        assert "worker_unavailable" in data["reason"]


# ============================================================================
# #24: Thin router boundary — no EC.workerbee imports in M2 code (AD-3.8)
# ============================================================================


class TestThinRouterBoundary:
    """Static import scan: M2 code must not import from EC.workerbee."""

    def _scan_imports(self, filepath: Path) -> list[str]:
        """Extract all import module names from a Python file via AST."""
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
