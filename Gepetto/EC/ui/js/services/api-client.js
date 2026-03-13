// Gepetto/system/ui/js/services/api-client.js
// Base API client with unified request handling

class GepettoApiClient {
  constructor(baseUrl, clientId) {
    this.baseUrl = baseUrl;
    this.clientId = clientId;
  }

  /**
   * Unified request wrapper
   * @param {string} method - HTTP method
   * @param {string} path - API path (e.g., '/api/models')
   * @param {object} body - Request body (optional)
   * @param {object} options - Additional options (optional)
   * @param {string} options.correlationId - Correlation ID for request tracking (optional)
   * @returns {Promise<Response>}
   */
  async request(method, path, body = null, options = {}) {
    const url = `${this.baseUrl}${path}`;
    
    // Use provided correlationId or generate new one
    const correlationId = options.correlationId || this._generateCorrelationId();

    const headers = {
      'Content-Type': 'application/json',
      'X-Client-Id': this.clientId,
      'X-Correlation-Id': correlationId,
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

  /**
   * Generate UUID v4 for correlation tracking
   * @private
   * @returns {string} UUID v4
   */
  _generateCorrelationId() {
    // Use crypto.randomUUID if available (modern browsers)
    if (typeof crypto !== 'undefined' && crypto.randomUUID) {
      return crypto.randomUUID();
    }
    
    // Fallback: Math.random based UUID v4
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
      const r = Math.random() * 16 | 0;
      const v = c === 'x' ? r : (r & 0x3 | 0x8);
      return v.toString(16);
    });
  }
}
