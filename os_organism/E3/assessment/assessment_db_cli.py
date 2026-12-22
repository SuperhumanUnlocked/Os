"""The E3 Assessment operator CLI: `qualify`, `judge`, `judge-sanity`, `publish`, `rule`, `handoff`, `ledger`,
`context-sweep`, `derive`, `benchmark`, `disposition`, `retire`, `status`, `migrate`, `snapshot`.

    python -m os_organism.E3.assessment.assessment_db_cli qualify --subject SUBJECT.json \\
        --endpoint URL --scope EVIDENCE_SCOPE --intent NEW|UPDATE|REQUALIFY \\
        [--runner-mode NORMAL|CALIBRATION [--stages NAME[,NAME...] | --tasks ID[,ID...]|@FILE]
         [--reasoning-effort xhigh|medium|low] [--preserve-thinking true|false] [--max-tokens N]] \\
        [--baseline BENCHMARK] [--agent-url URL --workload NAME [--trial TRIAL.json]] [--api-key-env VAR] \\
        [--judge SPEC --judge-model ID | --no-judge] \\
        [--disposition VALUE [--disposition-rationale TEXT]] [--no-prompt] [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli judge --scope EVIDENCE_SCOPE --judge SPEC \\
        --judge-model ID [--rubric NAME@VERSION] [--adjudicate] [--judge-timeout S] \\
        [--judge-credential-env VAR] [--judge-revision REV] [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli publish --scope EVIDENCE_SCOPE [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli rule (--run RUN | --benchmark BENCHMARK) --by NAME \\
        --rationale TEXT [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli handoff --ruling ID --placement FILE \\
        --registry REGISTRY_DB --governance GOVERNANCE_DB [--db PATH] [--apply]
    python -m os_organism.E3.assessment.assessment_db_cli ledger (--run RUN | --subject SUBJECT) [--json] \\
        [--operational] [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli context-sweep --subject SUBJECT.json --bands BANDS.json \\
        --endpoint URL --out DIR [--band-deadline S] [--api-key-env VAR]
    python -m os_organism.E3.assessment.assessment_db_cli judge-sanity --judge SPEC --judge-model ID --out DIR \\
        [--record-raw] [--judge-timeout S] [--judge-credential-env VAR] [--judge-revision REV]
    python -m os_organism.E3.assessment.assessment_db_cli derive --subject-identity ID [--dry-run] [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli benchmark (--identity ID | --list) [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli disposition --run RUN --set ADOPT|DELETE|DEFER --by NAME \\
        --rationale TEXT [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli retire [--apply] [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli status|migrate [--db PATH]
    python -m os_organism.E3.assessment.assessment_db_cli snapshot [--dest DIR] [--db PATH]

The complete command reference (outputs, refusals, exit codes) is `FACT_SHEET.md` §8a.

`qualify` is THE current qualification path. It runs one Method-v2
Fast Qualification, then publishes the terminated scope into the store. The V1
entry, runner and stores are retired; their JSONL files are a frozen archive.
`--intent` is required and recorded with the run. A NORMAL NEW run executes the
STANDARD screen; a NORMAL UPDATE run the canary pack `update-pack-v1` against
`--baseline` (no qualification until its divergence outcome); REQUALIFY runs the
same pack, NORMAL only. After the Cost Probe the projected expected wall is printed to stderr,
marked ESTIMATE, beside the budget ceiling. `--runner-mode CALIBRATION` runs every stage after PRETEST to
the end without a role verdict (`method_v2.RunnerMode`); such a run is never
rulable. `--stages` (CALIBRATION only) runs one block of
stages: PRETEST first, then the named stages in plan order; an unknown,
repeated or empty name, or `--stages` without CALIBRATION, is refused before
anything is read or run (stderr names the `StageSelectionRefusal`, exit 2).
Each block is its own scope and its own INCOMPLETE run. `--tasks` (CALIBRATION
only) selects items instead: their stages run, PRETEST
first and whole, and inside them only the named items; an unknown, repeated or
PRETEST id, or `--tasks` with `--stages`, is refused before anything is read or run.
`--reasoning-effort`, `--preserve-thinking` and `--max-tokens` are the typed
calibration overrides (CALIBRATION only; `--max-tokens` must fit the Subject's
`max_model_len`); they apply to every selected non-PRETEST request, are recorded
in `run_conditions.overrides`, and mark the run `CALIBRATION_OVERRIDE`: never
qualification, role or handoff truth. A repeat is a separate scope.

`judge` is the judge pass (`instruments/judge/scope_pass.py`): run ->
judge -> publish. It judges every row of one terminated, unpublished scope whose
task declares a rubric and writes `judge_json` into the summary row and the
row's `result.json`. It refuses a scope the store already holds and a second
Judge unless `--adjudicate`. `--judge` is `agent-cli:claude-code`,
`agent-cli:codex` (adjudication only), `local-endpoint:URL` or `cloud-api:URL`.
`qualify --judge ... --judge-model ...` runs the same pass between its run and
its publish. A `qualify` whose stages declare Judge rubrics (reasoning, coding,
repository-maintenance) is refused before anything runs without a Judge
(`JUDGE_REQUIRED`, exit 2); `--no-judge` runs and
publishes them NOT_JUDGED on purpose.

`judge-sanity` judges the six frozen sanity cases once and writes the record
(and with `--record-raw` every CLI call's stdout/stderr/exit) to `--out` only,
never to the store (`instruments/judge/sanity.py`).

`rule` records a named human adoption ruling on one recorded run, or with
`--benchmark` on a CURRENT, QUALIFIED benchmark of the current method revision.
It refuses a run that is absent, was taken under another method plan, or did not
end COMPLETE / PASS / QUALIFIED (`assessment_db.rule_on_run`). It writes nothing to
EC.

`handoff` carries one ruling to EC (`ec_handoff`). Without `--apply` it prints
the planned action (CREATE / UPDATE / UNCHANGED) that EC's own `intake` and
`intake-update` decide on scratch copies of `--registry`, `--governance` and the
store, and writes nothing.
With `--apply` a CREATE goes through EC's `intake`, an UPDATE through EC's
`intake-update`, both on `--registry`, and is recorded in the store; UNCHANGED
writes nothing.
`--registry` and `--governance` have no default, so a productive database is
only ever named. Each integration note of the ruled run is
printed on stderr as a warning; the handoff proceeds and the exit code is unchanged.

`ledger` is read-only: the per-observation cost/evidence ledger of one run or of
every run of one Subject (`ledger.py`), as a table or `--json`.
It is a non-authoritative projection of the store, never an evidence artefact.
`--operational` shows the OP1 measures of the same runs instead (`operational.py`):
per stage wall, throughput, TTFT, deadline hits, failure classes
and consumption of the reference budget, derived from the stored rows.

`context-sweep` is the Context escalation (`context_sweep.py`): it
walks the declared band ladder (`--bands`, a JSON list of `{scale_id,
distractor_repetitions, ceiling?}`) through the method process wall, one
`--band-deadline` per band, and writes its record under `--out` (refusing an
existing one). Never the store.

This is the only module that knows the canonical database location. The store
API (`assessment_db`) takes the path as a required argument, so nothing below
this entry point can fall back to it. `--db` points every command elsewhere.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | ok. For `publish`/`qualify`: recorded or already recorded, whatever the qualification outcome (the outcome is in the JSON). For `rule`: the ruling is recorded. For `handoff`: planned, applied, or UNCHANGED. |
| 1 | refused: a productive path without a proven release source (stderr names the `SourceRefusal`); store not OK; migration, snapshot or publish failed. For `judge`: the scope is incomplete, inconsistent or published, a row is already judged without `--adjudicate`, or an adjudication has no reference judgement or repeats its Judge (stderr names the `JudgePassRefusal`). For `judge-sanity`: the record already exists. For `ledger`: no recorded run (or no run of that Subject). For `qualify`, a publish refusal keeps the scope, which can be retried with `publish`. For `rule`: the run is absent, not current or not qualifying. For `handoff`: no ruling, projection or EC refusal (including an identity change), or a missing Registry (stderr names the `HandoffFailure`). |
| 2 | usage: a bad `--judge`/`--judge-model`/`--rubric`, a self-judging Judge, an adjudication-only Judge without `--adjudicate`, bad arguments, an endpoint or agent URL with userinfo, an invalid `OS_ORGANISM_ASSESSMENT_ORACLE_*` value, an unreadable or invalid Subject or placement file, a named API-key variable that is unset, an empty `--by`/multi-line `--rationale`, or a refused `--intent` (stderr names the `IntentRefusal`; nothing ran or was published). |
| 3 | `qualify` only: the run did not terminate (no summary), so nothing was published. |

**`qualify` disposition.** After the final JSON a TTY is asked `disposition? [ADOPT/DELETE/DEFER/later]` (`later` = OPEN) and, for a value, one rationale line; `--disposition VALUE [--disposition-rationale TEXT]` sets it without asking, `--no-prompt` never asks. `decided_by` is the OS account (`USERNAME`/`USER`). It writes through `set_disposition`, like `disposition`, and reports on stderr; a refused disposition is a warning (the run is published and stays OPEN), never a changed exit code. A scripted `--disposition ADOPT|DELETE|DEFER` without its rationale is usage (2) before the run.

**Productive source origin.** Before anything else -- the
migration on first use included -- a command any of whose paths (`source_targets`:
store, scope, output, snapshot destination, Registry, governance) lies on a
productive state root must prove it runs the active release in a conforming
environment (`provenance_snapshot.require_release_source`), else it is refused
with exit 1 and `refused: <SourceRefusal>: ...`, nothing written. A proven run
says so on one stderr line and binds every EC child of a handoff to that
release. A command on development paths only runs unchanged.

**Migrate on first use (lane stores).** `qualify`, `publish`, `rule`, `handoff --apply`, `ledger`, `snapshot`, `derive`, `benchmark`, `disposition` and `retire` first apply pending migrations when the store's schema is behind the code (`assessment_db.migrate`, pre-migration snapshot as ever) and say so on one stderr line. A `handoff` without `--apply` never migrates: a store behind the code refuses with `NEEDS_MIGRATION` (exit 1). A missing store is still refused; `status` only reports; `migrate` stays the explicit form.

**A productive store is migrated only by a release.** On a store under a productive state root every store command and `migrate` read its pending work from a byte copy (the live store is not opened): pending migrations refuse with `<command> | REFUSED | RELEASE_MIGRATION_REQUIRED | <path> pending migrations NNN; ... os.cmd release <tag> ...` (exit 1, nothing written), no pending work carries on. A missing productive store refuses `STORE_MISSING` with the instruction to restore a named snapshot (Assessment has no recovery arm).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY

from . import assessment_db
from .contracts import AssessmentSubject, ContractError
from .ec_handoff import HandoffError, handoff
from .instruments.judge.outcome import JudgeError
from .instruments.judge.scope_pass import (
    JudgePassError,
    JudgePassRefusal,
    assessed_subject,
    judge_scope,
)
from .instruments.judge.selection import JudgeSpec, parse_judge_spec
from .method_v2 import RunnerMode, intent_refusal, plan_identity
from .method_v2_publish import PublishError, publish_method_v2_run
from .method_v2_runner import (
    QualificationReadySubject,
    refuse_userinfo,
    run_method_v2,
    task_catalog,
)
from .method_v2_screen import METHOD_REVISION, SELECTIONS, selection_for
from .method_v2_selection import (
    StageSelectionError,
    parse_stage_list,
    parse_task_list,
    select_overrides,
    select_stages,
    select_tasks,
    stage_names,
)
from .oracle_runtime import OracleConfigError, resolve_oracle_runtime
from .subject_probe import DeviceAgentTarget


def canonical_db_path() -> Path:
    """The canonical store: the assessment DbSpec on the configured state root.

    Resolved on use, never at import, so importing the CLI reads no config and a
    test can redirect the state root first. `--db` still overrides it.
    """
    return DEFAULT_DB_REGISTRY["assessment"].db_path


def __getattr__(name: str):
    # PEP 562: `CANONICAL_DB_PATH` stays a readable module name, resolved lazily.
    if name == "CANONICAL_DB_PATH":
        return canonical_db_path()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_RUN_FAILED = 0, 1, 2, 3
_SUBJECT_INPUT_FIELDS = frozenset({
    "subject", "readiness_evidence", "frozen_confirmation", "calibration_completed",
    "calibration_evidence",
})


class _UsageError(ValueError):
    pass


def read_subject_input(path: Path) -> QualificationReadySubject:
    """The `qualify --subject` file: one JSON object, closed keys, no secrets.

    `subject` holds the `AssessmentSubject` fields. Without `subject_identity`
    they go through `create`; with it (and `schema_version`) through
    `from_dict`, which verifies the identity. `readiness_evidence` is a
    non-empty list of references. `frozen_confirmation`, `calibration_completed`
    and `calibration_evidence` are as on `QualificationReadySubject`.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _UsageError(f"cannot read Subject file {path}: {error}") from error
    if not isinstance(data, dict) or not {"subject", "readiness_evidence"} <= set(data) <= _SUBJECT_INPUT_FIELDS:
        raise _UsageError(f"Subject file must be an object with keys {sorted(_SUBJECT_INPUT_FIELDS)}, "
                          "requiring subject and readiness_evidence")
    try:
        values = data["subject"]
        if not isinstance(values, dict):
            raise ContractError("subject must be an object")
        subject = (AssessmentSubject.from_dict(values) if "subject_identity" in values
                   else AssessmentSubject.create(**values))
        lists = {key: data.get(key, []) for key in ("readiness_evidence", "calibration_evidence")}
        if any(not isinstance(value, list) for value in lists.values()):
            raise ContractError("readiness_evidence and calibration_evidence must be lists")
        return QualificationReadySubject(
            subject=subject,
            readiness_evidence=tuple(lists["readiness_evidence"]),
            frozen_confirmation=data.get("frozen_confirmation", False),
            calibration_completed=data.get("calibration_completed", False),
            calibration_evidence=tuple(lists["calibration_evidence"]),
        )
    except (ContractError, TypeError) as error:
        raise _UsageError(f"invalid Subject file {path}: {error}") from error


