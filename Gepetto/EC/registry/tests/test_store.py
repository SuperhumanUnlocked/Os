# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Store Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tests/test_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Unit tests for RegistryStore: CRUD, invariants, exclusive slot, joined queries."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for RegistryStore.

Categories:
  1. Schema & Init (~10)
  2. Model CRUD (~30)
  3. Instance CRUD (~35)
  4. Status transitions & Exclusive Slot (~50)
  5. Joined queries (~25)
  6. FK integrity & edge cases (~20)
  7. Concurrency & WAL (~10)
"""
import json
import os
import sqlite3
import tempfile
from pathlib import Path

import pytest

from Gepetto.EC.registry.models import (
    Device,
    InstanceWithModel,
    Model,
    Profile,
    ProfileWithDevice,
    RuntimeInstance,
)
from Gepetto.EC.registry.store import (
    PROFILE_ALIAS_REGEX,
    VALID_STATUSES,
    VALID_TRANSITIONS,
    RegistryStore,
)

# =====================================================================
# Fixtures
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
    return "2026-03-22T10:00:00+00:00"


def _make_model(
    model_id="nvidia/Qwen3-32B-FP4",
    display_name="Qwen3-32B-FP4",
    ts="2026-03-22T10:00:00+00:00",
    **kw,
) -> Model:
    return Model(
        model_id=model_id,
        display_name=display_name,
        registered_at=ts,
        **kw,
    )


def _make_instance(
    runtime_profile_id="vllm-qwen32b-fp4",
    model_id="nvidia/Qwen3-32B-FP4",
    runtime="vllm",
    device="spark",
    ts="2026-03-22T10:00:00+00:00",
    endpoint="http://127.0.0.1:8001",
    **kw,
) -> RuntimeInstance:
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device=device,
        last_updated=ts,
        registered_at=ts,
        endpoint=endpoint,
        **kw,
    )


def _seed_model_and_instance(store, ts="2026-03-22T10:00:00+00:00", **inst_kw):
    """Helper: add a model + instance in one call."""
    m = _make_model(ts=ts)
    store.add_model(m)
    inst = _make_instance(ts=ts, **inst_kw)
    store.add_instance(inst)
    return m, inst


# =====================================================================
# 1. Schema & Init
# =====================================================================

class TestSchemaInit:
    def test_creates_db_file(self, store, db_path):
        assert db_path.exists()

    def test_models_table_exists(self, store):
        assert store.table_exists("models")

    def test_runtime_instances_table_exists(self, store):
        assert store.table_exists("runtime_instances")

    def test_schema_meta_table_exists(self, store):
        assert store.table_exists("_schema_meta")

    def test_index_model_id(self, store):
        assert store.index_exists("idx_ri_model_id")

    def test_index_device(self, store):
        assert store.index_exists("idx_ri_device")

    def test_index_runtime(self, store):
        assert store.index_exists("idx_ri_runtime")

    def test_wal_mode(self, store):
        assert store.is_wal_mode()

    def test_schema_version(self, store):
        assert store.get_schema_version() == 1

    def test_empty_on_init(self, store):
        assert store.count_models() == 0
        assert store.count_instances() == 0

    def test_creates_parent_dirs(self, tmp_path):
        deep = tmp_path / "a" / "b" / "c" / "test.db"
        s = RegistryStore(deep)
        assert deep.exists()
        s.close()

    def test_idempotent_schema_creation(self, db_path):
        s1 = RegistryStore(db_path)
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.get_schema_version() == 1
        s2.close()


# =====================================================================
# 2. Model CRUD
# =====================================================================

class TestModelAdd:
    def test_add_model_basic(self, store, ts):
        m = _make_model(ts=ts)
        store.add_model(m)
        assert store.count_models() == 1

    def test_add_model_returns_none(self, store, ts):
        m = _make_model(ts=ts)
        result = store.add_model(m)
        assert result is None

    def test_add_model_with_all_fields(self, store, ts):
        m = _make_model(
            ts=ts,
            model_family="Qwen3",
            parameter_count="32B",
            quantization="FP4",
            training_language="multilingual",
            strengths='["code","reasoning"]',
            response_time_avg=42.5,
            work_quality=0.85,
            reasoning_depth="deep",
            notes="Test model",
        )
        store.add_model(m)
        got = store.get_model(m.model_id)
        assert got.model_family == "Qwen3"
        assert got.parameter_count == "32B"
        assert got.quantization == "FP4"
        assert got.training_language == "multilingual"
        assert got.strengths == '["code","reasoning"]'
        assert got.response_time_avg == 42.5
        assert got.work_quality == 0.85
        assert got.reasoning_depth == "deep"
        assert got.notes == "Test model"

    def test_add_model_minimal_fields(self, store, ts):
        m = _make_model(ts=ts)
        store.add_model(m)
        got = store.get_model(m.model_id)
        assert got.model_id == m.model_id
        assert got.display_name == m.display_name
        assert got.model_family is None
        assert got.parameter_count is None

    def test_add_duplicate_raises(self, store, ts):
        m = _make_model(ts=ts)
        store.add_model(m)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_model(m)

    def test_add_multiple_models(self, store, ts):
        for i in range(5):
            store.add_model(_make_model(model_id=f"model/{i}", display_name=f"M{i}", ts=ts))
        assert store.count_models() == 5


class TestModelGet:
    def test_get_existing(self, store, ts):
        store.add_model(_make_model(ts=ts))
        got = store.get_model("nvidia/Qwen3-32B-FP4")
        assert got is not None
        assert got.model_id == "nvidia/Qwen3-32B-FP4"

    def test_get_nonexistent(self, store):
        assert store.get_model("does/not-exist") is None

    def test_get_returns_model_type(self, store, ts):
        store.add_model(_make_model(ts=ts))
        got = store.get_model("nvidia/Qwen3-32B-FP4")
        assert isinstance(got, Model)


class TestModelList:
    def test_list_empty(self, store):
        assert store.list_models() == []

    def test_list_returns_all(self, store, ts):
        for i in range(3):
            store.add_model(_make_model(model_id=f"m/{i}", display_name=f"M{i}", ts=ts))
        assert len(store.list_models()) == 3

    def test_list_ordered_by_model_id(self, store, ts):
        store.add_model(_make_model(model_id="z/model", display_name="Z", ts=ts))
        store.add_model(_make_model(model_id="a/model", display_name="A", ts=ts))
        models = store.list_models()
        assert models[0].model_id == "a/model"
        assert models[1].model_id == "z/model"

    def test_list_returns_model_types(self, store, ts):
        store.add_model(_make_model(ts=ts))
        for m in store.list_models():
            assert isinstance(m, Model)


class TestModelUpdate:
    def test_update_display_name(self, store, ts):
        store.add_model(_make_model(ts=ts))
        ok = store.update_model("nvidia/Qwen3-32B-FP4", display_name="New Name")
        assert ok is True
        assert store.get_model("nvidia/Qwen3-32B-FP4").display_name == "New Name"

    def test_update_sedcard_fields(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.update_model(
            "nvidia/Qwen3-32B-FP4",
            work_quality=0.9,
            reasoning_depth="deep",
        )
        got = store.get_model("nvidia/Qwen3-32B-FP4")
        assert got.work_quality == 0.9
        assert got.reasoning_depth == "deep"

    def test_update_nonexistent_returns_false(self, store):
        assert store.update_model("nope", display_name="X") is False

    def test_update_no_fields_returns_true_if_exists(self, store, ts):
        store.add_model(_make_model(ts=ts))
        assert store.update_model("nvidia/Qwen3-32B-FP4") is True

    def test_update_no_fields_returns_false_if_missing(self, store):
        assert store.update_model("nope") is False

    def test_update_disallowed_field_raises(self, store, ts):
        """model_id in **fields is caught by domain validation (positional-only PK)."""
        store.add_model(_make_model(ts=ts))
        with pytest.raises(ValueError, match="Cannot update model fields"):
            store.update_model("nvidia/Qwen3-32B-FP4", model_id="hack")

    def test_update_registered_at_raises(self, store, ts):
        store.add_model(_make_model(ts=ts))
        with pytest.raises(ValueError):
            store.update_model("nvidia/Qwen3-32B-FP4", registered_at="2099-01-01")

    def test_update_multiple_fields_at_once(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.update_model(
            "nvidia/Qwen3-32B-FP4",
            model_family="Qwen3",
            parameter_count="32B",
            quantization="FP4",
        )
        got = store.get_model("nvidia/Qwen3-32B-FP4")
        assert got.model_family == "Qwen3"
        assert got.parameter_count == "32B"
        assert got.quantization == "FP4"


class TestModelDelete:
    def test_delete_existing(self, store, ts):
        store.add_model(_make_model(ts=ts))
        assert store.delete_model("nvidia/Qwen3-32B-FP4") is True
        assert store.count_models() == 0

    def test_delete_nonexistent(self, store):
        assert store.delete_model("nope") is False

    def test_delete_with_instances_raises(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(sqlite3.IntegrityError):
            store.delete_model("nvidia/Qwen3-32B-FP4")

    def test_delete_after_instance_removed(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.delete_instance("vllm-qwen32b-fp4")
        assert store.delete_model("nvidia/Qwen3-32B-FP4") is True


# =====================================================================
# 3. Instance CRUD
# =====================================================================

class TestInstanceAdd:
    def test_add_basic(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(ts=ts))
        assert store.count_instances() == 1

    def test_add_with_all_fields(self, store, ts):
        store.add_model(_make_model(ts=ts))
        spec = json.dumps({"schema_version": "1.1", "defaults": {"kv_cache_budget": 0.85}})
        caps = json.dumps({"openai_chat": True, "tools": True})
        inst = _make_instance(
            ts=ts,
            container_image="nvcr.io/nvidia/vllm:26.02-py3",
            container_name="vllm_qwen32b",
            runtime_version="26.02",
            health_url="http://127.0.0.1:8001/v1/models",
            port=8001,
            start_script="vllm_qwen32b_start.sh",
            stop_script="vllm_stop.sh",
            max_seq_len=32768,
            capabilities=caps,
            warmup_prompt="Hello",
            warmup_max_tokens=16,
            warmup_timeout_sec=60,
            agent_spec=spec,
        )
        store.add_instance(inst)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.container_image == "nvcr.io/nvidia/vllm:26.02-py3"
        assert got.port == 8001
        assert got.max_seq_len == 32768
        assert got.warmup_max_tokens == 16
        assert got.agent_spec_dict["schema_version"] == "1.1"
        assert got.capabilities_dict["tools"] is True

    def test_add_duplicate_raises(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(ts=ts))

    def test_add_invalid_fk_raises(self, store, ts):
        inst = _make_instance(model_id="does/not-exist", ts=ts)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(inst)

    def test_add_multiple_instances_same_model(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="vllm-q32", ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="trt-q32", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))
        assert store.count_instances() == 2

    def test_add_ollama_no_endpoint(self, store, ts):
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Qwen 2.5 32B", ts=ts))
        inst = _make_instance(
            runtime_profile_id="ollama-qwen2.5:32b",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            ts=ts,
        )
        store.add_instance(inst)
        got = store.get_instance("ollama-qwen2.5:32b")
        assert got.runtime == "ollama"
        assert got.endpoint is None

    def test_add_instance_null_agent_spec(self, store, ts):
        store.add_model(_make_model(ts=ts))
        inst = _make_instance(ts=ts, agent_spec=None)
        store.add_instance(inst)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.agent_spec is None
        assert got.agent_spec_dict is None


class TestInstanceGet:
    def test_get_existing(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got is not None
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"

    def test_get_nonexistent(self, store):
        assert store.get_instance("nope") is None

    def test_get_returns_instance_type(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        assert isinstance(store.get_instance("vllm-qwen32b-fp4"), RuntimeInstance)


class TestInstanceList:
    def test_list_empty(self, store):
        assert store.list_instances() == []

    def test_list_all(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", ts=ts))
        assert len(store.list_instances()) == 2

    def test_list_ordered(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="z-inst", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a-inst", ts=ts))
        insts = store.list_instances()
        assert insts[0].runtime_profile_id == "a-inst"
        assert insts[1].runtime_profile_id == "z-inst"

    def test_list_for_model(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_model(_make_model(model_id="other/model", display_name="Other", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="b", model_id="other/model", ts=ts,
        ))
        result = store.list_instances_for_model("nvidia/Qwen3-32B-FP4")
        assert len(result) == 1
        assert result[0].runtime_profile_id == "a"

    def test_list_for_model_empty(self, store):
        assert store.list_instances_for_model("nope") == []

    def test_list_by_device(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", device="spark", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", device="p16", ts=ts))
        result = store.list_instances_by_device("spark")
        assert len(result) == 1
        assert result[0].device == "spark"


class TestInstanceUpdate:
    def test_update_endpoint(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        ok = store.update_instance("vllm-qwen32b-fp4", endpoint="http://new:9001")
        assert ok is True
        assert store.get_instance("vllm-qwen32b-fp4").endpoint == "http://new:9001"

    def test_update_capabilities_json(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        caps = json.dumps({"tools": True, "json_mode": True})
        store.update_instance("vllm-qwen32b-fp4", capabilities=caps)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.capabilities_dict["tools"] is True

    def test_update_agent_spec(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        spec = json.dumps({"schema_version": "1.1"})
        store.update_instance("vllm-qwen32b-fp4", agent_spec=spec)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.agent_spec_dict["schema_version"] == "1.1"

    def test_update_nonexistent_returns_false(self, store):
        assert store.update_instance("nope", endpoint="x") is False

    def test_update_auto_sets_last_updated(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_instance("vllm-qwen32b-fp4", port=9999)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated != ts  # auto-updated

    def test_update_explicit_last_updated(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        new_ts = "2026-03-22T12:00:00+00:00"
        store.update_instance("vllm-qwen32b-fp4", port=9999, last_updated=new_ts)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated == new_ts

    def test_update_forbidden_pk_raises(self, store, ts):
        """runtime_profile_id in **fields is caught by domain validation (positional-only PK)."""
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", runtime_profile_id="new")

    def test_update_forbidden_model_id_raises(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", model_id="new")

    def test_update_forbidden_status_raises(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", runtime_status="running")

    def test_update_unknown_field_raises(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Unknown instance fields"):
            store.update_instance("vllm-qwen32b-fp4", bogus_field="x")

    def test_update_multiple_fields(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_instance(
            "vllm-qwen32b-fp4",
            port=9001,
            max_seq_len=16384,
            warmup_timeout_sec=60,
        )
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.port == 9001
        assert got.max_seq_len == 16384
        assert got.warmup_timeout_sec == 60


class TestInstanceDelete:
    def test_delete_existing(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        assert store.delete_instance("vllm-qwen32b-fp4") is True
        assert store.count_instances() == 0

    def test_delete_nonexistent(self, store):
        assert store.delete_instance("nope") is False

    def test_delete_one_of_many(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", ts=ts))
        store.delete_instance("a")
        assert store.count_instances() == 1
        assert store.get_instance("b") is not None


# =====================================================================
# 4. Status Transitions & Exclusive Slot
# =====================================================================

class TestStatusTransitions:
    def test_idle_to_loading(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        assert store.update_status("vllm-qwen32b-fp4", "loading") is True
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "loading"

    def test_loading_to_running(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        assert store.update_status("vllm-qwen32b-fp4", "running") is True
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "running"

    def test_loading_to_error(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "error"

    def test_running_to_idle(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_running_to_error(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "error")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "error"

    def test_error_to_idle(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_full_lifecycle(self, store, ts):
        """idle → loading → running → idle (normal lifecycle)."""
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_failed_start_lifecycle(self, store, ts):
        """idle → loading → error → idle (failed start, retry)."""
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_same_status_noop(self, store, ts):
        """Setting the same status is a no-op (valid)."""
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"


class TestInvalidTransitions:
    def test_idle_to_running_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "running")

    def test_idle_to_error_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "error")

    def test_loading_to_idle_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "idle")

    def test_running_to_loading_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "loading")

    def test_error_to_running_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "running")

    def test_error_to_loading_blocked(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "loading")

    def test_invalid_status_value(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid status"):
            store.update_status("vllm-qwen32b-fp4", "bogus")

    def test_nonexistent_instance_returns_false(self, store):
        assert store.update_status("nope", "idle") is False


class TestExclusiveSlot:
    def _setup_two_heavies(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="trt-a", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))

    def test_second_heavy_demotes_first(self, store, ts):
        self._setup_two_heavies(store, ts)
        store.update_status("vllm-a", "loading")
        store.update_status("vllm-a", "running")
        assert store.get_instance("vllm-a").runtime_status == "running"

        store.update_status("trt-a", "loading")
        store.update_status("trt-a", "running")
        assert store.get_instance("trt-a").runtime_status == "running"
        assert store.get_instance("vllm-a").runtime_status == "idle"

    def test_exclusive_slot_same_device_only(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="spark-a", device="spark",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="p16-a", device="p16",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.update_status("spark-a", "loading")
        store.update_status("spark-a", "running")
        store.update_status("p16-a", "loading")
        store.update_status("p16-a", "running")
        # Both running on different devices — no demotion
        assert store.get_instance("spark-a").runtime_status == "running"
        assert store.get_instance("p16-a").runtime_status == "running"

    def test_ollama_not_demoted_by_heavy(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Q2.5", ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        ollama = _make_instance(
            runtime_profile_id="ollama-q2.5",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            runtime_status="running",
            ts=ts,
        )
        store.add_instance(ollama)
        # Manually set ollama to running (ollama is always-on, skip transition)
        store._conn.execute(
            "UPDATE runtime_instances SET runtime_status='running' WHERE runtime_profile_id='ollama-q2.5'"
        )
        store._conn.commit()

        store.update_status("vllm-a", "loading")
        store.update_status("vllm-a", "running")
        # Ollama must NOT be demoted
        assert store.get_instance("ollama-q2.5").runtime_status == "running"
        assert store.get_instance("vllm-a").runtime_status == "running"

    def test_heavy_does_not_demote_itself(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        # Re-setting to running (same status, no-op) should not self-demote
        # But this is same-status so no transition needed
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "running"

    def test_three_heavies_only_last_running(self, store, ts):
        store.add_model(_make_model(ts=ts))
        for i, rt in enumerate(["vllm", "tensorrt", "sglang"]):
            store.add_instance(_make_instance(
                runtime_profile_id=f"{rt}-a",
                runtime=rt,
                endpoint=f"http://127.0.0.1:{8001+i}",
                ts=ts,
            ))
        # Start all three sequentially
        for rt in ["vllm", "tensorrt", "sglang"]:
            store.update_status(f"{rt}-a", "loading")
            store.update_status(f"{rt}-a", "running")
        # Only sglang should be running
        assert store.get_instance("vllm-a").runtime_status == "idle"
        assert store.get_instance("tensorrt-a").runtime_status == "idle"
        assert store.get_instance("sglang-a").runtime_status == "running"


class TestEndpointInvariant:
    def test_running_heavy_without_endpoint_raises(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-noep",
            endpoint=None,
            ts=ts,
        ))
        store.update_status("vllm-noep", "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-noep", "running")

    def test_running_heavy_empty_string_endpoint_raises(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-emptyep",
            endpoint="",
            ts=ts,
        ))
        store.update_status("vllm-emptyep", "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-emptyep", "running")

    def test_running_heavy_with_endpoint_ok(self, store, ts):
        _seed_model_and_instance(store, ts=ts, endpoint="http://127.0.0.1:8001")
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "running"

    def test_ollama_running_without_endpoint_ok(self, store, ts):
        """Ollama is always-on; endpoint invariant does not apply."""
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Q2.5", ts=ts))
        inst = _make_instance(
            runtime_profile_id="ollama-q",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            ts=ts,
        )
        store.add_instance(inst)
        store.update_status("ollama-q", "loading")
        store.update_status("ollama-q", "running")
        assert store.get_instance("ollama-q").runtime_status == "running"


class TestStatusUpdatesTimestamp:
    def test_status_update_changes_last_updated(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated != ts

    def test_exclusive_slot_demotion_updates_timestamp(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="b", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))
        store.update_status("a", "loading")
        store.update_status("a", "running")
        old_ts = store.get_instance("a").last_updated

        store.update_status("b", "loading")
        store.update_status("b", "running")
        # 'a' was demoted — its timestamp should be updated
        assert store.get_instance("a").last_updated != old_ts


# =====================================================================
# 5. Joined Queries
# =====================================================================

class TestJoinedQueries:
    def test_get_instance_with_model(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_model("nvidia/Qwen3-32B-FP4", model_family="Qwen3")
        got = store.get_instance_with_model("vllm-qwen32b-fp4")
        assert got is not None
        assert isinstance(got, InstanceWithModel)
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"
        assert got.display_name == "Qwen3-32B-FP4"
        assert got.model_family == "Qwen3"

    def test_get_instance_with_model_nonexistent(self, store):
        assert store.get_instance_with_model("nope") is None

    def test_list_instances_with_models_empty(self, store):
        assert store.list_instances_with_models() == []

    def test_list_instances_with_models_all(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", runtime="tensorrt", ts=ts))
        result = store.list_instances_with_models()
        assert len(result) == 2
        for r in result:
            assert isinstance(r, InstanceWithModel)
            assert r.display_name == "Qwen3-32B-FP4"

    def test_list_instances_with_models_multiple_models(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_model(_make_model(model_id="other/m", display_name="Other", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="b", model_id="other/m", ts=ts,
        ))
        result = store.list_instances_with_models()
        names = {r.display_name for r in result}
        assert names == {"Qwen3-32B-FP4", "Other"}

    def test_list_instances_with_models_for_device(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a", device="spark", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", device="p16", ts=ts))
        result = store.list_instances_with_models_for_device("spark")
        assert len(result) == 1
        assert result[0].device == "spark"

    def test_list_instances_with_models_ordered(self, store, ts):
        store.add_model(_make_model(ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="z-inst", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a-inst", ts=ts))
        result = store.list_instances_with_models()
        assert result[0].runtime_profile_id == "a-inst"

    def test_joined_includes_capabilities(self, store, ts):
        store.add_model(_make_model(ts=ts))
        caps = json.dumps({"tools": True})
        store.add_instance(_make_instance(ts=ts, capabilities=caps))
        got = store.get_instance_with_model("vllm-qwen32b-fp4")
        assert got.capabilities_dict["tools"] is True

    def test_joined_includes_agent_spec(self, store, ts):
        store.add_model(_make_model(ts=ts))
        spec = json.dumps({"schema_version": "1.1"})
        store.add_instance(_make_instance(ts=ts, agent_spec=spec))
        got = store.get_instance_with_model("vllm-qwen32b-fp4")
        assert got.agent_spec_dict["schema_version"] == "1.1"


class TestRunningHeavyQuery:
    def test_no_running_heavy(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        assert store.get_running_heavy_instance("spark") is None

    def test_one_running_heavy(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        got = store.get_running_heavy_instance("spark")
        assert got is not None
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"
        assert isinstance(got, InstanceWithModel)

    def test_running_heavy_wrong_device(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        assert store.get_running_heavy_instance("p16") is None

    def test_ollama_not_returned_as_heavy(self, store, ts):
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Q", ts=ts))
        inst = _make_instance(
            runtime_profile_id="ollama-q",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            ts=ts,
        )
        store.add_instance(inst)
        store.update_status("ollama-q", "loading")
        store.update_status("ollama-q", "running")
        assert store.get_running_heavy_instance("spark") is None

    def test_loading_heavy_not_returned(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        store.update_status("vllm-qwen32b-fp4", "loading")
        assert store.get_running_heavy_instance("spark") is None


# =====================================================================
# 6. FK Integrity & Edge Cases
# =====================================================================

class TestFKIntegrity:
    def test_fk_enforced_on_add(self, store, ts):
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(model_id="no/model", ts=ts))

    def test_fk_enforced_on_delete_model(self, store, ts):
        _seed_model_and_instance(store, ts=ts)
        with pytest.raises(sqlite3.IntegrityError):
            store.delete_model("nvidia/Qwen3-32B-FP4")

    def test_model_id_with_slashes(self, store, ts):
        store.add_model(_make_model(model_id="nvidia/deep/model", display_name="D", ts=ts))
        assert store.get_model("nvidia/deep/model") is not None

    def test_model_id_with_special_chars(self, store, ts):
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Q", ts=ts))
        assert store.get_model("qwen2.5:32b") is not None


class TestEdgeCases:
    def test_empty_display_name_raises(self, store, ts):
        """display_name is NOT NULL."""
        with pytest.raises(sqlite3.IntegrityError):
            store._conn.execute(
                "INSERT INTO models (model_id, display_name, registered_at) VALUES (?,?,?)",
                ("test", None, ts),
            )

    def test_capabilities_default_json(self, store, ts):
        store.add_model(_make_model(ts=ts))
        inst = _make_instance(ts=ts)
        store.add_instance(inst)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.capabilities_dict == {}

    def test_warmup_defaults(self, store, ts):
        store.add_model(_make_model(ts=ts))
        inst = RuntimeInstance(
            runtime_profile_id="test-default",
            model_id="nvidia/Qwen3-32B-FP4",
            runtime="vllm",
            device="spark",
            last_updated=ts,
            registered_at=ts,
        )
        store.add_instance(inst)
        got = store.get_instance("test-default")
        assert got.warmup_prompt == "Hi"
        assert got.warmup_max_tokens == 8
        assert got.warmup_timeout_sec == 30

    def test_frozen_dataclass_model(self, ts):
        m = _make_model(ts=ts)
        with pytest.raises(AttributeError):
            m.display_name = "new"  # type: ignore

    def test_frozen_dataclass_instance(self, ts):
        inst = _make_instance(ts=ts)
        with pytest.raises(AttributeError):
            inst.runtime = "new"  # type: ignore

    def test_large_agent_spec(self, store, ts):
        store.add_model(_make_model(ts=ts))
        spec = json.dumps({"data": "x" * 10000})
        store.add_instance(_make_instance(ts=ts, agent_spec=spec))
        got = store.get_instance("vllm-qwen32b-fp4")
        assert len(got.agent_spec) > 10000

    def test_unicode_in_notes(self, store, ts):
        store.add_model(_make_model(ts=ts, notes="Ü, ö, ä, 日本語"))
        got = store.get_model("nvidia/Qwen3-32B-FP4")
        assert "日本語" in got.notes

    def test_store_close_and_reopen(self, db_path, ts):
        s1 = RegistryStore(db_path)
        s1.add_model(_make_model(ts=ts))
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.count_models() == 1
        s2.close()


# =====================================================================
# 7. Concurrency & WAL
# =====================================================================

class TestConcurrency:
    def test_two_readers(self, db_path, ts):
        s1 = RegistryStore(db_path)
        s1.add_model(_make_model(ts=ts))
        s2 = RegistryStore(db_path)
        assert s2.count_models() == 1
        s1.close()
        s2.close()

    def test_reader_writer(self, db_path, ts):
        s1 = RegistryStore(db_path)
        s2 = RegistryStore(db_path)
        s1.add_model(_make_model(ts=ts))
        # WAL: s2 should see the write after commit
        assert s2.count_models() == 1
        s1.close()
        s2.close()

    def test_wal_persists_across_connections(self, db_path, ts):
        s1 = RegistryStore(db_path)
        assert s1.is_wal_mode()
        s1.close()
        s2 = RegistryStore(db_path)
        assert s2.is_wal_mode()
        s2.close()


# =====================================================================
# 8. Data Model Properties
# =====================================================================

class TestDataModelProperties:
    def test_capabilities_dict_empty(self):
        inst = _make_instance(capabilities="{}")
        assert inst.capabilities_dict == {}

    def test_capabilities_dict_populated(self):
        inst = _make_instance(capabilities='{"tools": true}')
        assert inst.capabilities_dict == {"tools": True}

    def test_agent_spec_dict_none(self):
        inst = _make_instance(agent_spec=None)
        assert inst.agent_spec_dict is None

    def test_agent_spec_dict_populated(self):
        spec = json.dumps({"schema_version": "1.1"})
        inst = _make_instance(agent_spec=spec)
        assert inst.agent_spec_dict["schema_version"] == "1.1"

    def test_instance_with_model_capabilities_dict(self):
        iwm = InstanceWithModel(
            runtime_profile_id="test",
            model_id="m",
            runtime="vllm",
            device="spark",
            last_updated="ts",
            registered_at="ts",
            capabilities='{"tools": true}',
        )
        assert iwm.capabilities_dict == {"tools": True}

    def test_instance_with_model_agent_spec_dict_none(self):
        iwm = InstanceWithModel(
            runtime_profile_id="test",
            model_id="m",
            runtime="vllm",
            device="spark",
            last_updated="ts",
            registered_at="ts",
        )
        assert iwm.agent_spec_dict is None


# =====================================================================
# get_instances_by_model_id (IC-2)
# =====================================================================

class TestGetInstancesByModelId:
    """Deterministic instance lookup by model_id."""

    def test_returns_matching_instances(self, store):
        store.add_model(_make_model(model_id="m1", display_name="M1"))
        store.add_instance(_make_instance("vllm-m1", "m1", runtime="vllm"))
        store.add_instance(_make_instance("ollama-m1", "m1", runtime="ollama", endpoint=""))
        result = store.get_instances_by_model_id("m1")
        assert len(result) == 2

    def test_empty_for_unknown_model(self, store):
        assert store.get_instances_by_model_id("nonexistent") == []

    def test_running_instance_first(self, store):
        store.add_model(_make_model(model_id="m1", display_name="M1"))
        store.add_instance(_make_instance("ollama-m1", "m1", runtime="ollama", endpoint=""))
        store.add_instance(_make_instance("vllm-m1", "m1", runtime="vllm",
                                          endpoint="http://localhost:8001"))
        store.update_status("vllm-m1", "loading")
        store.update_status("vllm-m1", "running")
        result = store.get_instances_by_model_id("m1")
        assert result[0].runtime_profile_id == "vllm-m1"
        assert result[0].runtime_status == "running"

    def test_runtime_priority_vllm_before_ollama(self, store):
        store.add_model(_make_model(model_id="m1", display_name="M1"))
        store.add_instance(_make_instance("ollama-m1", "m1", runtime="ollama", endpoint=""))
        store.add_instance(_make_instance("vllm-m1", "m1", runtime="vllm"))
        result = store.get_instances_by_model_id("m1")
        assert result[0].runtime == "vllm"
        assert result[1].runtime == "ollama"

    def test_device_filter(self, store):
        store.add_model(_make_model(model_id="m1", display_name="M1"))
        store.add_instance(_make_instance("vllm-m1-spark", "m1", runtime="vllm", device="spark"))
        store.add_instance(_make_instance("vllm-m1-win", "m1", runtime="vllm", device="windows"))
        result = store.get_instances_by_model_id("m1", device="spark")
        assert len(result) == 1
        assert result[0].device == "spark"

    def test_device_none_returns_all(self, store):
        store.add_model(_make_model(model_id="m1", display_name="M1"))
        store.add_instance(_make_instance("vllm-m1-spark", "m1", runtime="vllm", device="spark"))
        store.add_instance(_make_instance("vllm-m1-win", "m1", runtime="vllm", device="windows"))
        result = store.get_instances_by_model_id("m1", device=None)
        assert len(result) == 2

    def test_returns_instance_with_model(self, store):
        store.add_model(_make_model(model_id="m1", display_name="Model One"))
        store.add_instance(_make_instance("vllm-m1", "m1", runtime="vllm"))
        result = store.get_instances_by_model_id("m1")
        assert result[0].display_name == "Model One"


# =====================================================================
# sync_ollama_instances (IC-1, IC-11)
# =====================================================================

class TestSyncOllamaInstances:
    """Ollama auto-sync from Agent2 discovery."""

    def test_register_new_model(self, store):
        result = store.sync_ollama_instances(["qwen2.5:32b"])
        assert result["registered"] == ["qwen2.5:32b"]
        assert result["removed"] == []
        assert result["unchanged"] == 0
        assert store.get_model("qwen2.5:32b") is not None
        assert store.get_instance("ollama-qwen2.5:32b") is not None

    def test_register_sets_runtime_ollama(self, store):
        store.sync_ollama_instances(["llama3:8b"])
        inst = store.get_instance("ollama-llama3:8b")
        assert inst.runtime == "ollama"
        assert inst.device == "spark"

    def test_existing_model_row_reused(self, store):
        """If model row already exists, don't duplicate."""
        store.add_model(_make_model(model_id="qwen2.5:32b", display_name="Qwen 2.5 32B"))
        store.sync_ollama_instances(["qwen2.5:32b"])
        m = store.get_model("qwen2.5:32b")
        assert m.display_name == "Qwen 2.5 32B"

    def test_remove_gone_model(self, store):
        store.sync_ollama_instances(["model-a", "model-b"])
        assert store.count_instances() == 2
        result = store.sync_ollama_instances(["model-a"])
        assert result["removed"] == ["model-b"]
        assert result["unchanged"] == 1
        assert store.get_instance("ollama-model-b") is None

    def test_remove_keeps_model_row(self, store):
        """Orphan strategy: instance deleted, model preserved."""
        store.sync_ollama_instances(["orphan-test"])
        store.sync_ollama_instances([])
        assert store.get_instance("ollama-orphan-test") is None
        assert store.get_model("orphan-test") is not None

    def test_empty_list_removes_all(self, store):
        """IC-11: empty list with reachable=true is valid."""
        store.sync_ollama_instances(["a", "b", "c"])
        assert store.count_instances() == 3
        result = store.sync_ollama_instances([])
        assert len(result["removed"]) == 3
        assert store.count_instances() == 0

    def test_idempotent(self, store):
        """IC-1: calling twice with same data is no-op."""
        store.sync_ollama_instances(["m1", "m2"])
        result = store.sync_ollama_instances(["m1", "m2"])
        assert result["registered"] == []
        assert result["removed"] == []
        assert result["unchanged"] == 2

    def test_does_not_touch_heavy_instances(self, store):
        """Sync only affects Ollama instances."""
        store.add_model(_make_model(model_id="shared", display_name="Shared"))
        store.add_instance(_make_instance("vllm-shared", "shared", runtime="vllm"))
        store.add_instance(_make_instance("ollama-shared", "shared", runtime="ollama", endpoint=""))
        store.sync_ollama_instances([])
        assert store.get_instance("vllm-shared") is not None
        assert store.get_instance("ollama-shared") is None


