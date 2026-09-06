"""
---
Header_Standard: "V1.4"
Title: "Refresh and Command Availability Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestRefreshAndAvailability"
FilePath: "Gepetto/EC/router/tests/test_refresh_and_availability.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-2B WO-7b: refresh against a real migrated Registry (UNRESOLVED ->
  CONTROLLED, CONTROLLED -> UNRESOLVED, readiness re-evaluation, busy refusal,
  never RECONCILING, never raises), the /api/heavy/refresh 200/409 contract, the
  can_start/can_stop/can_refresh truth table, and structural pins that refresh
  spawns no background work and leaves the fenced functions byte-identical.
DocID: "router-test-refresh-availability-001"
Visibility: "Visible"
DependsOn:
  - "Gepetto.EC.Router.Core.RuntimeManager"
  - "pip:pytest"
  - "pip:pytest-asyncio"
---
"""

from __future__ import annotations

import ast
import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.api import heavy as heavy_module
from Gepetto.EC.router.config.runtimes_schema import ControlState, HeavyState
from Gepetto.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from Gepetto.EC.router.core.runtime_manager import RefreshOutcome, RuntimeManager

_MANAGER = "Gepetto.EC.router.core.runtime_manager"
_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})
ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _observer(mapping, *, default=PresenceState.INDETERMINATE, seen=None):
    """mapping: container_name -> (presence, instance_id)."""
    async def observe(workload_name, *, timeout=10.0):
        if seen is not None:
            seen.append(workload_name)
        presence, instance_id = mapping.get(workload_name, (default, None))
        return RuntimeObservation(
            workload_name=workload_name, presence=presence,
            instance_id=instance_id if presence is PresenceState.ALIVE else None,
            readiness=ReadinessState.INDETERMINATE,
            physical_evidence=PhysicalEvidence(diagnostic="observed"),
            observed_at="2026-09-04T12:00:00+00:00",
        )
    return observe


