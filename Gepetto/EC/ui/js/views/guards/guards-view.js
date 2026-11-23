// No fetch, no storage, no window/document globals. The Os Guard view
// (BL-192 AP-7): what the paired Epoptis Observer knows, read only.
//
// One registered view; its levels are states inside it, each with a back
// path: the hub (the Dependency Guard card) -> the host (one MainHost:
// Production, Development and its two lanes) -> a table (one environment,
// the combined lanes, or all environments). Development is a rollup of the
// lanes only, never facts of its own.
//
// Reads go browser -> Observer directly (services/observer-client.js) on the
// view's own loop (guards-poller.js), only while the view is active and the
// page visible; deactivate() releases the loop and its listeners. The
// Observer being absent changes nothing else in Os: the view says
// UNAVAILABLE with its cause and the last time it checked, never a cached
// READY. Actions (scan, schedule) are WO-7-D; this view offers none.
//
// Presentation (concept §D5a): only the shared component classes of
// css/components.css (os-section, os-card, os-badge, os-btn, os-select,
// os-input, os-table, os-empty, os-pending, os-callout, os-meta, os-strip)
// beside this view's own hook classes; css/guards.css only lays it out.
// Status words and badges come from guards-model.js (PL ruling, WO-7-C).

import { LIVENESS } from '../../services/observer-client.js';
import { createGuardsPoller } from './guards-poller.js';
import {
  CAUSE_TEXT, ENVIRONMENTS, LANES, LIVENESS_WORDS, SCOPE_ALL, SCOPE_DEVELOPMENT, STATUS,
  developmentRollup, envLabel, environmentSummary, filterRows, rollupStatus, scopeRows,
} from './guards-model.js';

export const GUARDS_VIEW_ID = 'guards';
export const GUARDS_TITLE = 'Observer GUARDS';
export const GUARD_NAME = 'Dependency Guard';

const STATUS_FILTERS = [
  ['', 'Any status'], ['DEVIATION', 'Deviation'], ['UNKNOWN', 'Unknown'], ['STALE', 'Stale'],
  ['CONFORM', 'Conform'], ['NOT_DECLARED', 'Not declared'], ['NOT_APPLICABLE', 'Not applicable'],
  ['OBSERVED', 'Observed'],
];
const COLUMNS = ['Environment', 'World', 'Dependency', 'Installed', 'Declared', 'Latest', 'Status',
  'Last Successful Scan'];

/**
 * @param {{observerClient: object, platform: object}} ports
 */
