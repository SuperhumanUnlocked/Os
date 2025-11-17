# Gepetto OS - Architecture Documentation

**Version:** v1.11.0  
**Last Updated:** 2025-11-16  
**Type:** Conceptual Overview + IST References  
**Update Note:** Synchronized with WP-4 completion (Gateway Governance v1.11.0, M4 Complete)

**Note for LLMs:** This document describes conceptual architecture and design rationale.  
For current auto-generated component inventory and relationships, see:
- **Component Graph (Mermaid):** [docs/architecture/system-graph.mmd](../docs/architecture/system-graph.mmd)
- **C4 Model (Structurizr):** [docs/architecture/structurizr.dsl](../docs/architecture/structurizr.dsl)
- **Build Report & Stats:** [docs/architecture/build_report.json](../docs/architecture/build_report.json)
- **Generated:** Run `python tools/build_structurizr_map.py` to update

---

## 📋 System Overview

```
📁 D:\ai\Gepetto\

═══════════════════════════════════════════════
STARTUP LAYER
═══════════════════════════════════════════════

start_gepetto_launcher.bat (v2.5.0)
├─ Entry Point (User doppelklickt)
├─ Aktiviert venv (activate.bat)
├─ Startet Gateway (pwsh.exe security_gateway.py)
├─ UTF-8 Encoding
├─ Error Handling (venv/pwsh missing)
└─ System: Gepetto.Launcher

start.ps1 (v1.6.2)
├─ Full System Start
├─ Ollama Check (Service → CLI fallback)
├─ RAG Indexer (placeholder)
├─ Logging (logs/*.log)
├─ Error Handling
└─ System: Gepetto.Orchestration

start_system.ps1 (v1.2.0)
├─ Debug Menu (5 Optionen)
├─ Aktiviert venv (Activate.ps1)
├─ Ollama Start/Test
├─ Log Viewer
├─ start.ps1 Aufruf
└─ System: Gepetto.DevTools

═══════════════════════════════════════════════
SECURITY LAYER
═══════════════════════════════════════════════

System/gateway/security_gateway.py (v1.6.0)
├─ INTERACTIVE Mode (Foreground)
├─ Trust Level Menü (1-5)
├─ User Prompts (AI starten? Debug?)
├─ Policy Loading (trust_policy.json)
├─ Entscheidung: start.ps1 vs start_system.ps1
├─ pwsh.exe Calls (relative Paths)
└─ System: Gepetto.Security

System/gateway/security_config.json
├─ Config File (derzeit leer/minimal)
└─ System: Gepetto.Security

System/gateway/trust_policy.json
├─ Trust Levels 1-5
├─ auto_approve Listen (Permissions)
├─ require_confirmation Listen
└─ System: Gepetto.Security

═══════════════════════════════════════════════
RUNTIME ARTIFACTS
═══════════════════════════════════════════════

venv/Scripts/activate.bat
├─ Python venv Aktivierung (CMD)
├─ 3rd-party generated (header-exempt)
└─ System: Python.Runtime

venv/Scripts/Activate.ps1
├─ Python venv Aktivierung (PowerShell)
├─ 3rd-party generated (header-exempt)
└─ System: Python.Runtime

.gitignore
├─ Excludes: venv, logs, __pycache__, temp
└─ System: Git.Config

requirements.lock
├─ pip freeze Output
├─ Dependency Tracking
└─ System: Python.Runtime

runtime.md
├─ Python/Pip Versions
├─ Rebuild Instructions
├─ Provenance Documentation
└─ System: Documentation

═══════════════════════════════════════════════
KNOWLEDGE SYSTEMS
═══════════════════════════════════════════════

CORDIS (Phase 2 - Operational)
├─ Location: D:\ai\Gepetto\CORDIS
├─ API Service: Port 8081
├─ Database: SQLite (cordis.db)
├─ Components:
│  ├─ adapters/ (Phase 2 Core Logic)
│  │  ├─ contracts.py (Typed Interfaces)
│  │  ├─ relevance.py (Relevance Gate)
│  │  ├─ provenance.py (Content Addressing)
│  │  ├─ crawler.py (Holofeeling Adapter)
│  │  ├─ summarizer.py (Ollama Adapter)
│  │  └─ persister.py (SQLite Adapter)
│  ├─ api/cordis_service.py (Flask REST API)
│  ├─ planner/query_orchestrator.py (ILE v1.0)
│  ├─ src/ (Foundation Layer)
│  │  ├─ database.py (SQLite Wrapper)
│  │  ├─ knowledge_node.py (Node CRUD)
│  │  ├─ config.py (Configuration)
│  │  └─ source_handler.py (Source Management)
│  ├─ models/ollama_client.py (LLM Client)
│  └─ crawler/holofeeling_crawler.py (Domain Crawler)
├─ Bootstrap: run_cordis.py
├─ Tests: check_bootstrap.py, test_database.py
├─ Status: ✅ Operational (Migrated 2025-11-02)
└─ System: CORDIS.KnowledgeAcquisition

═══════════════════════════════════════════════
LOCAL INTELLIGENCE (WP-3)
═══════════════════════════════════════════════

WorkerBee Core
├─ Location: D:\ai\Gepetto\WorkerBee
├─ Purpose: Autonomous local reasoning without external API calls
├─ Status: ✅ Operational (Code + Tests complete)
├─ Performance: p95 < 3s (target: 3s)
├─ Test Coverage: 60/60 tests passed (100%)
├─ Components:
│  ├─ Core Logic
│  │  ├─ core.py (State machine: RECEIVE → RETRIEVE → SCORE → DECIDE → RESPOND)
│  │  ├─ types.py (Pydantic models: QueryRequest/Response, frozen + validated)
│  │  ├─ intents.py (Intent classifier: FACTUAL/CODE/EXEC/CONVERSATIONAL)
│  │  ├─ score.py (Confidence scorer: 0.8×relevance + 0.2×freshness)
│  │  └─ generate.py (Prompt builder: rag-lite/strict modes)
│  └─ Adapters
│     ├─ adapters/cordis_client.py (CORDIS HTTP client, fail-open)
│     └─ adapters/ollama_client.py (Ollama client, fallback chain)
├─ Configuration: System/gateway/config/worker_policy.yaml
│  ├─ Confidence threshold: 0.7 (escalate if below)
│  ├─ Ollama timeout: 30s
│  ├─ CORDIS timeout: 5s
│  └─ Model fallback: qwen2.5:7b → llama3.2:3b → phi3:mini
├─ Integration Flow:
│  User Query → Worker Bee → {
│    ├─→ CORDIS (Port 8081): Retrieve context snippets
│    ├─→ Ollama (Port 11434): Generate response with context
│    └─→ Decision: Answer locally OR Escalate to Queen (Claude/ChatGPT)
│  }
├─ Next Steps:
│  ├─ CORDIS Ingestion (56 files including WorkerBee modules)
│  └─ Gateway API Integration (WP-4)
└─ System: Gepetto.WorkerBee

═══════════════════════════════════════════════
GATEWAY API LAYER (WP-4 - COMPLETE)
═══════════════════════════════════════════════

Gateway API (v1.11.0)
├─ Location: D:\ai\Gepetto\System\gateway
├─ Port: 8082 (External-facing, HMAC auth)
├─ Purpose: Trust-based routing with governance
├─ Status: ✅ Production (M4 Complete - 2025-11-16)
├─ Architecture Layers:
│  ├─ API: FastAPI server with lifespan integration
│  ├─ Auth: HMAC-SHA256 + Replay protection + Client allowlist
│  ├─ Policy: Router + TokenBudget + Redaction + Hot-Reload + PolicyRef + Schema
│  ├─ Observability: Health + Metrics + Stats + Audit (Epoptis v0.1)
│  └─ Adapters: WorkerBee client (retry/backoff)
├─ Key Features:
│  ├─ Hot-Reload: Policy updates without restart (5s interval, revision monotonic)
│  ├─ Policy v2.2: SemVer validated, hot-reload enabled
│  ├─ HMAC Auth: Timing-safe signature verification (±60s drift tolerance)
│  ├─ Token Budgets: Two-phase reserve/confirm/rollback (race-safe)
│  ├─ Redaction: Field-selective bidirectional (UTF-8 safe, 64KB soft-cap)
│  ├─ Audit Trail: Non-blocking queue (2048 entries) + JSONL fallback
│  ├─ Lifespan: watcher start → force_reload → Budget → Redaction → Audit
│  └─ ENV Discovery: Hierarchical (OS → repo → Gepetto → gateway/.env.local)
├─ Endpoints:
│  ├─ POST /v1/local/query (Worker Bee routing)
│  ├─ POST /v1/external/generate (External LLM stub - WP-5)
│  ├─ POST /v1/local/cordis/search (CORDIS passthrough)
│  ├─ GET /health (Aggregated: Gateway + CORDIS + Worker)
│  └─ GET /stats (Prometheus text + JSON formats)
├─ Configuration:
│  ├─ trust_policy.json v2.2 (hot-reload enabled)
│  ├─ trust_policy_v2.1_backup.json (migration safety)
│  └─ .env.example template (secrets excluded via .gitignore)
├─ Performance:
│  ├─ Tests: 16/16 passing (100% pass rate)
│  ├─ Latency p95: local <3s, health <250ms, gateway overhead <50ms
│  └─ Builder: 80 components (0 duplicates)
├─ WP-4 Milestones:
│  ├─ Sprint-1 (2025-11-10): Routing + Auth (v1.7.0-wp4-sprint1)
│  ├─ Sprint-2 (2025-11-11): Policy + Worker (v1.8.0-wp4-sprint2)
│  ├─ Sprint-3 (2025-11-11): Observability + Audit (v1.9.0-wp4-sprint3)
│  ├─ Sprint-4 Phase-1 (2025-11-12): PolicyRef Integration (v1.10.0)
│  └─ Sprint-4 Phase-2B (2025-11-16): Lifespan + Migration (v1.11.0)
├─ Integration Flow:
│  External Client → Gateway :8082 (HMAC auth) → {
│    ├─→ Worker Bee :8083 (local reasoning)
│    └─→ CORDIS :8081 (knowledge retrieval)
│  }
└─ System: Gepetto.Security.Gateway

═══════════════════════════════════════════════
DEPENDENCIES (External)
═══════════════════════════════════════════════

Ollama Server
├─ Port 11434
├─ Model Serving
└─ Check: Service → CLI fallback

PowerShell 7.4+
├─ pwsh.exe
├─ Executes .ps1 Scripts
└─ Required für Gateway/start.ps1

Python 3.13+
├─ Venv Basis
├─ Gateway Execution
└─ CORDIS (später)
```

