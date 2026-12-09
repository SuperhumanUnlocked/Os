// NO state, NO caching, NO retries
// ESM (BL-185 AP-4c-1): each former window.OS_ORGANISM_CONFIG read takes
// `{ config }`. No defaults where there were none: the base-URL getters
// throw on a missing config, as before; routerHealth keeps RouterClient's
// own defaults.

import { RouterClient } from './router-client.js';
import { AccessClient } from './access-client.js';

export class ServiceRegistry {
  static getRouterBaseUrl({ config } = {}) {
    return config.services.router.baseUrl;
  }

  static getAccessBaseUrl({ config } = {}) {
    return config.services.access.baseUrl;
  }

  static async routerHealth({ config } = {}) {
    const client = new RouterClient({ config });
    return await client.health();
  }

  // Returns Access health, or { status: 'unknown' } when AccessClient has no health().
  static async accessHealth({ config } = {}) {
    const client = new AccessClient({ config });
    // Only if health() exists on AccessClient
    if (typeof client.health === 'function') {
      return await client.health();
    }
    return { status: 'unknown', message: 'No health endpoint' };
  }
}
