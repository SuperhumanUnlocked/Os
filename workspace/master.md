# Gepetto OS — Master Orientation

**Version:** v2.2.0
**Date:** 2026-07-13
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
| **3. IST + Concept** | Claude analyzes codebase, creates development concept as **chat artifact** (NOT to repo!), structured per `DevelopmentconceptMaster.md`. | Claude | Concept artifact v0.1 |
| **4. Triangle Review** | Concept sent to ChatGPT + Gemini. Integrate feedback. Iterate until all satisfied. | Mirko + all AIs | Concept vN (APPROVED) |
| **4b. Coding Invariants Check** | Mental check of Triangle-approved concept against `Coding_Invariants.md`. Gaps trigger concept adjustments in the relevant AP; FAILs that aren't fixed become operator-accepted trade-offs noted in the AP. Quality optimization, not a pre-filter. No separate gate table in the concept — the concept itself reflects the result. | Claude drafts, Mirko accepts | Concept adjustments (if any) |
| **4c. Governance Process Check** | Mental check of Triangle-approved concept against `Governance_Process.md` (only if concept touches identity, trust, approval, workspace boundary, UI consumption of governance state, or code-element lifecycle). Gaps trigger concept adjustments in the relevant AP. Symmetric to 4b. No separate gate table in the concept. | Claude drafts, Mirko accepts | Concept adjustments (if any) |
| **5. Persist** | Only the final approved version is written to `workspace/`. Feature branch opened. | Claude + Mirko | WP file in repo + branch |
| **6. Execute** | Per AP: Architect work-order → Executor implements + tests → Architect review → Mirko commit. | Executor (Codex/Claude Code) + Claude (review) + Mirko (commits) | Commits on feature branch |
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

- **Artifact-first:** Concepts live as chat artifacts until Triangle-approved. Only the final approved version (all open questions closed) is persisted to the repo — its §9 Handoff persists with it. **Work Orders and any standalone (session-to-session) handoff are chat `.md` artifacts only, never written to the repo** (they exist to be copied).
- **Work Packages (APs):** Every concept is split into APs (AP-0 = branch, AP-1..n = implementation, AP-last = docs/merge). APs are token-safe — a chat can be interrupted after any completed AP.
- **Commit Gate (per AP):** The full test-suite path (Golden Path §3) green is the commit gate for *every* AP, not just the AP's scoped tests. Scoped runs are inner-loop feedback only — they verify the unchecked hypothesis "I only touched X".
- **AP granularity:** APs must be small enough to be implemented in 1–2 AI responses. If more, split further.
- **Token limits:** If a chat approaches token limits, the current AP must be completed and a handoff created before starting a new chat.
- **Breakout Sessions:** If an AP is blocked by a side question requiring its own analysis cycle, open a breakout session in a separate chat. Naming: parent WP + `x` suffix (3.3ax, 3.3bx). Closed only when result is integrated back.
- **Scope Escalation:** During execution, Claude may fix syntax and mechanical errors independently. Conceptual changes → consult Mirko first.
- **Closeout AP:** last AP before docs/merge; grab-bag for orphan bugs surfaced during the WP that no BL owns and are too small for their own BL. Deliberate exception to 'AP-scope follows the disease' — bundles *unrelated* finds by admin economy, not one disease; label it grab-bag, never a disease-AP. **Ceiling (critical):** a find exceeding one AP or needing design work → own BL, not closeout — else the slot magnets scope-creep and re-imports the overhead it avoids. Stray-find cascade: (1) existing BL owns → andock there; (2) in-flight AP touches the same file/disease → fix inline; (3) big enough → own BL; (4) else → closeout. Sequence: original APs → closeout → docs/merge; pairs with branch-end Live-Smoke (surfaces orphans → closeout fixes → re-smoke → merge).
- **Git:** Claude provides ready-to-execute git commands. Mirko executes all commits. Feature branch for complex WPs. `--no-verify` on working commits, **not on merges into `master`** — test execution is explicitly covered in AP-N. Message format per §Commit Conventions.

### Roles

| Role | Function |
|------|----------|
| **Claude (Chat)** | Architect/Reviewer: IST, concept, AP cuts, work-orders, Triangle authoring, review of Executor output (implementation-correctness only). Direct edits ≤30 LOC / single function / clear pattern; larger → Executor. |
| **Executor (Codex \| Claude Code)** | Implementation (*how*) + test execution + repo-scoped data analysis. IST-first. Swappable per task. |
| **ChatGPT** | Triangle: ARCH/CROSS concept review, challenge assumptions. |
| **Gemini** | Triangle: additional perspective. |
| **Mirko** | Final authority; all git commits; Architect↔Executor copy-channel; production testing. |

