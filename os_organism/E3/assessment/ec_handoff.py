"""Governed handoff of one adoption ruling to the EC Registry.

EC owns every Registry write, and Assessment holds no Registry write code
(`tests/test_registry_write_boundary.py`). The handoff therefore reaches EC only
through its operator CLI, run as a subprocess: `intake` to create,
`intake-update` to update, `export` to read a row back. Nothing here imports an
EC write surface.

**Plan (no `--apply`), isolated.** The plan touches no live database. The
Assessment store, the target Registry and the MK governance database are copied
as bytes (with `-wal`/`-shm`) into a scratch directory. The ruling and its run's
Subject are read from the store copy and projected (`project_recorded_run`). EC
then decides on the Registry copy, checking the client foreign key against the
governance copy (`--governance-db`). Bytes are copied, never opened: opening a
WAL database can fold its `-wal`, which is a write. A productive run
(`source_root`) copies each database transactionally consistent instead
(`_consistent_copy`, read-only backup), because sidecars copied one after
another are no snapshot of a live database, and binds every EC child to its
proven release (`bound_child_argv`: same interpreter, isolated import path,
neutral cwd).

| Registry copy | Action |
|---|---|
| no row with the profile id; `intake` accepted | CREATE |
| no row; `intake` refused only for placement columns it needs (`REQUIRED_FIELD_NULL` / `SCRIPT_NAME_NULL` on a placement key) | refused, `placement_incomplete` |
| row present; the ownership merge (below) equals the row | UNCHANGED |
| row present; a merged column differs; `intake-update` accepted | UPDATE |
| any other refusal (including `IDENTITY_CHANGE`) | refused, `ec_refused` |

**Ownership merge (UPDATE).** The base is the existing row.
- The behavioural columns (`OWNED_COLUMNS`) are the qualified Subject's. One the
  projection does not state is NULL and is cleared.
- `cli_flags.runtime` is derived completely from the Subject: a stale runtime
  flag is removed, and the namespace is removed when the Subject states none.
- Every other `cli_flags` namespace (`container`: mounts, env, env_names) and
  every placement column (`container_name`, `port`, the script names,
  `endpoint`, `health_url`, `client_id`) is the row's, unless the placement file
  states it. So an UPDATE placement needs only `client_id`.

**CREATE explicitness.** A new row has nothing to inherit. Its placement must
state every placement value EC's generator requires (`container_name`, `port`,
`start_script`, `stop_script`) and may carry a `container` section (for example
the HF-cache mount), or EC refuses before any write.

**Composed adoption.** EC checks the mixed release and returns a confirmation
digest. Even an equal row needs verified Device approval and synchronization.
A matching write receipt can complete interrupted recording.

**Plain apply.** CREATE runs `intake`, UPDATE runs `intake-update` with the merged
file, both against the target Registry and the named governance database. The
Assessment store then records `ruling_identity`, `runtime_profile_id`, the
resulting `profile_revision` and the action. UNCHANGED writes and records
nothing. Before EC writes, the store is asked with the same rule
(`assessment_db.check_handoff`): a recorded handoff with the same ruling,
profile, planned revision and action but another `handed_off_at` refuses with
`HandoffConflict`, and EC is never called (F158-12).

The Registry and governance paths are always explicit. There is no default, so
no caller reaches a productive database by omission.

**Calibration overrides (BL-158 WO-4-B, DP28).** A ruling whose run carries the
marker `CALIBRATION_OVERRIDE` (`assessment_db.read_run_markers`) is refused
(`calibration_override`) before EC is asked, plan or `--apply` alike.

**Integration notes (BL-158 WO-2-G).** The result carries the ruled run's
integration notes (`assessment_db.integration_notes`). They warn and never
refuse: the handoff proceeds and the CLI prints each note on stderr.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Mapping

from . import assessment_db
from .contracts import canonical_json
from .method_v2_summary import (
    NOTE_COLUMNS,
    PLACEMENT_KEYS,
    PROJECTED_COLUMNS,
    QUALIFICATION_COLUMNS,
    ProjectionError,
    ec_profile_revision,
    project_recorded_run,
    read_ec_cli_flags,
)

#: EC's operator CLI: the one entry through which a handoff validates and writes.
EC_REGISTRY_CLI = "os_organism.EC.registry.cli"
_REPO_ROOT = Path(__file__).resolve().parents[3]
#: `IntakeRefusal.__str__`: "<field>: <CODE> — <detail>", indented by the CLI.
_REFUSAL_LINE = re.compile(r"^\s+(?:(\S+): )?([A-Z][A-Z0-9_]+) — ", re.MULTILINE)
#: The behavioural columns a handoff owns outright (absent means NULL).
OWNED_COLUMNS: frozenset[str] = PROJECTED_COLUMNS - PLACEMENT_KEYS
#: The `cli_flags` namespace the qualified Subject owns; every other namespace is placement's.
SUBJECT_FLAGS = "runtime"
#: EC codes that, on a placement column, mean "the placement did not state it".
_PLACEMENT_GAP_CODES = frozenset({"REQUIRED_FIELD_NULL", "SCRIPT_NAME_NULL"})


class HandoffAction(StrEnum):
    CREATE = "CREATE"
    UPDATE = "UPDATE"
    UNCHANGED = "UNCHANGED"


class HandoffFailure(StrEnum):
    NO_RULING = "no_ruling"
    PROJECTION_REFUSED = "projection_refused"
    REGISTRY_MISSING = "registry_missing"
    GOVERNANCE_MISSING = "governance_missing"
    PLACEMENT_INCOMPLETE = "placement_incomplete"
    DISPLAY_NAME_COLLISION = "display_name_collision"
    EC_REFUSED = "ec_refused"
    #: BL-158 WO-4-B (DP28): the ruled run ran with calibration overrides.
    CALIBRATION_OVERRIDE = "calibration_override"
    #: BL-158 WO-7-B (DP58): the ruled benchmark is no longer CURRENT / QUALIFIED / of this revision.
    BENCHMARK_NOT_CURRENT = "benchmark_not_current"
    #: No transactionally consistent copy of a productive database.
    COPY_FAILED = "copy_failed"


class HandoffError(RuntimeError):
    """An apply interruption needs readback before any further effect."""

    def __init__(self, kind: HandoffFailure, detail: str) -> None:
        self.kind = kind
        super().__init__(f"{kind.value}: {detail}")


@dataclass(frozen=True, slots=True)
class HandoffResult:
    action: HandoffAction
    ruling_identity: str
    run_identity: str | None
    runtime_profile_id: str
    profile_revision: str
    applied: bool
    recorded: assessment_db.RecordOutcome | None = None
    differing_columns: tuple[str, ...] = ()
    integration_notes: tuple[assessment_db.IntegrationNote, ...] = ()
    #: WO-7-B: set for a benchmark-bound ruling (`run_identity` is then None).
    benchmark_identity: str | None = None
    productive: dict | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            **({"productive": self.productive} if self.productive else {}),
            "action": self.action.value, "ruling_identity": self.ruling_identity,
            "run_identity": self.run_identity, "benchmark_identity": self.benchmark_identity,
            "runtime_profile_id": self.runtime_profile_id,
            "profile_revision": self.profile_revision, "applied": self.applied,
            "recorded": None if self.recorded is None else self.recorded.value,
            "differing_columns": list(self.differing_columns),
            "integration_notes": [note.to_dict() for note in self.integration_notes],
        }


def _consistent_copy(source: Path, copy: Path) -> None:
    """A transactionally consistent copy of a possibly live WAL database (SQLite backup API).

    Live (`-wal` and `-shm` present): a read-only connection reads one WAL
    snapshot. It cannot checkpoint, so the database and its `-wal` stay
    byte-identical; only the `-shm` read marks move, the lock state every
    reader updates. Quiescent (neither present): an `immutable` read creates no
    sidecar, and a bracket proves nothing opened the database meanwhile; one
    that came alive is read again as live. A single sidecar is an unrecovered
    state and is refused.
    """
    wal, shm = (source.with_name(source.name + suffix) for suffix in ("-wal", "-shm"))
    for _ in range(2):
        live = wal.exists() and shm.exists()
        if not live and (wal.exists() or shm.exists()):
            raise HandoffError(HandoffFailure.COPY_FAILED, f"{source} has one WAL sidecar of two; recover it first")
        before = os.stat(source)
        try:
            reader = sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro{'' if live else '&immutable=1'}",
                                     uri=True)
            try:
                target = sqlite3.connect(copy)
                try:
                    reader.backup(target)
                finally:
                    target.close()
            finally:
                reader.close()
        except sqlite3.Error as error:
            raise HandoffError(HandoffFailure.COPY_FAILED, f"{source}: {error}") from error
        after = os.stat(source)
        if live or (not wal.exists() and not shm.exists()
                    and (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)):
            return
        for suffix in ("", "-wal", "-shm"):
            copy.with_name(copy.name + suffix).unlink(missing_ok=True)
    raise HandoffError(HandoffFailure.COPY_FAILED, f"{source} changed while it was copied")


def _copy_db(source: Path, directory: Path, *, consistent: bool = False) -> Path:
    """Copy a SQLite database for an isolated plan; never open it for writing.

    Development: its bytes and sidecars, never opened at all. A productive run
    (`consistent`): one transactionally consistent copy, because
    sidecars copied one after another are no snapshot of a live database.
    """
    directory.mkdir(parents=True, exist_ok=True)
    copy = directory / source.name
    if consistent:
        _consistent_copy(source, copy)
        return copy
    for suffix in ("", "-wal", "-shm"):
        sidecar = source.with_name(source.name + suffix)
        if sidecar.exists():
            shutil.copyfile(sidecar, copy.with_name(copy.name + suffix))
    return copy


def _ec(registry: Path, governance: Path, *args: str, python: str,
        source_root: Path | None = None) -> subprocess.CompletedProcess:
    """EC's operator CLI as a child. `source_root` (a productive run's proven
    release): the same interpreter bound to that release, from a neutral cwd."""
    arguments = ["--db", str(registry), "--governance-db", str(governance), *args]
    environment = dict(os.environ)
    environment["PYTHONIOENCODING"] = "utf-8"
    if source_root is None:
        environment["PYTHONPATH"] = os.pathsep.join(
            [str(_REPO_ROOT), *filter(None, [environment.get("PYTHONPATH")])])
        return subprocess.run([python, "-m", EC_REGISTRY_CLI, *arguments],
                              capture_output=True, text=True, encoding="utf-8", env=environment,
                              cwd=_REPO_ROOT, check=False)
    with tempfile.TemporaryDirectory(prefix="os-organism-ec-child-") as neutral:
        done = subprocess.run(assessment_db.bound_child_argv(python, source_root, EC_REGISTRY_CLI, *arguments),
                              capture_output=True, text=True, encoding="utf-8", env=environment,
                              cwd=neutral, check=False)
    refusal = assessment_db.unbound_child(done.returncode, done.stderr)
    if refusal is not None:
        raise refusal
    return done


def _refused(done: subprocess.CompletedProcess, *, creating: bool = False) -> HandoffError:
    detail = (done.stderr or done.stdout).strip() or f"EC exit {done.returncode}"
    found = _REFUSAL_LINE.findall(done.stderr or "")
    if creating and found and all(field in PLACEMENT_KEYS and code in _PLACEMENT_GAP_CODES
                                  for field, code in found):
        return HandoffError(HandoffFailure.PLACEMENT_INCOMPLETE,
                            "a CREATE placement must state every placement value EC's generator "
                            f"requires: {detail}")
    return HandoffError(HandoffFailure.EC_REFUSED, detail)


def _rows(registry: Path, governance: Path, *, python: str,
          source_root: Path | None = None) -> list[dict[str, Any]]:
    done = _ec(registry, governance, "export", python=python, source_root=source_root)
    if done.returncode != 0:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC export failed: {done.stderr.strip()}")
    return json.loads(done.stdout)["instances"]


def _export_row(registry: Path, governance: Path, profile_id: str, *, python: str,
                source_root: Path | None = None) -> dict[str, Any]:
    row = next((row for row in _rows(registry, governance, python=python, source_root=source_root)
                if row["runtime_profile_id"] == profile_id), None)
    if row is None:
        raise HandoffError(HandoffFailure.EC_REFUSED, f"EC did not return a row for {profile_id}")
    return row


def merged_cli_flags(existing: Any, stated: Any) -> dict[str, Any] | None:
    """`cli_flags` by ownership: the row's namespaces, `runtime` replaced by the
    Subject's (dropped when it states none), any namespace the placement states
    replaced by it. None when nothing is left."""
    merged = {name: section for name, section in read_ec_cli_flags(existing).items() if name != SUBJECT_FLAGS}
    merged.update(read_ec_cli_flags(stated))
    return merged or None


def update_payload(payload: Mapping[str, Any], existing: Mapping[str, Any]) -> dict[str, Any]:
    """The `intake-update` file: the ownership merge of the projection onto `existing`.

    Every owned column is stated (an explicit null clears a stale value);
    placement columns only when the placement states them, so the rest is
    inherited from the row.
    """
    update = {column: payload.get(column) for column in OWNED_COLUMNS}
    if ("composition" in read_ec_cli_flags(existing.get("cli_flags"))
            and "composition" not in read_ec_cli_flags(payload.get("cli_flags"))):
        raise HandoffError(HandoffFailure.PROJECTION_REFUSED,
                           "a legacy Subject cannot update a composed profile")
    update["cli_flags"] = merged_cli_flags(existing.get("cli_flags"), payload.get("cli_flags"))
    # WO-7-B: the sampling note likewise (stated only when the projection accepted server defaults).
    update.update({column: payload[column] for column in PLACEMENT_KEYS | QUALIFICATION_COLUMNS | NOTE_COLUMNS
                   if column in payload})
    return update


def _differs(existing: Mapping[str, Any], update: Mapping[str, Any]) -> list[str]:
    def same(column: str) -> bool:
        if column == "cli_flags":
            return read_ec_cli_flags(existing.get(column)) == read_ec_cli_flags(update.get(column))
        return existing.get(column) == update.get(column)
    return sorted(column for column in update if not same(column))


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
    #: What `--apply` hands EC: the projection (CREATE) or the merged update (UPDATE).
    request: Mapping[str, Any]
    #: The ruled run's integration notes (WO-2-G): a warning, never a refusal.
    integration_notes: tuple[assessment_db.IntegrationNote, ...] = ()
    evidence: dict | None = None
    preview: dict | None = None


def _require(path: str | Path, kind: HandoffFailure, what: str) -> Path:
    path = Path(path)
    if not path.is_file():
        raise HandoffError(kind, f"no {what} database at {path}")
    return path


def plan_projection(
    payload: Mapping[str, Any],
    *,
    registry: str | Path,
    governance: str | Path,
    python: str = sys.executable,
    source_root: Path | None = None,
) -> tuple[HandoffAction, str, tuple[str, ...], dict[str, Any]]:
    """EC's decision on one projected payload, made on copies only.

    Returns `(action, profile_revision, differing_columns, request)`. Neither
    `registry` nor `governance` is opened for writing: both are copied first,
    consistently when `source_root` marks a productive run (`_copy_db`).
    """
    registry = _require(registry, HandoffFailure.REGISTRY_MISSING, "Registry")
    governance = _require(governance, HandoffFailure.GOVERNANCE_MISSING, "governance")
    profile_id = payload["runtime_profile_id"]
    with tempfile.TemporaryDirectory(prefix="os-organism-handoff-") as scratch:
        directory = Path(scratch)
        consistent = source_root is not None
        registry_copy = _copy_db(registry, directory / "registry", consistent=consistent)
        governance_copy = _copy_db(governance, directory / "governance", consistent=consistent)
        rows = _rows(registry_copy, governance_copy, python=python, source_root=source_root)
        existing = next((row for row in rows if row["runtime_profile_id"] == profile_id), None)
        # F157-12: the derived display name must name ONE profile (CREATE and
        # UPDATE re-derive it), or the Router/UI lists two an operator cannot
        # tell apart.
        name = payload.get("model_display_name")
        # R3 (PL 2026-10-06): judged within the runtime family only. The UI
        # groups profiles by runtime and shows the release, so `vllm` and
        # `tensorrt` profiles of one model may share a name.
        taken = sorted(row["runtime_profile_id"] for row in rows
                       if name and row["runtime_profile_id"] != profile_id
                       and row.get("runtime") == payload.get("runtime") and row.get("model_display_name") == name)
        if taken:
            raise HandoffError(HandoffFailure.DISPLAY_NAME_COLLISION,
                               f"derived display name {name!r} is already used by {payload.get('runtime')} profile(s) {taken}; state a "
                               "placement display_name_suffix (same model, different configuration)")
        if existing is None:
            request, differing = dict(payload), ()
            done = _ec(registry_copy, governance_copy, "intake", str(_write(directory, "intake.json", request)),
                       "--created-via", "assessment", "--no-reconcile", python=python, source_root=source_root)
            if done.returncode != 0:
                raise _refused(done, creating=True)
            action = HandoffAction.CREATE
        else:
            try:
                request = update_payload(payload, existing)
                differing = tuple(_differs(existing, request))
            except ValueError as error:
                raise HandoffError(HandoffFailure.EC_REFUSED, str(error)) from None
            action = HandoffAction.UPDATE if differing else HandoffAction.UNCHANGED
            if differing:
                done = _ec(registry_copy, governance_copy, "intake-update",
                           str(_write(directory, "update.json", request)), "--no-reconcile", python=python,
                           source_root=source_root)
                if done.returncode != 0:
                    raise _refused(done)
        revision = ec_profile_revision(_export_row(registry_copy, governance_copy, profile_id, python=python,
                                                   source_root=source_root))
    return action, revision, differing, request


def _refuse_override(store: Path, run_identity: str) -> None:
    if assessment_db.CALIBRATION_OVERRIDE in (assessment_db.read_run_markers(store, run_identity) or ()):
        raise HandoffError(HandoffFailure.CALIBRATION_OVERRIDE,
                           f"run {run_identity} carries {assessment_db.CALIBRATION_OVERRIDE}; "
                           "it is never handoff truth")


def _benchmark_projection(store: Path, benchmark_identity: str, placement: Mapping[str, Any],
                          method_revision: str | None):
    """WO-7-B (DP58): a benchmark ruling projects the benchmark's Subject with its qualification, only
    while the benchmark is still CURRENT / QUALIFIED / of this revision, and only if no run backing it
    carried calibration overrides (a derivation never admits one; checked anyway)."""
    from .method_v2_summary import project_benchmark

    if method_revision is None:
        raise HandoffError(HandoffFailure.BENCHMARK_NOT_CURRENT,
                           "a benchmark ruling is handed off against the caller's current method revision")
    row = next((item for item in assessment_db.list_benchmarks(store)
                if item["benchmark_identity"] == benchmark_identity), None)
    refusal = assessment_db.benchmark_ruling_refusal(row, method_revision=method_revision)
    if refusal is not None:
        raise HandoffError(HandoffFailure.BENCHMARK_NOT_CURRENT, f"benchmark {benchmark_identity}: {refusal}")
    payload = assessment_db.read_benchmark(store, benchmark_identity)
    for run_identity in sorted({source["run_identity"] for source in payload.get("sources") or ()
                                if source.get("run_identity")}):
        _refuse_override(store, run_identity)
    try:
        projected = project_benchmark(store, benchmark_identity, placement)
    except ProjectionError as error:
        raise HandoffError(HandoffFailure.PROJECTION_REFUSED, str(error)) from error
    return projected, assessment_db.integration_notes(row["role_suitability_class"])


def _qualified(store, ruling, placement):
    """Rejoin the original release snapshot and direct benchmark, never the live Trial."""
    from . import candidates
    from .records import AdoptionRuling

    def require(ok):
        if not ok:
            raise ValueError("original qualified Production run and current adopted benchmark required")

    require(set(placement) == {"candidate", "approval"})
    AdoptionRuling(**{key: ruling[key] for key in AdoptionRuling._FIELDS})
    row, fields, local, payload, _ = candidates._candidate(canonical_json(placement["candidate"]))
    (benchmark,) = [b for b in assessment_db.list_benchmarks(store)
                    if b["subject_identity"] == ruling["subject_identity"] and b["state"] == "CURRENT"
                    and b["method_revision"] == candidates.METHOD_REVISION]
    require(not assessment_db.benchmark_ruling_refusal(benchmark, method_revision=candidates.METHOD_REVISION)
            and benchmark["origin_kind"] == "RUN" and benchmark["gate_verdict"] == "PASS"
            and benchmark["method_plan_identity"] == candidates.plan_identity()
            and ruling["benchmark_identity"] in (None, benchmark["benchmark_identity"]))
    run_id = benchmark["origin_run_identity"]
    require(run_id and ruling["run_identity"] in (None, run_id))
    full = assessment_db.read_benchmark(store, benchmark["benchmark_identity"])
    assessment_db._benchmark_row(full, benchmark["recorded_at"])
    require(full["origin"]["run_identity"] == run_id and full["subject_identity"] == ruling["subject_identity"]
            and full["benchmark_identity"] == benchmark["benchmark_identity"]
            and full["method_plan_identity"] == benchmark["method_plan_identity"]
            and full["method_revision"] == benchmark["method_revision"] and full["role_qualification"] == "QUALIFIED"
            and full["gate"]["workload"] == full["gate"]["governance"]["verdict"] == "PASS")
    _refuse_override(store, run_id)
    with closing(assessment_db.connect_read(store)) as conn:
        conn.row_factory = sqlite3.Row
        run = conn.execute(
            "SELECT r.*, s.subject_json, i.payload_json, d.disposition FROM qualification_runs r "
            "JOIN subjects s USING(subject_identity) JOIN instrument_snapshots i USING(snapshot_id) "
            "JOIN run_dispositions d USING(run_identity) WHERE run_identity = ?", (run_id,)).fetchone()
    require(run and run["disposition"] == "ADOPT" and run["subject_identity"] == ruling["subject_identity"]
            and ruling["qualification_identity"] in (None, run["qualification_identity"])
            and candidates._verdict(run, fields, local, row["profile_revision"], payload) == "qualified")
    snapshot = json.loads(run["payload_json"])
    revision = snapshot["repository"]["revision"]
    require(revision["status"] == "OBSERVED" and revision["source"] == "release.json commit"
            and re.fullmatch("[a-f0-9]{40}", revision["value"]))
    binding = snapshot["trial"]["binding"]
    evidence = dict(approval=placement["approval"], local_image=local, device_id=fields["hardware_provenance"]["device_id"],
                    expected_launch=binding["expected_launch"], run=run_id, benchmark=benchmark["benchmark_identity"],
                    qualification=run["qualification_identity"], snapshot=run["snapshot_id"], ruling=ruling)
    require(row["profile_revision"] == placement["approval"]["revision"])
    return dict(payload, worker_capable=True), evidence, assessment_db.integration_notes(run["role_suitability_class"])


def _productive_child(db, registry, governance, python, source_root, action, revision, request, evidence,
                      *, confirm=None, stamp=None):
    paths = dict(assessment=str(db), registry=str(registry), governance=str(governance))
    job = dict(paths=paths, confirm=confirm, action=action.value, revision=revision, request=request,
               stamp=stamp or datetime.now(timezone.utc).isoformat(), evidence=evidence,
               ruling=evidence["ruling"]["ruling_identity"])
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        if confirm is None:
            registry = _copy_db(Path(registry), root / "registry", consistent=True)
            governance = _copy_db(Path(governance), root / "governance", consistent=True)
        done = _ec(Path(registry), Path(governance), "intake", str(_write(root, "proposal.json", job)),
                   "--created-via", "assessment", "--confirmed-handoff", python=python, source_root=source_root)
    if done.returncode:
        detail = done.stderr.strip().splitlines()[-1][:300] if done.stderr.strip() else "EC unavailable"
        raise HandoffError(HandoffFailure.EC_REFUSED,
                           "EC handoff refused or uncertain, read back before retry: " + detail)
    return json.loads(done.stdout.strip().splitlines()[-1])


def plan_handoff(
    db_path: str | Path,
    ruling_identity: str,
    placement: Mapping[str, Any],
    *,
    registry: str | Path,
    governance: str | Path,
    python: str = sys.executable,
    method_revision: str | None = None,
    source_root: Path | None = None,
) -> HandoffPlan:
    """Decide CREATE / UPDATE / UNCHANGED with EC's own checks. Opens no live database for writing."""
    with tempfile.TemporaryDirectory(prefix="os-organism-handoff-store-") as scratch:
        store = _copy_db(Path(db_path), Path(scratch), consistent=source_root is not None)
        ruling = assessment_db.read_ruling(store, ruling_identity)
        if ruling is None:
            raise HandoffError(HandoffFailure.NO_RULING, f"no recorded ruling {ruling_identity!r}")
        subject = assessment_db.read_subject(store, ruling["subject_identity"])
        evidence = None
        if "composition" in subject.effective_launch_parameters:
            if source_root is None:
                raise HandoffError(HandoffFailure.EC_REFUSED, "composed adoption requires the active Production release")
            try:
                payload, evidence, notes = _qualified(store, ruling, placement)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                raise HandoffError(HandoffFailure.PROJECTION_REFUSED, str(exc)) from exc
        elif ruling["benchmark_identity"] is not None:
            payload, notes = _benchmark_projection(store, ruling["benchmark_identity"], placement, method_revision)
        else:
            # WO-4-B (DP28): a run with calibration overrides is never handoff truth, whatever was ruled.
            _refuse_override(store, ruling["run_identity"])
            disposition = assessment_db.read_dispositions(store).get(ruling["run_identity"], {})
            if disposition.get("disposition") in ("DELETE", "DEFER"):
                raise HandoffError(HandoffFailure.PROJECTION_REFUSED, "run deleted or deferred")
            try:
                payload = project_recorded_run(store, ruling["run_identity"], placement)
            except ProjectionError as error:
                raise HandoffError(HandoffFailure.PROJECTION_REFUSED, str(error)) from error
            notes = assessment_db.read_integration_notes(store, ruling["run_identity"]) or ()
    action, revision, differing, request = plan_projection(
        payload, registry=registry, governance=governance, python=python, source_root=source_root)
    preview = None
    if evidence:
        preview = _productive_child(db_path, registry, governance, python, source_root,
                                    action, revision, request, evidence)
    return HandoffPlan(ruling, payload, action, revision, differing, request, notes, evidence, preview)


