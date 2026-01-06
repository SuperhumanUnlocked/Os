# Workspace Coordination Hub

**Purpose:** Central orientation for Gepetto OS development, document roles, and LLM workflow.
---

## 1️⃣ Document Hierarchy

### **Primary (Mandatory)**

| File                       | Purpose                                      |
| -------------------------- | -------------------------------------------- |
| **Status.md**              | Vision, milestones, current progress         |
| **Spark_Model_Matrix.md**  | Spark model inventory & VRAM budget          |
| **Header_Template.md**     | V1.4 header standard for all files           |


### **Deployment Docs**

| File                          | Purpose                                   |
| ----------------------------- | ----------------------------------------- |
| **spark/docs/sglang-reference.md** | SG-Lang validation (parked)          |

---

## 2️⃣ Repository Structure (Two Repos!)

**WICHTIG:** Das Projekt verwendet **zwei separate Git-Repositories**.

### Repository 1: `D:\ai` (Architecture Repo)

**Remote:** `origin/master`  
**Inhalt:**
- Architecture & design documents
- Work package specifications (WP-*.md)
- Governance specs (WP-4, WP-5)
- Historical reference materials
- `workspace/` folder with Status.md, LOG.md, etc.

**NICHT enthalten:** Spark deployment code (ist in `.gitignore`)

### Repository 2: `D:\ai\spark` (Deployment Repo)

**Remote:** `gepetto-spark` auf GitHub  
**Branch:** `main`  
**Inhalt:**
- Production code (Router, UI)
- `router/app/config/engines.yaml`
- `router/app/main.py`
- `ui/index.html`
- Service definitions (systemd)
- Backup/restore tools

**Spark-Pfad:** `~/gepetto-spark/` auf DGX Spark

---

## 3️⃣ Spark Deployment Workflow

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
git pull origin main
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
| `D:\ai\spark\ui\index.html` | `~/gepetto-spark/ui/index.html` | Browser UI |
| `D:\ai\spark\router\app\main.py` | `~/gepetto-spark/router/app/main.py` | Router API |

---

## 4️⃣ LLM Start Protocol

**Always load:** `Status.md` via MCP 

**Context Loading:**
1. Project Knowledge (if available in Claude Project)
2. MCP  for missing files
3. Large files: use `head`/`tail` parameters

**Token Efficiency:**
- MCP calls: 6-8k token overhead
- Avoid re-reading same file
- Code: targeted `head/tail`, never full files
- Never use: `bash_tool`, `curl`, duplicate reads

---

## 5️⃣ 6-Eyes Workflow

- **ChatGPT:** Design & strategic decisions
- **Claude:** Implementation (V1.4 headers, smoke tests, rollback snippets)
- **Mirko:** Production testing & final review

**Rule:** One chat = one module. Align before implementation.

---

## 6️⃣ Architecture Documentation(OUTDATED...Do NOT READ)

**Manual (Conceptual):**
- `Architecture.md`: Layers, flows, design rationale
- Status: Outdated (Phase 2 structure), rebuild after Phase 2.2

**Auto-Generated (Current State):**
- `docs/architecture/system-graph.mmd`
- `docs/architecture/build_report.json`
- `docs/architecture/structurizr.dsl`
- Regenerate via: `python tools/build_structurizr_map.py`
- Status: Not updated since WP-4 (do not use for current decisions)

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

**After Major Phases:**(OUTDATED...DO nOT USE)
- Run Builder (`build_structurizr_map.py`)
- Update Architecture.md
- Regenerate File_Descriptions.md

---

## 8️⃣ Branch Policy

### Architecture Repo (D:\ai)

**Development branches:** `feature/*` (e.g., `feature/wp5-external-llm`)  
**Stable branch:** `master` (deployable)  
**Merge trigger:** After WP completion + all tests passing

### Deployment Repo (D:\ai\spark)

**Stable branch:** `main`  
**Direct commits:** Allowed for config changes  
**Feature branches:** Optional for major refactors

---

## 9️⃣ Runtime Services

**This workspace contains no active runtime services.**

Phase 2.1 services (Router, UI) run directly on DGX Spark:

| Service | Port | Command |
|---------|------|---------|
| gepetto-router | 8000 | `systemctl status gepetto-router` |
| ollama | 11434 | `systemctl status ollama` |

**Historical reference (WP-4/WP-5):**
- Gateway: `uvicorn Gepetto.System.gateway.api.server:app --port 8082`
- CORDIS: `python Gepetto/CORDIS/api/cordis_service.py`
- WorkerBee: Local module (no server)

---

**Version:** v3.0 (Phase 2.7 Start)  
**Last Updated:** 2026-01-05  
**Maintainer:** Mirko Kubin
