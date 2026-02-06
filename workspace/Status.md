# Gepetto OS — Status Overview

**Version:** v4.58.0  
**Date:** 2026-02-06  
**Focus:** Phase 2.9.4F ✅ **COMPLETE** - TensorRT Script Harmonization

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

### Sub-Package 2.9.4C — Runtime Parameterization 🔵 IN PROGRESS

**Ziel:** Parameter-Validation, Requirement-Enforcement, KV Cache Modes

**Sub-Phasen:**

| Phase | Status | Beschreibung |
|-------|--------|--------------|
| **C0** | ✅ COMPLETE | Konzeptdokument (v0.2) - 6-Eyes Approved |
| **C1** | ✅ COMPLETE | Ground Truth + Profile Testing (11/12 Pass) |
| **C2** | ✅ COMPLETE | Profile Spec Design (v0.3) - ChatGPT Review eingearbeitet |
| **C3-1** | ✅ COMPLETE | Spark-Agent Skeleton + /resolve (v0.5) |
| **C3-1.1** | ✅ COMPLETE | Alias support + script_name |
| **C3-2** | ✅ VERIFIED | Windows Integration + Shell Args (E2E 2026-02-02) |
| **C3-3** | ✅ COMPLETE | UI Override Controls (dynamic dropdowns from agent ui_schema) |
| **C3-3b** | ✅ VERIFIED | Capability Reality Layer (Failure Store + Auto-Classification) |

**C1 Test-Ergebnisse (2026-01-31):**

| Runtime | Profile | Status | Notizen |
|---------|---------|--------|--------|
| vLLM | vllm_qwen8b | ✅ | 84 GB VRAM |
| vLLM | vllm_llama8b | ✅ | 82 GB VRAM |
| vLLM | vllm_phi4 | ❌ | **DEAKTIVIERT** - Garbage Output (FP8 inkompatibel) |
| vLLM | vllm_gptoss20b | ✅ | 85 GB VRAM, Tiktoken OK |
| vLLM | vllm_qwen32b | ✅ | 84 GB VRAM |
| vLLM | vllm_llama70b | ✅ | 103 GB VRAM, Fix: `modelopt_fp4` |
| vLLM | vllm_gptoss120b | ✅ | 110 GB VRAM |
| TRT | trt_phi4 | ✅ | 29 GB VRAM - **Phi-4 nur hier!** |
| TRT | trt_qwen30b | ✅ | 28 GB VRAM (MoE) |
| TRT | trt_qwen32b | ✅ | 27 GB VRAM |
| TRT | trt_llama70b | ✅ | 45 GB VRAM |
| TRT | trt_gptoss120b | ✅ | 66 GB VRAM, Fix: `TIKTOKEN_RS_CACHE_DIR` |

**Kritische Erkenntnisse:**
1. **vllm_phi4 inkompatibel** - NVFP4 ohne FP8 Scaling Factors → nur TRT
2. **Llama-70B braucht `modelopt_fp4`** (nicht `modelopt`)
3. **TRT nutzt `TIKTOKEN_RS_CACHE_DIR`** (Rust), nicht Python-Variable
4. **KEINE INVERSION** - vLLM und TRT haben gleiche Semantik (Budget-Sweep verifiziert)
5. **vLLM allokiert aggressiver** - Bei gleichem Budget 7-32% mehr VRAM als TRT

**Dokumentation:**
- `workspace/2.9.4C RuntimeParameterization Konzept.md` (C0)
- `workspace/2.9.4C1 Profile Ground Truth.md` (C1)
- `workspace/2.9.4C2 Profile Spec Design.md` (C2)
- `workspace/2.9.4C3 Implementation Concept.md` (C3) ← NEU
- `spark/docs/profile_test_matrix.md` (Test Evidence)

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
- [x] Regression Test (ChatHeavyView) - ✅ PASSED
- [x] Tab-Switch 10x ohne Leaks - ✅ PASSED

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

| **2.9.4A** | **RuntimeLaunch UI Shell** | ✅ **Complete** |
| **2.9.4B** | **RuntimeLaunch Mechanics** | ✅ **Complete** |
| 2.9.4C3-3 | UI Override Controls | ✅ Complete |
| 2.9.4C3-3b | Capability Reality Layer | 🔵 Planned |
| 2.9.5 | Git Service (VCS Governance) | 🟡 Deferred |
| 3 | Epoptis (Observability) | Planned |

---

## 8. Next Steps

**Phase 2.9.4C3-3b — Capability Reality Layer: 🔵 PLANNED**

**Ziel:** Automatische Failure-Erkennung und Blocking für bekannte Container-Inkompatibilitäten.

