// os_organism/EC/ui/js/services/runtime-client.js
// Runtime API client for /api/profiles, /api/heavy/status and
// /api/clients/{slot}/status — read-only except for the ONE client-scoped
// control action on the same path family, `POST /api/profiles/deploy`.
// There is still no per-profile write transport here, and a
// contract test keeps it that way.
// Typed DTO surface for runtime-launch UI — ChatView consumes Heavy status and
// per-client status through this client. HeavyClient remains the lifecycle/
// control path (load/stop, ollama daemon, resolve-preview).
// Version: 0.2.0
// ESM (BL-185 AP-4c-1): the former window.OS_ORGANISM_CONFIG read is `options.config`.

import { OsApiClient } from './api-client.js';

export class RuntimeClient extends OsApiClient {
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

  /**
   * GET /api/profiles
   * List runtime-launch profiles as RuntimeProfileDTO[].
   *
   * Distinct from HeavyClient.getProfiles() (legacy /api/heavy/profiles).
   * The backend excludes only always-on Ollama rows. Every other row is
   * LISTED, including one that cannot be generated or projected — it
   * arrives carrying NOT_GENERATABLE and the field that names the problem.
   * The UI must render those rows, never filter them out.
   *
   * @returns {Promise<Array<object>>} Array of RuntimeProfileDTO. Each
   *   item carries (verified against os_organism/EC/router/dtos/ui/runtime.py):
   *     profile_id, client_id, runtime, model_id, model_display_name,
   *     container_image, runtime_version, runtime_release (BL-157 AP-4-pre:
   *     the release derived from container_image, or "release unknown ..."),
   *     worker_capable, kv_cache_budget_ui_max, runtime_status,
   *     runtime_status_since — and, since BL-152 AP-4, the DEPLOY axis:
   *     deploy_state (NOT_GENERATABLE | UNVERIFIED | NOT_DEPLOYED | STALE |
   *     DEPLOYED, or null for a row with no deploy axis) and deploy_reason
   *     ({code, source_code, field} or null).
   *
   *   BOTH DEPLOY FIELDS ARE OPTIONAL TO THIS CLIENT. A Router older than
   *   AP-4a sends neither key, and the Runtime view must behave as it did before
   *   the axis existed — see `views/runtime/runtime-view.js` `_fillDeployAxis`. The
   *   UI is served as static files from the worktree while the Router is a
   *   long-running process, so "the backend already has it" is never safe to
   *   assume here.
   *
   *   Each request costs the Router ONE bounded agent read per device
   *   . Nothing may put this call on a timer.
   * @throws {Error} On non-2xx response.
   */
  async getProfiles() {
    const response = await this.request('GET', '/api/profiles');
    if (!response.ok) {
      throw new Error(`Failed to load profiles (HTTP ${response.status})`);
    }
    return await response.json();
  }

  async getAssessmentCandidates() {
    const response = await this.request('GET', '/api/profiles/assessment');
    return response.ok ? response.json() : null;
  }

  /**
   * GET /api/profiles/token — "did the profile rows move?", at Registry cost.
   *
   * THE POINT OF THIS ROUTE IS WHAT IT DOES NOT DO. It reads the Registry once
   * and contacts NO device, which is what makes it safe to ask on the 2 s
   * status loop; `getProfiles()` above costs one bounded agent read per device
   * and must stay operator-triggered. Anything that put the listing on a timer
   * would be de-facto device polling nobody asked for.
   *
   * THE TOKEN IS OPAQUE. Compare two of them for EQUALITY and nothing else —
   * never parse it, never order two of them, never read a length or a prefix
   * out of it. It is a digest over row ids and their `last_updated` stamps
   * (`router/api/profiles.py::_profiles_token`), and that composition is the
   * backend's to change without telling anyone.
   *
   * IT IS NOT A LISTING AND NOT A SUBSTITUTE FOR ONE. A changed token says
   * only that the rows moved; every fact an operator reads — deploy state,
   * which column a refusal names — still comes from `getProfiles()`.
   *
   * `profile_count` rides along for diagnosis and for a human reading a log.
   * It is deliberately NOT a second change signal: two different row sets can
   * have the same count, so a caller that watched it would miss a swap.
   *
   * OPTIONAL TO THIS CLIENT, exactly as the deploy axis is. Every Router older
   * than BL-152 AP-7 answers 404 here, which is the one serving this UI until
   * the maintenance window. A caller treats ANY failure as "no answer" and
   * behaves as it did before the route existed — never as "nothing changed",
   * and never as a fault worth telling the operator about.
   *
   * @returns {Promise<{token: string, profile_count: number}>}
   * @throws {Error} On non-2xx response, 404 included.
   */
  async getProfilesToken() {
    const response = await this.request('GET', '/api/profiles/token');
    if (!response.ok) {
      throw new Error(`Failed to load profiles token (HTTP ${response.status})`);
    }
    return await response.json();
  }

