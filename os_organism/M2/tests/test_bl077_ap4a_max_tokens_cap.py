"""The max_tokens cap no longer invents a ceiling."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.M2.service import app as m2_app

pytestmark = [
    pytest.mark.os_organism_proof("m2.instance_selection.oracle"),
    pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.m2"),
]

CANON = "44444444-4444-4444-8444-444444444444"
TS = "2026-08-12T12:00:00+00:00"

WORKER_POLICY = {
    "safety_limits": {"max_turns": 15, "max_single_tool_result_chars": 12000},
}


def _row(
    *, worker_context_limit=32768, context_ui_max=32768, default_max_tokens=4096
) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id="vllm-qwen8b-fp4",
        model_id="nvidia/Qwen3-8B-NVFP4",
        runtime="vllm",
        device="spark",
        last_updated=TS,
        registered_at=TS,
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        runtime_status="RUNNING",
        model_display_name="Qwen3-8B-NVFP4",
        worker_capable=True,
        worker_status="recommended",
        default_max_tokens=default_max_tokens,
        default_temperature=0.0,
        worker_context_limit=worker_context_limit,
        context_ui_max=context_ui_max,
    )


@pytest.fixture
def client():
    m2_app.state.worker_policy = WORKER_POLICY
    m2_app.state.worker_instructions = {}
    m2_app.state.s5_base_url = "http://127.0.0.1:8300"
    m2_app.state.s2_base_url = "http://127.0.0.1:8000"
    m2_app.state.agent_url = "http://127.0.0.1:8000"
    return TestClient(m2_app, base_url="http://127.0.0.1")


def _store_for(instance) -> MagicMock:
    store = MagicMock()
    store.list_instances_for_model.return_value = [instance]
    store.get_running_heavy_instance.return_value = instance
    return store


def _execute(client, instance, mock_forward, max_tokens):
    mock_forward.return_value = {"termination": "final_answer", "final_answer": "ok"}
    with patch("os_organism.M2.service._get_fresh_store", return_value=_store_for(instance)):
        resp = client.post("/execute", json={
            "message": "hello",
            "runtime": "vllm",
            "model_id": "nvidia/Qwen3-8B-NVFP4",
            "correlation_id": CANON,
            "max_tokens": max_tokens,
        })
    return resp, mock_forward.call_args.kwargs["bundle"]


class TestCapWithACeiling:
    """A governed context_limit exists — unchanged behaviour."""

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    def test_override_above_the_limit_is_capped(self, mock_forward, _avail, client):
        resp, bundle = _execute(client, _row(), mock_forward, max_tokens=99999)
        assert resp.status_code == 200
        assert bundle["profile"]["max_tokens"] == 32768

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    @pytest.mark.parametrize("max_tokens", [1000, 8192])
    def test_override_below_the_limit_is_honoured(
        self, mock_forward, _avail, client, max_tokens
    ):
        """Below and above the profile default (4096), under the limit."""
        resp, bundle = _execute(client, _row(), mock_forward, max_tokens=max_tokens)
        assert resp.status_code == 200
        assert bundle["profile"]["max_tokens"] == max_tokens

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    def test_cap_uses_the_real_limit_not_a_constant(self, mock_forward, _avail, client):
        """A row stating 8192 must cap at 8192, never at the old 32768."""
        row = _row(worker_context_limit=8192, context_ui_max=8192)
        resp, bundle = _execute(client, row, mock_forward, max_tokens=99999)
        assert resp.status_code == 200
        assert bundle["profile"]["max_tokens"] == 8192


class TestNoCeilingNoFabrication:
    """No governed context_limit — the branch that used to invent 32768."""

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    def test_override_is_dropped_not_capped_at_an_invented_ceiling(
        self, mock_forward, _avail, client
    ):
        row = _row(worker_context_limit=None, context_ui_max=None)
        resp, bundle = _execute(client, row, mock_forward, max_tokens=99999)

        assert resp.status_code == 200
        assert "context_limit" not in bundle["profile"]   # premise (AP-3)
        # The profile's own value stands; the unbounded override is not applied,
        # and no 32768 appears in its place.
        assert bundle["profile"]["max_tokens"] == 4096

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    def test_drop_is_announced(self, mock_forward, _avail, client, caplog):
        row = _row(worker_context_limit=None, context_ui_max=None)
        with caplog.at_level("WARNING", logger="os_organism.M2.service"):
            _execute(client, row, mock_forward, max_tokens=99999)

        assert any("max_tokens override dropped" in m for m in caplog.messages)

    @patch("os_organism.M2.service.check_s5_available", new_callable=AsyncMock, return_value=True)
    @patch("os_organism.M2.service.forward_to_s5")
    def test_no_override_requested_is_untouched(self, mock_forward, _avail, client):
        row = _row(worker_context_limit=None, context_ui_max=None)
        resp, bundle = _execute(client, row, mock_forward, max_tokens=None)
        assert resp.status_code == 200
        assert bundle["profile"]["max_tokens"] == 4096

        # With a ceiling present, an omitted override keeps the profile's own
        # default rather than any other number.
        resp, bundle = _execute(
            client, _row(default_max_tokens=8192), mock_forward, max_tokens=None
        )
        assert resp.status_code == 200
        assert bundle["profile"]["max_tokens"] == 8192
