# Gepetto OS — Master Orientation

**Version:** v1.78.0
**Date:** 2026-05-14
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

**Coding Invariants:** See `Workspace/Coding_Invariants.md` (v1.0) for the ten code-level rules that apply across every domain. Every concept includes a Coding Invariants Check at Lifecycle Step 4b — *after* Triangle Review, as a quality optimization step on the matured concept. Reading the document earlier is discouraged because it would constrain the solution space during free design exploration.

**Governance Process:** See `Workspace/Governance_Process.md` (v3.0) for the normative governance contract (Single Source of Truth, UI as Intent Surface + Read-Only Consumer, Encapsulation Boundary + DTO Mandate, Lifecycle Discipline, Workflow Order by Client Type). Every concept that touches identity, trust, approval, workspace boundary, UI consumption of governance state, or code-element lifecycle includes a Governance Process Check at Lifecycle Step 4c — *after* Triangle Review, parallel to the Coding Invariants Check. Same rationale: reading the document earlier would constrain the solution space during free design exploration.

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
| **4b. Coding Invariants Check** | Self-assess Triangle-approved concept against `Coding_Invariants.md`. Discuss FAILs explicitly (FAIL does not auto-block; forces documented decision). Quality optimization step, not a pre-filter. | Claude drafts, Mirko accepts | Filled gate table in concept |
| **4c. Governance Process Check** | Self-assess Triangle-approved concept against `Governance_Process.md` (only if concept touches identity, trust, approval, workspace boundary, UI consumption of governance state, or code-element lifecycle). Discuss FAILs explicitly (FAIL does not auto-block; forces documented decision). Quality optimization step, not a pre-filter. Symmetric to 4b. | Claude drafts, Mirko accepts | Filled gate table in concept |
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
.\Gepetto\venv\Scripts\python.exe -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests -v --basetemp=C:\Temp\pytest-gepetto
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
| S1 Access Service (EC/file_service) | v1.8.0 | Production-Ready | `Gepetto/EC/file_service/access-service-factsheet.md` |
| S2 Router vNext (EC/router) | v1.2.0 | Stable | `Gepetto/EC/router/FACT_SHEET.md` |
| S3 UI (EC/ui) | v0.12.0 | Active | `Gepetto/EC/ui/FACT_SHEET.md` |
| M² Governance | v1.0.0 | Production-Ready | `Gepetto/M2/FACT_SHEET.md` |
| S5 Worker Bee (EC/workerbee) | v0.1.0 | Production-Ready | `Gepetto/EC/workerbee/FACT_SHEET.md` |
| Spark Agent | v0.5.0 | Active | `workspace/FACT_SHEET_SparkAgent.md` |
| Config Layer | v1.0.0 | Stable | `Gepetto/config/FACT_SHEET.md` |
| Persistence Framework | v1.0.0 | Stable | `Gepetto/persistence/FACT_SHEET.md` |
| MK Governance | v1.0.0 | Stable | `Gepetto/MK/governance/FACT_SHEET.md` |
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

### Documentation Freeze (active until BL-051 closure)

Fact Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) are **frozen**. Inconsistencies between Fact Sheets and current code are accepted as known debt during this period.

**Reason:** BL-046 + BL-051 produce massive changes to the documented surface; updating Fact Sheets before BL-051 closes would be wasted work.

**Rules during freeze:**
- Backlog items that touch Fact-Sheet-documented components do NOT update Fact Sheets.
- Discrepancies discovered during execution are recorded as Catch-Up notes inside `BL-053` Detail Card (Documentation Refresh Sweep).
- Code drops (e.g. removing deprecated modules) proceed without parallel Fact-Sheet updates — the resulting "Fact Sheet references nonexistent code" inconsistency is qualitatively equivalent to the existing freeze debt.

**Freeze lifts at:** BL-051 closure, via BL-053 (Documentation Refresh Sweep).

---

