# ---
# Header_Standard: "V1.4"
# Title: "Router Host Shutdown vs Heavy STOP Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.Router.Tests.TestHostShutdown"
# FilePath: "Gepetto/EC/router/tests/test_host_shutdown.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   BL-145 AP-3: Router host shutdown releases local work without canonical
#   Heavy STOP. RUNNING survives; STARTING/CHECKING/WARMING abandon locally;
#   explicit manager.stop(cancel=True) still verifies remote Heavy STOP.
# DocID: "router-test-host-shutdown-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Router.Core.RuntimeManager"]
# DependsOn: ["pip:pytest", "pip:pytest-asyncio"]
# ---

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.config.runtimes_schema import ControlState, HeavyState
from Gepetto.EC.router.core._agent_helpers import AgentResolveResult
from Gepetto.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from Gepetto.EC.router.core._reconciler import ReconcileAction, RowReconcileResult
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import deployed_reader, generatable

_MANAGER = "Gepetto.EC.router.core.runtime_manager"
_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})
ID_A = "3f2a" + "0" * 60
PROFILE = "vllm-real"
CONTAINER = "vllm_real"


def _observation(presence, *, name=CONTAINER, instance_id=None, diagnostic=None):
    return RuntimeObservation(
        workload_name=name, presence=presence, instance_id=instance_id,
        readiness=ReadinessState.INDETERMINATE,
        physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
        observed_at="2026-09-06T00:00:00+00:00",
    )


def _observer(*presences, instance_id=None, diagnostic=None, seen=None):
    queue = list(presences)

    async def observe(workload_name, *, timeout=10.0):
        if seen is not None:
            seen.append(workload_name)
        presence = queue.pop(0) if len(queue) > 1 else queue[0]
        return _observation(
            presence, name=workload_name,
            instance_id=instance_id if presence is PresenceState.ALIVE else None,
            diagnostic=diagnostic,
        )

    return observe


def _store(tmp_path, rows):
    db = tmp_path / "host-shutdown.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    for profile_id, status, extra in rows:
        fields = dict(
            runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
            device="spark", last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
            endpoint="http://127.0.0.1:8001",
            health_url="http://127.0.0.1:8001/health",
            container_name=CONTAINER,
            start_script=f"{CONTAINER}_start.sh", stop_script="vllm_stop.sh",
            context_ui_max=32768, capabilities=_CAPABILITIES,
            model_display_name="Test", runtime_status="OFF",
            # Generatable, so the BL-152 AP-3B-2b deploy gate lets the load
            # this suite needs in flight actually get in flight.
            **generatable(served_model_name=profile_id),
        )
        fields.update(extra)
        store.add_instance(RuntimeInstance(**fields))
        for step in {
            "OFF": (), "LOADING": ("LOADING",),
            "RUNNING": ("LOADING", "RUNNING"), "ERROR": ("LOADING", "ERROR"),
        }[status]:
            store.update_status(profile_id, step)
    return store


def _config():
    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig
    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(1,), timeout_sec=60),
    )
    return config


def _manager(store, *, observe=None, read_inventory=None):
    return RuntimeManager(
        config=_config(), agent_url="http://agent:8000",
        registry_store=store,
        lifecycle_store=RuntimeLifecycleStore(store),
        observe=observe if observe is not None else _observer(PresenceState.ABSENT),
        # ALWAYS injected: the start path reads the device inventory, and a
        # manager without this seam would open a socket from a unit test.
        read_inventory=(
            read_inventory if read_inventory is not None
            else deployed_reader(store)
        ),
    )


def _attach(manager, profile_id=PROFILE, instance_id=ID_A):
    manager.reconcile_control([
        RowReconcileResult(
            runtime_profile_id=profile_id, persisted_status="RUNNING",
            presence=PresenceState.ALIVE, instance_id=instance_id,
            action=ReconcileAction.NO_WRITE_ALIVE,
        )
    ])
    assert manager.get_control_state() is ControlState.CONTROLLED
    return manager


