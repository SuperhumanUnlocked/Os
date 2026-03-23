/*
---
Header_Standard: "V1.4"
Title: "Chat Heavy View"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatHeavyView"
FilePath: "Gepetto/System/ui/js/panels/chat-heavy-view.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Spark Runtimes segment view for ChatPanel. Manages vLLM/TRT chat, status polling, input gating, system messages."
DocID: "d4e5f6a7b8c9012304050607080910d4"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS:
// - No document.querySelector in constructor (only in activate after render)
// - Event handlers bound once, stored for removal
// - Polling: clearInterval + null on deactivate (safe stop)
// - System messages ephemeral (not persisted)
// - Input locked when state !== READY
// - Status text clickable to navigate to RuntimeLaunch (except when READY)

class ChatHeavyView {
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
    
    const sendBtn = document.getElementById('heavy-send');
    const input = document.getElementById('heavy-input');
    const statusText = document.getElementById('heavy-status-text');
    
    if (sendBtn) sendBtn.addEventListener('click', this.boundSendHandler);
    if (input) input.addEventListener('keydown', this.boundKeyHandler);
    if (statusText) statusText.addEventListener('click', this.boundStatusClickHandler);
    
    // Render messages from state
    this.renderMessages();
    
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
    const sendBtn = document.getElementById('heavy-send');
    const input = document.getElementById('heavy-input');
    const statusText = document.getElementById('heavy-status-text');
    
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
   * Poll status from API
   */
  async pollStatus() {
    try {
      const newStatus = await this.heavyClient.getStatus();
      this.handleStatusChange(this.lastStatus, newStatus);
      this.lastStatus = newStatus;
      this.renderStatus();
    } catch (e) {
      // Silent fail on poll - don't spam console
      // Status indicator will show last known state
    }
  }

  /**
   * Handle status change - emit system messages on transitions
   * @param {object|null} oldStatus - Previous status
   * @param {object} newStatus - New status
   */
  handleStatusChange(oldStatus, newStatus) {
    if (!oldStatus || oldStatus.state === newStatus.state) return;
    
    const messages = {
      'STARTING': '🔄 Loading profile...',
      'CHECKING': '🔍 Container started, checking health...',
      'WARMING': '🔥 Health OK, warming up model...',
      'READY': '✅ Spark runtime READY',
      'STOPPING': '⏹️ Stopping runtime...',
      'STOPPED': '⚪ Spark runtime stopped',
      'ERROR': `❌ Error: ${newStatus.last_error || 'Unknown error'}`
    };
    
    const msg = messages[newStatus.state];
    if (msg) {
      this.showSystemMessage(msg);
    }
  }

  // ==========================================================================
  // Rendering
  // ==========================================================================

  /**
   * Render view HTML (called by ChatPanel)
   * @returns {string} HTML content
   */
  render() {
    return `
      <div id="heavy-view" class="chat-view">
        <!-- Combined Status Bar + New Chat (single row) -->
        <div id="heavy-status-bar" class="status-bar status-bar-with-action" title="vLLM, TensorRT-LLM on DGX Spark">
          <div class="status-bar-left">
            <span id="heavy-status-lamp" class="status-lamp">⚪</span>
            <span id="heavy-status-text" class="status-text">No runtime active. Start in RuntimeLaunch.</span>
          </div>
          <button id="heavy-new-chat" class="header-btn" onclick="window.serviceHub.getPanel('chat').clearHeavyChat()">New Chat</button>
        </div>
        
        <!-- System Messages (ephemeral, max 5, FIFO) -->
        <div id="heavy-system-messages" class="system-messages-container"></div>
        
        <!-- Messages -->
        <div id="heavy-messages" class="chat-messages">
          <div class="empty-state">
            <p>Start a runtime in RuntimeLaunch to begin chatting</p>
          </div>
        </div>
        
        <!-- Input -->
        <div class="chat-input-area">
          <div class="chat-input-row">
            <textarea id="heavy-input" class="chat-input" placeholder="Start a runtime first..." rows="3" disabled aria-label="Chat message input"></textarea>
            <div class="chat-input-controls">
              <select id="heavy-max-tokens" class="max-tokens-select" title="Max output tokens per request">
                <option value="2048">2k</option>
                <option value="4096" selected>4k</option>
                <option value="8192">8k</option>
                <option value="16384">16k</option>
              </select>
              <button id="heavy-send" class="send-btn" disabled>Send</button>
            </div>
          </div>
        </div>
      </div>
    `;
  }

  /**
   * Render status indicator + gate input based on READY state
   * Status text is clickable to navigate to RuntimeLaunch (except when READY)
   */
  renderStatus() {
    const lamp = document.getElementById('heavy-status-lamp');
    const text = document.getElementById('heavy-status-text');
    const sendBtn = document.getElementById('heavy-send');
    const input = document.getElementById('heavy-input');
    if (!lamp || !text) return;
    
    const state = this.lastStatus?.state || 'STOPPED';
    const activeProfile = this.lastStatus?.active_profile_id || this.lastStatus?.profile_id;
    const healthChecks = this.lastStatus?.health_checks;
    
    // Lamp icons
    const lamps = {
      'STOPPED': '⚪', 'OFF': '⚪',
      'STARTING': '🟡', 'CHECKING': '🟡', 'WARMING': '🟡', 'STOPPING': '🟡',
      'READY': '🟢',
      'ERROR': '🔴'
    };
    lamp.textContent = lamps[state] || '⚪';
    
    // Status text + clickable state
    let statusText = '';
    let isClickable = true;
    
    switch (state) {
      case 'STOPPED':
      case 'OFF':
        statusText = 'No runtime active. Start in RuntimeLaunch.';
        break;
      case 'STARTING':
        statusText = 'Starting… see RuntimeLaunch.';
        break;
      case 'CHECKING':
        statusText = healthChecks
          ? `Health check ${healthChecks.attempted}/${healthChecks.max}… see RuntimeLaunch.`
          : 'Health check… see RuntimeLaunch.';
        break;
      case 'WARMING':
        statusText = 'Warming up… see RuntimeLaunch.';
        break;
      case 'READY':
        statusText = `Ready: ${activeProfile || 'unknown'}`;
        isClickable = false;
        break;
      case 'STOPPING':
        statusText = 'Stopping… see RuntimeLaunch.';
        break;
      case 'ERROR':
        statusText = 'Error. Check RuntimeLaunch.';
        break;
      default:
        statusText = 'No runtime active. Start in RuntimeLaunch.';
        break;
    }
    
    text.textContent = statusText;
    text.classList.toggle('clickable', isClickable);
    
    // IMPORTANT: Gate chat input based on READY state
    const isReady = (state === 'READY');
    const canSend = isReady && !this.isLoading;
    
    if (input) {
      input.disabled = !canSend;
      input.placeholder = isReady 
        ? 'Message... (Enter to send, Shift+Enter for new line)'
        : 'Start a runtime first...';
    }
    if (sendBtn) {
      sendBtn.disabled = !canSend;
    }

    // max_tokens dropdown: only visible for worker-ready models
    const maxTokensEl = document.getElementById('heavy-max-tokens');
    if (maxTokensEl) {
      const workerInfo = isReady ? this._getActiveWorkerInfo() : null;
      maxTokensEl.style.display = workerInfo?.worker_ready ? '' : 'none';
    }
  }

  /**
   * Render messages from panel state
   */
  renderMessages() {
    const container = document.getElementById('heavy-messages');
    if (!container) return;
    
    const state = this.panel.getHeavyState();
    const messages = state.messages || [];
    
    container.innerHTML = '';
    
    if (messages.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <p>Start a runtime in RuntimeLaunch to begin chatting</p>
        </div>
      `;
      return;
    }
    
    messages.forEach(msg => {
      this.appendMessageBubble(msg.role, msg.content, { telemetry: msg.telemetry });
    });
  }

  /**
   * Append message bubble to DOM (pure rendering, no state change)
   * @param {string} role - 'user' | 'assistant' | 'system'
   * @param {string} content - Message text
   * @param {object} options - { telemetry, isLoading }
   */
  appendMessageBubble(role, content, options = {}) {
    const container = document.getElementById('heavy-messages');
    if (!container) return;
    
    // Remove empty state
    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();
    
    const div = document.createElement('div');
    div.className = `message ${role}`;
    
    if (options.isLoading) {
      div.id = 'heavy-loading-message';
      div.innerHTML = `
        <div class="loading">
          <div class="spinner"></div>
          <span>Thinking...</span>
        </div>
      `;
    } else {
      const timestamp = new Date().toLocaleTimeString();
      const icon = role === 'user' ? '👤' : role === 'system' ? '⚠️' : '🐝';
      const label = role === 'user' ? 'You' : role === 'system' ? 'System' : 'Gepetto';
      
      // Extract think block (works on raw content before escaping)
      const { think, rest } = this.extractThinkBlock(content);
      
      let html = `
        <div class="message-header">
          <span>${icon} ${label}</span>
          <span>${timestamp}</span>
        </div>
      `;
      
      // Render collapsible think block if present
      if (think) {
        html += `
          <details class="think-block">
            <summary>💭 Thinking</summary>
            <div class="think-content">${this.escapeHtml(think)}</div>
          </details>
        `;
      }
      
      // Render main content
      html += `<div class="message-content">${this.escapeHtml(rest)}</div>`;
      
      // Telemetry for assistant, Copy button for user and assistant
      if (options.telemetry && role === 'assistant') {
        const t = options.telemetry;
        html += `
          <div class="telemetry">
            <span>⏱️ ${t.time}</span>
            <span>🎫 ${t.tokens}</span>
            <span>🧠 ${t.model || t.engine || '—'}</span>
            <button class="copy-btn" data-copy-target="true">Copy</button>
          </div>
        `;
      } else if (role === 'assistant' || role === 'user') {
        html += `
          <div class="telemetry">
            <button class="copy-btn" data-copy-target="true">Copy</button>
          </div>
        `;
      }
      
      div.innerHTML = html;
      
      // Bind copy button - copies full original content (think + answer)
      const copyBtn = div.querySelector('.copy-btn');
      if (copyBtn) {
        copyBtn.addEventListener('click', () => {
          // Copy original content, not just visible part
          navigator.clipboard.writeText(content).then(() => {
            copyBtn.textContent = 'Copied!';
            setTimeout(() => copyBtn.textContent = 'Copy', 1500);
          });
        });
      }
    }
    
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
  }

  /**
   * Show system message (ephemeral, not persisted)
   * Renders in separate container above chat, max 5 (FIFO)
   * @param {string} content - Message text
   */
  showSystemMessage(content) {
    const container = document.getElementById('heavy-system-messages');
    if (!container) return;
    
    // Create message element
    const div = document.createElement('div');
    div.className = 'system-message';
    
    const timestamp = new Date().toLocaleTimeString();
    div.innerHTML = `
      <span class="system-message-content">${this.escapeHtml(content)}</span>
      <span class="system-message-time">${timestamp}</span>
      <button class="system-message-dismiss" title="Dismiss">✕</button>
    `;
    
    // Bind dismiss button
    const dismissBtn = div.querySelector('.system-message-dismiss');
    if (dismissBtn) {
      dismissBtn.addEventListener('click', () => {
        div.remove();
        this.updateClearAllButton('heavy-system-messages');
      });
    }
    
    // Append
    container.appendChild(div);
    
    // FIFO: Max 5 messages
    while (container.querySelectorAll('.system-message').length > 5) {
      const first = container.querySelector('.system-message');
      if (first) first.remove();
    }
    
    // Update "Clear all" visibility
    this.updateClearAllButton('heavy-system-messages');
  }

  /**
   * Update "Clear all" button visibility (show only when ≥2 messages)
   * @param {string} containerId - Container element ID
   */
  updateClearAllButton(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    
    const messageCount = container.querySelectorAll('.system-message').length;
    let clearBtn = container.querySelector('.system-messages-clear');
    
    if (messageCount >= 2) {
      // Add button if not exists
      if (!clearBtn) {
        clearBtn = document.createElement('button');
        clearBtn.className = 'system-messages-clear';
        clearBtn.textContent = 'Clear all';
        clearBtn.addEventListener('click', () => {
          container.querySelectorAll('.system-message').forEach(el => el.remove());
          clearBtn.remove();
        });
        container.appendChild(clearBtn);
      }
    } else {
      // Remove button if exists
      if (clearBtn) clearBtn.remove();
    }
  }

  // ==========================================================================
  // Event Handlers
  // ==========================================================================

  /**
   * Handle click on status text - navigate to RuntimeLaunch if clickable
   */
  handleStatusClick() {
    const text = document.getElementById('heavy-status-text');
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
   * Resolve the canonical model_id for the currently active runtime profile.
   * Uses RuntimeLaunch's unified profiles (WP 3.3ax) via serviceHub.
   * @returns {string|null} Canonical model_id or null
   */
  getActiveModelId() {
    const s2ProfileId = this.lastStatus?.active_profile_id || this.lastStatus?.profile_id;
    if (!s2ProfileId) return null;
    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
    if (!rtPanel) return null;
    const info = rtPanel.getWorkerInfo(s2ProfileId);
    return info?.model_id || null;
  }

  /**
   * Check if the active model is worker-ready (rendering hint, not routing).
   * @returns {object|null} Unified profile info or null
   */
  _getActiveWorkerInfo() {
    const s2ProfileId = this.lastStatus?.active_profile_id || this.lastStatus?.profile_id;
    if (!s2ProfileId) return null;
    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');
    if (!rtPanel) return null;
    return rtPanel.getWorkerInfo(s2ProfileId);
  }

  /**
   * Handle Send button click.
   * All execution goes through M2 /execute (AD-3.2).
   * UI does NOT decide routing — M2 determines S5 vs S2.
   */
  async handleSend() {
    const input = document.getElementById('heavy-input');
    const sendBtn = document.getElementById('heavy-send');
    
    if (!input || !sendBtn) return;
    
    const message = input.value.trim();
    if (!message) return;
    if (this.isLoading) return;
    
    // Double-check state
    if (this.lastStatus?.state !== 'READY') {
      this.showSystemMessage('⚠️ Spark runtime not ready. Start one in RuntimeLaunch.');
      return;
    }
    
    // Resolve canonical model_id from unified profiles
    const modelId = this.getActiveModelId();
    if (!modelId) {
      this.showSystemMessage('⚠️ Could not resolve active model. Check RuntimeLaunch.');
      return;
    }
    
    // Disable input
    this.isLoading = true;
    input.disabled = true;
    sendBtn.disabled = true;
    
    // Add user message to state + DOM
    this.panel.addHeavyMessage('user', message);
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
      // Each call is an isolated task — no conversation context (WP 3.3a §4.6)
      const maxTokensEl = document.getElementById('heavy-max-tokens');
      const maxTokens = maxTokensEl ? parseInt(maxTokensEl.value) : null;
      const response = await this.m2Client.execute(message, modelId, { maxTokens });
      
      this.removeLoadingMessage();
      
      // Response-type discrimination: termination → WorkerResult, else → Chat
      // This is rendering, not routing (WP 3.3a §4.4)
      if (response.termination) {
        this.handleWorkerResult(response);
      } else if (response.error) {
        this.showSystemMessage(`❌ ${response.error}: ${response.detail || 'Unknown error'}`);
      } else {
        this.handleChatResponse(response);
      }
      
    } catch (e) {
      this.removeLoadingMessage();
      
      if (e.status === 503) {
        this.showSystemMessage('⚠️ M2 service unavailable. Check that services are running.');
      } else {
        this.showSystemMessage(`❌ Error: ${e.message}`);
      }
    } finally {
      this.isLoading = false;
      this.renderStatus();
      input.focus();
    }
  }

  /**
   * Handle S2 chat response (same as before, through M2 forward)
   * @param {object} response - S2 chat response
   */
  handleChatResponse(response) {
    if (response.context_trimmed) {
      const dropped = response.messages_dropped || '?';
      this.showSystemMessage(`⚠️ Context trimmed — ${dropped} message${dropped !== 1 ? 's' : ''} dropped`);
    }
    
    const telemetry = this.formatTelemetry(response);
    const content = response.content || response.final_answer || '(empty response)';
    this.panel.addHeavyMessage('assistant', content, telemetry);
    this.appendMessageBubble('assistant', content, { telemetry });
  }

  /**
   * Handle WorkerResult from S5 via M2.
   * Rich rendering with tool call log, termination badge, worker telemetry.
   * @param {object} result - WorkerResult object (WP 3.1 §3.7)
   */
  handleWorkerResult(result) {
    const content = result.final_answer || '';
    const telemetry = this.formatWorkerTelemetry(result);
    
    // Store in panel state (use final_answer as content)
    this.panel.addHeavyMessage('assistant', content || '(no answer)', telemetry);
    
    // Render worker-specific bubble
    this.appendWorkerResultBubble(result);
  }

  /**
   * Render a WorkerResult as a rich message bubble (WP 3.3a §4.5).
   * @param {object} result - WorkerResult
   */
  appendWorkerResultBubble(result) {
    const container = document.getElementById('heavy-messages');
    if (!container) return;
    
    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();
    
    const div = document.createElement('div');
    div.className = 'message assistant worker-result';
    
    const timestamp = new Date().toLocaleTimeString();
    const termBadge = this.getTerminationBadge(result.termination);
    const wallTime = result.total_wall_clock_ms
      ? (result.total_wall_clock_ms / 1000).toFixed(1) + 's'
      : '—';
    
    let html = `
      <div class="message-header">
        <span>\u{1F41D} Gepetto Worker</span>
        <span>${timestamp}</span>
      </div>
    `;
    
    // Think blocks (collapsible)
    if (result.think_block_count > 0) {
      const thinkContent = result.think_blocks?.length
        ? result.think_blocks.map(b => this.escapeHtml(b)).join('\n---\n')
        : `${result.think_block_count} blocks (${result.think_block_chars_total || 0} chars)`;
      html += `
        <details class="think-block">
          <summary>\u{1F4AD} Thinking (${result.think_block_count} blocks)</summary>
          <div class="think-content">${thinkContent}</div>
        </details>
      `;
    }
    
    // Tool call log (collapsible, aggressively truncated)
    if (result.tool_call_log?.length > 0) {
      const toolLines = result.tool_call_log.map(tc => {
        const name = tc.tool_name || tc.name || 'unknown';
        const args = this.truncateToolArgs(tc.arguments || tc.args || {});
        const status = tc.status || tc.result?.status || '—';
        return `<div class="tool-call-entry">
          <span class="tool-name">${this.escapeHtml(name)}</span>
          <span class="tool-args">${this.escapeHtml(args)}</span>
          <span class="tool-status">${this.escapeHtml(status)}</span>
        </div>`;
      }).join('');
      
      html += `
        <details class="tool-call-log">
          <summary>\u{1F527} Tool Calls (${result.tool_call_log.length})</summary>
          <div class="tool-call-list">${toolLines}</div>
        </details>
      `;
    }
    
    // Final answer or error
    if (result.final_answer) {
      const { think, rest } = this.extractThinkBlock(result.final_answer);
      if (think && result.think_block_count === 0) {
        html += `
          <details class="think-block">
            <summary>\u{1F4AD} Thinking</summary>
            <div class="think-content">${this.escapeHtml(think)}</div>
          </details>
        `;
      }
      html += `<div class="message-content">${this.escapeHtml(rest || result.final_answer)}</div>`;
    } else {
      html += `<div class="message-content worker-error">
        \u{26A0}\u{FE0F} Worker could not complete the task<br>
        <strong>${this.escapeHtml(result.termination)}</strong>
        ${result.error ? ': ' + this.escapeHtml(result.error) : ''}
      </div>`;
    }
    
    // Telemetry
    html += `
      <div class="telemetry">
        <span>\u{23F1} ${wallTime}</span>
        <span>\u{1F527} ${result.total_tool_calls || 0} calls \u{00B7} ${result.total_turns || 0} turns</span>
        <span>${termBadge} ${this.escapeHtml(result.termination || '—')}</span>
        <span>\u{1F9E0} ${this.escapeHtml(result.model_profile || '—')}</span>
        <button class="copy-btn" data-copy-target="true">Copy</button>
      </div>
    `;
    
    div.innerHTML = html;
    
    // Bind copy button
    const copyBtn = div.querySelector('.copy-btn');
    if (copyBtn) {
      const copyContent = result.final_answer || result.error || '';
      copyBtn.addEventListener('click', () => {
        navigator.clipboard.writeText(copyContent).then(() => {
          copyBtn.textContent = 'Copied!';
          setTimeout(() => copyBtn.textContent = 'Copy', 1500);
        });
      });
    }
    
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
  }

  /**
   * Show loading indicator with elapsed timer (WP 3.3a AP-6).
   */
  showWorkerLoading() {
    const container = document.getElementById('heavy-messages');
    if (!container) return;
    
    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();
    
    const div = document.createElement('div');
    div.className = 'message assistant';
    div.id = 'heavy-loading-message';
    
    const startTime = Date.now();
    div.innerHTML = `
      <div class="loading worker-loading">
        <div class="spinner"></div>
        <span>\u{1F41D} Worker executing task... <span id="worker-elapsed">[0s]</span></span>
      </div>
    `;
    
    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
    
    // Update elapsed timer every second
    this.loadingTimerInterval = setInterval(() => {
      const elapsed = Math.floor((Date.now() - startTime) / 1000);
      const el = document.getElementById('worker-elapsed');
      if (el) el.textContent = `[${elapsed}s]`;
    }, 1000);
  }

  /**
   * Remove loading message and stop elapsed timer.
   */
  removeLoadingMessage() {
    if (this.loadingTimerInterval) {
      clearInterval(this.loadingTimerInterval);
      this.loadingTimerInterval = null;
    }
    const loading = document.getElementById('heavy-loading-message');
    if (loading) loading.remove();
  }

  /**
   * Truncate tool arguments for display (no JSON blobs).
   * @param {object|string} args - Tool arguments
   * @returns {string} Short summary
   */
  truncateToolArgs(args) {
    if (typeof args === 'string') {
      return args.length > 80 ? args.substring(0, 77) + '…' : args;
    }
    if (typeof args === 'object') {
      const entries = Object.entries(args);
      if (entries.length === 0) return '(no args)';
      return entries.map(([k, v]) => {
        const val = String(v);
        return `${k}: ${val.length > 40 ? val.substring(0, 37) + '…' : val}`;
      }).join(', ');
    }
    return String(args);
  }

  /**
   * Get termination badge emoji.
   * @param {string} termination - WorkerResult termination type
   * @returns {string} Badge emoji
   */
  getTerminationBadge(termination) {
    const badges = {
      'final_answer': '\u2705',
      'max_turns': '\u26A0\uFE0F',
      'stagnation': '\u{1F504}',
      'llm_error': '\u274C',
      'preflight_failed': '\u{1F6AB}',
      'context_budget_mismatch': '\u{1F6AB}',
      'context_limit': '\u26A0\uFE0F',
      'finish_length': '\u26A0\uFE0F',
    };
    return badges[termination] || '\u2753';
  }

  /**
   * Format worker telemetry for state storage.
   * @param {object} result - WorkerResult
   * @returns {object} Telemetry object
   */
  formatWorkerTelemetry(result) {
    const wallTime = result.total_wall_clock_ms
      ? (result.total_wall_clock_ms / 1000).toFixed(1) + 's'
      : '—';
    return {
      time: wallTime,
      tokens: `${result.messages_array_tokens_final || '—'} ctx`,
      model: result.model_profile || '—',
      turns: result.total_turns || 0,
      tool_calls: result.total_tool_calls || 0,
      termination: result.termination || '—',
    };
  }

  // ==========================================================================
  // Utilities
  // ==========================================================================

  /**
   * Format telemetry for display
   * @param {object} data - Response with timing/tokens
   * @returns {object} { time, tokens, model }
   */
  formatTelemetry(data) {
    // --- Timing ---
    let timeStr = '—';
    if (data.timing?.latency_ms) {
      const secs = (data.timing.latency_ms / 1000).toFixed(1);
      timeStr = `${secs}s`;
      if (data.timing.first_token_ms) {
        timeStr += ` (ttft: ${(data.timing.first_token_ms / 1000).toFixed(1)}s)`;
      }
    }

    // --- Tokens (tolerant: total_tokens || total) ---
    let tokenStr = '—';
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
    const modelId = data.engine_used || data.engine || data.model || '—';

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
