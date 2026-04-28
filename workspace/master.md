# Gepetto OS — Master Orientation

**Version:** v1.56.0
**Date:** 2026-04-28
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
This document is a bootstrap artifact for manual + LLM-assisted operation. It will be superseded by automated system memory (Epoptis, CORDIS, Agent curation). Optimization target = immediate usefulness, not longevity.

---

## 1. Project Vision & Scope

**Gepetto OS** is a distributed AI ecosystem running on NVIDIA DGX Spark (ARM64, 128GB unified memory) with Windows development coordination.

**Components:** Worker Bees (local LLM instances), Queens (cloud AIs: ChatGPT, Claude), CORDIS (knowledge base), Gateway (auth/governance), Access Service (filesystem governance), Router vNext (LLM routing), UI (Gepetto Workbench).

**Target Architecture:** See `Workspace/Target_Architecture.md` (v1.1) for the formal domain model (7 domains: CORDIS, M², MK, E³, Epoptis, Kalliope, EC). The Target Architecture is the system's constitution — every development concept must validate against it as a final quality gate.

**Phase 4 Strategic Framework:** See `Workspace/Phase4_Strategic_Framework.md` (v0.5) for the Cognitive Architecture — Dual-Node Context Separation strategy. Covers second compute node (ProArt P16), memory/context management, and Architect/Executor protocol.

**Goal:** Autonomous, self-improving, locally anchored intelligences with controlled access to external models.

**Non-Goals:** SaaS product, multi-tenant, public API, mobile client.

---

## 2. Work Process & Rules

### Development Lifecycle

| Step | Activity | Who | Output |
|------|----------|-----|--------|
| **0. Handoff** | Previous chat creates handoff prompt with IST, decisions, open questions, relevant files | Claude + Mirko | Handoff artifact |
| **1. Bootstrap** | New chat reads master.md (always first), then phase documents | Claude | Context established |
| **2. Scope** | Scope discussion: What exactly are we building? What's in/out? Clarify open questions | Mirko + Claude | Scope agreement |
| **2b. Gate** | Concept Justification Gate (see below). ≥1 concrete, evidenced YES required. | Claude | Gate result |
| **3. IST + Concept** | Claude analyzes codebase, creates development concept as **chat artifact** (NOT to repo!). | Claude | Concept artifact v0.1 |
| **4. Triangle Review** | Concept sent to ChatGPT + Gemini. Integrate feedback. Iterate until all satisfied. | Mirko + all AIs | Concept vN (APPROVED) |
| **5. Persist** | Only the final approved version is written to `workspace/`. Feature branch opened. | Claude + Mirko | WP file in repo + branch |
| **6. Execute** | Implementation in work packages (APs). Per AP: code → commit → next AP. | Claude (code) + Mirko (commits) | Commits on feature branch |
| **7. Verify** | E2E smoke test on target environment | Mirko | Tests passed |
| **8. Close** | Update docs (master.md), merge, tag, create handoff for next chat | Claude + Mirko | Merged + tagged + handoff |

### Justification Gate (Step 2b)

| # | Before investing in IST + Concept, answer: |
|---|---------------------------------------------|
| 1 | Does it **simplify** architecture? (fewer components, interfaces, data flows) |
| 2 | Does it **eliminate** complexity — or just relocate it? |
| 3 | Does it **unblock** a concrete downstream WP? (name it) |
| 4 | Does it **fix** a demonstrated problem? (cite evidence) |
| 5 | Does it **resolve** a specific Target Architecture mismatch? (§ ref) |

≥1 strong YES (concrete, evidenced, falsifiable) → PASS. Otherwise → PARTIAL / WEAK / FAIL. Self-assessed; Mirko intervenes if contested.

**Lifecycle Rules:**

- **Artifact-first:** Concepts live as chat artifacts until Triangle-approved. Only the final approved version is persisted to the repo.
- **Work Packages (APs):** Every concept is split into APs (AP-0 = branch, AP-1..n = implementation, AP-last = docs/merge). APs are token-safe — a chat can be interrupted after any completed AP.
- **AP granularity:** APs must be small enough to be implemented in 1–2 AI responses. If more, split further.
- **Token limits:** If a chat approaches token limits, the current AP must be completed and a handoff created before starting a new chat.
- **Breakout Sessions:** If an AP is blocked by a side question requiring its own analysis cycle, open a breakout session in a separate chat. Naming: parent WP + `x` suffix (3.3ax, 3.3bx). Closed only when result is integrated back.
- **Scope Escalation:** During execution, Claude may fix syntax and mechanical errors independently. Conceptual changes → consult Mirko first.
- **Git:** Claude provides ready-to-execute git commands. Mirko executes all commits. Feature branch for complex WPs. `--no-verify` standard — but test execution is explicitly covered in AP-N.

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
| Claude web_search / web_fetch | **Forbidden for research tasks** | Only allowed for quick factual lookups during implementation |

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
| Main | `D:\Lab` | `origin/master` | `master` | Design docs, specs (`workspace/`), Gepetto application code (`Gepetto/`: EC, M2, MK, config) |
| Spark (Deployment) | `D:\Lab\Spark` | `gepetto-spark` | `main` | Agent, Ollama configs, shell scripts, profiles |

