"""Lane reset: replace Registry and Governance of a dev lane, rebuild them through apply.

Removing a store is the exclusivity gate (it fails while any connection holds
the file); Access and Assessment are only ever read. Only the CLI handler
imports this module, inside the function.
"""
from __future__ import annotations

import dataclasses
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from os_organism.MK.governance.store import MKStore
from os_organism.persistence._db import remove_wal_sidecars
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.lane_provision import (
    _SIDECARS,
    STORE_ORDER,
    LaneApplyRefused,
    LaneApplyResult,
    LaneClass,
    LanePlan,
    LaneStateRefusal,
    LaneStateRefused,
    LaneStep,
    LaneStepKind,
    StoreFinding,
    _bundle_root,
    _files_of,
    _judge_store,
    _probe,
    _refuse,
    _registry_rows,
    _resolve_state_root,
    _store_path,
    apply_lane_state,
    plan_lane_state,
)
from os_organism.persistence.lane_reference import LaneReference
from os_organism.persistence.recovery import first_valid, scan_restore_candidates
from os_organism.persistence.resilience_policy import load_resilience_policy
from os_organism.persistence.snapshot import _DEFAULT_KEEP
from os_organism.persistence.snapshot_producer import produce_validated_snapshot

logger = logging.getLogger(__name__)

# Replaced in this order (snapshots and removal: Registry first, Governance second).
RESET_STORES = ("registry", "governance")
# Only ever read by a reset.
RESET_KEPT = ("access", "assessment")
PRE_RESET_TAG = "pre_reset"
POST_RESET_TAG = "post_reset"

# The plan a lane without Registry and Governance must have: anything else means
# a kept store is not this command's own build (a lane built by other means).
RESET_REBUILD_STEPS = (
    LaneStep(LaneStepKind.MIGRATE, ("governance", "registry")),
    LaneStep(LaneStepKind.GOVERNANCE_SEED, ("governance",)),
    LaneStep(LaneStepKind.STAMP, ("governance", "registry")),
    LaneStep(LaneStepKind.TOPOLOGY_FILE, ("topology",)),
    LaneStep(LaneStepKind.APPLY_TOPOLOGY, ("governance",)),
    LaneStep(LaneStepKind.REGISTRY_IMPORT, ("registry",)),
)
_REBUILD_POINTER = 'rebuild the lane per os_organism/persistence/FACT_SHEET.md "Lane state rebuild"'

# Recovery restores the lexicographically last valid snapshot name, and within
# one timestamp second "pre_reset" sorts after "post_reset". A post_reset
# snapshot that is not recovery's first candidate is therefore named again in a
# later second; bounded, the clock moves within a few attempts.
_ORDER_ATTEMPTS = 12
_ORDER_WAIT_SECONDS = 0.5

# Moved-aside topology files kept: as many as the snapshot primitive keeps
# pre_reset snapshots of Governance (the reset passes no ``keep``).
TOPOLOGY_ASIDE_KEEP = _DEFAULT_KEEP
_ASIDE_STAMP = r"\.pre-reset\.\d{8}T\d{6}Z"


class LaneResetRefusal(StrEnum):
    """Why a reset stopped. Up to ``RESET_NOT_CONFIRMED`` nothing was changed;
    later codes carry the restore points written so far."""

    RESET_DROPS_CLIENT = "RESET_DROPS_CLIENT"
    RESET_DROPS_PROFILE = "RESET_DROPS_PROFILE"
    RESET_REBUILD_NOT_OWN = "RESET_REBUILD_NOT_OWN"
    RESET_STORE_UNSTAMPED = "RESET_STORE_UNSTAMPED"
    RESET_STORE_LEFTOVER = "RESET_STORE_LEFTOVER"
    RESET_STATE_CHANGED = "RESET_STATE_CHANGED"
    RESET_NOT_CONFIRMED = "RESET_NOT_CONFIRMED"
    RESET_SNAPSHOT_FAILED = "RESET_SNAPSHOT_FAILED"
    RESET_STORE_HELD = "RESET_STORE_HELD"
    RESET_STEP_FAILED = "RESET_STEP_FAILED"
    RESET_RECOVERY_ORDER = "RESET_RECOVERY_ORDER"


class LaneResetRefused(Exception):
    """A reset stop: ``subject`` is the store, file or ID list; ``restore_points``
    the snapshots and the moved-aside topology file written before the stop."""

    def __init__(self, code: LaneResetRefusal, subject: str, detail: str,
                 restore_points: tuple[Path, ...] = ()) -> None:
        super().__init__(f"{code.value}: {subject}: {detail}")
        self.code = code
        self.subject = subject
        self.detail = detail
        self.restore_points = restore_points


