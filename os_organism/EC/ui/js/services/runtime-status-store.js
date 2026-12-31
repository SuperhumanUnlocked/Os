// Design:
// - ONE snapshot store, built once by app/factories.js and handed to every
//   consumer through ports. Backend + registry stay
//   authoritative; this store is a projection that the UI reads instead of each
//   panel polling and caching its own copy.
// - Snapshot: profiles[], per-slot/per-runtime runtime state, the Heavy lane
//   (active_runtime / active_profile_id / state / health), and the Ollama lane
//   {active, models}.
// - Sole owner of the `gepetto.rtl.*` localStorage preference bundle (schema
//   unchanged). `preferredRuntime` is written ONLY by setManualRuntime().
//   _reconcile() NEVER writes localStorage — it is a live safety net that points
//   effectiveRuntime at whatever Heavy runtime is actually running.
// - Race guard: a monotone _pollGeneration; an out-of-order (stale) response can
//   never overwrite a snapshot produced by a newer request.

// - ESM (BL-185 AP-4c-1). Former globals are constructor options, documented
//   on the constructor: `config` (window.OS_ORGANISM_CONFIG, for the default
//   clients), `storage` (localStorage), `isVisible` (document.visibilityState),
//   `timers` (the host timers, still the default).

import { RuntimeClient } from './runtime-client.js';
import { HeavyClient } from './heavy-client.js';
import { AccessClient } from './access-client.js';

// File-unique constants (script-tag globals share one scope — do NOT reuse the
// panel's `RUNTIME_OPTIONS` identifier, that would be a redeclaration error).
const RSS_RUNTIMES = ['vllm', 'tensorrt', 'ollama'];
const RSS_HEAVY_RUNTIMES = ['vllm', 'tensorrt'];

// Lifecycle states that mean "up or coming up" — used for isRunning /
// isSelectorLocked.
//
// RUNNING is a real backend state (HeavyState.RUNNING — a runtime
// this Router did NOT start, verified alive and attached at startup), and it
// was missing from every set in this file. It read as "not active", so the
// selector stayed unlocked over a live runtime. It is a first-class member now.
//
// The UI-invented recovery sentinel is gone with it: it stood in for exactly
// this case while the backend had no word for it. The backend has one now.
//
// UNKNOWN_RUNNING_PROFILE survives as an ATTRIBUTION marker only — Heavy
// reports active but the runtime cannot be tied to a (slot, profile). It says
// nothing about control, and no button reads it.
const RSS_ACTIVE_STATES = new Set([
  'READY', 'STARTING', 'CHECKING', 'WARMING',
  'RUNNING', 'UNKNOWN_RUNNING_PROFILE',
]);

// Runtimes a slot may reconcile TO — a runtime whose actual (attributed)
// runtime is known. Excludes UNKNOWN_RUNNING_PROFILE (the runtime is unknown by
// definition, so the selector must not be repointed at a phantom).
const RSS_RECONCILE_STATES = new Set([
  'READY', 'STARTING', 'CHECKING', 'WARMING', 'RUNNING',
]);

// Heavy-attributed live states — the Heavy lane genuinely owns the runtime, so a
// registry seed must not override it. STOPPING is included (still heavy-owned)
// but is deliberately NOT in RSS_ACTIVE_STATES (legacy never locked on STOPPING).
const RSS_HEAVY_ATTRIBUTED_STATES = new Set([
  'READY', 'STARTING', 'CHECKING', 'WARMING', 'RUNNING', 'STOPPING',
]);

// Heavy lane is "idle" (no runtime owning it) for these DTO states.
const RSS_HEAVY_IDLE_STATES = new Set(['STOPPED', 'OFF', '', 'UNKNOWN']);

// Snapshot quality markers.
const RSS_QUALITY_INIT = 'INIT';
const RSS_QUALITY_LIVE = 'LIVE';
const RSS_QUALITY_STALE = 'UNKNOWN_STATUS_STALE';

const RSS_LS_PREFIX = 'gepetto.rtl.';

// What ONE profile-lane replacement changed, as data.
//
// PURE and module-level so the node suites can assert it without a store, a
// transport or a clock. Keyed on `profile_id`, which is the Registry's primary
// key — never on an index, because the listing is id-sorted and an insert
// shifts every position after it, which would read as "everything changed".
//
// THREE kinds, and they are not interchangeable to an operator:
//   adopted        an id the previous lane did not carry. A row was created,
//                  or one that existed became listable
//   removed        an id the new lane does not carry. Deleted, or no longer
//                  listable — the UI cannot tell those apart and does not
//                  pretend to
//   deployChanged  the same id, a different `deploy_state`. The row stood
//                  still and the DEVICE moved underneath it
//
// A row whose `deploy_state` KEY is absent on either side is never reported as
// changed: absent is a Router that does not publish the axis,
// and "the backend stopped telling us" is not a fact about a device. `null` on
// both sides is likewise unchanged; `null` on one side only IS a change, and
// is reported with its raw values.
//
// Names, never ids, in the operator-facing halves: `model_display_name` is
// what the dropdown and the accordion already call the profile, and an id the
// operator has never seen is not a sentence they can act on. The id rides
// along beside it for anyone reading a console.
function rssDiffProfileLanes(before, after) {
  const index = (lane) => {
    const map = new Map();
    for (const dto of (Array.isArray(lane) ? lane : [])) {
      if (dto && dto.profile_id) map.set(String(dto.profile_id), dto);
    }
    return map;
  };
  const was = index(before);
  const now = index(after);
  const entry = (id, dto) => ({
    profile_id: id,
    name: (dto && dto.model_display_name) || id,
    client_id: (dto && dto.client_id) || '',
  });

  const adopted = [];
  const removed = [];
  const deployChanged = [];

  for (const [id, dto] of now) {
    if (!was.has(id)) adopted.push(entry(id, dto));
  }
  for (const [id, dto] of was) {
    if (!now.has(id)) removed.push(entry(id, dto));
  }
  for (const [id, dto] of now) {
    const old = was.get(id);
    if (!old) continue;
    // Absent on EITHER side: no axis was published, so nothing moved that this
    // store is entitled to report.
    if (!('deploy_state' in old) || !('deploy_state' in dto)) continue;
    if (old.deploy_state === dto.deploy_state) continue;
    deployChanged.push(Object.assign(entry(id, dto), {
      from: old.deploy_state,
      to: dto.deploy_state,
    }));
  }

  return { adopted, removed, deployChanged };
}

