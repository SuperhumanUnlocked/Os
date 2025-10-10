# GEPETTO - Third Intelligence Hybrid System

**Version:** 0.4.0 (docs consolidation)  
**Status:** Production + CORDIS Phase 3 Development  
**Last Updated:** 2025-10-10

---

## 🚀 Quick Start

**Gepetto** is a local-first AI development environment combining human expertise, AI assistants (Claude, ChatGPT, local LLMs via Ollama), and intelligent automation for knowledge management.

### For New Users
1. Read [GEPETTO_MASTER.md](GEPETTO_MASTER.md) - Complete project overview
2. Check [04_OPERATIONS.md](docs/operating-manual.md) *(to be renamed)* - Daily workflows
3. See [CORDIS Documentation](CORDIS/) - Knowledge management system

### For Returning Users
```powershell
cd D:\ai
git status        # Check changes
git log -5        # Recent commits
```

---

## 📚 Documentation Structure

### Core System

| Document | Purpose | When to Read |
|----------|---------|--------------|
| **[GEPETTO_MASTER.md](GEPETTO_MASTER.md)** | Complete overview, philosophy, architecture | Onboarding, big picture |
| **[01_VISION.md](docs/01_VISION.md)** *(planned)* | Why Gepetto exists, philosophical foundation | Strategic decisions |
| **[02_ARCHITECTURE.md](docs/02_ARCHITECTURE.md)** *(planned)* | System structure, stack, configuration | Technical work, troubleshooting |
| **[03_SECURITY.md](docs/mcp-security-policy.md)** | Trust levels, MCP rules, risk assessment | Adding MCP servers |
| **[04_OPERATIONS.md](docs/operating-manual.md)** | Daily workflows, Git, troubleshooting | Day-to-day work |

### Subsystems

| Document | Purpose | When to Read |
|----------|---------|--------------|
| **[05_CORDIS_OVERVIEW.md](docs/05_CORDIS_OVERVIEW.md)** *(planned)* | Knowledge management entry point | CORDIS work |
| **[CORDIS Architecture](CORDIS/CORDIS - Handover_Document.md)** | Detailed CORDIS implementation | CORDIS development |
| **[CORDIS Phase 3 Planning](CORDIS/CORDIS Phase 3 - Evidence Gate Planning.md)** | Current development phase | Phase 3 work |

---

## 🏗️ System Architecture (High-Level)

```
User ↔ Queens (Claude/ChatGPT/Gemini)
         ↓
   Security Gateway (Trust Levels 1-5)
         ↓
   Worker Bees (Ollama: Qwen, Llama)
         ↓
   Knowledge (CORDIS) + Outputs
```

### What is CORDIS?

**CORDIS** (COherent Relational Dialectical Integrated System) is Gepetto's knowledge management core - treating knowledge as a **living organism** rather than accumulated data.

**Six Core Principles:**
1. **Temporal** - Knowledge expires (decay enforces renewal)
2. **Dialectical** - Every node holds thesis + antithesis
3. **Structural** - Quality = coherence, not ideology
4. **Consolidated** - Max 3 versions (evolution, not proliferation)
5. **Tested** - Automated stress tests (Challenge Source/Knot)
6. **Networked** - Changes propagate across graph

**See:** [`CORDIS/CORDIS_Philosophy.md`](CORDIS/CORDIS_Philosophy.md) for complete philosophy.

### Current Status

**Production (✅ Working):**
- Security Gateway with Trust Levels
- MCP Servers (fs-local, git-local)
- Worker Bees (Qwen 2.5 7B, Llama 3.2 Vision 11B)
- Queens orchestration (Claude, ChatGPT, Gemini)
- Git automation (pre-commit hooks, auto-commit)
- Backup strategy (Git + Google Drive + GitHub)

**In Development (🔨 CORDIS Phase 3):**
- Evidence Gate (source validation)
- Knowledge Nodes (dialectic structure)
- AI Roundtable (quality control)
- Policy-driven crawler

---

## 🔧 Quick Reference

### Location
```
D:\ai\
```

### Key Commands
```powershell
# Git
git status
git log --oneline -10
git add -A && git commit -m "message"

# Ollama
ollama list
ollama run qwen2.5:7b-instruct

# CORDIS (when API running)
curl http://127.0.0.1:8081/health
```

### Configuration Files
- **Claude MCP:** `%APPDATA%\Claude\claude_desktop_config.json`
- **Git:** `D:\ai\.git\config`
- **Security:** `D:\ai\gateway\trust_policy.json`

---

## 📊 Current Metrics

| Metric | Value |
|--------|-------|
| **Repository Size** | ~140 KB (excluding models/logs) |
| **Total Commits** | 6+ |
| **Active Branches** | 2 (master, dev) |
| **Ollama Models** | 2 (12.5 GB total) |
| **Knowledge Nodes** | 2 (CORDIS) |
| **Documentation Files** | 7 (consolidating to 6) |

---

## 🐛 Troubleshooting

### MCP not connecting?
```powershell
# Restart Claude Desktop completely
# Kill zombie processes in Task Manager
```

### Git "unsafe directory"?
```powershell
git config --global --add safe.directory D:/AI
```

### Ollama not responding?
```powershell
ollama list
ollama run qwen2.5:7b-instruct
```

**Full troubleshooting:** See [04_OPERATIONS.md](docs/operating-manual.md)

---

## 🎯 Next Milestones

- [ ] **Phase 1 Docs Consolidation** (in progress)
  - Deprecate environment-overview.md ✅
  - Create README.md ✅
  - Define Single Sources ⏳
  - Git commit ⏳

- [ ] **CORDIS Phase 3** (2-3 weeks)
  - Evidence Gate implementation
  - Knowledge Node persistence
  - AI Roundtable basic version

- [ ] **Phase 2 Docs Consolidation** (after CORDIS Phase 3)
  - Create focused docs (01-05)
  - Migrate content
  - Update cross-references

---

## 📞 Contact & Resources

**Project Owner:** SuperhumanUnlocked  
**Email:** contact@superhumanunlocked.com  
**GitHub:** [SuperhumanUnlocked/Gepetto](https://github.com/SuperhumanUnlocked/Gepetto) (Private)

**External Resources:**
- [MCP Documentation](https://modelcontextprotocol.io)
- [Ollama](https://ollama.ai)
- [Claude AI](https://claude.ai)

---

**Navigation:** This is the entry point. For detailed information, see links above.

---

**Last Updated:** 2025-10-10  
**Documentation Status:** Consolidation Phase 1 in progress
