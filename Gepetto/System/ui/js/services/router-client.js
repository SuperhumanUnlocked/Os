// Gepetto/system/ui/js/services/router-client.js
// Router API client
// Phase 2.9.1 WP-1: Simplified (no fallback, single router)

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

  /**
   * Send chat message
   * @param {string} engine - Model ID or preset name
   * @param {string} message - User prompt
   * @param {boolean} stream - Stream response (default: false)
   * @param {string} correlationId - Optional correlation ID for tracking
   * @returns {Promise<object>} Chat response with content, timing, tokens
   */
  async chat(engine, message, stream = false, correlationId = null) {
    // Build payload (vnext contract: OpenAI-style messages[])
    const payload = {
      engine,
      messages: [
        { role: "user", content: message }
      ],
      stream
    };

    const response = await this.request('POST', '/api/chat', payload, { correlationId });

    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || 'Unknown error');
    }

    return await response.json();
  }
}
