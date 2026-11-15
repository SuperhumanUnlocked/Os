"""Lane provisioning: classify a dev lane's four stores write-free, then apply.

``plan_lane_state(lane_root, reference) -> LanePlan`` resolves the lane's state
root, probes every store file and sidecar for a holding process, copies them
into a scratch directory outside the lane and judges only the copies. It
returns an immutable ``LanePlan`` (EMPTY / PARTIAL / COMPLETE, per-store
findings, the ordered apply steps for EMPTY and PARTIAL) or raises
``LaneStateRefused`` with one named code per cause. No lane store is opened,
so the lane's state root stays byte-identical.

Every judgement is an owner's: schema, damage and identity come from
``startup_integrity.classify``; COMPLETE adds the governance semantic family
(MK ``RequiredRowCheck``, ``ReconstructionDriftCheck``, ``GrantsShapeCheck``
and EC ``CrossDbReferenceCheck``, wired as ``cli._startup_semantic`` wires
them) and the EC row validators (``InstanceWriteModel``, ``check_generatable``).
Assessment is judged with persistence checks only (no E3 import). No other
persistence module imports this one.

``apply_lane_state(plan, reference)`` is the write side: it re-plans, refuses a
changed plan, round-trips the topology serialization through MK's loader, then
runs exactly the plan's steps through the owners' writers and re-plans to
COMPLETE. A failing step stops the run without rollback; the next call resumes
through PARTIAL.
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from Gepetto.config.errors import ConfigSourceError
from Gepetto.EC.registry.consistency_scan import CrossDbReferenceCheck
from Gepetto.EC.registry.generator.core import check_generatable
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.tooling import InstanceWriteModel, RegistryTooling
from Gepetto.MK.governance.consistency_checks import (
    GrantsShapeCheck,
    ReconstructionDriftCheck,
    RequiredRowCheck,
)
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.MK.governance.topology_apply import apply_topology
from Gepetto.MK.governance.topology_local import (
    ClientTopology,
    TopologyFileError,
    load_client_topology,
)
from Gepetto.persistence._db import connect_read
from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import load_manifest as load_classification
from Gepetto.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    DbSpec,
    db_file_name,
    expected_version,
    make_auto_snapshot_hook,
)
from Gepetto.persistence.identity import read_identity_origin, stamp_identity
from Gepetto.persistence.lane_reference import LaneReference
from Gepetto.persistence.recovery import held_by_a_process
from Gepetto.persistence.resilience_policy import (
    ResiliencePolicy,
    load_resilience_policy,
)
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds
from Gepetto.persistence.seed_validation import (
    SemanticOperation,
    SemanticValidationContext,
)
from Gepetto.persistence.startup_integrity import IntegrityCategory, classify
from Gepetto.persistence.state_root import (
    productive_marker,
    registry_db_path,
    resolve_state_root,
    store_dir,
)

# The identity origin (``_sys_metadata.created_from``) apply stamps its stores with.
LANE_PROVISION_ORIGIN = "lane-provision"

# Apply order of the four stores; governance first (it is the only one seeded).
STORE_ORDER = ("governance", "registry", "access", "assessment")

# Every file SQLite may keep beside a store; all are probed and copied together.
_SIDECARS = ("-wal", "-shm", "-journal")

# Framework tables that are not domain content.
_FRAMEWORK_TABLES = ("_schema_version", "_sys_metadata")


class LaneStateRefusal(StrEnum):
    """Why a lane's state was refused. One code per cause."""

    STATE_ROOT_OUTSIDE_LANE = "STATE_ROOT_OUTSIDE_LANE"
    STATE_ROOT_PRODUCTIVE = "STATE_ROOT_PRODUCTIVE"
    SCRATCH_INSIDE_LANE = "SCRATCH_INSIDE_LANE"
    STORE_HELD = "STORE_HELD"
    STORE_NEEDS_MIGRATION = "STORE_NEEDS_MIGRATION"
    STORE_NEWER_THAN_CODE = "STORE_NEWER_THAN_CODE"
    STORE_DAMAGED = "STORE_DAMAGED"
    STORE_FOREIGN_IDENTITY = "STORE_FOREIGN_IDENTITY"
    TOPOLOGY_FILE_MISMATCH = "TOPOLOGY_FILE_MISMATCH"
    REGISTRY_NOT_COMPLETE = "REGISTRY_NOT_COMPLETE"
    STATE_UNCLASSIFIED = "STATE_UNCLASSIFIED"


