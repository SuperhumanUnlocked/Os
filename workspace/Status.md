# 🧭 Workspace Status

## Focus
**Project Janitor** – Clean up and consolidate the entire `D:\ai` structure.  
Migrate verified files into `D:\ai\Gepetto` while keeping the original lab setup untouched until the new system runs stable.

## Last Actions
- Modernized 3 startup scripts to V1.2.2 (launcher.bat, start.ps1, start_system.ps1)
- Fixed critical path bugs (all paths now in Gepetto/ structure)
- Implemented Service-first Ollama logic with CLI fallback
- Added UTF-8 console encoding for proper emoji display
- Created `workspace/File_Descriptions.md` (human-readable inventory)
- All startup files: Production-ready with comprehensive error handling
- **Analyzed venv/ structure and finalized project architecture**
- **Defined minimal Phase 1 structure (system/gateway/, venv/Scripts/)**

---

## 📊 System Overview

### 🚀 Flow-Chart (User Journey)

```mermaid
graph TB
    User[👤 User<br/>Double-click]
    Dev[👨‍💻 Developer<br/>Manual run]
    
    User -->|starts| Launcher[start_gepetto_launcher.bat<br/>✅ v2.2.2<br/>Entry Point]
    Dev -->|runs| DebugMenu[start_system.ps1<br/>✅ v1.1.2<br/>Debug Menu]
    
    Launcher -->|1. activates| VenvBat[venv/Scripts/activate.bat<br/>⏳ Ready to migrate]
    Launcher -->|2. starts background| Gateway[system/gateway/security_gateway.py<br/>⏳ Ready to migrate]
    Launcher -->|3. calls pwsh.exe| StartPS1[start.ps1<br/>✅ v1.6.2<br/>Full System]
    
    DebugMenu -->|Option 1| VenvPS1[venv/Scripts/Activate.ps1<br/>⏳ Ready to migrate]
    DebugMenu -->|Option 2| OllamaStart[Ollama Service/CLI]
    DebugMenu -->|Option 3| OllamaTest[Ollama API<br/>127.0.0.1:11434]
    DebugMenu -->|Option 4| Logs[logs/*.log<br/>✅ Auto-created]
    DebugMenu -->|Option 5| StartPS1
    
    StartPS1 -->|validates| Ollama[Ollama.Server<br/>External Service]
    StartPS1 -->|writes to| Logs
    StartPS1 -->|triggers| RAG[RAG Indexer<br/>🚧 Placeholder]
    
    Gateway -.->|security layer| StartPS1
    
    style Launcher fill:#90EE90,stroke:#333,stroke-width:2px
    style StartPS1 fill:#90EE90,stroke:#333,stroke-width:2px
    style DebugMenu fill:#90EE90,stroke:#333,stroke-width:2px
    style VenvBat fill:#FFD700,stroke:#333,stroke-width:2px
    style VenvPS1 fill:#FFD700,stroke:#333,stroke-width:2px
    style Gateway fill:#FFD700,stroke:#333,stroke-width:2px
    style RAG fill:#FFD700,stroke:#333,stroke-width:2px
    style Logs fill:#87CEEB,stroke:#333,stroke-width:2px
    style Ollama fill:#D3D3D3,stroke:#333,stroke-width:2px
```

**Legend:**
- 🟢 **Green** = Migrated & Stable (v2.2.2, v1.6.2, v1.1.2)
- 🟡 **Yellow** = Ready to migrate (P0 Critical)
- 🔵 **Blue** = Auto-created at runtime
- ⚪ **Gray** = External dependency

---

### 🔗 Dependency-Graph (Migration Planning)

