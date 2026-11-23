// No fetch, no storage, no window/document globals. The Os page "Epoptis
// Observer" (BL-192 AP-7, WO-7-G): what the paired Epoptis Observer knows,
// and the two governed actions on it.
//
// One page, two areas, no levels (PL ruling, WO-7-G):
//   Dependencies  the title's Observer badge; top right `Last updated` and
//                 `Scan all` (`Recover` while paused); one line per configured
//                 environment (state, markers, next scan, schedule, Scan);
//                 the Show row (environment, area, search, Problems | All).
//   the list      Environment | Area | Dependency | Installed | Declared |
//                 Latest | Status; PC tools once, their environments named.
//
// Reads go browser -> Observer directly (services/observer-client.js, GET
// only) on the view's own loop (guards-poller.js), only while the view is
// active and the page visible; deactivate() releases the loop. Actions go
// only to S1 (AccessClient.observerRequestScan / observerConfigureSchedule,
// the governed cluster `observer_control`), one at a time, never retried;
// the answer body decides what they achieved (guards-actions.js), shown as a
// badge beside `Scan all` and a toast naming the Observer's targets.
//
// Presentation (concept §D5a): only the shared component classes of
// css/components.css (os-section, os-badge, os-btn, os-select, os-input,
// os-table, os-empty, os-pending, os-callout, os-meta, os-strip, os-toast)
// beside this view's own hook classes; css/guards.css only lays it out.

import { LIVENESS } from '../../services/observer-client.js';
import { createGuardsPoller } from './guards-poller.js';
import {
  CAUSE_TEXT, LIVENESS_WORDS, SCOPE_ALL, SHOW_LABELS, STATUS,
  areasOf, configuredEnvironments, countRows, environmentLines, filterRows, lastUpdated, listRows,
  rowEnvironments, scopeEnvironments, showScopes,
} from './guards-model.js';
import { SCHEDULE_CHOICES, actionOutcome, recoverBody, scanBody, scheduleBody } from './guards-actions.js';

export const GUARDS_VIEW_ID = 'guards';
export const GUARDS_TITLE = 'Epoptis Observer';
export const RECOVER_TEXT = 'The Observer is paused. Recover clears the pause and collects every environment once.';
const TOAST_MS = 4000;
const COLUMNS = ['Environment', 'Area', 'Dependency', 'Installed', 'Declared', 'Latest', 'Status'];

/**
 * @param {{observerClient: object, accessClient?: object, platform: object}} ports
 *   accessClient: the S1 client for the two actions; without it the page
 *   offers none.
 */