class LaneStateRefused(Exception):
    """A refusal: ``code`` names the cause, ``subject`` the store, path or row."""

    def __init__(self, code: LaneStateRefusal, subject: str, detail: str) -> None:
        super().__init__(f"{code.value}: {subject}: {detail}")
        self.code = code
        self.subject = subject
        self.detail = detail


class LaneClass(StrEnum):
    EMPTY = "EMPTY"
    PARTIAL = "PARTIAL"
    COMPLETE = "COMPLETE"


class LaneStepKind(StrEnum):
    """The apply steps, in the order apply runs them (migrate -> seed -> stamp:
    a stamped governance store refuses its seed)."""

    MIGRATE = "migrate"
    GOVERNANCE_SEED = "governance_seed"
    STAMP = "stamp"
    TOPOLOGY_FILE = "topology_file"
    APPLY_TOPOLOGY = "apply_topology"  # roster, bindings and authz
    REGISTRY_IMPORT = "registry_import"


@dataclass(frozen=True)
class LaneStep:
    kind: LaneStepKind
    targets: tuple[str, ...]


@dataclass(frozen=True)
class StoreFinding:
    """What the copy of one store shows.

    ``present`` is False when the live file is absent; ``schema_ok`` is False
    for an absent store or one without schema. ``stamped``/``origin`` read the
    identity stamp (``origin`` is its ``created_from``). ``domain_rows`` counts
    rows outside the framework tables; ``seed_only`` is True when every row is
    a row the store's own seed writes (no seed: no row at all).
    """

    role: str
    db_path: Path
    present: bool
    schema_ok: bool
    current_version: int | None
    expected_version: int
    stamped: bool
    origin: str | None
    domain_rows: int
    seed_only: bool


@dataclass(frozen=True)
class LanePlan:
    """The classification. ``topology_file`` is ``absent`` or ``equal`` for
    EMPTY and PARTIAL and ``not_compared`` for COMPLETE; ``steps`` is empty
    for COMPLETE."""

    lane_class: LaneClass
    lane_root: Path
    state_root: Path
    stores: tuple[StoreFinding, ...]
    registry_rows: int
    topology_target: Path
    topology_file: str
    steps: tuple[LaneStep, ...]


def _refuse(code: LaneStateRefusal, subject: object, detail: str) -> LaneStateRefused:
    return LaneStateRefused(code, str(subject), detail)


# ---------------------------------------------------------------------------
# Roots and paths
# ---------------------------------------------------------------------------


def _bundle_root(lane: Path) -> Path:
    return lane / "Gepetto"


def _resolve_state_root(lane: Path) -> Path:
    try:
        root = Path(resolve_state_root(bundle_root=_bundle_root(lane))).resolve()
    except (ConfigSourceError, OSError, ValueError) as error:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, "state_root", str(error)) from error
    if not root.is_relative_to(lane):
        raise _refuse(LaneStateRefusal.STATE_ROOT_OUTSIDE_LANE, root,
                      f"not inside the lane {lane}")
    # Probed on a child, so a marker in the root itself counts as well as an ancestor's.
    if productive_marker(root / "lane-plan-probe") is not None:
        raise _refuse(LaneStateRefusal.STATE_ROOT_PRODUCTIVE, root,
                      "under a productive-state-root marker")
    return root


def _store_path(role: str, lane: Path) -> Path:
    bundle = _bundle_root(lane)
    if role == "registry":
        return Path(registry_db_path(bundle_root=bundle))
    return Path(store_dir(role, bundle_root=bundle)) / db_file_name(role)


def _files_of(db_path: Path) -> list[Path]:
    """The store file and its existing sidecars (live paths)."""
    files = [db_path] if db_path.exists() else []
    files += [p for p in (db_path.with_name(db_path.name + s) for s in _SIDECARS) if p.exists()]
    return files


def _probe(paths: dict[str, Path]) -> None:
    for role in STORE_ORDER:
        for path in _files_of(paths[role]):
            if held_by_a_process(path):
                raise _refuse(LaneStateRefusal.STORE_HELD, path, "held by a running process")


def _copy(role: str, live: Path, scratch: Path) -> Path:
    target_dir = scratch / role
    target_dir.mkdir()
    copy = target_dir / live.name
    try:
        for path in _files_of(live):
            shutil.copyfile(path, target_dir / path.name)
    except OSError as error:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, live, f"copy failed: {error}") from error
    return copy


# ---------------------------------------------------------------------------
# One store (on its copy)
# ---------------------------------------------------------------------------


