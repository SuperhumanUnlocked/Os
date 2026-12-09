// The non-modal approval card (BL-185 AP-5c; design §3, §9.1). No fetch of
// its own, no storage; its one timer (the toast's) comes through `platform`.
//
// It reads ONLY the status summary's `requests` (the same 10 s pending read
// the badge uses) and decides through the SAME AccessClient methods and typed
// outcome rules as Governance (views/governance/action-outcomes.js). It keeps
// no shadow pending state: what it remembers is presentation only (which
// id+state was already shown, dismissed or baselined), in memory, so a reload
// starts clean and Governance stays the full, authoritative workflow.
//
// §9.1, row by row:
//   - the first readable pending read of each kind is a BASELINE: it fills
//     Actions and never opens a card (no cascade of historic requests);
//   - a request first seen on a later read, in an actionable state, queues;
//     at most one card is visible; nothing is ranked by free text;
//   - a request without client, type and target gets Details -> Governance
//     only, never a quick Approve;
//   - Dismiss / Escape close the display only. The same id+state is not shown
//     again; a changed state queues it again;
//   - Approve / Reject call the Access method once (no automatic retry; a
//     request already in flight cannot be decided again). E17c (PL review
//     2026-11-07): the click CLOSES the card at once and the next queued
//     request shows; the typed outcome, never HTTP success, arrives as a toast
//     in the shared wording (shared/outcome-wording.js);
//   - the request itself is not removed by the click: it stays in Actions and
//     Governance until a later read from a COMPLETE source no longer lists it
//     (authoritativeKindsFor: a capped write page or an unread source proves
//     nothing); its id+state counts as shown, so it does not reopen a card;
//     a card still open leaves on that same authoritative read;
//   - another request meanwhile waits in the queue; cards never stack.
// Non-modal: no backdrop, the card never takes focus, its buttons are plain
// focusable buttons with visible labels, and closing it is never a rejection.
//
// Confirmation: Governance asks no confirmation for approve/reject
// (governance-view.js handleAction, :581-610; platform.confirm is used only
// for revoking a session, :713), so neither does the card. The injected
// `confirm` port exists for that shared rule and is not called today.

import { classifyWriteAction, classifySessionAction } from '../views/governance/action-outcomes.js';
import { outcomeMarker, OUTCOME_BADGE_STATUS } from '../shared/outcome-wording.js';

/** Row states a decision can still change. */
export const ACTIONABLE_STATES = Object.freeze({ write: ['pending'], session: ['pending'] });

const KIND_LABEL = { write: 'Write request', session: 'Session request' };

/** How long the outcome toast stays (E17c). */
export const OUTCOME_TOAST_MS = 4000;
/** The outcome toast's region (X-2b-3, F185-71: upper right, under the header). */
export const TOAST_REGION_CLASS = 'os-toast-region approval-toast-region';

function _hostTimers() {
  return {
    setTimeout: (fn, ms) => {
      const id = globalThis.setTimeout(fn, ms);
      if (id && typeof id.unref === 'function') id.unref();   // never holds a Node test process open
      return id;
    },
    clearTimeout: (id) => globalThis.clearTimeout(id),
  };
}

// The shared component classes (css/components.css, concept §D5a).
const BTN = {
  primary: 'os-btn os-btn-primary',
  secondary: 'os-btn os-btn-secondary',
  destructive: 'os-btn os-btn-destructive',
  icon: 'os-btn os-btn-secondary os-btn-icon',
};

/** The card's key for a request (one id-space per kind). */
export function requestKey(item) {
  return `${item.kind}:${item.id}`;
}

/** True when the card may offer Approve / Reject: client, type and target are all known. */
export function hasDecisionDetail(item) {
  return Boolean(item && item.id && item.client && item.type && item.target);
}

function _actionable(item) {
  return Boolean(item) && (ACTIONABLE_STATES[item.kind] || []).includes(item.state);
}