# =====================================================================
# BL-032 (AP-a1): DEVICES + PROFILES
# =====================================================================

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
    profile_alias="local2.vllm.qwen32b",
    device_id="local2",
    model_alias="qwen32b",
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


def _seed_device(store, **kw):
    """Helper: add a device with defaults."""
    d = _make_device(**kw)
    store.add_device(d)
    return d


# =====================================================================
# 9. Device CRUD
# =====================================================================

class TestDeviceCRUD:
    def test_add_and_get(self, store, ts):
        d = _make_device(ts=ts)
        store.add_device(d)
        got = store.get_device("local2")
        assert got is not None
        assert got.device_id == "local2"
        assert got.display_name == "DGX Spark"
        assert got.host == "192.168.50.151"
        assert got.type == "remote"
        assert got.port is None  # Nullable, default

    def test_add_with_port(self, store, ts):
        store.add_device(_make_device(port=8000, ts=ts))
        got = store.get_device("local2")
        assert got.port == 8000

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

    def test_delete_ok(self, store, ts):
        store.add_device(_make_device(ts=ts))
        assert store.delete_device("local2") is True
        assert store.get_device("local2") is None

    def test_delete_with_profiles_raises(self, store, ts):
        """FK RESTRICT: delete fails with clear ValueError when profiles reference device."""
        store.add_device(_make_device(ts=ts))
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match="profile\\(s\\) still reference it"):
            store.delete_device("local2")
        # Device still exists
        assert store.get_device("local2") is not None

    def test_type_check_violation(self, store, ts):
        """CHECK(type IN ('local', 'remote')): invalid type raises IntegrityError."""
        bad = _make_device(type="alien", ts=ts)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_device(bad)