**Geplanter Scope:**
- Capability Store (JSON, digest-keyed) auf Spark
- Agent: `/report-failure` Endpoint + docker inspect/logs + Signature Classification
- Resolver Step 6b: Store consulten → HARD block / SOFT warn
- Router: best-effort Failure-Reporting an Agent bei Health-Timeout, Script-Failure, Warmup-Failure
- Shell-Scripts: `--rm` entfernen, Run Manifest schreiben
- Keine UI-Änderung nötig (Error-Handling existiert)

---

## 9. Recent Activity

**2026-02-06 — Phase 2.9.4F TensorRT Script Harmonization COMPLETE:**
- **Tag:** `v2.9.4f`
- **Script-Harmonisierung:** Alle 6 TRT-Scripts auf C3-3b Master-Pattern (argv, Run Manifest, kein `--rm`, Drift Guard)
- **Agent-Specs:** 6 TRT Specs erstellt unter `spark/agent/specs/trt_*.yaml`
- **Agent-Fix:** Generic argv builder + runtime normalization (trt→tensorrt)
- **runtimes.yaml:** +2 Profile (trt-gptoss120b war fehlend, trt-llama4scout neu)
- **runtime_specs.v0.json:** TRT-Defaults korrigiert (free_gpu_memory_fraction 0.9→0.15, max_batch_size 64→1)
- **Warmup-Fix:** `reasoning_content: ""` (leerer String) wird als Success gewertet (betraf GPT-OSS 120B, Scout)
- **max_context:** Default von 4096→8192 für alle TRT-Profile außer Phi-4 (hatte schon 8192)
- **Smoke Tests:** 6/6 starten, 5/6 chatten (Llama 70B: Chat-Historie > 4096 bei altem Default)
- **Neues Profil:** trt_llama4scout (Llama-4 Scout 17B×16E MoE, ~71 GB VRAM)
- **Offener Punkt:** Context Truncation für lange Chat-Historien (eigenes WP)
- **Dateien:** 6 Shell-Scripts, 6 YAML-Specs, resolver.py, runtime_manager.py, runtimes.yaml, runtime_specs.v0.json

**2026-02-05 — Phase 2.9.4E vLLM Container Upgrade + Script Harmonization COMPLETE:**
- **Tag:** `v2.9.4e`
- **Image-Upgrade:** Alle 7 vLLM-Scripts von `25.12.post1-py3` auf `26.01-py3` (vLLM 0.13.0)
- **Script-Harmonisierung:** Alle 6 Legacy-Scripts auf C3-3b Master-Pattern (argv, Run Manifest, kein `--rm`)
- **Agent-Specs:** 7 Specs erstellt/aktualisiert unter `spark/agent/specs/`
- **Smoke Tests:** 6/7 Profile funktionieren (Phi-4 bleibt Garbage → TRT-only, bekannt)
- **Entdeckt:** Router-Warmup-Bug mit Reasoning-Modellen (GPT-OSS 20B/120B) — `max_tokens` zu niedrig, `content: null` wird als Failure klassifiziert. Model selbst funktioniert. Separater Fix.
- **Capability Store:** Neuer Image-Digest = frischer Slate (alte Einträge matchen nicht mehr)
- **Dateien:** 7 Shell-Scripts (profiles/), 7 YAML-Specs (agent/specs/)
- **Nächster Schritt:** Router-Warmup für Reasoning-Modelle fixen, oder Phase 2.9.5

**2026-02-04 — Phase 2.9.4C3-3b Capability Reality Layer VERIFIED:**
- **Fixes implementiert:**
  - Head+Tail Log-Capture (80+120 Zeilen statt 200 Tail-only)
  - Slim Evidence (error_line, matched_pattern, classified_from — kein 8 KB Log-Müll)
  - UNKNOWN_CRASH nicht in Store (nur Agent-Log, treibt keine Entscheidungen)
  - Severity-Guard (SOFT überschreibt nie HARD)
  - Needle-Erweiterung für fp8 checkpoint errors
- **Ergebnis:** Store 5.4 KB für 3 Einträge (vorher 31 KB Müll bei 3 Einträgen)
- **UI:** Geblockte kv_cache_dtype Werte (bfloat16, fp8_e5m2, fp8_inc) verschwinden automatisch aus Dropdown
- **Dateien:** docker_inspector.py, classifier.py, failure.py, capability_store.py
- **Nächster Schritt:** Phase 2.9.5 oder weitere Profile testen

