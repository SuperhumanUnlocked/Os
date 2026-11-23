// ESM (BL-185 AP-4c-1): the former window.GEPETTO_CONFIG reads are
// `options.config`, REQUIRED as before (no default; absent = TypeError).
import { GepettoApiClient } from './api-client.js';

/**
 * Structured error for the per-client workspace_root apply path.
 * Carries the HTTP status, the backend reason code (`error`), and the
 * human-readable backend message so callers can render the message
 * inline and classify the error.
 */
export class WorkspaceRootError extends Error {
  constructor({ status, error, message, body }) {
    super(message || error || `HTTP ${status}`);
    this.name = 'WorkspaceRootError';
    this.status = status;       // numeric HTTP status (400, 500, ...)
    this.error = error || null; // backend reason code, e.g. 'workspace_root_not_found'
    this.body = body || null;   // full parsed body for debug/title
  }
}

/**
 * Structured error for pending-operation mutation endpoints (approve / reject).
 * Carries HTTP status and the full response body so callers can render a
 * specific message (race-lost, domain failure, etc.) instead of a generic
 * fallback. Body shape varies by status:
 *   - 409/422: `PendingOperationResultDTO` (carries `outcome`, `reason`,
 *     `resolved_by`, `resolved_at`, `failure_class`, ...)
 *   - 400/403/404/500: legacy `{ status, error, message }` shape
 */
export class PendingOperationError extends Error {
  constructor({ status, message, body }) {
    super(message || `HTTP ${status}`);
    this.name = 'PendingOperationError';
    this.status = status;     // numeric HTTP status (409, 422, ...)
    this.body = body || null; // full parsed body (DTO or legacy shape)
  }
}

/**
 * The HTTP statuses at which the two Observer control routes answer an
 * `ObserverActionResponse` body (EC/file_service/dtos/ui/observer.py): the
 * body decides, never the status (BL-192 AP-7, WO-7-D).
 */
const OBSERVER_ACTION_STATUSES = Object.freeze([200, 403, 409, 503, 500]);

export class AccessClient extends GepettoApiClient {
  /**
   * @param {{config: object}} options - `config` is what was
   *   `window.GEPETTO_CONFIG`; required, exactly as before (a missing one
   *   throws the same TypeError). The base URL is
   *   `config.services.access.baseUrl`, the expression
   *   `ServiceRegistry.getAccessBaseUrl()` evaluated; it is read here
   *   directly because service-registry imports this file (no cycle).
   */
  constructor(options = {}) {
    const config = options && options.config;
    const baseUrl = config.services.access.baseUrl;
    const clientId = config.clientId;
    super(baseUrl, clientId);
  }

  /**
   * List pending write requests.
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
      await this._throwPendingError(response, requestId, 'approve');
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
      await this._throwPendingError(response, requestId, 'reject');
    }
    return await response.json();
  }

  /**
   * Parse the response body of a failed approve/reject request and throw a
   * `PendingOperationError` whose `message` carries the most informative
   * backend text available. Body shapes handled:
   *   - 409/422: `PendingOperationResultDTO` — prefer `reason`, then a
   *     synthesized race-lost line if `outcome === 'not_pending'` and
   *     `resolved_by` is populated, otherwise `outcome` itself.
   *   - 400/403/404/500: legacy `{ status, error, message }` — prefer
   *     `message`, then `error`.
   *   - Unparseable body or fully empty: fall back to the legacy fixstring
   *     so the caller's toast still reads naturally.
   *
   * Never throws on the parse itself; resilience over precision.
   */
  async _throwPendingError(response, requestId, action) {
    let body = null;
    try {
      body = await response.json();
    } catch (_parseErr) {
      body = null;
    }

    let message = null;
    if (body && typeof body === 'object') {
      if (body.reason) {
        message = body.reason;
      } else if (body.outcome === 'not_pending' && body.resolved_by) {
        const when = body.resolved_at ? ` at ${body.resolved_at}` : '';
        message = `Already resolved by ${body.resolved_by}${when}`;
      } else if (body.message) {
        message = body.message;
      } else if (body.error) {
        message = body.error;
      } else if (body.outcome) {
        message = `outcome=${body.outcome}`;
      }
    }
    if (!message) {
      message = `Failed to ${action} request: ${requestId}`;
    }

    throw new PendingOperationError({
      status: response.status,
      message,
      body,
    });
  }

