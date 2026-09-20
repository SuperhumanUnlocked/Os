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
   *     worker_capable, kv_cache_budget_ui_max, runtime_status,
   *     runtime_status_since — and, since BL-152 AP-4, the DEPLOY axis:
   *     deploy_state (NOT_GENERATABLE | UNVERIFIED | NOT_DEPLOYED | STALE |
   *     DEPLOYED, or null for a row with no deploy axis) and deploy_reason
   *     ({code, source_code, field} or null).
   *
   *   BOTH DEPLOY FIELDS ARE OPTIONAL TO THIS CLIENT. A Router older than
   *   AP-4a sends neither key, and the panel must behave as it did before the
   *   axis existed — see `runtime-launch-renderer.js::deployAxisMarkup`. The
   *   UI is served as static files from the worktree while the Router is a
   *   long-running process, so "the backend already has it" is never safe to
   *   assume here.
   *
   *   Each request costs the Router ONE bounded agent read per device
   *   (F152-08). Nothing may put this call on a timer.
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
   * Mirrors the heavy-slot state machine. `state` is uppercase
   * (HeavyState enum: STOPPED, STARTING, CHECKING, WARMING, READY,
   * RUNNING, STOPPING, ERROR — see
   * Gepetto/EC/router/config/runtimes_schema.py). RUNNING is the
   * re-acquisition state: a runtime this Router did NOT start, verified
   * alive and attached at startup, and deliberately NOT READY because
   * this process never ran the health poll for that incarnation. It was
   * missing from this list, and from every state set in the UI, until
   * BL-143 AP-3.
   * Intentionally distinct from the per-profile uppercase enum on
   * RuntimeProfileDTO (OFF/LOADING/RUNNING/ERROR). Two state machines,
   * see Gepetto/EC/router/dtos/ui/runtime.py docstring.
   *
   * @returns {Promise<object>} RuntimeStatusUiDTO. Carries the lifecycle axis:
   *   state, active_profile_id, active_runtime, since, last_error,
   *   activity, health_checks, warnings — and the control axis (AP-3):
   *   control_state (RECONCILING|CONTROLLED|UNRESOLVED),
   *   readiness (READY|NOT_READY|INDETERMINATE), instance_id,
   *   can_start, can_stop, can_refresh. The control axis is rendered by
   *   the UI, never derived from it.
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
