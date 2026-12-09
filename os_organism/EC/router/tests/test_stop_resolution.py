from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx2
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
from os_organism.EC.router.core._reconciler import ReconcileAction, RowReconcileResult
from os_organism.EC.router.core.runtime_manager import RuntimeManager
from os_organism.EC.router.dtos.ui import HeavyStopResponse

from ._inventory_seam import deployed_reader, generatable

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router")

_MANAGER = "os_organism.EC.router.core.runtime_manager"
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _observation(presence, *, name="vllm_real", instance_id=None, diagnostic=None):
    return RuntimeObservation(
        workload_name=name, presence=presence, instance_id=instance_id,
        readiness=ReadinessState.INDETERMINATE,
        physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
        observed_at="2026-09-04T12:00:00+00:00",
    )


def _observer(*presences, instance_id=None, diagnostic=None, seen=None):
    """Answers each presence in turn; the last one repeats."""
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
    """rows: list of (profile_id, status, extra_kwargs)."""
    db = tmp_path / "stop.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    for profile_id, status, extra in rows:
        fields = dict(
            runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
            device="spark", last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
            endpoint="http://127.0.0.1:8001",
            health_url="http://127.0.0.1:8001/health",
            container_name="vllm_real",
            start_script="vllm_real_start.sh", stop_script="vllm_stop.sh",
            context_ui_max=32768,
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
    from os_organism.config.models import RuntimeHealthDefaults, RuntimeTargetConfig
    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(1,), timeout_sec=60),
    )
    return config


def _manager(store, *, observe=None, lifecycle=None, read_inventory=None):
    return RuntimeManager(
        config=_config(), agent_url="http://agent:8000",
        registry_store=store,
        lifecycle_store=lifecycle if lifecycle is not None
        else RuntimeLifecycleStore(store),
        observe=observe if observe is not None
        else _observer(PresenceState.ABSENT),
        # ALWAYS injected: the start path reads the device inventory, and a
        # manager without this seam would open a socket from a unit test.
        read_inventory=(
            read_inventory if read_inventory is not None
            else deployed_reader(store)
        ),
    )


def _attach(manager, profile_id="vllm-real", instance_id=ID_A):
    manager.reconcile_control([
        RowReconcileResult(
            runtime_profile_id=profile_id, persisted_status="RUNNING",
            presence=PresenceState.ALIVE, instance_id=instance_id,
            action=ReconcileAction.NO_WRITE_ALIVE,
        )
    ])
    assert manager.get_control_state() is ControlState.CONTROLLED
    return manager


def _patch_script(monkeypatch, *, returncode=0, raises=None, seen=None,
                  result=None, timeouts=None):
    async def fake(agent_url, path, json_data, timeout=10.0):
        if seen is not None:
            seen.append(json_data)
        if timeouts is not None:
            timeouts.append(timeout)
        if raises is not None:
            raise raises
        if result is not None:
            return dict(result)
        return {"returncode": returncode, "stdout": "", "stderr": ""}
    monkeypatch.setattr(f"{_MANAGER}.agent_post", fake)


def _raising_observer(exc):
    async def observe(workload_name, *, timeout=10.0):
        raise exc
    return observe


# ---------------------------------------------------------------------------
# M1 — canonical target resolution
# ---------------------------------------------------------------------------

