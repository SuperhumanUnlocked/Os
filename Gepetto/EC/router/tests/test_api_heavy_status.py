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
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Endpoint smoke test for GET /api/heavy/status (BL-051 AP-7 7-γ).
  The DTO mirror test in test_dtos_ui.py pins the field set against
  the legacy HeavyStatusResponse; this test pins the live endpoint
  contract — that the swap to RuntimeStatusUiDTO actually serves
  RuntimeStatusUiDTO-shaped JSON via FastAPI's response_model
  validation.
DocID: "bl051-ap7-gamma-test-api-heavy-status-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
  - "pip:fastapi@0.104.1"
---

Endpoint smoke test for GET /api/heavy/status post-mediator-switch.
"""

from __future__ import annotations

from typing import Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.dtos.ui import RuntimeStatusUiDTO


class _FakeRuntimeManager:
    """Stand-in for RuntimeManager exposing only get_status()."""

    def __init__(self, status: dict) -> None:
        self._status = status

    def get_status(self) -> dict:
        return dict(self._status)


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
    """Endpoint-level pin for the AP-7 7-γ mediator swap.

    Distinct from the structural DTO mirror test in test_dtos_ui.py:
    that test pins the field set, this one pins the wire contract.
    """

    def test_returns_200_and_runtime_status_ui_dto_shape(self):
        status = {
            "state": "running",
            "active_profile_id": "vllm-qwen3-8b-fp4",
            "active_runtime": "vllm",
            "since": "2026-05-04T12:14:08+00:00",
            "last_error": None,
            "activity": "serving",
            "health_checks": {"http_ready": True, "model_loaded": True},
            "warnings": [],
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        client = TestClient(_make_app())
        resp = client.get("/api/heavy/status")

        assert resp.status_code == 200
        body = resp.json()

        # Field set must match the mediator DTO exactly.
        assert set(body.keys()) == set(RuntimeStatusUiDTO.model_fields.keys())

        # Spot-check a few values to confirm the body is the manager status.
        assert body["state"] == "running"
        assert body["active_profile_id"] == "vllm-qwen3-8b-fp4"
        assert body["warnings"] == []

    def test_idle_status_payload_validates(self):
        # Idle case: many fields are None / empty. RuntimeStatusUiDTO
        # has them as Optional, so this must not 500.
        status = {
            "state": "idle",
            "active_profile_id": None,
            "active_runtime": None,
            "since": "2026-05-04T09:02:11+00:00",
            "last_error": None,
            "activity": None,
            "health_checks": None,
            "warnings": [],
        }
        heavy_module.set_runtime_manager(_FakeRuntimeManager(status))

        client = TestClient(_make_app())
        resp = client.get("/api/heavy/status")

        assert resp.status_code == 200
        assert resp.json()["state"] == "idle"
