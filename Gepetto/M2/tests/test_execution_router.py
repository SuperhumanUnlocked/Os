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
#   Unit tests for M2 execution routing (BL-032 AP-c1a): triple-AND
#   worker eligibility, graceful degradation, S5 unavailable error,
#   forward payload shape, thin-router boundary. Integration tests for
#   /execute are skipped until AP-c1a Step 4 (service.py rewrite).
# DocID: "m2-test-execrouter-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.ExecutionRouter"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:httpx@0.27.0"
# ---

"""
Tests for BL-032 AP-c1a — Execution Router.

Coverage:
  - decide_route: all four legs of the worker-eligibility triple-AND
  - decide_route: graceful degradation vs explicit error
  - forward_to_s5: payload carries profile_alias + model_handle
  - forward_to_s5: bootstrap separate from governance bundle
  - forward_to_s2: Heavy chat payload shape (HeavyChatRequest)
  - S5 health check
  - Thin-router boundary: no EC.workerbee imports anywhere in M2

Integration (/execute endpoint) tests are deferred to AP-c1a Step 4
(service.py rewrite). The class TestExecuteEndpoint below is an empty
skeleton marked @pytest.mark.skip to make the TODO visible in pytest
output without producing failures.
"""

import ast
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.M2.flow.execution_router import (
    RoutingDecision,
    check_s5_available,
    decide_route,
    forward_to_s2,
    forward_to_s5,
)


# ============================================================================
# Fixtures
# ============================================================================


def _instance_worker(**overrides) -> InstanceWithProfile:
    """Running worker-eligible Heavy instance (tools=true, worker_capable=true)."""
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


