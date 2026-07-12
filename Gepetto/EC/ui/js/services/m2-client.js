/*
---
Header_Standard: "V1.4"
Title: "M2 Service Client"
DocType: "Code"
CodeType: "Service Client"
System: "Gepetto"
Component: "Gepetto.UI.M2Client"
FilePath: "Gepetto/EC/ui/js/services/m2-client.js"
Layer: "Presentation"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Stable"
Status: "Active"
Summary: "API client for M2 Service (port 8200 via Caddy /m2). Owns conversation execution via /m2/execute (AD-3.2). Profile discovery delegated to RuntimeClient."
DocID: "ui-m2client-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.UI.GepettoApiClient"
---
*/
// M2 Service Client
//
// Endpoints:
//   POST /execute       — Unified conversation execution (M2 routes to S5 or S2)
//
// Design:
//   - M2Client.execute() is the sole primary execution path (AD-3.2).
//     The architectural decision is binding: UI delegates all conversation
//     execution to M2; M2 routes to S5 (worker) or S2 (chat) based on
//     governance policy + runtime availability + device topology. UI MUST
//     NOT perform routing decisions.
//   - Profile discovery lives in RuntimeClient.getProfiles
//     (GET /router/api/profiles, typed RuntimeProfileDTO[]).
//   - model_id (HuggingFace ID) is the canonical public identifier.

class M2Client extends GepettoApiClient {
  constructor() {
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.m2?.baseUrl || "/m2";

    super(baseUrl, clientId);
  }

  /**
   * Unified execution entry point (AD-3.2).
   * M2 routes on `runtime` first: ollama → S2 pass-through, others → DB lookup
   * + governance → S5 worker or S2 chat.
   * UI MUST NOT perform routing decisions.
   *
   * @param {string} message - User message / task
   * @param {string} modelId - Canonical model ID (e.g. "nvidia/Qwen3-8B-NVFP4" or "qwen2.5:32b")
   * @param {object} options
   * @param {string} options.runtime - Active runtime: "ollama" | "vllm" | "trt" | "tensorrt" | "sglang"
   * @param {number} [options.maxTokens]
   * @param {Array}  [options.messages] - Conversation history
   * @param {string} [options.correlationId] - Authoritative body correlation id;
   *   pass to know the key at send time, else one is minted here.
   * @returns {Promise<object>} WorkerResult (if worker) or chat response (if S2)
   * @throws {Error} On network failure or M2 unavailable
   */
  async execute(message, modelId, options = {}) {
    if (!options.runtime) {
      throw new Error("M2Client.execute: options.runtime is required");
    }
    // Authoritative body correlation id: the caller may pass one so it
    // knows the key BEFORE the response arrives (pending-map write at send);
    // otherwise we mint one here. Distinct from api-client's header id by design.
    const correlationId = options.correlationId || this._generateCorrelationId();
    const body = {
      message: message,
      runtime: options.runtime,
      model_id: modelId,
      correlation_id: correlationId,
      client_slot: options.clientSlot || "",  // result-store key
    };
    if (options.maxTokens) body.max_tokens = options.maxTokens;
    if (options.messages) body.messages = options.messages;  // conversation history

    const response = await this.request('POST', '/execute', body);

    if (response.status === 503) {
      const data = await response.json().catch(() => ({}));
      const echoed = response.headers.get('X-Correlation-Id');
      console.warn(`[M2Client] /execute 503 (corr=${echoed || correlationId})`, data);
      const error = new Error(data.reason || 'M2 service unavailable');
      error.status = 503;
      error.detail = data;
      throw error;
    }

    if (!response.ok) {
      // Typed contract 400s (CORRELATION_REQUIRED/INVALID/MISMATCH) and every
      // other error surface here: message + status + detail for the caller's
      // error display. The echoed correlation is logged for manual log-join.
      const data = await response.json().catch(() => ({}));
      const echoed = response.headers.get('X-Correlation-Id');
      console.warn(
        `[M2Client] /execute failed status=${response.status} (corr=${echoed || correlationId})`, data,
      );
      const error = new Error(data.reason || data.error || 'Execution failed');
      error.status = response.status;
      error.detail = data;
      throw error;
    }

    return await response.json();
  }

  // Single generation point for the authoritative /execute BODY correlation id
  // (canonical lowercase UUIDv4). crypto.randomUUID() is lowercase; the fallback
  // fixes the version nibble to 4 and variant to 8/9/a/b, also lowercase.
  _generateCorrelationId() {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) {
      return crypto.randomUUID();
    }
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function (c) {
      const r = Math.random() * 16 | 0;
      const v = c === 'x' ? r : (r & 0x3 | 0x8);
      return v.toString(16);
    });
  }

  /**
   * Rehydrate a captured execution result by correlation id.
   * GET /ui/execute/result/{correlation_id}?client_slot=<slot>.
   * @param {string} correlationId
   * @param {string} clientSlot - asserted panel slot (composite key half)
   * @returns {Promise<{status: string, result: object|null}>}
   * @throws {Error} On network failure or non-2xx.
   */
  async getExecuteResult(correlationId, clientSlot) {
    const qs = `?client_slot=${encodeURIComponent(clientSlot || "")}`;
    const response = await this.request(
      'GET', `/ui/execute/result/${encodeURIComponent(correlationId)}${qs}`,
    );
    if (!response.ok) {
      // Poll-path typed 400 (CORRELATION_INVALID) is surfaced via detail; the
      // echoed correlation is logged alongside the failure for log-join.
      const echoed = response.headers.get('X-Correlation-Id');
      console.warn(
        `[M2Client] poll failed status=${response.status} (corr=${echoed || correlationId})`,
      );
      const error = new Error(`Rehydrate failed (HTTP ${response.status})`);
      error.status = response.status;
      error.detail = await response.json().catch(() => ({}));
      throw error;
    }
    return await response.json();
  }
}
