# Gepetto OS — Status Overview

**Version:** v4.41.0  
**Date:** 2026-01-28  
**Focus:** Phase 2.9.3.1 🔵 **IN PROGRESS** - UI Polish

---

## 1. System Vision

Gepetto OS ist ein verteiltes KI-System aus:
- **Worker Bees** (lokale Instanzen auf Spark oder PC)
- **Queens** (Cloud-KIs: ChatGPT, Claude)
- **CORDIS** (lokale Wissensbasis mit Vertrauenslogik)
- **Gateway** (Governance, Auth, Token-Budgets, Redaction)

**Ziel:** Autonome, selbstverbessernde, lokal verankerte Intelligenzen mit kontrolliertem Zugriff auf externe Modelle.

---

## 2. Architektur — High Level

Gepetto OS besteht aus vier Schichten:

1. **Gateway (Security & Governance)**  
   HMAC Auth, Trust Levels, Token Budgets, Redaction, External LLM Routing  
   🟢 Status: Stable (v1.11.5)

2. **CORDIS (Knowledge & Memory)**  
   Strukturierte Speicher- und Vertrauenslogik, Trust Log, Evidence Gate  
   🟢 Status: Operational (v2.1.0)

3. **Local Intelligence Layer (Spark)**  
   LLM-Ausführung, Router, UI (Gepetto Workbench), direkte Browser-Interaktion  
   🔵 Status: Phase 2.9.2 IN PROGRESS (Multi-Runtime Support)

4. **System Services (Phase 2.4+)**  
   Access Service (Filesystem), Git Service (VCS)  
   🟢 Status: Access Service Production-Ready, Git Service Spec Approved

---

## 3. Current Phase Status

### Phase 2.9.2 — Router + UI Upgrade for Multiple Runtimes 🔵 IN PROGRESS

**Spec:** Chat-basiert (Claude Opus 4.5, 2026-01-25)  
**Component:** `Gepetto.Services.Router`, `Gepetto.System.UI`  
**Branch:** `feature/phase-2.9.2-multi-runtime`

**Ziel:** Router unterstützt Ollama (always-on) + Heavy Slot (vLLM oder TensorRT, exklusiv). UI bietet zwei persistente Chats mit Segment-Switch.

**Architektur-Entscheidung:** TensorRT Cold Start 86-221s erfordert asynchronen Lifecycle mit expliziten States (STARTING/CHECKING/WARMING/READY), Backoff-basiertem Health Polling und Progress-Anzeige.

**Split-Rationale (6-Eyes Review 2026-01-25):**
Komplexitätsreduktion durch Trennung nach Veränderungsachsen:
- 2.9.2.1: nur Backend (testbar mit curl)
- 2.9.2.2: nur UI (gegen stabiles Backend)
- 2.9.2.3: nur Policies/Polish (Erweiterungen)

---

### Sub-Package 2.9.2.1 — Core Runtime Control Plane ✅ COMPLETE

**Ziel:** Heavy Slot läuft stabil steuerbar via API. Kein UI nötig - testbar mit curl.

**Abgeschlossen:** 2026-01-26  
**Branch:** `feature/phase-2.9.2-multi-runtime`

**In Scope:**
- `runtimes.yaml` Loader mit Path-Expansion (%USERPROFILE%, ~)
- `SSHRunner` mit strict host key checking, safe argument quoting
- `RuntimeManager` mit State Machine + Operation Lock
- Health Polling mit konfigurierbarem Backoff
- Warmup über OpenAI-kompatiblen Endpoint
- Start/Stop via Scripts auf Spark
- API: `/api/heavy/*` (profiles, status, load, stop, chat)
- API: `/api/ollama/*` (curated models, chat - Regression)

**Definition of Done:**
- [x] `curl /api/heavy/profiles` zeigt alle 11 Profiles (7 vLLM + 4 TRT)
- [x] `curl -X POST /api/heavy/load` → 202, State wechselt bis READY
- [x] `curl /api/heavy/status` zeigt activity + health_checks
- [x] `curl -X POST /api/heavy/chat` bei READY → Response
- [x] `curl -X POST /api/heavy/chat` bei !READY → 503
- [x] `curl -X POST /api/heavy/stop` → 200 (idempotent)
- [x] Parallel Load → 409 (Operation Lock)
- [x] `/api/ollama/*` funktioniert unverändert (Regression)
- [x] vLLM Profile (qwen8b) lädt und chattet ✅
- [x] TensorRT Profile (qwen30b-moe) lädt und chattet ✅

---

### Sub-Package 2.9.2.2 — UI Layer ✅ COMPLETE

**Ziel:** Zwei persistente Chats (Ollama / Heavy) mit Segment-Switch.

