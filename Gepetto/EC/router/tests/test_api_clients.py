"""
---
Header_Standard: "V1.4"
Title: "S2 Clients API Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestApiClients"
FilePath: "Gepetto/EC/router/tests/test_api_clients.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Tests for GET /api/clients/{slot_id}/status (BL-051 AP-7 7-γ).
  Covers DTO shape, filter+sort behaviour, OFF exclusion, MK lookup
  for display_name, unknown-slot fallback (None display_name), and
  module-level DI isolation for both stores.
DocID: "bl051-ap7-gamma-test-api-clients-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
  - "pip:fastapi@0.104.1"
---

Tests for GET /api/clients/{slot_id}/status.
"""

from __future__ import annotations

import json
from typing import List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router.api import clients as clients_module
from Gepetto.MK.governance.models import Client


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _FakeRegistryStore:

    def __init__(self, instances: List[RuntimeInstance]) -> None:
        self._instances = instances

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)


class _FakeMKStore:

    def __init__(self, clients: dict) -> None:
        self._clients = clients

    def get_client(self, client_id: str) -> Optional[Client]:
        return self._clients.get(client_id)


def _make_instance(**overrides) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="vllm-qwen3-8b-fp4",
        model_id="qwen3-8b",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03T12:14:08+00:00",
        registered_at="2026-05-01T09:00:00+00:00",
        client_id="internal_2",
        max_seq_len=32768,
        worker_capable=True,
        context_max_technical=32768,
        context_ui_max=32768,
        max_context_ui_value=16384,
        max_context_ui_min=4096,
        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_ui_value=0.85,
        kv_cache_budget_ui_min=0.10,
        kv_cache_dtype="fp8_e4m3",
        kv_cache_dtype_allowed=json.dumps(["auto", "fp8_e4m3"]),
        kv_cache_dtype_ui_value="fp8_e4m3",
        worker_context_limit=16384,
        worker_context_ui_value=8192,
        runtime_status="RUNNING",
        runtime_status_since="2026-05-03T12:14:08+00:00",
    )
    base.update(overrides)
    return RuntimeInstance(**base)


def _make_client(
    client_id: str = "internal_2",
    display_name: Optional[str] = "Spark",
) -> Client:
    return Client(
        client_id=client_id,
        display_name=display_name,
        client_type="internal",
        policy_role=None,
        visible_in_ui=True,
        active_profile_id=None,
        max_lines=None,
        max_bytes=None,
        allow_full_file=False,
        read_auto_approve=False,
        write_auto_approve=False,
        ollama_authorized=False,
        worker_authorized=False,
        governance_authorized=False,
        registry_authorized=False,
        description=None,
        workspace_root=None,
    )


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(clients_module.router)
    return app


@pytest.fixture(autouse=True)
def _reset_module_di():
    clients_module.set_registry_store(None)
    clients_module.set_mk_store(None)
    yield
    clients_module.set_registry_store(None)
    clients_module.set_mk_store(None)


# ---------------------------------------------------------------------------
# 1. Basic shape
# ---------------------------------------------------------------------------

class TestEndpointShape:

    def test_returns_client_runtime_status_dto(self):
        instances = [
            _make_instance(
                runtime_profile_id="vllm-a",
                client_id="internal_2",
                runtime_status="RUNNING",
            ),
        ]
        clients_module.set_registry_store(_FakeRegistryStore(instances))
        clients_module.set_mk_store(_FakeMKStore({"internal_2": _make_client()}))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["client_id"] == "internal_2"
        assert body["display_name"] == "Spark"
        assert isinstance(body["active_profiles"], list)
        assert len(body["active_profiles"]) == 1
        assert body["active_profiles"][0]["profile_id"] == "vllm-a"
        assert body["active_profiles"][0]["runtime_status"] == "RUNNING"


# ---------------------------------------------------------------------------
# 2. Filtering
# ---------------------------------------------------------------------------

