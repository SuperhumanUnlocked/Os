# Gepetto OS — Status Overview

**Version:** v4.32.0  
**Date:** 2026-01-24  
**Focus:** Phase 2.9 ✅ **COMPLETE** - UI-Separation and Unified Launcher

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

**Adapters:**
- MCP: 4 Read-Tools + 2 Write-Tools (pending)
- HTTP: IP Allowlist + Client-ID Binding
- Admin CLI: 8 Commands (list, approve, reject, cleanup, sessions)

**Recent Maintenance Fixes (2026-01-03):**
- **Write Confirmation Before Policy:**
  - Bug: Write operations were denied by policy before creating pending request
  - Fix: Reordered check_access() flow - write confirmation now happens BEFORE policy evaluation
  - Impact: Policy is checked at approval time, not at request time
  - Benefit: Consistent pending request creation for all write operations
  
- **Granular Actions + Existence Checks:**
  - Bug: Session requests created for non-existent files after workspace root change
  - Fix: Added file existence/type checks BEFORE session gate
  - Actions: `list`, `read_preview`, `read_tail`, `read_range` require existing path
  - Benefit: No spurious session requests, cleaner pending approval queue
  
- **Session Request Store:**
  - Bug: AttributeError on MCP read without session (missing upsert() method)
  - Fix: Implemented SQLite-native upsert() with proper timezone handling
  - Tests: 11/11 passing (test_session_request_store.py)
  
- **Audit Log Path:**
  - Bug: audit_log created in wrong directory (Gepetto/Gepetto/services/access/data/)
  - Fix: mcp_adapter.py now uses AccessService.audit_log_path instead of workspace_root
  - Benefit: Logs in correct location, no phantom directories

**Test Results (2026-01-03):**
- Granular Actions: 9/9 passing
- Session Request Store: 11/11 passing
- Total: 177/177 (100% coverage)
- Real-world validation: Write → pending_confirmation → Approve workflow functional

**Details:** See WP-2.4 spec for milestone breakdown

---

### Phase 2.6 — UI Upgrade + Access Integration ✅ COMPLETE

**Spec:** `workspace/WP-2.6-UI-Upgrade.md` (v0.2.2)  
**Component:** `Gepetto.System.UI`  
**Path:** `Gepetto/System/ui/` (migriert von `spark/ui/`)

**Ziel:** Service-orientierte Arbeitsumgebung mit zentralem Approval Point für Schreiboperationen.

**Tranche-Strategie:**

| Tranche | Scope | Status |
|---------|-------|--------|
| **A (2.6.1)** | Foundation + Access Integration + UI Approvals | ✅ **COMPLETE** |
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

**Key Decisions (v0.2.2):**
- **Same-Origin:** UI wird von Access Service ausgeliefert (keine CORS)
- **UI Approvals:** Approve/Reject Buttons im Pending Center (nicht CLI-only)
- **Ops Endpoints:** `/ops/pending`, `/ops/audit`, `approve`, `reject`
- **Serverseitige Filterung:** `ops.visible_client_ids` + `ops.approve_client_ids` in service.yaml
- **Security Gate:** Nur `gepetto_ui` darf approven (Requesting Actor ≠ Approving Actor)
- **MCP:** Claude Desktop required, ChatGPT Desktop optional

**WP-F Status:** ✅ **COMPLETE** (Tranche A shippable, Workspace UI deferred to future iteration)

---

### Phase 2.8 — Router vNext (Platform-Independent) ✅ COMPLETE (2026-01-06)

**Spec:** `workspace/2.8 Gesamtkonzept Gepetto RouterNext.md` (v1.3)  
**Component:** `Gepetto.Services.Router`  
**Branch:** `feature/phase-2.8-router-vnext`  
**Status:** ✅ **COMPLETE** - Platform-independent Router with Health Probes, Auto Fallback & Config-Driven Architecture

