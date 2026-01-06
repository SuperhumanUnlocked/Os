// Gepetto/system/ui/js/services/router-client.js
// Router API client with automatic fallback support
// Phase 2.8 Sprint 3 - WP 3.4: Dual Router with Automatic Failover
// FIXED: Accept "degraded" as valid (ChatGPT design correction)

class RouterClient extends GepettoApiClient {
  constructor() {
    // CRITICAL: super() MUST be called FIRST before accessing 'this'
    const clientId = window.GEPETTO_CONFIG.clientId;
    super('', clientId);  // Empty baseUrl, will be set after router selection
    
    // NOW we can set instance properties (after super() call)
    // Read router config from GEPETTO_CONFIG (Single Source of Truth)
    const routerConfig = window.GEPETTO_CONFIG.services.router;
    
    this.primaryRouter = {
      name: routerConfig.primary.name,
      baseUrl: routerConfig.primary.baseUrl,
      contract: routerConfig.primary.contract
    };
    
    this.fallbackRouter = {
      name: routerConfig.fallback.name,
      baseUrl: routerConfig.fallback.baseUrl,
      contract: routerConfig.fallback.contract
    };
    
    this.activeRouter = null;  // Determined at runtime
    this.isManualOverride = false;  // Check LocalStorage
    this.routerSelectionAttempted = false;  // Track if selectRouter() was called
  }

  /**
   * Select active router based on health probes
   * Priority: Primary (vNext) → Fallback (Legacy)
   * If LocalStorage override is set, skip probing and use override
   */
  async selectRouter() {
    if (this.routerSelectionAttempted) {
      return;  // Already attempted, don't retry
    }
    
    this.routerSelectionAttempted = true;
    
    // Check for manual override
    const overrideUrl = localStorage.getItem("gepetto.router.baseUrl");
    const overrideContract = localStorage.getItem("gepetto.router.contract");
    
    if (overrideUrl || overrideContract) {
      this.isManualOverride = true;
      this.activeRouter = {
        name: overrideContract === 'legacy' ? 'Legacy (Pinned)' : 'vNext (Pinned)',
        baseUrl: overrideUrl || this.primaryRouter.baseUrl,
        contract: overrideContract || this.primaryRouter.contract
      };
      this.baseUrl = this.activeRouter.baseUrl;
      console.log(`[RouterClient] Manual override active: ${this.activeRouter.name}`);
      return;
    }
    
    // Probe primary router
    try {
      await this.probeHealth(this.primaryRouter.baseUrl, 10000);  // 10s for cold start tolerance
      this.activeRouter = this.primaryRouter;
      this.baseUrl = this.activeRouter.baseUrl;
      console.log('[RouterClient] Primary router selected (vNext)');
      return;
    } catch (e) {
      console.warn('[RouterClient] Primary router unavailable, trying fallback...', e.message);
    }
    
    // Probe fallback router
    try {
      await this.probeHealth(this.fallbackRouter.baseUrl, 10000);  // 10s for cold start tolerance
      this.activeRouter = this.fallbackRouter;
      this.baseUrl = this.activeRouter.baseUrl;
      console.warn('[RouterClient] Fallback router selected (Legacy)');
      return;
    } catch (e) {
      console.error('[RouterClient] Both routers unavailable', e.message);
      throw new Error('No router available - both Primary and Fallback are offline');
    }
  }

