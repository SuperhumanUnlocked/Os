// Gepetto/system/ui/js/services/heavy-client.js
// Heavy Runtime API client for /api/heavy/* endpoints
// Phase 2.9.2.2: UI Layer
// Phase 2.9.4C3-3: Override Controls (resolvePreview, extended load)
// Version: 1.1.0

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
   * Preview resolved launch parameters (C3-3)
   * Calls Agent /resolve via Router passthrough. Display only - Start uses server truth.
   * @param {string} profileId - e.g. "vllm-qwen32b-fp4"
   * @param {object} overrides - { kv_cache_budget: 0.85 }
   * @returns {Promise<object>} { validated, warnings[], effective_launch, agent_down? }
   */
  async resolvePreview(profileId, overrides = {}) {
    const response = await this.request('POST', '/api/heavy/resolve-preview', {
      profile_id: profileId,
      overrides: overrides
    });
    
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      // Agent down is a valid state, not an exception
      if (data.agent_down) {
        return { validated: false, agent_down: true, warnings: [], effective_launch: null };
      }
      throw new Error(data.detail || 'Resolve preview failed');
    }
    
    return await response.json();
  }

  /**
   * Load a Heavy profile (async, returns immediately)
   * C3-3: Extended with optional overrides - server resolves internally
   * @param {string} profileId - Profile ID to load
   * @param {object|null} overrides - Optional: { kv_cache_budget: 0.85 }
   * @returns {Promise<object>} { status: "accepted", profile_id }
   * @throws {Error} 409 if operation in progress
   */
  async load(profileId, overrides = null) {
    const body = { profile_id: profileId };
    if (overrides && Object.keys(overrides).length > 0) body.overrides = overrides;
    
    const response = await this.request('POST', '/api/heavy/load', body);
    
    if (response.status === 409) {
      const error = new Error('Another operation in progress');
      error.status = 409;
      throw error;
    }
    
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || data.error || 'Load failed');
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

  // === Ollama Lifecycle (AP-12a) ===

  /**
   * Start Ollama daemon via Agent2
   * @returns {Promise<object>} { status: "started" }
   */
  async ollamaStart() {
    const response = await this.request('POST', '/api/ollama/start');
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || 'Ollama start failed');
    }
    return await response.json();
  }

  /**
   * Stop Ollama daemon via Agent2
   * @returns {Promise<object>} { status: "stopped" }
   */
  async ollamaStop() {
    const response = await this.request('POST', '/api/ollama/stop');
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || 'Ollama stop failed');
    }
    return await response.json();
  }

  /**
   * Ollama daemon status via Agent2
   * @returns {Promise<object>} { active: true/false }
   */
  async ollamaStatus() {
    const response = await this.request('GET', '/api/ollama/status');
    if (!response.ok) {
      throw new Error('Ollama status check failed');
    }
    return await response.json();
  }

  /**
   * List installed Ollama models via Agent2
   * @returns {Promise<object>} { models: [{id, display}] }
   */
  async ollamaModels() {
    const response = await this.request('GET', '/api/ollama/models');
    if (!response.ok) {
      // BL-035: Graceful empty when Ollama is stopped (503) — no error spam
      return { models: [] };
    }
    return await response.json();
  }

}
