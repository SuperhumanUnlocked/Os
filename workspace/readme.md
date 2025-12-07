# Workspace Coordination Hub

**Purpose:** Central orientation for Gepetto OS development, document roles, and LLM workflow.

**Current Focus:** Phase 2.1.a COMPLETE (Router + UI). Phase 2.1.b (SG-Lang) next.

---

## 1️⃣ Document Hierarchy

### **Primary (Mandatory)**

| File                       | Purpose                                      |
| -------------------------- | -------------------------------------------- |
| **Status.md**              | Vision, milestones, current progress         |
| **LOG.md**                 | Session history (chronological)              |
| **Header_Template.md**     | V1.4 header standard for all files           |
| **WP-2.1b-Spec.md**        | Active spec for Phase 2.1.b (SG-Lang)        |
| **WP-2.2-Spec.md**         | Upcoming spec (Backend Orchestration)        |

### **Reference (Historical)**

| File                        | Status                                    |
| --------------------------- | ----------------------------------------- |
| **WP-2.1-Router-UI-Spec.md**| WP-2.1.a complete (Router + UI)           |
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

### **Outdated (Rebuild After Phase 2.2)**

| File                     | Status                                        |
| ------------------------ | --------------------------------------------- |
| **Architecture.md**      | Conceptual; rebuild after Phase 2.2           |
| **File_Descriptions.md** | Auto-generated; rebuild with Builder          |
| **docs/architecture/**   | Auto-generated IST models (not current)       |

---

## 2️⃣ LLM Start Protocol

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

## 3️⃣ 6-Eyes Workflow

- **ChatGPT:** Design & strategic decisions
- **Claude:** Implementation (V1.4 headers, smoke tests, rollback snippets)
- **Mirko:** Production testing & final review

**Rule:** One chat = one module. Align before implementation.

---

## 4️⃣ Architecture Documentation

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

## 5️⃣ Maintenance Checklist

**After Each WP:**
1. Update Status.md (progress, next WP)
2. Append to LOG.md (session summary)
3. Git commit + tag (Claude provides commands, Mirko executes)
4. Optional: DB snapshot (schema changes)

**After Major Phases:**
- Run Builder (`build_structurizr_map.py`)
- Update Architecture.md
- Regenerate File_Descriptions.md

---

## 6️⃣ Branch Policy

**Applies to:** Software components stored in this repository

**Development branches:** `feature/*` (e.g., `feature/wp5-external-llm`)
**Stable branch:** `master` (deployable)
**Merge trigger:** After WP completion + all tests passing

**Note:** Phase 2.1 code (Router, UI) runs on Spark hardware and is managed in separate deployment repository (`gepetto-spark`). Not committed to this repo.

---

## 7️⃣ Runtime Services

**This workspace contains no active runtime services.**

Phase 2.1 services (Router, UI) run directly on DGX Spark and are managed in separate deployment repository.

**Historical reference (WP-4/WP-5):**
- Gateway: `uvicorn Gepetto.System.gateway.api.server:app --port 8082`
- CORDIS: `python Gepetto/CORDIS/api/cordis_service.py`
- WorkerBee: Local module (no server)

---

## 8️⃣ Open Topics

**Source of truth:** `Status.md → Open / Deferred Topics`

This readme maintains no separate list.

---

**Version:** v2.6 (Phase 2.1.b alignment)  
**Last Updated:** 2025-12-07  
**Maintainer:** Mirko Kubin
