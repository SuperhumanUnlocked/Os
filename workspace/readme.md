# Workspace Coordination Hub

**Purpose:** Central orientation for Gepetto OS development, document roles, and LLM workflow.

**Current Focus:** Phase 2.2 COMPLETE (Backend Orchestration + Telemetry). Phase 2.5 (Epoptis) next.

---

## 1️⃣ Document Hierarchy

### **Primary (Mandatory)**

| File                       | Purpose                                      |
| -------------------------- | -------------------------------------------- |
| **Status.md**              | Vision, milestones, current progress         |
| **Spark_Model_Matrix.md**  | Spark model inventory & VRAM budget          |
| **LOG.md**                 | Session history (chronological)              |
| **Header_Template.md**     | V1.4 header standard for all files           |
| **WP-2.2-Spec.md**         | Phase 2.2 spec (Backend Orchestration) - COMPLETE |

### **Reference (Historical)**

| File                        | Status                                    |
| --------------------------- | ----------------------------------------- |
| **WP-2.1b-Spec.md**         | Phase 2.1.b complete (Engine Stabilization) |
| **WP-2.1-Router-UI-Spec.md**| Phase 2.1.a complete (Router + UI)           |
| **WP5_Master_Design.md**    | WP-5 complete (External LLMs)             |
| **WP4_Master_Design.md**    | WP-4 complete (Gateway Governance)        |
| **Phase2_Detailed_Spec.md** | Archived (Phase 2 overview)               |

### **Backlog (Future Phases)**

| File                        | Purpose                                   |
| --------------------------- | ----------------------------------------- |
| **Backlog/3.5_Epoptis.md**  | Epoptis observability concept             |
| **Backlog/Phase3_Plan_*.md**| Phase 3 planning (ChatGPT/Claude views)   |
| **Backlog/CORDIS_Status.md**| CORDIS component status                   |

### **Reports**

| File                                    | Purpose                          |
| --------------------------------------- | -------------------------------- |
| **docs/design/Phase2_Completion_Report.md** | Phase 2 completion summary   |

### **Deployment Docs**

| File                          | Purpose                                   |
| ----------------------------- | ----------------------------------------- |
| **spark/docs/sglang-reference.md** | SG-Lang validation (parked)          |

### **Outdated (Rebuild After Phase 2.5)**

| File                     | Status                                        |
| ------------------------ | --------------------------------------------- |
| **Architecture.md**      | Conceptual; rebuild after Phase 2.5           |
| **File_Descriptions.md** | Auto-generated; rebuild with Builder          |
| **docs/architecture/**   | Auto-generated IST models (not current)       |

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

**Always load:** `Status.md` via MCP `fs-local:read_text_file`

**Context Loading:**
1. Project Knowledge (if available in Claude Project)
2. MCP `fs-local` for missing files
3. Large files: use `head`/`tail` parameters

**Token Efficiency:**
- MCP calls: 6-8k token overhead
- Avoid re-reading same file
- LOG.md: `tail:50` only
- Code: targeted `head/tail`, never full files
- Never use: `bash_tool`, `curl`, duplicate reads

---

## 5️⃣ 6-Eyes Workflow

- **ChatGPT:** Design & strategic decisions
- **Claude:** Implementation (V1.4 headers, smoke tests, rollback snippets)
- **Mirko:** Production testing & final review

**Rule:** One chat = one module. Align before implementation.

---

## 6️⃣ Architecture Documentation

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
2. Append to LOG.md (session summary)
3. Git commit + tag (Claude provides commands, Mirko executes)
4. Optional: DB snapshot (schema changes)

**After Spark Changes:**
1. Edit files in `D:\ai\spark` (Windows)
2. Git commit + push to `gepetto-spark`
3. SSH to Spark, `git pull origin main`
4. Restart service, test API

**After Major Phases:**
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

## 🔟 Open Topics

**Source of truth:** `Status.md → Open / Deferred Topics`

This readme maintains no separate list.

---

**Version:** v2.8 (Phase 2.2 Complete)  
**Last Updated:** 2025-12-09  
**Maintainer:** Mirko Kubin
