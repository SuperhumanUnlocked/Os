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
# Status: "Active"
# Summary: >
#   Post-AP-c1a/c1b integration smoke for M²→S5/S2 flow with profile_alias.
#   Verifies config layer, module imports, profile_alias + model_handle
#   propagation to S5, Ollama chat routing, S5-offline error path, and
#   thin-router boundary (AD-3.8).
# DocID: "wb-test-integ-e2e-002"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service"
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
#   - "Gepetto.EC.Registry.Models"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
#   - "pip:httpx@0.27.0"
# ---

"""
Integration Tests — BL-032 AP-c1c

Post-AP-c1a/c1b integration. Verifies:
  - Config layer loads correctly (runtime.json + worker_policy.yaml)
  - worker_governance.yaml is intentionally dissolved (Concept §2.1)
  - All workerbee/M2 modules import cleanly after c1a/c1b
  - M²→S5 flow carries profile_alias + model_handle (not legacy model_id)
  - M²→S2 flow for Ollama profiles via forward_to_s2_ollama
  - S5-offline → 503 worker_unavailable (Concept §3.1: explicit error,
    not graceful degradation)
  - Thin router boundary (AD-3.8) — no EC.workerbee imports anywhere in M2
"""

import ast
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.M2.service import app as m2_app
from Gepetto.M2.service import load_worker_policy


# ============================================================================
# Fixtures & Constants
# ============================================================================


