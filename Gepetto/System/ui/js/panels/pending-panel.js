// Gepetto/system/ui/js/panels/pending-panel.js
// Pending panel stub with fast-poll support (Paket 1)
// Full approval workflow in Paket 3

class PendingPanel {
  constructor() {
    this.id = 'pending';
    this.title = 'Pending';
    this.fastPollTimer = null;  // Fast-poll timer (2s when active)
  }

  /**
   * Initialize panel (called once on registration)
   */
  init() {
    console.log('[PendingPanel] Initialized');
  }

  /**
   * Activate panel (called when panel becomes visible)
   * Starts fast-poll (2s) for pending badge + list refresh
   * Only starts if Access is online (guard against spam)
   */
  async activate() {
    console.log('[PendingPanel] Activated');
    
    // GUARD: Only start fast-poll if Access is online
    // Check global status (set by main.js updateHealthStatus)
    if (window.lastAccessStatus !== 'online') {
      console.log('[PendingPanel] Access offline, fast-poll disabled');
      return; // Don't start timer if Access is down
    }
    
    // Immediate refresh when opening panel (don't wait 2s)
    await this.refreshPendingList();
    
    // Start fast-poll (2s interval)
    this.fastPollTimer = setInterval(() => {
      this.refreshPendingList();
    }, 2000);
    
    console.log('[PendingPanel] Fast-poll started (2s)');
  }

  /**
   * Deactivate panel (called when switching away)
   * Stops fast-poll, reverts to baseline 10s poll
   */
  deactivate() {
    console.log('[PendingPanel] Deactivated');
    
    // Stop fast-poll
    if (this.fastPollTimer) {
      clearInterval(this.fastPollTimer);
      this.fastPollTimer = null;
      console.log('[PendingPanel] Fast-poll stopped');
    }
  }

  /**
   * Refresh pending list (stub for Paket 3)
   * IMPORTANT: Also updates global badge to keep UI consistent
   */
  async refreshPendingList() {
    // Update global badge (keep consistent with list)
    if (window.updatePendingBadge) {
      await window.updatePendingBadge();
    }
    
    // TODO (Paket 3): Load actual list, render approval UI
    console.log('[PendingPanel] Refreshed (stub - badge updated)');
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
        <p><small>Fast-poll (2s) activates automatically when Access service is online.</small></p>
      </div>
    `;
  }
}