**Abgeschlossen:** 2026-01-26  
**Branch:** `feature/phase-2.9.2-multi-runtime`

**Architektur-Entscheidung (6-Eyes Review):** Option B+ gewählt:
- ChatPanel bleibt ServiceHub Entry-Point (Lifecycle Owner)
- View-Logik in separate Dateien extrahiert (ChatOllamaView, ChatHeavyView)
- Kein ES-Module Umbau, kein BaseClass-Drama
- Max ~300-400 Zeilen pro Datei für Claude-Kontextfreundlichkeit

**In Scope:**
- Segment Switch (Ollama / Heavy Toggle)
- Zwei Storage Keys für Chat-History (`gepetto.chat.ollama`, `gepetto.chat.heavy`)
- ChatOllamaView (Model-Dropdown, curated)
- ChatHeavyView (Profile-Dropdown, Status, Load/Stop)
- Status Polling (2s Intervall, nur bei Heavy aktiv)
- Input Lock bei state ≠ READY
- System Messages bei State-Wechseln (ephemeral, nicht persistiert)
- HeavyClient für `/api/heavy/*` Endpoints
- RouterClient erweitert um `/api/ollama/*`
- One-time Migration von Legacy Storage Key

**Neue/Geänderte Dateien:**
- `js/services/heavy-client.js` (NEU, 85 Zeilen)
- `js/services/router-client.js` (ERWEITERT, +30 Zeilen)
- `js/panels/chat-ollama-view.js` (NEU, 295 Zeilen)
- `js/panels/chat-heavy-view.js` (NEU, 430 Zeilen)
- `js/panels/chat-panel.js` (REFACTOR, 320 Zeilen)
- `index.html` (Load-Order Update)
- `css/styles.css` (ERWEITERT, +128 Zeilen)

**Definition of Done:**
- [x] Segment Switch togglet zwischen Ollama und Heavy
- [x] Chat-History bleibt bei Toggle erhalten
- [x] Heavy: Status-Lamp + Activity aus API
- [x] Heavy: Input disabled wenn state ≠ READY
- [x] Heavy: Load/Stop/Retry Buttons funktional
- [x] Ollama: Model-Dropdown zeigt curated Models
- [x] Ollama: Chat funktioniert (Regression)
- [x] Status Polling pausiert wenn Ollama aktiv

---

### Sub-Package 2.9.2.3 — Policies & Polish ⏸️ DEFERRED

**Status:** Abgebrochen zugunsten von 2.9.3.1 (UI Polish zuerst)

**Ursprünglicher Scope (verschoben):**
- `memory_policy: ollama_pause` (VRAM-Management)
- PAUSING / RESUMING States
- `models_mode: hybrid` (curated + discovered)
- `suggestions[]` bei bekannten Fehlermustern

---

### Phase 2.9.3.1 — UI Polish 🔵 IN PROGRESS

**Ziel:** Schnelle UI-Verbesserungen ohne Backend-Änderungen. Rein kosmetisch und UX-relevant.

**Spec:** WP-2.9.3.1 (ChatGPT Review, 2026-01-28)  
**Branch:** `feature/phase-2.9.3-polish`

**Scope:**
- Startdatei: Windows Terminal Panes (mit Fallback)
- UI: Visuelle Konsistenz, fehlende Features nachrüsten
- Keine neuen APIs, keine Persistenz-Änderungen

**Completed Tasks:**
- [x] S1: Windows Terminal Panes + Fallback
- [x] U1: Favicon 404 behoben
- [x] U2: Button-Farben (.action-approve/.action-deny)
- [x] U3: Heavy → "Spark Runtimes" Naming
- [x] U4: Copy-Button für User-Messages

**Remaining Tasks:**
- [ ] U5: System Messages separat + löschbar (🟡)
- [ ] U6: Think-Block collapsible (🟡)
- [ ] U7: Model-Selector einfrieren wenn READY (🟢)
- [ ] U8: Modellwechsel → Warnung + New Chat (🟡)
- [ ] U9: Statusleuchten in Panels (🟡)

**Non-Goals (explizit verboten):**
- Keine neuen Router-Endpunkte
- Keine neuen API-Response-Felder
- Keine neuen Storage Keys oder Message-Typen
- Keine Backend-Änderungen auf Spark

---

### Phase 2.9.1 — UI Refactoring & Governance Consolidation ✅ COMPLETE

**Spec:** `workspace/2.9.1_UI_Refactoring_Governance_Consolidation.md` (v1.0.0)  
**Component:** `Gepetto.System.UI`  
**Branch:** `feature/phase-2.9.1-ui-refactoring` → merged to master  
**Tag:** `v2.9.1`