---

## 🚀 User Journey Flow

```mermaid
graph TB
    User[👤 User<br/>Double-click]
    Dev[👨‍💻 Developer<br/>Manual run]
    
    User -->|starts| Launcher[start_gepetto_launcher.bat<br/>✅ v2.5.0<br/>Entry Point]
    Dev -->|runs| DebugMenu[start_system.ps1<br/>✅ v1.2.0<br/>Debug Menu]
    
    Launcher -->|1. activates| VenvBat[venv/Scripts/activate.bat<br/>✅ Migrated]
    Launcher -->|2. starts INTERACTIVE| Gateway[System/gateway/security_gateway.py<br/>✅ v1.6.0<br/>Interactive Mode]
    
    Gateway -->|asks user| TrustLevel[Trust Level Menu<br/>1-5 Selection]
    Gateway -->|asks user| AIStart[Start AI? y/n]
    Gateway -->|asks user| DebugMode[Debug Mode? y/n]
    
    Gateway -->|if yes + full| StartPS1[start.ps1<br/>✅ v1.6.2<br/>Full System]
    Gateway -->|if yes + debug| DebugMenu
    
    DebugMenu -->|Option 1| VenvPS1[venv/Scripts/Activate.ps1<br/>✅ Migrated]
    DebugMenu -->|Option 2| OllamaStart[Ollama Service/CLI]
    DebugMenu -->|Option 3| OllamaTest[Ollama API<br/>127.0.0.1:11434]
    DebugMenu -->|Option 4| Logs[logs/*.log<br/>✅ Auto-created]
    DebugMenu -->|Option 5| StartPS1
    
    StartPS1 -->|validates| Ollama[Ollama.Server<br/>External Service]
    StartPS1 -->|writes to| Logs
    StartPS1 -->|triggers| RAG[RAG Indexer<br/>🚧 Placeholder]
    
    style Launcher fill:#90EE90,stroke:#333,stroke-width:2px
    style Gateway fill:#90EE90,stroke:#333,stroke-width:3px
    style TrustLevel fill:#FFD700,stroke:#333,stroke-width:2px
    style AIStart fill:#FFD700,stroke:#333,stroke-width:2px
    style DebugMode fill:#FFD700,stroke:#333,stroke-width:2px
    style StartPS1 fill:#90EE90,stroke:#333,stroke-width:2px
    style DebugMenu fill:#90EE90,stroke:#333,stroke-width:2px
    style VenvBat fill:#90EE90,stroke:#333,stroke-width:2px
    style VenvPS1 fill:#90EE90,stroke:#333,stroke-width:2px
    style RAG fill:#FFD700,stroke:#333,stroke-width:2px
    style Logs fill:#87CEEB,stroke:#333,stroke-width:2px
    style Ollama fill:#D3D3D3,stroke:#333,stroke-width:2px
```

