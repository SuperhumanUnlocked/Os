# Gepetto OS — Status Overview

**Version:** v4.26.0  
**Date:** 2026-01-06  
**Focus:** Phase 2.8 Sprint 1 **COMPLETE** - Health Probe System + Platform Independence Proven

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
   LLM-Ausführung, Router vNext (Phase 2.8), UI, direkte Browser-Interaktion  
   🟢 Status: Router vNext Sprint 1 COMPLETE (Health Probes + Platform Independence proven)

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

### Phase 2.8 — Router vNext (Platform-Independent) 🟡 IN PROGRESS

**Spec:** `workspace/2.8 Gesamtkonzept Gepetto RouterNext.md` (v1.3)  
**Component:** `Gepetto.Services.Router`  
**Branch:** `feature/phase-2.8-router-vnext`  
**Status:** Sprint 1 COMPLETE (Health Probes functional), Sprint 2 in Planning

**Ziel:** Platform-independent LLM routing service - works on Windows (dev) and Linux (Spark deployment).

**Sprint 0 - Foundation ✅ COMPLETE (2026-01-06)**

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

**Sprint 2 - Engine Selection + Ollama Adapter (NEXT):**
- Engine Selection Logic (request.engine → backend routing + fallback)
- Ollama Adapter (/api/generate calls, non-streaming)
- Integration with /api/chat endpoint
- Real chat completion functionality

**Details:** See `Gepetto/services/router/README.md` for complete documentation

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED (nach 2.8)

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
| **Access Service** | **v1.4.2**  | 🟢 **Production-Ready** | **177/177 (100%)** |
| **UI Upgrade**     | **v0.5.0**  | ✅ **Tranche A Complete** | N/A |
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
| **2.8** | **Router vNext (Platform-Independent)** | 🟡 **Sprint 1 COMPLETE** |
| **2.5** | **Git Service (VCS Governance)** | 🟡 **Spec Approved (after 2.8)** |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Next Steps

**Phase 2.8 — Router vNext Sprint 1:** ✅ **COMPLETE** (Health Probes + Platform Independence)

**Phase 2.8 — Router vNext Sprint 2 (NEXT):**
1. Engine Selection Logic (core/engine.py) - request.engine → backend routing + fallback
2. Ollama Adapter (adapters/ollama.py) - /api/generate calls, non-streaming
3. Integration with /api/chat endpoint - real completions (not placeholder)
4. End-to-end chat workflow tests

**Phase 2.6.2 — Tranche B (AFTER 2.8):**
1. Multi-Model Support (Router enhancements)
2. External LLM Relay (ChatGPT, Claude integration)
3. MCP Feedback Loop (notify client after approve/reject)

**Phase 2.5 — Git Service (AFTER 2.6.2):**
1. Implementation nutzt etablierte UI-Plugin-Patterns aus 2.6
2. Git Service wird einfacher Service-Adapter

---

## 8. Recent Activity

**2026-01-06 — Router vNext Sprint 1 COMPLETE:**
- Commit: `feat(router): Sprint 1 Health Probe System complete`
- Branch: `feature/phase-2.8-router-vnext`
- Tests: 20/20 passed (100% - 7 config + 5 API + 8 health)
- Smoke Test: ✅ PASSED (live Ollama on Spark via network)
- Impact: **Platform Independence PROVEN** - Router on Windows controls Spark Ollama
- Implementation: Async probes, timeout/retry, TTL cache, parallel gathering
- Network: Health probes work over LAN (192.168.50.197:11434)
- Python 3.14: datetime.now(UTC) instead of deprecated utcnow()
- Architecture: Lazy imports prevent circular dependencies
- Next: Sprint 2 - Engine Selection + Ollama Adapter + Real Chat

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
**Last Updated:** 2026-01-06
