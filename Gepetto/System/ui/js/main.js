// Gepetto/system/ui/js/main.js
// Bootstrap - Initialize ServiceHub and register panels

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
  
  hub.registerPanel(chatPanel);
  hub.registerPanel(pendingPanel);
  
  // Default to Chat panel
  hub.switchToPanel('chat');
  
  // Expose for debugging
  window.serviceHub = hub;
  
  console.log('[Gepetto UI] ServiceHub initialized with 2 panels');
  
})();
