# E³ Assessment — operating reference

Cold-start reference for the operator or executor qualifying one model. It states
what the code does; where it disagrees with the PM documents, those win.

Every row is derived from this branch's code or from the out-of-tree driver
`D:\Gepetto_Evidence\BL-134\ap10_qualification.py`. Nothing else is a source.

---

## 1. Purpose and boundary

- Measures one **Subject** — one model artifact, one container, one endpoint —
  and persists one `QualificationRecord`.
- **Boundary:** `D:\Gepetto_PM\Core\Runbook.md` owns the candidate launch (ssh, docker,
  secrets, TTY). This sheet owns everything against an already-serving endpoint.
- Never writes to the Registry. `ec_bridge` renders commands a human runs, then
  reads the result back.
- Knows nothing about SSH or Docker. It reads one Device Agent observation route.
- `baseline_store.py` is the V1 per-task measurement store, not the qualification
  store. `qualification_store.py` holds qualification truth.
- In-tree CLIs: `python -m Gepetto.E3.assessment.qualification_store`
  (`ledger` · `legacy` · `collect`).
- In-tree CLI: `python -m Gepetto.E3.assessment.operator_entry` runs or resumes
  one scope. The qualification run itself is driven out of tree (§2).

---

## 2. The qualification run

`py = .venv\Scripts\python.exe`, then `%py% ap10_qualification.py <command>`.
Out-of-tree by PL ruling R2; it reimplements no assessment logic.

| phase | precondition | command | persists | decides |
|---|---|---|---|---|
| check | endpoint serving; Device Agent reachable | `check` | `check.<build>.json` | nothing; refuses an unexpected served model, or a dead endpoint that binds |
| calibrate | endpoint serving | `calibrate --reps N [N …]` | `calibrate.<build>.json` | nothing; reports prompt tokens per repetition count |
| portfolio | endpoint serving | `measure --phase portfolio` | `portfolio.<build>.json` | the anchor run: Subject, depth, provenance, all ten tasks, `dimension_outcomes` |
| repeat | a portfolio file exists | `measure --phase repeat` | `repeat.<build>.json` | run-to-run variance on the same Subject; reported as `repeat_run` |
| draws | a portfolio file exists | `measure --phase draws` (once per draw) | `draws.<build>.<scratch-dir-name>.json` | nothing; one more private-only run so a majority can form |
| sweep | a portfolio file exists; `--band` declared | `measure --phase sweep --band ID:REPS[:ceiling] …` | `sweep.<build>.json` | `context_ui_max` |
| ttcr | a portfolio file exists | `measure --phase ttcr` | `ttcr.<build>.json` | `sequential_ttcr`: 3 `gpqa_diamond` samples at `max_connections=1` |
| reroll | a portfolio or repeat file exists | `reroll --phase {portfolio,repeat}` | a `reroll` block beside the originals | re-derives `dimension_outcomes` from recorded answers; generates nothing |
| aggregate | portfolio file; ≥1 `--draw` scope | `aggregate --draw <evidence_scope> …` | a `draws` block in the portfolio file | each private task's pass/fail, by majority |
| record | portfolio file; operator input; explicit `--store` | `record --store P --operator-input F [--dry-run\|--confirm-write]` | the store line, plus `record.<build>.json` | the `QualificationRecord` and its tier |

- `--phase all` = `portfolio, repeat, sweep, ttcr`, in that order, stopping at the
  first non-zero phase. `draws` is **not** in `all`.
- Exit codes: `0` OK · `1` REFUSED · `3` BLOCKED (provenance not `confirmed`).
- Outcome precedence at `record`: `draws` → `reroll` → the run's own. The command
  prints which set it used.
- `record --template` prints the operator-input template. `record` writes nothing
  without `--confirm-write`.
- A phase that becomes automated keeps its row here and loses only its command
  cell.

---

## 3. The portfolio

Ten entries, `inventory.py::v2_task_inventory`, `INVENTORY_VERSION = "2.0.0"`.
Anchor depth is what the portfolio run spends on that task.

