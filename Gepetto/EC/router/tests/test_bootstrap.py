"""
---
Header_Standard: "V1.4"
Title: "S2 Bootstrap Runtime State Reconciliation Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestBootstrap"
FilePath: "Gepetto/EC/router/tests/test_bootstrap.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Tests for reconcile_runtime_state_at_startup: Heavy scope selection,
  best-effort totality, and the end-to-end walk against a real migrated
  Registry through the transition-enforcing lifecycle surface (all four
  persisted statuses, atomicity, and the invisibility of the intermediate
  ERROR). Also pins that service.py keeps the call best-effort and that the
  boolean alive-guard probe is no longer on this path.
DocID: "bl051-ap7-epsilon-test-bootstrap-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
---
"""

from __future__ import annotations

import ast
import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import List

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.runtime_lifecycle_store import RuntimeLifecycleStore
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.test_support import apply_registry_migrations
from Gepetto.EC.router import bootstrap as bootstrap_module
from Gepetto.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from Gepetto.EC.router.core._reconciler import ReconcileAction

ID_A = "3f2a" + "0" * 60


# ---------------------------------------------------------------------------
# Fakes & helpers
# ---------------------------------------------------------------------------

class _FakeRegistryStore:
    """Stand-in for RegistryStore exposing only list_instances()."""

    def __init__(self, instances: List[RuntimeInstance], *, raises=None) -> None:
        self._instances = list(instances)
        self._raises = raises

    def list_instances(self) -> List[RuntimeInstance]:
        if self._raises is not None:
            raise self._raises
        return list(self._instances)


class _FakeLifecycleStore:
    """Records demote intent. Deliberately NOT transition-aware: the real graph
    is exercised by TestRealLifecycleWriter below, because a recorder that
    accepts every demote is exactly what let a lifecycle-invalid LOADING->OFF
    ship green."""

    def __init__(self, *, raise_on_mark: Exception | None = None) -> None:
        self.mark_calls: list[str] = []
        self.raise_on_mark = raise_on_mark

    def mark_dead_runtime_off(self, runtime_profile_id: str) -> bool:
        if self.raise_on_mark is not None:
            raise self.raise_on_mark
        self.mark_calls.append(runtime_profile_id)
        return True


def _make_instance(**overrides) -> RuntimeInstance:
    base = dict(
        runtime_profile_id="vllm-qwen3-8b-fp4",
        model_id="qwen3-8b",
        runtime="vllm",
        device="spark",
        last_updated="2026-05-03T12:14:08+00:00",
        registered_at="2026-05-01T09:00:00+00:00",
        client_id="internal_2",
        container_name="vllm-qwen3-8b-fp4-c",
        max_seq_len=32768,
        worker_capable=True,
        context_max_technical=32768,
        context_ui_max=32768,
        max_context_ui_value=16384,
        max_context_ui_min=4096,
        kv_cache_budget_max_technical=0.95,
        kv_cache_budget_ui_max=0.95,
        kv_cache_budget_ui_value=0.85,
        kv_cache_budget_ui_min=0.10,
        kv_cache_dtype="fp8_e4m3",
        kv_cache_dtype_allowed=json.dumps(["auto", "fp8_e4m3", "fp8_e5m2"]),
        kv_cache_dtype_ui_value="fp8_e4m3",
        worker_context_limit=16384,
        worker_context_ui_value=8192,
        runtime_status="RUNNING",
        runtime_status_since="2026-05-03T12:14:08+00:00",
    )
    base.update(overrides)
    return RuntimeInstance(**base)


def _observer(presence, *, instance_id=None, diagnostic=None, seen=None,
              delay=0.0):
    """Injected observer answering a fixed presence for every workload."""

    async def observe(workload_name, *, timeout=10.0):
        if seen is not None:
            seen.append(workload_name)
        if delay:
            await asyncio.sleep(delay)
        return RuntimeObservation(
            workload_name=workload_name,
            presence=presence,
            instance_id=instance_id,
            readiness=ReadinessState.INDETERMINATE,
            physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
            observed_at="2026-09-04T12:00:00+00:00",
        )

    return observe


