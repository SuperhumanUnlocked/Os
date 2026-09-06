"""Static guards for the RuntimeLaunch transport boundary."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "Gepetto" / "EC" / "ui"


def _read(relative: str) -> str:
    return (UI / relative).read_text(encoding="utf-8")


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
    overrides = _read("js/panels/runtime-launch-overrides.js")
    panel = _read("js/panels/runtime-launch-panel.js")
    assert "const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];" in overrides
    assert "const overrides = this.getApiOverrides(slot, runtimeId);" in panel
    for retired in ("executeProfilePut", "updateProfile(", "safe-default", "Safe defaults"):
        assert retired not in overrides + panel


def test_retired_effective_launch_presentation_is_absent():
    renderer = _read("js/panels/runtime-launch-renderer.js")
    overrides = _read("js/panels/runtime-launch-overrides.js")
    panel = _read("js/panels/runtime-launch-panel.js")
    css = _read("css/runtime-launch.css")
    operator_surface = (renderer + overrides + panel).lower()
    for spelling in ("effective-launch", "effective_launch", "effective launch"):
        assert spelling not in operator_surface
    assert "effective-launch" not in css.lower()


def test_kv_control_is_a_selector_not_numeric_input():
    renderer = _read("js/panels/runtime-launch-renderer.js")
    assert '<select id="${inputId}"' in renderer
    assert 'type="number"' not in renderer


def test_runtime_client_has_no_profile_update_transport():
    client = _read("js/services/runtime-client.js")
    assert "updateProfile" not in client
    assert "method: 'PUT'" not in client


# ---------------------------------------------------------------------------
# BL-143 AP-3 WO-9b — the workbench renders control truth, never derives it
# ---------------------------------------------------------------------------
#
# These are static guards, like the five above: they read the shipped JS as
# text. They cannot prove the UI behaves correctly — no gate executes this
# JavaScript (the .test.js files run under no runner). What they CAN do is
# prevent the specific regressions AP-3 exists to remove from creeping back,
# which is the property worth pinning.

_STORE = "js/services/runtime-status-store.js"
_PANEL = "js/panels/runtime-launch-panel.js"
_RENDERER = "js/panels/runtime-launch-renderer.js"
_GATING = "js/panels/runtime-control-gating.js"
_HEAVY_CLIENT = "js/services/heavy-client.js"

_UI_JS = (_STORE, _PANEL, _RENDERER, _GATING, _HEAVY_CLIENT,
          "js/services/runtime-client.js")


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
    panel = _read(_PANEL)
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
    # Both paint paths go through it — no second ladder to diverge.
    assert "RuntimeControlGating.decide(" in _read(_PANEL)
    assert "RuntimeControlGating.decide(" in _read(_RENDERER)


def test_no_state_name_ladder_remains_in_any_button_path():
    """The retired derivations, named individually so a partial revert fails."""
    panel = _read(_PANEL)
    renderer = _read(_RENDERER)
    for retired in (
        "let startDisabled",
        "let stopDisabled",
        "let stopLabel",
        "Recovery stop",
    ):
        assert retired not in panel, retired
        assert retired not in renderer, retired


def test_control_state_is_rendered_over_lifecycle_state():
    """control_state / readiness / instance_id must reach the operator: they
    are what decides whether commands are offered, and none of them is
    visible in `state`."""
    renderer = _read(_RENDERER)
    panel = _read(_PANEL)
    assert "renderControlAxis" in renderer
    assert "control-state" in renderer
    assert "control-readiness" in renderer
    assert "control-instance" in renderer
    # An UNRESOLVED scope must be visible even while `state` reads STOPPED.
    assert "'UNRESOLVED'" in panel
    assert "'RECONCILING'" in panel


def test_refresh_is_wired_as_a_third_control_operation():
    client = _read(_HEAVY_CLIENT)
    panel = _read(_PANEL)
    renderer = _read(_RENDERER)
    assert "async refresh()" in client
    assert "'/api/heavy/refresh'" in client
    assert "this.heavyClient.refresh()" in panel
    assert "handleRefresh" in panel
    assert "btn-refresh-" in renderer
    assert "btn-refresh-" in panel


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
    # And the panel shows what came back rather than a fixed string.
    panel = _read(_PANEL)
    assert "_commandFailureText" in panel
    assert "error.detail" in panel or "e.detail" in panel


def test_stop_reason_is_surfaced_even_on_success():
    """`ok: true` does not mean "gone": an unverified stop reports through
    `reason`, and the response used to be discarded entirely."""
    panel = _read(_PANEL)
    assert "result.reason" in panel
    assert "const result = await this.heavyClient.stop();" in panel


def test_heavy_staleness_is_measured_on_the_heavy_lane_only():
    """A healthy Ollama daemon says nothing about whether the control axis on
    screen is current; it used to be enough to mark the snapshot LIVE."""
    store = _read(_STORE)
    assert "heavyR.ok || ollamaR.ok" not in store
    assert store.count("heavyR.ok ? RSS_QUALITY_LIVE : RSS_QUALITY_STALE") == 2


def test_control_axis_passes_through_the_store_untouched():
    store = _read(_STORE)
    for field in ("control_state", "readiness", "instance_id",
                  "can_start", "can_stop", "can_refresh"):
        assert f"status.{field}" in store, field


def test_gating_helper_is_loaded_before_its_consumers():
    """No build step: order in index.html is the dependency graph."""
    html = _read("index.html")
    gating = html.index("runtime-control-gating.js")
    assert gating < html.index("runtime-launch-renderer.js")
    assert gating < html.index("runtime-launch-panel.js")


# ---------------------------------------------------------------------------
# BL-143 AP-X WO-14a — the four smoke findings, pinned
# ---------------------------------------------------------------------------
#
# Same nature as the guards above: static reads of the shipped JS. They cannot
# execute the workbench, so they cannot prove it behaves — what they pin is
# that each specific regression the 2026-09-05 smoke found stays fixed.

_CHAT_VIEW = "js/panels/chat-view.js"
_CHAT_RENDERER = "js/panels/chat-view-renderer.js"
_CHAT_CSS = "css/chat.css"
_LAUNCH_CSS = "css/runtime-launch.css"


def test_no_second_status_readout_beneath_the_start_button():
    """Finding 1: the pre-BL status text survived in the accordion summary,
    directly beneath the Start button, repeating verbatim what the Active
    Profile block already said a few pixels lower.

    The keeper is `.state-text` in the Active Profile block; the duplicate that
    hung off the summary is gone from markup, updater and stylesheet.
    """
    for path in (_RENDERER, _PANEL, _LAUNCH_CSS):
        assert "state-text-inline" not in _read(path), path

    # The surviving readout, and the block it belongs to, are untouched.
    renderer = _read(_RENDERER)
    assert 'class="state-text"' in renderer
    assert "runtime-state-display" in renderer
    assert "Active Profile:" in renderer
    assert "renderControlAxis" in renderer


def test_refusal_feedback_is_not_rendered_beneath_the_start_button():
    """Finding 1, the other half: removing the status block must not take the
    refusal text with it. 409 details and stop reasons stay visible — inside
    the accordion body, which the feedback path opens on its own."""
    panel = _read(_PANEL)
    assert "showFeedback" in panel
    assert "accordion.querySelector('.profile-selector')" in panel
    assert "accordion.open = true" in panel
    # Still reading the server's own words (WO-9b), not a fixed string.
    assert "_commandFailureText" in panel
    assert "result.reason" in panel
    # And never mounted into the button row.
    assert ".runtime-buttons'" not in panel.split("showFeedback")[1][:1200]


def test_chat_load_indicator_reads_the_backend_state_vocabulary():
    """Finding 2: the chat status light stopped blinking when WO-9b retired the
    derived UI states it keyed off.

    The fix keys on the three states the Router actually emits while a runtime
    comes up — no derived state is reintroduced, and READY is stated explicitly
    rather than implied by the absence of a class.
    """
    renderer = _read(_CHAT_RENDERER)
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
    # setInterval belongs to the rehydrate poll alone, which predates this WO.
    assert view.count("setInterval(") == 0


def test_preview_is_renewed_on_refresh_and_on_recovery():
    """Finding 3: a preview cached while the Agent was down was never renewed,
    so Start kept refusing with "Device launch validation is unavailable" long
    after the Agent came back.

    Both ways the Agent returns must clear it: an operator pressing Refresh,
    and the poll simply going live again after a stale window.
    """
    panel = _read(_PANEL)
    assert "renewResolvePreviews()" in panel
    assert "renewPreviewsOnRecovery()" in panel

    # Wired into the refresh success path...
    refresh_body = panel.split("async handleRefresh(", 1)[1].split("\n  async ", 1)[0]
    assert "this.renewResolvePreviews();" in refresh_body

    # ...and into the repaint the store already drives, edge-triggered.
    recovery = panel.split("renewPreviewsOnRecovery() {", 1)[1].split("\n  }", 1)[0]
    assert "UNKNOWN_STATUS_STALE" in recovery
    assert "wasStale" in recovery

    # The renewal drops the stale answer before asking for a new one.
    renew = panel.split("renewResolvePreviews() {", 1)[1].split("\n  }", 1)[0]
    assert "state.lastResolved = null;" in renew
    assert "this.executeResolvePreview(slot, rt);" in renew


def test_start_says_validating_instead_of_unavailable():
    """Finding 3, operator-facing half. The GATE is unchanged — server truth
    still decides and no Start goes out without a validated preview — but a
    missing preview is a wait, not a dead end, so it reads as one."""
    panel = _read(_PANEL)
    assert "Validating launch parameters" in panel
    assert "Device launch validation is unavailable" not in panel
    # The gate condition itself is untouched.
    assert (
        "if (state?.lastResolved?.status !== 'ok' "
        "|| state?.lastResolved?.validated !== true) {"
    ) in panel


def test_control_diagnostic_is_rendered_only_while_unresolved():
    """Finding 4: the UNRESOLVED reason existed on the manager and on the
    refresh response, so an operator who had not just pressed Refresh could see
    THAT the scope was unresolved and never why."""
    store = _read(_STORE)
    assert "controlDiagnostic: status.control_diagnostic ?? null," in store

    renderer = _read(_RENDERER)
    assert "control-diagnostic" in renderer
    assert "control === 'UNRESOLVED' && heavy.controlDiagnostic" in renderer

    # Repainted live, and REMOVED when the scope resolves: the reason must not
    # outlive the state it explains.
    panel = _read(_PANEL)
    assert "control === 'UNRESOLVED' && !!heavy.controlDiagnostic" in panel
    assert "diagEl.remove();" in panel

    assert ".control-axis .control-diagnostic" in _read(_LAUNCH_CSS)


def test_the_control_axis_still_carries_everything_it_carried_before():
    """Additive, not a redesign: the AP-3 readout is unchanged and the
    diagnostic joins it."""
    for field in ("control_state", "readiness", "instance_id",
                  "can_start", "can_stop", "can_refresh",
                  "control_diagnostic"):
        assert f"status.{field}" in _read(_STORE), field
