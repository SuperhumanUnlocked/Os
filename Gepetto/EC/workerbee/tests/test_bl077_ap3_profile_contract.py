# ---
# Header_Standard: "V1.4"
# Title: "S5 BL-077 AP-3 Profile Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.WorkerBee.Tests.Bl077Ap3ProfileContract"
# FilePath: "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   End-to-end survival of the BL-077 AP-3 additive profile fields across all
#   four stages (RuntimeInstance -> M2 bundle -> ProfileInfoModel -> ProfileInfo
#   -> run_worker_task) and the fail-closed edge when a bundle carries no
#   context_limit. Per-stage presence is deliberately NOT the assertion: the
#   chain has two silent-drop boundaries (Pydantic drops extras; _to_domain
#   assigns field by field), so only the object handed to run_worker_task proves
#   anything. Lives here, not in M2: AD-3.8 forbids M2 importing EC.workerbee.
# DocID: "s5-test-bl077-ap3-profile-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.WorkerBee.HttpAdapter"
#   - "Gepetto.M2.Policy.GovernanceBundle"
# DependsOn:
#   - "pip:pytest"
#   - "pip:fastapi"
# ---

"""Four-stage survival of the AP-3 profile fields, asserted at the loop boundary."""

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.workerbee.http_adapter import (
    ERROR_INVALID_REQUEST,
    ERROR_MISSING_CONTEXT_LIMIT,
    app,
)
from Gepetto.EC.workerbee.result_envelope import (
    Termination,
    WorkerResult,
)
from Gepetto.M2.policy.governance_bundle import assemble_governance_bundle

TS = "2026-08-12T12:00:00+00:00"

WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
    "tool_permissions": {"internal_2": {"allowed_tools": ["access_list"]}},
}


def _instance(
    *,
    worker_context_limit=32768,
    context_ui_max=32768,
    runtime_status="RUNNING",
    runtime_profile_id="vllm-nemotron-nano30b",
) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        max_seq_len=32768,
        capabilities=json.dumps({"openai_chat": True, "tools": True}),
        runtime_status=runtime_status,
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=4096,
        default_temperature=0.0,
        worker_context_limit=worker_context_limit,
        context_ui_max=context_ui_max,
    )


def _mock_result() -> WorkerResult:
    return WorkerResult(
        task_id="task-ap3",
        correlation_id="corr-ap3",
        model_id="nvidia/Qwen3-8B-NVFP4",
        termination=Termination.FINAL_ANSWER.value,
        total_turns=1,
        total_tool_calls=0,
        total_wall_clock_ms=10,
        messages_array_tokens_final=100,
        tool_call_log=[],
        think_block_count=0,
        think_block_chars_total=0,
        final_answer="ok",
    )


@pytest.fixture
def client():
    app.state.s1_base_url = "http://127.0.0.1:8100"
    app.state.vllm_base_url = "http://127.0.0.1:8001/v1"
    return TestClient(app)


def _post_real_bundle(client, instance, mock_run):
    """Drive the whole chain and return the ProfileInfo that reached the loop.

    The bundle is built by M2's real assembler from a real RuntimeInstance, then
    posted over S5's real HTTP surface. run_worker_task is patched purely to
    capture its argument — every stage between the registry row and the loop
    runs for real, which is the only way a silent drop can be detected.
    """
    mock_run.return_value = _mock_result()
    bundle = assemble_governance_bundle(instance, WORKER_POLICY)
    resp = client.post("/run", json={
        "task": "read M2 and explain",
        "model_id": instance.model_id,
        "correlation_id": "corr-ap3",
        "governance_bundle": bundle,
    })
    return resp, mock_run


# ============================================================================
# A — end-to-end survival, asserted at the loop boundary
# ============================================================================


class TestFieldsReachTheLoop:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_all_three_fields_survive_the_full_chain(self, mock_run, client):
        """RuntimeInstance -> M2 bundle -> Pydantic -> dataclass -> loop.

        Two boundaries in that chain drop unknown fields without erroring, so a
        field can be declared at three of the four stages and still never
        arrive. This asserts arrival only.
        """
        instance = _instance(runtime_profile_id="vllm-nemotron-nano30b")
        resp, mock_run = _post_real_bundle(client, instance, mock_run)

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        assert profile.runtime_profile_id == "vllm-nemotron-nano30b"
        assert profile.runtime_context_ceiling == 32768
        assert profile.runtime_running is True

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_non_running_row_arrives_marked_as_such(self, mock_run, client):
        """Since AP-2 the selected row may not be running; the loop must be able
        to see that rather than assume it."""
        instance = _instance(runtime_status="OFF")
        resp, mock_run = _post_real_bundle(client, instance, mock_run)

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        assert profile.runtime_running is False
        assert profile.runtime_context_ceiling is None

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_resolved_ceiling_survives_the_chain(self, mock_run, client):
        """A row stating 8192 must arrive as 8192 — never widened en route."""
        instance = _instance(worker_context_limit=8192, context_ui_max=32768)
        resp, mock_run = _post_real_bundle(client, instance, mock_run)

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        assert profile.context_limit == 8192

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_bounds_only_row_survives_the_chain(self, mock_run, client):
        """The branch the old fallback could not express: no worker budget, a
        real bounds value, and no 32768 anywhere."""
        instance = _instance(worker_context_limit=None, context_ui_max=16384)
        resp, mock_run = _post_real_bundle(client, instance, mock_run)

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        assert profile.context_limit == 16384

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_a_declared_field_alone_would_not_have_passed_this(self, mock_run, client):
        """Guards the guard: prove the assertion targets the loop-side object,
        not the wire payload. Extras on the wire are dropped silently — as
        `status` has been all along — so a wire-level check proves nothing."""
        instance = _instance()
        resp, mock_run = _post_real_bundle(client, instance, mock_run)

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        # M2 sends `status`; no stage after the wire declares it.
        assert assemble_governance_bundle(instance, WORKER_POLICY)["profile"]["status"]
        assert not hasattr(profile, "status")