def _store(tmp_path, rows):
    db = tmp_path / "refresh.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    for profile_id, status, extra in rows:
        fields = dict(
            runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
            device="spark", last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
            endpoint="http://127.0.0.1:8001",
            health_url="http://127.0.0.1:8001/health",
            container_name=f"ctr_{profile_id}", start_script="s.sh",
            stop_script="x.sh", max_seq_len=32768, context_ui_max=32768,
            capabilities=_CAPABILITIES,
            model_display_name="Test", warmup_timeout_sec=1,
            runtime_status="OFF",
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


def _manager(store, *, observe=None, lifecycle=None):
    return RuntimeManager(
        config=_config(), agent_url="http://agent:8000", registry_store=store,
        lifecycle_store=lifecycle if lifecycle is not None
        else RuntimeLifecycleStore(store),
        observe=observe if observe is not None else _observer({}),
    )


def _patch_readiness(monkeypatch, health="READY", warm=True, record=None):
    async def fake_health(**kwargs):
        if record is not None:
            record.append("health")
        # health_poll's real contract: (verdict, attempted, max_attempts).
        return health, 1, 1

    async def fake_warmup(**kwargs):
        if record is not None:
            record.append("warmup")
        return warm

    monkeypatch.setattr(f"{_MANAGER}.health_poll", fake_health)
    monkeypatch.setattr(f"{_MANAGER}.warmup", fake_warmup)


def _busy_task():
    task = MagicMock()
    task.done.return_value = False
    return task


# ---------------------------------------------------------------------------
# M1 — refresh against a real store
# ---------------------------------------------------------------------------

class TestRefreshOutcomes:

    async def test_unresolved_becomes_controlled_with_an_attach(
        self, tmp_path, monkeypatch
    ):
        """The recovery case: an earlier pass could not settle the scope; a
        refresh observes again, converges the absent rows and attaches the one
        live runtime."""
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [
            ("vllm-live", "RUNNING", {}),
            ("vllm-gone", "RUNNING", {}),
        ])
        m = _manager(store, observe=_observer({
            "ctr_vllm-live": (PresenceState.ALIVE, ID_A),
            "ctr_vllm-gone": (PresenceState.ABSENT, None),
        }))
        try:
            m._control_state = ControlState.UNRESOLVED
            m._control_diagnostic = "an earlier pass gave up"

            outcome = await m.refresh()

            assert outcome.ok is True
            assert outcome.control_state == "CONTROLLED"
            assert outcome.attached_profile_id == "vllm-live"
            assert outcome.instance_id == ID_A
            assert store.get_instance("vllm-gone").runtime_status == "OFF"
            assert store.get_instance("vllm-live").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()

    async def test_all_absent_becomes_controlled_without_an_attach(
        self, tmp_path, monkeypatch
    ):
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("vllm-gone", "RUNNING", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-gone": (PresenceState.ABSENT, None),
        }))
        try:
            outcome = await m.refresh()
            assert outcome.control_state == "CONTROLLED"
            assert outcome.attached_profile_id is None
            assert store.get_instance("vllm-gone").runtime_status == "OFF"
            assert m._state is HeavyState.STOPPED
        finally:
            store.close()

    async def test_controlled_becomes_unresolved_on_a_new_indeterminate(
        self, tmp_path, monkeypatch
    ):
        """A refresh may make things worse — honestly. An agent that has gone
        unreachable means the scope is no longer known."""
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("vllm-live", "RUNNING", {})])
        observations = {"ctr_vllm-live": (PresenceState.ALIVE, ID_A)}
        m = _manager(store, observe=_observer(observations))
        try:
            first = await m.refresh()
            assert first.control_state == "CONTROLLED"
            assert m.get_attached_profile_id() == "vllm-live"

            observations["ctr_vllm-live"] = (PresenceState.INDETERMINATE, None)
            second = await m.refresh()

            assert second.control_state == "UNRESOLVED"
            assert second.attached_profile_id is None
            assert second.instance_id is None
            # No demotion inferred from uncertainty.
            assert store.get_instance("vllm-live").runtime_status == "RUNNING"
        finally:
            store.close()

    async def test_two_live_rows_are_unresolved(self, tmp_path, monkeypatch):
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [
            ("vllm-a", "RUNNING", {}), ("vllm-b", "RUNNING", {}),
        ])
        m = _manager(store, observe=_observer({
            "ctr_vllm-a": (PresenceState.ALIVE, ID_A),
            "ctr_vllm-b": (PresenceState.ALIVE, ID_B),
        }))
        try:
            outcome = await m.refresh()
            assert outcome.control_state == "UNRESOLVED"
            assert outcome.attached_profile_id is None
        finally:
            store.close()

    async def test_readiness_is_evaluated_after_an_attach(
        self, tmp_path, monkeypatch
    ):
        calls = []
        _patch_readiness(monkeypatch, record=calls)
        store = _store(tmp_path, [("vllm-live", "RUNNING", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-live": (PresenceState.ALIVE, ID_A),
        }))
        try:
            outcome = await m.refresh()
            assert calls == ["health", "warmup"]
            assert outcome.readiness == "READY"
            assert m._state is HeavyState.READY
        finally:
            store.close()

    async def test_readiness_not_evaluated_without_an_attach(
        self, tmp_path, monkeypatch
    ):
        calls = []
        _patch_readiness(monkeypatch, record=calls)
        store = _store(tmp_path, [("vllm-gone", "RUNNING", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-gone": (PresenceState.ABSENT, None),
        }))
        try:
            await m.refresh()
            assert calls == []
        finally:
            store.close()

    async def test_not_ready_attach_still_ends_controlled(
        self, tmp_path, monkeypatch
    ):
        """Readiness never gates the control verdict."""
        _patch_readiness(monkeypatch, health="TIMEOUT")
        store = _store(tmp_path, [("vllm-live", "RUNNING", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-live": (PresenceState.ALIVE, ID_A),
        }))
        try:
            outcome = await m.refresh()
            assert outcome.control_state == "CONTROLLED"
            assert outcome.readiness == "NOT_READY"
            assert outcome.attached_profile_id == "vllm-live"
        finally:
            store.close()

    async def test_diagnostics_carry_one_line_per_row(self, tmp_path, monkeypatch):
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [
            ("vllm-a", "RUNNING", {}), ("vllm-b", "OFF", {}),
        ])
        m = _manager(store, observe=_observer({
            "ctr_vllm-a": (PresenceState.ABSENT, None),
            "ctr_vllm-b": (PresenceState.ABSENT, None),
        }))
        try:
            outcome = await m.refresh()
            joined = " | ".join(outcome.diagnostics)
            assert "vllm-a[WROTE_OFF]" in joined
            assert "vllm-b[NOOP_OFF]" in joined
        finally:
            store.close()

    async def test_empty_registry_ends_controlled(self, tmp_path, monkeypatch):
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [])
        m = _manager(store)
        try:
            outcome = await m.refresh()
            assert outcome.control_state == "CONTROLLED"
            assert outcome.diagnostics == ()
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M1 — totality and terminal state
# ---------------------------------------------------------------------------

