"""Governed handoff of one adoption ruling to the EC Registry.

EC owns every Registry write, and Assessment holds no Registry write code
(`tests/test_registry_write_boundary.py`). The handoff therefore reaches EC only
through its operator CLI, run as a subprocess: `intake` to create,
`intake-update` to update, `export` to read a row back. Nothing here imports an
EC write surface.

**Plan (no `--apply`).** The ruling's run is projected (`project_recorded_run`).
EC then decides on a scratch COPY of the target Registry, writing only the copy:

| EC on the copy | Action |
|---|---|
| `intake` accepted | CREATE |
| `intake` refused only as `DUPLICATE_PROFILE_ID`, every owned column equal | UNCHANGED |
| `intake` refused only as `DUPLICATE_PROFILE_ID`, an owned column differs, `intake-update` accepted | UPDATE |
| any other refusal (including `IDENTITY_CHANGE` on the update) | refused (`EC_REFUSED`) |

Both EC commands run every check EC owns: keys, units and ordering, the
emitter's generatability verdict, the container_name collision rule, and for
an update the identity rule. `profile_revision` is read from the row EC wrote
into the copy.

**Owned columns.** The projection owns every behavioural column it can state
(`PROJECTED_COLUMNS` less the placement keys): one it does not state is NULL
and is cleared by an update. Placement columns are the operator's: they are
compared and written only when the placement file states them, so an omitted
`endpoint` keeps the row's per-host value.

**Apply.** CREATE runs `intake`, UPDATE runs `intake-update`, both against the
target Registry; the Assessment store then records `ruling_identity`,
`runtime_profile_id`, the resulting `profile_revision` and the action.
UNCHANGED writes and records nothing.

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
    PLACEMENT_KEYS,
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
#: The behavioural columns a handoff owns outright (absent means NULL).
OWNED_COLUMNS: frozenset[str] = PROJECTED_COLUMNS - PLACEMENT_KEYS


class HandoffAction(StrEnum):
    CREATE = "CREATE"
    UPDATE = "UPDATE"
    UNCHANGED = "UNCHANGED"


class HandoffFailure(StrEnum):
    NO_RULING = "no_ruling"
    PROJECTION_REFUSED = "projection_refused"
    REGISTRY_MISSING = "registry_missing"
    EC_REFUSED = "ec_refused"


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


def _refused(done: subprocess.CompletedProcess) -> HandoffError:
    return HandoffError(HandoffFailure.EC_REFUSED,
                        (done.stderr or done.stdout).strip() or f"EC exit {done.returncode}")


def _export_row(registry: Path, profile_id: str, *, python: str) -> dict[str, Any]:
    done = _ec(registry, "export", python=python)
    if done.returncode != 0:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC export failed: {done.stderr.strip()}")
    rows = json.loads(done.stdout)["instances"]
    row = next((row for row in rows if row["runtime_profile_id"] == profile_id), None)
    if row is None:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC did not return a row for {profile_id}")
    return row


def _cli_flags(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else (value or {})


def _compared(payload: Mapping[str, Any]) -> list[str]:
    """Owned columns, plus the placement columns the placement states."""
    return sorted(OWNED_COLUMNS | (PLACEMENT_KEYS & set(payload)))


def _differs(existing: Mapping[str, Any], payload: Mapping[str, Any]) -> list[str]:
    def same(column: str) -> bool:
        if column == "cli_flags":
            return _cli_flags(existing.get(column)) == _cli_flags(payload.get(column))
        return existing.get(column) == payload.get(column)
    return [column for column in _compared(payload) if not same(column)]


def update_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """The `intake-update` file: the projection, with an explicit null for every
    owned column it does not state (so a stale value is cleared, not kept)."""
    return {**{column: None for column in OWNED_COLUMNS}, **payload}


def _write(directory: Path, name: str, payload: Mapping[str, Any]) -> Path:
    path = directory / name
    path.write_bytes(canonical_json(payload))
    return path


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
        directory = Path(scratch)
        copy = directory / registry.name
        # Bytes, never a SQLite connection: opening the target would fold its WAL.
        for suffix in ("", "-wal", "-shm"):
            source = registry.with_name(registry.name + suffix)
            if source.exists():
                shutil.copyfile(source, copy.with_name(copy.name + suffix))
        done = _ec(copy, "intake", str(_write(directory, "intake.json", payload)),
                   "--created-via", "assessment", "--no-reconcile", python=python)
        differing: list[str] = []
        if done.returncode == 0:
            action = HandoffAction.CREATE
        elif set(_REFUSAL_LINE.findall(done.stderr)) == {"DUPLICATE_PROFILE_ID"}:
            differing = _differs(_export_row(copy, profile_id, python=python), payload)
            action = HandoffAction.UPDATE if differing else HandoffAction.UNCHANGED
            if differing:
                done = _ec(copy, "intake-update",
                           str(_write(directory, "update.json", update_payload(payload))),
                           "--no-reconcile", python=python)
                if done.returncode != 0:
                    raise _refused(done)
        else:
            raise _refused(done)
        revision = ec_profile_revision(_export_row(copy, profile_id, python=python))
    return HandoffPlan(ruling, payload, action, revision, tuple(differing))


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
    # Refuse before EC writes, not after: a write the store then cannot record is untraced.
    current = assessment_db.status(db_path)
    if not current.ok:
        raise assessment_db.AssessmentStoreError(f"assessment store {current.db_path} is not usable")
    registry = Path(registry)
    with tempfile.TemporaryDirectory(prefix="gepetto-handoff-") as scratch:
        directory = Path(scratch)
        if plan.action is HandoffAction.CREATE:
            done = _ec(registry, "intake", str(_write(directory, "intake.json", plan.payload)),
                       "--created-via", "assessment", python=python)
        else:
            done = _ec(registry, "intake-update",
                       str(_write(directory, "update.json", update_payload(plan.payload))), python=python)
    if done.returncode != 0:
        raise _refused(done)
    row = _export_row(registry, plan.payload["runtime_profile_id"], python=python)
    revision = ec_profile_revision(row)
    recorded = assessment_db.record_handoff(
        db_path, ruling_identity=ruling_identity, runtime_profile_id=row["runtime_profile_id"],
        profile_revision=revision, action=plan.action.value,
        handed_off_at=now or datetime.now(timezone.utc).isoformat())
    return HandoffResult(**(result | {"profile_revision": revision}), applied=True, recorded=recorded)
