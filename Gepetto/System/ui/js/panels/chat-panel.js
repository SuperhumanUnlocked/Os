// Gepetto/system/ui/js/panels/chat-panel.js
// Chat panel with full LLM interaction (Phase 2)
// Features: Model dropdown, Send, Copy, Telemetry, Pending shortcut, Persistence
// Version: 2.9.1-wp3

// ============================================================================
// Storage Constants
// ============================================================================
const CHAT_STORAGE_KEY = 'gepetto.chat.messages';
const MAX_MESSAGES = 200;

class ChatPanel {
  constructor() {
    this.id = 'chat';
    this.title = 'Chat';
    this.messages = []; // LLM history (user + assistant ONLY, no system)
    this.selectedEngineId = null; // Persisted model selection
    this.routerClient = new RouterClient();
    
    // Bound event handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundNewChatHandler = null;
    this.boundPendingShortcutHandler = null;
    this.boundModelChangeHandler = null;
  }

  // ==========================================================================
  // Lifecycle Methods
  // ==========================================================================

  /**
   * Initialize panel (called once on registration)
   * Loads state from localStorage, NO DOM rendering here
   */
  init() {
    this.loadMessages();
  }

  /**
   * Activate panel (called when panel becomes visible)
   * Attaches event listeners, loads models, renders from state
   */
  activate() {
    // Attach event listeners with bound functions
    this.boundSendHandler = this.handleSend.bind(this);
    this.boundKeyHandler = this.handleKeydown.bind(this);
    this.boundNewChatHandler = this.handleNewChat.bind(this);
    this.boundPendingShortcutHandler = this.handlePendingShortcut.bind(this);
    this.boundModelChangeHandler = this.handleModelChange.bind(this);
    
    const sendBtn = document.getElementById('chat-send');
    const input = document.getElementById('chat-input');
    const newChatBtn = document.getElementById('chat-new-chat');
    const pendingBtn = document.getElementById('chat-pending-shortcut');
    const selector = document.getElementById('chat-model-selector');
    
    if (sendBtn) sendBtn.addEventListener('click', this.boundSendHandler);
    if (input) input.addEventListener('keydown', this.boundKeyHandler);
    if (newChatBtn) newChatBtn.addEventListener('click', this.boundNewChatHandler);
    if (pendingBtn) pendingBtn.addEventListener('click', this.boundPendingShortcutHandler);
    if (selector) selector.addEventListener('change', this.boundModelChangeHandler);
    
    // Load models, then restore selection
    this.loadModels().then(() => {
      this.restoreModelSelection();
    });
    
    // Render chat from persisted state (single render point!)
    this.renderFromState();
  }

  /**
   * Deactivate panel (called when switching away)
   * Removes event listeners to prevent leaks
   * Note: "Thinking..." bubble is ephemeral and will disappear on tab switch
   *       This is intentional - Send button stays disabled during request
   */
  deactivate() {
    const sendBtn = document.getElementById('chat-send');
    const input = document.getElementById('chat-input');
    const newChatBtn = document.getElementById('chat-new-chat');
    const pendingBtn = document.getElementById('chat-pending-shortcut');
    const selector = document.getElementById('chat-model-selector');
    
    if (this.boundSendHandler && sendBtn) {
      sendBtn.removeEventListener('click', this.boundSendHandler);
      this.boundSendHandler = null;
    }
    
    if (this.boundKeyHandler && input) {
      input.removeEventListener('keydown', this.boundKeyHandler);
      this.boundKeyHandler = null;
    }
    
    if (this.boundNewChatHandler && newChatBtn) {
      newChatBtn.removeEventListener('click', this.boundNewChatHandler);
      this.boundNewChatHandler = null;
    }
    
    if (this.boundPendingShortcutHandler && pendingBtn) {
      pendingBtn.removeEventListener('click', this.boundPendingShortcutHandler);
      this.boundPendingShortcutHandler = null;
    }
    
    if (this.boundModelChangeHandler && selector) {
      selector.removeEventListener('change', this.boundModelChangeHandler);
      this.boundModelChangeHandler = null;
    }
  }

