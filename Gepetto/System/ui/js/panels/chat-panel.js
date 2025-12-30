// Gepetto/system/ui/js/panels/chat-panel.js
// Chat panel stub (Paket 1 - minimal interface only)

class ChatPanel {
  constructor() {
    this.id = 'chat';
    this.title = 'Chat';
  }

  /**
   * Initialize panel (called once on registration)
   */
  init() {
    console.log('[ChatPanel] Initialized');
  }

  /**
   * Activate panel (called when panel becomes visible)
   */
  activate() {
    console.log('[ChatPanel] Activated');
  }

  /**
   * Deactivate panel (called when switching away)
   */
  deactivate() {
    console.log('[ChatPanel] Deactivated');
  }

  /**
   * Render panel content
   * @returns {string} HTML content
   */
  render() {
    return `
      <div class="panel-stub">
        <h2>Chat Panel Stub</h2>
        <p>This is a placeholder. Paket 2 will implement the full chat interface.</p>
      </div>
    `;
  }
}
