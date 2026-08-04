# BL-119 — Parallel AI Development and Repository Decoupling — Concept

**Version:** v1.2 · **Date:** 2026-08-04
**Status:** APPROVED — activation seam re-cut after the BL-052 abort (2026-08-04): activation requires the BL-052 abort cleanup merged to `master`, a clean baseline, and explicit operator authorization. The former precondition (BL-052 vLLM Pilot 1, corrections, same-combination rerun) is void — that campaign no longer exists.

## Premises (read first)

- **AI-for-AI.** Cold-start implementation contract; concise, actionable, verifiable.
- **Primary target.** Enable two AI teams to implement independent BLs concurrently on one canonical engineering history.
- **Quality target.** Use relocation as a system-wide stress test to remove brittle path, startup, test, adapter, environment, and deployment coupling.
- **Delegation.** Desktop chat owns architecture, WOs, review, and gates. Claude Code or Codex implements the lane-assigned AP. Mirko performs all live Git operations.
- **Artifact lifecycle.** This approved concept is persisted as the BL implementation contract. WOs and standalone handoffs remain chat artifacts only.
- **Cold-start rule.** §2 becomes frozen only after AP-0d. AP-local verification remains mandatory before edits.
- **Availability.** Gepetto may remain down during migration; no bridge or dual-active topology is required.
- **Rollback.** `D:\Lab` remains frozen and intact until final acceptance.
- **Scope is renegotiable.** §8 items reopen only on new evidence.
- **Sequence.** BL-052 abort cleanup merged to `master` → clean baseline → operator authorization → BL-119 → BL-118 reconception, then implementation.
- **Gate policy.** Current `master.md` T0/T1/T2/T3 policy governs; T1 per AP commit, T3 on declared global triggers and merge/tag.

**Operator rulings — 2026-07-31**

