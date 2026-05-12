// Gepetto/EC/ui/config.js
// Runtime configuration for Gepetto UI
// MUST be loaded before any other scripts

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