class TestStopTargetResolution:

    def test_attached_profile_wins(self, tmp_path):
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(PresenceState.ALIVE,
                                                      instance_id=ID_A)))
        try:
            assert m.resolve_stop_target().id == "vllm-real"
        finally:
            store.close()

    @pytest.mark.parametrize(
        "status",
        ["RUNNING", "LOADING"],
        ids=[
            "single_persisted_running_row_when_nothing_attached",
            "single_persisted_loading_row_is_a_target",
        ],
    )
    def test_single_persisted_running_row_when_nothing_attached(
        self, tmp_path, status
    ):
        """A crashed load left LOADING; that row still names a container that
        may be running."""
        store = _store(tmp_path, [("vllm-real", status, {})])
        m = _manager(store)
        try:
            assert m.get_attached_profile_id() is None
            assert m.resolve_stop_target().id == "vllm-real"
        finally:
            store.close()

    @pytest.mark.parametrize(
        "rows",
        [
            [("vllm-real", "OFF", {})],
            [("vllm-real", "ERROR", {})],
            [],
            # The exclusive-slot assumption is already broken; guessing
            # between them would be worse than refusing.
            [
                ("vllm-a", "RUNNING", {"container_name": "ctr_a"}),
                ("vllm-b", "RUNNING", {"container_name": "ctr_b"}),
            ],
            [("ollama-x", "RUNNING", {"runtime": "ollama", "endpoint": ""})],
            [("vllm-real", "RUNNING", {"context_ui_max": None})],
        ],
        ids=[
            "OFF",
            "ERROR",
            "no_target_on_empty_registry",
            "no_target_when_two_rows_claim_to_run",
            "ollama_rows_are_not_stop_targets",
            "unprojectable_row_yields_no_target",
        ],
    )
    def test_no_target_when_no_row_claims_to_run(self, tmp_path, rows):
        store = _store(tmp_path, rows)
        m = _manager(store)
        try:
            assert m.resolve_stop_target() is None
        finally:
            store.close()

    def test_target_is_never_derived_from_observation(self, tmp_path):
        """A live runtime with no persisted row must not become a target: a
        stop acts on what this system is responsible for, not on whatever a
        probe answers."""
        seen = []
        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        m = _manager(store, observe=_observer(PresenceState.ALIVE,
                                              instance_id=ID_A, seen=seen))
        try:
            assert m.resolve_stop_target() is None
            assert seen == []          # resolution never observed anything
        finally:
            store.close()

    async def test_a_status_read_logs_no_stop_target_line(self, tmp_path, caplog):
        """The status poll asks `can_stop` every few seconds; "no target" is
        the idle answer there. A real stop still says it."""
        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        m = _manager(store)
        try:
            with caplog.at_level("DEBUG", logger=_MANAGER):
                status = m.get_status()
            assert status["can_stop"] is False
            assert "No canonical stop target" not in caplog.text

            caplog.clear()
            with caplog.at_level("INFO", logger=_MANAGER):
                await m.stop()
            assert "No canonical stop target" in caplog.text
        finally:
            store.close()

    def test_registry_read_failure_yields_no_target(self, tmp_path):
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store)
        try:
            m._registry_store = MagicMock()
            m._registry_store.list_instances.side_effect = RuntimeError("locked")
            assert m.resolve_stop_target() is None
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M3 — stop with no target
# ---------------------------------------------------------------------------

class TestStopWithoutTarget:

    async def test_no_agent_call_and_ok_false(self, tmp_path, monkeypatch):
        seen = []
        _patch_script(monkeypatch, seen=seen)
        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        m = _manager(store)
        try:
            result = await m.stop()
            assert result["ok"] is False
            assert result["was_running"] is False
            assert "no canonical Heavy stop target" in result["reason"]
            assert seen == []                       # no script executed
        finally:
            store.close()

    async def test_no_state_change(self, tmp_path, monkeypatch):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        m = _manager(store)
        try:
            before = (m._state, m.get_control_state(), m.get_readiness())
            await m.stop()
            assert (m._state, m.get_control_state(), m.get_readiness()) == before
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
            store.close()

    async def test_api_answers_409_with_the_reason(self):
        """The silent 200/ok:true no-op is gone: a stop that did nothing must
        not report success."""
        manager = MagicMock()
        manager.stop = AsyncMock(return_value={
            "ok": False, "was_running": False, "was_cancelled": False,
            "reason": "no canonical Heavy stop target: nothing is attached",
        })
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.stop_profile()
            assert excinfo.value.status_code == 409
            assert "no canonical Heavy stop target" in excinfo.value.detail
        finally:
            heavy_module.set_runtime_manager(None)

    @pytest.mark.parametrize(
        "reason",
        [None, "stop could not be confirmed"],
        ids=[
            "api_answers_200_when_a_stop_ran",
            "api_publishes_the_reason_on_an_unverified_stop",
        ],
    )
    async def test_api_answers_200_when_a_stop_ran(self, reason):
        """An unremarkable verified stop has nothing to add; an
        ok-but-unverified stop publishes its `reason`, because an operator must
        be told rather than left to infer from `ok: true`."""
        manager = MagicMock()
        manager.stop = AsyncMock(return_value={
            "ok": True, "was_running": True, "was_cancelled": False,
            "reason": reason,
        })
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.stop_profile()
            assert response.ok is True
            assert response.was_running is True
            assert response.was_cancelled is False
            assert response.reason == reason
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_reason_is_on_the_published_dto_and_defaults_to_none(self):
        """Additive and optional: `reason` is published, but an older producer
        that omits it still constructs."""
        assert "reason" in HeavyStopResponse.model_fields
        assert not HeavyStopResponse.model_fields["reason"].is_required()
        bare = HeavyStopResponse(ok=True, was_running=True, was_cancelled=False)
        assert bare.reason is None


