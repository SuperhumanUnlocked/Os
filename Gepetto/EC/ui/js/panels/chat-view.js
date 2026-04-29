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
// ARCHITECTURE (AP-11):
// - ChatView is the single unified view (replaces ChatHeavyView + ChatOllamaView)
// - All execution through M2 /execute (AD-3.2)
// - Panel-API coupling: only rtPanel.getActiveRuntime()/getActiveModelId()/isReady()
// - Messages passthrough with truncateHistory() (50 msgs / 100k chars)
// - History-Sanitization: only {role, content} — no UI artifacts, no telemetry
// - Worker-Isolation: messages[] NOT sent to S5
// - Content-Typ: WorkerResult final_answer always String() (Gemini Leitplanke)
//
// MIXINS (Object.assign pattern, loaded via separate script tags):
// - ChatViewRenderer: render(), renderStatus(), renderMessages(), appendMessageBubble(), ...
// - ChatViewWorker: handleWorkerResult(), appendWorkerResultBubble(), showWorkerLoading(), ...

class ChatView {
  /**
   * @param {ChatPanel} panel - Parent panel for state access and callbacks
   */
  constructor(panel) {
    this.panel = panel;
    this.heavyClient = new HeavyClient();
    this.m2Client = new M2Client();

    // Bound handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundStatusClickHandler = null;

    // Status polling
    this.pollInterval = null;
    this.lastStatus = null;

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

    // Render messages only on first activation (BL-009: DOM cached on subsequent visits)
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
   * BL-045: Independent polling — Heavy always polled, Ollama checked when Heavy idle.
   * Does not rely on RuntimeLaunchPanel state for readiness decisions.
   */
  async pollStatus() {
    // BL-045: Poll independently — don't rely on stale rtPanel for readiness

    // Heavy (vLLM/TRT) — always poll
    let heavyStatus = null;
    try {
      heavyStatus = await this.heavyClient.getStatus();
    } catch (e) { /* silent */ }

    const heavyActive = heavyStatus
      && heavyStatus.state !== 'OFF'
      && heavyStatus.state !== 'STOPPED';

    let newStatus;
    if (heavyActive) {
      newStatus = heavyStatus;
    } else {
      // No Heavy active — check Ollama independently
      let ollamaActive = false;
      try {
        const ollamaData = await this.heavyClient.ollamaStatus();
        ollamaActive = ollamaData.active === true;
      } catch (e) { /* silent */ }

      newStatus = ollamaActive
        ? { state: 'READY', runtime: 'ollama' }
        : (heavyStatus || { state: 'OFF' });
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
   * Check if the active model is worker-ready (rendering hint, not routing).
   * Returns null for Ollama (never worker-ready).
   * @returns {object|null} Unified profile info or null
   */
  _getActiveWorkerInfo() {
    // BL-045: Use own status for Ollama check, not stale rtPanel
    if ((this.lastStatus?.active_runtime || this.lastStatus?.runtime) === 'ollama') return null;
    const s2ProfileId = this.lastStatus?.active_profile_id || this.lastStatus?.profile_id;
    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
    if (!s2ProfileId || !rtPanel) return null;
    return rtPanel.getWorkerInfo(s2ProfileId);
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

    // BL-045: Readiness from own polled status, not stale rtPanel
    if (this.lastStatus?.state !== 'READY') {
      this.showSystemMessage('\u26A0\uFE0F No runtime ready. Start one in RuntimeLaunch.');
      return;
    }

    // Model-ID: Heavy from own status (resolved to canonical model_id), Ollama from rtPanel selection
    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
    const isOllama = (this.lastStatus?.active_runtime || this.lastStatus?.runtime) === 'ollama';
    let modelId;
    if (isOllama) {
      modelId = rtPanel?.getActiveModelId?.() || 'Ollama';
    } else {
      // Resolve runtime_profile_id → canonical model_id via cached unified profiles
      const pid = this.lastStatus?.active_profile_id || this.lastStatus?.profile_id;
      const info = pid ? rtPanel?.getWorkerInfo?.(pid) : null;
      modelId = info?.model_id || pid;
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
      // Unified execution via M2 (AD-3.2, Phase 3.1)
      // runtime is mandatory: UI is the single source of truth for runtime selection.
      const maxTokensEl = document.getElementById('chat-max-tokens');
      const maxTokens = maxTokensEl ? parseInt(maxTokensEl.value) : null;
      const history = this.truncateHistory();
      const runtime = this.lastStatus?.active_runtime || this.lastStatus?.runtime;
      const response = await this.m2Client.execute(message, modelId, { runtime, maxTokens, messages: history });

      this.removeLoadingMessage();

      // Response-type discrimination: termination → WorkerResult, else → Chat
      // This is rendering, not routing (WP 3.3a §4.4)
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
