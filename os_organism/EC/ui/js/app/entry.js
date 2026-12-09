// The page's one module entry (BL-185 AP-4c-2). index.html runs config.js
// first, as a classic script: it defines window.OS_ORGANISM_CONFIG and the uiBuild
// marker. Then it runs this module, which is the ONLY place that touches the
// host: it reads window.OS_ORGANISM_CONFIG once and passes it down, and it owns the
// shell (tabs and one wrapper per view), the boot-failure line and the
// build-marker check. Every other module receives what it needs through ports.
//
// The header's dots and pending badge belong to the app-owned status summary
// (status-summary.js, BL-185 AP-5a). Governance gates its pending reads on the
// Access status (governance-view.js `refreshPending`); it reads the summary's
// live `accessStatus` through the shared view platform, never a global.
//
// Os V1 shell (BL-185 AP-5b): the view buttons live in the rail
// (#service-tabs), the views in the workspace (#service-content). shell.js
// collapses the rail and opens the System / Actions popovers; it reads only
// the status summary, and "Open Governance" goes through the navigation
// controller, as a rail click does.
//
// Approval card (BL-185 AP-5c): one non-modal card under the header, fed by
// the same summary (no second pending read) and deciding through the app's
// one AccessClient with Governance's typed outcome rules.

import { createOsApp } from './bootstrap.js';
import { createStatusSummary } from './status-summary.js';
import { createShell } from './shell.js';
import { createApprovalCard } from './approval-card.js';
import { HOME_VIEW_ID, createHomeView } from '../views/home/home-view.js';
import {
  CHAT_SLOT_ID, VIEW_IDS, createClientFactories, createStoreFactories, createHostPlatform,
  createLoadSpecs, createViewFactories, isChatReady, startRuntimeStore,
} from './factories.js';
import { ObserverClient } from '../services/observer-client.js';
//
// Home (BL-185 AP-X-3a, PL ruling E25): a view of its own and the rail's first
// item. It reads only the status summary, so it is registered here, after the
// summary exists and before the first navigation. Start rule: a new start (a
// new tab or browser) opens Home; a plain reload restores the last view
// (navigation.initialTarget(), `gepetto.ui.activePanel` unchanged). The
// difference is one per-tab sessionStorage flag, never a persistent key.
export const BOOT_FAILED_TEXT = 'The workbench could not start';
// (retired AP-9a) runtime-launch-panel.js BUILD_STALE_TEXT, verbatim.
export const BUILD_STALE_TEXT = 'The workbench was updated on the server — this page is still '
  + 'running the previous version. Reload the page.';

// The rail labels. Chat is "Chat" only (PL ruling, X-1): the device is named in
// the Chat view's own header (F185-60), not in the rail.
export const RAIL_TITLES = Object.freeze({
  home: 'Home', chat: 'Chat', governance: 'Governance', 'runtime-launch': 'Runtime Launcher',
  guards: 'Observer Guards',
});
// Approved navigation captions, not a second domain capability/relationship model.
const RAIL_CAPTIONS = Object.freeze({
  home: 'The Organism', chat: 'Ergon Cheir', governance: 'Melissokómos',
  'runtime-launch': 'Ergon Cheir', guards: 'Epóptis',
});

/** The rail and workspace order: Home first (E25), then the views (VIEW_IDS). */
export const SHELL_VIEW_IDS = Object.freeze([HOME_VIEW_ID, ...VIEW_IDS]);

/** E25: the per-tab "this tab has started" flag (sessionStorage only). */
export const SESSION_FLAG_KEY = 'gepetto.ui.session';

/**
 * E25 start rule. The flag set ('1') means this tab already started, so this
 * is a reload: restore the last view (null: the app's own initialTarget()).
 * No flag means a new start: set it and open Home. A sessionStorage that is
 * missing or throws cannot tell a reload from a new start; then the last view
 * is restored as before E25, and Home is never forced on every reload.
 *
 * @param {object} host  the window object
 * @returns {string|null}  HOME_VIEW_ID for a new start, else null
 */
