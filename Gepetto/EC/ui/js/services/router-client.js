// Router client — single router, no fallback

class RouterClient extends GepettoApiClient {
  constructor() {
    // Robust defaults - no dependency on config structure
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.router?.primary?.baseUrl || "/router";
    
    super(baseUrl, clientId);
    
    this.name = "Router";
    this.contract = "vnext";  // Constant, no switching
  }

  /**
   * Get router info for UI display
   * @returns {object} { name, contract }
   */
  getRouterInfo() {
    return {
      name: this.name,
      contract: this.contract
    };
  }

  /**
   * List available models/engines
   * @returns {Promise<object>} { engines: [...] }
   */
  async listModels() {
    const response = await this.request('GET', '/api/models');
    if (!response.ok) {
      throw new Error('Failed to load models');
    }
    return await response.json();
  }

  /**
   * Health check
   * @returns {Promise<object>} { status: "healthy"|"degraded"|"unhealthy" }
   */
  async health() {
    const response = await this.request('GET', '/api/health');
    if (!response.ok) {
      throw new Error('Health check failed');
    }
    return await response.json();
  }
}
