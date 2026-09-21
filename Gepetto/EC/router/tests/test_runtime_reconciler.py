"""
---
Header_Standard: "V1.4"
Title: "Heavy Runtime Reconciler Tests"
DocType: "Code"
CodeType: "Test"
System: "Gepetto"
Component: "Gepetto.EC.Router.Tests.TestRuntimeReconciler"
FilePath: "Gepetto/EC/router/tests/test_runtime_reconciler.py"
Layer: "Test"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  BL-143 AP-2A contract tests for core/_reconciler.reconcile_heavy_scope:
  the full persisted-status x presence decision matrix, the single-write rule
  (only verified ABSENT writes), missing workload name, write failure
  isolation, concurrency (N rows cost one timeout), totality, and the
  device-neutrality of the module's own imports.
DocID: "router-test-reconciler-001"
Visibility: "Visible"
DependsOn:
  - "Gepetto.EC.Router.Core.Reconciler"
  - "pip:pytest"
  - "pip:pytest-asyncio"
---
"""

from __future__ import annotations

import ast
import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import pytest

from Gepetto.EC.router.core._observation import (
    PhysicalEvidence,
    PresenceState,
    ReadinessState,
    RuntimeObservation,
)
from Gepetto.EC.router.core._reconciler import (
    ReconcileAction,
    RowReconcileResult,
    reconcile_heavy_scope,
    summarize,
)

ID_A = "3f2a" + "0" * 60
PERSISTED_STATUSES = ["OFF", "LOADING", "RUNNING", "ERROR"]


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

@dataclass
class _Row:
    """Structural stand-in for a runtime_instances row. Deliberately not the
    Registry dataclass — the reconciler must depend on the three fields it
    reads, not on the Registry's model."""

    runtime_profile_id: str = "vllm-qwen32b-fp4"
    container_name: Optional[str] = "vllm_qwen32b"
    runtime_status: str = "RUNNING"


class _RecordingLifecycle:
    """Records demote intent. Not transition-aware: the real graph is
    exercised in test_bootstrap.py against a migrated DB."""

    def __init__(self, *, raise_on: Exception | None = None) -> None:
        self.mark_calls: list[str] = []
        self._raise_on = raise_on

    def mark_dead_runtime_off(self, runtime_profile_id: str) -> bool:
        if self._raise_on is not None:
            raise self._raise_on
        self.mark_calls.append(runtime_profile_id)
        return True


def _obs(presence, *, name="vllm_qwen32b", instance_id=None, diagnostic=None):
    return RuntimeObservation(
        workload_name=name,
        presence=presence,
        instance_id=instance_id,
        readiness=ReadinessState.INDETERMINATE,
        physical_evidence=PhysicalEvidence(diagnostic=diagnostic),
        observed_at="2026-09-04T12:00:00+00:00",
    )


def _observer(presence, *, instance_id=None, diagnostic=None, seen=None):
    """An observer that always answers `presence`, optionally recording every
    argument it was handed."""

    async def observe(workload_name, *, timeout=10.0):
        if seen is not None:
            seen.append({"workload_name": workload_name, "timeout": timeout})
        return _obs(presence, name=workload_name,
                    instance_id=instance_id, diagnostic=diagnostic)

    return observe


# ---------------------------------------------------------------------------
# The decision matrix: 4 persisted statuses x 3 presence values
# ---------------------------------------------------------------------------

