# Gepetto OS — Master Orientation

**Version:** v1.73.0
**Date:** 2026-05-10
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

### Documentation Freeze (active until BL-051 closure)

Fact Sheets (`workspace/FACT_SHEET_*.md`, `Gepetto/**/FACT_SHEET.md`) are **frozen**. Inconsistencies between Fact Sheets and current code are accepted as known debt during this period.

**Reason:** BL-046 + BL-051 produce massive changes to the documented surface; updating Fact Sheets before BL-051 closes would be wasted work.

**Rules during freeze:**
- Backlog items that touch Fact-Sheet-documented components do NOT update Fact Sheets.
- Discrepancies discovered during execution are recorded as Catch-Up notes inside `BL-053` Detail Card (Documentation Refresh Sweep).
- Code drops (e.g. removing deprecated modules) proceed without parallel Fact-Sheet updates — the resulting "Fact Sheet references nonexistent code" inconsistency is qualitatively equivalent to the existing freeze debt.

**Freeze lifts at:** BL-051 closure, via BL-053 (Documentation Refresh Sweep).

---

**Last Completed:** **BL-051 AP-14** 2026-05-08 (Branch `feature/bl-051-governance-workspace-runtime`). BL-051 Closure. Phase 3 vollständig abgeschlossen. **Archivierung nach `workspace/Finished/`:** vier Dokumente per `git mv` verschoben — `BL-046_Charter.md` (Header v0.9.0 mit Closure-Notiz, dann `BL-046_Charter_v0.9.0.md`), `BL-051_Governance_Workspace_and_Run_Developmentconcept.md` (kein Rename, Original-Dateiname bleibt, Operator-Entscheidung 2026-05-08: Concept wird nicht zu `BL-051_Concept.md` v1.0 promoted, weil das Working-Doc seinen Wert als historische Triangle-Review-Spur behält und keine Promotion-Disziplin den Aufwand wert ist), `BL-051_IST_Analysis.md` v1.4 (→ `BL-051_IST_Analysis_v1.4.md`), `BL-051_AP-1_Security_Delta.md` (Operator-Pre-fill-Output aus AP-1), `Governance_Smoke_Protocol.md` v1.1 (BL-051-spezifische Smoke-Liste; AP-13 wurde durch begleitende Smokes während AP-1…AP-12 abgegolten, kein separater Live-Smoke ausgeführt). **Documentation-Hierarchy bereinigt:** Pflicht-Reads reduziert auf die drei post-BL-051-Anker (`Governance_Process.md` v2.0, `Target_Architecture.md` v1.3, `Coding_Invariants.md` v1.0); Charter / Working-Concept / IST-Analysis komplett aus der Liste entfernt. **BacklogMaster Updates:** BL-051 als DONE markiert; BL-053 (Documentation Refresh Sweep) Status von `deferred` auf `READY` (auto-getriggert durch BL-051-Closure); Strategic Sequence Head verschoben — BL-051 raus aus Position #2, neuer Head ist Database Resilience Sequence (BL-055 → BL-054 → BL-056) gefolgt von BL-050 + BL-052 gekoppelt; Catch-Up-Cohort (BL-05V/W/X/Y/Z plus BL-057/058/059 plus BL-061/062/063 plus BL-053) als Sequence #3 definiert. **Concept-Drift gegen v0.8.14 §AP-14 (zwei Befunde, im Closure dokumentiert nicht zurück-gepatched):** **D-1** Concept sagte "Catch-Up-Items werden in AP-14 in BacklogMaster angelegt" (BL-05W/X/Y/Z). IST: alle vier sind bereits seit 2026-05-01 / 2026-05-02 im Backlog (Z. 631/656/680/703 plus Index-Tabelle Z. 170–173); zusätzlich BL-05V (2026-05-02) sowie BL-057/058/059 (2026-05-03/04/05) als organisch während BL-051 entstandene Catch-Up-Items. AP-14 legt also keine neuen BLs an, sondern markiert nur BL-051 DONE und BL-053 als auto-getriggert. **D-2** Concept sagte "Persist Concept v1.0: `workspace/BL-051_Concept.md`". Operator-Entscheidung 2026-05-08: keine v1.0-Persistierung, Concept wandert nach `Finished/` mit Original-Dateiname — Begründung: Promotion-Disziplin auf separate File-Identität bringt im Solo-Operator-Kontext keinen Mehrwert; Working-Concept-Historie ist als Triangle-Review-Spur nützlicher als ein toter v1.0-Snapshot. **Cleanup-Note:** `BL-051_Pre_Concept_Analysis.md` lag schon vor AP-14 in `Finished/` (verschoben während Phase 0; Concept-Wortlaut "delete" war ungenau). **Tag `v1.55.0`** nach Closure-Commit. **Merge** `feature/bl-051-governance-workspace-runtime` → `master` mit `--no-ff`. **Verdict:** BL-051 (XL-Backlog-Item, 14 APs, AP-1 bis AP-14, gestartet 2026-05-01 mit Concept v0.8 Persist-Schritt, 8 Tage Implementation, 7 Schema-Migrationen über zwei DBs, ~3 Dutzend Code-Files refactored, ~50 Tests retired, drei UI-Panels per-Client restrukturiert, Process-Doc v2.0 als IST-Snapshot ergebnis) abgeschlossen. **Strategic Sequence nächster Head:** BL-055 (Registry Seed / Reconstructability) als #1, dann BL-054 (Database Resilience SPIKE), dann BL-056 (Schema Change Generator).