# ---------------------------------------------------------------------------
# M2 — verified stop against a real store
# ---------------------------------------------------------------------------

class TestVerifiedStop:

    async def test_absent_after_stop_writes_off_and_clears(self, tmp_path, monkeypatch):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            result = await m.stop()

            assert result["ok"] is True
            assert result["was_running"] is True
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert m.get_attached_profile_id() is None
            assert m.get_instance_id() is None
            assert m._state is HeavyState.STOPPED
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()

    @pytest.mark.parametrize(
        ("presences", "diagnostic", "reason_fragment"),
        [
            ((PresenceState.ALIVE,), None, "still alive"),
            (
                (PresenceState.ALIVE, PresenceState.INDETERMINATE),
                "agent unreachable",
                "could not be verified",
            ),
        ],
        ids=[
            "still_alive_writes_no_off_and_is_unresolved",
            "indeterminate_writes_no_off",
        ],
    )
    async def test_still_alive_writes_no_off_and_is_unresolved(
        self, tmp_path, monkeypatch, presences, diagnostic, reason_fragment
    ):
        """The script exited but the runtime is still serving, or the agent is
        unreachable. Reporting OFF here is exactly how a row starts lying."""
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            *presences, instance_id=ID_A, diagnostic=diagnostic)))
        try:
            result = await m.stop()

            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert reason_fragment in result["reason"]
            assert m.get_attached_profile_id() is None
        finally:
            store.close()

    @pytest.mark.parametrize(
        "script",
        [{"returncode": 1}, {"raises": httpx2.ConnectError("refused")}],
        ids=[
            "stop_script_failure_still_verifies_by_observation",
            "agent_error_does_not_abort_the_stop",
        ],
    )
    async def test_stop_script_failure_still_verifies_by_observation(
        self, tmp_path, monkeypatch, script
    ):
        """A non-zero script, or an agent error, that nevertheless left the
        container gone is a success; the verdict comes from the observation,
        not the exit code."""
        _patch_script(monkeypatch, **script)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            result = await m.stop()
            assert result["ok"] is True
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
            store.close()

    @pytest.mark.parametrize(
        "script_result,make_observer,expected",
        [
            pytest.param(
                {"returncode": -1, "timed_out": True, "stdout": "", "stderr": ""},
                lambda: _observer(PresenceState.ALIVE, PresenceState.ALIVE, instance_id=ID_A),
                {"status": "RUNNING", "control": ControlState.UNRESOLVED,
                 "reason": "still alive"},
                id="timed-out-still-alive-is-uncertain",
            ),
            pytest.param(
                {"returncode": -1, "timed_out": True, "stdout": "", "stderr": ""},
                lambda: _raising_observer(httpx2.ReadTimeout("observation timed out")),
                {"status": "RUNNING", "control": ControlState.UNRESOLVED,
                 "reason": "observation timed out"},
                id="timed-out-observation-error-is-uncertain",
            ),
            pytest.param(
                {"returncode": -1, "timed_out": True, "stdout": "", "stderr": ""},
                lambda: _observer(PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A),
                {"status": "OFF", "control": ControlState.CONTROLLED, "reason": None},
                id="timed-out-verified-absent-is-off",
            ),
            pytest.param(
                {"returncode": 0, "stdout": "", "stderr": ""},
                lambda: _observer(PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A),
                {"status": "OFF", "control": ControlState.CONTROLLED, "reason": None},
                id="field-absent-unchanged",
            ),
        ],
    )
    async def test_an_agent_script_timeout_is_settled_by_observation(
        self, tmp_path, monkeypatch, script_result, make_observer, expected
    ):
        """The Agent giving up on the stop script proves nothing either way: OFF
        is written only on a verified ABSENT, and anything else reaches the
        Workbench as the stop DTO's reason."""
        from os_organism.EC.router.core.runtime_manager import AGENT_SCRIPT_TIMEOUT_SEC

        timeouts: list[float] = []
        _patch_script(monkeypatch, result=script_result, timeouts=timeouts)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=make_observer()))
        heavy_module.set_runtime_manager(m)
        try:
            response = await heavy_module.stop_profile()

            assert store.get_instance("vllm-real").runtime_status == expected["status"]
            assert m.get_control_state() is expected["control"]
            assert response.ok is True
            if expected["reason"] is None:
                assert response.reason is None
            else:
                assert expected["reason"] in response.reason
            assert timeouts == [AGENT_SCRIPT_TIMEOUT_SEC]
        finally:
            heavy_module.set_runtime_manager(None)
            store.close()

    async def test_stop_script_receives_the_persisted_facts(
        self, tmp_path, monkeypatch
    ):
        seen = []
        _patch_script(monkeypatch, seen=seen)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            await m.stop()
            assert seen == [{"script": "vllm_stop.sh", "argv": ["vllm_real"]}]
        finally:
            store.close()

    async def test_stop_works_without_any_in_memory_profile(
        self, tmp_path, monkeypatch
    ):
        """The headline capability: after a Router restart nothing is attached,
        and the stop must still act on the persisted row."""
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            assert m.get_attached_profile_id() is None

            result = await m.stop()

            assert result["ok"] is True
            assert result["was_running"] is False   # nothing was attached
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()

    async def test_write_failure_is_unresolved_without_an_off(
        self, tmp_path, monkeypatch
    ):
        class _Failing:
            def __init__(self, store):
                self._real = RuntimeLifecycleStore(store)

            def mark_alive_runtime_running(self, pid):
                return self._real.mark_alive_runtime_running(pid)

            def mark_dead_runtime_off(self, pid):
                raise ValueError("db locked")

        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, lifecycle=_Failing(store), observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            result = await m.stop()
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert "WRITE_FAILED" in result["reason"]
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M2 — incarnation mismatch
# ---------------------------------------------------------------------------

