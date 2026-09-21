"""
---
Header_Standard: "V1.4"
Title: "Startup Control Reconciliation Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestControlReconciliation"
FilePath: "Gepetto/EC/router/tests/test_control_reconciliation.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-2B WO-6a: the reconcile_control verdict matrix, commit-before-publish
  ordering on attach, attach from every persisted status against a real migrated
  Registry, the _set_error/_active_task fix with unchanged 409 semantics, and the
  manager-side control attributes (M6 moved to AP-3: the published UI DTO
  is deliberately untouched here).
DocID: "router-test-control-reconciliation-001"
Visibility: "Visible"
DependsOn:
  - "Gepetto.EC.Router.Core.RuntimeManager"
  - "pip:pytest"
  - "pip:pytest-asyncio"
---
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router.config.runtimes_schema import ControlState, HeavyState
from Gepetto.EC.router.core._observation import PresenceState, ReadinessState
from Gepetto.EC.router.core._reconciler import ReconcileAction, RowReconcileResult
from Gepetto.EC.router.core.runtime_manager import RuntimeManager

from ._inventory_seam import unreachable_reader

_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})

ID_A = "3f2a" + "0" * 60
ID_B = "9c71" + "1" * 60
PERSISTED_STATUSES = ["OFF", "LOADING", "RUNNING", "ERROR"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _result(profile_id, action, *, persisted="RUNNING", presence=None,
            instance_id=None, diagnostic=None):
    if presence is None:
        presence = {
            ReconcileAction.NO_WRITE_ALIVE: PresenceState.ALIVE,
            ReconcileAction.NO_WRITE_INDETERMINATE: PresenceState.INDETERMINATE,
            # Nothing was asked, so nothing was established.
            ReconcileAction.NO_WORKLOAD: PresenceState.INDETERMINATE,
        }.get(action, PresenceState.ABSENT)
    return RowReconcileResult(
        runtime_profile_id=profile_id,
        persisted_status=persisted,
        presence=presence,
        instance_id=instance_id,
        action=action,
        diagnostic=diagnostic,
    )


class _RecordingLifecycle:
    """Records the commit. Order against the publish is what the tests pin."""

    def __init__(self, *, returns=True, raise_on=None, observe=None) -> None:
        self.calls: list[str] = []
        self._returns = returns
        self._raise_on = raise_on
        self._observe = observe

    def mark_alive_runtime_running(self, runtime_profile_id: str) -> bool:
        if self._observe is not None:
            self._observe(runtime_profile_id)
        if self._raise_on is not None:
            raise self._raise_on
        self.calls.append(runtime_profile_id)
        return self._returns


def _manager(lifecycle=None, registry_store=None, config=None,
             read_inventory=None):
    return RuntimeManager(
        config=config if config is not None else MagicMock(),
        agent_url="http://agent:8000",
        registry_store=registry_store,
        lifecycle_store=lifecycle,
        # This suite's one `load_profile` call names an unknown profile and is
        # refused before the deploy gate, so the reader is never consulted.
        # Injected anyway: "it does not reach the gate today" is a fact about
        # today, and the cost of being wrong is a unit test dialling a device.
        read_inventory=(
            read_inventory if read_inventory is not None
            else unreachable_reader()
        ),
    )


def _real_store(tmp_path, *, status, profile_id="vllm-real", **row_kw):
    """A migrated DB with one Heavy row walked to `status` (test_bootstrap style)."""
    db = tmp_path / "control.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    fields = dict(
        runtime_profile_id=profile_id,
        model_id="nvidia/Test",
        runtime="vllm",
        device="spark",
        last_updated="2026-09-01T00:00:00Z",
        registered_at="2026-09-01T00:00:00Z",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/health",
        container_name="vllm_real",
        start_script="vllm_start.sh",
        stop_script="vllm_stop.sh",
        # The projection reads context_ui_max since BL-050 AP-2.
        context_ui_max=32768,
        # All four flags: CapabilitiesConfig requires every known one, so "{}"
        # would fail projection before the contract under test is reached.
        capabilities=_CAPABILITIES,
        model_display_name="Test Model",
        runtime_status="OFF",
    )
    fields.update(row_kw)
    store.add_instance(RuntimeInstance(**fields))
    for step in {
        "OFF": (), "LOADING": ("LOADING",),
        "RUNNING": ("LOADING", "RUNNING"), "ERROR": ("LOADING", "ERROR"),
    }[status]:
        store.update_status(profile_id, step)
    assert store.get_instance(profile_id).runtime_status == status
    return store


def _real_config():
    """Config carrying a real runtime_target so _instance_to_profile can project."""
    from Gepetto.config.models import RuntimeHealthDefaults, RuntimeTargetConfig
    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(1, 1), timeout_sec=60),
    )
    return config


# ---------------------------------------------------------------------------
# Initial state
# ---------------------------------------------------------------------------

class TestInitialControlState:

    def test_manager_starts_reconciling(self):
        """Startup begins not knowing. Anything else would be a claim made
        before a single runtime was observed."""
        m = _manager()
        assert m.get_control_state() is ControlState.RECONCILING
        assert m.get_readiness() is ReadinessState.INDETERMINATE
        assert m.get_instance_id() is None

    def test_control_state_is_not_derived_from_active_task(self):
        """_active_task answers 'is this process busy', not 'do I know what I
        control'. Setting one must not move the other."""
        m = _manager()
        m._active_task = MagicMock(done=lambda: False)
        assert m.get_control_state() is ControlState.RECONCILING
        m._active_task = None
        assert m.get_control_state() is ControlState.RECONCILING


