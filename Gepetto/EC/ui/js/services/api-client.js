class GepettoApiClient {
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

  // Retained (no longer attached as a header): M2Client.execute() mints the
  // authoritative /execute BODY correlation id via this inherited helper.
  _generateCorrelationId() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) {
      return crypto.randomUUID();
    }

    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
      const r = Math.random() * 16 | 0;
      const v = c === 'x' ? r : (r & 0x3 | 0x8);
      return v.toString(16);
    });
  }
}