### Architect / Executor Protocol

- **Split:** Architect owns *what+why* (order + constraints + acceptance + scope fences) **and** review. Executor owns *how* (impl + tests). Mirko commits.
- **Work-order shape:** role+constraints fence → IST-first ("code wins over the brief") → home/scope → rules → acceptance → report-back incl. ready-to-run `git add` + `git commit --no-verify` (single-line message per §Commit Conventions). Executor never commits. **Hard size cap ≤ 5 KiB** (Claude Code terminal limit) — over budget → split the AP, never shrink precision.
- **Review-placement invariant:** reviewing instance ≠ implementing instance. Claude Code implements → review sits in Chat (or Codex post-review); never self-review in the same session. Mechanical refactors may skip the second eye; behaviour-risk / ARCH-CROSS may not.
- **Full-suite gate:** Mirko's elevated Admin-PowerShell run is the per-AP commit gate, executor-independent, and owns `D:\Temp\pytest-gepetto` **exclusively**. **Executors get no admin rights (operator ruling 2026-07-25)** and run standard-privilege on their own basetemps (`D:\Temp\pytest-exec` full suite, `D:\Temp\pytest-scoped` scoped). Privilege levels never share a basetemp — an elevated run leaves a directory a standard shell cannot delete (WinError 5).
- **Executor deltas:**

| | Codex | Claude Code |
|---|---|---|
| IST | on instruction | native (Plan Mode) |
| Commits | cannot | **can → forbid; emit commands only** |
| Invariants | embed/paste | auto via `CLAUDE.md`→`AGENTS.md` |
| Result | pasted back to Chat | lives in its session → bring summary + test totals to Architect |

### Research Policy

| What | Who | Rule |
|------|-----|------|
| Web research (best practices, specs, alternatives) | Perplexity, Gemini | Claude drafts a research brief, Mirko sends it |
| IST / reasoning / concept / Triangle authoring | Claude (Chat) | Architect token budget |
| Implementation + heavy repo/data analysis | Executor (Codex/Claude Code) | IST-first; Architect reviews |
| Claude web_search / web_fetch | **Forbidden for research tasks** | Only allowed for quick factual lookups during implementation |

### Git Workflow

| Repo | Branch Policy | Merge Trigger |
|------|--------------|---------------|
| Main (`D:\Lab`) | `feature/*` → `master` | WP complete + tests pass |

**Branch Rule:** Complex sub-projects MUST open a feature branch. If multiple repos are affected, open a branch in each affected repo.

### Commit Conventions