# ---------------------------------------------------------------------------
# Verdict matrix
# ---------------------------------------------------------------------------

class TestVerdictMatrix:

    # --- resolved, nothing alive ---

    @pytest.mark.parametrize("action", [
        ReconcileAction.NOOP_OFF, ReconcileAction.WROTE_OFF,
    ])
    def test_all_conclusively_absent_is_controlled_and_stopped(self, action):
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle)
        state = m.reconcile_control([
            _result("p1", action), _result("p2", action),
        ])
        assert state is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED
        assert m._active_profile is None
        assert m.get_instance_id() is None
        assert lifecycle.calls == []

    def test_mixed_absent_actions_are_still_controlled(self):
        m = _manager(_RecordingLifecycle())
        state = m.reconcile_control([
            _result("p1", ReconcileAction.NOOP_OFF),
            _result("p2", ReconcileAction.WROTE_OFF),
        ])
        assert state is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED

    def test_empty_scope_is_controlled(self):
        """No rows is a conclusive answer: nothing is alive."""
        m = _manager(_RecordingLifecycle())
        assert m.reconcile_control([]) is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED

    def test_none_results_is_controlled(self):
        m = _manager(_RecordingLifecycle())
        assert m.reconcile_control(None) is ControlState.CONTROLLED

    # --- BL-152 AP-7: the row that does not vote --------------------------

    def test_a_no_workload_row_does_not_unresolve_the_scope(self):
        """ONE staged `add-instance` row used to refuse the Start of every
        other profile. It names nothing observable and is persisted OFF, so it
        is not evidence about the slot in either direction."""
        m = _manager(_RecordingLifecycle())
        state = m.reconcile_control([
            _result("p1", ReconcileAction.NOOP_OFF),
            _result("p2", ReconcileAction.NOOP_OFF),
            _result("staged", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
        ])
        assert state is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED
        assert m.can_start() is True

    def test_a_no_workload_row_stays_out_of_the_diagnostic(self):
        """It did not prevent resolution, so naming it as a blocker would send
        the operator after a row that is not the problem. There is no
        diagnostic at all here: the scope resolved."""
        m = _manager(_RecordingLifecycle())
        m.reconcile_control([
            _result("p1", ReconcileAction.NOOP_OFF),
            _result("staged", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
        ])
        assert m._control_diagnostic is None

    def test_a_scope_of_only_no_workload_rows_is_controlled(self):
        """For the reason an empty scope is: every row that could have been
        running was accounted for, and none of them could."""
        m = _manager(_RecordingLifecycle())
        state = m.reconcile_control([
            _result("s1", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
            _result("s2", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
        ])
        assert state is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED

    def test_a_no_workload_row_does_not_mask_a_real_blocker(self):
        """Non-voting means it adds nothing, not that it cancels anything: a
        genuinely inconclusive row beside it still unresolves the scope, and
        the diagnostic names that row alone."""
        m = _manager(_RecordingLifecycle())
        state = m.reconcile_control([
            _result("staged", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
            _result("p1", ReconcileAction.NO_WRITE_INDETERMINATE,
                    diagnostic="agent unreachable"),
        ])
        assert state is ControlState.UNRESOLVED
        assert "p1" in m._control_diagnostic
        assert "staged" not in m._control_diagnostic

    def test_a_no_workload_row_does_not_block_an_attach(self, tmp_path):
        """The single-live-row attach still happens beside two of them."""
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("s1", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
                _result("s2", ReconcileAction.NO_WORKLOAD, persisted="OFF"),
            ])
            assert state is ControlState.CONTROLLED
            assert m._state is HeavyState.RUNNING
            assert m._active_profile.id == "vllm-real"
            assert lifecycle.calls == ["vllm-real"]
        finally:
            store.close()

    # --- resolved, exactly one alive ---

    def test_one_alive_rest_absent_attaches(self, tmp_path):
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
                _result("other", ReconcileAction.NOOP_OFF),
            ])
            assert state is ControlState.CONTROLLED
            assert m._state is HeavyState.RUNNING
            assert m._active_profile.id == "vllm-real"
            assert m.get_instance_id() == ID_A
            assert lifecycle.calls == ["vllm-real"]
        finally:
            store.close()

    # --- unresolved ---

    @pytest.mark.parametrize("action", [
        ReconcileAction.NO_WRITE_INDETERMINATE, ReconcileAction.WRITE_FAILED,
    ])
    def test_any_inconclusive_row_leaves_the_whole_scope_unresolved(self, action):
        """Control is scope-global: one unknown row means the Router does not
        know the scope, even if every other row answered."""
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle)
        state = m.reconcile_control([
            _result("p1", ReconcileAction.NOOP_OFF),
            _result("p2", action, diagnostic="agent unreachable"),
        ])
        assert state is ControlState.UNRESOLVED
        assert m._active_profile is None
        assert m.get_instance_id() is None
        assert lifecycle.calls == []
        assert "p2" in m._control_diagnostic
        assert "agent unreachable" in m._control_diagnostic

    @pytest.mark.parametrize("action", [
        ReconcileAction.NO_WRITE_INDETERMINATE, ReconcileAction.WRITE_FAILED,
    ])
    def test_inconclusive_beats_a_live_row(self, action, tmp_path):
        """An attach is not allowed while any row is unknown: the unknown row
        could be a second live runtime in an exclusive scope."""
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
                _result("p2", action),
            ])
            assert state is ControlState.UNRESOLVED
            assert m._active_profile is None
            assert lifecycle.calls == []
        finally:
            store.close()

    def test_two_alive_rows_are_unresolved(self):
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle)
        state = m.reconcile_control([
            _result("p1", ReconcileAction.NO_WRITE_ALIVE, instance_id=ID_A),
            _result("p2", ReconcileAction.NO_WRITE_ALIVE, instance_id=ID_B),
        ])
        assert state is ControlState.UNRESOLVED
        assert "more than one live runtime" in m._control_diagnostic
        assert "p1" in m._control_diagnostic and "p2" in m._control_diagnostic
        assert lifecycle.calls == []

    def test_unresolved_aggregates_every_offending_row(self):
        m = _manager(_RecordingLifecycle())
        m.reconcile_control([
            _result("p1", ReconcileAction.NO_WRITE_INDETERMINATE, diagnostic="d1"),
            _result("p2", ReconcileAction.WRITE_FAILED, diagnostic="d2"),
        ])
        diag = m._control_diagnostic
        for token in ("p1", "p2", "d1", "d2"):
            assert token in diag

    def test_unresolved_leaves_readiness_indeterminate(self):
        m = _manager(_RecordingLifecycle())
        m.reconcile_control([
            _result("p1", ReconcileAction.NO_WRITE_INDETERMINATE),
        ])
        assert m.get_readiness() is ReadinessState.INDETERMINATE