def _instance_chat_only(**overrides) -> InstanceWithProfile:
    """Running Ollama-style instance (tools=false)."""
    defaults = dict(
        profile_id=2,
        last_updated="2026-04-19T00:00:00Z",
        registered_at="2026-04-19T00:00:00Z",
        runtime_status="idle",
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
# decide_route — Precondition: no running instance
# ============================================================================


class TestDecideRouteNoInstance:

    def test_none_instance_is_error(self):
        decision = decide_route(
            instance=None,
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "error"
        assert "no Heavy instance" in decision.reason


# ============================================================================
# decide_route — Triple-AND Leg 3: profile.capabilities.tools
# ============================================================================


class TestDecideRouteToolsCapability:

    def test_tools_false_routes_to_s2(self):
        """Leg 3 false → graceful degradation to chat."""
        decision = decide_route(
            instance=_instance_chat_only(),
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=None,
            max_tokens=None,
        )
        assert decision.target == "s2"
        assert "capabilities.tools=false" in decision.reason
        assert decision.bundle is None


# ============================================================================
# decide_route — Triple-AND Leg 1: profile.worker_capable
# ============================================================================


class TestDecideRouteWorkerCapable:

    def test_worker_capable_false_routes_to_s2(self):
        """Leg 1 false → graceful degradation to chat."""
        instance = _instance_worker(worker_capable=False)
        decision = decide_route(
            instance=instance,
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "s2"
        assert "worker_capable=false" in decision.reason
        assert decision.bundle is None


# ============================================================================
# decide_route — Triple-AND Leg 2: client.worker_authorized
# ============================================================================


class TestDecideRouteClientAuthorized:

    def test_unauthorized_client_routes_to_s2(self):
        """Leg 2 false → graceful degradation to chat (MK gate)."""
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="claude_desktop",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "s2"
        assert "not worker_authorized" in decision.reason
        assert decision.bundle is None

    def test_unknown_client_routes_to_s2(self):
        """Fail-closed: unknown client → chat path."""
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="nobody",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "s2"
        assert "not worker_authorized" in decision.reason


# ============================================================================
# decide_route — Triple-AND Leg 4: s5_online (explicit error, not chat)
# ============================================================================


class TestDecideRouteS5Online:

    def test_s5_offline_is_error_not_chat(self):
        """Leg 4 false → hard error (AD-3.7), not graceful degradation."""
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=False,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "error"
        assert "worker_unavailable" in decision.reason


# ============================================================================
# decide_route — All legs true → S5 with bundle
# ============================================================================


class TestDecideRouteGreenPath:

    def test_all_legs_true_routes_to_s5(self):
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        assert decision.target == "s5"
        assert decision.bundle is not None

    def test_bundle_structure(self):
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=32768,
            max_tokens=4096,
        )
        b = decision.bundle
        assert set(b.keys()) == {"profile", "permissions", "limits"}
        assert b["profile"]["profile_alias"] == "local2.vllm.qwen332b"
        assert b["profile"]["model_handle"] == "nvidia/Qwen3-32B-NVFP4"
        assert b["profile"]["capabilities"] == ["chat", "worker"]
        assert b["profile"]["selected_context_limit"] == 32768
        assert b["profile"]["max_tokens"] == 4096
        assert "access_list" in b["permissions"]["allowed_tools"]
        assert b["limits"]["max_turns"] == 15

    def test_s5_without_context_and_tokens_is_internal_error(self):
        """Programmer error: caller forgot to supply mandatory S5 inputs."""
        decision = decide_route(
            instance=_instance_worker(),
            clients_cfg=CLIENTS,
            client_id="spark_llm",
            worker_policy=WORKER_POLICY,
            s5_online=True,
            selected_context_limit=None,
            max_tokens=None,
        )
        assert decision.target == "error"
        assert "internal" in decision.reason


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
        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is True

    @pytest.mark.asyncio
    async def test_unhealthy(self):
        mock_client = AsyncMock()
        mock_client.get.side_effect = Exception("down")
        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is False


# ============================================================================
# forward_to_s5 — Payload shape (BL-032 AP-c1a)
# ============================================================================


class TestForwardToS5Payload:
    """Payload carries profile_alias + model_handle; legacy model_id is gone."""

    def test_payload_has_profile_alias_and_model_handle(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
            )
            payload = mock_post.call_args.kwargs.get("json")
            assert payload["profile_alias"] == "local2.vllm.qwen332b"
            assert payload["model_handle"] == "nvidia/Qwen3-32B-NVFP4"
            assert "model_id" not in payload  # Legacy key must be gone

    def test_bootstrap_separate_from_governance(self):
        """AD-3.10: bootstrap is top-level, not nested in governance_bundle."""
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=WORKER_INSTRUCTIONS,
            )
            payload = mock_post.call_args.kwargs.get("json")
            assert "bootstrap" in payload
            assert "governance_bundle" in payload
            assert "bootstrap" not in payload["governance_bundle"]

    def test_no_bootstrap_without_instructions(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                worker_instructions=None,
            )
            payload = mock_post.call_args.kwargs.get("json")
            assert "bootstrap" not in payload

    def test_llm_endpoint_included_when_provided(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   return_value=mock_resp) as mock_post:
            forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr-1",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
                llm_endpoint="http://192.168.50.151:8001",
            )
            payload = mock_post.call_args.kwargs.get("json")
            assert payload["llm_endpoint"] == "http://192.168.50.151:8001"