class TestIncarnationMismatch:

    async def test_replacement_is_not_treated_as_the_attached_child(
        self, tmp_path, monkeypatch
    ):
        """Same name, different incarnation: the attach memory is dropped
        before anything is stopped."""
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_B)))

        # The mismatch is handled BEFORE the script runs, so the script call is
        # where the intermediate state is observable. Afterwards a successful
        # verified stop legitimately supersedes it with CONTROLLED.
        midflight = {}

        async def fake(agent_url, path, json_data, timeout=10.0):
            midflight["diagnostic"] = m._control_diagnostic
            midflight["control_state"] = m.get_control_state()
            midflight["attached"] = m.get_attached_profile_id()
            midflight["instance_id"] = m.get_instance_id()
            return {"returncode": 0, "stdout": "", "stderr": ""}

        monkeypatch.setattr(f"{_MANAGER}.agent_post", fake)
        try:
            result = await m.stop()

            # The replacement was refused as "our" child before anything ran.
            assert ID_A in midflight["diagnostic"]
            assert ID_B in midflight["diagnostic"]
            assert "replaced" in midflight["diagnostic"]
            assert midflight["control_state"] is ControlState.UNRESOLVED
            assert midflight["attached"] is None
            assert midflight["instance_id"] is None

            # ...and the stop still proceeded against the persisted row.
            assert result["ok"] is True
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
            store.close()

    async def test_matching_incarnation_proceeds_without_a_diagnostic(
        self, tmp_path, monkeypatch
    ):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            await m.stop()
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m._control_diagnostic is None
        finally:
            store.close()

    async def test_no_identity_check_when_nothing_is_attached(
        self, tmp_path, monkeypatch
    ):
        """Nothing attached means no incarnation to compare against; the stop
        goes straight to the script."""
        seen = []
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT, seen=seen))
        try:
            await m.stop()
            # One post-stop observation, plus the reconciler's own.
            assert len(seen) == 2
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M4 — regressions
# ---------------------------------------------------------------------------