```mermaid
graph LR
    subgraph "✅ Migrated & Production-Ready"
        L[launcher.bat<br/>v2.2.2]
        S[start.ps1<br/>v1.6.2]
        D[start_system.ps1<br/>v1.1.2]
    end
    
    subgraph "⏳ P0 Critical - Ready to Migrate"
        VB[activate.bat<br/>Windows CMD<br/>header-exempt]
        VP[Activate.ps1<br/>PowerShell<br/>header-exempt]
        GW[security_gateway.py<br/>Python<br/>→ system/gateway/]
    end
    
    subgraph "🌐 External Services"
        OL[Ollama.Server<br/>Port 11434]
        PW[PowerShell 7.4+<br/>pwsh.exe]
    end
    
    subgraph "📁 Runtime"
        LG[logs/<br/>Auto-created]
        RT[requirements.lock<br/>pip freeze]
        IG[.gitignore<br/>venv exclusion]
        RM[runtime.md<br/>provenance]
    end
    
    L -->|requires| VB
    L -->|requires| GW
    L -->|requires| PW
    L -->|calls| S
    
    D -->|requires| VP
    D -->|requires| PW
    D -->|calls| S
    
    S -->|requires| OL
    S -->|writes to| LG
    D -->|reads from| LG
    
    style L fill:#90EE90,stroke:#333,stroke-width:3px
    style S fill:#90EE90,stroke:#333,stroke-width:3px
    style D fill:#90EE90,stroke:#333,stroke-width:3px
    style VB fill:#FFD700,stroke:#FF0000,stroke-width:3px
    style VP fill:#FFD700,stroke:#FF0000,stroke-width:3px
    style GW fill:#FFD700,stroke:#FF0000,stroke-width:3px
    style OL fill:#D3D3D3,stroke:#333,stroke-width:2px
    style PW fill:#D3D3D3,stroke:#333,stroke-width:2px
    style LG fill:#87CEEB,stroke:#333,stroke-width:2px
    style RT fill:#87CEEB,stroke:#333,stroke-width:2px
    style IG fill:#87CEEB,stroke:#333,stroke-width:2px
    style RM fill:#87CEEB,stroke:#333,stroke-width:2px
```

**Graph Legend:**
- 🟢 **Green** = Ready for use
- 🟡 **Yellow with Red Border** = Blocking migration (P0)
- ⚪ **Gray** = External (not migrated)
- 🔵 **Blue** = Runtime artifact

---

## 🏗️ Project Architecture

### **Finalized Structure (Minimal Phase 1)**

```
D:/ai/Gepetto/
├── start_gepetto_launcher.bat    (✅ v2.2.2)
├── start.ps1                      (✅ v1.6.2)
├── start_system.ps1               (✅ v1.1.2)
├── .gitignore                     (⏳ to create)
├── requirements.lock              (⏳ to create - pip freeze)
├── runtime.md                     (⏳ to create - provenance)
│
├── system/                        (⏳ to create)
│   └── gateway/
│       └── security_gateway.py    (⏳ to migrate - Header V1.2.2)
│
└── venv/                          (⏳ to create)
    └── Scripts/
        ├── activate.bat           (⏳ to migrate - header-exempt)
        └── Activate.ps1           (⏳ to migrate - header-exempt)
```

### **Future Structure (Phase 2+)**

```
Gepetto/
├── modules/          (CORDIS, E3, M2, Epoptis, MK)
├── config/           (dev, sandbox, prod)
├── docs/             (project documentation)
├── diagrams/         (Mermaid, Structurizr)
├── tests/            (unit, integration)
└── bin/              (helper scripts)
```

---

## Migration Status

### ✅ Migrated (3/6 Core Files)
| File | Version | Status | Last Reviewed |
|------|---------|--------|---------------|
| ✅ `Gepetto/start_gepetto_launcher.bat` | 2.2.2 | Production-Ready | 2025-10-30 |
| ✅ `Gepetto/start.ps1` | 1.6.2 | Production-Ready | 2025-10-30 |
| ✅ `Gepetto/start_system.ps1` | 1.1.2 | Production-Ready | 2025-10-30 |

### ✅ Phase 1: P0 Critical Dependencies (COMPLETED)

**All critical files migrated and runtime artifacts created:**

| File | Type | Target Location | Header? | Priority | Status |
|------|------|-----------------|---------|----------|--------|
| ✅ `venv/Scripts/activate.bat` | Script (CMD) | `Gepetto/venv/Scripts/` | ❌ Exempt | P0 | ✅ Migrated |
| ✅ `venv/Scripts/Activate.ps1` | Script (PS) | `Gepetto/venv/Scripts/` | ❌ Exempt | P0 | ✅ Migrated |
| ✅ `security_gateway.py` | Component | `Gepetto/system/gateway/` | ✅ V1.2.2 | P0 | ✅ Migrated |
| ✅ `Gepetto/.gitignore` | Config | `Gepetto/` | ❌ Config | P0 | ✅ Created |
| ✅ `Gepetto/requirements.lock` | Config | `Gepetto/` | ❌ Generated | P0 | ✅ Created |
| ✅ `Gepetto/runtime.md` | Docs | `Gepetto/` | ❌ Docs | P0 | ✅ Created |

