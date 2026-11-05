// App-owned status summary (BL-185 AP-5a): the header's dots and pending badge.
//
// WHY: one status truth, no view-owned polls. Before the ESM cutover, main.js
// ran its own 30 s Router + Access health timer and a 10 s badge timer, and it
// published `window.lastAccessStatus` for Governance (main.js:136-156 at
// 0fa86482). The badge added raw list lengths at a 200 limit the server caps
// at 100 (F185-18), so a truncated page read as an exact count. This module
// replaces that with ONE app-level owner:
//   - Router and Runtime come from the ONE RuntimeStatusStore snapshot, read
//     with the same predicates the views use (no second Router/Heavy poll);
//   - Access comes from a health read at mount and every 30 s;
//   - the badge reads the write list at PENDING_WRITE_LIMIT plus the session
//     requests every 10 s, through classifyWritePendingList, and states what
//     Governance states: a count, `N+` or `?`, never a fabricated 0;
//   - `accessStatus` is a subscribable port; entry.js threads `get` into the
//     shared view platform, so Governance needs no global.
// A hidden tab skips every read but keeps both cadences; becoming visible
// reads at once. The module touches the DOM only through the `root` passed
// to mount(), and time only through `platform`.

import { PENDING_WRITE_LIMIT, classifyWritePendingList } from '../shared/pending-contract.js';
import { isChatReady } from './factories.js';

export const ACCESS_HEALTH_POLL_MS = 30000;   // main.js:136
export const PENDING_BADGE_POLL_MS = 10000;   // main.js:137

// index.html header ids; base.css colours `.status-dot.{online,offline,loading}`.
export const ROUTER_DOT_ID = 'router-status';
export const ACCESS_DOT_ID = 'access-status';
export const PENDING_BADGE_ID = 'pending-badge';

const QUALITY_INIT = 'INIT';
const QUALITY_STALE = 'UNKNOWN_STATUS_STALE';
const HEAVY_IDLE = ['STOPPED', 'OFF', 'UNKNOWN'];

/**
 * Router dot from the store snapshot. The store reaches the Router through
 * `/router/api/heavy/status` on every hydrate and poll; `statusQuality` is the
 * outcome of that read, and UNKNOWN_STATUS_STALE is exactly the "stale"
 * predicate the Runtime view gates its controls on (runtime-view.js `_gateOpts`).
 *
 * @param {object|null} snapshot RuntimeStatusStore#getSnapshot()
 * @returns {{state: 'online'|'offline'|'loading', reason: string}}
 */
export function routerDotFromSnapshot(snapshot) {
  const quality = snapshot && snapshot.statusQuality;
  if (!quality || quality === QUALITY_INIT) return { state: 'loading', reason: 'waiting for the first status read' };
  if (quality === QUALITY_STALE) return { state: 'offline', reason: 'runtime status could not be read through the Router' };
  return { state: 'online', reason: '' };
}

/**
 * Runtime state from the store snapshot: online when the Chat lamp would say
 * READY (factories.js `isChatReady`, i.e. chat-view.js `_deriveStatus`).
 *
 * @param {object|null} snapshot RuntimeStatusStore#getSnapshot()
 * @returns {{state: 'online'|'offline'|'loading', reason: string}}
 */
export function runtimeDotFromSnapshot(snapshot) {
  const router = routerDotFromSnapshot(snapshot);
  if (router.state !== 'online') return router;
  const heavy = snapshot.heavy || {};
  if (isChatReady(snapshot)) {
    const heavyActive = heavy.state && !HEAVY_IDLE.includes(heavy.state);
    return { state: 'online', reason: heavyActive ? `Heavy ${heavy.state}` : 'Ollama active' };
  }
  if (heavy.state && !HEAVY_IDLE.includes(heavy.state)) return { state: 'loading', reason: `Heavy ${heavy.state}` };
  return { state: 'offline', reason: 'no runtime is active' };
}

/**
 * The badge from both pending sources, worded as Governance words its count
 * (governance-view.js `_summaryText`), so the badge and the list agree.
 *
 * @param {object|null} writeCls classifyWritePendingList(...) result, or null when that read failed
 * @param {boolean} sessionOk    the session-requests read succeeded
 * @param {number} sessionCount  session requests read (0 when !sessionOk)
 * @returns {{completeness: 'complete'|'possibly_truncated'|'unknown', text: string, hidden: boolean}}
 */