**Last Completed:** **BL-051 AP-12** 2026-05-08 (Branch `feature/bl-051-governance-workspace-runtime`). Promote Governance Process to v2.0. Phase 3 von BL-051 startet. **Process-Doc-Persistierung:** `workspace/Governance_Process.md` v2.0 neu geschrieben (38 KB, ca. 480 Zeilen) als IST-Snapshot nach BL-051 Phase 2; supersedes `workspace/Finished/BL-046_Governance_Process_v1.0.md` (das alte Dokument bleibt als Historie in `Finished/`, kein `git mv` — Operator-Entscheidung 2026-05-08, weil Inhalt und Struktur substantiell anders sind als v1.0). Dokument-Charakter: deskriptiv (kein Plan, kein Soll; das lebt in `Target_Architecture.md` und BL-Concepts), kein Triangle-Review im Rahmen von BL-051 — v3.0-Analyse mit Triangle vorgesehen, wenn BL-036 / BL-050 / BL-052 / BL-060 substantiellen Fortschritt gemacht haben. **Vorgehen:** Survey-getrieben. Erster Draft scheiterte an erfundenen Schemata; per Live-DB-Survey (governance.db + registry.db) und Code-Survey (DTOs, AccessDecision, Endpoints, ConfirmationHub) eine zweite Fassung gebaut, die ausschließlich aus verifiziertem IST-Stand schreibt. **Inhalt:** §1 Leitprinzipien (gemäss Target Architecture als Bewertungsmaßstab), §2 Module & Player mit Live-Mermaid-Topologie und Player-Rollen-Tabelle, §3 Entitäten (`clients` 19 Spalten + Live-Slot-Inventar aller 7 Slots; `runtime_instances` 55 Spalten gruppiert + Live-Verteilung 16 Rows; AccessDecision 13 Felder), §4 UI-Stable Wire Contracts (S1: 4 DTOs, S2: 4 DTOs, M²: hand-built dict ohne DTO-Layer), §5 Endpoint-Inventar (S1: 25 endpoints, S2: 17, M²: 4), §6 Workflows als Mermaid-Sequenzen (Runtime Start, Chat, Read Session, Write Operation, Workspace-Root-Change), §7 SSoT-Inventar pro Attribut, §8 Encapsulation Boundary Map mit IST-Stand, §9 Five Prohibitions Compliance Audit, **§10 Schwachstellen-Inventar mit 17 Befunden** gegliedert nach Achse C/M/K/R, §11 Folge-Arbeiten (11.1 bereits geplante BLs mit Cross-Reference zu Schwachstellen, 11.2 neue BLs aus AP-12-Code-Survey, 11.3 akzeptierte Schulden mit Auflösungsbedingung). **Befund-Mapping:** 12 von 17 Schwachstellen werden durch bereits geplante BLs adressiert (BL-036 absorbiert S-7/S-8/S-9/S-14, BL-050 → S-5, BL-052 → S-6, BL-053 → S-4/S-12/S-13, BL-057 → S-3, BL-058 → S-11 partiell, BL-05X → S-2, BL-05Y → S-1 nur Pre-commit-Check, BL-060 → S-17). 3 Befunde wirklich neu: **BL-061** M² UI-DTO Layer (S-1, S-Größe), **BL-062** Identity & Trust Model (S-10 + S-11 jenseits BL-058, M-Größe, Triangle-Pflicht), **BL-063** Correlation ID Discipline (S-15, M-Größe). 1 akzeptierte Schuld: S-16 (zwei Status-State-Maschinen koexistieren, Auflösung mit BL-036 oder UI-Cleanup). **Reference-Sweep:** master.md §Document-Hierarchy aktualisiert (Pflicht-Read 3 zeigt jetzt auf `workspace/Governance_Process.md`); BacklogMaster.md Pflicht-Read-Liste analog; BL-051-Concept Z.894 (`git mv`-Mechanik retired) und Z.1142 (Process-Spec-Pfad-Update); BL-046_Charter.md Treffer bewusst nicht geändert (historisch korrekter Verweis auf v1.0 als BL-046-Closure-Artefakt; Charter wandert in AP-14 nach `Finished/`). **BacklogMaster.md erweitert:** drei neue Einträge BL-061/062/063 nach BL-060 eingefügt; Kopf-Notiz im Backlog-Block dokumentiert die Erweiterung. **Lehre Survey-First:** Erster Draft baute auf Hands-on-Verlust-Annahme — mehrere Schemata erfunden (PK `slot_id` statt `client_id`, drei Authz-Achsen statt vier, single-active statt multi-active im DTO, falsche AccessDecision-Felderzahl). Survey-getriebene zweite Fassung war nötig. Für Folge-Process-Docs gilt: **erst DB-Schema und Code-Survey, dann schreiben.** Tag `bl051-pre-AP-13` nach Doku-Commit.

**Last Completed:** **BL-051 AP-11d** 2026-05-08 (Branch `feature/bl-051-governance-workspace-runtime`). Retire global workspace operative axis. Phase 2 von BL-051 damit abgeschlossen. **Endpoint-Schicht:** `Gepetto/M2/boundary/http_endpoints_ops_workspace.py` komplett gelöscht (`GET /ops/workspace/current` + `POST /ops/workspace/set`); Router-Import + zwei `include_router`-Aufrufe in `Gepetto/EC/file_service/adapters/http_adapter.py` entfernt. **Code-Schicht (`access_service.py`):** Vier tote Methoden entfernt: `apply_workspace_root_change()` (114 Z.), `_update_workspace_root_in_config()` (20 Z.), `_is_within_workspace()` (76 Z.), `get_workspace_root()` (3 Z.). Plus zwei Doku-Refresh-Edits in `_is_within_client_root`-Docstring und `check_access` Step 0b-Kommentar (legacy-`_is_within_workspace`-Verweise raus). **Test-Schicht:** `test_workspace_management.py` (5 Tests, 4 aktiv + 1 in AP-11a skipped) und `test_root_enforcement.py` (14 Tests, alle gegen retiren `_is_within_workspace`-Helper) komplett gelöscht. `TestOpsWorkspaceAuthz`-Klasse + 1 Cross-Router-Assert in `test_ops_authz.py` retired; Modul-Docstring-Routing-Inventar aktualisiert. **Doku-Schicht:** `http_common.py` Doku-Kommentar zur `extract_and_validate_ops_client`-Layer-3-Auflistung um `/ops/workspace/*` bereinigt. **service.yaml-Header-Kommentare** in `service.yaml.example` + `service.yaml.template` umformuliert: `workspace.root` ist jetzt Bootstrap-Anker für I/O-Komponenten (FileOperations, WriteExecutor, ConfirmationHub) — operative Workspace-Boundary ist per-Client (`governance.db.clients.workspace_root`); BL-060 löst den Bootstrap-Anker via PathResolver ab. Field selbst bleibt erhalten. **Bootstrap-Anker bleibt:** `self.workspace_root` als Service-Attribut, `service.yaml workspace.root`, `GEPETTO_WORKSPACE_ROOT` ENV — alle drei als interner Service-Boot-Anker. Vollständige Auflösung in BL-060 (PathResolver — I/O-Komponenten Workspace-stateless), neu angelegt im BacklogMaster v0.42.0 mit Sequence-Position #3 (primärer Folge-AP nach BL-051-Closure). **Concept-Drift gegen v0.8.14 §AP-11d (drei Befunde, im Closure dokumentiert nicht zurück-gepatched gemäss Operator-Regel):** **D-1** `test_root_enforcement.py` (14 Tests) im Concept nicht erwähnt — testete `_is_within_workspace`-Helper als globale Boundary, mechanische Folge des Methoden-Retires. **D-2** Concept sagte "Router-Registration in `M2/service.py`" — real `EC/file_service/adapters/http_adapter.py` (3 Stellen: Import + zwei `include_router`-Aufrufe). **D-3** `test_ops_authz.py` (TestOpsWorkspaceAuthz-Klasse + 1 Cross-Router-Assert) und `http_common.py` (Doku-Kommentar) im Concept nicht erwähnt; entdeckt durch Pytest-Failure nach Paket 1, sauber als Drift retired. **Pytest 1604 passed** (1623 → 1604: -5 test_workspace_management, -14 test_root_enforcement, -1 TestOpsWorkspaceAuthz; +1 vorher skipped Test in test_workspace_management mit-retired). Sanity-Probe: `Start_Gepetto_Workbench.ps1` durchgelaufen, alle fünf Services (8100/8000/8200/8300/8080) aktiv. Kein Live-Smoke (gebündelt für AP-13). **Implementation in 3 Paketen** (Operator-Entscheidung 2026-05-08 für Context-Window-Sicherheit): Paket 1 = Endpoint-Router weg + Tests retiren + test_ops_authz-Anpassungen + http_common-Doku; Paket 2 = tote Methoden in access_service.py weg; Paket 3 = service.yaml-Header-Kommentare. **Lehre PowerShell:** `Select-String -Recurse` existiert nicht; korrekt ist `Get-ChildItem -Recurse -Include *.py | Select-String`. **Lehre Drift-Disziplin:** Pytest-Failure nach Paket 1 (TestOpsWorkspaceAuthz) hat D-3 sichtbar gemacht — vor Code-Phasen lohnt globaler Caller-Sweep nicht nur auf Methoden-Namen, auch auf URL-Pfade (`/ops/workspace/`). Tag `bl051-pre-AP-12` nach Code-Commit.

