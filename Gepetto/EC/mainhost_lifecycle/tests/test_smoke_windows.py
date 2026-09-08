# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Windows Smoke Contract Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.SmokeWindows"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_smoke_windows.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Harness-only AC11 contract: start budget exceeds the product Heavy
#   health window, qualified representative selection, and owned cleanup
#   after an accepted /api/heavy/load.
# DocID: "ec-mainhost-lifecycle-test-smoke-windows-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Tests.SmokeWindows"]
# DependsOn: ["pip:pytest"]
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.mainhost_lifecycle.tests import smoke_windows as smoke


class TestStartBudget:
    def test_budget_exceeds_product_health_timeout(self):
        assert smoke.PRODUCT_HEAVY_HEALTH_TIMEOUT_SEC == 900
        assert smoke.PRODUCT_HEAVY_HEALTH_ATTEMPTS == 60
        assert smoke.HEAVY_START_BUDGET_SEC > smoke.PRODUCT_HEAVY_HEALTH_TIMEOUT_SEC

    def test_budget_includes_warmup_and_overhead(self):
        assert smoke.HEAVY_START_BUDGET_SEC == (
            smoke.PRODUCT_HEAVY_HEALTH_TIMEOUT_SEC
            + smoke.BOUNDED_WARMUP_SEC
            + smoke.HARNESS_START_OVERHEAD_SEC
        )


class TestRepresentativeProfile:
    def test_prefers_vllm_qwen32b_even_when_not_first(self):
        items = [
            {"id": "trt-gptoss120b"},
            {"id": "vllm-qwen32b-fp4"},
            {"id": "trt-qwen30b-moe-fp4"},
        ]
        assert smoke.select_representative_profile(items) == "vllm-qwen32b-fp4"

    def test_falls_back_to_trt_qwen30b(self):
        items = [{"id": "trt-gptoss120b"}, {"id": "trt-qwen30b-moe-fp4"}]
        assert smoke.select_representative_profile(items) == "trt-qwen30b-moe-fp4"

    def test_neither_qualified_returns_none(self):
        items = [{"id": "trt-gptoss120b"}, {"id": "vllm-llama70b-fp4"}]
        assert smoke.select_representative_profile(items) is None


class TestAc11Reacquire:
    def test_requires_same_instance_running_and_controlled(self):
        payload = {
            "instance_id": "inc-1",
            "state": "READY",
            "control_state": "CONTROLLED",
        }
        assert smoke._ac11_reacquired("inc-1", payload) is True

    def test_rejects_incarnation_change(self):
        payload = {
            "instance_id": "inc-2",
            "state": "READY",
            "control_state": "CONTROLLED",
        }
        assert smoke._ac11_reacquired("inc-1", payload) is False

    def test_rejects_uncontrolled(self):
        payload = {
            "instance_id": "inc-1",
            "state": "READY",
            "control_state": "UNRESOLVED",
        }
        assert smoke._ac11_reacquired("inc-1", payload) is False


def _patch_transport(monkeypatch, *, status_body, profiles=None, load=None, wait_after_load=None, stop=None):
    calls: list[tuple] = []

    def fake_json(url, method="GET", body=None, timeout=10.0):
        calls.append(("json", url, method, body))
        if url == smoke.ROUTER_PROFILES:
            return 200, {"profiles": profiles or []}
        if url == smoke.ROUTER_LOAD:
            assert method == "POST"
            return load if load is not None else (202, {"ok": True})
        if url == smoke.ROUTER_STOP:
            assert method == "POST"
            return stop if stop is not None else (200, {"ok": True})
        raise AssertionError(f"unexpected json {method} {url}")

    def fake_wait(url, predicate, *, timeout, interval=2.0):
        calls.append(("wait", url, timeout))
        if url == smoke.ROUTER_STATUS and timeout == 60:
            return status_body
        if url == smoke.ROUTER_STATUS and timeout == smoke.HEAVY_START_BUDGET_SEC:
            if callable(wait_after_load):
                return wait_after_load(predicate, timeout)
            raise smoke.SmokeError("unexpected load wait")
        raise AssertionError(f"unexpected wait {url} timeout={timeout}")

    monkeypatch.setattr(smoke, "_json", fake_json)
    monkeypatch.setattr(smoke, "_wait_json", fake_wait)
    return calls


