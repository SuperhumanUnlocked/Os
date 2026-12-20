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
_FACTORIES = "js/app/factories.js"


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


def test_start_and_preview_transport_only_canonical_override():
    view = _read(_RUNTIME_VIEW)
    assert "const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];" in view
    # Start and preview both send what getApiOverrides projects, and only that.
    assert view.count("const overrides = getApiOverrides(slot, rt);") == 2
    for retired in ("executeProfilePut", "updateProfile(", "safe-default", "Safe defaults"):
        assert retired not in view


def test_retired_effective_launch_presentation_is_absent():
    css = _read("css/runtime-launch.css")
    operator_surface = _read(_RUNTIME_VIEW).lower()
    for spelling in ("effective-launch", "effective_launch", "effective launch"):
        assert spelling not in operator_surface
    assert "effective-launch" not in css.lower()


def test_kv_control_is_a_selector_not_numeric_input():
    view = _read(_RUNTIME_VIEW)
    assert "const select = h('select', { id: inputId, dataset: { paramId: param.id } });" in view
    assert 'type="number"' not in view
    assert "type: 'number'" not in view


def test_runtime_client_has_no_profile_update_transport():
    client = _read("js/services/runtime-client.js")
    assert "updateProfile" not in client
    assert "method: 'PUT'" not in client


# ---------------------------------------------------------------------------
# BL-143 AP-3 WO-9b — the workbench renders control truth, never derives it
# ---------------------------------------------------------------------------
#
# These are static guards, like the five above: they read the shipped JS as
# text. Node contract tests execute the served modules; these wiring guards
# separately pin the relevant source boundaries. What they can do is
# prevent the specific regressions AP-3 exists to remove from creeping back,
# which is the property worth pinning.

_STORE = "js/services/runtime-status-store.js"
_GATING = "js/panels/runtime-control-gating.js"
_HEAVY_CLIENT = "js/services/heavy-client.js"

_UI_JS = (_STORE, _RUNTIME_VIEW, _GATING, _HEAVY_CLIENT,
          "js/services/runtime-client.js", "js/views/chat/chat-view.js")


def test_no_ui_invented_recovery_state_survives():
    """`RECOVERY_RUNNING` was a UI-only state the backend never emitted.

    It stood in for HeavyState.RUNNING while the backend had no word for the
    re-acquired runtime. The backend has one, so the invention must be gone —
    including from comments, where it would read as live vocabulary.
    """
    for path in _UI_JS:
        assert "RECOVERY_RUNNING" not in _read(path), path


def test_registry_seeding_invents_no_heavy_state():
    """The seed table may pass the registry's own words through; it may not
    translate them into a lifecycle state no producer emits."""
    store = _read(_STORE)
    assert "const seedState = { RUNNING: 'RUNNING', LOADING: 'STARTING', ERROR: 'ERROR' };" in store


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


def test_buttons_are_gated_by_backend_can_flags_only():
    """One helper, reading can_* and nothing else."""
    gating = _read(_GATING)
    assert "h.canStart === true" in gating
    assert "h.canStop === true" in gating
    assert "h.canRefresh === true" in gating
    # Both paint paths (first render and live repaint) go through it — no
    # second ladder to diverge — and the served wiring hands over the module.
    assert _read(_RUNTIME_VIEW).count("const gate = controlGating.decide(heavy, opts);") == 2
    assert "controlGating: RuntimeControlGating," in _read(_FACTORIES)


def test_no_state_name_ladder_remains_in_any_button_path():
    """The retired derivations, named individually so a partial revert fails."""
    view = _read(_RUNTIME_VIEW)
    for retired in (
        "let startDisabled",
        "let stopDisabled",
        "let stopLabel",
        "Recovery stop",
    ):
        assert retired not in view, retired


def test_control_state_is_rendered_over_lifecycle_state():
    """control_state / readiness / instance_id must reach the operator: they
    are what decides whether commands are offered, and none of them is
    visible in `state`."""
    view = _read(_RUNTIME_VIEW)
    assert "renderControlAxis" in view
    assert "control-state" in view
    assert "control-readiness" in view
    assert "control-instance" in view
    # An UNRESOLVED scope must be visible even while `state` reads STOPPED.
    assert "'UNRESOLVED'" in view
    assert "'RECONCILING'" in view


def test_refresh_is_wired_as_a_third_control_operation():
    client = _read(_HEAVY_CLIENT)
    view = _read(_RUNTIME_VIEW)
    assert "async refresh()" in client
    assert "'/api/heavy/refresh'" in client
    assert "heavyClient.refresh && (() => heavyClient.refresh())," in view
    assert "handleRefresh" in view
    assert "btn-refresh-" in view


