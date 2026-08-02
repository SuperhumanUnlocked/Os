# Gepetto OS — Master Orientation

**Version:** v2.7.0
**Date:** 2026-07-31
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
- Current Status and §6 are volatile; §§0–5 are otherwise stable.

**Temporal Scope:** bootstrap artifact for manual + LLM-assisted operation; superseded later by Epoptis, CORDIS, and agent curation.

---

## 1. Project Vision & Scope

**Gepetto OS** is a distributed AI ecosystem running on NVIDIA DGX Spark (ARM64, 128GB unified memory) with Windows development coordination.

**Components:** Worker Bees (local LLM instances), Queens (cloud AIs: ChatGPT, Claude), CORDIS (knowledge base), Gateway (auth/governance), Access Service (filesystem governance), Router vNext (LLM routing), UI (Gepetto Workbench).

**Target Architecture:** See `workspace/Target_Architecture.md` (v1.3) for the formal domain model (7 domains: CORDIS, M², MK, E³, Epoptis, Kalliope, EC). The Target Architecture is the system's constitution — every development concept must validate against it as a final quality gate.

**Coding Invariants:** See `workspace/Coding_Invariants.md` (v1.0) — ten code-level rules across every domain. Checked at Lifecycle Step 4b (see §2).

**Governance Process:** See `workspace/Governance_Process.md` (v3.0) — normative governance contract (SSOT, UI as Intent Surface + Read-Only Consumer, Encapsulation Boundary + DTO Mandate, Lifecycle Discipline, Workflow Order by Client Type). Checked at Lifecycle Step 4c (see §2).

**Phase 4 Strategic Framework:** See `workspace/Phase4_Strategic_Framework.md` (v0.5) for the Cognitive Architecture — Dual-Node Context Separation strategy. Covers second compute node (ProArt P16), memory/context management, and Architect/Executor protocol.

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

**BL-052 W5 gate policy:** one versioned file-to-gate mapping for `CORE`, `RUNTIME`, `CONTRACT`, `LEGACY`, and `STAGE_CLOSE` (`WORKFLOW` retired 2026-07-31 in S2b AP-6c; its nine files moved to `CONTRACT`). Executor affected-gate selection is derived only from that mapping; every file carries a decided gate (R5 resolved the last two defaults — no unresolved default remains). **Actual selection economy:** a change touching only mapped test files narrows to their gates; **any** change under `Gepetto/E3/llmac/**` fails closed to all five — no file-level production narrowing exists, and building it is BL-118 work. During an uncommitted AP, run T0 plus mapped affected groups. `LEGACY` runs when touched and at W5 close; `STAGE_CLOSE` runs when the mapping or its runner changes, and at W5 close. **Elevated, non-duplicating:** at **slice close** run all five LLMAC groups on `D:\Temp\pytest-gepetto`; at **WP merge and tag** run the global T3 Golden Path only, which already collects `tests\e3`. Commands: §3 "Golden Path: Tests". No parallel handwritten selection list is allowed.
- **AP granularity:** APs must be small enough to be implemented in 1–2 AI responses. If more, split further.
- **Token limits:** If a chat approaches token limits, the current AP must be completed and a handoff created before starting a new chat.
- **Breakout Sessions:** If an AP is blocked by a side question requiring its own analysis cycle, open a breakout session in a separate chat. Naming: parent WP + `x` suffix (3.3ax, 3.3bx). Closed only when result is integrated back.
- **Scope Escalation:** Executors may fix syntax and clearly mechanical errors within the work-order fence. Conceptual or cross-boundary changes return to the Lead; operator-impacting decisions require the operator.
- **Closeout AP:** penultimate AP for orphan fixes that no BL owns and require neither design nor more than one AP. Route: existing BL → andock; same active disease/file → fix inline; larger/design work → own BL; otherwise closeout. Sequence: implementation → closeout → live smoke → docs/merge.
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
- **Body:** normally none. Never restate the diff, files, functions, or test totals. Allow 2–3 lines only for a diff-invisible ruling, overruled review point, or accepted trade-off not recorded elsewhere.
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
- **Guidance before Authorization (assessment):** before hashing a subject snapshot, each model/runtime combination needs a versioned harvest covering model card, vendor playbook, container docs, and known issues; each source = FOUND or ABSENT_VERIFIED. Runtime-wide harvest precedes column opening; model-specific harvest precedes its maintenance window. JIT changes timing, never duty. Label vendor-recipe divergence OUT_OF_VENDOR_SPEC. Governing detail: framework §5, concept §3.2, and `workspace/BL-052_W2_Runtime_Capability_Matrix_Spark.md`.
- **BL IDs:** next-free = highest EVER used + 1; deletion never frees an ID. Highest used: BL-120.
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

**Active WP:** **BL-052 — Local Model Assessment and Runtime Renewal Program** · branch `feature/bl-052-campaign` · framework SSOT `workspace/BL-052_Framework_Assessment_Runtime_Renewal.md` v1.5 (I1–I13).

