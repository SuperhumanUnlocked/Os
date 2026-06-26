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
// - Content-Typ: WorkerResult final_answer always String() (Gemini Leitplanke)
//
// STATUS LANES:
// Two parallel status lanes, consumed independently:
//   (1) Heavy lane: typed RuntimeStatusUiDTO via runtimeClient.getHeavyStatus().
//       state values are HeavyState uppercase (STOPPED, STARTING, CHECKING,
//       WARMING, READY, STOPPING, ERROR).
//   (2) Ollama lane: thin Agent2 daemon proxy via heavyClient.ollamaStatus()
//       returning {active: bool}. Ollama is NOT modeled in runtime_instances
//       lifecycle. Daemon status comes from Agent2, not from the typed DTO
//       surface. The synthetic wrapper {state:'READY', runtime:'ollama'} is
//       built explicitly here, not inherited from a defensive fallback chain.
//
// PER-CLIENT STATE:
// Per-client multi-profile state from ClientRuntimeStatusDTO via
// runtimeClient.getClientStatus(slotId). This panel is bound to a single
// client slot — sourced from parent ChatPanel.
//
// MULTI-PROFILE GATING (defensive):
// Backend allows multiple profiles RUNNING per client. ChatView picks the
// first RUNNING profile from active_profiles[] and renders a warn indicator
// if more than one is active. Cross-card start-button lock for single-active
// enforcement is a separate concern of the runtime-launch per-client card model.
//
// PANEL-API COUPLING:
// ChatView does not call rtPanel.getWorkerInfo(). Worker capability and
// canonical model_id are read directly from RuntimeProfileDTO via the
// runtime-launch panel's profiles cache (window.serviceHub.getPanel
// ('runtime-launch').profiles). Ollama model selection still comes from
// rtPanel.getActiveModelId() — Ollama models are not RuntimeProfileDTO
// citizens.
//
// MIXINS (Object.assign pattern, loaded via separate script tags):
// - ChatViewRenderer: render(), renderStatus(), renderMessages(), appendMessageBubble(), ...
// - ChatViewWorker: handleWorkerResult(), appendWorkerResultBubble(), showWorkerLoading(), ...

// Slot binding for this chat panel. slotId is a property on the parent
// ChatPanel (constructor parameter, default 'internal_2').

class ChatView {
  /**
   * @param {ChatPanel} panel - Parent panel for state access and callbacks
   */
  constructor(panel) {
    this.panel = panel;
    this.heavyClient = new HeavyClient();
    this.runtimeClient = new RuntimeClient();
    this.m2Client = new M2Client();

    // Slot this chat panel is bound to. Sourced from parent ChatPanel.
    // Each ChatPanel instance is bound to exactly one client; ChatView
    // mirrors that binding for runtime status polling.
    this.slotId = panel.slotId;

    // Bound handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundStatusClickHandler = null;

    // Status polling
    this.pollInterval = null;
    this.lastStatus = null;
    // Per-client active profiles (ClientRuntimeStatusDTO.active_profiles).
    // Refreshed alongside lastStatus; used for multi-profile warn indicator.
    this.activeProfiles = [];
    this.multipleProfilesActive = false;

    // Loading state (local, not persisted)
    this.isLoading = false;
    this.loadingTimerInterval = null;
  }

  // ==========================================================================
  // Lifecycle
  // ==========================================================================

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
    // Bind handlers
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

