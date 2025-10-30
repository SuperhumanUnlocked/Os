# 🗂️ Gepetto Workspace — File Overview

## Legend
✅ Stable | ⚙️ In progress | 🚧 Pending migration

---

## Core Startup Files
| File | Component | Description | Depends On | Calls | Used By | Status | Version | Last Reviewed |
|---|---|---|---|---|---|---|---|---|
| `Gepetto/start_gepetto_launcher.bat` | `Gepetto.Start.Launcher` | Main launcher: activates venv, starts Security Gateway in background, runs AI startup via pwsh. | `venv/Scripts/activate.bat`, `gateway/security_gateway.py`, `PowerShell 7.4+` | `start.ps1` | **User (entry point)** | ✅ | 2.2.2 | 2025-10-30 |
| `Gepetto/start.ps1` | `Gepetto.Start.Main` | Full system orchestration: validates Ollama, logs to `Gepetto/logs`, RAG placeholder. | `Ollama.Server`, `Gepetto.RAG.Indexer` | — | `start_gepetto_launcher.bat`, `start_system.ps1` | ✅ | 1.6.2 | 2025-10-30 |
| `Gepetto/start_system.ps1` | `Gepetto.Diagnostics.DebugMenu` | Interactive dev menu: venv, Ollama (service/CLI), logs, full startup. | `Ollama.Server`, `PowerShell 7.4+` | `start.ps1` (Option 5) | **Developer** | ✅ | 1.1.2 | 2025-10-30 |

---

## Critical Dependencies (Pending/External)
| Path | Type | Description | Used By | Priority | Status |
|---|---|---|---|---|---|
| `Gepetto/venv/Scripts/activate.bat` | Script | Activates Python venv for launcher | `start_gepetto_launcher.bat` | 🔴 P0 | 🚧 Pending migration |
| `Gepetto/venv/Scripts/Activate.ps1` | Script | Activates venv in current PS session | `start_system.ps1` | 🔴 P0 | 🚧 Pending migration |
| `Gepetto/gateway/security_gateway.py` | Component | Auth & request validation gateway | `start_gepetto_launcher.bat` | 🔴 P0 | 🚧 Pending migration |
| `Gepetto/logs/` | Directory | Runtime log target | `start.ps1`, `start_system.ps1` | 🟡 P2 | ✅ Auto-created |

---

## Documentation
- `workspace/Template_Header.md` — Header schema V1.2.2 (CI rules)
- `workspace/status.md` — Migration progress tracker
- `workspace/File_Descriptions.md` — This overview

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-30
