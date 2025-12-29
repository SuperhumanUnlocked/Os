# Gepetto OS — Status Overview

**Version:** v4.17.0  
**Date:** 2025-12-29  
**Focus:** Phase 2.6.1 Tranche A - WP-C IN PROGRESS (Ops Read Endpoints)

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
**Path:** `Gepetto/services/access/`

**Ziel:** Zentrale Governance-Schicht für alle Dateizugriffe auf den Workspace. MCP für Cloud-KIs (Claude, ChatGPT), HTTP für Spark-LLMs.

| WP | Scope | Status |
|----|-------|--------|
| ACCESS-1 | Core + Policy Engine + Session Manager | ✅ COMPLETE |
| ACCESS-2 | MCP Adapter | ✅ COMPLETE |
| ACCESS-3 | Confirmation Flow + CLI | ✅ COMPLETE |
| ACCESS-4 | HTTP Adapter + Spark Integration | ✅ COMPLETE |

**Key Features:**
- Variabler Workspace-Root (UI-ready)
- Drei Client-Typen: `external`, `local_remote`, `admin`
- Session-basierte Lesebestätigung für externe KIs
- Schreibbestätigung für alle Clients (IMMER pending via MCP!)
- IP-Whitelist für Spark-Zugriff
- Governance-Grade Integrity (payload_hash + target_pre_hash)

**ACCESS-1 Milestone (2025-12-12):**
- Core-Infrastruktur mit Session-Gate und Policy Engine
- 40 Unit/Integration Tests (100% passing)
- In-Memory Sessions, Zone-basierte Policies (10 Zones, 5 Clients)
- Fixes während Implementation: YAML-Header Kommentierung, flexible Imports

**ACCESS-2 Milestone (2025-12-12):**
- MCP Server mit FastMCP (stdio) für Claude Desktop
- 4 Read-Tools: `list`, `read_preview`, `read_tail`, `read_range`
- Session-basierte Read-Genehmigung (auto-activate in Phase 2.4)
- Zone-basierte Policy-Durchsetzung via PolicyEngine
- Audit Logging (MCP-sicher, kein stdout pollution)
- Live-Test mit Claude Desktop: ✅ Erfolgreich
- 73/73 Tests passing (1 skipped - symlink Admin-Rechte)

**ACCESS-3 Milestone (2025-12-13):**
- ConfirmationHub: Event-based State Machine mit JSONL persistence
- WriteExecutor: Clean execution layer mit Hub/Executor separation
- MCP Write-Tools: `access_write`, `access_append` (IMMER pending für MCP!)
- Admin CLI: 8 Commands (list, show, show-payload, show-context, approve, reject, cleanup, sessions)
- Governance-Grade Integrity: payload_hash + target_pre_hash verification
- 33 neue Tests (10 ConfirmationHub, 6 WriteExecutor, 6 CLI, 6 MCP, 5 Integration)
- **Security:** MCP = external channel → auch admin nur pending/denied, niemals direct execution

**ACCESS-4 Milestone (2025-12-13):**
- HTTP Adapter mit IP Allowlist + Client-ID Binding
- ✅ Smoke Test: Localhost + Network (Spark 192.168.50.197)
- ✅ Write Confirmation Flow validated
- ✅ Audit Trail mit client_ip tracking
- ⚠️ **Real-life validation pending via UI harness (Phase 2.6)**
- 9 HTTP Adapter Tests + 5 HTTP Integration Tests
- Config: service.yaml.example pattern (security)
- HTTP Integration Tests auf aktuelle APIs migriert

**Test-Maintenance Milestone (2025-12-13):**
- MCP Adapter Session-Tests vollständig repariert
- 6 Session-Tests restauriert, 4 Read-Tests gefixt, 1 Config-Fix
- **Final Test Status:** 120 passed, 1 skipped (121 total) ✅