export function createGuardsView({ observerClient, accessClient = null, platform } = {}) {
  if (!observerClient || typeof observerClient.health !== 'function') {
    throw new TypeError('createGuardsView: observerClient required');
  }
  if (!platform || typeof platform.setTimeout !== 'function') {
    throw new TypeError('createGuardsView: platform required');
  }
  const p = platform;
  let doc = null;
  const el = {};
  const lines = new Map();
  let linesKey = null;
  const domListeners = [];
  let mounted = false;
  let disposed = false;
  let poller = null;
  let data = emptyState();
  const filters = { scope: SCOPE_ALL, area: '', text: '', problems: true };
  const action = { inFlight: false, last: null };
  let toast = null;
  let toastTimer = null;

  function emptyState() {
    return { liveness: { state: LIVENESS.UNKNOWN, cause: null, checkedAt: null },
      health: null, current: null, batch: null, schedule: null, errors: {} };
  }

  // --- helpers -------------------------------------------------------------

  function _el(tag, { className, text, attrs } = {}) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    for (const [name, v] of Object.entries(attrs || {})) node.setAttribute(name, v);
    return node;
  }

  function _on(node, type, fn) {
    node.addEventListener(type, fn);
    domListeners.push([node, type, fn]);
  }

  function _clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function _button(text, onClick, { pressed = null, label = null } = {}) {
    const button = _el('button', { className: 'os-btn os-btn-secondary', text, attrs: { type: 'button' } });
    if (label) button.setAttribute('aria-label', label);
    if (pressed !== null) button.setAttribute('aria-pressed', pressed ? 'true' : 'false');
    _on(button, 'click', onClick);
    return button;
  }

  function _badge(key, text = null) {
    const status = STATUS[key] || STATUS.UNKNOWN;
    const badge = _el('span', { className: 'os-badge', text: text || status.word });
    badge.setAttribute('data-status', status.badge);
    return badge;
  }

  function _select(label, options, onChange, { ariaLabel = null } = {}) {
    const wrap = _el('label', { className: 'guards-filter' });
    wrap.appendChild(_el('span', { className: 'os-meta', text: label }));
    const select = _el('select', { className: 'os-select' });
    if (ariaLabel) select.setAttribute('aria-label', ariaLabel);
    _fillOptions(select, options);
    _on(select, 'change', () => onChange(select.value));
    wrap.appendChild(select);
    return { wrap, select };
  }

  // options: [value, text, disabled?]; keeps the value when it is still offered.
  // Unchanged options are not rebuilt, so a poll does not close an open list.
  function _fillOptions(select, options, preferred = null) {
    const keep = preferred !== null ? preferred : select.value;
    const want = options.some(([v]) => v === keep) ? keep : (options[0] ? options[0][0] : '');
    const key = JSON.stringify(options);
    if (select.guardsOptions === key) {
      if (select.value !== want) select.value = want;
      return;
    }
    select.guardsOptions = key;
    _clear(select);
    for (const [v, text, disabled] of options) {
      const option = _el('option', { text });
      option.value = v;
      if (disabled) option.disabled = true;
      select.appendChild(option);
    }
    select.value = want;
  }

  function formatTime(iso) {
    if (!iso) return '-';
    const date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toLocaleString();
  }

  function _roots() {
    return configuredEnvironments(data.health && data.health.roots);
  }

  function _current() {
    return data.current && data.current.current;
  }

  function showsData() {
    const s = data.liveness.state;
    return (s === LIVENESS.READY || s === LIVENESS.PAUSED) && Boolean(_current());
  }

  function paused() {
    return data.liveness.state === LIVENESS.PAUSED;
  }

  function controllable() {
    const s = data.liveness.state;
    return Boolean(accessClient) && (s === LIVENESS.READY || s === LIVENESS.PAUSED) && !action.inFlight;
  }

  // The sentence when the Observer's data cannot be shown, or is paused; null otherwise.
  function _notice() {
    const live = data.liveness;
    if (live.state === LIVENESS.UNKNOWN) return { pending: true, text: 'Checking the Observer…' };
    if (live.state === LIVENESS.UNAVAILABLE) {
      return { status: 'offline', text: `Unavailable. ${CAUSE_TEXT[live.cause] || ''}`.trim() };
    }
    if (live.state === LIVENESS.NOT_LOADED) {
      return { status: 'degraded', text: 'The Observer runs but has no state loaded; nothing can be shown.' };
    }
    if (live.state === LIVENESS.PAUSED) {
      const pause = data.health && data.health.pause;
      return { status: 'degraded',
        text: `The Observer is paused${pause && pause.reason ? ` (${pause.reason})` : ''}: it records nothing new.`
          + `${pause && pause.detail ? ` ${pause.detail}` : ''} What it last committed is shown, not current.` };
    }
    if (data.errors && data.errors.current) {
      return { status: 'offline', text: 'The Observer answered, but its current state could not be read.' };
    }
    return null;
  }

  function _noticeNode(notice) {
    if (notice.pending) {
      const pending = _el('p', { className: 'os-pending' });
      pending.appendChild(_el('span', { className: 'os-spinner', attrs: { 'aria-hidden': 'true' } }));
      pending.appendChild(_el('span', { text: notice.text }));
      return pending;
    }
    const line = _el('p', { className: 'os-callout', text: notice.text });
    line.setAttribute('data-status', notice.status);
    return line;
  }

  function _lock(control) {
    control.disabled = !controllable();
    control.setAttribute('aria-busy', action.inFlight ? 'true' : 'false');
  }

  // --- build (once) --------------------------------------------------------

  function _build() {
    el.root = _el('div', { className: 'guards-view' });
    const head = _el('div', { className: 'guards-head' });
    el.heading = _el('h2', { className: 'os-view-title', text: GUARDS_TITLE, attrs: { tabindex: '-1' } });
    el.observer = _el('span', { className: 'os-badge', attrs: { role: 'status' } });
    head.appendChild(el.heading);
    head.appendChild(el.observer);
    el.root.appendChild(head);
    el.notice = _el('div', { className: 'guards-notice' });
    el.root.appendChild(el.notice);

    // Upper area: Dependencies.
    const deps = _el('section', { className: 'guards-section os-section' });
    const depsHead = _el('div', { className: 'os-section-head' });
    depsHead.appendChild(_el('h3', { className: 'os-section-title', text: 'Dependencies' }));
    const box = _el('div', { className: 'os-section-actions guards-updated' });
    el.updated = _el('span', { className: 'os-meta' });
    el.scanAll = _button('Scan all', () => _scanAll(), { label: 'Scan all environments' });
    el.recover = _button('Recover', () => _recover(), { label: 'Recover the Observer and scan every environment' });
    el.outcome = _el('span', { className: 'guards-outcome', attrs: { 'aria-live': 'polite' } });
    [el.updated, el.scanAll, el.recover, el.outcome].forEach((n) => box.appendChild(n));
    depsHead.appendChild(box);
    deps.appendChild(depsHead);
    el.recoverText = _el('p', { className: 'os-meta', text: RECOVER_TEXT });
    deps.appendChild(el.recoverText);
    el.lines = _el('ul', { className: 'guards-lines', attrs: { 'aria-label': 'Environments' } });
    deps.appendChild(el.lines);

    el.show = _el('div', { className: 'guards-filters', attrs: { role: 'group', 'aria-label': 'Show' } });
    el.show.appendChild(_el('span', { className: 'os-meta', text: 'Show' }));
    el.scopeSelect = _select('Environment', [[SCOPE_ALL, SHOW_LABELS.all]], (v) => {
      filters.scope = v;
      _refreshList();
    });
    el.areaSelect = _select('Area', [['', 'All areas']], (v) => { filters.area = v; _refreshList(); });
    el.search = _el('input', { className: 'os-input', attrs: { type: 'search', 'aria-label': 'Search dependencies',
      placeholder: 'Search' } });
    _on(el.search, 'input', () => { filters.text = el.search.value; _refreshList(); });
    el.problems = _button('Problems', () => { filters.problems = true; _refreshList(); }, { pressed: true });
    el.everything = _button('All', () => { filters.problems = false; _refreshList(); }, { pressed: false });
    const toggle = _el('div', { className: 'os-strip' });
    toggle.appendChild(el.problems);
    toggle.appendChild(el.everything);
    [el.scopeSelect.wrap, el.areaSelect.wrap, el.search, toggle].forEach((n) => el.show.appendChild(n));
    deps.appendChild(el.show);
    el.root.appendChild(deps);
    el.deps = deps;

    // Lower area: the list.
    const list = _el('section', { className: 'guards-section os-section' });
    el.listSection = list;
    el.count = _el('p', { className: 'os-meta', attrs: { 'aria-live': 'polite' } });
    list.appendChild(el.count);
    const wrap = _el('div', { className: 'guards-table-wrap' });
    const table = _el('table', { className: 'os-table guards-table' });
    const thead = _el('thead');
    const tr = _el('tr');
    for (const name of COLUMNS) tr.appendChild(_el('th', { text: name, attrs: { scope: 'col' } }));
    thead.appendChild(tr);
    table.appendChild(thead);
    el.tbody = _el('tbody');
    table.appendChild(el.tbody);
    wrap.appendChild(table);
    list.appendChild(wrap);
    el.empty = _el('p', { className: 'os-empty' });
    el.empty.hidden = true;
    list.appendChild(el.empty);
    el.root.appendChild(list);
  }

  // One line per configured environment, built when the roots change; its
  // controls stay in place across polls (focus and open lists survive).
  function _buildLines(envs) {
    const key = envs.join('|');
    if (key === linesKey) return;
    linesKey = key;
    lines.clear();
    _clear(el.lines);
    for (const env of envs) {
      const label = SHOW_LABELS[env] || env;
      const li = _el('li', { className: 'guards-line' });
      li.setAttribute('data-env', env);
      const name = _el('span', { className: 'guards-line-name', text: label });
      const state = _el('span', { className: 'os-strip guards-line-state' });
      const next = _el('span', { className: 'os-meta' });
      const schedule = _select('Schedule', SCHEDULE_CHOICES.map(([v, t]) => [v, t]),
        (v) => _setSchedule(env, v), { ariaLabel: `Schedule of ${label}` });
      const scan = _button('Scan', () => _scan(env), { label: `Scan ${label}` });
      [name, state, next, schedule.wrap, scan].forEach((n) => li.appendChild(n));
      el.lines.appendChild(li);
      lines.set(env, { state, next, schedule: schedule.select, scan });
    }
  }

  // --- refresh (every update) ----------------------------------------------

  function refresh() {
    if (!mounted || disposed) return;
    const words = LIVENESS_WORDS[data.liveness.state] || LIVENESS_WORDS.UNKNOWN;
    el.observer.textContent = `Observer ${words.word}`;
    el.observer.setAttribute('data-status', words.badge);
    _clear(el.notice);
    const notice = _notice();
    el.notice.hidden = !notice;
    if (notice) el.notice.appendChild(_noticeNode(notice));

    const visible = showsData();
    const current = _current();
    el.updated.textContent = `Last updated ${formatTime(visible ? lastUpdated(current, _roots()) : null)}`;
    el.scanAll.hidden = paused();
    el.recover.hidden = !paused();
    el.recoverText.hidden = !paused();
    _lock(el.scanAll);
    _lock(el.recover);
    _clear(el.outcome);
    if (action.last) {
      el.outcome.appendChild(_badge(null, action.last.word));
      el.outcome.lastChild.setAttribute('data-status', action.last.badge);
      el.outcome.appendChild(_el('span', { className: 'os-meta', text: action.last.text }));
    }

    el.lines.hidden = !visible;
    el.show.hidden = !visible;
    el.listSection.hidden = !visible;
    if (visible) {
      _buildLines(_roots());
      for (const line of environmentLines(current, data.batch, data.schedule, _roots())) {
        const parts = lines.get(line.env);
        if (!parts) continue;
        _clear(parts.state);
        parts.state.appendChild(_badge(line.state, line.stateText));
        if (line.notVerifiableText) parts.state.appendChild(_badge('UNKNOWN', line.notVerifiableText));
        if (line.outdated) parts.state.appendChild(_badge('STALE'));
        if (line.busy) parts.state.appendChild(_badge('SCANNING'));
        parts.next.textContent = `Next scan ${formatTime(line.nextScan)}`;
        const options = SCHEDULE_CHOICES.map(([v, t]) => [v, t]);
        if (line.cadence === 'Mixed') options.unshift(['Mixed', 'Mixed', true]);
        else if (line.cadence === null) options.unshift(['', 'Not read yet', true]);
        if (!action.inFlight) _fillOptions(parts.schedule, options, line.cadence === null ? '' : line.cadence);
        _lock(parts.schedule);
        _lock(parts.scan);
        if (paused()) parts.scan.disabled = true;
      }
    }
    _refreshList();
  }

  function _statusCell(row) {
    const cell = _el('td');
    const strip = _el('div', { className: 'os-strip' });
    strip.appendChild(_badge(row.status));
    if (row.stale) strip.appendChild(_badge('STALE'));
    cell.appendChild(strip);
    if (row.detail) cell.appendChild(_el('div', { className: 'os-meta', text: row.detail }));
    return cell;
  }

  function _refreshList() {
    if (!el.tbody) return;
    for (const [button, on] of [[el.problems, filters.problems], [el.everything, !filters.problems]]) {
      button.setAttribute('aria-pressed', on ? 'true' : 'false');
      button.classList.toggle('active', on);
    }
    const visible = showsData();
    // Only what the roots hold; while no roots are known the choice stays.
    const scopes = showScopes(_roots());
    if (scopes.length) {
      if (!scopes.includes(filters.scope)) filters.scope = SCOPE_ALL;
      _fillOptions(el.scopeSelect.select, scopes.map((s) => [s, SHOW_LABELS[s] || s]), filters.scope);
    }
    const rows = visible ? listRows(_current(), scopeEnvironments(filters.scope, _roots())) : [];
    _fillOptions(el.areaSelect.select, [['', 'All areas'], ...areasOf(rows).map((a) => [a, a])], filters.area);
    filters.area = el.areaSelect.select.value;
    const shown = filterRows(rows, filters);
    _clear(el.tbody);
    for (const row of shown) {
      const tr = _el('tr');
      tr.appendChild(_el('td', { text: rowEnvironments(row) }));
      tr.appendChild(_el('td', { text: row.area }));
      const dep = _el('td');
      dep.appendChild(_el('span', { text: row.dependency }));
      if (row.kind === 'CHECK') dep.appendChild(_el('div', { className: 'os-meta', text: 'Check' }));
      tr.appendChild(dep);
      tr.appendChild(_el('td', { className: 'guards-version', text: row.installed || '–' }));
      tr.appendChild(_el('td', { className: 'guards-version', text: row.declared || '–' }));
      tr.appendChild(_el('td', { className: 'guards-version', text: row.latest || '–' }));
      tr.appendChild(_statusCell(row));
      el.tbody.appendChild(tr);
    }
    const counts = countRows(rows);
    el.count.textContent = visible
      ? `${shown.length} of ${rows.length} shown · ${counts.deviations} deviation(s) · ${counts.notVerifiable} not verifiable · ${counts.stale} outdated`
      : '';
    el.empty.hidden = shown.length > 0 || !visible;
    el.empty.textContent = !filters.problems || rows.length === 0
      ? 'Nothing matches.'
      : 'No problems. Choose All to see every dependency.';
  }

  // --- actions -------------------------------------------------------------

  function _showToast(outcome) {
    if (!doc || !doc.body) return;
    _dropToast();
    toast = _el('div', { className: 'os-toast', text: outcome.text, attrs: { role: 'status' } });
    toast.setAttribute('data-status', outcome.badge);
    doc.body.appendChild(toast);
    toastTimer = p.setTimeout(() => { toastTimer = null; _dropToast(); }, TOAST_MS);
  }

  function _dropToast() {
    if (toastTimer !== null && typeof p.clearTimeout === 'function') p.clearTimeout(toastTimer);
    toastTimer = null;
    if (toast && toast.parentNode) toast.parentNode.removeChild(toast);
    toast = null;
  }

  // One request at a time, never retried; the body decides (guards-actions.js).
  async function _act(send, body) {
    if (!body || !controllable()) { refresh(); return; }
    action.inFlight = true;
    action.last = null;
    refresh();
    let outcome;
    try {
      outcome = actionOutcome(await send(body), formatTime);
    } catch (error) {
      outcome = actionOutcome({ httpStatus: error && typeof error.status === 'number' ? error.status : null,
        body: error && error.body && typeof error.body === 'object' ? error.body : null }, formatTime);
    }
    if (disposed) return;
    action.inFlight = false;
    action.last = outcome;
    if (poller) {
      if (outcome.followUp === 'fast') poller.hurry();
      if (outcome.followUp === 'schedule') poller.refreshSchedule();
      _showToast(outcome);
    }
    refresh();
  }

  function _scanAll() {
    if (paused()) return;
    _act((body) => accessClient.observerRequestScan(body), scanBody(SCOPE_ALL));
  }

  function _recover() {
    if (!paused()) return;
    _act((body) => accessClient.observerRequestScan(body), recoverBody());
  }

  function _scan(env) {
    if (paused()) return;
    _act((body) => accessClient.observerRequestScan(body), scanBody(env));
  }

  function _setSchedule(env, cadence) {
    const line = showsData()
      ? environmentLines(_current(), data.batch, data.schedule, _roots()).find((l) => l.env === env)
      : null;
    if (line && line.cadence === cadence) return;
    _act((body) => accessClient.observerConfigureSchedule(body), scheduleBody(env, cadence));
  }

  function onUpdate(state) {
    if (disposed) return;
    data = state;
    refresh();
  }

  // --- port ----------------------------------------------------------------

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;
    _build();
    root.appendChild(el.root);
    refresh();
  }

  function activate(ctx = {}) {
    const token = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !token() || poller) return;
    poller = createGuardsPoller({ client: observerClient, platform: p, onUpdate });
    poller.start();
  }

  function deactivate() {
    if (poller) poller.stop();
    poller = null;
    _dropToast();
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    domListeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    domListeners.length = 0;
    if (el.root && el.root.parentNode) el.root.parentNode.removeChild(el.root);
  }

  return {
    mount, activate, deactivate, dispose,
    getState: () => data, getFilters: () => ({ ...filters }),
  };
}