class TestFiltering:

    def test_filters_by_client_id(self):
        instances = [
            _make_instance(
                runtime_profile_id="vllm-mine",
                client_id="internal_2",
                runtime_status="RUNNING",
            ),
            _make_instance(
                runtime_profile_id="vllm-other",
                client_id="internal_3",
                runtime_status="RUNNING",
            ),
        ]
        clients_module.set_registry_store(_FakeRegistryStore(instances))
        clients_module.set_mk_store(_FakeMKStore({"internal_2": _make_client()}))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        ids = {p["profile_id"] for p in resp.json()["active_profiles"]}
        assert ids == {"vllm-mine"}

    def test_excludes_off_profiles(self):
        instances = [
            _make_instance(
                runtime_profile_id="vllm-on",
                runtime_status="RUNNING",
            ),
            _make_instance(
                runtime_profile_id="vllm-off",
                runtime_status="OFF",
            ),
        ]
        clients_module.set_registry_store(_FakeRegistryStore(instances))
        clients_module.set_mk_store(_FakeMKStore({"internal_2": _make_client()}))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        ids = {p["profile_id"] for p in resp.json()["active_profiles"]}
        assert ids == {"vllm-on"}

    def test_active_profiles_sorted_by_profile_id(self):
        instances = [
            _make_instance(
                runtime_profile_id="z-profile", runtime_status="RUNNING",
            ),
            _make_instance(
                runtime_profile_id="a-profile", runtime_status="RUNNING",
            ),
        ]
        clients_module.set_registry_store(_FakeRegistryStore(instances))
        clients_module.set_mk_store(_FakeMKStore({"internal_2": _make_client()}))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        ids = [p["profile_id"] for p in resp.json()["active_profiles"]]
        assert ids == ["a-profile", "z-profile"]


# ---------------------------------------------------------------------------
# 3. MK lookup behaviour
# ---------------------------------------------------------------------------

class TestMKLookup:

    def test_unknown_slot_returns_dto_with_null_display_name(self):
        # MK doesn't know the slot — endpoint must NOT 404, returns DTO
        # with display_name=null and empty active_profiles.
        clients_module.set_registry_store(_FakeRegistryStore([]))
        clients_module.set_mk_store(_FakeMKStore({}))  # no client rows

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_5/status")

        assert resp.status_code == 200
        body = resp.json()
        assert body["client_id"] == "internal_5"
        assert body["display_name"] is None
        assert body["active_profiles"] == []

    def test_known_slot_returns_display_name(self):
        clients_module.set_registry_store(_FakeRegistryStore([]))
        clients_module.set_mk_store(_FakeMKStore({
            "internal_2": _make_client(display_name="Spark"),
        }))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        assert resp.json()["display_name"] == "Spark"


# ---------------------------------------------------------------------------
# 4. Module DI isolation
# ---------------------------------------------------------------------------

class TestModuleDIIsolation:

    def test_503_when_registry_store_not_set(self):
        # MKStore set but RegistryStore missing.
        clients_module.set_mk_store(_FakeMKStore({}))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        assert resp.status_code == 503
        assert "RegistryStore not initialized" in resp.json()["detail"]

    def test_503_when_mk_store_not_set(self):
        # RegistryStore set but MKStore missing.
        clients_module.set_registry_store(_FakeRegistryStore([]))

        client = TestClient(_make_app())
        resp = client.get("/api/clients/internal_2/status")

        assert resp.status_code == 503
        assert "MKStore not initialized" in resp.json()["detail"]

    def test_setters_with_none_reset_to_503(self):
        clients_module.set_registry_store(_FakeRegistryStore([]))
        clients_module.set_mk_store(_FakeMKStore({"internal_2": _make_client()}))

        client = TestClient(_make_app())
        assert client.get("/api/clients/internal_2/status").status_code == 200

        clients_module.set_registry_store(None)
        clients_module.set_mk_store(None)
        assert client.get("/api/clients/internal_2/status").status_code == 503
