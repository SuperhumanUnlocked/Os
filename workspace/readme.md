# Workspace

**Purpose:** LLM Coordination & Documentation Hub

This directory contains essential files for managing the Gepetto OS project and coordinating with AI assistants.

---

## 📁 Files Overview

| File | Purpose |
|------|---------|
| **Status.md** | Current focus, open tasks, next steps |
| **LOG.md** | Completed projects, historical record |
| **Architecture.md** | System overview, flows, C4 diagrams |
| **File_Descriptions.md** | Detailed file inventory |
| **Template_Header.md** | Standard file header template (V1.2.2) |
| **readme.md** | This file - workspace guide |

---

## 🔄 How We Work

### For Active Work
1. Check **Status.md** for current focus
2. Review **Architecture.md** for system understanding
3. Update Status.md as work progresses

### When Completing Work
1. Move completed items from Status.md → **LOG.md**
2. Update Architecture.md if structure changed
3. Keep Status.md focused on CURRENT work only

### For File Management
1. Use **Template_Header.md** for new files
2. Update **File_Descriptions.md** when adding files
3. Keep documentation concise (token-efficient)

---

## 💡 Key Principles

- **Status.md** = NOW (open tasks, current focus)
- **LOG.md** = DONE (completed projects, history)
- **Architecture.md** = HOW (system structure, flows)
- Keep everything short and token-efficient
- No duplicate information across files

---

## 🎯 Navigation

**Need to know:**
- What we're working on? → Status.md
- How system works? → Architecture.md
- What we completed? → LOG.md
- What files exist? → File_Descriptions.md
- How to write headers? → Template_Header.md

---

---

## 🤖 Auto-Generated Architecture

**Build System:** YAML Headers → Structurizr/Mermaid

### Generated Artifacts
📂 [docs/architecture/](../docs/architecture/)
- System Graph (Mermaid)
- Structurizr DSL (C4)
- Build Report (JSON)
- IST from Headers

### Update Process
```bash
python tools/build_structurizr_map.py
```

### Header Standard
📄 [Template_Header_1.3.md](./Template_Header_1.3.md)

---

**Last Updated:** 2025-11-01  
**Maintainer:** Mirko Kubin
