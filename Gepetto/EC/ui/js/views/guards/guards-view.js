// No fetch, no storage, no window/document globals. The Os Guard view
// (BL-192 AP-7): what the paired Epoptis Observer knows, and the two governed
// actions on it.
//
// One registered view with two levels, each a state inside it (PL ruling,
// WO-7-D): the hub (the Dependency Guard card, always shown: the Observer's
// state and one line per configured environment) and the table level (an
// environment selector All | Production | Development | Development Lane 1 |
// Development Lane 2, a header for the selection with its actions, then the
// rows). Development is both lanes combined, never facts of its own.
//
// Reads go browser -> Observer directly (services/observer-client.js, GET
// only) on the view's own loop (guards-poller.js), only while the view is
// active and the page visible; deactivate() releases the loop. Actions go
// only to S1 (AccessClient.observerRequestScan / observerConfigureSchedule,
// the governed cluster `observer_control`), one at a time, never retried;
// the answer body decides what they achieved (guards-actions.js), shown as a
// badge beside the controls and a toast (the Governance pattern).
//
// Presentation (concept §D5a): only the shared component classes of
// css/components.css (os-section, os-card, os-badge, os-btn, os-select,
// os-input, os-table, os-empty, os-pending, os-callout, os-meta, os-strip,
// os-toast) beside this view's own hook classes; css/guards.css only lays it
// out. Status words and badges come from guards-model.js.

import { LIVENESS } from '../../services/observer-client.js';
import { createGuardsPoller } from './guards-poller.js';
import {
  CAUSE_TEXT, LIVENESS_WORDS, SCOPE_ALL, STATUS,
  configuredEnvironments, countsText, envLabel, filterRows, hubLines, scopeRows, selectionScopes,
  selectionSummary,
} from './guards-model.js';
import { SCHEDULE_CHOICES, actionOutcome, actionScope, scanBody, scheduleBody } from './guards-actions.js';

export const GUARDS_VIEW_ID = 'guards';
export const GUARDS_TITLE = 'Observer Guards';
export const GUARD_NAME = 'Dependency Guard';
/** The host as text (PL ruling, WO-7-D); the Windows name stands beside it. */
export const HOST_NAME = 'MainHost';
export const RECOVER_TEXT = 'The Observer is paused. Recover clears the pause and collects every environment once.';
const TOAST_MS = 4000;

/** The selector's words. */
export const SELECTION_LABELS = Object.freeze({
  all: 'All', production: 'Production', development: 'Development',
  lane_1: 'Development Lane 1', lane_2: 'Development Lane 2',
});

const STATUS_FILTERS = [
  ['', 'Any status'], ['DEVIATION', 'Deviation'], ['UNKNOWN', 'Not verifiable'], ['STALE', 'Stale'],
  ['CONFORM', 'Conform'], ['NOT_DECLARED', 'Not declared'], ['NOT_APPLICABLE', 'Not applicable'],
  ['OBSERVED', 'Observed'],
];
const COLUMNS = ['Environment', 'World', 'Dependency', 'Installed', 'Declared', 'Latest', 'Status',
  'Last Successful Scan'];

