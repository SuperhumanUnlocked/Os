"""Lane state: plan without writing, apply to COMPLETE, reset Registry and Governance.

Failure mechanisms protected: a planner that opens a lane store folds its WAL
and mints sidecars (the lane's state changes under a read-only command); a
planner that calls a foreign, damaged, drifted or held store EMPTY/PARTIAL lets
apply build over it (lost or corrupted lane state); a planner that calls a
lane COMPLETE without the owner checks hides a broken roster or registry. No
other gate sees a whole lane before apply writes it. On the write side: an
apply that runs a stale plan, writes a topology file MK reads differently,
rewrites a COMPLETE lane or an existing topology file, leaves a run interrupted
at any step boundary unresumable or reports success short of COMPLETE corrupts
or silently half-builds a lane. A reset that drops an ID, replaces a lane it
did not build, removes a held store, touches Access or Assessment, or leaves an
older snapshot as recovery's first candidate loses lane state. Interruptions are
made by failing an owner call on a lane path (never inside a SQLite
transaction).

Every row builds a disposable lane from the tracked sources (the lane reference
fixture) and compares byte listings: a planner row and every refusal before a
change must leave the state root identical; a write row keeps what it must keep.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import sqlite3
import tempfile
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pytest

from Gepetto.EC.registry.store import RegistryStore
from Gepetto.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    LifecycleStatus,
)
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence import lane_provision as lp
from Gepetto.persistence import snapshot as snapshot_module
from Gepetto.persistence import state_root
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.identity import stamp_identity
from Gepetto.persistence.recovery import first_valid, scan_restore_candidates
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds
from Gepetto.persistence.state_root import PRODUCTIVE_MARKER_NAME
from Gepetto.persistence.tests.test_lane_reference import _World, world  # noqa: F401

_REAL_ROOT = Path(lp.__file__).resolve().parents[2]


@dataclasses.dataclass
class _Lane:
    w: _World
    root: Path
    reference: Any

    @property
    def data(self) -> Path:
        return self.root / "Gepetto" / "var" / "data"

    def db(self, role: str) -> Path:
        name = "registry.db" if role == "registry" else f"{role}.db"
        return self.data / role / name

    def migrate(self, role: str, target: int | None = None) -> Path:
        path = self.db(role)
        path.parent.mkdir(parents=True, exist_ok=True)
        MigrationRunner(path, DEFAULT_DB_REGISTRY[role].migrations_dir).migrate_up(target=target)
        return path

    def stamp(self, role: str, origin: str = lp.LANE_PROVISION_ORIGIN, *,
              as_role: str | None = None) -> None:
        spec = DEFAULT_DB_REGISTRY[as_role or role]
        stamp_identity(self.db(role), db_role=spec.db_role, schema_owner=spec.schema_owner,
                       created_from=origin)

    def seed_governance(self) -> None:
        spec = DEFAULT_DB_REGISTRY["governance"]
        apply_seeds(self.db("governance"), seeds_dir=spec.seeds_dir,
                    expected_version=expected_version(spec), db_name="governance")

    def write_topology(self, edit: Callable[[dict], None] = lambda _: None) -> None:
        data = {"version": self.reference.topology.version,
                "clients": [dataclasses.asdict(c) for c in self.reference.topology.clients]}
        edit(data)
        self.reference.topology_target.write_text(json.dumps(data), encoding="utf-8")

    def complete(self) -> None:
        self.write_topology()
        gov = self.db("governance")
        gov.parent.mkdir(parents=True)
        build_reconstruction_oracle(gov.parent, topology_path=self.reference.topology_target)
        self.stamp("governance", "manual")
        self.migrate("registry")
        store = RegistryStore(self.db("registry"))
        for row in self.reference.registry_rows:
            store.add_instance(row)
        store.close()
        for role in ("registry", "access", "assessment"):
            if role != "registry":
                self.migrate(role)
            self.stamp(role, "manual")

    def sql(self, role: str, statement: str, *args: Any) -> None:
        with sqlite3.connect(self.db(role)) as conn:
            conn.execute(statement, args)
        conn.close()

    def listing(self) -> dict[str, str]:
        if not self.data.exists():
            return {}
        return {str(p.relative_to(self.data)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(self.data.rglob("*")) if p.is_file()}


@pytest.fixture
def lane(world: _World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Lane:  # noqa: F811
    config = world.lane / "Gepetto" / "config"
    config.mkdir(parents=True)
    shutil.copyfile(_REAL_ROOT / "Gepetto" / "config" / "runtime.json", config / "runtime.json")
    # The DbSpec templates resolve an ambient state root; pin it off the real one.
    monkeypatch.setattr(state_root, "_CACHE", {None: tmp_path / "ambient-unused"})
    return _Lane(world, world.lane, world.load())


def _hold(lane: _Lane, role: str) -> Callable[[], Callable[[], None]]:
    """Migrate now; hold later (after the before-listing: a held WAL store's
    ``-shm`` is locked against reads, and closing restores the listing)."""
    lane.migrate(role)

    def start() -> Callable[[], None]:
        conn = sqlite3.connect(lane.db(role), isolation_level=None)
        conn.execute("BEGIN IMMEDIATE")
        return conn.close
    return start


def _newer(lane: _Lane) -> None:
    lane.migrate("access")
    lane.sql("access", "INSERT INTO _schema_version (version, applied_at, description) "
             "VALUES (?, 'now', 'future')", expected_version(DEFAULT_DB_REGISTRY["access"]) + 1)


def _damaged(lane: _Lane) -> None:
    lane.db("access").parent.mkdir(parents=True)
    lane.db("access").write_bytes(b"not a database" * 100)


def _drifted_roster(lane: _Lane) -> None:
    lane.complete()
    lane.sql("governance", "UPDATE clients SET display_name = 'drifted' WHERE client_id = ?",
             "internal_2")


def _outside(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    (lane.root / "instance" / "runtime.local.json").write_text(
        json.dumps({"paths": {"data_dir": str(lane.root.parent / "elsewhere")}}), encoding="utf-8")


def _productive(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    lane.data.mkdir(parents=True)
    (lane.data / PRODUCTIVE_MARKER_NAME).write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}),
        encoding="utf-8")


def _scratch_inside(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    inside = lane.root / "tmp"
    inside.mkdir()
    mp.setattr(tempfile, "tempdir", str(inside))


def _do(build: Callable[[_Lane], Any]) -> Callable[[_Lane, pytest.MonkeyPatch], Any]:
    return lambda lane, _: build(lane)


_STEPS_EMPTY = (("migrate", ("governance", "registry", "access", "assessment")),
                ("governance_seed", ("governance",)),
                ("stamp", ("governance", "registry", "access", "assessment")),
                ("topology_file", ("topology",)),
                ("apply_topology", ("governance",)),
                ("registry_import", ("registry",)))
_STEPS_PARTIAL = (("migrate", ("registry", "assessment")),
                  ("stamp", ("governance", "registry", "assessment")),
                  ("apply_topology", ("governance",)),
                  ("registry_import", ("registry",)))


def _partial(lane: _Lane) -> None:
    lane.migrate("governance")
    lane.seed_governance()
    lane.migrate("access")
    lane.stamp("access")
    lane.write_topology()


def _complete_with_limits(lane: _Lane) -> None:
    """Limits are per-instance operating values: set after COMPLETE, not drift."""
    lane.complete()
    GovernanceTooling(lane.db("governance")).set_limits(
        "internal_2", max_lines=500, max_bytes=65536, actor="operator")


_CLASSES = [
    ("EMPTY", _do(lambda lane: None), _STEPS_EMPTY),
    ("PARTIAL", _do(_partial), _STEPS_PARTIAL),
    ("COMPLETE", _do(lambda lane: lane.complete()), ()),
    ("COMPLETE", _do(_complete_with_limits), ()),
]
_CLASS_IDS = ["EMPTY", "PARTIAL", "COMPLETE", "COMPLETE_WITH_LIMITS"]

_REFUSALS: list[tuple[lp.LaneStateRefusal, Callable[[_Lane, pytest.MonkeyPatch], Any], str]] = [
    (lp.LaneStateRefusal.STATE_ROOT_OUTSIDE_LANE, _outside, "elsewhere"),
    (lp.LaneStateRefusal.STATE_ROOT_PRODUCTIVE, _productive, "data"),
    (lp.LaneStateRefusal.SCRATCH_INSIDE_LANE, _scratch_inside, "tmp"),
    (lp.LaneStateRefusal.STORE_HELD, _do(lambda lane: _hold(lane, "registry")), "registry.db"),
    (lp.LaneStateRefusal.STORE_NEEDS_MIGRATION,
     _do(lambda lane: lane.migrate("registry", target=1)), "registry.db"),
    (lp.LaneStateRefusal.STORE_NEWER_THAN_CODE, _do(_newer), "access.db"),
    (lp.LaneStateRefusal.STORE_DAMAGED, _do(_damaged), "access.db"),
    (lp.LaneStateRefusal.STORE_FOREIGN_IDENTITY,
     _do(lambda lane: (lane.migrate("access"), lane.stamp("access", as_role="registry"))),
     "access.db"),
    (lp.LaneStateRefusal.TOPOLOGY_FILE_MISMATCH,
     _do(lambda lane: lane.write_topology(
         lambda d: d["clients"][0].update(display_name="changed"))), "client_topology"),
    (lp.LaneStateRefusal.REGISTRY_NOT_COMPLETE, _do(_drifted_roster), "governance"),
    (lp.LaneStateRefusal.STATE_UNCLASSIFIED,
     _do(lambda lane: (lane.migrate("access"), lane.stamp("access", "manual"))), "access"),
]


@pytest.mark.parametrize(("expected", "build", "steps"), _CLASSES, ids=_CLASS_IDS)
def test_classifies_without_writing(lane: _Lane, monkeypatch: pytest.MonkeyPatch,
                                    expected: str, build, steps) -> None:
    build(lane, monkeypatch)
    before = lane.listing()
    plan = lp.plan_lane_state(lane.root, lane.reference)
    assert lane.listing() == before
    assert plan.lane_class == expected
    assert tuple((s.kind.value, s.targets) for s in plan.steps) == steps


@pytest.mark.parametrize(("code", "build", "subject"), _REFUSALS,
                         ids=[c.value for c, _, _ in _REFUSALS])
def test_refuses_without_writing(lane: _Lane, monkeypatch: pytest.MonkeyPatch,
                                 code: lp.LaneStateRefusal, build, subject: str) -> None:
    start = build(lane, monkeypatch)
    before = lane.listing()
    release = start() if callable(start) else None
    try:
        with pytest.raises(lp.LaneStateRefused) as refused:
            lp.plan_lane_state(lane.root, lane.reference)
    finally:
        if release is not None:
            release()
    assert lane.listing() == before
    assert refused.value.code is code, str(refused.value)
    assert subject in refused.value.subject, str(refused.value)


# ---------------------------------------------------------------------------
# apply_lane_state
# ---------------------------------------------------------------------------


_BUILDS = [
    ("EMPTY", lambda lane: None),
    ("PARTIAL", _partial),
]


_ORIGINS = dict.fromkeys(lp.STORE_ORDER, lp.LANE_PROVISION_ORIGIN)


def _origins(plan: lp.LanePlan) -> dict[str, str | None]:
    return {s.role: s.origin for s in plan.stores}


def _topology_bytes(lane: _Lane) -> bytes | None:
    target = lane.reference.topology_target
    return target.read_bytes() if target.exists() else None


@pytest.mark.parametrize(("start", "build"), _BUILDS, ids=[b[0] for b in _BUILDS])
def test_apply_builds_to_complete_and_a_second_call_is_a_noop(lane: _Lane, start: str,
                                                              build) -> None:
    build(lane)
    kept = _topology_bytes(lane)
    plan = lp.plan_lane_state(lane.root, lane.reference)
    result = lp.apply_lane_state(plan, lane.reference)
    assert result.steps_run == plan.steps
    assert result.final.lane_class is lp.LaneClass.COMPLETE
    assert _origins(result.final) == _ORIGINS
    if kept is not None:  # an existing equal topology file is kept as it is
        assert _topology_bytes(lane) == kept

    before = lane.listing(), _topology_bytes(lane)
    again = lp.apply_lane_state(result.final, lane.reference)
    assert again.noop and again.final.lane_class is lp.LaneClass.COMPLETE
    assert (lane.listing(), _topology_bytes(lane)) == before


def test_apply_on_complete_writes_nothing(lane: _Lane) -> None:
    lane.complete()
    before = lane.listing(), _topology_bytes(lane)
    result = lp.apply_lane_state(lp.plan_lane_state(lane.root, lane.reference), lane.reference)
    assert result.noop and result.final.lane_class is lp.LaneClass.COMPLETE
    assert (lane.listing(), _topology_bytes(lane)) == before


def _fail_on_lane_call(lane: _Lane, real: Callable[..., Any], nth: int) -> Callable[..., Any]:
    """``real``, except that its ``nth`` call on a lane path raises (the
    planner's own scratch calls pass through)."""
    calls = 0

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        if args and Path(args[0]).resolve().is_relative_to(lane.root.resolve()):
            calls += 1
            if calls == nth:
                raise RuntimeError("injected")
        return real(*args, **kwargs)
    return wrapper


def _break(name: str, nth: int = 1) -> Callable[[_Lane, pytest.MonkeyPatch], None]:
    def install(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
        mp.setattr(lp, name, _fail_on_lane_call(lane, getattr(lp, name), nth))
    return install


def _break_topology_replace(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    mp.setattr(lp, "os", types.SimpleNamespace(
        getpid=lp.os.getpid, replace=_fail_on_lane_call(lane, lp.os.replace, 1)))


def _break_import(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    def broken(self: Any, rows: Any, **kwargs: Any) -> None:
        raise RuntimeError("injected")
    mp.setattr(lp.RegistryTooling, "import_instances", broken)


_ALL = ("governance", "registry", "access", "assessment")
_TAIL = (("topology_file", ("topology",)), ("apply_topology", ("governance",)),
         ("registry_import", ("registry",)))
# (failing step, subject, interruption, the resumed plan's steps)
_INTERRUPTIONS = [
    ("migrate", "registry", _break("MigrationRunner", nth=2),
     (("migrate", _ALL[1:]), ("governance_seed", ("governance",)), ("stamp", _ALL)) + _TAIL),
    ("governance_seed", "governance", _break("apply_seeds"),
     (("governance_seed", ("governance",)), ("stamp", _ALL)) + _TAIL),
    ("stamp", "registry", _break("stamp_identity", nth=2),
     (("stamp", _ALL[1:]),) + _TAIL),
    ("topology_file", "topology", _break_topology_replace, _TAIL),
    ("apply_topology", "governance", _break("apply_topology"), _TAIL[1:]),
    ("registry_import", "registry", _break_import, _TAIL[1:]),
]


@pytest.mark.parametrize(("step", "subject", "interrupt", "resumed_steps"), _INTERRUPTIONS,
                         ids=[i[0] for i in _INTERRUPTIONS])
def test_interrupted_apply_resumes_to_complete(lane: _Lane, monkeypatch: pytest.MonkeyPatch,
                                               step: str, subject: str, interrupt,
                                               resumed_steps) -> None:
    interrupt(lane, monkeypatch)
    with pytest.raises(lp.LaneApplyRefused) as refused:
        lp.apply_lane_state(lp.plan_lane_state(lane.root, lane.reference), lane.reference)
    assert (refused.value.code, refused.value.step, refused.value.subject) == (
        lp.LaneApplyRefusal.STEP_FAILED, step, subject), str(refused.value)
    monkeypatch.undo()
    monkeypatch.setattr(state_root, "_CACHE", {None: lane.root.parent / "ambient-unused"})

    resumed = lp.plan_lane_state(lane.root, lane.reference)
    assert resumed.lane_class is lp.LaneClass.PARTIAL
    assert tuple((s.kind.value, s.targets) for s in resumed.steps) == resumed_steps
    result = lp.apply_lane_state(resumed, lane.reference)
    assert result.final.lane_class is lp.LaneClass.COMPLETE
    assert _origins(result.final) == _ORIGINS


def _changed_after_plan(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    lane.migrate("access")
    lane.stamp("access")


def _bad_serializer(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    original = lp._serialize_topology

    def wrong_name(topology: Any) -> str:
        data = json.loads(original(topology))
        data["clients"][0]["display_name"] = "not the reference"
        return json.dumps(data)
    mp.setattr(lp, "_serialize_topology", wrong_name)


def _differing_topology_file(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    lane.write_topology(lambda d: d["clients"][0].update(display_name="changed"))


def _import_skipped(lane: _Lane, mp: pytest.MonkeyPatch) -> None:
    mp.setattr(lp.RegistryTooling, "import_instances", lambda self, rows, **kw: None)


_APPLY_REFUSALS = [
    (lp.LaneApplyRefusal.PLAN_CHANGED, _changed_after_plan, True),
    (lp.LaneApplyRefusal.TOPOLOGY_ROUNDTRIP_MISMATCH, _bad_serializer, True),
    (lp.LaneStateRefusal.TOPOLOGY_FILE_MISMATCH, _differing_topology_file, True),
    (lp.LaneApplyRefusal.NOT_COMPLETE_AFTER_APPLY, _import_skipped, False),
]


@pytest.mark.parametrize(("code", "after_plan", "writes_nothing"), _APPLY_REFUSALS,
                         ids=[c.value for c, _, _ in _APPLY_REFUSALS])
def test_apply_refuses(lane: _Lane, monkeypatch: pytest.MonkeyPatch,
                       code: lp.LaneApplyRefusal | lp.LaneStateRefusal, after_plan,
                       writes_nothing: bool) -> None:
    plan = lp.plan_lane_state(lane.root, lane.reference)
    after_plan(lane, monkeypatch)
    before = lane.listing()
    topology = _topology_bytes(lane)
    with pytest.raises((lp.LaneApplyRefused, lp.LaneStateRefused)) as refused:
        lp.apply_lane_state(plan, lane.reference)
    assert refused.value.code is code, str(refused.value)
    if writes_nothing:
        assert (lane.listing(), _topology_bytes(lane)) == (before, topology)


# ---------------------------------------------------------------------------
# plan_lane_reset / reset_lane_state
# ---------------------------------------------------------------------------


def _own_complete(lane: _Lane) -> None:
    lp.apply_lane_state(lp.plan_lane_state(lane.root, lane.reference), lane.reference)


def _drifted_by_operator(lane: _Lane) -> None:
    """An own-build COMPLETE lane an operator wrote to afterwards: the reset
    replaces it with the reference."""
    _own_complete(lane)
    GovernanceTooling(lane.db("governance")).set_display_name(
        "internal_2", "drifted", actor="operator")


def _extra_inactive_client(lane: _Lane) -> None:
    _own_complete(lane)
    tooling = GovernanceTooling(lane.db("governance"))
    tooling.create_client("external_9", ClientKind.EXTERNAL, [BindingSpec(
        BindingKind.PROCESS_ANCHOR, "external_9-01", LifecycleStatus.ACTIVE)], actor="operator")
    tooling.deactivate_client("external_9", actor="operator")


def _extra_profile(lane: _Lane) -> None:
    _own_complete(lane)
    row = lane.reference.registry_rows[0]
    store = RegistryStore(lane.db("registry"))
    store.add_instance(dataclasses.replace(
        row, runtime_profile_id=f"{row.runtime_profile_id}-extra",
        container_name=f"{row.container_name}-extra"))
    store.close()


def _held_registry(lane: _Lane) -> Callable[[], Callable[[], None]]:
    _own_complete(lane)

    def start() -> Callable[[], None]:
        conn = sqlite3.connect(lane.db("registry"), isolation_level=None)
        conn.execute("BEGIN IMMEDIATE")
        return conn.close
    return start


def _held_at_removal(role: str) -> Callable[[_Lane, pytest.MonkeyPatch], Callable[[], None]]:
    """A connection opened on ``role`` after both pre_reset snapshots, i.e.
    after every probe: only the removal itself can notice it."""
    def install(lane: _Lane, mp: pytest.MonkeyPatch) -> Callable[[], None]:
        real = lp.produce_validated_snapshot
        conns: list[sqlite3.Connection] = []

        def snapshot_then_hold(**kwargs: Any) -> Any:
            snap = real(**kwargs)
            if (kwargs["tag"], kwargs["db_name"]) == (lp.PRE_RESET_TAG, "governance"):
                conn = sqlite3.connect(lane.db(role))
                conn.execute("SELECT count(*) FROM sqlite_schema").fetchone()
                conns.append(conn)
            return snap
        mp.setattr(lp, "produce_validated_snapshot", snapshot_then_hold)

        def release() -> None:
            for conn in conns:
                conn.close()
            mp.setattr(lp, "produce_validated_snapshot", real)
        return release
    return install


def _apply_fails(lane: _Lane, mp: pytest.MonkeyPatch) -> Callable[[], None]:
    real = lp.apply_topology

    def broken(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("injected")
    mp.setattr(lp, "apply_topology", broken)
    return lambda: mp.setattr(lp, "apply_topology", real)


def _one_second_clock(lane: _Lane, mp: pytest.MonkeyPatch) -> Callable[[], None]:
    """Every snapshot name carries one second until the reset waits: pre_reset
    and the first post_reset attempt share it."""
    second = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=1)
    clock = {"now": second, "waits": 0}

    def wait(_seconds: float) -> None:
        clock["waits"] += 1
        clock["now"] += timedelta(seconds=1)
    mp.setattr(snapshot_module, "datetime", types.SimpleNamespace(
        now=lambda tz=None: clock["now"], strptime=datetime.strptime))
    mp.setattr(lp.time, "sleep", wait)

    def check() -> None:
        assert clock["waits"] >= 1
        names = sorted(p.name for p in (lane.db("governance").parent / "snapshots").iterdir())
        shared = f".{second.strftime('%Y%m%dT%H%M%SZ')}."
        assert any(shared in n and lp.PRE_RESET_TAG in n for n in names), names
    return check


def _kept_bytes(lane: _Lane) -> dict[str, str]:
    return {key: digest for key, digest in lane.listing().items()
            if key.split("\\")[0].split("/")[0] in lp.RESET_KEPT}


def _reset(lane: _Lane, confirmation: str | None = None) -> lp.LaneResetResult:
    plan = lp.plan_lane_reset(lane.root, lane.reference)
    return lp.reset_lane_state(plan, lane.reference, confirmation=(
        plan.confirmation if confirmation is None else confirmation))


# (lane, interruption, confirmation, refusal, how the lane goes on)
_RESETS = [
    ("complete", _drifted_by_operator, None, None, None, None),
    ("drops-inactive-client", _extra_inactive_client, None, None,
     lp.LaneResetRefusal.RESET_DROPS_CLIENT, None),
    ("drops-profile", _extra_profile, None, None, lp.LaneResetRefusal.RESET_DROPS_PROFILE, None),
    ("kept-store-not-own-build", lambda lane: lane.complete(), None, None,
     lp.LaneResetRefusal.RESET_REBUILD_NOT_OWN, None),
    ("store-held", _held_registry, None, None, lp.LaneStateRefusal.STORE_HELD, None),
    ("wrong-confirmation", _own_complete, None, "reset lane",
     lp.LaneResetRefusal.RESET_NOT_CONFIRMED, None),
    ("no-confirmation", _own_complete, None, "", lp.LaneResetRefusal.RESET_NOT_CONFIRMED, None),
    ("registry-held-at-removal", _own_complete, _held_at_removal("registry"), None,
     lp.LaneResetRefusal.RESET_STORE_HELD, "reset"),
    ("governance-held-at-removal", _own_complete, _held_at_removal("governance"), None,
     lp.LaneResetRefusal.RESET_STORE_HELD, "reset"),
    ("apply-fails-after-removal", _own_complete, _apply_fails, None,
     lp.LaneResetRefusal.RESET_STEP_FAILED, "plain"),
    ("pre-and-post-share-a-second", _own_complete, _one_second_clock, None, None, None),
]


@pytest.mark.parametrize(("build", "interrupt", "confirmation", "code", "then"),
                         [r[1:] for r in _RESETS], ids=[r[0] for r in _RESETS])
def test_reset_replaces_registry_and_governance(lane: _Lane, monkeypatch: pytest.MonkeyPatch,
                                                build, interrupt, confirmation, code,
                                                then) -> None:
    start = build(lane)
    kept, topology = _kept_bytes(lane), _topology_bytes(lane)
    before = lane.listing()
    release = start() if callable(start) else None
    after = interrupt(lane, monkeypatch) if interrupt is not None else None
    try:
        if code is None:
            result = _reset(lane, confirmation)
        else:
            with pytest.raises((lp.LaneResetRefused, lp.LaneStateRefused)) as refused:
                _reset(lane, confirmation)
    finally:
        if release is not None:
            release()
    if code is not None:
        assert refused.value.code is code, str(refused.value)
        if then is None:  # refused before any change
            assert (lane.listing(), _topology_bytes(lane)) == (before, topology)
            return
        points = refused.value.restore_points
        assert points and all(p.exists() for p in points), points
        after()
        if then == "plain":
            final = lp.apply_lane_state(lp.plan_lane_state(lane.root, lane.reference),
                                        lane.reference).final
            assert final.lane_class is lp.LaneClass.COMPLETE
            assert _kept_bytes(lane) == kept
            return
        result = _reset(lane)
    elif after is not None:
        after()

    assert result.applied.final.lane_class is lp.LaneClass.COMPLETE
    assert _kept_bytes(lane) == kept
    assert MKStore(lane.db("governance")).get_client("internal_2").display_name != "drifted"
    if then is None:
        assert result.topology_aside is not None
        assert result.topology_aside.read_bytes() == topology
    assert all(p.exists() for p in result.pre_reset)
    for role, post in zip(lp.RESET_STORES, result.post_reset, strict=True):
        spec = DEFAULT_DB_REGISTRY[role]
        first = first_valid(scan_restore_candidates(
            lane.db(role).parent / "snapshots", lane.db(role).stem,
            expected_version=expected_version(spec), expected_role=spec.db_role,
            expected_owner=spec.schema_owner))
        assert first is not None and first.path == post, (role, first)
