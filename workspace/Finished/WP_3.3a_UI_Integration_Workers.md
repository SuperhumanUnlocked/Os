# WP 3.3a — UI Integration for Workers: Konzept

**Version:** v0.3  
**Date:** 2026-03-20  
**Author:** Claude (Entwurf), ChatGPT (Review), Gemini (Review), Mirko (Entscheidungen)  
**Status:** APPROVED — Ready for implementation

---

## 1. Context & Ziel

Backend ist komplett: S5 (8300), M² (8200) mit `/execute` und `/api/worker/models`. Bootstrap geliefert. 3 E2E Smoke Tests bestanden.

**Was fehlt:** Die UI weiß nicht, dass Worker existieren.

**Ziel:** Benutzer kann im bestehenden Chat-Fenster eine Nachricht senden. Alle Ausführung läuft über M² `/execute`. M² entscheidet intern ob S5 (Worker) oder S2 (Chat). Die UI zeigt Worker-Capabilities als Badges und rendert WorkerResult mit voller Telemetrie.

**Leitprinzip (WP 3.1 §3.0):** Kein separater "Worker Mode". Einheitlicher Chat. Worker ist eine interne Ausführungstiefe, kein UI-Modus.

---

## 2. User Journey — Wie der Worker benutzt wird

### Szenario: "Analysiere die M2-Architektur"

```
1. RuntimeLaunch Tab
   ├── User sieht: Qwen3-8B-FP4 mit Badge "🐝 Worker"
   ├── User klickt "Start"
   └── Status → READY (🟢)

2. Chat Tab  
   ├── User tippt: "Analysiere die M2-Architektur und erkläre die Hauptkomponenten"
   ├── UI sendet an M² /execute (automatisch, immer)
   ├── M² sieht: aktives Profil = worker-capable → weiter an S5
   ├── UI zeigt: "🐝 Worker executing task... [elapsed: 5s]"
   │
   │   S5 Worker-Loop (unsichtbar für User):
   │   ├── Turn 1: LLM ruft access_tree("Gepetto/M2/") auf
   │   ├── Turn 2: LLM ruft access_read_preview("Gepetto/M2/service.py") auf
   │   ├── Turn 3: LLM ruft access_search_content("execution_router") auf
   │   ├── ...
   │   └── Turn 8: LLM sagt "Done" → finish_reason=stop
   │
   └── UI zeigt WorkerResult:
       ├── 🐝 Gepetto Worker
       ├── ▶ 💭 Thinking (4 blocks)
       ├── ▶ 🔧 Tool Calls (8)
       ├── [Analyse-Text hier]
       └── ⏱️ 32.1s · 🔧 8 calls · 8 turns · ✅ final_answer
```

### Szenario: "Hi, wie geht's?" (gleicher Worker)

```
User tippt: "Hi, wie geht's?"
├── UI sendet an M² /execute (gleicher Pfad wie oben)
├── M² → S5 (worker-capable Profil ist aktiv)
├── S5: LLM antwortet direkt, keine Tool-Calls
├── 1 Turn, finish_reason=stop
└── UI zeigt: normale Antwort (kein Tool-Call-Log, keine Worker-Telemetrie nötig)
```

### Szenario: Chat-only Profil (Ollama Qwen2.5)

```
User wechselt zu Chat-only Profil (kein 🐝 Badge)
├── User tippt: "Erkläre mir Dependency Injection"
├── UI sendet an M² /execute (immer gleicher Pfad)
├── M² sieht: chat-only Profil → weiter an S2
└── UI zeigt: normale Chat-Antwort (wie bisher)
```

**Kernprinzip:** Der User muss nichts "aktivieren". Er chattet natürlich. Das aktive Profil bestimmt den Ausführungspfad — nicht die Nachricht, nicht ein Button, nicht ein Modus-Switch. Das LLM entscheidet selbst ob es Tools benutzt oder direkt antwortet.

---

## 3. IST-Analyse

### 3.1 RuntimeLaunch Panel

- Zeigt vLLM/TRT Profile, Start/Stop, Health-Polling
- Ruft `HeavyClient.getProfiles()` → S2 Router (`/api/heavy/profiles`)
- **Kennt keine Worker-Capabilities** — alle Profile sehen gleich aus