  /**
   * Read file preview (first N lines)
   *
   * INTENTIONAL UI-LOCAL DEVIATION (BL-122 AP-5, T4). The canonical
   * access_read_preview.lines default is 80 (contracts/tool_catalog.py); this
   * client asks for 50 because the value sizes the preview MODAL viewport,
   * not the protocol. It is a presentation choice, deliberately not the
   * contract default, and it stays inside the canonical LINES bounds (1-500)
   * so it is always a legal request. Do NOT "fix" this to 80 to match the
   * contract -- change it only if the modal's sizing changes.
   *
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

  // Ops Endpoints (WP-2.7.2)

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

  // Session Request Endpoints (WP-2.7.3)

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
      const error = new Error(data.error || data.message || `HTTP ${response.status}`);
      error.status = response.status;   // F185-18: the refusal wording reads it
      throw error;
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
      const error = new Error(data.error || data.message || `HTTP ${response.status}`);
      error.status = response.status;   // F185-18: the refusal wording reads it
      throw error;
    }
    return await response.json();
  }

  // Client Settings Endpoints — capability grants (BL-165)

  /**
   * Get all governance slots, the grant vocabulary and the approved-session validity.
   * @returns {Promise<object>} { status: "success",
   *   clients: [{client_id, display_name, grants: {cluster: {kind: mode}}, workspace_root, ...}],
   *   grant_vocabulary: { clusters: {cluster: [kind, ...]}, modes: ["auto", "session", "confirmation"] },
   *   session_ttl: "4 hours" }
   */
  async getClientSettings() {
    const response = await this.request('GET', '/ops/clients');
    if (!response.ok) {
      throw new Error(`Failed to get client settings: HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Set one capability grant for a slot (replaces that pair's mode).
   * @param {string} slotId - Target client slot ID
   * @param {object} grant - { cluster, kind, mode }
   * @returns {Promise<object>} { status: "success", slot_id, updated: {cluster, kind, mode},
   *   grants: {...}, pending_remaining_manual }
   */
  async setClientGrant(slotId, grant) {
    const response = await this.request('PUT', `/ops/clients/${slotId}/grants`, grant);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.message || data.error || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Revoke one capability grant for a slot (the pair becomes "not granted").
   * @returns {Promise<object>} { status: "success", slot_id, updated: {cluster, kind, mode: null},
   *   revoked: bool, grants: {...} }
   */
  async revokeClientGrant(slotId, cluster, kind) {
    const path = `/ops/clients/${slotId}/grants/${encodeURIComponent(cluster)}/${encodeURIComponent(kind)}`;
    const response = await this.request('DELETE', path);
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.message || data.error || `HTTP ${response.status}`);
    }
    return await response.json();
  }

  /**
   * Preview side-effects of a per-client workspace_root change.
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
   * Apply a per-client workspace_root change.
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

  // Observer control (BL-192 AP-7, WO-7-D): the two governed actions, through
  // S1 (`observer_control`), never to the Observer itself.

  /**
   * Ask the paired Observer for a scan.
   * @param {{scope: string, mode: 'normal'|'recovery'}} body
   * @returns {Promise<{httpStatus: number, body: (object|null)}>} the answer
   *   body on 200, 403, 409, 503 and 500 alike (never a throw on those);
   *   another status or no answer rejects.
   */
  async observerRequestScan(body) {
    return this._observerAction('/ops/observer/request-scan', body);
  }

  /**
   * Set the schedule of a scope.
   * @param {{scope: string, cadence: 'No'|'Daily'|'Weekly'|'Monthly'}} body
   * @returns {Promise<{httpStatus: number, body: (object|null)}>} as observerRequestScan
   */
  async observerConfigureSchedule(body) {
    return this._observerAction('/ops/observer/configure-schedule', body);
  }

  async _observerAction(path, body) {
    const response = await this.request('POST', path, body);
    let parsed = null;
    try {
      parsed = await response.json();
    } catch (_parseErr) {
      parsed = null;
    }
    if (!OBSERVER_ACTION_STATUSES.includes(response.status)) {
      const error = new Error(`HTTP ${response.status}`);
      error.status = response.status;
      error.body = parsed;
      throw error;
    }
    return { httpStatus: response.status, body: parsed && typeof parsed === 'object' ? parsed : null };
  }
}
