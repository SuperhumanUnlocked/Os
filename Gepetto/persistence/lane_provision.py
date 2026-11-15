"""Lane provisioning, read side: classify a dev lane's four stores, write-free.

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
"""
from __future__ import annotations

import dataclasses
import shutil
import sqlite3
import tempfile
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import ValidationError

from Gepetto.config.errors import ConfigSourceError
from Gepetto.EC.registry.consistency_scan import CrossDbReferenceCheck
from Gepetto.EC.registry.generator.core import check_generatable
from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.tooling import InstanceWriteModel
from Gepetto.MK.governance.consistency_checks import (
    GrantsShapeCheck,
    ReconstructionDriftCheck,
    RequiredRowCheck,
)
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from Gepetto.MK.governance.topology_local import TopologyFileError, load_client_topology
from Gepetto.persistence._db import connect_read
from Gepetto.persistence.baseline import project_curated
from Gepetto.persistence.classification import load_manifest as load_classification
from Gepetto.persistence.db_registry import (
    DEFAULT_DB_REGISTRY,
    DbSpec,
    db_file_name,
    expected_version,
)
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
    APPLY_TOPOLOGY = "apply_topology"  # roster, bindings, authz and limits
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


def _origin(copy: Path) -> str | None:
    with closing(connect_read(copy)) as conn:
        row = conn.execute("SELECT created_from FROM _sys_metadata WHERE id = 1").fetchone()
    return None if row is None else row[0]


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
        stamped=stamped, origin=_origin(copy) if stamped else None,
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
            lane_class=lane_class, state_root=state_root,
            stores=tuple(findings[role] for role in STORE_ORDER),
            registry_rows=len(rows), topology_target=reference.topology_target,
            topology_file=topology_file, steps=steps,
        )
    except sqlite3.DatabaseError as error:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, "store copy", str(error)) from error
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


__all__ = [
    "LANE_PROVISION_ORIGIN",
    "LaneClass",
    "LanePlan",
    "LaneStateRefusal",
    "LaneStateRefused",
    "LaneStep",
    "LaneStepKind",
    "STORE_ORDER",
    "StoreFinding",
    "plan_lane_state",
]
