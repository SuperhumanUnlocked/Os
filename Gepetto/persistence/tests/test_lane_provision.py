"""plan_lane_state classifies a lane's stores, or refuses, without writing the lane.

Failure mechanisms protected: a planner that opens a lane store folds its WAL
and mints sidecars (the lane's state changes under a read-only command); a
planner that calls a foreign, damaged, drifted or held store EMPTY/PARTIAL lets
apply build over it (lost or corrupted lane state); a planner that calls a
lane COMPLETE without the owner checks hides a broken roster or registry. No
other gate sees a whole lane before apply writes it.

Every row builds a disposable lane from the tracked sources (the lane
reference fixture), plans it and compares a byte listing of its state root
before and after: every row, refusals included, must leave it identical.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Callable

import pytest

from Gepetto.EC.registry.store import RegistryStore
from Gepetto.MK.governance.reconstruction_oracle import build_reconstruction_oracle
from Gepetto.persistence import lane_provision as lp
from Gepetto.persistence import state_root
from Gepetto.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.identity import stamp_identity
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


_CLASSES = [
    ("EMPTY", _do(lambda lane: None), _STEPS_EMPTY),
    ("PARTIAL", _do(_partial), _STEPS_PARTIAL),
    ("COMPLETE", _do(lambda lane: lane.complete()), ()),
]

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


@pytest.mark.parametrize(("expected", "build", "steps"), _CLASSES, ids=[c[0] for c in _CLASSES])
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
