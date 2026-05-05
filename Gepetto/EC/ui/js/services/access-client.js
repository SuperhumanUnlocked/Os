// Gepetto/system/ui/js/services/access-client.js
// Access Service API client for filesystem operations and pending approvals
// Uses ServiceRegistry for base URL

/**
 * Structured error for the per-client workspace_root apply path
 * (BL-051 AP-10.5b F5). Carries the HTTP status, the backend reason
 * code (`error`), and the human-readable backend message so callers
 * can render the message inline and classify the error.
 */
class WorkspaceRootError extends Error {
  constructor({ status, error, message, body }) {
    super(message || error || `HTTP ${status}`);
    this.name = 'WorkspaceRootError';
    this.status = status;       // numeric HTTP status (400, 500, ...)
    this.error = error || null; // backend reason code, e.g. 'workspace_root_not_found'
    this.body = body || null;   // full parsed body for debug/title
  }
}

class AccessClient extends GepettoApiClient {
  constructor() {
    const baseUrl = ServiceRegistry.getAccessBaseUrl();
    const clientId = window.GEPETTO_CONFIG.clientId;
    super(baseUrl, clientId);
  }

  /**
   * List pending write requests (server-side filtered by visible_client_ids)
   * @param {number} limit - Max number of results (default 50, max 100)
   * @returns {Promise<object>} { status: "success", count: N, pending_requests: [...] }
   */
  async listPending(limit = 50) {
    const response = await this.request('GET', `/ops/pending?limit=${limit}`);
    if (!response.ok) {
      throw new Error('Failed to list pending requests');
    }
    return await response.json();
  }

  /**
   * Get single pending request details (metadata only, no payload)
   * @param {string} requestId - Pending request ID
   * @returns {Promise<object>} { status: "success", request: {...} }
   */
  async getPending(requestId) {
    const response = await this.request('GET', `/ops/pending/${requestId}`);
    if (!response.ok) {
      throw new Error(`Failed to get pending request: ${requestId}`);
    }
    return await response.json();
  }

  /**
   * Approve and execute pending request
   * @param {string} requestId - Pending request ID
   * @returns {Promise<object>} { status: "executed", request_id, correlation_id, message }
   */
  async approvePending(requestId) {
    // NO body - approval is header-only client_id
    const response = await this.request('POST', `/ops/pending/${requestId}/approve`);
    if (!response.ok) {
      throw new Error(`Failed to approve request: ${requestId}`);
    }
    return await response.json();
  }

  /**
   * Reject and cleanup pending request
   * @param {string} requestId - Pending request ID
   * @returns {Promise<object>} { status: "rejected", request_id, correlation_id, message }
   */
  async rejectPending(requestId) {
    // NO body - rejection is header-only client_id
    const response = await this.request('POST', `/ops/pending/${requestId}/reject`);
    if (!response.ok) {
      throw new Error(`Failed to reject request: ${requestId}`);
    }
    return await response.json();
  }

  /**
   * Read file preview (first N lines)
   * @param {string} path - File path (workspace-relative)
   * @param {number} lines - Number of lines to read (default 50, UI preference)
   * @returns {Promise<object>} { status: "success", path, content, lines_returned }
   */
  async readPreview(path, lines = 50) {
    // Body: ONLY path and lines (client_id comes from header via api-client.js)
    const response = await this.request('POST', '/access_read_preview', {
      path,
      lines
    });
    if (!response.ok) {
      throw new Error(`Failed to read preview: ${path}`);
    }
    return await response.json();
  }

  /**
   * Health check (optional, if Access Service implements /health)
   * @returns {Promise<object>} { status: "healthy"|"unhealthy" }
   */
  async health() {
    const response = await this.request('GET', '/health');
    if (!response.ok) {
      throw new Error('Access service health check failed');
    }
    return await response.json();
  }

  // === Ops Endpoints (WP-2.7.2) ===