# ---------------------------------------------------------------------------
# Heavy scope selection
# ---------------------------------------------------------------------------

class TestHeavyScopeSelection:

    def test_always_on_runtimes_are_excluded(self):
        """Heavy is drawn by exclusion, and drawn by the CALLER — the
        reconciler is never left to infer its own scope."""
        rows = [
            _make_instance(runtime_profile_id="heavy-1", runtime="vllm"),
            _make_instance(runtime_profile_id="heavy-2", runtime="tensorrt"),
            _make_instance(runtime_profile_id="daemon", runtime="ollama"),
        ]
        kept = bootstrap_module.select_heavy_rows(rows)
        assert [r.runtime_profile_id for r in kept] == ["heavy-1", "heavy-2"]

    def test_empty_population(self):
        assert bootstrap_module.select_heavy_rows([]) == []

    async def test_non_heavy_row_is_never_observed_or_written(self):
        seen: list[str] = []
        registry = _FakeRegistryStore([
            _make_instance(runtime_profile_id="daemon", runtime="ollama",
                           runtime_status="RUNNING"),
        ])
        lifecycle = _FakeLifecycleStore()

        results = await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, lifecycle, _observer(PresenceState.ABSENT, seen=seen),
        )

        assert results == ()
        assert seen == []
        assert lifecycle.mark_calls == []


# ---------------------------------------------------------------------------
# Scope is not filtered by status (the STALE filter is gone)
# ---------------------------------------------------------------------------

class TestNoStatusFilter:

    @pytest.mark.parametrize("status", ["OFF", "LOADING", "RUNNING", "ERROR"])
    async def test_every_persisted_status_is_observed(self, status):
        """The old cleanup probed only LOADING/RUNNING. Deciding which
        disagreements may exist before observing anything is the bug this
        removes."""
        seen: list[str] = []
        registry = _FakeRegistryStore([
            _make_instance(runtime_status=status, container_name="ctr-1"),
        ])

        await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, _FakeLifecycleStore(),
            _observer(PresenceState.ALIVE, instance_id=ID_A, seen=seen),
        )
        assert seen == ["ctr-1"]

    async def test_boolean_alive_guard_is_no_longer_on_this_path(self):
        """M6/M8: is_container_running survives for the health-poll alive-guard,
        but bootstrap must not reach it any more."""
        source = Path(bootstrap_module.__file__).read_text(encoding="utf-8")
        assert "is_container_running" not in source
        assert not hasattr(bootstrap_module, "is_container_running")

    async def test_no_stale_status_filter_remains(self):
        assert not hasattr(bootstrap_module, "STALE_RUNTIME_STATUSES")


# ---------------------------------------------------------------------------
# Best-effort totality
# ---------------------------------------------------------------------------

