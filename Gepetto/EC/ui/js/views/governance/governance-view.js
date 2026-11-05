// No fetch, no storage, no window/document globals. Final-path Governance view (D2 port).
//
// WHY: the classic panel this view replaced ((retired AP-9a)
// (retired AP-9a) panels/governance-panel.js) trusted HTTP success. It asked for 200 rows from
// an endpoint that caps at 100 and treated the capped list as complete
// (F185-01), dropped a card the moment approve/reject answered 2xx whatever
// the typed outcome said (F185-02), showed a gate refusal or a 404 as
// "unknown" (F185-08/09), and started its timers after an await, so a quick
// tab switch could leave two sets running (F185-03). This view kept the
// panel's markup and behaviour and changed only the truth rules:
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
// Timers start synchronously on a current activation and every await
// re-checks isCurrent() before touching DOM, state or timers. PendingReconcile
// (the panels/reconcile-pending.js ES module) comes in as a port, passed by
// app/factories.js; clients, timers, clock, confirm and the Access status come
// in as ports too.
//
// Provenance: `<file>:<lines>` cites below, and bare `:<lines>` cites under a
// section header, name the classic files retired in AP-9a (251d37ed). They are
// history for the line map, not code this page loads.

import {
  PENDING_WRITE_LIMIT, classifyWritePendingList, authoritativeKindsFor, formatPendingBadge,
} from '../../shared/pending-contract.js';
import { classifyWriteAction, classifySessionAction } from './action-outcomes.js';

// (retired AP-9a) governance-panel.js:87-96.
export const GOVERNANCE_PENDING_POLL_MS = 2000;
export const GOVERNANCE_SESSIONS_POLL_MS = 30000;
// (retired AP-9a) governance-panel.js:1135, :924.
const TOAST_MS = 3000;
const GRANT_FEEDBACK_MS = 8000;

// (retired AP-9a) governance-panel.js:677-682.
export const GRANT_MODE_LABELS = {
  '': 'Not granted',
  auto: 'Auto',
  session: 'Session',
  confirmation: 'Confirmation',
};

// (retired AP-9a) governance-panel.js:690-695.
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

