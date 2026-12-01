// No fetch, no storage, no window/document globals. The Database Guard page
// of the Os view "Epoptis Observer" (BL-194 B1-5), a level of guards-view.js:
// it is built and refreshed with the view's own helpers (`kit`: the same
// shared component classes, badges, selects, the one action path and the one
// read loop), so it adds no request, no poll and no component dialect.
//
//   title line   `Database Guard`, the Observer badge, the last outcome;
//                `Recover` while the store is paused (as the Dependency page);
//   upper box    the own environment as a label (no environment filter): its
//                deviations state and figures, Not current, Scanning,
//                Updated, Next scan; the schedule select and `Scan` (guard
//                `database`); the "as declared" note; the schedule callout;
//   results      one row per database (Area, Database, Observed, Declared,
//                Backup, Status), Status filter Issues | All (default Issues);
//   detail       the selected database's evidence beside the results while
//                both stay readable, detail only with `Back to results` at a
//                constrained width (css/guards.css container query). Opening
//                or closing it sends nothing.
//
// Presentation: shared classes only (os-section, os-compact, os-table,
// os-table-sticky, os-scroll-body, os-badge, os-btn, os-select, os-callout,
// os-empty, os-meta, os-tag, os-strip); css/guards.css lays it out.

import {
  DATABASE_TEXT, databaseDetail, databaseLine, databaseRows, findRow, ownEnvironment, scheduleNotice,
} from './database-model.js';
import { SCOPE_ALL, envLabel, filterRows } from './guards-model.js';
import { SCHEDULE_CHOICES, recoverBody, scanBody, scheduleBody } from './guards-actions.js';

export const DATABASE_TITLE = 'Database Guard';
export const DATABASE_COLUMNS = Object.freeze(['Area', 'Database', 'Observed', 'Declared', 'Backup', 'Status']);
export const DATABASE_EMPTY_TEXT = 'No databases match the filter.';
export const DATABASE_ISSUES_HINT = 'Choose All under Status to see every database.';
export const BACK_TO_RESULTS = 'Back to results';
export const DETAIL_ID = 'guards-db-detail';
export const OPTIONAL_TAG = 'Optional evidence';
/** The hook classes this page toggles with `hidden` (guards-view.js HIDE_HOOKS adds them). */
export const DATABASE_HIDE_HOOKS = Object.freeze([
  'guards-database', 'guards-db-recover', 'guards-db-recover-text', 'guards-db-notice', 'guards-db-upper',
  'guards-db-schedule-notice', 'guards-db-message', 'guards-db-body', 'guards-db-detail', 'guards-db-list-empty',
]);

/**
 * @param {object} kit  the view's helpers: el, on, clear, button, badge, select, fillOptions, lock,
 *   lineState, timeBadge, updatedText, formatTime, act, controllable, paused, showsData, current,
 *   state, fillNotice, fillObserverBadge, lastOutcome, back, accessClient, now, recoverText, backText
 */