def _domain_keys(db_path: Path) -> dict[str, set[tuple]]:
    """Per domain table, the set of primary-key tuples (whole row without a PK)."""
    with closing(connect_read(db_path)) as conn:
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ) if row[0] not in _FRAMEWORK_TABLES]
        keys: dict[str, set[tuple]] = {}
        for table in tables:
            info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
            pk = [col[1] for col in sorted(info, key=lambda c: c[5]) if col[5] > 0]
            cols = ", ".join(f'"{c}"' for c in (pk or [col[1] for col in info]))
            keys[table] = {tuple(r) for r in conn.execute(f'SELECT {cols} FROM "{table}"')}
    return keys


def _seed_reference(spec: DbSpec, version: int, scratch: Path) -> dict[str, set[tuple]]:
    """The domain keys a fresh migrate (+ seed) of ``spec`` writes, built in scratch."""
    ref = scratch / f"{spec.name}-seed-reference" / db_file_name(spec.name)
    ref.parent.mkdir()
    MigrationRunner(ref, spec.migrations_dir).migrate_up()
    if spec.seeds_dir is not None:
        apply_seeds(ref, seeds_dir=spec.seeds_dir, expected_version=version,
                    force=False, db_name=spec.name)
    return _domain_keys(ref)


def _judge_store(role: str, live: Path, scratch: Path, policy: ResiliencePolicy
                 ) -> tuple[StoreFinding, Path]:
    spec = dataclasses.replace(DEFAULT_DB_REGISTRY[role], db_path=live)
    version = expected_version(spec)
    absent = StoreFinding(role, live, False, False, None, version, False, None, 0, True)
    if not live.exists():
        return absent, live
    copy = _copy(role, live, scratch)
    result = classify(copy, expected_version=version, db_role=spec.db_role,
                      schema_owner=spec.schema_owner, policy=policy, db_name=role)
    detail = f"{role}: {result.detail}"
    if result.failure_class == "missing_empty":
        return dataclasses.replace(absent, present=True), copy
    if result.failure_class == "file_header_corruption":
        raise _refuse(LaneStateRefusal.STORE_DAMAGED, live, detail)
    if result.failure_class == "schema_drift":
        code = (LaneStateRefusal.STORE_NEWER_THAN_CODE if result.raw_state == "code_too_old"
                else LaneStateRefusal.STORE_NEEDS_MIGRATION)
        raise _refuse(code, live, detail)
    if result.failure_class == "non_authoritative_db":
        raise _refuse(LaneStateRefusal.STORE_FOREIGN_IDENTITY, live, detail)
    if result.category is not IntegrityCategory.OK:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, live,
                      f"{role}: {result.setup_state or result.failure_class}: {result.detail}")

    stamped = result.setup_state != "unstamped"
    keys = _domain_keys(copy)
    reference = _seed_reference(spec, version, scratch)
    seed_only = all(rows <= reference.get(table, set()) for table, rows in keys.items())
    return StoreFinding(
        role=role, db_path=live, present=True, schema_ok=True,
        current_version=result.current_version, expected_version=version,
        stamped=stamped, origin=read_identity_origin(copy) if stamped else None,
        domain_rows=sum(len(rows) for rows in keys.values()), seed_only=seed_only,
    ), copy


def _registry_rows(finding: StoreFinding, copy: Path) -> list:
    if not finding.schema_ok:
        return []
    store = RegistryStore(copy)  # the scratch copy; opening it writes only there
    try:
        return store.list_instances()
    finally:
        store.close()


# ---------------------------------------------------------------------------
# COMPLETE
# ---------------------------------------------------------------------------


