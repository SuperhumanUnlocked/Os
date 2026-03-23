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
# DocID: "m2-test-profiles-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._build_profiles_from_registry"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.4x — Unified Profiles API (Registry-backed)

Testing checklist:
  - Registry instances shown with S0-derived capabilities
  - MK governance overlay applies status, context_limit, max_tokens
  - MK model not in Registry → not_deployed
  - Registry model without MK → chat-only, no governance
  - Worker readiness = tools:true + governed + S5 online
  - Result sorted by model_id
"""

import json
import pytest
from unittest.mock import MagicMock, patch

from Gepetto.EC.registry.models import InstanceWithModel
from Gepetto.M2.service import _build_profiles_from_registry


# ============================================================================
# Test Data — S0 Registry Instances
# ============================================================================

def _inst(
    runtime_profile_id: str,
    model_id: str,
    runtime: str = "vllm",
    display_name: str = "",
    max_seq_len: int = 32768,
    tools: bool = True,
    runtime_status: str = "idle",
) -> InstanceWithModel:
    """Helper to build InstanceWithModel for tests."""
    caps = {"openai_chat": True, "tools": tools, "json_mode": tools}
    return InstanceWithModel(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device="spark",
        last_updated="2026-03-22T00:00:00Z",
        registered_at="2026-03-22T00:00:00Z",
        endpoint="http://127.0.0.1:8001" if runtime != "ollama" else None,
        max_seq_len=max_seq_len,
        capabilities=json.dumps(caps),
        runtime_status=runtime_status,
        display_name=display_name or model_id,
    )


REGISTRY_INSTANCES = [
    _inst("vllm-qwen8b-fp4", "nvidia/Qwen3-8B-FP4",
          display_name="Qwen3-8B-FP4 (NVFP4)", tools=True),
    _inst("vllm-qwen32b-fp4", "nvidia/Qwen3-32B-FP4",
          display_name="Qwen3-32B-FP4 (NVFP4)", tools=True),
    _inst("trt-llama70b-fp4", "nvidia/Llama-3.3-70B-Instruct-FP4",
          runtime="tensorrt", display_name="TRT Llama 70B", tools=False),
    _inst("ollama-qwen25-32b", "qwen2.5:32b",
          runtime="ollama", display_name="Qwen2.5-32B (Ollama)", tools=False),
]


# ============================================================================
# Test Data — MK Governance (new format, keyed by model_id)
# ============================================================================

WORKER_GOVERNANCE = {
    "nvidia/Qwen3-8B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
    # Nemotron not in Registry → should show as not_deployed
    "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8": {
        "status": "experimental",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
}


# ============================================================================
# Helpers
# ============================================================================

def _make_store(instances=None):
    """Create a mock RegistryStore."""
    store = MagicMock()
    store.list_instances_with_models.return_value = instances or []
    return store


def _find(profiles, model_id):
    """Find profile by model_id in result list."""
    for p in profiles:
        if p["model_id"] == model_id:
            return p
    return None


# ============================================================================
# Core merge: 3 coverage states
# ============================================================================


class TestBuildProfilesMerge:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_full_stack_profile(self, _):
        """Registry + MK governance → governance overlay applied."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p is not None
        assert p["governance_status"] == "recommended"
        assert p["max_tokens"] == 4096
        assert p["context_limit"] == 32768
        assert p["runtime_profile_id"] == "vllm-qwen8b-fp4"

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_registry_only_no_governance(self, _):
        """Registry model without MK → no governance overlay."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-32B-FP4")
        assert p is not None
        assert p["governance_status"] is None
        assert p["max_tokens"] is None
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_mk_only_not_deployed(self, _):
        """MK model not in Registry → visible as not_deployed."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8")
        assert p is not None
        assert p["runtime_status"] == "not_deployed"
        assert p["runtime_profile_id"] is None
        assert p["governance_status"] == "experimental"
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_result_sorted_by_model_id(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")
        ids = [p["model_id"] for p in result]
        assert ids == sorted(ids)


# ============================================================================
# Capabilities from S0 (not MK)
# ============================================================================


class TestCapabilitiesFromS0:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_tools_true_gets_worker_capability(self, _):
        """S0 tools:true → capabilities includes 'worker'."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert "worker" in p["capabilities"]
        assert "chat" in p["capabilities"]

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_tools_false_chat_only(self, _):
        """S0 tools:false → capabilities is ['chat'] only."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")

        p = _find(result, "nvidia/Llama-3.3-70B-Instruct-FP4")
        assert p["capabilities"] == ["chat"]

        p2 = _find(result, "qwen2.5:32b")
        assert p2["capabilities"] == ["chat"]


