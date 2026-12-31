from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.EC.router.api import heavy as heavy_module
from os_organism.EC.router.config.runtimes_schema import ControlState, HeavyState
from os_organism.EC.router.core._agent_helpers import AgentResolveResult
from os_organism.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from os_organism.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import deployed_reader, generatable

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router")

_MANAGER = "os_organism.EC.router.core.runtime_manager"
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60
PROFILE = "vllm-real"
CONTAINER = "vllm_real"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _Agent:
    """Records every productive command."""

    def __init__(self, *, result=None):
        self.commands: list[dict] = []
        self.timeouts: list[float] = []
        self._result = result if result is not None else {"outcome": "STARTED", "instance_id": ID_A}

    async def post(self, agent_url, path, json_data, timeout=10.0):
        self.commands.append(json_data)
        self.timeouts.append(timeout)
        return dict(self._result)


def _observation(presence, *, name=CONTAINER, instance_id=None, diagnostic=None):
    return RuntimeObservation(
        workload_name=name, presence=presence,
        instance_id=instance_id if presence is PresenceState.ALIVE else None,
        readiness=ReadinessState.INDETERMINATE,
        physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
        observed_at="2026-09-05T00:00:00+00:00",
    )


def _observer(*presences, instance_id=None, diagnostic=None, seen=None):
    """Answers each presence in turn; the last repeats."""
    queue = list(presences) or [PresenceState.ABSENT]

    async def observe(workload_name, *, timeout=10.0):
        if seen is not None:
            seen.append(workload_name)
        presence = queue.pop(0) if len(queue) > 1 else queue[0]
        return _observation(presence, name=workload_name,
                            instance_id=instance_id, diagnostic=diagnostic)

    return observe


def _store(tmp_path, rows=((PROFILE, "OFF", {}),)):
    db = tmp_path / "start.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    for profile_id, status, extra in rows:
        fields = dict(
            runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
            device="spark", last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
            endpoint="http://127.0.0.1:8001",
            health_url="http://127.0.0.1:8001/health",
            context_ui_max=32768,
            model_display_name="Test",
            warmup_timeout_sec=1, runtime_status="OFF",
            # Complete enough for the vLLM emitter. The row
            # used to carry only what the START path reads, which meant
            # `check_generatable` refused it — and once a start is gated on
            # deploy state, a row that cannot generate is refused before it
            # reaches the gate these tests are about. A fixture that cannot be
            # generated is not a fixture for a profile anybody could start.
            **generatable(
                served_model_name=profile_id, container_name=CONTAINER,
            ),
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
    from os_organism.config.models import RuntimeHealthDefaults, RuntimeTargetConfig
    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    config.runtimes.heavy.health_defaults.backoff_sec = [0]
    config.runtimes.heavy.health_defaults.timeout_sec = 5
    return config


def _manager(store, *, observe=None, control=ControlState.CONTROLLED,
             read_inventory=None):
    m = RuntimeManager(
        config=_config(), agent_url="http://agent:8000", registry_store=store,
        read_ollama=AsyncMock(return_value=MagicMock(active=False)),
        lifecycle_store=RuntimeLifecycleStore(store),
        observe=observe if observe is not None else _observer(PresenceState.ABSENT),
        # ALWAYS injected. Since BL-152 AP-3B-2b the start path reads the
        # device inventory, so a manager built without this would open a
        # socket to `agent_url` from a unit test.
        read_inventory=(
            read_inventory if read_inventory is not None
            else deployed_reader(store)
        ),
    )
    state = MagicMock()
    state.matches_revision.return_value = True
    info = {"profile_bundle_id": "b"*64, "client_id": "internal_2", "device_id": "local"}
    m._evidence = AsyncMock(return_value=(info, state))
    m._control_state = control
    return m


def _wire_launch(monkeypatch, agent, *, health="READY", warm=True):
    """A resolve that validates, plus a controllable health/warmup."""
    # Must satisfy the real conformance checks in _resolve_phase: profile_id,
    # runtime, container_name and max_context all have to agree with the row.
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
                    "kv_cache_budget": 0.85, "kv_cache_dtype": "auto",
                    "dtype": "auto", "parser": None, "quantization": None,
                },
            },
            # The Agent resolves the name the generator derives from the
            # container, and `_resolve_phase` compares it against the row's
            # `start_script` — which since F152-14 is that same name.
            "exec": {"script_name": f"{CONTAINER}_start.sh", "argv": ["0.85"]},
        },
    }
    monkeypatch.setattr(
        f"{_MANAGER}._resolve_via_agent",
        AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
    )
    monkeypatch.setattr(f"{_MANAGER}.report_failure_to_agent", MagicMock())
    monkeypatch.setattr(f"{_MANAGER}.agent_post", agent.post)

    async def fake_health(**kwargs):
        # health_poll's real contract: (verdict, attempted, max_attempts).
        return health, 1, 1

    async def fake_warmup(**kwargs):
        return warm

    monkeypatch.setattr(f"{_MANAGER}.health_poll", fake_health)
    monkeypatch.setattr(f"{_MANAGER}.warmup", fake_warmup)


# ---------------------------------------------------------------------------
# M1 — refusals before any Agent call
# ---------------------------------------------------------------------------

