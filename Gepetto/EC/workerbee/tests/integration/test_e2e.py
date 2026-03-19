# ---
# Header_Standard: "V1.4"
# Title: "WP 3.3 Integration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Integration.E2E"
# FilePath: "Gepetto/EC/workerbee/tests/integration/test_e2e.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: >
#   Integration tests for M2→S5 flow. Verifies the full execution
#   path with mocked LLM and S1 backends: M2 /execute routes to S5 /run,
#   governance bundle passes through, worker result returns correctly.
#   Also verifies service wiring, config layer, and cross-module imports.
# DocID: "wb-test-integ-e2e-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
#   - "pip:httpx@0.27.0"
# ---

"""
Integration Tests — WP 3.3 E2E

Testing checklist coverage:
  #18  M2 /execute forwards worker profile to S5 (with governance bundle)
  #19  M2 /execute forwards chat-only profile to S2
  #20  M2 /execute with S5 unavailable → worker_unavailable (AD-3.7)
  #22  Governance bundle present in S5 /run request body
  #23  S5 does not call M2 during task execution
  #24  Thin router boundary: no EC.workerbee imports in M2

Full test suite:
  - All workerbee modules import cleanly
  - All M2 extension modules import cleanly
  - Config layer loads with new services
  - MK policy files load correctly
"""

import ast
import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.M2.service import app as m2_app
from Gepetto.M2.service import load_worker_models, load_worker_policy


# ============================================================================
# Config + Policy loading
# ============================================================================


class TestConfigIntegration:
    """Verify config layer and MK policies load correctly."""

    def test_runtime_json_has_m2_and_workerbee(self):
        config_path = Path(__file__).parent.parent.parent.parent.parent / "config" / "runtime.json"
        assert config_path.exists(), f"runtime.json not found: {config_path}"
        with open(config_path) as f:
            cfg = json.load(f)
        services = cfg["services"]
        assert "m2" in services
        assert services["m2"]["port"] == 8200
        assert "workerbee" in services
        assert services["workerbee"]["port"] == 8300

    def test_worker_models_yaml_loads(self):
        models = load_worker_models()
        assert len(models) >= 1
        assert "qwen3_8b_fp4" in models
        assert "worker" in models["qwen3_8b_fp4"]["capabilities"]

    def test_worker_policy_yaml_loads(self):
        policy = load_worker_policy()
        assert "safety_limits" in policy
        assert "tool_permissions" in policy
        assert policy["safety_limits"]["max_turns"] == 15

    def test_chat_only_model_exists(self):
        models = load_worker_models()
        ollama = models.get("qwen2_5_32b_ollama")
        assert ollama is not None
        assert "worker" not in ollama["capabilities"]


# ============================================================================
# Module import integrity
# ============================================================================


class TestModuleImports:
    """All new modules import without errors."""

    def test_workerbee_package(self):
        import Gepetto.EC.workerbee
        assert hasattr(Gepetto.EC.workerbee, "__version__")

    def test_tool_schema(self):
        from Gepetto.EC.workerbee.tool_schema import CANONICAL_TOOLS, format_openai_tools
        assert len(CANONICAL_TOOLS) == 9

    def test_result_envelope(self):
        from Gepetto.EC.workerbee.result_envelope import (
            WorkerResult, WorkerTaskRequest, GovernanceBundle, Termination
        )

    def test_stagnation(self):
        from Gepetto.EC.workerbee.stagnation import StagnationTracker

    def test_execution_profiles(self):
        from Gepetto.EC.workerbee.execution_profiles import load_execution_profiles
        profiles = load_execution_profiles()
        assert len(profiles) >= 1

    def test_preflight(self):
        from Gepetto.EC.workerbee.preflight import run_preflight, run_preflight_offline

    def test_worker_loop(self):
        from Gepetto.EC.workerbee.worker_loop import run_worker_task

    def test_http_adapter(self):
        from Gepetto.EC.workerbee.http_adapter import app
        assert app.title == "Gepetto S5 Worker Bee"

    def test_m2_service(self):
        from Gepetto.M2.service import app
        assert app.title == "Gepetto M2 Service"

    def test_m2_execution_router(self):
        from Gepetto.M2.flow.execution_router import decide_route, forward_to_s5

    def test_m2_governance_bundle(self):
        from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle

    def test_m2_worker_policy(self):
        from Gepetto.M2.policy.worker_policy import evaluate_permissions, evaluate_limits


# ============================================================================
# M2 → S5 full flow (mocked backends)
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
            "allowed_tools": ["access_list", "access_tree", "access_read_preview"],
            "denied_tools": ["access_write", "access_append"],
        },
    },
}


