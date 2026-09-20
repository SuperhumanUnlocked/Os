/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Renderer"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchRenderer"
FilePath: "Gepetto/EC/ui/js/panels/runtime-launch-renderer.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Pure render methods for RuntimeLaunch per-client accordions, runtime selectors, profile dropdowns, and Device-Spec-owned kv_cache_budget control. Mixed into RuntimeLaunchPanel prototype."
DocID: "b2c3d4e5f6a7890102030405060708b2"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS: No state mutation here. All render methods are pure HTML generators.
// Access panel state via `this` (bound to RuntimeLaunchPanel instance at runtime).
//
// Top-level structure is one accordion per client slot, not one card per
// runtime. Inside each accordion the operator picks a runtime, then a profile,
// then params. All DOM ids carry a `${slot}-` prefix so multi-slot rendering
// can never alias.

// BL-152 AP-4 (concept D3). THE next operator action is keyed on the REASON
// CODE, never on the state — the state says how much is known, the reason says
// what to do about it, and two reasons under one state can need opposite
// actions. `UNVERIFIED / AGENT_UNREACHABLE` is a device that may be back in a
// minute; `UNVERIFIED / AGENT_TOO_OLD` is a Device Agent that will never
// answer until somebody deploys a new one. A state-keyed map would give both
// the same sentence and the operator would wait for one of them forever.
//
// CLOSED SET. These are exactly the ten members of `DeployReason` in
// `Gepetto/EC/router/core/deploy_state.py`; `ui-behavior.test.js` fails if the
// two ever differ. Listed literally rather than derived, because a UI that
// invented an action for a code it had never seen would be guessing at the one
// moment the operator needs to be told the truth.
//
// `bundle` (WO-4d) is what the CLIENT-BUNDLE control makes of this reason, and
// it lives HERE rather than in a second table on purpose: a separate list of
// "codes that need a redeploy" would be a second answer to a question this map
// already answers, and the two would drift the first time a reason moved. One
// map, one classification per code, and a test that fails on an unclassified
// one.
//
//   needed    a redeploy of this client's bundle fixes it
//   blocked   a redeploy would be REFUSED until a Registry row is completed;
//             the reconciler ships all-or-nothing, so one unbuildable row of
//             the client stops the whole bundle (`EC/profiles/reconcile.py`).
//             Takes precedence over `needed`: offering redeploy as the remedy
//             while it is guaranteed to refuse is worse than saying nothing
//   unhelped  real, and a redeploy cannot touch it. Never signalled on the
//             control — the operator's next action is elsewhere, and an
//             attention badge here would send them to the wrong place
//   settled   nothing to do
const DEPLOY_REASON_ACTIONS = {
  // --- NOT_GENERATABLE: nothing was ever sent, and none could be ----------
  REGISTRY_ROW_NOT_GENERATABLE: {
    text: 'Complete the Registry row',
    detail: 'The row cannot produce a device Spec.',
    naming: 'field',
    bundle: 'blocked',
  },
  PROFILE_NOT_PROJECTABLE: {
    text: 'Complete the Registry row',
    detail: 'The Router cannot project this row.',
    naming: 'field',
    bundle: 'blocked',
  },
  // --- UNVERIFIED: the Router cannot say. Never read as absence -----------
  CLIENT_UNBOUND: {
    text: 'Bind the client to a device',
    detail: 'This profile names no client, so no device owes it anything.',
    bundle: 'unhelped',
  },
  AGENT_UNREACHABLE: {
    text: 'Check the device and its agent',
    detail: 'The device did not answer in time. Transient — try Refresh.',
    bundle: 'unhelped',
  },
  AGENT_TOO_OLD: {
    text: 'Update the Device Agent',
    detail: 'This agent predates 1.0.10 and serves no profile inventory.',
    bundle: 'unhelped',
  },
  REVISION_NOT_REPORTED: {
    text: 'Redeploy the client bundle',
    detail: 'The device holds this profile but cannot say which version.',
    bundle: 'needed',
  },
  AGENT_INVENTORY_INCOMPLETE: {
    text: 'Inspect the device Specs',
    detail: 'The device could not account for everything it holds, '
      + 'so its silence about this profile means nothing.',
    bundle: 'unhelped',
  },
  // --- NOT_DEPLOYED / STALE: the device answered, and the answer is no ----
  PROFILE_ABSENT_ON_DEVICE: {
    text: 'Redeploy the client bundle',
    detail: 'The device answered completely and does not have this profile.',
    bundle: 'needed',
  },
  REVISION_MISMATCH: {
    text: 'Redeploy the client bundle',
    detail: 'The device holds a different version than the Registry describes.',
    bundle: 'needed',
  },
  // --- DEPLOYED: nothing to do, and saying so is the point ----------------
  REVISION_MATCHES: {
    text: '',
    detail: 'The device holds exactly the version the Registry describes.',
    bundle: 'settled',
  },
};

