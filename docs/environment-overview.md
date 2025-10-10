> ⚠️ **DEPRECATED** (2025-10-10)
> 
> This document is no longer maintained and contains redundant information.
> 
> **Please use instead:**
> - System Architecture → [02_ARCHITECTURE.md](02_ARCHITECTURE.md) *(to be created)*
> - Daily Operations → [04_OPERATIONS.md](04_OPERATIONS.md) *(=operating-manual.md renamed)*
> - Quick Start → [README.md](README.md) *(to be created)*
>
> This file is kept for historical reference only.

---

# Gepetto Development Environment

**Version:** 0.3.0  
**Project:** Third Intelligence Hybrid System  
**Status:** Production-Ready  
**Setup Date:** October 9, 2025

---

## 📋 Overview

Gepetto is a local-first AI development environment combining human expertise, AI assistants (Claude Desktop, Ollama), and intelligent automation for knowledge management and content creation.

---

## 🏗️ Architecture Stack

### **AI Collaboration Strategy**

**Queens Layer (Orchestration & Strategy):**

| Queen | Role | Strengths | Limitations |
|-------|------|-----------|-------------|
| **Claude Desktop** (Anthropic) | Primary Executor + Co-Architect | MCP integration, direct filesystem/git access, precision, code implementation | Token limits (~190k/session), chat limits |
| **ChatGPT** (OpenAI) | Co-Architect + Strategic Planner | Workflow design, architecture decisions, strategic planning, high capacity | No direct MCP access |
| **Gemini** (Google) | Emerging Third Perspective | Alternative viewpoints, brainstorming, learning, backup capacity | Still being integrated |

**Worker Bees Layer (Execution):**

| Component | Purpose | Size | Location |
|-----------|---------|------|----------|
| **Ollama** (Local Runtime) | Fast, specialized tasks | - | Local (`models/`) |
| - Qwen 2.5 7B-Instruct | Fast text generation, drafting | 4.7 GB | Excluded from Git |
| - Llama 3.2 Vision 11B | Vision + editorial review | 7.8 GB | Excluded from Git |

**Multi-AI Orchestration Note:**  
Developer velocity exceeds single AI capacity limits. The Queens collaborate in rotation:
- **Claude** handles technical implementation with MCP access until token limits
- **ChatGPT** manages strategic planning and provides overflow capacity
- **Gemini** offers alternative perspectives and backup capacity
- This multi-AI approach enables continuous high-velocity development

### **Development Tools**
| Tool | Purpose | Configuration |
|------|---------|---------------|
| **Git** | Version control | Initialized, 6 commits, v0.3.0 |
| **GitHub** (Private) | Remote backup + collaboration | `SuperhumanUnlocked/Gepetto` |
| **Pyright** | Python type checking | Global install |
| **Node.js** | Runtime for MCP servers | v18+ required |
| **PowerShell** | Automation scripts | Windows native |

### **MCP (Model Context Protocol) Servers**
| Server | Purpose | Status |
|--------|---------|--------|
| `fs-local` | Filesystem operations on `D:\ai` | ✅ Active |
| `git-local` | Git operations (status, log, commits) | ✅ Active |

### **Backup Strategy**
| Layer | Method | Content | Frequency |
|-------|--------|---------|-----------|
| **Primary** | Local Git | Complete history, code | Every commit |
| **Secondary** | Google Drive | Active files (excludes models/venv) | Real-time sync |
| **Tertiary** | GitHub (Private) | Complete Git history | On push |

### **Automation**
| Task | Method | Schedule | Script |
|------|--------|----------|--------|
| Auto-commit | Task Scheduler | Daily 23:00 | `_ops/auto-commit.ps1` |
| Pre-commit checks | Git Hook | Every commit | `.git/hooks/pre-commit` |

---

## 📁 Directory Structure

```
D:\ai\                          # Project Root
├── .git\                       # Git repository
├── .github\                    # (Future) GitHub Actions
├── _ops\                       # Operations & automation scripts
│   └── auto-commit.ps1         # Daily auto-commit script
├── cache\                      # Temporary cache (ignored)
├── CORDIS\                     # Knowledge Management System
│   ├── adapters\               # External integrations
│   ├── api\                    # Service layer
│   ├── data\                   # SQLite DB, sources
│   ├── models\                 # AI model clients
│   ├── planner\                # Query orchestration
│   └── src\                    # Core logic
├── docs\                       # Documentation
│   └── operating-manual.md     # Complete system documentation
├── gateway\                    # Security Gateway (Trust Levels)
├── library\                    # Reference docs, prompts, templates
├── logs\                       # Application logs (ignored)
├── models\                     # Ollama models (12+ GB, ignored)
├── outputs\                    # Generated content (drafts, finals)
├── projects\                   # Active projects
├── rag_theater\                # (Deprecated) Old RAG system
├── tests\                      # Test files
├── tools\                      # Utility scripts
├── venv\                       # Python virtual environment (ignored)
├── workspace\                  # Working directory
├── .gitignore                  # Git exclusions
├── .gitattributes              # Line ending rules
└── GEPETTO_MASTER.md           # Main project documentation
```

---

## 🔧 Configuration Files

### **Claude Desktop Config**
**Location:** `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "fs-local": {
      "command": "C:\\Program Files\\nodejs\\npx.cmd",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:\\AI"],
      "env": {"MCP_LOG_LEVEL": "debug"}
    },
    "git-local": {
      "command": "C:\\Program Files\\nodejs\\npx.cmd",
      "args": ["-y", "@cyanheads/git-mcp-server"],
      "env": {"MCP_LOG_LEVEL": "debug"}
    }
  }
}
```

