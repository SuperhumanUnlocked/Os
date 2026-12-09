// The Epoptis Observer page's read loop. No DOM, no globals: the Observer
// client, the timers, the clock and the page visibility are ports.
//
// One chain of timeouts (never two): every tick runs the /health handshake;
// an accepted Observer is then read on /batch; /current when the generation
// or the Observer process (start_id) changed; /schedule when either changed
// or SCHEDULE_REFRESH_MS passed (the Observer serves no schedule version, so
// a schedule set elsewhere shows within that time). The next tick comes after
// HEALTH_BUSY_MS while a batch is active, queued or waiting, else after
// HEALTH_IDLE_MS. Nothing runs while the page is hidden: a tick that finds it
// hidden stops, and becoming visible ticks at once. stop() ends the chain and
// drops any answer still in flight.
//
// /databases (BL-194 B1-7) is read on every accepted tick after /schedule,
// when the client offers it: one more GET per tick on the same chain, the own
// Observer only (it relays the other environments itself). An Observer that
// answers 404 does not serve it: it is not asked again until another Observer
// process (start_id) answers.
//
// Two hooks for the view's actions: hurry() after a QUEUED or
// RECOVERED answer moves the next tick to HEALTH_BUSY_MS at once (the
// Observer's /health then decides again); refreshSchedule() after SCHEDULED
// reads /schedule on a tick that comes at once.

import { LIVENESS } from '../../services/observer-client.js';

export const HEALTH_IDLE_MS = 5000;
export const HEALTH_BUSY_MS = 2000;
export const SCHEDULE_REFRESH_MS = 60000;

/** The empty read state (liveness UNKNOWN: no answer yet). */
export function initialState() {
  return {
    liveness: { state: LIVENESS.UNKNOWN, cause: null, checkedAt: null },
    health: null,
    current: null,
    batch: null,
    schedule: null,
    databases: null,
    errors: { current: null, batch: null, schedule: null, databases: null },
  };
}

function isBusy(health) {
  const c = health && health.collector;
  return Boolean(c && (c.active || c.queued > 0 || c.waiting > 0));
}

/**
 * @param {{client: object, platform: {setTimeout: Function, clearTimeout: Function,
 *          now: () => number, isVisible: () => boolean,
 *          onVisibilityChange: (fn: (visible: boolean) => void) => () => void},
 *          onUpdate: (state: object) => void}} ports
 */
export function createGuardsPoller({ client, platform, onUpdate }) {
  const p = platform;
  let state = initialState();
  let running = false;
  let timer = null;
  let ticking = false;
  let epoch = 0;                    // bumps on stop(): answers of an older epoch are dropped
  let offVisibility = null;
  let seen = { startId: null, generation: undefined, scheduleAt: null, noDatabases: false };
  let again = null;                 // a hook's delay for the next tick, asked during a tick
  let scheduleWanted = false;       // refreshSchedule(): the next tick reads /schedule

  function _schedule(ms) {
    if (!running) return;
    if (timer !== null) p.clearTimeout(timer);
    timer = p.setTimeout(() => { timer = null; tick(); }, ms);
  }

  function _publish() {
    if (typeof onUpdate === 'function') onUpdate(state);
  }

  async function _read(name, fn, mine) {
    try {
      const body = await fn();
      if (!mine()) return false;
      state = { ...state, [name]: body, errors: { ...state.errors, [name]: null } };
    } catch (error) {
      if (!mine()) return false;
      state = { ...state, errors: { ...state.errors, [name]: error || new Error('read failed') } };
    }
    return true;
  }

  async function tick() {
    if (!running || ticking) return;
    if (!p.isVisible()) return;     // hidden: the visibility port restarts the chain
    ticking = true;
    const mine = ((at) => () => running && epoch === at)(epoch);
    try {
      const verdict = await client.health();
      if (!mine()) return;
      const accepted = verdict.state !== LIVENESS.UNAVAILABLE;
      const health = accepted ? verdict.health : null;
      const startId = health ? health.start_id : null;
      if (startId !== seen.startId) {
        // Another Observer process (or none): nothing read from the last one stays.
        state = { ...initialState(), liveness: state.liveness };
        seen = { startId, generation: undefined, scheduleAt: null, noDatabases: false };
      }
      state = {
        ...state,
        liveness: { state: verdict.state, cause: verdict.cause, checkedAt: verdict.checkedAt },
        health,
      };
      if (accepted) {
        if (!await _read('batch', () => client.batch(), mine)) return;
        const generation = health.generation;
        const changed = generation !== seen.generation;
        if (changed) {
          if (!await _read('current', () => client.current(), mine)) return;
          if (!state.errors.current) seen.generation = generation;
        }
        const now = p.now();
        if (changed || scheduleWanted || seen.scheduleAt === null || now - seen.scheduleAt >= SCHEDULE_REFRESH_MS) {
          scheduleWanted = false;
          if (!await _read('schedule', () => client.schedule(), mine)) return;
          if (!state.errors.schedule) seen.scheduleAt = now;
        }
        if (typeof client.databases === 'function' && !seen.noDatabases) {
          if (!await _read('databases', () => client.databases(), mine)) return;
          if (state.errors.databases && state.errors.databases.status === 404) seen.noDatabases = true;
        }
      }
      _publish();
      _schedule(isBusy(health) ? HEALTH_BUSY_MS : HEALTH_IDLE_MS);
    } finally {
      ticking = false;
    }
    if (again !== null && mine()) {
      const ms = again;
      again = null;
      _schedule(ms);
    }
  }

  // The next tick after `ms`, now or (during a tick) when it ends.
  function _soon(ms) {
    if (!running) return;
    if (ticking) { again = again === null ? ms : Math.min(again, ms); return; }
    _schedule(ms);
  }

  function hurry() {
    _soon(HEALTH_BUSY_MS);
  }

  function refreshSchedule() {
    scheduleWanted = true;
    _soon(0);
  }

  function start() {
    if (running) return;
    running = true;
    offVisibility = p.onVisibilityChange((visible) => {
      if (!running || !visible) return;
      if (timer !== null) { p.clearTimeout(timer); timer = null; }
      tick();
    });
    tick();
  }

  function stop() {
    running = false;
    epoch += 1;
    again = null;
    if (timer !== null) p.clearTimeout(timer);
    timer = null;
    if (offVisibility) offVisibility();
    offVisibility = null;
  }

  return { start, stop, tick, hurry, refreshSchedule, getState: () => state, isRunning: () => running };
}
