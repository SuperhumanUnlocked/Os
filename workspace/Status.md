# Gepetto OS — Status Overview

**Version:** v4.45.0  
**Date:** 2026-01-30  
**Focus:** Phase 2.9.4B ✅ **COMPLETE** - RuntimeLaunch Mechanics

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
   🟢 Status: Phase 2.9.4B COMPLETE

4. **System Services (Phase 2.4+)**  
   Access Service (Filesystem), Git Service (VCS)  
   🟢 Status: Access Service Production-Ready, Git Service Spec Approved

---

## 3. Current Phase Status

### Phase 2.9.4 — RuntimeLaunch Control Plane 🔵 IN PROGRESS

**Spec:** `workspace/2.9.4 RuntimeLaunchControlPlane Konzept.md` (v1.3.0)  
**Component:** `Gepetto.System.UI`  
**Architektur-Prinzip:** Chat ist Conversation. RuntimeLaunch ist Operations.

---

### Sub-Package 2.9.4A — UI Shell ✅ COMPLETE

**Ziel:** RuntimeLaunch Tab als dritter Panel mit vollständiger UI-Struktur, aber ohne funktionale Backend-Anbindung.

**Abgeschlossen:** 2026-01-30  
**Branch:** `master`

**In Scope:**
- Neuer Tab "RuntimeLaunch" als Operations Control Plane
- 3 Runtime Cards: Ollama, vLLM, TensorRT
- Truth-based Lamps via bestehende APIs (kein fake green)
- KV Cache Mode Dropdown (sichtbar, disabled für Phase B)
- Effective Launch Block (read-only, collapsed)
- Low-Level Parameters mit Tooltips (What/Tradeoff/When)
- `runtime_specs.v0.json` als Schema-driven Config
- Bound Handler Pattern für leak-freies Tab-Switching

**Neue/Geänderte Dateien:**
- `ui/config/runtime_specs.v0.json` (NEU, ~120 Zeilen)
- `ui/js/panels/runtime-launch-panel.js` (NEU, ~350 Zeilen)
- `ui/css/styles.css` (ERWEITERT, +200 Zeilen)
- `ui/index.html` (+1 Script-Tag)
- `ui/js/main.js` (+3 Zeilen Panel Registration)

**Definition of Done:**
- [x] Tab "RuntimeLaunch" sichtbar und selektierbar
- [x] 3 Runtime Cards (Ollama, vLLM, TensorRT)
- [x] Ollama Lamp grün wenn Router läuft (truth-based)
- [x] vLLM/TRT Lamps grau (OFF) wenn nicht aktiv
- [x] Ollama zeigt Info-Box statt KV Cache Mode
- [x] vLLM/TRT zeigen KV Cache Mode Dropdown (disabled)
- [x] Effective Launch Block vorhanden (collapsed)
- [x] Tab-Switch 10x ohne Console Errors (no listener leak)
- [x] Chat + Governance funktionieren noch (null regression)

---

### Sub-Package 2.9.4B — Mechanics ✅ COMPLETE

**Ziel:** Start/Stop Buttons funktional für vLLM/TensorRT.

**Abgeschlossen:** 2026-01-30  
**Branch:** `master`

**In Scope:**
- Profile Dropdown gefiltert nach Runtime (vLLM vs TRT)
- Start Button → heavyClient.load(selectedProfile)
- Stop Button → heavyClient.stop()
- Stop ENABLED bei ERROR (Escape Hatch)
- Selected vs Active Profile Trennung
- Button State Logic nach Heavy State Machine
- 409/Network Error Handling mit Feedback Messages
- Ollama bleibt read-only (kein Start/Stop)
- KV Cache Mode sichtbar, disabled ("Phase C applies to launch parameters")

**Geänderte Dateien:**
- `ui/js/panels/runtime-launch-panel.js` (ERWEITERT, ~450 Zeilen)
- `ui/css/styles.css` (ERWEITERT, +85 Zeilen)