class TestForwardToS5Errors:

    def test_s5_timeout_returns_error(self):
        import httpx as _httpx
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   side_effect=_httpx.TimeoutException("timeout")):
            result = forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
            )
            assert result["error"] == "s5_timeout"

    def test_s5_500_returns_error(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        with patch("Gepetto.M2.flow.execution_router.httpx.post",
                   return_value=mock_resp):
            result = forward_to_s5(
                s5_base_url="http://s5",
                task="test",
                profile_alias="local2.vllm.qwen332b",
                model_handle="nvidia/Qwen3-32B-NVFP4",
                correlation_id="corr",
                bundle={"profile": {}, "permissions": {}, "limits": {}},
            )
            assert result["error"] == "s5_error"


# ============================================================================
# forward_to_s2 — Heavy chat payload shape
# ============================================================================


class TestForwardToS2Payload:

    def test_payload_matches_heavy_chat_request_schema(self):
        import asyncio

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hello"}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("Gepetto.M2.flow.execution_router.httpx.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            asyncio.run(forward_to_s2("http://localhost:8000", "Test message", "corr-123"))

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
            result = asyncio.run(forward_to_s2("http://localhost:8000", "Test", "corr-456"))
        assert result["error"] == "s2_error"


# ============================================================================
# AD-3.8: Thin router boundary — no EC.workerbee imports
# ============================================================================


class TestThinRouterBoundary:

    def _scan_imports(self, filepath: Path) -> list[str]:
        source = filepath.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imports.append(node.module)
        return imports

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

    def test_clients_policy_no_workerbee_imports(self):
        path = Path(__file__).parent.parent / "policy" / "clients_policy.py"
        imports = self._scan_imports(path)
        violations = [i for i in imports if "workerbee" in i.lower()]
        assert violations == [], f"AD-3.8 violation: clients_policy.py imports {violations}"


# ============================================================================
# /execute integration tests (BL-032 AP-c1a Step 4f)
# ============================================================================

from fastapi.testclient import TestClient

from Gepetto.M2.service import app as service_app


def _mock_heavy_profile(
    profile_alias: str = "local2.vllm.qwen332b",
    device_id: str = "local2",
    runtime: str = "vllm",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    context_allowed: list[int] | None = None,
    max_tokens_default: int | None = 4096,
) -> MagicMock:
    """Profile stand-in with the attributes service.py reads in /execute."""
    p = MagicMock()
    p.profile_alias = profile_alias
    p.device_id = device_id
    p.runtime = runtime
    p.model_handle = model_handle
    p.context_allowed = context_allowed or [2048, 8192, 32768]
    p.max_tokens_default = max_tokens_default
    return p


def _mock_ollama_profile(
    profile_alias: str = "local2.ollama.qwen25",
    model_handle: str = "qwen2.5:32b",
) -> MagicMock:
    p = MagicMock()
    p.profile_alias = profile_alias
    p.device_id = "local2"
    p.runtime = "ollama"
    p.model_handle = model_handle
    p.context_allowed = []
    p.max_tokens_default = None
    return p


@pytest.fixture
def execute_client():
    """TestClient with lifespan bypassed + app.state populated by hand.

    Store is patched per-test via _get_fresh_store; worker_policy /
    clients come from test fixtures set on app.state.
    """
    service_app.state.s5_base_url = "http://127.0.0.1:8300"
    service_app.state.s2_base_url = "http://127.0.0.1:8000"
    service_app.state.agent_url = None
    service_app.state.worker_policy = WORKER_POLICY
    service_app.state.worker_instructions = WORKER_INSTRUCTIONS
    service_app.state.clients = CLIENTS
    return TestClient(service_app)


def _store_with(
    profile: MagicMock | None,
    running_instance: "InstanceWithProfile | None" = None,
    ollama_instance: "InstanceWithProfile | None" = None,
) -> MagicMock:
    """Build a context-manager-aware store mock.

    - get_profile_by_alias → profile (None ⇒ 404 profile_not_found)
    - get_running_heavy_instance → running_instance (None ⇒ 404 no_heavy_running)
    - get_instance_with_profile → ollama_instance (Ollama branch)
    """
    store = MagicMock()
    store.__enter__.return_value = store
    store.__exit__.return_value = False
    store.get_profile_by_alias.return_value = profile
    store.get_running_heavy_instance.return_value = running_instance
    store.get_instance_with_profile.return_value = ollama_instance
    return store


class TestExecuteEndpoint:
    """Integration tests for POST /execute (Concept v1.0.0 §3.2 + §3.7)."""

    # ---- Happy paths ----

    def test_worker_green_path_routes_to_s5(self, execute_client):
        """spark_llm + worker-capable profile + S5 online → forward_to_s5."""
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5",
                   return_value={"termination": "final_answer"}) as fwd_s5, \
             patch("Gepetto.M2.service.forward_to_s2",
                   new_callable=AsyncMock) as fwd_s2:
            resp = execute_client.post(
                "/execute",
                json={"message": "hi", "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "spark_llm"},
            )
        assert resp.status_code == 200
        fwd_s5.assert_called_once()
        fwd_s2.assert_not_called()

    def test_worker_deny_path_routes_to_s2_heavy(self, execute_client):
        """claude_desktop (worker_authorized=false) → graceful degrade to S2."""
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5") as fwd_s5, \
             patch("Gepetto.M2.service.forward_to_s2",
                   new_callable=AsyncMock,
                   return_value={"content": "x", "model": "m", "tokens": {}}) as fwd_s2:
            resp = execute_client.post(
                "/execute",
                json={"message": "hi", "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "claude_desktop"},
            )
        assert resp.status_code == 200
        fwd_s2.assert_awaited_once()
        fwd_s5.assert_not_called()

    def test_chat_only_profile_routes_to_s2_heavy(self, execute_client):
        """worker_capable=true but tools=false → chat path (triple-AND leg 3)."""
        profile = _mock_heavy_profile()
        # Running instance with tools=false
        instance = _instance_worker(
            capabilities_json='{"openai_chat": true, "tools": false}',
        )
        store = _store_with(profile, running_instance=instance)
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5") as fwd_s5, \
             patch("Gepetto.M2.service.forward_to_s2",
                   new_callable=AsyncMock,
                   return_value={"content": "x", "model": "m", "tokens": {}}) as fwd_s2:
            resp = execute_client.post(
                "/execute",
                json={"message": "hi", "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "spark_llm"},
            )
        assert resp.status_code == 200
        fwd_s2.assert_awaited_once()
        fwd_s5.assert_not_called()

    # ---- ExecuteRequest validation ----

    def test_missing_profile_alias_returns_422(self, execute_client):
        """Hard break: no model_id fallback. Pydantic enforces 422."""
        resp = execute_client.post("/execute", json={"message": "hi"})
        assert resp.status_code == 422

    def test_unknown_profile_alias_returns_404(self, execute_client):
        store = _store_with(profile=None)
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store):
            resp = execute_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.vllm.nonexistent"},
            )
        assert resp.status_code == 404
        assert resp.json()["error"] == "profile_not_found"

    # ---- Context Enum (§3.7) ----

    def test_context_not_allowed_returns_400(self, execute_client):
        profile = _mock_heavy_profile(context_allowed=[2048, 8192, 32768])
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store):
            resp = execute_client.post(
                "/execute",
                json={
                    "message": "hi",
                    "profile_alias": "local2.vllm.qwen332b",
                    "context_requested": 10000,
                },
            )
        assert resp.status_code == 400
        body = resp.json()
        assert body["error"] == "context_not_allowed"
        assert body["requested"] == 10000
        assert body["allowed"] == [2048, 8192, 32768]
        assert "correlation_id" in body

    def test_context_requested_valid_flows_into_bundle(self, execute_client):
        """context_requested=8192 ∈ allowed → bundle carries selected_context_limit=8192."""
        profile = _mock_heavy_profile(context_allowed=[2048, 8192, 32768])
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5",
                   return_value={"termination": "final_answer"}) as fwd_s5:
            resp = execute_client.post(
                "/execute",
                json={
                    "message": "hi",
                    "profile_alias": "local2.vllm.qwen332b",
                    "context_requested": 8192,
                },
                headers={"X-Client-Id": "spark_llm"},
            )
        assert resp.status_code == 200
        bundle = fwd_s5.call_args.kwargs["bundle"]
        assert bundle["profile"]["selected_context_limit"] == 8192

    # ---- max_tokens resolution (§3.4 R2) ----

    def test_max_tokens_from_request_wins_over_default(self, execute_client):
        profile = _mock_heavy_profile(max_tokens_default=4096)
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5",
                   return_value={"termination": "final_answer"}) as fwd_s5:
            execute_client.post(
                "/execute",
                json={
                    "message": "hi",
                    "profile_alias": "local2.vllm.qwen332b",
                    "max_tokens": 1024,
                },
                headers={"X-Client-Id": "spark_llm"},
            )
        bundle = fwd_s5.call_args.kwargs["bundle"]
        assert bundle["profile"]["max_tokens"] == 1024

    # ---- Error paths ----

    def test_no_heavy_running_returns_404(self, execute_client):
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=None)
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store):
            resp = execute_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.vllm.qwen332b"},
            )
        assert resp.status_code == 404
        assert resp.json()["error"] == "no_heavy_running"

    def test_ollama_profile_routes_to_s2_ollama(self, execute_client):
        profile = _mock_ollama_profile()
        ollama_instance = _instance_chat_only(runtime_status="running")
        store = _store_with(profile, ollama_instance=ollama_instance)
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.forward_to_s2_ollama",
                   new_callable=AsyncMock,
                   return_value={"content": "hi", "model": "qwen2.5:32b",
                                 "tokens": {}}) as fwd_ollama, \
             patch("Gepetto.M2.service.forward_to_s5") as fwd_s5:
            resp = execute_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.ollama.qwen25"},
            )
        assert resp.status_code == 200
        fwd_ollama.assert_awaited_once()
        fwd_s5.assert_not_called()


