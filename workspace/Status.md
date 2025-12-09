# Gepetto OS – Status Overview

**Version:** v3.7.0  
**Date:** 2025-12-09  
**Focus:** Phase 2.2 Code Cleanup COMPLETE

---

## 1. System Vision

Gepetto OS ist ein verteiltes KI-System aus:
- **Worker Bees** (lokale Instanzen auf Spark oder PC)
- **Queens** (Cloud-KIs: ChatGPT, Claude)
- **CORDIS** (lokale Wissensbasis mit Vertrauenslogik)
- **Gateway** (Governance, Auth, Token-Budgets, Redaction)

**Ziel:** Autonome, selbstverbessernde, lokal verankerte Intelligenzen mit kontrolliertem Zugriff auf externe Modelle.

---

## 2. Architektur – High Level

Gepetto OS besteht aus drei Schichten:

1. **Gateway (Security & Governance)**  
   HMAC Auth, Trust Levels, Token Budgets, Redaction, External LLM Routing  
   🟢 Status: Stable (v1.11.5)

2. **CORDIS (Knowledge & Memory)**  
   Strukturierte Speicher- und Vertrauenslogik, Trust Log, Evidence Gate  
   🟢 Status: Operational (v2.1.0)

3. **Local Intelligence Layer (Spark)**  
   LLM-Ausführung, Router, UI, direkte Browser-Interaktion  
   🟢 Status: Operational (Phase 2.1.a+ COMPLETE, 6 Ollama Engines)

---

## 3. Aktive Phase: 2.1 – Local Intelligence

**Ziel:** Lokale Interaktion mit LLMs über eine Browser-UI.

### Phase 2.1.a+ – Extended System ✅ COMPLETE

**Scope (Original 2.1.a):**
- FastAPI Router auf Spark (Port 8000)
- Endpoints: `/api/health`, `/api/models`, `/api/chat` (inkl. Streaming)
- Browser UI mit Engine-Auswahl
- Workflow Presets: `code_review`, `quick_question`, `architecture`, `refactor`, `debug`
- Token-Schätzung (±25% Genauigkeit)
- Telemetrie-fähiges Response-Format (Epoptis-ready)

**Extended (2.1.a+):**
- `engines.yaml` erweitert auf **6 Engines**
- Neue Modelle: `qwen2.5:32b`, `qwen2.5:72b-instruct`
- `local_architect` Engine für Heavy Planning (72B)
- `architecture` Preset nutzt jetzt `local_architect`

**Engines (6 total):**

| Engine | Model | Size | Use Case |
|--------|-------|------|----------|
| local_worker_small | deepseek-coder-v2:16b | 8.9 GB | Fast coding |
| local_worker_heavy | qwen3-coder:30b | 18 GB | Heavy coding |
| local_thinker | deepseek-r1:32b | 19 GB | Reasoning |
| local_thinker_qwen | qwen2.5:32b | 19 GB | Reasoning (Qwen) |
| local_thinker_heavy | deepseek-r1:70b | 42 GB | Deep reasoning |
| **local_architect** | **qwen2.5:72b-instruct** | **47 GB** | **Architecture/Planning** |

### Phase 2.1.b – Engine Stabilization & Backend Preparation 🟡 IN PROGRESS

**Spec:** `workspace/WP-2.1b-Spec.md` (v2.1.0)

**Scope (Updated Dec 2025):**
- WP-2.1b-1: Engine Matrix Dokumentation ✅ COMPLETE (2025-12-07)
- WP-2.1b-2: Performance Profiling (Benchmarks) ✅ COMPLETE (2025-12-08)
- WP-2.1b-3: Telemetrie-Erweiterung ✅ COMPLETE (2025-12-08)
- WP-2.1b-4: Backend-Abstraktion (Design) ✅ COMPLETE (Implementation → 2.2)
- SG-Lang Referenz-Dokumentation ✅ COMPLETE

**Telemetry Extension (WP-2.1b-3):**
Router `/api/chat` response now includes Epoptis-ready telemetry:
- `backend`: Backend ID (e.g., "spark_ollama")
- `backend_type`: Backend type (e.g., "ollama")
- `session_hash`: 12-char correlation hash for observability
- `tokens.input_tokens`, `tokens.output_tokens`, `tokens.total_tokens`
- `timing.first_token_ms`: Time to first token (already existed)
- `timing.latency_ms`: Total request time

Benchmark script updated to consume new telemetry schema with backward compatibility.

**Strategische Änderung:**
> SG-Lang wurde erfolgreich auf der Spark validiert (Docker, CUDA 13, DeepSeek-R1-Distill-32B), aber aufgrund von Memory-Constraints (~100 GB) und Single-User-Optimierung **geparkt**. Fokus liegt nun auf Ollama-Stabilisierung mit generischer Backend-Abstraktion für spätere Erweiterung.

