// No DOM, no fetch, no framework, no timers. Pure navigation/lifecycle owner
// for the view port; the caller injects storage and passes plain roots.
//
// Navigation only moves view lifecycle (mount once, activate, deactivate,
// dispose) and knows nothing of M2 execute, Access approve/reject or Router
// Start/Stop/Deploy: a command a view started keeps running when the view is
// switched away and is never cancelled or replayed by navigating back. Work a
// view begins inside activate() must check ctx.isCurrent() after each await
// before touching listeners or paint, because a later navigate() can
// supersede it while it is still pending.

// Same key and string value as the retired ServiceHub.switchToPanel
// ((retired AP-4c-2) service-hub.js), so a choice stored by the old page
// still restores.
export const ACTIVE_VIEW_STORAGE_KEY = 'gepetto.ui.activePanel';

/**
 * View port. mount(root, ctx) once on first navigate; activate({isCurrent})
 * may be async and must be idempotent; deactivate() releases only the view's
 * own listeners/timers/focus; dispose() is final.
 *
 * @typedef {object} View
 * @property {(root: any, ctx: {id: string}) => (void|Promise<void>)} [mount]
 * @property {(ctx: {isCurrent: () => boolean}) => (void|Promise<void>)} activate
 * @property {() => void} [deactivate]
 * @property {() => void} [dispose]
 */

/**
 * @param {object} [options]
 * @param {Array<{id: string, view: View|(() => View), root?: any}>} [options.views]
 * @param {{getItem(key: string): (string|null), setItem(key: string, value: string): void}} [options.storage]
 *   best-effort persistence of the active id; failures are ignored
 * @param {string} [options.initialId] fallback when storage holds no registered id
 * @returns {{
 *   register(id: string, viewOrFactory: View|(() => View), root?: any): void,
 *   navigate(id: string): Promise<void>,
 *   getActiveId(): (string|null),
 *   initialTarget(): (string|null),
 *   subscribe(listener: (event: {activeId: string, previousId: (string|null)}) => void): () => void,
 *   dispose(): void,
 * }}
 *   navigate(active id) is a no-op. navigate(other) deactivates the current
 *   view, switches, then awaits the next view's activate; a rejected activate
 *   rejects navigate but the switch stands.
 */
export function createNavigationController({ views = [], storage = null, initialId = null } = {}) {
  const entries = new Map();
  const listeners = new Set();
  let activeId = null;
  let generation = 0;
  // The activation deactivate() is owed to: set when activate() is called,
  // cleared when deactivate() is called, so each activation is closed once.
  let openActivation = null;
  let disposed = false;

  function register(id, viewOrFactory, root) {
    if (disposed) throw new Error('navigation controller disposed');
    if (entries.has(id)) throw new Error(`view already registered: ${id}`);
    entries.set(id, { source: viewOrFactory, root, view: null, mounted: false });
  }

  function _resolveView(entry) {
    if (!entry.view) {
      entry.view = typeof entry.source === 'function' ? entry.source() : entry.source;
    }
    return entry.view;
  }

  function _persist(id) {
    if (!storage) return;
    try { storage.setItem(ACTIVE_VIEW_STORAGE_KEY, id); } catch (e) { /* best effort */ }
  }

  function _closeOpenActivation() {
    const open = openActivation;
    openActivation = null;
    if (open && typeof open.view.deactivate === 'function') open.view.deactivate();
  }

  async function navigate(id) {
    if (disposed) throw new Error('navigation controller disposed');
    const entry = entries.get(id);
    if (!entry) throw new Error(`view not registered: ${id}`);
    if (id === activeId) return;

    // Side-effect errors (deactivate, listeners) must not leave the switch
    // half-done; they surface through this navigate's rejection instead.
    let sideError = null;
    const previousId = activeId;
    try { _closeOpenActivation(); } catch (e) { sideError = e; }

    activeId = id;
    const gen = ++generation;
    _persist(id);
    for (const listener of Array.from(listeners)) {
      try { listener({ activeId: id, previousId }); } catch (e) { sideError = sideError || e; }
    }
    const isCurrent = () => !disposed && activeId === id && generation === gen;

    const view = _resolveView(entry);
    if (!entry.mounted) {
      entry.mounted = true;
      // Await only a thenable so a synchronous mount activates in this turn.
      const mounting = typeof view.mount === 'function' ? view.mount(entry.root, { id }) : null;
      if (mounting && typeof mounting.then === 'function') await mounting;
    }
    if (isCurrent()) {
      openActivation = { view, gen };
      await view.activate({ isCurrent });
    }
    if (sideError) throw sideError;
  }

  function initialTarget() {
    let stored = null;
    if (storage) {
      try { stored = storage.getItem(ACTIVE_VIEW_STORAGE_KEY); } catch (e) { stored = null; }
    }
    if (stored != null && entries.has(stored)) return stored;
    return initialId != null && entries.has(initialId) ? initialId : null;
  }

  function subscribe(listener) {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  }

  function dispose() {
    if (disposed) return;
    disposed = true;
    // Every mounted view is disposed even if an earlier one throws.
    let firstError = null;
    try { _closeOpenActivation(); } catch (e) { firstError = e; }
    for (const entry of entries.values()) {
      if (!entry.mounted || !entry.view || typeof entry.view.dispose !== 'function') continue;
      try { entry.view.dispose(); } catch (e) { firstError = firstError || e; }
    }
    listeners.clear();
    if (firstError) throw firstError;
  }

  views.forEach(({ id, view, root }) => register(id, view, root));

  return {
    register,
    navigate,
    getActiveId: () => activeId,
    initialTarget,
    subscribe,
    dispose,
  };
}
