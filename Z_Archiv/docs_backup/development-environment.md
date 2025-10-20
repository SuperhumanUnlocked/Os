# Gepetto/CORDIS Development Environment

**Version:** 1.0.0  
**Last Updated:** 2025-10-11  
**Status:** Production  

---

## 🎯 Overview

This document describes the complete development environment for the Gepetto/CORDIS project, including all AI tool integrations, backup strategies, and workflows.

**Major Productivity Milestone (2025-10-09):**
1. ✅ Claude Desktop App with local read/write access (via MCP)
2. ✅ Complete documentation suite created and versioned
3. ✅ GitHub repository with automatic versioning
4. ✅ Google Drive selective backup configured

---

## 🤖 AI Tool Integration Matrix

| Tool | Access Method | Capabilities | Primary Use |
|------|--------------|--------------|-------------|
| **Claude Desktop** | MCP Servers (fs-local, git-local) | Full R/W on D:\ai | Code development, documentation, Git operations |
| **ChatGPT** | Notion API | R/W Notion workspace | Conceptual work, documentation, planning |
| **Gemini** | Google Drive | Read backup files | Review, backup verification, second opinion |
| **Local LLMs** | Ollama API | Local compute | Worker Bees (Qwen, Llama Vision) |

### Tool Strengths & Use Cases

**Claude (via Desktop App):**
- **Best for:** Code writing, file manipulation, Git operations
- **Access:** Full filesystem (D:\ai) + Git commands
- **MCP Servers:** 
  - `fs-local` - Read/write files
  - `git-local` - Git operations
- **Limitations:** Token limits require chat switching

**ChatGPT:**
- **Best for:** Long-form documentation, conceptual discussions
- **Access:** Notion workspace (read/write)
- **Integration:** Direct Notion API
- **Strengths:** Better at sustained context over long projects

**Gemini:**
- **Best for:** Review, analysis, verification
- **Access:** Google Drive (backup files)
- **Use Case:** Second opinion, backup verification

**Local LLMs (Ollama):**
- **Best for:** Privacy-sensitive tasks, offline work
- **Models:**
  - Qwen 2.5 7B-Instruct (4.7 GB) - Fast drafting
  - Llama 3.2 Vision 11B (7.8 GB) - Image analysis
- **Role:** Worker Bees in CORDIS architecture

---

## 🛠️ Claude Desktop MCP Setup

### Configuration File

**Location:** `%APPDATA%\Claude\claude_desktop_config.json`

**Current Config:**
```json
{
  "mcpServers": {
    "fs-local": {
      "command": "C:\\Program Files\\nodejs\\npx.cmd",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "D:\\ai"],
      "env": {"MCP_LOG_LEVEL": "info"}
    },
    "git-local": {
      "command": "C:\\Program Files\\nodejs\\npx.cmd",
      "args": ["-y", "@cyanheads/git-mcp-server"],
      "env": {"MCP_LOG_LEVEL": "info"}
    }
  }
}
```

### MCP Servers Details

#### fs-local (Filesystem Access)
- **Package:** `@modelcontextprotocol/server-filesystem`
- **Version:** Latest (official Anthropic)
- **Scope:** Full `D:\ai` directory
- **Permissions:** Read + Write
- **Security:** Official MCP, high trust

#### git-local (Git Operations)
- **Package:** `@cyanheads/git-mcp-server`
- **Version:** Auto-updated via npx (⚠️ security consideration)
- **Scope:** All Git repositories
- **Permissions:** Full Git operations
- **Security:** Community package, medium trust

### Setup Steps

1. **Install Node.js** (if not present)
2. **Create config file:**
   ```powershell
   notepad %APPDATA%\Claude\claude_desktop_config.json
   ```
3. **Paste config** (see above)
4. **Restart Claude Desktop completely**
5. **Verify in Task Manager:** Kill all `Claude.exe` processes
6. **Test:** Ask Claude to list files in D:\ai

### Troubleshooting

