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
// - Ollama = zero-tuning; vLLM/TRT expose only kv_cache_budget as an optional
//   remembered PROCESS_START override.
// - Device Agent preview supplies and validates kv_cache_budget semantics.
//
// The panel is a PURE CONSUMER of the RuntimeStatusStore:
//   * runtime STATUS comes from store snapshots (getRuntimeState / getActiveHeavy
//     / getOllama), never from a panel-owned poll loop (deleted).
//   * the effective runtime per slot is store.getEffectiveRuntime(slot); an
//     explicit operator pick is store.setManualRuntime(slot, rt).
//   * the selector lock is store.isSelectorLocked(slot) (congruent with the
//     legacy {READY,STARTING,CHECKING,WARMING} condition, widened by the store
//     to also lock on the store's attribution sentinels).
//   * ALL runtime-launch localStorage lives behind the store's preference API.
//   * recovery/stale states (UNKNOWN_RUNNING_PROFILE / UNKNOWN_STATUS_STALE /
//     re-acquired / OFF) replace the old silent force-OFF branch.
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
    // AccessClient is consumed for the slot list.
    this.accessClient = new AccessClient();
    // BL-152 AP-4 WO-4c: the client-bundle redeploy transport. The store owns
    // its own RuntimeClient for the read lanes; this one is the panel's, for
    // the one control action it issues directly.
    this.runtimeClient = new RuntimeClient();

    this.boundHandleTooltip = null;
    this.boundHideTooltip = null;
    // Composite key `${slot}-${runtime}` for all per-slot-per-runtime handlers.
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundRefreshHandlers = {};
    // Keyed by SLOT, not by `${slot}-${runtime}`: the bundle is the client's.
    this.boundRedeployHandlers = {};
    this.boundProfileChangeHandlers = {};
    this.boundLowLevelHandlers = {};

    // Controls with a request in flight ('start' | 'stop' | 'refresh' |
    // 'redeploy'). Purely
    // a transport affordance: the gating helper turns these into a temporary
    // refusal, and the next snapshot-driven repaint clears them. It can never
    // enable a control the backend refused.
    this._busyControls = new Set();
    // Composite key `${slot}` for runtime-selector dropdowns.
    this.boundRuntimeSelectHandlers = {};
    // Composite keys: `card-${slot}`, `pg-${slot}-${runtime}`.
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
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of ['vllm', 'tensorrt']) {
        this.sanitizeOverrideForProfileCeiling(slot, rt);
      }
    }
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
    // Full reflection: the store is the single source of read-only profile truth.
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
            store.setLastSuccess(slot, rt, {
              profileId,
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
            lastResolved: null,
            resolving: false,
          },
          tensorrt: {
            kv_cache_budget: null,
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
          if (parsed.kv_cache_budget !== undefined) {
            state.kv_cache_budget = parsed.kv_cache_budget;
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
      this.specs = { version: 'error', runtimes: [] };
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

        const refreshBtn = document.getElementById(`btn-refresh-${slot}-${rt}`);
        if (refreshBtn) {
          this.boundRefreshHandlers[key] = (e) => {
            e.preventDefault(); e.stopPropagation(); this.handleRefresh(slot, rt);
          };
          refreshBtn.addEventListener('click', this.boundRefreshHandlers[key]);
        }

        const selector = document.getElementById(`profile-select-${slot}-${rt}`);
        if (selector) {
          this.boundProfileChangeHandlers[key] = (e) => this.handleProfileChange(slot, rt, e);
          selector.addEventListener('change', this.boundProfileChangeHandlers[key]);
        }
      }

      // Client-scoped, so bound once per slot rather than per runtime — the
      // bundle is the client's and there is only ever one such button in the
      // accordion, whichever runtime is selected.
      const redeployBtn = document.getElementById(`btn-redeploy-${slot}`);
      if (redeployBtn) {
        this.boundRedeployHandlers[slot] = (e) => {
          e.preventDefault(); e.stopPropagation(); this.handleRedeploy(slot);
        };
        redeployBtn.addEventListener('click', this.boundRedeployHandlers[slot]);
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
    for (const [key, handler] of Object.entries(this.boundRefreshHandlers)) {
      const btn = document.getElementById(`btn-refresh-${key}`);
      if (btn && handler) btn.removeEventListener('click', handler);
    }
    for (const [key, handler] of Object.entries(this.boundProfileChangeHandlers)) {
      const sel = document.getElementById(`profile-select-${key}`);
      if (sel && handler) sel.removeEventListener('change', handler);
    }
    for (const [slot, handler] of Object.entries(this.boundRedeployHandlers)) {
      const btn = document.getElementById(`btn-redeploy-${slot}`);
      if (btn && handler) btn.removeEventListener('click', handler);
    }
    this.boundStartHandlers = {};
    this.boundStopHandlers = {};
    this.boundRefreshHandlers = {};
    this.boundRedeployHandlers = {};
    this.boundProfileChangeHandlers = {};
  }

  // === Start/Stop/Refresh ===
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

  /**
   * Mark a control in flight and repaint through the gating helper, so the
   * in-flight refusal and the backend's refusals are applied by one code path.
   */
  _beginControl(name, btnId) {
    this._busyControls.add(name);
    this._markButtonBusy(btnId);
  }

  /** Release the in-flight latch; the next repaint reconciles from truth. */
  _endControl(name) {
    this._busyControls.delete(name);
  }

  /**
   * Operator-facing text for a failed command.
   *
   * The server's `detail` IS the message (BL-143 AP-3): the START gate's
   * refusal, the stop that resolved no target, the refresh that raced another
   * operation. A 409 is a refusal with a reason, not an anonymous conflict, so
   * it is shown as such rather than replaced with a fixed literal.
   */
  _commandFailureText(verb, error) {
    const detail = error && error.detail ? error.detail : null;
    if (error && error.status === 409) {
      // BL-152 AP-4: a deploy refusal arrives as a structured `detail`. Say
      // the closed values, not only the sentence — they are what the operator
      // matches against the badge on the profile, and what they can quote to
      // whoever owns the device. The prose stays, because it is the same
      // sentence the Router logs.
      const refusal = error.refusal || null;
      if (refusal && refusal.deploy_state) {
        const parts = [`${refusal.deploy_state}/${refusal.deploy_reason || '?'}`];
        if (refusal.field) {
          parts.push(`${refusal.source_code || 'field'}: ${refusal.field}`);
        }
        const codes = parts.join(' — ');
        return detail
          ? `${verb} refused [${codes}]: ${detail}`
          : `${verb} refused [${codes}]`;
      }
      return detail ? `${verb} refused: ${detail}` : `${verb} refused (409)`;
    }
    return `${verb} failed: ${detail || (error && error.message) || 'unknown error'}`;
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

    if (state?.lastResolved?.status !== 'ok' || state?.lastResolved?.validated !== true) {
      // BL-143 AP-X (smoke finding 3): the gate itself is unchanged — server
      // truth still decides, and no Start goes out without a validated
      // preview. What changes is what the operator is told. "Unavailable"
      // described a dead end; in practice the preview is simply absent or was
      // captured while the Agent was down, and asking for one fixes it. So
      // say that, and ask.
      this.renewResolvePreviews();
      this.showFeedback(
        slot, runtimeId, 'info',
        'Validating launch parameters… try Start again in a moment.',
      );
      return;
    }

    console.log(`[RuntimeLaunchPanel] Starting ${slot}/${runtimeId}:`, profileId, 'overrides:', overrides);

    this._beginControl('start', `btn-start-${slot}-${runtimeId}`);
    try {
      await this.heavyClient.load(profileId, hasOverrides ? overrides : null);

      this.showFeedback(slot, runtimeId, 'info', `Loading ${profileId}...`);

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Start failed:`, e);
      // 409 carries the START gate's own refusal reason (an unresolved scope,
      // an operation already running). Show it — the operator cannot act on
      // "Operation in progress", which is what this used to say regardless.
      this.showFeedback(
        slot, runtimeId,
        e.status === 409 ? 'warning' : 'error',
        this._commandFailureText('Start', e),
      );
    } finally {
      this._endControl('start');
      if (store) store.pokePoll();
    }
  }

  async handleStop(slot, runtimeId) {
    if (runtimeId === 'ollama') {
      return this.handleOllamaStop(slot);
    }

    const store = this._getStore();
    console.log(`[RuntimeLaunchPanel] Stopping ${slot}/${runtimeId}`);

    this._beginControl('stop', `btn-stop-${slot}-${runtimeId}`);
    try {
      // POST /api/heavy/stop takes no id — stops the singleton heavy runtime.
      const result = await this.heavyClient.stop();

      // `ok: true` does NOT mean "gone". The manager reports an UNVERIFIED
      // stop — command issued, disappearance unconfirmed — through `reason`,
      // and the operator must be told rather than left to infer it from a
      // green "Stopping...". The whole response used to be discarded here.
      if (result && result.reason) {
        this.showFeedback(slot, runtimeId, 'warning', `Stop: ${result.reason}`);
      } else {
        this.showFeedback(slot, runtimeId, 'info', 'Stopping...');
      }

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Stop failed:`, e);
      // 409: no canonical stop target resolved, so nothing was attempted. The
      // detail names why.
      this.showFeedback(
        slot, runtimeId,
        e.status === 409 ? 'warning' : 'error',
        this._commandFailureText('Stop', e),
      );
    } finally {
      this._endControl('stop');
      if (store) store.pokePoll();
    }
  }

  /**
   * Refresh: the third control operation (BL-143 AP-3).
   *
   * Re-reconciles the Heavy scope — observe, settle control, evaluate
   * readiness. Operator-triggered only; there is no background loop on either
   * side, so this is the ONLY way an UNRESOLVED scope becomes CONTROLLED
   * without a restart. The endpoint existed since AP-2B and had no UI at all.
   */
  async handleRefresh(slot, runtimeId) {
    if (runtimeId === 'ollama') return;

    const store = this._getStore();
    console.log(`[RuntimeLaunchPanel] Refreshing ${slot}/${runtimeId}`);

    this._beginControl('refresh', `btn-refresh-${slot}-${runtimeId}`);
    try {
      const result = await this.heavyClient.refresh();
      const control = result?.control_state || 'UNKNOWN';
      const readiness = result?.readiness || 'UNKNOWN';
      const level = control === 'CONTROLLED' ? 'info' : 'warning';
      this.showFeedback(
        slot, runtimeId, level,
        `Refreshed: ${control} / readiness ${readiness}`,
      );
      if (Array.isArray(result?.diagnostics) && result.diagnostics.length) {
        // Diagnostics are one line per observed row — useful when the scope
        // stayed UNRESOLVED, too long for the inline feedback strip.
        console.info('[RuntimeLaunchPanel] Refresh diagnostics:', result.diagnostics);
      }

      // BL-143 AP-X (smoke finding 3): a preview cached while the Agent was
      // down never renewed itself, so Start kept refusing with "Device launch
      // validation is unavailable" long after the Agent came back. A refresh
      // is the operator saying "look again" — the launch preview is part of
      // what has to be looked at.
      this.renewResolvePreviews();

      // BL-152 AP-4 (concept D3, "Refresh is never stale"). The profile lane
      // is the other half of what has to be looked at: every entry now carries
      // a deploy state derived from what the device reported at the instant it
      // was fetched, and that lane was last filled when the page loaded. Until
      // this AP, Refresh re-observed the Heavy scope and left the deploy axis
      // showing whatever it showed an hour ago.
      //
      // Awaited so `store` notifies once and the repaint below already has the
      // new lane; `reloadProfiles` is soft-guarded, so a failed reload leaves
      // the previous lane standing and the refresh still counts.
      if (store) await store.reloadProfiles();

    } catch (e) {
      console.error(`[RuntimeLaunchPanel] Refresh failed:`, e);
      this.showFeedback(
        slot, runtimeId,
        e.status === 409 ? 'warning' : 'error',
        this._commandFailureText('Refresh', e),
      );
    } finally {
      this._endControl('refresh');
      if (store) store.pokePoll();
    }
  }

  /**
   * Operator-facing text for ONE completed bundle reconcile.
   *
   * Read off the CLOSED values and never off `message`: `ok` for the headline,
   * the per-leg `ClientSyncStatus` for what this device did, the aggregate
   * `ProfileSyncStatus` beside it. `message` is appended as the reconciler's
   * own words, never parsed.
   *
   * An unrecognised status renders its RAW value — the same fail-loud rule the
   * deploy axis follows. A status nobody has seen before is exactly the one an
   * operator must be able to quote.
   */
  _redeployOutcomeText(clientId, response) {
    const legs = Array.isArray(response?.clients) ? response.clients : [];
    const leg = legs.find(item => item && item.client_id === clientId) || legs[0] || null;
    const legStatus = leg && leg.status ? String(leg.status) : '';
    const known = Object.prototype.hasOwnProperty.call(this.DEPLOY_OUTCOMES, legStatus)
      ? this.DEPLOY_OUTCOMES[legStatus]
      : null;

    const aggregate = response?.status ? String(response.status) : '?';
    const head = response?.ok === true ? 'Redeploy converged' : 'Redeploy did not converge';
    const parts = [`${head} [${legStatus || '?'} / ${aggregate}]`];

    parts.push(known ? known.text : `Unrecognised outcome: ${legStatus || '(none)'}.`);

    if (leg && Array.isArray(leg.refusals) && leg.refusals.length) {
      parts.push(`Refusals: ${leg.refusals.join('; ')}`);
    }
    if (leg && leg.detail) parts.push(String(leg.detail));
    else if (response && response.message) parts.push(String(response.message));

    return parts.join(' — ');
  }

  /** Whether a completed outcome reads as success for the feedback level. */
  _redeployLevel(clientId, response) {
    const legs = Array.isArray(response?.clients) ? response.clients : [];
    const leg = legs.find(item => item && item.client_id === clientId) || legs[0] || null;
    const known = leg && this.DEPLOY_OUTCOMES[String(leg.status)];
    return response?.ok === true && known && known.converged ? 'info' : 'warning';
  }

  /**
   * Redeploy ONE client's whole profile bundle (BL-152 D6).
   *
   * ⚠ This ships a real bundle to a real device over ssh, using the Router's
   * own ambient identity, and it is UNAUTHENTICATED — safe only because the
   * Router's control surface is loopback-bound (F152-05). Hence the explicit
   * confirmation, which names the client and says the WHOLE bundle goes.
   *
   * The confirmation follows the one precedent this UI has for a consequential
   * operator action: `governance-panel.js` `handleRevokeSession`, a bare
   * `confirm(...)` that returns early on decline.
   */
  async handleRedeploy(slot) {
    const store = this._getStore();
    const runtimeId = store ? store.getEffectiveRuntime(slot) : 'vllm';

    const approved = confirm(
      `Redeploy the WHOLE profile bundle of ${slot} to its device?\n\n`
      + 'Every profile this client owns is regenerated and shipped as one '
      + 'bundle, replacing what the device holds. This is not a single-profile '
      + 'deploy and there is no per-profile option.',
    );
    if (!approved) {
      console.log(`[RuntimeLaunchPanel] Redeploy declined for ${slot}`);
      return;
    }

    console.log(`[RuntimeLaunchPanel] Redeploying bundle for ${slot}`);
    this._beginControl('redeploy', `btn-redeploy-${slot}`);
    // Repaint immediately: every other control is refused while this runs,
    // and the operator must not be able to press this one twice.
    this.updateButtonStates();

    try {
      const response = await this.runtimeClient.deployClientBundle(slot);
      this.showFeedback(
        slot, runtimeId,
        this._redeployLevel(slot, response),
        this._redeployOutcomeText(slot, response),
      );
    } catch (e) {
      console.error('[RuntimeLaunchPanel] Redeploy failed:', e);
      this.showFeedback(
        slot, runtimeId,
        e && e.unsupported ? 'info' : 'error',
        this._redeployFailureText(e),
      );
    } finally {
      this._endControl('redeploy');
      // MUST 6: ANY completed outcome reloads the listing exactly once, so the
      // deploy axis stops describing the device as it was before the attempt.
      // A refusal counts: NOT_STATE_ROOT_REGISTRY changed nothing, but the
      // operator is about to read the badges and they must be current. No
      // timer — the listing costs a bounded device read (F152-08).
      if (store) await store.reloadProfiles();
      this.updateUI();
    }
  }

  /** A redeploy that never produced an outcome, told apart by status. */
  _redeployFailureText(error) {
    if (error && error.unsupported) {
      // MUST 5. The route landed in AP-3B-2c; every older Router 404s. This is
      // the ordinary state of affairs until the maintenance window, so it
      // reads as information rather than as a fault.
      return 'This Router does not offer redeploy yet — it predates the '
        + 'client-bundle deploy route. Restart the Router to use this control.';
    }
    if (error && error.status === 409) {
      return 'Redeploy refused: another operation is in progress. '
        + 'Wait for it to finish and try again.';
    }
    if (error && error.status === 503) {
      const refusal = error.refusal || null;
      if (refusal && refusal.error === 'binding_error') {
        return 'Redeploy refused: the deployment binding file could not be read '
          + `— ${error.detail || 'no detail given'}. Fix deployment_targets.yaml.`;
      }
      return `Redeploy unavailable: ${error.detail || 'the Router is not ready'}.`;
    }
    return `Redeploy failed: ${(error && (error.detail || error.message)) || 'unknown error'}`;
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

  /**
   * The selected profile's DTO, or null. The deploy axis and the Start gate
   * both read it, so they cannot disagree about which profile they mean.
   */
  getSelectedProfileDto(slot, runtimeId) {
    const profileId = this.selectedProfiles?.[slot]?.[runtimeId];
    if (!profileId) return null;
    return (this.profiles || []).find(p => p.profile_id === profileId) || null;
  }

  /**
   * Whether the deploy axis refuses a START of the selected profile.
   *
   * BL-152 AP-4 (concept AC6): ONLY `DEPLOYED` permits. Every other state is a
   * refusal, including every flavour of "cannot tell" — starting a runtime
   * whose Spec on the device could not be confirmed is how a start runs
   * against the profile the device happens to hold rather than the one that
   * was asked for. The backend refuses it too; this only stops the operator
   * being offered a button whose answer is already known.
   *
   * MUST 1: a DTO with no `deploy_state` KEY is an older Router, and there is
   * nothing to refuse on — `can_start` alone decides, exactly as before AP-4.
   * A present `null` is the backend saying this row has no deploy axis, which
   * is likewise not a refusal.
   */
  isDeployRefused(slot, runtimeId) {
    if (runtimeId === 'ollama') return false;
    const dto = this.getSelectedProfileDto(slot, runtimeId);
    if (!dto || !('deploy_state' in dto)) return false;
    const state = dto.deploy_state;
    if (state === null || state === undefined) return false;
    return state !== 'DEPLOYED';
  }

  /** Repaint every deploy axis from the current profile lane. */
  updateDeployAxis() {
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of RUNTIME_OPTIONS) {
        const host = document.getElementById(`deploy-axis-${slot}-${rt}`);
        if (host) host.innerHTML = this.deployAxisMarkup(slot, rt);
      }
    }
  }

  updateUI() {
    this.updateLamps();
    this.updateStateDisplay();
    this.updateDeployAxis();
    this.updateButtonStates();
    this.updateAccordionTitles();
    this.updateCardNotices();
    this.updateOllamaDropdown();
    this.renewPreviewsOnRecovery();
  }

  /**
   * Renew the launch preview when the Heavy lane comes back (BL-143 AP-X).
   *
   * The second half of smoke finding 3. A refresh is one way the Agent returns;
   * the other is the poll simply succeeding again after a stale window, with
   * nobody pressing anything. Both leave the same wreckage — a `lastResolved`
   * captured while the Agent was unreachable — so both have to clear it.
   *
   * Edge-triggered on stale -> live. Level-triggering would re-resolve on every
   * 2 s snapshot, which is a preview storm, and the first paint (INIT) is not a
   * recovery.
   */
  renewPreviewsOnRecovery() {
    const store = this._getStore();
    if (!store) return;
    const quality = store.getStatusQuality();
    const wasStale = this._lastStatusQuality === 'UNKNOWN_STATUS_STALE';
    this._lastStatusQuality = quality;
    if (wasStale && quality !== 'UNKNOWN_STATUS_STALE') {
      console.log('[RuntimeLaunchPanel] Heavy lane recovered — renewing previews');
      this.renewResolvePreviews();
    }
  }

  /**
   * Re-resolve the selected Heavy profile of every slot.
   *
   * Drops `lastResolved` first: a stale preview must not answer the Start gate
   * while the new one is in flight, and `executeResolvePreview` is what makes
   * the fresh answer. Ollama has no preview and is skipped.
   */
  renewResolvePreviews() {
    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of RUNTIME_OPTIONS) {
        if (rt === 'ollama') continue;
        const state = this.overrideState[slot]?.[rt];
        if (!state) continue;
        if (!this.selectedProfiles[slot]?.[rt]) continue;
        state.lastResolved = null;
        this.executeResolvePreview(slot, rt);
      }
    }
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

      // BL-143 AP-X (smoke finding 1): ONE status readout, in the Active
      // Profile block. The summary line used to carry a second copy of this
      // exact string directly beneath the Start button — the pre-BL placement,
      // kept alive after the control axis started saying the same thing a few
      // pixels lower. The lamp still encodes state in the collapsed header.
      const text = this.getSmartStateText(state);
      const bodyText = accordion.querySelector('.state-text');
      if (bodyText) bodyText.textContent = text;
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
      // HeavyState.RUNNING — a runtime this Router did NOT start, verified
      // alive and attached at startup. It has no health-poll result for this
      // incarnation, so it is deliberately NOT "Ready". Before BL-143 AP-3 it
      // had no case at all and fell through to `default`, rendering the raw
      // token "RUNNING".
      case 'RUNNING': return 'Running (re-acquired)';
      case 'STOPPING': return 'Stopping...';
      // Attribution fallback only: the runtime is live but cannot be tied to a
      // (slot, profile). It gates nothing — the can_* flags do that.
      case 'UNKNOWN_RUNNING_PROFILE': return 'Running (profile unresolved)';
      case 'UNKNOWN': return 'Checking...';
      case 'ERROR': return state.last_error
        ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
        : 'Error';
      default: return state.state || 'Unknown';
    }
  }

  /**
   * Paint the controls from backend truth.
   *
   * BL-143 AP-3: the state-name ladder is gone. Start/Stop/Refresh come from
   * `can_start` / `can_stop` / `can_refresh` through the one shared helper
   * (runtime-control-gating.js), which the renderer's initial paint uses too —
   * there is no second copy to diverge. No button path reads a state name, so
   * a state the UI does not know (HeavyState.RUNNING was exactly that) can no
   * longer read as "startable".
   *
   * The selector lock and the profile dropdown still read lifecycle state:
   * those are not control decisions, they are "is this runtime busy" questions,
   * and the store answers them from its own state sets.
   */
  updateButtonStates() {
    const store = this._getStore();
    if (!store) return;
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';
    const heavy = store.getActiveHeavy();

    for (const { slot_id: slot } of this._clientSlots) {
      const locked = store.isSelectorLocked(slot);
      const runtimeSel = document.getElementById(`runtime-select-${slot}`);
      if (runtimeSel) runtimeSel.disabled = locked;

      // Client-scoped, so decided once per slot. It carries no per-profile
      // input at all: the bundle is every profile this client owns.
      const bundle = window.RuntimeControlGating.decide(store.getActiveHeavy(), {
        stale, busy: this._busyControls,
      }).redeploy;
      const redeployBtn = document.getElementById(`btn-redeploy-${slot}`);
      if (redeployBtn) {
        redeployBtn.disabled = bundle.disabled;
        redeployBtn.textContent = bundle.label;
        // WO-4d: the same signal the first paint applied, recomputed from the
        // current profile lane. `className` rather than a classList toggle so
        // this and `renderButtons` produce the identical class string — two
        // spellings of one state is how they drift.
        redeployBtn.className = this.redeployClass(slot);
        redeployBtn.title = this.redeployTitle(slot);
      }

      for (const rt of RUNTIME_OPTIONS) {
        const state = store.getRuntimeState(slot, rt).state;

        // Decided per (slot, runtime) since BL-152 AP-4: the control axis is
        // scope-global but the deploy refusal is a fact about the profile
        // selected HERE, so one verdict for the whole panel would refuse a
        // Start on a card whose profile is perfectly deployed.
        const deployRefused = this.isDeployRefused(slot, rt);
        const opts = { stale, busy: this._busyControls, deployRefused };
        const gate = window.RuntimeControlGating.decide(heavy, opts);
        const why = window.RuntimeControlGating.explain(heavy, opts);

        const apply = (id, decision) => {
          const btn = document.getElementById(id);
          if (!btn) return;
          btn.disabled = decision.disabled;
          // Reconciled from truth each repaint — this is what clears the
          // in-flight '…' affordance.
          btn.textContent = decision.label;
        };

        apply(`btn-start-${slot}-${rt}`, gate.start);
        apply(`btn-stop-${slot}-${rt}`, gate.stop);
        apply(`btn-refresh-${slot}-${rt}`, gate.refresh);

        const group = document.querySelector(
          `#btn-start-${slot}-${rt}`
        )?.parentElement;
        if (group && group.classList.contains('runtime-buttons')) {
          group.title = why;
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

    this.updateControlAxisDisplay();
  }

  /**
   * Repaint the control-axis readout (control_state / readiness / instance_id).
   *
   * Rendered OVER the lifecycle state: an UNRESOLVED scope is invisible in
   * `state`, and it is exactly what an operator needs to see before deciding
   * whether to trust what the workbench is showing.
   */
  updateControlAxisDisplay() {
    const store = this._getStore();
    if (!store) return;
    const heavy = store.getActiveHeavy();
    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';

    for (const { slot_id: slot } of this._clientSlots) {
      for (const rt of RUNTIME_OPTIONS) {
        if (rt === 'ollama') continue;
        const host = document.getElementById(`control-axis-${slot}-${rt}`);
        if (!host) continue;

        const stateEl = host.querySelector('.control-state');
        if (stateEl) {
          stateEl.textContent = control;
          stateEl.className = `control-state control-state-${String(control).toLowerCase()}`;
        }
        const readyEl = host.querySelector('.control-readiness');
        if (readyEl) readyEl.textContent = `readiness: ${readiness}`;

        const instEl = host.querySelector('.control-instance');
        if (instEl) {
          const full = heavy.instanceId ? String(heavy.instanceId) : '';
          if (full) {
            const short = full.length > 12 ? `${full.slice(0, 12)}…` : full;
            instEl.textContent = `instance: ${short}`;
            instEl.title = full;
            instEl.hidden = false;
          } else {
            instEl.hidden = true;
          }
        }

        // BL-143 AP-X: the UNRESOLVED reason, created and removed live.
        //
        // The initial paint only emits this element when the scope is ALREADY
        // unresolved, and the interesting case is the scope that BECOMES
        // unresolved while the operator is watching. So it is created on
        // demand here and removed the moment the scope resolves — the reason
        // must not outlive the state it explains.
        const showDiagnostic =
          control === 'UNRESOLVED' && !!heavy.controlDiagnostic;
        let diagEl = host.querySelector('.control-diagnostic');
        if (showDiagnostic) {
          if (!diagEl) {
            diagEl = document.createElement('div');
            diagEl.className = 'control-diagnostic';
            host.appendChild(diagEl);
          }
          diagEl.textContent = heavy.controlDiagnostic;
          diagEl.title = heavy.controlDiagnostic;
        } else if (diagEl) {
          diagEl.remove();
        }
      }
    }
  }

  /**
   * Inline per-card notices. Priority (BL-143 AP-3):
   * stale > unresolved scope > reconciling scope > unattributable-running >
   * reconcile-restored > "other runtime still running" hint.
   *
   * The two control-state notices outrank the lifecycle ones deliberately: a
   * scope the Router cannot vouch for is a more important thing to say than
   * anything `state` can express.
   */
  updateCardNotices() {
    const store = this._getStore();
    if (!store) return;
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';
    const heavy = store.getActiveHeavy();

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
      } else if (heavy.controlState === 'UNRESOLVED') {
        // The scope fact, over the lifecycle state. Start is refused here and
        // Stop is not, which is the backend's decision, not a UI heuristic.
        html = '⚠️ The Heavy scope is unresolved — Start is refused. Use <strong>Refresh</strong> to re-observe, or <strong>Stop</strong>.';
      } else if (heavy.controlState === 'RECONCILING') {
        html = 'ℹ️ Startup reconciliation has not concluded — controls stay refused until the scope is known.';
      } else if (effState === 'UNKNOWN_RUNNING_PROFILE') {
        html = '⚠️ A runtime is running but its profile is unresolved.';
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
      // Re-acquired and alive, but this process never health-polled it.
      case 'RUNNING': return 'lamp-ready';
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
