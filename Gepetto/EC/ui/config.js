// Gepetto/system/ui/config.js
// Runtime configuration for Gepetto UI
// MUST be loaded before any other scripts
//
// Phase 2.9.1: Single router, no fallback

window.GEPETTO_CONFIG = {
  clientId: "internal_0",
  services: {
    router: {
      primary: {
        name: "Router",
        baseUrl: "/router",
        contract: "vnext"
      }
    },
    access: {
      baseUrl: "/access"
    },
    m2: {
      baseUrl: "/m2"
    }
  }
};