# =====================================================================
# 10. Profile CRUD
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
        assert p.profile_alias == "local2.vllm.qwen32b"
        assert p.model_handle == "nvidia/Qwen3-32B-NVFP4"

    def test_get_by_alias(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        p = store.get_profile_by_alias("local2.vllm.qwen32b")
        assert p is not None
        assert p.runtime == "vllm"

    def test_get_returns_none_if_missing(self, store):
        assert store.get_profile_by_id(9999) is None
        assert store.get_profile_by_alias("nonexistent.foo.bar") is None

    def test_list_orders_by_alias(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b", model_alias="qwen8b",
            model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(ts=ts))
        result = store.list_profiles()
        assert [p.profile_alias for p in result] == [
            "local2.vllm.qwen32b",
            "local2.vllm.qwen8b",
        ]

    def test_list_by_device(self, store, ts):
        _seed_device(store, device_id="local1", display_name="ProArt",
                     host="127.0.0.1", type="local", ts=ts)
        _seed_device(store, device_id="local2", ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local1.vllm.qwen8b", device_id="local1",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(ts=ts))  # local2.vllm.qwen32b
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
        assert p.worker_capable is True  # bool round-trip via int in DB

    def test_update_forbidden_profile_id_raises(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match="Cannot update profile fields"):
            store.update_profile(pid, profile_id=999)

    def test_delete(self, store, ts):
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        assert store.delete_profile(pid) is True
        assert store.get_profile_by_id(pid) is None

    def test_autoincrement_no_reuse(self, store, ts):
        """AUTOINCREMENT: deleted IDs are not reused (audit safety)."""
        _seed_device(store, ts=ts)
        pid1 = store.add_profile(_make_profile(ts=ts))
        store.delete_profile(pid1)
        pid2 = store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b", model_alias="qwen8b",
            model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        assert pid2 > pid1  # strictly greater, no reuse


# =====================================================================
# 11. Profile Alias Validation
# =====================================================================

class TestProfileAliasValidation:
    def test_three_levels_valid(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen32b", ts=ts,
        ))
        assert store.get_profile_by_alias("local2.vllm.qwen32b") is not None

    def test_four_levels_valid(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b.fp8",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        assert store.get_profile_by_alias("local2.vllm.qwen8b.fp8") is not None

    def test_uppercase_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="Local2.vllm.qwen32b", ts=ts,
            ))

    def test_hyphen_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.add_profile(_make_profile(
                profile_alias="local2.vllm-api.qwen32b", ts=ts,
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
                profile_alias="local2.vllm.qwen8b.fp8.extra", ts=ts,
            ))

    def test_update_revalidates_alias(self, store, ts):
        """update_profile with bad alias raises ValueError."""
        _seed_device(store, ts=ts)
        pid = store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError, match="Invalid profile_alias"):
            store.update_profile(pid, profile_alias="BAD.ALIAS.FORMAT")


