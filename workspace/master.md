# Gepetto OS — Master Orientation

**Version:** v1.90.0
**Date:** 2026-06-10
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

**Target Architecture:** See `Workspace/Target_Architecture.md` (v1.3) for the formal domain model (7 domains: CORDIS, M², MK, E³, Epoptis, Kalliope, EC). The Target Architecture is the system's constitution — every development concept must validate against it as a final quality gate.

**Coding Invariants:** See `Workspace/Coding_Invariants.md` (v1.0) — ten code-level rules across every domain. Checked at Lifecycle Step 4b (see §2).

**Governance Process:** See `Workspace/Governance_Process.md` (v3.0) — normative governance contract (SSOT, UI as Intent Surface + Read-Only Consumer, Encapsulation Boundary + DTO Mandate, Lifecycle Discipline, Workflow Order by Client Type). Checked at Lifecycle Step 4c (see §2).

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
| **4b. Coding Invariants Check** | Mental check of Triangle-approved concept against `Coding_Invariants.md`. Gaps trigger concept adjustments in the relevant AP; FAILs that aren't fixed become operator-accepted trade-offs noted in the AP. Quality optimization, not a pre-filter. No separate gate table in the concept — the concept itself reflects the result. | Claude drafts, Mirko accepts | Concept adjustments (if any) |
| **4c. Governance Process Check** | Mental check of Triangle-approved concept against `Governance_Process.md` (only if concept touches identity, trust, approval, workspace boundary, UI consumption of governance state, or code-element lifecycle). Gaps trigger concept adjustments in the relevant AP. Symmetric to 4b. No separate gate table in the concept. | Claude drafts, Mirko accepts | Concept adjustments (if any) |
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
- **Commit Gate (per AP):** The full test-suite path (Golden Path §3) green is the commit gate for *every* AP, not just the AP's scoped tests. Scoped runs are inner-loop feedback only — they verify the unchecked hypothesis "I only touched X".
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

### Comment Rule

**Audience:** AI, not humans. Keep only what the code can't show — a non-obvious invariant, a WHY, a cross-component contract, or a flow map.
**Cut:** provenance/history (BL/AP/Concept/person tags → git + concept docs), restating the next line, risk-theater.
**Exempt:** the V1.4 header block (`Calls`/`DependsOn`/…) — structured machine-orientation, not prose.

### Definition of Done (per Work Package)

- All APs complete (implemented, committed, checks pass)
- Smoke test on target environment
- Section 6 of this doc updated
- Git commands provided to Mirko for commit + tag
- Triangle Review sign-off
- Handoff created for next chat

---

## Active & Planned

*Aktiv-Sequenz — Envelope/Response-Contract-Linie (BL-064 → BL-075 → BL-026) und Database-Resilience-Linie (BL-054) abgeschlossen. **Kein aktives WP — zwischen Work-Packages, `master` sauber.** Nächstes WP noch zu wählen.*

**Active WP:** *(none)* — letzter Merge `bl-054` v1.0 (`--no-ff`, commit `46d0a26`). Downstream-Kandidaten (Cluster + Detail Cards im BacklogMaster): BL-056, Architektur-Strang BL-062 (Identity/Trust/Client-Topology), Multi-Device BL-036 / Profile BL-050+052, Correlation BL-063, Vision BL-014/029/041; technische Abhängigkeiten in den jeweiligen Cards. **BL-079** (Owner-Semantic Detectors, aus BL-054 ausgegliedert) hängt an BL-062.

Referenz: `BacklogMaster.md` (Cluster + Detail Cards). Die Strategic Sequence selbst lebt nur in master.md.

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
| `D:\Lab\Gepetto\MK\policies\` | Policy configs (zones.yaml, worker_policy.yaml, worker_governance.yaml). Client state lives in `Gepetto/MK/governance/data/governance.db` (not `clients.yaml`). `worker_governance.yaml` slated for retirement (data → `runtime_instances` columns). |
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

### Golden Path: Database Resilience

From `D:\Lab`; prefix `.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence`. DBs: `registry`, `governance`, `access`. Design + rationale: `workspace/Finished/BL-054_Database_Resilience_and_Reconst.md` (§0).

| Command | Purpose |
|---------|---------|
| `status [--db X]` | Detect / classify, read-only. |
| `preflight [--dry-run]` | Boot automat: classify + recover ALL DBs (the launcher runs this). |
| `snapshot --db X` | Verified current-version restore point now (refuses a non-OK DB). |
| `recover --db X [--dry-run] [--reset-breaker]` | Repair one DB: preserve → restore (snapshot → seed) → re-verify. |
| `export-baseline --db X` | Refresh the git-tracked curated baseline, then commit the JSON. |

```powershell
# Manual restore point before risky curation
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence snapshot --db governance

