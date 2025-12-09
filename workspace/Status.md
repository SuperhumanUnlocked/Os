# Gepetto OS – Status Overview

**Version:** v4.1.0  
**Date:** 2025-12-09  
**Focus:** Phase 2.3.1 COMPLETE (UI/UX) – Phase 2.3.2 (Backend) optional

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
   🟢 Status: Operational (Phase 2.3.1 COMPLETE)

---

## 3. Current Phase Status

### Phase 2.3.1 – Local LLM UX ✅ COMPLETE

**Tag:** `v2.3.1`  
**Spec:** `workspace/Phase2.3_TechSpec.md`

| WP | Status |
|----|--------|
| UI-1: Engine-Auswahl & Model-Labels | ✅ |
| UI-2: Enter = senden, Shift+Enter = Zeile | ✅ |
| UI-3: Token & Zeit-Anzeige | ✅ |
| UI-4: Copy-Button | ✅ |

### Phase 2.3.2 – Backend Experiment (Optional)

| WP | Status |
|----|--------|
| BE-1: TensorRT-LLM Client | ⏳ Deferred |
| BE-2: Benchmark & Modellauswahl | ⏳ Deferred |
| BE-3: Backend-Switch & Rollback | ⏳ Deferred |
| LOG-1: Simple Log-Rotation | ⏳ Deferred |

---

### Phase 2.2 – Backend Orchestration ✅ COMPLETE

**Tag:** `v2.2.5` | **Router:** v1.2.1  
**Key:** BackendRegistry + BackendClient Protocol established, 6 Ollama engines (16B–72B)

---

## 4. Component Status

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v1.2.1  | 🟢 Operational     |
| Local UI           | v1.2.0  | 🟢 Operational (Phase 2.3.1) |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) |

---

## 5. Open Topics

| Topic | Status |
|-------|--------|
| Token Estimation (±25% too rough) | Deferred to Phase 3 |
| Builder Update (new Spark modules) | Deferred to Phase 3 |

---

## 6. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ⏳ Optional |
| 3 | Epoptis (Observability) | Planned |

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-09