### Phase 2.2 – Backend Orchestration 🟢 FUNCTIONAL COMPLETE

**Spec:** `workspace/WP-2.2-Spec.md` (v1.1.0)

**Status:** Core implementation complete (2025-12-09)

**Completed Work Packages:**
- WP-2.2-1: Config Refactor (`backends.yaml`, `engines.yaml` v2.2) ✅ COMPLETE
- WP-2.2-2: BackendRegistry Implementation ✅ COMPLETE
- WP-2.2-3: `/api/capabilities` Endpoint ✅ COMPLETE
- WP-2.2-4: Failover Logic (Engine-to-Engine) ✅ COMPLETE
- WP-2.2 Steps 2.2-2.4: Core Endpoint Migration ✅ COMPLETE

**Implementation Summary:**
- All core endpoints migrated to BackendRegistry:
  - `/api/health`: Registry-based backend status
  - `/api/models`: Registry-based engine listing with health checks
  - `/api/chat`: Registry-based with engine-to-engine failover support
  - `/api/capabilities`: Aggregated system status
- Backend-neutral architecture via `BackendClient` protocol
- `OllamaClient` implementing full protocol
- Health status: `healthy`, `degraded`, `unhealthy` with TTL caching
- Response fields: `engine_used`, `fallback_triggered`, `backend`, `backend_type`
- UI fixed to show correct model count (6 engines available)

**Code Cleanup (2025-12-09):** ✅ COMPLETE
- Removed `OllamaAdapter` class (74 lines) - replaced by `OllamaClient`
- Removed `ollama` instance variable - no longer used
- Removed `EngineConfig.resolve_engine()` method - replaced by `registry.resolve_engine()`
- Added docstring to `EngineConfig` explaining it's only used for `/api/admin/reload`
- Total: ~81 lines of dead code removed
- All endpoints tested and functional (health, models, chat, capabilities, admin/reload)

**Deferred to Later Phases:**
- WP-2.2-5: Telemetry JSONL Logging → Deferred to Phase 2.5 (Epoptis Integration)
  - Rationale: Telemetry already in API responses, file logging not critical until Epoptis

**Architecture After 2.2:**
```
Router → BackendRegistry → BackendClient Protocol → OllamaClient → Ollama
         ↓                                           ↓
         backends.yaml                               engines.yaml v2.2
```
- `BackendRegistry` class
- Health Monitoring (up/degraded/down)
- `/api/capabilities` Endpoint
- Telemetry with `session_hash`

**Hinweis:** Phase 2.2 orchestriert zunächst nur `spark_ollama`. SG-Lang bleibt als "planned backend" im Schema, wird aber nicht deployed.

---

## 4. Component Status

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v1.2.1  | 🟢 Operational (BackendRegistry, cleaned) |
| Local UI           | v1.1.0  | 🟢 Operational     |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) |
| SG-Lang            | -       | 🔵 Validated & Parked |

---

## 5. SG-Lang Status (Dec 2025)

### Validation Summary

| Check | Status |
|-------|--------|
| Docker + GPU | ✅ Working |
| Image | `lmsysorg/sglang:dev-arm64-cu13` |
| Model | DeepSeek-R1-Distill-Qwen-32B |
| API | ✅ OpenAI-compatible (port 9000) |
| CUDA Graphs | ✅ Working |

### Decision: Parked (Not Failed)

**Rationale:**
- Memory footprint ~100 GB (vs ~47 GB Ollama GGUF für 72B)
- Kein paralleler Betrieb mit Ollama 70B+ möglich
- Marginaler Speed-Benefit für Single-User
- Ollama-Ecosystem reifer (Model-Management, Updates)

**Reactivation Trigger:**
- Multi-User Anforderung
- Modelle nicht in Ollama/GGUF verfügbar
- Signifikante Performance-Anforderungen

**Reference:** `D:\ai\spark\docs\sglang-reference.md`

---

## 6. Active Documents

**Primary:**
- `Status.md` (this document)
- `Spark_Model_Matrix.md` (model inventory + benchmarks) **v1.2.0**
- `WP-2.1b-Spec.md` (Phase 2.1.b spec) **v2.0.0**
- `WP-2.2-Spec.md` (Phase 2.2 spec) **v1.0.0**
- `LOG.md` (session history)
- `Header_Template.md` (V1.4 standard)

**Reference (Historical):**
- `WP-2.1-Router-UI-Spec.md` (Phase 2.1.a – complete)
- `WP5_Master_Design.md` (External LLMs – complete)
- `WP4_Master_Design.md` (Gateway Governance – complete)
- `Phase2_Detailed_Spec.md` (Phase 2 overview – archived)

**Deployment Docs:**
- `D:\ai\spark\docs\sglang-reference.md` (SG-Lang validated setup)

**Backlog:**
- `workspace/Backlog/3.5_Epoptis.md` (Observability concept)
- `workspace/Backlog/Phase3_Plan_*.md` (Phase 3 planning)
- `workspace/Backlog/CORDIS_Status.md` (CORDIS component status)