@dataclass(frozen=True)
class ResetStore:
    role: str
    db_path: Path
    present: bool


@dataclass(frozen=True)
class LaneResetPlan:
    """The reset preview. ``refusals`` are the pre-change refusals that apply
    (``reset_lane_state`` raises the first); ``confirmation`` is the exact line
    the operator types."""

    lane_root: Path
    state_root: Path
    replaced: tuple[ResetStore, ...]
    kept: tuple[str, ...]
    topology_target: Path
    topology_present: bool
    client_ids: tuple[str, ...]
    profile_ids: tuple[str, ...]
    dropped_client_ids: tuple[str, ...]
    dropped_profile_ids: tuple[str, ...]
    rebuild_steps: tuple[LaneStep, ...]
    refusals: tuple[LaneResetRefused, ...]
    confirmation: str


@dataclass(frozen=True)
class LaneResetResult:
    """``topology_aside`` is ``None`` when the lane had no topology file;
    ``prune_failed`` names older aside files that could not be removed."""

    pre_reset: tuple[Path, ...]
    topology_aside: Path | None
    applied: LaneApplyResult
    post_reset: tuple[Path, ...]
    prune_failed: tuple[Path, ...] = ()


def _reset_refuse(code: LaneResetRefusal, subject: object, detail: str,
                  restore_points: list[Path] | tuple[Path, ...] = ()) -> LaneResetRefused:
    return LaneResetRefused(code, str(subject), detail, tuple(restore_points))


def _leftovers(db_path: Path) -> list[Path]:
    return [p for p in (db_path.with_name(db_path.name + s) for s in _SIDECARS) if p.exists()]