**Ziel:** Konsolidierung der Gepetto Workbench UI - Redundanz eliminieren, Kontrolle bündeln, Arbeitsverlust verhindern.

**Work Packages:** All 4 WPs COMPLETE

**Finale Architektur:**
```
Tabs: [Chat] [Governance]
Router: Single Router (kein Fallback)
Chat: localStorage Persistenz (200 msg cap)
Badge: Click → Governance Tab
```

---

### Phase 2.9 — UI-Separation and Unified Launcher ✅ COMPLETE (2026-01-24)

**Spec:** `workspace/2.9_UI-Separation_and_Unified_Launcher.md` (v0.3.0)  
**Tag:** `v2.9.0`

**Resultierende Architektur:**
```
:8080 (Caddy)
├── /access/*   → Access Service (8100)
├── /router/*   → Router Service (8000)
└── /*          → UI Static Files
```

---

### Phase 2.4 — Access Service ✅ COMPLETE

**Spec:** `workspace/WP-2.4-Access-Service.md` (v0.5.0)  
**Status:** Production-Ready  
**Test Coverage:** 177/177 (100%)

---

### Phase 2.8 — Router vNext ✅ COMPLETE

**Spec:** `workspace/2.8 Gesamtkonzept Gepetto RouterNext.md` (v1.3)  
**Tag:** `v2.8.0`  
**Test Coverage:** 42/42 (100%)

---

### Phase 2.5 — Git Service 🟡 DEFERRED

**Spec:** `workspace/WP-2.5-Git-Service.md` (v0.3.0)  
**Status:** Spec Approved, deferred until after 2.9.2

---

## 4. Component Status

| Component           | Version | Status             | Test Coverage |
|--------------------|---------|--------------------|---------------|
| **Router**         | v1.2.0  | 🔵 2.9.2 Upgrade | 42/42 (100%) |
| **Access Service** | v1.4.2  | 🟢 Production-Ready | 177/177 (100%) |
| **UI (Workbench)** | v0.9.0  | 🔵 2.9.2 Upgrade | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

**Stable Components:** Gateway (v1.11.5), CORDIS (v2.1.0), Ollama (v0.13.1)

---

## 5. Open Topics

**Deferred to Phase 3:** Token Estimation, Builder Update, Log-Rotation, Network Config

**From Tranche A:**
- zones.yaml Review (deny vs require_confirmation granularity)
- MCP Feedback Loop (access_get_pending_status tool) - nice-to-have

---

## 6. Deferred: LLM Model Optimization 🟡

**Target:** Phase 2.9.2.3 oder später  
**Rationale:** Grundfunktionalität (Load/Chat/Stop) verifiziert, Feintuning für VRAM und Performance ist sekundär.

### Kritische Parameter für TensorRT-LLM

| Parameter | Wirkung | Empfehlung |
|-----------|---------|------------|
| `--max_batch_size` | KV-Cache skaliert mit Batch × SeqLen | **1-2** für interaktiv, 8-16 für Throughput |
| `--max_seq_len` | Kontextlänge, KV-Cache Multiplikator | **4096** Worker, **8192** Thinker |
| `--free_gpu_memory_fraction` | Anteil VRAM für KV-Cache | **0.15-0.20** (nicht 0.9!) |
| `--host` | Bind Address | **0.0.0.0** für Netzwerkzugriff |

### YAML Config (TensorRT)

```yaml
kv_cache_config:
  dtype: "auto"
  free_gpu_memory_fraction: 0.15  # Muss mit CLI übereinstimmen!
cuda_graph_config:
  enable_padding: true
# disable_overlap_scheduler: true  # Nur bei Stabilitätsproblemen
```

### Rollenbasierte Profile

| Rolle | Batch | SeqLen | MemFraction | Ziel |
|-------|-------|--------|-------------|------|
| Worker Fast | 1 | 4096 | 0.15 | Low Latency |
| Thinker | 1 | 8192 | 0.20 | Mehr Kontext |
| Architect | 1 | 4096 | 0.15 | Stabilität |

### Bekannte VRAM-Werte (mit optimierten Parametern)

| Profil | Erwartet | Gemessen |
|--------|----------|----------|
| trt-qwen30b-moe-fp4 | ~41.5 GB | ~27 GB ✅ |
| trt-phi4-fp4 | ~23.6 GB | TBD |
| trt-qwen32b-fp4 | ~31.7 GB | TBD |
| trt-llama70b-fp4 | ~50.9 GB | TBD |

### Offene Optimierungen

- [ ] vLLM Scripts mit gleichen Parametern anpassen
- [ ] VRAM-Messung aller 11 Profile
- [ ] Throughput vs Latency Profile-Varianten
- [ ] Chunked Prefill für lange Kontexte testen

---