function _hostPlatform() {
  const host = globalThis;
  return {
    setInterval: (fn, ms) => host.setInterval(fn, ms),
    clearInterval: (id) => host.clearInterval(id),
    setTimeout: (fn, ms) => host.setTimeout(fn, ms),
    clearTimeout: (id) => host.clearTimeout(id),
    now: () => Date.now(),
    confirm: (text) => (typeof host.confirm === 'function' ? host.confirm(text) : false),
    // Fallback only. (retired AP-4c-2) main.js:154-156 published
    // window.lastAccessStatus; nothing sets it now. The app passes
    // platform.accessStatus (app/factories.js createHostPlatform), fed by the
    // status summary (app/entry.js), so this default reads undefined.
    accessStatus: () => host.lastAccessStatus,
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

/**
 * Why an action is not confirmed, in the operator's words: HTTP status and
 * the DTO's reason, never "success" (F185-08/09).
 */
function _outcomeDetail(action, outcome) {
  const body = outcome.body && typeof outcome.body === 'object' ? outcome.body : {};
  const reason = body.reason || body.message || body.error || null;
  const tail = reason ? ` — ${reason}` : '';
  if (action === 'approve' && body.outcome === 'rejected') {
    return `refused by the server${body.reason ? ` — ${body.reason}` : ''}`;
  }
  if (body.outcome === 'not_pending' && body.resolved_by) {
    return `already resolved by ${body.resolved_by}${body.resolved_at ? ` at ${body.resolved_at}` : ''}`;
  }
  if (outcome.status === 404) return `not found (HTTP 404)${tail}`;
  if (outcome.status === 403 || body.status === 'denied') {
    return `forbidden${outcome.status ? ` (HTTP ${outcome.status})` : ''}${tail}`;
  }
  if (body.denied === false) return 'nothing was denied';
  if (body.approved === false) return 'the server did not approve it';
  if (typeof outcome.status === 'number') return `HTTP ${outcome.status}${tail}`;
  if (reason) return reason;
  if (body.outcome) return `outcome ${body.outcome}`;
  return outcome.message || 'the response confirms nothing';
}

/** Marker text and class per typed outcome kind (no text exists today). */
function _outcomeMarker(action, outcome) {
  const verb = action === 'approve' ? 'Approval' : 'Rejection';
  switch (outcome.kind) {
    case 'terminal_success':
      return {
        kind: 'success',
        text: action === 'approve'
          ? 'Approved — waiting for the pending list to confirm'
          : 'Rejected — waiting for the pending list to confirm',
      };
    case 'in_progress':
      return { kind: 'pending', text: `${verb} accepted, not finished yet (${outcome.body?.outcome || 'pending'})` };
    case 'conflict':
      return { kind: 'conflict', text: `Not applied: ${_outcomeDetail(action, outcome)}` };
    case 'failure':
      return { kind: 'failure', text: `${verb} failed: ${_outcomeDetail(action, outcome)}` };
    default:
      return { kind: 'unconfirmed', text: `${verb} not confirmed: ${_outcomeDetail(action, outcome)}` };
  }
}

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
 *          accessStatus?: () => ('online'|'offline'|null)}} [options.platform]
 *   host timers, clock, confirm and the published Access status by default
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

  // Pending state ((retired AP-9a) governance-panel.js:16-27): retained cards survive deactivate.
  let cards = new Map();
  const markers = new Map();        // card key -> {kind, text}
  let lastRenderKey = null;
  let inFlight = false;
  let queued = false;
  let summary = null;               // null until the first read
  let clientNames = new Map();
  let sessionTtl = null;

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

  function _clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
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
    // (retired AP-9a) governance-panel.js:1104-1113.
    if (!dateStr) return '-';
    const date = new Date(dateStr);
    if (isNaN(date.getTime())) return dateStr;
    return date.toLocaleString();
  }

  function showToast(message, type = 'success') {
    // (retired AP-9a) governance-panel.js:1125-1136.
    overlays.forEach((node) => { if (node.id === 'toast') { _detach(node); overlays.delete(node); } });
    const toast = _el('div', { id: 'toast', className: `toast toast-${type}`, text: message });
    doc.body.appendChild(toast);
    overlays.add(toast);
    _later(() => { _detach(toast); overlays.delete(toast); }, TOAST_MS);
  }

  // --- mount ((retired AP-9a) governance-panel.js:146-191) ------------------------------------

  function _section(title, containerId, loadingText, withRefresh) {
    const section = _el('div', { className: 'governance-section' });
    let header = section;
    if (withRefresh) {
      header = _el('div', { className: 'section-header' });
      section.appendChild(header);
    }
    header.appendChild(_el('h3', { text: title }));
    const container = _el('div', { id: containerId });
    container.appendChild(_el('p', { className: 'loading-text', text: loadingText }));
    return { section, header, container };
  }

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;

    el.root = _el('div', { id: 'governance-panel-container' });
    el.content = _el('div', { className: 'governance-content' });

    const pending = _section('Pending Requests', 'governance-pending-list', 'Loading pending requests...', true);
    // New in this view: the truthful count and the completeness line (M2).
    el.count = _el('span', { id: 'governance-pending-count', className: 'pending-count' });
    pending.header.appendChild(el.count);
    el.refresh = _el('button', { id: 'governance-refresh-pending', className: 'header-btn', text: 'Refresh' });
    pending.header.appendChild(el.refresh);
    el.state = _el('div', { id: 'governance-pending-state', className: 'pending-state' });
    el.state.hidden = true;
    pending.section.appendChild(el.state);
    pending.section.appendChild(pending.container);
    el.pendingList = pending.container;

    const sessions = _section('Active Sessions', 'governance-sessions-container', 'Loading sessions...', false);
    sessions.section.appendChild(sessions.container);
    el.sessions = sessions.container;

    const clients = _section('Client Approval Settings', 'governance-clients-container',
      'Loading client settings...', false);
    clients.section.appendChild(clients.container);
    el.clients = clients.container;

    el.content.appendChild(pending.section);
    el.content.appendChild(sessions.section);
    el.content.appendChild(clients.section);
    el.root.appendChild(el.content);

    // (retired AP-9a) governance-panel.js:150-156.
    el.offline = _el('div', { className: 'governance-content' });
    el.offline.appendChild(_el('p', {
      className: 'governance-error', text: 'Access Service is offline. Governance panel unavailable.',
    }));
    el.offline.hidden = true;
    el.root.appendChild(el.offline);
    root.appendChild(el.root);

    // (retired AP-9a) governance-panel.js:59-83, :194-197: view-owned listeners.
    _on(el.refresh, 'click', () => { refreshPending(); });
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
    const renderKey = `${signature(cards)}#${markerKey}#${s.completeness}:${s.count}#${Array.from(clientNames).join()}`;
    if (renderKey === lastRenderKey) return;              // :340-346 diff guard
    lastRenderKey = renderKey;
    el.count.textContent = s.count;
    el.count.title = s.line;
    el.state.textContent = s.line;
    el.state.hidden = !s.line;
    el.state.className = s.line ? 'pending-state runtime-feedback feedback-warning' : 'pending-state';
    renderPendingList();
  }

  function _cardInner(item, key) {
    const writeLabel = (item.action || 'write').toUpperCase();
    const typeLabels = {
      write: `<span class="request-type write">${escapeHtml(writeLabel)}</span>`,
      session: '<span class="request-type session">SESSION</span>',
      unknown: '<span class="request-type unknown">UNKNOWN</span>',
    };
    const type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
    const previewBtn = type === 'write' && item.preview && !item.destination_path
      ? `<button class="preview-btn" data-id="${escapeHtml(item.id)}" data-key="${escapeHtml(key)}">Preview</button>`
      : '';
    const moveBlock = item.destination_path
      ? `<div class="request-move">
          <span class="move-endpoint move-source">${escapeHtml(item.summary)}</span>
          <span class="move-arrow" aria-hidden="true">&rarr;</span>
          <span class="move-endpoint move-destination">${escapeHtml(item.destination_path)}</span>
          ${item.destination_was_present
            ? '<span class="move-replaces">replaces existing file</span>'
            : '<span class="move-new">new path</span>'}
        </div>`
      : '';
    const marker = markers.get(key);
    const markerBlock = marker
      ? `<div class="request-outcome outcome-${marker.kind}" role="status">${escapeHtml(marker.text)}</div>`
      : '';
    return `
        <div class="request-header">
          ${typeLabels[type]}
          <span class="request-client">${escapeHtml(clientNames.get(item.client_id) || item.client_id)}</span>
          <span class="request-time">${formatTime(item.created_at)}</span>
        </div>
        <div class="request-summary">${escapeHtml(item.summary)}</div>
        ${moveBlock}
        ${markerBlock}
        <div class="request-actions">
          ${previewBtn}
          <button class="approve-btn action-approve" data-id="${escapeHtml(item.id)}" data-type="${type}">Approve</button>
          <button class="reject-btn action-deny" data-id="${escapeHtml(item.id)}" data-type="${type}">Reject</button>
        </div>
      `;
  }

  function _cardNodes() {
    return Array.from(el.pendingList.children).filter((n) => n.className === 'request-card');
  }

  function renderPendingList() {
    const list = el.pendingList;
    const sorted = Array.from(cards.values())
      .sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    // Placeholders (loading / empty / unknown) are not cards.
    Array.from(list.children).filter((n) => n.className !== 'request-card').forEach((n) => list.removeChild(n));

    if (sorted.length === 0) {
      _clear(list);
      const s = _summaryText();
      if (s.completeness === 'complete') {
        list.appendChild(_el('p', { className: 'empty-text', text: 'No pending requests' }));
      } else {
        // Never "clear": an unreadable or capped list is not an empty one.
        list.appendChild(_el('p', { className: 'empty-text pending-unknown', text: 'No pending requests shown — the list could not be fully read.' }));
      }
      return;
    }

    // Keyed survive-in-place (:367-405).
    const existing = new Map(_cardNodes().map((n) => [n.dataset.key, n]));
    const seen = new Set();
    sorted.forEach((item) => {
      const key = cardKey(item.kind, item.id);
      seen.add(key);
      const inner = _cardInner(item, key);
      let node = existing.get(key);
      if (!node) {
        node = _el('div', { className: 'request-card' });
        node.dataset.key = key;
        node.dataset.id = String(item.id);
        node.dataset.type = ['write', 'session'].includes(item.type) ? item.type : 'unknown';
        node.innerHTML = inner;
      } else if (node.innerHTML !== inner) {
        node.innerHTML = inner;
      }
      list.appendChild(node);
    });
    _cardNodes().forEach((n) => { if (!seen.has(n.dataset.key)) list.removeChild(n); });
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
    const outcome = await _typedOutcome(type, action, call);
    if (disposed) return;
    // The outcome is state; it is kept even if the operator has left the tab.
    const key = cardKey(type, id);
    const marker = _outcomeMarker(action, outcome);
    if (cards.has(key)) markers.set(key, marker);
    if (!_live(token)) return;
    _render();
    if (outcome.kind === 'terminal_success') {
      showToast(action === 'approve' ? 'Request approved ✓' : 'Request rejected', 'success');
    } else if (outcome.kind !== 'in_progress') {
      showToast(marker.text, 'error');
    }
    // The re-read decides whether the card goes (:497, :516).
    await refreshPending();
    if (!_live(token)) return;
    if (action === 'approve') await refreshSessions();   // :498
  }

  function handlePreview(key) {
    // (retired AP-9a) governance-panel.js:539-548: the staged projection, no fetch.
    const item = cards.get(key);
    if (!item) return;
    showPreviewModal(item.preview, item.id, item.summary, item.preview_truncated);
  }

  function _modal(id) {
    overlays.forEach((node) => { if (node.id === id) { _detach(node); overlays.delete(node); } });
    const modal = _el('div', { id, className: 'preview-modal' });
    overlays.add(modal);
    const close = () => { _detach(modal); overlays.delete(modal); };
    modal.addEventListener('click', (e) => { if (e.target === modal) close(); });
    return { modal, close };
  }

  function showPreviewModal(content, requestId, targetPath, truncated) {
    // (retired AP-9a) governance-panel.js:550-595.
    const { modal, close } = _modal('preview-modal');
    modal.innerHTML = `
      <div class="preview-modal-content">
        <div class="preview-modal-header">
          <h3>Preview: ${escapeHtml(targetPath)}</h3>
          <button class="preview-close">✕</button>
        </div>
        <pre class="preview-content">${escapeHtml(content)}</pre>
        ${truncated
          ? '<div class="preview-truncated">Preview truncated — this is not the whole change.</div>'
          : ''}
        <div class="preview-modal-actions">
          <button class="preview-approve-btn action-approve" data-id="${escapeHtml(requestId)}">Approve</button>
          <button class="preview-reject-btn action-deny" data-id="${escapeHtml(requestId)}">Reject</button>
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
    doc.body.appendChild(modal);
  }

  // --- active sessions ((retired AP-9a) governance-panel.js:599-667) -----------------------------

  async function refreshSessions() {
    const token = isCurrent;
    if (!_live(token) || typeof accessClient.getSessionsList !== 'function') return;
    let html;
    try {
      const data = await accessClient.getSessionsList();
      if (!_live(token)) return;
      const sessions = data.sessions || [];
      if (sessions.length === 0) {
        el.sessions.innerHTML = '<p class="empty-text">No active sessions</p>';
        return;
      }
      html = `
        <table class="governance-table">
          <thead>
            <tr>
              <th>Client ID</th>
              <th>Session ID</th>
              <th>Started</th>
              <th>Expires</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
      `;
      sessions.forEach((session) => {
        html += `
          <tr>
            <td>${escapeHtml(session.client_id)}</td>
            <td><code>${escapeHtml(session.session_id)}</code></td>
            <td>${escapeHtml(formatDate(session.started_at))}</td>
            <td>${escapeHtml(formatDate(session.expires_at))}</td>
            <td>
              <button class="btn-revoke action-deny" data-client-id="${escapeHtml(session.client_id)}">Revoke</button>
            </td>
          </tr>
        `;
      });
      html += '</tbody></table>';
    } catch (e) {
      if (!_live(token)) return;
      html = '<p class="error-text">Error loading sessions</p>';
    }
    el.sessions.innerHTML = html;
  }

  function handleSessionsClick(e) {
    if (!_active() || !e.target.classList.contains('btn-revoke')) return;
    handleRevokeSession(e.target.dataset.clientId);
  }

  async function handleRevokeSession(clientId) {
    if (!p.confirm(`Revoke session for ${clientId}?`)) return;
    const token = isCurrent;
    try {
      await accessClient.revokeSession({ client_id: clientId });
      if (!_live(token)) return;
      showToast('Session revoked', 'success');
      await refreshSessions();
    } catch (e) {
      if (!_live(token)) return;
      showToast('Revoke failed: ' + e.message, 'error');
    }
  }

  // --- client capability grants ((retired AP-9a) governance-panel.js:697-925) ----------------------

  async function refreshClientSettings() {
    const token = isCurrent;
    if (!_live(token) || typeof accessClient.getClientSettings !== 'function') return;
    try {
      const data = await accessClient.getClientSettings();
      if (!_live(token)) return;
      const clients = data.clients || [];
      const vocabulary = data.grant_vocabulary || { clusters: {}, modes: [] };
      sessionTtl = data.session_ttl || null;
      clientNames = new Map(clients.filter((c) => c.display_name).map((c) => [c.client_id, c.display_name]));
      const visibleClients = clients.filter((c) => c.is_bound && c.visible_in_ui);
      if (visibleClients.length === 0) {
        el.clients.innerHTML = '<p class="empty-text">No bound clients</p>';
      } else {
        el.clients.innerHTML = `
        <div class="runtime-cards">
          ${visibleClients.map((client) => renderClientCard(client, vocabulary)).join('')}
        </div>
      `;
      }
      _render();                                          // display names on the cards
    } catch (e) {
      if (!_live(token)) return;
      el.clients.innerHTML = '<p class="error-text">Error loading client settings</p>';
    }
  }

  function renderClientCard(client, vocabulary) {
    const slot = client.client_id;
    const displayName = client.display_name || slot;
    const wsRootEmpty = !client.workspace_root || !String(client.workspace_root).trim();
    const wsRoot = wsRootEmpty ? '(not set)' : client.workspace_root;
    const wsRootWarning = wsRootEmpty
      ? '<div class="runtime-feedback feedback-warning">No workspace_root set — this client has no filesystem boundary; file access is denied until one is configured.</div>'
      : '';
    return `
          <div class="runtime-card" data-slot="${escapeHtml(slot)}">
            <div class="runtime-buttons">
              <button class="btn-change-root"
                      data-client-id="${escapeHtml(slot)}"
                      data-current-root="${escapeHtml(client.workspace_root || '')}">Change root…</button>
            </div>
            <details class="runtime-card-details" open>
              <summary class="runtime-header">
                <span class="runtime-name">${escapeHtml(displayName)}</span>
              </summary>
              <div class="runtime-card-body">
                <div class="runtime-profile">
                  Slot: <span class="profile-value">${escapeHtml(slot)}</span>
                  · Workspace root: <span class="profile-value">${escapeHtml(wsRoot)}</span>
                </div>
                ${wsRootWarning}
                ${renderGrantGroups(client, vocabulary)}
              </div>
            </details>
          </div>`;
  }

  function renderGrantGroups(client, vocabulary) {
    const grants = client.grants || {};
    const modes = ['', ...(vocabulary.modes || [])];
    const slot = client.client_id;
    const help = escapeHtml(grantModeHelp(sessionTtl));
    return Object.keys(vocabulary.clusters || {}).sort().map((cluster) => {
      const helpId = `grant-help-${slot}-${cluster}`;
      const rows = (vocabulary.clusters[cluster] || []).map((kind) => {
        const current = (grants[cluster] || {})[kind] || '';
        const selectId = `grant-${slot}-${cluster}-${kind}`;
        const options = modes.map((mode) => `
                      <option value="${escapeHtml(mode)}" ${mode === current ? 'selected' : ''}>${escapeHtml(GRANT_MODE_LABELS[mode] || mode)}</option>`).join('');
        return `
                  <div class="param-row">
                    <label for="${escapeHtml(selectId)}">${escapeHtml(kind)}</label>
                    <select id="${escapeHtml(selectId)}" class="grant-mode"
                            data-client-id="${escapeHtml(slot)}"
                            data-cluster="${escapeHtml(cluster)}"
                            data-kind="${escapeHtml(kind)}"
                            data-current="${escapeHtml(current)}">${options}
                    </select>
                  </div>`;
      }).join('');
      return `
                <details class="param-group" open>
                  <summary>${escapeHtml(cluster)} <span class="param-info grant-help-toggle" role="button" tabindex="0"
                        aria-expanded="false" aria-controls="${escapeHtml(helpId)}"
                        title="What do the modes mean?">ⓘ</span></summary>
                  <div class="param-list">
                    <div class="runtime-feedback feedback-info grant-help" id="${escapeHtml(helpId)}" hidden>${help}</div>${rows}
                  </div>
                </details>`;
    }).join('');
  }

  function handleClientsClick(e) {
    if (!_active()) return;
    const toggle = e.target.closest('.grant-help-toggle');
    if (toggle) {
      e.preventDefault();
      toggleGrantHelp(toggle);
      return;
    }
    const btn = e.target.closest('.btn-change-root');
    if (!btn) return;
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
    const previous = select.dataset.current || '';
    const mode = select.value;
    _setGrantSaving(select, true);
    try {
      const resp = mode === ''
        ? await accessClient.revokeClientGrant(clientId, cluster, kind)
        : await accessClient.setClientGrant(clientId, { cluster, kind, mode });
      select.dataset.current = mode;
      let msg = `${cluster}/${kind} → ${GRANT_MODE_LABELS[mode] || mode}`;
      const remaining = resp && resp.pending_remaining_manual;
      if (typeof remaining === 'number' && remaining > 0) {
        msg += ` — ${remaining} pending request${remaining === 1 ? '' : 's'} remain manual`;
      }
      if (_live(token)) showGrantFeedback(select, 'info', msg);
    } catch (err) {
      select.value = previous;
      if (_live(token)) showGrantFeedback(select, 'error', `${cluster}/${kind} not changed: ${err.message}`);
    } finally {
      _setGrantSaving(select, false);
    }
  }

  function _setGrantSaving(select, saving) {
    select.disabled = saving;
    const group = select.closest('.param-group');
    if (!group) return;
    const busy = saving || !!group.querySelector('select.grant-mode:disabled');
    group.classList.toggle('resolving', busy);
  }

  function showGrantFeedback(select, type, message) {
    const body = select.closest('.runtime-card-body');
    if (!body) return;
    const existing = body.querySelector('.grant-feedback');
    if (existing) existing.remove();
    const feedback = _el('div', { className: `runtime-feedback feedback-${type} grant-feedback`, text: message });
    const anchor = body.querySelector('.runtime-profile');
    if (anchor) anchor.insertAdjacentElement('afterend', feedback);
    else body.prepend(feedback);
    _later(() => feedback.remove(), GRANT_FEEDBACK_MS);
  }

  // --- per-client workspace root ((retired AP-9a) governance-panel.js:929-1081) ---------------------

  function showWorkspaceRootChangeModal(slotId, currentRoot) {
    const { modal, close } = _modal('ws-root-modal');
    modal.innerHTML = `
      <div class="preview-modal-content">
        <div class="preview-modal-header">
          <h3>Change Workspace Root — ${escapeHtml(slotId)}</h3>
          <button class="preview-close">✕</button>
        </div>
        <div class="workspace-field">
          <span class="field-label">Current:</span>
          <code>${escapeHtml(currentRoot || '(not set)')}</code>
        </div>
        <div class="workspace-field">
          <label for="ws-root-input">New root:</label>
          <input type="text" id="ws-root-input" placeholder="e.g. D:\\Projects\\Gepetto" />
          <p id="ws-root-inline-error" class="error-text" style="display:none;"></p>
        </div>
        <div id="ws-root-preview-banner" class="ws-preview-banner"></div>
        <div class="preview-modal-actions">
          <button id="ws-root-apply" class="action-approve" disabled>Apply</button>
          <button id="ws-root-cancel" class="action-deny">Cancel</button>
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
      if (!proposed) {
        banner.innerHTML = '';
        applyBtn.disabled = true;
        lastPreview = null;
        return;
      }
      try {
        const resp = await accessClient.previewClientWorkspaceRoot(slotId, { workspace_root: proposed });
        lastPreview = resp.preview || {};
        banner.innerHTML = renderWorkspaceRootPreviewBanner(lastPreview);
        applyBtn.disabled = false;
      } catch (err) {
        banner.innerHTML = `<p class="error-text">Preview failed: ${escapeHtml(err.message)}</p>`;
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
    input.addEventListener('input', clearInlineError);

    applyBtn.addEventListener('click', async () => {
      const proposed = input.value.trim();
      if (!proposed || !lastPreview) return;
      const token = isCurrent;
      clearInlineError();
      applyBtn.disabled = true;
      try {
        await accessClient.updateClientWorkspaceRoot(slotId, { workspace_root: proposed });
        showToast(`Workspace root updated for ${slotId}`, 'success');
        close();
        if (!_live(token)) return;
        await refreshClientSettings();
        if (!_live(token)) return;
        await refreshSessions();
        if (!_live(token)) return;
        await refreshPending();
      } catch (err) {
        // access-client.js:7-15 WorkspaceRootError, matched by name (no global class).
        if (err && err.name === 'WorkspaceRootError' && err.status === 400) showInlineError(err);
        else showToast('Apply failed: ' + err.message, 'error');
        applyBtn.disabled = false;
      }
    });

    doc.body.appendChild(modal);
    _later(() => input.focus(), 0);
  }

  function renderWorkspaceRootPreviewBanner(preview) {
    const lines = [];
    if (preview.current_root === preview.proposed_root) {
      lines.push('<p class="info-text">No change — proposed root matches current.</p>');
    } else {
      if (preview.would_invalidate_active_session) {
        const ids = (preview.affected_session_ids || []).map((s) => `<code>${escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="warning-text">⚠️ Active session will be revoked: ${ids}</p>`);
      }
      if (preview.would_invalidate_session_request) {
        lines.push('<p class="warning-text">⚠️ Pending session request will be invalidated.</p>');
      }
      if (preview.would_invalidate_pending_writes) {
        const ids = (preview.affected_pending_request_ids || []).map((s) => `<code>${escapeHtml(s)}</code>`).join(', ') || '(none listed)';
        lines.push(`<p class="warning-text">⚠️ Pending write requests will be rejected: ${ids}</p>`);
      }
      if (lines.length === 0) {
        lines.push('<p class="info-text">No active sessions or pending requests affected.</p>');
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
      return;
    }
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
    overlays.forEach((node) => _detach(node));
    overlays.clear();
    domListeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    domListeners.length = 0;
    _detach(el.root);
  }

  return { mount, activate, deactivate, dispose, getPendingSummary };
}
