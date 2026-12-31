from __future__ import annotations

import ast
import asyncio
import time
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx2
import pytest

from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.test_support import apply_registry_migrations
from os_organism.EC.router.config.runtimes_schema import ControlState, HeavyState
from os_organism.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from os_organism.EC.router.core._reconciler import ReconcileAction, RowReconcileResult
from os_organism.EC.router.core.runtime_manager import RuntimeManager

pytestmark = pytest.mark.os_organism_proof("ec_registry.instance_lifecycle_authority.wiring.router")

_MANAGER = "os_organism.EC.router.core.runtime_manager"
ID_A = "3f2a" + "0" * 60


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _result(profile_id, action, *, persisted="RUNNING", instance_id=None,
            diagnostic=None):
    presence = {
        ReconcileAction.NO_WRITE_ALIVE: PresenceState.ALIVE,
        ReconcileAction.NO_WRITE_INDETERMINATE: PresenceState.INDETERMINATE,
        ReconcileAction.WRITE_FAILED: PresenceState.ABSENT,
    }.get(action, PresenceState.ABSENT)
    return RowReconcileResult(
        runtime_profile_id=profile_id, persisted_status=persisted,
        presence=presence, instance_id=instance_id, action=action,
        diagnostic=diagnostic,
    )


def _observer(presence, *, instance_id=None, diagnostic=None):
    async def observe(workload_name, *, timeout=10.0):
        return RuntimeObservation(
            workload_name=workload_name, presence=presence,
            instance_id=instance_id, readiness=ReadinessState.INDETERMINATE,
            physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
            observed_at="2026-09-04T12:00:00+00:00",
        )
    return observe


def _real_store(tmp_path, *, status="RUNNING", profile_id="vllm-real", **row_kw):
    db = tmp_path / "readiness.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    fields = dict(
        runtime_profile_id=profile_id, model_id="nvidia/Test", runtime="vllm",
        device="spark", last_updated="2026-09-01T00:00:00Z",
        registered_at="2026-09-01T00:00:00Z", client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        health_url="http://127.0.0.1:8001/health",
        container_name="vllm_real", start_script="s.sh", stop_script="x.sh",
        context_ui_max=32768,
        model_display_name="Test Model", warmup_timeout_sec=2,
        runtime_status="OFF",
    )
    fields.update(row_kw)
    store.add_instance(RuntimeInstance(**fields))
    for step in {
        "OFF": (), "LOADING": ("LOADING",),
        "RUNNING": ("LOADING", "RUNNING"), "ERROR": ("LOADING", "ERROR"),
    }[status]:
        store.update_status(profile_id, step)
    return store


def _real_config():
    from os_organism.config.models import RuntimeHealthDefaults, RuntimeTargetConfig
    config = MagicMock()
    config.runtime_target = RuntimeTargetConfig(
        endpoint="http://127.0.0.1:8000",
        health_defaults=RuntimeHealthDefaults(backoff_sec=(1, 1), timeout_sec=900),
    )
    return config


def _attached(tmp_path, *, status="RUNNING", observe=None,
              lifecycle_factory=None, **row_kw):
    """A manager that has already attached the one row (WO-6a path).

    lifecycle_factory receives the freshly built store, so a test can wrap the
    real facade before the manager is constructed.
    """
    store = _real_store(tmp_path, status=status, **row_kw)
    lifecycle = (
        lifecycle_factory(store) if lifecycle_factory is not None
        else RuntimeLifecycleStore(store)
    )
    manager = RuntimeManager(
        config=_real_config(), agent_url="http://agent:8000",
        registry_store=store, lifecycle_store=lifecycle,
        observe=observe if observe is not None
        else _observer(PresenceState.ALIVE, instance_id=ID_A),
    )
    state = MagicMock()
    state.matches_revision.return_value = True
    manager._ready_device = "local"
    manager._evidence = AsyncMock(return_value=({"device_id": "local", "client_id": "internal_2"}, state))
    manager.reconcile_control([
        _result("vllm-real", ReconcileAction.NO_WRITE_ALIVE, instance_id=ID_A),
    ])
    assert manager.get_control_state() is ControlState.CONTROLLED
    assert manager._state is HeavyState.RUNNING
    assert manager.get_readiness() is ReadinessState.INDETERMINATE
    return manager, store