class TestUnchangedBehaviour:

    async def test_pre_start_cleanup_still_stops_a_different_profile(
        self, tmp_path, monkeypatch
    ):
        """_pre_start_cleanup calls _stop_internal INSIDE the held lock; the
        reworked internal must still not acquire it (asyncio.Lock is not
        reentrant, so a regression here would deadlock)."""
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            async with m._operation_lock:
                await asyncio.wait_for(
                    m._pre_start_cleanup("some-other-profile"), timeout=5.0
                )
            assert m.get_attached_profile_id() is None
        finally:
            store.close()

    async def test_stop_internal_does_not_acquire_the_lock(self, tmp_path, monkeypatch):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            async with m._operation_lock:
                result = await asyncio.wait_for(m._stop_internal(), timeout=5.0)
            assert result["ok"] is True
        finally:
            store.close()

    async def test_cancellation_semantics_unchanged(self, tmp_path, monkeypatch):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            async def slow():
                await asyncio.sleep(0.05)

            task = asyncio.create_task(slow())
            m.set_active_task(task)

            result = await m.stop(cancel=True)

            assert result["was_cancelled"] is True
            assert m._cancel_requested is False   # reset by the verified stop
        finally:
            store.close()

    async def test_no_cancel_flag_when_nothing_is_running(self, tmp_path, monkeypatch):
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store, observe=_observer(PresenceState.ABSENT))
        try:
            result = await m.stop(cancel=True)
            assert result["was_cancelled"] is False
        finally:
            store.close()

    async def test_stop_result_keys(self, tmp_path):
        """The published shape gains `reason` only on the manager side."""
        store = _store(tmp_path, [])
        m = _manager(store)
        try:
            result = await m.stop()
            assert set(result) == {"ok", "was_running", "was_cancelled", "reason"}
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M2 — structural: exactly one OFF path
# ---------------------------------------------------------------------------

class TestSingleOffPath:

    MODULE = Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"

    def _fn(self, name):
        tree = ast.parse(self.MODULE.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) \
                    and node.name == name:
                return node
        raise AssertionError(f"{name} not found")

    def test_no_off_literal_survives_on_the_stop_path(self):
        """A stop may only demote a row through the sanctioned reconciler."""
        for name in ("_stop_internal", "_confirm_stopped", "_stop_unverified",
                     "_stop_unresolved", "_run_stop_script"):
            fn = self._fn(name)
            for node in ast.walk(fn):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "_registry_write_status"
                ):
                    raise AssertionError(f"{name} writes status directly")

    def test_only_the_reconciler_demotes(self):
        """The stop path reaches OFF exclusively via reconcile_heavy_scope."""
        names = {
            node.func.id for node in ast.walk(self._fn("_confirm_stopped"))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        }
        assert "reconcile_heavy_scope" in names

    def test_mark_dead_runtime_off_is_not_called_directly(self):
        """The AP-2A write-surface guard pins this to the reconciler; the stop
        path must not become a second caller."""
        source = self.MODULE.read_text(encoding="utf-8")
        assert "mark_dead_runtime_off" not in source


