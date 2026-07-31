# BL-120 — Development Tooling Assessment & Capability Shortlist — Concept

**Version:** v0.5 · **Date:** 2026-07-31 · **Status:** DRAFT — persisted early by operator ruling; not implementation authority until Triangle-approved

## Premises (read first)
- **Purpose first.** This BL reduces a broad tool candidate set to a small, evidenced Gepetto shortlist. It does not design the future EC capability architecture.
- **Operator-authorized lifecycle exception.** The operator requested persistence of this v0.1 draft before Triangle approval so `BacklogMaster.md` can stay thin and point to one evolving truth document. This draft may be edited in place; implementation starts only after approval.
- **Real-repository evidence.** Tools are judged against the live Gepetto repository, test suite, documentation, and development workflow—not vendor claims or synthetic examples.
- **One provider per redundant category.** Competing tools are compared; Gepetto does not retain several tools that solve the same problem without a demonstrated second use.
- **Productivity before diagnosis.** While the backlog is overloaded, only tools that directly shorten or protect current work are activated. Tools whose main output is a new finding list remain classified but unrun until Gepetto has capacity to act on the results.
- **No gate by enthusiasm.** A successful pilot does not automatically create a mandatory gate. Gate adoption requires a separate explicit decision.
- **Findings do not expand this BL.** Tool findings are recorded and classified. Product-code fixes become existing/new BL work unless required to make the tool pilot valid and bounded to one small AP.
- **Flexible future integration.** Provider replaceability, headless execution, structured output, and platform support are recorded because retained tools may later be exposed through EC. No adapter framework is built here.
- **Parallel-work fence.** While BL-052 is active, a Quick Win may not read, scan, test, benchmark, configure, or modify the active Gepetto code/test estate; may not compete materially for CPU/I/O; and may not use `workspace/Info_Transfer.md`. Only isolated operator/review utilities and paper assessment are activatable.

**Glossary:**
- **Pilot** = bounded real-repository execution.
- **KEEP-NOW** = retain and integrate during this BL because benefit is clear and integration is trivial.
- **KEEP-LATER** = retain on the shortlist; material integration requires a follow-up BL.
- **COMPARE** = evaluate against direct competitors before selection.
- **DEFER** = useful only after a concrete trigger.
- **REJECT** = insufficient Gepetto value or redundant after paper review/pilot.
- **Provider** = external tool implementing a possible future Gepetto capability.

---

## 1. Context

Gepetto already uses `uv`, `pytest`, integrated `pytest-xdist`, and ad-hoc `cloc`; Ruff adoption is separately tracked by BL-112 and deterministic test-impact selection by BL-118. A consolidated research set now contains overlapping linters, type checkers, architecture tools, test-quality tools, security scanners, metrics tools, profilers, database viewers, and task runners.

The immediate need is not a broad tooling platform. The need is to:

1. gain immediate productivity or test-quality improvements where integration is easy;
2. remove unsuitable and redundant candidates;
3. select at most one preferred provider per retained category;
4. preserve specialist tools only where a concrete future use exists;
5. produce a compact shortlist that can later be assigned to Gepetto system capabilities.

**In scope:** pilot execution, comparison, evidence capture, KEEP/DEFER/REJECT decisions, trivial retained-tool integration, final shortlist, and a non-normative future-process sketch.

---

## 2. IST — document/operator-verified ground truth (2026-07-30)

