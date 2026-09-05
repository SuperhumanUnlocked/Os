/*
---
Header_Standard: "V1.4"
Title: "Chat View Renderer Mixin"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatViewRenderer"
FilePath: "Gepetto/EC/ui/js/panels/chat-view-renderer.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Pure rendering mixin for ChatView. DOM rendering, status bar, message bubbles, system messages. Ollama-aware via Panel-API."
DocID: "d4e5f6a7b8c9012304050607080910r1"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// ARCHITECTURE:
// - Mixin for ChatView (Object.assign pattern)
// - Pure rendering — no state management, no business logic
// - All methods have access to ChatView instance via `this`
// - DOM-IDs: chat-* (unified, no heavy-/ollama- prefix)
// - IC-6: Runtime badge in status bar
// - Ollama-awareness via rtPanel.getActiveRuntime()

const ChatViewRenderer = {

  render() {
    return `
      <div id="chat-view" class="chat-view">
        <!-- Combined Status Bar + New Chat (single row) -->
        <div id="chat-status-bar" class="status-bar status-bar-with-action">
          <div class="status-bar-left">
            <span id="chat-status-lamp" class="status-lamp">\u26AA</span>
            <span id="chat-runtime-badge" class="runtime-badge" style="display:none"></span>
            <span id="chat-status-text" class="status-text">No runtime active. Start in RuntimeLaunch.</span>
          </div>
          <button id="chat-new-chat" class="header-btn" onclick="window.serviceHub.getPanel('chat').clearChat()">New Chat</button>
        </div>

        <!-- System Messages (ephemeral, max 5, FIFO) -->
        <div id="chat-system-messages" class="system-messages-container"></div>

        <!-- Messages -->
        <div id="chat-messages" class="chat-messages">
          <div class="empty-state">
            <p>Start a runtime in RuntimeLaunch to begin chatting</p>
          </div>
        </div>

        <!-- Input -->
        <div class="chat-input-area">
          <div class="chat-input-row">
            <textarea id="chat-input" class="chat-input" placeholder="Start a runtime first..." rows="3" disabled aria-label="Chat message input"></textarea>
            <div class="chat-input-controls">
              <select id="chat-max-tokens" class="max-tokens-select" title="Max output tokens per request">
                <option value="2048">2k</option>
                <option value="4096" selected>4k</option>
                <option value="8192">8k</option>
                <option value="16384">16k</option>
              </select>
              <button id="chat-send" class="send-btn" disabled>Send</button>
            </div>
          </div>
        </div>
      </div>
    `;
  },

  /**
   * Render status indicator + gate input based on readiness.
   * Ollama-aware: uses rtPanel.getActiveRuntime() for runtime detection.
   * Status text is clickable to navigate to RuntimeLaunch (except when READY).
   * IC-6: Runtime badge shows active runtime type.
   */
  renderStatus() {
    const lamp = document.getElementById('chat-status-lamp');
    const text = document.getElementById('chat-status-text');
    const sendBtn = document.getElementById('chat-send');
    const input = document.getElementById('chat-input');
    const runtimeBadge = document.getElementById('chat-runtime-badge');
    if (!lamp || !text) return;

    const rtPanel = window.serviceHub?.getPanel?.('runtime-launch');

    // Derive state from own polling data; both lanes converge on
    // `active_runtime` and `active_profile_id` (Ollama wrapper synthesizes
    // active_runtime explicitly, see chat-view.js pollStatus).
    const state = this.lastStatus?.state || 'OFF';
    const isOllama = this.lastStatus?.active_runtime === 'ollama';
    let activeProfile, healthChecks;

    if (isOllama) {
      activeProfile = rtPanel?.getActiveModelId?.(this.panel.slotId) || 'Ollama';
    } else {
      activeProfile = this.lastStatus?.active_profile_id;
      healthChecks = this.lastStatus?.health_checks;
    }

    const lamps = {
      'STOPPED': '\u26AA', 'OFF': '\u26AA',
      'STARTING': '\u{1F7E1}', 'CHECKING': '\u{1F7E1}', 'WARMING': '\u{1F7E1}', 'STOPPING': '\u{1F7E1}',
      'READY': '\u{1F7E2}',
      'ERROR': '\u{1F534}'
    };
    lamp.textContent = lamps[state] || '\u26AA';

    // BL-143 AP-X (smoke finding 2): the load indicator blinks again.
    //
    // It reads the BACKEND lifecycle state and nothing else. WO-9b retired the
    // derived UI states this used to key off, and the blink went with them --
    // so the fix is not to bring a derived state back but to key the animation
    // on the three states the Router actually emits while a runtime is coming
    // up. READY is steady on; everything else is off. No new poll: `state`
    // arrives on the store snapshot this render already runs from.
    const LOADING_STATES = ['STARTING', 'CHECKING', 'WARMING'];
    lamp.classList.toggle('lamp-loading', LOADING_STATES.includes(state));
    lamp.classList.toggle('lamp-steady', state === 'READY');

    let statusText = '';
    let isClickable = true;

    switch (state) {
      case 'STOPPED':
      case 'OFF':
        statusText = 'No runtime active. Start in RuntimeLaunch.';
        break;
      case 'STARTING':
        statusText = 'Starting\u2026 see RuntimeLaunch.';
        break;
      case 'CHECKING':
        statusText = healthChecks
          ? `Health check ${healthChecks.attempted}/${healthChecks.max}\u2026 see RuntimeLaunch.`
          : 'Health check\u2026 see RuntimeLaunch.';
        break;
      case 'WARMING':
        statusText = 'Warming up\u2026 see RuntimeLaunch.';
        break;
      case 'READY':
        statusText = `Ready: ${activeProfile || 'unknown'}`;
        isClickable = false;
        break;
      case 'STOPPING':
        statusText = 'Stopping\u2026 see RuntimeLaunch.';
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

    // Gate chat input from own polled status, not stale rtPanel
    const isReady = state === 'READY';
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

    // max_tokens dropdown: only visible for worker-ready models (not Ollama)
    const maxTokensEl = document.getElementById('chat-max-tokens');
    if (maxTokensEl) {
      const workerInfo = isReady ? this._getActiveWorkerInfo() : null;
      maxTokensEl.style.display = workerInfo?.worker_ready ? '' : 'none';
    }

    // Runtime badge (IC-6) — derive from own status
    if (runtimeBadge) {
      let runtimeType = null;
      if (isOllama) {
        runtimeType = 'ollama';
      } else if (state !== 'OFF' && state !== 'STOPPED') {
        const pid = this.lastStatus?.active_profile_id || '';
        runtimeType = pid.startsWith('trt-') ? 'tensorrt' : 'vllm';
      }
      if (runtimeType) {
        const labels = { ollama: 'Ollama', vllm: 'vLLM', tensorrt: 'TRT-LLM' };
        runtimeBadge.textContent = labels[runtimeType] || runtimeType;
        runtimeBadge.style.display = '';
      } else {
        runtimeBadge.style.display = 'none';
      }
    }
  },

  /**
   * Render messages from panel state
   */
  renderMessages() {
    const container = document.getElementById('chat-messages');
    if (!container) return;

    const state = this.panel.getState();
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
      // Forward the persisted kind so worker turns keep their color on reload.
      this.appendMessageBubble(msg.role, msg.content, { kind: msg.kind });
    });
  },

  /**
   * Append message bubble to DOM (pure rendering, no state change)
   * @param {string} role - 'user' | 'assistant' | 'system'
   * @param {string} content - Message text
   * @param {object} options - { telemetry, isLoading }
   */
  appendMessageBubble(role, content, options = {}) {
    const container = document.getElementById('chat-messages');
    if (!container) return;

    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();

    const div = document.createElement('div');
    // Reload-stable worker color. COLOR CLASS ONLY — the rich worker
    // bubble (header/telemetry/details) is deliberately NOT reconstructed.
    div.className = `message ${role}${options.kind === 'worker' ? ' worker-result' : ''}`;

    if (options.isLoading) {
      div.id = 'chat-loading-message';
      div.innerHTML = `
        <div class="loading">
          <div class="spinner"></div>
          <span>Thinking...</span>
        </div>
      `;
    } else {
      const timestamp = new Date().toLocaleTimeString();
      const icon = role === 'user' ? '\u{1F464}' : role === 'system' ? '\u26A0\uFE0F' : '\u{1F41D}';
      const label = role === 'user' ? 'You' : role === 'system' ? 'System' : 'Gepetto';

      // Extract think block (works on raw content before escaping)
      const { think, rest } = this.extractThinkBlock(content);

      let html = `
        <div class="message-header">
          <span>${icon} ${label}</span>
          <span>${timestamp}</span>
        </div>
      `;

      if (think) {
        html += `
          <details class="think-block">
            <summary>\u{1F4AD} Thinking</summary>
            <div class="think-content">${this.escapeHtml(think)}</div>
          </details>
        `;
      }

      html += `<div class="message-content">${this.escapeHtml(rest)}</div>`;

      // Telemetry for assistant (ephemeral), Copy button for user and assistant
      if (options.telemetry && role === 'assistant') {
        const t = options.telemetry;
        html += `
          <div class="telemetry">
            <span>\u23F1\uFE0F ${t.time}</span>
            <span>\u{1F3AB} ${t.tokens}</span>
            <span>\u{1F9E0} ${t.model || t.engine || '\u2014'}</span>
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
          navigator.clipboard.writeText(content).then(() => {
            copyBtn.textContent = 'Copied!';
            setTimeout(() => copyBtn.textContent = 'Copy', 1500);
          });
        });
      }
    }

    container.appendChild(div);
    container.scrollTop = container.scrollHeight;
  },

  /**
   * Show system message (ephemeral, not persisted)
   * Renders in separate container above chat, max 5 (FIFO)
   * @param {string} content - Message text
   */
  showSystemMessage(content) {
    const container = document.getElementById('chat-system-messages');
    if (!container) return;

    const div = document.createElement('div');
    div.className = 'system-message';

    const timestamp = new Date().toLocaleTimeString();
    div.innerHTML = `
      <span class="system-message-content">${this.escapeHtml(content)}</span>
      <span class="system-message-time">${timestamp}</span>
      <button class="system-message-dismiss" title="Dismiss">\u2715</button>
    `;

    const dismissBtn = div.querySelector('.system-message-dismiss');
    if (dismissBtn) {
      dismissBtn.addEventListener('click', () => {
        div.remove();
        this.updateClearAllButton('chat-system-messages');
      });
    }

    container.appendChild(div);

    // FIFO: Max 5 messages
    while (container.querySelectorAll('.system-message').length > 5) {
      const first = container.querySelector('.system-message');
      if (first) first.remove();
    }

    this.updateClearAllButton('chat-system-messages');
  },

  /**
   * Update "Clear all" button visibility (show only when >= 2 messages)
   * @param {string} containerId - Container element ID
   */
  updateClearAllButton(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;

    const messageCount = container.querySelectorAll('.system-message').length;
    let clearBtn = container.querySelector('.system-messages-clear');

    if (messageCount >= 2) {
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
      if (clearBtn) clearBtn.remove();
    }
  },

  /**
   * Remove loading message and stop elapsed timer.
   */
  removeLoadingMessage() {
    if (this.loadingTimerInterval) {
      clearInterval(this.loadingTimerInterval);
      this.loadingTimerInterval = null;
    }
    const loading = document.getElementById('chat-loading-message');
    if (loading) loading.remove();
  },

};
