/*
---
Header_Standard: "V1.4"
Title: "Chat View"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatView"
FilePath: "Gepetto/EC/ui/js/panels/chat-view.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Unified chat view. Single view for all runtimes (vLLM, TRT-LLM, Ollama). All execution through M2 /execute (AD-3.2). Messages passthrough with history sanitization."
DocID: "d4e5f6a7b8c9012304050607080910c1"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.ChatViewRenderer"
  - "Gepetto.UI.ChatViewWorker"
DependsOn: []
---
*/
// ARCHITECTURE:
// - ChatView is the single unified view (replaces ChatHeavyView + ChatOllamaView)
// - All execution through M2 /execute (AD-3.2)
// - Messages passthrough with truncateHistory() (50 msgs / 100k chars)
// - History-Sanitization: only {role, content} — no UI artifacts, no telemetry
// - Worker-Isolation: messages[] NOT sent to S5
// - Content-type: WorkerResult final_answer always String() (Gemini guardrail)
//
// STATUS: ChatView is a PURE CONSUMER of the ServiceHub
// RuntimeStatusStore. It subscribes to snapshots and derives its status view —
// no own poll loop, no per-slot registry calls, no cross-panel reads:
//   - Heavy lane: store.getActiveHeavy() → {state (HeavyState uppercase:
//     STOPPED/STARTING/CHECKING/WARMING/READY/STOPPING/ERROR), activeRuntime,
//     activeProfileId}. READY gates send.
//   - Ollama lane: store.getOllama() → {active}. When heavy is idle and Ollama
//     is active, the synthetic {state:'READY', active_runtime:'ollama'} view is
//     built here. Ollama is not modeled in runtime_instances.
//
// MULTI-PROFILE WARN (defensive, not a gate): the backend allows multiple
// profiles RUNNING per client. ChatView warns when >1 of THIS slot's profiles
// report runtime_status==='RUNNING', derived from store.getProfiles() (same
// registry source as clients/{slot}/status; snapshot freshness rationale in
// _onStoreStatus).
//
// MODEL RESOLUTION: heavy model_id from store.getProfiles().find(profile_id)
// .model_id; Ollama model id from store.getSelectedProfile(slot,'ollama') or the
// first store.getOllama().models entry.
//
// MIXINS (Object.assign pattern, loaded via separate script tags):
// - ChatViewRenderer: render(), renderStatus(), renderMessages(), appendMessageBubble(), ...
// - ChatViewWorker: handleWorkerResult(), appendWorkerResultBubble(), showWorkerLoading(), ...

// Slot binding for this chat panel. slotId is a property on the parent
// ChatPanel (constructor parameter, default 'internal_2').

// Rehydrate poll. File-unique names — script-tag global scope.
const CV_REHYDRATE_POLL_MS = 2000;         // interval between pending polls
const CV_REHYDRATE_MAX_MS = 5 * 60 * 1000; // UI cap + zombie-pending override

class ChatView {
  /**
   * @param {ChatPanel} panel - Parent panel for state access and callbacks
   */
  constructor(panel) {
    this.panel = panel;
    this.m2Client = new M2Client();

    // Slot this chat panel is bound to. Sourced from parent ChatPanel.
    // Each ChatPanel instance is bound to exactly one client; ChatView
    // mirrors that binding for runtime status.
    this.slotId = panel.slotId;

    // The single backend-fed snapshot store. ChatView is a pure
    // consumer — no own status polling, no cross-panel reads.
    this.store = null;
    this._unsubscribe = null;
    // Defensive store-subscribe retry. If activate() runs
    // before the hub has registered the store (bootstrap ordering), the
    // subscribe is retried on later ticks instead of silently giving up.
    this._storeRetryTimer = null;
    this._storeRetryAttempts = 0;

    // Bound handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundStatusClickHandler = null;

    // Status snapshot cached from the store (READY gate + active_runtime).
    this.lastStatus = null;
    // Per-client RUNNING profiles, derived from the store's profiles snapshot;
    // used for the multi-profile warn indicator.
    this.activeProfiles = [];
    this.multipleProfilesActive = false;

    // Rehydrate state. _activeCorrelationId is the id of the
    // in-flight send; the rest drive the activate-time rehydrate poll.
    this._activeCorrelationId = null;
    this._rehydrateTimer = null;
    this._rehydrateActive = false;
    this._rehydrateStartMs = 0;
    this._rehydrateRetried = false;
    this._rehydrateIndicatorShown = false;

    // Loading state (local, not persisted)
    this.isLoading = false;
    this.loadingTimerInterval = null;
  }

