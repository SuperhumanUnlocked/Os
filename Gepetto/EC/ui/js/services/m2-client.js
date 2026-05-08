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
Summary: "API client for M2 Service (port 8200 via Caddy /m2). Owns conversation execution via /m2/execute (AD-3.2). Profile discovery moved to RuntimeClient in BL-051 AP-8."
DocID: "ui-m2client-001"
Visibility: "Visible"
Calls: []
DependsOn:
  - "Gepetto.UI.GepettoApiClient"
---
*/
// WP 3.3a AP-1 + WP 3.3ax + BL-051 AP-9: M2 Service Client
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
//   - Profile discovery moved to RuntimeClient in BL-051 AP-8
//     (RuntimeClient.getProfiles → GET /router/api/profiles, typed
//     RuntimeProfileDTO[]). M2Client.getProfiles() retired in BL-051 AP-9
//     after final caller-site greps confirmed no consumers remained.
//   - M2Client.getHealth() retired in BL-051 AP-9 (no callers).
//   - HeavyClient.chat() removed in WP 3.3bx1 (was dead code).
//   - model_id (HuggingFace ID) is the canonical public identifier.
//
// AD-3.2 status: BL-051 AP-9 Cleanup-Liste forderte `m2-client.js` als
// Datei zu retiren. Live-Code-Verifikation zeigte: das war ein
// Wortlaut-Fehler im Concept (Concept v0.8.6) — execute() ist der aktive
// Send-Pfad und AD-3.2 ist die zementierende Architektur-Entscheidung.
// Datei bleibt; nur die toten Helfer (getProfiles/getHealth) entfernt.
// Concept-Patch v0.8.7 dokumentiert die Korrektur. Eine etwaige Ablehnung
// von AD-3.2 (Send-Pfad-Migration weg von M2) wäre ein eigenes BL nach
// AP-10.5, kein AP-9-Item.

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
}
