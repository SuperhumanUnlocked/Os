# Gepetto OS — Status Overview

**Version:** v4.39.0  
**Date:** 2026-01-26  
**Focus:** Phase 2.9.2.2 🔵 **NEXT** - UI Layer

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

**Out of Scope → 2.9.2.2:**
- UI Segment Switch
- UI Panels (Ollama, Heavy)
- Status Polling im Browser

**Out of Scope → 2.9.2.3:**
- Memory Policy (ollama_pause)
- PAUSING/RESUMING States
- models_mode: hybrid
- suggestions[] im Status
- per-profile health override
- LLM Model Optimization (siehe Deferred)

**State Machine:**
```
STOPPED → STARTING → CHECKING → WARMING → READY
                                            ↓
STOPPED ← STOPPING ←────────────────────────┘
    ↑
  ERROR ← (any failure)
```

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

### Sub-Package 2.9.2.2 — UI Layer 🔵 READY TO START

**Ziel:** Zwei persistente Chats (Ollama / Heavy) mit Segment-Switch.

**In Scope:**
- Segment Switch (Ollama / Heavy Toggle)
- Zwei Storage Keys für Chat-History
- BaseChatPanel (gemeinsame Logik)
- OllamaChatPanel (Model-Dropdown, curated)
- HeavyChatPanel (Profile-Dropdown, Status, Load/Stop)
- Status Polling (2s Intervall)
- Input Lock bei state ≠ READY
- System Messages bei State-Wechseln
- API Clients (OllamaClient, HeavyClient)

**Definition of Done:**
- [ ] Segment Switch togglet zwischen Ollama und Heavy
- [ ] Chat-History bleibt bei Toggle erhalten
- [ ] Heavy: Status-Lamp + Activity aus API
- [ ] Heavy: Input disabled wenn state ≠ READY
- [ ] Heavy: Load/Stop/Retry Buttons funktional

---

### Sub-Package 2.9.2.3 — Policies & Polish ⏳ BLOCKED BY 2.9.2.2

**Ziel:** Memory Policy, Hybrid Models, Error Suggestions.

**In Scope:**
- `memory_policy: ollama_pause` (VRAM-Management)
- PAUSING / RESUMING States
- `models_mode: hybrid` (curated + discovered)
- UI: Collapsible Discovered-Sektion
- `suggestions[]` bei bekannten Fehlermustern
- per-profile `health` Override
- Whitelist-Enforcement
- LLM Model Optimization (siehe Deferred)

**Definition of Done:**
- [ ] Große Ollama Models werden vor Heavy Load pausiert
- [ ] hybrid Mode zeigt curated + discovered
- [ ] suggestions bei OOM, Connection, Permission Fehlern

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
| **UI (Workbench)** | v0.8.0  | 🔵 2.9.2 Upgrade | N/A |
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
| **2.9.2.2** | **UI Layer (Segment Switch, Panels)** | 🔵 **READY** |
| 2.9.2.3 | Policies & Polish + LLM Optimization | ⏳ Blocked by 2.9.2.2 |
| 2.5 | Git Service (VCS Governance) | 🟡 Deferred |
| 3 | Epoptis (Observability) | Planned |

---

## 8. Next Steps

**Phase 2.9.2.2 — UI Layer:**

1. **Preconditions:** ✅ COMPLETE
   - Backend API stabil (2.9.2.1 abgeschlossen)
   - Alle Endpoints getestet mit curl
   - vLLM (qwen8b) und TensorRT (qwen30b-moe) verifiziert

2. **Implementation:** ⏳ READY TO START
   - Segment Switch (Ollama / Heavy Toggle)
   - BaseChatPanel (gemeinsame Logik)
   - OllamaChatPanel + HeavyChatPanel
   - Status Polling (2s Intervall)
   - API Clients (OllamaClient, HeavyClient)

**Danach:**
- 2.9.2.3: Policies & Polish + LLM Optimization
- 2.5: Git Service

---

## 9. Recent Activity

**2026-01-26 — SSH Key Fix & Final Verification:**
- **Root Cause gefunden:** SSH-Timeouts im Router weil `id_ed25519_gepetto` Key nicht in Spark's `~/.ssh/authorized_keys` war
- **Symptom:** Manuelle SSH-Tests funktionierten (NVIDIA ssh_config bot `nvsync.key` als Fallback), aber Router mit `IdentitiesOnly=yes` scheiterte
- **Fix:** Public Key zu authorized_keys hinzugefügt:
  ```bash
  echo "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEOvbKMIwFPuOuA4+jotPRMzydw5IBy0kalvYgbjlc6P contact@superhumanunlocked.com" >> ~/.ssh/authorized_keys
  ```