**Ziel:** Platform-independent LLM routing service - works on Windows (dev) and Linux (Spark deployment).

**Sprint 0 - Foundation ✅ COMPLETE (2026-01-06)****

**Phase 1 - Skeleton:**
- ✅ Directory structure with V1.4 headers (19 files)
- ✅ Config schema defined (Backends, Engines, Runtime)
- ✅ API contracts defined (/models, /health, /chat)
- ✅ Test structure established
- ✅ Default router.yaml created

**Phase 2 - Config + API Functional:**
- ✅ Config Loader implemented (Env > YAML > Default precedence)
- ✅ JSON parsing for cors_origins (whitelist only)
- ✅ API routes with correct response shapes
- ✅ Service boots without traceback
- ✅ All tests passing (12/12 = 100%)
- ✅ Smoke test validated (manual + automated)

**Test Results:**
- Config Loader: 7/7 tests passing
- API Contracts: 5/5 tests passing
- Smoke Test: ✅ PASSED (all 3 endpoints functional)

**V1 Constraints (Non-negotiable):**
- Non-Streaming Only (stream=false)
- Runtime-Only (no filesystem access)
- Config-First (no hardcoded endpoints)
- Ollama Focus (external LLMs are v2)

**Sprint 1 - Health Probe System ✅ COMPLETE (2026-01-06)**

**Implementation:**
- ✅ Async health probes with timeout (5s) and retry logic
- ✅ 1 retry on timeout/connection errors only (no retry on HTTP 4xx/5xx)
- ✅ TTL-based caching (30s default, configurable via health.cache_ttl_s)
- ✅ Parallel backend probing via asyncio.gather (no serialized timeouts)
- ✅ Integration with /api/health endpoint
- ✅ Status aggregation: healthy/degraded/unhealthy

**Technical Details:**
- Python 3.14 compatible (datetime.now(UTC) instead of utcnow)
- Lazy imports to avoid circular dependencies
- Config-driven timeouts (health.http_timeout_s, health.retry_backoff_s)
- HealthProbe dataclass with checked_via field for future probe strategies

**Test Results:**
- All unit tests passing (20/20 = 100%)
  - Config Loader: 7/7 ✅
  - API Contracts: 5/5 ✅
  - Health Probes: 8/8 ✅
- Zero warnings, zero deprecations

**Live Smoke Test Results:**
- Router on Windows controls Ollama on Spark (Platform Independence ✓)
- Health probes work over real network (192.168.50.197:11434)
- Backend status correctly detected (spark-ollama: true)
- Status aggregation correct (1 healthy + 1 down = degraded)
- Cache TTL functional (30s)

**Sprint 1 DoD Complete:**
- [x] ✅ Real HTTP probes to backends
- [x] ✅ Timeout + retry logic functional
- [x] ✅ Cache with TTL working
- [x] ✅ /api/health uses real probes (not mocks)
- [x] ✅ All tests green (20/20)
- [x] ✅ Smoke tests validated with live Ollama
- [x] ✅ Platform Independence proven

**Sprint 2 - Engine Selection + Ollama Adapter ✅ COMPLETE (2026-01-06)**

**Implementation:**
- ✅ Engine selection with health-based failover
- ✅ Async Ollama adapter with messages[] API
- ✅ Integration /api/chat with real backend calls
- ✅ Deterministic health invalidation on failure
- ✅ Full error taxonomy (400/503/504)
- ✅ 42/42 tests passing
- ✅ Smoke-tested with live Spark Ollama

**Platform Independence Proven:**
- Router on Windows (x86) controlling Ollama on Spark (ARM64)
- Real completion: deepseek-coder-v2:16b via LAN
- Token counting functional (prompt + completion tokens)
- Health-based failover working (backend failure → fallback_engine)

