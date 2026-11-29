// Home (BL-202 AP-1a): the seven-domain Organism Map, not a live dashboard.
// AP-1b owns retirement of the compact status line; retain its exact behavior here.
//
// D2 view port (mount / activate / deactivate / dispose). Its only inputs are:
//   - `statusSummary`, the app-owned status owner (status-summary.js). Home
//     reads ONE getSnapshot() on activate and keeps ONE subscribe() while it is
//     the active view; it starts no read, no timer and no poll of its own.
//   - `navigate`, the navigation controller's port; a destination calls it once.
//   - `config`, the one config, only for its `uiBuild` (the asset's `?v=`).
// The status line is worded by the shell's own functions (app/shell.js:
// systemAggregate, accessRow, actionsSummaryText), so it says exactly what the
// header pill and the System / Actions popovers say; the pending text is the
// shared formatter's (pending-contract.js formatPendingBadge, via the summary).
// Unknown is never shown as healthy: the badge takes the shell's status.

import { accessRow, actionsSummaryText, systemAggregate } from '../../app/shell.js';
import { DOMAINS, createDomainMap } from './domain-map.js';

/** The view id (the rail's first item, E25). */
export const HOME_VIEW_ID = 'home';

// Compatibility projection for the existing Guard consumer; no tiles are rendered.
// Destination semantics remain owned by DOMAINS, not a second Home inventory.
const RAIL_ORDER = ['chat', 'governance', 'runtime-launch', 'guards'];
export const HOME_TILES = Object.freeze(DOMAINS.flatMap((d) => d.destinations)
  .slice().sort((a, b) => RAIL_ORDER.indexOf(a.id) - RAIL_ORDER.indexOf(b.id)));

/** The wordmark: the existing @3x asset at its native size (144 x 108 px), never upscaled. */
export const HOME_WORDMARK = Object.freeze({ path: 'assets/os-wordmark@3x.png', width: 144, height: 108 });

/** The aggregate's status, as the shared badge names it (components.css .os-badge). */
const BADGE_STATUS = Object.freeze({ ok: 'healthy', degraded: 'degraded', offline: 'offline', unknown: 'unknown' });

/**
 * The status line from the summary snapshot, in the shell's own words.
 *
 * @param {object|null} snapshot  statusSummary.getSnapshot()
 * @returns {{system: {status: string, label: string}, access: {status: string, label: string},
 *            pending: string}}  status values are .os-badge data-status values
 */
export function homeStatusLine(snapshot) {
  const system = systemAggregate(snapshot);
  const access = accessRow(snapshot && snapshot.access);
  return {
    system: { status: BADGE_STATUS[system.status] || 'unknown', label: system.label },
    access: { status: access.status, label: access.label },
    pending: actionsSummaryText(snapshot && snapshot.pending),
  };
}

/** The wordmark URL, versioned with the one config's uiBuild (F185-73 convention). */
export function homeWordmarkSrc(build) {
  return build ? `${HOME_WORDMARK.path}?v=${encodeURIComponent(String(build))}` : HOME_WORDMARK.path;
}

/**
 * Create the Home view.
 *
 * @param {object} options
 * @param {{getSnapshot: () => object, subscribe: (fn: Function) => () => void}} options.statusSummary
 * @param {(id: string) => any} options.navigate
 * @param {{uiBuild?: string}} [options.config]
 * @returns {{mount(root: any): void, activate(): void, deactivate(): void, dispose(): void}}
 */
export function createHomeView({ statusSummary, navigate, config = {} } = {}) {
  if (!statusSummary || typeof statusSummary.getSnapshot !== 'function' || typeof statusSummary.subscribe !== 'function') {
    throw new Error('createHomeView: statusSummary.getSnapshot/subscribe is required');
  }
  if (typeof navigate !== 'function') throw new Error('createHomeView: navigate is required');

  const el = {};
  let domainMap = null;
  let offSummary = null;
  let disposed = false;

  function _make(doc, tag, className, text) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function _paint(snapshot) {
    if (!el.system) return;
    const line = homeStatusLine(snapshot);
    el.system.setAttribute('data-status', line.system.status);
    el.system.textContent = `System ${line.system.label}`;
    el.access.setAttribute('data-status', line.access.status);
    el.access.textContent = `Access ${line.access.label}`;
    el.pending.textContent = line.pending;
  }

  function mount(root) {
    if (disposed || el.root || !root || !root.ownerDocument) return;
    const doc = root.ownerDocument;
    const home = _make(doc, 'section', 'os-home');
    home.setAttribute('aria-label', 'Home');

    const hero = _make(doc, 'div', 'os-home-hero');
    const title = _make(doc, 'h1', 'os-home-title');
    const img = _make(doc, 'img', 'os-home-wordmark');
    img.setAttribute('src', homeWordmarkSrc(config && config.uiBuild));
    img.setAttribute('alt', 'Os');
    img.setAttribute('width', String(HOME_WORDMARK.width));
    img.setAttribute('height', String(HOME_WORDMARK.height));
    title.appendChild(img);
    hero.appendChild(title);
    hero.appendChild(_make(doc, 'p', 'os-home-tagline', 'The Organism'));

    const status = _make(doc, 'p', 'os-home-status');
    status.setAttribute('role', 'status');
    status.setAttribute('aria-live', 'polite');
    el.system = _make(doc, 'span', 'os-badge os-home-status-system');
    el.access = _make(doc, 'span', 'os-badge os-home-status-access');
    el.pending = _make(doc, 'span', 'os-home-status-pending');
    status.appendChild(el.system);
    status.appendChild(el.access);
    status.appendChild(el.pending);
    hero.appendChild(status);
    home.appendChild(hero);

    domainMap = createDomainMap({ doc, navigate });
    home.appendChild(domainMap.viewport);
    home.appendChild(_make(doc, 'p', 'os-home-map-hint',
      'Select a domain for details and architectural relationships · Semantic flows, not live traffic'));
    home.appendChild(domainMap.detail);
    const footer = _make(doc, 'footer', 'os-home-footer');
    for (const layer of ['os-home-wave', 'os-home-wave os-home-wave-echo']) {
      const wave = _make(doc, 'span', layer);
      wave.setAttribute('aria-hidden', 'true');
      footer.appendChild(wave);
    }
    footer.appendChild(_make(doc, 'span', 'os-home-credit', 'Created by Gepetto’s Workbench'));
    home.appendChild(footer);

    root.appendChild(home);
    el.root = home;
    _paint(statusSummary.getSnapshot());
  }

  function activate() {
    if (disposed) return;
    if (domainMap) domainMap.activate();
    _paint(statusSummary.getSnapshot());
    if (!offSummary) offSummary = statusSummary.subscribe((snapshot) => { if (!disposed) _paint(snapshot); });
  }

  function deactivate() {
    if (domainMap) domainMap.deactivate();
    if (offSummary) offSummary();
    offSummary = null;
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    if (domainMap) domainMap.dispose();
  }

  return { mount, activate, deactivate, dispose };
}
