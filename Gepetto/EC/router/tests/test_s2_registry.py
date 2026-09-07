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
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Integration tests for S2 Registry: verifies load_from_registry, the
#   neutral runtime-target projection (retired GEPETTO_SPARK_HOST has no
#   effect), status write-back via lifecycle store, and live registry reads.
# DocID: "s2-test-registry-001"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Router.Config.RuntimesLoader.load_from_registry"
#   - "Gepetto.EC.Registry"
# DependsOn:
#   - "pip:pytest"
# ---

"""
S2 Registry integration: load_from_registry construction, the neutral
runtime-target projection of ollama and heavy endpoints (address only; the
retired GEPETTO_SPARK_HOST cannot move them), capabilities and warmup parsing,
empty-registry no-crash, and fire-and-forget status write-back (never raises).
"""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from Gepetto.config.errors import RuntimeEndpointProjectionError
from Gepetto.config.models import (
    MainHostConfig,
    RuntimeConfig,
    RuntimeTargetConfig,
    UiConfig,
)
from Gepetto.config.models import (
    OllamaConfig as CoreOllamaConfig,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.config.runtimes_loader import (
    RegistryProfileProjectionError,
    load_from_registry,
)
from Gepetto.EC.router.config.runtimes_schema import (
    ProfileConfig,
    RuntimesConfig,
)

# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-03-22T12:00:00+00:00"

# Typed static contract for tests (no file I/O needed).
RUNTIME_JSON = RuntimeConfig(
    mainhost=MainHostConfig(
        paths={
            "logs_dir": "var/log", "data_dir": "var/data",
            "caddy_bin": "EC/caddy/caddy.exe",
            "caddyfile": "EC/caddy/Caddyfile", "ui_root": "EC/ui",
        },
        services={
            name: {"host": "127.0.0.1", "port": port}
            for name, port in {
                "access": 8100, "router": 8000, "m2": 8200,
                "workerbee": 8300, "caddy": 8080,
            }.items()
        },
    ),
    runtime_target=RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults={"backoff_sec": [1, 2, 5], "timeout_sec": 60},
    ),
    ollama=CoreOllamaConfig(
        endpoint="http://127.0.0.1:11434",
        health_url="http://127.0.0.1:11434/api/tags",
    ),
    ui=UiConfig(open_browser=True),
    bundle_root=Path("."),
    fingerprint="test",
)
REMOTE_RUNTIME_CONFIG = replace(
    RUNTIME_JSON,
    runtime_target=RuntimeTargetConfig(
        endpoint="http://192.168.50.151:8000",
        health_defaults={"backoff_sec": [1, 2, 5], "timeout_sec": 60},
    ),
)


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
    if runtime != "ollama":
        kw.setdefault("context_ui_max", 32768)
        kw.setdefault(
            "capabilities",
            json.dumps({
                "openai_chat": True,
                "openai_models": True,
                "tools": False,
                "json_mode": False,
            }),
        )
    # The projection reads context_ui_max, and since BL-050 AP-X that is the
    # only context column on the row: `max_seq_len` was dropped in migration
    # 011. The helper used to seed it and mirror it into context_ui_max; now
    # callers state context_ui_max directly, including the None/0/-1 cases the
    # negative tests pass (which is why the default above is a setdefault).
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
                  context_ui_max=32768,
                  capabilities=(
                      '{"openai_chat": true, "openai_models": true, '
                      '"tools": true, "json_mode": false}'
                  ),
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
                  context_ui_max=32768,
                  model_display_name="Qwen3-32B-FP4")
    _add_instance(store, "vllm-qwen8b-fp4", "nvidia/Qwen3-8B-FP4",
                  runtime="vllm",
                  endpoint="http://127.0.0.1:8001",
                  health_url="http://127.0.0.1:8001/v1/models",
                  container_name="vllm_qwen8b",
                  start_script="vllm_qwen8b_start.sh",
                  stop_script="vllm_stop.sh",
                  context_ui_max=32768,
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

    def test_context_ceiling_comes_from_context_ui_max(self, store):
        """BL-050 AP-2: the projected ceiling is context_ui_max.

        The disagreement this test used to stage -- context_ui_max 131072
        against a retired max_seq_len 32768 -- is no longer constructible:
        migration 011 dropped the second column (AP-X). What survives is the
        half that still has content: the projection reads context_ui_max and
        carries a value that is NOT the fixture default, so a hard-coded
        ceiling anywhere in the projection would still fail here."""
        _add_instance(
            store, "vllm-divergent", "test/model", runtime="vllm",
            container_name="c", start_script="s.sh", stop_script="stop.sh",
            context_ui_max=131072,
        )
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-divergent")
        assert p.max_seq_len == 131072

    def test_a_row_without_a_context_ceiling_does_not_project(self, store):
        """A NULL context_ui_max refuses rather than falling back.

        AP-2 phrased this as "max_seq_len alone is not sufficient"; with that
        column dropped in migration 011 there is nothing left to fall back TO,
        and the assertion becomes the simpler and stronger one: no ceiling, no
        projection, named error."""
        _add_instance(
            store, "vllm-legacy-only", "test/model", runtime="vllm",
            container_name="c", start_script="s.sh", stop_script="stop.sh",
            context_ui_max=None,
        )
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-legacy-only\.context_ui_max\]",
        ):
            load_from_registry(store, RUNTIME_JSON)

    def test_missing_context_ceiling_is_explicit(self, store):
        """Router must not invent a sequence length for an incomplete row."""
        _add_instance(store, "vllm-test", "test/model",
                      runtime="vllm", container_name="c", start_script="s.sh",
                      stop_script="stop.sh", context_ui_max=None)
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-test\.context_ui_max\]",
        ):
            load_from_registry(store, RUNTIME_JSON)

    @pytest.mark.parametrize("invalid", [0, -1])
    def test_invalid_context_ceiling_is_explicit(self, store, invalid):
        _add_instance(
            store, "vllm-test", "test/model", runtime="vllm",
            context_ui_max=invalid,
        )
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-test\.context_ui_max\]",
        ):
            load_from_registry(store, RUNTIME_JSON)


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

    def test_missing_known_capabilities_are_not_defaulted(self, store):
        _add_instance(
            store, "vllm-test", "test/model",
            runtime="vllm", capabilities="{}",
        )
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-test\.capabilities\]",
        ):
            load_from_registry(store, RUNTIME_JSON)

    def test_invalid_capabilities_json(self, store):
        """Malformed JSON raises a named sanitized projection failure."""
        secret = "synthetic-secret-invalid-json"
        _add_instance(store, "vllm-test", "test/model",
                      runtime="vllm", container_name="c", start_script="s.sh",
                      stop_script="stop.sh", capabilities=secret)
        with pytest.raises(RegistryProfileProjectionError) as raised:
            load_from_registry(store, RUNTIME_JSON)
        assert "REGISTRY_PROFILE_PROJECTION_ERROR[vllm-test.capabilities]" in str(
            raised.value
        )
        assert secret not in str(raised.value)

    def test_invalid_known_capability_type_is_explicit(self, store):
        _add_instance(
            store, "vllm-test", "test/model", runtime="vllm",
            capabilities=json.dumps({
                "openai_chat": True,
                "openai_models": True,
                "tools": "yes",
                "json_mode": False,
            }),
        )
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-test\.capabilities\]",
        ):
            load_from_registry(store, RUNTIME_JSON)

    def test_non_object_capabilities_are_explicit(self, store):
        _add_instance(
            store, "vllm-test", "test/model",
            runtime="vllm", capabilities="[]",
        )
        with pytest.raises(
            RegistryProfileProjectionError,
            match=r"REGISTRY_PROFILE_PROJECTION_ERROR\[vllm-test\.capabilities\]",
        ):
            load_from_registry(store, RUNTIME_JSON)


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
# Runtime target
# =====================================================================