def _current_ids(findings: dict[str, StoreFinding], copies: dict[str, Path]
                 ) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Every client row (inactive included) and every profile row, read from
    the copies."""
    clients = (tuple(c.client_id for c in MKStore(copies["governance"]).list_clients())
               if findings["governance"].schema_ok else ())
    profiles = tuple(i.runtime_profile_id
                     for i in _registry_rows(findings["registry"], copies["registry"]))
    return clients, profiles


def _rebuild_plan(lane: Path, reference: LaneReference, scratch: Path) -> LanePlan:
    """``plan_lane_state`` on a scratch lane: the lane's bundle config, copies of
    the kept stores, no Registry, no Governance and no topology file."""
    scratch_lane = scratch / "lane"
    config = _bundle_root(scratch_lane) / "config"
    config.mkdir(parents=True)
    for source in sorted((_bundle_root(lane) / "config").glob("*.json")):
        shutil.copyfile(source, config / source.name)
    for role in RESET_KEPT:
        target = _store_path(role, scratch_lane)
        target.parent.mkdir(parents=True, exist_ok=True)
        for path in _files_of(_store_path(role, lane)):
            shutil.copyfile(path, target.parent / path.name)
    topology = scratch_lane / reference.topology_target.relative_to(lane)
    return plan_lane_state(scratch_lane, dataclasses.replace(reference, topology_target=topology))


def plan_lane_reset(lane_root: Path, reference: LaneReference) -> LaneResetPlan:
    """Write-free (copies only). Raises ``LaneStateRefused`` for a lane it cannot
    judge; every other pre-change refusal is listed in ``refusals``, so the
    preview shows them all."""
    lane = Path(lane_root).resolve()
    state_root = _resolve_state_root(lane)
    paths = {role: _store_path(role, lane) for role in STORE_ORDER}
    scratch = Path(tempfile.mkdtemp(prefix="lane-reset-")).resolve()
    try:
        if scratch.is_relative_to(lane):
            raise _refuse(LaneStateRefusal.SCRATCH_INSIDE_LANE, scratch,
                          "the copies must live outside the lane")
        _probe(paths)
        policy = load_resilience_policy().policy
        refusals: list[LaneResetRefused] = []
        findings: dict[str, StoreFinding] = {}
        copies: dict[str, Path] = {}
        for role in RESET_STORES:
            live = paths[role]
            journal = live.with_name(live.name + "-journal")
            stray = [] if live.exists() else _leftovers(live)
            if journal.exists() or stray:
                refusals.append(_reset_refuse(
                    LaneResetRefusal.RESET_STORE_LEFTOVER,
                    journal if journal.exists() else stray[0],
                    "a rollback journal, or a sidecar without its store; let SQLite or "
                    "`recover` settle it first"))
            findings[role], copies[role] = _judge_store(role, live, scratch, policy)
            if findings[role].schema_ok and not findings[role].stamped:
                refusals.append(_reset_refuse(
                    LaneResetRefusal.RESET_STORE_UNSTAMPED, live,
                    "a snapshot of an unstamped store cannot be restored; stamp it first "
                    f"(python -m os_organism.persistence stamp --db {role})"))
        clients, profiles = _current_ids(findings, copies)
        dropped_clients = tuple(sorted(set(clients) - set(reference.client_ids)))
        dropped_profiles = tuple(sorted(set(profiles) - set(reference.profile_ids)))
        if dropped_clients:
            refusals.append(_reset_refuse(
                LaneResetRefusal.RESET_DROPS_CLIENT, ",".join(dropped_clients),
                "current client IDs (inactive included) are missing from the lane reference"))
        if dropped_profiles:
            refusals.append(_reset_refuse(
                LaneResetRefusal.RESET_DROPS_PROFILE, ",".join(dropped_profiles),
                "current profile IDs are missing from the lane reference"))
        rebuild_steps: tuple[LaneStep, ...] = ()
        try:
            rebuild = _rebuild_plan(lane, reference, scratch)
            rebuild_steps = rebuild.steps
            if (rebuild.lane_class, rebuild.steps) != (LaneClass.PARTIAL, RESET_REBUILD_STEPS):
                refusals.append(_reset_refuse(
                    LaneResetRefusal.RESET_REBUILD_NOT_OWN, "access, assessment",
                    f"without Registry and Governance the lane plans "
                    f"{rebuild.lane_class.value} {[s.kind.value for s in rebuild.steps]}, "
                    f"not the rebuild; {_REBUILD_POINTER}"))
        except LaneStateRefused as refused:
            refusals.append(_reset_refuse(
                LaneResetRefusal.RESET_REBUILD_NOT_OWN, refused.subject,
                f"without Registry and Governance the lane is refused ({refused}); "
                f"{_REBUILD_POINTER}"))
        return LaneResetPlan(
            lane_root=lane, state_root=state_root,
            replaced=tuple(ResetStore(role, paths[role], findings[role].present)
                           for role in RESET_STORES),
            kept=RESET_KEPT, topology_target=reference.topology_target,
            topology_present=reference.topology_target.exists(),
            client_ids=clients, profile_ids=profiles,
            dropped_client_ids=dropped_clients, dropped_profile_ids=dropped_profiles,
            rebuild_steps=rebuild_steps, refusals=tuple(refusals),
            confirmation=f"RESET {lane.name}",
        )
    except sqlite3.DatabaseError as error:
        raise _refuse(LaneStateRefusal.STATE_UNCLASSIFIED, "store copy", str(error)) from error
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _preview_identity(plan: LaneResetPlan) -> tuple:
    return (plan.replaced, plan.topology_present, plan.client_ids, plan.profile_ids,
            plan.rebuild_steps, plan.confirmation)


def _snapshot(role: str, lane: Path, tag: str) -> Path | None:
    spec = DEFAULT_DB_REGISTRY[role]
    return produce_validated_snapshot(
        db_path=_store_path(role, lane), expected_version=expected_version(spec),
        db_role=spec.db_role, schema_owner=spec.schema_owner, db_name=role, tag=tag,
        reason="lane-provision --reset-state")


def _recovery_first(role: str, lane: Path) -> Path | None:
    """The snapshot recovery would restore first: its own scan and pick."""
    spec = DEFAULT_DB_REGISTRY[role]
    path = _store_path(role, lane)
    first = first_valid(scan_restore_candidates(
        path.parent / "snapshots", path.stem, expected_version=expected_version(spec),
        expected_role=spec.db_role, expected_owner=spec.schema_owner))
    return first.path if first is not None else None


def _reset_snapshot(role: str, lane: Path, tag: str, points: list[Path]) -> Path:
    """A verified ``tag`` snapshot through the producer. Names carry one second,
    so a name already taken in this second (a repeated reset) or one that would
    sort behind an older restore point of its second (``post_reset`` must be
    recovery's first candidate) is named again a second later."""
    snap = None
    for _ in range(_ORDER_ATTEMPTS):
        snap = _snapshot(role, lane, tag)
        if snap is not None:
            if tag != POST_RESET_TAG or _recovery_first(role, lane) == snap:
                return snap
            snap.unlink()  # behind an older restore point of its second
        time.sleep(_ORDER_WAIT_SECONDS)
    if snap is None:
        raise _reset_refuse(LaneResetRefusal.RESET_SNAPSHOT_FAILED, _store_path(role, lane),
                            f"no verified {tag} snapshot"
                            + ("; nothing was removed" if tag == PRE_RESET_TAG else ""), points)
    raise _reset_refuse(LaneResetRefusal.RESET_RECOVERY_ORDER, role,
                        "the post_reset snapshot never became recovery's first candidate",
                        points)


def _remove_store(role: str, path: Path, points: list[Path]) -> None:
    """Remove the store file, then its sidecars (``remove_wal_sidecars``). The
    file goes first: while any connection holds it, the removal fails and
    nothing of this store is removed."""
    if path.exists():
        try:
            path.unlink()
        except PermissionError as error:
            raise _reset_refuse(
                LaneResetRefusal.RESET_STORE_HELD, path,
                f"held by a running process ({error}); stop this lane first "
                f"(os stop), then repeat the reset", points) from error
        except OSError as error:
            raise _reset_refuse(LaneResetRefusal.RESET_STEP_FAILED, path,
                                f"remove {role}: {error}", points) from error
    remove_wal_sidecars(path)
    left = _leftovers(path)
    if left:
        raise _reset_refuse(LaneResetRefusal.RESET_STEP_FAILED, left[0],
                            f"remove {role}: a sidecar stayed beside the removed store", points)


def reset_lane_state(plan: LaneResetPlan, reference: LaneReference, *,
                     confirmation: str) -> LaneResetResult:
    """No rollback: every stop leaves the restore points and a state from which a
    repeated reset or a plain apply proceeds, or a named refusal. A planner
    ``LaneStateRefused`` propagates."""
    lane = plan.lane_root
    current = plan_lane_reset(lane, reference)
    if current.refusals:
        raise current.refusals[0]
    if _preview_identity(current) != _preview_identity(plan):
        raise _reset_refuse(LaneResetRefusal.RESET_STATE_CHANGED, lane,
                            "the lane differs from the preview; review it again")
    if confirmation != current.confirmation:
        raise _reset_refuse(LaneResetRefusal.RESET_NOT_CONFIRMED, lane,
                            f"cancelled: the confirmation was not {current.confirmation!r}; "
                            f"nothing was changed")

    points: list[Path] = []
    for store in current.replaced:
        if not store.present:
            continue
        points.append(_reset_snapshot(store.role, lane, PRE_RESET_TAG, points))
    pre_reset = tuple(points)

    aside = None
    target = reference.topology_target
    if target.exists():
        aside = target.with_name(
            f"{target.name}.pre-reset.{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}")
        try:
            os.rename(target, aside)  # never replaces an existing aside file
        except OSError as error:
            raise _reset_refuse(LaneResetRefusal.RESET_STEP_FAILED, target,
                                f"move the topology file aside: {error}", points) from error
        points.append(aside)
    for store in current.replaced:
        _remove_store(store.role, store.db_path, points)

    rebuild = plan_lane_state(lane, reference)
    if (rebuild.lane_class, rebuild.steps) != (LaneClass.PARTIAL, RESET_REBUILD_STEPS):
        raise _reset_refuse(LaneResetRefusal.RESET_STATE_CHANGED, lane,
                            f"after the removal the lane plans {rebuild.lane_class.value} "
                            f"{[s.kind.value for s in rebuild.steps]}", points)
    try:
        applied = apply_lane_state(rebuild, reference)
    except (LaneStateRefused, LaneApplyRefused) as refused:
        raise _reset_refuse(LaneResetRefusal.RESET_STEP_FAILED, refused.subject,
                            f"apply: {refused}; a plain lane-provision resumes it",
                            points) from refused

    post = tuple(_reset_snapshot(role, lane, POST_RESET_TAG, points) for role in RESET_STORES)
    return LaneResetResult(pre_reset, aside, applied, post, _prune_asides(target))


def _prune_asides(target: Path) -> tuple[Path, ...]:
    """Remove all but the newest ``TOPOLOGY_ASIDE_KEEP`` files named exactly
    ``<target name>.pre-reset.<UTC stamp>`` beside ``target`` (the stamp is
    fixed-width, so the name sorts by time). Returns the files that stayed
    although due; never raises, the reset is already COMPLETE."""
    pattern = re.compile(re.escape(target.name) + _ASIDE_STAMP)
    try:
        asides = sorted(p for p in target.parent.iterdir()
                        if pattern.fullmatch(p.name) and p.is_file())
    except OSError as error:
        logger.warning("topology aside pruning skipped in %s: %s", target.parent, error)
        return (target.parent,)
    failed = []
    for old in asides[:-TOPOLOGY_ASIDE_KEEP]:
        try:
            old.unlink()
        except OSError as error:
            logger.warning("could not remove old topology aside file %s: %s", old, error)
            failed.append(old)
    return tuple(failed)


__all__ = [
    "LaneResetPlan",
    "LaneResetRefusal",
    "LaneResetRefused",
    "LaneResetResult",
    "POST_RESET_TAG",
    "PRE_RESET_TAG",
    "RESET_KEPT",
    "RESET_REBUILD_STEPS",
    "RESET_STORES",
    "TOPOLOGY_ASIDE_KEEP",
    "ResetStore",
    "plan_lane_reset",
    "reset_lane_state",
]
