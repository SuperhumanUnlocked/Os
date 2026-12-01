// Os V1 shell (BL-185 AP-5b): the collapsible rail and the header's System and
// Actions popovers, plus one bounded Router release read. No polling or globals.
//
// Status comes from the app-owned status summary
// (status-summary.js): ONE getSnapshot() at mount and ONE subscribe(), never a
// read of its own (design §6.3: no second poller or authority). Navigation
// stays with the controller: "Open Governance" calls the `navigate` port, and
// the rail's view buttons are entry.js's tabs, whose click already navigates.
// The rail preference lives in its own key, apart from the Chat and Runtime
// keys. The popovers are non-modal: no backdrop, no focus trap; Escape or a
// click outside closes them and focus returns to the trigger that opened them.
//
// AP-5c: the Actions popover also lists the summary's `requests` (the same
// pending read; pending rows first) and the shell creates the approval card's
// host under the header. The card itself is approval-card.js.
//
// AP-X-2b-1: the System trigger is the status pill (four states from the
// Router and Access rows only), the Actions trigger is the bell, and the
// Governance rail row shows the same pending count. The header's reserved
// icons (Settings / Help / Profile, E19) are markup only: no handler here.
//
// AP-X-3a (E25): the header wordmark is the Home button; its click goes through
// the same `navigate` port. The rail's Home item is entry.js's first tab.

/** The rail preference key (`gepetto.ui.shell.*`, design §9 FREEDOM). */
export const SHELL_RAIL_KEY = 'gepetto.ui.shell.rail';
export const RAIL_OPEN = 'open';
export const RAIL_COLLAPSED = 'collapsed';

/** The shell's element ids (index.html). */
export const SHELL_IDS = Object.freeze({
  shell: 'os-shell',
  railToggle: 'rail-toggle',
  systemTrigger: 'system-trigger',
  systemLabel: 'system-label',
  systemPopover: 'system-popover',
  routerRow: 'system-router',
  routerState: 'router-state',
  routerReason: 'router-reason',
  accessRow: 'system-access',
  accessState: 'access-state',
  accessReason: 'access-reason',
  runtimeRow: 'system-runtime',
  runtimeState: 'runtime-state',
  runtimeReason: 'runtime-reason',
  actionsTrigger: 'actions-trigger',
  actionsPopover: 'actions-popover',
  actionsSummary: 'actions-summary',
  openGovernance: 'actions-open-governance',
  homeLogo: 'home-logo',
  backToOrganism: 'back-to-organism',
  releaseIdentity: 'os-release-identity',
});

/** Home's view id (views/home/home-view.js HOME_VIEW_ID): the header wordmark opens it (X-3a, E25). */
export const HOME_TARGET = 'home';

const STATE_LABEL = {
  healthy: 'Healthy', stale: 'Stale', offline: 'Offline', unknown: 'Unknown', degraded: 'Degraded',
};

/**
 * The Router row from the summary's router dot. routerDotFromSnapshot
 * (status-summary.js:55-60) answers offline ONLY for an UNKNOWN_STATUS_STALE
 * snapshot, so offline here is "stale": the last read is not current.
 *
 * @param {{state: string, reason: string}|null} dot
 * @returns {{status: 'healthy'|'stale'|'unknown', label: string, reason: string}}
 */
export function routerRow(dot) {
  const state = dot && dot.state;
  if (state === 'online') return { status: 'healthy', label: STATE_LABEL.healthy, reason: '' };
  if (state === 'offline') return { status: 'stale', label: STATE_LABEL.stale, reason: (dot && dot.reason) || '' };
  return { status: 'unknown', label: STATE_LABEL.unknown, reason: (dot && dot.reason) || 'not read yet' };
}

/**
 * The Access row from the summary's Access dot (validated health body,
 * F185-28). Loading (no answer yet) is unknown, never green.
 *
 * @param {{state: string, reason: string}|null} dot
 * @returns {{status: 'healthy'|'offline'|'unknown', label: string, reason: string}}
 */
export function accessRow(dot) {
  const state = dot && dot.state;
  if (state === 'online') return { status: 'healthy', label: STATE_LABEL.healthy, reason: '' };
  if (state === 'offline') return { status: 'offline', label: STATE_LABEL.offline, reason: (dot && dot.reason) || '' };
  return { status: 'unknown', label: STATE_LABEL.unknown, reason: (dot && dot.reason) || 'not read yet' };
}

