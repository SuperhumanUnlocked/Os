# ---
# Header_Standard: "V1.4"
# Title: "M2 Registry-Backed Profiles Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.RegistryProfiles"
# FilePath: "Gepetto/M2/tests/test_profiles_registry.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for M2 /api/profiles backed by Registry DB (WP 3.4x).
#   Verifies 1:N resolution, MK governance overlay on multiple instances,
#   capabilities from S0, Ollama handling, display_name from S0.
# DocID: "m2-test-regprofiles-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Service._build_profiles_from_registry"
#   - "Gepetto.EC.Registry"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for WP 3.4x: Registry-backed _build_profiles_from_registry().

Key verifications:
  - 1:N resolution: same model_id → multiple profile entries (vllm + trt)
  - MK governance overlay applies to ALL instances of a model
  - Capabilities derived from S0 capabilities_dict["tools"]
  - Ollama instances appear without agent_spec
  - MK-only models show as not_deployed
  - display_name from S0 (MK no longer overrides)
  - worker_ready requires S0 tools:true + MK governance + S5 online
  - Output sorted by model_id
"""

import json

import pytest
from unittest.mock import patch

from Gepetto.EC.registry.models import Model, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.M2.service import _build_profiles_from_registry


# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-03-22T12:00:00+00:00"

TOOLS_TRUE = json.dumps({"openai_chat": True, "tools": True, "json_mode": True})
TOOLS_FALSE = json.dumps({"openai_chat": True, "tools": False})


@pytest.fixture
def store(tmp_path):
    s = RegistryStore(tmp_path / "test.db")
    yield s
    s.close()


def _add_model(store, model_id, display_name, **kw):
    store.add_model(Model(
        model_id=model_id,
        display_name=display_name,
        registered_at=TS,
        **kw,
    ))


def _add_instance(store, pid, model_id, runtime="vllm", endpoint="http://127.0.0.1:8001",
                  capabilities=None, **kw):
    store.add_instance(RuntimeInstance(
        runtime_profile_id=pid,
        model_id=model_id,
        runtime=runtime,
        device=kw.pop("device", "spark"),
        endpoint=endpoint,
        last_updated=TS,
        registered_at=TS,
        capabilities=capabilities or TOOLS_TRUE,
        **kw,
    ))


def _seed_basic(store):
    """Seed: 2 models, 3 heavy instances (1:N), 1 ollama."""
    _add_model(store, "nvidia/Qwen3-32B-FP4", "Qwen3-32B-FP4",
               model_family="Qwen3", parameter_count="32B", quantization="FP4")
    _add_model(store, "nvidia/Qwen3-8B-FP4", "Qwen3-8B-FP4")
    _add_model(store, "qwen2.5:32b", "Qwen 2.5 32B")

    _add_instance(store, "vllm-qwen32b-fp4", "nvidia/Qwen3-32B-FP4",
                  runtime="vllm", endpoint="http://127.0.0.1:8001",
                  max_seq_len=32768, capabilities=TOOLS_TRUE)
    _add_instance(store, "trt-qwen32b-fp4", "nvidia/Qwen3-32B-FP4",
                  runtime="tensorrt", endpoint="http://127.0.0.1:8002",
                  max_seq_len=32768, capabilities=TOOLS_TRUE)
    _add_instance(store, "vllm-qwen8b-fp4", "nvidia/Qwen3-8B-FP4",
                  runtime="vllm", endpoint="http://127.0.0.1:8001",
                  max_seq_len=32768, capabilities=TOOLS_TRUE)
    _add_instance(store, "ollama-qwen2.5:32b", "qwen2.5:32b",
                  runtime="ollama", endpoint=None, capabilities=TOOLS_FALSE)


# WP 3.4x: MK governance overlay keyed by model_id (governance fields only)
MK_GOVERNANCE = {
    "nvidia/Qwen3-8B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
    "nvidia/Qwen3-32B-FP4": {
        "status": "recommended",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 32768,
    },
    # Not deployed — no matching Registry instance
    "nvidia/Nemotron-Not-Deployed": {
        "status": "experimental",
        "max_tokens": 4096,
        "temperature": 0,
        "context_limit": 16384,
    },
}


def _find(profiles, runtime_profile_id):
    for p in profiles:
        if p.get("runtime_profile_id") == runtime_profile_id:
            return p
    return None


def _find_by_model(profiles, model_id):
    return [p for p in profiles if p["model_id"] == model_id]


# =====================================================================
# 1:N Resolution (the core fix)
# =====================================================================

class TestOneToNResolution:
    """Qwen3-32B-FP4 has vllm + trt → 2 separate profile entries."""

    def test_dual_runtime_entries(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        qwen32_entries = _find_by_model(result, "nvidia/Qwen3-32B-FP4")
        assert len(qwen32_entries) == 2

    def test_vllm_entry_has_correct_pid(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen32b-fp4")
        assert p is not None
        assert p["runtime"] == "vllm"
        assert p["model_id"] == "nvidia/Qwen3-32B-FP4"

    def test_trt_entry_has_correct_pid(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "trt-qwen32b-fp4")
        assert p is not None
        assert p["runtime"] == "tensorrt"
        assert p["model_id"] == "nvidia/Qwen3-32B-FP4"

    def test_total_count(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        assert len(result) == 4  # 3 heavy + 1 ollama


# =====================================================================
# MK Governance Overlay on Multiple Instances
# =====================================================================

class TestMKOverlayMultiInstance:
    """MK governance overlay applies to ALL instances of a model."""

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_mk_overlay_on_both_runtimes(self, _mock, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")

        vllm = _find(result, "vllm-qwen32b-fp4")
        trt = _find(result, "trt-qwen32b-fp4")

        # Both get S0-derived capabilities (tools:true in seed)
        assert vllm["capabilities"] == ["chat", "worker"]
        assert trt["capabilities"] == ["chat", "worker"]
        # Both get MK governance overlay
        assert vllm["governance_status"] == "recommended"
        assert trt["governance_status"] == "recommended"
        assert vllm["max_tokens"] == 4096
        assert trt["max_tokens"] == 4096

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_display_name_from_s0(self, _mock, store):
        """WP 3.4x: display_name comes from S0, not MK governance."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")

        vllm = _find(result, "vllm-qwen32b-fp4")
        trt = _find(result, "trt-qwen32b-fp4")
        # S0 display_name (from Model table), not MK
        assert vllm["display_name"] == "Qwen3-32B-FP4"
        assert trt["display_name"] == "Qwen3-32B-FP4"

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_ready_on_both(self, _mock, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")

        vllm = _find(result, "vllm-qwen32b-fp4")
        trt = _find(result, "trt-qwen32b-fp4")
        assert vllm["worker_ready"] is True
        assert trt["worker_ready"] is True


# =====================================================================
# MK-Only (not deployed)
# =====================================================================

class TestMKOnlyNotDeployed:

    def test_mk_only_shows_not_deployed(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        nemotron = [p for p in result if p["model_id"] == "nvidia/Nemotron-Not-Deployed"]
        assert len(nemotron) == 1
        assert nemotron[0]["runtime_status"] == "not_deployed"
        assert nemotron[0]["runtime_profile_id"] is None

    def test_mk_only_has_governance(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        nemotron = [p for p in result if p["model_id"] == "nvidia/Nemotron-Not-Deployed"][0]
        assert nemotron["governance_status"] == "experimental"
        assert nemotron["capabilities"] == ["chat", "worker"]


# =====================================================================
# Display Name from S0
# =====================================================================

class TestRegistryDisplayName:

    def test_s0_display_name_used(self, store):
        """WP 3.4x: display_name always from S0, governance has no display_name."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["display_name"] == "Qwen3-8B-FP4"

    def test_registry_fallback(self, store):
        """No MK entry → Registry display_name used (same as with MK)."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["display_name"] == "Qwen3-8B-FP4"


# =====================================================================
# Capabilities from S0
# =====================================================================

class TestCapabilitiesFromS0:

    def test_tools_true_gets_worker(self, store):
        """S0 tools:true → capabilities includes 'worker'."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["capabilities"] == ["chat", "worker"]

    def test_tools_false_chat_only(self, store):
        """S0 tools:false → capabilities is ['chat']."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "ollama-qwen2.5:32b")
        assert p["capabilities"] == ["chat"]


# =====================================================================
# Runtime Status from Registry
# =====================================================================

class TestRegistryRuntimeStatus:

    def test_default_idle(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen32b-fp4")
        assert p["runtime_status"] == "idle"

    def test_running_from_registry(self, store):
        _seed_basic(store)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen32b-fp4")
        assert p["runtime_status"] == "running"


# =====================================================================
# Ollama Handling
# =====================================================================

class TestRegistryOllama:

    def test_ollama_appears(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "ollama-qwen2.5:32b")
        assert p is not None
        assert p["runtime"] == "ollama"
        assert p["model_id"] == "qwen2.5:32b"

    def test_ollama_runtime_status(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "ollama-qwen2.5:32b")
        assert p["runtime_status"] == "idle"


# =====================================================================
# Worker Readiness
# =====================================================================

class TestRegistryWorkerReady:

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_worker_ready_s5_online(self, _mock, store):
        """tools:true + governed + S5 online → worker_ready True."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["worker_ready"] is True

    @patch("Gepetto.M2.service.check_s5_available", return_value=False)
    def test_worker_not_ready_s5_offline(self, _mock, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_tools_true_no_governance_not_ready(self, _mock, store):
        """tools:true but no governance entry → worker_ready False."""
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "vllm-qwen8b-fp4")
        assert p["worker_ready"] is False

    @patch("Gepetto.M2.service.check_s5_available", return_value=True)
    def test_chat_only_never_worker_ready(self, _mock, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        p = _find(result, "ollama-qwen2.5:32b")
        assert p["worker_ready"] is False


# =====================================================================
# Sorting & Edge Cases
# =====================================================================

class TestRegistryEdgeCases:

    def test_sorted_by_model_id(self, store):
        _seed_basic(store)
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        ids = [p["model_id"] for p in result]
        assert ids == sorted(ids)

    def test_empty_registry_and_mk(self, store):
        result = _build_profiles_from_registry(store, {}, "http://fake:8300")
        assert result == []

    def test_empty_registry_mk_only(self, store):
        result = _build_profiles_from_registry(store, MK_GOVERNANCE, "http://fake:8300")
        assert len(result) > 0
        for p in result:
            assert p["runtime_status"] == "not_deployed"

    def test_mk_empty_key_creates_entry(self, store):
        """Empty string as governance key → creates mk-entry (edge case)."""
        _seed_basic(store)
        bad_gov = {"": {"status": "broken", "max_tokens": 1024}}
        result = _build_profiles_from_registry(store, bad_gov, "http://fake:8300")
        # 4 registry + 1 mk-only for empty key
        assert len(result) == 5
