# 🧭 Workspace Status

## Focus
**Project Janitor** – Clean up and consolidate the entire `D:\ai` structure.  
Migrate verified files into `D:\ai\Gepetto` while keeping the original lab setup untouched until the new system runs stable.

## Last Actions
- **2025-10-31:** Fixed critical CMD parser crash in launcher (v2.4.1 → v2.5.0)
- **2025-10-31:** Restored interactive Security Gateway (removed background mode)
- **2025-10-31:** Fixed start_system.ps1 YAML header (v1.1.2 → v1.2.0)
- **2025-10-31:** Moved dependencies to subroutine for parser isolation
- **2025-10-31:** Simplified launcher flow (removed problematic for-loop YAML check)
- Modernized 3 startup scripts to V1.2.2 (launcher.bat, start.ps1, start_system.ps1)
- Fixed critical path bugs (all paths now in Gepetto/ structure)
- Implemented Service-first Ollama logic with CLI fallback
- Added UTF-8 console encoding for proper emoji display
- Created `workspace/File_Descriptions.md` (human-readable inventory)
- All startup files: Production-ready with comprehensive error handling

---

## 📊 System Overview

### 🚀 Flow-Chart (User Journey)

```mermaid
graph TB
    User[👤 User<br/>Double-click]
    Dev[👨‍💻 Developer<br/>Manual run]
    
    User -->|starts| Launcher[start_gepetto_launcher.bat<br/>✅ v2.5.0<br/>Entry Point]
    Dev -->|runs| DebugMenu[start_system.ps1<br/>✅ v1.2.0<br/>Debug Menu]
    
    Launcher -->|1. activates| VenvBat[venv/Scripts/activate.bat<br/>✅ Migrated]
    Launcher -->|2. starts INTERACTIVE| Gateway[system/gateway/security_gateway.py<br/>✅ v1.6.0<br/>Interactive Mode]
    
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
- 🟢 **Green** = Migrated & Stable (v2.5.0, v1.6.2, v1.2.0, v1.6.0)
- 🟡 **Yellow** = User interaction / Placeholder components
- 🔵 **Blue** = Auto-created at runtime
- ⚪ **Gray** = External dependency

---

### 🔗 Dependency-Graph (Migration Planning)

```mermaid
graph LR
    subgraph "✅ Migrated & Production-Ready"
        L[launcher.bat<br/>v2.5.0]
        S[start.ps1<br/>v1.6.2]
        D[start_system.ps1<br/>v1.2.0]
        VB[activate.bat<br/>header-exempt]
        VP[Activate.ps1<br/>header-exempt]
        GW[security_gateway.py<br/>v1.6.0<br/>Interactive]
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

**Graph Legend:**
- 🟢 **Green** = Ready for use
- 🟡 **Yellow** = Future/Placeholder components
- ⚪ **Gray** = External (not migrated)
- 🔵 **Blue** = Runtime artifact

---

## 🏗️ Project Architecture

### **Finalized Structure (Minimal Phase 1)**

```
D:/ai/Gepetto/
├── start_gepetto_launcher.bat    (✅ v2.5.0 - Interactive Gateway restored)
├── start.ps1                      (✅ v1.6.2)
├── start_system.ps1               (✅ v1.2.0 - YAML header fixed)
├── .gitignore                     (✅ created)
├── requirements.lock              (✅ created)
├── runtime.md                     (✅ created)
│
├── System/                        (✅ created)
│   └── gateway/
│       └── security_gateway.py    (✅ v1.6.0 - Interactive mode)
│
└── venv/                          (✅ created)
    └── Scripts/
        ├── activate.bat           (✅ migrated - header-exempt)
        └── Activate.ps1           (✅ migrated - header-exempt)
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
| ✅ `Gepetto/start_gepetto_launcher.bat` | 2.5.0 | Production-Ready | 2025-10-31 |
| ✅ `Gepetto/start.ps1` | 1.6.2 | Production-Ready | 2025-10-30 |
| ✅ `Gepetto/start_system.ps1` | 1.2.0 | Production-Ready | 2025-10-31 |

### ✅ Phase 1: P0 Critical Dependencies (COMPLETED)

**All critical files migrated and runtime artifacts created:**

| File | Type | Target Location | Header? | Priority | Status |
|------|------|-----------------|---------|----------|--------|
| ✅ `venv/Scripts/activate.bat` | Script (CMD) | `Gepetto/venv/Scripts/` | ❌ Exempt | P0 | ✅ Migrated |
| ✅ `venv/Scripts/Activate.ps1` | Script (PS) | `Gepetto/venv/Scripts/` | ❌ Exempt | P0 | ✅ Migrated |
| ✅ `security_gateway.py` | Component | `Gepetto/System/gateway/` | ✅ V1.6.0 | P0 | ✅ Migrated |
| ✅ `Gepetto/.gitignore` | Config | `Gepetto/` | ❌ Config | P0 | ✅ Created |
| ✅ `Gepetto/requirements.lock` | Config | `Gepetto/` | ❌ Generated | P0 | ✅ Created |
| ✅ `Gepetto/runtime.md` | Docs | `Gepetto/` | ❌ Docs | P0 | ✅ Created |

### 🟡 Important (P1 Documentation)
- [ ] `docs/3.1_Gepetto.md` (referenced in headers)
- [ ] `docs/3.1.2_Gepetto_Start.md` (referenced in headers)

### 🟢 Optional (P2 Runtime)
- ✅ `logs/` structure (auto-created at runtime)

---

## 🐛 Recent Bug Fixes (2025-10-31)

### **Critical CMD Parser Crash**
**Issue:** `"." kann syntaktisch an dieser Stelle nicht verarbeitet werden`

**Root Cause:**
- Complex `for /f "usebackq delims=" %%L in ("start.ps1")` loop with `goto` inside
- CMD parser couldn't handle the combination of:
  - for-loop with usebackq
  - goto within loop body
  - Delayed expansion
  - Nested IF blocks

**Solution:**
1. ✅ Removed problematic YAML-check for-loop
2. ✅ Moved dependencies to `:__deps` subroutine for isolation
3. ✅ Simplified launcher flow (Security Gateway handles all startup logic)
4. ✅ Removed direct start.ps1 invocation from launcher

**Files Modified:**
- `start_gepetto_launcher.bat`: v2.4.1 → v2.5.0
- `start_system.ps1`: v1.1.2 → v1.2.0 (YAML wrapped in `<# #>`)