---

## 7. Open Topics

### 1. ~~Spark Code Backup Strategy~~ ✅ COMPLETE
**Issue:** Code lives on Spark hardware, needs version control  
**Solution:** Created `gepetto-spark` repository with backup.sh and system-check.sh  
**Status:** Complete (2025-12-06)

### 2. ~~Ollama ARM64 Recovery~~ ✅ COMPLETE
**Issue:** Ollama upgrade installed wrong architecture (amd64 on ARM64)  
**Solution:** Reinstalled ARM64 binary, fixed systemd service path  
**Status:** Complete (2025-12-07)

### 3. ~~SG-Lang Evaluation~~ ✅ COMPLETE
**Issue:** Evaluate SG-Lang as second backend for Spark  
**Solution:** Validated successfully, parked due to memory constraints  
**Status:** Complete (2025-12-07) - Reference in `sglang-reference.md`

### 4. ~~Engine Performance Benchmarks~~ ✅ COMPLETE
**Issue:** No systematic benchmarks for 6 engines  
**Solution:** Created benchmark_engines.py, full benchmark run completed  
**Results:** Documented in Spark_Model_Matrix.md v1.2.0  
**Key Findings:**
- 16-30B models optimal for interactive use (88-122 t/s)
- DeepSeek-R1 2-3x slower than Qwen equivalents (reasoning overhead)
- 70B+ models not suitable for interactive use (5+ min responses)
**Status:** Complete (2025-12-08)

### 5. Token Estimation Accuracy
**Issue:** Current ±25% estimate too rough for production  
**Solution:** Evaluate tiktoken integration  
**Owner:** Claude/Mirko  
**Status:** Deferred to 2.2

### 6. Builder Update for Phase 2.1
**Issue:** Builder not aware of new Spark modules  
**Solution:** Run after Phase 2.2 code stabilizes  
**Owner:** Mirko  
**Status:** Deferred to 2.2

---

## 8. Timeline

**Phase 2.1.a+ – Router + UI + 6 Engines:** ✅ COMPLETE (2025-12-07)

**Phase 2.1.b – Engine Stabilization:** ✅ COMPLETE (2025-12-08)
- WP-2.1b-1: Engine Matrix Documentation ✅ COMPLETE (2025-12-07)
- WP-2.1b-2: Performance Profiling ✅ COMPLETE (2025-12-08)
- WP-2.1b-3: Telemetry Extension ✅ COMPLETE (2025-12-08)
- WP-2.1b-4: Backend Abstraction Design ✅ COMPLETE (Implementation → 2.2)

**Phase 2.2 – Backend Orchestration:** 🟢 FUNCTIONAL COMPLETE (2025-12-09)
- WP-2.2-1: Config Refactor ✅ COMPLETE
- WP-2.2-2: BackendRegistry Implementation ✅ COMPLETE
- WP-2.2-3: Capabilities Endpoint ✅ COMPLETE
- WP-2.2-4: Failover Logic ✅ COMPLETE
- WP-2.2 Steps 2.2-2.4: Core Endpoints ✅ COMPLETE
- WP-2.2-5: Telemetry Logging → Deferred to Phase 2.5

**Phase 2.3+ – Future Work:**
- UI Refinements
- Performance Optimizations
- Optional Code Cleanup

---

## 9. Repository Structure

**Architecture Repository (D:\ai):**
- Architecture & design documents
- Governance specifications (WP-4, WP-5)
- Work package definitions
- Historical reference materials

**Deployment Repository (D:\ai\spark → gepetto-spark):**
- Production code (Router, UI)
- Service definitions (systemd)
- Installation & deployment scripts
- SG-Lang reference documentation

**Separation Rationale:**
- Architecture ≠ Deployment
- Reusable specs vs. hardware-specific code
- Clear disaster recovery path
- Hardware portability (DGX migrations)

---

## 10. Lessons Learned (Dec 2025)

| Lesson | Detail |
|--------|--------|
| New hardware needs newest images | Blackwell/GB10 requires `dev-*-cu13`, not stable releases |
| Unified memory changes calculations | 128 GB shared between CPU and GPU on Spark |
| GGUF is more memory-efficient | Ollama's quantization saves ~50% vs full weights |
| Validate before integrate | Testing SG-Lang revealed constraints early, saved implementation effort |
| Strategic parking ≠ failure | SG-Lang works, just not optimal for current use case |
| English prompts = faster inference | 20-30% speed improvement, better model performance |
| Reasoning models trade speed for quality | DeepSeek-R1 2-3x slower than Qwen, but deeper analysis |
| 70B+ models need different UX | 5+ min responses → batch processing, not interactive |
| System restart improves performance | Fresh GPU state, defragmented memory → faster inference |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-09  
**Next Review:** After Phase 2.3 planning