**2026-02-01 — Phase 2.9.4C3-2 Backend Validation Pipeline COMPLETE:**
- **Tag:** `c3-2-windows-integration`
- **Scope:** Backend supports mode/overrides; UI controls not enabled yet (C3-3)
- **Implementiert:**
  - RuntimeManager: `resolve_via_agent()` + `AgentResolveResult` dataclass
  - RuntimeManager: `load_profile()` mit Agent-Integration + Fallback Rules
  - Heavy API: `/resolve-preview` Endpoint
  - Shell-Script: `vllm_qwen32b_start.sh` mit argv (ABI v1)
  - Alias-Support im Agent-Loader (Option D)
- **End-to-End Test:**
  - UI Start → Router → Agent /resolve → SSH → Shell (argv) → Docker ✅
  - Container logs: `gpu_memory_utilization: 0.7, max_model_len: 4096, kv_cache_dtype: fp8`
  - /resolve-preview mit Override 0.90 → Clamp zu 0.85 + Warning CLAMPED ✅
- **Guardrails erfüllt:**
  - A: ABI stabil (abi_version + argv_order in jeder Response)
  - B: Warnings sichtbar (CLAMPED, AGENT_DEGRADED)
- **Nächster Schritt:** C3-3 UI Override Controls

**2026-02-04 — Phase 2.9.4C3-3 UI Override Controls COMMITTED:**
- **Branch:** `feature/wp-2.9.4-runtime-launch`
- **Scope:** Dynamic override dropdowns from Agent ui_schema
- **Implementiert:**
  - Select-Dropdowns nutzen `ui_schema.constraints.allowed` vom Agent (statt statischem JSON)
  - `cachedUiSchema` für Degraded-Fallback
  - Dropdown-Rebuild nach jedem `/resolve-preview` Call
  - Fix: `kv_cache_dtype` Options fp16 → bfloat16 (matches vLLM reality)
- **Problem entdeckt:** `kv_cache_dtype=bfloat16` aus `--help` ist syntaktisch valid, crasht aber NVFP4 Container ("No valid attention backend")
- **Erkenntnis:** Lücke zwischen "CLI akzeptiert Parameter" und "Container läuft damit" → C3-3b Capability Reality Layer
- **Nächster Schritt:** C3-3b Konzept (3-Parteien-Review: ChatGPT + Claude + Mirko)

**2026-02-04 — C3-3b Capability Reality Layer KONZEPT:**
- **3-Parteien-Konsens:** Automatische Failure-Klassifikation, kein manuelles JSON
- **Architektur:** Option B — Router meldet Failure, Agent klassifiziert (hat Docker-Zugriff)
- **Capability Store:** `/home/gepetto/.cache/gepetto/capabilities/capability_store.json`, digest-keyed
- **4 Signaturen:** NO_ATTENTION_BACKEND (HARD), OOM_KILLED (SOFT), INVALID_FLAG_OR_VALUE (HARD), UNKNOWN_CRASH (SOFT)
- **Showstopper identifiziert:** `--rm` Flag in Shell-Scripts muss entfernt werden (Agent kann toten Container sonst nicht inspizieren)
- **Run Manifest:** Script schreibt `/tmp/gepetto_run_<container>.json` vor docker run (alle effektiven Params inkl. hardcoded)
- **SoT neu definiert:** Spec = syntaktische Constraints, Store = empirische Constraints pro Runtime Digest
- **Übergabe-Prompt erstellt:** Vollständige Facts Discovery (11 Dateien analysiert), Injektionspunkte dokumentiert, DoD mit 10 Kriterien
- **Nächster Schritt:** Implementation C3-3b

**2026-02-02 — Phase 2.9.4C3-2 E2E VERIFIED:**
- **Tag:** `c3-2-verified`
- **Scope:** Full argv chain verified after IP fix
- **Test-Ergebnisse:**
  - Override 0.80 → Docker: `gpu_memory_utilization': 0.8` ✅
  - No Override → Docker: `gpu_memory_utilization': 0.7` ✅
  - `/resolve-preview` mit Override → Warning HIGH_VALUE ✅
- **Root Cause:** IP-Problem hatte Agent-Erreichbarkeit blockiert, Fallback griff
- **Nächster Schritt:** C3-3 UI Override Controls (Mode Dropdown, Budget Input, Warnings)

**2026-02-01 — Phase 2.9.4C3-1 Spark-Agent Skeleton COMPLETE:**
- **Tag:** `c3-1-spark-agent`
- **Konzept:** v0.5 (Implementation Details dokumentiert)
- **Architektur:**
  - Neues `agent/` Verzeichnis (alter Router bleibt Fallback)
  - Shared venv (`/home/gepetto/gepetto-spark/venv`)
  - Port 8000, systemd Service `spark-agent.service`
