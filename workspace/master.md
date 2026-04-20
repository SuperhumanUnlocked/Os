# Gepetto OS — Master Orientation

**Version:** v1.49.2  
**Date:** 2026-04-20  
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

**Phase 3 Strategic Plan:** See `Workspace/Phase3_Strategic_Plan.md` (v1.7.0) for the consolidated planning document covering knowledge architecture, spike results, workpackage plan, architectural decisions, and runtime landscape. This is the master reference for Phase 3 work.

**Phase 4 Strategic Framework:** See `Workspace/Phase4_Strategic_Framework.md` (v0.5) for the Cognitive Architecture — Dual-Node Context Separation strategy. Covers second compute node (ProArt P16), memory/context management, and Architect/Executor protocol. Phase 4.1 ready for WP planning, Phases 4.2–4.3 intentionally deferred.

**Goal:** Autonomous, self-improving, locally anchored intelligences with controlled access to external models.

**Non-Goals:** SaaS product, multi-tenant, public API, mobile client.

---

## 2. Work Process & Rules

### Development Lifecycle

| Step | Activity | Who | Output |
|------|----------|-----|--------|
| **0. Handoff** | Previous chat creates handoff prompt with IST, decisions, open questions, relevant files | Claude + Mirko | Handoff artifact |
| **1. Bootstrap** | New chat reads master.md (always first), then phase documents (Strategic Plan, Contracts) | Claude | Context established |
| **2. Scope** | Scope discussion: What exactly are we building? What's in/out? Clarify open questions | Mirko + Claude | Scope agreement |
| **2b. Gate** | Concept Justification Gate (see below). ≥1 concrete, evidenced YES required. Otherwise: PARTIAL (absorb), WEAK (Triangle first), or FAIL (reject). | Claude | Gate result |
| **3. IST + Concept** | Claude analyzes codebase, creates development concept as **chat artifact** (NOT to repo!). The concept is Claude's design proposal — it may suggest architecture and scope refinements. The Triangle Review (Step 4) is the quality gate. | Claude | Concept artifact v0.1 |
| **4. Triangle Review** | Concept sent to ChatGPT + Gemini. Integrate feedback. Iterate until all satisfied. | Mirko + all AIs | Concept vN (APPROVED) |
| **5. Persist** | Only the final approved version (post Triangle Review) is written to `workspace/`. Feature branch opened. Intermediate versions must never be written to the repository. | Claude + Mirko | WP file in repo + branch |
| **6. Execute** | Implementation in work packages (APs). Per AP: code → commit → next AP. | Claude (code) + Mirko (commits) | Commits on feature branch |
| **7. Verify** | E2E smoke test on target environment | Mirko | Tests passed |
| **8. Close** | Update docs (master.md, Strategic Plan), merge, tag, create handoff for next chat | Claude + Mirko | Merged + tagged + handoff |

### Justification Gate (Step 2b)

| # | Before investing in IST + Concept, answer: |
|---|---------------------------------------------|
| 1 | Does it **simplify** architecture? (fewer components, interfaces, data flows) |
| 2 | Does it **eliminate** complexity — or just relocate it? |
| 3 | Does it **unblock** a concrete downstream WP? (name it) |
| 4 | Does it **fix** a demonstrated problem? (cite evidence) |
| 5 | Does it **resolve** a specific Target Architecture mismatch? (§ ref) |

≥1 strong YES (concrete, evidenced, falsifiable) → PASS. Otherwise → PARTIAL / WEAK / FAIL. Applies to all WPs and breakout sessions. Self-assessed; Mirko intervenes if contested.

**Lifecycle Rules:**

- **Artifact-first:** Concepts live as chat artifacts until Triangle-approved. Only the final approved version is persisted to the repo.
- **Work Packages (APs):** Every concept is split into APs (AP-0 = branch, AP-1..n = implementation, AP-last = docs/merge). APs are token-safe — a chat can be interrupted after any completed AP. An AP is complete only when code is implemented, committed, and passes its defined checks.
- **AP granularity:** APs must be small enough to be implemented in 1–2 AI responses. If an AP requires more, split it further. Never split a single AP across chats.
- **Token limits:** If a chat approaches token limits, the current AP must be completed and a handoff created before starting a new chat.
- **Breakout Sessions:** If an AP is blocked by a side question requiring its own analysis cycle (IST → Concept → Review → Execute), open a breakout session in a separate chat. Naming: parent WP + `x` suffix (3.3ax, 3.3bx). A breakout is closed only when its result is integrated back into the parent WP and confirmed by handoff.
- **Scope Escalation:** During execution, Claude may fix syntax and mechanical errors independently. Conceptual changes (scope, architecture, design) → consult Mirko first. No silent re-design.
- **Git:** Claude provides ready-to-execute git commands. Mirko executes all commits. Feature branch for complex WPs. `--no-verify` standard — but test execution is explicitly covered in AP-N (verification step). Tests are never optional.

