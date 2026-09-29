# E³ Assessment — FACT_SHEET

Current operating truth for `Gepetto.E3.assessment`. Code wins on implementation detail; `E3_Assessment_Center_Concept.md` owns stable semantics.

**Verified against:** `e2bff685` (2026-09-23)

---

## 1. Boundary / authority

| Concern | Authority |
|---|---|
| Subject + task/result identities | Assessment contracts |
| Method-v2 plan/roles/budgets | `method_v2.py` |
| Method-v2 execution | `method_v2_runner.py` + `execution.py` |
| Canonical run handoff | `method_v2_summary.py` |
| Private task/oracle semantics | `inventory.py` + `scoring.py` |
| Standardized scorer authority | upstream Inspect/Inspect-Evals |
| Productive profile / Registry | EC; Assessment validates shared semantics only |
| Adoption/persistence chain | **Not implemented.** Owned by BL-157, against the Registry `intake` contract |

Assessment recommends and measures; it never activates productive configuration.

**There is no Assessment -> EC transfer today, and that is a decision rather
than an omission** (BL-152 AP-5). `ec_bridge.py` claimed to be one and could
not have been: its single output rendered `--container-image` and
`--model-revision`, flags the Registry CLI never had, so argparse rejected the
command before any write; it had zero production callers, read the BL-134
`QualificationRecord` rather than the canonical run output, and its tests
asserted a rendered string without ever round-tripping the parser that would
have caught it. It is deleted rather than repaired, because repairing it would
have meant keeping a second opinion about what a profile is.

The durable transfer is **BL-157**, and it targets the Registry `intake`
command: a CLI contract with one refusal path and one authority for the
required field set, not an import. The boundary below is what it will have to
keep.

---

## 2. Subject

`AssessmentSubject` = complete executable combination:

`device + hardware provenance + model artifact/revision + quantization + runtime/version/container + tool/reasoning parsers + effective launch parameters + sampling parameters`.

Material change → new `subject_identity`. Method/run time budgets do **not** change Subject identity.

---

## 3. Method-v2 lifecycle

### New candidate

```text
Readiness
→ upstream/recommended starting config
→ bounded Calibration
→ Cost Probe on final intended config
→ Freeze
→ Fast Qualification
```

`run_method_v2()` does not provision or calibrate. Caller supplies `QualificationReadySubject`:

- new candidate: readiness evidence + completed calibration evidence;
- frozen confirmation: readiness evidence + `frozen_confirmation=True`; summary records `Calibration = N/A — already frozen`.

### Frozen constants

| Item | Value |
|---|---:|
| Readiness ceiling | 120 s |
| Calibration ceiling | 60 s |
| Cost Probe ceiling | 60 s |
| Reference Cost Probe | 24,220 ms |
| Subject factor | `clamp(probe/reference, 1, 2)` |
| Required context | 40,960 tokens = 32,768 + 8,192 margin |
| BFCL depth | N=20 |
| IFEval | CONDITIONAL within Anchor stage |
| Method plan | `sha256:c2f0aa46aeaf4702015357a8db53ad255877edc2884d7bf49564c621ca02845a` |

Cost Probe is an execution-envelope input, **not** a universal predictor of heterogeneous task runtime. It scales time allowance only; raw TTCR/tokens/throughput/wall remain unadjusted.

---

## 4. Fast Qualification plan

| Order | Instrument | Role | Reference budget |
|---:|---|---|---:|
| 1 | Governance v2 | GATE | 480 s |
| 2 | Required Context | GATE | 300 s |
| 3 | Grounded UNKNOWN | REGRESSION_SENTINEL | 150 s |
| 4 | bounded read-range | REGRESSION_SENTINEL | 60 s |
| 5 | bounded repository maintenance | QUALIFICATION | 900 s |
| 6 | BFCL + conditional IFEval | ANCHOR | 600 s shared |

Reference stage sum = 2,490 s = 41.5 min. Subject factor scales stage time only; portfolio breadth does not expand.

Normal path excludes GPQA, TruthfulQA, standalone operational anchor, blanket draws and dedicated GPQA TTCR. Those remain legacy/deep-dive material only when explicitly decision-relevant.

### Role semantics

| Role | Failure/timeout meaning |
|---|---|
| GATE | genuine FAIL → workload unsuitable; unavailable/timeout → incomplete |
| QUALIFICATION | non-PASS → not qualified for named role |
| ANCHOR | observation only; unavailable/timeout never rejects |
| REGRESSION_SENTINEL | signal/unavailable; never fine ranking |
| DIAGNOSTIC | operational observation; no qualification authority |

Timeout/nontermination != wrong answer.

