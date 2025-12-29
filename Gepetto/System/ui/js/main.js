// Gepetto/system/ui/js/main.js
// Bootstrap - Config validation only

(function() {
  'use strict';
  
  // Verify config loaded
  if (!window.GEPETTO_CONFIG) {
    console.error('[Gepetto UI] FATAL: config.js not loaded');
    // No alert, no UI manipulation - just log and die
    return;
  }
  
  console.log('[Gepetto UI] Config loaded:', window.GEPETTO_CONFIG);
  
})();