/**
 * The runtime line, as information, not health (design §6.2: a stopped client
 * is not an infrastructure failure). While the Router is not proven current,
 * nothing is claimed about the runtime.
 *
 * @param {{state: string, reason: string}|null} runtime  summary runtime state
 * @param {{state: string}|null} router                   summary router dot
 * @returns {{status: 'info'|'unknown', label: string, reason: string}}
 */
export function runtimeRow(runtime, router) {
  if (!router || router.state !== 'online' || !runtime) {
    return { status: 'unknown', label: STATE_LABEL.unknown, reason: 'the Router status is not current' };
  }
  if (runtime.state === 'online') return { status: 'info', label: 'Active', reason: runtime.reason || '' };
  if (runtime.state === 'loading') return { status: 'info', label: 'Changing', reason: runtime.reason || '' };
  return { status: 'info', label: 'Stopped', reason: runtime.reason || '' };
}

/**
 * The status pill (Delta §5, E20): the two global services only, never model
 * readiness (the runtime row is not read here). "Online" (PL ruling, X-1: no
 * "Os" prefix, the wordmark names the product) only when the
 * Router AND Access are both proven healthy; offline when both are proven not
 * healthy (Router stale AND Access offline); degraded when one of them is;
 * otherwise unknown. Unknown is never online (design §2, §6.2).
 *
 * @param {{router?: object, access?: object}|null} snapshot  statusSummary.getSnapshot()
 * @returns {{status: 'ok'|'degraded'|'offline'|'unknown', label: string}}
 */
export function systemAggregate(snapshot) {
  const router = routerRow(snapshot && snapshot.router);
  const access = accessRow(snapshot && snapshot.access);
  if (router.status === 'healthy' && access.status === 'healthy') return { status: 'ok', label: 'Online' };
  const routerDown = router.status === 'stale';
  const accessDown = access.status === 'offline';
  if (routerDown && accessDown) return { status: 'offline', label: 'Offline' };
  if (routerDown || accessDown) return { status: 'degraded', label: 'Degraded' };
  return { status: 'unknown', label: 'Unknown' };
}

/** The Actions list's element ids and the approval card host (created by mount). */
export const ACTIONS_LIST_ID = 'actions-list';
export const APPROVAL_CARD_ID = 'approval-card';
/** The Governance rail row's pending count (created by mount, X-2b-1). */
export const RAIL_COUNT_CLASS = 'os-rail-count os-count';

/**
 * The Actions list rows from the summary's `requests`: actionable (pending)
 * rows first, then the rest in read order. Only fields the read carried.
 *
 * @param {{items?: object[]}|null} requests
 * @returns {Array<{key: string, kind: string, state: string, text: string}>}
 */
export function actionsListRows(requests) {
  const items = (requests && Array.isArray(requests.items)) ? requests.items : [];
  const rank = (item) => (item.state === 'pending' ? 0 : 1);
  return items
    .map((item, i) => ({ item, i }))
    .sort((a, b) => rank(a.item) - rank(b.item) || a.i - b.i)
    .map(({ item }) => ({
      key: `${item.kind}:${item.id}`,
      kind: item.kind,
      state: item.state || 'unknown',
      text: [item.kind === 'session' ? 'Session' : (item.type || 'write'), item.client || '?', item.target]
        .filter(Boolean).join(' · '),
    }));
}

/** The system warning's list key and badge word (BL-194 WO-UI-F). */
export const SYSTEM_WARNING_KEY = 'system:policy';
export const SYSTEM_WARNING_WORD = 'Warning';
/**
 * The closed bell's system warning marker (BL-194 WO-UI-G): "!" in the most
 * severe status colour (offline / failure, `--os-status-offline`), shown
 * while a system warning entry exists, whatever its source. Decoration: the
 * bell's name carries it.
 */
export const BELL_MARKER_ID = 'actions-warning-marker';
export const BELL_MARKER_CLASS = 'os-bell-marker';
export const BELL_MARKER_TEXT = '!';
export const BELL_WARNING_NAME = 'system warning';
/**
 * The Actions list's system warning (BL-194 WO-UI-F): one entry while the
 * summary's `systemPolicy.warning` is raised, none otherwise. Information
 * only: no action, no dismissal, never counted as a pending request.
 *
 * @param {{warning?: boolean, reason?: (string|null)}|null} systemPolicy
 * @returns {{key: string, word: string, status: string, text: string}|null}
 */