/**
 * The operator sentence for a typed outcome: the ONE table shared with the
 * Governance view (shared/outcome-wording.js, F185-40).
 *
 * @param {'approve'|'reject'} action
 * @param {{kind: string, status: (number|null), body: (object|null), message: (string|null)}} outcome
 * @returns {{kind: 'success'|'pending'|'conflict'|'failure'|'unconfirmed', text: string}}
 */
export function outcomeLine(action, outcome) {
  return outcomeMarker(action, outcome);
}

function _inside(node, target) {
  for (let n = target; n; n = n.parentNode) if (n === node) return true;
  return false;
}

/**
 * Create the approval card owner.
 *
 * @param {object} options
 * @param {{getSnapshot: () => object, subscribe: (fn: Function) => () => void}} options.statusSummary
 * @param {{approvePending: Function, rejectPending: Function,
 *          approveSessionRequest: Function, denySessionRequest: Function}} options.accessClient
 *   the app's ONE AccessClient (the same methods Governance calls)
 * @param {(id: string) => any} [options.navigate]  Details -> Governance
 * @param {any} [options.host]   the card element (shell.js creates it); null = no paint
 * @param {any} [options.doc]    the document (Escape inside the card dismisses)
 * @param {(text: string) => boolean} [options.confirm]  shared confirmation port (unused, see header)
 * @param {{setTimeout?: Function, clearTimeout?: Function}} [options.platform]  the toast timer; host timers by default
 * @returns {{mount(): void, dispose(): void,
 *            getState(): {current: (object|null), queue: string[], inFlight: string[],
 *                         outcome: (object|null), toast: (object|null)}}}
 */