const RSS_DEFAULT_RUNTIME_STATE = Object.freeze({
  state: 'UNKNOWN',
  profile: null,
  healthChecks: null,
  last_error: null,
});


export class RuntimeStatusStore {
  /**
   * @param {object} [opts]
   * @param {RuntimeClient} [opts.runtimeClient] - typed profile + heavy + client status
   * @param {HeavyClient}   [opts.heavyClient]   - ollama daemon lane (status/models)
   * @param {AccessClient}  [opts.accessClient]  - slot discovery (getClientSettings)
   * @param {object}  [opts.config]  - what was `window.OS_ORGANISM_CONFIG`; handed only
   *   to the clients built here when one is not passed (their own defaults apply).
   * @param {Storage} [opts.storage] - what was the global `localStorage` behind
   *   `gepetto.rtl.*`. Absent = no storage: the existing "storage disabled"
   *   path (reads give null, writes are dropped, never fatal).
   * @param {() => boolean} [opts.isVisible] - what was
   *   `document.visibilityState === 'visible'` in the poll loop. Absent = always
   *   visible (a host with no document is never a hidden tab).
   * @param {object} [opts.timers] - `{setInterval, clearInterval, setTimeout,
   *   clearTimeout}`. Default the host's standard timers (`globalThis`), looked up
   *   at call time as before.
   */
  constructor(opts = {}) {
    this._runtimeClient = opts.runtimeClient || new RuntimeClient({ config: opts.config });
    this._heavyClient = opts.heavyClient || new HeavyClient({ config: opts.config });
    this._accessClient = opts.accessClient || new AccessClient({ config: opts.config });
    this._storage = opts.storage || null;
    this._isVisible = typeof opts.isVisible === 'function' ? opts.isVisible : () => true;
    this._timers = opts.timers || globalThis;

    // Slot list: [{ slot_id, display_name }]. Discovered at hydrate().
    this._slots = [];

    this._profiles = [];               // RuntimeProfileDTO[] (metadata lane)
    this._runtimeStates = {};          // { [slot]: { vllm, tensorrt, ollama } }
    this._heavy = {                    // Heavy lane (global single slot)
      state: 'UNKNOWN',
      activeRuntime: null,
      activeProfileId: null,
      healthChecks: null,
      lastError: null,
      // Control axis before the first poll answers: nothing is known, so
      // nothing is offerable. Fail closed.
      controlState: 'UNKNOWN',
      readiness: 'UNKNOWN',
      instanceId: null,
      canStart: false,
      canStop: false,
      canRefresh: false,
    };
    this._ollama = { active: null, models: [] };
    this._statusQuality = RSS_QUALITY_INIT;

    // effectiveRuntime is in-memory only. Seeded from the persisted preference
    // at hydrate; diverged by _reconcile to track the actually-running runtime.
    // NEVER persisted by _reconcile — only setManualRuntime writes the pref.
    this._effectiveRuntime = {};       // { [slot]: 'vllm'|'tensorrt'|'ollama' }

    this._listeners = new Set();

    this._pollTimer = null;
    this._pollGeneration = 0;          // monotone request-issue counter
    this._appliedGeneration = 0;       // highest generation already applied

    // One-shot retry latch for UNKNOWN_RUNNING_PROFILE. Re-armed (set false)
    // whenever the Heavy lane resolves cleanly or goes idle, so each distinct
    // unattributable episode gets exactly one profiles reload — never a loop.
    this._unknownProfileRetryDone = false;

    // Previous Heavy-lane state, for ERROR-EDGE detection: a transition INTO
    // ERROR (not every poll while in ERROR) fires exactly one profiles refresh.
    this._prevHeavyState = 'UNKNOWN';

    // One-shot latch for the Ollama models fetch, per active-episode. The 2s
    // poll reads ollama/status only, so models must be (re)fetched on the
    // inactive->active edge (daemon started after boot) — set true once fetched,
    // re-armed when the daemon leaves active. Never loops.
    this._ollamaModelsFetched = false;
    this._ollamaEpisode = 0;

    // The change signal.
    //
    // `_profilesToken` is the last token this store accepted. `null` means no
    // token has ever been seen, and the FIRST one is a BASELINE: it establishes
    // what "unchanged" looks like and must never be announced, or every page
    // load would tell the operator the whole Registry had just appeared.
    //
    // It is advanced ONLY after a listing reload that actually replaced the
    // lane. A token advanced over a failed reload would leave the panel showing
    // rows the store has already agreed are old, with nothing left to trigger a
    // retry until the NEXT change.
    this._profilesToken = null;
    // Latch so a listing that keeps failing says so ONCE per episode rather
    // than every 2 s. Re-armed by the first reload that succeeds.
    this._profileReloadFailed = false;
    // The last change, for the panel to announce. Carries its own sequence
    // number because a snapshot is delivered on every poll and the panel must
    // be able to tell "a new change" from "the same change, redelivered".
    this._profileChange = null;
    this._profileChangeSeq = 0;
  }

  // ==========================================================================
  // Snapshot readers
  // ==========================================================================

  /** RuntimeProfileDTO[] (defensive copy of the metadata lane). */
  getProfiles() {
    return this._profiles.slice();
  }

  /**
   * Runtime state for one slot+runtime.
   * @returns {{state, profile, healthChecks, last_error}}
   */
  getRuntimeState(slot, runtime) {
    const s = this._runtimeStates[slot];
    if (!s || !s[runtime]) return { ...RSS_DEFAULT_RUNTIME_STATE };
    return { ...s[runtime] };
  }