export function createDatabasePage(kit) {
  const k = kit;
  const el = {};
  const filters = { issues: true };
  let selectedKey = null;     // `${env}|${role}`: survives refreshes, never re-pointed
  let selectedName = null;    // the selected database's role, for a removed record's heading
  let detailOpen = false;
  let detailKey = null;
  let lineParts = null;
  let detailHeading = null;

  function _rowsNow() {
    return k.showsData() ? databaseRows(k.current(), k.now()) : [];
  }

  function _env() {
    const data = k.state();
    return k.showsData() ? ownEnvironment(k.current(), data.schedule) : null;
  }

  // --- build (once) --------------------------------------------------------

  function build() {
    const box = k.el('div', { className: 'guards-level guards-database' });
    const path = k.el('nav', { className: 'guards-path', attrs: { 'aria-label': 'Back' } });
    path.appendChild(k.button(k.backText, () => k.back(), { label: `Back to ${k.backText}` }));
    box.appendChild(path);

    const head = k.el('div', { className: 'guards-head os-compact' });
    el.heading = k.el('h2', { className: 'os-view-title', text: DATABASE_TITLE, attrs: { tabindex: '-1' } });
    el.observer = k.el('span', { className: 'os-badge', attrs: { role: 'status' } });
    el.outcome = k.el('span', { className: 'guards-outcome', attrs: { 'aria-live': 'polite' } });
    const right = k.el('span', { className: 'guards-head-actions' });
    el.recover = k.button('Recover', () => _recover(), { label: 'Recover the Observer and scan every environment' });
    el.recover.classList.add('guards-db-recover');
    el.recoverText = k.el('span', { className: 'os-meta guards-db-recover-text', text: k.recoverText });
    [el.recover, el.recoverText].forEach((n) => right.appendChild(n));
    [el.heading, el.observer, el.outcome, right].forEach((n) => head.appendChild(n));
    box.appendChild(head);
    el.notice = k.el('div', { className: 'guards-db-notice' });
    box.appendChild(el.notice);

    // Upper box: the own environment's line, the note, the schedule callout.
    el.upper = k.el('section', { className: 'guards-db-upper os-section os-compact', attrs: { 'aria-label': 'Environment' } });
    const lines = k.el('ul', { className: 'guards-lines', attrs: { 'aria-label': 'Environment' } });
    const li = k.el('li', { className: 'guards-line' });
    const name = k.el('span', { className: 'guards-line-name' });
    const state = k.el('span', { className: 'os-strip guards-line-state' });
    const updated = k.el('span', { className: 'os-badge guards-line-updated' });
    const next = k.el('span', { className: 'os-badge guards-line-next' });
    const schedule = k.select('Database schedule', SCHEDULE_CHOICES, (v) => _setSchedule(v));
    const scan = k.button('Scan', () => _scan(), { label: 'Scan the databases' });
    const controls = k.el('span', { className: 'guards-line-controls' });
    controls.appendChild(schedule);
    controls.appendChild(scan);
    [name, state, updated, next, controls].forEach((n) => li.appendChild(n));
    lines.appendChild(li);
    el.upper.appendChild(lines);
    lineParts = { li, name, state, updated, next, schedule, scan };
    el.upper.appendChild(k.el('p', { className: 'os-meta guards-db-note', text: DATABASE_TEXT.AS_DECLARED_NOTE }));
    el.scheduleNotice = k.el('div', { className: 'guards-db-schedule-notice' });
    el.upper.appendChild(el.scheduleNotice);
    box.appendChild(el.upper);

    el.message = k.el('p', { className: 'os-empty guards-db-message' });
    el.message.hidden = true;
    box.appendChild(el.message);

    // Results and detail, side by side while both stay readable.
    el.body = k.el('div', { className: 'guards-db-body' });
    el.results = k.el('section', { className: 'guards-db-results os-section os-compact', attrs: { 'aria-label': 'Databases' } });
    el.wrap = k.el('div', { className: 'guards-table-wrap os-scroll-body',
      attrs: { role: 'region', 'aria-label': 'Database rows', tabindex: '0' } });
    const table = k.el('table', { className: 'os-table os-compact os-table-sticky guards-table guards-db-table' });
    const thead = k.el('thead');
    const names = k.el('tr');
    for (const column of DATABASE_COLUMNS) names.appendChild(k.el('th', { text: column, attrs: { scope: 'col' } }));
    thead.appendChild(names);
    el.statusSelect = k.select('Filter databases by status', [['issues', 'Issues'], ['all', 'All']],
      (v) => { filters.issues = v !== 'all'; refreshList(); });
    const filterRow = k.el('tr', { className: 'guards-filter-row os-compact', attrs: { 'aria-label': 'Filters' } });
    DATABASE_COLUMNS.forEach((column) => {
      const th = k.el('th', { attrs: { scope: 'col' } });
      if (column === 'Status') th.appendChild(el.statusSelect);
      filterRow.appendChild(th);
    });
    thead.appendChild(filterRow);
    table.appendChild(thead);
    el.tbody = k.el('tbody');
    table.appendChild(el.tbody);
    el.wrap.appendChild(table);
    el.listEmpty = k.el('p', { className: 'os-empty guards-db-list-empty' });
    el.listEmpty.hidden = true;
    el.wrap.appendChild(el.listEmpty);
    el.results.appendChild(el.wrap);
    el.body.appendChild(el.results);

    el.detail = k.el('section', { className: 'guards-db-detail os-section os-compact',
      attrs: { id: DETAIL_ID, 'aria-labelledby': `${DETAIL_ID}-title` } });
    el.detail.hidden = true;
    el.body.appendChild(el.detail);
    box.appendChild(el.body);
    el.root = box;
    return box;
  }

  // --- refresh -------------------------------------------------------------

  function refresh() {
    const data = k.state();
    k.fillObserverBadge(el.observer);
    k.fillNotice(el.notice);
    el.recover.hidden = !k.paused();
    el.recoverText.hidden = !k.paused();
    k.lock(el.recover);
    k.clear(el.outcome);
    const last = k.lastOutcome();
    if (last) {
      const badge = k.el('span', { className: 'os-badge', text: last.word });
      badge.setAttribute('data-status', last.badge);
      el.outcome.appendChild(badge);
      el.outcome.appendChild(k.el('span', { className: 'os-meta', text: last.text }));
    }
    const visible = k.showsData();
    const env = _env();
    const line = visible ? databaseLine(k.current(), data.batch, data.schedule, k.now()) : null;
    el.upper.hidden = !visible || !line;
    el.body.hidden = !visible || !line || !line.collected;
    el.message.hidden = true;
    if (visible && !env) _message(DATABASE_TEXT.NO_OWN_ENVIRONMENT);
    else if (visible && line && !line.collected) _message(DATABASE_TEXT.NOT_OBSERVED);
    if (line) _refreshLine(line);
    _refreshScheduleNotice(visible ? scheduleNotice(data.schedule) : null);
    refreshList();
  }

  function _message(text) {
    el.message.textContent = text;
    el.message.hidden = false;
  }

  function _refreshLine(line) {
    const p = lineParts;
    p.li.setAttribute('data-env', line.env);
    p.name.textContent = line.label;
    k.lineState(p.state, line, { page: true, onFigure: () => _showIssues() });
    k.timeBadge(p.updated, k.updatedText(line));
    k.timeBadge(p.next, line.nextScan ? `Next scan ${k.formatTime(line.nextScan)}` : 'No scan scheduled');
    p.scan.setAttribute('aria-label', `Scan the databases of ${line.label}`);
    p.schedule.setAttribute('aria-label', `Database schedule of ${line.label}`);
    const options = SCHEDULE_CHOICES.map(([v, t]) => [v, t]);
    if (line.cadence === null) options.unshift(['', 'Not read yet', true]);
    k.fillOptions(p.schedule, options, line.cadence === null ? '' : line.cadence);
    k.lock(p.schedule);
    k.lock(p.scan);
    if (k.paused()) p.scan.disabled = true;
  }

  function _refreshScheduleNotice(notice) {
    k.clear(el.scheduleNotice);
    el.scheduleNotice.hidden = !notice;
    if (!notice) return;
    const callout = k.el('div', { className: 'os-callout' });
    callout.setAttribute('data-status', notice.status);
    if (notice.text) callout.appendChild(k.el('p', { text: notice.text }));
    if (notice.findings.length) {
      callout.appendChild(k.el('p', { text: notice.findingsTitle }));
      const ul = k.el('ul');
      notice.findings.forEach((f) => ul.appendChild(k.el('li', { text: f })));
      callout.appendChild(ul);
    }
    el.scheduleNotice.appendChild(callout);
  }

  function _showIssues() {
    filters.issues = true;
    el.statusSelect.value = 'issues';
    refreshList();
  }

  function _statusCell(row) {
    const cell = k.el('td');
    const strip = k.el('div', { className: 'os-strip' });
    strip.appendChild(k.badge(row.status));
    if (row.stale && row.status !== 'STALE') strip.appendChild(k.badge('STALE'));
    if (row.optional.includes('Reference differences')) {
      strip.appendChild(k.el('span', { className: 'os-tag', text: `Reference: ${OPTIONAL_TAG.toLowerCase()}` }));
    }
    cell.appendChild(strip);
    if (row.detail) cell.appendChild(k.el('div', { className: 'os-meta', text: row.detail }));
    return cell;
  }

  function _backupCell(row) {
    const cell = k.el('td', { className: 'guards-version', text: row.backup.text });
    if (row.backup.optional) cell.appendChild(k.el('div', { className: 'os-meta', text: OPTIONAL_TAG }));
    if (row.backup.note) cell.appendChild(k.el('div', { className: 'os-meta', text: row.backup.note }));
    return cell;
  }

  function refreshList() {
    if (!el.tbody) return;
    const rows = _rowsNow();
    const shown = filterRows(rows, { issues: filters.issues });
    const scroll = el.wrap.scrollTop;
    k.clear(el.tbody);
    for (const row of shown) {
      const tr = k.el('tr');
      tr.setAttribute('data-key', row.key);
      const selected = row.key === selectedKey;
      if (selected) tr.setAttribute('data-selected', 'true');
      tr.appendChild(k.el('td', { text: row.area }));
      const dbCell = k.el('td');
      const open = k.button(row.database, () => select(row.key, row.role),
        { pressed: selected, label: `Show the evidence of ${row.database}` });
      open.classList.add('guards-db-open');
      open.setAttribute('aria-controls', DETAIL_ID);
      dbCell.appendChild(open);
      tr.appendChild(dbCell);
      tr.appendChild(k.el('td', { className: 'guards-version', text: row.observed || '–' }));
      tr.appendChild(k.el('td', { className: 'guards-version', text: row.declared || '–' }));
      tr.appendChild(_backupCell(row));
      tr.appendChild(_statusCell(row));
      el.tbody.appendChild(tr);
    }
    el.wrap.scrollTop = scroll;
    el.listEmpty.hidden = shown.length > 0 || rows.length === 0;
    el.listEmpty.textContent = filters.issues ? `${DATABASE_EMPTY_TEXT} ${DATABASE_ISSUES_HINT}` : DATABASE_EMPTY_TEXT;
    if (k.showsData() && rows.length === 0 && _env() && databaseLineCollected()) _message(DATABASE_TEXT.NO_ROWS);
    _refreshDetail(rows);
  }

  function databaseLineCollected() {
    const line = databaseLine(k.current(), k.state().batch, k.state().schedule, k.now());
    return Boolean(line && line.collected);
  }

  // --- detail --------------------------------------------------------------

  /** Select a database: presentation only, no request. */
  function select(key, role) {
    selectedKey = key;
    selectedName = role;
    detailOpen = true;
    detailKey = null;
    refreshList();
    if (detailHeading && typeof detailHeading.focus === 'function') detailHeading.focus();
  }

  /** Back to results: the selection, filter and scroll stay; focus returns to the row. */
  function backToResults() {
    detailOpen = false;
    detailKey = null;
    refreshList();
    const button = _rowButton(selectedKey);
    if (button && typeof button.focus === 'function') button.focus();
  }

  function _rowButton(key) {
    for (const tr of el.tbody.children) {
      if (tr.getAttribute('data-key') === key) return tr.children[1] && tr.children[1].children[0];
    }
    return null;
  }

  function _refreshDetail(rows) {
    const open = Boolean(selectedKey) && detailOpen && k.showsData();
    el.detail.hidden = !open;
    if (open) el.body.classList.add('guards-db-detail-open');
    else el.body.classList.remove('guards-db-detail-open');
    if (!open) return;
    const row = findRow(rows, selectedKey);
    const key = JSON.stringify([selectedKey, row ? row.record : null, row ? row.status : null]);
    if (key === detailKey) return;
    detailKey = key;
    k.clear(el.detail);
    const head = k.el('div', { className: 'guards-db-detail-head' });
    const title = row ? `${row.database} · ${row.area} · ${envLabel(row.env)}` : String(selectedName);
    const heading = k.el('h3', { className: 'os-section-title', text: title,
      attrs: { id: `${DETAIL_ID}-title`, tabindex: '-1' } });
    head.appendChild(heading);
    const back = k.button(BACK_TO_RESULTS, () => backToResults(), { label: BACK_TO_RESULTS });
    back.classList.add('guards-db-back');
    head.appendChild(back);
    el.detail.appendChild(head);
    detailHeading = heading;
    if (!row) {
      const removed = k.el('p', { className: 'os-callout', text: DATABASE_TEXT.REMOVED });
      removed.setAttribute('data-status', 'stale');
      el.detail.appendChild(removed);
      return;
    }
    const strip = k.el('div', { className: 'os-strip' });
    strip.appendChild(k.badge(row.status));
    if (row.stale && row.status !== 'STALE') strip.appendChild(k.badge('STALE'));
    el.detail.appendChild(strip);
    for (const section of databaseDetail(row, k.now())) el.detail.appendChild(_section(section));
  }

  function _section(section) {
    const box = k.el('section', { className: 'guards-db-section', attrs: { 'aria-label': section.title } });
    box.setAttribute('data-section', section.id);
    box.appendChild(k.el('h4', { text: section.title }));
    for (const note of section.notes) {
      const callout = k.el('p', { className: 'os-callout', text: note.text });
      callout.setAttribute('data-status', note.status);
      box.appendChild(callout);
    }
    const dl = k.el('dl', { className: 'guards-db-facts' });
    for (const [label, value] of section.facts) {
      dl.appendChild(k.el('dt', { className: 'os-meta-label', text: label }));
      dl.appendChild(k.el('dd', { text: value }));
    }
    box.appendChild(dl);
    for (const item of section.items) {
      box.appendChild(k.el('p', { className: 'os-meta-label', text: item.title }));
      if (item.values.length === 0) {
        box.appendChild(k.el('p', { className: 'os-meta', text: 'None' }));
      } else {
        const ul = k.el('ul', { className: 'guards-db-values' });
        item.values.forEach((v) => ul.appendChild(k.el('li', { text: v })));
        box.appendChild(ul);
      }
      if (item.more) box.appendChild(k.el('p', { className: 'os-meta', text: item.more }));
    }
    return box;
  }

  // --- actions -------------------------------------------------------------

  function _scan() {
    if (k.paused()) return;
    const body = scanBody(_env() || SCOPE_ALL, 'database');
    k.act((b) => k.accessClient.observerRequestScan(b), body);
  }

  function _recover() {
    if (!k.paused()) return;
    k.act((b) => k.accessClient.observerRequestScan(b), recoverBody());
  }

  function _setSchedule(cadence) {
    const env = _env();
    const line = k.showsData() ? databaseLine(k.current(), k.state().batch, k.state().schedule, k.now()) : null;
    if (!env || (line && line.cadence === cadence)) return;
    k.act((b) => k.accessClient.observerConfigureSchedule(b), scheduleBody(env, cadence, 'database'));
  }

  return {
    build, refresh,
    get heading() { return el.heading; },
    getFilters: () => ({ ...filters }),
    getSelection: () => ({ key: selectedKey, open: detailOpen }),
  };
}
