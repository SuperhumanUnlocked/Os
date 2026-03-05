# Phase 2.11 — Hardware Migration: Concept

**Version:** v0.5.0 (move .gitignore change to post-migration)
**Date:** 2026-03-04
**Author:** Claude + Mirko
**Review 1:** ChatGPT — ✅ reviewed 2026-03-04
**Review 2:** Gemini — ✅ reviewed 2026-03-04
**Implementation:** Claude (scripts/docs) + Mirko (execution)
**Testing:** Mirko on ASUS ProArt P16

**Review Integration (v0.3.0):**
- ChatGPT: 6 corrections integrated (Robocopy flags, Long Paths, Git identity, PYTHONPATH, git fsck, copy exclusions)
- Gemini: 5 corrections integrated (Execution Policy, SSH permissions, Defender/Firewall, Robocopy simplification, Claude Desktop AppData)

**v0.4.0 Changes:**
- Section 3.4 updated: severity column replaces check command, severity model reference added
- Section 3.4 Windows System Config: Long Paths gets post-fix notes (restart + git config), Execution Policy uses Golden Path bypass
- Section 3.5 replaced: setup.ps1 design fully delegated to `Phase_2.11.1_Setup_Modernization_Concept.md` (v0.2.0)
- Section 4 Q4 updated: auto-install now supported via winget (supersedes "print only")
- Section 5.1 updated: setup.ps1 is now major rewrite (~300 lines), master.md Golden Path update added
- Section 9 updated: steps renumbered, setup.ps1 references fragment, Golden Path command used, GATEs explicit
- Section 11 updated: references fragment for setup.ps1 design

---

## 1. Context

Phase 2.10 (Portability) made the entire Gepetto stack path-independent: BundleRoot resolution via marker file, ENV-first configuration, no hardcoded paths. This was explicitly done to enable Phase 2.11 — the hardware migration.

