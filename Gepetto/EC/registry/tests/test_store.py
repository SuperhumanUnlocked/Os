# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Store Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for RegistryStore (BL-032 AP-a2, schema v2): devices, profiles, runtime_instances, invariants, exclusive slot, Ollama sync."
# DocID: "d3e4f5a6b7c8901234567890123def02"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for RegistryStore (BL-032 AP-a2, schema v2).

Categories:
  1. Schema & Init
  2. Device CRUD (AP-a1, stable)
  3. Profile CRUD + validation + JSON + FK (AP-a1, stable)
  4. ProfileWithDevice joined queries (AP-a1, stable)
  5. Instance CRUD (AP-a2, new shape)
  6. Status transitions & Exclusive Slot (AP-a2, JOIN-based)
  7. Endpoint invariant
  8. InstanceWithProfile joined queries (AP-a2, replaces InstanceWithModel)
  9. get_running_heavy_instance (AP-a2, keyed on device_id)
  10. sync_ollama_instances (AP-a2, fail-closed-per-model, port=11434)
  11. Dataclass properties
  12. Concurrency & WAL
  13. Edge cases
"""
import json
import logging
import sqlite3

import pytest

from Gepetto.EC.registry.models import (
    Device,
    InstanceWithProfile,
    Profile,
    ProfileWithDevice,
    RuntimeInstance,
)
from Gepetto.EC.registry.store import (
    OLLAMA_DEFAULT_PORT,
    PROFILE_ALIAS_REGEX,
    SCHEMA_VERSION,
    VALID_STATUSES,
    VALID_TRANSITIONS,
    RegistryStore,
)


# =====================================================================
# Fixtures & Helpers
# =====================================================================


@pytest.fixture
def db_path(tmp_path):
    """Return a temporary DB path."""
    return tmp_path / "test_registry.db"


@pytest.fixture
def store(db_path):
    """Return a fresh RegistryStore."""
    s = RegistryStore(db_path)
    yield s
    s.close()


@pytest.fixture
def ts():
    """Return a fixed timestamp for deterministic tests."""
    return "2026-04-18T10:00:00+00:00"


def _make_device(
    device_id="local2",
    display_name="DGX Spark",
    host="192.168.50.151",
    type="remote",
    ts="2026-04-18T10:00:00+00:00",
    **kw,
) -> Device:
    return Device(
        device_id=device_id,
        display_name=display_name,
        host=host,
        type=type,
        registered_at=ts,
        **kw,
    )


def _make_profile(
    profile_alias="local2.vllm.qwen332b",
    device_id="local2",
    model_alias="qwen332b",
    model_handle="nvidia/Qwen3-32B-NVFP4",
    runtime="vllm",
    ts="2026-04-18T10:00:00+00:00",
    **kw,
) -> Profile:
    """Build a Profile dataclass for add_profile().

    profile_id is set to 0 as a placeholder; add_profile() ignores it
    and returns the DB-generated AUTOINCREMENT value.
    """
    return Profile(
        profile_id=0,
        profile_alias=profile_alias,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        registered_at=ts,
        **kw,
    )


def _make_instance(
    profile_id: int,
    ts="2026-04-18T10:00:00+00:00",
    endpoint="http://127.0.0.1:8001",
    runtime_status="idle",
    **kw,
) -> RuntimeInstance:
    """Build a RuntimeInstance dataclass for add_instance().

    profile_id is required — must reference an existing profiles row.
    """
    return RuntimeInstance(
        profile_id=profile_id,
        last_updated=ts,
        registered_at=ts,
        endpoint=endpoint,
        runtime_status=runtime_status,
        **kw,
    )


def _seed_device(store, **kw) -> Device:
    """Helper: add a device with defaults, return it."""
    d = _make_device(**kw)
    store.add_device(d)
    return d


def _seed_device_and_profile(
    store,
    ts="2026-04-18T10:00:00+00:00",
    device_kw=None,
    profile_kw=None,
) -> tuple[str, int]:
    """Helper: add a device + profile, return (device_id, profile_id)."""
    d = _make_device(ts=ts, **(device_kw or {}))
    store.add_device(d)
    p = _make_profile(ts=ts, device_id=d.device_id, **(profile_kw or {}))
    pid = store.add_profile(p)
    return d.device_id, pid


def _seed_full(
    store,
    ts="2026-04-18T10:00:00+00:00",
    device_kw=None,
    profile_kw=None,
    instance_kw=None,
) -> tuple[str, int, RuntimeInstance]:
    """Helper: add a device + profile + instance, return (device_id, profile_id, instance)."""
    device_id, pid = _seed_device_and_profile(
        store, ts=ts, device_kw=device_kw, profile_kw=profile_kw,
    )
    inst = _make_instance(profile_id=pid, ts=ts, **(instance_kw or {}))
    store.add_instance(inst)
    return device_id, pid, inst


# =====================================================================
# 1. Schema & Init
# =====================================================================


class TestSchemaInit:
    def test_creates_db_file(self, store, db_path):
        assert db_path.exists()

    def test_devices_table_exists(self, store):
        assert store.table_exists("devices")

    def test_profiles_table_exists(self, store):
        assert store.table_exists("profiles")

    def test_runtime_instances_table_exists(self, store):
        assert store.table_exists("runtime_instances")

    def test_schema_meta_table_exists(self, store):
        assert store.table_exists("_schema_meta")

    def test_no_legacy_models_table(self, store):
        """Schema v2 no longer creates the `models` table."""
        assert not store.table_exists("models")

    def test_profile_indices_exist(self, store):
        assert store.index_exists("idx_profiles_device_id")
        assert store.index_exists("idx_profiles_model_alias")

    def test_no_legacy_instance_indices(self, store):
        """Legacy `idx_ri_*` indices are gone — they referenced dropped columns."""
        assert not store.index_exists("idx_ri_model_id")
        assert not store.index_exists("idx_ri_device")
        assert not store.index_exists("idx_ri_runtime")

    def test_wal_mode(self, store):
        assert store.is_wal_mode()

    def test_schema_version_is_2(self, store):
        """Fresh bootstrap starts at schema v2 (BL-032 AP-a2)."""
        assert store.get_schema_version() == 2
        assert SCHEMA_VERSION == 2

    def test_empty_on_init(self, store):
        assert store.count_devices() == 0
        assert store.count_profiles() == 0
        assert store.count_instances() == 0

    def test_count_models_zero_without_legacy_table(self, store):
        """count_models() returns 0 gracefully when legacy table is gone."""
        assert store.count_models() == 0

    def test_creates_parent_dirs(self, tmp_path):
        deep = tmp_path / "a" / "b" / "c" / "test.db"
        s = RegistryStore(deep)
        assert deep.exists()
        s.close()

    def test_idempotent_schema_creation(self, db_path):
        s1 = RegistryStore(db_path)
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.get_schema_version() == 2
        s2.close()

    def test_alias_regex_exported(self):
        """PROFILE_ALIAS_REGEX is a module constant for downstream reuse."""
        assert PROFILE_ALIAS_REGEX.match("local2.vllm.qwen332b")
        assert PROFILE_ALIAS_REGEX.match("local2.vllm.qwen8b.fp8")
        assert not PROFILE_ALIAS_REGEX.match("BAD.foo.bar")

    def test_ollama_default_port_constant(self):
        """OLLAMA_DEFAULT_PORT is 11434 per master.md §4 / Gemini's port correction."""
        assert OLLAMA_DEFAULT_PORT == 11434


