// Gepetto/system/ui/config.js
// Runtime configuration for Gepetto UI
// MUST be loaded before any other scripts

window.GEPETTO_CONFIG = {
  clientId: "gepetto_ui",
  services: {
    router: { 
      baseUrl: "http://spark-509a.local:8000" 
    },
    access: {
      baseUrl: "http://192.168.50.5:8100"
    }
  }
};