**Strategic Sequence (Re-Sequenced 2026-05-08, post BL-051 closure):**

Optimiert auf schnelle Backlog-Reduktion: kleinste/mechanischste Items zuerst, strategische Architektur-Items danach.

*Phase A — Operative Cohort (Quick-Win, kleinste zuerst):*

| # | BL | Effort | Charakter |
|---|----|--------|-----------|
| A1 | BL-05V | M | GovernanceTooling-Aufteilung (nur wenn produktiv nötig) |
| A2 | BL-05X | M | Storage Consolidation (JSONL→SQLite) |
| A3 | BL-063 | M | Correlation ID Discipline (Cross-Service) |

*Phase B — Strategic Architecture Items (Triangle-Pflicht):*

| # | Item | Form |
|---|------|------|
| B1 | BL-060 | PathResolver — I/O-Komponenten Workspace-stateless |
| B2 | BL-058 | MCP/HTTP Adapter S1-Routing-Erzwingung (Sicherheit) |
| B3 | BL-062 | Identity & Trust Model (Sicherheit, hängt teils an B2) |
| B4 | BL-055 → BL-054 → BL-056 | Database Resilience Sequence |
| B5 | BL-036 | Multi-device setup (XL) |
| B6 | BL-050 + BL-052 gekoppelt | Profile Generator + Phase 4.1.1 Reactivation |

*Off-Strategic-Sequence (langfristige Vision):* BL-014 (CORDIS rebuild), BL-029 (Domain restructuring), BL-041 (EC/Router streaming).

Referenz: `BacklogMaster.md` §2a Strategic Sequence.

