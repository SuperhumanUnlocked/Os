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
Summary: "Pure render methods for RuntimeLaunch per-client accordions, runtime selectors, profile dropdowns, params, effective launch. Mixed into RuntimeLaunchPanel prototype."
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
            <span class="state-text-inline"></span>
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
   * only), Ollama info (ollama only), effective-launch preview, buttons.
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
    const effectiveLaunch = isOllama ? '' : this.renderEffectiveLaunch(slot, runtimeId, runtimeSpec);

    return `
      <div class="runtime-body" data-runtime="${runtimeId}">
        ${profileSection}
        <div class="runtime-profile">
          Active Profile: <span class="profile-value">${this.escapeHtml(activeLabel)}</span>
        </div>
        <div class="runtime-state-display">
          <span class="state-text"></span>
        </div>
        ${infoSection}
        <div class="runtime-params">
          ${groups}
          ${warningsSection}
        </div>
        ${effectiveLaunch}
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
    // Initial recovery-state-aware paint; updateButtonStates() keeps these in sync live.
    const stale = this.store && this.store.getStatusQuality
      ? this.store.getStatusQuality() === 'UNKNOWN_STATUS_STALE'
      : false;
    const recovery = state === 'UNKNOWN_RUNNING_PROFILE';

    let startDisabled = ['STARTING', 'CHECKING', 'WARMING', 'READY',
                         'RECOVERY_RUNNING', 'UNKNOWN_RUNNING_PROFILE'].includes(state);
    let stopDisabled = ['OFF', 'STOPPED', 'STOPPING', 'UNKNOWN'].includes(state);
    let stopLabel = 'Stop';

    if (stale) {
      startDisabled = true;
      stopDisabled = true;
    } else if (recovery) {
      startDisabled = true;
      stopDisabled = false;
      stopLabel = 'Recovery stop';
    } else if (state === 'RECOVERY_RUNNING') {
      stopDisabled = false;
    }

    return `
      <div class="runtime-buttons">
        <button id="btn-start-${slot}-${runtimeId}" class="btn-start" ${startDisabled ? 'disabled' : ''}>Start</button>
        <button id="btn-stop-${slot}-${runtimeId}" class="btn-stop" ${stopDisabled ? 'disabled' : ''}>${stopLabel}</button>
      </div>
    `;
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
    const selectedProfileId = this.selectedProfiles[slot]?.[runtimeId];
    const profileDto = selectedProfileId
      ? this.profiles.find(p => p.profile_id === selectedProfileId)
      : null;
    const params = group.params.map(p => this.renderParam(slot, runtimeId, p, profileDto)).join('');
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

  /**
   * Resolve DTO-bound values for a canonical param id. DTO wins for
   * value/min/max-or-limit/step/allowed; spec fallback_* fields are
   * used only when the DTO field is absent.
   */
  resolveDtoBounds(paramId, dto) {
    if (!dto) return {};
    if (paramId === 'kv_cache_budget') {
      return {
        min: dto.kv_cache_budget_min,
        max: dto.kv_cache_budget_max,
        step: dto.kv_cache_budget_step,
        value: dto.kv_cache_budget_ui_value,
      };
    }
    if (paramId === 'max_context') {
      return {
        min: dto.max_context_min,
        max: dto.max_context_max,
        step: dto.max_context_step,
        value: dto.max_context_ui_value,
      };
    }
    if (paramId === 'worker_context') {
      return {
        min: 0,
        max: dto.worker_context_limit,
        step: dto.worker_context_step,
        value: dto.worker_context_ui_value,
      };
    }
    if (paramId === 'kv_cache_dtype') {
      return {
        value: dto.kv_cache_dtype_ui_value,
        allowed: dto.kv_cache_dtype_allowed,
      };
    }
    return {};
  },

  renderParam(slot, runtimeId, param, profileDto = null) {
    const inputId = `${slot}-${runtimeId}-${param.id}`;

    const bounds = this.resolveDtoBounds(param.id, profileDto);
    const overrideState = this.overrideState[slot]?.[runtimeId];
    const overrideValue = overrideState?.[param.id];

    let disabled = !overrideState;
    let disabledTooltip = null;
    if (param.disabled_when === 'not_worker_capable') {
      if (!profileDto || profileDto.worker_capable !== true) {
        disabled = true;
        disabledTooltip = param.disabled_tooltip || null;
      }
    }
    if (param.id === 'kv_cache_dtype') {
      const allowed = bounds.allowed || param.fallback_allowed || [];
      if (allowed.length <= 1) disabled = true;
    }

    const displayValue = (overrideValue !== null && overrideValue !== undefined)
      ? overrideValue
      : (bounds.value ?? param.fallback_value);

    let control = '';

    switch (param.type) {
      case 'number': {
        const min = bounds.min ?? param.fallback_min ?? '';
        const max = bounds.max ?? param.fallback_max ?? '';
        const step = bounds.step ?? param.fallback_step ?? 1;
        control = `<input type="number" id="${inputId}"
          value="${displayValue ?? ''}"
          min="${min}"
          max="${max}"
          step="${step}"
          data-param-id="${param.id}"
          ${disabled ? 'disabled' : ''}>`;
        break;
      }
      case 'select': {
        const allowed = bounds.allowed || param.fallback_allowed || [];
        const opts = allowed.map(o =>
          `<option value="${o}" ${String(o) === String(displayValue) ? 'selected' : ''}>${o}</option>`
        ).join('');
        control = `<select id="${inputId}" data-param-id="${param.id}" ${disabled ? 'disabled' : ''}>${opts}</select>`;
        break;
      }
      case 'checkbox':
        control = `<input type="checkbox" id="${inputId}"
          ${displayValue ? 'checked' : ''}
          data-param-id="${param.id}"
          ${disabled ? 'disabled' : ''}>`;
        break;
      default:
        control = `<span>${displayValue ?? ''}</span>`;
    }

    const tooltipData = param.tooltip
      ? encodeURIComponent(JSON.stringify(param.tooltip))
      : '';

    const rowTitle = (disabled && disabledTooltip)
      ? ` title="${this.escapeHtml(disabledTooltip)}"`
      : '';

    return `
      <div class="param-row"${rowTitle}>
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
  },

  renderEffectiveLaunch(slot, runtimeId, runtimeSpec) {
    const state = this.overrideState[slot]?.[runtimeId];
    const lastResolved = state?.lastResolved;
    const preview = lastResolved?.effective_launch?.preview;
    const runtimeState = this.store ? this.store.getRuntimeState(slot, runtimeId) : { state: 'OFF' };
    const templateId = runtimeSpec.template;
    const template = this.specs.runtime_templates?.[templateId];

    const previewOk = lastResolved?.validated === true;
    const isRunning = runtimeState?.state === 'READY';
    const agentDown = lastResolved?.agent_down === true;

    const previewBadge = agentDown
      ? '<span class="el-badge el-badge-degraded">⚠️ Agent Down</span>'
      : (previewOk ? '<span class="el-badge el-badge-ok">✓ Preview</span>' : '');
    const runningBadge = isRunning
      ? '<span class="el-badge el-badge-ok">✓ Running</span>'
      : '';

    let block1 = '';
    if (preview && preview.effective) {
      const requested = preview.requested || {};
      const effective = preview.effective;

      const paramKeys = ['kv_cache_budget', 'max_context', 'worker_context', 'kv_cache_dtype'];
      const paramRows = paramKeys.map(k => this.renderParamDiff(k, requested, effective)).join('');

      const resolvedFlagsHtml = (preview.flags_human || []).map(f =>
        `<div class="el-flag"><code>${this.escapeHtml(f)}</code></div>`
      ).join('');

      const notesHtml = (preview.notes || []).map(n =>
        `<div class="el-note">${this.escapeHtml(n)}</div>`
      ).join('');

      block1 = `
        <div class="el-block">
          <div class="el-block-header">Resolved by Agent</div>
          ${paramRows}
          ${resolvedFlagsHtml || ''}
          ${notesHtml}
        </div>
      `;
    } else {
      block1 = `
        <div class="el-block">
          <div class="el-block-header">Resolved by Agent</div>
          <p class="preview-placeholder">Select profile and adjust parameters for preview</p>
        </div>
      `;
    }

    let block2 = '';
    if (template?.cli_flags?.length) {
      const flagsHtml = template.cli_flags.map(f =>
        `<div class="el-flag"><code>${this.escapeHtml(f)}</code></div>`
      ).join('');

      block2 = `
        <div class="el-block">
          <div class="el-block-header">Fixed CLI Flags <span class="el-source">(from runtime_specs.v0.json)</span></div>
          ${flagsHtml}
        </div>
      `;
    }

    let block3 = '';
    const hasDockerContent = template?.docker_flags?.length || template?.docker_env?.length || template?.docker_volumes?.length;
    if (hasDockerContent) {
      let dockerSections = '';

      if (template.docker_flags?.length) {
        dockerSections += `<div class="el-subsection"><span class="el-label">Docker Flags:</span></div>`;
        template.docker_flags.forEach(f => {
          dockerSections += `<div class="el-flag"><code>${this.escapeHtml(f)}</code></div>`;
        });
      }

      if (template.docker_env?.length) {
        dockerSections += `<div class="el-subsection"><span class="el-label">Environment:</span></div>`;
        template.docker_env.forEach(e => {
          dockerSections += `<div class="el-flag"><code>${this.escapeHtml(e)}</code></div>`;
        });
      }

      if (template.docker_volumes?.length) {
        dockerSections += `<div class="el-subsection"><span class="el-label">Volumes:</span></div>`;
        template.docker_volumes.forEach(v => {
          dockerSections += `<div class="el-flag"><code>${this.escapeHtml(v)}</code></div>`;
        });
      }

      block3 = `
        <div class="el-block">
          <div class="el-block-header">Container context <span class="el-source">(from runtime_specs.v0.json)</span></div>
          ${dockerSections}
        </div>
      `;
    }

    const elId = `effective-launch-${slot}-${runtimeId}`;
    const savedEL = this.store ? this.store.getEffectiveLaunchOpen(slot, runtimeId) : null;
    const elOpen = savedEL !== null ? savedEL !== 'closed' : true;

    return `
      <details class="effective-launch${previewOk ? ' resolved' : ''}" id="${elId}" ${elOpen ? 'open' : ''}>
        <summary>Effective Launch ${previewBadge} ${runningBadge}</summary>
        <div class="effective-launch-content">
          ${block1}
          ${block2}
          ${block3}
        </div>
      </details>
    `;
  },

  renderParamDiff(key, requested, effective) {
    const reqVal = requested[key];
    const effVal = effective[key];

    if (reqVal === undefined || reqVal === null) {
      return `<div class="el-row"><span class="el-key">${key}:</span> <strong>${effVal}</strong> <span class="el-default">(default)</span></div>`;
    }

    if (reqVal === effVal) {
      return `<div class="el-row"><span class="el-key">${key}:</span> <strong>${effVal}</strong></div>`;
    }

    return `<div class="el-row el-clamped"><span class="el-key">${key}:</span> <span class="el-requested">${reqVal}</span> → <strong>${effVal}</strong></div>`;
  }
};