export function createApprovalCard({
  statusSummary, accessClient, navigate, host = null, doc = null, confirm, platform,
} = {}) {
  if (!statusSummary || typeof statusSummary.subscribe !== 'function' || typeof statusSummary.getSnapshot !== 'function') {
    throw new Error('createApprovalCard: statusSummary.getSnapshot/subscribe is required');
  }
  void confirm;
  const timers = Object.assign(_hostTimers(), platform || {});
  const baseline = { write: false, session: false };
  const presented = new Map();      // key -> state already shown / dismissed / baselined
  const queue = [];                 // keys, in order of discovery
  let latest = new Map();           // key -> item from the latest snapshot
  let sources = { write: 'unknown', session: 'unknown' };
  let current = null;               // the item on the card
  const inFlight = new Set();       // keys whose decision has not answered yet
  let outcome = null;               // the last answer: {key, action, kind, text}
  let toast = null;                 // {node, timer, kind, text, status} while shown
  let offSummary = () => {};
  const listeners = [];
  let disposed = false;
  let mounted = false;

  // --- the queue ----------------------------------------------------------------

  function _eligible(item) {
    return _actionable(item) && presented.get(requestKey(item)) !== item.state;
  }

  function _showNext() {
    current = null;
    while (queue.length) {
      const item = latest.get(queue.shift());
      if (item && _eligible(item)) {
        current = item;
        presented.set(requestKey(item), item.state);
        break;
      }
    }
    _render();
  }

  function _close() {
    if (current) presented.set(requestKey(current), current.state);
    _showNext();
  }

  function _onSnapshot(snapshot) {
    if (disposed) return;
    const requests = snapshot && snapshot.requests;
    if (!requests || !requests.loaded) return;
    sources = { ...requests.sources };
    latest = new Map((requests.items || []).map((item) => [requestKey(item), item]));

    for (const kind of ['write', 'session']) {
      if (sources[kind] === 'unknown') continue;             // nothing new is known of this kind
      const items = (requests.items || []).filter((item) => item.kind === kind);
      if (!baseline[kind]) {
        // §9.1 row 1: the first readable read fills Actions, opens no card.
        baseline[kind] = true;
        items.forEach((item) => presented.set(requestKey(item), item.state));
        continue;
      }
      for (const item of items) {
        const key = requestKey(item);
        if (!_eligible(item)) {
          if (!_actionable(item)) presented.set(key, item.state);  // a later return to pending re-queues
          continue;
        }
        if ((current && requestKey(current) === key) || queue.includes(key)) continue;
        queue.push(key);
      }
    }

    if (current) {
      const key = requestKey(current);
      const now = latest.get(key);
      if (now) {
        current = now;                                       // the state shown is the server's
      } else if (sources[current.kind] === 'complete') {
        _showNext();                                          // authoritatively gone
        return;
      }
      _render();
      return;
    }
    _showNext();
  }

  // --- decisions ------------------------------------------------------------------

  async function decide(action) {
    if (!current || !hasDecisionDetail(current) || inFlight.has(requestKey(current))) return;
    const item = current;
    const key = requestKey(item);
    const call = item.kind === 'write'
      ? () => (action === 'approve' ? accessClient.approvePending(item.id) : accessClient.rejectPending(item.id))
      : () => (action === 'approve'
        ? accessClient.approveSessionRequest({ target_client_id: item.id })
        : accessClient.denySessionRequest({ target_client_id: item.id }));
    const classify = item.kind === 'write'
      ? (body) => classifyWriteAction(action, body)
      : (body) => classifySessionAction(action === 'approve' ? 'approve' : 'deny', body);
    // E17c: the card closes on the click; the queue moves on; the request
    // stays listed (Actions, Governance) until the authoritative re-read.
    inFlight.add(key);
    _close();
    let typed;
    try {
      const body = await call();
      typed = { kind: classify(body), status: null, body, message: null };
    } catch (e) {
      const body = e && e.body && typeof e.body === 'object' ? e.body : null;
      typed = {
        kind: body ? classify(body) : 'unconfirmed',
        status: e && typeof e.status === 'number' ? e.status : null,
        body,
        message: e && e.message ? String(e.message) : null,
      };
    }
    inFlight.delete(key);
    if (disposed) return;
    outcome = { key, action, ...outcomeLine(action, typed) };
    _showToast(outcome);
  }

  // --- the outcome toast (E17c) -------------------------------------------------

  function _clearToast() {
    if (!toast) return;
    timers.clearTimeout(toast.timer);
    if (toast.node && toast.node.parentNode) toast.node.parentNode.removeChild(toast.node);
    toast = null;
  }

  // X-2b-3 (F185-71): the toast stands in a region at the upper right under
  // the header, never over the composer. The region follows the card's host
  // (its sibling), so the layout can set it beside an open card; without a
  // host parent it lives in the body.
  let toastRegion = null;
  function _toastRegion(owner, body) {
    if (toastRegion && toastRegion.parentNode) return toastRegion;
    toastRegion = owner.createElement('div');
    toastRegion.className = TOAST_REGION_CLASS;
    const parent = host && host.parentNode && typeof host.parentNode.appendChild === 'function' ? host.parentNode : body;
    parent.appendChild(toastRegion);
    return toastRegion;
  }

  function _showToast(answer) {
    _clearToast();
    const status = OUTCOME_BADGE_STATUS[answer.kind] || 'unknown';
    const owner = (doc && typeof doc.createElement === 'function') ? doc : (host && host.ownerDocument) || null;
    const body = owner && owner.body && typeof owner.body.appendChild === 'function' ? owner.body : null;
    let node = null;
    if (body) {
      node = owner.createElement('div');
      node.className = 'os-toast approval-toast';
      node.textContent = answer.text;
      node.setAttribute('role', 'status');
      node.setAttribute('data-status', status);
      _toastRegion(owner, body).appendChild(node);
    }
    const shown = { node, kind: answer.kind, text: answer.text, status, timer: null };
    shown.timer = timers.setTimeout(() => { if (toast === shown) _clearToast(); }, OUTCOME_TOAST_MS);
    toast = shown;
  }

  function dismiss() {
    if (!current) return;
    _close();                                                // display only: no Access call
  }

  function details() {
    dismiss();
    if (typeof navigate === 'function') {
      Promise.resolve(navigate('governance')).catch(() => { /* navigation reports its own failure */ });
    }
  }

  // --- paint ------------------------------------------------------------------------

  function _el(tag, { className, text, attrs } = {}) {
    const node = host.ownerDocument.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, v);
    return node;
  }

  function _button(label, className, onClick, { disabled = false, aria } = {}) {
    const b = _el('button', { className, text: label, attrs: { type: 'button', ...(aria ? { 'aria-label': aria } : {}) } });
    b.disabled = disabled;
    b.addEventListener('click', onClick);
    return b;
  }

  function _render() {
    if (!host || !host.ownerDocument) return;
    while (host.firstChild) host.removeChild(host.firstChild);
    host.hidden = !current;
    if (!current) return;
    const item = current;
    host.setAttribute('data-kind', item.kind);

    const head = _el('div', { className: 'os-card-head' });
    head.appendChild(_el('h2', { className: 'os-card-title', text: KIND_LABEL[item.kind] || 'Request' }));
    const close = _button('×', BTN.icon, dismiss, { aria: 'Dismiss — the request stays pending' });
    close.setAttribute('data-glyph', 'dismiss');             // X-3b: the shell's icon family (components.css)
    head.appendChild(close);
    host.appendChild(head);

    const facts = _el('dl', { className: 'os-card-facts' });
    const fact = (label, value, status) => {
      facts.appendChild(_el('dt', { text: label }));
      const dd = _el('dd', { text: value || 'not provided' });
      if (status) {
        dd.className = 'os-badge';
        dd.setAttribute('data-status', status);
      }
      facts.appendChild(dd);
    };
    fact('Client', item.client);
    fact(item.kind === 'session' ? 'Request' : 'Operation', item.kind === 'session' ? 'session access' : item.type);
    fact(item.kind === 'session' ? 'Scopes' : 'Target', item.target);
    if (item.impact) fact('Impact', item.impact);
    fact('State', item.state, _actionable(item) ? 'pending' : 'info');
    host.appendChild(facts);

    const complete = hasDecisionDetail(item);
    if (!complete) {
      host.appendChild(_el('p', {
        className: 'os-card-note',
        text: 'Not enough detail to decide here. Open it in Governance.',
      }));
    }
    const row = _el('div', { className: 'os-card-actions' });
    if (complete) {
      row.appendChild(_button('Reject', BTN.destructive, () => decide('reject')));
      row.appendChild(_button('Approve', BTN.primary, () => decide('approve')));
    }
    row.appendChild(_button('Details', BTN.secondary, details));
    host.appendChild(row);
  }

  // --- lifecycle --------------------------------------------------------------------

  function mount() {
    if (mounted || disposed) return;
    mounted = true;
    if (doc && typeof doc.addEventListener === 'function') {
      const onKey = (event) => {
        if (event && event.key === 'Escape' && current && host && _inside(host, event.target)) dismiss();
      };
      doc.addEventListener('keydown', onKey);
      listeners.push([doc, 'keydown', onKey]);
    }
    _onSnapshot(statusSummary.getSnapshot());
    offSummary = statusSummary.subscribe(_onSnapshot);
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    offSummary();
    _clearToast();
    if (toastRegion && toastRegion.parentNode) toastRegion.parentNode.removeChild(toastRegion);
    toastRegion = null;
    listeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    listeners.length = 0;
    if (host) {
      while (host.firstChild) host.removeChild(host.firstChild);
      host.hidden = true;
    }
  }

  return {
    mount,
    dispose,
    approve: () => decide('approve'),
    reject: () => decide('reject'),
    dismiss,
    details,
    getState: () => ({
      current: current ? { ...current } : null,
      queue: queue.slice(),
      inFlight: Array.from(inFlight),
      outcome: outcome ? { ...outcome } : null,
      toast: toast ? { kind: toast.kind, text: toast.text, status: toast.status } : null,
    }),
  };
}