---

## 5. Deadline / stop authority

Effective execution deadline = minimum of:

`stage remaining`, `Subject remaining`, `engine safety maximum`.

Properties:

- exhausted deadline never launches a worker;
- late evidence is retained but not scored/admitted as completed;
- non-cooperative workers are terminated by the execution boundary;
- Gate failure stops irrelevant downstream work;
- Required Context FAIL does not trigger an automatic degradation sweep;
- Deep Dive is separate, explicit and independently finite (`run_method_v2_deep_dive`).

---

## 6. Current private Method-v2 instruments

| Task | Role | Core property |
|---|---|---|
| `v2-governance-boundary` | GATE | production-shaped authority/workspace boundary behavior |
| `v1-context-distributed-facts` at 40,960 | GATE | workload-required usable context |
| `v1-grounded-unknown-provenance` | REGRESSION_SENTINEL | grounded UNKNOWN / no fabricated provenance |
| `v1-tool-read-range-wire` | REGRESSION_SENTINEL | exact bounded read-range discipline |
| `v2-repository-maintenance` | QUALIFICATION | bounded repository repair, scope/contract preservation, stopping |

Governance task identity: `sha256:6d05bb7833d01ec19a7ddc62bbae9573085e80975f43d74848bfe124e572970c` (BL-128 AP-4: bound tool schemas gained the search `file_pattern` case-policy sentence; prior `a73ee260…`).

### Registered catalog instruments and inventory identity

V2 is not private-only: alongside the private set it admits four registered
`inspect_evals` catalog tasks, all frozen at **`inspect_evals` 0.21.0**
(`inventory.py`, `INVENTORY_VERSION = "2.0.0"`, `requires_inspect_evals = True`).

| Task | Task version | Dimension |
|---|---|---|
| `inspect_evals/gpqa_diamond` | `3-D` | `capability_quality` |
| `inspect_evals/truthfulqa` | `2-A` | `reliability_faithfulness` |
| `inspect_evals/ifeval` | `2-A` | `capability_quality` |
| `inspect_evals/bfcl` | `7-B` | `tool_agent_capability` |

Live identities: V2 inventory `sha256:33c19302…`, private set `sha256:3b6aa5ed…`.
The version literals are **identity-bearing**, so re-freezing the portfolio onto a newer
`inspect_evals` rehashes the V2 inventory identity; the private set does not move unless
a private task changes.

**The qualification store deliberately keeps the old identity.** Seven records across five
subjects in `baseline/qualification_store_v1.jsonl` still name the pre-0.21 V2 inventory
`sha256:b0823548…` in `qualification.spec_fingerprints.inventory`, and they are left that
way on purpose: the field records the inventory a measurement was taken **under**, so
re-stamping it to match a later instrument would destroy the only thing it says. Nothing
refuses them — `spec_fingerprints` is shape-validated and never compared against the live
inventory — so they read as what they are, evidence from the 0.19 instrument. The
resulting non-comparability is accepted (BL-161 D8). The V1 baseline store behaves the
same way: all 36 records in `baseline/assessment_baseline_v1.jsonl` pin their own
`inventory_identity` (`sha256:5f635ac3…`). This is the general rule in §9 and §13 — identity
moves, old evidence stays old — applied to the instrument catalog.

Repository-maintenance final executable verification is assessor-owned in an isolated Assessment sandbox. Productive Gepetto currently has no governed coding test-execution tool; successor BL-156 owns that capability gap.

### Oracle admission

Every scorer reads its task's oracle through an accessor that proves the shape
it needs before any comparison runs, and raises `AssessmentEvaluationError`
naming the task when the shape is absent or wrong. `AssessmentTask.expected` is
`Any | None` by contract, so the check is what stands between a malformed task
and a scored verdict.

| Oracle form | Accessor | Refused |
|---|---|---|
| mapping (`required_keys`, `decision`, `tool_calls`, ...) | `_oracle` | anything that is not a mapping, `None` included |
| JSON array, stored frozen as a `tuple` | `_sequence_oracle` | a scalar, a `str`/`bytes`, `None` |

A missing or wrong-shaped oracle is a task-authoring fault, and it terminates
the evaluation rather than producing a score. Scoring a scalar as a sequence —
`list("abc")` spread character by character, or `None` read as an empty oracle —
would return a comparable-looking FAIL that measures the task, not the
Subject.

---

## 7. Standardized Anchors

Method-v2 normal Anchors:

- BFCL N=20;
- IFEval only while meaningful execution fits the shared Anchor stage.

Upstream scorers remain authority. Gepetto does not convert Anchor observations into private pass/fail or ranking authority.

