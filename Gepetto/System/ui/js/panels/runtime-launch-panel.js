// Gepetto/System/ui/js/panels/runtime-launch-panel.js
// RuntimeLaunch Control Plane - Operations dashboard for all runtimes
// Phase 2.9.4A: UI Shell
// Phase 2.9.4B: Start/Stop Mechanics (vLLM, TensorRT only)
// Phase 2.9.4C3-3: Override Controls (Mode, Low-Level Parameters, Live Preview)
//
// Design Philosophy:
// - Ollama is intentionally treated as a zero-tuning runtime (read-only)
// - RuntimeLaunch exposes lifecycle control and observability
// - Advanced configuration is reserved for operator runtimes (vLLM, TensorRT-LLM)
// - Preview is display only; Start always uses server truth (no cached resolved)
// - Mode sets defaults, Low-Level Parameters are the 3 tuning knobs
// - UI uses canonical names: kv_cache_budget, max_context, kv_cache_dtype
//
// Version: 2.5.0 - C3-3a: Budget dropdown, unified debounce, two-check Effective Launch

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';
    
    // Spec data (loaded on activate)
    this.specs = null;
    
    // Profile data from Heavy API
    this.profiles = [];
    
    // Selected profile per runtime (UI state, not active)
    this.selectedProfiles = {
      vllm: null,
      tensorrt: null
    };
    
    // Track which runtime we're starting (for transition states)
    this.pendingRuntime = null;
    
    // Status cache per runtime
    this.runtimeStates = {
      ollama: { state: 'OFF', profile: null, healthChecks: null },
      vllm: { state: 'OFF', profile: null, healthChecks: null },
      tensorrt: { state: 'OFF', profile: null, healthChecks: null }
    };
    
    // C3-3b: Track previous states for ERROR transition detection
    this._previousStates = { vllm: null, tensorrt: null };
    // C3-3b: Poll-based retry for dropdown refresh after ERROR
    this._errorRefreshRetries = { vllm: 0, tensorrt: 0 };
    
    // C3-3: Override state per runtime (vLLM only for now)
    // These map to the 3 tuning knobs in Low-Level Parameters
    this.overrideState = {
      vllm: {
        mode: 'auto',
        // The 3 tuning knobs (null = use mode default)
        kv_cache_budget: null,      // maps to gpu_memory_utilization in UI
        kv_cache_dtype: null,       // maps to kv_cache_dtype
        max_context: null,          // maps to max_model_len
        // Preview state
        lastResolved: null,
        resolving: false
      }
    };
    
    // Polling
    this.pollTimer = null;
    
    // C3-3: Debounce timer for resolve preview
    this.resolveDebounceTimer = null;
    
    // Clients (reuse existing)
    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    
    // Bound handlers (PFLICHT: für leak-freies remove)
    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
    
    // C3-3: Override handlers
    this.boundModeChangeHandler = null;
    this.boundLowLevelHandlers = {};  // { paramId: handler }
  }

  init() {
    console.log('[RuntimeLaunchPanel] Initialized');
  }

  render() {
    return '<div id="runtime-launch-container"></div>';
  }

  async activate() {
    console.log('[RuntimeLaunchPanel] Activated');
    
    await this.loadSpecs();
    await this.loadProfiles();
    this.renderContent();
    this.attachTooltipHandlers();
    this.attachButtonHandlers();
    this.attachOverrideHandlers();
    this.startPolling();
    
    // C3-3: Trigger initial preview for vLLM if profile selected
    if (this.selectedProfiles.vllm) {
      this.executeResolvePreview('vllm');
    }
  }

  deactivate() {
    console.log('[RuntimeLaunchPanel] Deactivated');
    this.stopPolling();
    this.removeTooltipHandlers();
    this.removeButtonHandlers();
    this.removeOverrideHandlers();
    
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
      this.resolveDebounceTimer = null;
    }
  }

  // === Data Loading ===
  
  async loadSpecs() {
    try {
      // Cache-buster to ensure fresh specs after updates
      const response = await fetch(`config/runtime_specs.v0.json?v=${Date.now()}`);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      this.specs = await response.json();
      console.log('[RuntimeLaunchPanel] Specs loaded:', this.specs.version);
    } catch (e) {
      console.error('[RuntimeLaunchPanel] Failed to load specs:', e);
      this.specs = { version: 'error', runtimes: [], kv_cache_modes: [], runtime_templates: {} };
    }
  }

  async loadProfiles() {
    try {
      const data = await this.heavyClient.getProfiles();
      this.profiles = data.profiles || [];
      console.log('[RuntimeLaunchPanel] Profiles loaded:', this.profiles.length);
      
      const vllmProfiles = this.profiles.filter(p => p.runtime === 'vllm');
      const trtProfiles = this.profiles.filter(p => p.runtime === 'tensorrt');
      
      if (vllmProfiles.length > 0 && !this.selectedProfiles.vllm) {
        this.selectedProfiles.vllm = vllmProfiles[0].id;
      }
      if (trtProfiles.length > 0 && !this.selectedProfiles.tensorrt) {
        this.selectedProfiles.tensorrt = trtProfiles[0].id;
      }
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Failed to load profiles:', e);
      this.profiles = [];
    }
  }

  // === Rendering ===
  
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
  }

  renderRuntimeCard(runtime) {
    const state = this.runtimeStates[runtime.id] || { state: 'OFF' };
    const lampClass = this.getLampClass(state.state);
    const isOllama = runtime.id === 'ollama';
    
    // KV Cache Mode: nur für vLLM/TRT
    const kvModeSection = runtime.has_kv_mode 
      ? this.renderKvCacheMode(runtime)
      : this.renderOllamaInfo(runtime);
    
    // Profile dropdown: nur für vLLM/TRT
    const profileSection = !isOllama ? this.renderProfileDropdown(runtime.id) : '';
    
    // Buttons: Start/Stop für vLLM/TRT
    const buttonsSection = !isOllama 
      ? this.renderButtons(runtime.id, state.state)
      : '';
    
    // Low-Level Parameters (the 3 tuning knobs) - enabled for vLLM
    const groups = (runtime.groups || []).map(g => this.renderParamGroup(g, runtime.id)).join('');
    
    // Warnings (inside Low-Level block conceptually, but rendered after)
    const warningsSection = this.renderWarnings(runtime.id);
    
    return `
      <div class="runtime-card" data-runtime="${runtime.id}">
        <div class="runtime-header">
          <span class="runtime-lamp ${lampClass}"></span>
          <span class="runtime-name">${this.escapeHtml(runtime.label)}</span>
          ${buttonsSection}
        </div>
        ${profileSection}
        <div class="runtime-profile">
          Active Profile: <span class="profile-value">${state.profile || 'n/a'}</span>
        </div>
        <div class="runtime-state-display">
          <span class="state-text"></span>
        </div>
        ${kvModeSection}
        <div class="runtime-params">
          ${groups}
          ${warningsSection}
        </div>
        ${this.renderEffectiveLaunch(runtime)}
      </div>
    `;
  }

  // === Profile Dropdown ===
  
  renderProfileDropdown(runtimeId) {
    const filteredProfiles = this.profiles.filter(p => p.runtime === runtimeId);
    const selectedProfile = this.selectedProfiles[runtimeId];
    
    if (filteredProfiles.length === 0) {
      return `
        <div class="profile-selector">
          <label>Profile:</label>
          <select id="profile-select-${runtimeId}" disabled>
            <option value="">No profiles available</option>
          </select>
        </div>
      `;
    }
    
    const options = filteredProfiles.map(p => {
      const selected = p.id === selectedProfile ? 'selected' : '';
      return `<option value="${p.id}" ${selected}>${this.escapeHtml(p.display || p.id)}</option>`;
    }).join('');
    
    return `
      <div class="profile-selector">
        <label>Profile:</label>
        <select id="profile-select-${runtimeId}">
          ${options}
        </select>
      </div>
    `;
  }

  // === Buttons ===
  
  renderButtons(runtimeId, state) {
    const startDisabled = ['STARTING', 'CHECKING', 'WARMING', 'READY'].includes(state);
    const stopDisabled = ['OFF', 'STOPPED', 'STOPPING'].includes(state);
    
    return `
      <div class="runtime-buttons">
        <button id="btn-start-${runtimeId}" class="btn-start" ${startDisabled ? 'disabled' : ''}>Start</button>
        <button id="btn-stop-${runtimeId}" class="btn-stop" ${stopDisabled ? 'disabled' : ''}>Stop</button>
      </div>
    `;
  }

  // === KV Cache Mode (Quick Preset) ===
  
  renderKvCacheMode(runtime) {
    const modes = this.specs.kv_cache_modes || [];
    const overrideState = this.overrideState[runtime.id];
    const currentMode = overrideState?.mode || runtime.default_mode || 'auto';
    
    // C3-3: Enable for vLLM only
    const isEnabled = runtime.id === 'vllm';
    const disabledAttr = isEnabled ? '' : 'disabled title="Coming in future phase"';
    
    const options = modes.map(m => {
      const selected = m.id === currentMode ? 'selected' : '';
      const warning = m.warning ? ' ⚠️' : '';
      return `<option value="${m.id}" ${selected}>${this.escapeHtml(m.label)}${warning}</option>`;
    }).join('');
    
    const activeMode = modes.find(m => m.id === currentMode);
    const modeTooltip = activeMode ? encodeURIComponent(JSON.stringify({
      what: activeMode.description,
      tradeoff: `Risk: ${activeMode.risk}`,
      when: activeMode.warning || 'Sets defaults for Low-Level Parameters below.'
    })) : '';
    
    return `
      <div class="kv-cache-mode">
        <label>KV Cache Mode:</label>
        <select id="kv-mode-${runtime.id}" ${disabledAttr}>
          ${options}
        </select>
        <span class="param-info" data-tooltip="${modeTooltip}">ⓘ</span>
      </div>
    `;
  }

  // === Ollama Info Box ===
  
  renderOllamaInfo(runtime) {
    const infoText = runtime.info_text || 'No configuration needed.';
    return `
      <div class="ollama-info">
        <span class="info-icon">ℹ️</span>
        <span class="info-text">${this.escapeHtml(infoText)}</span>
      </div>
    `;
  }

  // === Low-Level Parameters (The 3 Tuning Knobs) ===
  
  renderParamGroup(group, runtimeId) {
    const params = group.params.map(p => this.renderParam(p, runtimeId)).join('');
    const resolvingClass = this.overrideState[runtimeId]?.resolving ? 'resolving' : '';
    
    return `
      <details class="param-group ${resolvingClass}" id="param-group-${runtimeId}" ${group.collapsed ? '' : 'open'}>
        <summary>${this.escapeHtml(group.label)}</summary>
        <div class="param-list">
          ${params}
        </div>
      </details>
    `;
  }

  renderParam(param, runtimeId) {
    const inputId = `${runtimeId}-${param.id}`;
    
    // C3-3: Enable for vLLM, get current value from overrideState or resolved or default
    const isVllm = runtimeId === 'vllm';
    const overrideState = this.overrideState[runtimeId];
    
    // Map param.id to override state key
    const overrideKey = this.getOverrideKey(param.id);
    const overrideValue = overrideState?.[overrideKey];
    
    // Priority: user override > resolved from backend > spec default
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
          ${isVllm ? '' : 'disabled'}>`;
        break;
      case 'select': {
        // C3-3: Dynamic options from agent ui_schema, fallback to static JSON
        const uiSch = this.overrideState[runtimeId]?.lastResolved?.ui_schema
          || this.overrideState[runtimeId]?.cachedUiSchema;
        const schemaCon = uiSch?.constraints?.[overrideKey];
        const dynOptions = schemaCon?.allowed || param.options || [];
        
        const opts = dynOptions.map(o => 
          `<option value="${o}" ${String(o) === String(displayValue) ? 'selected' : ''}>${o}</option>`
        ).join('');
        control = `<select id="${inputId}" data-param-id="${param.id}" ${isVllm ? '' : 'disabled'}>${opts}</select>`;
        break;
      }
      case 'checkbox':
        control = `<input type="checkbox" id="${inputId}" 
          ${displayValue ? 'checked' : ''} 
          data-param-id="${param.id}"
          ${isVllm ? '' : 'disabled'}>`;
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
  }

  // Map UI param IDs to internal override keys
  getOverrideKey(paramId) {
    const mapping = {
      'gpu_memory_utilization': 'kv_cache_budget',
      'kv_cache_dtype': 'kv_cache_dtype',
      'max_model_len': 'max_context'
    };
    return mapping[paramId] || paramId;
  }

  // Reverse mapping for API
  getApiOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    if (!state) return {};
    
    const overrides = {};
    if (state.kv_cache_budget !== null) overrides.kv_cache_budget = state.kv_cache_budget;
    if (state.kv_cache_dtype !== null) overrides.kv_cache_dtype = state.kv_cache_dtype;
    if (state.max_context !== null) overrides.max_context = state.max_context;
    return overrides;
  }

  // === Warnings ===
  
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
  }

  // === Effective Launch (Resolved + ALL CLI Flags) ===
  // C3-3a: Two checks - Preview ✓ (validated) and Running ✓ (READY)
  
  renderEffectiveLaunch(runtime) {
    const state = this.overrideState[runtime.id];
    const lastResolved = state?.lastResolved;
    const preview = lastResolved?.effective_launch?.preview;
    const runtimeState = this.runtimeStates[runtime.id];
    const templateId = runtime.template;
    const template = this.specs.runtime_templates?.[templateId];
    
    // Two-check status
    const previewOk = lastResolved?.validated === true;
    const isRunning = runtimeState?.state === 'READY';
    const agentDown = lastResolved?.agent_down === true;
    
    // Status badges
    const previewBadge = agentDown 
      ? '<span class="el-badge el-badge-degraded">⚠️ Agent Down</span>'
      : (previewOk ? '<span class="el-badge el-badge-ok">✓ Preview</span>' : '');
    const runningBadge = isRunning 
      ? '<span class="el-badge el-badge-ok">✓ Running</span>' 
      : '';
    
    // C3-3a: If we have resolved data, show requested vs effective + all flags
    if (preview && preview.effective) {
      const requested = preview.requested || {};
      const effective = preview.effective;
      
      // Build parameter rows with diff highlighting
      const paramRows = this.renderParamDiff('kv_cache_budget', requested, effective)
        + this.renderParamDiff('max_context', requested, effective)
        + this.renderParamDiff('kv_cache_dtype', requested, effective);
      
      // All CLI flags from resolved response
      const resolvedFlagsHtml = (preview.flags_human || []).map(f => 
        `<div class="el-flag"><code>${this.escapeHtml(f)}</code></div>`
      ).join('');
      
      // Notes from agent
      const notesHtml = (preview.notes || []).map(n =>
        `<div class="el-note">${this.escapeHtml(n)}</div>`
      ).join('');
      
      // Fixed flags from template
      let templateFlagsHtml = '';
      if (template?.docker_flags?.length) {
        templateFlagsHtml += `<div class="el-section"><span class="el-label">Docker Flags:</span></div>`;
        template.docker_flags.forEach(flag => {
          templateFlagsHtml += `<div class="el-flag"><code>${this.escapeHtml(flag)}</code></div>`;
        });
      }
      
      return `
        <details class="effective-launch resolved" open>
          <summary>Effective Launch ${previewBadge} ${runningBadge}</summary>
          <div class="effective-launch-content">
            <div class="el-section"><span class="el-label">Resolved Parameters:</span></div>
            ${paramRows}
            <div class="el-section"><span class="el-label">CLI Flags:</span></div>
            ${resolvedFlagsHtml || '<div class="el-note">No variable flags</div>'}
            ${notesHtml ? `<div class="el-section"><span class="el-label">Notes:</span></div>${notesHtml}` : ''}
            ${templateFlagsHtml}
          </div>
        </details>
      `;
    }
    
    // No resolved data: show template info (collapsed)
    if (!template) {
      return `
        <details class="effective-launch">
          <summary>Effective Launch ${runningBadge}</summary>
          <div class="effective-launch-content">
            <p class="preview-placeholder">Preview not computed - select profile and adjust parameters</p>
          </div>
        </details>
      `;
    }
    
    // Static template fallback
    const sections = [];
    sections.push(`<div class="el-row"><span class="el-label">Runtime:</span> ${this.escapeHtml(runtime.label)}</div>`);
    sections.push(`<div class="el-row"><span class="el-label">Executable:</span> <code>${this.escapeHtml(template.executable)}</code></div>`);
    
    if (template.environment?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Environment:</span></div>`);
      template.environment.forEach(env => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(env)}</code></div>`);
      });
    }
    
    if (template.cli_flags?.length) {
      sections.push(`<div class="el-section"><span class="el-label">CLI Flags (template):</span></div>`);
      template.cli_flags.forEach(flag => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(flag)}</code></div>`);
      });
    }
    
    if (template.docker_flags?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Docker Flags:</span></div>`);
      template.docker_flags.forEach(flag => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(flag)}</code></div>`);
      });
    }
    
    if (template.notes?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Notes:</span></div>`);
      template.notes.forEach(note => {
        sections.push(`<div class="el-note">${this.escapeHtml(note)}</div>`);
      });
    }
    
    return `
      <details class="effective-launch">
        <summary>Effective Launch (template) ${runningBadge}</summary>
        <div class="effective-launch-content">
          ${sections.join('\n          ')}
        </div>
      </details>
    `;
  }
  
  // C3-3a: Render parameter row with diff highlighting if requested != effective
  renderParamDiff(key, requested, effective) {
    const reqVal = requested[key];
    const effVal = effective[key];
    
    // No request means mode default was used
    if (reqVal === undefined || reqVal === null) {
      return `<div class="el-row"><span class="el-key">${key}:</span> <strong>${effVal}</strong> <span class="el-default">(default)</span></div>`;
    }
    
    // Request matches effective - no change
    if (reqVal === effVal) {
      return `<div class="el-row"><span class="el-key">${key}:</span> <strong>${effVal}</strong></div>`;
    }
    
    // Request differs from effective - show diff (clamped/adjusted)
    return `<div class="el-row el-clamped"><span class="el-key">${key}:</span> <span class="el-requested">${reqVal}</span> → <strong>${effVal}</strong></div>`;
  }

  // === Button Handlers ===
  
  attachButtonHandlers() {
    const runtimes = ['vllm', 'tensorrt'];
    
    for (const rt of runtimes) {
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        this.boundStartHandlers[rt] = () => this.handleStart(rt);
        startBtn.addEventListener('click', this.boundStartHandlers[rt]);
      }
      
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        this.boundStopHandlers[rt] = () => this.handleStop(rt);
        stopBtn.addEventListener('click', this.boundStopHandlers[rt]);
      }
      
      const selector = document.getElementById(`profile-select-${rt}`);
      if (selector) {
        this.boundProfileChangeHandlers[rt] = (e) => this.handleProfileChange(rt, e);
        selector.addEventListener('change', this.boundProfileChangeHandlers[rt]);
      }
    }
  }
  
  removeButtonHandlers() {
    const runtimes = ['vllm', 'tensorrt'];
    
    for (const rt of runtimes) {
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn && this.boundStartHandlers[rt]) {
        startBtn.removeEventListener('click', this.boundStartHandlers[rt]);
      }
      
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn && this.boundStopHandlers[rt]) {
        stopBtn.removeEventListener('click', this.boundStopHandlers[rt]);
      }
      
      const selector = document.getElementById(`profile-select-${rt}`);
      if (selector && this.boundProfileChangeHandlers[rt]) {
        selector.removeEventListener('change', this.boundProfileChangeHandlers[rt]);
      }
    }
    
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
  }

  // === C3-3: Override Handlers ===
  
  attachOverrideHandlers() {
    // Mode dropdown (vLLM only)
    const modeSelect = document.getElementById('kv-mode-vllm');
    if (modeSelect) {
      this.boundModeChangeHandler = (e) => this.handleModeChange('vllm', e.target.value);
      modeSelect.addEventListener('change', this.boundModeChangeHandler);
    }
    
    // Low-Level Parameter inputs (vLLM only)
    const paramIds = ['gpu_memory_utilization', 'kv_cache_dtype', 'max_model_len'];
    for (const paramId of paramIds) {
      const input = document.getElementById(`vllm-${paramId}`);
      if (input) {
        const handler = (e) => this.handleLowLevelChange('vllm', paramId, e.target);
        this.boundLowLevelHandlers[paramId] = handler;
        
        // Use 'input' for number/text, 'change' for select
        const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
        input.addEventListener(eventType, handler);
      }
    }
  }
  
  removeOverrideHandlers() {
    const modeSelect = document.getElementById('kv-mode-vllm');
    if (modeSelect && this.boundModeChangeHandler) {
      modeSelect.removeEventListener('change', this.boundModeChangeHandler);
    }
    
    const paramIds = ['gpu_memory_utilization', 'kv_cache_dtype', 'max_model_len'];
    for (const paramId of paramIds) {
      const input = document.getElementById(`vllm-${paramId}`);
      if (input && this.boundLowLevelHandlers[paramId]) {
        const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
        input.removeEventListener(eventType, this.boundLowLevelHandlers[paramId]);
      }
    }
    
    this.boundModeChangeHandler = null;
    this.boundLowLevelHandlers = {};
  }
  
  handleModeChange(runtimeId, mode) {
    console.log(`[RuntimeLaunchPanel] Mode changed for ${runtimeId}:`, mode);
    this.overrideState[runtimeId].mode = mode;
    // Unified debounce (300ms) for all changes
    this.triggerResolvePreview(runtimeId, 300);
  }
  
  handleLowLevelChange(runtimeId, paramId, target) {
    const overrideKey = this.getOverrideKey(paramId);
    let value;
    
    if (target.type === 'number') {
      value = target.value ? parseFloat(target.value) : null;
    } else if (target.type === 'checkbox') {
      value = target.checked;
    } else {
      value = target.value || null;
      // C3-3a: Parse numeric select values (budget and max_context are numeric dropdowns)
      if ((overrideKey === 'max_context' || overrideKey === 'kv_cache_budget') && value !== null) {
        value = parseFloat(value);
      }
    }
    
    console.log(`[RuntimeLaunchPanel] Low-level param changed: ${paramId} (${overrideKey}) =`, value);
    this.overrideState[runtimeId][overrideKey] = value;
    
    // Unified debounce (300ms) for all changes
    this.triggerResolvePreview(runtimeId, 300);
  }
  
  handleProfileChange(runtimeId, event) {
    const newValue = event.target.value;
    this.selectedProfiles[runtimeId] = newValue;
    console.log(`[RuntimeLaunchPanel] Profile selected for ${runtimeId}:`, newValue);
    
    if (runtimeId === 'vllm') {
      this.overrideState.vllm.lastResolved = null;
      this.executeResolvePreview(runtimeId);
    }
  }
  
  triggerResolvePreview(runtimeId, debounceMs) {
    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
    }
    
    if (debounceMs === 0) {
      this.executeResolvePreview(runtimeId);
    } else {
      this.resolveDebounceTimer = setTimeout(() => {
        this.executeResolvePreview(runtimeId);
      }, debounceMs);
    }
  }
  
  async executeResolvePreview(runtimeId) {
    const state = this.overrideState[runtimeId];
    const profileId = this.selectedProfiles[runtimeId];
    
    if (!profileId) {
      console.log(`[RuntimeLaunchPanel] No profile selected for ${runtimeId}, skipping preview`);
      return;
    }
    
    state.resolving = true;
    this.updateResolvingUI(runtimeId, true);
    
    try {
      const overrides = this.getApiOverrides(runtimeId);
      
      console.log(`[RuntimeLaunchPanel] Resolve preview: profile=${profileId}, mode=${state.mode}, overrides=`, overrides);
      
      const result = await this.heavyClient.resolvePreview(profileId, state.mode, overrides);
      state.lastResolved = result;
      
      // C3-3: Cache ui_schema separately for degraded fallback
      if (result.ui_schema) {
        state.cachedUiSchema = result.ui_schema;
      }
      
      console.log(`[RuntimeLaunchPanel] Resolve result:`, result);
      this.updateResolvedUI(runtimeId);
      
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Resolve preview failed:`, e);
      this.showFeedback(runtimeId, 'error', `Preview failed: ${e.message}`);
    } finally {
      state.resolving = false;
      this.updateResolvingUI(runtimeId, false);
    }
  }
  
  updateResolvingUI(runtimeId, isResolving) {
    const group = document.getElementById(`param-group-${runtimeId}`);
    if (group) {
      group.classList.toggle('resolving', isResolving);
    }
  }
  
  updateResolvedUI(runtimeId) {
    const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
    if (!card) return;
    
    const runtime = this.specs.runtimes.find(r => r.id === runtimeId);
    if (!runtime) return;
    
    const state = this.overrideState[runtimeId];
    const resolved = state?.lastResolved?.effective_launch?.preview?.effective;
    
    // Update input fields with resolved values (only if no user override)
    if (resolved) {
      const paramMappings = [
        { inputId: `${runtimeId}-gpu_memory_utilization`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-kv_cache_dtype`, key: 'kv_cache_dtype' },
        { inputId: `${runtimeId}-max_model_len`, key: 'max_context' }
      ];
      
      for (const mapping of paramMappings) {
        const input = document.getElementById(mapping.inputId);
        if (!input) continue;
        
        // Only update if user has no override for this field
        const overrideValue = state?.[mapping.key];
        if (overrideValue !== null && overrideValue !== undefined) continue;
        
        const resolvedValue = resolved[mapping.key];
        if (resolvedValue !== undefined) {
          if (input.tagName === 'SELECT') {
            input.value = resolvedValue;
          } else if (input.type === 'checkbox') {
            input.checked = !!resolvedValue;
          } else {
            input.value = resolvedValue;
          }
        }
      }
    }
    
    // C3-3: Rebuild dropdown options from ui_schema (single source of truth)
    const uiSchema = state?.lastResolved?.ui_schema;
    if (uiSchema) {
      const dropdownMappings = [
        { inputId: `${runtimeId}-gpu_memory_utilization`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-kv_cache_dtype`, key: 'kv_cache_dtype' },
        { inputId: `${runtimeId}-max_model_len`, key: 'max_context' }
      ];
      
      for (const mapping of dropdownMappings) {
        const input = document.getElementById(mapping.inputId);
        if (!input || input.tagName !== 'SELECT') continue;
        
        const constraint = uiSchema.constraints?.[mapping.key];
        if (!constraint?.allowed) continue;
        
        const currentVal = state?.[mapping.key] ?? resolved?.[mapping.key] ?? input.value;
        input.innerHTML = constraint.allowed.map(o =>
          `<option value="${o}" ${String(o) === String(currentVal) ? 'selected' : ''}>${o}</option>`
        ).join('');
      }
    }
    
    // Update warnings
    const existingWarnings = card.querySelector('.warnings-container');
    const newWarningsHtml = this.renderWarnings(runtimeId);
    
    if (existingWarnings) {
      if (newWarningsHtml) {
        existingWarnings.outerHTML = newWarningsHtml;
      } else {
        existingWarnings.remove();
      }
    } else if (newWarningsHtml) {
      const paramGroup = card.querySelector('.param-group');
      if (paramGroup) {
        paramGroup.insertAdjacentHTML('afterend', newWarningsHtml);
      }
    }
    
    // Update effective launch
    const existingEffective = card.querySelector('.effective-launch');
    const newEffectiveHtml = this.renderEffectiveLaunch(runtime);
    if (existingEffective) {
      existingEffective.outerHTML = newEffectiveHtml;
    }
  }

  // === Start/Stop Handlers ===
  
  async handleStart(runtimeId) {
    const profileId = this.selectedProfiles[runtimeId];
    const state = this.overrideState[runtimeId];
    
    if (!profileId) {
      this.showFeedback(runtimeId, 'error', 'No profile selected');
      return;
    }
    
    const mode = state?.mode || 'auto';
    const overrides = this.getApiOverrides(runtimeId);
    const hasOverrides = Object.keys(overrides).length > 0;
    
    // Agent-down + overrides check
    if (state?.lastResolved?.agent_down && hasOverrides) {
      this.showFeedback(runtimeId, 'error', 'Agent unavailable - cannot apply overrides');
      return;
    }
    
    console.log(`[RuntimeLaunchPanel] Starting ${runtimeId}:`, profileId, 'mode:', mode, 'overrides:', overrides);
    
    try {
      this.pendingRuntime = runtimeId;
      this.runtimeStates[runtimeId] = { state: 'STARTING', profile: profileId };
      this.updateUI();
      
      await this.heavyClient.load(profileId, mode, hasOverrides ? overrides : null);
      
      if (state?.lastResolved?.agent_down) {
        this.showFeedback(runtimeId, 'info', 'Started with safe defaults (agent unavailable)');
      } else {
        this.showFeedback(runtimeId, 'info', `Loading ${profileId}...`);
      }
      
      setTimeout(() => this.pollStatus(), 500);
      
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Start failed:`, e);
      this.pendingRuntime = null;
      this.runtimeStates[runtimeId] = { state: 'OFF', profile: null };
      this.updateUI();
      
      if (e.status === 409) {
        this.showFeedback(runtimeId, 'warning', 'Operation in progress');
      } else {
        this.showFeedback(runtimeId, 'error', `Start failed: ${e.message}`);
      }
    }
  }
  
  async handleStop(runtimeId) {
    console.log(`[RuntimeLaunchPanel] Stopping ${runtimeId}`);
    
    try {
      const oldState = this.runtimeStates[runtimeId];
      this.runtimeStates[runtimeId] = { state: 'STOPPING', profile: oldState.profile };
      this.updateUI();
      
      await this.heavyClient.stop();
      this.showFeedback(runtimeId, 'info', 'Stopping...');
      this.pendingRuntime = null;
      
      setTimeout(() => this.pollStatus(), 500);
      
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Stop failed:`, e);
      this.showFeedback(runtimeId, 'error', `Stop failed: ${e.message}`);
      this.pollStatus();
    }
  }
  
  showFeedback(runtimeId, type, message) {
    console.log(`[RuntimeLaunchPanel] Feedback (${runtimeId}): ${type} - ${message}`);
    
    const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
    if (!card) return;
    
    const existing = card.querySelector('.runtime-feedback');
    if (existing) existing.remove();
    
    const feedback = document.createElement('div');
    feedback.className = `runtime-feedback feedback-${type}`;
    feedback.textContent = message;
    
    const profileSelector = card.querySelector('.profile-selector');
    const header = card.querySelector('.runtime-header');
    
    if (profileSelector) {
      profileSelector.insertAdjacentElement('afterend', feedback);
    } else if (header) {
      header.insertAdjacentElement('afterend', feedback);
    } else {
      card.prepend(feedback);
    }
    
    setTimeout(() => {
      if (feedback.parentNode) feedback.remove();
    }, 8000);
  }

  // === Status Polling ===
  
  startPolling() {
    this.stopPolling();
    
    this.pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        this.pollStatus();
      }
    }, 2000);
    
    this.pollStatus();
  }

  stopPolling() {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  async pollStatus() {
    // Ollama
    try {
      await this.routerClient.getOllamaModels();
      this.runtimeStates.ollama = { state: 'READY', profile: 'service' };
    } catch (e) {
      this.runtimeStates.ollama = { state: 'OFF', profile: null };
    }
    
    // Heavy (vLLM / TensorRT)
    try {
      const status = await this.heavyClient.getStatus();
      const state = status.state || 'OFF';
      const profileId = status.active_profile_id || status.profile_id;
      
      let runtime = null;
      
      if (profileId) {
        runtime = profileId.startsWith('trt-') ? 'tensorrt' : 'vllm';
      } else if (this.pendingRuntime && state !== 'OFF' && state !== 'STOPPED') {
        runtime = this.pendingRuntime;
      }
      
      if (runtime) {
        this.runtimeStates[runtime] = {
          state: state,
          profile: profileId || '(loading...)',
          healthChecks: status.health_checks || null,
          last_error: status.last_error || null
        };
        
        const other = runtime === 'tensorrt' ? 'vllm' : 'tensorrt';
        if (this.runtimeStates[other].state !== 'OFF') {
          this.runtimeStates[other] = { state: 'OFF', profile: null, healthChecks: null };
        }
        
        if (['READY', 'ERROR', 'STOPPED', 'OFF'].includes(state)) {
          this.pendingRuntime = null;
        }
      } else {
        this.runtimeStates.vllm = { state: 'OFF', profile: null, healthChecks: null };
        this.runtimeStates.tensorrt = { state: 'OFF', profile: null, healthChecks: null };
        this.pendingRuntime = null;
      }
      
    } catch (e) {
      this.runtimeStates.vllm = { state: 'OFF', profile: null, healthChecks: null };
      this.runtimeStates.tensorrt = { state: 'OFF', profile: null, healthChecks: null };
      this.pendingRuntime = null;
    }
    
    // C3-3b: Poll-based retry for dropdown refresh after ERROR
    for (const rt of ['vllm', 'tensorrt']) {
      const newState = this.runtimeStates[rt]?.state;
      const prevState = this._previousStates[rt];
      
      // Transition TO error → arm retries (also covers null -> ERROR)
      if (newState === 'ERROR' && prevState !== 'ERROR') {
        console.log(`[RuntimeLaunchPanel] ERROR transition for ${rt}, arming dropdown refresh (3 retries)`);
        this._errorRefreshRetries[rt] = 3;
      }
      
      // Tick retries while in ERROR
      if (newState === 'ERROR' && this._errorRefreshRetries[rt] > 0) {
        const overState = this.overrideState[rt];
        if (!overState?.resolving) {
          console.log(`[RuntimeLaunchPanel] Dropdown refresh for ${rt} (${this._errorRefreshRetries[rt]} retries left)`);
          try {
            await this.executeResolvePreview(rt);
          } catch (e) {
            console.warn(`[RuntimeLaunchPanel] resolvePreview failed for ${rt} (non-fatal):`, e);
          }
          this._errorRefreshRetries[rt]--;
        }
      }
      
      // Reset retries if no longer in ERROR
      if (newState !== 'ERROR') {
        this._errorRefreshRetries[rt] = 0;
      }
      
      this._previousStates[rt] = newState;
    }
    
    this.updateUI();
  }

  updateUI() {
    this.updateLamps();
    this.updateStateDisplay();
    this.updateButtonStates();
  }

  updateLamps() {
    for (const [runtimeId, state] of Object.entries(this.runtimeStates)) {
      const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
      if (!card) continue;
      
      const lamp = card.querySelector('.runtime-lamp');
      const profile = card.querySelector('.profile-value');
      
      if (lamp) lamp.className = `runtime-lamp ${this.getLampClass(state.state)}`;
      if (profile) profile.textContent = state.profile || 'n/a';
    }
  }

  updateStateDisplay() {
    for (const [runtimeId, state] of Object.entries(this.runtimeStates)) {
      const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
      if (!card) continue;
      
      const stateText = card.querySelector('.state-text');
      if (stateText) stateText.textContent = this.getSmartStateText(state);
    }
  }

  getSmartStateText(state) {
    switch (state.state) {
      case 'OFF':
      case 'STOPPED': return 'Offline';
      case 'STARTING': return 'Starting...';
      case 'CHECKING':
        return state.healthChecks 
          ? `Health Check ${state.healthChecks.attempted}/${state.healthChecks.max}`
          : 'Health Check...';
      case 'WARMING': return 'Warming up...';
      case 'READY': return 'Ready';
      case 'STOPPING': return 'Stopping...';
      case 'ERROR': return state.last_error
        ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
        : 'Error';
      default: return state.state || 'Unknown';
    }
  }

  updateButtonStates() {
    for (const rt of ['vllm', 'tensorrt']) {
      const state = this.runtimeStates[rt]?.state || 'OFF';
      
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        startBtn.disabled = ['STARTING', 'CHECKING', 'WARMING', 'READY'].includes(state);
      }
      
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        stopBtn.disabled = ['OFF', 'STOPPED', 'STOPPING'].includes(state);
      }
      
      const selector = document.getElementById(`profile-select-${rt}`);
      if (selector) {
        selector.disabled = !['OFF', 'STOPPED', 'ERROR'].includes(state);
      }
    }
  }

  getLampClass(state) {
    switch (state) {
      case 'READY': return 'lamp-ready';
      case 'STARTING':
      case 'CHECKING':
      case 'WARMING': return 'lamp-starting';
      case 'STOPPING': return 'lamp-stopping';
      case 'ERROR': return 'lamp-error';
      default: return 'lamp-off';
    }
  }

  // === Tooltips ===
  
  attachTooltipHandlers() {
    const container = document.getElementById('runtime-launch-container');
    if (!container) return;
    
    this.boundHandleTooltip = this.handleTooltip.bind(this);
    this.boundHideTooltip = this.hideTooltip.bind(this);
    
    container.addEventListener('mouseenter', this.boundHandleTooltip, true);
    container.addEventListener('mouseleave', this.boundHideTooltip, true);
  }

  removeTooltipHandlers() {
    const container = document.getElementById('runtime-launch-container');
    if (container && this.boundHandleTooltip) {
      container.removeEventListener('mouseenter', this.boundHandleTooltip, true);
      container.removeEventListener('mouseleave', this.boundHideTooltip, true);
    }
    
    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    this.hideTooltip();
  }

  handleTooltip(e) {
    if (!e.target.classList.contains('param-info')) return;
    
    const tooltipData = e.target.dataset.tooltip;
    if (!tooltipData) return;
    
    try {
      const data = JSON.parse(decodeURIComponent(tooltipData));
      this.showTooltip(e.target, data);
    } catch (err) {
      console.warn('[RuntimeLaunchPanel] Tooltip parse error:', err);
    }
  }

  showTooltip(anchor, data) {
    this.hideTooltip();
    
    const tooltip = document.createElement('div');
    tooltip.className = 'param-tooltip';
    tooltip.id = 'active-tooltip';
    tooltip.innerHTML = `
      <p><strong>What:</strong> ${this.escapeHtml(data.what)}</p>
      <p><strong>Tradeoff:</strong> ${this.escapeHtml(data.tradeoff)}</p>
      <p><strong>When:</strong> ${this.escapeHtml(data.when)}</p>
    `;
    
    document.body.appendChild(tooltip);
    
    const rect = anchor.getBoundingClientRect();
    tooltip.style.top = `${rect.bottom + 8}px`;
    tooltip.style.left = `${rect.left}px`;
  }

  hideTooltip() {
    const existing = document.getElementById('active-tooltip');
    if (existing) existing.remove();
  }

  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
  }
}
