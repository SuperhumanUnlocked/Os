"""Static guards for the RuntimeLaunch transport boundary.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

import json
from pathlib import Path

import pytest

pytestmark = [
    pytest.mark.tier_b,
    pytest.mark.os_organism_proof("ec_ui.router_launch.wiring"),
]

ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "os_organism" / "EC" / "ui"


def _read(relative: str) -> str:
    return (UI / relative).read_text(encoding="utf-8")


# BL-185 AP-4c-2: the served UI is the ES module graph that `js/app/entry.js`
# boots. The runtime/chat panels these guards used to read are dead files
# (retired at AP-9); every guard below reads the served module that now owns
# the same behaviour, with the same literals wherever they survived the move.
_RUNTIME_VIEW = "js/views/runtime/runtime-view.js"


def test_runtime_specs_expose_exactly_one_heavy_parameter():
    specs = json.loads(_read("config/runtime_specs.v0.json"))
    for runtime in specs["runtimes"]:
        if runtime["id"] in {"vllm", "tensorrt"}:
            params = [p["id"] for group in runtime["groups"] for p in group["params"]]
            assert params == ["kv_cache_budget"]
            assert [p["type"] for group in runtime["groups"] for p in group["params"]] == ["select"]
    encoded = json.dumps(specs)
    for retired in ("runtime_templates", "max_context", "kv_cache_dtype", "worker_context"):
        assert retired not in encoded


# ---------------------------------------------------------------------------
# BL-143 AP-3 WO-9b — the workbench renders control truth, never derives it
# ---------------------------------------------------------------------------
#
# These are static guards, like the one above: they read the shipped JS as
# text. Node contract tests execute the served modules; these wiring guards
# separately pin the relevant source boundaries. What they can do is
# prevent the specific regressions AP-3 exists to remove from creeping back,
# which is the property worth pinning.

_STORE = "js/services/runtime-status-store.js"


def test_running_is_a_first_class_state_everywhere_it_is_read():
    """HeavyState.RUNNING was absent from every state set and from the status
    switch, so a re-acquired runtime read as inactive and Start stayed enabled
    over a live process."""
    store = _read(_STORE)
    panel = _read(_RUNTIME_VIEW)
    # The three sets that decide "is this runtime up".
    for marker in (
        "const RSS_ACTIVE_STATES",
        "const RSS_RECONCILE_STATES",
        "const RSS_HEAVY_ATTRIBUTED_STATES",
    ):
        block = store.split(marker, 1)[1].split("]", 1)[0]
        assert "'RUNNING'" in block, marker
    # And the operator-facing text: no more falling through to the raw token.
    assert "case 'RUNNING':" in panel


def test_heavy_staleness_is_measured_on_the_heavy_lane_only():
    """A healthy Ollama daemon says nothing about whether the control axis on
    screen is current; it used to be enough to mark the snapshot LIVE."""
    store = _read(_STORE)
    assert "heavyR.ok || ollamaR.ok" not in store
    assert store.count("heavyR.ok ? RSS_QUALITY_LIVE : RSS_QUALITY_STALE") == 2


# ---------------------------------------------------------------------------
# BL-143 AP-X WO-14a — smoke finding 3, pinned
# ---------------------------------------------------------------------------
#
# Same nature as the guards above: a static read of the shipped JS. It cannot
# execute the workbench, so it cannot prove it behaves — what it pins is that
# the regression the 2026-09-05 smoke found stays fixed.


def test_preview_is_renewed_on_refresh_and_on_recovery():
    """Finding 3: a preview cached while the Agent was down was never renewed,
    so Start kept refusing with "Device launch validation is unavailable" long
    after the Agent came back.

    Both ways the Agent returns must clear it: an operator pressing Refresh,
    and the poll simply going live again after a stale window.
    """
    view = _read(_RUNTIME_VIEW)
    assert "_renewResolvePreviews()" in view
    assert "_renewPreviewsOnRecovery()" in view

    # Wired into the refresh success path...
    refresh_body = view.split("function handleRefresh(", 1)[1].split("\n  }\n", 1)[0]
    assert "_renewResolvePreviews();" in refresh_body

    # ...and into the repaint the store already drives, edge-triggered.
    recovery = view.split("function _renewPreviewsOnRecovery() {", 1)[1].split("\n  }", 1)[0]
    assert "UNKNOWN_STATUS_STALE" in recovery
    assert "wasStale" in recovery

    # The renewal drops the stale answer before asking for a new one.
    renew = view.split("function _renewResolvePreviews() {", 1)[1].split("\n  }\n", 1)[0]
    assert "state.lastResolved = null;" in renew
    assert "executeResolvePreview(slot, rt);" in renew
