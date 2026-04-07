# Handoff: Phase 3.4.1 — Chat 6

Du bist Claude in einem Implementierungs-Chat für Gepetto OS.

---

## Was gerade passiert ist (Chat 5)

Chat 5 hat AP-12a komplett und AP-11 teilweise implementiert:

- **AP-12a Schritte 1-3** ✅ Committed (`ef0b951`)
  - `EC/router/service.py`: `app.state.agent_url` im Lifespan
  - `EC/router/api/ollama.py`: 3 Lifecycle-Endpoints (start/stop/status als Agent2-Proxies)
  - `EC/router/tests/test_ollama_lifecycle.py`: 6 neue Tests
  - Test-Baseline: 1029 → 1035

- **AP-12a Schritte 4-8** ✅ Committed (`40cc01d`)
  - `EC/ui/js/services/heavy-client.js`: `ollamaStart()`, `ollamaStop()`, `ollamaStatus()`
  - `EC/ui/js/panels/runtime-launch-panel.js`: Panel-API (`getActiveRuntime`, `getActiveModelId`, `isReady`), Ollama in Button-Handler-Loop, `selectedProfiles.ollama`, Initial-State `UNKNOWN`, Exclusive Runtime Enforcement, Polling via `ollamaStatus()`
  - `EC/ui/js/panels/runtime-launch-renderer.js`: `!isOllama`-Guards entfernt für Buttons+Dropdown
  - **Keine Python-Tests** (UI-only, Verifikation in AP-13)

- **AP-11 Schritt 1** ✅ Committed (`5ad6567`)
  - `M2/service.py`: `ExecuteRequest.messages: list[dict] | None = None`, an `forward_to_s2` und `forward_to_s2_ollama` weitergereicht, NICHT an `forward_to_s5` (Worker-Isolation)
  - `M2/flow/execution_router.py`: `messages` Parameter in beiden forward-Funktionen, Fallback auf Single-Turn wenn None
  - `EC/ui/js/services/m2-client.js`: `options.messages` in Body
  - `M2/tests/test_messages_passthrough.py`: 3 Tests (forward_to_s2, forward_to_s2_ollama, S5 signature check)
  - Test-Baseline: 1035 → 1038

- **AP-11 Schritt 2** ⚠️ Geschrieben, NICHT committed
  - `EC/ui/js/panels/chat-panel.js`: Kompletter Rewrite — unified storage (`gepetto.chat.unified`), Clean Start, Single View, Public API (`getState()`, `addMessage()`, `clearChat()`), History-Sanitization (nur `{role, content}`)

- **AP-11 Schritte 3-6** ❌ Offen (ChatView Split + Rewrite, Löschungen, Cleanup)

**Test-Baseline:** 1038 Tests passing.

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
4. `D:\Lab\Gepetto\EC\ui\js\panels\chat-panel.js` (neu geschrieben, verifizieren)
5. `D:\Lab\Gepetto\EC\ui\js\panels\chat-heavy-view.js` (959 Zeilen — IST für Split)

---

## Arbeitspakete für diesen Chat

**Reihenfolge: AP-11 (Rest) → AP-13 → AP-14**

| AP | Title | Status | Scope |
|----|-------|--------|-------|
| **AP-11** | Unified Chat View | **Schritte 3-6 offen** | ChatView Split+Rewrite, OllamaView löschen, Cleanup |
| **AP-13** | E2E Full Stack | **Offen** | M²→S2→Ollama, M²→S5 Worker, Agent2, UI unified chat |
| **AP-14** | Docs + Merge | **Offen** | master.md, BacklogMaster, Strategic Plan, merge, tag v3.4.1.0 |

---

## AP-11 Detailplan — Verbleibende Schritte

### Schritt 2 Status: chat-panel.js auf Disk, nicht committed

Die neue `chat-panel.js` liegt auf Disk und muss verifiziert werden. Sie referenziert `ChatView` (die noch nicht existiert). Commit erst zusammen mit Schritte 3-6.

### Schritt 3: ChatView File-Split (NEU — in Chat 5 entschieden)

