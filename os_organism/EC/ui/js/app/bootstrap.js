// No DOM, no fetch, no timers, no globals. Pure composition root (concept D1).
//
// One app owns one service set and ONE RuntimeStatusStore; every consumer --
// views, the Chat session -- receives those same instances through explicit
// ports, never by reaching for window.* or constructing its own client. The
// factories are plain composition, not a DI/plugin framework: each is called
// exactly once, here, and a missing required one is a boot-time error rather
// than a silent fallback. Health/badge timers and store polling are not
// started here (app/entry.js starts them); `root` is only passed through to
// views.

import { createNavigationController } from './navigation.js';
import { createChatSession } from '../views/chat/chat-session.js';

class OsAppConfigError extends Error {
  constructor(message) {
    super(message);
    this.name = 'OsAppConfigError';
  }
}

function _require(condition, what) {
  if (!condition) throw new OsAppConfigError(`createOsApp: missing required ${what}`);
}

/**
 * @param {object} options
 * @param {any} options.root                       container handed to views (not touched here)
 * @param {object} [options.config]                passed to every factory
 * @param {{getItem: Function, setItem: Function, removeItem: Function}} options.storage
 * @param {Object<string, (ctx: {config: object}) => object>} options.clientFactories
 *   one entry per service; `m2Client` is required (the Chat session port)
 * @param {{runtimeStatusStore: (ctx: {config: object, services: object}) => object}} options.storeFactories
 * @param {Array<{id: string, create: (ctx: object) => object, root?: any}>} [options.viewFactories]
 *   create(ctx) receives {services, runtimeStore, chatSession, navigate, config, root}
 * @param {() => string} options.makeCid           Chat correlation-id mint
 * @param {string} options.slotId                  Chat client slot
 * @param {() => boolean} [options.canSend]        Chat readiness gate
 * @param {string} [options.initialViewId]         fallback when storage names no view (default: first)
 * @param {(err: Error) => void} [options.onBootError]
 * @returns {{mount(): Promise<void>, dispose(): void, services: object,
 *            runtimeStore: object, navigation: object, chatSession: object}}
 *   mount() navigates to the restored/initial view; it rejects with the
 *   original error after onBootError(err). dispose() is idempotent.
 */
export function createOsApp({
  root, config = {}, storage, clientFactories, storeFactories, viewFactories = [],
  makeCid, slotId, canSend, initialViewId, onBootError,
} = {}) {
  _require(storage && typeof storage.getItem === 'function', 'storage');
  _require(clientFactories && typeof clientFactories === 'object', 'clientFactories');
  _require(typeof clientFactories.m2Client === 'function', 'clientFactories.m2Client');
  _require(storeFactories && typeof storeFactories.runtimeStatusStore === 'function',
    'storeFactories.runtimeStatusStore');
  _require(typeof makeCid === 'function', 'makeCid');
  _require(typeof slotId === 'string' && slotId !== '', 'slotId');
  _require(Array.isArray(viewFactories), 'viewFactories array');
  for (const [name, factory] of Object.entries(clientFactories)) {
    _require(typeof factory === 'function', `clientFactories.${name} function`);
  }
  for (const view of viewFactories) {
    _require(view && typeof view.id === 'string' && typeof view.create === 'function',
      'viewFactories entry {id, create}');
  }

  const services = {};
  for (const [name, factory] of Object.entries(clientFactories)) {
    services[name] = factory({ config });
  }
  Object.freeze(services);

  const runtimeStore = storeFactories.runtimeStatusStore({ config, services });

  const chatSession = createChatSession({
    m2Client: services.m2Client, storage, slotId, makeCid,
    heavyClient: services.heavyClient,
    currentTrial: () => runtimeStore.getSnapshot().trial,
    ...(typeof canSend === 'function' ? { canSend } : {}),
  });

  const navigation = createNavigationController({
    storage,
    initialId: initialViewId != null ? initialViewId : (viewFactories[0] ? viewFactories[0].id : null),
  });
  const navigate = (id) => navigation.navigate(id);
  for (const view of viewFactories) {
    const ctx = { services, runtimeStore, chatSession, navigate, config, root };
    navigation.register(view.id, () => view.create(ctx), view.root !== undefined ? view.root : root);
  }

  let disposed = false;

  async function mount() {
    if (disposed) throw new Error('createOsApp: app disposed');
    if (viewFactories.length === 0) return;
    try {
      const target = navigation.initialTarget();
      if (target == null) throw new OsAppConfigError(`createOsApp: initial view not registered: ${initialViewId}`);
      await navigation.navigate(target);
    } catch (err) {
      if (typeof onBootError === 'function') onBootError(err);
      throw err;
    }
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    // Children are all released even if one throws; the first error surfaces.
    let firstError = null;
    const release = (fn) => { try { fn(); } catch (e) { firstError = firstError || e; } };
    release(() => navigation.dispose());
    release(() => chatSession.dispose());
    const stop = ['dispose', 'stop', 'stopPolling'].find((m) => runtimeStore && typeof runtimeStore[m] === 'function');
    if (stop) release(() => runtimeStore[stop]());
    if (firstError) throw firstError;
  }

  return { mount, dispose, services, runtimeStore, navigation, chatSession };
}
