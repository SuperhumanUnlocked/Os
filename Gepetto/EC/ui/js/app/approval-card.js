// The non-modal approval card (BL-185 AP-5c; design §3, §9.1). No fetch of
// its own, no timers, no storage, no globals.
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
//   - Approve / Reject call the Access method once; both are disabled while
//     the call is in flight and after any answer (no automatic retry). The
//     answer is the typed outcome, never HTTP success;
//   - the card leaves only when a later read from a COMPLETE source no longer
//     lists the request (authoritativeKindsFor: a capped write page or an
//     unread source proves nothing);
//   - another request meanwhile waits in the queue; cards never stack.
// Non-modal: no backdrop, the card never takes focus, its buttons are plain
// focusable buttons with visible labels, and closing it is never a rejection.
//
// Confirmation: Governance asks no confirmation for approve/reject
// (governance-view.js handleAction, :581-610; platform.confirm is used only
// for revoking a session, :713), so neither does the card. The injected
// `confirm` port exists for that shared rule and is not called today.

import { classifyWriteAction, classifySessionAction } from '../views/governance/action-outcomes.js';

/** Row states a decision can still change. */
export const ACTIONABLE_STATES = Object.freeze({ write: ['pending'], session: ['pending'] });

const KIND_LABEL = { write: 'Write request', session: 'Session request' };

// The shared component classes (css/components.css, concept §D5a).
const BTN = {
  primary: 'os-btn os-btn-primary',
  secondary: 'os-btn os-btn-secondary',
  destructive: 'os-btn os-btn-destructive',
  icon: 'os-btn os-btn-secondary os-btn-icon',
};
// Outcome kind -> badge status (label + shape + colour).
const OUTCOME_STATUS = { success: 'healthy', pending: 'pending', failure: 'offline', unconfirmed: 'degraded' };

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
 * The operator sentence for a typed outcome (the Governance vocabulary:
 * success is "waiting for the pending list to confirm", never "done").
 *
 * @param {'approve'|'reject'} action
 * @param {{kind: string, status: (number|null), body: (object|null), message: (string|null)}} outcome
 * @returns {{kind: 'success'|'pending'|'failure'|'unconfirmed', text: string}}
 */
export function outcomeLine(action, outcome) {
  const verb = action === 'approve' ? 'Approval' : 'Rejection';
  const body = outcome.body && typeof outcome.body === 'object' ? outcome.body : {};
  const reason = body.reason || body.message || body.error || outcome.message || '';
  const http = typeof outcome.status === 'number' ? `HTTP ${outcome.status}` : '';
  const why = [http, reason].filter(Boolean).join(' — ');
  switch (outcome.kind) {
    case 'terminal_success':
      return {
        kind: 'success',
        text: `${action === 'approve' ? 'Approved' : 'Rejected'} — waiting for the pending list to confirm`,
      };
    case 'in_progress':
      return { kind: 'pending', text: `${verb} accepted, still executing — the request stays pending` };
    case 'failure':
      return { kind: 'failure', text: `${verb} failed${why ? `: ${why}` : ''}` };
    case 'conflict':
      return { kind: 'failure', text: `Already resolved elsewhere${body.outcome ? ` (${body.outcome})` : ''}` };
    default:
      return { kind: 'unconfirmed', text: `${verb} not confirmed${why ? `: ${why}` : ''}` };
  }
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
 * @returns {{mount(): void, dispose(): void,
 *            getState(): {current: (object|null), phase: string, queue: string[], outcome: (object|null)}}}
 */
export function createApprovalCard({ statusSummary, accessClient, navigate, host = null, doc = null, confirm } = {}) {
  if (!statusSummary || typeof statusSummary.subscribe !== 'function' || typeof statusSummary.getSnapshot !== 'function') {
    throw new Error('createApprovalCard: statusSummary.getSnapshot/subscribe is required');
  }
  void confirm;
  const baseline = { write: false, session: false };
  const presented = new Map();      // key -> state already shown / dismissed / baselined
  const queue = [];                 // keys, in order of discovery
  let latest = new Map();           // key -> item from the latest snapshot
  let sources = { write: 'unknown', session: 'unknown' };
  let current = null;               // the item on the card
  let phase = 'idle';               // idle | in_flight | answered
  let outcome = null;               // {action, kind, text}
  let busyAction = null;            // the decision in flight, for aria-busy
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
    phase = 'idle';
    outcome = null;
    busyAction = null;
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
    if (!current || phase !== 'idle' || !hasDecisionDetail(current)) return;
    const item = current;
    const call = item.kind === 'write'
      ? () => (action === 'approve' ? accessClient.approvePending(item.id) : accessClient.rejectPending(item.id))
      : () => (action === 'approve'
        ? accessClient.approveSessionRequest({ target_client_id: item.id })
        : accessClient.denySessionRequest({ target_client_id: item.id }));
    const classify = item.kind === 'write'
      ? (body) => classifyWriteAction(action, body)
      : (body) => classifySessionAction(action === 'approve' ? 'approve' : 'deny', body);
    phase = 'in_flight';
    busyAction = action;
    outcome = null;
    _render();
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
    // The card moved on meanwhile (an authoritative read removed the request):
    // the answer is Governance's to show now, not this card's.
    if (disposed || !current || requestKey(current) !== requestKey(item)) return;
    phase = 'answered';
    busyAction = null;
    outcome = { action, ...outcomeLine(action, typed) };
    _render();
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
    host.setAttribute('data-phase', phase);

    const head = _el('div', { className: 'os-card-head' });
    head.appendChild(_el('h2', { className: 'os-card-title', text: KIND_LABEL[item.kind] || 'Request' }));
    head.appendChild(_button('×', BTN.icon, dismiss, { aria: 'Dismiss — the request stays pending' }));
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
    if (phase === 'in_flight') {
      host.appendChild(_el('p', {
        className: 'os-card-outcome os-card-note', text: 'Sending…', attrs: { role: 'status' },
      }));
    } else if (outcome) {
      host.appendChild(_el('p', {
        className: 'os-card-outcome os-card-note os-badge',
        text: outcome.text,
        attrs: { role: 'status', 'data-status': OUTCOME_STATUS[outcome.kind] || 'unknown' },
      }));
    }

    const row = _el('div', { className: 'os-card-actions' });
    if (complete) {
      const locked = phase !== 'idle';
      const reject = _button('Reject', BTN.destructive, () => decide('reject'), { disabled: locked });
      const approve = _button('Approve', BTN.primary, () => decide('approve'), { disabled: locked });
      if (busyAction === 'reject') reject.setAttribute('aria-busy', 'true');
      if (busyAction === 'approve') approve.setAttribute('aria-busy', 'true');
      row.appendChild(reject);
      row.appendChild(approve);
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
      phase,
      queue: queue.slice(),
      outcome: outcome ? { ...outcome } : null,
    }),
  };
}
