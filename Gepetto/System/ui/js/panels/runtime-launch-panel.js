// Gepetto/System/ui/js/panels/runtime-launch-panel.js
// RuntimeLaunch Control Plane - Operations dashboard for all runtimes
// Phase 2.9.4 Phase A: UI Shell (no execution wired)
//
// Design Philosophy:
// - Ollama is intentionally treated as a zero-tuning runtime
// - RuntimeLaunch exposes lifecycle control and observability, not fine-grained tuning
// - Advanced configuration is reserved for operator runtimes (vLLM, TensorRT-LLM)

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';
    
    // Spec data (loaded on activate)
    this.specs = null;
    
    // Status cache per runtime
    this.runtimeStates = {
      ollama: { state: 'OFF', profile: null },
      vllm: { state: 'OFF', profile: null },
      tensorrt: { state: 'OFF', profile: null }
    };
    
    // Polling
    this.pollTimer = null;
    
    // Clients (reuse existing)
    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    
    // Bound handlers (PFLICHT: für leak-freies remove)
    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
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
    
    // Render cards
    this.renderContent();
    
    // Attach tooltip handlers (bound handlers for clean removal)
    this.attachTooltipHandlers();
    
    // Start status polling (read-only in Phase A)
    this.startPolling();
  }

  deactivate() {
    console.log('[RuntimeLaunchPanel] Deactivated');
    this.stopPolling();
    this.removeTooltipHandlers();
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
    
    // KV Cache Mode: nur für vLLM/TRT, nicht für Ollama
    const kvModeSection = runtime.has_kv_mode 
      ? this.renderKvCacheMode(runtime)
      : this.renderOllamaInfo(runtime);
    
    const groups = (runtime.groups || []).map(g => this.renderParamGroup(g, runtime.id)).join('');
    
    return `
      <div class="runtime-card" data-runtime="${runtime.id}">
        <div class="runtime-header">
          <span class="runtime-lamp ${lampClass}"></span>
          <span class="runtime-name">${this.escapeHtml(runtime.label)}</span>
          <div class="runtime-buttons">
            <button class="btn-start" disabled title="Phase B">Start</button>
            <button class="btn-stop" disabled title="Phase B">Stop</button>
          </div>
        </div>
        <div class="runtime-profile">
          Active Profile: <span class="profile-value">${state.profile || 'n/a'}</span>
        </div>
        ${kvModeSection}
        <div class="runtime-params">
          ${groups}
        </div>
        ${this.renderEffectiveLaunch(runtime)}
        <div class="runtime-footer">
          ⚠️ Execution not wired (Phase B)
        </div>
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
        <select disabled title="Phase B">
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

  // === Status Polling (Read-Only Phase A) ===
  
  startPolling() {
    this.pollTimer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        this.pollStatus();
      }
    }, 5000);
    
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
    // NO FAKE GREEN - only green if endpoint actually responds
    try {
      await this.routerClient.getOllamaModels();
      this.runtimeStates.ollama = { state: 'READY', profile: 'service' };
    } catch (e) {
      this.runtimeStates.ollama = { state: 'OFF', profile: null };
    }
    
    // === Heavy (vLLM / TensorRT): existing API ===
    try {
      const status = await this.heavyClient.getStatus();
      
      if (status.profile_id) {
        const runtime = status.profile_id.startsWith('trt-') ? 'tensorrt' : 'vllm';
        this.runtimeStates[runtime] = {
          state: status.state || 'OFF',
          profile: status.profile_id
        };
        // Other runtime is OFF
        const other = runtime === 'tensorrt' ? 'vllm' : 'tensorrt';
        this.runtimeStates[other] = { state: 'OFF', profile: null };
      } else {
        this.runtimeStates.vllm = { state: 'OFF', profile: null };
        this.runtimeStates.tensorrt = { state: 'OFF', profile: null };
      }
    } catch (e) {
      // Heavy API not available - both OFF
      this.runtimeStates.vllm = { state: 'OFF', profile: null };
      this.runtimeStates.tensorrt = { state: 'OFF', profile: null };
    }
    
    this.updateLamps();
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

  getLampClass(state) {
    switch (state) {
      case 'READY': return 'lamp-ready';
      case 'STARTING':
      case 'CHECKING':
      case 'WARMING':
        return 'lamp-starting';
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
