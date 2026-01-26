// Gepetto/system/ui/js/services/heavy-client.js
// Heavy Runtime API client for /api/heavy/* endpoints
// Phase 2.9.2.2: UI Layer
// Version: 1.0.0

class HeavyClient extends GepettoApiClient {
  constructor() {
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.router?.primary?.baseUrl || "/router";
    
    super(baseUrl, clientId);
  }

  /**
   * Get available Heavy profiles
   * @returns {Promise<object>} { profiles: [{id, display, runtime, model, ...}] }
   */
  async getProfiles() {
    const response = await this.request('GET', '/api/heavy/profiles');
    if (!response.ok) {
      throw new Error('Failed to load profiles');
    }
    return await response.json();
  }

  /**
   * Get current Heavy runtime status
   * @returns {Promise<object>} { state, profile_id, activity, health_checks, last_error }
   */
  async getStatus() {
    const response = await this.request('GET', '/api/heavy/status');
    if (!response.ok) {
      throw new Error('Failed to get status');
    }
    return await response.json();
  }

  /**
   * Load a Heavy profile (async, returns immediately)
   * @param {string} profileId - Profile ID to load
   * @returns {Promise<object>} { status: "accepted", profile_id }
   * @throws {Error} 409 if operation in progress
   */
  async load(profileId) {
    const response = await this.request('POST', '/api/heavy/load', {
      profile_id: profileId
    });
    
    if (response.status === 409) {
      const error = new Error('Another operation in progress');
      error.status = 409;
      throw error;
    }
    
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || 'Load failed');
    }
    
    return await response.json();
  }

  /**
   * Stop current Heavy runtime (idempotent)
   * @returns {Promise<object>} { status: "stopped" }
   */
  async stop() {
    const response = await this.request('POST', '/api/heavy/stop');
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || 'Stop failed');
    }
    return await response.json();
  }

  /**
   * Send chat message to Heavy runtime
   * @param {object} request - { messages: [{role, content}], temperature, max_tokens }
   * @returns {Promise<object>} { content, tokens, timing }
   * @throws {Error} 503 if runtime not ready
   */
  async chat(request) {
    const response = await this.request('POST', '/api/heavy/chat', request);
    
    if (response.status === 503) {
      const error = new Error('Heavy runtime not ready');
      error.status = 503;
      throw error;
    }
    
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || 'Chat failed');
    }
    
    return await response.json();
  }
}