  /**
   * Render panel content (HTML template)
   * @returns {string} HTML content
   */
  render() {
    return `
      <div id="chat-panel">
        <!-- Panel Header -->
        <div class="chat-header">
          <select id="chat-model-selector" class="model-selector">
            <option value="">Loading models...</option>
          </select>
          <button id="chat-new-chat" class="header-btn">New Chat</button>
          <button id="chat-pending-shortcut" class="header-btn">➤ Pending</button>
        </div>
        
        <!-- Messages Area -->
        <div id="chat-messages" class="chat-messages">
          <div class="empty-state">
            <p>Select a model and start chatting</p>
          </div>
        </div>
        
        <!-- Input Area -->
        <div class="chat-input-area">
          <textarea id="chat-input" class="chat-input" placeholder="Message... (Enter to send, Shift+Enter for new line)" rows="3"></textarea>
          <button id="chat-send" class="send-btn">Send</button>
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // Persistence Methods
  // ==========================================================================

  /**
   * Load messages from localStorage (state only, NO DOM rendering)
   */
  loadMessages() {
    try {
      const raw = localStorage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return;
      
      const data = JSON.parse(raw);
      this.messages = data.messages || [];
      this.selectedEngineId = data.selectedEngineId || null;
      
      // Message cap: keep newest
      if (this.messages.length > MAX_MESSAGES) {
        this.messages = this.messages.slice(-MAX_MESSAGES);
      }
    } catch (e) {
      console.warn('[ChatPanel] Failed to load messages:', e);
      localStorage.removeItem(CHAT_STORAGE_KEY);
      this.messages = [];
      this.selectedEngineId = null;
    }
  }

  /**
   * Save messages to localStorage
   * @param {boolean} isRetry - Internal flag for quota retry (max 1)
   */
  saveMessages(isRetry = false) {
    try {
      // Message cap before saving (keep newest)
      if (this.messages.length > MAX_MESSAGES) {
        this.messages = this.messages.slice(-MAX_MESSAGES);
      }
      
      const data = {
        messages: this.messages,
        selectedEngineId: this.selectedEngineId,
        timestamp: Date.now()
      };
      localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(data));
    } catch (e) {
      if (e.name === 'QuotaExceededError' && !isRetry) {
        // 1 Retry: trim oldest 20 messages (keep newest)
        console.warn('[ChatPanel] Storage quota exceeded, trimming messages');
        this.messages = this.messages.slice(-Math.max(0, MAX_MESSAGES - 20));
        this.saveMessages(true);
      } else {
        // Retry failed or other error: clear and warn
        console.warn('[ChatPanel] Storage failed, clearing:', e);
        localStorage.removeItem(CHAT_STORAGE_KEY);
      }
    }
  }

  /**
   * Render chat UI from this.messages state
   * Single point for initial DOM rendering (prevents double-render)
   */
  renderFromState() {
    const messagesContainer = document.getElementById('chat-messages');
    
    // Null guard: DOM might not exist yet
    if (!messagesContainer) {
      console.warn('[ChatPanel] Messages container not found, skipping render');
      return;
    }
    
    // Clear DOM
    messagesContainer.innerHTML = '';
    
    if (this.messages.length === 0) {
      messagesContainer.innerHTML = `
        <div class="empty-state">
          <p>Select a model and start chatting</p>
        </div>
      `;
      return;
    }
    
    // Render all messages from state (appendMessage is pure, no side effects)
    this.messages.forEach(msg => {
      this.appendMessage(msg.role, msg.content);
    });
  }

  /**
   * Restore model selection from persisted state
   * Includes existence check with fallback to first available
   */
  restoreModelSelection() {
    const selector = document.getElementById('chat-model-selector');
    
    // Null guard: selector might not exist
    if (!selector) return;
    
    const options = Array.from(selector.options);
    
    // Guard: no options loaded yet
    if (options.length === 0 || (options.length === 1 && !options[0].value)) {
      return;
    }
    
    // No persisted selection
    if (!this.selectedEngineId) {
      // Set state to current selector value
      this.selectedEngineId = selector.value;
      return;
    }
    
    // Check if persisted model still exists
    const exists = options.some(opt => opt.value === this.selectedEngineId && !opt.disabled);
    
    if (exists) {
      selector.value = this.selectedEngineId;
    } else {
      // Fallback: first available (non-disabled) model
      const firstAvailable = options.find(opt => opt.value && !opt.disabled);
      if (firstAvailable) {
        selector.value = firstAvailable.value;
        this.selectedEngineId = firstAvailable.value;
      }
    }
  }

  /**
   * Handle model selector change - update state
   */
  handleModelChange() {
    const selector = document.getElementById('chat-model-selector');
    if (selector) {
      this.selectedEngineId = selector.value;
      // Save immediately so model selection persists
      this.saveMessages();
    }
  }

  // ==========================================================================
  // Model Loading
  // ==========================================================================

  /**
   * Load models from Router and populate dropdown
   */
  async loadModels() {
    const selector = document.getElementById('chat-model-selector');
    if (!selector) return;
    
    try {
      const data = await this.routerClient.listModels();
      const engines = data.engines || [];
      
      selector.innerHTML = '';
      
      // Check if backend provides 'available' and 'primary' fields
      const hasAvailableField = engines.length > 0 && 'available' in engines[0];
      
      if (hasAvailableField) {
        // Use optgroups: Primary, Other, Unavailable
        const primary = engines.filter(e => e.primary && e.available);
        const other = engines.filter(e => !e.primary && e.available);
        const unavailable = engines.filter(e => !e.available);
        
        if (primary.length > 0) {
          const group = document.createElement('optgroup');
          group.label = '★ Primary';
          primary.forEach(e => {
            const opt = document.createElement('option');
            opt.value = e.id;
            opt.textContent = e.display_name || e.id;
            group.appendChild(opt);
          });
          selector.appendChild(group);
        }
        
        if (other.length > 0) {
          const group = document.createElement('optgroup');
          group.label = '▷ Other';
          other.forEach(e => {
            const opt = document.createElement('option');
            opt.value = e.id;
            opt.textContent = e.display_name || e.id;
            group.appendChild(opt);
          });
          selector.appendChild(group);
        }
        
        if (unavailable.length > 0) {
          const group = document.createElement('optgroup');
          group.label = '– Unavailable';
          unavailable.forEach(e => {
            const opt = document.createElement('option');
            opt.value = e.id;
            opt.textContent = e.display_name || e.id;
            opt.disabled = true;
            group.appendChild(opt);
          });
          selector.appendChild(group);
        }
      } else {
        // Simple list (no grouping)
        engines.forEach(e => {
          const opt = document.createElement('option');
          opt.value = e.id;
          opt.textContent = e.display_name || e.id;
          selector.appendChild(opt);
        });
      }
    } catch (e) {
      selector.innerHTML = '<option value="">Failed to load models</option>';
      console.warn('[ChatPanel] Failed to load models:', e);
    }
  }

  // ==========================================================================
  // Event Handlers
  // ==========================================================================

  /**
   * Handle Send button click
   * Flow: push -> append -> save (consistent order)
   */
  async handleSend() {
    const input = document.getElementById('chat-input');
    const sendBtn = document.getElementById('chat-send');
    const selector = document.getElementById('chat-model-selector');
    
    if (!input || !sendBtn || !selector) return;
    
    const message = input.value.trim();
    const modelId = selector.value;
    
    if (!message || !modelId) return;
    
    // Disable input (UX: shows request is in progress)
    input.disabled = true;
    sendBtn.disabled = true;
    
    // USER MESSAGE: push -> append -> save
    this.messages.push({ role: 'user', content: message });
    this.appendMessage('user', message);
    this.saveMessages();
    
    input.value = '';
    
    // Show loading (ephemeral - not persisted, disappears on tab switch)
    this.appendMessage('assistant', 'Thinking...', { isLoading: true });
    
    try {
      const correlationId = this.routerClient._generateCorrelationId();
      const data = await this.routerClient.chat(modelId, message, false, correlationId);
      
      // Remove loading
      this.removeLoadingMessage();
      
      // ASSISTANT MESSAGE: push -> append -> save
      this.messages.push({ role: 'assistant', content: data.content });
      this.appendMessage('assistant', data.content, { 
        telemetry: this.formatTelemetry(data) 
      });
      this.saveMessages();
      
    } catch (e) {
      // Remove loading
      this.removeLoadingMessage();
      
      // System-Bubble WITHOUT pushing to this.messages (not persisted)
      this.appendMessage('system', `Connection error: ${e.message}`, { isError: true });
    } finally {
      // Re-enable input
      input.disabled = false;
      sendBtn.disabled = false;
      input.focus();
    }
  }

  /**
   * Handle keydown in textarea
   */
  handleKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.handleSend();
    }
  }

  /**
   * Handle New Chat button
   * Clears state, storage, and UI
   */
  handleNewChat() {
    this.messages = [];
    this.selectedEngineId = null;
    localStorage.removeItem(CHAT_STORAGE_KEY);
    
    const messagesContainer = document.getElementById('chat-messages');
    if (messagesContainer) {
      messagesContainer.innerHTML = `
        <div class="empty-state">
          <p>Select a model and start chatting</p>
        </div>
      `;
    }
  }

  /**
   * Handle Pending Shortcut button
   */
  async handlePendingShortcut() {
    const pendingPanel = window.serviceHub.getPanel('pending');
    if (!pendingPanel) {
      return;
    }
    
    // Pre-refresh badge
    if (window.updatePendingBadge) {
      await window.updatePendingBadge();
    }
    
    window.serviceHub.switchToPanel('pending');
  }

  // ==========================================================================
  // UI Rendering (Pure - no side effects on this.messages)
  // ==========================================================================

  /**
   * Append message bubble to chat
   * PURE: Does NOT modify this.messages
   * @param {string} role - 'user' | 'assistant' | 'system'
   * @param {string} content - Message text
   * @param {object} options - { telemetry, isError, isLoading }
   */
  appendMessage(role, content, options = {}) {
    const messagesContainer = document.getElementById('chat-messages');
    if (!messagesContainer) return;
    
    const emptyState = messagesContainer.querySelector('.empty-state');
    if (emptyState) emptyState.remove();
    
    const messageDiv = document.createElement('div');
    messageDiv.className = `message ${role}`;
    
    if (options.isLoading) {
      messageDiv.id = 'loading-message';
      messageDiv.innerHTML = `
        <div class="loading">
          <div class="spinner"></div>
          <span>Thinking...</span>
        </div>
      `;
    } else {
      const timestamp = new Date().toLocaleTimeString();
      const icon = role === 'user' ? '👤' : role === 'system' ? '⚠️' : '🐝';
      const label = role === 'user' ? 'You' : role === 'system' ? 'System' : 'Gepetto';
      
      let html = `
        <div class="message-header">
          <span>${icon} ${label}</span>
          <span>${timestamp}</span>
        </div>
        <div class="message-content">${this.escapeHtml(content)}</div>
      `;
      
      // Telemetry (only for assistant messages)
      if (options.telemetry) {
        const t = options.telemetry;
        html += `
          <div class="telemetry">
            <span>⏱️ ${t.time}</span>
            <span>🎫 ${t.tokens}</span>
            <span>🔧 ${t.engine}</span>
            <button class="copy-btn" onclick="navigator.clipboard.writeText(this.closest('.message').querySelector('.message-content').textContent).then(() => { this.textContent = 'Copied!'; setTimeout(() => this.textContent = 'Copy', 1500); })">Copy</button>
          </div>
        `;
      }
      
      // Copy button for assistant (even without telemetry)
      if (role === 'assistant' && !options.telemetry) {
        html += `
          <div class="telemetry">
            <button class="copy-btn" onclick="navigator.clipboard.writeText(this.closest('.message').querySelector('.message-content').textContent).then(() => { this.textContent = 'Copied!'; setTimeout(() => this.textContent = 'Copy', 1500); })">Copy</button>
          </div>
        `;
      }
      
      messageDiv.innerHTML = html;
    }
    
    messagesContainer.appendChild(messageDiv);
    messagesContainer.scrollTop = messagesContainer.scrollHeight;
  }

  /**
   * Remove loading message
   */
  removeLoadingMessage() {
    const loading = document.getElementById('loading-message');
    if (loading) loading.remove();
  }

  // ==========================================================================
  // Utility Methods
  // ==========================================================================

  /**
   * Format telemetry for display
   * @param {object} data - Router response with timing/tokens
   * @returns {object} { time, tokens, engine }
   */
  formatTelemetry(data) {
    let timeStr = '—';
    if (data.timing?.latency_ms) {
      const secs = (data.timing.latency_ms / 1000).toFixed(1);
      timeStr = `${secs}s`;
      if (data.timing.first_token_ms) {
        const firstSecs = (data.timing.first_token_ms / 1000).toFixed(1);
        timeStr += ` (first: ${firstSecs}s)`;
      }
    }
    
    let tokenStr = '—';
    if (data.tokens?.total_tokens) {
      tokenStr = `${data.tokens.total_tokens} tokens`;
    }
    
    const engineId = data.engine_used || data.engine || '—';
    
    return { time: timeStr, tokens: tokenStr, engine: engineId };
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
