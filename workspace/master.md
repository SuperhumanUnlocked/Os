# Gepetto OS — Master Orientation

**Version:** v1.92.0
**Date:** 2026-07-04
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
- **Git:** Claude provides ready-to-execute git commands. Mirko executes all commits. Feature branch for complex WPs. `--no-verify` standard — but test execution is explicitly covered in AP-N.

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
- **Work-order shape:** role+constraints fence → IST-first ("code wins over the brief") → home/scope → rules → acceptance → report-back incl. ready-to-run `git add` + `git commit --no-verify`. Executor never commits. **Hard size cap ≤ 5 KiB** (Claude Code terminal limit) — over budget → split the AP, never shrink precision.
- **Review-placement invariant:** reviewing instance ≠ implementing instance. Claude Code implements → review sits in Chat (or Codex post-review); never self-review in the same session. Mechanical refactors may skip the second eye; behaviour-risk / ARCH-CROSS may not.
- **Full-suite gate:** Admin-PowerShell (WinError-5 temp-cleanup); Mirko's elevated run is the per-AP commit gate, executor-independent.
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

*Aktiv-Sequenz — Envelope/Response-Contract-Linie (BL-064 → BL-075 → BL-026), Database-Resilience-Linie (BL-054), Dependency-Refresh (BL-080), **BL-069 — Tooling Adapter Contract & Drift Guard**, **BL-082 — Command Completeness**, **BL-083 — Reject/Denial Reason Completeness**, **BL-062 — Identity, Trust & Client Topology**, **BL-088 — Governance-Seed-Reduktion (internal_0-Singleton)** und **BL-086 — Governance-Value-Set-Enumization** abgeschlossen. BL-062 hat den Identitäts-/Topologie-Vertrag autoritativ gesetzt (dynamische Client-Topologie, `client_bindings`-SoT, per-request fail-closed Resolver, `process_anchor` für externe Clients, durabler Werte-Kanal), **entsperrt BL-079** und trägt den GovernanceWrapper-DTO. Multi-Device-Premissen fließen jetzt **BL-062 -> BL-036** (BL-036 erbt sie, wird vom ARCH-Problem zum Deployment/Runtime-Refactor). **Kein aktives WP.** **BL-063** (Correlation ID Discipline) geparkt (σ-Pivot: kein aktiver Tracing-Consumer). Nächster Sequenz-Punkt: operator-defined.*

**Kein aktives WP** *(seit 2026-07-04; BL-086 closed + `--no-ff` merged).* **BL-063** (Correlation ID Discipline) **geparkt** (σ-Pivot: kein aktiver Tracing-Consumer; nicht vor konkretem Tracing-Bedarf ziehen). BL-062 hat vier neue BLs gespawnt: **BL-085** (Gepetto Bootstrapper, HARD-dep für BL-036), **BL-086** (Governance-Value-Set-Enumization) **merged 2026-07-04**, **BL-087** (ChatGPT Desktop via MCP/HTTP-Tunnel), **BL-088** (Seed-Reduktion) merged 2026-07-04. **BL-086** spawnte **BL-089** (Diagnostic absence-state enumization, Triangle-Split). **BL-079** ist durch BL-062 **entsperrt**. **BL-077** READY-Gate offen (BL-026 geschlossen). **BL-081** (Dependency-Tooling) geparkt. **BL-084** (Governed two-path file operations) wartet als BL-082-Split. Weitere Themen (Multi-Device BL-036, Profile BL-050/052, Vision BL-014/029/041) liegen im Backlog — Reihenfolge dort bei Aufnahme neu bewerten, nicht als verifizierte Queue führen.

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

**No snapshot? Reconstruct from git-tracked sources** via **Golden Path: Database Reconstruction** below — the canonical `migrate → seed → apply-topology → registry-import` chain (BL-062 AP-3.5).

### Golden Path: Database Reconstruction (governance, from scratch)

Rebuild `governance.db` from git-durable sources when no snapshot exists (fresh clone, disk loss). Run from `D:\Lab` with `$env:PYTHONPATH = "D:\Lab"`. The order is **FK-critical**: the registry import (step 4) binds to `internal_2`, which the topology apply (step 3) provisions.

| # | Step | Command |
|---|------|---------|
| 1 | Migrate schema | `.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence migrate up --db governance` |
| 2 | Seed bootstrap (`internal_0`) | `.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence seed --db governance` |
| 3 | Apply topology (`internal_2` + bindings + `workspace_root` + authz) | `.\Gepetto\venv\Scripts\python.exe -m Gepetto.MK.governance apply-topology` |
| 4 | Registry baseline import (FK to `internal_2` now satisfied) | `.\Gepetto\venv\Scripts\python.exe -m Gepetto.persistence recover --db registry` |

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

