# Handoff: Phase 3.4.1 — Chat 5

Du bist Claude in einem Implementierungs-Chat für Gepetto OS.

---

## Was gerade passiert ist (Chat 4)

Chat 4 hat den Triangle Review für AP-11+AP-12a durchgeführt und AP-12a Backend teilweise implementiert:

- **Triangle Review** ✅ Plan v3.1 approved
  - ChatGPT: AP-11 grün, AP-12a grün mit 4 Schutzplanken
  - Gemini: GO, Reihenfolge AP-12a→AP-11 empfohlen
  - 7 offene Fragen entschieden (Clean Start, DOM-Rename, UI-Enforcement, etc.)

- **AP-12a Schritt 1** ✅ S2 `app.state.agent_url` (committed to file, not git)
  - `EC/router/service.py`: `app.state.agent_url = agent_url` im Lifespan

- **AP-12a Schritt 2** ✅ S2 Ollama Lifecycle Endpoints (committed to file, not git)
  - `EC/router/api/ollama.py`: `Request` Import, `_get_agent_url()` Helper, 3 Endpoints (`start`, `stop`, `status`)
  - Dünne Agent2-Proxies, kein S0-Change

- **KEIN git commit gemacht** — Dateien geschrieben aber nicht committed. Tests fehlen noch.

**Test-Baseline:** 1029 Tests passing (unverändert — keine neuen Tests in Chat 4).

---

## Kontext

Phase 3.4.1 "Unified Runtime Management" — Konzept v0.5 + UI Plan v3.1.
Branch: `feature/unified-runtime-agent` (Main repo).

**Agent2 ist live auf Spark (192.168.50.151:8000).** Getestet und verifiziert.

---

## Bootstrap — Diese Dateien zuerst lesen

1. `D:\Lab\workspace\master.md` (immer zuerst)
2. `D:\Lab\workspace\WP_3.4.1_AP11_AP12a_UI_Consolidation.md` (UI Plan v3.1 — **GOVERNING DOCUMENT**)
3. `D:\Lab\workspace\WP_3.4.1_Unified_Runtime_Management.md` (Konzept v0.5 — Hintergrund)

---

## Arbeitspakete für diesen Chat

**Reihenfolge: AP-12a (Rest) → AP-11 → AP-13 → AP-14**

| AP | Title | Status | Scope |
|----|-------|--------|-------|
| **AP-12a** | RuntimeLauncher Ollama | **Schritte 1-2 done, 3-8 offen** | Tests, Panel-API, HeavyClient, Renderer, Panel Handlers, Exclusive UI, Polling |
| **AP-11** | Unified Chat View | **Offen** | M² Messages Passthrough, ChatPanel Rewrite, OllamaView löschen, ChatView, Truncation, History-Sanitization |
| **AP-13** | E2E Full Stack | **Offen** | M²→S2→Ollama, M²→S5 Worker, Agent2, UI unified chat |
| **AP-14** | Docs + Merge | **Offen** | master.md, BacklogMaster, Strategic Plan, merge, tag v3.4.1.0 |

---

## AP-12a Detailplan — Verbleibende Schritte

### Was schon geschrieben ist (verifizieren, nicht nochmal schreiben):

- `EC/router/service.py` Zeile ~183: `app.state.agent_url = agent_url`
- `EC/router/api/ollama.py` Zeile ~187+: `_get_agent_url()`, `start_ollama()`, `stop_ollama()`, `ollama_status()`

### Schritt 3: Tests für S2 Ollama Lifecycle

4 Tests, wahrscheinlich in `EC/router/tests/test_ollama_lifecycle.py` (neue Datei):
1. `POST /api/ollama/start` → mock Agent2, verify 200
2. `POST /api/ollama/stop` → mock Agent2, verify 200
3. `GET /api/ollama/status` → mock Agent2, verify passthrough
4. Agent2 unreachable → verify 503

### Schritt 4: Panel-API in RuntimeLaunchPanel

3 neue öffentliche Methoden:
```javascript
getActiveRuntime()   // → "ollama" | "vllm" | "tensorrt" | null
getActiveModelId()   // → canonical model_id | null
isReady()            // → boolean
```

ChatView koppelt NUR an diese API.

### Schritt 5: HeavyClient Ollama-Methoden

```javascript
async ollamaStart()  // POST /api/ollama/start
async ollamaStop()   // POST /api/ollama/stop
async ollamaStatus() // GET /api/ollama/status
```

### Schritt 6: RuntimeLauncher Renderer

