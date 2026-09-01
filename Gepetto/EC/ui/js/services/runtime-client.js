// Gepetto/EC/ui/js/services/runtime-client.js
// Runtime API client for read-only /api/profiles, /api/heavy/status, and
// /api/clients/{slot}/status.
// Typed DTO surface for runtime-launch UI — ChatView consumes Heavy status and
// per-client status through this client. HeavyClient remains the lifecycle/
// control path (load/stop, ollama daemon, resolve-preview).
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
   * GET /api/heavy/status
   * Heavy-lane runtime daemon status as RuntimeStatusUiDTO (mediator DTO).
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
   * single-active invariant is a UI-state-machine concern. ChatView
   * takes the defensive path: it picks the first RUNNING entry and
   * shows a warn indicator if multiple are active.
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