# ============================================================================
# Worker readiness
# ============================================================================


class TestWorkerReadiness:

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_ready_when_governed_and_s5_online(self, _):
        """tools:true + governed + S5 online → worker_ready True."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["worker_ready"] is True

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_worker_not_ready_when_s5_offline(self, _):
        """tools:true + governed + S5 offline → worker_ready False."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_tools_true_no_governance_not_worker_ready(self, _):
        """tools:true but no governance → worker_ready False (fail-closed)."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_chat_only_never_worker_ready(self, _):
        """tools:false → worker_ready always False."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "qwen2.5:32b")
        assert p["worker_ready"] is False


# ============================================================================
# Display name from S0
# ============================================================================


class TestDisplayName:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_display_name_from_s0(self, _):
        """Display name comes from S0 Registry, not MK."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["display_name"] == "Qwen3-8B-FP4 (NVFP4)"

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_mk_only_display_name_is_model_id(self, _):
        """MK-only model (not in Registry) uses model_id as display_name."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")

        p = _find(result, "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8")
        assert p["display_name"] == "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8"


# ============================================================================
# Runtime status from Registry
# ============================================================================


class TestRuntimeStatus:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_idle_by_default(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["runtime_status"] == "idle"

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_running_from_registry(self, _):
        running_inst = _inst("vllm-qwen8b-fp4", "nvidia/Qwen3-8B-FP4",
                            display_name="Qwen3-8B-FP4 (NVFP4)", runtime_status="running")
        store = _make_store([running_inst])
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["runtime_status"] == "running"

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_not_deployed_for_mk_only(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")
        p = _find(result, "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8")
        assert p["runtime_status"] == "not_deployed"


# ============================================================================
# Ollama handling
# ============================================================================


class TestOllamaHandling:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_ollama_appears_in_profiles(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "qwen2.5:32b")
        assert p is not None
        assert p["runtime"] == "ollama"

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_ollama_chat_only(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "qwen2.5:32b")
        assert p["capabilities"] == ["chat"]
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_ollama_never_worker_ready_even_s5_online(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "qwen2.5:32b")
        assert p["worker_ready"] is False


# ============================================================================
# Empty registry degradation
# ============================================================================


class TestEmptyRegistryDegradation:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_governance_entries_show_as_not_deployed(self, _):
        """No Registry data → governance models appear as not_deployed."""
        store = _make_store([])
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")
        assert len(result) == 2
        for p in result:
            assert p["runtime_status"] == "not_deployed"
            assert p["runtime_profile_id"] is None

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_nemotron_visible_without_registry(self, _):
        store = _make_store([])
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")
        p = _find(result, "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B-FP8")
        assert p is not None
        assert p["governance_status"] == "experimental"


# ============================================================================
# Edge cases
# ============================================================================


class TestEdgeCases:

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_empty_registry_and_governance(self, _):
        store = _make_store([])
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        assert result == []

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_sorted_by_model_id(self, _):
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, WORKER_GOVERNANCE, "http://fake:8300")
        ids = [p["model_id"] for p in result]
        assert ids == sorted(ids)

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_max_seq_len_used_as_default_context_limit(self, _):
        """Without governance, context_limit defaults to S0 max_seq_len."""
        store = _make_store(REGISTRY_INSTANCES)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["context_limit"] == 32768  # from S0 max_seq_len