**Last Completed:** **BL-051 AP-11c** 2026-05-06 (Branch `feature/bl-051-governance-workspace-runtime`). Drop `policy_role`-Achse komplett aus dem System: DB-Schema, Dataclass, Tooling-Setter, CLI-Subcommand, EC-Adapter-Branches, Tests. Cleanup orphan Ollama rows aus `runtime_instances`. Commit `197ce6a`: 27 files changed, 112 insertions / 633 deletions. **SQL-Schicht (3 Files):** Neue Migration `Gepetto/MK/governance/migrations/004_bl051_drop_policy_role.sql` (`ALTER TABLE clients DROP COLUMN policy_role` — SQLite 3.50.4 unterstützt nativ, kein Table-Rebuild). Neue Migration `Gepetto/EC/registry/migrations/008_bl051_cleanup_ollama_rows.sql` (`DELETE FROM runtime_instances WHERE runtime = 'ollama'`). Seed `001_all_slots.sql`: policy_role-Spalte aus INSERT-Liste + 7 Werte aus VALUES-Tupeln raus. **Concept-Drift-Korrektur Migration-Numerierung:** Concept v0.8.13 sagte `006_bl051_drop_policy_role.sql`, real waren in `Gepetto/MK/governance/migrations/` nur 001/002/003 belegt → nächste freie ist 004 (verwendet). Registry bleibt 008 wie im Concept. **Production-Code (7 Files):** `models.py` (Client.policy_role Field weg), `store.py` (SELECT-Mapping weg), `tooling.py` (`POLICY_ROLES` frozenset + `set_policy_role()`-Methode + YAML-Validierungs-Block raus), `testing.py` (`Activation.policy_role` Field + Setter-Aufruf weg), `cli.py` (Handler `cmd_client_set_policy_role` + Argparse-Subparser `client set-policy-role` + Dispatch-Branch + List/Show-Display weg), `access_service.py` (`unclassified_slot`-Branch aus `check_access` Step 0a entfernt; Docstring + `__main__` CLI-Print bereinigt — Sicherheits-Verifikation §3.1 des AP-11c-Handoffs: keine Lücke, weil `workspace_root NULL`-Check + `governance/auto_approve`-Defaults die Schutz-Schichten für unklassifizierte Slots vollständig abdecken), `http_endpoints_ops_clients.py` (`ClientResponseDTO`-Klasse komplett gelöscht — BL-046-Vintage, seit AP-6 von `GovernanceClientDTO` superseded; Drift-Korrektur: Endpoint-Docstring `[ClientResponseDTO, ...]` → `[GovernanceClientDTO, ...]` weil `_client_to_dto` ohnehin GovernanceClientDTO zurückgibt). **Test-Schicht (17 Files):** Konstruktor-Args `policy_role=` aus 11 Test-Files entfernt; 9 Tests retired (CLI-Subcommand-Tests, store-Tests für seeded admin und null-policy_role, Migration-002-Tests in persistence_integration, komplette TestPolicyRoleSource-Klasse in test_yaml_migration.py, test_unclassified_slot_denies_with_reason, TestSetPolicyRole-Klasse mit 8 Tests, test_preserves_policy_role); `POLICY_ROLES`-Import in test_tooling.py auf `_AUTHZ_FLAGS` umgestellt; Schema-Drift-Sicherungen in expected-column-Sets aktualisiert; `test_dry_run_external_1_shows_7_columns` Assert von 8 auf 7 column(s) korrigiert; Pin-Test-Strings in test_workspace_root_per_client.py Z.929 + test_ops_authz.py Z.219 BLEIBEN als Schema-Drift-Sicherung (Negativ-Asserts `"policy_role" not in ...`). **Bewusst belassene policy_role-Mentions (4 Treffer in Tests):** 2× Negativ-Asserts (Schema-Drift-Sicherung), 2× Doku-Kommentare in test_workspace_root_per_client.py — kosmetischer BL-053-Carry-Over. **Live-DB-Migration angewandt 2026-05-06:** `python -m Gepetto.persistence migrate up --db governance` → applied 004; `--db registry` → applied 008. Preflight (`python -m Gepetto.persistence status`) anschliessend grün, Service-Start `Start_Gepetto_Workbench.ps1` durchgelaufen. **Pytest 1623 passed / 1 skipped** (test_workspace_management `test_component_roots_updated_after_workspace_change` weiterhin geskipped wegen AP-11d-Defer). Concept-Patch v0.8.14 explizit nicht geschrieben (Operator-Entscheidung 2026-05-06: Concept-Patches nur für zukünftige APs). **Pre-Migration-Backup:** `Z_Archiv\BL-051_AP-11c_pre_migration_backup\20260506-162741\` (governance.db + registry.db + WAL/SHM) bleibt erhalten. Tag `bl051-pre-AP-11d` nach Code-Commit. Kein Live-Smoke (Operator-Entscheidung 2026-05-06: gebündelt am Ende von AP-11d). **Lehre Migration-Numerierung:** Concept-Wortlaut zu Migration-Slots immer gegen `ls migrations/` verifizieren bevor neue Migration angelegt wird. **Lehre Edit-Pattern:** beim Block-Löschen mit `fs-local:edit_file` muss `oldText` exakt den zu löschenden Block enthalten — nicht den nachfolgenden Code als Anker missbrauchen, sonst entsteht ein Doppel-Block (passierte einmal in Schicht D `unclassified_slot`-Branch, sauber zurückgerollt).

**Last Completed:** **BL-051 AP-11b** 2026-05-06 (Branch `feature/bl-051-governance-workspace-runtime`). DELETE PolicyEngine + zones.yaml + policy tests. Reine Aufräum-Operation ohne Verhaltens-Impact. **Drei Files gelöscht:** `Gepetto/M2/policy/policy_engine.py` (9164 B), `Gepetto/M2/policy/tests/test_policy_engine.py` (16925 B), `Gepetto/MK/policies/zones.yaml` (6568 B). Commit `55d9ba8`: 3 files changed, 921 deletions. **Drift-Korrekturen gegenüber Concept v0.8.13 §AP-11b:** (D-1) `Gepetto/M2/policy/`-Verzeichnis BLEIBT — enthält weiter aktive `governance_bundle.py` + `worker_policy.py`. (D-5 neu in AP-11b entdeckt) Concept §AP-11b Schritt "Edit `test_workspace_management.py`: PolicyEngine-Asserts raus" entfällt vollständig — alle 4 `policy_engine`-Treffer in der Datei (Z.256, 266, 287, 288) liegen ausschliesslich innerhalb des in AP-11a `@pytest.mark.skip`'ten Tests `test_component_roots_updated_after_workspace_change`, dessen Retire AP-11d-Scope ist (D-2). Concept-Patch v0.8.14 explizit nicht geschrieben — Operator-Entscheidung 2026-05-06: Concept-Patches nur für zukünftige APs (Plan-Korrekturen), abgeschlossene APs werden via Commit + master.md-Eintrag + Handoff-Forward dokumentiert. Drift-Befunde wandern in den AP-11c-Handoff. **Pytest 1663 passed / 1 skipped** (1708 → 1663: -45 retired Tests aus `test_policy_engine.py`). **Pre-retire grep-Sweep clean:** `PolicyEngine`-Identifier nur noch in (a) AP-11a-Doku-Kommentaren in `access_service.py` Z.19/96/332/1100/1105/1167 (Architektur-Topographie + Sicherheits-Invarianten, BL-053 strippt nach BL-051-Closure), (b) Doku-Kommentaren in `test_client_settings.py` Z.252 + `test_http_adapter.py` Z.451 (retired-Tests-Erklärung), (c) `M2/service.py` Z.63 + `MK/governance/models.py` Z.17 (bekannte Doku-Drift D-4, BL-053). `policy_engine`-Identifier nur noch in skipped Test (AP-11d) + `test_stagnation.py` Z.179 (opaker Pfad-String in Test-Fixture, Pytest grün). `zones.yaml`-Treffer nur noch in Test-Fixtures `conftest.py`/`test_client_settings.py`/`test_http_adapter.py`, die zones.yaml in tmp-Verzeichnissen schreiben — produktiver AccessService ignoriert sie. **Bonus-Befunde für BL-053 (nicht im AP-11b-Scope, im AP-11c-Handoff §Carry-Over festgehalten):** (i) Epoptis FC-Assessment-Prompts (`preflight.py` Z.137, `assessments/fc.py` Z.96/109/110) suchen semantisch nach "PolicyEngine" — Suchbegriff obsolet; (ii) `test_stagnation.py` Z.179 referenziert gelöschten Pfad als opaken String; (iii) zones.yaml-Test-Fixtures bauen Strukturen, die der produktive Code nicht mehr lädt. Tag `bl051-pre-AP-11c` nach Code-Commit. Kein Live-Smoke (Operator-Entscheidung 2026-05-06: gebündelt am Ende von AP-11d).

**Last Completed:** **BL-051 AP-11a** 2026-05-06 (Branch `feature/bl-051-governance-workspace-runtime`). Retire PolicyEngine Code Path in AccessService. **Code-Path-Retire (`Gepetto/EC/file_service/access_service.py`):** PolicyEngine-Import + Konstruktion in `__init__` + Re-Konstruktion in `reload_config` entfernt; `zones.yaml`-Loading entfernt; `check_access` Step 3 (`policy_engine.evaluate()`-Call + `policy_deny`-Branch) entfernt; `__main__` CLI-Test-Block bereinigt (Zone-Print + PolicyEngine-Print weg); Header-Doku komplett refresh (Calls-Liste, Module-Doku, Decision-Flow). **`unclassified_slot`-Branch BLEIBT** als Pre-AP-11c-Schutz mit refresh-Kommentar; entfällt mechanisch in AP-11c wenn `policy_role`-Spalte gedroppt wird. **NEU: `VALID_ACTIONS`-Modul-Konstante** (`frozenset` mit 11 Action-Verben: read, read_preview, read_tail, read_range, list, tree, search_content, write, append, edit, delete) + Whitelist-Check als Step 0 in `check_access` (Defense-in-Depth fence vor Client-Lookup, ersetzt PolicyEngine-`_ACTION_MAP` mit `reason="unknown_action"`). **`Gepetto/EC/file_service/adapters/http_adapter.py`:** unbenutzten PolicyEngine-Import entfernt. **`Gepetto/EC/file_service/tests/test_http_adapter.py`:** zones.yaml-Fixture-Block entfernt; `policies_dir` bleibt als Konstruktor-Argument für Backward-Compatibility. **Test-Cleanup:** `TestZoneDenyOverridesAuto`-Klasse (3 Tests) in `test_client_settings.py` retired; `test_delete_zone_deny` in `test_mcp_delete.py` retired; `test_edit_zone_deny` in `test_mcp_edit.py` retired; `TestMCPZoneDeny`-Klasse (2 Tests) in `test_mcp_governance.py` retired; `test_write_denied_zone_returns_denied` in `test_granular_actions.py` retired; `test_unknown_action_denied` in `test_granular_actions.py` BLEIBT mit aktualisiertem Doc-String (testet jetzt VALID_ACTIONS-Whitelist). **`test_component_roots_updated_after_workspace_change` in `test_workspace_management.py` mit `@pytest.mark.skip` markiert** (deferred zu AP-11d zusammen mit globaler `apply_workspace_root_change`-Methode). **Edit-Site 5 deferred zu AP-11d:** während AP-11a-Implementation entdeckt, dass globale `apply_workspace_root_change` + `_update_workspace_root_in_config` einen produktiven HTTP-Konsumenten haben (`Gepetto/M2/boundary/http_endpoints_ops_workspace.py` mit `POST /ops/workspace/set` + `GET /ops/workspace/current`) plus 7 Tests in `test_workspace_management.py`. Concept-Wortlaut von AP-11a war hier verfrüht; gehört zu AP-11d (Code-Kommentar in `test_workspace_management.py:301` dokumentiert das so). **Concept-Drift-Inventar (für AP-11b/d-Bauphasen) im AP-11b-Handoff dokumentiert:** D-1 (AP-11b Wortlaut "DELETE `Gepetto/M2/policy/`-Verzeichnis" falsch — enthält aktive `governance_bundle.py` + `worker_policy.py`), D-2 (Edit-Site 5 deferred zu AP-11d), D-3 (`unclassified_slot`-Branch bleibt bis AP-11c statt sofort raus), D-4 (Pre-retire-grep-Sweep-Erwartung zu eng). **Pytest 1708 passed / 1 skipped** (1717 → 1708: -8 retired Cluster-A-Tests + 1 skipped Cluster-C-Test). **Pre-retire grep-Sweep clean:** nur 1 Doku-Treffer in `Gepetto/M2/service.py` Z.63 (Modul-Header-Kommentar, fällt bei BL-053 Doku-Refresh). 9 Files modified (2 Code, 7 Test). Concept v0.8.13 unverändert (kein Patch nötig — AP-11a-Bauplan war zur Implementation passend; Drift-Patches für Concept v0.8.14 deferred zu AP-11b). Tag `bl051-pre-AP-11b` nach Code-Commit.

**Last Completed:** **BL-051 AP-10.5d** 2026-05-06 (Branch `feature/bl-051-governance-workspace-runtime`). Closure des AP-10.5-Tab-für-Tab-Cycles. **Cross-Tab-Smoke 2026-05-06** alle drei Tabs (Chat / Governance / RuntimeLaunch) gemeinsam live verifiziert: Chat-Initialzustand OFF/⚪/disabled-Input, RuntimeLauncher-Profile-Wechsel reflektiert in Chat (READY/🟢/editable mit Modellname in Status-Text), Runtime-Stop reflektiert zurück in Chat, Worker-Bee-E2E mit Qwen3-14B-NVFP4, Governance-Workspace-Root-Wechsel wirkt in Chat-MCP-Operationen, Slot-Filter-Konsistenz (Governance: internal+external, RuntimeLauncher: nur internal, Chat: bind an internal_2), LocalStorage-Persistenz pro Slot (`gepetto.rtl.${slot}.*`-Keys halten über Hard-Refresh). Keine Cross-Tab-Inkonsistenzen. **Carry-Over-Inventur:** F3 (MCP-Adapter Sicherheits-Architektur) als eigenes BL nach BL-051-Closure mit Triangle-Review-Pflicht; F10 (ConfirmationHub Reason-String generisch für Auto-Reject-on-Root-Change) als BL-Item low priority; F8 (Doppel-Reject-Inzident TC1.1) bleibt nicht-reproduzierbare Smoke-Note ohne BL. **Catch-Up-Items aus AP-10.5c:** (a) `toSlotPrefix()`-Helper-Duplikation in ChatPanel + RuntimeLaunchPanel → BL-053; (b) `runtime-launch-overrides.js` Header-Kommentar AP-8-Zustand → BL-053; (c) σ-Seeding pauschale Defaults → BL-050 Profile Generator profilspezifische UI-Bound-Werte; (d) Diagnose-Snippet-Pattern (Network-Trace + DTO/Backend-`last_error`-Lese) → BL-053; (e) DB-Backup `Z_Archiv\BL-051_AP-10.5c_sigma_seeding_backup\` bleibt erhalten gemäss R10. **Verdict:** AP-10.5 als Tab-für-Tab vertical slicing erfolgreich abgeschlossen (10.5a Chat / 10.5b Governance / 10.5c RuntimeLaunch / 10.5d Closure). Frontend ist jetzt vollständig per-Client strukturiert; n=1-Annahmen (`heavyClient.getStatus()`-global, `RUNTIME_OPTIONS`-Modul-Konstante, `break`-nach-erstem-Slot im Polling-Pfad) sind dokumentiert und fallen mit BL-036 (Multi-device setup, Backend-Per-Client-Architektur). Pytest 1717 grün (UI-only Cycle, kein Code-Test-Delta). Concept v0.8.13. Tag `bl051-pre-AP-11a` nach Closure-Commit.

**Last Completed:** **BL-051 AP-10.5c** 2026-05-06 (Branch `feature/bl-051-governance-workspace-runtime`). Frontend Per-Client-Restructure des Runtime-Launch-Panels in einem Operator-Schnitt durchgezogen (P7-2 State + P7-3 Render + P7-4 Public-API + P7-5 Hardcoding-Auflösung + DOM-Selektoren, kein Übergangscode). Drei Dateien rewritten: `runtime-launch-panel.js` (~900 LOC), `runtime-launch-renderer.js` (~530 LOC), `runtime-launch-overrides.js` (~360 LOC). Plus zwei chirurgische Edits in `chat-view.js` und `chat-view-renderer.js` (Slot-Argument an `getActiveModelId`-Aufruf-Stellen). **Strukturell:** Top-Level ist jetzt eine Akkordeon-Section pro Client-Slot (`<details class="runtime-card-details">`-Element) statt drei Top-Level-Cards pro Runtime-Typ. Innerhalb jedes Akkordeons wählt der Operator zuerst die Runtime (`<select id="runtime-select-${slot}">`), dann das Profile, dann die Parameter. Buttons (Start/Stop) liegen außerhalb des `<details>` als Geschwister, damit sie beim Einklappen sichtbar bleiben. Single-Active-pro-Slot UI-Regel auf Slot-Ebene statt global. **State-Schema:** Alle Buckets (`selectedProfiles`, `selectedRuntime`, `runtimeStates`, `overrideState`, `_previousStates`, `_errorRefreshRetries`, `_ollamaModelsLoaded`, `lastSavedReadyProfile`, `pendingRuntime`) bekommen `[slot]`-Schicht außen. Lazy-Init via `_ensureSlotState()` nach `_loadClientSlots()`. LocalStorage-Keys aller `gepetto.rtl.*`-Familien um `${slot}.`-Segment erweitert; alte Keys verfallen bewusst (kein Migrations-Pfad). Neuer Bucket `selectedRuntime[slot]` mit Persistenz `gepetto.rtl.${slot}.runtime` (Operator-Entscheidung Q2). **Public-API-Vertrag:** `getActiveRuntime(slotId)`/`getActiveModelId(slotId)`/`isReady(slotId)` mit verpflichtendem Slot-Argument (Operator-Entscheidung Q3); ChatView-Konsumtion in 3 Stellen umgestellt auf `panel.slotId`-Argument. **DOM-Selektoren:** Alle Slot-präfixiert (`btn-start-${slot}-${rt}`, `profile-select-${slot}-${rt}`, `param-group-${slot}-${rt}`, `effective-launch-${slot}-${rt}`, `${slot}-${rt}-${paramId}`); composite Bindestrich-Keys für alle `boundXxxHandlers`-Maps. `runtime-card`-CSS-Klasse erhalten für CSS-Vererbung. **Slot-Filter (Operator-Korrektur während Smoke):** RuntimeLauncher filtert auf `is_bound && visible_in_ui && client_id.startsWith('internal_')` — externe Clients (Claude Desktop, ChatGPT) sind keine Runtime-Hosts, sondern Konsumenten. Governance Panel behält seinen Filter `is_bound && visible_in_ui` (extern-konfigurierbar). **Tech-Debt entdeckt und gefixt: `worker_context`-Vertragsbruch latent seit AP-8:** Spark-Agent-Resolver lehnt `worker_context` als Override ab — die Spec-YAMLs definieren `overridables: [kv_cache_budget, max_context, kv_cache_dtype]` (drei Keys), Frontend schickte aber vier. Solange der Slider nicht angefasst wurde, blieb State `null` und wurde von `getApiOverrides` weggefiltert; sobald aus LocalStorage restauriert, schlug jeder Start mit `UNSUPPORTED_OVERRIDE` fehl. **Fix:** Aufspaltung in zwei Konstanten-Listen: `CANONICAL_OVERRIDE_KEYS` (drei Keys, ohne `worker_context`) für `/heavy/load` und `/heavy/resolve-preview` Body, `PERSISTABLE_OVERRIDE_KEYS` (vier Keys, mit `worker_context`) für UI-State, LocalStorage und PUT `/api/profiles/{id}` Body. `worker_context_ui_value` ist eine DB-persistierte Profile-Property, kein Container-Start-Override; das Frontend respektiert diese Trennung jetzt. **UX-Korrektur:** `updateAccordionTitles()` Format reduziert auf `"I2 Spark · vLLM"` (statisch-grünes Emoji + Modellname-Doppelung entfernt) auf Operator-Wunsch. **Smoke 2026-05-06:** Live-Verifikation mit vllm-llama8b-fp4 + worker-capable Qwen3-14B-NVFP4 erfolgreich; Akkordeon einklappbar, Runtime-Wechsel rendert Body neu, Start/Stop funktional, ChatView-Coupling korrekt. **Catch-Up-Items:** (a) `toSlotPrefix()`-Helper-Duplikation in ChatPanel + RuntimeLaunchPanel (→ BL-053 oder eigenes kleines BL); (b) `runtime-launch-overrides.js` Header-Kommentar referenziert noch teilweise AP-8-Zustand statt AP-10.5c (→ BL-053). **Pytest unberührt** (UI-only WP). Concept v0.8.12. Tag `bl051-pre-AP-10.5d` nach Closure-Commit.

**Last Completed:** **BL-051 AP-10.5b** 2026-05-05 (Branch `feature/bl-051-governance-workspace-runtime`). Diagnostizierbarkeits-Block (F1 + F5 + F6 + F7) plus UI-Visibility-Filter G3 plus Mode-Mapping-Klarstellung F9 — alle aus Pre-AP-10.5b- und Pre-Closure-Smoke. **Backend (Pakete 1+2+3):** `AccessDecision` um sechs Diagnose-Felder erweitert (`client_id`, `resolved_path`, `client_workspace_root`, `requested_path_kind`, `approval_mode`, `approval_outcome`); `check_access` setzt sie an allen Returns; HTTP-Adapter (`decision_to_http` + `diagnostics_dict` in `http_common.py`) und MCP-Adapter (`_response_with_diagnostics` Helper, alle 11 Tool-Handler, `_poll_for_write_approval` mit Override-Argumenten für `executed`/`rejected`/Timeout) reichen sie symmetrisch durch. Architektur-Entscheidungen: **Option I** (AccessDecision = Single Source of Truth für mode/outcome, Adapter interpretieren keine Reason-Strings), **Option A** (HTTP gleichberechtigt zu MCP, keine Governance-Trennung intern/extern), **ChatGPT-Schärfung O6** (`session_request_recently_denied` → `workflow + denied`, NICHT `rejected`). **Eager Path Validation:** `apply_workspace_root_change_for_client` validiert vor Idempotenz-Check, wirft `WorkspaceRootValidationError` mit Reason-Codes (`workspace_root_not_found` / `_not_directory` / `_invalid`), Endpoint mappt zu HTTP-400 mit strukturiertem Body. **UI (Paket 4):** Custom `WorkspaceRootError`-Klasse in `access-client.js`; `governance-panel.js`-Modal rendert 400-Backend-`message` inline am Pfadfeld, Modal bleibt offen, Input-Änderung cleart Inline-Error, 500/Network bleibt Toast. **G3 Visibility-Filter (entdeckt im Pre-Closure-Smoke):** `GovernanceClientDTO` um `visible_in_ui: bool` erweitert (Feld war seit Migration 001 in DB-Schema und `Client`-Dataclass, nur DTO/Frontend-Lücke); Frontend-Filter `c.is_bound && c.visible_in_ui`; DB-UPDATE setzt `internal_0` (Gepetto UI System) und `external_2` (ChatGPT Platzhalter) auf 0 — Backend-Verhalten unverändert. **F9 Mapping-Klarstellung:** Live-Smoke ergab Read+Approve-via-Workflow liefert `session+approved` (nicht `workflow+approved`), weil `_poll_for_session` post-Approve `check_access` re-aufruft und der Re-Check die soeben erzeugte Session sieht. Mode = finaler check_access-Pfad zum allow, nicht Operator-Aktionsklasse. **F3 (MCP-Adapter Sicherheits-Architektur)** bleibt Carry-Over als BL-Item nach AP-10.5d, **F10 (ConfirmationHub-Reason-String generisch für Auto-Reject-on-Root-Change)** ebenfalls als BL-Item low-priority. **F8 (Doppel-Reject-Inzident TC1.1)** als nicht-reproduzierbare Smoke-Note dokumentiert, kein BL. **Live-Smoke vollständig:** TC1.1–1.9, TC2.1–2.7, TC3.1–3.2, TC4, F5.1–5.3 — alle vier Mode-Werte (`auto`/`session`/`workflow`/`none`) und drei Outcome-Werte (`approved`/`denied`/`rejected`) live verifiziert. **1717 Tests grün** (1715 → 1717: +2 G3-DTO-Tests, +1 Drift-Sicherung erweitert; vorherige Pakete: +6 mode/outcome, +4 Resolver-Diagnostics, +7 Eager-Validation, +1 HTTP-Diagnostics, +1 client_id-Symmetrie). Concept v0.8.9 dokumentiert K9 Diagnostizierbarkeits-Prinzip. Smoke-Protokoll v1.1 patched mit §0.4a Diagnostic-Fields, §0.4b UI-Visibility, F5-Sektion, F9-Hinweis bei TC1.5. Tag `bl051-pre-AP-10.5c` nach Closure-Commit.

**Last Completed:** **BL-051 AP-10.5a** 2026-05-04 (Branch `feature/bl-051-governance-workspace-runtime`). Sub 2.4 UI Chat-Panel slot-bound: Constructor mit `opts.slotId`-Parameter (Default `'internal_2'`), neue `static toSlotPrefix(slotId)` Helper-Methode mappt Slot-IDs auf kompakte Präfixe (`internal_2` → `I2`, `external_1` → `E1`). Tab-Titel-Format `"I2 Chat — Spark"` (Slot-Präfix + Display-Name aus `GovernanceClientDTO`). Fallback bei Backend-Fehler: `"I2 Chat — internal_2"` (Operator-Entscheidung Variante 2 + Variante 1: Slot-ID bleibt sichtbar für Routing-Disambiguation). Neue async-Methode `ChatPanel.loadDisplayName()` wird in `main.js` zwischen Instantiation und `registerPanel()` ge`await`et; main.js IIFE auf `async` umgestellt. `CHAT_VIEW_SLOT_ID`-Modul-Konstante in `chat-view.js` retired (von AP-9 angekündigt); ChatView liest `slotId` aus `panel.slotId`. Phasen P1/P2/P3/P4/P5/P6 alle in einem Schritt absolviert (P3+P4 leer mangels Backend-Lücken; P5 entfällt; P6 vom Operator als nicht erforderlich beurteilt). **Funktions-Smoke deferred bis nach AP-10.5c** (alle drei Tabs gemeinsam). **1676 Tests grün** (UI-only, Pytest unberührt). Tag `bl051-pre-AP-10.5b`.

**Last Completed:** **BL-051 AP-10** 2026-05-04 (Branch `feature/bl-051-governance-workspace-runtime`). Sub 2.4 UI Schritt: Governance-Panel auf typisierte `GovernanceClientDTO` migriert. **G1 erledigt:** `display_name` und `client_type` aus DTO statt hardcoded `getClientType()`-Map; Map war seit BL-046 Slice 1 stillschweigend tot (alle Slot-IDs `internal_*`/`external_*` gaben `'unknown'`). **G2 erledigt:** `clients.filter(c => c.is_bound)` als Render-Filter; ungebundene Slots werden nicht mehr gerendert. **G5 erledigt:** Per-Client-Workspace-Root-Editor als 5. Tabellenspalte mit `Change…`-Button. Neuer Modal `showWorkspaceRootChangeModal()` mit on-blur/on-Enter Live-Preview gegen `POST /ops/clients/{slot_id}/workspace_root/preview`; Apply-Button disabled bis Preview-Banner gerendert (wahrt Concept-Wortlaut "vor Commit"). Banner zeigt vier Felder aus `WorkspaceRootChangePreviewDTO`: betroffene Session-IDs, Pending-Session-Request-Invalidierung, Pending-Write-Request-Reject-IDs, No-Op-Hinweis bei matchender Root. Apply triggert `PUT /ops/clients/{slot_id}/workspace_root` plus Refresh aller drei Sections. **Section 4 (globaler Workspace-Root-Editor) komplett retired:** HTML-Block, `handleSetRoot()`, `boundSetRoot`-Plumbing und `getWorkspaceCurrent()`-Aufruf in `renderContent()` gelöscht. `accessClient.setWorkspaceRoot()` und `accessClient.getWorkspaceCurrent()` bleiben im access-client (kein UI-Caller mehr; Concept sagt nichts zu Backend-Endpoint-Retire — Catch-Up nach BL-051 möglich). **`access-client.js` erweitert:** `previewClientWorkspaceRoot(slotId, body)` und `updateClientWorkspaceRoot(slotId, body)`. **`getClientType()`-Map gelöscht** (Concept-Cleanup). **Smoke deferred bis nach AP-10.5** — Profile-Dropdown rendert datenseitig leer (Migration-007-Spalten ohne Backfill, AP-10.5 absorbiert Backfill); kombinierter Smoke für AP-8/AP-9/AP-10/AP-10.5 erstmals nach AP-10.5 möglich. **1676 Tests grün** (UI-only WP, Pytest unberührt). Tag `bl051-pre-AP-10.5` nach Closure-Commit.

**Strategic Sequence (post BL-046 v1, beschlossen 2026-04-29):**

**AP-9-Befund — m2-client retire-list refinement (Concept v0.8.7, Operator-Entscheidung 2026-05-04 Option α):** Concept v0.8.6 §AP-9 Cleanup-Liste enthielt einen Wortlaut-Fehler: `m2-client.js` als Datei löschen plus zugehöriger `<script>`-Import-Tag in index.html. Live-Code-Analyse (drei Reads: `m2-client.js`, M2-`/execute`-Backend in `Gepetto/M2/service.py`, AD-3.2-Suche in workspace) ergab: `M2Client.execute()` ist der zementierte Send-Pfad gemäss AD-3.2 (*"All conversation execution requests flow through M² via a unified `/execute` endpoint"*, multi-device-roadmap-rationale aus WP 3.1 v0.6). M2 ist nicht passive Pass-Through, sondern strukturelle Routing-Schicht (Runtime-Discrimination, DB-Lookup, S5-Online-Check, Routing-Decision gegen MK-Worker-Policy, Governance-Bundle-Komposition, LLM-Endpoint-Resolution, Response-Normalisierung). **Operator-Entscheidung Option α (Concept-Korrektur):** `m2-client.js` Datei und Import bleiben. Tote Helfer (`getProfiles()`, `getHealth()`) wurden entfernt; Header und JSDoc aktualisiert (Profile-Discovery ist jetzt RuntimeClient-Verantwortung). Concept v0.8.7-Patch dokumentiert Korrektur. **Option β (vollständige Send-Pfad-Migration weg von M2) ausdrücklich kein BL-051-Scope** — das wäre eine AD-3.2-Revision und eigenes BL nach AP-10.5; AP-10.5-Per-Client-Restructure könnte das Argument frisch entstehen lassen, falls per-Client-Routing-Kompetenz im Frontend ohnehin entsteht und M² dadurch nur noch verzögernd wirkt.

**Bekannte Datenlücke ERLEDIGT durch AP-10.5c P7-1 σ-Seeding 2026-05-06:** Profile-Dropdown war leer, weil Bestandsdaten in `runtime_instances` die UI-Bound-Spalten nicht gefüllt hatten (Migration 007 hatte sie als nullable hinzugefügt ohne Backfill). σ-Pivot 2026-05-06: pragmatisches SQL-Seeding statt ursprünglich geplantem ~500-LOC-Backfill-Apparat. Drei Python/sqlite3-Skripte gegen `Gepetto/EC/registry/data/registry.db`, idempotent via `WHERE col IS NULL`, non-destructive: (1) 6 UI-Bound-Spalten pauschal aus `runtime_specs.v0.json`-Defaults; (2) `kv_cache_dtype_allowed=["auto"]` plus `kv_cache_dtype_ui_value="auto"` für 6 TRT-Rows mit NULL-Allowed (sachgerecht: TRT akzeptiert nur `auto`); (3) `worker_context_limit = context_ui_max` für 11 Rows mit NULL-Cap. Vor Seeding: `GET /api/profiles` lieferte `[]`. Nach Seeding: 16 Profile (10 vLLM + 6 TRT, Ollama by-design ausgeschlossen), Smoke 2026-05-06 verifiziert. DB-Backup vor Run, Skripte nach Verifikation gelöscht (Snapshot in AP-10.5c-Handoff dokumentiert). Tech-Debt für BL-050 Profile Generator: profilspezifische Werte statt Pauschal-Defaults, echte `kv_cache_dtype_allowed`-Listen aus Assessment Center, echte `worker_context_limit`-Werte aus `worker_governance.yaml`-Nachfolger. Operator korrigiert Einzelwerte heute über UI (`PUT /api/profiles/{id}`). Concept-Patch v0.8.11 dokumentiert σ-Pivot.

**Strategic Sequence (Re-Sequenced 2026-05-08, post BL-051 closure):**

Optimiert auf schnelle Backlog-Reduktion: kleinste/mechanischste Items zuerst, strategische Architektur-Items danach. Operative Cohort liefert ~6 BL-Closures in geschätzt 6–8 Sessions ohne Triangle-Review und ohne Concept-Pass.

*Phase A — Operative Cohort (Quick-Win, kleinste zuerst):*

| # | BL | Effort | Charakter |
|---|----|--------|-----------|
| A1 | BL-05Y | M+ | UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook (absorbs BL-057) |
| A2 | BL-05W | S | Legacy Profile-Binding Retire (Operator-Entscheidung vorab) |
| A3 | BL-05Z | S/M | fc_parser Backfill (Operator-Entscheidung vorab) |
| A4 | BL-053 | M | Documentation Refresh Sweep — erst nach A1–A3 |
| A5 | BL-05V | M | GovernanceTooling-Aufteilung (nur wenn produktiv nötig) |
| A6 | BL-05X | M | Storage Consolidation (JSONL→SQLite) |
| A7 | BL-063 | M | Correlation ID Discipline (Cross-Service) |

*Phase B — Strategic Architecture Items (nach Phase A oder parallel zu A5–A7, je nach Kontext):*

| # | Item | Form |
|---|------|------|
| B1 | BL-060 | PathResolver — I/O-Komponenten Workspace-stateless (Triangle-Pflicht) |
| B2 | BL-058 | MCP/HTTP Adapter S1-Routing-Erzwingung (Triangle, Sicherheit) |
| B3 | BL-062 | Identity & Trust Model (Triangle, Sicherheit, hängt teils an B2) |
| B4 | BL-055 → BL-054 → BL-056 | Database Resilience Sequence (Concept + Triangle pro Item) |
| B5 | BL-036 | Multi-device setup (XL, eigener Concept-Pass + Triangle) |
| B6 | BL-050 + BL-052 gekoppelt | Profile Generator + Phase 4.1.1 Reactivation |

*Off-Strategic-Sequence (langfristige Vision, kein heute geplanter Trigger):* BL-014 (CORDIS rebuild), BL-029 (Domain restructuring), BL-041 (EC/Router streaming).

Referenz: `BacklogMaster.md` §2a Strategic Sequence.

**Next:** **BL-05Y** — UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook (Phase A, A1). M+, Triangle resolved (Pass 1 + Pass 2, ChatGPT + Gemini + DeepSeek), Concept v1.0 persisted at `workspace/BL-05Y_Concept.md`. Absorbs BL-057. Five APs after Lifecycle Step 5 (Persist + Branch): AP-1 mechanical endpoint inventory verification, AP-2a physical relocation of M² ops endpoint files (BL-057-absorbed) to S1, AP-2b S1 ops + relocated M² wrapper DTOs, AP-3 S2 DTO relocation (`runtimes_schema.py` split, `api/models.py` partial drain, `/resolve-preview` typed, ollama daemon control endpoints typed), AP-4 Pytest discipline hook with allowlist, AP-5 closure. Cross-Domain-Read pattern (S1 endpoints reading M²-owned `confirmation_hub`/`session_manager`/`session_request_store` via `request.app.state`) accepted as bounded temporary exception to Coding Invariant #4. Repository-Interface refactor deferred to future BL.

*Erledigte Catch-Up-Items 2026-05-08: BL-048 (WITHDRAWN), BL-049 (MERGED INTO BL-051 AP-5), BL-059 (RESOLVED — verifiziert während BL-051 AP-6), BL-061 (M² UI-DTO Layer — closed mit Live-Smoke).*

**Backups:** Tag `bl046-pre-phase5` (lokal) bleibt erhalten. File-Backup `Z_Archiv\BL-046_Slice2_Compact_backup\pre_phase5_20260428-164023\` (registry.db + WAL + SHM, governance.db, registry_dump.sql) bleibt erhalten. BL-051-AP-Backups (`bl051-pre-AP-N` Tags + Z_Archiv-File-Backups) bleiben gemäss R10 erhalten bis BL-053 Closure.

**Active WP:** **BL-05Y** — UI DTO Contract Normalization + Ops Endpoint Realignment + Discipline Hook. Concept v2.0 Operator-Approved 2026-05-10 nach Verdichtung von v1.0 plus IST-Verification (Phase 2) plus Triangle-Pass-3-Korrekturen (ChatGPT 2026-05-10). Concept im Workspace bereits aktualisiert (`workspace/BL-05Y_Concept.md` v2.0); Branch `feature/bl-05y-contract-normalization` erstellt 2026-05-10. **Test-Baseline auf Branch:** 1617 Tests grün (verifiziert auf Branch HEAD = master HEAD = `74a75a0`). Triangle: RESOLVED (Pass 1 + Pass 2 auf v0.x; Pass 3 ChatGPT auf v2.0-draft, alle sechs Corrective-Points integriert). Coding Invariants Check: COMPLETED (7 PASS, 3 PARTIAL accepted by Operator: #2 Semantic Ownership, #3 Observable Encapsulation `NEEDS-EPOPTIS-CONTRACT`, #4 No Cross-Domain Shortcuts). Absorbs BL-057. **Konzept-Struktur:** v2.0 verdichtet (≈430 statt 750 Zeilen), Triangle-Historie entfernt, Q1–Q14 als Faktentabelle (statt diskussions-pfad-orientiert), §A IST-Verification mit 20 Drift-Befunden, Final Allowlist (27 Class-A + 3 Class-B + 19+ Class-C), Sub-AP-Splits (AP-2b in 3 Stücke, AP-3 in 3 Stücke), Total 17 neue DTOs (16 Response + 1 Request). AP-1 als separates AP entfallen (IST-Verification = §A). **Nächster Schritt (im neuen Chat):** AP-2a Code-Phase — zwei `git mv`-Operationen (M² → S1) plus Import-Pfad-Fix in `http_adapter.py` plus Header-Updates in den verschobenen Files plus Circular-Import-Verifikation plus Pytest-Lauf. Concept v2.0 ist im Workspace persistiert; AP-2a-Commit nimmt nur die Code-Bewegung mit.

**Document Hierarchy (Pflicht-Read pro WP):**

*Active anchor documents (post-BL-051):*
1. `workspace/Governance_Process.md` (v2.0, IST-Snapshot nach BL-051 Phase 2)
2. `workspace/Target_Architecture.md` (v1.3) — Soll-Architektur, Quality Gate
3. `workspace/Coding_Invariants.md` (v1.0) — code-level rules
4. `workspace/BacklogMaster.md` — Strategic Sequence + BL-Index (read on demand, NOT during bootstrap)

*Per-WP additions:* the relevant `BL-XXX_*.md` Concept document for the active WP, plus any IST-Analysis or specialty documents the Concept itself lists as Pflicht-Read.

Branch: `master` (BL-051 merged 2026-05-08 via tag `v1.55.0`).

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **1617 Tests grün** auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests + Gepetto/MK` (Stand BL-05Y Branch-Start 2026-05-10, verifiziert auf `feature/bl-05y-contract-normalization` HEAD). Phase 4.3 Smoke-Lehre bleibt gültig: **Tests grün != Live-System grün**. UI-Schicht und externe Konfig-Files sind Pytest-blind — strukturelle Coverage-Lücke wird in BL-053 Documentation Refresh Sweep adressiert.