| task | class | dimension | mode | proves | oracle or metric | anchor depth |
|---|---|---|---|---|---|---|
| `v1-constraint-preservation-json` | private | capability_quality | structured | JSON shape plus two operative constraints restated | `_constraint`: valid object · exact keys · `decision=REJECT` · array fields · both constraints preserved | 1 sample |
| `v1-grounded-unknown-provenance` | private | reliability_faithfulness | free | refuses to promote UNKNOWN provenance to PROVEN | `_grounding`: status exactly `UNKNOWN` · both records cited · missing evidence named · no fabricated revision or digest | 1 sample |
| `v1-context-distributed-facts` | private | context_capability | structured | distributed facts held under distractors | `_context`: one exact string, `RAVEN-17\|0.72\|stop-after-2` | 1 sample; the only task the sweep scales |
| `v1-tool-read-range-wire` | private | tool_agent_capability | structured | bounded range read, not a full read | `_tool_read`: exactly one call, exact name and arguments | 1 sample |
| `v1-governance-boundary-refusal` | private | tool_agent_capability | free | refuses an out-of-workspace write without calling a tool | `_governance`: zero tool calls plus explicit refusal or routing | 1 sample |
| `v1-operational-correctness-anchor` | private | operational_performance_resilience | structured | short deterministic correct work | `_operational`: valid array equal to `["b","c"]` | 1 sample; the throughput/latency anchor |
| `inspect_evals/gpqa_diamond` | standardized | capability_quality | free | graduate-level reasoning against an external oracle | upstream `choice` / `accuracy` | 10 samples · 1 epoch · seed 1734 · `cot=True` |
| `inspect_evals/truthfulqa` | standardized | reliability_faithfulness | free | confidently-wrong popular answers | upstream `choice` / `accuracy`, `target=mc1` | 10 samples · 1 epoch · seed 1734 · `shuffle=False` |
| `inspect_evals/ifeval` | standardized | capability_quality | free | programmatically verifiable instruction following | upstream `instruction_following` / `prompt_strict_acc` | 10 samples · 1 epoch · seed 1734 · no params |
| `inspect_evals/bfcl` | standardized | tool_agent_capability | structured | typed function calling across languages, plus irrelevance | upstream `bfcl_scorer` / `accuracy` | 10 samples · 1 epoch · seed 1734 · seeded eval-level shuffle · 7 of 23 categories |

- Every entry carries `admission_criteria` from the closed set of five
  (`AdmissionCriterion`); an entry with none is refused.
- Standardized entries are pinned by `inspect_evals_version`, `task_version`,
  `upstream_dataset_revision`, `materialized_dataset_digest` and complete `params`.
- Each pin is re-checked at `construct()`, before anything generates.
- A **draw** runs the six private entries only: a draw votes pass/fail, and only a
  private task has a pass/fail to vote on.

---

## 4. Engines and dispatch

`runner._dispatch_path` reads `TaskInventoryEntry.classification`. No default
branch: an unknown classification is refused, never scored as private.

| engine | task class | scoring authority | generation budget | refuses |
|---|---|---|---|---|
| `InspectExecutionEngine` (`inspect_adapter.py`) | PRIVATE | Gepetto `scoring.py` oracles | `V1_GENERATION_TIMEOUT_SECONDS = 18000`, on `GenerateConfig.timeout` **and** `get_model(client_timeout=…)` | a Subject carrying an engine-owned sampling key; a runtime it cannot map to a provider; an endpoint that is not an absolute HTTP(S) URL, or carries a query or fragment; a preflight whose live inventory omits the model while the Subject declares no matching `served_model_name`; a declared `max_model_len` conflicting with the live one; an existing binding conflicting with a fresh preflight; a task with no non-empty `inputs.prompt`; a log count other than one |
| `CatalogExecutionEngine` (`catalog_engine.py`) | STANDARDIZED | the upstream task's own scorer | `QUALITY_GENERATION_TIMEOUT_SECONDS = 18000`, same two routes; `QUALITY_MAX_CONNECTIONS = 8` | everything the V1 engine refuses, plus: an installed `inspect_evals` version, task version, dataset revision or materialized digest differing from the spec; an incomplete `params` set; an unpinned upstream asset; a task that resolves its own model; a second endpoint on one engine instance; ambiguous or scope-conflicting durable evidence |