### 🟡 Important (P1 Documentation)
- [ ] `docs/3.1_Gepetto.md` (referenced in headers)
- [ ] `docs/3.1.2_Gepetto_Start.md` (referenced in headers)

### 🟢 Optional (P2 Runtime)
- ✅ `logs/` structure (auto-created at runtime)

---

## 🎯 Phase 1: Exact Steps

### **1. Create Minimal Structure**
```
D:/ai/Gepetto/system/gateway/
D:/ai/Gepetto/venv/Scripts/
```

### **2. Migrate Files**
- ✅ `gateway/security_gateway.py` → `system/gateway/security_gateway.py`
  - Update Header V1.2.2: FilePath, Component
- ✅ `venv/Scripts/activate.bat` → `Gepetto/venv/Scripts/activate.bat`
  - NO header (3rd-party generated)
- ✅ `venv/Scripts/Activate.ps1` → `Gepetto/venv/Scripts/Activate.ps1`
  - NO header (3rd-party generated)

### **3. Update Paths**
- ✅ `start_gepetto_launcher.bat`:
  - `OLD: ..\gateway\security_gateway.py`
  - `NEW: system\gateway\security_gateway.py`

### **4. Create Runtime Artifacts**
- ✅ `Gepetto/.gitignore` (venv, __pycache__, logs exclusions)
- ✅ `Gepetto/requirements.lock` (pip freeze output)
- ✅ `Gepetto/runtime.md` (Python/Pip versions, rebuild recipe)

### **5. Update Documentation**
- ✅ `workspace/Template_Header.md`: Add header-exempt list
- ✅ `workspace/Status.md`: Mark P0 as migrated (this file)
- ✅ `workspace/File_Descriptions.md`: Add new entries

### **6. Commit**
```
Janitor: move gateway to system/, migrate venv activators, add runtime artifacts

- Move: system/gateway/security_gateway.py (V1.2.2; FilePath updated)
- Add: Gepetto/venv/Scripts/activate.bat, Activate.ps1 (header-exempt)
- Add: Gepetto/.gitignore, requirements.lock, runtime.md
- Update: launcher path to system/gateway; status.md, File_Descriptions.md, Template_Header.md
```

---

## 📋 Critical Decisions (Locked In)

### **Naming Convention**
- ✅ `Gepetto/` (Capital G) - FINAL
- ✅ No variations: gepetto, Geptto, etc.

### **Gateway Location**
- ✅ `system/gateway/` (Core Service)
- ❌ NOT top-level `gateway/`

### **Header-Exempt Files**
```
- Gepetto/venv/Scripts/activate.bat
- Gepetto/venv/Scripts/Activate.ps1
(3rd-party generated, no documentation needed)
```

### **Workspace vs Gepetto**
- ✅ `workspace/` = LLM Coordination (Status, Templates, Tracking)
- ✅ `Gepetto/` = Project Runtime (Code, Config, Dependencies)
- ❌ NO mixing!

---

## Current Work Focus
- ✅ 3 startup scripts: **Production-ready**
- ✅ Architecture: **Finalized (minimal Phase 1)**
- ✅ venv structure: **Analyzed & understood**
- ✅ P0 migration: **COMPLETED (2025-10-30)**
- ⏳ Next: File_Descriptions.md update + Git commit

---

## Final Target

✅ Every file in `D:\ai\Gepetto` must:
1. Contain a **complete, validated Header (V1.2.2)** (except exempt files)
2. Be **automatically mapped** in:
   - **Structurizr** → system structure overview (C4 level)
   - **Mermaid** → component and dependency diagrams
3. Together these visualizations provide a full overview of:
   - **What exists** (inventory)
   - **What it does** (function)
   - **How parts connect** (dependencies)

---

## Notes
- **Originals in `D:\ai`** remain unchanged (fallback/lab)
- **Header Standard:** V1.2.2 → `workspace/Template_Header.md`
- **Inventory:** `workspace/File_Descriptions.md`
- **Mapping target:** Structurizr (C4) + Mermaid diagrams
- **Architecture:** Minimal now, full structure later (reduces churn)

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-30 (Phase 1 COMPLETED)
