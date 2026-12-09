"""reset_lane_state replaces Registry and Governance and rebuilds them, or refuses.

Failure mechanisms protected: a reset that drops a client or profile ID,
replaces a lane this command did not build, removes a held store, writes Access
or Assessment, or leaves an older snapshot as recovery's first candidate loses
lane state that no later step can recover. Interruptions fail an owner call (or
open a connection after the last probe), never inside a SQLite transaction.
"""
from __future__ import annotations

import dataclasses
import sqlite3
import types
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import pytest

from os_organism.EC.registry.store import RegistryStore
from os_organism.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    LifecycleStatus,
)
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence import lane_provision as lp
from os_organism.persistence import lane_reset as rs
from os_organism.persistence import snapshot as snapshot_module
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY, expected_version
from os_organism.persistence.recovery import first_valid, scan_restore_candidates
from os_organism.persistence.tests import test_lane_provision as provision
from os_organism.persistence.tests.test_lane_provision import (
    _Lane,
    _own_complete,
    _topology_bytes,
)

# The disposable lane and its tracked sources, shared rather than copied.
lane = provision.lane
world = provision.world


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
        real = rs.produce_validated_snapshot
        conns: list[sqlite3.Connection] = []

        def snapshot_then_hold(**kwargs: Any) -> Any:
            snap = real(**kwargs)
            if (kwargs["tag"], kwargs["db_name"]) == (rs.PRE_RESET_TAG, "governance"):
                conn = sqlite3.connect(lane.db(role))
                conn.execute("SELECT count(*) FROM sqlite_schema").fetchone()
                conns.append(conn)
            return snap
        mp.setattr(rs, "produce_validated_snapshot", snapshot_then_hold)

        def release() -> None:
            for conn in conns:
                conn.close()
            mp.setattr(rs, "produce_validated_snapshot", real)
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
    mp.setattr(rs.time, "sleep", wait)

    def check() -> None:
        assert clock["waits"] >= 1
        names = sorted(p.name for p in (lane.db("governance").parent / "snapshots").iterdir())
        shared = f".{second.strftime('%Y%m%dT%H%M%SZ')}."
        assert any(shared in n and rs.PRE_RESET_TAG in n for n in names), names
    return check


def _older_asides(lane: _Lane, mp: pytest.MonkeyPatch) -> Callable[[], None]:
    """More earlier resets' aside files than are retained, plus names the pruning
    must not touch; removing the oldest aside fails."""
    target = lane.reference.topology_target
    older = [target.with_name(f"{target.name}.pre-reset.2020010{d}T00000{s}Z")
             for d in range(1, 4) for s in range(10)][:rs.TOPOLOGY_ASIDE_KEEP + 2]
    others = [target.with_name(f"{target.name}.pre-reset.old"),
              target.with_name(f"{older[0].name}.bak"),
              target.with_name("other.json.pre-reset.20200101T000000Z")]
    for path in older + others:
        path.write_text("{}", encoding="utf-8")
    stuck = older[0]
    real_unlink = type(stuck).unlink

    def unlink(self: Any, *args: Any, **kwargs: Any) -> None:
        if self == stuck:
            raise PermissionError("injected")
        real_unlink(self, *args, **kwargs)
    mp.setattr(type(stuck), "unlink", unlink)
    pruned: list[tuple] = []
    real_prune = rs._prune_asides
    mp.setattr(rs, "_prune_asides", lambda t: pruned.append(real_prune(t)) or pruned[-1])

    def check() -> None:
        mp.setattr(type(stuck), "unlink", real_unlink)
        assert pruned == [(stuck,)]
        left = sorted(p for p in target.parent.iterdir()
                      if p.name.startswith(f"{target.name}.pre-reset.") and p not in others)
        newest = sorted(set(older) | {max(left)})[-rs.TOPOLOGY_ASIDE_KEEP:]
        assert left == sorted([stuck, *newest]), left
        assert max(left).read_bytes() != b"{}"  # the reset's own aside is the newest
        assert all(p.exists() for p in others)
    return check


def _kept_bytes(lane: _Lane) -> dict[str, str]:
    return {key: digest for key, digest in lane.listing().items()
            if key.split("\\")[0].split("/")[0] in rs.RESET_KEPT}


def _reset(lane: _Lane, confirmation: str | None = None) -> rs.LaneResetResult:
    plan = rs.plan_lane_reset(lane.root, lane.reference)
    return rs.reset_lane_state(plan, lane.reference, confirmation=(
        plan.confirmation if confirmation is None else confirmation))


# (lane, interruption, confirmation, refusal, how the lane goes on)
_RESETS = [
    ("complete", _drifted_by_operator, None, None, None, None),
    ("drops-inactive-client", _extra_inactive_client, None, None,
     rs.LaneResetRefusal.RESET_DROPS_CLIENT, None),
    ("drops-profile", _extra_profile, None, None, rs.LaneResetRefusal.RESET_DROPS_PROFILE, None),
    ("kept-store-not-own-build", lambda lane: lane.complete(), None, None,
     rs.LaneResetRefusal.RESET_REBUILD_NOT_OWN, None),
    ("store-held", _held_registry, None, None, lp.LaneStateRefusal.STORE_HELD, None),
    ("wrong-confirmation", _own_complete, None, "reset lane",
     rs.LaneResetRefusal.RESET_NOT_CONFIRMED, None),
    ("no-confirmation", _own_complete, None, "", rs.LaneResetRefusal.RESET_NOT_CONFIRMED, None),
    ("registry-held-at-removal", _own_complete, _held_at_removal("registry"), None,
     rs.LaneResetRefusal.RESET_STORE_HELD, "reset"),
    ("governance-held-at-removal", _own_complete, _held_at_removal("governance"), None,
     rs.LaneResetRefusal.RESET_STORE_HELD, "reset"),
    ("apply-fails-after-removal", _own_complete, _apply_fails, None,
     rs.LaneResetRefusal.RESET_STEP_FAILED, "plain"),
    ("pre-and-post-share-a-second", _own_complete, _one_second_clock, None, None, None),
    ("older-topology-asides-pruned", _own_complete, _older_asides, None, None, None),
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
            with pytest.raises((rs.LaneResetRefused, lp.LaneStateRefused)) as refused:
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
    for role, post in zip(rs.RESET_STORES, result.post_reset, strict=True):
        spec = DEFAULT_DB_REGISTRY[role]
        first = first_valid(scan_restore_candidates(
            lane.db(role).parent / "snapshots", lane.db(role).stem,
            expected_version=expected_version(spec), expected_role=spec.db_role,
            expected_owner=spec.schema_owner))
        assert first is not None and first.path == post, (role, first)