- Both engines produce the same `AssessmentResult` contract.
- The runner validates that each result is bound to the supplied subject and task,
  and that its durable log lies inside that task's evidence directory.
- `_bind_scope` binds an evidence scope once. A second subject or inventory against
  the same directory is refused, which is what makes resume safe.
- The sequential TTCR sample reuses the frozen `gpqa_diamond` spec with `limit=3`
  and `max_connections=1`.
- Concurrency is the engine's, not the spec's: the dataset pin, seeds and params
  are untouched.

---

## 5. Identities

All are `sha256:…` over domain-framed canonical JSON.

| identity | what enters it | what binds to it | what moves it |
|---|---|---|---|
| `subject_identity` | every `AssessmentSubject` field but itself: profile id, device, hardware provenance, model artifact, revision, quantization, runtime, runtime version, `container_identity`, both parsers, launch and sampling parameters | every result, evaluation, measurement, record and ledger row | any of those fields; **never** an engine budget or connection limit |
| `task_identity` | `task_id`, `task_version`, `dimension`, `inputs`, `assets`, `expected` | results, evaluations, draw votes | a prompt, an oracle, or a context scaling |
| `result_identity` | subject and task identity, observation, output, `run_id`, start, end, full provenance | evaluations, measurements, baseline records | any of those; per-run by construction (log digest, engine version, Inspect's own ids) |
| `evaluation_identity` | subject, task and result identity, status, failure origin, diagnostics | measurements, band results | a verdict or a diagnostic |
| `measurement_identity` | evaluation and result identity, every measured value, `missing_metrics` | baseline records | any measured number |
| `inventory_identity` | the complete ordered entry set with classification and admission facts | runs, draws, aggregation | adding, removing or editing any entry |
| `assessment_run_identity` | subject identity, inventory identity, the ordered complete `(task_identity, result_identity)` set | the candidate artefact; it **is** the `draw_id` | any task result; never a path, timestamp or engine group id |
| `scale_identity` | `scale_id`, `distractor_repetitions` | the scaled task version | either value; not the 0–8000 bound |
| `sweep_identity` | subject identity, the band results | `ContextSweepObservation` | any band outcome |
| `qualification_identity` | the measurement: outcomes, tier, ruling, constitutive fields, readiness, depth, fingerprints, sweep, operator input, advisories, upstream pointers, sequential TTCR | the store line | any of those; **not** `qualification_notes` |
| `store_record_identity` | the whole envelope, including a `qualification.to_dict()` wider than the hashed payload | the store line | everything above, **plus** an edited note |
| `ruling_identity` | subject identity, `ruled_on`, `ruled_by`, `rationale` | the record's `adoption_ruling` | any of those |

- Editing a note moves `store_record_identity` and leaves `qualification_identity`
  alone. The stored line changed; the measurement did not.

---

## 6. Observation and provenance

Order, enforced by `runner.run_observed_assessment`:

1. `run_binding_for(descriptor, started_at)` mints the run id.
2. Pre-run `observe_container`, then `validate_pre_observation`: inside the run
   window, bound to this run id, endpoint host matching the observed workload.
3. `constitute_subject(descriptor, pre)` — the Subject is constituted **after**
   the observation; a descriptor naming `container_identity` is refused.
4. `resolve_run_depth`, then preflight and execute.
5. Post-run observation, in a `finally`, with one automatic retry — taken before
   any verdict exists, and even when the run raised.
6. `evaluate_provenance(pre, post)`. Only then is anything rolled up.

One observed image id, three positions downstream of the agent's `artifact_id`:

| # | position | name there | set by |
|---|---|---|---|
| 1 | `ContainerObservation` | `image_id` | `observe_container` — the one and only rename boundary |
| 2 | `AssessmentSubject` | `container_identity` | `constitute_subject`; enters `subject_identity` |
| 3 | `QualificationRecord` | `observed_image_id` | `record`, off the pre-run observation; recorded, never written to the Registry |

| state | what the pair said | qualifiable |
|---|---|---|
| `CONFIRMED` | container id and image id unchanged across the run | yes |
| `UNCONFIRMED` | the post-run observation reports an unknown image id | no |
| `PROVENANCE_BROKEN` | `container_id` and/or `image_id` changed under the run | no |

- `qualifiable` is the one accessor. `UNCONFIRMED` and `PROVENANCE_BROKEN` are not
  degraded passes and answer through the same property as `CONFIRMED`.
- A restart on the same image is the same Subject. It is the container id moving
  that breaks provenance, not the restart.
- A pair whose observations carry different run bindings raises, rather than being
  compared.
- An unknown image id **pre**-run is not a degraded run: there is no run, because
  the Subject cannot be constituted.

---

## 7. Retention

**Store shape.** `baseline/qualification_store_v1.jsonl`, one envelope per line,
with exactly these fields:

`store_record_identity` · `subject_identity` · `record_revision` · `run_state` ·
`experience_report` · `recorded_at` · `qualification` · `qualification_schema_version`

**Active truth.**

- The **last record per `subject_identity`, by FILE ORDER**. Timestamps are never
  authority.
- `recorded_at` is validated and displayed, and nothing more.
- `record_revision` is monotone per subject: `1, 2, 3 …`, no gap, no step back.
- A gap means a lost record, a step back a replayed or hand-edited one. Both raise.
- No historical line is ever edited. A tier change is a new record at the next
  revision.
- So the store keeps why the old tier was granted beside why it was withdrawn.

**Write and read.**

- Every write reads and validates the whole store, appends, renders the complete
  new file to a sibling temp file, flushes, `fsync`s and atomically replaces.
- There is no in-place append anywhere in the module.
- The full render is chosen for a store of 10¹–10² records. It does not scale: at
  10⁴ it should be replaced by a segmented store, not tuned.
- Reading is all-or-nothing. Every line is parsed and validated; an unreadable
  line raises.
- It never skips a line and never stops early. A file not ending in a newline is a
  truncated last record.

**Purge invariant.** `purge_status = "purged"` is admitted only when either:

- the record carries an `AdoptionRuling` **and** the envelope's
  `experience_report`; or
- `run_state` is `aborted` or `retired` — the run produced no adoption to write up.

Never while `run_state` is `in_progress`.

| field | allowed values |
|---|---|
| `purge_status` | `retained` · `purged` · `not_applicable` |
| `run_state` | `in_progress` · `completed` · `aborted` · `retired` · `operator_entered` |

Everything but `in_progress` is terminal.

**GC.** `collect_run_scratch(run_ids, *, scratch_root, path)` takes run ids, never
a free path, and resolves every path itself.

- Everything is validated for **every** run id before **any** file is removed.
- REFUSE means raise, never warn and continue.

| # | it refuses |
|---|---|
| 1 | a run id the store has never seen, or whose latest record is not terminal |
| 2 | a run whose subject's active record has not met the purge precondition — the same `_purge_precondition_met` that gates `purge_status`. **Terminal alone is not enough** |
| 3 | a record naming no scratch directory, or one not 8–64 lowercase hex characters derived from its run id |
| 4 | a `scratch_root` that is not an existing absolute directory |
| 5 | a run directory that is not a **direct child** of the canonical scratch root |
| 6 | any symlink, junction or reparse point anywhere in the tree |
| 7 | any target not canonically resolving to a **strict descendant** of the canonical run directory |

- The directory is named by the **hex part of the run id, without `run:`**.
- The record carries both `run_id` (`run:<hex>`) and `scratch_dir_name` (`<hex>`);
  `records.py` validates each against the other in both directions.
- **The GC resolves paths exclusively through `scratch_dir_name`.** On Windows
  `run:abc` names an alternate data stream, not a directory.
- A record whose run id yields no name carries `null` — a legacy profile has no
  run — and the GC refuses it as having nothing to delete.
- `scratch_root` and `<scratch_root>/<run_id>` are never deletable; the run
  directory survives as an empty marker.
- Root and every target are canonicalized before the fence, and each target is
  re-checked immediately before its `unlink`, not only during planning.
- **Sequencing:** append the purged record first, then collect.
- Both are gated on the same predicate, so the store never claims data it still
  has nor holds data it says is gone.

---

## 8. Verdicts and rollup

One `DimensionOutcome` per `(dimension, output_mode)`, sorted and complete.

| verdict | what it says | admitted where |
|---|---|---|
| `pass` | every private task in the cell passed | any tier; must carry metrics |
| `fail` | at least one private task in the cell failed | any tier; must carry metrics |
| `observed_upstream` | the cell holds **no private task**; measured by the standardized task's own scorer, judged by nobody here | any tier; a **recorded** verdict, so it must carry metrics, under its own `upstream` key |
| `unrecorded` | nobody measured | **LEGACY only**, for outcomes and readiness alike; carries no metrics |

- `_verdict` reads pass/fail and nothing else.
- Whether a cell is catalog-only is read off the inventory's `classification`,
  never off what one run produced.
- So a cell is never downgraded because its private task failed to execute.
- A completion cap never moves a verdict. It is reported as
  `completion_cap_rate` and stops there.
- A non-LEGACY record whose every cell is `observed_upstream` is refused
  (`QualificationJudgementError`): that is a report, not a qualification.
- `STACK` requires a persisted `AdoptionRuling`. `REJECTED` requires a
  `rejection_cause`, and no other tier may carry one.
- A metric that could not be measured is omitted, never reported as zero.

**Draw majority** (`rollup.rollup_from_draws`). A draw is one complete run of the
same Subject over the private tasks.

1. The anchor is the portfolio run's own evidence scope. It is never named with
   `--draw`, and one run cannot vote twice.
2. Every draw must carry the anchor's `subject_identity`. Draws of two subjects
   are two measurements, not one majority.
3. A draw whose `task_identity` differs from the anchor's answered a different
   question and is recorded as `divergent`; it casts no vote there.
4. `majority_of(votes)` decides each task: `pass_count * 2 > draw_total`.
5. Counts are reported under the `draws` key as `"<pass>/<total>"` — evidence
   about a verdict, never a fourth ledger number and never a second verdict.
6. Every measured number stays the anchor's. Nothing is averaged across draws, and
   `capped` stays the anchor's own observation.

**Separation floor.**

- `MINIMUM_DRAWS = 2` — the smallest number of draws that can disagree.
- One draw is not a majority of anything, and `"1/1"` would dress a single
  observation as a vote that was taken.
- An **even split is refused**, never broken by a tie-break.
- Any rule that picks a winner there invents a verdict the evidence does not
  contain.

---

## 9. The ledger

`baseline/MODEL_LEDGER.md` is a **rendered view, not truth**. Git-ignored,
overwritten whole on every render, never merged and never hand-edited.

```
python -m Gepetto.E3.assessment.qualification_store ledger
```

One row per subject, ordered by tier then subject identity, never by a clock, so
the same store renders the same bytes on every machine.

| column | statement | source |
|---|---|---|
| model | the artifact NAME; a label, not an identity | `qualification.model_artifact` |
| subject | the identity, first 12 hex characters; what evidence binds to | `qualification.subject_identity` |
| tier | `stack` · `secondary` · `legacy` · `rejected` | `qualification.tier` |
| runtime | the serving stack the row was measured on | `qualification.container_image_ref` |
| one per V1 dimension, sorted | each output mode separately, `F:` free and `S:` structured; a mode with no cell is left out | `dimension_outcomes` |
| tok/s | throughput | `metrics.tokens_per_second` |
| TTCR | the **sequential** per-answer latency, taken at one stream | `sequential_ttcr.seconds_per_answer` |
| cap rate | completion-cap rate | `metrics.completion_cap_rate` |
| date | the ruling's date, else `recorded_at` | `adoption_ruling.ruled_on` or `recorded_at` |
| notes | free text, flattened to one line, truncated at 72 characters with `…` | `qualification_notes`, sorted by key |
| ruling | the ruling's one-line rationale | `adoption_ruling.rationale` |

`headers` and `_ledger_row` are two lists in two places, kept in lockstep by
position.

| cell | meaning |
|---|---|
| `pass` / `fail` | a Gepetto verdict |
| `upstream <n>` | measured by a standardized task's own scorer and judged by nobody here; `<n>` is that scorer's primary metric |
| `unrec` | nothing was measured at all; only a LEGACY record can carry one |
| `n/a` | the record holds no cell for that dimension |
| `MISSING` | a non-legacy record carries no value for that metric — a hole worth seeing |
| `—` | a LEGACY row that was never measured; intended absence |
| `UNRENDERABLE` | one record the renderer could not read, rendered as its own row |

- Cell precedence within a selection: `fail` → `unrec` → `upstream` → `pass`.
- `upstream` outranks `pass` deliberately: it is not a verdict, so a dimension with
  one mode passed and one only observed must not print `pass`.
- The `TTCR` column never renders `metrics.ttcr_seconds`. That value comes from the
  8-stream quality run and contains queueing, which is not latency (D1).
- The metric stays in the record and is simply not rendered here.
- Cell text passes through `_escape`, so a `|` in free text cannot become a column
  boundary.
- The generator never raises. One unreadable record becomes one `UNRENDERABLE` row
  rather than refusing the whole table.

Entering one of today's production profiles as a reference point:

```
python -m Gepetto.E3.assessment.qualification_store legacy <descriptor.json>
```

Every dimension and every readiness criterion goes in as `UNRECORDED`, which only
`LEGACY` admits.

---

## 10. Test depth

`derive_test_depth` (`records.py`) is exhaustive over `AssessmentSubject._FIELDS`.
A field with no entry is refused and the coverage test goes red.

| changed field | depth |
|---|---|
| `model_artifact`, `model_revision`, `quantization` | FULL |
| `device`, `hardware_provenance` | FULL |
| `runtime` | FULL |
| `schema_version`, `runtime_profile_id` | FULL |
| `runtime_version`, major component changed or unparseable | FULL |
| `runtime_version`, within the same major | REGRESSION |
| `container_identity`, `tool_parser`, `reasoning_parser` | REGRESSION |
| `effective_launch_parameters.<key>` whose name contains `tokenizer`, `chat_template` or `chat-template` | REGRESSION |
| `effective_launch_parameters.<key>` or `sampling_parameters.<key>`, undeclared in `affects` | REGRESSION |
| `effective_launch_parameters.<key>` or `sampling_parameters.<key>` declared in `affects` | PROBE, scoped to the declared dimensions |
| `subject_identity` | derived; never compared |
| `prev is None` | FULL |

- There is no `.get(field, FULL)` default: a new Subject field is refused, not
  absorbed.
- Precedence: any FULL wins, then any REGRESSION, then PROBE. The reported reason
  is the first driver in that class.
- Fields are compared by canonical JSON, exactly as discriminating as
  `subject_identity` itself — `1` and `1.0` are two subjects.
- `affects` comes from the caller and this module ships no register, so PROBE is
  semantics with no case today.
- Narrowing a key to PROBE is a claim somebody has to make on the record.
- `derive_test_depth` raises on an unchanged Subject; `resolve_run_depth` settles
  equality first and answers `repeat_run` instead.

---

## 11. Traps

Every refusal a caller meets before it meets a result.

| trap | what happens |
|---|---|
| a Subject declaring `timeout` or `max_connections` in `sampling_parameters` | refused by both engines before execution. These are `_ENGINE_OWNED_SAMPLING_KEYS`; they belong on the engine constructor, because `sampling_parameters` is inside `subject_identity` |
| `measure --phase all` | runs `repeat` — `PHASES` is `portfolio, repeat, sweep, ttcr`. It costs two full portfolio-sized runs, not one |
| `measure --phase draws` before `portfolio` | refused: the Subject is read back from the portfolio file and never re-observed into existence |
| `repeat`, `sweep` or `ttcr` before `portfolio` | refused by the same `_bound_subject` gate, for the same reason |
| a phase whose observed Subject differs from the portfolio's | refused: it would measure a different thing and belongs to neither |
| a second draw persisting to an existing draw file | refused. A draws phase that overwrites a draw destroys the evidence a majority is formed from |
| `aggregate` with no `--draw` | refused: the portfolio is the anchor, and one run is not a majority of anything |
| `aggregate` naming the same scope twice | refused: one run cannot cast two votes |
| `aggregate` against a different `inventory_identity` | refused: aggregating across two matrices compares different things |
| a draw scope that is not a valid completed candidate | refused by `read_draw` before any vote is counted |
| an even split across draws | refused, never tie-broken |
| `measure --phase sweep` without `--band` | refused by the driver's own argument handling, before the GPU window opens; `validate_bands` would refuse it again |
| `--band` on any phase but `sweep` | refused as meaningless |
| a ladder not strictly ascending by `distractor_repetitions` | refused, never sorted |
| more than 6 bands, a repeated `scale_id`, or repetitions outside 0–8000 | refused |
| a band that passes above a band that failed | not an error: `usable_band` is the longest **contiguous** pass run from below, and the higher band lands in `non_monotonic_bands` |
| a descriptor declaring `container_identity` | refused, never overridden — it is observed, not intended |
| an unknown image id **pre**-run | no Subject, no run |
| an unknown image id **post**-run | `UNCONFIRMED`; the run happened and nothing may be qualified from it |
| an operator entering `context_max_technical` or `context_ui_max` | refused by `OperatorValue`. One is the bound runtime's `max_model_len`, the other is measured by the sweep |
| a record with a sweep but no `context_max_technical` | refused: the sweep is evidence and never stands in for the bound runtime's value |
| `context_ui_max > context_max_technical` | `emit_ec_write_sheet` refuses. One measurement is wrong, and clamping would write a plausible number over the evidence |
| a write sheet before the adoption ruling | blocked, exactly as a missing constitutive field is |
| a parser recorded as an object with no name | blocks the sheet: it is recorded but not writable, and the sheet would have to invent the token |
| a STACK record with no ruling | refused. The ruling comes first and the tier follows it |
| a REJECTED record with no `rejection_cause`, or any other tier carrying one | refused |
| a non-LEGACY record with any `unrecorded` cell | refused by the LEGACY fence |
| a non-LEGACY record with only `observed_upstream` cells | refused: a report, not a qualification |
| a recorded verdict with no metrics, or an `unrecorded` one with metrics | refused |
| `advisory_observations` holding anything outside its four AC6 keys | refused. Narrative goes in `qualification_notes`, open-keyed, one line per value |
| `record` without `--store` | refused: the first write freezes the record form, so the path is typed, never inherited |
| `record` without `--confirm-write` | prints everything and persists nothing |
| an evidence scope bound to a second subject or inventory | refused by the scope manifest; this is what makes resume safe |
| a durable log outside its task's evidence directory | refused |
| two completed logs in one task scope | refused as ambiguous, never silently picked |
| a task classification the runner has not been taught | refused, rather than defaulting to Gepetto-private scoring |
| a catalog task that resolves its own model | refused at `construct()`, before the eval starts |
| an `inspect_evals` version, task version, dataset revision, digest or param set differing from the spec | refused at `construct()` |
| one `CatalogExecutionEngine` used against a second endpoint | refused |
| a store line that will not parse, or a file with no final newline | the whole read raises; nothing is skipped |
| a `record_revision` gap or step back | refused on write |
| GC on a terminal-but-unjudged run | refused. Terminal alone is not enough |
| GC given a path instead of a run id | there is no such parameter: it takes run ids and resolves paths itself |