| # | Current fact | Source / consequence |
|---|---|---|
| 2.1 | `uv` is the project/package foundation and Python management direction. | `master.md`; not reassessed here. |
| 2.2 | `pytest` is the test foundation; T0/T1/T2/T3 policy is defined in `master.md`. | Tool pilots must not silently weaken gate policy. |
| 2.3 | Ruff adoption is BL-112. | BL-120 may reference Ruff as an existing category decision but does not absorb BL-112. |
| 2.4 | Deterministic test-impact selection is BL-118. | `pytest-testmon` may later be a comparator, never an implicit replacement. |
| 2.5 | Working commits use `--no-verify`; merges into `master` run with hooks active. | Prek/pre-commit integration is not an immediate need. |
| 2.6 | `cloc` has been used ad hoc for LOC/comment counts. | SCC must prove additional value; speed alone is insufficient. |
| 2.7 | Windows is the primary development/control environment; target execution also includes Linux/ARM64 device paths. | Every pilot records supported and actually tested platforms. |
| 2.8 | The suite and active BL-052 work are still changing. | AP-1 captures the exact baseline commit, suite count, Python/uv versions, and timings before comparison. |
| 2.9 | No general EC development-tool provider architecture exists. | Future suitability is scored only; no adapter or capability contracts are built here. |
| 2.10 | `pytest-xdist` was already compared, integrated as a dev dependency in the `notOP` group, locked through `uv.lock`, covered by test/config changes, and committed during BL-052 work. The measured suite runs were substantially faster and Claude Code receives an immediate inner-loop benefit. | Final verdict: KEEP-NOW / EXISTING. BL-120 does not repeat the pilot; AP-1 records the exact live version, configuration, commit anchor, commands, and measured timings. |
| 2.11 | `pytest-timeout` 2.4.0 was tested ephemerally on commit `2abe23dad00d9669db2ea50abca393e1dc5562b3`. Full xdist results were unchanged and showed no material overhead; serial timeout diagnostics were clean. On Windows+xdist, however, the timed-out worker appeared as `Not properly terminated`/crashed, was replaced, and no timeout stack reached the controller. | Final verdict: DIAGNOSTIC-ON-DEMAND / CONDITIONAL. Do not install or enable canonically; use ephemerally only when investigating a suspected hang. Source: `workspace/Info_Transfer.md` T-TIMEOUT report. |
| 2.12 | T-XDIST2 attempted to compare `auto/load`, `logical/load`, `auto/worksteal`, and `logical/worksteal` on commit `ba6b02cf990f726d5fe1fe0d139768b279777213`. The detached worktree lacked the gitignored LLMAC ledger/evidence-root state, so the baseline produced six environment-only failures and the comparison stopped before any variant ran. | Verdict: INVALID-SPIKE, not KEEP/REJECT evidence. Retain `-n auto --dist load`; repeat only after the isolated test environment can reproduce the green executor baseline without importing productive state. Source: `workspace/Info_Transfer.md` T-XDIST2 report. |
| 2.13 | The remaining tool candidate set is research-derived, not yet live-verified against Gepetto. | Initial classifications below are hypotheses, not final verdicts. |

### AP-1 live capture required before tool execution

- repository commit and branch;
- Python and `uv` versions;
- installed project/dev dependencies;
- current pytest commands and baseline durations, including the integrated xdist path and serial comparison where still reproducible;
- exact xdist version, `notOP` declaration, `uv.lock` anchor, configuration/test changes, and integration commit;
- current Ruff/coverage/tool configuration, if any;
- existing CI/hook/task-runner files;
- current `cloc` command and output format used by the operator.

---

## 3. Assessment design

### 3.1 Funnel

| Stage | Action | Output |
|---|---|---|
| **A — Immediate pilots** | Run simple, likely-useful tools with minimal setup. | KEEP-NOW / KEEP-LATER / REJECT |
| **B — Redundancy comparisons** | Run direct competitors on the same Gepetto slices and criteria. | one preferred provider per category |
| **C — Specialist pilots** | Test only candidates needing properties, mutation scope, profiler workloads, or operator inspection. | KEEP-LATER / DEFER / REJECT |
| **D — Shortlist** | Consolidate retained providers and future-use hints. | final shortlist + follow-up BL proposals |

### 3.2 Evaluation record

Every tested tool gets one compact record:

| Field | Required evidence |
|---|---|
| Tool identity | version, install/run method, license/source |
| Environment | commit, Python, OS/platform, relevant config digest |
| Command | copy-paste runnable |
| Runtime | wall time; peak resource use where material |
| Actual findings | count, examples, severity, whether actionable |
| Noise | false positives, duplicates, unclear findings |
| Workflow impact | faster/slower/easier/harder than current path |
| Integration effort | none, config-only, dependency, code, external binary |
| Automation fitness | headless CLI, stable exit codes, machine-readable output |
| Redundancy | existing tool/candidate overlap |
| Verdict | KEEP-NOW / KEEP-LATER / COMPARE / DEFER / REJECT |
| Follow-up | none, integrate in this BL, or named follow-up BL proposal |

### 3.3 Pilot discipline

- Prefer ephemeral execution (`uv run --with`, `uvx`, or standalone temporary binary) before changing project dependencies.
- A rejected pilot leaves no dependency/config residue.
- A retained tool is pinned or otherwise reproducibly resolved before integration.
- Scan findings are evidence, not automatic fix instructions.
- No automatic code-modifying mode is used during assessment except a dedicated dry-run/diff preview.
- Same-category candidates run on the same commit, scope, and configuration assumptions.

### 3.4 KEEP-NOW threshold

A tool may be integrated in this BL only when all are true:

1. clear observed benefit on Gepetto;
2. low false-positive/noise burden;
3. trivial integration—dependency/config/command only, no new architecture;
4. no conflict with BL-112, BL-118, or test-gate policy;
5. removal remains simple;
6. exact routine invocation and ownership are documented.

Everything else becomes KEEP-LATER or DEFER.

---

## 4. Initial candidate classification

These are starting hypotheses; pilot evidence may change them.

### 4.1 Existing or separately owned

| Tool | Initial class | Treatment |
|---|---|---|
| **uv** | EXISTING | keep; no reassessment |
| **pytest** | EXISTING | test foundation |
| **pytest-xdist** | KEEP-NOW / EXISTING | integrated and proven; scheduler/worker retuning remains UNMEASURED because T-XDIST2 was invalidated by detached-worktree environment drift |
| **pytest-timeout** | DIAGNOSTIC-ON-DEMAND | tested; no canonical integration because Windows+xdist loses useful timeout diagnostics and reports worker crash |
| **Ruff** | EXTERNAL-BL | BL-112 remains sole adoption owner |
| **cloc** | CURRENT-UTILITY | reference in LOC comparison |
| **BL-118 selector** | EXTERNAL-BL | Gepetto-native test-impact owner |

### 4.2 Parallel-safe Quick Wins while BL-052 is active

| Priority | Tool | Immediate use | Activation rule |
|---:|---|---|---|
| 1 | **delta** | Human-readable Git/unified diffs: syntax highlighting, intraline changes, navigation, optional side-by-side. | Install only; pilot on copied/static diff input. No global Git config and no active-repo read. |
| 2 | **bat** | Faster operator reading of Markdown, code, logs, and reports with syntax, line numbers, paging, and Git markers. | Install only; pilot on copied/static files outside the active repo. |
| 3 | **fd + fzf** | Fast interactive file discovery and fuzzy selection for operator navigation. | Paper/installation check only; no indexing or scan of `D:\Lab` while BL-052 runs. |
| Reserve | **difftastic** | Syntax-aware structural diff for refactor-heavy changes. | Compare with delta only after a static representative diff set exists; do not retain both without distinct value. |

**Current next action:** delta first. It yields direct review value without repo execution, dependency changes, or BL-052 resource contention. Reports use a dedicated BL-120 artifact or terminal output, never `workspace/Info_Transfer.md`.

### 4.3 Activation classes under current backlog pressure

Low execution cost alone is insufficient. A tool is activated now only when it reduces current effort; tools that mainly produce new findings are deferred until those findings can be processed.