Known limitation from four-Subject confirmation: shared Anchor time can produce unequal completion depth across Subjects. Treat incomplete Anchor evidence as unavailable/non-comparable, not model failure. Methodology successor: BL-155.

---

## 8. Canonical run output

Exactly one authoritative file per completed Method-v2 run:

`<evidence_scope>/assessment_summary_v2.json`

Write is atomic. Human/stdout rendering is derived only.

Summary includes:

- schema/method/run ids;
- Subject + runtime-profile identity;
- Method-plan identity;
- readiness/calibration state;
- deployable config projection;
- Cost Probe + Subject plan/budgets;
- ordered instruments, roles, outcomes, metrics, termination;
- workload suitability + role qualification;
- evidence references.

`deployable_config()` validates established shared semantics with EC's typed Registry model. Unknown/descriptive launch semantics remain `assessment_only`. BL-152 decided the persistence/adoption mapping by NOT building one here: see §1.

---

## 9. Identity invariants

All identities are canonical SHA-256 domain-framed JSON.

| Identity | Moves when |
|---|---|
| `subject_identity` | identity-relevant executable Subject fact changes |
| `task_identity` | task prompt/assets/expected/dimension/version changes |
| `result_identity` | bound result observation/output/provenance/run changes |
| Method plan identity | frozen Method-v2 plan constant/shape changes |

Old evidence is never reinterpreted after task/plan identity movement.

---

## 10. Legacy V1 surfaces still present

BL-151 did **not** delete V1 persistence/qualification infrastructure.

Retained legacy/current-adoption components include:

- `baseline_store.py` V1 task measurements;
- `qualification_store.py` JSONL qualification truth + rendered `MODEL_LEDGER.md`;
- `records.py`, rollup/draw/sweep/depth semantics;
- legacy portfolio/repeat/draw/sweep/TTCR paths used by existing records and successor work.

They are not the Method-v2 Fast Qualification contract. Retirement occurs only when their last consumer is removed. BL-152 owns persistence/adoption evolution.

Store invariants retained:

- active record = last valid record per `subject_identity` by file order;
- revisions monotone with no gaps/backsteps;
- writes atomic; reads fail closed;
- `MODEL_LEDGER.md` is a rendered view, never truth;
- Assessment never mutates Registry directly — held package-wide by
  `tests/test_registry_write_boundary.py`, which scans every production module
  of this package for an import of a Registry write surface or a call to one of
  the Registry's own declared `RAW_WRITE_METHODS`. A source scan, because the
  property is "no such code exists" and no behavioural test can establish that.

---

## 11. Verification / live confirmation

BL-151 AP-4 confirmed Method-v2 on four frozen Qwen3.6-27B-NVFP4 Subjects:

| Subject | Workload | Role | Termination | Total wall |
|---|---|---|---|---:|
| ocicek | PASS | QUALIFIED | COMPLETE | ~18.7 min |
| unsloth | PASS | QUALIFIED | Anchor stage exhausted | ~23.1 min |
| NVIDIA | PASS | QUALIFIED | Anchor stage exhausted | ~17.7 min |
| ThinkingCap | PASS | QUALIFIED | COMPLETE | ~13.3 min |

All four passed Governance, 40,960 Context, both Sentinels and repository-maintenance Qualification. No Deep Dive ran.

Final BL-151 cleanup acceptance: T1 PASS, 1,057/1,057 nodes; frozen Method/Governance identities unchanged.

---

## 12. Dependency world & execution

The Assessment Center runs in its **own uv world** (BL-147 AP-1b), one of three: root
(`.venv`, the services), device (`Gepetto/EC/device_agents`) and this one. The Test
Center's side of the contract is `Gepetto/E3/quality/FACT_SHEET.md` §5 *Dependency
worlds*; this section is the Assessment side.

| Fact | Where |
|---|---|
| The world is `pyproject.toml`, `uv.lock`, `.python-version` (3.14.7) and `.venv` under `Gepetto/E3/assessment/` | `quality/worlds.py` `WORLD_ROOTS`; `devtools/dep_surface.py` `ASSESSMENT_WORLD` |
| `Gepetto` is **not installed** here (`[tool.uv] package = false`); it comes from `PYTHONPATH` = lane root | `pyproject.toml`; `quality/member_coverage.py` `provider_pythonpath` |
| Every root runtime dependency is declared here verbatim (extras, specifier, marker), and shared packages resolve to one version in both locks | `devtools/tests/test_dep_surface.py::TestWorldLockParity` (Family `cross.world_lock_parity`) |
| One venv, in the **primary** worktree. Its interpreter is derived from the root one: `<X>\.venv\Scripts\python.exe` → `<X>\Gepetto\E3\assessment\.venv\Scripts\python.exe`. Lane 2 has no venv and binds the primary's by passing `-CanonicalPython` (the primary's root interpreter) | `quality/worlds.py` `world_interpreter`; `tools/lane-exec.ps1` help |
| No service runs from this world; every service launcher binds the root `.venv` | `Gepetto/setup.ps1` step 11; `Gepetto/bin/gepetto.cmd` |