**Entscheidung:** `chat-heavy-view.js` (959 Zeilen) wird in 3 Dateien gesplittet, analog zum RuntimeLaunch-Muster (`Object.assign(Prototype, Mixin)`).

| Neue Datei | Verantwortung | ~Zeilen |
|------------|---------------|---------|
| `chat-view.js` | Core: Constructor, Lifecycle, Status-Polling, handleSend, Response-Dispatch, Panel-API-Kopplung, `truncateHistory()` | ~300 |
| `chat-view-renderer.js` | Pure Render: `render()`, `renderStatus()`, `renderMessages()`, `appendMessageBubble()`, System-Messages, `updateClearAllButton()` | ~250 |
| `chat-view-worker.js` | Worker-spezifisch: `handleWorkerResult()`, `appendWorkerResultBubble()`, `showWorkerLoading()`, `formatWorkerTelemetry()`, `getTerminationBadge()`, `truncateToolArgs()` | ~250 |

**Vorgehen:**
1. Split zuerst — rein mechanisch, KEINE funktionalen Änderungen, KEINE DOM-ID-Renames
2. Test: UI manuell prüfen (Seite laden, Chat öffnen — muss identisch funktionieren)
3. Dann AP-11 funktionale Änderungen pro Datei (Schritt 4)

**Assembly-Pattern** (am Ende von `chat-view.js`):
```javascript
Object.assign(ChatView.prototype, ChatViewRenderer);
Object.assign(ChatView.prototype, ChatViewWorker);
```

**index.html** Script-Tags (Reihenfolge wichtig — Mixins vor Core):
```html
<script src="js/panels/chat-view-renderer.js"></script>
<script src="js/panels/chat-view-worker.js"></script>
<script src="js/panels/chat-view.js"></script>
```

### Schritt 4: Funktionale Änderungen (nach Split)

**In `chat-view.js` (Core):**
- Klasse: `ChatHeavyView` → `ChatView`
- Constructor: `this.heavyClient` bleibt (für Heavy status), `this.m2Client` bleibt
- Panel-API: `this.panel.addHeavyMessage(...)` → `this.panel.addMessage(...)`
- Panel-API: `this.panel.getHeavyState()` → `this.panel.getState()`
- `getActiveModelId()`: Umstellen auf `rtPanel.getActiveModelId()` (Panel-API)
- `handleSend()`: Messages-Passthrough mit `truncateHistory()` + History-Sanitization
- `handleSend()`: Readiness via Panel-API: `rtPanel.isReady()` statt `this.lastStatus?.state`
- `handleChatResponse()`: `this.panel.addMessage(...)` + `String(content)`
- `handleWorkerResult()`: `String(result.final_answer)` als content (Gemini-Leitplanke)
- Status-Polling: `pollStatus()` nutzt Panel-API statt eigenes `heavyClient.getStatus()` (oder: Hybridlösung — Panel-API für Readiness, Heavy-Status für Detailinfos)
- Neue Methode: `truncateHistory()` — 50 msgs / 100k chars

**In `chat-view-renderer.js`:**
- DOM-IDs: `heavy-*` → `chat-*` (30+ Stellen, konzentriert in diesem File)
- `renderStatus()`: Ollama-Awareness via `rtPanel.getActiveRuntime()`, Runtime-Badge (IC-6)
- `render()`: `clearHeavyChat()` → `clearChat()`, Status-Bar-Titel anpassen
- `renderMessages()`: `this.panel.getState()` statt `this.panel.getHeavyState()`

**In `chat-view-worker.js`:**
- DOM-IDs: `heavy-messages` → `chat-messages`, `heavy-loading-message` → `chat-loading-message`
- Ansonsten: Rein mechanischer Rename, keine funktionalen Änderungen

### Schritt 5: Löschungen

- `git rm EC/ui/js/panels/chat-ollama-view.js`
- `git rm EC/ui/js/panels/chat-heavy-view.js` (ersetzt durch Split-Dateien)
- `index.html`: Script-Tags für beide entfernen, neue Tags für Split-Dateien einfügen

### Schritt 6: Cleanup