**Note:** `D:\Lab\Gepetto` is a subdirectory in the Main repo, NOT a separate repository. Spark is a sibling repo (`D:\Lab\Spark`).

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\Lab\Gepetto\Epoptis\assessment\` | LLM Assessment Center (WP 4.1.1) — erster Epoptis-Bewohner |
| `D:\Lab\workspace\` | Master.md, concepts, specs |
| `D:\Lab\Gepetto\EC\file_service\` | Access/File Service (S1) |
| `D:\Lab\Gepetto\EC\router\` | Router vNext (S2) |
| `D:\Lab\Gepetto\EC\ui\` | Workbench UI (S3) |
| `D:\Lab\Gepetto\EC\workerbee\` | S5 Worker Bee |
| `D:\Lab\Gepetto\EC\registry\` | S0 Service Registry |
| `D:\Lab\Gepetto\EC\caddy\` | Caddy proxy + Caddyfile (S4) |
| `D:\Lab\Gepetto\M2\` | Governance — session_manager, policy_engine, confirmation_hub, service.py |
| `D:\Lab\Gepetto\MK\policies\` | Policy configs (zones.yaml, worker_policy.yaml, worker_governance.yaml). `clients.yaml` retired in BL-046 Slice 1 E-1 (2026-04-26) — client state lives in `Gepetto/MK/governance/data/governance.db`. `worker_governance.yaml` wird in BL-046 Slice 2 Compact Phase 5 retired (Daten wandern in `runtime_instances`-Spalten). |
| `D:\Lab\Gepetto\config\` | Config Layer (runtime.json, loader.py) |
| `D:\Lab\Z_Archiv\` | Archived legacy code + old root files (gitignored) |
| `D:\Lab\Spark\profiles\` | Shell scripts per runtime profile |
| `D:\Lab\Spark\agent\` | Spark Agent (resolver, specs) |

### Golden Path: Setup (First Run / New Machine)

```powershell
cd D:\Lab\Gepetto
pwsh -ExecutionPolicy Bypass -File .\setup.ps1               # Bootstrap: checks tools, auto-installs via winget, creates venv
pwsh -ExecutionPolicy Bypass -File .\setup.ps1 -CheckUpdates  # Also check for newer versions
```

### Golden Path: Start Gepetto (Windows)

```powershell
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
```

### Golden Path: Run Tests

```powershell
cd D:\Lab
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests -v --basetemp=C:\Temp\pytest-gepetto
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
# Step 2: Spark — pull (stash required)
ssh gepetto@spark-509a
cd ~/gepetto-spark
git stash
git pull origin main
git stash pop

# Step 3: If profile scripts changed — reinstall
bash profiles/install_profiles.sh

# Step 4: Restart & verify
sudo systemctl restart spark-agent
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

Component details live in each module's Fact Sheet. Active components:

| Component | Version | Status | Fact Sheet |
|-----------|---------|--------|------------|
| S0 Service Registry (EC/registry) | v0.1.0 | Production-Ready | `Gepetto/EC/registry/FACT_SHEET.md` |
| S1 Access Service (EC/file_service) | v1.8.0 | Production-Ready | `workspace/FACT_SHEET_S1_AccessService.md` |
| S2 Router vNext (EC/router) | v1.2.0 | Stable | `workspace/FACT_SHEET_S2_Router.md` |
| S3 UI (EC/ui) | v0.12.0 | Active | `workspace/FACT_SHEET_S3_UI.md` |
| M² Governance | v1.0.0 | Production-Ready | `workspace/FACT_SHEET_M2.md` |
| S5 Worker Bee (EC/workerbee) | v0.1.0 | Production-Ready | `workspace/FACT_SHEET_S5_WorkerBee.md` |
| Spark Agent | v0.5.0 | Active | `workspace/FACT_SHEET_SparkAgent.md` |
| Config Layer | v1.0.0 | Stable | `workspace/FACT_SHEET_Config.md` |
| Ollama | v0.13.1 | Stable | — |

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

