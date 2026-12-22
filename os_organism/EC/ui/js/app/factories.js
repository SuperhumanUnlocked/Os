// Final composition maps for app/bootstrap.js (BL-185 AP-4c-2, concept D1).
//
// Pure wiring: no DOM work, no fetch at import, no global reads. The caller
// (app/entry.js) passes the host object, the config it read once and the view
// roots. createOsApp calls every factory below exactly once, so there is ONE
// instance per client, all built over the same `config`, and ONE
// RuntimeStatusStore built over those same instances (F185-15). Nothing here
// is put on `window`.

import { OsApiClient } from '../services/api-client.js';
import { RouterClient } from '../services/router-client.js';
import { HeavyClient } from '../services/heavy-client.js';
import { RuntimeClient } from '../services/runtime-client.js';
import { AccessClient } from '../services/access-client.js';
import { M2Client } from '../services/m2-client.js';
import { RuntimeStatusStore } from '../services/runtime-status-store.js';
import { RuntimeControlGating } from '../panels/runtime-control-gating.js';
import { buildCompletionContractView } from '../panels/completion-contract-view.js';
import * as PendingReconcile from '../panels/reconcile-pending.js';
import { createChatView } from '../views/chat/chat-view.js';
import { createGovernanceView } from '../views/governance/governance-view.js';
import { createRuntimeView } from '../views/runtime/runtime-view.js';
import { createGuardsView } from '../views/guards/guards-view.js';

/** The Chat view's client slot ((retired AP-9a) panels/chat-panel.js:30). */
export const CHAT_SLOT_ID = 'internal_2';
/** The store's boot read and its loop ((retired AP-4c-2) main.js:178-180). */
export const STORE_HYDRATE_TIMEOUT_MS = 4000;
export const STORE_POLL_MS = 2000;
/** Fetched as data, relative to the page, cache-busted ((retired AP-9a) runtime-launch-panel.js:476-486). */
export const RUNTIME_SPECS_PATH = 'config/runtime_specs.v0.json';

/** View ids, in tab order. The ids are the retired classic panel ids, so the
 * stored `gepetto.ui.activePanel` value from the old page still restores. */
export const VIEW_IDS = Object.freeze(['chat', 'governance', 'runtime-launch', 'guards']);

/**
 * One factory per client; each receives `{config}` from createOsApp.
 * @returns {Object<string, (ctx: {config: object}) => object>}
 */
export function createClientFactories() {
  return {
    m2Client: ({ config }) => new M2Client({ config }),
    routerClient: ({ config }) => new RouterClient({ config }),
    heavyClient: ({ config }) => new HeavyClient({ config }),
    runtimeClient: ({ config }) => new RuntimeClient({ config }),
    accessClient: ({ config }) => new AccessClient({ config }),
  };
}

/**
 * The store factory. It receives the shared services, so the store builds no
 * client of its own; storage, visibility and timers are the host's.
 *
 * @param {{storage: object, isVisible: () => boolean, timers: object}} host
 */
export function createStoreFactories({ storage, isVisible, timers }) {
  return {
    runtimeStatusStore: ({ config, services }) => new RuntimeStatusStore({
      config,
      runtimeClient: services.runtimeClient,
      heavyClient: services.heavyClient,
      accessClient: services.accessClient,
      storage,
      isVisible,
      timers,
    }),
  };
}

/**
 * Host platform shared by the views: timers, clock, confirm, clipboard,
 * visibility, and the published Access status.
 *
 * @param {object} host  the window object (globalThis in a browser)
 * @param {{accessStatus?: () => ('online'|'offline'|null),
 *          onAccessStatusChange?: (fn: (status: string|null) => void) => () => void}} [extra]
 *   onAccessStatusChange (BL-185 AP-7, M6) lets an offline Governance panel
 *   follow the status summary's Access port; it reads nothing of its own.
 */
export function createHostPlatform(host, { accessStatus, onAccessStatusChange } = {}) {
  const doc = host.document || null;
  return {
    setTimeout: (fn, ms) => host.setTimeout(fn, ms),
    clearTimeout: (id) => host.clearTimeout(id),
    setInterval: (fn, ms) => host.setInterval(fn, ms),
    clearInterval: (id) => host.clearInterval(id),
    now: () => Date.now(),
    confirm: (text) => (typeof host.confirm === 'function' ? host.confirm(text) : false),
    clipboardWrite: (text) => (host.navigator && host.navigator.clipboard
      ? host.navigator.clipboard.writeText(text)
      : Promise.reject(new Error('clipboard unavailable'))),
    isVisible: () => !doc || doc.visibilityState === 'visible',
    onVisibilityChange: (fn) => {
      if (!doc || typeof doc.addEventListener !== 'function') return () => {};
      const handler = () => fn(doc.visibilityState === 'visible');
      doc.addEventListener('visibilitychange', handler);
      return () => doc.removeEventListener('visibilitychange', handler);
    },
    accessStatus: typeof accessStatus === 'function' ? accessStatus : () => null,
    onAccessStatusChange: typeof onAccessStatusChange === 'function' ? onAccessStatusChange : () => () => {},
  };
}