def _status(args) -> int:
    current = assessment_db.status(args.db)
    print(json.dumps({
        "db_path": str(current.db_path),
        "state": current.state.value,
        "current_version": current.current_version,
        "expected_version": current.expected_version,
        "detail": current.detail,
    }, indent=2, sort_keys=True))
    return EXIT_OK if current.ok else EXIT_REFUSED


def _migrate(args) -> int:
    applied = assessment_db.migrate(args.db)
    print(f"applied {applied}" if applied else "up to date")
    return _status(args)


def _ledger(args) -> int:
    from . import ledger

    if args.run is not None:
        ledgers = [ledger.run_ledger(args.db, args.run)]
    else:
        ledgers = ledger.subject_ledger(args.db, args.subject)
        if not ledgers:
            raise assessment_db.AssessmentStoreError(f"no recorded run of Subject {args.subject!r}")
    if args.operational:
        # OP1: the derived operational measures of the same runs, read-only.
        views = [ledger.operational_view(args.db, item["run_identity"]) for item in ledgers]
        if args.json:
            print(json.dumps(views[0] if args.run is not None else views, indent=2, sort_keys=True))
        else:
            from .operational import render_operational
            print("\n\n".join(render_operational(view) for view in views))
        return EXIT_OK
    if args.json:
        print(json.dumps(ledgers[0] if args.run is not None else ledgers, indent=2, sort_keys=True))
    else:
        print("\n\n".join(ledger.render(item) for item in ledgers))
    return EXIT_OK