**Trigger:** Migration from current development machine to ASUS ProArt P16 (H7606WX-XH99T) with dual 4TB SSDs. Second SSD (`D:\`) dedicated to Gepetto development.

**In Scope:**
- Environment requirements analysis and `setup.ps1` modernization (auto-install, pre-flight checks)
- Dependency cleanup (`asyncssh` removal, `pydantic-settings` addition)
- Full copy of both repos from old machine to new machine (excluding disposable artifacts)
- Directory restructuring (`D:\ai` → `D:\Lab`, `D:\ai\spark` → `D:\Lab\Spark`)
- Post-migration adjustments (venv, runtime.local.json, .gitignore, system config)
- Windows system configuration (Long Paths, Execution Policy, Defender exclusion)
- Claude Desktop MCP configuration update (fs-local, gepetto-access paths)
- Validation (all test suites, smoke tests, Workbench startup)
- Master.md update to reflect new structure
- Decommissioning plan for old machine

**Not in Scope:**
- Spark hardware changes (DGX Spark stays at 192.168.50.151)
- Code refactoring or feature work
- Z_Archiv cleanup (deferred to future phase)
- Directory case-normalization (deferred — would require import refactoring)
- Git history rewrite or repo consolidation
- CORDIS dependency consolidation (not yet integrated into Workbench)

---

## 2. Current State (IST Analysis)

### 2.1 What Works

Two Git repositories, both clean:

| Repo | Path | Remote | Branch | Status |
|------|------|--------|--------|--------|
| Main | `D:\ai` | `git@github.com:SuperhumanUnlocked/Gepetto.git` | master | Clean (2 files moved to Finished/) |
| Spark | `D:\ai\spark` | `https://github.com/SuperhumanUnlocked/gepetto-spark.git` | main | Clean |

Spark is nested inside Main's directory tree but gitignored via `spark/` entry in `D:\ai\.gitignore`.

Key infrastructure:
- **BundleRoot resolution:** Via `config/runtime.json` marker file (Phase 2.10.1)
- **ENV-first config:** All services read `GEPETTO_*` ENV vars, no hardcoded paths
- **Start script:** `Start_Gepetto_Workbench.ps1` uses Config Layer for all paths/ports; **sets PYTHONPATH automatically** — no manual ENV required for normal operation
- **PYTHONPATH:** Set automatically by Start script to RepoRoot. Manual `$env:PYTHONPATH` only needed for isolated test runs outside the start script.
- **venv:** Single venv at `D:\ai\Gepetto\venv\`, Python 3.14.0, home=`C:\Python314`
- **Caddy:** Binary at `D:\ai\Gepetto\tools\caddy\caddy.exe` (gitignored)
- **Secrets:** `.env.local` at `D:\ai\Gepetto\.env.local` (gitignored)
- **Runtime config:** `D:\ai\Gepetto\config\runtime.local.json` (gitignored)
- **Access Service data:** `D:\ai\Gepetto\services\access\data/` (gitignored)
- **Claude Desktop MCP config:** `%APPDATA%\Claude\claude_desktop_config.json` — references `D:\ai` paths for `fs-local` and `gepetto-access` MCP servers

Remote status:
- Main: `master` is `fast-forwardable` — needs push before migration
- Spark: `main` is up to date

### 2.2 What's Missing / Broken

**setup.ps1 gaps:**
The current `setup.ps1` checks Python and creates venv, but does NOT check: Node.js, Git, OpenSSH, PowerShell version (only enforces via `#Requires`), Windows Terminal, Long Paths registry, Execution Policy. No auto-install capability exists.

**requirements.txt issues:**
- `asyncssh` in Router's `requirements.txt` is a dead dependency — code uses OpenSSH subprocess (`ssh_runner.py`)
- `pydantic-settings` missing from main `requirements.txt` (only in Router's local one)
- CORDIS has separate `requirements.txt` (Flask, BS4) — intentionally not consolidated

**Structural issue:**
Spark repo nested inside Main (`D:\ai\spark` inside `D:\ai`) relies on `.gitignore` — fragile.

### 2.3 Already Completed (Prerequisites)

- ✅ Phase 2.10 — Full portability (BundleRoot, ENV-first, Config Layer)
- ✅ Phase 2.10b — Access Service bug fixes
- ✅ Phase 2.10c — Access Service stabilization
- ✅ Phase 2.10d — MCP Adapter hot-reload
- ✅ All test suites green: Config (30), Access (165), Router (47)
- ✅ Tagged `v2.10.0` on master

---

## 3. Design

### 3.1 Approach

**Two-phase migration:** First prepare the environment (setup.ps1 modernization + dependency cleanup on old machine), then copy-based migration to new machine.

**Copy-based migration** (not git clone): The directory tree is copied to `D:\Lab`, preserving git-tracked AND gitignored files (secrets, config, databases). Disposable artifacts (venv, caches) are excluded from the copy.

**Sibling layout:** Spark moves from nested (`D:\ai\spark`) to sibling (`D:\Lab\Spark`).

### 3.2 Key Decisions

| # | Decision | Rationale | Alternative Rejected |
|---|----------|-----------|---------------------|
| 1 | **Target path: `D:\Lab`** | Short, clear, entire second SSD for development | `D:\GepettoLab` (too long) |
| 2 | **Sibling layout** | Eliminates nested-repo fragility | Nested repo, Monorepo |
| 3 | **Copy, not clone** | Preserves all local state (secrets, DBs, config) | `git clone` (loses gitignored files) |
| 4 | **Modernize setup.ps1 with winget auto-install** | Single entry point, interactive, DRY | Print-only (old design), separate preflight script |
| 5 | **Remove asyncssh** | Dead dependency | Keep (bloat) |
| 6 | **CORDIS deps stay separate** | Not integrated into Workbench yet | Consolidate (premature) |
| 7 | **Old machine as fallback** | Zero-risk decommission | Immediate wipe |
| 8 | **Exclude venv/caches from copy** | Saves GB, reduces Defender stress, venv rebuilt anyway | Copy everything then delete (wasteful) |
| 9 | **No ACL copy** | Different user profile on new machine; ACLs cause permission issues | `/COPYALL` (requires Admin, breaks SSH keys) |

### 3.3 Directory Mapping

```
OLD (D:\ai)                          NEW (D:\Lab)
─────────────────────────────────    ─────────────────────────────────
D:\ai\                          →    D:\Lab\                    (Git repo: Main)
D:\ai\Gepetto\                  →    D:\Lab\Gepetto\            (BundleRoot)
D:\ai\workspace\                →    D:\Lab\workspace\
D:\ai\docs\                     →    D:\Lab\docs\
D:\ai\Knowledgebase\            →    D:\Lab\Knowledgebase\
D:\ai\tools\                    →    D:\Lab\tools\
D:\ai\Z_Archiv\                 →    D:\Lab\Z_Archiv\
D:\ai\.git\                     →    D:\Lab\.git\

D:\ai\spark\                    →    D:\Lab\Spark\              (Git repo: Spark, separate)
```

**PYTHONPATH:** Set automatically by `Start_Gepetto_Workbench.ps1` to RepoRoot (`D:\Lab`).
**BundleRoot:** Auto-detected via `config/runtime.json` marker — no change needed.

### 3.4 Environment Requirements Matrix

#### System-Level (must be installed/configured before copy)

| Tool | Min. Version | Current | Used By | Install via | Severity |
|------|-------------|---------|---------|-------------|----------|
| Python | ≥ 3.12 | 3.14.0 | Everything | `winget install Python.Python.3.14` | **FATAL** |
| **Node.js** | **≥ 18 LTS** | — | **MCP servers (git-local, fs-local) via npx** | `winget install OpenJS.NodeJS.LTS` | **BLOCKING WARN** |
| PowerShell | ≥ 7.4 | — | setup.ps1, Start script | `winget install Microsoft.PowerShell` | **INFO** |
| Git | any recent | — | Repo ops, Spark deploy | `winget install Git.Git` | **BLOCKING WARN** |
| OpenSSH Client | built-in | — | ssh_runner.py, Spark SSH | Windows Optional Feature | **BLOCKING WARN** |
| Windows Terminal | any recent | — | Start script (preferred) | `winget install Microsoft.WindowsTerminal` | **INFO** |

**Severity model:** FATAL (abort) → BLOCKING WARN (continue, highlighted in summary with impact) → WARN → INFO. See `Phase_2.11.1_Setup_Modernization_Concept.md` for full severity definitions and user interaction model.

#### Windows System Configuration (new machine gates)

| Setting | Why | Command | Post-Fix |
|---------|-----|---------|----------|
| **Long Paths enabled** | Git + Python + venv paths exceed 260 chars | `reg add HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled /t REG_DWORD /d 1 /f` (Admin) | Close shell / re-login, may require reboot. Also: `git config --global core.longpaths true` |
| **Execution Policy** | PowerShell blocks scripts by default on new systems | Golden Path: `pwsh -ExecutionPolicy Bypass -File .\setup.ps1` | No permanent change needed; bypass flag handles it |
| **Defender Exclusion** | Realtime scan on venv/pip/tests causes massive slowdown | Add `D:\Lab` to Defender exclusion list (Settings → Virus → Exclusions) | — |
| **Firewall** | Caddy + Uvicorn will trigger firewall popup on first start | Expected behavior — allow on private network when prompted | — |

#### Python Packages (via pip, managed by setup.ps1)

**Workbench runtime (in main `requirements.txt` — Source of Truth for runtime deps):**

| Package | Used By | Status |
|---------|---------|--------|
| fastapi ≥0.104,<1.0 | Access, Router | ✅ |
| uvicorn[standard] ≥0.24,<1.0 | Access, Router | ✅ |
| httpx ≥0.27,<1.0 | Router | ✅ |
| pydantic ≥2.0,<3.0 | Router | ✅ |
| pydantic-settings ≥2.1,<3.0 | Router | ❌ **MUST ADD** |
| pyyaml ≥6.0,<7.0 | Access, Router, Config | ✅ |
| fastmcp ≥2.0,<3.0 | Access MCP Adapter | ✅ |
| pytest ≥8.0,<9.0 | Tests | ✅ |
| pytest-asyncio ≥0.23,<1.0 | Tests | ✅ |

**To remove:** `asyncssh` from Router's `requirements.txt` (dead dependency).

**Requirements rule:** Main `requirements.txt` is the single Source of Truth for runtime dependencies. Service-level `requirements.txt` files (e.g. Router's) are reference documentation only — not used by `setup.ps1`.

**NOT consolidated:** CORDIS deps (Flask, BS4) — separate component, not in Workbench.

#### Binaries (gitignored, come via copy)

| Binary | Path | Source |
|--------|------|--------|
| caddy.exe | `Gepetto/tools/caddy/caddy.exe` | caddyserver.com |

#### NOT required

| Tool | Reason |
|------|--------|
| Docker | Only on Spark |
| PyTorch | Only on Spark |

### 3.5 setup.ps1 Enhancement Design

**Full design delegated to:** `Phase_2.11.1_Setup_Modernization_Concept.md` (v0.2.0)

**Summary of key design decisions:**

- **Two operating modes:** Interactive (winget available → auto-install with user prompt) vs. Diagnostic (no winget → print manual commands). Determined at script startup.
- **Golden Path for first run on fresh machine:** `pwsh -ExecutionPolicy Bypass -File .\setup.ps1`
- **`#Requires -Version 7.4` stays** in the script (PS 5.1 parser would break on PS7 syntax even without `#Requires`). Golden Path handles both PS version and Execution Policy.
- **Four severity levels:** FATAL (abort) → BLOCKING WARN (continue, red in summary with impact description) → WARN (yellow) → INFO
- **Three-tier summary** at end of script with Environment Report (copy-pasteable one-liner for diagnostics)
- **winget fail-path:** exit code logged, `winget source update` hint, manual retry command
- **venv Python mismatch detection:** if venv built with different Python version → prompt to rebuild (default: Yes)
- **Long Paths:** registry fix + `git config --global core.longpaths true` + restart hint
- **Requirements Source of Truth:** Main `requirements.txt` is the single SoT for runtime. Router's local file is reference only.

See fragment for: tool registry, user interaction model, helper function design, full flow diagram, all 12 resolved review questions.

### 3.6 Transfer & Robocopy Strategy

**Transfer method:** Network share over LAN. Both machines are on the same network (via Spark infrastructure).

**Preparation (old machine):**
1. Share `D:\ai` as a network share (e.g. `\\OLD-PC\ai`, read-only is sufficient)
2. Ensure share is accessible from ASUS: `dir \\OLD-PC\ai` from ASUS PowerShell

**Excluded from copy (~30 GB saved):**

| Directory | Size | Reason |
|-----------|------|--------|
| `models/` | ~28 GB | Ollama blobs — Ollama runs on Spark, not locally |
| `Gepetto/venv/` | ~500 MB | Rebuilt via setup.ps1 (pyvenv.cfg not portable) |
| `spark/` | — | Copied separately as sibling `D:\Lab\Spark` |
| `*/__pycache__/` | — | Regenerated on import |
| `.pytest_cache/` | — | Regenerated on test run |
| `Z_Archiv/rag_theater/.venv/` | — | Obsolete experiment venv |

**Main repo copy** (run from ASUS):
```powershell
robocopy \\OLD-PC\ai D:\Lab /E /DCOPY:DAT /COPY:DAT /XJ /R:3 /W:5 /MT:8 ^
  /XD "spark" "models" "Gepetto\venv" "Gepetto\.pytest_cache" ^
      "Gepetto\__pycache__" "Gepetto\services\access\__pycache__" ^
      "Gepetto\services\router\__pycache__" "Z_Archiv\rag_theater\.venv" ^
  /XF "*.pyc" ^
  /LOG:D:\migration_main.log /TEE
```

**Spark repo copy** (run from ASUS):
```powershell
robocopy \\OLD-PC\ai\spark D:\Lab\Spark /E /DCOPY:DAT /COPY:DAT /XJ /R:3 /W:5 /MT:8 ^
  /XD "__pycache__" ^
  /XF "*.pyc" ^
  /LOG:D:\migration_spark.log /TEE
```

**SSH keys copy** (run from ASUS):
```powershell
robocopy \\OLD-PC\Users\Mirko\.ssh C:\Users\Mirko\.ssh /E /COPY:DAT
# Then fix permissions on private key (only current user may have access):
icacls C:\Users\Mirko\.ssh\id_* /inheritance:r /grant:r "%USERNAME%:R"
```

**Estimated transfer size:** ~2-3 GB (without models, venv, caches)
**Estimated transfer time:** ~2-5 minutes over Gigabit LAN

Key Robocopy flags:
- `/E` — copy subdirectories including empty ones
- `/COPY:DAT` — Data, Attributes, Timestamps (NO ACLs — avoids permission issues)
- `/DCOPY:DAT` — same for directories
- `/XJ` — exclude junctions/symlinks (prevents loops)
- `/MT:8` — multi-threaded (speed boost for many small files)
- `/LOG + /TEE` — log to file AND console
- `/XD` — exclude directories
- `/XF *.pyc` — exclude compiled Python files

---

## 4. Review Questions

| # | Topic | Question | Recommendation | ChatGPT | Gemini |
|---|-------|----------|----------------|---------|--------|
| 1 | Copy tool | Robocopy vs. xcopy? | **Robocopy** with corrected flags | ✅ Robocopy, fix flags | ✅ Robocopy + /MT:8 |
| 2 | Spark .gitignore | Remove `spark/` entry? | **Remove** — sibling layout | ✅ | ✅ |
| 3 | Remote branches | Clean up old feature branches? | **Yes, after validation** | ✅ | ✅ |
| 4 | Auto-install | setup.ps1 auto-run winget? | **Yes — Interactive Mode with user prompt** (supersedes v0.3.0 "print only") | ✅ (v0.3.0: print only) | ✅ (v0.3.0: print only) |
| 5 | pydantic-settings | Add to main requirements? | **Yes** | ✅ | ✅ |
| 6 | SSH key | Copy + fix permissions? | **Yes** — fix ACLs after copy | ✅ copy | ✅ fix ACLs |
| 7 | venv Python path | Delete + rebuild? | **Yes** | ✅ | ✅ |

**Additional review questions resolved in fragment:** See `Phase_2.11.1_Setup_Modernization_Concept.md` Section 4 (12 resolved questions including `#Requires`, severity model, winget fail-path, requirements truth).

---

## 5. Affected Files (Inventory)

### 5.1 WP 2.11.1 — Environment & Setup Enhancement (old machine)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/setup.ps1` | Main | Major rewrite per `Phase_2.11.1_Setup_Modernization_Concept.md`: winget auto-install, pre-flight checks, three-tier summary, environment report | ~300 total (from ~180) |
| `Gepetto/requirements.txt` | Main | Add `pydantic-settings>=2.1,<3.0` | +1 line |
| `Gepetto/services/router/requirements.txt` | Main | Remove `asyncssh==2.14.2` | -1 line |
| `workspace/master.md` | Main | Add setup.ps1 first-run Golden Path (`pwsh -ExecutionPolicy Bypass`) | ~3 lines |

### 5.2 WP 2.11.2 — Pre-Migration Cleanup (old machine)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `workspace/Finished/Phase_2.10c_*` | Main | Commit moved files (already done) | ~0 |

**Note:** `.gitignore` `spark/` removal moved to WP 2.11.4 — removing it on the old machine would cause Git to see the nested Spark repo as untracked files.

### 5.3 WP 2.11.3 — Physical Copy + System Config (new machine)

No file changes — Robocopy + SSH copy + Windows system configuration.

### 5.4 WP 2.11.4 — Post-Migration Adjustments (new machine)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `.gitignore` | Main | Remove `spark/` entry (moved from WP 2.11.2 — sibling layout makes it unnecessary) | ~1 |
| `Gepetto/venv/` | Main | Recreate via `setup.ps1` | — |
| `Gepetto/config/runtime.local.json` | Main | Verify (should auto-resolve) | ~0 |
| `Gepetto/services/access/config/claude_desktop_mcp.json` | Main | Regenerate from template | ~5 |
| `%APPDATA%\Claude\claude_desktop_config.json` | — | Update `fs-local` args `D:\\ai` → `D:\\Lab`, update `gepetto-access` args `D:/ai/Gepetto/...` → `D:/Lab/Gepetto/...` | ~5 |
| Git global config | — | Set user.name, user.email, core.autocrlf | — |

### 5.5 WP 2.11.5 — Documentation & Tag (new machine)

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `workspace/master.md` | Main | Update paths `D:\ai` → `D:\Lab`, fix repo table (2 not 3) — Golden Path already updated in WP 2.11.1 | ~40 |

---

## 6. Dependencies

```
WP 2.11.1 — Environment & Setup Enhancement
   └── independent, can be done immediately on old machine
   └── MUST complete before WP 2.11.3 (modernized setup.ps1 needed on new machine)
   └── Design: Phase_2.11.1_Setup_Modernization_Concept.md (v0.2.0)

WP 2.11.2 — Pre-Migration Cleanup
   └── independent of WP 2.11.1
   └── MUST complete before WP 2.11.3

WP 2.11.3 — Physical Copy + System Config
   └── depends on: WP 2.11.1 + WP 2.11.2
   └── requires: ASUS with D:\ SSD, PowerShell 7 installed
   └── GATE: PowerShell 7 available, then setup.ps1 handles remaining tools

WP 2.11.4 — Post-Migration Adjustments
   └── depends on: WP 2.11.3
   └── first action: delete venv, run setup.ps1

WP 2.11.5 — Documentation & Tag
   └── depends on: WP 2.11.4 (only after ALL tests pass)
```

---

## 7. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| Robocopy misses hidden files or junctions | Broken `.git` internals | `/XJ` flag + `git fsck` after copy |
| SSH key permissions after copy | Git push/pull fails silently | Fix ACLs: only current user gets read access to private key |
| Defender realtime scan on D:\Lab | venv creation + tests 10× slower | Add D:\Lab to Defender exclusion list before running setup.ps1 |
| Long Paths not enabled | Git/Python fail on deep paths | Registry check in setup.ps1 + `git config --global core.longpaths true` + restart hint |
| Firewall blocks service ports | Health checks fail on first start | Expected — allow Caddy + Python on private network |
| Python 3.14 wheel availability | Some packages may not have 3.14 wheels yet | Main requirements use range pins (≥x,<y); fallback: install 3.13 |
| Git global config missing | Commits fail or have wrong identity | Post-migration gate: set user.name, user.email, autocrlf |
| PowerShell Execution Policy | setup.ps1 refuses to run | Golden Path: `pwsh -ExecutionPolicy Bypass -File .\setup.ps1` |
| Node.js missing on ASUS | MCP servers (git-local, fs-local) won't start in Claude Desktop | setup.ps1 auto-installs via winget (BLOCKING WARN if declined) |
| winget install fails | Tool not installed | Exit code logged, `winget source update` hint, manual command printed |
| `Python.Python.3.14` winget ID invalid | Python auto-install fails | Pre-implementation gate: verify via `winget search Python.Python` |

---

## 8. Fallback Scenarios

| Scenario | Action |
|----------|--------|
| Copy fails or is incomplete | Re-copy from old machine (still intact) |
| Tests fail on new machine | Debug on new machine; old machine still has working setup |
| Spark connectivity broken | Verify network/SSH; Spark itself is unchanged |
| setup.ps1 fails on ASUS | Install missing tools manually; run again (idempotent) |
| Full rollback needed | Continue on old machine, retry later |

---

## 9. Implementation Order

| Step | WP | What | Commit Message |
|------|-----|------|----------------|
| 1 | 2.11.1 | Add `pydantic-settings` to main `requirements.txt` | `fix(deps): add pydantic-settings to main requirements` |
| 2 | 2.11.1 | Remove `asyncssh` from Router `requirements.txt` | `chore(router): remove dead asyncssh dependency` |
| 3 | 2.11.1 | Rewrite `setup.ps1` per `Phase_2.11.1_Setup_Modernization_Concept.md` (winget auto-install, pre-flight checks, three-tier summary) | `feat(setup): modernize setup.ps1 with auto-install and pre-flight checks` |
| 4 | 2.11.1 | Update `master.md` Golden Path with first-run command | `docs(master): add setup.ps1 first-run Golden Path` |
| 5 | 2.11.1 | Test modernized `setup.ps1` + run all test suites on old machine | — |
| 6 | 2.11.2 | Commit moved concept docs (already done: `2c7ea27`) | — |
| 7 | 2.11.2 | Push both repos to remote | — |
| — | — | **Note:** `.gitignore` `spark/` removal moved to WP 2.11.4 Step 22b (old machine would see Spark as untracked)** | — |
| — | — | **GATE: ASUS system ready (PowerShell 7 installed minimum)** | — |
| 9 | 2.11.3 | ASUS: Run `pwsh -ExecutionPolicy Bypass -File .\setup.ps1` (auto-installs Python, Node.js, Git; checks SSH, Long Paths) | — |
| 10 | 2.11.3 | ASUS: Enable Long Paths if setup.ps1 flagged it (Admin registry, reboot if needed) | — |
| 11 | 2.11.3 | ASUS: Add `D:\Lab` to Defender exclusion list | — |
| 12 | 2.11.3 | OLD: Share `D:\ai` as network share (read-only) | — |
| 13 | 2.11.3 | ASUS: Robocopy Main repo via LAN (excl. spark, models, venv, caches) | — |
| 14 | 2.11.3 | ASUS: Robocopy Spark repo via LAN → `D:\Lab\Spark` | — |
| 15 | 2.11.3 | ASUS: Copy `~/.ssh/` via LAN + fix private key ACLs (`icacls`) | — |
| 16 | 2.11.3 | Verify Robocopy logs for errors (both `migration_main.log` + `migration_spark.log`) | — |
| — | — | **GATE: Copy integrity verified** | — |
| 17 | 2.11.4 | `git fsck` in both repos | — |
| 18 | 2.11.4 | `git rev-parse --show-toplevel` + `git remote -v` in both repos | — |
| 19 | 2.11.4 | Set Git global config (user.name, user.email, core.autocrlf) | — |
| 20 | 2.11.4 | Delete `D:\Lab\Gepetto\venv\`, run `pwsh -ExecutionPolicy Bypass -File .\setup.ps1` | — |
| 21 | 2.11.4 | Regenerate `claude_desktop_mcp.json` from template | — |
| 22 | 2.11.4 | Update `%APPDATA%\Claude\claude_desktop_config.json`: | — |
|    |        | — `fs-local` args: `D:\\ai` → `D:\\Lab` | |
|    |        | — `gepetto-access` args: `D:/ai/Gepetto/...` → `D:/Lab/Gepetto/...` | |
| 22b | 2.11.4 | Remove `spark/` from `.gitignore` (no longer needed — Spark is sibling) | `chore(gitignore): remove spark/ (sibling layout)` |
| 23 | 2.11.4 | Run all test suites (Config 30 + Access 165 + Router 47) | — |
| 24 | 2.11.4 | Start Workbench (expect + allow Firewall popups) | — |
| 25 | 2.11.4 | Smoke tests (health endpoints, UI, Spark connection) | — |
| 26 | 2.11.4 | Test `git push` from both repos | — |
| — | — | **GATE: All tests green, Workbench runs, git push works** | — |
| 27 | 2.11.5 | Update `master.md` (paths, repo map — Golden Path already updated in WP 2.11.1) | `docs(master): update paths and repo map for D:\Lab` |
| 28 | 2.11.5 | Tag `v2.11.0` | — |

---

## 10. Testing Checklist

### WP 2.11.1 — Setup Enhancement (old machine)

| # | Test | Expected Result | Actual | Status |
|---|------|-----------------|--------|--------|
| 1 | Run modernized `setup.ps1` on old machine | All pre-flight checks pass, three-tier summary shown | | ⬜ |
| 2 | All test suites after dep changes | Config 30 + Access 165 + Router 47 green | | ⬜ |

### WP 2.11.3 — Copy Integrity (new machine)

| # | Test | Expected Result | Actual | Status |
|---|------|-----------------|--------|--------|
| 3 | Robocopy logs: zero errors | No failed files | | ⬜ |
| 4 | `git fsck` in `D:\Lab` | No corruption | | ⬜ |
| 5 | `git fsck` in `D:\Lab\Spark` | No corruption | | ⬜ |
| 6 | `git rev-parse --show-toplevel` in `D:\Lab` | `D:/Lab` | | ⬜ |
| 7 | `git rev-parse --show-toplevel` in `D:\Lab\Spark` | `D:/Lab/Spark` | | ⬜ |
| 8 | `ssh -T git@github.com` | Authentication success | | ⬜ |

### WP 2.11.4 — Validation (new machine)

| # | Test | Expected Result | Actual | Status |
|---|------|-----------------|--------|--------|
| 9 | `setup.ps1` pre-flight checks | All system tools detected | | ⬜ |
| 10 | `setup.ps1` venv + pip | venv created, deps installed | | ⬜ |
| 11 | Config Layer tests | 30 pass | | ⬜ |
| 12 | Access Service tests | 165 pass | | ⬜ |
| 13 | Router vNext tests | 47 pass | | ⬜ |
| 14 | `Start_Gepetto_Workbench.ps1` | All 3 services start (allow Firewall) | | ⬜ |
| 15 | `curl http://127.0.0.1:8100/health` | 200 OK | | ⬜ |
| 16 | `curl http://127.0.0.1:8000/api/health` | 200 OK | | ⬜ |
| 17 | `curl http://127.0.0.1:8080/access/health` | 200 OK (via Caddy) | | ⬜ |
| 18 | Browser: `http://127.0.0.1:8080` | Workbench UI loads | | ⬜ |
| 19 | UI: Ollama model chat | Response from Spark | | ⬜ |
| 20 | `git push origin master` from `D:\Lab` | Success | | ⬜ |
| 21 | `git push origin main` from `D:\Lab\Spark` | Success | | ⬜ |
| 22 | Governance Panel: change workspace root | Access Service reflects change | | ⬜ |
| 23 | Claude Desktop: MCP tools functional | fs-local and gepetto-access respond | | ⬜ |

### Verification Commands

```powershell
# === ASUS: System pre-flight (or just run setup.ps1 — it checks everything) ===
pwsh -ExecutionPolicy Bypass -File .\setup.ps1

# === ASUS: Copy integrity ===
cd D:\Lab
git fsck
git rev-parse --show-toplevel
git log --oneline -5
git remote -v

cd D:\Lab\Spark
git fsck
git rev-parse --show-toplevel
git log --oneline -5
git remote -v

# === ASUS: SSH ===
ssh -T git@github.com               # "successfully authenticated"

# === ASUS: BundleRoot ===
cd D:\Lab
D:\Lab\Gepetto\venv\Scripts\python.exe -c "from Gepetto.config.loader import get_config; print(get_config())"

# === ASUS: Test suites ===
cd D:\Lab
D:\Lab\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests\

cd D:\Lab\Gepetto\services\access
..\..\venv\Scripts\python.exe -m pytest tests\

cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m pytest services\router\tests\
```

---

## 11. Handoff Information

**General orientation:** See `workspace/Master.md`

### Key Files for This Concept

**WP 2.11.1 — Setup Enhancement:**
- **Design:** `workspace/Phase_2.11.1_Setup_Modernization_Concept.md` (v0.2.0) — full setup.ps1 design
- `Gepetto/setup.ps1` — Major rewrite with winget auto-install
- `Gepetto/requirements.txt` — Add `pydantic-settings`
- `Gepetto/services/router/requirements.txt` — Remove `asyncssh`
- `workspace/master.md` — Add Golden Path for first-run

**WP 2.11.3 — Migration:**
- `.gitignore` — Remove `spark/` before migration
- `~/.ssh/` — Copy to new machine + fix ACLs on private key

**WP 2.11.4 — Post-Migration:**
- `Gepetto/config/runtime.json` — BundleRoot marker (verify exists)
- `Gepetto/config/runtime.local.json` — Local overrides (verify paths)
- `Gepetto/.env.local` — Secrets (copied)
- `Gepetto/services/access/config/claude_desktop_mcp.json` — Regenerate from template
- `%APPDATA%\Claude\claude_desktop_config.json` — Update `fs-local` args (`D:\\ai` → `D:\\Lab`) and `gepetto-access` args
- Git global config — user.name, user.email, core.autocrlf

**WP 2.11.5 — Documentation:**
- `workspace/master.md` — All path references `D:\ai` → `D:\Lab`, repo table fix

**Context:**
- This Concept: `D:\ai\workspace\Phase_2.11_Migration_Concept.md`
- Setup Fragment: `D:\ai\workspace\Phase_2.11.1_Setup_Modernization_Concept.md`
- Predecessor: `D:\ai\workspace\Phase_2.10_Portability_Concept.md` (v1.7.1)