**Document:** `workspace/Target_Architecture.md` (v1.1)
**Rule:** Read Target Architecture ONLY at final concept validation (Quality Gate). Do NOT read during concept development — focus on functionality first, validate structure last.

### Portability & ENV Bridge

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
**Source of Truth for Spark deployment scripts:** `Spark/profiles/*.sh` (manual)
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)
**Source of Truth for runtime dependencies:** `Gepetto/requirements.txt`

| Runtime | Current Container Image | Profiles | Notes |
|---------|------------------------|----------|-------|
| vLLM | `vllm:26.02-py3` (vLLM 0.15.1) | 9 profiles, 5 FC-enabled, all 32k (except GPT-OSS-120B: 16k) | Wave 1+2 complete |
| TensorRT | `release:1.3.0rc7` | 6 profiles on rc7, 1 pinned to `1.3.0rc2`, all 32k | Wave 2 complete |
| SGLang | `sglang:26.02-py3` | No profiles yet | Container downloaded |
| Ollama | System service (always-on) | 6 engines (16B–72B) | Unchanged |

---

## 5. Development Templates

### When to Use What

| Situation | Template | Location |
|-----------|----------|----------|
| New phase/feature | Concept Master | `workspace/DevelopmentconceptMaster.md` |
| Component documentation | Fact Sheet | `workspace/FACT_SHEET_TEMPLATE.md` |
| Code/config files | V1.4 Header | `workspace/Header_Template.md` |
| MCP tool functions | MCP Tool Rules | `workspace/MCP_Tool_Rules.md` |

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

**Last Completed:** **BL-046 Triangle Review für UI Consumer Boundary + Process Doc v1.0 + Charter v0.8.0** 2026-04-28. Triangle Review (ChatGPT, Gemini) auf Phase-4.3-Smoke-Befunden ergab strukturelle Erkenntnis: die drei UI-Drifts A/B/C sind nicht isolierte Bugs, sondern Symptome einer unmigrierten UI-Konsumenten-Schicht (M² Backend Truth durchgeführt, UI nicht). Inventur identifizierte sieben Boundary-Verletzungen in drei Gruppen. Synthese-Outcome: **Path α′ + γ** — minimaler Stabilisierungspatch für aktuellen Branch (drei UI-Quick-Fixes), dann separater BL-051 für UI Consumer Boundary Rebuild. Persistiert: `workspace/BL-046_Governance_Process_v1.0.md` (830 Zeilen, APPROVED, Target-Architecture-validiert). Charter auf v0.8.0 gehoben mit ehrlicher Closure-Sprache und §13 Process Documents.

**Next:** **Path α′ — Minimaler Stabilisierungspatch (Phase 5 von BL-046):** drei UI-Quick-Fixes ausführen, dann BL-046 v1 mergen.
- 4.3.A: `Gepetto/EC/ui/config.js` `clientId: "gepetto_ui"` → `"internal_0"` (eine Zeile)
- 4.3.B: `chat-view.js` + `chat-view-renderer.js` Field-Vereinheitlichung `runtime` → `active_runtime` (sechs Lese-Stellen plus eine Synth-Schreib-Stelle), oder Quick-Fallback `?.active_runtime || ?.runtime` am Send-Caller
- 4.3.C: `runtime-launch-renderer.js:68` Display-Name-Lookup über `unifiedProfiles`-Cache

**4.3.D, 4.3.E, 4.3.F deferred zu BL-051** (Triangle Review Konsens, ChatGPT explizit: "D/E/F nur, wenn sie unmittelbare Smoke-Blocker sind, nicht als Architekturumbau"). Damit revidiert Operator-Position 2026-04-28 ("alle sechs in BL-046"). Begründung: D/E/F sind architektonische Items, deren Wurzeln im UI Consumer Boundary Refactor sauber adressiert werden — nicht durch Spot-Fixes auf einem schon vollen Branch.

After Path α′: Smoke 3 + 5 Re-Run, dann Phase 5 Cleanup (Migrationen 008/009, retired YAML löschen, master.md update final, merge `feature/bl-046` → `master`, Tag `v1.53.0`). Danach **BL-051** in eigenem Branch starten gemäß Process Doc v1.0 §10 Sequenz.

**Active WP:** BL-046 v1 Closure (Path α′).

