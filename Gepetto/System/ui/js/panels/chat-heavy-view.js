// Gepetto/system/ui/js/panels/chat-heavy-view.js
// Spark Runtimes segment view for ChatPanel (vLLM, TensorRT-LLM)
// Phase 2.9.3.1: U3 - Renamed Heavy to Spark Runtimes
// Phase 2.9.3.1: U5 - System Messages separate container
// Phase 2.9.3.1: U7 - Selector disabled when runtime active
// Phase 2.9.3.1: U6 - Think-Block collapsible
// Version: 1.4.0
//
// GUARDRAILS:
// - No document.querySelector in constructor (only in activate after render)
// - Event handlers bound once, stored for removal
// - Polling: clearInterval + null on deactivate (safe stop)
// - System messages ephemeral (not persisted)
// - Input locked when state !== READY

class ChatHeavyView {
  /**
   * @param {ChatPanel} panel - Parent panel for state access and callbacks
   */
  constructor(panel) {
    this.panel = panel;
    this.heavyClient = new HeavyClient();
    
    // Bound handlers (for clean removal)
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundProfileChangeHandler = null;
    this.boundLoadHandler = null;
    this.boundStopHandler = null;
    
    // Profiles cache
    this.profiles = [];
    
    // Status polling
    this.pollInterval = null;
    this.lastStatus = null;
    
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
    this.boundProfileChangeHandler = this.handleProfileChange.bind(this);
    this.boundLoadHandler = this.handleLoad.bind(this);
    this.boundStopHandler = this.handleStop.bind(this);
    
    const sendBtn = document.getElementById('heavy-send');
    const input = document.getElementById('heavy-input');
    const selector = document.getElementById('heavy-profile-selector');
    const loadBtn = document.getElementById('heavy-load-btn');
    const stopBtn = document.getElementById('heavy-stop-btn');
    
    if (sendBtn) sendBtn.addEventListener('click', this.boundSendHandler);
    if (input) input.addEventListener('keydown', this.boundKeyHandler);
    if (selector) selector.addEventListener('change', this.boundProfileChangeHandler);
    if (loadBtn) loadBtn.addEventListener('click', this.boundLoadHandler);
    if (stopBtn) stopBtn.addEventListener('click', this.boundStopHandler);
    
    // Load profiles, then restore selection
    this.loadProfiles().then(() => {
      this.restoreProfileSelection();
    });
    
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
    const selector = document.getElementById('heavy-profile-selector');
    const loadBtn = document.getElementById('heavy-load-btn');
    const stopBtn = document.getElementById('heavy-stop-btn');
    
    if (this.boundSendHandler && sendBtn) {
      sendBtn.removeEventListener('click', this.boundSendHandler);
    }
    if (this.boundKeyHandler && input) {
      input.removeEventListener('keydown', this.boundKeyHandler);
    }
    if (this.boundProfileChangeHandler && selector) {
      selector.removeEventListener('change', this.boundProfileChangeHandler);
    }
    if (this.boundLoadHandler && loadBtn) {
      loadBtn.removeEventListener('click', this.boundLoadHandler);
    }
    if (this.boundStopHandler && stopBtn) {
      stopBtn.removeEventListener('click', this.boundStopHandler);
    }
    
    this.boundSendHandler = null;
    this.boundKeyHandler = null;
    this.boundProfileChangeHandler = null;
    this.boundLoadHandler = null;
    this.boundStopHandler = null;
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
      this.updateInputState();
      this.updateButtons();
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
        <!-- Header -->
        <div class="chat-header">
          <select id="heavy-profile-selector" class="model-selector">
            <option value="">Loading profiles...</option>
          </select>
          <div class="heavy-actions">
            <button id="heavy-load-btn" class="action-btn action-approve">Load</button>
            <button id="heavy-stop-btn" class="action-btn action-deny">Stop</button>
          </div>
          <button id="heavy-new-chat" class="header-btn" onclick="window.serviceHub.getPanel('chat').clearHeavyChat()">New Chat</button>
        </div>
        
        <!-- Status Bar -->
        <div id="heavy-status-bar" class="status-bar" title="vLLM, TensorRT-LLM on DGX Spark">
          <span id="heavy-status-lamp" class="status-lamp">⚪</span>
          <span id="heavy-status-text" class="status-text">Checking status...</span>
        </div>
        
        <!-- System Messages (ephemeral, max 5, FIFO) -->
        <div id="heavy-system-messages" class="system-messages-container"></div>
        
        <!-- Messages -->
        <div id="heavy-messages" class="chat-messages">
          <div class="empty-state">
            <p>Select a profile and load to start</p>
          </div>
        </div>
        
        <!-- Input -->
        <div class="chat-input-area">
          <textarea id="heavy-input" class="chat-input" placeholder="Message... (Enter to send, Shift+Enter for new line)" rows="3" disabled></textarea>
          <button id="heavy-send" class="send-btn" disabled>Send</button>
        </div>
      </div>
    `;
  }

  /**
   * Render status indicator
   */
  renderStatus() {
    const lamp = document.getElementById('heavy-status-lamp');
    const text = document.getElementById('heavy-status-text');
    if (!lamp || !text) return;
    
    const state = this.lastStatus?.state || 'STOPPED';
    const activity = this.lastStatus?.activity;
    const healthChecks = this.lastStatus?.health_checks;
    
    // Lamp icons
    const lamps = {
      'STOPPED':  '⚪',
      'STARTING': '🟡',
      'CHECKING': '🟡',
      'WARMING':  '🟡',
      'READY':    '🟢',
      'STOPPING': '🟡',
      'ERROR':    '🔴'
    };
    lamp.textContent = lamps[state] || '⚪';
    
    // Status text
    let statusText = activity;
    
    // Override with health check progress if available
    if (healthChecks && state === 'CHECKING') {
      statusText = `Health check ${healthChecks.attempted}/${healthChecks.max}`;
    }
    
    // Fallback to default text
    if (!statusText) {
      const defaults = {
        'STOPPED':  'Select a profile',
        'STARTING': 'Starting...',
        'CHECKING': 'Health check...',
        'WARMING':  'Warming up...',
        'READY':    'Ready',
        'STOPPING': 'Stopping...',
        'ERROR':    this.lastStatus?.last_error || 'Error'
      };
      statusText = defaults[state] || '';
    }
    
    text.textContent = statusText;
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
          <p>Select a profile and load to start</p>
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
      
      // U6: Extract think block (works on raw content before escaping)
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
            <span>🔧 ${t.engine}</span>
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
    const loading = document.getElementById('heavy-loading-message');
    if (loading) loading.remove();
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

  /**
   * Update input state based on runtime status
   */
  updateInputState() {
    const input = document.getElementById('heavy-input');
    const sendBtn = document.getElementById('heavy-send');
    
    const isReady = this.lastStatus?.state === 'READY';
    const canSend = isReady && !this.isLoading;
    
    if (input) {
      input.disabled = !canSend;
      input.placeholder = isReady 
        ? 'Message... (Enter to send, Shift+Enter for new line)'
        : 'Load a profile to enable chat...';
    }
    if (sendBtn) {
      sendBtn.disabled = !canSend;
    }
  }

  /**
   * Update button states based on runtime status
   */
  updateButtons() {
    const loadBtn = document.getElementById('heavy-load-btn');
    const stopBtn = document.getElementById('heavy-stop-btn');
    const selector = document.getElementById('heavy-profile-selector');
    
    const state = this.lastStatus?.state || 'STOPPED';
    
    if (loadBtn) {
      loadBtn.disabled = !['STOPPED', 'ERROR'].includes(state);
      loadBtn.textContent = state === 'ERROR' ? 'Retry' : 'Load';
    }
    
    if (stopBtn) {
      // Stop enabled even at ERROR (for recovery after SSH/IP issues)
      stopBtn.disabled = ['STOPPED', 'STOPPING'].includes(state);
    }
    
    // U7: Selector only enabled when STOPPED or ERROR
    // Prevents confusion: can't change profile while runtime is active
    if (selector) {
      selector.disabled = !['STOPPED', 'ERROR'].includes(state);
    }
  }

  // ==========================================================================
  // Profiles
  // ==========================================================================

  /**
   * Load profiles from API
   */
  async loadProfiles() {
    const selector = document.getElementById('heavy-profile-selector');
    if (!selector) return;
    
    try {
      const data = await this.heavyClient.getProfiles();
      this.profiles = data.profiles || [];
      
      selector.innerHTML = '';
      
      if (this.profiles.length === 0) {
        selector.innerHTML = '<option value="">No profiles available</option>';
        return;
      }
      
      this.profiles.forEach(p => {
        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.display || p.id;
        selector.appendChild(opt);
      });
    } catch (e) {
      selector.innerHTML = '<option value="">Failed to load profiles</option>';
      console.warn('[HeavyView] Failed to load profiles:', e);
    }
  }

  /**
   * Restore profile selection from state
   */
  restoreProfileSelection() {
    const selector = document.getElementById('heavy-profile-selector');
    if (!selector) return;
    
    const state = this.panel.getHeavyState();
    const savedProfile = state.profile;
    
    if (savedProfile) {
      const exists = Array.from(selector.options).some(opt => opt.value === savedProfile);
      if (exists) {
        selector.value = savedProfile;
        return;
      }
    }
    
    // Fallback: first available
    if (selector.options.length > 0 && selector.options[0].value) {
      selector.value = selector.options[0].value;
      this.panel.setHeavyProfile(selector.value);
    }
  }

  // ==========================================================================
  // Event Handlers
  // ==========================================================================

  /**
   * Handle profile selector change
   */
  handleProfileChange() {
    const selector = document.getElementById('heavy-profile-selector');
    if (selector && selector.value) {
      this.panel.setHeavyProfile(selector.value);
    }
  }

  /**
   * Handle Load button click
   */
  async handleLoad() {
    const selector = document.getElementById('heavy-profile-selector');
    const profileId = selector?.value;
    
    if (!profileId) {
      this.showSystemMessage('Please select a profile first');
      return;
    }
    
    try {
      await this.heavyClient.load(profileId);
      // Status polling will handle UI updates
    } catch (e) {
      if (e.status === 409) {
        this.showSystemMessage('⚠️ Another operation in progress');
      } else {
        this.showSystemMessage(`❌ Load failed: ${e.message}`);
      }
    }
  }

  /**
   * Handle Stop button click
   */
  async handleStop() {
    try {
      await this.heavyClient.stop();
      // Status polling will handle UI updates
    } catch (e) {
      this.showSystemMessage(`❌ Stop failed: ${e.message}`);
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
    const input = document.getElementById('heavy-input');
    const sendBtn = document.getElementById('heavy-send');
    
    if (!input || !sendBtn) return;
    
    const message = input.value.trim();
    if (!message) return;
    if (this.isLoading) return;
    
    // Double-check state
    if (this.lastStatus?.state !== 'READY') {
      this.showSystemMessage('⚠️ Spark runtime not ready');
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
    
    // Show loading
    this.appendMessageBubble('assistant', 'Thinking...', { isLoading: true });
    
    try {
      const state = this.panel.getHeavyState();
      const response = await this.heavyClient.chat({
        messages: state.messages.map(m => ({ role: m.role, content: m.content })),
        temperature: 0.7,
        max_tokens: 2048
      });
      
      this.removeLoadingMessage();
      
      // Format telemetry
      const telemetry = this.formatTelemetry(response);
      
      // Add assistant message to state + DOM
      this.panel.addHeavyMessage('assistant', response.content, telemetry);
      this.appendMessageBubble('assistant', response.content, { telemetry });
      
    } catch (e) {
      this.removeLoadingMessage();
      
      if (e.status === 503) {
        this.showSystemMessage('⚠️ Spark runtime not ready. Load a profile first.');
      } else {
        this.showSystemMessage(`❌ Error: ${e.message}`);
      }
    } finally {
      this.isLoading = false;
      this.updateInputState();  // Re-evaluate based on current status
      input.focus();
    }
  }

  // ==========================================================================
  // Utilities
  // ==========================================================================

  /**
   * Format telemetry for display
   * @param {object} data - Response with timing/tokens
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
    
    const engineId = data.engine_used || data.engine || data.profile || '—';
    
    return { time: timeStr, tokens: tokenStr, engine: engineId };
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