def _patch_health(monkeypatch, verdict, *, delay=0.0, record=None):
    """Returns the REAL contract: health_poll answers
    (verdict, attempted, max_attempts). A bare string here once hid a defect
    where the manager compared the whole tuple against a verdict."""
    async def fake(**kwargs):
        if record is not None:
            record.append(kwargs)
        if delay:
            await asyncio.sleep(delay)
        return verdict, 1, 1
    monkeypatch.setattr(f"{_MANAGER}.health_poll", fake)


def _patch_warmup(monkeypatch, ok, *, delay=0.0, record=None):
    async def fake(**kwargs):
        if record is not None:
            record.append(kwargs)
        if delay:
            await asyncio.sleep(delay)
        return ok
    monkeypatch.setattr(f"{_MANAGER}.warmup", fake)


# ---------------------------------------------------------------------------
# Preconditions (M1)
# ---------------------------------------------------------------------------

class TestPreconditions:

    @pytest.mark.parametrize("action,control", [
        (None, ControlState.RECONCILING),
        (ReconcileAction.NO_WRITE_INDETERMINATE, ControlState.UNRESOLVED),
        # A resolved scope with nothing alive has no runtime whose readiness
        # could be asked about.
        (ReconcileAction.NOOP_OFF, ControlState.CONTROLLED),
    ], ids=[
        "noop_while_reconciling",
        "noop_when_unresolved",
        "noop_when_controlled_but_nothing_attached",
    ])
    async def test_noop_while_reconciling(self, monkeypatch, action, control):
        called = []
        _patch_health(monkeypatch, "READY", record=called)
        m = RuntimeManager(config=MagicMock(), agent_url="http://agent")
        if action is not None:
            m.reconcile_control([_result("p1", action)])
        assert m.get_control_state() is control
        if action is ReconcileAction.NOOP_OFF:
            assert m.get_attached_profile_id() is None

        assert await m.evaluate_readiness() is ReadinessState.INDETERMINATE
        assert called == []          # no probe issued at all

    async def test_noop_does_not_disturb_control(self, monkeypatch):
        _patch_health(monkeypatch, "READY")
        m = RuntimeManager(config=MagicMock(), agent_url="http://agent")
        m.reconcile_control([_result("p1", ReconcileAction.NOOP_OFF)])
        await m.evaluate_readiness()
        assert m.get_control_state() is ControlState.CONTROLLED
        assert m._state is HeavyState.STOPPED


# ---------------------------------------------------------------------------
# Outcomes (M3)
# ---------------------------------------------------------------------------

class TestOutcomes:

    async def test_healthy_and_warm_is_ready(self, tmp_path, monkeypatch):
        _patch_health(monkeypatch, "READY")
        _patch_warmup(monkeypatch, True)
        m, store = _attached(tmp_path)
        try:
            assert await m.evaluate_readiness() is ReadinessState.READY
            assert m._state is HeavyState.READY
            assert m.get_control_state() is ControlState.CONTROLLED
            assert m.get_attached_profile_id() == "vllm-real"
            assert m.get_instance_id() == ID_A
        finally:
            store.close()

    @pytest.mark.parametrize("verdict,warm,keeps_attach", [
        ("TIMEOUT", True, True),
        ("READY", False, True),
        # Unreachable in this path (cancel_fn is constant False), pinned so a
        # surprise verdict can never fall through to READY.
        ("CANCELLED", None, False),
    ], ids=[
        "health_timeout_is_not_ready_and_keeps_the_attach",
        "warmup_failure_is_not_ready_and_keeps_the_attach",
        "cancelled_verdict_is_not_ready",
    ])
    async def test_health_timeout_is_not_ready_and_keeps_the_attach(
        self, tmp_path, monkeypatch, verdict, warm, keeps_attach
    ):
        """Not ready is not un-attached: the Router still knows what it
        controls, and knows it cannot serve."""
        _patch_health(monkeypatch, verdict)
        if warm is not None:
            _patch_warmup(monkeypatch, warm)
        m, store = _attached(tmp_path)
        try:
            assert await m.evaluate_readiness() is ReadinessState.NOT_READY
            if keeps_attach:
                assert m._state is HeavyState.RUNNING
                assert m.get_control_state() is ControlState.CONTROLLED
                assert m.get_attached_profile_id() == "vllm-real"
                assert m.get_instance_id() == ID_A
        finally:
            store.close()

    async def test_warmup_is_not_attempted_when_health_fails(
        self, tmp_path, monkeypatch
    ):
        """No point warming a runtime whose endpoint never answered."""
        seen = []
        _patch_health(monkeypatch, "TIMEOUT")
        _patch_warmup(monkeypatch, True, record=seen)
        m, store = _attached(tmp_path)
        try:
            await m.evaluate_readiness()
            assert seen == []
        finally:
            store.close()

    async def test_readiness_never_derived_from_heavy_state(
        self, tmp_path, monkeypatch
    ):
        """HeavyState.READY must not be able to imply readiness by itself."""
        _patch_health(monkeypatch, "TIMEOUT")
        m, store = _attached(tmp_path)
        try:
            m._state = HeavyState.READY          # lie to the manager
            assert await m.evaluate_readiness() is ReadinessState.NOT_READY
        finally:
            store.close()

    async def test_evaluation_never_raises(self, tmp_path, monkeypatch):
        async def exploding(**kwargs):
            raise RuntimeError("health machinery blew up")
        monkeypatch.setattr(f"{_MANAGER}.health_poll", exploding)
        m, store = _attached(tmp_path)
        try:
            assert await m.evaluate_readiness() is ReadinessState.INDETERMINATE
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()