class TestRefreshTotality:

    async def test_never_ends_reconciling(self, tmp_path, monkeypatch):
        """RECONCILING is transient. A refresh that left it set would turn
        'asking now' into a permanent unknown."""
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("vllm-x", "RUNNING", {})])
        for presence in (PresenceState.ALIVE, PresenceState.ABSENT,
                         PresenceState.INDETERMINATE):
            m = _manager(store, observe=_observer({
                "ctr_vllm-x": (presence, ID_A),
            }))
            outcome = await m.refresh()
            assert outcome.control_state != "RECONCILING"
            assert m.get_control_state() is not ControlState.RECONCILING
        store.close()

    async def test_registry_read_failure_is_unresolved_not_raised(self, tmp_path):
        store = _store(tmp_path, [])
        m = _manager(store)
        try:
            m._registry_store = MagicMock()
            m._registry_store.list_instances.side_effect = RuntimeError("locked")

            outcome = await m.refresh()

            assert outcome.ok is True
            assert outcome.control_state == "UNRESOLVED"
            assert "could not read the Registry" in " ".join(outcome.diagnostics)
        finally:
            store.close()

    async def test_reconciler_failure_is_unresolved_not_raised(
        self, tmp_path, monkeypatch
    ):
        async def exploding(*args, **kwargs):
            raise RuntimeError("reconciler blew up")
        monkeypatch.setattr(f"{_MANAGER}.reconcile_heavy_scope", exploding)

        store = _store(tmp_path, [("vllm-x", "RUNNING", {})])
        m = _manager(store)
        try:
            outcome = await m.refresh()
            assert outcome.control_state == "UNRESOLVED"
            assert "observation failed" in " ".join(outcome.diagnostics)
        finally:
            store.close()

    async def test_readiness_failure_does_not_break_the_refresh(
        self, tmp_path, monkeypatch
    ):
        async def exploding(**kwargs):
            raise RuntimeError("health blew up")
        monkeypatch.setattr(f"{_MANAGER}.health_poll", exploding)

        store = _store(tmp_path, [("vllm-live", "RUNNING", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-live": (PresenceState.ALIVE, ID_A),
        }))
        try:
            outcome = await m.refresh()
            assert outcome.ok is True
            assert outcome.control_state == "CONTROLLED"
            assert outcome.readiness == "INDETERMINATE"
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M1 — exclusivity
# ---------------------------------------------------------------------------