# =====================================================================
# 12. Profile Unique Constraint
# =====================================================================

class TestProfileUniqueConstraint:
    def test_duplicate_alias_rejected(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_profile(_make_profile(ts=ts))  # same alias

    def test_different_quant_suffixes_accepted(self, store, ts):
        """The BL-032 collision case: Qwen3-8B NVFP4 + FP8 both on Spark."""
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b.nvfp4",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B-NVFP4", ts=ts,
        ))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b.fp8",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        result = store.list_profiles()
        aliases = [p.profile_alias for p in result]
        assert "local2.vllm.qwen8b.nvfp4" in aliases
        assert "local2.vllm.qwen8b.fp8" in aliases

    def test_three_vs_four_level_not_collision(self, store, ts):
        """3-level and 4-level aliases with same model are distinct keys.

        This is a degenerate case operators should avoid (per §2.1a: both variants
        should carry suffix when ambiguous), but the DB treats them as distinct.
        """
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b.fp8",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B-FP8", ts=ts,
        ))
        assert store.count_profiles() == 2


# =====================================================================
# 13. Profile FK Integrity
# =====================================================================

class TestProfileFK:
    def test_add_profile_without_device_raises(self, store, ts):
        """FK: profiles.device_id must reference an existing device."""
        with pytest.raises(sqlite3.IntegrityError):
            store.add_profile(_make_profile(
                device_id="nonexistent-device", ts=ts,
            ))

    def test_delete_device_restrict_with_profiles(self, store, ts):
        """FK RESTRICT: device with profiles cannot be deleted via store method.

        Also covered in TestDeviceCRUD, here we verify from the Profile angle.
        """
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        with pytest.raises(ValueError):
            store.delete_device("local2")