class TestRuntimeTargetConfig:
    def test_agent_url(self, store):
        cfg = load_from_registry(store, RUNTIME_JSON)
        assert cfg.runtime_target.agent.endpoint == "http://127.0.0.1:8000"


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
# Runtime-target projection
# =====================================================================

class TestRuntimeTargetProjection:
    def test_agent_projection(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        assert cfg.runtime_target.agent.endpoint == "http://192.168.50.151:8000"

    def test_ollama_endpoint_projected(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        assert cfg.runtimes.ollama.endpoint == "http://192.168.50.151:11434"

    def test_ollama_health_projected(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        assert cfg.runtimes.ollama.health_url == "http://192.168.50.151:11434/api/tags"

    def test_heavy_endpoint_projected(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.endpoint == "http://192.168.50.151:8001"

    def test_heavy_health_url_projected(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.health_url == "http://192.168.50.151:8001/v1/models"

    def test_registry_trt_port_preserved(self, store):
        _seed(store)
        cfg = load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        p = _find_profile(cfg, "trt-qwen32b-fp4")
        assert p.endpoint == "http://192.168.50.151:8002"

    def test_retired_host_env_has_no_effect(self, store, monkeypatch):
        monkeypatch.setenv("GEPETTO_SPARK_HOST", "synthetic-secret-value")
        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        p = _find_profile(cfg, "vllm-qwen32b-fp4")
        assert p.endpoint == "http://127.0.0.1:8001"

    def test_invalid_registry_endpoint_is_not_skipped_as_unavailable(self, store):
        secret = "synthetic-secret-not-a-url"
        _add_instance(
            store,
            "vllm-invalid",
            "test/model",
            runtime="vllm",
            endpoint=secret,
        )
        with pytest.raises(RuntimeEndpointProjectionError) as raised:
            load_from_registry(store, REMOTE_RUNTIME_CONFIG)
        assert secret not in str(raised.value)


# =====================================================================
# Status Write-Back (fire-and-forget)
# =====================================================================

class TestStatusWriteBack:
    """RuntimeManager._registry_write_status: fire-and-forget."""

    def _make_manager(self, store):
        """Create a minimal RuntimeManager with lifecycle store wired up.

        Status writes go through RuntimeLifecycleStore; registry_store
        is not the writer surface.
        """
        from unittest.mock import MagicMock

        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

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

        Skipping is keyed on lifecycle_store, not registry_store. The
        single-writer contract forbids a fallback path on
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
        pre = store.get_instance("vllm-qwen32b-fp4").runtime_status
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        post = store.get_instance("vllm-qwen32b-fp4").runtime_status
        assert pre == post  # no write happened

    def test_lifecycle_store_is_the_writer(self, store):
        """Cutover proof.

        With registry_store=None and lifecycle_store wired up, status
        writes must still succeed — because the writer path is the
        lifecycle store, not the registry store directly.
        """
        from unittest.mock import MagicMock

        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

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
        """Backend allows multi-active per device.

        S2's `_registry_write_status` delegates to
        RuntimeLifecycleStore.update_runtime_lifecycle, which goes
        through RegistryStore.update_status, which writes only the
        target instance. Two Heavy profiles on the same device can
        both reach RUNNING via the manager surface without one
        demoting the other.

        Single-active enforcement is a UI-state-machine concern,
        not a backend or S2-manager concern.
        """
        mgr = self._make_manager(store)
        mgr._registry_write_status("vllm-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("vllm-qwen32b-fp4", "RUNNING")
        # Load profile B — second active is allowed.
        mgr._registry_write_status("trt-qwen32b-fp4", "LOADING")
        mgr._registry_write_status("trt-qwen32b-fp4", "RUNNING")
        inst_a = store.get_instance("vllm-qwen32b-fp4")
        inst_b = store.get_instance("trt-qwen32b-fp4")
        assert inst_a.runtime_status == "RUNNING"
        assert inst_b.runtime_status == "RUNNING"


# =====================================================================
# Live Registry Reads
# =====================================================================

class TestLiveRegistryReads:
    """RuntimeManager reads profiles live from Registry DB."""

    def _make_manager(self, store):
        from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        return RuntimeManager(
            cfg, "http://127.0.0.1:8000",
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

    def test_get_profiles_returns_heavy_only(self, store):
        """get_profiles returns Heavy profiles, not Ollama."""
        mgr = self._make_manager(store)
        profiles = mgr.get_profiles()
        runtimes = {p.runtime for p in profiles}
        assert "ollama" not in runtimes
        assert len(profiles) == 3

    def test_new_profile_visible_without_restart(self, store):
        """Profile added after RuntimeManager creation is immediately visible."""
        mgr = self._make_manager(store)
        assert len(mgr.get_profiles()) == 3

        _add_instance(store, "vllm-new", "test/new-model",
                      runtime="vllm", container_name="c",
                      start_script="s.sh", stop_script="stop.sh")

        profiles = mgr.get_profiles()
        assert len(profiles) == 4
        ids = [p.id for p in profiles]
        assert "vllm-new" in ids

    def test_find_profile_finds_new_profile(self, store):
        """_find_profile finds a profile added after creation."""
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
        """A Registry that cannot be read fails CLOSED: no profiles, not stale
        ones.

        The unavailability is injected at `list_instances` rather than at the
        `RegistryStore` constructor. Since BL-143 AP-X `_get_live_profiles`
        reads through the INJECTED store, so a manager built with one never
        calls that constructor and breaking it would prove nothing — the read
        would sail past and the fail-closed contract would go untested.
        """
        mgr = self._make_manager(store)
        assert len(mgr.get_profiles()) == 3

        def _broken():
            raise RuntimeError("DB unavailable")

        monkeypatch.setattr(store, "list_instances", _broken)
        assert mgr.get_profiles() == []
        assert mgr._find_profile("vllm-qwen32b-fp4") is None

    def test_a_manager_without_an_injected_store_still_fails_closed(
        self, store, monkeypatch
    ):
        """The default-path branch keeps its own fail-closed behaviour: that is
        the branch `service.py` does not use but a bare RuntimeManager does."""
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        mgr = RuntimeManager(cfg, "http://127.0.0.1:8000")

        class BrokenStore:
            def __init__(self, *a, **kw):
                raise RuntimeError("DB unavailable")

        monkeypatch.setattr("Gepetto.EC.registry.store.RegistryStore", BrokenStore)
        assert mgr.get_profiles() == []
        assert mgr._find_profile("vllm-qwen32b-fp4") is None


class TestInjectedStoreDiscipline:
    """A manager built against a store reads THAT store, and no other.

    Before BL-143 AP-X, `_get_live_profiles` ignored the injection and always
    opened `_DEFAULT_DB_PATH`. In `service.py` the two are the same file so
    nothing misbehaved, but every test that touched profile lookup had to
    rebind the method to stay off the operator's live database — and a test
    that forgot left a suite silently reading production state.
    """

    def test_a_manager_with_an_injected_store_never_opens_the_default(
        self, store, monkeypatch
    ):
        """The default path is pointed at a file that does not exist. Opening
        it would CREATE an empty database and answer zero profiles, so a
        regression shows up as a wrong answer, not just as a stray file."""
        from Gepetto.EC.registry.runtime_lifecycle_store import (
            RuntimeLifecycleStore,
        )
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        mgr = RuntimeManager(
            cfg, "http://127.0.0.1:8000",
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

        missing = Path(store._db_path).parent / "no-such-directory" / "absent.db"
        monkeypatch.setattr(
            "Gepetto.EC.registry.store._DEFAULT_DB_PATH", missing
        )
        opened: list[object] = []
        real_init = RegistryStore.__init__

        def _recording_init(self, db_path=None):
            opened.append(db_path)
            real_init(self, db_path)

        monkeypatch.setattr(RegistryStore, "__init__", _recording_init)

        assert len(mgr.get_profiles()) == 3
        assert mgr._find_profile("vllm-qwen32b-fp4") is not None

        assert opened == [], (
            f"a RegistryStore was constructed during a profile read: {opened}. "
            "The injected store is the one to read."
        )
        assert not missing.exists(), "the default database path was touched"

    def test_the_other_registry_reads_also_use_the_injected_store(
        self, store, monkeypatch
    ):
        """`_get_live_profiles` was the last outlier; the sibling read paths
        already obeyed the injection and must keep doing so."""
        from Gepetto.EC.registry.runtime_lifecycle_store import (
            RuntimeLifecycleStore,
        )
        from Gepetto.EC.router.core.runtime_manager import RuntimeManager

        _seed(store)
        cfg = load_from_registry(store, RUNTIME_JSON)
        mgr = RuntimeManager(
            cfg, "http://127.0.0.1:8000",
            registry_store=store,
            lifecycle_store=RuntimeLifecycleStore(store),
        )

        opened: list[object] = []
        real_init = RegistryStore.__init__

        def _recording_init(self, db_path=None):
            opened.append(db_path)
            real_init(self, db_path)

        monkeypatch.setattr(RegistryStore, "__init__", _recording_init)

        assert mgr._project_row("vllm-qwen32b-fp4") is not None
        assert mgr._read_row("vllm-qwen32b-fp4") is not None
        assert mgr._heavy_rows()
        mgr.resolve_stop_target()

        assert opened == [], f"these reads bypassed the injected store: {opened}"