**Legend:**
- 🟢 **Green** = Production Ready
- 🟡 **Yellow** = User Interaction / Placeholder
- 🔵 **Blue** = Auto-created at runtime
- ⚪ **Gray** = External dependency

---

## 🔗 Dependency Graph

```mermaid
graph LR
    subgraph "✅ Production-Ready"
        L[launcher.bat<br/>v2.5.0]
        S[start.ps1<br/>v1.6.2]
        D[start_system.ps1<br/>v1.2.0]
        VB[activate.bat<br/>exempt]
        VP[Activate.ps1<br/>exempt]
        GW[security_gateway.py<br/>v1.6.0<br/>Interactive]
    end
    
    subgraph "🌐 External"
        OL[Ollama.Server<br/>Port 11434]
        PW[PowerShell 7.4+<br/>pwsh.exe]
    end
    
    subgraph "📁 Runtime"
        LG[logs/<br/>Auto-created]
        RT[requirements.lock<br/>pip freeze]
        IG[.gitignore<br/>exclusions]
        RM[runtime.md<br/>provenance]
    end
    
    L -->|requires| VB
    L -->|starts| GW
    L -->|requires| PW
    
    GW -->|calls| S
    GW -->|or calls| D
    
    D -->|requires| VP
    D -->|requires| PW
    D -->|calls| S
    
    S -->|requires| OL
    S -->|writes to| LG
    D -->|reads from| LG
    
    style L fill:#90EE90,stroke:#333,stroke-width:3px
    style S fill:#90EE90,stroke:#333,stroke-width:3px
    style D fill:#90EE90,stroke:#333,stroke-width:3px
    style VB fill:#90EE90,stroke:#333,stroke-width:3px
    style VP fill:#90EE90,stroke:#333,stroke-width:3px
    style GW fill:#90EE90,stroke:#333,stroke-width:4px
    style OL fill:#D3D3D3,stroke:#333,stroke-width:2px
    style PW fill:#D3D3D3,stroke:#333,stroke-width:2px
    style LG fill:#87CEEB,stroke:#333,stroke-width:2px
    style RT fill:#87CEEB,stroke:#333,stroke-width:2px
    style IG fill:#87CEEB,stroke:#333,stroke-width:2px
    style RM fill:#87CEEB,stroke:#333,stroke-width:2px
```

