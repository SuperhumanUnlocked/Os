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
Summary: "Per-client accordion orchestrator for RuntimeLaunch. Pure consumer of the ServiceHub RuntimeStatusStore (BL-073 AP-1b): renders from snapshots, subscribes/unsubscribes, store-driven selector lock + D4 states. Owns no status polling and no localStorage."
DocID: "a1b2c3d4e5f6789001020304050607a1"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.RuntimeStatusStore"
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
// The panel is a PURE CONSUMER of the RuntimeStatusStore:
//   * runtime STATUS comes from store snapshots (getRuntimeState / getActiveHeavy
//     / getOllama), never from a panel-owned poll loop (deleted).
//   * the effective runtime per slot is store.getEffectiveRuntime(slot); an
//     explicit operator pick is store.setManualRuntime(slot, rt).
//   * the selector lock is store.isSelectorLocked(slot) (congruent with the
//     legacy {READY,STARTING,CHECKING,WARMING} condition, widened by the store
//     to also lock on RECOVERY_RUNNING / UNKNOWN_RUNNING_PROFILE).
//   * ALL runtime-launch localStorage lives behind the store's preference API.
//   * recovery/stale states (UNKNOWN_RUNNING_PROFILE / UNKNOWN_STATUS_STALE /
//     RECOVERY_RUNNING / OFF) replace the old silent force-OFF branch.
// activate() = render + subscribe; deactivate() = unsubscribe (pairing is
// mandatory — a leaked subscription breeds a renderer per tab switch).
//
// Split structure (loaded via <script> tags, global scope):
//   runtime-launch-renderer.js  → RuntimeLaunchRenderer (render methods)
//   runtime-launch-overrides.js → RuntimeLaunchOverrides (override/resolve logic)
//   runtime-launch-panel.js     → RuntimeLaunchPanel class (this file, loaded last)

// Module-level constant: the runtimes a client can run. A later change will
// replace this with a DTO-driven list per slot.
const RUNTIME_OPTIONS = ['vllm', 'tensorrt', 'ollama'];

class RuntimeLaunchPanel {
  constructor() {
    this.id = 'runtime-launch';
    this.title = 'RuntimeLaunch';

    this.specs = null;
    // Heavy RuntimeProfileDTO[] mirrored from the store (mapped to add id/display
    // for the renderer). Kept as a property for the ChatView coupling.
    this.profiles = [];

    // Slot list, populated in activate() via _loadClientSlots().
    // Each entry: { slot_id, display_name }.
    this._clientSlots = [];

    // UI selection state (persisted THROUGH the store's preference API).
    this.selectedProfiles = {};      // { [slot]: { vllm, tensorrt, ollama } }
    this.overrideState = {};         // { [slot]: { vllm, tensorrt } }
    this.lastSavedReadyProfile = {}; // { [slot]: { vllm, tensorrt } } dedup guard
    this._reconcileDismissed = {};   // { [slot]: bool } "Running instance restored"

    // The single backend-fed snapshot store (resolved from the hub).
    this.store = null;
    this._unsubscribe = null;

    this.resolveDebounceTimer = null;

    this.heavyClient = new HeavyClient();
    this.routerClient = new RouterClient();
    // RuntimeClient is the profile-data source (RuntimeProfileDTO via
    // /router/api/profiles), used here only by the overrides PUT path.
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

  /** Resolve the hub-owned RuntimeStatusStore (robust to activate ordering and
   *  to ChatView calling Panel-API methods before this panel activates). */
  _getStore() {
    return this.store
      || (window.serviceHub && window.serviceHub.runtimeStatusStore)
      || window.runtimeStatusStore
      || null;
  }

  async activate() {
    console.log('[RuntimeLaunchPanel] Activated');
    this.store = this._getStore();
    await this._loadClientSlots();
    this._ensureSlotState();
    await this.loadSpecs();
    // Hydrate the profile mirror from the store (was the panel hydrate helper,
    // retired — the store is the single source of profile truth).
    if (this.store) {
      await this.store.ensureProfiles();
      this.profiles = this._mapProfiles(this.store.getProfiles());
    }
    this.restorePersistedState();
    this._initProfileSelections();
    this.renderContent();
    this.attachTooltipHandlers();
    this.attachButtonHandlers();
    this.attachRuntimeSelectHandlers();
    this.attachCollapseHandlers();
    this.attachOverrideHandlers();

    // Pure consumer: react to store snapshots. Paired unsubscribe in deactivate.
    if (this.store) {
      this._unsubscribe = this.store.subscribe(() => this._onSnapshot());
      this.store.pokePoll();   // freshen the snapshot immediately on open
    }
    this.updateUI();           // initial paint from the current snapshot

    // Initial preview for any slot whose effective runtime is vllm/tensorrt and
    // a profile is already chosen.
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = this.store ? this.store.getEffectiveRuntime(slot) : 'vllm';
      if ((rt === 'vllm' || rt === 'tensorrt') && this.selectedProfiles[slot]?.[rt]) {
        this.executeResolvePreview(slot, rt);
      }
    }
  }