class TestRefreshExclusivity:

    async def test_refused_while_an_operation_is_in_flight(self, tmp_path):
        store = _store(tmp_path, [("vllm-x", "RUNNING", {})])
        seen = []
        m = _manager(store, observe=_observer({}, seen=seen))
        try:
            m._active_task = _busy_task()

            outcome = await m.refresh()

            assert outcome.ok is False
            assert outcome.reason == "Another operation in progress"
            assert seen == []                      # nothing observed
        finally:
            store.close()

    async def test_refusal_changes_nothing(self, tmp_path):
        store = _store(tmp_path, [("vllm-x", "RUNNING", {})])
        m = _manager(store)
        try:
            m._active_task = _busy_task()
            before = (m.get_control_state(), m.get_readiness(), m._state)

            await m.refresh()

            assert (m.get_control_state(), m.get_readiness(), m._state) == before
            assert store.get_instance("vllm-x").runtime_status == "RUNNING"
        finally:
            store.close()

    async def test_a_load_is_refused_while_a_refresh_runs(
        self, tmp_path, monkeypatch
    ):
        """Refresh registers as the active operation, so try_begin_load answers
        the same 409 a concurrent load gets."""
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("vllm-live", "RUNNING", {})])
        during = {}

        async def observe(workload_name, *, timeout=10.0):
            during["in_progress"] = manager.is_operation_in_progress()
            during["can_refresh"] = manager.can_refresh()
            monkeypatch.setattr(manager, "_find_profile",
                                lambda pid: MagicMock(id=pid))
            during["load_admitted"] = manager.try_begin_load("other")
            return RuntimeObservation(
                workload_name=workload_name, presence=PresenceState.ABSENT,
                readiness=ReadinessState.INDETERMINATE,
                physical_evidence=PhysicalEvidence(),
                observed_at="2026-09-04T12:00:00+00:00",
            )

        manager = _manager(store, observe=observe)
        try:
            await manager.refresh()
            assert during["in_progress"] is True
            assert during["load_admitted"] is False    # 409 at the API layer
            assert during["can_refresh"] is False
        finally:
            store.close()

    async def test_active_task_is_released_afterwards(self, tmp_path, monkeypatch):
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("vllm-x", "OFF", {})])
        m = _manager(store, observe=_observer({
            "ctr_vllm-x": (PresenceState.ABSENT, None),
        }))
        try:
            await m.refresh()
            assert m._active_task is None
            assert m.is_operation_in_progress() is False
        finally:
            store.close()

    async def test_active_task_is_released_even_when_the_body_fails(self, tmp_path):
        store = _store(tmp_path, [])
        m = _manager(store)
        try:
            m._registry_store = MagicMock()
            m._registry_store.list_instances.side_effect = RuntimeError("locked")
            await m.refresh()
            assert m._active_task is None
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M3 — endpoint
# ---------------------------------------------------------------------------