def _check_complete(findings: dict[str, StoreFinding], copies: dict[str, Path],
                    rows: list, reference: LaneReference, scratch: Path,
                    policy: ResiliencePolicy) -> None:
    for role in STORE_ORDER:
        found = findings[role]
        if not (found.schema_ok and found.stamped):
            raise _refuse(LaneStateRefusal.REGISTRY_NOT_COMPLETE, role,
                          "absent or without schema" if not found.schema_ok else "unstamped")

    spec = dataclasses.replace(DEFAULT_DB_REGISTRY["governance"], db_path=copies["governance"])
    subject = {"tables": project_curated(
        copies["governance"], load_classification(spec.manifest_path),
        classes=frozenset({"seedable-public"}))}
    workdir = scratch / "oracle"
    workdir.mkdir()
    try:
        oracle = build_reconstruction_oracle(workdir, topology_path=reference.topology_target)
    except Exception:  # an unbuildable oracle is the checks' own "unavailable"
        oracle = None
    ctx = SemanticValidationContext(
        operation=SemanticOperation.STARTUP, target_db="governance", subject=subject,
        counterparts={"registry": copies["registry"], "governance": copies["governance"]},
        oracle=oracle,
    )
    result = classify(
        copies["governance"], expected_version=findings["governance"].expected_version,
        db_role=spec.db_role, schema_owner=spec.schema_owner, policy=policy,
        db_name="governance",
        semantic_checks=[CrossDbReferenceCheck(), RequiredRowCheck(),
                         ReconstructionDriftCheck(), GrantsShapeCheck()],
        semantic_context=ctx,
    )
    if result.failure_class != "ok":
        raise _refuse(LaneStateRefusal.REGISTRY_NOT_COMPLETE, "governance",
                      f"{result.failure_class}: {result.detail}")

    for instance in rows:
        pid = instance.runtime_profile_id
        try:
            InstanceWriteModel.model_validate(dataclasses.asdict(instance))
        except ValidationError as error:
            first = error.errors()[0]
            field = ".".join(str(part) for part in first["loc"])
            raise _refuse(LaneStateRefusal.REGISTRY_NOT_COMPLETE, f"{pid}.{field}",
                          first["msg"]) from error
        refusals = check_generatable(instance)
        if refusals:
            raise _refuse(LaneStateRefusal.REGISTRY_NOT_COMPLETE, pid, "; ".join(
                f"{r.code} {list(r.missing_fields)}" for r in refusals))


# ---------------------------------------------------------------------------
# EMPTY / PARTIAL
# ---------------------------------------------------------------------------


def _own_build(found: StoreFinding) -> bool:
    if not found.schema_ok:
        return True
    if found.stamped:
        return found.origin == LANE_PROVISION_ORIGIN
    return found.seed_only


def _topology_file(reference: LaneReference) -> str:
    target = reference.topology_target
    if not target.exists():
        return "absent"
    try:
        live = load_client_topology(target)
    except (TopologyFileError, OSError, ValueError) as error:
        raise _refuse(LaneStateRefusal.TOPOLOGY_FILE_MISMATCH, target, str(error)) from error
    expected = reference.topology
    if (live.version, live.clients) != (expected.version, expected.clients):
        have = {c.client_id: c for c in live.clients}
        want = {c.client_id: c for c in expected.clients}
        differing = sorted(cid for cid in have.keys() | want.keys()
                           if have.get(cid) != want.get(cid)) or ["version or order"]
        raise _refuse(LaneStateRefusal.TOPOLOGY_FILE_MISMATCH, target,
                      f"differs from the lane reference: {differing}")
    return "equal"


def _steps(findings: dict[str, StoreFinding], topology_file: str) -> tuple[LaneStep, ...]:
    def roles(keep: Callable[[StoreFinding], bool]) -> tuple[str, ...]:
        return tuple(role for role in STORE_ORDER if keep(findings[role]))

    governance = findings["governance"]
    steps = [
        LaneStep(LaneStepKind.MIGRATE, roles(lambda f: not f.schema_ok)),
        LaneStep(LaneStepKind.GOVERNANCE_SEED,
                 ("governance",) if governance.domain_rows == 0 else ()),
        LaneStep(LaneStepKind.STAMP, roles(lambda f: not f.stamped)),
        LaneStep(LaneStepKind.TOPOLOGY_FILE,
                 ("topology",) if topology_file == "absent" else ()),
        LaneStep(LaneStepKind.APPLY_TOPOLOGY, ("governance",)),
        LaneStep(LaneStepKind.REGISTRY_IMPORT, ("registry",)),
    ]
    return tuple(step for step in steps if step.targets)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def plan_lane_state(lane_root: Path, reference: LaneReference) -> LanePlan:
    """Classify the lane's four stores; return the plan or raise ``LaneStateRefused``.

    Order: state root, scratch, held-store probe (before any copy), copy and
    judge each store, then the class. The first refusal stops it.
    """
    lane = Path(lane_root).resolve()
    state_root = _resolve_state_root(lane)
    paths = {role: _store_path(role, lane) for role in STORE_ORDER}
    scratch = Path(tempfile.mkdtemp(prefix="lane-plan-")).resolve()
    try:
        if scratch.is_relative_to(lane):
            raise _refuse(LaneStateRefusal.SCRATCH_INSIDE_LANE, scratch,
                          "the copies must live outside the lane")
        _probe(paths)
        policy = load_resilience_policy().policy
        findings: dict[str, StoreFinding] = {}
        copies: dict[str, Path] = {}
        for role in STORE_ORDER:
            findings[role], copies[role] = _judge_store(role, paths[role], scratch, policy)
        rows = _registry_rows(findings["registry"], copies["registry"])

        if rows:
            _check_complete(findings, copies, rows, reference, scratch, policy)
            lane_class, topology_file, steps = LaneClass.COMPLETE, "not_compared", ()
        else:
            if not all(not f.schema_ok for f in findings.values()):
                lane_class = LaneClass.PARTIAL
                for role in STORE_ORDER:
                    found = findings[role]
                    if not _own_build(found):
                        raise _refuse(
                            LaneStateRefusal.STATE_UNCLASSIFIED, role,
                            f"not this command's own build (stamped={found.stamped}, "
                            f"origin={found.origin!r}, domain_rows={found.domain_rows})")
                governance = findings["governance"]
                if governance.stamped and governance.domain_rows == 0:
                    raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, "governance",
                                  "stamped without its seed row: the seed would refuse")
            else:
                lane_class = LaneClass.EMPTY
            topology_file = _topology_file(reference)
            steps = _steps(findings, topology_file)
        return LanePlan(
            lane_class=lane_class, lane_root=lane, state_root=state_root,
            stores=tuple(findings[role] for role in STORE_ORDER),
            registry_rows=len(rows), topology_target=reference.topology_target,
            topology_file=topology_file, steps=steps,
        )
    except sqlite3.DatabaseError as error:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, "store copy", str(error)) from error
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------