  /**
   * POST /api/profiles/deploy — redeploy ONE client's WHOLE profile bundle.
   *
   * SCOPE IS THE CLIENT. The reconciler generates the client's complete
   * desired release and ships it as one immutable bundle — that is how a
   * profile deleted from the Registry actually leaves the device — so there is
   * no single-profile deploy and this is not one. The response says so in
   * `scope: "client_profile_bundle"`.
   *
   * SYNCHRONOUS and slow by design: the Router holds the request open for the
   * whole reconcile (bounded by its own remote budget) because the outcome is
   * the point. Callers must show a busy affordance and refuse a second press.
   *
   * Lives on this client rather than on HeavyClient for one concrete reason:
   * `heavy-client.js::_errorFromResponse` is pinned to exactly three call
   * sites by a contract test, and a fourth would have meant editing a backend
   * test file. The error shape below is the same one it produces
   * (`.status`, `.detail`, `.refusal`), so the panel reads both identically.
   *
   * @param {string} clientId - the client whose whole bundle is redeployed
   * @returns {Promise<object>} ClientDeployResponse
   *   `{ok, client_id, scope, status, message, clients[]}`; every `status` is
   *   a closed reconciler value (`ProfileSyncStatus` aggregate, per-leg
   *   `ClientSyncStatus`), so a caller branches on values and never on prose.
   * @throws {Error} carrying `.status`, `.detail`, `.refusal`, and
   *   `.unsupported === true` when this Router has no such route at all
   *   (404/405) — which is every Router older than BL-152 AP-3B-2c, including
   *   the one serving this UI until the maintenance window.
   */
  async deployClientBundle(clientId) {
    const response = await this.request('POST', '/api/profiles/deploy', {
      client_id: clientId,
    });

    if (response.status === 404 || response.status === 405) {
      const absent = new Error('This Router does not offer redeploy yet');
      absent.status = response.status;
      absent.unsupported = true;
      absent.detail = null;
      absent.refusal = null;
      throw absent;
    }

    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const raw = body.detail ?? null;
      const refusal = raw && typeof raw === 'object' && !Array.isArray(raw)
        ? raw
        : null;
      const detail = typeof raw === 'string'
        ? raw.trim() || null
        : (refusal && typeof refusal.message === 'string'
          ? refusal.message.trim() || null
          : null);
      const error = new Error(detail || `Redeploy failed (HTTP ${response.status})`);
      error.status = response.status;
      error.detail = detail;
      error.refusal = refusal;
      throw error;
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
   * os_organism/EC/router/config/runtimes_schema.py). RUNNING is the
   * re-acquisition state: a runtime this Router did NOT start, verified
   * alive and attached at startup, and deliberately NOT READY because
   * this process never ran the health poll for that incarnation. It was
   * missing from this list, and from every state set in the UI, until
   * BL-143 AP-3.
   * Intentionally distinct from the per-profile uppercase enum on
   * RuntimeProfileDTO (OFF/LOADING/RUNNING/ERROR). Two state machines,
   * see os_organism/EC/router/dtos/ui/runtime.py docstring.
   *
   * @returns {Promise<object>} RuntimeStatusUiDTO. Carries the lifecycle axis:
   *   state, active_profile_id, active_runtime, since, last_error,
   *   activity, health_checks, warnings — and the control axis:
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