def _context_sweep(args) -> int:
    """The Context escalation: the band ladder through the method process wall; the record to --out."""
    from .context_sweep import AssessmentSweepError, context_bands, run_context_sweep

    try:
        refuse_userinfo(args.endpoint, field="--endpoint")
    except ContractError as error:
        raise _UsageError(str(error)) from error
    ready = read_subject_input(args.subject)
    try:
        declared = json.loads(args.bands.read_text(encoding="utf-8"))
        bands = context_bands(declared)
    except (OSError, ValueError, AssessmentSweepError) as error:
        raise _UsageError(f"--bands: {error}") from error
    if args.band_deadline <= 0:
        raise _UsageError("--band-deadline must be positive seconds")
    api_key = None
    if args.api_key_env is not None:
        api_key = os.environ.get(args.api_key_env)
        if not api_key:
            raise _UsageError(f"environment variable {args.api_key_env} is not set")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = args.out.resolve()
    record_path = out / f"context-sweep-{stamp}.json"
    if record_path.exists() or (out / stamp).exists():
        print(f"refused: {record_path} already exists", file=sys.stderr)
        return EXIT_REFUSED
    observation = run_context_sweep(subject=ready.subject, bands=bands, endpoint=args.endpoint,
                                    evidence_root=out / stamp, api_key=api_key,
                                    band_deadline_seconds=args.band_deadline)
    record = {"schema": "context-sweep-record", "schema_version": 1, "endpoint": args.endpoint,
              "engine": "MethodExecutionEngine", "band_deadline_seconds": args.band_deadline,
              "bands_declared": declared, "evidence_root": stamp, "store": "never",
              "observation": observation.to_dict()}
    out.mkdir(parents=True, exist_ok=True)
    with record_path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(record, stream, indent=2, sort_keys=True)
        stream.write("\n")
    usable = observation.usable_band
    print(json.dumps({"record": str(record_path), "sweep_identity": observation.sweep_identity,
                      "usable_band": None if usable is None else usable.scale_id,
                      "context_ui_max": observation.context_ui_max,
                      "non_monotonic_bands": list(observation.non_monotonic_bands),
                      "bands": {band.scale_id: band.outcome.value for band in observation.bands}},
                     indent=2, sort_keys=True))
    return EXIT_OK


def _snapshot(args) -> int:
    print(assessment_db.snapshot(args.db, dest_dir=args.dest))
    return EXIT_OK


#: What `qualify` may set at its end; `later` leaves the run OPEN.
DISPOSITION_CHOICES = tuple(item.value for item in assessment_db.RunDisposition)
DISPOSITION_LATER = "later"


def _operator() -> str:
    """`decided_by` when the operator names nobody: the OS account."""
    return os.environ.get("USERNAME") or os.environ.get("USER") or "operator"


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _check_disposition_args(args) -> None:
    """Refused before the run, not after it: a scripted disposition needs its rationale up front."""
    if (args.disposition in DISPOSITION_CHOICES and not args.disposition_rationale
            and (args.no_prompt or not _interactive())):
        raise _UsageError("--disposition needs --disposition-rationale when nobody can be asked")
    if args.disposition_rationale is not None and args.disposition in (None, DISPOSITION_LATER):
        raise _UsageError("--disposition-rationale belongs to --disposition ADOPT|DELETE|DEFER")