### 3.2 ChatHeavyView

- Sendet alles via `HeavyClient.chat()` → S2 Router (`/api/heavy/chat`)
- Zeigt: User-Nachrichten, Assistant-Antworten, Think-Blocks, Telemetrie
- **Kennt `/execute` nicht**, **kennt WorkerResult nicht**

### 3.3 HeavyClient

- Spricht nur mit S2 Router (Basis-URL `/router`)
- **Hat keinen M²-Client**

### 3.4 M² APIs (vorhanden, ungenutzt von UI)

```
GET  /api/worker/models   → [{profile_key, capabilities, worker_ready, ...}]
POST /execute             → WorkerResult | S2-forward | error
GET  /health              → {status, worker_models_loaded}
```

### 3.5 Caddy-Route (vorhanden aus WP 3.3)

```
/m2/*  → 127.0.0.1:8200
```

---

## 4. Design

### 4.0 UI-Grundsatz (Triangle Review Konsens)

```
The UI is a conversation surface.
Execution is always delegated to M².

The UI does not decide:
  - execution path (Worker vs. Chat)
  - capabilities evaluation
  - orchestration logic

It only:
  - displays results
  - forwards user intent to M² /execute
  - shows Discovery badges (read-only)
```

### 4.1 Kein Worker Mode

Einheitlicher Chat, wie im Contract §3.0. Kein Toggle, kein Button, kein Modus-Switch. Das aktive Profil bestimmt alles. Der User sieht Worker-Badges und reichere Ergebnis-Anzeige — aber steuert den Pfad nicht.

### 4.2 M2Client (neu)

Neuer API-Client über Caddy (`/m2`):

```
M2Client extends GepettoApiClient
  baseUrl: /m2  (Caddy → 127.0.0.1:8200)
  
  getWorkerModels()           → GET /api/worker/models
  execute(message, profile)   → POST /execute
  getHealth()                 → GET /health
```

**`M2Client.execute()` becomes the sole primary execution path for ChatHeavyView.** `HeavyClient.chat()` is deprecated for primary execution and retained temporarily for backward compatibility / rollback only. It MUST NOT be called from any new code path.

`HeavyClient` bleibt für: `getProfiles()`, `getStatus()`, `load()`, `stop()`, `resolvePreview()` (alles S2-Lifecycle). `chat()` → **DEPRECATED.**

### 4.3 Worker Discovery & Badges im RuntimeLaunch

1. RuntimeLaunch ruft zusätzlich `M2Client.getWorkerModels()` auf
2. Profile mit `worker_ready: true` → Badge: `🐝 Worker`
3. Profile mit `capabilities: [worker]` aber `worker_ready: false` → Badge: `🐝 (S5 offline)`
4. Chat-only Profile → kein Badge

**Overlay-Ansatz:** RuntimeLaunch bleibt bei S2-Profilen für Lifecycle. M²-Capabilities als visuelles Badge darüber.

**Badge-Semantik:** `🐝 Worker` = Profil ist worker-capable UND aktuell worker-ready laut M² Discovery. Nicht "theoretisch möglich" — "jetzt routbar".

**Matching-Regel (Integrationsvertrag):**
```
profile_key (S2) == profile_key (M² Discovery)
```
Divergence is a contract violation, not a recoverable normal case. Kein Match → kein Badge, M² routet zu S2. Kein UI-Fehler, aber Log-Warnung.

**Polling-Zuständigkeiten:**
- **S2 status polling** = runtime lifecycle (STARTING/READY/ERROR)
- **M² discovery polling** = worker capability/readiness (badges)

Beide am bestehenden 2s-Takt. Kein separater Timer.

### 4.4 Unified Execution über M² (AD-3.2)

**Alle Ausführung geht durch M². Keine Ausnahmen.**

```
UI → M2Client.execute(message, profile) → Caddy /m2/execute → M²
                                                                │
                                   ┌────────────────────────────┤
                                   │                            │
                          Worker-capable?              Chat-only?
                                   │                            │
                                   ▼                            ▼
                                  S5                           S2
                                   │                            │
                                   ▼                            ▼
                            WorkerResult              Chat Response
```

Die UI enthält **null** Routing-Logik. Kein `if (isWorker)`. M² ist der strukturelle Router (AD-3.2). Die UI sendet immer an denselben Endpoint.

