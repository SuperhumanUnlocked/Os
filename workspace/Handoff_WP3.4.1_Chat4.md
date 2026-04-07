# Handoff: Phase 3.4.1 — Chat 4

Du bist Claude in einem Implementierungs-Chat für Gepetto OS.

---

## Was gerade passiert ist (Chat 3)

Chat 3 hat AP-9 und AP-10 geliefert:

- **AP-9** ✅ M² Routing Generalization (`0a68b22`)
  - `/execute`: `model_id` als neuer Primärpfad mit `get_instances_by_model_id()`. Heavy-Fallback (kein `model_id`) als Kompatibilitätsbrücke.
  - `/api/profiles`: Ollama Auto-Sync via Agent2 `/runtime/ollama/models` (IC-5, IC-1). `agent_url` bei Startup aus `runtime.json` `spark.endpoint` geladen in `app.state.agent_url`.
  - `forward_to_s2_ollama()`: Neue async Funktion für S2 Ollama-Chat (`/api/ollama/chat`).
  - `forward_to_s2()`: sync → async `httpx.AsyncClient` (IC-12).
  - `normalize_s2_response()`: Unified M² Response-Schema (IC-13) — `{content, model, runtime, tokens, correlation_id}`. Heavy-Extras (`context_trimmed`, `messages_dropped`) durchgereicht.
  - S2 `ollama.py`: `num_predict` Pass-through in Ollama `options` (Triangle Review Override).
  - `instance.runtime` in `service.py` für S2-Dispatch (nicht in `RoutingDecision` — Triangle Review Entscheidung).
  - 409 `model_mismatch` → 404 `model_not_found` (AP-9 Semantik).

- **AP-10** ✅ M² Tests — 17 neue Tests (`93930e5`)
  - `normalize_s2_response`: 5 Tests (Ollama, Heavy, error passthrough, defaults)
  - `forward_to_s2_ollama`: 4 Tests (payload, error, timeout, unreachable)
  - `/api/profiles` Ollama sync: 3 Tests (agent reachable, agent down, no agent_url)
  - `/execute` Ollama: 2 Tests (primary path, max_tokens pass-through)
  - `/execute` Heavy fallback: 3 Tests (no model_id, no Heavy, unknown model)

**Test-Baseline:** 1029 Tests passing (1012 + 17 neue).

---

## Kontext

Phase 3.4.1 "Unified Runtime Management" — Konzept v0.5, Triangle Review APPROVED.
Branch: `feature/unified-runtime-agent` (Main repo).

**Agent2 ist live auf Spark (192.168.50.151:8000).** Getestet und verifiziert.

---

## Bootstrap — Diese Dateien zuerst lesen

1. `D:\Lab\workspace\master.md` (immer zuerst)
2. `D:\Lab\workspace\WP_3.4.1_Unified_Runtime_Management.md` (Konzept v0.5)

**Für AP-11/AP-12 (UI):**
3. `D:\Lab\Gepetto\EC\ui\js\panels\chat-panel.js` (Segment-Switch zwischen Ollama/Heavy)
4. `D:\Lab\Gepetto\EC\ui\js\panels\chat-ollama-view.js` (wird gelöscht)
5. `D:\Lab\Gepetto\EC\ui\js\panels\chat-heavy-view.js` (wird unified ChatView)
6. `D:\Lab\Gepetto\EC\ui\js\services\m2-client.js` (M² HTTP calls)
7. `D:\Lab\Gepetto\EC\ui\js\services\router-client.js` (Ollama-Methoden entfernen)

---

## Arbeitspakete für diesen Chat

| AP | Title | Scope | Depends |
|----|-------|-------|---------|
| **AP-11** | UI: Unified Chat View | Delete segment switch + `chat-ollama-view.js`. HeavyView → unified ChatView. All chat through M². Single storage key. | AP-9 |
| **AP-12** | UI: Model Selector | Dropdown shows all runtimes from M² `/api/profiles`. Runtime badge (IC-6). Remove RouterClient Ollama methods. | AP-11 |
| **AP-13** | E2E Full Stack | M²→S2→Ollama, M²→S5 Worker, Agent2 start/stop, UI unified chat. | AP-12 |
| **AP-14** | Docs + Merge | master.md, BacklogMaster, Strategic Plan. Merge, tag `v3.4.1.0`. | AP-13 |

---

## AP-11 Detailplan — UI: Unified Chat View

### Ziel
Die UI hat aktuell zwei getrennte Chat-Views: `chat-ollama-view.js` (direkt zu S2 Ollama) und `chat-heavy-view.js` (direkt zu S2 Heavy). Das Segment-Switch in `chat-panel.js` wechselt zwischen beiden. 