def _dispose(args, run_identity: str) -> None:
    """After the final JSON: the stated disposition, or (TTY, no --no-prompt) one question. Writes
    through `set_disposition`, the store function the `disposition` command uses."""
    choice = args.disposition
    if choice is None:
        if args.no_prompt or not _interactive():
            return
        answer = input(f"disposition? [{'/'.join(DISPOSITION_CHOICES)}/{DISPOSITION_LATER}] ").strip()
        choice = answer.upper() if answer.upper() in DISPOSITION_CHOICES else DISPOSITION_LATER
    if choice == DISPOSITION_LATER:
        print(json.dumps({"run_identity": run_identity, "disposition": "OPEN"}), file=sys.stderr)
        return
    rationale = args.disposition_rationale or input("rationale (one line): ").strip()
    try:
        outcome = assessment_db.set_disposition(args.db, run_identity, choice, decided_by=_operator(),
                                                rationale=rationale, decided_at=_now())
    except (ContractError, assessment_db.AssessmentStoreError) as error:
        # The run is published; a refused disposition leaves it OPEN for the `disposition` command.
        print(f"warning: disposition not set ({error}); the run stays OPEN", file=sys.stderr)
        return
    print(json.dumps({"run_identity": run_identity, "disposition": choice, "outcome": outcome.value}),
          file=sys.stderr)


def _print_publication(result, summary=None, extra=None) -> None:
    payload = {
        "outcome": result.outcome.value,
        "run_identity": result.run_identity,
        "qualification_identity": result.qualification_identity,
        "integration_notes": [note.to_dict() for note in result.integration_notes],
    }
    if summary is not None:
        payload |= {key: summary[key] for key in ("assessment_intent", "runner_mode", "workload_suitability",
                                                  "role_qualification", "termination", "stages_selected",
                                                  "escalation")
                    if key in summary}
    print(json.dumps(payload | (extra or {}), indent=2, sort_keys=True))


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _baseline(args, subject) -> dict | None:
    """A NORMAL UPDATE compares against one same-method baseline benchmark (D4)
    of the same model lineage as `subject` (`BASELINE_LINEAGE_MISMATCH`)."""
    from .benchmark import check_baseline, check_lineage

    if args.intent == "REQUALIFY" and args.runner_mode != RunnerMode.NORMAL.value:
        raise _UsageError("REQUALIFY runs NORMAL only")
    update = args.intent == "UPDATE" and args.runner_mode == RunnerMode.NORMAL.value
    if args.baseline is None:
        if update:
            raise _UsageError("UPDATE_NEEDS_BASELINE: a NORMAL UPDATE run compares against --baseline BENCHMARK")
        return None
    if not update:
        raise _UsageError("--baseline belongs to a NORMAL UPDATE run only")
    current = assessment_db.status(args.db)
    baseline = assessment_db.read_benchmark(args.db, args.baseline) if current.ok else None
    if baseline is None:
        raise _UsageError(f"no benchmark {args.baseline} in the store")
    try:
        check_baseline(baseline, intent=args.intent, runner_mode=args.runner_mode)
        check_lineage(assessment_db.read_subject(args.db, baseline["subject_identity"]), subject)
    except ContractError as error:
        raise _UsageError(str(error)) from error
    return baseline


def _record_outcome(args, summary: dict, baseline: dict | None) -> dict:
    """NEW leaves its benchmark and qualification; UPDATE its divergence outcome
    (and, when CONSISTENT, the candidate benchmark that would replace the baseline once ADOPTed)."""
    from . import benchmark as bench
    from .method_v2_summary import read_summary

    if summary.get("runner_mode") != RunnerMode.NORMAL.value:
        return {}
    written = read_summary(args.scope)
    run_identity = written["run_id"]
    if written.get("assessment_intent") in ("NEW", "REQUALIFY"):
        # A later benchmark of the same Subject and revision succeeds the chain's head.
        head = assessment_db.benchmark_head(args.db, written["subject_identity"], written["method_revision"])
        build = bench.direct_benchmark if written["assessment_intent"] == "NEW" else bench.requalification_benchmark
        payload, missing = build(args.scope, run_identity=run_identity, predecessor=head)
        if payload is None:
            return {"benchmark": None, "benchmark_missing_rows": missing}
        outcome = assessment_db.record_benchmark(args.db, payload, recorded_at=_now())
        return {"benchmark": {"benchmark_identity": payload["benchmark_identity"], "recorded": outcome.value,
                              "qualification_evidence_mode": payload["qualification_evidence_mode"],
                              "role_qualification": payload["role_qualification"],
                              "role_suitability_class": payload["role_suitability_class"],
                              "ambiguities": payload["ambiguities"]}}
    divergence = written.get("divergence") or {}
    extra = {"divergence": {key: divergence.get(key) for key in (
        "status", "outcome", "divergence_direction", "baseline", "gate_flips", "row_flips", "operational_deltas")}}
    if divergence.get("outcome") == bench.DivergenceOutcome.CONSISTENT and baseline is not None:
        payload = bench.update_benchmark(args.scope, run_identity=run_identity, baseline=baseline)
        outcome = assessment_db.record_benchmark(args.db, payload, recorded_at=_now())
        extra["candidate_benchmark"] = {"benchmark_identity": payload["benchmark_identity"],
                                        "recorded": outcome.value, "predecessor": payload["predecessor"],
                                        "state": "CANDIDATE until the run is ADOPTed"}
    return extra


def _derive(args) -> int:
    """A benchmark from the latest compatible evidence per row."""
    from .derivation import derive

    try:
        result = derive(args.db, args.subject_identity)
    except ContractError as error:
        raise _UsageError(str(error)) from error
    benchmark = result["benchmark"]
    payload = {"status": result["status"], "missing": result["missing"], "escalation": result["escalation"],
               "runs": result["runs"], "rows": [{k: row[k] for k in ("task_id", "samples", "source")}
                                                for row in result["rows"]]}
    if benchmark is not None:
        payload["benchmark"] = {key: benchmark[key] for key in (
            "benchmark_identity", "subject_identity", "method_revision", "qualification_evidence_mode",
            "evidence_as_of", "gate", "role_suitability_class", "role_qualification", "ambiguities",
            "operational", "source_digest")}
        if not args.dry_run:
            payload["recorded"] = assessment_db.record_benchmark(args.db, benchmark, recorded_at=_now()).value
    print(json.dumps(payload, indent=2, sort_keys=True))
    return EXIT_OK if benchmark is not None else EXIT_REFUSED


