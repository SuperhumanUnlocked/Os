// Gepetto/system/ui/js/main.js
// Bootstrap - Initialize ServiceHub, register panels, start global status polling
// Phase 2.9.1 WP-4: Cleanup - Badge click opens Governance

(function() {
  'use strict';
  
  // Verify config loaded
  if (!window.GEPETTO_CONFIG) {
    console.error('[Gepetto UI] FATAL: config.js not loaded');
    return;
  }
  

  
  // Initialize ServiceHub
  const hub = new ServiceHub();
  hub.init('service-tabs', 'service-content');
  
  // Register panels (WP-2: Only Chat + Governance)
  const chatPanel = new ChatPanel();
  const governancePanel = new GovernancePanel();
  
  hub.registerPanel(chatPanel);
  hub.registerPanel(governancePanel);
  
  // Default to Chat panel
  hub.switchToPanel('chat');
  
  // Expose for debugging
  window.serviceHub = hub;
  

  
  // === Global Status Polling ===
  
  // Global AccessClient (reuse, don't instantiate per poll)
  const globalAccessClient = new AccessClient();
  
  // Track last status (for logging only on change)
  let lastRouterStatus = null;
  let lastAccessStatus = null;
  
  /**
   * Update Router and Access health status (30s interval)
   */
  async function updateHealthStatus() {
    const routerDot = document.getElementById('router-status');
    const routerText = document.getElementById('router-text');
    const accessDot = document.getElementById('access-status');
    
    // Router Health
    try {
      const routerClient = new RouterClient();
      await routerClient.health();
      const modelsData = await routerClient.listModels();
      const availableCount = (modelsData.engines || []).filter(e => e.available).length;
      
      routerDot.className = 'status-dot online';
      routerText.textContent = `Router (${availableCount})`;
      
      lastRouterStatus = 'online';
    } catch (e) {
      routerDot.className = 'status-dot offline';
      routerText.textContent = 'Router';
      
      lastRouterStatus = 'offline';
    }
    
    // Access Health
    try {
      await ServiceRegistry.accessHealth();
      accessDot.className = 'status-dot online';
      
      lastAccessStatus = 'online';
    } catch (e) {
      accessDot.className = 'status-dot offline';
      
      lastAccessStatus = 'offline';
    }
  }
  
  /**
   * Update Pending badge count (10s interval, only when tab visible)
   */
  async function updatePendingBadge() {
    if (document.visibilityState !== 'visible') {
      return;
    }
    
    const badge = document.getElementById('pending-badge');
    
    if (lastAccessStatus !== 'online') {
      badge.style.display = 'none';
      return;
    }
    
    try {
      const pending = await globalAccessClient.listPending(200);
      const count = pending.pending_requests?.length || 0;
      
      if (count === 0) {
        badge.style.display = 'none';
      } else if (count === 200) {
        badge.textContent = '200+';
        badge.style.display = 'inline';
      } else {
        badge.textContent = count;
        badge.style.display = 'inline';
      }
    } catch (e) {
      badge.style.display = 'none';
    }
  }
  
  // Start polling intervals
  setInterval(updateHealthStatus, 30000);
  setInterval(updatePendingBadge, 10000);
  
  // Initial calls
  updateHealthStatus();
  updatePendingBadge();
  
  // Export for panel access
  window.updatePendingBadge = updatePendingBadge;
  
  // Badge click opens Governance tab
  const pendingBadge = document.getElementById('pending-badge');
  if (pendingBadge) {
    pendingBadge.style.cursor = 'pointer';
    pendingBadge.onclick = () => {
      window.serviceHub.switchToPanel('governance');
    };
  }
  
  Object.defineProperty(window, 'lastAccessStatus', {
    get: () => lastAccessStatus
  });
  

  
})();