class TestDecisionMatrix:
    """Presence decides whether to write; persisted status decides only whether
    the write is still needed."""

    @pytest.mark.parametrize("persisted", PERSISTED_STATUSES)
    async def test_absent_converges_every_non_off_status(self, persisted):
        row = _Row(runtime_status=persisted)
        lifecycle = _RecordingLifecycle()

        (result,) = await reconcile_heavy_scope(
            [row], _observer(PresenceState.ABSENT), lifecycle,
        )

        assert result.presence is PresenceState.ABSENT
        assert result.persisted_status == persisted
        assert result.instance_id is None
        if persisted == "OFF":
            assert result.action is ReconcileAction.NOOP_OFF
            assert lifecycle.mark_calls == []  # nothing to correct
        else:
            assert result.action is ReconcileAction.WROTE_OFF
            assert lifecycle.mark_calls == ["vllm-qwen32b-fp4"]

    @pytest.mark.parametrize("persisted", PERSISTED_STATUSES)
    async def test_alive_never_writes(self, persisted):
        row = _Row(runtime_status=persisted)
        lifecycle = _RecordingLifecycle()

        (result,) = await reconcile_heavy_scope(
            [row], _observer(PresenceState.ALIVE, instance_id=ID_A), lifecycle,
        )

        assert result.action is ReconcileAction.NO_WRITE_ALIVE
        assert result.presence is PresenceState.ALIVE
        assert result.instance_id == ID_A  # identity surfaced, not written
        assert lifecycle.mark_calls == []

    @pytest.mark.parametrize("persisted", PERSISTED_STATUSES)
    async def test_indeterminate_never_writes(self, persisted):
        """The failure this whole contract exists to prevent: an unreachable
        observer must never tear down a row, in any persisted state."""
        row = _Row(runtime_status=persisted)
        lifecycle = _RecordingLifecycle()

        (result,) = await reconcile_heavy_scope(
            [row],
            _observer(PresenceState.INDETERMINATE, diagnostic="agent unreachable"),
            lifecycle,
        )

        assert result.action is ReconcileAction.NO_WRITE_INDETERMINATE
        assert result.presence is PresenceState.INDETERMINATE
        assert result.instance_id is None
        assert result.diagnostic == "agent unreachable"
        assert lifecycle.mark_calls == []

    async def test_alive_is_not_promoted_to_running(self):
        """AP-2A wires the downward direction only. A row reading OFF whose
        runtime is alive stays OFF — no upward write exists yet."""
        lifecycle = _RecordingLifecycle()
        (result,) = await reconcile_heavy_scope(
            [_Row(runtime_status="OFF")],
            _observer(PresenceState.ALIVE, instance_id=ID_A), lifecycle,
        )
        assert result.action is ReconcileAction.NO_WRITE_ALIVE
        assert lifecycle.mark_calls == []


# ---------------------------------------------------------------------------
# Missing workload name
# ---------------------------------------------------------------------------

class TestMissingWorkloadName:

    @pytest.mark.parametrize("name", [None, "", "   "])
    async def test_missing_name_is_indeterminate_and_never_observed(self, name):
        """A row that names no runtime cannot be observed — and an unobservable
        row is uncertain, not absent."""
        seen: list[dict] = []
        lifecycle = _RecordingLifecycle()

        (result,) = await reconcile_heavy_scope(
            [_Row(container_name=name, runtime_status="RUNNING")],
            _observer(PresenceState.ABSENT, seen=seen),
            lifecycle,
        )

        assert result.action is ReconcileAction.NO_WRITE_INDETERMINATE
        assert result.presence is PresenceState.INDETERMINATE
        assert result.diagnostic and "no workload name" in result.diagnostic
        assert seen == []          # observer never called
        assert lifecycle.mark_calls == []

    async def test_missing_name_does_not_stop_the_scope(self):
        rows = [
            _Row(runtime_profile_id="no-name", container_name=None),
            _Row(runtime_profile_id="named", container_name="ctr"),
        ]
        lifecycle = _RecordingLifecycle()

        results = await reconcile_heavy_scope(
            rows, _observer(PresenceState.ABSENT), lifecycle,
        )

        assert [r.action for r in results] == [
            ReconcileAction.NO_WRITE_INDETERMINATE,
            ReconcileAction.WROTE_OFF,
        ]
        assert lifecycle.mark_calls == ["named"]


# ---------------------------------------------------------------------------
# BL-152 AP-7: the row that names nothing AND is persisted OFF
# ---------------------------------------------------------------------------

