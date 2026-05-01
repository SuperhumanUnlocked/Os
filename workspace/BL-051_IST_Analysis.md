# BL-051 IST-Analysis

## 0. Document Status

- **Version:** v1.4
- **Date:** 2026-05-01
- **Author:** Claude (code-verified)
- **Status:** Living factual basis for BL-051. §1–§5 + §7 frozen post-Pre-Phase-A. §6 + §8 are mitlaufend — they update with each Concept iteration (v0.2 → v0.3 → v0.4 → v0.5 → v0.6 → v0.7 APPROVED) and freeze at BL-051 closure.
- **Replaces:** `workspace/BL-051_Pre_Concept_Analysis.md` (Löschung in separatem Schritt nach BL-051-Closure)
- **Verified against:** `master` HEAD (post-`v1.53.0`, plus Konsolidierungs-Commits 2026-04-30)
- **v1.1 changes:** §8 added (IST-Befund → AP Cross-Reference, mitlaufend mit Concept-Iterationen).
- **v1.2 changes:** §8 fully synced with Concept v0.5 — all OPEN statuses resolved, AP-11-Split-Nummerierung (11a/b/c/d) durchgezogen, neue Subsektionen §8.10 (Querschnittsbefunde Concept v0.4/v0.5) und §8.11 (Operator-Vetos) hinzugefügt.
- **v1.3 changes:** §8 synced with Concept v0.6 Operator-Plausibilitäts-Lauf — Lifecycle-Owner-Wechsel von `governance.db.clients` zu `registry.db.runtime_instances`; Repository-Umbenennung `ClientRuntimeStateStore` → `RuntimeLifecycleStore` und Verschiebung in EC Registry; Single-Active-Invariante UI-only dokumentiert; TA v1.2-Klarstellung referenziert.
- **v1.4 changes:** §8 synced with Concept v0.7 ChatGPT-Pass-3 — AP-11c-Titel-Fix; `runtime_status` Canonical-State-Mapping (`idle→OFF`, `loading→LOADING`); Ollama-Delete-Precondition; `ClientRuntimeStatusDTO` Feldliste geschärft; Operator-Responsibility-Note ergänzt. TA v1.3-Write-Access-Klarstellung referenziert.

---

## 1. Scope and Method

- **Scope:** Drei-Quellen-Inventar — UI-Layer, Datenbank-Schemas, Legacy-Configuration-Files. Cross-Reference zwischen den dreien.
- **Method:** Code- und Schema-verifiziert per `fs-local:read_text_file` gegen Repo HEAD. Keine Vermutungen. Wo Code nicht direkt verifiziert werden konnte, ist die Stelle als „TBD — Begründung" markiert.
- **Out-of-scope:** Mental-Model-Diskussion, Architektur-Empfehlungen, Open-Decisions-Resolution, Triangle-Review-Vorbereitung. Diese sind Aufgabe des Concept-Chats.

---

## 2. UI Layer Inventory (Teil A)

### 2.1 governance-panel.js (`Gepetto/EC/ui/js/panels/governance-panel.js`)

**Tabelle 2.1.1 — Interactive Elements (Read+Write):**

| Element | Type | Backend Endpoint | HTTP Method | Payload-Felder | Backend-Speicherort | Achsen-Zuordnung |
|---|---|---|---|---|---|---|
| Read-Approval-Toggle pro Client | Checkbox | `/access/ops/clients/{clientId}` | PUT | `{read_auto_approve: bool}` | `governance.db.clients.read_auto_approve` | Client-Trust Write |
| Write-Approval-Toggle pro Client | Checkbox | `/access/ops/clients/{clientId}` | PUT | `{write_auto_approve: bool}` | `governance.db.clients.write_auto_approve` | Client-Trust Write |
| Workspace-Root-Eingabe + „Set Root"-Button | Text Input + Button | `/access/ops/workspace/set` | POST | `{workspace_root: str}` | `service.yaml.workspace.root` (global) + Side-Effect: `access.db.sessions` (DELETE ALL), `access.db.session_requests` (DELETE ALL), `access.db.workspace_config.root_revision` (INCREMENT) | Workspace-Boundary |
| „Approve"-Button auf Pending-Card (Type=write) | Button | `/access/ops/pending/{requestId}/approve` | POST | (header-only, kein Body) | `pending_queue.jsonl` (state transition + WriteExecutor → filesystem) | Lifecycle-Action |
| „Reject"-Button auf Pending-Card (Type=write) | Button | `/access/ops/pending/{requestId}/reject` | POST | (header-only, kein Body) | `pending_queue.jsonl` (state transition) | Lifecycle-Action |
| „Approve"-Button auf Pending-Card (Type=session) | Button | `/access/ops/sessions/requests/approve` | POST | `{target_client_id: str}` | `access.db.session_requests` (DELETE) + `access.db.sessions` (INSERT) + `access.db.executed_requests` (INSERT log) | Lifecycle-Action |
| „Reject"-Button auf Pending-Card (Type=session) | Button | `/access/ops/sessions/requests/deny` | POST | `{target_client_id: str}` | `access.db.session_requests` (UPDATE status='denied') + `access.db.executed_requests` (INSERT log) | Lifecycle-Action |
| „Preview"-Button auf Pending-Card (Type=write) | Button | `/access/access_read_preview` | POST | `{path: str, lines: int}` | filesystem read-only | Other (Lese-Aktion zur Anzeige im Modal) |
| „Revoke"-Button in Active-Sessions-Tabelle | Button | `/access/ops/sessions/revoke` | POST | `{client_id: str}` | `access.db.sessions` (DELETE für client) | Lifecycle-Action |
| „Refresh"-Button für Pending-Liste | Button | `/access/ops/pending?limit=200` + `/access/ops/sessions/requests` | GET | (kein Body) | (read-only) | Other (UI-only Refresh) |

**Tabelle 2.1.2 — Display Elements (Read-only):**

| Element | Backend Endpoint | HTTP Method | Response-Felder konsumiert | Backend-Quelle | Refresh-Mechanismus |
|---|---|---|---|---|---|
| Pending Requests Liste | `/access/ops/pending?limit=200` | GET | `pending_requests[].{request_id, client_id, path, action, created_at, timestamp}` | `pending_queue.jsonl` (in-memory dict in `ConfirmationHub.state`) | Polling 2 s, plus diff-aware Render-Skip |
| Session Requests Liste (in dieselbe Pending-Liste gemerged) | `/access/ops/sessions/requests` | GET | `requests[].{client_id, requested_at, source_ip, scopes, reason, status}` | `access.db.session_requests` (status='pending') | Polling 2 s |
| Active Sessions Tabelle | `/access/ops/sessions/list` | GET | `sessions[].{client_id, session_id, started_at, expires_at}` | `access.db.sessions` via `SessionManager.list_active_sessions` | Polling 30 s |
| Client Approval Settings Tabelle | `/access/ops/clients` | GET | `clients[].{client_id, display_name, client_type, policy_role, visible_in_ui, description, read_auto_approve, write_auto_approve, ollama_authorized, worker_authorized, governance_authorized, registry_authorized}` | `governance.db.clients` via `MKStore.list_clients()` | Initial load (kein Polling); manueller Refresh via Pending-Refresh-Button löst nicht aus, eigene refreshClientSettings-Methode existiert aber wird nur initial gerufen |
| Client-Type-Badge in Settings-Tabelle | (kein Backend) | — | — | UI-lokales hardcoded Map in `getClientType()`: `{'claude_desktop': 'external', 'chatgpt_desktop': 'external', 'spark_llm': 'local', 'gepetto_ui': 'admin'}` | UI-Reload | 
| Current Workspace Root Anzeige | `/access/ops/workspace/current` | GET | `{workspace_root: str}` | `service.yaml.workspace.root` (global, gleicher Wert für alle Clients) | Initial load + nach Set-Root-Save |

**Befund 2.1.A — Sessions vs. Pending UI-Merge-Logik:** Das UI ruft separate Endpoints (`/ops/pending` für Write-Requests, `/ops/sessions/requests` für Session-Requests) und merged sie clientseitig zu einer „unified" Liste in `normalizePendingRequests()` mit Type-Diskriminator (`'write'` | `'session'`). Backend hat zwei getrennte Storages.

**Befund 2.1.B — Client-Type-Map im UI hardcoded:** `getClientType()` mappt alte Legacy-IDs (`claude_desktop`, `spark_llm`, `gepetto_ui`) auf Type-Strings; die heutige DB hat aber Slot-IDs (`external_1`, `internal_2`, `internal_0`). Die DB liefert `client_type` direkt im Response, das wird aber im Render-Code nicht konsumiert — stattdessen wird `getClientType(client.client_id)` mit der Slot-ID aufgerufen, was immer `'unknown'` liefert.

**Befund 2.1.C — Workspace-Root globaler Single-Value-Editor:** Es existiert genau ein Eingabefeld plus Set-Root-Button für genau einen globalen Root. Kein per-Client-Editor. Kein Change-Preview. Kein Hinweis darauf, welche Sessions invalidiert würden (außer pauschalem Warntext).

---

### 2.2 runtime-launch-panel.js (`Gepetto/EC/ui/js/panels/runtime-launch-panel.js`) + Mixins (`runtime-launch-renderer.js`, `runtime-launch-overrides.js`)

**Tabelle 2.2.1 — Interactive Elements (Read+Write):**

| Element | Type | Backend Endpoint | HTTP Method | Payload-Felder | Backend-Speicherort | Achsen-Zuordnung |
|---|---|---|---|---|---|---|
| Profile-Dropdown vLLM | Select | (Side-Effects nur lokal: `localStorage.gepetto.rtl.selected.vllm`) + `/router/api/heavy/resolve-preview` (debounced) | POST | resolve-preview: `{profile_id, overrides}` | UI-localStorage (Auswahl) + Anzeige der resolved Werte | Runtime-Parameter (Auswahl, nicht Persistierung) |
| Profile-Dropdown TensorRT | Select | (analog vLLM) | POST | analog | UI-localStorage + Anzeige | Runtime-Parameter |
| Profile-Dropdown Ollama | Select | (Side-Effects nur lokal: `localStorage.gepetto.rtl.selected.ollama`) | — | — | UI-localStorage (rein lokal) | Runtime-Parameter |
| GPU Memory Utilization Slider/Input vLLM | Input number (mapped to `kv_cache_budget`) | `/router/api/heavy/resolve-preview` (debounced 300 ms) | POST | `{profile_id, overrides: {kv_cache_budget: float}}` | UI-localStorage `gepetto.rtl.overrides.vllm` (kein DB-Schreiber) — Wert geht erst beim Start als Override-Bundle in `/router/api/heavy/load` mit | Runtime-Parameter (UI-stable: NEIN) |
| KV-Cache DType Dropdown vLLM | Select (mapped to `kv_cache_dtype`) | `/router/api/heavy/resolve-preview` | POST | `{profile_id, overrides: {kv_cache_dtype: str}}` | UI-localStorage `gepetto.rtl.overrides.vllm` (kein DB-Schreiber) | Runtime-Parameter (G3 — nicht UI-stable in DB) |
| Max Model Len Input vLLM | Input number (mapped to `max_context`) | `/router/api/heavy/resolve-preview` | POST | `{profile_id, overrides: {max_context: int}}` | UI-localStorage `gepetto.rtl.overrides.vllm` (kein DB-Schreiber) | Runtime-Parameter (UI-stable: NEIN) |
| Free GPU Memory Fraction Input TensorRT | Input number (mapped to `kv_cache_budget`) | `/router/api/heavy/resolve-preview` | POST | analog vLLM | UI-localStorage `gepetto.rtl.overrides.tensorrt` | Runtime-Parameter |
| Max Seq Len Input TensorRT | Input number (mapped to `max_context`) | `/router/api/heavy/resolve-preview` | POST | analog | UI-localStorage `gepetto.rtl.overrides.tensorrt` | Runtime-Parameter |
| Max Batch Size Input TensorRT | Input number (mapped to `batch_size`) | `/router/api/heavy/resolve-preview` | POST | `{profile_id, overrides: {batch_size: int}}` | UI-localStorage `gepetto.rtl.overrides.tensorrt` | Runtime-Parameter |
| Start-Button vLLM/TRT | Button | `/router/api/heavy/load` | POST | `{profile_id, overrides?: object}` | side-effect: container start; status writes to S2 in-memory state, **nicht** in DB | Lifecycle-Action |
| Stop-Button vLLM/TRT | Button | `/router/api/heavy/stop` | POST | (kein Body) | side-effect: container stop | Lifecycle-Action |
| Start-Button Ollama | Button | `/router/api/ollama/start` | POST | (kein Body) | side-effect: daemon start | Lifecycle-Action |
| Stop-Button Ollama | Button | `/router/api/ollama/stop` | POST | (kein Body) | side-effect: daemon stop | Lifecycle-Action |
| Collapse-Toggle Runtime-Card | `<details>`-Toggle | (kein Backend) | — | — | UI-localStorage `gepetto.rtl.collapsed.{rt}` | Other (UI-only) |
| Collapse-Toggle Param-Group | `<details>`-Toggle | (kein Backend) | — | — | UI-localStorage `gepetto.rtl.paramgroup.{rt}` | Other (UI-only) |
| Collapse-Toggle Effective-Launch | `<details>`-Toggle | (kein Backend) | — | — | UI-localStorage `gepetto.rtl.effectivelaunch.{rt}` | Other (UI-only) |

**Tabelle 2.2.2 — Display Elements (Read-only):**

| Element | Backend Endpoint | HTTP Method | Response-Felder konsumiert | Backend-Quelle | Refresh-Mechanismus |
|---|---|---|---|---|---|
| Profile-Liste pro Runtime | `/router/api/heavy/profiles` | GET | `profiles[].{id, runtime, display, model_name, max_seq_len, capabilities}` | EC `runtime_instances` über S2 in-memory loader | Initial activate() |
| Ollama-Models-Liste | `/router/api/ollama/models` | GET | `models[].{id, display}` | Spark Agent live | bei Ollama-Status-Transition zu READY |
| Active Profile in Runtime-Card | `/router/api/heavy/status` | GET | `{state, active_profile_id, profile_id, active_runtime, since, last_error, activity, health_checks}` | S2 in-memory state — **nicht** in DB | Polling 2 s |
| Ollama daemon active state | `/router/api/ollama/status` | GET | `{active: bool}` | Spark Agent live | Polling 2 s |
| Worker-Badge in Profile-Dropdown (🐝 Worker) | `/m2/api/profiles` | GET | `[]{model_id, display_name, runtime_profile_id, runtime_status, capabilities, worker_ready, governance_status, ...}` | M² assembled view aus EC `runtime_instances` + MK `clients` + S5 health | piggyback auf 2-s-Status-Poll (`pollDiscovery`) |
| Effective-Launch (Resolved by Agent) | `/router/api/heavy/resolve-preview` | POST | `{validated, warnings[], effective_launch.preview.{requested, effective, flags_human, notes}, agent_down?, ui_schema?}` | Spark Agent live (resolve logic) | debounced auf Override-Change + Profile-Change |
| Effective-Launch (Fixed CLI Flags + Container Context) | (kein Backend, lokales JSON) | — | `runtime_templates[id].{cli_flags, docker_flags, docker_env, docker_volumes}` | `Gepetto/EC/ui/config/runtime_specs.v0.json` | Initial load |
| KV-Cache DType Allowed Werteliste | `/router/api/heavy/resolve-preview` | POST | `ui_schema.constraints.kv_cache_dtype.allowed` | Spark Agent live | resolve-preview-Cycle |
| State-Lamp Color (READY/STARTING/ERROR/OFF/UNKNOWN) | `/router/api/heavy/status` + `/router/api/ollama/status` | GET | `{state}` | S2 in-memory + Agent | Polling 2 s |