// BL-152 AP-4 WO-4c. How ONE client's leg of a bundle reconcile ended, in the
// reconciler's own words. Exactly the fourteen members of `ClientSyncStatus`
// in `Gepetto/EC/profiles/contracts.py`; `runtime-launch-contract.test.js`
// fails if the two differ.
//
// The operator reads the LEG, not the aggregate: the aggregate says whether
// the run as a whole converged, the leg says what this device did. Rendered
// from these closed values and never by parsing `message` — a UI that matched
// on prose would break the first time somebody improved a sentence.
//
// `converged` marks the two that mean the device now holds what the Registry
// describes. `ACTIVATION_UNVERIFIED` is deliberately NOT one of them: it says
// a mutation may have happened and could not be confirmed, which is the one
// state that must never be reported as either success or failure.
const DEPLOY_OUTCOMES = {
  // --- the device converged ------------------------------------------------
  ACTIVATED: { converged: true, text: 'Bundle activated on the device.' },
  UNCHANGED: { converged: true, text: 'The device already held this bundle. Nothing was shipped.' },
  // --- a mutation that could not be confirmed ------------------------------
  ACTIVATION_UNVERIFIED: {
    converged: false,
    text: 'The bundle was sent but activation could not be confirmed. Check the device before retrying.',
  },
  // --- no remote call was made ---------------------------------------------
  UNBOUND: { converged: false, text: 'This client has no deployment binding, so no device owes it anything.' },
  REFUSED: { converged: false, text: 'The release did not generate. Complete the Registry rows it names.' },
  PROVISIONING_REQUIRED: { converged: false, text: 'The release needs host provisioning before it can be built.' },
  ROOT_NOT_EXTERNAL: { converged: false, text: 'Refused: this state root is a checkout, not a production root.' },
  NOT_STATE_ROOT_REGISTRY: {
    converged: false,
    text: 'Refused: these rows are not the Registry of the active state root.',
  },
  DEPLOY_IN_PROGRESS: { converged: false, text: 'Another deploy already holds this device. Try again when it finishes.' },
  // --- the remote call was made and did not succeed ------------------------
  UNREACHABLE: { converged: false, text: 'The device did not answer. Check the device and its agent.' },
  DEPLOYMENT_BUSY: { converged: false, text: 'The device is busy with another deployment.' },
  INVALID_RELEASE_ROLLED_BACK: {
    converged: false,
    text: 'The release was invalid and the device was rolled back to the previous one.',
  },
  ROLLBACK_FAILED: {
    converged: false,
    text: 'The release was invalid AND the rollback failed. The device needs an operator.',
  },
  FAILED: { converged: false, text: 'The deploy failed. The detail below is the reconciler’s own.' },
};

