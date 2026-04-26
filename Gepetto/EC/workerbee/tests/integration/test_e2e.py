# ---
# Header_Standard: "V1.4"
# Title: "WP 3.4x Integration Tests"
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
#   Integration tests for M2→S5 flow (WP 3.4x). Verifies S0-based routing,
#   governance bundle passthrough, config loading, module import integrity.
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
Integration Tests — WP 3.4x E2E

Testing:
  - Config layer loads correctly
  - MK governance YAML loads
  - All workerbee/M2 modules import cleanly
  - Thin router boundary (AD-3.8)
"""

import ast
import json
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.M2.service import app as m2_app
from Gepetto.M2.service import load_worker_governance, load_worker_policy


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

    def test_worker_governance_yaml_loads(self):
        governance = load_worker_governance()
        assert len(governance) >= 1
        assert "nvidia/Qwen3-8B-NVFP4" in governance
        assert governance["nvidia/Qwen3-8B-NVFP4"]["status"] == "recommended"
        assert governance["nvidia/Qwen3-8B-NVFP4"]["max_tokens"] == 4096

    def test_worker_policy_yaml_loads(self):
        policy = load_worker_policy()
        assert "safety_limits" in policy
        assert "tool_permissions" in policy
        assert policy["safety_limits"]["max_turns"] == 15

    def test_ollama_in_governance(self):
        """IC-3: Ollama in governance for /api/profiles overlay (chat-only, tools:false in S0)."""
        governance = load_worker_governance()
        assert "qwen2.5:32b" in governance
        assert governance["qwen2.5:32b"]["status"] == "supported"


# ============================================================================
# Module import integrity
# ============================================================================


class TestModuleImports:
    """All workerbee and M2 modules import without error."""

    def test_result_envelope(self):
        from Gepetto.EC.workerbee.result_envelope import WorkerResult, GovernanceBundle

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
# M2 → S5/S2 Integration Flow (WP 3.4x, mocked backends)
# ============================================================================


WORKER_GOVERNANCE_INTEG = {
    "nvidia/Qwen3-8B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
}

WORKER_POLICY_INTEG = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {
        "internal_2": {
            "allowed_tools": ["access_list", "access_tree"],
            "denied_tools": ["access_write"],
        },
    },
}


def _s0_running_integ():
    from Gepetto.EC.registry.models import InstanceWithModel
    return InstanceWithModel(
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
        display_name="Qwen3-8B-FP4",
    )


@pytest.fixture
def m2_client():
    m2_app.state.worker_governance = WORKER_GOVERNANCE_INTEG
    m2_app.state.worker_policy = WORKER_POLICY_INTEG
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    # Patch _get_fresh_store to return mock (per-request pattern, WAL fix)
    mock_store = MagicMock()
    mock_store.get_running_heavy_instance.return_value = _s0_running_integ()
    # AP-9: Primary path uses get_instances_by_model_id
    mock_store.get_instances_by_model_id.return_value = [_s0_running_integ()]
    with patch("Gepetto.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(m2_app)


class TestM2ToS5Flow:
    """M2 /execute → S5 /run with governance bundle (S0-based routing)."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("Gepetto.M2.flow.execution_router.httpx.post")
    def test_execute_worker_forwards_to_s5(self, mock_post, mock_s5, m2_client):
        s5_response = MagicMock()
        s5_response.status_code = 200
        s5_response.json.return_value = {
            "task_id": "task-integ-001",
            "termination": "final_answer",
            "final_answer": "M2 has 4 subsystems.",
            "total_turns": 2,
            "total_tool_calls": 3,
        }
        mock_post.return_value = s5_response

        resp = m2_client.post("/execute", json={
            "message": "Read M2 and explain",
            "model_id": "nvidia/Qwen3-8B-FP4",
        })
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

        # Verify governance bundle in S5 payload
        s5_payload = mock_post.call_args.kwargs.get("json") or mock_post.call_args[1].get("json")
        assert "governance_bundle" in s5_payload
        assert s5_payload["governance_bundle"]["profile"]["model_id"] == "nvidia/Qwen3-8B-FP4"
        assert s5_payload["governance_bundle"]["profile"]["max_tokens"] == 4096


class TestM2ToS2Flow:
    """M2 /execute → S2 for chat-only models (AP-9: runtime-based dispatch)."""

    def test_execute_chat_forwards_to_s2_ollama(self, m2_client):
        """Ollama model (tools:false) → forward_to_s2_ollama."""
        from Gepetto.EC.registry.models import InstanceWithModel
        chat_inst = InstanceWithModel(
            runtime_profile_id="ollama-test",
            model_id="qwen2.5:32b",
            runtime="ollama", device="spark",
            last_updated="2026-03-22T00:00:00Z",
            registered_at="2026-03-22T00:00:00Z",
            capabilities='{"openai_chat": true, "tools": false}',
            runtime_status="registered",
            display_name="Ollama Test",
        )
        chat_store = MagicMock()
        chat_store.get_instances_by_model_id.return_value = [chat_inst]

        mock_fwd = AsyncMock(return_value={
            "content": "Hello from Ollama",
            "model": "qwen2.5:32b",
            "tokens": {},
        })

        with patch("Gepetto.M2.service._get_fresh_store", return_value=chat_store), \
             patch("Gepetto.M2.service.forward_to_s2_ollama", mock_fwd):
            resp = m2_client.post("/execute", json={
                "message": "Hello",
                "model_id": "qwen2.5:32b",
            })
        assert resp.status_code == 200
        # AP-9: Ollama instance → forward_to_s2_ollama path
        mock_fwd.assert_called_once()
        data = resp.json()
        assert data["runtime"] == "ollama"  # normalize_s2_response adds runtime
        assert data["content"] == "Hello from Ollama"


class TestM2WorkerUnavailable:
    """AD-3.7: Worker unavailable → explicit error."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=False)
    def test_worker_unavailable_503(self, mock_s5, m2_client):
        resp = m2_client.post("/execute", json={
            "message": "Read M2",
            "model_id": "nvidia/Qwen3-8B-FP4",
        })
        assert resp.status_code == 503
        assert "worker_unavailable" in resp.json()["reason"]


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
                pass

        assert violations == [], (
            f"AD-3.8 VIOLATION — M2 imports EC.workerbee:\n"
            + "\n".join(violations)
        )
