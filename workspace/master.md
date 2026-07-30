# Gepetto OS — Master Orientation

**Version:** v2.6.0
**Date:** 2026-07-29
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

**Temporal Scope:** bootstrap artifact for manual + LLM-assisted operation; superseded later by Epoptis, CORDIS, and agent curation.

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

**Current role assignment (2026-07-29):** Operator = Mirko · Architecture Lead / PM ("Lead") = Claude (Chat) · Triangle Review = ChatGPT + Gemini + Operator · Executor = Claude Code (Windows-CC / Spark-CC; Codex available). The process below names roles only — every role is reassignable; a change edits this line, never the process.

### Development Lifecycle

| Step | Activity | Who | Output |
|------|----------|-----|--------|
| **0. Handoff** | Architecture Lead maintains the active concept/handoff with IST, decisions, open questions, and relevant files | Lead + Operator | Handoff artifact |
| **1. Bootstrap** | Architecture Lead reads master.md first, then phase documents and live status | Lead | Context established |
| **2. Scope** | Decide what is built, what is excluded, and which decisions are operator-owned | Operator + Lead | Scope agreement |
| **2b. Gate** | Concept Justification Gate (see below). ≥1 concrete, evidenced YES required. | Lead | Gate result |
| **3. IST + Concept** | Executor performs repository/device IST under a bounded work-order; the Lead synthesizes the development concept per `DevelopmentconceptMaster.md`. Concept remains a chat artifact until approved. | Lead + Executor | Concept artifact v0.1 |
| **4. Triangle Review** | The Lead owns the proposal; the Triangle Review (two AI reviewers + operator as HI) challenges it independently. The PM/Lead is never a Triangle reviewer of its own proposal. The operator decides. | Triangle Review | Concept vN (APPROVED) |
| **4b. Coding Invariants Check** | Check the approved concept against `Coding_Invariants.md`; gaps are folded into the relevant AP, unresolved trade-offs require operator acceptance. | Lead drafts, Operator accepts | Concept adjustments (if any) |
| **4c. Governance Process Check** | Check the approved concept against `Governance_Process.md` when identity, trust, approval, workspace boundary, UI governance state, or lifecycle is touched. | Lead drafts, Operator accepts | Concept adjustments (if any) |
| **5. Persist** | The Lead writes the approved version to `workspace/`; the operator owns branch creation and every git operation. | Lead + Operator | WP file in repo + branch |
| **6. Execute** | Per AP: Lead work-order → Executor IST/implementation/tests → Lead review → Operator commit. | Lead + Executor + Operator | Commits on feature branch |
| **7. Verify** | E2E smoke test on target environment | Operator | Tests passed |
| **8. Close** | The Lead updates docs/handoff and supplies commands; the operator merges and tags. | Lead + Operator | Merged + tagged + handoff |

### Justification Gate (Step 2b)

| # | Before investing in IST + Concept, answer: |
|---|---------------------------------------------|
| 1 | Does it **simplify** architecture? (fewer components, interfaces, data flows) |
| 2 | Does it **eliminate** complexity — or just relocate it? |
| 3 | Does it **unblock** a concrete downstream WP? (name it) |
| 4 | Does it **fix** a demonstrated problem? (cite evidence) |
| 5 | Does it **resolve** a specific Target Architecture mismatch? (§ ref) |

≥1 strong YES (concrete, evidenced, falsifiable) → PASS. Otherwise → PARTIAL / WEAK / FAIL. Self-assessed; the operator intervenes if contested.

**Lifecycle Rules:**

- **Artifact-first:** Concepts live as chat artifacts until Triangle-approved. Only the final approved version (all open questions closed) is persisted to the repo — its §9 Handoff persists with it. **Work Orders and any standalone (session-to-session) handoff are chat `.md` artifacts only, never written to the repo** (they exist to be copied).
- **Work Packages (APs):** Every concept is split into APs (AP-0 = branch, AP-1..n = implementation, AP-last = docs/merge). APs are token-safe — a chat can be interrupted after any completed AP.
- **Commit Gate (per AP):** T1 Impact Gate green. Every Work Order names the changed surface, direct/transitive consumers, semantic sentinels, and any T2/T3 trigger. New/scoped tests alone are never a commit gate; unclassified impact escalates to T3. A new or materially extended contract must name its production consumer; adding/removing/changing fields, states, refusal conditions, or hash inputs is material. Producer/fixture/contract tests alone never prove executable capability.