**Phase 2.4 COMPLETE** — MCP + HTTP Adapters production-ready, awaiting real-world validation via UI.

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
| **WP-C** | **Access Service Integration + Ops Endpoints** | 🟡 **IN PROGRESS** |
| WP-D | Chat Panel Refactoring | ⏳ Pending |
| WP-E | MCP Validation (Claude Desktop) | ⏳ Pending |
| WP-F | Integration + Validation | ⏳ Pending |

**WP-A Milestone (2025-12-15):**
- UI kopiert: `spark/ui/` → `Gepetto/system/ui/`
- IST-Analyse komplett: Single-File Application (index.html, 617 Zeilen)
- Architecture Pattern: Inline CSS/JS, keine externen Dependencies
- API Calls dokumentiert: `/api/models`, `/api/health`, `/api/chat`
- Features identifiziert: Model Selection, Presets, Chat Display, Copy Button, Keyboard Shortcuts, Telemetry
- **Reality-Check Gate: 🔴 Spark-only assumption found**
  - Hardcoded API Base: `http://spark-509a.local:8000` (index.html:443)
  - Resolution: Deferred to WP-B (Config Externalization)

**WP-B Milestone (2025-12-29):**
- Config Externalization: `config.js` mit clientId + router baseUrl
- API Client Foundation: Unified request wrapper mit correlation ID support
- Router Client: `listModels()`, `health()`, `chat()` methods
- Correlation ID: Per user action (nicht per request)
- crypto.randomUUID() mit Math.random fallback
- Bootstrap: `main.js` mit config validation (minimal, kein Framework)
- Gate geschlossen: ✅ Keine hardcoded URLs außerhalb config.js
- **Testing:** Script-Reihenfolge, Headers, CORS, Error-Handling, Telemetry validated
- **Code Audit:** Alle `fetch()` Calls durch RouterClient ersetzt, `API_BASE` entfernt

**Key Decisions (v0.2.2):**
- **Same-Origin:** UI wird von Access Service ausgeliefert (keine CORS)
- **UI Approvals:** Approve/Reject Buttons im Pending Center (nicht CLI-only)
- **Ops Endpoints:** `/ops/pending`, `/ops/audit`, `approve`, `reject`
- **Serverseitige Filterung:** `ops.visible_client_ids` + `ops.approve_client_ids` in service.yaml
- **Security Gate:** Nur `gepetto_ui` darf approven (Requesting Actor ≠ Approving Actor)
- **MCP:** Claude Desktop required, ChatGPT Desktop optional

**Rationale:** UI einmal richtig modular → 2.5 Git Service wird painless Plugin

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED (nach 2.6)

**Spec:** `workspace/WP-2.5-Git-Service.md` (v0.3.0)  
**Component:** `Gepetto.Services.Git`  
**Path:** `Gepetto/services/git/`

**Ziel:** Zentrale Governance-Schicht für alle Git-Operationen auf Whitelist-Repos. MCP (read-only) für Cloud-KIs, HTTP für Spark-LLMs.

| WP | Scope | Status |
|----|-------|--------|
| GIT-1 | Core + Policy Engine + RepoState + Gates Config | ⏳ Pending |
| GIT-2 | MCP Adapter (Read-Only) | ⏳ Pending |
| GIT-3 | Pre-Approve Gates + Confirmation Flow | ⏳ Pending |
| GIT-4 | HTTP Adapter + Spark Integration | ⏳ Pending |

**Key Features:**
- Logical Repo IDs (`ai`, `spark`) statt freier Pfade
- **Externe KIs = Read-only** (status, log, diff – kein commit/push)
- Pre-Approve Gates (Always-on: Dateigröße, Binaries, Forbidden Paths)
- Approval Integrity via `staged_diff_hash`
- Remote-State Contract (fetch/timeout/failure handling)
- `--no-verify` als Standard (Gates + Human Review ersetzen Hooks)

**Implementation:** Nach Phase 2.6 (nutzt Service-Plugin-Architektur)

---

