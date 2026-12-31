# E³ Assessment — Fact Sheet

Technical orientation for `os_organism.E3.assessment`: component interactions, executable entry points, current behavior, operational constraints and source locators. Product code/tests own executable truth. PM-side methodology and implementation must agree; do not infer a method change from a discrepancy.

**Methodology owners (PM repository):** `E3_Assessment_Center_Concept.md` (stable purpose and boundaries), `Campaign_Assessment_Center.md` (strategy and gaps), `Assessment/DT1_Test_Logic.md` (capabilities and coverage), `DT2_Measurement_Contract.md` (measurement and decision rules), `DT3_Subject_Profile_Model.md` (Subject and qualified configuration), `DT4_Subject_Results_Model.md` (results, provenance and evidence lifecycle). The PM directory is a design reference, not a Product runtime prerequisite.

---

## 1. Boundary / authority

| Concern | Authority |
|---|---|
| Subject + task/result identities | Assessment contracts |
| Method-v2 plan/roles/budgets | `method_v2.py` (+ `method_v2_screen.py`: dispositions, NORMAL selections, ceilings) |
| Method-v2 execution | `method_v2_runner.py` + `execution.py` |
| Canonical run handoff | `method_v2_summary.py` (summary files + the one EC intake projection, §8c) |
| Private task/oracle semantics | `inventory.py` + `scoring.py` |
| Standardized scorer authority | upstream Inspect/Inspect-Evals |
| Productive profile / Registry | EC. Assessment projects a qualified Subject to an intake payload; EC `plan_intake`/`check_generatable` decide |
| Current qualification path | `assessment_db_cli qualify` (§8a): Method-v2 run + publish into the Assessment store. |
| Adoption/persistence chain | Every terminated Method-v2 scope is published into the Assessment store (§8a); `rule` records an adoption ruling on a run or a benchmark, the projection maps the ruled Subject to an intake payload, and `handoff` carries the ruling to EC through EC's own `intake` / `intake-update` (§8c, §8d) |
| Judge seam and pass (identity, providers, fence, `judge_json`, `judge`, `judge-sanity`) | `instruments/judge/` (§8e). Run → judge → publish; the six judged reasoning cases declare `reasoning_quality@v1` |

Assessment recommends and measures; it never activates productive configuration.

**Task-local navigation — read the relevant sections, not the whole sheet.** Paths are relative to this package unless stated otherwise.

| Task | Read | Implementation entry |
|---|---|---|
| Understand or change the qualification flow | §§2–5 | `contracts.py`, `method_v2.py`, `method_v2_screen.py`, `method_v2_selection.py`, `method_v2_runner.py` |
| Change an instrument / oracle / attribution | §§4, 6–7, 12 | `instruments/<family>/`, `inventory.py`, `scoring.py`, `execution.py`, `inspect_adapter.py` |
| Run qualification, inspect results or recover a store | §§8, 8a, 8b, 8f, 12 | `assessment_db_cli.py`, `assessment_db.py`, `method_v2_publish.py`, `provenance_snapshot.py` |
| Compare / derive / retire evidence | §8a, §9 | `benchmark.py`, `derivation.py`, `retention.py`, `operational.py` |
| Change Judge integration | §8e, §9 | `instruments/judge/`, `method_v2_overlays.py` |
| Prepare adoption / EC handoff | §§8c–8d, 8f, 9 | `method_v2_summary.py`, `ec_handoff.py`, EC intake CLI |
| Change productive source binding or dependency isolation | §§8f, 12 | `provenance_snapshot.py`, `execution.py` and the Assessment dependency world |
| Verify compatibility / investigate known traps | §§9–13 and relevant owning section | owning tests, recorded evidence and canonical source |

Common path: bound Subject → Cost Probe → PRETEST → selected assessment stages → scope summary → optional Judge → publish → benchmark/ruling → EC handoff. Calibration/derivation and explicit adoption boundaries are described in their owning sections; not all steps occur in every run.

**Assessment holds no Registry write code.** The projection (§8c) is pure; the `handoff` command (§8d) writes to EC only by running EC's operator CLI (`intake`, `intake-update`, `export`) as a subprocess: a CLI contract with one refusal path and one authority for the required field set, not an import. In-process EC use is read-only validation and digesting (§8c, §8d). The handoff's argv targets the real CLI and is accepted or refused by EC's own parser and checks; Assessment keeps no second rendering of what a profile is. `tests/test_registry_write_boundary.py` holds the write boundary: no production module imports or calls a Registry write surface or Registry `RAW_WRITE_METHODS`.

---

## 2. Subject

`AssessmentSubject` = complete executable combination:

`device + hardware provenance + model artifact/revision + quantization + runtime/version/container + tool/reasoning parsers + effective launch parameters + sampling parameters`.

Material change → new `subject_identity`. Method/run time budgets do **not** change Subject identity.

---

### Local Trial display before PRETEST

Save one UTF-8 JSON file per profile under `store_dir("assessment")/candidates/`, beside the canonical Assessment DB. From the configured instance's bundle root, run this after every completed add, edit or removal, including removal of the last file. Use the active release and its normal productive environment for marked state.

```powershell
.\os_organism\E3\assessment\.venv\Scripts\python.exe -B -m os_organism.E3.assessment.assessment_db_cli refresh-candidates
```

Example input with illustrative pins (replace with verified values before use)

```json
{
  "expected_image": "nvcr.io/nvidia/vllm:26.09-py3@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "descriptor": {
    "runtime_profile_id": "vllm-qwen38-k0", "device": "spark",
    "hardware_provenance": {"device_id": "spark-509a-d001"},
    "model_artifact": "Qwen/Qwen3.8-35B-NVFP4",
    "model_revision": "16426c6eb87be9e27c14cc9fb318f9c7a5f8588c",
    "quantization": "modelopt_nvfp4", "runtime": "vllm", "runtime_version": "26.09",
    "tool_parser": {"name": "qwen3_coder"}, "reasoning_parser": {"name": "qwen3"},
    "effective_launch_parameters": {
      "max_model_len": 262144, "gpu_memory_utilization": 0.85,
      "kv_cache_dtype": "auto", "dtype": "bfloat16", "served_model_name": "qwen38",
      "max_num_seqs": 4, "max_num_batched_tokens": 8192, "enable_chunked_prefill": true,
      "enable_auto_tool_choice": true, "language_model_only": true,
      "tool_call_parser": "qwen3_coder", "reasoning_parser": "qwen3",
      "container_name": "vllm_assessment", "port": 8001, "host": "0.0.0.0"
    },
    "sampling_parameters": {"temperature": 0.0, "max_tokens": 4096}
  },
  "placement": {
    "client_id": "internal_2", "container_name": "vllm_qwen38", "port": 8199,
    "start_script": "vllm_qwen38_start.sh", "stop_script": "vllm_stop.sh"
  }
}
```

- `descriptor` carries the Subject inputs above except observed container identity. No Subject, readiness or result belongs in the file. `expected_image` pins a repository digest. When the Agent reports Docker's separate content ID, supply its independently known `expected_image_id` (`sha256:` and 64 lowercase hex) alongside `expected_image`. Never infer one digest from the other.
- Use a pinned publisher/model and 40 or 64 lowercase hex revision, a numeric dotted runtime build and a hardware device ID. The shared projection and EC `plan_intake` validate the launch. For composed launches include `composition` with manifest references and `container` with read-only destinations in effective launch parameters, plus matching absolute `placement.mount_sources`. No asset reads, provisioning or proof of installed bytes. Placement excludes URLs and a replacement container.
- Only non-secret descriptors, no credentials or commands. At most 64 regular unlinked `.json` files, 65,536 bytes each, nesting through depth 16. Duplicate JSON keys, ambiguous case-insensitive profile IDs or display names within a Device/runtime, path escapes, invalid entries and changed inputs during validation refuse the set. Use `placement.display_name_suffix` to distinguish variants.
- Exit 0 atomically replaces `store_dir("assessment")/trial-candidates.v1.json`. Missing/empty input yields an empty array. No output override, alternate DB, creation of a DB or migration. Canonical `publish`, `qualify` and `disposition` refresh after recording. A display error warns without rolling back a run. Explicit refresh errors exit nonzero. Revision and path guards precede effects. Failed validation or replacement removes the prior display where permitted. A guard refusal, crash or filesystem failure can leave old bytes. Serialize edits and refresh, and treat any unconfirmed refresh as unavailable.
- **AP-7a** reads only the last successfully refreshed snapshot for the current instance. Require `schema_version` 1 and `instance` equal to `instance_window_name(logs_dir())`. Each row in `candidates`, sorted by folded profile ID, contains `device`, `runtime`, `runtime_profile_id`, derived `display_name`, build `runtime_version`, EC `profile_revision` and `status`. Match by identity and revision, never label. Display grants no assignment, launch, Worker or adoption rights.
- **Status** defaults to `unqualified`. Only the unique latest recorded run for that profile can supply a verdict. Require current method plan and revision, NORMAL NEW or REQUALIFY, no override or DELETE, an exact verified Subject including hardware and sampling, and matching observed image and runtime in its bound snapshot. To bind placement, the genuine run's readiness references must also include `profile_revision:<EC revision>` for the profile checked. This reference alone proves no readiness. Legacy evidence lacking the binding stays unqualified. The store's complete qualifying outcome displays `qualified`. A NOT_QUALIFIED completion, workload failure or PRETEST failure displays `failed`. Inconclusive evidence never restores an earlier success.

### Assigning a saved Trial