**Befund 2.2.A — KV-Cache, DType, Max-Context, Worker-Context: keine DB-Persistierung.** UI-Override-Werte leben ausschließlich in `localStorage` (browser-RAM). Beim Start gehen sie als `overrides`-Bundle an `/router/api/heavy/load`; nach Container-Restart oder Browser-Wechsel sind sie weg. EC `runtime_instances`-Spalten `context_ui_max`, `kv_cache_budget_ui_max` existieren in der DB, werden aber von dieser UI-Schicht **nicht** geschrieben (siehe §3.2 Spalten-Status).

**Befund 2.2.B — Worker-Context-Slider existiert nicht.** Das Panel zeigt KV-Cache-Budget, KV-Cache-DType (vLLM only), Max-Context, Max-Batch-Size (TRT only). Ein UI-Element zur Steuerung von `worker_context_limit` existiert in keiner Variante.

**Befund 2.2.C — Active-Runtime-Status pro Client wird nicht UI-konsumiert.** Das Panel liest `runtime_status` aus `/router/api/heavy/status` (das ist S2-process-state, nicht DB-state) und entscheidet aus `active_profile_id` heraus, ob der State `vllm` oder `tensorrt` zugeordnet wird. `clients.active_profile_id` (DB-Spalte, existiert) wird vom Panel nicht gelesen.

**Befund 2.2.D — Drei parallele Profile-Quellen im UI gleichzeitig aktiv:**
- `runtime-launch-panel.js:loadProfiles()` ruft `heavyClient.getProfiles()` (S2-Sicht, `/router/api/heavy/profiles`)
- `runtime-launch-panel.js:pollDiscovery()` ruft `m2Client.getProfiles()` (M²-unified-Sicht, `/m2/api/profiles`)
- `runtime-launch-panel.js:loadOllamaModels()` ruft `heavyClient.ollamaModels()` (Agent live)

Die ersten zwei sind teilweise redundante Catalog-Sichten desselben Datenbestands (Group B aus Process Doc v1.0 §5.2).

---

### 2.3 chat-panel.js + chat-view.js (`Gepetto/EC/ui/js/panels/chat-panel.js`, `chat-view.js`, `chat-view-renderer.js`, `chat-view-worker.js`)

**Tabelle 2.3.1 — Interactive Elements (Read+Write):**

| Element | Type | Backend Endpoint | HTTP Method | Payload-Felder | Backend-Speicherort | Achsen-Zuordnung |
|---|---|---|---|---|---|---|
| Chat-Eingabe-Textarea + Send-Button | Textarea + Button | `/m2/execute` | POST | `{message, runtime, model_id, max_tokens?, messages?}` | side-effect: M² routes to S5 (worker) or S2 (chat); no DB write from this path | Other (Inference-Aufruf) |
| Max-Tokens-Input | Input number | (gepiggybackt auf Send) | — | `max_tokens: int` (Bestandteil `/m2/execute`-Body) | UI-State (nicht persistiert) | Runtime-Parameter |
| Status-Text-Klick (wenn `clickable`) | Click | (kein Backend) | — | — | UI-Navigation: `serviceHub.switchToPanel('runtime-launch')` | Other (UI-only) |
| New-Chat-Button (laut Code-Kommentar) | Button | (kein Backend) | — | — | localStorage `gepetto.chat.unified` (clear) | Other (UI-only) |

**Tabelle 2.3.2 — Display Elements (Read-only):**

| Element | Backend Endpoint | HTTP Method | Response-Felder konsumiert | Backend-Quelle | Refresh-Mechanismus |
|---|---|---|---|---|---|
| Status-Badge im Chat-Header (Ready/Loading/Stopping/...) | `/router/api/heavy/status` + `/router/api/ollama/status` | GET | `{state, active_runtime, runtime, active_profile_id, profile_id, last_error}` | S2 in-memory + Agent | independentes Polling 2 s (BL-045: nicht via rtPanel-State, eigene Polls) |
| Aktives Modell-Label | (über `m2Client.getProfiles()` cache im rtPanel) | — | `unifiedProfiles[].{model_id, display_name, runtime_profile_id}` | M² unified view | piggyback auf rtPanel-Discovery |
| System-Messages bei Status-Transitions | (synthetisiert aus Status-Polling) | — | — | UI-lokal | abgeleitet aus Status-Change-Events |
| Worker-vs-Chat-Loading-Indicator (🐝 vs Thinking) | (über `_getActiveWorkerInfo()` → `rtPanel.getWorkerInfo(profileId)`) | — | `unifiedProfile.worker_ready` | M² unified view (gleiche Quelle wie 2.2 Worker-Badge) | piggyback |

**Befund 2.3.A — Chat-Input-Gating gegen S2-process-state, nicht gegen `clients.active_runtime_status`:** Der Send-Path ist disabled, solange `lastStatus.state !== 'READY'`. `lastStatus` kommt aus `/router/api/heavy/status` (S2 in-memory) bzw. `/router/api/ollama/status`. Das ist **nicht** der per-Client-DB-State; per-Client-State existiert in der DB heute nicht (siehe §3.1 Spalten-Status).

**Befund 2.3.B — `runtime`-Field-Resolution:** UI tolerantes Lesen `lastStatus.active_runtime || lastStatus.runtime` ist vorhanden — Hinterlassenschaft aus dem 4.3.B-Drift-Fix (Path α′). Pydantic-internes Feld `active_runtime` wird über S2-DTO ohne UI-stable Mediation an den Konsumenten geleitet.

---

### 2.4 Service-Clients

**Tabelle 2.4.1 — `access-client.js` (`Gepetto/EC/ui/js/services/access-client.js`):**

| Methode | Endpoint | HTTP Method | Request | Response (Form) |
|---|---|---|---|---|
| `listPending(limit)` | `/access/ops/pending?limit=N` | GET | (header-only) | `{status, count, pending_requests[]}` |
| `getPending(requestId)` | `/access/ops/pending/{id}` | GET | (header-only) | `{status, request{}}` |
| `approvePending(requestId)` | `/access/ops/pending/{id}/approve` | POST | (header-only, NO body) | `{status, request_id, correlation_id, message}` |
| `rejectPending(requestId)` | `/access/ops/pending/{id}/reject` | POST | (header-only, NO body) | `{status, request_id, correlation_id, message}` |
| `readPreview(path, lines)` | `/access/access_read_preview` | POST | `{path, lines}` | `{status, path, content, lines_returned}` |
| `health()` | `/access/health` | GET | — | `{status}` |
| `getWorkspaceCurrent()` | `/access/ops/workspace/current` | GET | — | `{status, workspace_root}` |
| `setWorkspaceRoot(body)` | `/access/ops/workspace/set` | POST | `{workspace_root}` | `{status, old_root, new_root, root_revision, sessions_revoked, requests_cleared}` |
| `getSessionsList()` | `/access/ops/sessions/list` | GET | — | `{status, sessions[]}` |
| `revokeSession(body)` | `/access/ops/sessions/revoke` | POST | `{client_id}` | `{status, revoked}` |
| `getSessionRequests()` | `/access/ops/sessions/requests` | GET | — | `{status, count, requests[]}` |
| `approveSessionRequest(body)` | `/access/ops/sessions/requests/approve` | POST | `{target_client_id}` | `{status, approved, client_id, session{}}` |
| `denySessionRequest(body)` | `/access/ops/sessions/requests/deny` | POST | `{target_client_id}` | `{status, denied}` |
| `getClientSettings()` | `/access/ops/clients` | GET | — | `{status, clients[]}` (12 Felder pro Client, §2.1.2) |
| `updateClientSettings(clientId, settings)` | `/access/ops/clients/{id}` | PUT | `{read_auto_approve?, write_auto_approve?}` | `{status, slot_id, updated{}}` |

**Tabelle 2.4.2 — `heavy-client.js` (`Gepetto/EC/ui/js/services/heavy-client.js`):**

| Methode | Endpoint | HTTP Method | Request | Response (Form) |
|---|---|---|---|---|
| `getProfiles()` | `/router/api/heavy/profiles` | GET | — | `{profiles[].{id, runtime, display, model_name, max_seq_len, capabilities}}` |
| `getStatus()` | `/router/api/heavy/status` | GET | — | `{state, active_profile_id, active_runtime, since, last_error, activity, health_checks, warnings}` (Pydantic `HeavyStatusResponse` — kein UI-stable DTO) |
| `resolvePreview(profileId, overrides)` | `/router/api/heavy/resolve-preview` | POST | `{profile_id, overrides}` | `{validated, warnings[], effective_launch, agent_down?, ui_schema?}` |
| `load(profileId, overrides)` | `/router/api/heavy/load` | POST | `{profile_id, overrides?}` | `{ok, message}` per Pydantic; JSDoc claims `{status: "accepted", profile_id}` (DTO-Drift) |
| `stop()` | `/router/api/heavy/stop` | POST | — | `{ok, was_running, was_cancelled}` |
| `ollamaStart()` | `/router/api/ollama/start` | POST | — | `{status: "started"}` |
| `ollamaStop()` | `/router/api/ollama/stop` | POST | — | `{status: "stopped"}` |
| `ollamaStatus()` | `/router/api/ollama/status` | GET | — | `{active: bool}` |
| `ollamaModels()` | `/router/api/ollama/models` | GET | — | `{models[]}` (BL-035 graceful empty wenn 503) |

**Tabelle 2.4.3 — `m2-client.js` (`Gepetto/EC/ui/js/services/m2-client.js`):**

| Methode | Endpoint | HTTP Method | Request | Response (Form) |
|---|---|---|---|---|
| `execute(message, modelId, options)` | `/m2/execute` | POST | `{message, runtime, model_id, max_tokens?, messages?}` | WorkerResult or chat response (M² bestimmt anhand `termination`-Field) |
| `getProfiles()` | `/m2/api/profiles` | GET | — | `[]{model_id, display_name, runtime_profile_id, runtime_status, capabilities, worker_ready, governance_status, ...}` (hand-built Dict in M², kein Pydantic) |
| `getHealth()` | `/m2/health` | GET | — | `{status, worker_models_loaded}` |

**Tabelle 2.4.4 — `router-client.js` (`Gepetto/EC/ui/js/services/router-client.js`):**

| Methode | Endpoint | HTTP Method | Request | Response (Form) |
|---|---|---|---|---|
| `getRouterInfo()` | (kein Backend, lokal) | — | — | `{name: "Router", contract: "vnext"}` |
| `listModels()` | `/router/api/models` | GET | — | `{engines[]}` |
| `health()` | `/router/api/health` | GET | — | `{status}` |
| `chat(engine, message, stream, correlationId)` | `/router/api/chat` | POST | `{engine, messages: [{role, content}], stream}` | chat response — laut Code im UI **nicht aktiv aufgerufen** (alle Chat-Ausführung läuft über `m2Client.execute`); router-client wird nur initialisiert und für Health-Anzeige genutzt |

**Tabelle 2.4.5 — `api-client.js` Base (`Gepetto/EC/ui/js/services/api-client.js`):**

`GepettoApiClient.request()` setzt für jeden Aufruf folgende Header:

- `Content-Type: application/json`
- `X-Client-Id: {this.clientId}` (aus `window.GEPETTO_CONFIG.clientId`)
- `X-Correlation-Id: {generated UUID v4 oder caller-provided}`

`config.js` setzt `window.GEPETTO_CONFIG.clientId = "internal_0"` (post-Path-α′ stabilisiert auf Slot-ID). 

Die Backend-Helper akzeptieren beide Header-Namen tolerantly: `X-Access-Client-Id` (canonical) oder `X-Client-Id` (legacy/UI). Quelle: `extract_and_validate_ops_client()` in `Gepetto/EC/file_service/adapters/http_common.py`.

---

### 2.5 Workspace-Editor — Lokalisierung