# Recover a corrupted DB (inspect, then act)
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence recover --db registry --dry-run
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence recover --db registry

# Refresh the disk-loss net after curation, then commit the baselines
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence export-baseline --db registry
.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence export-baseline --db governance
```

**Two nets:** snapshots = latest live state (local, gitignored, lost with the disk); baselines = curated, git-tracked, survive disk loss (only as current as the last `export-baseline`). **Per-DB:** `registry` snapshot+seed; `governance` snapshot-only; `access` identity-only (transient state → re-create empty via `migrate up`).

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

**Document:** `workspace/Target_Architecture.md` (v1.3)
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

> **BRANCH-STATUS (2026-06-29).** No active WP — on `master`, clean, between work-packages.
> Last merge: **BL-054 — Database Resilience & Reconstructability v1.0** (`--no-ff`, commit `46d0a26`;
> absorbs former BL-055 Registry-Reconstructability as its L1 seed foundation). Delivered: L0 identity
> · L1 seed + structural export gate · `VACUUM INTO` snapshot primitive (tag-aware retention) · L2
> `classify` detection · L3 `recover` (exact-version restore, breaker, panic marker) · MK
> `resilience_policy.yaml` · A2 write-surface guard · A3 manual snapshot · B2 preflight boot automat ·
> B3 curation-event auto-snapshot producer. Deferred: B4 (restore-then-migrate). Split out: BL-079
> (owner-semantic detectors, depends BL-062). Concept + handoffs archived to `workspace/Finished/`.
> Prior line closed: BL-064 → BL-075 → BL-026.

**Document Hierarchy (Pflicht-Read pro WP):**

*Active anchor documents (post-BL-051):*
1. `workspace/Governance_Process.md` (v3.0)
2. `workspace/Target_Architecture.md` (v1.3) — Soll-Architektur, Quality Gate
3. `workspace/Coding_Invariants.md` (v1.0) — code-level rules
4. `workspace/BacklogMaster.md` — Strategic Sequence + BL-Index (read on demand, NOT during bootstrap)

*Per-WP additions:* the relevant `BL-XXX_*.md` Concept document for the active WP, plus any IST-Analysis or specialty documents the Concept itself lists as Pflicht-Read.

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **2298 Tests grün** auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests + Gepetto/MK + Gepetto/tests` (Stand BL-054 Close, 2026-06-29, gemergt auf `master`). Phase 4.3 Smoke-Lehre erneut bestätigt: **Tests grün != Live-System grün** — die volle Unit-Suite blieb über den Worker-Verhaltens-Fix grün, der Schema↔DTO-Vertragsbruch wurde nur vom Live-Smoke sichtbar; der 422-Recovery-Pfad ist verdrahtet, aber emergent live-unbewiesen. UI-Schicht und externe Konfig-Files sind Pytest-blind — strukturelle Coverage-Lücke bleibt als bekannte Schuld bestehen.

### Last Completed (recent 3)

