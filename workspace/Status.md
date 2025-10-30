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

---

## 📊 System Overview

### 🚀 Flow-Chart (User Journey)

```mermaid
graph TB
    User[👤 User<br/>Double-click]
    Dev[👨‍💻 Developer<br/>Manual run]
    
    User -->|starts| Launcher[start_gepetto_launcher.bat<br/>✅ v2.2.2<br/>Entry Point]
    Dev -->|runs| DebugMenu[start_system.ps1<br/>✅ v1.1.2<br/>Debug Menu]
    
    Launcher -->|1. activates| VenvBat[venv/Scripts/activate.bat<br/>🚧 P0 Pending]
    Launcher -->|2. starts background| Gateway[gateway/security_gateway.py<br/>🚧 P0 Pending]
    Launcher -->|3. calls pwsh.exe| StartPS1[start.ps1<br/>✅ v1.6.2<br/>Full System]
    
    DebugMenu -->|Option 1| VenvPS1[venv/Scripts/Activate.ps1<br/>🚧 P0 Pending]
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
- 🟡 **Yellow** = Pending Migration (P0 Critical)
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
    
    subgraph "🚧 P0 Critical Dependencies"
        VB[activate.bat<br/>Windows CMD]
        VP[Activate.ps1<br/>PowerShell]
        GW[security_gateway.py<br/>Python]
    end
    
    subgraph "🌐 External Services"
        OL[Ollama.Server<br/>Port 11434]
        PW[PowerShell 7.4+<br/>pwsh.exe]
    end
    
    subgraph "📁 Runtime"
        LG[logs/<br/>Auto-created]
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
```

**Graph Legend:**
- 🟢 **Green** = Ready for use
- 🟡 **Yellow with Red Border** = Blocking migration (P0)
- ⚪ **Gray** = External (not migrated)
- 🔵 **Blue** = Runtime artifact

---

## Migration Status

### ✅ Migrated (3/6 Core Files)
| File | Version | Status | Last Reviewed |
|------|---------|--------|---------------|
| ✅ `Gepetto/start_gepetto_launcher.bat` | 2.2.2 | Production-Ready | 2025-10-30 |
| ✅ `Gepetto/start.ps1` | 1.6.2 | Production-Ready | 2025-10-30 |
| ✅ `Gepetto/start_system.ps1` | 1.1.2 | Production-Ready | 2025-10-30 |

### 🚧 Next Priority (P0 Critical Dependencies)

**These 3 files BLOCK full system startup:**

| File | Type | Used By | Priority | Status |
|------|------|---------|----------|--------|
| 🔴 `venv/Scripts/activate.bat` | Script (CMD) | launcher.bat | P0 | 🚧 Pending |
| 🔴 `venv/Scripts/Activate.ps1` | Script (PS) | start_system.ps1 | P0 | 🚧 Pending |
| 🔴 `gateway/security_gateway.py` | Component | launcher.bat | P0 | 🚧 Pending |

### 🟡 Important (P1 Documentation)
- [ ] `docs/3.1_Gepetto.md` (referenced in headers)
- [ ] `docs/3.1.2_Gepetto_Start.md` (referenced in headers)

### 🟢 Optional (P2 Runtime)
- ✅ `logs/` structure (auto-created at runtime)

---

## 🎯 Immediate Next Actions

### Phase 1: P0 Dependencies (NOW)
1. Migrate `D:\ai\venv\Scripts\activate.bat` → `Gepetto/venv/Scripts/`
2. Migrate `D:\ai\venv\Scripts\Activate.ps1` → `Gepetto/venv/Scripts/`
3. Migrate `D:\ai\gateway\security_gateway.py` → `Gepetto/gateway/`
4. Add V1.2.2 headers to each file
5. Test full startup flow
6. Commit: "feat(deps): migrate P0 startup dependencies"

### Phase 2: Documentation (NEXT)
7. Migrate docs files
8. Validate header references

### Phase 3: Automation (LATER)
9. After 5-8 files: Generate Structurizr DSL
10. Create Mermaid component diagrams
11. Set up CI for header validation

---

## Current Work Focus
- ✅ 3 startup scripts: **Production-ready**
- 🚧 3 P0 dependencies: **Ready to migrate**
- 📊 System visualization: **Complete** (this document)

---

## Final Target

✅ Every file in `D:\ai\Gepetto` must:
1. Contain a **complete, validated Header (V1.2.2)**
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

---

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-30