class TestEstablishHeavy:
    def test_already_running_does_not_load(self, monkeypatch):
        calls = _patch_transport(
            monkeypatch,
            status_body={"state": "READY", "instance_id": "inc-1", "can_start": False},
        )
        instance, started, note = smoke.establish_heavy()
        assert (instance, started, note) == ("inc-1", False, "already RUNNING")
        assert all(item[1] != smoke.ROUTER_LOAD for item in calls)

    def test_no_qualified_profile_blocks_without_load(self, monkeypatch):
        _patch_transport(
            monkeypatch,
            status_body={"state": "STOPPED", "instance_id": None, "can_start": True},
            profiles=[{"id": "trt-gptoss120b"}],
        )
        with pytest.raises(smoke.SmokeError, match="NO_QUALIFIED_PROFILE"):
            smoke.establish_heavy()

    def test_load_timeout_issues_stop_cleanup(self, monkeypatch):
        calls = _patch_transport(
            monkeypatch,
            status_body={"state": "STOPPED", "instance_id": None, "can_start": True},
            profiles=[{"id": "vllm-qwen32b-fp4"}],
            wait_after_load=lambda predicate, timeout: (_ for _ in ()).throw(
                smoke.SmokeError("timed out waiting")
            ),
            stop=(200, {"ok": True}),
        )
        with pytest.raises(smoke.SmokeError, match="accepted load of vllm-qwen32b-fp4"):
            smoke.establish_heavy()
        assert ("json", smoke.ROUTER_LOAD, "POST", {"profile_id": "vllm-qwen32b-fp4"}) in calls
        assert ("json", smoke.ROUTER_STOP, "POST", {}) in calls

    def test_cleanup_failure_is_reported(self, monkeypatch):
        _patch_transport(
            monkeypatch,
            status_body={"state": "STOPPED", "instance_id": None, "can_start": True},
            profiles=[{"id": "trt-qwen30b-moe-fp4"}],
            wait_after_load=lambda predicate, timeout: (_ for _ in ()).throw(
                smoke.SmokeError("timed out waiting")
            ),
            stop=(409, {"detail": "still checking"}),
        )
        with pytest.raises(smoke.SmokeError, match="CLEANUP_FAILED"):
            smoke.establish_heavy()

    def test_successful_load_transfers_without_stop(self, monkeypatch):
        calls = _patch_transport(
            monkeypatch,
            status_body={"state": "STOPPED", "instance_id": None, "can_start": True},
            profiles=[{"id": "vllm-qwen32b-fp4"}],
            wait_after_load=lambda predicate, timeout: {
                "state": "READY",
                "instance_id": "inc-9",
                "control_state": "CONTROLLED",
            },
        )
        instance, started, note = smoke.establish_heavy()
        assert instance == "inc-9"
        assert started is True
        assert note == "loaded vllm-qwen32b-fp4"
        assert smoke.HEAVY_START_BUDGET_SEC in {item[2] for item in calls if item[0] == "wait"}
        assert all(item[1] != smoke.ROUTER_STOP for item in calls)

    def test_refused_load_does_not_stop(self, monkeypatch):
        calls = _patch_transport(
            monkeypatch,
            status_body={"state": "STOPPED", "instance_id": None, "can_start": True},
            profiles=[{"id": "vllm-qwen32b-fp4"}],
            load=(409, {"detail": "refused"}),
        )
        instance, started, note = smoke.establish_heavy()
        assert instance is None
        assert started is False
        assert "Heavy load refused 409" in note
        assert all(item[1] != smoke.ROUTER_STOP for item in calls)