  // Lifecycle

  /**
   * Initialize view (called once)
   * NO DOM access here - state only
   */
  init() {
    // Nothing to do - state comes from panel
  }

  /**
   * Activate view (called when segment becomes visible)
   * DOM is ready at this point
   */
  activate() {
    this.boundSendHandler = this.handleSend.bind(this);
    this.boundKeyHandler = this.handleKeydown.bind(this);
    this.boundStatusClickHandler = this.handleStatusClick.bind(this);

    const sendBtn = document.getElementById('chat-send');
    const input = document.getElementById('chat-input');
    const statusText = document.getElementById('chat-status-text');

    if (sendBtn) sendBtn.addEventListener('click', this.boundSendHandler);
    if (input) input.addEventListener('keydown', this.boundKeyHandler);
    if (statusText) statusText.addEventListener('click', this.boundStatusClickHandler);

    // Render messages only on first activation; DOM is cached on subsequent visits
    if (!this._activated) {
      this.renderMessages();
      this._activated = true;
    }

    // Consume the store instead of polling. Subscribe (paired
    // unsubscribe in deactivate), paint the current snapshot, then poke for a
    // fresh one. Bootstrap ordering must not be load-bearing — if the store
    // is not registered yet, retry on later ticks instead of silently giving up.
    this._storeRetryAttempts = 0;
    this._subscribeToStore();

    // If a send was in flight when the view last closed / the page
    // reloaded, recover its result from the server-side capture.
    this._startRehydrate();
  }

  /**
   * Subscribe to the runtime-status store, painting the current snapshot and
   * poking a fresh poll. Idempotent (no double-subscribe). If the store is not
   * yet resolvable — activate() ran before the hub registered it during
   * bootstrap — schedule a bounded retry on the next tick so a chat-first hard
   * reload still lands its subscription without a manual tab switch.
   */
  _subscribeToStore() {
    if (this._unsubscribe) return;                 // already subscribed
    const store = this._getStore();
    if (store) {
      this.store = store;
      this._unsubscribe = store.subscribe(() => this._onStoreStatus());
      this._onStoreStatus();
      store.pokePoll();
      if (this._storeRetryTimer) {
        clearTimeout(this._storeRetryTimer);
        this._storeRetryTimer = null;
      }
      return;
    }
    // Store absent (bootstrap race). Retry briefly; deactivate() clears the
    // timer, so a backgrounded view never keeps retrying. Bounded so a truly
    // missing store cannot spin forever.
    if (this._storeRetryAttempts >= 40) return;    // ~2s ceiling
    this._storeRetryAttempts += 1;
    if (this._storeRetryTimer) clearTimeout(this._storeRetryTimer);
    this._storeRetryTimer = setTimeout(() => {
      this._storeRetryTimer = null;
      this._subscribeToStore();
    }, 50);
  }

  /**
   * Deactivate view (called when switching away)
   * Remove all event listeners, stop polling
   */
  deactivate() {
    // Pure consumer: drop the store subscription (paired with activate).
    if (this._unsubscribe) {
      this._unsubscribe();
      this._unsubscribe = null;
    }
    // Cancel any pending store-subscribe retry so a backgrounded view
    // stops trying to attach.
    if (this._storeRetryTimer) {
      clearTimeout(this._storeRetryTimer);
      this._storeRetryTimer = null;
    }
    // Abort any in-progress rehydrate poll. The pending
    // localStorage entry deliberately STAYS so the next activate() retries.
    this._stopRehydrate();

    const sendBtn = document.getElementById('chat-send');
    const input = document.getElementById('chat-input');
    const statusText = document.getElementById('chat-status-text');

    if (this.boundSendHandler && sendBtn) {
      sendBtn.removeEventListener('click', this.boundSendHandler);
    }
    if (this.boundKeyHandler && input) {
      input.removeEventListener('keydown', this.boundKeyHandler);
    }
    if (this.boundStatusClickHandler && statusText) {
      statusText.removeEventListener('click', this.boundStatusClickHandler);
    }

    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundStatusClickHandler = null;
  }