def test_error_paths_read_the_server_detail():
    """FastAPI answers a refusal as {"detail": <reason>}. The old client built
    an Error from the status code alone (load) or read a key FastAPI never
    sends (stop), so every refusal reason was discarded in transit."""
    client = _read(_HEAVY_CLIENT)
    assert "data.detail" in client
    assert "_errorFromResponse" in client
    # All three commands must go through it.
    assert client.count("await this._errorFromResponse(response") == 3
    # The invented literal is gone.
    assert "new Error('Another operation in progress')" not in client
    # And the view shows what came back rather than a fixed string.
    view = _read(_RUNTIME_VIEW)
    assert "commandFailureText(" in view
    assert "error.detail" in view


def test_stop_reason_is_surfaced_even_on_success():
    """`ok: true` does not mean "gone": an unverified stop reports through
    `reason`, and the response used to be discarded entirely."""
    view = _read(_RUNTIME_VIEW)
    assert "heavyClient.stop && (() => heavyClient.stop())," in view
    assert "if (body && body.reason) {" in view


def test_heavy_staleness_is_measured_on_the_heavy_lane_only():
    """A healthy Ollama daemon says nothing about whether the control axis on
    screen is current; it used to be enough to mark the snapshot LIVE."""
    store = _read(_STORE)
    assert "heavyR.ok || ollamaR.ok" not in store
    assert store.count("heavyR.ok ? RSS_QUALITY_LIVE : RSS_QUALITY_STALE") == 2


def test_gating_helper_is_loaded_before_its_consumers():
    """No build step: the module graph is the dependency order. index.html runs
    config.js and then exactly one module, whose factories import the gating
    module and hand it to the Runtime view (no global, no script order)."""
    html = _read("index.html")
    assert html.count("<script") == 2
    assert html.index('<script src="config.js"></script>') < html.index(
        '<script type="module" src="js/app/entry.js"></script>')
    factories = _read(_FACTORIES)
    assert "import { RuntimeControlGating } from '../panels/runtime-control-gating.js';" in factories
    assert "controlGating: RuntimeControlGating," in factories


# ---------------------------------------------------------------------------
# BL-143 AP-X WO-14a — the four smoke findings, pinned
# ---------------------------------------------------------------------------
#
# Same nature as the guards above: static reads of the shipped JS. They cannot
# execute the workbench, so they cannot prove it behaves — what they pin is
# that each specific regression the 2026-09-05 smoke found stays fixed.

_CHAT_VIEW = "js/views/chat/chat-view.js"
_CHAT_CSS = "css/chat.css"
_LAUNCH_CSS = "css/runtime-launch.css"


def test_no_second_status_readout_beneath_the_start_button():
    """Keep the status in Active Profile without duplicating it below Start."""
    for path in (_RUNTIME_VIEW, _LAUNCH_CSS):
        assert "state-text-inline" not in _read(path), path

    # The surviving readout, and the block it belongs to, are untouched.
    view = _read(_RUNTIME_VIEW)
    assert "h('span', { class: 'state-text' })" in view
    assert "runtime-state-display" in view
    assert "Active Profile:" in view
    assert "renderControlAxis" in view


def test_refusal_feedback_is_not_rendered_beneath_the_start_button():
    """A refusal belongs to its originating runtime's permanently visible card body."""
    view = _read(_RUNTIME_VIEW)
    feedback = view.split("function showFeedback(", 1)[1].split("\n  }\n", 1)[0]
    cached = view.split("function _paintCachedFeedback(", 1)[1].split("\n  }\n", 1)[0]
    painter = view.split("function _paintFeedback(", 1)[1].split("\n  }\n", 1)[0]
    # F167-26 removed the outer disclosure. Only nested parameter groups may fold.
    card = view.split("function _renderClientCard(", 1)[1].split("\n  }\n", 1)[0]
    assert "const content = h('div'," in card
    assert "r.header = h('header'," in card
    assert "_renderStatusStrip(slot, rt, r)), r.body);" in card
    assert "}, r.buttons, content);" in card
    assert "h('details'," not in card
    assert "_feedbackKey(slot, rt," in feedback
    assert "feedbackState.set(key, entry);" in feedback
    assert "_paintCachedFeedback();" in feedback
    assert "_paintFeedback(entry);" in cached
    assert "const r = refs.get(entry.slot);" in painter
    assert "r.rt !== entry.rt" in painter
    assert "r.profileSelector.parentNode.insertBefore(fb, r.profileSelector.nextSibling);" in painter
    assert "text: entry.message" in painter
    assert "r.body.insertBefore(fb, r.body.firstChild);" in painter
    # Still reading the server's own words (WO-9b), not a fixed string.
    assert "commandFailureText(verb, error)" in view
    assert "error.detail" in view
    assert "if (body && body.reason) {" in view
    # And never mounted into the button row.
    for owner in (feedback, cached, painter):
        assert "runtime-buttons" not in owner
        assert "r.buttons" not in owner