/**
 * @param {{observerClient: object, accessClient?: object, platform: object}} ports
 *   accessClient: the S1 client for the two actions; without it the view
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
  const domListeners = [];
  let mounted = false;
  let disposed = false;
  let poller = null;
  let data = emptyState();
  let level = { name: 'hub' };
  let selection = SCOPE_ALL;
  const filters = { show: 'deviations', world: '', status: '', text: '', update: false };
  const action = { inFlight: false, last: null };
  let toast = null;
  let toastTimer = null;
  let renderedKey = null;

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
    if (pressed !== null) {
      button.setAttribute('aria-pressed', pressed ? 'true' : 'false');
      if (pressed) button.classList.add('active');
    }
    _on(button, 'click', onClick);
    return button;
  }

  function _badge(key, extra = '') {
    const status = STATUS[key] || STATUS.UNKNOWN;
    const badge = _el('span', { className: 'os-badge', text: extra ? `${status.word} ${extra}` : status.word });
    badge.setAttribute('data-status', status.badge);
    return badge;
  }

  function _observerBadge() {
    const words = LIVENESS_WORDS[data.liveness.state] || LIVENESS_WORDS.UNKNOWN;
    const badge = _el('span', { className: 'os-badge', text: `Observer ${words.word}` });
    badge.setAttribute('data-status', words.badge);
    return badge;
  }

  function _select(label, options, onChange) {
    const wrap = _el('label', { className: 'guards-filter' });
    wrap.appendChild(_el('span', { className: 'os-meta', text: label }));
    const select = _el('select', { className: 'os-select' });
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
    if (!iso) return 'never';
    const date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toLocaleString();
  }

  function _roots() {
    return configuredEnvironments(data.health && data.health.roots);
  }

  // The Windows name of this host (`host_id` of any subject), or null.
  function _windowsName() {
    const committed = data.current && data.current.current;
    const subjects = (committed && committed.subjects) || [];
    const any = subjects.find((s) => s.host_id);
    return any ? any.host_id : null;
  }

  function _hostLine() {
    const line = _el('p', { className: 'guards-host' });
    line.appendChild(_el('span', { text: HOST_NAME }));
    const name = _windowsName();
    if (name) line.appendChild(_el('span', { className: 'os-meta', text: name }));
    return line;
  }

  function showsData() {
    const s = data.liveness.state;
    return (s === LIVENESS.READY || s === LIVENESS.PAUSED) && Boolean(data.current && data.current.current);
  }

  function controllable() {
    const s = data.liveness.state;
    return Boolean(accessClient) && (s === LIVENESS.READY || s === LIVENESS.PAUSED);
  }

  function _go(next) {
    level = next;
    renderedKey = null;
    render();
    if (el.heading && typeof el.heading.focus === 'function') el.heading.focus();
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

  function _section(title, actions) {
    const section = _el('section', { className: 'guards-section os-section' });
    const head = _el('div', { className: 'os-section-head' });
    head.appendChild(_el('h3', { className: 'os-section-title', text: title }));
    if (actions && actions.length) {
      const box = _el('div', { className: 'os-section-actions' });
      actions.forEach((a) => box.appendChild(a));
      head.appendChild(box);
    }
    section.appendChild(head);
    return section;
  }

  // --- hub -----------------------------------------------------------------

  function _hubKey() {
    const lines = showsData() ? hubLines(data.current.current, data.batch, _roots()) : null;
    return JSON.stringify(['hub', data.liveness.state, data.liveness.cause, _notice(), lines, _windowsName()]);
  }

  function renderHub() {
    const section = _section('Guards');
    const grid = _el('div', { className: 'guards-cards' });
    const card = _el('div', { className: 'guards-card os-card' });
    const head = _el('div', { className: 'os-card-head' });
    head.appendChild(_el('h4', { className: 'os-card-title', text: GUARD_NAME }));
    const strip = _el('div', { className: 'os-strip' });
    const badge = _observerBadge();
    badge.setAttribute('role', 'status');
    strip.appendChild(badge);
    head.appendChild(strip);
    card.appendChild(head);
    card.appendChild(_hostLine());
    const notice = _notice();
    if (notice) card.appendChild(_noticeNode(notice));
    if (showsData()) {
      const lines = hubLines(data.current.current, data.batch, _roots());
      if (lines.length === 0) {
        card.appendChild(_el('p', { className: 'os-empty', text: 'This Observer observes no environment.' }));
      } else {
        const dl = _el('dl', { className: 'guards-lines os-card-facts' });
        for (const line of lines) {
          dl.appendChild(_el('dt', { text: line.label }));
          const dd = _el('dd', { className: 'os-strip' });
          dd.appendChild(_badge(line.status));
          if (line.busy) dd.appendChild(_badge('BUSY'));
          dd.appendChild(_el('span', { className: 'os-meta', text: countsText(line) }));
          dl.appendChild(dd);
        }
        card.appendChild(dl);
      }
    }
    const actions = _el('div', { className: 'os-card-actions' });
    actions.appendChild(_button('Open table', () => _go({ name: 'table' }),
      { label: `Open the ${GUARD_NAME} table` }));
    card.appendChild(actions);
    grid.appendChild(card);
    section.appendChild(grid);
    return section;
  }

  // --- table level ---------------------------------------------------------

  function renderTableLevel() {
    const box = _el('div', { className: 'guards-level' });
    const path = _el('nav', { className: 'guards-path', attrs: { 'aria-label': 'Guard levels' } });
    path.appendChild(_button(`Back to ${GUARD_NAME}`, () => _go({ name: 'hub' })));
    box.appendChild(path);

    const section = _section(GUARD_NAME);
    el.tableHost = _el('div', { className: 'guards-host-slot' });
    section.appendChild(el.tableHost);
    const bar = _el('div', { className: 'guards-filters' });
    el.scopeSelect = _select('Environment', [[SCOPE_ALL, SELECTION_LABELS.all]], (v) => {
      selection = v;
      action.last = null;
      _refreshTableLevel();
    });
    bar.appendChild(el.scopeSelect.wrap);
    section.appendChild(bar);
    el.tableNotice = _el('div', { className: 'guards-notice' });
    section.appendChild(el.tableNotice);

    // The selection header: state, counts, last scan, schedule; then the actions.
    el.summary = _el('div', { className: 'guards-summary' });
    el.summaryStrip = _el('div', { className: 'os-strip' });
    el.summary.appendChild(el.summaryStrip);
    el.summaryCounts = _el('p', { className: 'os-meta' });
    el.summaryScan = _el('p', { className: 'os-meta' });
    el.summarySchedule = _el('p', { className: 'os-meta' });
    [el.summaryCounts, el.summaryScan, el.summarySchedule].forEach((n) => el.summary.appendChild(n));
    section.appendChild(el.summary);

    el.actions = _el('div', { className: 'guards-actions' });
    el.scanButton = _button('Request scan', () => _scan(false));
    el.recoverButton = _button('Recover', () => _scan(true));
    el.recoverText = _el('p', { className: 'os-meta', text: RECOVER_TEXT });
    el.scheduleSelect = _select('Schedule', SCHEDULE_CHOICES.map(([v, t]) => [v, t]), (v) => _setSchedule(v));
    el.outcome = _el('span', { className: 'guards-outcome', attrs: { role: 'status', 'aria-live': 'polite' } });
    const controls = _el('div', { className: 'guards-controls' });
    [el.scanButton, el.recoverButton, el.scheduleSelect.wrap, el.outcome].forEach((n) => controls.appendChild(n));
    el.actions.appendChild(controls);
    el.actions.appendChild(el.recoverText);
    section.appendChild(el.actions);
    box.appendChild(section);

    // The rows.
    const rowsSection = _el('section', { className: 'guards-section os-section' });
    el.rowsSection = rowsSection;
    const showDeviations = _button('Show Deviations', () => { filters.show = 'deviations'; _refreshTable(true); },
      { pressed: filters.show !== 'all' });
    const showAll = _button('Show All', () => { filters.show = 'all'; _refreshTable(true); },
      { pressed: filters.show === 'all' });
    el.showButtons = [[showDeviations, 'deviations'], [showAll, 'all']];
    const rowsHead = _el('div', { className: 'os-section-head' });
    rowsHead.appendChild(_el('h3', { className: 'os-section-title', text: 'Dependencies' }));
    const rowsActions = _el('div', { className: 'os-section-actions' });
    rowsActions.appendChild(showDeviations);
    rowsActions.appendChild(showAll);
    rowsHead.appendChild(rowsActions);
    rowsSection.appendChild(rowsHead);
    const filterBar = _el('div', { className: 'guards-filters' });
    el.worldSelect = _select('World', [['', 'Any world']], (v) => { filters.world = v; _refreshTable(false); });
    el.statusSelect = _select('Status', STATUS_FILTERS, (v) => { filters.status = v; _refreshTable(false); });
    el.updateSelect = _select('Updates', [['', 'Any'], ['1', 'Update available']],
      (v) => { filters.update = v === '1'; _refreshTable(false); });
    const text = _el('input', { className: 'os-input', attrs: { type: 'search', 'aria-label': 'Filter by name',
      placeholder: 'Filter by name' } });
    _on(text, 'input', () => { filters.text = text.value; _refreshTable(false); });
    [el.worldSelect.wrap, el.statusSelect.wrap, el.updateSelect.wrap, text].forEach((n) => filterBar.appendChild(n));
    rowsSection.appendChild(filterBar);
    el.tableCount = _el('p', { className: 'os-meta', attrs: { 'aria-live': 'polite' } });
    rowsSection.appendChild(el.tableCount);
    const wrap = _el('div', { className: 'guards-table-wrap' });
    const table = _el('table', { className: 'os-table guards-table' });
    const head = _el('thead');
    const tr = _el('tr');
    for (const name of COLUMNS) tr.appendChild(_el('th', { text: name, attrs: { scope: 'col' } }));
    head.appendChild(tr);
    table.appendChild(head);
    el.tbody = _el('tbody');
    table.appendChild(el.tbody);
    wrap.appendChild(table);
    rowsSection.appendChild(wrap);
    el.tableEmpty = _el('p', { className: 'os-empty' });
    el.tableEmpty.hidden = true;
    rowsSection.appendChild(el.tableEmpty);
    box.appendChild(rowsSection);
    return box;
  }

  function _refreshTableLevel() {
    if (level.name !== 'table' || !el.scopeSelect) return;
    // Host line (the Windows name arrives with /current).
    _clear(el.tableHost);
    el.tableHost.appendChild(_hostLine());
    // Selector: only what the roots hold; a lost selection falls back to All.
    // While no roots are known (no Observer answer) the selector stays as it was.
    const scopes = selectionScopes(_roots());
    if (scopes.length) {
      if (!scopes.includes(selection)) selection = SCOPE_ALL;
      _fillOptions(el.scopeSelect.select, scopes.map((s) => [s, SELECTION_LABELS[s] || envLabel(s)]), selection);
    }
    // Notice.
    _clear(el.tableNotice);
    const notice = _notice();
    el.tableNotice.hidden = !notice;
    if (notice) el.tableNotice.appendChild(_noticeNode(notice));
    // Header.
    const visible = showsData();
    _clear(el.summaryStrip);
    el.summaryStrip.appendChild(_observerBadge());
    const sum = visible
      ? selectionSummary(data.current.current, data.batch, data.schedule, selection, _roots(), formatTime)
      : null;
    if (sum) {
      el.summaryStrip.appendChild(_badge(sum.status));
      if (sum.stale > 0) el.summaryStrip.appendChild(_badge('STALE'));
      if (sum.busy) el.summaryStrip.appendChild(_badge('BUSY'));
      el.summaryCounts.textContent = countsText(sum);
      el.summaryScan.textContent = sum.lastSuccess.length === 1
        ? `Last successful scan: ${formatTime(sum.lastSuccess[0].at)}`
        : `Last successful scan: ${sum.lastSuccess.map((e) => `${envLabel(e.env)} ${formatTime(e.at)}`).join(' · ')}`;
      el.summarySchedule.textContent = `Schedule: ${sum.schedule || 'not read yet'}`;
    }
    [el.summaryCounts, el.summaryScan, el.summarySchedule].forEach((n) => { n.hidden = !sum; });
    _refreshActions(sum);
    el.rowsSection.hidden = !visible;
    _refreshTable(false);
  }

  function _refreshActions(sum) {
    const scope = actionScope(selection);
    el.actions.hidden = !scope;
    if (!scope) return;
    const paused = data.liveness.state === LIVENESS.PAUSED;
    el.scanButton.hidden = paused;
    el.recoverButton.hidden = !paused;
    el.recoverText.hidden = !paused;
    const enabled = controllable() && !action.inFlight;
    for (const control of [el.scanButton, el.recoverButton, el.scheduleSelect.select]) {
      control.disabled = !enabled;
      control.setAttribute('aria-busy', action.inFlight ? 'true' : 'false');
    }
    // The schedule control shows the served cadence (Mixed when they differ).
    const cadence = sum ? sum.cadence : null;
    const options = SCHEDULE_CHOICES.map(([v, t]) => [v, t]);
    if (cadence === 'Mixed') options.unshift(['Mixed', 'Mixed', true]);
    else if (cadence === null) options.unshift(['', 'Not read yet', true]);
    if (!action.inFlight) _fillOptions(el.scheduleSelect.select, options, cadence === null ? '' : cadence);
    // The last outcome.
    _clear(el.outcome);
    if (action.last) {
      const badge = _el('span', { className: 'os-badge', text: action.last.word });
      badge.setAttribute('data-status', action.last.badge);
      el.outcome.appendChild(badge);
      el.outcome.appendChild(_el('span', { className: 'os-meta', text: action.last.text }));
    }
  }

  function _statusCell(row) {
    const cell = _el('td');
    const strip = _el('div', { className: 'os-strip' });
    if (row.perRoot) {
      for (const entry of row.perRoot) strip.appendChild(_badge(entry.status, `(${envLabel(entry.env)})`));
    } else {
      strip.appendChild(_badge(row.status));
    }
    if (row.stale) strip.appendChild(_badge('STALE'));
    if (row.busy) strip.appendChild(_badge('BUSY'));
    cell.appendChild(strip);
    if (row.stale) cell.appendChild(_el('div', { className: 'os-meta', text: 'Not current: the last successful facts.' }));
    if (row.detail) cell.appendChild(_el('div', { className: 'os-meta', text: row.detail }));
    return cell;
  }

  function _refreshTable(showChanged) {
    if (level.name !== 'table' || !el.tbody) return;
    if (showChanged && el.showButtons) {
      for (const [button, show] of el.showButtons) {
        const on = show === filters.show;
        button.setAttribute('aria-pressed', on ? 'true' : 'false');
        button.classList.toggle('active', on);
      }
    }
    const current = data.current && data.current.current;
    const rows = showsData() ? scopeRows(current, selection, _roots()) : [];
    const worlds = Array.from(new Set(rows.map((r) => r.worldName))).sort();
    _fillOptions(el.worldSelect.select, [['', 'Any world'], ...worlds.map((w) => [w, w])]);
    filters.world = el.worldSelect.select.value;
    const shown = filterRows(rows, filters);
    _clear(el.tbody);
    for (const row of shown) {
      const tr = _el('tr');
      tr.appendChild(_el('td', { text: envLabel(row.env) }));
      tr.appendChild(_el('td', { text: row.worldName }));
      const dep = _el('td');
      dep.appendChild(_el('span', { text: row.dependency }));
      if (row.kind === 'CHECK') dep.appendChild(_el('div', { className: 'os-meta', text: 'World check' }));
      tr.appendChild(dep);
      tr.appendChild(_el('td', { className: 'guards-version', text: row.installed || '–' }));
      tr.appendChild(_el('td', { className: 'guards-version', text: row.declared || '–' }));
      const latest = _el('td', { className: 'guards-version', text: row.latest || '–' });
      if (row.update) latest.appendChild(_el('div', { className: 'os-meta', text: 'Update available' }));
      tr.appendChild(latest);
      tr.appendChild(_statusCell(row));
      tr.appendChild(_el('td', { className: 'os-meta', text: formatTime(row.lastSuccess) }));
      el.tbody.appendChild(tr);
    }
    el.tableCount.textContent = showsData()
      ? `${shown.length} of ${rows.length} row(s) shown${filters.show === 'all' ? '' : ' (deviations, not verifiable and stale)'}`
      : '';
    el.tableEmpty.hidden = shown.length > 0 || !showsData();
    el.tableEmpty.textContent = filters.show === 'all' || rows.length === 0
      ? 'No rows match these filters.'
      : 'No deviations, not verifiable or stale rows. Use Show All to see every row.';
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
    if (!body || action.inFlight || !controllable()) { _refreshTableLevel(); return; }
    action.inFlight = true;
    action.last = null;
    _refreshTableLevel();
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
    _refreshTableLevel();
  }

  function _scan(recover) {
    const paused = data.liveness.state === LIVENESS.PAUSED;
    if (recover !== paused) return;
    _act((body) => accessClient.observerRequestScan(body), scanBody(selection, { paused }));
  }

  function _setSchedule(cadence) {
    const sum = showsData()
      ? selectionSummary(data.current.current, data.batch, data.schedule, selection, _roots(), formatTime)
      : null;
    if (sum && sum.cadence === cadence) return;
    _act((body) => accessClient.observerConfigureSchedule(body), scheduleBody(selection, cadence));
  }

  // --- render --------------------------------------------------------------

  function render() {
    if (!mounted || disposed) return;
    if (level.name === 'table') {
      if (renderedKey !== 'table') {
        _clear(el.body);
        el.body.appendChild(renderTableLevel());
        renderedKey = 'table';
      }
      _refreshTableLevel();
      return;
    }
    // The hub: rebuilt only when what it shows changed, so a poll does not
    // move the keyboard focus off its button.
    const key = _hubKey();
    if (key === renderedKey) return;
    renderedKey = key;
    _clear(el.body);
    el.body.appendChild(renderHub());
  }

  function onUpdate(state) {
    if (disposed) return;
    data = state;
    render();
  }

  // --- port ----------------------------------------------------------------

  function mount(root) {
    if (mounted || disposed) return;
    mounted = true;
    doc = root.ownerDocument;
    el.root = _el('div', { className: 'guards-view' });
    const head = _el('div', { className: 'guards-head' });
    el.heading = _el('h2', { className: 'os-view-title', text: GUARDS_TITLE, attrs: { tabindex: '-1' } });
    head.appendChild(el.heading);
    el.root.appendChild(head);
    el.body = _el('div', { className: 'guards-body' });
    el.root.appendChild(el.body);
    root.appendChild(el.root);
    render();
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
    getState: () => data, getLevel: () => level, getSelection: () => selection,
  };
}