def _count_stop_internal(manager):
    calls = []
    original = manager._stop_internal

    async def wrapped():
        calls.append(1)
        return await original()

    manager._stop_internal = wrapped
    return calls


def _wire_launch(monkeypatch, *, health, agent_post=None, warmup=None):
    payload = {
        "validated": True,
        "warnings": [],
        "effective_launch": {
            "preview": {
                "profile_id": PROFILE,
                "runtime": "vllm",
                "effective": {
                    "container_name": CONTAINER,
                    "max_context": 32768,
                },
            },
            "exec": {"script_name": f"{CONTAINER}_start.sh", "argv": ["0.85"]},
        },
    }
    monkeypatch.setattr(
        f"{_MANAGER}._resolve_via_agent",
        AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
    )

    async def _default_agent_post(agent_url, path, json_data, timeout=10.0):
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(
        f"{_MANAGER}.agent_post",
        agent_post if agent_post is not None else _default_agent_post,
    )
    monkeypatch.setattr(f"{_MANAGER}.health_poll", health)
    if warmup is not None:
        monkeypatch.setattr(f"{_MANAGER}.warmup", warmup)


async def _start_load(manager, monkeypatch, *, health, agent_post=None, warmup=None):
    _wire_launch(monkeypatch, health=health, agent_post=agent_post, warmup=warmup)
    assert manager.try_begin_load(PROFILE) is True
    task = asyncio.create_task(manager.load_profile(PROFILE))
    manager.set_active_task(task)
    return task


class TestRunningSurvivesHostShutdown:

    async def test_release_does_not_stop_a_running_heavy(self, tmp_path, monkeypatch):
        scripts = []

        async def agent_post(agent_url, path, json_data, timeout=10.0):
            scripts.append(json_data)
            return {"returncode": 0, "stdout": "", "stderr": ""}

        monkeypatch.setattr(f"{_MANAGER}.agent_post", agent_post)
        store = _store(tmp_path, [(PROFILE, "RUNNING", {})])
        manager = _attach(
            _manager(store, observe=_observer(PresenceState.ALIVE, instance_id=ID_A))
        )
        stops = _count_stop_internal(manager)
        try:
            assert store.get_instance(PROFILE).runtime_status == "RUNNING"
            await manager.release_host_work()
            assert store.get_instance(PROFILE).runtime_status == "RUNNING"
            assert stops == []
            assert scripts == []
            assert manager.get_attached_profile_id() is None
            assert manager.get_instance_id() is None
        finally:
            store.close()


