# Gepetto OS — Status Overview

**Version:** v4.18.0  
**Date:** 2025-12-29  
**Focus:** Phase 2.6.1 Tranche A — WP-D (Chat Panel Refactoring)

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
   LLM-Ausführung, Router, UI, direkte Browser-Interaktion  
   🟢 Status: Stable (Phase 2.3 COMPLETE, Ollama-only)

4. **System Services (Phase 2.4+)**  
   Access Service (Filesystem), Git Service (VCS)  
   🟢 Status: Access Service Production-Ready, Git Service Spec Approved

---

## 3. Current Phase Status

### Phase 2.4 — Access Service ✅ COMPLETE

**Spec:** `workspace/WP-2.4-Access-Service.md` (v0.5.0)  
**Component:** `Gepetto.Services.Access`  
**Status:** Production-Ready (2025-12-13)  
**Test Coverage:** 120/121 (99.2%)

**Key Features:**
- Variabler Workspace-Root (UI-ready)
- Drei Client-Typen: `external`, `local_remote`, `admin`
- Session-basierte Lesebestätigung für externe KIs
- Schreibbestätigung für alle Clients (IMMER pending via MCP!)
- IP-Whitelist für Spark-Zugriff
- Governance-Grade Integrity (payload_hash + target_pre_hash)

**Adapters:**
- MCP: 4 Read-Tools + 2 Write-Tools (pending)
- HTTP: IP Allowlist + Client-ID Binding
- Admin CLI: 8 Commands (list, approve, reject, cleanup, sessions)

**Details:** See WP-2.4 spec for milestone breakdown

---

### Phase 2.6 — UI Upgrade + Access Integration 🟡 IN PROGRESS

**Spec:** `workspace/WP-2.6-UI-Upgrade.md` (v0.2.2)  
**Component:** `Gepetto.System.UI`  
**Path:** `Gepetto/system/ui/` (migriert von `spark/ui/`)

**Ziel:** Service-orientierte Arbeitsumgebung mit zentralem Approval Point für Schreiboperationen.

**Tranche-Strategie:**

| Tranche | Scope | Status |
|---------|-------|--------|
| **A (2.6.1)** | Foundation + Access Integration + UI Approvals | 🟡 **IN PROGRESS** |
| B (2.6.2) | Multi-Model + External LLM Relay | Backlog |
| C (2.6.3) | Orchestration + Sandbox Pattern | Backlog |

**Tranche A (2.6.1) Work Packages:**

| WP | Scope | Status |
|----|-------|--------|
| **WP-A** | **UI Migration + IST-Analyse** | ✅ **COMPLETE** |
| **WP-B** | **Config Externalization + Router Client** | ✅ **COMPLETE** |
| **WP-C** | **Access Service Integration + Ops Endpoints** | ✅ **COMPLETE** |
| WP-D | Chat Panel Refactoring | ⏳ **NEXT** |
| WP-E | MCP Validation (Claude Desktop) | ⏳ Pending |
| WP-F | Integration + Validation | ⏳ Pending |

**WP-A Milestone (2025-12-15):**
- UI Migration: `spark/ui/` → `Gepetto/system/ui/`
- IST-Analyse: Single-file app (617 lines), inline CSS/JS
- Reality-Check Gate: Hardcoded API base (resolved in WP-B)

**WP-B Milestone (2025-12-29):**
- Config externalization: `config.js` (clientId, router baseUrl)
- Router Client: `listModels()`, `health()`, `chat()` with correlation ID
- Code Audit: All `fetch()` calls replaced, `API_BASE` removed

**WP-C1.2 Phase 1 Milestone (2025-12-29):**
- Ops Read Endpoints: GET `/ops/pending` (list + detail)
- Security: Server-side filtering, 404 on not-visible, metadata-only
- Tests: 5 new (16 total HTTP adapter)
- Commits: da28b79 (fixtures), 49f82be (feature)

