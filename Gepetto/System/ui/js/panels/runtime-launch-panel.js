// Gepetto/System/ui/js/panels/runtime-launch-panel.js
// RuntimeLaunch Control Plane - Operations dashboard for all runtimes
// Phase 2.9.4A: UI Shell
// Phase 2.9.4B: Start/Stop Mechanics (vLLM, TensorRT only)
//
// Design Philosophy:
// - Ollama is intentionally treated as a zero-tuning runtime (read-only)
// - RuntimeLaunch exposes lifecycle control and observability
// - Advanced configuration is reserved for operator runtimes (vLLM, TensorRT-LLM)
//
// Version: 2.0.1 - Fixed polling bug, added debug logging

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';
    
    // Spec data (loaded on activate)
    this.specs = null;
    
    // Profile data from Heavy API
    this.profiles = [];
    
    // Selected profile per runtime (UI state, not active)
    // IMPORTANT: selectedProfile ≠ activeProfile (from status.profile_id)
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
    
    // Polling
    this.pollTimer = null;
    
    // Clients (reuse existing)
    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    
    // Bound handlers (PFLICHT: für leak-freies remove)
    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    this.boundStartHandlers = {};  // { vllm: fn, tensorrt: fn }
    this.boundStopHandlers = {};   // { vllm: fn, tensorrt: fn }
    this.boundProfileChangeHandlers = {};  // { vllm: fn, tensorrt: fn }
  }

  init() {
    console.log('[RuntimeLaunchPanel] Initialized');
  }

  render() {
    return '<div id="runtime-launch-container"></div>';
  }

  async activate() {
    console.log('[RuntimeLaunchPanel] Activated');
    
    // Load spec (once per activate, could cache)
    await this.loadSpecs();
    
    // Load profiles from Heavy API
    await this.loadProfiles();
    
    // Render cards
    this.renderContent();
    
    // Attach tooltip handlers (bound handlers for clean removal)
    this.attachTooltipHandlers();
    
    // Attach button handlers for vLLM/TRT
    this.attachButtonHandlers();
    
    // Start status polling
    this.startPolling();
  }

  deactivate() {
    console.log('[RuntimeLaunchPanel] Deactivated');
    this.stopPolling();
    this.removeTooltipHandlers();
    this.removeButtonHandlers();
  }

  // === Data Loading ===
  
  async loadSpecs() {
    try {
      const response = await fetch('config/runtime_specs.v0.json');
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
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
      
      // Set default selections (first profile per runtime)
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
    
    // Ollama: read-only (no Start/Stop buttons, no profile dropdown)
    const isOllama = runtime.id === 'ollama';
    
    // KV Cache Mode: nur für vLLM/TRT, nicht für Ollama
    const kvModeSection = runtime.has_kv_mode 
      ? this.renderKvCacheMode(runtime)
      : this.renderOllamaInfo(runtime);
    
    // Profile dropdown: nur für vLLM/TRT
    const profileSection = !isOllama ? this.renderProfileDropdown(runtime.id) : '';
    
    // Buttons: Start/Stop für vLLM/TRT, keine für Ollama
    const buttonsSection = !isOllama 
      ? this.renderButtons(runtime.id, state.state)
      : '';
    
    const groups = (runtime.groups || []).map(g => this.renderParamGroup(g, runtime.id)).join('');
    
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
        </div>
        ${this.renderEffectiveLaunch(runtime)}
      </div>
    `;
  }

  // === Profile Dropdown (vLLM/TRT only) ===
  
  renderProfileDropdown(runtimeId) {
    // Filter profiles by runtime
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

  // === Buttons (vLLM/TRT only) ===
  
  renderButtons(runtimeId, state) {
    // Button state logic:
    // Start: disabled when STARTING, CHECKING, WARMING, READY
    // Stop: disabled when OFF, STOPPED, STOPPING (enabled in ERROR!)
    const startDisabled = ['STARTING', 'CHECKING', 'WARMING', 'READY'].includes(state);
    const stopDisabled = ['OFF', 'STOPPED', 'STOPPING'].includes(state);
    
    return `
      <div class="runtime-buttons">
        <button id="btn-start-${runtimeId}" class="btn-start" ${startDisabled ? 'disabled' : ''}>Start</button>
        <button id="btn-stop-${runtimeId}" class="btn-stop" ${stopDisabled ? 'disabled' : ''}>Stop</button>
      </div>
    `;
  }

  // === KV Cache Mode (vLLM/TRT only) ===
  
  renderKvCacheMode(runtime) {
    const modes = this.specs.kv_cache_modes || [];
    const defaultMode = runtime.default_mode || 'auto';
    
    const options = modes.map(m => {
      const selected = m.id === defaultMode ? 'selected' : '';
      const warning = m.warning ? ' ⚠️' : '';
      return `<option value="${m.id}" ${selected}>${this.escapeHtml(m.label)}${warning}</option>`;
    }).join('');
    
    // Tooltip für aktiven Mode
    const activeMode = modes.find(m => m.id === defaultMode);
    const modeTooltip = activeMode ? encodeURIComponent(JSON.stringify({
      what: activeMode.description,
      tradeoff: `Risk: ${activeMode.risk}`,
      when: activeMode.warning || 'No special considerations.'
    })) : '';
    
    return `
      <div class="kv-cache-mode">
        <label>KV Cache Mode:</label>
        <select disabled title="Phase C applies to launch parameters">
          ${options}
        </select>
        <span class="param-info" data-tooltip="${modeTooltip}">ⓘ</span>
      </div>
    `;
  }

  // === Ollama Info Box (no KV Cache Mode) ===
  
  renderOllamaInfo(runtime) {
    const infoText = runtime.info_text || 'No configuration needed.';
    return `
      <div class="ollama-info">
        <span class="info-icon">ℹ️</span>
        <span class="info-text">${this.escapeHtml(infoText)}</span>
      </div>
    `;
  }

  // === Effective Launch Block (Read-Only) ===
  
  renderEffectiveLaunch(runtime) {
    const templateId = runtime.template;
    const template = this.specs.runtime_templates?.[templateId];
    
    if (!template) {
      return `
        <details class="effective-launch">
          <summary>Effective Launch (read-only) ⓘ</summary>
          <div class="effective-launch-content">
            <p class="no-template">No template configured</p>
          </div>
        </details>
      `;
    }
    
    // Build sections based on template content
    const sections = [];
    
    // Header
    sections.push(`<div class="el-row"><span class="el-label">Runtime:</span> ${this.escapeHtml(runtime.label)}</div>`);
    sections.push(`<div class="el-row"><span class="el-label">Executable:</span> <code>${this.escapeHtml(template.executable)}</code></div>`);
    
    // Environment (Ollama)
    if (template.environment?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Environment:</span></div>`);
      template.environment.forEach(env => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(env)}</code></div>`);
      });
    }
    
    // CLI Flags (vLLM/TRT)
    if (template.cli_flags?.length) {
      sections.push(`<div class="el-section"><span class="el-label">CLI Flags:</span></div>`);
      template.cli_flags.forEach(flag => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(flag)}</code></div>`);
      });
    }
    
    // Docker Flags
    if (template.docker_flags?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Docker Flags:</span></div>`);
      template.docker_flags.forEach(flag => {
        sections.push(`<div class="el-flag"><code>${this.escapeHtml(flag)}</code></div>`);
      });
    }
    
    // Config File (TRT)
    if (template.config_file) {
      sections.push(`<div class="el-row"><span class="el-label">Config File:</span> <code>${this.escapeHtml(template.config_file)}</code></div>`);
    }
    
    // Notes
    if (template.notes?.length) {
      sections.push(`<div class="el-section"><span class="el-label">Notes:</span></div>`);
      template.notes.forEach(note => {
        sections.push(`<div class="el-note">${this.escapeHtml(note)}</div>`);
      });
    }
    
    return `
      <details class="effective-launch">
        <summary>Effective Launch (read-only) ⓘ</summary>
        <div class="effective-launch-content">
          ${sections.join('\n          ')}
        </div>
      </details>
    `;
  }

  renderParamGroup(group, runtimeId) {
    const params = group.params.map(p => this.renderParam(p, runtimeId)).join('');
    
    return `
      <details class="param-group" ${group.collapsed ? '' : 'open'}>
        <summary>${this.escapeHtml(group.label)}</summary>
        <div class="param-list">
          ${params}
        </div>
      </details>
    `;
  }

  renderParam(param, runtimeId) {
    const inputId = `${runtimeId}-${param.id}`;
    let control = '';
    
    switch (param.type) {
      case 'number':
        control = `<input type="number" id="${inputId}" 
          value="${param.default}" 
          min="${param.min || ''}" 
          max="${param.max || ''}" 
          step="${param.step || 1}"
          disabled>`;
        break;
      case 'select':
        const opts = (param.options || []).map(o => 
          `<option value="${o}" ${o === param.default ? 'selected' : ''}>${o}</option>`
        ).join('');
        control = `<select id="${inputId}" disabled>${opts}</select>`;
        break;
      case 'checkbox':
        control = `<input type="checkbox" id="${inputId}" 
          ${param.default ? 'checked' : ''} 
          disabled>`;
        break;
      default:
        control = `<span>${param.default}</span>`;
    }
    
    // encodeURIComponent to handle special chars in tooltip text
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

  // === Button Handlers (vLLM/TRT) ===
  
  attachButtonHandlers() {
    const runtimes = ['vllm', 'tensorrt'];
    
    for (const rt of runtimes) {
      // Start button
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        this.boundStartHandlers[rt] = () => this.handleStart(rt);
        startBtn.addEventListener('click', this.boundStartHandlers[rt]);
      }
      
      // Stop button
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        this.boundStopHandlers[rt] = () => this.handleStop(rt);
        stopBtn.addEventListener('click', this.boundStopHandlers[rt]);
      }
      
      // Profile selector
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
      // Start button
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn && this.boundStartHandlers[rt]) {
        startBtn.removeEventListener('click', this.boundStartHandlers[rt]);
      }
      
      // Stop button
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn && this.boundStopHandlers[rt]) {
        stopBtn.removeEventListener('click', this.boundStopHandlers[rt]);
      }
      
      // Profile selector
      const selector = document.getElementById(`profile-select-${rt}`);
      if (selector && this.boundProfileChangeHandlers[rt]) {
        selector.removeEventListener('change', this.boundProfileChangeHandlers[rt]);
      }
    }
    
    // Null handlers for GC
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
  }
  
  handleProfileChange(runtimeId, event) {
    const newValue = event.target.value;
    this.selectedProfiles[runtimeId] = newValue;
    console.log(`[RuntimeLaunchPanel] Profile selected for ${runtimeId}:`, newValue);
  }
  
  async handleStart(runtimeId) {
    const profileId = this.selectedProfiles[runtimeId];
    
    if (!profileId) {
      this.showFeedback(runtimeId, 'error', 'No profile selected');
      return;
    }
    
    console.log(`[RuntimeLaunchPanel] Starting ${runtimeId} with profile:`, profileId);
    
    try {
      // Track which runtime we're starting
      this.pendingRuntime = runtimeId;
      
      // Optimistic UI update
      this.runtimeStates[runtimeId] = { state: 'STARTING', profile: profileId };
      this.updateUI();
      
      await this.heavyClient.load(profileId);
      this.showFeedback(runtimeId, 'info', `Loading ${profileId}...`);
      
      // Trigger immediate poll to get real status
      setTimeout(() => this.pollStatus(), 500);
      
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Start failed:`, e);
      this.pendingRuntime = null;
      
      // Revert optimistic update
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
      // Optimistic UI update
      const oldState = this.runtimeStates[runtimeId];
      this.runtimeStates[runtimeId] = { state: 'STOPPING', profile: oldState.profile };
      this.updateUI();
      
      await this.heavyClient.stop();
      this.showFeedback(runtimeId, 'info', 'Stopping...');
      
      // Clear pending runtime
      this.pendingRuntime = null;
      
      // Trigger immediate poll
      setTimeout(() => this.pollStatus(), 500);
      
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Stop failed:`, e);
      this.showFeedback(runtimeId, 'error', `Stop failed: ${e.message}`);
      // Poll to get real status
      this.pollStatus();
    }
  }
  
  showFeedback(runtimeId, type, message) {
    console.log(`[RuntimeLaunchPanel] Feedback (${runtimeId}): ${type} - ${message}`);
    
    const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
    if (!card) {
      console.warn(`[RuntimeLaunchPanel] Card not found for ${runtimeId}`);
      return;
    }
    
    // Remove existing feedback
    const existing = card.querySelector('.runtime-feedback');
    if (existing) existing.remove();
    
    // Create feedback element
    const feedback = document.createElement('div');
    feedback.className = `runtime-feedback feedback-${type}`;
    feedback.textContent = message;
    
    // Insert after profile selector (or after header if no selector)
    const profileSelector = card.querySelector('.profile-selector');
    const header = card.querySelector('.runtime-header');
    
    if (profileSelector) {
      profileSelector.insertAdjacentElement('afterend', feedback);
    } else if (header) {
      header.insertAdjacentElement('afterend', feedback);
    } else {
      card.prepend(feedback);
    }
    
    // Auto-remove after 8 seconds (longer for visibility)
    setTimeout(() => {
      if (feedback.parentNode) feedback.remove();
    }, 8000);
  }

  // === Status Polling ===
  
  startPolling() {
    // Clear any existing timer
    this.stopPolling();
    
    this.pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        this.pollStatus();
      }
    }, 2000);  // 2s for more responsive updates
    
    // Initial poll
    this.pollStatus();
  }

  stopPolling() {
    if (this.pollTimer) {
      clearInterval(this.pollTimer);
      this.pollTimer = null;
    }
  }

  async pollStatus() {
    // === Ollama: REAL CHECK via getOllamaModels() ===
    try {
      await this.routerClient.getOllamaModels();
      this.runtimeStates.ollama = { state: 'READY', profile: 'service' };
    } catch (e) {
      this.runtimeStates.ollama = { state: 'OFF', profile: null };
    }
    
    // === Heavy (vLLM / TensorRT): existing API ===
    try {
      const status = await this.heavyClient.getStatus();
      console.log('[RuntimeLaunchPanel] Heavy status:', JSON.stringify(status));
      
      const state = status.state || 'OFF';
      // API returns active_profile_id, not profile_id!
      const profileId = status.active_profile_id || status.profile_id;
      
      // Determine which runtime based on profile_id or pending
      let runtime = null;
      
      if (profileId) {
        // We have a profile_id - use it to determine runtime
        runtime = profileId.startsWith('trt-') ? 'tensorrt' : 'vllm';
      } else if (this.pendingRuntime && state !== 'OFF' && state !== 'STOPPED') {
        // No profile_id but we have a pending runtime and state is transitioning
        runtime = this.pendingRuntime;
      }
      
      if (runtime) {
        // Update the active runtime
        this.runtimeStates[runtime] = {
          state: state,
          profile: profileId || '(loading...)',
          healthChecks: status.health_checks || null
        };
        
        // Other runtime is OFF
        const other = runtime === 'tensorrt' ? 'vllm' : 'tensorrt';
        if (this.runtimeStates[other].state !== 'OFF') {
          this.runtimeStates[other] = { state: 'OFF', profile: null, healthChecks: null };
        }
        
        // Clear pending if we reached a terminal state
        if (state === 'READY' || state === 'ERROR' || state === 'STOPPED' || state === 'OFF') {
          this.pendingRuntime = null;
        }
      } else {
        // No profile, no pending, state is OFF/STOPPED - both runtimes are OFF
        this.runtimeStates.vllm = { state: 'OFF', profile: null, healthChecks: null };
        this.runtimeStates.tensorrt = { state: 'OFF', profile: null, healthChecks: null };
        this.pendingRuntime = null;
      }
      
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Heavy status poll failed:', e.message);
      // Heavy API not available - both OFF
      this.runtimeStates.vllm = { state: 'OFF', profile: null, healthChecks: null };
      this.runtimeStates.tensorrt = { state: 'OFF', profile: null, healthChecks: null };
      this.pendingRuntime = null;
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
      
      if (lamp) {
        lamp.className = `runtime-lamp ${this.getLampClass(state.state)}`;
      }
      if (profile) {
        profile.textContent = state.profile || 'n/a';
      }
    }
  }

  updateStateDisplay() {
    for (const [runtimeId, state] of Object.entries(this.runtimeStates)) {
      const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
      if (!card) continue;
      
      const stateText = card.querySelector('.state-text');
      if (stateText) {
        stateText.textContent = this.getSmartStateText(state);
      }
    }
  }

  getSmartStateText(state) {
    switch (state.state) {
      case 'OFF':
      case 'STOPPED':
        return 'Offline';
      case 'STARTING':
        return 'Starting...';
      case 'CHECKING':
        if (state.healthChecks) {
          return `Health Check ${state.healthChecks.attempted}/${state.healthChecks.max}`;
        }
        return 'Health Check...';
      case 'WARMING':
        return 'Warming up...';
      case 'READY':
        return 'Ready';
      case 'STOPPING':
        return 'Stopping...';
      case 'ERROR':
        return 'Error';
      default:
        return state.state || 'Unknown';
    }
  }

  updateButtonStates() {
    const runtimes = ['vllm', 'tensorrt'];
    
    for (const rt of runtimes) {
      const state = this.runtimeStates[rt]?.state || 'OFF';
      
      // Start button: disabled when STARTING, CHECKING, WARMING, READY
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        startBtn.disabled = ['STARTING', 'CHECKING', 'WARMING', 'READY'].includes(state);
      }
      
      // Stop button: disabled ONLY when OFF, STOPPED, STOPPING
      // CRITICAL: Must be enabled in ERROR state (escape hatch!)
      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        stopBtn.disabled = ['OFF', 'STOPPED', 'STOPPING'].includes(state);
      }
      
      // Profile selector: disabled when runtime active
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
      case 'WARMING':
        return 'lamp-starting';
      case 'STOPPING': return 'lamp-stopping';
      case 'ERROR': return 'lamp-error';
      default: return 'lamp-off';
    }
  }

  // === Tooltips (bound handlers for leak-free removal) ===
  
  attachTooltipHandlers() {
    const container = document.getElementById('runtime-launch-container');
    if (!container) return;
    
    // PFLICHT: Bound handlers einmalig speichern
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
    
    // Nullen für GC
    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    
    // Cleanup any open tooltip
    this.hideTooltip();
  }

  handleTooltip(e) {
    if (!e.target.classList.contains('param-info')) return;
    
    const tooltipData = e.target.dataset.tooltip;
    if (!tooltipData) return;
    
    try {
      // decodeURIComponent for safe parsing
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
    
    // Position near anchor
    const rect = anchor.getBoundingClientRect();
    tooltip.style.top = `${rect.bottom + 8}px`;
    tooltip.style.left = `${rect.left}px`;
  }

  hideTooltip() {
    const existing = document.getElementById('active-tooltip');
    if (existing) existing.remove();
  }

  // === Helpers ===
  
  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
  }
}
