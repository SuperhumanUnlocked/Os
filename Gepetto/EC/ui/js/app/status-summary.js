// App-owned status summary (BL-185 AP-5a): the header's dots and pending badge.
//
// WHY: one status truth, no view-owned polls. Before the ESM cutover, (retired AP-4c-2) main.js
// ran its own 30 s Router + Access health timer and a 10 s badge timer, and it
// published `window.lastAccessStatus` for Governance ((retired AP-4c-2) main.js:136-156 at
// 0fa86482). The badge added raw list lengths at a 200 limit the server caps
// at 100 (F185-18), so a truncated page read as an exact count. This module
// replaces that with ONE app-level owner:
//   - Router and Runtime come from the ONE RuntimeStatusStore snapshot, read
//     with the same predicates the views use (no second Router/Heavy poll);
//   - Access comes from a health read at mount and every 30 s; it is online
//     ONLY on a validated Access body (accessDotFromHealth, F185-28);
//   - the badge reads the write list at PENDING_WRITE_LIMIT plus the session
//     requests every 10 s, through classifyWritePendingList, and states what
//     Governance states, through the one shared wording
//     (pending-contract.js formatPendingBadge / isPendingBadgeHidden, F185-26 d):
//     a count, `N+` or `?`, never a fabricated 0;
//   - the same pending read is also projected, row by row, into `requests`
//     (BL-185 AP-5c) for the Actions list and the approval card: no second
//     read, and a source that could not be read keeps its last known rows;
//   - `accessStatus` is a subscribable port; entry.js threads `get` into the
//     shared view platform, so Governance needs no global.
//   - the system policy (BL-194 WO-UI-F): GET /ops/clients on the Access
//     cadence (with /health, never overlapping itself), of which only
//     `system_policy.available` and `.reason` are read; it publishes
//     `systemPolicy` {state, reason, warning} for the Actions bell. The warning
//     is raised by a confirmed `available: false` and cleared only by a
//     confirmed `available: true`; an unknown read keeps it and raises none.
// A hidden tab skips every read but keeps both cadences; becoming visible
// reads at once. The module touches the DOM only through the `root` passed
// to mount(), and time only through `platform`.

import {
  PENDING_WRITE_LIMIT, classifyWritePendingList, formatPendingBadge, isPendingBadgeHidden,
} from '../shared/pending-contract.js';

/**
 * One pending row, as the Actions list and the approval card read it
 * (BL-185 AP-5c). Only fields the DTOs carry; nothing is inferred:
 *   write   EC/file_service/dtos/ui/sessions.py PendingRequestDTO
 *           (request_id, status, client_id, action, path, destination_path,
 *           destination_was_present, preview_truncated);
 *   session EC/file_service/dtos/ui/sessions.py SessionRequestDTO
 *           (client_id, status, scopes).
 * A missing field stays '' (the card then offers Details only).
 *
 * @param {'write'|'session'} kind
 * @param {object} row  the DTO row as read
 * @returns {{id: string, kind: string, state: string, client: string, type: string,
 *            target: string, impact: (string|undefined), raw: object}}
 */
export function projectPendingRequest(kind, row) {
  const r = row && typeof row === 'object' ? row : {};
  const str = (v) => (typeof v === 'string' ? v : (v === null || v === undefined ? '' : String(v)));
  if (kind === 'session') {
    const scopes = Array.isArray(r.scopes) ? r.scopes.filter((x) => typeof x === 'string' && x) : [];
    return {
      id: str(r.client_id), kind: 'session', state: str(r.status), client: str(r.client_id),
      type: 'session', target: scopes.join(', '), impact: undefined, raw: r,
    };
  }
  const move = typeof r.destination_path === 'string' && r.destination_path !== '';
  const impacts = [];
  if (move) impacts.push(r.destination_was_present ? 'replaces an existing file' : 'new path');
  if (r.preview_truncated === true) impacts.push('preview truncated');
  return {
    id: str(r.request_id), kind: 'write', state: str(r.status), client: str(r.client_id),
    type: str(r.action), target: move ? `${str(r.path)} → ${r.destination_path}` : str(r.path),
    impact: impacts.length ? impacts.join('; ') : undefined, raw: r,
  };
}
import { isChatReady } from './factories.js';

export const ACCESS_HEALTH_POLL_MS = 30000;   // (retired AP-4c-2) main.js:136
export const PENDING_BADGE_POLL_MS = 10000;   // (retired AP-4c-2) main.js:137

// index.html header ids; base.css colours `.status-dot.{online,offline,loading}`.
export const ROUTER_DOT_ID = 'router-status';
export const ACCESS_DOT_ID = 'access-status';
export const PENDING_BADGE_ID = 'pending-badge';

// The Access /health body as EC/file_service/adapters/http_adapter.py:172-196
// serves it: always 200 {status: 'healthy', service: ACCESS_SERVICE_NAME,
// version, http_enabled, ip_allowlist_count[, workspace_root]}.
export const ACCESS_SERVICE_NAME = 'Gepetto Access Service';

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
 * READY (factories.js `isChatReady`, i.e. views/chat/chat-view.js `_deriveStatus`).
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
 * Access dot from a successful (2xx) /health body (F185-28). Online ONLY when
 * the body is the Access handler's own: `status === 'healthy'` and
 * `service === ACCESS_SERVICE_NAME`. Any other 200 (`{}`, a proxy page, another
 * service) is offline with a reason, never green. A failed request is handled
 * by the caller (offline with the error).
 *
 * @param {*} body parsed /health response body
 * @returns {{state: 'online'|'offline', reason: string}}
 */
export function accessDotFromHealth(body) {
  if (!body || typeof body !== 'object' || Array.isArray(body)) {
    return { state: 'offline', reason: 'unexpected health body' };
  }
  if (body.service !== ACCESS_SERVICE_NAME) {
    return { state: 'offline', reason: 'unexpected health body: not the Access service' };
  }
  if (body.status !== 'healthy') {
    return { state: 'offline', reason: `Access reports ${body.status === undefined ? 'no status' : String(body.status)}` };
  }
  return { state: 'online', reason: '' };
}

/**
 * The badge from both pending sources. Text and visibility are the shared
 * rule (pending-contract.js formatPendingBadge / isPendingBadgeHidden), the
 * same wording Governance paints, so the badge and the list agree.
 *
 * @param {object|null} writeCls classifyWritePendingList(...) result, or null when that read failed
 * @param {boolean} sessionOk    the session-requests read succeeded
 * @param {number} sessionCount  session requests read (0 when !sessionOk)
 * @returns {{completeness: 'complete'|'possibly_truncated'|'unknown', text: string, hidden: boolean}}
 */
export function pendingBadgeFrom(writeCls, sessionOk, sessionCount) {
  const summary = {
    completeness: writeCls ? writeCls.completeness : 'unknown',
    writeCount: writeCls ? writeCls.minimumCount : null,
    sessionOk,
    sessionCount: sessionOk ? sessionCount : 0,
  };
  // The badge's completeness is the weaker of the two sources: an unreadable
  // session list makes a complete write list "at least this many".
  const completeness = summary.completeness === 'complete' && !sessionOk
    ? 'possibly_truncated' : summary.completeness;
  return { completeness, text: formatPendingBadge(summary), hidden: isPendingBadgeHidden(summary) };
}

/**
 * One GET /ops/clients answer's system policy (BL-194 WO-UI-F). Only
 * `system_policy.available` and `system_policy.reason` decide, as the served
 * DTO pairs them (EC/file_service/dtos/ui/governance.py: available carries no
 * reason, unavailable a non-empty one); clients, grants and the vocabulary
 * are never read. Anything else (no field, another shape) is unknown.
 *
 * @param {*} body the parsed GET /ops/clients answer
 * @returns {{state: ('available'|'unavailable'|'unknown'), reason: (string|null)}}
 */
export function systemPolicyFromSettings(body) {
  const policy = body && typeof body === 'object' && !Array.isArray(body) ? body.system_policy : undefined;
  if (!policy || typeof policy !== 'object' || Array.isArray(policy)) return { state: 'unknown', reason: null };
  if (policy.available === true && policy.reason === null) return { state: 'available', reason: null };
  if (policy.available === false && typeof policy.reason === 'string' && policy.reason.trim() !== '') {
    return { state: 'unavailable', reason: policy.reason };
  }
  return { state: 'unknown', reason: null };
}

/** The start state: nothing known, no warning (never treated as available). */
export const SYSTEM_POLICY_START = Object.freeze({ state: 'unknown', reason: null, warning: false });

/**
 * The next published system policy from the previous one and one read.
 * Confirmed unavailable raises the warning (with the served reason);
 * confirmed available clears it; an unknown read keeps a shown warning and
 * its reason, and raises none.
 *
 * @param {{state: string, reason: (string|null), warning: boolean}} prev
 * @param {{state: string, reason: (string|null)}} read  systemPolicyFromSettings(...) or unknown
 * @returns {{state: ('available'|'unavailable'|'unknown'), reason: (string|null), warning: boolean}}
 */
export function nextSystemPolicy(prev, read) {
  if (read.state === 'available') return { state: 'available', reason: null, warning: false };
  if (read.state === 'unavailable') return { state: 'unavailable', reason: read.reason, warning: true };
  const warning = Boolean(prev && prev.warning);
  return { state: 'unknown', reason: warning ? prev.reason : null, warning };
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
 *          getSessionRequests: () => Promise<object>, getClientSettings?: () => Promise<object>}} options.accessClient
 *   (without getClientSettings the system policy stays unknown)
 * @param {{setInterval: Function, clearInterval: Function, isVisible?: () => boolean,
 *          onVisibilityChange?: (fn: (visible: boolean) => void) => () => void}} options.platform
 * @param {object} [options.config] the shared config (read nothing today; the cadences are fixed)
 * @param {() => void} [options.onOpenPending] called when the badge is clicked ((retired AP-4c-2) main.js:146-152)
 * @returns {{mount(root: object|null): void,
 *            getSnapshot(): {router: object, runtime: object, access: object, pending: object,
 *                            requests: {loaded: boolean, items: object[], sources: {write: string, session: string}},
 *                            systemPolicy: {state: string, reason: (string|null), warning: boolean}},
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
    // AP-5c: the same read, row by row. `loaded` turns true after the first
    // pending read settles (whatever it answered); `sources` says per kind
    // whether that kind's rows are complete ('complete'), a capped page
    // ('possibly_truncated') or unread this time ('unknown': its rows are the
    // last ones known). Only a 'complete' source proves a row is gone.
    requests: { loaded: false, items: [], sources: { write: 'unknown', session: 'unknown' } },
    // WO-UI-F: unknown until the first confirmed answer.
    systemPolicy: { ...SYSTEM_POLICY_START },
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
  let policyInFlight = false;
  let lastKey = '';

  function getSnapshot() {
    return {
      router: { ...state.router },
      runtime: { ...state.runtime },
      access: { ...state.access },
      pending: { ...state.pending },
      requests: {
        loaded: state.requests.loaded,
        items: state.requests.items.map((item) => ({ ...item })),
        sources: { ...state.requests.sources },
      },
      systemPolicy: { ...state.systemPolicy },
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
      next = accessDotFromHealth(await accessClient.health());
    } catch (e) {
      next = { state: 'offline', reason: (e && e.message) || String(e) };
    } finally {
      accessInFlight = false;
    }
    if (disposed) return;
    state.access = next;
    _changed();
  }

  // WO-UI-F: its own in-flight flag and its own promise, so a failed, slow or
  // malformed answer touches only `systemPolicy` and delays no other read.
  async function readPolicy() {
    if (disposed || policyInFlight || !isVisible() || typeof accessClient.getClientSettings !== 'function') return;
    policyInFlight = true;
    let read;
    try {
      read = systemPolicyFromSettings(await accessClient.getClientSettings());
    } catch (e) {
      read = { state: 'unknown', reason: null };
    } finally {
      policyInFlight = false;
    }
    if (disposed) return;
    state.systemPolicy = nextSystemPolicy(state.systemPolicy, read);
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
    const writeRead = Boolean(writeCls) && writeCls.completeness !== 'unknown';
    const kept = (kind) => state.requests.items.filter((item) => item.kind === kind);
    state.requests = {
      loaded: true,
      items: [
        ...(writeRead ? writeCls.rows.map((row) => projectPendingRequest('write', row)) : kept('write')),
        ...(sessionOk
          ? ((sessionRes.value && sessionRes.value.requests) || []).map((row) => projectPendingRequest('session', row))
          : kept('session')),
      ],
      sources: {
        write: writeRead ? writeCls.completeness : 'unknown',
        session: sessionOk ? 'complete' : 'unknown',
      },
    };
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
    accessTimer = platform.setInterval(() => { readAccess(); readPolicy(); }, ACCESS_HEALTH_POLL_MS);
    badgeTimer = platform.setInterval(() => { readPending(); }, PENDING_BADGE_POLL_MS);
    if (typeof platform.onVisibilityChange === 'function') {
      offVisibility = platform.onVisibilityChange((visible) => {
        if (visible) { readAccess(); readPolicy(); readPending(); }
      });
    }
    readAccess();
    readPolicy();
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