export function systemWarningRow(systemPolicy) {
  if (!systemPolicy || systemPolicy.warning !== true) return null;
  const reason = typeof systemPolicy.reason === 'string' ? systemPolicy.reason : '';
  return {
    key: SYSTEM_WARNING_KEY,
    word: SYSTEM_WARNING_WORD,
    status: 'offline',                   // WO-UI-G: a failure (every grant refused), as the bell marker
    text: `System policy unavailable: ${reason}. Every capability grant is refused until `
      + 'the running Access service reports the system policy available again.',
  };
}

/**
 * The Actions popover line from the summary's pending state, whose text IS
 * the shared formatter's (pending-contract.js formatPendingBadge) and whose
 * `hidden` IS isPendingBadgeHidden. No item is invented.
 *
 * @param {{completeness: string, text: string, hidden: boolean}|null} pending
 * @returns {string}
 */
export function actionsSummaryText(pending) {
  if (!pending || pending.completeness === 'unknown') {
    return 'Pending requests could not be read (?). Governance shows what is known.';
  }
  if (pending.hidden) return 'No pending requests.';
  if (pending.completeness === 'possibly_truncated') return `At least ${pending.text} pending requests (N+).`;
  return `${pending.text} pending ${pending.text === '1' ? 'request' : 'requests'}.`;
}

function _inside(node, target) {
  for (let n = target; n; n = n.parentNode) if (n === node) return true;
  return false;
}

// Closed D3 projection only; never rewrite a release tag or infer a version.
function releaseLabel(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return 'Unknown';
  const keys = Reflect.ownKeys(value);
  if (keys.length !== 3 || !['kind', 'tag', 'rehearsal'].every((key) => keys.includes(key))) return 'Unknown';
  const { kind, tag, rehearsal } = value;
  if (kind === 'release') {
    if (typeof tag !== 'string' || !tag.trim() || [...tag].length > 128 ||
        /[\p{Cc}\p{Cf}]/u.test(tag) || typeof rehearsal !== 'boolean') return 'Unknown';
    return tag + (rehearsal ? ' · Rehearsal' : '');
  }
  if (tag !== null || rehearsal !== null) return 'Unknown';
  return kind === 'development' ? 'DEV' : 'Unknown';
}

/**
 * Create the shell owner.
 *
 * @param {object} options
 * @param {{getElementById: (id: string) => any, addEventListener?: Function,
 *          removeEventListener?: Function}} options.doc  the page document
 * @param {{getItem: Function, setItem: Function}} options.storage  the host storage
 * @param {{getSnapshot: () => object, subscribe: (fn: Function) => () => void}} options.statusSummary
 * @param {(id: string) => any} options.navigate  the navigation controller's navigate
 * @param {{getOsRelease: Function}} [options.routerClient] the app-owned paired Router
 * @param {{setTimeout: Function, clearTimeout: Function}} [options.platform] host timer facilities
 * @returns {{mount(): void, dispose(): void, toggleRail(): void, isRailCollapsed(): boolean,
 *            currentPopover(): ('system'|'actions'|null), cardHost(): any}}
 *   cardHost() is the approval card's element (null before mount or without the shell markup).
 *   mount() is a no-op for a page without the shell markup (the views still run).
 */
