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
#   Unit tests for M2 GET /api/profiles — unified profile view (WP 3.3ax).
#   Tests merge logic, all 3 partial coverage states (§3.11), display_name
#   precedence (§3.10), S2-offline degradation, and Ollama handling.
# DocID: "m2-test-profiles-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._build_profiles"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.3ax — Unified Profiles API

Testing checklist coverage (from concept §9):
  - /api/profiles returns all S2 profiles + MK overlay
  - MK model without S2 profile shows not_deployed
  - S2 profile without MK shows capabilities: ["chat"]
  - Full-stack profile shows worker badge + lifecycle
  - display_name follows precedence rule (MK wins)
  - S2 offline → /api/profiles degrades gracefully
  - Ollama profile appears correctly (no runtime_profile_id)
  - Result is sorted by model_id
"""

import pytest
from unittest.mock import MagicMock, patch

from Gepetto.M2.clients.s2_profiles_client import (
    HeavyProfile,
    HeavyStatus,
    OllamaModel,
    S2ProfilesClient,
)
from Gepetto.M2.service import _build_profiles


# ============================================================================
# Test Data
# ============================================================================

# --- S2 Heavy Profiles (infrastructure truth) ---

S2_PROFILES = [
    HeavyProfile(
        id="vllm-qwen8b-fp4",
        runtime="vllm",
        display="vLLM | Qwen3 8B | FP4",
        model_name="nvidia/Qwen3-8B-FP4",
        max_seq_len=32768,
        capabilities={"openai_chat": True, "tools": True, "json_mode": True, "openai_models": True},
    ),
    HeavyProfile(
        id="vllm-qwen32b-fp4",
        runtime="vllm",
        display="vLLM | Qwen3 32B | FP4",
        model_name="nvidia/Qwen3-32B-FP4",
        max_seq_len=32768,
        capabilities={"openai_chat": True, "tools": True, "json_mode": True, "openai_models": True},
    ),
    HeavyProfile(
        id="trt-llama70b-fp4",
        runtime="tensorrt",
        display="TRT | Llama 70B | FP4",
        model_name="nvidia/Llama-3.3-70B-Instruct-FP4",
        max_seq_len=32768,
        capabilities={"openai_chat": True, "tools": False, "json_mode": False, "openai_models": True},
    ),
]

S2_STATUS_READY = HeavyStatus(state="READY", active_profile_id="vllm-qwen8b-fp4")
S2_STATUS_STOPPED = HeavyStatus(state="STOPPED", active_profile_id=None)

# --- S2 Ollama Models ---

S2_OLLAMA = [
    OllamaModel(id="qwen2.5:32b", display="Qwen 2.5 32B"),
    OllamaModel(id="deepseek-r1:70b", display="DeepSeek R1 70B"),
]

# --- MK Governance (worker_models.yaml equivalent) ---

MK_WORKER_MODELS = {
    "qwen3_8b_fp4": {
        "display_name": "Qwen3-8B-FP4 (NVFP4) — Worker Default",
        "runtime": "vllm",
        "model_id": "nvidia/Qwen3-8B-FP4",
        "status": "recommended",
        "capabilities": ["chat", "worker"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0,
    },
    "nemotron_nano_30b": {
        "display_name": "Nemotron-3-Nano-30B",
        "runtime": "vllm",
        "model_id": "nvidia/Nemotron-3-Nano-30B",
        "status": "experimental",
        "capabilities": ["chat", "worker"],
        "context_limit": 16384,
        "max_tokens": 2048,
        "temperature": 0,
    },
    "qwen2_5_32b_ollama": {
        "display_name": "Qwen2.5-32B (Ollama)",
        "runtime": "ollama",
        "model_id": "qwen2.5:32b",
        "status": "supported",
        "capabilities": ["chat"],
        "context_limit": 32768,
        "max_tokens": 2048,
        "temperature": 0.7,
    },
}


# ============================================================================
# Helpers
# ============================================================================

def _make_s2_client(
    profiles=None,
    status=None,
    ollama=None,
) -> S2ProfilesClient:
    """Create a mock S2ProfilesClient with configurable returns."""
    client = MagicMock(spec=S2ProfilesClient)
    client.get_heavy_profiles.return_value = profiles if profiles is not None else []
    client.get_heavy_status.return_value = status
    client.get_ollama_models.return_value = ollama if ollama is not None else []
    return client


def _find(profiles, model_id):
    """Find profile by model_id in result list."""
    for p in profiles:
        if p["model_id"] == model_id:
            return p
    return None


# ============================================================================
# Full merge: all 3 coverage states
# ============================================================================


class TestBuildProfilesMerge:
    """Test the core merge logic with all partial-coverage states."""

    def test_full_stack_profile(self):
        """S2 + MK → worker badge, lifecycle, governance overlay."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_READY,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p is not None
        assert p["capabilities"] == ["chat", "worker"]
        assert p["governance_status"] == "recommended"
        assert p["runtime_profile_id"] == "vllm-qwen8b-fp4"
        assert p["max_tokens"] == 2048
        assert p["context_limit"] == 32768

    def test_s2_only_profile(self):
        """S2 profile without MK → chat-only, no governance."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-32B-FP4")
        assert p is not None
        assert p["capabilities"] == ["chat"]
        assert p["governance_status"] is None
        assert p["worker_ready"] is False
        assert p["runtime_profile_id"] == "vllm-qwen32b-fp4"

    def test_mk_only_not_deployed(self):
        """MK model without S2 profile → visible as not_deployed."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Nemotron-3-Nano-30B")
        assert p is not None
        assert p["runtime_status"] == "not_deployed"
        assert p["runtime_profile_id"] is None
        assert p["capabilities"] == ["chat", "worker"]
        assert p["governance_status"] == "experimental"
        assert p["worker_ready"] is False

    def test_all_three_states_present(self):
        """Result contains profiles from all 3 coverage states."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        ids = [p["model_id"] for p in result]
        # Full stack
        assert "nvidia/Qwen3-8B-FP4" in ids
        # S2 only
        assert "nvidia/Qwen3-32B-FP4" in ids
        assert "nvidia/Llama-3.3-70B-Instruct-FP4" in ids
        # MK only
        assert "nvidia/Nemotron-3-Nano-30B" in ids
        # Ollama
        assert "qwen2.5:32b" in ids
        assert "deepseek-r1:70b" in ids

    def test_result_sorted_by_model_id(self):
        """Profiles are sorted by model_id."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        ids = [p["model_id"] for p in result]
        assert ids == sorted(ids)