| Tool | Primary effect | Current class |
|---|---|---|
| **pytest-xdist** | directly reduces test wall time | KEEP-NOW / DONE |
| **pytest-timeout** | protects a suspected-hang investigation, but degrades Windows+xdist diagnostics | DIAGNOSTIC-ON-DEMAND |
| **Ruff** | formatting/autofix and faster feedback | PRODUCTIVITY — owned by BL-112 |
| **BL-118 selector** | reduces unnecessary test execution | PRODUCTIVITY — owned by BL-118 |
| **pytest-randomly** | discovers order/state defects | QUALITY-CAMPAIGN / DEFER |
| **pytest-cov / coverage.py** | exposes coverage gaps and test-to-code evidence | QUALITY-CAMPAIGN / DEFER |
| **Deptry** | generates dependency-hygiene findings | QUALITY-CAMPAIGN / DEFER |
| **Lychee** | generates documentation repair findings | QUALITY-CAMPAIGN / DEFER |
| **Complexipy** | generates maintainability/refactor candidates | QUALITY-CAMPAIGN / DEFER |
| **Gitleaks** | may create secret-remediation/rotation work | OPERATIONAL-MONITORING / DEFER absent incident |
| **OSV-Scanner** | time-sensitive vulnerability findings requiring response | OPERATIONAL-MONITORING / DEFER until response process exists |
| **SCC vs cloc** | additional metrics, no direct speed gain | METRICS / DEFER |

### 4.4 Stage B — direct comparison groups

#### Type checking

| Tool | Role |
|---|---|
| **Basedpyright** | strict established reference candidate |
| **Pyrefly** | modern high-performance challenger |
| **ty** | Astral/uv ecosystem challenger |
| **Pyright** | reserve reference only if Basedpyright behavior makes the fork distinction material |

**Selection rule:** one preferred type checker or no adoption. Compare real errors, false positives, Pydantic/dataclass/protocol behavior, Python 3.14 support, baseline adoption, runtime, and output stability.

#### Architecture/import enforcement

| Tool | Role |
|---|---|
| **Tach** | module-boundary/public-interface candidate |
| **Import-Linter** | declarative import-contract candidate |
| **Grimp** | underlying/query library; not a primary CLI candidate unless a future custom graph consumer requires it |

**Selection rule:** Tach or Import-Linter, not both, unless each proves a distinct non-overlapping Gepetto use.

#### Mutation testing

| Tool | Role |
|---|---|
| **pytest-gremlins** | primary pytest-native pilot |
| **mutmut** | fallback only if pytest-gremlins is unreliable or unsuitable |

#### LOC/metrics

| Tool | Role |
|---|---|
| **cloc** | current baseline |
| **SCC** | challenger |
| **Tokei** | paper-reject unless cloc/SCC leave a demonstrated gap |
| **Complexipy** | separate cognitive-complexity question |
| **Lizard** | paper-reject: redundant general complexity metrics |
| **Radon** | paper-reject: redundant Python metrics/maintainability scoring |

### 4.5 Stage C — specialist pilots

| Tool | Triggered pilot | Initial class |
|---|---|---|
| **Hypothesis** | write properties for 2–3 deterministic contract slices | KEEP-CANDIDATE / SPECIALIST-PILOT |
| **pytest-gremlins** | mutate the same critical slices after baseline coverage | SPECIALIST-PILOT |
| **Vulture** | audit one representative code area; measure false positives | SPECIALIST-PILOT |
| **Datasette** | operator tests read-only inspection of copied SQLite DBs | SPECIALIST-PILOT |
| **Scalene** | profile one known CPU/GPU/memory-relevant workload | SPECIALIST-PILOT |

### 4.6 Deferred until a concrete trigger