### Roles

| Role | Strength |
|------|----------|
| **Claude** | Implementation, code, tests, IST analysis |
| **ChatGPT** | Strategic design, architecture review, challenge assumptions |
| **Gemini** | Optional additional perspective |
| **Mirko** | Final authority, production testing, all Git commits |

### Research Policy

| What | Who | Rule |
|------|-----|------|
| Web research (best practices, specs, alternatives) | Perplexity, Gemini | Claude drafts a research brief, Mirko sends it |
| Implementation (code, tests, IST analysis) | Claude | Claude's token budget is reserved for operational work |
| Claude web_search / web_fetch | **Forbidden for research tasks** | Only allowed for quick factual lookups during implementation (e.g., checking a PyPI version) |

Claude NEVER uses web_search/web_fetch for exploratory research, competitive analysis, or best-practice surveys. These burn tokens that are needed for code work.

### Git Workflow

| Repo | Branch Policy | Merge Trigger |
|------|--------------|---------------|
| Main (`D:\Lab`) | `feature/*` → `master` | WP complete + tests pass |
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

- All APs complete (implemented, committed, checks pass)
- Smoke test on target environment
- Section 6 of this doc updated
- Git commands provided to Mirko for commit + tag
- Triangle Review sign-off
- Handoff created for next chat

---

## 3. Repo Map & Golden Paths

### Two Repositories

| Repo | Local Path | Remote | Branch | Content |
|------|-----------|--------|--------|---------|
| Main | `D:\Lab` | `origin/master` | `master` | Design docs, specs (`Workspace/`), Gepetto application code (`Gepetto/`: EC, M2, MK, config) |
| Spark (Deployment) | `D:\Lab\Spark` | `gepetto-spark` | `main` | Agent, Ollama configs, shell scripts, profiles |

**Note:** `D:\Lab\Gepetto` is a subdirectory in the Main repo, NOT a separate repository. Spark is a sibling repo (`D:\Lab\Spark`).

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\Lab\Gepetto\Epoptis\assessment\` | LLM Assessment Center (WP 4.1.1) — erster Epoptis-Bewohner |
| `D:\Lab\Workspace\` | Master.md, concepts, specs |
| `D:\Lab\Gepetto\EC\file_service\` | Access/File Service (S1) — file_ops, write_executor, adapters |
| `D:\Lab\Gepetto\EC\router\` | Router vNext (S2) |
| `D:\Lab\Gepetto\EC\ui\` | Workbench UI (S3, HTML/JS/CSS) |
| `D:\Lab\Gepetto\EC\workerbee\` | S5 Worker Bee (WP 3.3) — agentic loop, tool schema, preflight |
| `D:\Lab\Gepetto\EC\registry\` | S0 Service Registry (WP 3.4) — SQLite DB, store, admin CLI, spec generator |
| `D:\Lab\Gepetto\EC\caddy\` | Caddy proxy + Caddyfile (S4) |
| `D:\Lab\Gepetto\M2\` | Governance — session_manager, policy_engine, confirmation_hub, service.py (WP 3.3) |
| `D:\Lab\Gepetto\MK\policies\` | Policy configs (clients.yaml, zones.yaml, worker_policy.yaml, worker_governance.yaml) |
| `D:\Lab\Gepetto\config\` | Config Layer (runtime.json, loader.py) |
| `D:\Lab\Z_Archiv\` | Archived legacy code + old root files (gitignored) |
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
.\Start_Gepetto_Workbench.ps1             # Starts Access(8100) + Router(8000) + S5(8300) + M²(8200) + Caddy(8080), opens browser
.\Start_Gepetto_Workbench.ps1 -NoBrowser  # Headless
```

### Golden Path: Individual Services (Debug/Development — 5 Terminals)

