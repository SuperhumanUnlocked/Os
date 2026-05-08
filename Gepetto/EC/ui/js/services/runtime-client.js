// Gepetto/system/ui/js/services/runtime-client.js
// Runtime API client for /api/profiles/*, /api/heavy/status, /api/clients/{slot}/status.
// BL-051 AP-8-α: Standalone DTO-Surface for runtime-launch UI migration.
// BL-051 AP-9:    Heavy status + per-client status added so ChatView consumes
//                 typed DTOs through one client. HeavyClient stays for lifecycle/
//                 control paths (load/stop, ollama daemon, resolve-preview).
// Version: 0.2.0

class RuntimeClient extends GepettoApiClient {
  constructor() {
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.router?.primary?.baseUrl || "/router";

    super(baseUrl, clientId);
  }

  /**
   * GET /api/profiles
   * List runtime-launch profiles as RuntimeProfileDTO[].
   *
   * Distinct from HeavyClient.getProfiles() (legacy /api/heavy/profiles).
   * Backend skips unrenderable profiles silently — UI does NOT need
   * to filter again.
   *
   * @returns {Promise<Array<object>>} Array of RuntimeProfileDTO. Each
   *   item carries (verified against Gepetto/EC/router/dtos/ui/runtime.py):
   *     profile_id, client_id, runtime, model_id, model_display_name,
   *     kv_cache_budget_{ui_value,min,max,step},
   *     kv_cache_dtype_{ui_value,allowed},
   *     max_context_{ui_value,min,max,step},
   *     worker_context_{ui_value,limit,step},   // single upper bound, no min/max
   *     worker_capable, runtime_status, runtime_status_since.
   * @throws {Error} On non-2xx response.
   */
  async getProfiles() {
    const response = await this.request('GET', '/api/profiles');
    if (!response.ok) {
      throw new Error(`Failed to load profiles (HTTP ${response.status})`);
    }
    return await response.json();
  }

  /**
   * PUT /api/profiles/{profile_id}
   * Patch UI values for one profile. Optional-subset body — missing
   * keys mean "do not change". Backend is idempotent (diff-before-write).
   *
   * Allowed body fields:
   *   - kv_cache_budget_ui_value  (number)
   *   - kv_cache_dtype_ui_value   (string, must be in allowed list)
   *   - max_context_ui_value      (integer)
   *   - worker_context_ui_value   (integer)
   *
   * Backend validation (enforced):
   *   - Range: value must lie within [min, max] from DTO bounds.
   *   - DType: value must be in kv_cache_dtype_ui_allowed.
   *   - Step: advisory only (not enforced in 7-δ).
   *
   * @param {string} profileId - Profile ID (e.g. "vllm-qwen32b-fp4").
   * @param {object} body - Patch body (subset of allowed fields).
   * @param {string|null} correlationId - Optional uuid4. If null, the
   *   base client generates one. Caller-supplied IDs let UI correlate
   *   the request with subsequent reads.
   * @returns {Promise<object>} Updated RuntimeProfileDTO.
   * @throws {Error} On non-2xx. error.status carries HTTP status,
   *   error.correlationId echoes the server-side correlation ID,
   *   error.detail carries the backend error payload when available.
   */
  async updateProfile(profileId, body, correlationId = null) {
    const response = await this.request(
      'PUT',
      `/api/profiles/${encodeURIComponent(profileId)}`,
      body,
      { correlationId }
    );

    // Echo of correlation ID — present on success AND error responses.
    const echoedCorrId = response.headers.get('X-Correlation-Id');

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      const detail = data.detail || data;
      const message =
        (detail && detail.error) ||
        (typeof detail === 'string' ? detail : null) ||
        `Update profile failed (HTTP ${response.status})`;
      const err = new Error(message);
      err.status = response.status;
      err.correlationId = echoedCorrId || (detail && detail.correlation_id) || null;
      err.detail = detail;
      throw err;
    }

    return await response.json();
  }

  /**
   * GET /api/heavy/status
   * Heavy-lane runtime daemon status as RuntimeStatusUiDTO (mediator DTO
   * since BL-051 AP-7 7-γ).
   *
   * Mirrors the legacy heavy-slot state machine. `state` is uppercase
   * (HeavyState enum: STOPPED, STARTING, CHECKING, WARMING, READY,
   * STOPPING, ERROR — see Gepetto/EC/router/config/runtimes_schema.py).
   * Intentionally distinct from the per-profile uppercase enum on
   * RuntimeProfileDTO (OFF/LOADING/RUNNING/ERROR). Two state machines,
   * see Gepetto/EC/router/dtos/ui/runtime.py docstring. The DTO
   * example payload in runtime.py uses lowercase — the live endpoint
   * returns uppercase per HeavyState enum.
   *
   * @returns {Promise<object>} RuntimeStatusUiDTO. Carries:
   *   state, active_profile_id, active_runtime, since, last_error,
   *   activity, health_checks, warnings.
   * @throws {Error} On non-2xx response.
   */
  async getHeavyStatus() {
    const response = await this.request('GET', '/api/heavy/status');
    if (!response.ok) {
      throw new Error(`Failed to load heavy status (HTTP ${response.status})`);
    }
    return await response.json();
  }

  /**
   * GET /api/clients/{slot_id}/status
   * Per-client runtime view as ClientRuntimeStatusDTO.
   *
   * `active_profiles[]` lists every profile of this client whose
   * runtime_status is LOADING / RUNNING / ERROR (OFF profiles are
   * not listed). Multi-profile is allowed at the backend; the
   * single-active invariant is a UI-state-machine concern (see
   * BL-051 Concept §2.5). AP-9 takes the defensive path: ChatView
   * picks the first RUNNING entry and shows a warn indicator if
   * multiple are active.
   *
   * @param {string} slotId - Client slot ID (e.g. "internal_2").
   * @returns {Promise<object>} ClientRuntimeStatusDTO. Carries:
   *   client_id, display_name, active_profiles[]. Each entry of
   *   active_profiles[] carries: profile_id, runtime_status,
   *   runtime_status_since.
   * @throws {Error} On non-2xx response.
   */
  async getClientStatus(slotId) {
    const response = await this.request(
      'GET',
      `/api/clients/${encodeURIComponent(slotId)}/status`,
    );
    if (!response.ok) {
      throw new Error(
        `Failed to load client status for ${slotId} (HTTP ${response.status})`,
      );
    }
    return await response.json();
  }
}
