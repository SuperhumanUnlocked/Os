# Gepetto OS — Status Overview

**Version:** v4.33.0  
**Date:** 2026-01-24  
**Focus:** Phase 2.9.1 🟡 **IN PROGRESS** - UI Refactoring & Governance Consolidation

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
   LLM-Ausführung, Router vNext (Phase 2.8), UI (Gepetto Workbench), direkte Browser-Interaktion  
   🟢 Status: Phase 2.8 Router vNext COMPLETE (Health Probes + Platform Independence + Auto Fallback)

4. **System Services (Phase 2.4+)**  
   Access Service (Filesystem), Git Service (VCS)  
   🟢 Status: Access Service Production-Ready, Git Service Spec Approved

---

## 3. Current Phase Status

### Phase 2.9.1 — UI Refactoring & Governance Consolidation 🟡 IN PROGRESS

**Spec:** `workspace/2.9.1_UI_Refactoring_Governance_Consolidation.md` (v1.0.0)  
**Component:** `Gepetto.System.UI`  
**Branch:** `feature/phase-2.9.1-ui-refactoring`  
**Status:** Konzept APPROVED, Implementation pending

**Ziel:** Konsolidierung der Gepetto Workbench UI - Redundanz eliminieren, Kontrolle bündeln, Arbeitsverlust verhindern.

**Kernentscheidungen (6-Augen Review 2026-01-24):**
- **Tab-Name:** "Ops" → "Governance" (drückt Entscheidungsautorität aus)
- **Systemeingriffe:** Alle Approvals & Zugriffseingriffe NUR in Governance
- **Chat-Persistenz:** Single Chat in localStorage (überlebt Tab-Wechsel + Browser-Restart)
- **Legacy Router:** Komplett entfernen (kein Fallback mehr nötig)
- **Pending Tab:** Eliminieren (alles in Governance konsolidiert)
- **Streaming:** Nicht in dieser Phase

**Work Packages:**

| WP | Scope | Status |
|----|-------|--------|
| WP-1 | Router Vereinfachung + Naming ("vNext" → "Router") | 🔲 Pending |
| WP-2 | Governance Tab Konsolidierung (Pending + Ops merged) | 🔲 Pending |
| WP-3 | Chat Persistenz (localStorage) | 🔲 Pending |
| WP-4 | Cleanup (Pending-Button, tote Referenzen) | 🔲 Pending |

**Architektur-Änderung:**
```
Vorher: [Chat] [Pending] [Ops]     + Legacy Fallback
Nachher: [Chat] [Governance]        + Single Router
```

**Invarianten:**
- Ändere nichts am Scope sobald WP-1 startet
- Governance ist der einzige Ort für Systemeingriffe
- Rendering darf Persistenz nicht verändern

---

### Phase 2.9 — UI-Separation and Unified Launcher ✅ COMPLETE (2026-01-24)

**Spec:** `workspace/2.9_UI-Separation_and_Unified_Launcher.md` (v0.3.0)  
**Component:** `Gepetto.System.UI`  
**Branch:** `feature/phase-2.9-ui-separation` → merged to master  
**Tag:** `v2.9.0`

**Ziel:** UI vom Access Service entkoppeln, Single Entry-Point via Reverse Proxy (Caddy).

**Achievements:**
- ✅ Caddy v2.10.2 as reverse proxy (Port 8080)
- ✅ Access Service UI-decoupled (backend-only)
- ✅ UI same-origin routing (`/access/*`, `/router/*`, `/fallback/*`)
- ✅ PowerShell Launcher (Desktop-Icon ready)
- ✅ IPv6 localhost support

**Resultierende Architektur:**
```
:8080 (Caddy)
├── /access/*   → Access Service (8100)
├── /router/*   → Router Service (8000)
├── /fallback/* → Spark (8000)
└── /*          → UI Static Files
```

---

### Phase 2.4 — Access Service ✅ COMPLETE (+ Recent Fixes)

**Spec:** `workspace/WP-2.4-Access-Service.md` (v0.5.0)  
**Component:** `Gepetto.Services.Access`  
**Status:** Production-Ready (2025-12-13, Fixed 2026-01-03)  
**Test Coverage:** 177/177 (100%)

**Key Features:**
- Variabler Workspace-Root (UI-ready)
- Drei Client-Typen: `external`, `local_remote`, `admin`
- Session-basierte Lesebestätigung für externe KIs
- Schreibbestätigung für alle Clients (IMMER pending via MCP!)
- IP-Whitelist für Spark-Zugriff
- Governance-Grade Integrity (payload_hash + target_pre_hash)

**Details:** See WP-2.4 spec for milestone breakdown

---

### Phase 2.8 — Router vNext (Platform-Independent) ✅ COMPLETE (2026-01-06)