**AP-11 konsolidiert:** Ein einziger ChatView, der über M² `/execute` chattet. Kein direkter S2-Zugriff mehr aus der UI.

### Schritte

1. **`chat-panel.js` lesen** — Segment-Switch identifizieren und entfernen
2. **`chat-ollama-view.js` lesen** — Verstehen was es tut, dann **löschen** (`git rm`)
3. **`chat-heavy-view.js` lesen** — Rewrite zu unified `ChatView`:
   - Alle Chat-Nachrichten gehen über `m2Client.execute(model_id, message, max_tokens)`
   - Kein direkter `routerClient.ollamaChat()` oder `routerClient.heavyChat()` mehr
   - Single localStorage key für Chat-History
4. **`m2-client.js`** — Prüfen ob `execute()` Methode vorhanden ist, ggf. ergänzen
5. **`router-client.js`** — Ollama-Chat-Methoden markieren/entfernen (AP-12 entfernt den Rest)

### Was NICHT tun
- **KEIN Model-Selector in AP-11** — der kommt in AP-12
- **KEINE M² `/execute` Änderungen** — AP-9 ist fertig
- **Keine S2-Endpoints ändern** — die bleiben als Backend

---

## AP-12 Detailplan — UI: Model Selector

### Ziel
Dropdown in der ChatView zeigt alle verfügbaren Modelle aus M² `/api/profiles`. Jedes Modell hat ein Runtime-Badge (IC-6: "vLLM", "Ollama", etc.).

### Schritte

1. **`m2-client.js`** — `getProfiles()` Methode (ruft `GET /api/profiles`)
2. **ChatView** — Dropdown mit Modell-Liste, runtime badge, ausgewähltes Modell wird an `execute()` übergeben
3. **`router-client.js`** — Ollama-spezifische Methoden entfernen (ollamaModels, ollamaChat)
4. **Segment-Switch CSS/HTML bereinigen** falls noch Reste

---

## Implementation Constraints (PFLICHT)

| IC | Regel |
|----|-------|
| **IC-6** | Runtime badge im Model-Selector (vLLM/Ollama/TRT) |
| **AD-3.2** | Alle Execution durch M² `/execute` — UI hat keine Routing-Logik |

---

## Invarianten

- **Test-Baseline Main:** 1029 Tests passing — muss nach jedem AP gehalten werden
- **Test-Baseline Spark:** 16 Tests passing (nicht anfassen)
- **Agent2 läuft** auf 192.168.50.151:8000 — nicht restarten
- **AD-3.18:** Agent NICHT im Inference-Pfad
- **AD-3.2:** Alle Execution-Routes durch M² `/execute`
- **AD-3.8:** M² importiert keine EC Lifecycle-Services

---

## Was NICHT tun

- **KEINE Spark-Repo-Dateien ändern** — Agent2 ist fertig
- **KEINE M² oder S2 Backend-Änderungen** — AP-9/AP-10 sind committed
- **KEINE Dateien schreiben** bevor Inhalt besprochen ist
- **Pro AP: implementieren → Tests → commit → nächstes AP**

---

## Git-Workflow

Branch: `feature/unified-runtime-agent` (Main-Repo).
Pro AP: implementieren → Tests → commit → nächstes AP.
Mirko führt Git-Befehle aus oder Claude nutzt `git-local` mit `--no-verify`.

---

## Files Modified in Chat 3

| File | Action |
|------|--------|
| `M2/service.py` | agent_url Startup, Ollama Sync /api/profiles, /execute Umbau |
| `M2/flow/execution_router.py` | `normalize_s2_response()`, `forward_to_s2_ollama()`, `forward_to_s2()` async |
| `EC/router/api/ollama.py` | `num_predict` 1-Liner |
| `M2/tests/test_execution_router.py` | Fixture + Tests für AP-9 |
| `EC/workerbee/tests/integration/test_e2e.py` | Fixture + Tests für AP-9 |
| `M2/tests/test_ap10_m2_routing.py` | **NEU** — 17 Tests |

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

## Triangle Review Entscheidungen (Chat 3)

| # | Entscheidung | Ergebnis |
|---|-------------|----------|
| 1 | `runtime` nicht in `RoutingDecision` | ✅ Beide (ChatGPT + Gemini) — `instance.runtime` in `service.py` |
| 2 | `model_id` = Primärpfad, Heavy-Fallback | ✅ Beide — Kompatibilitätsbrücke klar markiert |
| 3 | `max_tokens` → `num_predict` | Divergenz: ChatGPT → Pass-through, Gemini → 1-Liner Fix. **Mirko ging mit Gemini.** |
| 4 | `agent_url` einmal bei Startup | ✅ Beide — nicht pro Request |
