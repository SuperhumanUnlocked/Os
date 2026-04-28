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
# Status: "Draft"
# Summary: >
#   Unit tests for M2 GET /api/profiles — unified profile view (WP 3.4x).
#   Tests Registry + MK governance merge, 3 coverage states, capabilities
#   from S0, worker readiness, sorted output, not_deployed handling.
#   BL-030: s5_online passed as bool (caller does async check).
# DocID: "m2-test-profiles-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._build_profiles_from_registry"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for Phase 3.1 — Unified Profiles API (Registry-backed, no YAML overlay)

Testing checklist:
  - Registry instances rendered with semantic capabilities (worker_capable + S5 online)
  - Ollama rows filtered out (Charter §8: served live by caller, not via DB)
  - display_name from RuntimeInstance.model_display_name
  - Result sorted by model_id

Obsolete (removed in Phase 3.1):
  - MK governance overlay (no YAML anymore, fields are columns)
  - MK-only "not_deployed" branch (no YAML → cannot have MK-only entries)
  - capabilities derived from S0 capabilities_dict["tools"] (now: worker_capable column)
"""

import json
import pytest
from unittest.mock import MagicMock

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.M2.service import _build_profiles_from_registry


# ============================================================================
# Test Data — RuntimeInstance fixtures
# ============================================================================

def _ri(
    runtime_profile_id: str,
    model_id: str,
    runtime: str = "vllm",
    model_display_name: str = "",
    max_seq_len: int = 32768,
    worker_capable: bool = True,
    runtime_status: str = "idle",
    worker_status: str | None = None,
    default_max_tokens: int | None = None,
    worker_context_limit: int | None = None,
    context_ui_max: int | None = 32768,
    client_id: str = "internal_2",
) -> RuntimeInstance:
    """Helper to build RuntimeInstance for tests.

    `client_id` defaults to `internal_2` (Spark slot) since Migration 005
    enforces NOT NULL on the column.
    """
    caps = {"openai_chat": True, "tools": worker_capable, "json_mode": worker_capable}
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        client_id=client_id,
        endpoint="http://127.0.0.1:8001" if runtime != "ollama" else None,
        max_seq_len=max_seq_len,
        capabilities=json.dumps(caps),
        runtime_status=runtime_status,
        model_display_name=model_display_name or model_id,
        worker_capable=worker_capable,
        worker_status=worker_status,
        default_max_tokens=default_max_tokens,
        worker_context_limit=worker_context_limit,
        context_ui_max=context_ui_max,
    )


REGISTRY_INSTANCES = [
    _ri("vllm-qwen8b-nvfp4", "nvidia/Qwen3-8B-NVFP4",
        model_display_name="Qwen3-8B-NVFP4", worker_capable=True,
        worker_status="recommended", default_max_tokens=4096,
        worker_context_limit=32768),
    _ri("vllm-qwen32b-nvfp4", "nvidia/Qwen3-32B-NVFP4",
        model_display_name="Qwen3-32B-NVFP4", worker_capable=True),
    _ri("trt-llama70b-nvfp4", "nvidia/Llama-3.3-70B-Instruct-NVFP4",
        runtime="tensorrt", model_display_name="TRT Llama 70B", worker_capable=False),
    _ri("ollama-qwen25-32b", "qwen2.5:32b",
        runtime="ollama", model_display_name="Qwen2.5-32B (Ollama)", worker_capable=False),
]


# ============================================================================
# Helpers
# ============================================================================

def _make_store(instances=None):
    """Create a mock RegistryStore."""
    store = MagicMock()
    store.list_instances.return_value = instances or []
    return store


def _find(profiles, model_id):
    """Find profile by model_id in result list."""
    for p in profiles:
        if p["model_id"] == model_id:
            return p
    return None


# ============================================================================
# Core: build profiles from RuntimeInstance columns
# ============================================================================


class TestBuildProfilesFromColumns:

    def test_worker_capable_with_governance_fields(self):
        """worker_capable=True + governance fields → fields rendered."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)

        p = _find(result, "nvidia/Qwen3-8B-NVFP4")
        assert p is not None
        assert p["governance_status"] == "recommended"
        assert p["max_tokens"] == 4096
        assert p["context_limit"] == 32768
        assert p["runtime_profile_id"] == "vllm-qwen8b-nvfp4"

    def test_worker_capable_without_governance_fields(self):
        """worker_capable=True but governance fields NULL → nulls rendered."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)

        p = _find(result, "nvidia/Qwen3-32B-NVFP4")
        assert p is not None
        assert p["governance_status"] is None
        assert p["max_tokens"] is None
        # context_limit falls back to context_ui_max
        assert p["context_limit"] == 32768

    def test_ollama_filtered_out(self):
        """Charter §8: Ollama rows are NOT in DB output."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)

        # Ollama row in fixture must not appear in output (filtered by runtime).
        p = _find(result, "qwen2.5:32b")
        assert p is None

    def test_result_sorted_by_model_id(self):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)
        ids = [p["model_id"] for p in result]
        assert ids == sorted(ids)