# =====================================================================
# 2. Device CRUD (AP-a1, stable)
# =====================================================================


class TestDeviceCRUD:
    def test_add_and_get(self, store, ts):
        store.add_device(_make_device(ts=ts))
        got = store.get_device("local2")
        assert got is not None
        assert got.device_id == "local2"
        assert got.display_name == "DGX Spark"
        assert got.host == "192.168.50.151"
        assert got.type == "remote"
        assert got.port is None  # nullable default

    def test_add_with_port(self, store, ts):
        store.add_device(_make_device(port=8000, ts=ts))
        got = store.get_device("local2")
        assert got.port == 8000

    def test_get_nonexistent(self, store):
        assert store.get_device("nope") is None

    def test_list_empty(self, store):
        assert store.list_devices() == []

    def test_list_orders_by_device_id(self, store, ts):
        store.add_device(_make_device(device_id="local2", ts=ts))
        store.add_device(_make_device(
            device_id="local1", display_name="ProArt P16",
            host="127.0.0.1", type="local", ts=ts,
        ))
        result = store.list_devices()
        assert [d.device_id for d in result] == ["local1", "local2"]

    def test_update_fields(self, store, ts):
        store.add_device(_make_device(ts=ts))
        ok = store.update_device("local2", host="10.0.0.5", port=8001)
        assert ok is True
        got = store.get_device("local2")
        assert got.host == "10.0.0.5"
        assert got.port == 8001

    def test_update_forbidden_field_raises(self, store, ts):
        store.add_device(_make_device(ts=ts))
        with pytest.raises(ValueError, match="Cannot update device fields"):
            store.update_device("local2", device_id="hack")

    def test_update_registered_at_raises(self, store, ts):
        store.add_device(_make_device(ts=ts))
        with pytest.raises(ValueError):
            store.update_device("local2", registered_at="2099-01-01")

    def test_update_nonexistent_returns_false(self, store):
        assert store.update_device("nope", host="x") is False

    def test_delete_ok(self, store, ts):
        store.add_device(_make_device(ts=ts))
        assert store.delete_device("local2") is True
        assert store.get_device("local2") is None

    def test_delete_nonexistent(self, store):
        assert store.delete_device("nope") is False

    def test_delete_with_profiles_raises(self, store, ts):
        store.add_device(_make_device(ts=ts))
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match=r"profile\(s\) still reference it"):
            store.delete_device("local2")
        assert store.get_device("local2") is not None

    def test_type_check_violation(self, store, ts):
        with pytest.raises(sqlite3.IntegrityError):
            store.add_device(_make_device(type="alien", ts=ts))


# =====================================================================
# 3. Profile CRUD (AP-a1, stable)
# =====================================================================


class TestProfileCRUD:
    def test_add_returns_profile_id(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        assert isinstance(pid, int)
        assert pid >= 1

    def test_get_by_id(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        p = store.get_profile_by_id(pid)
        assert p is not None
        assert p.profile_alias == "local2.vllm.qwen332b"
        assert p.model_handle == "nvidia/Qwen3-32B-NVFP4"

    def test_get_by_alias(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        p = store.get_profile_by_alias("local2.vllm.qwen332b")
        assert p is not None
        assert p.runtime == "vllm"

    def test_get_returns_none_if_missing(self, store):
        assert store.get_profile_by_id(9999) is None
        assert store.get_profile_by_alias("nonexistent.foo.bar") is None

    def test_list_empty(self, store):
        assert store.list_profiles() == []

    def test_list_orders_by_alias(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b", model_alias="qwen38b",
            model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(ts=ts))
        result = store.list_profiles()
        assert [p.profile_alias for p in result] == [
            "local2.vllm.qwen332b",
            "local2.vllm.qwen38b",
        ]

    def test_list_by_device(self, store, ts):
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        _seed_device(store, device_id="local2", ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local1.vllm.qwen38b", device_id="local1",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(ts=ts))
        local2_profiles = store.list_profiles_by_device("local2")
        assert len(local2_profiles) == 1
        assert local2_profiles[0].device_id == "local2"

    def test_update_authored_fields(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        ok = store.update_profile(
            pid,
            display_name="Qwen3 32B (NVFP4, Spark)",
            fc_parser="hermes",
            worker_capable=True,
        )
        assert ok is True
        p = store.get_profile_by_id(pid)
        assert p.display_name == "Qwen3 32B (NVFP4, Spark)"
        assert p.fc_parser == "hermes"
        assert p.worker_capable is True

    def test_update_forbidden_profile_id_raises(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match="Cannot update profile fields"):
            store.update_profile(pid, profile_id=999)

    def test_update_no_fields_returns_true_if_exists(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        assert store.update_profile(pid) is True

    def test_update_no_fields_returns_false_if_missing(self, store):
        assert store.update_profile(9999) is False

    def test_delete(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        assert store.delete_profile(pid) is True
        assert store.get_profile_by_id(pid) is None

    def test_delete_nonexistent(self, store):
        assert store.delete_profile(9999) is False

    def test_delete_with_instance_raises(self, store, ts):
        """FK RESTRICT: delete fails with clear ValueError when instance references profile."""
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match=r"runtime_instance\(s\) still reference it"):
            store.delete_profile(pid)
        assert store.get_profile_by_id(pid) is not None

    def test_autoincrement_no_reuse(self, store, ts):
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        store.delete_profile(pid1)
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b", model_alias="qwen38b",
            model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        assert pid2 > pid1


# =====================================================================
# 4. Profile Alias Validation (AP-a1, stable)
# =====================================================================


class TestProfileAliasValidation:
    def test_three_levels_valid(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen332b", ts=ts,
        ))
        assert store.get_profile_by_alias("local2.vllm.qwen332b") is not None

    def test_four_levels_valid(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b.fp8",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        assert store.get_profile_by_alias("local2.vllm.qwen38b.fp8") is not None

    def test_uppercase_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="Local2.vllm.qwen332b", ts=ts,
            ))

    def test_hyphen_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="local2.vllm-api.qwen332b", ts=ts,
            ))

    def test_too_few_levels_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="local2.vllm", ts=ts,
            ))

    def test_too_many_levels_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="local2.vllm.qwen38b.fp8.extra", ts=ts,
            ))

    def test_update_revalidates_alias(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.update_profile(pid, profile_alias="BAD.ALIAS.FORMAT")


# =====================================================================
# 5. Profile Unique Constraint (AP-a1, stable)
# =====================================================================


class TestProfileUniqueConstraint:
    def test_duplicate_alias_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_profile(_make_profile(ts=ts))

    def test_different_quant_suffixes_accepted(self, store, ts):
        """BL-032 collision case: Qwen3-8B NVFP4 + FP8 on same device+runtime."""
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b.nvfp4",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B-NVFP4", ts=ts,
        ))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b.fp8",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        aliases = [p.profile_alias for p in store.list_profiles()]
        assert "local2.vllm.qwen38b.nvfp4" in aliases
        assert "local2.vllm.qwen38b.fp8" in aliases

    def test_three_vs_four_level_not_collision(self, store, ts):
        """3-level and 4-level aliases with same model are distinct keys."""
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b.fp8",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        assert store.count_profiles() == 2