## 7. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete (Not viable alone) |
| 2.4 | Access Service (Filesystem Governance) | ✅ Complete |
| 2.6 | UI Upgrade + Access Integration | ✅ Tranche A Complete |
| 2.8 | Router vNext (Platform-Independent) | ✅ Complete |
| 2.9 | UI-Separation + Unified Launcher | ✅ Complete |
| 2.9.1 | UI Refactoring & Governance Consolidation | ✅ Complete |
| 2.9.2.1 | Core Runtime Control Plane | ✅ Complete |
| 2.9.2.2 | UI Layer (Segment Switch, Panels) | ✅ Complete |
| 2.9.2.3 | Policies & Polish | ⏸️ Deferred |
| **2.9.3.1** | **UI Polish (Start Script, UX)** | 🔵 **IN PROGRESS** |
| 2.5 | Git Service (VCS Governance) | 🟡 Deferred |
| 3 | Epoptis (Observability) | Planned |

---

## 8. Next Steps

**Phase 2.9.3.1 — UI Polish (IN PROGRESS):**

1. **Completed:** S1, U1, U2, U3, U4 ✅
2. **Next:** U5 (System Messages separat + löschbar)
3. **Remaining:** U6, U7, U8, U9

**Danach:**
- 2.9.2.3: Policies & Polish (Memory Policy, Hybrid Models)
- Backlog Review
- 2.5: Git Service

---

## 9. Recent Activity

**2026-01-28 — Phase 2.9.3.1 UI Polish IN PROGRESS:**
- **Entscheidung:** 2.9.2.3 zurückgestellt, UI Polish priorisiert
- **Branch:** `feature/phase-2.9.3-polish`
- **Completed:**
  - S1: Windows Terminal Panes mit Legacy-Fallback
  - U1: Favicon 404 behoben
  - U2: Semantische Button-Farben (.action-approve/.action-deny)
  - U3: "Heavy" → "Spark Runtimes" Naming (Segment, Status, Tooltips)
  - U4: Copy-Button für User-Messages in beiden Views
- **Remaining:** U5-U9 (System Messages, Think-Block, Selector Lock, etc.)

**2026-01-26 — Phase 2.9.2.2 UI Layer COMPLETE:**
- **Architektur:** Option B+ (ChatPanel als Orchestrator + Views)
- **Entscheidung:** Kein ES-Module Umbau, Views als globale Klassen
- **Neue Dateien:**
  - `heavy-client.js` (API Client für Heavy Endpoints)
  - `chat-ollama-view.js` (Ollama View, extrahiert)
  - `chat-heavy-view.js` (Heavy View, neu)
- **Refactored:** `chat-panel.js` (Orchestrator mit Segment State)
- **Extended:** `router-client.js` (+Ollama Endpoints), `styles.css` (+Segment Switch)
- **Features verifiziert:**
  - Segment Switch togglet korrekt
  - Chat-History persistent pro Segment
  - Heavy: Status Polling, Load/Stop, Input Lock
  - Migration von Legacy Storage Key
- **Branch:** `feature/phase-2.9.2-multi-runtime`

**2026-01-26 — SSH Key Fix & Final Verification:**
- **Root Cause gefunden:** SSH-Timeouts im Router weil `id_ed25519_gepetto` Key nicht in Spark's `~/.ssh/authorized_keys` war
- **Symptom:** Manuelle SSH-Tests funktionierten (NVIDIA ssh_config bot `nvsync.key` als Fallback), aber Router mit `IdentitiesOnly=yes` scheiterte
- **Fix:** Public Key zu authorized_keys hinzugefügt
- **Verifiziert:**
  - TRT qwen30b-moe: Load → READY → Chat ✅
  - Shutdown Handler: Router Ctrl+C → Container gestoppt ✅

**2026-01-26 — Phase 2.9.2.1 Scripts & Testing COMPLETE:**
- **Profile-Erweiterung:** 8 → 11 Profile (7 vLLM + 4 TRT)
- **vLLM Scripts korrigiert:** Modellnamen auf NVIDIA HF Handles
- **TensorRT Scripts korrigiert:** `--host 0.0.0.0`, rollenbasierte Parameter
- **VRAM-Fix:** 72 GB → 27 GB durch korrekte Parameter
- **Verifiziert:** vLLM qwen8b ✅, TensorRT qwen30b-moe ✅

**2026-01-25 — Phase 2.9.2 Planning:**
- **6-Eyes Review:** ChatGPT + Claude + Mirko
- **Split Decision:** 3 Sub-Pakete nach Veränderungsachsen

**2026-01-24 — Phase 2.9.1 COMPLETE:**
- All 4 Work Packages shipped, Tag: `v2.9.1`

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-01-26