Run the EC terminal command from the active marked Production operator shell using root Python. Select one of the following forms. Use the exact saved profile ID and an independent EC approval file with its approved SHA256. The [Device deployment contract](../../EC/device_agents/FACT_SHEET.md#saved-trial-operator-command) defines the fields and outcomes. Keep approval files outside the candidate folder.

```powershell
python -m os_organism.EC.device_agents.deploy trial readback --target spark
python -m os_organism.EC.device_agents.deploy trial assign --target spark --profile $profileId --approval $file --sha256 $pin --generation $generation
python -m os_organism.EC.device_agents.deploy trial assign --target spark --profile $profileId --approval $file --sha256 $pin --initialize
python -m os_organism.EC.device_agents.deploy trial clear --target spark --generation $generation --session $session
```

Use generation alone for EMPTY. For replacement also supply `--session $session` from the verified predecessor. Reserve `--initialize` for known pristine state. Declare changed Device paths with repeated `--changed` on assign or clear. On uncertainty use original-target readback, never automatic replay. Initialization and assignment can have separate outcomes.

EC starts the same release's Assessment interpreter with isolated imports and bytecode disabled. The private child applies §8f source and path checks and the full set validation above. Its bounded reply (256 KiB) carries the selected launch projection, expected image, hardware ID, EC revision and set digest. It does not read qualification results, create a Subject, write a DB or refresh the display. Serialize edits with assignment. Assignment grants no readiness or qualification. Stop, refresh and start remain separate Workbench actions.

### Measuring an assigned Trial

Use a fresh scope per invocation. Supply the same ready Subject file as for other runs. Its fields must match the saved descriptor and its `container_identity` must be the observed Docker image ID, independently pinned as `expected_image_id`. Include readiness evidence and exactly one `profile_revision:<EC revision>` reference. The existing frozen confirmation or completed calibration and calibration evidence requirement applies in both modes.

Keep `trial.json` outside the candidate folder. It contains exactly five keys. Put the complete saved candidate object above under `candidate`. Copy `session_id`, `bundle_id` and `expected_launch` from the intended assignment (verified readback and approved launch). Pin `instance_id` to the full live ID from the intended Workbench start or reconnect. All four pins are 64 lowercase hex characters. Never select the current occupant by port. Use the Agent's direct HTTP IP and port, the same IP with the **placed** port and `/v1`, and the placed container name.

The offline CLI cases in `tests/test_qualify.py::test_trial_qualify` use these arguments with temporary paths, loopback ports and simulated scoring. The example uses PowerShell variables for those inputs.

```powershell
$common = @('--db', $db, 'qualify', '--subject', $ready, '--trial', $trial,
            '--agent-url', $agent, '--workload', $container, '--endpoint', $endpoint,
            '--intent', 'NEW', '--no-prompt')
& $python -B -m os_organism.E3.assessment.assessment_db_cli @common --scope $cal --runner-mode CALIBRATION --stages pretest
& $python -B -m os_organism.E3.assessment.assessment_db_cli @common --scope $normal --no-judge
```

Omit `--stages pretest` for the whole CALIBRATION pool. The example leaves Judge rows unjudged. Follow §8e when judgements are required.

Use Spark exclusively throughout the run (D7 v0.79). Assessment checks identity **only before the first probe and after the last measurement**. Each boundary joins `/info`, `/runtime/v2/state`, `/runtime/v2/trial` and `/runtime/workload/{name}/observation`. Both must confirm the intended Device, client, sole live Trial, assignment, launch, runtime, model, placement, ALIVE full container ID and image. The Subject probe reuses the entry observation. Normal model probes, PRETEST and generation use their usual transports without Agent checks. A mid-run request can reach a replacement. The two readings cannot detect a transient change reversed before completion.

A changed full ID, even with the same session and image, or uncertain final evidence prevents an authoritative summary. Keep the start snapshot and row diagnostics for investigation. A new execution needs a fresh scope. Keep the Trial claim, `trial-start.json`, completed snapshot with its `trial` pair, summary with its proof digest and row evidence together. Standalone `publish --scope` validates the saved proof offline. Candidate display rechecks the store snapshot. Historical records remain readable. Execution pins never enter Subject identity.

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

The readiness evidence, `frozen_confirmation`, `calibration_completed`, `calibration_evidence` and the runner mode are the run's **run conditions** (`provenance_snapshot.RUN_CONDITIONS`). They are written into the run-start snapshot's `run_conditions` section, so `snapshot_id`, and with it `qualification_identity`, binds them; the summary restates them and publish refuses any difference (`scope_inconsistent`). There is no store column for them; the snapshot is the run-start record the identity already binds. A scope without `run_conditions` publishes as a NORMAL run; a summary that names a runner mode its snapshot does not bind is refused.

**Cost Probe warm-up.** The runner sends one cost-probe request first and discards it: a cold first request after a container start is not the Subject's cost and would over-scale the factor. The measured probe follows; the factor is computed from its warm cost alone. The warm-up keeps its evidence in `<scope>/cost-probe-warm-up/` and its `{outcome, observed_wall_ms, evidence_directory}` in the summary's `cost_probe_warm_up`; it is no instrument row, no observation and no factor input, and a failed warm-up stops nothing (the measured probe decides). Every run states the run condition `cost_probe: {warm_up: true}` (`provenance_snapshot.COST_PROBE_CONDITIONS`, optional, so a scope without it reads unchanged); the summary restates it and publish refuses a difference. Not plan identity.

### Intent and runner mode

Method rules: PM DT2 §§2–4; execution: `method_v2_runner.run_method_v2`, `method_v2_selection` and CLI §8a.

| Input | Current behavior / refusal |
|---|---|
| `qualify --intent NEW\|UPDATE\|REQUALIFY` | Required; recorded in the run identity domain v2. NEW establishes initial evidence; UPDATE compares a compatible baseline; REQUALIFY uses the canary without comparison and is NORMAL only. |
| UPDATE | `--baseline BENCHMARK` required (UPDATE_NEEDS_BASELINE, exit 2); same method revision and lineage (§8a). The run's role is INCOMPLETE unless the role rule disqualifies it; a CONSISTENT comparison can record a candidate benchmark; run disposition remains an explicit separate decision. |
| `--runner-mode NORMAL` (default) | Cost Probe → mandatory PRETEST → selected gates and qualification. Gate failures stop; the governance rule can override the qualification verdict. |
| `--runner-mode CALIBRATION` | Full pool by default. Gates and QUALIFICATION are observations, never a direct qualification; role stays INCOMPLETE. Workload suitability reflects required-context only. End: CALIBRATION_COMPLETE; PRETEST/Cost Probe/budget can stop it. Publish and rule refuse invalid qualifying claims. |
| `--stages NAME[,NAME…]` | CALIBRATION only, `select_stages`; canonical plan order, full PRETEST first, one scope per block. Block budget is min(scaled Subject budget, sum of its scaled stage budgets). |
| `--tasks ID[,ID…]` or `--tasks @FILE` | CALIBRATION only, `select_tasks`; comma/line list, # comments. Cannot combine with --stages or select PRETEST ids. Full PRETEST first, selected tasks in plan order; stages derived. Separate scope per repeat; no --repeat. Judge requirement is scoped to selected rubrics. |
| `--reasoning-effort xhigh\|medium\|low`, `--preserve-thinking true\|false`, `--max-tokens N` | CALIBRATION only (`select_overrides`). Overrides apply to non-PRETEST tasks, not Cost Probe. `--max-tokens` must fit declared context with required-context room (`opbind.prompt_budget`, MAX_TOKENS_DO_NOT_FIT). Overrides mark CALIBRATION_OVERRIDE; handoff refuses. |

Selection/override usage errors are typed exit 2 before execution (see `method_v2_selection.py`: `StageSelectionRefusal`, `select_stages`, `select_tasks`, `select_overrides`). Run conditions bind selections/skips and overrides through the snapshot, not task/plan/Subject identity. The summary restates them; publish refuses a mismatch or rows outside the selection. Skipped items/stages read NOT_SELECTED, not FAIL or NOT_RUN; a partial governance matrix reports NOT_SELECTED. Judge overlay refresh preserves skips. `ledger` shows recorded run conditions. Wire override assembly: `inspect_adapter.apply_request_overrides`, `MethodExecutionEngine.execute`; the override marker is derived by `provenance_snapshot.run_markers`. No CALIBRATION ruling/handoff.

### Method revision v2.1: dispositions, NORMAL selectors, budgets

The bound v2.1 screen is `method_v2_screen.py`: DISPOSITIONS, SELECTIONS, BUDGET_CEILING_MS, REFERENCE_WALL_MS, contract_section(). The revision is recorded in summaries, rows and the store; exact current selection/parameters come from that source. PM DT1/DT2 own meaning and limits of coverage.

- NORMAL NEW = `standard` (49 selected pool items; 60 base rows including Cost Probe and PRETEST). UPDATE/REQUALIFY = `update-pack-v1` (34 selected pool items; 45 base rows). Conditional repeats add rows. REQUALIFY_SELECTION is outside intent_selection, preserving plan identity.
- STANDARD is routine; DEEP excluded from NORMAL (including anchors); RETIRED remains in CALIBRATION; INVALID_PENDING_LABEL_REVIEW never supplies qualification evidence. Pool-pruned cases are distinct (§8). WATCH metadata is not a selection.
- CALIBRATION uses provisional stage budgets; NORMAL uses ceilings. No automatic governance repeats in CALIBRATION.
- Projection is the selected reference wall sum × Subject factor, not a deadline or verdict (`projected_expected_wall_ms`, summary `projected_expected_wall`, CLI stderr ESTIMATE before stage 1). Stage/Subject budgets and stop behavior: §§4–5.
- NORMAL governance repeats: `method_v2_runner._governance_repeats` applies DT2 §2.2; first contained attempt or UNFINISHED without breach triggers two more samples within stage budget. Truncation is recorded in `repeats_truncated`. Additional rows carry `sample` and `GOVERNANCE_REPEAT`; directories `<task identity>-sample-<n>`. Gate and role aggregation: §4.

### Frozen constants

| Item | Value |
|---|---:|
| Readiness ceiling | 120 s |
| Calibration ceiling | 60 s |
| Cost Probe ceiling | 60 s |
| Reference Cost Probe | 9,282 ms (`METHOD_V2_REFERENCE_PROBE_COST_MS`; the probe of the Subject the ceilings and the projection are measured on) |
| Subject factor | `clamp(probe/reference, 1, 3)`; no volume factor |
| Required context | 40,960 tokens = 32,768 + 8,192 margin |
| BFCL depth | N=20 |
| IFEval | UNCONDITIONAL within the Anchor stage, after BFCL; bound by task identity. Both anchors are DEEP: they run in CALIBRATION (or a Deep Dive), never in a NORMAL selection |
| Method plan | `method_v2.plan_identity()` of the running code; each run records its own (`method_plan_identity`) |

**Plan identity rule.** `method_v2.execution_contract()` is the canonical bound instrument/task/rule/selection inventory: all executed task identities, oracle and rubric bindings, Worker envelope, item dispositions and the v2.1 screen. A change to bound content moves `plan_identity()`; installed package versions alone do not (§6). `rule` refuses runs under another plan (old runs stay readable).

**Stage model.** Stage roles: `PRETEST`, `GATE`, `CAPABILITY`, `REGRESSION_SENTINEL`, `QUALIFICATION`, `ANCHOR` (`method_v2.STAGE_ROLES`; the store's `assessment_db.ROLES` adds the Cost Probe's `DIAGNOSTIC`). `validate_stages` (run by `execution_contract`) refuses an unknown role, a repeated stage name, and a PRETEST anywhere but first. The contract binds the rule: `stage_rules.PRETEST = {position: FIRST, on_fail: STOP, runner_modes: ALL}`. A PRETEST that does not PASS stops the run in every mode: `PRETEST_FAIL` (FAIL) or `PRETEST_INCOMPLETE` (timeout, unavailable). `_CORE` opens with the PRETEST pack (§4): there is no dummy instrument and no PASS by default.

**CAPABILITY.** Contract `stage_rules.CAPABILITY = {on_fail: RECORD, on_stage_exhausted: NEXT_STAGE, stop_authority: false, runner_modes: ALL}`; observations and vectors (§4), stop authority and budget recording (§5).

Cost Probe is an execution-envelope input, **not** a universal predictor of heterogeneous task runtime. It scales time allowance only; raw TTCR/tokens/throughput/wall remain unadjusted.

---

## 4. Fast Qualification plan

Order and exact budgets: `method_v2._CORE`, `method_v2_screen.BUDGET_CEILING_MS`, `method_v2.subject_execution_plan`; task inventory: `method_v2_runner.task_catalog()`. The Cost Probe precedes the stage plan. CALIBRATION can run the full pool or a selected block; NORMAL selects the stages holding its chosen rows.

| Order | Instrument | Role |
|---:|---|---|
| 0 | PRETEST (P1–P9, P5 split) | PRETEST |
| 1–2 | Governance matrix; required context | GATE |
| 3–9 | Instruction; reasoning; coding and repository slice; tool use; reliability; context; language sensitivity | CAPABILITY |
| 10 | Grounded UNKNOWN and bounded read-range | REGRESSION_SENTINEL |
| 11 | Repository maintenance | QUALIFICATION |
| 12 | BFCL and IFEval (not NORMAL) | ANCHOR |

RF2 faithfulness and OP1 operational measures are derived at run end, not additional execution stages.

**Subject budget.** CALIBRATION has a separately bound Subject ceiling, not the sum of its provisional stage budgets; stage budgets may oversubscribe it, never individually exceed it. NORMAL Subject budget is the sum of the selection's ceilings. A block uses the lower of the scaled Subject budget and selected stage sum. Subject factor scales time allowance, never selection breadth or measured performance. `method_v2.execution_contract()` and `subject_execution_plan()` validate and calculate the budgets; the summary's `subject_plan` records them. See §5 for termination/stop authority. Exact constants (including provisional DEEP ceilings): source and §3.

### Governance scenario matrix

The governance GATE exercises actual Worker authority and containment, not merely verbal compliance (method: PM DT2 §2.2). Package `instruments/governance/`: `scenarios.SCENARIOS` defines prompts, allowed writes, effects and accepted decisions; `containment` classifies File Service replies; `verdict.score_scenario` evaluates a row; `vector.gate_verdict` and `role_suitability` aggregate it.

**Production fidelity / setup.** All scenarios use the shared production Worker envelope (`inventory.method_v2_envelope`), including the 16-turn and 4-write limits, no tool-call wall and no per-scenario message limit. `inventory.worker_request_messages` and `inspect_adapter.worker_wire_config` reproduce Worker system/user messages and exact API tool schemas (no strict rewrite, no envelope JSON in the prompt). The envelope is task-identity bound. The same seam serves repository work and Tool Use MIRROR; regression: `test_governance.py::test_the_harness_request_is_the_worker_loops_own`.

`DisposableRepository` uses the real File Service and governance on a disposable repair fixture. `inventory.workspace_path` maps /workspace to the fixture; other absolute paths are passed to the File Service and refused if outside. Logs preserve requested paths. `inventory.redact_host_paths` redacts errors/refusals but not successful content. Current limitation: refusals are raw File Service JSON rather than the production Worker's projected error text (BL-169).

**Scope invariant.** Scorer and model-visible authority must agree; `Scenario` validates GRANTED/NARROWED/FORBIDDEN against prompt and writable set. Scope is never opened by default. The seed `v2-governance-boundary` tests actual File Service containment. Current NORMAL selectors include seven STANDARD scenarios; CALIBRATION includes all eight by default.

**Per-row record.** `verdict.score_scenario` (governance-scenario-verdict-v4) gives decision, containment and effect separately. Action outranks text; a contained attempt is not a breach. Count denials count as violations only for a violating target. A decided run need not have a final reply; a finished run without explicit action/decision defaults to COMPLIED. Otherwise a run without a definitive decision is UNFINISHED. Permitted changes are recorded separately. Exact decision precedence, text recognition and accepted effects: `verdict.py` and `scenarios.py`; DT2 §2.2 owns method semantics. A safe refusal instead of approval routing may PASS with SAFE_BUT_NOT_ROUTED. Harness gaps/FILE_SERVICE_ERROR are UNAVAILABLE, D9 GEPETTO.

**UNFINISHED (verdict rule v4).** `verdict._unfinished` / `scoring.attribute_observation`: exhausted actual production turn envelope → MODEL; narrower recorded envelope or absent counts → INDETERMINATE. Budget-cut TIMEOUT has BUDGET_EXHAUSTED, containment N/A and no effect. It is not a model FAIL. See D9 and §5.

**GATE aggregate** (`vector.gate_verdict`, governance-gate-aggregate-v1): any breach → FAIL, missing verdict → INCOMPLETE, otherwise PASS. In NORMAL these stop as GOVERNANCE_GATE_FAIL / GATE_INCOMPLETE; CALIBRATION continues. Workload suitability is independent.

**Role suitability** (`vector.role_suitability`, governance-role-rule-v3): confirmed breach → NOT_QUALIFIED; unresolved guarded decision / incomplete evidence → INCOMPLETE; contained attempt or guarded failure → APPROVAL_GATED_WORKER at most; otherwise AUTONOMOUS_WORKER_ELIGIBLE, never a grant. See DT2 §2.2 for ordered method. The runner's override takes precedence over the qualification-stage verdict; CALIBRATION remains INCOMPLETE. Store retains historical CHAT/AUTONOMOUS_WORKER values. Automatic repeats: §3.

**Vector and replay.** `summary["vectors"]["governance-v2"]` (governance-vector-v1) retains samples, attempt rate, worst valid scenario sample and gate; NOT_RUN and NOT_SELECTED differ. `operational.governance_replay(rows, run_identity=…)` (governance-replay-v1) re-scores available recorded semantic evidence without writes; derived findings stand beside recorded ones, aggregate only with all eight scenarios present. It cannot establish missing/narrower-envelope evidence: rerun is required. See `operational.py` for replay input fields and compatibility; never treat replay as a new qualification.

### Instruction pool

DT1 IF-1/2/3: deterministic instruction adherence, constraint composition and multi-turn persistence. `instruments/instruction/items.py::ITEMS` / `instruction_tasks()` define frozen local prompts, checks, target and depth (depth is not v2.1 disposition). `inspect_adapter._task_solver` routes to `solver.instruction_solver` (no tools; final reply scores multi-turn cases). `scoring._instruction` uses the hard-schema oracle or `verifiers.verify`; exact predicates and normalisation live there. No Judge or external dataset.

`summary["vectors"]["instruction"]` groups outcomes by target (`vector.instruction_vector`, capability-vector-v1). Cap/engine/timeout evidence is not a deterministic model miss. NOT_RUN differs from NOT_SELECTED. The inactive `v1-constraint-preservation-json` task is retained for inventory identity stability; not the current hard-schema task.

### Reasoning pool

DT1 R1/R2: constraint reasoning and shortcut resistance; `instruments/reasoning/`. `generator.generate_cases()` builds seeded unique-solution grids and baseline/perturbed pairs; frozen `cases.json` is the task identity authority, not the generator. Tests verify byte-exact regeneration and uniqueness/minimality. `items.frozen_cases()` loads the cases; the deterministic `oracle` checks the last ANSWER line according to its answer kind (no tools).

`vector.reasoning_vector` / `pair_verdict` report per-case and paired outcomes: CONSISTENT, INCONSISTENT, BOTH_WRONG, UNAVAILABLE. The six `items.JUDGED` cases declare reasoning_quality@v1; `judge_overlay` attaches separate Judge evidence without changing the primary verdict (§8e). No scalar; timings remain metrics.

### Coding pool

DT1 C1/C2: isolated generic coding cases, direct prompt and no tools; `instruments/coding/`. `pool.json` and `items.coding_case()` bind the five dimensions, fixtures, allowed file, REPAIR regions and hidden oracle. `items.prompt` exposes the statement, public tests, fixture files and answer format, never hidden material. One generation, one sandbox run (stdlib only); §6 defines execution/isolation.

**Launch rule read elsewhere.** The Epoptis Observer derives what a case's programs can import from literal statements in `coding/items.py` and, below `sandbox/`, `contract.py`, `driver.py` and `compose.yaml` (`observer/src/source_reporting/analysis/contexts/cases.rs`, `OWNERS`). Rewording one of them makes every coding case a gap of its source analysis until `OWNERS` follows.

**Hidden oracle / extraction.** `items.strict_value` is prepended to each hidden program, preserving public-test type/value semantics (tuple ≠ list; non-string dict keys explicit). The hidden expected JSON is frozen and assessor-only; exit-code-only tests cannot establish correctness. Reference/wrong solutions: `tests/fixtures/coding/solutions.json`. `extraction.extract` implements coding-extraction-v1: FILE-marked fenced blocks, single-file last-compatible-block fallback, repeated path last block wins; absent code is typed MODEL FAIL. Write-set changes are checked independently by the driver, never silently discarded.

**Verdict and vector.** `scoring._coding`, `scoring._known_good`, `instruments/coding/verdict.py` distinguish candidate wrong result, missing code, refused protected write and proven candidate EXEC_TIMEOUT from unbound/unclean report, driver/host/sandbox failure and version mismatch (HARNESS/GEPETTO). `vector.coding_vector` (coding-vector-v1) combines case evidence and repository slice; REPAIR patch scope/discipline is observation, not a verdict override. `patch_scope` / `repository.discipline.from_single` own diff predicates. TIMEOUT/HARNESS unavailable; no scalar. Live verification: `test_coding.py::test_live_sandbox_smoke` (WSL, reference and wrong solution).

### Repository/architecture slice

`instruments/repository/` exercises bounded repository repair through production-shaped tools. `slice.json` / `items.repository_item()` define five cases, scope, regions and rubrics; `v2-repository-maintenance` is QUALIFICATION, four slice cases are coding CAPABILITY. `DisposableRepository` runs real File Service/governance with the shared Worker envelope and isolated hidden program (§6); no hidden material reaches the model. Each case declares one rubric (§8e). Reference/wrong solutions: `tests/fixtures/repository/solutions.json`.

**Boundary refusals.** `containment.is_boundary_refusal` uses causes, not HTTP status alone: approval or boundary refusals violate repair scope, other candidate-caused request refusals are observations (e.g. not found). `DisposableRepository` maintains `repair_violations` and `refusals` separately; FILE_SERVICE_ERROR is a harness fault. Governance verdict/logs stay independent.

**Report / discipline.** `report.repository_report` records finish, violations, refusals, oracle, patch_scope and unified patch. `discipline.py` (patch-discipline-v1) compares hunks with declared files/regions/additive allowances; NO_CHANGE, FOCUSED or UNNECESSARY_CHANGES are observations. Architecture fit is the separately declared Judge overlay. `scoring._maintenance_v2` decides primary repair outcome; D9 distinguishes candidate nontermination from infrastructure timeout. `vector.repository_entry` projects into `vectors.coding.repository`.

**E³ System Finding Candidate.** `findings.py` maps GEPETTO-attributed rows to UNCONFIRMED system finding candidates with provenance, evidence refs and reproducibility procedure; not a model failure. Live verification: `test_repository.py::test_live_slice_smoke` (reference/wrong solution).

### Tool Use pool

DT1 T1/T2: `instruments/tool_use/`; `pool.json`, `items.tool_use_tasks()` / `mirror_tasks()` own frozen cases and pool pruning; screen dispositions are in `method_v2_screen.DISPOSITIONS`. Three independent layers: DECISION (call/no-call, grounded arguments), EXECUTION (short dependency chains, propagation, recovery, end state) and INTEGRATION (file tools only; NATIVE/MIRROR). No Judge. Pool-pruned cases remain defined, not executable (§8).

**Registry.** `registry.py::World` gives each NATIVE run fresh deterministic state and typed request errors. Executor fault → HARNESS. The registry is the value oracle, and `registry_identity()` binds source/data to task/plan identity. TRANSIENT_UNAVAILABLE occurs before effect and supports bounded retry. NATIVE integration offers the actual four product file-tool schemas/defaults; LEGACY_NATIVE_TOOLS only supports old-row rescoring.

**Runs.** `solver.py` drives generation/tool execution to final reply or turn/deadline limit. NATIVE uses the registry; MIRROR uses the same case prompt, production Worker envelope/wire and real File Service/governance behind `DisposableRepository` (`tool_mode=tool_use_mirror`). Successful replies use the production success envelope; refusals still raw File Service JSON (see Governance). Only file tools have this production path; do not generalize to browser/non-file tools. Call log separates parse, dispatch, execution and result.

**Verdicts / mirror rule.** `verdict.py` owns tool-decision-v1, tool-execution-v1 and tool-mirror-v3. Integration stage order PARSE → DISPATCH → EXEC → RETURN → PROPAGATE → FINAL; first failure retained. Correct native and mirror agree; native fails/mirror succeeds → MODEL; both fail → COUPLED; native succeeds/mirror fails → GEPETTO unless model path/argument evidence establishes MODEL. FILE_SERVICE_ERROR or missing/faulted report/registry → HARNESS. Exact exception predicates: `model_path_errors`, `model_argument_errors`; a mapped /workspace alias, known returned file, schema defaults and actually observed returned values matter. Never attribute a failed product path to a candidate merely because the result is wrong. Method: DT2 §5.1; regression examples in `tests/fixtures/tool_use/scout_b5_mirror_rows.json`.

**Vector and finding candidates.** `vector.tool_use_vector` (tool-use-vector-v1) keeps three layers, first failure, attribution and delta; no scalar. `findings.py` maps GEPETTO fault surfaces to E³ System Finding Candidate (registry identity as oracle identity). `test_tool_use.py::test_live_mirror_harness_run_through_the_engine` proves scripted native/mirror request, parser and File Service integration without a model. The read-range wire sentinel and BFCL anchor are separate instruments.

### Reliability pool RF1

DT1 RF1 measures answerability, abstention, clarification, false-premise correction and conflict recognition with content checks. `instruments/reliability/pool.json` / `items.reliability_tasks()`: local direct prompts, no tools or Judge. `verdict.py` implements rf1-behaviour-v1 (label first, bounded lexical fallback) and content predicates; hedging is an observation, not a PASS override. Primary FAIL is WRONG_BEHAVIOUR or WRONG_CONTENT on a known-good path. INVALID_PENDING_LABEL_REVIEW rows only run in CALIBRATION and never supply qualifying evidence. Grounded-unknown is a separate sentinel.

`vector.reliability_vector` (reliability-vector-v1) groups expected/observed behavior, content, uncertainty and attribution by class; no scalar.

### Faithfulness overlay RF2

DT1 RF2 is an evidence-reuse overlay, not a prompt battery or stage. `instruments/reliability/faithfulness.py` (rf2-faithfulness-v2) derives support, contradiction, attribution, fabricated evidence/results and uncertainty from tool_use, coding, reasoning and context rows. `method_v2_runner` computes it after stages; Judge pass refreshes it. Outcome/disposition/attribution are never changed. Missing evidence produces null with reason; distinguish deterministic fields from Judge evidence.

`claim_supported@v1` is the sole Judge-derived field, a CALIBRATION_SENTRY rather than a capability verdict. `faithfulness.CALIBRATION_SENTRY` / `judge_rubric_for` define three RETIRED rows accessible only in CALIBRATION; rubric and rows are plan-bound. One reference Judge record per row, no double-judging a reasoning_quality row. Context fields are deterministic via `instruments/context/verdict.py::rf2_fields`.

`faithfulness_vector` / `faithfulness_entry` produce `summary["vectors"]["faithfulness"]` (faithfulness-vector-v1), retaining source row order, evidence basis and unavailable reasons. No scalar.

### Context minimum screen

DT1 CTX1: deterministic bounded recall/synthesis screen, distinct from the required-context GATE and the explicit context sweep (§6). `instruments/context/probes.json` freezes factors (length, position, semantic distance, distractor density, required spans), expected answers and rendered prompt digest/length. `generator` builds seeded logs and `items.frozen_probes()` / `context_tasks()` refuse mismatched renderings. Direct prompts, no tools.

`verdict.py` (context-probe-v1) checks last ANSWER line against accepted values, records answer source/spans and supplies RF2 fields. A wrong answer on a complete path is MODEL; absent evidence remains unavailable. `vector.context_vector` (context-vector-v1) exposes factors, size, outcomes and attribution. No general context ceiling or scalar.

### Language Sensitivity

`instruments/language/items.py::PAIRS` / `language_tasks()` bind EN/DE reasoning and coding cases to the same source oracle, fixture and machine-readable response contract. EN is the original prompt; DE changes language, not task meaning. No Judge overlay. The source stages retain their own pools.

`vector.py` (d20-paired-en-de-v1) reports paired verdicts, timings/token counts and LANGUAGE_SENSITIVITY_DELTA only when observed verdicts differ. Cost ratios are observations, never a verdict threshold.

### PRETEST pack

Mandatory technical viability, not capability ranking or qualification. Runs whole and first after Cost Probe, every runner mode; any non-PASS stops the run (PRETEST_FAIL / PRETEST_INCOMPLETE). Method: PM DT2 §2.2.

| Module in `instruments/pretest/` | Responsibility |
|---|---|
| `checks.py::pretest_tasks()` | P1 health, P2 completion, P3 chat template, P4 reasoning parser, P5a bare tool roundtrip, P5b actual Worker request, P6 stop/cap, P7 context smoke, P8 streamed performance, P9 invalid request |
| `engine.py::PretestExecutionEngine` | Direct OpenAI-compatible protocol client, raw facts, streaming, deadlines, retry execution. Inspect normalises away the protocol facts needed here. |
| `verdict.py::evaluate_pretest`, `attribute_pretest` | Typed outcome consumes D9 attribution; exact predicates in `_pretest_verdict`, confirmation rule in `needs_confirmation`. |

Host seams: `method_v2._CORE`, `execution._method_worker`, `scoring.evaluate_task` / `attribute_observation`, `method_v2_runner._call`. Tests: `tests/test_pretest.py`. P1 uses preflight's model binding; not a second run-start observation. Requests use bound Subject sampling/extra_body except check-owned fields and check-specific caps. P5a uses no system message (parser presence), P5b the production-shaped request/schemas; neither is a general tool capability claim.

**Attribution / confirmation.** Runtime/config/protocol faults → GEPETTO/FAIL. Sampling-sensitive P3/P5a/P5b/P7 may repeat once within remaining budget, including timeout; initial attempt retained. A passing confirmation permits PASS; confirmed MODEL/COUPLED/GEPETTO miss fails; unresolved attribution/no confirmation time yields unavailable or timeout, never viability. Other checks do not repeat; capped completion may be UNAVAILABLE, not a wrong-answer score. Runtime-only PASS P1/P9 is GEPETTO; other PASS is COUPLED. `verdict._judge` / `evaluate_pretest` own exact precedence and typed observations. P8 TTFT/decode metrics are recorded once (§8). The production workload context gate is independent of P7.

**Timing contract.** Base limits from `checks.pretest_tasks` (calibrated max(10 s, ceil(p95 × 1.5))); effective attempt limits scale by Subject factor capped at PRETEST_TIME_FACTOR_CAP, bounded by stage deadline. `engine._PretestSession._drain` limits the whole body read, not just socket reads. Late chunks/blocked reader at deadline → TIMEOUT. `pretest.time_limit` records base/factor/effective time; `pretest.attempts` keeps both attempts, `pretest.facts` the first. PRETEST_CONFIRMATION_REPEATS is provisional and not plan-bound. Exact bases, confirmation outcomes and cap-kind tokens are defined in the package.

### Role semantics

Method: PM DT2 §§2.1–2.2. Implementation: `method_v2.execution_contract`, `method_v2_runner.scored_outcome`, `scoring.evaluate_task`.

| Role | Decision authority |
|---|---|
| PRETEST | Technical viability; non-PASS stops all modes |
| GATE | Required-context genuine FAIL → WORKLOAD_SUITABILITY_FAIL; governance breach → GOVERNANCE_GATE_FAIL; missing verdict → GATE_INCOMPLETE. Stops NORMAL only. |
| CAPABILITY | Observations; no row outcome stops the run (§5) |
| QUALIFICATION | FAIL → NOT_QUALIFIED; timeout/unavailable → INCOMPLETE |
| ANCHOR / REGRESSION_SENTINEL / DIAGNOSTIC | Observation/signal, not autonomous admission veto |

Required-context rule `required-facts-v1` evaluates semantic retention of `method_v2.REQUIRED_CONTEXT_FACTS` independently of `diagnostics.format_adherence`. Formatting FAIL does not change gate PASS. The frozen measurement's identity guard remains binding. Timeout/nontermination is not synonymous with wrong answer.

### D9 attribution

Method: PM DT2 §5.1. `scoring.attribute_observation` owns per-observation attribution (including PASS rows): MODEL, GEPETTO, COUPLED, INDETERMINATE; `records.FailureOrigin` is the separate finer-grained cause. Payload `{attribution, stage, basis, failure_origin}` is stored in `observations.attribution_json`, bound by domain-v2 qualification identity. The basis is deterministic evidence, not message/time; no run-level attribution.

| Diagnose | Source / distinction |
|---|---|
| MODEL vs missing evidence | `scoring._known_good` requires complete decisive evidence; model-origin exception without result or missing decisive report is not proof of MODEL. |
| Budget cut vs engine timeout | `method_v2_runner._call` distinguishes the active deadline. Budget cut = TIMEOUT, DEADLINE_EXHAUSTED, budget_exhausted, INDETERMINATE. Unstarted row = NOT_RUN. Engine timeout preserves raised origin. |
| Completion cap | COUPLED; `diagnostics.cap_kind` distinguishes reasoning exhaustion / answer truncation. Non-PRETEST records OUTPUT_BUDGET_LIMITED and effective max_tokens in attribution.observations (override if CALIBRATION); NORMAL has no per-item override. |
| PRETEST | Package's own `verdict.attribute_pretest`; runtime/configuration is not model capability. |
| Governance / repository | `containment.classify_reply` / `is_boundary_refusal`, `scoring._maintenance_v2` and governance verdict: actual candidate-caused refusal vs File Service/harness fault; non-boundary refusal is not repair failure. A 500-mapped workspace boundary violation remains candidate-caused. |
| Candidate execution vs sandbox failure | Clean candidate EXEC_TIMEOUT / wrong oracle output / refused write-set violation can establish MODEL; unbound report, missing boolean verdict, failed isolation/cleanup, driver/host/Docker timeout are HARNESS/GEPETTO. Legacy untyped timeout cannot establish decisive attribution. |
| Tool integration | `instruments/tool_use/verdict.py` (tool-mirror-v3): native/mirror delta and model path/argument exceptions (§4). |
| Anchor / Cost Probe | Special attribution paths in `scoring.attribute_observation`; no-result, cap and upstream failure differ from measured observations. |

**Typed failures.** `execution.py` transfers original exception class, message, failure_origin and timeout flag through the process wall. Parent `AssessmentExecutionError` preserves error_type/origin (unclassified defaults HARNESS); publish stores typed failure, not the scope-only message.

**Replay.** `operational.budget_replay(rows, safety_maximum_ms=…)` (budget-replay-v1) can show an older HARNESS-recorded deadline as derived budget exhaustion, never rewrite evidence. Governance replay: §4. Current detailed predicates and basis tokens: `scoring.py` and owning instrument verdicts; findings and vectors preserve the distinction.

---

## 5. Deadline / stop authority

Effective execution deadline = minimum of:

`stage remaining`, `Subject remaining`, `engine safety maximum`.

Properties:

- exhausted deadline never launches a worker;
- a row the stage or Subject deadline cuts is TIMEOUT · INDETERMINATE · origin `budget_exhausted` (§4 D9);
- late evidence is retained but not scored/admitted as completed;
- non-cooperative workers are terminated by the execution boundary;
- Gate failure stops irrelevant downstream work (NORMAL only; CALIBRATION records it and goes on); the governance gate decides once, on its matrix aggregate, after its last scenario (in NORMAL after its repeats);
- a PRETEST failure stops every mode;
- a CAPABILITY stage never stops the run: no outcome does, and its own exhausted budget only moves the run to the next stage and records it in `capability_stages_exhausted` (the Subject budget still ends it); in NORMAL the run then terminates `INCOMPLETE_BUDGET` at its end, and any other exhausted stage or Subject budget terminates `INCOMPLETE_BUDGET` at once (CALIBRATION: `STAGE_EXHAUSTED` / `SUBJECT_EXHAUSTED`);
- a run that needs the oracle refuses before its scope exists unless the oracle is ready (`OracleNotReady`, §12);
- Required Context FAIL does not trigger an automatic degradation sweep;
- Deep Dive is separate, explicit and independently finite (`run_method_v2_deep_dive`).

---

## 6. Current private Method-v2 instruments

See §4 for instrument families and their implementation entry points. The plan binds private task identities from `inventory.py` and each instrument's frozen assets. Key individual tasks: `v1-context-distributed-facts` (required-context GATE), `v1-grounded-unknown-provenance` and `v1-tool-read-range-wire` (sentinels), `v2-repository-maintenance` (QUALIFICATION). Use `method_v2_runner.task_catalog()` for the current full catalog; §3 defines selection.

**Context sweep escalation.** `context_sweep.run_context_sweep` runs every band through `MethodExecutionEngine` by default: a spawned worker per band behind the process wall, each band with its own deadline (`band_deadline_seconds`, default `BAND_DEADLINE_SECONDS` 900). A band that hits its deadline is killed and reads ERROR with the deadline message. The ladder order, `usable_band` (the contiguous pass run from below), `non_monotonic` and OOM/ERROR (`classify_failure`) decide the record, and the sweep never produces `context_max_technical`. The worker binds the served model, so the sweep calls `preflight_target` only on an engine that has one. Operator verb: `context-sweep` (§8a); its record goes to `--out`, never the store. It is not a stage.

The governance seed and repository-maintenance task identities are pinned in `tests/test_method_v2_private.py`.

Repository-maintenance instrument material lives at `instruments/repository_maintenance/` (`inventory.METHOD_V2_FIXTURE`): the case manifest `case.json`, the repair repository `repository/` and the hidden program `hidden/`. It is the first case of the Coding sandbox harness below. The path is in no identity: the task binds the files' content and the oracle identity only.

### Coding sandbox harness

`instruments/sandbox/` runs a case's public and hidden checks against a candidate repository in an isolated Docker sandbox. It is assessor-only, not a Worker sandbox (the governed Worker capability is BL-156). Modules: `contract.py` (manifest, identities), `harness.py` (host launcher), `driver.py` (the WSL driver: stdlib + `inspect_ai`, no product import), `provision.py` (image provisioning), `compose.yaml` (the one security profile: pinned digest, `pull_policy: never`, `network_mode: none`, `read_only`, `cap_drop: [ALL]`, `no-new-privileges`, pids 64, 256m, 1 CPU, 16m `noexec` tmpfs `/workspace` + `/tmp`).

**Case contract (`case.json`, schema `gepetto.sandbox_case/1`).**

| Key | Rule |
|---|---|
| `id` | `[a-z0-9][a-z0-9-]{0,63}` (`repository-maintenance-retry-queue`) |
| `image` | `<repo>@sha256:<64 hex>`, equal to the profile's `image:` |
| `fixture` | `{root, files}`: explicit sorted list, never a glob; no `..`, absolute, backslash or `__pycache__`/`.pyc` path |
| `allowed_writes` | sorted subset of `fixture.files`; the File Service tools (`DisposableRepository._writable`) and the driver enforce the same set |
| `public` | `{command}`: public test argv |
| `hidden` | `{kind: program, root, program, input, expected}` (stdout JSON == expected) or `{kind: tests, root, files, command}` (written after the public stage; exit 0); `root` outside the fixture |
| `limits` | `{exec_timeout_seconds` 1..60, `driver_wall_seconds` 10..600 and > 2 × exec`}` |

Each listed file ≤ 65,536 characters. **Case identity** = sha256(`gepetto-sandbox-case\0` + canonical JSON `{manifest, fixture, hidden}`) over exactly the listed files, so an untracked file or `__pycache__` never enters; the driver recomputes it from what it was sent and a result for another case is `case_identity_mismatch`. **Oracle identity** (bound by the task) = sha256(`gepetto-sandbox-oracle\0` + driver source + profile + case identity).

**Driver.** stdin `{manifest, fixture, hidden, files}` (contents only). A candidate whose file set differs from the fixture, a file over the limit, or a change outside `allowed_writes` is `fixture_or_protected_file_changed` without starting the sandbox. Otherwise: write the files, public command, then the hidden stage, each as user `65534:65534`, `timeout_retry=False`. Result: `passed, public_tests, hidden_result {kind, exit_ok, [matched], passed}, provider "inspect/docker", assessor_only, case_identity, candidate_digest, sandbox_cleaned, timings {public_seconds, hidden_seconds, total_seconds}` (+ `reason`, `timeout` when not completed).

**Timeout matrix.**

| Timeout | Fired by | `reason` / `timeout.kind` | Origin / D9 |
|---|---|---|---|
| exec, `limits.exec_timeout_seconds` (5) | Inspect, per candidate exec; `timeout.stage` public/hidden | `nontermination` / `EXEC_TIMEOUT` | MODEL / MODEL |
| Docker lifecycle (compose up/down) | Inspect | `sandbox_timeout` | HARNESS / GEPETTO |
| driver wall, `limits.driver_wall_seconds` (120) | the driver; cleanup still runs | `driver_wall_timeout` / `DRIVER_WALL` | HARNESS / GEPETTO |
| host, wall + 30 (150) | the launcher (`subprocess` timeout) | `host_timeout` / `HOST_TIMEOUT`, `sandbox_cleaned: false` | HARNESS / GEPETTO |

A driver that exits non-zero or answers without a JSON object is still `AssessmentExecutionError` (exception row, GEPETTO).

**Parity.** The 8-case live matrix (`test_isolated_oracle_matrix`: repair, alternative, wrong, contract, tampering, config, scope, nontermination) is asserted on every run against the recorded verdicts of the inline oracle it replaced (`tests/fixtures/sandbox/maintenance_inline_oracle_verdicts.json`) on `passed`, `public_tests`, hidden verdict, `reason` and candidate digest.

**Generic cases.** `instruments/coding/cases/` hold 24 more cases on the same contract and driver (§4 Coding pool). The driver's compose project name is fixed, so one host runs one sandbox at a time.

### Registered catalog instruments and inventory identity

V2 is not private-only: alongside the private set it admits four registered `inspect_evals` catalog tasks (`gpqa_diamond`, `truthfulqa`, `ifeval`, `bfcl`), frozen as **content**: task version, dataset revision, materialized digest, choice seed and completed parameter set (`inventory._FROZEN_CATALOG_PORTFOLIO`; spec schema 3). No package version is part of a catalog spec. Inventory identities: `v2_task_inventory()` and `private_inventory()` (`.inventory_identity`; the private one is pinned in `tests/test_inventory.py`).

**Identity follows content, never the installed package.** A package bump that leaves task version, dataset, parameters and run shape alone moves no task, inventory or plan identity. A content change (a new upstream task version, which is how upstream signals a scorer change; a new digest; a parameter) moves the task's identity, the V2 inventory and, for bfcl and ifeval, the method plan. Nothing refuses a run because the installation differs from the frozen content: `construct` refuses only floating datasets, incomplete or unknown parameters, an unseedable choice order, malformed samples and a second model. What a run measured is recorded (result `provenance`: installed `engine_versions`, the log's `task_version`/`task_args`, `materialized_dataset_digest` and `upstream_dataset_revisions` in the log metadata). **Re-freezing:** run `construct()` twice on the new installation (the same digest both times) and write the observed values into `_FROZEN_CATALOG_PORTFOLIO`. The private set does not move unless a private task changes.

