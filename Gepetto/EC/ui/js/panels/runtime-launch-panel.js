/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Control Plane"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchPanel"
FilePath: "Gepetto/System/ui/js/panels/runtime-launch-panel.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Core orchestrator for RuntimeLaunch panel. Manages lifecycle, polling, state, tooltips. Mixes in Renderer and Overrides via prototype."
DocID: "a1b2c3d4e5f6789001020304050607a1"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.RuntimeLaunchRenderer"
  - "Gepetto.UI.RuntimeLaunchOverrides"
DependsOn: []
---
*/
// Design Philosophy:
// - Ollama = zero-tuning (read-only), vLLM/TRT = operator runtimes with overrides
// - Preview is display only; Start always uses server truth (no cached resolved)
// - UI uses canonical names: kv_cache_budget, max_context, kv_cache_dtype
//
// Split structure (loaded via <script> tags, global scope):
//   runtime-launch-renderer.js  → RuntimeLaunchRenderer (render methods)
//   runtime-launch-overrides.js → RuntimeLaunchOverrides (override/resolve logic)
//   runtime-launch-panel.js     → RuntimeLaunchPanel class (this file, loaded last)

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';

    this.specs = null;
    this.profiles = [];

    this.selectedProfiles = {
      vllm: null,
      tensorrt: null,
      ollama: null
    };

    this.pendingRuntime = null;

    // AP-12a: Initial state UNKNOWN until first poll (ChatGPT guardrail #4)
    this.runtimeStates = {
      ollama: { state: 'UNKNOWN', profile: null, healthChecks: null },
      vllm: { state: 'UNKNOWN', profile: null, healthChecks: null },
      tensorrt: { state: 'UNKNOWN', profile: null, healthChecks: null }
    };

    this._previousStates = { vllm: null, tensorrt: null, ollama: null };
    this._ollamaModelsLoaded = false;
    this._errorRefreshRetries = { vllm: 0, tensorrt: 0 };

    this.overrideState = {
      vllm: {
        kv_cache_budget: null,
        kv_cache_dtype: null,
        max_context: null,
        worker_context: null,
        lastResolved: null,
        resolving: false
      },
      tensorrt: {
        kv_cache_budget: null,
        max_context: null,
        batch_size: null,
        worker_context: null,
        lastResolved: null,
        resolving: false
      }
    };

    this.pollTimer = null;
    this.resolveDebounceTimer = null;

    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    // BL-051 AP-8 B1: m2Client retired, runtimeClient is the new
    // profile-data source (RuntimeProfileDTO via /router/api/profiles).
    this.runtimeClient = new RuntimeClient();

    // Bound handlers for leak-free removal
    this.lastSavedReadyProfile = { vllm: null, tensorrt: null };

    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
    this.boundLowLevelHandlers = {};
  }

  init() {
    console.log('[RuntimeLaunchPanel] Initialized');
  }

  render() {
    return '<div id="runtime-launch-container"></div>';
  }

  async activate() {
    console.log('[RuntimeLaunchPanel] Activated');
    this.restorePersistedState();
    await this.loadSpecs();
    await this.loadProfiles();
    this.renderContent();
    this.attachTooltipHandlers();
    this.attachButtonHandlers();
    this.attachCollapseHandlers();
    this.attachOverrideHandlers();
    this.startPolling();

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
    this.removeCollapseHandlers();
    this.removeOverrideHandlers();

    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
      this.resolveDebounceTimer = null;
    }
  }

  // === Persisted State ===

  restorePersistedState() {
    // Restore Ollama selection (no overrides)
    const savedOllama = localStorage.getItem('gepetto.rtl.selected.ollama');
    if (savedOllama) this.selectedProfiles.ollama = savedOllama;

    for (const rt of ['vllm', 'tensorrt']) {
      const savedProfile = localStorage.getItem(`gepetto.rtl.selected.${rt}`);
      if (savedProfile) this.selectedProfiles[rt] = savedProfile;

      try {
        const savedOverrides = localStorage.getItem(`gepetto.rtl.overrides.${rt}`);
        if (savedOverrides) {
          const parsed = JSON.parse(savedOverrides);
          const state = this.overrideState[rt];
          // BL-051 AP-8 C2: canonical override keys, identical for vllm + tensorrt.
          // batch_size retired (no DTO field, no PUT contract). Old persisted
          // payloads carrying batch_size are silently ignored by the `k in state`
          // guard below.
          const keys = ['kv_cache_budget', 'kv_cache_dtype', 'max_context', 'worker_context'];
          for (const k of keys) {
            if (parsed[k] !== undefined && k in state) state[k] = parsed[k];
          }
        }
      } catch (e) {
        console.warn(`[RuntimeLaunchPanel] Failed to restore overrides for ${rt}:`, e);
        localStorage.removeItem(`gepetto.rtl.overrides.${rt}`);
      }
    }
  }

  // === Data Loading ===

  async loadSpecs() {
    try {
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
      // BL-051 AP-8 B1: RuntimeProfileDTO via S2 /api/profiles (flat list).
      // Each entry is normalised with `id` / `display` aliases so the legacy
      // renderer + selectedProfiles paths keep working unchanged. All DTO
      // fields are spread onto the entry so renderer can read e.g.
      // `p.kv_cache_budget_min` directly. Ollama pseudo-profiles are
      // injected later in loadOllamaModels() (their shape uses `id` natively).
      const dtos = await this.runtimeClient.getProfiles();
      this.profiles = dtos.map(dto => ({
        ...dto,
        id: dto.profile_id,
        display: dto.model_display_name || dto.profile_id,
      }));
      console.log('[RuntimeLaunchPanel] Profiles loaded:', this.profiles.length);

      for (const rt of ['vllm', 'tensorrt', 'ollama']) {
        const rtProfiles = this.profiles.filter(p => p.runtime === rt);
        if (rtProfiles.length === 0) continue;
        const profileIds = rtProfiles.map(p => p.id);

        // Priority: persisted selection (from restorePersistedState) > lastSuccess > first
        if (this.selectedProfiles[rt] && profileIds.includes(this.selectedProfiles[rt])) continue;

        try {
          const lastSuccess = localStorage.getItem(`gepetto.rtl.lastSuccess.${rt}`);
          if (lastSuccess) {
            const parsed = JSON.parse(lastSuccess);
            if (parsed.profileId && profileIds.includes(parsed.profileId)) {
              this.selectedProfiles[rt] = parsed.profileId;
              if (!localStorage.getItem(`gepetto.rtl.overrides.${rt}`) && parsed.overrides) {
                const state = this.overrideState[rt];
                Object.entries(parsed.overrides).forEach(([k, v]) => { if (k in state) state[k] = v; });
              }
              continue;
            }
          }
        } catch (e) { /* corrupted → ignore */ }

        this.selectedProfiles[rt] = rtProfiles[0].id;
      }
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Failed to load profiles:', e);
      this.profiles = [];
    }
    // AP-11: Also load Ollama models from Agent2
    await this.loadOllamaModels();
  }

  /**
   * Load installed Ollama models from Agent2 and inject into profiles list.
   * Called on initial load and when Ollama transitions to READY.
   */
  async loadOllamaModels() {
    // BL-035: Skip model load if Ollama is not running
    const ollamaState = this.runtimeStates.ollama?.state;
    if (ollamaState !== 'READY') {
      this.profiles = this.profiles.filter(p => p.runtime !== 'ollama');
      this._ollamaModelsLoaded = false;
      const selector = document.getElementById('profile-select-ollama');
      if (selector) {
        selector.innerHTML = '<option value="">Ollama stopped</option>';
        selector.disabled = true;
      }
      return;
    }

    try {
      const data = await this.heavyClient.ollamaModels();
      const models = data.models || [];

      // Remove old Ollama entries from profiles
      this.profiles = this.profiles.filter(p => p.runtime !== 'ollama');

      // Inject as profile-like objects
      for (const m of models) {
        this.profiles.push({
          id: m.id || m.display,
          display: m.display || m.id,
          runtime: 'ollama'
        });
      }

      // Auto-select first if none selected
      if (!this.selectedProfiles.ollama && models.length > 0) {
        this.selectedProfiles.ollama = models[0].id || models[0].display;
      }

      this._ollamaModelsLoaded = true;
      console.log(`[RuntimeLaunchPanel] Ollama models loaded: ${models.length}`);

      // Re-render Ollama dropdown
      const selector = document.getElementById('profile-select-ollama');
      if (selector) {
        const filtered = this.profiles.filter(p => p.runtime === 'ollama');
        selector.innerHTML = filtered.map(p => {
          const sel = p.id === this.selectedProfiles.ollama ? 'selected' : '';
          return `<option value="${p.id}" ${sel}>${this.escapeHtml(p.display)}</option>`;
        }).join('') || '<option value="">No models installed</option>';
        selector.disabled = filtered.length === 0;
      }
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Failed to load Ollama models:', e);
      // Silently fail — dropdown stays empty, user sees "No profiles available"
    }
  }

  // === Button Handlers ===

  attachButtonHandlers() {
    for (const rt of ['vllm', 'tensorrt', 'ollama']) {
      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        this.boundStartHandlers[rt] = (e) => { e.preventDefault(); e.stopPropagation(); this.handleStart(rt); };
        startBtn.addEventListener('click', this.boundStartHandlers[rt]);
      }

      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        this.boundStopHandlers[rt] = (e) => { e.preventDefault(); e.stopPropagation(); this.handleStop(rt); };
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
    for (const rt of ['vllm', 'tensorrt', 'ollama']) {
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

  // === Start/Stop ===

  async handleStart(runtimeId) {
    // AP-12a: Ollama uses different lifecycle (Agent2 daemon control)
    if (runtimeId === 'ollama') {
      return this.handleOllamaStart();
    }

    const profileId = this.selectedProfiles[runtimeId];
    const state = this.overrideState[runtimeId];

    if (!profileId) {
      this.showFeedback(runtimeId, 'error', 'No profile selected');
      return;
    }

    const overrides = this.getApiOverrides(runtimeId);
    const hasOverrides = Object.keys(overrides).length > 0;

    if (state?.lastResolved?.agent_down && hasOverrides) {
      this.showFeedback(runtimeId, 'error', 'Agent unavailable - cannot apply overrides');
      return;
    }

    console.log(`[RuntimeLaunchPanel] Starting ${runtimeId}:`, profileId, 'overrides:', overrides);

    // Auto-clear removed (Step 5b): user controls chat history via "New Chat" button.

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
    // AP-12a: Ollama uses different lifecycle
    if (runtimeId === 'ollama') {
      return this.handleOllamaStop();
    }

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

  // === Ollama Lifecycle (AP-12a) ===

  async handleOllamaStart() {
    console.log('[RuntimeLaunchPanel] Starting Ollama daemon via Agent2');
    try {
      this.runtimeStates.ollama = { state: 'STARTING', profile: null };
      this.updateUI();
      await this.heavyClient.ollamaStart();
      this.showFeedback('ollama', 'info', 'Ollama daemon starting...');
      setTimeout(() => this.pollStatus(), 1000);
    } catch (e) {
      console.error('[RuntimeLaunchPanel] Ollama start failed:', e);
      this.runtimeStates.ollama = { state: 'OFF', profile: null };
      this.updateUI();
      this.showFeedback('ollama', 'error', `Start failed: ${e.message}`);
    }
  }

  async handleOllamaStop() {
    console.log('[RuntimeLaunchPanel] Stopping Ollama daemon via Agent2');
    try {
      this.runtimeStates.ollama = { state: 'STOPPING', profile: null };
      this.updateUI();
      await this.heavyClient.ollamaStop();
      this.showFeedback('ollama', 'info', 'Ollama daemon stopping...');
      setTimeout(() => this.pollStatus(), 1000);
    } catch (e) {
      console.error('[RuntimeLaunchPanel] Ollama stop failed:', e);
      this.showFeedback('ollama', 'error', `Stop failed: ${e.message}`);
      this.pollStatus();
    }
  }

  showFeedback(runtimeId, type, message) {
    console.log(`[RuntimeLaunchPanel] Feedback (${runtimeId}): ${type} - ${message}`);

    const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
    if (!card) return;

    // Auto-open collapsed card so user sees feedback
    const details = card.querySelector('.runtime-card-details');
    if (details && !details.open) {
      details.open = true;
      localStorage.setItem(`gepetto.rtl.collapsed.${runtimeId}`, 'open');
    }

    const existing = card.querySelector('.runtime-feedback');
    if (existing) existing.remove();

    const feedback = document.createElement('div');
    feedback.className = `runtime-feedback feedback-${type}`;
    feedback.textContent = message;

    const cardBody = card.querySelector('.runtime-card-body');
    const profileSelector = card.querySelector('.profile-selector');

    if (profileSelector) {
      profileSelector.insertAdjacentElement('afterend', feedback);
    } else if (cardBody) {
      cardBody.prepend(feedback);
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

  // === Worker Info Adapter (BL-051 AP-8 B1, retire in AP-9) ===

  /**
   * Look up worker info for an S2 runtime profile ID.
   *
   * BL-051 AP-8 B1: legacy adapter for ChatView (chat-view.js:248ff
   * `_getActiveWorkerInfo`). Speeds the surface from RuntimeProfileDTO
   * cache (`this.profiles`) instead of the retired M2 unified profiles.
   * Retire in AP-9 when ChatView consumes the typed status DTOs directly.
   *
   * @param {string} s2ProfileId - S2 profile ID (e.g. "vllm-qwen3-8b-fp4")
   * @returns {{worker_ready: boolean, model_id: string}|null}
   */
  getWorkerInfo(s2ProfileId) {
    if (!s2ProfileId || !this.profiles.length) return null;
    const profile = this.profiles.find(p => p.profile_id === s2ProfileId);
    if (!profile) return null;
    return {
      worker_ready: Boolean(profile.worker_capable),
      model_id: profile.model_id,
    };
  }

  async pollStatus() {
    // BL-051 AP-8 B2: pollDiscovery() retired. Profile data now lives in
    // this.profiles (DTO cache, refreshed via loadProfiles).

    // Ollama — AP-12a: Use Agent2 status instead of model list
    try {
      const ollamaData = await this.heavyClient.ollamaStatus();
      const prevOllamaState = this.runtimeStates.ollama?.state;
      if (ollamaData.active) {
        // Don't snap back to READY if we just requested stop (race condition)
        if (prevOllamaState !== 'STOPPING') {
          this.runtimeStates.ollama = { state: 'READY', profile: 'daemon' };
          // AP-11: Load models on first READY transition
          if (prevOllamaState !== 'READY' || !this._ollamaModelsLoaded) {
            this.loadOllamaModels();
          }
        }
      } else {
        // Don't snap to OFF if we just requested start (daemon still booting)
        if (prevOllamaState !== 'STARTING') {
          this.runtimeStates.ollama = { state: 'OFF', profile: null };
          this._ollamaModelsLoaded = false;
        }
      }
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
        // BL-051 AP-8 B2: bucket diskriminator from DTO `runtime` field.
        // No fallback heuristic — if the DTO cache misses, we accept the
        // dropped status tick; loadProfiles() refreshes on next activate.
        const dto = this.profiles.find(p => p.profile_id === profileId);
        runtime = dto?.runtime || null;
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

        // Sync dropdown to active profile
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

        // Save lastSuccess on READY transition (once per profile)
        if (state === 'READY' && profileId) {
          if (this.lastSavedReadyProfile[runtime] !== profileId) {
            const overrides = this.getApiOverrides(runtime);
            localStorage.setItem(`gepetto.rtl.lastSuccess.${runtime}`, JSON.stringify({
              profileId, overrides: Object.keys(overrides).length > 0 ? overrides : null, timestamp: Date.now()
            }));
            this.lastSavedReadyProfile[runtime] = profileId;
          }
        }
        if (state !== 'READY') {
          this.lastSavedReadyProfile[runtime] = null;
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

    // Poll-based retry for dropdown refresh after ERROR
    for (const rt of ['vllm', 'tensorrt']) {
      const newState = this.runtimeStates[rt]?.state;
      const prevState = this._previousStates[rt];

      if (newState === 'ERROR' && prevState !== 'ERROR') {
        console.log(`[RuntimeLaunchPanel] ERROR transition for ${rt}, arming dropdown refresh (3 retries)`);
        this._errorRefreshRetries[rt] = 3;
      }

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

      if (newState !== 'ERROR') {
        this._errorRefreshRetries[rt] = 0;
      }

      this._previousStates[rt] = newState;
    }

    this.updateUI();
  }

  // === UI Updates ===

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
      if (profile) {
        const profileId = state.profile || 'n/a';
        const workerInfo = this.getWorkerInfo(profileId);
        const badge = workerInfo?.worker_ready ? ' \u{1F41D}' : '';
        profile.textContent = profileId + badge;
      }
    }
  }

  updateStateDisplay() {
    for (const [runtimeId, state] of Object.entries(this.runtimeStates)) {
      const card = document.querySelector(`.runtime-card[data-runtime="${runtimeId}"]`);
      if (!card) continue;

      const text = this.getSmartStateText(state);
      const bodyText = card.querySelector('.state-text');
      const inlineText = card.querySelector('.state-text-inline');
      if (bodyText) bodyText.textContent = text;
      if (inlineText) inlineText.textContent = text;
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
      case 'UNKNOWN': return 'Checking...';
      case 'ERROR': return state.last_error
        ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
        : 'Error';
      default: return state.state || 'Unknown';
    }
  }

  updateButtonStates() {
    // AP-12a: Check if any runtime is active (for exclusive enforcement)
    const anyActive = Object.entries(this.runtimeStates).some(
      ([_, s]) => ['READY', 'STARTING', 'CHECKING', 'WARMING'].includes(s.state)
    );

    for (const rt of ['vllm', 'tensorrt', 'ollama']) {
      const state = this.runtimeStates[rt]?.state || 'UNKNOWN';
      const thisActive = ['READY', 'STARTING', 'CHECKING', 'WARMING'].includes(state);
      // Disable start if: own runtime busy, UNKNOWN (pre-poll), or another runtime is active
      const otherActive = anyActive && !thisActive;

      const startBtn = document.getElementById(`btn-start-${rt}`);
      if (startBtn) {
        startBtn.disabled = thisActive || state === 'UNKNOWN' || otherActive;
      }

      const stopBtn = document.getElementById(`btn-stop-${rt}`);
      if (stopBtn) {
        stopBtn.disabled = ['OFF', 'STOPPED', 'STOPPING', 'UNKNOWN'].includes(state);
      }

      const selector = document.getElementById(`profile-select-${rt}`);
      if (selector) {
        // Ollama dropdown always editable (on-demand model switching)
        if (rt === 'ollama') {
          selector.disabled = false;
        } else {
          selector.disabled = !['OFF', 'STOPPED', 'ERROR'].includes(state);
        }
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
      case 'UNKNOWN': return 'lamp-unknown';
      default: return 'lamp-off';
    }
  }

  // === Collapse Handlers ===

  attachCollapseHandlers() {
    this.boundCollapseHandlers = {};
    for (const rt of ['ollama', 'vllm', 'tensorrt']) {
      // Outer card details
      const details = document.getElementById(`rtl-details-${rt}`);
      if (details) {
        const handler = () => {
          localStorage.setItem(`gepetto.rtl.collapsed.${rt}`, details.open ? 'open' : 'closed');
        };
        details.addEventListener('toggle', handler);
        this.boundCollapseHandlers[`card-${rt}`] = { el: details, handler };
      }

      // Inner: param-group
      const paramGroup = document.getElementById(`param-group-${rt}`);
      if (paramGroup) {
        const pgHandler = () => {
          localStorage.setItem(`gepetto.rtl.paramgroup.${rt}`, paramGroup.open ? 'open' : 'closed');
        };
        paramGroup.addEventListener('toggle', pgHandler);
        this.boundCollapseHandlers[`pg-${rt}`] = { el: paramGroup, handler: pgHandler };
      }

      // Inner: effective-launch
      const effectiveLaunch = document.getElementById(`effective-launch-${rt}`);
      if (effectiveLaunch) {
        const elHandler = () => {
          localStorage.setItem(`gepetto.rtl.effectivelaunch.${rt}`, effectiveLaunch.open ? 'open' : 'closed');
        };
        effectiveLaunch.addEventListener('toggle', elHandler);
        this.boundCollapseHandlers[`el-${rt}`] = { el: effectiveLaunch, handler: elHandler };
      }
    }
  }

  removeCollapseHandlers() {
    for (const [key, entry] of Object.entries(this.boundCollapseHandlers || {})) {
      if (entry.el && entry.handler) entry.el.removeEventListener('toggle', entry.handler);
    }
    this.boundCollapseHandlers = {};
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

  // === Panel-API (AP-12a, ChatGPT guardrail #3) ===
  // Public interface for ChatView coupling. ChatView uses ONLY these methods.

  /**
   * Which runtime is currently active (READY)?
   * @returns {"ollama"|"vllm"|"tensorrt"|null}
   */
  getActiveRuntime() {
    for (const [rt, state] of Object.entries(this.runtimeStates)) {
      if (state.state === 'READY') return rt;
    }
    return null;
  }

  /**
   * Canonical model_id of the active runtime's selected profile.
   * BL-051 AP-8 B3: read directly from RuntimeProfileDTO cache; the legacy
   * getWorkerInfo() adapter is no longer on this path.
   * @returns {string|null}
   */
  getActiveModelId() {
    const rt = this.getActiveRuntime();
    if (!rt) return null;
    if (rt === 'ollama') return this.selectedProfiles.ollama || null;
    const profileId = this.selectedProfiles[rt] || this.runtimeStates[rt]?.profile;
    if (!profileId) return null;
    const dto = this.profiles.find(p => p.profile_id === profileId);
    return dto?.model_id || profileId;
  }

  /**
   * Is any runtime ready for chat?
   * @returns {boolean}
   */
  isReady() {
    return this.getActiveRuntime() !== null;
  }
}

// Mix in renderer and override methods
Object.assign(RuntimeLaunchPanel.prototype, RuntimeLaunchRenderer);
Object.assign(RuntimeLaunchPanel.prototype, RuntimeLaunchOverrides);
