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

## Core Components
| Path | Type | Description | Used By | Priority | Status |
|---|---|---|---|---|---|
| `Gepetto/system/gateway/security_gateway.py` | Component | Auth & request validation gateway (stdlib only, no deps) | `start_gepetto_launcher.bat` | 🔴 P0 | ✅ Migrated V1.5.5 |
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

## Documentation
- `workspace/Template_Header.md` — Header schema V1.2.2 (CI rules)
- `workspace/status.md` — Migration progress tracker
- `workspace/File_Descriptions.md` — This overview

**Maintainer:** Mirko Kubin  
**Last Updated:** 2025-10-30
