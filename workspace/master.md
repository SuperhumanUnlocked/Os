# Gepetto OS — Master Orientation

**Version:** v1.8.0  
**Date:** 2026-03-10  
**Maintainer:** Mirko Kubin

---

## 0. Document Rules

**Audience:** LLMs (Claude, ChatGPT, Gemini, local models) + Mirko  
**Language:** English  
**Max Length:** 500 lines (strict)

- Tables > Prose (always)
- Every command = copy-paste runnable
- No history, no "why", no tutorials
- If it's not actionable → delete it
- Section 6 is volatile (rewritten per phase). Sections 0–5 are stable.

**Temporal Scope:**  
This document is a bootstrap artifact for manual + LLM-assisted operation. It will be superseded by automated system memory (Epoptis, CORDIS, Agent curation). Optimization target = immediate usefulness, not longevity. Duplication and temporal coupling are acceptable. Refactoring means replacement, not cleanup.

---

## 1. Project Vision & Scope

**Gepetto OS** is a distributed AI ecosystem running on NVIDIA DGX Spark (ARM64, 128GB unified memory) with Windows development coordination.

**Components:** Worker Bees (local LLM instances), Queens (cloud AIs: ChatGPT, Claude), CORDIS (knowledge base), Gateway (auth/governance), Access Service (filesystem governance), Router vNext (LLM routing), UI (Gepetto Workbench).

**Target Architecture:** See `workspace/Target_Architecture.md` (v1.0) for the formal domain model (7 domains: CORDIS, M², MK, E³, Epoptis, Kalliope, EC). The Target Architecture is the system's constitution — every development concept must validate against it as a final quality gate.

**Goal:** Autonomous, self-improving, locally anchored intelligences with controlled access to external models.

**Non-Goals:** SaaS product, multi-tenant, public API, mobile client.

---

## 2. Work Process & Rules

### Triangle Review Process

| Phase | Activity | Participants |
|-------|----------|-------------|
| **Design** | Brainstorm features, clarify requirements | Mirko + any AI |
| **Concept** | IST analysis + concept draft (per DevelopmentconceptMaster.md) | Concept owner (any AI) |
| **Review** | Cross-review, challenge assumptions, alternative perspectives | Peer AI(s) + Mirko |
| **Iterate** | Discuss review feedback, accept/reject changes | Mirko decides |
| **Plan** | Split into self-contained work packages (token-safe) | Claude + Mirko |
| **Execute** | Implementation per work package | Claude (code) + Mirko (commits) |

**Roles:**

| Role | Strength |
|------|----------|
| **Claude** | Implementation, code, tests, IST analysis |
| **ChatGPT** | Strategic design, architecture review, challenge assumptions |
| **Gemini** | Optional additional perspective |
| **Mirko** | Final authority, production testing, all Git commits |

**⚠️ Escalation Rule (non-negotiable):**  
During execution, AI may fix syntax and mechanical errors independently. **Any conceptual change — scope, architecture, design decisions — requires escalation back to the Review phase.** No silent re-design. No implicit scope shifts.

**Rules:**
- One chat = one module
- Design/Review iterates until Mirko approves
- Work packages must be self-contained (chat interruptions are expected)
- AI provides ready-to-execute Git commands. Mirko executes them.

### Git Workflow

| Repo | Branch Policy | Merge Trigger |
|------|--------------|---------------|
| Architecture (`D:\Lab`) | `feature/*` → `master` | WP complete + tests pass |
| Gepetto (`D:\Lab\Gepetto`) | `feature/*` → `master` | Phase complete + smoke tests |
| Spark (`D:\Lab\Spark`) | Direct to `main` (config), `feature/*` (major) | Deploy + verify |

**Branch Rule:** Complex sub-projects MUST open a feature branch. If multiple repos are affected, open a branch in each affected repo.

### Commit Conventions