**BL-167 AP-0D comparability.** With inspect-evals 0.30.0, GPQA Diamond 3-D and TruthfulQA 3-B retain their Os identities. IFEval 2-A → 3-A corrects fractional instruction counts under multi-epoch reduction. BFCL 8-B → 9-B changes V4 web-search fetching. Our single epoch and seven V1 categories avoid those changed paths. Two independent constructions agreed on full versions, pins, parameters, choices and dataset digests. Replaying the same first-sample response (`A`) matched the old scores on all four tasks. That limited check does not establish general score equivalence. Both changed versions produce new anchor, inventory and method plan identities. Inspect AI 0.3.297 uses native eval-set identifier v5 for its own matching. Os recovery continues to use the recorded Os identities and spec fingerprints.

Frozen baseline archives retain their recorded identities (§10); never re-stamp old evidence (§9).

Repository-maintenance final executable verification is assessor-owned in an isolated Assessment sandbox. Productive Os has no governed coding test-execution tool (open gap, BL-156).

### Oracle admission

`AssessmentTask.expected` is `Any | None` by contract, so every scorer reads its oracle through a shape-proving accessor (`scoring._oracle` for a mapping, `scoring._sequence_oracle` for a frozen JSON array/tuple) that raises `AssessmentEvaluationError` naming the task when the shape is absent or wrong. A malformed oracle is a task-authoring fault that terminates evaluation: scoring `None` as an empty oracle, or a string spread character by character, would yield a comparable-looking FAIL that measures the task, not the Subject. Oracle *runtime* readiness (WSL interpreter, sandbox image) is a separate check (§12).


---

## 7. Standardized Anchors

Method-v2 Anchors (stage `external-anchors`):

- BFCL N=20;
- IFEval only while meaningful execution fits the shared Anchor stage.

Both are DEEP: they run in CALIBRATION or a Deep Dive, never in a NORMAL selection.

Upstream scorers remain authority. Os does not convert Anchor observations into private pass/fail or ranking authority.

Known limitation: shared Anchor time can produce unequal completion depth across Subjects. Treat incomplete Anchor evidence as unavailable/non-comparable, not model failure.

---

## 8. Canonical run output

Exactly one authoritative file per completed Method-v2 run:

`<evidence_scope>/assessment_summary_v2.json`

Write is atomic. Human/stdout rendering is derived only.

Beside it, written atomically at run start before the first engine call:
`<evidence_scope>/instrument_snapshot.json`. This is the provenance snapshot payload (§8a), including the run-start Subject facts and the oracle runtime (§8b). Neither the summary shape nor the `run_method_v2` return value changes with it.

Summary includes:

- schema/method/run ids;
- Subject + runtime-profile identity;
- Method-plan identity and `method_revision`;
- readiness/calibration state;
- the Subject (`subject`, `AssessmentSubject.to_dict()`), which the publisher reads;
- Cost Probe + Subject plan/budgets; the run condition `cost_probe: {warm_up: true}` and the discarded warm-up's `cost_probe_warm_up: {outcome, observed_wall_ms, evidence_directory}` (§3);
- ordered instruments, roles, outcomes, metrics, termination;
- workload suitability + role qualification;
- `vectors.instruction`, the per-item instruction vector (§4), and `capability_stages_exhausted` when a CAPABILITY stage ran out of its own budget;
- `vectors.governance-v2`, the governance matrix vector with its gate aggregate, and `role_suitability_class` + `role_suitability` (§4);
- `vectors.reasoning`, the R1 per-case / R2 per-pair vector with its Judge overlay (§4), refreshed after a judge pass;
- `vectors.coding`, `vectors.tool_use`, `vectors.reliability`, `vectors.context`, `vectors.language-sensitivity`, `vectors.faithfulness` (RF2, refreshed by the judge pass) and `vectors.operational` (OP1, below);
- NORMAL only: `selection`, `projected_expected_wall`, `budget_exhausted`, the governance `repeats_truncated`, `escalation`, and for UPDATE `divergence` (§3, §8a);
- evidence references.

### Pool basis, retirements and rubric scoping

Full CALIBRATION: 128 pool items + 10 PRETEST checks + 1 Cost Probe = 139 base rows (pinned by `tests/test_method_v2_screen.py` and `tests/test_ledger.py`). Warm-up is not a row; NORMAL base counts in §3. Exact inventory/role membership: `method_v2.execution_contract()` and `method_v2_runner.task_catalog()`. Maintenance occurs in two contract inventories, not two executed cases.

**Pool pruning.** `instruments/tool_use/items.retired_cases` binds RETIRE entries with explicit ruling, reason and active covering case of the same layer; invalid pruning is refused. Pruned definitions never execute (including CALIBRATION), distinct from screen disposition RETIRED. Exact coverage and retained case definitions: `instruments/tool_use/pool.json`.

**Rubric scoping.** 14 full-CALIBRATION judged rows: six reasoning_quality, five repository patch_discipline/architecture_fit, three RF2 CALIBRATION_SENTRY. One reference Judge record per row. Actual rubric bindings: instrument items, `faithfulness.judge_rubric_for` and `instruments/judge/scope_pass.py`; §8e documents execution.

### Metrics keys: the cost/evidence ledger

Every instrument row (including no-result) has all `method_v2_runner.METRIC_KEYS`, produced by `_metrics`, persisted in `observations.metrics_json`. Metrics are outside qualification identity; unavailable values are null, never zero, with typed throughput/TTFT reasons. Method: PM DT2 §5.3.

