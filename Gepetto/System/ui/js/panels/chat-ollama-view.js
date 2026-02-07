/*
---
Header_Standard: "V1.4"
Title: "Chat Ollama View"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatOllamaView"
FilePath: "Gepetto/System/ui/js/panels/chat-ollama-view.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Ollama segment view for ChatPanel. Manages model selection, message rendering, send/receive via RouterClient."
DocID: "f6a7b8c9d0e1234506070809101112f6"
Visibility: "Visible"
Calls: []
DependsOn: []
---
*/
// GUARDRAILS:
// - No document.querySelector in constructor (only in activate after render)
// - Event handlers bound once, stored for removal
// - Does NOT manage storage (ChatPanel does)
// - Gets state/messages from parent panel

class ChatOllamaView {
  /**
   * @param {ChatPanel} panel - Parent panel for state access and callbacks
   */
  constructor(panel) {
    this.panel = panel;
    this.routerClient = new RouterClient();
    
    // Bound handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundModelChangeHandler = null;
    
    // Models cache
    this.models = [];
    
    // Loading state (local, not persisted)
    this.isLoading = false;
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
    this.boundModelChangeHandler = this.handleModelChange.bind(this);
    
    const sendBtn = document.getElementById('ollama-send');
    const input = document.getElementById('ollama-input');
    const selector = document.getElementById('ollama-model-selector');
    
    if (sendBtn) sendBtn.addEventListener('click', this.boundSendHandler);
    if (input) input.addEventListener('keydown', this.boundKeyHandler);
    if (selector) selector.addEventListener('change', this.boundModelChangeHandler);
    
    // Load models, then restore selection
    this.loadModels().then(() => {
      this.restoreModelSelection();
    });
    
    // Render messages from state
    this.renderMessages();
  }

