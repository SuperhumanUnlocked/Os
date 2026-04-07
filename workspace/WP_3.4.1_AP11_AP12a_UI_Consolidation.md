# AP-11 + AP-12a: UI Consolidation — Implementation Plan

**Version:** v3.1 (final, alle Review-Punkte integriert)  
**Date:** 2026-04-07  
**Author:** Claude  
**Review 1:** ChatGPT — ✅ AP-11 grün, AP-12a grün mit Schutzplanken  
**Review 2:** Gemini — ✅ GO, Reihenfolge AP-12a→AP-11 empfohlen  
**Decisions:** Mirko (final)  
**Phase:** WP 3.4.1 — Unified Runtime Management  
**Branch:** `feature/unified-runtime-agent` (Main repo)  
**Prerequisite:** AP-9 + AP-10 complete (1029 tests)

---

## 1. Ziel

Die UI hat aktuell zwei getrennte Chat-Pfade (OllamaView direkt zu S2, HeavyView über M²) und einen Segment-Switch. Ollama fehlt im RuntimeLauncher.

**AP-12a + AP-11 konsolidieren:**
- RuntimeLauncher als einzige Stelle für Runtime- und Modellauswahl (inkl. Ollama)
- Ein einziger ChatView über M² `/execute` mit voller Conversation History
- Chat = reines Chat-Window ohne Model-Selector

**Reihenfolge (Gemini-Empfehlung):** AP-12a zuerst (Backend + Launcher), dann AP-11 (ChatView). So liefert der RuntimeLauncher bereits saubere Signale wenn der ChatView umgebaut wird.

---

## 2. Triangle Review Entscheidungen

| # | Frage | Entscheidung | Quelle |
|---|-------|-------------|--------|
| Q-1 | Storage | **Clean Start** — alte Messages sind Single-Turn-Artefakte | Gemini |
| Q-2 | DOM-IDs `heavy-*`→`chat-*` | **Ja** — nach grep-Prüfung | Beide |
| Q-3 | M² `messages` Change | **Ja** — ~13 LOC, Voraussetzung für Chat | Beide |
| Q-4 | Exclusive Runtime | **Nur UI-Enforcement** — kein S0-Change | ChatGPT |
| Q-5 | Modellwechsel → Chat clear | **Ja** — bei jedem Wechsel | Beide |
| Q-6 | AD-3.19 formal | **Noch nicht** — erst wenn Backend-Enforcement steht | ChatGPT |
| Q-7 | Ollama Dropdown editierbar | **Ja** — on-demand-Natur | Beide |

---

## 3. Explizit NICHT in Scope (→ AP-12b)

| # | Item | Warum verschoben | Risiko wenn später |
|---|------|-----------------|-------------------|
| 1 | AD-3.19 formal in Target_Architecture.md | Erst wenn Backend-Enforcement steht | Keins — UI-Enforcement greift operativ |
| 2 | S0 `ALWAYS_ON_RUNTIMES` entfernen | Ohne echten Stop = Statuslüge | Keins — Ollama bleibt `registered` |
| 3 | Ollama Status `registered` → `idle/running` | Folge von #2 | Keins — kein Lifecycle-State in AP-12a |
| 4 | Sync-Collision Fix (`sync_ollama_instances` darf `running` nicht überschreiben) | Nur relevant wenn #3 umgesetzt | Keins — Problem existiert erst mit #3 |
| 5 | S2 Stop-Orchestration (Ollama-Start stoppt Heavy automatisch) | Zu viel Orchestration für UI-AP | Gering — UI-Enforcement verhindert parallele Starts |

---

## 4. Implementierungsplan

### AP-12a: RuntimeLauncher Ollama (operativ)

**Commit:** `feat(ui): RuntimeLauncher Ollama lifecycle`

#### Schritt 1: S2 `agent_url` via `app.state` (Gemini-Leitplanke #3)

S2 `service.py` — `agent_url` einmalig beim Startup laden:
```python
# In lifespan, nach RuntimeManager-Erstellung:
app.state.agent_url = agent_url
```

`ollama.py` Endpoints lesen via Request:
```python
def _get_agent_url(request: Request) -> str:
    url = getattr(request.app.state, "agent_url", None)
    if not url:
        raise HTTPException(status_code=503, detail="Agent URL not configured")
    return url
```

#### Schritt 2: S2 Ollama Lifecycle Endpoints

3 neue Endpoints in `EC/router/api/ollama.py`. Dünne Proxies zu Agent2:

- `POST /api/ollama/start` → Agent2 `/runtime/ollama/start`
- `POST /api/ollama/stop` → Agent2 `/runtime/ollama/stop`
- `GET /api/ollama/status` → Agent2 `/runtime/ollama/status`

**S0-Änderung: KEINE.** Ollama bleibt auf `registered`.

**Tests (4 neue):**
1. `POST /api/ollama/start` → Agent2 aufgerufen, 200
2. `POST /api/ollama/stop` → Agent2 aufgerufen, 200
3. `GET /api/ollama/status` → Status durchgereicht
4. Agent2 unreachable → 503

#### Schritt 3: Panel-API explizit machen (ChatGPT-Leitplanke #3)

Neue öffentliche Methoden in `RuntimeLaunchPanel`:
- `getActiveRuntime()` → `"ollama" | "vllm" | "tensorrt" | null`
- `getActiveModelId()` → canonical model_id oder null
- `isReady()` → boolean

