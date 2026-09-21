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
//   * a button with a request in flight is disabled until the poll answers;
//   * BL-152 AP-4: the SELECTED PROFILE is not verified as deployed on its
//     device, so starting it would start whatever the device happens to hold.
// All three are refusals. None can turn a `false` flag into an enabled button.
//
// The deploy refusal is passed IN, exactly as `stale` and `busy` are, and for
// the same reason: `can_start` is a scope-global heavy-slot predicate — is the
// scope known, is nothing attached, is nothing else running — and a deploy
// state is a fact about ONE profile. Folding the second into the first would
// make a slot-wide flag answer a question it cannot see, and the operator
// would read "Start unavailable" with no way to learn which profile caused it.
// `can_start` keeps its meaning exactly (concept P1); this composes with it.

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
   * @param {boolean} [opts.deployRefused] - the selected profile is not
   *   verified as DEPLOYED on its device (BL-152 AP-4). Refuses START only:
   *   a profile the device cannot confirm is exactly the one an operator most
   *   needs to be able to Stop and Refresh.
   * @param {{state: string}} [opts.bundle] - what the client's whole profile
   *   bundle needs, as `classifyBundleSignal` reads it (BL-152 AP-7 MUST 1).
   *   Refuses REDEPLOY only. See the note on the return value below.
   * @returns {{start: {disabled: boolean, label: string},
   *            stop: {disabled: boolean, label: string},
   *            refresh: {disabled: boolean, label: string},
   *            redeploy: {disabled: boolean, label: string}}}
   */
  decide(heavy, opts = {}) {
    const stale = opts.stale === true;
    const busy = opts.busy || null;
    const deployRefused = opts.deployRefused === true;
    const bundle = opts.bundle || null;
    const h = heavy || {};

    // Fail closed on every unknown: an absent flag is not permission.
    const can = {
      start: h.canStart === true,
      stop: h.canStop === true,
      refresh: h.canRefresh === true,
    };

    const refusedByDeploy = { start: deployRefused, stop: false, refresh: false };

    const decide = (name, label) => {
      const inFlight = !!(busy && busy.has(name));
      return {
        // Order matters only for readability — all of these are refusals, so
        // no combination of them can enable a control the backend refused.
        disabled: !can[name] || stale || inFlight || refusedByDeploy[name],
        label: inFlight ? RCG_BUSY_LABEL : label,
      };
    };

    // BL-152 AP-4 WO-4c: the client-bundle redeploy. Decided here so there is
    // still ONE place that answers "is this control offerable", but on
    // different inputs, and deliberately so:
    //
    //   * there is NO `can_redeploy` flag and this does not borrow one. The
    //     `can_*` trio describes the Heavy SLOT; a bundle redeploy is a client
    //     -scoped operation against a device, and reading `can_start` for it
    //     would refuse a redeploy precisely when a runtime is attached — which
    //     is when an operator is most likely to need one. `can_*` keep their
    //     meaning exactly;
    //   * the authority on concurrency is the ROUTE, which answers 409 while
    //     another operation holds the slot. This refusal only stops the
    //     operator being offered a button whose answer is already known;
    //   * ANY control in flight refuses it, not just a redeploy in flight: all
    //     four share the Router's single operation slot, so a second request
    //     sent during any of them is a 409 waiting to happen.
    const anyInFlight = !!(busy && busy.size > 0);
    const redeployBusy = !!(busy && busy.has('redeploy'));

    // BL-152 AP-7 MUST 1: no control invites a press whose answer is known.
    //
    // A redeploy is idempotent, so the old rule — always offerable — was not
    // unsafe; it was uninformative. When every row of the client is DEPLOYED
    // the press ships nothing, and when one row cannot be generated the
    // reconciler refuses the bundle whole and reaches no device at all. Both
    // answers are already on screen in the tooltip; the control now agrees
    // with them instead of leaving the operator to read one and press the
    // other.
    //
    // THE ASYMMETRY WITH `can_*` IS DELIBERATE AND IS NOT A LAPSE. Those three
    // fail CLOSED because an absent flag is an absent PERMISSION. This is not
    // a permission question — it is "do we already know the answer" — and an
    // absent or unrecognised signal means we do NOT know it. Refusing on
    // ignorance would take the remedy away exactly when the workbench cannot
    // see the problem, so an unstated signal leaves the control offered. Only
    // the two states that positively say a press is pointless refuse it:
    //
    //   needed    at least one row wants the bundle    offered
    //   unknown   no row publishes a deploy axis       offered — nothing known
    //   (absent)  the caller stated no signal          offered — nothing known
    //   neutral   every row is where it should be      refused, and says so
    //   blocked   the reconciler will refuse it        refused, and names why
    //
    // The WHY is not duplicated here: the control's own `title` carries the
    // hint that `classifyBundleSignal` produced, so there is one sentence per
    // state and one place that writes it.
    const bundleState = bundle && bundle.state ? String(bundle.state) : '';
    const bundleRefused = bundleState === 'neutral' || bundleState === 'blocked';

    return {
      start: decide('start', 'Start'),
      stop: decide('stop', 'Stop'),
      refresh: decide('refresh', 'Refresh'),
      redeploy: {
        disabled: stale || anyInFlight || bundleRefused,
        label: redeployBusy ? RCG_BUSY_LABEL : 'Redeploy client bundle',
      },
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
    // Named before the control state, because when it applies it is the reason
    // Start is refused and the scope has nothing to do with it. Stop and
    // Refresh stay available, and the sentence says so.
    if (opts.deployRefused === true) {
      return 'This profile is not confirmed on its device, so Start is refused. '
        + 'Stop and Refresh stay available.';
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