**"Could not attach to MCP Server":**
- Check Node.js is installed: `node --version`
- Verify config path is correct (use `\\` not `\`)
- Completely close Claude (check Task Manager)
- Restart Claude Desktop

**MCP server not responding:**
- Check `npx` works: `npx --version`
- Try manual install: `npm i -g @cyanheads/git-mcp-server`
- Check MCP logs (if available)

---

## 💾 Backup Strategy (3 Layers)

### Layer 1: GitHub (Primary Cloud Backup)

**Remote:** `git@github.com:SuperhumanUnlocked/Gepetto.git`

**What's Backed Up:**
- ✅ All Git-tracked files
- ✅ Complete version history
- ✅ All branches and tags
- ✅ Code, documentation, scripts

**What's NOT Backed Up:**
- ❌ `models/` (12+ GB, excluded)
- ❌ `venv/` (reproducible)
- ❌ `logs/` (transient)
- ❌ `cache/` (temporary)

**Frequency:** On every `git push origin master`

**Advantages:**
- Complete version control
- Free for private repos
- Accessible from anywhere
- Industry standard

**Recovery:**
```powershell
git clone git@github.com:SuperhumanUnlocked/Gepetto.git
```

### Layer 2: Local Git Repository

**Location:** `D:\ai\.git`

**Purpose:**
- Local version control
- Offline work capability
- Instant access to history
- Foundation for GitHub sync

**Frequency:** On every commit

### Layer 3: Google Drive Desktop App (Selective)

**Synced Folders (Manually Selected):**
- `D:\ai\CORDIS\`
- `D:\ai\docs\`
- `D:\ai\gateway\`
- `D:\ai\library\`
- *(Additional folders must be added manually)*

**NOT Synced:**
- ❌ **Root files** (README.md, GEPETTO_MASTER.md, etc.)
- ❌ **New subfolders** (require manual addition)
- ❌ `models/`, `venv/`, `cache/`, `logs/`

**Known Limitations:**
1. Google Drive Desktop doesn't sync files directly in `D:\ai\`
2. New subfolders under `D:\ai\` are NOT automatically added
3. Must manually add each new folder to sync list

**Why This Limitation Exists:**
- Google Drive offers:
  - Option A: Sync entire `D:\ai` (❌ too large, includes models/)
  - Option B: Select subfolders individually (✅ but manual)
- Chose Option B to save space
- Root files and new folders protected by GitHub (Layer 1)

**Setup:**
1. Install Google Drive Desktop App
2. Go to Settings → Preferences → Folders
3. Click "Add folder" 
4. Select individual folders under `D:\ai\`
5. Repeat for each folder

**Verification:**
Look for `.tmp.driveupload` files in synced folders (indicates active sync)

---

## 📝 Daily Workflows

### Starting Work

1. **Pull latest from GitHub:**
   ```powershell
   cd D:\ai
   git pull origin master
   ```

2. **Check status:**
   ```powershell
   git status
   git log --oneline -5
   ```

3. **Open Claude Desktop** and verify MCP connection

### During Work

**With Claude:**
- Direct file editing via MCP
- Git operations (commit, status, diff)
- Documentation generation

**With ChatGPT:**
- Conceptual planning in Notion
- Long-form documentation
- Architecture discussions

### Ending Work

1. **Review changes:**
   ```powershell
   git status
   git diff
   ```

2. **Commit locally:**
   ```powershell
   git add -A
   git commit -m "descriptive message"
   ```

3. **Push to GitHub:**
   ```powershell
   git push origin master
   ```

4. **Verify backup:**
   ```powershell
   # Should be empty (everything pushed):
   git log origin/master..HEAD --oneline
   ```

---

## 🔐 Security Considerations

### MCP Server Security

**Official Packages (High Trust):**
- `@modelcontextprotocol/server-filesystem` ✅
  - Created by Anthropic
  - Regular security updates
  - Well-documented

**Community Packages (Medium Trust):**
- `@cyanheads/git-mcp-server` ⚠️
  - Community-maintained
  - Auto-updated via `npx -y` (potential risk)
  - **Recommendation:** Pin version and verify hash

**Security Best Practices:**
1. Pin community package versions
2. Verify package hashes before update
3. Review code changes in updates
4. Use official packages when available
5. Monitor for unusual activity

**See:** `docs/mcp-security-policy.md` for detailed security guidelines

### Data Security

**Private by Default:**
- All code stays on local machine
- GitHub private repository
- Google Drive selective sync (not shared)
- No public exposure

**Sensitive Data:**
- `.gitignore` blocks secrets
- Pre-commit hook scans for API keys
- No credentials in code
- Environment variables for secrets

---

## 📊 Current Environment Status

### Installed Software

| Software | Version | Purpose |
|----------|---------|---------|
| Node.js | 18+ | MCP server runtime |
| Git | 2.x | Version control |
| Python | 3.10+ | CORDIS development |
| Ollama | Latest | Local LLM runtime |
| Claude Desktop | Latest | Primary AI interface |
| Google Drive Desktop | Latest | Backup layer 3 |

### Active MCP Servers

- ✅ `fs-local` - Filesystem access
- ✅ `git-local` - Git operations

### Git Status

- **Branch:** master
- **Remote:** git@github.com:SuperhumanUnlocked/Gepetto.git
- **Last Push:** 2025-10-11
- **Unpushed Commits:** 0

### Ollama Models

- Qwen 2.5 7B-Instruct (4.7 GB)
- Llama 3.2 Vision 11B (7.8 GB)

---

## 🚧 Known Issues & Limitations

### Claude Desktop

**Issue:** Token limit requires frequent chat switching
- **Impact:** Long projects need multiple chats
- **Workaround:** Session handover documents
- **Status:** No fix available

### Google Drive Sync

**Issue:** Root files not synced, new folders require manual addition
- **Impact:** Easy to forget adding new folders
- **Workaround:** GitHub is primary backup
- **Status:** By design (trade-off for space savings)

### MCP Git Server

**Issue:** Auto-updates via `npx -y` (security risk)
- **Impact:** Potential malicious update
- **Workaround:** Pin version, verify hashes
- **Status:** Action item (see security policy)

---

## 📁 Directory Structure

```
D:\ai\
├── .git\                 Git repository
├── CORDIS\               Knowledge management system
│   ├── docs\            CORDIS documentation
│   ├── api\             API implementation
│   └── _ops\            Operations (handovers, etc.)
├── docs\                Project documentation
│   ├── mcp-security-policy.md
│   └── operating-manual.md
├── gateway\             Security Gateway
├── LLM-Team-Environment\ Team collaboration (empty structure)
├── models\              Ollama models (12+ GB, not in Git)
├── _ops\                Operations scripts
│   ├── auto-commit.ps1
│   └── mcp-hashes.txt
├── README.md            Project overview
├── GEPETTO_MASTER.md    Complete documentation
└── .gitignore           Git exclusions
```

---

## 🔄 Maintenance Tasks

### Daily

- ✅ Commit work at end of day
- ✅ Push to GitHub
- ✅ Verify no unpushed commits

### Weekly

- Review MCP package updates
- Check Google Drive sync status
- Review Git log for issues

### Monthly

- Update documentation
- Security audit (see mcp-security-policy.md)
- Review and clean up old branches

---

## 📚 Related Documentation

- **[Operating Manual](docs/operating-manual.md)** - Daily workflows, Git commands
- **[MCP Security Policy](docs/mcp-security-policy.md)** - Security guidelines
- **[GEPETTO_MASTER.md](GEPETTO_MASTER.md)** - Complete project overview
- **[CORDIS README](CORDIS/README_CORDIS.md)** - CORDIS-specific documentation

---

## 🆘 Quick Help

### "I can't access files with Claude"
1. Check Claude Desktop config: `%APPDATA%\Claude\claude_desktop_config.json`
2. Restart Claude completely (kill all processes)
3. Verify Node.js is installed: `node --version`

### "Git operations not working"
1. Check `git-local` MCP server is running
2. Restart Claude Desktop
3. Try manual git command to verify it's not a Git issue

### "My changes aren't backed up"
1. Check: `git log origin/master..HEAD --oneline`
2. If commits shown: Run `git push origin master`
3. Verify on GitHub web interface

### "New folder not in Google Drive"
1. This is expected behavior
2. GitHub is primary backup (files are safe)
3. Manually add folder to Google Drive if desired

---

**Document Version:** 1.0.0  
**Created:** 2025-10-11  
**Author:** SuperhumanUnlocked + Claude  
**Next Review:** When adding new tools or making major changes