**Response-Rendering (nicht Routing):**

Die UI erkennt den Response-Typ beim Rendern:
```
if (response.termination)   → renderWorkerResult(response)
else                        → renderChatResponse(response)
```

Phase 3.3a uses `termination` as temporary rendering heuristic, not a formal protocol discriminator. A formal `response_type` field in M² is recommended for Phase 3.x.

### 4.5 WorkerResult-Anzeige

**Bubble-Layout:**

```
┌─────────────────────────────────────────┐
│ 🐝 Gepetto Worker              14:32:05 │
├─────────────────────────────────────────┤
│ ▶ 💭 Thinking (4 blocks)               │  ← Collapsible
│ ▶ 🔧 Tool Calls (12)                   │  ← Collapsible
├─────────────────────────────────────────┤
│ [final_answer text hier]                │
├─────────────────────────────────────────┤
│ ⏱️ 45.2s · 🔧 12 calls · 8 turns      │
│ ✅ final_answer · qwen3-8b-fp4   [Copy]│
└─────────────────────────────────────────┘
```

**Feld-Mapping:**

| WorkerResult Feld | UI-Anzeige |
|-------------------|-----------|
| `final_answer` | Haupt-Textblock. Bei `null` → "⚠️ Worker konnte die Aufgabe nicht abschließen" + termination-Typ + error-Detail |
| `termination` | Badge: ✅ `final_answer`, ⚠️ `max_turns`, 🔄 `stagnation`, ❌ `llm_error`, 🚫 `preflight_failed` |
| `total_turns` / `total_tool_calls` | Telemetrie: `🔧 12 calls · 8 turns` |
| `total_wall_clock_ms` | Telemetrie: `⏱️ 45.2s` |
| `tool_call_log` | Collapsible `<details>` — **aggressiv truncated** |
| `think_block_count` | Collapsible `<details>` |
| `error` | Roter Hinweis bei nicht-normalem termination — sowohl termination-Typ als auch error-Detail sichtbar |

**Tool-Call-Log (aggressiv truncated):**
```
Tool: access_read_preview
Args: Gepetto/M2/service.py (first 50 lines)
Result: success · 3200 chars → 3200 delivered
```
Kein JSON-Blob. Nur: Tool-Name, kurze Args-Zusammenfassung, Status + Größe.

**Worker-Progress (während Ausführung):**
```
🐝 Worker executing task...  [elapsed: 12s]
```
Pulsierender Spinner + Elapsed-Timer. Kein Turn-Progress (SSE nötig → Phase 3.x).

### 4.6 Conversation State

- Chat-Historie bleibt visuell in der UI (nicht löschen)
- WorkerResult wird als neue Assistant-Bubble unten angehängt
- **Kein Kontext wird an `/execute` übergeben** — jeder Worker-Call ist ein isolierter Task
- Mitnahme der Chat-Historie → Feature für WP 3.x

---

## 5. Arbeitspakete

| AP | Titel | Inhalt | Abhängig von | Commit |
|----|-------|--------|-------------|--------|
| **AP-0** | Feature Branch | Branch `feature/wp-3.3a-ui-workers` von `master` erstellen. Alle Änderungen auf diesem Branch. Merge nach E2E Smoke Test. | — | — |
| **AP-1** | M2Client | `m2-client.js` erstellen, Script-Tag in `index.html`, Caddy-Route verifizieren | AP-0 | `feat(ui): add M2Client` |
| **AP-2** | Discovery & Badges | RuntimeLaunch: Discovery-Polling im 2s-Takt, Badge-State-Management | AP-1 | `feat(ui): worker discovery badges` |
| **AP-3** | Badge-Rendering | RuntimeLaunch-Renderer: 🐝 Badge in Profilkarten, CSS | AP-2 | `feat(ui): render worker badges` |
| **AP-4** | Unified Execution | ChatHeavyView: `handleSend()` → `M2Client.execute()`, Response-Typ-Erkennung | AP-1 | `feat(ui): unified execution via M2` |
| **AP-5** | WorkerResult-Rendering | ChatHeavyView: Worker-Bubble, Tool-Call-Log, Termination-Badge, Telemetrie, CSS | AP-4 | `feat(ui): WorkerResult display` |
| **AP-6** | Worker Progress | ChatHeavyView: Pulsierender Spinner + Elapsed Timer während Ausführung | AP-4 | `feat(ui): worker progress indicator` |
| **AP-7** | E2E Smoke Test | Manuell auf Spark: Worker-Task, Chat-only, S5-offline, M²-offline | AP-1–6 | — |
| **AP-8** | Docs | master.md + Strategic Plan Update | AP-7 | `docs: WP 3.3a complete` |