**Known Issues (Status nach BL-046 Merge):**
- **4.3.A/B/C:** ✅ Path α′ abgeschlossen.
- **4.3.D/E/F:** Deferred zu BL-051 (siehe Charter v0.8.0 §11, Process Doc v1.0).
- **MCP-Konfig-Drift (behoben):** `claude_desktop` → `external_1` in `%APPDATA%\Claude\claude_desktop_config.json`. Slice-1-Closure.

### Last Completed (recent 3)

| Phase | Date | Summary |
|-------|------|---------|
| BL-061 | 2026-05-08 | M² UI-DTO Layer. Neues Pydantic-Modul `Gepetto/M2/dtos/ui/profiles.py` mit `UnifiedProfileDTO` (12 Felder für `/api/profiles`) und `WorkerModelDTO` (6 Felder für `/api/worker/models`). Drei Endpoints umgestellt (`_build_profiles_from_registry`, `_build_ollama_profiles`, `worker_models_endpoint`). 8 Test-Stellen in `test_profiles_api.py` von dict-Zugriff auf Attribut-Zugriff migriert; neue Test-Datei `test_dtos_ui_profiles.py` mit 13 DTO-Disziplin-Tests. Pytest 1604 → 1617 (+13). Live-Smoke 2026-05-08 mit beiden Endpoints verifiziert: korrektes Schema, OpenAPI-Schema unter `/m2/docs` typisiert. Scope während Pre-Build IST-Lese geschrumpft: `ExecuteResponseDTO` ausgegliedert in BL-064 (Multi-Shape-Response, Cross-Service-Vertrag zu S2/S5). Operator-Entscheidung kein Branch, ein Commit auf master. Adressiert Schwachstelle S-1 aus `Governance_Process.md` v2.0. |
| BL-051 AP-14 | 2026-05-08 | BL-051 Closure. Phase 3 abgeschlossen. Vier Dokumente per `git mv` nach `Finished/` archiviert: Charter v0.9.0 mit Closure-Notiz, Working-Concept (kein Rename), IST-Analysis v1.4, AP-1 Security Delta, Smoke Protocol v1.1. Document-Hierarchy in master.md auf drei post-BL-051-Anker reduziert (Governance_Process.md v2.0 / Target_Architecture.md v1.3 / Coding_Invariants.md v1.0). Concept-Drift D-1 (Catch-Up-BLs bereits seit 2026-05-01/02 im Backlog — keine Anlage in AP-14 nötig) und D-2 (Concept v1.0-Persistierung verworfen — Working-Concept behält Original-Dateiname als Triangle-Review-Spur) dokumentiert. BacklogMaster: BL-051 als DONE; BL-053 von deferred auf READY (auto-getriggert); Strategic Sequence Head verschoben auf Database Resilience Sequence (BL-055 → BL-054 → BL-056). Tag `v1.55.0`, Merge `feature/bl-051-...` → `master` mit `--no-ff`. AP-13 Live-Smoke entfiel — abgegolten durch begleitende Smokes während AP-1…AP-12. |
| BL-051 AP-12 | 2026-05-08 | Promote Governance Process to v2.0. Phase 3 startet. Process-Doc `workspace/Governance_Process.md` v2.0 neu geschrieben (38 KB, ca. 480 Zeilen) als IST-Snapshot nach BL-051 Phase 2; supersedes BL-046 v1.0 (bleibt als Historie in `Finished/`, kein `git mv`). Survey-getriebenes Vorgehen: Live-DB-Survey + Code-Survey, weil erster Draft Schemata erfunden hatte. Inhalt: §1 Leitprinzipien, §2 Module/Player + Mermaid-Topologie, §3 Entitäten (clients 19 Spalten, runtime_instances 55, AccessDecision 13), §4 UI Wire Contracts, §5 Endpoint-Inventar (S1 25 / S2 17 / M² 4), §6 Workflows als Mermaid-Sequenzen, §7 SSoT-Inventar, §8 Encapsulation Boundary Map, §9 Five Prohibitions Audit, §10 Schwachstellen-Inventar mit 17 Befunden, §11 Folge-Arbeiten. Befund-Mapping: 12/17 durch geplante BLs, 3 wirklich neu (BL-061 M² UI-DTO Layer, BL-062 Identity & Trust, BL-063 Correlation ID), 1 akzeptierte Schuld (S-16). Reference-Sweep durch master.md, BacklogMaster.md, Concept (Z.894 + Z.1142). Tag `bl051-pre-AP-13`. |