- `D:\` is a dedicated development drive and an accepted governance boundary.
- Codex capability is accepted; only Gepetto-specific bootstrap is verified.
- One engineering repo with two worktrees is selected; two independent clones and a third integration worktree are rejected.
- Shared project `.venv` is rejected; each lane/project owns its environment.
- Root relocation and lane creation remain one strategic BL because relocation exposes dependencies that must be removed for safe parallel work.

**Supersedes:** historical BL-119 card decisions requiring root retention at `D:\Lab`, one shared `.venv`, identical Claude/Codex pointer stubs, size `S`, and no Triangle review.

**Glossary:** lane = team + stable worktree + active feature branch; integration owner = finishing lane temporarily occupying `master`; PM repo = governance/backlog/concepts/contracts; `SYNC REQUIRED` = remaining lane must absorb current `master` before integration or new partner assignment.

---

## 1. Context

`D:\Lab` currently combines engineering code, PM documents, ignored agent contracts, environments, runtime state, adapter bindings, tests, and machine-local paths. BL-119 creates two stable development lanes and separates PM truth while using relocation to identify and remove hidden coupling.

**Target topology**

```text
D:\Gepetto\                       engineering repo / lane 1
D:\Gepetto-Worktrees\lane-2\      engineering worktree / lane 2
D:\Gepetto_PM\                    PM repo
```

**Teams**

| Lane | Team |
|---|---|
| 1 | Claude Desktop + Claude Code |
| 2 | ChatGPT Desktop + Codex |

**In scope:** AP-0 boundary analysis; engineering/PM transfer; relocation hardening; private environments; lane 2; agent contracts; test isolation; operator integration guard; simple two-lane scheduling; cutover and rollback.

---

## 2. IST — provisional ground truth

AP-0a–0d completes and freezes this section before implementation. Existing verified anchors:

- Git root is `D:\Lab`; Python package is child `Gepetto\`; imports use `Gepetto.*`.
- Root name is not part of the import contract; `[tool.uv] package = false`.
- Root-aware startup/persistence code derives root from script/module location, including `Gepetto/Start_Gepetto_Workbench.ps1`, `Gepetto/setup.ps1`, `Gepetto/config/loader.py`, and `Gepetto/persistence/db_registry.py`.
- Current root `.venv` embeds `D:\Lab` and must be recreated.
- Two dependency worlds exist: root and `Gepetto/EC/device_agents`.
- `CLAUDE.md`, `AGENTS.md`, and `.claude/` are ignored/untracked and absent from new worktrees.
- File-Service authorization is per-client `workspace_root`; `D:\` is accepted for development clients.
- `workspace/Info_Transfer.md` is an atomic-overwrite report channel and cannot serve two lanes.
- T1 is required per AP commit; T3 is serialized for global triggers and merge/tag.
- Spark is a remote exclusive resource. `D:\Lab.evidence` was deleted with the BL-052 abort; it is not a migration input and no binding to it remains.

AP-0 classifies every active binding as:

```text
SAFE | EDIT_CODE | EDIT_TRACKED_CONFIG | EDIT_LOCAL_CONFIG | MIGRATE_STATE
RECREATE | EXTERNAL_REBIND | RETIRE | ARCHITECTURAL_DECISION | UNKNOWN
```

`UNKNOWN > 0` blocks repository transfer.

---

## 3. Design

### 3.1 Staged cutover

1. BL-052 abort cleanup is merged to `master`; baseline is clean and green; operator authorizes activation; operator creates `feature/bl-119-parallel-topology`.
2. AP-0 completes the read-only boundary analysis and frozen migration manifest.
3. Create and secure `D:\Gepetto_PM`; prove remote recovery.
4. Freeze `D:\Lab` as migration source and rollback state.
5. Create `D:\Gepetto` with complete engineering Git history.
6. Implement all remaining APs only in target topology.
7. Cut over after final acceptance; archive `D:\Lab` as `D:\Lab_pre_BL119_backup`.

After freeze, `D:\Lab` receives no development or PM edits.

### 3.2 PM repository

`D:\Gepetto_PM` contains `master.md`, `BacklogMaster.md`, concepts, architecture, process documents, canonical agent contracts, lane state, and lane-specific executor reports.

```text
GEPETTO_PM_HOME=D:\Gepetto_PM
```

No consumer derives PM paths as `<engineering-root>\workspace`. Runtime code and tests do not require PM availability. PM and engineering commits/pushes remain independent.

### 3.3 Engineering lanes

```text
lane 1: D:\Gepetto                      feature/bl-a
lane 2: D:\Gepetto-Worktrees\lane-2     feature/bl-b
master: not checked out during normal work
```

Each lane owns:

- root `.venv`;
- Device-Agent `.venv` when required;
- branch/index/working tree;
- `.pytest_cache`, `.coverage`;
- lane-specific basetemps;
- lane-local test DB/config/log state.

Feature branches are pushed after each operator AP commit.

### 3.4 Root and adapter hardening

AP-0 evidence controls exact changes. Required end-state:

- engineering root derived from repository markers or script location;
- no active code hardcodes `D:\Gepetto`;
- startup validates `pyproject.toml`, `.python-version`, `.venv`, and required local config;
- PM paths resolve through `GEPETTO_PM_HOME`;
- Claude MCP and ChatGPT MCP HTTP Tunnel use explicit target interpreter/script paths and accepted `D:\` governance boundary;
- persisted governance changes use existing preview, backup/snapshot, mutation, invalidation, and verification discipline;
- Spark deploy records source branch/commit and final deployment originates from verified `master`;
- Windows engineering paths do not enter the Linux Device-Agent runtime contract.

### 3.5 Agent contracts and reports

Canonical contracts live in PM repo.

- Claude: tracked engineering-root `CLAUDE.md` imports canonical PM contract and binds current worktree.
- Codex: use deterministic central discovery if proven; otherwise generated hash-verified physical projection. No manual duplicate.
- Smoke occurs after lane 2 exists: correct worktree root, canonical contract path/hash, PM access, harmless read/test.

Reports:

```text
D:\Gepetto_PM\Info_Transfer.lane-1.md
D:\Gepetto_PM\Info_Transfer.lane-2.md
```

### 3.6 Test-resource policy

| Class | Rule |
|---|---|
| `LOCAL_PARALLEL` | worktree-local; concurrent |
| `NAMESPACED_PARALLEL` | external resource uniquely namespaced by lane |
| `SERIAL_GLOBAL` | fixed port, live DB, evidence writer, canonical T3, Spark |
| `UNKNOWN_SERIAL` | unclassified; serialized |

Lane basetemps:

```text
D:\Temp\pytest-exec-lane-1
D:\Temp\pytest-scoped-lane-1
D:\Temp\pytest-exec-lane-2
D:\Temp\pytest-scoped-lane-2
```

Canonical serialized:

```text
D:\Temp\pytest-integration
D:\Temp\pytest-gepetto
```

Lane acceptance requires two simultaneous representative T1 runs with private environments, separate basetemps, separate test DB/config, and no shared port/evidence writer.

### 3.7 Integration protocol

Preconditions: feature branch committed/pushed; declared gates green; clean worktree; no `SYNC REQUIRED`; `master` unoccupied; no integration lock/canonical gate.

```text
switch finishing worktree to master
fetch origin
fast-forward master
merge feature branch --no-ff --no-commit
validate both dependency worlds
sync environments
run integration gates
verify candidate integrity and unchanged origin/master base
operator commit + push
leave master
```

Conflict/red gate/dependency collision/remote race:

```text
abort → return to feature branch → merge current master there
→ resolve/test/commit/push → retry
```

No substantive correction directly on `master`.

### 3.8 Integration guard

Canonical tool: `D:\Gepetto\tools\dev-lanes.ps1`, executed from current `master` version.

Commands: `status`, `preflight`, `prepare`, `verify`, `abort`, `release`.

Allowed operator-invoked Git mutations: fetch, switch, fast-forward, `merge --no-ff --no-commit`, `merge --abort`.

Forbidden: commit, push, reset, clean, stash, force operations, branch deletion, conflict resolution.

Lock: `<git-common-dir>\gepetto-integration.lock` with `schema_version`, lane, branch, tested master, phase, timestamp.

Legal states:

```text
IDLE → INTEGRATING → VERIFIED → RELEASED
INTEGRATING → ABORTED → IDLE
```

Candidate integrity: test outputs outside worktree; staged candidate hash/file set unchanged; no unstaged tracked change; no new non-ignored untracked file; no unresolved index; no `git clean`. PowerShell 5.1 compatible and ASCII-only.

### 3.9 uv contract

Per lane/project:

```text
<lane>\.venv
<lane>\Gepetto\EC\device_agents\.venv
```

No global shared `UV_PROJECT_ENVIRONMENT`; no foreign active `VIRTUAL_ENV`. Integration always validates both dependency worlds.

If both branches changed the same dependency world: refuse integration; merge current master into feature branch; resolve `pyproject.toml` semantically; never hand-merge `uv.lock` conflict markers; regenerate from a known-valid baseline; check/sync/T3; commit/push feature resolution; retry.

### 3.10 Pairing and rolling synchronization

Before parallel start, record one lightweight decision:

```yaml
lane_pair:
  lane_1: BL-xxx
  lane_2: BL-yyy
  verdict: PARALLEL | CONDITIONAL | SERIAL
  checks:
    prerequisites:
    dependency_world:
    contract_schema:
    implementation_surface:
    global_resources:
```

When one BL merges, remaining lane becomes `SYNC REQUIRED`. It may continue local work but cannot integrate or receive a new partner.

Clear by merging current `master` into the remaining branch, syncing both dependency worlds, running declared impacted gates, pushing, and updating lane state.

Volatile state: `D:\Gepetto_PM\Active_Development_Lanes.md`, not `master.md`.

### 3.11 Spark exclusivity

Spark is not a third lane. One lane reserves it at a time; reservation records BL, branch, commit, and purpose. Final deploy uses verified `master`.

---

## 4. Decisions

| Decision | Rationale |
|---|---|
| One engineering repo, two stable worktrees | One history and shared remote-tracking truth; avoids clone synchronization |
| Relocate engineering repo to `D:\Gepetto` | Clean target topology and deliberate coupling stress test |
| Separate PM repo at `D:\Gepetto_PM` | PM truth independent from engineering branches |
| Preserve frozen `D:\Lab` until acceptance | Complete rollback without dual active truth |
| Accept `D:\` governance boundary | Dedicated development drive; no Windows-system exposure |
| Private environments per lane/project | Prevent dependency-state corruption |
| Codex capability accepted | Only Gepetto bootstrap requires smoke |
| AP-0 is full IST/freeze phase | Analysis is a deliverable and controls all hardening scope |
| No mandatory branch sync during normal work | Preserve parallel throughput |
| Automatic `SYNC REQUIRED` after foreign merge | Simple fail-closed two-lane rule |
| T3/Spark/global resources serialized | Preserve canonical evidence and shared-state safety |
| No automatic clean/reset/commit/push | Operator retains authority |

Do not reopen without new evidence: two clones; shared `.venv`; permanent master checkout; third integration worktree; generic multi-root governance; concurrent full Gepetto stacks.

---

## Coding Invariants Check

| # | Invariant | Verdict | Notes / Rationale |
|---|---|:---:|---|
| 1 | Interface First | PASS | Root, PM, lane, adapter, and guard contracts are explicit |
| 2 | Semantic Ownership | PASS | Engineering Git, PM Git, lane state, environments, and runtime state have one owner |
| 3 | Observable Encapsulation | PARTIAL | Guard/lock/report observability defined; no Epoptis integration added |
| 4 | No Cross-Domain Shortcuts | PASS | External adapters and governance mutation retain boundaries |
| 5 | Adapter at Boundaries | PASS | MCP, tunnel, Spark and filesystem bindings remain adapter/config concerns |
| 6 | Thin Orchestration | PASS | Guard coordinates Git/gates; owns no domain logic |
| 7 | Local Cohesion | PASS | Hardening split by startup, adapters, tests, and Spark |
| 8 | Deterministic Contracts | PASS | Fail-closed states, typed classifications, deterministic gates |
| 9 | Replaceable Implementations | PASS | Physical roots and executor-specific contracts become configurable |
| 10 | Architecture Before Convenience | PASS | Higher migration cost accepted to remove brittle coupling |

---

## 5. Affected Files

AP-0 freezes exact paths and estimates. Known minimum surfaces:

| File / Surface | Repo | Change | ~Lines |
|---|---|---|---:|
| `workspace/BL-119_Parallel_AI_Development_and_Repository_Decoupling_Concept.md` | PM/current | final concept | ~500 |
| `workspace/master.md` | PM | topology, gates/resources, Git process | ~40 |
| `workspace/DevelopmentconceptMaster.md` | PM | two executors, AP-0 IST variant, current gate policy | ~25 |
| `workspace/BacklogMaster.md` | PM | thin BL-119 card, sequencing, link | ~15 |
| `Active_Development_Lanes.md` | PM | new volatile lane state | ~40 |
| lane-specific `Info_Transfer` files | PM | new report channels | ~20 |
| canonical `CLAUDE.md` / `AGENTS.md` | PM | central contracts | TBD AP-0b |
| root agent bootstraps | Engineering | tracked import/projection | TBD AP-0b |
| `.gitignore` | Engineering | PM removal/local state rules | ~5 |
| `tools/dev-lanes.ps1` | Engineering | new integration guard | ≤350 |
| guard tests | Engineering | disposable-repo matrix | ≤450 |
| startup/config files | Engineering | AP-0a-proven hardening | TBD |
| test/gate tooling | Engineering | AP-0a-proven isolation | TBD |
| MCP/tunnel/governance surfaces | Engineering/local | AP-0b-proven changes | TBD |
| Spark/Device-Agent/evidence surfaces | Engineering/local | AP-0c-proven changes | TBD |

**Watch thresholds:** stop and split if one implementation AP touches >5 production modules, >2 semantic domains, introduces a persisted schema, or exceeds one WO/1–2 executor responses.

---

## 6. Work Packages

Activation precondition: BL-052 abort cleanup merged to `master`; clean canonical `master` with a green baseline; explicit operator authorization; operator creates `feature/bl-119-parallel-topology`; baseline commit and gates recorded.

| AP | Title | Content | Commit |
|---|---|---|---|
| **AP-0a** | Startup/config/test IST | read-only roots, interpreters, venvs, DBs, ports, fixtures, gates | — |
| **AP-0b** | MCP/tunnel/governance/PM IST | read-only external bindings, client roots, contracts, reports, PM paths | — |
| **AP-0c** | Spark/Device-Agent/evidence IST | read-only deploy source, SSH, agent project, evidence return | — |
| **AP-0d** | IST synthesis | resolve decisions; freeze migration manifest; `UNKNOWN=0` | `docs(infra): freeze bl-119 migration contract` |
| **AP-1** | PM repository | create/push/recover PM repo; canonical contracts/report channels | `refactor(infra): separate pm repository` |
| **AP-2** | Engineering transfer | freeze `D:\Lab`; create `D:\Gepetto`; recreate base environments | `refactor(infra): establish engineering repository` |
| **AP-3** | Startup/config hardening | implement AP-0a-proven root/start/config corrections | `refactor(infra): harden startup paths` |
| **AP-4** | Adapter/governance hardening | implement AP-0b-proven MCP/tunnel/PM/governance corrections | `refactor(infra): harden development adapters` |
| **AP-5** | Test/environment isolation | lane resources, DB/config isolation, parallel T1 proof | `test(infra): isolate development lanes` |
| **AP-6** | Spark/Device-Agent hardening | implement AP-0c-proven deploy/evidence corrections | `refactor(infra): harden spark deployment` |
| **AP-7** | Lane 2 | create stable worktree; private environments; Codex contract/smoke | `feat(infra): enable second ai lane` |
| **AP-8** | Integration guard | guard, lock schema, candidate integrity, disposable-repo tests | `feat(infra): add fail-closed integration` |
| **AP-9** | Lane process/docs | lane state, pairing, `SYNC REQUIRED`; update process documents | `docs(process): define parallel ai development` |
| **AP-10** | Cutover rehearsal | both integration directions; Workbench/MCP/tunnel/Spark/evidence/rollback smoke | — |
| **AP-11** | Findings collector | BL-caused or touched-surface small fixes; larger → backlog | `chore(infra): bl-119 findings cleanup` |
| **AP-12** | Docs + merge | final concept/process docs, T3, operator merge/tag, archive old root | `docs: complete bl-119 parallel topology` |

No AP begins while a prior load-bearing acceptance is open.

---

## 7. Testing

**Gate policy:** current `master.md` T0/T1/T2/T3 rules. AP WO declares exact gates. T3 required for root/config/dependency/global-fixture/uncertain/conflict changes and final merge/tag.

**Automated:** root/PM/lane resolution; startup validation; adapter config validation where testable; governance boundary preservation; lane-isolated resources; both dependency worlds; guard state/lock/failure matrix; Spark source/reservation contract.

**Manual final matrix:**

- Workbench starts from `D:\Gepetto`.
- Claude MCP reaches engineering and PM under accepted `D:\` boundary.
- ChatGPT MCP HTTP Tunnel uses correct target, interpreter, client identity, and PM path.
- Codex works from lane 2 with canonical contract and PM access.
- Two representative T1 groups run concurrently without shared mutable resources.
- Both lanes can integrate against current master; failures abort cleanly.
- `SYNC REQUIRED` blocks reassignment and own integration until cleared.
- Spark deploy records source and final deploy uses verified master.
- Device Agent health/command/return path remains green.
- PM remote recovery and old-root rollback are proven.
- Final T3 is green from `D:\Gepetto`.

Baseline commit, test count, and exact Golden-Path command are taken from `workspace/master.md` §3/§6 at operator-authorized activation and recorded in AP activation state.

---

## 8. Deferred (renegotiable)

| Item | Trigger |
|---|---|
| More than two lanes | third routine executor |
| Concurrent full Gepetto stacks | concrete consumer |
| Multi-root governance | `D:\` boundary becomes unacceptable |
| Port namespace allocator | parallel port-using T1 becomes necessary |
| Automated compatibility mapping | BL-118 reconceived and productive |
| Automated lane scheduler | manual two-lane allocation becomes costly |
| PM history extraction | concrete audit need |
| ACTIVE/STAGING/FALLBACK | autonomous E³ deployment lifecycle |
| Automatic conflict resolution | explicit operator reversal only |

---

## 9. Handoff

- **Status:** v1.2 APPROVED; implementation blocked until the BL-052 abort cleanup is merged to `master` with a clean green baseline and the operator explicitly authorizes activation.
- **Decided:** §4. Do not reopen worktrees vs. clones, private environments, accepted `D:\` boundary, or AP-0-as-IST absent new evidence.
- **Ground truth:** §2 is provisional until AP-0d; named read-only outputs AP-0a–0c must be reproduced into §2 before hardening.
- **Open blocking:** BL-052 abort cleanup merged plus operator activation authorization; AP-0 `UNKNOWN=0`; PM remote/recovery target before AP-1 cutover.
- **Open non-blocking:** backup retention duration; final Codex contract mechanism selected in AP-7.
- **Next:** after activation, AP-0a read-only WO.
- **Careful APs:** AP-1 PM cutover, AP-2 source freeze/transfer, AP-10 cutover rehearsal.
- **Sequencing:** AP-0a → 0b → 0c → 0d → AP-1…AP-12; Mirko performs Git operations and final smoke actions.
- **Baseline:** captured at operator-authorized activation from `master.md` §6; target branch `feature/bl-119-parallel-topology`.
- **References:** this concept; `workspace/master.md`; `workspace/BacklogMaster.md`; `workspace/DevelopmentconceptMaster.md`; `workspace/Target_Architecture.md`; `workspace/Coding_Invariants.md`; the BL-118 concept (stub — downstream of BL-119 and requiring reconception before implementation).

### Breakout sessions

Use `BL-119x` only when AP-0 or implementation finds a blocking architectural question requiring its own IST → concept → review cycle. It uses the parent branch and closes only when folded back into this concept/handoff.

---

## 10. Work Orders

One WO per AP/sub-AP. WOs are chat artifacts only and are never persisted.

- Hard limit ≤5 KiB UTF-8; over budget means split AP, never remove precision.
- Mark `read-only IST` or `implementation`.
- Reference § anchors; do not restate concept semantics.
- Include goal, exact IST pointer, 2–3 load-bearing gotchas, file/dir fences, acceptance checks, and operator-ready Git commands.
- Executor verifies live code before editing.
- Claude Code/Codex perform no live Git operations.
- Git-mutating helper tests use disposable repositories only.