**Spec:** `workspace/2.8 Gesamtkonzept Gepetto RouterNext.md` (v1.3)  
**Component:** `Gepetto.Services.Router`  
**Tag:** `v2.8.0`

**Key Results:**
- ✅ Platform-independent Router (Windows dev, Linux prod)
- ✅ Health Probes with TTL caching
- ✅ Engine Selection with failover chain
- ✅ Async Ollama Adapter
- ✅ 42/42 tests passing (100%)

**Details:** See `Gepetto/services/router/README.md`

---

### Phase 2.6 — UI Upgrade + Access Integration ✅ COMPLETE

**Spec:** `workspace/WP-2.6-UI-Upgrade.md` (v0.2.2)  
**Component:** `Gepetto.System.UI`  
**Status:** Tranche A COMPLETE

**Details:** See WP-2.6 spec for tranche breakdown

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED (nach 2.9.1)

**Spec:** `workspace/WP-2.5-Git-Service.md` (v0.3.0)  
**Component:** `Gepetto.Services.Git`

**Essence:** Logical Repo IDs (ai, spark), externe KIs = read-only, Pre-Approve Gates, `--no-verify` Standard

**Implementation:** Nach Phase 2.9.1

---

## 4. Component Status

| Component           | Version | Status             | Test Coverage |
|--------------------|---------|--------------------|---------------|
| **Router vNext**   | **v1.0.0**  | ✅ **Phase 2.8 Complete** | **42/42 (100%)** |
| **Access Service** | **v1.4.2**  | 🟢 **Production-Ready** | **177/177 (100%)** |
| **UI (Workbench)** | **v0.6.0**  | 🟡 **Phase 2.9.1 In Progress** | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

**Stable Components:** Gateway (v1.11.5), CORDIS (v2.1.0), Ollama (v0.13.1)

---

## 5. Open Topics

**Deferred to Phase 3:** Token Estimation, Builder Update, Log-Rotation, Network Config

**From Tranche A:**
- zones.yaml Review (deny vs require_confirmation granularity)
- MCP Feedback Loop (access_get_pending_status tool) - nice-to-have for Tranche B

---

## 6. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete (Not viable) |
| 2.4 | Access Service (Filesystem Governance) | ✅ Complete |
| 2.6 | UI Upgrade + Access Integration | ✅ Tranche A Complete |
| 2.8 | Router vNext (Platform-Independent) | ✅ Complete |
| 2.9 | UI-Separation + Unified Launcher | ✅ **COMPLETE** |
| **2.9.1** | **UI Refactoring & Governance Consolidation** | 🟡 **IN PROGRESS** |
| 2.5 | Git Service (VCS Governance) | 🟡 Spec Approved (after 2.9.1) |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Next Steps

**Phase 2.9.1 — UI Refactoring & Governance Consolidation:**

1. **WP-1:** Router Vereinfachung
   - Legacy Fallback entfernen
   - "vNext" → "Router" umbenennen
   - Caddy `/fallback/*` Route entfernen

2. **WP-2:** Governance Tab Konsolidierung
   - Pending Tab eliminieren
   - OPS → Governance umbenennen
   - Session + Write Requests vereinen
   - Visuelle Priorisierung: Pending → Sessions → Workspace

3. **WP-3:** Chat Persistenz
   - localStorage für Chat-Verlauf
   - Überlebt Tab-Wechsel + Browser-Restart
   - "New Chat" löscht Verlauf

4. **WP-4:** Cleanup
   - "➤ Pending" Button entfernen
   - Tote Referenzen aufräumen

**Danach:**
- Phase 2.5: Git Service Implementation
- Phase 3: Epoptis (Observability)

---

## 8. Recent Activity

**2026-01-24 — Phase 2.9.1 Konzept APPROVED (6-Augen Review):**
- Spec: `workspace/2.9.1_UI_Refactoring_Governance_Consolidation.md` (v1.0.0)
- Review: Claude Opus 4.5 + ChatGPT (6-Eyes)
- Impact: **UI Consolidation + Governance-Zentralisierung**
- Entscheidungen:
  - "Ops" → "Governance" (Entscheidungsautorität)
  - Pending Tab eliminieren (alles in Governance)
  - Chat-Persistenz via localStorage
  - Legacy Router komplett entfernen
  - Streaming NICHT in dieser Phase
- Invarianten festgezurrt: Scope-Freeze ab WP-1 Start
- Branch: `feature/phase-2.9.1-ui-refactoring`

**2026-01-24 — Phase 2.9 COMPLETE:**
- All 6 Work Packages shipped
- Tag: `v2.9.0`
- Branch merged to master
- Caddy Single Entry-Point operational
- PowerShell Launcher functional

**2026-01-06 — Phase 2.8 COMPLETE:**
- Router vNext fully operational
- 42/42 tests passing
- Platform Independence proven

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-01-24
