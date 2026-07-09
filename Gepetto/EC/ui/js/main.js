/*
---
Header_Standard: "V1.4"
Title: "Gepetto UI Bootstrap"
DocType: "Code"
CodeType: "Script"
System: "Gepetto"
Component: "Gepetto.UI.Main"
FilePath: "Gepetto/EC/ui/js/main.js"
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
  
  if (!window.GEPETTO_CONFIG) {
    console.error('[Gepetto UI] FATAL: config.js not loaded');
    return;
  }
  

  
  const hub = new ServiceHub();
  hub.init('service-tabs', 'service-content');
  
  // ChatPanel is slot-bound (default 'internal_2'); loadDisplayName() must
  // complete before registerPanel() so tabs render with the resolved
  // "Chat — {display_name}" title.
  const chatPanel = new ChatPanel();
  await chatPanel.loadDisplayName();
  const governancePanel = new GovernancePanel();
  const runtimeLaunchPanel = new RuntimeLaunchPanel();
  
  hub.registerPanel(chatPanel);
  hub.registerPanel(governancePanel);
  hub.registerPanel(runtimeLaunchPanel);

  window.serviceHub = hub;

  // BL-073 AP-1a: one backend-fed runtime-status snapshot store, owned by the
  // hub. Registered synchronously (so consumers can resolve it) BEFORE the first
  // switchToPanel — the default panel's view activates on that call, and a
  // store-consuming view (ChatView) must find the store already registered or it
  // never subscribes (BL-073 AP-3 F-4). Bootstrap ordering must not be
  // load-bearing, so the view also retries defensively; this ordering makes the
  // happy path deterministic. Hydrate runs WITHOUT blocking first paint — a
  // hanging status endpoint must never blank the workbench. Polling starts in
  // .finally(), regardless of hydrate outcome.
  const runtimeStatusStore = new RuntimeStatusStore();
  hub.runtimeStatusStore = runtimeStatusStore;
  window.runtimeStatusStore = runtimeStatusStore;

  // Restore the last-active panel (F-B); fall back to 'chat' when the stored id
  // is absent or no longer registered.
  let savedPanel = null;
  try { savedPanel = localStorage.getItem('gepetto.ui.activePanel'); } catch (e) { /* ignore */ }
  hub.switchToPanel(savedPanel && hub.getPanel(savedPanel) ? savedPanel : 'chat');

  runtimeStatusStore
    .hydrate({ timeoutMs: 4000 })
    .finally(() => runtimeStatusStore.startPolling(2000));


  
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
      // Count both pending sources — same as the Governance panel list — so the
      // badge reflects write pendings AND session requests (single source of
      // truth for "open workflows").
      const [writeData, sessionData] = await Promise.all([
        globalAccessClient.listPending(200),
        globalAccessClient.getSessionRequests()
      ]);
      const writeCount = writeData.pending_requests?.length || 0;
      const sessionCount = sessionData.requests?.length || 0;
      const count = writeCount + sessionCount;
      
      if (count === 0) {
        badge.style.display = 'none';
      } else if (writeCount >= 200) {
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
  
  setInterval(updateHealthStatus, 30000);
  setInterval(updatePendingBadge, 10000);
  
  // Badge poll must run AFTER the first health check resolves — otherwise it
  // reads an unknown Access status, early-returns, and the badge stays hidden
  // until a later tick (which made it look tab-dependent).
  updateHealthStatus().then(() => updatePendingBadge());
  
  window.updatePendingBadge = updatePendingBadge;
  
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
