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
Maturity: "2 - Draft"
Status: "Active"
Summary: "API client for M2 Service (port 8200 via Caddy /m2). Sole primary execution path for ChatView (AD-3.2). Unified profile source (WP 3.3ax)."
DocID: "ui-m2client-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.UI.GepettoApiClient"
---
*/
// WP 3.3a AP-1 + WP 3.3ax: M2 Service Client
//
// Endpoints:
//   POST /execute       — Unified execution (M2 routes to S5 or S2)
//   GET  /api/profiles  — Unified profile view (single source for UI)
//   GET  /health        — M2 health check
//
// Design:
//   - M2Client.execute() is the sole primary execution path (AD-3.2)
//   - M2Client.getProfiles() is the sole profile source for UI (WP 3.3ax)
//   - HeavyClient.chat() REMOVED in WP 3.3bx1 (was dead code)
//   - UI sends ALL execution to M2 — no routing logic in frontend
//   - model_id (HuggingFace ID) is the canonical public identifier

class M2Client extends GepettoApiClient {
  constructor() {
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.m2?.baseUrl || "/m2";

    super(baseUrl, clientId);
  }

  /**
   * Unified execution entry point (AD-3.2, Phase 3.1).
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
   * @returns {Promise<object>} WorkerResult (if worker) or chat response (if S2)
   * @throws {Error} On network failure or M2 unavailable
   */
  async execute(message, modelId, options = {}) {
    if (!options.runtime) {
      throw new Error("M2Client.execute: options.runtime is required");
    }
    const body = {
      message: message,
      runtime: options.runtime,
      model_id: modelId,
    };
    if (options.maxTokens) body.max_tokens = options.maxTokens;
    if (options.messages) body.messages = options.messages;  // AP-11: conversation history

    const response = await this.request('POST', '/execute', body);

    if (response.status === 503) {
      const data = await response.json().catch(() => ({}));
      const error = new Error(data.reason || 'M2 service unavailable');
      error.status = 503;
      error.detail = data;
      throw error;
    }

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      const error = new Error(data.reason || data.error || 'Execution failed');
      error.status = response.status;
      error.detail = data;
      throw error;
    }

    return await response.json();
  }

  /**
   * Unified profile view (WP 3.3ax).
   * Single source for UI — replaces separate S2 + M2 queries.
   * Returns merged S2 runtime facts + MK governance overlay.
   *
   * Each profile has:
   *   model_id          — Canonical ID, use for execute()
   *   display_name      — Human-readable name
   *   runtime_profile_id — S2 profile ID for start/stop (null if MK-only)
   *   runtime_status    — running|idle|loading|not_deployed|...
   *   capabilities      — ["chat"] or ["chat", "worker"]
   *   worker_ready      — true if worker-capable AND S5 online
   *   governance_status  — recommended|supported|experimental|paused|null
   *
   * @returns {Promise<Array>} Array of unified profile objects
   */
  async getProfiles() {
    const response = await this.request('GET', '/api/profiles');

    if (!response.ok) {
      console.warn('[M2Client] Unified profiles failed:', response.status);
      return [];
    }

    return await response.json();
  }

  /**
   * M2 health check.
   * @returns {Promise<object>} { status, worker_models_loaded }
   */
  async getHealth() {
    const response = await this.request('GET', '/health');

    if (!response.ok) {
      throw new Error('M2 health check failed');
    }

    return await response.json();
  }
}