def _instance_worker(**overrides) -> InstanceWithProfile:
    """Running worker-capable Heavy instance (tools=true, worker_capable=true)."""
    defaults = dict(
        profile_id=1,
        last_updated="2026-04-19T00:00:00Z",
        registered_at="2026-04-19T00:00:00Z",
        endpoint="http://127.0.0.1:8001",
        runtime_status="running",
        profile_alias="local2.vllm.qwen332b",
        profile_registered_at="2026-04-19T00:00:00Z",
        device_id="local2",
        model_alias="qwen332b",
        model_handle="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm",
        display_name="Qwen3 32B (NVFP4, Spark)",
        capabilities_json='{"openai_chat": true, "tools": true}',
        context_allowed_json="[2048, 8192, 32768]",
        worker_capable=True,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


def _instance_ollama(**overrides) -> InstanceWithProfile:
    """Running Ollama instance (tools=false, worker_capable=false)."""
    defaults = dict(
        profile_id=2,
        last_updated="2026-04-19T00:00:00Z",
        registered_at="2026-04-19T00:00:00Z",
        runtime_status="running",
        profile_alias="local2.ollama.qwen25",
        profile_registered_at="2026-04-19T00:00:00Z",
        device_id="local2",
        model_alias="qwen25",
        model_handle="qwen2.5:32b",
        runtime="ollama",
        display_name="Qwen2.5 32B (Ollama)",
        capabilities_json='{"openai_chat": true, "tools": false}',
        context_allowed_json="[]",
        worker_capable=False,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


def _mock_heavy_profile() -> MagicMock:
    """Profile stand-in that service.py reads via get_profile_by_alias."""
    p = MagicMock()
    p.profile_alias = "local2.vllm.qwen332b"
    p.device_id = "local2"
    p.runtime = "vllm"
    p.model_handle = "nvidia/Qwen3-32B-NVFP4"
    p.context_allowed = [2048, 8192, 32768]
    p.max_tokens_default = 4096
    return p


def _mock_ollama_profile() -> MagicMock:
    p = MagicMock()
    p.profile_alias = "local2.ollama.qwen25"
    p.device_id = "local2"
    p.runtime = "ollama"
    p.model_handle = "qwen2.5:32b"
    p.context_allowed = []
    p.max_tokens_default = None
    return p


def _store_with(profile, running_instance=None, ollama_instance=None) -> MagicMock:
    """Context-manager-aware store mock covering service.py access patterns."""
    store = MagicMock()
    store.__enter__.return_value = store
    store.__exit__.return_value = False
    store.get_profile_by_alias.return_value = profile
    store.get_running_heavy_instance.return_value = running_instance
    store.get_instance_with_profile.return_value = ollama_instance
    return store


CLIENTS = {
    "spark_llm":      {"type": "local_remote", "worker_authorized": True},
    "claude_desktop": {"type": "external",     "worker_authorized": False},
}

WORKER_POLICY = {
    "defaults": {"temperature": 0},
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {
        "spark_llm": {
            "allowed_tools": ["access_list", "access_tree"],
            "denied_tools":  ["access_write"],
        },
    },
}

WORKER_INSTRUCTIONS = {
    "version": "1.0.0",
    "system_prompt": "You are a Gepetto Worker Bee — test prompt.",
    "codebase_overview": "Gepetto OS — test overview.",
}


# ============================================================================
# Config + Policy loading (post-AP-c1a)
# ============================================================================


class TestConfigIntegration:
    """Config layer loads; worker_governance.yaml is intentionally gone."""

    def test_runtime_json_has_m2_and_workerbee(self):
        config_path = (
            Path(__file__).parent.parent.parent.parent.parent
            / "config" / "runtime.json"
        )
        assert config_path.exists(), f"runtime.json not found: {config_path}"
        with open(config_path) as f:
            cfg = json.load(f)
        services = cfg["services"]
        assert "m2" in services
        assert services["m2"]["port"] == 8200
        assert "workerbee" in services
        assert services["workerbee"]["port"] == 8300

    def test_worker_policy_yaml_loads_with_defaults(self):
        """worker_policy.yaml loads and carries defaults.temperature (AP-c1a §3.6)."""
        policy = load_worker_policy()
        assert "safety_limits" in policy
        assert "tool_permissions" in policy
        assert policy["safety_limits"]["max_turns"] == 15
        # AP-c1a novelty: temperature migrated from worker_governance.yaml
        assert "defaults" in policy, "worker_policy.yaml missing defaults section"
        assert "temperature" in policy["defaults"]

    def test_worker_governance_loader_is_removed(self):
        """Concept §2.1: worker_governance.yaml is dissolved; loader must not exist."""
        from Gepetto.M2 import service as m2_service
        assert not hasattr(m2_service, "load_worker_governance"), (
            "load_worker_governance was removed in AP-c1a. "
            "If this test fails, someone reintroduced the legacy loader."
        )


# ============================================================================
# Module import integrity (post-AP-c1a/c1b)
# ============================================================================


class TestModuleImports:
    """All workerbee and M2 modules import without error."""

    def test_result_envelope(self):
        from Gepetto.EC.workerbee.result_envelope import (  # noqa: F401
            WorkerResult, GovernanceBundle,
        )

    def test_stagnation(self):
        from Gepetto.EC.workerbee.stagnation import StagnationTracker  # noqa: F401

    def test_preflight(self):
        from Gepetto.EC.workerbee.preflight import (  # noqa: F401
            run_preflight, run_preflight_offline,
        )

    def test_worker_loop(self):
        from Gepetto.EC.workerbee.worker_loop import run_worker_task  # noqa: F401

    def test_http_adapter(self):
        from Gepetto.EC.workerbee.http_adapter import app
        assert app.title == "Gepetto S5 Worker Bee"

    def test_m2_service(self):
        from Gepetto.M2.service import app
        assert app.title == "Gepetto M2 Service"

    def test_m2_execution_router(self):
        from Gepetto.M2.flow.execution_router import (  # noqa: F401
            decide_route, forward_to_s5, forward_to_s2, check_s5_available,
        )

    def test_m2_governance_bundle(self):
        from Gepetto.M2.policy.governance_bundle import (  # noqa: F401
            assemble_governance_bundle,
        )

    def test_m2_worker_policy_has_all_evaluators(self):
        """AP-c1a adds evaluate_defaults alongside existing evaluators."""
        from Gepetto.M2.policy.worker_policy import (  # noqa: F401
            evaluate_permissions, evaluate_limits, evaluate_defaults,
        )

    def test_m2_clients_policy(self):
        from Gepetto.M2.policy.clients_policy import is_worker_authorized  # noqa: F401

    def test_registry_instance_with_profile(self):
        """InstanceWithProfile is the post-AP-a2 replacement for InstanceWithModel."""
        from Gepetto.EC.registry.models import InstanceWithProfile  # noqa: F401


# ============================================================================
# M²→S5/S2 flow via TestClient (mocked backends)
# ============================================================================


@pytest.fixture
def m2_client():
    """TestClient with populated app.state; lifespan bypassed.

    Store is patched per-test via _get_fresh_store; worker_policy,
    worker_instructions, and clients come from fixture constants.
    """
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = None
    m2_app.state.worker_policy = WORKER_POLICY
    m2_app.state.worker_instructions = WORKER_INSTRUCTIONS
    m2_app.state.clients = CLIENTS
    return TestClient(m2_app)


class TestM2ToS5Flow:
    """Worker green path — profile_alias + model_handle land on S5."""

    def test_worker_green_forwards_profile_alias_and_model_handle(self, m2_client):
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5",
                   return_value={"termination": "final_answer"}) as fwd_s5, \
             patch("Gepetto.M2.service.forward_to_s2",
                   new_callable=AsyncMock) as fwd_s2:
            resp = m2_client.post(
                "/execute",
                json={"message": "List files in workspace",
                      "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "spark_llm"},
            )
        assert resp.status_code == 200
        fwd_s5.assert_called_once()
        fwd_s2.assert_not_called()

        kwargs = fwd_s5.call_args.kwargs
        assert kwargs["profile_alias"] == "local2.vllm.qwen332b"
        assert kwargs["model_handle"] == "nvidia/Qwen3-32B-NVFP4"
        assert "model_id" not in kwargs, "Legacy model_id key must be gone"

        bundle = kwargs["bundle"]
        assert bundle["profile"]["profile_alias"] == "local2.vllm.qwen332b"
        assert bundle["profile"]["model_handle"] == "nvidia/Qwen3-32B-NVFP4"


class TestM2ToS2Flow:
    """Chat path — Ollama profile routes to forward_to_s2_ollama."""

    def test_ollama_profile_routes_to_s2_ollama(self, m2_client):
        profile = _mock_ollama_profile()
        ollama_instance = _instance_ollama()
        store = _store_with(profile, ollama_instance=ollama_instance)
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.forward_to_s2_ollama",
                   new_callable=AsyncMock,
                   return_value={"content": "Hello from Ollama",
                                 "model": "qwen2.5:32b",
                                 "tokens": {}}) as fwd_ollama, \
             patch("Gepetto.M2.service.forward_to_s5") as fwd_s5:
            resp = m2_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.ollama.qwen25"},
            )
        assert resp.status_code == 200
        fwd_ollama.assert_awaited_once()
        fwd_s5.assert_not_called()


class TestM2WorkerUnavailable:
    """Concept §3.1: S5-offline is a hard error, not graceful degradation.

    Mirrors TestDecideRouteS5Online in M2/tests/test_execution_router.py at
    the TestClient level — verifies the full /execute stack returns 503.
    """

    def test_s5_offline_returns_503_worker_unavailable(self, m2_client):
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=False):
            resp = m2_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "spark_llm"},
            )
        assert resp.status_code == 503
        assert "worker_unavailable" in resp.json()["reason"]


# ============================================================================
# AD-3.8: Thin router boundary — no EC.workerbee imports anywhere in M2
# ============================================================================


class TestThinRouterBoundaryComprehensive:
    """Scan ALL M2 Python files for EC.workerbee imports."""

    def test_no_workerbee_imports_in_any_m2_file(self):
        m2_dir = Path(__file__).parent.parent.parent.parent.parent / "M2"
        violations: list[str] = []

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
            "AD-3.8 VIOLATION — M2 imports EC.workerbee:\n"
            + "\n".join(violations)
        )
