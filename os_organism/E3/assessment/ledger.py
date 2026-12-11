"""The cost/evidence ledger (BL-158 WO-1-D1, concept D5): a read-only view over the store.

One line per recorded observation -- instrument, stage role, outcome,
disposition, D9 attribution and the cost facts of `observations.metrics_json`
-- and a footer per run with totals. AP-2 prunes on these numbers.

It is a projection, not evidence: everything comes from `assessment_db.read_run`
(the store is only read), nothing is written, and nothing here is
authoritative. The evidence stays the run's scope and its recorded row.

A CALIBRATION block run (BL-158 AP-2, WO-2-A) records only the stages it
selected. Its ledger states the selection from the run's snapshot
(`stages_selected`, `stages_skipped`; null for a run of every stage), so a
stage that has no rows reads NOT_SELECTED, never as failed or empty;
`--subject` lists every block run of the Subject this way.

The run header shows the record's integration notes (BL-158 WO-2-G), e.g. the
workspace-path deployment-contract mismatch of a File Service role class, an item
selection (`tasks_selected`, WO-4-B) and the run's markers: `CALIBRATION_OVERRIDE`
with the overrides it ran under, so `--subject` shows the marker per run.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from . import assessment_db

#: The projected columns, in order: (key, header).
COLUMNS = (
    ("instrument", "instrument"), ("task_id", "task"), ("role", "role"), ("outcome", "outcome"),
    ("disposition", "disposition"),
    ("attribution", "D9"), ("failure_origin", "origin"), ("wall_seconds", "wall s"), ("input_tokens", "in"),
    ("output_tokens", "out"),
    ("reasoning_tokens", "reason"), ("throughput_tokens_per_second", "tok/s"), ("throughput_kind", "kind"),
    ("ttft_seconds", "ttft s"), ("finish_reason", "finish"), ("deadline_ms", "deadline ms"),
    ("observed_wall_ms", "observed ms"), ("scorer_wall_seconds", "scorer s"),
)
_SUMMED = ("wall_seconds", "input_tokens", "output_tokens", "reasoning_tokens", "observed_wall_ms",
           "scorer_wall_seconds")


def _row(observation: dict[str, Any]) -> dict[str, Any]:
    metrics = observation.get("metrics") or {}
    attribution = observation.get("attribution") or {}
    return {
        "ordinal": observation["ordinal"], "instrument": observation["instrument"], "role": observation["role"],
        "task_id": observation["task_id"], "outcome": observation["outcome"],
        "disposition": observation["disposition"], "attribution": attribution.get("attribution"),
        "attribution_rule": (attribution.get("basis") or {}).get("rule"),
        # WO-4-A (F158-55): the D9 origin, so a budget cut reads budget_exhausted, not harness.
        "failure_origin": attribution.get("failure_origin"),
        **{key: metrics.get(key) for key, _header in COLUMNS[7:]},
        "throughput_reason": metrics.get("throughput_reason"), "ttft_reason": metrics.get("ttft_reason"),
    }


def _selection(db_path: str | Path, run_identity: str) -> dict[str, Any]:
    conditions = assessment_db.read_run_conditions(db_path, run_identity) or {}
    return {key: conditions.get(key) for key in ("runner_mode", "stages_selected", "stages_skipped",
                                                 "tasks_selected", "tasks_skipped", "overrides")}


def _total(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    values = [row[key] for row in rows if isinstance(row.get(key), (int, float)) and not isinstance(row[key], bool)]
    return {"sum": round(sum(values), 6) if values else None, "missing": len(rows) - len(values)}


def run_ledger(db_path: str | Path, run_identity: str) -> dict[str, Any]:
    """The ledger of one recorded run. Raises `AssessmentStoreError` if it is absent."""
    run = assessment_db.read_run(db_path, run_identity)
    if run is None:
        raise assessment_db.AssessmentStoreError(f"no recorded run {run_identity!r}")
    rows = [_row(item) for item in run["observations"]]
    return {
        "run_identity": run_identity, "subject_identity": run["subject_identity"],
        "method_plan_identity": run["method_plan_identity"], "assessment_intent": run["assessment_intent"],
        "workload_suitability": run["workload_suitability"], "role_qualification": run["role_qualification"],
        "termination": {"reason": run["termination_reason"], "stage": run["termination_stage"]},
        **_selection(db_path, run_identity),
        # WO-4-B: CALIBRATION_OVERRIDE marks a run that is never qualification, role or handoff truth.
        "run_markers": run["run_markers"],
        "integration_notes": run["integration_notes"],
        "rows": rows,
        "footer": {
            "observations": len(rows),
            "totals": {key: _total(rows, key) for key in _SUMMED},
            "outcomes": dict(sorted(Counter(row["outcome"] for row in rows).items())),
            "attributions": dict(sorted(Counter(str(row["attribution"]) for row in rows).items())),
            "failure_origins": dict(sorted(Counter(row["failure_origin"] for row in rows
                                                   if row["failure_origin"]).items())),
        },
        "authoritative": False,
    }


def operational_view(db_path: str | Path, run_identity: str) -> dict[str, Any]:
    """OP1 of one recorded run (BL-158 WO-1-F6): derived from the stored rows, non-authoritative."""
    from .operational import operational_from_run

    run = assessment_db.read_run(db_path, run_identity)
    if run is None:
        raise assessment_db.AssessmentStoreError(f"no recorded run {run_identity!r}")
    return operational_from_run(run | {"run_identity": run_identity,
                                       "stages_skipped": _selection(db_path, run_identity)["stages_skipped"]})


def subject_ledger(db_path: str | Path, subject_identity: str) -> list[dict[str, Any]]:
    """The ledgers of every recorded run of one Subject, oldest first."""
    return [run_ledger(db_path, run) for run in assessment_db.run_identities_for_subject(db_path, subject_identity)]


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".") or "0"
    return str(value)


def render(ledger: dict[str, Any]) -> str:
    """A fixed-width text table: the rows, then the footer."""
    headers = [header for _key, header in COLUMNS]
    body = [[_cell(row[key]) for key, _header in COLUMNS] for row in ledger["rows"]]
    widths = [max(len(item) for item in column) for column in zip(headers, *body, strict=True)]
    line = lambda cells: "  ".join(cell.ljust(width) for cell, width in zip(cells, widths, strict=True)).rstrip()  # noqa: E731
    footer = ledger["footer"]
    totals = "  ".join(f"{key}={_cell(value['sum'])}" + (f" ({value['missing']} n/a)" if value["missing"] else "")
                       for key, value in footer["totals"].items())
    return "\n".join([
        f"run {ledger['run_identity']}  subject {ledger['subject_identity']}",
        f"termination {ledger['termination']['reason']} @ {ledger['termination']['stage']}  "
        f"workload {ledger['workload_suitability']}  role {ledger['role_qualification']}  "
        f"intent {ledger['assessment_intent']}"
        + (f"  mode {ledger['runner_mode']}" if ledger.get("runner_mode") else ""),
        *([f"block run: selected {', '.join(ledger['stages_selected'])}; "
           f"NOT_SELECTED {', '.join(ledger['stages_skipped']) or '-'}"] if ledger.get("stages_selected") else []),
        *([f"task selection: {', '.join(ledger['tasks_selected'])}; "
           f"NOT_SELECTED {len(ledger['tasks_skipped'] or ())} items"] if ledger.get("tasks_selected") else []),
        *(f"marker {marker}: overrides {json.dumps(ledger.get('overrides'), sort_keys=True)} "
          "(never qualification, role or handoff truth)" for marker in ledger.get("run_markers") or ()),
        *(f"integration note: {assessment_db.render_integration_note(note)}"
          for note in ledger.get("integration_notes") or ()),
        line(headers), line(["-" * width for width in widths]), *(line(cells) for cells in body),
        f"{footer['observations']} observations  outcomes {json.dumps(footer['outcomes'])}  "
        f"D9 {json.dumps(footer['attributions'])}  origins {json.dumps(footer['failure_origins'])}",
        f"totals  {totals}",
        "(non-authoritative projection of the store; the evidence is the run's scope)",
    ])