export function sessionStartTarget(host) {
  let session = null;
  try { session = (host && host.sessionStorage) || null; } catch (e) { session = null; }
  if (!session) return null;
  try {
    if (session.getItem(SESSION_FLAG_KEY) === '1') return null;
    session.setItem(SESSION_FLAG_KEY, '1');
  } catch (e) {
    return null;
  }
  return HOME_VIEW_ID;
}

// The primary label alone names the native button, including in icon-only mode.
function _labelTab(tab, title, caption) {
  const doc = tab.ownerDocument;
  const label = doc.createElement('span');
  label.className = 'os-rail-label';
  label.setAttribute('aria-hidden', 'true');
  for (const [className, text] of [['os-rail-primary', title], ['os-rail-caption', caption]]) {
    const line = doc.createElement('span');
    line.className = className;
    line.textContent = text;
    label.appendChild(line);
  }
  tab.appendChild(label);
  tab.setAttribute('aria-label', title);
  tab.title = title;
}

/**
 * Put one visible, non-dismissable failure line at the top of `container`.
 * Used for a missing config, a factory refusal and a failed first mount.
 */
export function renderBootError(container, err) {
  if (!container || !container.ownerDocument) return null;
  const doc = container.ownerDocument;
  const line = doc.createElement('div');
  line.className = 'boot-error feedback-error';
  line.setAttribute('role', 'alert');
  const why = err && err.message ? err.message : String(err);
  line.textContent = `${BOOT_FAILED_TEXT}: ${why}. Reload the page; if this persists, check config.js `
    + 'and the browser console.';
  if (typeof container.insertBefore === 'function' && container.firstChild) {
    container.insertBefore(line, container.firstChild);
  } else {
    container.appendChild(line);
  }
  return line;
}

/**
 * The stale-page check ((retired AP-9a) runtime-launch-panel.js:1240-1340, F185-21): config.js
 * re-fetched uncached and read as TEXT (never re-executed); silent on every
 * failure; latched once stale.
 *
 * @param {{running: string, fetchText: () => Promise<string|null>, onStale: () => void}} options
 * @returns {() => Promise<boolean>} whether the page is now known to be stale
 */
export function createBuildMarkerCheck({ running, fetchText, onStale }) {
  let stale = false;
  return async function checkBuildMarker() {
    if (stale) {
      onStale();
      return true;
    }
    if (!running) return false;         // a page that predates the marker
    let body = null;
    try {
      body = await fetchText();
    } catch (e) {
      return false;
    }
    if (typeof body !== 'string') return false;
    const found = /uiBuild\s*:\s*["']([^"']*)["']/.exec(body);
    if (!found) return false;           // an older config.js carries no marker
    if (found[1] === running) return false;
    stale = true;
    onStale();
    return true;
  };
}

function showBuildNotice(container) {
  const doc = container.ownerDocument;
  const existing = Array.from(container.children || [])
    .find((c) => c.className === 'rtl-build-notice') || null;
  const notice = existing || doc.createElement('div');
  notice.className = 'rtl-build-notice';
  notice.textContent = BUILD_STALE_TEXT;
  if (!existing) {
    if (typeof container.insertBefore === 'function' && container.firstChild) {
      container.insertBefore(notice, container.firstChild);
    } else {
      container.appendChild(notice);
    }
  }
}

// localStorage can be missing or throw on access; reads degrade to null.
// Writes still throw through, so the Chat session's quota fallback sees them.
function hostStorage(host) {
  let ls = null;
  try { ls = host.localStorage || null; } catch (e) { ls = null; }
  return {
    getItem(key) {
      try { return ls ? ls.getItem(key) : null; } catch (e) { return null; }
    },
    setItem(key, value) { if (ls) ls.setItem(key, value); },
    removeItem(key) { if (ls) ls.removeItem(key); },
  };
}

/**
 * Boot the workbench into `host.document`.
 *
 * @param {{host?: object}} [options]  the window object (default globalThis)
 * @returns {null|{app: object, ready: Promise<void>, statusSummary: object, shell: object, approvalCard: object,
 *          checkBuildMarker: () => Promise<boolean>, dispose(): void}}  null when boot failed before the app existed (the
 *          failure line is on the page)
 */