### **Git Configuration**
```bash
# Repository
Branch: master (stable), dev (work)
Remote: git@github.com:SuperhumanUnlocked/Gepetto.git
Tag: v0.3.0

# User
Name: SuperhumanUnlocked
Email: contact@superhumanunlocked.com

# Safe Directory
C:/Users/MiNi/.gitconfig: safe.directory=D:/AI
```

### **Ignored Content** (`.gitignore`)
```
models/          # 12+ GB Ollama models (re-downloadable)
venv/            # Python virtual environment (reproducible)
logs/            # Log files (transient)
cache/           # Temporary cache
__pycache__/     # Python bytecode
*.log, *.tmp     # Temporary files
workspace/*.txt  # Large test outputs
```

---

## 🚀 Quick Start

### **Prerequisites**
- Windows 10/11
- Node.js 18+
- Git
- Python 3.11+
- Claude Desktop (Anthropic subscription)
- Ollama (with downloaded models)

### **Setup Steps**

1. **Clone Repository:**
   ```powershell
   git clone git@github.com:SuperhumanUnlocked/Gepetto.git D:\ai
   cd D:\ai
   ```

2. **Install Node Dependencies** (for MCP):
   ```powershell
   npm i -g pyright
   # MCP servers are installed on-demand via npx
   ```

3. **Python Environment:**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt  # (if exists)
   ```

4. **Configure Claude Desktop:**
   - Copy config from `docs/operating-manual.md`
   - Paste into `%APPDATA%\Claude\claude_desktop_config.json`
   - Restart Claude Desktop

5. **Verify Setup:**
   ```powershell
   git status           # Should be clean
   pyright --version    # Should show 1.1.406+
   ollama list          # Should show qwen2.5, llama3.2-vision
   ```

---

## 🔄 Daily Workflow

### **Morning:**
```powershell
cd D:\ai
git status                    # Check uncommitted changes
git log --oneline -5          # Recent commits
```

### **Development:**
1. Work in Claude Desktop (with MCP access)
2. Make changes to code/docs
3. Changes auto-committed at 23:00 (or manual)

### **Manual Commit:**
```powershell
git add -A
git status
git commit -m "feat(component): description"
git push
```

### **Evening:**
- Auto-commit runs at 23:00
- Google Drive syncs automatically
- No manual action required

---

## 🛡️ Safety Features

### **Pre-commit Hook**
Blocks commits containing:
- Files > 10 MB
- `models/`, `logs/`, `cache/` directories
- `.env`, `.key`, `.pem` files
- Patterns: `API_KEY`, `SECRET`, `TOKEN`

### **Auto-commit Script**
- Runs daily at 23:00
- Only commits if changes exist
- Descriptive timestamp in commit message
- Logs to console

### **Backup Redundancy**
| Scenario | Recovery Method |
|----------|-----------------|
| Accidental deletion | `git checkout <file>` |
| Bad commit | `git reset --soft HEAD~1` |
| Local disk failure | Restore from Google Drive or GitHub |
| Corrupted repo | Clone from GitHub |

---

## 📊 Metrics & Status

### **Repository Stats** (as of 2025-10-09)
- **Total Commits:** 6
- **Branches:** 2 (master, dev)
- **Tags:** 1 (v0.3.0)
- **Files Tracked:** 61
- **Total Lines:** ~7,500
- **Repository Size:** ~140 KB (excluding ignored files)

### **AI Model Stats**
| Model | Size | Purpose | Status |
|-------|------|---------|--------|
| Qwen 2.5 7B | 4.7 GB | Fast drafting | Installed |
| Llama 3.2 Vision 11B | 7.8 GB | Vision + review | Installed |

### **Backup Status**
- **Google Drive:** Real-time sync (except models/)
- **GitHub:** Last push 2025-10-09, in sync
- **Local Git:** Clean working tree

---

## 🔗 Key Resources

### **Documentation**
- [Operating Manual](docs/operating-manual.md) - Complete system guide
- [GEPETTO_MASTER.md](GEPETTO_MASTER.md) - Project overview
- [CORDIS Documentation](CORDIS/) - Knowledge system docs

### **External Links**
- [GitHub Repository](https://github.com/SuperhumanUnlocked/Gepetto) (Private)
- [Anthropic Claude](https://claude.ai) - AI Platform
- [Ollama](https://ollama.ai) - Local AI Runtime

### **Community**
- [MCP Documentation](https://modelcontextprotocol.io)
- [Claude Code Best Practices](https://anthropic.com/engineering/claude-code-best-practices)

---

## 🐛 Troubleshooting

### **Common Issues**

**MCP Server not connecting:**
```powershell
# Restart Claude Desktop completely
# Check Task Manager for zombie processes
# Verify config: %APPDATA%\Claude\claude_desktop_config.json
```

**Git "unsafe directory" error:**
```powershell
git config --global --add safe.directory D:/AI
```

**Pre-commit hook blocking valid commits:**
```powershell
# Temporarily bypass (use with caution)
git commit --no-verify -m "message"
```

**Ollama model not responding:**
```powershell
ollama list               # Check if loaded
ollama run qwen2.5:7b-instruct  # Test manually
```

---

## 🎯 Next Steps (Phase 5+)

- [ ] CORDIS Evidence Gate implementation
- [ ] Knowledge Node schema design
- [ ] AI Roundtable (3-role system)
- [ ] GitHub Actions CI/CD (optional)
- [ ] Expanded test coverage

---

## 📞 Contact & Support

**Project Owner:** SuperhumanUnlocked  
**Email:** contact@superhumanunlocked.com  
**GitHub:** [@SuperhumanUnlocked](https://github.com/SuperhumanUnlocked)

---

**Last Updated:** 2025-10-09  
**Environment Version:** 0.3.0  
**Status:** ✅ Production-Ready
