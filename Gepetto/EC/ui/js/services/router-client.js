// Gepetto/system/ui/js/services/router-client.js
// Router API client
// Phase 2.9.1 WP-1: Simplified (no fallback, single router)
// Phase 2.9.2.2: Added Ollama endpoints for segment support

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

  // ==========================================================================
  // Ollama Endpoints (Phase 2.9.2.2)
  // ==========================================================================

  /**
   * List curated Ollama models
   * @returns {Promise<object>} { models: [{id, display_name, ...}] }
   */
  async getOllamaModels() {
    const response = await this.request('GET', '/api/ollama/models');
    if (!response.ok) {
      throw new Error('Failed to load Ollama models');
    }
    return await response.json();
  }

  /**
   * Send chat to Ollama with full message history
   * @param {object} request - { model, messages: [{role, content}], temperature, max_tokens }
   * @returns {Promise<object>} { content, tokens, timing, engine_used }
   */
  async ollamaChat(request) {
    const response = await this.request('POST', '/api/ollama/chat', request);
    
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || data.error || 'Ollama chat failed');
    }
    
    return await response.json();
  }
}
