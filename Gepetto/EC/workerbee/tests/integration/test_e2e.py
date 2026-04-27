# ---
# Header_Standard: "V1.4"
# Title: "WorkerBee Integration E2E Tests"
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
#   Integration tests for M2 -> S5/S2 routing flow.
#   BL-046 Slice 2 Compact Phase 4.1.1: Rewritten for unified RuntimeInstance
#   schema (model_display_name + worker_capable + worker_status columns).
#   load_worker_governance retired (worker_governance.yaml dropped from
#   M2 read paths in Phase 3.1). Charter section 8 runtime-first request
#   contract: req.runtime is mandatory.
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
Integration Tests — M2 -> S5/S2 Routing Flow

Testing:
  - Config layer loads correctly (runtime.json + worker_policy.yaml)
  - All workerbee/M2 modules import cleanly
  - Heavy worker path: M2 /execute -> S5 /run with governance bundle from columns
  - Ollama pass-through path: M2 /execute -> S2 ollama, no DB lookup
  - Worker unavailable path: S5 health-check failure -> 503
  - Thin router boundary (AD-3.8) — AST-scan
"""

import ast
import json
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.M2.service import app as m2_app
from Gepetto.M2.service import load_worker_policy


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

    def test_worker_policy_yaml_loads(self):
        policy = load_worker_policy()
        assert "safety_limits" in policy
        assert "tool_permissions" in policy
        assert policy["safety_limits"]["max_turns"] == 15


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
# M2 -> S5/S2 Integration Flow (Phase 3.1+ schema)
# ============================================================================


WORKER_POLICY_INTEG = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {
        "internal_2": {
            "allowed_tools": ["access_list", "access_tree"],
            "denied_tools": ["access_write"],
        },
    },
}

TS = "2026-03-22T12:00:00+00:00"


def _make_running_vllm() -> RuntimeInstance:
    """Build a worker-capable, running vLLM RuntimeInstance with governance fields."""
    return RuntimeInstance(
        runtime_profile_id="vllm-qwen8b-nvfp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities=json.dumps({"openai_chat": True, "tools": True, "json_mode": True}),
        runtime_status="running",
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=32768,
        context_ui_max=32768,
    )


def _patched_store(instances: list[RuntimeInstance]) -> MagicMock:
    """Mock RegistryStore for M2 /execute.

    Handler pattern is `store = _get_fresh_store(); with store: store.foo()` —
    the outer `store` reference is reused inside the with-block (no `as` clause),
    so the same mock must expose store methods AND behave as a context manager.
    MagicMock provides __enter__/__exit__ automatically (return values are
    unused here because the handler does not bind them).
    """
    store = MagicMock()
    store.list_instances_for_model.return_value = instances
    # _resolve_llm_endpoint reads via get_running_heavy_instance; running first
    running = next((i for i in instances if i.runtime_status == "running"), None)
    store.get_running_heavy_instance.return_value = running
    return store


@pytest.fixture
def m2_client():
    """TestClient with M2 app state primed for /execute routing tests."""
    m2_app.state.worker_policy = WORKER_POLICY_INTEG
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = "http://127.0.0.1:8000"
    m2_app.state.s2_client = MagicMock()
    return TestClient(m2_app)


class TestM2ToS5Flow:
    """M2 /execute -> S5 /run with governance bundle (worker-capable Heavy)."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("Gepetto.M2.service.forward_to_s5")
    def test_execute_worker_forwards_to_s5(self, mock_forward, mock_s5_avail, m2_client):
        mock_forward.return_value = {
            "task_id": "task-integ-001",
            "termination": "final_answer",
            "final_answer": "M2 has 4 subsystems.",
            "total_turns": 2,
            "total_tool_calls": 3,
        }
        store_mock = _patched_store([_make_running_vllm()])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store_mock):
            resp = m2_client.post("/execute", json={
                "message": "Read M2 and explain",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
            })

        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

        # Verify governance bundle reached forward_to_s5 with column-derived fields
        mock_forward.assert_called_once()
        kwargs = mock_forward.call_args.kwargs
        bundle = kwargs["bundle"]
        assert bundle is not None
        assert bundle["profile"]["model_id"] == "nvidia/Qwen3-8B-NVFP4"
        assert bundle["profile"]["max_tokens"] == 4096
        assert bundle["profile"]["context_limit"] == 32768


class TestM2ToS2Flow:
    """M2 /execute -> S2 ollama pass-through (Charter section 8: never a worker target)."""

    def test_execute_chat_forwards_to_s2_ollama(self, m2_client):
        """Ollama runtime -> forward_to_s2_ollama, no DB lookup, no governance."""
        mock_fwd = AsyncMock(return_value={
            "content": "Hello from Ollama",
            "model": "qwen2.5:32b",
            "tokens": {},
        })

        with patch("Gepetto.M2.service.forward_to_s2_ollama", mock_fwd):
            resp = m2_client.post("/execute", json={
                "message": "Hello",
                "runtime": "ollama",
                "model_id": "qwen2.5:32b",
            })

        assert resp.status_code == 200
        mock_fwd.assert_called_once()
        data = resp.json()
        # normalize_s2_response stamps the runtime back onto the response
        assert data["runtime"] == "ollama"
        assert data["content"] == "Hello from Ollama"


class TestM2WorkerUnavailable:
    """AD-3.7: Worker-capable model + S5 unreachable -> explicit 503."""

    @patch("Gepetto.M2.service.check_s5_available", new_callable=AsyncMock, return_value=False)
    def test_worker_unavailable_503(self, mock_s5_avail, m2_client):
        store_mock = _patched_store([_make_running_vllm()])

        with patch("Gepetto.M2.service._get_fresh_store", return_value=store_mock):
            resp = m2_client.post("/execute", json={
                "message": "Read M2",
                "runtime": "vllm",
                "model_id": "nvidia/Qwen3-8B-NVFP4",
            })

        assert resp.status_code == 503
        assert "worker_unavailable" in resp.json()["reason"]


# ============================================================================
# Thin router boundary (AD-3.8) — comprehensive scan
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