def test_chat_load_indicator_reads_the_backend_state_vocabulary():
    """Finding 2: the chat status light stopped blinking when WO-9b retired the
    derived UI states it keyed off.

    The fix keys on the three states the Router actually emits while a runtime
    comes up — no derived state is reintroduced, and READY is stated explicitly
    rather than implied by the absence of a class.
    """
    renderer = _read(_CHAT_VIEW)
    assert "const LOADING_STATES = ['STARTING', 'CHECKING', 'WARMING'];" in renderer
    assert "lamp.classList.toggle('lamp-loading', LOADING_STATES.includes(state));" in renderer
    assert "lamp.classList.toggle('lamp-steady', state === 'READY');" in renderer

    css = _read(_CHAT_CSS)
    assert ".status-lamp.lamp-loading" in css
    assert "@keyframes chat-lamp-blink" in css

    # No UI-invented state came back with it.
    assert "RECOVERY_RUNNING" not in renderer


def test_chat_status_is_fed_from_the_store_without_a_new_poll():
    """The indicator must derive from the shared snapshot, not from a private
    timer — ChatView is a pure consumer of the store (WO-9b)."""
    view = _read(_CHAT_VIEW)
    assert "_onStoreStatus" in view
    assert "health_checks: heavy.healthChecks || null," in view, (
        "the renderer reads health_checks; the derived view must carry it"
    )
    # Status arrives only through the store subscription...
    assert "unsubscribeStore = runtimeStore.subscribe(() => { if (_active()) _onStoreStatus(); });" in view
    # ...and the view's own intervals (copy reset, worker elapsed counter,
    # pending-resume driver) are exactly three, none of which reads status.
    blocks = view.split("p.setInterval(")[1:]
    assert len(blocks) == 3
    for block in blocks:
        body = block.split("}, ", 1)[0]
        assert "_onStoreStatus" not in body and "runtimeStore" not in body and "pokePoll" not in body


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


def test_start_says_validating_instead_of_unavailable():
    """Finding 3, operator-facing half. The GATE is unchanged — server truth
    still decides and no Start goes out without a validated preview — but a
    missing preview is a wait, not a dead end, so it reads as one."""
    view = _read(_RUNTIME_VIEW)
    assert "Validating launch parameters" in view
    assert "Device launch validation is unavailable" not in view
    # The gate condition itself is untouched.
    assert (
        "if (!state || !state.lastResolved || state.lastResolved.status !== 'ok'\n"
        "        || state.lastResolved.validated !== true) {"
    ) in view


def test_control_diagnostic_is_rendered_only_while_unresolved():
    """Finding 4: the UNRESOLVED reason existed on the manager and on the
    refresh response, so an operator who had not just pressed Refresh could see
    THAT the scope was unresolved and never why."""
    store = _read(_STORE)
    assert "controlDiagnostic: status.control_diagnostic ?? null," in store

    view = _read(_RUNTIME_VIEW)
    assert "control-diagnostic" in view
    # Rendered on first paint and on the live repaint.
    assert view.count("control === 'UNRESOLVED' && heavy.controlDiagnostic") == 2

    # Repainted live, and REMOVED when the scope resolves: the reason must not
    # outlive the state it explains.
    repaint = view.split("function _updateControlAxisDisplay() {", 1)[1].split("\n  }\n", 1)[0]
    assert "} else if (diag) {\n        _detach(diag);" in repaint

    assert ".control-axis .control-diagnostic" in _read(_LAUNCH_CSS)


def test_the_control_axis_still_carries_everything_it_carried_before():
    """Additive, not a redesign: the AP-3 readout is unchanged and the
    diagnostic joins it."""
    for field in ("control_state", "readiness", "instance_id",
                  "can_start", "can_stop", "can_refresh",
                  "control_diagnostic"):
        assert f"status.{field}" in _read(_STORE), field