const RuntimeLaunchRenderer = {

  //: Exposed on the mixin so the panel and the node suites read ONE map.
  DEPLOY_REASON_ACTIONS,
  DEPLOY_OUTCOMES,

  renderContent() {
    const container = document.getElementById('runtime-launch-container');
    if (!container || !this.specs) return;

    if (this._clientSlots.length === 0) {
      container.innerHTML = `
        <div class="runtime-launch-content">
          <p class="empty-text">No bound clients</p>
        </div>
      `;
      return;
    }

    const accordions = this._clientSlots
      .map(slot => this.renderClientAccordion(slot))
      .join('');

    container.innerHTML = `
      <div class="runtime-launch-content">
        <div class="runtime-cards">
          ${accordions}
        </div>
      </div>
    `;
  },

  /**
   * One accordion per client slot. The summary carries the lamp +
   * dynamic title (e.g. "I2 Spark · 🟢 vLLM · Llama-3.1-70B").
   * Buttons live as siblings of <details> inside the .runtime-card
   * wrapper so they (a) remain visible when the accordion is closed
   * and (b) keep the existing CSS positioning.
   */
  renderClientAccordion(slotEntry) {
    const slot = slotEntry.slot_id;
    const displayName = slotEntry.display_name || slot;
    const prefix = this.toSlotPrefix(slot);
    const initialTitle = `${prefix} ${displayName}`;

    // Open by default unless explicitly closed before (store-owned preference).
    const isOpen = this.store ? this.store.getAccordionOpen(slot) : true;

    // Lamp tracks the currently effective runtime's state (store snapshot).
    const rt = this.store ? this.store.getEffectiveRuntime(slot) : 'vllm';
    const state = this.store ? this.store.getRuntimeState(slot, rt) : { state: 'OFF' };
    const lampClass = this.getLampClass(state.state);
    const recovery = state.state === 'UNKNOWN_RUNNING_PROFILE';

    const buttonsSection = this.renderButtons(slot, rt, state.state);
    const runtimeSelector = this.renderRuntimeSelector(slot);
    const runtimeBody = this.renderRuntimeBody(slot, rt);

    return `
      <div class="runtime-card${recovery ? ' recovery-unknown' : ''}" data-slot="${slot}">
        ${buttonsSection}
        <details class="runtime-card-details"
                 id="rtl-accordion-${slot}"
                 ${isOpen ? 'open' : ''}>
          <summary class="runtime-header">
            <span class="runtime-lamp ${lampClass}"></span>
            <span class="runtime-name" id="rtl-title-${slot}">${this.escapeHtml(initialTitle)}</span>
          </summary>
          <div class="runtime-card-body">
            ${runtimeSelector}
            ${runtimeBody}
          </div>
        </details>
      </div>
    `;
  },

  /**
   * Runtime dropdown — three options, fixed list (RUNTIME_OPTIONS).
   * Will be replaced with a DTO-driven list per slot.
   */
  renderRuntimeSelector(slot) {
    const selected = this.store ? this.store.getEffectiveRuntime(slot) : 'vllm';
    const labels = { vllm: 'vLLM', tensorrt: 'TensorRT', ollama: 'Ollama' };
    const options = RUNTIME_OPTIONS.map(rt => {
      const sel = rt === selected ? 'selected' : '';
      return `<option value="${rt}" ${sel}>${labels[rt]}</option>`;
    }).join('');

    return `
      <div class="runtime-selector">
        <label for="runtime-select-${slot}">Runtime:</label>
        <select id="runtime-select-${slot}" data-slot="${slot}">
          ${options}
        </select>
      </div>
    `;
  },

  /**
   * Body of a slot's accordion: profile dropdown, params (vllm/tensorrt
   * only), Ollama info (ollama only), and buttons.
   * The DOM is rebuilt whenever the runtime selector changes — the
   * accordion's open/closed state is preserved by the surrounding
   * <details> element.
   */
  renderRuntimeBody(slot, runtimeId) {
    const runtimeSpec = this.specs.runtimes.find(r => r.id === runtimeId);
    if (!runtimeSpec) {
      return `<p class="empty-text">Runtime "${this.escapeHtml(runtimeId)}" not in specs</p>`;
    }

    const isOllama = runtimeId === 'ollama';
    const state = this.store ? this.store.getRuntimeState(slot, runtimeId) : { state: 'OFF' };

    const activeDto = state.profile
      ? this.profiles.find(p => p.profile_id === state.profile)
      : null;
    const activeLabel = activeDto?.model_display_name || state.profile || 'n/a';

    // Buttons are rendered by renderClientAccordion as siblings of
    // <details>, not inside the body. The body carries content that
    // collapses with the accordion.
    const profileSection = this.renderProfileDropdown(slot, runtimeId);
    const infoSection = isOllama ? this.renderOllamaInfo(runtimeSpec) : '';
    const groups = (runtimeSpec.groups || [])
      .map(g => this.renderParamGroup(slot, runtimeId, g))
      .join('');
    const warningsSection = this.renderWarnings(slot, runtimeId);

    return `
      <div class="runtime-body" data-runtime="${runtimeId}">
        ${profileSection}
        ${isOllama ? '' : this.renderDeployAxis(slot, runtimeId)}
        <div class="runtime-profile">
          Active Profile: <span class="profile-value">${this.escapeHtml(activeLabel)}</span>
        </div>
        <div class="runtime-state-display">
          <span class="state-text"></span>
        </div>
        ${isOllama ? '' : this.renderControlAxis(slot, runtimeId)}
        ${infoSection}
        <div class="runtime-params">
          ${groups}
          ${warningsSection}
        </div>
      </div>
    `;
  },

  //: The bundle control's base purpose, always said first.
  REDEPLOY_BASE_TITLE: "Ship this client's whole profile bundle to its device",

  /**
   * Class list for the bundle control (WO-4d).
   *
   * The signal is carried by the CONTROL, never by status text: the button row
   * is a sibling of `<details>` and stays visible when the accordion is
   * collapsed, so styling it is what makes the need visible without adding a
   * readout the layout fences forbid.
   */
  redeployClass(slot) {
    const signal = this.classifyBundleSignal(slot);
    return signal.state === 'needed'
      ? 'btn-redeploy btn-redeploy-needed'
      : 'btn-redeploy';
  },

  /** Tooltip for the bundle control: purpose, then what this client needs. */
  redeployTitle(slot) {
    const signal = this.classifyBundleSignal(slot);
    return signal.hint
      ? `${this.REDEPLOY_BASE_TITLE}. ${signal.hint}`
      : this.REDEPLOY_BASE_TITLE;
  },

  /**
   * What the client-bundle control should say about THIS client (WO-4d).
   *
   * Reads every profile of the client — not the selected one — because the
   * bundle is every profile the client owns and ships all-or-nothing.
   *
   * Derived entirely from `DEPLOY_REASON_ACTIONS[...].bundle`. There is no
   * second list of "codes that mean redeploy": a code's classification is a
   * property of the code, so it lives with the code.
   *
   * PRECEDENCE: `blocked` beats `needed`, always. If any row of the client
   * cannot be generated, the reconciler makes NO remote call and the device
   * keeps exactly what it has (`EC/profiles/reconcile.py`) — so a redeploy is
   * guaranteed to refuse, and dressing the control in attention colours would
   * send the operator to press a button that cannot help. What already runs on
   * the device keeps running; only changes are held up until the row is fixed.
   *
   * @returns {{state: 'blocked'|'needed'|'neutral', count: number,
   *            blockers: Array<{profile_id: string, field: string}>,
   *            hint: string}}
   */
  classifyBundleSignal(slot) {
    const mine = (this.profiles || []).filter(p => p && p.client_id === slot);
    const needed = [];
    const blockers = [];

    for (const dto of mine) {
      // MUST 6: a Router older than AP-4a sends no such key. Nothing to say.
      if (!dto || !('deploy_state' in dto)) continue;
      const code = dto.deploy_reason && dto.deploy_reason.code
        ? String(dto.deploy_reason.code)
        : '';
      const entry = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
        ? DEPLOY_REASON_ACTIONS[code]
        : null;
      // An unrecognised code is never signalled on: this control claims to
      // know the remedy, and for a code the UI has never seen it does not.
      // The deploy axis still shows it verbatim (WO-4b).
      if (!entry) continue;

      if (entry.bundle === 'blocked') {
        blockers.push({
          profile_id: dto.profile_id,
          field: (dto.deploy_reason && dto.deploy_reason.field) || '',
        });
      } else if (entry.bundle === 'needed') {
        needed.push(dto.profile_id);
      }
    }

    if (blockers.length) {
      const named = blockers
        .map(b => (b.field ? `${b.profile_id} (${b.field})` : b.profile_id))
        .join(', ');
      return {
        state: 'blocked',
        count: blockers.length,
        blockers,
        hint: `A redeploy will be REFUSED until ${
          blockers.length === 1 ? 'this row is' : 'these rows are'
        } completed: ${named}. The bundle ships all or nothing, so nothing `
          + 'reaches the device until then; what the device already runs is '
          + 'unaffected.',
      };
    }

    if (needed.length) {
      return {
        state: 'needed',
        count: needed.length,
        blockers: [],
        hint: `${needed.length} profile${needed.length === 1 ? '' : 's'} need`
          + `${needed.length === 1 ? 's' : ''} a redeploy: ${needed.join(', ')}.`,
      };
    }

    return { state: 'neutral', count: 0, blockers: [], hint: '' };
  },

  /**
   * The DEPLOY axis of the SELECTED profile: state, reason, next action.
   *
   * Per profile, unlike `renderControlAxis` beside it, which is scope-global.
   * That is the whole distinction the operator needs: the control axis says
   * whether this Router can command the slot at all, and this says whether the
   * device is holding the thing they are about to start.
   *
   * BACKWARD TOLERANT (WO-4b MUST 1). A DTO with no `deploy_state` key is a
   * Router that predates AP-4a — which is exactly what is serving the live
   * workbench until the maintenance window — and it renders NOTHING: no badge,
   * no reason, no empty frame. `null` is different and does render: the
   * backend says this row carries no deploy axis (an always-on runtime), which
   * is an answer.
   */
  renderDeployAxis(slot, runtimeId) {
    const id = `deploy-axis-${slot}-${runtimeId}`;
    return `<div class="deploy-axis" id="${id}">${this.deployAxisMarkup(slot, runtimeId)}</div>`;
  },

  /**
   * Inner markup of the deploy axis, rebuilt on every repaint.
   *
   * Split from the container so the live updater can rewrite the contents
   * without touching the element the profile dropdown sits next to — the same
   * split `renderWarnings` / `updateWarnings` already uses.
   */
  deployAxisMarkup(slot, runtimeId) {
    if (runtimeId === 'ollama') return '';

    const profileId = this.selectedProfiles?.[slot]?.[runtimeId];
    if (!profileId) return '';
    const dto = (this.profiles || []).find(p => p.profile_id === profileId);
    // MUST 1: an OLD Router sends no such key. Absent is not null.
    if (!dto || !('deploy_state' in dto)) return '';

    const state = dto.deploy_state;
    if (state === null || state === undefined) return '';

    const reason = dto.deploy_reason || null;
    const code = reason && reason.code ? String(reason.code) : '';
    const known = Object.prototype.hasOwnProperty.call(DEPLOY_REASON_ACTIONS, code)
      ? DEPLOY_REASON_ACTIONS[code]
      : null;

    const cssState = String(state).toLowerCase().replace(/_/g, '-');
    const parts = [
      `<span class="deploy-state deploy-state-${cssState}">${this.escapeHtml(state)}</span>`,
    ];

    // The reason, always — including for a code this UI has never heard of.
    // Rendering the raw code is worse than a sentence and far better than
    // silence: an operator can carry a code to whoever owns it.
    if (code) {
      const detail = known ? known.detail : `Unrecognised reason code: ${code}`;
      parts.push(
        `<span class="deploy-reason" title="${this.escapeHtml(detail)}">`
        + this.escapeHtml(code) + '</span>'
      );
    }

    // The field a NOT_GENERATABLE refusal names — the one thing that turns
    // "cannot generate" into something an operator can go and fix.
    const named = known && known.naming ? reason?.[known.naming] : null;
    if (named) {
      parts.push(`<span class="deploy-field">${this.escapeHtml(named)}</span>`);
    }

    let action = '';
    const text = known ? known.text : `Report reason code ${code}`;
    if (text) {
      const suffix = named ? `: ${named}` : '';
      action = `<div class="deploy-action">→ ${this.escapeHtml(text + suffix)}</div>`;
    }

    return parts.join(' ') + action;
  },

  renderProfileDropdown(slot, runtimeId) {
    const dropdownOllama = runtimeId === 'ollama';
    // Heavy profiles from the mirrored DTO cache; Ollama models from the store's
    // Ollama lane (Ollama models are not RuntimeProfileDTO citizens).
    const filteredProfiles = dropdownOllama
      ? ((this.store ? this.store.getOllama().models : []) || []).map(m => ({
          id: m.id || m.display,
          profile_id: m.id || m.display,
          display: m.display || m.id,
          runtime: 'ollama',
          client_id: slot,
        }))
      : this.profiles.filter(p => p.runtime === runtimeId && p.client_id === slot);
    const selectedProfile = this.selectedProfiles[slot]?.[runtimeId];
    const label = dropdownOllama ? 'Model:' : 'Profile:';
    const emptyText = dropdownOllama ? 'No models installed' : 'No profiles available';
    const selectorId = `profile-select-${slot}-${runtimeId}`;

    if (filteredProfiles.length === 0) {
      return `
        <div class="profile-selector">
          <label for="${selectorId}">${label}</label>
          <select id="${selectorId}" disabled>
            <option value="">${emptyText}</option>
          </select>
        </div>
      `;
    }

    const options = filteredProfiles.map(p => {
      const selected = p.id === selectedProfile ? 'selected' : '';
      const isOllama = runtimeId === 'ollama';
      const labelText = isOllama
        ? (p.display || p.id)
        : (p.model_display_name || p.profile_id);
      const badge = (!isOllama && p.worker_capable === true) ? ' \u{1F41D}' : '';
      const titleAttr = (!isOllama && p.worker_capable === true)
        ? ' title="Worker-capable profile"'
        : '';
      return `<option value="${p.id}" ${selected}${titleAttr}>${this.escapeHtml(labelText)}${badge}</option>`;
    }).join('');

    return `
      <div class="profile-selector">
        <label for="${selectorId}">${label}</label>
        <select id="${selectorId}">
          ${options}
        </select>
      </div>
    `;
  },

  renderButtons(slot, runtimeId, state) {
    // Initial paint. The state-name ladder that used to live here is gone
    // (BL-143 AP-3): gating comes from the backend can_* flags through the one
    // shared helper, so this paint and the live repaint in
    // runtime-launch-panel.js `updateButtonStates()` cannot diverge again.
    // `state` is no longer read for gating and is kept only for the signature.
    const heavy = this.store && this.store.getActiveHeavy
      ? this.store.getActiveHeavy()
      : null;
    const stale = this.store && this.store.getStatusQuality
      ? this.store.getStatusQuality() === 'UNKNOWN_STATUS_STALE'
      : false;

    // BL-152 AP-4: the same deploy refusal the live repaint applies. Both
    // paint paths take it from `isDeployRefused`, so the first paint cannot
    // offer a Start that the next 2 s snapshot immediately withdraws.
    const opts = {
      stale,
      deployRefused: this.isDeployRefused
        ? this.isDeployRefused(slot, runtimeId)
        : false,
    };
    const gate = window.RuntimeControlGating.decide(heavy, opts);
    const why = window.RuntimeControlGating.explain(heavy, opts);

    // BL-152 AP-4 WO-4c: the redeploy button's id is CLIENT-scoped, unlike its
    // three neighbours. That is the contract, not an inconsistency — the
    // reconciler ships the client's whole bundle and there is no per-profile
    // deploy, so an id carrying a runtime would promise a scope that does not
    // exist. It sits in this row because the row is already per client (one
    // per accordion, rendered as a sibling of <details>), never beside a
    // single profile entry.
    return `
      <div class="runtime-buttons" title="${this.escapeHtml(why)}">
        <button id="btn-start-${slot}-${runtimeId}" class="btn-start" ${gate.start.disabled ? 'disabled' : ''}>${gate.start.label}</button>
        <button id="btn-stop-${slot}-${runtimeId}" class="btn-stop" ${gate.stop.disabled ? 'disabled' : ''}>${gate.stop.label}</button>
        <button id="btn-refresh-${slot}-${runtimeId}" class="btn-refresh" ${gate.refresh.disabled ? 'disabled' : ''}>${gate.refresh.label}</button>
        <button id="btn-redeploy-${slot}" class="${this.redeployClass(slot)}" title="${this.escapeHtml(this.redeployTitle(slot))}" ${gate.redeploy.disabled ? 'disabled' : ''}>${gate.redeploy.label}</button>
      </div>
    `;
  },

  /**
   * Control-axis readout: what the Router knows it controls.
   *
   * Rendered OVER the lifecycle state, not beside it — `control_state` is the
   * fact that decides whether commands are offered, and it is invisible in
   * `state`. An UNRESOLVED scope while `state` reads STOPPED is precisely the
   * case the operator must see, and precisely the one the old UI hid.
   */
  renderControlAxis(slot, runtimeId) {
    const heavy = this.store && this.store.getActiveHeavy
      ? this.store.getActiveHeavy()
      : null;
    if (!heavy) return '';

    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    const cssClass = `control-state-${String(control).toLowerCase()}`;

    const parts = [
      `<span class="control-state ${cssClass}">${this.escapeHtml(control)}</span>`,
      `<span class="control-readiness">readiness: ${this.escapeHtml(readiness)}</span>`,
    ];

    // Short form: the incarnation identity is for recognising a RESTART, not
    // for reading in full. Full value stays available as the title.
    if (heavy.instanceId) {
      const full = String(heavy.instanceId);
      const short = full.length > 12 ? `${full.slice(0, 12)}…` : full;
      parts.push(
        `<span class="control-instance" title="${this.escapeHtml(full)}">instance: ${this.escapeHtml(short)}</span>`
      );
    }

    // BL-143 AP-X: WHY, not just that. An UNRESOLVED badge with no reason
    // leaves the operator with the one question the state cannot answer, and
    // until now the reason existed only in a refresh response they may never
    // have asked for. Rendered only in that state — the backend sends null
    // otherwise, and a stale reason beside CONTROLLED would be worse than none.
    let diagnostic = '';
    if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
      diagnostic =
        `<div class="control-diagnostic" title="${this.escapeHtml(heavy.controlDiagnostic)}">`
        + this.escapeHtml(heavy.controlDiagnostic)
        + '</div>';
    }

    return `<div class="control-axis" id="control-axis-${slot}-${runtimeId}">${parts.join(' ')}${diagnostic}</div>`;
  },

  renderOllamaInfo(runtimeSpec) {
    const infoText = runtimeSpec.info_text || 'No configuration needed.';
    return `
      <div class="ollama-info">
        <span class="info-icon">ℹ️</span>
        <span class="info-text">${this.escapeHtml(infoText)}</span>
      </div>
    `;
  },

  renderParamGroup(slot, runtimeId, group) {
    const params = group.params.map(p => this.renderParam(slot, runtimeId, p)).join('');
    const resolvingClass = this.overrideState[slot]?.[runtimeId]?.resolving ? 'resolving' : '';

    const groupId = `param-group-${slot}-${runtimeId}`;
    const savedParamGroup = this.store ? this.store.getParamGroupOpen(slot, runtimeId) : null;
    const paramGroupOpen = savedParamGroup !== null ? savedParamGroup !== 'closed' : !group.collapsed;

    return `
      <details class="param-group ${resolvingClass}" id="${groupId}" ${paramGroupOpen ? 'open' : ''}>
        <summary>${this.escapeHtml(group.label)}</summary>
        <div class="param-list">
          ${params}
        </div>
      </details>
    `;
  },

  renderParam(slot, runtimeId, param) {
    const inputId = `${slot}-${runtimeId}-${param.id}`;
    const overrideState = this.overrideState[slot]?.[runtimeId];
    const overrideValue = overrideState?.[param.id];
    const result = overrideState?.lastResolved;
    const choices = this.getKvCacheBudgetChoices(slot, runtimeId, result);
    const disabled = !(result?.status === 'ok' && result?.validated === true
      && choices.length > 0);
    const control = `<select id="${inputId}"
      data-param-id="${param.id}"
      ${disabled ? 'disabled' : ''}>
        ${this.renderKvCacheBudgetOptions(choices, overrideValue)}
      </select>`;

    const tooltipData = param.tooltip
      ? encodeURIComponent(JSON.stringify(param.tooltip))
      : '';

    return `
      <div class="param-row">
        <label for="${inputId}">${this.escapeHtml(param.label)}</label>
        ${control}
        ${tooltipData ? `<span class="param-info" data-tooltip="${tooltipData}">ⓘ</span>` : ''}
      </div>
    `;
  },

  renderWarnings(slot, runtimeId) {
    const state = this.overrideState[slot]?.[runtimeId];
    if (!state?.lastResolved?.warnings?.length) return '';

    const warnings = state.lastResolved.warnings.map(w => {
      const cssClass = `warning-${w.code.toLowerCase()}`;
      let content = '';

      if (w.code === 'CLAMPED') {
        content = `⚠️ ${w.field}: ${w.from} → ${w.to} (${w.message || 'clamped to spec limit'})`;
      } else if (w.code === 'AGENT_DEGRADED') {
        content = `🔴 ${w.message}`;
      } else {
        content = `ℹ️ ${w.message || w.code}`;
      }

      return `<div class="warning-item ${cssClass}">${content}</div>`;
    }).join('');

    return `<div class="warnings-container" id="warnings-${slot}-${runtimeId}">${warnings}</div>`;
  }
};