**Commit:** `c889160` - fix(launcher): restore interactive Security Gateway and fix CMD parser crash

---

## 🎯 Phase 1: Exact Steps

### **1. Create Minimal Structure**
```
D:/ai/Gepetto/System/gateway/
D:/ai/Gepetto/venv/Scripts/
```

### **2. Migrate Files**
- ✅ `gateway/security_gateway.py` → `System/gateway/security_gateway.py`
  - Update Header V1.2.2: FilePath, Component
- ✅ `venv/Scripts/activate.bat` → `Gepetto/venv/Scripts/activate.bat`
  - NO header (3rd-party generated)
- ✅ `venv/Scripts/Activate.ps1` → `Gepetto/venv/Scripts/Activate.ps1`
  - NO header (3rd-party generated)

### **3. Update Paths**
- ✅ `start_gepetto_launcher.bat`:
  - `OLD: ..\gateway\security_gateway.py`
  - `NEW: System\gateway\security_gateway.py`

### **4. Create Runtime Artifacts**
- ✅ `Gepetto/.gitignore` (venv, __pycache__, logs exclusions)
- ✅ `Gepetto/requirements.lock` (pip freeze output)
- ✅ `Gepetto/runtime.md` (Python/Pip versions, rebuild recipe)

### **5. Update Documentation**
- ✅ `workspace/Template_Header.md`: Add header-exempt list
- ✅ `workspace/Status.md`: Updated with v2.5.0 status (this file)
- ✅ `workspace/File_Descriptions.md`: Add new entries

### **6. Commit**
```
fix(launcher): restore interactive Security Gateway and fix CMD parser crash

- Fix: CMD parser crash ("." syntax error)
- Restore: Interactive Security Gateway (like v2.1.0)
- Move: Dependencies to :__deps subroutine
- Simplify: Launcher flow (Gateway handles startup logic)
- Update: start_gepetto_launcher.bat v2.4.1 → v2.5.0
- Update: start_system.ps1 v1.1.2 → v1.2.0
```

---

## 📋 Critical Decisions (Locked In)

### **Naming Convention**
- ✅ `Gepetto/` (Capital G) - FINAL
- ✅ No variations: gepetto, Geptto, etc.

### **Gateway Location**
- ✅ `System/gateway/` (Core Service)
- ❌ NOT top-level `gateway/`

### **Gateway Startup Mode**
- ✅ **Interactive (foreground)** - Default for user interaction
- ✅ Gateway handles: Trust Level → AI Start → Debug Mode selection
- ❌ NO background mode with flags (removed in v2.5.0)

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
- ✅ Phase 1: **COMPLETED & COMMITTED (2025-10-31)**
- ✅ All startup scripts: **Production-ready**
- ✅ Security gateway: **V1.6.0 (interactive, pwsh.exe, path-relative)**
- ✅ Runtime artifacts: **Created & documented**
- ✅ Critical bug fixed: **CMD parser crash resolved**
- ⏳ Next: Phase 2 planning / Old structure cleanup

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
- **Launcher Flow:** User → Launcher → **Interactive Gateway** → AI System

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-31  

---

## 🎉 PROJECT STATUS

### ✅ JANITOR PROJECT: COMPLETED (2025-10-31)

**Full cleanup report:** See `workspace/JANITOR_COMPLETION.md`

**Summary:**
- ✅ Lab/Production separation established
- ✅ Obsolete files archived/deleted (15+ items)
- ✅ Duplicate files eliminated
- ✅ Clean D:\ai\ structure with 4 root files only
- ✅ All systems tested and operational
- ✅ Documentation complete

**Next Focus:** CORDIS Phase 2/3 continuation - system ready!