class TestNoWorkloadRows:
    """`NO_WORKLOAD` is not a flavour of uncertainty.

    Both clauses of `names_no_workload` are load-bearing, so each is pinned on
    its own below. The consequence — that such a row does not vote on the
    scope-global verdict — belongs to `reconcile_control` and is pinned in
    `test_control_reconciliation.py`.
    """

    @pytest.mark.parametrize("name", [None, "", "   "])
    async def test_nameless_and_off_is_no_workload(self, name):
        seen: list[dict] = []
        lifecycle = _RecordingLifecycle()

        (result,) = await reconcile_heavy_scope(
            [_Row(container_name=name, runtime_status="OFF")],
            _observer(PresenceState.ABSENT, seen=seen),
            lifecycle,
        )

        assert result.action is ReconcileAction.NO_WORKLOAD
        assert result.presence is PresenceState.INDETERMINATE
        assert seen == []              # still never observed
        assert lifecycle.mark_calls == []   # and still never written

    async def test_it_still_reports_a_diagnostic(self):
        """The row stays visible to the operator through the result list —
        excluded from the verdict is not excluded from the report."""
        (result,) = await reconcile_heavy_scope(
            [_Row(runtime_profile_id="staged", container_name=None,
                  runtime_status="OFF")],
            _observer(PresenceState.ABSENT),
            _RecordingLifecycle(),
        )
        assert result.runtime_profile_id == "staged"
        assert result.diagnostic

    @pytest.mark.parametrize("status", ["RUNNING", "LOADING", "ERROR"])
    async def test_nameless_but_not_off_stays_inconclusive(self, status):
        """The second clause. A row whose name was cleared after something ran
        under it is exactly the case a bare name test would wave through, and
        the persisted status is the only record that something did."""
        (result,) = await reconcile_heavy_scope(
            [_Row(container_name=None, runtime_status=status)],
            _observer(PresenceState.ABSENT),
            _RecordingLifecycle(),
        )
        assert result.action is ReconcileAction.NO_WRITE_INDETERMINATE

    @pytest.mark.parametrize("presence", [
        PresenceState.ABSENT, PresenceState.ALIVE, PresenceState.INDETERMINATE,
    ])
    async def test_a_named_row_keeps_voting_whatever_it_reports(self, presence):
        """The first clause, from the other side: carrying a `container_name`
        is what makes a row observable, and an observable row is never
        excluded — generatability has nothing to do with it."""
        (result,) = await reconcile_heavy_scope(
            [_Row(container_name="ctr", runtime_status="OFF")],
            _observer(presence, instance_id=ID_A),
            _RecordingLifecycle(),
        )
        assert result.action is not ReconcileAction.NO_WORKLOAD

    async def test_a_named_ungeneratable_row_is_not_excluded(self):
        """The trap this predicate exists to avoid. A row can fail to generate
        on a column the reconciler never reads while still naming a container
        that once ran; excluding it would be an unobserved absence claim."""
        (result,) = await reconcile_heavy_scope(
            # Everything the emitter needs is absent from this stand-in — it
            # carries only the three fields the reconciler reads — yet the row
            # names a workload, so it is observed and it votes.
            [_Row(runtime_profile_id="ungeneratable", container_name="ctr",
                  runtime_status="OFF")],
            _observer(PresenceState.ALIVE, instance_id=ID_A),
            _RecordingLifecycle(),
        )
        assert result.action is ReconcileAction.NO_WRITE_ALIVE

    async def test_it_does_not_disturb_the_rows_beside_it(self):
        rows = [
            _Row(runtime_profile_id="staged", container_name=None,
                 runtime_status="OFF"),
            _Row(runtime_profile_id="named", container_name="ctr",
                 runtime_status="RUNNING"),
        ]
        lifecycle = _RecordingLifecycle()

        results = await reconcile_heavy_scope(
            rows, _observer(PresenceState.ABSENT), lifecycle,
        )

        assert [r.action for r in results] == [
            ReconcileAction.NO_WORKLOAD,
            ReconcileAction.WROTE_OFF,
        ]
        assert lifecycle.mark_calls == ["named"]


# ---------------------------------------------------------------------------
# Failure isolation and totality
# ---------------------------------------------------------------------------