  /**
   * Deactivate view (called when switching away)
   * Remove all event listeners
   */
  deactivate() {
    const sendBtn = document.getElementById('ollama-send');
    const input = document.getElementById('ollama-input');
    const selector = document.getElementById('ollama-model-selector');
    
    if (this.boundSendHandler && sendBtn) {
      sendBtn.removeEventListener('click', this.boundSendHandler);
    }
    if (this.boundKeyHandler && input) {
      input.removeEventListener('keydown', this.boundKeyHandler);
    }
    if (this.boundModelChangeHandler && selector) {
      selector.removeEventListener('change', this.boundModelChangeHandler);
    }
    
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundModelChangeHandler = null;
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
      <div id="ollama-view" class="chat-view">
        <!-- Header -->
        <div class="chat-header">
          <select id="ollama-model-selector" class="model-selector" aria-label="Select Ollama model">
            <option value="">Loading models...</option>
          </select>
          <button id="ollama-new-chat" class="header-btn" onclick="window.serviceHub.getPanel('chat').clearOllamaChat()">New Chat</button>
        </div>
        
        <!-- System Messages (ephemeral, max 5, FIFO) -->
        <div id="ollama-system-messages" class="system-messages-container"></div>
        
        <!-- Messages -->
        <div id="ollama-messages" class="chat-messages">
          <div class="empty-state">
            <p>Select a model and start chatting</p>
          </div>
        </div>
        
        <!-- Input -->
        <div class="chat-input-area">
          <textarea id="ollama-input" class="chat-input" placeholder="Message... (Enter to send, Shift+Enter for new line)" rows="3" aria-label="Chat message input"></textarea>
          <button id="ollama-send" class="send-btn">Send</button>
        </div>
      </div>
    `;
  }

  /**
   * Render messages from panel state
   */
  renderMessages() {
    const container = document.getElementById('ollama-messages');
    if (!container) return;
    
    const state = this.panel.getOllamaState();
    const messages = state.messages || [];
    
    container.innerHTML = '';
    
    if (messages.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <p>Select a model and start chatting</p>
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
    const container = document.getElementById('ollama-messages');
    if (!container) return;
    
    // Remove empty state
    const emptyState = container.querySelector('.empty-state');
    if (emptyState) emptyState.remove();
    
    const div = document.createElement('div');
    div.className = `message ${role}`;
    
    if (options.isLoading) {
      div.id = 'ollama-loading-message';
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
   * Remove loading message
   */
  removeLoadingMessage() {
    const loading = document.getElementById('ollama-loading-message');
    if (loading) loading.remove();
  }

  /**
   * Show system message (ephemeral, not persisted)
   * Renders in separate container above chat, max 5 (FIFO)
   * @param {string} content - Message text
   */
  showSystemMessage(content) {
    const container = document.getElementById('ollama-system-messages');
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
        this.updateClearAllButton('ollama-system-messages');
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
    this.updateClearAllButton('ollama-system-messages');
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
  // Models
  // ==========================================================================

  /**
   * Load models from Router API
   */
  async loadModels() {
    const selector = document.getElementById('ollama-model-selector');
    if (!selector) return;
    
    try {
      const data = await this.routerClient.getOllamaModels();
      this.models = data.models || [];
      
      selector.innerHTML = '';
      
      if (this.models.length === 0) {
        selector.innerHTML = '<option value="">No models available</option>';
        return;
      }
      
      this.models.forEach(m => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = m.display_name || m.id;
        selector.appendChild(opt);
      });
    } catch (e) {
      selector.innerHTML = '<option value="">Failed to load models</option>';
      console.warn('[OllamaView] Failed to load models:', e);
    }
  }

  /**
   * Restore model selection from state
   */
  restoreModelSelection() {
    const selector = document.getElementById('ollama-model-selector');
    if (!selector) return;
    
    const state = this.panel.getOllamaState();
    const savedModel = state.model;
    
    if (savedModel) {
      const exists = Array.from(selector.options).some(opt => opt.value === savedModel);
      if (exists) {
        selector.value = savedModel;
        return;
      }
    }
    
    // Fallback: first available
    if (selector.options.length > 0 && selector.options[0].value) {
      selector.value = selector.options[0].value;
      this.panel.setOllamaModel(selector.value);
    }
  }

  // ==========================================================================
  // Event Handlers
  // ==========================================================================

  /**
   * Handle model selector change
   */
  handleModelChange() {
    const selector = document.getElementById('ollama-model-selector');
    if (selector && selector.value) {
      const state = this.panel.getOllamaState();
      const previousModel = state.model;

      this.panel.setOllamaModel(selector.value);

      if (previousModel && previousModel !== selector.value) {
        this.panel.clearOllamaChat();
      }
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
   * Handle Send button click
   */
  async handleSend() {
    const input = document.getElementById('ollama-input');
    const sendBtn = document.getElementById('ollama-send');
    const selector = document.getElementById('ollama-model-selector');
    
    if (!input || !sendBtn || !selector) return;
    
    const message = input.value.trim();
    const modelId = selector.value;
    
    if (!message || !modelId) return;
    if (this.isLoading) return;
    
    // Disable input
    this.isLoading = true;
    input.disabled = true;
    sendBtn.disabled = true;
    
    // Add user message to state + DOM
    this.panel.addOllamaMessage('user', message);
    this.appendMessageBubble('user', message);
    
    input.value = '';
    
    // Show loading
    this.appendMessageBubble('assistant', 'Thinking...', { isLoading: true });
    
    try {
      const state = this.panel.getOllamaState();
      const response = await this.routerClient.ollamaChat({
        model: modelId,
        messages: state.messages.map(m => ({ role: m.role, content: m.content })),
        temperature: 0.7,
        max_tokens: 2048
      });
      
      this.removeLoadingMessage();
      
      // Format telemetry
      const telemetry = this.formatTelemetry(response);
      
      // Add assistant message to state + DOM
      this.panel.addOllamaMessage('assistant', response.content, telemetry);
      this.appendMessageBubble('assistant', response.content, { telemetry });
      
    } catch (e) {
      this.removeLoadingMessage();
      this.showSystemMessage(`Error: ${e.message}`);
    } finally {
      this.isLoading = false;
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
    }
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
