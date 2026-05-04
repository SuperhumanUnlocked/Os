/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Renderer"
DocType: "Code"
CodeType: "Module"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchRenderer"
FilePath: "Gepetto/System/ui/js/panels/runtime-launch-renderer.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Pure render methods for RuntimeLaunch cards, params, dropdowns, effective launch. Mixed into RuntimeLaunchPanel prototype."
DocID: "b2c3d4e5f6a7890102030405060708b2"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS: No state mutation here. All render methods are pure HTML generators.
// Access panel state via `this` (bound to RuntimeLaunchPanel instance at runtime).

const RuntimeLaunchRenderer = {

  renderContent() {
    const container = document.getElementById('runtime-launch-container');
    if (!container || !this.specs) return;

    const cards = this.specs.runtimes.map(rt => this.renderRuntimeCard(rt)).join('');

    container.innerHTML = `
      <div class="runtime-launch-content">
        <div class="runtime-cards">
          ${cards}
        </div>
      </div>
    `;
  },

  renderRuntimeCard(runtime) {
    const state = this.runtimeStates[runtime.id] || { state: 'OFF' };
    const lampClass = this.getLampClass(state.state);
    const isOllama = runtime.id === 'ollama';

    // BL-051 AP-8 C1: active-profile display = model_display_name from DTO,
    // fallback profile_id. No worker badge here — badge lives in dropdown only.
    const activeDto = state.profile ? this.profiles.find(p => p.profile_id === state.profile) : null;
    const activeLabel = activeDto?.model_display_name || state.profile || 'n/a';

    const infoSection = isOllama ? this.renderOllamaInfo(runtime) : '';
    const profileSection = this.renderProfileDropdown(runtime.id);
    const buttonsSection = this.renderButtons(runtime.id, state.state);
    const groups = (runtime.groups || []).map(g => this.renderParamGroup(g, runtime.id)).join('');
    const warningsSection = this.renderWarnings(runtime.id);

    const savedCollapse = localStorage.getItem(`gepetto.rtl.collapsed.${runtime.id}`);
    const isOpen = savedCollapse !== 'closed';

    return `
      <div class="runtime-card" data-runtime="${runtime.id}">
        ${buttonsSection}
        <details class="runtime-card-details" id="rtl-details-${runtime.id}" ${isOpen ? 'open' : ''}>
          <summary class="runtime-header">
            <span class="runtime-lamp ${lampClass}"></span>
            <span class="runtime-name">${this.escapeHtml(runtime.label)}</span>
            <span class="state-text-inline"></span>
          </summary>
          <div class="runtime-card-body">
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
            ${this.renderEffectiveLaunch(runtime)}
          </div>
        </details>
      </div>
    `;
  },

  renderProfileDropdown(runtimeId) {
    const filteredProfiles = this.profiles.filter(p => p.runtime === runtimeId);
    const selectedProfile = this.selectedProfiles[runtimeId];
    // AP-11: Ollama has "Models" (installed tags), vLLM/TRT have "Profiles" (startup configs)
    const label = runtimeId === 'ollama' ? 'Model:' : 'Profile:';
    const emptyText = runtimeId === 'ollama' ? 'No models installed' : 'No profiles available';

    if (filteredProfiles.length === 0) {
      return `
        <div class="profile-selector">
          <label for="profile-select-${runtimeId}">${label}</label>
          <select id="profile-select-${runtimeId}" disabled>
            <option value="">${emptyText}</option>
          </select>
        </div>
      `;
    }

    // BL-051 AP-8 C1: Worker badge from DTO worker_capable. Tooltip via title=.
    // Option text uses model_display_name with profile_id fallback. Old
    // worker_ready / (S5 offline) differentiation removed.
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
        <label for="profile-select-${runtimeId}">${label}</label>
        <select id="profile-select-${runtimeId}">
          ${options}
        </select>
      </div>
    `;
  },

  renderButtons(runtimeId, state) {
    const startDisabled = ['STARTING', 'CHECKING', 'WARMING', 'READY'].includes(state);
    const stopDisabled = ['OFF', 'STOPPED', 'STOPPING'].includes(state);

    return `
      <div class="runtime-buttons">
        <button id="btn-start-${runtimeId}" class="btn-start" ${startDisabled ? 'disabled' : ''}>Start</button>
        <button id="btn-stop-${runtimeId}" class="btn-stop" ${stopDisabled ? 'disabled' : ''}>Stop</button>
      </div>
    `;
  },

  renderOllamaInfo(runtime) {
    const infoText = runtime.info_text || 'No configuration needed.';
    return `
      <div class="ollama-info">
        <span class="info-icon">ℹ️</span>
        <span class="info-text">${this.escapeHtml(infoText)}</span>
      </div>
    `;
  },

  renderParamGroup(group, runtimeId) {
    // BL-051 AP-8 C1: pass selected DTO profile to renderParam so it can
    // read DTO-bound min/max/step/value/allowed. Spec values are layout/fallback.
    const selectedProfileId = this.selectedProfiles[runtimeId];
    const profileDto = selectedProfileId
      ? this.profiles.find(p => p.profile_id === selectedProfileId)
      : null;
    const params = group.params.map(p => this.renderParam(p, runtimeId, profileDto)).join('');
    const resolvingClass = this.overrideState[runtimeId]?.resolving ? 'resolving' : '';

    const savedParamGroup = localStorage.getItem(`gepetto.rtl.paramgroup.${runtimeId}`);
    const paramGroupOpen = savedParamGroup !== null ? savedParamGroup !== 'closed' : !group.collapsed;

    return `
      <details class="param-group ${resolvingClass}" id="param-group-${runtimeId}" ${paramGroupOpen ? 'open' : ''}>
        <summary>${this.escapeHtml(group.label)}</summary>
        <div class="param-list">
          ${params}
        </div>
      </details>
    `;
  },

  /**
   * Resolve DTO-bound values for a canonical param id.
   *
   * BL-051 AP-8 C1: DTO wins for value/min/max-or-limit/step/allowed; spec
   * fallback_* fields are used only when the DTO field is absent. The
   * worker_context bound is asymmetric — single upper bound
   * (worker_context_limit), min is hardcoded 0.
   *
   * @param {string} paramId - Canonical id (kv_cache_budget, max_context,
   *   worker_context, kv_cache_dtype).
   * @param {object|null} dto - Selected RuntimeProfileDTO entry, or null.
   * @returns {{min, max, step, value, allowed}} Resolved bounds. Numeric
   *   fields are undefined for select-typed params; allowed is undefined
   *   for number-typed params.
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

  renderParam(param, runtimeId, profileDto = null) {
    const inputId = `${runtimeId}-${param.id}`;

    // BL-051 AP-8 C1: DTO bounds win, spec fallback_* fills the gaps.
    const bounds = this.resolveDtoBounds(param.id, profileDto);
    const overrideState = this.overrideState[runtimeId];
    const overrideValue = overrideState?.[param.id];

    // Disable rules:
    //  - param.disabled_when === "not_worker_capable" -> follow DTO worker_capable
    //    (only this exact string is supported; no generic engine).
    //  - kv_cache_dtype with single allowed value -> disabled (TRT case).
    //  - everything else: editable iff override-state exists for this runtime.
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

    // Display value: user override beats DTO value beats spec fallback.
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

  renderWarnings(runtimeId) {
    const state = this.overrideState[runtimeId];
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

    return `<div class="warnings-container" id="warnings-${runtimeId}">${warnings}</div>`;
  },

  renderEffectiveLaunch(runtime) {
    const state = this.overrideState[runtime.id];
    const lastResolved = state?.lastResolved;
    const preview = lastResolved?.effective_launch?.preview;
    const runtimeState = this.runtimeStates[runtime.id];
    const templateId = runtime.template;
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

    // Block 1: Resolved by Agent
    let block1 = '';
    if (preview && preview.effective) {
      const requested = preview.requested || {};
      const effective = preview.effective;

      // BL-051 AP-8 C1/C2: canonical param key list, identical for vllm + tensorrt.
      // batch_size retired (no DTO field, no PUT contract).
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

    // Block 2: Fixed CLI Flags (from template)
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

    // Block 3: Container context (from template)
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

    const savedEL = localStorage.getItem(`gepetto.rtl.effectivelaunch.${runtime.id}`);
    const elOpen = savedEL !== null ? savedEL !== 'closed' : true;

    return `
      <details class="effective-launch${previewOk ? ' resolved' : ''}" id="effective-launch-${runtime.id}" ${elOpen ? 'open' : ''}>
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
