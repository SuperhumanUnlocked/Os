# ---
# Header_Standard: "V1.4"
# Title: "S2 Registry Integration Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.S2Registry"
# FilePath: "Gepetto/EC/router/tests/test_s2_registry.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for AP-4: S2 reads profiles from Registry DB.
#   Verifies load_from_registry(), GEPETTO_SPARK_HOST override,
#   status write-back, and fallback behavior.
# DocID: "s2-test-registry-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Router.Config.RuntimesLoader.load_from_registry"
#   - "Gepetto.EC.Registry"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for AP-4: S2 Registry Integration.

Key verifications:
  - load_from_registry builds correct RuntimesConfig from Registry DB
  - Heavy profiles have correct fields (id, runtime, display, endpoint, etc.)
  - Ollama models extracted from Registry (runtime=="ollama")
  - SparkConfig built from runtime.json dict
  - GEPETTO_SPARK_HOST override applies to spark host, ollama, and heavy endpoints
  - Capabilities JSON parsed to CapabilitiesConfig
  - Warmup config from Registry instance fields
  - Empty registry → empty profiles (no crash)
  - Status write-back: fire-and-forget, never raises
  - set_runtimes_config singleton behavior
"""

import json
import os

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.config.runtimes_loader import (
    load_from_registry,
    _replace_url_host,
)
from Gepetto.EC.router.config.runtimes_schema import (
    RuntimesConfig,
    ProfileConfig,
    OllamaModelConfig,
)


# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-03-22T12:00:00+00:00"

# Minimal runtime.json dict for tests (no file I/O needed)
RUNTIME_JSON = {
    "spark": {
        "host": "127.0.0.1",
        "agent_port": 8000,
        "health_defaults": {
            "backoff_sec": [1, 2, 5],
            "timeout_sec": 60,
        },
    },
    "ollama": {
        "endpoint": "http://127.0.0.1:11434",
        "health_url": "http://127.0.0.1:11434/api/tags",
    },
}


@pytest.fixture
def store(tmp_path):
    db_path = tmp_path / "test.db"
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


def _add_instance(store, pid, model_id, runtime="vllm", **kw):
    """Insert a RuntimeInstance row with sensible test defaults.

    `model_display_name` defaults to `model_id` when not given — keeps tests
    that rely on the ProfileConfig.display field happy without forcing every
    call site to supply it.

    `client_id` defaults to `internal_2` (Spark slot) since Migration 005
    enforces NOT NULL on the column.
    """
    kw.setdefault("model_display_name", model_id)
    kw.setdefault("client_id", "internal_2")
    store.add_instance(RuntimeInstance(
        runtime_profile_id=pid,
        model_id=model_id,
        runtime=runtime,
        device=kw.pop("device", "spark"),
        endpoint=kw.pop("endpoint", "http://127.0.0.1:8001"),
        health_url=kw.pop("health_url", "http://127.0.0.1:8001/v1/models"),
        last_updated=TS,
        registered_at=TS,
        **kw,
    ))


def _seed(store):
    """Seed: 3 models, 3 heavy instances (2 vllm + 1 trt), 1 ollama."""
    _add_instance(store, "vllm-qwen32b-fp4", "nvidia/Qwen3-32B-FP4",
                  runtime="vllm",
                  endpoint="http://127.0.0.1:8001",
                  health_url="http://127.0.0.1:8001/v1/models",
                  container_name="vllm_qwen32b",
                  start_script="vllm_qwen32b_start.sh",
                  stop_script="vllm_stop.sh",
                  max_seq_len=32768,
                  capabilities='{"openai_chat": true, "tools": true}',
                  warmup_prompt="Hello",
                  warmup_max_tokens=16,
                  warmup_timeout_sec=45,
                  model_display_name="Qwen3-32B-FP4",
                  model_family="Qwen3",
                  parameter_count="32B",
                  quantization="FP4")
    _add_instance(store, "trt-qwen32b-fp4", "nvidia/Qwen3-32B-FP4",
                  runtime="tensorrt",
                  endpoint="http://127.0.0.1:8002",
                  health_url="http://127.0.0.1:8002/v1/models",
                  container_name="trt_qwen32b",
                  start_script="trt_qwen32b_start.sh",
                  stop_script="trt_stop.sh",
                  max_seq_len=32768,
                  model_display_name="Qwen3-32B-FP4")
    _add_instance(store, "vllm-qwen8b-fp4", "nvidia/Qwen3-8B-FP4",
                  runtime="vllm",
                  endpoint="http://127.0.0.1:8001",
                  health_url="http://127.0.0.1:8001/v1/models",
                  container_name="vllm_qwen8b",
                  start_script="vllm_qwen8b_start.sh",
                  stop_script="vllm_stop.sh",
                  max_seq_len=32768,
                  model_display_name="Qwen3-8B-FP4")
    _add_instance(store, "ollama-qwen2.5:32b", "qwen2.5:32b",
                  runtime="ollama",
                  endpoint=None,
                  health_url=None,
                  model_display_name="Qwen 2.5 32B")


def _find_profile(config: RuntimesConfig, profile_id: str) -> ProfileConfig | None:
    for p in config.runtimes.heavy.profiles:
        if p.id == profile_id:
            return p
    return None


# =====================================================================
# load_from_registry: Basic Construction
# =====================================================================

class TestLoadFromRegistry:
    """Core: load_from_registry builds RuntimesConfig correctly."""

    def test_heavy_profile_count(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert len(cfg.runtimes.heavy.profiles) == 3

    def test_ollama_model_count(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert len(cfg.runtimes.ollama.models) == 1

    def test_ollama_model_fields(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        m = cfg.runtimes.ollama.models[0]
        assert m.id == "qwen2.5:32b"
        assert m.display == "Qwen 2.5 32B"

    def test_ollama_endpoint_from_config(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtimes.ollama.endpoint == "http://127.0.0.1:11434"
        assert cfg.runtimes.ollama.health_url == "http://127.0.0.1:11434/api/tags"

    def test_empty_registry(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert len(cfg.runtimes.heavy.profiles) == 0
        assert len(cfg.runtimes.ollama.models) == 0

    def test_returns_runtimes_config(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert isinstance(cfg, RuntimesConfig)


# =====================================================================
# Heavy Profile Fields
# =====================================================================

class TestHeavyProfileFields:
    """Profile fields correctly mapped from Registry instances."""

    def test_profile_id(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p is not None

    def test_runtime_type(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.runtime == "vllm"
        p2 = _find_profile(cfg, "trt-qwen32b-fp4")
        assert p2.runtime == "tensorrt"

    def test_display_name(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.display == "Qwen3-32B-FP4"

    def test_model_name(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.model_name == "nvidia/Qwen3-32B-FP4"

    def test_endpoint(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.endpoint == "http://127.0.0.1:8001"

    def test_health_url(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.health_url == "http://127.0.0.1:8001/v1/models"

    def test_container_name(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.container_name == "vllm_qwen32b"

    def test_scripts(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.start_script == "vllm_qwen32b_start.sh"
        assert p.stop_script == "vllm_stop.sh"

    def test_max_seq_len(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.max_seq_len == 32768

    def test_max_seq_len_default(self, store):
        """Instance with no max_seq_len gets default 8192."""
        _add_instance(store, "vllm-test", "test/model",
                      runtime="vllm", container_name="c", start_script="s.sh",
                      stop_script="stop.sh", max_seq_len=None)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-test")
        assert p.max_seq_len == 8192


# =====================================================================
# Capabilities Parsing
# =====================================================================

class TestCapabilitiesParsing:
    """Capabilities JSON → CapabilitiesConfig."""

    def test_tools_enabled(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.capabilities.openai_chat is True
        assert p.capabilities.tools is True

    def test_default_capabilities(self, store):
        """Instance with empty capabilities gets defaults."""
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "trt-qwen32b-fp4")
        # Default: openai_chat=True, tools=False
        assert p.capabilities.openai_chat is True
        assert p.capabilities.tools is False

    def test_invalid_capabilities_json(self, store):
        """Malformed JSON falls back to defaults."""
        _add_instance(store, "vllm-test", "test/model",
                      runtime="vllm", container_name="c", start_script="s.sh",
                      stop_script="stop.sh", capabilities="INVALID_JSON")
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-test")
        assert p.capabilities.openai_chat is True  # default
        assert p.capabilities.tools is False        # default


# =====================================================================
# Warmup Config
# =====================================================================

class TestWarmupConfig:
    """Warmup config mapped from Registry instance fields."""

    def test_custom_warmup(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.warmup.prompt == "Hello"
        assert p.warmup.max_tokens == 16
        assert p.warmup.timeout_sec == 45

    def test_default_warmup(self, store):
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "trt-qwen32b-fp4")
        assert p.warmup.prompt == "Hi"
        assert p.warmup.max_tokens == 8
        assert p.warmup.timeout_sec == 30


# =====================================================================
# SparkConfig
# =====================================================================

class TestSparkConfig:
    """SparkConfig built from runtime.json dict."""

    def test_spark_host(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.spark.host == "127.0.0.1"

    def test_agent_port(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.spark.agent_port == 8000

    def test_agent_url(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.spark.get_agent_url() == "http://127.0.0.1:8000"


# =====================================================================
# Health Defaults
# =====================================================================

class TestHealthDefaults:
    """Health defaults from runtime.json."""

    def test_backoff_sec(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtimes.heavy.health_defaults.backoff_sec == [1, 2, 5]

    def test_timeout_sec(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtimes.heavy.health_defaults.timeout_sec == 60


# =====================================================================
# GEPETTO_SPARK_HOST Override
# =====================================================================

class TestSparkHostOverride:
    """GEPETTO_SPARK_HOST applies to all Spark-related URLs."""

    def test_spark_host_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.spark.host == "192.168.50.151"

    def test_agent_url_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.spark.get_agent_url() == "http://192.168.50.151:8000"

    def test_ollama_endpoint_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtimes.ollama.endpoint == "http://192.168.50.151:11434"

    def test_ollama_health_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtimes.ollama.health_url == "http://192.168.50.151:11434/api/tags"

    def test_heavy_endpoint_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.endpoint == "http://192.168.50.151:8001"

    def test_heavy_health_url_overridden(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.health_url == "http://192.168.50.151:8001/v1/models"

    def test_trt_port_preserved(self, store, monkeypatch):
        """TRT on port 8002 — host overridden, port preserved."""
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "192.168.50.151")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "trt-qwen32b-fp4")
        assert p.endpoint == "http://192.168.50.151:8002"

    def test_no_override_without_env(self, store, monkeypatch):
        monkeypatch.delenv("GEPETTO_SPARK_HOST", raising=False)
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.endpoint == "http://127.0.0.1:8001"


# =====================================================================
# Status Write-Back (fire-and-forget)
# =====================================================================

class TestStatusWriteBack:
    """RuntimeManager._registry_write_status: fire-and-forget."""

    def _make_manager(self, store):
        """Create a minimal RuntimeManager with lifecycle store wired up.

        BL-051 AP-7 7-δ: status writes go through RuntimeLifecycleStore;
        registry_store is no longer the writer surface.
        """
        from unittest.mock import MagicMock
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager
        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        ssh = MagicMock()
        return RuntimeManager(
            cfg, ssh,
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

    def test_write_loading(self, store):
        mgr = self._make_manager(store)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "LOADING"

    def test_write_running(self, store):
        mgr = self._make_manager(store)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "RUNNING")
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "RUNNING"

    def test_write_error(self, store):
        mgr = self._make_manager(store)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "ERROR")
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "ERROR"

    def test_write_off_after_running(self, store):
        mgr = self._make_manager(store)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "RUNNING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "OFF")
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "OFF"

    def test_invalid_transition_does_not_raise(self, store):
        """Stale status (e.g., from crash) → write fails but doesn't raise."""
        mgr = self._make_manager(store)
        # Force a stale state: RUNNING (DB) but trying to write LOADING
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        # Now try LOADING again — invalid transition (RUNNING → LOADING)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        # Should not raise, status unchanged
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "RUNNING"

    def test_nonexistent_profile_does_not_raise(self, store):
        """Write for unknown profile: logged, not raised."""
        mgr = self._make_manager(store)
        mgr._registry_write_status("nonexistent-profile", "LOADING")
        # No exception

    def test_no_store_is_noop(self, store):
        """Manager without lifecycle_store: writes are silently skipped.

        BL-051 AP-7 7-δ: skipping is keyed on lifecycle_store, not
        registry_store. Concept §2.5 forbids a fallback path on
        RegistryStore.update_status() — leaving registry_store wired up
        without a lifecycle_store must NOT cause writes.
        """
        from unittest.mock import MagicMock
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        ssh = MagicMock()
        # registry_store wired, lifecycle_store explicitly None.
        mgr = RuntimeManager(
            cfg, ssh,
            registry_store=store,
            lifecycle_store=None,
        )
        # Capture pre-state, attempt write, verify no change.
        pre = store.get_instance("vllm-qwen32b-fp4").runtime_status
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        post = store.get_instance("vllm-qwen32b-fp4").runtime_status
        assert pre == post  # no write happened

    def test_lifecycle_store_is_the_writer(self, store):
        """BL-051 AP-7 7-δ: cutover proof.

        With registry_store=None and lifecycle_store wired up, status
        writes must still succeed — because the writer path is the
        lifecycle store, not the registry store directly.
        """
        from unittest.mock import MagicMock
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager
        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        ssh = MagicMock()
        mgr = RuntimeManager(
            cfg, ssh,
            registry_store=None,                     # explicitly None
            lifecycle_store=RuntimeLifecycleStore(store),  # the writer
        )
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        inst = store.get_instance("vllm-qwen32b-fp4")
        assert inst.runtime_status == "LOADING"

    def test_multi_active_heavies_via_manager(self, store):
        """BL-051 AP-7 7-α + 7-δ: backend allows multi-active per device.

        S2's `_registry_write_status` delegates to
        RuntimeLifecycleStore.update_runtime_lifecycle (7-δ cutover),
        which goes through RegistryStore.update_status, which post-7-α
        writes only the target instance. Two Heavy profiles on the same
        device can both reach RUNNING via the manager surface without
        one demoting the other.

        Single-active enforcement is a UI-state-machine concern
        (Concept v0.8.4 §2.5), not a backend or S2-manager concern.
        """
        mgr = self._make_manager(store)
        # Load profile A
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "RUNNING")
        # Load profile B — pre-7-α this would have demoted A.
        mgr._registry_write_status("trt-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("trt-qwen32b-fp4", "RUNNING")
        # Both stay RUNNING.
        inst_a = store.get_instance("vllm-qwen32b-fp4")
        inst_b = store.get_instance("trt-qwen32b-fp4")
        assert inst_a.runtime_status == "RUNNING"
        assert inst_b.runtime_status == "RUNNING"


# =====================================================================
# Live Registry Reads (BL-002)
# =====================================================================

class TestLiveRegistryReads:
    """BL-002: RuntimeManager reads profiles live from Registry DB."""

    def _make_manager(self, store):
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager
        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        return RuntimeManager(
            cfg, "http://127.0.0.1:8000",
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

    def test_get_profiles_returns_heavy_only(self, store, monkeypatch):
        """get_profiles returns Heavy profiles, not Ollama."""
        monkeypatch.setattr("Gepetto.EC.registry.store._DEFAULT_DB_PATH", store._db_path)
        mgr = self._make_manager(store)
        profiles = mgr.get_profiles()
        runtimes = {p.runtime for p in profiles}
        assert "ollama" not in runtimes
        assert len(profiles) == 3

    def test_new_profile_visible_without_restart(self, store, monkeypatch):
        """Profile added after RuntimeManager creation is immediately visible."""
        monkeypatch.setattr("Gepetto.EC.registry.store._DEFAULT_DB_PATH", store._db_path)
        mgr = self._make_manager(store)
        assert len(mgr.get_profiles()) == 3

        _add_instance(store, "vllm-new", "test/new-model",
                      runtime="vllm", container_name="c",
                      start_script="s.sh", stop_script="stop.sh")

        profiles = mgr.get_profiles()
        assert len(profiles) == 4
        ids = [p.id for p in profiles]
        assert "vllm-new" in ids

    def test_find_profile_finds_new_profile(self, store, monkeypatch):
        """_find_profile finds a profile added after creation."""
        monkeypatch.setattr("Gepetto.EC.registry.store._DEFAULT_DB_PATH", store._db_path)
        mgr = self._make_manager(store)
        assert mgr._find_profile("vllm-new") is None

        _add_instance(store, "vllm-new", "test/new-model",
                      runtime="vllm", container_name="c",
                      start_script="s.sh", stop_script="stop.sh")

        p = mgr._find_profile("vllm-new")
        assert p is not None
        assert p.id == "vllm-new"
        assert p.model_name == "test/new-model"

    def test_store_unavailable_returns_empty(self, store, monkeypatch):
        """If Registry DB can't be opened, get_profiles returns empty list."""
        monkeypatch.setattr("Gepetto.EC.registry.store._DEFAULT_DB_PATH", store._db_path)
        mgr = self._make_manager(store)
        assert len(mgr.get_profiles()) == 3

        # Make RegistryStore constructor raise on next call
        class BrokenStore:
            def __init__(self, *a, **kw):
                raise RuntimeError("DB unavailable")

        monkeypatch.setattr("Gepetto.EC.registry.store.RegistryStore", BrokenStore)
        assert mgr.get_profiles() == []
        assert mgr._find_profile("vllm-qwen32b-fp4") is None


# =====================================================================
# URL Host Replacement (helper)
# =====================================================================

class TestReplaceUrlHost:
    """_replace_url_host preserves scheme, port, path."""

    def test_basic(self):
        assert _replace_url_host("http://127.0.0.1:8001", "10.0.0.1") == "http://10.0.0.1:8001"

    def test_with_path(self):
        assert _replace_url_host("http://127.0.0.1:8001/v1/models", "10.0.0.1") == "http://10.0.0.1:8001/v1/models"

    def test_no_port(self):
        assert _replace_url_host("http://localhost", "10.0.0.1") == "http://10.0.0.1"

    def test_preserves_scheme(self):
        assert _replace_url_host("https://127.0.0.1:443/api", "10.0.0.1") == "https://10.0.0.1:443/api"