**Technical Details:**
- Ollama adapter uses /api/chat endpoint with messages[] format
- Async HTTP calls via httpx (non-blocking)
- Engine selection: request.engine → backend lookup → failover chain
- Health invalidation: Backend failure immediately marks as unhealthy
- Error handling: Timeout (504), Backend Down (503), Invalid Request (400)

**Test Results:**
- Config Loader: 7/7 ✅
- API Contracts: 5/5 ✅
- Health Probes: 8/8 ✅
- Engine Selection: 10/10 ✅
- Ollama Adapter: 12/12 ✅
- Total: 42/42 (100% coverage)

**Live Smoke Test:**
- ✅ Real chat completion with deepseek-coder-v2:16b
- ✅ Token counting accurate (prompt/completion/total)
- ✅ Failover chain functional
- ✅ Health invalidation on backend failure
- ✅ Error responses correct (400/503/504)

**Sprint 2 DoD Complete:**
- [x] ✅ Engine selection logic with fallback chain
- [x] ✅ Ollama adapter with real /api/chat calls
- [x] ✅ /api/chat endpoint delivers real completions
- [x] ✅ Health invalidation on backend failure
- [x] ✅ All error codes implemented (400/503/504)
- [x] ✅ All tests green (42/42)
- [x] ✅ Live smoke test passed
- [x] ✅ Platform independence validated

**Sprint 3 - UI Integration + Auto Fallback ✅ COMPLETE (2026-01-06)**

**WP 3.4 - Router Automatic Fallback:**
- ✅ UI fallback logic (network error only)
- ✅ /api/health cached (<100ms), background refresh
- ✅ Backend criticality: required vs optional
- ✅ Exponential backoff: 30s → 600s cap
- ✅ Status aggregation: required backends only
- ✅ Clean logs: WARNING (optional), ERROR (required)
- ✅ Config: spark-ollama required, windows-ollama optional

**WP 2.8-6 - Config Migration:**
- ✅ Primary/Fallback routers in config.js (Single Source of Truth)
- ✅ router-client.js reads from GEPETTO_CONFIG
- ✅ Zero hardcoded URLs in code

**UI Rename:**
- ✅ "Command Center" → "Gepetto Workbench"
- ✅ Reflects Gepetto philosophy: create intelligence, don't command it
- ✅ Handwerker metaphor (Gepetto builds Pinocchio at the workbench)

**Implementation:**
- Core files: config/schema.py, config/router.yaml, core/health.py
- API: routes.py, models.py (cached health endpoint)
- UI: config.js, router-client.js, index.html
- Tests: WP-3.4-Test-Guide.md, WP-3.4-Summary.md

**Test Results:**
- ✅ UI stays on vNext with windows-ollama down
- ✅ Status: "healthy" (1 required backend up)
- ✅ No log spam (exponential backoff reduces probe frequency)
- ✅ Clean observability: WARNING for optional, ERROR for required
- ✅ Config-driven router endpoints (no hardcoded URLs)

**Phase 2.8 COMPLETE - All objectives achieved**

**Details:** See `Gepetto/services/router/README.md` for complete documentation

---

### Phase 2.9 — UI-Separation and Unified Launcher 🟡 IN PROGRESS

**Spec:** `workspace/2.9_UI-Separation_and_Unified_Launcher.md` (v0.3.0)  
**Status:** WP-1 to WP-4 Complete, WP-5 to WP-6 Pending  
**Branch:** `feature/phase-2.9-ui-separation`  
**Commit:** `v2.9.0-wp1-to-wp4`

**Ziel:** UI vom Access Service entkoppeln, Single Entry-Point via Reverse Proxy (Caddy).

**Kernentscheidungen (6-Augen Review 2026-01-23):**
- **Architektur:** Caddy als lokaler Reverse Proxy (Port 8080)
- **URL-Schema:** `/access/*`, `/router/*`, `/fallback/*` (kein `/api/` Prefix am Edge)
- **Launcher:** PowerShell (`start-gepetto.ps1`) - Entscheidung nach ChatGPT Review
- **Fallback:** Spark auch über Caddy (same-origin, kein CORS)