export function pendingBadgeFrom(writeCls, sessionOk, sessionCount) {
  const sessions = sessionOk ? sessionCount : 0;
  if (!writeCls || writeCls.completeness === 'unknown') {
    return { completeness: 'unknown', text: '?', hidden: false };
  }
  if (writeCls.completeness === 'possibly_truncated') {
    return { completeness: 'possibly_truncated', text: `${writeCls.minimumCount + sessions}+`, hidden: false };
  }
  if (!sessionOk) {
    return { completeness: 'possibly_truncated', text: `${writeCls.minimumCount}+`, hidden: false };
  }
  const total = writeCls.minimumCount + sessions;
  return { completeness: 'complete', text: String(total), hidden: total === 0 };
}

function _required(name, value, methods) {
  for (const m of methods) {
    if (!value || typeof value[m] !== 'function') {
      throw new Error(`createStatusSummary: ${name}.${m} is required`);
    }
  }
}

function _byId(root, id) {
  if (!root) return null;
  if (typeof root.querySelector === 'function') return root.querySelector(`#${id}`);
  return null;
}

/**
 * Create the header status owner.
 *
 * @param {object} options
 * @param {{getSnapshot: () => object, subscribe: (fn: Function) => () => void}} options.runtimeStore
 *   the one RuntimeStatusStore; its subscribe does not emit on subscribe (D6)
 * @param {{health: () => Promise<object>, listPending: (limit: number) => Promise<object>,
 *          getSessionRequests: () => Promise<object>}} options.accessClient
 * @param {{setInterval: Function, clearInterval: Function, isVisible?: () => boolean,
 *          onVisibilityChange?: (fn: (visible: boolean) => void) => () => void}} options.platform
 * @param {object} [options.config] the shared config (read nothing today; the cadences are fixed)
 * @param {() => void} [options.onOpenPending] called when the badge is clicked (main.js:146-152)
 * @returns {{mount(root: object|null): void,
 *            getSnapshot(): {router: object, runtime: object, access: object, pending: object},
 *            subscribe(listener: (snapshot: object) => void): () => void,
 *            accessStatus: {get(): ('online'|'offline'|null), subscribe(listener: (status: string|null) => void): () => void},
 *            dispose(): void}}
 *   `mount(null)` still reads (Governance needs the Access status); it paints nothing.
 */