`runtime-launch-renderer.js`:
- `!isOllama` Bedingungen entfernen für `buttonsSection` und `profileSection`
- Ollama-Dropdown bleibt editierbar bei laufendem Daemon

### Schritt 7: RuntimeLauncher Panel

`runtime-launch-panel.js`:
- Button-Handler Loop: `['vllm', 'tensorrt']` → `['vllm', 'tensorrt', 'ollama']`
- `handleStart/handleStop` Ollama-Weiche (ollamaStart/ollamaStop statt load/stop)
- Constructor: `selectedProfiles` um `ollama: null` erweitern
- Initial-State: `UNKNOWN` statt `OFF` für alle Runtimes, Buttons disabled bis erster Poll

### Schritt 8: UI-Enforcement + Polling

- `renderButtons()`: Start disabled wenn andere Runtime aktiv (`READY`/`STARTING`/etc.)
- `pollStatus()`: `heavyClient.ollamaStatus()` hinzufügen statt `routerClient.getOllamaModels()`

---

## AP-11 Detailplan

### Schritt 1: M² Messages Passthrough

- `M2/service.py`: `messages: list[dict] | None = None` in `ExecuteRequest`
- `/execute`: `req.messages` an `forward_to_s2()` / `forward_to_s2_ollama()` weiterleiten
- **NICHT** an `forward_to_s5()` (Worker-Isolation!)
- Transport in `service.py`, NICHT in `execution_router.py` (ChatGPT-Leitplanke)
- `forward_to_s2()` + `forward_to_s2_ollama()`: `messages` Parameter
- `m2-client.js`: `if (options.messages) body.messages = options.messages`
- 3 Tests

### Schritt 2: `chat-panel.js` Rewrite

- Alles Duale entfernen (Segment-Switch, dual State/Storage/Views)
- Single Storage Key `gepetto.chat.unified`, Clean Start (keine Migration)
- Public API: `getState()`, `setModelId()`, `addMessage()`, `clearChat()`

### Schritt 3: `chat-ollama-view.js` löschen

- `git rm EC/ui/js/panels/chat-ollama-view.js`
- `index.html` Zeile 57 Script-Tag entfernen

### Schritt 4: `chat-heavy-view.js` → ChatView

- Rename `ChatHeavyView` → `ChatView`
- DOM-IDs `heavy-*` → `chat-*` (nach `grep -r "heavy-"` Prüfung!)
- **History-Sanitization:** Nur `{role, content}` in messages[], filter + map
- **UI-Truncation:** `truncateHistory()` — 50 msgs / 100k chars
- **WorkerResult:** `String(response.final_answer)` als content speichern
- **Panel-API:** `rtPanel.getActiveModelId()` statt direkte Panel-Interna
- **Ollama-Awareness:** `renderStatus()` nutzt `rtPanel.getActiveRuntime()` / `isReady()`
- **Runtime-Badge:** `getRuntimeBadge()` im Status-Bar (IC-6)

### Schritt 5+6: Cleanup

- `router-client.js`: `getOllamaModels()`, `ollamaChat()` entfernen
- `chat.css`: `.segment-switch`, `.segment-btn` entfernen

---

## Implementation Constraints (PFLICHT)

| # | Regel | Quelle |
|---|-------|--------|
| IC-6 | Runtime badge im Status-Bar | Konzept v0.5 |
| AD-3.2 | Alle Execution durch M² `/execute` | Konzept v0.5 |
| History-Sanitization | Nur `{role, content}` in messages[], keine UI-Artefakte | ChatGPT Review |
| Worker-Isolation | `messages[]` wird NICHT an S5 weitergereicht | Gemini Review |
| Content-Typ | WorkerResult `final_answer` immer `String()` | Gemini Review |
| Transport-Ort | `messages` Weiterleitung in `service.py`, nicht `execution_router.py` | ChatGPT Review |
| Panel-API | ChatView koppelt nur an `getActiveRuntime()`/`getActiveModelId()`/`isReady()` | ChatGPT Review |
| Initial-State | `UNKNOWN` bis erster Poll, Buttons disabled | ChatGPT Review |
| Truncation | UI-seitig 50 msgs / 100k chars als Sicherheitsnetz | ChatGPT Review |
| agent_url | Via `app.state` in S2, nicht nochmal `runtime.json` parsen | Gemini Review |

---

## Invarianten

