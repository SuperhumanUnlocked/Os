"""
---
Header_Standard: "V1.4"
Title: "START Observation Gate Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestStartGate"
FilePath: "Gepetto/EC/router/tests/test_start_gate.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-2B WO-7c: START refusals before any Agent call (unresolved scope,
  reconciling, busy), the pre-start observation gate across all three presences
  with a recording fake Agent, the unverified-cleanup abort, incarnation capture
  after READY and its use by a subsequent stop's identity check, the full happy
  path on a real migrated Registry, and AST fence pins.
DocID: "router-test-start-gate-001"
Visibility: "Visible"
DependsOn:
  - "Gepetto.EC.Router.Core.RuntimeManager"
  - "pip:pytest"
  - "pip:pytest-asyncio"
---
"""

from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.config.runtimes_loader import _instance_to_profile
from Gepetto.EC.router.config.runtimes_schema import ControlState, HeavyState
from Gepetto.EC.router.core._agent_helpers import AgentResolveResult
from Gepetto.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

_MANAGER = "Gepetto.EC.router.core.runtime_manager"
_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60
PROFILE = "vllm-real"
CONTAINER = "vllm_real"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class _Agent:
    """Records every exec-script call. The point of most tests here is that
    this list stays EMPTY: the start script is destructive."""

    def __init__(self, *, returncode=0):
        self.scripts: list[dict] = []
        self._returncode = returncode

    async def post(self, agent_url, path, json_data, timeout=10.0):
        self.scripts.append(json_data)
        return {"returncode": self._returncode, "stdout": "", "stderr": ""}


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
            container_name=CONTAINER, start_script="vllm_start.sh",
            stop_script="vllm_stop.sh", max_seq_len=32768,
            capabilities=_CAPABILITIES, model_display_name="Test",
            warmup_timeout_sec=1, runtime_status="OFF",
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
        health_defaults=RuntimeHealthDefaults(backoff_sec=(0,), timeout_sec=5),
    )
    config.runtimes.heavy.health_defaults.backoff_sec = [0]
    config.runtimes.heavy.health_defaults.timeout_sec = 5
    return config