- Format: `type(scope): description` (Conventional Commits)
- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`
- All commits: `--no-verify` (manual governance replaces pre-commit hooks)
- Tags: Semantic versioning per phase (e.g., `v2.9.4f`)

### Refactor Rule

**Trigger:** Any source file exceeding ~1000 lines goes on the refactor list.  
**Process:** Refactoring is a separate project/WP — never mixed into feature work.

### Definition of Done (per Work Package)

- All unit/integration tests pass
- Smoke test on target environment
- Section 6 of this doc updated
- Git commands provided to Mirko for commit + tag
- Triangle Review sign-off

---

## 3. Repo Map & Golden Paths

### Three Repositories

| Repo | Local Path | Remote | Branch | Content |
|------|-----------|--------|--------|---------|
| Architecture | `D:\Lab` | `origin/master` | `master` | Design docs, specs, workspace/ |
| Gepetto (Windows Dev) | `D:\Lab\Gepetto` | own repo | `master` | Access Service, Router vNext, Caddy, UI, Gateway |
| Spark (Deployment) | `D:\Lab\Spark` | `gepetto-spark` | `main` | Agent, Ollama configs, shell scripts, profiles |

**Note:** Spark is a sibling repo (`D:\Lab\Spark`), not a subfolder.

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\Lab\workspace\` | Master.md, concepts, specs |
| `D:\Lab\Gepetto\services\access\` | Access Service source |
| `D:\Lab\Gepetto\services\router\` | Router vNext source |
| `D:\Lab\Gepetto\System\ui\` | Workbench UI (HTML/JS/CSS) |
| `D:\Lab\Gepetto\System\gateway\` | Gateway (complete, not yet integrated into Workbench) |
| `D:\Lab\Gepetto\tools\caddy\` | Caddy proxy + Caddyfile |
| `D:\Lab\Spark\profiles\` | Shell scripts per runtime profile |
| `D:\Lab\Spark\agent\` | Spark Agent (resolver, specs) |
| `D:\Lab\Spark\agent\specs\` | YAML specs per profile |

### Golden Path: Setup (First Run / New Machine)

```powershell
cd D:\Lab\Gepetto
pwsh -ExecutionPolicy Bypass -File .\setup.ps1               # Bootstrap: checks tools, auto-installs via winget, creates venv
pwsh -ExecutionPolicy Bypass -File .\setup.ps1 -CheckUpdates  # Also check for newer versions of installed tools
```

### Golden Path: Start Gepetto (Windows)

```powershell
# Recommended: Desktop shortcut → Start_Gepetto_Workbench.ps1
# Shortcut Target: powershell.exe -ExecutionPolicy Bypass -File "D:\Lab\Gepetto\Start_Gepetto_Workbench.ps1"
# Shortcut Start in: D:\Lab\Gepetto
cd D:\Lab\Gepetto
.\Start_Gepetto_Workbench.ps1             # Starts Access(8100) + Router(8000) + Caddy(8080), opens browser
.\Start_Gepetto_Workbench.ps1 -NoBrowser  # Headless
```

### Golden Path: Individual Services (Debug/Development — 3 Terminals)

```powershell
# Terminal 1: Access Service (Port 8100)
cd D:\Lab\Gepetto\services
..\venv\Scripts\python.exe -m access.adapters.http_adapter

# Terminal 2: Router vNext (Port 8000)
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000

# Terminal 3: Caddy Proxy (Port 8080)
cd D:\Lab\Gepetto\tools\caddy
.\caddy.exe run --config Caddyfile
```

### Golden Path: Health Checks

```powershell
curl http://127.0.0.1:8100/health           # Access Service
curl http://127.0.0.1:8000/api/health       # Router vNext
curl http://127.0.0.1:8080/access/health    # Via Caddy (e2e)
curl http://127.0.0.1:8080/router/api/health
```

### Golden Path: Deploy to Spark

```powershell
# Step 1: Windows — commit & push
cd D:\Lab\Spark
git add <files>
git commit --no-verify -m "description"
git push origin main
```

```bash
# Step 2: Spark — pull (stash required: Spark has local env vars that differ from repo)
ssh gepetto@spark-509a
cd ~/gepetto-spark
git stash
git pull origin main
git stash pop

# Step 3: If profile scripts changed — reinstall
bash profiles/install_profiles.sh

