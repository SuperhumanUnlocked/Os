// No fetch, no storage, no window/document globals. The Os view "Epoptis
// Observer": what the paired Epoptis Observer knows, and the two governed
// actions on it.
//
// Levels, each a state inside this one registered view (PL ruling,
// WO-7-H); entering the view shows the entry level, a poll never changes it:
//   entry       the title with the Observer badge; one tile per Guard
//               (guards-model.js GUARDS: the Dependency Guard and, BL-194
//               B1-5, the Database Guard): per environment its line state and
//               `Updated`. One control each. Both tiles share one
//               structure, a title band then one block per configured
//               environment in the same order (a gap block where a tile has no
//               line for it), on one row grid, so an environment's block
//               starts at the same height in both tiles (guards.css).
//   database    the Database Guard page (database-view.js), built and
//               refreshed with this view's helpers on the same read loop.
//   dependency  the Dependency Guard page, compact (`os-compact`) and fixed
//               to the view's height: only the list rows scroll.
//               title line   title, Observer badge, last outcome, `Scan all`
//                            (`Recover` while paused);
//               upper box    one narrow line per environment, one row of
//                            equal badges: the deviations state, the
//                            figures (updates, not verifiable: buttons that
//                            set the list filters), Not current, Scanning,
//                            Updated, Next scan; then schedule and Scan;
//               lower box    the list: a fixed two-row header (column
//                            names, one filter per column), the rows in an
//                            `os-scroll-body`.
//
// Reads go browser -> Observer directly (services/observer-client.js, GET
// only) on the view's one loop (guards-poller.js), only while the view is
// active and the page visible; both levels show the same read. Actions go
// only to S1 (AccessClient.observerRequestScan / observerConfigureSchedule,
// the governed cluster `observer_control`), one at a time, never retried;
// the answer body decides what they achieved (guards-actions.js), shown as a
// badge in the title line and a toast naming the Observer's targets.
//
// Presentation (concept §D5a): only the shared component classes of
// css/components.css (os-section, os-compact, os-card, os-card-button,
// os-scroll-body, os-table-sticky, os-badge, os-badge-button, os-btn, os-select, os-input,
// os-table, os-empty, os-pending, os-callout, os-meta, os-strip, os-toast)
// beside this view's own hook classes; css/guards.css only lays it out.

import { LIVENESS } from '../../services/observer-client.js';
import { createGuardsPoller } from './guards-poller.js';
import {
  CAUSE_TEXT, GUARDS, LIVENESS_WORDS, SCOPE_ALL, SHOW_LABELS, STATUS,
  areasOf, configuredEnvironments, environmentLines, filterRows, listRows,
  rowEnvironments, scopeEnvironments, shortTime, showScopes,
} from './guards-model.js';
import { SCHEDULE_CHOICES, actionOutcome, recoverBody, scanBody, scheduleBody } from './guards-actions.js';
import {
  environmentEntries, environmentLines as databaseEnvironmentLines, environmentRows,
} from './database-environments.js';
import { DATABASE_HIDE_HOOKS, createDatabasePage } from './database-view.js';

export const GUARDS_VIEW_ID = 'guards';
export const GUARDS_TITLE = 'Epoptis Observer';
export const DEPENDENCY_GUARD = GUARDS[0].id;
export const DATABASE_GUARD_LEVEL = GUARDS[1].id;
export const BACK_TEXT = 'Epoptis Observer';
export const RECOVER_TEXT = 'The Observer is paused. Recover clears the pause and collects every environment once.';
export const EMPTY_TEXT = 'No rows match the filters.';
export const ISSUES_HINT = 'Choose All under Status to see every dependency.';
/**
 * The hook class of every element this view toggles with `hidden`.
 * Each such element carries exactly one of them; css/guards.css's hidden rule
 * must win over every `display` rule that can match it, and the static guard
 * in js/panels/guards-view.test.js reads this list (not a copy).
 */