class TestFailureIsolation:

    async def test_write_failure_is_typed_not_raised(self):
        lifecycle = _RecordingLifecycle(raise_on=ValueError("no path from ERROR"))

        (result,) = await reconcile_heavy_scope(
            [_Row(runtime_status="RUNNING")],
            _observer(PresenceState.ABSENT), lifecycle,
        )

        assert result.action is ReconcileAction.WRITE_FAILED
        assert result.presence is PresenceState.ABSENT  # the fact still stands
        assert "ValueError" in result.diagnostic
        assert "no path from ERROR" in result.diagnostic

    async def test_write_failure_on_one_row_does_not_stop_the_others(self):
        """A single bad row must not cost the whole scope its correction."""

        class _FailsOnce(_RecordingLifecycle):
            def mark_dead_runtime_off(self, runtime_profile_id):
                if runtime_profile_id == "bad":
                    raise RuntimeError("db locked")
                self.mark_calls.append(runtime_profile_id)
                return True

        rows = [
            _Row(runtime_profile_id="bad"),
            _Row(runtime_profile_id="good"),
        ]
        lifecycle = _FailsOnce()

        results = await reconcile_heavy_scope(
            rows, _observer(PresenceState.ABSENT), lifecycle,
        )

        assert [r.action for r in results] == [
            ReconcileAction.WRITE_FAILED, ReconcileAction.WROTE_OFF,
        ]
        assert lifecycle.mark_calls == ["good"]

    async def test_observer_raising_becomes_indeterminate(self):
        """The injected observer is expected to be total, but the reconciler
        does not depend on it: a raising observer must not abort the scope."""

        async def exploding(workload_name, *, timeout=10.0):
            raise RuntimeError("observer blew up")

        lifecycle = _RecordingLifecycle()
        (result,) = await reconcile_heavy_scope(
            [_Row(runtime_status="RUNNING")], exploding, lifecycle,
        )

        assert result.action is ReconcileAction.NO_WRITE_INDETERMINATE
        assert "RuntimeError" in result.diagnostic
        assert "observer blew up" in result.diagnostic
        assert lifecycle.mark_calls == []

    async def test_one_raising_observer_does_not_starve_the_rest(self):
        async def flaky(workload_name, *, timeout=10.0):
            if workload_name == "boom":
                raise ConnectionError("refused")
            return _obs(PresenceState.ABSENT, name=workload_name)

        rows = [
            _Row(runtime_profile_id="p-boom", container_name="boom"),
            _Row(runtime_profile_id="p-ok", container_name="ok"),
        ]
        lifecycle = _RecordingLifecycle()

        results = await reconcile_heavy_scope(rows, flaky, lifecycle)

        assert [r.action for r in results] == [
            ReconcileAction.NO_WRITE_INDETERMINATE, ReconcileAction.WROTE_OFF,
        ]

    async def test_empty_scope_is_a_noop(self):
        lifecycle = _RecordingLifecycle()
        assert await reconcile_heavy_scope([], _observer(PresenceState.ABSENT),
                                           lifecycle) == ()
        assert lifecycle.mark_calls == []


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------

class TestConcurrency:

    async def test_scope_costs_one_timeout_not_n(self):
        """N slow observations must overlap. Serial execution of 8 x 0.10s
        would take ~0.80s; concurrent takes ~0.10s."""
        delay = 0.10
        rows = [_Row(runtime_profile_id=f"p{i}", container_name=f"c{i}")
                for i in range(8)]

        async def slow(workload_name, *, timeout=10.0):
            await asyncio.sleep(delay)
            return _obs(PresenceState.ALIVE, name=workload_name, instance_id=ID_A)

        started = time.perf_counter()
        results = await reconcile_heavy_scope(rows, slow, _RecordingLifecycle())
        elapsed = time.perf_counter() - started

        assert len(results) == 8
        assert elapsed < delay * 4, (
            f"observations did not overlap: {elapsed:.3f}s for 8 x {delay}s"
        )

    async def test_concurrency_is_bounded(self):
        """The bound is honoured, so a large scope cannot open unbounded
        sockets at once."""
        peak = 0
        current = 0

        async def counting(workload_name, *, timeout=10.0):
            nonlocal peak, current
            current += 1
            peak = max(peak, current)
            await asyncio.sleep(0.01)
            current -= 1
            return _obs(PresenceState.ALIVE, name=workload_name, instance_id=ID_A)

        rows = [_Row(runtime_profile_id=f"p{i}", container_name=f"c{i}")
                for i in range(10)]

        await reconcile_heavy_scope(
            rows, counting, _RecordingLifecycle(), max_concurrent=3,
        )
        assert peak <= 3

    async def test_results_follow_input_order_not_completion_order(self):
        """Concurrency must not scramble the mapping of result to row."""

        async def staggered(workload_name, *, timeout=10.0):
            # First row is slowest, so completion order reverses input order.
            await asyncio.sleep(0.03 if workload_name == "c0" else 0.001)
            return _obs(PresenceState.ALIVE, name=workload_name, instance_id=ID_A)

        rows = [_Row(runtime_profile_id=f"p{i}", container_name=f"c{i}")
                for i in range(4)]

        results = await reconcile_heavy_scope(rows, staggered,
                                              _RecordingLifecycle())
        assert [r.runtime_profile_id for r in results] == ["p0", "p1", "p2", "p3"]


