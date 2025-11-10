---

## 1️⃣ Filedescription

Coordination hub Gepetto development.

---

## 2️⃣ Workspace Files

| File | Purpose |
|------|---------|
| `Status.md` | Vision, Milestone, Progress (start here!) |
| `Phase2_Detailed_Spec.md` | Technical source of truth (v0.3.5) |
| `Architecture.md` | System overview (C4 diagrams) |
| `LOG.md` | Completed sessions (historical record) |
| `File_Descriptions.md` | File inventory (all workspace files) |
| `Header_Template.md` | Header standard for all files |
| `readme.md` | This file (workflow + orientation) |

See `File_Descriptions.md` for complete inventory.

---

## 3️⃣ LLM Start Protocol

**Context files for understanding project state:**
- `readme.md` (workflows, conventions - in Claude Project)
- `Phase2_Detailed_Spec.md` (WP specifications - in Claude Project)
- `Architecture.md` (system overview - in Claude Project)
- `Template_Header.md` (V1.4 standard - in Claude Project)
- `File_Descriptions.md` (file inventory - in Claude Project)
- `Status.md` (current focus - **LOAD via MCP at chat start**)

**Claude Projects:** Core docs pre-loaded, only Status.md needs MCP load
**ChatGPT:** All files must be provided in chat context

**Claude-specific rules:**
- PowerShell commands: Suggest to Mirko, never execute directly (token efficiency)
- File operations: Use fs-local tools, minimize reads
- Large files: Read with `head`/`tail` parameters when possible

---

## 4️⃣ 6-Eyes Workflow

**Roles:**
- **ChatGPT:** Strategic design, go/no-go decisions
- **Claude:** Implementation (modules, CLI, reports, tests)
- **Mirko:** Design-notes, critical modules, production testing

**Flow (Design → Build → Review → Ship):**
1. ChatGPT writes 1-page design-note (goal, scope, DoD)
2. Claude builds module (V1.3 header, smoke test, rollback snippet)
3. Mirko reviews code + tests in production
4. ChatGPT final go/no-go decision
5. Git commit + tag + push

**Rules:**
- 1 chat = 1 module
- V1.3 header + smoke test + rollback = mandatory
- Discuss and agree before starting any work

---

## 5️⃣ Auto-Gen. Architecture

**Build System:** YAML Headers → Structurizr/Mermaid

**Two Complementary Views:**

**1. workspace/Architecture.md** - Conceptual Overview
- Human-readable flows, layers, design rationale
- Manually maintained, stable over time
- Load on-demand: When discussing system structure or design decisions

**2. docs/architecture/** - Auto-Generated IST (Current State)
- `system-graph.mmd` - Mermaid diagram (Component Graph)
- `build_report.json` - Build metadata & validation stats
- `structurizr.dsl` - C4 model for Structurizr tools
- Updated automatically: `python tools/build_structurizr_map.py`

**When to use which:**
- Discussing "Why?" or "How does X work?" → Architecture.md
- Need current component list or relationships → docs/architecture/

**Header Standard:** See [Template_Header.md](./Template_Header.md) (V1.4)

---

## 6️⃣ Maintenance Checklist

**Before starting any work:**
- Discuss scope and approach with Mirko
- Get agreement before implementation

**After each WP completion:**

Always:
1. Update `Status.md` (WP progress, next WP scope)
2. Bump `Phase2_Detailed_Spec.md` version (vX.Y.Z + update note)
3. Append to `LOG.md` (session summary with stats)
4. **Claude provides PowerShell commands for Git:**
```powershell
   git add <files>
   git commit --no-verify -m "..."
   git tag vX.Y.Z -m "..."
   git push origin master --tags
```
5. **Mirko executes commands and confirms**

Optional (when relevant):
6. DB snapshot (schema changes or major data ingestion)
7. C4 Builder run (new containers/services added)
8. Architecture.md update (system structure changed)

---

## 7️⃣ Footer

**Version:** v2.0 (6-Eyes Workflow)  
**Last Updated:** 2025-11-04  
**Maintainer:** Mirko Kubin