# =====================================================================
# 6. Profile FK Integrity (AP-a1 + AP-a2 extensions)
# =====================================================================


class TestProfileFK:
    def test_add_profile_without_device_raises(self, store, ts):
        """FK: profiles.device_id must reference an existing device."""
        with pytest.raises(sqlite3.IntegrityError):
            store.add_profile(_make_profile(
                device_id="nonexistent-device", ts=ts,
            ))

    def test_delete_device_restrict_with_profiles(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError):
            store.delete_device("local2")

    def test_delete_profile_restrict_with_instance(self, store, ts):
        """AP-a2 FK: delete_profile fails with ValueError when instance references profile."""
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match=r"runtime_instance\(s\) still reference it"):
            store.delete_profile(pid)


# =====================================================================
# 7. Profile JSON Properties (AP-a1, stable)
# =====================================================================


class TestProfileJSONProperties:
    def test_cli_flags_empty_default(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        p = store.get_profile_by_id(pid)
        assert p.cli_flags == []

    def test_cli_flags_populated(self, store, ts):
        _seed_device(store, ts=ts)
        flags = '["--gpu-memory-utilization", "0.90", "--tool-call-parser", "hermes"]'
        pid = store.add_profile(_make_profile(cli_flags_json=flags, ts=ts))
        p = store.get_profile_by_id(pid)
        assert p.cli_flags == [
            "--gpu-memory-utilization", "0.90",
            "--tool-call-parser", "hermes",
        ]

    def test_capabilities_triple_state(self, store, ts):
        _seed_device(store, ts=ts)
        caps = '{"tools": true, "reasoning": false, "vision": null}'
        pid = store.add_profile(_make_profile(capabilities_json=caps, ts=ts))
        p = store.get_profile_by_id(pid)
        parsed = p.capabilities
        assert parsed["tools"] is True
        assert parsed["reasoning"] is False
        assert parsed["vision"] is None

    def test_quirks_unknown_keys_tolerated(self, store, ts):
        _seed_device(store, ts=ts)
        quirks = '{"chat_template_required": "qwen.jinja", "future_flag_xyz": 42}'
        pid = store.add_profile(_make_profile(quirks_json=quirks, ts=ts))
        p = store.get_profile_by_id(pid)
        parsed = p.quirks
        assert parsed["chat_template_required"] == "qwen.jinja"
        assert parsed["future_flag_xyz"] == 42


# =====================================================================
# 8. ProfileWithDevice joined queries (AP-a1, stable)
# =====================================================================


class TestProfileWithDevice:
    def test_get_profile_with_device(self, store, ts):
        _seed_device(store, port=8000, ts=ts)
        store.add_profile(_make_profile(port=8001, ts=ts))
        pwd = store.get_profile_with_device("local2.vllm.qwen332b")
        assert pwd is not None
        assert pwd.profile_alias == "local2.vllm.qwen332b"
        assert pwd.port == 8001  # runtime port
        assert pwd.device_display_name == "DGX Spark"
        assert pwd.device_host == "192.168.50.151"
        assert pwd.device_port == 8000  # agent port
        assert pwd.device_type == "remote"

    def test_get_nonexistent_profile_with_device(self, store):
        assert store.get_profile_with_device("nope.foo.bar") is None

    def test_list_profiles_with_devices(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        result = store.list_profiles_with_devices()
        assert len(result) == 2
        assert result[0].profile_alias == "local2.vllm.qwen332b"
        assert result[1].profile_alias == "local2.vllm.qwen38b"
        assert all(p.device_display_name == "DGX Spark" for p in result)


# =====================================================================
# 9. Instance CRUD (AP-a2, new shape)
# =====================================================================


class TestInstanceAdd:
    def test_add_basic(self, store, ts):
        _, pid = _seed_device_and_profile(store, ts=ts)
        store.add_instance(_make_instance(profile_id=pid, ts=ts))
        assert store.count_instances() == 1

    def test_add_with_all_fields(self, store, ts):
        _, pid = _seed_device_and_profile(store, ts=ts)
        spec = json.dumps({"schema_version": "1.1", "defaults": {"kv_cache_budget": 0.85}})
        inst = RuntimeInstance(
            profile_id=pid,
            last_updated=ts,
            registered_at=ts,
            container_name="vllm_qwen32b",
            runtime_version="26.02",
            endpoint="http://127.0.0.1:8001",
            health_url="http://127.0.0.1:8001/v1/models",
            warmup_prompt="Hello",
            warmup_max_tokens=16,
            warmup_timeout_sec=60,
            agent_spec=spec,
            runtime_status="idle",
        )
        store.add_instance(inst)
        got = store.get_instance(pid)
        assert got.container_name == "vllm_qwen32b"
        assert got.runtime_version == "26.02"
        assert got.endpoint == "http://127.0.0.1:8001"
        assert got.warmup_max_tokens == 16
        assert got.agent_spec_dict["schema_version"] == "1.1"

    def test_add_duplicate_profile_id_raises(self, store, ts):
        _, pid = _seed_device_and_profile(store, ts=ts)
        store.add_instance(_make_instance(profile_id=pid, ts=ts))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(profile_id=pid, ts=ts))

    def test_add_invalid_fk_raises(self, store, ts):
        """profile_id must reference an existing profiles row."""
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(profile_id=9999, ts=ts))

    def test_add_ollama_style_no_endpoint(self, store, ts):
        """Ollama instances have no endpoint — the invariant only applies to running Heavy."""
        _, pid = _seed_device_and_profile(
            store, ts=ts,
            profile_kw={
                "profile_alias": "local2.ollama.qwen2532b",
                "runtime": "ollama",
                "model_alias": "qwen2532b",
                "model_handle": "qwen2.5:32b",
                "port": OLLAMA_DEFAULT_PORT,
            },
        )
        store.add_instance(_make_instance(profile_id=pid, ts=ts, endpoint=None))
        got = store.get_instance(pid)
        assert got.endpoint is None

    def test_add_instance_null_agent_spec(self, store, ts):
        _, pid = _seed_device_and_profile(store, ts=ts)
        store.add_instance(_make_instance(profile_id=pid, ts=ts, agent_spec=None))
        got = store.get_instance(pid)
        assert got.agent_spec is None
        assert got.agent_spec_dict is None


