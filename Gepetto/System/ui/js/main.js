// Gepetto/system/ui/js/main.js
// Bootstrap - Initialize ServiceHub, register panels, start global status polling
// Phase 2.9.1 WP-2: Consolidated to Chat + Governance (Pending/Ops removed)

(function() {
  'use strict';
  
  // Verify config loaded
  if (!window.GEPETTO_CONFIG) {
    console.error('[Gepetto UI] FATAL: config.js not loaded');
    return;
  }
  
  console.log('[Gepetto UI] Config loaded:', window.GEPETTO_CONFIG);
  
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
  
  console.log('[Gepetto UI] ServiceHub initialized with 2 panels (Chat, Governance)');
  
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
      
      if (lastRouterStatus !== 'online') {
        console.log('[GlobalStatus] Router ONLINE - ' + availableCount + ' models');
        lastRouterStatus = 'online';
      }
    } catch (e) {
      routerDot.className = 'status-dot offline';
      routerText.textContent = 'Router';
      
      if (lastRouterStatus !== 'offline') {
        console.log('[GlobalStatus] Router OFFLINE:', e.message);
        lastRouterStatus = 'offline';
      }
    }
    
    // Access Health
    try {
      await ServiceRegistry.accessHealth();
      accessDot.className = 'status-dot online';
      
      if (lastAccessStatus !== 'online') {
        console.log('[GlobalStatus] Access ONLINE');
        lastAccessStatus = 'online';
      }
    } catch (e) {
      accessDot.className = 'status-dot offline';
      
      if (lastAccessStatus !== 'offline') {
        console.log('[GlobalStatus] Access OFFLINE:', e.message);
        lastAccessStatus = 'offline';
      }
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
  
  Object.defineProperty(window, 'lastAccessStatus', {
    get: () => lastAccessStatus
  });
  
  console.log('[GlobalStatus] Polling started: Health 30s, Pending 10s');
  
})();