**Definition of Done:**
- [x] Profile Dropdown vLLM zeigt nur vLLM Profile
- [x] Profile Dropdown TRT zeigt nur TRT Profile
- [x] Active Profile Anzeige (status.profile_id)
- [x] Selected Profile State (lokaler UI State)
- [x] Start Button → heavyClient.load()
- [x] Start disabled bei STARTING/CHECKING/WARMING/READY
- [x] Stop Button → heavyClient.stop()
- [x] Stop enabled bei ERROR (Escape Hatch!)
- [x] Stop disabled nur bei OFF/STOPPED/STOPPING
- [x] 409 Handling ("Operation in progress")
- [x] Network Error Handling (Fehlermeldung)
- [x] Lamp Updates via Polling
- [x] Ollama read-only (keine Buttons)
- [x] KV Cache Mode Label (Phase C Tooltip)
- [ ] Regression Test (ChatHeavyView) - PENDING SMOKE TEST
- [ ] Tab-Switch 10x ohne Leaks - PENDING SMOKE TEST

**Decisions (6-Eyes Review):**
- Ollama stays read-only (systemd service, always-on)
- KV Cache Mode deferred to Phase C
- Profiles loaded from Heavy API (not runtime_specs.json)

---

### Parallel Track: R10 SSH-Stabilität 🟡 DEFERRED

**Status:** Deferred bis nach 2.9.4B

---

### Hotfix U10: Token-Messung Regression 🟡 OPEN

**Status:** Offen, niedrige Priorität

---

### Phase 2.9.2 — Router + UI Upgrade for Multiple Runtimes ✅ COMPLETE

**Spec:** Chat-basiert (Claude Opus 4.5, 2026-01-25)  
**Component:** `Gepetto.Services.Router`, `Gepetto.System.UI`

**Sub-Packages:**
- 2.9.2.1: Core Runtime Control Plane ✅
- 2.9.2.2: UI Layer ✅
- 2.9.2.3: Policies & Polish ⏸️ Deferred

---

### Phase 2.9.3.1 — UI Polish ✅ COMPLETE

**Abgeschlossen:** 2026-01-28

**Completed Tasks:**
- [x] S1: Windows Terminal Panes + Fallback
- [x] U1-U9: UI Polish Items

---

### Phase 2.9.1 — UI Refactoring & Governance Consolidation ✅ COMPLETE

**Tag:** `v2.9.1`

---

### Phase 2.9 — UI-Separation and Unified Launcher ✅ COMPLETE

**Tag:** `v2.9.0`

---

### Phase 2.4 — Access Service ✅ COMPLETE

**Status:** Production-Ready  
**Test Coverage:** 177/177 (100%)

---

### Phase 2.8 — Router vNext ✅ COMPLETE

**Tag:** `v2.8.0`  
**Test Coverage:** 42/42 (100%)

---

### Phase 2.5 — Git Service 🟡 DEFERRED

**Status:** Spec Approved, deferred until after 2.9.4

---

## 4. Component Status

| Component           | Version | Status             | Test Coverage |
|--------------------|---------|--------------------|---------------|
| **Router**         | v1.2.0  | 🟢 Stable | 42/42 (100%) |
| **Access Service** | v1.4.2  | 🟢 Production-Ready | 177/177 (100%) |
| **UI (Workbench)** | v0.12.0 | 🟢 2.9.4B Complete | N/A |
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

**Target:** Phase 2.9.4B oder später  
**Rationale:** Grundfunktionalität (Load/Chat/Stop) verifiziert, Feintuning für VRAM und Performance ist sekundär.

### Kritische Parameter für TensorRT-LLM

| Parameter | Wirkung | Empfehlung |
|-----------|---------|------------|
| `--max_batch_size` | KV-Cache skaliert mit Batch × SeqLen | **1-2** für interaktiv, 8-16 für Throughput |
| `--max_seq_len` | Kontextlänge, KV-Cache Multiplikator | **4096** Worker, **8192** Thinker |
| `--free_gpu_memory_fraction` | Anteil VRAM für KV-Cache | **0.15-0.20** (nicht 0.9!) |
| `--host` | Bind Address | **0.0.0.0** für Netzwerkzugriff |

### Bekannte VRAM-Werte (mit optimierten Parametern)

| Profil | Erwartet | Gemessen |
|--------|----------|----------|
| trt-qwen30b-moe-fp4 | ~41.5 GB | ~27 GB ✅ |
| trt-phi4-fp4 | ~23.6 GB | TBD |
| trt-qwen32b-fp4 | ~31.7 GB | TBD |
| trt-llama70b-fp4 | ~50.9 GB | TBD |

---

