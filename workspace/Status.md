# Gepetto OS — Status Overview

**Version:** v4.23.0  
**Date:** 2025-12-31  
**Focus:** Phase 2.6.1 Tranche A **COMPLETE** — All WPs done, Tranche B planning next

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
**Path:** `Gepetto/System/ui/` (migriert von `spark/ui/`)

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
| **WP-D Paket 1** | **Global Header + Status Polling** | ✅ **COMPLETE** |
| **WP-D Paket 2** | **Chat Panel Refactor + Quick Polish** | ✅ **COMPLETE** |
| **WP-D Paket 3** | **Pending Panel + Multi-Process State-Sync** | ✅ **COMPLETE** |
| **WP-D** | **Chat Panel Refactoring (Full)** | ✅ **COMPLETE** |
| **WP-E** | **MCP Validation (Claude Desktop)** | ✅ **COMPLETE** |
| **WP-F** | **Integration + Validation** | ✅ **COMPLETE** |

**WP-A Milestone (2025-12-15):**
- UI Migration: `spark/ui/` → `Gepetto/System/ui/`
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

**WP-D Paket 1 Milestone (2025-12-30):**
- Global Header: 3 status indicators (Router, Access, Pending badge)
- Status Polling: 30s Health + 10s Pending baseline
- Badge Logic: Hidden when 0, shows "200+" when limit reached
- Tab Visibility: No poll when tab hidden
- Commit: feat(ui) phase 1 global header

**WP-D Paket 2 Milestone (2025-12-30):**
- Legacy Wrapper Removal: ~300 LOC cleanup (RouterClient error eliminated)
- ChatPanel Implementation: 374 LOC
  - Model dropdown with conditional optgroups (7 models)
  - Send/Enter/Shift+Enter handling
  - Message bubbles (user/assistant/system)
  - Copy button + telemetry display (⏱️ time, 🎫 tokens, 🔧 engine)
  - New Chat + Pending shortcut (with pre-refresh)
  - Event leak prevention (bound handlers)
- Chat Panel CSS: 207 LOC inline (extraction deferred to separate commit)
- 4 ChatGPT Corrections Applied:
  1. System-bubble UI-only (no LLM history pollution)
  2. Pending shortcut via serviceHub.getPanel() (safety)
  3. Model optgroups conditional on backend fields
  4. Enter handling via keydown (not keypress)
- Quick Polish (ChatGPT feedback):
  - Logging only on status change (reduce console spam)
  - Pending poll skip when Access offline (no failed request spam)
  - PendingPanel fast-poll guarded (only when Access online)
  - Export lastAccessStatus as read-only global (for panel guards)
- Stats: +674/-461 = +213 net LOC
- Tests: Browser smoke tested (all features functional)
- Console: Spam reduced from 6 logs/10s to 2 logs/30s
- Tag: v2.6.1-paket-2
- Commit: 3737a39 feat(ui) phase 2 chat panel + quick polish

**WP-D Paket 2 Status:** ✅ **COMPLETE** (Chat functional, console clean, ready for Paket 3)

**WP-D Paket 3 Milestone (2025-12-31):**
- Pending Panel Implementation: List/Approve/Reject/Preview (432 LOC)
  - Card layout, diff-aware auto-refresh, event delegation
  - Modal preview, approve/reject workflow, toast feedback
- Pending Panel CSS: 310 LOC inline
- Multi-Process State-Sync Fix:
  - Problem: MCP (short-lived) writes JSONL, HTTP (long-lived) has stale state
  - Solution: ConfirmationHub.reload() + hub.reload() in 3 handlers
  - Design: Fail-soft (warnings, empty state fallback)
- Header-Fallback: X-Client-Id OR X-Access-Client-Id (compat)
- Same-Origin CORS: access.baseUrl = ''
- Known Issue (deferred): Data-Mapping shows "Invalid Date/n/A"
- Integration Test: MCP write → UI shows instantly → Approve → file written
- Tag: v2.6.1-wp-d-p3-accessfix
- Commits: 24c69d7 (feat), 9d11e1e (chore uvicorn)