---

## 6. Entschiedene Punkte

| # | Frage | Entscheidung | Quelle |
|---|-------|-------------|--------|
| 1 | Routing | **Alles durch M².** AD-3.2. Keine Ausnahmen. | ChatGPT VETO + Mirko |
| 2 | Discovery-Merge | **Overlay.** S2 = Lifecycle, M² = Capabilities als Badge. | Triangle |
| 3 | Caddy-Route | **`/m2/*` → 8200.** Existiert aus WP 3.3. | Mirko |
| 4 | Worker-Progress | **Spinner + Elapsed Timer.** SSE für Turn-Progress → Phase 3.x. | Mirko |
| 5 | Conversation-State | **Thread bleibt visuell. Kein Kontext an `/execute`.** Isolierter Task. | ChatGPT + Mirko |
| 6 | Worker-Aktivierung | **Automatisch.** Aktives Profil bestimmt Pfad. Kein User-Action nötig. | WP 3.1 §3.0 |

---

## 7. Betroffene Dateien

| Datei | Änderung |
|-------|---------|
| `EC/ui/js/services/m2-client.js` | **NEU** — M² API Client über Caddy `/m2` |
| `EC/ui/js/panels/chat-heavy-view.js` | **Erweitern** — `handleSend()` → M2Client, WorkerResult-Rendering, Progress-Timer |
| `EC/ui/js/panels/runtime-launch-panel.js` | **Erweitern** — Discovery-Polling, Worker-Badge-State |
| `EC/ui/js/panels/runtime-launch-renderer.js` | **Erweitern** — Badge-Rendering in Profilkarten |
| `EC/ui/index.html` | **Erweitern** — `<script>` für m2-client.js |
| `EC/ui/css/chat.css` | **Erweitern** — WorkerResult-Bubble, Progress-Timer Styles |
| `EC/ui/css/runtime-launch.css` | **Erweitern** — Worker-Badge Styles |

**No planned backend API additions required.** Existing APIs and Caddy route are sufficient. If the `termination` heuristic proves insufficient during implementation, a small `response_type` field in M² may be added as minimal backend touch.

---

## 8. Risiken

| Risiko | Impact | Mitigation |
|--------|--------|-----------|
| M² nicht erreichbar | High | Fehlermeldung. Kein stiller Fallback (AD-3.7) |
| Discovery/S2-Profile out-of-sync | Medium | profile_key als Matching-Schlüssel. Kein Match → kein Badge |
| Worker-Ausführung dauert lang | Medium | Progress-Indicator mit Elapsed Timer |
| Response-Format Worker vs. Chat | Medium | `termination` als Heuristik, `response_type` für Phase 3.x |

---

## 9. Test-Strategie

| Test | Methode | Prüft |
|------|---------|-------|
| Worker-Profil: Task senden → WorkerResult | Manuell auf Spark | Happy Path |
| Chat-only Profil → Chat Response | Manuell auf Spark | M² routet zu S2 |
| S5 offline → Badge-Update | Manuell (S5 stoppen) | Discovery aktualisiert |
| M² offline → Fehlermeldung | Manuell (M² stoppen) | Kein stiller Fallback |
| WorkerResult mit `final_answer: null` | Manuell | Error-Rendering |
| Backend-Tests grün | `pytest` | 506 Tests, keine Regression |

---

## 10. Nicht in Scope

- SSE für Worker-Turn-Fortschritt (Phase 3.x)
- Worker Write Access / Approval-UI (WP 3.3b)
- Multi-Device UI (Phase 3.x)
- Chat-Historie an Worker übergeben (WP 3.x)
- `HeavyClient.chat()` entfernen (deprecated, cleanup in dedicated pass)
- Formal `response_type` field in M² (Phase 3.x, `termination` heuristic is interim)
