/*
---
Header_Standard: "V1.4"
Title: "RuntimeLaunch Control Plane"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.RuntimeLaunchPanel"
FilePath: "Gepetto/EC/ui/js/panels/runtime-launch-panel.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Per-client accordion orchestrator for RuntimeLaunch panel. Manages lifecycle, polling, slot-scoped state, tooltips. Mixes in Renderer and Overrides via prototype."
DocID: "a1b2c3d4e5f6789001020304050607a1"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.RuntimeLaunchRenderer"
  - "Gepetto.UI.RuntimeLaunchOverrides"
DependsOn: []
---
*/
// Design Philosophy:
// - Top-level structure: one accordion per client slot. Inside each
//   accordion the operator picks a runtime, then a profile, then params.
// - Single-active-per-client is a UI rule (Start/Stop on the slot,
//   sibling runtimes get locked while one is busy).
// - Ollama = zero-tuning (read-only), vLLM/TRT = operator runtimes with overrides
// - Preview is display only; Start always uses server truth (no cached resolved)
// - UI uses canonical names: kv_cache_budget, max_context, kv_cache_dtype
//
// Per-client restructure: all state buckets gain a [slot] dimension.
// LocalStorage keys gain a `${slot}.` segment. DOM ids gain a `${slot}-`
// prefix. Public-API methods take a verbatim `slotId` argument. The slot
// list comes from GovernanceClientDTO via AccessClient.getClientSettings,
// filtered on `is_bound && visible_in_ui` (same filter as Governance Panel).
// Today: one slot, internal_2. Backend per-client architecture lives in
// BL-036 — frontend is already shaped for it.
//
// Split structure (loaded via <script> tags, global scope):
//   runtime-launch-renderer.js  → RuntimeLaunchRenderer (render methods)
//   runtime-launch-overrides.js → RuntimeLaunchOverrides (override/resolve logic)
//   runtime-launch-panel.js     → RuntimeLaunchPanel class (this file, loaded last)