class TestBestEffort:

    async def test_registry_read_failure_yields_empty_not_an_exception(self):
        """Reconciliation is a correction pass; it must never be the reason the
        router fails to start."""
        registry = _FakeRegistryStore([], raises=sqlite3.OperationalError("locked"))
        results = await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, _FakeLifecycleStore(), _observer(PresenceState.ABSENT),
        )
        assert results == ()

    async def test_write_failure_does_not_propagate(self):
        registry = _FakeRegistryStore([_make_instance(runtime_status="RUNNING")])
        lifecycle = _FakeLifecycleStore(raise_on_mark=ValueError("no path"))

        results = await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, lifecycle, _observer(PresenceState.ABSENT),
        )
        assert [r.action for r in results] == [ReconcileAction.WRITE_FAILED]

    async def test_observer_failure_does_not_propagate(self):
        async def exploding(workload_name, *, timeout=10.0):
            raise ConnectionError("agent down")

        registry = _FakeRegistryStore([_make_instance(runtime_status="RUNNING")])
        lifecycle = _FakeLifecycleStore()

        results = await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, lifecycle, exploding,
        )
        assert [r.action for r in results] == [
            ReconcileAction.NO_WRITE_INDETERMINATE
        ]
        assert lifecycle.mark_calls == []

    async def test_default_probe_timeout_is_three_seconds(self):
        assert bootstrap_module.BOOTSTRAP_PROBE_TIMEOUT_SECONDS == 3.0

    async def test_probe_timeout_is_forwarded(self):
        seen: list[float] = []

        async def observe(workload_name, *, timeout=10.0):
            seen.append(timeout)
            return RuntimeObservation(
                workload_name=workload_name, presence=PresenceState.ALIVE,
                instance_id=ID_A, readiness=ReadinessState.INDETERMINATE,
                physical_evidence=PhysicalEvidence(),
                observed_at="2026-09-04T12:00:00+00:00",
            )

        registry = _FakeRegistryStore([_make_instance()])
        await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, _FakeLifecycleStore(), observe, probe_timeout=1.5,
        )
        assert seen == [1.5]

    async def test_default_timeout_is_used_when_not_passed(self):
        seen: list[float] = []

        async def observe(workload_name, *, timeout=10.0):
            seen.append(timeout)
            return RuntimeObservation(
                workload_name=workload_name, presence=PresenceState.ALIVE,
                instance_id=ID_A, readiness=ReadinessState.INDETERMINATE,
                physical_evidence=PhysicalEvidence(),
                observed_at="2026-09-04T12:00:00+00:00",
            )

        registry = _FakeRegistryStore([_make_instance()])
        await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, _FakeLifecycleStore(), observe,
        )
        assert seen == [bootstrap_module.BOOTSTRAP_PROBE_TIMEOUT_SECONDS]

    async def test_scope_of_many_rows_costs_one_timeout(self):
        """A dead agent must cost startup one timeout, not one per row."""
        rows = [
            _make_instance(runtime_profile_id=f"p{i}", container_name=f"c{i}")
            for i in range(6)
        ]
        registry = _FakeRegistryStore(rows)

        started = time.perf_counter()
        results = await bootstrap_module.reconcile_runtime_state_at_startup(
            registry, _FakeLifecycleStore(),
            _observer(PresenceState.INDETERMINATE, delay=0.10),
        )
        elapsed = time.perf_counter() - started

        assert len(results) == 6
        assert elapsed < 0.40, f"observations did not overlap: {elapsed:.3f}s"


# ---------------------------------------------------------------------------
# service.py keeps the call best-effort and correctly ordered
# ---------------------------------------------------------------------------

class TestServiceWiring:
    """Structural pins on the one call site. Booting the real lifespan would
    need a live Registry, MK store and agent; the properties that matter here
    are static."""

    SERVICE = Path(bootstrap_module.__file__).parent / "service.py"

    def _lifespan(self) -> ast.AsyncFunctionDef:
        """Parse ONCE per call and return the lifespan node. Callers that need
        both the function and a node inside it must take them from the same
        parse — two parses yield structurally equal but non-identical nodes."""
        tree = ast.parse(self.SERVICE.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "lifespan":
                return node
        raise AssertionError("lifespan not found in service.py")

    @staticmethod
    def _call_node(lifespan: ast.AsyncFunctionDef) -> ast.Call:
        for node in ast.walk(lifespan):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "reconcile_runtime_state_at_startup"
            ):
                return node
        raise AssertionError("reconcile_runtime_state_at_startup is not called")

    def test_reconciliation_is_called_from_lifespan(self):
        assert self._call_node(self._lifespan()) is not None

    def test_call_is_wrapped_in_try_except(self):
        """Best-effort: a raising reconciliation must not abort startup."""
        lifespan = self._lifespan()
        call = self._call_node(lifespan)
        wrapped = any(
            any(inner is call for inner in ast.walk(node))
            for node in ast.walk(lifespan)
            if isinstance(node, ast.Try)
        )
        assert wrapped, "the reconciliation call is not inside a try block"

    def test_call_precedes_yield(self):
        """Ordering unchanged: reconciliation completes before the API serves."""
        lifespan = self._lifespan()
        call_line = self._call_node(lifespan).lineno
        yields = [
            n.lineno for n in ast.walk(lifespan) if isinstance(n, ast.Yield)
        ]
        assert yields and call_line < min(yields)

    def test_old_cleanup_entry_point_is_gone(self):
        """No duplicate path: the subsumed function must not survive anywhere."""
        source = self.SERVICE.read_text(encoding="utf-8")
        assert "cleanup_stale_runtime_state" not in source
        assert not hasattr(bootstrap_module, "cleanup_stale_runtime_state")

    def test_observer_is_bound_where_the_agent_address_is_known(self):
        """M5/M6: service.py binds agent_url into the observer; the reconciler
        never sees it."""
        source = self.SERVICE.read_text(encoding="utf-8")
        assert "partial(observe_runtime, agent_url)" in source

    def test_shutdown_releases_host_work_and_does_not_stop_heavy(self):
        """BL-145 AP-3: host exit is not canonical Heavy STOP."""
        lifespan = self._lifespan()
        yields = [n.lineno for n in ast.walk(lifespan) if isinstance(n, ast.Yield)]
        assert yields
        yield_line = min(yields)
        release = None
        stop_after_yield = None
        for node in ast.walk(lifespan):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
            ):
                continue
            if node.func.attr == "release_host_work" and node.lineno > yield_line:
                release = node
            if node.func.attr == "stop" and node.lineno > yield_line:
                stop_after_yield = node
        assert release is not None, "shutdown must release Router-local work"
        assert stop_after_yield is None, "shutdown must not call canonical Heavy stop"
        source = self.SERVICE.read_text(encoding="utf-8")
        assert "Heavy profile stopped" not in source
        assert "stop(cancel=True)" not in source


