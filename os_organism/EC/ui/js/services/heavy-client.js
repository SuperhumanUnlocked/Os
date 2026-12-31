// ESM (BL-185 AP-4c-1): the former window.OS_ORGANISM_CONFIG read is `options.config`.
import { OsApiClient } from './api-client.js';

export class HeavyClient extends OsApiClient {
  async trial(action = '', body = null) {
    const path = '/api/heavy/trial' + (action ? '/' + action : '');
    const response = await this.request(action ? 'POST' : 'GET', path, body, {
      cache: 'no-store', ...(!action && { signal: AbortSignal.timeout(15000) }),
    });
    // A Trial transport failure cannot settle the physical outcome. Never
    // present it as a productive deploy refusal or echo endpoint details.
    if (!response.ok) throw new Error('Trial operation unverified. Refresh before another action.');
    return response.json();
  }

  /**
   * @param {{config?: object}} [options] - `config` is what was
   *   `window.OS_ORGANISM_CONFIG`. Absent (or no field) = today's defaults:
   *   clientId "gepetto_ui", baseUrl "/router" (services.router.primary.baseUrl).
   */
  constructor(options = {}) {
    const cfg = (options && options.config) || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.router?.primary?.baseUrl || "/router";
    
    super(baseUrl, clientId);
  }

  // getProfiles() retired — RuntimeProfileDTO list is served by
  // /router/api/profiles (RuntimeClient.getProfiles).

  /**
   * Read the server's own account of a failure off the response body.
   *
   * The Router answers a refusal as FastAPI's
   * `{"detail": <reason>}` — the START gate's refusal, the stop that resolved
   * no target, the refresh that raced another operation. The old paths built
   * an Error from the status code alone (load) or read a `data.error` key that
   * FastAPI never sends (stop), so every one of those reasons was discarded in
   * transit and the operator saw a generic literal. The reason IS the message.
   *
   * A `detail` may also be an OBJECT. The deploy gate refuses a
   * start with `{error, profile_id, message, deploy_state, deploy_reason,
   * source_code, field}` (`router/api/heavy.py::_deploy_refusal_detail`), and
   * this function used to test `typeof raw === 'string'` and drop everything
   * that failed it — so the one refusal carrying machine-readable reasons was
   * the one refusal reduced to "Load failed". The dict is kept on `.refusal`;
   * `.detail` stays a STRING so every existing caller is unaffected, taking
   * the dict's own `message` when there is one.
   *
   * @param {Response} response - non-2xx response
   * @param {string} fallback - message when the body carries no usable detail
   * @returns {Promise<Error>} error carrying .status, .detail and .refusal
   */
  async _errorFromResponse(response, fallback) {
    const data = await response.json().catch(() => ({}));
    // `detail` is FastAPI's shape; `error` and `message` are tolerated so a
    // non-FastAPI hop (a proxy, a gateway) is not silently reduced to fallback.
    const raw = data.detail ?? data.error ?? data.message ?? null;

    let detail = null;
    let refusal = null;
    if (typeof raw === 'string') {
      detail = raw.trim() || null;
    } else if (raw && typeof raw === 'object' && !Array.isArray(raw)) {
      refusal = raw;
      detail = typeof raw.message === 'string' ? raw.message.trim() || null : null;
    }

    const error = new Error(detail || fallback);
    error.status = response.status;
    error.detail = detail;
    // The structured refusal, or null when the server sent prose. A caller
    // branches on `refusal.deploy_reason`; nothing has to parse `detail`.
    error.refusal = refusal;
    return error;
  }

  /**
   * Get current Heavy runtime status
   * @returns {Promise<object>} { state, profile_id, activity, health_checks, last_error }
   */
  async getStatus() {
    const response = await this.request('GET', '/api/heavy/status');
    if (!response.ok) {
      throw new Error('Failed to get status');
    }
    return await response.json();
  }

  /**
   * Preview resolved launch parameters (C3-3)
   * Calls Agent /resolve via Router passthrough. Display only - Start uses server truth.
   * @param {string} profileId - e.g. "vllm-qwen32b-fp4"
   * @param {object} overrides - { kv_cache_budget: 0.85 }
   * @returns {Promise<object>} HeavyResolvePreviewResponse { validated, agent_down, status, errors[], warnings[], effective_launch, ui_schema }. Degraded (agent down/error) is status != 'ok', still HTTP 200.
   */
  async resolvePreview(profileId, overrides = {}) {
    const response = await this.request('POST', '/api/heavy/resolve-preview', {
      profile_id: profileId,
      overrides: overrides
    });
    
    if (!response.ok) {
      // Degraded agent states (down/error) are HTTP 200 with status != 'ok';
      // a non-200 here is a genuine transport/server failure.
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || 'Resolve preview failed');
    }
    
