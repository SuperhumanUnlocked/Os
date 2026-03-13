# Gepetto OS — Master Orientation

**Version:** v1.10.8  
**Date:** 2026-03-13  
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

**Target Architecture:** See `Workspace/Target_Architecture.md` (v1.0) for the formal domain model (7 domains: CORDIS, M², MK, E³, Epoptis, Kalliope, EC). The Target Architecture is the system's constitution — every development concept must validate against it as a final quality gate.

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

**Research Policy:**

| What | Who | Rule |
|------|-----|------|
| Web research (best practices, specs, alternatives) | Perplexity, Gemini | Claude drafts a research brief, Mirko sends it |
| Implementation (code, tests, IST analysis) | Claude | Claude's token budget is reserved for operational work |
| Claude web_search / web_fetch | **Forbidden for research tasks** | Only allowed for quick factual lookups during implementation (e.g., checking a PyPI version) |

Claude NEVER uses web_search/web_fetch for exploratory research, competitive analysis, or best-practice surveys. These burn tokens that are needed for code work.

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
| Architecture | `D:\Lab` | `origin/master` | `master` | Design docs, specs, Workspace/ |
| Gepetto (Windows Dev) | `D:\Lab\Gepetto` | own repo | `master` | EC (file_service, router, ui, caddy), M2, MK, config |
| Spark (Deployment) | `D:\Lab\Spark` | `gepetto-spark` | `main` | Agent, Ollama configs, shell scripts, profiles |

**Note:** Spark is a sibling repo (`D:\Lab\Spark`), not a subfolder.

### Key Directories (Phase 2.20 Target Structure)

| Path | Purpose |
|------|---------|
| `D:\Lab\Workspace\` | Master.md, concepts, specs |
| `D:\Lab\Gepetto\EC\file_service\` | Access/File Service (S1) — file_ops, write_executor, adapters |
| `D:\Lab\Gepetto\EC\router\` | Router vNext |
| `D:\Lab\Gepetto\EC\ui\` | Workbench UI (HTML/JS/CSS) |
| `D:\Lab\Gepetto\EC\caddy\` | Caddy proxy + Caddyfile |
| `D:\Lab\Gepetto\M2\` | Governance — session_manager, policy_engine, confirmation_hub |
| `D:\Lab\Gepetto\MK\policies\` | Policy configs (clients.yaml, zones.yaml) |
| `D:\Lab\Gepetto\config\` | Config Layer (runtime.json, loader.py) |
| `D:\Lab\Gepetto\_legacy\` | Archived legacy modules (Gateway, CORDIS, WorkerBee) |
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
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m Gepetto.EC.file_service.adapters.http_adapter

# Terminal 2: Router vNext (Port 8000)
cd D:\Lab\Gepetto
$env:PYTHONPATH = "D:\Lab"
.\venv\Scripts\python.exe -m uvicorn Gepetto.EC.router.service:app --host 127.0.0.1 --port 8000

# Terminal 3: Caddy Proxy (Port 8080)
cd D:\Lab\Gepetto\EC\caddy
.\caddy.exe run --config Caddyfile
```

### Golden Path: Health Checks

```powershell
curl http://127.0.0.1:8100/health            # Access Service direct
curl http://127.0.0.1:8000/api/health        # Router vNext direct
curl http://127.0.0.1:8080/access/health     # Via Caddy (e2e)
curl http://127.0.0.1:8080/router/api/health # Via Caddy (e2e)
```

