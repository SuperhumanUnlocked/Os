"""
Unit tests for RegistryStore.

Categories:
  1. Schema & Init
  2. Instance CRUD (Add / Get / List / Update / Delete)
  3. Status transitions & write isolation (multi-active per device)
  4. Endpoint invariant
  5. get_running_heavy_instance
  6. model_id string-identifier behaviour
  7. Edge cases
  8. Concurrency & WAL
  9. Data model properties (RuntimeInstance)

Lifecycle states (canonical): OFF, LOADING, RUNNING, ERROR.
Lowercase values (idle/running/loading/error) are forbidden.
"""
from __future__ import annotations

import json
import sqlite3

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import (
    ALIVE_ATTACH_RECONCILE_PATH,
    DEAD_RUNTIME_RECONCILE_PATH,
    RUNNING_STATUS,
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
    return tmp_path / "test_registry.db"


@pytest.fixture
def store(db_path):
    apply_registry_migrations(db_path)
    s = RegistryStore(db_path)
    yield s
    s.close()


@pytest.fixture
def ts():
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
    """client_id defaults to internal_2 (Spark slot): Migration 005 enforces
    NOT NULL; tests needing a different slot pass it explicitly.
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


class TestMissingRegistry:
    """BL-168 D3 / R4: an absent registry is refused on every ordinary open,
    default or explicit path, and nothing is created; only the explicit
    provisioning intent (`create=True`) makes one."""

    def _tree(self, root):
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))

    def test_the_default_path_is_refused_and_nothing_is_created(self, tmp_path):
        """The package conftest points the default at a tmp path that does not
        exist yet -- the shape of a lost productive registry."""
        import Gepetto.EC.registry.store as store_mod

        default = store_mod._DEFAULT_DB_PATH
        assert not default.parent.exists()
        with pytest.raises(store_mod.RegistryMissingError) as exc:
            RegistryStore()
        assert exc.value.code == store_mod.REGISTRY_MISSING == "REGISTRY_MISSING"
        assert exc.value.db_path == default
        assert not default.parent.exists()

    def test_an_explicit_path_is_refused_and_nothing_is_created(self, tmp_path):
        import Gepetto.EC.registry.store as store_mod

        target = tmp_path / "registry.db"
        before = self._tree(tmp_path)
        with pytest.raises(store_mod.RegistryMissingError) as exc:
            RegistryStore(target)
        assert "REGISTRY_MISSING" in str(exc.value) and str(target) in str(exc.value)
        assert self._tree(tmp_path) == before

    def test_the_refusal_is_a_runtime_error_before_any_connection(
        self, tmp_path, monkeypatch
    ):
        """Router/M2 catch `Exception` around the open; the refusal stays one.
        The no-create open is the only connect attempt, and it fails."""
        import Gepetto.EC.registry.store as store_mod

        calls = []
        real_connect = store_mod.sqlite3.connect

        def recording_connect(*args, **kwargs):
            calls.append((args, kwargs))
            return real_connect(*args, **kwargs)

        monkeypatch.setattr(store_mod.sqlite3, "connect", recording_connect)
        with pytest.raises(RuntimeError):
            RegistryStore(tmp_path / "registry.db")
        assert len(calls) == 1
        assert calls[0][0][0].endswith("?mode=rw") and calls[0][1]["uri"] is True

    def test_concurrent_opens_create_nothing(self, tmp_path):
        import threading

        import Gepetto.EC.registry.store as store_mod

        target = tmp_path / "registry.db"
        start = threading.Barrier(16)
        outcomes = []

        def open_once():
            start.wait()
            try:
                RegistryStore(target).close()
                outcomes.append("opened")
            except store_mod.RegistryMissingError:
                outcomes.append("refused")

        threads = [threading.Thread(target=open_once) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert outcomes == ["refused"] * 16
        assert self._tree(tmp_path) == []

    def test_create_intent_provisions_the_directory_and_an_empty_db(self, tmp_path):
        target = tmp_path / "fresh" / "registry.db"
        with RegistryStore(target, create=True) as store:
            assert store.db_path == target
            assert store.is_wal_mode()
            assert not store.table_exists("runtime_instances")
        assert target.is_file()
        # Provisioned once, every ordinary open finds it.
        with RegistryStore(target) as store:
            assert store.is_wal_mode()

    def test_an_existing_empty_file_is_not_missing(self, tmp_path):
        """Missing means absent. A zero-byte file is a DB the integrity
        classifier owns (`missing_empty`), not one the opener refuses."""
        target = tmp_path / "registry.db"
        target.write_bytes(b"")
        with RegistryStore(target) as store:
            assert store.db_path == target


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
            worker_capable=True,
            tool_parser="hermes",
            reasoning_parser="qwen3",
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
        assert got.tool_parser == "hermes"
        assert got.reasoning_parser == "qwen3"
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

    def test_update_refuses_the_dropped_capabilities_column(self, store, ts):
        """Migration 013 dropped `capabilities`; it is no updatable field."""
        store.add_instance(_make_instance(ts=ts))
        with pytest.raises(ValueError):
            store.update_instance("vllm-qwen32b-fp4", capabilities="{}")

    def test_update_new_phase1_fields(self, store, ts):
        """Sedcard, KV-cache, worker governance, runtime extras are updatable."""
        store.add_instance(_make_instance(ts=ts))
        store.update_instance(
            "vllm-qwen32b-fp4",
            client_id="internal_2",
            worker_capable=True,
            tool_parser="hermes",
            reasoning_parser="qwen3",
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
        assert got.tool_parser == "hermes"
        assert got.reasoning_parser == "qwen3"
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
            context_ui_max=16384,
            warmup_timeout_sec=60,
        )
        got = store.get_instance("vllm-qwen32b-fp4")
        assert got.port == 9001
        assert got.context_ui_max == 16384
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

class TestCanonicalRunningStatus:
    """RUNNING_STATUS lives here because this module owns the value set.

    BL-077 AP-8 promoted it from two M2 declarations (service and
    policy.governance_bundle), which could not share one: policy sits below
    service and importing upwards is circular. The registry sits below both, so
    the duplicate dissolved rather than being pinned to itself by test.

    This is the ONE membership pin. It is capable of failing: the constant is
    its own literal, not spliced into VALID_STATUSES, so renaming either side
    is a real disagreement.
    """

    def test_running_status_is_a_canonical_value(self):
        assert RUNNING_STATUS in VALID_STATUSES

    def test_running_status_is_the_uppercase_spelling(self):
        """Lowercase is forbidden on write; a lowercase constant would compare
        false against every stored row instead of raising."""
        assert RUNNING_STATUS == "RUNNING"
        assert RUNNING_STATUS.upper() == RUNNING_STATUS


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
        """Same-status update is idempotent; runtime_status_since unchanged."""
        store.add_instance(_make_instance(ts=ts))
        # Initial OFF state has no since (NULL on insert).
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
        """Lowercase status values are forbidden."""
        store.add_instance(_make_instance(ts=ts))
        for bad in ("idle", "loading", "running", "error"):
            with pytest.raises(ValueError, match="Invalid status"):
                store.update_status("vllm-qwen32b-fp4", bad)

    def test_nonexistent_instance_returns_false(self, store):
        assert store.update_status("nope", "OFF") is False


class TestStatusWriteIsolation:
    """Status writes are scoped to the target instance only.

    Multi-active per device is allowed at the data layer; a status write
    on profile A must not touch any column on profile B.

    Single-active is enforced by the UI state-machine, not by the data layer.
    """

    def test_multiple_heavy_profiles_can_remain_running_on_same_device(
        self, store, ts,
    ):
        """Two Heavies on the same device can both be RUNNING simultaneously."""
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="trt-a", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))
        store.update_status("vllm-a", "LOADING")
        store.update_status("vllm-a", "RUNNING")
        store.update_status("trt-a", "LOADING")
        store.update_status("trt-a", "RUNNING")
        assert store.get_instance("vllm-a").runtime_status == "RUNNING"
        assert store.get_instance("trt-a").runtime_status == "RUNNING"

    def test_update_status_only_touches_target_instance(self, store, ts):
        """update_status leaves runtime_status_since and last_updated of
        non-target instances completely untouched, even when target and
        other instance share the same device + heavy classification.
        """
        store.add_instance(_make_instance(
            runtime_profile_id="vllm-a", endpoint="http://127.0.0.1:8001", ts=ts,
        ))
        store.add_instance(_make_instance(
            runtime_profile_id="trt-a", runtime="tensorrt",
            endpoint="http://127.0.0.1:8002", ts=ts,
        ))
        # Bring vllm-a to RUNNING first so it has a populated since/last_updated.
        store.update_status("vllm-a", "LOADING")
        store.update_status("vllm-a", "RUNNING")
        snap_since = store.get_instance("vllm-a").runtime_status_since
        snap_last_updated = store.get_instance("vllm-a").last_updated
        snap_status = store.get_instance("vllm-a").runtime_status

        store.update_status("trt-a", "LOADING")
        store.update_status("trt-a", "RUNNING")

        after = store.get_instance("vllm-a")
        assert after.runtime_status == snap_status
        assert after.runtime_status_since == snap_since
        assert after.last_updated == snap_last_updated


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
        """Dataclass default is OFF, not idle."""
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

    def test_runtime_release_is_derived_from_the_stored_reference_only(self):
        """BL-157 AP-4-pre: the release a reference states; a bare digest is
        stated as unknown, never matched against a list of known digests."""
        pinned = "nvcr.io/nvidia/vllm@sha256:" + "5" * 64
        assert _make_instance(container_image="nvcr.io/nvidia/vllm:26.07-py3").runtime_release == "vLLM 26.07-py3"
        assert _make_instance(container_image="nvcr.io/nvidia/vllm:26.09-py3@sha256:" + "5" * 64) \
            .runtime_release == "vLLM 26.09-py3"
        assert _make_instance(container_image=pinned).runtime_release.startswith("release unknown (")
        assert _make_instance(container_image=None).runtime_release == "release unknown"


# =====================================================================
# 8. Dead-runtime reconciliation (BL-143)
# =====================================================================

class TestDeadRuntimeReconciliation:
    """reconcile_dead_runtime_to_off: converge a confirmed-absent runtime to OFF.

    The caller states the physical fact; which existing edges that requires is
    the store's business. Every non-OFF status must reach OFF, because a status
    the reconciler cannot converge is a row that stays wrong forever.
    """

    def _at(self, store, ts, status):
        """Add a row and walk it to `status` along legal edges."""
        store.add_instance(_make_instance(ts=ts))
        for step in {
            "OFF": (),
            "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"),
            "ERROR": ("LOADING", "ERROR"),
        }[status]:
            store.update_status("vllm-qwen32b-fp4", step)
        assert store.get_instance("vllm-qwen32b-fp4").runtime_status == status
        return "vllm-qwen32b-fp4"

    # --- every source status converges ---

    @pytest.mark.parametrize("status", ["LOADING", "RUNNING", "ERROR"])
    def test_converges_to_off(self, store, ts, status):
        pid = self._at(store, ts, status)
        assert store.reconcile_dead_runtime_to_off(pid) is True
        assert store.get_instance(pid).runtime_status == "OFF"

    def test_off_is_a_noop_and_preserves_since(self, store, ts):
        """Already OFF: no write at all, so the lifecycle timestamp must not move."""
        pid = self._at(store, ts, "OFF")
        before = store.get_instance(pid)
        assert store.reconcile_dead_runtime_to_off(pid) is True
        after = store.get_instance(pid)
        assert after.runtime_status == "OFF"
        assert after.runtime_status_since == before.runtime_status_since
        assert after.last_updated == before.last_updated

    def test_missing_row_returns_false(self, store):
        assert store.reconcile_dead_runtime_to_off("nope") is False

    # --- the ERROR edge this AP added ---

    def test_error_path_uses_the_existing_error_to_off_edge(self, store, ts):
        """ERROR->OFF is already legal in VALID_TRANSITIONS; the reconcile map
        only names it. Pinned separately so the two cannot drift apart."""
        assert "OFF" in VALID_TRANSITIONS["ERROR"]
        assert DEAD_RUNTIME_RECONCILE_PATH["ERROR"] == ("OFF",)
        pid = self._at(store, ts, "ERROR")
        store.reconcile_dead_runtime_to_off(pid)
        assert store.get_instance(pid).runtime_status == "OFF"

    def test_every_non_off_status_has_a_path(self, store):
        """A status with no path raises, which would strand the row. OFF is the
        only status legitimately absent from the map."""
        assert set(DEAD_RUNTIME_RECONCILE_PATH) == VALID_STATUSES - {"OFF"}

    def test_every_step_is_a_legal_transition(self, store):
        """The walk must never invent an edge: each hop is in VALID_TRANSITIONS."""
        for source, path in DEAD_RUNTIME_RECONCILE_PATH.items():
            current = source
            for step in path:
                assert step in VALID_TRANSITIONS[current], (
                    f"{current} -> {step} is not a legal transition"
                )
                current = step
            assert current == "OFF"

    # --- atomicity ---

    def test_loading_walk_is_atomic_and_never_rests_in_error(self, store, ts):
        """LOADING goes through ERROR to reach OFF. If the second hop fails the
        row must return to LOADING — resting in ERROR would strand it, because
        ERROR has no edge back to LOADING or RUNNING."""
        pid = self._at(store, ts, "LOADING")
        real_apply = store._apply_edge
        calls = []

        def failing_apply(profile_id, status, **kw):
            calls.append(status)
            if status == "OFF":
                raise RuntimeError("injected failure on the second hop")
            return real_apply(profile_id, status, **kw)

        store._apply_edge = failing_apply
        try:
            with pytest.raises(RuntimeError, match="injected failure"):
                store.reconcile_dead_runtime_to_off(pid)
        finally:
            store._apply_edge = real_apply

        assert calls == ["ERROR", "OFF"]  # it really did attempt both hops
        assert store.get_instance(pid).runtime_status == "LOADING"

    def test_loading_walk_commits_both_hops_together(self, store, ts):
        """Success case of the same walk: ERROR is traversed, not rested in."""
        pid = self._at(store, ts, "LOADING")
        assert store.reconcile_dead_runtime_to_off(pid) is True
        assert store.get_instance(pid).runtime_status == "OFF"

    # --- the transition graph itself is unchanged by this AP ---

    def test_valid_transitions_verbatim(self):
        """BL-143 adds no edge. Pinned verbatim so a reconcile-map change can
        never quietly widen the state machine."""
        assert VALID_TRANSITIONS == {
            "OFF":     {"LOADING"},
            "LOADING": {"RUNNING", "ERROR"},
            "RUNNING": {"OFF", "ERROR"},
            "ERROR":   {"OFF"},
        }


# =====================================================================
# 9. Alive-attach reconciliation (BL-143 AP-2B, concept D5b)
# =====================================================================

class TestAliveAttachReconciliation:
    """reconcile_alive_runtime_to_running: converge a confirmed-alive runtime
    to RUNNING.

    The mirror of the dead contract. The store writes on the caller's asserted
    physical fact and owns only the edges — but it still refuses any row that
    cannot legally be RUNNING, which is what keeps the endpoint invariant real.
    """

    def _at(self, store, ts, status, **row_kw):
        """Add a row and walk it to `status` along legal edges."""
        pid = row_kw.pop("runtime_profile_id", "vllm-qwen32b-fp4")
        store.add_instance(_make_instance(runtime_profile_id=pid, ts=ts, **row_kw))
        for step in {
            "OFF": (),
            "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"),
            "ERROR": ("LOADING", "ERROR"),
        }[status]:
            store.update_status(pid, step)
        assert store.get_instance(pid).runtime_status == status
        return pid

    # --- every source status converges ---

    @pytest.mark.parametrize("status", ["OFF", "LOADING", "ERROR"])
    def test_converges_to_running(self, store, ts, status):
        pid = self._at(store, ts, status)
        assert store.reconcile_alive_runtime_to_running(pid) is True
        assert store.get_instance(pid).runtime_status == "RUNNING"

    @pytest.mark.parametrize("status", ["OFF", "LOADING", "ERROR"])
    def test_since_marks_the_reacquisition_instant(self, store, ts, status):
        """runtime_status_since must move: reaching RUNNING from anywhere else
        IS the re-acquisition, and a stale timestamp would misdate it."""
        pid = self._at(store, ts, status)
        before = store.get_instance(pid).runtime_status_since
        store.reconcile_alive_runtime_to_running(pid)
        after = store.get_instance(pid)
        assert after.runtime_status == "RUNNING"
        assert after.runtime_status_since != before
        assert after.runtime_status_since is not None

    def test_already_running_is_a_noop_and_preserves_since(self, store, ts):
        """Re-observing a runtime that never stopped is not a re-acquisition,
        so the timestamp must not move."""
        pid = self._at(store, ts, "RUNNING")
        before = store.get_instance(pid)
        assert store.reconcile_alive_runtime_to_running(pid) is True
        after = store.get_instance(pid)
        assert after.runtime_status == "RUNNING"
        assert after.runtime_status_since == before.runtime_status_since
        assert after.last_updated == before.last_updated

    def test_missing_row_returns_false(self, store):
        assert store.reconcile_alive_runtime_to_running("nope") is False

    # --- the path table itself ---

    def test_path_table_is_total_over_the_status_set(self, store):
        """Unlike the dead table, every status has an entry — RUNNING as the
        explicit empty walk."""
        assert set(ALIVE_ATTACH_RECONCILE_PATH) == VALID_STATUSES
        assert ALIVE_ATTACH_RECONCILE_PATH["RUNNING"] == ()

    def test_every_step_is_a_legal_transition(self, store):
        """The walk must never invent an edge: each hop is in VALID_TRANSITIONS
        and every path ends at RUNNING."""
        for source, path in ALIVE_ATTACH_RECONCILE_PATH.items():
            current = source
            for step in path:
                assert step in VALID_TRANSITIONS[current], (
                    f"{current} -> {step} is not a legal transition"
                )
                current = step
            assert current == "RUNNING"

    def test_error_takes_the_long_way_round(self, store):
        """ERROR has no direct edge to LOADING or RUNNING, so the only exit the
        graph allows is through OFF."""
        assert ALIVE_ATTACH_RECONCILE_PATH["ERROR"] == ("OFF", "LOADING", "RUNNING")
        assert "LOADING" not in VALID_TRANSITIONS["ERROR"]
        assert "RUNNING" not in VALID_TRANSITIONS["ERROR"]

    # --- atomicity ---

    def test_error_walk_never_exposes_an_intermediate(self, store, ts, db_path):
        """The ERROR walk passes through OFF and LOADING. Neither may be
        externally observable: a reader that caught the row at OFF would
        conclude the runtime is gone while it is provably alive."""
        pid = self._at(store, ts, "ERROR")
        seen = []
        real_apply = store._apply_edge

        def spy(profile_id, status, **kw):
            result = real_apply(profile_id, status, **kw)
            # Separate connection: an uncommitted intermediate must be invisible
            # outside the transaction that wrote it.
            with sqlite3.connect(str(db_path)) as observer:
                observer.row_factory = sqlite3.Row
                seen.append(observer.execute(
                    "SELECT runtime_status FROM runtime_instances "
                    "WHERE runtime_profile_id = ?", (profile_id,),
                ).fetchone()["runtime_status"])
            return result

        store._apply_edge = spy
        try:
            store.reconcile_alive_runtime_to_running(pid)
        finally:
            store._apply_edge = real_apply

        assert "OFF" not in seen and "LOADING" not in seen, (
            f"an intermediate status was externally observable: {seen}"
        )
        assert store.get_instance(pid).runtime_status == "RUNNING"

    def test_failure_mid_walk_rolls_back_to_the_original_status(self, store, ts):
        """If a later hop fails, the earlier ones must not survive — a row left
        resting in OFF would claim the runtime is gone when it is alive."""
        pid = self._at(store, ts, "ERROR")
        real_apply = store._apply_edge
        attempted = []

        def failing_apply(profile_id, status, **kw):
            attempted.append(status)
            if status == "RUNNING":
                raise RuntimeError("injected failure on the last hop")
            return real_apply(profile_id, status, **kw)

        store._apply_edge = failing_apply
        try:
            with pytest.raises(RuntimeError, match="injected failure"):
                store.reconcile_alive_runtime_to_running(pid)
        finally:
            store._apply_edge = real_apply

        assert attempted == ["OFF", "LOADING", "RUNNING"]
        assert store.get_instance(pid).runtime_status == "ERROR"

    # --- the RUNNING endpoint invariant still governs this path ---

    @pytest.mark.parametrize("status", ["OFF", "ERROR"])
    def test_empty_endpoint_blocks_running_and_rolls_back(self, store, ts, status):
        """A Heavy row with no endpoint cannot serve, so it cannot be RUNNING —
        no matter how alive its container is. The refusal must leave the row
        exactly as it was, not parked in an intermediate."""
        pid = self._at(store, ts, status,
                       runtime_profile_id="vllm-noep", endpoint=None)
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.reconcile_alive_runtime_to_running(pid)
        assert store.get_instance(pid).runtime_status == status

    def test_empty_string_endpoint_also_blocks_running(self, store, ts):
        pid = self._at(store, ts, "OFF",
                       runtime_profile_id="vllm-emptyep", endpoint="")
        with pytest.raises(ValueError, match="endpoint is empty"):
            store.reconcile_alive_runtime_to_running(pid)
        assert store.get_instance(pid).runtime_status == "OFF"

    def test_always_on_runtime_reaches_running_without_endpoint(self, store, ts):
        """The invariant exemption is preserved on this path: Ollama has no
        endpoint by design and must still converge."""
        pid = self._at(store, ts, "OFF", runtime_profile_id="ollama-q",
                       runtime="ollama", endpoint=None)
        assert store.reconcile_alive_runtime_to_running(pid) is True
        assert store.get_instance(pid).runtime_status == "RUNNING"

    # --- the two contracts coexist ---

    def test_dead_and_alive_contracts_are_inverses(self, store, ts):
        """Round-trip: alive attaches, dead releases, alive re-attaches."""
        pid = self._at(store, ts, "OFF")
        store.reconcile_alive_runtime_to_running(pid)
        assert store.get_instance(pid).runtime_status == "RUNNING"
        store.reconcile_dead_runtime_to_off(pid)
        assert store.get_instance(pid).runtime_status == "OFF"
        store.reconcile_alive_runtime_to_running(pid)
        assert store.get_instance(pid).runtime_status == "RUNNING"

    def test_the_two_path_tables_stay_distinct(self):
        """A shared traversal helper backs both; the tables must not merge."""
        assert DEAD_RUNTIME_RECONCILE_PATH is not ALIVE_ATTACH_RECONCILE_PATH
        assert DEAD_RUNTIME_RECONCILE_PATH == {
            "LOADING": ("ERROR", "OFF"),
            "RUNNING": ("OFF",),
            "ERROR":   ("OFF",),
        }

    def test_valid_transitions_verbatim(self):
        """AP-2B adds no edge either. Pinned verbatim beside the alive table so
        a path change can never quietly widen the state machine."""
        assert VALID_TRANSITIONS == {
            "OFF":     {"LOADING"},
            "LOADING": {"RUNNING", "ERROR"},
            "RUNNING": {"OFF", "ERROR"},
            "ERROR":   {"OFF"},
        }


class TestProductiveRefusal:
    """The verdict is persistence's `admit_state_path`; the registry keeps its
    own refusal type, code and message for the callers that show them."""

    def _marked(self, tmp_path):
        state = tmp_path / "prod-state"
        db = state / "registry" / "registry.db"
        apply_registry_migrations(db)
        from Gepetto.persistence import state_root

        (state / state_root.PRODUCTIVE_MARKER_NAME).write_text(json.dumps(
            {"kind": "gepetto.productive-state-root", "schema_version": 1}), encoding="utf-8")
        return state, db

    def test_dev_code_is_refused_with_the_registry_message(self, tmp_path):
        import Gepetto.EC.registry.store as store_mod

        state, db = self._marked(tmp_path)
        with pytest.raises(store_mod.ProductiveRegistryRefused) as exc:
            RegistryStore(db)
        marker = state / "gepetto-productive-state-root.json"
        assert exc.value.code == store_mod.NOT_PRODUCTION_ROOT == "NOT_PRODUCTION_ROOT"
        assert str(exc.value) == (
            f"NOT_PRODUCTION_ROOT: registry {db}: lies under a productive state root "
            f"(marker: {marker}) and this code is not the active production release")

    def test_production_code_is_refused_a_foreign_marked_root(self, tmp_path, monkeypatch):
        """A rehearsal's or any other marked root: production authority covers
        only the state root this release is configured for."""
        import Gepetto.EC.registry.store as store_mod
        from Gepetto.persistence import state_root

        state, db = self._marked(tmp_path)
        monkeypatch.setattr(state_root, "is_production_root", lambda: True)
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: tmp_path / "own-state")
        with pytest.raises(store_mod.ProductiveRegistryRefused) as exc:
            RegistryStore(db)
        assert exc.value.code == "NOT_PRODUCTION_ROOT"
        assert "not under this release's configured state root" in exc.value.detail

    def test_production_code_opens_its_own_marked_root(self, tmp_path, monkeypatch):
        from Gepetto.persistence import state_root

        state, db = self._marked(tmp_path)
        monkeypatch.setattr(state_root, "is_production_root", lambda: True)
        monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
        with RegistryStore(db) as store:
            assert store.db_path == db