# Step 4: Restart & verify
sudo systemctl restart spark-agent   # or specific service
sudo systemctl status spark-agent
curl http://127.0.0.1:8000/api/models | jq .
```

### Golden Path: Gepetto Repo (Windows Dev)

```powershell
cd D:\Lab\Gepetto
git add <files>
git commit -m "type(scope): description"
git push origin master   # or feature branch
```

---

## 4. System Architecture

### Component Registry

| Component | Version | Status | Location | Integrated in Workbench |
|-----------|---------|--------|----------|------------------------|
| Gateway | v1.11.5 | Stable | Windows | ❌ (future) |
| CORDIS | v2.1.0 | Stable | Windows | ❌ (future) |
| Access Service | v1.4.3 | Production-Ready (182 tests, excl. MCP dep) | Windows | ✅ |
| Router vNext | v1.2.0 | Stable (47/47 tests) | Windows | ✅ |
| UI (Workbench) | v0.12.0 | Active | Windows | — (is the Workbench) |
| Spark Agent | v0.5.0 | Active | Spark | ✅ (serves Router vNext) |
| Ollama | v0.13.1 | Stable | Spark | ✅ |

### Services & Ports

| Service | Host | Port | Health Endpoint |
|---------|------|------|----------------|
| Access Service | Windows | 8100 | `/health` |
| Router vNext | Windows | 8000 | `/api/health` |
| Caddy Proxy | Windows | 8080 | routes `/access/*`, `/router/*`, UI at `/` |
| Spark Agent | Spark (192.168.50.151) | 8000 | `/health` |
| Ollama | Spark | 11434 | `/api/tags` |

### Target Architecture Reference

**Document:** `workspace/Target_Architecture.md` (v1.0)  
**Rule:** Read Target Architecture ONLY at final concept validation (Quality Gate). Do NOT read during concept development — focus on functionality first, validate structure last. This saves tokens and keeps development focused.

### Request Flow

```
UI → Caddy(8080) → Router vNext(8000) → Ollama(spark:11434)                               # Ollama (always-on): direct, no Agent
UI → Caddy(8080) → Router vNext(8000) → Spark Agent(spark:8000) → Container(spark:8001/8002)  # Heavy (vLLM/TRT)
```

**Note:** Spark Agent is NOT an Ollama proxy. It only handles `/resolve` for Heavy profile validation.

### Runtime Configuration

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `spark/agent/specs/`. Profile details change frequently with container/runtime updates.

**Source of Truth for profiles:** `Spark/agent/specs/*.yaml` + `Spark/profiles/*.sh`  
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)  
**Source of Truth for runtime dependencies:** `Gepetto/requirements.txt` (main). Service-level requirements files are reference only.

| Runtime | Current Container Image | Profiles |
|---------|------------------------|----------|
| vLLM | `vllm:26.01-py3` (vLLM 0.13.0) | 7 profiles (6 active, phi4 disabled) |
| TensorRT | `release:1.3.0rc2` | 6 profiles |
| Ollama | System service (always-on) | 6 engines (16B–72B) |

---

## 5. Development Templates

### When to Use What

| Situation | Template | Location |
|-----------|----------|----------|
| New phase/feature | Concept Master | `workspace/DevelopmentconceptMaster.md` |
| Component documentation | Fact Sheet | `workspace/FACT_SHEET_TEMPLATE.md` |
| Code/config files | V1.4 Header | `workspace/Header_Template.md` |

### Concept Master (Summary)

Sections: Context → IST Analysis → Design → Review Questions → Affected Files → Dependencies → Risks → Fallback → Implementation Order → Testing Checklist → Handoff Info.

**Rule:** Each implementation step = one commit. Conventional Commits format.

### Fact Sheet Rules (Summary)

- Audience: LLMs, not humans
- Max 500 lines
- Tables > Prose
- Every example = runnable code
- Every endpoint = request + response
- If not machine-actionable → delete it

### V1.4 Header (Summary)

Required for all Code/Config/Spec/Test files. Key fields: `Header_Standard`, `Component`, `FilePath`, `Calls`, `DependsOn`. Component pattern: `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$`

---

## 6. Current Ops

**Current Phase:** 2.11 — Hardware Migration  
**Status:** ✅ Complete — All WPs done, tagging `v2.11.0`  
**Concept:** `workspace/Phase_2.11_Migration_Concept.md` (v0.5.0)  
**Setup Fragment:** `workspace/Phase_2.11.1_Setup_Modernization_Concept.md` (v0.2.0)  
**Machine:** ASUS ProArt P16 (replaced DESKTOP-ODE6QQN)

### Phase 2.11 Work Packages

| # | WP | Scope | Status |
|---|-----|-------|--------|
| 1 | 2.11.1 | Setup Enhancement: `pydantic-settings` added, `asyncssh` removed, `setup.ps1` modernized | ✅ Done |
| 2 | 2.11.2 | Pre-Migration Cleanup: move concepts to Finished, push repos | ✅ Done |
| 3 | 2.11.3 | Physical Copy + System Config (Robocopy, SSH keys, Defender, Long Paths) | ✅ Done |
| 4 | 2.11.4 | Post-Migration Adjustments (venv, Git config, SSH key_path optional, tests, smoke) | ✅ Done |
| 5 | 2.11.5 | Documentation & Tag (`master.md` paths update, `v2.11.0` tag) | ✅ Done |

### Previous Phase: 2.10 — Portability ✅

**Status:** Complete — merged to master, tagged `v2.10.0`  
**Concept:** `workspace/Phase_2.10_Portability_Concept.md` (v1.7.1)

| # | WP | Scope | Status |
|---|-----|-------|--------|
| 1 | 2.10.1 | Config Layer (runtime.json, loader, ENV overrides, 30 tests) | ✅ Done |
| 2 | 2.10.2 | Access Service portability (service.yaml, venv cleanup, test fixes) | ✅ Done |
| 3 | 2.10.3 | Router vNext portability (safe defaults, imports, docs) | ✅ Done |
| 4 | 2.10.4 | Caddy portability (Caddyfile ENV variables, spaces fix) | ✅ Done |
| 5 | 2.10.5 | Start/Setup scripts, Router ENV Bridge, requirements.txt | ✅ Done |
| 6 | 2.10.6 | UI cosmetic (placeholder text) | ✅ Done |
| 7 | 2.10.7 | Validation (smoke tests, rename tests, spaces test) | ✅ Done |

Sub-phases: 2.10b (Access bug fixes) ✅, 2.10c (Access stabilization) ✅, 2.10d (MCP hot-reload) ✅

### Last Completed

| Phase | Tag | Date | Summary |
|-------|-----|------|---------|
| 2.11 | `v2.11.0` | 2026-03-08 | HW Migration complete. ASUS ProArt P16. Paths `D:\ai` → `D:\Lab`, Spark sibling layout, SSH key_path optional (Triangle Review), all tests green, Workbench + Spark smoke passed. |
| 2.11.1 | — | 2026-03-04 | Setup modernization: winget auto-install, pre-flight checks, `-CheckUpdates`, dependency cleanup. Triangle Review: Claude, ChatGPT, Gemini. |
| 2.10d | — | 2026-03-04 | MCP Adapter JIT hot-reload (Truth-Split fix). Triangle Review: Claude, ChatGPT, Gemini. |
| 2.10c | — | 2026-03-04 | Access Service stabilization (gepetto_ui client, action mapping, reload_config, legacy endpoint removal). |
| 2.10b | — | 2026-03-04 | Access Service bug fixes (stale refs, ENV export). |
| 2.10 | `v2.10.0` | 2026-03-03 | Portability complete. Rename + Spaces tests passed. 30+165+47 tests green. |

### Blockers

None.

### Deferred / Backlog

| Item | Priority | Note |
|------|----------|------|
| Phase 2.20 Target Architecture Implementation | High | Gateway + CORDIS + WorkerBee integration per Target Architecture v1.0. Concept pending. |
| MCP Adapter → HTTP-Bridge Umbau | Medium | Kill-switch: wenn MCP mehr als workspace_root syncen muss, 2. Host nötig, oder Writes konsistenten State brauchen. Spec in 2.10d Concept Abschnitt 6. |
| Phase 2.9.5 Git Service | Medium | Spec approved, waiting |
| Phase 3 Epoptis (Observability) | — | Future |
