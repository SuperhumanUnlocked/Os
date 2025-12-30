// Gepetto/system/ui/js/services/service-registry.js
// Central config facade for service base URLs
// NO state, NO caching, NO retries

class ServiceRegistry {
  /**
   * Get Router service base URL
   * @returns {string} Router base URL
   */
  static getRouterBaseUrl() {
    return window.GEPETTO_CONFIG.services.router.baseUrl;
  }

  /**
   * Get Access service base URL
   * @returns {string} Access base URL
   */
  static getAccessBaseUrl() {
    return window.GEPETTO_CONFIG.services.access.baseUrl;
  }

  /**
   * Check Router service health (thin wrapper, no cache)
   * @returns {Promise<object>} Health status
   */
  static async routerHealth() {
    const client = new RouterClient();
    return await client.health();
  }

  /**
   * Check Access service health (thin wrapper, no cache)
   * @returns {Promise<object>} Health status or unknown if not implemented
   */
  static async accessHealth() {
    const client = new AccessClient();
    // Only if health() exists on AccessClient
    if (typeof client.health === 'function') {
      return await client.health();
    }
    return { status: 'unknown', message: 'No health endpoint' };
  }
}

// Global export for debugging
window.ServiceRegistry = ServiceRegistry;
