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
              Active Profile: <span class="profile-value">${this.getWorkerInfo(state.profile)?.display_name || state.profile || 'n/a'}</span>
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

    const options = filteredProfiles.map(p => {
      const selected = p.id === selectedProfile ? 'selected' : '';
      // Worker badge only for vLLM/TRT profiles
      let badge = '';
      if (runtimeId !== 'ollama') {
        const workerInfo = this.getWorkerInfo(p.id);
        badge = workerInfo?.worker_ready ? ' \u{1F41D} Worker'
          : (workerInfo?.capabilities?.includes('worker') ? ' \u{1F41D} (S5 offline)' : '');
      }
      return `<option value="${p.id}" ${selected}>${this.escapeHtml(p.display || p.id)}${badge}</option>`;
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
    const params = group.params.map(p => this.renderParam(p, runtimeId)).join('');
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

  renderParam(param, runtimeId) {
    const inputId = `${runtimeId}-${param.id}`;
    const hasOverrides = !!this.overrideState[runtimeId];
    const isEditable = hasOverrides && !param.read_only;
    const overrideState = this.overrideState[runtimeId];

    const overrideKey = this.getOverrideKey(param.id);
    const overrideValue = overrideState?.[overrideKey];

    const resolvedValue = overrideState?.lastResolved?.effective_launch?.preview?.effective?.[overrideKey];
    const displayValue = (overrideValue !== null && overrideValue !== undefined)
      ? overrideValue
      : (resolvedValue ?? param.default);

    let control = '';

    switch (param.type) {
      case 'number':
        control = `<input type="number" id="${inputId}" 
          value="${displayValue}" 
          min="${param.min || ''}" 
          max="${param.max || ''}" 
          step="${param.step || 1}"
          data-param-id="${param.id}"
          ${isEditable ? '' : 'disabled'}>`;
        break;
      case 'select': {
        const uiSch = this.overrideState[runtimeId]?.lastResolved?.ui_schema
          || this.overrideState[runtimeId]?.cachedUiSchema;
        const schemaCon = uiSch?.constraints?.[overrideKey];
        const dynOptions = schemaCon?.allowed || param.options || [];

        const opts = dynOptions.map(o =>
          `<option value="${o}" ${String(o) === String(displayValue) ? 'selected' : ''}>${o}</option>`
        ).join('');
        control = `<select id="${inputId}" data-param-id="${param.id}" ${isEditable ? '' : 'disabled'}>${opts}</select>`;
        break;
      }
      case 'checkbox':
        control = `<input type="checkbox" id="${inputId}" 
          ${displayValue ? 'checked' : ''} 
          data-param-id="${param.id}"
          ${isEditable ? '' : 'disabled'}>`;
        break;
      default:
        control = `<span>${displayValue}</span>`;
    }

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

      const paramKeys = runtime.id === 'tensorrt'
        ? ['kv_cache_budget', 'max_context', 'batch_size']
        : ['kv_cache_budget', 'max_context', 'kv_cache_dtype'];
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
