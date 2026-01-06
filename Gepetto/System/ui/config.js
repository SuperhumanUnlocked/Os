// Gepetto/system/ui/config.js
// Runtime configuration for Gepetto UI
// MUST be loaded before any other scripts

// Allow runtime override via LocalStorage
const routerBaseUrl = localStorage.getItem("gepetto.router.baseUrl");
const routerContract = localStorage.getItem("gepetto.router.contract");

window.GEPETTO_CONFIG = {
  clientId: "gepetto_ui",
  services: {
    router: {
      // Primary Router (vNext on Windows)
      primary: {
        name: "vNext",
        baseUrl: "http://127.0.0.1:8000",
        contract: "vnext"
      },
      // Fallback Router (Legacy on Spark)
      fallback: {
        name: "Legacy",
        baseUrl: "http://spark-509a.local:8000",
        contract: "legacy"
      }
      // Manual override via LocalStorage (for testing/debugging):
      // localStorage.setItem("gepetto.router.baseUrl", "http://spark-509a.local:8000");
      // localStorage.setItem("gepetto.router.contract", "legacy");
      // location.reload();
    },
    access: {
      baseUrl: ""  // Empty = same origin as UI (Same-Origin: no CORS!)
    }
  }
};
