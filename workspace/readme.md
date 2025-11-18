# Workspace Coordination Hub

## 1️⃣ File Description

Coordination hub for Gepetto development.

---

## 2️⃣ Workspace Files

| File | Purpose |
|------|---------|
| `Status.md` | Vision, milestones, progress, **open/deferred topics (canonical)** |
| `Phase2_Detailed_Spec.md` | Technical source of truth (v0.3.5) |
| `Architecture.md` | System overview (C4 diagrams) |
| `LOG.md` | Historical record |
| `File_Descriptions.md` | File inventory |
| `Header_Template.md` | Header standard (V1.4) |
| `WP4_Master_Design.md` | Gateway Governance (completed) |
| `WP5_Master_Design.md` | External LLM Adapters (active) |
| `readme.md` | This file (workflow + orientation) |

See `File_Descriptions.md` for complete inventory.

---

## 3️⃣ LLM Start Protocol

### Context Loading Strategy

**Claude Projects:** Core docs (Header_Template.md, Phase2_Detailed_Spec.md, Architecture.md, WP5_Master_Design.md) are pre-loaded in Project Knowledge.

**Always load via MCP at chat start:**
```
fs-local:read_text_file → workspace/Status.md
```

**Check order:** Project Knowledge → then MCP fs-local if missing

---

### On-Demand Context

**History:**
```
fs-local:read_text_file → workspace/LOG.md (tail:50)
```

**Code (only when needed):**
```
fs-local:read_text_file → <path> (use head/tail parameters)
```

---

### 🔴 CRITICAL: MCP Tool Usage

**File Access:** Use ONLY `fs-local:read_text_file` - bash/curl don't work

**Token Warning:** Each MCP call loads full tool definitions (~6-8k tokens overhead)
- Minimize file reads
- Use head/tail parameters for large files
- Check Project Knowledge FIRST before MCP
- Never read same file multiple times

**Never:**
- ❌ `bash_tool` (doesn't exist)
- ❌ `curl` for file operations
- ❌ Multiple reads of same file
- ❌ Loading full LOG.md or large code files without head/tail

---

## 4️⃣ 6-Eyes Workflow

**Roles:**
- **ChatGPT:** Strategic design, architecture, go/no-go decisions
- **Claude:** Implementation (modules, CLI, reports, tests)
- **Mirko:** Design notes, critical modules, production testing

**Flow (Design → Build → Review → Ship):**
1. ChatGPT writes 1-page design note (goal, scope, DoD)
2. Claude builds module (V1.4 header, smoke test, rollback snippet)
3. Mirko reviews code + tests in production
4. ChatGPT final go/no-go decision
5. Git commit + tag + push

**Rules:**
- 1 chat = 1 module
- V1.4 header + smoke test + rollback = mandatory
- Discuss and agree before starting any work

---

## 5️⃣ Auto-Generated Architecture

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

**Header Standard:** See Header_Template.md (V1.4)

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
   git push origin <branch> --tags
```
5. **Mirko executes commands and confirms**

Optional (when relevant):
6. DB snapshot (schema changes or major data ingestion)
7. C4 Builder run (new containers/services added)
8. Architecture.md update (system structure changed)

---

## 7️⃣ Branch Policy (WP-5)

Development for WP-5 happens exclusively on:

```
feature/wp5-external-llm
```

`master` remains stable, clean, and deployable.
Merge occurs **only after Sprint-4 completion**
(tag: `v1.12.0-wp5-complete`).

**ALWAYS check branch before commit:**
```powershell
git branch  # Must show: * feature/wp5-external-llm
```

---

## 8️⃣ Service Start Commands

> Canonical startup commands. Never guess these.

### 🔹 CORDIS (Port 8081)
```powershell
cd D:\ai
python Gepetto/CORDIS/api/cordis_service.py
```

### 🔹 Gateway (Port 8082)
```powershell
cd D:\ai
python -m uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082
```

### 🔹 WorkerBee (Local Runtime — no standalone server)

The WorkerBee currently runs **as a local Python module**, not as a standalone HTTP service.

Gateway calls WorkerBee via:
- `Gepetto.System.gateway.adapters.workerbee_client.py`
- Local function invocation (no port, no uvicorn)

**There is no WorkerBee server to start.**

A dedicated WorkerBee HTTP service may be introduced in a future WP (optional).

---

## 9️⃣ Reference for Open / Deferred Topics

All unresolved or postponed topics are listed in:

```
Status.md → Open / Deferred Topics
```

This is the **single source of truth**.
readme.md must not carry its own list.

---

## 🔟 Footer

**Version:** v2.2 (LLM Start Protocol + WP-5 + Service Commands + MCP Token Warning)
**Last Updated:** 2025-11-17
**Maintainer:** Mirko Kubin
