"""Publish one terminated Method-v2 evidence scope into the Assessment store.

The record is built **only** from what the run left in its scope, in this order:
- `.method-v2-run`, the claim holding the run id;
- `assessment_summary_v2.json`, the authoritative summary;
- `instrument_snapshot.json`, the run-start provenance snapshot;
- every `<task>/result.json` the summary references, read in summary order.

Nothing is reconstructed from the runner's memory. The scope is only ever read:
it stays as evidence, and the store becomes current truth through one
`record_run` call.

Fail closed. A missing, incomplete or inconsistent scope, or a store refusal,
records nothing and raises `PublishError`, classified by `PublishFailure`.
Publishing the same completed scope again returns `ALREADY_RECORDED`. Every
terminal state that wrote a summary is publishable as written: no outcome is
rewritten here.

Schema-3 fields are carried when the scope states them and are NULL
otherwise: the summary's `assessment_intent`, `role_suitability_class` and
`method_revision`, and each instrument row's `judge` and `attribution`. Their
closed sets are the store's (`assessment_db`); a value outside them is
`SCOPE_INCONSISTENT`. A row's `judge` (and any `judge_adjudications`) must be
the frozen `judge_json` shape and is carried unchanged; the judge pass's copy
in `result.json` is stripped before the result is read and must equal the row
(BL-158 WO-1-E2). Adjudications stay scope evidence: the store has one
`judge_json` per observation, the reference judgement. A summary whose Judge
overlays (reasoning, coding, faithfulness vectors) disagree with the rows'
judgements is `SCOPE_INCONSISTENT` (WO-1-F5, `method_v2_overlays`).

Run conditions (runner mode, readiness and calibration evidence, BL-158
F158-13) are recorded through the snapshot, whose `snapshot_id` the
qualification identity binds; the summary must restate them exactly
(`_check_run_conditions`). A CALIBRATION block run (BL-158 WO-2-A) adds its
stage selection (`stages_selected`, `stages_skipped`) to both; a summary that
states a selection its snapshot does not bind, or that holds a row of a
skipped stage, is `scope_inconsistent`. An item selection (WO-4-B) binds
`tasks_selected` / `tasks_skipped` the same way (no row of a skipped item), and
calibration `overrides` likewise; the summary's `run_markers` must be the ones its
conditions give (`CALIBRATION_OVERRIDE` with overrides, else none).

The result carries the record's integration notes (BL-158 WO-2-G): a run of a
File Service role class records the workspace-path deployment-contract
mismatch until BL-169 is released. They are derived, outside the identity.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any

from .assessment_db import (
    AssessmentStoreError,
    IntegrationNote,
    Observation,
    QualificationRun,
    RecordOutcome,
    record_run,
)
from .contracts import AssessmentResult, AssessmentSubject, ContractError
from .instruments.judge.record import RESULT_JUDGE_KEYS, validate_judge_json
from .method_v2_overlays import overlay_disagreements
from .method_v2_selection import (
    OVERRIDE_CONDITIONS,
    SELECTION_CONDITIONS,
    TASK_CONDITIONS,
)
from .method_v2_summary import SNAPSHOT_NAME, SUMMARY_NAME
from .provenance_snapshot import (
    COST_PROBE_CONDITIONS,
    InstrumentSnapshot,
    run_conditions,
    run_markers,
)

CLAIM_NAME = ".method-v2-run"
SUMMARY_SCHEMA = "assessment-summary-v2"


class PublishFailure(StrEnum):
    #: The scope is not a terminated run: no claim, no summary or no snapshot.
    SCOPE_INCOMPLETE = "scope_incomplete"
    #: The files disagree with each other or with the closed store contract.
    SCOPE_INCONSISTENT = "scope_inconsistent"
    #: The store refused: not usable, or the run is recorded with other content.
    STORE_REFUSED = "store_refused"


class PublishError(RuntimeError):
    def __init__(self, kind: PublishFailure, detail: str):
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind


@dataclass(frozen=True, slots=True)
class PublishResult:
    outcome: RecordOutcome
    run_identity: str
    qualification_identity: str
    #: Derived from the record's role suitability class (`assessment_db.integration_notes`, WO-2-G).
    integration_notes: tuple[IntegrationNote, ...] = ()


def _inconsistent(detail: str) -> PublishError:
    return PublishError(PublishFailure.SCOPE_INCONSISTENT, detail)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _inconsistent(f"{path.name} is unreadable: {error}") from error


def _required(root: Path, name: str) -> Path:
    path = root / name
    if not path.is_file():
        raise PublishError(PublishFailure.SCOPE_INCOMPLETE, f"{name} is missing in {root}")
    return path


def _result(root: Path, ref: Any, row: dict, subject_identity: str) -> AssessmentResult:
    if not isinstance(ref, str):
        raise _inconsistent(f"evidence ref {ref!r} is not a path")
    path = (root / ref).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise _inconsistent(f"referenced result {ref} is missing or outside the scope")
    stored = _read_json(path)
    if isinstance(stored, dict):
        # The judge pass's copy (WO-1-E2) sits outside the result's fields and must equal the row.
        copies = {key: stored.pop(key) for key in RESULT_JUDGE_KEYS if key in stored}
        if copies != {key: row[key] for key in RESULT_JUDGE_KEYS if row.get(key) is not None}:
            raise _inconsistent(f"{ref} carries a judgement that differs from its summary row")
    try:
        result = AssessmentResult.from_dict(stored)
    except ContractError as error:
        raise _inconsistent(f"{ref} is not an AssessmentResult: {error}") from error
    if (result.subject_identity, result.task_identity, result.result_identity) != (
        subject_identity, row.get("task_identity"), row.get("result_identity")
    ):
        raise _inconsistent(f"{ref} does not match its summary row (subject, task or result identity)")
    return result


def _observation(root: Path, row: Any, subject_identity: str) -> Observation:
    if not isinstance(row, dict):
        raise _inconsistent("an instrument row is not an object")
    refs = row.get("evidence_refs")
    if not isinstance(refs, list) or len(refs) > 1:
        raise _inconsistent(f"instrument {row.get('instrument')!r} has malformed evidence refs")
    if refs:
        _result(root, refs[0], row, subject_identity)
    elif row.get("result_identity") is not None:
        raise _inconsistent(f"instrument {row.get('instrument')!r} names a result it does not reference")
    failure = {}
    if "error_type" in row:
        failure["error_type"] = row["error_type"]
    evaluation = row.get("evaluation")
    if isinstance(evaluation, dict) and evaluation.get("failure_origin") is not None:
        failure["failure_origin"] = evaluation["failure_origin"]
    elif row.get("failure_origin") is not None:
        # A row that ended in an exception carries the origin it was raised with (F158-04).
        failure["failure_origin"] = row["failure_origin"]
    if row.get("judge") is not None:
        validate_judge_json(row["judge"])
    for item in row.get("judge_adjudications") or ():
        validate_judge_json(item)
    return Observation(
        instrument=row.get("instrument"), task_id=row.get("task_id"),
        task_identity=row.get("task_identity"), role=row.get("role"),
        outcome=row.get("outcome"), disposition=row.get("disposition"),
        termination=row.get("termination"), result_identity=row.get("result_identity"),
        failure=failure or None, metrics=row.get("metrics"), evidence_refs=tuple(refs),
        judge=row.get("judge"), attribution=row.get("attribution"),
    )


def _check_run_conditions(summary: dict, conditions: Any) -> None:
    """The summary restates the snapshot's run conditions; neither may drift.

    A scope from before BL-158 has neither, and is a NORMAL run. A CALIBRATION
    run can never carry a role verdict or end COMPLETE. A block run's
    selection is bound the same way, and no row may belong to a skipped stage.
    """
    unbound = [key for key in (*SELECTION_CONDITIONS, *TASK_CONDITIONS, *OVERRIDE_CONDITIONS, *COST_PROBE_CONDITIONS)
               if key in summary and key not in (conditions or {})]
    if unbound:
        raise _inconsistent(f"the summary states {unbound}, which its snapshot does not bind")
    if conditions is None:
        if "runner_mode" in summary:
            raise _inconsistent("the summary names a runner mode its snapshot does not bind")
        return
    try:
        conditions = run_conditions(conditions)
    except ContractError as error:
        raise _inconsistent(f"snapshot run conditions are malformed: {error}") from error
    stated = {key: summary.get(key) for key in conditions}
    if stated != conditions:
        raise _inconsistent(f"summary run conditions {stated} differ from the snapshot's {conditions}")
    if conditions["runner_mode"] == "CALIBRATION" and (
            summary.get("role_qualification") != "INCOMPLETE"
            or (summary.get("termination") or {}).get("reason") == "COMPLETE"):
        raise _inconsistent("a CALIBRATION run carries a role verdict or a COMPLETE termination")
    skipped = set(conditions.get("stages_skipped", ()))
    ran = sorted({row.get("instrument") for row in summary.get("instruments") or () if isinstance(row, dict)} & skipped)
    if ran:
        raise _inconsistent(f"the summary holds rows of stages its selection skipped: {ran}")
    # BL-158 WO-4-B: no row of an item the task selection skipped; the marker follows the overrides.
    unselected = set(conditions.get("tasks_skipped", ()))
    ran = sorted({row.get("task_id") for row in summary.get("instruments") or () if isinstance(row, dict)} & unselected)
    if ran:
        raise _inconsistent(f"the summary holds rows of tasks its selection skipped: {ran}")
    if summary.get("run_markers", []) != run_markers(conditions):
        raise _inconsistent(f"the summary's run_markers {summary.get('run_markers')} do not follow its run conditions")


def build_qualification_run(evidence_scope: str | Path, *, recorded_at: str) -> QualificationRun:
    """The store record of one terminated scope. Reads only; raises `PublishError`."""
    root = Path(evidence_scope).resolve()
    if not root.is_dir():
        raise PublishError(PublishFailure.SCOPE_INCOMPLETE, f"no evidence scope at {root}")
    claim = _required(root, CLAIM_NAME)
    summary_path = _required(root, SUMMARY_NAME)
    snapshot_path = _required(root, SNAPSHOT_NAME)
    summary = _read_json(summary_path)
    if not isinstance(summary, dict) or (summary.get("schema"), summary.get("method"),
                                         summary.get("schema_version")) != (SUMMARY_SCHEMA, "method-v2", 1):
        raise _inconsistent(f"{SUMMARY_NAME} is not a Method-v2 {SUMMARY_SCHEMA} summary")
    try:
        run_id = claim.read_text(encoding="utf-8")
    except OSError as error:
        raise _inconsistent(f"{CLAIM_NAME} is unreadable: {error}") from error
    if run_id != summary.get("run_id"):
        raise _inconsistent(f"{CLAIM_NAME} names {run_id!r}, the summary {summary.get('run_id')!r}")
    try:
        snapshot = InstrumentSnapshot.from_payload(_read_json(snapshot_path))
        subject = AssessmentSubject.from_dict(summary["subject"])
    except (ContractError, KeyError, TypeError) as error:
        raise _inconsistent(f"snapshot or Subject is malformed: {error}") from error
    if subject.subject_identity != summary.get("subject_identity"):
        raise _inconsistent("the summary's Subject does not carry the summary's subject_identity")
    _check_run_conditions(summary, snapshot.payload.get("run_conditions"))
    from . import trial
    if (run_id.startswith(trial.PREFIX) or "trial" in snapshot.payload or "trial_digest" in summary
            or (root / "trial-start.json").exists()):
        start = _read_json(_required(root, "trial-start.json"))
        try:
            proof = snapshot.payload["trial"]
            trial.require(start == {"binding": proof["binding"], "pre": proof["pre"]},
                          "conflicting execution evidence")
            trial.require(bool(summary.get("endpoint")), "missing endpoint")
            trial.verify(snapshot.payload, subject, run_id, endpoint=summary["endpoint"], seal=summary["trial_digest"])
        except (ValueError, KeyError, TypeError, RuntimeError, AttributeError) as error:
            raise _inconsistent(f"invalid Trial execution proof: {error}") from error
    rows = summary.get("instruments")
    termination = summary.get("termination")
    if not isinstance(rows, list) or not isinstance(termination, dict):
        raise _inconsistent("summary instruments or termination is malformed")
    # WO-1-F5: every Judge overlay in the vectors shows the judgement its row carries.
    stale = overlay_disagreements(summary)
    if stale:
        raise _inconsistent(f"summary overlays disagree with row judgements: {'; '.join(stale[:5])}")
    try:
        observations = tuple(_observation(root, row, subject.subject_identity) for row in rows)
        if summary.get("evidence_refs") != [ref for item in observations for ref in item.evidence_refs]:
            raise _inconsistent("summary evidence_refs differ from the instrument rows")
        return QualificationRun(
            run_identity=run_id, subject=subject,
            method_plan_identity=summary.get("method_plan_identity"), snapshot=snapshot,
            observations=observations,
            workload_suitability=summary.get("workload_suitability"),
            role_qualification=summary.get("role_qualification"),
            termination_reason=termination.get("reason"), termination_stage=termination.get("stage"),
            recorded_at=recorded_at, origin_evidence_locator=str(root),
            assessment_intent=summary.get("assessment_intent"),
            role_suitability_class=summary.get("role_suitability_class"),
            method_revision=summary.get("method_revision"),
        )
    except ContractError as error:
        raise _inconsistent(str(error)) from error


def publish_method_v2_run(
    *,
    evidence_scope: str | Path,
    db_path: str | Path,
    recorded_at: str | None = None,
) -> PublishResult:
    """Record one terminated scope once. Nothing is written unless all of it is.

    `recorded_at` defaults to now (UTC). It is the store's first-record time,
    not run content, so a retry keeps the original value.
    """
    if recorded_at is None:
        recorded_at = datetime.now(timezone.utc).isoformat()
    run = build_qualification_run(evidence_scope, recorded_at=recorded_at)
    try:
        outcome = record_run(db_path, run)
    except (AssessmentStoreError, sqlite3.Error) as error:
        raise PublishError(PublishFailure.STORE_REFUSED, str(error)) from error
    return PublishResult(outcome, run.run_identity, run.qualification_identity, run.integration_notes)
