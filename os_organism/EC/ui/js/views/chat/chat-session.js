// No DOM, no fetch, no framework, no timers. Pure Chat command/result owner for
// one client slot; the caller injects the M2 port, storage and clock.
//
// Lifetime (concept D2/D3): this owner belongs to the application, not to a
// view. It has no mount/activate/deactivate: navigation deactivates views,
// never operations. A view only subscribes and reads the snapshot, so leaving
// and re-entering Chat re-reads state and never re-executes. An execute in
// flight is never cancelled -- not by navigation, New Chat or dispose() -- and
// its result is reconciled whenever it settles. Reload recovery goes through
// getExecuteResult only; a correlation id is executed at most once, ever.
//
// Storage is the retired ChatPanel's contract ((retired AP-9a) chat-panel.js): `gepetto.chat.unified` =
// {messages, timestamp} capped at 200 (quota fallback: last 50) and
// `gepetto.chat.pending` = {[slot]: {correlation_id, ts}}, other slots kept.
//
// Arrivals (F185-16): storage keeps plain text only, but a view renders a
// settled result from the FULL result object (worker bubble, budget notice,
// partial output, telemetry). Each settled result is therefore also queued,
// in memory only, as an arrival the view renders once and acknowledges. A
// reload has no arrivals and renders the stored text, exactly as today.

import { chatFailure, toChatEntries } from './chat-result.js';

export const CHAT_STORAGE_KEY = 'gepetto.chat.unified';
export const CHAT_PENDING_KEY = 'gepetto.chat.pending';
export const CHAT_MAX_MESSAGES = 200;
export const CHAT_QUOTA_FALLBACK = 50;
// The local recovery guard says nothing about retention on the server.
export const CHAT_PENDING_MAX_AGE_MS = 5 * 60 * 1000;
// (retired AP-9a) panels/chat-view.js truncateHistory: history sent with /execute.
const HISTORY_MAX_MESSAGES = 50;
const HISTORY_MAX_CHARS = 100000;
const NOTICE_LIMIT = 50;
export const CHAT_ARRIVALS_LIMIT = 20;

/**
 * @param {object} options
 * @param {{execute: Function, getExecuteResult: Function}} options.m2Client
 *   M2Client port: execute(message, modelId, {runtime, maxTokens, messages,
 *   correlationId, clientSlot}) and getExecuteResult(correlationId, clientSlot)
 * @param {object} [options.heavyClient] private Trial transport
 * @param {Function} [options.currentTrial] verified target for this readiness episode
 * @param {{getItem: Function, setItem: Function, removeItem: Function}} options.storage
 * @param {string} options.slotId          bound client slot (result-store key half)
 * @param {() => string} options.makeCid   mints the body correlation id
 * @param {() => boolean} [options.canSend] runtime readiness gate
 * @param {Function} [options.toEntries]   result -> entries rule (chat-result.js)
 * @param {() => number} [options.now]     epoch ms clock
 * @returns {{
 *   getSnapshot(): object,
 *   subscribe(listener: (snapshot: object) => void): () => void,
 *   beginSend(command: {message: string, modelId: string, runtime: string, maxTokens?: number, trial?: object}): Promise<string>,
 *   reconcileResult(input: {correlationId: string, result: object, kind?: string,
 *                           rehydrated?: boolean, createdAt?: number}): string,
 *   resumePending(): Promise<string>,
 *   acknowledgeArrival(correlationId: string): void,
 *   clearChat(): void,
 *   dispose(): void,
 * }}
 *   Snapshot: {slotId, messages, pending, status, reason, notices, error, arrivals}.
 *   status: idle | sending | awaiting | blocked | retry_recoverable | unknown.
 *   arrivals: [{correlationId, createdAt, source: 'live'|'recovered', result, entries}],
 *   oldest first, at most CHAT_ARRIVALS_LIMIT, never persisted. createdAt is
 *   epoch ms: the server's created_at when the recovery read carried one, else
 *   the local settle time. acknowledgeArrival removes one without emitting (it
 *   is the consumer's own bookkeeping, called from inside its listener).
 */
