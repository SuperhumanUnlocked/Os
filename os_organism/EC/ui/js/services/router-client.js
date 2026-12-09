// Router client — single router, no fallback
// ESM (BL-185 AP-4c-1): the former window.OS_ORGANISM_CONFIG read is `options.config`.

import { GepettoApiClient } from './api-client.js';

export class RouterClient extends GepettoApiClient {
  /**
   * @param {{config?: object}} [options] - `config` is what was
   *   `window.OS_ORGANISM_CONFIG`. Absent (or no field) = today's defaults:
   *   clientId "gepetto_ui", baseUrl "/router".
   */
  constructor(options = {}) {
    // Robust defaults - no dependency on config structure
    const cfg = (options && options.config) || {};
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
   * Read the paired Router's own release identity. The shell owns validation,
   * display and cancellation; a configured foreign base must never label Os.
   */
  async getOsRelease({ signal } = {}) {
    if (this.baseUrl !== '/router') {
      return { kind: 'unknown', tag: null, rehearsal: null };
    }
    const response = await this.request('GET', '/api/release', null, {
      cache: 'no-store', redirect: 'error', signal,
    });
    if (!response.ok) {
      throw new Error(`Failed to load Os release (HTTP ${response.status})`);
    }
    return await response.json();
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