class TestInstanceGet:
    def test_get_existing(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        got = store.get_instance(pid)
        assert got is not None
        assert got.profile_id == pid

    def test_get_nonexistent(self, store):
        assert store.get_instance(9999) is None

    def test_get_returns_instance_type(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        assert isinstance(store.get_instance(pid), RuntimeInstance)


class TestInstanceList:
    def test_list_empty(self, store):
        assert store.list_instances() == []

    def test_list_all(self, store, ts):
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_instance(_make_instance(profile_id=pid1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid2, ts=ts))
        assert len(store.list_instances()) == 2

    def test_list_ordered_by_profile_id(self, store, ts):
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_instance(_make_instance(profile_id=pid1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid2, ts=ts))
        insts = store.list_instances()
        assert insts[0].profile_id < insts[1].profile_id

    def test_list_by_device_id(self, store, ts):
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        _seed_device(store, device_id="local2", ts=ts)
        pid_local1 = store.add_profile(_make_profile(
            profile_alias="local1.vllm.qwen38b", device_id="local1",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        pid_local2 = store.add_profile(_make_profile(ts=ts))
        store.add_instance(_make_instance(profile_id=pid_local1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid_local2, ts=ts))

        local2_instances = store.list_instances_by_device_id("local2")
        assert len(local2_instances) == 1
        assert local2_instances[0].profile_id == pid_local2

    def test_list_by_device_id_empty_for_unknown(self, store, ts):
        assert store.list_instances_by_device_id("nope") == []


class TestInstanceUpdate:
    def test_update_endpoint(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        ok = store.update_instance(pid, endpoint="http://new:9001")
        assert ok is True
        assert store.get_instance(pid).endpoint == "http://new:9001"

    def test_update_container_name(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_instance(pid, container_name="new_container")
        assert store.get_instance(pid).container_name == "new_container"

    def test_update_warmup_config(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_instance(
            pid,
            warmup_prompt="Ping",
            warmup_max_tokens=32,
            warmup_timeout_sec=60,
        )
        got = store.get_instance(pid)
        assert got.warmup_prompt == "Ping"
        assert got.warmup_max_tokens == 32
        assert got.warmup_timeout_sec == 60

    def test_update_agent_spec(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        spec = json.dumps({"schema_version": "1.1"})
        store.update_instance(pid, agent_spec=spec)
        assert store.get_instance(pid).agent_spec_dict["schema_version"] == "1.1"

    def test_update_nonexistent_returns_false(self, store):
        assert store.update_instance(9999, endpoint="x") is False

    def test_update_auto_sets_last_updated(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_instance(pid, endpoint="http://new:9001")
        got = store.get_instance(pid)
        assert got.last_updated != ts

    def test_update_explicit_last_updated(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        new_ts = "2026-04-18T12:00:00+00:00"
        store.update_instance(pid, endpoint="http://new:9001", last_updated=new_ts)
        assert store.get_instance(pid).last_updated == new_ts

    def test_update_forbidden_profile_id_raises(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update via update_instance"):
            store.update_instance(pid, profile_id=999)

    def test_update_forbidden_registered_at_raises(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update via update_instance"):
            store.update_instance(pid, registered_at="2099-01-01")

    def test_update_forbidden_runtime_status_raises(self, store, ts):
        """runtime_status goes through update_status() to enforce invariants."""
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update via update_instance"):
            store.update_instance(pid, runtime_status="running")

    def test_update_unknown_field_raises(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Unknown instance fields"):
            store.update_instance(pid, bogus_field="x")


class TestInstanceDelete:
    def test_delete_existing(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        assert store.delete_instance(pid) is True
        assert store.count_instances() == 0

    def test_delete_nonexistent(self, store):
        assert store.delete_instance(9999) is False

    def test_delete_one_of_many(self, store, ts):
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_instance(_make_instance(profile_id=pid1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid2, ts=ts))
        store.delete_instance(pid1)
        assert store.count_instances() == 1
        assert store.get_instance(pid2) is not None


# =====================================================================
# 10. Status Transitions (AP-a2, keyed on profile_id)
# =====================================================================


class TestStatusTransitions:
    def test_idle_to_loading(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        assert store.update_status(pid, "loading") is True
        assert store.get_instance(pid).runtime_status == "loading"

    def test_loading_to_running(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        assert store.update_status(pid, "running") is True
        assert store.get_instance(pid).runtime_status == "running"

    def test_loading_to_error(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "error")
        assert store.get_instance(pid).runtime_status == "error"

    def test_running_to_idle(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        store.update_status(pid, "idle")
        assert store.get_instance(pid).runtime_status == "idle"

    def test_running_to_error(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        store.update_status(pid, "error")
        assert store.get_instance(pid).runtime_status == "error"

    def test_error_to_idle(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "error")
        store.update_status(pid, "idle")
        assert store.get_instance(pid).runtime_status == "idle"

    def test_full_lifecycle(self, store, ts):
        """idle → loading → running → idle."""
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        store.update_status(pid, "idle")
        assert store.get_instance(pid).runtime_status == "idle"

    def test_same_status_noop(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "idle")
        assert store.get_instance(pid).runtime_status == "idle"


class TestInvalidTransitions:
    def test_idle_to_running_blocked(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status(pid, "running")

    def test_idle_to_error_blocked(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status(pid, "error")

    def test_loading_to_idle_blocked(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status(pid, "idle")

    def test_running_to_loading_blocked(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status(pid, "loading")

    def test_error_to_running_blocked(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "error")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status(pid, "running")

    def test_invalid_status_value(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid status"):
            store.update_status(pid, "bogus")

    def test_nonexistent_instance_returns_false(self, store):
        assert store.update_status(9999, "idle") is False


# =====================================================================
# 11. Exclusive Slot (AP-a2, device_id via JOIN)
# =====================================================================


def _seed_two_heavies_same_device(store, ts):
    """Two Heavy profiles on local2: vllm + trt. Returns (vllm_pid, trt_pid)."""
    _seed_device(store, ts=ts)
    vllm_pid = store.add_profile(_make_profile(
        profile_alias="local2.vllm.qwen332b",
        model_alias="qwen332b", model_handle="nvidia/Qwen3-32B-NVFP4",
        runtime="vllm", ts=ts,
    ))
    trt_pid = store.add_profile(_make_profile(
        profile_alias="local2.trt.gptoss120b",
        model_alias="gptoss120b", model_handle="openai/gpt-oss-120b",
        runtime="trt", ts=ts,
    ))
    store.add_instance(_make_instance(
        profile_id=vllm_pid, ts=ts, endpoint="http://127.0.0.1:8001",
    ))
    store.add_instance(_make_instance(
        profile_id=trt_pid, ts=ts, endpoint="http://127.0.0.1:8002",
    ))
    return vllm_pid, trt_pid


class TestExclusiveSlot:
    def test_second_heavy_demotes_first(self, store, ts):
        vllm_pid, trt_pid = _seed_two_heavies_same_device(store, ts)
        store.update_status(vllm_pid, "loading")
        store.update_status(vllm_pid, "running")
        assert store.get_instance(vllm_pid).runtime_status == "running"

        store.update_status(trt_pid, "loading")
        store.update_status(trt_pid, "running")
        assert store.get_instance(trt_pid).runtime_status == "running"
        assert store.get_instance(vllm_pid).runtime_status == "idle"

    def test_exclusive_slot_per_device(self, store, ts):
        """Heavy on local1 should NOT be demoted when Heavy on local2 goes running."""
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        _seed_device(store, device_id="local2", ts=ts)
        local1_pid = store.add_profile(_make_profile(
            profile_alias="local1.vllm.qwen38b", device_id="local1",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        local2_pid = store.add_profile(_make_profile(ts=ts))
        store.add_instance(_make_instance(
            profile_id=local1_pid, ts=ts, endpoint="http://local1:8001",
        ))
        store.add_instance(_make_instance(
            profile_id=local2_pid, ts=ts, endpoint="http://local2:8001",
        ))

        store.update_status(local1_pid, "loading")
        store.update_status(local1_pid, "running")
        store.update_status(local2_pid, "loading")
        store.update_status(local2_pid, "running")

        # Both running on different devices — no cross-device demotion.
        assert store.get_instance(local1_pid).runtime_status == "running"
        assert store.get_instance(local2_pid).runtime_status == "running"

    def test_ollama_not_demoted_by_heavy(self, store, ts):
        """Ollama (ALWAYS_ON) must not be demoted when a Heavy goes running."""
        _seed_device(store, ts=ts)
        ollama_pid = store.add_profile(_make_profile(
            profile_alias="local2.ollama.qwen2532b",
            model_alias="qwen2532b", model_handle="qwen2.5:32b",
            runtime="ollama", port=OLLAMA_DEFAULT_PORT, ts=ts,
        ))
        vllm_pid = store.add_profile(_make_profile(ts=ts))
        store.add_instance(_make_instance(
            profile_id=ollama_pid, ts=ts, endpoint=None, runtime_status="running",
        ))
        store.add_instance(_make_instance(
            profile_id=vllm_pid, ts=ts, endpoint="http://127.0.0.1:8001",
        ))

        # Manually put ollama into running (it's always-on, skip loading transition)
        store._conn.execute(
            "UPDATE runtime_instances SET runtime_status='running' WHERE profile_id=?",
            (ollama_pid,),
        )
        store._conn.commit()

        store.update_status(vllm_pid, "loading")
        store.update_status(vllm_pid, "running")

        assert store.get_instance(ollama_pid).runtime_status == "running"
        assert store.get_instance(vllm_pid).runtime_status == "running"

    def test_heavy_self_stays_running(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        assert store.get_instance(pid).runtime_status == "running"

    def test_three_heavies_only_last_running(self, store, ts):
        """Sequential promotion of 3 Heavies: only the last stays running."""
        _seed_device(store, ts=ts)
        pids = []
        for alias_part, handle, runtime in [
            ("local2.vllm.qwen332b", "nvidia/Qwen3-32B-NVFP4", "vllm"),
            ("local2.trt.gptoss120b", "openai/gpt-oss-120b", "trt"),
            ("local2.vllm.qwen38b", "nvidia/Qwen3-8B", "vllm"),
        ]:
            model_alias = alias_part.split(".")[-1]
            pid = store.add_profile(_make_profile(
                profile_alias=alias_part,
                model_alias=model_alias, model_handle=handle,
                runtime=runtime, ts=ts,
            ))
            store.add_instance(_make_instance(
                profile_id=pid, ts=ts,
                endpoint=f"http://127.0.0.1:800{len(pids)+1}",
            ))
            pids.append(pid)

        for pid in pids:
            store.update_status(pid, "loading")
            store.update_status(pid, "running")

        assert store.get_instance(pids[0]).runtime_status == "idle"
        assert store.get_instance(pids[1]).runtime_status == "idle"
        assert store.get_instance(pids[2]).runtime_status == "running"


# =====================================================================
# 12. Endpoint Invariant (AP-a2)
# =====================================================================


class TestEndpointInvariant:
    def test_running_heavy_without_endpoint_raises(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts, instance_kw={"endpoint": None})
        store.update_status(pid, "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status(pid, "running")

    def test_running_heavy_empty_string_endpoint_raises(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts, instance_kw={"endpoint": ""})
        store.update_status(pid, "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status(pid, "running")

    def test_running_heavy_with_endpoint_ok(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        assert store.get_instance(pid).runtime_status == "running"

    def test_ollama_running_without_endpoint_ok(self, store, ts):
        """Ollama is always-on; endpoint invariant doesn't apply."""
        _, pid = _seed_device_and_profile(
            store, ts=ts,
            profile_kw={
                "profile_alias": "local2.ollama.qwen2532b",
                "runtime": "ollama", "model_alias": "qwen2532b",
                "model_handle": "qwen2.5:32b",
                "port": OLLAMA_DEFAULT_PORT,
            },
        )
        store.add_instance(_make_instance(profile_id=pid, ts=ts, endpoint=None))
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        assert store.get_instance(pid).runtime_status == "running"


class TestStatusUpdatesTimestamp:
    def test_status_update_changes_last_updated(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        assert store.get_instance(pid).last_updated != ts

    def test_exclusive_slot_demotion_updates_timestamp(self, store, ts):
        vllm_pid, trt_pid = _seed_two_heavies_same_device(store, ts)
        store.update_status(vllm_pid, "loading")
        store.update_status(vllm_pid, "running")
        old_ts = store.get_instance(vllm_pid).last_updated

        store.update_status(trt_pid, "loading")
        store.update_status(trt_pid, "running")
        # 'vllm' was demoted — its timestamp must update
        assert store.get_instance(vllm_pid).last_updated != old_ts


# =====================================================================
# 13. InstanceWithProfile joined queries (AP-a2, replaces InstanceWithModel)
# =====================================================================


class TestInstanceWithProfile:
    def test_get_by_alias(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        iwp = store.get_instance_with_profile("local2.vllm.qwen332b")
        assert iwp is not None
        assert isinstance(iwp, InstanceWithProfile)
        assert iwp.profile_id == pid
        assert iwp.profile_alias == "local2.vllm.qwen332b"
        assert iwp.model_handle == "nvidia/Qwen3-32B-NVFP4"
        assert iwp.runtime == "vllm"
        assert iwp.device_id == "local2"
        assert iwp.runtime_status == "idle"

    def test_get_by_alias_nonexistent(self, store):
        assert store.get_instance_with_profile("nope.foo.bar") is None

    def test_get_by_id(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        iwp = store.get_instance_with_profile_by_id(pid)
        assert iwp is not None
        assert iwp.profile_id == pid
        assert iwp.profile_alias == "local2.vllm.qwen332b"

    def test_get_by_id_nonexistent(self, store):
        assert store.get_instance_with_profile_by_id(9999) is None

    def test_list_empty(self, store):
        assert store.list_instances_with_profiles() == []

    def test_list_all(self, store, ts):
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen38b",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_instance(_make_instance(profile_id=pid1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid2, ts=ts))
        result = store.list_instances_with_profiles()
        assert len(result) == 2
        assert all(isinstance(r, InstanceWithProfile) for r in result)

    def test_list_ordered_by_alias(self, store, ts):
        _seed_device(store, ts=ts)
        pid_z = store.add_profile(_make_profile(
            profile_alias="local2.vllm.zzz8b", model_alias="zzz8b",
            model_handle="nvidia/Zzz-8B", ts=ts,
        ))
        pid_a = store.add_profile(_make_profile(
            profile_alias="local2.vllm.aaa8b", model_alias="aaa8b",
            model_handle="nvidia/Aaa-8B", ts=ts,
        ))
        store.add_instance(_make_instance(profile_id=pid_z, ts=ts))
        store.add_instance(_make_instance(profile_id=pid_a, ts=ts))
        result = store.list_instances_with_profiles()
        assert result[0].profile_alias == "local2.vllm.aaa8b"
        assert result[1].profile_alias == "local2.vllm.zzz8b"

    def test_list_for_device(self, store, ts):
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        _seed_device(store, device_id="local2", ts=ts)
        pid1 = store.add_profile(_make_profile(
            profile_alias="local1.vllm.qwen38b", device_id="local1",
            model_alias="qwen38b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        pid2 = store.add_profile(_make_profile(ts=ts))
        store.add_instance(_make_instance(profile_id=pid1, ts=ts))
        store.add_instance(_make_instance(profile_id=pid2, ts=ts))
        result = store.list_instances_with_profiles_for_device("local2")
        assert len(result) == 1
        assert result[0].device_id == "local2"

    def test_joined_view_registered_at_disambiguation(self, store, ts):
        """Instance.registered_at stays on `registered_at`; Profile's goes to `profile_registered_at`."""
        instance_ts = "2026-04-18T11:00:00+00:00"
        profile_ts = "2026-04-18T09:00:00+00:00"
        _seed_device(store, ts=profile_ts)
        pid = store.add_profile(_make_profile(ts=profile_ts))
        store.add_instance(_make_instance(profile_id=pid, ts=instance_ts))
        iwp = store.get_instance_with_profile("local2.vllm.qwen332b")
        assert iwp.registered_at == instance_ts
        assert iwp.profile_registered_at == profile_ts

    def test_joined_view_capabilities(self, store, ts):
        caps = '{"tools": true, "reasoning": null}'
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(capabilities_json=caps, ts=ts))
        store.add_instance(_make_instance(profile_id=pid, ts=ts))
        iwp = store.get_instance_with_profile("local2.vllm.qwen332b")
        assert iwp.capabilities["tools"] is True
        assert iwp.capabilities["reasoning"] is None

    def test_joined_view_worker_capable_bool(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(worker_capable=True, ts=ts))
        store.add_instance(_make_instance(profile_id=pid, ts=ts))
        iwp = store.get_instance_with_profile("local2.vllm.qwen332b")
        assert iwp.worker_capable is True


# =====================================================================
# 14. get_running_heavy_instance (AP-a2, keyed on device_id)
# =====================================================================


class TestRunningHeavyInstance:
    def test_no_running_heavy(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        assert store.get_running_heavy_instance("local2") is None

    def test_one_running_heavy(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        got = store.get_running_heavy_instance("local2")
        assert got is not None
        assert got.profile_id == pid
        assert isinstance(got, InstanceWithProfile)

    def test_wrong_device_returns_none(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        assert store.get_running_heavy_instance("local1") is None

    def test_ollama_not_returned_as_heavy(self, store, ts):
        _, pid = _seed_device_and_profile(
            store, ts=ts,
            profile_kw={
                "profile_alias": "local2.ollama.qwen2532b",
                "runtime": "ollama", "model_alias": "qwen2532b",
                "model_handle": "qwen2.5:32b",
                "port": OLLAMA_DEFAULT_PORT,
            },
        )
        store.add_instance(_make_instance(profile_id=pid, ts=ts, endpoint=None))
        store.update_status(pid, "loading")
        store.update_status(pid, "running")
        assert store.get_running_heavy_instance("local2") is None

    def test_loading_heavy_not_returned(self, store, ts):
        _, pid, _ = _seed_full(store, ts=ts)
        store.update_status(pid, "loading")
        assert store.get_running_heavy_instance("local2") is None


# =====================================================================
# 15. sync_ollama_instances (AP-a2, fail-closed-per-model, port=11434)
# =====================================================================


class TestSyncOllamaInstances:
    """Ollama auto-sync from Agent2 discovery (BL-032 WP §8 Q2)."""

    @pytest.fixture(autouse=True)
    def _autoseed_local2(self, store, ts):
        """Every test in this class starts with device local2 seeded."""
        _seed_device(store, ts=ts)

    def test_register_new_known_handle(self, store):
        result = store.sync_ollama_instances(["qwen2.5:32b"])
        assert result["registered"] == ["qwen2.5:32b"]
        assert result["removed"] == []
        assert result["unchanged"] == 0
        assert result["skipped"] == []
        p = store.get_profile_by_alias("local2.ollama.qwen2532b")
        assert p is not None
        assert p.runtime == "ollama"
        assert p.model_handle == "qwen2.5:32b"
        assert p.port == OLLAMA_DEFAULT_PORT  # R2-1: 11434
        assert p.worker_capable is False
        assert store.get_instance(p.profile_id) is not None

    def test_ollama_profile_capabilities_default(self, store):
        """New Ollama profiles: tools=false, others null (triple-state)."""
        store.sync_ollama_instances(["qwen2.5:32b"])
        p = store.get_profile_by_alias("local2.ollama.qwen2532b")
        caps = p.capabilities
        assert caps["tools"] is False
        assert caps["reasoning"] is None
        assert caps["streaming"] is None
        assert caps["vision"] is None

    def test_unknown_handle_skipped(self, store, caplog):
        """R2-2: unknown handle → skipped + warning; other handles continue."""
        unknown_handle = "vendor/totally-new-model-99b"
        with caplog.at_level(logging.WARNING, logger="Gepetto.EC.registry.store"):
            result = store.sync_ollama_instances([unknown_handle])

        assert result["registered"] == []
        assert result["skipped"] == [unknown_handle]
        assert result["unchanged"] == 0
        assert store.count_profiles() == 0

        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        msg = warnings[0].getMessage()
        assert "Unknown model_handle" in msg
        assert repr(unknown_handle) in msg
        assert "MODEL_ALIAS_OVERRIDES" in msg

    def test_known_and_unknown_mixed(self, store, caplog):
        """Known handles sync; unknown handle skipped — no global failure."""
        with caplog.at_level(logging.WARNING, logger="Gepetto.EC.registry.store"):
            result = store.sync_ollama_instances([
                "qwen2.5:32b",
                "vendor/new-unknown:7b",
                "deepseek-r1:32b",
            ])

        assert sorted(result["registered"]) == ["deepseek-r1:32b", "qwen2.5:32b"]
        assert result["skipped"] == ["vendor/new-unknown:7b"]
        assert store.get_profile_by_alias("local2.ollama.qwen2532b") is not None
        assert store.get_profile_by_alias("local2.ollama.dsr132b") is not None

    def test_idempotent(self, store):
        store.sync_ollama_instances(["qwen2.5:32b", "deepseek-r1:32b"])
        result = store.sync_ollama_instances(["qwen2.5:32b", "deepseek-r1:32b"])
        assert result["registered"] == []
        assert result["removed"] == []
        assert result["unchanged"] == 2
        assert result["skipped"] == []

    def test_remove_gone_handle(self, store):
        store.sync_ollama_instances(["qwen2.5:32b", "deepseek-r1:32b"])
        result = store.sync_ollama_instances(["qwen2.5:32b"])
        assert result["removed"] == ["deepseek-r1:32b"]
        assert result["unchanged"] == 1
        # Instance gone, profile kept (orphan strategy)
        p = store.get_profile_by_alias("local2.ollama.dsr132b")
        assert p is not None
        assert store.get_instance(p.profile_id) is None

    def test_empty_list_removes_all_instances(self, store):
        """Empty discovery → all instances gone, profiles kept."""
        store.sync_ollama_instances(["qwen2.5:32b", "deepseek-r1:32b"])
        assert store.count_instances() == 2
        result = store.sync_ollama_instances([])
        assert sorted(result["removed"]) == ["deepseek-r1:32b", "qwen2.5:32b"]
        assert store.count_instances() == 0
        assert store.count_profiles() == 2  # profiles kept

    def test_recreates_instance_when_profile_exists_but_instance_missing(self, store):
        """Edge case: profile exists from earlier sync, instance was deleted later."""
        store.sync_ollama_instances(["qwen2.5:32b"])
        p = store.get_profile_by_alias("local2.ollama.qwen2532b")
        store.delete_instance(p.profile_id)
        assert store.get_instance(p.profile_id) is None

        result = store.sync_ollama_instances(["qwen2.5:32b"])
        assert result["registered"] == ["qwen2.5:32b"]
        assert result["unchanged"] == 0
        assert store.get_instance(p.profile_id) is not None

    def test_does_not_touch_non_ollama_profiles(self, store, ts):
        """Sync filters on runtime='ollama' — Heavy profiles are untouched."""
        vllm_pid = store.add_profile(_make_profile(ts=ts))
        store.add_instance(_make_instance(profile_id=vllm_pid, ts=ts))

        store.sync_ollama_instances(["qwen2.5:32b"])
        # vllm profile + instance unchanged
        assert store.get_profile_by_id(vllm_pid) is not None
        assert store.get_instance(vllm_pid) is not None
        # ollama profile + instance created
        op = store.get_profile_by_alias("local2.ollama.qwen2532b")
        assert op is not None
        assert store.get_instance(op.profile_id) is not None

    def test_custom_device_id(self, store, ts):
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        result = store.sync_ollama_instances(
            ["qwen2.5:32b"], device_id="local1"
        )
        assert result["registered"] == ["qwen2.5:32b"]
        p = store.get_profile_by_alias("local1.ollama.qwen2532b")
        assert p is not None
        assert p.device_id == "local1"


# =====================================================================
# 16. Dataclass properties
# =====================================================================


class TestDataclassProperties:
    def test_runtime_instance_agent_spec_dict_none(self, ts):
        inst = RuntimeInstance(
            profile_id=1, last_updated=ts, registered_at=ts, agent_spec=None,
        )
        assert inst.agent_spec_dict is None

    def test_runtime_instance_agent_spec_dict_populated(self, ts):
        spec = json.dumps({"schema_version": "1.1"})
        inst = RuntimeInstance(
            profile_id=1, last_updated=ts, registered_at=ts, agent_spec=spec,
        )
        assert inst.agent_spec_dict["schema_version"] == "1.1"

    def test_instance_with_profile_capabilities(self):
        iwp = InstanceWithProfile(
            profile_id=1, last_updated="ts", registered_at="ts",
            capabilities_json='{"tools": true, "reasoning": null}',
        )
        assert iwp.capabilities == {"tools": True, "reasoning": None}

    def test_instance_with_profile_context_allowed(self):
        iwp = InstanceWithProfile(
            profile_id=1, last_updated="ts", registered_at="ts",
            context_allowed_json="[2048, 4096, 8192]",
        )
        assert iwp.context_allowed == [2048, 4096, 8192]

    def test_instance_with_profile_agent_spec_dict(self):
        spec = json.dumps({"schema_version": "1.1"})
        iwp = InstanceWithProfile(
            profile_id=1, last_updated="ts", registered_at="ts",
            agent_spec=spec,
        )
        assert iwp.agent_spec_dict["schema_version"] == "1.1"

    def test_profile_cli_flags(self):
        p = Profile(
            profile_id=1, profile_alias="local2.vllm.x", device_id="local2",
            model_alias="x", model_handle="x", runtime="vllm",
            registered_at="ts",
            cli_flags_json='["--foo", "bar"]',
        )
        assert p.cli_flags == ["--foo", "bar"]

    def test_frozen_dataclass_runtime_instance(self, ts):
        inst = RuntimeInstance(profile_id=1, last_updated=ts, registered_at=ts)
        with pytest.raises((AttributeError, Exception)):
            inst.profile_id = 99  # type: ignore


# =====================================================================
# 17. Concurrency & WAL
# =====================================================================


class TestConcurrency:
    def test_two_readers(self, db_path, ts):
        s1 = RegistryStore(db_path)
        _seed_device(s1, ts=ts)
        s2 = RegistryStore(db_path)
        assert s2.count_devices() == 1
        s1.close()
        s2.close()

    def test_reader_writer(self, db_path, ts):
        s1 = RegistryStore(db_path)
        s2 = RegistryStore(db_path)
        _seed_device(s1, ts=ts)
        # WAL: s2 should see the write after commit
        assert s2.count_devices() == 1
        s1.close()
        s2.close()

    def test_wal_persists_across_connections(self, db_path):
        s1 = RegistryStore(db_path)
        assert s1.is_wal_mode()
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.is_wal_mode()
        s2.close()


# =====================================================================
# 18. Edge cases
# =====================================================================


class TestEdgeCases:
    def test_capabilities_default_empty(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        p = store.get_profile_by_id(pid)
        assert p.capabilities == {}  # default "{}"

    def test_warmup_defaults_on_instance(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        inst = RuntimeInstance(
            profile_id=pid, last_updated=ts, registered_at=ts,
        )
        store.add_instance(inst)
        got = store.get_instance(pid)
        assert got.warmup_prompt == "Hi"
        assert got.warmup_max_tokens == 8
        assert got.warmup_timeout_sec == 30

    def test_large_agent_spec(self, store, ts):
        _, pid = _seed_device_and_profile(store, ts=ts)
        spec = json.dumps({"data": "x" * 10000})
        store.add_instance(_make_instance(profile_id=pid, ts=ts, agent_spec=spec))
        got = store.get_instance(pid)
        assert len(got.agent_spec) > 10000

    def test_unicode_in_profile_fields(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(
            ts=ts, display_name="Qwen3 32B — Ü, ö, ä, 日本語",
        ))
        p = store.get_profile_by_id(pid)
        assert "日本語" in p.display_name

    def test_store_close_and_reopen(self, db_path, ts):
        s1 = RegistryStore(db_path)
        _seed_device(s1, ts=ts)
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.count_devices() == 1
        s2.close()

    def test_model_handle_with_slashes_and_colons(self, store, ts):
        """model_handle is free-form TEXT — accepts HF-style and Ollama-style."""
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            model_handle="some/deep/handle:variant", ts=ts,
        ))
        p = store.get_profile_by_alias("local2.vllm.qwen332b")
        assert p.model_handle == "some/deep/handle:variant"