# ============================================================================
# Capabilities from worker_capable column
# ============================================================================


class TestCapabilitiesFromColumn:

    def test_worker_capable_true_gets_worker_capability(self):
        """worker_capable=True → capabilities includes 'worker'."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)

        p = _find(result, "nvidia/Qwen3-8B-NVFP4")
        assert "worker" in p["capabilities"]
        assert "chat" in p["capabilities"]

    def test_worker_capable_false_chat_only(self):
        """worker_capable=False → capabilities is ['chat'] only."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)

        p = _find(result, "nvidia/Llama-3.3-70B-Instruct-NVFP4")
        assert p["capabilities"] == ["chat"]


# ============================================================================
# Worker readiness
# ============================================================================


class TestWorkerReadiness:

    def test_worker_ready_when_capable_and_s5_online(self):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=True)
        p = _find(result, "nvidia/Qwen3-8B-NVFP4")
        assert p["worker_ready"] is True

    def test_worker_not_ready_when_s5_offline(self):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)
        p = _find(result, "nvidia/Qwen3-8B-NVFP4")
        assert p["worker_ready"] is False

    def test_worker_capable_false_never_ready(self):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=True)
        p = _find(result, "nvidia/Llama-3.3-70B-Instruct-NVFP4")
        assert p["worker_ready"] is False


# ============================================================================
# Display name
# ============================================================================


class TestDisplayName:

    def test_display_name_from_runtime_instance(self):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, s5_online=False)
        p = _find(result, "nvidia/Qwen3-8B-NVFP4")
        assert p["display_name"] == "Qwen3-8B-NVFP4"

    def test_display_name_falls_back_to_model_id(self):
        """NULL model_display_name → model_id used as display."""
        inst = _ri("vllm-x", "nvidia/X", model_display_name="")
        # _ri sets default to model_id; force NULL via override
        store = _make_store([RuntimeInstance(
            **{**inst.__dict__, "model_display_name": None}
        )])
        result = _build_profiles_from_registry(store, s5_online=False)
        p = _find(result, "nvidia/X")
        assert p["display_name"] == "nvidia/X"


# ============================================================================
# Edge cases
# ============================================================================


class TestEdgeCases:

    def test_empty_registry(self):
        store = _make_store([])
        result = _build_profiles_from_registry(store, s5_online=False)
        assert result == []

    def test_only_ollama_in_registry_returns_empty(self):
        """Charter §8: only Ollama in DB → empty (Ollama is appended live by caller)."""
        store = _make_store([
            _ri("ollama-x", "qwen2.5:7b", runtime="ollama", worker_capable=False),
        ])
        result = _build_profiles_from_registry(store, s5_online=False)
        assert result == []
