# Gepetto OS — Master Orientation

**Version:** v1.3.0  
**Date:** 2026-02-07  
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
| Architecture (`D:\ai`) | `feature/*` → `master` | WP complete + tests pass |
| Gepetto (`D:\ai\Gepetto`) | `feature/*` → `master` | Phase complete + smoke tests |
| Spark (`D:\ai\spark`) | Direct to `main` (config), `feature/*` (major) | Deploy + verify |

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
| Architecture | `D:\ai` | `origin/master` | `master` | Design docs, specs, workspace/ |
| Gepetto (Windows Dev) | `D:\ai\Gepetto` | own repo | `master` | Access Service, Router vNext, Caddy, UI, Gateway |
| Spark (Deployment) | `D:\ai\spark` | `gepetto-spark` | `main` | Agent, Ollama configs, shell scripts, profiles |

**Note:** `D:\ai\spark` is gitignored from the Architecture repo.

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\ai\workspace\` | Master.md, concepts, specs |
| `D:\ai\Gepetto\services\access\` | Access Service source |
| `D:\ai\Gepetto\services\router\` | Router vNext source |
| `D:\ai\Gepetto\System\ui\` | Workbench UI (HTML/JS/CSS) |
| `D:\ai\Gepetto\System\gateway\` | Gateway (complete, not yet integrated into Workbench) |
| `D:\ai\Gepetto\tools\caddy\` | Caddy proxy + Caddyfile |
| `D:\ai\spark\profiles\` | Shell scripts per runtime profile |
| `D:\ai\spark\agent\` | Spark Agent (resolver, specs) |
| `D:\ai\spark\agent\specs\` | YAML specs per profile |

### Golden Path: Start Gepetto (Windows)

```powershell
# Recommended: Desktop shortcut → Start_Gepetto_Workbench.ps1
cd D:\ai\Gepetto
.\Start_Gepetto_Workbench.ps1             # Starts Access(8100) + Router(8000) + Caddy(8080), opens browser
.\Start_Gepetto_Workbench.ps1 -NoBrowser  # Headless
```

### Golden Path: Individual Services (Debug/Development — 3 Terminals)

```powershell
# Terminal 1: Access Service (Port 8100)
cd D:\ai\Gepetto\services
..\venv\Scripts\python.exe -m access.adapters.http_adapter

# Terminal 2: Router vNext (Port 8000)
cd D:\ai\Gepetto
$env:PYTHONPATH = "D:\ai"
.\venv\Scripts\python.exe -m uvicorn Gepetto.services.router.service:app --host 127.0.0.1 --port 8000

# Terminal 3: Caddy Proxy (Port 8080)
cd D:\ai\Gepetto\tools\caddy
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
cd D:\ai\spark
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
cd D:\ai\Gepetto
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
| Access Service | v1.4.2 | Production-Ready (177/177 tests) | Windows | ✅ |
| Router vNext | v1.2.0 | Stable (37/37 tests) | Windows | ✅ |
| UI (Workbench) | v0.12.0 | Active | Windows | — (is the Workbench) |
| Spark Agent | v0.5.0 | Active | Spark | ✅ (serves Router vNext) |
| Ollama | v0.13.1 | Stable | Spark | ✅ |

### Services & Ports

| Service | Host | Port | Health Endpoint |
|---------|------|------|----------------|
| Access Service | Windows | 8100 | `/health` |
| Router vNext | Windows | 8000 | `/api/health` |
| Caddy Proxy | Windows | 8080 | routes `/access/*`, `/router/*`, UI at `/` |
| Spark Agent | Spark (192.168.50.197) | 8000 | `/health` |
| Ollama | Spark | 11434 | `/api/tags` |

### Request Flow

```
UI → Caddy(8080) → Router vNext(8000) → Spark Agent(8000) → Ollama(11434)
```

### Runtime Configuration

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `spark/agent/specs/`. Profile details change frequently with container/runtime updates.

**Source of Truth for profiles:** `spark/agent/specs/*.yaml` + `spark/profiles/*.sh`  
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)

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

**Current Phase:** 2.9.7 — UI Upgrade  
**Status:** ✅ Complete  
**Concept:** `workspace/2.9.7_UI_Upgrade.md` (v2.1.0, master) + per-WP files  
**Objective:** UI-only improvements — chat UX, telemetry display, RuntimeLauncher collapsible cards + settings persistence. Zero backend changes.

### Phase 2.9.7 Work Packages

| # | WP | Concept File | Scope | Status |
|---|-----|-------------|-------|--------|
| 1 | 2.9.7.2 | `2.9.7.2_Chat_TokenParsing.md` | Token/timing parsing fix | ✅ Done |
| 2 | 2.9.7.1 | `2.9.7.1_Chat_ClearOnSwitch.md` | Clear chat on model/profile switch | ✅ Done |
| 3 | 2.9.7.3 | `2.9.7.3_RTL_CollapsibleCards.md` | Collapsible cards (`<details>/<summary>`) | ✅ Done |
| 4 | 2.9.7.4 | `2.9.7.4_RTL_PersistSettings.md` | Persist settings + last success | ✅ Done |

Execution order: 2 → 1 → 3 → 4. Direct to `master`, one commit per WP.

### Previous Phase: 2.9.6 — Refactoring Phase 2 ✅

| Sub-Phase | Scope | Status |
|-----------|-------|--------|
| 2.9.6.1 | UI: JS comment cleanup, CSS split, JS split | ✅ Done |
| 2.9.6.2 | Router: Comment cleanup, obsolete tests, Fact Sheet | ✅ Done |
| 2.9.6.3 | Spark: Dead file audit, legacy removal, docs consolidation | ✅ Done |
| 2.9.6.4 | Agent: V1.4 headers (5 files), phase tags (4 files) | ✅ Done |

### Last Completed

| Phase | Tag | Date | Summary |
|-------|-----|------|---------|
| 2.9.7.4 | — | 2026-02-07 | RTL Persist Settings: inner details state persistence (param groups + effective launch), a11y fix (buttons out of summary), toggle handlers for all collapse states. Phase 2.9.7 complete. |
| 2.9.6.4 | `v2.9.6.4` | 2026-02-07 | Agent Code Quality: V1.4 headers added to 5 files, phase tags updated in 4 files. All 9 agent source files standardized. |
| 2.9.6.3 | `v2.9.6.3` | 2026-02-07 | Spark Cleanup: legacy router + UI removed, 13 stale docs deleted, model matrices consolidated to docs/, README removed. ~3,600 lines removed. |
| 2.9.6.2 | `v2.9.6.2` | 2026-02-07 | Router Refactoring: comment cleanup, test_api.py removed (37 tests), FACT_SHEET.md added, README.md removed. Split deferred. |
| 2.9.6.1 | `v2.9.6.1` | 2026-02-07 | UI Refactoring: comment cleanup, CSS split, JS split, V1.4 headers |
| 2.9.4G | — | 2026-02-06 | TRT UI Parity + Context Truncation |
| 2.9.4F | `v2.9.4f` | 2026-02-06 | TRT Script Harmonization (6 scripts, 6 specs) |
| 2.9.4E | `v2.9.4e` | 2026-02-05 | vLLM Container Upgrade + Script Harmonization |

### Blockers

None currently.

### Deferred / Backlog

| Item | Priority | Note |
|------|----------|------|
| Phase 2.9.5 Git Service | Medium | Spec approved, waiting |
| Phase 3 Epoptis (Observability) | — | Future |
| Gateway + CORDIS Workbench Integration | — | Future |
