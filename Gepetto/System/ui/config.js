// Gepetto/system/ui/config.js
// Runtime configuration for Gepetto UI
// MUST be loaded before any other scripts
//
// Phase 2.9: UI served via Caddy reverse proxy on port 8080
// All services accessible via same-origin paths (no CORS)

// Allow runtime override via LocalStorage
const routerBaseUrl = localStorage.getItem("gepetto.router.baseUrl");
const routerContract = localStorage.getItem("gepetto.router.contract");

window.GEPETTO_CONFIG = {
  clientId: "gepetto_ui",
  services: {
    router: {
      // Primary Router (vNext on Windows) via Caddy
      primary: {
        name: "vNext",
        baseUrl: "/router",  // Caddy routes to 127.0.0.1:8000
        contract: "vnext"
      },
      // Fallback Router (Legacy on Spark) via Caddy
      fallback: {
        name: "Legacy",
        baseUrl: "/fallback",  // Caddy routes to spark-509a.local:8000
        contract: "legacy"
      }
      // Manual override via LocalStorage (for testing/debugging):
      // localStorage.setItem("gepetto.router.baseUrl", "/fallback");
      // localStorage.setItem("gepetto.router.contract", "legacy");
      // location.reload();
    },
    access: {
      baseUrl: "/access"  // Caddy routes to 127.0.0.1:8100
    }
  }
};