| Tool | Reopen trigger |
|---|---|
| **Memray** | confirmed allocation leak or Scalene indicates unresolved memory behavior |
| **CrossHair** | small pure typed contracts need counterexample search beyond Hypothesis |
| **Semgrep** | a concrete Gepetto-specific rule is not expressible by Ruff/architecture tooling |
| **pytest-testmon** | BL-118 calibration/comparison phase needs observed test-to-code evidence |
| **Just** | repeated operator/LLM command errors justify a project command runner |
| **Poe the Poet** | only if Just is unsuitable and pyproject-local task ownership is clearly preferable |
| **Prek** | hook strategy changes from current manual working-commit governance |
| **sqlite-utils** | controlled offline analysis/import workflow exists; never generic live-DB mutation |

### 4.7 Initial paper rejects or reserves

| Tool | Initial decision | Reason |
|---|---|---|
| **Tokei** | REJECT/RESERVE | no expected value beyond cloc/SCC |
| **Lizard** | REJECT | redundant with simpler complexity choices |
| **Radon** | REJECT | overlapping metrics and low decision value |
| **Grimp as user tool** | REJECT/RESERVE | implementation library, not first-choice operator/provider tool |
| **Pyright as fourth full candidate** | RESERVE | Basedpyright already represents the Pyright family |
| **mutmut as first mutation tool** | RESERVE | pytest-gremlins tested first |
| **Poe the Poet now** | DEFER | no demonstrated task-runner need |
| **Prek now** | DEFER | current workflow deliberately bypasses hooks on working commits |

---

## 5. Decisions

| # | Decision | Rationale |
|---|---|---|
| D1 | One collection BL, not one BL per tool | selection is one comparative problem; separate cards before evidence create administration without value |
| D2 | Persist v0.1 before Triangle approval by operator ruling | keeps BacklogMaster thin and provides one editable truth document; draft status prevents premature implementation |
| D3 | Real Gepetto pilots are authoritative | generic benchmarks do not establish repository value |
| D4 | Ephemeral trial before persistent installation | rejected tools leave no project residue |
| D5 | One retained provider per redundant category by default | reduces maintenance and future adapter surface |
| D6 | No new mandatory gate during initial assessment | first-run findings and noise must be understood before enforcement |
| D7 | Trivial KEEP-NOW integrations may land in this BL | captures immediate productivity without unnecessary follow-up cards |
| D8 | Material integrations become follow-up BLs | capability adapters, new contracts, persistent evidence, or normative gates exceed assessment scope |
| D9 | BL-112 and BL-118 remain separate owners | avoids absorbing active/approved scope; BL-120 only compares adjacent candidates |
| D10 | Tool findings do not trigger in-branch cleanup by default | prevents the assessment branch becoming an uncontrolled refactor/security sweep |
| D11 | Final output is a shortlist plus explicit rejects/deferred triggers | future work must not reopen the entire research set |
| D12 | Appendix A is context, not Target Architecture design | selection should consider future use without prematurely designing EC/E³/Epoptis interfaces |
| D13 | `pytest-xdist` is a completed KEEP-NOW result, not BL-120 pilot scope | BL-052 already supplied comparative timing evidence, integration, tests, `uv.lock`, and commit; repeating it would waste time |
| D14 | `pytest-timeout` is not integrated; retain only as an ephemeral diagnostic option | compatibility and overhead were positive, but Windows+xdist turns timeout into an opaque worker crash without the useful serial stack; no routine productivity gain justifies that diagnostic loss |
| D15 | Finding-generating tools stay dormant while the backlog cannot absorb their results | a cheap scan that creates unactionable backlog is negative present value; activate only with capacity and a bounded response campaign |
| D16 | T-XDIST2 does not establish a scheduler/worker verdict | the baseline environment was invalid before any candidate ran; keep current arguments and do not mislabel unmeasured variants as rejected |
| D17 | Parallel BL-120 work is limited to the §4.2 fence while BL-052 is active | read-only is insufficient when a task shares mutable inputs, compute resources, or the report channel with the active executor |