  // Rehydrate — recover an in-flight send's result after reload.

  /**
   * If this slot has a pending in-flight send, poll the server-side capture
   * until it resolves. Single-flight (guarded by _rehydrateActive); skipped
   * while a live send owns the view (isLoading). The pending localStorage entry
   * is cleared only on a definitive resolution or after its result is persisted.
   */
  _startRehydrate() {
    if (this._rehydrateActive || this.isLoading) return;   // single-flight / live send owns it
    const pending = this.panel.getPending();
    if (!pending || !pending.correlation_id) return;
    this._rehydrateActive = true;
    this._rehydrateStartMs = Date.now();
    this._rehydrateRetried = false;
    this._rehydrateIndicatorShown = false;
    this._rehydrateTick(pending.correlation_id, pending.ts || 0);
  }

  /** Abort the poll (pending entry STAYS for the next activate). */
  _stopRehydrate() {
    this._rehydrateActive = false;
    if (this._rehydrateTimer) {
      clearTimeout(this._rehydrateTimer);
      this._rehydrateTimer = null;
    }
  }

  _scheduleRehydrateTick(correlationId, ts) {
    this._rehydrateTimer = setTimeout(
      () => this._rehydrateTick(correlationId, ts), CV_REHYDRATE_POLL_MS,
    );
  }

  /**
   * Parse the store's UTC ISO-8601 created_at to epoch ms. The store
   * writes an aware offset (…+00:00) which Date.parse reads as UTC; a bare/naive
   * form (no Z or offset) is coerced to UTC by appending 'Z'. Returns null on
   * absent/unparseable so the caller falls back to now.
   */
  _parseCreatedAtMs(iso) {
    if (!iso || typeof iso !== 'string') return null;
    const hasTz = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(iso);
    const ms = Date.parse(hasTz ? iso : iso + 'Z');
    return Number.isNaN(ms) ? null : ms;
  }

  /** One poll cycle: GET, dispatch on status, reschedule while still pending. */
  async _rehydrateTick(correlationId, ts) {
    this._rehydrateTimer = null;
    if (!this._rehydrateActive) return;                    // deactivated

    const now = Date.now();
    // UI cap + zombie guard: too long polling, or a pending entry older
    // than the cap, is locally overridden to 'expired' (override of server pending).
    if (now - this._rehydrateStartMs > CV_REHYDRATE_MAX_MS
        || now - ts > CV_REHYDRATE_MAX_MS) {
      this._finishRehydrate('⏱️ Result expired (1h TTL)');
      return;
    }

    let dto;
    try {
      dto = await this.m2Client.getExecuteResult(correlationId, this.slotId);
    } catch (e) {
      if (!this._rehydrateActive) return;
      if (!this._rehydrateRetried) {                       // ONE retry, then give up
        this._rehydrateRetried = true;
        this._scheduleRehydrateTick(correlationId, ts);
        return;
      }
      this._finishRehydrate('⚠️ Result unavailable or expired');
      return;
    }
    if (!this._rehydrateActive) return;                    // deactivated during await
    this._rehydrateRetried = false;

    if (dto.status === 'pending') {
      if (!this._rehydrateIndicatorShown) {
        // True elapsed from the server's created_at; NaN/absent falls
        // back to now inside showWorkerLoading (timer restarts at 0).
        this.showWorkerLoading(this._parseCreatedAtMs(dto.created_at));
        this._rehydrateIndicatorShown = true;
      }
      this._scheduleRehydrateTick(correlationId, ts);
    } else if (dto.status === 'completed') {
      this._renderRehydratedResult(correlationId, dto.result || {});
    } else if (dto.status === 'expired') {
      this._finishRehydrate('⏱️ Result expired (1h TTL)');
    } else {                                               // 'unknown' (or anything unexpected)
      this._finishRehydrate('⚠️ Result unavailable or expired');
    }
  }

