// NO state, NO caching, NO retries

class ServiceRegistry {
  static getRouterBaseUrl() {
    return window.GEPETTO_CONFIG.services.router.baseUrl;
  }

  static getAccessBaseUrl() {
    return window.GEPETTO_CONFIG.services.access.baseUrl;
  }

  static async routerHealth() {
    const client = new RouterClient();
    return await client.health();
  }

  // Returns Access health, or { status: 'unknown' } when AccessClient has no health().
  static async accessHealth() {
    const client = new AccessClient();
    // Only if health() exists on AccessClient
    if (typeof client.health === 'function') {
      return await client.health();
    }
    return { status: 'unknown', message: 'No health endpoint' };
  }
}

window.ServiceRegistry = ServiceRegistry;
