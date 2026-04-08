/*
---
Header_Standard: "V1.4"
Title: "Chat Panel"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "Gepetto.UI.ChatPanel"
FilePath: "Gepetto/EC/ui/js/panels/chat-panel.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Unified chat panel. Single storage, single view, no segment switch. AP-11 rewrite."
DocID: "a7b8c9d0e1f2345607080910111213a7"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.ChatView"
DependsOn: []
---
*/
// ARCHITECTURE (AP-11):
// - ChatPanel is ServiceHub entry point (lifecycle owner)
// - Single unified storage key (Clean Start, no migration)
// - Delegates ALL rendering to ChatView
// - Public API for ChatView: getState(), addMessage(), clearChat()
// - Model tracking via RuntimeLaunchPanel.getActiveModelId()
//
// GUARDRAILS:
// - View doesn't access storage directly
// - Only {role, content} in messages[] (History-Sanitization)
// - 200 message cap on storage (enforced on save)
// - UI-Truncation (50 msgs / 100k chars) is ChatView's responsibility

const CHAT_STORAGE_KEY = 'gepetto.chat.unified';
const CHAT_MAX_MESSAGES = 200;

class ChatPanel {
  constructor() {
    this.id = 'chat';
    this.title = 'Chat';

    // Unified state
    this.state = { messages: [] };

    // View (instantiated in init)
    this.chatView = null;
  }

  // ==========================================================================
  // ServiceHub Lifecycle
  // ==========================================================================

  init() {
    // Clean Start (Q-1): no migration from old keys
    this.loadState();
    this.chatView = new ChatView(this);
    this.chatView.init();
  }

  activate() {
    this.chatView.activate();
  }

  deactivate() {
    this.chatView.deactivate();
  }

  render() {
    return `
      <div id="chat-panel">
        <div id="chat-view-container">
          ${this.chatView.render()}
        </div>
      </div>
    `;
  }

  // ==========================================================================
  // Public API (for ChatView)
  // ==========================================================================

  /**
   * Get current chat state
   * @returns {{ messages: Array<{role: string, content: string}> }}
   */
  getState() {
    return this.state;
  }

  /**
   * Add a message to chat history.
   * Enforces History-Sanitization: only {role, content} stored.
   * @param {string} role - 'user' | 'assistant'
   * @param {string} content - Message content (always String)
   */
  addMessage(role, content) {
    // History-Sanitization: only role + content, no UI artifacts
    this.state.messages.push({
      role: String(role),
      content: String(content)
    });
    this.saveState();
  }

  /**
   * Clear all chat messages.
   * Called on model switch (Q-5) or user "New Chat".
   */
  clearChat() {
    this.state.messages = [];
    this.saveState();
    if (this.chatView) {
      this.chatView.renderMessages();
    }
  }

  // ==========================================================================
  // Storage
  // ==========================================================================

  loadState() {
    try {
      const raw = localStorage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return;

      const data = JSON.parse(raw);
      // Re-sanitize on load: only keep {role, content}
      this.state.messages = (data.messages || [])
        .filter(m => m && m.role && m.content)
        .map(m => ({ role: String(m.role), content: String(m.content) }));

      if (this.state.messages.length > CHAT_MAX_MESSAGES) {
        this.state.messages = this.state.messages.slice(-CHAT_MAX_MESSAGES);
      }
    } catch (e) {
      console.warn('[ChatPanel] Failed to load state:', e);
      localStorage.removeItem(CHAT_STORAGE_KEY);
      this.state = { messages: [] };
    }
  }

  saveState() {
    try {
      if (this.state.messages.length > CHAT_MAX_MESSAGES) {
        this.state.messages = this.state.messages.slice(-CHAT_MAX_MESSAGES);
      }
      localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify({
        messages: this.state.messages,
        timestamp: Date.now()
      }));
    } catch (e) {
      if (e.name === 'QuotaExceededError') {
        console.warn('[ChatPanel] Storage quota exceeded, trimming');
        this.state.messages = this.state.messages.slice(-50);
        try {
          localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify({
            messages: this.state.messages,
            timestamp: Date.now()
          }));
        } catch (e2) {
          console.warn('[ChatPanel] Storage failed after trim:', e2);
          localStorage.removeItem(CHAT_STORAGE_KEY);
        }
      }
    }
  }
}
