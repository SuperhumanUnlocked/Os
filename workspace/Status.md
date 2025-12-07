# Gepetto OS – Status Overview

**Version:** v3.3.0  
**Date:** 2025-12-07  
**Focus:** Phase 2.1.a+ COMPLETE (6 Engines) – Next: Phase 2.1.b (SG-Lang)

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
   🟢 Status: Operational (Phase 2.1.a+ COMPLETE, 6 Engines)

---

## 3. Aktive Phase: 2.1 – Local Intelligence

**Ziel:** Lokale Interaktion mit LLMs (Ollama, später SG-Lang) über eine Browser-UI.

### Phase 2.1.a+ – Extended System ✅ COMPLETE

**Scope (Original 2.1.a):**
- FastAPI Router auf Spark (Port 8000)
- Endpoints: `/api/health`, `/api/models`, `/api/chat` (inkl. Streaming)
- Browser UI mit Engine-Auswahl
- Workflow Presets: `code_review`, `quick_question`, `architecture`, `refactor`, `debug`
- Token-Schätzung (±25% Genauigkeit)
- Telemetrie-fähiges Response-Format (Epoptis-ready)

**Extended (2.1.a+):**
- `engines.yaml` erweitert auf **6 Engines** (war: 4)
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

**Deployment:**
- Code-Lokation: DGX Spark (`~/gepetto-spark/router`, `~/gepetto-spark/ui`)
- Deployment-Repo: `gepetto-spark` (separate from architecture repo)
- Model Matrix: `workspace/Spark_Model_Matrix.md`

### Phase 2.1.b – SG-Lang Integration (NEXT)

**Spec:** `workspace/WP-2.1b-Spec.md` (v1.1.0)

**Scope:**
- SG-Lang Runtime (Port 9000) als **zweites Backend**
- Neuer Adapter: `SGLangAdapter`
- Engine: `local_architect_sglang` (32B-72B class)
- Concurrency Limits (Semaphore)

**Klarstellung:** `local_architect` ist jetzt via Ollama verfügbar und produktiv nutzbar. SG-Lang bleibt **Architektur-Baustein** für Phase 2.2 (Multi-Backend), nicht Ersatz für Ollama-Architect.

**VRAM Constraint:** DeepSeek V2.5 236B MoE ist instabil auf Spark via Ollama. SG-Lang testet 32B-72B dense models.

### Phase 2.2 – Backend Orchestration (Planned)

**Spec:** `workspace/WP-2.2-Spec.md` (v1.0.0)

**Scope:**
- `backends.yaml` Registry
- `BackendRegistry` class
- Multi-Endpoint Routing (Ollama + SG-Lang)
- Health Monitoring (up/degraded/down)
- Failover-Logik (only on `down`)
- `/api/capabilities` Endpoint
- Telemetry with `session_hash`

---

## 4. Component Status

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v1.1.0  | 🟢 Operational (6 engines) |
| Local UI           | v1.1.0  | 🟢 Operational     |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) |
| SG-Lang            | -       | 🟡 Phase 2.1.b     |

---

## 5. Active Documents

**Primary:**
- `Status.md` (this document)
- `Spark_Model_Matrix.md` (model inventory) **v1.1.0**
- `WP-2.1b-Spec.md` (Phase 2.1.b spec – SG-Lang) **v1.1.0**
- `WP-2.2-Spec.md` (Phase 2.2 spec – Backend Orchestration) **v1.0.0**
- `LOG.md` (session history)
- `Header_Template.md` (V1.4 standard)

**Reference (Historical):**
- `WP-2.1-Router-UI-Spec.md` (Phase 2.1.a – complete)
- `WP5_Master_Design.md` (External LLMs – complete)
- `WP4_Master_Design.md` (Gateway Governance – complete)
- `Phase2_Detailed_Spec.md` (Phase 2 overview – archived)

**Backlog:**
- `workspace/Backlog/3.5_Epoptis.md` (Observability concept)
- `workspace/Backlog/Phase3_Plan_*.md` (Phase 3 planning)
- `workspace/Backlog/CORDIS_Status.md` (CORDIS component status)

**Reports:**
- `docs/design/Phase2_Completion_Report.md` (Phase 2 summary)

**Outdated (Rebuild After Phase 2.2):**
- `Architecture.md` (conceptual; rebuild after Phase 2.2)
- `File_Descriptions.md` (auto-generated; rebuild with Builder)
- `docs/architecture/*` (auto-generated IST models)

---

## 6. Open Topics

### 1. ~~Spark Code Backup Strategy~~ ✅ COMPLETE
**Issue:** Code lives on Spark hardware, needs version control  
**Solution:** Created `gepetto-spark` repository with backup.sh and system-check.sh  
**Owner:** Mirko  
**Status:** Complete (2025-12-06)

### 2. ~~Ollama ARM64 Recovery~~ ✅ COMPLETE
**Issue:** Ollama upgrade installed wrong architecture (amd64 on ARM64)  
**Solution:** Reinstalled ARM64 binary, fixed systemd service path  
**Owner:** Claude/Mirko  
**Status:** Complete (2025-12-07)

### 3. VRAM Check for SG-Lang
**Issue:** Need to verify available VRAM on Spark before model selection  
**Solution:** Run `nvidia-smi` and document in WP-2.1b-1  
**Owner:** Mirko  
**Status:** Pending (Phase 2.1.b prerequisite)

### 4. Token Estimation Accuracy
**Issue:** Current ±25% estimate too rough for production  
**Solution:** Evaluate tiktoken integration  
**Owner:** Claude/Mirko  
**Status:** Deferred to 2.2

### 5. Builder Update for Phase 2.1
**Issue:** Builder not aware of new Spark modules  
**Solution:** Run after Phase 2.2 code stabilizes  
**Owner:** Mirko  
**Status:** Deferred to 2.2

---

## 7. Timeline

**Phase 2.1.a+ – Router + UI + Architect:** ✅ COMPLETE (2025-12-07)

**Phase 2.1.b – SG-Lang (~3-4 days):**
- WP-2.1b-1: SG-Lang Installation & VRAM Check
- WP-2.1b-2: SGLangAdapter Implementation
- WP-2.1b-3: engines.yaml & UI Update
- WP-2.1b-4: Concurrency & Operational Rules

**Phase 2.2 – Backend Orchestration (~4-5 days):**
- WP-2.2-1: Config Refactor (backends.yaml)
- WP-2.2-2: BackendRegistry Implementation
- WP-2.2-3: Capabilities Endpoint
- WP-2.2-4: Failover Logic
- WP-2.2-5: Telemetry Logging

---

## 8. Repository Structure

**This Repository (D:\ai):**
- Architecture & design documents
- Governance specifications (WP-4, WP-5)
- Work package definitions
- Historical reference materials

**Deployment Repository (gepetto-spark):**
- Production code (Router, UI)
- Service definitions (systemd)
- Installation & deployment scripts
- Backup/restore tools

**Separation Rationale:**
- Architecture ≠ Deployment
- Reusable specs vs. hardware-specific code
- Clear disaster recovery path
- Hardware portability (DGX migrations)

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-07  
**Next Review:** After Phase 2.1.b completion
