# Phase 2.11.1 — Setup.ps1 Modernization: Concept Fragment

**Version:** v0.2.0 (post Triangle Review)
**Date:** 2026-03-04
**Author:** Claude + Mirko
**Parent Concept:** `Phase_2.11_Migration_Concept.md` (v0.3.0, WP 2.11.1)
**Review 1:** ChatGPT — ✅ reviewed 2026-03-04
**Review 2:** Gemini — ✅ reviewed 2026-03-04

**Review Integration (v0.2.0):**
- ChatGPT: 6 corrections integrated (#Requires decision, blocking warnings, LongPaths+git config, Execution Policy bypass, winget fail-path, requirements truth rule)
- Gemini: 3 corrections integrated (#Requires+PS5.1 parser gotcha, Execution Policy first-run bypass, winget ID verification)

---

## 1. Context & Motivation

The current `setup.ps1` (v1.0.0, Phase 2.10.5) is a bootstrap script that handles venv creation and pip install, but has significant gaps:

- **No system tool detection** beyond Python (Git, Node.js, SSH, PowerShell version, Windows Terminal are unchecked)
- **No auto-install capability** — if something is missing, the user gets no guidance
- **No Windows system config checks** (Long Paths, Execution Policy, Defender)
- **Print-only diagnostics** — the user must manually find and run install commands
- **Router has a dead dependency** (`asyncssh`) and main `requirements.txt` is missing `pydantic-settings`

Phase 2.11 requires running `setup.ps1` on a fresh ASUS ProArt P16. The script must be capable of bootstrapping a complete development environment from near-zero.

---

## 2. Current State (IST)

### 2.1 Current setup.ps1 Flow (6 Steps)

| Step | What | Checks | On Failure |
|------|------|--------|------------|
| 1/6 | Python | `python3`/`python`, version ≥ 3.12 via `sys.version_info` | **FATAL**, exit 1 |
| 2/6 | venv | `venv/Scripts/python.exe` exists? Create if not | **FATAL** on creation failure |
| 3/6 | pip install | `pip install -r requirements.txt` (quiet) | **WARN**, continue |
| 4/6 | Config template | Copy `runtime.local.template.json` → `runtime.local.json` if missing | **WARN** if template missing |
| 5/6 | Runtime dirs | Create `var/log/`, `var/data/` | Always OK |
| 6/6 | Prerequisites | Caddy binary, Caddyfile, port conflicts (8100, 8000, 8080) | **WARN** / Info |

### 2.2 What's Missing

| Gap | Impact |
|-----|--------|
| No Git check | Commits fail, no version control |
| No Node.js check | MCP servers (fs-local, git-local) won't start in Claude Desktop |
| No SSH check | Spark deployment (`ssh_runner.py`) fails silently |
| No Windows Terminal check | Start script can't open tabs (non-critical) |
| No Long Paths check | Git/Python fail on deep nested paths (>260 chars) |
| No Execution Policy check | `#Requires -Version 7.4` aborts without helpful message |
| No auto-install | User must research install commands themselves |
| `asyncssh` in Router deps | Dead dependency, bloat |
| `pydantic-settings` missing | Missing from main `requirements.txt` (only in Router's local one) |

### 2.3 Current requirements.txt Files

**Main (`Gepetto/requirements.txt`):** fastapi, uvicorn, httpx, pydantic, pyyaml, fastmcp, pytest, pytest-asyncio — range-pinned (`>=x,<y`). **This is the Source of Truth for runtime dependencies.**

**Router (`Gepetto/services/router/requirements.txt`):** Exact-pinned (`==`), includes `asyncssh==2.14.2` (dead), `pydantic-settings==2.1.0`, plus dev tools (black, ruff, pytest-cov). **This is Reference Only** — documents Router-specific pins but is NOT used by `setup.ps1` or `pip install`.

**Rule (established by this concept):** Main `requirements.txt` is the single Source of Truth for runtime dependencies. Service-level `requirements.txt` files are reference documentation only. `setup.ps1` installs exclusively from the main file.

---

## 3. Design

### 3.1 Architecture: Two Operating Modes

The modernized `setup.ps1` operates in one of two modes, determined at startup:

```
Check: Is winget available?
├── YES → Interactive Mode (check → prompt → auto-install → verify)
└── NO  → Diagnostic Mode (check → report → print manual commands)
```

**Rationale:** winget is the standard Windows package manager (preinstalled on Windows 10 1709+ and Windows 11 via "App Installer"). If it's missing, the script cannot auto-install but should still provide full diagnostics.

**winget missing recovery:** The script prints: "winget not found. Please update 'App Installer' in the Microsoft Store, then re-run setup.ps1." No attempt to install winget programmatically — this would be fragile and require Store/GitHub `.msixbundle` downloads.

### 3.2 PowerShell Version Strategy (Triangle Review Decision)

**Decision: `#Requires -Version 7.4` stays in the script.**

**Rationale (from Triangle Review):**
- Removing `#Requires` would force the entire script to avoid PS7-specific syntax (no ternary `? :`, no `&&`/`||`), or require a two-stage loader. Both approaches are over-engineered for a setup script.
- Gemini correctly identified that PS 5.1 will throw parser errors on PS7 syntax *before* any in-script version check runs.
- The UX cost of `#Requires` (cryptic error in PS 5.1) is mitigated by documenting the Golden Path.

**Golden Path for first run on a fresh machine:**
```powershell
pwsh -ExecutionPolicy Bypass -File .\setup.ps1
```

This single command solves **two problems simultaneously:**
1. Uses `pwsh` (PowerShell 7) instead of `powershell` (5.1) — avoids `#Requires` failure
2. `-ExecutionPolicy Bypass` — avoids Execution Policy block on fresh systems

**This Golden Path must be documented in:**
- The script's header comment block
- `master.md` Section 3 (Golden Paths)
- Console output if the script detects it's running *after* PowerShell 7 is available but Execution Policy is Restricted

### 3.3 Generic Tool Check Pattern

Every tool check follows the same 6-step pattern:

```
1. DETECT    — Is the tool installed? (Get-Command / specific check)
2. VERSION   — If installed, which version? Is it ≥ minimum?
3. DECIDE    — OK (meets requirement) / UPGRADE (too old) / INSTALL (missing)
4. PROMPT    — Ask user: "Install/Upgrade X? [Y/N]"
              - Y → proceed to step 5
              - N → log warning/fatal, continue or exit based on severity
5. EXECUTE   — winget install/upgrade (Interactive Mode only)
6. VERIFY    — Refresh PATH, re-check tool + version
              - Success → [OK]
              - Failure → Print manual install command, set severity
```

**PATH Refresh after install** (solves the most common post-install failure):
```powershell
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
            [System.Environment]::GetEnvironmentVariable("Path", "User")
```

### 3.4 Tool Registry

All tools are defined in a declarative registry. The generic check function iterates over this registry.

| Tool | winget Package ID | Min. Version | Version Command | Severity | Notes |
|------|-------------------|-------------|-----------------|----------|-------|
| Python | `Python.Python.3.14` | ≥ 3.12 | `python -c "import sys; print(...)"` | **FATAL** | Existing check, enhanced |
| Node.js | `OpenJS.NodeJS.LTS` | ≥ 18 | `node --version` → parse | **BLOCKING WARN** | Required for MCP servers |
| Git | `Git.Git` | any | `git --version` | **BLOCKING WARN** | Required for repo ops |
| PowerShell 7 | `Microsoft.PowerShell` | ≥ 7.4 | `$PSVersionTable.PSVersion` | **INFO** | Already running if script executes |
| Windows Terminal | `Microsoft.WindowsTerminal` | any | `Get-Command wt` | **INFO** | Nice-to-have, non-blocking |

**Note:** winget Package ID `Python.Python.3.14` must be verified on the target machine before implementation via `winget search Python.Python`. If the ID scheme differs, adjust accordingly.

**Special cases (not winget-based):**

| Setting | Check Method | Fix Method | Severity | Post-Fix Notes |
|---------|-------------|------------|----------|----------------|
| SSH Client | `Get-Command ssh` + `ssh -V` | `Add-WindowsCapability -Online -Name OpenSSH.Client*` (Admin) | **BLOCKING WARN** | — |
| Long Paths | `reg query HKLM\...\FileSystem /v LongPathsEnabled` | `reg add ... /t REG_DWORD /d 1 /f` (Admin) | **BLOCKING WARN** | Print: "Close shell / re-login, may require reboot." Also recommend: `git config --global core.longpaths true` (if Git found) |
| Execution Policy | `Get-ExecutionPolicy` | Print bypass command (see §3.2) | **INFO** | Not auto-fixed; Golden Path handles it |
| Defender Exclusion | Not scriptable reliably | Print instructions only | **INFO** | "Add D:\Lab to Defender exclusion (Settings → Virus → Exclusions)" |

### 3.5 Severity Levels (Triangle Review: Revised)

| Level | Behavior | Summary Treatment | Example |
|-------|----------|-------------------|---------|
| **FATAL** | Abort setup immediately. Cannot continue. | N/A (script exits) | Python missing + user declines install |
| **BLOCKING WARN** | Log warning, continue setup. **Highlighted in final summary as "will cause failures".** | RED text, listed individually with impact description | Git missing → "Repo operations will fail" |
| **WARN** | Log warning, continue. Minor impact. | YELLOW text, counted | Caddy binary missing |
| **INFO** | Informational only. No impact on setup. | Listed if present | Windows Terminal missing |

**Summary block (end of script) uses three tiers:**

```
═══════════════════════════════════════
  Setup complete!
═══════════════════════════════════════

  ⛔ BLOCKING WARNINGS (will cause failures):
     - Git not installed → Repo operations will fail
     - SSH not available → Spark deployment will fail

  ⚠  Warnings:
     - Caddy binary not found

  ℹ  Info:
     - Windows Terminal not installed (optional)

  Environment Report:
     Python: 3.14.0 | Node: 22.1.0 | Git: NOT FOUND
     SSH: NOT FOUND | PS: 7.4.6 | winget: Interactive Mode
     LongPaths: enabled | ExecPolicy: RemoteSigned

  Log: D:\Lab\Gepetto\var\log\setup.log
═══════════════════════════════════════
```

The **Environment Report** is a single copy-pasteable block for diagnostics and support.

### 3.6 User Interaction Model

All prompts follow a consistent pattern:

**Interactive Mode — tool missing:**
```
[3/11] Checking Git...
  [!!] Git not found.
  Install Git via winget? [Y/N]: Y
  [..] Installing Git.Git...
  [..] Refreshing PATH...
  [OK] Git 2.44.0 installed successfully.
```

**Interactive Mode — user declines:**
```
[3/11] Checking Git...
  [!!] Git not found.
  Install Git via winget? [Y/N]: N
  [BLOCKING WARN] Git not available. Repo operations will fail.
```

**Interactive Mode — install fails:**
```
[3/11] Checking Git...
  [!!] Git not found.
  Install Git via winget? [Y/N]: Y
  [..] Installing Git.Git...
  [FAIL] winget exited with code 1. Exit code logged.
         Try: winget source update
         Then: winget install --id Git.Git
  [BLOCKING WARN] Git not available. Repo operations will fail.
```

**Diagnostic Mode (no winget):**
```
[3/11] Checking Git...
  [!!] Git not found.
  [BLOCKING WARN] Install manually: winget install --id Git.Git
```

### 3.7 New Flow (11 Steps)

```
 ┌─ Pre-Flight (system environment) ─────────────────────────┐
 │                                                            │
 │  [0]  winget availability → set Interactive/Diagnostic     │
 │  [1]  Execution Policy → INFO + print bypass if needed     │
 │  [2]  Python ≥ 3.12 → install/upgrade (FATAL if absent)   │
 │  [3]  Node.js ≥ 18 → install (BLOCKING WARN)              │
 │  [4]  Git → install (BLOCKING WARN)                        │
 │       └─ if Git found: git config --global core.longpaths  │
 │  [5]  SSH Client → enable Windows feature (BLOCKING WARN)  │
 │  [6]  Windows Terminal → install (INFO)                    │
 │  [7]  Long Paths registry → set if needed (BLOCKING WARN) │
 │       └─ if changed: "Close shell / re-login / reboot"    │
 │                                                            │
 └────────────────────────────────────────────────────────────┘
 ┌─ Workbench Setup (existing logic, enhanced) ──────────────┐
 │                                                            │
 │  [8]  venv create/verify (+ Python mismatch detection)     │
 │  [9]  pip install from requirements.txt                    │
 │  [10] Config template copy                                 │
 │  [11] Runtime dirs + Caddy check + port scan               │
 │                                                            │
 └────────────────────────────────────────────────────────────┘
 ┌─ Summary ─────────────────────────────────────────────────┐
 │                                                            │
 │  Three-tier report: BLOCKING WARN / WARN / INFO            │
 │  Environment Report (one-liner, copy-pasteable)            │
 │  Log file location + exit code                             │
 │                                                            │
 └────────────────────────────────────────────────────────────┘
```

### 3.8 Implementation Structure

The script is organized into three sections:

**Section A — Helper Functions (~70 lines):**

| Function | Purpose |
|----------|---------|
| `Write-Log` | Timestamped log to file (exists today, enhanced with exit codes) |
| `Refresh-Path` | Reload PATH from Machine + User environment |
| `Test-MinVersion` | Compare two version strings (Major.Minor), return `$true`/`$false` |
| `Request-UserApproval` | Prompt `[Y/N]`, return `$true`/`$false` |
| `Invoke-WingetInstall` | Run winget install, log exit code, return success/failure |

**Section B — Pre-Flight Checks (~130 lines):**

Steps [0] through [7]. Each step uses the helper functions. Special cases (SSH, Long Paths, Execution Policy) have dedicated logic blocks since they don't use winget.

**Section C — Workbench Setup (~100 lines, mostly existing):**

Steps [8] through [11]. Carried over from current script with one enhancement: **venv Python mismatch detection** (Step 8). If `venv/Scripts/python.exe --version` doesn't match the system Python, prompt user: "venv was built with Python X.Y, system has Z.W. Rebuild? [Y/N]" — **default: Yes (rebuild)**.

### 3.9 winget Install Flags & Fail Path

```powershell
winget install --id $PackageId `
    --accept-source-agreements `
    --accept-package-agreements `
    --silent
```

| Flag | Why |
|------|-----|
| `--accept-source-agreements` | Suppress first-run EULA prompt |
| `--accept-package-agreements` | Suppress package-specific license prompt |
| `--silent` | No installer GUI; console output only |

For upgrades: `winget upgrade --id $PackageId` with same flags.

**Fail Path (when winget install fails):**

1. Log the winget exit code to `setup.log`
2. Print: `[FAIL] winget exited with code $exitCode.`
3. Print: `Try: winget source update` (common fix for stale sources)
4. Print: `Then: winget install --id $PackageId` (manual retry command)
5. Set appropriate severity (BLOCKING WARN or FATAL)
6. Continue to next check (do not retry automatically — if winget fails, there's usually a real reason: network, permissions, locked installer)

**Script-level escape hatch:** If winget hangs or the user wants to skip all auto-installs, Ctrl+C aborts. Re-running the script will re-detect everything cleanly (idempotent design).

### 3.10 Dependency Changes (requirements.txt)

| File | Change | Reason |
|------|--------|--------|
| `Gepetto/requirements.txt` | Add `pydantic-settings>=2.1,<3.0` | Used by Router, missing from main deps |
| `Gepetto/services/router/requirements.txt` | Remove `asyncssh==2.14.2` | Dead dependency — code uses `ssh_runner.py` (OpenSSH subprocess) |

**Not changed:** Router's local `requirements.txt` is NOT deleted — it serves as reference documentation of Router-specific pins. Only the dead dependency is removed.

---

## 4. Review Questions (Resolved)

| # | Topic | Question | Decision | Rationale |
|---|-------|----------|----------|-----------|
| 1 | winget `--silent` | Silent or interactive? | **`--silent`** | Installer GUIs steal focus and confuse during scripted setup. (ChatGPT ✅, Gemini ✅) |
| 2 | Python winget ID | `Python.Python.3.14` or `Python.Python.3`? | **`Python.Python.3.14`** | Explicit is safer. **Must verify via `winget search` before implementation.** (Gemini flagged) |
| 3 | Admin escalation | Auto-elevate for Long Paths / SSH? | **No.** | Print the command, let user run as Admin. Auto-elevation breaks script context. (ChatGPT ✅, Gemini ✅) |
| 4 | Defender exclusion | Script it? | **Print instructions only.** | Defender config is sensitive; `Add-MpPreference` requires Admin and trust. |
| 5 | `#Requires` | Remove or keep? | **Keep.** | Removing forces PS5.1-compatible syntax throughout. Golden Path (`pwsh -ExecutionPolicy Bypass`) solves both PS version and Execution Policy. (Gemini recommended keep, ChatGPT said remove — Gemini's parser argument is decisive) |
| 6 | Node.js LTS vs Current | Which package? | **LTS** | MCP servers need stability, not bleeding edge. (Gemini ✅) |
| 7 | Retry on failure | Retry once? | **No.** | One attempt + clear error + manual retry command. Retry adds complexity without value. (ChatGPT ✅) |
| 8 | venv Python mismatch | Default action? | **Rebuild (default Yes)** | A mismatched venv is effectively broken. Prompt confirms, but default is rebuild. (ChatGPT raised, resolved) |
| 9 | Severity model | WARN enough? | **No — added BLOCKING WARN tier** | Plain WARN gets lost in output. Blocking warnings listed explicitly in summary with impact description. (ChatGPT raised) |
| 10 | Requirements truth | Who is Source of Truth? | **Main `requirements.txt`** | Router's local file is reference only. Prevents drift. (ChatGPT raised) |
| 11 | Long Paths post-fix | Just set registry? | **Registry + git config + restart hint** | Registry alone may not take effect without shell restart. Git needs its own `core.longpaths` setting. (ChatGPT raised, Gemini confirmed) |
| 12 | Execution Policy fix | Auto-set? | **No — document bypass** | Golden Path handles it. In-script detection is INFO only. Corporate environments may block `Set-ExecutionPolicy`. (ChatGPT raised) |

---

## 5. Affected Files

| File | Repo | Change | Est. Lines |
|------|------|--------|------------|
| `Gepetto/setup.ps1` | Main | Major rewrite: helper functions, pre-flight checks, winget integration, three-tier summary, environment report | ~300 total (from ~180) |
| `Gepetto/requirements.txt` | Main | Add `pydantic-settings>=2.1,<3.0` | +1 line |
| `Gepetto/services/router/requirements.txt` | Main | Remove `asyncssh==2.14.2` | -1 line |
| `workspace/master.md` | Main | Update Golden Path section with `pwsh -ExecutionPolicy Bypass` first-run command | ~3 lines |

---

## 6. Risks & Mitigations

| Risk | Impact | Mitigation |
|------|--------|------------|
| winget install requires internet | Setup fails offline | Diagnostic Mode still works offline; manual install possible |
| winget not found on old Windows 10 | No auto-install | Graceful fallback to Diagnostic Mode |
| PATH refresh doesn't pick up new tool | Verify step fails | Clear message: "Close and reopen PowerShell, then re-run setup.ps1" |
| Admin required for Long Paths / SSH | Non-admin user can't fix | Print exact Admin command; don't block setup |
| Python winget install puts it in unexpected PATH | `python` command not found after install | PATH refresh + try both `python3` and `python` (existing logic) |
| User declines FATAL tool (Python) | Setup cannot continue | Abort with clear message and exit 1 |
| winget upgrade changes major version unexpectedly | Compatibility break | Pin to specific major.minor in winget ID (e.g. `Python.Python.3.14`) |
| winget `--silent` hangs on certain installers | Script appears frozen | Document: Ctrl+C to abort, re-run is safe (idempotent) |
| winget exit code non-zero | Install failed silently | Log exit code, print `winget source update` hint, print manual command |
| `Python.Python.3.14` winget ID doesn't resolve | Python install fails | **Pre-implementation gate:** verify via `winget search Python.Python` |
| Long Paths registry change needs reboot | Script continues but Git/Python may still fail on long paths | Print: "Close shell / re-login, may require reboot" |
| Corporate Execution Policy overrides | `Set-ExecutionPolicy` fails | Golden Path uses `-ExecutionPolicy Bypass` flag instead |
| venv rebuilt with different Python | Package incompatibilities | Prompt user before rebuild; `pip install -r requirements.txt` reinstalls all deps |

---

## 7. Implementation Order

| Step | What | Commit Message |
|------|------|----------------|
| 1 | Add `pydantic-settings` to main `requirements.txt` | `fix(deps): add pydantic-settings to main requirements` |
| 2 | Remove `asyncssh` from Router `requirements.txt` | `chore(router): remove dead asyncssh dependency` |
| 3 | Rewrite `setup.ps1` with pre-flight checks + winget integration + three-tier summary | `feat(setup): modernize setup.ps1 with auto-install and pre-flight checks` |
| 4 | Update `master.md` Golden Path with first-run command | `docs(master): add setup.ps1 first-run Golden Path` |
| 5 | Test on old machine (all checks pass, all test suites green) | — (manual verification) |

---

## 8. Testing Checklist

### Functional Tests (manual, on old machine)

| # | Test | Expected Result | Status |
|---|------|-----------------|--------|
| 1 | Run `setup.ps1` — all tools already installed | All checks [OK], no prompts, fast completion | ⬜ |
| 2 | Rename `git.exe` temporarily, run setup | Detects missing Git, prompts for install | ⬜ |
| 3 | Decline install prompt (N) for BLOCKING WARN tool | Blocking warning logged, setup continues, summary highlights it | ⬜ |
| 4 | Decline install prompt (N) for FATAL tool (Python) | Setup aborts with FATAL | ⬜ |
| 5 | Check `var/log/setup.log` after run | All steps logged with timestamps + exit codes | ⬜ |
| 6 | Run all test suites after dep changes | Config 30 + Access 165 + Router 47 green | ⬜ |
| 7 | Verify `pydantic-settings` importable | `python -c "import pydantic_settings"` succeeds | ⬜ |
| 8 | Verify `asyncssh` NOT in Router requirements | Grep confirms removal | ⬜ |
| 9 | Environment Report in summary | All tools listed with versions, copy-pasteable | ⬜ |
| 10 | Three-tier summary | BLOCKING WARN / WARN / INFO correctly categorized | ⬜ |

### Edge Cases

| # | Test | Expected Result | Status |
|---|------|-----------------|--------|
| 11 | Run in PowerShell 5.1 | `#Requires` error (expected). Documented: use `pwsh` instead. | ⬜ |
| 12 | Run without winget | Diagnostic Mode: all checks run, no prompts, manual commands printed | ⬜ |
| 13 | Run with existing venv (wrong Python version) | Detects mismatch, prompts to rebuild (default: Yes) | ⬜ |
| 14 | Simulate winget install failure (disconnect network) | Exit code logged, `winget source update` hint, manual command printed | ⬜ |

---

## 9. Handoff Information

**Parent concept:** `workspace/Phase_2.11_Migration_Concept.md` v0.3.0
**This fragment covers:** WP 2.11.1 — Environment & Setup Enhancement
**Key file:** `Gepetto/setup.ps1` (current: v1.0.0, Phase 2.10.5)
**Prerequisite knowledge:** Phase 2.10 Portability (BundleRoot, Config Layer, ENV-first)
**After this WP:** Proceed to WP 2.11.2 (Pre-Migration Cleanup)

**Golden Path (first run on fresh machine):**
```powershell
pwsh -ExecutionPolicy Bypass -File .\setup.ps1
```

**Pre-implementation gate:** Verify `winget search Python.Python` resolves `Python.Python.3.14` on target machine.