# =====================================================================
# 14. Profile JSON Properties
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
        """null != false: evaluated-negative distinct from not-yet-evaluated."""
        _seed_device(store, ts=ts)
        caps = '{"tools": true, "reasoning": false, "vision": null}'
        pid = store.add_profile(_make_profile(capabilities_json=caps, ts=ts))
        p = store.get_profile_by_id(pid)
        parsed = p.capabilities
        assert parsed["tools"] is True
        assert parsed["reasoning"] is False
        assert parsed["vision"] is None

    def test_quirks_unknown_keys_tolerated(self, store, ts):
        """Forward-compat: unknown quirk keys round-trip unchanged."""
        _seed_device(store, ts=ts)
        quirks = '{"chat_template_required": "qwen.jinja", "future_flag_xyz": 42}'
        pid = store.add_profile(_make_profile(quirks_json=quirks, ts=ts))
        p = store.get_profile_by_id(pid)
        parsed = p.quirks
        assert parsed["chat_template_required"] == "qwen.jinja"
        assert parsed["future_flag_xyz"] == 42


# =====================================================================
# 15. Profile Joined Queries (ProfileWithDevice)
# =====================================================================

class TestProfileWithDevice:
    def test_get_profile_with_device(self, store, ts):
        _seed_device(store, port=8000, ts=ts)
        store.add_profile(_make_profile(port=8001, ts=ts))
        pwd = store.get_profile_with_device("local2.vllm.qwen32b")
        assert pwd is not None
        # Profile fields
        assert pwd.profile_alias == "local2.vllm.qwen32b"
        assert pwd.port == 8001  # runtime port
        # Device fields (prefixed)
        assert pwd.device_display_name == "DGX Spark"
        assert pwd.device_host == "192.168.50.151"
        assert pwd.device_port == 8000  # agent port
        assert pwd.device_type == "remote"

    def test_list_profiles_with_devices(self, store, ts):
        _seed_device(store, ts=ts)
        store.add_profile(_make_profile(ts=ts))
        store.add_profile(_make_profile(
            profile_alias="local2.vllm.qwen8b",
            model_alias="qwen8b", model_handle="nvidia/Qwen3-8B", ts=ts,
        ))
        result = store.list_profiles_with_devices()
        assert len(result) == 2
        # Ordered by profile_alias
        assert result[0].profile_alias == "local2.vllm.qwen32b"
        assert result[1].profile_alias == "local2.vllm.qwen8b"
        # Device data joined correctly for both
        assert all(p.device_display_name == "DGX Spark" for p in result)


# =====================================================================
# 16. Schema additions (sanity)
# =====================================================================

class TestBL032Schema:
    def test_devices_table_exists(self, store):
        assert store.table_exists("devices")

    def test_profiles_table_exists(self, store):
        assert store.table_exists("profiles")

    def test_profile_indices_exist(self, store):
        assert store.index_exists("idx_profiles_device_id")
        assert store.index_exists("idx_profiles_model_alias")

    def test_schema_version_still_one(self, store):
        """AP-a1 is pure bootstrap. Version bump to 2 is reserved for AP-a2."""
        assert store.get_schema_version() == 1

    def test_alias_regex_exported(self):
        """PROFILE_ALIAS_REGEX is a module constant for downstream reuse."""
        assert PROFILE_ALIAS_REGEX.match("local2.vllm.qwen32b")
        assert PROFILE_ALIAS_REGEX.match("local2.vllm.qwen8b.fp8")
        assert not PROFILE_ALIAS_REGEX.match("BAD.foo.bar")