### Phase 2.3.1 — Local LLM UX ✅ COMPLETE

**Tag:** `v2.3.1`  
**Spec:** `workspace/Phase2.3_TechSpec.md`

| WP | Status |
|----|--------|
| UI-1: Engine-Auswahl & Model-Labels | ✅ |
| UI-2: Enter = senden, Shift+Enter = Zeile | ✅ |
| UI-3: Token & Zeit-Anzeige | ✅ |
| UI-4: Copy-Button | ✅ |

---

### Phase 2.3.2 — Backend Experiment (TensorRT-LLM) ✅ COMPLETE

**Tag:** `v2.3.2`  
**Ergebnis:** TensorRT-LLM auf DGX Spark (GB10) liefert **keine Performancevorteile gegenüber Ollama**.  
Ollama bleibt das **einzige aktive lokale Backend**.

**Benchmark-Ergebnis (Qwen2.5-32B):**

| Metrik | Ollama (GGUF Q4_K_M) | TensorRT-LLM (BF16) |
|--------|----------------------|---------------------|
| Tokens/s | **11.7** | **3.6** |
| VRAM | **~19 GB** | **~66 GB** |

---

### Phase 2.2 — Backend Orchestration ✅ COMPLETE

**Tag:** `v2.2.5` | **Router:** v1.2.1  
**Key:** BackendRegistry + BackendClient Protocol established, 6 Ollama engines (16B–72B)

---

## 4. Component Status

| Component           | Version | Status             | Test Coverage |
|--------------------|---------|--------------------|---------------|
| Gateway            | v1.11.5 | 🟢 Stable          | N/A |
| CORDIS DB          | v2.1.0  | 🟢 Operational     | N/A |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          | N/A |
| Local Router       | v2.3.2  | 🟢 Stable (Ollama-only) | N/A |
| Local UI           | v1.2.0  | 🟢 Operational     | N/A |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) | N/A |
| **Access Service** | **v1.4.0**  | 🟢 **Production-Ready** | **120/121 (99.2%)** |
| **UI Upgrade**     | v0.4.0  | 🟡 **WP-B Complete** | N/A |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   | N/A |

---

## 5. Open Topics

| Topic | Status |
|-------|--------|
| Token Estimation (±25% too rough) | Deferred to Phase 3 |
| Builder Update (new Spark modules) | Deferred to Phase 3 |
| Simple Log-Rotation | Deferred to Phase 3 |
| Zentrale Network Config (network.yaml) | Deferred to Phase 3 |

---

## 6. Roadmap

| Phase | Focus | Status |
|-------|-------|--------|
| 2.2 | Backend Orchestration | ✅ Complete |
| 2.3.1 | Local LLM UX | ✅ Complete |
| 2.3.2 | Backend Experiment (TensorRT-LLM) | ✅ Complete (Not viable) |
| **2.4** | **Access Service (Filesystem Governance)** | ✅ **COMPLETE** |
| **2.6** | **UI Upgrade + Access Integration** | 🟡 **SPEC APPROVED** |
| **2.5** | **Git Service (VCS Governance)** | 🟡 **Spec Approved (after 2.6)** |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Next Steps

**Phase 2.6.1 — Tranche A (IN PROGRESS):**
1. ✅ **WP-A Complete:** UI Migration + IST-Analyse (🔴 Gate Flag: Hardcoded API Base)
2. ✅ **WP-B Complete:** Config Externalization + Router Client Foundation
3. ⏳ **WP-C NEXT:** Access Service Integration + Ops Endpoints
4. **WP-D:** Chat Panel Refactoring als Plugin
5. **WP-E:** MCP Validation (Claude Desktop)
6. **WP-F:** Integration + 14 Acceptance Criteria

**Phase 2.5 — Git Service (AFTER 2.6):**
1. Implementation nutzt etablierte UI-Plugin-Patterns aus 2.6
2. Git Service wird einfacher Service-Adapter

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-29