class TestRefreshEndpoint:

    @staticmethod
    def _manager_returning(outcome):
        manager = MagicMock()
        manager.refresh = AsyncMock(return_value=outcome)
        return manager

    async def test_200_with_the_result_shape(self):
        manager = self._manager_returning(RefreshOutcome(
            ok=True, control_state="CONTROLLED", readiness="READY",
            attached_profile_id="vllm-live", instance_id=ID_A,
            diagnostics=("vllm-live[NO_WRITE_ALIVE]",),
        ))
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.refresh_runtime_state()
            assert response.control_state == "CONTROLLED"
            assert response.readiness == "READY"
            assert response.attached_profile_id == "vllm-live"
            assert response.instance_id == ID_A
            assert response.diagnostics == ["vllm-live[NO_WRITE_ALIVE]"]
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_409_when_busy(self):
        manager = self._manager_returning(RefreshOutcome(
            ok=False, control_state="CONTROLLED", readiness="READY",
            attached_profile_id=None, instance_id=None,
            reason="Another operation in progress",
        ))
        heavy_module.set_runtime_manager(manager)
        try:
            with pytest.raises(HTTPException) as excinfo:
                await heavy_module.refresh_runtime_state()
            assert excinfo.value.status_code == 409
            assert excinfo.value.detail == "Another operation in progress"
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_transport_fields_do_not_leak_into_the_response(self):
        """`ok` and `reason` are already expressed by the status code."""
        manager = self._manager_returning(RefreshOutcome(
            ok=True, control_state="UNRESOLVED", readiness="INDETERMINATE",
            attached_profile_id=None, instance_id=None, reason="noise",
        ))
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.refresh_runtime_state()
            assert not hasattr(response, "ok")
            assert not hasattr(response, "reason")
        finally:
            heavy_module.set_runtime_manager(None)

    def test_response_model_is_a_distinct_dto_from_the_status_dto(self):
        """Both are published UI DTOs since AP-3, and they stay separate.

        `/status` carries the control axis as part of a full snapshot; this is
        the narrower reconcile receipt, and it alone carries `diagnostics`.
        """
        from Gepetto.EC.router.dtos.ui.runtime import RuntimeStatusUiDTO
        assert heavy_module.HeavyRefreshResponse is not RuntimeStatusUiDTO
        assert set(heavy_module.HeavyRefreshResponse.model_fields) == {
            "control_state", "readiness", "attached_profile_id",
            "instance_id", "diagnostics",
        }
        # The distinguishing field, stated rather than implied.
        assert "diagnostics" not in RuntimeStatusUiDTO.model_fields

    def test_response_model_is_published_from_the_ui_dto_package(self):
        """AP-3 moved it out of `api/heavy.py`: the control facts it carries are
        UI contract, and the published UI contract has one home."""
        from Gepetto.EC.router.dtos.ui import HeavyRefreshResponse as Exported
        from Gepetto.EC.router.dtos.ui import runtime as runtime_module
        import Gepetto.EC.router.dtos.ui as ui_package

        assert heavy_module.HeavyRefreshResponse is Exported
        assert Exported is runtime_module.HeavyRefreshResponse
        assert Exported.__module__ == "Gepetto.EC.router.dtos.ui.runtime"
        assert "HeavyRefreshResponse" in ui_package.__all__

    def test_control_state_description_names_every_control_state(self):
        """The field described only `CONTROLLED | UNRESOLVED` while
        `ControlState` also defines `RECONCILING` — the startup value. A UI
        written from that description would have had no case for it."""
        description = (
            heavy_module.HeavyRefreshResponse
            .model_fields["control_state"].description
        )
        for member in ControlState:
            assert member.value in description, member.value


# ---------------------------------------------------------------------------
# M4 — can_* truth table
# ---------------------------------------------------------------------------

