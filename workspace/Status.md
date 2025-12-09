# Gepetto OS – Status Overview

**Version:** v3.9.0  
**Date:** 2025-12-09  
**Focus:** Phase 2.2 COMPLETE (Backend Orchestration + Telemetry)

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
   🟢 Status: Operational (Phase 2.2 COMPLETE)

---

## 3. Current Phase Status

### Phase 2.2 – Backend Orchestration ✅ COMPLETE

**Completion Date:** 2025-12-09  
**Spec:** `workspace/WP-2.2-Spec.md` (v1.1.0)  
**Tag:** `v2.2.5` (Spark repo)  
**Router Version:** `v1.2.1`

**Completed Work Packages:**
- WP-2.2-1: Config Refactor (`backends.yaml` + `engines.yaml` v2.2) ✅
- WP-2.2-2: BackendRegistry + BackendClient Protocol ✅
- WP-2.2-3: `/api/capabilities` Endpoint ✅
- WP-2.2-4: Engine-to-Engine Failover ✅
- WP-2.2-5: Telemetry JSONL Logging ✅

**Key Achievements:**
- Router fully migrated to BackendRegistry architecture
- Backend-neutral design via `BackendClient` protocol
- Minimal telemetry JSONL: `router/logs/router_telemetry.jsonl`
- Engine-to-engine failover configurable via `engines.yaml`
- Foundation for Epoptis integration (Phase 2.5)

**Architecture:**
```
Router → BackendRegistry → BackendClient Protocol → OllamaClient → Ollama
         ↓                                           ↓
         backends.yaml                               engines.yaml v2.2
```

**Engines Deployed:** 6 Ollama models (16B–72B)  
**Active Backend:** `spark_ollama` (OllamaClient)  
**Prepared Backends:** SG-Lang, TensorRT-LLM, vLLM, NIM (via BackendClient protocol)

---

## 4. Component Status

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v1.2.1  | 🟢 Operational (Phase 2.2 complete) |
| Local UI           | v1.1.0  | 🟢 Operational     |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) |

---

## 5. Open Topics

### 1. Token Estimation Accuracy
**Issue:** Current ±25% estimate too rough for production  
**Solution:** Evaluate tiktoken integration  
**Owner:** Claude/Mirko  
**Status:** Deferred to Phase 2.5

### 2. Builder Update for Phase 2.2
**Issue:** Builder not aware of new Spark modules (BackendRegistry, OllamaClient, logger)  
**Solution:** Run `build_structurizr_map.py` after Phase 2.5  
**Owner:** Mirko  
**Status:** Deferred to Phase 2.5

---

## 6. Next Phase

### Phase 2.5 – Epoptis Integration (Planned)

**Focus:** Observability & Advanced Monitoring

**Planned Work Packages:**
- Log rotation for telemetry files
- Epoptis dashboard integration
- Advanced health metrics & alerting
- Performance analytics

**Prerequisites:**
- Phase 2.2 complete ✅
- Telemetry JSONL established ✅

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-09  
**Next Review:** Phase 2.5 planning
