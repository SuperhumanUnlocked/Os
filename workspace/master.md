# Gepetto OS — Master Orientation

**Version:** v1.18.0  
**Date:** 2026-03-18  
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

**Phase 3 Strategic Plan:** See `Workspace/Phase3_Strategic_Plan.md` (v1.2.0) for the consolidated planning document covering knowledge architecture, spike results, workpackage plan, architectural decisions, and runtime landscape. This is the master reference for Phase 3 work.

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
| Gateway | v1.11.5 | Archived (`Z_Archiv/`) — patterns in `Legacy_Patterns.md` | — | ❌ (removed) |
| CORDIS (legacy) | v2.1.0 | Archived (`Z_Archiv/`) — proto-Epoptis, schema seed preserved | — | ❌ (removed) |
| Access Service (EC/file_service) | v1.8.0 | Production-Ready (315 tests) | Windows | ✅ |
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
UI → Caddy(8080) → M² /execute → S5 WorkerBee → vLLM(spark:8001) + S1 Tools               # Worker (Phase 3, AD-3.2)
UI → Caddy(8080) → M² /execute → S2 Router (chat-only fallback)                              # Chat via M² (AD-3.2)
```

**Note:** Spark Agent is NOT an Ollama proxy. It only handles `/resolve` for Heavy profile validation.
**Note:** M² `/execute` is a thin structural router (AD-3.2). See `WP_3.1_Worker_Execution_Contract.md` v0.6.

### Runtime Configuration

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `Spark/agent/specs/`. Profile details change frequently with container/runtime updates.

**Source of Truth for profiles:** `Spark/agent/specs/*.yaml` + `Spark/profiles/*.sh`  
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)  
**Source of Truth for runtime dependencies:** `Gepetto/requirements.txt` (main). Service-level requirements files are reference only.

| Runtime | Current Container Image | Profiles | Notes |
|---------|------------------------|----------|-------|
| vLLM | `vllm:26.02-py3` (vLLM 0.15.1) | 7 profiles (6 active, phi4 garbage on vLLM) | Updated 2026-03-15 (WP 3.0a) |
| TensorRT | `release:1.3.0rc7` | 5 profiles on rc7, 1 pinned to `1.3.0rc2` | Llama-4 Scout pinned (MoE deadlock on rc7/SM121) |
| SGLang | `sglang:26.02-py3` | No profiles yet (Backlog) | Container downloaded, Spark Playbook confirmed support |
| Ollama | System service (always-on) | 6 engines (16B–72B) | Unchanged |

---

## 5. Development Templates

### When to Use What

| Situation | Template | Location |
|-----------|----------|----------|
| New phase/feature | Concept Master | `Workspace/DevelopmentconceptMaster.md` |
| Phase 3 planning context | Strategic Plan | `Workspace/Phase3_Strategic_Plan.md` |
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

**Current Phase:** 3.1 — Worker Execution Contract  
**Status:** ✅ WP 3.1 Concept v0.6 REVISED (Triangle Review: Claude, ChatGPT, Gemini). AD-3.2 (M² Execution Routing), AD-3.3 (Processing Pipeline), AD-3.4 (Context Budget Contract). Ready for WP 3.3 (Implementation).  
**Concept (last):** `workspace/WP_3.1_Worker_Execution_Contract.md` (v0.6 REVISED)  
**Architecture:** `Workspace/Target_Architecture.md` (v1.0, APPROVED)  
**Machine:** ASUS ProArt P16  
**Branch:** `master`

### Phase 2.21 — Legacy Substance Check (COMPLETE)

Top-down, architecture-driven analysis of all legacy modules. **Result: 0 code reuse across 40+ modules.**

| # | WP | Scope | Result |
|---|-----|-------|--------|
| 1 | 2.21.1 | Gateway (15 modules) | 0 code, 4 deferred concept patterns, 9 dump |
| 2 | 2.21.2 | WorkerBee (7 modules) | 0 code, 2 anti-patterns for S5, all dump |
| 3 | 2.21.3 | Legacy CORDIS (25+ files) | 0 code, 1 schema concept (Epoptis seed), all else dump |
| 4 | 2.21.4 | Decision summary | `Legacy_Patterns.md` v1.0.0 created |

**Key findings:**
- All legacy code is evolutionary dead weight. New implementation is more efficient than adaptation.
- M² is largely sufficient for near-term Worker Bee path (sessions, approvals, file policies). Only potential gap: rate limiting.
- WorkerBee’s linear pipeline and probabilistic scoring are **anti-patterns** for S5 (needs cyclic agentic loop + deterministic validation).
- Legacy "CORDIS" = proto-Epoptis (system self-inventory), not proto-CORDIS (knowledge base). Schema pattern preserved.
- Worker Bees need **curated bootstrap knowledge** (architecture, policies, templates) as pre-loaded context — not just dynamic file access.

**Deliverables:** `Legacy_Patterns.md` (4 deferred patterns, 2 anti-patterns, 1 Epoptis seed schema, 1 quality standard)

### Phase 2.22 — Dump or Recycle Execution (COMPLETE)

| Action | Status |
|--------|--------|
| Archive `_legacy/` to `Z_Archiv/` | ✅ Done |
| Archive root legacy files (.env.gateway.*, smoke_test.ps1, etc.) | ✅ Done |
| Archive old dirs (docs/, tools/, tests/) to `Z_Archiv/` | ✅ Done |
| `Legacy_Patterns.md` created | ✅ Done (in 2.21) |
| master.md updated | ✅ This version |
| Tag | `v2.21.0` (pending) |

### Spike 3.0b Results (APPROVED)

15 model/runtime/parser combinations evaluated. Gate Viability passed.

| Rank | Model | Runtime | Parser | Tests | Speed | VRAM |
|------|-------|---------|--------|-------|-------|------|
| 🥇 | Qwen3-8B-FP4 (NVFP4) | vLLM | hermes | 5/5 | ~35 t/s | ~10 GB |
| 🥈 | Qwen3-8B-FP8 | vLLM | hermes | 5/5 | ~23 t/s | ~10 GB |
| 🥉 | Qwen3-14B-NVFP4 | vLLM | hermes | 5/5 | ~15 t/s | ~15-20 GB |
| 4 | Nemotron-3-Nano-30B | vLLM | qwen3_coder | 4/5 | ~42 t/s | ~28 GB |
| 5 | Qwen3-32B-FP4 | vLLM | hermes | 5/5 | ~10 t/s | ~84 GB |

**Key findings:** vLLM is the only runtime with native FC parsing. Qwen3 family is dominant. NVFP4 on Blackwell: 52% faster than FP8. TRT-LLM lacks native FC (needs adapter). Parser must match model explicitly (no auto-detect).

**Direction:** A-lite (Orchestrator first) — FC works with minimal prompt; remaining problems are loop orchestration, parser/runtime normalization, context control, failure recovery.

**Full report:** `D:\Lab\Spike\SPIKE_REPORT.md` (v1.1, APPROVED by ChatGPT + Gemini)

### Next Strategic Sequence

1. ~~WP 3.1: Worker Execution Contract~~ — ✅ DONE. Concept v0.6 revised + approved (AD-3.2, AD-3.3, AD-3.4).
2. **WP 3.3: S5 Worker Bee Implementation (`EC/S5workerbee/`)** — cyclic agentic loop based on WP 3.1 contract. Dummy bootstrap strings.
3. **WP 3.2: Bootstrap Knowledge (Worker Packs)** — content for 3 injection slots. Curate after Worker exists (avoid YAGNI).
4. **M² enrichment** only as far as worker contract requires (governance bundle API, tool permissions)
5. Later: Epoptis for component graphs / telemetry
6. Later: Budget/Redaction/HMAC when external API providers arrive

**MCP Tools (11 total, unchanged):** `access_list`, `access_read_preview`, `access_read_tail`, `access_read_range`, `access_tree`, `access_read_multi`, `access_search_content`, `access_write`, `access_append`, `access_edit`, `access_delete`

**HTTP Endpoints (9 total):** `/access_list`, `/access_read_preview`, `/access_read_tail`, `/access_read_range`, `/access_tree`, `/access_search_content`, `/access_read_multi`, `/access_write`, `/access_append`

**Test baseline:** 315 passed, 0 xfail (Config 30 + EC 202 + M2 82 + 1 bugfix)

### Last Completed

| Phase | Tag | Date | Summary |
|-------|-----|------|---------|
| 3.1 | — | 2026-03-18 | Worker Execution Contract concept v0.6 REVISED. 4 sub-contracts + 3 ADs (AD-3.2 M² Execution Routing, AD-3.3 Processing Pipeline, AD-3.4 Context Budget). 10 RQs. Unified conversation flow. Multi-device forward-compatible. Triangle Review: Claude + ChatGPT + Gemini. |
| 3.0b | — | 2026-03-17 | Spike Gate APPROVED. 15 model/runtime combinations tested. vLLM + Qwen3 = proven FC path. Qwen3-8B-FP4 recommended Worker. Direction: A-lite (Orchestrator first). Full report: `Spike/SPIKE_REPORT.md`. |
| 3.0c | — | 2026-03-16 | HTTP Adapter Upgrade: renamed /fs/* → /access_* (MCP parity), added /access_tree, /access_search_content, /access_read_multi. 315 tests. |
| 3.0a | — | 2026-03-15 | Spark System Updates: vLLM 26.02, TRT 1.3.0rc7 (Scout pinned rc2), 4 new models, SGLang 26.02 downloaded. Known issues: Phi-4 vLLM garbage (KV-Cache bug), Scout MoE deadlock on rc7. Ops Guide v1.3. |
| 2.22 | — | 2026-03-14 | Legacy archived to Z_Archiv/. Root cleaned. Codebase legacy-free. |
| 2.21 | — | 2026-03-14 | Legacy Substance Check complete. 0 code reuse, 40+ modules assessed, `Legacy_Patterns.md` created. |
| 2.20b | `v2.20b.2` | 2026-03-13 | MCP Toolset complete. 11 tools, 308 tests, 19/19 smoke. |
| 2.20 | `v2.20.0` | 2026-03-12 | Structural Realignment. EC/M2/MK structure. 236 tests. |
| 2.11 | `v2.11.0` | 2026-03-08 | HW Migration complete. ASUS ProArt P16. |
| 2.10 | `v2.10.0` | 2026-03-03 | Portability complete. Config Layer, ENV-first. |

### Blockers

None.

### Deferred / Backlog

| Item | Priority | Note |
|------|----------|------|
| ~~Phase 3.0a~~ | ~~Done~~ | ✅ Spark System Updates complete. |
| ~~Phase 2.22~~ | ~~Done~~ | ✅ Legacy archived, root cleaned. |
| Spark: New model profiles (FC-tested) | Medium | Qwen3-14B-NVFP4 (5/5), Qwen3-8B-FP4 (5/5), Nemotron-Nano-30B (4/5) — need production profiles with FC flags |
| Spark: SGLang runtime integration | Medium | Container ready, Playbook confirmed. Create profiles + Agent support. Test FC with Phi-4. |
| Spark: NVIDIA Bugreport Scout+rc7 | Low | MoE deadlock on SM121. Document for NVIDIA Developer Forum. |
| Spark: NVIDIA Bugreport Phi-4 vLLM | Low | Missing fp8 KV-Cache Scaling Factors in NVFP4 checkpoint. |
| Spark: Consolidate model caches | Low | Two cache dirs (~/.cache/huggingface + ~/trtllm/hf-cache). Unify. |
| Spark: Clean old containers | Low | vLLM 26.01, TRT 1.3.0rc2 — after full validation. |
| ~~WP 3.1: Worker Execution Contract~~ | ~~Done~~ | ✅ Concept v0.6 revised. 4 sub-contracts + AD-3.2 (M² Execution Routing), AD-3.3 (Processing Pipeline), AD-3.4 (Context Budget). Unified conversation flow. Multi-device forward-compatible. |
| **WP 3.3: Worker Implementation** | **High — NEXT** | Build S5 Worker Bee (`EC/S5workerbee/`) + M² `/execute` routing based on WP 3.1 v0.6 contract. Incl. processing pipeline fields, context budget preflight, worker discovery API. Dummy bootstrap strings. Real telemetry data for RQ-9. |
| **WP 3.2: Bootstrap Knowledge (Worker Packs)** | **High** | Define content for 3 injection slots. Follows WP 3.3 (needs running Worker as consumer). |
| Curated Knowledge Base for Workers | High | Architecture, policies, templates as pre-loaded context. Design: DB, curated docs, or hybrid. |
| M² Rate Limiting | Medium | Only near-term M² gap (if workers can flood requests). |
| MCP Adapter → HTTP-Bridge Umbau | Medium | Kill-switch: wenn MCP mehr als workspace_root syncen muss. |
| Phase 2.9.5 Git Service | Medium | Spec approved, waiting. |
| Phase 3 Epoptis (Observability) | Medium | Schema seed from 2.21. Component graphs, telemetry, audit sink. |
| N1 CORDIS Rebuild | Low | Future. Dialectical knowledge base for external knowledge. |
| M² Budget/Redaction/HMAC | Low | Deferred until external API providers arrive. Patterns in `Legacy_Patterns.md`. |