def _benchmark(args) -> int:
    if args.identity is not None:
        payload = assessment_db.read_benchmark(args.db, args.identity)
        if payload is None:
            raise _UsageError(f"no benchmark {args.identity}")
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(json.dumps(assessment_db.list_benchmarks(args.db), indent=2, sort_keys=True))
    return EXIT_OK


def _disposition(args) -> int:
    """ADOPT, DELETE or DEFER one recorded run (no row = OPEN)."""
    try:
        outcome = assessment_db.set_disposition(args.db, args.run, args.set, decided_by=args.by,
                                                rationale=args.rationale, decided_at=_now())
    except ContractError as error:
        raise _UsageError(str(error)) from error
    _refresh_candidates(args)
    print(json.dumps({"run_identity": args.run, "disposition": args.set, "outcome": outcome.value}, indent=2))
    return EXIT_OK


def _retire(args) -> int:
    """The retention plan; `--apply` deletes the planned detail evidence."""
    from .retention import apply_retirement, plan_retirement

    plan = plan_retirement(args.db)
    if not args.apply:
        print(json.dumps({"mode": "DRY_RUN", "plan": plan}, indent=2, sort_keys=True))
        return EXIT_OK
    print(json.dumps({"mode": "APPLY", "applied": apply_retirement(args.db, plan, retired_at=_now())},
                     indent=2, sort_keys=True))
    return EXIT_OK


def _judge_spec(args) -> JudgeSpec | None:
    if args.judge is None and args.judge_model is None:
        return None
    try:
        return parse_judge_spec(args.judge, args.judge_model, timeout=args.judge_timeout,
                                credential_env=args.judge_credential_env, revision=args.judge_revision)
    except JudgeError as error:
        raise _UsageError(str(error)) from error


def _plan_tasks() -> dict:
    """Every task a Method-v2 run executes, by identity: where a rubric is declared."""
    from .method_v2 import cost_probe_task
    from .method_v2_runner import _instruments

    tasks = [task for group in _instruments() for task in group] + [cost_probe_task()]
    return {task.task_identity: task for task in tasks}


#: `qualify`'s typed refusal of a judged run without a Judge.
JUDGE_REQUIRED = "JUDGE_REQUIRED"


def _judged_stages(stages, tasks=None) -> list[str]:
    """The stages a run executes (`stages` None: every stage) whose run tasks declare a Judge rubric.

    `tasks` limits a stage to its selected items; PRETEST always runs whole.
    """
    from .method_v2 import execution_contract
    from .method_v2_runner import _instruments

    names = [stage["instrument"] for stage in execution_contract()["stages"]]
    return [name for name, group in zip(names, _instruments(), strict=True)
            if (stages is None or name in stages) and any(
                task.assets.get("judge_rubric") for task in group
                if tasks is None or name == "pretest" or task.task_id in tasks)]


def _run_judge_pass(args, spec: JudgeSpec, *, adjudicate: bool = False, rubric: str | None = None) -> dict:
    try:
        # The pass itself refreshes every Judge overlay (reasoning, coding, faithfulness).
        return judge_scope(args.scope, spec, tasks=_plan_tasks(), adjudicate=adjudicate, rubric=rubric,
                           published=lambda run_id: assessment_db.read_run(args.db, run_id) is not None).to_dict()
    except JudgePassError as error:
        if error.kind is JudgePassRefusal.ADJUDICATION_ONLY:
            raise _UsageError(str(error)) from error
        raise
    except (JudgeError, ValueError) as error:
        raise _UsageError(str(error)) from error


def _judge(args) -> int:
    print(json.dumps(_run_judge_pass(args, _judge_spec(args), adjudicate=args.adjudicate, rubric=args.rubric),
                     indent=2, sort_keys=True))
    return EXIT_OK


def _judge_sanity(args) -> int:
    from .instruments.judge.sanity import run_sanity

    try:
        path, record = run_sanity(_judge_spec(args), args.out, record_raw=args.record_raw)
    except JudgeError as error:
        raise _UsageError(str(error)) from error
    except FileExistsError as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    print(json.dumps({"record": str(path), "status": record["status"], "agreement": record["agreement"],
                      "judge_identities": record["judge_identities"],
                      "cases": {item["case_id"]: [item["expected"], item["verdict"], item["confidence"]]
                                for item in record["cases"]}}, indent=2, sort_keys=True))
    return EXIT_OK


def _publish(args) -> int:
    published = publish_method_v2_run(evidence_scope=args.scope, db_path=args.db)
    _refresh_candidates(args)
    _print_publication(published)
    return EXIT_OK


def _rule(args) -> int:
    now = datetime.now(timezone.utc).isoformat()
    try:
        if args.benchmark is not None:
            # The Subject and qualification come from the benchmark.
            ruling, outcome = assessment_db.rule_on_benchmark(
                args.db, args.benchmark, ruled_by=args.by, rationale=args.rationale, ruled_on=now,
                method_revision=METHOD_REVISION)
            bound = {"benchmark_identity": args.benchmark}
        else:
            ruling, outcome = assessment_db.rule_on_run(
                args.db, args.run, ruled_by=args.by, rationale=args.rationale, ruled_on=now,
                method_plan_identity=plan_identity())
            bound = {"run_identity": args.run}
    except ContractError as error:
        raise _UsageError(str(error)) from error
    print(json.dumps({"outcome": outcome.value} | bound | ruling.to_dict(), indent=2, sort_keys=True))
    return EXIT_OK


