"""The judge pass over one terminated, unpublished evidence scope (BL-158 WO-1-E2).

Placement: run -> judge -> publish. Store rows are immutable once published, so
the pass refuses a scope whose run the store already holds and runs before
`publish` (or inside `qualify`, between the run and its publish).

What it judges: every instrument row whose task declares a rubric
(`task.assets["judge_rubric"] = "<name>@<version>"`) and that produced a
result, and (WO-1-F5) every reasoning row that declares none, under the RF2
Faithfulness rubric `claim_supported@v1` (`reliability.faithfulness`). The
Judge reads the task's inputs and the result's output; for `claim_supported`
the output (the claim) comes first. `--rubric` narrows the pass to rows of
that rubric.

What it writes: the row's `judge_json` into the summary row (`judge`, the one
value `publish` carries into `observations.judge_json`) and a copy as a
top-level `judge` key of the row's `result.json`. The copy sits outside the
`AssessmentResult` fields, so `result_identity` is untouched; `publish`
strips it and refuses a copy that differs from the row. The summary is
authoritative and written last; a rerun after a crash rewrites the copies.

Overlay refresh (WO-1-F5): before that one summary write the pass recomputes
every Judge-carrying vector (`method_v2_overlays.refresh_overlays`:
reasoning, coding, faithfulness), so a library call and the CLI leave the same
summary. Publish refuses a summary whose overlays disagree with the rows.

Second judge: a judged row is never re-judged. With `adjudicate`, a different
Judge identity is appended to `judge_adjudications` (row and copy); the
reference `judge` stays, so both verdicts are kept and the identities are
distinct. Codex may only adjudicate. Adjudications stay scope evidence: the
store has one `judge_json` per observation and carries the reference.

A Judge fault is recorded as `judge_json.fault` with its D9 attribution. The
row's outcome, disposition and attribution are never touched: a Judge fault
never makes a row FAIL.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable, Mapping

from ...contracts import AssessmentTask, canonical_json
from ...method_v2_summary import SUMMARY_NAME, atomic_json
from ..reliability.faithfulness import judge_rubric_for
from .outcome import AssessedSubject, JudgeEvidence, JudgeFault
from .record import RESULT_JUDGE_KEYS, judge_json
from .rubric import load_rubric, split_ref
from .selection import JudgeSpec, build_provider

RUBRIC_ASSET = "judge_rubric"
CLAIM_NAME = ".method-v2-run"


class JudgePassRefusal(StrEnum):
    SCOPE_INCOMPLETE = "scope_incomplete"
    SCOPE_INCONSISTENT = "scope_inconsistent"
    SCOPE_PUBLISHED = "scope_published"
    ALREADY_JUDGED = "already_judged"
    ADJUDICATION_ONLY = "adjudication_only"
    NO_REFERENCE_JUDGEMENT = "no_reference_judgement"
    SAME_JUDGE_IDENTITY = "same_judge_identity"


class JudgePassError(RuntimeError):
    def __init__(self, kind: JudgePassRefusal, detail: str):
        super().__init__(f"{kind.value}: {detail}")
        self.kind = kind


@dataclass(frozen=True, slots=True)
class JudgePassResult:
    run_id: str
    rows: int
    judged: tuple[dict[str, Any], ...] = ()
    skipped: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"run_id": self.run_id, "rows": self.rows, "rows_judged": len(self.judged),
                "faults": sum(1 for item in self.judged if "fault" in item),
                "judged": list(self.judged), "skipped": dict(self.skipped)}


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise JudgePassError(JudgePassRefusal.SCOPE_INCONSISTENT, f"{path.name} is unreadable: {error}") from error


def assessed_subject(summary: Mapping[str, Any]) -> AssessedSubject:
    """The run's Subject as the self-judging guard sees it: its model artifact (and basename)."""
    subject = summary.get("subject")
    artifact = subject.get("model_artifact") if isinstance(subject, Mapping) else None
    if not isinstance(artifact, str) or not artifact.strip():
        raise JudgePassError(JudgePassRefusal.SCOPE_INCONSISTENT, "the summary names no Subject model artifact")
    return AssessedSubject(tuple(dict.fromkeys((artifact, artifact.rsplit("/", 1)[-1]))))


def _declared_ref(declared: Any) -> tuple[str, str]:
    """A malformed declaration still reaches the provider, as `JUDGE_RUBRIC_INVALID`."""
    try:
        return split_ref(declared)
    except ValueError:
        return str(declared), "v0"


