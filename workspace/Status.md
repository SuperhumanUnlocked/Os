# Gepetto OS – Status Overview

**Version:** v3.0.0  
**Date:** 2025-12-06  
**Focus:** Phase 2.1 – Local Intelligence Layer (Spark Prototype)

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
   🟢 Status: Backend Operational (Phase 2.1.a complete, UI pending)

---

## 3. Aktive Phase: 2.1 – Local Intelligence

**Ziel:** Lokale Interaktion mit LLMs (Ollama, später SG-Lang) über eine Browser-UI.

### Phase 2.1.a – Minimal System (KISS)

**Scope:**
- FastAPI Router auf Spark (Port 8000)
- `engines.yaml` (4 Ollama-Modelle: 16B / 30B / 32B / 70B)
- Endpoints: `/api/health`, `/api/models`, `/api/chat` (inkl. Streaming)
- Browser UI: chatbot-ui Fork (Next.js)
- Workflow Presets: `code_review`, `quick_question`, `architecture`, `refactor`, `debug`
- Token-Schätzung (±25% Genauigkeit)
- Telemetrie-fähiges Response-Format (Epoptis-ready)

**Non-Goals (explizit später):**
- ❌ Multi-Backend Registry (`backends.yaml` → Phase 2.2)
- ❌ SG-Lang Integration (→ Phase 2.1.b)
- ❌ Epoptis Logging (nur Format vorbereiten)
- ❌ Gateway Integration (unabhängige Schicht)
- ❌ Authentication / Multi-User Support

**Deployment:**
- Code-Lokation: DGX Spark (`~/gepetto/router`, `~/gepetto/ui`)
- Deployment-Repo: `gepetto-spark` (separate from architecture repo)
- Spezifikation: `workspace/WP-2.1-Router-UI-Spec.md`

### Phase 2.1.b – SG-Lang Integration (Planned)

- SG-Lang Runtime (Port 9000)
- Neuer Adapter im Router
- DeepSeek R1 heavy Models via SG-Lang
- Performance-Tuning & Tests

### Phase 2.2 – Multi-Backend Orchestration (Future)

- `backends.yaml` Registry
- Multi-Endpoint Routing
- Backend Health Monitoring
- Failover-Logik
- `/api/capabilities` Endpoint

---

## 4. Component Status

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v1.0.0  | 🟢 Operational     |
| Local UI           | -       | 🟡 In Design       |
| Ollama Stack       | -       | 🟢 Ready on Spark  |

---

## 5. Active Documents

**Primary:**
- `Status.md` (this document)
- `WP-2.1-Router-UI-Spec.md` (Phase 2.1 complete spec)
- `LOG.md` (session history)
- `Header_Template.md` (V1.4 standard)

**Reference (Historical):**
- `WP5_Master_Design.md` (External LLMs - complete)
- `WP4_Master_Design.md` (Gateway Governance - complete)
- `Phase2_Detailed_Spec.md` (Phase 2 overview - archived)

**Outdated (Rebuild After Phase 2.1):**
- `Architecture.md` (conceptual; rebuild after Phase 2.1)
- `File_Descriptions.md` (auto-generated; rebuild with Builder)
- `docs/architecture/*` (auto-generated IST models)

---

## 6. Open Topics

### 1. ~~Spark Code Backup Strategy~~ ✅ COMPLETE
**Issue:** Code lives on Spark hardware, needs version control  
**Solution:** Created `gepetto-spark` repository with backup.sh and system-check.sh  
**Owner:** Mirko  
**Status:** Complete (2025-12-06)

### 2. Ollama Model Management
**Issue:** Model updates need systematic approach  
**Solution:** Document in WP-2.1 troubleshooting guide  
**Owner:** Mirko  
**Status:** Deferred to 2.1.b

### 3. Token Estimation Accuracy
**Issue:** Current ±25% estimate too rough for production  
**Solution:** Evaluate tiktoken integration  
**Owner:** Claude/Mirko  
**Status:** Deferred to 2.1.b

### 4. Builder Update for Phase 2.1
**Issue:** Builder not aware of new Spark modules  
**Solution:** Run after Phase 2.1 code stabilizes  
**Owner:** Mirko  
**Status:** Deferred to 2.2

---

## 7. Timeline

**Phase 2.1.a – Router + UI (3 weeks):**
- Week 1: Router Skeleton + engines.yaml + Config Loader
- Week 2: Ollama Adapter + Endpoints (`/api/health`, `/api/models`, `/api/chat`)
- Week 3: UI Integration + Streaming + Manual Testing

**Phase 2.1.b – SG-Lang (+2 weeks):**
- SG-Lang Runtime Setup
- Adapter Implementation
- Integration Testing

**Phase 2.2 – Multi-Backend (TBD):**
- Depends on learnings from Phase 2.1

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
**Last Updated:** 2025-12-06  
**Next Review:** After Phase 2.1.a completion