**Active WP:** **TBD** — BL-066 closed 2026-05-14. Branch `feature/bl-066-cleanup` bleibt offen als **Sammel-Branch** für Post-BL-051-Aufräumarbeiten (Memory #13). Nächste BL: **BL-067 (Sondierung)** — Operations-Surface Cleanup (`Gepetto/M2/admin.py` + PIII-15 file_service tote API-Surface). Sondierungs-Pass entscheidet Form (Triangle-Pflicht ja/nein). Konsolidierter Live-Smoke + `--no-ff`-Merge erst nach allen BLs auf dem Sammel-Branch.

**Document Hierarchy (Pflicht-Read pro WP):**

*Active anchor documents (post-BL-051):*
1. `workspace/Governance_Process.md` (v2.0, IST-Snapshot nach BL-051 Phase 2)
2. `workspace/Target_Architecture.md` (v1.3) — Soll-Architektur, Quality Gate
3. `workspace/Coding_Invariants.md` (v1.0) — code-level rules
4. `workspace/BacklogMaster.md` — Strategic Sequence + BL-Index (read on demand, NOT during bootstrap)

*Per-WP additions:* the relevant `BL-XXX_*.md` Concept document for the active WP, plus any IST-Analysis or specialty documents the Concept itself lists as Pflicht-Read.

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **1590 Tests grün** auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests + Gepetto/MK + Gepetto/tests` (Stand BL-066 AP-4 Closure 2026-05-14, on `feature/bl-066-cleanup`). Vorher 1715 (BL-05W master). Phase 4.3 Smoke-Lehre bleibt gültig: **Tests grün != Live-System grün**. UI-Schicht und externe Konfig-Files sind Pytest-blind — strukturelle Coverage-Lücke wird in BL-053 Documentation Refresh Sweep adressiert.

### Last Completed (recent 3)

| Phase | Date | Summary |
|-------|------|---------|
| BL-066 | 2026-05-14 | Post-BL-051 Dead-Code & One-Shot-Migration Sweep. 4 mechanische APs auf `feature/bl-066-cleanup`: AP-1 `pre_fill_workspace_root_bl051` (PIII-4), AP-2 `migrate_from_yaml`-Cluster (PIII-3), AP-3 `policies_dir`-Resolution-Chain (PIII-12, repo-weiter Pre-Flight fand 76 Hits + Cross-Module-Dock `M2/policy/tests/test_granular_actions.py`), AP-4 `S2ProfilesClient` (PIII-6). Plus Bonus-`chore`-Commit für 4 stale `Phase 2.20`-Marker während AP-3 Final-Sweep. Tests 1715 → 1590 (−125). 5 Commits, kein Merge yet — Branch bleibt als Sammel-Branch offen für BL-067 (Sondierung). PIII-15 verlässt BL-066 (falsche BL-001-Forward-Reserve korrigiert), wandert mit Andock-Befund A1 (`M2/admin.py` 340 LOC standalone-CLI parallel zu `/ops/*`) in neuen BL-067. Memory-Lehren: repo-weite Pre-Flight-Pflicht bei öffentlichen Konstruktor-Parametern, Sammel-Branch-Konvention, Andock-Sammler-Konvention, Bonus-Commit-Disziplin (`chore` statt `refactor` bei abweichender Thematik). |
| BL-053 | 2026-05-13 | Documentation Refresh Sweep (post-BL-051). Phase I: 11 Modul-APs (kleinste zuerst, Spark deferred auf BL-052 wegen σ-Pivot). Phase II ad acta (Aufräumen inline pro Modul, kein separater Pass). Phase III Belastbarkeits-Prüfung: 18 PIIIs durch Cluster R1–R8, 2 Andocks (PIII-1 → BL-055, PIII-11 → BL-058), 7 aufgelöst (PIII-2, 5, 8, 9, 10, 16, 7/13/14 als nicht-zwingende Refactors gedroppt), 2 Items via Andock-Block in BL-052 Stub (PIII-17, 18), 5 PIIIs gebündelt zu neuem **BL-066** (Post-BL-051 Dead-Code & One-Shot-Migration Sweep, M, REF, Sequence Position TBD bis eigener Sondierungschat). 2 obsolete UI-Doku-Files sofort gedroppt (`IST-Analysis.md`, `Layout-Approval-Contract.md`). BacklogMaster v0.50.0 → v0.52.3 (BL-053 absorbiert BL-05Z, BL-065 neu, BL-066 neu, 4 Andocks integriert). master.md v1.76.x → v1.77.0. Memory-Lehren: Pragmatismus-Heuristik, Auflösen-heißt-auflösen, Andock-vor-Cluster, `access_read_tail`-LOC-Trick. |
| BL-05W | 2026-05-11 | Legacy Profile-Binding Retire. `governance.db.clients.active_profile_id` column dropped (Migration 005, native SQLite DROP COLUMN). Residue of the retired static client→profile binding model — runtime lifecycle lives in `registry.db.runtime_instances.runtime_status` since BL-046 Slice 2 + BL-051. Production state 7/7 NULL pre-migration. Touchpoints: Migration 005, seed 001, `Client` dataclass field, `MKStore` row mapper, `GovernanceTooling.set_active_profile` method + `clear_slot` reset SQL + 3 docstrings, CLI subcommand `client set-profile` + `cmd_client_set_profile` + dispatcher + display block + module docstring. Test drops: MK `test_tooling.py` (TestSetActiveProfile class, parametrize entry, clear_slot setup+assertion), MK `test_cli.py` (TestClientSetProfile class, show null-dash assertion, header docstring), MK `test_persistence_integration.py` (column set, seed-null test); S1 `test_ops_authz.py` + `test_workspace_root_per_client.py` (negative-leakage assertions); Router `test_api_clients.py` + `test_dto_factory.py` (Client kwarg). Tests 1732→1715 (−17). DB-Backup pre-migration; NULL-count guard `0` pre-migration. Single commit on master, tag `v1.57.0`. |

### Blockers

*(none)*

### Backlog

**Document:** `workspace/BacklogMaster.md`. Strategic Sequence siehe oben (Phase A/B Tabellen). Backlog-Details bei Bedarf direkt lesen.

**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.
