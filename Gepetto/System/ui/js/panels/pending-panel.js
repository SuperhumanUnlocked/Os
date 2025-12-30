// Gepetto/system/ui/js/panels/pending-panel.js
// Pending panel stub (Paket 1 - minimal interface only)

class PendingPanel {
  constructor() {
    this.id = 'pending';
    this.title = 'Pending';
  }

  /**
   * Initialize panel (called once on registration)
   */
  init() {
    console.log('[PendingPanel] Initialized');
  }

  /**
   * Activate panel (called when panel becomes visible)
   */
  activate() {
    console.log('[PendingPanel] Activated');
  }

  /**
   * Deactivate panel (called when switching away)
   */
  deactivate() {
    console.log('[PendingPanel] Deactivated');
  }

  /**
   * Render panel content
   * @returns {string} HTML content
   */
  render() {
    return `
      <div class="panel-stub">
        <h2>Pending Panel Stub</h2>
        <p>This is a placeholder. Paket 3 will implement the full approval workflow.</p>
      </div>
    `;
  }
}
