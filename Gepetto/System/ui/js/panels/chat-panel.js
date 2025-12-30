// Gepetto/system/ui/js/panels/chat-panel.js
// Chat panel with full LLM interaction (Phase 2)
// Features: Model dropdown, Send, Copy, Telemetry, Pending shortcut

class ChatPanel {
  constructor() {
    this.id = 'chat';
    this.title = 'Chat';
    this.messages = []; // LLM history (user + assistant ONLY, no system)
    this.routerClient = new RouterClient();
    
    // Bound event handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundNewChatHandler = null;
    this.boundPendingShortcutHandler = null;
  }

  /**
   * Initialize panel (called once on registration)
   */
  init() {
    console.log('[ChatPanel] Initialized');
  }

  /**
   * Activate panel (called when panel becomes visible)
   * Attaches event listeners and loads models
   */
  activate() {
    console.log('[ChatPanel] Activated');
    
    // Attach event listeners with bound functions
    this.boundSendHandler = this.handleSend.bind(this);
    this.boundKeyHandler = this.handleKeydown.bind(this);
    this.boundNewChatHandler = this.handleNewChat.bind(this);
    this.boundPendingShortcutHandler = this.handlePendingShortcut.bind(this);
    
    document.getElementById('chat-send').addEventListener('click', this.boundSendHandler);
    document.getElementById('chat-input').addEventListener('keydown', this.boundKeyHandler);
    document.getElementById('chat-new-chat').addEventListener('click', this.boundNewChatHandler);
    document.getElementById('chat-pending-shortcut').addEventListener('click', this.boundPendingShortcutHandler);
    
    // Load models
    this.loadModels();
  }

  /**
   * Deactivate panel (called when switching away)
   * Removes event listeners to prevent leaks
   */
  deactivate() {
    console.log('[ChatPanel] Deactivated');
    
    // Remove event listeners (SAME bound functions!)
    if (this.boundSendHandler) {
      document.getElementById('chat-send').removeEventListener('click', this.boundSendHandler);
      this.boundSendHandler = null;
    }
    
    if (this.boundKeyHandler) {
      document.getElementById('chat-input').removeEventListener('keydown', this.boundKeyHandler);
      this.boundKeyHandler = null;
    }
    
    if (this.boundNewChatHandler) {
      document.getElementById('chat-new-chat').removeEventListener('click', this.boundNewChatHandler);
      this.boundNewChatHandler = null;
    }
    
    if (this.boundPendingShortcutHandler) {
      document.getElementById('chat-pending-shortcut').removeEventListener('click', this.boundPendingShortcutHandler);
      this.boundPendingShortcutHandler = null;
    }
  }

  /**
   * Render panel content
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

  /**
   * Load models from Router and populate dropdown
   * ChatGPT Correction #3: Conditional optgroups only if backend provides 'available' field
   */
  async loadModels() {
    const selector = document.getElementById('chat-model-selector');
    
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
      
      console.log(`[ChatPanel] Loaded ${engines.length} models`);
    } catch (e) {
      selector.innerHTML = '<option value="">Failed to load models</option>';
      console.error('[ChatPanel] Failed to load models:', e);
    }
  }

  /**
   * Handle Send button click
   */
  async handleSend() {
    const input = document.getElementById('chat-input');
    const sendBtn = document.getElementById('chat-send');
    const selector = document.getElementById('chat-model-selector');
    
    const message = input.value.trim();
    const modelId = selector.value;
    
    if (!message || !modelId) return;
    
    // Disable input
    input.disabled = true;
    sendBtn.disabled = true;
    
    // Add user message
    this.messages.push({ role: 'user', content: message });
    this.appendMessage('user', message);
    input.value = '';
    
    // Show loading
    this.appendMessage('assistant', 'Thinking...', { isLoading: true });
    
    try {
      const correlationId = this.routerClient._generateCorrelationId();
      const data = await this.routerClient.chat(modelId, message, false, correlationId);
      
      // Remove loading
      this.removeLoadingMessage();
      
      // Add assistant response
      this.messages.push({ role: 'assistant', content: data.content });
      this.appendMessage('assistant', data.content, { 
        telemetry: this.formatTelemetry(data) 
      });
      
    } catch (e) {
      // Remove loading
      this.removeLoadingMessage();
      
      // ChatGPT Correction #1: System-Bubble OHNE LLM History
      // Show error bubble but DON'T push to this.messages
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
   * ChatGPT Correction #4: Use 'keydown' (not 'keypress')
   */
  handleKeydown(event) {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.handleSend();
    }
  }

  /**
   * Handle New Chat button
   * Clears history and UI
   */
  handleNewChat() {
    this.messages = [];
    const messagesContainer = document.getElementById('chat-messages');
    messagesContainer.innerHTML = `
      <div class="empty-state">
        <p>Select a model and start chatting</p>
      </div>
    `;
    console.log('[ChatPanel] New chat started');
  }

  /**
   * Handle Pending Shortcut button
   * ChatGPT Correction #2: Use serviceHub.getPanel() for safety
   * Mini-Extra: Pre-refresh before switching
   */
  async handlePendingShortcut() {
    const pendingPanel = window.serviceHub.getPanel('pending');
    if (!pendingPanel) {
      console.log('[ChatPanel] Pending panel not yet available');
      return;
    }
    
    // Pre-refresh badge (nice UX touch)
    if (window.updatePendingBadge) {
      await window.updatePendingBadge();
    }
    
    window.serviceHub.switchToPanel('pending');
  }

  /**
   * Append message bubble to chat
   * @param {string} role - 'user' | 'assistant' | 'system'
   * @param {string} content - Message text
   * @param {object} options - { telemetry, isError, isLoading }
   */
  appendMessage(role, content, options = {}) {
    const messagesContainer = document.getElementById('chat-messages');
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