# ---------------------------------------------------------------------------
# What the observer is allowed to see
# ---------------------------------------------------------------------------

class TestObserverInterface:

    async def test_observer_receives_only_the_workload_name(self):
        """M5: the reconciler hands over a workload name and a timeout —
        never a profile id, a device, or an agent address."""
        seen: list[dict] = []
        row = _Row(runtime_profile_id="vllm-qwen32b-fp4",
                   container_name="vllm_qwen32b", runtime_status="RUNNING")

        await reconcile_heavy_scope(
            [row], _observer(PresenceState.ABSENT, seen=seen),
            _RecordingLifecycle(), timeout=2.5,
        )

        assert seen == [{"workload_name": "vllm_qwen32b", "timeout": 2.5}]
        assert "vllm-qwen32b-fp4" not in seen[0].values()

    async def test_timeout_is_forwarded_to_every_observation(self):
        seen: list[dict] = []
        rows = [_Row(runtime_profile_id=f"p{i}", container_name=f"c{i}")
                for i in range(3)]

        await reconcile_heavy_scope(
            rows, _observer(PresenceState.ALIVE, seen=seen),
            _RecordingLifecycle(), timeout=1.25,
        )
        assert [s["timeout"] for s in seen] == [1.25, 1.25, 1.25]


# ---------------------------------------------------------------------------
# Result shape and summary
# ---------------------------------------------------------------------------

class TestResultShape:

    def test_result_carries_the_documented_fields(self):
        assert set(RowReconcileResult.__dataclass_fields__) == {
            "runtime_profile_id", "persisted_status", "presence",
            "instance_id", "action", "diagnostic",
        }

    def test_actions_are_the_documented_set(self):
        assert {a.value for a in ReconcileAction} == {
            "WROTE_OFF", "NOOP_OFF", "NO_WRITE_ALIVE",
            "NO_WRITE_INDETERMINATE", "NO_WORKLOAD", "WRITE_FAILED",
        }

    async def test_one_result_per_input_row(self):
        rows = [_Row(runtime_profile_id=f"p{i}", container_name=f"c{i}")
                for i in range(5)]
        results = await reconcile_heavy_scope(
            rows, _observer(PresenceState.ALIVE, instance_id=ID_A),
            _RecordingLifecycle(),
        )
        assert len(results) == len(rows)

    def test_summary_reports_every_action_including_zeros(self):
        """A zero that is printed is evidence; a missing key is not."""
        counts = summarize([
            RowReconcileResult("a", "RUNNING", PresenceState.ABSENT, None,
                               ReconcileAction.WROTE_OFF),
            RowReconcileResult("b", "OFF", PresenceState.ABSENT, None,
                               ReconcileAction.NOOP_OFF),
        ])
        assert counts == {
            "WROTE_OFF": 1, "NOOP_OFF": 1, "NO_WRITE_ALIVE": 0,
            "NO_WRITE_INDETERMINATE": 0, "NO_WORKLOAD": 0, "WRITE_FAILED": 0,
        }


# ---------------------------------------------------------------------------
# Device neutrality (M5), checked structurally
# ---------------------------------------------------------------------------

class TestDeviceNeutrality:

    MODULE = (
        Path(__file__).resolve().parents[1] / "core" / "_reconciler.py"
    )

    def _imports(self) -> set[str]:
        tree = ast.parse(self.MODULE.read_text(encoding="utf-8"))
        mods: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                mods.add(node.module or "")
        return mods

    def test_reconciler_imports_no_configuration(self):
        """It must be impossible for the reconciler to learn an agent address."""
        for mod in self._imports():
            assert "config" not in mod, f"reconciler imports config: {mod}"
            assert "service" not in mod, f"reconciler imports service: {mod}"
            assert not mod.startswith("Gepetto.EC.registry"), (
                f"reconciler imports the Registry: {mod}"
            )

    def test_reconciler_source_names_no_device_or_agent(self):
        source = self.MODULE.read_text(encoding="utf-8").lower()
        for word in ("agent_url", "spark", "internal_2", "docker", "ollama"):
            assert word not in source, f"device vocabulary leaked in: {word}"