| Slice | Current truth |
|---|---|
| W5 | DONE-SPARK; G3-Spark HELD; no W5 live start permitted. `assess-replay` is the read-only consumer over real S1 evidence. |
| W6 | DONE (`bl-052-w6-done`): `generate-launch` → render → `project-launch` → `verify-launch`. `EXECUTABLE_VERIFIED` and real-record compatibility remain W8 gates. Concepts: `workspace/BL-052_W6-A_Concept.md`, `workspace/BL-052_W6-B_Concept.md`. |
| S2a | CLOSED (`bl-052a-s2a-done`): append-only LLMAC ledger, projections/effective views, ingestion, catalog, pre-launch gate, backup, read cutover. Live: 310 events; 8/8 parity; both evidence roots ZERO UNACCOUNTED; watermark 310/310 CLEAN. G4 remains open. |
| S2b | CLOSED (`bl-052a-s2b-done`): campaign command lifecycle in the ledger, seven record classes + projections, launch admission with dual admissibility, full window saga with orphan trichotomy, strict catalog admission, chaos suite. **G4 CLOSED** — admission COMPUTATION and fail-closed handover are proven; start ENFORCEMENT stays `DUE_W8`. Live: ledger 318 events, watermark CLEAN; the acceptance sealed one `BLOCKED_EVIDENCE` column, admitted one operator-authorized candidate, and REFUSED a well-formed cell with zero domain events. `WORKFLOW` gate retired (six→five). Concept: `workspace/BL-052A-S2b_Concept_Consumer_Slice.md`. |
| Baseline collapse | CLOSED: corrective slice between S2b and S3-A. Migrations 001–008 replaced by one baseline; `PRAGMA writable_schema` gone from the codebase, not just from future migrations. Admitted event classes moved from an enumerating CHECK into a table with a foreign key that is proven to fire; 17 → 15 classes, the two producerless ones retired outright — neither the code registry nor the baseline seed declares them. Silent projection drop closed (an event could commit with no projection row and no error); ledger error taxonomy split from business refusals across writer, window saga and runner; one owner for command termination. Restore now gates on schema lineage — epoch, migration version, projection version — with a zero-byte guarantee on refusal. Pre-collapse ledger, backups and `llmac-evidence/` retired; `harvest/` preserved. Concept: `workspace/BL-052A_Concept_Ledger_Baseline_Collapse.md`. |
| Next | S3-A implementation — concept approved (`workspace/BL-052A-S3a_Concept_Qualification_Runner.md`), 23 packages in six phases (numbering runs to AP-19 with AP-1 vacant). **Phase 0 CLOSED**: five behaviour-preserving packages; `ledger/projector.py` 1144 → 932 with one responsibility, `ledger/projection_rebuild.py` (230) and `ledger/digests.py` (45) carved out, `events.py` 921 → 887, not split. **Phase 1 CLOSED**: AP-1 was cancelled after its premises were falsified; AP-2 landed payload-only with no migration; AP-2b/AP-2c removed dissolved PRP snapshots, the obsolete device capture and transfer scan, and five rc22 records. The AP-3 obligation-profile contract is agreed but deferred until after the first qualification pilot because no closed harvest basis exists. **AP-4 qualification-plan read-only probe is next.** Harvest authoring stays MANUAL (framework ruling 2026-07-31). No new LLM starts before W8. |

**Sequence:** W0–W4 → S1 → W5 (G3-Spark HELD) → W6 → S2a → S2b (G4 closed: computation; ENFORCEMENT DUE_W8) → W2 refresh → baseline collapse → **S3-A (active)** → W8 vLLM Visit A (**pilot**) → S3-B → W8 vLLM Visit B → W8 TRT → W8 SGLang → W9 → W10 → W11. **Spark (`internal_2`) only; ProArt P16 (`internal_1`) out of scope, prerequisite BL-036** (operator ruling 2026-08-01) — but built hardware-open. Mechanics and gates in the framework §4.

### Last Completed (3)

| BL | Date | Summary |
|----|------|---------|
| BL-115 | 2026-07-14 | CLOSED: V1.4 `DependsOn` β+ policy and header sweep. Tag `bl-115-depends-on-beta`; concept `Finished/BL-115_Concept_DependsOn_Header_Policy.md`. |
| BL-114 | 2026-07-14 | WITHDRAWN after pilot: Granian gave no latency gain and added ~40 MB/service; uvicorn retained. Kept launcher fix, benchmark harness, and psutil. Tag `bl-114-withdrawn`; concept `Finished/BL-114_Concept_Granian_Adoption.md`. |
| BL-111 | 2026-07-14 | CLOSED: Spark moved to Python 3.14.6 and uv/`uv.lock`; deploy uses `uv sync --locked --no-build`, with guarded uvloop fallback. Tag `bl-111-spark-interpreter-uv`; concept `Finished/BL-111_Concept_Spark_Interpreter_uv.md`. |
Reference: `BacklogMaster.md` (Cluster + Detail Cards) — everything there is parked until pulled. The strategic sequence lives only in master.md.

---

## 3. Repo Map & Golden Paths

### Repository

| Repo | Local Path | Remote | Branch | Content |
|------|-----------|--------|--------|---------|
| Main | `D:\Lab` | `origin/master` | `master` | Design docs, specs (`workspace/`), Gepetto application code (`Gepetto/`: EC, M2, MK, config) — incl. Device Agents (`Gepetto/EC/device_agents/`) |