export function createChatSession({
  m2Client, storage, slotId, makeCid, heavyClient, currentTrial = () => null,
  canSend = () => true, toEntries = toChatEntries, now = () => Date.now(),
}) {
  const listeners = new Set();
  const executedCids = new Set();
  // Trial has no M2 capture row. Keep its in-flight key in memory only.
  let trialPending = null;
  let diagnosed = null;
  let volatile = false;
  let messages = _loadMessages();
  let status = _readPending() ? 'awaiting' : 'idle';
  let reason = null;
  let error = null;
  let notices = [];
  let arrivals = [];
  let resumeFailures = 0;
  let resuming = null;

  // --- storage (the retired ChatPanel contract) ----------------------------

  function _sanitize(m) {
    const out = { role: String(m.role), content: String(m.content) };
    if (m.correlation_id) out.correlation_id = String(m.correlation_id);
    if (m.kind) out.kind = String(m.kind);
    return out;
  }

  function _loadMessages() {
    try {
      const raw = storage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return [];
      const data = JSON.parse(raw);
      return (data.messages || [])
        .filter((m) => m && m.role && m.content)
        .map(_sanitize)
        .slice(-CHAT_MAX_MESSAGES);
    } catch (e) {
      try { storage.removeItem(CHAT_STORAGE_KEY); } catch (e2) { /* best effort */ }
      return [];
    }
  }

  function _writeMessages() {
    storage.setItem(CHAT_STORAGE_KEY, JSON.stringify({ messages, timestamp: now() }));
  }

  function _saveMessages() {
    if (volatile) return;
    if (messages.length > CHAT_MAX_MESSAGES) messages = messages.slice(-CHAT_MAX_MESSAGES);
    try {
      _writeMessages();
    } catch (e) {
      if (!e || e.name !== 'QuotaExceededError') return;
      messages = messages.slice(-CHAT_QUOTA_FALLBACK);
      try {
        _writeMessages();
      } catch (e2) {
        try { storage.removeItem(CHAT_STORAGE_KEY); } catch (e3) { /* best effort */ }
      }
    }
  }

  function _readPendingMap() {
    try {
      return JSON.parse(storage.getItem(CHAT_PENDING_KEY)) || {};
    } catch (e) {
      return {};
    }
  }

  function _writePendingMap(map) {
    try { storage.setItem(CHAT_PENDING_KEY, JSON.stringify(map)); } catch (e) { /* best effort */ }
  }

  function _readPending() {
    if (trialPending) return trialPending;
    const entry = _readPendingMap()[slotId];
    return entry && entry.correlation_id ? entry : null;
  }

  function _setPending(correlationId, ts, extended) {
    const map = _readPendingMap();
    map[slotId] = { correlation_id: String(correlationId), ts, ...(extended ? { extended: true } : {}) };
    _writePendingMap(map);
  }

  // Clears this slot's entry only when it still names one of `cids`, so a
  // stale settle can never drop a newer send's recovery key.
  function _clearPending(...cids) {
    if (trialPending && cids.includes(trialPending.correlation_id)) {
      trialPending = null;
      return;
    }
    const map = _readPendingMap();
    const entry = map[slotId];
    if (!entry || !cids.includes(entry.correlation_id)) return;
    delete map[slotId];
    _writePendingMap(map);
  }

  // --- snapshot ------------------------------------------------------------

  function getSnapshot() {
    const pending = _readPending();
    return {
      slotId,
      messages: messages.map((m) => Object.assign({}, m)),
      pending: pending ? { correlation_id: pending.correlation_id, ts: pending.ts } : null,
      status,
      reason,
      notices: notices.slice(),
      error,
      arrivals: arrivals.map((a) => Object.assign({}, a, { entries: a.entries.slice() })),
    };
  }

  function _emit() {
    const snapshot = getSnapshot();
    Array.from(listeners).forEach((listener) => listener(snapshot));
  }

  function _notice(text) {
    notices = notices.concat([text]).slice(-NOTICE_LIMIT);
  }

  function _set(nextStatus, nextReason, nextError) {
    status = nextStatus;
    reason = nextReason || null;
    error = nextError || null;
  }

  function subscribe(listener) {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  }

  // --- commands ------------------------------------------------------------

  function _history(extended) {
    let history = messages
      .map((m) => Object.freeze({ role: String(m.role), content: String(m.content) }));
    if (extended) return history;
    history = history.slice(-HISTORY_MAX_MESSAGES);
    let total = history.reduce((sum, m) => sum + m.content.length, 0);
    while (total > HISTORY_MAX_CHARS && history.length > 1) {
      total -= history[0].content.length;
      history.shift();
    }
    return history;
  }

  function _block(why) {
    _set('blocked', why);
    _emit();
    return Promise.resolve('blocked');
  }

  async function sendTrial(target, maxTokens, history) {
    const { instance, model } = target;
    if (currentTrial() !== target) throw new Error('Trial changed');
    const body = {
      instance, model, messages: history, max_tokens: maxTokens ?? null,
    };
    if (new TextEncoder().encode(JSON.stringify(body)).length > 4194304) throw new Error('Trial exceeds 4 MiB');
    const answer = await heavyClient.trial('chat', body);
    if (currentTrial() !== target || answer?.model !== model || typeof answer.content !== 'string'
        || !Object.keys(instance).every(k => answer.instance?.[k] === instance[k])) {
      throw new Error('Unverified Trial reply');
    }
    return { model, content: answer.content };
  }

  function beginSend(command) {
    const draft = command && typeof command.message === 'string' ? command.message : '';
    const text = command?.extended || (command?.trial && draft.length > 32768) ? draft : draft.trim();
    if (!text.trim()) return _block('empty');
    if (_readPending()) return _block('pending');
    const trial = command.trial || null;
    if (!canSend() || (currentTrial() || null) !== trial) return _block('not_ready');
    if (trial && (trial.instance.client_id !== slotId || command.modelId !== trial.model
        || trial.runtime !== command.runtime || !heavyClient?.trial)) return _block('not_ready');
    if (!command.modelId) return _block('no_model');
    const correlationId = makeCid();
    if (!correlationId || executedCids.has(correlationId)) return _block('duplicate_cid');

    const extended = (trial || command.extended) && (command.extended || text.length > 32768
      || messages.some(m => m.content.length > 32768)
      || messages.reduce((n, m) => n + m.content.length, text.length) > HISTORY_MAX_CHARS);
    if (extended && messages.length >= HISTORY_MAX_MESSAGES) return _block('history_limit');
    messages.push({ role: 'user', content: String(text) });
    const history = Object.freeze(_history(extended));
    if (extended && !volatile) {
      volatile = true;
      try { storage.removeItem(CHAT_STORAGE_KEY); } catch { /* storage unavailable */ }
    }
    _saveMessages();
    // Only productive requests have a durable result to recover.
    if (trial) trialPending = { correlation_id: correlationId, ts: now() };
    else _setPending(correlationId, now(), extended);
    executedCids.add(correlationId);
    _set('sending');
    _emit();

    let request;
    try {
      request = trial ? sendTrial(trial, command.maxTokens, history) : m2Client.execute(text, command.modelId, {
        runtime: command.runtime,
        maxTokens: command.maxTokens,
        messages: history,
        ...(extended ? { extended: true } : {}),
        correlationId,
        clientSlot: slotId,
      });
    } catch (e) {
      request = Promise.reject(e);
    }
    return Promise.resolve(request).then(
      (result) => reconcileResult({ correlationId, result }),
      (e) => {
        if (trial) return reconcileResult({ correlationId, result: { error: 'trial_unverified' } });
        if (extended && e?.code) {
          return reconcileResult({ correlationId, result: { error: e.code } });
        }
        // M2 may still capture a late answer. Do not print its failure twice.
        const text = chatFailure(e?.code, e?.status);
        _notice(text);
        diagnosed = correlationId;
        _set('retry_recoverable', null, {
          message: e?.status === 503 ? 'M2 service unavailable' : text, status: e?.status,
        });
        _emit();
        return 'retry_recoverable';
      },
    );
  }

  function _arrive(correlationId, result, entries, source, createdAt) {
    arrivals = arrivals
      .concat([{ correlationId: String(correlationId), createdAt, source, result, entries }])
      .slice(-CHAT_ARRIVALS_LIMIT);
  }

  function acknowledgeArrival(correlationId) {
    arrivals = arrivals.filter((a) => a.correlationId !== String(correlationId));
  }

  function reconcileResult({ correlationId, result, kind = null, rehydrated = false, createdAt = null }) {
    const r = result && typeof result === 'object' ? result : {};
    const key = r.correlation_id || correlationId;
    if (key && messages.some((m) => m.correlation_id === key)) {
      _clearPending(correlationId, key);
      _set('idle');
      _emit();
      return 'duplicate';
    }
    let persisted = false;
    const entries = toEntries(r, { correlationId: key, kind, rehydrated });
    entries.forEach((entry) => {
      if (entry.type === 'message') {
        messages.push(_sanitize(entry.message));
        persisted = true;
      } else if (entry.type === 'system') {
        if (!r.error || diagnosed !== correlationId) _notice(entry.text);
      }
    });
    if (diagnosed === correlationId) diagnosed = null;
    if (persisted) _saveMessages();
    _arrive(key || correlationId, r, entries, rehydrated ? 'recovered' : 'live',
      typeof createdAt === 'number' && Number.isFinite(createdAt) ? createdAt : now());
    _clearPending(correlationId, key);
    _set('idle');
    _emit();
    return persisted ? 'completed' : 'error_result';
  }

  // (retired AP-9a) panels/chat-view.js _parseCreatedAtMs: the store writes an aware UTC offset; a
  // naive form is read as UTC. Absent/unparseable -> null (caller uses now).
  function _parseCreatedAtMs(iso) {
    if (!iso || typeof iso !== 'string') return null;
    const hasTz = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso);
    const ms = Date.parse(hasTz ? iso : iso + 'Z');
    return Number.isNaN(ms) ? null : ms;
  }

  function _resolveUnknown(resolution, text) {
    const pending = _readPending();
    if (pending) _clearPending(pending.correlation_id);
    resumeFailures = 0;
    if (diagnosed !== pending?.correlation_id) _notice(text);
    diagnosed = null;
    _set('unknown', resolution);
    _emit();
    return resolution;
  }

  async function _resume() {
    if (trialPending) return 'pending';
    const pending = _readPending();
    if (!pending) return 'none';
    const cid = pending.correlation_id;
    if (now() - (pending.ts || 0) > (pending.extended ? 1860000 : CHAT_PENDING_MAX_AGE_MS)) {
      if (pending.extended) return _resolveUnknown('expired', 'Long chat recovery expired. Result status unknown.');
      return _resolveUnknown('expired', '⏱️ Local recovery stopped after 5 minutes. Result status unknown.');
    }
    let dto;
    try {
      dto = await m2Client.getExecuteResult(cid, slotId);
    } catch (e) {
      // One failed read is retried by the caller's next resume; a second in a
      // row resolves the entry, as the live rehydrate does.
      resumeFailures += 1;
      if (resumeFailures < 2) {
        _set('awaiting', 'read_failed', { message: e && e.message, status: e && e.status });
        _emit();
        return 'retry';
      }
      return _resolveUnknown('unknown', '⚠️ Result unavailable or expired');
    }
    resumeFailures = 0;
    const state = dto && dto.status;
    if (state === 'pending') {
      _set('awaiting');
      _emit();
      return 'pending';
    }
    if (state === 'completed') {
      const result = (dto.result && typeof dto.result === 'object') ? dto.result : {};
      return reconcileResult({
        correlationId: cid, result, kind: result.kind, rehydrated: true,
        createdAt: _parseCreatedAtMs(dto.created_at),
      });
    }
    if (state === 'expired') return _resolveUnknown('expired', '⏱️ Result expired (1h TTL)');
    return _resolveUnknown('unknown', '⚠️ Result unavailable or expired');
  }

  function resumePending() {
    // Single-flight: concurrent callers share one read.
    if (!resuming) resuming = _resume().finally(() => { resuming = null; });
    return resuming;
  }

  function clearChat() {
    diagnosed = null;
    // New Chat empties history only; an in-flight send keeps its pending entry
    // and its late result still attaches.
    volatile = false;
    messages = [];
    notices = [];
    _saveMessages();
    _emit();
  }

  function dispose() {
    listeners.clear();
  }

  return {
    getSnapshot,
    subscribe,
    beginSend,
    reconcileResult,
    resumePending,
    acknowledgeArrival,
    clearChat,
    dispose,
  };
}