| Phase | Date | Summary |
|-------|------|---------|
| BL-054 | 2026-06-29 | Database Resilience & Reconstructability v1.0 (absorbs former BL-055 as L1 seed). L0 DB-identity stamp · L1 curated baseline + structural export gate (`seed_validation.py`) · `VACUUM INTO` snapshot primitive + tag-aware retention (never evicts `manual`/`pre_migration`) · L2 `classify` detection (missing/empty, header-corruption forensics, schema-drift, identity) · L3 `recover` CLI (snapshot→seed precedence, exact-version restore = Option A, circuit breaker, panic marker, `--dry-run`/`--reset-breaker`) · MK `resilience_policy.yaml` severity gradient + hardcoded fallback floor · A2 registry write-surface guard (AST drift-sensor) + seed-refresh contract · A3 manual `snapshot --db` producer · B2 preflight boot automat (Phase-0 launcher step) · B3 curation-event auto-snapshot producer (`produce_validated_snapshot`, classify-gated, leading-skip coalesce, best-effort + visible). B4 (restore-then-migrate) deferred post-v1 (Triangle: governance-staleness risk). Owner-semantic detectors split to BL-079 (depends BL-062). `--no-ff` gemerged. |
| BL-026 | 2026-06-26 | System Communication Consolidation (worker/chat/MCP). Neutraler `tool_catalog`-Leaf als SSoT für Tool-Semantik + Per-Channel-Text — Worker-Schema **und** MCP-Adapter (Beschreibungen + `ToolAnnotations`) projizieren daraus (AP-A1/B1). Pfad-Policy relative-canonical + operator-absolute-passthrough; Failure-Remediation als kanonische Contract-Projektion (AP-A4); Read-Affordance via Envelope-Line-Metadata + generierter Hint (AP-A5). AP-C1: degradierte `/resolve-preview`-`errors[].message` read-only im Chat-Panel als Warnung surfaced (status≠ok-Pfad statt verworfen). Phase-Cleanup: Think-Block-Fallback (dangling `</think>`), Footer-Token-Readout statt termination-Badge, Tool-Call-Denial-Reason in UI; statische Approval-Klausel aus write/append/delete-MCP-Beschreibungen entfernt (Governance ist dynamisch/UI-governed). AP-A6 aufgelöst: worker_loop-Split → BL-077, Read-Cap-Koordination → BL-062 Sub-Goal IV (kein Code). Live-Smoke: Read-Approval-Workflow, A5/A4, Item-1/2/3-Surfaces, B1-Beschreibung bestätigt; C1 code-verifiziert (degradierter Pfad live nicht auslösbar — Chat-Sperre bei gestopptem Agent). Suite 2093→**2114**, `--no-ff` gemerged. |
| BL-064 | 2026-06-23 | M² `/execute` + S2 `/resolve-preview` Response Contracts (4 APs). AP-1: M²-interne `FailureClass`-Dedup (`ValidationFailureClass`-Mirror entfernt). AP-2: typisierter `/execute`-Success-Contract — diskriminierte Union (worker/chat) + `WorkerDiagnosticsDTO`, dict-basierte S5-Projektion **ohne** `WorkerResult`-Import, UI-Repoint auf `result.diagnostics.*`. AP-3: Transport-Fehler vereinheitlicht — `ExecuteErrorDTO` (kind=error) + `error_category`→Status am Erzeuger (504 timeout / 502 unreachable+upstream), der 200-auf-Fehler-Bug behoben, fünf Handler-Fehler uniformiert. AP-4: `/resolve-preview` typisiert — `HeavyResolvePreviewResponse` (ok/agent_down/agent_error via `status`, alle 200), `effective_launch`/`ui_schema` als opake Dritt-Payloads durchgereicht (UI greift hinein). IST-Korrekturen: Transport-Fehler-Fläche real 9 Varianten statt 4 (`s2_ollama_*`-Familie übersehen); `ui_schema` produzentenseitig live (geprüft) → opak statt drop; `execution_router` blieb reiner Transport (nur `error_category`). Andock: degraded-`errors[].message`-Rendering-Gap → BL-026. **Close (2026-06-24):** zusammen mit dem Worker-Tool-Schema↔HTTP-DTO-Contract-Fix (Schema-Params `start/end`, HTTP-422 → `invalid_tool_args` statt `unknown`-Sentinel, All-Tools-Contract-Test) + BL-075 Read-Session-AP-3 → landet via einzelnem `--no-ff`-Merge (dieser Close). Suite 1995→**2093**. |

### Blockers

*(none)*

### Backlog

**Document:** `workspace/BacklogMaster.md`. Strategic Sequence siehe oben (Aktiv-Sequenz). Backlog-Details bei Bedarf direkt lesen.

**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.