- Format: `type(scope): description` (Conventional Commits) — **single-line, ≤72 chars**
- Types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`
- **Body: normally none.** A commit message orients; it does not summarize content — `git show` already carries the content. NEVER restate the diff: no file lists, no per-function narration, no test totals (those belong in the report to the Architect). A body is admissible only for what the diff cannot show and no document records: a ruling and its author, an overruled review point, an accepted trade-off. Two to three lines. If the body only says what a reader would learn from the diff, delete it.
- Working commits: `--no-verify` (manual governance replaces pre-commit hooks). **Not for merges into `master`** — the `--no-ff` merge commit runs with hooks active; the merge is the gate.
- Tags: Semantic versioning per phase (e.g., `v2.9.4f`)

### Refactor Rule

**Trigger:** Any source file exceeding ~1000 lines goes on the refactor list.
**Process:** Refactoring is a separate project/WP — never mixed into feature work.

### Comment Rule

**Audience:** AI, not humans. Keep only what the code can't show — a non-obvious invariant, a WHY, a cross-component contract, or a flow map.
**Cut:** provenance/history (BL/AP/Concept/person tags → git + concept docs), restating the next line, risk-theater.
**Exempt:** the V1.4 header block (`Calls`/`DependsOn`/…) — structured machine-orientation, not prose.

### Concept & Runbook Rules

- **One truth per document:** corrections during implementation overrule and fold IN-PLACE with dated markers; approval/interim states live in git history, never as parallel text. Append-only addenda retired (2026-07-20).
- **Guidance before Authorization (assessment scope):** no subject snapshot hashed without per-combination harvest (model card / vendor playbook / container-docs scan / known-issues), each FOUND or ABSENT_VERIFIED. Divergence from vendor recipe = labeled out-of-vendor-spec at authoring. (Concept §3.2. Manual harvest = W2 output `BL-052_W2_Runtime_Capability_Matrix_Spark.md`, produced during BL-052A-S1 2026-07-21. Its automation — auto-crawl deployment-conditions on acquisition + W5-contract/W6-generator REFUSE profiles lacking a versioned harvest record (operator ruling 2026-07-21) — folds into W5/W6; auto-crawl-on-download deferred per Framework §5. BL-117 dissolved 2026-07-21 as a mis-numbered child BL; number stays burned, index deletion ≠ ID free.)
- **BL IDs:** next-free = highest EVER used + 1 (closed IDs live on in git tags; index deletion ≠ ID free). Highest used: BL-117.
- **Runbook dry-run duty:** operator runbooks get one end-to-end dry cycle against the real CLI (fake endpoint ok) BEFORE a maintenance window.
- **Config defaults need real smoke:** shim-tested logic ≠ tested configuration; every connection/path default fires once against reality before operator use.
- **Terminal labels in runbooks:** never collide with project taxonomy (W#/S# reserved) — use WIN-CMD / WIN-TUNNEL / SPARK style.

### Definition of Done (per Work Package)

- All APs complete (implemented, committed, checks pass)
- Smoke test on target environment
- Section 6 of this doc updated
- Git commands provided to Mirko for commit + tag
- Triangle Review sign-off
- Handoff created for next chat

---

## Current Status & Strategic Sequence

**Active WP:** **BL-052 — Local Model Assessment and Runtime Renewal Program** (umbrella). Framework SSOT: `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` (incl. W↔S crosswalk + amended I2/I4). **BL-052A-S1 CLOSED** (tag `bl-052a-s1`, merged `--no-ff` to `master`; suite 4437 green). Four launch-mechanism classes validated; identity hardening AP-12/13/13b/14 complete; W2 Spark matrix solved. **Current position — pre-W5 cleanup CLOSED (step 4):** doc triage, `gate`→`llmac` rename, evidence relocation out of the working tree, and the four pre-W5 rulings (4a/4b/4c/4d incl. **Catalog-before-Execution**) are all closed and consolidated into **Framework v1.1** (Triangle-passed, corrections incorporated; new invariants I9–I11 + §3b normative detail). **Current step = W5 ACTIVE (Spark only):** concept APPROVED + persisted (`workspace/BL-052_W5_Concept.md` v1.0; ChatGPT concept review incorporated; Contract Triangle fires at AP-3 per I7). Gate = **G3-Spark** (G3-ProArt explicitly open; W5 closes DONE-SPARK). AP-0 DONE (both IST halves + Spark housekeeping ~166 GB). Next: AP-1 vllm_init DHub hardening on `feature/bl-052-campaign` (ONE branch for the rest of BL-052, operator ruling; gate tags on branch). AP order: 1 → 2 → 3 → 4 → 6 → 5 → F → 7. **Vor-Kampagne (W2→W8 transition, before W8-matrix; NOT S1) — reconciled 2026-07-25 after v1.1:** ~~LLM-"personnel-file" doc/DB decision~~ CLOSED by ruling 4a/I10 (records-as-truth + DB as reconstructable projection) · vllm_init Docker-Hub hardening pass (5 NGC-assumption breaks: entrypoint, version-format, marker-guard, quant_algo-suffix, NVIDIA-Release line) — early W5 AP · FC carried_by=reasoning assessment semantics → ML-v1.2 agenda (framework §5; trigger pre-first-qualification) · P-3c prefill budget mechanism unproven (effect validated, max_num_batched_tokens value not evidenced; resolve opportunistically in campaign L0) · env-value hashing + launch_command_hash (W5 descriptor contract) · `content_digest` as a FUTURE subject_id axis — parked; payload digest proves transfer equality only (framework §5) · ~~evidence-root records versioning~~ CLOSED by I10 backup contract (record layer independently backed up; loss = accepted last catastrophe tier). **ProArt/PRP-4 deferred to a separate chapter AFTER the Spark half closes** (WSL2, real VRAM not UMA, own I4 verification — different problem class, do not interleave). Then W5 (guidance harvest mandatory, ceiling-first single-pass) → W6 → S2.
**Sequence:** W0–W4 DONE. Merged order per framework crosswalk: W4 → S1 → W5 → W6 → S2 → W8-matrix → S3 → W9–W11. **All other BLs postponed until further notice** (operator ruling 2026-07-19) — incl. BL-112, BL-085, BL-084, BL-106, BL-036.
**Last closed:** BL-115 (2026-07-14 — V1.4 DependsOn β+ header policy, tag `bl-115-depends-on-beta`, branch `feature/bl-115-depends-on-beta`, `--no-ff`; two-tier grammar landed in Header_Template.md, 159 files swept, 215 stale `pip:<name>@version` tags stripped). Prior: BL-114 (Granian server adoption **WITHDRAWN after pilot**, tag `bl-114-withdrawn`).

### Last Completed (3)

| BL | Date | Summary |
|----|------|---------|
| BL-115 | 2026-07-14 | V1.4 DependsOn β+ header policy CLOSED (tag `bl-115-depends-on-beta`, branch `feature/bl-115-depends-on-beta`, `--no-ff`). Two-tier grammar in `workspace/Header_Template.md`: pip/npm/nuget versionless (pyproject.toml + uv.lock own truth); service `<name>[@<constraint>]` = functional runtime requirement, never observed version. Section rename `CI Validation → Normative Validation Rules` + honest enforcement-status paragraph (aspirational parser refs corrected — `build_structurizr_map.py` and companion tools are archived in `Z_Archiv/tools_legacy/`; reopen-trigger andocked at BL-001). Codebase sweep: 159 files (154 Gepetto `.py` headers + 5 workspace `.md` front-matter), 215 occurrences stripped across 11 distinct pip names (pytest 92, fastapi 35, pydantic 33, httpx 20, pyyaml 19, uvicorn 9, mcp/fastmcp 2 each, pytest-asyncio/packaging/gitpython 1 each), zero non-header hunks. Stale entries in `workspace/Finished/**` (fastmcp × 2, gitpython) + `KonzeptPhase2.1.md` body-prose examples left untouched — `Finished/` = time-capsule convention. IST insight: no active parser reads `DependsOn` today, so the sweep couldn't break CI — the enforcement claim in V1.4 spec was aspirational; corrected the spec, not the tooling. Suite 3070 (+1 skipped, Admin). Live-smoke green. Concept: `Finished/BL-115_Concept_DependsOn_Header_Policy.md`. |
| BL-114 | 2026-07-14 | Granian server adoption **WITHDRAWN after pilot** (tag `bl-114-withdrawn`, branch `feature/bl-114-granian`, `--no-ff`). S1/file_service piloted on granian 2.7.9 end-to-end (13/13 compat smoke, full internal governance chain vLLM/Spark→M²→S5→S1 + external MCP path all green — #216 middleware risk did NOT bite, so granian is technically viable). AP-5 A/B (Windows, 3 configs × 4 routes × c1/4/8/16, err=0 everywhere) showed: latency a wash on the real profile (SQLite route + 50ms sleep near-identical uvicorn/granian-asyncio/granian-winloop), HTTP-layer edge invisible at c≤16, **winloop rejected** (no separation from asyncio, and installing it flips `--loop auto` fleet-wide), and **RSS +~40 MB/service constant** (over the 32 MB operator tolerance). Net: performance-neutral at a real RSS cost, no measured benefit; the strategic-substrate justification wasn't firm enough to pay it now, so operator reverted. **Kept on master** (independently valuable): canonical-cwd launcher fix (D-114-CWD, Triangle-ruled: python services launch from `D:\Lab`, Caddy stays on `$CaddyDir`), server-agnostic bench harness + instrument app + compat smoke (`scripts/`), psutil dev-dep. **Reverted:** `http_adapter.py`→uvicorn, granian removed (net-zero vs master). IST wins: granian's `prepare_import` doubles the package prefix when cwd is inside the package (`Gepetto.Gepetto`) — fix is launch-cwd, not `working_dir=`; version audit found zero Windows↔Spark drift (both all-latest, py3.14.6). Reactivation triggers recorded in concept. Spark never migrated (uvicorn/uvloop untouched). Concept: `Finished/BL-114_Concept_Granian_Adoption.md`. |
| BL-111 | 2026-07-14 | Spark (World-2) interpreter → 3.14.6 + full uv migration CLOSED (tag `bl-111-spark-interpreter-uv`, branch `feature/bl-111`, `--no-ff`). Device-agent moved from pip/`requirements.lock.txt`/py3.12.3 to `pyproject.toml`+`uv.lock` (plain `uv lock` — universal, aarch64 cp314 wheels) + `.python-version=3.14.6`; deploy channel cut over to `uv sync --locked --no-build` with `UV_BIN` wired end-to-end (binding `uv_bin` → ops.py `--uv-bin` → activate.sh validation), `UV_PROJECT_ENVIRONMENT=venv` (rollback-safe), device-scoped `UV_CACHE_DIR`. Interim uvloop 0.22.1 kept, guarded: startup RuntimeError if uvloop+debug (uvloop#715 is debug-only), `UnsetEnvironment=PYTHONASYNCIODEBUG`, one-line asyncio fallback via `config/agent.env` (`GEPETTO_LOOP`). Live-smoke on spark-509a green: first real aarch64 `uv sync --no-build` (no source build), Python 3.14.6, uvloop active + debug off, fallback flip proven. IST wins: `uv lock --universal` doesn't exist (universal by default); braced `${GEPETTO_LOOP}` breaks unit.py format_map → unbraced `$GEPETTO_LOOP`; live fn is `bootstrap()`. Dev-lab scope: operator-accepted residual uvloop risk, recovery = one-line loop flip. Sets up BL-036. Suite 3070 (+1 skipped). Concept: `Finished/BL-111_Concept_Spark_Interpreter_uv.md`. |
Reference: `BacklogMaster.md` (Cluster + Detail Cards) — everything there is parked until pulled. The strategic sequence lives only in master.md.

---

## 3. Repo Map & Golden Paths

### Repository

| Repo | Local Path | Remote | Branch | Content |
|------|-----------|--------|--------|---------|
| Main | `D:\Lab` | `origin/master` | `master` | Design docs, specs (`workspace/`), Gepetto application code (`Gepetto/`: EC, M2, MK, config) — incl. Device Agents (`Gepetto/EC/device_agents/`) |

**Note:** `D:\Lab\Gepetto` is a subdirectory in the Main repo, NOT a separate repository. The former Spark repo (`gepetto-spark`) was folded in by BL-029 (2026-07-11) and is archived: GitHub repo archived (freeze tag `bl-029-fold-in-source` @ `7d3e366`), local copy in `Z_Archiv`.

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\Lab\Gepetto\Epoptis\assessment\` | LLM Assessment Center (WP 4.1.1) — erster Epoptis-Bewohner |
| `D:\Lab\workspace\` | Master.md, concepts, specs |
| `D:\Lab\Gepetto\EC\file_service\` | Access/File Service (S1) |
| `D:\Lab\Gepetto\EC\router\` | Router vNext (S2) |
| `D:\Lab\Gepetto\EC\device_agents\` | Device Agent (app + platform seam), target artifacts (`targets/dgx_spark/`), deploy CLI (`deploy/`) |
| `D:\Lab\Gepetto\EC\ui\` | Workbench UI (S3) |
| `D:\Lab\Gepetto\EC\workerbee\` | S5 Worker Bee |
| `D:\Lab\Gepetto\EC\registry\` | S0 Service Registry |
| `D:\Lab\Gepetto\EC\caddy\` | Caddy proxy + Caddyfile (S4) |
| `D:\Lab\Gepetto\M2\` | Governance — session_manager, policy_engine, confirmation_hub, service.py |
| `D:\Lab\Gepetto\MK\policies\` | Policy configs (worker_policy.yaml, resilience_policy.yaml, worker_instructions.yaml). Client state lives in `Gepetto/MK/governance/data/governance.db` (not `clients.yaml`). |
| `D:\Lab\Gepetto\config\` | Config Layer (runtime.json, loader.py) |
| `D:\Lab\Z_Archiv\` | Archived legacy code + old root files (gitignored) |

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

**Preamble (every terminal except Caddy):** `cd D:\Lab` then `$env:PYTHONPATH = "D:\Lab"`

| Terminal | Command |
|----------|---------|
| S1 Access (8100) | `.\.venv\Scripts\python.exe -m Gepetto.EC.file_service.adapters.http_adapter` |
| S2 Router (8000) | `.\.venv\Scripts\python.exe -m uvicorn Gepetto.EC.router.service:app --host 127.0.0.1 --port 8000` |
| S5 Worker (8300) | `.\.venv\Scripts\python.exe -m Gepetto.EC.workerbee.http_adapter` |
| M² (8200) | `.\.venv\Scripts\python.exe -m Gepetto.M2.service` |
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

From `D:\Lab`; prefix `uv run --locked python -m Gepetto.persistence`. DBs: `registry`, `governance`, `access`. Design + rationale: `workspace/Finished/BL-054_Database_Resilience_and_Reconst.md` (§0).

| Command | Purpose |
|---------|---------|
| `status [--db X]` | Detect / classify, read-only. |
| `preflight [--dry-run]` | Boot automat: classify + recover ALL DBs (the launcher runs this). |
| `snapshot --db X` | Verified current-version restore point now (refuses a non-OK DB). |
| `recover --db X [--dry-run] [--reset-breaker]` | Repair one DB: preserve → restore (snapshot → seed) → re-verify. |
| `export-baseline --db X` | Refresh the git-tracked curated baseline, then commit the JSON. |

```powershell
# Manual restore point before risky curation
uv run --locked python -m Gepetto.persistence snapshot --db governance

# Recover a corrupted DB (inspect, then act)
uv run --locked python -m Gepetto.persistence recover --db registry --dry-run
uv run --locked python -m Gepetto.persistence recover --db registry

# Refresh the disk-loss net after curation, then commit the baselines
uv run --locked python -m Gepetto.persistence export-baseline --db registry
uv run --locked python -m Gepetto.persistence export-baseline --db governance
```

**Two nets:** snapshots = latest live state (local, gitignored, lost with the disk); baselines = curated, git-tracked, survive disk loss (only as current as the last `export-baseline`). **Per-DB:** `registry` snapshot+seed; `governance` snapshot-only; `access` identity-only (transient state → re-create empty via `migrate up`).

**No snapshot? Reconstruct from git-tracked sources** via **Golden Path: Database Reconstruction** below — the canonical `migrate → seed → apply-topology → registry-import` chain (BL-062 AP-3.5).

### Golden Path: Database Reconstruction (governance, from scratch)

Rebuild `governance.db` from git-durable sources when no snapshot exists (fresh clone, disk loss). Run from `D:\Lab` with `$env:PYTHONPATH = "D:\Lab"`. The order is **FK-critical**: the registry import (step 4) binds to `internal_2`, which the topology apply (step 3) provisions.

| # | Step | Command |
|---|------|---------|
| 1 | Migrate schema | `uv run --locked python -m Gepetto.persistence migrate up --db governance` |
| 2 | Seed bootstrap (`internal_0`) | `uv run --locked python -m Gepetto.persistence seed --db governance` |
| 3 | Apply topology (`internal_2` + bindings + `workspace_root` + authz) | `uv run --locked python -m Gepetto.MK.governance apply-topology` |
| 4 | Registry baseline import (FK to `internal_2` now satisfied) | `uv run --locked python -m Gepetto.persistence recover --db registry` |

- **Step 3** reads `Gepetto/MK/governance/config/client_topology.local.json` (machine-local, gitignored). If absent it falls back to the bootstrap-only template and prints `LOCAL_TOPOLOGY_TEMPLATE_ONLY` — provision that file to restore the full active roster. `apply-topology` owns stages 2+3 only; it never runs steps 1 or 4. `apply-topology --check` shows the marker + declared roster read-only.
- **Step 4** the operator command is `recover --db registry`; the baseline import itself lives at `Gepetto/persistence/cli.py:731` (`_registry_seed_restore` → `EC.registry.cli.restore_baseline_into`, importing `EC/registry/seeds/registry_baseline.json`). Registry has its own `migrate up --db registry` if the DB is not yet at schema.
- **`internal_2` requiredness (intended warning-then-fatal):** the authz manifest treats `internal_2` as **optional** — a missing `internal_2` is a **warning** at step 3 (`[WARN] internal_2 absent`). The registry import **hard-requires** it — a missing `internal_2` is a **fatal** FK failure at step 4. Run step 3 to completion and heed its warning before step 4; this is fail-loud, not a contradiction.

### Golden Path: External (MCP) client provisioning (BL-062 AP-4)

After AP-4 the auth gate resolves identity from `governance.db` `client_bindings`, not `service.yaml`: **internal** clients by `ip_allowlist` (request IP), **external** (MCP/Desktop-AI) clients by `process_anchor` matched against a per-client env var. An external client is **denied until provisioned** (fail-closed, sharp cut — no `service.yaml` fallback). For each external client (`external_1` = Claude, `external_2` = ChatGPT):

1. Pick an opaque anchor value (e.g. a UUID or `claude-desktop-01`). It is an **instance binding, not an auth secret** (local config).
2. Set it in the Desktop MCP server config env block alongside `ACCESS_CLIENT_ID`:
   `"env": { "ACCESS_CLIENT_ID": "external_1", "ACCESS_ADAPTER_ANCHOR": "<anchor>" }`
3. Bind the same value in `governance.db`: in `client_topology.local.json` give the client a `{ "binding_kind": "process_anchor", "binding_value": "<anchor>", "status": "active" }` binding (replacing any transitional `ip_allowlist ::1` row), then `python -m Gepetto.MK.governance apply-topology`.

The anchor in the Desktop config and the `process_anchor` binding must match exactly, or resolution fails (`BINDING_MISMATCH`). Internal clients need no anchor (they present a request IP over HTTP).

### Golden Path: ChatGPT tunnel (external_2, BL-087)

ChatGPT reaches Gepetto's stdio MCP adapter over OpenAI's Secure MCP Tunnel as `external_2` (same manifest-driven 15-tool projection as `external_1` = Claude). The tunnel-client + its start/stop tooling live self-contained and **gitignored** in `Gepetto/EC/Tools/OpenAITunnelclient/`.

**Start / status / stop (manual, machine-local):**
- Start (hidden/background): double-click `start_tunnel.vbs` (or `start_tunnel.cmd` for a visible window).
- Status: `status_tunnel.cmd` (running? + last log lines). Stop: `stop_tunnel.cmd` (tree-kills tunnel + its child adapter).
- Credentials live in `tunnel.env` (machine-local): `CONTROL_PLANE_API_KEY` + `CONTROL_PLANE_TUNNEL_ID`. Never committed.
- **Order matters:** start the tunnel FIRST, then create the ChatGPT connector — the connector fetches the tool list once at creation; Refresh does NOT re-pull it. New Gepetto tools require recreating the connector. Only chats opened AFTER connector start see the tools. `--mcp.command` needs a **forward-slash** path.

**Security fence:** the connector runs **No-Authentication** — safe ONLY because the OpenAI workspace is solo (single user). Gepetto's own gate (anchor + `check_access`) is the real protection. If the workspace ever becomes shared, No-Auth is insufficient → migrate to OAuth (downstream BL).

**Concurrency:** governance approvals are concurrency-safe as of **BL-095** (v1.95.0) — parallel governed writes across clients (external_1 / external_2 / internal_*) are supported; pending requests coexist in the approval hub and are independently approvable. (Separately, running both Desktop apps hot in developer mode has shown local OS resource strain / orphaned processes — the OpenAI-tunnel ↔ Anthropic-stdio conflict, BL-095 §7, out of Gepetto scope — under investigation, external to Gepetto.)

**Provisioning after a governance rebuild (post-BL-079, fully automatic):** `python -m Gepetto.MK.governance apply-topology` restores the complete roster — identity, bindings, workspace_root, display_name, description, visibility from `client_topology.local.json`; authz + approval grants from `authz_manifest.json`. Approval posture on rebuild: read/write revoked to 0/0 for ALL clients (deliberate fail-safe — re-grant via UI). No manual CLI recipe needed; the semantic export/boot gates (C1/C2/C3) verify live==reconstruction continuously.

### Golden Path: Run Tests

```powershell
cd D:\Lab
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -v --basetemp=D:\Temp\pytest-gepetto
```

### Golden Path: Deploy to Spark (Device-Agent Channel, BL-029)

```powershell
# Build a versioned bundle (repo = single source; binding in
# Gepetto/EC/device_agents/deployment_targets.local.yaml, gitignored)
cd D:\Lab; $env:PYTHONPATH="D:\Lab"
uv run --locked python -m Gepetto.EC.device_agents.deploy build --target-type dgx_spark --output bundle.tar.gz [--bundle-version YYYY.MM.DD.N]

# Deploy (non-interactive; requires the 3 NOPASSWD systemctl rules on the device)
uv run --locked python -m Gepetto.EC.device_agents.deploy deploy --target spark --bundle bundle.tar.gz

# Verify
curl http://192.168.50.151:8000/info    # release_id / versions / identity
```

Rollback = redeploy the previous bundle (bidirectional flip; `previous` symlink on device). Agent-code changes require a `__version__` bump in `app/__init__.py`. Lock refresh: clean venv on the target class (D-9v2 in the BL-029 concept), never `pip freeze` of a live venv. First-time device setup: `bootstrap --target <name> --bundle <b>` (interactive; free port 8000 first). **sudo over ssh always needs `-t`** (`ssh -t gepetto@spark-509a "sudo systemctl ..."`) — without a TTY, sudo fails half-silently and the command never runs.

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
| Device Agent (EC/device_agents) | v1.0.2 | Production (live on spark-509a, Python 3.14.6/uv) | `Gepetto/EC/device_agents/FACT_SHEET.md` |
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

Runtime profiles (vLLM, TensorRT) are defined in YAML specs under `Gepetto/EC/device_agents/targets/dgx_spark/specs/`. Profile details change frequently with container/runtime updates.

**Source of Truth for model/runtime data:** S0 Registry DB (`EC/registry/data/registry.db`). Agent Specs generated from Registry.
**Source of Truth for Spark deployment scripts:** `Gepetto/EC/device_agents/targets/dgx_spark/scripts/*.sh` (deployed to device via the device-agent bundle channel, BL-029)
**Source of Truth for runtime capabilities:** Capability Store (`~/.cache/gepetto/capabilities/capability_store.json`)
**Source of Truth for tool declaration (what LLMs see):** Tool Capability Manifest (`Gepetto/EC/contracts/capability_manifest.py`) — neutral owner of tool name/description/param-schema; MCP + Worker projections read from it, HTTP parity-guarded (BL-090). Distinct from the runtime Capability Store above.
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

Sections: Premises → Context → IST (frozen ground truth) → Design → Decisions → Affected Files → Work Packages → Testing → Deferred → Handoff.

**Premises (mandatory):** AI-for-AI (token-efficient, extremely precise — no prose for human auditors); cold-start contract (a zero-memory chat implements from the doc alone — IST frozen in the doc, decisions closed in the doc); scope renegotiable (no rigid not-in-scope list). **No Risks/Fallback sections** — generic risk is understood; concrete safeguards live in the relevant AP.

**Work Packages:** AP-0 = branch; **penultimate AP = Findings Collector** (triage finds during implementation — small fixes here, large → existing backlog item or new BL); last AP = docs + merge. Each AP = one commit (Conventional Commits), Golden-Path green before commit.

**Handoff = cold-start contract:** what's decided (don't reopen) · what's frozen (don't re-scan) · what's open · what's next · baseline · reference files.

### Fact Sheet Rules (Summary)

- Audience: LLMs, not humans
- Max 500 lines
- Tables > Prose
- Every example = runnable code
- Every endpoint = request + response
- If not machine-actionable → delete it

### V1.4 Header (Summary)

Required for all Code/Config/Spec/Test files. Key fields: `Header_Standard`, `Component`, `FilePath`, `Calls`, `DependsOn`. Component pattern: `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$`. **DependsOn** uses two-tier β+ grammar (BL-115): pip/npm/nuget versionless (pyproject.toml + uv.lock own truth); service `<name>[@<constraint>]` for functional runtime requirements. Full spec: `workspace/Header_Template.md`.

---

## 6. Others

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **4631 passed + 21 skipped standard-env** · **4634 passed + 18 skipped Admin-PowerShell** (beide gemessen 2026-07-25 nach BL-052 W5 AP-2a + Nachzug; identische Sammlung 4652, die Differenz sind 3 admin-abhängige Skips; davon 1581 in `tests/e3`) auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests + Gepetto/MK + Gepetto/tests + tests/e3` (Pfad korrigiert 2026-07-24: `tests/e3` fehlte seit S1 im Golden-Path-Befehl — Läufe ohne diesen Teil liefern ~3070 und sind KEIN gültiges Commit-Gate). Durable principle: **Tests grün != Live-System grün** — maschinerie-berührende BLs brauchen Live-Smoke als echtes Merge-Gate. Hinweis: Full-Suite scheiterte außerhalb Admin-Rechten am Temp-Cleanup von `C:\Temp\pytest-gepetto` (WinError 5). **Behoben 2026-07-25:** Basetemp auf `D:\Temp\pytest-gepetto` / `D:\Temp\pytest-scoped` umgezogen (längenneutral, MAX_PATH bleibt gewahrt; `C:\Temp` manuell geräumt). **Voraussetzung: `D:\Temp` muss existieren** — pytest legt das basetemp an, aber nicht dessen Elternverzeichnis; fehlt `D:\Temp`, scheitern alle ~1673 tmp_path-Tests mit `FileNotFoundError: [WinError 3]` (einmalig: `New-Item -ItemType Directory -Force D:\Temp`). Ursache war eine ACL-Sperre aus gemischten elevated/standard-Läufen, verdeckt durch `-ErrorAction SilentlyContinue` im Cleanup — der verschluckte Fehler tauchte erst als hunderte PermissionError-Setup-Fehler wieder auf. Cleanup scheitert jetzt laut. **Privilegtrennung (Operator-Ruling 2026-07-25):** Executors bekommen keine Admin-Rechte und laufen standard auf eigenen Basetemps (`D:\Temp\pytest-exec`, `D:\Temp\pytest-scoped`); `D:\Temp\pytest-gepetto` gehört exklusiv dem elevated Gate-Lauf. Damit ist die ACL-Sperre strukturell ausgeschlossen statt manuell geräumt. OFFEN bleibt nur, WELCHE 3 Tests Admin-Rechte brauchen (std 21 skips vs admin 18) — `-rs` beim nächsten Lauf beantwortet es.


### Backlog

**Document:** `workspace/BacklogMaster.md`.
**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.