def handoff(
    db_path: str | Path,
    ruling_identity: str,
    placement: Mapping[str, Any],
    *,
    registry: str | Path,
    governance: str | Path,
    apply: bool = False,
    confirm: str | None = None,
    now: str | None = None,
    python: str = sys.executable,
    method_revision: str | None = None,
    source_root: Path | None = None,
) -> HandoffResult:
    """Plan, and with `apply` carry out, one ruling's handoff to EC. `method_revision` (the
    caller's current one) is required for a benchmark-bound ruling (WO-7-B). `source_root`
    is a productive run's proven release: every EC child is bound to it and
    every plan copy is consistent; None (development) keeps the byte copies and the
    PYTHONPATH child."""
    plan = plan_handoff(db_path, ruling_identity, placement, registry=registry, governance=governance,
                        python=python, method_revision=method_revision, source_root=source_root)
    result = dict(action=plan.action, ruling_identity=ruling_identity,
                  run_identity=plan.ruling["run_identity"], benchmark_identity=plan.ruling["benchmark_identity"],
                  runtime_profile_id=plan.payload["runtime_profile_id"],
                  profile_revision=plan.profile_revision, differing_columns=plan.differing_columns,
                  integration_notes=plan.integration_notes)
    if plan.preview:
        view = plan.preview
        evidence = plan.evidence
        result.update(benchmark_identity=evidence["benchmark"], run_identity=evidence["run"])
        view.update(settings=plan.payload, coverage={k: len(v["manifest"]["members"])
                                                   for k, v in evidence["approval"]["inputs"].items()})
        if not apply:
            return HandoffResult(**result, applied=False, productive=view)
        if not view["state"]["covered"]:
            raise HandoffError(HandoffFailure.EC_REFUSED, "asset coverage requires separate verified intake")
        if not confirm or confirm != view["confirmation"]:
            raise HandoffError(HandoffFailure.EC_REFUSED, "confirm the current preview with --apply --confirm DIGEST")
        stamp = now or datetime.now(timezone.utc).isoformat()
        key = dict(ruling_identity=ruling_identity, runtime_profile_id=result["runtime_profile_id"],
                   profile_revision=plan.profile_revision)
        if plan.action is not HandoffAction.UNCHANGED:
            assessment_db.check_handoff(db_path, **key, action=plan.action.value, handed_off_at=stamp)
        if plan.action is HandoffAction.UNCHANGED and view["state"]["approved"] and view["state"]["synced"]:
            current = view
        else:
            current = _productive_child(db_path, registry, governance, python, source_root, plan.action,
                                        plan.profile_revision, plan.request, evidence, confirm=confirm, stamp=stamp)
        trace = current["trace"]
        recorded = None
        if trace:
            args = dict(**key, action=trace["action"], handed_off_at=trace["stamp"])
            recorded = assessment_db.check_handoff(db_path, **args)
            if recorded != assessment_db.RecordOutcome.ALREADY_RECORDED:
                recorded = assessment_db.record_handoff(db_path, **args)
        return HandoffResult(**result, applied=bool(current.get("committed") or current.get("sync")),
                             productive=current, recorded=recorded)
    if confirm is not None:
        raise HandoffError(HandoffFailure.EC_REFUSED, "unexpected productive confirmation")
    if not apply or plan.action is HandoffAction.UNCHANGED:
        return HandoffResult(**result, applied=False)
    # Refuse before EC writes, not after: a write the store then cannot record is untraced.
    current = assessment_db.status(db_path)
    if not current.ok:
        raise assessment_db.AssessmentStoreError(f"assessment store {current.db_path} is not usable")
    stamp = now or datetime.now(timezone.utc).isoformat()
    assessment_db.check_handoff(
        db_path, ruling_identity=ruling_identity, runtime_profile_id=plan.payload["runtime_profile_id"],
        profile_revision=plan.profile_revision, action=plan.action.value, handed_off_at=stamp)
    registry, governance = Path(registry), Path(governance)
    with tempfile.TemporaryDirectory(prefix="os-organism-handoff-") as scratch:
        directory = Path(scratch)
        if plan.action is HandoffAction.CREATE:
            done = _ec(registry, governance, "intake", str(_write(directory, "intake.json", plan.request)),
                       "--created-via", "assessment", python=python, source_root=source_root)
        else:
            done = _ec(registry, governance, "intake-update",
                       str(_write(directory, "update.json", plan.request)), python=python,
                       source_root=source_root)
    if done.returncode != 0:
        raise _refused(done, creating=plan.action is HandoffAction.CREATE)
    row = _export_row(registry, governance, plan.payload["runtime_profile_id"], python=python,
                      source_root=source_root)
    revision = ec_profile_revision(row)
    recorded = assessment_db.record_handoff(
        db_path, ruling_identity=ruling_identity, runtime_profile_id=row["runtime_profile_id"],
        profile_revision=revision, action=plan.action.value, handed_off_at=stamp)
    return HandoffResult(**(result | {"profile_revision": revision}), applied=True, recorded=recorded)
