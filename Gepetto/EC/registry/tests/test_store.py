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

Categories:
  1. Schema & Init
  2. Instance CRUD (Add / Get / List / Update / Delete)
  3. Status transitions & Exclusive Slot
  4. Endpoint invariant
  5. get_running_heavy_instance
  6. model_id string-identifier behaviour
  7. Edge cases
  8. Concurrency & WAL
  9. Data model properties (RuntimeInstance)

Lifecycle states (canonical, BL-051 AP-2): OFF, LOADING, RUNNING, ERROR.
Lowercase values (idle/running/loading/error) are forbidden after Migration 007.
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
from Gepetto.EC.registry.test_support import apply_registry_migrations


# =====================================================================
# Fixtures + helpers
# =====================================================================


@pytest.fixture
def db_path(tmp_path):
    """Return a temporary DB path."""
    return tmp_path / "test_registry.db"


@pytest.fixture
def store(db_path):
    """Return a RegistryStore on a migration-prepared DB."""
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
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
    client_id="internal_2",
    **kw,
) -> RuntimeInstance:
    """Build a RuntimeInstance with reasonable defaults.

    `client_id` defaults to `internal_2` (Spark slot) since Migration 005
    enforces NOT NULL on the column. Tests that need a different slot
    pass it explicitly.
    """
    return RuntimeInstance(
        runtime_profile_id=runtime_profile_id,
        model_id=model_id,
        runtime=runtime,
        device=device,
        last_updated=ts,
        registered_at=ts,
        endpoint=endpoint,
        client_id=client_id,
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
        """Validate that all dataclass fields can be set."""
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
            store.update_instance("vllm-qwen32b-fp4", runtime_status="RUNNING")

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

    def test_off_to_loading(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        assert store.update_status("vllm-qwen32b-fp4", "LOADING") is True
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "LOADING"

    def test_loading_to_running(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        assert store.update_status("vllm-qwen32b-fp4", "RUNNING") is True

    def test_loading_to_error(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "ERROR")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "ERROR"

    def test_running_to_off(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        store.update_status("vllm-qwen32b-fp4", "OFF")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "OFF"

    def test_running_to_error(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        store.update_status("vllm-qwen32b-fp4", "ERROR")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "ERROR"

    def test_error_to_off(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "ERROR")
        store.update_status("vllm-qwen32b-fp4", "OFF")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "OFF"

    def test_full_lifecycle(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        store.update_status("vllm-qwen32b-fp4", "OFF")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "OFF"

    def test_same_status_noop_preserves_since(self, store, ts):
        """BL-051 AP-2: same-status update is idempotent; runtime_status_since unchanged."""
        store.add_instance(_make_instance(ts=ts))
        # Initial OFF state has no since (NULL on insert).
        # Transition to LOADING to populate since.
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        first_since = store.get_instance("vllm-qwen32b-fp4").runtime_status_since
        assert first_since is not None
        # Same-status update: no DB write, since preserved.
        assert store.update_status("vllm-qwen32b-fp4", "LOADING") is True
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status_since == first_since


class TestInvalidTransitions:

    def test_off_to_running_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "RUNNING")

    def test_off_to_error_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "ERROR")

    def test_loading_to_off_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "OFF")

    def test_running_to_loading_blocked(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        with pytest.raises(ValueError, match="Invalid transition"):
            store.update_status("vllm-qwen32b-fp4", "LOADING")

    def test_invalid_status_value(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError, match="Invalid status"):
            store.update_status("vllm-qwen32b-fp4", "bogus")

    def test_lowercase_status_rejected(self, store, ts):
        """BL-051 AP-2: lowercase status values are forbidden after Migration 007."""
        store.add_instance(_make_instance(ts=ts))
        for bad in ("idle", "loading", "running", "error"):
            with pytest.raises(ValueError, match="Invalid status"):
                store.update_status("vllm-qwen32b-fp4", bad)

    def test_nonexistent_instance_returns_false(self, store):
        assert store.update_status("nope", "OFF") is False


class TestExclusiveSlot:
    """AP-7 NOTE: this side-effect contradicts §2.5 multi-active.
    Tests pin the current behaviour; AP-7 will remove the demote logic.
    """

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
        store.update_status("vllm-a", "LOADING")
        store.update_status("vllm-a", "RUNNING")
        store.update_status("trt-a", "LOADING")
        store.update_status("trt-a", "RUNNING")
        assert store.get_instance("trt-a").runtime_status == "RUNNING"
        assert store.get_instance("vllm-a").runtime_status == "OFF"

    def test_exclusive_slot_same_device_only(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="spark-a", device="spark",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="proart-a", device="proart",
            endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.update_status("spark-a", "LOADING")
        store.update_status("spark-a", "RUNNING")
        store.update_status("proart-a", "LOADING")
        store.update_status("proart-a", "RUNNING")
        # Both running on different devices — no demotion
        assert store.get_instance("spark-a").runtime_status == "RUNNING"
        assert store.get_instance("proart-a").runtime_status == "RUNNING"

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
        # Manually set ollama to RUNNING (always-on, skip transition check)
        store.connection.execute(
            "UPDATE runtime_instances SET runtime_status='RUNNING' "
            "WHERE runtime_profile_id='ollama-q'"
        )
        store.connection.commit()

        store.update_status("vllm-a", "LOADING")
        store.update_status("vllm-a", "RUNNING")
        # Ollama must NOT be demoted
        assert store.get_instance("ollama-q").runtime_status == "RUNNING"
        assert store.get_instance("vllm-a").runtime_status == "RUNNING"

    def test_three_heavies_only_last_running(self, store, ts):
        for i, rt in enumerate(["vllm", "tensorrt", "sglang"]):
            store.add_instance(_make_instance(
                runtime_profile_id=f"{rt}-a",
                runtime=rt,
                endpoint=f"http://127.0.0.1:{8001 + i}",
                ts=ts,
            ))
        for rt in ["vllm", "tensorrt", "sglang"]:
            store.update_status(f"{rt}-a", "LOADING")
            store.update_status(f"{rt}-a", "RUNNING")
        assert store.get_instance("vllm-a").runtime_status == "OFF"
        assert store.get_instance("tensorrt-a").runtime_status == "OFF"
        assert store.get_instance("sglang-a").runtime_status == "RUNNING"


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
        store.update_status("vllm-noep", "LOADING")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-noep", "RUNNING")

    def test_running_heavy_empty_string_endpoint_raises(self, store, ts):
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-emptyep",
            endpoint="",
            ts=ts,
        ))
        store.update_status("vllm-emptyep", "LOADING")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.update_status("vllm-emptyep", "RUNNING")

    def test_running_heavy_with_endpoint_ok(self, store, ts):
        store.add_instance(_make_instance(ts=ts, endpoint="http://127.0.0.1:8001"))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == "RUNNING"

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
        store.update_status("ollama-q", "LOADING")
        store.update_status("ollama-q", "RUNNING")
        assert store.get_instance("ollama-q").runtime_status == "RUNNING"


class TestStatusUpdatesTimestamp:

    def test_status_update_changes_last_updated(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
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
        store.update_status("a", "LOADING")
        store.update_status("a", "RUNNING")
        old_ts = store.get_instance("a").last_updated

        store.update_status("b", "LOADING")
        store.update_status("b", "RUNNING")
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
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        got = store.get_running_heavy_instance("spark")
        assert got is not None
        assert got.runtime_profile_id == "vllm-qwen32b-fp4"

    def test_returns_runtime_instance_type(self, store, ts):
        """get_running_heavy_instance returns RuntimeInstance."""
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
        got = store.get_running_heavy_instance("spark")
        assert isinstance(got, RuntimeInstance)

    def test_running_heavy_wrong_device(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        store.update_status("vllm-qwen32b-fp4", "RUNNING")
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
        store.update_status("ollama-q", "LOADING")
        store.update_status("ollama-q", "RUNNING")
        assert store.get_running_heavy_instance("spark") is None

    def test_loading_heavy_not_returned(self, store, ts):
        store.add_instance(_make_instance(ts=ts))
        store.update_status("vllm-qwen32b-fp4", "LOADING")
        assert store.get_running_heavy_instance("spark") is None


# =====================================================================
# 6. model_id string-identifier behaviour
# =====================================================================

class TestModelIdFormats:
    """model_id accepts arbitrary string identifiers.

    Migration 005 removed the FK to `models`; model_id is now a denormalized
    string handle. These tests verify that common identifier formats
    (slashes, colons, dots) round-trip correctly through the column.
    """

    def test_model_id_with_slashes(self, store, ts):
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
            client_id="internal_2",
        )
        store.add_instance(inst)
        got = store.get_instance("test-default")
        assert got.warmup_prompt == "Hi"
        assert got.warmup_max_tokens == 8
        assert got.warmup_timeout_sec == 30

    def test_default_status_is_off(self, ts):
        """BL-051 AP-2: dataclass default is OFF, not idle."""
        inst = _make_instance(ts=ts)
        assert inst.runtime_status == "OFF"
        assert inst.runtime_status_since is None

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
