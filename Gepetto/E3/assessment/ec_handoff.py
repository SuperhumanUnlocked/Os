"""Governed handoff of one adoption ruling to the EC Registry.

EC owns every Registry write, and Assessment holds no Registry write code
(`tests/test_registry_write_boundary.py`). The handoff therefore reaches EC only
through its operator CLI, run as a subprocess: `intake` to validate and create,
`export` to read a row back. Nothing here imports an EC write surface.

**Plan (no `--apply`).** The ruling's run is projected (`project_recorded_run`).
EC then decides on a scratch COPY of the target Registry: its `intake` runs every
check it owns (keys, units, `plan_intake`, `check_generatable`, duplicate id) and
writes only the copy. The action follows from EC's answer:

| EC on the copy | Action |
|---|---|
| accepted | CREATE |
| refused only as `DUPLICATE_PROFILE_ID`, every projected column equal | UNCHANGED |
| refused only as `DUPLICATE_PROFILE_ID`, a projected column differs | UPDATE |
| any other refusal | refused (`EC_REFUSED`) |

**Apply.** CREATE runs the same `intake` against the target Registry and then
records `ruling_identity`, `runtime_profile_id`, the resulting `profile_revision`
and the action in the Assessment store. UNCHANGED writes and records nothing.
UPDATE is refused: EC has no governed update path yet (AP-3B).

The Registry path is always explicit. There is no default, so no caller reaches
the productive Registry by omission.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Mapping

from . import assessment_db
from .contracts import canonical_json
from .method_v2_summary import (
    PROJECTED_COLUMNS,
    ProjectionError,
    ec_profile_revision,
    project_recorded_run,
)

#: EC's operator CLI: the one entry through which a handoff validates and writes.
EC_REGISTRY_CLI = "Gepetto.EC.registry.cli"
_REPO_ROOT = Path(__file__).resolve().parents[3]
#: `IntakeRefusal.__str__`: "<field>: <CODE> — <detail>", indented by the CLI.
_REFUSAL_LINE = re.compile(r"^\s+(?:\S+: )?([A-Z][A-Z0-9_]+) — ", re.MULTILINE)


class HandoffAction(StrEnum):
    CREATE = "CREATE"
    UPDATE = "UPDATE"
    UNCHANGED = "UNCHANGED"


class HandoffFailure(StrEnum):
    NO_RULING = "no_ruling"
    PROJECTION_REFUSED = "projection_refused"
    REGISTRY_MISSING = "registry_missing"
    EC_REFUSED = "ec_refused"
    NO_GOVERNED_UPDATE = "no_governed_update"


class HandoffError(RuntimeError):
    """The handoff refused. Nothing was written to EC or recorded."""

    def __init__(self, kind: HandoffFailure, detail: str) -> None:
        self.kind = kind
        super().__init__(f"{kind.value}: {detail}")


@dataclass(frozen=True, slots=True)
class HandoffResult:
    action: HandoffAction
    ruling_identity: str
    run_identity: str
    runtime_profile_id: str
    profile_revision: str
    applied: bool
    recorded: assessment_db.RecordOutcome | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action.value, "ruling_identity": self.ruling_identity,
            "run_identity": self.run_identity, "runtime_profile_id": self.runtime_profile_id,
            "profile_revision": self.profile_revision, "applied": self.applied,
            "recorded": None if self.recorded is None else self.recorded.value,
        }


def _ec(registry: Path, *args: str, python: str) -> subprocess.CompletedProcess:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(_REPO_ROOT), *filter(None, [environment.get("PYTHONPATH")])])
    environment["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run([python, "-m", EC_REGISTRY_CLI, "--db", str(registry), *args],
                          capture_output=True, text=True, encoding="utf-8", env=environment,
                          cwd=_REPO_ROOT, check=False)


def _export_row(registry: Path, profile_id: str, *, python: str) -> dict[str, Any] | None:
    done = _ec(registry, "export", python=python)
    if done.returncode != 0:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC export failed: {done.stderr.strip()}")
    rows = json.loads(done.stdout)["instances"]
    return next((row for row in rows if row["runtime_profile_id"] == profile_id), None)


def _cli_flags(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else (value or {})


def _row_of(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The projected columns as EC stores them: absent is NULL, `cli_flags` is a string."""
    row = {column: payload.get(column) for column in PROJECTED_COLUMNS}
    row["cli_flags"] = json.dumps(payload.get("cli_flags", {}), sort_keys=True)
    return row


def _differs(existing: Mapping[str, Any], payload: Mapping[str, Any]) -> list[str]:
    wanted = _row_of(payload)
    return sorted(
        column for column in PROJECTED_COLUMNS
        if (_cli_flags(existing.get(column)) != _cli_flags(wanted[column]) if column == "cli_flags"
            else existing.get(column) != wanted[column])
    )