export function createShell({ doc, storage, statusSummary, navigate, routerClient, platform } = {}) {
  if (!statusSummary || typeof statusSummary.getSnapshot !== 'function' || typeof statusSummary.subscribe !== 'function') {
    throw new Error('createShell: statusSummary.getSnapshot/subscribe is required');
  }
  const byId = (id) => (doc && typeof doc.getElementById === 'function' ? doc.getElementById(id) : null);
  const el = {};
  const listeners = [];
  let offSummary = () => {};
  let mounted = false;
  let disposed = false;
  let releasePending = false;
  let releaseAbort = null;
  let releaseDeadline = null;
  let collapsed = false;
  let open = null;            // 'system' | 'actions' | null

  function _on(node, type, fn) {
    if (!node || typeof node.addEventListener !== 'function') return;
    node.addEventListener(type, fn);
    listeners.push([node, type, fn]);
  }

  function _setText(node, text) { if (node) node.textContent = text; }
  function _setAttr(node, key, value) { if (node && typeof node.setAttribute === 'function') node.setAttribute(key, value); }

  function _clearReleaseDeadline() {
    if (releaseDeadline !== null) platform.clearTimeout(releaseDeadline);
    releaseDeadline = null;
  }

  function _paintRelease(label) {
    _setText(el.releaseIdentity, label);
    _setAttr(el.releaseIdentity, 'aria-label', `Os release identity: ${label}`);
    if (el.releaseIdentity) el.releaseIdentity.title = label;
  }

  function _readRelease() {
    _paintRelease('Unknown');
    if (!el.releaseIdentity || !routerClient || typeof routerClient.getOsRelease !== 'function' ||
        !platform || typeof platform.setTimeout !== 'function' || typeof platform.clearTimeout !== 'function') return;
    releasePending = true;
    releaseAbort = new AbortController();
    const settle = (label) => {
      if (!releasePending || disposed) return;
      releasePending = false;
      _clearReleaseDeadline();
      _paintRelease(label);
    };
    releaseDeadline = platform.setTimeout(() => {
      if (!releasePending || disposed) return;
      settle('Unknown');
      releaseAbort.abort();
    }, 4000);
    try {
      Promise.resolve(routerClient.getOsRelease({ signal: releaseAbort.signal }))
        .then((value) => { if (releasePending && !disposed) settle(releaseLabel(value)); })
        .catch(() => settle('Unknown'));
    } catch (_) { settle('Unknown'); }
  }

  // --- rail ----------------------------------------------------------------

  function _readRail() {
    try {
      return storage && storage.getItem(SHELL_RAIL_KEY) === RAIL_COLLAPSED;
    } catch (e) {
      return false;                                   // unreadable: open
    }
  }

  function _paintRail() {
    _setAttr(el.shell, 'data-rail', collapsed ? RAIL_COLLAPSED : RAIL_OPEN);
    _setAttr(el.railToggle, 'aria-expanded', collapsed ? 'false' : 'true');
    const name = collapsed ? 'Expand navigation' : 'Collapse navigation';
    _setAttr(el.railToggle, 'aria-label', name);
    if (el.railToggle) el.railToggle.title = name;
  }

  function toggleRail() {
    collapsed = !collapsed;
    try { if (storage) storage.setItem(SHELL_RAIL_KEY, collapsed ? RAIL_COLLAPSED : RAIL_OPEN); } catch (e) { /* best effort */ }
    _paintRail();
  }

  // --- popovers --------------------------------------------------------------

  const POPOVERS = {
    system: () => [el.systemTrigger, el.systemPopover],
    actions: () => [el.actionsTrigger, el.actionsPopover],
  };

  function _paintPopovers() {
    for (const [name, pair] of Object.entries(POPOVERS)) {
      const [trigger, popover] = pair();
      _setAttr(trigger, 'aria-expanded', open === name ? 'true' : 'false');
      if (popover) popover.hidden = open !== name;
    }
  }

  function openPopover(name) {
    if (!POPOVERS[name]) return;
    open = name;
    _paintPopovers();
  }

  function closePopover({ returnFocus = true } = {}) {
    if (!open) return;
    const [trigger] = POPOVERS[open]();
    open = null;
    _paintPopovers();
    if (returnFocus && trigger && typeof trigger.focus === 'function') trigger.focus();
  }

  function _toggle(name) {
    if (open === name) closePopover();
    else openPopover(name);
  }

  // --- paint from the status summary ----------------------------------------

  function _paintRow(row, stateNode, reasonNode, model) {
    _setAttr(row, 'data-status', model.status);
    _setText(stateNode, model.label);
    _setText(reasonNode, model.reason);
  }

  // The rail's Governance count: the same pending state the bell's count
  // shows (status-summary.js paints that one), never a read of its own.
  function _paintRailCount(pending) {
    const node = el.railCount;
    if (!node) return;
    if (el.railCountTab && node.parentNode !== el.railCountTab) el.railCountTab.appendChild(node);
    const shown = Boolean(pending) && !pending.hidden;
    node.hidden = !shown;
    _setText(node, shown ? pending.text : '');
    _setAttr(node, 'data-completeness', (pending && pending.completeness) || 'unknown');
  }

  function _paint(snapshot) {
    const agg = systemAggregate(snapshot);
    _setAttr(el.systemTrigger, 'data-status', agg.status);
    _setText(el.systemLabel, agg.label);
    _setAttr(el.systemTrigger, 'aria-label', `System: ${agg.label}. Show system details`);
    _paintRailCount(snapshot && snapshot.pending);
    _paintRow(el.routerRow, el.routerState, el.routerReason, routerRow(snapshot && snapshot.router));
    _paintRow(el.accessRow, el.accessState, el.accessReason, accessRow(snapshot && snapshot.access));
    _paintRow(el.runtimeRow, el.runtimeState, el.runtimeReason,
      runtimeRow(snapshot && snapshot.runtime, snapshot && snapshot.router));
    const pending = snapshot && snapshot.pending;
    _setText(el.actionsSummary, actionsSummaryText(pending));
    const count = pending && !pending.hidden ? `, ${pending.text} pending` : '';
    // WO-UI-G: one condition drives the marker, the name and the list entry:
    // a system warning entry exists.
    const warning = systemWarningRow(snapshot && snapshot.systemPolicy);
    const named = warning ? `, ${BELL_WARNING_NAME}` : '';
    _setAttr(el.actionsTrigger, 'aria-label', `Actions${named}${count}. Show actions`);
    if (el.actionsTrigger) el.actionsTrigger.title = `Actions${named}`;
    _paintMarker(warning);
    _paintList(snapshot && snapshot.requests, warning);
  }

  // The closed bell's marker (WO-UI-G): beside the pending count, never
  // instead of it; the entry's status, so the closed and the open bell agree.
  function _paintMarker(warning) {
    const marker = el.bellMarker;
    if (!marker) return;
    marker.hidden = !warning;
    _setAttr(marker, 'data-status', warning ? warning.status : '');
  }

  function _paintList(requests, warning) {
    const list = el.actionsList;
    if (!list || !list.ownerDocument) return;
    while (list.firstChild) list.removeChild(list.firstChild);
    // WO-UI-F: the system warning first, at most one (the list is rebuilt on
    // every paint); the request rows follow in their own order.
    if (warning) {
      const li = list.ownerDocument.createElement('li');
      li.className = 'os-actions-item os-actions-warning';
      li.setAttribute('data-key', warning.key);
      li.setAttribute('data-kind', 'system-warning');
      const text = list.ownerDocument.createElement('span');
      text.className = 'os-actions-text';
      text.textContent = warning.text;
      const state = list.ownerDocument.createElement('span');
      state.className = 'os-actions-state os-badge';         // components.css (D5a)
      state.setAttribute('data-status', warning.status);
      state.textContent = warning.word;
      li.appendChild(text);
      li.appendChild(state);
      list.appendChild(li);
    }
    for (const row of actionsListRows(requests)) {
      const li = list.ownerDocument.createElement('li');
      li.className = 'os-actions-item';
      li.setAttribute('data-key', row.key);
      li.setAttribute('data-state', row.state);
      const text = list.ownerDocument.createElement('span');
      text.className = 'os-actions-text';
      text.textContent = row.text;
      const state = list.ownerDocument.createElement('span');
      state.className = 'os-actions-state os-badge';         // components.css (D5a)
      state.setAttribute('data-status', row.state === 'pending' ? 'pending' : 'info');
      state.textContent = row.state;
      li.appendChild(text);
      li.appendChild(state);
      list.appendChild(li);
    }
  }

  function _make(tag, id, className) {
    const d = el.shell && el.shell.ownerDocument;
    if (!d || typeof d.createElement !== 'function') return null;
    const node = d.createElement(tag);
    node.id = id;
    node.className = className;
    return node;
  }

  // --- lifecycle ---------------------------------------------------------------

  function mount() {
    if (mounted || disposed) return;
    mounted = true;
    for (const [key, id] of Object.entries(SHELL_IDS)) el[key] = byId(id);
    if (!el.shell) return;                            // no shell markup: views still run
    _readRelease();

    // WO-UI-G: the bell's system warning marker, after the pending count;
    // text, not a control, hidden from the accessibility tree.
    if (el.actionsTrigger && !byId(BELL_MARKER_ID)) {
      el.bellMarker = _make('span', BELL_MARKER_ID, BELL_MARKER_CLASS);
      if (el.bellMarker) {
        el.bellMarker.textContent = BELL_MARKER_TEXT;
        el.bellMarker.setAttribute('aria-hidden', 'true');
        el.bellMarker.hidden = true;
        el.actionsTrigger.appendChild(el.bellMarker);
      }
    }
    // AP-5c: the Actions list (before "Open Governance") and the card host.
    if (el.actionsPopover && !byId(ACTIONS_LIST_ID)) {
      el.actionsList = _make('ul', ACTIONS_LIST_ID, 'os-actions-list');
      if (el.actionsList) {
        el.actionsList.setAttribute('aria-label', 'Observed requests');
        el.actionsPopover.appendChild(el.actionsList);
        if (el.openGovernance) el.actionsPopover.appendChild(el.openGovernance);
      }
    }
    const header = el.systemPopover && el.systemPopover.parentNode ? el.systemPopover.parentNode : el.shell;
    if (!byId(APPROVAL_CARD_ID)) {
      // Layout in shell.css; look from components.css (.os-card, D5a).
      el.cardHost = _make('section', APPROVAL_CARD_ID, 'os-approval-card os-card os-card-floating');
      if (el.cardHost) {
        el.cardHost.hidden = true;
        el.cardHost.setAttribute('aria-label', 'Approval request');
        el.cardHost.setAttribute('aria-live', 'polite');   // announced, never focused
        header.appendChild(el.cardHost);
      }
    }

    // AP-6 (F185-43): the rail's view buttons (entry.js creates them before the
    // shell mounts) wear the shared secondary button; `.active` is the selection.
    const tabs = byId('service-tabs');
    Array.from((tabs && tabs.children) || []).forEach((tab) => {
      if (tab && tab.classList) {
        tab.classList.toggle('os-btn', true);
        tab.classList.toggle('os-btn-secondary', true);
      }
    });
    // X-2b-1: the Governance row carries the pending count (decoration; the
    // bell's label names the count for assistive technology).
    const panelId = (tab) => (typeof tab.getAttribute === 'function'
      ? tab.getAttribute('data-panel-id') : (tab.attributes || {})['data-panel-id']);
    el.railCountTab = Array.from((tabs && tabs.children) || []).find((tab) => tab && panelId(tab) === 'governance') || null;
    if (el.railCountTab && el.shell.ownerDocument && typeof el.shell.ownerDocument.createElement === 'function') {
      el.railCount = el.shell.ownerDocument.createElement('span');
      el.railCount.className = RAIL_COUNT_CLASS;
      el.railCount.setAttribute('aria-hidden', 'true');
      el.railCount.hidden = true;
      el.railCountTab.appendChild(el.railCount);
    }

    collapsed = _readRail();
    _paintRail();
    _paintPopovers();
    _on(el.railToggle, 'click', toggleRail);
    _on(el.systemTrigger, 'click', () => _toggle('system'));
    _on(el.actionsTrigger, 'click', () => _toggle('actions'));
    _on(el.openGovernance, 'click', () => {
      closePopover({ returnFocus: false });
      if (typeof navigate === 'function') {
        Promise.resolve(navigate('governance')).catch(() => { /* navigation reports its own failure */ });
      }
    });
    // X-3a (E25): the wordmark is a native button, so Enter and Space click it.
    const goHome = () => {
      closePopover({ returnFocus: false });
      if (typeof navigate === 'function') {
        Promise.resolve(navigate(HOME_TARGET)).catch(() => { /* navigation reports its own failure */ });
      }
    };
    _on(el.homeLogo, 'click', goHome);
    _on(el.backToOrganism, 'click', () => { if (!el.backToOrganism.hidden) goHome(); });
    _on(doc, 'keydown', (event) => {
      if (event && event.key === 'Escape' && open) closePopover();
    });
    _on(doc, 'click', (event) => {
      if (!open) return;
      const [trigger, popover] = POPOVERS[open]();
      const target = event && event.target;
      if (_inside(popover, target) || _inside(trigger, target)) return;
      closePopover({ returnFocus: false });           // a click elsewhere moved focus there
    });

    _paint(statusSummary.getSnapshot());
    offSummary = statusSummary.subscribe((snapshot) => { if (!disposed) _paint(snapshot); });
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    releasePending = false;
    _clearReleaseDeadline();
    if (releaseAbort) releaseAbort.abort();
    offSummary();
    listeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    listeners.length = 0;
  }

  return {
    mount,
    dispose,
    toggleRail,
    isRailCollapsed: () => collapsed,
    currentPopover: () => open,
    cardHost: () => el.cardHost || null,
  };
}
