# Workspace Coordination Hub

**Purpose:** Central orientation for Gepetto OS development, document roles, and LLM workflow.
---

## 1️⃣ Document Hierarchy

### **Primary (Mandatory)**

| File                       | Purpose                                      |
| -------------------------- | -------------------------------------------- |
| **Status.md**              | Vision, milestones, current progress         |
| **Header_Template.md**     | V1.4 header standard for all files           |

---

## 2️⃣ Repository Structure (Three Repos!)

**WICHTIG:** Das Projekt verwendet **drei separate Git-Repositories**.

### Repository 1: `D:\ai` (Architecture Repo)

**Remote:** `origin/master`  
**Inhalt:**
- Architecture & design documents
- Work package specifications (WP-*.md)
- Governance specs (WP-4, WP-5)
- Historical reference materials
- `workspace/` folder with Status.md, etc.

**NICHT enthalten:** Spark deployment code (ist in `.gitignore`)

### Repository 2: `D:\ai\Gepetto` (Windows Development)

**Location:** `D:\ai\Gepetto`  
**Branch:** Feature branches (e.g., `feature/phase-2.9-ui-separation`)  
**Inhalt:**
- Access Service (Filesystem governance)
- Router vNext (LLM routing → Spark Ollama)
- Caddy Proxy (Reverse proxy, single entry-point)
- UI (Gepetto Workbench)
- Start_Gepetto_Workbench.ps1 (Desktop launcher)

**Runtime:** Windows development environment

### Repository 3: `D:\ai\spark` (Spark Deployment Repo)

**Remote:** `gepetto-spark` auf GitHub  
**Branch:** `main`  
**Inhalt:**
- Legacy Router (UI fallback)
- Ollama runtime configurations
- Production code (historical)
- Service definitions (systemd)
- Backup/restore tools

**Spark-Pfad:** `~/gepetto-spark/` auf DGX Spark (192.168.50.197)

---

## 3️⃣ Gepetto Services (Windows Development)

### Quick Start (Desktop Icon)

**Recommended:** Double-click "Gepetto Workbench" icon on desktop

**What happens:**
- Starts: Access Service (8100), Router vNext (8000), Caddy Proxy (8080)
- Opens: http://localhost:8080/
- Logs: Separate windows per service
- Stop: Ctrl+C in launcher window

**Desktop Shortcut Setup:**
```
Target: powershell.exe -ExecutionPolicy Bypass -NoProfile -File "D:\ai\Gepetto\Start_Gepetto_Workbench.ps1"
Name: Gepetto Workbench
```

### Manual Start (Development/Debug)

**Option A: Unified Launcher Script**
```powershell
cd D:\ai\Gepetto

# Standard start (opens browser)
.\Start_Gepetto_Workbench.ps1

# Headless mode (no browser)
.\Start_Gepetto_Workbench.ps1 -NoBrowser

# With session logging
.\Start_Gepetto_Workbench.ps1 -Transcript
```

**Option B: Individual Services (3 Terminals)**
```powershell
# Terminal 1: Access Service (Port 8100)
cd D:\ai\Gepetto\services
..\venv\Scripts\python.exe -m access.adapters.http_adapter

# Terminal 2: Router vNext (Port 8000)
cd D:\ai\Gepetto
$env:PYTHONPATH = "D:\ai"
.\venv\Scripts\python.exe -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000

# Terminal 3: Caddy Proxy (Port 8080)
cd D:\ai\Gepetto\tools\caddy
.\caddy.exe run --config Caddyfile

# Browser (optional)
start http://localhost:8080/
```

**Health Checks:**
```powershell
# Direct (backends)
curl http://127.0.0.1:8100/health        # Access Service
curl http://127.0.0.1:8000/api/health    # Router vNext

# Via Caddy (end-to-end)
curl http://127.0.0.1:8080/access/health
curl http://127.0.0.1:8080/router/api/health
```

### Architecture Flow

**Primary Path:**
```
UI → Caddy (8080) → Router vNext (8000) → Spark Ollama (11434)
```

**Fallback Path (Legacy):**
```
UI → Spark Legacy Router (8000) → Spark Ollama (11434)
```

**Single Entry-Point:** Caddy routes `/access/*`, `/router/*`, `/fallback/*`, and serves UI at `/`

---

## 4️⃣ Spark Deployment Workflow (ARM64 Linux)

### ⚠️ REGEL: Niemals direkt auf der Spark editieren!

Alle Änderungen an Spark-Code werden auf **Windows** gemacht und via Git deployed.

### Workflow für Spark-Änderungen:

**Schritt 1: Änderungen auf Windows (D:\ai\spark)**
```powershell
cd D:\ai\spark
# Dateien bearbeiten (engines.yaml, index.html, etc.)
```

**Schritt 2: Commit & Push**
```powershell
git add <files>
git commit --no-verify -m "beschreibung"
git push origin main
```

**Schritt 3: Auf Spark pullen**
```bash
ssh gepetto@spark-509a
cd ~/gepetto-spark
git stash
git pull origin main
git stash pop
```

**Schritt 4: Service neu starten**
```bash
sudo systemctl restart gepetto-router
sudo systemctl status gepetto-router
```

**Schritt 5: Testen**
```bash
curl http://127.0.0.1:8000/api/models | jq .
```

### Wichtige Spark-Dateien:

| Datei (Windows) | Datei (Spark) | Zweck |
|-----------------|---------------|-------|
| `D:\ai\spark\router\app\config\engines.yaml` | `~/gepetto-spark/router/app/config/engines.yaml` | Engine-Definitionen |
| `D:\ai\spark\ui\index.html` | `~/gepetto-spark/ui/index.html` | Legacy UI |
| `D:\ai\spark\router\app\main.py` | `~/gepetto-spark/router/app/main.py` | Legacy Router API |

### Spark Services

| Service | Port | Purpose |
|---------|------|---------|
| Legacy Router | 8000 | Fallback für UI |
| Ollama | 11434 | LLM Inference Engines (16B-72B) |

**Wichtig:** Gepetto Router vNext (Windows) greift direkt auf Ollama (11434) zu, NICHT auf Legacy Router!

---

## 5️⃣ LLM Start Protocol

**Always load:** `Status.md` via MCP 

**Context Loading:**
1. Project Knowledge (if available in Claude Project)
2. MCP for missing files
3. Large files: use `head`/`tail` parameters

**Token Efficiency:**
- MCP calls: 6-8k token overhead
- Avoid re-reading same file
- Code: targeted `head/tail`, never full files
- Never use: `bash_tool`, `curl`, duplicate reads

---

## 6️⃣ 6-Eyes Workflow

- **ChatGPT:** Design & strategic decisions
- **Claude:** Implementation (V1.4 headers, smoke tests, rollback snippets)
- **Mirko:** Production testing & final review

**Rule:** One chat = one module. Align before implementation.

---

## 7️⃣ Maintenance Checklist

**After Each WP:**
1. Update Status.md (progress, next WP)
2. Git commit + tag (Claude provides commands, Mirko executes)
3. Optional: DB snapshot (schema changes)

**After Spark Changes:**
1. Edit files in `D:\ai\spark` (Windows)
2. Git commit + push to `gepetto-spark`
3. SSH to Spark, `git pull origin main`
4. Restart service, test API

**After Major Phases:** (OUTDATED - DO NOT USE)
- Run Builder (`build_structurizr_map.py`)
- Update Architecture.md
- Regenerate File_Descriptions.md

---

## 8️⃣ Branch Policy

### Architecture Repo (D:\ai)

**Development branches:** `feature/*` (e.g., `feature/wp5-external-llm`)  
**Stable branch:** `master` (deployable)  
**Merge trigger:** After WP completion + all tests passing

### Gepetto Repo (D:\ai\Gepetto)

**Development branches:** `feature/*` (e.g., `feature/phase-2.9-ui-separation`)  
**Stable branch:** `master` (deployable)  
**Merge trigger:** After Phase completion + smoke tests passing

### Deployment Repo (D:\ai\spark)

**Stable branch:** `main`  
**Direct commits:** Allowed for config changes  
**Feature branches:** Optional for major refactors

---

## 9️⃣ Runtime Services

### Gepetto (Windows - D:\ai\Gepetto)

| Service | Port | Start Command |
|---------|------|---------------|
| Access Service | 8100 | `python -m access.adapters.http_adapter` |
| Router vNext | 8000 | `uvicorn Gepetto.services.router.service:app` (see manual start) |
| Caddy Proxy | 8080 | `caddy run --config Caddyfile` |
| **Unified Launcher** | - | `.\Start_Gepetto_Workbench.ps1` |

### Spark (ARM64 Linux - 192.168.50.197)

| Service | Port | Command |
|---------|------|---------|
| Legacy Router | 8000 | `systemctl status gepetto-router` |
| Ollama | 11434 | `systemctl status ollama` |

---

**Version:** v3.1 (Phase 2.9 Complete)  
**Last Updated:** 2026-01-24  
**Maintainer:** Mirko Kubin
