# BL-119 — Parallel AI Development and Repository Decoupling — Concept

**Version:** v2.0 APPROVED · **Date:** 2026-08-04 · **Supersedes:** v1.2 (persisted), v1.3–v1.8 (chat)
**Status:** APPROVED (operator sign-off 2026-08-04) · Triangle complete (ChatGPT R1+R2+R3, Gemini) · R4 CLOSED: PM remote = private GitHub repository · **AP-0 complete: §3 FROZEN at AP-0d (AP-0a #1–70 + AP-0-rest r1–r48, UNKNOWN = 0)**. Next: final PM commit in `D:\Lab` → AP-1.

## 0. Document Rules

**Audience:** LLMs + operator. **Language:** English. **Tables > prose. No history, no narrative. If not actionable → deleted.** Superseded decisions live in this file's git history, not its text.

---

## 1. Mission

| Field | Value |
|---|---|
| Target | Two AI teams implement independent BLs concurrently on one canonical engineering history |
| Quality lever | Relocation = system-wide stress test removing path/startup/test/adapter/env/deploy coupling |
| Planning substrate | Backlog gains: readiness axis (`requires`) · concurrency axis (pair verdicts) · execution classification (`NORMAL` \| `DEPENDENCY_MAINTENANCE`) — §5 |
| Operating modes | `PARALLEL` (two BLs per matrix) · `MAINTENANCE_STOPPAGE` (one BL, one team, branch-owned central envs) — §4.13 |
| Roles | Chat = Architecture Lead (concepts, WOs, review, gates) · Claude Code/Codex = executors · Operator = all live Git ops + smoke. Executors possess Git capability (incl. git-local MCP) but are process-forbidden from live Git — policy, not technical limit (D14) |
| Availability | Gepetto may stay down during migration; no dual-active topology |
| Rollback | Frozen `D:\Lab` IS the rollback; AP-1 copies, never deletes/moves; archive at close; delete only after weeks of stable operation |
| Gate policy | master.md T0/T1/T2/T3; T1 per AP commit; T3 on global triggers + merge/tag |
| Activation | DONE 2026-08-04 · baseline `master@4491c4b3` · T3 3,069 passed + 4 skipped (xdist, post-merge) · branchless start |

**Non-goals:** concurrent full stacks · port allocator · multi-root governance · automated lane scheduler · PM history extraction (all §10).

---

## 2. Topology & Invariants

```text
D:\Gepetto_Os\                        engineering repo, primary worktree (lane 1) — git clone, full history
D:\Gepetto_Os_Worktrees\lane-2\       engineering repo, linked worktree (lane 2)
D:\Gepetto_PM\                        PM repo — NEW repo, workspace/ copied in, no history extraction
D:\Lab\                               frozen rollback until BL-119 closure
GEPETTO_PM_HOME=D:\Gepetto_PM
```

**Naming semantics:** `Gepetto_Os` = the complete Gepetto Organism engineering product/repository. `Gepetto` = the existing Python package inside it (`D:\Gepetto_Os\Gepetto\M2`, `...\Gepetto\EC`, ...). **No package, import, or namespace refactor is authorized.**

**Lane invariant (normative):**

```text
Lane/Team 1 (Claude Desktop + Claude Code):   D:\Gepetto_Os                    → exactly one assigned feature branch
Lane/Team 2 (ChatGPT Desktop + Codex):        D:\Gepetto_Os_Worktrees\lane-2   → exactly one DIFFERENT assigned feature branch
master:                                        checked out nowhere, except temporarily by the single integration owner
Both branches fork from current master; same Git repository; no lane develops on master; no executor performs live Git.
```

**BL-119 branch assignment:**

```text
feature/bl-119-parallel-topology     lane 1 (AP-2a → AP-12)
feature/bl-119-lane2-rehearsal       lane 2 (AP-7 → AP-10; lifecycle §4.12; carries NO dependency-contract change)
```

Lane-2 purpose inside BL-119 = acceptance of the machinery being built (concurrent T1 proof, both integration directions, guard drills, Codex contract smoke) — NOT productive team-2 development.

**Phase model (normative):**

| Phase | APs | Rule |
|---|---|---|
| Bootstrap | 0–6 | one active lane; serial execution; no claim of two-lane development |
| Construction validation | 7–10 | lane 2 exists; concurrent T1 + integration protocol TESTED; no unrelated BL assigned |
| Operational activation | post-merge | two independent BLs assignable; guard, pairing, SYNC REQUIRED, operating modes normative (activation semantics §4.2) |

Team membership ≠ runtime placement of shared services (§4.9).

---

## 3. IST — Ground Truth (FROZEN 2026-08-04 at AP-0d; do not re-scan)

Finding namespaces: `#n` = AP-0a (1–70) · `#rn` = AP-0-rest (r1–r48). Raw reports = chat artifacts; full binding matrix → migration manifest (persisted AP-1).

### 3.1 Anchors

| # | Fact |
|---|---|
| A1 | Imports `Gepetto.*` root-independent; `[tool.uv] package=false` → venvs contain third-party packages ONLY; Gepetto code resolves from the invoking worktree via PYTHONPATH (#42). Technical basis for central environments (§4.13) AND for the provenance risk (§4.13 provenance preflight) |
| A2 | Startup chain derives root from script/module location; `Start_Gepetto_Workbench.ps1` runs unmodified from `D:\Gepetto_Os` (#1–6, #11–12, #19, #33) |
| A3 | `config/loader.py`: runtime.json → runtime.local.json → ENV; unused `GEPETTO_ROOT` seam (#20) |
| A4 | DB paths worktree-relative → per-lane private registry/governance/access DBs; all gitignored, fresh worktree has none (#33–34, #37–38) |
| A5 | T1 = LOCAL_PARALLEL as-is: 2 conftest.py, both tmp_path-scoped; no fixed ports; no production-DB access (#46–50) |
| A6 | Device-Agent runtime: zero Windows path literals; Linux-contract rule already holds |
| A7 | Two dependency worlds (root + `Gepetto/EC/device_agents`); DA not a uv workspace member (#44) |
| A8 | Old root `.venv` embeds `D:\Lab` in every shim → central envs are created fresh in `D:\Gepetto_Os` (#41, #12) |
| A9 | `CLAUDE.md`/`AGENTS.md`/`.claude/` untracked → absent in new worktrees (#69) |
| A10 | `.git/info/exclude` shared across worktrees → no lane-private rules; `Info_Transfer.md` single-channel → split (#68) |
| A11 | File-Service `workspace_root` per client; `D:\` boundary spans both worktrees + PM repo; governance.db persists old-root values (#35–36) |
| A12 | Spark remote-exclusive; Ollama one machine-wide daemon (#64–65) |

### 3.2 Classification (UNKNOWN = 0)

| Class | n | Findings |
|---|---:|---|
| SAFE | 27 | #1–6, 10–14, 17–20, 33, 37, 38, 40, 42–50, 52, 57, 60–62 |
| EDIT_CODE | 6 | #15, 16, 21, 29, 30, 31 |
| EDIT_TRACKED_CONFIG | 7 | #23, 28, 32, 51, 55, 58, 59 |
| EDIT_LOCAL_CONFIG | 6 | #24, 25, 26, 27, 53 |
| MIGRATE_STATE | 3 | #35, 36, 39 |
| RECREATE | 5 | #8, 9, 34, 41, 69 |
| EXTERNAL_REBIND | 3 | #66, 67, 70 |
| RETIRE | 4 | #22, 54, 63 (+#53) |
| ARCHITECTURAL_DECISION | 5 | #7, 64, 65, 68 → closed by Serial-Workbench ruling |
| UNKNOWN | 0 | — |

Evidence contract: raw executor report = chat artifact, never committed. Load-bearing facts → this §3; full binding matrix → frozen migration manifest (AP-0d, persisted AP-1).

### 3.3 Critical findings

| # | Surface | Defect | Action → AP |
|---|---|---|---|
| 29 | M2/service.py · workerbee/http_adapter.py | direct `json.load(runtime.json)` bypasses loader/local/ENV | loader adoption → 4a |
| 30 | same | listen ports 8200/8300 = module constants, not overridable | config-resolvable, defaults unchanged → 4a |
| 31 | M2/service.py | loopback peer URLs hardcoded | config-resolvable → 4a |
| 21 | config/loader.py | ENV_OVERRIDES lacks M2/WorkerBee/Spark keys | add keys → 4a |
| 16 | smoke_test.ps1 | points at nonexistent `Gepetto\venv` → fatals | RepoRoot-derived fix → 3 |
| 15 | setup.ps1 | no validation of pyproject/.python-version/.venv | add validation → 3 |
| 70 | `C:\…\claude_desktop_config.json` | `cd /d D:\Lab` + `D:/Lab/.venv/...python.exe` + `PYTHONPATH=D:/Lab` | string rebind `D:\Lab`→`D:\Gepetto_Os` + app restart; anchor unchanged → 10 |
| 66/67 | `OpenAITunnelclient/` (gitignored) | 2 files hardcode old root; `--mcp.command` needs absolute forward-slash path; :8085 singleton | file copy incl. tunnel.env + 2-file rebind (`D:/Gepetto_Os/...`); NO connector recreation → 10 |
| 53/54 | untracked CLAUDE.md · .claude/settings.local.json | contract names nonexistent tests/e3 + tools/; dead venv + C:\Temp basetemps | RETIRE; replaced by canonical PM contract + tracked bootstraps → 1 |
| 55/58/59 | fact sheets + runbooks | `cd D:\Lab` / `C:\Temp` basetemp drift | root + basetemp corrections → 1 (PM) / 5 (Eng) |
| 22/63 | runtime.json `python_bin` · .gitignore Spark relic | dead entries | RETIRE → 3 |
| 2/11/62 | comments | stale `D:\Lab` mentions | cosmetic sweep → 3 |
| 57 | workspace/Finished/** | historical root mentions | archive truth — NEVER rewritten |
| r1/r2 | MK/policies/worker_instructions.yaml:82,102 | runtime-loaded worker-LLM policy directs into `workspace/` (via M2 pre_task_context) — false after PM cut | rewrite to GEPETTO_PM_HOME semantics → 4b |
| r3/r9 | workspace/comment_inventory.py · .gitignore:34/35/160 | stale tool (dead roots) + ignore rules for the departing PM tree | RETIRE → 2b |
| r13/r25 | deploy/build.py+manifests.py · Spark release-manifest.json | NO source branch/commit field exists on either side — §4.4 provenance is net-new code | add manifest field + `git rev-parse` at build → 6 |
| r14 | deploy/main.py:83 | bundle.tar.gz lands untracked in repo root; not gitignored → dirties clean-worktree precondition | output convention + ignore rule → 6 |
| r16/r35/r37 | deploy staging `~/.gepetto-deploy` · tunnel health :8085 · `taskkill /IM tunnel-client.exe` | three machine-wide singletons silently crossing lane boundaries | named entries in SERIAL_GLOBAL registry → 9c |
| r33 | start_chatgpt_mcp.cmd:4-5 | tunnel identity `external_2`/`chatgpt-01` must stay in sync with re-provisioned governance.db bindings | §4.10 tunnel row + AP-10 check |
| r41/r42 | spark:/home/gepetto/.claude/CLAUDE.md · .codex/config.toml | mature device-side operating contract (independent authority) + Codex blanket trust grant | fold as EXISTING authority into §4.5 chain (never re-author) → 1; Codex device-contract asymmetry → decide in 7 |
| r44 | spark:.claude/settings.local.json | stale allowlist (archived repo, finished-AP scratch dirs) — device analogue of #54 | RETIRE → 1 |

### 3.4 Former open IST — CLOSED (AP-0-rest, 2026-08-04)

| ID | Result |
|---|---|
| O1 | CLOSED: zero code/test consumers resolve `<repo>\workspace` at runtime or test time. Only coupling: 2 lines worker-LLM policy (r1/r2 → 4b) + RETIRE items (r3/r9 → 2b). The GEPETTO_PM_HOME cut has no rewiring to do |
| O2 | CLOSED: deploy code root-independent; host/user only from gitignored binding (r11/r17). Provenance field does not exist (r13/r25 → net-new in 6). Bundle output untracked+unignored (r14 → 6). Staging dir = machine-wide singleton (r16 → 9c). Evidence path = stdout only, nothing captured (r19) |
| O3 | CLOSED: 2-file rebind CONFIRMED (r31/r32/r34 = #66/67); extended by 3 non-path bindings: identity anchor sync (r33), health port :8085 (r35), image-wide taskkill (r37). tunnel.env keys only, values never read (r38). tunnel.log RETIRE (r39) |
| O4 | CLOSED: deployed bundle is contract-free; device contract `~/.claude/CLAUDE.md` = live independent authority → CANONICAL_CHAIN (r41); Codex has trust grant but NO device contract — deliberate asymmetry, decide in 7 (r42); stale allowlist RETIRE (r44); NVIDIA vendor artifacts SAFE (r45/r46); no Gepetto git repo on device (confirmed) |

Rest-report classification: SAFE 26 · EDIT_CODE 4 · EDIT_TRACKED_CONFIG 1 · EDIT_LOCAL_CONFIG 4 · EXTERNAL_REBIND 3 · ARCHITECTURAL_DECISION 3 · RETIRE 4 · **UNKNOWN 0**. (AP-0a's U1 was closed as #70 by operator config disclosure — global UNKNOWN = 0.)

---

## 4. Design Rules

### 4.1 Cutover sequence

| Step | Action | Constraint |
|---|---|---|
| 1 | AP-0-rest + AP-0d: freeze §3 + manifest | read-only, branchless, in `D:\Lab` |
| 2 | AP-1: `copy D:\Lab\workspace → D:\Gepetto_PM` · init Git · commit · push to private GitHub repo (R4 CLOSED) · **prove recovery clone from GitHub** · declare canonical · freeze old workspace | no delete, no move in `D:\Lab` |
| 3 | AP-2a: `git clone → D:\Gepetto_Os` · verify `master == origin/master` · **immediately create `feature/bl-119-parallel-topology` (operator)** · create the two central envs (§4.13) · local configs + state (§4.10) · smoke | master never a working branch from branch creation on |
| 4 | AP-2b (on feature branch): untrack `workspace/` · ignore rule · tracked contract bootstraps + PM locator | first engineering commit |
| 5 | AP-3…12 in target topology on feature branch | — |
| 6 | Final acceptance → cutover → archive `D:\Lab` → `D:\Lab_pre_BL119_backup` | retention per §10 |

### 4.2 PM repository

| Rule | |
|---|---|
| Contents | master.md, BacklogMaster.md (incl. §5.2 matrix), concepts, architecture/process docs, canonical agent contracts, lane state, `Info_Transfer.lane-{1,2}.md`, frozen migration manifest |
| Path resolution | consumers use `GEPETTO_PM_HOME`; never `<engineering-root>\workspace` (offenders per O1, cut in 4b) |
| Independence | runtime code + tests never require PM availability; PM and engineering commits/pushes independent |
| Cross-repo ordering | normative PM documents describing engineering behavior are committed only AFTER the corresponding engineering merge is RELEASED — **except via the pending-activation mechanism below** |
| **Pending activation (chosen variant)** | AP-9a–9c prepare and commit the new process documents carrying `status: PENDING_BL119_ACTIVATION` + `activates_after_engineering_commit: <commit-or-tag>`. The pre-BL-119 process remains normative until AP-12. AP-12 flips the markers to ACTIVE only after successful engineering integration + final T3. Enables AP-10 to rehearse against real documents without making them canonical early |
| After AP-1 | `D:\Lab\workspace` = frozen read-only history; after AP-2b engineering repo no longer tracks `workspace/` |

### 4.3 Lane ownership

| Owned per lane | Central (NOT per lane) |
|---|---|
| branch/index/working tree · `.pytest_cache`/`.coverage` · lane basetemps · lane-local test DB/config/log state · private registry/governance/access DBs (automatic, A4) | root `.venv` at `D:\Gepetto_Os\.venv` · DA `.venv` at `D:\Gepetto_Os\Gepetto\EC\device_agents\.venv` — one active canonical environment per dependency world (§4.13) |

Feature branches pushed after each operator AP commit. Lane 2 has tracked dependency files on its branch but **never a private `.venv`**.

### 4.4 Hardening end-state

| Rule | Findings |
|---|---|
| Root derived from repo markers/script location everywhere; no active code hardcodes `D:\Gepetto_Os` | A2 + #2/#11/#62 |
| Startup validates pyproject.toml, .python-version, .venv, required local config | #15 |
| M²/S5 consume config ONLY via loader.py; no direct runtime.json read; ports/peer URLs config-resolvable, defaults unchanged, no allocator | #29–31, #21 |
| PM paths via `GEPETTO_PM_HOME` | O1 |
| MCP + tunnel use explicit interpreter/script paths under `D:\` boundary | #66/67/70 |
| governance.db `workspace_root` rewrite via preview→snapshot→mutation→invalidation→verify; never raw UPDATE | #35–36 |
| Spark deploy records source branch/commit; final deploy from verified `master` | AP-6 |
| No Windows engineering paths in Linux DA runtime contract | A6 (keep) |

### 4.5 Agent contracts

| Executor | Mechanism |
|---|---|
| Claude Code | tracked engineering-root `CLAUDE.md` bootstrap → imports canonical PM contract, binds current worktree |
| Codex | deterministic central discovery if proven, else generated hash-verified projection; no manual duplicate; decided AP-7 |
| Spark side | r41 `~/.claude/CLAUDE.md` = EXISTING independent device authority — folded into the chain as-is (device rules: read-only prime directive, /opt bans, venv/uv discipline); r42 Codex trust grant joins it; r44 stale allowlist RETIRED. Codex device-contract gap: decide in AP-7 |
| Smoke (post AP-7) | correct worktree root · canonical contract path/hash · PM access · harmless read/test · **provenance preflight green (§4.13)** |

### 4.6 Test-resource classes

| Class | Rule | Members (IST) |
|---|---|---|
| LOCAL_PARALLEL | worktree-local, concurrent | entire T1 suite (A5) |
| NAMESPACED_PARALLEL | lane-namespaced external resource | none required |
| SERIAL_GLOBAL | one lane at a time | live Workbench stack (#7, #29/30) · tunnel :8085 (#67) · Spark (#64) · Ollama (#65) · canonical T3 · **central-environment MUTATION (§4.13 — all three mutation classes)** |
| UNKNOWN_SERIAL | unclassified → serialized | fallback |

Central-environment READ (interpreter execution) is concurrent in PARALLEL mode; MUTATION follows §4.13 exclusively.
Basetemps: `D:\Temp\pytest-{exec,scoped}-lane-{1,2}` (#51) · serialized: `D:\Temp\pytest-integration`, `D:\Temp\pytest-gepetto` (elevated operator only).
**Lane acceptance is proven in AP-7 (first real concurrent proof from both worktrees) and hardened in AP-10 (adversarial repetition)** — not in AP-5, where lane 2 does not yet exist: two simultaneous representative T1 runs from BOTH worktrees against the shared canonical environments — separate basetemps/test-DB/config, no shared port/evidence writer, provably zero environment mutation, provenance preflight green in both lanes.

### 4.7 Integration protocol

Preconditions: branch committed+pushed · declared gates green · clean worktree · no SYNC REQUIRED · master unoccupied · no lock/canonical gate · operating mode permits (§4.13).

```text
switch finishing worktree to master → fetch → fast-forward
merge feature --no-ff --no-commit → validate both dependency worlds → run integration gates
verify candidate integrity + unchanged origin/master base
operator commit + push → leave master
FAIL path: abort → back to feature branch → merge current master there → resolve/test/commit/push → retry
```

In PARALLEL mode integration never mutates central environments (dependency contracts are identical to baseline by definition; preflight §4.13 enforces). Maintenance-branch integration follows the §4.13 exit procedure, incl. final master synchronization.
No substantive correction directly on `master`.

### 4.8 Integration guard `D:\Gepetto_Os\tools\dev-lanes.ps1` (run from current master version)

| Aspect | Spec |
|---|---|
| Commands | status · preflight · prepare · verify · abort · release |
| Allowed Git (operator-invoked) | fetch, switch, fast-forward, `merge --no-ff --no-commit`, `merge --abort` |
| Forbidden | commit, push, reset, clean, stash, force ops, branch deletion, conflict resolution |
| Lock | `<git-common-dir>\gepetto-integration.lock`: schema_version, lane, branch, tested master, phase, timestamp |
| States | IDLE → INTEGRATING → VERIFIED → RELEASED · INTEGRATING → ABORTED → IDLE |
| Preflight extensions | dependency-surface check: NORMAL BL with dependency-contract diff → `BLOCK — UNDECLARED_DEPENDENCY_MAINTENANCE` · provenance preflight (§4.13) |
| Candidate integrity | test outputs outside worktree · staged hash/file set unchanged · no unstaged tracked change · no new non-ignored untracked file · no unresolved index · no `git clean` |
| Compat | PowerShell 5.1, ASCII-only |

### 4.9 Shared runtimes (SERIAL_GLOBAL registry lives in lane state, AP-9c)

| Resource | Rule |
|---|---|
| Spark | one lane reserves at a time; reservation records BL/branch/commit/purpose; final deploy from verified master |
| Ollama | machine-wide daemon, global model state → one lane at a time |
| ChatGPT tunnel | NOT lane-2 equipment. Codex works in lane-2 worktree; tunnel serves ChatGPT chat; `D:\` boundary reaches both worktrees + PM. Started from one **explicitly designated engineering root** (recorded in lane state). Tunnel/File-Service code changes require controlled restart; no live consumption by other lane mid-change |

**Pairing consequence:** pairs where both BLs need live SERIAL_GLOBAL loops receive CONDITIONAL or SERIAL verdicts via the `global_resources` check (§5.1).
**Registry must name (AP-9c):** Spark · Ollama · tunnel :8085 (r35) · live Workbench · deploy staging `~/.gepetto-deploy` (r16) · tunnel stop via image-wide `taskkill` (r37 — affects any lane's tunnel process).

### 4.10 State migration

| Asset | Lane 1 | Lane 2 |
|---|---|---|
| registry/governance/access DBs (#34) | file copy from `D:\Lab`; `workspace_root` rewrite per §4.4 discipline (#35–36) | golden path: `migrate up → seed → apply-topology → recover` |
| Snapshot lineage 24×`.snapshot.db` (#39) | inherited by copy | fresh lineage |
| runtime.local.json · service.yaml · client_topology.local.json · deployment_targets.local.yaml (#24–27) | copied, re-pointed to `D:\Gepetto_Os` | from templates via setup.ps1, re-pointed |
| OpenAITunnelclient/ + tunnel.env (#66/67) | file copy to designated tunnel root (§4.9) + 2-file rebind; identity anchor sync check (r33) | n/a (SERIAL_GLOBAL) |
| Claude Desktop MCP config (#70) | string rebind `D:\Lab`→`D:\Gepetto_Os` + app restart at cutover | n/a |
| Central envs: root + DA `.venv` (§4.13) | created ONCE in `D:\Gepetto_Os` via `setup.ps1` / `uv sync --locked` (AP-2a) | **none** — uses canonical interpreters via provenance-checked execution |
| `Gepetto/var/` (#8) | recreated by start script | recreated |
| tracked baselines/seeds | via clone (path-clean) | via clone |

Frozen `D:\Lab` environments may physically persist until archive deletion but are never referenced or executed after cutover.

### 4.11 SYNC REQUIRED — resync checklist (also the abort-recovery protocol)

Triggered by: foreign merge to `master` · integration abort · MAINTENANCE_STOPPAGE exit. Cleared only by completing ALL steps:

```text
1. merge current master into own feature branch; resolve
2. dependency contracts: verify own branch matches master baseline (PARALLEL invariant);
   central-environment sync is NOT a lane action — only §4.13 procedures mutate envs
3. local DBs: run `python -m Gepetto.persistence preflight` in own worktree;
   apply pending migrations (`migrate up`) — schema changes merged from master
   NEVER reach gitignored lane DBs automatically
4. run declared impacted gates using the canonical environments (provenance preflight green)
5. push; update lane state
```

Until cleared: no integration, no new pair assignment (local work may continue — except in MAINTENANCE_STOPPAGE, §4.13).

### 4.12 BL-119 rehearsal branch lifecycle (`feature/bl-119-lane2-rehearsal`)

| Rule | |
|---|---|
| Content | one controlled BL-119-owned rehearsal change (small, real, disposable); **NO dependency-contract change** |
| Purpose | AP-10 proves both integration directions + guard behavior with a genuine diff |
| Process drills | `merge --no-ff --no-commit` + abort — pure process rehearsals leave no trace |
| master | NO synthetic rehearsal content is ever committed to `master` |
| Retirement | operator deletes the branch after AP-10 acceptance; recorded in lane state |
| Productive two-BL assignment | starts only after BL-119 merge (phase model §2) |

### 4.13 Central uv environments & operating modes

**Canonical environments (exactly two ACTIVE in the target topology, one per dependency world):**

```text
D:\Gepetto_Os\.venv                                    root world
D:\Gepetto_Os\Gepetto\EC\device_agents\.venv           device-agent world
```

**Canonical tracked dependency contracts:** `pyproject.toml` + `uv.lock` + `.python-version` per world (branch-specific copies exist per worktree; PARALLEL mode requires them identical to the common master baseline).

**Execution rules:**

| Rule | |
|---|---|
| Lane 2 execution | ALWAYS invokes canonical interpreters directly. **Every `uv` command inside the lane-2 worktree is forbidden** — even `uv run` would create a private `.venv` there (D23) |
| Provenance preflight (fail-closed, before any lane-2 test/command; also in Codex smoke, guard preflight, AP-10 matrix) | working directory = assigned lane root · PYTHONPATH begins with assigned lane root · no foreign repository root precedes it · `import Gepetto` · assert `Gepetto.__file__` resolves below assigned lane root · assert no lane-local `.venv` exists · only then execute |
| No global `UV_PROJECT_ENVIRONMENT` | unchanged |
| Normal parallel commands | must not implicitly synchronize or mutate central environments |
| File-lock precondition | before ANY central-environment mutation: no Python process from ANY worktree may be running (Windows file locking, D24) |

**Three mutation classes (the ONLY legal central-environment mutations, all SERIAL_GLOBAL):**

| Class | Source | When | Actor |
|---|---|---|---|
| M1 maintenance-development mutation | **maintenance branch** | during MAINTENANCE_STOPPAGE implementation | maintenance owner only (`uv lock/add/remove/sync`) |
| M2 final master synchronization | resulting **verified master** | stoppage exit after merge | operator per exit procedure |
| M3 abort restoration | **unchanged master** | stoppage abort | operator per abort procedure |

During M1 the central environment records ownership: owning BL, branch, commit, lock hash (lane state §4.14). Tests run against the branch-owned environment — the maintenance BL is fully testable BEFORE integration.

**Dependency-contract surfaces** (any change ⇒ `DEPENDENCY_MAINTENANCE`): `pyproject.toml` · `uv.lock` · `.python-version` · `[tool.uv]` · dependency groups · uv sources · build-system config · environment provisioning/synchronization semantics. ("Touches uv.lock" alone is insufficient — pyproject/Python-version changes regenerate the lock indirectly.)

**Operating modes (normative process state, recorded in lane state §4.14):**

| Mode | Rules |
|---|---|
| `PARALLEL` | two BLs per §5.2 matrix · both active branches keep dependency contracts identical to common master baseline · NORMAL BLs may not modify dependency-contract surfaces · guard preflight fail-closed: `BLOCK — UNDECLARED_DEPENDENCY_MAINTENANCE` → reclassify before work continues |
| `MAINTENANCE_STOPPAGE` | triggered by any active `DEPENDENCY_MAINTENANCE` BL (= `SERIAL_WITH_ALL`) · exactly one active engineering BL and one active team · work in `D:\Gepetto_Os` · lane 2 = `PAUSED_MAINTENANCE` · no second implementation BL of any kind (incl. PM-only/docs — D25) · no lane-2 Python/uv/integration/environment use · review + architecture discussion may continue · maintenance owner holds M1 rights until completion or abort |

**Stoppage entry:**

```text
1. both active lanes reach clean, committed, pushed checkpoints
2. central envs verified in base-master state; lane 2 fully stopped
3. lane 2 records BL, branch, checkpoint → PAUSED_MAINTENANCE
4. no further commands run from lane 2
5. maintenance branch forks from current master
6. maintenance BL starts in D:\Gepetto_Os; M1 rights transfer to owner
Precondition: no maintenance BL begins while another engineering branch has uncheckpointed work.
```

**Stoppage exit (after implementation + gates on the branch-owned envs):**

```text
1. integrate maintenance branch (protocol §4.7)
2. check out resulting verified master in the integration flow
3. validate both dependency worlds
4. STOP all Python processes from all worktrees (D24)
5. M2: synchronize each affected central environment from verified master ONLY
6. run required gates incl. final T3
7. mark paused lane SYNC REQUIRED → §4.11
8. merge current master into paused feature branch
9. run impacted gates on resumed branch using canonical environments
10. clear PAUSED_MAINTENANCE → operating mode PARALLEL
Parallel development resumes only after central envs AND both lane baselines align with new master dependency state.
```

**Abort path:**

```text
1. abort integration candidate
2. restore dependency-contract state from unchanged master
3. STOP all Python processes from all worktrees (D24)
4. M3: synchronize affected central environments from unchanged master
5. verify environments + required gates
6. synchronize paused lane if necessary
7. clear stoppage only after verification
No manual partial environment rollback.
```

### 4.14 Lane-state contract (`D:\Gepetto_PM\Active_Development_Lanes.md`, AP-9c)

```yaml
operating_mode: PARALLEL | MAINTENANCE_STOPPAGE
maintenance:
  owner_bl: BL-xxx
  owner_branch: feature/bl-xxx
  dependency_worlds: [root, device-agent]
  base_master: <commit>
  env_ownership:                # during M1
    world: root | device-agent
    branch: feature/bl-xxx
    commit: <commit>
    lock_hash: <sha256 of uv.lock>
  paused_lane:
    lane: lane-2
    bl: BL-yyy
    branch: feature/bl-yyy
    checkpoint: <commit>
  resume_requires:
    - maintenance branch integrated
    - central environments synchronized from master (M2)
    - T3 green
    - paused branch synchronized with master
    - impacted resumed-branch gates green
```

Plus: pair assignment + verdict · SERIAL_GLOBAL registry incl. designated tunnel root · rehearsal-branch status · pending-activation markers (§4.2). No dependency-maintenance state exists only in chat.

---

## 5. Backlog Model: Readiness · Concurrency · Execution Classification (AP-9a)

| Axis | Semantics | Answers |
|---|---|---|
| Readiness | directed, stable: `requires` (authoritative) | which BLs must complete before BL-X can start |
| Concurrency | pairwise, symmetric: PARALLEL / CONDITIONAL / SERIAL + reason + condition | which startable BLs may run simultaneously |
| Execution | `NORMAL` \| `DEPENDENCY_MAINTENANCE` (orthogonal to domain) | which BLs force MAINTENANCE_STOPPAGE |

**Single-source rules:**

| Rule | |
|---|---|
| `requires` is the ONLY authoritative dependency field | `blocks` is derived (generated display at most) |
| The candidate matrix (§5.2) is the ONLY authority for pair verdicts | cards never store pair verdicts; no mirrored entries |
| Pair ID canonically sorted | `BL-118\|BL-120` (lower ID first) |
| `execution_mode = DEPENDENCY_MAINTENANCE` ⇒ `SERIAL_WITH_ALL` | fixed rule; excluded from pair-by-pair optimization; visible in BacklogMaster overview AND detail card |

### 5.1 Durable per-BL fields (BacklogMaster.md card format)

```yaml
requires: [BL-xxx, BL-yyy]
shared_surfaces: [dependency-root, governance-schema, spark]
global_resources: [spark, ollama, tunnel, live-workbench]
hard_exclusions: []                      # known technical impossibilities only, with reason
execution_mode: NORMAL | DEPENDENCY_MAINTENANCE
dependency_maintenance:
  worlds: []                             # [root, device-agent]; empty for NORMAL
```

### 5.2 Candidate matrix — the pair-verdict authority

| Rule | |
|---|---|
| Canonical location | `D:\Gepetto_PM\BacklogMaster.md`, section **"Ready and Active Parallelization Matrix"** |
| Scope | ACTIVE BLs + READY BLs with satisfied `requires`-chain; DEPENDENCY_MAINTENANCE BLs listed with fixed `SERIAL_WITH_ALL`, no pair rows |
| Maturity taxonomy | AP-9a decides: add `CONCEPT` officially OR normalize approved concepts to `READY` |
| Maintenance triggers | new/materially changed concept · maturity → READY · BL activation · merge/closure · change of `requires`/`shared_surfaces`/`execution_mode` · reprioritization |
| Mid-sprint invalidation | WO file/dir fences enforce; fence-crossing = scope escalation; on a shared surface → re-verdict; on a dependency-contract surface → guard BLOCK (§4.8) |

### 5.3 DevelopmentconceptMaster.md — mandatory concept sections

```text
Dependencies:          hard prerequisites (requires) · consumers / blocked successors (informational)
Parallel Development:  likely shared surfaces · global resources · known hard exclusions ·
                       execution_mode + dependency worlds · compatibility assumptions requiring re-check
```

### 5.4 Team process contract (into master.md §2 + DevelopmentconceptMaster.md, AP-9b; PENDING until AP-12)

```text
Team 1: primary worktree D:\Gepetto_Os · exactly one assigned feature branch
Team 2: linked worktree D:\Gepetto_Os_Worktrees\lane-2 · exactly one different assigned feature branch
Both:   branches fork from current master AT ASSIGNMENT TIME · no executor performs live Git ·
        no lane develops on master · master occupied only by the integration owner ·
        a working branch may trail master until SYNC REQUIRED ·
        every BL concept declares Dependencies + Parallel Development sections ·
        every new pair receives a recorded verdict in the §5.2 matrix ·
        operating modes PARALLEL / MAINTENANCE_STOPPAGE are normative (§4.13)
```

### 5.5 AP-9a role split

| Role | Owns |
|---|---|
| Architecture Lead | interprets concepts/cards · decides dependencies · adjudicates pair verdicts · marks dependency-maintenance candidates · owns final matrix semantics |
| Executor | bounded mechanical extraction · prepares normalized document edits · NEVER decides ambiguous relationships |
| Operator | Git commit/push |

---

## 6. Decisions (do not reopen without new evidence)

| # | Decision | Rationale |
|---|---|---|
| D1 | One engineering repo, two stable worktrees | one history; no clone sync |
| D2 | Lane invariant §2 | master never a working branch |
| D3 | Git clone (full history) to `D:\Gepetto_Os`; feature branch immediately after clone verification | invariant from minute one |
| D4 | PM = NEW repo by copy; no history extraction; nothing deleted in `D:\Lab` | PM truth independent; rollback intact |
| D5 | Engineering `workspace/` untracked only on feature branch (AP-2b) | frozen old root stays complete |
| D6 | Phase model §2 | BL-119 builds the process, must not depend on it half-built |
| D7 | Serial Workbench/tunnel/Spark/Ollama; tunnel decoupled from lane membership | team ≠ runtime placement; no port allocator |
| D8 | Fix #29 loader bypass regardless | SSOT breach independent of BL-119 |
| D9 | DBs never in Git | two-nets design |
| D10 | Lane 1 copies state; lane 2 reconstructs (R1) | continuity + live reconstruction test |
| D11 | Raw executor reports never persisted | one IST truth |
| D12 | **REVERSED 2026-08-04** (was: private `.venv` per lane): central canonical environments, one ACTIVE per dependency world; lane 2 has no venv. **Precision:** central envs eliminate environment DUPLICATION; concurrent dependency-contract divergence is prohibited PROCEDURALLY — by DEPENDENCY_MAINTENANCE classification, SERIAL_WITH_ALL, and fail-closed preflight — not by directory structure | `package=false` (A1) makes venvs pure third-party stores; halves env count |
| D13 | No mandatory sync during work; automatic SYNC REQUIRED after foreign merge; resync checklist §4.11 | throughput + fail-closed + drift recovery |
| D14 | Operator-only live Git (executors capable but forbidden) | operator authority; relaxation only via §10 trigger |
| D15 | Two-axis backlog model + execution classification; AP-9 split; candidate-matrix-not-NxN; concept mandatory fields | planning substrate; bounded APs |
| D16 | AP-9a roles per §5.5 | judgments = architecture work; transcription is not |
| D17 | `requires` authoritative; matrix = sole pair-verdict authority; canonical pair IDs | single source per truth |
| D18 | Superseded by D21. Residual: guard preflight blocks undeclared dependency diffs | root cause removed rather than priced |
| D19 | Cross-repo ordering + PENDING_BL119_ACTIVATION mechanism (§4.2, chosen over move-all-after-AP-12) | prevents contract-ahead-of-code drift; keeps AP-10 rehearsable |
| D20 | Rehearsal branch per §4.12; carries no dependency change | defined content, drills, retirement |
| D21 | Operating modes PARALLEL / MAINTENANCE_STOPPAGE; three mutation classes M1/M2/M3 (§4.13); M1 = branch-owned development mutation with recorded ownership | dependency changes are exclusive serialized events AND fully testable before integration |
| D22 | `Gepetto_Os` naming: repo = organism, `Gepetto` = package; no namespace refactor | resolves `D:\Gepetto\Gepetto` ambiguity without code churn |
| D23 | Every `uv` command forbidden in lane-2 worktree; canonical interpreters invoked directly; **maintenance owner runs uv only in `D:\Gepetto_Os` during M1** | one accidental `uv run` would silently create a private venv |
| D24 | File-lock precondition: all worktree Python processes stopped before any central-env mutation (M1 initial sync, M2, M3) | Windows file locking |
| D25 | Stoppage forbids ALL second implementation BLs incl. PM-only/docs | deliberate simplicity (operator ruling) |
| D26 | Provenance preflight (§4.13) mandatory for lane-2 execution, Codex smoke, guard, AP-10 | green tests against the wrong branch = worst silent failure |
| D27 | Lane acceptance proven in AP-7, hardened in AP-10 — never in AP-5 | lane 2 does not exist before AP-7 |

Rejected (closed): two clones · permanent master checkout · third integration worktree · generic multi-root governance · concurrent full stacks. (Former "shared `.venv` rejected" reversed by D12/D21.)

uv contract: two active canonical envs (§4.13); no global `UV_PROJECT_ENVIRONMENT`; no foreign `VIRTUAL_ENV`; integration validates both worlds; pyproject conflicts resolved semantically inside MAINTENANCE_STOPPAGE only; NEVER hand-merge uv.lock markers; regenerate per mutation classes M1–M3.

---

## 7. Affected Surfaces

| Surface | Repo | Change | Refs |
|---|---|---|---|
| master.md · BacklogMaster.md · DevelopmentconceptMaster.md · this concept | PM | topology, gates, team contract §5.4, card format §5.1, matrix §5.2, operating modes, pending-activation markers | #51, #58, §4.2/4.13 |
| Active_Development_Lanes.md (schema §4.14) · Info_Transfer.lane-{1,2}.md | PM | new | #68 |
| canonical CLAUDE.md/AGENTS.md + tracked bootstraps + PM locator (+ Spark-side per O4) | PM+Eng | new contracts; AP-2b seam | #53/54/69, O4 |
| engineering .gitignore + workspace/ untracking | Eng | AP-2b; Spark relic | #63 |
| setup.ps1 | Eng | validation; creates BOTH central envs | #15, #44 |
| smoke_test.ps1 | Eng | venv path fix | #16 |
| config/loader.py | Eng | ENV_OVERRIDES keys | #21 |
| M2/service.py · workerbee/http_adapter.py | Eng | loader adoption; ports/peers config-resolvable | #29–31 |
| runtime.json · router.yaml | Eng | port/CORS consolidation; retire python_bin | #22/23/32 |
| claude_desktop_mcp.json.template | Eng | .venv layout + `D:\Gepetto_Os` placeholders | #28 |
| fact sheets + runbooks (8+) | Eng | root + basetemp fixes | #55, #59 |
| tools/dev-lanes.ps1 (dependency-surface + provenance preflight) + lane-2 execution wrapper + disposable-repo tests | Eng | guard + provenance | §4.8, §4.13, D26 |
| stale comments | Eng | sweep | #2/11/62 |
| governance.db | local | workspace_root rewrite w/ discipline | #35/36 |
| local configs · tunnel dir · Claude Desktop config | local | per §4.10 (`D:\Gepetto_Os`) | #24–27, #66/67/70 |
| Spark/DA deploy surfaces + Spark agent contracts | Eng/local | per O2/O4 | TBD |

Watch thresholds: split any AP touching >5 production modules, >2 semantic domains, a persisted schema, or >1 WO / 1–2 executor responses. AP-4 pre-split 4a/4b.

---

## 8. Work Packages

Commits: AP-1 → PM repo; AP-2b+ → `feature/bl-119-parallel-topology`. No AP starts while a prior load-bearing acceptance is open.

| AP | Phase | Content (refs) | Commit |
|---|---|---|---|
| 0-rest | Boot | O1–O4, read-only, branchless (`D:\Lab` + Spark read-only) — DONE 2026-08-04 | — |
| 0d | Boot | close O1–O4 → freeze §3 + manifest (full binding matrix) → persist this concept as v2.0 APPROVED + update master.md/BacklogMaster = final PM commit in `D:\Lab` — DONE except commit | last commit in old working copy (operator) |
| 1 | Boot | PM repo per §4.1/2 · canonical contracts incl. Spark chain (fold r41/r42 as existing authority; retire #53/54 + r44) · Info_Transfer split · manifest persisted · runbook roots (#58) | PM repo |
| 2a | Boot | clone `D:\Gepetto_Os` · verify · **immediate feature branch (operator)** · **create both central envs (§4.13)** (#41/44) · local configs (#24–27) · lane-1 DB copy+lineage (#34–36/39) · operator smoke: Workbench boots (#9) | — (machine ops) |
| 2b | Boot | untrack workspace/ · ignore rule · bootstraps + PM locator · retire r3 tool + r9 ignore rules | `refactor(infra): decouple engineering and pm repositories` |
| 3 | Boot | #15 validation · #16 fix · #2/11/62 sweep · retire #22/#63 | `refactor(infra): harden startup paths` |
| 4a | Boot | loader SSOT: #29 kill direct read · #30/31 config-resolvable · #21 ENV keys | `refactor(infra): consolidate service configuration` |
| 4b | Boot | #23/32 port/CORS · #28 template · worker_instructions PM semantics (r1/r2) · #35/36 governance rewrite (GEPETTO_PM_HOME cut is trivial per O1) | `refactor(infra): harden development adapters` |
| 5 | Boot | lane basetemps → master.md §3 (#51) · #55 drift · **dependency-surface preflight + provenance preflight/wrapper + central-env non-mutation checks (unit/wrapper level — D27: no lane-2 claims)** | `test(infra): isolate development lanes` |
| 6 | Boot | provenance net-new: manifest field + `git rev-parse` at build (r13/r25) · bundle output convention + ignore (r14) · final deploy from verified master · staging singleton documented (r16) | `refactor(infra): harden spark deployment` |
| 7 | Constr | lane-2 worktree + `feature/bl-119-lane2-rehearsal` (§4.12) · **first real concurrent T1 proof from BOTH worktrees (D27)** · canonical-interpreter + no-private-venv + provenance proof (D26) · Codex contract decided + smoke · lane-2 DBs via golden path | `feat(infra): enable second ai lane` |
| 8 | Constr | dev-lanes.ps1 per §4.8 incl. both preflights · disposable-repo test matrix | `feat(infra): add fail-closed integration` |
| 9a | Constr | roles §5.5: Lead normalizes `requires` stock · derives startable set · adjudicates verdicts · marks DEPENDENCY_MAINTENANCE candidates · matrix into BacklogMaster · card format §5.1 · maturity decision · **PENDING_BL119_ACTIVATION markers** | `docs(backlog): add dependency and concurrency model` |
| 9b | Constr | master.md + DevelopmentconceptMaster full standard (PENDING markers): team contract §5.4 · operating modes §4.13 · Claude Code OR Codex lane-assigned · AP-0-as-IST variant · fork-at-assignment · trailing-until-SYNC · T0–T3 policy · mandatory sections §5.3 · matrix maintenance duty · WOs ≤5 KiB · operator-only Git | `docs(process): define two-team development contract` |
| 9c | Constr | Active_Development_Lanes.md per §4.14 (incl. env_ownership + pending markers) · concrete pairing · SYNC REQUIRED §4.11 · SERIAL_GLOBAL registry: Spark, Ollama, tunnel :8085, live Workbench, deploy staging (r16), taskkill scope (r37), designated tunnel root | `docs(process): activate lane state` |
| 10 | Constr | §9 manual matrix + live rebinds (#66/67/70 → `D:\Gepetto_Os`) · both integration directions via rehearsal branch · guard drills incl. abort · **adversarial repetition of concurrent-T1 + provenance checks (D27)** · **full stoppage rehearsal: entry → M1 branch-owned mutation + test → exit incl. M2 → UNDECLARED block → abort incl. M3 → lane-2 resumption** · PM recovery · rollback proof · rehearsal branch retirement | — |
| 11 | Constr | findings collector | `chore(infra): bl-119 findings cleanup` |
| 12 | Constr→Op | final docs · T3 from `D:\Gepetto_Os` · operator merge+tag · **flip PENDING_BL119_ACTIVATION → ACTIVE (D19)** · archive old root · two-lane process + operating modes normative | `docs: complete bl-119 parallel topology` |

---

## 9. Testing

| Gate | Trigger |
|---|---|
| T1 | every AP commit (WO declares exact selection; fail closed to T3) |
| T2 | AP-4a domain-contract change (M²/S5/config owners) |
| T3 | root/config/dependency/global-fixture/uncertain/conflict changes · before AP-4 close · final merge/tag · every MAINTENANCE_STOPPAGE exit (M2 step 6) |

Automated coverage: root/PM/lane resolution · startup validation · adapter config validation · governance boundary preservation · lane-isolated resources · both dependency worlds · guard state/lock/failure matrix + dependency-surface preflight + provenance preflight (disposable repos) · Spark source/reservation contract.

Manual matrix (AP-10): Workbench from `D:\Gepetto_Os` (central envs, migrated DBs) · Claude MCP post-#70-rebind reaches Eng+PM · tunnel post-#66/67-rebind from designated root, no connector recreation · Codex from lane 2 via canonical interpreters (no private venv, provenance green) · 2 concurrent representative T1 groups from both worktrees against shared envs, zero mutation, adversarial repetition · both integration directions via rehearsal branch; failures abort cleanly · full stoppage rehearsal (entry → M1 mutation + branch-owned testing → exit M2 → UNDECLARED_DEPENDENCY_MAINTENANCE block → abort M3 → lane-2 resumption) · SYNC REQUIRED blocks until cleared · Spark deploy records source, final deploy from verified master, DA green · PM remote recovery proven · old-root rollback proven · rehearsal branch retired · PENDING markers flipped only in AP-12 · final T3 green.

**Acceptance conditions (binding):** exactly two ACTIVE canonical environments exist in the target topology (frozen `D:\Lab` envs may persist unreferenced) · lane 2 never creates/syncs a private environment · lane-2 execution provably runs lane-2 code (provenance) · NORMAL BLs cannot modify dependency-contract surfaces unnoticed · a maintenance BL is fully testable against its branch-owned environment BEFORE integration (M1) · DEPENDENCY_MAINTENANCE ⇒ SERIAL_WITH_ALL automatically · one implementation team during stoppage · central envs synchronized only per M1/M2/M3 · paused branch cannot resume before sync + impacted gates · no dependency-maintenance state exists only in chat · pre-BL-119 process stays normative until AP-12 flips the PENDING markers.

Comparison baseline: `master@4491c4b3` · 3,069 passed + 4 skipped.

---

## 10. Deferred (renegotiable)

| Item | Trigger |
|---|---|
| >2 lanes | third routine executor |
| Concurrent full stacks | concrete consumer |
| Port namespace allocator | parallel port-using T1 needed |
| Multi-root governance | `D:\` boundary unacceptable |
| Automated compatibility mapping | BL-118 reconceived + productive |
| Automated lane scheduler | manual allocation too costly |
| Relaxed commit policy (executor-committed working branches) | operator orchestration load measurably becomes the bottleneck |
| Softening stoppage for PM-only/doc BLs | D25 simplicity cost exceeds benefit in practice |
| PM history extraction | concrete audit need |
| ACTIVE/STAGING/FALLBACK deploy lifecycle | autonomous E³ lifecycle |
| Automatic conflict resolution | explicit operator reversal only |
| Old-root deletion | weeks of stable `D:\Gepetto_Os` operation |

---

## 11. Handoff

- **Done:** activation · AP-0a (#1–70) · AP-0-rest (r1–r48) · **AP-0d: §3 FROZEN, UNKNOWN = 0 global** · Triangle complete · operator sign-off · R4 CLOSED (private GitHub).
- **Decided (do not reopen):** §6 D1–D27 + rejected list.
- **FROZEN:** §3 + migration manifest; no re-scan.
- **Open blocking:** none for the final PM commit.
- **Open non-blocking:** backup retention · Codex contract mechanism + device-contract asymmetry r42 (AP-7) · designated tunnel root (AP-9c) · maturity taxonomy (AP-9a).
- **Next:** operator: final PM commit in `D:\Lab` (this concept as v2.0 + master.md/BacklogMaster update) + push → AP-1 (create `D:\Gepetto_PM`, private GitHub remote, recovery proof).
- **Careful APs:** 1 (PM cutover) · 2a (freeze+transfer+central envs) · 4a/4b (densest) · 9a (backlog adjudication, Lead) · 10 (rehearsal incl. full stoppage cycle).
- **Sequence:** 0-rest → 0d → 1 → 2a → 2b → 3 → 4a → 4b → 5 → 6 → 7 → 8 → 9a → 9b → 9c → 10 → 11 → 12.
- **References:** workspace/master.md · BacklogMaster.md · DevelopmentconceptMaster.md · Target_Architecture.md · Coding_Invariants.md · BL-118 stub (downstream).
- **Breakout:** `BL-119x` only for blocking architectural questions with own IST→concept→review cycle.

## 12. Work-Order Rules

≤5 KiB UTF-8 (over → split AP, never cut precision) · mark `read-only IST` | `implementation` · reference § anchors, never restate semantics · include: goal, IST pointer, 2–3 load-bearing gotchas, file/dir fences, acceptance checks, operator-ready Git commands · executor verifies live code before editing · no executor live Git · Git-mutating helper tests only on disposable repos.