class TestCommandAvailability:

    def _m(self, tmp_path, *, control, attached, busy, rows=None, state=None):
        store = _store(tmp_path, rows if rows is not None
                       else [("vllm-x", "OFF", {})])
        m = _manager(store)
        m._control_state = control
        if attached:
            m._active_profile = MagicMock(id="vllm-x")
            m._instance_id = ID_A
        if busy:
            m._active_task = _busy_task()
        if state is not None:
            m._state = state
        return m, store

    # can_start

    @pytest.mark.parametrize("control,attached,busy,expected", [
        (ControlState.CONTROLLED,   False, False, True),
        (ControlState.CONTROLLED,   True,  False, False),   # already attached
        (ControlState.CONTROLLED,   False, True,  False),   # busy
        (ControlState.UNRESOLVED,   False, False, False),   # scope unknown
        (ControlState.RECONCILING,  False, False, False),
    ])
    def test_can_start(self, tmp_path, control, attached, busy, expected):
        m, store = self._m(tmp_path, control=control, attached=attached, busy=busy)
        try:
            assert m.can_start() is expected
        finally:
            store.close()

    # can_stop — a target resolves in ANY control state

    @pytest.mark.parametrize("control", [
        ControlState.CONTROLLED, ControlState.UNRESOLVED, ControlState.RECONCILING,
    ])
    def test_can_stop_with_a_persisted_target(self, tmp_path, control):
        """UNRESOLVED is exactly when an operator most needs to stop something;
        refusing then would strand the runtime the Router lost track of."""
        m, store = self._m(tmp_path, control=control, attached=False, busy=False,
                           rows=[("vllm-x", "RUNNING", {})])
        try:
            assert m.can_stop() is True
        finally:
            store.close()

    @pytest.mark.parametrize("status", ["OFF", "ERROR"])
    def test_cannot_stop_without_a_target(self, tmp_path, status):
        m, store = self._m(tmp_path, control=ControlState.CONTROLLED,
                           attached=False, busy=False,
                           rows=[("vllm-x", status, {})])
        try:
            assert m.can_stop() is False
        finally:
            store.close()

    def test_cannot_stop_while_a_refresh_is_in_flight(self, tmp_path):
        """An operation holding the slot in a NON-load state is a refresh, and
        there is nothing to cancel: a stop that waited for it would only be the
        idle stop one moment later."""
        m, store = self._m(tmp_path, control=ControlState.CONTROLLED,
                           attached=False, busy=True,
                           rows=[("vllm-x", "RUNNING", {})],
                           state=HeavyState.READY)
        try:
            assert m.can_stop() is False
        finally:
            store.close()

    @pytest.mark.parametrize("state", [
        HeavyState.STARTING, HeavyState.CHECKING, HeavyState.WARMING,
    ])
    def test_can_stop_while_a_load_is_in_flight(self, tmp_path, state):
        """BL-143 AP-X addendum (PL finding). Mid-load, Stop is the CANCEL
        affordance — `stop(cancel=True)` has always cancelled an in-flight load
        — so the flag the UI renders must offer it. Since WO-7b it answered
        False for the whole of STARTING/CHECKING/WARMING, which greyed the
        button out until the load reached READY."""
        m, store = self._m(tmp_path, control=ControlState.CONTROLLED,
                           attached=False, busy=True,
                           rows=[("vllm-x", "LOADING", {})],
                           state=state)
        try:
            assert m.can_stop() is True
            # The other two are unchanged by this finding.
            assert m.can_start() is False
            assert m.can_refresh() is False
        finally:
            store.close()

    def test_can_stop_with_an_attached_profile(self, tmp_path):
        m, store = self._m(tmp_path, control=ControlState.UNRESOLVED,
                           attached=True, busy=False)
        try:
            assert m.can_stop() is True
        finally:
            store.close()

    # can_refresh

    @pytest.mark.parametrize("control,busy,expected", [
        (ControlState.CONTROLLED,  False, True),
        (ControlState.UNRESOLVED,  False, True),
        (ControlState.RECONCILING, False, False),   # one already in flight
        (ControlState.CONTROLLED,  True,  False),
        (ControlState.UNRESOLVED,  True,  False),
    ])
    def test_can_refresh(self, tmp_path, control, busy, expected):
        m, store = self._m(tmp_path, control=control, attached=False, busy=busy)
        try:
            assert m.can_refresh() is expected
        finally:
            store.close()

    # purity

    def test_can_methods_have_no_side_effects(self, tmp_path):
        m, store = self._m(tmp_path, control=ControlState.CONTROLLED,
                           attached=False, busy=False,
                           rows=[("vllm-x", "RUNNING", {})])
        try:
            before = (
                m.get_control_state(), m.get_readiness(), m._state,
                m.get_attached_profile_id(), m.get_instance_id(),
                store.get_instance("vllm-x").runtime_status,
            )
            for _ in range(3):
                m.can_start(); m.can_stop(); m.can_refresh()
            after = (
                m.get_control_state(), m.get_readiness(), m._state,
                m.get_attached_profile_id(), m.get_instance_id(),
                store.get_instance("vllm-x").runtime_status,
            )
            assert before == after
        finally:
            store.close()

    def test_can_methods_are_published_on_get_status(self, tmp_path):
        """AP-3 took the decision this pin was holding open.

        WO-7 asserted the `can_*` flags were ABSENT from the status contract,
        because surfacing them was AP-3's call. AP-3 made it: they are published,
        and the values on the projection are the predicates' own answers.
        """
        m, store = self._m(tmp_path, control=ControlState.CONTROLLED,
                           attached=False, busy=False)
        try:
            status = m.get_status()
            for field in ("can_start", "can_stop", "can_refresh"):
                assert field in status
            assert status["can_start"] == m.can_start()
            assert status["can_stop"] == m.can_stop()
            assert status["can_refresh"] == m.can_refresh()
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M5 — structural pins
#
# The two HEAD-relative pins that used to close this class (a `git diff
# --stat` over four paths and a `git show` AST compare of `_stop_internal`)
# were retired at BL-143 AP-X: they asserted what a work order did not touch,
# which is evidence about a WO rather than a property of the system, and they
# went green the moment their own change was committed. What remains is true
# of the source alone.
# ---------------------------------------------------------------------------

