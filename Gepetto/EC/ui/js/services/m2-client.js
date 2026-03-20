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
Summary: "API client for M2 Service (port 8200 via Caddy /m2). Sole primary execution path for ChatHeavyView (AD-3.2). Also serves worker discovery."
DocID: "ui-m2client-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.UI.GepettoApiClient"
---
*/
// WP 3.3a AP-1: M2 Service Client
//
// Endpoints:
//   POST /execute           — Unified execution (M2 routes to S5 or S2)
//   GET  /api/worker/models — Worker discovery (capabilities + readiness)
//   GET  /health            — M2 health check
//
// Design:
//   - M2Client.execute() is the sole primary execution path (AD-3.2)
//   - HeavyClient.chat() is DEPRECATED for primary execution
//   - UI sends ALL execution to M2 — no routing logic in frontend

class M2Client extends GepettoApiClient {
  constructor() {
    const cfg = window.GEPETTO_CONFIG || {};
    const clientId = cfg.clientId || "gepetto_ui";
    const baseUrl = cfg.services?.m2?.baseUrl || "/m2";

    super(baseUrl, clientId);
  }

  /**
   * Unified execution entry point (AD-3.2).
   * M2 determines execution path: worker-capable → S5, chat-only → S2.
   * UI MUST NOT perform routing decisions.
   *
   * @param {string} message - User message / task
   * @param {string} modelProfile - Active profile key (e.g. "qwen3_8b_fp4")
   * @returns {Promise<object>} WorkerResult (if worker) or chat response (if S2)
   * @throws {Error} On network failure or M2 unavailable
   */
  async execute(message, modelProfile) {
    const response = await this.request('POST', '/execute', {
      message: message,
      model_profile: modelProfile,
    });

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
   * Worker Discovery API (WP 3.1 §3.9).
   * Returns capabilities, status, and readiness for each known model.
   * Used by RuntimeLaunch for badge overlay — read-only, no side effects.
   *
   * @returns {Promise<Array>} Array of model discovery objects
   */
  async getWorkerModels() {
    const response = await this.request('GET', '/api/worker/models');

    if (!response.ok) {
      console.warn('[M2Client] Worker discovery failed:', response.status);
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