/**
 * Chat readiness from the store snapshot: exactly the state the Chat view
 * derives for its lamp (views/chat/chat-view.js `_deriveStatus`) is READY.
 * An active Heavy lane decides; otherwise an active Ollama daemon is READY.
 */
export function isChatReady(snapshot) {
  if (!snapshot) return false;
  const heavy = snapshot.heavy;
  const heavyActive = heavy && heavy.state && !['STOPPED', 'OFF', 'UNKNOWN'].includes(heavy.state);
  if (snapshot.trial) return snapshot.statusQuality === 'LIVE'
    && snapshot.trial.instance.client_id === CHAT_SLOT_ID;
  if (heavyActive) return heavy.state === 'READY';
  return Boolean(snapshot.ollama && snapshot.ollama.active);
}

/**
 * `loadSpecs` for the Runtime view: the specs file through the api-client base
 * (same origin, page-relative), cache-busted as today. Rejects on a non-2xx;
 * the view turns any failure into its empty-specs fallback.
 *
 * @param {{clientId?: string}} config
 * @param {() => number} now
 */
export function createLoadSpecs(config, now) {
  const client = new OsApiClient('', (config && config.clientId) || 'gepetto_ui');
  return async function loadSpecs() {
    const response = await client.request('GET', `${RUNTIME_SPECS_PATH}?v=${now()}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return await response.json();
  };
}

/**
 * The view entries for createOsApp. Each `create(ctx)` maps the shared
 * ctx ({services, runtimeStore, chatSession, navigate, config}) onto that
 * view's ports. The page Epoptis Observer reads its paired Observer through
 * `observerClient`, which app/entry.js builds over the page's own location and
 * fetch (the Observer is not behind Caddy, so it is no `config` service).
 * Its two actions go to S1 through the shared accessClient.
 *
 * @param {{platform: object, loadSpecs: () => Promise<object>, roots: Object<string, any>,
 *          observerClient?: object}} options
 */
export function createViewFactories({ platform, loadSpecs, roots, observerClient = null }) {
  return [
    {
      id: 'chat',
      root: roots.chat,
      create: (ctx) => createChatView({
        chatSession: ctx.chatSession,
        runtimeStore: ctx.runtimeStore,
        completionContract: buildCompletionContractView,
        navigate: ctx.navigate,
        config: ctx.config,
        platform,
      }),
    },
    {
      id: 'governance',
      root: roots.governance,
      create: (ctx) => createGovernanceView({
        accessClient: ctx.services.accessClient,
        routerClient: ctx.services.routerClient,
        runtimeStore: ctx.runtimeStore,
        pendingReconcile: PendingReconcile,
        navigate: ctx.navigate,
        config: ctx.config,
        platform,
      }),
    },
    {
      id: 'runtime-launch',
      root: roots['runtime-launch'],
      create: (ctx) => createRuntimeView({
        runtimeStore: ctx.runtimeStore,
        heavyClient: ctx.services.heavyClient,
        accessClient: ctx.services.accessClient,
        runtimeClient: ctx.services.runtimeClient,
        controlGating: RuntimeControlGating,
        loadSpecs,
        navigate: ctx.navigate,
        config: ctx.config,
        platform,
      }),
    },
    {
      id: 'guards',
      root: roots.guards,
      create: (ctx) => createGuardsView({ observerClient, accessClient: ctx.services.accessClient, platform }),
    },
  ];
}

/**
 * Start the one store exactly once: hydrate without blocking first paint, and
 * start the poll loop whatever hydrate answered ((retired AP-4c-2) main.js:178-180). A second
 * call for the same store is a no-op. `stop()` stops the loop and prevents a
 * late hydrate from starting it after the app is gone.
 *
 * @returns {{started: boolean, stop(): void}}
 */
const startedStores = new WeakSet();
export function startRuntimeStore(store, {
  hydrateTimeoutMs = STORE_HYDRATE_TIMEOUT_MS, pollMs = STORE_POLL_MS,
} = {}) {
  if (startedStores.has(store)) return { started: false, stop() {} };
  startedStores.add(store);
  let stopped = false;
  Promise.resolve()
    .then(() => store.hydrate({ timeoutMs: hydrateTimeoutMs }))
    .catch(() => { /* hydrate is soft-guarded; the loop starts regardless */ })
    .then(() => { if (!stopped) store.startPolling(pollMs); });
  return {
    started: true,
    stop() {
      stopped = true;
      store.stopPolling();
    },
  };
}