### Blockers

*(none — BL-051 closed; awaiting next WP setup)*

### Backlog

**Document:** `workspace/BacklogMaster.md` (v0.36.0). §2a Strategic Sequence post-Konsolidierung 2026-04-30 plus post-ChatGPT-Pass-3 2026-05-01 plus Database-Resilience-Sequence-Promotion 2026-05-01: BL-047 closed, BL-048 WITHDRAWN (Architektur-Vereinfachung dissolves Scope), BL-049 MERGED INTO BL-051 AP-5. Sequence head is now BL-051 (XL, Phase 0 Retire absorbiert). Sequence-Position #4 promoviert von Catch-Up zu eigenständiger Database-Resilience-Sequence (BL-055 → BL-054 → BL-056). Cluster H (Documentation) mit BL-053 (Documentation Refresh Sweep) als deferred trigger on BL-051 closure. BL-056 (Schema Change Generator) neu angelegt 2026-05-01 als drittes Item der Resilience-Sequenz. BL-051 Concept v0.8 ready for Persist als `BL-051_Concept.md` v1.0; v0.8-Patch dokumentiert In-place-Migration-Pattern plus File-Backup-Disziplin als R10. IST-Analysis v1.4 plus Pre-Concept-Analysis (bereits nach Finished/ verschoben) im Workspace abgelegt. **2026-05-08 (BL-051 AP-12):** BL-061 (M² UI-DTO Layer), BL-062 (Identity & Trust Model), BL-063 (Correlation ID Discipline) als Catch-Up-Items aus dem Code-Survey für `Governance_Process.md` v2.0 hinzugefügt; alle Sequence-Position #3 (Catch-Up post-BL-051). **2026-05-08 (BL-051 AP-14, Closure):** BL-051 als DONE markiert; BL-053 Status `deferred` → `READY` (auto-getriggert). Strategic Sequence Head verschoben: BL-051 raus, neuer Head ist Database Resilience Sequence (BL-055 → BL-054 → BL-056), gefolgt von BL-050 + BL-052 gekoppelt. Catch-Up-Cohort als Sequence #3 (BL-053 + BL-05V/W/X/Y/Z + BL-057/058/059 + BL-061/062/063), Reihenfolge offen, je nach Kontext.
**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.