class TestInFlightLoadIsAbandoned:

    async def test_checking_overlap_does_not_stop_or_write_off(self, tmp_path, monkeypatch):
        in_checking = asyncio.Event()

        async def health(*, cancel_fn, **kwargs):
            in_checking.set()
            for _ in range(300):
                if cancel_fn():
                    return "CANCELLED", 1, 1
                await asyncio.sleep(0.01)
            return "READY", 1, 1

        store = _store(tmp_path, [(PROFILE, "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        stops = _count_stop_internal(manager)
        task = await _start_load(manager, monkeypatch, health=health)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)
            assert store.get_instance(PROFILE).runtime_status == "LOADING"
            await asyncio.wait_for(manager.release_host_work(), timeout=5)
            assert task.done()
            assert stops == []
            assert store.get_instance(PROFILE).runtime_status == "LOADING"
        finally:
            manager._host_exiting = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_starting_overlap_does_not_stop_or_write_off(self, tmp_path, monkeypatch):
        in_starting = asyncio.Event()
        manager_box = {}

        async def agent_post(agent_url, path, json_data, timeout=10.0):
            in_starting.set()
            for _ in range(300):
                if manager_box["m"]._host_exiting:
                    return {"returncode": 0, "stdout": "", "stderr": ""}
                await asyncio.sleep(0.01)
            return {"returncode": 0, "stdout": "", "stderr": ""}

        async def health(**kwargs):
            return "READY", 1, 1

        store = _store(tmp_path, [(PROFILE, "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        manager_box["m"] = manager
        stops = _count_stop_internal(manager)
        task = await _start_load(
            manager, monkeypatch, health=health, agent_post=agent_post,
        )
        try:
            await asyncio.wait_for(in_starting.wait(), timeout=5)
            assert manager._state is HeavyState.STARTING
            await asyncio.wait_for(manager.release_host_work(), timeout=5)
            assert task.done()
            assert stops == []
            assert store.get_instance(PROFILE).runtime_status == "LOADING"
        finally:
            manager._host_exiting = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_warming_overlap_does_not_stop_or_write_off(self, tmp_path, monkeypatch):
        in_warming = asyncio.Event()
        manager_box = {}

        async def health(**kwargs):
            return "READY", 1, 1

        async def warmup(**kwargs):
            in_warming.set()
            for _ in range(300):
                if manager_box["m"]._host_exiting:
                    return False
                await asyncio.sleep(0.01)
            return True

        store = _store(tmp_path, [(PROFILE, "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        manager_box["m"] = manager
        stops = _count_stop_internal(manager)
        task = await _start_load(
            manager, monkeypatch, health=health, warmup=warmup,
        )
        try:
            await asyncio.wait_for(in_warming.wait(), timeout=5)
            assert manager._state is HeavyState.WARMING
            await asyncio.wait_for(manager.release_host_work(), timeout=5)
            assert task.done()
            assert stops == []
            assert store.get_instance(PROFILE).runtime_status == "LOADING"
        finally:
            manager._host_exiting = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()


class TestExplicitHeavyStopRemainsCanonical:

    async def test_stop_cancel_true_still_verifies_remote_stop(self, tmp_path, monkeypatch):
        scripts = []

        async def agent_post(agent_url, path, json_data, timeout=10.0):
            scripts.append(json_data)
            return {"returncode": 0, "stdout": "", "stderr": ""}

        monkeypatch.setattr(f"{_MANAGER}.agent_post", agent_post)
        store = _store(tmp_path, [(PROFILE, "RUNNING", {})])
        manager = _attach(
            _manager(store, observe=_observer(PresenceState.ABSENT))
        )
        try:
            result = await manager.stop(cancel=True)
            assert result["ok"] is True
            assert any(item.get("script") == "vllm_stop.sh" for item in scripts)
            assert store.get_instance(PROFILE).runtime_status == "OFF"
            assert manager._state is HeavyState.STOPPED
        finally:
            store.close()

    async def test_api_stop_still_calls_canonical_stop(self, tmp_path, monkeypatch):
        scripts = []

        async def agent_post(agent_url, path, json_data, timeout=10.0):
            scripts.append(json_data)
            return {"returncode": 0, "stdout": "", "stderr": ""}

        monkeypatch.setattr(f"{_MANAGER}.agent_post", agent_post)
        store = _store(tmp_path, [(PROFILE, "RUNNING", {})])
        manager = _attach(
            _manager(store, observe=_observer(PresenceState.ABSENT))
        )
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.stop_profile()
            assert response.ok is True
            assert any(item.get("script") == "vllm_stop.sh" for item in scripts)
            assert store.get_instance(PROFILE).runtime_status == "OFF"
        finally:
            heavy_module.set_runtime_manager(None)
            store.close()


class TestSeamShape:

    def test_release_host_work_does_not_call_stop_internal(self):
        path = Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "release_host_work":
                fn = node
                break
        assert fn is not None
        called = {
            n.func.attr
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        }
        named = {
            n.func.id
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "_stop_internal" not in called
        assert "agent_post" not in named
        assert "_registry_write_status" not in called
        assert "mark_dead_runtime_off" not in ast.unparse(fn)

    def test_api_heavy_stop_still_uses_cancel_true(self):
        path = Path(__file__).resolve().parents[1] / "api" / "heavy.py"
        source = path.read_text(encoding="utf-8")
        assert "manager.stop(cancel=True)" in source
        tree = ast.parse(source)
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "stop_profile":
                fn = node
                break
        assert fn is not None
        assert "release_host_work" not in ast.unparse(fn)