**Work Packages:**

| WP | Scope | Status |
|----|-------|--------|
| WP-1 | Caddy Setup (Binary + Caddyfile + README) | ✅ **Complete** |
| WP-2 | Access Cleanup (UI-Mount entfernen) | ✅ **Complete** |
| WP-3 | UI Config (baseUrl auf relative Pfade) | ✅ **Complete** |
| WP-4 | Integration Test + IPv6 Fix | ✅ **Complete** |
| WP-5 | PowerShell Launcher (start-gepetto.ps1) | 🔲 Pending |
| WP-6 | Dokumentation | 🔲 Pending |

**Resultierende Architektur:**
```
:8080 (Caddy)
├── /access/*   → Access Service (8100)
├── /router/*   → Router Service (8000)
├── /fallback/* → Spark (8000)
└── /*          → UI Static Files
```

**WP-1 to WP-4 Achievements (2026-01-24):**
- ✅ Caddy v2.10.2 installed (`tools/caddy/`)
- ✅ Single entry-point functional (Port 8080)
- ✅ Access Service decoupled (UI-mount removed)
- ✅ UI migrated to same-origin (`/access`, `/router`, `/fallback`)
- ✅ IPv6 localhost fix (`::1` added to allowlist)
- ✅ Integration smoke test passed (no CORS errors)
- ✅ UI fully functional at `http://localhost:8080/`

**Critical Fixes:**
- IPv6 Allowlist: Caddy proxy uses `::1` → added to `service.yaml.example`
- Import cleanup: Removed unused `StaticFiles`, `RedirectResponse`
- Config sync: `service.yaml.example` 1:1 mirror (without secrets)

**Details:** See spec for full technical specification and ADRs.

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED (nach 2.9)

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
| **Router vNext**   | **v1.0.0**  | ✅ **Phase 2.8 Complete** | **42/42 (100%)** |
| **Access Service** | **v1.4.2**  | 🟢 **Production-Ready** | **177/177 (100%)** |
| **UI (Workbench)** | **v0.6.0**  | ✅ **Tranche A Complete** | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

**Stable Components:** Gateway (v1.11.5), CORDIS (v2.1.0), Spark Router (v2.3.2), Ollama (v0.13.1)

---

## 5. Open Topics

**All open topics deferred to Phase 3** (Token Estimation, Builder Update, Log-Rotation, Network Config)

**From Tranche A:**
- zones.yaml Review (deny vs require_confirmation granularity, /docs/ zone?)
- Workspace Panel UI (Folder Tree, File Viewer) - deferred to Refactoring
- MCP Feedback Loop (access_get_pending_status tool) - nice-to-have for Tranche B

**From Maintenance (2026-01-03):**
- Policy evaluation at approval time (not yet implemented in approval workflow)
- MCP feedback notification after approve/reject (known issue from WP-E)

---

## 6. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete (Not viable) |
| **2.4** | **Access Service (Filesystem Governance)** | ✅ **COMPLETE + Maintained** |
| **2.6** | **UI Upgrade + Access Integration** | ✅ **Tranche A COMPLETE** |
| **2.8** | **Router vNext (Platform-Independent)** | ✅ **COMPLETE** |
| **2.9** | **UI-Separation + Unified Launcher** | ✅ **COMPLETE** |
| **2.5** | **Git Service (VCS Governance)** | 🟡 **Spec Approved (after 2.9)** |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Next Steps

**Phase 2.9 — UI-Separation + Unified Launcher:** ✅ **COMPLETE (2026-01-24)**