**Repo boundary:** `D:\Lab` is the repo root; `D:\Lab\Gepetto` is the package subtree. The former Spark repo is archived in `Z_Archiv`.

### Key Directories

| Path | Purpose |
|------|---------|
| `D:\Lab\Gepetto\Epoptis\assessment\` | LLM Assessment Center — first Epoptis resident |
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

### Golden Path: Tests

§2 owns test triggers; this section is the only command source. `pytest-xdist` is locked and canonical runs use `-n auto`.

```powershell
cd D:\Lab

# Global T3 — elevated operator only
uv run --locked python -m pytest Gepetto\config\tests Gepetto\EC Gepetto\M2 Gepetto\persistence\tests Gepetto\MK Gepetto\tests tests\e3 -q -n auto --basetemp=D:\Temp\pytest-gepetto

# LLMAC mapping validation
uv run --locked python tests\e3\gates.py --check

# LLMAC selections — executor examples
.\tools\e3-gates.ps1 -Gate CONTRACT -PytestArgs '-q','-n','auto'
.\tools\e3-gates.ps1 -Gate CONTRACT,RUNTIME -PytestArgs '-q','-n','auto'
.\tools\e3-gates.ps1 -Changed path1,path2 -PytestArgs '-q','-n','auto'
.\tools\e3-gates.ps1 -All -BaseTemp D:\Temp\pytest-exec -PytestArgs '-q','-n','auto'
```

- Basetemps: executor `pytest-scoped`/`pytest-exec`; elevated operator `pytest-gepetto`.
- AP end: full suite once under xdist (ruling 2026-07-31). Slice close: all five LLMAC gates grouped, elevated. WP merge/tag: global T3 only; do not rerun all five because T3 already collects `tests\e3`.
- Any parallel/serial count mismatch is a finding: report differing test IDs and fall back to serial.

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

Versions and detailed status live only in Fact Sheets.

| Component | State | Fact Sheet |
|---|---|---|
| S0 Service Registry | Production | `Gepetto/EC/registry/FACT_SHEET.md` |
| S1 Access Service | Production | `Gepetto/EC/file_service/access-service-factsheet.md` |
| S2 Router vNext | Stable | `Gepetto/EC/router/FACT_SHEET.md` |
| Device Agent | Production | `Gepetto/EC/device_agents/FACT_SHEET.md` |
| S3 UI | Active | `Gepetto/EC/ui/FACT_SHEET.md` |
| M² Governance | Production | `Gepetto/M2/FACT_SHEET.md` |
| S5 Worker Bee | Production | `Gepetto/EC/workerbee/FACT_SHEET.md` |
| Spark Agent | Active | `workspace/FACT_SHEET_SparkAgent.md` |
| Config Layer | Stable | `Gepetto/config/FACT_SHEET.md` |
| Persistence | Stable | `Gepetto/persistence/FACT_SHEET.md` |
| E³ LLMAC Ledger | Active; G4 CLOSED (computation) — start ENFORCEMENT DUE_W8 | `Gepetto/E3/llmac/FACT_SHEET.md` |
| MK Governance | Stable | `Gepetto/MK/governance/FACT_SHEET.md` |
| Ollama | External runtime | — |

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

Do not duplicate volatile image, version, or profile counts here.

| Concern | Source of truth |
|---|---|
| Model/runtime data | S0 Registry DB: `Gepetto/EC/registry/data/registry.db` |
| Agent specs | `Gepetto/EC/device_agents/targets/dgx_spark/specs/` (generated from Registry) |
| Spark deployment scripts | `Gepetto/EC/device_agents/targets/dgx_spark/scripts/*.sh` |
| Runtime capabilities | `~/.cache/gepetto/capabilities/capability_store.json` |
| LLM-visible tool declarations | `Gepetto/EC/contracts/capability_manifest.py` |
| Python dependencies | root `pyproject.toml` + `uv.lock` |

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

## 6. Live Baseline & Backlog
**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test baseline (2026-08-01, S3-A AP-2c):** E3 = **82 mapped files**. Full suite, executor: **11,272 passed + 10 skipped**. This replaces the superseded AP-2 figure after the obsolete device capture, five rc22 records, and the now-subjectless package-reseal test were removed. Five gates grouped and elevated T3 have NOT been re-measured since the collapse slice — their last figures, 8,096 + 23 and 11,674 + 24, are stale and are re-established at the next elevated run, not assumed. Per-gate counts are not captured. **Tests green != live system green.**

**Parallel execution:** `pytest-xdist` is a locked dev dependency; §3 owns all runnable commands. T-OPT proved identical serial/parallel counts (`workspace/T-OPT_Report.md`).

**Test discipline:** run only the §2-required selection for the checkpoint. During iteration use T0/T1 and mapped affected gates; never run all five plus T3 merely to duplicate `tests\e3`.

**Backlog:** `workspace/BacklogMaster.md`; do not read during bootstrap. Read only when explicitly requested or when consulting Strategic Sequence.