**Document Hierarchy (Pflicht-Read bei BL-046-Wechsel und BL-051-Onboarding):**
1. `workspace/Target_Architecture.md` (v1.1, system constitution)
2. `workspace/BL-046_Charter.md` (v0.8.0, Architecture Charter — §13 listet Process Documents)
3. `workspace/BL-046_Governance_Process_v1.0.md` (UI Consumer Boundary Process Contract, authoritative spec for BL-051)
4. `workspace/BL-046_Slice_2_Compact_Tracker.md` (live status)
5. `workspace/BL-046_Phase_4.3_Smoke_Protocol.md` (Verdict + Befunde)

Branch: `feature/bl-046`.

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **1114 Tests grün** auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests`. Phase 4.3 Smoke-Lehre bestätigt: **Tests grün != Live-System grün**. UI-Schicht und externe Konfig-Files sind Pytest-blind — strukturelle Coverage-Lücke wird in BL-051 Concept als Open-Item adressiert (UI-Test-Setup aus BL-051 Q3-Frage).

**Known Issues (Status nach Triangle Review):**
- **4.3.A — UI-Header-Drift:** GovernanceTab 403er. **In Path α′ (BL-046 v1).**
- **4.3.B — UI-Chat-Request-Drift:** `M2Client.execute: options.runtime is required`. **In Path α′ (BL-046 v1).**
- **4.3.C — UI-Wording "Active Profile":** zeigt `runtime_profile_id` statt `display_name`. **In Path α′ (BL-046 v1).**
- **4.3.D — S2-Health-Endpoint-Design:** `unhealthy` wenn Ollama offline, auch wenn vLLM/TRT funktional. **Deferred zu BL-051** (Health-Endpoint gehört zur S2-DTO-Schicht-Überholung).
- **4.3.E — State-Update-Drift `runtime_status`:** `Qwen3-30B-A3B-FP4` stuck `loading`. **Deferred zu BL-051** (Wurzel ist Per-Client vs. Per-Profile Status — OD-1 in Process Doc, Per-Client als Live-Wahrheit, Per-Profile als diagnostisch). Quick-Fix der DB-Zeile darf jederzeit gemacht werden (SQL-Update einer Zeile auf `idle`).
- **4.3.F — M²-Bundle-Logging:** `assemble_governance_bundle` loggt Bundle nicht explizit. **Deferred zu BL-051** (M² Observability gehört mit den anderen Telemetry-Gaps).
- **MCP-Konfig-Drift (behoben):** `claude_desktop` → `external_1` in `%APPDATA%\Claude\claude_desktop_config.json`. Slice-1-Closure.

### Last Completed (recent 3)

| Phase | Date | Summary |
|-------|------|---------|
| BL-046 Triangle Review + Process Doc v1.0 + Charter v0.8.0 | 2026-04-28 | Triangle Review (ChatGPT, Gemini) auf Phase-4.3-Befunden. Inventur 7 Boundary-Verletzungen. Process Doc v1.0 persistiert (830 Zeilen, APPROVED, Target-Architecture CONFORMANT). Charter v0.7.6 → v0.8.0 mit §13 Process Documents + Slice 4 deferred zu BL-051. Path α′ + γ als gewählter Pfad. D/E/F deferred (revidiert ursprüngliche "alle sechs"-Position). |
| BL-046 Slice 2 Compact Phase 4.3 (Live-Smoke) | 2026-04-28 | Verdict FAIL (UI-Drift). Backend 7/7 Pflicht-PASS, Worker-End-to-End bestätigt via curl mit Tool-Call gegen S1. UI Smoke 3 PARTIAL + Smoke 5 FAIL. MCP-Konfig-Fix `claude_desktop` → `external_1` als Slice-1-Closure. |
| BL-046 Slice 2 Compact Phase 4.4 (sync_ollama retire) | 2026-04-27 | Operator-Decision Option A. `sync_ollama_instances` Stub + Stub-Tests + Doku-Kommentare entfernt. 1114 Tests grün. Charter §8 Ollama-Sonderregeln zu 100% live. Phase-4-Gate-Item 4.4 ✅. |

### Blockers

| Blocker | Blocks | Resolution |
|---------|--------|------------|
| **Path α′ — drei UI-Quick-Fixes (4.3.A/B/C)** | BL-046 v1 Merge | Drei UI-Edits, Smoke 3+5 PASS, dann Phase 5 Cleanup |
| **BL-051 Concept-Start** | Productive UI work after BL-046 v1 merge | Concept-Artefakt in neuem Branch `feature/bl-051-ui-consumer-rebuild` gemäß Process Doc v1.0 §10 Sequenz |

### Backlog

**Document:** `workspace/BacklogMaster.md` (v0.26.0, BL-051 als READY/ARCH/CROSS-CROSS in Cluster E — Architecture Evolution)
**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested.