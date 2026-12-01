// No fetch, no storage, no window/document globals. Final-path Governance view (D2 port).
//
// WHY: HTTP success alone is insufficient. A previous implementation asked for 200 rows from
// an endpoint that caps at 100 and treated the capped list as complete
// (F185-01), dropped a card the moment approve/reject answered 2xx whatever
// the typed outcome said (F185-02), showed a gate refusal or a 404 as
// "unknown" (F185-08/09), and started its timers after an await, so a quick
// tab switch could leave two sets running (F185-03). This view preserves
// these truth rules behind grouped global activity and selected-client settings:
//   - every write list goes through classifyWritePendingList; a capped page
//     shows "N+", an unreadable one an explicit unknown state, never 0; the
//     count wording is the shared formatPendingBadge (F185-26 d), the same
//     the header badge paints;
//   - PendingReconcile receives authoritativeKindsFor(...), so a card leaves
//     only on authoritative absence or a server-terminal status;
//   - an action's result is its typed outcome (action-outcomes.js): the card
//     is marked, never removed by the action itself, and the re-read decides;
//   - an unconfirmed outcome is worded from HTTP status + reason, never as
//     success.
// Timers start synchronously on a current activation; asynchronous reads
// guard that activation, while authorized outcomes survive tab changes. PendingReconcile
// (the panels/reconcile-pending.js ES module) comes in as a port, passed by
// app/factories.js; clients, timers, clock, confirm and the Access status come
// in as ports too.
//
// Os V1 presentation (BL-185 AP-7, concept §D5a; Chat is the reference): the
// markup carries the shared component classes of css/components.css (os-card,
// os-btn, os-badge, os-callout, os-input, os-select, os-table, os-toast,
// os-modal-backdrop) beside this view's own hook classes; css/governance.css
// only lays the view out. No runtime-* or legacy base.css class is worn any
// more. Outcome sentences come from shared/outcome-wording.js, the same table
// the approval card reads (F185-40). An offline panel follows the Access
// status port when the platform offers one (M6), instead of waiting for a
// re-open. Behaviour is otherwise unchanged.
//
// Provenance: `<file>:<lines>` cites below, and bare `:<lines>` cites under a
// section header, name the classic files retired in AP-9a (251d37ed). They are
// history for the line map, not code this page loads.

import {
  PENDING_WRITE_LIMIT, classifyWritePendingList, authoritativeKindsFor, formatPendingBadge,
} from '../../shared/pending-contract.js';
import { outcomeMarker, OUTCOME_BADGE_STATUS } from '../../shared/outcome-wording.js';
import { classifyWriteAction, classifySessionAction } from './action-outcomes.js';

export const GOVERNANCE_PENDING_POLL_MS = 2000;
export const GOVERNANCE_SESSIONS_POLL_MS = 30000;

const TOAST_MS = 3000;
const GRANT_FEEDBACK_MS = 8000;

export const GRANT_MODE_LABELS = {
  '': 'Not granted',
  auto: 'Auto',
  session: 'Session',
  confirmation: 'Confirmation',
};

/**
 * The grant-mode options of one select: [mode, disabled]. `''` is "Not
 * granted", then every mode of the grant vocabulary, none disabled. A
 * system-managed cluster (MK system_permissions, e.g. `observer_control`) is
 * not in the vocabulary (the gate omits it), so it never gets a select.
 *
 * @param {string} cluster
 * @param {string[]} modes  the grant vocabulary's modes
 * @param {string} current  the pair's current mode ('' when not granted)
 * @returns {Array<[string, boolean]>}
 */
export function grantModeOptions(cluster, modes, current = '') {
  return ['', ...(modes || [])].map((mode) => [mode, false]);
}

// --- system-managed permissions (BL-194 B0-3) --------------------------------
// GET /ops/clients `system_policy` {available, reason, permissions[{cluster,
// holder, channel, kinds: {kind: mode}}]} is the capability gate's state from
// the MK declaration. The page only shows it, read only: it states no
// declaration of its own and offers no control for it.

export const SYSTEM_POLICY_TITLE = 'System-managed permissions';
export const SYSTEM_POLICY_INTRO = 'Set by the system policy, not granted in Governance: '
  + 'these permissions cannot be changed here.';
export const SYSTEM_POLICY_UNAVAILABLE = 'System policy unavailable';
export const SYSTEM_POLICY_REFUSED = 'Every capability grant is refused until the system policy is repaired; '
  + 'no cluster can be granted here meanwhile.';
export const SYSTEM_POLICY_NOT_REPORTED = 'System policy state not reported by the Access Service.';
export const SYSTEM_POLICY_NONE = 'No system-managed permissions are declared.';
export const SYSTEM_POLICY_COLUMNS = Object.freeze(['Cluster', 'Holder', 'Actions', 'Mode', 'Channel']);

/**
 * What the read-only block shows for one served `system_policy` (pure).
 *
 * @param {object|undefined} policy  the response's `system_policy` (absent from an older server)
 * @returns {{state: ('available'|'unavailable'|'not_reported'), reason: (string|null),
 *            rows: Array<{cluster: string, holder: string, actions: string, mode: string, channel: string}>}}
 *   `unavailable` lists no row: no permission is in effect (fail closed).
 */
export function systemPolicyView(policy) {
  if (!policy || typeof policy !== 'object' || typeof policy.available !== 'boolean') {
    return { state: 'not_reported', reason: null, rows: [] };
  }
  if (!policy.available) {
    return { state: 'unavailable', reason: typeof policy.reason === 'string' ? policy.reason : null, rows: [] };
  }
  const rows = (Array.isArray(policy.permissions) ? policy.permissions : []).map((p) => {
    const kinds = p && p.kinds && typeof p.kinds === 'object' ? p.kinds : {};
    const modes = Array.from(new Set(Object.values(kinds)));
    return {
      cluster: String(p.cluster),
      holder: String(p.holder),
      actions: Object.keys(kinds).join(', '),
      mode: modes.map((m) => GRANT_MODE_LABELS[m] || m).join(', '),
      channel: String(p.channel),
    };
  });
  return { state: 'available', reason: null, rows };
}

/** The clusters the served system policy manages (never rendered as a grant group). */
export function systemClusters(policy) {
  const view = systemPolicyView(policy);
  return new Set(view.rows.map((row) => row.cluster));
}

export function grantModeHelp(ttl) {
  const session = ttl
    ? `Session = an operator-approved session (valid ${ttl})`
    : 'Session = an operator-approved session';
  return `Auto = direct execution | ${session} | Confirmation = each request is approved. Changes apply to new operations only.`;
}

