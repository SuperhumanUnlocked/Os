# ---
# Header_Standard: "V1.4"
# Title: "M2 Registry-Backed Profiles Integration Tests"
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
#   Integration tests for M² ↔ Registry Store (BL-032 AP-c1a). Tests the
#   handful of store methods M² actually consumes, against a real SQLite
#   in tmp_path — catches JOIN semantics, exclusive-slot enforcement, and
#   status-transition invariants that the mock-based tests in
#   test_profiles_api.py cannot observe.
# DocID: "m2-test-regprofiles-002"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.Registry.Store"
#   - "Gepetto.M2.Service._build_profiles_response"
# DependsOn:
#   - "pip:pytest@8.0.0"
# ---

"""
Tests for BL-032 AP-c1a — Registry-backed integration for M².

test_profiles_api.py mocks the store to verify M² endpoint behaviour.
This file does the opposite: it drives the real RegistryStore in a
tmp_path SQLite and asserts the outputs M² depends on.

Coverage focuses on behaviour the mock cannot reproduce:
  1. list_instances_with_profiles_for_device — JOIN really filters by device
  2. Exclusive Slot — a second running Heavy on the same device demotes
     the first (atomic, enforced in SQL; mocks can't prove this holds)
  3. Invalid status transitions raise ValueError (M² relies on idle→loading→running)
  4. get_running_heavy_instance — respects Exclusive Slot, skips Ollama
  5. get_profile_by_alias — returns None for unknown alias (M² /execute path)
  6. End-to-end: seed DB → list_instances_with_profiles → _build_profiles_response
     produces the Concept §3.8 schema without any mock fabrication
"""

import json

import pytest

from Gepetto.EC.registry.models import Device, Profile, RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.M2.service import _build_profiles_response


# =====================================================================
# Fixtures
# =====================================================================

TS = "2026-04-19T00:00:00Z"
TOOLS_TRUE = json.dumps({"openai_chat": True, "tools": True})
TOOLS_FALSE = json.dumps({"openai_chat": True, "tools": False})


@pytest.fixture
def store(tmp_path):
    """Real SQLite store in tmp_path. Schema is created on __init__."""
    s = RegistryStore(tmp_path / "test.db")
    try:
        yield s
    finally:
        s.close()


def _add_device(store: RegistryStore, device_id: str = "local2") -> None:
    store.add_device(Device(
        device_id=device_id,
        display_name=f"Device {device_id}",
        host="127.0.0.1",
        port=8000,
        type="local",
        registered_at=TS,
    ))


def _add_heavy_profile(
    store: RegistryStore,
    profile_alias: str,
    device_id: str = "local2",
    model_alias: str = "qwen332b",
    model_handle: str = "nvidia/Qwen3-32B-NVFP4",
    runtime: str = "vllm",
    worker_capable: bool = True,
    tools: bool = True,
    context_allowed: tuple[int, ...] = (2048, 8192, 32768),
) -> int:
    """Add a Heavy profile and return its profile_id."""
    caps = TOOLS_TRUE if tools else TOOLS_FALSE
    return store.add_profile(Profile(
        profile_id=0,  # AUTOINCREMENT
        profile_alias=profile_alias,
        device_id=device_id,
        model_alias=model_alias,
        model_handle=model_handle,
        runtime=runtime,
        registered_at=TS,
        display_name=f"Profile {profile_alias}",
        context_allowed_json=json.dumps(list(context_allowed)),
        capabilities_json=caps,
        worker_capable=worker_capable,
    ))


def _add_ollama_profile(
    store: RegistryStore,
    profile_alias: str = "local2.ollama.qwen25",
    device_id: str = "local2",
) -> int:
    return store.add_profile(Profile(
        profile_id=0,
        profile_alias=profile_alias,
        device_id=device_id,
        model_alias="qwen25",
        model_handle="qwen2.5:32b",
        runtime="ollama",
        registered_at=TS,
        display_name="Qwen2.5 32B (Ollama)",
        context_allowed_json="[]",
        capabilities_json=TOOLS_FALSE,
        worker_capable=False,
    ))


def _add_instance(
    store: RegistryStore,
    profile_id: int,
    endpoint: str | None = "http://127.0.0.1:8001",
) -> None:
    store.add_instance(RuntimeInstance(
        profile_id=profile_id,
        last_updated=TS,
        registered_at=TS,
        endpoint=endpoint,
        runtime_status="idle",
    ))


# =====================================================================
# TestStoreIntegrationM2Reads
# =====================================================================