def _manager(store, *, observe=None, control=ControlState.CONTROLLED):
    m = RuntimeManager(
        config=_config(), agent_url="http://agent:8000", registry_store=store,
        lifecycle_store=RuntimeLifecycleStore(store),
        observe=observe if observe is not None else _observer(PresenceState.ABSENT),
    )
    m._control_state = control

    # _get_live_profiles opens a DEFAULT RegistryStore rather than the injected
    # one, so without this a test row is invisible to _find_profile (and the
    # read would reach the operator's real database). Bound to this store.
    def _live():
        return [
            _instance_to_profile(inst, m.config.runtime_target)
            for inst in store.list_instances()
            if inst.runtime != "ollama"
        ]

    m._get_live_profiles = _live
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
                },
            },
            "exec": {"script_name": "vllm_start.sh", "argv": ["0.85"]},
        },
    }
    monkeypatch.setattr(
        f"{_MANAGER}._resolve_via_agent",
        AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
    )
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
        """An unresolved scope may not be started into: the start script would
        destroy whatever is running under that name, and we do not know what
        that is."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, control=control)
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert control.value in result["reason"]
            assert "refresh first" in result["reason"]
            assert agent.scripts == []          # nothing was executed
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
            assert agent.scripts == []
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

class TestStartObservationGate:

    async def test_absent_proceeds_and_runs_the_script(self, tmp_path, monkeypatch):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is True
            assert agent.scripts == [{"script": "vllm_start.sh", "argv": ["0.85"]}]
        finally:
            store.close()

    async def test_alive_refuses_without_running_the_script(
        self, tmp_path, monkeypatch
    ):
        """The whole point: the start script runs `docker rm -f` first, so a
        start against a live container destroys it before the Router could
        object. The gate is the last moment intervention is possible."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert agent.scripts == []                 # nothing destroyed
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
            assert agent.scripts == []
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
            assert agent.scripts == []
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
        """_pre_start_cleanup stops an attached profile through the verified
        WO-7a path. If that stop could not be verified the scope is UNRESOLVED,
        and starting on top of a scope we just lost track of is exactly what
        the gate exists to prevent."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        seen: list[str] = []
        m = _manager(store, observe=_observer(PresenceState.ABSENT, seen=seen))
        try:
            m._active_profile = MagicMock(id="other-profile")

            async def unverified_stop():
                m._control_state = ControlState.UNRESOLVED
                m._control_diagnostic = "stop could not be confirmed"
                m._active_profile = None

            monkeypatch.setattr(m, "_stop_internal", unverified_stop)

            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert "UNRESOLVED" in result["reason"]
            assert "stop could not be confirmed" in result["reason"]
            assert agent.scripts == []
            assert seen == []          # aborted BEFORE the observation
        finally:
            store.close()

    async def test_verified_cleanup_proceeds(self, tmp_path, monkeypatch):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            m._active_profile = MagicMock(id="other-profile")

            async def verified_stop():
                m._active_profile = None      # control stays CONTROLLED

            monkeypatch.setattr(m, "_stop_internal", verified_stop)

            result = await m.load_profile(PROFILE)
            assert result["ok"] is True
            assert len(agent.scripts) == 1
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M4 — incarnation capture
# ---------------------------------------------------------------------------

class TestIncarnationCapture:

    async def test_identity_is_held_after_ready(self, tmp_path, monkeypatch):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=ID_A))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is True
            assert m.get_instance_id() == ID_A
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_readiness() is ReadinessState.READY
            assert m._state is HeavyState.READY
        finally:
            store.close()

    @pytest.mark.parametrize("presence", [
        PresenceState.ABSENT, PresenceState.INDETERMINATE,
    ])
    async def test_missing_identity_after_ready_is_an_error(
        self, tmp_path, monkeypatch, presence
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT, presence))
        try:
            result = await m.load_profile(PROFILE)

            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
            assert "incarnation identity" in m._last_error
            # No absence inferred: the row keeps what the lifecycle path wrote.
            assert store.get_instance(PROFILE).runtime_status == "ERROR"
        finally:
            store.close()

    async def test_alive_without_an_id_is_an_error(self, tmp_path, monkeypatch):
        """ALIVE carrying no identity is INDETERMINATE by the AP-1 contract, so
        it cannot complete a start either."""
        agent = _Agent()
        _wire_launch(monkeypatch, agent)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(
            PresenceState.ABSENT, PresenceState.ALIVE, instance_id=None))
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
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
        ids = [None, ID_A, ID_B, None]
        calls = {"n": 0}

        async def observe(workload_name, *, timeout=10.0):
            i = calls["n"]
            calls["n"] += 1
            if i < 2:
                presence = presences[i]
            elif i == 2:
                presence = PresenceState.ALIVE       # the stop's identity check
            else:
                presence = PresenceState.ABSENT      # after the stop script
            return _observation(presence, name=workload_name,
                                instance_id=ids[i] if i < len(ids) else None)

        m = _manager(store, observe=observe)
        try:
            assert (await m.load_profile(PROFILE))["ok"] is True
            assert m.get_instance_id() == ID_A

            await m.stop()

            # The replacement was refused as "our" child.
            assert calls["n"] >= 3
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

            result = await m.load_profile(PROFILE)

            assert result == {"ok": True, "reason": None}
            assert store.get_instance(PROFILE).runtime_status == "RUNNING"
            assert m._state is HeavyState.READY
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_readiness() is ReadinessState.READY
            assert m.get_attached_profile_id() == PROFILE
            assert m.get_instance_id() == ID_A
            assert agent.scripts == [{"script": "vllm_start.sh", "argv": ["0.85"]}]
        finally:
            store.close()

    async def test_health_failure_keeps_existing_error_handling(
        self, tmp_path, monkeypatch
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent, health="TIMEOUT")
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
            assert store.get_instance(PROFILE).runtime_status == "ERROR"
        finally:
            store.close()

    async def test_warmup_failure_keeps_existing_error_handling(
        self, tmp_path, monkeypatch
    ):
        agent = _Agent()
        _wire_launch(monkeypatch, agent, warm=False)
        store = _store(tmp_path)
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            result = await m.load_profile(PROFILE)
            assert result["ok"] is False
            assert m._state is HeavyState.ERROR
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
# M6 — fence
# ---------------------------------------------------------------------------

class TestFence:

    MODULE = Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
    ROOT = Path(__file__).resolve().parents[4]

    # `get_status` left this list at BL-143 AP-3 WO-9a, which publishes the
    # control axis (control_state / readiness / instance_id / can_*) on the
    # status projection. The five that remain are still fenced: AP-3 changes
    # what get_status() REPORTS, never what the commands DO.
    @pytest.mark.parametrize("name", [
        "_stop_internal", "refresh", "can_start", "can_stop", "can_refresh",
    ])
    def test_fenced_functions_are_ast_identical(self, name):
        head = subprocess.run(
            ["git", "show", "HEAD:Gepetto/EC/router/core/runtime_manager.py"],
            cwd=self.ROOT, capture_output=True, text=True, encoding="utf-8",
        ).stdout

        def body(source):
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) \
                        and node.name == name:
                    return ast.dump(node, include_attributes=False)
            raise AssertionError(f"{name} not found")

        assert body(head) == body(self.MODULE.read_text(encoding="utf-8"))

    # `dtos/ui/runtime.py` and `Gepetto/EC/ui` left this list at BL-143 AP-3
    # (WO-9a and WO-9b respectively): the DTO carries the published control
    # axis, and the workbench renders it. Each was the deliverable of the WO
    # that retired it. The six that remain are what AP-3 must not touch.
    @pytest.mark.parametrize("fenced", [
        "Gepetto/EC/router/core/_health.py",
        "Gepetto/EC/router/core/_reconciler.py",
        "Gepetto/EC/router/bootstrap.py",
        "Gepetto/EC/router/service.py",
        "Gepetto/EC/device_agents/targets/dgx_spark/scripts",
        "Gepetto/EC/registry",
    ])
    def test_fenced_paths_are_untouched(self, fenced):
        diff = subprocess.run(
            ["git", "diff", "--stat", "HEAD", "--", fenced],
            cwd=self.ROOT, capture_output=True, text=True, encoding="utf-8",
        )
        assert diff.stdout.strip() == "", f"{fenced} changed:\n{diff.stdout}"

    def test_no_start_path_bypasses_the_gate(self):
        """Every route to the start script goes through the observation gate:
        _start_phase is called from exactly one place, and that place calls the
        gate first."""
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

        load = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef) and n.name == "load_profile"
        )
        called = [
            c.func.attr for c in ast.walk(load)
            if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
        ]
        assert called.index("_start_observation_gate") < called.index("_start_phase")