# The actor apply writes as (GovernanceTooling audit columns).
_APPLY_ACTOR = LANE_PROVISION_ORIGIN


class LaneApplyRefusal(StrEnum):
    """Why an apply stopped. ``STEP_FAILED`` may leave a partial lane: the next
    call resumes it through PARTIAL."""

    PLAN_CHANGED = "PLAN_CHANGED"
    TOPOLOGY_ROUNDTRIP_MISMATCH = "TOPOLOGY_ROUNDTRIP_MISMATCH"
    STEP_FAILED = "STEP_FAILED"
    NOT_COMPLETE_AFTER_APPLY = "NOT_COMPLETE_AFTER_APPLY"


class LaneApplyRefused(Exception):
    """An apply stop: ``step`` is the step kind (``None`` before the first write),
    ``subject`` the store, file or client it concerns."""

    def __init__(self, code: LaneApplyRefusal, step: LaneStepKind | None, subject: str,
                 detail: str) -> None:
        where = f"{step.value}: " if step is not None else ""
        super().__init__(f"{code.value}: {where}{subject}: {detail}")
        self.code = code
        self.step = step
        self.subject = subject
        self.detail = detail


@dataclass(frozen=True)
class LaneApplyResult:
    """``steps_run`` are the steps executed (empty for a COMPLETE NOOP);
    ``final`` is the re-plan after the last step (always COMPLETE)."""

    initial_class: LaneClass
    steps_run: tuple[LaneStep, ...]
    final: LanePlan

    @property
    def noop(self) -> bool:
        return not self.steps_run


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _serialize_topology(topology: ClientTopology) -> str:
    """The MK topology-file form of ``topology`` (every field MK's loader reads)."""
    return json.dumps({
        "version": topology.version,
        "clients": [dataclasses.asdict(client) for client in topology.clients],
    }, indent=2) + "\n"


def _check_roundtrip(path: Path, expected: ClientTopology, step: LaneStepKind | None) -> None:
    try:
        loaded = load_client_topology(path)
    except (TopologyFileError, OSError, ValueError) as error:
        raise LaneApplyRefused(LaneApplyRefusal.TOPOLOGY_ROUNDTRIP_MISMATCH, step,
                               str(path), str(error)) from error
    if loaded.template_only or (loaded.version, loaded.clients) != (
            expected.version, expected.clients):
        raise LaneApplyRefused(LaneApplyRefusal.TOPOLOGY_ROUNDTRIP_MISMATCH, step, str(path),
                               "MK's loader does not read back the lane reference topology")


def _preflight_serialization(reference: LaneReference) -> str:
    text = _serialize_topology(reference.topology)
    scratch = Path(tempfile.mkdtemp(prefix="lane-apply-")).resolve()
    try:
        probe = scratch / reference.topology_target.name
        probe.write_text(text, encoding="utf-8")
        _check_roundtrip(probe, reference.topology, None)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return text


