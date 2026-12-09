// ESM. The Os page's read client for its paired Epoptis Observer.
//
// The Observer is not behind Caddy: it listens on its own loopback port, the
// page's port + OBSERVER_PORT_OFFSET (the port contract of
// os_organism/Epoptis/observer/src/port_contract.rs; a node test holds the two
// equal). It answers exactly one browser origin, `http://127.0.0.1:<page
// port>`, so the base is always built on the literal 127.0.0.1, never on
// `location.hostname`: a page opened as `localhost` would send a foreign
// Origin and be refused, and this client says so instead of asking.
//
// Rules (Observer FACT_SHEET, "Serving"): GET only; request headers at most
// content-type, x-client-id and x-epoptis-nonce (this client sends only the
// nonce, on /health); the cache buster is `_`; no credentials. Reads are not
// authenticated: a page accepts an Observer only when /health echoes the
// fresh nonce it sent and names this page's origin as its paired origin.
//
// No DOM, no timers of its own beyond the per-request timeout, no globals:
// fetch, the page location, the clock and the nonce source are ports.

/** Observer port = Os (page) port + this offset (port_contract.rs `OS_PORT_OFFSET`). */
export const OBSERVER_PORT_OFFSET = 820;
/** The one host the Observer serves and the page must be opened on. */
export const OBSERVER_HOST = '127.0.0.1';
/** One request's longest wait before it counts as "no answer". */
export const OBSERVER_TIMEOUT_MS = 4000;

/** Liveness states (the view words them). */
export const LIVENESS = Object.freeze({
  UNKNOWN: 'UNKNOWN',          // before the first answer
  READY: 'READY',
  PAUSED: 'PAUSED',
  NOT_LOADED: 'NOT_LOADED',
  UNAVAILABLE: 'UNAVAILABLE',
});

/** Why the Observer is UNAVAILABLE. */
export const CAUSES = Object.freeze({
  NO_ANSWER: 'no_answer',          // nothing answered (stopped, port closed, timeout)
  WRONG_PAIRING: 'wrong_pairing',  // an answer, but not this page's Observer
  LOCALHOST: 'localhost',          // the page was opened on another host name
  NO_PORT: 'no_port',              // the page has no usable port
  BAD_ANSWER: 'bad_answer',        // an answer that is not the /health document
});

/**
 * The Observer base URL for a page location, or why there is none.
 *
 * @param {{hostname?: string, port?: string, protocol?: string}} location
 * @returns {{base: (string|null), cause: (string|null)}}
 */
export function observerBase(location) {
  const loc = location || {};
  if (loc.hostname !== OBSERVER_HOST) return { base: null, cause: CAUSES.LOCALHOST };
  const port = Number(loc.port);
  if (!Number.isInteger(port) || port <= 0 || port + OBSERVER_PORT_OFFSET > 65535) {
    return { base: null, cause: CAUSES.NO_PORT };
  }
  return { base: `http://${OBSERVER_HOST}:${port + OBSERVER_PORT_OFFSET}`, cause: null };
}

/**
 * The liveness verdict of one /health exchange. Pure.
 *
 * @param {{error?: any, status?: number, body?: any, nonce: string, pageOrigin: string}} exchange
 * @returns {{state: string, cause: (string|null)}}
 */
export function classifyHealth({ error, status, body, nonce, pageOrigin }) {
  const unavailable = (cause) => ({ state: LIVENESS.UNAVAILABLE, cause });
  if (error) return unavailable(CAUSES.NO_ANSWER);
  // 403 (origin) and 421 (host) are the Observer refusing this page: a pairing fault.
  if (status === 403 || status === 421) return unavailable(CAUSES.WRONG_PAIRING);
  if (status !== 200 || !body || typeof body !== 'object') return unavailable(CAUSES.BAD_ANSWER);
  if (body.nonce !== nonce || body.origin !== pageOrigin) return unavailable(CAUSES.WRONG_PAIRING);
  switch (body.readiness) {
    case 'READY': return { state: LIVENESS.READY, cause: null };
    case 'PAUSED': return { state: LIVENESS.PAUSED, cause: null };
    case 'NOT_LOADED': return { state: LIVENESS.NOT_LOADED, cause: null };
    default: return unavailable(CAUSES.BAD_ANSWER);
  }
}

