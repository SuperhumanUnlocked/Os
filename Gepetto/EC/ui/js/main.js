/*
---
Header_Standard: "V1.4"
Title: "Gepetto UI Bootstrap"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Component: "Gepetto.UI.Main"
FilePath: "Gepetto/System/ui/js/main.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "4 - Mature"
Status: "Active"
Summary: "Entry point. Initializes ServiceHub, registers all panels, starts global health and badge polling."
DocID: "b8c9d0e1f2a3456708091011121314b8"
Visibility: "Visible"
Calls:
  - "Gepetto.UI.ServiceHub"
  - "Gepetto.UI.ChatPanel"
  - "Gepetto.UI.GovernancePanel"
  - "Gepetto.UI.RuntimeLaunchPanel"
DependsOn: []
---
*/

(async function() {
  'use strict';
  
  // Verify config loaded
  if (!window.GEPETTO_CONFIG) {
    console.error('[Gepetto UI] FATAL: config.js not loaded');
    return;
  }
  

  
  // Initialize ServiceHub
  const hub = new ServiceHub();
  hub.init('service-tabs', 'service-content');
  
  // Register panels (WP-2: Chat + Governance, WP-2.9.4: RuntimeLaunch)
  // BL-051 AP-10.5a: ChatPanel is slot-bound (default 'internal_2');
  // loadDisplayName() must complete before registerPanel() so tabs render
  // with the resolved "Chat \u2014 {display_name}" title.
  const chatPanel = new ChatPanel();
  await chatPanel.loadDisplayName();
  const governancePanel = new GovernancePanel();
  const runtimeLaunchPanel = new RuntimeLaunchPanel();
  
  hub.registerPanel(chatPanel);
  hub.registerPanel(governancePanel);
  hub.registerPanel(runtimeLaunchPanel);
  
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
      
      routerDot.className = 'status-dot online';
      routerText.textContent = 'Router';
      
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