- **Verifiziert:**
  - TRT qwen30b-moe: Load → READY → Chat ✅
  - Shutdown Handler: Router Ctrl+C → Container gestoppt ✅
  - `docker ps | grep trt` nach Shutdown: leer ✅
- **Lesson Learned:** Bei SSH-Problemen immer Fingerprints vergleichen, nicht auf Fallback-Keys vertrauen

**2026-01-26 — Phase 2.9.2.1 Scripts & Testing COMPLETE:**
- **Profile-Erweiterung:** 8 → 11 Profile (7 vLLM + 4 TRT)
- **vLLM Scripts korrigiert:**
  - Modellnamen auf NVIDIA HF Handles (`nvidia/Qwen3-8B-FP4`, etc.)
  - 3 neue Scripts: qwen8b, llama8b, gptoss20b
- **TensorRT Scripts korrigiert:**
  - `--host 0.0.0.0` für Netzwerkzugriff (war nur localhost!)
  - Rollenbasierte Parameter (batch=1, seq=4096/8192, mem=0.15/0.20)
  - YAML Config ohne `disable_overlap_scheduler`
- **VRAM-Fix:** 72 GB → 27 GB durch korrekte Parameter
- **Verifiziert:**
  - vLLM qwen8b: Load → READY → Chat ✅
  - TensorRT qwen30b-moe: Load → READY → Chat ✅
- **Commits:**
  - `D:\ai\spark` (main): Scripts + `--host 0.0.0.0` + Parameter-Fix
  - `D:\ai\Gepetto` (feature/phase-2.9.2-multi-runtime): runtimes.yaml mit 11 Profilen

**2026-01-26 — Phase 2.9.2.1 COMPLETE:**
- **DoD:** Alle 8 Kriterien erfüllt und getestet
- **Fixes:**
  - SSH Key Auth: Expliziter `-i` Pfad + `IdentitiesOnly=yes`
  - Health Check Timeout: 300s → 600s (10 Min für vLLM Cold Start)
  - Logging: `logging.basicConfig()` in `service.py`
- **Metriken:**
  - vLLM Qwen 32B Cold Start: ~4 Min (24 Health Check Attempts)
  - Health Check Config: 48 Attempts, 10 Min Hard Timeout
- **Getestete Endpoints:**
  - `/api/heavy/profiles` → 11 Profiles
  - `/api/heavy/load` → 202, State Machine bis READY
  - `/api/heavy/status` → activity, health_checks
  - `/api/heavy/chat` → 200 bei READY, 503 bei !READY
  - `/api/heavy/stop` → idempotent (2x = 200, 200)
  - Parallel Load → 409 Conflict
  - `/api/ollama/*` → Regression OK
- **Branch:** `feature/phase-2.9.2-multi-runtime`

**2026-01-25 — Phase 2.9.2.1 Core Runtime FUNCTIONAL:**
- **SSH Fix:** Expliziter Key-Pfad mit `-i` und `IdentitiesOnly=yes` in `ssh_runner.py`
- **Health Check Fix:** Timeout 180s → 300s, gestaffeltes Backoff [1,1,2,2,3,3,5,5,5,5,10,10...]
- **Logging Fix:** `logging.basicConfig()` in `service.py` für uvicorn Sichtbarkeit
- **Verifiziert:** vLLM Qwen 32B NVFP4 erreicht READY nach 24 Health Check Attempts (~4 Min)
- **Branch:** `feature/phase-2.9.2-multi-runtime`

**2026-01-25 — Phase 2.9.2 Planning:**
- **6-Eyes Review:** ChatGPT + Claude + Mirko
- **Gesamtkonzept v1.2.0** erstellt (Heavy Slot, State Machine, SSH, Health Backoff)
- **Spec v1.1.0:** ChatGPT Review Feedback eingearbeitet (Task Registry, Cancel Support)
- **Split Decision:** 3 Sub-Pakete nach Veränderungsachsen

**2026-01-24 — Phase 2.9.1 COMPLETE:**
- All 4 Work Packages shipped
- Tag: `v2.9.1`
- UI vollständig konsolidiert, Chat persistent

**2026-01-24 — Phase 2.9 COMPLETE:**
- All 6 Work Packages shipped
- Tag: `v2.9.0`
- Caddy Single Entry-Point operational

**2026-01-06 — Phase 2.8 COMPLETE:**
- Router vNext fully operational
- 42/42 tests passing

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-01-26
