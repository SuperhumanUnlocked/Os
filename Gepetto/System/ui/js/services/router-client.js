// Gepetto/system/ui/js/services/router-client.js
// Router API client for Spark LLM backend

class RouterClient extends GepettoApiClient {
  constructor() {
    const baseUrl = window.GEPETTO_CONFIG.services.router.baseUrl;
    const clientId = window.GEPETTO_CONFIG.clientId;
    super(baseUrl, clientId);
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
   * @returns {Promise<object>} { status: "healthy"|"unhealthy" }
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
   * @param {string} correlationId - Optional correlation ID for tracking user action
   * @returns {Promise<object>} Chat response with content, timing, tokens
   */
  async chat(engine, message, stream = false, correlationId = null) {
    const response = await this.request('POST', '/api/chat', {
      engine,
      message,
      stream
    }, { correlationId });

    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.detail || 'Unknown error');
    }

    return await response.json();
  }
}
