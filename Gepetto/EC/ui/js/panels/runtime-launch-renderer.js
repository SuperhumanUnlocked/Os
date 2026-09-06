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

const RuntimeLaunchRenderer = {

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

    const gate = window.RuntimeControlGating.decide(heavy, { stale });
    const why = window.RuntimeControlGating.explain(heavy, { stale });

    return `
      <div class="runtime-buttons" title="${this.escapeHtml(why)}">
        <button id="btn-start-${slot}-${runtimeId}" class="btn-start" ${gate.start.disabled ? 'disabled' : ''}>${gate.start.label}</button>
        <button id="btn-stop-${slot}-${runtimeId}" class="btn-stop" ${gate.stop.disabled ? 'disabled' : ''}>${gate.stop.label}</button>
        <button id="btn-refresh-${slot}-${runtimeId}" class="btn-refresh" ${gate.refresh.disabled ? 'disabled' : ''}>${gate.refresh.label}</button>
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
