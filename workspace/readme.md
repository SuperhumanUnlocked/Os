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

## 3️⃣ LLM Start Protocol (NO Claude Projects!)

**CRITICAL: All context via MCP fs-local tools!**

### First Action (Every Chat Start)

**Load Essential Context (ONE multi-read call):**
```
fs-local:read_multiple_files → 
  [
    "workspace/Status.md",
    "workspace/readme.md",
    "workspace/Phase2_Detailed_Spec.md",
    "workspace/WP4_Master_Design.md"
  ]
```

**Why these 4?**
- `Status.md`: Current milestone, WP progress, blockers
- `readme.md`: Workflow rules, this protocol
- `Phase2_Detailed_Spec.md`: Technical specs (APIs, data models)
- `WP4_Master_Design.md`: Gateway architecture (ACTIVE WP!)

**Token Cost:** ~24k (12% budget) - Essential overhead!

---

### On-Demand Context (Load when relevant)

**System Architecture:**
```
fs-local:read_text_file → workspace/Architecture.md (~8k)
```

**Creating New Files:**
```
fs-local:read_text_file → workspace/Header_Template.md (~5k)
```

**Historical Context:**
```
fs-local:read_text_file → workspace/LOG.md (tail:50 for recent)
```

---

### Project Code (ONLY when working on it!)

**DO NOT auto-load any code files!**

Load via fs-local:read_text_file ONLY when:
- Editing specific module
- Reviewing test failures  
- Debugging errors

**Use head/tail for efficiency:**
```
fs-local:read_text_file → api/server.py (head:100)
```

---

### Token Efficiency Rules

✅ **DO:**
- ONE multi-read at chat start (4 essential files)
- Use head/tail for large code files
- Load on-demand (Architecture.md, LOG.md)

❌ **DON'T:**
- Multiple single reads (wastes tokens on overhead)
- Auto-load code files "just in case"
- Load Architecture.md unless discussing design

---

### ChatGPT Workflow

**No MCP access - Mirko provides context:**
- Paste same 4 essential files manually
- Or provide handover prompt with embedded context

---

### Validation Check

At chat start, Claude confirms:
```
✅ Multi-read complete: 4 essential files loaded
✅ Status.md: Current version and phase
✅ readme.md: Workflow understood
✅ Phase2_Detailed_Spec.md: Technical specs loaded
✅ WP4_Master_Design.md: Gateway architecture loaded
✅ Working directory: D:\ai
✅ Token budget: Remaining after context load
✅ Ready to work!
```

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