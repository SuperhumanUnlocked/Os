"""
---
Header_Standard: "V1.4"
Title: "Canonical Stop Target and Verified Stop Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestStopResolution"
FilePath: "Gepetto/EC/router/tests/test_stop_resolution.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-2B WO-7a: canonical stop-target resolution from persisted facts,
  the verified stop sequence on a real migrated Registry (OFF only after a
  confirmed ABSENT), the incarnation-mismatch refusal, the 409 for a stop with
  no target, the _pre_start_cleanup regression, and the AST pin that
  _stop_internal contains no direct OFF write.
DocID: "router-test-stop-resolution-001"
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
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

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
from Gepetto.EC.router.core._reconciler import ReconcileAction, RowReconcileResult
from Gepetto.EC.router.core.runtime_manager import RuntimeManager
from Gepetto.EC.router.dtos.ui import HeavyStopResponse

_MANAGER = "Gepetto.EC.router.core.runtime_manager"
_CAPABILITIES = json.dumps({
    "openai_chat": True, "openai_models": True, "tools": True, "json_mode": True,
})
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
            container_name="vllm_real", start_script="s.sh", stop_script="x.sh",
            max_seq_len=32768, capabilities=_CAPABILITIES,
            model_display_name="Test", runtime_status="OFF",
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
        config=_config(), agent_url="http://agent:8000",
        registry_store=store,
        lifecycle_store=lifecycle if lifecycle is not None
        else RuntimeLifecycleStore(store),
        observe=observe if observe is not None
        else _observer(PresenceState.ABSENT),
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


def _patch_script(monkeypatch, *, returncode=0, raises=None, seen=None):
    async def fake(agent_url, path, json_data, timeout=10.0):
        if seen is not None:
            seen.append(json_data)
        if raises is not None:
            raise raises
        return {"returncode": returncode, "stdout": "", "stderr": ""}
    monkeypatch.setattr(f"{_MANAGER}.agent_post", fake)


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

    def test_single_persisted_running_row_when_nothing_attached(self, tmp_path):
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _manager(store)
        try:
            assert m.get_attached_profile_id() is None
            assert m.resolve_stop_target().id == "vllm-real"
        finally:
            store.close()

    def test_single_persisted_loading_row_is_a_target(self, tmp_path):
        """A crashed load left LOADING; that row still names a container that
        may be running."""
        store = _store(tmp_path, [("vllm-real", "LOADING", {})])
        m = _manager(store)
        try:
            assert m.resolve_stop_target().id == "vllm-real"
        finally:
            store.close()

    @pytest.mark.parametrize("status", ["OFF", "ERROR"])
    def test_no_target_when_no_row_claims_to_run(self, tmp_path, status):
        store = _store(tmp_path, [("vllm-real", status, {})])
        m = _manager(store)
        try:
            assert m.resolve_stop_target() is None
        finally:
            store.close()

    def test_no_target_on_empty_registry(self, tmp_path):
        store = _store(tmp_path, [])
        m = _manager(store)
        try:
            assert m.resolve_stop_target() is None
        finally:
            store.close()

    def test_no_target_when_two_rows_claim_to_run(self, tmp_path):
        """The exclusive-slot assumption is already broken; guessing between
        them would be worse than refusing."""
        store = _store(tmp_path, [
            ("vllm-a", "RUNNING", {"container_name": "ctr_a"}),
            ("vllm-b", "RUNNING", {"container_name": "ctr_b"}),
        ])
        m = _manager(store)
        try:
            assert m.resolve_stop_target() is None
        finally:
            store.close()

    def test_ollama_rows_are_not_stop_targets(self, tmp_path):
        store = _store(tmp_path, [
            ("ollama-x", "RUNNING", {"runtime": "ollama", "endpoint": ""}),
        ])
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

    def test_unprojectable_row_yields_no_target(self, tmp_path):
        store = _store(tmp_path, [("vllm-real", "RUNNING", {"max_seq_len": None})])
        m = _manager(store)
        try:
            assert m.resolve_stop_target() is None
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

    async def test_api_answers_200_when_a_stop_ran(self):
        manager = MagicMock()
        manager.stop = AsyncMock(return_value={
            "ok": True, "was_running": True, "was_cancelled": False,
            "reason": None,
        })
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.stop_profile()
            assert response.ok is True
            assert response.was_running is True
            assert response.was_cancelled is False
            # An unremarkable verified stop has nothing to add.
            assert response.reason is None
        finally:
            heavy_module.set_runtime_manager(None)

    async def test_api_publishes_the_reason_on_an_unverified_stop(self):
        """Reversal of the WO-7 pin, by AP-3.

        `reason` used to stay manager-side because the published DTO was not
        that WO's to change. It is now on the contract: an ok-but-unverified
        stop is exactly the outcome an operator must be told about rather than
        left to infer from `ok: true`.
        """
        manager = MagicMock()
        manager.stop = AsyncMock(return_value={
            "ok": True, "was_running": True, "was_cancelled": False,
            "reason": "stop could not be confirmed",
        })
        heavy_module.set_runtime_manager(manager)
        try:
            response = await heavy_module.stop_profile()
            assert response.ok is True
            assert response.reason == "stop could not be confirmed"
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

    async def test_still_alive_writes_no_off_and_is_unresolved(
        self, tmp_path, monkeypatch
    ):
        """The script exited but the runtime is still serving. Reporting OFF
        here is exactly how a row starts lying."""
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, instance_id=ID_A)))
        try:
            result = await m.stop()

            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert "still alive" in result["reason"]
            assert m.get_attached_profile_id() is None
        finally:
            store.close()

    async def test_indeterminate_writes_no_off(self, tmp_path, monkeypatch):
        """An unreachable agent must never be read as a successful stop."""
        _patch_script(monkeypatch)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.INDETERMINATE,
            instance_id=ID_A, diagnostic="agent unreachable")))
        try:
            result = await m.stop()

            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert "could not be verified" in result["reason"]
        finally:
            store.close()

    async def test_stop_script_failure_still_verifies_by_observation(
        self, tmp_path, monkeypatch
    ):
        """A non-zero script that nevertheless killed the container is a
        success; the verdict comes from the observation, not the exit code."""
        _patch_script(monkeypatch, returncode=1)
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            result = await m.stop()
            assert result["ok"] is True
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
            store.close()

    async def test_agent_error_does_not_abort_the_stop(self, tmp_path, monkeypatch):
        import httpx2
        _patch_script(monkeypatch, raises=httpx2.ConnectError("refused"))
        store = _store(tmp_path, [("vllm-real", "RUNNING", {})])
        m = _attach(_manager(store, observe=_observer(
            PresenceState.ALIVE, PresenceState.ABSENT, instance_id=ID_A)))
        try:
            result = await m.stop()
            assert result["ok"] is True
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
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
            assert seen == [{"script": "x.sh", "argv": ["vllm_real"]}]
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

    def test_stop_internal_writes_no_status_directly(self):
        """The unconditional OFF write is gone. A stop may only demote a row
        through the sanctioned reconciler."""
        called = {
            node.func.attr for node in ast.walk(self._fn("_stop_internal"))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        assert "_registry_write_status" not in called

    def test_no_off_literal_survives_on_the_stop_path(self):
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