- **Implementiert (9 Dateien, ~380 Zeilen):**
  - `app/main.py` — FastAPI App + GET /health
  - `app/api/resolve.py` — POST /resolve Endpoint
  - `app/core/resolver.py` — C3 Pipeline (validate, clamp, expand)
  - `app/core/spec_loader.py` — YAML pro Request (kein Cache)
  - `app/core/models.py` — Pydantic Models
  - `specs/vllm_qwen32b.yaml` — Erster Spec mit Constraints
- **Test-Ergebnisse:**
  - Default 0.70 → argv `["0.70", "4096", "fp8"]` ✅
  - Override 0.90 → Clamp zu 0.85 + Warning CLAMPED ✅
  - 404 bei unbekanntem profile_id ✅
- **DoD:** Alle 8 Kriterien erfüllt
- **Nächster Schritt:** C3-2 Windows Integration (ChatGPT Design-Note)

**2026-02-01 — Phase 2.9.4C3 Implementation Concept READY:**
- **Konzept:** v0.3 (Claude Discovery + ChatGPT Corrections)
- **Architektur-Entscheidung:** Spark-Agent (alter Router umfunktioniert)
- **Pfad-Referenz:** Alle relevanten Dateipfade dokumentiert
- **API Design:** POST /resolve mit strukturierten Warnings
- **Exec-Semantik:** script + argv (nicht docker run)
- **HTTP-Strategie:** 200/404/422/500 (nicht alles 200)
- **Nächster Schritt:** C3-1 Implementation (Spark-Agent Skeleton)

**2026-02-01 — Phase 2.9.4C2 Profile Spec Design COMPLETE:**
- **Version:** v0.3 (ChatGPT Review eingearbeitet)
- **Änderungen:**
  - Intent-based Mode Framing (Modes express intent, not absolutes)
  - effective_range UI-Validierung (nie gegen base_range allein validieren)
  - Falscher Inversions-Kommentar in trt_qwen32b entfernt
  - DoD finalisiert mit Pending-Liste für C3
  - Scope Clarification hinzugefügt
- **Nächster Schritt:** C3 Implementierung (minimaler Runner)

**2026-01-31 — Phase 2.9.4C2 Budget-Sweep VALIDATED:**
- **Inversions-Annahme widerlegt** - vLLM und TRT haben GLEICHE Semantik
- **Budget-Sweep Ergebnisse (Qwen3-32B-FP4):**
  - Budget 0.50: vLLM 60GB, TRT 56GB (+7%)
  - Budget 0.70: vLLM 83GB, TRT 70GB (+19%)
  - Budget 0.90: vLLM 109GB, TRT 83GB (+32%)
- **Direktes Mapping bestätigt:** `kv_cache_budget` → beide Runtimes ohne Transformation
- **C2 korrigiert:** v0.2 mit Runtime-spezifischen Constraints
- **Test Evidence:** `spark/docs/profile_test_matrix.md` (v0.6)
- **Nächster Schritt:** C3 Implementierung (minimaler Runner)

**2026-01-31 — Phase 2.9.4C1 Profile Ground Truth COMPLETE:**
- **Alle 12 Profile getestet** - 11/12 funktionieren
- **vllm_phi4 DEAKTIVIERT** - NVFP4 Modell inkompatibel mit vLLM (Garbage Output)
- **Fixes dokumentiert:**
  - vllm_llama70b: `--quantization modelopt_fp4` (nicht `modelopt`)
  - trt_gptoss120b: `TIKTOKEN_RS_CACHE_DIR` (nicht `TIKTOKEN_CACHE_DIR`)
- **VRAM-Vergleich:** TRT allokiert dynamisch vs vLLM pre-allokiert
- **Test Evidence:** `spark/docs/profile_test_matrix.md` (v0.5)

**2026-01-30 — Phase 2.9.4B RuntimeLaunch Mechanics SHIPPED:**
- **Tag:** `v2.9.4b`
- **Features:**
  - Profile Dropdown gefiltert nach Runtime (vLLM vs TRT)
  - Start/Stop Buttons wired zu Heavy API
  - Stop enabled bei ERROR (Escape Hatch)
  - Smart State Text mit Health Check Progress (z.B. "Health Check 5/48")
  - Optimistic UI Updates mit pendingRuntime Tracking
  - Fixed `active_profile_id` field name mismatch
- **Geänderte Dateien:**
  - `ui/js/panels/runtime-launch-panel.js` (v2.0.2, ~750 Zeilen)
  - `ui/css/styles.css` (+70 Zeilen Phase B Styles)
- **Decisions:** Ollama read-only, KV Cache Mode deferred to Phase C
- **DoD:** All 16 checks passed, smoke tested on Spark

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


---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-02-04
