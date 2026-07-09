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
Summary: "Unified chat panel. Slot-bound to a single client (default `internal_2`); tab title shows display_name from GovernanceClientDTO with slot-id fallback. Single storage, single view, no segment switch."
DocID: "a7b8c9d0e1f2345607080910111213a7"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.ChatView"
DependsOn: []
---
*/
// ARCHITECTURE:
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
// Slot-keyed in-flight execution map for reload-survivable chat (BL-103 AP-4):
// { [slot]: { correlation_id, ts } }. Written before the execute fetch, cleared
// after the assistant message is persisted (or on rehydrate resolution).
const CHAT_PENDING_KEY = 'gepetto.chat.pending';

class ChatPanel {
  /**
   * @param {object} [opts]
   * @param {string} [opts.slotId='internal_2'] - Bound client slot.
   *   Each ChatPanel instance is bound to exactly one client; tab title
   *   and ChatView consume this slot.
   */
  constructor(opts = {}) {
    this.id = 'chat';
    this.slotId = opts.slotId || 'internal_2';
    // Slot prefix for tab disambiguation across multiple Chat tabs (e.g.
    // I2, E1). Routing-relevant identity, not service metadata.
    this.slotPrefix = ChatPanel.toSlotPrefix(this.slotId);
    // Title is finalised by loadDisplayName() before ServiceHub renders tabs.
    // Fallback shape "I2 Chat \u2014 internal_2" guarantees slot identity even
    // on backend failure.
    this.title = `${this.slotPrefix} Chat \u2014 ${this.slotId}`;

    // AccessClient for display-name lookup. Reused across loadDisplayName
    // calls; no per-call instantiation.
    this.accessClient = new AccessClient();

    this.state = { messages: [] };

    this.chatView = null;
  }

  /**
   * Map a slot ID like 'internal_2' or 'external_1' to a short prefix
   * 'I2', 'E1' for tab disambiguation. Falls back to uppercased slotId
   * for unrecognised shapes.
   * @param {string} slotId
   * @returns {string}
   */
  static toSlotPrefix(slotId) {
    const m = /^(internal|external)_(\d+)$/.exec(slotId || '');
    if (!m) return (slotId || '').toUpperCase();
    const kind = m[1] === 'internal' ? 'I' : 'E';
    return `${kind}${m[2]}`;
  }

  /**
   * Load this slot's display name from the governance backend and update
   * `this.title` to "{slotPrefix} Chat \u2014 {display_name}". Must be
   * awaited BEFORE ServiceHub.registerPanel() so tabs render with the
   * resolved title.
   *
   * Falls back to "{slotPrefix} Chat \u2014 {slotId}" on any failure
   * (network error, slot not in response). Never throws.
   */
  async loadDisplayName() {
    try {
      const data = await this.accessClient.getClientSettings();
      const clients = data.clients || [];
      const me = clients.find(c => c.client_id === this.slotId);
      const displayName = me && me.display_name;
      if (displayName) {
        this.title = `${this.slotPrefix} Chat \u2014 ${displayName}`;
      }
    } catch (e) {
      console.warn(`[ChatPanel] loadDisplayName failed for slot ${this.slotId}:`, e);
      // Title stays at constructor fallback "{slotPrefix} Chat \u2014 {slotId}"
    }
  }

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
  addMessage(role, content, correlationId, kind) {
    // History-Sanitization: only role + content (+ optional correlation_id, the
    // BL-103 rehydrate dedupe key, and optional kind, the BL-105 reload-stable
    // render class). Both are opaque — never sent to S5.
    const msg = { role: String(role), content: String(content) };
    if (correlationId) msg.correlation_id = String(correlationId);
    if (kind) msg.kind = String(kind);
    this.state.messages.push(msg);
    this.saveState();
  }

  /** True if any stored message carries this correlation_id (rehydrate dedupe). */
  hasMessageWithCorrelation(correlationId) {
    if (!correlationId) return false;
    return (this.state.messages || []).some(m => m.correlation_id === correlationId);
  }

  // --- Pending-execution map (slot-keyed, BL-103 AP-4) ---

  _readPendingMap() {
    try {
      return JSON.parse(localStorage.getItem(CHAT_PENDING_KEY)) || {};
    } catch (e) {
      return {};
    }
  }

  _writePendingMap(map) {
    try {
      localStorage.setItem(CHAT_PENDING_KEY, JSON.stringify(map));
    } catch (e) { /* best-effort */ }
  }

  /** Record an in-flight execution for THIS slot (preserves other slots' entries). */
  setPending(correlationId, ts) {
    const map = this._readPendingMap();
    map[this.slotId] = { correlation_id: String(correlationId), ts: ts };
    this._writePendingMap(map);
  }

  /** In-flight entry for THIS slot, or null. */
  getPending() {
    const entry = this._readPendingMap()[this.slotId];
    return (entry && entry.correlation_id) ? entry : null;
  }

  /** Clear THIS slot's in-flight entry (leaves other slots untouched). */
  clearPending() {
    const map = this._readPendingMap();
    if (this.slotId in map) {
      delete map[this.slotId];
      this._writePendingMap(map);
    }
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

  loadState() {
    try {
      const raw = localStorage.getItem(CHAT_STORAGE_KEY);
      if (!raw) return;

      const data = JSON.parse(raw);
      // Re-sanitize on load: keep {role, content} + the optional correlation_id
      // (dedupe key for BL-103 rehydrate; old entries without it stay valid).
      this.state.messages = (data.messages || [])
        .filter(m => m && m.role && m.content)
        .map(m => {
          const out = { role: String(m.role), content: String(m.content) };
          if (m.correlation_id) out.correlation_id = String(m.correlation_id);
          if (m.kind) out.kind = String(m.kind);   // BL-105 reload-stable render class
          return out;
        });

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
