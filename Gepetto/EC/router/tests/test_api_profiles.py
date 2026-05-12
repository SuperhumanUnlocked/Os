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
Maturity: "3 - Stable"
Status: "Active"
Summary: >
  Tests for GET and PUT /api/profiles. Covers DTO list shape,
  Ollama exclusion, skip-on-unrenderable, module-level DI isolation
  (set_registry_store with None resets the ref), and the PUT body
  contract (range/dtype validation, diff-before-write, correlation id).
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
from dataclasses import replace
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
        # write log: list of (profile_id, dict-of-fields-written)
        self.write_calls: list[tuple[str, dict]] = []
        # configurable error on update_runtime_ui_values
        self.raise_on_update: Exception | None = None

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)

    def get_instance(self, profile_id: str) -> RuntimeInstance | None:
        for inst in self._instances:
            if inst.runtime_profile_id == profile_id:
                return inst
        return None

    def update_runtime_ui_values(self, profile_id: str, /, **fields) -> bool:
        if self.raise_on_update is not None:
            raise self.raise_on_update
        self.write_calls.append((profile_id, dict(fields)))
        # apply to in-memory instance so re-read sees the new values
        for i, inst in enumerate(self._instances):
            if inst.runtime_profile_id == profile_id:
                self._instances[i] = replace(inst, **fields)
                return True
        return False


def _make_instance(**overrides) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="vllm-qwen3-8b-fp4",
        model_id="qwen3-8b",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03T12:14:08+00:00",
        registered_at="2026-05-01T09:00:00+00:00",
        client_id="internal_2",
        model_display_name="Qwen3 8B",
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
            "runtime", "model_id", "model_display_name",
        ):
            assert key in first

    def test_returns_runtime_and_model_id_values(self):
        store = _FakeStore([
            _make_instance(
                runtime_profile_id="vllm-a",
                runtime="vllm",
                model_id="qwen3-8b",
                model_display_name="Qwen3 8B",
            ),
            _make_instance(
                runtime_profile_id="trt-b",
                runtime="tensorrt",
                model_id="llama-3.1-70b",
                model_display_name=None,
            ),
        ])
        profiles_module.set_registry_store(store)

        client = TestClient(_make_app())
        resp = client.get("/api/profiles")

        assert resp.status_code == 200
        body = {p["profile_id"]: p for p in resp.json()}

        assert body["vllm-a"]["runtime"] == "vllm"
        assert body["vllm-a"]["model_id"] == "qwen3-8b"
        assert body["vllm-a"]["model_display_name"] == "Qwen3 8B"

        assert body["trt-b"]["runtime"] == "tensorrt"
        assert body["trt-b"]["model_id"] == "llama-3.1-70b"
        assert body["trt-b"]["model_display_name"] is None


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


# ===========================================================================
# 5. PUT /api/profiles/{profile_id}
# ===========================================================================
#
# Body contract:
#   * Field absent  → not changed.
#   * Field present, value=null → 400.
#   * Field present, value set → validate + diff + write only on diff.
#   * Empty body → 400.
#   * Unknown fields → 422.
# ===========================================================================


class TestPutProfileEmptyAndNullBody:
    """Body shape rejections — empty, null, unknown."""

    def test_empty_body_400(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put("/api/profiles/vllm-qwen3-8b-fp4", json={})

        assert resp.status_code == 400
        assert "No updatable fields" in resp.json()["detail"]["error"]
        assert store.write_calls == []

    def test_explicit_null_field_400(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": None},
        )

        assert resp.status_code == 400
        assert "must not be null" in resp.json()["detail"]["error"]
        assert store.write_calls == []

    def test_unknown_field_422(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"foo": "bar"},
        )

        # Pydantic extra="forbid" → 422 unprocessable entity.
        assert resp.status_code == 422
        assert store.write_calls == []


class TestPutProfileUnknownProfile:

    def test_unknown_profile_404(self):
        store = _FakeStore([_make_instance(runtime_profile_id="vllm-a")])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/does-not-exist",
            json={"kv_cache_budget_ui_value": 0.7},
        )

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"]["error"]
        assert store.write_calls == []


class TestPutProfileRangeValidation:
    """Range enforcement: kv_cache_budget, max_context, worker_context.

    DType is in TestPutProfileDtypeValidation. Step-alignment is advisory
    in 7-δ and intentionally not tested here.
    """

    def test_kv_cache_budget_below_min_400(self):
        # Fixture defaults: kv_cache_budget_ui_min=0.10, ui_max=0.95.
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.05},
        )

        assert resp.status_code == 400
        assert "below minimum" in resp.json()["detail"]["error"]
        assert store.write_calls == []

    def test_kv_cache_budget_above_max_400(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.99},
        )

        assert resp.status_code == 400
        assert "above maximum" in resp.json()["detail"]["error"]
        assert store.write_calls == []

    def test_max_context_above_ui_max_400(self):
        # Fixture: max_context_ui_min=4096, context_ui_max=32768.
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"max_context_ui_value": 65536},
        )

        assert resp.status_code == 400
        assert "above maximum" in resp.json()["detail"]["error"]

    def test_worker_context_above_limit_400(self):
        # Fixture: worker_context_limit=16384.
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"worker_context_ui_value": 32000},
        )

        assert resp.status_code == 400
        assert "above maximum" in resp.json()["detail"]["error"]

    def test_null_min_helper_unit(self):
        # _validate_range with minimum=None must NOT raise on small values.
        # Endpoint roundtrip is not testable here because the DTO contract
        # in the response mapper requires non-NULL bounds — a row with
        # ui_min=NULL is by definition not part of /api/profiles surface
        # (mapper skips it). The handler logic itself is what we pin.
        from Gepetto.EC.router.api.profiles import _validate_range
        # Should not raise.
        _validate_range("x", 0.001, None, 0.95, correlation_id="unit")
        _validate_range("x", 0.999, 0.10, None, correlation_id="unit")
        _validate_range("x", 5, None, None, correlation_id="unit")

    def test_null_max_helper_unit(self):
        # Symmetric to test_null_min_helper_unit — verifies that a NULL
        # upper bound disables the upper gate without 500-ing.
        from fastapi import HTTPException
        from Gepetto.EC.router.api.profiles import _validate_range
        # Below min still rejects.
        with pytest.raises(HTTPException) as ei:
            _validate_range("x", 0.05, 0.10, None, correlation_id="unit")
        assert ei.value.status_code == 400
        assert "below minimum" in ei.value.detail["error"]