  /**
   * Get current workspace root
   * @returns {Promise<object>} { status: "success", workspace_root: "D:\\ai" }
   */
  async getWorkspaceCurrent() {
    const response = await this.request('GET', '/ops/workspace/current');
    if (!response.ok) {
      throw new Error(`Failed to get workspace: HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Set new workspace root (hot reload + session revocation)
   * @param {object} body - { workspace_root: "D:\\ai\\Gepetto" }
   * @returns {Promise<object>} { status: "ok", workspace_root, sessions_revoked }
   */
  async setWorkspaceRoot(body) {
    const response = await this.request('POST', '/ops/workspace/set', body);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * List active sessions
   * @returns {Promise<object>} { status: "success", sessions: [...] }
   */
  async getSessionsList() {
    const response = await this.request('GET', '/ops/sessions/list');
    if (!response.ok) {
      throw new Error(`Failed to list sessions: HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Revoke session (idempotent)
   * @param {object} body - { client_id: "claude_desktop" }
   * @returns {Promise<object>} { status: "ok", revoked: true/false }
   */
  async revokeSession(body) {
    const response = await this.request('POST', '/ops/sessions/revoke', body);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  // === Session Request Endpoints (WP-2.7.3) ===

  /**
   * List pending session requests
   * @returns {Promise<object>} { status: "success", count: N, requests: [...] }
   */
  async getSessionRequests() {
    const response = await this.request('GET', '/ops/sessions/requests');
    if (!response.ok) {
      throw new Error(`Failed to list session requests: HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Approve session request (creates active session)
   * @param {object} body - { target_client_id: "claude_desktop" }
   * @returns {Promise<object>} { status: "ok", approved: true, session: {...} }
   */
  async approveSessionRequest(body) {
    const response = await this.request('POST', '/ops/sessions/requests/approve', body);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Deny session request (cleanup without creating session)
   * @param {object} body - { target_client_id: "claude_desktop" }
   * @returns {Promise<object>} { status: "ok", denied: true }
   */
  async denySessionRequest(body) {
    const response = await this.request('POST', '/ops/sessions/requests/deny', body);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  // === Client Settings Endpoints (WP 3.3b — AD-3.15) ===

  /**
   * Get all client approval settings
   * @returns {Promise<object>} { status: "success", clients: [{client_id, read_auto_approve, write_auto_approve, ...}] }
   */
  async getClientSettings() {
    const response = await this.request('GET', '/ops/clients');
    if (!response.ok) {
      throw new Error(`Failed to get client settings: HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Update approval settings for a specific client
   * @param {string} clientId - Target client ID
   * @param {object} settings - { read_auto_approve: bool, write_auto_approve: bool }
   * @returns {Promise<object>} { status: "success", client_id, updated: {...} }
   */
  async updateClientSettings(clientId, settings) {
    const response = await this.request('PUT', `/ops/clients/${clientId}`, settings);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Preview side-effects of a per-client workspace_root change (BL-051 AP-10).
   * Read-only. Reports affected sessions and pending requests across the three
   * orthogonal pending-state stores. Advisory — apply recomputes at commit time.
   * @param {string} slotId - Target client slot ID (e.g. "external_1")
   * @param {object} body - { workspace_root: "D:\\Projects\\Gepetto" }
   * @returns {Promise<object>} { status: "success", slot_id, preview: WorkspaceRootChangePreviewDTO }
   *   preview fields: current_root, proposed_root, would_invalidate_active_session,
   *   affected_session_ids[], would_invalidate_session_request,
   *   would_invalidate_pending_writes, affected_pending_request_ids[]
   */
  async previewClientWorkspaceRoot(slotId, body) {
    const response = await this.request('POST', `/ops/clients/${slotId}/workspace_root/preview`, body);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || data.message || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Apply a per-client workspace_root change (BL-051 AP-10).
   * Idempotent when proposed value matches current. Invalidates the slot's
   * active session (if any), pending session request, and pending write
   * requests on a real change. Side-effects are scoped to slot_id only.
   * @param {string} slotId - Target client slot ID
   * @param {object} body - { workspace_root: "D:\\Projects\\Gepetto" }
   * @returns {Promise<object>} { status: "success", slot_id, result: {...} }
   */
  async updateClientWorkspaceRoot(slotId, body) {
    const response = await this.request('PUT', `/ops/clients/${slotId}/workspace_root`, body);
    if (!response.ok) {
      let data = null;
      try {
        data = await response.json();
      } catch (e) {
        // non-JSON body (network proxy error page, etc.)
      }
      throw new WorkspaceRootError({
        status: response.status,
        error: data && data.error,
        message: data && data.message,
        body: data,
      });
    }
    return await response.json();
  }
}