# ---------------------------------------------------------------------------
# BL-143 AP-X WO-14a addendum — Stop stays offerable while a load is in flight
# ---------------------------------------------------------------------------

class TestStopIsOfferableDuringALoad:
    """PL finding, 2026-09-05.

    `stop(cancel=True)` has always cancelled an in-flight load — WO-7a M4 kept
    that path intact — but since WO-7b `can_stop()` answered False for the
    whole of STARTING/CHECKING/WARMING. A UI that renders the flag faithfully,
    which is the entire point of publishing it, therefore greyed Stop out until
    the load reached READY. Before BL-143 an operator could abandon a wrong
    load immediately; with a 900 s warmup budget that became a long wait to get
    an existing capability back.
    """

    @staticmethod
    def _wire_launch(monkeypatch, *, health):
        """A resolve that validates and an agent that accepts the script."""
        payload = {
            "validated": True,
            "warnings": [],
            "effective_launch": {
                "preview": {
                    "profile_id": "vllm-real",
                    "runtime": "vllm",
                    "effective": {
                        "container_name": "vllm_real",
                        "max_context": 32768,
                    },
                },
                "exec": {
                    "script_name": "vllm_real_start.sh", "argv": ["0.85"],
                },
            },
        }
        monkeypatch.setattr(
            f"{_MANAGER}._resolve_via_agent",
            AsyncMock(return_value=AgentResolveResult(ok=True, payload=payload)),
        )

        async def _agent_post(agent_url, path, json_data, timeout=10.0):
            return {"returncode": 0, "stdout": "", "stderr": ""}

        monkeypatch.setattr(f"{_MANAGER}.agent_post", _agent_post)
        monkeypatch.setattr(f"{_MANAGER}.health_poll", health)

    async def _start_load(self, manager, monkeypatch, health):
        """Drive the real load protocol: try_begin_load -> task -> register."""
        self._wire_launch(monkeypatch, health=health)
        assert manager.try_begin_load("vllm-real") is True
        task = asyncio.create_task(manager.load_profile("vllm-real"))
        manager.set_active_task(task)
        return task

    async def test_can_stop_is_true_while_a_load_is_checking(
        self, tmp_path, monkeypatch
    ):
        """The truth-table row this finding adds: mid-load, stop is the CANCEL
        affordance and must be offered; start and refresh stay refused."""
        in_checking = asyncio.Event()
        release = asyncio.Event()

        async def health(**kwargs):
            in_checking.set()
            await release.wait()
            return "CANCELLED", 0, 0

        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        task = await self._start_load(manager, monkeypatch, health)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)

            assert manager._state is HeavyState.CHECKING
            assert manager.is_operation_in_progress() is True

            assert manager.can_stop() is True, "Stop must stay offerable mid-load"
            assert manager.can_start() is False
            assert manager.can_refresh() is False
        finally:
            release.set()
            manager._cancel_requested = True
            await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_a_refresh_in_flight_still_refuses_stop(self, tmp_path):
        """The discriminating twin. A refresh claims `_active_task` too, but
        there is nothing to cancel — a stop that waited for it would only be
        the idle stop one moment later, so the flag must not be a blanket
        "any operation in flight means cancellable"."""
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        manager = _manager(store, observe=_observer(PresenceState.ALIVE,
                                                    instance_id=ID_A))
        try:
            # Idle with a resolvable target: the baseline is True.
            assert manager.can_stop() is True

            # Now simulate a refresh holding the operation slot. Its lifecycle
            # state is never one of the load states.
            busy = MagicMock()
            busy.done.return_value = False
            manager._active_task = busy
            manager._state = HeavyState.READY

            assert manager.is_operation_in_progress() is True
            assert manager.can_stop() is False
            assert manager.can_refresh() is False
        finally:
            manager._active_task = None
            store.close()

    @pytest.mark.parametrize("state", [
        HeavyState.STARTING, HeavyState.CHECKING, HeavyState.WARMING,
    ])
    def test_every_load_state_offers_the_cancel(self, tmp_path, state):
        store = _store(tmp_path, [("vllm-real", "LOADING", {})])
        manager = _manager(store)
        try:
            busy = MagicMock()
            busy.done.return_value = False
            manager._active_task = busy
            manager._state = state
            assert manager.can_stop() is True, state
        finally:
            manager._active_task = None
            store.close()

    async def test_stop_mid_load_cancels_and_converges_the_row(
        self, tmp_path, monkeypatch
    ):
        """End to end on the real store: the load is cancelled, the row it had
        already written LOADING is converged to OFF through the reconciler —
        never left as a stale LOADING claim — and the scope ends resolved with
        Start offerable again."""
        in_checking = asyncio.Event()

        async def health(*, cancel_fn, **kwargs):
            in_checking.set()
            # Honour the real contract: poll until the manager says cancel.
            for _ in range(200):
                if cancel_fn():
                    return "CANCELLED", 1, 1
                await asyncio.sleep(0.01)
            return "READY", 1, 1

        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        task = await self._start_load(manager, monkeypatch, health)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)

            # The load has claimed the row.
            assert store.get_instance("vllm-real").runtime_status == "LOADING"
            assert manager.can_stop() is True

            result = await asyncio.wait_for(manager.stop(cancel=True), timeout=15)

            assert result["was_cancelled"] is True
            assert task.done()

            # The verified sequence ran and the projection converged.
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert manager._state is HeavyState.STOPPED
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() is None

            # And the operator can start again.
            assert manager.can_start() is True
        finally:
            manager._cancel_requested = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_a_fully_succeeded_cancel_is_reported_as_success(
        self, tmp_path, monkeypatch
    ):
        """BL-143 AP-X addendum 2 (PL ruling). Formerly pinned the opposite.

        The cancelled load cleans up after itself, so `stop()`'s own second
        `_stop_internal()` pass legitimately finds nothing left and used to
        report ok=False — a 409 for a request whose intent had succeeded
        completely. It is now re-read as the success it was, and only when
        every fact agrees: a load really was cancelled, the scope is
        CONTROLLED (verified, not merely quiet), nothing is attached and the
        lifecycle state is STOPPED.
        """
        in_checking = asyncio.Event()

        async def health(*, cancel_fn, **kwargs):
            in_checking.set()
            for _ in range(300):
                if cancel_fn():
                    return "CANCELLED", 1, 1
                await asyncio.sleep(0.01)
            return "READY", 1, 1

        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        task = await self._start_load(manager, monkeypatch, health)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)
            assert store.get_instance("vllm-real").runtime_status == "LOADING"

            result = await asyncio.wait_for(manager.stop(cancel=True), timeout=15)

            assert result["ok"] is True
            assert result["was_cancelled"] is True
            assert result["reason"] == RuntimeManager.CANCELLED_AND_CONVERGED_REASON

            # The facts the success claim rests on.
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert manager._state is HeavyState.STOPPED
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager.get_attached_profile_id() is None
            assert manager.can_start() is True
        finally:
            manager._cancel_requested = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_an_idle_targetless_stop_is_still_refused(self, tmp_path):
        """The discriminating twin. Nothing was cancelled and nothing was
        achieved, so the refusal stands — the re-read must not become a blanket
        "a stop that found nothing is a success"."""
        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        try:
            result = await manager.stop(cancel=True)

            assert result["ok"] is False
            assert result["was_cancelled"] is False
            assert "no canonical Heavy stop target" in result["reason"]
        finally:
            store.close()

    async def test_an_unverified_cleanup_is_not_reported_as_success(
        self, tmp_path, monkeypatch
    ):
        """The clause that makes the re-read safe. If the cancelled load's
        cleanup could NOT verify, the scope is UNRESOLVED — the Router has lost
        track rather than confirmed absence — and that must never read as a
        completed stop."""
        in_checking = asyncio.Event()

        async def health(*, cancel_fn, **kwargs):
            in_checking.set()
            for _ in range(300):
                if cancel_fn():
                    return "CANCELLED", 1, 1
                await asyncio.sleep(0.01)
            return "READY", 1, 1

        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        task = await self._start_load(manager, monkeypatch, health)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)

            # The stop path runs, but the scope ends UNRESOLVED.
            outcome = {"ok": False, "was_running": False, "reason": "no target"}
            manager._control_state = ControlState.UNRESOLVED
            settled = manager._settle_cancelled_stop(outcome, True)

            assert settled["ok"] is False
            assert settled["reason"] == "no target"
        finally:
            manager._cancel_requested = True
            manager._control_state = ControlState.CONTROLLED
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()

    async def test_the_api_answers_200_for_a_mid_load_stop(
        self, tmp_path, monkeypatch
    ):
        """End of the chain: what the operator's workbench actually receives.

        This is the finding in its original form — press Stop mid-load,
        everything works, and the UI showed a red 409.
        """
        in_checking = asyncio.Event()

        async def health(*, cancel_fn, **kwargs):
            in_checking.set()
            for _ in range(300):
                if cancel_fn():
                    return "CANCELLED", 1, 1
                await asyncio.sleep(0.01)
            return "READY", 1, 1

        store = _store(tmp_path, [("vllm-real", "OFF", {})])
        manager = _manager(store, observe=_observer(PresenceState.ABSENT))
        manager._control_state = ControlState.CONTROLLED
        task = await self._start_load(manager, monkeypatch, health)
        heavy_module.set_runtime_manager(manager)
        try:
            await asyncio.wait_for(in_checking.wait(), timeout=5)

            response = await heavy_module.stop_profile()

            assert isinstance(response, HeavyStopResponse)
            assert response.ok is True
            assert response.was_cancelled is True
            assert response.reason == RuntimeManager.CANCELLED_AND_CONVERGED_REASON

            status = manager.get_status()
            assert status["state"] == HeavyState.STOPPED.value
            assert status["control_state"] == ControlState.CONTROLLED.value
            assert status["can_start"] is True
        finally:
            heavy_module.set_runtime_manager(None)
            manager._cancel_requested = True
            if not task.done():
                await asyncio.wait_for(task, timeout=10)
            store.close()