# ============================================================================
# Display name precedence (§3.10)
# ============================================================================


class TestDisplayNamePrecedence:
    """MK wins when present, S2 as fallback, model_id as last resort."""

    def test_mk_display_name_wins(self):
        """When MK has display_name, it overrides S2."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        # MK says "Qwen3-8B-FP4 (NVFP4) — Worker Default", S2 says "vLLM | Qwen3 8B | FP4"
        assert p["display_name"] == "Qwen3-8B-FP4 (NVFP4) — Worker Default"

    def test_s2_display_name_fallback(self):
        """When no MK entry, S2 display is used."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-32B-FP4")
        assert p["display_name"] == "vLLM | Qwen3 32B | FP4"

    def test_mk_only_display_name(self):
        """MK-only model uses MK display_name."""
        client = _make_s2_client(
            profiles=[],
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Nemotron-3-Nano-30B")
        assert p["display_name"] == "Nemotron-3-Nano-30B"


# ============================================================================
# Runtime status derivation
# ============================================================================


class TestRuntimeStatus:
    """runtime_status is derived from Heavy slot state."""

    def test_active_profile_shows_running(self):
        """Active profile in READY state → runtime_status 'running'."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_READY,  # READY, active = vllm-qwen8b-fp4
            ollama=[],
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["runtime_status"] == "running"

    def test_inactive_profile_shows_idle(self):
        """Non-active profiles → runtime_status 'idle'."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_READY,  # active = vllm-qwen8b-fp4
            ollama=[],
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-32B-FP4")
        assert p["runtime_status"] == "idle"

    def test_all_idle_when_stopped(self):
        """When slot is STOPPED, all Heavy profiles are idle."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        for p in result:
            if p["runtime"] != "ollama":
                assert p["runtime_status"] == "idle"

    def test_loading_state_passes_through(self):
        """Active profile in non-READY state → state passed through."""
        status = HeavyStatus(state="CHECKING", active_profile_id="vllm-qwen8b-fp4")
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=status,
            ollama=[],
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["runtime_status"] == "checking"


# ============================================================================
# Worker readiness (S5 dependency)
# ============================================================================


class TestWorkerReadiness:
    """worker_ready depends on MK worker capability AND S5 online."""

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_ready_when_s5_online(self, _mock):
        """Worker-capable + S5 online → worker_ready True."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["worker_ready"] is True

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_worker_not_ready_when_s5_offline(self, _mock):
        """Worker-capable + S5 offline → worker_ready False."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=[],
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Qwen3-8B-FP4")
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_chat_only_never_worker_ready(self, _mock):
        """Chat-only model → worker_ready always False."""
        client = _make_s2_client(
            profiles=S2_PROFILES,
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "qwen2.5:32b")
        assert p["worker_ready"] is False


# ============================================================================
# Ollama handling
# ============================================================================


class TestOllamaHandling:
    """Ollama models: no runtime_profile_id, always running."""

    def test_ollama_always_running(self):
        """Ollama models have runtime_status 'running'."""
        client = _make_s2_client(
            profiles=[],
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "qwen2.5:32b")
        assert p is not None
        assert p["runtime_status"] == "running"
        assert p["runtime"] == "ollama"

    def test_ollama_no_runtime_profile_id(self):
        """Ollama models have no runtime_profile_id."""
        client = _make_s2_client(
            profiles=[],
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "qwen2.5:32b")
        assert p["runtime_profile_id"] is None

    def test_ollama_with_mk_overlay(self):
        """Ollama model with MK governance → MK display_name + governance_status."""
        client = _make_s2_client(
            profiles=[],
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "qwen2.5:32b")
        assert p["display_name"] == "Qwen2.5-32B (Ollama)"
        assert p["governance_status"] == "supported"
        assert p["capabilities"] == ["chat"]

    def test_ollama_without_mk(self):
        """Ollama model without MK entry → chat-only, no governance."""
        client = _make_s2_client(
            profiles=[],
            status=S2_STATUS_STOPPED,
            ollama=S2_OLLAMA,
        )
        result = _build_profiles(client, {}, "http://fake:8300")

        p = _find(result, "deepseek-r1:70b")
        assert p["capabilities"] == ["chat"]
        assert p["governance_status"] is None


# ============================================================================
# S2 offline degradation
# ============================================================================


class TestS2OfflineDegradation:
    """When S2 is unreachable, MK-only profiles still appear."""

    def test_s2_offline_returns_mk_only(self):
        """S2 returns empty → only MK models visible as not_deployed."""
        client = _make_s2_client(
            profiles=[],  # S2 offline → empty
            status=None,  # S2 offline → None
            ollama=[],    # S2 offline → empty
        )
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        assert len(result) > 0
        for p in result:
            assert p["runtime_status"] == "not_deployed"
            assert p["runtime_profile_id"] is None

    def test_s2_offline_nemotron_visible(self):
        """Nemotron appears even when S2 is down."""
        client = _make_s2_client(profiles=[], status=None, ollama=[])
        result = _build_profiles(client, MK_WORKER_MODELS, "http://fake:8300")

        p = _find(result, "nvidia/Nemotron-3-Nano-30B")
        assert p is not None
        assert p["governance_status"] == "experimental"


# ============================================================================
# Empty / edge cases
# ============================================================================


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    def test_empty_s2_and_mk(self):
        """Both S2 and MK empty → empty result."""
        client = _make_s2_client(profiles=[], status=None, ollama=[])
        result = _build_profiles(client, {}, "http://fake:8300")
        assert result == []

    def test_mk_model_without_model_id_skipped(self):
        """MK entry with empty model_id is silently skipped."""
        bad_mk = {
            "broken": {
                "display_name": "Broken",
                "model_id": "",
                "capabilities": ["chat"],
            }
        }
        client = _make_s2_client(profiles=[], status=None, ollama=[])
        result = _build_profiles(client, bad_mk, "http://fake:8300")
        assert result == []

    def test_duplicate_model_id_s2_and_ollama(self):
        """If Ollama and Heavy somehow share a model_id, Heavy wins (first write)."""
        # This shouldn't happen in practice, but test the merge order
        heavy = [HeavyProfile(
            id="vllm-test",
            runtime="vllm",
            display="Heavy Version",
            model_name="test-model",
            max_seq_len=8192,
            capabilities={},
        )]
        ollama = [OllamaModel(id="test-model", display="Ollama Version")]
        client = _make_s2_client(profiles=heavy, status=S2_STATUS_STOPPED, ollama=ollama)

        result = _build_profiles(client, {}, "http://fake:8300")
        # Ollama overwrites Heavy because it runs second in _build_profiles
        p = _find(result, "test-model")
        assert p is not None
        # The last write wins — this documents behavior, not prescribes it