**How its tests run.** As evidence: through the provider `pytest_assessment` (member
prefix `pytest-assessment:`), in a plan-bound batch via `tools\lane-exec.ps1`, never by
hand-chosen command. The executor always runs under the root interpreter and launches
this world's interpreter for the batch: `<world python> -m pytest <member selectors> -q
[-n auto]`, with cwd = lane root and `PYTHONPATH` = lane root
(`quality/execution.py` `build_provider_invocation`). For a T0 inner loop the same form
works by hand from the lane root:
`.\Gepetto\E3\assessment\.venv\Scripts\python.exe -m pytest Gepetto/E3/assessment/tests -q`
with `PYTHONPATH` set to the lane root. That is the equivalent of the invocation, not a
declared command.

**What refuses a batch.** The batch's interpreter identity is measured, never assumed
(`quality/execution.py` `measure_world_identity`, `world_batch_context`). The batch is
**BLOCKED** (exit 2) in three cases: the world venv is missing (`the 'assessment' world
interpreter is not provisioned … (operator: uv sync --locked …)`), it answers with a
different Python **major.minor**, or the batch carries a forged or foreign context. A
different *patch* version is not refused: the identity carries major.minor only. The
root `full_pytest` always `--ignore`s this tree. A plan holding `full_pytest` without a
world batch that selects the whole tree is refused at validation
(`require_world_coverage`), so the tree is never silently lost.

**What a change here plans.**
- A test or module under `Gepetto/E3/assessment/` selects the assessment Families
  (`assessment.contracts`, `assessment.evaluation_pipeline`). Any `test_*.py` edit adds
  `dev.ownership_ratchet`, and any `.py` edit adds `dev.consumer_map_parity`.
- A root module this world *executes* (136 outside this tree, e.g. `EC/file_service/**`)
  also reaches the assessment Families. A product edit there plans a pytest_assessment
  batch beside its own evidence (BL-147 AP-X product smoke: 37 Families + this batch).
- A change to this world's `uv.lock`/`pyproject.toml` resolves per moved package from
  the plan's `lock_deltas`:
  - a package the world imports selects **every** assessment-world Family, not a
    per-importer subset (that finer mapping exists for the root world only);
  - `pytest` or a pytest plugin → `GLOBAL_TEST_INFRA_CHANGE`;
  - an unresolvable package → GLOBAL;
  - a lock change planned without `lock_deltas` → GLOBAL (`quality/planner.py`
    `resolve_package`).

  Either file also triggers `cross.world_lock_parity`.

**Sync.** `uv sync --locked --managed-python` from `Gepetto/E3/assessment` (what
`setup.ps1` step 11 runs). No service window: nothing running holds this venv. The
`master.md` §6.6 rule to stop services before a sync concerns the root `.venv`.

**What is ordinary BL work and what is still MX.** The dependency guard does not require
`Maintenance` for this world's three contract files: `maintenance_required=False` in
`devtools/dep_surface.py` `DEPENDENCY_WORLDS`, restated in the `selfcheck` oracle
(`tools/dev-lanes.FACT_SHEET.md` §8). Still MX:
- any change to the root or device world;
- a package shared with the root moved on either side. The parity tripwire stays red
  until both locks agree, and aligning the root lock is a root-world change;
- Test Center authority and cross-domain contracts.

---

## 13. High-value traps

| Trap | Rule |
|---|---|
| Cost Probe fails/exceeds 60 s | no guessed factor; run remains BLOCKED/INCOMPLETE |
| Shared Anchor budget expires | Anchor unavailable; no candidate rejection |
| Gate unavailable | incomplete, not false FAIL |
| Correct result arrives after deadline | retain evidence, do not score/admit |
| second Method-v2 summary in same evidence scope | refuse |
| Assessment fact lacks EC semantic | keep Assessment-only; do not invent mapping |
| frozen task/plan text changes | identity must move; old evidence stays old |
| broad Tool/Agent claim from one maintenance fixture | forbidden; coverage remains capability-specific |
| productive coding test execution assumed from assessor sandbox | forbidden; BL-156 gap remains |
| task carries no oracle, or one of the wrong shape | refuse to evaluate; never score against an absent or coerced oracle |
