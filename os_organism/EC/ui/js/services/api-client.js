// ESM (BL-185 AP-4c-1). Uses the host's standard `fetch` and `console`, looked
// up at call time exactly as before; no window/DOM global.
export class GepettoApiClient {
  constructor(baseUrl, clientId) {
    this.baseUrl = baseUrl;
    this.clientId = clientId;
  }

  // Unified request wrapper; returns the raw fetch Response (caller checks .ok / parses).
  async request(method, path, body = null, options = {}) {
    const url = `${this.baseUrl}${path}`;

    const headers = {
      'Content-Type': 'application/json',
      'X-Client-Id': this.clientId,
      ...options.headers
    };

    const config = {
      method,
      headers,
      ...options
    };

    if (body) {
      config.body = JSON.stringify(body);
    }

    try {
      const response = await fetch(url, config);
      return response;
    } catch (error) {
      console.error(`[API Client] Request failed: ${method} ${path}`, error);
      throw error;
    }
  }
}