# ============================================================================
# Backward compatibility — callers that omit the new fields
# ============================================================================


_LEGACY_BUNDLE = {
    "profile": {
        "model_display_name": "Qwen3-8B-NVFP4",
        "runtime": "vllm",
        "model_id": "nvidia/Qwen3-8B-NVFP4",
        "capabilities": ["chat", "worker"],
        "context_limit": 32768,
        "max_tokens": 4096,
        "temperature": 0.0,
    },
    "permissions": {"allowed_tools": ["access_list"]},
    "limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}


class TestLegacyBundle:

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_omitted_fields_arrive_as_none_not_as_stand_ins(self, mock_run, client):
        """Unknown must stay unknown: a legacy caller states nothing about the
        row, so the loop must not be told `False` or a fabricated id."""
        mock_run.return_value = _mock_result()
        resp = client.post("/run", json={
            "task": "t", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": "corr-ap3", "governance_bundle": _LEGACY_BUNDLE,
        })

        assert resp.status_code == 200
        profile = mock_run.call_args.kwargs["request"].governance_bundle.profile
        assert profile.runtime_profile_id is None
        assert profile.runtime_context_ceiling is None
        assert profile.runtime_running is None


# ============================================================================
# C — absence fails cleanly, and distinguishably
# ============================================================================


class TestMissingContextLimit:

    def _bundle_without_ceiling(self) -> dict:
        instance = _instance(worker_context_limit=None, context_ui_max=None)
        bundle = assemble_governance_bundle(instance, WORKER_POLICY)
        assert "context_limit" not in bundle["profile"]  # premise
        return bundle

    @patch("Gepetto.EC.workerbee.http_adapter.run_worker_task")
    def test_rejected_before_the_loop_runs(self, mock_run, client):
        """Fact 5's fail-closed boundary, preserved: no ceiling means no run."""
        resp = client.post("/run", json={
            "task": "t", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": "corr-ap3",
            "governance_bundle": self._bundle_without_ceiling(),
        })

        assert resp.status_code == 422
        mock_run.assert_not_called()

    def test_surfaces_in_the_ordinary_envelope_with_its_own_code(self, client):
        """Not FastAPI's `{"detail": [...]}` default: S5's `{error, detail}`
        shape, with a code the caller can branch on."""
        resp = client.post("/run", json={
            "task": "t", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": "corr-ap3",
            "governance_bundle": self._bundle_without_ceiling(),
        })
        body = resp.json()

        assert set(body) == {"error", "detail"}
        assert body["error"] == ERROR_MISSING_CONTEXT_LIMIT
        assert "context_limit" in body["detail"]

    def test_distinguishable_from_an_ordinary_malformed_request(self, client):
        """The whole point of the code: a caller must tell 'no ceiling' apart
        from 'your request is wrong'."""
        resp = client.post("/run", json={
            "model_id": "nvidia/Qwen3-8B-NVFP4",   # `task` missing
            "correlation_id": "corr-ap3",
            "governance_bundle": _LEGACY_BUNDLE,
        })
        body = resp.json()

        assert resp.status_code == 422
        assert body["error"] == ERROR_INVALID_REQUEST
        assert body["error"] != ERROR_MISSING_CONTEXT_LIMIT

    def test_wrong_type_is_malformed_not_absent(self, client):
        """A context_limit of the wrong type is a broken request, not a row
        that stated no ceiling — the two must not collapse together."""
        bundle = json.loads(json.dumps(_LEGACY_BUNDLE))
        bundle["profile"]["context_limit"] = "not-a-number"
        resp = client.post("/run", json={
            "task": "t", "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": "corr-ap3", "governance_bundle": bundle,
        })

        assert resp.status_code == 422
        assert resp.json()["error"] == ERROR_INVALID_REQUEST
