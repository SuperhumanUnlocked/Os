# Gepetto / CORDIS – Operating Manual

**Version:** 0.3.0  
**Last Updated:** 2025-10-09  
**Author:** SuperhumanUnlocked

---

## System Overview

### Components

**MCP Servers:**
- `fs-local`: Filesystem access to D:\ai
- `git-local`: Git operations on D:\ai repository

**AI Stack:**
- Claude Desktop (Anthropic) - Queens/Orchestration
- Ollama (Local) - Worker Bees
  - Qwen 2.5 7B-Instruct (4.7 GB) - Fast drafting
  - Llama 3.2 Vision 11B (7.8 GB) - Editorial/vision

**Backup Strategy (3 Layers):**
- **Layer 1 (Primary):** GitHub Remote (git@github.com:SuperhumanUnlocked/Gepetto.git)
- **Layer 2 (Local):** Git Repository (D:\ai\.git)
- **Layer 3 (Secondary):** Google Drive Desktop App (selective folders only)

**Location:** `D:\ai\`

---

## Directory Structure

```
D:\ai\
├── gateway\              Security Gateway (Trust Levels)
├── CORDIS\               Knowledge Management (in development)
├── LLM-Team-Enviroment\  Team outputs
├── library\              Docs, prompts, templates
├── logs\                 Audit trails (not in Git)
├── models\               Ollama models (not in Git, 12+ GB)
├── outputs\              Drafts, finals, archive
├── projects\             Active projects
├── workspace\            Working directory
├── tools\                Utility scripts
├── _ops\                 Operations scripts
├── docs\                 Documentation (this file)
├── .gitignore            Git exclusions
├── .gitattributes        Line ending rules
└── GEPETTO_MASTER.md     Complete system documentation
```

---

## Branching Strategy

- `master` - Stable, production-ready
- `dev` - Active development
- `feat/*` - Feature branches
- `fix/*` - Hotfix branches

**Workflow:**
```powershell
# Start new feature
git checkout dev
git checkout -b feat/my-feature

# Work...
git add -A
git commit -m "feat: description"

# Merge back to dev
git checkout dev
git merge --no-ff feat/my-feature

# When ready for release
git checkout master
git merge --no-ff dev
git tag -a v0.x.y -m "Release description"
```

---

## Daily Routines

### Auto-Commit (Task Scheduler)

**Schedule:** Daily 23:00

**Script:** `D:\ai\_ops\auto-commit.ps1`

**Manual execution:**
```powershell
D:\ai\_ops\auto-commit.ps1
```

### Manual Commit + Push

```powershell
cd D:\ai
git add -A
git status
git commit -m "description"

# IMPORTANT: Push to GitHub for cloud backup
git push origin master
git commit -m "description"
```

---

## What NOT to Commit

**Excluded via .gitignore:**
- `models/` - Ollama models (12+ GB, re-downloadable)
- `venv/` - Python virtual environment (reproducible)
- `logs/` - Log files (transient)
- `cache/` - Temporary cache
- `workspace/*.txt, *.jsonl` - Large test outputs
- `__pycache__/` - Python bytecode
- `*.log, *.tmp, *.bak` - Temporary files

**Backed up separately:**
- Google Drive: syncs everything except above

---

## Starting / Stopping

### Claude Desktop

**Start:** Launch Claude Desktop app

**Stop:** Close app + check Task Manager for stray `Claude.exe` processes

**Restart after config changes:**
1. Close Claude Desktop completely
2. Check Task Manager → End any `Claude.exe` processes
3. Restart Claude Desktop

### Ollama

**Status check:**
```powershell
ollama list
```

**Start models:**
```powershell
ollama run qwen2.5:7b-instruct
ollama run llama3.2-vision:11b
```

---

## Release Process

```powershell
# Ensure all changes committed
git status

# Switch to master
git checkout master

# Merge dev (no fast-forward for clear history)
git merge --no-ff dev

# Tag release
git tag -a v0.x.y -m "Release: description"

# View tags
git tag -l
```

---

## Troubleshooting

### MCP Server not connecting

**Symptoms:** "Could not attach to MCP Server" error

**Solutions:**
1. Check config: `%APPDATA%\Claude\claude_desktop_config.json`
2. Verify paths are absolute: `C:\\Program Files\\nodejs\\npx.cmd`
3. Restart Claude Desktop completely
4. Check Task Manager for zombie processes

### Git "unsafe directory" error

```powershell
git config --global --add safe.directory D:/AI
```

### Line ending warnings (LF/CRLF)

These are normal on Windows and harmless. `.gitattributes` handles normalization.

### Filesystem MCP access denied

Check that path is in allowed list and uses correct case-sensitivity:
- Config uses: `D:\\AI`
- Actual path: `D:\ai` (lowercase)
- Windows is case-insensitive, but be consistent

---

## Health Checks

### Manual MCP Server test

```powershell
# Filesystem
npx -y @modelcontextprotocol/server-filesystem D:\ai

# Git
npx -y @cyanheads/git-mcp-server
```

### Pyright (Python type checking)

```powershell
pyright D:\ai\gateway
pyright D:\ai\CORDIS
```

### Git repository health

```powershell
cd D:\ai
git status
git log --oneline -10
git branch -a
```

---

## Configuration Files

### Claude Desktop Config

**Location:** `%APPDATA%\Claude\claude_desktop_config.json`

**Current config:**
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

### Git Config

**Location:** `D:\ai\.git\config`

**View:**
```powershell
git config --list --local
```

---

## Common Tasks

### Check current branch
```powershell
git branch
```

### Switch branches
```powershell
git checkout dev
git checkout master
```

### View commit history
```powershell
git log --oneline --graph --all -20
```

### Diff uncommitted changes
```powershell
git diff
```

### Stage specific files
```powershell
git add gateway/ CORDIS/
git status
git commit -m "description"
```

### Undo last commit (keep changes)
```powershell
git reset --soft HEAD~1
```

---

## Backup System Details

### Layer 1: GitHub (Primary Cloud Backup)

**Remote:** `git@github.com:SuperhumanUnlocked/Gepetto.git`

**What's backed up:**
- All files tracked by Git
- Complete version history
- All branches and tags

**What's NOT backed up:**
- `models/` (12+ GB, excluded via .gitignore)
- `venv/` (reproducible)
- `logs/` (transient)
- `cache/` (temporary)

**Frequency:** On every `git push`

**Recovery:**
```powershell
git clone git@github.com:SuperhumanUnlocked/Gepetto.git
```

### Layer 2: Local Git Repository

**Location:** `D:\ai\.git`

**Purpose:**
- Version control
- Local history
- Offline work

**Frequency:** On every commit

### Layer 3: Google Drive Desktop App

**Synced Folders (manually selected):**
- `D:\ai\CORDIS\`
- `D:\ai\docs\`
- `D:\ai\gateway\`
- *(Add more as needed)*

**NOT synced:**
- Root files like `README.md`, `GEPETTO_MASTER.md` ❌
- New subfolders (must be added manually) ❌
- `models/`, `venv/`, `cache/`, `logs/`

**Limitation:**
Google Drive Desktop doesn't sync:
1. Files directly in `D:\ai\` (only subfolders)
2. New subfolders automatically

**Workaround:** GitHub is the primary backup for all code/docs

### Backup Verification

**Check unpushed commits:**
```powershell
cd D:\ai
git log origin/master..HEAD --oneline
```

**If empty:** ✅ Everything backed up to GitHub

**If shows commits:** ⚠️ Push needed:
```powershell
git push origin master
```

---

## Security Notes

- No API keys or secrets in repository
- `.gitignore` blocks common secret patterns
- GitHub remote configured (SSH authentication)
- Google Drive as secondary backup for selected folders
- MCP servers run in read-only mode when possible

---

## Future Enhancements

- [x] Pre-commit hook for blocking forbidden files ✅
- [x] GitHub remote configured ✅
- [ ] Task Scheduler auto-push to GitHub
- [ ] Backup verification script (warns about unpushed commits)
- [ ] CI/CD pipeline (if needed)
- [ ] LFS setup for large binaries (if models must be versioned)

---

## Support & Documentation

**Main Documentation:** `D:\ai\GEPETTO_MASTER.md`

**CORDIS Documentation:**
- `D:\ai\CORDIS\CORDIS - Handover_Document.md`
- `D:\ai\CORDIS\CORDIS Phase 2 - Documentation.md`
- `D:\ai\CORDIS\CORDIS Phase 3 - Evidence Gate Planning.md`

**Session Notes:** Check `SESSION_NOTES.md` files in project folders

---

**Last Review:** 2025-10-11  
**Version:** 0.4.0  
**Next Review:** When Phase 3 complete