@dataclass(frozen=True, slots=True)
class HandoffPlan:
    ruling: Mapping[str, Any]
    payload: Mapping[str, Any]
    action: HandoffAction
    profile_revision: str
    differing_columns: tuple[str, ...]


def plan_handoff(
    db_path: str | Path,
    ruling_identity: str,
    placement: Mapping[str, Any],
    *,
    registry: str | Path,
    python: str = sys.executable,
) -> HandoffPlan:
    """Decide CREATE / UPDATE / UNCHANGED with EC's own checks. Writes nothing real."""
    ruling = assessment_db.read_ruling(db_path, ruling_identity)
    if ruling is None:
        raise HandoffError(HandoffFailure.NO_RULING, f"no recorded ruling {ruling_identity!r}")
    try:
        payload = project_recorded_run(db_path, ruling["run_identity"], placement)
    except ProjectionError as error:
        raise HandoffError(HandoffFailure.PROJECTION_REFUSED, str(error)) from error
    registry = Path(registry)
    if not registry.is_file():
        raise HandoffError(HandoffFailure.REGISTRY_MISSING, f"no Registry database at {registry}")
    profile_id = payload["runtime_profile_id"]
    with tempfile.TemporaryDirectory(prefix="gepetto-handoff-") as scratch:
        copy = Path(scratch) / registry.name
        # Bytes, never a SQLite connection: opening the target would fold its WAL.
        for suffix in ("", "-wal", "-shm"):
            source = registry.with_name(registry.name + suffix)
            if source.exists():
                shutil.copyfile(source, copy.with_name(copy.name + suffix))
        intake = Path(scratch) / "intake.json"
        intake.write_bytes(canonical_json(payload))
        done = _ec(copy, "intake", str(intake), "--created-via", "assessment", "--no-reconcile",
                   python=python)
        codes = set(_REFUSAL_LINE.findall(done.stderr))
        if done.returncode == 0:
            action, row, differing = HandoffAction.CREATE, _export_row(copy, profile_id, python=python), []
        elif codes == {"DUPLICATE_PROFILE_ID"}:
            existing = _export_row(copy, profile_id, python=python)
            differing = _differs(existing, payload)
            action = HandoffAction.UPDATE if differing else HandoffAction.UNCHANGED
            row = {**existing, **_row_of(payload)} if differing else existing
        else:
            raise HandoffError(HandoffFailure.EC_REFUSED,
                               (done.stderr or done.stdout).strip() or f"EC exit {done.returncode}")
    if row is None:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC did not return a row for {profile_id}")
    return HandoffPlan(ruling, payload, action, ec_profile_revision(row), tuple(differing))


def handoff(
    db_path: str | Path,
    ruling_identity: str,
    placement: Mapping[str, Any],
    *,
    registry: str | Path,
    apply: bool = False,
    now: str | None = None,
    python: str = sys.executable,
) -> HandoffResult:
    """Plan, and with `apply` carry out, one ruling's handoff to EC."""
    plan = plan_handoff(db_path, ruling_identity, placement, registry=registry, python=python)
    result = dict(action=plan.action, ruling_identity=ruling_identity,
                  run_identity=plan.ruling["run_identity"],
                  runtime_profile_id=plan.payload["runtime_profile_id"],
                  profile_revision=plan.profile_revision)
    if not apply or plan.action is HandoffAction.UNCHANGED:
        return HandoffResult(**result, applied=False)
    if plan.action is HandoffAction.UPDATE:
        raise HandoffError(HandoffFailure.NO_GOVERNED_UPDATE,
                           f"{plan.payload['runtime_profile_id']} exists and differs in "
                           f"{list(plan.differing_columns)}; EC has no governed update path (AP-3B)")
    # Refuse before EC writes, not after: a write the store then cannot record is untraced.
    current = assessment_db.status(db_path)
    if not current.ok:
        raise assessment_db.AssessmentStoreError(f"assessment store {current.db_path} is not usable")
    with tempfile.TemporaryDirectory(prefix="gepetto-handoff-") as scratch:
        intake = Path(scratch) / "intake.json"
        intake.write_bytes(canonical_json(plan.payload))
        done = _ec(Path(registry), "intake", str(intake), "--created-via", "assessment", python=python)
    if done.returncode != 0:
        raise HandoffError(HandoffFailure.EC_REFUSED,
                           (done.stderr or done.stdout).strip() or f"EC exit {done.returncode}")
    row = _export_row(Path(registry), plan.payload["runtime_profile_id"], python=python)
    revision = ec_profile_revision(row)
    recorded = assessment_db.record_handoff(
        db_path, ruling_identity=ruling_identity, runtime_profile_id=row["runtime_profile_id"],
        profile_revision=revision, action=HandoffAction.CREATE.value,
        handed_off_at=now or datetime.now(timezone.utc).isoformat())
    return HandoffResult(**(result | {"profile_revision": revision}), applied=True, recorded=recorded)