# ---------------------------------------------------------------------------
# HeavyState vocabulary (M1)
# ---------------------------------------------------------------------------

class TestStateVocabulary:

    @pytest.mark.parametrize("verdict,warm", [
        ("READY", True), ("READY", False), ("TIMEOUT", True),
    ])
    async def test_never_passes_through_checking_or_warming(
        self, tmp_path, monkeypatch, verdict, warm
    ):
        """Those states are the vocabulary of a load this process never ran.
        Every transition is recorded and inspected."""
        _patch_health(monkeypatch, verdict)
        _patch_warmup(monkeypatch, warm)
        m, store = _attached(tmp_path)
        seen: list[HeavyState] = []
        real_set_state = m._set_state

        def spy(state, activity=None):
            seen.append(state)
            return real_set_state(state, activity)

        m._set_state = spy
        try:
            await m.evaluate_readiness()
            assert HeavyState.CHECKING not in seen
            assert HeavyState.WARMING not in seen
            assert HeavyState.STARTING not in seen
        finally:
            store.close()

    async def test_uses_the_pure_health_functions_not_the_wrappers(
        self, tmp_path, monkeypatch
    ):
        """The manager wrappers drive HeavyState; the evaluation must not use
        them. Pinned structurally so a later edit cannot quietly switch."""
        source = Path(
            __file__
        ).resolve().parents[1].joinpath("core", "runtime_manager.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        fn = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.AsyncFunctionDef)
            and n.name == "_evaluate_readiness_for"
        )
        called = {
            node.func.attr for node in ast.walk(fn)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        assert "_health_poll" not in called
        assert "_warmup" not in called


# ---------------------------------------------------------------------------
# Bounds (M2)
# ---------------------------------------------------------------------------

class TestHealthPollContract:
    """The verdict is one field of a 3-tuple, not the tuple."""

    def test_health_poll_returns_verdict_attempted_max(self):
        """Slot 0 is the verdict domain itself, not a bare `str` (BL-149 AP-2).

        The old pin read `tuple[str, int, int]`. That spelling is what let the
        BL-143 fake-shaped return through two green gates: any string satisfied
        it. The arity check below is the original intent, kept.
        """
        import inspect
        import typing

        from os_organism.EC.router.core import _health

        annotation = inspect.signature(_health.health_poll).return_annotation
        slots = typing.get_args(annotation)
        assert len(slots) == 3, "the verdict is one field of a 3-tuple"
        assert slots[1] is int and slots[2] is int
        assert slots[0] is _health.HealthVerdict
        assert typing.get_args(slots[0]) == (
            "READY", "TIMEOUT", "CANCELLED", "CONTAINER_EXITED",
        )

    def test_every_hop_carries_the_same_verdict_alias(self):
        """One shared contract, not three spellings that can drift apart.

        Both wrappers used to declare `-> str`, which erased the domain one hop
        out of the producer. A retrofit that typed only `health_poll` would have
        left the consumers reading a bare string.
        """
        import inspect
        import typing

        from os_organism.EC.router.core import _health
        from os_organism.EC.router.core.runtime_manager import RuntimeManager

        producer = typing.get_args(
            inspect.signature(_health.health_poll).return_annotation
        )[0]
        for wrapper in (RuntimeManager._readiness_health, RuntimeManager._health_poll):
            assert (
                inspect.signature(wrapper).return_annotation is _health.HealthVerdict
            ), f"{wrapper.__name__} erases the verdict domain"
        assert producer is _health.HealthVerdict

    def test_verdict_members_stay_plain_strings(self):
        """`Literal`, not `Enum`: the retrofit may not change runtime behaviour.

        A plain `Enum` would make every existing `== "READY"` comparison False --
        BL-143's failure mode, reintroduced by the repair meant to prevent it.
        """
        import typing

        from os_organism.EC.router.core import _health

        members = typing.get_args(_health.HealthVerdict)
        assert all(type(m) is str for m in members)
        assert "READY" in members and "READY" == members[0]

    async def test_readiness_health_returns_only_the_verdict(
        self, tmp_path, monkeypatch
    ):
        _patch_health(monkeypatch, "READY")
        m, store = _attached(tmp_path)
        try:
            verdict = await m._readiness_health(m._active_profile)
            assert verdict == "READY"
            assert not isinstance(verdict, tuple)
        finally:
            store.close()


class TestBounds:

    def test_declared_bounds(self):
        assert RuntimeManager.READINESS_HEALTH_BACKOFF == (0, 1, 2)
        assert RuntimeManager.READINESS_HEALTH_BUDGET_SEC == 10.0
        assert RuntimeManager.READINESS_HEALTH_TIMEOUT_SEC == 10
        # A leading 0 means the first GET is immediate: health_poll sleeps its
        # backoff entry BEFORE each attempt.
        assert RuntimeManager.READINESS_HEALTH_BACKOFF[0] == 0

    async def test_endpoint_that_never_answers_200_stays_within_the_bound(
        self, tmp_path, monkeypatch
    ):
        """The real health_poll against a refused endpoint, with the real
        backoff — the whole evaluation must finish well inside 10 s."""
        async def refused(*args, **kwargs):
            raise httpx2.ConnectError("connection refused")

        monkeypatch.setattr(
            "os_organism.EC.router.core._health.is_container_running",
            lambda *a, **k: _none(),
        )

        async def _none():
            return None

        class _Client:
            def __init__(self, *a, **k): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def get(self, *a, **k):
                raise httpx2.ConnectError("connection refused")

        monkeypatch.setattr("os_organism.EC.router.core._health.httpx2.AsyncClient", _Client)
        _patch_warmup(monkeypatch, False)

        m, store = _attached(tmp_path)
        try:
            started = time.perf_counter()
            readiness = await m.evaluate_readiness()
            elapsed = time.perf_counter() - started

            assert readiness is ReadinessState.NOT_READY
            assert elapsed <= RuntimeManager.READINESS_HEALTH_BUDGET_SEC, (
                f"readiness took {elapsed:.2f}s, over its own budget"
            )
        finally:
            store.close()

    async def test_hung_health_poll_is_cut_at_the_budget(
        self, tmp_path, monkeypatch
    ):
        """health_poll only checks its own deadline between attempts, so the
        wall-clock ceiling is enforced around the call."""
        monkeypatch.setattr(
            RuntimeManager, "READINESS_HEALTH_BUDGET_SEC", 0.2, raising=False
        )
        _patch_health(monkeypatch, "READY", delay=5.0)
        m, store = _attached(tmp_path)
        try:
            started = time.perf_counter()
            readiness = await m.evaluate_readiness()
            elapsed = time.perf_counter() - started
            assert readiness is ReadinessState.NOT_READY
            assert elapsed < 1.0
        finally:
            store.close()

    async def test_hung_warmup_is_cut_at_the_profile_timeout(
        self, tmp_path, monkeypatch
    ):
        """The row's warmup_timeout_sec is 2 s; the backstop adds a small grace
        and then gives up rather than hanging startup."""
        monkeypatch.setattr(
            RuntimeManager, "READINESS_WARMUP_GRACE_SEC", 0.1, raising=False
        )
        _patch_health(monkeypatch, "READY")
        _patch_warmup(monkeypatch, True, delay=30.0)
        m, store = _attached(tmp_path, warmup_timeout_sec=1)
        try:
            started = time.perf_counter()
            readiness = await m.evaluate_readiness()
            elapsed = time.perf_counter() - started
            assert readiness is ReadinessState.NOT_READY
            assert elapsed < 3.0
        finally:
            store.close()

    async def test_health_poll_receives_the_bounded_backoff(
        self, tmp_path, monkeypatch
    ):
        """Not the 900 s / 60-entry load-time default."""
        seen = []
        _patch_health(monkeypatch, "READY", record=seen)
        _patch_warmup(monkeypatch, True)
        m, store = _attached(tmp_path)
        try:
            await m.evaluate_readiness()
            assert seen[0]["backoff"] == [0, 1, 2]
            assert seen[0]["timeout"] == 10
            assert seen[0]["health_url"] == "http://127.0.0.1:8001/health"
            assert seen[0]["container_name"] == "vllm_real"
        finally:
            store.close()

    async def test_warmup_receives_the_profile_settings(self, tmp_path, monkeypatch):
        seen = []
        _patch_health(monkeypatch, "READY")
        _patch_warmup(monkeypatch, True, record=seen)
        m, store = _attached(tmp_path)
        try:
            await m.evaluate_readiness()
            assert seen[0]["endpoint"] == "http://127.0.0.1:8001"
            assert seen[0]["model_name"] == "nvidia/Test"
            assert seen[0]["timeout_sec"] == 2
        finally:
            store.close()


# ---------------------------------------------------------------------------
# Process loss (M4)
# ---------------------------------------------------------------------------

class TestProcessLoss:

    async def test_confirmed_absent_writes_off_and_clears_the_attach(
        self, tmp_path, monkeypatch
    ):
        """Real store: the reconciler must actually converge the row to OFF.
        Also the branch that a tuple comparison made unreachable."""
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(tmp_path, observe=_observer(PresenceState.ABSENT))
        try:
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"

            readiness = await m.evaluate_readiness()

            assert readiness is ReadinessState.INDETERMINATE
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert m.get_attached_profile_id() is None
            assert m.get_instance_id() is None
            assert m._state is HeavyState.STOPPED
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()

    async def test_already_off_row_clears_the_attach_without_a_write(
        self, tmp_path, monkeypatch
    ):
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(tmp_path, observe=_observer(PresenceState.ABSENT))
        try:
            # Drop the row to OFF behind the manager's back -> NOOP_OFF.
            store.reconcile_dead_runtime_to_off("vllm-real")
            before = store.get_instance("vllm-real")
            assert before.runtime_status == "OFF"

            readiness = await m.evaluate_readiness()

            # No Registry write: the persisted row is untouched, field for field.
            after = store.get_instance("vllm-real")
            assert after == before
            assert after.runtime_status_since == before.runtime_status_since
            assert readiness is ReadinessState.INDETERMINATE
            assert m.get_attached_profile_id() is None
            assert m._state is HeavyState.STOPPED
            assert m.get_control_state() is ControlState.CONTROLLED
        finally:
            store.close()

    async def test_still_alive_keeps_the_attach_and_reports_not_ready(
        self, tmp_path, monkeypatch
    ):
        """The alive-guard fired but the runtime is there: the health endpoint
        is down, not the process."""
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(
            tmp_path,
            observe=_observer(PresenceState.ALIVE, instance_id=ID_A),
        )
        try:
            readiness = await m.evaluate_readiness()

            assert readiness is ReadinessState.NOT_READY
            assert m.get_attached_profile_id() == "vllm-real"
            assert m.get_instance_id() == ID_A
            assert m.get_control_state() is ControlState.CONTROLLED
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
        finally:
            store.close()

    async def test_indeterminate_reobservation_never_writes_off(
        self, tmp_path, monkeypatch
    ):
        """The headline safety property: an unreachable agent must not turn a
        disappearing health endpoint into a demotion."""
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(
            tmp_path,
            observe=_observer(PresenceState.INDETERMINATE, diagnostic="agent down"),
        )
        try:
            readiness = await m.evaluate_readiness()

            assert readiness is ReadinessState.INDETERMINATE
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert m.get_attached_profile_id() is None
            assert m.get_instance_id() is None
            assert "agent down" in m._control_diagnostic
        finally:
            store.close()

    async def test_write_failure_is_unresolved_without_clearing_the_row(
        self, tmp_path, monkeypatch
    ):
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(
            tmp_path, observe=_observer(PresenceState.ABSENT),
            lifecycle_factory=lambda st: _LifecycleFacade(
                st, dead_raises=ValueError("db locked")
            ),
        )
        try:
            readiness = await m.evaluate_readiness()
            assert readiness is ReadinessState.INDETERMINATE
            assert m.get_control_state() is ControlState.UNRESOLVED
            assert m.get_attached_profile_id() is None
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert "WRITE_FAILED" in m._control_diagnostic
        finally:
            store.close()

    async def test_missing_row_is_unresolved(self, tmp_path, monkeypatch):
        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(tmp_path, observe=_observer(PresenceState.ABSENT))
        try:
            store.delete_instance("vllm-real")
            readiness = await m.evaluate_readiness()
            assert readiness is ReadinessState.INDETERMINATE
            assert m.get_control_state() is ControlState.UNRESOLVED
        finally:
            store.close()

    async def test_reobservation_asks_about_the_attached_workload_only(
        self, tmp_path, monkeypatch
    ):
        seen = []

        async def observe(workload_name, *, timeout=10.0):
            seen.append(workload_name)
            return RuntimeObservation(
                workload_name=workload_name, presence=PresenceState.ABSENT,
                readiness=ReadinessState.INDETERMINATE,
                physical_evidence=PhysicalEvidence(),
                observed_at="2026-09-04T12:00:00+00:00",
            )

        _patch_health(monkeypatch, "CONTAINER_EXITED")
        m, store = _attached(tmp_path, observe=observe)
        try:
            await m.evaluate_readiness()
            assert seen == ["vllm_real"]     # container_name, exactly once
        finally:
            store.close()


class _LifecycleFacade:
    """Real facade for the alive path, injectable failure on the dead path."""

    def __init__(self, store, *, dead_raises=None):
        self._real = RuntimeLifecycleStore(store)
        self._dead_raises = dead_raises

    def mark_alive_runtime_running(self, profile_id):
        return self._real.mark_alive_runtime_running(profile_id)

    def mark_dead_runtime_off(self, profile_id):
        if self._dead_raises is not None:
            raise self._dead_raises
        return self._real.mark_dead_runtime_off(profile_id)


# ---------------------------------------------------------------------------
# service.py wiring (M5)
# ---------------------------------------------------------------------------

class TestServiceWiring:

    SERVICE = Path(__file__).resolve().parents[1] / "service.py"

    def _lifespan(self) -> ast.AsyncFunctionDef:
        tree = ast.parse(self.SERVICE.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan":
                return node
        raise AssertionError("lifespan not found")

    @staticmethod
    def _call(lifespan, attr):
        for node in ast.walk(lifespan):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == attr
            ):
                return node
        raise AssertionError(f"{attr} is not called in lifespan")

    def test_evaluate_readiness_is_called_in_lifespan(self):
        assert self._call(self._lifespan(), "evaluate_readiness") is not None

    def test_readiness_runs_after_reconcile_control(self):
        """Control must be settled before readiness is asked."""
        lifespan = self._lifespan()
        assert (
            self._call(lifespan, "reconnect").lineno
            < self._call(lifespan, "evaluate_readiness").lineno
        )

    def test_readiness_runs_before_yield(self):
        lifespan = self._lifespan()
        yields = [n.lineno for n in ast.walk(lifespan) if isinstance(n, ast.Yield)]
        assert yields
        assert self._call(lifespan, "evaluate_readiness").lineno < min(yields)

    def test_readiness_is_inside_the_best_effort_try(self):
        """A failing evaluation must never block startup."""
        lifespan = self._lifespan()
        call = self._call(lifespan, "evaluate_readiness")
        assert any(
            any(inner is call for inner in ast.walk(node))
            for node in ast.walk(lifespan) if isinstance(node, ast.Try)
        ), "evaluate_readiness is not inside a try block"

    def test_readiness_is_gated_on_controlled_and_attached(self):
        source = self.SERVICE.read_text(encoding="utf-8")
        assert "control_state is ControlState.CONTROLLED" in source
        assert "get_attached_profile_id() is not None" in source


@pytest.mark.parametrize("fault", ["lost", "blocked", "before", "after", "model", "reply", "image", "revision"])
async def test_guarded_reacquisition(tmp_path, monkeypatch, fault):
    import json

    from os_organism.EC.registry.launch_schema import profile_revision
    from os_organism.EC.router.core import _cold, _health

    from ._inventory_seam import composed_flags

    store = _real_store(tmp_path, served_model_name="alias", model_revision="b"*40,
                        container_image="fixture/image@sha256:"+"c"*64, cli_flags=json.dumps(composed_flags()))
    revision = profile_revision(store.get_instance("vllm-real"))
    posts = []
    started = asyncio.Event()
    lost = False
    replaced = False
    checks = []

    async def observe(name, **kwargs):
        obs = await _observer(PresenceState.ALIVE, instance_id="d"*64 if replaced else ID_A)(name)
        obs.artifact_id = "sha256:" + "c"*64
        return obs

    async def proof(url, path, **kwargs):
        assert path == "/runtime/v2/trial/guard"
        checks.append(len(posts))
        if lost:
            raise TimeoutError
        return dict(fresh=True, guard=dict(
            instance_id=ID_A, operation="a"*32, phase="guarded", samples=3, poll_seconds=1,
            candidate_session_id=("f" if fault == "image" else "c")*64,
            candidate_bundle_id="e"*64 if fault == "revision" else revision,
            sampled_ms=10, updated_ms=10, started_ms=1, intervention="none",
            trigger=None, tripped_ms=None, intervention_ms=None))

    async def get(url):
        nonlocal replaced
        response = MagicMock(status_code=200)
        if url.endswith("/v1/models"):
            replaced = fault == "before"
            response.json.return_value = {"data": [{"id": "other" if fault == "model" else "alias"}]}
        return response

    async def post(url, json):
        nonlocal lost, replaced
        posts.append(json["model"])
        replaced = fault == "after"
        if fault == "blocked":
            lost = True
            started.set()
            await asyncio.Event().wait()
        response = MagicMock(status_code=200)
        response.json.return_value = dict(model="other" if fault == "reply" else "alias",
                                          choices=[dict(message=dict(content="ok"))])
        return response

    client = MagicMock()
    client.__aenter__.return_value = client
    client.get, client.post = get, post
    monkeypatch.setattr(_health.httpx2, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(_cold, "agent_get", proof)
    if fault == "blocked":
        sleep = asyncio.sleep

        async def tick(delay):
            await (started.wait() if delay else sleep(0))

        monkeypatch.setattr(asyncio, "sleep", tick)

    async def restart():
        manager = RuntimeManager(config=_real_config(), agent_url="http://agent:8000",
                                 registry_store=store, lifecycle_store=RuntimeLifecycleStore(store), observe=observe)
        state = MagicMock(occupancy="PRODUCTIVE")
        state.productive.return_value = True
        state.matches_revision.return_value = True
        info = {"profile_bundle_id": "b"*64, "device_id": "local", "client_id": "internal_2"}
        manager._evidence = AsyncMock(return_value=(info, state))
        await manager.reconnect([_result("vllm-real", ReconcileAction.NO_WRITE_ALIVE, instance_id=ID_A)])
        await manager.evaluate_readiness()
        return manager

    try:
        manager = await restart()
        assert checks
        if fault == "lost":
            assert manager.get_readiness() is ReadinessState.READY
            lost = True
            assert (await manager.refresh()).readiness != "READY"
            assert manager.get_instance_id() == ID_A
            manager = await restart()
            assert manager.get_instance_id() == ID_A
        assert manager.get_readiness() is not ReadinessState.READY
        assert manager._state is not HeavyState.READY
        assert posts == (["alias"] if fault in {"lost", "blocked", "reply", "after"} else [])
        if fault == "blocked":
            assert checks[-1] == 1
    finally:
        store.close()