class TestStartRefusedBeforeAnyAgentCall:

    @pytest.mark.parametrize("control", [
        ControlState.UNRESOLVED, ControlState.RECONCILING,
    ])
    async def test_non_controlled_scope_is_refused(
        self, tmp_path, monkeypatch, control
    ):
        """An unresolved scope cannot establish vacancy."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, control=control)
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert control.value in result["reason"]
            assert "refresh first" in result["reason"]
            assert agent.commands == []          # nothing was executed
            assert m._state is HeavyState.STOPPED
            assert store.get_instance(PROFILE).runtime_status == "OFF"
        finally:
            store.close()

    @pytest.mark.parametrize("control", [
        ControlState.UNRESOLVED, ControlState.RECONCILING,
    ])
    def test_start_refusal_names_the_scope(self, tmp_path, control):
        store = _store(tmp_path)
        m = _manager(store, control=control)
        try:
            reason = m.start_refusal(PROFILE)
            assert reason is not None
            assert control.value in reason
        finally:
            store.close()

    def test_start_refusal_is_none_when_startable(self, tmp_path):
        store = _store(tmp_path)
        m = _manager(store)
        try:
            assert m.start_refusal(PROFILE) is None
        finally:
            store.close()

    def test_start_refusal_reports_busy(self, tmp_path):
        store = _store(tmp_path)
        m = _manager(store)
        try:
            task = MagicMock()
            task.done.return_value = False
            m._active_task = task
            assert m.start_refusal(PROFILE) == "Another operation in progress"
        finally:
            store.close()

    def test_start_refusal_raises_for_unknown_profile(self, tmp_path):
        store = _store(tmp_path)
        m = _manager(store)
        try:
            with pytest.raises(ValueError, match="Profile not found"):
                m.start_refusal("nope")
        finally:
            store.close()

    def test_start_refusal_is_side_effect_free(self, tmp_path):
        store = _store(tmp_path)
        m = _manager(store, control=ControlState.UNRESOLVED)
        try:
            before = (m.get_control_state(), m._state, m.get_readiness(),
                      m.get_attached_profile_id())
            for _ in range(3):
                m.start_refusal(PROFILE)
            assert (m.get_control_state(), m._state, m.get_readiness(),
                    m.get_attached_profile_id()) == before
        finally:
            store.close()

    async def test_unknown_profile_still_errors(self, tmp_path, monkeypatch):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store)
        try:
            result = await m.load_profile("nope")
            assert result["ok"] is False
            assert "Profile not found" in result["reason"]
            assert agent.commands == []
        finally:
            store.close()

    # API surface

    async def test_api_409_names_the_reason(self):
        manager = MagicMock()
        manager.start_refusal.return_value = (
            "Scope is UNRESOLVED, not CONTROLLED - refresh before starting a runtime"
        )
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.load_profile(
                    heavy_module.HeavyLoadRequest(profile_id=PROFILE)
                )
            assert excinfo.value.status_code == 409
            assert "UNRESOLVED" in excinfo.value.detail
            manager.try_begin_load.assert_not_called()
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_api_400_for_unknown_profile(self):
        manager = MagicMock()
        manager.start_refusal.side_effect = ValueError("Profile not found: nope")
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.load_profile(
                    heavy_module.HeavyLoadRequest(profile_id="nope")
                )
            assert excinfo.value.status_code == 400
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_api_409_when_busy(self):
        manager = MagicMock()
        manager.start_refusal.return_value = None
        # Permits: this case is about the busy refusal, which comes after it.
        manager.deploy_refusal = AsyncMock(return_value=None)
        manager.device_start_refusal = AsyncMock(return_value=None)
        manager.try_begin_load.return_value = False
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.load_profile(
                    heavy_module.HeavyLoadRequest(profile_id=PROFILE)
                )
            assert excinfo.value.status_code == 409
            assert excinfo.value.detail == "Another operation in progress"
        finally:
            heavy_module.set_runtime_manager(None)


# ---------------------------------------------------------------------------
# M2 — the observation gate
# ---------------------------------------------------------------------------

class TestDeviceStart:
    @pytest.mark.parametrize("fault", [
        "client", "device", "old", "version", "operation", "bundle", "incomplete",
        "UNKNOWN", "PENDING", "CONFLICT", "TRIAL", "OLLAMA", "productive", "malformed",
    ])
    async def test_no_command_on_unproven_launch(self, tmp_path, monkeypatch, fault):
        import httpx2

        from os_organism.EC.device_agents.app.core.models import RuntimeState
        from os_organism.EC.router.core import _runtime_v2 as v2

        store = _store(tmp_path)
        try:
            manager = _manager(store)
            manager._evidence = v2.evidence
            agent = _Agent()
            _wire_launch(monkeypatch, agent)
            info = {"client_id": "internal_2", "device_id": "device", "profile_bundle_id": "b" * 64}
            state = RuntimeState(occupancy="FREE", ollama="INACTIVE", live_complete=True).model_dump()
            state["trial"]["state"] = "EMPTY"
            if fault in {"client", "device"}:
                info[f"{fault}_id"] = "wrong"
            elif fault == "old":
                state = httpx2.HTTPStatusError("old", request=MagicMock(), response=MagicMock(status_code=404))
            elif fault == "version":
                state["version"] = 2.0
            elif fault == "operation":
                state["operations"]["productive"].remove("heavy.stop.expected_instance")
            elif fault == "bundle":
                info["profile_bundle_id"] = "a" * 64
            elif fault == "incomplete":
                state["live_complete"] = False
            elif fault == "malformed":
                state["trial"]["session_id"] = "a" * 64
            else:
                state["occupancy"] = fault.upper()
            monkeypatch.setattr("os_organism.EC.profiles.reconcile.load_bindings_or_empty",
                                lambda: {"internal_2": MagicMock(device_id="device")})
            monkeypatch.setattr(v2, "agent_get", AsyncMock(side_effect=[info, state]))
            result = await manager.load_profile(PROFILE)
            assert not result["ok"] and not agent.commands
            assert store.get_instance(PROFILE).runtime_status == "OFF"
            if fault == "old":
                assert "unsupported" in result["reason"]
        finally:
            store.close()

    @pytest.mark.parametrize("scenario", [
        "FREE", "PENDING", "UNKNOWN", "OLLAMA", "CONFLICT",
        "missing", "wrong_host", "ambiguous", "wrong_device", "wrong_client",
        "no_start", "no_stop", "active",
    ])
    async def test_service_admission_inside_operation(self, tmp_path, monkeypatch, scenario):
        """Use the migrated Registry, real binding reader and real desired-state writer."""
        import json

        from os_organism.EC.device_agents.app.core.models import RuntimeState
        from os_organism.EC.device_agents.deploy import binding
        from os_organism.EC.registry.ollama_desired_state_store import (
            OllamaDesiredStateStore,
        )
        from os_organism.EC.router.api import ollama

        config = _config()
        url = config.runtime_target.agent.endpoint
        target = {
            "host": "127.0.0.1", "client_id": "service-client", "device_id": "device-a",
            "agent_id": "agent-a", "device_name": "test", "target_type": "test",
            "ssh_user": "test", "uv_bin": "/test/uv",
        }
        other = dict(target, host="other.invalid", client_id="other", device_id="device-b")
        if scenario == "ambiguous":
            other["host"] = target["host"]
        if scenario == "wrong_host":
            target["host"] = "unrelated.invalid"
        path = tmp_path / "deployment_targets.yaml"
        monkeypatch.setattr(binding, "_DEFAULT_BINDING_PATH", path)
        if scenario != "missing":
            path.write_text(json.dumps({"a": other, "z": target}), encoding="utf-8")

        info = {"client_id": "service-client", "device_id": "device-a"}
        if scenario == "wrong_device":
            info["device_id"] = "device-b"
        if scenario == "wrong_client":
            info["client_id"] = "other"
        occupancy = scenario if scenario in {"PENDING", "UNKNOWN", "OLLAMA", "CONFLICT"} else "FREE"
        if scenario == "active":
            occupancy = "OLLAMA"
        state = RuntimeState(occupancy=occupancy, live_complete=True,
                             ollama="ACTIVE" if occupancy == "OLLAMA" else "INACTIVE").model_dump()
        state["trial"]["state"] = "EMPTY"
        if scenario == "no_start":
            state["operations"]["service"].remove("ollama.start.exclusive")
        if scenario == "no_stop":
            state["operations"]["service"].remove("ollama.stop")

        store = _store(tmp_path)
        try:
            assert all(row.runtime != "ollama" for row in store.list_instances())
            desired = OllamaDesiredStateStore(store)
            desired.write_desired_state("ollama", "stopped")
            monkeypatch.setattr(ollama, "_desired_state_store", desired)
            manager = RuntimeManager(
                config=config, agent_url=url, registry_store=store,
                read_ollama=ollama.read_service_status, observe=_observer(PresenceState.ABSENT),
                read_inventory=deployed_reader(store),
            )
            manager._control_state = ControlState.CONTROLLED
            request = MagicMock()
            request.app.state.runtime_manager = manager
            request.app.state.agent_url = url
            responses = {
                f"{url}/info": info,
                f"{url}/runtime/v2/state": state,
                # OLLAMA models a daemon becoming active after an inactive status.
                f"{url}/runtime/ollama/status": {
                    "active": scenario == "active",
                    "status": "active" if scenario == "active" else "inactive",
                },
            }

            async def get(endpoint):
                return MagicMock(**{"json.return_value": responses[endpoint]})

            async def post(endpoint):
                assert manager.is_operation_in_progress()
                assert desired.read_desired_state() == "running"
                return MagicMock(**{"json.return_value": {"success": True}})

            client = AsyncMock()
            client.get.side_effect = get
            client.post.side_effect = post
            ctx = MagicMock()
            ctx.__aenter__.return_value = client
            monkeypatch.setattr(ollama.httpx2, "AsyncClient", lambda **kwargs: ctx)

            if scenario == "FREE":
                await ollama.start_ollama(request)
                client.post.assert_awaited_once_with(f"{url}/runtime/v2/ollama/start")
                assert desired.read_desired_state() == "running"
            else:
                with pytest.raises(HTTPException, match="409"):
                    await ollama.start_ollama(request)
                assert desired.read_desired_state() == "stopped"
                client.post.assert_not_called()

            client.post.reset_mock()
            desired.write_desired_state("ollama", "running")
            if scenario in {"missing", "wrong_host", "ambiguous", "wrong_device", "wrong_client", "no_stop"}:
                with pytest.raises(HTTPException, match="409"):
                    await ollama.stop_ollama(request)
                client.post.assert_not_called()
                assert desired.read_desired_state() == "running"
            else:
                await ollama.stop_ollama(request)
                client.post.assert_awaited_once_with(f"{url}/runtime/ollama/stop")
                assert desired.read_desired_state() == "stopped"
        finally:
            store.close()

    @pytest.mark.parametrize("active", [True, None])
    async def test_heavy_refuses_active_or_unknown_service(self, tmp_path, active):
        store = _store(tmp_path)
        try:
            manager = _manager(store)
            manager._read_ollama.return_value.active = active
            manager._resolve_phase = AsyncMock()
            result = await manager.load_profile(PROFILE)
            assert not result["ok"] and "Ollama" in result["reason"]
            manager._resolve_phase.assert_not_called()
        finally:
            store.close()

    @pytest.mark.parametrize("presence", [PresenceState.ALIVE, PresenceState.INDETERMINATE])
    async def test_ollama_refuses_before_desired_state(self, tmp_path, presence, monkeypatch):
        from os_organism.EC.router.api import ollama

        store = _store(tmp_path)
        try:
            manager = _manager(store, observe=_observer(presence, instance_id=ID_A))
            request = MagicMock()
            request.app.state.runtime_manager = manager
            request.app.state.agent_url = manager._agent_url
            desired = MagicMock()
            monkeypatch.setattr(ollama, "_desired_state_store", desired)
            dispatch = AsyncMock()
            monkeypatch.setattr(ollama, "_start_service", dispatch)
            with pytest.raises(HTTPException) as exc:
                await ollama.start_ollama(request)
            assert exc.value.status_code == 409
            assert exc.value.detail == "Heavy workload present or unverified"
            desired.write_desired_state.assert_not_called()
            dispatch.assert_not_called()
            assert manager.can_start()
        finally:
            store.close()

    async def test_service_claim_excludes_load_until_return(self, tmp_path):
        store = _store(tmp_path)
        try:
            manager = _manager(store)

            async def held():
                assert not manager.can_start()
                assert not manager.try_begin_load(PROFILE)

            await manager.run_service_action(held, starting=True)
            assert manager.can_start()
        finally:
            store.close()


class TestStartObservationGate:

    async def test_alive_refuses_without_running_the_script(
        self, tmp_path, monkeypatch
    ):
        """A live target blocks dispatch."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert agent.commands == []                 # nothing destroyed
            assert "live incarnation" in result["reason"]
            assert ID_A in result["reason"]
        finally:
            store.close()

    async def test_indeterminate_refuses_without_running_the_script(
        self, tmp_path, monkeypatch
    ):
        """"I could not tell" is not permission. The cost of being wrong is a
        destroyed runtime somebody is using, not a retry."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.INDETERMINATE, diagnostic="agent unreachable"))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert agent.commands == []
            assert "could not verify" in result["reason"]
            assert "agent unreachable" in result["reason"]
        finally:
            store.close()

    async def test_observer_failure_is_indeterminate_and_refuses(
        self, tmp_path, monkeypatch
    ):
        async def exploding(workload_name, *, timeout=10.0):
            raise ConnectionError("refused")

        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=exploding)
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert agent.commands == []
        finally:
            store.close()

    @pytest.mark.parametrize("presence,diagnostic", [
        (PresenceState.ALIVE, None),
        (PresenceState.INDETERMINATE, "unreachable"),
    ])
    async def test_refusal_changes_no_state(
        self, tmp_path, monkeypatch, presence, diagnostic
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            presence, instance_id=ID_A, diagnostic=diagnostic))
        try:
            before = (m.get_control_state(), m.get_readiness(),
                      m.get_attached_profile_id(), m.get_instance_id())

            await m.load_profile(PROFILE)

            assert (m.get_control_state(), m.get_readiness(),
                    m.get_attached_profile_id(), m.get_instance_id()) == before
            assert store.get_instance(PROFILE).runtime_status == "OFF"
        finally:
            store.close()

    async def test_gate_observes_the_container_name(self, tmp_path, monkeypatch):
        seen: list[str] = []
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A, seen=seen))
        try:
            await m.load_profile(PROFILE)
            assert seen == [CONTAINER]
        finally:
            store.close()

    async def test_gate_runs_after_resolve(self, tmp_path, monkeypatch):
        """An invalid resolve aborts before the gate — no point observing a
        launch that cannot happen."""
        seen: list[str] = []
        monkeypatch.setattr(
            f"{_MANAGER}._resolve_via_agent",
            AsyncMock(return_value=AgentResolveResult(
                ok=False, agent_down=True, error="Agent unreachable")),
        )
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT, seen=seen))
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert seen == []
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M3 — unverified cleanup aborts before observation
# ---------------------------------------------------------------------------

class TestUnverifiedCleanupAborts:

    async def test_cleanup_leaving_unresolved_aborts(self, tmp_path, monkeypatch):
        """Losing control after resolution must still prevent dispatch."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        seen: list[str] = []
        m = _manager(store, observe=_observer(PresenceState.ABSENT, seen=seen))
        try:
            async def lose_control(profile_id):
                m._control_state = ControlState.UNRESOLVED
                m._control_diagnostic = "stop could not be confirmed"
                return True

            monkeypatch.setattr(m, "_pre_start_cleanup", lose_control)

            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert "UNRESOLVED" in result["reason"]
            assert "stop could not be confirmed" in result["reason"]
            assert agent.commands == []
            assert seen == []          # aborted BEFORE the observation
        finally:
            store.close()

    @pytest.mark.parametrize("attached", [PROFILE, "other-profile"])
    async def test_attachment_refuses_restart_and_switch(self, tmp_path, monkeypatch, attached):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            m._active_profile = MagicMock(id=attached)
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert m.get_attached_profile_id() == attached
            assert agent.commands == []
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M4 — incarnation capture
# ---------------------------------------------------------------------------

