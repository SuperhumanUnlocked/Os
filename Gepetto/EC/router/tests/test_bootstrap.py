"""
---
Header_Standard: "V1.4"
Title: "S2 Bootstrap Stale-State Cleanup Tests"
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
  Tests for cleanup_stale_runtime_state (BL-051 AP-7 7-ε, Concept §2.5).
  Covers per-state probe outcomes, exception-tolerance, counter accuracy,
  and the conservative "only confirmed-False demotes" contract. Probe is
  monkey-patched at the bootstrap-module import site.
DocID: "bl051-ap7-epsilon-test-bootstrap-001"
Visibility: "Visible"
DependsOn:
  - "pip:pytest"
---

Tests for cleanup_stale_runtime_state.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import List

import pytest

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.router import bootstrap as bootstrap_module


# ---------------------------------------------------------------------------
# Fakes & helpers
# ---------------------------------------------------------------------------

class _FakeRegistryStore:
    """Stand-in for RegistryStore exposing only list_instances()."""

    def __init__(self, instances: List[RuntimeInstance]) -> None:
        self._instances = list(instances)

    def list_instances(self) -> List[RuntimeInstance]:
        return list(self._instances)


class _FakeLifecycleStore:
    """Stand-in for RuntimeLifecycleStore capturing mark_runtime_off calls."""

    def __init__(self, *, raise_on_mark: Exception | None = None) -> None:
        self.mark_calls: list[str] = []
        self.raise_on_mark = raise_on_mark

    def mark_runtime_off(self, runtime_profile_id: str) -> bool:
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


def _patch_probe(monkeypatch, *, returns=None, side_effect=None):
    """Install a deterministic fake probe at the bootstrap import site.

    The probe is awaited by the cleanup loop, so the fake must be async.
    `returns` may be a single value or a list (consumed in order).
    `side_effect` may be a single Exception or a list (consumed in order).
    """
    if side_effect is not None and returns is not None:
        raise ValueError("pass either returns or side_effect, not both")

    if isinstance(returns, list):
        seq = list(returns)

        async def fake(agent_url, container_name, timeout=10.0):
            if not seq:
                raise AssertionError("probe called more times than configured")
            return seq.pop(0)
    elif isinstance(side_effect, list):
        seq = list(side_effect)

        async def fake(agent_url, container_name, timeout=10.0):
            if not seq:
                raise AssertionError("probe called more times than configured")
            exc = seq.pop(0)
            raise exc
    elif side_effect is not None:
        async def fake(agent_url, container_name, timeout=10.0):
            raise side_effect
    else:
        async def fake(agent_url, container_name, timeout=10.0):
            return returns

    monkeypatch.setattr(bootstrap_module, "is_container_running", fake)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestCleanupStaleRuntimeState:
    """cleanup_stale_runtime_state probe + counter contract."""

    @pytest.mark.asyncio
    async def test_empty_registry_returns_zero_counters(self, monkeypatch):
        """No instances → all counters zero, probe never called."""
        registry = _FakeRegistryStore([])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, returns=False)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters == {
            "checked": 0,
            "marked_off": 0,
            "left_running": 0,
            "probe_failed": 0,
            "missing_container_name": 0,
            "skipped_status": 0,
        }
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_off_status_is_skipped_not_probed(self, monkeypatch):
        """OFF rows count as skipped_status; probe is not invoked."""
        inst = _make_instance(runtime_status="OFF")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        # If probe is called for an OFF row, this raises.
        async def boom(agent_url, container_name, timeout=10.0):
            raise AssertionError("probe must not be called for OFF status")

        monkeypatch.setattr(bootstrap_module, "is_container_running", boom)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["skipped_status"] == 1
        assert counters["checked"] == 0
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_error_status_is_skipped_not_probed(self, monkeypatch):
        """ERROR rows count as skipped_status; probe is not invoked."""
        inst = _make_instance(runtime_status="ERROR")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        async def boom(agent_url, container_name, timeout=10.0):
            raise AssertionError("probe must not be called for ERROR status")

        monkeypatch.setattr(bootstrap_module, "is_container_running", boom)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["skipped_status"] == 1
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_loading_dead_container_is_demoted(self, monkeypatch):
        """LOADING + probe False → mark_runtime_off + marked_off counter."""
        inst = _make_instance(runtime_status="LOADING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, returns=False)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["checked"] == 1
        assert counters["marked_off"] == 1
        assert counters["left_running"] == 0
        assert counters["probe_failed"] == 0
        assert lifecycle.mark_calls == [inst.runtime_profile_id]

    @pytest.mark.asyncio
    async def test_running_dead_container_is_demoted(self, monkeypatch):
        """RUNNING + probe False → mark_runtime_off."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, returns=False)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["marked_off"] == 1
        assert lifecycle.mark_calls == [inst.runtime_profile_id]

    @pytest.mark.asyncio
    async def test_running_live_container_is_left_alone(self, monkeypatch):
        """RUNNING + probe True → left_running, no demote."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, returns=True)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["checked"] == 1
        assert counters["left_running"] == 1
        assert counters["marked_off"] == 0
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_probe_returns_none_is_left_alone(self, monkeypatch):
        """Probe None (indeterminate) → probe_failed, no demote."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, returns=None)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["probe_failed"] == 1
        assert counters["marked_off"] == 0
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_probe_raises_is_left_alone(self, monkeypatch):
        """Probe raising any Exception → probe_failed, loop continues, no demote."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()
        _patch_probe(monkeypatch, side_effect=RuntimeError("boom"))

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["probe_failed"] == 1
        assert counters["marked_off"] == 0
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_missing_container_name_is_left_alone(self, monkeypatch):
        """RUNNING + container_name=None → missing_container_name, no probe call."""
        inst = _make_instance(runtime_status="RUNNING", container_name=None)
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        async def boom(agent_url, container_name, timeout=10.0):
            raise AssertionError("probe must not be called when container_name is missing")

        monkeypatch.setattr(bootstrap_module, "is_container_running", boom)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["checked"] == 1
        assert counters["missing_container_name"] == 1
        assert counters["marked_off"] == 0
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_empty_container_name_treated_as_missing(self, monkeypatch):
        """Empty-string container_name behaves like None."""
        inst = _make_instance(runtime_status="RUNNING", container_name="")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        async def boom(agent_url, container_name, timeout=10.0):
            raise AssertionError("probe must not be called for empty container_name")

        monkeypatch.setattr(bootstrap_module, "is_container_running", boom)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["missing_container_name"] == 1
        assert lifecycle.mark_calls == []

    @pytest.mark.asyncio
    async def test_mark_off_failure_counts_as_probe_failed(self, monkeypatch):
        """If mark_runtime_off raises, the row is counted as probe_failed,
        not marked_off, and the loop continues."""
        inst_a = _make_instance(
            runtime_profile_id="vllm-a", runtime_status="RUNNING",
        )
        inst_b = _make_instance(
            runtime_profile_id="vllm-b", runtime_status="RUNNING",
        )
        registry = _FakeRegistryStore([inst_a, inst_b])
        # First mark_off raises, second succeeds — but with raise_on_mark
        # always raising, both will fail. Use a counter-style fake instead:
        marks: list[str] = []
        call_count = {"n": 0}

        def mark_off(profile_id: str) -> bool:
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("db locked")
            marks.append(profile_id)
            return True

        lifecycle = _FakeLifecycleStore()
        lifecycle.mark_runtime_off = mark_off  # type: ignore[assignment]

        _patch_probe(monkeypatch, returns=False)

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters["checked"] == 2
        assert counters["marked_off"] == 1
        assert counters["probe_failed"] == 1
        assert marks == ["vllm-b"]

    @pytest.mark.asyncio
    async def test_mixed_population_counters_are_accurate(self, monkeypatch):
        """Six instances in five different states → counter sums match contract."""
        inst_off = _make_instance(
            runtime_profile_id="off-1", runtime_status="OFF",
        )
        inst_error = _make_instance(
            runtime_profile_id="err-1", runtime_status="ERROR",
        )
        inst_dead = _make_instance(
            runtime_profile_id="dead-1", runtime_status="LOADING",
        )
        inst_alive = _make_instance(
            runtime_profile_id="alive-1", runtime_status="RUNNING",
        )
        inst_indeterminate = _make_instance(
            runtime_profile_id="indet-1", runtime_status="RUNNING",
        )
        inst_no_name = _make_instance(
            runtime_profile_id="noname-1",
            runtime_status="RUNNING",
            container_name=None,
        )
        registry = _FakeRegistryStore([
            inst_off, inst_error, inst_dead, inst_alive,
            inst_indeterminate, inst_no_name,
        ])
        lifecycle = _FakeLifecycleStore()

        # Probe order matches list_instances order: OFF/ERROR are skipped
        # before probe; the remaining stale rows are dead-1, alive-1,
        # indet-1 (noname-1 short-circuits on missing container_name).
        _patch_probe(monkeypatch, returns=[False, True, None])

        counters = await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert counters == {
            "checked": 4,
            "marked_off": 1,
            "left_running": 1,
            "probe_failed": 1,
            "missing_container_name": 1,
            "skipped_status": 2,
        }
        # Sanity: every row accounted for.
        total = (
            counters["checked"] + counters["skipped_status"]
        )
        assert total == 6
        assert lifecycle.mark_calls == ["dead-1"]

    @pytest.mark.asyncio
    async def test_probe_timeout_is_passed_through(self, monkeypatch):
        """The probe_timeout argument is forwarded to is_container_running."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        captured: dict = {}

        async def fake(agent_url, container_name, timeout=10.0):
            captured["timeout"] = timeout
            return True

        monkeypatch.setattr(bootstrap_module, "is_container_running", fake)

        await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000", probe_timeout=2.5,
        )

        assert captured["timeout"] == 2.5

    @pytest.mark.asyncio
    async def test_default_probe_timeout_is_three_seconds(self, monkeypatch):
        """Without an explicit probe_timeout, the 3.0s default is used."""
        inst = _make_instance(runtime_status="RUNNING")
        registry = _FakeRegistryStore([inst])
        lifecycle = _FakeLifecycleStore()

        captured: dict = {}

        async def fake(agent_url, container_name, timeout=10.0):
            captured["timeout"] = timeout
            return True

        monkeypatch.setattr(bootstrap_module, "is_container_running", fake)

        await bootstrap_module.cleanup_stale_runtime_state(
            registry, lifecycle, "http://agent:8000",
        )

        assert captured["timeout"] == bootstrap_module.BOOTSTRAP_PROBE_TIMEOUT_SECONDS
        assert captured["timeout"] == 3.0