export const HIDE_HOOKS = Object.freeze([
  'guards-entry', 'guards-guard', 'guards-notice', 'guards-tile-status', 'guards-tile-lines',
  'guards-scan-all', 'guards-recover', 'guards-recover-text', 'guards-upper', 'guards-list', 'guards-empty',
  ...DATABASE_HIDE_HOOKS,
]);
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
  const tiles = new Map();
  const domListeners = [];
  let mounted = false;
  let disposed = false;
  let poller = null;
  let data = emptyState();
  let level = 'entry';
  const filters = { scope: SCOPE_ALL, area: '', text: '', newer: false, issues: true };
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

  // A select named by its aria-label only; its first option says what it is.
  function _select(label, options, onChange) {
    const select = _el('select', { className: 'os-select', attrs: { 'aria-label': label } });
    _fillOptions(select, options);
    _on(select, 'change', () => onChange(select.value));
    return select;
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

  // The view's one time format (guards-model.js shortTime): no seconds.
  function formatTime(iso) {
    return shortTime(iso) || '-';
  }

  function _roots() {
    return configuredEnvironments(data.health && data.health.roots);
  }

  function _current() {
    return data.current && data.current.current;
  }

  function accepted() {
    const s = data.liveness.state;
    return s === LIVENESS.READY || s === LIVENESS.PAUSED;
  }

  function showsData() {
    return accepted() && Boolean(_current()) && !data.errors.current;
  }

  function showsDatabase() {
    return accepted() && Boolean(_current() || data.databases);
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

  function _fillNotice(slot) {
    _clear(slot);
    const notice = _notice();
    slot.hidden = !notice;
    if (!notice) return;
    if (notice.pending) {
      const pending = _el('p', { className: 'os-pending' });
      pending.appendChild(_el('span', { className: 'os-spinner', attrs: { 'aria-hidden': 'true' } }));
      pending.appendChild(_el('span', { text: notice.text }));
      slot.appendChild(pending);
      return;
    }
    const line = _el('p', { className: 'os-callout', text: notice.text });
    line.setAttribute('data-status', notice.status);
    slot.appendChild(line);
  }

  function _fillObserverBadge(badge) {
    const words = LIVENESS_WORDS[data.liveness.state] || LIVENESS_WORDS.UNKNOWN;
    badge.textContent = `Observer ${words.word}`;
    badge.setAttribute('data-status', words.badge);
  }

  function _lock(control) {
    control.disabled = !controllable();
    control.setAttribute('aria-busy', action.inFlight ? 'true' : 'false');
  }

  // A figure badge that sets the list filters: a real button.
  function _figure(key, text, label, onClick) {
    const status = STATUS[key] || STATUS.UNKNOWN;
    const button = _el('button', { className: 'os-badge os-badge-button', text,
      attrs: { type: 'button', 'aria-label': label } });
    button.setAttribute('data-status', status.badge);
    _on(button, 'click', onClick);
    return button;
  }

  // A line's badges, as the Guard page (`page`: figures are buttons, with
  // not verifiable and outdated) and the tile (one control: plain badges)
  // show them. Rebuilt only when they changed, so a poll keeps the focus.
  function _lineState(slot, line, { page, onFigure = _showFigure }) {
    const key = JSON.stringify([page, line.state, line.stateText, line.updatesText, line.notVerifiableText,
      line.outdated, line.busy, line.availability]);
    if (slot.guardsKey === key) return;
    slot.guardsKey = key;
    _clear(slot);
    const label = line.label;
    // An environment that is not OBSERVED (Database Guard, BL-194 B1-7): its
    // state in words, no figures; never counted as conforming.
    if (line.availability) {
      const badge = _el('span', { className: 'os-badge', text: line.availability.word });
      badge.setAttribute('data-status', line.availability.badge);
      slot.appendChild(badge);
      if (line.busy) slot.appendChild(_badge('SCANNING'));
      return;
    }
    if (page && line.state === 'DEVIATION') {
      slot.appendChild(_figure('DEVIATION', line.stateText, `Show the ${line.stateText} of ${label}`,
        () => onFigure(line.env, 'issues')));
    } else {
      slot.appendChild(_badge(line.state, line.stateText));
    }
    if (line.updatesText) {
      slot.appendChild(page
        ? _figure('UPDATES', line.updatesText, `Show the ${line.updatesText} in ${label}`,
          () => onFigure(line.env, 'updates'))
        : _badge('UPDATES', line.updatesText));
    }
    if (page && line.notVerifiableText) {
      slot.appendChild(_figure('UNKNOWN', line.notVerifiableText,
        `Show the ${line.notVerifiableText} ${line.figureNoun || 'dependencies'} of ${label}`,
        () => onFigure(line.env, 'issues')));
    }
    if (page && line.outdated) slot.appendChild(_badge('STALE'));
    if (line.busy) slot.appendChild(_badge('SCANNING'));
  }

  // The time badges of a line or a tile line: neutral, the same component.
  function _timeBadge(node, text) {
    node.textContent = text;
    node.setAttribute('data-status', STATUS.TIME.badge);
  }

  function _updatedText(line) {
    return line.updated ? `Updated ${formatTime(line.updated)}` : 'Not updated yet';
  }

  // A figure click: the list shows that environment and that subject; area
  // and search are cleared; the layout stays as it is.
  function _showFigure(env, subject) {
    filters.scope = env;
    filters.area = '';
    filters.text = '';
    filters.issues = subject !== 'updates';
    filters.newer = subject === 'updates';
    el.search.value = '';
    el.areaSelect.value = '';
    el.latestSelect.value = filters.newer ? 'newer' : '';
    el.statusSelect.value = filters.issues ? 'issues' : 'all';
    _refreshList();
  }

  function _go(next) {
    level = next;
    refresh();
    const heading = level === 'entry' ? el.entryHeading
      : level === DATABASE_GUARD_LEVEL ? databasePage.heading : el.guardHeading;
    if (heading && typeof heading.focus === 'function') heading.focus();
  }

  // --- build (once) --------------------------------------------------------

  function _buildEntry() {
    const box = _el('div', { className: 'guards-level guards-entry' });
    const head = _el('div', { className: 'guards-head' });
    el.entryHeading = _el('h2', { className: 'os-view-title', text: GUARDS_TITLE, attrs: { tabindex: '-1' } });
    el.entryObserver = _el('span', { className: 'os-badge', attrs: { role: 'status' } });
    head.appendChild(el.entryHeading);
    head.appendChild(el.entryObserver);
    box.appendChild(head);
    el.entryNotice = _el('div', { className: 'guards-notice' });
    box.appendChild(el.entryNotice);
    const grid = _el('div', { className: 'guards-tiles' });
    for (const guard of GUARDS) {
      const tile = _el('button', { className: 'os-card os-card-button guards-tile',
        attrs: { type: 'button', 'data-guard': guard.id, 'aria-label': `Open ${guard.title}` } });
      const title = _el('span', { className: 'os-card-title os-card-band guards-tile-title', text: guard.title });
      const status = _el('span', { className: 'os-strip guards-tile-status' });
      const list = _el('span', { className: 'os-card-divided guards-tile-lines' });
      [title, status, list].forEach((n) => tile.appendChild(n));
      _on(tile, 'click', () => _go(guard.id));
      grid.appendChild(tile);
      tiles.set(guard.id, { tile, status, list, key: null });
    }
    box.appendChild(grid);
    return box;
  }

  function _buildGuard() {
    const box = _el('div', { className: 'guards-level guards-guard' });
    const path = _el('nav', { className: 'guards-path', attrs: { 'aria-label': 'Back' } });
    path.appendChild(_button(BACK_TEXT, () => _go('entry'), { label: `Back to ${BACK_TEXT}` }));
    box.appendChild(path);

    // Title line: title, Observer badge, last outcome, Scan all / Recover.
    const head = _el('div', { className: 'guards-head os-compact' });
    el.guardHeading = _el('h2', { className: 'os-view-title', text: GUARDS[0].title, attrs: { tabindex: '-1' } });
    el.guardObserver = _el('span', { className: 'os-badge', attrs: { role: 'status' } });
    el.outcome = _el('span', { className: 'guards-outcome', attrs: { 'aria-live': 'polite' } });
    const right = _el('span', { className: 'guards-head-actions' });
    el.scanAll = _button('Scan all', () => _scanAll(), { label: 'Scan all environments' });
    el.scanAll.classList.add('guards-scan-all');
    el.recover = _button('Recover', () => _recover(), { label: 'Recover the Observer and scan every environment' });
    el.recover.classList.add('guards-recover');
    el.recoverText = _el('span', { className: 'os-meta guards-recover-text', text: RECOVER_TEXT });
    [el.scanAll, el.recover, el.recoverText].forEach((n) => right.appendChild(n));
    [el.guardHeading, el.guardObserver, el.outcome, right].forEach((n) => head.appendChild(n));
    box.appendChild(head);
    el.guardNotice = _el('div', { className: 'guards-notice' });
    box.appendChild(el.guardNotice);

    // Upper box: the environment lines only.
    const upper = _el('section', { className: 'guards-upper os-section os-compact',
      attrs: { 'aria-label': 'Environments' } });
    el.upper = upper;
    el.lines = _el('ul', { className: 'guards-lines', attrs: { 'aria-label': 'Environments' } });
    upper.appendChild(el.lines);
    box.appendChild(upper);

    // Lower box: the list. A fixed two-row header (the column names, one
    // filter per column); only the rows scroll (os-scroll-body).
    const list = _el('section', { className: 'guards-list os-section os-compact', attrs: { 'aria-label': 'Dependencies' } });
    el.listSection = list;
    const wrap = _el('div', { className: 'guards-table-wrap os-scroll-body',
      attrs: { role: 'region', 'aria-label': 'Dependency rows', tabindex: '0' } });
    const table = _el('table', { className: 'os-table os-compact os-table-sticky guards-table' });
    const thead = _el('thead');
    const names = _el('tr');
    for (const name of COLUMNS) names.appendChild(_el('th', { text: name, attrs: { scope: 'col' } }));
    thead.appendChild(names);
    el.scopeSelect = _select('Filter by environment', [[SCOPE_ALL, 'All']], (v) => { filters.scope = v; _refreshList(); });
    el.areaSelect = _select('Filter by area', [['', 'All']], (v) => { filters.area = v; _refreshList(); });
    el.search = _el('input', { className: 'os-input', attrs: { type: 'search', 'aria-label': 'Search dependencies',
      placeholder: 'Search' } });
    _on(el.search, 'input', () => { filters.text = el.search.value; _refreshList(); });
    el.latestSelect = _select('Filter by latest version', [['', 'All'], ['newer', 'Newer available']],
      (v) => { filters.newer = v === 'newer'; _refreshList(); });
    el.statusSelect = _select('Filter by status', [['issues', 'Issues'], ['all', 'All']],
      (v) => { filters.issues = v !== 'all'; _refreshList(); });
    const filterRow = _el('tr', { className: 'guards-filter-row os-compact', attrs: { 'aria-label': 'Filters' } });
    for (const control of [el.scopeSelect, el.areaSelect, el.search, null, null, el.latestSelect, el.statusSelect]) {
      const th = _el('th', { attrs: { scope: 'col' } });
      if (control) th.appendChild(control);
      filterRow.appendChild(th);
    }
    thead.appendChild(filterRow);
    table.appendChild(thead);
    el.tbody = _el('tbody');
    table.appendChild(el.tbody);
    wrap.appendChild(table);
    el.empty = _el('p', { className: 'os-empty guards-empty' });
    el.empty.hidden = true;
    wrap.appendChild(el.empty);
    list.appendChild(wrap);
    box.appendChild(list);
    return box;
  }

  // One narrow line per configured environment, built when the roots change;
  // its controls stay in place across polls (focus and open lists survive).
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
      const updated = _el('span', { className: 'os-badge guards-line-updated' });
      const next = _el('span', { className: 'os-badge guards-line-next' });
      const schedule = _select(`Schedule of ${label}`, SCHEDULE_CHOICES,
        (v) => _setSchedule(env, v));
      const scan = _button('Scan', () => _scan(env), { label: `Scan ${label}` });
      const controls = _el('span', { className: 'guards-line-controls' });
      controls.appendChild(schedule);
      controls.appendChild(scan);
      [name, state, updated, next, controls].forEach((n) => li.appendChild(n));
      el.lines.appendChild(li);
      lines.set(env, { state, updated, next, schedule, scan });
    }
  }

  // --- refresh (every update) ----------------------------------------------

  function refresh() {
    if (!mounted || disposed) return;
    el.entry.hidden = level !== 'entry';
    el.guard.hidden = level !== DEPENDENCY_GUARD;
    el.database.hidden = level !== DATABASE_GUARD_LEVEL;
    if (level === DATABASE_GUARD_LEVEL) {
      databasePage.refresh();
      return;
    }
    const visible = showsData();
    const current = _current();
    const envLines = visible ? environmentLines(current, data.batch, data.schedule, _roots()) : [];
    if (level === 'entry') {
      _fillObserverBadge(el.entryObserver);
      _fillNotice(el.entryNotice);
      _refreshTiles(envLines, visible);
      return;
    }
    _fillObserverBadge(el.guardObserver);
    _fillNotice(el.guardNotice);
    el.scanAll.hidden = paused();
    el.recover.hidden = !paused();
    el.recoverText.hidden = !paused();
    _lock(el.scanAll);
    _lock(el.recover);
    _clear(el.outcome);
    if (action.last) {
      const badge = _el('span', { className: 'os-badge', text: action.last.word });
      badge.setAttribute('data-status', action.last.badge);
      el.outcome.appendChild(badge);
      el.outcome.appendChild(_el('span', { className: 'os-meta', text: action.last.text }));
    }
    el.upper.hidden = !visible;
    el.listSection.hidden = !visible;
    if (visible) {
      _buildLines(_roots());
      for (const line of envLines) {
        const parts = lines.get(line.env);
        if (!parts) continue;
        _lineState(parts.state, line, { page: true });
        _timeBadge(parts.updated, _updatedText(line));
        _timeBadge(parts.next, line.nextScan ? `Next scan ${formatTime(line.nextScan)}` : 'No scan scheduled');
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

  // The tiles: per environment its deviations state, its updates figure and
  // Updated (plain badges: the tile is one control); Unavailable (no lines)
  // when the Observer cannot be read. The Dependency Guard tile has a line per
  // configured environment. Each tile depends on its own usable reads.
  function _refreshTiles(envLines, visible) {
    const dbVisible = showsDatabase();
    const dbLines = dbVisible ? databaseTileLines() : [];
    // One environment order for both tiles (the configured roots,
    // then any other line's environment), so the same block sits in the same
    // row of the shared grid.
    const order = [..._roots()];
    for (const l of [...envLines, ...dbLines]) if (!order.includes(l.env)) order.push(l.env);
    const envs = visible || dbVisible ? order : [];
    _refreshTile(tiles.get(DEPENDENCY_GUARD), envLines, visible, envs);
    _refreshTile(tiles.get(DATABASE_GUARD_LEVEL), dbLines, dbVisible, envs);
  }

  // The Database Guard tile: one line per environment, from the same read as
  // its page (database-environments.js).
  function databaseTileLines() {
    const { entries } = environmentEntries(data);
    const rows = environmentRows(entries, p.now());
    return databaseEnvironmentLines(entries, rows, data.batch, data.schedule, formatTime);
  }

  // The tile's rows (title band + one per environment, at least one for the
  // Unavailable strip): guards.css spans the tile over them as a subgrid.
  function _tileRows(node, rows) {
    node.setAttribute('data-rows', String(rows));
    if (node.style && typeof node.style.setProperty === 'function') {
      node.style.setProperty('--guards-tile-rows', String(rows));
    }
  }

  function _refreshTile(tile, envLines, visible, envs) {
    const unavailable = data.liveness.state === LIVENESS.UNAVAILABLE;
    const key = JSON.stringify([visible, unavailable, envs,
      envLines.map((l) => [l.label, l.state, l.stateText, l.updatesText, l.busy, l.updated, l.availability])]);
    if (key === tile.key) return;
    tile.key = key;
    _tileRows(tile.tile, 1 + Math.max(envs.length, 1));
    _clear(tile.status);
    if (unavailable) {
      const badge = _el('span', { className: 'os-badge', text: LIVENESS_WORDS.UNAVAILABLE.word });
      badge.setAttribute('data-status', LIVENESS_WORDS.UNAVAILABLE.badge);
      tile.status.appendChild(badge);
    }
    tile.status.hidden = !unavailable;
    _clear(tile.list);
    tile.list.hidden = !visible;
    for (const env of envs) {
      const line = envLines.find((l) => l.env === env);
      if (!line) {
        // No line of this environment in this tile: an empty block keeps the
        // next environment level with the other tile.
        tile.list.appendChild(_el('span', { className: 'guards-tile-gap', attrs: { 'data-env': env, 'aria-hidden': 'true' } }));
        continue;
      }
      const row = _el('span', { className: 'guards-tile-line' });
      row.setAttribute('data-env', line.env);
      row.appendChild(_el('span', { className: 'guards-tile-env', text: line.label }));
      const state = _el('span', { className: 'os-strip guards-tile-details' });
      _lineState(state, line, { page: false });
      const updated = _el('span', { className: 'os-badge' });
      _timeBadge(updated, _updatedText(line));
      state.appendChild(updated);
      row.appendChild(state);
      tile.list.appendChild(row);
    }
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

  function _version(text, full) {
    const cell = _el('td', { className: 'guards-version', text: text || '–' });
    if (full) cell.setAttribute('title', full);
    return cell;
  }

  function _refreshList() {
    if (!el.tbody || level !== DEPENDENCY_GUARD) return;
    const visible = showsData();
    // Only what the roots hold; while no roots are known the choice stays.
    const scopes = showScopes(_roots());
    if (scopes.length) {
      if (!scopes.includes(filters.scope)) filters.scope = SCOPE_ALL;
      _fillOptions(el.scopeSelect, scopes.map((s) => [s, s === SCOPE_ALL ? 'All' : (SHOW_LABELS[s] || s)]), filters.scope);
    }
    const rows = visible ? listRows(_current(), scopeEnvironments(filters.scope, _roots())) : [];
    _fillOptions(el.areaSelect, [['', 'All'], ...areasOf(rows).map((a) => [a, a])], filters.area);
    filters.area = el.areaSelect.value;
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
      tr.appendChild(_version(row.installed, row.full));
      tr.appendChild(_version(row.declared, row.full));
      tr.appendChild(_version(row.latest, row.full));
      tr.appendChild(_statusCell(row));
      el.tbody.appendChild(tr);
    }
    el.empty.hidden = shown.length > 0 || !visible;
    el.empty.textContent = filters.issues ? `${EMPTY_TEXT} ${ISSUES_HINT}` : EMPTY_TEXT;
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

  // The Database Guard page: this view's helpers, its one action path and its
  // one read state (BL-194 B1-5); no request or poll of its own.
  const databasePage = createDatabasePage({
    el: (...a) => _el(...a), clear: (n) => _clear(n),
    button: (...a) => _button(...a), badge: (...a) => _badge(...a), select: (...a) => _select(...a),
    fillOptions: (...a) => _fillOptions(...a), lock: (n) => _lock(n), lineState: (...a) => _lineState(...a),
    timeBadge: (...a) => _timeBadge(...a), updatedText: (l) => _updatedText(l), formatTime,
    act: (send, body) => _act(send, body), paused, showsData: showsDatabase,
    state: () => data, fillNotice: (s) => _fillNotice(s), fillObserverBadge: (b) => _fillObserverBadge(b),
    lastOutcome: () => action.last, back: () => _go('entry'), accessClient, now: () => p.now(),
    recoverText: RECOVER_TEXT, backText: BACK_TEXT,
  });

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
    el.root = _el('div', { className: 'guards-view' });
    el.entry = _buildEntry();
    el.guard = _buildGuard();
    el.database = databasePage.build();
    el.root.appendChild(el.entry);
    el.root.appendChild(el.guard);
    el.root.appendChild(el.database);
    root.appendChild(el.root);
    refresh();
  }

  // Entering the view shows the entry level; polls never change the level.
  function activate(ctx = {}) {
    const token = typeof ctx.isCurrent === 'function' ? ctx.isCurrent : () => true;
    if (disposed || !mounted || !token() || poller) return;
    level = 'entry';
    refresh();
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
    getState: () => data, getFilters: () => ({ ...filters }), getLevel: () => level,
  };
}