# ---------------------------------------------------------------------------
# Commit before publish
# ---------------------------------------------------------------------------

class TestCommitBeforePublish:

    def test_publish_happens_only_after_the_commit_returns(self, tmp_path):
        """Ordering pinned from inside the commit: at the moment the lifecycle
        write runs, nothing may be published yet. The reverse order would leave
        this process serving a profile the Registry never agreed to."""
        store = _real_store(tmp_path, status="RUNNING")
        seen = {}

        def during_commit(_profile_id):
            seen["active_profile"] = manager._active_profile
            seen["instance_id"] = manager._instance_id
            seen["control_state"] = manager.get_control_state()
            seen["heavy_state"] = manager._state

        lifecycle = _RecordingLifecycle(observe=during_commit)
        manager = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            manager.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            # Observed mid-commit: nothing published.
            assert seen["active_profile"] is None
            assert seen["instance_id"] is None
            assert seen["control_state"] is ControlState.RECONCILING
            assert seen["heavy_state"] is HeavyState.STOPPED
            # After: everything published.
            assert manager._active_profile.id == "vllm-real"
            assert manager.get_instance_id() == ID_A
            assert manager.get_control_state() is ControlState.CONTROLLED
            assert manager._state is HeavyState.RUNNING
        finally:
            store.close()

    def test_commit_raising_publishes_nothing(self, tmp_path):
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle(raise_on=ValueError("endpoint is empty"))
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert m._active_profile is None
            assert m.get_instance_id() is None
            assert m._state is HeavyState.STOPPED
            assert "endpoint is empty" in m._control_diagnostic
        finally:
            store.close()

    def test_commit_returning_false_publishes_nothing(self, tmp_path):
        """Row vanished between observation and write."""
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle(returns=False)
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert m._active_profile is None
        finally:
            store.close()

    def test_missing_lifecycle_writer_refuses_to_publish(self, tmp_path):
        """No writer means no commit; publishing anyway would assert a Registry
        agreement that was never obtained."""
        store = _real_store(tmp_path, status="RUNNING")
        m = _manager(None, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert m._active_profile is None
            assert "no lifecycle writer" in m._control_diagnostic
        finally:
            store.close()

    def test_unprojectable_row_is_unresolved_without_committing(self, tmp_path):
        """context_ui_max is required by the projection; a row that cannot become
        a ProfileConfig must not be written to RUNNING either."""
        store = _real_store(tmp_path, status="RUNNING", context_ui_max=None)
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert lifecycle.calls == []       # projection precedes the commit
            assert m._active_profile is None
        finally:
            store.close()

    def test_absent_row_is_unresolved(self, tmp_path):
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = _RecordingLifecycle()
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("not-in-registry", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert lifecycle.calls == []
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Attach against a real migrated Registry, from every persisted status
# ---------------------------------------------------------------------------

class TestAttachAgainstRealStore:

    @pytest.mark.parametrize("status", PERSISTED_STATUSES)
    def test_attach_converges_the_row_to_running(self, tmp_path, status):
        """The D5b contract carries every persisted status forward, so attach
        works from all four — including ERROR, a stale projection of a past
        failure."""
        store = _real_store(tmp_path, status=status)
        lifecycle = RuntimeLifecycleStore(store)
        m = _manager(lifecycle, registry_store=store, config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        persisted=status, instance_id=ID_A),
            ])
            assert state is ControlState.CONTROLLED
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m._state is HeavyState.RUNNING
            assert m._active_profile.id == "vllm-real"
            assert m.get_instance_id() == ID_A
        finally:
            store.close()

    def test_attached_runtime_is_not_claimed_ready(self, tmp_path):
        """RUNNING is re-acquisition, not readiness: this process ran no health
        poll and no warmup for that incarnation."""
        store = _real_store(tmp_path, status="RUNNING")
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert m._state is HeavyState.RUNNING
            assert m._state is not HeavyState.READY
            assert m.get_readiness() is ReadinessState.INDETERMINATE
        finally:
            store.close()

    def test_empty_endpoint_row_cannot_be_attached(self, tmp_path):
        """The store's RUNNING endpoint invariant refuses it; the manager must
        surface that as UNRESOLVED and leave the row where it was."""
        store = _real_store(tmp_path, status="ERROR", endpoint="")
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        persisted="ERROR", instance_id=ID_A),
            ])
            assert state is ControlState.UNRESOLVED
            assert store.get_instance("vllm-real").runtime_status == "ERROR"
            assert m._active_profile is None
        finally:
            store.close()

    def test_attach_projects_only_its_own_row(self, tmp_path):
        """A malformed UNRELATED row must not block a valid attach — unlike
        _get_live_profiles, which is all-or-nothing across every row."""
        store = _real_store(tmp_path, status="RUNNING")
        store.add_instance(RuntimeInstance(
            runtime_profile_id="broken", model_id="m", runtime="vllm",
            device="spark", last_updated="2026-09-01T00:00:00Z",
            registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
            endpoint="http://127.0.0.1:8002", container_name="broken_ctr",
            context_ui_max=None, capabilities=_CAPABILITIES, runtime_status="OFF",
        ))
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            state = m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
                _result("broken", ReconcileAction.NOOP_OFF, persisted="OFF"),
            ])
            assert state is ControlState.CONTROLLED
            assert m._active_profile.id == "vllm-real"
        finally:
            store.close()


