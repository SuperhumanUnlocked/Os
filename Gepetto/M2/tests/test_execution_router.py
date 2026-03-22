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
    forward_to_s2,
    resolve_model_id_to_profile_key,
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
    """Legacy payload with model_profile (deprecated)."""
    return {
        "message": "Read M2 and explain",
        "model_profile": profile,
        "correlation_id": "corr-test-exec",
    }


def _execute_payload_model_id(model_id: str = "nvidia/Qwen3-8B-FP4") -> dict:
    """New payload with canonical model_id."""
    return {
        "message": "Read M2 and explain",
        "model_id": model_id,
        "correlation_id": "corr-test-exec",
    }


WORKER_INSTRUCTIONS = {
    "version": "1.0.0",
    "system_prompt": "You are a Gepetto Worker Bee — test prompt.",
    "codebase_overview": "Gepetto OS — test overview.",
}


@pytest.fixture
def client():
    app.state.worker_models = WORKER_MODELS
    app.state.worker_policy = WORKER_POLICY
    app.state.worker_instructions = WORKER_INSTRUCTIONS
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    app.state.execution_profiles = {}
    app.state.s2_client = MagicMock()  # WP 3.3ax: needed for /api/profiles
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
# AD-3.10: Worker Instructions Loading
# ============================================================================


class TestWorkerInstructionsLoading:
    """Test that M2 loads worker_instructions.yaml correctly."""

    def test_load_valid_instructions(self, tmp_path):
        """#1: M2 loads worker_instructions.yaml at startup."""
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
        assert "Test prompt" in result["system_prompt"]
        assert "Test overview" in result["codebase_overview"]

    def test_load_missing_file_returns_empty(self, tmp_path):
        """#2: M2 handles missing YAML gracefully."""
        from Gepetto.M2.service import load_worker_instructions
        result = load_worker_instructions(tmp_path)
        assert result == {}


# ============================================================================
# AD-3.10: Bootstrap separate from governance in /run payload
# ============================================================================


class TestBootstrapInForward:
    """Test that forward_to_s5 sends bootstrap as separate top-level key."""

    def test_forward_includes_bootstrap(self):
        """#3: forward_to_s5 sends bootstrap separate from governance_bundle."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("Gepetto.M2.flow.execution_router.httpx.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_key="qwen3_8b_fp4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=WORKER_INSTRUCTIONS,
            )
            call_args = mock_post.call_args
            payload = call_args.kwargs.get("json") or call_args[1].get("json")
            # Bootstrap is top-level, separate from governance_bundle
            assert "bootstrap" in payload
            assert "governance_bundle" in payload
            assert "bootstrap" not in payload["governance_bundle"]
            assert payload["bootstrap"]["system_prompt"] == WORKER_INSTRUCTIONS["system_prompt"]
            assert payload["bootstrap"]["pre_task_context"] == WORKER_INSTRUCTIONS["codebase_overview"]

    def test_forward_without_instructions_has_no_bootstrap(self):
        """#5: forward_to_s5 without instructions omits bootstrap key."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("Gepetto.M2.flow.execution_router.httpx.post", return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_key="qwen3_8b_fp4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=None,
            )
            call_args = mock_post.call_args
            payload = call_args.kwargs.get("json") or call_args[1].get("json")
            assert "bootstrap" not in payload

    def test_governance_bundle_has_no_bootstrap_fields(self):
        """#9: governance_bundle.py unchanged — no bootstrap fields."""
        from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle
        bundle = assemble_governance_bundle(
            "qwen3_8b_fp4", WORKER_MODELS, WORKER_POLICY
        )
        assert bundle is not None
        assert "bootstrap" not in bundle
        assert "system_prompt" not in bundle
        assert "codebase_overview" not in bundle
        # Only governance keys
        assert set(bundle.keys()) == {"profile", "permissions", "limits"}


# ============================================================================
# WP 3.3ax: model_id resolution
# ============================================================================


class TestResolveModelId:
    """Test model_id → MK profile_key resolution."""

    def test_resolve_existing_model_id(self):
        key = resolve_model_id_to_profile_key("nvidia/Qwen3-8B-FP4", WORKER_MODELS)
        assert key == "qwen3_8b_fp4"

    def test_resolve_ollama_model_id(self):
        key = resolve_model_id_to_profile_key("qwen2.5:32b", WORKER_MODELS)
        assert key == "qwen2_5_32b_ollama"

    def test_resolve_unknown_returns_none(self):
        key = resolve_model_id_to_profile_key("nvidia/Nonexistent", WORKER_MODELS)
        assert key is None

    def test_resolve_empty_returns_none(self):
        key = resolve_model_id_to_profile_key("", WORKER_MODELS)
        assert key is None


# ============================================================================
# WP 3.3ax: /execute with model_id
# ============================================================================