  deactivate() {
    console.log('[RuntimeLaunchPanel] Deactivated');
    // Pairing is mandatory — a leaked subscription breeds a renderer per switch.
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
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

  // === Store subscription ===

  /** Snapshot callback: mirror profiles, sync selections, persist lastSuccess,
   *  repaint. Called on every store notify (poll, hydrate, manual pick). */
  _onSnapshot() {
    const store = this._getStore();
    if (!store) return;
    // Full reflection: the store is the single source of profile truth.
    // A PUT patches the store via patchProfile(), so unconditional mirroring can
    // no longer revert an edit — the count-delta guard is gone.
    this.profiles = this._mapProfiles(store.getProfiles());
    this._syncSelectionsFromSnapshot();
    this._persistLastSuccessFromSnapshot();
    this.updateUI();
  }

  _mapProfiles(dtos) {
    return (dtos || []).map(dto => ({
      ...dto,
      id: dto.profile_id,
      display: dto.model_display_name || dto.profile_id,
    }));
  }

  /** Dropdown sync: when a heavy runtime is attributed-running with a profile
   *  differing from the selected one, adopt it (replacement for the old
   *  pollStatus dropdown-sync). */
  _syncSelectionsFromSnapshot() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (!profileId || profileId === '(loading...)') continue;
        if (!['READY', 'STARTING', 'CHECKING', 'WARMING'].includes(rs.state)) continue;
        if (this.selectedProfiles[slot][rt] !== profileId) {
          console.log(`[RuntimeLaunchPanel] Syncing dropdown: ${slot}/${rt} -> ${profileId}`);
          this.selectedProfiles[slot][rt] = profileId;
          const selector = document.getElementById(`profile-select-${slot}-${rt}`);
          if (selector) selector.value = profileId;
          if (this.overrideState[slot]?.[rt]) {
            this.executeResolvePreview(slot, rt);
          }
        }
      }
    }
  }

  /** Persist lastSuccess on a READY heavy runtime (replacement for the old
   *  pollStatus persistence), deduped via lastSavedReadyProfile. */
  _persistLastSuccessFromSnapshot() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (rs.state === 'READY' && profileId && profileId !== '(loading...)') {
          if (this.lastSavedReadyProfile[slot][rt] !== profileId) {
            const overrides = this.getApiOverrides(slot, rt);
            store.setLastSuccess(slot, rt, {
              profileId,
              overrides: Object.keys(overrides).length > 0 ? overrides : null,
              timestamp: Date.now(),
            });
            this.lastSavedReadyProfile[slot][rt] = profileId;
          }
        } else if (rs.state !== 'READY') {
          this.lastSavedReadyProfile[slot][rt] = null;
        }
      }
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
   * Lazy-initialise the per-slot UI-selection buckets (status buckets live in
   * the store now). Idempotent.
   */
  _ensureSlotState() {
    for (const { slot_id: slot } of this._clientSlots) {
      if (!this.selectedProfiles[slot]) {
        this.selectedProfiles[slot] = { vllm: null, tensorrt: null, ollama: null };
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
      if (!this.lastSavedReadyProfile[slot]) {
        this.lastSavedReadyProfile[slot] = { vllm: null, tensorrt: null };
      }
    }
  }

  // === Persisted State (through the store preference API) ===

  restorePersistedState() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      const savedOllama = store.getSelectedProfile(slot, 'ollama');
      if (savedOllama) this.selectedProfiles[slot].ollama = savedOllama;

      for (const rt of ['vllm', 'tensorrt']) {
        const savedProfile = store.getSelectedProfile(slot, rt);
        if (savedProfile) this.selectedProfiles[slot][rt] = savedProfile;

        // getOverrides returns parsed-or-null and self-clears a corrupt entry,
        // subsuming the old inline JSON.parse try/catch.
        const parsed = store.getOverrides(slot, rt);
        if (parsed) {
          const state = this.overrideState[slot][rt];
          const keys = ['kv_cache_budget', 'kv_cache_dtype', 'max_context', 'worker_context'];
          for (const k of keys) {
            if (parsed[k] !== undefined && k in state) state[k] = parsed[k];
          }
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
   * Default the selected profile per slot+runtime when none is persisted:
   * lastSuccess (heavy) first, else the first available profile. Ollama defaults
   * to the first installed model from the store's Ollama lane.
   */
  _initProfileSelections() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        const rtProfiles = (this.profiles || []).filter(
          p => p.runtime === rt && p.client_id === slot
        );
        if (rtProfiles.length === 0) continue;
        const ids = rtProfiles.map(p => p.profile_id || p.id);

        if (this.selectedProfiles[slot][rt] && ids.includes(this.selectedProfiles[slot][rt])) continue;

        const ls = store.getLastSuccess(slot, rt);
        if (ls && ls.profileId && ids.includes(ls.profileId)) {
          this.selectedProfiles[slot][rt] = ls.profileId;
          if (!store.getOverrides(slot, rt) && ls.overrides) {
            const state = this.overrideState[slot][rt];
            Object.entries(ls.overrides).forEach(([k, v]) => {
              if (state && k in state) state[k] = v;
            });
          }
          continue;
        }

        this.selectedProfiles[slot][rt] = ids[0];
      }

      const models = store.getOllama().models || [];
      if (!this.selectedProfiles[slot].ollama && models.length > 0) {
        this.selectedProfiles[slot].ollama = models[0].id || models[0].display;
      }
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
    // The store is the sole writer of the runtime preference.
    const store = this._getStore();
    if (store) store.setManualRuntime(slot, runtime);

    // Re-render and re-attach all DOM-coupled handlers (runtime body swaps).
    this.removeButtonHandlers();
    this.removeRuntimeSelectHandlers();
    this.removeCollapseHandlers();
    this.removeOverrideHandlers();
    this.renderContent();
    this.attachButtonHandlers();
    this.attachRuntimeSelectHandlers();
    this.attachCollapseHandlers();
    this.attachOverrideHandlers();
    this.updateUI();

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
  // Handlers call the Heavy/Ollama clients exactly as before, then poke the
  // store for an immediate status refresh — no optimistic local state writes
  // (the store is the single source of runtime status).

  /**
   * Transient "request in progress" affordance on the pressed button (F-C).
   * NOT a status write — the store stays authoritative; the next
   * updateButtonStates repaint (snapshot-driven) reconciles it from store truth.
   */
  _markButtonBusy(btnId) {
    const btn = document.getElementById(btnId);
    if (btn) {
      btn.disabled = true;
      btn.textContent = '…';
    }
  }

  async handleStart(slot, runtimeId) {
    if (runtimeId === 'ollama') {
      return this.handleOllamaStart(slot);
    }

    const store = this._getStore();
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

    this._markButtonBusy(`btn-start-${slot}-${runtimeId}`);
    try {
      await this.heavyClient.load(profileId, hasOverrides ? overrides : null);

      if (state?.lastResolved?.agent_down) {
        this.showFeedback(slot, runtimeId, 'info', 'Started with safe defaults (agent unavailable)');
      } else {
        this.showFeedback(slot, runtimeId, 'info', `Loading ${profileId}...`);
      }

      if (store) store.pokePoll();

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Start failed:`, e);
      if (e.status === 409) {
        this.showFeedback(slot, runtimeId, 'warning', 'Operation in progress');
      } else {
        this.showFeedback(slot, runtimeId, 'error', `Start failed: ${e.message}`);
      }
      if (store) store.pokePoll();
    }
  }

  async handleStop(slot, runtimeId) {
    if (runtimeId === 'ollama') {
      return this.handleOllamaStop(slot);
    }

    const store = this._getStore();
    console.log(`[RuntimeLaunchPanel] Stopping ${slot}/${runtimeId}`);

    this._markButtonBusy(`btn-stop-${slot}-${runtimeId}`);
    try {
      // POST /api/heavy/stop takes no id — stops the singleton heavy runtime.
      // This is also the Recovery-stop path for UNKNOWN_RUNNING_PROFILE.
      await this.heavyClient.stop();
      this.showFeedback(slot, runtimeId, 'info', 'Stopping...');
      if (store) store.pokePoll();

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Stop failed:`, e);
      this.showFeedback(slot, runtimeId, 'error', `Stop failed: ${e.message}`);
      if (store) store.pokePoll();
    }
  }

  // === Ollama Lifecycle ===

  async handleOllamaStart(slot) {
    const store = this._getStore();
    console.log(`[RuntimeLaunchPanel] Starting Ollama daemon for ${slot} via Agent2`);
    this._markButtonBusy(`btn-start-${slot}-ollama`);
    try {
      await this.heavyClient.ollamaStart();
      this.showFeedback(slot, 'ollama', 'info', 'Ollama daemon starting...');
      if (store) store.pokePoll();
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Ollama start failed for ${slot}:`, e);
      this.showFeedback(slot, 'ollama', 'error', `Start failed: ${e.message}`);
      if (store) store.pokePoll();
    }
  }

  async handleOllamaStop(slot) {
    const store = this._getStore();
    console.log(`[RuntimeLaunchPanel] Stopping Ollama daemon for ${slot} via Agent2`);
    this._markButtonBusy(`btn-stop-${slot}-ollama`);
    try {
      await this.heavyClient.ollamaStop();
      this.showFeedback(slot, 'ollama', 'info', 'Ollama daemon stopping...');
      if (store) store.pokePoll();
    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Ollama stop failed for ${slot}:`, e);
      this.showFeedback(slot, 'ollama', 'error', `Stop failed: ${e.message}`);
      if (store) store.pokePoll();
    }
  }

  showFeedback(slot, runtimeId, type, message) {
    console.log(`[RuntimeLaunchPanel] Feedback (${slot}/${runtimeId}): ${type} - ${message}`);

    const accordion = document.getElementById(`rtl-accordion-${slot}`);
    if (!accordion) return;

    if (!accordion.open) {
      accordion.open = true;
      const store = this._getStore();
      if (store) store.setAccordionOpen(slot, true);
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

  // === UI Updates ===

  updateUI() {
    this.updateLamps();
    this.updateStateDisplay();
    this.updateButtonStates();
    this.updateAccordionTitles();
    this.updateCardNotices();
    this.updateOllamaDropdown();
  }

  /**
   * Sync the Ollama model <select> from the store snapshot. renderContent
   * builds the options only at activate/runtime-switch; the model list arrives
   * asynchronously on the daemon active-edge and clears on stop, so
   * the dropdown must be refreshed on every repaint. Called from updateUI (runs
   * on the initial paint AND every snapshot), guarded by a signature so it never
   * flickers or clobbers an unchanged select. The select exists only when Ollama
   * is the shown runtime, so this no-ops otherwise.
   *
   * Placeholders reproduce the prior behavior verbatim:
   *   daemon down            -> "Ollama stopped" (was retired loadOllamaModels)
   *   daemon up, zero models -> "No models installed" (renderer empty-branch)
   * Selection restore: keep the remembered model if it reappears, else first.
   */
  updateOllamaDropdown() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      const select = document.getElementById(`profile-select-${slot}-ollama`);
      if (!select) continue;   // Ollama not the shown runtime — nothing to sync.

      const ollama = store.getOllama();
      let html;
      let disabled;
      let value = '';

      if (!ollama.active) {
        html = '<option value="">Ollama stopped</option>';
        disabled = true;
      } else {
        const models = ollama.models || [];
        if (models.length === 0) {
          html = '<option value="">No models installed</option>';
          disabled = true;
        } else {
          const ids = models.map(m => m.id || m.display);
          const remembered = this.selectedProfiles[slot]?.ollama
            || store.getSelectedProfile(slot, 'ollama');
          const chosen = (remembered && ids.includes(remembered)) ? remembered : ids[0];
          this.selectedProfiles[slot].ollama = chosen;
          value = chosen;
          disabled = false;
          html = models.map(m => {
            const id = m.id || m.display;
            const labelText = m.display || m.id;
            const sel = id === chosen ? 'selected' : '';
            return `<option value="${id}" ${sel}>${this.escapeHtml(labelText)}</option>`;
          }).join('');
        }
      }

      // Only rewrite on a real change — avoids flicker and never clobbers an
      // unchanged (possibly open) select.
      const signature = `${disabled ? 'd' : 'e'}|${value}|${html}`;
      if (select.dataset.ollamaSig !== signature) {
        select.innerHTML = html;
        select.disabled = disabled;
        if (value) select.value = value;
        select.dataset.ollamaSig = signature;
      }
    }
  }

  updateLamps() {
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = store.getEffectiveRuntime(slot);
      if (!rt) continue;
      const state = store.getRuntimeState(slot, rt);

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
    const store = this._getStore();
    if (!store) return;
    for (const { slot_id: slot } of this._clientSlots) {
      const rt = store.getEffectiveRuntime(slot);
      if (!rt) continue;
      const state = store.getRuntimeState(slot, rt);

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
   * UNKNOWN_RUNNING_PROFILE is deliberately NOT surfaced as a specific runtime
   * in the title (the runtime is unattributable by definition).
   */
  updateAccordionTitles() {
    const store = this._getStore();
    for (const { slot_id: slot, display_name } of this._clientSlots) {
      const titleEl = document.getElementById(`rtl-title-${slot}`);
      if (!titleEl) continue;

      const prefix = this.toSlotPrefix(slot);
      const baseName = display_name || slot;
      let title = `${prefix} ${baseName}`;

      let activeRt = null;
      for (const rt of RUNTIME_OPTIONS) {
        const s = store ? store.getRuntimeState(slot, rt).state : 'OFF';
        if (s && !['OFF', 'STOPPED', 'UNKNOWN', 'UNKNOWN_RUNNING_PROFILE'].includes(s)) {
          activeRt = rt;
          break;
        }
      }
      if (activeRt) {
        title = `${prefix} ${baseName} · ${this._rtLabel(activeRt)}`;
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

  _rtLabel(rt) {
    return rt === 'vllm' ? 'vLLM' : rt === 'tensorrt' ? 'TensorRT' : 'Ollama';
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
      case 'RECOVERY_RUNNING': return 'Recovered (registry)';
      case 'UNKNOWN_RUNNING_PROFILE': return 'Running (profile unresolved)';
      case 'UNKNOWN': return 'Checking...';
      case 'ERROR': return state.last_error
        ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
        : 'Error';
      default: return state.state || 'Unknown';
    }
  }

  /**
   * Single-active-per-client UI rule + recovery/stale states. Selector lock and per-runtime
   * running indication come from the store (isSelectorLocked / getRuntimeState).
   * Recovery/stale overrides sit on top of the legacy button conditions:
   *   UNKNOWN_STATUS_STALE    → Start+Stop disabled
   *   UNKNOWN_RUNNING_PROFILE → Start disabled, Stop enabled "Recovery stop"
   *   RECOVERY_RUNNING        → Stop enabled
   *   OFF                     → Start enabled, Stop disabled
   */
  updateButtonStates() {
    const store = this._getStore();
    if (!store) return;
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';

    for (const { slot_id: slot } of this._clientSlots) {
      const locked = store.isSelectorLocked(slot);
      const runtimeSel = document.getElementById(`runtime-select-${slot}`);
      if (runtimeSel) runtimeSel.disabled = locked;

      for (const rt of RUNTIME_OPTIONS) {
        const state = store.getRuntimeState(slot, rt).state;
        const thisActive = [
          'READY', 'STARTING', 'CHECKING', 'WARMING',
          'RECOVERY_RUNNING', 'UNKNOWN_RUNNING_PROFILE',
        ].includes(state);
        const otherActive = locked && !thisActive;

        // Legacy base conditions (congruent with the pre-store panel).
        let startDisabled = thisActive || state === 'UNKNOWN' || otherActive;
        let stopDisabled = ['OFF', 'STOPPED', 'STOPPING', 'UNKNOWN'].includes(state);
        let stopLabel = 'Stop';

        // Recovery/stale overrides.
        if (stale) {
          startDisabled = true;
          stopDisabled = true;
        } else if (state === 'UNKNOWN_RUNNING_PROFILE') {
          startDisabled = true;
          stopDisabled = false;
          stopLabel = 'Recovery stop';
        } else if (state === 'RECOVERY_RUNNING') {
          stopDisabled = false;
        }

        const startBtn = document.getElementById(`btn-start-${slot}-${rt}`);
        if (startBtn) {
          startBtn.disabled = startDisabled;
          startBtn.textContent = 'Start';   // reconcile from truth; clears the F-C press affordance
        }

        const stopBtn = document.getElementById(`btn-stop-${slot}-${rt}`);
        if (stopBtn) {
          stopBtn.disabled = stopDisabled;
          stopBtn.textContent = stopLabel;   // already reconciled each repaint (clears '…')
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

  /**
   * Inline per-card notices: recovery/stale conditions + reconcile UX. Priority:
   * stale > unattributable-running > recovered-from-registry > reconcile-restored
   * > "other runtime still running" hint.
   */
  updateCardNotices() {
    const store = this._getStore();
    if (!store) return;
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';

    for (const { slot_id: slot } of this._clientSlots) {
      const card = document.querySelector(`.runtime-card[data-slot="${slot}"]`);
      if (!card) continue;

      const effRt = store.getEffectiveRuntime(slot);
      const effState = store.getRuntimeState(slot, effRt).state;

      card.classList.toggle('recovery-unknown', effState === 'UNKNOWN_RUNNING_PROFILE');

      let html = '';
      let dismissable = false;

      if (stale) {
        html = '⚠️ Runtime status unavailable (stale) — controls disabled until it recovers.';
      } else if (effState === 'UNKNOWN_RUNNING_PROFILE') {
        html = '⚠️ A runtime is running but its profile is unresolved. Use <strong>Recovery stop</strong>.';
      } else if (effState === 'RECOVERY_RUNNING') {
        html = 'ℹ️ Recovered from registry — runtime may be orphaned.';
      } else {
        const pref = store.getPreference(slot);
        if (pref && pref !== effRt && store.isRunning(slot, effRt) && !this._reconcileDismissed[slot]) {
          html = '✅ Running instance restored.';
          dismissable = true;
        } else {
          const otherRunning = RUNTIME_OPTIONS.find(rt => rt !== effRt && store.isRunning(slot, rt));
          if (otherRunning) {
            html = `ℹ️ ${this._rtLabel(otherRunning)} is still running — select it to stop.`;
          }
        }
      }

      this._renderCardNotice(card, slot, html, dismissable);
    }
  }

  _renderCardNotice(card, slot, html, dismissable) {
    let notice = card.querySelector('.rtl-card-notice');
    if (!html) {
      if (notice) notice.remove();
      return;
    }
    if (!notice) {
      notice = document.createElement('div');
      notice.className = 'rtl-card-notice';
      card.insertBefore(notice, card.firstChild);
    }
    notice.innerHTML = dismissable
      ? `<span>${html}</span> <button type="button" class="rtl-notice-dismiss" aria-label="Dismiss">×</button>`
      : `<span>${html}</span>`;
    if (dismissable) {
      const btn = notice.querySelector('.rtl-notice-dismiss');
      if (btn) {
        btn.onclick = () => {
          this._reconcileDismissed[slot] = true;
          notice.remove();
        };
      }
    }
  }

  getLampClass(state) {
    switch (state) {
      case 'READY': return 'lamp-ready';
      case 'RECOVERY_RUNNING': return 'lamp-ready';
      case 'STARTING':
      case 'CHECKING':
      case 'WARMING': return 'lamp-starting';
      case 'STOPPING': return 'lamp-stopping';
      case 'ERROR': return 'lamp-error';
      case 'UNKNOWN_RUNNING_PROFILE': return 'lamp-error';
      case 'UNKNOWN': return 'lamp-unknown';
      default: return 'lamp-off';
    }
  }

  // === Collapse Handlers ===

  attachCollapseHandlers() {
    const store = this._getStore();
    for (const { slot_id: slot } of this._clientSlots) {
      const accordion = document.getElementById(`rtl-accordion-${slot}`);
      if (accordion) {
        const handler = () => {
          if (store) store.setAccordionOpen(slot, accordion.open);
        };
        accordion.addEventListener('toggle', handler);
        this.boundCollapseHandlers[`card-${slot}`] = { el: accordion, handler };
      }

      const rt = store ? store.getEffectiveRuntime(slot) : null;
      if (!rt) continue;

      const paramGroup = document.getElementById(`param-group-${slot}-${rt}`);
      if (paramGroup) {
        const pgHandler = () => {
          if (store) store.setParamGroupOpen(slot, rt, paramGroup.open);
        };
        paramGroup.addEventListener('toggle', pgHandler);
        this.boundCollapseHandlers[`pg-${slot}-${rt}`] = { el: paramGroup, handler: pgHandler };
      }

      const effectiveLaunch = document.getElementById(`effective-launch-${slot}-${rt}`);
      if (effectiveLaunch) {
        const elHandler = () => {
          if (store) store.setEffectiveLaunchOpen(slot, rt, effectiveLaunch.open);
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
  // slot id argument. Status reads route through the store.

  /**
   * Which runtime is currently READY for the given slot?
   * @param {string} slotId
   * @returns {"ollama"|"vllm"|"tensorrt"|null}
   */
  getActiveRuntime(slotId) {
    const store = this._getStore();
    if (!slotId || !store) return null;
    for (const rt of RUNTIME_OPTIONS) {
      if (store.getRuntimeState(slotId, rt).state === 'READY') return rt;
    }
    return null;
  }

  /**
   * Canonical model_id of the active runtime's selected profile in the slot.
   * @param {string} slotId
   * @returns {string|null}
   */
  getActiveModelId(slotId) {
    const store = this._getStore();
    const rt = this.getActiveRuntime(slotId);
    if (!rt) return null;
    if (rt === 'ollama') {
      return this.selectedProfiles[slotId]?.ollama
        || (store && store.getSelectedProfile(slotId, 'ollama'))
        || null;
    }
    const profileId = this.selectedProfiles[slotId]?.[rt]
      || (store && store.getSelectedProfile(slotId, rt))
      || (store && store.getRuntimeState(slotId, rt).profile);
    if (!profileId) return null;
    const dto = (this.profiles || []).find(p => p.profile_id === profileId);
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