**WP-C1.2 Phase 2 Milestone (2025-12-29):**
- Ops Action Endpoints: POST `/ops/pending/{id}/approve`, `/ops/pending/{id}/reject`
- Security Gates: Visibility → Authorization → Actor≠Actor (ChatGPT-reviewed)
- Helper Functions: 3 separate (extract, visibility, authorization)
- Audit: ALL outcomes (404, 403, success, error)
- Tests: 12 new (28 total HTTP adapter passing)
- Commit: feat(access) ops action endpoints

**WP-C Status:** ✅ **COMPLETE** (Read + Action Endpoints done)

**Key Decisions (v0.2.2):**
- **Same-Origin:** UI wird von Access Service ausgeliefert (keine CORS)
- **UI Approvals:** Approve/Reject Buttons im Pending Center (nicht CLI-only)
- **Ops Endpoints:** `/ops/pending`, `/ops/audit`, `approve`, `reject`
- **Serverseitige Filterung:** `ops.visible_client_ids` + `ops.approve_client_ids` in service.yaml
- **Security Gate:** Nur `gepetto_ui` darf approven (Requesting Actor ≠ Approving Actor)
- **MCP:** Claude Desktop required, ChatGPT Desktop optional

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED (nach 2.6)

**Spec:** `workspace/WP-2.5-Git-Service.md` (v0.3.0)  
**Component:** `Gepetto.Services.Git`

**Essence:** Logical Repo IDs (ai, spark), externe KIs = read-only, Pre-Approve Gates, `--no-verify` Standard

**Implementation:** Nach Phase 2.6 (nutzt UI-Plugin-Architektur)

---

### Phase 2.3.1 — Local LLM UX ✅ COMPLETE

**Key Result:** Engine-Auswahl, Enter=Send, Token/Zeit-Anzeige, Copy-Button  
**Tag:** `v2.3.1`

---

### Phase 2.3.2 — Backend Experiment (TensorRT-LLM) ✅ COMPLETE

**Key Result:** TensorRT-LLM nicht viable (3.6 tok/s vs Ollama 11.7 tok/s)  
**Decision:** Ollama-only stack  
**Tag:** `v2.3.2`

---

### Phase 2.2 — Backend Orchestration ✅ COMPLETE

**Key Result:** BackendRegistry + BackendClient Protocol, 6 Ollama engines (16B–72B)  
**Tag:** `v2.2.5`

---

## 4. Component Status

| Component           | Version | Status             | Test Coverage |
|--------------------|---------|--------------------|---------------|
| **Access Service** | **v1.4.1**  | 🟢 **Production-Ready** | **133/134 (99.3%)** |
| **UI Upgrade**     | v0.4.1  | 🟡 **WP-C Complete, WP-D Next** | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

**Stable Components:** Gateway (v1.11.5), CORDIS (v2.1.0), Spark Router (v2.3.2), Ollama (v0.13.1)

---

## 5. Open Topics

**All open topics deferred to Phase 3** (Token Estimation, Builder Update, Log-Rotation, Network Config)

---

## 6. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete (Not viable) |
| **2.4** | **Access Service (Filesystem Governance)** | ✅ **COMPLETE** |
| **2.6** | **UI Upgrade + Access Integration** | 🟡 **IN PROGRESS** |
| **2.5** | **Git Service (VCS Governance)** | 🟡 **Spec Approved (after 2.6)** |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Next Steps

**Phase 2.6.1 — Tranche A (IN PROGRESS):**
1. ✅ **WP-A Complete:** UI Migration + IST-Analyse
2. ✅ **WP-B Complete:** Config Externalization + Router Client
3. ✅ **WP-C Complete:** Access Service Integration + Ops Endpoints (Read + Action)
4. ⏳ **WP-D NEXT:** Chat Panel Refactoring als Plugin
5. **WP-E:** MCP Validation (Claude Desktop)
6. **WP-F:** Integration + 14 Acceptance Criteria

**Phase 2.5 — Git Service (AFTER 2.6):**
1. Implementation nutzt etablierte UI-Plugin-Patterns aus 2.6
2. Git Service wird einfacher Service-Adapter

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-29