def _write_topology_file(reference: LaneReference, text: str) -> None:
    target = reference.topology_target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    _check_roundtrip(target, reference.topology, LaneStepKind.TOPOLOGY_FILE)


def _run_step(step: LaneStep, target: str, lane: Path, reference: LaneReference,
              topology_text: str) -> None:
    spec = DEFAULT_DB_REGISTRY[target] if target in STORE_ORDER else None
    path = _store_path(target, lane) if spec is not None else None
    if step.kind is LaneStepKind.MIGRATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        MigrationRunner(path, spec.migrations_dir).migrate_up()
    elif step.kind is LaneStepKind.GOVERNANCE_SEED:
        apply_seeds(path, seeds_dir=spec.seeds_dir, expected_version=expected_version(spec),
                    force=False, db_name=spec.name)
    elif step.kind is LaneStepKind.STAMP:
        stamp_identity(path, db_role=spec.db_role, schema_owner=spec.schema_owner,
                       created_from=LANE_PROVISION_ORIGIN)
    elif step.kind is LaneStepKind.TOPOLOGY_FILE:
        _write_topology_file(reference, topology_text)
    elif step.kind is LaneStepKind.APPLY_TOPOLOGY:
        apply_topology(reference.topology, store=MKStore(path), tooling=GovernanceTooling(path),
                       manifest=_thaw(reference.authz_manifest), reset_grants=True,
                       actor=_APPLY_ACTOR)
    elif step.kind is LaneStepKind.REGISTRY_IMPORT:
        store = RegistryStore(path)
        try:
            RegistryTooling(
                store, mk_store=MKStore(_store_path("governance", lane)), reconcile_hook=None,
                snapshot_hook=make_auto_snapshot_hook("registry", path),
            ).import_instances(list(reference.registry_rows), clear_first=True)
        finally:
            store.close()


def apply_lane_state(plan: LanePlan, reference: LaneReference) -> LaneApplyResult:
    """Build or resume the lane's state; return the result or raise.

    Re-plans first (``LaneStateRefused`` propagates; a different class or step
    list is ``PLAN_CHANGED``). COMPLETE is a NOOP. Otherwise: the topology
    serialization round-trips through MK's loader in scratch, the held-store
    probe runs again, then exactly the plan's steps run in order. A failing step
    is ``STEP_FAILED`` (step and store named; no rollback). The re-plan after
    the last step must be COMPLETE, else ``NOT_COMPLETE_AFTER_APPLY``.
    """
    lane = plan.lane_root
    current = plan_lane_state(lane, reference)
    if (current.lane_class, current.steps) != (plan.lane_class, plan.steps):
        raise LaneApplyRefused(
            LaneApplyRefusal.PLAN_CHANGED, None, str(lane),
            f"planned {plan.lane_class.value} {[s.kind.value for s in plan.steps]}, "
            f"now {current.lane_class.value} {[s.kind.value for s in current.steps]}")
    if current.lane_class is LaneClass.COMPLETE:
        return LaneApplyResult(LaneClass.COMPLETE, (), current)

    topology_text = _preflight_serialization(reference)
    _probe({role: _store_path(role, lane) for role in STORE_ORDER})
    for step in current.steps:
        for target in step.targets:
            try:
                _run_step(step, target, lane, reference, topology_text)
            except LaneApplyRefused:
                raise
            except Exception as error:  # every writer's refusal stops the run
                raise LaneApplyRefused(LaneApplyRefusal.STEP_FAILED, step.kind, target,
                                       f"{type(error).__name__}: {error}") from error

    try:
        final = plan_lane_state(lane, reference)
    except LaneStateRefused as refused:
        raise LaneApplyRefused(LaneApplyRefusal.NOT_COMPLETE_AFTER_APPLY, None, refused.subject,
                               str(refused)) from refused
    if final.lane_class is not LaneClass.COMPLETE:
        raise LaneApplyRefused(LaneApplyRefusal.NOT_COMPLETE_AFTER_APPLY, None, str(lane),
                               f"re-plan is {final.lane_class.value}")
    return LaneApplyResult(current.lane_class, current.steps, final)


__all__ = [
    "LANE_PROVISION_ORIGIN",
    "LaneApplyRefusal",
    "LaneApplyRefused",
    "LaneApplyResult",
    "LaneClass",
    "LanePlan",
    "LaneStateRefusal",
    "LaneStateRefused",
    "LaneStep",
    "LaneStepKind",
    "STORE_ORDER",
    "StoreFinding",
    "apply_lane_state",
    "plan_lane_state",
]
