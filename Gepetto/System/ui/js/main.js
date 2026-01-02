// Gepetto/system/ui/js/main.js
// Bootstrap - Initialize ServiceHub, register panels, start global status polling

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
  
  // Register panels
  const chatPanel = new ChatPanel();
  const pendingPanel = new PendingPanel();
  const opsPanel = new OpsPanel();
  
  hub.registerPanel(chatPanel);
  hub.registerPanel(pendingPanel);
  hub.registerPanel(opsPanel);
  
  // Default to Chat panel
  hub.switchToPanel('chat');
  
  // Expose for debugging
  window.serviceHub = hub;
  
  console.log('[Gepetto UI] ServiceHub initialized with 3 panels');
  
  // === Global Status Polling (Phase 1) ===
  
  // Global AccessClient (reuse, don't instantiate per poll)
  const globalAccessClient = new AccessClient();
  
  // Track last status (for logging only on change)
  let lastRouterStatus = null;
  let lastAccessStatus = null;
  
  /**
   * Update Router and Access health status (30s interval)
   * Updates global header status dots and text
   * Logs only on status CHANGE to reduce console spam
   */
  async function updateHealthStatus() {
    const routerDot = document.getElementById('router-status');
    const routerText = document.getElementById('router-text');
    const accessDot = document.getElementById('access-status');
    
    // Router Health
    try {
      const routerHealth = await ServiceRegistry.routerHealth();
      const routerClient = new RouterClient();
      const modelsData = await routerClient.listModels();
      const availableCount = (modelsData.engines || []).filter(e => e.available).length;
      
      routerDot.className = 'status-dot online';
      routerText.textContent = `Router (${availableCount})`;
      
      // Log only on status change
      if (lastRouterStatus !== 'online') {
        console.log('[GlobalStatus] Router ONLINE - ' + availableCount + ' models');
        lastRouterStatus = 'online';
      }
    } catch (e) {
      routerDot.className = 'status-dot offline';
      routerText.textContent = 'Router';
      
      // Log only on status change
      if (lastRouterStatus !== 'offline') {
        console.log('[GlobalStatus] Router OFFLINE:', e.message);
        lastRouterStatus = 'offline';
      }
    }
    
    // Access Health
    try {
      await ServiceRegistry.accessHealth();
      accessDot.className = 'status-dot online';
      
      // Log only on status change
      if (lastAccessStatus !== 'online') {
        console.log('[GlobalStatus] Access ONLINE');
        lastAccessStatus = 'online';
      }
    } catch (e) {
      accessDot.className = 'status-dot offline';
      
      // Log only on status change
      if (lastAccessStatus !== 'offline') {
        console.log('[GlobalStatus] Access OFFLINE:', e.message);
        lastAccessStatus = 'offline';
      }
    }
  }
  
  /**
   * Update Pending badge count (10s interval, only when tab visible)
   * Badge hidden when count=0, shows "200+" when limit reached
   * Skips poll if Access offline (reduces failed request spam)
   */
  async function updatePendingBadge() {
    // Don't poll if tab not visible (save bandwidth)
    if (document.visibilityState !== 'visible') {
      return;
    }
    
    const badge = document.getElementById('pending-badge');
    
    // GUARD: Skip poll if Access offline (avoid failed request spam)
    if (lastAccessStatus !== 'online') {
      badge.style.display = 'none';
      return; // Don't attempt listPending if Access is down
    }
    
    try {
      // CRITICAL: Use limit=200 to detect truncation (ChatGPT fix)
      const pending = await globalAccessClient.listPending(200);
      const count = pending.pending_requests?.length || 0;
      
      if (count === 0) {
        badge.style.display = 'none';
      } else if (count === 200) {
        // HONEST: Badge shows "200+" when limit reached (might be more)
        badge.textContent = '200+';
        badge.style.display = 'inline';
      } else {
        badge.textContent = count;
        badge.style.display = 'inline';
      }
    } catch (e) {
      // Access offline or error → hide badge, no alert spam
      badge.style.display = 'none';
      // No log here - already logged in updateHealthStatus
    }
  }
  
  // Start polling intervals
  setInterval(updateHealthStatus, 30000);  // Health: 30s
  setInterval(updatePendingBadge, 10000);  // Pending: 10s baseline
  
  // Initial calls (don't wait for first interval)
  updateHealthStatus();
  updatePendingBadge();
  
  // Export updatePendingBadge for panel access (PendingPanel fast-poll)
  window.updatePendingBadge = updatePendingBadge;
  
  // Export lastAccessStatus for PendingPanel guard (check Access online)
  Object.defineProperty(window, 'lastAccessStatus', {
    get: () => lastAccessStatus
  });
  
  console.log('[GlobalStatus] Polling started: Health 30s, Pending 10s');
  
})();