---

## 📐 Structurizr DSL (C4 Model)

```dsl
workspace "Gepetto OS - IST v2.5.0" {
    
    model {
        user = person "User" "Gepetto OS User"
        developer = person "Developer" "System Developer"
        
        gepetto = softwareSystem "Gepetto OS" "AI Operating System" {
            
            launcher = container "Launcher" "Entry Point" "Batch Script" {
                launcherBat = component "start_gepetto_launcher.bat" "User Entry Point" "CMD Batch"
            }
            
            security = container "Security Gateway" "Access Control" "Python" {
                gateway = component "security_gateway.py" "Interactive Trust Manager" "Python"
                trustPolicy = component "trust_policy.json" "Trust Level Config" "JSON"
                securityConfig = component "security_config.json" "Gateway Config" "JSON"
            }
            
            orchestration = container "Orchestration" "System Startup" "PowerShell" {
                startScript = component "start.ps1" "Full System Start" "PowerShell"
                debugMenu = component "start_system.ps1" "Debug Menu" "PowerShell"
            }
            
            runtime = container "Runtime Environment" "Python Environment" "Python venv" {
                venvBat = component "activate.bat" "CMD Activation" "Batch"
                venvPS = component "Activate.ps1" "PS Activation" "PowerShell"
            }
        }
        
        ollama = softwareSystem "Ollama" "LLM Server" "External"
        
        # Relationships
        user -> launcherBat "Starts"
        developer -> debugMenu "Runs manually"
        
        launcherBat -> venvBat "Activates"
        launcherBat -> gateway "Starts"
        
        gateway -> trustPolicy "Loads"
        gateway -> startScript "Calls (full mode)"
        gateway -> debugMenu "Calls (debug mode)"
        
        debugMenu -> venvPS "Activates"
        debugMenu -> startScript "Calls (option 5)"
        
        startScript -> ollama "Validates connection"
    }
    
    views {
        systemContext gepetto "SystemContext" {
            include *
            autoLayout
        }
        
        container gepetto "Containers" {
            include *
            autoLayout
        }
        
        component security "SecurityComponents" {
            include *
            autoLayout
        }
        
        styles {
            element "Software System" {
                background #1168bd
                color #ffffff
            }
            element "Person" {
                shape person
                background #08427b
                color #ffffff
            }
            element "Container" {
                background #438dd5
                color #ffffff
            }
            element "Component" {
                background #85bbf0
                color #000000
            }
            element "External" {
                background #999999
                color #ffffff
            }
        }
    }
}
```