**WP-D Paket 3 Status:** ✅ **COMPLETE** (Pending workflow functional, multi-process sync solved)

**WP-D Post-Commit Fixes (2025-12-31):**
- Fix: Pending panel data mapping (created_at, action, path)
  - Problem: Field names mismatch (timestamp/operation/target_path vs created_at/action/path)
  - Solution: Update card rendering with fallbacks, humanizeOperation() supports both formats
  - Result: "Invalid Date" and "undefined" display issues resolved
- Chore: Extract inline CSS to css/styles.css
  - Moved 652 lines from <style> block to separate stylesheet
  - No functional changes, pure code organization
- Tag: v2.6.1-wp-d-complete
- Commits: df657d0 (fix), 0360ad2 (chore)

**WP-D Status:** ✅ **COMPLETE** (All 3 Pakets + Post-Commit Fixes done, no known issues)

**WP-E Milestone (2025-12-31):**
- MCP Server Discovery: Claude Desktop sees 6 gepetto-access tools
- Read Operations: List, Preview, Multiple Files all functional
- Write → Pending → Approve: Full workflow validated
  - Write creates pending request (req_15a5efb465ae)
  - UI shows request instantly (multi-process state-sync works)
  - Approve → file written with correct content
  - Reject → file NOT created (verified)
- Known Issue: No feedback loop (Claude doesn't get approve/reject notification)
- Config: stdio mode (not HTTP), client_id=claude_desktop
- Documentation: WP-E-MCP-Validation-Results.md
- Tag: v2.6.1-wp-e-complete
- Duration: ~2h validation

**WP-E Status:** ✅ **COMPLETE** (Core MCP workflow proven, Known Issue documented)

**WP-F Milestone (2025-12-31):**
- Integration Test: All 14 Acceptance Criteria validated (with adjusted scope)
- UI Functional: Chat Panel + Pending Panel operational
- MCP Integration: Read/Write via access_* tools (no UI panel)
- Cross-Component: UI ↔ Access ↔ Router ↔ MCP verified
- Regression Check: No breaking changes detected
- **Scope Adjustment:** Workspace Panel UI deferred to Refactoring (MCP file access works)
- Tag: v2.6.1-tranche-a-complete

**WP-F Status:** ✅ **COMPLETE** (Tranche A shippable, Workspace UI deferred to future iteration)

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
| **UI Upgrade**     | **v0.5.0**  | ✅ **Tranche A Complete** | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

**Stable Components:** Gateway (v1.11.5), CORDIS (v2.1.0), Spark Router (v2.3.2), Ollama (v0.13.1)

---

## 5. Open Topics

**All open topics deferred to Phase 3** (Token Estimation, Builder Update, Log-Rotation, Network Config)

**New (Tranche A):**
- zones.yaml Review (deny vs require_confirmation granularity, /docs/ zone?)
- Workspace Panel UI (Folder Tree, File Viewer) - deferred to Refactoring
- MCP Feedback Loop (access_get_pending_status tool) - nice-to-have for Tranche B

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
4. ✅ **WP-D Paket 1 Complete:** Global Header + Status Polling
5. ✅ **WP-D Paket 2 Complete:** Chat Panel Refactor + Quick Polish
6. ✅ **WP-D Complete:** Chat Panel + Pending Panel + Post-Commit Fixes
7. ✅ **WP-E Complete:** MCP Validation (Claude Desktop)
8. ✅ **WP-F Complete:** Integration + 14 Acceptance Criteria (adjusted scope)
9. ✅ **Tranche A COMPLETE:** All WPs done, system functional

**Phase 2.5 — Git Service (AFTER 2.6):**
1. Implementation nutzt etablierte UI-Plugin-Patterns aus 2.6
2. Git Service wird einfacher Service-Adapter

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-31