// Module-level constant: the runtimes a client can run. BL-036 will
// replace this with a DTO-driven list per slot.
const RUNTIME_OPTIONS = ['vllm', 'tensorrt', 'ollama'];

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';

    this.specs = null;
    this.profiles = [];

    // Slot list, populated in activate() via _loadClientSlots().
    // Each entry: { slot_id, display_name }.
    this._clientSlots = [];

    // Per-slot state buckets. All initialised lazily by _ensureSlotState
    // once the slot list is known.
    this.selectedProfiles = {};      // { [slot]: { vllm, tensorrt, ollama } }
    this.selectedRuntime = {};       // { [slot]: 'vllm'|'tensorrt'|'ollama' }
    this.runtimeStates = {};         // { [slot]: { vllm, tensorrt, ollama } }
    this.overrideState = {};         // { [slot]: { vllm, tensorrt } }
    this._previousStates = {};       // { [slot]: { vllm, tensorrt, ollama } }
    this._errorRefreshRetries = {};  // { [slot]: { vllm, tensorrt } }
    this._ollamaModelsLoaded = {};   // { [slot]: bool }
    this.lastSavedReadyProfile = {}; // { [slot]: { vllm, tensorrt } }
    this.pendingRuntime = {};        // { [slot]: 'vllm'|'tensorrt'|'ollama'|null }

    this.pollTimer = null;
    this.resolveDebounceTimer = null;

    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    // RuntimeClient is the profile-data source (RuntimeProfileDTO via
    // /router/api/profiles).
    this.runtimeClient = new RuntimeClient();
    // AccessClient is consumed for the slot list.
    this.accessClient = new AccessClient();

    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    // Composite key `${slot}-${runtime}` for all per-slot-per-runtime handlers.
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
    this.boundLowLevelHandlers = {};
    // Composite key `${slot}` for runtime-selector dropdowns.
    this.boundRuntimeSelectHandlers = {};
    // Composite keys: `card-${slot}`, `pg-${slot}-${runtime}`, `el-${slot}-${runtime}`.
    this.boundCollapseHandlers = {};
  }

  init() {
    console.log('[RuntimeLaunchPanel] Initialized');
  }

  render() {
    return '<div id="runtime-launch-container"></div>';
  }

  async activate() {
    console.log('[RuntimeLaunchPanel] Activated');
    await this._loadClientSlots();
    this._ensureSlotState();
    this.restorePersistedState();
    await this.loadSpecs();
    await this.loadProfiles();
    this.renderContent();
    this.attachTooltipHandlers();
    this.attachButtonHandlers();
    this.attachRuntimeSelectHandlers();
    this.attachCollapseHandlers();
    this.attachOverrideHandlers();
    this.startPolling();

    // Initial preview for any slot+runtime combo where the operator's
    // selected runtime is vllm/tensorrt and a profile is already chosen.
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = this.selectedRuntime[slot];
      if ((rt === 'vllm' || rt === 'tensorrt') && this.selectedProfiles[slot]?.[rt]) {
        this.executeResolvePreview(slot, rt);
      }
    }
  }

  deactivate() {
    console.log('[RuntimeLaunchPanel] Deactivated');
    this.stopPolling();
    this.removeTooltipHandlers();
    this.removeButtonHandlers();
    this.removeRuntimeSelectHandlers();
    this.removeCollapseHandlers();
    this.removeOverrideHandlers();

    if (this.resolveDebounceTimer) {
      clearTimeout(this.resolveDebounceTimer);
      this.resolveDebounceTimer = null;
    }
  }

  // === Client Slot Discovery ===

  /**
   * Load the visible client slot list once per activate(). Mirrors the
   * Governance Panel filter (`is_bound && visible_in_ui`) and adds a
   * RuntimeLauncher-specific filter: only `internal_*` slots host
   * runtimes. External clients (Claude, ChatGPT) consume runtimes on
   * internal slots — they don't run any themselves.
   */
  async _loadClientSlots() {
    try {
      const data = await this.accessClient.getClientSettings();
      const clients = data.clients || [];
      this._clientSlots = clients
        .filter(c => c.is_bound && c.visible_in_ui)
        .filter(c => typeof c.client_id === 'string' && c.client_id.startsWith('internal_'))
        .map(c => ({ slot_id: c.client_id, display_name: c.display_name }));
      console.log(`[RuntimeLaunchPanel] Slots loaded: ${this._clientSlots.length}`,
                  this._clientSlots.map(s => s.slot_id));
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Failed to load client slots:', e);
      this._clientSlots = [];
    }
  }

  /**
   * Lazy-initialise all per-slot state buckets. Called once after slot
   * discovery and before any state read. Idempotent.
   */
  _ensureSlotState() {
    for (const { slot_id: slot } of this._clientSlots) {
      if (!this.selectedProfiles[slot]) {
        this.selectedProfiles[slot] = { vllm: null, tensorrt: null, ollama: null };
      }
      if (!this.selectedRuntime[slot]) {
        this.selectedRuntime[slot] = null;
      }
      if (!this.runtimeStates[slot]) {
        this.runtimeStates[slot] = {
          ollama: { state: 'UNKNOWN', profile: null, healthChecks: null },
          vllm: { state: 'UNKNOWN', profile: null, healthChecks: null },
          tensorrt: { state: 'UNKNOWN', profile: null, healthChecks: null },
        };
      }
      if (!this.overrideState[slot]) {
        this.overrideState[slot] = {
          vllm: {
            kv_cache_budget: null,
            kv_cache_dtype: null,
            max_context: null,
            worker_context: null,
            lastResolved: null,
            resolving: false,
          },
          tensorrt: {
            kv_cache_budget: null,
            kv_cache_dtype: null,
            max_context: null,
            worker_context: null,
            lastResolved: null,
            resolving: false,
          },
        };
      }
      if (!this._previousStates[slot]) {
        this._previousStates[slot] = { vllm: null, tensorrt: null, ollama: null };
      }
      if (!this._errorRefreshRetries[slot]) {
        this._errorRefreshRetries[slot] = { vllm: 0, tensorrt: 0 };
      }
      if (this._ollamaModelsLoaded[slot] === undefined) {
        this._ollamaModelsLoaded[slot] = false;
      }
      if (!this.lastSavedReadyProfile[slot]) {
        this.lastSavedReadyProfile[slot] = { vllm: null, tensorrt: null };
      }
      if (this.pendingRuntime[slot] === undefined) {
        this.pendingRuntime[slot] = null;
      }
    }
  }

  // === Persisted State ===

  restorePersistedState() {
    for (const { slot_id: slot } of this._clientSlots) {
      const savedRuntime = localStorage.getItem(`gepetto.rtl.${slot}.runtime`);
      if (savedRuntime && RUNTIME_OPTIONS.includes(savedRuntime)) {
        this.selectedRuntime[slot] = savedRuntime;
      }

      const savedOllama = localStorage.getItem(`gepetto.rtl.${slot}.selected.ollama`);
      if (savedOllama) this.selectedProfiles[slot].ollama = savedOllama;

      for (const rt of ['vllm', 'tensorrt']) {
        const savedProfile = localStorage.getItem(`gepetto.rtl.${slot}.selected.${rt}`);
        if (savedProfile) this.selectedProfiles[slot][rt] = savedProfile;

        try {
          const savedOverrides = localStorage.getItem(`gepetto.rtl.${slot}.overrides.${rt}`);
          if (savedOverrides) {
            const parsed = JSON.parse(savedOverrides);
            const state = this.overrideState[slot][rt];
            const keys = ['kv_cache_budget', 'kv_cache_dtype', 'max_context', 'worker_context'];
            for (const k of keys) {
              if (parsed[k] !== undefined && k in state) state[k] = parsed[k];
            }
          }
        } catch (e) {
          console.warn(`[RuntimeLaunchPanel] Failed to restore overrides for ${slot}/${rt}:`, e);
          localStorage.removeItem(`gepetto.rtl.${slot}.overrides.${rt}`);
        }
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

  /**
   * Load the RuntimeProfileDTO cache only if it is empty. Lets other panels
   * (e.g. ChatView) hydrate on demand without depending on this panel having
   * been activated this session, and without re-running the full loadProfiles()
   * side effects when the cache is already warm.
   */
  async ensureProfilesLoaded() {
    if (Array.isArray(this.profiles) && this.profiles.length > 0) return;
    await this.loadProfiles();
  }

  async loadProfiles() {
    try {
      const dtos = await this.runtimeClient.getProfiles();
      this.profiles = dtos.map(dto => ({
        ...dto,
        id: dto.profile_id,
        display: dto.model_display_name || dto.profile_id,
      }));
      console.log('[RuntimeLaunchPanel] Profiles loaded:', this.profiles.length);

      for (const { slot_id: slot } of this._clientSlots) {
        for (const rt of ['vllm', 'tensorrt', 'ollama']) {
          const rtProfiles = this.profiles.filter(
            p => p.runtime === rt && p.client_id === slot
          );
          if (rtProfiles.length === 0) continue;
          const profileIds = rtProfiles.map(p => p.id);

          if (this.selectedProfiles[slot][rt]
              && profileIds.includes(this.selectedProfiles[slot][rt])) continue;

          try {
            const lastSuccess = localStorage.getItem(`gepetto.rtl.${slot}.lastSuccess.${rt}`);
            if (lastSuccess) {
              const parsed = JSON.parse(lastSuccess);
              if (parsed.profileId && profileIds.includes(parsed.profileId)) {
                this.selectedProfiles[slot][rt] = parsed.profileId;
                if (!localStorage.getItem(`gepetto.rtl.${slot}.overrides.${rt}`) && parsed.overrides) {
                  const state = this.overrideState[slot][rt];
                  Object.entries(parsed.overrides).forEach(([k, v]) => {
                    if (state && k in state) state[k] = v;
                  });
                }
                continue;
              }
            }
          } catch (e) { /* corrupted → ignore */ }

          this.selectedProfiles[slot][rt] = rtProfiles[0].id;
        }

        if (!this.selectedRuntime[slot]) {
          const firstWithProfile = RUNTIME_OPTIONS.find(rt =>
            this.profiles.some(p => p.runtime === rt && p.client_id === slot)
          );
          this.selectedRuntime[slot] = firstWithProfile || 'vllm';
        }
      }
    } catch (e) {
      console.warn('[RuntimeLaunchPanel] Failed to load profiles:', e);
      this.profiles = [];
    }
    for (const { slot_id: slot } of this._clientSlots) {
      await this.loadOllamaModels(slot);
    }
  }

  /**
   * Load installed Ollama models from Agent2 and inject into the profiles
   * cache for one slot. Today the heavyClient.ollamaModels endpoint is
   * global; per-slot Agent routing arrives in BL-036.
   */
  async loadOllamaModels(slot) {
    const ollamaState = this.runtimeStates[slot]?.ollama?.state;
    if (ollamaState !== 'READY') {
      this.profiles = this.profiles.filter(
        p => !(p.runtime === 'ollama' && p.client_id === slot)
      );
      this._ollamaModelsLoaded[slot] = false;
      const selector = document.getElementById(`profile-select-${slot}-ollama`);
      if (selector) {
        selector.innerHTML = '<option value="">Ollama stopped</option>';
        selector.disabled = true;
      }
      return;
    }

    try {
      const data = await this.heavyClient.ollamaModels();
      const models = data.models || [];

      this.profiles = this.profiles.filter(
        p => !(p.runtime === 'ollama' && p.client_id === slot)
      );

      for (const m of models) {
        this.profiles.push({
          id: m.id || m.display,
          profile_id: m.id || m.display,
          display: m.display || m.id,
          runtime: 'ollama',
          client_id: slot,
        });
      }

      if (!this.selectedProfiles[slot].ollama && models.length > 0) {
        this.selectedProfiles[slot].ollama = models[0].id || models[0].display;
      }

      this._ollamaModelsLoaded[slot] = true;
      console.log(`[RuntimeLaunchPanel] Ollama models loaded for ${slot}: ${models.length}`);

      const selector = document.getElementById(`profile-select-${slot}-ollama`);
      if (selector) {
        const filtered = this.profiles.filter(
          p => p.runtime === 'ollama' && p.client_id === slot
        );
        selector.innerHTML = filtered.map(p => {
          const sel = p.id === this.selectedProfiles[slot].ollama ? 'selected' : '';
          return `<option value="${p.id}" ${sel}>${this.escapeHtml(p.display)}</option>`;
        }).join('') || '<option value="">No models installed</option>';
        selector.disabled = filtered.length === 0;
      }
    } catch (e) {
      console.warn(`[RuntimeLaunchPanel] Failed to load Ollama models for ${slot}:`, e);
    }
  }

  // === Runtime Selector Handlers ===

  attachRuntimeSelectHandlers() {
    for (const { slot_id: slot } of this._clientSlots) {
      const sel = document.getElementById(`runtime-select-${slot}`);
      if (sel) {
        const handler = (e) => this.handleRuntimeSelect(slot, e.target.value);
        this.boundRuntimeSelectHandlers[slot] = handler;
        sel.addEventListener('change', handler);
      }
    }
  }

  removeRuntimeSelectHandlers() {
    for (const [slot, handler] of Object.entries(this.boundRuntimeSelectHandlers)) {
      const sel = document.getElementById(`runtime-select-${slot}`);
      if (sel && handler) sel.removeEventListener('change', handler);
    }
    this.boundRuntimeSelectHandlers = {};
  }

  handleRuntimeSelect(slot, runtime) {
    if (!RUNTIME_OPTIONS.includes(runtime)) return;
    console.log(`[RuntimeLaunchPanel] Runtime selected for ${slot}: ${runtime}`);
    this.selectedRuntime[slot] = runtime;
    localStorage.setItem(`gepetto.rtl.${slot}.runtime`, runtime);

    // Re-render and re-attach all DOM-coupled handlers.
    this.removeButtonHandlers();
    this.removeRuntimeSelectHandlers();
    this.removeCollapseHandlers();
    this.removeOverrideHandlers();
    this.renderContent();
    this.attachButtonHandlers();
    this.attachRuntimeSelectHandlers();
    this.attachCollapseHandlers();
    this.attachOverrideHandlers();

    if ((runtime === 'vllm' || runtime === 'tensorrt')
        && this.selectedProfiles[slot]?.[runtime]) {
      this.executeResolvePreview(slot, runtime);
    }
  }

  // === Button Handlers ===

  attachButtonHandlers() {
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of RUNTIME_OPTIONS) {
        const key = `${slot}-${rt}`;

        const startBtn = document.getElementById(`btn-start-${slot}-${rt}`);
        if (startBtn) {
          this.boundStartHandlers[key] = (e) => {
            e.preventDefault(); e.stopPropagation(); this.handleStart(slot, rt);
          };
          startBtn.addEventListener('click', this.boundStartHandlers[key]);
        }

        const stopBtn = document.getElementById(`btn-stop-${slot}-${rt}`);
        if (stopBtn) {
          this.boundStopHandlers[key] = (e) => {
            e.preventDefault(); e.stopPropagation(); this.handleStop(slot, rt);
          };
          stopBtn.addEventListener('click', this.boundStopHandlers[key]);
        }

        const selector = document.getElementById(`profile-select-${slot}-${rt}`);
        if (selector) {
          this.boundProfileChangeHandlers[key] = (e) => this.handleProfileChange(slot, rt, e);
          selector.addEventListener('change', this.boundProfileChangeHandlers[key]);
        }
      }
    }
  }

  removeButtonHandlers() {
    for (const [key, handler] of Object.entries(this.boundStartHandlers)) {
      const btn = document.getElementById(`btn-start-${key}`);
      if (btn && handler) btn.removeEventListener('click', handler);
    }
    for (const [key, handler] of Object.entries(this.boundStopHandlers)) {
      const btn = document.getElementById(`btn-stop-${key}`);
      if (btn && handler) btn.removeEventListener('click', handler);
    }
    for (const [key, handler] of Object.entries(this.boundProfileChangeHandlers)) {
      const sel = document.getElementById(`profile-select-${key}`);
      if (sel && handler) sel.removeEventListener('change', handler);
    }
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundProfileChangeHandlers = {};
  }

  // === Start/Stop ===

  async handleStart(slot, runtimeId) {
    if (runtimeId === 'ollama') {
      return this.handleOllamaStart(slot);
    }

    const profileId = this.selectedProfiles[slot]?.[runtimeId];
    const state = this.overrideState[slot]?.[runtimeId];

    if (!profileId) {
      this.showFeedback(slot, runtimeId, 'error', 'No profile selected');
      return;
    }

    const overrides = this.getApiOverrides(slot, runtimeId);
    const hasOverrides = Object.keys(overrides).length > 0;

    if (state?.lastResolved?.agent_down && hasOverrides) {
      this.showFeedback(slot, runtimeId, 'error', 'Agent unavailable - cannot apply overrides');
      return;
    }

    console.log(`[RuntimeLaunchPanel] Starting ${slot}/${runtimeId}:`, profileId, 'overrides:', overrides);

    try {
      this.pendingRuntime[slot] = runtimeId;
      this.runtimeStates[slot][runtimeId] = { state: 'STARTING', profile: profileId };
      this.updateUI();

      await this.heavyClient.load(profileId, hasOverrides ? overrides : null);

      if (state?.lastResolved?.agent_down) {
        this.showFeedback(slot, runtimeId, 'info', 'Started with safe defaults (agent unavailable)');
      } else {
        this.showFeedback(slot, runtimeId, 'info', `Loading ${profileId}...`);
      }

      setTimeout(() => this.pollStatus(), 500);

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Start failed:`, e);
      this.pendingRuntime[slot] = null;
      this.runtimeStates[slot][runtimeId] = { state: 'OFF', profile: null };
      this.updateUI();

      if (e.status === 409) {
        this.showFeedback(slot, runtimeId, 'warning', 'Operation in progress');
      } else {
        this.showFeedback(slot, runtimeId, 'error', `Start failed: ${e.message}`);
      }
    }
  }

  async handleStop(slot, runtimeId) {
    if (runtimeId === 'ollama') {
      return this.handleOllamaStop(slot);
    }

    console.log(`[RuntimeLaunchPanel] Stopping ${slot}/${runtimeId}`);

    try {
      const oldState = this.runtimeStates[slot][runtimeId];
      this.runtimeStates[slot][runtimeId] = { state: 'STOPPING', profile: oldState.profile };
      this.updateUI();

      await this.heavyClient.stop();
      this.showFeedback(slot, runtimeId, 'info', 'Stopping...');
      this.pendingRuntime[slot] = null;

      setTimeout(() => this.pollStatus(), 500);

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Stop failed:`, e);
      this.showFeedback(slot, runtimeId, 'error', `Stop failed: ${e.message}`);
      this.pollStatus();
    }
  }

  // === Ollama Lifecycle ===

  async handleOllamaStart(slot) {
    console.log(`[RuntimeLaunchPanel] Starting Ollama daemon for ${slot} via Agent2`);
    try {
      this.runtimeStates[slot].ollama = { state: 'STARTING', profile: null };
      this.updateUI();
      await this.heavyClient.ollamaStart();
      this.showFeedback(slot, 'ollama', 'info', 'Ollama daemon starting...');
      setTimeout(() => this.pollStatus(), 1000);
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Ollama start failed for ${slot}:`, e);
      this.runtimeStates[slot].ollama = { state: 'OFF', profile: null };
      this.updateUI();
      this.showFeedback(slot, 'ollama', 'error', `Start failed: ${e.message}`);
    }
  }

  async handleOllamaStop(slot) {
    console.log(`[RuntimeLaunchPanel] Stopping Ollama daemon for ${slot} via Agent2`);
    try {
      this.runtimeStates[slot].ollama = { state: 'STOPPING', profile: null };
      this.updateUI();
      await this.heavyClient.ollamaStop();
      this.showFeedback(slot, 'ollama', 'info', 'Ollama daemon stopping...');
      setTimeout(() => this.pollStatus(), 1000);
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Ollama stop failed for ${slot}:`, e);
      this.showFeedback(slot, 'ollama', 'error', `Stop failed: ${e.message}`);
      this.pollStatus();
    }
  }

  showFeedback(slot, runtimeId, type, message) {
    console.log(`[RuntimeLaunchPanel] Feedback (${slot}/${runtimeId}): ${type} - ${message}`);

    const accordion = document.getElementById(`rtl-accordion-${slot}`);
    if (!accordion) return;

    if (!accordion.open) {
      accordion.open = true;
      localStorage.setItem(`gepetto.rtl.${slot}.accordion`, 'open');
    }

    const existing = accordion.querySelector('.runtime-feedback');
    if (existing) existing.remove();

    const feedback = document.createElement('div');
    feedback.className = `runtime-feedback feedback-${type}`;
    feedback.textContent = message;

    const profileSelector = accordion.querySelector('.profile-selector');
    if (profileSelector) {
      profileSelector.insertAdjacentElement('afterend', feedback);
    } else {
      const body = accordion.querySelector('.runtime-card-body');
      if (body) body.prepend(feedback);
      else accordion.appendChild(feedback);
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
    // Ollama — global endpoint today; for n=1 it covers the only slot.
    // BL-036 turns this into a per-slot Agent2 call.
    if (this._clientSlots.length > 0) {
      const { slot_id: slot } = this._clientSlots[0];
      try {
        const ollamaData = await this.heavyClient.ollamaStatus();
        const prevState = this.runtimeStates[slot].ollama?.state;
        if (ollamaData.active) {
          if (prevState !== 'STOPPING') {
            this.runtimeStates[slot].ollama = { state: 'READY', profile: 'daemon' };
            if (prevState !== 'READY' || !this._ollamaModelsLoaded[slot]) {
              this.loadOllamaModels(slot);
            }
          }
        } else {
          if (prevState !== 'STARTING') {
            this.runtimeStates[slot].ollama = { state: 'OFF', profile: null };
            this._ollamaModelsLoaded[slot] = false;
          }
        }
      } catch (e) {
        this.runtimeStates[slot].ollama = { state: 'OFF', profile: null };
      }
    }

    // Heavy (vLLM / TensorRT). Today the /heavy/status endpoint is global.
    // The owning slot is discovered via dto.client_id from the profiles cache.
    try {
      const status = await this.heavyClient.getStatus();
      const state = status.state || 'OFF';
      const profileId = status.active_profile_id || status.profile_id;

      let runtime = null;
      let owningSlot = null;

      if (profileId) {
        const dto = this.profiles.find(p => p.profile_id === profileId);
        runtime = dto?.runtime || null;
        owningSlot = dto?.client_id || null;
      } else if (state !== 'OFF' && state !== 'STOPPED') {
        for (const { slot_id: slot } of this._clientSlots) {
          if (this.pendingRuntime[slot]) {
            owningSlot = slot;
            runtime = this.pendingRuntime[slot];
            break;
          }
        }
      }

      if (owningSlot && runtime) {
        this.runtimeStates[owningSlot][runtime] = {
          state: state,
          profile: profileId || '(loading...)',
          healthChecks: status.health_checks || null,
          last_error: status.last_error || null,
        };

        if (profileId && this.selectedProfiles[owningSlot][runtime] !== profileId) {
          console.log(`[RuntimeLaunchPanel] Syncing dropdown: ${owningSlot}/${runtime} → ${profileId}`);
          this.selectedProfiles[owningSlot][runtime] = profileId;
          const selector = document.getElementById(`profile-select-${owningSlot}-${runtime}`);
          if (selector) selector.value = profileId;
          if (this.overrideState[owningSlot]?.[runtime]) {
            this.executeResolvePreview(owningSlot, runtime);
          }
        }

        const other = runtime === 'tensorrt' ? 'vllm' : (runtime === 'vllm' ? 'tensorrt' : null);
        if (other && this.runtimeStates[owningSlot][other]?.state !== 'OFF') {
          this.runtimeStates[owningSlot][other] = { state: 'OFF', profile: null, healthChecks: null };
        }

        if (state === 'READY' && profileId && (runtime === 'vllm' || runtime === 'tensorrt')) {
          if (this.lastSavedReadyProfile[owningSlot][runtime] !== profileId) {
            const overrides = this.getApiOverrides(owningSlot, runtime);
            localStorage.setItem(
              `gepetto.rtl.${owningSlot}.lastSuccess.${runtime}`,
              JSON.stringify({
                profileId,
                overrides: Object.keys(overrides).length > 0 ? overrides : null,
                timestamp: Date.now(),
              })
            );
            this.lastSavedReadyProfile[owningSlot][runtime] = profileId;
          }
        }
        if (state !== 'READY' && (runtime === 'vllm' || runtime === 'tensorrt')) {
          this.lastSavedReadyProfile[owningSlot][runtime] = null;
        }

        if (['READY', 'ERROR', 'STOPPED', 'OFF'].includes(state)) {
          this.pendingRuntime[owningSlot] = null;
        }
      } else {
        for (const { slot_id: slot } of this._clientSlots) {
          this.runtimeStates[slot].vllm = { state: 'OFF', profile: null, healthChecks: null };
          this.runtimeStates[slot].tensorrt = { state: 'OFF', profile: null, healthChecks: null };
          this.pendingRuntime[slot] = null;
        }
      }
    } catch (e) {
      for (const { slot_id: slot } of this._clientSlots) {
        this.runtimeStates[slot].vllm = { state: 'OFF', profile: null, healthChecks: null };
        this.runtimeStates[slot].tensorrt = { state: 'OFF', profile: null, healthChecks: null };
        this.pendingRuntime[slot] = null;
      }
    }

    // Per-slot+runtime ERROR-state dropdown refresh.
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        const newState = this.runtimeStates[slot][rt]?.state;
        const prevState = this._previousStates[slot][rt];

        if (newState === 'ERROR' && prevState !== 'ERROR') {
          console.log(`[RuntimeLaunchPanel] ERROR transition for ${slot}/${rt}, arming dropdown refresh (3 retries)`);
          this._errorRefreshRetries[slot][rt] = 3;
        }

        if (newState === 'ERROR' && this._errorRefreshRetries[slot][rt] > 0) {
          const overState = this.overrideState[slot]?.[rt];
          if (!overState?.resolving) {
            console.log(`[RuntimeLaunchPanel] Dropdown refresh for ${slot}/${rt} (${this._errorRefreshRetries[slot][rt]} retries left)`);
            try {
              await this.executeResolvePreview(slot, rt);
            } catch (e) {
              console.warn(`[RuntimeLaunchPanel] resolvePreview failed for ${slot}/${rt} (non-fatal):`, e);
            }
            this._errorRefreshRetries[slot][rt]--;
          }
        }

        if (newState !== 'ERROR') {
          this._errorRefreshRetries[slot][rt] = 0;
        }

        this._previousStates[slot][rt] = newState;
      }
    }

    this.updateUI();
  }

  // === UI Updates ===

  updateUI() {
    this.updateLamps();
    this.updateStateDisplay();
    this.updateButtonStates();
    this.updateAccordionTitles();
  }

  updateLamps() {
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = this.selectedRuntime[slot];
      if (!rt) continue;
      const state = this.runtimeStates[slot]?.[rt];
      if (!state) continue;

      const accordion = document.getElementById(`rtl-accordion-${slot}`);
      if (!accordion) continue;

      const lamp = accordion.querySelector('.runtime-lamp');
      const profile = accordion.querySelector('.profile-value');

      if (lamp) lamp.className = `runtime-lamp ${this.getLampClass(state.state)}`;
      if (profile) {
        const profileId = state.profile || 'n/a';
        const dto = profileId !== 'n/a'
          ? this.profiles.find(p => p.profile_id === profileId)
          : null;
        const badge = dto?.worker_capable ? ' \u{1F41D}' : '';
        profile.textContent = profileId + badge;
      }
    }
  }

  updateStateDisplay() {
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = this.selectedRuntime[slot];
      if (!rt) continue;
      const state = this.runtimeStates[slot]?.[rt];
      if (!state) continue;

      const accordion = document.getElementById(`rtl-accordion-${slot}`);
      if (!accordion) continue;

      const text = this.getSmartStateText(state);
      const bodyText = accordion.querySelector('.state-text');
      const inlineText = accordion.querySelector('.state-text-inline');
      if (bodyText) bodyText.textContent = text;
      if (inlineText) inlineText.textContent = text;
    }
  }

  /**
   * Update accordion summary titles. Format:
   *   idle:   "I2 Spark"
   *   active: "I2 Spark · vLLM"
   *
   * The runtime-state lamp at the start of the summary already carries
   * the colour signal; the inline state text reports lifecycle state.
   * The model name lives in the body's Profile dropdown and Active
   * Profile line — we don't repeat it in the title.
   */
  updateAccordionTitles() {
    for (const { slot_id: slot, display_name } of this._clientSlots) {
      const titleEl = document.getElementById(`rtl-title-${slot}`);
      if (!titleEl) continue;

      const prefix = this.toSlotPrefix(slot);
      const baseName = display_name || slot;
      let title = `${prefix} ${baseName}`;

      let activeRt = null;
      for (const rt of RUNTIME_OPTIONS) {
        const s = this.runtimeStates[slot]?.[rt]?.state;
        if (s && !['OFF', 'STOPPED', 'UNKNOWN'].includes(s)) {
          activeRt = rt;
          break;
        }
      }
      if (activeRt) {
        const rtLabel = activeRt === 'vllm' ? 'vLLM'
                      : activeRt === 'tensorrt' ? 'TensorRT'
                      : 'Ollama';
        title = `${prefix} ${baseName} · ${rtLabel}`;
      }
      titleEl.textContent = title;
    }
  }

  /**
   * Compact slot prefix mirroring ChatPanel.toSlotPrefix.
   */
  toSlotPrefix(slotId) {
    if (typeof slotId !== 'string') return '?';
    const m = slotId.match(/^(internal|external)_(\d+)$/);
    if (!m) return slotId;
    const head = m[1] === 'internal' ? 'I' : 'E';
    return `${head}${m[2]}`;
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

  /**
   * Single-active-per-client UI rule. Within one slot, when any runtime is
   * busy, sibling Start buttons and the runtime selector are locked.
   * Cross-slot lanes are independent.
   */
  updateButtonStates() {
    for (const { slot_id: slot } of this._clientSlots) {
      const slotStates = this.runtimeStates[slot] || {};
      const slotActive = Object.values(slotStates).some(
        s => ['READY', 'STARTING', 'CHECKING', 'WARMING'].includes(s?.state)
      );

      const runtimeSel = document.getElementById(`runtime-select-${slot}`);
      if (runtimeSel) runtimeSel.disabled = slotActive;

      for (const rt of RUNTIME_OPTIONS) {
        const state = slotStates[rt]?.state || 'UNKNOWN';
        const thisActive = ['READY', 'STARTING', 'CHECKING', 'WARMING'].includes(state);
        const otherActive = slotActive && !thisActive;

        const startBtn = document.getElementById(`btn-start-${slot}-${rt}`);
        if (startBtn) {
          startBtn.disabled = thisActive || state === 'UNKNOWN' || otherActive;
        }

        const stopBtn = document.getElementById(`btn-stop-${slot}-${rt}`);
        if (stopBtn) {
          stopBtn.disabled = ['OFF', 'STOPPED', 'STOPPING', 'UNKNOWN'].includes(state);
        }

        const profileSel = document.getElementById(`profile-select-${slot}-${rt}`);
        if (profileSel) {
          if (rt === 'ollama') {
            profileSel.disabled = false;
          } else {
            profileSel.disabled = !['OFF', 'STOPPED', 'ERROR'].includes(state);
          }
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
    for (const { slot_id: slot } of this._clientSlots) {
      const accordion = document.getElementById(`rtl-accordion-${slot}`);
      if (accordion) {
        const handler = () => {
          localStorage.setItem(`gepetto.rtl.${slot}.accordion`, accordion.open ? 'open' : 'closed');
        };
        accordion.addEventListener('toggle', handler);
        this.boundCollapseHandlers[`card-${slot}`] = { el: accordion, handler };
      }

      const rt = this.selectedRuntime[slot];
      if (!rt) continue;

      const paramGroup = document.getElementById(`param-group-${slot}-${rt}`);
      if (paramGroup) {
        const pgHandler = () => {
          localStorage.setItem(`gepetto.rtl.${slot}.paramgroup.${rt}`, paramGroup.open ? 'open' : 'closed');
        };
        paramGroup.addEventListener('toggle', pgHandler);
        this.boundCollapseHandlers[`pg-${slot}-${rt}`] = { el: paramGroup, handler: pgHandler };
      }

      const effectiveLaunch = document.getElementById(`effective-launch-${slot}-${rt}`);
      if (effectiveLaunch) {
        const elHandler = () => {
          localStorage.setItem(`gepetto.rtl.${slot}.effectivelaunch.${rt}`, effectiveLaunch.open ? 'open' : 'closed');
        };
        effectiveLaunch.addEventListener('toggle', elHandler);
        this.boundCollapseHandlers[`el-${slot}-${rt}`] = { el: effectiveLaunch, handler: elHandler };
      }
    }
  }

  removeCollapseHandlers() {
    for (const [, entry] of Object.entries(this.boundCollapseHandlers || {})) {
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

  // === Panel-API (Per-Slot) ===
  // Public interface for ChatView coupling. All methods take a verbatim
  // slot id argument. Calling without a slot id returns null/false.

  /**
   * Which runtime is currently READY for the given slot?
   * @param {string} slotId
   * @returns {"ollama"|"vllm"|"tensorrt"|null}
   */
  getActiveRuntime(slotId) {
    if (!slotId || !this.runtimeStates[slotId]) return null;
    for (const rt of RUNTIME_OPTIONS) {
      if (this.runtimeStates[slotId][rt]?.state === 'READY') return rt;
    }
    return null;
  }

  /**
   * Canonical model_id of the active runtime's selected profile in the slot.
   * @param {string} slotId
   * @returns {string|null}
   */
  getActiveModelId(slotId) {
    const rt = this.getActiveRuntime(slotId);
    if (!rt) return null;
    if (rt === 'ollama') return this.selectedProfiles[slotId]?.ollama || null;
    const profileId = this.selectedProfiles[slotId]?.[rt]
                   || this.runtimeStates[slotId][rt]?.profile;
    if (!profileId) return null;
    const dto = this.profiles.find(p => p.profile_id === profileId);
    return dto?.model_id || profileId;
  }

  /**
   * Is any runtime ready for chat in the given slot?
   * @param {string} slotId
   * @returns {boolean}
   */
  isReady(slotId) {
    return this.getActiveRuntime(slotId) !== null;
  }
}

// Mix in renderer and override methods
Object.assign(RuntimeLaunchPanel.prototype, RuntimeLaunchRenderer);
Object.assign(RuntimeLaunchPanel.prototype, RuntimeLaunchOverrides);
