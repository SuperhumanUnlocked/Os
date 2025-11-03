# Workspace

**Purpose:** LLM Coordination & Documentation Hub

This directory contains essential files for managing the Gepetto OS project and coordinating with AI assistants.

---

## 📁 Files Overview

| File | Purpose |
|------|---------|
| **Status.md** | Phase 2B central tracking: current WP, milestones, all work packages |
| **Phase2_Detailed_Spec.md** | Technical specification v0.3.2 (single source of truth) |
| **LOG.md** | Completed projects, historical record |
| **Architecture.md** | System overview, flows, C4 diagrams |
| **File_Descriptions.md** | Detailed file inventory |
| **Template_Header_1.3.md** | Standard file header template (V1.3) |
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

## 🤖 Chat Start Protocol

**For LLM Context Loading (optimal token efficiency):**

1. **Always load first:** `README.md` (this file) - navigation & orientation
2. **Core working file:** `Status.md` - current WP, milestones, compact WP overview
3. **On-demand reference:** `Phase2_Detailed_Spec.md` - technical details when needed
4. **Optional context:** `Architecture.md`, `Template_Header_1.3.md` - load if relevant

**Memory hint for LLM:**  
*"Phase 2B active; current WP in Status.md; technical details in Spec; refer to Status.md for what to work on next."*

**Estimated token budget:**
- README.md: ~800 tokens
- Status.md: ~2,300 tokens  
- Phase2_Detailed_Spec.md: ~16,000 tokens
- **Total:** ~19,100 tokens (90% context remaining for work)

---

## 💡 Key Principles

- **Status.md** = NOW (current WP, next actions, progress tracking)
- **Phase2_Detailed_Spec.md** = HOW (technical details, schemas, acceptance criteria)
- **LOG.md** = DONE (completed projects, history)
- **Architecture.md** = STRUCTURE (system overview, flows, C4 diagrams)
- Keep everything short and token-efficient
- No duplicate information across files

---

## 🎯 Navigation

**Need to know:**
- What we're working on? → Status.md
- Technical details for current WP? → Phase2_Detailed_Spec.md
- How system works? → Architecture.md
- What we completed? → LOG.md
- What files exist? → File_Descriptions.md
- How to write headers? → Template_Header_1.3.md

---

---

## 🤖 Auto-Generated Architecture

**Build System:** YAML Headers → Structurizr/Mermaid

### Two Complementary Views

**1. workspace/Architecture.md** - Conceptual Overview
- Human-readable flows, layers, design rationale
- Manually maintained, stable over time
- **Load on-demand:** When discussing system structure or design decisions

**2. docs/architecture/** - Auto-Generated IST (Current State)
- `system-graph.mmd` - Mermaid diagram (Component Graph)
- `structurizr.dsl` - C4 model for Structurizr tools
- `build_report.json` - Build metadata & validation stats
- **Updated automatically:** `python tools/build_structurizr_map.py`

**When to use which:**
- Discussing "Why?" or "How does X work?" → Architecture.md
- Need current component list or relationships → docs/architecture/

### Header Standard
📄 [Template_Header_1.3.md](./Template_Header_1.3.md)

---

**Last Updated:** 2025-11-01  
**Maintainer:** Mirko Kubin