# ---------------------------------------------------------------------------
# M5: _set_error no longer clears a task that is still running
# ---------------------------------------------------------------------------

class TestActiveTaskLifecycle:

    def test_set_error_does_not_clear_the_active_task(self):
        """Clearing it early published 'no operation running' while the
        coroutine was still executing, so a second load was admitted and then
        blocked on the lock instead of being refused."""
        m = _manager()
        task = MagicMock()
        task.done.return_value = False
        m._active_task = task

        m._set_error("boom")

        assert m._active_task is task
        assert m.is_operation_in_progress() is True

    def test_set_error_still_sets_error_state_and_message(self):
        m = _manager()
        m._set_error("x" * 300)
        assert m._state is HeavyState.ERROR
        assert len(m._last_error) == 200
        assert m._activity is None

    def test_try_begin_load_still_refuses_while_a_task_runs(self, monkeypatch):
        """409 semantics unchanged: a live task refuses, a finished one admits."""
        m = _manager()
        monkeypatch.setattr(m, "_find_profile", lambda pid: MagicMock(id=pid))

        running = MagicMock()
        running.done.return_value = False
        m._active_task = running
        assert m.try_begin_load("p1") is False

        finished = MagicMock()
        finished.done.return_value = True
        m._active_task = finished
        assert m.try_begin_load("p1") is True

        m._active_task = None
        assert m.try_begin_load("p1") is True

    def test_try_begin_load_refuses_after_set_error_mid_task(self, monkeypatch):
        """The regression this fix closes: ERROR raised mid-load must NOT open
        the door to a second concurrent load."""
        m = _manager()
        monkeypatch.setattr(m, "_find_profile", lambda pid: MagicMock(id=pid))
        task = MagicMock()
        task.done.return_value = False
        m._active_task = task

        m._set_error("failed mid-load")

        assert m.try_begin_load("p1") is False

    def test_try_begin_load_raises_for_unknown_profile(self, monkeypatch):
        m = _manager()
        monkeypatch.setattr(m, "_find_profile", lambda pid: None)
        with pytest.raises(ValueError, match="Profile not found"):
            m.try_begin_load("nope")

    async def test_load_profile_clears_the_task_where_it_finishes(self, monkeypatch):
        """The task is cleared in load_profile's `finally` — the place it
        actually ends."""
        m = _manager()
        monkeypatch.setattr(m, "_find_profile", lambda pid: None)  # immediate _set_error
        m._active_task = MagicMock(done=lambda: False)
        await m.load_profile("nope")
        assert m._state is HeavyState.ERROR
        # _find_profile None short-circuits before the lock; the task field is
        # untouched by _set_error, which is the whole point of the fix.
        assert m._active_task is not None