// (retired AP-9a) governance-panel.js:1085-1089 escapes &, <, > (textContent -> innerHTML);
// the quote is escaped too because these strings also fill attributes.
function escapeHtml(text) {
  return String(text === null || text === undefined ? '' : text)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

// A class test on a className string: the card nodes now carry a hook class
// and a component class.
function _hasClass(node, name) {
  return ` ${node.className} `.includes(` ${name} `);
}

// A data-* value for the shared components' [data-status] / [data-completeness]
// rules: the attribute where the node has one, else the dataset (a real DOM
// keeps both in step).
function _setData(node, key, value) {
  if (typeof node.setAttribute === 'function') node.setAttribute(`data-${key}`, value);
  else if (node.dataset) node.dataset[key] = value;
}

function _hostPlatform() {
  const host = globalThis;
  return {
    setInterval: (fn, ms) => host.setInterval(fn, ms),
    clearInterval: (id) => host.clearInterval(id),
    setTimeout: (fn, ms) => host.setTimeout(fn, ms),
    clearTimeout: (id) => host.clearTimeout(id),
    now: () => Date.now(),
    confirm: (text) => (typeof host.confirm === 'function' ? host.confirm(text) : false),
    // Fallback only (F185-35, X-1): "not known", as createHostPlatform's default.
    // The app passes platform.accessStatus (app/factories.js), fed by the
    // status summary (app/entry.js); no global is read.
    accessStatus: () => null,
  };
}

/**
 * Normalize write and session requests into unified card items
 * ((retired AP-9a) governance-panel.js:219-268).
 */
function normalizePendingRequests(writeRequests, sessionRequests) {
  const unified = [];
  (writeRequests || []).forEach((req) => {
    unified.push({
      kind: 'write',
      id: req.request_id,
      type: 'write',
      client_id: req.client_id,
      created_at: req.created_at || req.timestamp,
      expires_at: req.expires_at,
      status: req.status,
      summary: req.path || 'N/A',
      action: req.action,
      preview: req.preview,
      preview_truncated: req.preview_truncated,
      destination_path: req.destination_path,
      destination_was_present: req.destination_was_present,
      raw: req,
    });
  });
  (sessionRequests || []).forEach((req) => {
    unified.push({
      kind: 'session',
      id: req.client_id,
      type: 'session',
      client_id: req.client_id,
      created_at: req.requested_at,
      status: req.status,
      summary: req.scopes?.join(', ') || 'session access',
      raw: req,
    });
  });
  unified.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
  return unified;
}

// Outcome sentences: shared/outcome-wording.js (outcomeMarker), the one table
// for this view and the approval card (F185-40).

/**
 * Governance view over the injected Access client and PendingReconcile.
 *
 * @param {object} options
 * @param {{listPending: Function, getSessionRequests: Function, approvePending: Function,
 *          rejectPending: Function, approveSessionRequest: Function, denySessionRequest: Function,
 *          getSessionsList: Function, revokeSession: Function, getClientSettings: Function,
 *          setClientGrant: Function, revokeClientGrant: Function,
 *          previewClientWorkspaceRoot: Function, updateClientWorkspaceRoot: Function}} options.accessClient
 *   AccessClient port; list reads request PENDING_WRITE_LIMIT
 * @param {object} [options.routerClient]   accepted for the shared view ctx; Governance makes no Router call
 * @param {object} [options.runtimeStore]   accepted for the shared view ctx; Governance reads no runtime status
 * @param {{reconcile: Function, signature: Function, cardKey: Function}} options.pendingReconcile
 *   the panels/reconcile-pending.js ES module (app/factories.js passes it)
 * @param {(id: string) => any} [options.navigate]
 * @param {object} [options.config]
 * @param {{setInterval?: Function, clearInterval?: Function, setTimeout?: Function,
 *          clearTimeout?: Function, now?: () => number, confirm?: (text: string) => boolean,
 *          accessStatus?: () => ('online'|'offline'|null),
 *          onAccessStatusChange?: (fn: (status: string|null) => void) => () => void}} [options.platform]
 *   host timers, clock, confirm and the published Access status by default;
 *   onAccessStatusChange (optional) lets an offline panel follow the status.
 * @returns {{mount(root: any): void, activate(ctx: {isCurrent: () => boolean}): Promise<void>,
 *            deactivate(): void, dispose(): void,
 *            getPendingSummary(): {completeness: string, text: string}}}
 *   D2 view port. getPendingSummary() is the truthful count for a badge owner (AP-5).
 */
export function createGovernanceView({
  accessClient, routerClient, runtimeStore, pendingReconcile, navigate, config = {}, platform,
} = {}) {
  for (const name of ['listPending', 'getSessionRequests', 'approvePending', 'rejectPending',
    'approveSessionRequest', 'denySessionRequest']) {
    if (!accessClient || typeof accessClient[name] !== 'function') {
      throw new TypeError(`createGovernanceView: accessClient.${name} required`);
    }
  }
  if (!pendingReconcile || typeof pendingReconcile.reconcile !== 'function'
      || typeof pendingReconcile.signature !== 'function' || typeof pendingReconcile.cardKey !== 'function') {
    throw new TypeError('createGovernanceView: pendingReconcile port required');
  }
  const p = Object.assign(_hostPlatform(), platform || {});
  const { reconcile, signature, cardKey } = pendingReconcile;

  let doc = null;
  const el = {};
  const domListeners = [];
  const timeouts = new Set();
  const overlays = new Set();       // modals and toasts appended to the body
  let mounted = false;
  let disposed = false;
  let isCurrent = null;             // the open activation's token
  let pendingTimer = null;
  let sessionsTimer = null;
  let offAccess = null;             // the offline panel's Access-status subscription (M6)

  // Pending state ((retired AP-9a) governance-panel.js:16-27): retained cards survive deactivate.
  let cards = new Map();
  const markers = new Map();        // card key -> {kind, text}
  // F185-49 (X-1): decisions in flight, by card key. One call per decision:
  // a second click (or the preview modal's button) on the same card is
  // ignored, and the card's buttons are disabled until the answer arrives
  // (the approval card's latch, app/approval-card.js `inFlight`).
  const deciding = new Set();
  let lastRenderKey = null;
  let inFlight = false;
  let queued = false;
  let summary = null;               // null until the first read
  let clientNames = new Map();
  let sessionTtl = null;
  let settingsClients = [];
  let grantVocabulary = { clusters: {}, modes: [] };
  let systemPolicy;                 // the last read's `system_policy` (undefined: not reported)
  let selectedClientId = null;
  let settingsRead = 0;
  let settingsRevision = 0;
  let sessionsRead = 0;
  let lastSessions = null;
  const grantSaving = new Set();
  const rootSaving = new Set();
  const grantFeedback = new Map();
  const revoking = new Set();
  const modalClosers = new Map();
  const activityGroups = new Map();

  const _live = (token) => !disposed && Boolean(token) && token === isCurrent && token();
  const _active = () => _live(isCurrent);

  // --- helpers -------------------------------------------------------------

  function _el(tag, { id, className, text } = {}) {
    const node = doc.createElement(tag);
    if (id) node.id = id;
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function _on(node, type, fn) {
    node.addEventListener(type, fn);
    domListeners.push([node, type, fn]);
  }

  function _later(fn, ms) {
    const id = p.setTimeout(() => { timeouts.delete(id); fn(); }, ms);
    timeouts.add(id);
    return id;
  }

  function _detach(node) {
    if (node && node.parentNode) node.parentNode.removeChild(node);
  }

  function formatTime(isoString) {
    // (retired AP-9a) governance-panel.js:1091-1102 (clock from the platform).
    if (!isoString) return '-';
    const date = new Date(isoString);
    const diffMins = Math.floor((p.now() - date.getTime()) / 60000);
    if (diffMins < 1) return 'Just now';
    if (diffMins < 60) return `${diffMins} min ago`;
    if (diffMins < 1440) return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    return date.toLocaleDateString();
  }

  function formatDate(dateStr) {
    if (!dateStr) return '-';
    const date = new Date(dateStr);
    if (isNaN(date.getTime())) return dateStr;
    return date.toLocaleString();
  }

  function showToast(message, type = 'success') {
    overlays.forEach((node) => { if (node.id === 'toast') { _detach(node); overlays.delete(node); } });
    const toast = _el('div', { id: 'toast', className: 'os-toast', text: message });
    _setData(toast, 'status', type === 'success' ? 'healthy' : 'offline');
    doc.body.appendChild(toast);
    overlays.add(toast);
    _later(() => { _detach(toast); overlays.delete(toast); }, TOAST_MS);
  }

  // --- mount ((retired AP-9a) governance-panel.js:146-191) ------------------------------------

  // AP-X-2a (F185-57): every section is a titled surface (.os-section) whose
  // head carries the title, its count and its own actions; the list below it
  // says "empty" in words (.os-empty). AP-X-2b-3: the section is an elev-1
  // panel and its head starts with a decorative icon (Delta §5).
  function _section(title, containerId, loadingText, icon) {
    const section = _el('div', { className: 'governance-section os-section' });
    const header = _el('div', { className: 'section-header os-section-head' });
    section.appendChild(header);
    const glyph = _el('span', { className: 'os-section-icon' });
    _setData(glyph, 'icon', icon);
    if (typeof glyph.setAttribute === 'function') glyph.setAttribute('aria-hidden', 'true');
    header.appendChild(glyph);
    header.appendChild(_el('h3', { className: 'os-section-title', text: title }));
    const container = _el('div', { id: containerId });
    container.appendChild(_el('p', { className: 'os-meta', text: loadingText }));
    return { section, header, container };
  }

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;

    el.root = _el('div', { id: 'governance-panel-container' });
    el.content = _el('div', { className: 'governance-content' });

    const pending = _section('Pending Requests', 'governance-pending-list', 'Loading pending requests...', 'requests');
    // New in this view: the truthful count and the completeness line (M2).
    el.count = _el('span', { id: 'governance-pending-count', className: 'pending-count os-count' });
    pending.header.appendChild(el.count);
    const pendingActions = _el('div', { className: 'os-section-actions' });
    el.refresh = _el('button', { id: 'governance-refresh-pending', className: 'os-btn os-btn-secondary', text: 'Refresh' });
    pendingActions.appendChild(el.refresh);
    pending.header.appendChild(pendingActions);
    el.state = _el('div', { id: 'governance-pending-state', className: 'pending-state' });
    el.state.hidden = true;
    el.pendingParking = _el('div');
    el.pendingParking.hidden = true;
    el.pendingParking.appendChild(el.state);
    el.pendingParking.appendChild(pending.container);
    pending.section.appendChild(el.pendingParking);
    el.pendingOpen = _el('button', { id: 'governance-open-pending', className: 'os-btn os-btn-secondary', text: 'View requests' });
    el.pendingOpen.setAttribute('aria-haspopup', 'dialog');
    el.pendingOpen.setAttribute('aria-expanded', 'false');
    el.pendingOpen.setAttribute('aria-controls', 'governance-pending-dialog');
    el.pendingOpen.setAttribute('aria-describedby', 'governance-pending-count governance-pending-overview');
    pendingActions.appendChild(el.pendingOpen);
    el.pendingExplanation = _el('p', { id: 'governance-pending-overview', className: 'os-meta', text: 'Loading global activity…' });
    pending.section.appendChild(el.pendingExplanation);
    el.pendingList = pending.container;

    const sessions = _section('Active Sessions', 'governance-sessions-container', 'Loading sessions...', 'sessions');
    // The number of sessions the last read listed; '?' when it failed; none before a read.
    // Not a pending count: the neutral count, never the pending amber (F185-74).
    el.sessionsCount = _el('span', { id: 'governance-sessions-count', className: 'sessions-count os-count os-count-neutral' });
    el.sessionsCount.hidden = true;
    sessions.header.appendChild(el.sessionsCount);
    el.sessionsParking = _el('div');
    el.sessionsParking.hidden = true;
    el.sessionsParking.appendChild(sessions.container);
    sessions.section.appendChild(el.sessionsParking);
    el.sessionsOpen = _el('button', { id: 'governance-open-sessions', className: 'os-btn os-btn-secondary', text: 'View sessions' });
    el.sessionsOpen.setAttribute('aria-haspopup', 'dialog');
    el.sessionsOpen.setAttribute('aria-expanded', 'false');
    el.sessionsOpen.setAttribute('aria-controls', 'governance-sessions-dialog');
    el.sessionsOpen.setAttribute('aria-describedby', 'governance-sessions-count governance-sessions-overview');
    sessions.header.appendChild(el.sessionsOpen);
    el.sessionsExplanation = _el('p', { id: 'governance-sessions-overview', className: 'os-meta', text: 'Loading sessions…' });
    sessions.section.appendChild(el.sessionsExplanation);
    el.sessions = sessions.container;

    const clients = _section('Client Approval Settings', 'governance-clients-container',
      'Loading client settings...', 'clients');
    const clientsActions = _el('div', { className: 'os-section-actions' });
    const clientsRefresh = _el('button', { className: 'os-btn os-btn-secondary', text: 'Refresh clients' });
    _on(clientsRefresh, 'click', () => refreshClientSettings());
    clientsActions.appendChild(clientsRefresh);
    clients.header.appendChild(clientsActions);
    // BL-194 B0-3: the system-managed permissions, read only, above the
    // client settings; filled by each client-settings read.
    el.systemPolicy = _el('section', { id: 'governance-system-policy', className: 'gov-system-policy' });
    el.systemPolicy.setAttribute('aria-labelledby', 'governance-system-policy-title');
    el.systemPolicy.hidden = true;
    clients.section.appendChild(el.systemPolicy);
    clients.section.appendChild(clients.container);
    el.clients = clients.container;

    const activity = _el('div', { className: 'gov-activity-summary' });
    activity.appendChild(pending.section);
    activity.appendChild(sessions.section);
    el.content.appendChild(activity);
    el.content.appendChild(clients.section);
    el.root.appendChild(el.content);

    el.offline = _el('div', { className: 'governance-content' });
    const offlineLine = _el('p', {
      className: 'governance-error os-callout', text: 'Access Service is offline. Governance panel unavailable.',
    });
    _setData(offlineLine, 'status', 'offline');
    el.offline.appendChild(offlineLine);
    el.offline.hidden = true;
    el.root.appendChild(el.offline);
    root.appendChild(el.root);

    _on(el.refresh, 'click', () => { refreshPending(); });
    _on(el.pendingOpen, 'click', () => openActivity('pending'));
    _on(el.sessionsOpen, 'click', () => openActivity('sessions'));
    _on(el.pendingList, 'click', handlePendingClick);
    _on(el.sessions, 'click', handleSessionsClick);
    _on(el.clients, 'change', handleGrantChange);
    _on(el.clients, 'click', handleClientsClick);
    _on(el.clients, 'keydown', handleClientsKeydown);
  }

  // --- pending: read + reconcile ((retired AP-9a) governance-panel.js:270-353) ---------------

  async function refreshPending() {
    if (!_active()) return;
    if (p.accessStatus() !== 'online') return;            // :271-273
    if (inFlight) {                                       // :280-283 single-flight
      queued = true;
      return;
    }
    inFlight = true;
    try {
      do {
        queued = false;
        await _refreshPendingOnce(isCurrent);
      } while (queued && _active());
    } finally {
      inFlight = false;
    }
  }

  async function _refreshPendingOnce(token) {
    const [writeRes, sessionRes] = await Promise.allSettled([
      accessClient.listPending(PENDING_WRITE_LIMIT),
      accessClient.getSessionRequests(),
    ]);
    if (!_live(token)) return;

    const writeCls = writeRes.status === 'fulfilled'
      ? classifyWritePendingList(writeRes.value, PENDING_WRITE_LIMIT)
      : null;
    const sessionOk = sessionRes.status === 'fulfilled';
    const sessionRequests = sessionOk ? ((sessionRes.value && sessionRes.value.requests) || []) : [];
    summary = {
      completeness: writeCls ? writeCls.completeness : 'unknown',
      writeCount: writeCls ? writeCls.minimumCount : null,
      sessionOk,
      sessionCount: sessionOk ? sessionRequests.length : null,
    };

    const kinds = authoritativeKindsFor(writeCls, sessionOk);
    if (writeCls === null && !sessionOk) {
      // Nothing trusted: hold every card, paint only the unknown state.
      _render();
      return;
    }
    const fetched = normalizePendingRequests(writeCls ? writeCls.rows : [], sessionRequests);
    cards = reconcile(cards, fetched, { answered: [], authoritativeKinds: kinds });
    for (const key of Array.from(markers.keys())) if (!cards.has(key)) markers.delete(key);
    _render();
  }

  // --- pending: render ((retired AP-9a) governance-panel.js:355-467) ---------------------------

  function _summaryText() {
    if (!summary) return { completeness: 'loading', count: '', line: '' };
    if (summary.completeness === 'unknown') {
      return {
        completeness: 'unknown',
        count: formatPendingBadge(summary),
        line: 'Pending write requests could not be read — this list may be incomplete.',
      };
    }
    // The count is the shared wording (pending-contract.js formatPendingBadge);
    // Governance always shows it, a complete empty list included ('0').
    const count = formatPendingBadge(summary);
    if (summary.completeness === 'possibly_truncated') {
      return {
        completeness: 'possibly_truncated',
        count,
        line: `Showing the first ${PENDING_WRITE_LIMIT} pending write requests — more may exist.`,
      };
    }
    if (!summary.sessionOk) {
      return {
        completeness: 'possibly_truncated',
        count,
        line: 'Session requests could not be read — this list may be incomplete.',
      };
    }
    return { completeness: 'complete', count, line: '' };
  }

  function getPendingSummary() {
    const s = _summaryText();
    return { completeness: s.completeness, text: s.count };
  }

  function _render() {
    const s = _summaryText();
    const markerKey = Array.from(markers.entries()).map(([k, m]) => `${k}=${m.kind}:${m.text}`).sort().join('|');
    const renderKey = `${signature(cards)}#${markerKey}#${s.completeness}:${s.count}#${Array.from(clientNames).join()}`
      + `#${Array.from(deciding).sort().join()}`;
    if (renderKey === lastRenderKey) return;              // :340-346 diff guard
    lastRenderKey = renderKey;
    el.count.textContent = s.count;
    el.count.title = s.line;
    el.pendingExplanation.textContent = s.line || (s.completeness === 'loading' ? 'Loading global activity…' : 'Global activity across all clients.');
    _setData(el.count, 'completeness', s.completeness);
    el.state.textContent = s.line;
    el.state.hidden = !s.line;
    el.state.className = s.line ? 'pending-state os-callout' : 'pending-state';
    _setData(el.state, 'status', 'degraded');
    renderPendingList();
  }

  function _cardInner(item, key) {
    const writeLabel = (item.action || 'write').toUpperCase();
    const typeLabels = {
      write: `<span class="request-type os-tag write">${escapeHtml(writeLabel)}</span>`,
      session: '<span class="request-type os-tag session">SESSION</span>',
      unknown: '<span class="request-type os-tag unknown">UNKNOWN</span>',
    };
    const type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
    const previewBtn = type === 'write' && item.preview && !item.destination_path
      ? `<button class="preview-btn os-btn os-btn-secondary" data-id="${escapeHtml(item.id)}" data-key="${escapeHtml(key)}">Preview</button>`
      : '';
    const moveBlock = item.destination_path
      ? `<div class="request-move">
          <span class="move-endpoint move-source">${escapeHtml(item.summary)}</span>
          <span class="move-arrow" aria-hidden="true">&rarr;</span>
          <span class="move-endpoint move-destination">${escapeHtml(item.destination_path)}</span>
          ${item.destination_was_present
            ? '<span class="move-replaces os-badge" data-status="degraded">replaces existing file</span>'
            : '<span class="move-new os-badge" data-status="info">new path</span>'}
        </div>`
      : '';
    const lock = deciding.has(key) ? ' disabled aria-disabled="true"' : '';
    const marker = markers.get(key);
    const markerBlock = marker
      ? `<div class="request-outcome os-badge outcome-${marker.kind}" data-status="${OUTCOME_BADGE_STATUS[marker.kind] || 'unknown'}" role="status">${escapeHtml(marker.text)}</div>`
      : '';
    return `
        <div class="request-header">
          ${typeLabels[type]}
          <span class="request-client">${escapeHtml(clientNames.get(item.client_id) || item.client_id)}</span>
          <span class="request-time os-meta">${formatTime(item.created_at)}</span>
        </div>
        <div class="request-summary">${escapeHtml(item.summary)}</div>
        ${moveBlock}
        ${markerBlock}
        <div class="request-actions">
          ${previewBtn}
          <button class="reject-btn os-btn os-btn-destructive" data-id="${escapeHtml(item.id)}" data-type="${type}"${lock}>Reject</button>
          <button class="approve-btn os-btn os-btn-primary" data-id="${escapeHtml(item.id)}" data-type="${type}"${lock}>Approve</button>
        </div>
      `;
  }

  function _cardNodes() {
    return Array.from(activityGroups.values()).flatMap(({ body }) =>
      Array.from(body.children).filter((n) => _hasClass(n, 'request-card')));
  }

  function renderPendingList() {
    const list = el.pendingList;
    const focused = doc.activeElement;
    const focusedCard = _cardNodes().find((node) => node.contains?.(focused));
    const sorted = Array.from(cards.values()).sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    Array.from(list.children).filter((n) => !_hasClass(n, 'gov-activity-group')).forEach(_detach);
    const existing = new Map(_cardNodes().map((n) => [n.dataset.key, n]));
    const seen = new Set(), groups = new Set(), positions = new Map();
    sorted.forEach((item) => {
      const clientId = String(item.client_id ?? '');
      const first = !groups.has(clientId);
      groups.add(clientId);
      let group = activityGroups.get(clientId);
      if (!group) {
        const node = _el('section', { className: 'gov-activity-group' });
        node.dataset.clientId = clientId;
        const head = _el('h4', { className: 'os-card-title' });
        const name = _el('span');
        const id = _el('code', { className: 'os-code', text: clientId || 'Unknown client' });
        const body = _el('div', { className: 'gov-activity-items' });
        head.appendChild(name); head.appendChild(id); node.appendChild(head); node.appendChild(body);
        group = { node, name, body }; activityGroups.set(clientId, group);
      }
      group.name.textContent = clientNames.get(clientId) || clientId || 'Unknown client';
      if (first && list.children[groups.size - 1] !== group.node) list.insertBefore(group.node, list.children[groups.size - 1] || null);
      const key = cardKey(item.kind, item.id); seen.add(key);
      const inner = _cardInner(item, key);
      let node = existing.get(key);
      if (!node) {
        node = _el('div', { className: 'request-card os-card' });
        node.dataset.key = key; node.dataset.id = String(item.id);
        node.dataset.type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
      }
      if (node.innerHTML !== inner) node.innerHTML = inner;
      const position = positions.get(clientId) || 0;
      if (group.body.children[position] !== node) group.body.insertBefore(node, group.body.children[position] || null);
      positions.set(clientId, position + 1);
    });
    existing.forEach((node, key) => { if (!seen.has(key)) _detach(node); });
    activityGroups.forEach((group, id) => {
      if (!groups.has(id)) { _detach(group.node); activityGroups.delete(id); }
    });
    if (!sorted.length) list.appendChild(_el('p', { className: 'os-empty', text: _summaryText().completeness === 'complete'
      ? 'No pending requests' : 'No pending requests shown — the list could not be fully read.' }));
    if (focusedCard && _active()) {
      if (focused?.isConnected !== false && !focused.disabled) focused.focus?.({ preventScroll: true });
      else if (focusedCard.parentNode) { focusedCard.setAttribute('tabindex', '-1'); focusedCard.focus?.({ preventScroll: true }); }
      else (Array.from(overlays).findLast((node) => modalClosers.has(node.id)) || el.pendingOpen).focus?.({ preventScroll: true });
    }
  }


  // --- pending: actions ((retired AP-9a) governance-panel.js:469-595) ----------------------------

  function handlePendingClick(e) {
    if (!_active()) return;
    const btn = e.target;
    const card = btn && typeof btn.closest === 'function' ? btn.closest('.request-card') : null;
    if (!card) return;
    const { id, type } = card.dataset;
    if (btn.classList.contains('approve-btn')) handleAction('approve', id, type);
    else if (btn.classList.contains('reject-btn')) handleAction('reject', id, type);
    else if (btn.classList.contains('preview-btn')) handlePreview(btn.dataset.key);
  }

  async function _typedOutcome(type, action, call) {
    const classify = type === 'write'
      ? (body) => classifyWriteAction(action, body)
      : (body) => classifySessionAction(action === 'approve' ? 'approve' : 'deny', body);
    try {
      const body = await call();
      return { kind: classify(body), status: null, body, message: null };
    } catch (e) {
      // access-client.js:26-33 PendingOperationError carries status + body;
      // session errors are plain Errors (message only).
      const body = e && e.body && typeof e.body === 'object' ? e.body : null;
      return {
        kind: body ? classify(body) : 'unconfirmed',
        status: e && typeof e.status === 'number' ? e.status : null,
        body,
        message: e && e.message ? String(e.message) : null,
      };
    }
  }

  async function handleAction(action, id, type) {
    if (!_active()) return;
    const token = isCurrent;
    let call;
    if (type === 'write') {
      call = action === 'approve' ? () => accessClient.approvePending(id) : () => accessClient.rejectPending(id);
    } else if (type === 'session') {
      call = action === 'approve'
        ? () => accessClient.approveSessionRequest({ target_client_id: id })
        : () => accessClient.denySessionRequest({ target_client_id: id });
    } else {
      return;
    }
    const key = cardKey(type, id);
    if (deciding.has(key)) return;                         // F185-49: one call per decision
    deciding.add(key);
    if (_live(token)) _render();                            // the card's buttons show the lock
    let outcome;
    try {
      outcome = await _typedOutcome(type, action, call);
    } finally {
      deciding.delete(key);                                 // released on every path
    }
    if (disposed) return;
    // The outcome is state; it is kept even if the operator has left the tab.
    const marker = outcomeMarker(action, outcome);
    if (cards.has(key)) markers.set(key, marker);
    if (!_active()) return;
    _render();
    if (outcome.kind === 'terminal_success') {
      showToast(action === 'approve' ? 'Request approved ✓' : 'Request rejected', 'success');
    } else if (outcome.kind !== 'in_progress') {
      showToast(marker.text, 'error');
    }
    // The re-read decides whether the card goes (:497, :516).
    await refreshPending();
    if (!_active()) return;
    if (action === 'approve') await refreshSessions();   // :498
  }

  function handlePreview(key) {

    const item = cards.get(key);
    if (!item) return;
    showPreviewModal(item.preview, item.id, item.summary, item.preview_truncated);
  }

  function _modal(id, onClose = () => {}, returnTarget = doc.activeElement) {
    modalClosers.get(id)?.(false);
    const modal = _el('div', { id, className: 'preview-modal os-modal-backdrop' });
    overlays.add(modal);
    const close = (restore = true) => {
      if (!overlays.has(modal)) return;
      _detach(modal); overlays.delete(modal); modalClosers.delete(id);
      modal.removeEventListener('keydown', keydown);
      modal.removeEventListener('click', backdrop);
      onClose();
      if (restore && _active()) {
        const remaining = Array.from(overlays).findLast((node) => modalClosers.has(node.id));
        const target = returnTarget?.isConnected === false
          ? remaining || el.clients.querySelector?.('[data-select-client][aria-pressed="true"]') || el.pendingOpen
          : returnTarget;
        target?.focus?.({ preventScroll: true });
      }
    };
    const keydown = (e) => {
      const top = Array.from(modalClosers.keys()).at(-1);
      if (top !== id) return;
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation?.(); close(); }
      if (e.key === 'Tab') {
        const stops = Array.from(modal.querySelectorAll?.('button:not(:disabled), input:not(:disabled), select:not(:disabled), [tabindex="0"]') || [])
          .filter((n) => !n.hidden && n.getAttribute?.('aria-disabled') !== 'true'
            && (typeof n.getClientRects !== 'function' || n.getClientRects().length > 0));
        const first = stops[0], last = stops.at(-1);
        if (!first) { e.preventDefault(); modal.focus?.(); }
        else if (e.shiftKey && (doc.activeElement === first || doc.activeElement === modal)) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && doc.activeElement === last) { e.preventDefault(); first.focus(); }
      }
    };
    const backdrop = (e) => { if (e.target === modal) close(); };
    modal.addEventListener('click', backdrop); modal.addEventListener('keydown', keydown);
    modalClosers.set(id, close);
    const show = () => {
      modal.setAttribute('role', 'dialog'); modal.setAttribute('aria-modal', 'true');
      modal.setAttribute('tabindex', '-1');
      doc.body.appendChild(modal);
      modal.focus?.({ preventScroll: true });
    };
    return { modal, close, show, open: () => overlays.has(modal) && _active() };
  }

  function openActivity(kind) {
    if (!_active()) return;
    const pending = kind === 'pending';
    const id = 'governance-' + kind + '-dialog';
    if (modalClosers.has(id)) return;
    const trigger = pending ? el.pendingOpen : el.sessionsOpen;
    const parking = pending ? el.pendingParking : el.sessionsParking;
    const list = pending ? el.pendingList : el.sessions;
    const { modal, close, show } = _modal(id, () => {
      if (pending) parking.appendChild(el.state);
      parking.appendChild(list); trigger.setAttribute('aria-expanded', 'false');
    }, trigger);
    const surface = _el('section', { className: 'gov-activity-surface os-card os-card-floating' });
    const head = _el('div', { className: 'os-card-head' });
    const title = _el('h2', { id: id + '-title', className: 'os-card-title', text: pending ? 'Pending Requests' : 'Active Sessions' });
    const dismiss = _el('button', { className: 'os-btn os-btn-secondary', text: 'Close' });
    dismiss.type = 'button'; dismiss.addEventListener('click', () => close());
    head.appendChild(title); head.appendChild(dismiss); surface.appendChild(head);
    const body = _el('div', { className: 'gov-activity-body os-scroll-body' });
    body.setAttribute('tabindex', '0');
    if (pending) body.appendChild(el.state);
    body.appendChild(list); surface.appendChild(body); modal.appendChild(surface);
    modal.setAttribute('aria-labelledby', title.id);
    trigger.setAttribute('aria-expanded', 'true');
    show(); dismiss.focus?.();
  }

  function showPreviewModal(content, requestId, targetPath, truncated) {
    const { modal, close, show } = _modal('preview-modal');
    modal.innerHTML = `
      <div class="preview-modal-content os-card os-card-floating">
        <div class="preview-modal-header os-card-head">
          <h3 class="os-card-title">Preview: ${escapeHtml(targetPath)}</h3>
          <button class="preview-close os-btn os-btn-secondary os-btn-icon" data-glyph="dismiss" aria-label="Close">×</button>
        </div>
        <pre class="preview-content os-disclosure-body">${escapeHtml(content)}</pre>
        ${truncated
          ? '<div class="preview-truncated os-callout" data-status="degraded">Preview truncated — this is not the whole change.</div>'
          : ''}
        <div class="preview-modal-actions os-card-actions">
          <button class="preview-reject-btn os-btn os-btn-destructive" data-id="${escapeHtml(requestId)}">Reject</button>
          <button class="preview-approve-btn os-btn os-btn-primary" data-id="${escapeHtml(requestId)}">Approve</button>
        </div>
      </div>
    `;
    modal.querySelector('.preview-close').addEventListener('click', close);
    modal.querySelector('.preview-approve-btn').addEventListener('click', () => {
      handleAction('approve', requestId, 'write');
      close();
    });
    modal.querySelector('.preview-reject-btn').addEventListener('click', () => {
      handleAction('reject', requestId, 'write');
      close();
    });
    modal.setAttribute('aria-label', 'Preview');
    show();
  }

  // --- active sessions ((retired AP-9a) governance-panel.js:599-667) -----------------------------

  function setSessionContent(html) {
    if (el.sessions.innerHTML === html) return;
    const focused = el.sessions.contains?.(doc.activeElement);
    el.sessions.innerHTML = html;
    if (focused && _active()) { el.sessions.setAttribute('tabindex', '-1'); el.sessions.focus?.({ preventScroll: true }); }
  }

  function renderSessions(sessions) {
    if (!sessions.length) { setSessionContent('<p class="os-empty">No active sessions</p>'); return; }
    const groups = new Map();
    sessions.forEach((session) => { const id = String(session.client_id ?? ''); if (!groups.has(id)) groups.set(id, []); groups.get(id).push(session); });
    setSessionContent(Array.from(groups, ([id, rows]) => `<section class="gov-activity-group" data-client-id="${escapeHtml(id)}">
      <h4 class="os-card-title">${escapeHtml(clientNames.get(id) || id)} <code class="os-code">${escapeHtml(id)}</code></h4>
      <table class="os-table"><thead><tr><th>Client ID</th><th>Session ID</th><th>Started</th><th>Expires</th><th>Action</th></tr></thead><tbody>
      ${rows.map((session) => `<tr><td>${escapeHtml(session.client_id)}</td><td><code class="os-code">${escapeHtml(session.session_id)}</code></td>
      <td>${escapeHtml(formatDate(session.started_at))}</td><td>${escapeHtml(formatDate(session.expires_at))}</td><td>
      <button class="btn-revoke os-btn os-btn-destructive" data-client-id="${escapeHtml(id)}" ${revoking.has(id) ? 'disabled' : ''}>Revoke</button></td></tr>`).join('')}
      </tbody></table></section>`).join(''));
  }

  async function refreshSessions() {
    const token = isCurrent, read = ++sessionsRead;
    if (!_live(token) || typeof accessClient.getSessionsList !== 'function') return;
    try {
      const data = await accessClient.getSessionsList();
      if (!_live(token) || read !== sessionsRead) return;
      lastSessions = data.sessions || [];
      _paintSessionsCount(String(lastSessions.length), 'complete'); renderSessions(lastSessions);
    } catch (e) {
      if (!_live(token) || read !== sessionsRead) return;
      lastSessions = null; _paintSessionsCount('?', 'unknown');
      setSessionContent('<p class="os-callout" data-status="offline">Error loading sessions</p>');
    }
  }

  function _paintSessionsCount(text, completeness) {
    el.sessionsCount.textContent = text;
    el.sessionsCount.hidden = false;
    _setData(el.sessionsCount, 'completeness', completeness);
    el.sessionsCount.title = completeness === 'unknown' ? 'Sessions could not be read.' : '';
    el.sessionsExplanation.textContent = el.sessionsCount.title || 'Global activity across all clients.';
  }

  function handleSessionsClick(e) {
    if (!_active() || !e.target.classList.contains('btn-revoke')) return;
    handleRevokeSession(e.target.dataset.clientId);
  }

  async function handleRevokeSession(clientId) {
    if (revoking.has(clientId) || !p.confirm(`Revoke session for ${clientId}?`)) return;
    revoking.add(clientId);
    if (lastSessions) renderSessions(lastSessions);
    try {
      await accessClient.revokeSession({ client_id: clientId });
      if (!_active()) return;
      showToast(`Session revoked for ${clientId}`, 'success');
      await refreshSessions();
    } catch (e) {
      if (!_active()) return;
      showToast(`Revoke failed for ${clientId}: ` + e.message, 'error');
    } finally {
      revoking.delete(clientId);
      if (_active() && lastSessions) renderSessions(lastSessions);
    }
  }

  // --- client capability grants ((retired AP-9a) governance-panel.js:697-925) ----------------------

  async function refreshClientSettings() {
    const token = isCurrent, read = ++settingsRead, revision = settingsRevision;
    if (!_live(token) || typeof accessClient.getClientSettings !== 'function') return;
    try {
      const data = await accessClient.getClientSettings();
      if (!_live(token) || read !== settingsRead) return;
      if (revision !== settingsRevision) return refreshClientSettings();
      const clients = data.clients || [];
      grantVocabulary = data.grant_vocabulary || { clusters: {}, modes: [] };
      sessionTtl = data.session_ttl || null;
      systemPolicy = data.system_policy;
      renderSystemPolicy();
      clientNames = new Map(clients.filter((c) => c.display_name).map((c) => [c.client_id, c.display_name]));
      settingsClients = clients.filter((c) => c.is_bound && c.visible_in_ui);
      if (!settingsClients.some((c) => c.client_id === selectedClientId)) selectedClientId = settingsClients[0]?.client_id ?? null;
      renderClientSettings(); _render();
      if (lastSessions) renderSessions(lastSessions);
    } catch (e) {
      if (!_live(token) || read !== settingsRead) return;
      settingsClients = [];
      el.systemPolicy.hidden = true;
      el.clients.innerHTML = '<p class="os-callout" data-status="offline">Client selection unavailable — error loading client settings. Refresh clients to retry.</p>';
    }
  }

  // The read-only block (BL-194 B0-3): what the system policy manages, or why
  // it is unavailable (then every grant is refused: the empty grant editor
  // below is explained), or that an older server does not report it.
  function renderSystemPolicy() {
    const view = systemPolicyView(systemPolicy);
    const title = `<h4 id="governance-system-policy-title">${escapeHtml(SYSTEM_POLICY_TITLE)}</h4>`;
    let body;
    if (view.state === 'not_reported') {
      body = `<p class="os-callout" data-status="stale">${escapeHtml(SYSTEM_POLICY_NOT_REPORTED)}</p>`;
    } else if (view.state === 'unavailable') {
      const reason = view.reason ? `: ${view.reason}` : '';
      body = `<p class="os-callout gov-system-policy-unavailable" data-status="offline" role="status">`
        + `<strong>${escapeHtml(SYSTEM_POLICY_UNAVAILABLE)}</strong>${escapeHtml(reason)}. `
        + `${escapeHtml(SYSTEM_POLICY_REFUSED)}</p>`;
    } else if (view.rows.length === 0) {
      body = `<p class="os-meta">${escapeHtml(SYSTEM_POLICY_NONE)}</p>`;
    } else {
      const head = SYSTEM_POLICY_COLUMNS.map((c) => `<th scope="col">${escapeHtml(c)}</th>`).join('');
      const rows = view.rows.map((r) => `<tr data-system-cluster="${escapeHtml(r.cluster)}">`
        + `<td><code>${escapeHtml(r.cluster)}</code></td><td><code>${escapeHtml(r.holder)}</code></td>`
        + `<td>${escapeHtml(r.actions)}</td><td>${escapeHtml(r.mode)}</td><td>${escapeHtml(r.channel)}</td></tr>`).join('');
      body = `<p class="os-meta">${escapeHtml(SYSTEM_POLICY_INTRO)}</p>`
        + `<div class="gov-system-policy-table"><table class="os-table os-compact">`
        + `<thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    el.systemPolicy.innerHTML = title + body;
    el.systemPolicy.hidden = false;
  }

  function renderClientSettings(restoreFocus = false) {
    restoreFocus = restoreFocus || Boolean(el.clients.contains?.(doc.activeElement));
    const list = el.clients.querySelector?.('.gov-client-list');
    const scroll = list?.scrollTop || 0;
    const client = settingsClients.find((c) => c.client_id === selectedClientId);
    if (!client) { el.clients.innerHTML = '<p class="os-empty">No bound clients visible in the UI</p>'; return; }
    el.clients.innerHTML = `<div class="gov-master-detail" data-selected-client="${escapeHtml(selectedClientId)}">
      <nav class="gov-client-list os-scroll-body" aria-label="Configuration clients" tabindex="0">
      ${settingsClients.map((c) => `<button type="button" class="gov-client-option os-btn os-btn-secondary" data-select-client="${escapeHtml(c.client_id)}" aria-pressed="${c.client_id === selectedClientId}">
      <span>${escapeHtml(c.display_name || c.client_id)}</span><code>${escapeHtml(c.client_id)}</code></button>`).join('')}</nav>
      <div class="gov-selected-settings" aria-label="Selected client settings">${renderClientCard(client, grantVocabulary)}</div></div>`;
    const nextList = el.clients.querySelector?.('.gov-client-list');
    if (nextList) nextList.scrollTop = scroll;
    if (restoreFocus) Array.from(el.clients.querySelectorAll?.('[data-select-client]') || [])
      .find((n) => n.dataset.selectClient === selectedClientId)?.focus?.({ preventScroll: true });
  }

  function renderClientCard(client, vocabulary) {
    const slot = client.client_id;
    const displayName = client.display_name || slot;
    const wsRootEmpty = !client.workspace_root || !String(client.workspace_root).trim();
    const wsRoot = wsRootEmpty ? '(not set)' : client.workspace_root;
    const wsRootWarning = wsRootEmpty
      ? '<div class="os-callout" data-status="degraded">No workspace_root set — this client has no filesystem boundary; file access is denied until one is configured.</div>'
      : '';
    // F185-58: the workspace root is a field (a read-only input with the shared
    // outline and focus ring) beside the button that changes it; the change
    // itself is still the preview -> apply modal.
    const rootId = `gov-root-${slot}`;
    return `
          <div class="gov-client os-card" data-slot="${escapeHtml(slot)}">
            <details class="gov-client-details" open>
              <summary class="gov-client-head">
                <span class="gov-client-name os-card-title">${escapeHtml(displayName)}</span>
              </summary>
              <div class="gov-client-body">
                <div class="gov-client-meta os-meta">
                  Slot: <span class="gov-value">${escapeHtml(slot)}</span>
                </div>
                <div class="gov-root-field">
                  <label for="${escapeHtml(rootId)}" class="os-meta-label">Workspace root</label>
                  <div class="gov-client-actions">
                    <input type="text" id="${escapeHtml(rootId)}" class="gov-root-input os-input" readonly
                           value="${escapeHtml(wsRootEmpty ? '' : client.workspace_root)}" placeholder="${escapeHtml(wsRoot)}"
                           title="Read-only: use Change root… to set a new root" />
                    <button class="btn-change-root os-btn os-btn-secondary"
                            data-client-id="${escapeHtml(slot)}"
                            ${rootSaving.has(slot) ? 'disabled' : ''}
                            data-current-root="${escapeHtml(client.workspace_root || '')}">Change root…</button>
                  </div>
                </div>
                ${wsRootWarning}
                ${grantFeedback.has(slot) && grantFeedback.get(slot).expires > p.now() ? `<div class="os-callout grant-feedback" data-client-id="${escapeHtml(slot)}" data-status="${grantFeedback.get(slot).status}" role="status">${escapeHtml(grantFeedback.get(slot).message)}</div>` : ''}
                ${renderGrantGroups(client, vocabulary)}
              </div>
            </details>
          </div>`;
  }

  function renderGrantGroups(client, vocabulary) {
    const grants = client.grants || {};
    const slot = client.client_id;
    const help = escapeHtml(grantModeHelp(sessionTtl));
    // A system-managed cluster is policy, never a grant group (the gate's
    // vocabulary omits it; the served system policy names it).
    const managed = systemClusters(systemPolicy);
    return Object.keys(vocabulary.clusters || {}).filter((cluster) => !managed.has(cluster)).sort().map((cluster) => {
      const helpId = `grant-help-${slot}-${cluster}`;
      const rows = (vocabulary.clusters[cluster] || []).map((kind) => {
        const current = (grants[cluster] || {})[kind] || '';
        const selectId = `grant-${slot}-${cluster}-${kind}`;
        const options = grantModeOptions(cluster, vocabulary.modes, current).map(([mode, disabled]) => `
                      <option value="${escapeHtml(mode)}" ${mode === current ? 'selected' : ''}${disabled ? ' disabled' : ''}>${escapeHtml(GRANT_MODE_LABELS[mode] || mode)}</option>`).join('');
        return `
                  <div class="gov-grant-row">
                    <label for="${escapeHtml(selectId)}">${escapeHtml(kind)}</label>
                    <select id="${escapeHtml(selectId)}" class="grant-mode os-select"
                            data-client-id="${escapeHtml(slot)}"
                            data-cluster="${escapeHtml(cluster)}"
                            data-kind="${escapeHtml(kind)}"
                            data-current="${escapeHtml(current)}"${grantSaving.has(JSON.stringify([slot, cluster, kind])) ? ' disabled' : ''}>${options}
                    </select>
                  </div>`;
      }).join('');
      return `
                <details class="gov-cluster os-disclosure" open>
                  <summary>${escapeHtml(cluster)} <span class="gov-help-toggle grant-help-toggle" role="button" tabindex="0"
                        aria-expanded="false" aria-controls="${escapeHtml(helpId)}"
                        title="What do the modes mean?">ⓘ</span></summary>
                  <div class="gov-grant-list">
                    <div class="os-callout grant-help" data-status="info" id="${escapeHtml(helpId)}" hidden>${help}</div>${rows}
                  </div>
                </details>`;
    }).join('');
  }

  function handleClientsClick(e) {
    if (!_active()) return;
    const selection = e.target.closest('[data-select-client]');
    if (selection) {
      const id = selection.dataset.selectClient;
      if (id !== selectedClientId && settingsClients.some((c) => c.client_id === id)) { selectedClientId = id; renderClientSettings(true); }
      return;
    }
    const toggle = e.target.closest('.grant-help-toggle');
    if (toggle) {
      e.preventDefault();
      toggleGrantHelp(toggle);
      return;
    }
    const btn = e.target.closest('.btn-change-root');
    if (!btn || btn.dataset.clientId !== selectedClientId
        || !settingsClients.some((c) => c.client_id === btn.dataset.clientId)) return;
    showWorkspaceRootChangeModal(btn.dataset.clientId, btn.dataset.currentRoot || null);
  }

  function handleClientsKeydown(e) {
    if (!_active() || (e.key !== 'Enter' && e.key !== ' ')) return;
    const toggle = e.target.closest('.grant-help-toggle');
    if (!toggle) return;
    e.preventDefault();
    toggleGrantHelp(toggle);
  }

  function toggleGrantHelp(toggle) {
    // (retired AP-9a) governance-panel.js:846-855; the explanation is found in its own group
    // (no document-wide id lookup).
    const group = toggle.closest('details');
    const help = group ? group.querySelector('.grant-help') : null;
    if (!help) return;
    const show = help.hidden;
    help.hidden = !show;
    toggle.setAttribute('aria-expanded', String(show));
    if (show) group.open = true;
  }

  async function handleGrantChange(e) {
    if (!_active()) return;
    const select = e.target;
    if (select.tagName !== 'SELECT' || !select.classList.contains('grant-mode')) return;
    const token = isCurrent;
    const { clientId, cluster, kind } = select.dataset;
    if (selectedClientId !== clientId || !settingsClients.some((c) => c.client_id === clientId)) return;
    const key = JSON.stringify([clientId, cluster, kind]);
    if (grantSaving.has(key)) return;
    grantSaving.add(key);
    const previous = select.dataset.current || '';
    const mode = select.value;
    _setGrantSaving(select, true);
    try {
      const resp = mode === ''
        ? await accessClient.revokeClientGrant(clientId, cluster, kind)
        : await accessClient.setClientGrant(clientId, { cluster, kind, mode });
      if (disposed) return;
      settingsRevision++;
      const client = settingsClients.find((c) => c.client_id === clientId);
      if (client) { client.grants = { ...client.grants, [cluster]: { ...client.grants?.[cluster], [kind]: mode } }; }
      select.dataset.current = mode;
      let msg = `${cluster}/${kind} → ${GRANT_MODE_LABELS[mode] || mode}`;
      const remaining = resp && resp.pending_remaining_manual;
      if (typeof remaining === 'number' && remaining > 0) {
        msg += ` — ${remaining} pending request${remaining === 1 ? '' : 's'} remain${remaining === 1 ? 's' : ''} manual`;
      }
      rememberGrantFeedback(clientId, 'info', msg);
      if (_live(token) && selectedClientId === clientId) showGrantFeedback(select, 'info', msg);
    } catch (err) {
      if (disposed) return;
      select.value = previous;
      const message = `${cluster}/${kind} not changed: ${err.message}`;
      rememberGrantFeedback(clientId, 'offline', message);
      if (_live(token) && selectedClientId === clientId) showGrantFeedback(select, 'error', message);
    } finally {
      grantSaving.delete(key);
      if (!disposed) _setGrantSaving(select, false);
      if (_active() && selectedClientId === clientId && settingsClients.some((c) => c.client_id === clientId)
          && el.clients.contains && !el.clients.contains(select)) renderClientSettings();
    }
  }

  function _setGrantSaving(select, saving) {
    select.disabled = saving;
    const group = select.closest('.gov-cluster');
    if (!group) return;
    const busy = saving || !!group.querySelector('select.grant-mode:disabled');
    group.classList.toggle('resolving', busy);
  }

  function showGrantFeedback(select, type, message) {
    const body = select.closest('.gov-client-body');
    if (!body) return;
    const existing = body.querySelector('.grant-feedback');
    if (existing) existing.remove();
    const feedback = _el('div', { className: 'os-callout grant-feedback', text: message });
    _setData(feedback, 'status', type === 'error' ? 'offline' : 'info');
    _setData(feedback, 'client-id', select.dataset.clientId);
    const anchor = body.querySelector('.gov-client-meta');
    if (anchor) anchor.insertAdjacentElement('afterend', feedback);
    else body.prepend(feedback);
    const entry = grantFeedback.get(select.dataset.clientId);
    if (entry?.message === message) entry.node = feedback;
  }

  function rememberGrantFeedback(clientId, status, message) {
    const entry = { message, status, expires: p.now() + GRANT_FEEDBACK_MS };
    grantFeedback.set(clientId, entry);
    _later(() => {
      entry.node?.remove();
      if (grantFeedback.get(clientId) !== entry) return;
      grantFeedback.delete(clientId);
      if (!_active() || selectedClientId !== clientId) return;
      const visible = el.clients.querySelector?.('.grant-feedback');
      if (visible?.dataset.clientId === clientId && visible.textContent === message) visible.remove();
    }, GRANT_FEEDBACK_MS);
  }

  // --- per-client workspace root ((retired AP-9a) governance-panel.js:929-1081) ---------------------

  function showWorkspaceRootChangeModal(slotId, currentRoot) {
    if (rootSaving.has(slotId)) return;
    const { modal, close, show, open } = _modal('ws-root-modal');
    const activation = isCurrent;
    modal.innerHTML = `
      <div class="preview-modal-content os-card os-card-floating">
        <div class="preview-modal-header os-card-head">
          <h3 class="os-card-title">Change Workspace Root — ${escapeHtml(slotId)}</h3>
          <button class="preview-close os-btn os-btn-secondary os-btn-icon" data-glyph="dismiss" aria-label="Close">×</button>
        </div>
        <div class="workspace-field">
          <span class="field-label os-meta-label">Current:</span>
          <code class="os-code">${escapeHtml(currentRoot || '(not set)')}</code>
        </div>
        <div class="workspace-field">
          <label for="ws-root-input" class="os-meta-label">New root:</label>
          <input type="text" id="ws-root-input" class="os-input" placeholder="e.g. D:\\Projects\\Gepetto" />
          <p id="ws-root-inline-error" class="os-callout" data-status="offline" style="display:none;"></p>
        </div>
        <div id="ws-root-preview-banner" class="ws-preview-banner"></div>
        <div class="preview-modal-actions os-card-actions">
          <button id="ws-root-cancel" class="os-btn os-btn-secondary">Cancel</button>
          <button id="ws-root-apply" class="os-btn os-btn-primary" disabled>Apply</button>
        </div>
      </div>
    `;
    const closeBtn = modal.querySelector('.preview-close');
    const cancelBtn = modal.querySelector('#ws-root-cancel');
    const applyBtn = modal.querySelector('#ws-root-apply');
    const input = modal.querySelector('#ws-root-input');
    const banner = modal.querySelector('#ws-root-preview-banner');
    const inlineError = modal.querySelector('#ws-root-inline-error');
    let lastPreview = null;
    let lastPreviewRoot = null;
    let previewRead = 0;
    let applying = false;

    const clearInlineError = () => {
      inlineError.style.display = 'none';
      inlineError.textContent = '';
      inlineError.removeAttribute('title');
    };
    const showInlineError = (err) => {
      const fallbackByCode = {
        workspace_root_not_found: 'Path does not exist on disk.',
        workspace_root_not_directory: 'Path is not a directory.',
        workspace_root_invalid: 'Path could not be resolved.',
      };
      inlineError.textContent = err.message
        || (err.error && fallbackByCode[err.error])
        || err.error
        || `HTTP ${err.status}`;
      inlineError.style.display = '';
      if (err.error) inlineError.title = err.error;
    };

    closeBtn.addEventListener('click', close);
    cancelBtn.addEventListener('click', close);

    const refreshPreview = async () => {
      const proposed = input.value.trim();
      const read = ++previewRead;
      lastPreview = null; lastPreviewRoot = null; applyBtn.disabled = true;
      if (!proposed) {
        banner.innerHTML = '';
        applyBtn.disabled = true;
        lastPreview = null;
        return;
      }
      try {
        const resp = await accessClient.previewClientWorkspaceRoot(slotId, { workspace_root: proposed });
        if (!open() || !_live(activation) || read !== previewRead || input.value.trim() !== proposed) return;
        lastPreview = resp.preview || {}; lastPreviewRoot = proposed;
        banner.innerHTML = renderWorkspaceRootPreviewBanner(lastPreview);
        applyBtn.disabled = false;
      } catch (err) {
        if (!open() || !_live(activation) || read !== previewRead) return;
        banner.innerHTML = `<p class="os-callout" data-status="offline">Preview failed: ${escapeHtml(err.message)}</p>`;
        applyBtn.disabled = true;
        lastPreview = null;
      }
    };
    input.addEventListener('blur', refreshPreview);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        refreshPreview();
      }
    });
    input.addEventListener('input', () => { clearInlineError(); previewRead++; lastPreview = null; lastPreviewRoot = null; applyBtn.disabled = true; });

    applyBtn.addEventListener('click', async () => {
      const proposed = input.value.trim();
      if (!open() || applying || rootSaving.has(slotId) || !proposed || !lastPreview || proposed !== lastPreviewRoot) return;
      applying = true;
      rootSaving.add(slotId);
      input.disabled = true;
      const token = isCurrent;
      clearInlineError();
      applyBtn.disabled = true;
      try {
        await accessClient.updateClientWorkspaceRoot(slotId, { workspace_root: proposed });
        if (disposed) return;
        settingsRevision++;
        if (_active()) showToast(`Workspace root updated for ${slotId}`, 'success');
        close();
        if (!_active()) return;
        await refreshClientSettings();
        if (!_active()) return;
        await refreshSessions();
        if (!_active()) return;
        await refreshPending();
      } catch (err) {
        // access-client.js:7-15 WorkspaceRootError, matched by name (no global class).
        if (!_active()) return;
        if (open() && _live(token) && err && err.name === 'WorkspaceRootError' && err.status === 400) showInlineError(err);
        else showToast(`Apply failed for ${slotId}: ` + err.message, 'error');
        if (open()) applyBtn.disabled = false;
      } finally {
        applying = false; rootSaving.delete(slotId);
        if (open()) input.disabled = false;
        if (_active() && selectedClientId === slotId && settingsClients.some((c) => c.client_id === slotId)) renderClientSettings();
      }
    });

    modal.setAttribute('aria-label', `Change workspace root for ${slotId}`);
    show();
    _later(() => { if (open()) input.focus(); }, 0);
  }

  function renderWorkspaceRootPreviewBanner(preview) {
    const lines = [];
    if (preview.current_root === preview.proposed_root) {
      lines.push('<p class="os-callout" data-status="info">No change — proposed root matches current.</p>');
    } else {
      if (preview.would_invalidate_active_session) {
        const ids = (preview.affected_session_ids || []).map((s) => `<code class="os-code">${escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="os-callout" data-status="degraded">Active session will be revoked: ${ids}</p>`);
      }
      if (preview.would_invalidate_session_request) {
        lines.push('<p class="os-callout" data-status="degraded">Pending session request will be invalidated.</p>');
      }
      if (preview.would_invalidate_pending_writes) {
        const ids = (preview.affected_pending_request_ids || []).map((s) => `<code class="os-code">${escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="os-callout" data-status="degraded">Pending write requests will be rejected: ${ids}</p>`);
      }
      if (lines.length === 0) {
        lines.push('<p class="os-callout" data-status="info">No active sessions or pending requests affected.</p>');
      }
    }
    return lines.join('');
  }

  // --- D2 port ((retired AP-9a) governance-panel.js:45-144) ---------------------------------------

  async function activate(ctx = {}) {
    const token = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !token()) return;          // late activation: nothing
    if (isCurrent) return;                                 // idempotent: one timer set
    isCurrent = token;

    if (p.accessStatus() === 'offline') {                  // :48-56, no timers
      el.content.hidden = true;
      el.offline.hidden = false;
      // M6: follow the Access status while this activation lasts; the panel
      // leaves offline when Access comes back, without a re-open.
      if (typeof p.onAccessStatusChange === 'function') {
        offAccess = p.onAccessStatusChange((status) => {
          if (status !== 'online' || !_live(token)) return;
          _stopFollowingAccess();
          _goOnline(token);
        });
      }
      return;
    }
    await _goOnline(token);
  }

  function _stopFollowingAccess() {
    if (offAccess) offAccess();
    offAccess = null;
  }

  async function _goOnline(token) {
    el.content.hidden = false;
    el.offline.hidden = true;

    // Timers start NOW, on the current activation, never after an await
    // (F185-03). Cadence as today: pending 2 s while visible, sessions 30 s.
    pendingTimer = p.setInterval(() => {
      if (doc.visibilityState === 'visible') refreshPending();
    }, GOVERNANCE_PENDING_POLL_MS);
    sessionsTimer = p.setInterval(() => { refreshSessions(); }, GOVERNANCE_SESSIONS_POLL_MS);

    // Initial load (:208-210).
    await refreshPending();
    if (!_live(token)) return;
    await refreshSessions();
    if (!_live(token)) return;
    await refreshClientSettings();
  }

  function deactivate() {
    // Safe whether or not activate() ran or finished; cards and markers stay.
    Array.from(modalClosers.values()).reverse().forEach((close) => close(false));
    _stopFollowingAccess();
    isCurrent = null;
    if (pendingTimer) p.clearInterval(pendingTimer);
    if (sessionsTimer) p.clearInterval(sessionsTimer);
    pendingTimer = null;
    sessionsTimer = null;
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    timeouts.forEach((id) => p.clearTimeout(id));
    timeouts.clear();
    grantFeedback.clear();
    overlays.forEach((node) => _detach(node));
    overlays.clear();
    domListeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    domListeners.length = 0;
    _detach(el.root);
  }

  return { mount, activate, deactivate, dispose, getPendingSummary };
}
