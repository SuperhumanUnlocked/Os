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

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they run only at T3 or in a manual run.
"""

import ast
import contextlib
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import RUNNING_STATUS
from os_organism.M2.flow.execution_router import (
    RoutingDecision,
    check_s5_available,
    decide_route,
    forward_to_s2,
    forward_to_s5,
)
from os_organism.M2.service import app

pytestmark = [
    pytest.mark.os_organism_proof("m2.s5_forwarding.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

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
    with patch("os_organism.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(app, base_url="http://127.0.0.1")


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
            "os_organism.M2.flow.execution_router.assemble_governance_bundle",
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

    @pytest.mark.parametrize(
        ("inst", "s5_online", "needle", "fold_case"),
        [
            (_ri_worker(worker_capable=False), False, "worker_capable=False", False),
            (_ri_worker(worker_status="paused"), False, "paused", False),
            # Ollama → chat path, never worker
            (_ri_chat_only(), True, "ollama", True),
        ],
        ids=["worker_capable_false_routes_to_s2", "paused_model_routes_to_s2", "ollama_routes_to_s2"],
    )
    def test_worker_capable_false_routes_to_s2(self, inst, s5_online, needle, fold_case):
        """worker_capable=False, paused or Ollama → chat path."""
        decision = decide_route(inst, WORKER_POLICY, s5_online=s5_online, worker_tools=_tools)
        assert decision.target == "s2"
        reason = decision.reason.lower() if fold_case else decision.reason
        assert needle in reason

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


@pytest.mark.tier_b
class TestS5HealthCheck:

    @pytest.mark.asyncio
    @pytest.mark.parametrize(("status", "healthy"), [(200, True), (503, False)])
    async def test_healthy(self, status, healthy):
        mock_resp = MagicMock()
        mock_resp.status_code = status
        mock_client = AsyncMock()
        mock_client.get.return_value = mock_resp
        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is healthy

    @pytest.mark.asyncio
    async def test_unhealthy(self):
        mock_client = AsyncMock()
        mock_client.get.side_effect = Exception("down")
        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            assert await check_s5_available("http://s5") is False


# ============================================================================
# /execute endpoint integration
# ============================================================================


class TestExecuteEndpoint:

    @patch("os_organism.M2.service.forward_to_s5")
    @patch("os_organism.M2.service.decide_route")
    def test_worker_routes_to_s5(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(
            target="s5", reason="worker", bundle={"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}}
        )
        mock_fwd.return_value = {"termination": "final_answer", "final_answer": "done"}

        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200
        assert resp.json()["termination"] == "final_answer"

    @patch("os_organism.M2.service.forward_to_s5")
    @patch("os_organism.M2.service.decide_route")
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

    @patch("os_organism.M2.service.forward_to_s5")
    @patch("os_organism.M2.service.decide_route")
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

    @patch("os_organism.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("os_organism.M2.service.decide_route")
    def test_chat_routes_to_s2(self, mock_decide, mock_fwd, client):
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"content": "Hello from S2", "model": "test", "tokens": {}}

        resp = client.post("/execute", json={"message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON})
        assert resp.status_code == 200
        body = resp.json()
        assert body["kind"] == "chat"
        assert body["content"] == "Hello from S2"
        assert body["runtime"] == "vllm"

    @patch("os_organism.M2.service.forward_to_s2", new_callable=AsyncMock)
    @patch("os_organism.M2.service.decide_route")
    def test_chat_forwards_conversation_history_to_s2(self, mock_decide, mock_fwd, client):
        """Heavy chat answers in context only if S2 receives the full history."""
        history = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Hi there!"},
            {"role": "user", "content": "What is 2+2?"},
        ]
        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_fwd.return_value = {"content": "4", "model": "test", "tokens": {}}

        resp = client.post("/execute", json={
            "message": "What is 2+2?", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON, "messages": history,
        })
        assert resp.status_code == 200
        assert mock_fwd.call_args.kwargs["messages"] == history

    @patch("os_organism.M2.service.decide_route")
    def test_s2_timeout_reaches_caller_as_504(self, mock_decide, client):
        """A timed-out S2 call is a gateway timeout (504), not an upstream error (502)."""
        import httpx2 as _httpx2

        mock_decide.return_value = RoutingDecision(target="s2", reason="chat-only", bundle=None)
        mock_client = AsyncMock()
        mock_client.post.side_effect = _httpx2.TimeoutException("timeout")

        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            resp = client.post("/execute", json={
                "message": "test", "runtime": "vllm", "model_id": "nvidia/Qwen3-8B-NVFP4",
                "correlation_id": CANON,
            })
        assert resp.status_code == 504
        assert resp.json()["error"] == "s2_timeout"


# ============================================================================
# transport-error unification + HTTP status correction
# ============================================================================


@pytest.mark.tier_b
class TestExecuteTransportErrors:
    """Transport errors return the unified ExecuteErrorDTO + corrected 5xx.

    Pre-AP-3 these returned on HTTP 200. Each test asserts BOTH the corrected
    status and the unified body shape. Coverage spans all three forward
    families (S5, S2-heavy, S2-Ollama) per the IST-widened error surface.
    """

    _S5_BUNDLE = {"profile": {"context_limit": 32768}, "permissions": {}, "limits": {}}
    _S5 = RoutingDecision(target="s5", reason="worker", bundle=_S5_BUNDLE)
    _S2 = RoutingDecision(target="s2", reason="chat", bundle=None)

    @pytest.mark.parametrize(
        ("forward", "decision", "runtime", "error", "category", "detail", "status"),
        [
            ("forward_to_s5", _S5, "vllm", "s5_timeout", "timeout", "S5 /run timed out", 504),
            ("forward_to_s5", _S5, "vllm", "s5_unreachable", "unreachable", "conn refused", 502),
            ("forward_to_s5", _S5, "vllm", "s5_error", "upstream_error", "HTTP 500", 502),
            ("forward_to_s2", _S2, "vllm", "s2_timeout", "timeout", "S2 timed out", 504),
            ("forward_to_s2", _S2, "vllm", "s2_unreachable", "unreachable", "x", 502),
            ("forward_to_s2_ollama", None, "ollama", "s2_ollama_timeout", "timeout",
             "ollama timed out", 504),
            ("forward_to_s2_ollama", None, "ollama", "s2_ollama_unreachable", "unreachable",
             "x", 502),
        ],
        ids=[
            "s5_timeout_returns_504",
            "s5_unreachable_returns_502",
            "s5_upstream_error_returns_502",
            "s2_timeout_returns_504",
            "s2_unreachable_returns_502",
            "ollama_timeout_returns_504",
            "ollama_unreachable_returns_502",
        ],
    )
    def test_s5_timeout_returns_504(
        self, forward, decision, runtime, error, category, detail, status, client,
    ):
        model_id = "qwen2.5:32b" if runtime == "ollama" else "nvidia/Qwen3-8B-NVFP4"
        new_callable = MagicMock if forward == "forward_to_s5" else AsyncMock
        with contextlib.ExitStack() as stack:
            mock_fwd = stack.enter_context(
                patch(f"os_organism.M2.service.{forward}", new_callable=new_callable))
            if decision is not None:
                stack.enter_context(
                    patch("os_organism.M2.service.decide_route", return_value=decision))
            mock_fwd.return_value = {"error": error, "error_category": category, "detail": detail}
            resp = client.post("/execute", json={
                "message": "t", "runtime": runtime, "model_id": model_id,
                "correlation_id": CANON,
            })
        assert resp.status_code == status
        body = resp.json()
        assert body["kind"] == "error"
        assert body["error"] == error
        assert body["reason"] == detail
        # the forward dict carries no correlation_id -> handler value is injected
        assert body["correlation_id"] == CANON


# ============================================================================
# Governance bundle content validation
# ============================================================================


class TestGovernanceBundleContent:

    def test_bundle_capabilities_are_semantic(self):
        """Bundle capabilities should be ['chat', 'worker'], not raw S0 keys."""
        decision = decide_route(_ri_worker(), WORKER_POLICY, s5_online=True, worker_tools=_tools)
        assert decision.bundle["profile"]["capabilities"] == ["chat", "worker"]


@pytest.mark.tier_b
class TestForwardToS5Errors:

    @staticmethod
    def _http_500():
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = "Internal Server Error"
        return {"return_value": mock_resp}

    @staticmethod
    def _timeout():
        import httpx2 as _httpx2
        return {"side_effect": _httpx2.TimeoutException("timeout")}

    @pytest.mark.parametrize(
        ("post_kwargs", "error", "category"),
        [
            ("_timeout", "s5_timeout", "timeout"),
            ("_http_500", "s5_error", "upstream_error"),
        ],
        ids=["s5_timeout_returns_error", "s5_500_returns_error"],
    )
    def test_s5_timeout_returns_error(self, post_kwargs, error, category):
        with patch(
            "os_organism.M2.flow.execution_router.httpx2.post", **getattr(self, post_kwargs)(),
        ):
            result = forward_to_s5("http://s5", "test", "nvidia/X", "corr", {"profile": {}})
            assert result["error"] == error
            assert result["error_category"] == category


# ============================================================================
# AD-3.10: Bootstrap separate from governance
# ============================================================================


@pytest.mark.tier_b
class TestBootstrapInForward:

    def test_forward_includes_bootstrap(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"termination": "final_answer"}

        with patch("os_organism.M2.flow.execution_router.httpx2.post", return_value=mock_resp) as mock_post:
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

        with patch("os_organism.M2.flow.execution_router.httpx2.post", return_value=mock_resp) as mock_post:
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


@pytest.mark.tier_b
class TestForwardToS2Payload:
    """forward_to_s2 is async with httpx2.AsyncClient."""

    def test_payload_matches_heavy_chat_request_schema(self):
        import asyncio

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"content": "Hello"}

        mock_client = AsyncMock()
        mock_client.post.return_value = mock_resp

        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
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

        with patch("os_organism.M2.flow.execution_router.httpx2.AsyncClient") as MockAC:
            MockAC.return_value.__aenter__.return_value = mock_client
            result = asyncio.run(
                forward_to_s2("http://localhost:8000", "Test", "corr-456")
            )
        assert result["error"] == "s2_error"
        assert result["detail"] == "S2 returned HTTP 503"
        assert result["error_category"] == "upstream_error"


# ============================================================================
# AD-3.8: Thin router boundary — no EC.workerbee imports
# ============================================================================


@pytest.mark.tier_b
@pytest.mark.os_organism_proof("m2.thin_boundary_sentinel.oracle")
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

    @pytest.mark.parametrize(
        "relpath",
        [
            "service.py",
            "flow/execution_router.py",
            "policy/governance_bundle.py",
        ],
        ids=[
            "service_no_workerbee_imports",
            "execution_router_no_workerbee_imports",
            "governance_bundle_no_workerbee_imports",
        ],
    )
    def test_execution_router_no_workerbee_imports(self, relpath):
        path = Path(__file__).parent.parent / relpath
        imports = self._scan_imports(path)
        violations = [i for i in imports if "workerbee" in i.lower()]
        assert violations == [], f"AD-3.8 violation: M2/{relpath} imports {violations}"


# ============================================================================
# Worker Instructions Loading (AD-3.10)
# ============================================================================


class TestWorkerInstructionsLoading:

    def test_load_valid_instructions(self, tmp_path):
        from os_organism.M2.service import load_worker_instructions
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
        from os_organism.M2.service import load_worker_instructions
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
        from os_organism.M2 import caller_gate
        from os_organism.M2.policy.governance_bundle import WORKER_CLIENT_ID
        from os_organism.MK.governance.store import MKStore
        from os_organism.MK.governance.testing import (
            SlotActivation,
            provision_test_governance_db,
        )
        from os_organism.MK.governance.tooling import GovernanceTooling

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
        from os_organism.M2 import service
        decision = decide_route(
            _ri_worker(), WORKER_POLICY, s5_online=True,
            worker_tools=service._resolve_worker_tools,
        )
        assert decision.target == "s5"
        return decision.bundle["permissions"]["allowed_tools"]

    def test_full_grant_is_the_whole_worker_channel(self, governance, monkeypatch):
        """Also BL-194 B0-2a: the projection this route builds holds the MK
        system-permission declaration (through the store it is given), so a
        stored auto Observer entry of the Worker -- written directly, no
        production path writes one -- projects no Observer action."""
        import sqlite3
        from contextlib import closing

        from os_organism.M2 import service
        from os_organism.M2.policy.capability_gate import CapabilityProjection
        from os_organism.MK.governance.models import grants_to_json

        built = []

        class _Recording(CapabilityProjection):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                built.append(self)

        monkeypatch.setattr(service, "CapabilityProjection", _Recording)
        with closing(sqlite3.connect(governance.db_path)) as conn:
            conn.execute("UPDATE clients SET grants = ? WHERE client_id = 'internal_2'", (grants_to_json({
                "file_access": {"read": "auto", "write": "confirmation"},
                "observer_control": {"request_scan": "auto", "configure_schedule": "auto"},
            }),))
            conn.commit()
        tools = self._bundle_tools()
        assert tools == service.worker_channel_tools()
        [projection] = built
        assert projection.system_policy_reason is None
        assert dict(projection.system_grants["observer_control"].kinds) == {
            "request_scan": "auto", "configure_schedule": "auto"}
        assert {"observer_request_scan", "observer_configure_schedule"}.isdisjoint(tools)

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

        from os_organism.EC.contracts.capability_manifest import MANIFEST
        from os_organism.M2 import service
        from os_organism.M2.policy.capability_gate import (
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

    def test_a_productive_refusal_at_the_projection_is_the_canonical_503(
        self, tmp_path, monkeypatch, client
    ):
        """A governance store on a productive root this code may not use is
        not a routing outcome: `decide_route` used to fold it into an `error`
        route. Through POST /execute it now reaches M2's productive-refusal
        handler (503, `refusal_payload`), and neither S5 nor chat runs."""
        from os_organism.M2 import caller_gate, service
        from os_organism.MK.governance.store import MKStore
        from os_organism.MK.governance.testing import make_test_governance_db
        from os_organism.persistence.tests.test_state_root import mark_state_root

        root = tmp_path / "prod-state"
        (root / "governance").mkdir(parents=True)
        db = make_test_governance_db(root / "governance")
        mark_state_root(root)
        monkeypatch.setattr(caller_gate, "_get_mk_store", lambda: MKStore(db))

        async def _online(_url):
            return True

        def _tripwire(name):
            def _hit(*_a, **_k):
                raise AssertionError(f"{name} reached after a productive refusal")
            return _hit

        monkeypatch.setattr(service, "check_s5_available", _online)
        monkeypatch.setattr(service, "forward_to_s5", _tripwire("forward_to_s5"))
        monkeypatch.setattr(service, "forward_to_s2", _tripwire("forward_to_s2"))

        resp = client.post("/execute", json={
            "message": "list files", "runtime": "vllm",
            "model_id": "nvidia/Qwen3-8B-NVFP4", "correlation_id": CANON,
        })
        assert resp.status_code == 503, resp.text
        body = resp.json()
        assert body["code"] == "NOT_PRODUCTION_ROOT"
        assert body["detail"].startswith(str(db))


@pytest.mark.parametrize("elapsed, expected", [(181, 200), (1861, 504)])
def test_long_heavy_forward_elapsed(client, monkeypatch, elapsed, expected):
    import asyncio
    import json

    from os_organism.M2 import service
    from os_organism.M2.flow import execution_router as forwarding

    row = _ri_worker(worker_capable=False, context_ui_max=262144)
    store = MagicMock()
    store.list_instances_for_model.return_value = [row]
    monkeypatch.setattr(service, "_get_fresh_store", lambda: store)
    monkeypatch.setattr(service, "check_s5_available", AsyncMock(return_value=False))
    content = "λ" * 253685
    attempts = []

    class Transport:
        def __init__(self, timeout):
            assert timeout.read == 1860 and timeout.connect == 180

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            pass

        async def post(self, url, *, content, headers):
            attempts.append(json.loads(content))
            assert headers["X-Os-Profile"] == row.runtime_profile_id
            loop = asyncio.get_running_loop()
            now = loop.time()
            with patch.object(loop, "time", return_value=now + elapsed):
                await asyncio.sleep(0)
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            return MagicMock(status_code=200, json=lambda: dict(content="done", model=row.model_id,
                                                                tokens=dict(prompt=253685, completion=1, total=253686)))

    monkeypatch.setattr(forwarding.httpx2, "AsyncClient", Transport)
    result = client.post("/execute", json=dict(message=content, model_id=row.model_id, runtime="vllm",
                                              correlation_id=CANON, max_tokens=8192))
    assert result.status_code == expected, result.text[:200]
    assert attempts == [dict(messages=[dict(role="user", content=content)], max_tokens=8192)]