- `router-client.js`: `getOllamaModels()`, `ollamaChat()` entfernen
- `chat.css`: `.segment-switch`, `.segment-btn` Styles entfernen

---

## Implementation Constraints (PFLICHT)

| # | Regel | Quelle |
|---|-------|--------|
| IC-6 | Runtime badge im Status-Bar | Konzept v0.5 |
| AD-3.2 | Alle Execution durch M² `/execute` | Konzept v0.5 |
| History-Sanitization | Nur `{role, content}` in messages[], keine UI-Artefakte | ChatGPT Review |
| Worker-Isolation | `messages[]` wird NICHT an S5 weitergereicht | Gemini Review |
| Content-Typ | WorkerResult `final_answer` immer `String()` | Gemini Review |
| Panel-API | ChatView koppelt nur an `getActiveRuntime()`/`getActiveModelId()`/`isReady()` | ChatGPT Review |
| Truncation | UI-seitig 50 msgs / 100k chars als Sicherheitsnetz | ChatGPT Review |

---

## Invarianten

- **Test-Baseline Main:** 1038 Tests
- **Test-Baseline Spark:** 16 Tests (nicht anfassen)
- **Agent2 läuft** auf 192.168.50.151:8000 — nicht restarten
- **AD-3.18:** Agent NICHT im Inference-Pfad
- **AD-3.2:** Alle Execution durch M² `/execute`
- **S0 unverändert:** `ALWAYS_ON_RUNTIMES = {"ollama"}` bleibt

---

## Was NICHT tun

- **KEINE S0-Änderungen** — Ollama bleibt `registered`
- **KEINE Spark-Repo-Dateien ändern** — Agent2 ist fertig
- **KEINE AD-3.19 in Target_Architecture.md** — erst AP-12b
- **KEINE Stop-Orchestration** — keine automatische Stop-Logik
- **KEINE Dateien schreiben bevor besprochen** — Split-Plan zuerst bestätigen
- **KEIN Split und funktionale Änderungen gleichzeitig** — erst Split (mechanisch), dann Änderungen
- **KEINE WorkerResults/Tool-Logs/Think-Blocks in messages[]** — nur `{role, content}`

---

## Git-Workflow

Branch: `feature/unified-runtime-agent` (Main-Repo).
**Mirko führt Commits aus.** Claude liefert Commit-Befehle.
Pro Schritt: implementieren → Tests → Mirko entscheidet über Commit.

---

## Uncommitted Files

| File | Action | Status |
|------|--------|--------|
| `EC/ui/js/panels/chat-panel.js` | Rewrite (unified) | ⚠️ Auf Disk, nicht committed |
| `workspace/master.md` | Muss aktualisiert werden | Modified |
| `workspace/Handoff_WP3.4.1_Chat5.md` | Altes Handoff | Untracked |
| `workspace/Handoff_WP3.4.1_Chat6.md` | Dieses Handoff | Neu |
| `workspace/WP_3.4.1_AP11_AP12a_UI_Consolidation.md` | UI Plan v3.1 | Untracked |

---

## Committed in Chat 5

| Commit | Hash | Files | Tests |
|--------|------|-------|-------|
| AP-12a Backend+Tests | `ef0b951` | 3 | +6 → 1035 |
| AP-12a UI Launcher | `40cc01d` | 3 | (UI) |
| AP-11 M² Messages | `5ad6567` | 4 | +3 → 1038 |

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

## Learnings aus Chat 5

1. **Commits nur durch Mirko** — Claude liefert Befehle, Mirko entscheidet
2. **Test vor Commit** — auch für UI-only Changes die Test-Suite laufen lassen
3. **Große Dateien splitten** — 959-Zeilen-Dateien sind nicht LLM-edit-freundlich. Split-Pattern aus RuntimeLaunch bewährt sich
4. **Erst Split, dann funktionale Änderungen** — mechanischer Split ohne Risiko, dann gezielte Edits pro Datei (~250 Zeilen)
5. **pytest Scope** — `Gepetto/` statt Root (`D:\Lab`), weil `Z_Archiv` kaputte Legacy-Tests enthält