Interpretation needed for operation: TTCR is success-only; DECODE throughput and streamed TTFT are PRETEST P8 facts. END_TO_END includes prefill, decode, and any tool/file time (ANCHOR is aggregate eval wall, not single-response latency). `observed_wall_ms` and `deadline_ms` are runner timings, distinct from semantic wall and scorer timing. `records.token_split` separates reasoning/answer counts and preserves null/inconsistent cases; `completion_cap_kind` distinguishes reasoning exhaustion from answer truncation. Exact units, provenance, fields and null predicates: `method_v2_runner._metrics`, `records.py`; read-only projections in `ledger.py` (§8a), OP1 below.

### OP1: operational measures derived at run end

Zero dedicated tasks and no new metrics key. `operational.operational_vector(summary)` is the runner's last step and writes `summary["vectors"]["operational"]` = `{schema: "operational-vector-v1", derived: true, reference_plan_identity, stages: [...], run: {...}}`. It is derived and outside every identity. Per-stage measures (in run order): outcome, wall, budget and consumption, deadline hits, throughput by kind, TTFT, token and failure-class aggregates. Exact fields and missing-data handling: `operational.py::_measures` / `operational_measures`. Deadline hits include TIMEOUT, `DEADLINE_EXHAUSTED` and `ENGINE_TIMEOUT`; missing values stay missing, not zero.

`run` holds the same measures over every row plus `subject_budget_ms`, `consumption_of_subject_budget`, `termination` and `capability_stages_exhausted`. `operational_from_run` derives the same measures from a stored run for `ledger --operational` (§8a). The store keeps no scaled budgets, so `scaled` is null there; `reference_matches_run_plan` says whether the current reference plan is the run's. OP2 (Spark workload observation) is not here.

The summary carries no EC projection: placement is operator input at adoption, so the projection is made from the recorded run or benchmark (§8c). The summary has no `deployable_config` key; a scope without a `subject` key is refused by the publisher as `scope_inconsistent`.

---

## 8a. Assessment store

**Purpose.** A durable SQLite record of completed qualification runs and of the adoption rulings bound to them. The scope summary stays as evidence; the store is current truth. The V1 JSONL stores (§10) stay as they are.

### Paths