**Preamble (every terminal except Caddy):** `cd D:\Lab\Gepetto` then `$env:PYTHONPATH = "D:\Lab"`

| Terminal | Command |
|----------|---------|
| S1 Access (8100) | `.\venv\Scripts\python.exe -m Gepetto.EC.file_service.adapters.http_adapter` |
| S2 Router (8000) | `.\venv\Scripts\python.exe -m uvicorn Gepetto.EC.router.service:app --host 127.0.0.1 --port 8000` |
| S5 Worker (8300) | `.\venv\Scripts\python.exe -m Gepetto.EC.workerbee.http_adapter` |
| M² (8200) | `.\venv\Scripts\python.exe -m Gepetto.M2.service` |
| Caddy (8080) | `cd D:\Lab\Gepetto\EC\caddy` then `.\caddy.exe run --config Caddyfile` |

### Golden Path: Health Checks

```powershell
curl http://127.0.0.1:8100/health            # Access Service direct
curl http://127.0.0.1:8000/api/health        # Router vNext direct
curl http://127.0.0.1:8300/health            # S5 Worker Bee direct
curl http://127.0.0.1:8200/health            # M² Service direct
curl http://127.0.0.1:8080/access/health     # Via Caddy (e2e)
curl http://127.0.0.1:8080/router/api/health # Via Caddy (e2e)
curl http://127.0.0.1:8080/m2/health         # Via Caddy (e2e)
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

### Golden Path: Main Repo (Gepetto Code + Workspace)

```powershell
cd D:\Lab
git add <files>
git commit --no-verify -m "type(scope): description"
git push origin master   # or feature branch
```

---

## 4. System Architecture

### Component Registry

| Component | Version | Status | Location |
|-----------|---------|--------|----------|
| S0 Service Registry (EC/registry) | v0.1.0 | Production-Ready (273 tests), SQLite DB + shared library | Windows |
| Access Service (EC/file_service) | v1.8.0 | Production-Ready (315 tests) | Windows |
| Router vNext (EC/router) | v1.2.0 | Stable (51 tests) | Windows |
| UI (EC/ui) | v0.12.0 | Active | Windows |
| M2 Governance | v1.0.0 | Production-Ready (82+55 tests), HTTP service (Port 8200) | Windows |
| S5 Worker Bee (EC/workerbee) | v0.1.0 | Production-Ready (195 tests), HTTP service (Port 8300) | Windows |
| Spark Agent | v0.5.0 | Active | Spark |
| Ollama | v0.13.1 | Stable | Spark |

### Services & Ports

| Service | Host | Port | Health Endpoint |
|---------|------|------|----------------|
| Access Service (S1) | Windows | 8100 | `/health` |
| Router vNext (S2) | Windows | 8000 | `/api/health` |
| M² Service | Windows | 8200 | `/health` |
| S5 Worker | Windows | 8300 | `/health` |
| Caddy Proxy (S4) | Windows | 8080 | routes `/access/*`, `/router/*`, `/m2/*`, UI at `/` |
| Spark Agent | Spark (192.168.50.151) | 8000 | `/health` |
| Ollama | Spark | 11434 | `/api/tags` |

### Target Architecture Reference

**Document:** `Workspace/Target_Architecture.md` (v1.0)  
**Rule:** Read Target Architecture ONLY at final concept validation (Quality Gate). Do NOT read during concept development — focus on functionality first, validate structure last. This saves tokens and keeps development focused.

### Request Flow

```
UI → Caddy(8080) → Router vNext(8000) → Ollama(spark:11434)                               # Ollama (always-on): direct, no Agent
UI → Caddy(8080) → Router vNext(8000) → Spark Agent(spark:8000) → Container(spark:8001/8002)  # Heavy (vLLM/TRT)
UI → Caddy(8080) → M²(8200) /execute → S5(8300) → vLLM(spark:8001) + S1(8100) Tools       # Worker (WP 3.4x: S0 tools:true + MK governance)
UI → Caddy(8080) → M²(8200) /execute → S2 Router(8000)                                     # Chat (WP 3.4x: S0 tools:false, no MK)
```

**Note:** Spark Agent is NOT an Ollama proxy. It only handles `/resolve` for Heavy profile validation.
**Note:** M² `/execute` is S0-based router (WP 3.4x). S0 capabilities.tools drives routing, MK authorizes worker execution. S5 is NOT exposed through Caddy — M² is sole entry point.

### S0 Service Registry (WP 3.4)

SQLite DB + shared library. Single Source of Truth for model identity, runtime deployment, and agent spec data. All services on Windows access directly (no HTTP service). DB at `Gepetto/EC/registry/data/registry.db`.

**Schema:** `models` (18 rows, identity + sedcard) + `runtime_instances` (22 rows, deployment + state + agent_spec JSON).
**Key invariants:** Exclusive Slot (max 1 running Heavy per device, enforced atomically). Running Heavy must have endpoint. Status transitions validated.
**Consumers:** S2 reads profiles at startup, writes status fire-and-forget. M² reads per-request (fresh connection, WAL cross-process fix) + resolves dynamic LLM endpoint. Admin CLI for management.
**Agent Specs:** Generated from Registry via `admin generate-specs`, not hand-written. Spark Agent reads YAML from disk (unchanged).
**AD-3.8 (amended):** M² may import `EC.registry` (shared infra). M² must NOT import `EC.workerbee` (lifecycle).

**Admin CLI:**
```powershell
$env:PYTHONPATH = "D:\Lab"
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin list
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin show vllm-qwen32b-fp4
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin export --output backup.json
.\Gepetto\venv\Scripts\python.exe -m Gepetto.EC.registry.admin generate-specs --output D:\Lab\Spark\agent\specs\
```

### Portability & ENV Bridge (Phase 2.10)

Machine-specific values live in `config/runtime.json` + `runtime.local.json` (gitignored). Start-Script exports as ENV.

| ENV Variable | Purpose | Consumers |
|---|---|---|
| `GEPETTO_SPARK_HOST` | Spark network IP (replaces `127.0.0.1` in all endpoints) | S2 `runtimes_loader`, M² `_resolve_llm_endpoint`, Caddy |
| `GEPETTO_SPARK_ENDPOINT` | Full Spark Agent URL | S2 `runtimes_loader` |
| `GEPETTO_UI_ROOT` | Absolute path to UI files | Caddy |
| `GEPETTO_*_HOST/PORT` | Service host/port overrides | Caddy, cross-service |

**Rule:** No machine-specific IPs/hostnames in Git-committed config. Safe default = `127.0.0.1` (degraded mode without Spark).

### Runtime Configuration

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `Spark/agent/specs/`. Profile details change frequently with container/runtime updates.

**Source of Truth for model/runtime data:** S0 Registry DB (`EC/registry/data/registry.db`). Agent Specs generated from Registry.
**Source of Truth for Spark deployment scripts:** `Spark/profiles/*.sh` (manual, unchanged)
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)  
**Source of Truth for runtime dependencies:** `Gepetto/requirements.txt` (main). Service-level requirements files are reference only.

| Runtime | Current Container Image | Profiles | Notes |
|---------|------------------------|----------|-------|
| vLLM | `vllm:26.02-py3` (vLLM 0.15.1) | 9 profiles, 5 FC-enabled (Wave 1), all 32k (except GPT-OSS-120B: 16k) | Wave 1+2 complete (2026-03-20) |
| TensorRT | `release:1.3.0rc7` | 6 profiles on rc7, 1 pinned to `1.3.0rc2`, all 32k | Wave 2 complete (2026-03-20) |
| SGLang | `sglang:26.02-py3` | No profiles yet (Backlog) | Container downloaded, Spark Playbook confirmed support |
| Ollama | System service (always-on) | 6 engines (16B–72B) | Unchanged |

---

## 5. Development Templates

### When to Use What

| Situation | Template | Location |
|-----------|----------|----------|
| New phase/feature | Concept Master | `Workspace/DevelopmentconceptMaster.md` |
| Phase 3 planning context | Strategic Plan | `Workspace/Phase3_Strategic_Plan.md` |
| Phase 4 strategic framework | Phase 4 Framework | `Workspace/Phase4_Strategic_Framework.md` |
| Phase 4.1.1 Assessment Center | Assessment Konzept | `Workspace/WP_4.1.1_Assessment_Center.md` |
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

**Last Completed:** Phase 4.1.1x AP-c1c + Concept-Revision v1.1.0 — Integration-Tests (`test_e2e.py`) auf `InstanceWithProfile` + `profile_alias` migriert: 18 Tests grün (6 Klassen: Config, ModuleImports, M2ToS5Flow, M2ToS2Flow, WorkerUnavailable, ThinRouterBoundary). Zwei AP-a2-Fallout-Issues während Phase-D-Versuch entdeckt: (1) `registry/bootstrap.py` rief `count_models()` — v2-DB liefert 0 → Startup-Fatal. Fix: → `count_profiles()` (separater Commit). (2) pytest-Cleanup-Bug auf Python 3.14 + Windows → Workaround via `--basetemp=C:\Temp\pytest-gepetto`. Stack-Start zeigte zusätzlich: S2 Router nutzt `list_instances_with_models()` + 8+ `InstanceWithModel`-Felder → Router ist v1-stuck. Concept v1.0.0 → v1.1.0 revidiert: AP-c1 absorbiert AP-c3 (Router) als c1d, AP-c2 (UI) als c1e; Live-DoD verschiebt sich als c1f ans Ende. Triangle skipped per Mirko-Direct-Approval (Reihenfolge-Änderung, keine Design-Änderung). 3 Commits auf `feature/bl-032-source-of-truth`: fix(registry) bootstrap, test(workerbee) c1c, docs(workspace) v1.1.0.
**Next:** Phase 4.1.1x AP-c1d (Router-Migration) — `EC/router/config/runtimes_loader.py` + `core/runtime_manager.py` auf `list_instances_with_profiles()` + `profile_alias` + `model_handle` umstellen. Pre-Check Step 0: Feld-Mapping `InstanceWithProfile` vs. alte `InstanceWithModel`-Felder (`health_url`, `container_name`, `start_script`, `stop_script`, `warmup_*`, `max_seq_len`, `capabilities`). `tests/test_s2_registry.py` komplett neu analog `M2/tests/test_execution_router.py` (c1a-Pattern). Scope: ~150 LOC + Tests. Commit: `feat(router): migrate to profile_alias-based config loader (BL-032 AP-c1d)`.
**Previous:** Phase 4.1.1x AP-c1b — S5-Migration auf `profile_alias` + `model_handle`. 11-Feld ProfileInfo, Startup-Cache `app.state.profiles_by_alias`, Context-Enum-Check + Cross-Check (Defense-in-Depth). 5 Testdateien migriert. S5-Baseline 163 passed, M² 182 + Registry 339 (keine Regression). 1 Commit.
**Contract:** `workspace/WP_3.1_Worker_Execution_Contract.md` (v0.6, historical)  
**Architecture:** `workspace/Target_Architecture.md` (v1.1, APPROVED) — §3a Device-Local Agents added  
**Phase 4 Framework:** `workspace/Phase4_Strategic_Framework.md` (v0.5) — Cognitive Architecture  
**Phase 4.1 WP:** `workspace/WP_4.1_Second_Node.md` — Infrastructure ready, assessment center + spike execution next  
**Phase 4.1.1 Konzept:** `workspace/WP_4.1.1_Assessment_Center.md` (v0.5, APPROVED) — Epoptis/Assessment als erster Bewohner  
**Phase 4.1.1x Breakout:** `workspace/WP_BL-032.md` (v1.2.1, in execution) — Profile/Model Source of Truth. AP-a + AP-b complete; AP-c1 concept in `workspace/WP_BL-032_AP-c1_Concept.md` (v1.1.0, APPROVED) — c1a + c1b + c1c done; c1d (Router) next, then c1e (UI), then c1f (Live-DoD)  
**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target)  

**Naming convention:** Breakout sessions use parent WP number + `x` suffix (3.3ax, 3.3ay, 3.4x, etc.).

### Strategic Sequence

**Completed:** WP 3.1 (Contract) → 3.3 (S5+M²) → 3.2 (Bootstrap) → 3.3a+ax (UI) → 3.3bx1 (Models+Cleanup) → 3.4 (S0 Registry, v3.4.0, 909 tests) → 3.4x (S0-Based Routing) → Step 5b (max_tokens UI + WAL fix) → 3.3b (Worker Write Access, v3.3b.0, 1000 tests) → 3.4.1 (Unified Runtime Management, v3.4.1.0, 1040 tests) → BL-002 (S2 Live Registry Reads, 1036 tests) → BL-009 (Tab-switch DOM caching) → BL-030/035/045 (UI Status Fixes, 1036 tests) → RuntimeManager Refactoring (1036 tests) → BL-044 (Factsheets Update). WP 3.3bx2 (Toolshop) DISSOLVED.

**MCP Tools (11 total):** `access_list`, `access_read_preview`, `access_read_tail`, `access_read_range`, `access_tree`, `access_read_multi`, `access_search_content`, `access_write`, `access_append`, `access_edit`, `access_delete`

**HTTP Endpoints (11 total, S1):** `/access_list`, `/access_read_preview`, `/access_read_tail`, `/access_read_range`, `/access_tree`, `/access_search_content`, `/access_read_multi`, `/access_write`, `/access_append`, `/access_edit`, `/access_delete`

**Test baseline Main:** 1036 passed.
**Test baseline Spark:** 16 passed.

### Last Completed (recent 5 — full history in Phase3_Strategic_Plan.md)

| Phase | Date | Summary |
|-------|------|---------|
| BL-032 AP-c1c + v1.1.0 | 2026-04-20 | Integration-Tests Migration + Concept-Revision + discovered fixes. test_e2e.py komplett neu (18 Tests, 6 Klassen). AP-a2-Fallout-Issues: bootstrap.py count_models→count_profiles (separater fix commit), pytest --basetemp Workaround für Windows+Python-3.14 Symlink-Bug. Live-DoD-Versuch zeigte Router-Code ist v1-stuck (InstanceWithModel + list_instances_with_models + 8+ stale Felder). Concept v1.0.0→v1.1.0: AP-c2 (UI) + AP-c3 (Router) als c1e/c1d absorbiert; Live-DoD als c1f ans Ende. Triangle skipped per Mirko-direct-approval. 3 Commits: fix(registry), test(workerbee), docs(workspace). |
| BL-032 AP-c1b | 2026-04-20 | S5 → profile_alias execution. http_adapter/preflight/worker_loop/result_envelope rewritten: 11-field ProfileInfo (selected_context_limit + context_allowed), startup cache from RegistryStore.list_profiles(), two-invariant context budget check (enum + cross-check per Concept §3.7), execution_profiles.py/yaml physically deleted (AP-c4 now empty). 5 test files migrated, 1 deleted. S5 163 passed, M² 182 + Registry 339 (no regression). 1 commit (Chat 8 + Chat 9). |
| BL-032 AP-c1a | 2026-04-20 | M² → profile_alias routing. service.py/execution_router/governance_bundle/audit_logger rewritten. Triple-AND worker gate (profile.worker_capable + client.worker_authorized + capabilities.tools + s5_online). Context Enum model (`context_requested` ∈ `context_allowed`). X-Client-Id header for deny-path. worker_governance.yaml DEPRECATED (physical deletion in AP-c5). Temperature moved to worker_policy.defaults. /api/worker/models removed. 4 test files migrated, 1 deleted, 15 new tests. M² 182 passed, Registry 339 passed (no regression). BL-045 (Client Identity Abstraction) added to backlog. 2 commits. |
| BL-044 | 2026-04-12 | Factsheets Update. All 9 component fact sheets created or updated: S1 v2.0.0, S2 v2.0.0, UI v3.0.0, S0 v1.0.0 (new), M² v1.0.0 (new), S5 v1.0.0 (new), Spark Agent v1.0.0 (new), Config v1.0.0 (new). Caddy README sufficient. |
| RT-Refactor | 2026-04-12 | RuntimeManager Refactoring. Split runtime_manager.py (1000 LOC) into 3 files: _agent_helpers.py (Agent2 HTTP, resolve, failure reporting), _health.py (health polling, warmup, alive-guard), runtime_manager.py (~730 LOC orchestrator). load_profile() decomposed from 216-line monolith into 40-line orchestrator + 5 phase methods. Triangle-approved, BL-003 explicitly excluded. 4 commits. |


### Blockers

| Blocker | Blocks | Resolution |
|---------|--------|------------|
| (none) | — | — |

### Backlog

**Document:** `Workspace/BacklogMaster.md` (v0.21.0, 20 items, 7 clusters)  
**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested (e.g., phase planning, backlog triage, WP selection).  
**Summary:** 0 READY, 7 INSUFFICIENT, 13 IDEA. Recent: BL-045 (Client Identity Abstraction, RESEARCH) added post-AP-c1a.