  /**
   * Render a completed rehydrated result via the SAME path a live arrival uses,
   * then persist (with correlation_id) and clear pending. Dedupe FIRST: if the
   * result is already in history (persisted before the reload), render nothing.
   */
  _renderRehydratedResult(correlationId, result) {
    this.removeLoadingMessage();
    this._rehydrateIndicatorShown = false;

    const cid = result.correlation_id || correlationId;
    if (this.panel.hasMessageWithCorrelation(cid)) {       // dedupe
      this.panel.clearPending();
      this._rehydrateActive = false;
      return;
    }

    // Route by DTO shape, mirroring the live send discrimination:
    //   termination -> worker bubble (success or worker-error)
    //   error       -> the live error system line (ephemeral, not persisted)
    //   else        -> chat bubble
    if (result.termination) {
      this.handleWorkerResult(result, cid, result.kind);
    } else if (result.error) {
      this.showSystemMessage(`❌ ${result.error}: Unknown error`);
    } else {
      this.handleChatResponse(result, cid, result.kind);
    }
    this.panel.clearPending();
    this._rehydrateActive = false;
  }

  /** Terminal rehydrate: drop the indicator, clear pending, show a system line. */
  _finishRehydrate(systemLine) {
    this.removeLoadingMessage();
    this._rehydrateIndicatorShown = false;
    this.panel.clearPending();
    this._rehydrateActive = false;
    if (systemLine) this.showSystemMessage(systemLine);
  }

  // Status (store-driven)

  /** Resolve the hub-owned RuntimeStatusStore. */
  _getStore() {
    return this.store
      || (window.serviceHub && window.serviceHub.runtimeStatusStore)
      || window.runtimeStatusStore
      || null;
  }

  /**
   * Store snapshot handler (replaces the retired 2s poll). Derives the status
   * view and the multi-profile warn from the snapshot, emits transition
   * messages, and repaints. Called on every store notify + once on activate.
   */
  _onStoreStatus() {
    const store = this._getStore();
    if (!store) return;

    // Multi-profile warn (defensive): count THIS slot's RUNNING profiles from
    // the profiles snapshot. runtime_status comes from the same registry
    // (runtime_instances) as clients/{slot}/status, so this is congruent.
    // Snapshot freshness (bootstrap + edge refreshes, NOT the 2s loop) is
    // sufficient here: the warn is a defensive indicator for a persistent
    // backend anomaly, not a send-gate, so an at-most-one-edge-stale count
    // cannot cause a wrong send.
    const running = store.getProfiles().filter(
      p => p.client_id === this.slotId && p.runtime_status === 'RUNNING'
    );
    this.activeProfiles = running;
    this.multipleProfilesActive = running.length > 1;

    const newStatus = this._deriveStatus();
    this.handleStatusChange(this.lastStatus, newStatus);
    this.lastStatus = newStatus;
    this.renderStatus();
  }

  /**
   * Derive the ChatView status view from the store snapshot.
   *   Heavy active (non-off, non-unknown) → heavy view.
   *   else Ollama active → synthetic {state:'READY', active_runtime:'ollama'}.
   *   else → 'STOPPED' (UNKNOWN, i.e. no heavy data, maps to STOPPED to match
   *   the retired pollStatus fallback).
   * Any non-STOPPED/OFF/UNKNOWN heavy state counts as active (fail-safe for an
   * unexpected mediator string), mirroring the old heavyActive test.
   */
  _deriveStatus() {
    const store = this._getStore();
    if (!store) return { state: 'STOPPED' };

    const heavy = store.getActiveHeavy();
    const heavyActive = heavy && heavy.state
      && !['STOPPED', 'OFF', 'UNKNOWN'].includes(heavy.state);
    if (heavyActive) {
      return {
        state: heavy.state,
        active_runtime: heavy.activeRuntime,
        active_profile_id: heavy.activeProfileId,
        // BL-143 AP-X (smoke finding 2): the renderer reads `health_checks`
        // to show "Health check n/m" while a runtime comes up. The store has
        // carried it all along; this view dropped it, so the counter never
        // rendered. Passed through under the backend's own spelling.
        health_checks: heavy.healthChecks || null,
        last_error: heavy.lastError,
      };
    }

    if (store.getOllama().active) {
      return { state: 'READY', active_runtime: 'ollama' };
    }

    return { state: (heavy && heavy.state && heavy.state !== 'UNKNOWN') ? heavy.state : 'STOPPED' };
  }

