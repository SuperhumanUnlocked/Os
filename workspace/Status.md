# Gepetto OS — Status Overview

**Version:** v4.12.0  
**Date:** 2025-12-13  
**Focus:** Phase 2.4 ACCESS-4 COMPLETE — HTTP Adapter Production-Ready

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

Gepetto OS besteht aus drei Schichten:

1. **Gateway (Security & Governance)**  
   HMAC Auth, Trust Levels, Token Budgets, Redaction, External LLM Routing  
   🟢 Status: Stable (v1.11.5)

2. **CORDIS (Knowledge & Memory)**  
   Strukturierte Speicher- und Vertrauenslogik, Trust Log, Evidence Gate  
   🟢 Status: Operational (v2.1.0)

3. **Local Intelligence Layer (Spark)**  
   LLM-Ausführung, Router, UI, direkte Browser-Interaktion  
   🟢 Status: Stable (Phase 2.3 COMPLETE, Ollama-only)

4. **System Services (NEU)**  
   Access Service (Filesystem), Git Service (VCS)  
   🟡 Status: Specs Approved, Implementation Pending

---

## 3. Current Phase Status

### Phase 2.4 — Access Service ✅ SPEC APPROVED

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
- Schreibbestätigung für alle Clients
- IP-Whitelist für Spark-Zugriff

**ACCESS-1 Milestone (2025-12-12):**
- Core-Infrastruktur mit Session-Gate und Policy Engine
- 40 Unit/Integration Tests (100% passing)
- In-Memory Sessions, Zone-basierte Policies (10 Zones, 5 Clients)
- Fixes während Implementation: YAML-Header Kommentierung, flexible Imports
- Nächster Schritt: ACCESS-2 (MCP Adapter)

**ACCESS-2 Milestone (2025-12-12):**
- MCP Server mit FastMCP (stdio) für Claude Desktop
- 4 Read-Tools: `list`, `read_preview`, `read_tail`, `read_range`
- Session-basierte Read-Genehmigung (auto-activate in Phase 2.4)
- Zone-basierte Policy-Durchsetzung via PolicyEngine
- Audit Logging (MCP-sicher, kein stdout pollution)
- Live-Test mit Claude Desktop: ✅ Erfolgreich
- 73/73 Tests passing (1 skipped - symlink Admin-Rechte)
- **Proof of Concept:** MCP Governance-Layer funktioniert!
- Nächster Schritt: ACCESS-3 (Write-Tools + Confirmation Flow)

**ACCESS-3 Milestone (2025-12-13):**
- ConfirmationHub: Event-based State Machine mit JSONL persistence
- WriteExecutor: Clean execution layer mit Hub/Executor separation
- MCP Write-Tools: `access_write`, `access_append` (IMMER pending für MCP!)
- Admin CLI: 8 Commands (list, show, show-payload, show-context, approve, reject, cleanup, sessions)
- Governance-Grade Integrity: payload_hash + target_pre_hash verification
- 33 Tests implementiert (10 ConfirmationHub, 6 WriteExecutor, 6 CLI, 6 MCP, 5 Integration)
- **Security:** MCP = external channel → auch admin nur pending/denied, niemals direct execution
- **Key Design:** Hub/Executor Separation, Event-based Persistence, Payload Cleanup Policy
- Nächster Schritt: ACCESS-4 (HTTP Adapter für Spark-LLMs)

**ACCESS-4 Milestone (2025-12-13):**
- HTTP Adapter mit IP Allowlist + Client-ID Binding
- Smoke Test: Localhost + Network (Spark 192.168.50.197) ✅
- Write Confirmation Flow validated ✅
- Audit Trail mit client_ip tracking ✅
- 9/9 HTTP Adapter Tests passing ✅
- Config: service.yaml.example pattern (security)
- Test-Maintenance: 18 tests marked @maintenance (deferred)
- **Phase 2.4 Access Service COMPLETE** ✅

---

### Phase 2.5 — Git Service ✅ SPEC APPROVED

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

| Component           | Version | Status             |
|--------------------|---------|--------------------|
| Gateway            | v1.11.5 | 🟢 Stable          |
| CORDIS DB          | v2.1.0  | 🟢 Operational     |
| WorkerBee Core     | v1.0.0  | 🟢 Stable          |
| Local Router       | v2.3.2  | 🟢 Stable (Ollama-only) |
| Local UI           | v1.2.0  | 🟢 Operational     |
| Ollama Stack       | v0.13.1 | 🟢 Ready on Spark (ARM64) |
| **Access Service** | v1.4.0  | 🟢 Production-Ready (MCP + HTTP Adapters) |
| **Git Service**    | v0.3.0  | 🟡 Spec Approved   |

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
| **2.5** | **Git Service (VCS Governance)** | ✅ **Spec Approved** |
| 2.6 | UI Refactoring (Move + Service Integration) | Planned |
| 3 | Epoptis (Observability) | Planned |

---

## 7. Implementation Order (Empfehlung)

**Reihenfolge für Phase 2.4 + 2.5:**

| Step | WP | Begründung |
|------|----|----|
| 1 | ACCESS-1 | Core-Infrastruktur für beide Services ähnlich |
| 2 | GIT-1 | Parallel entwickelbar, ähnliche Patterns |
| 3 | ACCESS-2 | MCP Adapter für Claude-Integration |
| 4 | ACCESS-3 | Confirmation Flow (Basis für Git) |
| 5 | GIT-2 | MCP Adapter (read-only) |
| 6 | GIT-3 | Gates + Confirmation (nutzt Patterns aus ACCESS-3) |
| 7 | ACCESS-4 | HTTP für Spark |
| 8 | GIT-4 | HTTP für Spark |

**Alternativ:** ACCESS komplett fertig, dann GIT komplett.

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-12-13