class TestExecuteWithModelId:
    """Test /execute endpoint with canonical model_id."""

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_model_id_worker_routes_to_s5(self, mock_decide, mock_fwd, client):
        """model_id for worker-capable model → S5."""
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer", "final_answer": "done"}

        resp = client.post("/execute", json=_execute_payload_model_id("nvidia/Qwen3-8B-FP4"))
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

    @patch("Gepetto.M2.service.forward_to_s2")
    def test_model_id_not_in_mk_routes_to_s2(self, mock_fwd, client):
        """model_id not in MK → no worker authorization → S2 chat."""
        mock_fwd.return_value = {"content": "Hello from S2"}

        resp = client.post("/execute", json=_execute_payload_model_id("nvidia/Qwen3-32B-FP4"))
        assert resp.status_code == 200
        mock_fwd.assert_called_once()

    @patch("Gepetto.M2.service.forward_to_s2")
    @patch("Gepetto.M2.service.decide_route")
    def test_model_id_chat_only_routes_to_s2(self, mock_decide, mock_fwd, client):
        """model_id for chat-only MK model → S2 via decide_route."""
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"content": "Hello"}

        resp = client.post("/execute", json=_execute_payload_model_id("qwen2.5:32b"))
        assert resp.status_code == 200

    def test_neither_model_id_nor_profile_returns_400(self, client):
        """No model identity → 400 error."""
        resp = client.post("/execute", json={"message": "test"})
        assert resp.status_code == 400
        assert resp.json()["error"] == "missing_model_identity"

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_model_id_takes_priority_over_model_profile(self, mock_decide, mock_fwd, client):
        """When both provided, model_id wins."""
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer"}

        payload = {
            "message": "test",
            "model_id": "nvidia/Qwen3-8B-FP4",
            "model_profile": "some_old_key",  # should be ignored
        }
        resp = client.post("/execute", json=payload)
        assert resp.status_code == 200
        # decide_route should be called with resolved key, not "some_old_key"
        mock_decide.assert_called_once()
        call_kwargs = mock_decide.call_args
        assert call_kwargs.kwargs.get("profile_key") == "qwen3_8b_fp4" or \
               call_kwargs[1].get("profile_key") == "qwen3_8b_fp4" or \
               (len(call_kwargs[0]) > 0 and call_kwargs[0][0] == "qwen3_8b_fp4")

    @patch("Gepetto.M2.service.forward_to_s5")
    @patch("Gepetto.M2.service.decide_route")
    def test_deprecated_model_profile_still_works(self, mock_decide, mock_fwd, client):
        """Legacy model_profile is still accepted (backward compat)."""
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer"}

        resp = client.post("/execute", json=_execute_payload("qwen3_8b_fp4"))
        assert resp.status_code == 200


# ============================================================================
# WP 3.3ax: AD-3.7 with model_id
# ============================================================================


class TestExecuteModelIdAD37:
    """AD-3.7: worker-authorized + S5 down = hard error, even with model_id."""

    @patch("Gepetto.M2.service.decide_route")
    def test_worker_authorized_s5_down_is_error(self, mock_decide, client):
        """model_id resolves to worker-capable, but S5 is down → error."""
        mock_decide.return_value = RoutingDecision(
            target="error",
            reason="worker_unavailable: S5 service not reachable",
            bundle=None,
        )

        resp = client.post("/execute", json=_execute_payload_model_id("nvidia/Qwen3-8B-FP4"))
        assert resp.status_code == 503
        assert "worker_unavailable" in resp.json()["reason"]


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


# ============================================================================
# BUGFIX 2026-03-22: forward_to_s2 payload format
# ============================================================================


class TestForwardToS2Payload:
    """Regression: forward_to_s2 must send HeavyChatRequest-compatible payload."""

    @patch("Gepetto.M2.flow.execution_router.httpx.post")
    def test_payload_matches_heavy_chat_request_schema(self, mock_post):
        """Payload must have messages[] (not message:str) for S2 /api/heavy/chat."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hello", "model": "test", "tokens": {}}
        mock_post.return_value = mock_resp

        forward_to_s2(
            s2_base_url="http://localhost:8000",
            message="Test message",
            model_profile="some_profile",
            correlation_id="corr-123",
        )

        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        payload = call_kwargs.kwargs.get("json") or call_kwargs[1].get("json")

        # MUST have messages[] (list of dicts with role + content)
        assert "messages" in payload, "Payload must contain 'messages' key"
        assert isinstance(payload["messages"], list), "messages must be a list"
        assert len(payload["messages"]) == 1
        assert payload["messages"][0]["role"] == "user"
        assert payload["messages"][0]["content"] == "Test message"

        # MUST NOT have old broken keys
        assert "message" not in payload, "Old 'message' key must not be present"
        assert "model" not in payload, "Old 'model' key must not be present"

        # MUST have temperature and max_tokens (HeavyChatRequest defaults)
        assert "temperature" in payload
        assert "max_tokens" in payload

    @patch("Gepetto.M2.flow.execution_router.httpx.post")
    def test_s2_error_returns_error_dict(self, mock_post):
        """Non-200 from S2 returns structured error, not exception."""
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_resp.text = "Heavy runtime not ready"
        mock_post.return_value = mock_resp

        result = forward_to_s2(
            s2_base_url="http://localhost:8000",
            message="Test",
            model_profile="some_profile",
            correlation_id="corr-456",
        )

        assert result["error"] == "s2_error"
        assert "503" in result["detail"]