ChatView koppelt nur an diese API, nicht an Panel-Interna.

#### Schritt 4: UI Client — Ollama Lifecycle

`HeavyClient` erweitern mit: `ollamaStart()`, `ollamaStop()`, `ollamaStatus()`

#### Schritt 5: RuntimeLauncher Renderer — Ollama Buttons + Dropdown

Bedingungen `!isOllama` entfernen für `buttonsSection` und `profileSection`.
Ollama-Dropdown: Immer editierbar (nicht einfrieren bei Start).

#### Schritt 6: RuntimeLauncher Panel — Ollama Handlers + Initial-State (ChatGPT-Leitplanke #4)

- Button-Handler Loop: `['vllm', 'tensorrt']` → `['vllm', 'tensorrt', 'ollama']`
- `handleStart/handleStop` Ollama-Weiche
- Initial-State `UNKNOWN` bis erster Poll (Start-Buttons disabled)

#### Schritt 7: UI-Enforcement — Exclusive Runtime

Start-Button disabled wenn andere Runtime aktiv. Kein S0-Enforcement. User muss manuell stoppen.

#### Schritt 8: Status-Polling — Ollama

`pollStatus()` erweitern: `heavyClient.ollamaStatus()` → `READY`/`OFF`.

---

### AP-11: Unified Chat View + Messages Passthrough

**Commit:** `feat(ui): unified chat view with conversation history`

#### Schritt 1: M² Backend — Messages Passthrough (in `service.py`, NICHT `execution_router.py`)

- `ExecuteRequest`: `messages: list[dict] | None = None`
- `/execute`: `req.messages` an forward-Funktionen, NICHT an S5
- `forward_to_s2()` + `forward_to_s2_ollama()`: `messages` Parameter
- `m2-client.js`: `if (options.messages) body.messages = options.messages`
- 3 Tests

#### Schritt 2: `chat-panel.js` — Rewrite

Single Storage (`gepetto.chat.unified`), Single State, Single View, Clean Start.

#### Schritt 3: `chat-ollama-view.js` — Löschen

`git rm` + Script-Tag aus `index.html` entfernen.

#### Schritt 4: `chat-heavy-view.js` → Unified ChatView

- Rename `ChatHeavyView` → `ChatView`, DOM-IDs `heavy-*` → `chat-*`
- `handleSend()`: History-Sanitization (nur `{role, content}`), UI-Truncation (50 msgs / 100k chars)
- WorkerResult: `String(response.final_answer)` als content
- Panel-API statt Panel-Interna
- Runtime-Badge im Status-Bar (IC-6)
- Ollama-Awareness via `rtPanel.getActiveRuntime()`

#### Schritt 5: `router-client.js` Cleanup

`getOllamaModels()` und `ollamaChat()` entfernen.

#### Schritt 6: CSS Cleanup

Segment-Switch Styles entfernen.

---

## 5. Dateien-Übersicht

| Datei | AP | Aktion |
|-------|----|--------|
| `EC/router/service.py` | 12a | `app.state.agent_url` |
| `EC/router/api/ollama.py` | 12a | 3 Lifecycle-Endpoints |
| `EC/router/tests/` | 12a | 4 Tests |
| `EC/ui/js/services/heavy-client.js` | 12a | 3 Ollama methods |
| `EC/ui/js/panels/runtime-launch-panel.js` | 12a | Panel-API, handlers, UNKNOWN, exclusive, polling |
| `EC/ui/js/panels/runtime-launch-renderer.js` | 12a | Buttons + Dropdown |
| `M2/service.py` | 11 | `messages` in ExecuteRequest |
| `M2/flow/execution_router.py` | 11 | `messages` in forward-Funktionen |
| `M2/tests/` | 11 | 3 Tests |
| `EC/ui/js/services/m2-client.js` | 11 | `options.messages` |
| `EC/ui/js/panels/chat-panel.js` | 11 | Rewrite |
| `EC/ui/js/panels/chat-ollama-view.js` | 11 | Löschen |
| `EC/ui/js/panels/chat-heavy-view.js` | 11 | → ChatView |
| `EC/ui/index.html` | 11 | Script-Tag |
| `EC/ui/js/services/router-client.js` | 11 | Cleanup |
| `EC/ui/css/chat.css` | 11 | Cleanup |

---

## 6. Invarianten

- Test-Baseline: 1029 + ~7 = ~1036
- AD-3.2: Alle Execution durch M² `/execute`
- AD-3.18: Agent NICHT im Inference-Pfad
- IC-6: Runtime badge im Status-Bar
- Worker-Isolation: `messages[]` NICHT an S5
- History-Sanitization: Nur `{role, content}`, keine UI-Artefakte
- S0 unverändert: `ALWAYS_ON_RUNTIMES`, Ollama `registered`
- Panel-API: ChatView nur über `getActiveRuntime()`/`getActiveModelId()`/`isReady()`
- Initial-State: Buttons disabled bis erster Poll

---

## 7. AP-12b Deferred Items

| # | Item | Beschreibung |
|---|------|-------------|
| 1 | AD-3.19 formal | Target_Architecture.md |
| 2 | S0 Exclusive Slot | `ALWAYS_ON_RUNTIMES` entfernen |
| 3 | Ollama Status | `registered` → `idle/running` |
| 4 | Sync-Collision | `sync_ollama_instances` darf `running` nicht überschreiben |
| 5 | Stop-Orchestration | Ollama-Start stoppt Heavy automatisch |