- **Test-Baseline Main:** 1029 Tests — nach AP-12a ~1033, nach AP-11 ~1036
- **Test-Baseline Spark:** 16 Tests (nicht anfassen)
- **Agent2 läuft** auf 192.168.50.151:8000 — nicht restarten
- **AD-3.18:** Agent NICHT im Inference-Pfad
- **AD-3.2:** Alle Execution durch M² `/execute`
- **S0 unverändert:** `ALWAYS_ON_RUNTIMES = {"ollama"}` bleibt, kein Statuswechsel

---

## Was NICHT tun

- **KEINE S0-Änderungen** — `ALWAYS_ON_RUNTIMES` bleibt, Ollama bleibt `registered`
- **KEINE Spark-Repo-Dateien ändern** — Agent2 ist fertig
- **KEINE AD-3.19 in Target_Architecture.md** — erst wenn Backend-Enforcement steht (AP-12b)
- **KEINE Stop-Orchestration** — keine automatische Stop-Logik zwischen Runtimes
- **KEINE Dateien schreiben** bevor Inhalt besprochen ist
- **Pro AP: implementieren → Tests → commit → nächstes AP**
- **KEINE WorkerResults/Tool-Logs/Think-Blocks in messages[]** — nur {role, content}

---

## Git-Workflow

Branch: `feature/unified-runtime-agent` (Main-Repo).
Pro AP: implementieren → Tests → commit → nächstes AP.
Mirko führt Git-Befehle aus oder Claude nutzt `git-local` mit `--no-verify`.

---

## Files Modified in Chat 4

| File | Action | Status |
|------|--------|--------|
| `EC/router/service.py` | `app.state.agent_url` im Lifespan | ✅ Written, not committed |
| `EC/router/api/ollama.py` | 3 Lifecycle Endpoints + helper | ✅ Written, not committed |
| `workspace/WP_3.4.1_AP11_AP12a_UI_Consolidation.md` | UI Plan v3.1 persisted | ✅ Written |
| `workspace/master.md` | Current Ops + Chat 4 entry | ✅ Written |

---

## Architectural Decisions Active

| AD | Rule |
|----|------|
| **AD-3.2** | All execution through M² `/execute` — UI has no routing logic |
| **AD-3.8** | M² may import EC shared infra but not lifecycle services |
| **AD-3.14** | S0 `capabilities.tools` drives routing; MK is governance overlay |
| **AD-3.15** | Unified Client Approval Model |
| **AD-3.18** | Device-local Agent as S2 execution adapter, NOT in inference path |

---

## Triangle Review Entscheidungen (Chat 4)

| # | Entscheidung | Ergebnis |
|---|-------------|----------|
| Q-1 | Storage-Migration oder Clean Start | **Clean Start** — alte Messages sind Single-Turn-Artefakte (Gemini) |
| Q-2 | DOM-IDs `heavy-*` → `chat-*` | **Ja** — nach grep-Prüfung (Beide) |
| Q-3 | M² `messages` Change akzeptabel | **Ja** — ~13 LOC, Voraussetzung für Chat (Beide) |
| Q-4 | Exclusive Runtime Enforcement | **Nur UI-Enforcement** — kein S0-Change in AP-12a (ChatGPT) |
| Q-5 | Modellwechsel → Chat clear | **Ja** — bei jedem Wechsel (Beide) |
| Q-6 | AD-3.19 formal | **Noch nicht** — erst wenn Backend-Enforcement steht (ChatGPT) |
| Q-7 | Ollama Dropdown editierbar | **Ja** — on-demand-Natur (Beide) |

### ChatGPT Schutzplanken (alle in Plan v3.1 integriert)

1. `messages` Transport in `service.py`, nicht `execution_router.py`
2. UI-Truncation: 50 msgs / 100k chars als Ollama-Sicherheitsnetz
3. Panel-API explizit: `getActiveRuntime()`, `getActiveModelId()`, `isReady()`
4. Initial-State `UNKNOWN` bis erster Poll

### Gemini Hinweise (alle in Plan v3.1 integriert)

1. Reihenfolge AP-12a → AP-11 (Launcher zuerst, dann ChatView)
2. `content` bei WorkerResult immer `String(final_answer)` — kein JSON-Objekt
3. `agent_url` via `app.state`, nicht nochmal parsen

### AP-12b Deferred Items (NICHT in diesem Chat)

| # | Item |
|---|------|
| 1 | AD-3.19 formal in Target_Architecture.md |
| 2 | S0 `ALWAYS_ON_RUNTIMES` entfernen |
| 3 | Ollama Status `registered` → `idle/running` |
| 4 | Sync-Collision Fix (sync darf `running` nicht mit `registered` überschreiben) |
| 5 | S2 Stop-Orchestration (Auto-Stop zwischen Runtimes) |