---

## 🔄 Startup Sequence

```
1. User double-clicks start_gepetto_launcher.bat
2. Launcher activates venv (activate.bat)
3. Launcher starts Gateway (pwsh.exe security_gateway.py)
4. Gateway shows Trust Level menu (1-5)
5. Gateway asks: Start AI? (y/n)
6. Gateway asks: Debug Mode? (y/n)
7a. If Full Mode → Gateway calls start.ps1
7b. If Debug Mode → Gateway calls start_system.ps1
8. start.ps1 checks Ollama (Service → CLI fallback)
9. System ready
```

---

## 📌 Key Decisions

### Launcher Entry Point
- ✅ Batch file for Windows compatibility
- ✅ Activates venv before Python
- ✅ UTF-8 encoding for emoji support

### Interactive Gateway
- ✅ Foreground mode (not background)
- ✅ User interaction required
- ✅ Trust Level selection mandatory

### Ollama Integration
- ✅ Service-first approach
- ✅ CLI fallback if service unavailable
- ✅ Port 11434 validation

### Error Handling
- ✅ Missing venv detection
- ✅ Missing pwsh.exe detection
- ✅ Ollama connection failures

---

## 🎯 Production Status

| Component | Version | Status |
|-----------|---------|--------|
| Launcher | v2.5.0 | ✅ Production |
| **Gateway API (New Architecture)** | **v1.11.0** | **✅ Production** |
| Gateway (Legacy Interactive) | v1.6.0 | ⚠️ Superseded |
| start.ps1 | v1.6.2 | ✅ Production |
| start_system.ps1 | v1.2.0 | ✅ Production |
| venv | Python 3.13 | ✅ Stable |
| **CORDIS** | **Phase 2 (v2.1)** | **✅ Operational** |
| CORDIS API | Port 8081 | ✅ Running |
| CORDIS DB | 56 sources | ✅ Migrated |
| **WorkerBee** | **v1.0.0** | **✅ Operational** |
| **Builder** | **v1.1.0** | **✅ 80 components** |

---

## 🔌 Port Allocation

| Port | Service | Status | Protocol | Notes |
|------|---------|--------|----------|-------|
| **8081** | CORDIS API | ✅ Operational | HTTP | Local search & retrieval |
| **8082** | Gateway API | ✅ Operational (v1.11.0) | HTTP | HMAC auth, hot-reload, governance |
| **11434** | Ollama Server | ✅ External | HTTP | LLM inference (per worker_policy.yaml) |

**Security Notes:**
- Port 8081: Bind to 127.0.0.1 only (localhost, no external access)
- Port 8082: External-facing, requires HMAC authentication
- Port 11434: External dependency, service/CLI fallback

---

## 📚 Related Documentation

- **Status.md** - Current tasks and focus
- **LOG.md** - Completed projects history
- **File_Descriptions.md** - Detailed file inventory
- **Template_Header_1.3.md** - File header standard (V1.3)
- **CORDIS_Migration_Summary.md** - CORDIS Phase 2 migration details
- **Archive_CORDIS_Legacy.md** - Legacy CORDIS documentation

---

## 🤖 Auto-Generated Artifacts

**Manual Overview:** This file (high-level + flows)  
**Auto-Generated Details:** From YAML headers

📂 [docs/architecture/](../docs/architecture/)
- System Graph (Mermaid) - Component relationships
- Structurizr DSL (C4) - Formal architecture
- Build Report (JSON) - Migration status

**Generate:** `python tools/build_structurizr_map.py`

---

**Maintainer:** Mirko Kubin  
**Last Review:** 2025-11-16  
**Changes:**  
- Added Gateway API v1.11.0 (WP-4 Complete)  
- Updated Port 8082 status: Planned → Operational  
- Marked Legacy Gateway v1.6.0 as Superseded  
- Updated Builder: 80 components (verified 2025-11-16)  
- Synchronized with Status.md v1.11