# ============================================================================
# Lifespan / worker_instructions loading (BL-032 AP-c1a Step 4f)
# ============================================================================


class TestWorkerInstructionsLoading:
    """Lifespan loads worker_instructions but no longer worker_governance.

    Concept v1.0.0 §2.1: worker_governance.yaml is dissolved — its fields
    migrated to profiles + worker_policy.defaults. The lifespan must NOT
    leave a worker_governance key on app.state. worker_instructions stays
    (AD-3.10 bootstrap).
    """

    def test_worker_instructions_loaded_into_app_state(self):
        """After lifespan runs, app.state.worker_instructions is populated."""
        mock_registry_store = MagicMock()
        mock_registry_store.__enter__.return_value = mock_registry_store
        mock_registry_store.__exit__.return_value = False
        mock_registry_store.count_instances.return_value = 0

        wi = {"version": "1.0.0", "system_prompt": "SP",
              "codebase_overview": "CO"}
        with patch("Gepetto.M2.service._REGISTRY_AVAILABLE", True), \
             patch("Gepetto.M2.service.RegistryStore",
                   return_value=mock_registry_store), \
             patch("Gepetto.EC.registry.store._DEFAULT_DB_PATH") as mock_path, \
             patch("Gepetto.M2.service.load_worker_instructions",
                   return_value=wi), \
             patch("Gepetto.M2.service.load_worker_policy", return_value={}), \
             patch("Gepetto.M2.service.load_clients", return_value={}):
            mock_path.exists.return_value = True
            with TestClient(service_app) as _c:  # triggers lifespan
                assert service_app.state.worker_instructions == wi
                assert service_app.state.worker_instructions["version"] == "1.0.0"

    def test_lifespan_does_not_load_worker_governance(self):
        """app.state must NOT have a worker_governance attribute."""
        mock_registry_store = MagicMock()
        mock_registry_store.__enter__.return_value = mock_registry_store
        mock_registry_store.__exit__.return_value = False
        mock_registry_store.count_instances.return_value = 0

        with patch("Gepetto.M2.service._REGISTRY_AVAILABLE", True), \
             patch("Gepetto.M2.service.RegistryStore",
                   return_value=mock_registry_store), \
             patch("Gepetto.EC.registry.store._DEFAULT_DB_PATH") as mock_path, \
             patch("Gepetto.M2.service.load_worker_instructions",
                   return_value={}), \
             patch("Gepetto.M2.service.load_worker_policy", return_value={}), \
             patch("Gepetto.M2.service.load_clients", return_value={}):
            mock_path.exists.return_value = True
            with TestClient(service_app) as _c:
                assert not hasattr(service_app.state, "worker_governance")

    def test_s5_forward_carries_bootstrap_from_instructions(self, execute_client):
        """Worker green path → forward_to_s5 receives worker_instructions kwarg.

        execute_client fixture sets app.state.worker_instructions to
        WORKER_INSTRUCTIONS; the /execute handler must pass it through
        to forward_to_s5 so bootstrap lands on S5.
        """
        profile = _mock_heavy_profile()
        store = _store_with(profile, running_instance=_instance_worker())
        with patch("Gepetto.M2.service._get_fresh_store", return_value=store), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True), \
             patch("Gepetto.M2.service.forward_to_s5",
                   return_value={"termination": "final_answer"}) as fwd_s5:
            execute_client.post(
                "/execute",
                json={"message": "hi",
                      "profile_alias": "local2.vllm.qwen332b"},
                headers={"X-Client-Id": "spark_llm"},
            )
        assert fwd_s5.call_args.kwargs["worker_instructions"] == WORKER_INSTRUCTIONS
