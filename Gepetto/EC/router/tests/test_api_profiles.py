"""Read-only Runtime Profile API contract tests."""

from __future__ import annotations

from typing import List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router.api import profiles as profiles_module


class _FakeStore:
    def __init__(self, instances: List[RuntimeInstance]) -> None:
        self._instances = instances

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)


def _make_instance(**overrides) -> RuntimeInstance:
    values = {
        "runtime_profile_id": "vllm-qwen3-8b-fp4",
        "model_id": "qwen3-8b",
        "runtime": "vllm",
        "device": "spark",
        "last_updated": "2026-05-03T12:14:08+00:00",
        "registered_at": "2026-05-01T09:00:00+00:00",
        "client_id": "internal_2",
        "model_display_name": "Qwen3 8B",
        "worker_capable": True,
        "kv_cache_budget_ui_max": 0.85,
        "runtime_status": "RUNNING",
        "runtime_status_since": "2026-05-03T12:14:08+00:00",
    }
    values.update(overrides)
    return RuntimeInstance(**values)


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(profiles_module.router)
    return app


@pytest.fixture(autouse=True)
def _reset_module_di():
    profiles_module.set_registry_store(None)
    yield
    profiles_module.set_registry_store(None)


def test_get_projects_only_productive_profile_and_status_facts():
    profiles_module.set_registry_store(_FakeStore([_make_instance()]))
    response = TestClient(_make_app()).get("/api/profiles")
    assert response.status_code == 200
    assert response.json() == [{
        "profile_id": "vllm-qwen3-8b-fp4",
        "client_id": "internal_2",
        "runtime": "vllm",
        "model_id": "qwen3-8b",
        "model_display_name": "Qwen3 8B",
        "worker_capable": True,
        "kv_cache_budget_ui_max": 0.85,
        "runtime_status": "RUNNING",
        "runtime_status_since": "2026-05-03T12:14:08+00:00",
    }]


def test_only_read_only_ceiling_survives_legacy_registry_ui_values():
    instance = _make_instance(
        max_context_ui_value=16384,
        kv_cache_budget_ui_value=0.85,
        kv_cache_dtype_ui_value="legacy",
        kv_cache_dtype_allowed="not-json",
        worker_context_ui_value=8192,
    )
    profiles_module.set_registry_store(_FakeStore([instance]))
    response = TestClient(_make_app()).get("/api/profiles")
    assert response.status_code == 200
    assert len(response.json()) == 1
    retired = {
        "max_context_ui_value", "kv_cache_budget_ui_value",
        "kv_cache_dtype_ui_value", "worker_context_ui_value",
    }
    assert retired.isdisjoint(response.json()[0])
    assert response.json()[0]["kv_cache_budget_ui_max"] == 0.85


def test_get_excludes_ollama_profiles():
    profiles_module.set_registry_store(_FakeStore([
        _make_instance(runtime_profile_id="vllm-a"),
        _make_instance(runtime_profile_id="ollama-a", runtime="ollama"),
        _make_instance(runtime_profile_id="trt-a", runtime="tensorrt"),
    ]))
    response = TestClient(_make_app()).get("/api/profiles")
    assert response.status_code == 200
    assert {row["profile_id"] for row in response.json()} == {"vllm-a", "trt-a"}


def test_put_profile_contract_is_retired():
    profiles_module.set_registry_store(_FakeStore([_make_instance()]))
    response = TestClient(_make_app()).put(
        "/api/profiles/vllm-qwen3-8b-fp4",
        json={"kv_cache_budget_ui_value": 0.5},
    )
    assert response.status_code == 404


def test_get_requires_registry_store():
    response = TestClient(_make_app()).get("/api/profiles")
    assert response.status_code == 503
    assert "RegistryStore not initialized" in response.json()["detail"]