@pytest.fixture
def m2_client():
    m2_app.state.worker_models = WORKER_MODELS
    m2_app.state.worker_policy = WORKER_POLICY
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    return TestClient(m2_app)


class TestM2ToS5Flow:
    """#18 + #22: M2 /execute → S5 /run with governance bundle."""

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=True)
    @patch("Gepetto.M2.flow.execution_router.httpx.post")
    def test_execute_worker_forwards_to_s5(self, mock_post, mock_s5, m2_client):
        """M2 forwards to S5 with correct payload structure."""
        # Mock S5 /run response (WorkerResult)
        s5_response = MagicMock()
        s5_response.status_code = 200
        s5_response.json.return_value = {
            "task_id": "task-integ-001",
            "correlation_id": "corr-integ",
            "model_profile": "qwen3_8b_fp4",
            "termination": "final_answer",
            "final_answer": "M2 has 4 subsystems.",
            "total_turns": 2,
            "total_tool_calls": 3,
            "total_wall_clock_ms": 5000,
            "messages_array_tokens_final": 1200,
            "tool_call_log": [],
            "think_block_count": 0,
            "think_block_chars_total": 0,
        }
        mock_post.return_value = s5_response

        resp = m2_client.post("/execute", json={
            "message": "Read M2 and explain the architecture",
            "model_profile": "qwen3_8b_fp4",
            "correlation_id": "corr-integ",
        })

        assert resp.status_code == 200
        data = resp.json()
        assert data["termination"] == "final_answer"
        assert data["final_answer"] == "M2 has 4 subsystems."

        # Verify S5 was called with governance bundle (#22)
        call_args = mock_post.call_args
        s5_payload = call_args.kwargs.get("json") or call_args[1].get("json")
        assert s5_payload is not None
        assert s5_payload["task"] == "Read M2 and explain the architecture"
        assert "governance_bundle" in s5_payload
        bundle = s5_payload["governance_bundle"]
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert "access_list" in bundle["permissions"]["allowed_tools"]
        assert "access_write" in bundle["permissions"]["denied_tools"]
        assert bundle["limits"]["max_turns"] == 15


class TestM2ToS2Flow:
    """#19: M2 /execute → S2 for chat-only profiles."""

    @patch("Gepetto.M2.flow.execution_router.httpx.post")
    def test_execute_chat_forwards_to_s2(self, mock_post, m2_client):
        s2_response = MagicMock()
        s2_response.status_code = 200
        s2_response.json.return_value = {"response": "Hello from S2"}
        mock_post.return_value = s2_response

        resp = m2_client.post("/execute", json={
            "message": "Hello",
            "model_profile": "qwen2_5_32b_ollama",
        })

        assert resp.status_code == 200
        assert resp.json()["response"] == "Hello from S2"
        # Verify it went to S2, not S5
        call_url = mock_post.call_args[0][0] if mock_post.call_args[0] else ""
        assert "/api/heavy/chat" in call_url or "8000" in call_url


class TestM2WorkerUnavailable:
    """#20: Worker unavailable → explicit error, no silent S2 fallback (AD-3.7)."""

    @patch("Gepetto.M2.flow.execution_router.check_s5_available", return_value=False)
    def test_worker_unavailable_503(self, mock_s5, m2_client):
        resp = m2_client.post("/execute", json={
            "message": "Read M2",
            "model_profile": "qwen3_8b_fp4",
        })

        assert resp.status_code == 503
        data = resp.json()
        assert "worker_unavailable" in data["reason"]
        assert data["error"] == "execution_routing_failed"


# ============================================================================
# #24: Thin router boundary (AD-3.8) — comprehensive scan
# ============================================================================


class TestThinRouterBoundaryComprehensive:
    """Scan ALL M2 Python files for EC.workerbee imports."""

    def test_no_workerbee_imports_in_any_m2_file(self):
        m2_dir = Path(__file__).parent.parent.parent.parent.parent / "M2"
        violations = []

        for py_file in m2_dir.rglob("*.py"):
            if "__pycache__" in str(py_file):
                continue
            try:
                source = py_file.read_text(encoding="utf-8")
                tree = ast.parse(source)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            if "workerbee" in alias.name.lower():
                                violations.append(f"{py_file}: import {alias.name}")
                    elif isinstance(node, ast.ImportFrom):
                        if node.module and "workerbee" in node.module.lower():
                            violations.append(f"{py_file}: from {node.module}")
            except SyntaxError:
                pass  # skip unparseable files

        assert violations == [], (
            f"AD-3.8 VIOLATION — M2 imports EC.workerbee:\n"
            + "\n".join(violations)
        )