class TestPutProfileDtypeValidation:

    def test_dtype_not_in_allowed_400(self):
        # Fixture allowed: ["auto", "fp8_e4m3", "fp8_e5m2"].
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_dtype_ui_value": "bogus"},
        )

        assert resp.status_code == 400
        assert "not in allowed list" in resp.json()["detail"]["error"]
        assert store.write_calls == []

    def test_dtype_in_allowed_200(self):
        store = _FakeStore([_make_instance(kv_cache_dtype_ui_value="auto")])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_dtype_ui_value": "fp8_e4m3"},
        )

        assert resp.status_code == 200
        assert len(store.write_calls) == 1
        assert store.write_calls[0] == (
            "vllm-qwen3-8b-fp4",
            {"kv_cache_dtype_ui_value": "fp8_e4m3"},
        )


class TestPutProfileIdempotency:
    """Diff-vor-Write: identical body → 200, no DB write."""

    def test_identical_payload_no_write(self):
        store = _FakeStore([_make_instance(
            kv_cache_budget_ui_value=0.85,
            max_context_ui_value=16384,
        )])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={
                "kv_cache_budget_ui_value": 0.85,
                "max_context_ui_value": 16384,
            },
        )

        assert resp.status_code == 200
        assert store.write_calls == []  # no-op

    def test_partial_diff_writes_only_changed_field(self):
        store = _FakeStore([_make_instance(
            kv_cache_budget_ui_value=0.85,
            max_context_ui_value=16384,
        )])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        # kv_cache_budget unchanged, max_context changed.
        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={
                "kv_cache_budget_ui_value": 0.85,
                "max_context_ui_value": 8192,
            },
        )

        assert resp.status_code == 200
        assert len(store.write_calls) == 1
        # Only the changed field is in the diff payload.
        assert store.write_calls[0] == (
            "vllm-qwen3-8b-fp4",
            {"max_context_ui_value": 8192},
        )

    def test_two_identical_requests_one_write_total(self):
        store = _FakeStore([_make_instance(kv_cache_budget_ui_value=0.85)])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        body = {"kv_cache_budget_ui_value": 0.50}

        r1 = client.put("/api/profiles/vllm-qwen3-8b-fp4", json=body)
        r2 = client.put("/api/profiles/vllm-qwen3-8b-fp4", json=body)

        assert r1.status_code == 200
        assert r2.status_code == 200
        # First call writes, second is idempotent no-op.
        assert len(store.write_calls) == 1


class TestPutProfileCorrelationId:

    def test_supplied_id_echoed_in_response_header(self):
        store = _FakeStore([_make_instance(kv_cache_budget_ui_value=0.85)])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.50},
            headers={"X-Correlation-Id": "corr-test-7delta"},
        )

        assert resp.status_code == 200
        assert resp.headers["x-correlation-id"] == "corr-test-7delta"

    def test_missing_header_generates_uuid4(self):
        store = _FakeStore([_make_instance(kv_cache_budget_ui_value=0.85)])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.50},
        )

        assert resp.status_code == 200
        gen = resp.headers.get("x-correlation-id", "")
        # uuid4 string form is 36 chars with 4 hyphens.
        assert len(gen) == 36
        assert gen.count("-") == 4

    def test_blank_header_generates_uuid4(self):
        store = _FakeStore([_make_instance(kv_cache_budget_ui_value=0.85)])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.50},
            headers={"X-Correlation-Id": "   "},
        )

        assert resp.status_code == 200
        gen = resp.headers.get("x-correlation-id", "")
        assert len(gen) == 36

    def test_error_response_includes_correlation_id(self):
        store = _FakeStore([_make_instance()])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 99.0},  # above max
            headers={"X-Correlation-Id": "corr-err-001"},
        )

        assert resp.status_code == 400
        # Response header echoes the supplied ID.
        assert resp.headers["x-correlation-id"] == "corr-err-001"
        # Body detail also carries it for clients that prefer body inspection.
        assert resp.json()["detail"]["correlation_id"] == "corr-err-001"


class TestPutProfileResponseShape:

    def test_returns_updated_dto(self):
        store = _FakeStore([_make_instance(
            runtime_profile_id="vllm-x",
            client_id="internal_2",
            kv_cache_budget_ui_value=0.85,
            max_context_ui_value=16384,
        )])
        profiles_module.set_registry_store(store)
        client = TestClient(_make_app())

        resp = client.put(
            "/api/profiles/vllm-x",
            json={"max_context_ui_value": 8192},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["profile_id"] == "vllm-x"
        assert body["client_id"] == "internal_2"
        assert body["max_context_ui_value"] == 8192
        # Untouched field still present.
        assert body["kv_cache_budget_ui_value"] == 0.85

    def test_503_when_store_not_set(self):
        # autouse fixture has reset module DI — do not inject.
        client = TestClient(_make_app())
        resp = client.put(
            "/api/profiles/vllm-qwen3-8b-fp4",
            json={"kv_cache_budget_ui_value": 0.5},
        )
        assert resp.status_code == 503