  /** Heavy lane snapshot (active_runtime / active_profile_id / state / health). */
  getActiveHeavy() {
    return { ...this._heavy };
  }

  /** Ollama lane snapshot { active, models }. */
  getOllama() {
    return { active: this._ollama.active, models: this._ollama.models.slice() };
  }

  /**
   * The last profile-lane change, or null before anything has changed.
   *
   * `{seq, adopted[], removed[], deployChanged[], reloadFailed}`. `seq` is
   * monotone and is the ONLY safe way to tell a new change from the same one
   * arriving again on the next 2 s snapshot — the arrays can legitimately be
   * identical two changes running (a row adopted, removed, and adopted again).
   */
  /** Whether the last background listing reload failed (F152-26 keeps the
   *  notice up while it does). */
  isProfileReloadFailing() {
    return Boolean(this._profileReloadFailed);
  }

  getProfileChange() {
    const change = this._profileChange;
    if (!change) return null;
    return {
      seq: change.seq,
      reloadFailed: change.reloadFailed === true,
      adopted: change.adopted.map(item => ({ ...item })),
      removed: change.removed.map(item => ({ ...item })),
      deployChanged: change.deployChanged.map(item => ({ ...item })),
    };
  }

  /** Snapshot quality: INIT | LIVE | UNKNOWN_STATUS_STALE. */
  getStatusQuality() {
    return this._statusQuality;
  }

  /** Slot list [{slot_id, display_name}] (defensive copy). */
  getSlots() {
    return this._slots.map(s => ({ ...s }));
  }

  /**
   * The runtime the UI should currently show/control for a slot: the reconciled
   * effective runtime (manual preference unless a different Heavy runtime is
   * actually running). Falls back to persisted preference, then first runtime
   * with a profile, then 'vllm'.
   */
  getEffectiveRuntime(slot) {
    if (this._effectiveRuntime[slot]) return this._effectiveRuntime[slot];
    const pref = this.getPreference(slot);
    if (pref) return pref;
    const firstWithProfile = RSS_RUNTIMES.find(rt =>
      this._profiles.some(p => p.runtime === rt && p.client_id === slot)
    );
    return firstWithProfile || 'vllm';
  }

  /** Is this slot+runtime up or coming up? */
  isRunning(slot, runtime) {
    return RSS_ACTIVE_STATES.has(this.getRuntimeState(slot, runtime).state);
  }

  /** Single-active-per-client: is any runtime in the slot busy (selector locked)? */
  isSelectorLocked(slot) {
    return this._heavy.canStart !== true || this._ollama.active !== false
      || RSS_RUNTIMES.some(rt => this.isRunning(slot, rt));
  }

  // ==========================================================================
  // Preference bundle — sole owner and legacy sanitizer of gepetto.rtl.*
  // ==========================================================================

  _lsGet(key) {
    try {
      return this._storage.getItem(RSS_LS_PREFIX + key);
    } catch (e) {
      return null;
    }
  }

  _lsSet(key, value) {
    try {
      this._storage.setItem(RSS_LS_PREFIX + key, value);
    } catch (e) {
      // storage full / disabled — preferences are best-effort, never fatal.
    }
  }

  _lsRemove(key) {
    try {
      this._storage.removeItem(RSS_LS_PREFIX + key);
    } catch (e) { /* best-effort */ }
  }

  /** Persisted manual runtime preference for a slot, or null. */
  getPreference(slot) {
    const v = this._lsGet(`${slot}.runtime`);
    return (v && RSS_RUNTIMES.includes(v)) ? v : null;
  }

  /**
   * Record an explicit operator runtime choice. The ONLY writer of the
   * preferredRuntime key. Also sets the live effectiveRuntime and notifies.
   */
  setManualRuntime(slot, runtime) {
    if (!RSS_RUNTIMES.includes(runtime)) return;
    this._lsSet(`${slot}.runtime`, runtime);
    this._effectiveRuntime[slot] = runtime;
    this._notify();
  }

  /** Selected profile id for a slot+runtime, or null. */
  getSelectedProfile(slot, runtime) {
    return this._lsGet(`${slot}.selected.${runtime}`);
  }

  setSelectedProfile(slot, runtime, profileId) {
    if (profileId) this._lsSet(`${slot}.selected.${runtime}`, profileId);
    else this._lsRemove(`${slot}.selected.${runtime}`);
  }