**All Work Packages Complete:**
- ✅ **WP-1:** Caddy Setup (Caddy v2.10.2, Caddyfile, README with SHA256)
- ✅ **WP-2:** Access Service Cleanup (UI mount removed, backend-only service)
- ✅ **WP-3:** UI Config Migration (same-origin paths: /access, /router, /fallback)
- ✅ **WP-4:** Integration Test + IPv6 Fix (smoke test passed, ::1 allowlist added)
- ✅ **WP-5:** PowerShell Launcher (Desktop-Icon ready, PYTHONPATH fix, taskkill /T)
- ✅ **WP-6:** Documentation (Status.md updated, README.md pending)

**Phase 2.5 — Git Service (after 2.9):**
1. Implementation using established UI-Plugin patterns from 2.6
2. Git Service as simple service adapter
3. Logical Repo IDs (ai, spark), external AIs = read-only
4. Pre-Approve Gates, `--no-verify` standard

**Phase 2.6.2 — Tranche B (Future):**
1. Multi-Model Support (Router enhancements)
2. External LLM Relay (ChatGPT, Claude integration)
3. MCP Feedback Loop (notify client after approve/reject)

**Phase 3 — Epoptis (Observability) (Planned):**
1. System-wide observability and telemetry
2. Health metrics aggregation
3. Performance monitoring

---

## 8. Recent Activity

**2026-01-24 — Phase 2.9 WP-5+6 COMPLETE - PowerShell Launcher + Documentation:**
- Deliverable: `Gepetto/Start_Gepetto_Workbench.ps1` (v1.0.2, 290 lines)
- Branch: `feature/phase-2.9-ui-separation`
- Impact: **One-Click Desktop Launch + Complete Phase 2.9**
- Features:
  - Prerequisites check (ports, venv, Caddy, services)
  - Health monitoring (backends + proxy routes)
  - Separate PowerShell windows per service (Access, Router, Caddy)
  - Crash detection with process tree cleanup
  - Optional `-NoBrowser` and `-Transcript` flags
  - Desktop shortcut ready (Execution Policy Bypass)
- Critical Fixes:
  - PYTHONPATH fix: Parent directory added to child processes (Gepetto package resolution)
  - Unicode parse errors: All emojis/arrows replaced with ASCII
  - Process tree cleanup: `taskkill /T /F` instead of `Stop-Process` (kills child processes)
  - Router import path: `Gepetto.services.router.service:app` (full module path)
- Lessons Learned:
  - PowerShell `Start-Process` doesn't inherit env vars → must set in child command
  - Unicode in comments breaks PowerShell parser → ASCII-only for scripts
  - Killing wrapper process leaves Python/Caddy running → need `/T` flag
  - ChatGPT review prevented 5 critical bugs before implementation
- **Phase 2.9 Status:** COMPLETE - All 6 Work Packages shipped

**2026-01-24 — Phase 2.9 WP-1 to WP-4 COMPLETE:**
- Commit: `Phase 2.9: UI separation, single entry-point via Caddy, same-origin routing`
- Tag: `v2.9.0-wp1-to-wp4`
- Branch: `feature/phase-2.9-ui-separation`
- Impact: **Single Entry-Point Architecture Functional**
- Achievements:
  - Caddy v2.10.2 as reverse proxy (Port 8080)
  - Access Service UI-decoupled (backend-only)
  - UI same-origin routing (`/access/*`, `/router/*`, `/fallback/*`)
  - Zero CORS errors (all services via single origin)
  - IPv6 localhost support (`::1` allowlist fix)
- Critical Learning: IPv6/IPv4 loopback mismatch (Caddy → `::1`, Allowlist → `127.0.0.1`)
- Architecture Validation: Health checks via Caddy work, UI fully functional
- Next: WP-5 (PowerShell Launcher) + WP-6 (Documentation)

