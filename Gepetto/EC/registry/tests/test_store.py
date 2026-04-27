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
# Summary: "Unit tests for RegistryStore: CRUD, status invariants, exclusive slot."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry"]
# DependsOn: ["pip:pytest@8.0.0"]
# ---
"""
Unit tests for RegistryStore.

After BL-046 Slice 2 Compact Phase 2.1+2.2:
  - Model + InstanceWithModel are gone
  - JOIN-based methods are gone
  - get_instances_by_model_id is gone
  - sync_ollama_instances raises NotImplementedError
  - RuntimeInstance carries 49 fields including denormalized sedcard

Categories:
  1. Schema & Init
  2. Instance CRUD (Add / Get / List / Update / Delete)
  3. Status transitions & Exclusive Slot
  4. Endpoint invariant
  5. get_running_heavy_instance
  6. FK integrity (until Phase 5.2 drop)
  7. Edge cases
  8. Concurrency & WAL
  9. Data model properties (RuntimeInstance)
  10. sync_ollama_instances deferral guard

The models table still exists in Phase 2 (drop is Phase 5.2). Tests
seed the FK targets via _seed_models() before adding instances.
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import (
    VALID_STATUSES,
    VALID_TRANSITIONS,
    RegistryStore,
)
from Gepetto.EC.registry.tests._helpers import apply_registry_migrations


# =====================================================================
# Fixtures + helpers
# =====================================================================

# Model IDs that test instances reference. The models table still exists
# in Phase 2 (drop is Phase 5.2), so the FK from runtime_instances.model_id
# must be satisfied.
_TEST_MODEL_IDS = [
    "nvidia/Qwen3-32B-FP4",
    "qwen2.5:32b",
    "other/model",
    "shared",
    "m1",
    "m2",
]


def _seed_models(store: RegistryStore, *extra_ids: str) -> None:
    """Insert all referenced model_ids into the models table.

    INSERT OR IGNORE keeps the call idempotent. Extra IDs can be passed
    by individual tests that reference model_ids outside the default set.
    """
    ts = "2026-03-22T10:00:00+00:00"
    all_ids = list(_TEST_MODEL_IDS) + list(extra_ids)
    for mid in all_ids:
        store.connection.execute(
            "INSERT OR IGNORE INTO models (model_id, display_name, registered_at) "
            "VALUES (?, ?, ?)",
            (mid, mid, ts),
        )
    store.connection.commit()


@pytest.fixture
def db_path(tmp_path):
    """Return a temporary DB path."""
    return tmp_path / "test_registry.db"


@pytest.fixture
def store(db_path):
    """Return a RegistryStore on a migration-prepared DB with FK targets seeded."""
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    _seed_models(s)
    yield s
    s.close()


@pytest.fixture
def ts():
    """Return a fixed timestamp for deterministic tests."""
    return "2026-03-22T10:00:00+00:00"


def _make_instance(
    runtime_profile_id="vllm-qwen32b-fp4",
    model_id="nvidia/Qwen3-32B-FP4",
    runtime="vllm",
    device="spark",
    ts="2026-03-22T10:00:00+00:00",
    endpoint="http://127.0.0.1:8001",
    **kw,
) -> RuntimeInstance:
    """Build a RuntimeInstance with reasonable defaults."""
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


# =====================================================================
# 1. Schema & Init
# =====================================================================

class TestSchemaInit:

    def test_creates_db_file(self, store, db_path):
        assert db_path.exists()

    def test_runtime_instances_table_exists(self, store):
        assert store.table_exists("runtime_instances")

    def test_models_table_still_exists_until_phase_5(self, store):
        """Models table is dropped in Phase 5.2; for now it remains."""
        assert store.table_exists("models")

    def test_index_model_id(self, store):
        assert store.index_exists("idx_ri_model_id")

    def test_index_device(self, store):
        assert store.index_exists("idx_ri_device")

    def test_index_runtime(self, store):
        assert store.index_exists("idx_ri_runtime")

    def test_wal_mode(self, store):
        assert store.is_wal_mode()

    def test_empty_on_init(self, store):
        assert store.count_instances() == 0

    def test_creates_parent_dirs(self, tmp_path):
        deep = tmp_path / "a" / "b" / "c" / "test.db"
        apply_registry_migrations(deep)
        s = RegistryStore(deep)
        try:
            assert deep.exists()
        finally:
            s.close()


# =====================================================================
# 2. Instance CRUD — Add
# =====================================================================

class TestInstanceAdd:

    def test_add_basic(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        assert store.count_instances() == 1

    def test_add_returns_none(self, store, ts):
        result = store.add_instance(_make_instance(ts=ts))
        assert result is None

    def test_add_with_all_new_phase1_fields(self, store, ts):
        """Validate that all 49 fields can be set via the dataclass."""
        caps = json.dumps({"openai_chat": True, "tools": True})
        cli_flags = json.dumps({"--tensor-parallel-size": 1})
        quirks = json.dumps({"thinking_default": True})
        kv_allowed = json.dumps(["fp8_e5m2", "fp8_e4m3", "auto"])

        inst = _make_instance(
            ts=ts,
            client_id="internal_2",
            container_image="nvcr.io/nvidia/vllm:26.02-py3",
            container_name="vllm_qwen32b",
            runtime_version="26.02",
            health_url="http://127.0.0.1:8001/v1/models",
            port=8001,
            start_script="vllm_qwen32b_start.sh",
            stop_script="vllm_stop.sh",
            max_seq_len=32768,
            capabilities=caps,
            worker_capable=True,
            fc_parser="hermes",
            context_max_technical=32768,
            context_ui_max=32768,
            kv_cache_budget_max_technical=0.95,
            kv_cache_budget_ui_max=0.85,
            kv_cache_dtype="fp8_e5m2",
            kv_cache_dtype_allowed=kv_allowed,
            worker_status="recommended",
            default_max_tokens=2048,
            default_temperature=0.7,
            worker_context_limit=16000,
            cli_flags=cli_flags,
            quirks=quirks,
            model_display_name="Qwen3-32B-FP4 (NVFP4)",
            model_family="Qwen3",
            parameter_count="32B",
            quantization="NVFP4",
            warmup_prompt="Hello",
            warmup_max_tokens=16,
            warmup_timeout_sec=60,
            created_via="admin_bootstrap",
            created_by="mirko",
            created_at=ts,
        )
        store.add_instance(inst)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.client_id == "internal_2"
        assert got.container_image == "nvcr.io/nvidia/vllm:26.02-py3"
        assert got.port == 8001
        assert got.worker_capable is True
        assert got.fc_parser == "hermes"
        assert got.context_ui_max == 32768
        assert got.kv_cache_dtype == "fp8_e5m2"
        assert got.worker_status == "recommended"
        assert got.default_temperature == 0.7
        assert got.model_family == "Qwen3"
        assert got.created_via == "admin_bootstrap"

    def test_add_duplicate_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(ts=ts))

    def test_add_invalid_fk_raises(self, store, ts):
        """FK to models is still enforced until Phase 5.2."""
        inst = _make_instance(model_id="does/not-exist", ts=ts)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(inst)

    def test_add_multiple_instances_same_model(self, store, ts):
        store.add_instance(_make_instance(runtime_profile_id="vllm-q32", ts=ts))
        store.add_instance(_make_instance(
            runtime_profile_id="trt-q32", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))
        assert store.count_instances() == 2

    def test_add_ollama_no_endpoint(self, store, ts):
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


# =====================================================================
# 2. Instance CRUD — Get / List
# =====================================================================

class TestInstanceGet:

    def test_get_existing(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got is not None
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"

    def test_get_nonexistent(self, store):
        assert store.get_instance("nope") is None

    def test_get_returns_runtime_instance_type(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        got = store.get_instance("vllm-qwen32b-fp4")
        assert isinstance(got, RuntimeInstance)


class TestInstanceList:

    def test_list_empty(self, store):
        assert store.list_instances() == []

    def test_list_all(self, store, ts):
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", ts=ts))
        assert len(store.list_instances()) == 2

    def test_list_ordered(self, store, ts):
        store.add_instance(_make_instance(runtime_profile_id="z-inst", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="a-inst", ts=ts))
        insts = store.list_instances()
        assert insts[0].runtime_profile_id == "a-inst"
        assert insts[1].runtime_profile_id == "z-inst"

    def test_list_for_model(self, store, ts):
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
        store.add_instance(_make_instance(runtime_profile_id="a", device="spark", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", device="proart", ts=ts))
        result = store.list_instances_by_device("spark")
        assert len(result) == 1
        assert result[0].device == "spark"


# =====================================================================
# 2. Instance CRUD — Update
# =====================================================================

class TestInstanceUpdate:

    def test_update_endpoint(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        ok = store.update_instance("vllm-qwen32b-fp4", endpoint="http://new:9001")
        assert ok is True
        assert store.get_instance("vllm-qwen32b-fp4").endpoint == "http://new:9001"

    def test_update_capabilities_json(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        caps = json.dumps({"tools": True, "json_mode": True})
        store.update_instance("vllm-qwen32b-fp4", capabilities=caps)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.capabilities_dict["tools"] is True

    def test_update_new_phase1_fields(self, store, ts):
        """Sedcard, KV-cache, worker governance, runtime extras are updatable."""
        store.add_instance(_make_instance(ts=ts))
        store.update_instance(
            "vllm-qwen32b-fp4",
            client_id="internal_2",
            worker_capable=True,
            fc_parser="hermes",
            context_max_technical=65536,
            context_ui_max=32768,
            kv_cache_dtype="fp8_e5m2",
            worker_status="recommended",
            default_max_tokens=4096,
            default_temperature=0.5,
            cli_flags=json.dumps({"--max-num-seqs": 32}),
            model_display_name="Qwen3-32B (NVFP4)",
            model_family="Qwen3",
            quantization="NVFP4",
        )
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.client_id == "internal_2"
        assert got.worker_capable is True
        assert got.fc_parser == "hermes"
        assert got.context_ui_max == 32768
        assert got.worker_status == "recommended"
        assert got.cli_flags_dict == {"--max-num-seqs": 32}

    def test_update_nonexistent_returns_false(self, store):
        assert store.update_instance("nope", endpoint="x") is False

    def test_update_auto_sets_last_updated(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_instance("vllm-qwen32b-fp4", port=9999)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated != ts

    def test_update_explicit_last_updated(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        new_ts = "2026-03-22T12:00:00+00:00"
        store.update_instance("vllm-qwen32b-fp4", port=9999, last_updated=new_ts)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated == new_ts

    def test_update_forbidden_pk_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", runtime_profile_id="new")

    def test_update_forbidden_model_id_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", model_id="new")

    def test_update_forbidden_status_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", runtime_status="running")

    def test_update_forbidden_registered_at_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", registered_at="2099-01-01")

    def test_update_forbidden_created_via_raises(self, store, ts):
        """created_via is provenance, set at insert and immutable."""
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Cannot update"):
            store.update_instance("vllm-qwen32b-fp4", created_via="admin_hotfix")

    def test_update_unknown_field_raises(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Unknown instance fields"):
            store.update_instance("vllm-qwen32b-fp4", bogus_field="x")

    def test_update_multiple_fields(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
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


# =====================================================================
# 2. Instance CRUD — Delete
# =====================================================================

class TestInstanceDelete:

    def test_delete_existing(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        assert store.delete_instance("vllm-qwen32b-fp4") is True
        assert store.count_instances() == 0

    def test_delete_nonexistent(self, store):
        assert store.delete_instance("nope") is False

    def test_delete_one_of_many(self, store, ts):
        store.add_instance(_make_instance(runtime_profile_id="a", ts=ts))
        store.add_instance(_make_instance(runtime_profile_id="b", ts=ts))
        store.delete_instance("a")
        assert store.count_instances() == 1
        assert store.get_instance("b") is not None


# =====================================================================
# 3. Status Transitions
# =====================================================================

class TestStatusTransitions:

    def test_idle_to_loading(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        assert store.update_status("vllm-qwen32b-fp4", "loading") is True
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "loading"

    def test_loading_to_running(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        assert store.update_status("vllm-qwen32b-fp4", "running") is True

    def test_loading_to_error(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "error"

    def test_running_to_idle(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_running_to_error(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "error")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "error"

    def test_error_to_idle(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "error")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_full_lifecycle(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"

    def test_same_status_noop(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "idle")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "idle"


class TestInvalidTransitions:

    def test_idle_to_running_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "running")

    def test_idle_to_error_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "error")

    def test_loading_to_idle_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "idle")

    def test_running_to_loading_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "loading")

    def test_invalid_status_value(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid status"):
            store.update_status("vllm-qwen32b-fp4", "bogus")

    def test_nonexistent_instance_returns_false(self, store):
        assert store.update_status("nope", "idle") is False


class TestExclusiveSlot:

    def _setup_two_heavies(self, store, ts):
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
        store.update_status("trt-a", "loading")
        store.update_status("trt-a", "running")
        assert store.get_instance("trt-a").runtime_status == "running"
        assert store.get_instance("vllm-a").runtime_status == "idle"

    def test_exclusive_slot_same_device_only(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="spark-a", device="spark",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="proart-a", device="proart",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.update_status("spark-a", "loading")
        store.update_status("spark-a", "running")
        store.update_status("proart-a", "loading")
        store.update_status("proart-a", "running")
        # Both running on different devices — no demotion
        assert store.get_instance("spark-a").runtime_status == "running"
        assert store.get_instance("proart-a").runtime_status == "running"

    def test_ollama_not_demoted_by_heavy(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        ollama = _make_instance(
            runtime_profile_id="ollama-q",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            ts=ts,
        )
        store.add_instance(ollama)
        # Manually set ollama to running (always-on, skip transition check)
        store.connection.execute(
            "UPDATE runtime_instances SET runtime_status='running' "
            "WHERE runtime_profile_id='ollama-q'"
        )
        store.connection.commit()

        store.update_status("vllm-a", "loading")
        store.update_status("vllm-a", "running")
        # Ollama must NOT be demoted
        assert store.get_instance("ollama-q").runtime_status == "running"
        assert store.get_instance("vllm-a").runtime_status == "running"

    def test_three_heavies_only_last_running(self, store, ts):
        for i, rt in enumerate(["vllm", "tensorrt", "sglang"]):
            store.add_instance(_make_instance(
                runtime_profile_id=f"{rt}-a",
                runtime=rt,
                endpoint=f"http://127.0.0.1:{8001 + i}",
                ts=ts,
            ))
        for rt in ["vllm", "tensorrt", "sglang"]:
            store.update_status(f"{rt}-a", "loading")
            store.update_status(f"{rt}-a", "running")
        assert store.get_instance("vllm-a").runtime_status == "idle"
        assert store.get_instance("tensorrt-a").runtime_status == "idle"
        assert store.get_instance("sglang-a").runtime_status == "running"


# =====================================================================
# 4. Endpoint invariant
# =====================================================================

class TestEndpointInvariant:

    def test_running_heavy_without_endpoint_raises(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-noep",
            endpoint=None,
            ts=ts,
        ))
        store.update_status("vllm-noep", "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-noep", "running")

    def test_running_heavy_empty_string_endpoint_raises(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-emptyep",
            endpoint="",
            ts=ts,
        ))
        store.update_status("vllm-emptyep", "loading")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-emptyep", "running")

    def test_running_heavy_with_endpoint_ok(self, store, ts):
        store.add_instance(_make_instance(ts=ts, endpoint="http://127.0.0.1:8001"))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "running"

    def test_ollama_running_without_endpoint_ok(self, store, ts):
        """Ollama is always-on; endpoint invariant does not apply."""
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
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.last_updated != ts

    def test_exclusive_slot_demotion_updates_timestamp(self, store, ts):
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
# 5. get_running_heavy_instance
# =====================================================================

class TestRunningHeavyQuery:

    def test_no_running_heavy(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        assert store.get_running_heavy_instance("spark") is None

    def test_one_running_heavy(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        got = store.get_running_heavy_instance("spark")
        assert got is not None
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"

    def test_returns_runtime_instance_type(self, store, ts):
        """After Phase 2.1+2.2 returns RuntimeInstance, not InstanceWithModel."""
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        got = store.get_running_heavy_instance("spark")
        assert isinstance(got, RuntimeInstance)

    def test_running_heavy_wrong_device(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        store.update_status("vllm-qwen32b-fp4", "running")
        assert store.get_running_heavy_instance("proart") is None

    def test_ollama_not_returned_as_heavy(self, store, ts):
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
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "loading")
        assert store.get_running_heavy_instance("spark") is None


# =====================================================================
# 6. FK Integrity (until Phase 5.2 drop)
# =====================================================================

class TestFKIntegrity:

    def test_fk_enforced_on_add(self, store, ts):
        with pytest.raises(sqlite3.IntegrityError):
            store.add_instance(_make_instance(model_id="no/model", ts=ts))

    def test_model_id_with_slashes(self, store, ts):
        _seed_models(store, "nvidia/deep/model")
        store.add_instance(_make_instance(
            runtime_profile_id="deep-test",
            model_id="nvidia/deep/model",
            ts=ts,
        ))
        assert store.get_instance("deep-test").model_id == "nvidia/deep/model"

    def test_model_id_with_special_chars(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="ollama-q2.5",
            model_id="qwen2.5:32b",
            runtime="ollama",
            endpoint=None,
            ts=ts,
        ))
        assert store.get_instance("ollama-q2.5").model_id == "qwen2.5:32b"


# =====================================================================
# 7. Edge cases
# =====================================================================

class TestEdgeCases:

    def test_capabilities_default_empty_dict(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.capabilities_dict == {}

    def test_warmup_defaults(self, store, ts):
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

    def test_frozen_dataclass_instance(self, ts):
        inst = _make_instance(ts=ts)
        with pytest.raises(AttributeError):
            inst.runtime = "new"  # type: ignore

    def test_unicode_in_notes(self, store, ts):
        store.add_instance(_make_instance(
            ts=ts,
            notes="Ü, ö, ä, 日本語",
        ))
        got = store.get_instance("vllm-qwen32b-fp4")
        assert "日本語" in got.notes

    def test_store_close_and_reopen(self, db_path, ts):
        apply_registry_migrations(db_path)
        s1 = RegistryStore(db_path)
        _seed_models(s1)
        s1.add_instance(_make_instance(ts=ts))
        s1.close()
        s2 = RegistryStore(db_path)
        try:
            assert s2.count_instances() == 1
        finally:
            s2.close()

    def test_provenance_default_migration(self, store, ts):
        """RuntimeInstance default created_via is 'migration' for legacy rows."""
        inst = _make_instance(ts=ts)
        store.add_instance(inst)
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.created_via == "migration"


# =====================================================================
# 8. Concurrency & WAL
# =====================================================================

class TestConcurrency:

    def test_two_readers(self, db_path, ts):
        apply_registry_migrations(db_path)
        s1 = RegistryStore(db_path)
        try:
            _seed_models(s1)
            s1.add_instance(_make_instance(ts=ts))
            s2 = RegistryStore(db_path)
            try:
                assert s2.count_instances() == 1
            finally:
                s2.close()
        finally:
            s1.close()

    def test_reader_writer(self, db_path, ts):
        apply_registry_migrations(db_path)
        s1 = RegistryStore(db_path)
        try:
            _seed_models(s1)
            s2 = RegistryStore(db_path)
            try:
                s1.add_instance(_make_instance(ts=ts))
                # WAL: s2 should see the write after commit
                assert s2.count_instances() == 1
            finally:
                s2.close()
        finally:
            s1.close()

    def test_wal_persists_across_connections(self, db_path):
        apply_registry_migrations(db_path)
        s1 = RegistryStore(db_path)
        try:
            assert s1.is_wal_mode()
        finally:
            s1.close()
        s2 = RegistryStore(db_path)
        try:
            assert s2.is_wal_mode()
        finally:
            s2.close()


# =====================================================================
# 9. Data Model Properties (RuntimeInstance)
# =====================================================================

class TestRuntimeInstanceProperties:

    def test_capabilities_dict_empty(self):
        inst = _make_instance(capabilities="{}")
        assert inst.capabilities_dict == {}

    def test_capabilities_dict_populated(self):
        inst = _make_instance(capabilities='{"tools": true}')
        assert inst.capabilities_dict == {"tools": True}

    def test_cli_flags_dict_default_empty(self):
        inst = _make_instance()
        assert inst.cli_flags_dict == {}

    def test_cli_flags_dict_populated(self):
        inst = _make_instance(cli_flags='{"--max-num-seqs": 32}')
        assert inst.cli_flags_dict == {"--max-num-seqs": 32}

    def test_quirks_dict_default_empty(self):
        inst = _make_instance()
        assert inst.quirks_dict == {}

    def test_quirks_dict_populated(self):
        inst = _make_instance(quirks='{"thinking_default": true}')
        assert inst.quirks_dict == {"thinking_default": True}

    def test_kv_cache_dtype_allowed_list_default_empty(self):
        inst = _make_instance()
        assert inst.kv_cache_dtype_allowed_list == []

    def test_kv_cache_dtype_allowed_list_populated(self):
        inst = _make_instance(kv_cache_dtype_allowed='["fp8_e5m2", "auto"]')
        assert inst.kv_cache_dtype_allowed_list == ["fp8_e5m2", "auto"]

    def test_profile_display_with_display_name(self):
        inst = _make_instance(model_display_name="Qwen3-32B (NVFP4)")
        assert inst.profile_display == "Qwen3-32B (NVFP4) on spark (vllm)"

    def test_profile_display_fallback_to_profile_id(self):
        """When model_display_name is None, fall back to runtime_profile_id."""
        inst = _make_instance(model_display_name=None)
        assert "vllm-qwen32b-fp4" in inst.profile_display
        assert "spark" in inst.profile_display
        assert "vllm" in inst.profile_display


# =====================================================================
# 10. sync_ollama_instances deferral guard
# =====================================================================

class TestSyncOllamaDeferral:
    """Method raises NotImplementedError pending Phase 4.4 decision."""

    def test_raises_not_implemented(self, store):
        with pytest.raises(NotImplementedError, match="Phase 4.4"):
            store.sync_ollama_instances([])

    def test_raises_with_data(self, store):
        with pytest.raises(NotImplementedError, match="Phase 4.4"):
            store.sync_ollama_instances(["qwen2.5:32b"])
