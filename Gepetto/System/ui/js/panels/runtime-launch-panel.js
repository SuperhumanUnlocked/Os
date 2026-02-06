// Gepetto/System/ui/js/panels/runtime-launch-panel.js
// RuntimeLaunch Control Plane - Operations dashboard for all runtimes
// Phase 2.9.4A: UI Shell
// Phase 2.9.4B: Start/Stop Mechanics (vLLM, TensorRT only)
// Phase 2.9.4C3-3: Override Controls (Low-Level Parameters, Live Preview)
// Phase 2.9.4G: TRT Override Enablement — overrideState.tensorrt, TRT handlers
// Phase 2.9.5: UI-Entrümpelung — Mode removed, Effective Launch 3-Block
//
// Design Philosophy:
// - Ollama is intentionally treated as a zero-tuning runtime (read-only)
// - RuntimeLaunch exposes lifecycle control and observability
// - Advanced configuration is reserved for operator runtimes (vLLM, TensorRT-LLM)
// - Preview is display only; Start always uses server truth (no cached resolved)
// - Low-Level Parameters are the 3 tuning knobs (defaults from Agent spec)
// - UI uses canonical names: kv_cache_budget, max_context, kv_cache_dtype
//
// Version: 3.1.0 - Phase 2.9.4G: TRT Override Enablement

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
    
    // C3-3: Override state per runtime (vLLM + TensorRT)
    // These map to the tuning knobs in Low-Level Parameters
    this.overrideState = {
      vllm: {
        // The 3 tuning knobs (null = use spec default)
        kv_cache_budget: null,      // maps to gpu_memory_utilization in UI
        kv_cache_dtype: null,       // maps to kv_cache_dtype
        max_context: null,          // maps to max_model_len
        // Preview state
        lastResolved: null,
        resolving: false
      },
      tensorrt: {
        // TRT tuning knobs (null = use spec default)
        kv_cache_budget: null,      // maps to free_gpu_memory_fraction in UI
        max_context: null,          // maps to max_seq_len
        batch_size: null,           // maps to max_batch_size (TRT-only)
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
    
    // C3-3/2.9.4G: Trigger initial preview for runtimes with profiles selected
    for (const rt of ['vllm', 'tensorrt']) {
      if (this.selectedProfiles[rt]) {
        this.executeResolvePreview(rt);
      }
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
      this.specs = { version: 'error', runtimes: [], runtime_templates: {} };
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
    
    // Ollama gets info box, vLLM/TRT get nothing here (Low-Level Params below)
    const infoSection = isOllama ? this.renderOllamaInfo(runtime) : '';
    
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
        ${infoSection}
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
    
    // C3-3/2.9.4G: Enable for runtimes with overrideState (vLLM + TRT)
    const hasOverrides = !!this.overrideState[runtimeId];
    const isEditable = hasOverrides && !param.read_only;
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
          ${isEditable ? '' : 'disabled'}>`;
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
  }

  // Map UI param IDs to internal override keys
  getOverrideKey(paramId) {
    const mapping = {
      // vLLM param IDs
      'gpu_memory_utilization': 'kv_cache_budget',
      'kv_cache_dtype': 'kv_cache_dtype',
      'max_model_len': 'max_context',
      // TRT param IDs
      'free_gpu_memory_fraction': 'kv_cache_budget',
      'max_seq_len': 'max_context',
      'max_batch_size': 'batch_size'
    };
    return mapping[paramId] || paramId;
  }

  // Reverse mapping for API (runtime-specific keys)
  getApiOverrides(runtimeId) {
    const state = this.overrideState[runtimeId];
    if (!state) return {};
    
    const overrides = {};
    // Shared overrides
    if (state.kv_cache_budget !== null) overrides.kv_cache_budget = state.kv_cache_budget;
    if (state.max_context !== null) overrides.max_context = state.max_context;
    // Runtime-specific overrides
    if (runtimeId === 'vllm') {
      if (state.kv_cache_dtype !== null) overrides.kv_cache_dtype = state.kv_cache_dtype;
    } else if (runtimeId === 'tensorrt') {
      if (state.batch_size !== null) overrides.batch_size = state.batch_size;
    }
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

  // === Effective Launch (3-Block Layout, Phase 2.9.5) ===
  // Block 1: Resolved by Agent (validated parameters)
  // Block 2: Fixed CLI Flags (from runtime_specs.v0.json template)
  // Block 3: Container context (Docker flags, env, volumes from template)
  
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
    
    // === Block 1: Resolved by Agent ===
    let block1 = '';
    if (preview && preview.effective) {
      const requested = preview.requested || {};
      const effective = preview.effective;
      
      // Runtime-specific param display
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
    
    // === Block 2: Fixed CLI Flags (from template) ===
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
    
    // === Block 3: Container context (from template) ===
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
    
    return `
      <details class="effective-launch${previewOk ? ' resolved' : ''}" open>
        <summary>Effective Launch ${previewBadge} ${runningBadge}</summary>
        <div class="effective-launch-content">
          ${block1}
          ${block2}
          ${block3}
        </div>
      </details>
    `;
  }
  
  // C3-3a: Render parameter row with diff highlighting if requested != effective
  renderParamDiff(key, requested, effective) {
    const reqVal = requested[key];
    const effVal = effective[key];
    
    // No request means spec default was used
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
    // Low-Level Parameter inputs per runtime
    const runtimeParams = {
      vllm: ['gpu_memory_utilization', 'kv_cache_dtype', 'max_model_len'],
      tensorrt: ['free_gpu_memory_fraction', 'max_seq_len', 'max_batch_size']
    };
    
    for (const [rt, paramIds] of Object.entries(runtimeParams)) {
      for (const paramId of paramIds) {
        const input = document.getElementById(`${rt}-${paramId}`);
        if (input && !input.disabled) {
          const handlerKey = `${rt}-${paramId}`;
          const handler = (e) => this.handleLowLevelChange(rt, paramId, e.target);
          this.boundLowLevelHandlers[handlerKey] = handler;
          
          // Use 'input' for number/text, 'change' for select
          const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
          input.addEventListener(eventType, handler);
        }
      }
    }
  }
  
  removeOverrideHandlers() {
    for (const [handlerKey, handler] of Object.entries(this.boundLowLevelHandlers)) {
      const input = document.getElementById(handlerKey);
      if (input && handler) {
        const eventType = input.tagName === 'SELECT' ? 'change' : 'input';
        input.removeEventListener(eventType, handler);
      }
    }
    
    this.boundLowLevelHandlers = {};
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
      // C3-3a/2.9.4G: Parse numeric select values
      if (['max_context', 'kv_cache_budget', 'batch_size'].includes(overrideKey) && value !== null) {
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
    
    if (this.overrideState[runtimeId]) {
      this.overrideState[runtimeId].lastResolved = null;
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
      
      console.log(`[RuntimeLaunchPanel] Resolve preview: profile=${profileId}, overrides=`, overrides);
      
      const result = await this.heavyClient.resolvePreview(profileId, overrides);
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
      // Runtime-specific param mappings (UI param ID → canonical override key)
      const paramMappings = runtimeId === 'tensorrt' ? [
        { inputId: `${runtimeId}-free_gpu_memory_fraction`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-max_seq_len`, key: 'max_context' },
        { inputId: `${runtimeId}-max_batch_size`, key: 'batch_size' }
      ] : [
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
    
    // C3-3/2.9.4G: Rebuild dropdown options from ui_schema (single source of truth)
    const uiSchema = state?.lastResolved?.ui_schema;
    if (uiSchema) {
      // Reuse runtime-aware mappings for dropdown rebuild
      const dropdownMappings = runtimeId === 'tensorrt' ? [
        { inputId: `${runtimeId}-free_gpu_memory_fraction`, key: 'kv_cache_budget' },
        { inputId: `${runtimeId}-max_seq_len`, key: 'max_context' },
        { inputId: `${runtimeId}-max_batch_size`, key: 'batch_size' }
      ] : [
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
    
    const overrides = this.getApiOverrides(runtimeId);
    const hasOverrides = Object.keys(overrides).length > 0;
    
    // Agent-down + overrides check
    if (state?.lastResolved?.agent_down && hasOverrides) {
      this.showFeedback(runtimeId, 'error', 'Agent unavailable - cannot apply overrides');
      return;
    }
    
    console.log(`[RuntimeLaunchPanel] Starting ${runtimeId}:`, profileId, 'overrides:', overrides);
    
    try {
      this.pendingRuntime = runtimeId;
      this.runtimeStates[runtimeId] = { state: 'STARTING', profile: profileId };
      this.updateUI();
      
      await this.heavyClient.load(profileId, hasOverrides ? overrides : null);
      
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
        
        // 2.9.4G: Sync dropdown selection to active profile after refresh
        if (profileId && this.selectedProfiles[runtime] !== profileId) {
          console.log(`[RuntimeLaunchPanel] Syncing dropdown: ${runtime} → ${profileId}`);
          this.selectedProfiles[runtime] = profileId;
          const selector = document.getElementById(`profile-select-${runtime}`);
          if (selector) selector.value = profileId;
          if (this.overrideState[runtime]) {
            this.executeResolvePreview(runtime);
          }
        }
        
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