| Gate | Content | Required |
|---|---|---|
| **T0 Focused** | changed/new tests | executor inner loop |
| **T1 Impact** | all deterministically affected tests + explicit semantic sentinels | every AP commit |
| **T2 Domain** | complete suite of the semantic owner | domain-contract changes and planned AP-block checkpoints |
| **T3 Full** | Golden Path suite | cross-domain/global infrastructure; dependency, config, global-fixture, import/re-export changes; uncertain impact; conflict resolution; T1 ≥60% of full suite; WP merge/tag |

T3 remains the integration oracle. Until BL-118 automates selection, the Architecture Lead declares T1/T2 explicitly in each Work Order; selection must fail closed to T3.

**BL-052 W5 gate policy:** one versioned file-to-gate mapping for `CORE`, `RUNTIME`, `CONTRACT`, `WORKFLOW`, `LEGACY`, and `STAGE_CLOSE`. Executor affected-gate selection is derived only from that mapping; every file carries a decided gate (R5 resolved the last two defaults — no unresolved default remains). **Actual selection economy:** a change touching only mapped test files narrows to their gates; **any** change under `Gepetto/E3/llmac/**` fails closed to all six — no file-level production narrowing exists, and building it is BL-118 work. During an uncommitted AP, run T0 plus mapped affected groups. `LEGACY` runs when touched and at W5 close; `STAGE_CLOSE` runs when the mapping or its runner changes, and at W5 close. **Elevated, non-duplicating:** at **W5 close** run all six LLMAC groups on `D:\Temp\pytest-gepetto`; at **WP merge and tag** run the global T3 Golden Path only, which already collects `tests\e3`. Commands: §3 "Golden Path: LLMAC Gates". No parallel handwritten selection list is allowed.
- **AP granularity:** APs must be small enough to be implemented in 1–2 AI responses. If more, split further.
- **Token limits:** If a chat approaches token limits, the current AP must be completed and a handoff created before starting a new chat.
- **Breakout Sessions:** If an AP is blocked by a side question requiring its own analysis cycle, open a breakout session in a separate chat. Naming: parent WP + `x` suffix (3.3ax, 3.3bx). Closed only when result is integrated back.
- **Scope Escalation:** Executors may fix syntax and clearly mechanical errors within the work-order fence. Conceptual or cross-boundary changes return to the Lead; operator-impacting decisions require the operator.
- **Closeout AP:** last AP before docs/merge; grab-bag for orphan bugs surfaced during the WP that no BL owns and are too small for their own BL. Deliberate exception to 'AP-scope follows the disease' — bundles *unrelated* finds by admin economy, not one disease; label it grab-bag, never a disease-AP. **Ceiling (critical):** a find exceeding one AP or needing design work → own BL, not closeout — else the slot magnets scope-creep and re-imports the overhead it avoids. Stray-find cascade: (1) existing BL owns → andock there; (2) in-flight AP touches the same file/disease → fix inline; (3) big enough → own BL; (4) else → closeout. Sequence: original APs → closeout → docs/merge; pairs with branch-end Live-Smoke (surfaces orphans → closeout fixes → re-smoke → merge).
- **Git:** The Lead provides ready-to-execute git commands. The operator executes all commits. Feature branch for complex WPs. `--no-verify` on working commits, **not on merges into `master`** — test execution is explicitly covered in AP-N. Message format per §Commit Conventions.

### Roles