# ---------------------------------------------------------------------------
# End-to-end against a real migrated Registry
# ---------------------------------------------------------------------------

def _real_store(tmp_path, *, status: str, profile_id: str = "vllm-real"):
    """A migrated DB with one Heavy row walked to `status` along legal edges."""
    db = tmp_path / "bootstrap_lifecycle.db"
    apply_registry_migrations(db)
    store = RegistryStore(db)
    store.add_instance(RuntimeInstance(
        runtime_profile_id=profile_id,
        model_id="nvidia/Test",
        runtime="vllm",
        device="spark",
        last_updated="2026-09-01T00:00:00Z",
        registered_at="2026-09-01T00:00:00Z",
        client_id="internal_2",
        endpoint="http://127.0.0.1:8001",
        container_name="vllm_real",
        max_seq_len=32768,
        capabilities="{}",
        runtime_status="OFF",
    ))
    for step in {
        "OFF": (),
        "LOADING": ("LOADING",),
        "RUNNING": ("LOADING", "RUNNING"),
        "ERROR": ("LOADING", "ERROR"),
    }[status]:
        store.update_status(profile_id, step)
    assert store.get_instance(profile_id).runtime_status == status
    return store


class TestRealLifecycleWriter:
    """Reconciliation against the real transition-enforcing lifecycle surface."""

    @pytest.mark.parametrize("status", ["LOADING", "RUNNING", "ERROR"])
    async def test_confirmed_absent_row_converges_to_off(self, tmp_path, status):
        """Every non-OFF status reaches OFF. ERROR is the state AP-2A added:
        before it, a crashed load that had already been marked ERROR could
        never be converged and stayed wrong forever."""
        store = _real_store(tmp_path, status=status)
        lifecycle = RuntimeLifecycleStore(store)
        try:
            results = await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle, _observer(PresenceState.ABSENT),
            )
            assert store.get_instance("vllm-real").runtime_status == "OFF"
            assert [r.action for r in results] == [ReconcileAction.WROTE_OFF]
        finally:
            store.close()

    async def test_already_off_row_is_not_written(self, tmp_path):
        store = _real_store(tmp_path, status="OFF")
        lifecycle = RuntimeLifecycleStore(store)
        try:
            before = store.get_instance("vllm-real")
            results = await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle, _observer(PresenceState.ABSENT),
            )
            after = store.get_instance("vllm-real")
            assert [r.action for r in results] == [ReconcileAction.NOOP_OFF]
            assert after.runtime_status == "OFF"
            assert after.runtime_status_since == before.runtime_status_since
        finally:
            store.close()

    async def test_traversal_never_comes_to_rest_in_error(self, tmp_path, monkeypatch):
        """The LOADING walk passes through ERROR but must not be observable
        there: ERROR has no edge back to LOADING or RUNNING, and no probe
        revisits it, so a row resting there would be stuck (F139-06)."""
        store = _real_store(tmp_path, status="LOADING")
        lifecycle = RuntimeLifecycleStore(store)
        seen: list[str] = []

        real_apply = RegistryStore._apply_edge

        def spy(self, profile_id, status, *, since, now):
            result = real_apply(self, profile_id, status, since=since, now=now)
            # Read through a SEPARATE connection: an uncommitted intermediate
            # must be invisible outside the transaction that wrote it.
            with sqlite3.connect(str(store.db_path)) as observer:
                observer.row_factory = sqlite3.Row
                row = observer.execute(
                    "SELECT runtime_status FROM runtime_instances "
                    "WHERE runtime_profile_id = ?", (profile_id,),
                ).fetchone()
                seen.append(row["runtime_status"])
            return result

        monkeypatch.setattr(RegistryStore, "_apply_edge", spy)
        try:
            await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle, _observer(PresenceState.ABSENT),
            )
            assert "ERROR" not in seen, (
                f"intermediate ERROR was externally observable: {seen}"
            )
            assert store.get_instance("vllm-real").runtime_status == "OFF"
        finally:
            store.close()

    async def test_failure_mid_traversal_rolls_back_to_loading(
        self, tmp_path, monkeypatch
    ):
        """Atomicity: if the second edge fails, the first must not survive.
        A row left resting in ERROR would be worse than the stale LOADING it
        replaced, because LOADING still self-heals on the next successful load.
        """
        store = _real_store(tmp_path, status="LOADING")
        lifecycle = RuntimeLifecycleStore(store)

        real_apply = RegistryStore._apply_edge

        def fail_on_off(self, profile_id, status, *, since, now):
            if status == "OFF":
                raise sqlite3.OperationalError("injected mid-traversal failure")
            return real_apply(self, profile_id, status, since=since, now=now)

        monkeypatch.setattr(RegistryStore, "_apply_edge", fail_on_off)
        try:
            results = await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle, _observer(PresenceState.ABSENT),
            )
            assert store.get_instance("vllm-real").runtime_status == "LOADING", (
                "rolled back to the original status, not left in ERROR"
            )
            assert [r.action for r in results] == [ReconcileAction.WRITE_FAILED]
        finally:
            store.close()

    async def test_live_runtime_is_left_alone(self, tmp_path):
        """A row whose runtime is observed ALIVE is never touched."""
        store = _real_store(tmp_path, status="RUNNING")
        lifecycle = RuntimeLifecycleStore(store)
        try:
            results = await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle,
                _observer(PresenceState.ALIVE, instance_id=ID_A),
            )
            assert store.get_instance("vllm-real").runtime_status == "RUNNING"
            assert [r.action for r in results] == [ReconcileAction.NO_WRITE_ALIVE]
            assert results[0].instance_id == ID_A
        finally:
            store.close()

    @pytest.mark.parametrize("status", ["LOADING", "RUNNING", "ERROR"])
    async def test_indeterminate_leaves_every_status_untouched(
        self, tmp_path, status
    ):
        """The headline safety property, end to end: an unreachable agent
        changes nothing."""
        store = _real_store(tmp_path, status=status)
        lifecycle = RuntimeLifecycleStore(store)
        try:
            before = store.get_instance("vllm-real")
            results = await bootstrap_module.reconcile_runtime_state_at_startup(
                store, lifecycle,
                _observer(PresenceState.INDETERMINATE, diagnostic="agent down"),
            )
            after = store.get_instance("vllm-real")
            assert after.runtime_status == status
            assert after.runtime_status_since == before.runtime_status_since
            assert [r.action for r in results] == [
                ReconcileAction.NO_WRITE_INDETERMINATE
            ]
        finally:
            store.close()