**Likely accidental reopenings:** D6 (temptation to turn every useful tool into a gate), D10 (temptation to fix all scan findings immediately), D12 (temptation to design the future capability platform inside this assessment).

---

## 6. Work packages

| AP | Title | Content | Commit |
|---|---|---|---|
| **AP-0** | Branch | create `feature/bl-120-tooling-assessment` after the active BL permits | — |
| **AP-1** | Baseline + pilot protocol | capture §2 live baseline; finalize evidence template and ephemeral run conventions | `docs(tooling): establish BL-120 assessment baseline` |
| **AP-2** | Productivity findings closeout | persist xdist KEEP-NOW and pytest-timeout DIAGNOSTIC-ON-DEMAND evidence; no new tool integration | `docs(tooling): record productivity tool evidence` |
| **AP-3** | Hygiene/security/docs pilots | Deptry, Gitleaks, OSV-Scanner, Lychee | `chore(tooling): assess hygiene and security tools` |
| **AP-4** | Metrics pilots | cloc vs SCC; Complexipy; optional bounded Vulture audit | `chore(tooling): assess repository metrics tools` |
| **AP-5** | Type-checker comparison | Basedpyright vs Pyrefly vs ty; Pyright only if needed as family control | `chore(tooling): compare Python type checkers` |
| **AP-6** | Architecture comparison | Tach vs Import-Linter on real Gepetto boundaries | `chore(tooling): compare architecture guardrails` |
| **AP-7** | Test-quality specialist pilot | Hypothesis properties + pytest-gremlins on the same selected deterministic slices | `test(tooling): assess property and mutation testing` |
| **AP-8** | Operator/performance specialists | Datasette read-only operator trial; Scalene bounded workload | `chore(tooling): assess inspection and profiling tools` |
| **AP-9** | Shortlist + trivial integrations | final verdict matrix; retain only proven low-friction tools; draft follow-up BLs for material integrations | `chore(tooling): establish development tool shortlist` |
| **AP-10** | Findings collector | classify scan findings; only direct small assessment defects fixed; remainder andocked/backlogged | `chore(tooling): close BL-120 findings` |
| **AP-11** | Docs + merge | update concept, BacklogMaster, master if routine commands changed; merge/tag | `docs: close BL-120 tooling assessment` |

### AP sizing rule

If any AP exceeds two Executor responses, split by tool family; do not compress evidence or combine unrelated fixes.

**Activation fence:** AP-3 through AP-8 remain dormant until the operator explicitly opens capacity for the corresponding quality, security, metrics, or specialist findings. Ease of execution is not an activation trigger.

---

## 7. Testing and acceptance

### Assessment acceptance

- Every executed tool has the §3.2 record.
- Every comparison uses the same repository commit and scope.
- Every retained tool has a reproducible command and pinned/resolved identity.
- Rejected tools leave no dependency/config residue.
- At most one preferred provider remains per redundant category unless a distinct second use is evidenced.
- Deferred tools have explicit reopen triggers.
- Final shortlist includes current use, possible future consumer, execution cadence, and required integration depth.

### Repository gates

| Change type | Minimum verification |
|---|---|
| documentation/evidence only | T1 declared from changed docs/tooling surfaces |
| dev dependency or pytest config | T3 trigger: dependency/global test configuration |
| new script/runner | focused script tests + T1; T3 if global invocation changes |
| retained tool added to routine path | exact tool smoke + T3 + operator copy-paste command |

The active `master.md` gate policy remains authoritative at execution time.

### Negative acceptance

- no production behavior change;
- no EC capability framework;
- no E³ or Epoptis implementation;
- no automatic dependency upgrades;
- no repository-wide fixes based solely on first scan output;
- no Ruff formatter/lint sweep outside BL-112;
- no replacement or weakening of BL-118.

---

## 8. Deferred (renegotiable)