class TestRefreshSpawnsNoBackgroundWork:

    MODULE = Path(__file__).resolve().parents[1] / "core" / "runtime_manager.py"
    HEAVY = Path(__file__).resolve().parents[1] / "api" / "heavy.py"

    def _fn(self, path, name):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) \
                    and node.name == name:
                return node
        raise AssertionError(f"{name} not found in {path.name}")

    @pytest.mark.parametrize("name", [
        "refresh", "_refresh_locked", "_heavy_rows", "_refresh_outcome",
        "can_start", "can_stop", "can_refresh",
    ])
    def test_refresh_path_spawns_no_background_work(self, name):
        """No task, timer or watchdog: refresh happens because somebody asked."""
        banned = {"create_task", "ensure_future", "call_later", "call_soon",
                  "call_at", "run_in_executor", "Timer"}
        for node in ast.walk(self._fn(self.MODULE, name)):
            if isinstance(node, ast.Call):
                attr = getattr(node.func, "attr", None) or getattr(
                    node.func, "id", None
                )
                assert attr not in banned, f"{name} spawns background work: {attr}"

    def test_refresh_endpoint_spawns_no_background_work(self):
        banned = {"create_task", "ensure_future", "call_later", "Timer"}
        for node in ast.walk(self._fn(self.HEAVY, "refresh_runtime_state")):
            if isinstance(node, ast.Call):
                attr = getattr(node.func, "attr", None) or getattr(
                    node.func, "id", None
                )
                assert attr not in banned

    def test_no_module_level_scheduling_was_added(self):
        """The only create_task in the router's command surface remains the
        load task, which predates this WO."""
        source = self.HEAVY.read_text(encoding="utf-8")
        assert source.count("asyncio.create_task") == 1


# ---------------------------------------------------------------------------
# BL-143 AP-X — the refresh response says each thing once
# ---------------------------------------------------------------------------

class TestRefreshDiagnosticsAreNotDuplicated:
    """AP-4a S5 read a six-row refresh as six per-row lines plus a seventh
    repeating all six. The aggregate is built from the same rows by
    `_aggregate`, so carrying it in the list too was the same information
    twice — and the longer the scope, the worse it read."""

    async def test_one_entry_per_row_and_no_aggregate(self, tmp_path):
        rows = [(f"p{i}", "RUNNING", {}) for i in range(6)]
        store = _store(tmp_path, rows)
        try:
            # Every row indeterminate: the scope cannot resolve, which is the
            # state that used to append the aggregate.
            m = _manager(store, observe=_observer({}))
            outcome = await m.refresh()

            assert m.get_control_state() is ControlState.UNRESOLVED
            assert len(outcome.diagnostics) == len(rows), outcome.diagnostics

            for entry, (profile_id, _status, _extra) in zip(
                sorted(outcome.diagnostics), sorted(rows), strict=True
            ):
                assert entry.startswith(profile_id)

            # The aggregate would repeat every row id inside ONE entry.
            assert not any(
                sum(entry.count(f"p{i}") for i in range(6)) > 1
                for entry in outcome.diagnostics
            ), f"an entry repeats the whole scope: {outcome.diagnostics}"
        finally:
            store.close()

    async def test_the_aggregate_still_reaches_the_operator(self, tmp_path):
        """Dropped from the list, not lost: it is what the UNRESOLVED verdict
        is written from."""
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = _manager(store, observe=_observer({}))
            await m.refresh()

            assert m.get_control_state() is ControlState.UNRESOLVED
            assert "p1" in (m._control_diagnostic or "")
        finally:
            store.close()

    async def test_a_refresh_with_no_rows_to_report_still_says_why(self, tmp_path):
        """The early exits have no per-row results. An empty diagnostics list
        would tell the operator nothing, so the aggregate is the fallback."""
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = _manager(store, observe=_observer({}))

            async def _explode(*a, **kw):
                raise RuntimeError("observation subsystem down")

            m._observe = _explode
            outcome = await m.refresh()

            assert m.get_control_state() is ControlState.UNRESOLVED
            assert outcome.diagnostics, "a failed refresh reported nothing"
            assert any(
                "observation" in entry for entry in outcome.diagnostics
            ), outcome.diagnostics
        finally:
            store.close()