export function createGuardsView({ observerClient, platform } = {}) {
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
  let data = createGuardsPollerState();
  // The level: {name: 'hub'|'host'|'table', scope?: string}; filters per table.
  let level = { name: 'hub' };
  const filters = { show: 'deviations', world: '', status: '', text: '', update: false };
  let renderedKey = null;

  function createGuardsPollerState() {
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

  function _button(text, onClick, { primary = false, pressed = null, label = null } = {}) {
    const button = _el('button', { className: `os-btn ${primary ? 'os-btn-primary' : 'os-btn-secondary'}`, text,
      attrs: { type: 'button' } });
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

  function formatTime(iso) {
    if (!iso) return 'never';
    const date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    return date.toLocaleString();
  }

  function formatClock(ms) {
    if (!ms) return 'not yet';
    return new Date(ms).toLocaleTimeString();
  }

  function _roots() {
    const roots = data.health && Array.isArray(data.health.roots) ? data.health.roots : [];
    return ENVIRONMENTS.map((e) => e.id).filter((id) => roots.includes(id));
  }

  function _hostId() {
    const committed = data.current && data.current.current;
    const subjects = (committed && committed.subjects) || [];
    const any = subjects.find((s) => s.host_id);
    return any ? any.host_id : 'MainHost';
  }

  function _go(next) {
    level = next;
    if (next.name === 'table') Object.assign(filters, { show: 'deviations', world: '', status: '', text: '', update: false });
    renderedKey = null;
    render();
    if (el.heading && typeof el.heading.focus === 'function') el.heading.focus();
  }

  // --- liveness ------------------------------------------------------------

  function renderLiveness() {
    _clear(el.liveness);
    const live = data.liveness;
    const words = LIVENESS_WORDS[live.state] || LIVENESS_WORDS.UNKNOWN;
    const badge = _el('span', { className: 'os-badge', text: `Observer ${words.word}` });
    badge.setAttribute('data-status', words.badge);
    badge.setAttribute('role', 'status');
    el.liveness.appendChild(badge);
    el.liveness.appendChild(_el('span', { className: 'os-meta', text: `Last checked ${formatClock(live.checkedAt)}` }));
    if (data.health && data.health.instance) {
      el.liveness.appendChild(_el('span', { className: 'os-meta', text: `Instance ${data.health.instance}` }));
    }
  }

  // The sentence under the strip when the data cannot be shown (or is paused).
  function renderNotice() {
    _clear(el.notice);
    const live = data.liveness;
    let status = null;
    let text = '';
    if (live.state === LIVENESS.UNKNOWN) {
      const pending = _el('p', { className: 'os-pending' });
      pending.appendChild(_el('span', { className: 'os-spinner', attrs: { 'aria-hidden': 'true' } }));
      pending.appendChild(_el('span', { text: 'Checking the Observer…' }));
      el.notice.appendChild(pending);
      el.notice.hidden = false;
      return;
    }
    if (live.state === LIVENESS.UNAVAILABLE) {
      status = 'offline';
      text = `The Observer is unavailable. ${CAUSE_TEXT[live.cause] || ''}`.trim();
    } else if (live.state === LIVENESS.NOT_LOADED) {
      status = 'degraded';
      text = 'The Observer runs but has no state loaded; nothing can be shown.';
    } else if (live.state === LIVENESS.PAUSED) {
      const pause = data.health && data.health.pause;
      status = 'degraded';
      text = `The Observer is paused${pause && pause.reason ? ` (${pause.reason})` : ''}: it records nothing new.`
        + `${pause && pause.detail ? ` ${pause.detail}` : ''} What it last committed is shown, not current.`;
    } else if (data.errors && data.errors.current) {
      status = 'offline';
      text = 'The Observer answered, but its current state could not be read.';
    }
    el.notice.hidden = !status;
    if (status) {
      const line = _el('p', { className: 'os-callout', text });
      line.setAttribute('data-status', status);
      el.notice.appendChild(line);
    }
  }

  function showsData() {
    const s = data.liveness.state;
    return (s === LIVENESS.READY || s === LIVENESS.PAUSED) && Boolean(data.current && data.current.current);
  }

  // --- levels --------------------------------------------------------------

  function renderPath() {
    _clear(el.path);
    if (level.name === 'hub') { el.path.hidden = true; return; }
    el.path.hidden = false;
    el.path.appendChild(_button(`Back to ${GUARD_NAME}`, () => _go({ name: 'hub' })));
    if (level.name === 'table') el.path.appendChild(_button(`Back to ${_hostId()}`, () => _go({ name: 'host' })));
  }

  function summaries() {
    const current = data.current && data.current.current;
    const roots = _roots();
    const sums = {};
    for (const env of roots) sums[env] = environmentSummary(current, data.batch, data.schedule, env, formatTime);
    const lanes = LANES.filter((id) => roots.includes(id)).map((id) => sums[id]);
    return { roots, sums, development: lanes.length ? developmentRollup(lanes) : null };
  }

  function _facts(pairs) {
    const dl = _el('dl', { className: 'os-card-facts' });
    for (const [term, desc] of pairs) {
      dl.appendChild(_el('dt', { text: term }));
      dl.appendChild(_el('dd', { text: desc }));
    }
    return dl;
  }

  function _card(title, badges, facts, action) {
    const card = _el('div', { className: 'guards-card os-card' });
    const head = _el('div', { className: 'os-card-head' });
    head.appendChild(_el('h4', { className: 'os-card-title', text: title }));
    const strip = _el('div', { className: 'os-strip' });
    badges.forEach((b) => strip.appendChild(b));
    head.appendChild(strip);
    card.appendChild(head);
    if (facts) card.appendChild(facts);
    if (action) {
      const actions = _el('div', { className: 'os-card-actions' });
      actions.appendChild(action);
      card.appendChild(actions);
    }
    return card;
  }

  function _envBadges(sum) {
    const out = [_badge(rollupStatus(sum.worst))];
    if (sum.stale) out.push(_badge('STALE'));
    if (sum.busy) out.push(_badge('BUSY'));
    return out;
  }

  function _envCard(sum) {
    const facts = _facts([
      ['Deviations', String(sum.deviations)],
      ['Unknown', String(sum.unknown)],
      ['Stale', String(sum.stale)],
      ['Last successful scan', formatTime(sum.lastSuccess)],
      ['Schedule', sum.schedule || 'Unknown'],
    ]);
    return _card(envLabel(sum.env), _envBadges({ ...sum, stale: sum.stale > 0 }), facts,
      _button('Show table', () => _go({ name: 'table', scope: sum.env }), { label: `Show the ${envLabel(sum.env)} table` }));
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

  function renderHub() {
    const { roots, sums, development } = summaries();
    const section = _section('Guards');
    const states = roots.map((env) => sums[env].worst);
    if (development) states.push(development.worst);
    const worst = ['DRIFT', 'UNKNOWN', 'CONFORMS', 'NOT_DECLARED'].find((s) => states.includes(s)) || null;
    const badges = [_badge(rollupStatus(worst))];
    if (roots.some((env) => sums[env].stale > 0)) badges.push(_badge('STALE'));
    if (roots.some((env) => sums[env].busy)) badges.push(_badge('BUSY'));
    const facts = _facts([
      ['Host', _hostId()],
      ['Environments', roots.map(envLabel).join(', ') || 'None configured'],
      ['Deviations', String(roots.reduce((n, env) => n + sums[env].deviations, 0))],
    ]);
    const grid = _el('div', { className: 'guards-cards' });
    grid.appendChild(_card(GUARD_NAME, badges, facts,
      _button(`Open ${_hostId()}`, () => _go({ name: 'host' }), { label: `Open the ${GUARD_NAME} of ${_hostId()}` })));
    section.appendChild(grid);
    return section;
  }

  function renderHost() {
    const { roots, sums, development } = summaries();
    const section = _section(`${GUARD_NAME} on ${_hostId()}`,
      roots.length ? [_button('All environments', () => _go({ name: 'table', scope: SCOPE_ALL }))] : []);
    if (!roots.length) {
      section.appendChild(_el('p', { className: 'os-empty', text: 'This Observer observes no environment.' }));
      return section;
    }
    const grid = _el('div', { className: 'guards-cards' });
    if (roots.includes('production')) grid.appendChild(_envCard(sums.production));
    if (development) {
      const badges = [_badge(rollupStatus(development.worst))];
      if (development.stale) badges.push(_badge('STALE'));
      if (development.busy) badges.push(_badge('BUSY'));
      grid.appendChild(_card('Development', badges,
        _facts([['Rollup of', development.lanes.map(envLabel).join(' and ')]]),
        _button('Show table', () => _go({ name: 'table', scope: SCOPE_DEVELOPMENT }),
          { label: 'Show the combined lanes table' })));
      for (const lane of development.lanes) grid.appendChild(_envCard(sums[lane]));
    }
    section.appendChild(grid);
    return section;
  }

  function renderTable() {
    const scope = level.scope;
    const showDeviations = _button('Show Deviations', () => { filters.show = 'deviations'; _refreshTable(true); },
      { pressed: filters.show !== 'all' });
    const showAll = _button('Show All', () => { filters.show = 'all'; _refreshTable(true); },
      { pressed: filters.show === 'all' });
    el.showButtons = [[showDeviations, 'deviations'], [showAll, 'all']];
    const section = _section(`${envLabel(scope)}: dependencies`, [showDeviations, showAll]);
    const bar = _el('div', { className: 'guards-filters' });
    el.worldSelect = _select('World', [['', 'Any world']], (v) => { filters.world = v; _refreshTable(false); });
    el.statusSelect = _select('Status', STATUS_FILTERS, (v) => { filters.status = v; _refreshTable(false); });
    el.updateSelect = _select('Updates', [['', 'Any'], ['1', 'Update available']],
      (v) => { filters.update = v === '1'; _refreshTable(false); });
    const text = _el('input', { className: 'os-input', attrs: { type: 'search', 'aria-label': 'Filter by name',
      placeholder: 'Filter by name' } });
    _on(text, 'input', () => { filters.text = text.value; _refreshTable(false); });
    [el.worldSelect.wrap, el.statusSelect.wrap, el.updateSelect.wrap, text].forEach((n) => bar.appendChild(n));
    section.appendChild(bar);
    el.tableCount = _el('p', { className: 'os-meta', attrs: { 'aria-live': 'polite' } });
    section.appendChild(el.tableCount);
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
    section.appendChild(wrap);
    el.tableEmpty = _el('p', { className: 'os-empty' });
    el.tableEmpty.hidden = true;
    section.appendChild(el.tableEmpty);
    return section;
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

  function _fillOptions(select, options) {
    const keep = select.value;
    _clear(select);
    for (const [v, text] of options) {
      const option = _el('option', { text });
      option.value = v;
      select.appendChild(option);
    }
    select.value = options.some(([v]) => v === keep) ? keep : '';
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
    const rows = showsData() ? scopeRows(current, level.scope, _roots()) : [];
    const worlds = Array.from(new Set(rows.map((r) => r.world))).sort();
    _fillOptions(el.worldSelect.select, [['', 'Any world'], ...worlds.map((w) => [w, w])]);
    filters.world = el.worldSelect.select.value;
    const shown = filterRows(rows, filters);
    _clear(el.tbody);
    for (const row of shown) {
      const tr = _el('tr');
      tr.appendChild(_el('td', { text: envLabel(row.env) }));
      tr.appendChild(_el('td', { text: row.world }));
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
      ? `${shown.length} of ${rows.length} row(s) shown${filters.show === 'all' ? '' : ' (deviations, unknown and stale)'}`
      : '';
    el.tableEmpty.hidden = shown.length > 0 || !showsData();
    el.tableEmpty.textContent = filters.show === 'all' || rows.length === 0
      ? 'No rows match these filters.'
      : 'No deviations, unknown or stale rows. Use Show All to see every row.';
  }

  // --- render --------------------------------------------------------------

  function render() {
    if (!mounted || disposed) return;
    renderLiveness();
    renderNotice();
    renderPath();
    const visible = showsData();
    if (level.name === 'table') {
      if (renderedKey !== `table|${level.scope}`) {
        _clear(el.body);
        el.body.appendChild(renderTable());
        renderedKey = `table|${level.scope}`;
      }
      el.body.hidden = !visible;
      _refreshTable(false);
      return;
    }
    // Hub and host: rebuilt only when what they show changed, so a poll does
    // not move the keyboard focus off a card's button.
    const key = JSON.stringify([level.name, visible, visible ? summaries() : null, _hostId()]);
    if (key === renderedKey) return;
    renderedKey = key;
    _clear(el.body);
    el.body.hidden = !visible;
    if (visible) el.body.appendChild(level.name === 'host' ? renderHost() : renderHub());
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
    head.appendChild(_el('span', { className: 'os-meta', text: 'Epoptis' }));
    el.root.appendChild(head);
    el.liveness = _el('div', { className: 'guards-liveness os-strip' });
    el.root.appendChild(el.liveness);
    el.notice = _el('div', { className: 'guards-notice' });
    el.root.appendChild(el.notice);
    el.path = _el('nav', { className: 'guards-path', attrs: { 'aria-label': 'Guard levels' } });
    el.root.appendChild(el.path);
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
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    domListeners.forEach(([node, type, fn]) => node.removeEventListener(type, fn));
    domListeners.length = 0;
    if (el.root && el.root.parentNode) el.root.parentNode.removeChild(el.root);
  }

  return { mount, activate, deactivate, dispose, getState: () => data, getLevel: () => level };
}