### Golden Path: Run Tests

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 -v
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
git commit --no-verify -m "type(scope): description"
git push origin master   # or feature branch
```

---

## 4. System Architecture

### Component Registry

| Component | Version | Status | Location | Integrated in Workbench |
|-----------|---------|--------|----------|------------------------|
| Gateway | v1.11.5 | Legacy (`_legacy/`) | Windows | ❌ (archived) |
| CORDIS | v2.1.0 | Legacy (`_legacy/`) | Windows | ❌ (archived) |
| Access Service (EC/file_service) | v1.7.0 | Production-Ready (294 tests) | Windows | ✅ |
| Router vNext (EC/router) | v1.2.0 | Stable (47/47 tests) | Windows | ✅ |
| UI (EC/ui) | v0.12.0 | Active | Windows | — (is the Workbench) |
| M2 Governance | v1.0.0 | Production-Ready (82 tests) | Windows | ✅ (internal) |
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

**Document:** `Workspace/Target_Architecture.md` (v1.0)  
**Rule:** Read Target Architecture ONLY at final concept validation (Quality Gate). Do NOT read during concept development — focus on functionality first, validate structure last. This saves tokens and keeps development focused.

### Request Flow

```
UI → Caddy(8080) → Router vNext(8000) → Ollama(spark:11434)                               # Ollama (always-on): direct, no Agent
UI → Caddy(8080) → Router vNext(8000) → Spark Agent(spark:8000) → Container(spark:8001/8002)  # Heavy (vLLM/TRT)
```

**Note:** Spark Agent is NOT an Ollama proxy. It only handles `/resolve` for Heavy profile validation.

### Runtime Configuration

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `Spark/agent/specs/`. Profile details change frequently with container/runtime updates.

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
| New phase/feature | Concept Master | `Workspace/DevelopmentconceptMaster.md` |
| Component documentation | Fact Sheet | `Workspace/FACT_SHEET_TEMPLATE.md` |
| Code/config files | V1.4 Header | `Workspace/Header_Template.md` |
| MCP tool functions | MCP Tool Rules | `Workspace/MCP_Tool_Rules.md` |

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

**Current Phase:** 2.20b — MCP Toolset Erweiterung  
**Status:** ✅ Complete — merged to master, tagged `v2.20b.2`  
**Concept:** `Workspace/Phase_2.20b_MCP_Toolset_Concept.md` (v1.0.0, APPROVED)  
**Architecture:** `Workspace/Target_Architecture.md` (v1.0, APPROVED)  
**Machine:** ASUS ProArt P16  
**Branch:** `master` (merged from `feature/2.20-target-structure`)

### Phase 2.20 — Structural Realignment

Reorganized the active Workbench stack into the Target Architecture directory structure. No new services, no new ports, no new APIs. Pure move + import fix + test fix.

| # | WP | Scope | Status |
|---|-----|-------|--------|
| 1 | 2.20.1 | Create directory skeleton (`EC/`, `M2/`, `MK/`, `_legacy/`, `tests/`) | ✅ Done |
| 2 | 2.20.2 | Move legacy modules to `_legacy/` | ✅ Done |
| 3 | 2.20.3 | Move UI → `EC/ui/` | ✅ Done |
| 4 | 2.20.4 | Move Caddy → `EC/caddy/` | ✅ Done |
| 5 | 2.20.5 | Move Router → `EC/router/`, fix imports | ✅ Done |
| 6 | 2.20.6 | MK policy configs (absorbed into WP7) | ✅ Done |
| 7 | 2.20.7 | Decompose Access → `EC/file_service/` + `M2/` + `MK/policies/` | ✅ Done |
| 8 | 2.20.8 | Fix imports, scripts, MCP config, ENV leak | ✅ Done |
| 9 | 2.20.9 | Full test suite (236 pass, 1 xfail) + live smoke (6/6) + MCP | ✅ Done |
| 10 | 2.20.10 | Update docs, tag `v2.20.0` | ✅ Done |

**Test Results:** 236 passed, 1 xfail (Config 30 + EC 124 + M2 82)  
**Smoke Test:** 6/6 scenarios passed (write, boundary, session, root change, MCP)

### Phase 2.20b — MCP Toolset Erweiterung

**Status:** 🔧 In Progress — Concept approved, implementation starting
**Concept:** `Workspace/Phase_2.20b_MCP_Toolset_Concept.md` (v1.0.0, APPROVED)

**Completed (previous sessions):**

| Item | Status | Note |
|------|--------|------|
| B2: pytest-asyncio Upgrade | ✅ Done | 0.26.0 → 1.3.0, 217 DeprecationWarnings eliminated |
| B1: MCP Adapter Approval Polling | ✅ Done | Session 3s/30s, Write 5s/45s. 10 new tests (T1-T10). Live verified |
| B3: xfail Zone Deny Fix | ✅ Done | check_access evaluates policy before pending_confirmation |
| B4: Token-Optimierung Docstrings | ✅ Done | 6 docstrings ~500→~100 tokens. MCP_Tool_Rules.md created. |
| B5: Tool Visibility Bug | ✅ Resolved | CD caching issue. Hard restart fixed it. All 6 tools visible. |

**Tranche 1 (complete):**

| # | WP | Tool | Tests | Status |
|---|-----|------|-------|--------|
| 1 | WP-0a | ToolAnnotations on all tools | 0 | ✅ Done |
| 2 | WP-0b | Test-Reorganisation (conftest + split) | 0 (migration) | ✅ Done |
| 3 | WP-1 | `access_list` size field | +2 | ✅ Done |
| 4 | WP-2 | `access_tree` | +9 | ✅ Done |
| 5 | WP-3 | `access_read_multi` | +6 | ✅ Done |
| 6 | WP-4 | `access_search_content` | +10 | ✅ Done |

**Tranche 2 (WP-5 approved, WP-6 blocked on prerequisites):**

| # | WP | Tool | Complexity | Status |
|---|-----|------|------------|--------|
| 7 | WP-5 | `access_edit` | Complex | ✅ Done (16 tests, 3 commits) |
| 8 | WP-6 | `access_delete` | Medium | ✅ Done (8 tests, 4 commits: 6a refactor, 6b feat, 6c tests, fix) |

**Tranche 2 Plan:** `Workspace/Phase_2.20b_Tranche2_WP5_WP6_Plan.md` (v1.1, ChatGPT ✅ Gemini ✅)

**MCP Tools (11 total after WP-6):**

| # | Tool | Type | ToolAnnotations |
|---|------|------|----------------|
| 1 | `access_list` | Read | readOnly=true |
| 2 | `access_read_preview` | Read | readOnly=true |
| 3 | `access_read_tail` | Read | readOnly=true |
| 4 | `access_read_range` | Read | readOnly=true |
| 5 | `access_tree` | Read | readOnly=true |
| 6 | `access_read_multi` | Read | readOnly=true |
| 7 | `access_search_content` | Read | readOnly=true |
| 8 | `access_write` | Write | destructive=true |
| 9 | `access_append` | Write | destructive=false |
| 10 | `access_edit` | Write | destructive=true |
| 11 | `access_delete` | Write | destructive=true |

**Live-Test Gate:** ✅ 19/19 smoke tests passed (all 11 tools). `Workspace/Smoke_Test_MCP_Tools.md` v1.2  
**WP-6 Implementation:** content=None infrastructure (WP-6a), access_delete tool (WP-6b), tests (WP-6c), reason-fix.  
**WP-6 Concept:** `Workspace/WP6_access_delete_Concept.md` v2.0 (Triangle Review: ChatGPT ✅ Gemini ✅)  

**Test Results:** 307 passed, 0 xfail (Config 30 + EC 195 + M2 82)

### Upcoming: Phase 2.21 — Legacy Substance Check

**Status:** 📋 Draft concept ready  
**Concept:** `Workspace/Phase_2.21_Legacy_Substance_Check_Draft.md` (v0.1.0)

Analyze each legacy module (Gateway, WorkerBee, CORDIS) and decide: Dump or Recycle.

### Last Completed

| Phase | Tag | Date | Summary |
|-------|-----|------|---------|
| 2.20b | `v2.20b.2` | 2026-03-13 | MCP Toolset complete. 11 tools, 307 tests, 19/19 smoke. access_edit + access_delete. |
| 2.20 | `v2.20.0` | 2026-03-12 | Structural Realignment. EC/M2/MK structure. 236 tests. Smoke 6/6. |
| 2.11 | `v2.11.0` | 2026-03-08 | HW Migration complete. ASUS ProArt P16. All tests green. |
| 2.10 | `v2.10.0` | 2026-03-03 | Portability complete. Config Layer, ENV-first. 30+165+47 tests green. |

### Blockers

None.

### Deferred / Backlog

| Item | Priority | Note |
|------|----------|------|
| Phase 2.22 Dump or Recycle Execution | High | Follows 2.21. Integrate recycled legacy material or archive dumped code. |
| MCP Adapter ToolAnnotations | ✅ Done | WP-0a. FastMCP 2.14.0 supports `annotations` parameter natively. |
| MCP Toolset Gap Analysis vs fs-local | ✅ Done | Concept approved. Tranche 1 implemented (9 tools, 276 tests). |
| Claude Desktop Tool Visibility | ✅ Resolved | CD caching issue. Hard restart fixed. All 11 tools visible. |
| M² Service Extraction | Medium | Extract M² from internal modules to own service. After 2.20 realignment. |
| MCP Adapter → HTTP-Bridge Umbau | Medium | Kill-switch: wenn MCP mehr als workspace_root syncen muss, 2. Host nötig, oder Writes konsistenten State brauchen. |
| Phase 2.9.5 Git Service | Medium | Spec approved, waiting |
| Phase 3 Epoptis (Observability) | — | Future. Unified audit sink (replaces fragmented logging). |
| N1 CORDIS Rebuild | — | Future. Epistemic domain, built from scratch per Target Architecture. |