  /** Sanitized kv_cache_budget preference, or null (legacy/corrupt → pruned). */
  getOverrides(slot, runtime) {
    const raw = this._lsGet(`${slot}.overrides.${runtime}`);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw);
      const value = parsed && Number.isFinite(parsed.kv_cache_budget)
        ? parsed.kv_cache_budget
        : null;
      if (value === null) {
        this._lsRemove(`${slot}.overrides.${runtime}`);
        return null;
      }
      const sanitized = { kv_cache_budget: value };
      const encoded = JSON.stringify(sanitized);
      if (encoded !== raw) this._lsSet(`${slot}.overrides.${runtime}`, encoded);
      return sanitized;
    } catch (e) {
      this._lsRemove(`${slot}.overrides.${runtime}`);
      return null;
    }
  }

  setOverrides(slot, runtime, overrides) {
    if (overrides && Number.isFinite(overrides.kv_cache_budget)) {
      this._lsSet(`${slot}.overrides.${runtime}`, JSON.stringify({
        kv_cache_budget: overrides.kv_cache_budget,
      }));
    } else {
      this._lsRemove(`${slot}.overrides.${runtime}`);
    }
  }

  /** Sanitized last-success profile history; launch overrides never belong here. */
  getLastSuccess(slot, runtime) {
    const raw = this._lsGet(`${slot}.lastSuccess.${runtime}`);
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed.profileId !== 'string' || !parsed.profileId) {
        this._lsRemove(`${slot}.lastSuccess.${runtime}`);
        return null;
      }
      const sanitized = {
        profileId: parsed.profileId,
        timestamp: Number.isFinite(parsed.timestamp) ? parsed.timestamp : null,
      };
      const encoded = JSON.stringify(sanitized);
      if (encoded !== raw) this._lsSet(`${slot}.lastSuccess.${runtime}`, encoded);
      return sanitized;
    } catch (e) {
      this._lsRemove(`${slot}.lastSuccess.${runtime}`);
      return null;
    }
  }

  setLastSuccess(slot, runtime, bundle) {
    if (!bundle || typeof bundle.profileId !== 'string' || !bundle.profileId) return;
    this._lsSet(`${slot}.lastSuccess.${runtime}`, JSON.stringify({
      profileId: bundle.profileId,
      timestamp: Number.isFinite(bundle.timestamp) ? bundle.timestamp : null,
    }));
  }

  /** Accordion open-state ('open' default unless explicitly 'closed'). */
  getAccordionOpen(slot) {
    return this._lsGet(`${slot}.accordion`) !== 'closed';
  }

  setAccordionOpen(slot, isOpen) {
    this._lsSet(`${slot}.accordion`, isOpen ? 'open' : 'closed');
  }

  /** Param-group open-state, or null when never set (caller applies default). */
  getParamGroupOpen(slot, runtime) {
    return this._lsGet(`${slot}.paramgroup.${runtime}`);
  }

  setParamGroupOpen(slot, runtime, isOpen) {
    this._lsSet(`${slot}.paramgroup.${runtime}`, isOpen ? 'open' : 'closed');
  }

  // ==========================================================================
  // Observers
  // ==========================================================================

  /**
   * Subscribe to snapshot changes.
   * @param {(snapshot: object) => void} fn
   * @returns {() => void} unsubscribe
   */
  subscribe(fn) {
    if (typeof fn !== 'function') return () => {};
    this._listeners.add(fn);
    return () => this._listeners.delete(fn);
  }

  /** A defensive, read-only view handed to subscribers. */
  getSnapshot() {
    const runtimeStates = {};
    for (const slot of Object.keys(this._runtimeStates)) {
      runtimeStates[slot] = {};
      for (const rt of Object.keys(this._runtimeStates[slot])) {
        runtimeStates[slot][rt] = { ...this._runtimeStates[slot][rt] };
      }
    }
    return {
      profiles: this._profiles.slice(),
      runtimeStates,
      heavy: { ...this._heavy },
      trial: this._trial || null,
      ollama: { active: this._ollama.active, models: this._ollama.models.slice() },
      effectiveRuntime: { ...this._effectiveRuntime },
      statusQuality: this._statusQuality,
      profileChange: this.getProfileChange(),
    };
  }

  _notify() {
    const snapshot = this.getSnapshot();
    for (const fn of this._listeners) {
      try {
        fn(snapshot);
      } catch (e) {
        console.warn('[RuntimeStatusStore] subscriber threw:', e);
      }
    }
  }

  // ==========================================================================
  // Hydration (bootstrap) + polling
  // ==========================================================================

  /**
   * Bootstrap the snapshot from the backend. NON-BLOCKING contract: never
   * throws. On soft failure (endpoints hang/error) the snapshot is marked
   * UNKNOWN_STATUS_STALE and subscribers are still notified — the workbench
   * must never blank because a status endpoint is slow.
   *
   * Merge priority:
   *   (1) heavy/status  → wins live active_runtime / state / health_checks
   *   (2) clients/{slot}/status → seeds bootstrap only (cold backend after S2 restart)
   *   (3) profiles.runtime_status → metadata, never overrides live
   *   (4) heavy idle + registry RUNNING → the registry's own state, unchanged
   *
   * @param {object} [opts]
   * @param {number} [opts.timeoutMs=4000] per-request soft timeout
   */
  async hydrate(opts = {}) {
    const timeoutMs = opts.timeoutMs || 4000;
    const gen = ++this._pollGeneration;

    // Slot discovery (mirrors the panel filter: bound, visible, internal only).
    const slotsResult = await this._safe(
      () => this._accessClient.getClientSettings(), timeoutMs,
    );
    if (slotsResult.ok) {
      const clients = slotsResult.value?.clients || [];
      this._slots = clients
        .filter(c => c.is_bound && c.visible_in_ui)
        .filter(c => typeof c.client_id === 'string' && c.client_id.startsWith('internal_'))
        .map(c => ({ slot_id: c.client_id, display_name: c.display_name }));
    }
    this._ensureSlotStates();

    // Seed effectiveRuntime ONLY from the persisted preference (pre-reconcile).
    // When no preference exists, leave the slot UNSET so getEffectiveRuntime()
    // computes the fallback dynamically once the profile lane is populated. The
    // profiles fetch happens below (still empty here), so memoizing a computed
    // fallback now would freeze a 'vllm' guess and defeat the real first-with-
    // profile resolution — never memoize a guess.
    for (const { slot_id: slot } of this._slots) {
      if (!this._effectiveRuntime[slot]) {
        const pref = this.getPreference(slot);
        if (pref) this._effectiveRuntime[slot] = pref;
      }
    }

    // Fetch the four bootstrap sources concurrently, each soft-guarded.
    const [profilesR, heavyR, ollamaR] = await Promise.all([
      this._safe(() => this._runtimeClient.getProfiles(), timeoutMs),
      this._safe(() => this._runtimeClient.getHeavyStatus(), timeoutMs),
      this._safe(() => this._heavyClient.ollamaStatus(), timeoutMs),
    ]);
    const clientStatusR = await Promise.all(
      this._slots.map(({ slot_id }) =>
        this._safe(() => this._runtimeClient.getClientStatus(slot_id), timeoutMs)
      )
    );

    // Race guard: a newer request already landed → drop this stale hydrate.
    if (!this._canApply(gen)) return;

    if (profilesR.ok) this._profiles = profilesR.value || [];

    // (1) Heavy lane wins live state.
    this._applyHeavy(heavyR.ok ? heavyR.value : null);

    // Ollama lane; fetch models only when the daemon is active (bootstrap).
    let ollamaModels = [];
    const ollamaActive = ollamaR.ok ? ollamaR.value?.active : null;
    if (ollamaActive === true) {
      const modelsR = await this._safe(() => this._heavyClient.ollamaModels(), timeoutMs);
      ollamaModels = (modelsR.ok && modelsR.value?.models) || [];
    }
    if (!this._canApply(gen)) return;
    this._applyOllama(ollamaActive, ollamaModels);
    // Latch the models fetch as done only if we actually got a non-empty set;
    // an active-but-empty result (models call raced/failed) leaves it re-armed
    // so the next poll retries exactly once (hydrate-empty case).
    this._ollamaModelsFetched = ollamaActive && ollamaModels.length > 0;

    // (2)+(4) Registry seed — only where the Heavy lane left the runtime idle.
    this._slots.forEach(({ slot_id }, i) => {
      const r = clientStatusR[i];
      if (r && r.ok) this._seedFromRegistry(slot_id, r.value?.active_profiles || []);
    });

    // Quality is a statement about the HEAVY lane, and about nothing else.
    // It used to go LIVE if the Ollama daemon or any registry
    // seed answered, so a dead heavy/status behind a healthy Ollama read as
    // LIVE and the stale guard never fired — the operator was shown control
    // state from a snapshot nobody had refreshed.
    this._statusQuality = heavyR.ok ? RSS_QUALITY_LIVE : RSS_QUALITY_STALE;

    this._reconcileAll();
    this._notify();
  }

  /** Start the 2s poll loop (heavy/status + ollama/status only). Idempotent. */
  startPolling(ms = 2000) {
    this.stopPolling();
    const { setInterval } = this._timers;
    this._pollTimer = setInterval(() => {
      if (this._isVisible()) this._poll();
    }, ms);
    this._poll();
  }

  stopPolling() {
    if (this._pollTimer) {
      const { clearInterval } = this._timers;
      clearInterval(this._pollTimer);
      this._pollTimer = null;
    }
  }

  /** Force an immediate off-cycle poll (e.g. right after a start/stop click). */
  pokePoll() {
    return this._poll();
  }

  /**
   * One poll cycle: heavy/status + ollama/status only (profiles/clients are
   * bootstrap/on-demand). Soft-guarded and race-guarded like hydrate.
   */
  async _poll() {
    const gen = ++this._pollGeneration;
    // The change TOKEN rides this cycle, in the SAME
    // Promise.all as the two status reads rather than after them, so watching
    // the Registry costs the loop no extra wall clock. It is one Registry read
    // and NO device call (`router/api/profiles.py::get_profiles_token`), which
    // is the entire reason it is allowed here — the listing itself still costs
    // a bounded agent read per device and still has no timer anywhere.
    //
    // No separate visibility gate: `startPolling` already refuses to fire this
    // method on a hidden tab, so the token inherits exactly the gate the
    // status reads have and cannot drift from it.
    const [heavyR, ollamaR, tokenR] = await Promise.all([
      this._safe(() => this._runtimeClient.getHeavyStatus(), 2000),
      this._safe(() => this._heavyClient.ollamaStatus(), 2000),
      this._safe(() => this._fetchProfilesToken(), 2000),
    ]);

    if (!this._canApply(gen)) return;   // out-of-order response → drop stale

    this._applyHeavy(heavyR.ok ? heavyR.value : null);
    this._applyOllama(
      ollamaR.ok ? ollamaR.value?.active : null,
      this._ollama.models,               // status poll does not carry models
    );
    // Refetch models exactly once per active-episode (daemon started after boot
    // -> inactive->active edge; or a raced-empty hydrate). Store-owned one-shot.
    this._ensureOllamaModels();

    // Heavy lane only — see hydrate(). A healthy Ollama says nothing about
    // whether the control axis on screen is current.
    this._statusQuality = heavyR.ok ? RSS_QUALITY_LIVE : RSS_QUALITY_STALE;

    this._reconcileAll();
    this._notify();

    // LAST, and awaited: a changed token replaces the profile lane, which
    // notifies again. Done after the status notify so the two never race for
    // the same repaint, and awaited so a caller that awaits a poke sees the
    // lane it is about to read.
    await this._applyProfilesToken(tokenR);
  }

  /**
   * Ask the Router for the change token. Separated from `_applyProfilesToken`
   * so the transport call is the only thing inside the soft timeout.
   *
   * A Router that has no such route (every one older than BL-152 AP-7) throws
   * here, `_safe` turns that into `{ok: false}`, and the caller does nothing —
   * which is the pre-AP-7 behaviour exactly.
   */
  async _fetchProfilesToken() {
    return await this._runtimeClient.getProfilesToken();
  }

  /**
   * Decide what one token answer means, and act on it exactly once.
   *
   * THE ONLY OPERATION ON A TOKEN IS EQUALITY. Nothing here parses it, orders
   * two of them, or reads anything out of its value; it is a digest whose
   * composition is the backend's business (`_profiles_token`).
   *
   * FAILURE IS SILENT, in every flavour — a 404 from an older Router, a
   * timeout, a malformed body. It is NOT treated as "nothing changed" (that
   * would be a claim) and NOT reported to the operator (a background probe
   * that cannot reach a route it was never promised is not a fault). The panel
   * behaves exactly as it did before this signal existed, which is the
   * behaviour the live workbench has today.
   */
  async _applyProfilesToken(result) {
    if (!result || result.ok !== true) return;
    const value = result.value;
    const token = value && typeof value.token === 'string' ? value.token.trim() : '';
    if (!token) return;

    // BASELINE. The first token establishes "unchanged" and says nothing —
    // announcing it would report every row on the page as newly adopted on
    // every page load.
    if (this._profilesToken === null) {
      this._profilesToken = token;
      return;
    }

    if (token === this._profilesToken) return;

    // The rows moved. ONE listing reload — this is the only place on the
    // 2 s loop that is allowed to ask for one, and it asks because something
    // actually changed, never on a timer.
    const before = this._profiles.slice();
    const replaced = await this.reloadProfiles();

    if (!replaced) {
      // The token is deliberately NOT advanced: the lane on screen is
      // known-old and the next cycle must try again rather than wait for the
      // next change. Announced once per episode so a persistently unreachable
      // listing does not become a message every 2 s.
      if (!this._profileReloadFailed) {
        this._profileReloadFailed = true;
        this._publishProfileChange({ reloadFailed: true });
      }
      return;
    }

    this._profileReloadFailed = false;
    this._profilesToken = token;
    this._publishProfileChange(rssDiffProfileLanes(before, this._profiles));
  }

  /** Stamp a change with its sequence number and tell the subscribers. */
  _publishProfileChange(change) {
    this._profileChange = {
      seq: ++this._profileChangeSeq,
      reloadFailed: change.reloadFailed === true,
      adopted: change.adopted || [],
      removed: change.removed || [],
      deployChanged: change.deployChanged || [],
    };
    this._notify();
  }

  /**
   * Lazily load the profile metadata lane if it is empty. Lets a consumer
   * hydrate profiles on demand without depending on a full hydrate().
   */
  async ensureProfiles() {
    if (Array.isArray(this._profiles) && this._profiles.length > 0) return;
    const r = await this._safe(() => this._runtimeClient.getProfiles(), 4000);
    if (r.ok) {
      this._profiles = r.value || [];
      this._notify();
    }
  }

  /**
   * Refetch the profile lane unconditionally. OPERATOR-TRIGGERED ONLY.
   *
   * `ensureProfiles` returns early on a non-empty lane, which is right for a
   * panel opening on a cache that is merely warm and wrong for Refresh: since
   * BL-152 AP-4 each entry carries a DEPLOY state derived from what the device
   * reported at that instant, so a lane held from page load can be arbitrarily
   * old while looking complete. Refresh means "look again", and this is the
   * looking.
   *
   * DELIBERATELY NOT ON A TIMER, and nothing here starts one. `/api/profiles`
   * now costs one bounded agent read per device per request, so a
   * periodic reload would turn the listing into de-facto device polling that
   * nobody asked for. The 2 s loop carries heavy + ollama status and must keep
   * carrying only that.
   *
   * Soft-guarded like every other read: a failure leaves the previous lane
   * standing rather than blanking the panel, and answers `false` so the caller
   * can say the list is unchanged.
   *
   * @returns {Promise<boolean>} whether the lane was replaced
   */
  async reloadProfiles() {
    const r = await this._safe(() => this._runtimeClient.getProfiles(), 4000);
    if (!r.ok) return false;
    this._profiles = r.value || [];
    this._notify();
    return true;
  }

  // ==========================================================================
  // Internal — snapshot construction
  // ==========================================================================

  _ensureSlotStates() {
    for (const { slot_id: slot } of this._slots) {
      if (!this._runtimeStates[slot]) {
        this._runtimeStates[slot] = {
          vllm: { ...RSS_DEFAULT_RUNTIME_STATE },
          tensorrt: { ...RSS_DEFAULT_RUNTIME_STATE },
          ollama: { ...RSS_DEFAULT_RUNTIME_STATE },
        };
      }
    }
  }

  /**
   * Apply the Heavy lane (global single slot). Clears any prior heavy runtime
   * state, then, if active, writes the owning slot+runtime as the live truth.
   */
  _applyHeavy(status) {
    this._updateTrial(status);
    // Reset heavy runtimes to OFF before re-attributing (a stop must not leave
    // a stale READY on the previously-owning runtime).
    for (const { slot_id: slot } of this._slots) {
      for (const rt of RSS_HEAVY_RUNTIMES) {
        const previous = this._runtimeStates[slot][rt];
        const stale = !status && previous?.activity && ['STARTING', 'CHECKING', 'WARMING', 'UNKNOWN'].includes(previous.state);
        this._runtimeStates[slot][rt] = stale
          ? { ...RSS_DEFAULT_RUNTIME_STATE, state: 'UNKNOWN', activity: 'Startup progress stale' }
          : { ...RSS_DEFAULT_RUNTIME_STATE, state: 'OFF' };
      }
    }

    if (!status) {
      // No status: the control axis is UNKNOWN, and every command is refused.
      // Fail closed — offering Start because we could not read the backend is
      // exactly the mistake the can_* flags exist to prevent.
      this._heavy = {
        state: 'UNKNOWN', activeRuntime: null, activeProfileId: null,
        healthChecks: null, lastError: null,
        controlState: 'UNKNOWN', readiness: 'UNKNOWN', instanceId: null,
        canStart: false, canStop: false, canRefresh: false,
      };
      this._prevHeavyState = 'UNKNOWN';
      return;
    }

    const state = status.state || 'UNKNOWN';
    const activeProfileId = status.active_profile_id || null;
    // Runtime comes from the DTO directly; fall back to the profile's runtime.
    let activeRuntime = status.active_runtime || null;
    if (!activeRuntime && activeProfileId) {
      const dto = this._profiles.find(p => p.profile_id === activeProfileId);
      activeRuntime = dto?.runtime || null;
    }

    this._heavy = {
      state,
      activeRuntime,
      activeProfileId,
      healthChecks: status.health_checks || null,
      lastError: status.last_error || null,
      // Control axis, passed through UNTOUCHED. Not defaulted,
      // not combined with `state`, not second-guessed: these are the backend's
      // answers and the UI renders them. `?? false` on the flags applies only
      // when the field is absent entirely (an older Router), and it fails
      // closed — an absent flag must never read as "offerable".
      controlState: status.control_state || 'UNKNOWN',
      readiness: status.readiness || 'UNKNOWN',
      instanceId: status.instance_id ?? null,
      canStart: status.can_start ?? false,
      canStop: status.can_stop ?? false,
      canRefresh: status.can_refresh ?? false,
      // The reason behind an UNRESOLVED scope. Backend-supplied
      // and null in every other state, so it is passed through with the same
      // discipline as the rest of the axis — not defaulted to a placeholder.
      controlDiagnostic: status.control_diagnostic ?? null,
    };

    // ERROR edge → one profiles refresh (metadata may have shifted). Independent
    // of attribution, so it fires whether or not the runtime is resolvable.
    this._maybeErrorEdgeRefresh(state);

    // Affirmed idle → leave runtimes OFF; the registry seed may still recover a
    // live runtime. A fresh idle re-arms the one-shot unknown-profile retry.
    if (RSS_HEAVY_IDLE_STATES.has(state)) {
      this._unknownProfileRetryDone = false;
      return;
    }

    // Only identifiers supplied by Heavy prove an active runtime. ERROR with
    // neither active_runtime nor active_profile_id is a failed/idle launch, not
    // an unattributable running process.
    const hasActiveEvidence = !!(status.active_runtime || activeProfileId);
    if (!hasActiveEvidence) return;

    // Resolve the active profile through the typed profile lane. The former
    // single-slot fallback guessed attribution from topology and converted
    // ERROR/no-profile into false UNKNOWN_RUNNING_PROFILE recovery.
    const profileDto = activeProfileId
      ? this._profiles.find(p => p.profile_id === activeProfileId)
      : null;
    if (!activeRuntime && profileDto) activeRuntime = profileDto.runtime || null;
    const runtimeOk = activeRuntime && RSS_HEAVY_RUNTIMES.includes(activeRuntime);
    const slot = profileDto?.client_id || null;

    if (!runtimeOk || !slot || !this._runtimeStates[slot]) {
      // Backend reports a running heavy runtime we cannot attribute to a
      // (slot, runtime). Emit UNKNOWN_RUNNING_PROFILE (never silently OFF, the
      // old force-OFF disease one level deeper) so the operator keeps a
      // recovery-stop control; trigger ONE profiles reload to try to resolve it.
      this._markUnknownRunningProfile();
      return;
    }

    // Clean attribution — a future unattributable episode may retry again.
    this._unknownProfileRetryDone = false;
    this._runtimeStates[slot][activeRuntime] = {
      state,
      profile: activeProfileId || '(loading...)',
      ...(typeof status.activity === 'string' && { activity: status.activity.slice(0, 600) }),
      healthChecks: status.health_checks || null,
      last_error: status.last_error || null,
    };
  }

  /**
   * Mark every heavy runtime UNKNOWN_RUNNING_PROFILE (the running runtime is
   * unattributable), then kick the one-shot profiles reload. Applied across all
   * slots — attribution failed precisely because we cannot pin the slot.
   */
  _markUnknownRunningProfile() {
    for (const { slot_id: slot } of this._slots) {
      for (const rt of RSS_HEAVY_RUNTIMES) {
        this._runtimeStates[slot][rt] = {
          state: 'UNKNOWN_RUNNING_PROFILE',
          profile: this._heavy.activeProfileId || null,
          healthChecks: null,
          last_error: null,
        };
      }
    }
    this._maybeRetryUnknownProfiles();
  }

  /**
   * Exactly ONE forced profiles reload per unattributable episode (not the lazy
   * ensureProfiles — the cache may be non-empty yet stale). On success, re-poll
   * so the next apply can attribute. No loop, no backoff; the latch is re-armed
   * only when the Heavy lane later resolves or goes idle.
   */
  _maybeRetryUnknownProfiles() {
    if (this._unknownProfileRetryDone) return;
    this._unknownProfileRetryDone = true;
    this._safe(() => this._runtimeClient.getProfiles(), 4000).then(r => {
      if (r.ok && Array.isArray(r.value)) {
        this._profiles = r.value;
        this._poll();
      }
    });
  }

  /**
   * ERROR-edge profiles refresh — exactly ONE forced reload when the Heavy lane
   * transitions INTO ERROR (never repeated while it stays ERROR). Symmetric to
   * the UNKNOWN_RUNNING_PROFILE one-shot; store-owned so the panel just
   * re-renders on the resulting notify. The old panel _errorRefreshRetries
   * intent, relocated here.
   */
  _maybeErrorEdgeRefresh(state) {
    const wasError = this._prevHeavyState === 'ERROR';
    this._prevHeavyState = state;
    if (state !== 'ERROR' || wasError) return; // edge only
    this._safe(() => this._runtimeClient.getProfiles(), 4000).then(r => {
      if (r.ok && Array.isArray(r.value)) {
        this._profiles = r.value;
        this._notify();
      }
    });
  }

  _applyOllama(active, models) {
    if (typeof active !== 'boolean') active = null;
    if (active !== this._ollama.active) this._ollamaEpisode += 1;
    // A model list with the daemon DOWN is unverifiable shadow state — the
    // daemon reports models only while running. Clear on inactive so nothing
    // stale survives the active->inactive edge; the re-armed latch refetches
    // on the next active edge. Models are never persisted across downtime.
    this._ollama = {
      active,
      models: active && Array.isArray(models) ? models : [],
    };
    for (const { slot_id: slot } of this._slots) {
      this._runtimeStates[slot].ollama = active === null
        ? { ...RSS_DEFAULT_RUNTIME_STATE, state: 'UNKNOWN' }
        : active
        ? { state: 'READY', profile: 'daemon', healthChecks: null, last_error: null }
        : { ...RSS_DEFAULT_RUNTIME_STATE, state: 'OFF' };
    }
  }

  /**
   * Fetch the installed Ollama models exactly ONCE per active-episode. The
   * 2s poll carries only daemon status, so on the inactive->active edge (or a
   * raced-empty hydrate) the model list must be pulled here. Re-armed when the
   * daemon leaves active; never loops while active. On success, updates the
   * models and notifies so consumers re-render the model dropdown.
   */
  _ensureOllamaModels() {
    if (!this._ollama.active) {
      this._ollamaModelsFetched = false;   // re-arm for the next active-episode
      return;
    }
    if (this._ollamaModelsFetched) return;
    this._ollamaModelsFetched = true;      // one-shot latch (set on attempt)
    const episode = this._ollamaEpisode;
    this._safe(() => this._heavyClient.ollamaModels(), 4000).then(r => {
      if (episode !== this._ollamaEpisode || !this._ollama.active) return;
      const models = (r.ok && r.value && r.value.models) || [];
      this._ollama = { active: this._ollama.active, models };
      this._notify();
    });
  }

  /**
   * Seed a slot's runtimes from the registry (clients/{slot}/status), bootstrap
   * only. Applies ONLY where the Heavy lane left the runtime idle (heavy wins).
   *
   * This no longer INVENTS a Heavy state. The old table mapped
   * registry RUNNING onto a UI-only sentinel that the backend never emits, to
   * paper over a cold Router that had lost track of a live runtime. That is now
   * the backend's own job: it re-acquires at startup and says RUNNING, and it
   * says UNRESOLVED on `control_state` when it could not settle the scope.
   * Seeding a phantom lifecycle state on top of that would be a second truth.
   *
   * What survives is the registry's own vocabulary, passed through unchanged:
   * a registry row that says RUNNING seeds RUNNING, LOADING seeds STARTING (the
   * registry's word for the same phase), ERROR seeds ERROR. No translation
   * invents a state that no producer emits.
   */
  _seedFromRegistry(slot, activeProfiles) {
    const seedState = { RUNNING: 'RUNNING', LOADING: 'STARTING', ERROR: 'ERROR' };
    for (const entry of activeProfiles) {
      const profileId = entry.profile_id;
      const dto = this._profiles.find(p => p.profile_id === profileId);
      const rt = dto?.runtime;
      if (!rt || !RSS_HEAVY_RUNTIMES.includes(rt)) continue;

      const current = this._runtimeStates[slot]?.[rt];
      // Heavy wins only where it genuinely attributed the runtime. An
      // UNKNOWN_RUNNING_PROFILE mark is NOT ownership — the registry may
      // resolve it to a concrete runtime, which is strictly better.
      const heavyOwnsIt = current && RSS_HEAVY_ATTRIBUTED_STATES.has(current.state);
      if (heavyOwnsIt) continue;

      const mapped = seedState[entry.runtime_status];
      if (!mapped) continue;
      this._runtimeStates[slot][rt] = {
        state: mapped,
        profile: profileId,
        healthChecks: null,
        last_error: null,
      };
    }
  }

  /**
   * Safety net (never writes localStorage): if a Heavy runtime is actually
   * running and differs from the current effectiveRuntime, repoint
   * effectiveRuntime at it so the UI controls the running runtime. Happy path
   * (preference == running) is a no-op.
   */
  _reconcileAll() {
    for (const { slot_id: slot } of this._slots) {
      this._reconcile(slot);
    }
  }

  _reconcile(slot) {
    const runningRt = RSS_HEAVY_RUNTIMES.find(
      rt => RSS_RECONCILE_STATES.has(this.getRuntimeState(slot, rt).state)
    );
    if (!runningRt && this._ollama.active === true && !this._heavy?.canStop) {
      this._effectiveRuntime[slot] = 'ollama';
    }
    if (!runningRt) return;
    if (this._effectiveRuntime[slot] !== runningRt) {
      this._effectiveRuntime[slot] = runningRt; // in-memory only — never persisted
    }
  }

  // ==========================================================================
  // Internal — soft request + race guard
  // ==========================================================================

  // Resolve once per attached READY incarnation. Productive status polling
  // must not become a device survey. A stale response cannot revive an old edge.
  _updateTrial(status) {
    const id = status?.state === 'RUNNING' && status.control_state === 'CONTROLLED'
      && status.readiness === 'READY' && !status.active_profile_id && !status.active_runtime
      && status.instance_id;
    if (!id || !this._heavyClient.trial) {
      this._trialRead = this._trial = null;
      return;
    }
    if (this._trialRead?.id === id) return;
    this._trial = null;
    const read = this._trialRead = { id };
    this._safe(() => this._heavyClient.trial(), 15000).then(({ value }) => {
      if (read !== this._trialRead) return;
      const live = value?.live;
      const assignment = value?.assignment_detail;
      if (value?.ready !== true || value.pending || value.occupancy !== 'TRIAL' || !value.model
          || live?.expected_instance_id !== id || live.client_id !== value.client_id
          || live.device_id !== value.device_id || !assignment?.runtime
          || !['device_id', 'client_id', 'profile_id', 'candidate_session_id', 'candidate_bundle_id']
            .every(k => live[k] && live[k] === assignment[k])) {
        this._trialRead = null;
        return;
      }
      this._trial = Object.freeze({ instance: Object.freeze({ ...live }),
        model: value.model, runtime: assignment.runtime });
      this._notify();
    });
  }

  /**
   * Await a request but never throw: resolves to {ok:true,value} on success,
   * {ok:false} on rejection, {ok:false,timedOut:true} on timeout.
   */
  async _safe(promiseFactory, ms) {
    const { setTimeout, clearTimeout } = this._timers;
    let timer = null;
    const timeout = new Promise(resolve => {
      timer = setTimeout(() => resolve({ ok: false, timedOut: true }), ms);
    });
    try {
      return await Promise.race([
        Promise.resolve()
          .then(promiseFactory)
          .then(value => ({ ok: true, value }))
          .catch(() => ({ ok: false })),
        timeout,
      ]);
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  /**
   * Monotone generation gate. Returns true if `gen` may be applied (it is the
   * newest seen); false if a newer generation was already applied (stale).
   */
  _canApply(gen) {
    if (gen < this._appliedGeneration) return false;
    this._appliedGeneration = gen;
    return true;
  }
}