class TestIncarnationCapture:

    @pytest.mark.parametrize(
        "presence",
        [PresenceState.ABSENT, PresenceState.INDETERMINATE, PresenceState.ALIVE],
        ids=["ABSENT", "INDETERMINATE", "alive_without_an_id_is_an_error"],
    )
    async def test_missing_identity_after_ready_is_an_error(
        self, tmp_path, monkeypatch, presence
    ):
        """ALIVE carrying no identity is INDETERMINATE by the AP-1 contract, so
        it cannot complete a start either."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT, presence))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
            assert "incarnation" in m._last_error
            # No absence inferred: the row keeps what the lifecycle path wrote.
            assert store.get_instance(PROFILE).runtime_status == "ERROR"
        finally:
            store.close()

    async def test_captured_identity_serves_a_later_stop(
        self, tmp_path, monkeypatch
    ):
        """The payoff: after a start, a stop's identity check can tell our own
        child from a replacement."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        # start-gate ABSENT, capture ALIVE(ID_A), then the stop sees ALIVE(ID_B)
        presences = [PresenceState.ABSENT, PresenceState.ALIVE]
        ids = [None, ID_A, ID_A, ID_B, None]
        calls = {"n": 0}

        async def observe(workload_name, *, timeout=10.0):
            i = calls["n"]
            calls["n"] += 1
            if i < 2:
                presence = presences[i]
            elif i <= 3:
                presence = PresenceState.ALIVE       # the stop's identity check
            else:
                presence = PresenceState.ABSENT      # after the stop script
            return _observation(presence, name=workload_name,
                                instance_id=ids[i] if i < len(ids) else None)

        m = _manager(store, observe=observe)
        try:
            assert (await m.load_profile(PROFILE))["ok"] is True
            assert m.get_instance_id() == ID_A

            assert not (await m.stop())["ok"]
            assert len(agent.commands) == 1
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert m.get_instance_id() is None
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Happy path, end to end on a real store
# ---------------------------------------------------------------------------