def _evidence(task: AssessmentTask, result: Mapping[str, Any], ref: str,
              rubric: str | None = None) -> tuple[JudgeEvidence, ...]:
    items = (JudgeEvidence(f"task:{task.task_id}", canonical_json(task.inputs).decode("utf-8")),
             JudgeEvidence(ref, canonical_json(result.get("output")).decode("utf-8")))
    if rubric == "claim_supported":
        # The rubric reads the first item as the claim: the reply, then the task it rests on.
        items = items[::-1]
    if "repository_item" not in task.assets:
        return items
    # WO-1-F3b: a repository-slice row is judged on its stored change -- the case's README
    # (contract, layout) and the end state's unified diff from the harness report.
    semantic = (result.get("observation") or {}).get("semantic_evidence") or {}
    report = semantic.get("method_v2_assessor") if isinstance(semantic, Mapping) else None
    patch = report.get("patch") if isinstance(report, Mapping) else None
    return (*items, JudgeEvidence(f"readme:{task.task_id}", task.assets["fixture"].get("README.md", "")),
            JudgeEvidence(f"patch:{ref}", patch if isinstance(patch, str) else ""))


def judge_scope(scope: str | Path, spec: JudgeSpec, *, tasks: Mapping[str, AssessmentTask],
                published: Callable[[str], bool], adjudicate: bool = False, rubric: str | None = None,
                run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> JudgePassResult:
    root = Path(scope).resolve()
    for name in (CLAIM_NAME, SUMMARY_NAME):
        if not (root / name).is_file():
            raise JudgePassError(JudgePassRefusal.SCOPE_INCOMPLETE, f"{name} is missing in {root}")
    summary = _read(root / SUMMARY_NAME)
    run_id = (root / CLAIM_NAME).read_text(encoding="utf-8")
    if not isinstance(summary, dict) or summary.get("run_id") != run_id or not isinstance(
            summary.get("instruments"), list):
        raise JudgePassError(JudgePassRefusal.SCOPE_INCONSISTENT, "claim and summary disagree or rows are malformed")
    if published(run_id):
        raise JudgePassError(JudgePassRefusal.SCOPE_PUBLISHED, f"run {run_id} is already in the store")
    if spec.adjudication_only and not adjudicate:
        raise JudgePassError(JudgePassRefusal.ADJUDICATION_ONLY, f"{spec.spec} may only adjudicate (--adjudicate)")
    if rubric is not None:
        rubric = "@".join(split_ref(rubric))

    # Plan every row before any call, so a refusal judges and writes nothing.
    skipped: dict[str, int] = {}
    plan = []
    for index, row in enumerate(summary["instruments"]):
        task = tasks.get(row.get("task_identity")) if isinstance(row, dict) else None
        # WO-1-F5: a reasoning row without a rubric of its own is judged for RF2 CLAIM_SUPPORT.
        declared = None if task is None else task.assets.get(RUBRIC_ASSET) or judge_rubric_for(task)
        ref = None if declared is None else _declared_ref(declared)
        reason = ("NO_RUBRIC" if ref is None else
                  "OTHER_RUBRIC" if rubric is not None and "@".join(ref) != rubric else
                  "NO_RESULT" if not row.get("evidence_refs") else None)
        if reason is not None:
            skipped[reason] = skipped.get(reason, 0) + 1
            continue
        if row.get("judge") is not None and not adjudicate:
            raise JudgePassError(JudgePassRefusal.ALREADY_JUDGED,
                                 f"row {index} ({row['instrument']}) is judged; a second Judge needs --adjudicate")
        if row.get("judge") is None and adjudicate:
            raise JudgePassError(JudgePassRefusal.NO_REFERENCE_JUDGEMENT,
                                 f"row {index} ({row['instrument']}) has no reference judgement to adjudicate")
        path = (root / row["evidence_refs"][0]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise JudgePassError(JudgePassRefusal.SCOPE_INCONSISTENT, f"row {index} result is missing")
        plan.append((row, task, ref, path))

    provider = build_provider(spec, assessed=assessed_subject(summary), run=run) if plan else None
    judged, writes = [], []
    for row, task, (name, version), path in plan:
        result = _read(path)
        outcome = provider.judge(load_rubric(name, version), _evidence(task, result, row["evidence_refs"][0], name))
        payload = judge_json(outcome)
        if adjudicate:
            taken = [row["judge"], *row.get("judge_adjudications", [])]
            if payload["identity"]["judge_identity"] in {item["identity"]["judge_identity"] for item in taken}:
                raise JudgePassError(JudgePassRefusal.SAME_JUDGE_IDENTITY,
                                     f"{row['instrument']}: the adjudicating Judge is the reference Judge")
            row["judge_adjudications"] = [*row.get("judge_adjudications", []), payload]
        else:
            row["judge"] = payload
        writes.append((row, path, result))
        judged.append({"instrument": row["instrument"], "task_identity": row["task_identity"],
                       "judge_identity": payload["identity"]["judge_identity"]}
                      | ({"fault": payload["fault"]["code"]} if isinstance(outcome, JudgeFault)
                         else {"verdict": payload["verdict"]}))
    for row, path, result in writes:
        atomic_json(path, result | {key: row[key] for key in RESULT_JUDGE_KEYS if key in row})
    if writes:
        from ...method_v2_overlays import refresh_overlays

        refresh_overlays(root, summary)
        atomic_json(root / SUMMARY_NAME, summary)
    return JudgePassResult(run_id, len(summary["instruments"]), tuple(judged), skipped)