export function createStatusSummary({ runtimeStore, accessClient, platform, config = {}, onOpenPending } = {}) {
  _required('runtimeStore', runtimeStore, ['getSnapshot', 'subscribe']);
  _required('accessClient', accessClient, ['health', 'listPending', 'getSessionRequests']);
  _required('platform', platform, ['setInterval', 'clearInterval']);
  void config;

  const isVisible = typeof platform.isVisible === 'function' ? () => platform.isVisible() : () => true;
  const listeners = new Set();
  const accessListeners = new Set();
  const state = {
    router: { state: 'loading', reason: 'waiting for the first status read' },
    runtime: { state: 'loading', reason: 'waiting for the first status read' },
    access: { state: 'loading', reason: 'waiting for the first health read' },
    // Before the first read nothing is known: shown as unknown, never as 0.
    pending: { completeness: 'unknown', text: '?', hidden: false },
  };
  let el = null;
  let mounted = false;
  let disposed = false;
  let accessTimer = null;
  let badgeTimer = null;
  let offStore = () => {};
  let offVisibility = () => {};
  let accessInFlight = false;
  let badgeInFlight = false;
  let lastKey = '';

  function getSnapshot() {
    return {
      router: { ...state.router },
      runtime: { ...state.runtime },
      access: { ...state.access },
      pending: { ...state.pending },
    };
  }

  function accessValue() {
    return state.access.state === 'loading' ? null : state.access.state;
  }

  function _paintDot(dot, label, s) {
    if (!dot) return;
    dot.className = `status-dot ${s.state}`;
    dot.title = s.reason ? `${label}: ${s.state} — ${s.reason}` : `${label}: ${s.state}`;
    dot.setAttribute('data-state', s.state);
    dot.setAttribute('data-reason', s.reason);
  }

  function _paint() {
    if (!el) return;
    _paintDot(el.router, 'Router', state.router);
    _paintDot(el.access, 'Access', state.access);
    if (el.root && typeof el.root.setAttribute === 'function') {
      // No runtime dot exists in today's markup (AP-5b); the state is still
      // published for it, on the header root.
      el.root.setAttribute('data-runtime-state', state.runtime.state);
      el.root.setAttribute('data-runtime-reason', state.runtime.reason);
    }
    if (el.badge) {
      const p = state.pending;
      el.badge.textContent = p.text;
      el.badge.style.display = p.hidden ? 'none' : 'inline';
      el.badge.setAttribute('data-completeness', p.completeness);
      el.badge.title = p.completeness === 'unknown'
        ? 'Pending requests could not be read'
        : (p.completeness === 'possibly_truncated' ? 'Pending requests: at least this many' : 'Pending requests');
    }
  }

  function _changed() {
    const key = JSON.stringify(state);
    if (key === lastKey) return;
    const accessBefore = lastKey ? JSON.parse(lastKey).access.state : 'loading';
    lastKey = key;
    _paint();
    const snap = getSnapshot();
    for (const fn of Array.from(listeners)) {
      try { fn(snap); } catch (e) { /* a listener never breaks the owner */ }
    }
    if (accessBefore !== state.access.state) {
      const value = accessValue();
      for (const fn of Array.from(accessListeners)) {
        try { fn(value); } catch (e) { /* as above */ }
      }
    }
  }

  function _fromStore(snapshot) {
    if (disposed) return;
    state.router = routerDotFromSnapshot(snapshot);
    state.runtime = runtimeDotFromSnapshot(snapshot);
    _changed();
  }

  async function readAccess() {
    if (disposed || accessInFlight || !isVisible()) return;
    accessInFlight = true;
    let next;
    try {
      const body = await accessClient.health();
      next = body && body.status === 'unhealthy'
        ? { state: 'offline', reason: 'Access reports unhealthy' }
        : { state: 'online', reason: '' };
    } catch (e) {
      next = { state: 'offline', reason: (e && e.message) || String(e) };
    } finally {
      accessInFlight = false;
    }
    if (disposed) return;
    state.access = next;
    _changed();
  }

  async function readPending() {
    if (disposed || badgeInFlight || !isVisible()) return;
    badgeInFlight = true;
    let results;
    try {
      results = await Promise.allSettled([
        accessClient.listPending(PENDING_WRITE_LIMIT),
        accessClient.getSessionRequests(),
      ]);
    } finally {
      badgeInFlight = false;
    }
    if (disposed) return;
    const [writeRes, sessionRes] = results;
    const writeCls = writeRes.status === 'fulfilled'
      ? classifyWritePendingList(writeRes.value, PENDING_WRITE_LIMIT)
      : null;
    const sessionOk = sessionRes.status === 'fulfilled';
    const sessionCount = sessionOk ? (((sessionRes.value && sessionRes.value.requests) || []).length) : 0;
    state.pending = pendingBadgeFrom(writeCls, sessionOk, sessionCount);
    _changed();
  }

  function _onBadgeClick() {
    if (typeof onOpenPending === 'function') onOpenPending();
  }

  function mount(root) {
    if (disposed || mounted) return;
    mounted = true;
    el = root
      ? { root, router: _byId(root, ROUTER_DOT_ID), access: _byId(root, ACCESS_DOT_ID), badge: _byId(root, PENDING_BADGE_ID) }
      : null;
    if (el && el.badge && typeof onOpenPending === 'function') {
      el.badge.style.cursor = 'pointer';
      el.badge.addEventListener('click', _onBadgeClick);
    }
    offStore = runtimeStore.subscribe(_fromStore);
    _fromStore(runtimeStore.getSnapshot());          // subscribe does not emit (D6)
    _paint();
    accessTimer = platform.setInterval(() => { readAccess(); }, ACCESS_HEALTH_POLL_MS);
    badgeTimer = platform.setInterval(() => { readPending(); }, PENDING_BADGE_POLL_MS);
    if (typeof platform.onVisibilityChange === 'function') {
      offVisibility = platform.onVisibilityChange((visible) => {
        if (visible) { readAccess(); readPending(); }
      });
    }
    readAccess();
    readPending();
  }

  function subscribe(listener) {
    if (typeof listener !== 'function') return () => {};
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    if (accessTimer !== null) platform.clearInterval(accessTimer);
    if (badgeTimer !== null) platform.clearInterval(badgeTimer);
    accessTimer = null;
    badgeTimer = null;
    offStore();
    offVisibility();
    if (el && el.badge && typeof el.badge.removeEventListener === 'function') {
      el.badge.removeEventListener('click', _onBadgeClick);
    }
    listeners.clear();
    accessListeners.clear();
  }

  return {
    mount,
    getSnapshot,
    subscribe,
    accessStatus: {
      get: accessValue,
      subscribe(listener) {
        if (typeof listener !== 'function') return () => {};
        accessListeners.add(listener);
        return () => accessListeners.delete(listener);
      },
    },
    dispose,
  };
}
