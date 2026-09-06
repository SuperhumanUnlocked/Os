"""
---
Header_Standard: "V1.4"
Title: "S2 Heavy Status Endpoint Smoke Test"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestApiHeavyStatus"
FilePath: "Gepetto/EC/router/tests/test_api_heavy_status.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Endpoint smoke test for GET /api/heavy/status.
  Pins the live endpoint contract — that the swap to RuntimeStatusUiDTO
  actually serves RuntimeStatusUiDTO-shaped JSON via FastAPI's
  response_model validation.
DocID: "bl051-ap7-gamma-test-api-heavy-status-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
  - "pip:fastapi"
---
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.dtos.ui import RuntimeStatusUiDTO


class _FakeRuntimeManager:
    """Stand-in for RuntimeManager over the /status surface.

    `get_status()` stays the single producer, exactly as on the real manager —
    the handler is a pure projection and reads nothing else. The six control
    accessors are mirrored anyway (BL-143 AP-3) so the stand-in cannot answer
    a question the real object would answer differently: they are served from
    the same dict `get_status()` returns, so the two can never disagree here.
    """

    def __init__(self, status: dict) -> None:
        self._status = status

    def get_status(self) -> dict:
        return dict(self._status)

    # --- Control axis accessors, mirroring RuntimeManager -------------------

    def get_control_state(self) -> str:
        return self._status["control_state"]

    def get_readiness(self) -> str:
        return self._status["readiness"]

    def get_instance_id(self):
        return self._status["instance_id"]

    def can_start(self) -> bool:
        return self._status["can_start"]

    def can_stop(self) -> bool:
        return self._status["can_stop"]

    def can_refresh(self) -> bool:
        return self._status["can_refresh"]


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(heavy_module.router)
    return app


@pytest.fixture(autouse=True)
def _reset_module_di():
    heavy_module.set_runtime_manager(None)
    yield
    heavy_module.set_runtime_manager(None)


class TestHeavyStatusEndpointSwap:
    """Endpoint-level pin for the mediator swap.

    Distinct from the structural DTO mirror test in test_dtos_ui.py:
    that test pins the field set, this one pins the wire contract.
    """

    def test_returns_200_and_runtime_status_ui_dto_shape(self):
        status = {
            "state": "READY",
            "active_profile_id": "vllm-qwen3-8b-fp4",
            "active_runtime": "vllm",
            "since": "2026-05-04T12:14:08+00:00",
            "last_error": None,
            "activity": "serving",
            "health_checks": {"http_ready": True, "model_loaded": True},
            "warnings": [],
            "control_state": "CONTROLLED",
            "readiness": "READY",
            "instance_id": "vllm-qwen3-8b-fp4@7f3c1a",
            "can_start": False,
            "can_stop": True,
            "can_refresh": True,
            "control_diagnostic": None,
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        client = TestClient(_make_app())
        resp = client.get("/api/heavy/status")

        assert resp.status_code == 200
        body = resp.json()

        # Field set must match the mediator DTO exactly.
        assert set(body.keys()) == set(RuntimeStatusUiDTO.model_fields.keys())

        # Spot-check a few values to confirm the body is the manager status.
        assert body["state"] == "READY"
        assert body["active_profile_id"] == "vllm-qwen3-8b-fp4"
        assert body["warnings"] == []

    def test_idle_status_payload_validates(self):
        # Idle case: many fields are None / empty. RuntimeStatusUiDTO
        # has them as Optional, so this must not 500.
        status = {
            "state": "STOPPED",
            "active_profile_id": None,
            "active_runtime": None,
            "since": "2026-05-04T09:02:11+00:00",
            "last_error": None,
            "activity": None,
            "health_checks": None,
            "warnings": [],
            "control_state": "CONTROLLED",
            "readiness": "NOT_READY",
            "instance_id": None,
            "can_start": True,
            "can_stop": False,
            "can_refresh": True,
            "control_diagnostic": None,
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        client = TestClient(_make_app())
        resp = client.get("/api/heavy/status")

        assert resp.status_code == 200
        assert resp.json()["state"] == "STOPPED"

    def test_control_axis_reaches_the_wire(self):
        """BL-143 AP-3: the control facts must actually be served, not merely
        modelled. Pins values through FastAPI's response_model validation."""
        status = {
            "state": "RUNNING",
            "active_profile_id": "vllm-qwen3-8b-fp4",
            "active_runtime": "vllm",
            "since": "2026-05-04T08:41:52+00:00",
            "last_error": None,
            "activity": None,
            "health_checks": None,
            "warnings": [],
            "control_state": "UNRESOLVED",
            "readiness": "INDETERMINATE",
            "instance_id": "vllm-qwen3-8b-fp4@2b90de",
            "can_start": False,
            "can_stop": True,
            "can_refresh": True,
            "control_diagnostic": "vllm-qwen3-8b-fp4[NO_WRITE_INDETERMINATE]: agent unreachable",
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        resp = TestClient(_make_app()).get("/api/heavy/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["control_state"] == "UNRESOLVED"
        assert body["readiness"] == "INDETERMINATE"
        assert body["instance_id"] == "vllm-qwen3-8b-fp4@2b90de"
        # The re-acquisition case: RUNNING, yet not startable — a UI deriving
        # from `state` alone would offer Start here.
        assert body["can_start"] is False
        assert body["can_stop"] is True
        assert body["can_refresh"] is True
        # BL-143 AP-X: WHY the scope is unresolved has to survive the wire too.
        # An UNRESOLVED badge the operator cannot act on is the finding this
        # field closes.
        assert body["control_diagnostic"] == (
            "vllm-qwen3-8b-fp4[NO_WRITE_INDETERMINATE]: agent unreachable"
        )

    def test_a_resolved_scope_serves_no_diagnostic(self):
        """The negative twin: a reason beside CONTROLLED would be a stale claim
        about a scope that is no longer in doubt."""
        status = {
            "state": "STOPPED",
            "active_profile_id": None,
            "active_runtime": None,
            "since": "2026-05-04T09:02:11+00:00",
            "last_error": None,
            "activity": None,
            "health_checks": None,
            "warnings": [],
            "control_state": "CONTROLLED",
            "readiness": "NOT_READY",
            "instance_id": None,
            "can_start": True,
            "can_stop": False,
            "can_refresh": True,
            "control_diagnostic": None,
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        body = TestClient(_make_app()).get("/api/heavy/status").json()
        assert body["control_diagnostic"] is None

    def test_missing_control_axis_from_producer_is_not_served(self):
        """A producer that drops the control axis must fail, not serve a
        plausible-looking default (the fields are required, no defaults)."""
        status = {
            "state": "STOPPED",
            "active_profile_id": None,
            "active_runtime": None,
            "since": "2026-05-04T09:02:11+00:00",
            "last_error": None,
            "activity": None,
            "health_checks": None,
            "warnings": [],
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        with pytest.raises(ValidationError):
            TestClient(_make_app()).get("/api/heavy/status")
