# ---
# Header_Standard: "V1.4"
# Title: "M2 Unified Profiles API Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.ProfilesAPI"
# FilePath: "Gepetto/M2/tests/test_profiles_api.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for M2 GET /api/profiles — unified profile view (BL-032 AP-c1a
#   Concept v1.0.0 §3.8). Two layers: pure-function tests on
#   _build_profiles_response + integration tests on the endpoint with
#   TestClient (store mocked, lifespan bypassed).
# DocID: "m2-test-profiles-002"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._build_profiles_response"
#   - "Gepetto.M2.Service.get_profiles"
# DependsOn:
#   - "pip:pytest@8.0.0"
#   - "pip:fastapi@0.104.1"
# ---

"""
Tests for BL-032 AP-c1a — Unified Profiles API.

Coverage split in two layers:

  TestBuildProfilesResponse — pure-function, no HTTP:
    - Response schema matches Concept §3.8 exactly (pflichtfelder + absent
      legacy fields)
    - worker_ready triple-AND: worker_capable + capabilities.tools + s5_online
    - Ollama entries: chat-only, worker_capable=false, worker_ready=false
    - Sorting by (device_id, profile_alias)
    - Empty input

  TestProfilesEndpoint — TestClient with lifespan bypassed:
    - GET /api/profiles returns 200 + list
    - ?device_id=... calls list_instances_with_profiles_for_device
    - No query param calls list_instances_with_profiles
    - check_s5_available result flows into worker_ready
    - Ollama sync invoked only when agent_url configured
    - Registry-unavailable → 503

Legacy behaviour intentionally removed (Concept §2 + §4 Q7 "Entfernt"):
  governance_status, max_seq_len, max_tokens (root-level), MK-only
  'not_deployed' ghost entries — all gone with worker_governance.yaml.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.registry.models import InstanceWithProfile
from Gepetto.M2.service import _build_profiles_response, app


# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-04-19T00:00:00Z"


def _make_heavy(
    profile_alias: str = "local2.vllm.qwen332b",
    device_id: str = "local2",
    model_alias: str = "qwen332b",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    runtime: str = "vllm",
    display_name: str | None = "Qwen3 32B (NVFP4, Spark)",
    runtime_status: str = "idle",
    tools: bool = True,
    worker_capable: bool = True,
    context_allowed: tuple[int, ...] = (2048, 8192, 32768),
    **overrides,
) -> InstanceWithProfile:
    """Build a Heavy (vllm/trt) InstanceWithProfile with worker fields set."""
    defaults = dict(
        profile_id=1,
        last_updated=TS,
        registered_at=TS,
        endpoint="http://127.0.0.1:8001",
        runtime_status=runtime_status,
        profile_alias=profile_alias,
        profile_registered_at=TS,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        display_name=display_name,
        capabilities_json=json.dumps({"openai_chat": True, "tools": tools}),
        context_allowed_json=json.dumps(list(context_allowed)),
        worker_capable=worker_capable,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


def _make_ollama(
    profile_alias: str = "local2.ollama.qwen25",
    device_id: str = "local2",
    model_alias: str = "qwen25",
    model_handle: str = "qwen2.5:32b",
    display_name: str | None = "Qwen2.5 32B (Ollama)",
    **overrides,
) -> InstanceWithProfile:
    """Build an Ollama InstanceWithProfile (chat-only by contract)."""
    defaults = dict(
        profile_id=2,
        last_updated=TS,
        registered_at=TS,
        endpoint=None,
        runtime_status="idle",
        profile_alias=profile_alias,
        profile_registered_at=TS,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime="ollama",
        display_name=display_name,
        capabilities_json=json.dumps({"openai_chat": True, "tools": False}),
        context_allowed_json="[]",
        worker_capable=False,
    )
    defaults.update(overrides)
    return InstanceWithProfile(**defaults)


# =====================================================================
# TestBuildProfilesResponse — pure function (Concept §3.8)
# =====================================================================


class TestBuildProfilesResponse:
    """Unit-test the pure transformation InstanceWithProfile -> dict."""

    REQUIRED_FIELDS = {
        "profile_alias", "device_id", "display_name", "runtime",
        "model_handle", "model_alias", "runtime_status",
        "context_allowed", "capabilities", "worker_capable", "worker_ready",
    }

    # --- Schema ---

    def test_all_required_fields_present(self):
        rows = [_make_heavy()]
        out = _build_profiles_response(rows, s5_online=True)
        assert set(out[0].keys()) == self.REQUIRED_FIELDS

    def test_no_legacy_governance_status_field(self):
        rows = [_make_heavy()]
        out = _build_profiles_response(rows, s5_online=True)
        assert "governance_status" not in out[0]

    def test_no_legacy_max_seq_len_field(self):
        rows = [_make_heavy()]
        out = _build_profiles_response(rows, s5_online=True)
        assert "max_seq_len" not in out[0]

    def test_no_legacy_max_tokens_root_field(self):
        """max_tokens no longer at root (Concept §3.8 'Entfernt')."""
        rows = [_make_heavy()]
        out = _build_profiles_response(rows, s5_online=True)
        assert "max_tokens" not in out[0]

    def test_context_allowed_passed_through_as_list(self):
        rows = [_make_heavy(context_allowed=(2048, 8192, 32768))]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["context_allowed"] == [2048, 8192, 32768]

    # --- worker_ready triple-AND (Concept §3.8 derived state) ---

    def test_worker_ready_true_when_all_three_true(self):
        rows = [_make_heavy(worker_capable=True, tools=True)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["worker_ready"] is True

    def test_worker_ready_false_when_s5_offline(self):
        rows = [_make_heavy(worker_capable=True, tools=True)]
        out = _build_profiles_response(rows, s5_online=False)
        assert out[0]["worker_ready"] is False

    def test_worker_ready_false_when_worker_capable_false(self):
        """Defence-in-depth: operator may have paused via update-profile."""
        rows = [_make_heavy(worker_capable=False, tools=True)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["worker_ready"] is False

    def test_worker_ready_false_when_tools_capability_false(self):
        rows = [_make_heavy(worker_capable=True, tools=False)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["worker_ready"] is False

    # --- Ollama handling (Concept §3.8 footnote) ---

    def test_ollama_capabilities_chat_only(self):
        rows = [_make_ollama()]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["capabilities"] == ["chat"]

    def test_ollama_worker_capable_false(self):
        rows = [_make_ollama()]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["worker_capable"] is False

    def test_ollama_worker_ready_false_even_when_s5_online(self):
        rows = [_make_ollama()]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["worker_ready"] is False

    # --- Semantic capabilities (consistent with governance_bundle) ---

    def test_heavy_worker_has_chat_and_worker_capabilities(self):
        rows = [_make_heavy(tools=True)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["capabilities"] == ["chat", "worker"]

    def test_heavy_chat_only_has_only_chat_capability(self):
        rows = [_make_heavy(tools=False)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["capabilities"] == ["chat"]

    # --- Sorting (Concept §3.8 stable ordering) ---

    def test_sorted_by_device_then_alias(self):
        rows = [
            _make_heavy(profile_alias="local2.vllm.b", device_id="local2"),
            _make_heavy(profile_alias="local1.vllm.a", device_id="local1"),
            _make_heavy(profile_alias="local2.vllm.a", device_id="local2"),
        ]
        out = _build_profiles_response(rows, s5_online=True)
        keys = [(p["device_id"], p["profile_alias"]) for p in out]
        assert keys == [
            ("local1", "local1.vllm.a"),
            ("local2", "local2.vllm.a"),
            ("local2", "local2.vllm.b"),
        ]

    # --- Display name fallback ---

    def test_display_name_falls_back_to_profile_alias(self):
        rows = [_make_heavy(display_name=None)]
        out = _build_profiles_response(rows, s5_online=True)
        assert out[0]["display_name"] == out[0]["profile_alias"]

    # --- Empty input ---

    def test_empty_rows_returns_empty_list(self):
        assert _build_profiles_response([], s5_online=True) == []


# =====================================================================
# TestProfilesEndpoint — TestClient, lifespan bypassed
# =====================================================================


@pytest.fixture
def client_and_store():
    """TestClient with lifespan bypassed.

    TestClient(app) without the `with` context does NOT invoke lifespan
    — app.state must be populated directly. _get_fresh_store is patched
    to a MagicMock (context-manager-aware) so we can verify store method
    calls. check_s5_available is patched per-test.
    """
    # Populate app.state as lifespan would have
    app.state.s5_base_url = "http://127.0.0.1:8300"
    app.state.s2_base_url = "http://127.0.0.1:8000"
    app.state.agent_url = None  # Ollama sync disabled unless a test sets it

    mock_store = MagicMock()
    mock_store.__enter__.return_value = mock_store
    mock_store.__exit__.return_value = False
    mock_store.list_instances_with_profiles.return_value = []
    mock_store.list_instances_with_profiles_for_device.return_value = []

    with patch("Gepetto.M2.service._get_fresh_store", return_value=mock_store):
        yield TestClient(app), mock_store


class TestProfilesEndpoint:
    """Integration tests for GET /api/profiles."""

    def test_returns_200_with_profile_list(self, client_and_store):
        client, store = client_and_store
        store.list_instances_with_profiles.return_value = [_make_heavy()]
        with patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles")
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        assert len(body) == 1
        assert body[0]["profile_alias"] == "local2.vllm.qwen332b"

    def test_device_id_filter_routes_to_filtered_store_method(self, client_and_store):
        """?device_id=local2 → list_instances_with_profiles_for_device('local2')."""
        client, store = client_and_store
        store.list_instances_with_profiles_for_device.return_value = [_make_heavy()]
        with patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles?device_id=local2")
        assert resp.status_code == 200
        store.list_instances_with_profiles_for_device.assert_called_once_with("local2")
        store.list_instances_with_profiles.assert_not_called()

    def test_no_device_id_uses_unfiltered_store_method(self, client_and_store):
        """Without query param → list_instances_with_profiles()."""
        client, store = client_and_store
        with patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles")
        assert resp.status_code == 200
        store.list_instances_with_profiles.assert_called_once()
        store.list_instances_with_profiles_for_device.assert_not_called()

    def test_s5_online_reflected_in_worker_ready(self, client_and_store):
        client, store = client_and_store
        store.list_instances_with_profiles.return_value = [_make_heavy()]
        with patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles")
        assert resp.json()[0]["worker_ready"] is True

    def test_s5_offline_makes_worker_ready_false(self, client_and_store):
        client, store = client_and_store
        store.list_instances_with_profiles.return_value = [_make_heavy()]
        with patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=False):
            resp = client.get("/api/profiles")
        assert resp.json()[0]["worker_ready"] is False

    def test_ollama_sync_invoked_when_agent_url_set(self, client_and_store):
        """With agent_url configured, the sync helper is awaited."""
        client, store = client_and_store
        app.state.agent_url = "http://spark:8000"
        sync_mock = AsyncMock()
        with patch("Gepetto.M2.service._sync_ollama_instances_best_effort",
                   sync_mock), \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles")
        assert resp.status_code == 200
        sync_mock.assert_awaited_once()
        # Reset for other tests
        app.state.agent_url = None

    def test_ollama_sync_skipped_when_no_agent_url(self, client_and_store):
        """Without agent_url, sync helper is still called but returns early.

        _sync_ollama_instances_best_effort is unconditionally awaited; the
        no-agent-url check lives *inside* it. We assert the early-return by
        verifying the httpx path is never exercised.
        """
        client, store = client_and_store
        # agent_url remains None (fixture default)
        with patch("Gepetto.M2.service.httpx.AsyncClient") as MockAC, \
             patch("Gepetto.M2.service.check_s5_available",
                   new_callable=AsyncMock, return_value=True):
            resp = client.get("/api/profiles")
        assert resp.status_code == 200
        MockAC.assert_not_called()  # No HTTP traffic when agent_url is None


class TestProfilesEndpointRegistryUnavailable:
    """Registry DB absent → 503 (service.py get_profiles error path)."""

    def test_returns_503_when_store_is_none(self):
        app.state.s5_base_url = "http://127.0.0.1:8300"
        app.state.agent_url = None
        with patch("Gepetto.M2.service._get_fresh_store", return_value=None):
            client = TestClient(app)
            resp = client.get("/api/profiles")
        assert resp.status_code == 503
        assert "Registry" in resp.json()["error"]