export function bootWorkbench({ host = globalThis } = {}) {
  const doc = host.document;
  const tabs = doc.getElementById('service-tabs');
  const content = doc.getElementById('service-content');
  const fail = (err) => {
    renderBootError(content || doc.body, err);
    if (host.console && typeof host.console.error === 'function') {
      host.console.error('[Gepetto UI] boot failed:', err);
    }
  };

  const config = host.OS_ORGANISM_CONFIG;      // read ONCE; passed down from here on
  if (!config || typeof config !== 'object') {
    fail(new Error('config.js not loaded'));
    return null;
  }
  if (!tabs || !content) {
    fail(new Error('#service-tabs or #service-content is missing from the page'));
    return null;
  }

  const storage = hostStorage(host);
  // Live: the status summary owns the Access health read (created below).
  let statusSummary = null;
  const platform = createHostPlatform(host, {
    accessStatus: () => (statusSummary ? statusSummary.accessStatus.get() : null),
    // AP-7 (M6): the summary's existing subscription, read lazily (the summary
    // is created below, before any view activates).
    onAccessStatusChange: (fn) => (statusSummary ? statusSummary.accessStatus.subscribe(fn) : () => {}),
  });

  // The shell: one tab and one wrapper per view; only the active one shows.
  const roots = {};
  const tabButtons = {};
  let app = null;
  for (const id of SHELL_VIEW_IDS) {
    const wrapper = doc.createElement('div');
    wrapper.className = 'panel-wrapper';
    wrapper.setAttribute('data-panel-id', id);
    wrapper.style.display = 'none';
    content.appendChild(wrapper);
    roots[id] = wrapper;

    const tab = doc.createElement('button');
    tab.className = 'service-tab';
    tab.setAttribute('type', 'button');
    tab.setAttribute('data-panel-id', id);
    _labelTab(tab, RAIL_TITLES[id], RAIL_CAPTIONS[id]);
    tab.addEventListener('click', () => {
      if (!app) return;
      app.navigation.navigate(id).catch((err) => {
        if (host.console && typeof host.console.error === 'function') {
          host.console.error(`[Gepetto UI] could not open ${id}:`, err);
        }
      });
    });
    tabs.appendChild(tab);
    tabButtons[id] = tab;
  }
  const paintShell = (activeId) => {
    for (const id of SHELL_VIEW_IDS) {
      roots[id].style.display = id === activeId ? '' : 'none';
      tabButtons[id].classList.toggle('active', id === activeId);
    }
    const back = doc.getElementById('back-to-organism');
    if (back) {
      const hidden = !VIEW_IDS.includes(activeId);
      const restoreFocus = hidden && activeId === HOME_VIEW_ID && doc.activeElement === back;
      back.hidden = hidden;
      back.setAttribute('tabindex', hidden ? '-1' : '0');
      // Only the disappearing action's focus moves; unrelated navigation is quiet.
      if (restoreFocus) doc.getElementById('home-logo')?.focus({ preventScroll: true });
    }
  };

  try {
    app = createOsApp({
      root: content,
      config,
      storage,
      clientFactories: createClientFactories(),
      storeFactories: createStoreFactories({ storage, isVisible: platform.isVisible, timers: host }),
      viewFactories: createViewFactories({
        platform,
        loadSpecs: createLoadSpecs(config, platform.now),
        roots,
        observerClient: typeof host.fetch === 'function'
          ? new ObserverClient({ location: host.location, fetch: (url, init) => host.fetch(url, init), now: platform.now,
            setTimeout: platform.setTimeout, clearTimeout: platform.clearTimeout })
          : null,
      }),
      // Read lazily: both run only after createOsApp has returned.
      makeCid: () => app.services.m2Client._generateCorrelationId(),
      canSend: () => isChatReady(app.runtimeStore.getSnapshot()),
      slotId: CHAT_SLOT_ID,
      initialViewId: 'chat',
      onBootError: fail,
    });
  } catch (err) {
    fail(err);
    return null;
  }

  const offShell = app.navigation.subscribe(({ activeId }) => paintShell(activeId));

  // The store: hydrate + poll, started exactly once; stopped on dispose.
  const storeRun = startRuntimeStore(app.runtimeStore);

  // The header status owner, once, after the store started: dots, Access
  // health (30 s) and the pending badge (10 s). It mounts into the existing
  // header; without one it still reads, so Governance gets the Access status.
  // The badge sits inside the Actions trigger (AP-5b), so it gets no click of
  // its own: the Actions popover's "Open Governance" is the route.
  statusSummary = createStatusSummary({
    runtimeStore: app.runtimeStore,
    accessClient: app.services.accessClient,
    platform,
    config,
  });
  statusSummary.mount(typeof doc.querySelector === 'function' ? doc.querySelector('header.global-header') : null);

  // Home has no status consumer; the shell and approval card retain the owner.
  const navigateLogged = (id) => app.navigation.navigate(id).catch((err) => {
    if (host.console && typeof host.console.error === 'function') {
      host.console.error(`[Gepetto UI] could not open ${id}:`, err);
    }
  });
  app.navigation.register(HOME_VIEW_ID, () => createHomeView({ navigate: navigateLogged, config }),
    roots[HOME_VIEW_ID]);

  // The Os shell, once, over that same summary: rail + System / Actions.
  const shell = createShell({
    doc,
    storage,
    statusSummary,
    routerClient: app.services.routerClient,
    platform,
    navigate: (id) => app.navigation.navigate(id).catch((err) => {
      if (host.console && typeof host.console.error === 'function') {
        host.console.error(`[Gepetto UI] could not open ${id}:`, err);
      }
    }),
  });
  shell.mount();

  // The approval card, once, over that same summary and the one AccessClient.
  const approvalCard = createApprovalCard({
    statusSummary,
    accessClient: app.services.accessClient,
    navigate: (id) => app.navigation.navigate(id).catch((err) => {
      if (host.console && typeof host.console.error === 'function') {
        host.console.error(`[Gepetto UI] could not open ${id}:`, err);
      }
    }),
    host: shell.cardHost(),
    doc,
    confirm: platform.confirm,
  });
  approvalCard.mount();

  // Build marker: on the tab becoming visible and on each new profile change.
  const checkBuildMarker = createBuildMarkerCheck({
    running: config.uiBuild ? String(config.uiBuild) : '',
    fetchText: async () => {
      if (typeof host.fetch !== 'function') return null;
      const response = await host.fetch(`config.js?_=${Date.now()}`, { cache: 'no-store' });
      if (!response || !response.ok) return null;
      return await response.text();
    },
    onStale: () => showBuildNotice(content),
  });
  const offVisibility = platform.onVisibilityChange((visible) => {
    if (visible) checkBuildMarker();
  });
  let lastChangeSeq = null;
  const offStore = app.runtimeStore.subscribe(() => {
    const change = app.runtimeStore.getProfileChange();
    if (change && change.seq !== lastChangeSeq) {
      lastChangeSeq = change.seq;
      checkBuildMarker();
    }
  });

  // E25: a new start opens Home; a reload is the app's own mount (initialTarget()).
  const startTarget = sessionStartTarget(host);
  const first = startTarget === HOME_VIEW_ID
    ? app.navigation.navigate(HOME_VIEW_ID).catch((err) => { fail(err); throw err; })
    : app.mount();
  const ready = first.catch(() => { /* onBootError already put the line up */ });

  let disposed = false;
  function dispose() {
    if (disposed) return;
    disposed = true;
    storeRun.stop();
    approvalCard.dispose();
    shell.dispose();
    statusSummary.dispose();
    offVisibility();
    offStore();
    offShell();
    app.dispose();
  }

  return { app, ready, statusSummary, shell, approvalCard, checkBuildMarker, dispose };
}

// A real page boots itself; a test that imports this module does not.
if (typeof window !== 'undefined' && window.document && typeof window.document.getElementById === 'function') {
  bootWorkbench({ host: window });
}
