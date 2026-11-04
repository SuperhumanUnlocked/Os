// No fetch, no storage, no window/document globals. Final-path Runtime view (D2 port).
//
// PART 1 OF 2 (BL-185 AP-4b-runtime-1). This file carries the shell, the slot
// list, the store projection, profile/runtime selection, the overrides form
// and the launch preview. Start/Stop/Refresh/Redeploy, the Ollama daemon
// controls, the deploy axis and the feedback/sticky notices of commands are
// PART 2: they render as today's controls, DISABLED, with a visible part-2
// marker and no handlers.
//
// WHY a new owner instead of the served panel (panels/runtime-launch-*.js):
//   - the panel reaches window.serviceHub / window.RuntimeControlGating /
//     fetch / confirm / document directly; here every one of them is a port;
//   - its preview writes the result after the await without re-checking the
//     selection, so a slow answer for the PREVIOUS profile lands on the
//     current one and opens the Start gate for it (F185-04). Here each request
//     captures (activation, profile, sequence) and a stale answer is dropped;
//   - its KV-budget listener is attached at render time and only to an
//     enabled select, so the select that a later preview enables has no
//     listener until the next re-render (F185-20a). Here listeners are
//     delegated to the view root, so every rendered control is live;
//   - its async activate() keeps going after deactivate(); here every await
//     re-checks isCurrent(), and the single store subscription is taken
//     synchronously on the current activation (F185-03).
// The store stays the poll owner (runtime-status-store.js:594-600) and the
// sole owner of the `gepetto.rtl.*` keys (:8-10); this view owns no interval
// and no key, and persists only through the store's preference API.

// runtime-launch-panel.js:31.
export const RUNTIME_OPTIONS = ['vllm', 'tensorrt', 'ollama'];
const HEAVY_RUNTIMES = ['vllm', 'tensorrt'];
// runtime-launch-overrides.js:16, :18.
const PREVIEW_WITHOUT_SPEC_STATES = ['NOT_GENERATABLE', 'NOT_DEPLOYED'];
const CANONICAL_OVERRIDE_KEYS = ['kv_cache_budget'];
// runtime-launch-panel.js:1103-1105; runtime-launch-overrides.js:145.
export const RUNTIME_FEEDBACK_MS = 8000;
export const RUNTIME_OVERRIDE_DEBOUNCE_MS = 300;
// runtime-launch-renderer.js:483.
const REDEPLOY_BASE_TITLE = "Ship this client's whole profile bundle to its device";
// The visible part-2 marker (WO-AP-4b-runtime-1 M2).
export const RUNTIME_PART2_TEXT = 'Commands arrive in part 2 — not wired in this view.';
export const RUNTIME_PART2_DEPLOY_TEXT = 'Deploy state arrives in part 2.';

const ATTRIBUTED_RUNNING = ['READY', 'STARTING', 'CHECKING', 'WARMING'];

function _hostPlatform() {
  const host = globalThis;
  return {
    setTimeout: (fn, ms) => host.setTimeout(fn, ms),
    clearTimeout: (id) => host.clearTimeout(id),
    now: () => Date.now(),
    confirm: (text) => (typeof host.confirm === 'function' ? host.confirm(text) : false),
    // Part 1 reads no build marker (AP-4c), so nothing subscribes to it here.
    onVisibilityChange: () => () => {},
  };
}

// --- PURE helpers (transcribed) -------------------------------------------

/** runtime-launch-panel.js:337-343. */
export function mapProfiles(dtos) {
  return (dtos || []).map(dto => ({
    ...dto,
    id: dto.profile_id,
    display: dto.model_display_name || dto.profile_id,
  }));
}

/** runtime-launch-panel.js:1606-1612. */
export function toSlotPrefix(slotId) {
  if (typeof slotId !== 'string') return '?';
  const m = slotId.match(/^(internal|external)_(\d+)$/);
  if (!m) return slotId;
  return `${m[1] === 'internal' ? 'I' : 'E'}${m[2]}`;
}

/** runtime-launch-panel.js:1614-1616. */
export function runtimeLabel(rt) {
  return rt === 'vllm' ? 'vLLM' : rt === 'tensorrt' ? 'TensorRT' : 'Ollama';
}

/** runtime-launch-panel.js:1618-1645. */
export function smartStateText(state) {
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
    case 'RUNNING': return 'Running (re-acquired)';
    case 'STOPPING': return 'Stopping...';
    case 'UNKNOWN_RUNNING_PROFILE': return 'Running (profile unresolved)';
    case 'UNKNOWN': return 'Checking...';
    case 'ERROR': return state.last_error
      ? (state.last_error.length > 80 ? state.last_error.substring(0, 77) + '…' : state.last_error)
      : 'Error';
    default: return state.state || 'Unknown';
  }
}

/** runtime-launch-panel.js:1884-1898. */
export function lampClass(state) {
  switch (state) {
    case 'READY':
    case 'RUNNING': return 'lamp-ready';
    case 'STARTING':
    case 'CHECKING':
    case 'WARMING': return 'lamp-starting';
    case 'STOPPING': return 'lamp-stopping';
    case 'ERROR':
    case 'UNKNOWN_RUNNING_PROFILE': return 'lamp-error';
    case 'UNKNOWN': return 'lamp-unknown';
    default: return 'lamp-off';
  }
}

/** runtime-launch-renderer.js:446-466. */
export function activeProfileLabel(profileId, dto) {
  const id = profileId === null || profileId === undefined ? '' : String(profileId).trim();
  if (id === '(loading...)') return id;
  if (!id) return 'n/a';
  if (!dto) return id;
  const clean = (v) => (v === null || v === undefined ? '' : String(v).trim());
  const parts = [clean(dto.model_display_name) || id];
  const release = clean(dto.runtime_release);
  const image = clean(dto.container_image);
  if (release) parts.push(release);
  else if (image) parts.push(image);
  return parts.join(' · ');
}

/** runtime-launch-renderer.js:472-480. */
export function activeProfileTitle(dto) {
  const clean = (v) => (v === null || v === undefined ? '' : String(v).trim());
  const build = dto ? clean(dto.runtime_version) : '';
  const image = dto && clean(dto.runtime_release) ? clean(dto.container_image) : '';
  return [image ? `Image: ${image}` : '', build ? `Runtime build: ${build}` : '']
    .filter(Boolean).join(' · ');
}

/** runtime-launch-overrides.js:27-41. */
export function buildKvCacheBudgetChoices(ceiling, agentAllowed) {
  const cap = Number(ceiling);
  const allowed = Array.isArray(agentAllowed)
    ? agentAllowed.map(Number).filter(Number.isFinite)
    : [];
  if (!Number.isFinite(cap) || cap <= 0 || allowed.length === 0) return [];
  const start = Math.round(cap * 100);
  const floor = Math.ceil(Math.min(...allowed) * 100 - 1e-9);
  const choices = [];
  for (let value = start; value >= floor; value -= 10) choices.push(value / 100);
  return choices;
}

