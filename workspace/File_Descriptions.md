# 🗂️ Gepetto Workspace — File Overview

## Legend
✅ Stable | ⚙️ In progress | 🚧 Pending migration

---

## Core Startup Files
| File | Component | Description | Depends On | Calls | Used By | Status | Version | Last Reviewed |
|---|---|---|---|---|---|---|---|---|
| `Gepetto/start_gepetto_launcher.bat` | `Gepetto.Start.Launcher` | Main launcher: activates venv, starts Security Gateway INTERACTIVELY (foreground), Gateway handles AI startup logic. **Fixed CMD parser crash in v2.5.0** | `venv/Scripts/activate.bat`, `System/gateway/security_gateway.py` | Security Gateway (which then calls start.ps1 or start_system.ps1) | **User (entry point)** | ✅ | 2.5.0 | 2025-10-31 |
| `Gepetto/start.ps1` | `Gepetto.Start.Main` | Full system orchestration: validates Ollama, logs to `Gepetto/logs`, RAG placeholder. | `Ollama.Server`, `Gepetto.RAG.Indexer` | — | `security_gateway.py`, `start_system.ps1` | ✅ | 1.6.2 | 2025-10-30 |
| `Gepetto/start_system.ps1` | `Gepetto.Diagnostics.DebugMenu` | Interactive dev menu: venv, Ollama (service/CLI), logs, full startup. **YAML header fixed in v1.2.0** | `Ollama.Server`, `PowerShell 7.4+` | `start.ps1` (Option 5) | `security_gateway.py`, **Developer** | ✅ | 1.2.0 | 2025-10-31 |

---

## Core Components
| Path | Type | Description | Used By | Priority | Status |
|---|---|---|---|---|---|
| `Gepetto/System/gateway/security_gateway.py` | Component | Interactive Security Gateway: Trust Level menu (1-5), AI start confirmation, Debug Mode selection. **Runs in FOREGROUND, handles all startup decisions** | `start_gepetto_launcher.bat` | 🔴 P0 | ✅ Migrated V1.6.0 |
| `Gepetto/venv/Scripts/activate.bat` | Script | Activates Python venv (3rd-party generated, header-exempt) | `start_gepetto_launcher.bat` | 🔴 P0 | ✅ Migrated |
| `Gepetto/venv/Scripts/Activate.ps1` | Script | Activates venv in PS session (3rd-party generated, header-exempt) | `start_system.ps1` | 🔴 P0 | ✅ Migrated |

---

## Runtime Artifacts
| Path | Type | Description | Priority | Status |
|---|---|---|---|---|
| `Gepetto/.gitignore` | Config | Git exclusions: venv, logs, cache, OS files | 🔴 P0 | ✅ Created |
| `Gepetto/requirements.lock` | Config | Pinned Python dependencies (pip freeze output) | 🔴 P0 | ✅ Created |
| `Gepetto/runtime.md` | Docs | Python 3.13.7 rebuild recipe & system requirements | 🔴 P0 | ✅ Created |
| `Gepetto/logs/` | Directory | Runtime log target (auto-created) | 🟡 P2 | ✅ Auto-created |

---

## Recent Changes (v2.5.0 - 2025-10-31)

### 🐛 Bug Fix: CMD Parser Crash
**Issue:** `"." kann syntaktisch an dieser Stelle nicht verarbeitet werden`

**Root Cause:** Complex `for /f` loop with `goto` in start.ps1 YAML check

**Solution:**
- ✅ Removed problematic YAML-guard for-loop from launcher
- ✅ Moved dependencies to `:__deps` subroutine (parser isolation)
- ✅ Simplified launcher flow (Gateway handles all startup logic)

### 🔄 Architecture Change: Interactive Gateway Restored
**Before (v2.4.1):**
```
Launcher → Background Gateway (--noninteractive) → Direct start.ps1 call
❌ No Trust Level menu
❌ No user interaction
```

**After (v2.5.0):**
```
Launcher → Interactive Gateway (foreground) → User selects:
  ├─ Trust Level (1-5)
  ├─ Start AI? (y/n)
  └─ Debug Mode? (y/n)
       ├─ Full: start.ps1
       └─ Debug: start_system.ps1
✅ Original UX restored
✅ Single point of control
```

### 📝 Files Modified
- `start_gepetto_launcher.bat`: v2.4.1 → **v2.5.0**
- `start_system.ps1`: v1.1.2 → **v1.2.0** (YAML header wrapped in `<# #>`)
- `security_gateway.py`: v1.6.0 (no changes, already correct)

---

## Startup Flow (v2.5.0)

```mermaid
sequenceDiagram
    participant User
    participant Launcher as start_gepetto_launcher.bat<br/>v2.5.0
    participant Venv as venv/Scripts/activate.bat
    participant Deps as :__deps subroutine
    participant Gateway as security_gateway.py<br/>v1.6.0
    participant StartPS1 as start.ps1<br/>v1.6.2
    participant DebugPS1 as start_system.ps1<br/>v1.2.0
    
    User->>Launcher: Double-click
    Launcher->>User: "Start system? [Y/N]"
    User->>Launcher: Y
    
    Launcher->>Venv: activate
    Venv-->>Launcher: ✅ venv active
    
    Launcher->>Deps: call :__deps
    Deps-->>Launcher: ✅ dependencies OK
    
    Launcher->>Gateway: Start INTERACTIVE
    Gateway->>User: "Trust Level? [1-5]"
    User->>Gateway: 3
    
    Gateway->>User: "Start AI? [y/n]"
    User->>Gateway: y
    
    Gateway->>User: "Debug Mode? [y/n]"
    User->>Gateway: n
    
    Gateway->>StartPS1: Launch (pwsh.exe)
    StartPS1-->>Gateway: ✅ System started
    Gateway-->>Launcher: Done
    Launcher-->>User: ✅ Gateway session completed
```

---

## Documentation
- `workspace/Template_Header.md` — Header schema V1.2.2 (CI rules)
- `workspace/Status.md` — Migration progress tracker (updated with v2.5.0)
- `workspace/File_Descriptions.md` — This overview (updated 2025-10-31)

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-31 (v2.5.0 - Bug Fix & Interactive Gateway Restoration)