  /**
   * Probe router health endpoint with timeout
   * 
   * CRITICAL FIX (ChatGPT design correction):
   * Router is UP if it responds with HTTP 200, regardless of status field.
   * - status: "healthy" → All backends up
   * - status: "degraded" → Some backends up (STILL USABLE!)
   * - status: "unhealthy" → All backends down (STILL RESPONDS!)
   * 
   * Only NETWORK errors (timeout, connection refused) should trigger fallback.
   * 
   * @param {string} baseUrl - Router base URL
   * @param {number} timeoutMs - Timeout in milliseconds
   * @throws {Error} Only on network errors (timeout, connection refused)
   */
  async probeHealth(baseUrl, timeoutMs) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    
    try {
      const response = await fetch(`${baseUrl}/api/health`, {
        signal: controller.signal,
        method: 'GET'
      });
      clearTimeout(timeoutId);
      
      // CRITICAL FIX: Accept any HTTP 200, don't check status field
      // Router decides backend selection, UI just checks if router is reachable
      if (!response.ok) {
        throw new Error(`Health check failed: HTTP ${response.status}`);
      }
      
      // Parse response for logging (but don't fail on status)
      // Accepted statuses: "starting" (cold start), "healthy", "degraded", "unhealthy"
      // All mean router is UP and reachable
      const data = await response.json();
      console.log(`[RouterClient] Health probe success: ${baseUrl} status=${data.status}`);
      
      return true;
    } catch (e) {
      clearTimeout(timeoutId);
      if (e.name === 'AbortError') {
        throw new Error(`Health probe timeout (${timeoutMs}ms)`);
      }
      throw new Error(`Health probe failed: ${e.message}`);
    }
  }

  /**
   * Get active router info for UI display
   * @returns {object|null} { name, baseUrl, contract } or null if not selected
   */
  getActiveRouter() {
    return this.activeRouter;
  }

  /**
   * List available models/engines
   * @returns {Promise<object>} { engines: [...] }
   */
  async listModels() {
    // Ensure router selected
    if (!this.activeRouter) {
      await this.selectRouter();
    }
    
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
    // Ensure router selected
    if (!this.activeRouter) {
      await this.selectRouter();
    }
    
    const response = await this.request('GET', '/api/health');
    if (!response.ok) {
      throw new Error('Health check failed');
    }
    return await response.json();
  }

  /**
   * Send chat message with automatic fallback on network error
   * @param {string} engine - Model ID or preset name
   * @param {string} message - User prompt
   * @param {boolean} stream - Stream response (default: false)
   * @param {string} correlationId - Optional correlation ID for tracking user action
   * @returns {Promise<object>} Chat response with content, timing, tokens
   */
  async chat(engine, message, stream = false, correlationId = null) {
    // Ensure router selected
    if (!this.activeRouter) {
      await this.selectRouter();
    }
    
    // Build payload based on active router's contract
    let payload;
    if (this.activeRouter.contract === "vnext") {
      // Router vNext: OpenAI-style messages[]
      payload = {
        engine,
        messages: [
          { role: "user", content: message }
        ],
        stream
      };
    } else if (this.activeRouter.contract === "legacy") {
      // Legacy Router: simple message string
      payload = {
        engine,
        message,
        stream
      };
    } else {
      throw new Error(`Unknown contract: ${this.activeRouter.contract}`);
    }

    // Try request with fallback on network error
    try {
      const response = await this.request('POST', '/api/chat', payload, { correlationId });

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Unknown error');
      }

      return await response.json();
    } catch (e) {
      // If network error AND not manual override AND currently on primary → try fallback
      if (!this.isManualOverride && this.activeRouter === this.primaryRouter) {
        console.warn('[RouterClient] Request failed on primary, trying fallback...', e.message);
        
        // Switch to fallback
        this.activeRouter = this.fallbackRouter;
        this.baseUrl = this.fallbackRouter.baseUrl;
        
        // Notify UI about router switch (if handler registered)
        if (window.onRouterSwitch) {
          window.onRouterSwitch(this.activeRouter);
        }
        
        // Rebuild payload for fallback contract
        if (this.activeRouter.contract === "vnext") {
          payload = {
            engine,
            messages: [{ role: "user", content: message }],
            stream
          };
        } else if (this.activeRouter.contract === "legacy") {
          payload = {
            engine,
            message,
            stream
          };
        }
        
        // Retry once on fallback
        try {
          const response = await this.request('POST', '/api/chat', payload, { correlationId });
          
          if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || 'Unknown error');
          }
          
          return await response.json();
        } catch (retryError) {
          console.error('[RouterClient] Fallback request also failed', retryError.message);
          throw new Error(`Both routers failed. Primary: ${e.message}, Fallback: ${retryError.message}`);
        }
      }
      
      // Either manual override, already on fallback, or non-network error → propagate
      throw e;
    }
  }
}