def read_placement(path: Path) -> dict:
    """The `handoff --placement` file: one JSON object (keys are checked by the projection)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _UsageError(f"cannot read placement file {path}: {error}") from error
    if not isinstance(data, dict):
        raise _UsageError(f"placement file {path} must hold one JSON object")
    return data


def _handoff(args) -> int:
    result = handoff(args.db, args.ruling, read_placement(args.placement), registry=args.registry,
                     governance=args.governance, apply=args.apply, method_revision=METHOD_REVISION,
                     source_root=getattr(args, "source_root", None))
    # An integration note warns and proceeds; it never changes the exit code.
    for note in result.integration_notes:
        print(f"warning: integration note {assessment_db.render_integration_note(note.to_dict())}", file=sys.stderr)
    print(json.dumps(result.to_dict(), indent=2, sort_keys=True))
    return EXIT_OK


def _qualify(args) -> int:
    # The intent is checked first: a refused intent reads, runs and publishes nothing.
    refusal = intent_refusal(args.intent)
    if refusal is not None:
        raise _UsageError(f"{refusal.value}: --intent {args.intent} is not enabled before the method freeze")
    _check_disposition_args(args)
    # A block selection is checked before anything is read or run.
    try:
        stages = None if args.stages is None else select_stages(parse_stage_list(args.stages),
                                                                runner_mode=args.runner_mode)
    except StageSelectionError as error:
        raise _UsageError(f"--stages: {error}") from error
    # An item selection likewise; its stages are derived from the named tasks.
    tasks = None
    if args.tasks is not None:
        try:
            chosen = select_tasks(parse_task_list(args.tasks), runner_mode=args.runner_mode,
                                  catalog=task_catalog(), stages=stages)
        except StageSelectionError as error:
            raise _UsageError(f"--tasks: {error}") from error
        except OSError as error:
            raise _UsageError(f"--tasks: the task file is unreadable: {error}") from error
        stages, tasks = chosen
    # F158-09: credentials never travel in a URL that would be persisted.
    for value, field in ((args.endpoint, "--endpoint"), (args.agent_url, "--agent-url")):
        if value is not None:
            try:
                refuse_userinfo(value, field=field)
            except ContractError as error:
                raise _UsageError(str(error)) from error
    # F158-08: the oracle runtime is configuration, resolved once, refused before anything runs.
    try:
        oracle = resolve_oracle_runtime()
    except OracleConfigError as error:
        raise _UsageError(str(error)) from error
    ready = read_subject_input(args.subject)
    # The calibration overrides, fitted to the Subject's declared max_model_len, before any call.
    try:
        overrides = select_overrides(
            {"reasoning_effort": args.reasoning_effort, "max_tokens": args.max_tokens,
             "preserve_thinking": None if args.preserve_thinking is None else args.preserve_thinking == "true"},
            runner_mode=args.runner_mode,
            max_model_len=ready.subject.effective_launch_parameters.get("max_model_len"))
    except StageSelectionError as error:
        raise _UsageError(f"overrides: {error}") from error
    # The Judge is checked before the run: a bad spec or a self-judging Judge runs nothing.
    judge = _judge_spec(args)
    if judge is not None and args.no_judge:
        raise _UsageError("--no-judge and --judge exclude each other")
    # A run with judged rows needs its Judge before publish, or an explicit --no-judge.
    # A NORMAL run executes its intent's selection, so only that selection's rubrics count.
    if tasks is None and args.runner_mode == RunnerMode.NORMAL.value:
        judged = _judged_stages(None, set(SELECTIONS[selection_for(args.intent)]))
    else:
        judged = _judged_stages(stages, tasks)
    if judge is None and judged and not args.no_judge:
        raise _UsageError(f"{JUDGE_REQUIRED}: stages {judged} declare Judge rubrics; give --judge SPEC "
                          "--judge-model ID, or --no-judge to publish them NOT_JUDGED")
    if judge is not None:
        if judge.adjudication_only:
            raise _UsageError(f"{judge.spec} may only adjudicate; qualify takes the reference Judge")
        try:
            assessed_subject({"subject": ready.subject.to_dict()}).refuse(model=judge.model)
        except JudgeError as error:
            raise _UsageError(str(error)) from error
    if (args.agent_url is None) != (args.workload is None):
        raise _UsageError("--agent-url and --workload name the device agent together")
    api_key = None
    if args.api_key_env is not None:
        api_key = os.environ.get(args.api_key_env)
        if not api_key:
            raise _UsageError(f"environment variable {args.api_key_env} is not set")
    # Refuse before the run, not after an hour of it.
    current = assessment_db.status(args.db)
    if not current.ok:
        raise assessment_db.AssessmentStoreError(
            f"assessment store {current.db_path} is not usable: {current.state.value}"
            + (f" ({current.detail})" if current.detail else ""))
    agent = None if args.agent_url is None else DeviceAgentTarget(args.agent_url, args.workload)
    baseline = _baseline(args, ready.subject)
    try:
        summary = run_method_v2(subject=ready, endpoint=args.endpoint, evidence_scope=args.scope,
                                assessment_intent=args.intent, runner_mode=RunnerMode(args.runner_mode),
                                api_key=api_key, device_agent=agent, oracle=oracle, trial_file=args.trial,
                                stages=None if tasks is not None else stages, tasks=tasks, overrides=overrides,
                                announce=lambda line: print(line, file=sys.stderr, flush=True), baseline=baseline)
    except Exception as error:
        print(f"run failed: {type(error).__name__}: {error}", file=sys.stderr)
        return EXIT_RUN_FAILED
    if judge is not None:
        # run -> judge -> publish: a judged row must be judged before its row is immutable.
        print(json.dumps({"judge_pass": _run_judge_pass(args, judge)}, indent=2, sort_keys=True))
    published = publish_method_v2_run(evidence_scope=args.scope, db_path=args.db)
    try:
        _print_publication(published, summary, _record_outcome(args, summary, baseline))
        _dispose(args, published.run_identity)
    finally:
        _refresh_candidates(args)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m os_organism.E3.assessment.assessment_db_cli")
    canonical = canonical_db_path()
    parser.add_argument("--db", type=Path, default=canonical,
                        help=f"store path (default: {canonical})")
    # `--db` is also accepted after the command, as the usage lines write it.
    # SUPPRESS keeps an absent sub-level `--db` from overwriting the top level.
    store = argparse.ArgumentParser(add_help=False)
    store.add_argument("--db", type=Path, default=argparse.SUPPRESS, help="store path")
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name: str, **kwargs) -> argparse.ArgumentParser:
        return commands.add_parser(name, parents=[store], **kwargs)

    commands.add_parser("refresh-candidates", help="publish the local display-only Trial list")
    qualify = add("qualify", help="run one Method-v2 Fast Qualification and publish it")
    qualify.add_argument("--subject", type=Path, required=True, help="Subject input file (JSON, no secrets)")
    qualify.add_argument("--endpoint", required=True, help="the Subject's OpenAI-compatible endpoint")
    qualify.add_argument("--scope", type=Path, required=True, help="a fresh evidence scope for this run")
    qualify.add_argument("--intent", required=True, choices=[item.value for item in assessment_db.AssessmentIntent],
                         help="NEW (the STANDARD screen), UPDATE (the canary pack update-pack-v1 against "
                              "--baseline) or REQUALIFY (the canary pack, NORMAL only, its own pack benchmark)")
    qualify.add_argument("--runner-mode", default=RunnerMode.NORMAL.value, choices=[mode.value for mode in RunnerMode],
                         help="NORMAL (default) or CALIBRATION (all stages, no role verdict, never rulable)")
    qualify.add_argument("--stages", default=None, metavar="NAME[,NAME...]",
                         help="CALIBRATION only: run one block of stages; pretest always runs first, the rest "
                              f"in plan order. Stages: {', '.join(stage_names())}")
    qualify.add_argument("--tasks", default=None, metavar="ID[,ID...]|@FILE",
                         help="CALIBRATION only: run these items (their stages derived, pretest first and whole); "
                              "@FILE lists ids by comma or line, # comments")
    qualify.add_argument("--reasoning-effort", default=None, choices=["xhigh", "medium", "low"],
                         help="CALIBRATION override: chat_template_kwargs.reasoning_effort per request")
    qualify.add_argument("--preserve-thinking", default=None, choices=["true", "false"],
                         help="CALIBRATION override: chat_template_kwargs.preserve_thinking per request")
    qualify.add_argument("--max-tokens", type=int, default=None, metavar="N",
                         help="CALIBRATION override: the request's max_tokens, fitted to the Subject's max_model_len")
    qualify.add_argument("--trial", type=Path, help="saved candidate and intended Trial execution pins")
    qualify.add_argument("--agent-url", default=None, help="device agent base URL (with --workload)")
    qualify.add_argument("--workload", default=None, help="the Subject's workload name on that agent")
    qualify.add_argument("--api-key-env", default=None,
                         help="name of the environment variable holding the endpoint API key")
    def judge_options(command: argparse.ArgumentParser, *, required: bool) -> None:
        command.add_argument("--judge", required=required, default=None,
                             help="agent-cli:claude-code | agent-cli:codex | local-endpoint:URL | cloud-api:URL")
        command.add_argument("--judge-model", required=required, default=None, help="the judge model, explicit")
        command.add_argument("--judge-timeout", type=float, default=None, help="seconds per Judge call")
        command.add_argument("--judge-credential-env", default=None,
                             help="endpoint judges only: name of the variable holding the key (no default)")
        command.add_argument("--judge-revision", default="UNSPECIFIED",
                             help="endpoint judges only: the judge Subject's identity or revision")

    judge_options(qualify, required=False)
    qualify.add_argument("--baseline", default=None,
                         help="NORMAL UPDATE only: the baseline benchmark_identity to compare against (D4)")
    qualify.add_argument("--no-judge", action="store_true",
                         help="run and publish judged stages without a Judge (their rows stay NOT_JUDGED)")
    # The run's disposition right after it is published.
    qualify.add_argument("--disposition", default=None, choices=[*DISPOSITION_CHOICES, DISPOSITION_LATER],
                         help="set the published run's disposition (later = leave it OPEN); without it a TTY "
                              "is asked")
    qualify.add_argument("--disposition-rationale", default=None, metavar="TEXT",
                         help="one-line rationale for --disposition (asked on a TTY when absent)")
    qualify.add_argument("--no-prompt", action="store_true",
                         help="never ask for the disposition (scripts); the run stays OPEN unless --disposition")
    judge = add("judge", help="judge one terminated, unpublished evidence scope (before publish)")
    judge.add_argument("--scope", type=Path, required=True, help="the run's evidence scope")
    judge_options(judge, required=True)
    judge.add_argument("--rubric", default=None, help="only rows declaring this rubric (NAME@VERSION)")
    judge.add_argument("--adjudicate", action="store_true",
                       help="add a second, different Judge's verdict beside the reference one")
    sanity = add("judge-sanity", help="judge the frozen sanity set once; record to --out, never the store")
    judge_options(sanity, required=True)
    sanity.add_argument("--out", type=Path, required=True, help="directory for the sanity record")
    sanity.add_argument("--record-raw", action="store_true",
                        help="also write every CLI call's stdout/stderr/exit beside the record")
    publish = add("publish", help="record one terminated Method-v2 evidence scope")
    publish.add_argument("--scope", type=Path, required=True,
                         help="the run's evidence scope (holds assessment_summary_v2.json)")
    rule = add("rule", help="record a human adoption ruling on one qualifying run")
    bound = rule.add_mutually_exclusive_group(required=True)
    bound.add_argument("--run", help="the recorded run's run_identity")
    bound.add_argument("--benchmark", help="a CURRENT, QUALIFIED benchmark_identity of the current method revision")
    rule.add_argument("--by", required=True, help="who rules (recorded verbatim)")
    rule.add_argument("--rationale", required=True, help="one-line reason (recorded verbatim)")
    hand = add("handoff", help="validate (and with --apply, create) one ruling's EC Registry profile")
    hand.add_argument("--ruling", required=True, help="the recorded ruling's ruling_identity")
    hand.add_argument("--placement", type=Path, required=True,
                      help="placement file: JSON object with client_id and EC placement keys")
    hand.add_argument("--registry", type=Path, required=True, help="the EC Registry database (no default)")
    hand.add_argument("--governance", type=Path, required=True,
                      help="the MK governance database EC checks the client against (no default)")
    hand.add_argument("--apply", action="store_true", help="write through EC intake and record it")
    ledger = add("ledger", help="read-only cost/evidence ledger of recorded runs (non-authoritative)")
    which = ledger.add_mutually_exclusive_group(required=True)
    which.add_argument("--run", default=None, help="one recorded run's run_identity")
    which.add_argument("--subject", default=None, help="every recorded run of one subject_identity")
    ledger.add_argument("--json", action="store_true", help="JSON instead of the table")
    ledger.add_argument("--operational", action="store_true",
                        help="the derived OP1 operational measures instead of the per-row ledger")
    sweep = add("context-sweep", help="walk a declared context band ladder behind the method process wall; "
                                      "record to --out, never the store")
    sweep.add_argument("--subject", type=Path, required=True, help="Subject input file (JSON, no secrets)")
    sweep.add_argument("--bands", type=Path, required=True,
                       help="JSON list of {scale_id, distractor_repetitions, ceiling?}, ascending")
    sweep.add_argument("--endpoint", required=True, help="the served Subject's OpenAI-compatible endpoint")
    sweep.add_argument("--out", type=Path, required=True, help="directory for the sweep record and its evidence")
    sweep.add_argument("--band-deadline", type=float, default=900.0, help="seconds per band (default 900)")
    sweep.add_argument("--api-key-env", default=None, help="environment variable holding the endpoint key")
    derive = add("derive", help="build a Subject's benchmark from the latest compatible evidence per row")
    derive.add_argument("--subject-identity", required=True, help="the stored Subject's subject_identity")
    derive.add_argument("--dry-run", action="store_true", help="print the derivation, record nothing")
    bench = add("benchmark", help="read benchmarks (read-only)")
    which_bench = bench.add_mutually_exclusive_group(required=True)
    which_bench.add_argument("--identity", default=None, help="one benchmark_identity: its payload")
    which_bench.add_argument("--list", action="store_true", help="every benchmark with its derived state")
    dispose = add("disposition", help="ADOPT, DELETE or DEFER one recorded run (unset = OPEN)")
    dispose.add_argument("--run", required=True, help="the recorded run's run_identity")
    dispose.add_argument("--set", required=True, choices=[item.value for item in assessment_db.RunDisposition])
    dispose.add_argument("--by", required=True, help="who decides (recorded verbatim)")
    dispose.add_argument("--rationale", required=True, help="one-line reason (recorded verbatim)")
    retire = add("retire", help="plan the retention of run detail evidence; --apply deletes it")
    retire.add_argument("--apply", action="store_true", help="delete the planned scopes (default: dry run)")
    add("status", help="classify the store; integrity first, never writes")
    add("migrate", help="create or advance the schema (snapshot first); a productive store only "
                        "through a release (refused here while migrations are pending)")
    snapshot = add("snapshot", help="verified VACUUM INTO copy of an OK store")
    snapshot.add_argument("--dest", type=Path, default=None,
                          help="destination directory (default: <db dir>/snapshots)")
    return parser


#: The commands that read or write the store. On one of them a store whose
#: schema is behind the code is migrated first (`assessment_db.migrate`: pre-migration snapshot
#: as ever), with one line on stderr; a handoff without `--apply` refuses instead (NEEDS_MIGRATION).
#: `status` only reports and `migrate` is the explicit form; `judge` reads the store without
#: migrating it; `judge-sanity` and `context-sweep` never open it.
_STORE_COMMANDS = frozenset({"qualify", "publish", "rule", "handoff", "ledger", "snapshot", "derive", "benchmark",
                             "disposition", "retire"})


def _migrate_on_first_use(args) -> None:
    if args.command not in _STORE_COMMANDS:
        return
    if assessment_db.productive_marker(args.db) is not None:
        # A productive store is migrated only by a release: judged from a byte copy,
        # refused while migrations are pending, never opened here (a status read
        # would fold its -wal).
        assessment_db.migrate(args.db)
        return
    current = assessment_db.status(args.db)
    if current.state is assessment_db.StoreState.NEEDS_MIGRATION:
        # A handoff plan writes nothing, so it never migrates the store it validates against.
        if args.command == "handoff" and not args.apply:
            raise assessment_db.AssessmentStoreError(
                f"NEEDS_MIGRATION: store {current.db_path} is at schema {current.current_version}, the code "
                f"expects {current.expected_version}; a handoff without --apply never migrates: run `migrate` "
                "first (pre-migration snapshot), then plan again")
        applied = assessment_db.migrate(args.db)
        print(f"store {current.db_path}: schema {current.current_version} -> {current.expected_version}, "
              f"applied migrations {applied} (pre-migration snapshot taken)", file=sys.stderr)


#: Commands that never open the store (their `--db` is never read).
_STORELESS_COMMANDS = frozenset({"judge-sanity", "context-sweep"})


def source_targets(args) -> list[Path]:
    """Every path the command may open or write: the store (a read of a WAL store can fold
    its `-wal`), the evidence scope, the output and snapshot directories, the Registry and
    governance databases a handoff hands to EC."""
    targets = [] if args.command in _STORELESS_COMMANDS else [args.db]
    if args.command == "refresh-candidates" and args.db != canonical_db_path():
        raise _UsageError("refresh-candidates requires the canonical Assessment store")
    if args.command in {"refresh-candidates", "qualify", "publish", "disposition"} and args.db == canonical_db_path():
        targets.extend(candidate_paths(args.db))
    return targets + [value for value in (getattr(args, name, None) for name in (
        "scope", "out", "dest", "registry", "governance")) if value is not None]


def candidate_paths(store: Path) -> tuple[Path, Path]:
    return store.parent / "candidates", store.parent / "trial-candidates.v1.json"


def _select_trial(profile: str, expected_root: Path) -> bytes:
    """Resolve the child store on demand, independently of the EC parent's root."""
    from .candidates import _select

    return _select(profile, expected_root, store=canonical_db_path())