# BL-168 AP-2b-2 -- a manager without an injected store opens `RegistryStore()`
# per read; a refusal keeps today's control flow (no target) and the warning
# names its code. Same scratch DB in every leg; the marker is a scratch file.

_MARKER_NAME = "gepetto-productive-state-root.json"
_MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'


@pytest.mark.parametrize("leg", ["unmarked", "marked", "missing"])
def test_stop_target_resolution_names_a_registry_refusal(tmp_path, monkeypatch, caplog, leg):
    import sys

    db = tmp_path / "stop.db"
    if leg != "missing":
        _store(tmp_path, [("p-run", "RUNNING", {})]).close()
    if leg == "marked":
        (tmp_path / _MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    monkeypatch.setattr(sys.modules[RegistryStore.__module__], "_DEFAULT_DB_PATH", db)
    mgr = RuntimeManager(
        config=_config(), agent_url="http://agent:8000",
        registry_store=None, lifecycle_store=MagicMock(),
        observe=_observer(PresenceState.ABSENT),
        read_inventory=MagicMock(),
    )

    target = mgr.resolve_stop_target()

    if leg == "unmarked":  # non-vacuity: the same DB resolves its RUNNING row
        assert target is not None and target.id == "p-run"
        assert "could not read the Registry" not in caplog.text
        return
    assert target is None
    code = "NOT_PRODUCTION_ROOT" if leg == "marked" else "REGISTRY_MISSING"
    assert "Stop target resolution could not read the Registry" in caplog.text
    assert f": {code}: registry {db}" in caplog.text
    assert db.exists() is (leg == "marked")  # a missing registry stays missing