| Role | Function |
|------|----------|
| **Operator** (HI) | Final authority; all git operations; operator decisions; target-environment testing; Architect↔Executor copy-channel where direct access is inefficient. |
| **Architecture Lead / PM** | Scope, sequencing, concepts, cross-document consistency, AP cuts, work-orders, architecture decisions, Executor review, status/handoff maintenance, and ready-to-run git commands. May edit approved documentation through Gepetto Access; does not commit. |
| **Triangle Review** | Two AI reviewers + operator (HI) over every PM proposal: independent architecture edge, assumption challenge, hard-to-reverse decisions, targeted dissent. The PM never reviews the PM's own proposal. |
| **Executor** | Repository/device IST, implementation (*how*), tests, and evidence-backed report. IST-first; never commits. One default terminal executor; an independent read-only analyst/reviewer may be assigned in parallel. |

### Architect / Executor Protocol

- **Split:** Architect owns *what+why* (order + constraints + acceptance + scope fences) **and** review. Executor owns *how* (impl + tests). The operator commits.
- **Work-order shape:** role+constraints fence → IST-first ("code wins over the brief") → home/scope → rules → acceptance → report-back incl. ready-to-run `git add` + `git commit --no-verify` (single-line message per §Commit Conventions). Executor never commits. **Hard size cap ≤ 5 KiB** (Claude Code terminal limit) — over budget → split the AP, never shrink precision.
- **Review-placement invariant:** reviewing instance ≠ implementing instance. Claude Code implements → review sits in Chat (or Codex post-review); never self-review in the same session. Mechanical refactors may skip the second eye; behaviour-risk / ARCH-CROSS may not.
- **Test execution ownership:** Executors run T0/T1/T2 at standard privilege on `D:\Temp\pytest-scoped` / `D:\Temp\pytest-exec`. The operator runs T3 independently in elevated PowerShell and owns `D:\Temp\pytest-gepetto` exclusively. **Trailing-T3 rule (2026-07-29):** where an AP gate requires T3, a fully green T1 permits committing with T3 run trailing; the T3 result must be reported before the next AP starts; a red trailing T3 halts everything and is fixed forward. Executors get no admin rights (operator ruling 2026-07-25); privilege levels never share a basetemp (WinError 5).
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
| Web research (best practices, specs, alternatives) | Research AIs (any capable model) | Lead defines the question; primary sources first |
| Repository/device IST · implementation · heavy repo/data analysis | Executor | IST-first; evidence and exact paths reported to the Lead; Lead reviews |
| Reasoning, concept, sequencing, Triangle authoring | Lead | Architecture-lead responsibility |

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
- **Guidance before Authorization (assessment scope):** no subject snapshot hashed without per-combination harvest (model card / vendor playbook / container-docs scan / known-issues), each FOUND or ABSENT_VERIFIED. For BL-052, runtime-wide harvest completes before column opening and model-specific harvest completes before the cell's maintenance window; JIT changes timing, never duty, and consumes no device time. Divergence from vendor recipe = labeled out-of-vendor-spec at authoring. (Concept §3.2. Manual harvest = W2 output `BL-052_W2_Runtime_Capability_Matrix_Spark.md`, produced during BL-052A-S1 2026-07-21. Its automation — auto-crawl deployment-conditions on acquisition + W5-contract/W6-generator REFUSE profiles lacking a versioned harvest record (operator ruling 2026-07-21) — folds into W5/W6; auto-crawl-on-download deferred per Framework §5. BL-117 dissolved 2026-07-21 as a mis-numbered child BL; number stays burned, index deletion ≠ ID free.)
- **BL IDs:** next-free = highest EVER used + 1 (closed IDs live on in git tags; index deletion ≠ ID free). Highest used: BL-119.
- **Runbook dry-run duty:** operator runbooks get one end-to-end dry cycle against the real CLI (fake endpoint ok) BEFORE a maintenance window.
- **Config defaults need real smoke:** shim-tested logic ≠ tested configuration; every connection/path default fires once against reality before operator use.
- **Terminal labels in runbooks:** never collide with project taxonomy (W#/S# reserved) — use WIN-CMD / WIN-TUNNEL / SPARK style.

### Definition of Done (per Work Package)

- All APs complete (implemented, committed, checks pass)
- Smoke test on target environment
- Section 6 of this doc updated
- Git commands provided to the operator for commit + tag
- Triangle Review sign-off
- Handoff created for next chat

---

## Current Status & Strategic Sequence

**Active WP:** **BL-052 — Local Model Assessment and Runtime Renewal Program** on `feature/bl-052-campaign`. Framework SSOT: `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` **v1.5** (I1–I13). **W5 is DONE-SPARK and G3-Spark is HELD** (operator ruling 2026-07-28): R1–R5, AP-F, AP-Fx and AP-Fx-C1 are complete, no W5 live start occurred or is permitted, and no further W5 production slice remains. R4 landed the first production consumer of Profile + Resolved Launch: vLLM replay binding → versioned FC observation (legacy-v1 / v2) → D21 as the sole normative FC evaluator → assessment outcome. R5 then made that path executable and reconciled ownership: shared v1 vocabularies moved to neutral owners, the probe specification split from the run driver, and `assess-replay` exposes the consumer as a read-only operator command over real S1 evidence. Binding semantics: `carried_by` is observation metadata over `content` / `reasoning` / `both` / `neither`, never a PASS criterion; a legacy record without call detail is `INDETERMINATE / INSUFFICIENT_EVIDENCE`; attribution separates mechanism axes from identity axes (device read only from `device_state_at_start.device_id`), so historical equivalence stays `NOT_ASSERTED` while any identity axis is unmatched; an unevaluable FC pair is `HARNESS_DEFECT`, not a silent completion. AP-Fx ruled `profile_v1.py` a **coherent large contract carrying local debt only** — no Profile split and no refactor BL; its two bounded ownership leaks (Applicability matching, activation-target drift) were closed by AP-Fx-C1. **W6-A DONE (2026-07-29, tag `bl-052-w6a-done`)** — render semantics slice delivered per `workspace/BL-052_W6-A_Concept.md` v1.1: EC-owned renderer instrument (`Gepetto/EC/launch/`, stdlib-only, import-law-tested; first E³→EC dependency), E³ adapter + `RenderedLaunchV1` assembly (six-gated), `generate-launch`/`verify-launch` CLI over a SCENARIO input built from real S1 values; renderer capability CLOSED per I13, `RenderedLaunchV1` consumer-pending → W6-B projector; W8 acceptance gate recorded (first authorized cell renders through the W6 path); close evidence: six-gate 6,776+23, EC estate 235, T3 10,081+24, operator E2E smoke incl. tamper check. **W6 DONE (2026-07-29, tag `bl-052-w6-done`)** — the vLLM assessment projection capability is delivered end to end: `generate-launch` → RenderedLaunchV1 (COMMAND_READY) → `project-launch` → generated Bash script + LaunchScriptProjectionV1 (SCRIPT_READY) → `verify-launch` — production CLIs, byte-deterministic, operator-smoked incl. overwrite refusal and tamper detection; concepts `workspace/BL-052_W6-A_Concept.md` + `workspace/BL-052_W6-B_Concept.md`. Open by design: `EXECUTABLE_VERIFIED` + real-record compatibility = W8 acceptance gates; `launch_script_projection_v1` fence DUE_W8_OR_W11; TRT render slice → W8 TRT prep; spec projection → W11. **S2a CLOSED (2026-07-30, tag `bl-052a-s2a-done`)** — the persistence foundation per `workspace/BL-052A-S2a_Concept_Persistence_Foundation.md`: an append-only event ledger (`Gepetto/E3/llmac/ledger/`, 7 event classes, two-digest identity, per-mode SQLite authorizer, 8 projections + effective views), W5 transport and gate-bundle/overlay ingestion, the I9 catalog mechanism, the I11 descriptor/observation chain with a live pre-launch gate, the I10 backup contract (watermark, staged publication, six integrity checks) docked into `Gepetto.persistence` as DB `llmac`, the read cutover from files to ledger, and an acceptance demonstration that required no new code. Live state: **310 events, 8/8 projection parity, both evidence roots ZERO UNACCOUNTED, watermark 310/310 CLEAN**. **G4 is NOT closed** — a foundation does not certify itself campaign-ready; G4 closes in S2b behind a real campaign-path consumer. Carried forward to S2b: Campaign Cell / Hypothesis / Window Handoff persistence, the four schema-shaped signal gaps (concept §3.10), and retention execution (F-1). **Next = S2b consumer slice** (fresh IST work order first); the pulled-forward W11 generator slice follows. No new LLM starts before W8.
**Sequence:** W0–W4 DONE → S1 CLOSED → **W5 DONE-SPARK (G3-Spark HELD)** → **W6 DONE** → **S2a CLOSED** → **S2b (consumer-bound G4)** → S3-A → W8 vLLM Visit A → S3-B → W8 vLLM Visit B → W8 TRT Visit A/B → W8 SGLang Visit A/B → W9–W11. **All other BLs postponed** (operator ruling 2026-07-19).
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

Global T3 / elevated operator integration oracle:

```powershell
cd D:\Lab
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q --basetemp=D:\Temp\pytest-gepetto
```

### Golden Path: LLMAC Gates (BL-052 W5)

Single owner: `tests/e3/gates.py`; runner: `tools/e3-gates.ps1`.

```powershell
cd D:\Lab
.\tools\e3-gates.ps1 -Gate CONTRACT
.\tools\e3-gates.ps1 -Gate CONTRACT,WORKFLOW
.\tools\e3-gates.ps1 -Changed path1,path2   # array; never one string built with -join ','
.\tools\e3-gates.ps1 -All -BaseTemp D:\Temp\pytest-exec
uv run --locked python tests\e3\gates.py --check
```

Executor basetemp: `pytest-scoped` or `pytest-exec`. W5 close: all six on `pytest-gepetto`; WP merge/tag: global T3 only.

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
| E³ LLMAC Ledger (E3/llmac/ledger) | v1.0.0 | Active (S2a foundation closed; G4 open → S2b) | `Gepetto/E3/llmac/FACT_SHEET.md` |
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

**Work Packages:** AP-0 = branch; **penultimate AP = Findings Collector** (triage finds during implementation — small fixes here, large → existing backlog item or new BL); last AP = docs + merge. Each AP = one commit (Conventional Commits), T1 Impact green before commit; T2/T3 when §2 triggers.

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

**Test Baseline:** Current E3 collection: **71 mapped files (2026-07-30, S2a AP-D)** — CORE 801 · RUNTIME 517 · CONTRACT 3,695 · WORKFLOW 1,124 · LEGACY 1,152 · STAGE_CLOSE 444; latest executed six-gate run **7,710 passed + 23 skipped**; EC/launch estate 502. Full suite (executor, standard privilege): **11,283 passed + 27 skipped (2026-07-30, S2a AP-D)**. Latest elevated T3: **11,286 passed + 24 skipped (2026-07-30)** — the privilege delta is admin-only cases, not drift. Grouped gates follow §2; executor basetemps are `pytest-scoped` / `pytest-exec`, elevated operator owns `pytest-gepetto`. **Tests green != live system green.**

**Parallel execution (T-OPT, adopted 2026-07-30):** both §3 selections may be run under xdist. Same selections, same counts — `workspace/T-OPT_Report.md` holds the equality proof (serial and parallel measured at one snapshot, identical passed/skipped). *2026-07-30 addendum: `pytest-xdist` is a locked dev dependency (`uv add --dev`); the earlier ephemeral `--with pytest-xdist` form is superseded — plain `--locked` now carries it, version-pinned.*

```powershell
# six gates, parallel — path array generated from the single mapping
$paths = @(& uv run --locked python tests\e3\gates.py --all)
uv run --locked python -m pytest @paths -q -n auto --basetemp=D:\Temp\pytest-exec

# full suite, parallel
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q -n auto --basetemp=D:\Temp\pytest-exec
```

A count mismatch under `-n auto` is a finding, not a retry: fall back to serial, report both counts and the differing test-ids.

**Test discipline (executor, standing):** run the affected estate only while iterating; run the six gates and the full suite **once**, at the end of the AP, and report wall-times with the counts. Repeated full runs mid-AP buy no information and cost the slice's wall-clock.

### Backlog

**Document:** `workspace/BacklogMaster.md`.
**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.