  /**
   * Handle status change - emit system messages on transitions
   * @param {object|null} oldStatus - Previous status
   * @param {object} newStatus - New status
   */
  handleStatusChange(oldStatus, newStatus) {
    if (!oldStatus || oldStatus.state === newStatus.state) return;

    const messages = {
      'STARTING': '\u{1F504} Loading profile...',
      'CHECKING': '\u{1F50D} Container started, checking health...',
      'WARMING': '\u{1F525} Health OK, warming up model...',
      'READY': '\u2705 Spark runtime READY',
      'STOPPING': '\u23F9\uFE0F Stopping runtime...',
      'STOPPED': '\u26AA Spark runtime stopped',
      'ERROR': `\u274C Error: ${newStatus.last_error || 'Unknown error'}`
    };

    const msg = messages[newStatus.state];
    if (msg) {
      this.showSystemMessage(msg);
    }
  }

  // Event Handlers

  handleStatusClick() {
    const text = document.getElementById('chat-status-text');
    if (text && text.classList.contains('clickable')) {
      window.serviceHub.switchToPanel('runtime-launch');
    }
  }

  handleKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.handleSend();
    }
  }

  /**
   * Look up the RuntimeProfileDTO for the currently active Heavy profile.
   *
   * Reads directly from the runtime-launch panel's profiles cache
   * (RuntimeProfileDTO[] from runtimeClient.getProfiles()).
   *
   * Returns null for Ollama (Ollama models are not RuntimeProfileDTO
   * citizens — they live in the Agent2-proxied daemon lane).
   *
   * @returns {object|null} Matching RuntimeProfileDTO entry or null.
   */
  _getActiveProfileDto() {
    if (this.lastStatus?.active_runtime === 'ollama') return null;
    const profileId = this.lastStatus?.active_profile_id;
    if (!profileId) return null;
    const store = this._getStore();
    const profiles = store?.getProfiles();
    if (!Array.isArray(profiles) || profiles.length === 0) return null;
    return profiles.find(p => p.profile_id === profileId) || null;
  }

  /**
   * Worker-readiness hint for rendering decisions (worker bubble vs. chat).
   * Mirrors the previous return shape so the renderer mixin stays unchanged.
   *
   * @returns {{worker_ready: boolean, model_id: string}|null}
   */
  _getActiveWorkerInfo() {
    const dto = this._getActiveProfileDto();
    if (!dto) return null;
    return {
      worker_ready: Boolean(dto.worker_capable),
      model_id: dto.model_id,
    };
  }

  /**
   * Handle Send button click.
   * All execution goes through M2 /execute (AD-3.2).
   * Messages passthrough with history sanitization and truncation.
   */
  async handleSend() {
    const input = document.getElementById('chat-input');
    const sendBtn = document.getElementById('chat-send');

    if (!input || !sendBtn) return;

    const message = input.value.trim();
    if (!message) return;
    if (this.isLoading) return;

    // Readiness from polled Heavy DTO (or Ollama wrapper) —
    // HeavyState.READY is the gate.
    if (this.lastStatus?.state !== 'READY') {
      this.showSystemMessage('\u26A0\uFE0F No runtime ready. Start one in RuntimeLaunch.');
      return;
    }

    // Multi-profile warn indicator (defensive). Backend allows multiple
    // RUNNING profiles per client — cross-card start-button lock for
    // single-active enforcement is the runtime-launch panel's concern.
    if (this.multipleProfilesActive) {
      const ids = this.activeProfiles
        .filter(p => p.runtime_status === 'RUNNING')
        .map(p => p.profile_id)
        .join(', ');
      this.showSystemMessage(
        `\u26A0\uFE0F Multiple runtimes active (${ids}) — using ${this.lastStatus.active_profile_id || ids.split(',')[0]}.`
      );
    }

    // Resolve canonical model_id from the store snapshot.
    //   Heavy: RuntimeProfileDTO via _getActiveProfileDto() (store profiles).
    //   Ollama: selected model or first installed (store Ollama lane).
    const store = this._getStore();
    const isOllama = this.lastStatus?.active_runtime === 'ollama';
    let modelId;
    if (isOllama) {
      const models = (store && store.getOllama().models) || [];
      const first = models[0] ? (models[0].id || models[0].display) : null;
      modelId = (store && store.getSelectedProfile(this.slotId, 'ollama')) || first || 'Ollama';
    } else {
      let dto = this._getActiveProfileDto();
      if (!dto && this.lastStatus?.active_profile_id && store) {
        // Cold profiles snapshot (chat-first after a hard reload): hydrate the
        // store's own profile lane on demand — store-native, not a cross-panel
        // read (retires the cross-panel profiles-hydration tactical fix).
        await store.ensureProfiles();
        dto = this._getActiveProfileDto();
      }
      // profile_id is NOT a valid model_id for /execute (registry matches on
      // model_id); leaving modelId undefined lets the guard below fire cleanly
      // instead of sending a profile_id that 404s.
      modelId = dto?.model_id;
    }
    if (!modelId) {
      this.showSystemMessage('\u26A0\uFE0F Could not resolve active model. Check RuntimeLaunch.');
      return;
    }

    this.isLoading = true;
    input.disabled = true;
    sendBtn.disabled = true;

    this.panel.addMessage('user', message);
    this.appendMessageBubble('user', message);

    input.value = '';

    // Show loading — differentiate worker vs chat based on known capabilities
    const workerInfo = this._getActiveWorkerInfo();
    if (workerInfo?.worker_ready) {
      this.showWorkerLoading();
    } else {
      this.appendMessageBubble('assistant', 'Thinking...', { isLoading: true });
    }

    // Reload-survivable execution: mint the correlation id here so
    // we know the key before the response, and record the in-flight send BEFORE
    // the fetch so a reload can rehydrate the result.
    const correlationId = this.m2Client._generateCorrelationId();
    this._activeCorrelationId = correlationId;
    this.panel.setPending(correlationId, Date.now());

    try {
      // Unified execution via M2 (AD-3.2)
      // runtime is mandatory: UI is the single source of truth for runtime selection.
      const maxTokensEl = document.getElementById('chat-max-tokens');
      const maxTokens = maxTokensEl ? parseInt(maxTokensEl.value) : null;
      const history = this.truncateHistory();
      const runtime = this.lastStatus?.active_runtime;
      const response = await this.m2Client.execute(message, modelId, {
        runtime, maxTokens, messages: history,
        correlationId, clientSlot: this.slotId,
      });

      this.removeLoadingMessage();

      // Response-type discrimination: termination → WorkerResult, else → Chat
      // (rendering, not routing)
      if (response.termination) {
        this.handleWorkerResult(response, correlationId);
      } else if (response.error) {
        this.showSystemMessage(`\u274C ${response.error}: ${response.detail || 'Unknown error'}`);
      } else {
        this.handleChatResponse(response, correlationId);
      }
      // Definitive response received — the send no longer needs rehydrate.
      this.panel.clearPending();

    } catch (e) {
      // Fetch failed / a reload aborted it: leave the pending entry so activate()
      // can rehydrate the result the server is still capturing.
      this.removeLoadingMessage();

      if (e.status === 503) {
        this.showSystemMessage('\u26A0\uFE0F M2 service unavailable. Check that services are running.');
      } else {
        this.showSystemMessage(`\u274C Error: ${e.message}`);
      }
    } finally {
      this.isLoading = false;
      this.renderStatus();
      input.focus();
    }
  }

  /**
   * Handle S2 chat response (through M2 forward).
   * Content always String() (Gemini guardrail).
   * @param {object} response - S2 chat response
   */
  handleChatResponse(response, correlationId, kind) {
    if (response.context_trimmed) {
      const dropped = response.messages_dropped || '?';
      this.showSystemMessage(`\u26A0\uFE0F Context trimmed \u2014 ${dropped} message${dropped !== 1 ? 's' : ''} dropped`);
    }

    const telemetry = this.formatTelemetry(response);
    // Content-type guardrail: always String (Gemini review)
    const content = String(response.content || response.final_answer || '(empty response)');
    // Store {role, content} + correlation_id (dedupe) + kind (defaults
    // 'chat', no render class mapped). Telemetry stays ephemeral.
    this.panel.addMessage('assistant', content, correlationId, kind || 'chat');
    this.appendMessageBubble('assistant', content, { telemetry });
  }

  // History Management

  /**
   * Truncate conversation history for messages passthrough.
   * UI-side safety net: 50 msgs / 100k chars (ChatGPT Review).
   * History-Sanitization: only {role, content} — no UI artifacts.
   * @returns {Array<{role: string, content: string}>} Sanitized, truncated history
   */
  truncateHistory() {
    const state = this.panel.getState();
    // History-Sanitization: only {role, content}, no telemetry, no UI artifacts
    let messages = (state.messages || [])
      .map(m => ({ role: String(m.role), content: String(m.content) }));

    if (messages.length > 50) {
      messages = messages.slice(-50);
    }

    let totalChars = messages.reduce((sum, m) => sum + (m.content?.length || 0), 0);
    while (totalChars > 100000 && messages.length > 1) {
      totalChars -= messages[0].content?.length || 0;
      messages.shift();
    }

    return messages;
  }

  // Utilities

  /**
   * Format telemetry for display (ephemeral, not stored)
   * @param {object} data - Response with timing/tokens
   * @returns {object} { time, tokens, model }
   */
  formatTelemetry(data) {
    let timeStr = '\u2014';
    if (data.timing?.latency_ms) {
      const secs = (data.timing.latency_ms / 1000).toFixed(1);
      timeStr = `${secs}s`;
      if (data.timing.first_token_ms) {
        timeStr += ` (ttft: ${(data.timing.first_token_ms / 1000).toFixed(1)}s)`;
      }
    }

    // Tokens (tolerant: total_tokens || total)
    let tokenStr = '\u2014';
    const total = data.tokens?.total_tokens ?? data.tokens?.total ?? null;
    if (total !== null && total > 0) {
      const prompt = data.tokens?.prompt_tokens ?? data.tokens?.prompt ?? null;
      const completion = data.tokens?.completion_tokens ?? data.tokens?.completion ?? null;
      if (prompt !== null && completion !== null) {
        tokenStr = `${total} (${prompt}+${completion})`;
      } else {
        tokenStr = `${total} tokens`;
      }
    }

    const modelId = data.engine_used || data.engine || data.model || '\u2014';

    return { time: timeStr, tokens: tokenStr, model: modelId };
  }

  /**
   * Extract think block from content (raw or escaped)
   * @param {string} content - Message content
   * @returns {{think: string|null, rest: string}} Think content and remaining text
   */
  extractThinkBlock(content) {
    // Try raw format first: <think>...</think>
    let match = content.match(/<think>([\s\S]*?)<\/think>/);
    if (match) {
      return {
        think: match[1].trim(),
        rest: content.replace(/<think>[\s\S]*?<\/think>/, '').trim()
      };
    }

    // Try escaped format: &lt;think&gt;...&lt;/think&gt;
    match = content.match(/&lt;think&gt;([\s\S]*?)&lt;\/think&gt;/);
    if (match) {
      return {
        think: match[1].trim(),
        rest: content.replace(/&lt;think&gt;[\s\S]*?&lt;\/think&gt;/, '').trim()
      };
    }

    // Fallback: leading reasoning ended by a lone closing tag, no opening tag
    // (some models emit reasoning then a bare </think>, raw or escaped).
    match = content.match(/^([\s\S]*?)<\/think>([\s\S]*)$/)
         || content.match(/^([\s\S]*?)&lt;\/think&gt;([\s\S]*)$/);
    if (match) {
      return { think: match[1].trim(), rest: match[2].trim() };
    }

    return { think: null, rest: content };
  }

  /**
   * Escape HTML to prevent XSS
   * @param {string} text - Raw text
   * @returns {string} Escaped HTML
   */
  escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }
}

Object.assign(ChatView.prototype, ChatViewRenderer);
Object.assign(ChatView.prototype, ChatViewWorker);
