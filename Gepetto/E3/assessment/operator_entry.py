# ---
# Header_Standard: "V1.4"
# Title: "E3 Assessment Operator Entry"
# DocType: "Code"
# CodeType: "CLI"
# System: "Gepetto"
# Component: "Gepetto.E3.AssessmentOperatorEntry"
# FilePath: "Gepetto/E3/assessment/operator_entry.py"
# Layer: "Application"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "Operator-safe executable entry for new or resumed V1 Assessment runs."
# DocID: "bl052-assessment-operator-entry-v1"
# Visibility: "Visible"
# Calls: ["Gepetto.E3.AssessmentRunner"]
# DependsOn: []
# ---

"""Create or resume one V1 Assessment scope through the application runner."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .baseline_store import DEFAULT_BASELINE_PATH
from .execution import AssessmentExecutionEngine
from .runner import (
    AssessmentRunnerError,
    AssessmentRunSummary,
    AssessmentSelectionSummary,
    run_v1_assessment,
    select_v1_assessment,
)


class AssessmentOperatorEntryError(RuntimeError):
    """Operator inputs could not form one safe Assessment invocation."""


def _load_descriptor(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    try:
        value = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise AssessmentOperatorEntryError(
            f"cannot read subject descriptor {source}: {error}"
        ) from error
    if not isinstance(value, Mapping):
        raise AssessmentOperatorEntryError(
            "subject descriptor must contain one JSON object"
        )
    return dict(value)


def _new_evidence_scope(parent: str | Path) -> Path:
    root = Path(parent).resolve()
    if root.exists() and not root.is_dir():
        raise AssessmentOperatorEntryError(
            f"evidence parent is not a directory: {root}"
        )
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    for _attempt in range(10):
        candidate = root / f"assessment-v1-{timestamp}-{uuid4().hex}"
        if not candidate.exists():
            return candidate
    raise AssessmentOperatorEntryError("could not allocate a unique evidence scope")


def _resume_evidence_scope(scope: str | Path) -> Path:
    root = Path(scope).resolve()
    if not root.is_dir():
        raise AssessmentOperatorEntryError(
            f"resume scope must be an existing directory: {root}"
        )
    return root


def run_operator_assessment(
    *,
    subject_descriptor: str | Path,
    endpoint: str,
    evidence_parent: str | Path | None = None,
    resume: str | Path | None = None,
    api_key: str | None = None,
    engine: AssessmentExecutionEngine | None = None,
) -> AssessmentRunSummary:
    """Produce one candidate run in a new or resumed scope; never select it."""
    if (evidence_parent is None) == (resume is None):
        raise AssessmentOperatorEntryError(
            "choose exactly one of evidence_parent for a new run or resume"
        )
    subject = _load_descriptor(subject_descriptor)
    evidence_root = (
        _new_evidence_scope(evidence_parent)
        if evidence_parent is not None
        else _resume_evidence_scope(resume)
    )
    return run_v1_assessment(
        subject=subject,
        endpoint=endpoint,
        api_key=api_key,
        evidence_root=evidence_root,
        engine=engine,
    )


def select_operator_candidate(
    *,
    select: str | Path,
    baseline_path: str | Path = DEFAULT_BASELINE_PATH,
) -> AssessmentSelectionSummary:
    """Apply one already-decided Canonical Review selection to the active baseline."""
    return select_v1_assessment(
        evidence_root=_resume_evidence_scope(select),
        baseline_path=baseline_path,
    )


def _render(summary_format: str, summary: Any) -> int:
    if summary_format in {"both", "human"}:
        print(summary.render_human())
    if summary_format in {"both", "json"}:
        print(
            json.dumps(
                summary.to_dict(),
                ensure_ascii=True,
                separators=(",", ":"),
                sort_keys=True,
            )
        )
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run or resume the six-task Gepetto V1 Assessment."
    )
    parser.add_argument("--subject-descriptor", type=Path)
    parser.add_argument("--endpoint")
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--evidence-parent", type=Path)
    scope.add_argument("--resume", type=Path)
    scope.add_argument(
        "--select",
        type=Path,
        help="apply an explicit Canonical Review selection of this evidence scope",
    )
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE_PATH)
    parser.add_argument(
        "--api-key-env",
        help="environment variable containing the endpoint API key",
    )
    parser.add_argument(
        "--summary-format",
        choices=("both", "human", "json"),
        default="both",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.select is not None:
        if args.subject_descriptor is not None or args.endpoint is not None:
            parser.error("--select applies a decided selection and runs no assessment")
        try:
            summary = select_operator_candidate(
                select=args.select, baseline_path=args.baseline
            )
        except (AssessmentOperatorEntryError, AssessmentRunnerError) as error:
            parser.error(str(error))
        return _render(args.summary_format, summary)
    if args.subject_descriptor is None or args.endpoint is None:
        parser.error("a run requires --subject-descriptor and --endpoint")
    api_key = None
    if args.api_key_env is not None:
        api_key = os.environ.get(args.api_key_env)
        if not api_key:
            parser.error(
                f"API key environment variable {args.api_key_env!r} is missing or empty"
            )
    try:
        summary = run_operator_assessment(
            subject_descriptor=args.subject_descriptor,
            endpoint=args.endpoint,
            evidence_parent=args.evidence_parent,
            resume=args.resume,
            api_key=api_key,
        )
    except (AssessmentOperatorEntryError, AssessmentRunnerError) as error:
        parser.error(str(error))
    return _render(args.summary_format, summary)


if __name__ == "__main__":
    raise SystemExit(main())