    // Start status polling
    this.startStatusPolling();
  }

  /**
   * Deactivate view (called when switching away)
   * Remove all event listeners, stop polling
   */
  deactivate() {
    // Stop polling FIRST (safe stop)
    this.stopStatusPolling();

    // Remove listeners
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

  // ==========================================================================
  // Status Polling
  // ==========================================================================

  /**
   * Start status polling (2s interval)
   */
  startStatusPolling() {
    // Safety: stop any existing interval first
    this.stopStatusPolling();

    // Initial poll
    this.pollStatus();

    // Start interval
    this.pollInterval = setInterval(() => this.pollStatus(), 2000);
  }

  /**
   * Stop status polling (safe)
   */
  stopStatusPolling() {
    if (this.pollInterval !== null) {
      clearInterval(this.pollInterval);
      this.pollInterval = null;
    }
  }

  /**
   * Poll status from API.
   *
   * Two lanes consumed in parallel (see ARCHITECTURE block):
   *   Heavy lane:  runtimeClient.getHeavyStatus() → RuntimeStatusUiDTO
   *   Ollama lane: heavyClient.ollamaStatus() → {active: bool}
   *
   * Per-client multi-profile view (ClientRuntimeStatusDTO) is fetched
   * alongside Heavy. Used only for the multi-profile warn indicator;
   * gating still keys on RuntimeStatusUiDTO.state (Heavy lane).
   *
   * The Heavy DTO is consumed as-is (active_runtime, active_profile_id).
   * The Ollama wrapper is built explicitly when
   * the Heavy lane reports the daemon is not active.
   */
  async pollStatus() {
    // Heavy lane (vLLM / TRT) — typed DTO via runtimeClient.
    let heavyStatus = null;
    try {
      heavyStatus = await this.runtimeClient.getHeavyStatus();
    } catch (e) { /* silent */ }

    // Per-client lane — multi-profile view for this slot. Used purely
    // for the warn indicator; failures here must not block gating.
    let clientStatus = null;
    try {
      clientStatus = await this.runtimeClient.getClientStatus(this.slotId);
    } catch (e) { /* silent */ }
    this.activeProfiles = clientStatus?.active_profiles || [];
    const runningProfiles = this.activeProfiles.filter(
      p => p.runtime_status === 'RUNNING'
    );
    this.multipleProfilesActive = runningProfiles.length > 1;

    // Heavy active = anything other than the off-states. We compare the
    // canonical HeavyState enum (uppercase). The DTO carries `state` as
    // a free-form str on purpose (mediator), so unknown values are
    // treated as "active" to fail safe rather than silently drop.
    const heavyActive = heavyStatus
      && heavyStatus.state !== 'STOPPED'
      && heavyStatus.state !== 'OFF';

    let newStatus;
    if (heavyActive) {
      newStatus = heavyStatus;
    } else {
      // Heavy idle — check Ollama daemon independently. Ollama is the
      // Agent2-proxied lane, not part of the runtime_instances lifecycle.
      let ollamaActive = false;
      try {
        const ollamaData = await this.heavyClient.ollamaStatus();
        ollamaActive = ollamaData.active === true;
      } catch (e) { /* silent */ }

      newStatus = ollamaActive
        ? { state: 'READY', active_runtime: 'ollama' }
        : (heavyStatus || { state: 'STOPPED' });
    }

    this.handleStatusChange(this.lastStatus, newStatus);
    this.lastStatus = newStatus;
    this.renderStatus();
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

  // ==========================================================================
  // Event Handlers
  // ==========================================================================

  /**
   * Handle click on status text - navigate to RuntimeLaunch if clickable
   */
  handleStatusClick() {
    const text = document.getElementById('chat-status-text');
    if (text && text.classList.contains('clickable')) {
      window.serviceHub.switchToPanel('runtime-launch');
    }
  }

  /**
   * Handle Enter key in textarea
   */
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
    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
    const profiles = rtPanel?.profiles;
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

    // Resolve canonical model_id.
    //   Heavy: from RuntimeProfileDTO cache via _getActiveProfileDto().
    //   Ollama: rtPanel.getActiveModelId() — Ollama is not in the DTO surface.
    const isOllama = this.lastStatus?.active_runtime === 'ollama';
    let modelId;
    if (isOllama) {
      const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
      modelId = rtPanel?.getActiveModelId?.(this.panel.slotId) || 'Ollama';
    } else {
      let dto = this._getActiveProfileDto();
      if (!dto && this.lastStatus?.active_profile_id) {
        // Cold profiles cache (chat-first session after a hard reload):
        // hydrate on demand instead of depending on RuntimeLaunch having
        // been activated this session.
        const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
        await rtPanel?.ensureProfilesLoaded?.();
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

    // Disable input
    this.isLoading = true;
    input.disabled = true;
    sendBtn.disabled = true;

    // Add user message to state + DOM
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

    try {
      // Unified execution via M2 (AD-3.2)
      // runtime is mandatory: UI is the single source of truth for runtime selection.
      const maxTokensEl = document.getElementById('chat-max-tokens');
      const maxTokens = maxTokensEl ? parseInt(maxTokensEl.value) : null;
      const history = this.truncateHistory();
      const runtime = this.lastStatus?.active_runtime;
      const response = await this.m2Client.execute(message, modelId, { runtime, maxTokens, messages: history });

      this.removeLoadingMessage();

      // Response-type discrimination: termination → WorkerResult, else → Chat
      // (rendering, not routing)
      if (response.termination) {
        this.handleWorkerResult(response);
      } else if (response.error) {
        this.showSystemMessage(`\u274C ${response.error}: ${response.detail || 'Unknown error'}`);
      } else {
        this.handleChatResponse(response);
      }

    } catch (e) {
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
   * Content always String() (Gemini Leitplanke).
   * @param {object} response - S2 chat response
   */
  handleChatResponse(response) {
    if (response.context_trimmed) {
      const dropped = response.messages_dropped || '?';
      this.showSystemMessage(`\u26A0\uFE0F Context trimmed \u2014 ${dropped} message${dropped !== 1 ? 's' : ''} dropped`);
    }

    const telemetry = this.formatTelemetry(response);
    // Content-Typ Leitplanke: always String (Gemini Review)
    const content = String(response.content || response.final_answer || '(empty response)');
    // Store only {role, content} — telemetry is ephemeral (History-Sanitization)
    this.panel.addMessage('assistant', content);
    this.appendMessageBubble('assistant', content, { telemetry });
  }

  // ==========================================================================
  // History Management
  // ==========================================================================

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

    // Cap at 50 messages
    if (messages.length > 50) {
      messages = messages.slice(-50);
    }

    // Cap at 100k chars total
    let totalChars = messages.reduce((sum, m) => sum + (m.content?.length || 0), 0);
    while (totalChars > 100000 && messages.length > 1) {
      totalChars -= messages[0].content?.length || 0;
      messages.shift();
    }

    return messages;
  }

  // ==========================================================================
  // Utilities
  // ==========================================================================

  /**
   * Format telemetry for display (ephemeral, not stored)
   * @param {object} data - Response with timing/tokens
   * @returns {object} { time, tokens, model }
   */
  formatTelemetry(data) {
    // --- Timing ---
    let timeStr = '\u2014';
    if (data.timing?.latency_ms) {
      const secs = (data.timing.latency_ms / 1000).toFixed(1);
      timeStr = `${secs}s`;
      if (data.timing.first_token_ms) {
        timeStr += ` (ttft: ${(data.timing.first_token_ms / 1000).toFixed(1)}s)`;
      }
    }

    // --- Tokens (tolerant: total_tokens || total) ---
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

    // --- Model ---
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

    // No think block found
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

// Mix in renderer and worker methods
Object.assign(ChatView.prototype, ChatViewRenderer);
Object.assign(ChatView.prototype, ChatViewWorker);