# ---------------------------------------------------------------------------
# M6, completed by AP-3: control facts published ON the status projection
# ---------------------------------------------------------------------------

class TestControlFactsArePublishedOnGetStatus:
    """AP-3 completes what AP-2B deferred.

    WO-6a pinned these facts as ABSENT from get_status(), because M6 had moved
    to AP-3 and the published UI DTO was to stay untouched in that WO. Those
    negative pins are reversed here deliberately: get_status() is now the single
    producer of both axes, and the UI renders the control facts instead of
    deriving them (concept AC7/D8). The manager-side accessors below are
    unchanged — this class now asserts that the projection carries them too.
    """

    LIFECYCLE_KEYS = {
        "state", "active_profile_id", "active_runtime", "since",
        "last_error", "activity", "health_checks", "warnings",
    }
    CONTROL_KEYS = {
        "control_state", "readiness", "instance_id",
        "can_start", "can_stop", "can_refresh",
        # BL-143 AP-X: the reason behind an UNRESOLVED scope. Held on the
        # manager since AP-2B and published only on the refresh response, so
        # an operator who had not just pressed Refresh saw the state and never
        # the cause.
        "control_diagnostic",
    }
    STATUS_KEYS = LIFECYCLE_KEYS | CONTROL_KEYS

    # --- the projection boundary ---

    def test_get_status_carries_both_axes(self):
        """The lifecycle key set is preserved exactly and the control axis is
        added — additive, so no existing consumer field disappears."""
        keys = set(_manager().get_status())
        assert keys == self.STATUS_KEYS
        assert self.LIFECYCLE_KEYS <= keys

    def test_control_facts_are_present_in_get_status(self):
        """Reversal of the WO-6a negative pin, stated as such."""
        status = _manager().get_status()
        for field in self.CONTROL_KEYS:
            assert field in status, field

    def test_the_diagnostic_is_published_only_while_unresolved(self):
        """BL-143 AP-X. `control_diagnostic` answers "why is the scope
        unresolved". Carrying a reason next to CONTROLLED would be a claim
        about a doubt that no longer exists — worse than carrying none."""
        m = _manager()
        m._control_state = ControlState.UNRESOLVED
        m._control_diagnostic = "p1[NO_WRITE_INDETERMINATE]: agent unreachable"
        assert m.get_status()["control_diagnostic"] == m._control_diagnostic

        for resolved in (ControlState.CONTROLLED, ControlState.RECONCILING):
            m._control_state = resolved
            assert m.get_status()["control_diagnostic"] is None, resolved

    def test_control_facts_match_the_manager_accessors(self):
        """The projection must not be a second source of truth: every control
        value is the accessor's own answer, not a recomputation."""
        m = _manager()
        status = m.get_status()
        assert status["control_state"] == m.get_control_state().value
        assert status["readiness"] == m.get_readiness().value
        assert status["instance_id"] == m.get_instance_id()
        assert status["can_start"] == m.can_start()
        assert status["can_stop"] == m.can_stop()
        assert status["can_refresh"] == m.can_refresh()

    def test_initial_projection_reports_reconciling_and_refuses_start(self):
        """Fail-closed at startup: the scope is not yet known, so no start is
        offered — the same rule `can_start` enforces on the manager."""
        status = _manager().get_status()
        assert status["control_state"] == ControlState.RECONCILING.value
        assert status["readiness"] == ReadinessState.INDETERMINATE.value
        assert status["can_start"] is False

    def test_get_status_key_set_is_stable_after_attach(self, tmp_path):
        """Attaching changes values, never the key set."""
        store = _real_store(tmp_path, status="RUNNING")
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert set(m.get_status()) == self.STATUS_KEYS
        finally:
            store.close()

    def test_published_dto_still_accepts_the_status_verbatim(self, tmp_path):
        """The contract that must not break: get_status() still constructs the
        published DTO with no extra or missing field."""
        from Gepetto.EC.router.dtos.ui.runtime import RuntimeStatusUiDTO

        store = _real_store(tmp_path, status="RUNNING")
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            dto = RuntimeStatusUiDTO(**m.get_status())
            assert dto.state == "RUNNING"
            assert dto.active_profile_id == "vllm-real"
            assert dto.active_runtime == "vllm"
        finally:
            store.close()

    # --- the manager-side facts ---

    def test_initial_attribute_values(self):
        m = _manager()
        assert m.get_control_state() is ControlState.RECONCILING
        assert m.get_readiness() is ReadinessState.INDETERMINATE
        assert m.get_instance_id() is None

    def test_attributes_after_attach(self, tmp_path):
        store = _real_store(tmp_path, status="RUNNING")
        m = _manager(RuntimeLifecycleStore(store), registry_store=store,
                     config=_real_config())
        try:
            m.reconcile_control([
                _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE,
                        instance_id=ID_A),
            ])
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_readiness() is ReadinessState.INDETERMINATE
            assert m.get_instance_id() == ID_A
            assert m._state is HeavyState.RUNNING
            assert m._active_profile.id == "vllm-real"
        finally:
            store.close()

    def test_attributes_after_unresolved(self):
        m = _manager(_RecordingLifecycle())
        m.reconcile_control([
            _result("p1", ReconcileAction.NO_WRITE_INDETERMINATE,
                    diagnostic="agent unreachable"),
        ])
        assert m.get_control_state() is ControlState.UNRESOLVED
        assert m.get_readiness() is ReadinessState.INDETERMINATE
        assert m.get_instance_id() is None
        assert m._active_profile is None
        assert "agent unreachable" in m._control_diagnostic

    def test_attributes_after_controlled_stopped(self):
        m = _manager(_RecordingLifecycle())
        m.reconcile_control([_result("p1", ReconcileAction.NOOP_OFF)])
        assert m.get_control_state() is ControlState.CONTROLLED
        assert m.get_instance_id() is None
        assert m._state is HeavyState.STOPPED

    def test_accessors_return_typed_values_not_strings(self):
        """Enums, not their .value: a consumer wired in AP-3 should compare
        against the enum, and a string here would let a typo pass."""
        m = _manager()
        assert isinstance(m.get_control_state(), ControlState)
        assert isinstance(m.get_readiness(), ReadinessState)


# ---------------------------------------------------------------------------
# HeavyState.RUNNING
# ---------------------------------------------------------------------------

class TestHeavyStateRunning:

    def test_running_is_a_distinct_member(self):
        assert HeavyState.RUNNING.value == "RUNNING"
        assert HeavyState.RUNNING is not HeavyState.READY

    def test_legacy_members_are_unchanged(self):
        """Additive: no existing state renamed or dropped."""
        assert {
            "STOPPED", "STARTING", "CHECKING", "WARMING",
            "READY", "STOPPING", "ERROR",
        } <= {s.value for s in HeavyState}

    def test_control_state_members(self):
        assert {s.value for s in ControlState} == {
            "RECONCILING", "CONTROLLED", "UNRESOLVED",
        }