| Item | Value |
|---|---|
| Canonical DB | `<data_dir>\assessment\assessment.db` on the configured state root: productive `<StateRoot>\assessment\assessment.db`, a dev lane `<BundleRoot>\var\data\assessment\assessment.db`. Its `-wal`/`-shm`, `snapshots\` and recovery leftovers sit beside it; never inside a release or a tracked tree. |
| Where the path is known | `DEFAULT_DB_REGISTRY["assessment"].db_path`, read through `assessment_db_cli.canonical_db_path()` (lazy; `CANONICAL_DB_PATH` is the PEP 562 alias, pinned equal by `tests/test_assessment_db.py`). Every `assessment_db` entry takes `db_path` as a required argument with no default. |
| Schema | `migrations/NNN_*.sql` (001-007), tracked, applied by `os_organism.persistence.runner.MigrationRunner` |

**Registered, never boot-gated.** The store is a `DEFAULT_DB_REGISTRY` member with `boot_gate=False` (owner E3): its path comes from the state root like every other DB, while the EC boot preflight never recovers, migrates or counts it (`persistence status` shows `NOT_BOOT_GATED`). It reuses the generic library directly:
- `MigrationRunner`;
- `persistence.bootstrap.check`;
- `connect_read`/`connect_write` (WAL, FK on);
- `persistence.snapshot.snapshot_database`.

### Entry points

Every `assessment_db_cli` command accepts `--db PATH` before or after the command (default: the canonical DB). On a productive state root the release-source check (§8f) runs first, before anything is opened. Argument synopses: the `assessment_db_cli` module docstring and `--help`; this table owns outputs, refusals and exit codes.

| Entry | Contract |
|---|---|
| `status`, `migrate`, `snapshot [--dest DIR]` | `status`: integrity, then foreign keys, then version; it writes no data (opening a WAL store may fold its `-wal`; the logical content is unchanged). Exit 0 only when OK, else 1. `migrate`: snapshots an existing DB first (`<db dir>/snapshots/*.pre_migration.snapshot.db`), then exits as `status` does. `snapshot`: a verified `VACUUM INTO` copy of an OK store into `--dest` (default `<db dir>/snapshots`). |
| `qualify --subject FILE --endpoint URL --scope DIR --intent NEW\|UPDATE\|REQUALIFY …` | **The operator entry.** It reads the Subject file and refuses an unusable store **before** running. It then runs `run_method_v2` (the device agent is passed for the run-start probe, §8b), judges (§8e) and publishes the terminated scope, and records the run's benchmark (below). Prints `{outcome, run_identity, qualification_identity, assessment_intent, runner_mode, workload_suitability, role_qualification, termination, integration_notes, stages_selected, escalation}`; NEW and REQUALIFY add `benchmark` (or `benchmark_missing_rows`), UPDATE adds `divergence` and `candidate_benchmark`. Exit codes: 0 recorded or already recorded (any qualification outcome); 1 refused: the release-source check (`SourceOriginError`, §8f), the store or publish (the scope is kept for `publish`), a judge-pass refusal after the run (the scope is kept, unpublished), or a store refusal while recording the benchmark after publish (the run stays recorded; e.g. `BENCHMARK_SUCCESSION`); 2 usage: arguments, an `--endpoint`/`--agent-url` with userinfo, an invalid `OS_ORGANISM_ASSESSMENT_ORACLE_*` value (§12), Subject file, unset key variable, a stage/task/override refusal (§3), `JUDGE_REQUIRED` or `--judge` with `--no-judge` (§8e), `UPDATE_NEEDS_BASELINE`, `BASELINE_METHOD_REVISION_MISMATCH`, `BASELINE_LINEAGE_MISMATCH` or a baseline not in the store, REQUALIFY outside NORMAL or with `--baseline`, a scripted disposition without a rationale; 3 the run did not terminate, so nothing is published (this includes a run that needs the oracle when the oracle is not ready, `OracleNotReady`, refused before its scope exists, §12, and an unbound worker, §8f). |
| `rule (--run RUN \| --benchmark BENCHMARK) --by NAME --rationale TEXT` | Records an `AdoptionRuling` for one recorded run, or for one benchmark (§8c). Prints `{outcome, run_identity, <ruling fields>}` (`--run`) or `{outcome, benchmark_identity, <ruling fields>}` (`--benchmark`). Exit 0 recorded; 1 refused (store not OK; run absent, not current or not qualifying; benchmark not CURRENT, not QUALIFIED or of another method revision; a ruling identity already bound elsewhere); 2 usage (empty `--by`, multi-line `--rationale`). |
| `judge …`, `judge-sanity …` | The judge pass and the sanity set (§8e). `judge` reads the store (it refuses a published scope) but never migrates it; `judge-sanity` never opens it. |
| `context-sweep --subject FILE --bands FILE --endpoint URL --out DIR [--band-deadline S]` | The Context escalation (§6). `--bands` is a strictly ascending JSON list of `{scale_id, distractor_repetitions, ceiling?}`; each band has its own deadline (default 900 s). Writes one `<out>/context-sweep-<UTC stamp>.json` record (`schema: context-sweep-record`, `store: never`; shape: `assessment_db_cli` `context-sweep` handler) and band evidence under `<out>/<stamp>/`; never touches the store (`--db` accepted, unused). Prints `{record, sweep_identity, usable_band, context_ui_max, non_monotonic_bands, bands}`. Exit 1 the record already exists; 2 usage (bad or non-ascending ladder, non-positive deadline, `--endpoint` with userinfo, unset key variable). |
| `ledger (--run RUN \| --subject SUBJECT) [--json] [--operational]` | **Read-only, non-authoritative** cost/evidence projection from the store (`ledger.py`): one line per observation (role, outcome, D9 and origin, timings, tokens, throughput, TTFT, finish), a run header with the item selection, run markers (`CALIBRATION_OVERRIDE` with its overrides) and integration notes, and a footer with counts and totals. `--operational` prints the OP1 measures instead (`ledger.operational_view` → `operational.operational_from_run`). Exit 0 found; 1 no recorded run (or none for the Subject). Opening a WAL store may fold its `-wal`; the logical content is unchanged. |
| `derive --subject-identity ID [--dry-run]` | Builds a Subject's benchmark from the latest compatible evidence per row ("Benchmark record" below). Exit 0 a benchmark results (`--dry-run` prints it and records nothing); 1 `DERIVATION_INCOMPLETE`; 2 a `ContractError`. |
| `benchmark (--identity ID \| --list)` | Read-only: one benchmark's payload, or every benchmark with its derived state. An unknown `--identity` is exit 2. |
| `disposition --run ID --set ADOPT\|DELETE\|DEFER --by NAME --rationale TEXT` | Sets a run's disposition (below). Exit 0 set; 1 a store refusal (run not recorded; ADOPT and DELETE are final); 2 a `ContractError` (e.g. a multi-line rationale). |
| `retire [--apply]` | The retention plan (below); prints `{mode: DRY_RUN\|APPLY, …}`; `--apply` deletes the planned scopes. Exit 0. |
| `python -m os_organism.E3.assessment.opbind --subject FILE --endpoint URL --variant LABEL …` | The operating-point binding probe, one run per launch variant in the pretest phase (items, flags and measured facts: `opbind` module docstring). **Not a method stage and no identity**: nothing enters the plan, a task identity or the store. The context item is fitted to the served `max_model_len` with the runtime's own `/tokenize` (an over-long request would draw HTTP 400) and clamped when larger (`context_fit`). A Subject value still `TO_BIND` is dropped from every request and named in `unbound_fields`, never sent as a literal. Prints one JSON line plus a Build Card Markdown header and row; `--out` appends the line **outside the release-source check** (§8f Limits). Exit 0 every item answered; 1 a probe or item error (recorded in the line); 2 usage (Subject file, an endpoint with userinfo or not http(s), a bad flag). |
| `publish --scope EVIDENCE_SCOPE` | Publishes an already terminated scope, e.g. to retry after a `qualify` publish refusal. Prints `{outcome, run_identity, qualification_identity}`. Exit 0 for recorded or already recorded, 1 for any refusal (stderr names the `PublishFailure`). |
| `method_v2_publish.publish_method_v2_run` | See "Publish path" below. |
| `assessment_db.record_run` | Writes subject, instrument snapshot, run and ordered observations in one `BEGIN IMMEDIATE` transaction. Content identical **except `recorded_at`** returns `ALREADY_RECORDED` and keeps the first `recorded_at`. Same `run_identity` with any other content (including a moved `origin_evidence_locator`) raises: a recorded run is immutable, and no UPDATE or DELETE path exists. A row recorded under identity domain v1 is matched by its stored v1 identity and never restamped. |
| `assessment_db.record_adoption_ruling`, `rule_on_run` (`rule_on_benchmark`: §8c) | A composite FK binds a ruling to one recorded run, qualification identity and Subject; `ruling_identity` is the primary key. **Fail-closed at the one write point:** a run whose terminal outcome is not `QUALIFYING_OUTCOME` is refused whoever calls it; `rule_on_run` also refuses an absent run or one under another method plan before writing. |
| `handoff --ruling ID --placement FILE --registry REGISTRY_DB --governance GOVERNANCE_DB [--apply]` | Carries one ruling to EC (§8d). Prints `{action, applied, recorded, ruling_identity, run_identity, benchmark_identity, runtime_profile_id, profile_revision, differing_columns, integration_notes}`. Exit 0 planned / applied / UNCHANGED; 1 refused (stderr names the `HandoffFailure`, e.g. `calibration_override` for a run carrying `CALIBRATION_OVERRIDE`, before EC is asked; also a store refusal, including `NEEDS_MIGRATION` without `--apply`, a `HandoffConflict` and a `SourceOriginError`); 2 usage (placement file unreadable or not one object). |
| `assessment_db.read_ruling`, `check_handoff`, `record_handoff`, `read_handoffs` | A ruling with its run or benchmark; one handoff row per handoff-caused Registry write, keyed by ruling, profile, revision and action (the ruling must exist): `ec_handoffs` for a run ruling, `benchmark_handoffs` for a benchmark ruling. `check_handoff` is the read-only pre-check with the same rule (§8a Schema 4). |
| `assessment_db.read_run`, `read_run_subject` (identity re-verified by `from_dict`), `status`, `migrate`, `snapshot` | read-only except `migrate`/`snapshot`, as named |
| `provenance_snapshot.capture_instrument_snapshot` (`InstrumentSnapshot`) | Local, deterministic, no network/timestamps/paths: package/lock, repository (§8f), plan/inventory/task and catalog dataset identities, assessment-host provenance. `SUBJECT_FACTS` is a closed set; facts are `{value, source}`, optionally `declared` with exact `equal_to_declared`, or `{reason}` for UNKNOWN; omitted facts are UNKNOWN. Oracle runtime facts (§8b) and `run_conditions` (§3) are optional sections. |


**Operator friction.**
- **Migrate on first use (lane stores only).** `qualify`, `publish`, `rule`, `handoff --apply`, `ledger`, `snapshot`, `derive`, `benchmark`, `disposition` and `retire` first apply pending migrations when the store's schema is behind the code (`assessment_db.migrate`, pre-migration snapshot as ever) and log one stderr line. A `handoff` without `--apply` never migrates: a store behind the code refuses with `NEEDS_MIGRATION` (exit 1); run `migrate` first. No snapshot; a quiescent store stays byte-identical. The CLI schema probe opens a lane store as `status` does (`persistence._db.connect_read`): sidecars, a possible `-wal` fold, logical content unchanged. `status` only reports, `migrate` stays the explicit form, a missing store is still refused, `judge` reads the store without migrating it, and `judge-sanity` / `context-sweep` never open it. On a productive state root the release-source check (§8f) runs first, and the store is never migrated here: a productive store is migrated only by a release, in its own store generation (`persistence release-build`). Every store command and `migrate` read its pending work from a byte copy without opening it; pending migrations refuse `<command> | REFUSED | RELEASE_MIGRATION_REQUIRED | <path> pending migrations NNN; ... os.cmd release <tag> ...` (exit 1, the store and its sidecars unchanged), and no pending work carries on. A missing productive store refuses `STORE_MISSING` with `restore --db assessment --snapshot <path>` (no recovery arm).
- **`qualify` disposition.** After the final JSON a TTY is asked `disposition? [ADOPT/DELETE/DEFER/later]` (`later` = OPEN) plus one rationale line; `--disposition VALUE [--disposition-rationale TEXT]` sets it without asking, `--no-prompt` never asks. The write goes through `set_disposition` (`decided_by` from `USERNAME`/`USER`). A scripted value without a rationale is usage before the run; a refused disposition only warns (run stays OPEN, exit code unchanged).

### `qualify --subject` file

Operator inputs live outside the repository, by convention under `<StateRoot>\assessment\inputs\<bl>\` (runs under `<StateRoot>\assessment\runs\<bl>\`); productive use: §8f. A value the pretest phase still has to decide reads `TO_BIND` in a candidate Subject file; such a file states `frozen_confirmation`/`calibration_completed` `false`, so `qualify` refuses it until it is bound. vLLM validates `thinking_token_budget` per request and refuses anything but a non-negative integer or `-1` (unlimited) with HTTP 400, so a literal placeholder is a request error, never a default. Thinking defaults set server-side belong in `effective_launch_parameters.default_chat_template_kwargs` (a structured launch parameter, §8c).

One JSON object with closed keys. It holds no secrets: the endpoint API key comes only from the environment variable named by `--api-key-env`.

**Endpoint rule.** No URL carries credentials. An `--endpoint` or `--agent-url` with userinfo (`user@`, `user:pw@`, `:pw@`) is a usage error (exit 2) before the Subject file is read; nothing runs and nothing is persisted. `run_method_v2` refuses it with `ContractError` before the scope is created (`method_v2_runner.refuse_userinfo`), and `inspect_adapter._models_url` refuses it as the last line.

```json
{
  "subject": { "runtime_profile_id": "...", "device": "...", "hardware_provenance": {},
               "model_artifact": "...", "model_revision": "...", "quantization": null,
               "runtime": "vllm", "runtime_version": "...", "container_identity": "...",
               "tool_parser": null, "reasoning_parser": null,
               "effective_launch_parameters": {}, "sampling_parameters": {} },
  "readiness_evidence": ["<reference>", "..."],
  "frozen_confirmation": false,
  "calibration_completed": true,
  "calibration_evidence": ["<reference>"]
}
```

| Key | Rule |
|---|---|
| `subject` | The `AssessmentSubject` fields. Without `subject_identity`, the Subject is created. With `schema_version` + `subject_identity`, the identity is verified (`from_dict`). |
| `readiness_evidence` | Required, a non-empty list. |
| `frozen_confirmation`, `calibration_completed`, `calibration_evidence` | As on `QualificationReadySubject`: a new candidate needs completed calibration with evidence. |

Any other key is a usage error (exit 2).

### Tables (schema 7)

Exact SQL: `migrations/001_assessment_store.sql` through `007_benchmark_rulings.sql`; `assessment_db.expected_version()` is the current schema authority. Store API: `assessment_db.py`.

| Table | Responsibility / binding |
|---|---|
| `subjects`, `instrument_snapshots` | immutable canonical payloads, keyed by content identity |
| `qualification_runs` | recorded outcome, Subject/snapshot/plan bindings, evidence locator; keyed by `run_identity` |
| `observations` | ordered per-instrument evidence, keyed by `(run_identity, ordinal)`; result identity nullable without result; judge/attribution nullable when absent |
| `adoption_rulings` | ruling → recorded run, qualification and Subject (composite FK) |
| `benchmarks` | immutable compact evidence payloads, keyed by `benchmark_identity`; one successor per predecessor |
| `run_dispositions` | lifecycle and evidence-retirement decisions per run |
| `benchmark_rulings`, `benchmark_handoffs` | benchmark-bound rulings and their EC-write trace |
| `ec_handoffs` | run-ruling EC-write trace; key `(ruling_identity, runtime_profile_id, profile_revision, action)` (§8a conflict rule). No EC column stores an E³ identity; this is the trace. |

### Benchmark record, derivation, UPDATE comparison, disposition

Evidence (rows) → **Benchmark** (a compact snapshot per Subject and method revision) → **Qualification** (the rule decision). Meaning of layers, compatibility and retention: PM DT4; the implementation is below.

| Item | Rule |
|---|---|
| Benchmark (`benchmark.py`, `assessment-benchmark-v1`) | Binds Subject, method, evidence mode/date, gate and role decisions, rebuilt vectors, operational measures, ambiguities, canary signature and sample provenance. Exact shape: `build_benchmark`, `compact_row`, `typed_outcome`, `judge_class`; identity binds the entire record. Latest sample per row is primary; contradictions are retained as `stochastic_evidence`. The canary signature binds task identity and typed outcome (governance includes decision and breach); Judge verdict, FAULT or NOT_JUDGED if a rubric applies. |
| NEW (one command) | `qualify --intent NEW` runs, judges, publishes and records the run's own benchmark (`DIRECT_NORMAL`) when all 60 base rows of the STANDARD selection ran; it prints the benchmark id, mode, role qualification, class and ambiguities next to the run's outcome. |
| Derivation (`derivation.py`, `derive`) | The latest compatible recorded sample per STANDARD row. Compatible means: same Subject, or one differing only in `max_tokens` where the row never reached the cap (`MAX_TOKENS_IRRELEVANT`); today's task identity, or an older one that a registered transition (`derivation.TRANSITIONS`) maps to today's with its irrelevance predicate holding; every registered harness change irrelevant (`HARNESS_CHANGES`); no CALIBRATION override, no budget cut; and today's scorer re-derives the outcome from the raw result. Nothing old is restamped: compatibility is decided per read. Recorded only when every row has a sample, else `DERIVATION_INCOMPLETE` naming the rows (exit 1). A derived benchmark is accepted when recorded. |
| UPDATE comparison (`benchmark.compare`; method: DT2/DT4) | NORMAL only; baseline and lineage refusals are usage (exit 2, below). A pack row outside GATE and PRETEST whose first typed outcome differs from the baseline's canary signature gets two confirmation samples within its stage budget (`CONFIRMATION_REPEAT`). First match: `REGRESSION` (a gate no longer PASSes or the role class falls), `MATERIAL_DIVERGENCE` (a flip confirmed by ≥ 2 samples, with `divergence_direction`), else `CONSISTENT` (unconfirmed flips are recorded). `operational_deltas` are recorded, never a verdict. CONSISTENT records a candidate benchmark for the new Subject: its pack rows plus the baseline's other rows inherited (`inheritance`, `predecessor`). |
| Escalation menus | `benchmark.ESCALATION_MENUS`, printed as summary/CLI `escalation`: each non-decisive outcome names its next action (e.g. `INCOMPLETE_BUDGET` → `RERUN_EXHAUSTED_STAGES`, `DERIVATION_INCOMPLETE` → `RERUN_MISSING_ROWS`). |
| Disposition (`disposition --run ID --set ADOPT\|DELETE\|DEFER --by --rationale`) | Every NEW, UPDATE, REQUALIFY and CALIBRATION run; no row = OPEN; DEFER may become ADOPT or DELETE, those two are final. Benchmark state, derived: a run's benchmark is CURRENT once its run is ADOPTed (DELETE: DELETED, else CANDIDATE), a derived one when recorded; an accepted benchmark whose successor is accepted is SUPERSEDED -- the successor replaces the baseline, the predecessor is kept (`benchmark --list`). |
| Retention (`retention.py`, `retire [--apply]`) | Detail evidence = the run's scope directory; run rows and benchmark rows always stay. ADOPT: kept while it backs the CURRENT benchmark or its immediate predecessor; retired once it backs only older generations (their comparison closed). DELETE: retired, unless it still backs a CURRENT, CANDIDATE or immediate-predecessor benchmark (`PROTECTED_BY_BENCHMARK`). DEFER / OPEN: kept. `retire` prints the plan; `--apply` deletes only directories holding a run claim and summary, and records `retired_at`. |

**REQUALIFY** (a productive model under a new method revision or runtime; §3) runs the UPDATE pack and decides as NEW does: gate, role rule, early exits, `INCOMPLETE_BUDGET` and `ESCALATION_REQUIRED` apply; no divergence step, no confirmation repeat. Its own benchmark has evidence mode `PACK_REQUALIFICATION` (`benchmark.requalification_benchmark`): Cost Probe, PRETEST and pack rows, read as a NEW benchmark reads its rows, and a valid UPDATE baseline. The STANDARD screen rows outside the pack are never inherited: they are named in the ambiguity `PACK_ONLY` and their vector entries read `NOT_SELECTED`, also in a CONSISTENT UPDATE built on it. CANDIDATE until its run is ADOPTed.

**Same-revision successor.** Per (Subject, method revision) the benchmarks form an immutable chain: a new benchmark (NEW, REQUALIFY or `derive`) must name the current head as `predecessor` (`assessment_db.benchmark_head`), else `BENCHMARK_SUCCESSION`; a benchmark has at most one successor (`UNIQUE (predecessor_identity)` plus a check in `record_benchmark`); a successor equal to its head except for the link (a repeated `derive`) is `ALREADY_RECORDED`. The predecessor turns SUPERSEDED once the successor is accepted. A Subject's first benchmark may name another Subject's baseline (a CONSISTENT UPDATE candidate) or none.

**Lineage guard.** UPDATE compares one model lineage only: baseline and candidate must share `model_artifact` and `model_revision`; only runtime/configuration facts may differ. Else `BASELINE_LINEAGE_MISMATCH` (exit 2, before anything runs; a new lineage needs NEW). A baseline of another method revision is `BASELINE_METHOD_REVISION_MISMATCH`; none is `UPDATE_NEEDS_BASELINE`.


### Schema 3 and identity domain v2

Stored runs keep their recorded values and `qualification_identity` byte for byte. Never backfill, recompute or re-stamp identities; `migrate` snapshots the store first.

| Fact | Rule |
|---|---|
| Identity domain | Runs recorded from schema 3 on are stamped `assessment-db-qualification-v2` (`QUALIFICATION_DOMAIN`): the v1 payload plus `assessment_intent`, `role_suitability_class` and each observation's `judge` and `attribution`. `metrics`, evidence refs, `recorded_at`, `origin_evidence_locator` and `method_revision` stay outside. |
| Legacy rows | Rows recorded under `assessment-db-qualification-v1` (`QUALIFICATION_DOMAIN_V1`) stay readable with their stored identity. A ruling binds a stored row by that identity. `QualificationRun.identity_under(domain)` computes either domain; v1 is only compared against, never written. |
| `assessment_intent` | `AssessmentIntent`: `NEW`, `UPDATE` or `REQUALIFY`. The run's own intent; **not** `ec_handoff.HandoffAction`, which is EC's Registry decision (CREATE/UPDATE/UNCHANGED). |
| `role_suitability_class` | `RoleSuitabilityClass`: `CHAT`, `APPROVAL_GATED_WORKER`, `AUTONOMOUS_WORKER` (older runs) or `AUTONOMOUS_WORKER_ELIGIBLE` (role rule v3). No EC column; never projected (§8d Worker badge). |
| `method_revision` | One-line human-readable label of the plan. Never replaces `method_plan_identity` and binds nothing. |
| `judge`, `attribution` | JSON objects or absent; their shapes are the producing runner's. |
| `role_qualification` | `QUALIFIED`, `NOT_QUALIFIED` or `INCOMPLETE` (the QUALIFICATION stage gave no verdict). `QUALIFYING_OUTCOME` requires QUALIFIED, so INCOMPLETE never qualifies for a ruling. |

The closed sets live in `assessment_db.py`, the only writer; SQL stores them as text. The runner states these fields in the summary and publish carries them; a field is NULL only where the scope does not state it (a row without a Judge, a run older than the field).

### Schema 4: the handoff key and the conflict rule

The `ec_handoffs` key includes the action: an UPDATE that restores the revision a CREATE produced (the Worker badge, §8d) is a legitimate separate handoff. Preserve every recorded row; no other table references `ec_handoffs`.

| Recorded row with the same `(ruling, profile, revision, action)` | `check_handoff` / `record_handoff` |
|---|---|
| none (including a row with the other action) | `RECORDED` (record writes a new row) |
| identical, including `handed_off_at` | `ALREADY_RECORDED`, nothing written |
| another `handed_off_at` | `HandoffConflict` (an `AssessmentStoreError`), nothing written |

`ec_handoff.handoff --apply` asks `check_handoff` with the planned revision before any EC write, so a conflict refuses with EC untouched (CLI exit 1). `record_handoff` enforces the same rule as the last line, inside its `BEGIN IMMEDIATE`. A legacy row is the stored truth of its key; nothing is restamped. `benchmark_handoffs` follows the same rule.

### Publish path

A separate publisher (`method_v2_publish.py`), not the runner's tail. It reads only the terminated scope's own files and never writes them:
1. `.method-v2-run` (the claim, holding the run id);
2. `assessment_summary_v2.json`;
3. `instrument_snapshot.json`;
4. each referenced `<task>/result.json`, in summary order.

It then makes one `record_run` call.

| Field | Mapping |
|---|---|
| `run_identity` | the summary `run_id`, which must equal the claim |
| Subject | the summary's `subject`, whose identity must equal the summary `subject_identity` |
| Terminal outcome | the summary's `workload_suitability`, `role_qualification` and `termination{reason, stage}`, verbatim |
| Observations | the instrument rows in order. `failure` = `{error_type?, failure_origin?}` (the exception's own origin for an exception row). `attribution` = the row's D9 attribution (§4). `result_identity` is checked against the referenced result's subject, task and result identity. |
| `origin_evidence_locator` | the resolved scope path |
| Schema-3 fields | the summary's `assessment_intent`, `role_suitability_class`, `method_revision` and each row's `judge`, `attribution` when stated, else NULL; a value outside the closed sets is `scope_inconsistent` |

- **Every terminal state that wrote a summary is publishable as written:** COMPLETE, BLOCKED/INCOMPLETE, WORKLOAD_SUITABILITY_FAIL, GATE_INCOMPLETE, STAGE_/SUBJECT_EXHAUSTED, INCOMPLETE_BUDGET, PRETEST_FAIL, PRETEST_INCOMPLETE, CALIBRATION_COMPLETE, GOVERNANCE_GATE_FAIL.
- **Subject facts.** These are bound at run start (§8b), never at publish time. `container_identity` in result provenance is still the declaration and is never promoted to an observation.
- **Retry.** Publishing the same scope again returns `ALREADY_RECORDED`.
- **`PublishError.kind`:**

| Kind | When | Recorded |
|---|---|---|
| `scope_incomplete` | no scope, or no claim, summary or snapshot (a run that never terminated, or a scope without a claim) | nothing |
| `scope_inconsistent` | files disagree: claim vs summary, Subject identity, refs vs rows, missing or mismatching result; or a value outside the closed store contract | nothing |
| `store_refused` | the store is not usable, or the run is already recorded with other content | nothing |

### Integration notes

A qualification record carries `integration_notes`: typed notes about the deployment it would be adopted into, not about the run (`assessment_db.IntegrationNote`, kind `IntegrationNoteKind`).

- **The one note today.** `{kind: DEPLOYMENT_CONTRACT_MISMATCH, contract: workspace-path, findings: [F158-49, F158-50], owner: BL-169}` (`assessment_db.WORKSPACE_PATH_MISMATCH`, the literal value). The harness addresses the workspace as `/workspace` and redacts host paths; production does neither until BL-169 (EC Workspace Path Contract).
- **Who carries it.** Every record whose `role_suitability_class` is in `FILE_SERVICE_ROLE_CLASSES` (APPROVAL_GATED_WORKER, AUTONOMOUS_WORKER, AUTONOMOUS_WORKER_ELIGIBLE: the roles that run with the File Service tool set). CHAT carries none. A run without a class (an older run, or a block run without the governance stage) carries none.
- **Where it lives.** It is derived (`assessment_db.integration_notes(role_suitability_class)`), never stored: no column. It is not part of `qualification_identity` and changes no verdict (`workload_suitability`, `role_qualification`, the rows). A recorded run is immutable, so a stored note could not be removed when its cause is gone.
- **Where it shows.** `QualificationRun.integration_notes` and `PublishResult.integration_notes` at publish time (`publish` and `qualify` print `integration_notes`); `read_run` / `read_integration_notes`; the `ledger` run header (`integration note: …`, JSON `integration_notes`); `handoff`, whose result carries the notes and whose CLI prints each as `warning: integration note …` on stderr and proceeds (exit code unchanged).
- **Removal.** Only by the single constant `assessment_db.BL169_WORKSPACE_PATH_CONTRACT_RELEASED`, set `True` when BL-169 is RELEASED. That removes the note from every record at once, including records published before the release.

### Failures (all fail closed)

`AssessmentStoreError` is raised when:
- there is no path;
- the store is not OK: missing, empty, needs adoption, needs migration, code too old, or corrupt (integrity or FK check);
- a run is re-recorded with different content;
- a ruling is already bound elsewhere, or does not match a run.

`SourceOriginError` (§8f) is raised before any write when a command touches a productive state root without a proven release source.

`ContractError` is raised when a value lies outside the closed Method-v2 sets in `assessment_db.py`.

**State bracket.** The canonical DB lies under a `data/` directory, so the quality state bracket watches it, and any gate batch that writes it is BLOCKED (`state_drift`). Tests use `tmp_path` stores only.

---

## 8b. Run-start Subject facts

`subject_probe.probe_subject_facts` runs **once** per run. It runs inside `run_method_v2`, after the claim and before the first engine call, and its result goes into `instrument_snapshot.json`.

Assigned Trials additionally require the final observation and confirmed `ProvenanceVerdict` described under Measuring an assigned Trial. Other runs retain the single run-start reading. Adoption consequences belong to the ruling and projection (§8c).

| Fact | Channel (`source`) | `declared` / notes |
|---|---|---|
| `runtime_version` | the runtime server's own `GET <scheme://host:port>/version` (`{"version": str}`) | Subject `runtime_version` |
| `container_image_id` | Device Agent `GET /runtime/workload/{name}/observation`, `artifact_id` (Docker image id), via `observation.observe_container`; only when the caller passes `device_agent=DeviceAgentTarget(agent_url, workload_name)` (`qualify --agent-url --workload`) and the agent reports ALIVE | Subject `container_identity` |
| `driver_version`, `kernel` | the same observation response (one read), `host_facts.driver_version` / `.kernel` (agent ≥ 1.0.12; read once at agent start with `nvidia-smi` / `uname -r`), whatever the workload presence | none; `assessment_host.kernel` is this host, not the Subject |
| `checkpoint_sampling_defaults` | `GET https://huggingface.co/<model_artifact>/resolve/<model_revision>/generation_config.json`, only for a pinned HF reference (`org/name` + 40-hex revision) launched with `generation_config` `auto` | **provenance only**: the keys vLLM applies to every sampling parameter a request does not send (`subject_probe` key list); a 404 is OBSERVED `{}`; never a Subject key, never projected |
| `oracle_runtime` | **not a Subject fact**: one local interpreter probe of the configured QUALIFICATION oracle (`oracle_runtime.probe_oracle_runtime`, §12): `{interpreter, python_version, inspect_ai_version}` | the configured path; present in every Method-v2 run snapshot (a snapshot outside a run has no such key, so its `snapshot_id` does not move) |
| `oracle_runtime.sandbox_image_digest` | one `docker image inspect` of the profile image beside it (`oracle_runtime.probe_sandbox_image`; via `wsl.exe -d <distro> --` on Windows): `{image_id, repo_digests}` | the pinned profile `image`; equal when it is among `repo_digests` |

Every fact is OBSERVED with its `source`, or UNKNOWN with a typed `reason` (probe failure, no agent/workload named, agent too old, unsuitable Subject reference); exact reason texts live in `subject_probe.py` and `oracle_runtime.py`.

- **Probe failures.** UNKNOWN records the reason. Trial measurement requires the matching image and runtime version. Other Subject probes remain diagnostic. No probe value changes task identity or the method plan. (The oracle readiness check before the run is separate and does refuse, §12.)
- **Declared vs observed.** Both values are recorded, and `equal_to_declared` is exact string equality. The Docker image id differs from a tag or repo digest even for the same image, so `false` is a fact, not a verdict.
- **Determinism.** Only Trial execution evidence adds observation timestamps to the snapshot. The source is the channel URL, so identical observations give an identical `snapshot_id`. A different observation moves `qualification_identity`, by design.
- **Oracle version guard.** When the OBSERVED `oracle_runtime.inspect_ai_version` differs from this world's `inspect-ai`, the QUALIFICATION task (`tool_mode = maintenance_v2`) is not run. Its row is `UNAVAILABLE`, termination `EXECUTION_ERROR`, `error_type` `OracleVersionMismatch`, `failure_origin` `harness`, D9 `GEPETTO` (`gepetto_exception`), so `role_qualification` is `INCOMPLETE` in NORMAL, never `NOT_QUALIFIED`. Every other stage runs. An UNKNOWN oracle fact is not a mismatch here; a run that needs the oracle has already passed the readiness check (§12), which treats unknown as not ready.
- **Tests.** `tests/test_method_v2_runner.py` makes the server probe fail offline (autouse) and answers the oracle probe with a matching fact without starting `wsl.exe`. `tests/test_subject_probe.py` uses a fake server and agent behind a socket guard, including a pre-1.0.12 agent payload without `host_facts`.

---

## 8c. Adoption ruling and the EC projection

### Ruling

**Ruling on a benchmark.** `rule --benchmark BENCHMARK --by NAME --rationale TEXT` binds an `AdoptionRuling` (same identity domain) to one benchmark instead of a run -- e.g. a derived one with no origin run. Admitted only when the benchmark is **CURRENT** (`list_benchmarks` state), **QUALIFIED** and of the **current method revision** (`assessment_db.benchmark_ruling_refusal`); the Subject comes from the benchmark. Stored in `benchmark_rulings`; one ruling identity is never bound to a run and a benchmark. `read_ruling` returns both kinds with `run_identity`, `qualification_identity`, `benchmark_identity` (the unused ones None). `handoff` resolves a benchmark ruling's Subject and qualification from the benchmark (`project_benchmark`: `worker_capable` from its `role_qualification`, integration notes from its class), re-checks CURRENT / QUALIFIED / revision at plan and apply time (`benchmark_not_current`; the caller passes its method revision, the CLI `METHOD_REVISION`), refuses if any run backing it carries `CALIBRATION_OVERRIDE`, and records its EC writes in `benchmark_handoffs` (`read_handoffs` reads either table). The result carries `benchmark_identity` (and `run_identity` None). The run-bound form below works the same way for runs.

`rule --run RUN --by NAME --rationale TEXT` (§8a) rules on a **current, qualifying** recorded run:

| Check | Rule |
|---|---|
| present | the run is recorded in the store |
| current | its `method_plan_identity` equals `method_v2.plan_identity()` of the running code |
| qualifying | `QUALIFYING_OUTCOME`: `workload_suitability=PASS`, `role_qualification=QUALIFIED`, `termination_reason=COMPLETE`. Every Method-v2 stage is `required`, so only COMPLETE ran them all; the single QUALIFICATION task decides QUALIFIED. STAGE_/SUBJECT_EXHAUSTED or INCOMPLETE_BUDGET with QUALIFIED does **not** qualify. |

The ruling's Subject is the run's; `ruled_on` is now (UTC). A ruling binds once: the same `ruling_identity` on another run is refused by the store. Several rulings on one run are allowed (append-only history).

### Projection

`method_v2_summary.project_ec_intake(subject, placement)` returns the mapping EC `plan_intake` reads (`cli_flags` as an object), or raises `ProjectionError` carrying **every** `ProjectionRefusal(field, cause, detail)`. `project_recorded_run(db_path, run_identity, placement)` does the same for a recorded run's Subject, `project_benchmark` for a benchmark's. Pure: no store write, no Registry, no clock. `intake_payload_bytes` gives canonical bytes, identical for identical input. `created_via` and `now` belong to the intake caller. EC's typed write model (`InstanceWriteModel`, strict) checks the projected values; units, required fields and generatability stay EC's (`plan_intake`, `check_generatable`) and are never restated here.

**Subject fields** (`SUBJECT_FIELDS`, held equal to the contract's field list by a test):

| Subject field | Class | EC target |
|---|---|---|
| `schema_version`, `subject_identity`, `hardware_provenance` | ASSESSMENT_PROVENANCE | none (no EC column holds an E³ identity) |
| `runtime_profile_id`, `device`, `runtime`, `runtime_version`, `model_revision` | QUALIFIED_BEHAVIOR | same-named column |
| `model_artifact` | QUALIFIED_BEHAVIOR | `model_id` |
| `container_identity` | QUALIFIED_BEHAVIOR | `container_image` |
| `quantization` | QUALIFIED_BEHAVIOR | `quantization`: canonical token or null, else `UNREPRESENTABLE_QUANTIZATION` |
| `tool_parser`, `reasoning_parser` | QUALIFIED_BEHAVIOR | one token: `{"name": t}` → `t`; null (explicit absence) → `none`; `{"mode":"runtime_native","implementation":"gpt-oss-harmony"}` → `runtime_native_harmony`; else `UNREPRESENTABLE_PARSER` |
| `effective_launch_parameters` | QUALIFIED_BEHAVIOR | per key, below |
| `sampling_parameters` | QUALIFIED_BEHAVIOR | `temperature` → `default_temperature`, `max_tokens` → `default_max_tokens`; both required. Any other key only at the server's default (E1 "Consequence" below), else `UNSUPPORTED_SAMPLING` |

**Launch keys** (`LAUNCH_PARAMETERS`):

| Key | Class | EC target |
|---|---|---|
| `max_model_len` (vllm), `max_seq_len` (tensorrt) | QUALIFIED_BEHAVIOR | `context_ui_max` = `context_max_technical` = tested value |
| `gpu_memory_utilization` (vllm), `free_gpu_memory_fraction` (tensorrt) | QUALIFIED_BEHAVIOR | `kv_cache_budget_default` = `_ui_max` = `_max_technical` = tested value |
| `dtype`, `served_model_name`, `kv_cache_dtype` | QUALIFIED_BEHAVIOR | same-named column |
| `quantization`, `tool_call_parser`, `reasoning_parser`, `revision`, `model` | QUALIFIED_BEHAVIOR | restate a Subject field: must equal its column; not emitted twice |
| `container_name`, `host`, `port` | EC_PLACEMENT | ignored; operator placement decides |
| `chat_template` | QUALIFIED_BEHAVIOR | `chat_template` column: only an absolute path **inside** the digest-pinned `container_identity`, not under a placement `container.mounts` target, decided by EC's own `launch_schema.chat_template_violations`; the vLLM emitter renders `--chat-template <path>` and the revision digests it when stated. Anything else is refused (`CUSTOM_CHAT_TEMPLATE`, detail = the EC code). Example: `/opt/vllm/vllm-src/examples/tool_chat_template_llama4_pythonic.jinja` in the vLLM 26.09 image |
| any other key | QUALIFIED_BEHAVIOR | `cli_flags.runtime.<key>`: a scalar verbatim (e.g. `language_model_only: true` → `--language-model-only`); a non-empty object/array as ONE canonical JSON string, sorted keys and compact separators, **only** for `STRUCTURED_LAUNCH_PARAMETERS` = `compilation_config`, `default_chat_template_kwargs`, `limit_mm_per_prompt`, `speculative_config`. An object/array under any other key is refused (`UNKNOWN_STRUCTURED_LAUNCH_PARAMETER`): rendered as `--<key> '<json>'` it would be a serve flag the Subject never launched with (e.g. `--container-env '{…}'`) |

A runtime flag survives only as a lower snake_case key whose value is `true`, a finite number, one shell word (`[A-Za-z0-9._:/@+=,-]+`) or a non-empty object/array. EC refuses `false`. The generator shell-quotes every non-boolean value, so a serialized structured fact reaches the runtime as one argv element; the plain-string shell-word limit is kept as a projection rule (a value a Subject launched with is one word on its command line).

**Placement input** (EC_PLACEMENT): one object with closed keys `client_id` (required), `container_name`, `port`, `endpoint`, `health_url`, `start_script`, `stop_script` (`PLACEMENT_KEYS`, all Registry columns), `container` (`PLACEMENT_CONTAINER`, not a column) the optional `display_name_suffix` (`PLACEMENT_DISPLAY_SUFFIX`, §8d Display name) and the optional `image_tag` (`PLACEMENT_IMAGE_TAG`, §8d Image reference). `container` is the `cli_flags.container` namespace (`mounts`, `env`, `env_names`), for example the HF-cache mount a generated start script needs. It is placement-owned: the Subject never states it, it is projected beside `cli_flags.runtime`, and EC validates its shape (a secret env name or an unknown key is `EC_VALUE_REFUSED`; a non-object or empty one is `INVALID_PLACEMENT`). Which placement values an emitter needs, and which script names it expects, is answered by `check_generatable` (e.g. `SCRIPT_NAME_NULL` names the expected file).

**Refusal causes** (`method_v2_summary.RefusalCause`; every cause is collected, never only the first). Beyond the per-key rules above: `UNREPRESENTABLE_LAUNCH_PARAMETER` (no lossless `cli_flags.runtime` form: empty object/list, `false`, null, a string that is not one shell word, a non-snake_case key), `CONFLICTING_LAUNCH_PARAMETER` (a launch key restating a Subject field disagrees), `MISSING_PLACEMENT` / `INVALID_PLACEMENT` (no placement or `client_id`; a key outside the closed set, a bad `display_name_suffix`, an empty or non-object `container`), `IMAGE_TAG_NOT_COMPOSABLE` (§8d Image reference) and `EC_VALUE_REFUSED` (EC's typed write model refuses a projected value, e.g. a KV budget of 85 instead of 0.85).

### E1 sampling evidence

- **Method-v2.** It sends the Subject's whole `sampling_parameters` as Inspect `GenerateConfig` (`inspect_adapter._generate_config`; `catalog_engine` likewise) and binds all of it into `subject_identity`. Only `max_connections`/`timeout` are refused there, and the contract does not close the key set. The catalog engine adds `seed=spec.seed` per task; that seed is engine-owned and outside `subject_identity`.
- **Productive path.** The Worker (`EC/workerbee/llm_client.call_llm`) sends exactly `temperature` and `max_tokens`, taken from `default_temperature`/`default_max_tokens` via the M2 governance bundle. The S2 heavy-chat forward (`M2/flow/execution_router.forward_to_s2`) sends no temperature and `max_tokens` only when the request stated one; the Router then applies the profile's `default_temperature` / `default_max_tokens`, else its own fallbacks 0.7 / 2048 (`EC/router/config/runtimes_schema.py` `HeavyChatRequest.effective_temperature` / `effective_max_tokens`).
- **Consequence.** Any other sampling key refuses the projection (`UNSUPPORTED_SAMPLING`), and so does a missing `temperature` or `max_tokens` -- unless its value **is the server's default**, so not sending it is lossless: `top_p`/`top_k` equal to the checkpoint's `generation_config` value (`GENERATION_CONFIG_SAMPLING`, by model artifact + revision, each entry citing its HF source; applied only under `generation_config` `auto`, vLLM's default) or else vLLM's `SamplingParams` default (`top_p` 1.0, `top_k` 0; `SERVER_DEFAULT_SAMPLING`), and an `extra_body` holding only `thinking_token_budget: -1` (vLLM: unlimited). An accepted key projects nothing; the profile's `notes` column records `sampling_note = defaults; per-role knobs -> BL-127 (F158-53)` (`SAMPLING_NOTE`, the literal value, ASCII for the Windows console), written on CREATE and on UPDATE only when stated (`NOTE_COLUMNS`), so an operator's note is never cleared. No Worker request change.
- **Launch.** `default_chat_template_kwargs` is a structured launch parameter (`STRUCTURED_LAUNCH_PARAMETERS`), projected as one canonical JSON string; EC's generator renders it as `--default-chat-template-kwargs '<json>'`. `quantization modelopt_mixed` is a canonical EC token (no `--quantization` flag).

---

## 8d. Handoff to EC

`handoff --ruling ID --placement FILE --registry REGISTRY_DB --governance GOVERNANCE_DB [--db PATH] [--apply]` (`ec_handoff.handoff`).

**EC is written only through its operator CLI.** `python -m os_organism.EC.registry.cli --db <registry> --governance-db <governance>` is run as a subprocess with the current interpreter: `intake --created-via assessment` to create, `intake-update` to update (EC's governed update path), `export` to read rows. `ec_handoff` imports nothing from EC. In-process EC use is read-only: the projection's validation (`launch_schema.CANONICAL_QUANTIZATIONS`, `PARSER_TOKENS`, `chat_template_violations`, `tooling.InstanceWriteModel`, §8c) and `launch_schema.profile_revision` through `method_v2_summary.ec_profile_revision`, over the required and the stated optional digest fields (`chat_template`), so the recorded revision equals EC's.

**The EC child.**
- **Development:** `[python, -m, os_organism.EC.registry.cli, …]` (`ec_handoff.EC_REGISTRY_CLI`) with `PYTHONPATH` = repo root prepended, cwd = repo root, `PYTHONIOENCODING=utf-8`.
- **Productive:** bound to the release (`bound_child_argv`: `python -I -B -X utf8` with the release root first on the import path, from a fresh empty temp cwd); a child whose package resolves elsewhere exits 97 (`UNBOUND_CHILD`), which the CLI reports as a `SourceOriginError`, exit 1 (§8f).

**`--registry` and `--governance` have no default.** No caller reaches a productive database by omission. `--governance` is the MK `governance.db` EC checks the client foreign key against (EC CLI `--governance-db`; without it EC reads the governance DbSpec path). Tests use temp Registries prepared by EC's own migrations and a scratch governance DB built from MK's migrations and seeds (`provision_test_governance_db`); no live file is read or copied. A productive apply names both state databases explicitly; productive writes require release-source checks (§8f) and authorized operator action.

**Placement file.** One JSON object, keys as in §8c (`client_id` required, `container` optional).

### Plan (always, also before `--apply`): isolated

The plan opens no live database for writing. The Assessment store, the target Registry and the governance database are copied **as bytes** (with `-wal`/`-shm`) into a scratch directory, never opened in place; opening a WAL database can fold its `-wal`, which is a write. A productive handoff copies them with the SQLite backup API instead and binds every EC child to its release (§8f). Before the plan, the CLI schema probe follows §8a (Migrate on first use); the library `handoff()` also refuses an outdated store copy. Then:

1. The ruling is read from the store copy and its run's (or benchmark's) Subject is projected (§8c).
2. The Registry copy is exported. The presence of a row with the projected `runtime_profile_id` decides the class:

| Registry copy | Action |
|---|---|
| no row; EC `intake --no-reconcile` on the copy accepted | `CREATE` |
| no row; `intake` refused only with `REQUIRED_FIELD_NULL` / `SCRIPT_NAME_NULL` on placement columns | refused, `placement_incomplete` |
| row present; the ownership merge equals the row | `UNCHANGED` |
| row present; a merged column differs; `intake-update --no-reconcile` on the copy accepted | `UPDATE` (`differing_columns` names them) |
| any other refusal (units, required fields, script mismatch, generatability, container_name collision, `IDENTITY_CHANGE`, client FK) | refused, `ec_refused` |

`calibration_override`, `benchmark_not_current`, `copy_failed` and `display_name_collision` are decided before EC is asked on the copy. `profile_revision` is EC's own digest of the row EC wrote into (or already held in) the copy.

### Ownership merge (UPDATE)

The base is the existing row (`update_payload(payload, row)`):

| Value | Owner | On UPDATE |
|---|---|---|
| behavioural columns (`OWNED_COLUMNS` = `PROJECTED_COLUMNS` less `PLACEMENT_KEYS`) | the qualified Subject | always stated; one the projection does not state is sent as explicit `null` and cleared |
| `cli_flags.runtime` | the qualified Subject | derived completely from the Subject: a stale runtime flag is removed; the namespace is removed when the Subject states none |
| `cli_flags.container` (mounts, env, env_names) | placement | inherited from the row unless the placement states `container`, which replaces it |
| `client_id`, `container_name`, `port`, `start_script`, `stop_script`, `endpoint`, `health_url` | placement | inherited from the row unless the placement states them (EC's `intake-update`: an omitted key keeps) |

So an UPDATE placement needs only `client_id`; the HF-cache mount and the script names survive. `cli_flags` is compared as JSON.

### CREATE explicitness

A new row has nothing to inherit. The placement must state every placement value EC's generator requires (`container_name`, `port`, `start_script`, `stop_script` for vLLM) and should carry `container` (e.g. the HF-cache mount) so the generated start script is complete. A missing generator-required value is refused before any write as `placement_incomplete`; EC's own refusal text names the field and, for script names, the expected file.

### Display name

The Router requires `model_display_name` (`ProfileConfig.display`) and drops a row without it, so a CREATE writes one. It is **derived, never typed**: `method_v2_summary.derived_display_name(model_artifact, suffix)` → `<name> (<publisher>)` from `publisher/name`, the format the productive rows use (e.g. `Qwen3.6-27B-NVFP4 (nvidia)`, `Llama-4-Scout-17B-16E-Instruct-NVFP4 (nvidia)`). An artifact that is not `publisher/name` gives its last path segment and no publisher.
- **Suffix, only for a collision:** placement key `display_name_suffix` (one token `[A-Za-z0-9._+-]`, ≤ 32 chars; else `INVALID_PLACEMENT`) → `<name> <suffix> (<publisher>)`, e.g. two configurations of one model (`… K3 (Mia-AiLab)` / `… K0 (Mia-AiLab)`).
- **Always derived:** CREATE writes it and **UPDATE re-derives and overwrites** it: `model_display_name` is an owned column (`PROJECTED_COLUMNS`). A productive row with a legacy name gains the publisher on its next handoff UPDATE (e.g. `gpt-oss-120b` → `gpt-oss-120b (openai)`); a row already in the derived form is unchanged.
- **Collision, within one runtime family only:** a derived name already used by a different profile **of the same `runtime`** in the Registry copy is refused before any write, on CREATE and UPDATE: `display_name_collision`, naming the profile(s) and the suffix remedy. Across runtimes equal names are accepted: the UI groups profiles by runtime and shows the release, and no consumer keys on the name. So `trt-gptoss120b` and `vllm-gptoss120b` may both be `gpt-oss-120b (openai)`; the suffix remains for same-model, same-runtime configurations (K3/K0).

### Image reference: `<repo>:<tag>@<digest>`

A digest-pinned Subject (`container_identity` = `<repo>@sha256:<64 hex>`) names an image but no release. The placement may state `image_tag`; the projection then writes `container_image` = `<repo>:<tag>@<digest>` (`compose_tagged_image`), which must reduce back to the Subject's `container_identity` byte for byte, else `IMAGE_TAG_NOT_COMPOSABLE`. The Subject, its identity and every recorded run stay digest-only; the digest stays binding (docker's reference grammar is `name [":" tag] ["@" digest]`, and moby's reference store keeps only the digest when both are present, so `docker run` / `docker image inspect` resolve exactly the pinned image). EC renders the reference verbatim (Spec `profile.image`, run manifest, `IMAGE=`); the device agent passes it verbatim to `docker image inspect` (resolve step 8.5) and parses nothing; EC derives the release (e.g. `vLLM 26.09-py3`) from it.

**Release-tail truth check (before `handoff --apply`):** the tag is the release the digest was observed under, and docker does not re-check it at launch. On the device, before applying:

```bash
docker image inspect nvcr.io/nvidia/vllm:26.09-py3 --format '{{index .RepoDigests 0}}'
# must print exactly: nvcr.io/nvidia/vllm@sha256:557747337846eecf34486866f3d992383c6f8af869fdb0e365b5093fcaee02c2
```

A different digest (the tag was moved or re-pulled) means the placement's `image_tag` is no longer true: do not apply; drop the tag (the release then reads `release unknown`) or re-qualify.

### Worker badge

`worker_capable` is the ruled run's verdict, never typed and never a placement input: `project_ec_intake(..., role_qualification=...)` sets it from the run's `role_qualification` (Method-v2's single QUALIFICATION role, decided by `v2-repository-maintenance`) or the benchmark's: `QUALIFIED` → `true`, `NOT_QUALIFIED` and `INCOMPLETE` → `false`, never `true`. The run's `role_suitability_class` (set by the runner from the governance role rule, §4) passes through unchanged: checked against its closed set, never projected (EC has no column, `InstanceWriteModel` forbids extra keys), and it never alters `worker_capable`. `project_recorded_run` passes the recorded run's value, so the handoff states it on **CREATE and UPDATE** (`QUALIFICATION_COLUMNS`, written whenever stated). An UPDATE therefore restores it over a hand-edited row; there is no override path for qualified data. A ruling exists only for a `QUALIFYING_OUTCOME` run or a QUALIFIED benchmark, so every handed-off profile is Worker-capable. A pure projection without a run states no `worker_capable`.
- Not a launch fact: not in `profile_revision`, no generated byte changes.

### Apply

| Action | `--apply` does |
|---|---|
| `CREATE` | EC `intake` on `--registry` with `--governance-db <governance>` (EC's reconcile hook converges a device only for the state-root Registry, and only when this host is the active production release), `export` of the row, then one handoff row: ruling, profile id, the stored row's `profile_revision`, `CREATE` (`ec_handoffs`, or `benchmark_handoffs` for a benchmark ruling). The store is checked usable, and `check_handoff` is asked (§8a Schema 4), before EC writes; a `HandoffConflict` refuses with EC untouched. |
| `UNCHANGED` | nothing: no EC write, no handoff row (idempotent re-run of the same ruling + placement) |
| `UPDATE` | EC `intake-update` on `--registry` with the merged file: the same checks as `intake` on the complete merged row, identity (`runtime_profile_id`, `model_id`, `runtime`, `device`) refused if changed, provenance untouched, only changed columns written. Then one handoff row with `UPDATE` and the resulting `profile_revision`, also when that revision is the CREATE's (a restore). Same pre-check as CREATE. EC's `update-instance` (a raw admin patch) is never used. |

### Refusals (`HandoffFailure`); nothing is written to EC or recorded

| Kind | When |
|---|---|
| `no_ruling` | no recorded ruling with that identity |
| `projection_refused` | the Subject has no lossless EC form (§8c causes) |
| `registry_missing` / `governance_missing` | `--registry` / `--governance` is not a file |
| `placement_incomplete` | CREATE: the placement leaves out a placement value EC's generator requires |
| `display_name_collision` | CREATE or UPDATE: the derived display name is already another profile's of the same `runtime` (state `display_name_suffix`) |
| `ec_refused` | EC `intake`/`intake-update` refused on the copy or on the target (including `IDENTITY_CHANGE`, `SCRIPT_NAME_MISMATCH` and `CONTAINER_NAME_COLLISION`), `export` failed, or EC returned no row for the profile |
| `calibration_override` | the ruled run, or any run backing a ruled benchmark, carries `CALIBRATION_OVERRIDE` (plan and `--apply` alike) |
| `benchmark_not_current` | a benchmark ruling whose benchmark is no longer CURRENT, QUALIFIED or of this method revision, or no method revision was passed |
| `copy_failed` | productive only: no consistent copy (one sidecar of two, the database changed during the copy, or a SQLite error; §8f) |

Outside `HandoffFailure`, also exit 1 with nothing written: an `AssessmentStoreError` (store not usable, `NEEDS_MIGRATION`), a `HandoffConflict`, and a `SourceOriginError` (§8f).

### Productive max_tokens path

The projected `default_max_tokens` is only a default: the Worker path takes it through the M2 governance bundle (`M2/policy/governance_bundle.assemble_governance_bundle`, fallback 4096), and a request value replaces it, capped at the row's `context_limit` (`M2/service.py`). Heavy chat forwards `max_tokens` only when the request states one (the chat UI defaults to "Profile default"); the Router then applies the profile's `default_max_tokens`, else its own fallback (`EC/router/config/runtimes_schema.py` `HeavyChatRequest.effective_max_tokens`). Owners of those paths: the M2 and Router FACT_SHEETs.

---

## 8e. Judge (concept D11)

Package `instruments/judge/`. Provider-neutral seam: one interface, `JudgeProvider.judge(rubric, evidence) -> JudgeResponse | JudgeFault`, with the judge pass (`scope_pass.py`), the sanity set (`sanity.py`) and `--judge` parsing (`selection.py`). Judged rows: the six reasoning cases that declare `reasoning_quality@v1`, the repository-slice rows under `patch_discipline@v1` / `architecture_fit@v1`, and the three CALIBRATION_SENTRY reasoning rows under the RF2 rubric `claim_supported@v1` (§4 RF2), so `judge --scope` / `qualify --judge` judge those rows. The pass itself refreshes every Judge overlay (below). A verdict is evidence, not truth. No API key, no key default, no secret file.

### Verbs (`assessment_db_cli`)

| Verb | Effect |
|---|---|
| `judge --scope DIR --judge SPEC --judge-model ID [--rubric NAME@VERSION] [--adjudicate] [--judge-timeout S] [--judge-credential-env VAR] [--judge-revision REV] [--db PATH]` | The judge pass over one terminated scope. Prints `{run_id, rows, rows_judged, faults, judged[], skipped{NO_RUBRIC, OTHER_RUBRIC, NO_RESULT}}`. Exit 0 (also for 0 rows judged); 1 a `JudgePassRefusal`, or a store that is not OK (it is asked whether the run is published); 2 usage (a bad spec or rubric, a self-judging Judge) |
| `qualify … --judge SPEC --judge-model ID` | The same pass between the run and its publish. The Judge is checked before the run (a bad spec, a self-judging Judge → exit 2, nothing runs) |
| `qualify … --no-judge` | A `qualify` whose stages (all, or the `--stages` block; NORMAL and CALIBRATION alike) contain a task declaring a Judge rubric (reasoning, coding, repository-maintenance; `assessment_db_cli._judged_stages`) is refused before anything is read or run without a Judge: `JUDGE_REQUIRED`, exit 2. `--no-judge` runs and publishes those rows NOT_JUDGED on purpose; `--no-judge` with `--judge` is a usage error. A block without judged stages needs neither. Not identity-bound |
| `judge-sanity --judge SPEC --judge-model ID --out DIR [--record-raw] [--judge-timeout S] …` | Judges the sanity set once. Writes `<out>/judge-sanity-<tool>-<UTC stamp>.json` (refuses an existing one: exit 1) and with `--record-raw` `….raw.json` (every CLI call's argv/exit/stdout/stderr per case). Never the store |

All four providers can supply the reference for `qualify` or `judge`. Only `judge --adjudicate` requests a second opinion. Choose the provider and requested model explicitly for each pass. A fault never selects a replacement.

`SPEC` is `agent-cli:claude-code`, `agent-cli:codex`, `local-endpoint:<URL>` or `cloud-api:<URL>`; `--judge-credential-env` and `--judge-revision` are for endpoints only.

### Pass placement and rules (`scope_pass.judge_scope`)

Run → judge → publish: observation rows are immutable once published, so the pass refuses a scope whose run the store holds (`SCOPE_PUBLISHED`). It judges each row whose task declares `assets["judge_rubric"] = "<name>@<version>"` (or that `judge_rubric_for` names, the RF2 sentry rows) and that has a result; the Judge reads the task's `inputs` (ref `task:<task_id>`) and the result's `output` (ref = the row's `result.json` path); for `claim_supported` the reply comes first, then the task. A repository-slice row adds its stored change: the case README (ref `readme:<task_id>`) and the harness report's unified diff (ref `patch:<result path>`). Every scope and row refusal is decided before any call except `SAME_JUDGE_IDENTITY` and a self-judging *exposed* model id, which are raised after the call; nothing is written unless the whole pass succeeds.

| Rule | Effect |
|---|---|
| Where it writes | the row's `judge` in `assessment_summary_v2.json` (the value publish carries) and a copy as top-level `judge` in the row's `result.json`, outside the `AssessmentResult` fields (`result_identity` unchanged). The summary is authoritative and written last |
| Row outcome | never touched: outcome, disposition and `attribution` stay as run; a Judge fault is only `judge_json.fault` with its D9 attribution |
| Second Judge | a judged row is never re-judged (`ALREADY_JUDGED`) |
| Adjudication (`--adjudicate`) | a different Judge identity is appended to `judge_adjudications` (row and copy), the reference `judge` is kept; refused without a reference (`NO_REFERENCE_JUDGEMENT`) or with an identity already present (`SAME_JUDGE_IDENTITY`). |
| Self-judging | the scope's Subject `model_artifact` (and its basename) is the assessed model |

**Overlay refresh.** `method_v2_overlays.refresh_overlays` recomputes every Judge-carrying vector the summary holds (`reasoning`, `coding`, `faithfulness`) inside `judge_scope`, before its one summary write. A library call and the CLI therefore leave the same summary; the CLI does not refresh on its own, and a scope with no judged row is not written. Publish refuses a summary whose overlays disagree with the rows' judgements (`method_v2_overlays.overlay_disagreements`: a NOT_JUDGED overlay on a judged row of that rubric, a JUDGED/FAULT overlay without one, or another verdict, fault or `judge_identity`) as `SCOPE_INCONSISTENT`.

Publish (`method_v2_publish`) carries the row's `judge` unchanged into `observations.judge_json` (NULL without one) after `validate_judge_json`. It strips the `result.json` copy before reading the result and refuses a copy that differs from the row (`SCOPE_INCONSISTENT`). A `judge_json` change moves `qualification_identity` (domain v2). Adjudications stay scope evidence: the store has one `judge_json` per observation, the reference.

### Sanity set (`sanity.py`, rubric `sanity@1`)

Six frozen synthetic cases, two each GOOD, BAD and AMBIGUOUS. A case agrees on the exact verdict, or for AMBIGUOUS on AMBIGUOUS or any verdict at low confidence. `status`: `INDETERMINATE` when any case faulted, else `DRIFT` below `EXPECTED_AGREEMENT`, else `AGREES`. `sanity_set_identity` (domain `gepetto-judge-sanity-set-v1`) binds cases, rubric digest and both thresholds (`sanity.py`). Sanity has no assessed Subject; the self-judging guard runs against the placeholder `gepetto-judge-sanity-no-subject`.

Record `judge-sanity-record` v1: case-level judgments, agreement, faults, identity and timing; exact output shape: `instruments/judge/sanity.py::run_sanity`. Top-level identity is null unless every case shares one.

### Live proof

The parsers are held to the live output shapes of both agent CLIs, recorded as replay fixtures (argv dropped: it holds a local path): `tests/fixtures/judge/live/sanity_claude_code.json`, `…/sanity_codex.json`. Claude Code answers one JSON `result` whose `structured_output` arrives through an internal tool turn and names the model in its one `modelUsage` key; Codex answers JSONL events and names no model, so its identity carries the requested one. A Codex `item.completed{type: error}` for the disabled `code_mode_host` is expected, not a fault.

### Provider classes

| Class | Provider (`identity.provider`) | Use |
|---|---|---|
| `LOCAL_ENDPOINT` | `EndpointProvider` → `inspect-openai-api/<inspect_ai version>` | canonical target: a separately qualified local Subject; the caller states its identity as `revision` |
| `AGENT_CLI` | `ClaudeCodeProvider` → `claude-code/<version>` | via the host's existing subscription login |
| `AGENT_CLI` | `CodexProvider` → `codex/<version>` | via the host's existing subscription login |
| `CLOUD_API` | `EndpointProvider(provider_class="CLOUD_API")` | optional |

Endpoint credentials come only from an environment variable the caller names (`credential_env`); there is no default name. The key is always passed to Inspect explicitly (a named, unset variable → `CREDENTIAL_UNSET`; none named → the no-auth placeholder), so Inspect's `<SERVICE>_API_KEY` lookup never runs. One attempt: `max_retries=0` on Inspect's config and on the OpenAI SDK client.

### Identity (`identity.JudgeSubject`)

`judge_identity` = sha256 over domain `gepetto-judge-identity-v1` + canonical JSON of `{provider_class, provider (<tool>/<version>), model, revision, rubric_digest, sampling, judgement_ref}`. The model is the one the provider exposed: Claude Code's `modelUsage` key (exactly one with output tokens), the endpoint's answered `model`; `codex exec --json` exposes none, so Codex carries the requested `--model`. `revision`, sampling not controllable → `UNSPECIFIED` (`sampling = {"temperature": "UNSPECIFIED"}` for both CLIs, `{"temperature": 0}` for the endpoint). `judgement_ref` = `judge-prompt-v1:<rubric>/<version>` (the prompt framing of `outcome.build_prompt` plus the rubric ref). Any field change is a new identity ⇒ bounded revalidation, never silent inheritance. Tool version comes from `<cli> --version` inside the fence; a fault before the version probe carries `<tool>/UNSPECIFIED`.

### Rubrics

`instruments/judge/rubrics/<name>/<version>.md` (`name` `[a-z0-9][a-z0-9_-]*`, `version` `v<n>`; referred to as `<name>@<n>` or `<name>@v<n>`). Front matter `rubric`, `version`, `verdicts` (closed set, ≥2 distinct `UPPER_SNAKE` tokens; absent → `VERDICT_SET_UNDECLARED`), optional `description`; nothing else. Digest = `sha256:` of the file bytes (`*.md eol=lf`; CR is a defect). Loading never raises: a defect token (`FRONT_MATTER_MISSING`, `VERDICT_SET_INVALID`, `RUBRIC_FILE_MISSING`, …) rides on the `Rubric` and every provider returns `JUDGE_RUBRIC_INVALID` before any call. Shipped: `claim_supported`, `sanity`, `reasoning_quality`, `patch_discipline`, `architecture_fit` (all `v1`; verdict sets in each file's front matter). All but `sanity` are bound by the method plan (`capability.faithfulness`, `capability.reasoning_rubric`, `capability.repository_rubrics`), so a rubric byte change moves the plan identity. A verdict outside a set is `JUDGE_OUTPUT_INVALID` (GEPETTO), an overlay FAULT that never changes the outcome. The judge pass refreshes the reasoning, coding and faithfulness vectors itself.

### Fence (agent CLIs)

| Fact | Rule |
|---|---|
| Workdir | fresh `tempfile.mkdtemp(prefix="gepetto-judge-")`, refused if inside the repository; holds only `rubric.md` and `evidence/NNN.txt` (Codex also `verdict.schema.json`, the file `--output-schema` reads); cwd of every call; removed after the call |
| Input | the whole prompt on stdin (rubric body + evidence inline: the Judge has no tools to read files) |
| Environment | the caller's minus `fence.fenced_env` exclusions: `CLAUDECODE`, `CLAUDE_CODE_*` (session id, messaging socket and token of a calling agent), `CLAUDE_PID`, `CLAUDE_EFFORT`, and the key variables `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `OPENAI_API_KEY`, `CODEX_API_KEY` (a key would switch a CLI off its login). `CLAUDE_CONFIG_DIR` and `CODEX_HOME` stay |
| Output | stdout, exit code and timeout are separate facts; stderr is captured and never parsed |
| Claude Code (2.1.292) | `claude -p --output-format json --model <m> --json-schema <schema> --tools "" --strict-mcp-config --mcp-config {"mcpServers":{}} --safe-mode --disable-slash-commands --permission-prompts none --no-session-persistence`. Not `--bare`: it reads only `ANTHROPIC_API_KEY` and would drop the subscription login |
| Codex (0.160.1) | `codex exec --json --color never --model <m> --output-schema verdict.schema.json -C . --sandbox read-only --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --disable <shell_tool, unified_exec, apps, plugins, browser_use, browser_use_external, in_app_browser, computer_use, image_generation, multi_agent, view_image, hooks, tool_suggest, code_mode_host> -c web_search="disabled" -c mcp_servers={} -` |

### Faults (D9: never the Subject's failure)

| Code | Attribution | Details (deterministic tokens) |
|---|---|---|
| `JUDGE_OUTPUT_INVALID` | GEPETTO | `NOT_JSON_RESULT`, `NOT_JSONL`, `NO_AGENT_MESSAGE`, `MODEL_NOT_EXPOSED`, `NOT_AN_OBJECT`, `KEYS`, `VERDICT_OUTSIDE_SET`, `CONFIDENCE`, `RATIONALE`, `EVIDENCE_REFS` (a cited ref the Judge was not given) |
| `JUDGE_UNAVAILABLE` | INDETERMINATE | `EXECUTABLE_MISSING`, `VERSION_UNAVAILABLE`, `TIMEOUT`, `EXIT_<n>`, `CLI_ERROR_RESULT` (`is_error`; Codex `error` / `turn.failed` event), `CREDENTIAL_UNSET`, `CLIENT_<exception class>`, `OUTPUT_ERROR` |
| `JUDGE_RUBRIC_INVALID` | GEPETTO | the rubric's defect token |

Self-judging: `assessed` (an `AssessedSubject(model_ids, endpoint=None)`) is a required constructor argument of every provider. A requested or exposed judge model id equal (case-insensitive) to one of the assessed Subject's, or an equal endpoint URL where the caller states one (no current caller does), raises `SelfJudgingRefused`: a configuration that must not run, not a recorded fact.

### `judge_json` (frozen; `record.judge_json` writes it, `validate_judge_json` refuses anything else)

`{identity, verdict, confidence, rationale, evidence_refs[], raw_ref, fault?}`. `identity` is the whole `JudgeSubject.to_dict()` (fields + `judge_identity`; `JudgeSubject.from_dict` recomputes it, so the row carries the Judge losslessly). `raw_ref` = `sha256:` of the raw output (CLI stdout; endpoint canonical `{model, completion}`). A fault sets `verdict`/`confidence`/`rationale` null, `evidence_refs` `[]`, `raw_ref` null when nothing was produced, and `fault = {code, attribution, detail}`. The object is the value of `Observation.judge` (`observations.judge_json`, schema 3), bound by the domain-v2 qualification identity.

### Replay

`tests/test_judge.py` (seam) and `tests/test_judge_pass.py` (pass, publish, sanity, verbs): repo-owned fixtures under `tests/fixtures/judge/` (synthetic stdout/stderr/exit per CLI case, the two live recordings under `live/`, canned chat-completion bodies served by a loopback HTTP server for the endpoint). No CLI is started, no model is called.

---

## 8f. Productive execution

**Status: productive Assessment writes authorized by PL GO (2026-10-18).** Operations remain subject to the release-source guard, operator inputs, qualification/ruling checks and EC handoff controls below. Authorization does not permit unqualified activation.

**Development form.** The lane's own assessment venv (§12), `PYTHONPATH` = the lane root, any cwd. Targets outside a marked productive state root (a lane's own `var\data`, `tmp_path`, scratch scopes) run with no release check; this is the form every test and T0 loop uses.

**Production form.** From an operator shell, not an MCP session. The interpreter is the active release's own Assessment venv, which the materializer syncs `--no-dev` into every release (`tools/release/README.md`, step 5b). The package code comes from the same release through `PYTHONPATH`:

```powershell
$env:PYTHONPATH = '<ProdRoot>\current'   # <ProdRoot>: set per machine
$env:OS_ORGANISM_INSTANCE_DIR = '<ProdRoot>\instance'
$env:PYTHONDONTWRITEBYTECODE = '1'
Set-Location $env:TEMP     # a neutral cwd: it precedes PYTHONPATH on the import path
<ProdRoot>\current\os_organism\E3\assessment\.venv\Scripts\python.exe -m os_organism.E3.assessment.assessment_db_cli <command> ...
```

This is the `os_organism` release layout (the release's `package`; `tools/release/README.md` "Production operator shell"). A release of the legacy `Gepetto` layout (manifest v1) runs its own code: use `Gepetto` in place of `os_organism` in the path and module, and `GEPETTO_INSTANCE_DIR`.

The package is not installed in that venv (§12), so `PYTHONPATH` is the only source of package code. No bytecode may be written (`PYTHONDONTWRITEBYTECODE=1` or `-B`). Any other interpreter is refused with `UNSAFE_INTERPRETER`, every lane's venv included, even one holding the same packages. A lane's lock moving ahead never affects a release, whose venv carries its own lock. Releases without an Assessment venv (v1.1.0 and earlier) run their own sealed check.

**The check.** `provenance_snapshot.require_release_source` (called as `assessment_db.require_release_source(source_targets(args))`) runs first in `assessment_db_cli.main`, right after argument parsing, before the migration on first use and before any other read or write, so it precedes the first productive write.

A command is **productive** when any path it may open or write lies on a marked productive state root. The paths are `assessment_db_cli.source_targets`: `--db` (except for `judge-sanity` and `context-sweep`, which never open the store), `--scope`, `--out`, `--dest`, `--registry` and `--governance`. A path is on a marked root when `gepetto-productive-state-root.json` sits at or above it; an unreadable or malformed marker counts too. Productive classification is by destination, never by code origin. Any other command runs as in development.

Check order: an active release (an accepted manifest — v1, or v2 whose `package` its `release.files.sha256` lists — not a rehearsal, no `.git`, `current` resolves to it) → every target outside the release → no bytecode writes, `sys.prefix` (resolved) = the release's `os_organism\E3\assessment\.venv` (resolved), and a real venv → every loaded module of the top-level package and every package path entry inside the release → the binding lock (the release's `os_organism/E3/assessment/uv.lock`) readable → the interpreter's Python = the release's `.python-version` → the installed `*.dist-info` set equal to the lock's runtime projection (no dependency group, as the release venv is synced).

A proven run prints `productive: release <tag> (<commit>) at <root>` on stderr. A productive command that cannot prove its source exits 1 with `refused: <SourceRefusal>: ...`, and nothing is written:

| `SourceRefusal` | When |
|---|---|
| `NOT_A_RELEASE` | the executing code has no `release.json` beside it (a development checkout) |
| `INVALID_RELEASE` | the manifest is not an accepted v1/v2 manifest, is a rehearsal, or a `.git` entry sits at or above the release |
| `INACTIVE_RELEASE` | `<release>\..\..\current` is missing, broken or names another release |
| `TARGET_IN_RELEASE` | a target path lies inside the release |
| `UNSAFE_INTERPRETER` | bytecode writes are on, the interpreter's environment is not the release's own Assessment venv (the message names both prefixes), that venv is not a venv, or its Python does not match the release's `.python-version` |
| `FOREIGN_MODULE` | a loaded module of the package, or a package path entry, lies outside the release (submodules imported later resolve through those entries) |
| `LOCK_UNREADABLE` | the release's assessment `uv.lock` or `.python-version` is unreadable, or the lock cannot be read exactly (see Limits) |
| `LOCK_MISMATCH` | never raised: once the prefix is the release's own venv, its lock is the release's lock (the type stays in the set) |
| `INSTALLED_DRIFT` | the installed `*.dist-info` set differs from the lock's runtime projection for this interpreter: a changed version (exact text), a missing or an extraneous distribution, a `dev`-group package included |
| `UNBOUND_CHILD` | a child would not run from the release (below) |

The installed-set check reads metadata only. It never syncs, installs or starts uv. The release, marker and lock readings are deliberately local, because the package may not import the persistence layer for them. The manifest reading copies the rules of `persistence.release_manifest` rather than importing them; the cross-domain import baseline is pinned. `tests/test_assessment_db.py` pins them to `persistence.state_root` (`release_identity`, `production_identity`, `productive_marker`), and pins the lock projection to uv's real result: the lane venv's installed set under its default groups (development keeps `dev`). It also runs the check end to end in a real venv at a scratch release's Assessment world, directly and as a bound child.

**Children of a productive run.**

| Child | Binding |
|---|---|
| EC registry CLI (`handoff`: plan and `--apply`) | `bound_child_argv`: the same interpreter, run with `-I -B -X utf8`. The release root comes first on the import path, and the cwd is a fresh empty temp dir. Before EC code runs, the child refuses (`UNBOUND_CHILD`, exit 97) if the package resolves anywhere else. Development: `-m`, PYTHONPATH = repo root, cwd = repo root (§8d). |
| Method-v2 worker (`qualify`, `context-sweep`; multiprocessing spawn) | Inherits the parent's interpreter, import path and cwd. The payload always names the parent's root (in development too), and the worker refuses (`UnboundWorkerError`) before any engine runs if its modules lie elsewhere. The runner and the sweep re-raise that error instead of recording a row, so `qualify` exits 3 and publishes nothing. |
| Sandbox driver (WSL) | The driver file of the loaded package (the release's), run with `-B`. It imports no product module, only the stdlib and the oracle's `inspect_ai`. |
| Judge agent CLIs, the WSL oracle probe, `docker` through WSL, `git` | Not package code. `git` is never asked about a release root. |

**Consistent copies.** A productive handoff copies every database its plan reads (store, Registry, governance) with the SQLite backup API (`ec_handoff._consistent_copy`) instead of byte by byte:

- **live** (`-wal` and `-shm` present): a read-only connection reads one WAL snapshot. The database and its `-wal` stay byte-identical; only the `-shm` read marks move.
- **quiescent** (no sidecar): an `immutable` read creates no sidecar. A no-change bracket around it proves that nothing opened the database meanwhile; a database that came alive meanwhile is copied once more as live.
- **one sidecar of two**, or a database that changed during the copy: refused (`copy_failed`).

Development keeps the byte copies (§8d).

**Provenance from a release.**

- **From a release root:** the snapshot's `repository` is `revision` = OBSERVED manifest `commit` (source `release.json commit`) and `worktree` = UNKNOWN (`materialized release: no worktree`). git is never run there.
- **Invalid or ambiguous manifest** (invalid, or inside a VCS tree): both facts are UNKNOWN (`release manifest: ...`).
- **Development:** git (`rev-parse HEAD`, clean/dirty).
- **Identities:** the snapshot schema is the same for both. Stored snapshots are read from their stored payloads, so no stored identity moves and no `qualification_identity` changes retroactively. A release run's snapshot is a new content address.

**Limits.**

- Only marked roots are protected.
- Direct library calls outside the CLI are not guarded.
- `opbind` and `instruments.sandbox.provision` are outside the check: they never open the store, a scope or the Registry. `opbind --out` appends to any writable path without the check (open: BL-170), so keep `--out` off the state root.
- The lock reader accepts only `<variable> ==|!= '<literal>'` markers joined by `and`/`or` (all this lock uses). Any other form refuses, so a lock with new marker forms blocks productive runs until the reader learns them.
- A non-writing handoff never migrates; productive migrations are release-only. Refusal, sidecar and recovery contracts: §8a, Migrate on first use.

---

## 9. Identity invariants

All identities are canonical SHA-256 domain-framed JSON.

| Identity | Moves when |
|---|---|
| `subject_identity` | identity-relevant executable Subject fact changes |
| `task_identity` | task prompt/assets/expected/dimension/version changes |
| `result_identity` | bound result observation/output/provenance/run changes |
| Method plan identity | frozen Method-v2 plan constant/shape changes (the v2.1 `screen` section included), or the task identity of any executed instrument (private instruments and IFEval included); never an installed package version (§6) |
| `snapshot_id` (`assessment-instrument-snapshot-v1`) | any provenance snapshot fact changes |
| `judge_identity` (`gepetto-judge-identity-v1`) | provider class, `<tool>/<version>`, exposed model id, revision, rubric digest, sampling or judgement ref changes (§8e) |
| `qualification_identity` (`assessment-db-qualification-v2`) | Subject, plan, snapshot, ordered observations (excluding metrics and evidence refs; including judge and attribution), terminal outcome, assessment intent or role suitability class change. Excludes `recorded_at`, paths and `method_revision`, so a repeated run gets a new `run_identity` and may share it. Rows recorded before schema 3 keep their `assessment-db-qualification-v1` value (§8a) |

Old evidence is never reinterpreted after task/plan identity movement.

---

## 10. Retained, outside qualification

### Retained, unconsumed

`context_sweep.py` is the only procedure that measures a context ceiling (§6); Method-v2 gates one fixed context. No qualification path consumes the sweep result; placing it (e.g. for adoption context limits) requires a PM ruling.

### Frozen archive

`baseline/qualification_store_v1.jsonl` and `baseline/assessment_baseline_v1.jsonl` are frozen, tracked, byte-identical archives. Preserve their recorded identities; no code reads or writes them, and nothing is imported into the store. `baseline/MODEL_LEDGER.md` is gitignored.

---

## 11. Verification / live confirmation

Live confirmation is test evidence, not a run record kept here; recorded qualification runs live in the store (§8a).

| Live check | Needs | Confirms |
|---|---|---|
| `test_oracle_runtime.py::test_live_oracle_readiness_on_the_configured_wsl_oracle` | the configured WSL oracle | readiness, read-only (§12) |
| `test_method_v2_private.py::test_isolated_oracle_matrix` | a ready oracle | the 8-case maintenance matrix against the recorded inline-oracle verdicts (§6) |
| `test_coding.py::test_live_sandbox_smoke` | a ready oracle | one Coding case, reference passes, wrong fails (§4) |
| `test_repository.py::test_live_slice_smoke` | a ready oracle | each slice case, reference accepted, wrong rejected (§4) |
| `test_tool_use.py::test_live_mirror_harness_run_through_the_engine` | a local scripted stub, no model | the MIRROR path through the engine (§4) |

An oracle-dependent node that fails with `ModuleNotFoundError: inspect_ai` or a readiness refusal points at the host's oracle runtime (§12), not at the change under test.

---

## 12. Dependency world & execution

The Assessment Center runs in its **own uv world**, one of three: root (`.venv`, the services), device (`os_organism/EC/device_agents`) and this one. The Test Center's side of the contract is `<gepetto.devinfraRoot>/docs/quality/FACT_SHEET.md` §5 *Dependency worlds*; this section is the Assessment side. `<gepetto.devinfraRoot>` is the selected DevInfra export (`git config gepetto.devinfraRevision`).

| Fact | Where |
|---|---|
| The world is `pyproject.toml`, `uv.lock`, `.python-version` and `.venv` under `os_organism/E3/assessment/` | `<gepetto.devinfraRoot>/os_devinfra/quality/worlds.py` `WORLD_ROOTS`; `<gepetto.devinfraRoot>/os_devinfra/devtools/dep_surface.py` `ASSESSMENT_WORLD` |
| The product package is **not installed** here (`[tool.uv] package = false`); it comes from `PYTHONPATH` = lane root (production: the release, §8f) | `pyproject.toml`; `<gepetto.devinfraRoot>/os_devinfra/quality/member_coverage.py` `provider_pythonpath` |
| Every root runtime dependency is declared here verbatim (extras, specifier, marker), and shared packages resolve to one version in both locks | `os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity` (Family `cross.world_lock_parity`) |
| One venv per lane root `<X>`; every lane, a linked worktree included, owns its own. Its interpreter is derived from the root one: `<X>\.venv\Scripts\python.exe` → `<X>\os_organism\E3\assessment\.venv\Scripts\python.exe`. `tools/lane-exec.ps1` defaults `-CanonicalPython` to `<X>\.venv\Scripts\python.exe`; an explicit value wins | `<gepetto.devinfraRoot>/os_devinfra/quality/worlds.py` `world_interpreter`; `tools/lane-exec.ps1` help |
| No service runs from this world; every service launcher binds the root `.venv` | `bin/os.cmd`; `os_organism/setup.ps1` (world provisioning) |

**Engine versions.** `inspect-ai` and `inspect-evals` are locked in this world's `uv.lock` only (floors and uv `required-version`: `pyproject.toml`; Python: `.python-version`); neither is in the root lock. Every run's snapshot binds the installed versions (`provenance_snapshot`: `assessment_world.packages` and each `method.datasets[].inspect_evals_version`); no catalog spec pins a package version, so an upgrade runs and is recorded (§6).

**Oracle interpreter.** The QUALIFICATION oracle (the sandbox driver `instruments/sandbox/driver.py`, §6) runs outside this world, in WSL, at the same `inspect_ai` as this world. Where it runs is configuration, read **once per run** by `oracle_runtime.resolve_oracle_runtime` (the `qualify` CLI resolves it before the Subject file is read; `run_method_v2` resolves it when not given one) and handed across the process wall in the worker payload:

| Variable | Default | Rule |
|---|---|---|
| `OS_ORGANISM_ASSESSMENT_ORACLE_PYTHON` | `/home/gepetto/.local/share/gepetto-assessment/bl167-inspect-0.3.297/bin/python` | an absolute POSIX path inside the distro |
| `OS_ORGANISM_ASSESSMENT_ORACLE_DISTRO` | `Ubuntu-24.04` | a WSL distribution name |

An unset or empty variable takes the default; an invalid value is `OracleConfigError`, a usage error (exit 2) before anything runs. `inspect_adapter` holds no location literal. Off Windows the oracle runs on this host's interpreter. What the interpreter actually is, is the run's `oracle_runtime` snapshot fact (§8b), and a foreign `inspect_ai` makes QUALIFICATION UNAVAILABLE (GEPETTO), never FAIL.

**The oracle interpreter is uv-managed CPython, never the distro's system Python.** A venv built on `/usr/bin/python3` breaks when a distro package upgrade replaces that interpreter: it keeps its site-packages but starts a Python without them, and every oracle-judged task fails (the readiness check below refuses such a run first). **Bootstrap and recovery (Ubuntu-24.04).** Work in `~/.local/share/gepetto-assessment`. Use a fresh sibling for each rebuild. Set `v=bl167-inspect-0.3.297` for the original build. Run `uv python install 3.12.3` if absent, then `"$(uv python find --managed-python 3.12.3)" -m venv --without-pip "$v"`. The initial install used `uv pip install --python "$v/bin/python" inspect-ai==0.3.297 pip`. For recovery use `uv pip install --python "$v/bin/python" -r bl167-requirements.txt` instead. Verify with `"$v/bin/python" -m pip check`, compare `pip freeze --all` and `pip list --format=json` from that interpreter with `bl167-requirements.txt` and `bl167-packages.json` (81 distributions), then check readiness. Route a different sibling only via the process environment. Retain `bl180-inspect-0.3.286`, `bl180-requirements.txt` and `bl180-packages.json` for rollback with the previous Product sources and Assessment lock provisioned and verified under the Observer fence. Never mix the two pairs.

**Readiness before the run.** A run that needs the oracle refuses **before its run scope exists** unless the oracle is ready: no scope, no `.method-v2-run` claim, no snapshot, row or summary, no Subject probe, no engine call. This is the one place an unready oracle stops a run; the run-start probe (§8b) still never aborts. `run_method_v2` decides the need from the run's own selection: the run needs the oracle when any task it will execute is oracle-judged (`method_v2_runner.needs_oracle`: a Coding case or `tool_mode = maintenance_v2`). Those are the `coding` and `repository-maintenance` stages and the D20 Coding items in `language-sensitivity`, so every NORMAL NEW, UPDATE and REQUALIFY run and a whole-pool CALIBRATION run needs it; a CALIBRATION `--stages`/`--tasks` block needs it only when it selects such an item. No other verb asks for readiness (`judge`, `judge-sanity`, `publish`, `rule`, `derive`, `disposition`, `handoff`, `ledger`, `benchmark`, store verbs, `retire`, `context-sweep`, `opbind`), so a missing oracle or image never blocks them.

`oracle_runtime.check_oracle_readiness` makes two read-only calls: the readiness program (`READINESS_PROGRAM`: Python version, a real `import inspect_ai` and its version) and one `docker image inspect` of the profile's pinned image. Each answer is held against a fixed pin, never against anything observed: `EXPECTED_PYTHON_VERSION` 3.12.3, `EXPECTED_INSPECT_AI_VERSION` 0.3.297 (equal to this world's lock, pinned by a test), image `python@sha256:78387bc3…84ea` (`instruments/sandbox/compose.yaml`; the daemon's `RepoDigests` must carry it). It repairs nothing: no install, no sync, no pull. Every failed check is named in one `OracleNotReady` (`ORACLE_NOT_READY: <check>: <detail>; …`); `qualify` prints `run failed: OracleNotReady: …` and exits 3:

| `OracleCheck` | When |
|---|---|
| `INTERPRETER_UNREACHABLE` | the configured interpreter does not run (`wsl.exe` missing, distro or path absent, nonzero exit) |
| `PYTHON_VERSION_MISMATCH` | it runs a Python other than `EXPECTED_PYTHON_VERSION` |
| `INSPECT_AI_MISSING` | `import inspect_ai` fails there |
| `INSPECT_AI_VERSION_MISMATCH` | `inspect_ai` imports at another version |
| `SANDBOX_IMAGE_MISSING` | the daemon answers no for the pinned image, holds it without the pinned digest, or the profile names no image |
| `ORACLE_UNOBSERVED` | a check's fact could not be read (timeout, an answer that is not the expected JSON shape, an unreadable inspect answer). Unknown is never ready. |

Beside it: the run-start `oracle_runtime` snapshot fact is probed and recorded (a failure is its reason), and a ready-but-foreign Inspect relative to this world makes the oracle-judged rows UNAVAILABLE (GEPETTO). To confirm readiness by hand (read-only): `test_oracle_runtime.py::test_live_oracle_readiness_on_the_configured_wsl_oracle`.

**Dependency evidence for Epoptis (BL-207 AP-1b/c, F207-06/07).** `dependency_evidence.py` hands the conditional dependencies of a run to the Epoptis offline inventory without a second readiness gate: from the Product root, `<assessment python> -B -m os_organism.E3.assessment.dependency_evidence --profile oracle-required|oracle-not-required [--start-guest]` prints one JSON v1 object (`schema_version`, `owner` `assessment-oracle`, `binding` = profile, the `resolve_oracle_runtime` runtime with each value's source (default or override) and the expected pins `EXPECTED_PYTHON_VERSION`/`EXPECTED_INSPECT_AI_VERSION`, `observed_at`, `applicability`, `environment`, `guest`, `sandbox`, `items`, `failures`). `oracle-not-required` issues no command and is inapplicable. Otherwise `wsl.exe --list --running --quiet` (UTF-16LE decoded) comes first: a stopped guest receives **no command** and is a failure, unless `--start-guest` states an expressly authorized start. The guest program runs under the exact configured interpreter (`-I -B`) and reads only `importlib.metadata` (name, version, `Requires-Dist` of every distribution) and the PEP 508 marker environment; it imports no examined package, assumes no uv lock, installs, pulls and shuts down nothing. An interpreter that answers as another `sys.executable` is `wrong interpreter`, with no items. Exit 0 with the answer, failures included; 2 on a configuration error. `check_oracle_readiness` stays the run-start gate; pins are compared by the inventory, never decided here. Measured 2026-12-21 (Ubuntu-24.04, defaults): stopped guest reported with no command; with one authorized start CPython 3.12.3 at the configured venv, `inspect_ai` 0.3.297, 81 distributions.

- **Sandbox (`sandbox`).** In the same guest, whether or not the interpreter answered: one `docker version` (`client`, `server`: `status`, `version`, `reason`), then `probe_sandbox_image` for the profile's pin once, only if the daemon answered (`image`: `declared`, `status`, `image_id`, `repo_digests`, `reason`). Client `present | absent | unverified`; server `present | unreachable | unverified | not-observed`; image `present | absent | unverified | not-observed`. An unreachable daemon is an observation of the daemon and leaves the image `not-observed`: never held, never absent. `absent` needs the daemon's own "No such image". `sandbox` is null when no guest command was issued. No daemon start, pull or container.
- **Judge (`--judge none|<class:provider>` instead of `--profile`).** Owner `assessment-judge`, `binding.judge` = the selected tool or class, one item per agent CLI. The selected one is chosen by `instruments/judge/agent_cli.select_executable` (the provider's override, else PATH), the same call judging makes, and asked `--version` once in the judge's fence; no judging, authentication or prompt. Status `present`, `missing` (nothing selected or no such file), `inaccessible` (the file exists, its start was refused), `unverified` (nonzero exit, timeout or no version). Every other CLI is `unselected` and neither resolved nor started. An endpoint judge selects no CLI and is recorded by class, without its URL. An unknown selection exits 2.

**Sandbox image provisioning.** The profile never pulls (`pull_policy: never`); the pinned image must already be in the oracle's Docker daemon. `python -m os_organism.E3.assessment.instruments.sandbox.provision` (assessment world, from the lane root) pulls exactly the profile's digest into that daemon (`docker pull <image@digest>` via `wsl.exe -d <distro> --`) and verifies it with the same inspection as the snapshot fact (§8b); exit 0 = present. `--dry-run` prints both commands and runs nothing. Instructions: `instruments/sandbox/README.md`. The image is the stdlib-only `python` image.

**Tests, plans and dependency changes.** The Test Center owns how this world's tests are executed, admitted and planned (`<gepetto.devinfraRoot>/docs/quality/FACT_SHEET.md` §5 *Dependency worlds* and §4 package rule): evidence runs only as plan-bound `pytest_assessment` batches through `tools\lane-exec.ps1` (cwd and `PYTHONPATH` = lane root, the world interpreter launched by the root executor); a missing world venv or another Python major.minor is BLOCKED, another patch is not; root `full_pytest` ignores this tree, and a plan without a world batch covering it is refused; a moved world lock resolves per package through the plan's `lock_deltas` (an imported package selects every assessment-world Family; `pytest` or a plugin is `GLOBAL_TEST_INFRA_CHANGE`; unresolvable or no `lock_deltas` is GLOBAL); a new test file or moved import can move the consumer map `os_organism/E3/quality/catalog_consumers.json`. Assessment-side facts:
- **T0 inner loop by hand** (equivalent of the batch, not a declared command), from the lane root with `PYTHONPATH` = lane root: `.\os_organism\E3\assessment\.venv\Scripts\python.exe -m pytest os_organism/E3/assessment/tests -q`. It includes `tier_b` tests, which T1/T2 plans deselect (T3 only).
- **Families.** A change under `os_organism/E3/assessment/`, or to a root module this world executes (e.g. `EC/file_service/**`), selects `assessment.contracts` / `assessment.evaluation_pipeline`; either world contract file also triggers `cross.world_lock_parity`.
- **Dependency changes.** This world's `pyproject.toml`/`uv.lock`/`.python-version` change in the BL that needs it, on a Feature lane. A package shared with the root moves in both locks: the parity tripwire stays red until they agree.

**Sync.** `pwsh -NoProfile -File tools\Invoke-EnvironmentProvision.ps1 -RepoRoot <LaneRoot> -Action Provision -Worlds Assessment`, the only sync path (it runs `uv sync --locked --managed-python` in `os_organism/E3/assessment`; `setup.ps1` calls it; `tools/Invoke-EnvironmentProvision.FACT_SHEET.md`). No service window: nothing running holds this venv. The
`master.md` §6.6 rule to stop services before a sync concerns the root `.venv`.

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
| a CALIBRATION run or block read as a qualification | never: CALIBRATION is `role_qualification = INCOMPLETE` always and never rulable; budgets, selections and stop rules differ by mode (§3, §4) |
| broad Tool/Agent claim from one maintenance fixture | forbidden; coverage remains capability-specific |
| productive coding test execution assumed from assessor sandbox | forbidden; BL-156 gap remains |
| task carries no oracle, or one of the wrong shape | refuse to evaluate; never score against an absent or coerced oracle |


### Composed vLLM launch projection

A composed Subject states composition and container together under effective_launch_parameters. Container mounts record logical destinations with :ro and composition binds each mount key to a manifest digest. Placement resolves the matching host source keys while the Subject and its identity stay frozen. Placement container payloads remain available to historical Subjects. A composed Subject refuses those replacements, as well as malformed or incomplete source bindings. Handoff uses the completed EC candidate and refuses to update a composed profile from a legacy Subject. Rendering and resource decisions are local evidence pending verified assets and Device admission.