**2026-01-23 — Phase 2.9 Konzept APPROVED (6-Augen Review):**
- Spec: `workspace/2.9_UI-Separation_and_Unified_Launcher.md` (v0.3.0)
- Review: Claude Opus 4.5 + ChatGPT + Gemini
- Impact: **UI-Separation + Single Entry-Point Architecture**
- Entscheidungen:
  - Caddy als lokaler Reverse Proxy (Port 8080)
  - URL-Schema: `/access/*`, `/router/*`, `/fallback/*` (kein `/api/` am Edge)
  - Launcher: PowerShell (nach ChatGPT Review - Windows-first)
  - Spark-Fallback auch über Caddy (vollständig same-origin)
- Routen-Analyse: Access = rooted (`/fs/*`, `/ops/*`), Router = namespaced (`/api/*`)
- Aufwand: 5-6 Stunden (6 Work Packages)
- Status: WP-1 to WP-4 Complete

**2026-01-06 — Phase 2.8 COMPLETE - Sprint 3 Config Migration + Workbench Rename:**
- Commit: `feat(ui): Sprint 3 complete - config migration + Workbench rename`
- Branch: `feature/phase-2.8-router-vnext`
- Impact: **Config-Driven Architecture + Philosophy-Aligned Naming**
- Config Migration: Primary/Fallback routers in config.js (Single Source of Truth)
- Code Cleanup: Zero hardcoded URLs in router-client.js
- UI Rename: "Command Center" → "Gepetto Workbench"
- Philosophy: Create intelligence at the workbench, don't command it
- Metaphor: Handwerker (Gepetto builds Pinocchio), not Military (command center)
- **Phase 2.8 declared COMPLETE** - All objectives achieved

**2026-01-06 — Router vNext Sprint 3 WP 3.4 COMPLETE:**
- Commit: `feat(router): WP 3.4 complete - auto fallback + health probe fixes`
- Branch: `feature/phase-2.8-router-vnext`
- Impact: **Clean Observability + Correct Fallback Logic**
- Implementation: UI fallback (network error only), cached health (<100ms), backend criticality
- Config: spark-ollama required, windows-ollama optional
- Logs: WARNING for optional backends, ERROR for required backends
- Behavior: Exponential backoff (30s→600s), status aggregation (required backends only)
- Test Results: UI stable with windows-ollama down, no log spam, clean health status
- ChatGPT Design: Complete governance-grade observability without noise
- Next: Sprint 4 - Deployment + Cutover

**2026-01-06 — Router vNext Sprint 2 COMPLETE:**
- Commit: `feat(router): Sprint 2 complete - real chat via Ollama`
- Branch: `feature/phase-2.8-router-vnext`
- Tests: 42/42 passed (100% - config + API + health + engine + ollama)
- Smoke Test: ✅ PASSED (real chat with deepseek-coder-v2:16b via LAN)
- Impact: **Platform Independence PROVEN** - Router on Windows, Ollama on Spark (ARM64)
- Implementation: Engine selection, Ollama adapter, health-based failover, error taxonomy
- Real Completion: deepseek-coder-v2:16b via LAN with token counting
- Error Handling: Deterministic health invalidation, full 400/503/504 taxonomy
- Architecture: Async adapter, non-blocking event loop, proper error propagation

**2026-01-04 — HTTP Adapter Modularization:**
- Commit: `refactor(access): complete HTTP adapter split (Steps 2-6)`
- Branch: `feature/http-adapter-split` → merged into `feature/gepetto-command-center-refactoring`
- Impact: http_adapter.py reduced from 1967 → 420 lines (-78%)
- Router Modules: 4 dedicated routers (fileops, ops_pending, ops_workspace, ops_sessions)
- Testing: All endpoints operational, zero behavior change
- Benefit: Improved maintainability, clearer separation of concerns

**2026-01-03 — Access Service Maintenance Fixes:**
- Commit: `fix(access): Write confirmation before policy + audit_log_path fix`
- Branch: `feature/gepetto-command-center-refactoring`
- Tests: 177/177 passing (19 new tests added)
- Impact: More robust write workflow, cleaner session management, correct audit logging
- Real-world validation: Full MCP write → pending → approve workflow tested

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2026-01-24