Der Workspace-Editor lebt **im Governance-Panel** (Section „Workspace Root" am unteren Ende), nicht in einem eigenen Panel. Felder: 1× Anzeige aktueller Root, 1× Eingabefeld neuer Root, 1× „Set Root"-Button. Implementiert in `governance-panel.js:renderContent` und `handleSetRoot`.

---

### 2.6 Findings UI-Layer (Konsolidierung Sektion 2)

**A. UI-Elemente ohne eindeutige Backend-Speicherort-Zuordnung (Drift-Verdacht):**

- KV-Cache-Budget, KV-Cache-DType, Max-Context, Max-Batch-Size: leben in browser-localStorage, nicht in DB. EC-Spalten dafür existieren teilweise (`kv_cache_budget_ui_max`, `kv_cache_dtype`, `context_ui_max`) aber werden vom UI-Schreibpfad nicht angesprochen.
- Worker-Context: keinerlei UI-Element existiert.
- Per-Client-Active-Runtime-Status: UI konsumiert process-state, nicht DB.

**B. UI-State-Machines, die Backend-Truth duplizieren:**

- `RuntimeLaunchPanel.runtimeStates` mirror't `/router/api/heavy/status` plus eigene Logik (UNKNOWN-Initialstate, STARTING/STOPPING-Race-Guards, ERROR-Refresh-Retries).
- `ChatView.lastStatus` führt eigenes Status-Polling parallel zum RuntimeLaunch-Polling (BL-045 explizit so entkoppelt).
- `localStorage.gepetto.rtl.*` Keys: 12+ verschiedene UI-State-Keys (selected, overrides, lastSuccess, collapsed, paramgroup, effectivelaunch).

**C. Zwei UI-Pfade auf dasselbe Backend-Feld (Group B aus Process Doc v1.0):**

- Profile-Catalog: `heavyClient.getProfiles()` und `m2Client.getProfiles()` werden beide aktiv aufgerufen und beide in UI-State gehalten (`this.profiles` aus Heavy, `this.unifiedProfiles` aus M²). Group B Violation per Process Doc v1.0 §5.2.
- Status-Polling: `runtime-launch-panel.js` und `chat-view.js` pollen beide `/router/api/heavy/status` und `/router/api/ollama/status` unabhängig (BL-045 absichtlich entkoppelt — nicht Drift, sondern Designentscheidung).

**D. Identitäts-Header-Quelle:**

- `window.GEPETTO_CONFIG.clientId` aus `config.js` ist der Single Point of Truth. Gesetzt auf `"internal_0"`. Geht via `X-Client-Id` in alle Requests.
- Backend akzeptiert sowohl `X-Access-Client-Id` als auch `X-Client-Id`.

**E. Workspace-Editor liegt im Governance-Panel:** Nicht in eigenem Panel. Heute global, nicht per-Client.

---

## 3. Database Schema Inventory (Teil B)

### 3.1 MK Governance DB (`Gepetto/MK/governance/data/governance.db`)

Quellen: `Gepetto/MK/governance/migrations/{001,002}.sql`, `Gepetto/MK/governance/seeds/001_all_slots.sql`, `Gepetto/MK/governance/models.py` (`Client` dataclass), `Gepetto/MK/governance/store.py` (`MKStore`).

**Tabelle: `clients`**

| Spalte | Type | Constraints | Default | Eingeführt in Migration | Konsumenten (Code-Pfade) | Schreiber (Code-Pfade) | Status |
|---|---|---|---|---|---|---|---|
| `client_id` | TEXT | PRIMARY KEY | — | 001 | `MKStore.get_client/list_clients`, `AccessService.check_access` (Schritt 1), `extract_and_validate_ops_client` (Layer 3), `http_endpoints_ops_clients`, `http_endpoints_ops_workspace`, `http_endpoints_ops_pending`, `http_endpoints_ops_sessions` | Seed only (`seeds/001_all_slots.sql`); slot universe Python-enforced via `Gepetto/MK/governance/slots.py` | Active |
| `display_name` | TEXT | (nullable) | — | 001 | `AccessService.check_access` (NULL → unoccupied_slot deny), `http_endpoints_ops_clients` (DTO), `governance-panel.js` (consumed via DTO but **nicht gerendert** — siehe §2.1.B) | `GovernanceTooling` (write-API) | Active |
| `client_type` | TEXT | NOT NULL CHECK IN ('external', 'internal') | — | 001 | `AccessService.check_access`, `http_endpoints_ops_clients` (DTO), `policy_engine.evaluate` (zone matching) | `GovernanceTooling` | Active |
| `visible_in_ui` | INTEGER | NOT NULL DEFAULT 1 CHECK IN (0,1) | 1 | 001 | `MKStore.list_clients(visible_only=True)`, `http_endpoints_ops_clients` (DTO) | `GovernanceTooling` | Active |
| `active_profile_id` | TEXT | (nullable) | — | 001 | `MKStore.list_clients` (in DTO), kein UI-Konsument verifiziert | kein Schreibpfad in den durchsuchten Code-Pfaden verifiziert (`store.py` ist Read-only, `tooling.py` und `cli.py` nicht final geprüft) | Spalte existiert; Live-DB §3.6: NULL in allen 7 Rows |
| `max_lines` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | `AccessService.get_client_limits` → `ClientLimits` für `file_ops` | `GovernanceTooling` | Active |
| `max_bytes` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | `AccessService.get_client_limits` | `GovernanceTooling` | Active |
| `allow_full_file` | INTEGER | NOT NULL DEFAULT 0 CHECK IN (0,1) | 0 | 001 | `AccessService.get_client_limits` | `GovernanceTooling` | Active |
| `read_auto_approve` | INTEGER | NOT NULL DEFAULT 0 CHECK IN (0,1) | 0 | 001 | `AccessService.check_access` (Schritt 2 Read-Gate) | `GovernanceTooling.set_approval` via `PUT /access/ops/clients/{slot_id}` | Active |
| `write_auto_approve` | INTEGER | NOT NULL DEFAULT 0 CHECK IN (0,1) | 0 | 001 | `AccessService.check_access` (Schritt 4 Write-Gate) | `GovernanceTooling.set_approval` | Active |
| `ollama_authorized` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | `MKStore.list_clients` (in DTO); produktive Konsumstelle nicht verifiziert | Schreibpfad nicht verifiziert | Live-DB §3.6: 0 in allen 7 Rows |
| `worker_authorized` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | M² governance bundle assembly (per Charter §10) — Verifikation in M² Code nicht final geprüft | Schreibpfad nicht verifiziert | Live-DB §3.6: 1 für `internal_0`, `internal_2`; 0 sonst |
| `governance_authorized` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | `extract_and_validate_ops_client` (Layer 3 — gates ALL `/ops/*` routes) | `GovernanceTooling` | Live-DB §3.6: 1 nur für `internal_0` |
| `registry_authorized` | INTEGER | NOT NULL DEFAULT 0 | 0 | 001 | `MKStore.list_clients` (in DTO); EC Registry CLI Konsumstelle nicht verifiziert | Schreibpfad nicht verifiziert | Live-DB §3.6: 1 nur für `internal_0` |
| `description` | TEXT | (nullable) | — | 001 | `http_endpoints_ops_clients` (DTO) | `GovernanceTooling` | Active |
| `created_at` | TEXT | NOT NULL | — | 001 | (audit-only) | seed + `GovernanceTooling` | Active |
| `updated_at` | TEXT | NOT NULL | — | 001 | (audit-only) | seed + `GovernanceTooling` | Active |
| `updated_by` | TEXT | NOT NULL DEFAULT 'system' | 'system' | 001 | (audit-only) | seed + `GovernanceTooling` | Active |
| `policy_role` | TEXT | (nullable, Python-validated 'external' | 'local_remote' | 'admin') | — | 002 | `AccessService.check_access` (NULL → unclassified_slot deny), `policy_engine.evaluate` (Zone-Role-Lookup), `http_endpoints_ops_clients` (DTO) | `GovernanceTooling.set_policy_role`, seed (`internal_0='admin'`), `migrate_from_yaml` | Active — **BL-051-Target: retire (Sub 3.5)** weil Pfad-Sensitivitäts-Achse retired wird |

**Indexes:**

| Index | Eingeführt in | Status |
|---|---|---|
| `idx_clients_visible` ON `clients(visible_in_ui) WHERE visible_in_ui = 1` | 001 | Active |

**Migrations chronologisch:**

| Datei | Zweck (Einzeiler) |
|---|---|
| `001_initial_schema.sql` | CREATE clients-Tabelle (18 Spalten), idx_clients_visible |
| `002_add_policy_role.sql` | ADD COLUMN policy_role; backfill internal_0='admin' |

**Seeds:**

| Datei | Zweck |
|---|---|
| `001_all_slots.sql` | INSERT 7 slot rows: external_1/2/3, internal_0/1/2/3. internal_0 als Bootstrap-Admin (governance/registry/worker_authorized=1, display_name='Gepetto_UI', policy_role='admin'). Alle anderen mit display_name=NULL initialisiert; werden später via `GovernanceTooling`/Operator besetzt. |

---

### 3.2 EC Registry DB (`Gepetto/EC/registry/data/registry.db`)

Quellen: `Gepetto/EC/registry/migrations/{001..006}.sql`, `Gepetto/EC/registry/models.py` (`RuntimeInstance` dataclass mit 49 Feldern), `Gepetto/EC/registry/store.py`.

**Tabelle: `runtime_instances`** (post-006: 48 Spalten — `agent_spec` dropped, FK zu `models` entfernt, `models` table dropped)

| Spalte | Type | Constraints | Default | Eingeführt in | Konsumenten | Schreiber | Status |
|---|---|---|---|---|---|---|---|
| `runtime_profile_id` | TEXT | PRIMARY KEY | — | 001 | `RegistryStore`, S2 `runtimes_loader`, M² `_build_profiles_from_registry`, S5 worker dispatch, UI via `/router/api/heavy/profiles` und `/m2/api/profiles` | `RegistryTooling` (CLI), Migration backfill | Active |
| `model_id` | TEXT | NOT NULL (no FK seit 005) | — | 001 | analog | analog | Active |
| `runtime` | TEXT | NOT NULL | — | 001 | analog | analog | Active |
| `device` | TEXT | NOT NULL | — | 001 | analog | analog | Active |
| `container_image` | TEXT | (nullable) | — | 001 | S2 lifecycle, Spark Agent | analog | Active |
| `container_name` | TEXT | (nullable) | — | 001 | analog | analog | Active |
| `runtime_version` | TEXT | (nullable) | — | 001 | analog | analog | Active |
| `endpoint` | TEXT | (nullable) | — | 001 | S2 routing, M² inference forwarding | analog | Active |
| `health_url` | TEXT | (nullable) | — | 001 | S2 health probes | analog | Active |
| `port` | INTEGER | (nullable) | — | 001 | S2 lifecycle | analog | Active |
| `start_script` | TEXT | (nullable) | — | 001 | Spark Agent resolver | analog | Active |
| `stop_script` | TEXT | (nullable) | — | 001 | analog | analog | Active |
| `max_seq_len` | INTEGER | (nullable) | — | 001 | UI-Anzeige profile catalog, S2 | analog | Active |
| `capabilities` | TEXT | (JSON string) | '{}' | 001 | M² `_build_profiles_from_registry` (worker_ready inference) | analog | Active |
| `warmup_prompt` | TEXT | | 'Hi' | 001 | S2 health/warmup logic | analog | Active |
| `warmup_max_tokens` | INTEGER | | 8 | 001 | S2 | analog | Active |
| `warmup_timeout_sec` | INTEGER | | 30 | 001 | S2 | analog | Active |
| `runtime_status` | TEXT | | 'idle' | 001 | M² `_build_profiles_from_registry` (DTO field), S2 update_status | S2 lifecycle (per OD-1: deprecated to diagnostic, was authoritative pre-BL-046) | Active — **deprecated per Process Doc v1.0 OD-1** (per-Profile-Status wird historical/diagnostic; per-Client-Status wird Live-Truth — Spalten dafür fehlen) |
| `last_updated` | TEXT | NOT NULL | — | 001 | (audit) | analog | Active |
| `registered_at` | TEXT | NOT NULL | — | 001 | (audit) | analog | Active |
| `client_id` | TEXT | NOT NULL (since 005) | — | 003 (nullable), 005 (NOT NULL enforced) | S2 routing per-client, M² unified profiles, idx_ri_client_id | `RegistryTooling`, `pump_client_id.py` | Active |
| `worker_capable` | BOOLEAN | | 0 | 003 | M² `_build_profiles_from_registry` (capabilities), UI worker badges, S5 worker pool selection | operator-set via Phase 1.4 pump (target: Assessment Center) | Active |
| `fc_parser` | TEXT | (nullable) | — | 003 | S5 worker tool-calling parser selection (per Code-Konsumption-Pfad) | kein Schreibpfad verifiziert; Migration-Backfill-Pumps haben Spalte nicht befüllt | Live-DB §3.6: 22/22 NULL — kein produktiver Schreiber im durchsuchten Code-Bestand |
| `context_max_technical` | INTEGER | (nullable) | — | 003 | UI slider upper bound (theoretisch) | spike-derived backfill | Active |
| `context_ui_max` | INTEGER | (nullable) | — | 003 | Spark Agent `/resolve` als Slider-Wert-Quelle (über resolve-preview ui_schema, indirekt) | UI-Schreibpfad existiert nicht (Befund 2.2.A); Migration-Backfill via Phase-1-Pumps von BL-046 Slice 2 Compact | Live-DB §3.6: 16/22 gepflegt, 6/22 NULL (NULLs korrespondieren mit den 6 Ollama-Rows) |
| `kv_cache_budget_max_technical` | REAL | (nullable) | — | 003 | UI slider upper bound | spike-derived backfill | Active |
| `kv_cache_budget_ui_max` | REAL | (nullable) | — | 003 | Spark Agent `/resolve` (analog `context_ui_max`) | UI-Schreibpfad existiert nicht; Migration-Backfill via Phase-1-Pumps | Live-DB §3.6: 16/22 gepflegt, 6/22 NULL (Ollama-Rows) |
| `kv_cache_dtype` | TEXT | (nullable) | — | 003 | UI dropdown current value | UI-Schreibpfad existiert nicht; Migration-Backfill via Phase-1-Pumps | Live-DB §3.6: 10/22 gepflegt, 12/22 NULL (6 Ollama-Rows + 6 weitere Rows ohne dtype) |
| `kv_cache_dtype_allowed` | TEXT | (JSON array string) | '[]' | 003 | UI dropdown options-Quelle ist heute `resolve-preview.ui_schema.constraints.kv_cache_dtype.allowed` (Spark Agent live), nicht diese DB-Spalte | Migration-Backfill via Phase-1-Pumps | Live-DB §3.6: 16/22 gepflegt, 6/22 NULL (Ollama-Rows) |
| `worker_status` | TEXT | CHECK NULL OR IN ('recommended','supported','experimental','paused') | — | 003 | M² `_build_profiles_from_registry` (governance_status field in DTO) | operator-set; Migration-Backfill aus retired `worker_governance.yaml` | Live-DB §3.6: 6/22 gepflegt, 16/22 NULL |
| `default_max_tokens` | INTEGER | (nullable) | — | 003 | S5 worker default (über M² governance bundle) | analog `worker_status` | Live-DB §3.6: 6/22 gepflegt, 16/22 NULL |
| `default_temperature` | REAL | (nullable) | — | 003 | analog `default_max_tokens` | analog `worker_status` | Live-DB §3.6: 6/22 gepflegt, 16/22 NULL |
| `worker_context_limit` | INTEGER | (nullable) | — | 003 | S5 worker context cap (über M² governance bundle) | analog `worker_status` | Live-DB §3.6: 6/22 gepflegt, 16/22 NULL; kein UI-Element heute (Befund 2.2.B) |
| `cli_flags` | TEXT | (JSON object) | '{}' | 003 | S2 launch builder | spec-derived backfill | Active |
| `quirks` | TEXT | (JSON object) | '{}' | 003 | S2/Agent runtime quirks | spec-derived | Active |
| `model_display_name` | TEXT | (nullable) | — | 003 (als `display_name`), 004 (RENAME zu `model_display_name`) | M² `_build_profiles_from_registry` (display_name field), UI profile catalog | analog | Active |
| `model_family` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `parameter_count` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `quantization` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `training_language` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `strengths` | TEXT | (JSON array, nullable) | — | 003 | sedcard | analog | Active |
| `reasoning_depth` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `notes` | TEXT | (nullable) | — | 003 | sedcard | analog | Active |
| `work_quality` | REAL | (nullable) | — | 003 | sedcard (Epoptis-target) | analog | Active |
| `response_time_avg` | REAL | (nullable) | — | 003 | sedcard | analog | Active |
| `created_via` | TEXT | NOT NULL DEFAULT 'migration' CHECK IN ('assessment','admin_bootstrap','admin_hotfix','migration') | 'migration' | 003 | provenance | RegistryTooling | Active |
| `created_by` | TEXT | (nullable) | — | 003 | provenance | RegistryTooling | Active |
| `created_at` | TEXT | (nullable) | — | 003 | provenance | RegistryTooling | Active |

**Indexes:**

| Index | Eingeführt | Status |
|---|---|---|
| `idx_ri_model_id` ON `runtime_instances(model_id)` | 001 | Active |
| `idx_ri_device` ON `runtime_instances(device)` | 001 | Active |
| `idx_ri_runtime` ON `runtime_instances(runtime)` | 001 | Active |
| `idx_ri_client_id` ON `runtime_instances(client_id)` | 003 | Active |
| `idx_ri_worker_capable` ON `runtime_instances(worker_capable)` | 003 | Active |

**Migrations chronologisch:**

| Datei | Zweck (Einzeiler) |
|---|---|
| `001_initial_schema.sql` | CREATE models (legacy), runtime_instances; 3 Indizes |
| `002_drop_legacy_schema_meta.sql` | DROP `_schema_meta` (pre-framework metadata) |
| `003_bl046_slice2_schema_consolidation.sql` | ALTER runtime_instances + 28 Spalten (provider, capabilities, KV-cache, worker governance, sedcard, provenance) + 2 Indizes |
| `004_bl046_slice2_compact_rename_display_name.sql` | RENAME COLUMN `display_name` → `model_display_name` |
| `005_bl046_slice2_cleanup_drop_agent_spec.sql` | Table-Rebuild: DROP `agent_spec`, ENFORCE `client_id NOT NULL`, REMOVE FK to models |
| `006_bl046_slice2_cleanup_drop_models.sql` | DROP TABLE `models` (legacy sedcard table, denormalized into runtime_instances) |

**Seeds:** keine SQL-Seeds; `runtime_instances`-Rows entstehen via `RegistryTooling` CLI bzw. Migration-Backfill aus `agent_spec`/`worker_governance.yaml`/Spec YAMLs (BL-046 Slice 2 Compact Phase 1.x).

---

### 3.3 S1 Access — Sessions/Pending Storage

**Storage-Inventur** (suchst nach SQLite-Tabellen, In-Memory-Stores, File-basierte Persistierung in `Gepetto/EC/file_service/` und `Gepetto/M2/`):

| Storage | Type | Schema oder Datenform | Reader-Code | Writer-Code | Lifetime |
|---|---|---|---|---|---|
| `access.db` (SQLite-File: `Gepetto/EC/file_service/data/access.db`) → Tabelle `sessions` | DB | `(client_id PK, session_id, workspace_root_revision INT, started_at, last_activity, expires_at, status CHECK IN ('active','expired','terminated'))` + 3 Indizes (expires, status, revision) | `SQLiteSessionStore.{get, list_active, cleanup_expired, get_current_root_revision}` über `SessionManager` → `AccessService.check_access`, `http_endpoints_ops_sessions` | `SQLiteSessionStore.{set, delete, delete_all_sessions, increment_root_revision}` über `SessionManager`, `AccessService.apply_workspace_root_change` | persistent (DB-File, WAL-mode, 240 min Default-Timeout) |
| `access.db` → Tabelle `workspace_config` | DB | `(key PK, value, updated_at)` mit Initial-Row `('root_revision', '0', ts)` | `SQLiteSessionStore.get_current_root_revision` | `SQLiteSessionStore.increment_root_revision` (called bei jedem `apply_workspace_root_change`) | persistent |
| `access.db` → Tabelle `session_requests` | DB | `(client_id PK, requested_at, source_ip, scopes JSON, reason, status CHECK IN ('pending','approved','denied','expired'))` + Index status | `SQLiteSessionRequestStore.{get, list_pending, check_request_status, count, approve, deny}` → `http_endpoints_ops_sessions` | `SQLiteSessionRequestStore.{set, upsert, delete, delete_all_requests, approve→DELETE, deny→UPDATE}` über `AccessService.check_access` Schritt 2 (external+read+no-session) und HTTP endpoints | persistent |
| `access.db` → Tabelle `executed_requests` | DB | `(request_id PK, client_id, action, executed_at, result)` + 2 Indizes (client, time) — **Audit/History-Log** für Bug #1 LLM-Status-Feedback | `SQLiteSessionRequestStore.check_request_status` (über MCP-Adapter) | `SQLiteSessionRequestStore.{approve, deny}` (jeweils INSERT log row), `cleanup_old_executed` | persistent (24h cleanup) |
| `pending_queue.jsonl` (`Gepetto/EC/file_service/data/pending_queue.jsonl`) | File-based event log + In-Memory derived state | Append-only JSONL events; in-memory state dict in `ConfirmationHub.state` | `ConfirmationHub.{get_pending_requests, get_request, _load_queue}`, `http_endpoints_ops_pending` (mit `hub.reload()` vor jedem Read) | `ConfirmationHub.{create_request, approve_request, reject_request}` via `AccessService.check_access` Schritt 4 (write+pending_confirmation) und HTTP approve/reject endpoints | persistent (event-log), restart-safe |
| `pending_payloads/` (Ordner: `Gepetto/EC/file_service/data/pending_payloads/`) | File-based payload store | binäre/Text-Files mit SHA256-Verifikation | `ConfirmationHub` während `approve_request` | `ConfirmationHub.create_request` (writes payload before queue event) | wird bei `approve` (success) gelöscht, bei `reject`/`error` für Debug behalten |

**Sessions vs. Pending Diskriminierung:**

- **Read-Pfad:** `external_1` ohne `read_auto_approve` → erzeugt einen Eintrag in `access.db.session_requests` (Type: pending session-request). Auf Approve: Row in `session_requests` wird gelöscht, neue Row in `access.db.sessions` wird erzeugt, plus Log in `executed_requests`. Auf Deny: Row in `session_requests` bleibt mit `status='denied'`, Log in `executed_requests`.
- **Write-Pfad:** Jeder Client ohne `write_auto_approve` → erzeugt Event in `pending_queue.jsonl` (Type: pending write-request) plus Payload in `pending_payloads/`. Auf Approve: WriteExecutor führt aus, Queue-Event State-Transition, Payload wird gelöscht. Auf Reject: Queue-Event State-Transition, Payload wird gelöscht.

**Beide Storages sind getrennt** (Session-Requests in SQLite, Write-Requests in JSONL+Files). Das UI merged sie clientseitig zu einer „unified" Pending-Liste (Befund 2.1.A).

**Live-Stand der `access.db`** (Verifikation §3.6): 4 Tabellen vorhanden, kein zusätzliches legacy `client_settings`-Table. `sessions`, `session_requests`, `executed_requests` sind aktuell leer. `workspace_config` enthält 1 Row (`root_revision`).

---

### 3.4 Sonstige Persistierungs-Stellen

| Store | Speicherort | Zweck | Status |
|---|---|---|---|
| Audit-Log | `Gepetto/EC/file_service/data/access_log.jsonl` | append-only Audit-Trail aller `check_access`/`/ops/*`-Calls | Active, append-only, kein BL-051-Scope |
| Capability Store | `~/.cache/gepetto/capabilities/capability_store.json` (per master.md §4) | Runtime-Capability-Discovery-Cache | Active, kein BL-051-Scope |
| Spark Agent State | Spark-side (außerhalb Repo) | container lifecycle | Active, kein BL-051-Scope |
| Logs | `Gepetto/logs/` und `Gepetto/var/log/` | Service-Logs | Active, kein BL-051-Scope |
| MCP Config | `%APPDATA%\Claude\claude_desktop_config.json` (extern, siehe §4) | Bootstrap-Config für MCP-Adapter | Active — siehe §4 für Inhalt + Drift-Bewertung |

---

### 3.5 Findings DB-Layer (Konsolidierung Sektion 3)

**A. Spalten, die laut Process Doc v1.0 §2.1 / §2.2 / §5.3 als „NEW required" gelistet sind und bestätigt heute fehlen:**

In `governance.db.clients`:
- `workspace_root` — fehlt
- `active_runtime_profile_id` — fehlt (Spalte `active_profile_id` existiert seit 001, ist aber semantisch verschieden: kein Status, kein Since-Timestamp; Live-DB §3.6 zeigt: NULL in allen 7 Rows)
- `active_runtime_status` — fehlt
- `active_runtime_since` — fehlt

In `runtime_instances`:
- `kv_cache_budget_ui_value` — Process Doc v1.0 §5.3 listet als „NEW"; tatsächlich existiert die Spalte als `kv_cache_budget_ui_max` (Migration 003). **Boundary case:** der Name ist abweichend; ob `_ui_max` und `_ui_value` semantisch identisch sind (single-value-per-profile) oder ob `_ui_value` eine neue Spalte für aktiven UI-Wert sein soll, während `_ui_max` Slider-Obergrenze meint — TBD im Concept-Chat.
- `max_context_ui_value` — analog: `context_ui_max` existiert (003), Naming-Drift gegen Process Doc.
- `kv_cache_budget_min`, `max_context_min` (Slider lower bounds laut Process Doc v1.0 §2.2) — fehlen.
- `worker_context_ui_value` — Process Doc v1.0 §5.3 listet als „NEW"; `worker_context_limit` existiert (003); analog Naming-Drift / TBD.

**Konsolidierte Naming-Drift-Tabelle (Process Doc v1.0 vs. heutige DB):**

| Process Doc nennt | DB hat heute | Live-DB §3.6 | Semantik-Frage für Concept-Chat |
|---|---|---|---|
| `kv_cache_budget_ui_value` | `kv_cache_budget_ui_max` | 16/22 gepflegt | Single-Value oder Slider-Obergrenze? |
| `max_context_ui_value` | `context_ui_max` | 16/22 gepflegt | analog (Single-Value vs. Slider-Obergrenze) |
| `worker_context_ui_value` | `worker_context_limit` | 6/22 gepflegt | Limit oder aktiver UI-Wert? |
| `kv_cache_dtype_ui_value` | `kv_cache_dtype` | 10/22 gepflegt | analog (Single-Value vs. anderer Begriff) |
| `kv_cache_budget_min` | (existiert nicht) | — | Slider-Untergrenze fehlt komplett |
| `max_context_min` | (existiert nicht) | — | Slider-Untergrenze fehlt komplett |
| `active_runtime_profile_id` | `active_profile_id` (existiert seit 001) | 7/7 NULL | Reuse oder neue Spalte mit anderer Semantik (Status+Since-Bundle)? |
| `active_runtime_status` | (existiert nicht) | — | neue Spalte |
| `active_runtime_since` | (existiert nicht) | — | neue Spalte |
| `workspace_root` (in `clients`) | (existiert nicht) | — | neue Spalte |

**B. Spalten, die im Process Doc als nötig gelistet sind und überraschenderweise schon existieren:** Im Wesentlichen die zuvor unter A erwähnten `_ui_max`-Spalten, falls Concept-Chat sie als ausreichend für das UI-Stable-Value-Konzept akzeptiert. Plus `kv_cache_dtype` (existiert seit 003), `kv_cache_dtype_allowed` (existiert seit 003).

**C. Tabellen mit Status „Unused" oder „Effectively Unused":**

- `clients.active_profile_id` — Live-DB §3.6: NULL in allen 7 Rows. Schreibpfad in den durchsuchten Code-Pfaden nicht verifiziert (`store.py` ist Read-only; `tooling.py`/`cli.py` nicht final geprüft).
- `runtime_instances.fc_parser` — Live-DB §3.6: 22/22 NULL. Spalte existiert seit Migration 003; Backfill-Pumps haben sie nicht befüllt; kein Schreibpfad verifiziert.
- `runtime_instances.context_ui_max`, `kv_cache_budget_ui_max`, `kv_cache_dtype`, `kv_cache_dtype_allowed` — Live-DB §3.6: durch Phase-1-Pumps von BL-046 Slice 2 Compact gepflegt (16/22 bzw. 10/22 Rows). NULL-Cluster (6/22) korrespondiert mit den 6 Ollama-Rows. Werden vom Spark Agent `/resolve`-Pfad konsumiert (über `resolve-preview.ui_schema`); ein UI-Schreibpfad zurück in die DB existiert nicht (Befund 2.2.A).

**Ollama-Rows in `runtime_instances`:** Live-DB §3.6: 6 Rows mit `runtime='ollama'` existieren. Das UI bezieht Ollama-Models heute live vom Spark Agent (`/router/api/ollama/models`), nicht aus dieser Tabelle. Im UI-Code `runtime-launch-panel.js:loadOllamaModels()` werden die DB-Ollama-Rows aus `heavyClient.getProfiles()` unmittelbar durch die Agent-Live-Liste ersetzt (Filter `this.profiles = this.profiles.filter(p => p.runtime !== 'ollama')` gefolgt von Inject der Agent-Models). Damit haben die 6 DB-Ollama-Rows aktuell keinen UI-Konsumpfad; ein anderer Konsument (M² `_build_profiles_from_registry`, S2 Loader) wurde nicht final verifiziert.

**D. Sessions/Pending-Storage-Realität — Aussage zur OD-2-Liste:**

OD-2 fragt: „eine Tabelle vs. zwei". Realität ist drei Storages:
- Sessions: `access.db.sessions` (1 Tabelle)
- Pending Session-Requests: `access.db.session_requests` (1 Tabelle, mit `executed_requests` als Audit-Log-Anhängsel)
- Pending Write-Requests: `pending_queue.jsonl` + `pending_payloads/` (File-basiert, nicht SQLite)

Die OD-2-Varianten A/B/C aus Concept v0.1.1 §10 gehen alle implizit von „SQLite vs. SQLite" aus. Der dritte Pfad (JSONL-Eventlog) ist im OD nicht erfasst — das ist eine zusätzliche Faktenbasis für den Concept-Chat. Variante A (eine `pending_requests`-Tabelle plus separate `sessions`-Tabelle) kommt der heutigen DB-Realität für Sessions+Session-Requests am nächsten — bedeutet aber, dass für Pending-Write-Requests entweder eine vierte Storage hinzugefügt würde (3 → 4) oder dass der JSONL-Eventlog ebenfalls in SQLite migriert würde (architektonisch sauberer). Die Entscheidung ist Concept-Chat-Sache.

---

### 3.6 Live-DB-Verifikation

Dieser Abschnitt enthält die rohen Resultate der Live-Inspektion der drei produktiven SQLite-Files am 2026-04-30 gegen `master` HEAD post-`v1.53.0`. Operator hat die Queries auf der Workstation ausgeführt; Claude integriert die Outputs ohne weitere Interpretation über das hier dokumentierte Faktum hinaus.

**Methode:** Drei Python-Skripte über `D:\Lab\Gepetto\venv\Scripts\python.exe`, jeweils per here-string in temporäres `C:\Temp\q*.py` geschrieben, ausgeführt, gelöscht. SQLite read-only via `sqlite3.connect()`. Keine Mutation.

#### 3.6.1 `governance.db.clients` — Live-Stand pro Slot

| Slot | display_name | client_type | policy_role | visible_in_ui | active_profile_id | read_auto_approve | write_auto_approve | ollama_authorized | worker_authorized | governance_authorized | registry_authorized | max_lines | max_bytes | allow_full_file |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `external_1` | Claude | external | external | 1 | NULL | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `external_2` | ChatGPT | external | external | 1 | NULL | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 |
| `external_3` | NULL | external | NULL | 0 | NULL | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `internal_0` | Gepetto_UI | internal | admin | 0 | NULL | 1 | 0 | 0 | 1 | 1 | 1 | 0 | 0 | 1 |
| `internal_1` | NULL | internal | NULL | 1 | NULL | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `internal_2` | Spark | internal | local_remote | 1 | NULL | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| `internal_3` | NULL | internal | NULL | 0 | NULL | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Fakten daraus:
- 4 von 7 Slots besetzt (`display_name IS NOT NULL`): `external_1`, `external_2`, `internal_0`, `internal_2`.
- 3 reservierte Slots (`external_3`, `internal_1`, `internal_3`) haben `display_name=NULL`, `policy_role=NULL`.
- `active_profile_id` ist 7× NULL.
- `governance_authorized=1` nur für `internal_0`.
- `registry_authorized=1` nur für `internal_0`.
- `worker_authorized=1` für `internal_0` und `internal_2`.
- `ollama_authorized=0` für alle 7 Slots.
- `read_auto_approve=1` für `external_1`, `internal_0`, `internal_2`.
- `write_auto_approve=1` nur für `external_1`.
- `max_lines=0` und `max_bytes=0` für alle Slots (per Schema-Default: 0 bedeutet „unlimited“ im `ClientLimits`-Konsumpfad).
- `allow_full_file=1` für alle besetzten Slots; 0 für alle reservierten.

#### 3.6.2 `registry.db.runtime_instances` — Distribution und NULL-Counts

**Row-Verteilung nach `client_id` und `runtime`:**

| client_id | runtime | n |
|---|---|---|
| `internal_2` | ollama | 6 |
| `internal_2` | tensorrt | 6 |
| `internal_2` | vllm | 10 |

**Total: 22 Rows.** Alle Rows haben `client_id='internal_2'`. Keine Rows mit `client_id='internal_1'` (ProArt) oder anderem.

**NULL-Counts pro Spalte:**

| Spalte | NULL count | gepflegt count | Bemerkung |
|---|---|---|---|
| `context_max_technical` | 6/22 | 16/22 | NULL-Cluster matcht 6 Ollama-Rows |
| `context_ui_max` | 6/22 | 16/22 | analog |
| `kv_cache_budget_max_technical` | 6/22 | 16/22 | analog |
| `kv_cache_budget_ui_max` | 6/22 | 16/22 | analog |
| `kv_cache_dtype` | 12/22 | 10/22 | 6 Ollama + 6 weitere Rows |
| `kv_cache_dtype_allowed` | 6/22 | 16/22 | analog Ollama |
| `worker_status` | 16/22 | 6/22 | gepflegte Rows entsprechen den Worker-capable Profiles |
| `worker_context_limit` | 16/22 | 6/22 | analog |
| `default_max_tokens` | 16/22 | 6/22 | analog |
| `default_temperature` | 16/22 | 6/22 | analog |
| `fc_parser` | 22/22 | 0/22 | Spalte vollständig leer |
| `worker_capable` | 0/22 | 22/22 | jede Row hat einen Wert (0 oder 1) |
| `runtime_status` | 0/22 | 22/22 | jede Row hat einen Wert |
| `model_display_name` | 0/22 | 22/22 | jede Row hat einen Wert |

**`runtime_status`-Verteilung:**

| runtime_status | n |
|---|---|
| `idle` | 21 |
| `loading` | 1 |

#### 3.6.3 `access.db` — Tabellen-Inventar und Live-Stand

**Tabellen vorhanden:**

| Table | n rows |
|---|---|
| `executed_requests` | 0 |
| `session_requests` | 0 |
| `sessions` | 0 |
| `workspace_config` | 1 |

Genau 4 Tabellen. Kein zusätzliches `client_settings`-Table, kein `_schema_meta`, keine weiteren Tabellen außerhalb der `_init_db`-Methoden in `sqlite_session_store.py` und `sqlite_session_request_store.py`.

**Schema-Echo aus `sqlite_master.sql` (zur Bestätigung der Schema-Rekonstruktion in §3.3):**

- `sessions`: `(client_id PK, session_id, workspace_root_revision INT, started_at, last_activity, expires_at, status CHECK IN ('active','expired','terminated'))`
- `session_requests`: `(client_id PK, requested_at, source_ip, scopes, reason, status CHECK IN ('pending','approved','denied','expired'))`
- `executed_requests`: `(request_id PK, client_id, action, executed_at, result)`
- `workspace_config`: `(key PK, value, updated_at)`

Das matcht exakt die Schema-Rekonstruktion in §3.3.

---

## 4. Legacy Files Inventory (Teil C)

### 4.1 `Gepetto/EC/file_service/config/service.yaml`

- **Lebt in:** `Gepetto/EC/file_service/config/service.yaml`
- **Zweck heute:** Boot-Config für AccessService — workspace.root, http binding, ip_client_binding, ops sub-config, sessions/confirmations timeouts, logging.
- **Schreiber heute:** `AccessService._update_workspace_root_in_config` (über `apply_workspace_root_change`) plus manueller Operator-Edit.
- **Leser heute:** `AccessService.__init__/_load_yaml/reload_config`.

**Tabelle 4.1.1 — Inhalt:**

| Block / Section / Key | Wert oder Schema | Konsumenten | Migrations-Ziel laut Concept v0.1.1 |
|---|---|---|---|
| `service.{name, version, description}` | Strings | Bootstrap-Output | bleibt |
| `workspace.root` | String, heute `D:\Lab` | `AccessService.workspace_root`, `_is_within_workspace` (Schritt 0 boundary check), Polizei für alle clients | **Phase 2 + 3:** ersetzt durch `clients.workspace_root` per-Client. `service.yaml.workspace.root` retired in Sub 3.5. |
| `http.{enabled, host, port}` | bool/string/int | HTTP adapter bind | bleibt |
| `http.allowed_ips` | List of IPs | IP allowlist middleware | bleibt (Layer 2) |
| `http.ip_client_binding` | dict[ip → list[client_id]] | `validate_client_id_for_ip` (Layer 2) | bleibt (Layer 2 — laut Concept v0.1.1 §2.4: „Layer 2 lebt in YAML — Drift-anfällig, sollte langfristig in DB. Nicht Scope von BL-051") |
| `http.ops.enabled` | bool | gates `/ops/*` | bleibt |
| `http.ops.visible_client_ids` | List | Filter in `check_ops_visibility` (Pending visibility) | **Sub 3.2:** retired (Process Doc v1.0 deklariert als legacy authz stand-in; Sub 3.2 entfernt Helper + Field) |
| `http.ops.approve_client_ids` | List | Authz-Check in `http_endpoints_ops_workspace.set_workspace_root`, `http_endpoints_ops_sessions.{approve_session_request, deny_session_request}` (parallel zu Layer 3 governance_authorized) | **Sub 3.2:** retired (Process Doc v1.0 §1.5: Single-Source-of-Truth ist `MKStore.governance_authorized`) |
| `mcp.enabled` | bool, heute `false` | MCP adapter (separate process) | bleibt |
| `sessions.{timeout_minutes, cleanup_interval_minutes}` | int | `SessionManager`, cleanup loops | bleibt |
| `confirmations.default_timeout_minutes` | int | `ConfirmationHub` | bleibt |
| `logging.*` | various | `AuditLogger` config | bleibt |

`service.yaml.example` und `service.yaml.template` dienen als Vorlagen für neue Installationen; sie spiegeln den schema des aktiven `service.yaml`. Inhaltliche Pflege synchron zum aktiven File.

---

### 4.2 `Gepetto/MK/policies/zones.yaml`

- **Lebt in:** `Gepetto/MK/policies/zones.yaml`
- **Zweck heute:** Path-prefix-basierte Zone-Definitionen für `PolicyEngine`. 11 Zonen (workspace_status, workspace_logs, workspace_specs, spark_router_code, spark_ui, gepetto_ui, access_service_config/data/code, default), je mit `policies.{external,local_remote,admin}.{read,write,append}` als 3-Werte-Spec (allow|deny|require_confirmation).
- **Schreiber heute:** manuell durch Operator (Code-Pflege).
- **Leser heute:** `AccessService._load_yaml('zones.yaml', from_policies=True)` → `PolicyEngine(zones, mk_store, workspace_root)` → `policy_engine.evaluate` in `check_access` Schritt 3.

**Tabelle 4.2.1 — Inhalt:**

| Block / Section / Key | Wert oder Schema | Konsumenten | Migrations-Ziel laut Concept v0.1.1 |
|---|---|---|---|
| `zones[].{name, path_prefix, description, priority, fallback_on_service_down}` | Identitäts-Felder | `PolicyEngine.evaluate` zone matching | **retired in Sub 3.5** (Pfad-Sensitivitäts-Achse aufgegeben) |
| `zones[].policies.{external,local_remote,admin}.{read,write,append}` | 3-Werte-Enum | analog | retired in Sub 3.5 |

---

### 4.3 `Gepetto/MK/policies/worker_governance.yaml`

- **Existiert nicht im aktuellen Repo.** Verifiziert via `fs-local:search_files` mit pattern `worker_governance.yaml` in `Gepetto/MK/policies/`: 0 matches.
- **Status:** retired. master.md §3 markiert: „wird in BL-046 Slice 2 Compact Phase 5 retired (Daten wandern in `runtime_instances`-Spalten)." Verifikation bestätigt: bereits geschehen. Daten leben in `runtime_instances.{worker_status, default_max_tokens, default_temperature, worker_context_limit}`.

---

### 4.4 `Gepetto/MK/policies/worker_policy.yaml`

- **Lebt in:** `Gepetto/MK/policies/worker_policy.yaml`
- **Zweck heute:** Resource-Control-Limits für Worker-Execution (max_turns, max_single_tool_result_chars, stagnation_detection thresholds, execution_bounds, tool_permissions).
- **Schreiber heute:** manuell durch Operator (Code-Pflege).
- **Leser heute:** M² governance bundle assembly (per Charter §10), liefert an S5 in `/run` payload — Verifikation in M²-Code TBD (siehe §3.5 Findings, „TBD"-Markierungen).

**Tabelle 4.4.1 — Inhalt:**

| Block / Section / Key | Wert oder Schema | Konsumenten | Migrations-Ziel laut Concept v0.1.1 |
|---|---|---|---|
| `worker_policy.safety_limits.{max_turns, max_single_tool_result_chars}` | int, int | M² governance bundle → S5 | bleibt (out of BL-051 scope) |
| `worker_policy.stagnation_detection.{max_identical_calls, max_consecutive_errors, max_empty_turns}` | int | analog | bleibt |
| `worker_policy.execution_bounds.{max_write_ops_per_task}` | int | analog | bleibt |
| `worker_policy.tool_permissions.{slot_id}.{allowed_tools, denied_tools}` | dict, lists | analog | bleibt (Slot-IDs schon migriert) |

---

### 4.5 `Gepetto/MK/policies/worker_instructions.yaml`

- **Lebt in:** `Gepetto/MK/policies/worker_instructions.yaml`
- **Zweck heute:** Approved Instruction Bundle für Worker-Bootstrap (`system_prompt`, `codebase_overview`).
- **Schreiber heute:** manuell durch Operator.
- **Leser heute:** M² lädt at-startup, liefert via `BootstrapSlots` an S5.
- **Migrations-Ziel laut Concept v0.1.1:** bleibt (out of BL-051 scope).

---

### 4.6 `Gepetto/MK/policies/clients.yaml`

- **Existiert nicht im aktuellen Repo.** Verifiziert via `fs-local:search_files`: 0 matches.
- **Status:** retired in BL-046 Slice 1 E-1 (2026-04-26). master.md §3 bestätigt: „client state lives in `Gepetto/MK/governance/data/governance.db`".

---

### 4.7 `Gepetto/config/runtime.json` und `runtime.local.json`

- **Lebt in:** `Gepetto/config/runtime.json` (committed default) + `runtime.local.json` (local override, gitignored).
- **Zweck heute:** Service-Boot-Config (Pfade, Service-Ports, Spark-Endpoint, Ollama-Endpoint, workspace_root als Optional-Override).
- **Schreiber heute:** manuell durch Operator (Setup-Skript bei Bootstrap).
- **Leser heute:** `Gepetto/config/loader.py` (zentraler Config-Loader für Start-Skripte, exportiert ENVs).

**Tabelle 4.7.1 — Inhalt (relevant für BL-051):**

| Block / Section / Key | Wert oder Schema | Konsumenten | Migrations-Ziel laut Concept v0.1.1 |
|---|---|---|---|
| `paths.*` | string paths (logs_dir, data_dir, caddy_bin, python_bin, caddyfile, ui_root) | Start-Skript ENV-Export | bleibt |
| `services.{access,router,m2,workerbee,caddy}.{host, port}` | string, int | Service-Bind und cross-service URLs (`GEPETTO_*_HOST/PORT` ENVs) | bleibt |
| `spark.{endpoint, timeout_ms, host, agent_port, health_defaults}` | various | S2 `runtimes_loader`, M² Spark-routing, Caddy upstreams | bleibt |
| `ollama.{endpoint, health_url}` | strings | Ollama-Probes | bleibt |
| `workspace_root` | string, **heute leer** | `GEPETTO_WORKSPACE_ROOT` ENV-Export → Override für `service.yaml.workspace.root` (per `AccessService.__init__` Resolver) | **bleibt** falls Operator beim Start einen globalen Default setzen will, aber: nach BL-051 ist dies kein Single-Source-of-Truth mehr (DB ist authoritativ per-Client), sondern höchstens noch Default für neue Slots oder Bootstrap-Wert. Concept-Chat entscheidet ob Field bleibt. |
| `ui.open_browser` | bool | Start-Skript browser-launch | bleibt |

---

### 4.8 `%APPDATA%\Claude\claude_desktop_config.json` (extern, außerhalb Repo)

- **Lebt in:** `%APPDATA%\Claude\claude_desktop_config.json` auf der Operator-Workstation (im Repo gibt es eine Vorlage `Gepetto/EC/file_service/config/claude_desktop_mcp.json`, die aktiv gepflegt wird und die produktive externe Datei spiegelt).
- **Zweck heute:** Config für Claude Desktop, damit es beim Start den Gepetto-MCP-Server startet. Definiert: command, args, env (insb. `ACCESS_CLIENT_ID` und `PYTHONPATH`).
- **Schreiber heute:** manueller Operator-Edit auf der Workstation.
- **Leser heute:** Claude Desktop App beim Start.

**Tabelle 4.8.1 — Inhalt (Vorlage `claude_desktop_mcp.json`):**

| Block / Section / Key | Wert oder Schema | Konsumenten | Migrations-Ziel laut Concept v0.1.1 |
|---|---|---|---|
| `mcpServers.gepetto-access.command` | `D:/Lab/Gepetto/venv/Scripts/python.exe` | Claude Desktop spawn | bleibt |
| `mcpServers.gepetto-access.args` | `["-m", "Gepetto.EC.file_service.adapters.mcp_adapter"]` | analog | bleibt |
| `mcpServers.gepetto-access.env.ACCESS_CLIENT_ID` | `claude_desktop` (Vorlage); produktiv `external_1` (per master.md §6 bestätigt: „MCP-Konfig-Drift behoben: `claude_desktop` → `external_1`") | MCP-Adapter-Process, geht als `X-Access-Client-Id` Header an S1 | **G6 (Concept v0.1.1):** Operator-Vorschlag (a) „DB ist authoritativ für Workspace-Boundary, MCP-Config nur Bootstrap". Heute interagiert dies nicht mit Workspace-Boundary; das Feld bleibt Identity-Bootstrap. Workspace-Boundary kommt heute aus `service.yaml`, nach BL-051 aus `clients.workspace_root`. MCP-Config selbst bleibt so wie sie ist. |
| `mcpServers.gepetto-access.env.PYTHONPATH` | `D:/Lab` | analog | bleibt |

**Drift-Quelle:** Wenn Operator den globalen Workspace-Root in der UI ändert (heute `service.yaml.workspace.root`), weiß die externe Claude Desktop Config nichts davon. Heute zufällig konsistent, weil beide `D:\Lab` referenzieren (MCP-Adapter implizit über cwd, S1 explizit). Nach BL-051 (per-Client `clients.workspace_root`) wird die externe MCP-Config von dieser Drift-Möglichkeit entkoppelt — die MCP-Config sagt nur noch „welcher Slot ist der aufrufer", die DB sagt „welcher Pfad ist erlaubt". G6-Resolution Option (a).

---

### 4.9 Findings Legacy-Layer (Konsolidierung Sektion 4)

**Files, die laut master.md retired sein sollten und es noch sind oder noch nicht:**

- `clients.yaml` (BL-046 Slice 1 E-1): retired und verifiziert (0 matches im Repo).
- `worker_governance.yaml` (BL-046 Slice 2 Compact Phase 5): retired und verifiziert (0 matches im Repo).

Beide laut master.md zur retire markiert, beide tatsächlich weg.

**Files, die in BL-051 retired werden (Sub 3.5):**

- `Gepetto/MK/policies/zones.yaml` (komplett retired)
- `service.yaml.http.ops.visible_client_ids` (Field retired in Sub 3.2, File bleibt)
- `service.yaml.http.ops.approve_client_ids` (Field retired in Sub 3.2, File bleibt)
- `service.yaml.workspace.root` (global, retired in Sub 3.5; per-Client-Authority übernimmt)

**Files, die bleiben aber Felder verlieren:**

- `service.yaml`: verliert `workspace.root` (Sub 3.5) und `ops.{visible_client_ids, approve_client_ids}` (Sub 3.2). Behält ip_client_binding, sessions/confirmations timeouts, logging.
- `runtime.json`: behält alle Felder; `workspace_root` möglicherweise als Bootstrap-Default-Hinweis bestehen (Concept-Chat-Entscheidung).

---

## 5. Cross-Reference (Teil D)

### 5.1 Variable Parameter — UI vs. DB vs. Legacy

| Parameter | UI-Element(e) | Heute persistiert in | Soll laut Concept v0.1.1 in | Status |
|---|---|---|---|---|
| `read_auto_approve` pro Client | governance-panel.js Read-Checkbox | `governance.db.clients.read_auto_approve` | (unverändert) | Sauber heute |
| `write_auto_approve` pro Client | governance-panel.js Write-Checkbox | `governance.db.clients.write_auto_approve` | (unverändert) | Sauber heute |
| Workspace-Root pro Client | Heute: 1 globaler Editor in governance-panel.js. Soll: per-Client-Editor | `service.yaml.workspace.root` (global) | `governance.db.clients.workspace_root` (per-Client, NEU in Phase 2) | BL-051 migriert nach DB; Spalte fehlt; UI-Editor pro Client fehlt |
| KV-Cache Budget pro Profile | runtime-launch-panel: GPU Memory Utilization Slider (vLLM) / Free GPU Memory Fraction (TRT) | UI-localStorage `gepetto.rtl.overrides.{rt}.kv_cache_budget`; Spalte `runtime_instances.kv_cache_budget_ui_max` existiert aber ohne UI-Schreiber | `runtime_instances.kv_cache_budget_ui_value` (per Concept v0.1.1 §3.2) | BL-051 fügt UI-Schreibpfad hinzu; Spalte heißt aber `_ui_max` (003), Naming-TBD |
| KV-Cache DType pro Profile (G3) | runtime-launch-panel: KV-Cache DType Dropdown vLLM | UI-localStorage `gepetto.rtl.overrides.vllm.kv_cache_dtype`; Spalte `runtime_instances.kv_cache_dtype` existiert (003) ohne UI-Schreiber | `runtime_instances.kv_cache_dtype_ui_value` (Concept v0.1.1) | BL-051 fügt UI-Schreibpfad hinzu; Spalten-Naming-TBD |
| Max Context pro Profile | runtime-launch-panel: Max Model Len (vLLM) / Max Seq Len (TRT) | UI-localStorage; `runtime_instances.context_ui_max` (003) existiert ohne UI-Schreiber | `runtime_instances.max_context_ui_value` (Concept v0.1.1) | BL-051 fügt UI-Schreibpfad hinzu; Naming-TBD |
| Worker Context pro Profile (G4) | **Kein UI-Element existiert** | `runtime_instances.worker_context_limit` (003); operator-set | `runtime_instances.worker_context_ui_value` (Concept v0.1.1, Nullable für non-Worker) | BL-051: kein UI-Element heute → Phase 2 erstellt nicht nur DB, sondern Sub 3.4 erstellt UI; Spalte heißt `worker_context_limit`, neue Spalte oder Reuse — Concept-Chat |
| Active Runtime Profile pro Client | Heute: indirekt aus `/router/api/heavy/status.active_profile_id` (S2 process-state) | S2 in-memory; `clients.active_profile_id` existiert seit 001 (kein produktiver Schreiber) | `clients.active_runtime_profile_id` (Concept v0.1.1) | BL-051: entweder neue Spalte oder Reuse `active_profile_id` (Naming-TBD) |
| Active Runtime Status pro Client | Heute: indirekt aus `/router/api/heavy/status.state` | S2 in-memory (process-state), nicht persistiert | `clients.active_runtime_status` (Concept v0.1.1) | Spalte fehlt — BL-051 fügt hinzu (Phase 2); Schreiber S2 (Sub 3.3) |
| Active Runtime Since pro Client | Heute: aus `/router/api/heavy/status.since` (S2 process-state) | S2 in-memory | `clients.active_runtime_since` (Concept v0.1.1) | Spalte fehlt — BL-051 fügt hinzu |
| Max-Tokens für Chat | runtime-launch + chat-panel chat-max-tokens Input | UI-State (nicht persistiert) | (out of BL-051 scope laut v0.1.1 §11) | bleibt session-only |
| Batch Size (TRT only) | runtime-launch-panel: Max Batch Size | UI-localStorage `gepetto.rtl.overrides.tensorrt.batch_size` | (Concept v0.1.1 erwähnt nicht; wenn analog zu KV-Cache: TBD) | TBD im Concept-Chat: ob batch_size denselben UI-stable-DB-Pfad bekommt wie kv_cache_budget |
| Profile Selection per Runtime | runtime-launch-panel Dropdown | UI-localStorage `gepetto.rtl.selected.{rt}` | (UI-State only, nicht persistiert auf Server-Seite) | session-bezogen, unkritisch |

---

### 5.2 Konflikte und Redundanzen

**K1 — Workspace-Root parallel persistiert:**
- Quelle 1: `service.yaml.workspace.root` (geschrieben von `apply_workspace_root_change._update_workspace_root_in_config`)
- Quelle 2: `os.environ['GEPETTO_WORKSPACE_ROOT']` (gesetzt am gleichen Ort, plus optional aus `runtime.json.workspace_root` beim Boot)
- Quelle 3 (extern): Claude Desktop MCP-Config implizit über cwd
- Resolution-Order in Code: ENV > YAML
- **Auflösung:** Sub 3.5 retired Quelle 1; Quelle 2 wird zu Bootstrap-Default; Quelle 3 bleibt unangetastet (G6 Option a)

**K2 — `governance_authorized` (DB Layer 3) parallel zu `approve_client_ids` (YAML):**
- Quelle 1: `governance.db.clients.governance_authorized` — gates ALL `/ops/*` per `extract_and_validate_ops_client` Layer 3
- Quelle 2: `service.yaml.http.ops.approve_client_ids` — zusätzlicher Check in `set_workspace_root`, `approve_session_request`, `deny_session_request`
- Beide werden aktuell bei den genannten Endpoints in Reihenfolge geprüft (`Layer 3` first, dann der lokale `approve_client_ids`-Check)
- Process Doc v1.0 §1.2 deklariert: Single Source of Truth muss DB sein
- **Auflösung:** Sub 3.2 entfernt den lokalen `approve_client_ids`-Check; `governance_authorized` allein bleibt

**K3 — Visibility-Filter parallel zu Trust-Flags:**
- Quelle 1: `service.yaml.http.ops.visible_client_ids` — filtert Pending-Liste (`check_ops_visibility`)
- Quelle 2: per-Client trust flags wären die saubere Quelle, sind aber nicht spezifisch für „pending visibility" konzipiert
- **Auflösung:** Sub 3.2 entfernt den Visibility-Filter komplett (alle authorisierten Caller sehen alle Pending — `governance_authorized` reicht als Gate)

**K4 — Profile-Catalog doppelt im UI:**
- Quelle 1: `heavyClient.getProfiles()` (S2-Sicht, kein governance overlay)
- Quelle 2: `m2Client.getProfiles()` (M²-unified-Sicht, mit governance overlay)
- Beide werden aktiv ins UI geladen (Befund 2.2.D)
- Process Doc v1.0 §5.2 Group B Violation
- **Auflösung:** Sub 3.4 entfernt `heavyClient.getProfiles()`-Call-Site aus UI

**K5 — Pydantic-internes Field `active_runtime` leakt in UI:**
- `HeavyStatusResponse` Pydantic-Modell exportiert `active_runtime` direkt als JSON-Field
- chat-view.js liest `lastStatus.active_runtime || lastStatus.runtime` (defensive Fallback nach 4.3.B-Drift)
- Process Doc v1.0 §5.2 Group A Violation
- **Auflösung:** Sub 3.1 (DTO-Scaffold) + Sub 3.3 (S2-Endpoints konsumieren UI-stable DTOs)

**K6 — Identity-Header parallel akzeptiert:**
- `X-Access-Client-Id` (canonical) UND `X-Client-Id` (legacy/UI) werden vom Backend tolerantly akzeptiert
- UI sendet `X-Client-Id`; MCP-Adapter sendet `X-Access-Client-Id`
- Heute kein Konflikt; tolerantes Lesen funktioniert
- Out of BL-051 scope (Concept v0.1.1 §11)

**K7 — Per-Profile vs. Per-Client Runtime-Status:**
- `runtime_instances.runtime_status` existiert seit 001 (Default 'idle'); pro Profile
- per-Client Status existiert nur in S2 in-memory, nicht in DB
- Process Doc v1.0 OD-1 RESOLVED: per-Client wird Live-Truth, per-Profile diagnostic
- **Auflösung:** BL-051 Phase 2 fügt per-Client-Status hinzu; per-Profile bleibt für Diagnose

---

### 5.3 Lücken

**Spalten, die nötig sind und fehlen:**

In `governance.db.clients`:
- `workspace_root TEXT` — fehlt (Phase 2)
- `active_runtime_profile_id TEXT` — fehlt oder Reuse von `active_profile_id` (Phase 2, Naming-TBD)
- `active_runtime_status TEXT` — fehlt (Phase 2)
- `active_runtime_since TEXT` — fehlt (Phase 2)

In `runtime_instances`:
- abhängig von Naming-Entscheidung im Concept-Chat: `kv_cache_budget_ui_value`, `kv_cache_dtype_ui_value`, `max_context_ui_value`, `worker_context_ui_value` — als neue Spalten ODER Reuse der vorhandenen `_ui_max`/`worker_context_limit`/`kv_cache_dtype`-Spalten als Single-Value-Speicher (Concept-Chat)

**UI-Elemente, die fehlen und entstehen sollen:**

- per-Client Workspace-Root-Editor (heute: 1 globaler Editor) — Sub 3.4
- per-Client Workspace-Root Change-Preview-Modal (`would_invalidate_active_session`, betroffene Sessions) — Sub 3.4
- Worker-Context-Slider (G4, fehlt komplett) — Sub 3.4
- Active-Runtime-Status-Display pro Client (heute: indirekt über S2 process-state) — Sub 3.4
- Display-Name-Rendering statt Slot-IDs (G1, heute hardcoded Map liefert 'unknown') — Sub 3.4
- Active-vs-inactive-Filter (G2, heute alle 7 Slots ungefiltert) — Sub 3.4

**Workflow-Regeln, die im Code nicht implementiert sind:**

- **Workspace-Root-Wechsel pro Client invalidiert nur Sessions dieses Clients** — heute invalidiert globaler Wechsel ALLE Sessions per `delete_all_sessions()`. Per-Client-Logik existiert nicht. (Sub 3.3 implementiert.)
- **Change-Preview vor Workspace-Root-Wechsel** — heute kein Preview-Endpoint; UI zeigt nur pauschalen Warntext. (Sub 3.3 implementiert `preview_workspace_root_change_for_client`.)
- **`check_access` Schritt 0 prüft globalen workspace.root, nicht per-Client** — heute korrekt für globales Modell. Nach BL-051 muss Schritt 0 gegen `clients.workspace_root` prüfen. (Sub 3.3.)
- **S2 schreibt `clients.active_runtime_status` auf Lifecycle-Transitionen** — heute schreibt S2 nur in-memory. (Sub 3.3, OD-6 Resolution: S2 als Single-Writer.)
- **`active_profile_id` aktiv von irgendeinem produktiven Schreiber gepflegt** — heute kein verifizierter Schreibpfad gefunden; Spalte ist quasi-unused. Sub 3.3 etabliert echten Schreibpfad.

---

### 5.4 Migrations-Liste für Phase 2

Vorschlag basierend auf 5.1+5.3, additiv only:

| Migration-Datei (Vorschlag) | Tabelle | Operation | Felder |
|---|---|---|---|
| `Gepetto/MK/governance/migrations/003_bl051_add_workspace_root.sql` | clients | ADD COLUMN | `workspace_root TEXT` (nullable) |
| `Gepetto/MK/governance/migrations/004_bl051_add_runtime_state_columns.sql` | clients | ADD COLUMN | `active_runtime_profile_id TEXT` (oder reuse `active_profile_id` — TBD), `active_runtime_status TEXT`, `active_runtime_since TEXT` |
| `Gepetto/EC/registry/migrations/007_bl051_runtime_ui_values.sql` | runtime_instances | ADD COLUMN | abhängig von Naming-Entscheidung: entweder neue Spalten `kv_cache_budget_ui_value, kv_cache_dtype_ui_value, max_context_ui_value, worker_context_ui_value`, oder Beibehalten der bestehenden `_ui_max`/`kv_cache_dtype`/`worker_context_limit` und semantische Re-Interpretation als „aktiver UI-Wert". Concept-Chat-Entscheidung. |

Reihenfolge: alle drei sind additiv und kommutativ; Phase 3 destruktive Migration `005_drop_policy_role.sql` (MK) kommt erst in Sub 3.5.

---

### 5.5 Retire-Liste für Sub 3.5

| Item | Type | Heute Konsumenten |
|---|---|---|
| `Gepetto/M2/policy/policy_engine.py` | File | `AccessService.__init__` (instantiation), `AccessService.reload_config` (re-instantiation), `AccessService.check_access` Schritt 3 (evaluate call) |
| `Gepetto/M2/policy/tests/*` | Files | pytest baseline |
| `Gepetto/MK/policies/zones.yaml` | File | `AccessService._load_yaml('zones.yaml')` → `PolicyEngine` |
| `service.yaml.workspace.root` | YAML field | `AccessService.__init__` (workspace_root resolution), `_update_workspace_root_in_config` |
| `service.yaml.http.ops.visible_client_ids` | YAML field | `check_ops_visibility` in `http_endpoints_ops_pending.{get_pending_list, approve_request, reject_request}` |
| `service.yaml.http.ops.approve_client_ids` | YAML field | `set_workspace_root`, `approve_session_request`, `deny_session_request` (parallele Authz-Checks) |
| `clients.policy_role` (Spalte) | DB column | `AccessService.check_access` (Schritt 1 unclassified_slot deny), `policy_engine.evaluate`, `http_endpoints_ops_clients` (DTO field), seed `001_all_slots.sql` (internal_0='admin') |
| `/ops/workspace/set` Endpoint | HTTP route | UI `governance-panel.js handleSetRoot` (replaced by per-Client `PUT /ops/clients/{slot_id}/workspace_root`) |

Note: `service.yaml`-Fields werden in Sub 3.2 (visible/approve_client_ids) bzw. Sub 3.5 (workspace.root) entfernt; YAML-File selbst bleibt.

---

## 6. Open Decisions touched

Pro OD aus Concept v0.1.1 §10, die durch IST-Analysis jetzt entscheidbar wird:

| OD | Frage | Neue Faktenbasis aus IST-Analysis | Entscheidbar in welcher Lifecycle-Phase |
|---|---|---|---|
| OD-1 | Per-Client `active_runtime_status` als authoritativ | RESOLVED in Process Doc v1.0; IST bestätigt: Spalten fehlen, S2 in-memory state ist heute einziger Truth-Holder | (already resolved) |
| OD-2 | Sessions/Pending Schema 1 vs. 2 Tabellen | §3.3 zeigt: Realität ist DREI Storages (sessions/SQLite, session_requests/SQLite, write-pending/JSONL+Files). Variante A (eine pending+separate sessions) kommt für Session-Side dem heutigen Stand am nächsten; für Write-Side bedeutet das entweder vierte Storage oder JSONL→SQLite-Migration | Concept-Chat (Triangle-pflichtig per v0.1.1) — IST-Analysis liefert die fehlende dritte Variante |
| OD-3 | External-Client async result delivery | (deferred, IST-Analysis bringt keine neue Faktenbasis) | (deferred) |
| OD-4 | Strict per-client profile rows | RESOLVED in Process Doc v1.0; IST bestätigt: `runtime_instances.client_id` ist NOT NULL seit Migration 005, alle Rows haben `client_id='internal_2'` | (already resolved) |
| OD-6 | Status-Writer-Ownership S2 vs. Spark Agent | IST bestätigt: heute schreibt **niemand** in DB; S2 hat in-memory state, der bei Restart verloren geht. Beide Optionen (S2 oder Agent) sind „neuer Schreibpfad", nicht „Migration eines bestehenden Schreibpfads". Dies vereinfacht die Entscheidung — keine Bestandsschutz-Argumente. | Concept-Chat (Triangle-pflichtig) — IST-Analysis macht klar, dass es heute keinen DB-Schreiber gibt, also keine Migration nötig |
| OD-7 | UI-stable DTO an jedem UI-konsumierenden Service | RESOLVED in Process Doc v1.0 (revidiert: alle drei Services M²/S1/S2 brauchen DTO-Layer) | (already resolved) |
| OD-8 | Phase 3 Sub-Reihenfolge: 3.1 DTO vor 3.2 Authz | IST bestätigt: Sub 3.2 berührt `http_endpoints_ops_*.py` Files. Sub 3.3 erweitert dieselben Files. Wenn DTO zuerst da ist, können Sub 3.2 und Sub 3.3 die DTOs konsumieren. | Concept-Chat (Triangle-pflichtig) — IST-Analysis bestätigt File-Overlap, untermauert v0.1.1-Vorschlag |
| OD-9 | G6 Option (a) DB-authoritativ vs. (c) Per-Request-Validation | IST bestätigt: heute existiert nur (b)-ähnliches Verhalten — Workspace-Root lebt parallel in `service.yaml.workspace.root` (UI-schreibbar via `/ops/workspace/set`), `os.environ['GEPETTO_WORKSPACE_ROOT']` (Bootstrap-ENV aus `runtime.json` oder Set-Root-Side-Effect), und implizit in der externen MCP-Config (`claude_desktop_config.json`, cwd-Mechanik). §5.2 K1 dokumentiert die parallelen Quellen, §3.5 referenziert sie als Konflikt. Variante (a) ist Greenfield-Erweiterung um per-Client-Boundary in DB; (c) wäre zusätzlicher Code on top von (a). | Concept-Chat (Triangle-pflichtig) |
| OD-10 | G3 KV-Cache-DType Validation Location | **Architektonisch echte Doppelquellen-Frage:** DB-Spalte `runtime_instances.kv_cache_dtype_allowed` existiert seit Migration 003 und ist laut §3.6.2 in 16/22 Rows gepflegt. UI bezieht die Werteliste aber **nicht** aus der DB, sondern live vom Spark Agent über `resolve-preview.ui_schema.constraints.kv_cache_dtype.allowed`. Beide Pfade existieren parallel; produktiv konsumiert wird der Agent-Pfad. Concept-Chat muss entscheiden: (a) DB-Spalte wird Wahrheit, Agent liefert nur was die DB sagt; (b) DB-Spalte wird retired, Agent ist Wahrheit; (c) beide bleiben mit klarer Rollenteilung. | Concept-Chat (Triangle-pflichtig) |
| OD-11 | G4 Worker-Context Nullable-Spalte vs. Join-Tabelle | IST bestätigt: `runtime_instances.worker_context_limit INTEGER` (Nullable) existiert seit Migration 003. Operator-vorschlag aus v0.1.1 (Nullable-Spalte) ist bereits Realität — die Frage reduziert sich auf: neue Spalte `worker_context_ui_value` zusätzlich oder Reuse von `worker_context_limit` | Concept-Chat (Triangle-pflichtig) |
| OD-12 | Phase 1 Output-Format | (out of scope für IST-Analysis) | (already proposed in v0.1.1) |
| OD-13 | Working-State-Tags zwischen Sub-Schritten | (out of scope für IST-Analysis) | (already proposed in v0.1.1) |
| OD-14 | Governance_Process Versions-Bump | (out of scope für IST-Analysis) | (already proposed in v0.1.1) |

Keine Empfehlungen ausgesprochen. Concept-Chat trifft die Entscheidungen.

Für die Zuordnung jedes IST-Befundes zu einem konkreten Arbeitspaket des Konzepts siehe §8.

---

## 7. Replaces

Dieses Dokument ersetzt `workspace/BL-051_Pre_Concept_Analysis.md` (v1.0, 2026-04-30).

Das ersetzte Dokument enthielt:
- Mental Model des Operators (drei Achsen vor Architektur-Vereinfachung)
- Workflow-Karte Read- und Write-Pfad heute
- Module-Map
- Erste Drei-Achsen-Analyse, die zu BL-048-Withdrawal und BL-049-Absorption geführt hat
- Erste Open-Decisions-Liste

Die Fakten daraus sind in dieses Dokument eingearbeitet, soweit sie noch zutreffen.

Überholt durch Architektur-Vereinfachung 2026-04-30: alles zum Thema Zone-Policy / PolicyEngine / zones.yaml als eigenständige Achse.

Löschung des ersetzten Dokuments erfolgt in separatem Commit nach Operator-Sichtung dieses Dokuments.

---

## 8. Cross-Reference IST → AP

This section maps every IST finding to the Work Package that addresses it (or to an explicit `OUT` reason). It is **mitlaufend** with the Concept document — every Concept iteration that re-numbers or re-scopes APs MUST update this table. It freezes at BL-051 closure.

Last updated against: **Concept v0.7** (post-ChatGPT-Pass-3, 2026-05-01).

Legend: `scope` = addressed in BL-051; `OUT` = consciously deferred (with reason); `RESOLVED` = already addressed before BL-051; `OPEN` = still under Concept discussion.

### 8.1 IST §3.5 A — Missing Spalten in `governance.db.clients`

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| `workspace_root TEXT` fehlt | per-Client Spalte mit Bootstrap-Default = aktueller globaler Root für besetzte Slots; reservierte Slots NULL | AP-1 (Migration), AP-6 (Backend-Konsumption) | scope |
| `active_runtime_profile_id` / `active_runtime_status` / `active_runtime_since` fehlen | Operator-Korrektur 2026-05-01: **NICHT** in `clients` (semantisch je-Profil, nicht je-Client). Gewandert nach `runtime_instances` (siehe §8.2). | AP-2 | scope (verschoben) |
| `active_profile_id` 7/7 NULL | bleibt unverändert (eigene Bedeutung: Operator-Binding via CLI `client set-profile`); Klärung in eigenem Catch-Up-BL | — | OUT (Catch-Up BL-05W) |

### 8.2 IST §3.5 B — Missing Spalten in `runtime_instances`

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| Naming-Drift `_ui_max` vs. `_ui_value` | RESOLVED (Q3 §2.2): neue `_ui_value`-Spalten + `_min`-Spalten **zusätzlich**; bestehende `_ui_max` bleiben als Slider-Obergrenzen | AP-2 (Migration) | scope |
| `kv_cache_budget_ui_*` UI-Schreibpfad fehlt | `PUT /router/api/profiles/{id}` etabliert | AP-7 (Endpoint), AP-8 (UI-Konsum) | scope |
| `max_context_ui_*` UI-Schreibpfad fehlt | analog | AP-7, AP-8 | scope |
| `kv_cache_dtype_ui_*` UI-Schreibpfad fehlt | analog | AP-7, AP-8 | scope |
| `worker_context_*` UI-Schreibpfad fehlt | neue Spalte `worker_context_ui_value`; bestehender `worker_context_limit` ist Cap (G4, Q6) | AP-7, AP-8 | scope |
| `kv_cache_dtype_allowed` Doppelquelle (DB + Agent) | RESOLVED (Q5): DB-Spalte bleibt authoritativ; Assessment Center Single-Writer; UI Reader+Validator | AP-2 (Code-Comment + Test) | scope |
| `runtime_status` Werteliste-Erweiterung um Lifecycle-Werte (`OFF`/`LOADING`/`RUNNING`/`ERROR`) | NEW v0.6: heutiger Setup-Status-Wertebereich bleibt erhalten + Lifecycle-Werte ergänzt; v0.7 (ChatGPT-Pass-3): Canonical-State-Mapping mit harten UPDATE-Statements (`idle→OFF`, `loading→LOADING`, NULL→OFF), Werteliste abgeschlossen, lowercase verboten; S2 Single-Writer via `RuntimeLifecycleStore` | AP-2 (Migration + Werteliste-Doc + Mapping-UPDATEs), AP-7 (Writer) | scope |
| `runtime_status_since TIMESTAMP` fehlt | NEW v0.6: begleitende Timestamp-Spalte für Lifecycle-Transitions | AP-2 (Migration), AP-7 (Writer) | scope |

### 8.3 IST §3.5 C — Live-DB-verifizierte tote/orphane Daten

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| `runtime_instances.fc_parser` 22/22 NULL | OUT — Catch-Up-Eintrag (Q10). `worker_capable` Bool ist der echte Worker-Marker, nicht `fc_parser`. Code-Comment in AP-2. | AP-2 (Comment), AP-14 (Catch-Up BL-05Z) | OUT (Catch-Up BL-05Z) |
| Sechs `runtime='ollama'`-Rows orphaned | DELETE in AP-11c (Q11) — Ollama läuft live über Spark Agent, DB-Rows nie konsumiert. v0.7 (ChatGPT-Pass-3): Reference-Check (grep auf Code/YAML/JSON nach `runtime_profile_id`-Werten + Ollama-Pattern) als Precondition vor DELETE — bei Treffer stoppt AP-11c | AP-11c | scope |
| `clients.active_profile_id` 7/7 NULL | siehe §8.1 (bleibt unverändert; Catch-Up BL-05W) | — | OUT (Catch-Up BL-05W) |

### 8.4 IST §4 — Legacy Files (Retire-Liste)

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| `service.yaml.workspace.root` (global) | retired; durch per-Client `clients.workspace_root` ersetzt | AP-11d | scope |
| `service.yaml.http.ops.approve_client_ids` | retired; `MKStore.governance_authorized` ist single source | AP-5 | scope |
| `service.yaml.http.ops.visible_client_ids` | retired; analog | AP-5 | scope |
| `Gepetto/M2/policy/policy_engine.py` (Code-Pfad) | Step-3-Aufrufe entfernt | AP-11a | scope |
| `Gepetto/M2/policy/policy_engine.py` (Datei) | DELETE | AP-11b | scope |
| `Gepetto/M2/policy/tests/test_policy_engine.py` | DELETE | AP-11b | scope |
| `Gepetto/MK/policies/zones.yaml` | DELETE | AP-11b | scope |
| `clients.policy_role` (DB-Spalte) | DROP COLUMN | AP-11c | scope |
| `Gepetto/MK/policies/worker_governance.yaml` | retired post-BL-046 Slice 2 (laut master.md §3) | — | RESOLVED |
| `claude_desktop_config.json` (G6, extern) | dokumentiert als Bootstrap-Hint, nicht autoritativ; keine Änderung am File | AP-6 (Step-0-Enforcement, das Drift ignoriert) | scope |

### 8.5 IST §5.2 — Konflikte und Redundanzen

| IST item (Konflikt-ID) | Plan-state answer | AP | Status |
|---|---|---|---|
| K1 — Workspace-Root Drei-Quellen-Konflikt (YAML+ENV+MCP) | DB-authoritativ (OD-9 Vorschlag a). Kein Safety Ceiling — Operator-Veto 2026-05-01. | AP-6, AP-11d | scope |
| K2 — Ops-Authz Doppel-Layer DB + YAML (Visible) | YAML-Layer retired | AP-5 | scope |
| K3 — Ops-Authz Doppel-Layer DB + YAML (Approve) | YAML-Layer retired | AP-5 | scope |
| K4 — Profile-Catalog UI bezieht heute sowohl `heavyClient.getProfiles()` als auch S2-Endpoint | UI-Caller auf S2-only umgebaut, `getProfiles()`-Site entfernt | AP-8 | scope |
| K5 — UI defensiver Status-Fallback `lastStatus.active_runtime \|\| lastStatus.runtime` | Fallback entfernt, einziger Pfad ist `ClientRuntimeStatusDTO` | AP-9 | scope |
| K6 — UI sendet `X-Client-Id`, MCP-Adapter sendet `X-Access-Client-Id` | tolerantes Lesen bleibt; out of BL-051 (laut v0.1.1) | — | OUT (siehe v0.1.1 §11) |
| K7 — Per-Profile vs. Per-Client Runtime-Status | per-Client wird Live-Truth, per-Profile bleibt diagnostic | AP-7 | RESOLVED (Process Doc v1.0 OD-1) |

### 8.6 IST §5.3 — Missing Workflow-Regeln

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| Per-Client Workspace-Root-Wechsel invalidiert nur Sessions dieses Clients | `apply_workspace_root_change_for_client(slot_id, new_root)` | AP-6 | scope |
| Change-Preview vor Workspace-Root-Wechsel | `preview_workspace_root_change_for_client` + `WorkspaceRootChangePreviewDTO` | AP-6 (Backend), AP-10 (UI-Modal) | scope |
| `check_access` Schritt 0 prüft per-Client statt global | Step 0 reads `client.workspace_root` from `MKStore` | AP-6 | scope |
| S2 schreibt `runtime_instances.runtime_status` (Lifecycle-Werte) | S2 Single-Writer via `RuntimeLifecycleStore` (mechanische Repository-Surface in EC Registry; Operator-Korrektur 2026-05-01: nicht mehr in `governance.db`) | AP-2 (Setup), AP-7 (Writer) | scope |
| `active_profile_id` produktiv gepflegt | bleibt unverändert in BL-051; eigener Mechanismus (CLI `client set-profile`) wird in Catch-Up geklärt | — | OUT (Catch-Up BL-05W) |

### 8.7 IST §3.3 — Sessions/Pending Storage

| IST item | Plan-state answer | AP | Status |
|---|---|---|---|
| `access.db.sessions` (SQLite) | bleibt unverändert | — | scope (no-op) |
| `access.db.session_requests` (SQLite) | bleibt unverändert; Authz-Filter raus (Sub 2.2) | AP-5 | scope |
| `pending_queue.jsonl` + `pending_payloads/` (Filesystem) | bleibt unverändert; Migration zu SQLite ist eigenes BL falls überhaupt | — | OUT (potentielles eigenes BL) |

### 8.8 IST §6 — Open Decisions Mapping

| OD | AP zur Auflösung | Status nach v0.5 |
|---|---|---|
| OD-1 | (resolved Process Doc v1.0) | RESOLVED |
| OD-2 | (out of scope; JSONL→SQLite als Catch-Up BL-05X) | OUT (Catch-Up BL-05X) |
| OD-3 | (deferred) | OUT |
| OD-4 | (resolved Process Doc v1.0) | RESOLVED |
| OD-6 | AP-7 (S2 Single-Writer via `ClientRuntimeStateStore`) | scope |
| OD-7 | (resolved Process Doc v1.0) | RESOLVED |
| OD-8 | AP-3..AP-11d (DTO-first Phase-Order, 3:0 KONVERGENT Q1) | scope |
| OD-9 | AP-6, AP-11d (DB-authoritativ Variante a; kein Safety Ceiling) | scope |
| OD-10 | RESOLVED (Q5): DB-Spalte `kv_cache_dtype_allowed` authoritativ | AP-2 |
| OD-11 | RESOLVED (Q6): neue Spalte `worker_context_ui_value`, `worker_context_limit` als Cap | AP-2 |
| OD-12 | (Pre-Phase A erledigt) | RESOLVED |
| OD-13 | scope (Working-State-Tags `bl051-pre-AP-N` zwischen jedem AP) | §2.6 |
| OD-14 | scope (Process-Doc Continuity v1.0→v2.0) | AP-12 |
| OD-Naming-A | RESOLVED (Q2): neue `active_runtime_*`-Spalten, `active_profile_id` bleibt unangetastet | AP-1 |
| OD-Naming-B | RESOLVED (Q3): neue `_ui_value`+`_min`-Spalten zusätzlich | AP-2 |
| OD-Bootstrap | RESOLVED (Q9): Pre-fill für 4 besetzte Slots + Security-Delta-Matrix als AP-1-Output | AP-1 |
| OD-fc-parser | OUT (Q10): Catch-Up BL-05Z, Code-Comment in AP-2 | — |
| OD-Ollama-Rows | scope (Q11): DELETE in AP-11c | AP-11c |

### 8.9 Vollständigkeits-Check

Diese Tabelle soll die Frage „haben wir etwas vergessen?" beantwortbar machen. Für jeden IST-Befund existiert eine Antwort: entweder ein konkretes AP, oder ein begründeter `OUT`-Status, oder `RESOLVED` (vor BL-051 erledigt), oder `OPEN` (Concept-Chat noch nicht entschieden).

Nach v0.7 enthält §8 keine OPEN-Einträge mehr. Alle IST-Befunde sind entweder scope (mit AP-Zuordnung), OUT (mit Catch-Up-BL-Referenz oder explizitem Verzicht) oder RESOLVED (vor BL-051 erledigt).

Wenn beim Persistierungs-Schritt (Concept v1.0 → `BL-051_Concept.md`) ein Befund auftaucht, der hier nicht steht — dann ist die Tabelle unvollständig und v1.5 muss sie ergänzen, bevor APPROVED.

### 8.10 Querschnittsbefunde Concept v0.4/v0.5/v0.6/v0.7

Diese Befunde stammen nicht aus IST §1–§6, sondern aus dem Triangle-Review-Zyklus zu Concept v0.4/v0.5 plus Operator-Plausibilitäts-Lauf zu v0.6 plus ChatGPT-Pass-3-Schärfungen zu v0.7. Sie sind hier zur Vollständigkeit dokumentiert, weil der Coding-Invariants-Check sie berührt.

| Querschnittsbefund | Concept-Quelle | AP | Status |
|---|---|---|---|
| Repository-Surface-Disziplin mechanisch (zwei Klassen `ClientGovernanceStore` (in MK) + `RuntimeLifecycleStore` (in EC Registry); Cross-DB-Trennung; Import-Guard-Tests) — v0.6: Umbenennung von `ClientRuntimeStateStore` und Verschiebung nach EC Registry | §2.5, §8 Triangle Pass 2 + Operator-Plausibilitäts-Lauf | AP-1 (`ClientGovernanceStore` + Import-Guard), AP-2 (`RuntimeLifecycleStore` + Cross-DB-Guard), AP-7 (S2 importiert nur `RuntimeLifecycleStore`) | scope |
| Security-Delta-Matrix als AP-1-Output (vor Workspace-Root-Pre-fill) | §3 IST-Differenz, AP-1, §8 Triangle Blocker 2 | AP-1 | scope |
| Endpoint-Idempotenz als Querschnittsregel (PUT/POST mit identischem Payload erzeugt keine Side-Effects) | §2.4, §2.5, §8 ChatGPT Detail 5.6 | AP-6, AP-7 | scope |
| Correlation-ID-Propagation in allen neuen Endpoints (`X-Correlation-Id` akzeptieren + propagieren) | §2.4, §8 ChatGPT Detail 5.7 | AP-6, AP-7 | scope |
| S2 Stale-State-Cleanup beim Start (inkonsistente `runtime_instances.runtime_status`-Werte nach Crash auf `OFF` setzen via `RuntimeLifecycleStore.mark_runtime_off`; Audit-Schema folgt mit Epoptis) | §2.5, §8 Gemini Detail | AP-7 | scope |
| Schema-Drift-Check vor Migrationen (`PRAGMA table_info` Abgleich, Migration verweigert bei Diskrepanz) | AP-1, AP-2, §8 DeepSeek R7 | AP-1, AP-2 | scope |
| Working-State-Tags `bl051-pre-AP-N` zwischen jedem AP als Rollback-Punkte | §2.6, §8 Q12 | (zwischen allen APs) | scope |
| **Lifecycle-Owner je-Profile statt je-Client** — NEW v0.6: Lifecycle-Spalten in `registry.db.runtime_instances` (`runtime_status` Werteliste-Erweiterung + `runtime_status_since`) statt in `governance.db.clients`. Begründung: zukunftsfähig für Multi-LLM-pro-Device. Single-Active-Invariante als UI-state-machine, kein Backend-Enforcement. | §2.2, §2.5, §8 Operator-Plausibilitäts-Lauf | AP-2 (Schema), AP-7 (Writer), AP-8/AP-9 (UI) | scope |
| **Coding-Invariants-Check ausgeführt** (10 Verdicts: 9× ✅, 1× ⚠️ für Inv #4 mit TA-v1.2/v1.3-Resolution) | Concept v0.6 §10 | (kein eigenes AP, durchziehend) | scope |
| **Canonical Lifecycle-State-Mapping** — NEW v0.7: harte UPDATE-Statements für `idle→OFF`/`loading→LOADING`/NULL→OFF, Werteliste abgeschlossen auf `{OFF, LOADING, RUNNING, ERROR}`, Tests erzwingen kein-lowercase | Concept v0.7 AP-2 ChatGPT-Pass-3-Block | AP-2 | scope |
| **Ollama-Delete-Precondition** — NEW v0.7: Reference-Check vor DELETE in AP-11c, bei Treffer Stop | Concept v0.7 AP-11c ChatGPT-Pass-3-Block | AP-11c | scope |
| **`ClientRuntimeStatusDTO` Feldliste schärfen** — NEW v0.7: explizite Feldliste (`client_id`, `display_name`, `active_profiles[]`); keine Governance-Felder; read-only-View | Concept v0.7 §2.5, AP-4 ChatGPT-Pass-3 | AP-4, AP-9 | scope |
| **Operator Responsibility Note** — NEW v0.7: Klartext-Block in §2.7 S3, dass Operator jeden erreichbaren Root zuweisen kann; Boundary ist per-Client-Root selbst, kein globales Maximum | Concept v0.7 §2.7 S3 ChatGPT-Pass-3 | (Dokumentation) | scope |

### 8.11 Operator-Vetos

Diese Vorschläge wurden im Triangle-Review eingebracht und vom Operator explizit verworfen. Sie sind hier dokumentiert, damit spätere Reviews oder Coding-Invariants-Checks nicht erneut darauf stossen, ohne den Veto-Kontext zu kennen.

| Veto | Quelle | Begründung | Concept-Sektion |
|---|---|---|---|
| **Workspace Safety Ceiling** (System-Config-Tabelle mit `workspace_allowed_roots`-Whitelist) | Triangle Blocker 3 (ChatGPT) | Operator-Begründung 2026-05-01: technisches Maximum würde Operator-Bewegungsfreiheit für legitime Multi-Drive-Szenarien einschränken; YAGNI-Disziplin gleich wie bei der Pfad-Sensitivitäts-Achse. | §2.7 S3, §8 Triangle Blocker 3 |
| **Re-Evaluation-Trigger für Safety Ceiling** (Hinweis auf Trigger im Concept für spätere Multi-User/Compliance-Fälle) | Triangle Pass 2 (ChatGPT-Punkt-5) | Operator-Begründung 2026-05-01: YAGNI-on-YAGNI in Solo-Operator-Konzept. Wenn Multi-User kommt, kommt komplettes Multi-User-Konzept mit eigener Schwachstellen-Analyse — nicht punktuelle Vorausschau. | §8 Triangle Pass 2 |
| **M²-Pfad-Vorschau-Hinweis** (Kommentar im Concept, dass `/ops/clients/...` später unter `/m2/ops/clients/...` migrierbar ist) | Triangle Pass 2 (DeepSeek-Punkt-2b) | Operator-Begründung 2026-05-01: Vorausschau-Kommentare zu Target-Architecture-Migration sind Spekulation, solange die Migration nicht entschieden ist. | §8 Triangle Pass 2 |
| **Backend-Enforcement der Single-Active-Invariante** (S2 verweigert zweites RUNNING-Profile pro Client) | Concept-Plausibilitäts-Lauf 2026-05-01 (Claude-Initialvorschlag) | Operator-Begründung 2026-05-01: pragmatisch, evolutionsfähig. Single-Active bleibt UI-state-machine; Lockerung später für Multi-LLM-Hardware ohne Schema-/Backend-Änderung. Pragmatisch über TA-Reinheit gestellt. | §2.5 Single-Active-Invariante |

**Querverweis:** TA §11-Klarstellung (v1.2, 2026-05-01) plus Write-Access-Klarstellung (v1.3, 2026-05-01) sind *keine Vetos*, sondern angenommene Resolutions — dokumentiert in `workspace/Target_Architecture.md` v1.3 (Document History) und in Concept v0.7 §10 Inv #4.

---

**Ende des Dokuments.**
