/*
---
Header_Standard: "V1.4"
Title: "Runtime Control Gating"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeControlGating"
FilePath: "Gepetto/EC/ui/js/panels/runtime-control-gating.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: "Single source of truth for whether the Start/Stop/Refresh controls are offerable. Reads the backend can_* flags and nothing else. BL-143 AP-3."
DocID: "bl143-ap3-runtime-control-gating-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// Why this file exists (BL-143 AP-3 concept AC7/D8).
//
// Command availability used to be a state-name ladder, written TWICE — once in
// runtime-launch-panel.js `updateButtonStates()` for the live repaint, once in
// runtime-launch-renderer.js `renderButtons()` for the initial paint — and the
// two copies had already diverged. Both re-derived control truth from lifecycle
// state names, and from UI-invented ones the backend never emits, which is a
// second answer to a question the Router already answers.
//
// The Router now publishes `can_start` / `can_stop` / `can_refresh` on
// RuntimeStatusUiDTO. Those flags are the ONLY input here. No state name is
// consulted, so a state the UI has never heard of — HeavyState.RUNNING was
// exactly that — cannot silently read as "startable" again.
//
// The only thing layered on top is transport reality:
//   * a stale snapshot means the flags describe a moment we can no longer
//     vouch for, so nothing is offered;
//   * a button with a request in flight is disabled until the poll answers.
// Both are refusals. Neither can turn a `false` flag into an enabled button.

const RCG_BUSY_LABEL = '…';   // '…' — request in flight

const RuntimeControlGating = {
  /**
   * Decide the three controls from backend truth.
   *
   * @param {object} heavy - store snapshot (`store.getActiveHeavy()`), carrying
   *   canStart / canStop / canRefresh as published by the Router.
   * @param {object} [opts]
   * @param {boolean} [opts.stale] - snapshot quality is UNKNOWN_STATUS_STALE
   * @param {Set<string>|null} [opts.busy] - control ids currently in flight
   * @returns {{start: {disabled: boolean, label: string},
   *            stop: {disabled: boolean, label: string},
   *            refresh: {disabled: boolean, label: string}}}
   */
  decide(heavy, opts = {}) {
    const stale = opts.stale === true;
    const busy = opts.busy || null;
    const h = heavy || {};

    // Fail closed on every unknown: an absent flag is not permission.
    const can = {
      start: h.canStart === true,
      stop: h.canStop === true,
      refresh: h.canRefresh === true,
    };

    const decide = (name, label) => {
      const inFlight = !!(busy && busy.has(name));
      return {
        // Order matters only for readability — all three are refusals, so no
        // combination of them can enable a control the backend refused.
        disabled: !can[name] || stale || inFlight,
        label: inFlight ? RCG_BUSY_LABEL : label,
      };
    };

    return {
      start: decide('start', 'Start'),
      stop: decide('stop', 'Stop'),
      refresh: decide('refresh', 'Refresh'),
    };
  },

  /**
   * Operator-facing account of WHY a control is unavailable — rendered as the
   * control group's title, so a disabled button is never unexplained.
   *
   * Deliberately reports the backend's own control vocabulary rather than a
   * lifecycle state name: RECONCILING and UNRESOLVED are the two reasons a
   * scope refuses a start, and neither is visible in `state`.
   */
  explain(heavy, opts = {}) {
    if (opts.stale === true) {
      return 'Status is stale — the backend did not answer. Controls are disabled.';
    }
    const h = heavy || {};
    switch (h.controlState) {
      case 'RECONCILING':
        return 'Startup reconciliation has not concluded; the Heavy scope is not yet known.';
      case 'UNRESOLVED':
        return 'The Heavy scope could not be resolved. Stop stays available; Start is refused. Refresh to re-observe.';
      case 'CONTROLLED':
        return 'The Heavy scope is resolved.';
      default:
        return 'Control state unknown.';
    }
  },
};

// Global (no ES modules / no build — loaded via ordered <script> tags).
window.RuntimeControlGating = RuntimeControlGating;