## 7. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete |
| 2.4 | Access Service (Filesystem Governance) | ✅ Complete |
| 2.6 | UI Upgrade + Access Integration | ✅ Complete |
| 2.8 | Router vNext (Platform-Independent) | ✅ Complete |
| 2.9 | UI-Separation + Unified Launcher | ✅ Complete |
| 2.9.1 | UI Refactoring & Governance | ✅ Complete |
| 2.9.2 | Multi-Runtime Support | ✅ Complete |
| 2.9.3 | UI Polish | ✅ Complete |
| **2.9.4A** | **RuntimeLaunch UI Shell** | ✅ **Complete** |
| **2.9.4B** | **RuntimeLaunch Mechanics** | ✅ **Complete** |
| 2.9.4C | KV Cache Mode + Parameters | 🟡 Planned |
| 2.9.5 | Git Service (VCS Governance) | 🟡 Deferred |
| 3 | Epoptis (Observability) | Planned |

---

## 8. Next Steps

**Phase 2.9.4B — SMOKE TEST REQUIRED:**
1. [ ] Tab-Switch 10x ohne Console Errors
2. [ ] Start vLLM Profile → Lamp wechselt zu gelb
3. [ ] Stop → Lamp wechselt zu grau
4. [ ] ChatHeavyView funktioniert noch (keine Regression)

**Phase 2.9.4C — KV Cache Mode + Parameters: 🟡 PLANNED**

**Ziel:** KV Cache Mode wirkt auf Launch-Parameter, Parameter-Inputs enabled.

**Geplanter Scope:**
- KV Cache Mode Dropdown enabled
- Parameter-Werte überschreibbar
- Effective Launch Block zeigt dynamisch berechnete Werte
- /opt/gepetto/profiles Deployment (ops step)

---

## 9. Recent Activity

**2026-01-30 — Phase 2.9.4B RuntimeLaunch Mechanics COMPLETE:**
- **Features:**
  - Profile Dropdown gefiltert nach Runtime (vLLM vs TRT)
  - Start/Stop Buttons wired zu Heavy API
  - Stop enabled bei ERROR (Escape Hatch)
  - Selected vs Active Profile Trennung
  - Button State Logic nach Heavy State Machine
  - 409/Network Error Handling mit Feedback Messages
- **Geänderte Dateien:**
  - `ui/js/panels/runtime-launch-panel.js` (v2.0.0)
  - `ui/css/styles.css` (+85 Zeilen Phase B Styles)
- **Decisions:** Ollama read-only, KV Cache Mode deferred to Phase C
- **DoD:** Implementation complete, SMOKE TEST pending

**2026-01-30 — Phase 2.9.4A RuntimeLaunch UI Shell COMPLETE:**
- **Neue Dateien:**
  - `ui/config/runtime_specs.v0.json` (Schema)
  - `ui/js/panels/runtime-launch-panel.js` (Panel)
- **Features:**
  - 3 Runtime Cards mit truth-based Lamps
  - KV Cache Mode (sichtbar, disabled)
  - Effective Launch Block (read-only)
  - Tooltips für alle Parameter
- **DoD:** Alle Checks bestätigt
- **Commit:** Phase 2.9.4A shipped to master

**2026-01-29 — WP-2.9.4 RuntimeLaunch Planning:**
- **6-Eyes Review:** ChatGPT + Claude + Mirko
- **Architektur-Shift:** Von "14 Bugs fixen" zu "sauberes Fundament bauen"
- **Konzept V1.3:** RuntimeLaunch Tab als Operations Control Plane
- **Prinzipien:**
  - Additiv: Altes UI bleibt komplett unverändert
  - Schema-driven: `runtime_specs.v0.json` als Single Source of Truth
  - Parameter-Erklärungen als Teil des Produkts
- **Phasen:** A (UI Shell) → B (Mechanics)
- **Spec:** `workspace/2.9.4 RuntimeLaunchControlPlane Konzept.md`

**2026-01-28 — Phase 2.9.3.1 UI Polish COMPLETE:**
- Alle U1-U9 Tasks abgeschlossen
- Windows Terminal Panes mit Fallback

**2026-01-26 — Phase 2.9.2.2 UI Layer COMPLETE:**
- Segment Switch, Heavy/Ollama Views
- Status Polling, Load/Stop funktional

**2026-01-26 — Phase 2.9.2.1 Core Runtime Control Plane COMPLETE:**
- 11 Profile (7 vLLM + 4 TRT)
- SSH Key Fix, VRAM Optimierung

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-01-30
