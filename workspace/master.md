# Gepetto OS — Master Orientation

**Version:** v1.5.1  
**Date:** 2026-03-04  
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
| Access Service | v1.4.3 | Production-Ready (165/165 tests, excl. MCP dep) | Windows | ✅ |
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

### Request Flow

```
UI → Caddy(8080) → Router vNext(8000) → Ollama(spark:11434)                               # Ollama (always-on): direct, no Agent
UI → Caddy(8080) → Router vNext(8000) → Spark Agent(spark:8000) → Container(spark:8001/8002)  # Heavy (vLLM/TRT)
```

**Note:** Spark Agent is NOT an Ollama proxy. It only handles `/resolve` for Heavy profile validation.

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

**Current Phase:** 2.10 — Portability  
**Status:** ✅ Complete — merged to master, tagged `v2.10.0`  
**Concept:** `workspace/Phase_2.10_Portability_Concept.md` (v1.7.1)

### Phase 2.10 Work Packages

| # | WP | Scope | Status |
|---|-----|-------|--------|
| 0 | Pre-Exec | Git branch `feature/2.10-portability` | ✅ Done |
| 1 | 2.10.1 | Config Layer (runtime.json, loader, ENV overrides, 30 tests) | ✅ Done |
| 2 | 2.10.2 | Access Service portability (service.yaml, venv cleanup, test fixes) | ✅ Done |
| 3 | 2.10.3 | Router vNext portability (safe defaults, imports, docs) | ✅ Done |
| 4 | 2.10.4 | Caddy portability (Caddyfile ENV variables, spaces fix) | ✅ Done |
| 5 | 2.10.5 | Start/Setup scripts, Router ENV Bridge, requirements.txt | ✅ Done |
| 6 | 2.10.6 | UI cosmetic (placeholder text) | ✅ Done |
| 7 | 2.10.7 | Validation (smoke tests, rename tests, spaces test) | ✅ Done |

### Previous Phase: 2.9.7 — UI Upgrade ✅

| # | WP | Scope | Status |
|---|-----|-------|--------|
| 1 | 2.9.7.2 | Token/timing parsing fix | ✅ Done |
| 2 | 2.9.7.1 | Clear chat on model/profile switch | ✅ Done |
| 3 | 2.9.7.3 | Collapsible cards | ✅ Done |
| 4 | 2.9.7.4 | Persist settings + last success | ✅ Done |

### Last Completed

| Phase | Tag | Date | Summary |
|-------|-----|------|---------|
| 2.10d | — | 2026-03-04 | MCP Adapter JIT hot-reload (Truth-Split fix). Triangle Review: Claude, ChatGPT, Gemini. |
| 2.10c | — | 2026-03-04 | Access Service stabilization (gepetto_ui client, action mapping, reload_config, legacy endpoint removal). |
| 2.10b | — | 2026-03-04 | Access Service bug fixes (stale refs, ENV export). Phase 2.10b complete. |
| 2.10 | `v2.10.0` | 2026-03-03 | Portability complete. Rename + Spaces tests passed. 30+165+47 tests green. |
| 2.9.7.4 | — | 2026-02-07 | RTL Persist Settings. Phase 2.9.7 complete. |
| 2.9.6.4 | `v2.9.6.4` | 2026-02-07 | Agent Code Quality: V1.4 headers + phase tags. |
| 2.9.6.3 | `v2.9.6.3` | 2026-02-07 | Spark Cleanup: ~3,600 lines removed. |
| 2.9.6.2 | `v2.9.6.2` | 2026-02-07 | Router Refactoring: comment cleanup, FACT_SHEET.md. |
| 2.9.6.1 | `v2.9.6.1` | 2026-02-07 | UI Refactoring: CSS split, JS split, V1.4 headers. |

### Current Phase: 2.10d — MCP Adapter Hot-Reload ✅

**Prerequisite:** Phase 2.10c ✅
**Objective:** Fix MCP Adapter workspace root isolation (Truth-Split: HTTP Adapter had correct root, MCP Adapter was stale).
**Concept:** `workspace/Phase_2.10d_MCP_Adapter_HotReload_Concept.md` (v0.1.0) — Triangle Review approved 2026-03-04 (Claude, ChatGPT, Gemini)

| WP | Scope | Status |
|----|-------|--------|
| 2.10d.1 | JIT mtime+size freshness check in MCP Adapter (`_ensure_config_freshness()`) | ✅ Done |
| 2.10d.2 | 4 new tests (reload, no-op, fail-open, handler enforcement) + pre-existing test fixes | ✅ Done |
| 2.10d.3 | Live smoke test: Root wechsel via Governance Panel → MCP Adapter sieht neuen Root sofort | ✅ Done |

### Previous Phase: 2.10c — Access Service Stabilization ✅

**Prerequisite:** Phase 2.10 ✅, Phase 2.10b ✅  
**Objective:** Fix critical runtime bugs (UI client missing, action mapping, stale refs in reload). No new features.
**Concept:** `workspace/Phase_2.10c_Access_Stabilization_Concept.md` (v0.3.1) — Triangle Review approved 2026-03-04

| WP | Scope | Status |
|----|-------|--------|
| 2.10c.1 | Add `gepetto_ui` admin client to `clients.yaml` + smoke proof | ✅ Done |
| 2.10c.2 | Fix FileOps action mapping (`"read"` → granular actions) | ✅ Done |
| 2.10c.3 | Fix `reload_config()`: full YAML reload + fresh components + InMemoryStore B8 fix | ✅ Done |
| 2.10c.4 | Remove legacy `/config/workspace` endpoint + test | ✅ Done |
| 2.10c.5 | Update Fact Sheet to v1.5.0 | ✅ Done |

### Previous Phase: 2.10b — Access Service Bug Fixes ✅

**Concept:** `workspace/Phase_2.10b_Concept.md` (v0.1.0) — Triangle Review approved 2026-03-03

| WP | Scope | Status |
|----|-------|--------|
| 2.10b.1 | Bug 1: `apply_workspace_root_change()` stale refs + behavioral test | ✅ Done |
| 2.10b.2 | Bug 2: Export `GEPETTO_WORKSPACE_ROOT` (resolved, non-empty) in start script | ✅ Done |

### Blockers

None.

### Deferred / Backlog

| Item | Priority | Note |
|------|----------|------|
| Phase 2.11 Migration + Git Restructure | High | Depends on 2.10d completion |
| MCP Adapter → HTTP-Bridge Umbau | Medium | Kill-switch: wenn MCP mehr als workspace_root syncen muss, 2. Host nötig, oder Writes konsistenten State brauchen. Spec in 2.10d Concept Abschnitt 6. |
| Phase 2.9.5 Git Service | Medium | Spec approved, waiting |
| Phase 3 Epoptis (Observability) | — | Future |
| Gateway + CORDIS Workbench Integration | — | Future |