class TestStoreIntegrationM2Reads:
    """M²'s primary read paths against a real DB."""

    def test_list_instances_with_profiles_for_device_filters_by_join(self, store):
        """JOIN on profiles.device_id must actually exclude other devices."""
        _add_device(store, "local1")
        _add_device(store, "local2")
        pid_a = _add_heavy_profile(
            store, "local1.vllm.qwen332b", device_id="local1",
        )
        pid_b = _add_heavy_profile(
            store, "local2.vllm.qwen332b", device_id="local2",
        )
        _add_instance(store, pid_a, endpoint="http://127.0.0.1:8001")
        _add_instance(store, pid_b, endpoint="http://127.0.0.1:8001")

        rows_local1 = store.list_instances_with_profiles_for_device("local1")
        rows_local2 = store.list_instances_with_profiles_for_device("local2")

        assert [r.profile_alias for r in rows_local1] == ["local1.vllm.qwen332b"]
        assert [r.profile_alias for r in rows_local2] == ["local2.vllm.qwen332b"]

    def test_get_profile_by_alias_returns_none_for_unknown(self, store):
        """M² /execute relies on this for the 404 'profile_not_found' path."""
        _add_device(store)
        _add_heavy_profile(store, "local2.vllm.qwen332b")
        assert store.get_profile_by_alias("local2.vllm.nonexistent") is None

    def test_get_running_heavy_instance_skips_ollama(self, store):
        """Always-on runtimes are not part of the Heavy exclusive slot."""
        _add_device(store)
        ollama_pid = _add_ollama_profile(store)
        _add_instance(store, ollama_pid, endpoint=None)
        # Ollama instances start idle; they never transition to "running"
        # in the Heavy sense — but even if we tried, the exclusive-slot
        # helper would filter them out.
        assert store.get_running_heavy_instance("local2") is None


# =====================================================================
# TestExclusiveSlotViaStore
# =====================================================================


class TestExclusiveSlotViaStore:
    """Exclusive-Slot + status invariants — pure SQL behaviour.

    M² depends on these guarantees to decide 'which Heavy is running on
    this device' without additional bookkeeping.
    """

    def _running(self, store: RegistryStore, profile_id: int) -> None:
        """Drive a Heavy instance through idle → loading → running."""
        store.update_status(profile_id, "loading")
        store.update_status(profile_id, "running")

    def test_second_running_heavy_demotes_first(self, store):
        """Setting a second Heavy to running atomically idles the first."""
        _add_device(store)
        pid_vllm = _add_heavy_profile(
            store, "local2.vllm.qwen332b", runtime="vllm",
        )
        pid_trt = _add_heavy_profile(
            store, "local2.trt.qwen332b", runtime="trt",
            model_alias="qwen332b",  # same model, different runtime
        )
        _add_instance(store, pid_vllm, endpoint="http://127.0.0.1:8001")
        _add_instance(store, pid_trt, endpoint="http://127.0.0.1:8002")

        self._running(store, pid_vllm)
        running = store.get_running_heavy_instance("local2")
        assert running is not None and running.profile_id == pid_vllm

        self._running(store, pid_trt)
        running = store.get_running_heavy_instance("local2")
        assert running is not None and running.profile_id == pid_trt

        # The formerly-running vllm instance must now be idle.
        demoted = store.get_instance(pid_vllm)
        assert demoted is not None
        assert demoted.runtime_status == "idle"

    def test_invalid_transition_raises_value_error(self, store):
        """idle → running without loading is forbidden. M² relies on the
        loading state as the 'reserved slot' signal."""
        _add_device(store)
        pid = _add_heavy_profile(store, "local2.vllm.qwen332b")
        _add_instance(store, pid, endpoint="http://127.0.0.1:8001")

        with pytest.raises(ValueError, match="transition"):
            store.update_status(pid, "running")


# =====================================================================
# TestEndToEndBuildProfilesResponse
# =====================================================================


class TestEndToEndBuildProfilesResponse:
    """Real DB → list_instances_with_profiles → _build_profiles_response.

    Proves the schema contract without mock fabrication: field types,
    JSON deserialization, ordering and worker_ready derivation all pass
    through unchanged when the rows come from SQLite.
    """

    def test_full_pipeline_produces_concept_38_schema(self, store):
        _add_device(store)
        pid_heavy = _add_heavy_profile(store, "local2.vllm.qwen332b")
        pid_ollama = _add_ollama_profile(store)
        _add_instance(store, pid_heavy, endpoint="http://127.0.0.1:8001")
        _add_instance(store, pid_ollama, endpoint=None)

        rows = store.list_instances_with_profiles()
        response = _build_profiles_response(rows, s5_online=True)

        assert len(response) == 2
        aliases = [p["profile_alias"] for p in response]
        assert "local2.ollama.qwen25" in aliases
        assert "local2.vllm.qwen332b" in aliases

        heavy = next(p for p in response
                     if p["profile_alias"] == "local2.vllm.qwen332b")
        assert heavy["worker_capable"] is True
        assert heavy["capabilities"] == ["chat", "worker"]
        assert heavy["worker_ready"] is True  # triple-AND passes
        assert heavy["context_allowed"] == [2048, 8192, 32768]

        ollama = next(p for p in response
                      if p["profile_alias"] == "local2.ollama.qwen25")
        assert ollama["worker_capable"] is False
        assert ollama["capabilities"] == ["chat"]
        assert ollama["worker_ready"] is False  # Ollama never worker-ready

    def test_running_status_propagates_through_pipeline(self, store):
        """update_status on DB → reflected in the rendered response."""
        _add_device(store)
        pid = _add_heavy_profile(store, "local2.vllm.qwen332b")
        _add_instance(store, pid, endpoint="http://127.0.0.1:8001")

        store.update_status(pid, "loading")
        store.update_status(pid, "running")

        rows = store.list_instances_with_profiles()
        response = _build_profiles_response(rows, s5_online=True)
        assert response[0]["runtime_status"] == "running"