class TestHappyPath:

    async def test_full_start_ends_running_controlled_ready_with_identity(
        self, tmp_path, monkeypatch
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            assert store.get_instance(PROFILE).runtime_status == "OFF"

            result = await m.load_profile(PROFILE, {"kv_cache_budget": 0.85})

            assert result == {"ok": True, "reason": None}
            assert store.get_instance(PROFILE).runtime_status == "RUNNING"
            assert m._state is HeavyState.READY
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_readiness() is ReadinessState.READY
            assert m.get_attached_profile_id() == PROFILE
            assert m.get_instance_id() == ID_A
            from os_organism.EC.registry.launch_schema import profile_revision

            assert agent.commands == [{
                "namespace": "productive", "profile_id": PROFILE,
                "profile_revision": profile_revision(store.get_instance(PROFILE)),
                "profile_bundle_id": "b" * 64, "overrides": {"kv_cache_budget": 0.85},
                "effective": {"container_name": CONTAINER, "max_context": 32768,
                              "kv_cache_budget": 0.85, "kv_cache_dtype": "auto",
                              "dtype": "auto", "parser": None, "quantization": None},
            }]
        finally:
            store.close()

    @pytest.mark.parametrize(
        "launch",
        [{"health": "TIMEOUT"}, {"warm": False}],
        ids=[
            "health_failure_keeps_existing_error_handling",
            "warmup_failure_keeps_existing_error_handling",
        ],
    )
    async def test_health_failure_keeps_existing_error_handling(
        self, tmp_path, monkeypatch, launch
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent, **launch)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
            assert store.get_instance(PROFILE).runtime_status == "ERROR"
        finally:
            store.close()

    @pytest.mark.parametrize("reply", [
        {"outcome": "STARTED", "instance_id": "short"},
        {"outcome": "OFF", "instance_id": ID_A},
        {"returncode": 0},
    ])
    async def test_unproven_start_never_checks_health(self, tmp_path, monkeypatch, reply):
        agent = _Agent(result=reply)
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        try:
            manager = _manager(store)
            manager._health_poll = AsyncMock()
            assert not (await manager.load_profile(PROFILE))["ok"]
            manager._health_poll.assert_not_called()
            assert not manager.can_stop()
            assert manager.get_control_state() is ControlState.UNRESOLVED
        finally:
            store.close()

    async def test_loading_write_still_happens_on_the_existing_path(
        self, tmp_path, monkeypatch
    ):
        """M5: ordinary lifecycle writes are unchanged."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent, health="TIMEOUT")
        store = _store(tmp_path)
        writes: list[tuple] = []
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        real = m._registry_write_status

        def spy(profile_id, status):
            writes.append((profile_id, status))
            return real(profile_id, status)

        m._registry_write_status = spy
        try:
            await m.load_profile(PROFILE)
            assert (PROFILE, "LOADING") in writes
            assert (PROFILE, "ERROR") in writes
            assert not any(status == "OFF" for _, status in writes)
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Structural invariants of the start path
#
# The two HEAD-relative pins that used to live here -- a `git show` AST compare
# of five functions, and a `git diff --stat` over six paths -- are gone. They
# asserted "this change did not touch that", which is evidence ABOUT a work
# order rather than a property of the system: they passed or failed depending on
# what HEAD happened to be, went green the moment their own change was
# committed, and once broke an unrelated change for a reason that had nothing to
# do with the code. What remains below is true of the source alone.
# ---------------------------------------------------------------------------

def _attribute_calls_in_source_order(node: ast.AST) -> list[str]:
    """Attribute-call names inside a function BODY, in SOURCE order.

    `ast.walk` alone gets two things wrong here and both make an ordering
    assertion lie: it yields breadth-first, so its sequence is nesting depth
    rather than position in the file, and it descends into decorators, which
    are not code the function runs. Sorting by `(lineno, col_offset)` over the
    body is what makes "A is called before B" mean what it says.
    """
    found = [
        (call.lineno, call.col_offset, call.func.attr)
        for statement in node.body
        for call in ast.walk(statement)
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
    ]
    return [attr for _lineno, _col, attr in sorted(found)]


def _function_named(source: str, name: str) -> ast.AST:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) \
                and node.name == name:
            return node
    raise AssertionError(f"{name} not found")


class TestNoStartPathBypassesTheGate:

    MODULE = Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"

    def test_start_phase_has_exactly_one_caller(self):
        tree = ast.parse(self.MODULE.read_text(encoding="utf-8"))
        callers = [
            node.name for node in ast.walk(tree)
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef))
            and any(
                isinstance(c, ast.Call)
                and isinstance(c.func, ast.Attribute)
                and c.func.attr == "_start_phase"
                for c in ast.walk(node)
            )
        ]
        assert callers == ["load_profile"]

    def test_the_gate_is_called_before_the_start_phase(self):
        """Observation precedes dispatch."""
        load = _function_named(
            self.MODULE.read_text(encoding="utf-8"), "load_profile"
        )
        called = _attribute_calls_in_source_order(load)
        assert called.index("_start_observation_gate") < called.index("_start_phase")

    def test_the_ordering_check_discriminates(self):
        """The check has to be able to FAIL, and the old one could not be
        trusted to: it ordered by `ast.walk`'s breadth-first traversal and
        passed by depth coincidence, so a reordering at equal nesting depth
        would not have moved it. Run it against a deliberately inverted copy.
        """
        inverted = (
            "async def load_profile(self):\n"
            "    argv = await self._start_phase(p, pid, cfg)\n"
            "    refusal = await self._start_observation_gate(p)\n"
        )
        called = _attribute_calls_in_source_order(
            _function_named(inverted, "load_profile")
        )
        assert called.index("_start_phase") < called.index(
            "_start_observation_gate"
        ), "the inverted source was not detected as inverted"


# ---------------------------------------------------------------------------
# The load endpoint enforces the control truth it publishes
# ---------------------------------------------------------------------------

def _blocked_manager(*, control="CONTROLLED", attached=None, in_flight=False):
    """A manager whose cheap pre-flight passes but whose `can_start()` is false.

    `start_refusal` deliberately returns None here. On the real manager it
    already covers two of the three blocking facts, so driving them through it
    would prove nothing about the new check. What WO-7d adds is a handler that
    refuses on the published predicate itself and names the fact — including
    attachment, which `start_refusal` never covered and which is exactly what
    the AP-4a S7 smoke walked into.
    """
    manager = MagicMock()
    manager.start_refusal.return_value = None
    manager.can_start.return_value = False
    manager.get_control_state.return_value = control
    manager.get_attached_profile_id.return_value = attached
    manager.is_operation_in_progress.return_value = in_flight
    # Permits: these cases are about the control-state
    # refusals that come BEFORE the deploy check, and a MagicMock would
    # otherwise hand the endpoint a non-awaitable.
    manager.deploy_refusal = AsyncMock(return_value=None)
    return manager


async def _load_expecting_refusal(manager):
    """Drive POST /api/heavy/load and return the HTTPException it raises."""
    heavy_module.set_runtime_manager(manager)
    try:
        before = len(asyncio.all_tasks())
        with pytest.raises(HTTPException) as excinfo:
            await heavy_module.load_profile(
                heavy_module.HeavyLoadRequest(profile_id=PROFILE)
            )
        # Nothing was scheduled: no task created, and the two calls that would
        # have created one were never reached.
        assert len(asyncio.all_tasks()) == before
        manager.try_begin_load.assert_not_called()
        manager.set_active_task.assert_not_called()
        manager.load_profile.assert_not_called()
        return excinfo.value
    finally:
        heavy_module.set_runtime_manager(None)


class TestLoadRefusesWhatStatusAlreadyRefuses:
    """AP-4a S7: `/status` said can_start:false and `/load` still said 202."""

    async def test_attached_runtime_is_refused_by_name(self):
        exc = await _load_expecting_refusal(
            _blocked_manager(attached="vllm-nemotron-nano30b")
        )
        assert exc.status_code == 409
        assert "vllm-nemotron-nano30b" in exc.detail
        assert "already attached" in exc.detail

    @pytest.mark.parametrize("control", [
        "UNRESOLVED", ControlState.UNRESOLVED,
        "RECONCILING", ControlState.RECONCILING,
    ])
    async def test_non_controlled_scope_is_refused_by_state(self, control):
        """Enum or string: the DI seam admits both, and the body must never
        leak `ControlState.UNRESOLVED` for one of them."""
        exc = await _load_expecting_refusal(_blocked_manager(control=control))
        assert exc.status_code == 409
        assert heavy_module._control_state_value(control) in exc.detail
        assert "not CONTROLLED" in exc.detail
        assert "ControlState." not in exc.detail

    async def test_operation_in_flight_is_refused(self):
        exc = await _load_expecting_refusal(_blocked_manager(in_flight=True))
        assert exc.status_code == 409
        assert exc.detail == "Another operation in progress"

    async def test_control_state_is_named_before_attachment(self):
        """Same clause order as `can_start()` itself, so the message and the
        verdict can never disagree about which fact is the blocking one."""
        exc = await _load_expecting_refusal(
            _blocked_manager(control="UNRESOLVED", attached="vllm-real",
                             in_flight=True)
        )
        assert "UNRESOLVED" in exc.detail

    async def test_detail_is_total_when_no_named_fact_applies(self):
        """A message builder must never be the thing that turns a refusal into
        a 500."""
        exc = await _load_expecting_refusal(_blocked_manager())
        assert exc.status_code == 409
        assert isinstance(exc.detail, str) and exc.detail

    async def test_can_start_true_still_reaches_202(self):
        """The happy path is untouched: the new check is a gate, not a wall."""
        manager = MagicMock()
        manager.start_refusal.return_value = None
        manager.can_start.return_value = True
        manager.deploy_refusal = AsyncMock(return_value=None)
        manager.device_start_refusal = AsyncMock(return_value=None)
        manager.try_begin_load.return_value = True
        manager.load_profile = AsyncMock(return_value={"ok": True, "reason": None})

        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.load_profile(
                heavy_module.HeavyLoadRequest(profile_id=PROFILE)
            )
            assert response.ok is True
            assert PROFILE in response.message
            manager.try_begin_load.assert_called_once_with(PROFILE)
            manager.set_active_task.assert_called_once()
            await manager.set_active_task.call_args[0][0]
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_start_refusal_still_wins_when_both_would_refuse(self):
        """Order is unchanged: the pre-flight reason is the more specific one,
        so it must not be replaced by the generic predicate message."""
        manager = MagicMock()
        manager.start_refusal.return_value = "Scope is UNRESOLVED, not CONTROLLED"
        manager.can_start.return_value = False
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.load_profile(
                    heavy_module.HeavyLoadRequest(profile_id=PROFILE)
                )
            assert excinfo.value.detail == "Scope is UNRESOLVED, not CONTROLLED"
            manager.can_start.assert_not_called()
        finally:
            heavy_module.set_runtime_manager(None)


# ---------------------------------------------------------------------------
# A task-level refusal reaches the status projection
# ---------------------------------------------------------------------------

class TestTaskRefusalIsVisibleOnStatus:
    """AP-4a S7: the refusal existed only as a WARNING line. `last_error` was
    null and `activity` still read "Ready", so the caller had no signal."""

    @pytest.mark.parametrize("presence,diagnostic,expected", [
        (PresenceState.ALIVE, None, "a live incarnation"),
        (PresenceState.INDETERMINATE, "unreachable", "could not verify"),
    ])
    async def test_gate_refusal_surfaces_in_get_status(
        self, tmp_path, monkeypatch, presence, diagnostic, expected
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            presence, instance_id=ID_A, diagnostic=diagnostic))
        try:
            before = m.get_status()
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            after = m.get_status()

            # The refusal is now readable off the published projection.
            assert after["last_error"] == result["reason"]
            assert expected in after["last_error"]
            assert after["activity"] == RuntimeManager.REFUSAL_ACTIVITY

            # ...and nothing else moved.
            for field in ("state", "control_state", "readiness",
                          "active_profile_id", "instance_id"):
                assert after[field] == before[field], field
            assert agent.commands == []
        finally:
            store.close()

    async def test_unverified_cleanup_abort_surfaces_in_get_status(
        self, tmp_path, monkeypatch
    ):
        """The WO-7c M3 abort: the scope was lost during cleanup, so the start
        never happened. That is a refusal, and it must be visible."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            async def lose_control(profile_id):
                m._control_state = ControlState.UNRESOLVED
                m._control_diagnostic = "stop could not be confirmed"
                return True

            monkeypatch.setattr(m, "_pre_start_cleanup", lose_control)

            result = await m.load_profile(PROFILE)
            status = m.get_status()

            assert result["ok"] is False
            assert status["last_error"] == result["reason"]
            assert "UNRESOLVED" in status["last_error"]
            assert status["activity"] == RuntimeManager.REFUSAL_ACTIVITY
            assert agent.commands == []
        finally:
            store.close()

    async def test_entry_gate_refusal_surfaces_in_get_status(self, tmp_path):
        """The third task-level refusal — a scope that stopped being CONTROLLED
        between scheduling and execution. Same class of defect, same fix."""
        store = _store(tmp_path)
        m = _manager(store, control=ControlState.UNRESOLVED)
        try:
            result = await m.load_profile(PROFILE)
            status = m.get_status()

            assert result["ok"] is False
            assert status["last_error"] == result["reason"]
            assert "not CONTROLLED" in status["last_error"]
            assert status["activity"] == RuntimeManager.REFUSAL_ACTIVITY
        finally:
            store.close()

    async def test_a_refusal_is_not_an_error_state(self, tmp_path, monkeypatch):
        """`_set_refusal`, not `_set_error`: a load that correctly declined to
        run must not drive the manager into ERROR."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A))
        try:
            await m.load_profile(PROFILE)
            assert m.get_status()["state"] != HeavyState.ERROR.value
        finally:
            store.close()

    async def test_the_next_successful_operation_clears_the_refusal(
        self, tmp_path, monkeypatch
    ):
        """No sticky message: `_set_state` clears it exactly as it clears any
        other non-ERROR text."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A))
        try:
            await m.load_profile(PROFILE)
            assert m.get_status()["last_error"] is not None

            # A full successful load: verified absent at the gate, then alive
            # with an identity for the incarnation capture.
            m._observe = _observer(
                PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A)
            result = await m.load_profile(PROFILE)
            assert result == {"ok": True, "reason": None}

            status = m.get_status()
            assert status["last_error"] is None
            assert status["activity"] != RuntimeManager.REFUSAL_ACTIVITY
        finally:
            store.close()


# ---------------------------------------------------------------------------
# The load handler consults the control truth it publishes
# ---------------------------------------------------------------------------

class TestLoadHandlerOrdering:

    HANDLER = Path(heavy_module.__file__).resolve()

    def _calls(self) -> list[str]:
        return _attribute_calls_in_source_order(
            _function_named(self.HANDLER.read_text(encoding="utf-8"),
                            "load_profile")
        )

    @pytest.mark.parametrize(
        "orderings",
        [
            [("can_start", "try_begin_load")],
            [("start_refusal", "can_start")],
            [("can_start", "create_task"), ("can_start", "set_active_task")],
        ],
        ids=[
            "can_start_is_consulted_before_try_begin_load",
            "can_start_is_consulted_after_start_refusal",
            "the_refusal_precedes_any_scheduling",
        ],
    )
    def test_can_start_is_consulted_before_try_begin_load(self, orderings):
        """The ordering IS the fix: consulted after `try_begin_load` it would
        refuse a start that had already claimed the slot. The pre-flight reason
        is the more specific one and keeps priority."""
        calls = self._calls()
        assert "can_start" in calls, "the load handler does not consult can_start"
        for earlier, later in orderings:
            assert calls.index(earlier) < calls.index(later)


@pytest.mark.parametrize("case", [
    "immediate", "late", "override", "overrun", "before", "after", "wrong", "response",
    "connect", "lost", "protected", "trip", "stale", "foreign", "progress_exit",
])
async def test_cold_contract(tmp_path, monkeypatch, case):
    import asyncio

    from os_organism.EC.registry.launch_schema import profile_revision
    from os_organism.EC.router.core import _cold, _health

    store = _store(tmp_path)
    agent = _Agent()
    _wire_launch(monkeypatch, agent)
    monkeypatch.setattr(f"{_MANAGER}.health_poll", _health.health_poll)
    monkeypatch.setattr(f"{_MANAGER}.warmup", _health.warmup)
    loop = asyncio.get_running_loop()
    clock = loop.time
    elapsed = 0
    probes, posts, guards = [], [], []
    protected = case in {"protected", "trip", "stale", "foreign"}

    async def advance(delay):
        nonlocal elapsed
        assert 0 < delay <= 15
        elapsed += delay

    async def observe(name, **kwargs):
        nonlocal elapsed
        if case == "overrun" and posts:
            elapsed += 74
        if not agent.commands:
            return _observation(PresenceState.ABSENT, name=name)
        if case == "progress_exit" and posts:
            return _observation(PresenceState.ABSENT, name=name)
        replaced = (case == "before" and probes) or (case == "after" and posts)
        result = _observation(PresenceState.ALIVE, name=name, instance_id=ID_B if replaced else ID_A)
        result.artifact_id = "sha256:" + "c"*64
        return result

    manager = _manager(store, observe=observe)
    health = manager.config.runtimes.heavy.health_defaults
    health.backoff_sec = [5, 15]
    health.timeout_sec = 73 if case in ("override", "overrun") else 1200
    warming = asyncio.Event()
    reads = []
    if case == "progress_exit":
        import hashlib
        import json as wire

        from os_organism.EC.router.core import _startup

        manager._evidence.return_value[1]._startup = True

        async def pull(url, raw, window):
            await warming.wait()
            reads.append((wire.loads(raw)["owner"], manager.get_status()["activity"]))
            return _startup.Snapshot(binding=hashlib.sha256(raw.encode()).hexdigest(), sequence=1,
                                     started="2026-12-30T01:01:01Z", age=None, events=[], lost=False,
                                     warning=False, exited=True, fatal=False)

        monkeypatch.setattr(_startup, "pull", pull)
    if protected:
        manager._evidence.return_value[1].occupancy = "PRODUCTIVE"
        monkeypatch.setattr(f"{_MANAGER}.v2.check_composed", lambda *_: True)

        async def evidence(url, path, **kwargs):
            assert path == "/runtime/v2/trial/guard"
            guards.append(len(posts))
            return dict(fresh=not (posts and case == "stale"), guard=dict(
                instance_id=ID_A, operation="a"*32, phase="guarded", samples=3, poll_seconds=1,
                candidate_session_id=("e" if case == "foreign" else "c")*64,
                candidate_bundle_id=profile_revision(store.get_instance(PROFILE)),
                sampled_ms=10, updated_ms=10, started_ms=1, intervention="none",
                trigger="pressure" if posts and case == "trip" else None,
                tripped_ms=None, intervention_ms=None))

        monkeypatch.setattr(_cold, "agent_get", evidence)
        if case == "trip":
            async def tick(delay):
                await warming.wait()

            monkeypatch.setattr(asyncio, "sleep", tick)
    else:
        monkeypatch.setattr(loop, "time", lambda: clock() + elapsed)
        monkeypatch.setattr(asyncio, "sleep", advance)

    async def get(url):
        if url.endswith("/health"):
            probes.append(elapsed)
            pending = case == "override" or (case == "late" and elapsed < 921)
            return MagicMock(status_code=503 if pending else 200)
        assert url.endswith("/v1/models")
        response = MagicMock(status_code=200)
        response.json.return_value = {"data": [{"id": "other" if case == "wrong" else PROFILE}]}
        return response

    async def post(url, json):
        nonlocal elapsed
        assert json["model"] == PROFILE
        posts.append(elapsed)
        if case in ("trip", "progress_exit"):
            warming.set()
            await asyncio.Event().wait()
        if case == "connect" and len(posts) == 1:
            raise _health.httpx2.ConnectError("not sent")
        if case == "lost":
            raise _health.httpx2.ReadTimeout("uncertain")
        response = MagicMock(status_code=200)
        response.json.return_value = dict(model="wrong" if case == "response" else PROFILE,
                                          choices=[dict(message=dict(content="ok"))])
        return response

    client = MagicMock()
    client.__aenter__.return_value = client
    client.get, client.post = get, post
    monkeypatch.setattr(_health.httpx2, "AsyncClient", lambda **kw: client)
    try:
        result = await manager.load_profile(PROFILE)
        assert len(agent.commands) == 1
        assert result["ok"] == (case in {"immediate", "late", "connect", "protected"}), result
        assert len(posts) == (0 if case in {"before", "override", "wrong", "foreign"}
                              else 2 if case == "connect" else 1)
        if case == "progress_exit":
            assert "exited" in result["reason"] and manager._progress is None
            assert len(reads) == 1 and reads[0][0]["instance"] == ID_A and "Warmup" in reads[0][1]
        if case != "foreign":
            assert probes[0] == 0
        if case == "late":
            assert len(probes) > 60 and 921 <= elapsed < 1200
        if case in {"override", "overrun"}:
            assert 72 < elapsed <= 74 and "deadline" in result["reason"]
        if protected:
            assert guards and (case == "foreign" or guards[-1] == 1)
    finally:
        store.close()