/** runtime-launch-overrides.js:53-66, as option data. */
export function kvCacheBudgetOptions(choices, selectedValue) {
  const selected = Number(selectedValue);
  const hasSelected = Number.isFinite(selected) && choices.some(v => Math.abs(v - selected) < 1e-9);
  const out = choices.map(v => ({
    value: v.toFixed(2),
    label: v.toFixed(2),
    selected: hasSelected && Math.abs(v - selected) < 1e-9,
  }));
  out.push({ value: '', label: 'Device Spec default', selected: !hasSelected });
  return out;
}

/**
 * The profile <option> data for one select (runtime-launch-renderer.js:771-787).
 * @returns {Array<{value: string, label: string, selected: boolean, title: string}>}
 */
export function profileOptions(profiles, selectedProfile, runtimeId) {
  const isOllama = runtimeId === 'ollama';
  return (profiles || []).map(p => {
    const release = (!isOllama && typeof p.runtime_release === 'string') ? p.runtime_release.trim() : '';
    const labelText = isOllama
      ? (p.display || p.id)
      : (p.model_display_name || p.profile_id) + (release ? ` · ${release}` : '');
    const worker = !isOllama && p.worker_capable === true;
    return {
      value: p.id,
      label: labelText + (worker ? ' \u{1F41D}' : ''),
      selected: p.id === selectedProfile,
      title: worker ? 'Worker-capable profile' : '',
    };
  });
}

// --------------------------------------------------------------------------

/**
 * Create the final-path Runtime view (part 1 of 2).
 *
 * @param {object} options
 * @param {object} options.runtimeStore  RuntimeStatusStore: subscribe (non-emitting), the
 *   projection getters and the preference API (the ONLY persistence path).
 * @param {{resolvePreview(profileId: string, overrides: object): Promise<object>}} options.heavyClient
 *   preview transport (runtime-launch-overrides.js:222). Part 2 adds load/stop/refresh/ollama*.
 * @param {{getClientSettings(): Promise<{clients?: object[]}>}} options.accessClient  slot list.
 * @param {object} [options.runtimeClient]  Redeploy transport, consumed in part 2.
 * @param {{decide(heavy: object, opts: object): object, explain(heavy: object, opts: object): string}} options.controlGating
 *   runtime-control-gating.js (a classic script, so injected).
 * @param {() => Promise<object>} options.loadSpecs  returns runtime_specs.v0.json (no fetch here).
 * @param {(id: string) => any} [options.navigate]
 * @param {object} [options.config]
 * @param {{setTimeout?: Function, clearTimeout?: Function, now?: () => number,
 *          confirm?: (text: string) => boolean,
 *          onVisibilityChange?: (fn: () => void) => () => void}} [options.platform]
 * @returns {{mount(root: any): void, activate(ctx: {isCurrent: () => boolean}): Promise<void>,
 *            deactivate(): void, dispose(): void}}  D2 view port.
 */