    return await response.json();
  }

  /**
   * Load a Heavy profile (async, returns immediately)
   * C3-3: Extended with optional overrides - server resolves internally
   * @param {string} profileId - Profile ID to load
   * @param {object|null} overrides - Optional: { kv_cache_budget: 0.85 }
   * @returns {Promise<object>} { status: "accepted", profile_id }
   * @throws {Error} 409 if operation in progress
   */
  async load(profileId, overrides = null) {
    const body = { profile_id: profileId };
    if (overrides && Object.keys(overrides).length > 0) body.overrides = overrides;

    const response = await this.request('POST', '/api/heavy/load', body);

    if (!response.ok) {
      // 409 included: its detail is the START gate's own refusal reason
      // (e.g. an unresolved scope), which is strictly more useful than the
      // generic "another operation in progress" this used to invent.
      throw await this._errorFromResponse(response, 'Load failed');
    }

    return await response.json();
  }

  /**
   * Stop the canonical Heavy target (no id — the slot is a singleton).
   *
   * @returns {Promise<object>} HeavyStopResponse
   *   { ok, was_running, was_cancelled, reason }. `reason` is the manager's
   *   account of an ok stop — notably an UNVERIFIED stop, where the command
   *   was issued but the runtime's disappearance could not be confirmed. The
   *   caller must surface it; `ok: true` alone does not mean "gone".
   * @throws {Error} carrying .status and .detail; 409 means no stop target
   *   resolved and nothing was attempted.
   */
  async stop() {
    const response = await this.request('POST', '/api/heavy/stop');
    if (!response.ok) {
      throw await this._errorFromResponse(response, 'Stop failed');
    }
    return await response.json();
  }

  /**
   * Re-reconcile the Heavy scope: observe, settle control, evaluate readiness.
   *
   * Operator-triggered only — there is no background loop and no watchdog on
   * either side. This is the third control operation, alongside start and stop.
   *
   * @returns {Promise<object>} HeavyRefreshResponse
   *   { control_state, readiness, attached_profile_id, instance_id, diagnostics }
   * @throws {Error} carrying .status and .detail; 409 means another operation
   *   was in progress and nothing was observed or changed.
   */
  async refresh() {
    const response = await this.request('POST', '/api/heavy/refresh');
    if (!response.ok) {
      throw await this._errorFromResponse(response, 'Refresh failed');
    }
    return await response.json();
  }

  /**
   * Start Ollama daemon via Agent2
   * @returns {Promise<object>} { status: "started" }
   */
  async ollamaStart() {
    const response = await this.request('POST', '/api/ollama/start');
    if (!response.ok) {
      throw new Error(await this._ollamaActionErrorText(response, 'Ollama start failed'));
    }
    return await response.json();
  }

  /**
   * Error text for a failed Ollama start/stop.
   *
   * The Router sends `detail` either as a string or as `{code, message}`
   * (an Agent2 action it could not confirm, a desired-state persist failure);
   * `new Error(<object>)` would show the operator "[object Object]".
   *
   * @param {Response} response - non-2xx response
   * @param {string} fallback - message when the body carries no detail
   * @returns {Promise<string>}
   */
  async _ollamaActionErrorText(response, fallback) {
    const data = await response.json().catch(() => ({}));
    const detail = data.detail;
    if (detail && typeof detail === 'object') {
      return detail.message || detail.code || String(detail);
    }
    return detail || fallback;
  }

  /**
   * Stop Ollama daemon via Agent2
   * @returns {Promise<object>} { status: "stopped" }
   */
  async ollamaStop() {
    const response = await this.request('POST', '/api/ollama/stop');
    if (!response.ok) {
      throw new Error(await this._ollamaActionErrorText(response, 'Ollama stop failed'));
    }
    return await response.json();
  }

  /**
   * Ollama daemon status via Agent2
   * @returns {Promise<object>} { active: true/false }
   */
  async ollamaStatus() {
    const response = await this.request('GET', '/api/ollama/status');
    if (!response.ok) {
      throw new Error('Ollama status check failed');
    }
    return await response.json();
  }

  /**
   * List installed Ollama models via Agent2
   * @returns {Promise<object>} { models: [{id, display}] }
   */
  async ollamaModels() {
    const response = await this.request('GET', '/api/ollama/models');
    if (!response.ok) {
      // Graceful empty when Ollama is stopped (503) — no error spam
      return { models: [] };
    }
    return await response.json();
  }

}
