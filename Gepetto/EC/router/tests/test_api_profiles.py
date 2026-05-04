"""
---
Header_Standard: "V1.4"
Title: "S2 Profiles API Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestApiProfiles"
FilePath: "Gepetto/EC/router/tests/test_api_profiles.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Tests for GET /api/profiles (BL-051 AP-7 7-β). Covers DTO list shape,
  Ollama exclusion, skip-on-unrenderable, and module-level DI isolation
  (set_registry_store with None resets the ref).
DocID: "bl051-ap7-beta-test-api-profiles-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
  - "pip:fastapi@0.104.1"
---

Tests for GET /api/profiles.
"""

from __future__ import annotations

import json
from typing import List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router.api import profiles as profiles_module


# ---------------------------------------------------------------------------
# Fakes & helpers
# ---------------------------------------------------------------------------

class _FakeStore:
    """Minimal stand-in for RegistryStore exposing only list_instances()."""

    def __init__(self, instances: List[RuntimeInstance]) -> None:
        self._instances = instances

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)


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
        kv_cache_dtype_allowed=json.dumps(["auto", "fp8_e4m3", "fp8_e5m2"]),
        kv_cache_dtype_ui_value="fp8_e4m3",
        worker_context_limit=16384,
        worker_context_ui_value=8192,
        runtime_status="RUNNING",
        runtime_status_since="2026-05-03T12:14:08+00:00",
    )
    base.update(overrides)
    return RuntimeInstance(**base)


def _make_app() -> FastAPI:
    """Build a minimal FastAPI app exposing only the profiles router."""
    app = FastAPI()
    app.include_router(profiles_module.router)
    return app


@pytest.fixture(autouse=True)
def _reset_module_di():
    """Ensure each test starts and ends with no store wired in."""
    profiles_module.set_registry_store(None)
    yield
    profiles_module.set_registry_store(None)


# ---------------------------------------------------------------------------
# 1. Basic shape
# ---------------------------------------------------------------------------

class TestGetProfilesShape:

    def test_returns_runtime_profile_dto_list(self):
        store = _FakeStore([
            _make_instance(runtime_profile_id="vllm-a", client_id="internal_2"),
            _make_instance(runtime_profile_id="trt-b", runtime="tensorrt",
                           client_id="internal_3"),
        ])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) == 2
        assert {p["profile_id"] for p in body} == {"vllm-a", "trt-b"}
        # Spot-check DTO contract — step values must be present.
        first = body[0]
        for key in (
            "kv_cache_budget_step", "max_context_step", "worker_context_step",
            "kv_cache_dtype_allowed", "runtime_status",
        ):
            assert key in first


# ---------------------------------------------------------------------------
# 2. Ollama exclusion
# ---------------------------------------------------------------------------

class TestOllamaExclusion:
    """Ollama runs over the agent service and carries no KV-cache/context UI
    surface, so it is excluded from /api/profiles by design."""

    def test_excludes_ollama_profiles(self):
        store = _FakeStore([
            _make_instance(runtime_profile_id="vllm-a", runtime="vllm"),
            _make_instance(runtime_profile_id="ollama-x", runtime="ollama"),
            _make_instance(runtime_profile_id="trt-b", runtime="tensorrt"),
        ])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 200
        ids = {p["profile_id"] for p in resp.json()}
        assert ids == {"vllm-a", "trt-b"}
        assert "ollama-x" not in ids


# ---------------------------------------------------------------------------
# 3. Skip-on-unrenderable
# ---------------------------------------------------------------------------

class TestSkipUnrenderable:
    """Profiles whose DTO projection returns None are skipped, not fatal."""

    def test_skips_profile_with_invalid_kv_cache_dtype_keeps_others(self):
        store = _FakeStore([
            _make_instance(runtime_profile_id="vllm-good"),
            _make_instance(
                runtime_profile_id="vllm-broken",
                kv_cache_dtype_ui_value=None,
                kv_cache_dtype_allowed="[]",
            ),
            _make_instance(runtime_profile_id="trt-good", runtime="tensorrt"),
        ])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 200
        ids = {p["profile_id"] for p in resp.json()}
        assert ids == {"vllm-good", "trt-good"}
        assert "vllm-broken" not in ids

    def test_invalid_dtype_allowed_json_does_not_kill_list(self):
        # A single row with malformed kv_cache_dtype_allowed JSON must NOT
        # 500 the endpoint; the broken row is skipped, the rest is served.
        store = _FakeStore([
            _make_instance(runtime_profile_id="vllm-good"),
            _make_instance(
                runtime_profile_id="vllm-corrupted-json",
                kv_cache_dtype_allowed="not-json",
            ),
            _make_instance(runtime_profile_id="trt-good", runtime="tensorrt"),
        ])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 200
        ids = {p["profile_id"] for p in resp.json()}
        assert ids == {"vllm-good", "trt-good"}
        assert "vllm-corrupted-json" not in ids


# ---------------------------------------------------------------------------
# 4. Module DI isolation
# ---------------------------------------------------------------------------

class TestModuleDIIsolation:
    """set_registry_store is the only path; tests must be able to reset it."""

    def test_returns_503_when_store_not_set(self):
        # autouse fixture has already reset the module — do NOT inject.
        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 503
        assert "RegistryStore not initialized" in resp.json()["detail"]

    def test_set_registry_store_none_resets_to_503(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        assert client.get("/api/profiles").status_code == 200

        profiles_module.set_registry_store(None)
        assert client.get("/api/profiles").status_code == 503