**Operating constraint:** governance approvals are not yet concurrency-safe (**BL-095**) — work sequentially; do not run Claude (external_1) and ChatGPT (external_2) governed writes in parallel. (Separately, running both Desktop apps hot in developer mode has shown local OS resource strain / orphaned processes — under investigation, external to Gepetto.)

**Recreate external_2 after a governance rebuild** (provisioning is live-DB state today; automatic persistence is BL-094):
```powershell
cd D:\Lab; $env:PYTHONPATH="D:\Lab"; $py=".\Gepetto\venv\Scripts\python.exe"
# workspace_root + process_anchor come from client_topology.local.json (external_2) via apply-topology:
& $py -m Gepetto.MK.governance apply-topology
& $py -m Gepetto.MK.governance client set-name     external_2 "ChatGPT"
& $py -m Gepetto.MK.governance client set-approval external_2 --read on --write off
& $py -m Gepetto.MK.governance client set-visible  external_2 on
& $py -m Gepetto.MK.governance client show         external_2   # verify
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

Required for all Code/Config/Spec/Test files. Key fields: `Header_Standard`, `Component`, `FilePath`, `Calls`, `DependsOn`. Component pattern: `^[A-Z][A-Za-z0-9]+(\.[A-Z][A-Za-z0-9]+){1,2}$`

---

## 6. Current Ops

> **BRANCH-STATUS (2026-07-05).** No active WP. **Last merge: BL-090 — Tool Capability Manifest & Adapter Declaration Reduction (Phase 1)** (`--no-ff`). Tool *declaration* (name/description/param-schema) consolidated into a stdlib-only leaf `EC/contracts/capability_manifest.py` (`ToolCapability`); MCP + Worker Axis-A projections read from it, HTTP Axis-B parity-guarded (two-axis split). **AP-1** manifest + `WRITE_TOOL_NAMES` from `mcp_hint` (+ `mcp_hint`↔`ActionCategory` assert). **AP-2** topology axes as data (exposure-kind / `bounds_keys` / `poll_binding`; declares the `access_poll` asymmetry). **AP-3a** feasibility GATE → GO (bundled `mcp` 1.x → schema-from-signature; synthetic `inspect.Signature`, **no exec**). **AP-3b** signature-source completion (defaults/order/annotation-kind/required-omission). **AP-3c** full MCP migration — all 15 tools one seam, byte-identical, `_DISPATCH` bidirectionally guarded, write-approve governance path proven unchanged through the seam. **AP-3d** *declared* MCP array-schema enrichment for `access_edit` (Triangle-approved B; **no `additionalProperties`** — a FastMCP `list[dict]` flattening artifact, not semantics), Axis-B Pydantic cross-check green. **AP-5** findings: `read_tail` text "50"→"80"; `denied_tools` latent deny-override gap → **BL-093** (no edit). **Live-smoke (Desktop + `internal_2` Qwen3-32B worker):** multi-item `access_edit` behavioral pass on **both** transports incl. an older local model. New-client onboarding now O(1). Spawned BL-091/BL-092/BL-093. **Next planned: BL-087** (ChatGPT tunnel — adapter/store precondition now satisfied).
> Concept of record: `workspace/Finished/BL-090_Tool_Capability_Manifest.md`.
> Prior closes: BL-086 (Governance value-set enumization) · BL-088 (Governance Seed Reduction) · BL-062 (Identity, Trust & Client Topology) · BL-083 (Reject/Denial Reason Completeness) · BL-082 (Command Completeness) · BL-069 (Adapter Contract & Drift Guard) · BL-080 (Dependency Refresh) · BL-054 (DB Resilience v1.0) · BL-064 → BL-075 → BL-026.

**Document Hierarchy (Pflicht-Read pro WP):**

*Active anchor documents (post-BL-051):*
1. `workspace/Governance_Process.md` (v3.0)
2. `workspace/Target_Architecture.md` (v1.3) — Soll-Architektur, Quality Gate
3. `workspace/Coding_Invariants.md` (v1.0) — code-level rules
4. `workspace/BacklogMaster.md` — Strategic Sequence + BL-Index (read on demand, NOT during bootstrap)

*Per-WP additions:* the relevant `BL-XXX_*.md` Concept document for the active WP, plus any IST-Analysis or specialty documents the Concept itself lists as Pflicht-Read.

**Machine:** ASUS ProArt P16 (RTX 5090, 24GB, CUDA 13.2) + DGX Spark (dual-node target).

**Test Baseline:** **2760 Tests grün** (Stand BL-090 Close, `master` nach `--no-ff`-Merge, 2026-07-05) auf Full-Suite-Pfad `Gepetto/config/tests + Gepetto/EC + Gepetto/M2 + Gepetto/persistence/tests + Gepetto/MK + Gepetto/tests`. Ausgehend von 2711 (BL-086 Close) über die sechs committeten BL-090-APs (AP-1 +13, AP-2 +10, AP-3a +5, AP-3b +9, AP-3c +4, AP-3d +8; AP-5 verhaltenserhaltend, unverändert). **Live-Smoke via live external Client** (neugestarteter Desktop-Adapter) **und Worker** (`internal_2`, Qwen3-32B): Multi-Item-`access_edit` gegen das angereicherte Array-Schema auf beiden Transporten fehlerfrei, voller pending → approve → execute Hub-Zyklus post-change bestätigt. Die generelle Schuld **Tests grün != Live-System grün** (BL-062-Live-Präzedenz: ein `apply-topology --check` ließ die DB stale → Self-Lockout) bleibt für maschinerie-berührende BLs bestehen. Hinweis: der Full-Suite-Lauf scheitert außerhalb Admin-Rechten am Temp-Cleanup von `C:\Temp\pytest-gepetto` (WinError 5); Workaround = Lauf via Admin-PowerShell.

### Last Completed (recent 3)

| Phase | Date | Summary |
|-------|------|---------|
| BL-090 | 2026-07-05 | Tool Capability Manifest & Adapter Declaration Reduction — Phase 1 (`--no-ff`). Tool *declaration* (name/description/param-schema) consolidated into a stdlib-only leaf `EC/contracts/capability_manifest.py` (`ToolCapability`), the production promotion of the test-only `_operation_manifest`; MCP + Worker Axis-A projections read from it, HTTP Axis-B stays hand-written + parity-guarded (two-axis split). AP-1 manifest + `WRITE_TOOL_NAMES` derived from `mcp_hint` (equality-guarded) + `mcp_hint`↔`ActionCategory` consistency assert. AP-2 topology axes as data (per-transport exposure-kind declaring the `access_poll` asymmetry, `bounds_keys` tuple, `poll_binding`). AP-3a feasibility **GATE**: bundled `mcp` 1.x → schema-from-signature; mechanism = synthetic `inspect.Signature`, **no exec**; pilot byte-identical → GO (surfaced the full signature-reproducibility contract, not just defaults). AP-3b signature-source completion (defaults/order/annotation-kind/required-omission; regenerate==baseline, 15/15). AP-3c full MCP migration — all 15 tools one seam, byte-identical, `_DISPATCH` bidirectionally guarded, write-approve governance path proven unchanged through the seam. AP-3d **declared** MCP array-schema enrichment (Triangle-approved, Option B) — `access_edit.edits` items to explicit `{old_text,new_text}` (no `additionalProperties`: a FastMCP `list[dict]` flattening artifact, not semantics), `access_read_multi` verified no-op; Axis-B Pydantic cross-check green. AP-5 findings: `read_tail` stale "default 50"→"80" (declared worker-text fix, MCP byte-identical); `denied_tools` latent deny-override gap → **BL-093** (enforce-or-retire, no edit). **Live-smoke** (restarted Desktop adapter + `internal_2` Qwen3-32B worker): multi-item `access_edit` behavioral pass on **both** transports incl. an older local model → strong signal for BL-087. **Lessons:** feasibility gate before big-bang paid off; byte-identical-then-declared-change keeps diagnosis clean; `additionalProperties` was a lib artifact, not a contract; visibility/write classification nailed by cross-layer asserts. Concept lived as a `workspace/` doc, never a backlog card. Unblocks **BL-087** (ChatGPT tunnel); spawned BL-091/BL-092/BL-093. Execution: Claude Concept + 3× Triangle + Work-Orders + Review, Claude Code Impl, Mirko Commits + live smoke. Suite 2711→**2760**, `--no-ff` gemerged. |
| BL-086 | 2026-07-04 | Governance value-set enumization (`--no-ff`). The deferred second half of BL-062 AP-5: the last three stringly-typed governance-diagnostic values (`approval_mode`/`approval_outcome`/`requested_path_kind`) typed end-to-end via plain string-valued `Enum`s in a stdlib-only leaf `governance_vocab.py`; wire form unchanged. AP-1 enums + DTO retype (`Optional[Enum]`) + ~16 producer sites → members + single `.value` projection chokepoint (`to_diagnostics`) + boundary/round-trip tests. AP-2 `mcp_adapter` terminal wire-writers (:449/:464) sourced from `ApprovalOutcome.*.value` not hardcoded (D2 fence: coinciding `status` literals untouched). **Live smoke via live external client** (restarted Desktop adapter): read/write/delete/deny + full pending → approve → execute Hub cycle post-change, zero breakage. **Finding:** `approval_outcome`/`approval_mode` filtered from external wire (`filter_diagnostics`) → internal diagnostics only (audit + M2 surface), narrowing BL-089's threat-model. **Decisions:** plain `Enum` over StrEnum (isolation: `Member == "denied"` False); `approval_outcome` own type despite ≥4 string-collisions; `.value` ownership rule. Deferred: absence-state (`None` vs `NONE`) → BL-089. Execution: Claude Concept + Triangle + Work-Orders + Review, Claude Code Impl, Mirko Commits + live smoke. Suite 2706→**2711**, `--no-ff` gemerged. |
| BL-088 | 2026-07-04 | Governance seed reduction to `internal_0` singleton (`--no-ff`). Reconstruction seed `001_all_slots.sql` cut from the legacy 7-slot roster to the `internal_0` bootstrap singleton (visible=0 pinned); full roster restored from `client_topology.local.json` + `authz_manifest.json` (BL-062 mechanism, untouched). AP-1/1b/2a decoupled every test fixture from the 7-slot seed via a shared bootstrap-only helper (`provision_test_governance_db`, on-demand `create_client` + roster-scoped kind-consistent bindings) across the `make_test_governance_db` fabric *and* the raw `apply_seeds` path; MISSING_BINDING resolver negatives via a named edge-state helper (`seed_unbound_client_for_resolver_test`) — no new production writer (create_client can't make an active-unbound client). AP-2b the cut: seed → `internal_0`, dead roster-shape tests deleted/rewritten-to-singleton same-commit, + reconstruction guard test pinning the visibility distribution over the real chain. **Live smoke waived** (no reconstruction machinery touched; guard covers it; fixture-vs-real parity confirmed). **Lessons:** seed cut = atomic blast radius (decouple-then-cut, both green, beats seed-cut-first); active-but-unbound was a seed artifact → MISSING_BINDING now pure fail-closed; `visible_in_ui` = active⇒visible except bootstrap internal_0 (create_client default=1 correct-by-rule). Deferred: live DB + baseline carry the pre-cut 7-roster until next reconstruct → BL-079 drift-check. Execution: Claude Concept + Work-Orders + Review, Claude Code Impl, Mirko Commits. Suite 2708→**2706**, `--no-ff` gemerged. |
| BL-062 | 2026-07-03 | Identity, Trust & Client Topology (`--no-ff`). Keystone identity/topology rebuild. AP-1 identity contract (`ClientKind`/`BindingKind`/`IdentityResolution`/`IdentityFailure`, pure validators). AP-2 schema rebuild (drop-and-rebuild `clients` + new `client_bindings` table + authz CHECKs + `client_kind`/`status`; live v5→v6). AP-3 dynamic topology (`create-client`/`deactivate`, `slots.py` retired, CIDR strict). AP-3.5 (own concept + Triangle) config-value durability: `client_topology.local.json` + git-durable `authz_manifest.json` + `replace_active_client_bindings` + `apply-topology` CLI + from-scratch recovery — form/values split resolves durability vs. no-values-in-git. AP-4 identity resolver (per-request, fail-closed; `service.yaml` cut as auth source; `client_bindings` = auth SoT; `process_anchor` for externals via `ACCESS_ADAPTER_ANCHOR`; kind-consistency at the resolver). AP-5 typed `GovernanceWrapper` DTO (`field_names()` SSoT; `resolved_path` no-leak guard). AP-6 **live anchor cutover** — the Claude Desktop adapter itself reconnected through the new gate (end-to-end proof); internal_0/internal_2 unaffected. AP-7 findings cleanup. **Lessons:** `apply-topology --check` writes nothing (self-lockout, loopback recovery); crashed-at-init adapter needs re-spawn; `display_name` gates occupancy. Unblocks BL-079; spawned BL-085/086/087/088. Execution: Claude Concept + Work-Orders + Review, Claude Code Impl, Mirko Commits. Suite 2508→**2708**, `--no-ff` gemerged. |


### Blockers

*(none)*

### Backlog

**Document:** `workspace/BacklogMaster.md`. Strategic Sequence siehe oben (Aktiv-Sequenz). Backlog-Details bei Bedarf direkt lesen.

**Rule:** Do NOT read BacklogMaster.md during bootstrap. Read ONLY when explicitly requested or when consulting Strategic Sequence.