export function createRuntimeView({
  runtimeStore, heavyClient, accessClient, runtimeClient, controlGating, loadSpecs,
  navigate, config = {}, platform,
} = {}) {
  for (const name of ['subscribe', 'getProfiles', 'ensureProfiles', 'getRuntimeState',
    'getEffectiveRuntime', 'setManualRuntime', 'isSelectorLocked', 'getActiveHeavy', 'getOllama',
    'getStatusQuality', 'getSelectedProfile', 'setSelectedProfile', 'getOverrides', 'setOverrides',
    'getLastSuccess', 'setLastSuccess', 'getAccordionOpen', 'setAccordionOpen',
    'getParamGroupOpen', 'setParamGroupOpen', 'getPreference', 'isRunning', 'pokePoll']) {
    if (!runtimeStore || typeof runtimeStore[name] !== 'function') {
      throw new TypeError(`createRuntimeView: runtimeStore.${name} required`);
    }
  }
  if (!heavyClient || typeof heavyClient.resolvePreview !== 'function') {
    throw new TypeError('createRuntimeView: heavyClient.resolvePreview required');
  }
  if (!accessClient || typeof accessClient.getClientSettings !== 'function') {
    throw new TypeError('createRuntimeView: accessClient.getClientSettings required');
  }
  if (!controlGating || typeof controlGating.decide !== 'function'
      || typeof controlGating.explain !== 'function') {
    throw new TypeError('createRuntimeView: controlGating port required');
  }
  if (typeof loadSpecs !== 'function') {
    throw new TypeError('createRuntimeView: loadSpecs port required');
  }
  const p = Object.assign(_hostPlatform(), platform || {});
  const store = runtimeStore;

  let doc = null;
  let rootEl = null;          // #runtime-launch-container
  let mounted = false;
  let disposed = false;
  let isCurrent = null;       // the open activation's token
  let unsubscribe = null;
  let rendered = false;       // a render exists for the current activation
  const domListeners = [];
  const timeouts = new Set();
  const debounce = new Map(); // `${slot}-${rt}` -> timeout id
  let tooltip = null;

  // UI selection state (runtime-launch-panel.js:38-51). Kept across deactivate.
  let specs = null;
  let profiles = [];
  let clientSlots = [];
  const selectedProfiles = {};
  const overrideState = {};
  const lastSavedReadyProfile = {};
  const reconcileDismissed = {};
  const previewSeq = {};      // `${slot}-${rt}` -> monotone request number
  let lastStatusQuality = null;
  // Per-render element refs, keyed by slot. Rebuilt by renderContent().
  let refs = new Map();

  const _live = (token) => !disposed && Boolean(token) && token === isCurrent && token();
  const _active = () => _live(isCurrent);

  // --- DOM helpers ----------------------------------------------------------

  function h(tag, props = {}, ...children) {
    const node = doc.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else if (k === 'dataset') Object.assign(node.dataset, v);
      else if (k === 'attrs') for (const [a, av] of Object.entries(v)) node.setAttribute(a, av);
      else node[k] = v;
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(typeof child === 'string' ? doc.createTextNode(child) : child);
    }
    return node;
  }

  function _on(node, type, fn, capture = false) {
    node.addEventListener(type, fn, capture);
    domListeners.push([node, type, fn, capture]);
  }

  function _later(fn, ms) {
    const id = p.setTimeout(() => { timeouts.delete(id); fn(); }, ms);
    timeouts.add(id);
    return id;
  }

  function _cancel(id) {
    if (id === null || id === undefined) return;
    p.clearTimeout(id);
    timeouts.delete(id);
  }

  function _detach(node) {
    if (node && node.parentNode) node.parentNode.removeChild(node);
  }

  function _clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function _fillSelect(select, options) {
    _clear(select);
    for (const o of options) {
      const opt = h('option', { attrs: { value: o.value }, text: o.label });
      opt.value = o.value;
      if (o.title) opt.title = o.title;
      if (o.selected) { opt.selected = true; opt.setAttribute('selected', ''); }
      select.appendChild(opt);
    }
    const chosen = options.find(o => o.selected);
    if (chosen) select.value = chosen.value;
  }

  // --- data loading (runtime-launch-panel.js:403-520) ------------------------

  async function _loadClientSlots() {
    try {
      const data = await accessClient.getClientSettings();
      const clients = (data && data.clients) || [];
      return clients
        .filter(c => c.is_bound && c.visible_in_ui)
        .filter(c => typeof c.client_id === 'string' && c.client_id.startsWith('internal_'))
        .map(c => ({ slot_id: c.client_id, display_name: c.display_name }));
    } catch (e) {
      return [];
    }
  }

  async function _loadSpecs() {
    try {
      const loaded = await loadSpecs();
      return loaded && Array.isArray(loaded.runtimes) ? loaded : { version: 'error', runtimes: [] };
    } catch (e) {
      return { version: 'error', runtimes: [] };   // :483-485
    }
  }

  function _ensureSlotState() {
    for (const { slot_id: slot } of clientSlots) {
      if (!selectedProfiles[slot]) selectedProfiles[slot] = { vllm: null, tensorrt: null, ollama: null };
      if (!overrideState[slot]) {
        overrideState[slot] = {
          vllm: { kv_cache_budget: null, lastResolved: null, resolving: false },
          tensorrt: { kv_cache_budget: null, lastResolved: null, resolving: false },
        };
      }
      if (!lastSavedReadyProfile[slot]) lastSavedReadyProfile[slot] = { vllm: null, tensorrt: null };
    }
  }

  function _restorePersistedState() {
    for (const { slot_id: slot } of clientSlots) {
      const savedOllama = store.getSelectedProfile(slot, 'ollama');
      if (savedOllama) selectedProfiles[slot].ollama = savedOllama;
      for (const rt of HEAVY_RUNTIMES) {
        const saved = store.getSelectedProfile(slot, rt);
        if (saved) selectedProfiles[slot][rt] = saved;
        const parsed = store.getOverrides(slot, rt);
        if (parsed && parsed.kv_cache_budget !== undefined) {
          overrideState[slot][rt].kv_cache_budget = parsed.kv_cache_budget;
        }
      }
    }
  }

  function _initProfileSelections() {
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const ids = profiles.filter(x => x.runtime === rt && x.client_id === slot)
          .map(x => x.profile_id || x.id);
        if (ids.length === 0) continue;
        if (selectedProfiles[slot][rt] && ids.includes(selectedProfiles[slot][rt])) continue;
        const ls = store.getLastSuccess(slot, rt);
        selectedProfiles[slot][rt] = ls && ls.profileId && ids.includes(ls.profileId) ? ls.profileId : ids[0];
      }
      const models = store.getOllama().models || [];
      if (!selectedProfiles[slot].ollama && models.length > 0) {
        selectedProfiles[slot].ollama = models[0].id || models[0].display;
      }
    }
  }

  // --- overrides (runtime-launch-overrides.js) -------------------------------

  function _selectedDto(slot, rt) {
    const id = selectedProfiles[slot] && selectedProfiles[slot][rt];
    if (!id) return null;
    return profiles.find(x => x.profile_id === id) || null;
  }

  function _kvChoices(slot, rt, result) {
    const dto = _selectedDto(slot, rt);
    const allowed = result && result.ui_schema && result.ui_schema.constraints
      && result.ui_schema.constraints.kv_cache_budget
      ? result.ui_schema.constraints.kv_cache_budget.allowed : undefined;
    return buildKvCacheBudgetChoices(dto ? dto.kv_cache_budget_ui_max : undefined, allowed);
  }

  function getApiOverrides(slot, rt) {                       // :84-95
    const state = overrideState[slot] && overrideState[slot][rt];
    if (!state) return {};
    const out = {};
    for (const k of CANONICAL_OVERRIDE_KEYS) {
      if (state[k] !== null && state[k] !== undefined) out[k] = state[k];
    }
    return out;
  }

  function _persistOverrides(slot, rt) {                      // :168-177
    const state = overrideState[slot] && overrideState[slot][rt];
    if (!state) return;
    store.setOverrides(slot, rt, getApiOverrides(slot, rt));
  }

  function _sanitizeOverrideForProfileCeiling(slot, rt) {     // :68-78
    const state = overrideState[slot] && overrideState[slot][rt];
    const dto = _selectedDto(slot, rt);
    const ceiling = Number(dto ? dto.kv_cache_budget_ui_max : undefined);
    if (!state || state.kv_cache_budget === null || state.kv_cache_budget === undefined) return;
    if (!Number.isFinite(ceiling) || state.kv_cache_budget > ceiling) {
      state.kv_cache_budget = null;
      _persistOverrides(slot, rt);
    }
  }

  function _isPreviewPointless(slot, rt) {                    // :251-255
    if (rt === 'ollama') return false;
    const dto = _selectedDto(slot, rt);
    return Boolean(dto) && PREVIEW_WITHOUT_SPEC_STATES.includes(dto.deploy_state);
  }

  /** Debounced preview (:183-194), keyed per slot+runtime. */
  function triggerResolvePreview(slot, rt, ms) {
    const key = `${slot}-${rt}`;
    _cancel(debounce.get(key));
    debounce.delete(key);
    if (ms === 0) {
      executeResolvePreview(slot, rt);
      return;
    }
    debounce.set(key, _later(() => { debounce.delete(key); executeResolvePreview(slot, rt); }, ms));
  }

  /**
   * One preview request (:196-245) with the F185-04 fix: the answer is applied
   * only while this activation is current, the slot still selects the profile
   * it was asked for, and no newer request for the slot+runtime was sent.
   */
  async function executeResolvePreview(slot, rt) {
    const token = isCurrent;
    if (!_live(token)) return;
    const state = overrideState[slot] && overrideState[slot][rt];
    const profileId = selectedProfiles[slot] && selectedProfiles[slot][rt];
    if (!state || !profileId) return;

    if (_isPreviewPointless(slot, rt)) {                      // F152-27
      state.lastResolved = null;
      _updateResolvedUI(slot, rt);
      return;
    }

    const key = `${slot}-${rt}`;
    const seq = (previewSeq[key] || 0) + 1;
    previewSeq[key] = seq;
    const isLatest = () => previewSeq[key] === seq;
    const stillSelected = () => selectedProfiles[slot] && selectedProfiles[slot][rt] === profileId;

    state.resolving = true;
    _updateResolvingUI(slot, rt, true);
    const overrides = getApiOverrides(slot, rt);
    let result;
    let failure = null;
    try {
      result = await heavyClient.resolvePreview(profileId, overrides);
    } catch (e) {
      failure = e;
    }
    if (disposed) return;
    if (isLatest()) {
      state.resolving = false;
      if (_live(token)) _updateResolvingUI(slot, rt, false);
    }
    // Stale: another activation, another selected profile, or a newer request.
    if (!_live(token) || !stillSelected() || !isLatest()) return;

    if (failure) {
      showFeedback(slot, rt, 'error', `Preview failed: ${failure && failure.message}`);
      return;
    }
    state.lastResolved = result;
    _updateResolvedUI(slot, rt);
    if (result && result.status && result.status !== 'ok') {
      const detail = (result.errors || []).map(e => e && e.message).filter(Boolean).join('; ');
      showFeedback(slot, rt, 'warning', detail || 'Agent preview unavailable');
    }
  }

  function _updateResolvingUI(slot, rt, on) {                // :257-262
    const r = refs.get(slot);
    if (r && r.rt === rt && r.paramGroup) r.paramGroup.classList.toggle('resolving', on);
  }

  function _warningsNode(slot, rt) {                         // renderer :981-1001
    const state = overrideState[slot] && overrideState[slot][rt];
    const warnings = state && state.lastResolved && state.lastResolved.warnings;
    if (!warnings || !warnings.length) return null;
    return h('div', { class: 'warnings-container', id: `warnings-${slot}-${rt}` },
      warnings.map(w => {
        let content;
        if (w.code === 'CLAMPED') content = `⚠️ ${w.field}: ${w.from} → ${w.to} (${w.message || 'clamped to spec limit'})`;
        else if (w.code === 'AGENT_DEGRADED') content = `🔴 ${w.message}`;
        else content = `ℹ️ ${w.message || w.code}`;
        return h('div', { class: `warning-item warning-${String(w.code).toLowerCase()}`, text: content });
      }));
  }

  function _updateResolvedUI(slot, rt) {                     // :264-312
    const r = refs.get(slot);
    if (!r || r.rt !== rt) return;
    const state = overrideState[slot][rt];
    const result = state.lastResolved;
    if (r.kvSelect) {
      const choices = _kvChoices(slot, rt, result);
      const valid = Boolean(result) && result.status === 'ok' && result.validated === true && choices.length > 0;
      const hasOverride = state.kv_cache_budget !== null && state.kv_cache_budget !== undefined;
      const invalidSelection = Boolean(result) && result.status === 'ok' && hasOverride
        && (result.validated !== true || !choices.some(v => Math.abs(v - state.kv_cache_budget) < 1e-9));
      if (invalidSelection) {
        state.kv_cache_budget = null;
        _persistOverrides(slot, rt);
      }
      _fillSelect(r.kvSelect, kvCacheBudgetOptions(choices, state.kv_cache_budget));
      r.kvSelect.disabled = !valid;
      if (invalidSelection) {
        state.lastResolved = null;
        triggerResolvePreview(slot, rt, 0);
      }
    }
    const next = _warningsNode(slot, rt);
    if (r.warnings) _detach(r.warnings);
    r.warnings = next;
    if (next && r.params) r.params.appendChild(next);
  }

  // --- feedback (runtime-launch-panel.js:1118-1156, non-sticky only) ----------

  function showFeedback(slot, rt, type, message, title = '') {
    const r = refs.get(slot);
    if (!r || !r.accordion) return;
    if (!r.accordion.open) {
      r.accordion.open = true;
      store.setAccordionOpen(slot, true);
    }
    if (r.feedback) _detach(r.feedback);
    const fb = h('div', { class: `runtime-feedback feedback-${type}`, text: message });
    if (title) fb.title = title;
    r.feedback = fb;
    if (r.profileSelector && r.profileSelector.parentNode) {
      r.profileSelector.parentNode.insertBefore(fb, r.profileSelector.nextSibling);
    } else if (r.body) {
      r.body.insertBefore(fb, r.body.firstChild);
    }
    _later(() => { _detach(fb); if (r.feedback === fb) r.feedback = null; }, RUNTIME_FEEDBACK_MS);
  }

  // --- rendering (runtime-launch-renderer.js:281-979) ------------------------

  function _gateOpts(slot, rt) {
    // Part 1: nothing is in flight and the bundle signal is part 2; the
    // controls are disabled regardless. The deploy refusal is a pure DTO fact.
    return {
      stale: store.getStatusQuality() === 'UNKNOWN_STATUS_STALE',
      busy: new Set(),
      deployRefused: _isDeployRefused(slot, rt),
    };
  }

  function _isDeployRefused(slot, rt) {                      // panel :1221-1228
    if (rt === 'ollama') return false;
    const dto = _selectedDto(slot, rt);
    if (!dto || !('deploy_state' in dto)) return false;
    const s = dto.deploy_state;
    if (s === null || s === undefined) return false;
    return s !== 'DEPLOYED';
  }

  function _renderButtons(slot, rt) {                        // renderer :830-875 (part-2 stub)
    const heavy = store.getActiveHeavy();
    const opts = _gateOpts(slot, rt);
    const gate = controlGating.decide(heavy, opts);
    const why = controlGating.explain(heavy, opts);
    const btn = (id, cls, decision, extra = {}) => h('button',
      Object.assign({ id, class: cls, disabled: true, text: decision.label }, extra));
    return h('div', { class: 'runtime-buttons', title: why, dataset: { part: '2' } },
      btn(`btn-start-${slot}-${rt}`, 'btn-start', gate.start),
      btn(`btn-stop-${slot}-${rt}`, 'btn-stop', gate.stop),
      btn(`btn-refresh-${slot}-${rt}`, 'btn-refresh', gate.refresh),
      btn(`btn-redeploy-${slot}`, 'btn-redeploy', gate.redeploy, { title: REDEPLOY_BASE_TITLE }),
      h('span', { class: 'rtl-part2-marker', text: RUNTIME_PART2_TEXT }));
  }

  function _renderRuntimeSelector(slot) {                    // renderer :356-372
    const selected = store.getEffectiveRuntime(slot);
    const select = h('select', { id: `runtime-select-${slot}`, dataset: { slot } });
    _fillSelect(select, RUNTIME_OPTIONS.map(rt => ({
      value: rt, label: runtimeLabel(rt), selected: rt === selected,
    })));
    return {
      node: h('div', { class: 'runtime-selector' },
        h('label', { attrs: { for: `runtime-select-${slot}` }, text: 'Runtime:' }), select),
      select,
    };
  }

  function _profileRows(slot, rt) {
    if (rt === 'ollama') {
      return (store.getOllama().models || []).map(m => ({
        id: m.id || m.display, profile_id: m.id || m.display,
        display: m.display || m.id, runtime: 'ollama', client_id: slot,
      }));
    }
    return profiles.filter(x => x.runtime === rt && x.client_id === slot);
  }

  function _renderProfileDropdown(slot, rt) {                // renderer :789-828
    const isOllama = rt === 'ollama';
    const rows = _profileRows(slot, rt);
    const selectorId = `profile-select-${slot}-${rt}`;
    const select = h('select', { id: selectorId });
    if (rows.length === 0) {
      select.disabled = true;
      _fillSelect(select, [{ value: '', label: isOllama ? 'No models installed' : 'No profiles available' }]);
    } else {
      _fillSelect(select, profileOptions(rows, selectedProfiles[slot][rt], rt));
    }
    return {
      node: h('div', { class: 'profile-selector' },
        h('label', { attrs: { for: selectorId }, text: isOllama ? 'Model:' : 'Profile:' }), select),
      select,
    };
  }

  function _renderControlAxis(slot, rt) {                    // renderer :885-924
    const heavy = store.getActiveHeavy();
    if (!heavy) return null;
    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    const host = h('div', { class: 'control-axis', id: `control-axis-${slot}-${rt}` },
      h('span', { class: `control-state control-state-${String(control).toLowerCase()}`, text: control }),
      ' ',
      h('span', { class: 'control-readiness', text: `readiness: ${readiness}` }));
    if (heavy.instanceId) {
      const full = String(heavy.instanceId);
      host.appendChild(doc.createTextNode(' '));
      host.appendChild(h('span', {
        class: 'control-instance', title: full,
        text: `instance: ${full.length > 12 ? `${full.slice(0, 12)}…` : full}`,
      }));
    }
    if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
      host.appendChild(h('div', {
        class: 'control-diagnostic', title: heavy.controlDiagnostic, text: heavy.controlDiagnostic,
      }));
    }
    return host;
  }

  function _renderParamGroup(slot, rt, group, r) {           // renderer :936-979
    const state = overrideState[slot] && overrideState[slot][rt];
    const saved = store.getParamGroupOpen(slot, rt);
    const isOpen = saved !== null && saved !== undefined ? saved !== 'closed' : !group.collapsed;
    const list = h('div', { class: 'param-list' });
    for (const param of group.params || []) {
      const inputId = `${slot}-${rt}-${param.id}`;
      const result = state && state.lastResolved;
      const choices = _kvChoices(slot, rt, result);
      const select = h('select', { id: inputId, dataset: { paramId: param.id } });
      _fillSelect(select, kvCacheBudgetOptions(choices, state ? state[param.id] : null));
      select.disabled = !(result && result.status === 'ok' && result.validated === true && choices.length > 0);
      if (param.id === 'kv_cache_budget') r.kvSelect = select;
      const row = h('div', { class: 'param-row' },
        h('label', { attrs: { for: inputId }, text: param.label }), select);
      if (param.tooltip) {
        row.appendChild(h('span', {
          class: 'param-info', text: 'ⓘ',
          dataset: { tooltip: encodeURIComponent(JSON.stringify(param.tooltip)) },
        }));
      }
      list.appendChild(row);
    }
    const details = h('details', {
      class: `param-group${state && state.resolving ? ' resolving' : ''}`,
      id: `param-group-${slot}-${rt}`, open: isOpen,
    }, h('summary', { text: group.label }), list);
    if (!r.paramGroup) r.paramGroup = details;
    return details;
  }

  function _renderRuntimeBody(slot, rt, r) {                 // renderer :381-423
    const runtimeSpec = (specs.runtimes || []).find(x => x.id === rt);
    if (!runtimeSpec) return h('p', { class: 'empty-text', text: `Runtime "${rt}" not in specs` });
    const isOllama = rt === 'ollama';
    const state = store.getRuntimeState(slot, rt);
    const activeDto = state.profile ? profiles.find(x => x.profile_id === state.profile) : null;

    const dropdown = _renderProfileDropdown(slot, rt);
    r.profileSelector = dropdown.node;
    r.profileSelect = dropdown.select;
    r.profileValue = h('span', {
      class: 'profile-value', title: activeProfileTitle(activeDto),
      text: activeProfileLabel(state.profile, activeDto),
    });
    r.stateText = h('span', { class: 'state-text' });
    r.params = h('div', { class: 'runtime-params' },
      (runtimeSpec.groups || []).map(g => _renderParamGroup(slot, rt, g, r)));
    r.warnings = _warningsNode(slot, rt);
    if (r.warnings) r.params.appendChild(r.warnings);
    r.controlAxis = isOllama ? null : _renderControlAxis(slot, rt);

    return h('div', { class: 'runtime-body', dataset: { runtime: rt } },
      dropdown.node,
      isOllama ? null : h('div', { class: 'deploy-axis', id: `deploy-axis-${slot}-${rt}`, dataset: { part: '2' } },
        h('span', { class: 'rtl-part2-marker', text: RUNTIME_PART2_DEPLOY_TEXT })),
      h('div', { class: 'runtime-profile' }, 'Active Profile: ', r.profileValue),
      h('div', { class: 'runtime-state-display' }, r.stateText),
      r.controlAxis,
      isOllama ? h('div', { class: 'ollama-info' },
        h('span', { class: 'info-icon', text: 'ℹ️' }), ' ',
        h('span', { class: 'info-text', text: runtimeSpec.info_text || 'No configuration needed.' })) : null,
      r.params);
  }

  function _renderClientAccordion(entry) {                    // renderer :314-350
    const slot = entry.slot_id;
    const rt = store.getEffectiveRuntime(slot);
    const state = store.getRuntimeState(slot, rt);
    const r = { slot, rt };
    r.buttons = _renderButtons(slot, rt);
    const sel = _renderRuntimeSelector(slot);
    r.runtimeSelect = sel.select;
    r.body = h('div', { class: 'runtime-card-body' }, sel.node, _renderRuntimeBody(slot, rt, r));
    r.lamp = h('span', { class: `runtime-lamp ${lampClass(state.state)}` });
    r.title = h('span', {
      class: 'runtime-name', id: `rtl-title-${slot}`,
      text: `${toSlotPrefix(slot)} ${entry.display_name || slot}`,
    });
    r.accordion = h('details', {
      class: 'runtime-card-details', id: `rtl-accordion-${slot}`, open: store.getAccordionOpen(slot),
    }, h('summary', { class: 'runtime-header' }, r.lamp, ' ', r.title), r.body);
    r.card = h('div', {
      class: `runtime-card${state.state === 'UNKNOWN_RUNNING_PROFILE' ? ' recovery-unknown' : ''}`,
      dataset: { slot },
    }, r.buttons, r.accordion);
    refs.set(slot, r);
    return r.card;
  }

  function renderContent() {                                 // renderer :281-305
    if (!rootEl || !specs) return;
    _hideTooltip();
    refs = new Map();
    _clear(rootEl);
    if (clientSlots.length === 0) {
      rootEl.appendChild(h('div', { class: 'runtime-launch-content' },
        h('p', { class: 'empty-text', text: 'No bound clients' })));
      rendered = true;
      return;
    }
    rootEl.appendChild(h('div', { class: 'runtime-launch-content' },
      h('div', { class: 'runtime-cards' }, clientSlots.map(_renderClientAccordion))));
    rendered = true;
  }

  // --- projection (runtime-launch-panel.js:1342-1898) -----------------------

  function _syncSelectionsFromSnapshot() {                   // :348-368
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (!profileId || profileId === '(loading...)') continue;
        if (!ATTRIBUTED_RUNNING.includes(rs.state)) continue;
        if (selectedProfiles[slot][rt] !== profileId) {
          selectedProfiles[slot][rt] = profileId;
          const r = refs.get(slot);
          if (r && r.rt === rt && r.profileSelect) r.profileSelect.value = profileId;
          if (overrideState[slot] && overrideState[slot][rt]) executeResolvePreview(slot, rt);
        }
      }
    }
  }

  function _persistLastSuccessFromSnapshot() {               // :372-392
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const rs = store.getRuntimeState(slot, rt);
        const profileId = rs.profile;
        if (rs.state === 'READY' && profileId && profileId !== '(loading...)') {
          if (lastSavedReadyProfile[slot][rt] !== profileId) {
            store.setLastSuccess(slot, rt, { profileId, timestamp: p.now() });
            lastSavedReadyProfile[slot][rt] = profileId;
          }
        } else if (rs.state !== 'READY') {
          lastSavedReadyProfile[slot][rt] = null;
        }
      }
    }
  }

  function _updateLamps() {                                  // :1517-1546
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const rt = store.getEffectiveRuntime(slot);
      if (!rt) continue;
      const state = store.getRuntimeState(slot, rt);
      r.lamp.className = `runtime-lamp ${lampClass(state.state)}`;
      if (r.profileValue) {
        const dto = state.profile ? profiles.find(x => x.profile_id === state.profile) : null;
        const badge = dto && dto.worker_capable ? ' \u{1F41D}' : '';
        r.profileValue.textContent = activeProfileLabel(state.profile, dto) + badge;
        r.profileValue.title = activeProfileTitle(dto);
      }
    }
  }

  function _updateStateDisplay() {                           // :1548-1568
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      const rt = store.getEffectiveRuntime(slot);
      if (!r || !rt || !r.stateText) continue;
      r.stateText.textContent = smartStateText(store.getRuntimeState(slot, rt));
    }
  }

  function _updateProfileDropdowns() {                       // :1370-1408
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      for (const rt of HEAVY_RUNTIMES) {
        if (!r || r.rt !== rt || !r.profileSelect) continue;
        const select = r.profileSelect;
        const rows = profiles.filter(x => x.runtime === rt && x.client_id === slot);
        const ids = rows.map(x => x.profile_id || x.id);
        const current = selectedProfiles[slot][rt] || null;
        let chosen = current && ids.includes(current) ? current : null;
        if (!chosen && ids.length) {
          const ls = store.getLastSuccess(slot, rt);
          chosen = ls && ls.profileId && ids.includes(ls.profileId) ? ls.profileId : ids[0];
        }
        const options = rows.length
          ? profileOptions(rows, chosen, rt)
          : [{ value: '', label: 'No profiles available' }];
        const signature = `${chosen || ''}|${JSON.stringify(options)}`;
        if (select.dataset.profileSig !== signature) {
          _fillSelect(select, options);
          if (!rows.length) select.disabled = true;
          if (chosen) select.value = chosen;
          select.dataset.profileSig = signature;
        }
        if (chosen !== current) {
          selectedProfiles[slot][rt] = chosen;
          if (chosen) store.setSelectedProfile(slot, rt, chosen);
          const ov = overrideState[slot] && overrideState[slot][rt];
          if (ov && chosen) {
            ov.lastResolved = null;
            executeResolvePreview(slot, rt);
          }
        }
      }
    }
  }

  function _updateButtonStates() {                           // :1661-1737 (controls stay disabled)
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      if (r.runtimeSelect) r.runtimeSelect.disabled = store.isSelectorLocked(slot);
      const rt = r.rt;
      const heavy = store.getActiveHeavy();
      const opts = _gateOpts(slot, rt);
      const gate = controlGating.decide(heavy, opts);
      r.buttons.title = controlGating.explain(heavy, opts);
      const labels = [['start', gate.start], ['stop', gate.stop], ['refresh', gate.refresh]];
      for (const [name, decision] of labels) {
        const node = _buttonNode(r, `btn-${name}-${slot}-${rt}`);
        if (node) { node.disabled = true; node.textContent = decision.label; }
      }
      const redeploy = _buttonNode(r, `btn-redeploy-${slot}`);
      if (redeploy) { redeploy.disabled = true; redeploy.textContent = gate.redeploy.label; }
      if (r.profileSelect) {
        const state = store.getRuntimeState(slot, rt).state;
        r.profileSelect.disabled = rt === 'ollama' ? false : !['OFF', 'STOPPED', 'ERROR'].includes(state);
      }
    }
    _updateControlAxisDisplay();
  }

  function _buttonNode(r, id) {
    for (const child of r.buttons.childNodes || []) if (child.id === id) return child;
    return null;
  }

  function _updateControlAxisDisplay() {                     // :1746-1803
    const heavy = store.getActiveHeavy();
    const control = heavy.controlState || 'UNKNOWN';
    const readiness = heavy.readiness || 'UNKNOWN';
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      const host = r && r.controlAxis;
      if (!host) continue;
      const [stateEl, , readyEl] = host.childNodes;
      stateEl.textContent = control;
      stateEl.className = `control-state control-state-${String(control).toLowerCase()}`;
      readyEl.textContent = `readiness: ${readiness}`;
      let inst = null;
      let diag = null;
      for (const c of host.childNodes) {
        if (c.className === 'control-instance') inst = c;
        if (c.className === 'control-diagnostic') diag = c;
      }
      const full = heavy.instanceId ? String(heavy.instanceId) : '';
      if (full) {
        if (!inst) {
          host.insertBefore(doc.createTextNode(' '), diag);
          inst = h('span', { class: 'control-instance' });
          host.insertBefore(inst, diag);
        }
        inst.textContent = `instance: ${full.length > 12 ? `${full.slice(0, 12)}…` : full}`;
        inst.title = full;
        inst.hidden = false;
      } else if (inst) {
        inst.hidden = true;
      }
      if (control === 'UNRESOLVED' && heavy.controlDiagnostic) {
        if (!diag) { diag = h('div', { class: 'control-diagnostic' }); host.appendChild(diag); }
        diag.textContent = heavy.controlDiagnostic;
        diag.title = heavy.controlDiagnostic;
      } else if (diag) {
        _detach(diag);
      }
    }
  }

  function _updateAccordionTitles() {                        // :1578-1601
    for (const { slot_id: slot, display_name } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const base = `${toSlotPrefix(slot)} ${display_name || slot}`;
      const activeRt = RUNTIME_OPTIONS.find(rt => {
        const s = store.getRuntimeState(slot, rt).state;
        return s && !['OFF', 'STOPPED', 'UNKNOWN', 'UNKNOWN_RUNNING_PROFILE'].includes(s);
      });
      r.title.textContent = activeRt ? `${base} · ${runtimeLabel(activeRt)}` : base;
    }
  }

  function _noticeContent(parts) {
    return h('span', {}, parts.map(x => (typeof x === 'string' ? x : h('strong', { text: x.strong }))));
  }

  function _updateCardNotices() {                            // :1814-1882
    const stale = store.getStatusQuality() === 'UNKNOWN_STATUS_STALE';
    const heavy = store.getActiveHeavy();
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r) continue;
      const effRt = store.getEffectiveRuntime(slot);
      const effState = store.getRuntimeState(slot, effRt).state;
      r.card.classList.toggle('recovery-unknown', effState === 'UNKNOWN_RUNNING_PROFILE');

      let parts = null;
      let dismissable = false;
      if (stale) {
        parts = ['⚠️ Runtime status unavailable (stale) — controls disabled until it recovers.'];
      } else if (heavy.controlState === 'UNRESOLVED') {
        parts = ['⚠️ The Heavy scope is unresolved — Start is refused. Use ', { strong: 'Refresh' },
          ' to re-observe, or ', { strong: 'Stop' }, '.'];
      } else if (heavy.controlState === 'RECONCILING') {
        parts = ['ℹ️ Startup reconciliation has not concluded — controls stay refused until the scope is known.'];
      } else if (effState === 'UNKNOWN_RUNNING_PROFILE') {
        parts = ['⚠️ A runtime is running but its profile is unresolved.'];
      } else {
        const pref = store.getPreference(slot);
        if (pref && pref !== effRt && store.isRunning(slot, effRt) && !reconcileDismissed[slot]) {
          parts = ['✅ Running instance restored.'];
          dismissable = true;
        } else {
          const other = RUNTIME_OPTIONS.find(rt => rt !== effRt && store.isRunning(slot, rt));
          if (other) parts = [`ℹ️ ${runtimeLabel(other)} is still running — select it to stop.`];
        }
      }

      const key = parts ? JSON.stringify([parts, dismissable]) : '';
      if (!parts) {
        if (r.notice) { _detach(r.notice); r.notice = null; r.noticeKey = ''; }
        continue;
      }
      if (r.noticeKey === key) continue;
      if (!r.notice) {
        r.notice = h('div', { class: 'rtl-card-notice', dataset: { slot } });
        r.card.insertBefore(r.notice, r.card.firstChild);
      }
      _clear(r.notice);
      r.notice.appendChild(_noticeContent(parts));
      if (dismissable) {
        r.notice.appendChild(doc.createTextNode(' '));
        r.notice.appendChild(h('button', {
          class: 'rtl-notice-dismiss', type: 'button', text: '×', dataset: { slot },
          attrs: { 'aria-label': 'Dismiss' },
        }));
      }
      r.noticeKey = key;
    }
  }

  function _updateOllamaDropdown() {                         // :1468-1515
    for (const { slot_id: slot } of clientSlots) {
      const r = refs.get(slot);
      if (!r || r.rt !== 'ollama' || !r.profileSelect) continue;
      const select = r.profileSelect;
      const ollama = store.getOllama();
      let options;
      let disabled;
      let value = '';
      if (!ollama.active) {
        options = [{ value: '', label: 'Ollama stopped' }];
        disabled = true;
      } else {
        const models = ollama.models || [];
        if (models.length === 0) {
          options = [{ value: '', label: 'No models installed' }];
          disabled = true;
        } else {
          const ids = models.map(m => m.id || m.display);
          const remembered = selectedProfiles[slot].ollama || store.getSelectedProfile(slot, 'ollama');
          const chosen = remembered && ids.includes(remembered) ? remembered : ids[0];
          selectedProfiles[slot].ollama = chosen;
          value = chosen;
          disabled = false;
          options = models.map(m => ({
            value: m.id || m.display, label: m.display || m.id, selected: (m.id || m.display) === chosen,
          }));
        }
      }
      const signature = `${disabled ? 'd' : 'e'}|${value}|${JSON.stringify(options)}`;
      if (select.dataset.ollamaSig !== signature) {
        _fillSelect(select, options);
        if (value) select.value = value;
        select.dataset.ollamaSig = signature;
      }
      select.disabled = disabled;
    }
  }

  function _renewResolvePreviews() {                         // :1441-1452
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) {
        const state = overrideState[slot] && overrideState[slot][rt];
        if (!state || !selectedProfiles[slot][rt]) continue;
        state.lastResolved = null;
        executeResolvePreview(slot, rt);
      }
    }
  }

  function _renewPreviewsOnRecovery() {                      // :1422-1432
    const quality = store.getStatusQuality();
    const wasStale = lastStatusQuality === 'UNKNOWN_STATUS_STALE';
    lastStatusQuality = quality;
    if (wasStale && quality !== 'UNKNOWN_STATUS_STALE') _renewResolvePreviews();
  }

  function updateUI() {                                      // :1342-1356 (part-1 subset)
    if (!rendered || !_active()) return;
    _updateLamps();
    _updateStateDisplay();
    _updateProfileDropdowns();
    _updateButtonStates();
    _updateAccordionTitles();
    _updateCardNotices();
    _updateOllamaDropdown();
    _renewPreviewsOnRecovery();
  }

  function _onSnapshot(token) {                              // :201-212 (no announcer: part 2)
    if (!_live(token) || !rendered) return;
    profiles = mapProfiles(store.getProfiles());
    _syncSelectionsFromSnapshot();
    _persistLastSuccessFromSnapshot();
    updateUI();
  }

  // --- operator input (delegated; panel :524-566, overrides :131-166) --------

  function handleRuntimeSelect(slot, runtime) {
    if (!RUNTIME_OPTIONS.includes(runtime)) return;
    store.setManualRuntime(slot, runtime);
    if (!_active()) return;
    renderContent();
    updateUI();
    if (HEAVY_RUNTIMES.includes(runtime) && selectedProfiles[slot] && selectedProfiles[slot][runtime]) {
      executeResolvePreview(slot, runtime);
    }
  }

  function handleProfileChange(slot, rt, value) {
    selectedProfiles[slot][rt] = value;
    store.setSelectedProfile(slot, rt, value);
    if (overrideState[slot] && overrideState[slot][rt]) {
      _sanitizeOverrideForProfileCeiling(slot, rt);
      overrideState[slot][rt].lastResolved = null;
      executeResolvePreview(slot, rt);
    }
    updateUI();
  }

  function handleLowLevelChange(slot, rt, paramId, target) {
    let value;
    if (target.type === 'checkbox') value = target.checked;
    else value = target.value !== '' ? parseFloat(target.value) : null;
    overrideState[slot][rt][paramId] = value;
    _persistOverrides(slot, rt);
    triggerResolvePreview(slot, rt, RUNTIME_OVERRIDE_DEBOUNCE_MS);
  }

  function _slotOf(target, field) {
    for (const [slot, r] of refs) if (r[field] === target) return slot;
    return null;
  }

  function _onChange(event) {
    if (!_active()) return;
    const t = event.target;
    let slot = _slotOf(t, 'runtimeSelect');
    if (slot) { handleRuntimeSelect(slot, t.value); return; }
    slot = _slotOf(t, 'profileSelect');
    if (slot) { handleProfileChange(slot, refs.get(slot).rt, t.value); return; }
    slot = _slotOf(t, 'kvSelect');
    if (slot) handleLowLevelChange(slot, refs.get(slot).rt, 'kv_cache_budget', t);
  }

  function _onToggle(event) {                                // panel :1902-1934
    const t = event.target;
    let slot = _slotOf(t, 'accordion');
    if (slot) { store.setAccordionOpen(slot, t.open); return; }
    slot = _slotOf(t, 'paramGroup');
    if (slot) store.setParamGroupOpen(slot, refs.get(slot).rt, t.open);
  }

  function _onClick(event) {
    const t = event.target;
    if (!t || !t.classList || !t.classList.contains('rtl-notice-dismiss')) return;
    const slot = t.dataset && t.dataset.slot;
    const r = slot && refs.get(slot);
    if (!r) return;
    reconcileDismissed[slot] = true;
    if (r.notice) _detach(r.notice);
    r.notice = null;
    r.noticeKey = '';
  }

  // --- tooltips (panel :1938-1997), body overlay owned by the view -------------

  function _onMouseEnter(event) {
    const t = event.target;
    if (!t || !t.classList || !t.classList.contains('param-info')) return;
    const raw = t.dataset && t.dataset.tooltip;
    if (!raw) return;
    let data;
    try { data = JSON.parse(decodeURIComponent(raw)); } catch (e) { return; }
    _hideTooltip();
    const line = (label, value) => h('p', {}, h('strong', { text: `${label}:` }), ` ${value || ''}`);
    tooltip = h('div', { class: 'param-tooltip', id: 'active-tooltip' },
      line('What', data.what), line('Tradeoff', data.tradeoff), line('When', data.when));
    doc.body.appendChild(tooltip);
    if (typeof t.getBoundingClientRect === 'function') {
      const rect = t.getBoundingClientRect();
      tooltip.style.top = `${rect.bottom + 8}px`;
      tooltip.style.left = `${rect.left}px`;
    }
  }

  function _hideTooltip() {
    if (tooltip) _detach(tooltip);
    tooltip = null;
  }

  // --- D2 port -----------------------------------------------------------

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;
    rootEl = h('div', { id: 'runtime-launch-container' });   // panel :105-107
    root.appendChild(rootEl);
    _on(rootEl, 'change', _onChange);
    _on(rootEl, 'toggle', _onToggle, true);                    // toggle does not bubble
    _on(rootEl, 'click', _onClick);
    _on(rootEl, 'mouseenter', _onMouseEnter, true);
    _on(rootEl, 'mouseleave', _hideTooltip, true);
  }

  async function activate(ctx = {}) {                        // panel :118-171
    const token = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !token()) return;          // late activation: nothing
    if (isCurrent) return;                                 // idempotent: one subscription
    isCurrent = token;
    rendered = false;
    // ONE subscription, taken now on the current activation. subscribe() does
    // not emit (D6); snapshots before the first render are ignored.
    unsubscribe = store.subscribe(() => _onSnapshot(token));

    const slots = await _loadClientSlots();
    if (!_live(token)) return;
    clientSlots = slots;
    _ensureSlotState();
    const loaded = await _loadSpecs();
    if (!_live(token)) return;
    specs = loaded;
    try {
      await store.ensureProfiles();
    } catch (e) {
      // keep whatever lane the store holds
    }
    if (!_live(token)) return;
    profiles = mapProfiles(store.getProfiles());
    _restorePersistedState();
    _initProfileSelections();
    for (const { slot_id: slot } of clientSlots) {
      for (const rt of HEAVY_RUNTIMES) _sanitizeOverrideForProfileCeiling(slot, rt);
    }
    renderContent();
    store.pokePoll();                                      // :147
    updateUI();
    for (const { slot_id: slot } of clientSlots) {           // :163-170
      const rt = store.getEffectiveRuntime(slot);
      if (HEAVY_RUNTIMES.includes(rt) && selectedProfiles[slot][rt]) executeResolvePreview(slot, rt);
    }
  }

  function deactivate() {                                    // panel :173-195
    // Safe whether or not activate() ran or finished; form state stays.
    isCurrent = null;
    if (unsubscribe) unsubscribe();
    unsubscribe = null;
    debounce.forEach((id) => _cancel(id));
    debounce.clear();
    timeouts.forEach((id) => p.clearTimeout(id));
    timeouts.clear();
    for (const slot of Object.keys(overrideState)) {
      for (const rt of HEAVY_RUNTIMES) overrideState[slot][rt].resolving = false;
    }
    _hideTooltip();
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    domListeners.forEach(([node, type, fn, capture]) => node.removeEventListener(type, fn, capture));
    domListeners.length = 0;
    _detach(rootEl);
    refs = new Map();
  }

  void runtimeClient; void navigate; void config;
  return { mount, activate, deactivate, dispose };
}