| Item | Reopen trigger |
|---|---|
| Formal EC provider/capability contracts | shortlist exists and at least two retained tools require programmatic execution |
| Formal assignment to E³/Epoptis/Operator | module implementation reaches the relevant capability slice |
| Scheduled hygiene automation | manual runs prove stable value and acceptable noise |
| Mandatory gates | advisory use demonstrates low noise and clear failure semantics |
| Tool update policy | first retained external provider requires lifecycle/version governance |
| Cross-platform provider images/bundles | E³ sandbox or Epoptis execution target becomes concrete |
| Deployment/rollback tooling | separate E³ release/promotion concept |
| Full telemetry schema | Epoptis observation slice, not this BL |

---

## 9. Handoff

- **Status:** v0.5 draft persisted by operator request on 2026-07-31. Triangle review open. No broad BL-120 campaign authorized.
- **Decided for this draft:** productivity-before-diagnosis plus the §4.2 parallel-work fence; delta is the next safe Quick Win; pytest-xdist remains KEEP-NOW/DONE with current `-n auto --dist load`; pytest-timeout is DIAGNOSTIC-ON-DEMAND; finding-generating tools remain dormant.
- **Frozen facts:** §2 document/operator-derived facts plus T-TIMEOUT and T-XDIST2 evidence in `workspace/Info_Transfer.md`. T-XDIST2 is INVALID-SPIKE only; scheduler/worker variants remain unmeasured.
- **Open for review:** candidate omissions, AP ordering, KEEP-NOW threshold, whether AP-8 should remain in this BL or be deferred entirely.
- **Next:** isolated delta paper/pilot assessment only; then Triangle review of v0.5. No active-repo test, scan, benchmark, config change, or shared `Info_Transfer.md` use while BL-052 runs.
- **Baseline:** captured at AP-1, not guessed here.
- **Reference files:** this concept; `workspace/master.md`; `workspace/BacklogMaster.md`; `workspace/BL-118_Impact_Gate_Concept.md`; BL-112 detail card.

---

# Appendix A — Future process sketch (context only)

This appendix explains why future automation suitability is recorded. It is not a normative architecture or implementation plan.

```text
Operative Gepetto
      │
      ▼
Epoptis observation
  - runtime telemetry
  - throughput / duration
  - LLM token and source communication
  - periodic hygiene / dependency / quality observations
      │
      ▼
Report to MK / Operator
      │
      ├─ REJECT → close
      │
      └─ ACCEPT → improvement request to E³
                         │
                         ▼
                  E³ concept work
                         │
                         ▼
                  LLM concept review
                         │
                         ▼
                   MK approval
                         │
                         ▼
                E³ Gepetto sandbox copy
                  - implement change
                  - run EC-hosted tool capabilities
                  - produce evidence
                         │
                         ▼
                   MK acceptance
                         │
                         ▼
                 deploy to operative base
                         │
                         ├─ PASS → new operative version
                         └─ unexpected failure → previous version fallback
```

## A.1 Coarse future roles

| Future area | Candidate tool roles from this assessment |
|---|---|
| **Epoptis observation** | Ruff read-only hygiene, architecture/dependency checks, OSV, link checks, LOC/complexity trends, update observations, telemetry analysis |
| **E³ sandbox development** | type checker, architecture enforcer, pytest, xdist, coverage, Hypothesis, mutation testing, profiler |
| **Operator inspection** | reports, Datasette read-only views, explicit accept/reject decisions |
| **EC** | later host of active, governed, replaceable tool capabilities |

## A.2 Selection consequence

A retained tool should preferably support:

- headless execution;
- bounded target scope;
- stable exit/error semantics;
- machine-readable output or a parsable stable report;
- version pinning/identity;
- sandbox execution;
- replacement by another provider without changing the higher-level purpose.

These are evaluation signals only. BL-120 does not define adapters, manifests, permissions, evidence schemas, or deployment contracts.