# ---------------------------------------------------------------------------
# BL-143 AP-X — stale health progress does not outlive the attach
# ---------------------------------------------------------------------------

class TestHealthProgressIsClearedWithTheAttach:
    """AP-4a S5 served `health_checks: {attempted: 29, max: 60}` next to
    STOPPED/UNRESOLVED. Those counters are progress through ONE load's poll;
    once the attach they described is gone they do not read as history, they
    read as an operation still running."""

    @staticmethod
    def _with_progress(m):
        """A manager carrying the counters a load would have left behind."""
        m._health_attempted = 29
        m._health_max = 60
        assert m.get_status()["health_checks"] == {"attempted": 29, "max": 60}
        return m

    async def test_an_unresolved_refresh_clears_them(self, tmp_path):
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = self._with_progress(_manager(store, observe=_observer({})))
            await m.refresh()

            assert m.get_control_state() is ControlState.UNRESOLVED
            assert m.get_status()["health_checks"] is None
        finally:
            store.close()

    async def test_a_resolved_empty_scope_clears_them(self, tmp_path):
        """Nothing alive is a legitimate CONTROLLED verdict, and it clears the
        attach memory just as UNRESOLVED does."""
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = self._with_progress(_manager(
                store, observe=_observer({}, default=PresenceState.ABSENT)
            ))
            await m.refresh()

            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_attached_profile_id() is None
            assert m.get_status()["health_checks"] is None
        finally:
            store.close()

    async def test_a_verified_stop_clears_them(self, tmp_path, monkeypatch):
        # Readiness is not what this test is about, and an unreachable health
        # endpoint would otherwise spend the full 10 s budget proving it.
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = _manager(store, observe=_observer(
                {"ctr_p1": (PresenceState.ALIVE, ID_A)}
            ))
            await m.refresh()
            assert m.get_attached_profile_id() == "p1"

            self._with_progress(m)
            m._observe = _observer({}, default=PresenceState.ABSENT)

            async def _script(*a, **kw):
                return {"returncode": 0, "stdout": "", "stderr": ""}

            m._run_stop_script = _script
            result = await m.stop()

            assert result["ok"] is True
            assert m.get_attached_profile_id() is None
            assert m.get_status()["health_checks"] is None
        finally:
            store.close()

    async def test_a_kept_attach_keeps_its_progress(self, tmp_path, monkeypatch):
        """The negative twin: the counters belong to the attach, so an attach
        that SURVIVES keeps them. Clearing unconditionally would be a
        different bug wearing the same fix."""
        _patch_readiness(monkeypatch)
        store = _store(tmp_path, [("p1", "RUNNING", {})])
        try:
            m = _manager(store, observe=_observer(
                {"ctr_p1": (PresenceState.ALIVE, ID_A)}
            ))
            await m.refresh()
            assert m.get_attached_profile_id() == "p1"

            self._with_progress(m)
            assert m.get_status()["health_checks"] == {"attempted": 29, "max": 60}
        finally:
            store.close()