/** A fresh nonce within the Observer's charset (A-Z a-z 0-9 - _, <= 64). */
export function makeNonce(random = Math.random) {
  let text = '';
  const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
  for (let i = 0; i < 24; i += 1) text += chars[Math.floor(random() * chars.length) % chars.length];
  return `os-${text}`;
}

export class ObserverClient {
  /**
   * @param {{location: {hostname?: string, port?: string, origin?: string},
   *          fetch: (url: string, init: object) => Promise<any>,
   *          now?: () => number, nonce?: () => string, timeoutMs?: number,
   *          setTimeout?: Function, clearTimeout?: Function}} ports
   */
  constructor({ location, fetch, now = () => Date.now(), nonce = () => makeNonce(),
    timeoutMs = OBSERVER_TIMEOUT_MS, setTimeout: setT = globalThis.setTimeout,
    clearTimeout: clearT = globalThis.clearTimeout } = {}) {
    if (typeof fetch !== 'function') throw new TypeError('ObserverClient: fetch required');
    this._location = location || {};
    this._fetch = fetch;
    this._now = now;
    this._nonce = nonce;
    this._timeoutMs = timeoutMs;
    this._setTimeout = setT;
    this._clearTimeout = clearT;
    const { base, cause } = observerBase(this._location);
    this.base = base;
    this.baseCause = cause;
  }

  /** The page origin the Observer must name (`http://127.0.0.1:<port>`). */
  get pageOrigin() {
    return this._location.origin || '';
  }

  // One GET; resolves {status, body} or rejects (network, timeout).
  async _get(path, query = {}, headers = {}) {
    const params = Object.entries(query)
      .filter(([, value]) => value !== undefined && value !== null && value !== '')
      .map(([name, value]) => `${name}=${value}`);
    params.push(`_=${this._now()}`);
    const url = `${this.base}${path}?${params.join('&')}`;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = controller ? this._setTimeout(() => controller.abort(), this._timeoutMs) : null;
    try {
      const response = await this._fetch(url, {
        method: 'GET',
        headers,
        cache: 'no-store',
        credentials: 'omit',
        mode: 'cors',
        signal: controller ? controller.signal : undefined,
      });
      let body = null;
      try { body = await response.json(); } catch (e) { body = null; }
      return { status: response.status, body };
    } finally {
      if (timer !== null) this._clearTimeout(timer);
    }
  }

  /**
   * The handshake: GET /health with a fresh nonce. Never throws.
   *
   * @returns {Promise<{state: string, cause: (string|null), health: (object|null), checkedAt: number}>}
   */
  async health() {
    const checkedAt = this._now();
    if (!this.base) return { state: LIVENESS.UNAVAILABLE, cause: this.baseCause, health: null, checkedAt };
    const nonce = this._nonce();
    let exchange;
    try {
      exchange = await this._get('/health', {}, { 'X-Epoptis-Nonce': nonce });
    } catch (error) {
      exchange = { error: error || new Error('no answer') };
    }
    const verdict = classifyHealth({ ...exchange, nonce, pageOrigin: this.pageOrigin });
    const accepted = verdict.state !== LIVENESS.UNAVAILABLE;
    return { ...verdict, health: accepted ? exchange.body : null, checkedAt };
  }

  // A read route: the body on 200, else a rejection with `.status`.
  async _read(path, query) {
    if (!this.base) throw Object.assign(new Error(this.baseCause), { status: 0 });
    const { status, body } = await this._get(path, query);
    if (status !== 200 || !body || typeof body !== 'object') {
      throw Object.assign(new Error(`HTTP ${status}`), { status });
    }
    return body;
  }

  /** GET /current (optionally filtered by guard / physical_id). */
  current(filters = {}) { return this._read('/current', { guard: filters.guard, physical_id: filters.physical_id }); }

  /** GET /batch. */
  batch() { return this._read('/batch', {}); }

  /** GET /schedule (optionally filtered by guard / physical_id). */
  schedule(filters = {}) { return this._read('/schedule', { guard: filters.guard, physical_id: filters.physical_id }); }

  /**
   * GET /databases (BL-194 B1-7): the own database subject beside the ones the
   * Observer relays from the other instances. An older Observer answers 404
   * (a rejection with `.status` 404).
   */
  databases() { return this._read('/databases', {}); }
}