def _refresh_candidates(args) -> int:
    try:
        if args.db != canonical_db_path():
            return EXIT_OK
        from .candidates import refresh

        refresh(args.db)
    except Exception as error:
        # Never echo descriptor contents, validation values or local mount paths.
        print(f"candidate display unavailable ({type(error).__name__})", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"refresh-candidates": _refresh_candidates,
               "qualify": _qualify, "judge": _judge, "judge-sanity": _judge_sanity, "publish": _publish, "rule": _rule, "handoff": _handoff,
               "ledger": _ledger, "context-sweep": _context_sweep, "status": _status, "migrate": _migrate, "snapshot": _snapshot,
               "derive": _derive, "benchmark": _benchmark, "disposition": _disposition, "retire": _retire}[args.command]
    try:
        # Before the first write of any command (the migration included), a
        # command touching a productive state root proves it runs the active release.
        source = assessment_db.require_release_source(source_targets(args))
        args.source_root = None if source is None else source.root
        if source is not None:
            print(f"productive: release {source.tag} ({source.commit}) at {source.root}", file=sys.stderr)
        _migrate_on_first_use(args)
        return handler(args)
    except _UsageError as error:
        print(f"usage: {error}", file=sys.stderr)
        return EXIT_USAGE
    except (assessment_db.AssessmentStoreError, PublishError, HandoffError, JudgePassError,
            assessment_db.SourceOriginError) as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_REFUSED
    except assessment_db.PRODUCTIVE_REFUSALS as refusal:
        # First use creates a store only on a dev root; on a productive root the
        # framework open refuses, and the operator provisions it.
        print(assessment_db.refusal_line(args.command, refusal), file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
