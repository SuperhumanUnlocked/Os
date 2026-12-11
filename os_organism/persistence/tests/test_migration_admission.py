"""Regression: productive migration and rebuild are admitted only as the rule says.

Failure mechanisms guarded: a productive store is migrated outside its
release, by another holder of the lock, against a receipt or rehearsal record
that does not bind this release, its snapshot or the SQL on disk, or while the
live store differs from what was rehearsed; a store's pending work is misread
(or read by a write); a healthy, outdated or locked store is "recovered". Each
would let the release mutate production without the proof it requires. The
store-generation build's step 4 (``cli.build_steps().migrate``) is the one
caller that migrates with those authorities: it applies every authorized
role, stops at the first failure and reports what was applied, what failed
and what was never started.

Reference releases: an ADD is admitted without a record that binds its input,
its trees and the Governance record; a role the release does not write is
compared in full (unrelated drift refuses) or not at all (a missing NOOP
prerequisite or a changed dependency client goes unseen); a role that is not
MUTATED gets an authority. Each lets a release write production on a state
it never rehearsed. Bound approvals: a conflict or a measured loss is let
through without its exact PL approval, by an approval of another ID, other
differences or another measure, or an unproven conflict is let through by an
approval -- each accepts a production state nobody approved.

Scratch only: the marked state root, the ProdRoot with its active release, the
lock and the receipt all live under the pytest temp dir. "Production" is the
real predicate over that scratch release (``state_root._code_root``); the lock
holder is this process's real parent pid.
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

import pytest

from os_organism.EC.registry.tooling import ContainerNameCollisionError, RegistryTooling
from os_organism.MK.governance.testing import provision_test_governance_db
from os_organism.persistence import cli as cli_mod
from os_organism.persistence import migration_admission as ma
from os_organism.persistence import migration_rehearsal as mr
from os_organism.persistence import reference_intake as ri
from os_organism.persistence import state_root as sr
from os_organism.persistence.cli import build_steps, main
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.migration_rehearsal import (
    DECLARATIONS_FILE,
    REFERENCE_ROLES,
    apply_rehearsal,
    inspect_rehearsal,
    load_declarations,
    prepare_rehearsal,
    record_digest,
    rehearse_store,
)
from os_organism.persistence.release_manifest import V1_LAYOUT
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.snapshot import SnapshotError
from os_organism.persistence.tests.test_lane_reference import (
    _EC,
    _MK,
    _REAL_ROOT,
    _placement,
)
from os_organism.persistence.tests.test_migration_rehearsal import (
    _REGISTRY_013,
    _gov_factory,
    _reg_factory,
)
from os_organism.persistence.tests.test_reference_intake import (
    _ALL_FALSE_ROLE,
    _E9,
    _E9_ENTRY,
    _GOV_BASELINE,
    _I2_ENTRY,
    _NEW_PROFILE,
    _REG_BASELINE,
    _client,
    _clients,
    _declare_role,
    _edit_json,
    _introduce_profile,
    _profiles,
    _reclassify,
    _write_machine,
)
from os_organism.persistence.tests.test_reference_intake import _tree as _copy_tree
from os_organism.persistence.tests.test_state_root import (
    active_release,
    manifest_doc,
    mark_state_root,
)

_INIT = "CREATE TABLE items (item_id TEXT PRIMARY KEY NOT NULL, label TEXT NOT NULL);"
_ADD = "ALTER TABLE items ADD COLUMN extra TEXT NOT NULL DEFAULT 'x';"
_DECLARATIONS = '''
from os_organism.persistence.store_compare import DeclaredChange

_KEPT = "SELECT item_id, label FROM items ORDER BY item_id"


def _held(before, after):
    return [] if before.execute(_KEPT).fetchall() == after.execute(_KEPT).fetchall() else ["changed"]


DECLARATIONS = {2: DeclaredChange(frozenset({"items"}), _held, "add items.extra")}
'''
_ROLES = (("governance", "MK"), ("registry", "EC"), ("access", "EC"))
_ATTEMPT = "20261116T120000Z-v2026.10.13-0a1b2c3d"


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree(root: Path) -> dict[str, tuple[int, int, str]]:
    return {p.relative_to(root).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns, _sha(p))
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture
def production(tmp_path, monkeypatch):
    state = tmp_path / "prod-state"
    mark_state_root(state)
    monkeypatch.setattr(sr, "resolve_state_root", lambda **_: state)
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(sr, "_code_root", lambda: prod / "current")
    assert sr.is_production_root()
    return state, prod


def _store(state: Path, tmp_path: Path, role: str, owner: str, *, pending: bool) -> DbSpec:
    mig = tmp_path / f"mig-{role}"
    mig.mkdir()
    (mig / "001_init.sql").write_text(_INIT, encoding="utf-8")
    # Built unmarked, then placed: no migration ever provisions a marked store.
    build = tmp_path / "build" / f"{role}.db"
    MigrationRunner(build, mig).migrate_up()
    with closing(sqlite3.connect(build)) as conn:
        conn.executemany("INSERT INTO items VALUES (?, ?)", [("a", "A"), ("b", "B")])
        conn.commit()
    stamp_identity(build, db_role=role, schema_owner=owner)
    db = state / role / f"{role}.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(build, db)
    if pending:
        (mig / "002_add_extra.sql").write_text(_ADD, encoding="utf-8")
        (mig / DECLARATIONS_FILE).write_text(_DECLARATIONS, encoding="utf-8")
    return DbSpec(name=role, db_path=db, migrations_dir=mig, seeds_dir=None,
                  db_role=role, schema_owner=owner)


@dataclass
class Release:
    prod: Path
    specs: dict[str, DbSpec]
    lock: dict[str, Any]
    receipt: dict[str, Any]
    token: Optional[str]
    write_lock: bool = True
    records: dict[str, dict] = field(default_factory=dict)

    def record(self, db: str, /, *, redigest: bool = True, **changes: Any) -> None:
        record = next(r["record"] for r in self.receipt["rehearsals"] if r["db"] == db)
        for key, value in changes.items():
            if "." in key:
                outer, inner = key.split(".")
                record[outer] = {**record[outer], inner: value}
            else:
                record[key] = value
        if redigest:
            record["record_digest"] = record_digest(record)

    def write(self) -> None:
        lock = self.prod / ma.LOCK_NAME
        if self.write_lock:
            lock.write_text(json.dumps(self.lock), encoding="utf-8")
        ops = self.prod / ma.RECEIPT_DIR
        ops.mkdir(exist_ok=True)
        (ops / f"{_ATTEMPT}.json").write_text(json.dumps(self.receipt), encoding="utf-8")

    def authorize(self) -> dict[str, ma.MigrationAuthority]:
        self.write()
        return ma.authorize_build_migration(self.specs, self.token, sr.production_identity())

    def versions(self) -> dict[str, int]:
        return {role: ma.pending_from_copy(spec.db_path, spec.migrations_dir).version
                for role, spec in self.specs.items()}


# The toy Governance and Registry stores below have no reference tables: their
# records carry the block of an unchanged artifact (nothing to reproduce from
# the trees, nothing added), which keeps these tests about the migration part.
_UNCHANGED = {"artifact": {"outgoing_sha256": "0" * 64, "candidate_sha256": "0" * 64,
                           "unchanged": True},
              "columns": [], "ids": [], "added": [], "input_digest": None, "comparison": None,
              "replay": [], "skipped": None}


def _rehearse(spec: DbSpec, snapshot: Path, scratch: Path, governance_digest: Optional[str]) -> dict:
    if spec.db_role not in REFERENCE_ROLES:
        return rehearse_store(spec, snapshot, _sha(snapshot), scratch)
    block = ({**_UNCHANGED, "manifest_sha256": None} if spec.db_role == "governance" else
             {**_UNCHANGED, "governance_record_digest": governance_digest, "dependencies": []})
    prepared = prepare_rehearsal(spec, snapshot, _sha(snapshot), scratch)
    try:
        return inspect_rehearsal(apply_rehearsal(prepared), load_declarations(spec.migrations_dir),
                                 reference=block)
    finally:
        shutil.rmtree(prepared.directory, ignore_errors=True)


@pytest.fixture
def release(production, tmp_path) -> Release:
    """A BUILDING release: snapshots, PASS rehearsal records, held lock."""
    state, prod = production
    identity = sr.production_identity()
    specs, snapshots, rehearsals = {}, [], []
    for role, owner in _ROLES:
        spec = _store(state, tmp_path, role, owner, pending=True)
        snapshot = state / role / "snapshots" / f"{role}.20261116T120000Z.v1.manual.snapshot.db"
        snapshot.parent.mkdir()
        with closing(sqlite3.connect(spec.db_path)) as conn:
            conn.execute("VACUUM INTO ?", (str(snapshot),))
        governance = next((r["record"]["record_digest"] for r in rehearsals if r["db"] == "governance"), None)
        record = _rehearse(spec, snapshot, tmp_path / "scratch", governance)
        assert record["verdict"] == "PASS", record
        specs[role] = spec
        snapshots.append({"db": role, "path": str(snapshot), "integrity": "ok",
                          "bytes": snapshot.stat().st_size, "sha256": _sha(snapshot)})
        rehearsals.append({"db": role, "record": record})
    token = "f" * 32
    lock = {"pid": os.getppid(), "op": "release", "tag": identity.tag, "host": "HOST",
            "started_at": "2026-11-16T12:00:00Z", "token": token, "attempt_id": _ATTEMPT}
    receipt = {"receipt_version": 1, "attempt_id": _ATTEMPT, "tag": identity.tag,
               "commit": identity.commit, "phase": "BUILDING", "snapshots": snapshots,
               "rehearsals": rehearsals}
    return Release(prod, specs, lock, receipt, token)


def test_a_fully_bound_release_authorizes_every_pending_role(release):
    authorities = release.authorize()
    assert sorted(authorities) == ["access", "governance", "registry"]
    for role, authority in authorities.items():
        assert authority.covers(release.specs[role].db_path, (2,))
        assert not authority.covers(release.specs[role].db_path, (2, 3))
        authority.recheck()
    lock = release.prod / ma.LOCK_NAME
    lock.write_text(json.dumps({**release.lock, "token": "0" * 32}), encoding="utf-8")
    with pytest.raises(ma.AdmissionRefused) as refused:
        authorities["registry"].recheck()
    assert refused.value.code == ma.RELEASE_LOCK_NOT_HELD


def _edit_migration(r: Release) -> None:
    path = r.specs["registry"].migrations_dir / "002_add_extra.sql"
    path.write_text(_ADD + "\n-- edited after the rehearsal\n", encoding="utf-8")


def _drop(r: Release, key: str, role: str = "registry") -> None:
    r.receipt[key] = [e for e in r.receipt[key] if e["db"] != role]


MISMATCHES: list[tuple[str, Callable[[Release], None], str, Optional[str]]] = [
    ("no_token", lambda r: setattr(r, "token", None), ma.RELEASE_MIGRATION_REQUIRED, None),
    ("no_lock_file", lambda r: setattr(r, "write_lock", False), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_token", lambda r: r.lock.update(token="e" * 32), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_pid_not_parent", lambda r: r.lock.update(pid=os.getpid()), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_op", lambda r: r.lock.update(op="activate"), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_tag", lambda r: r.lock.update(tag="v0"), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_extra_key", lambda r: r.lock.update(extra=1), ma.RELEASE_LOCK_NOT_HELD, None),
    ("lock_without_attempt", lambda r: r.lock.pop("attempt_id"), ma.RELEASE_LOCK_NOT_HELD, None),
    ("receipt_of_another_attempt", lambda r: r.lock.update(attempt_id="other"), ma.RELEASE_RECEIPT_INVALID, None),
    ("receipt_commit", lambda r: r.receipt.update(commit="0" * 40), ma.RELEASE_RECEIPT_INVALID, None),
    ("receipt_phase", lambda r: r.receipt.update(phase="SNAPSHOTTED"), ma.RELEASE_RECEIPT_INVALID, None),
    ("receipt_version", lambda r: r.receipt.pop("receipt_version"), ma.RELEASE_RECEIPT_INVALID, None),
    ("no_snapshot_entry", lambda r: _drop(r, "snapshots"), ma.RELEASE_RECEIPT_INVALID, None),
    ("no_rehearsal", lambda r: _drop(r, "rehearsals"), ma.REHEARSAL_RECORD_MISSING, None),
    ("record_tampered", lambda r: r.record("registry", redigest=False, to_version=3),
     ma.REHEARSAL_RECORD_MISMATCH, "record_digest"),
    ("record_version", lambda r: r.record("registry", record_version=1), ma.REHEARSAL_RECORD_MISMATCH, "record_version"),
    ("role", lambda r: r.record("registry", role="governance"), ma.REHEARSAL_RECORD_MISMATCH, "role"),
    ("store", lambda r: r.record("registry", **{"store.schema_owner": "MK"}), ma.REHEARSAL_RECORD_MISMATCH, "store"),
    ("source", lambda r: r.record("registry", **{"source.sha256": "0" * 64}), ma.REHEARSAL_RECORD_MISMATCH, "source"),
    ("candidate", lambda r: r.record("registry", **{"candidate.commit": "0" * 40}),
     ma.REHEARSAL_RECORD_MISMATCH, "candidate"),
    ("migration_on_disk", _edit_migration, ma.REHEARSAL_RECORD_MISMATCH, "migrations"),
    ("declarations", lambda r: r.record("registry", **{"declarations.sha256": "0" * 64}),
     ma.REHEARSAL_RECORD_MISMATCH, "declarations"),
    ("from_version", lambda r: r.record("registry", from_version=0), ma.REHEARSAL_RECORD_MISMATCH, "from_version"),
    ("to_version", lambda r: r.record("registry", to_version=3), ma.REHEARSAL_RECORD_MISMATCH, "to_version"),
    ("verdict_block", lambda r: r.record("registry", verdict="BLOCK"), ma.REHEARSAL_NOT_PASS, None),
    ("verdict_loss_consent", lambda r: r.record("registry", verdict="LOSS_CONSENT_REQUIRED"),
     ma.REHEARSAL_NOT_PASS, None),
]


@pytest.mark.parametrize("mutate, code, field_name", [m[1:] for m in MISMATCHES], ids=[m[0] for m in MISMATCHES])
def test_any_single_mismatch_refuses_every_role(release, mutate, code, field_name):
    mutate(release)
    with pytest.raises(ma.AdmissionRefused) as refused:
        release.authorize()
    assert refused.value.code == code, str(refused.value)
    assert refused.value.field == field_name


def test_a_live_store_differing_from_its_snapshot_refuses_all_roles(release):
    with closing(sqlite3.connect(release.specs["governance"].db_path)) as conn:
        conn.execute("UPDATE items SET label = 'changed' WHERE item_id = 'b'")
        conn.commit()
    with pytest.raises(ma.AdmissionRefused) as refused:
        release.authorize()
    assert refused.value.code == ma.LIVE_SNAPSHOT_DIFFERENT
    assert "VALUE_CHANGED items.label" in refused.value.detail and "changed" in refused.value.detail


def _hold_in_wal(db: Path, sql: str) -> None:
    """Commit ``sql`` so that it lives only in the ``-wal`` beside ``db``."""
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute(sql)
    conn.commit()
    wal = db.with_name(db.name + "-wal")
    held = db.with_name(db.name + ".held")
    shutil.copy2(wal, held)
    conn.close()
    held.replace(wal)


def test_pending_work_is_read_from_a_copy_without_touching_the_live_files(production, tmp_path):
    state, _ = production
    spec = _store(state, tmp_path, "registry", "EC", pending=False)
    (spec.migrations_dir / "002_a.sql").write_text(_ADD, encoding="utf-8")
    (spec.migrations_dir / "003_b.sql").write_text("CREATE TABLE b (x);", encoding="utf-8")
    _hold_in_wal(spec.db_path, "INSERT INTO _schema_version VALUES (2, 't', 'only in the wal')")
    before = _tree(state)
    pending = ma.pending_from_copy(spec.db_path, spec.migrations_dir)
    assert _tree(state) == before  # no fold, no new sidecar, same bytes
    assert (pending.version, pending.versions) == (2, (3,))  # the -wal was read


def test_no_pending_work_needs_no_authority(production, tmp_path):
    state, _ = production
    specs = {role: _store(state, tmp_path, role, owner, pending=False) for role, owner in _ROLES}
    assert ma.pending_from_copy(specs["registry"].db_path, specs["registry"].migrations_dir).versions == ()
    assert ma.authorize_build_migration(specs, None, sr.production_identity()) == {}


@pytest.mark.parametrize("content, code", [(None, ma.STORE_MISSING), (b"not a database" * 99, ma.PENDING_UNREADABLE)],
                         ids=["missing_store", "unreadable_copy"])
def test_an_unreadable_or_missing_store_never_reads_as_no_work(production, tmp_path, content, code):
    state, _ = production
    db = state / "registry" / "registry.db"
    db.parent.mkdir()
    if content is not None:
        db.write_bytes(content)
    with pytest.raises(ma.AdmissionRefused) as refused:
        ma.pending_from_copy(db, tmp_path)
    assert refused.value.code == code


@pytest.mark.parametrize("damage, failure_class, locked, code", [
    (None, None, False, ma.RECOVERY_NOT_QUALIFIED),
    (None, "schema_drift", False, ma.RECOVERY_NOT_QUALIFIED),
    (None, "missing_empty", False, ma.RECOVERY_NOT_QUALIFIED),
    (None, "file_header_corruption", False, ma.RECOVERY_NOT_QUALIFIED),
    ("delete", "missing_empty", True, ma.RECOVERY_UNDER_RELEASE_LOCK),
    ("delete", "missing_empty", False, None),
    ("garble", "file_header_corruption", False, None),
], ids=["healthy", "outdated", "present_claimed_missing", "healthy_claimed_corrupt",
        "under_release_lock", "missing", "corrupt"])
def test_qualified_recovery_only_for_a_missing_or_corrupt_unlocked_store(
        production, tmp_path, damage, failure_class, locked, code):
    state, prod = production
    spec = _store(state, tmp_path, "registry", "EC", pending=False)
    if damage == "delete":
        spec.db_path.unlink()
    elif damage == "garble":
        spec.db_path.write_bytes(b"\0garbage" * 512)
    if locked:
        (prod / ma.LOCK_NAME).write_text("{}", encoding="utf-8")
    if code is not None:
        with pytest.raises(ma.AdmissionRefused) as refused:
            ma.authorize_qualified_recovery(spec, failure_class)
        assert refused.value.code == code
        return
    authority = ma.authorize_qualified_recovery(spec, failure_class)
    assert authority.replacement.parent == spec.db_path.parent
    assert authority.permits(authority.replacement)
    assert not authority.permits(spec.db_path)
    assert not authority.permits(state / "governance" / "governance.db")


# --------------------------------------------------------------------------
# The build's step 4: the one caller that migrates productive stores
# --------------------------------------------------------------------------

_STEP = "4 migrate"


def _step4(specs: dict[str, DbSpec], token: Optional[str]) -> tuple[int, list[str]]:
    """``cli.build_steps().migrate`` over ``specs`` as a build runs it (its
    target is the directory holding every store), under the scratch
    release's own identity: exit 1 when anything failed, and its lines."""
    lines: list[str] = []
    target = Path(os.path.commonpath([str(spec.db_path.parent.parent) for spec in specs.values()]))
    context = type("Context", (), {"target": target, "lock_token": token,
                                   "identity": sr.production_identity()})()
    failed = build_steps(specs).migrate(context, lines.append)
    return (1 if failed else 0), lines


def test_step_4_applies_every_authorized_role(release):
    release.write()
    assert _step4(release.specs, release.token) == (0, [
        f"{_STEP} | {role} | APPLIED | v1 -> v2 | 002" for role in release.specs])
    assert release.versions() == {role: 2 for role in release.specs}
    for spec in release.specs.values():  # the pre-migration snapshot stays
        assert list((spec.db_path.parent / "snapshots").glob(f"{spec.name}.*.pre_migration.snapshot.db"))


def test_a_failure_stops_the_run_and_names_every_store_state(release, monkeypatch):
    real = cli_mod.snapshot_database

    def failing(db_path, *args, **kwargs):
        if Path(db_path).name == "registry.db":
            raise SnapshotError("disk full (test)")
        return real(db_path, *args, **kwargs)

    monkeypatch.setattr(cli_mod, "snapshot_database", failing)
    release.write()
    assert _step4(release.specs, release.token) == (1, [
        f"{_STEP} | governance | APPLIED | v1 -> v2 | 002",
        f"{_STEP} | registry | FAILED | v1 -> v1 reached | SnapshotError: disk full (test)",
        f"{_STEP} | access | UNTOUCHED | v1 | pending 002 not started",
    ])
    assert release.versions() == {"governance": 2, "registry": 1, "access": 1}


def test_a_refused_step_4_touches_no_store(release):
    release.token = "e" * 32
    release.write()
    state = release.specs["registry"].db_path.parent.parent
    before = _tree(state)
    with pytest.raises(ma.AdmissionRefused) as refused:
        _step4(release.specs, release.token)
    assert refused.value.code == ma.RELEASE_LOCK_NOT_HELD
    assert _tree(state) == before


def _lock_and_receipt(prod: Path, **receipt: Any) -> Release:
    identity = sr.production_identity()
    token = "f" * 32
    lock = {"pid": os.getppid(), "op": "release", "tag": identity.tag, "host": "HOST",
            "started_at": "2026-11-16T12:00:00Z", "token": token, "attempt_id": _ATTEMPT}
    doc = {"receipt_version": 1, "attempt_id": _ATTEMPT, "tag": identity.tag,
           "commit": identity.commit, "phase": "BUILDING", "snapshots": [], "rehearsals": [],
           **receipt}
    return Release(prod, {}, lock, doc, token)


# Every key of the receipt the release flow writes (tools/release/release-flow.ps1:
# from its first write, and `generation` from its FREEZE). The flow's own test asserts
# a real run's receipt has exactly these keys and its lock exactly `ma.LOCK_KEYS`; the
# shape test below feeds admission exactly these keys -- one definition, read on both sides.
FLOW_RECEIPT_KEYS = frozenset({
    "attempt_id", "tag", "commit", "prod_root", "candidate", "outgoing", "started_at",
    "confirmed_at", "phase", "terminal", "current", "previous", "last_command", "snapshots",
    "start", "identity", "manual_actions", "observations",
    "receipt_version", "outgoing_release_id", "rehearsals", "approvals", "generation",
})


def test_the_flow_s_lock_and_receipt_shape_is_admitted_as_no_change(production, tmp_path):
    """A lock and a receipt with exactly the release flow's key sets, no
    rehearsal and nothing pending: admission reads both and finds nothing to
    authorize."""
    state, prod = production
    specs = {role: _store(state, tmp_path, role, owner, pending=False) for role, owner in _ROLES}
    identity = sr.production_identity()
    lock = {"pid": os.getppid(), "op": "release", "tag": identity.tag, "host": "HOST",
            "started_at": "2026-11-16T12:00:00.000Z", "token": "f" * 32, "attempt_id": _ATTEMPT}
    receipt = {
        "attempt_id": _ATTEMPT, "tag": identity.tag, "commit": identity.commit,
        "prod_root": str(prod), "candidate": str(identity.root), "outgoing": str(identity.root.parent / "r0"),
        "started_at": "2026-11-16T12:00:00.000Z", "confirmed_at": "2026-11-16T12:00:01.000Z",
        "phase": "BUILDING", "terminal": None, "current": None, "previous": None, "last_command": None,
        "snapshots": [], "start": None, "identity": None, "manual_actions": [], "observations": [],
        "receipt_version": 1, "outgoing_release_id": "r0", "rehearsals": [], "approvals": [],
        "generation": {"outgoing": "base", "freeze_sha256": "0" * 64},
    }
    assert set(lock) == ma.LOCK_KEYS and set(receipt) == FLOW_RECEIPT_KEYS
    release = Release(prod, specs, lock, receipt, lock["token"])
    assert release.authorize() == {}


# --------------------------------------------------------------------------
# Reference releases: real schemas, real rehearsal records
# --------------------------------------------------------------------------


@dataclass
class _RefRelease:
    prod: Path
    executing: Path
    outgoing: Path
    instance: Path
    scratch: Path
    specs: dict[str, DbSpec]
    release: Optional[Release] = None

    def introduce_client(self) -> None:
        def introduce(data: dict) -> None:
            _clients(data).append({**_client(data, "external_1"), "client_id": _E9,
                                   "display_name": "Probe", "description": None})
        _edit_json(self.executing, _GOV_BASELINE, introduce)
        _declare_role(self.executing, _ALL_FALSE_ROLE)

    def introduce_profile(self, client_id: str, *more: str) -> dict:
        """Introduce ``probe-introduced`` (and ``more`` IDs) for ``client_id``,
        with a placement entry each; returns the first one's entry."""
        def introduce(data: dict) -> None:
            _introduce_profile(data)
            _profiles(data)[-1]["client_id"] = client_id
            for pid in more:
                _profiles(data).append({**_profiles(data)[-1], "runtime_profile_id": pid})
        _edit_json(self.executing, _REG_BASELINE, introduce)
        rows = _profiles(json.loads(self.executing.joinpath(*_REG_BASELINE).read_text("utf-8")))
        place = _placement(rows[-1 - len(more):])
        self.placement(place)
        return place[_NEW_PROFILE]

    def placement(self, profiles: dict) -> None:
        _write_machine(self.instance, "registry_placement.local.json",
                       {"version": 1, "profiles": profiles})

    def snapshot(self) -> tuple[dict, list]:
        """Snapshot the live stores (as the flow's leg 2 does) and write lock
        + receipt carrying them, without rehearsals."""
        snapshots, entries = {}, []
        for role, spec in self.specs.items():
            snapshot = spec.db_path.parent / "snapshots" / f"{role}.20261116T120000Z.v1.manual.snapshot.db"
            snapshot.parent.mkdir(exist_ok=True)
            with closing(sqlite3.connect(spec.db_path)) as conn:
                conn.execute("VACUUM INTO ?", (str(snapshot),))
            snapshots[role] = (snapshot, _sha(snapshot))
            entries.append({"db": role, "path": str(snapshot), "integrity": "ok",
                            "bytes": snapshot.stat().st_size, "sha256": _sha(snapshot)})
        self.release = _lock_and_receipt(
            self.prod, outgoing_release_id=self.outgoing.name, snapshots=entries)
        self.release.specs = self.specs
        return snapshots, entries

    def rehearse(self) -> mr.ReleaseRehearsal:
        """Snapshot the live stores, rehearse, and write lock + receipt."""
        snapshots, _ = self.snapshot()
        result = mr.rehearse_release(
            snapshots, self.scratch, outgoing_root=self.outgoing, candidate_root=self.executing,
            instance_dir=self.instance, governance_tooling=_gov_factory,
            registry_tooling=_reg_factory, specs=self.specs)
        self.release.receipt["rehearsals"] = [
            {"db": role, "record": record} for role, record in result.records.items()]
        return result

    def authorize(self) -> dict[str, ma.MigrationAuthority]:
        self.release.write()
        return ma.authorize_build_migration(self.specs, self.release.token, sr.production_identity(),
                                            instance_dir=self.instance)

    def live(self, role: str, *statements: str) -> None:
        with closing(sqlite3.connect(self.specs[role].db_path)) as conn:
            for statement in statements:
                conn.execute(statement)
            conn.commit()


def _ref_release(production, tmp_path, *, registry_pending: bool = False) -> _RefRelease:
    """Live Governance (internal_0, external_1, internal_2) and an empty Registry
    (current, or at v12 with ``registry_pending`` and an owner declaration for
    013 in a copied migrations dir) in the marked state; the executing release
    r1 and its sibling r0 (the outgoing release) carry copies of the tracked
    sources."""
    state, prod = production
    # The tracked sources copied into r1 below sit under this checkout's package
    # (`_MK[0]`, `os_organism` since BL-205), so r1's manifest states that layout:
    # a v1 manifest would send every reader to the v1 package directory
    # (REFERENCE_SOURCE_INVALID).
    _as_layout(prod / "releases" / "r1", _MK[0])
    identity = sr.production_identity()
    build = tmp_path / "build"
    (build / "governance").mkdir(parents=True)
    gov = provision_test_governance_db(build / "governance",
                                       clients=["external_1", "external_2", "internal_2"])
    stamp_identity(gov, db_role="governance", schema_owner="MK")
    reg_migrations = _REAL_ROOT.joinpath(*_EC, "migrations")
    if registry_pending:
        reg_migrations = tmp_path / "reg-migrations"
        shutil.copytree(_REAL_ROOT.joinpath(*_EC, "migrations"), reg_migrations)
        (reg_migrations / DECLARATIONS_FILE).write_text(_REGISTRY_013, encoding="utf-8")
    reg = build / "registry" / "registry.db"
    reg.parent.mkdir()
    MigrationRunner(reg, reg_migrations).migrate_up(target=12 if registry_pending else None)
    stamp_identity(reg, db_role="registry", schema_owner="EC")
    specs = {}
    for role, owner, source, migrations in (
            ("governance", "MK", gov, _REAL_ROOT.joinpath(*_MK, "migrations")),
            ("registry", "EC", reg, reg_migrations)):
        db = state / role / f"{role}.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, db)
        specs[role] = DbSpec(name=role, db_path=db, migrations_dir=migrations, seeds_dir=None,
                             db_role=role, schema_owner=owner)
    executing = _copy_tree(identity.root)
    outgoing = _copy_tree(identity.root.parent / "r0")
    instance = tmp_path / "instance"
    _write_machine(instance, "client_topology.local.json",
                   {"version": 1, "clients": [_I2_ENTRY, _E9_ENTRY]})
    return _RefRelease(prod, executing, outgoing, instance, tmp_path / "scratch", specs)


@pytest.fixture
def ref(production, tmp_path) -> _RefRelease:
    return _ref_release(production, tmp_path)


def _with_production_e9(r: _RefRelease) -> None:
    """Live Governance already holds external_9 exactly as the candidate will."""
    r.live("governance",
           "INSERT INTO clients (client_id, display_name, description, client_type, client_kind, "
           "grants, status, created_at, updated_at, updated_by) VALUES ('external_9', 'Probe', NULL, "
           "'external', 'external', '{}', 'active', 't', 't', 'test')",
           "INSERT INTO client_bindings (client_id, binding_kind, binding_value, status) "
           "VALUES ('external_9', 'process_anchor', 'a-prod', 'active')")


# (case, Governance ADD, Registry profile client, expected authorities {role: added IDs})
_AUTHORIZED = [
    ("reference_only", False, "internal_2", {"registry": (_NEW_PROFILE,)}),
    ("client_added_same_release", True, _E9,
     {"governance": (_E9,), "registry": (_NEW_PROFILE,)}),
]


@pytest.mark.parametrize(("gov_add", "client", "expected"), [c[1:] for c in _AUTHORIZED],
                         ids=[c[0] for c in _AUTHORIZED])
def test_a_reference_release_authorizes_its_adds(ref, gov_add, client, expected):
    if gov_add:
        ref.introduce_client()
    ref.introduce_profile(client)
    result = ref.rehearse()
    assert result.verdict == "PASS"
    authorities = ref.authorize()
    assert {role: a.added_ids for role, a in authorities.items()} == expected
    for role, authority in authorities.items():
        record = result.records[role]
        assert authority.versions == () and authority.record_digest == record["record_digest"]
        assert authority.input_digest == record["reference"]["input_digest"]
        assert authority.artifact == (record["reference"]["artifact"]["outgoing_sha256"],
                                      record["reference"]["artifact"]["candidate_sha256"])
        assert authority.covers_ids(ref.specs[role].db_path, expected[role])
        assert not authority.covers_ids(ref.specs[role].db_path, ())
        authority.recheck()


def test_an_observed_role_gets_no_authority_and_its_drift_is_ignored(ref):
    ref.introduce_client()
    assert ref.rehearse().records["registry"]["state"] == mr.OBSERVED
    ref.live("registry", "CREATE TABLE unrelated_drift (x)")
    assert {role: a.added_ids for role, a in ref.authorize().items()} == {"governance": (_E9,)}


def _block(r: _RefRelease, role: str) -> dict:
    return next(e["record"] for e in r.release.receipt["rehearsals"] if e["db"] == role)


def _tamper(r: _RefRelease, role: str, edit) -> None:
    record = _block(r, role)
    edit(record["reference"])
    record["record_digest"] = record_digest(record)


# (case, setup before rehearsal, change after it, code, field or detail part)
_REFUSED = [
    ("noop_prerequisite_missing_live",
     lambda r: (_with_production_e9(r), r.introduce_client(), r.introduce_profile(_E9)),
     lambda r: r.live("governance", "DELETE FROM client_bindings WHERE client_id = 'external_9'",
                      "DELETE FROM clients WHERE client_id = 'external_9'"),
     ma.REFERENCE_LIVE_DIFFERENT, "external_9"),
    ("dependency_client_changed_live", lambda r: r.introduce_profile("internal_2"),
     lambda r: r.live("governance",
                      "UPDATE clients SET display_name = 'Changed' WHERE client_id = 'internal_2'"),
     ma.REFERENCE_LIVE_DIFFERENT, "internal_2"),
    ("one_block_record", lambda r: (r.introduce_profile("internal_2"), r.placement({})),
     lambda r: None, ma.REHEARSAL_NOT_PASS, "PLACEMENT_INPUT_MISSING"),
    ("input_entry_changed", lambda r: r.introduce_profile("internal_2"),
     lambda r: r.placement({_NEW_PROFILE: {**json.loads((r.instance / "registry_placement.local.json")
                                                        .read_text("utf-8"))["profiles"][_NEW_PROFILE],
                                           "port": 9999}}),
     ma.REFERENCE_INPUT_CHANGED, _NEW_PROFILE),
    ("governance_digest_tampered", lambda r: r.introduce_profile("internal_2"),
     lambda r: _tamper(r, "registry", lambda b: b.update(governance_record_digest="0" * 64)),
     ma.REHEARSAL_RECORD_MISMATCH, "governance_record_digest"),
    ("artifact_sha_tampered", lambda r: r.introduce_profile("internal_2"),
     lambda r: _tamper(r, "registry", lambda b: b["artifact"].update(candidate_sha256="0" * 64)),
     ma.REHEARSAL_RECORD_MISMATCH, "reference"),
]


@pytest.mark.parametrize(("setup", "change", "code", "named"), [c[1:] for c in _REFUSED],
                         ids=[c[0] for c in _REFUSED])
def test_a_reference_release_refuses_every_role(ref, setup, change, code, named):
    setup(ref)
    ref.rehearse()
    change(ref)
    with pytest.raises(ma.AdmissionRefused) as refused:
        ref.authorize()
    assert refused.value.code == code, str(refused.value)
    assert named in str(refused.value) or refused.value.field == named, str(refused.value)


# --------------------------------------------------------------------------
# The build's step 4 runs the reference ADDs
# --------------------------------------------------------------------------


def _run_step4(r: _RefRelease, monkeypatch) -> tuple[int, list[str]]:
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(r.instance))
    r.release.write()
    return _step4(r.specs, r.release.token)


def _ids(r: _RefRelease, role: str) -> list[str]:
    table, key = ("clients", "client_id") if role == "governance" else (
        "runtime_instances", "runtime_profile_id")
    with closing(sqlite3.connect(r.specs[role].db_path)) as conn:
        return [row[0] for row in conn.execute(f"SELECT {key} FROM {table} ORDER BY {key}")]


def test_a_reference_only_release_adds_the_client_then_the_profile(ref, monkeypatch):
    ref.introduce_client()
    ref.introduce_profile(_E9)
    ref.rehearse()
    code, lines = _run_step4(ref, monkeypatch)
    assert (code, lines) == (0, [
        f"4 migrate | governance | ADD | {_E9} | ADDED",
        f"4 migrate | registry | ADD | {_NEW_PROFILE} | ADDED",
    ])
    assert _E9 in _ids(ref, "governance") and _ids(ref, "registry") == [_NEW_PROFILE]


def test_migrations_run_before_the_adds(production, tmp_path, monkeypatch):
    ref = _ref_release(production, tmp_path, registry_pending=True)
    ref.introduce_profile("internal_2")
    ref.rehearse()
    code, lines = _run_step4(ref, monkeypatch)
    assert (code, lines) == (0, [
        "4 migrate | governance | NO-OP | no pending migrations and no reference ADDs",
        "4 migrate | registry | APPLIED | v12 -> v13 | 013",
        f"4 migrate | registry | ADD | {_NEW_PROFILE} | ADDED",
    ])


def test_an_owner_refusal_stops_the_run_and_keeps_the_governance_add(ref, monkeypatch):
    ref.introduce_client()
    ref.introduce_profile(_E9, "probe-second")
    ref.rehearse()

    def refused(self, inst):  # the owner's own collision refusal, raised as add_instance does
        raise ContainerNameCollisionError(inst.runtime_profile_id, inst.container_name, ("other-profile",))
    monkeypatch.setattr(RegistryTooling, "add_instance", refused)
    code, lines = _run_step4(ref, monkeypatch)
    assert (code, lines) == (1, [
        f"4 migrate | governance | ADD | {_E9} | ADDED",
        f"4 migrate | registry | ADD | {_NEW_PROFILE} | FAILED | "
        f"REFERENCE_ADD_REFUSED: {_NEW_PROFILE}: CONTAINER_NAME_COLLISION: container_name "
        f"'probe_introduced' is already used by ['other-profile']",
        "4 migrate | registry | ADD | probe-second | UNTOUCHED",
    ])
    assert not any(_E9_ENTRY["bindings"][0]["binding_value"] in line for line in lines)
    assert _E9 in _ids(ref, "governance") and _ids(ref, "registry") == []


def test_a_failed_migration_leaves_every_add_untouched(production, tmp_path, monkeypatch):
    ref = _ref_release(production, tmp_path, registry_pending=True)
    ref.introduce_client()
    ref.introduce_profile(_E9)
    ref.rehearse()

    def failing(db_path, *args, **kwargs):
        raise SnapshotError("disk full (test)")
    monkeypatch.setattr(cli_mod, "snapshot_database", failing)
    code, lines = _run_step4(ref, monkeypatch)
    assert (code, lines) == (1, [
        "4 migrate | registry | FAILED | v12 -> v12 reached | SnapshotError: disk full (test)",
        f"4 migrate | governance | ADD | {_E9} | UNTOUCHED",
        f"4 migrate | registry | ADD | {_NEW_PROFILE} | UNTOUCHED",
    ])
    assert _E9 not in _ids(ref, "governance")


def test_an_add_without_covering_authority_writes_nothing(ref):
    ref.introduce_profile("internal_2")
    ref.rehearse()
    authority = ref.authorize()["registry"]
    before = ref.specs["registry"].db_path.read_bytes()
    for wrong, ids in ((authority, ("probe-other",)), (None, (_NEW_PROFILE,))):
        with pytest.raises(ri.ReferenceRefused) as refused:
            ri.run_reference_adds(wrong, ids, governance_db=ref.specs["governance"].db_path,
                                  registry_db=ref.specs["registry"].db_path)
        assert refused.value.code is ri.ReferenceRefusal.ADD_NOT_AUTHORIZED
    assert ref.specs["registry"].db_path.read_bytes() == before


def test_an_input_change_after_authorization_refuses_before_the_add(ref):
    place = ref.introduce_profile("internal_2")
    ref.rehearse()
    authority = ref.authorize()["registry"]
    ref.placement({_NEW_PROFILE: {**place, "port": place["port"] + 1}})
    with pytest.raises(ma.AdmissionRefused) as refused:
        authority.recheck()
    assert refused.value.code == ma.REFERENCE_INPUT_CHANGED
    step = ri.run_reference_adds(authority, authority.added_ids,
                                 governance_db=ref.specs["governance"].db_path,
                                 registry_db=ref.specs["registry"].db_path)
    assert step.failed and [(o.id, o.status, o.code) for o in step.outcomes] == [
        (_NEW_PROFILE, "FAILED", ma.REFERENCE_INPUT_CHANGED)]
    assert _ids(ref, "registry") == []


# --------------------------------------------------------------------------
# Bound PL approvals: CONFLICT_EXCEPTION and INTENTIONAL_LOSS
# --------------------------------------------------------------------------

_LOSSY = '''
from os_organism.persistence.store_compare import DeclaredChange

_IDS = "SELECT item_id FROM items ORDER BY item_id"


def _ids_kept(before, after):
    return [] if before.execute(_IDS).fetchall() == after.execute(_IDS).fetchall() else ["ids changed"]


DECLARATIONS = {2: DeclaredChange(frozenset({"items"}), _ids_kept, "drop label", intentional_loss=True)}
'''


def _declare_external_2(r: _RefRelease, **fields: Any) -> None:
    """The instance topology's entry of external_2 (replacing an earlier one)
    with `fields`; the other entries stay."""
    path = r.instance / "client_topology.local.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"version": 1, "clients": []}
    data["clients"] = [e for e in data["clients"] if e.get("client_id") != "external_2"]
    data["clients"].append({"client_id": "external_2", **fields})
    _write_machine(r.instance, "client_topology.local.json", data)


def _conflict_on_external_2(r: _RefRelease) -> None:
    """Production holds external_2 as the outgoing release has it; the
    candidate changes its display name. The instance topology declares the
    name production keeps (a CONFLICT_EXCEPTION needs it)."""
    r.live("governance", "UPDATE clients SET display_name = 'ChatGPT', description = NULL, "
                         "visible_in_ui = 1 WHERE client_id = 'external_2'")
    _edit_json(r.executing, _GOV_BASELINE,
               lambda d: _client(d, "external_2").update(display_name="ChatGPT Next"))
    _declare_external_2(r, display_name="ChatGPT")


def _lossy_access(r: _RefRelease, tmp_path: Path) -> None:
    """A toy Access store whose pending 002 drops ``items.label`` (2 values),
    declared as an intentional loss."""
    spec = _store(r.specs["governance"].db_path.parent.parent, tmp_path, "access", "EC", pending=False)
    (spec.migrations_dir / "002_drop_label.sql").write_text("ALTER TABLE items DROP COLUMN label;",
                                                            encoding="utf-8")
    (spec.migrations_dir / DECLARATIONS_FILE).write_text(_LOSSY, encoding="utf-8")
    r.specs["access"] = spec


def _approve(r: _RefRelease, result: mr.ReleaseRehearsal, pick=lambda a: True,
             edit=lambda e: None, extra: Optional[dict] = None) -> None:
    identity = sr.production_identity()
    entries = []
    for record in result.records.values():
        for required in record["approvals_required"]:
            if pick(required):
                entry = ma.approval_entry(required, record, attempt_id=_ATTEMPT,
                                          tag=identity.tag, commit=identity.commit)
                edit(entry)
                entries.append(entry)
    r.release.receipt["approvals"] = entries + ([extra] if extra else [])


def test_a_compatible_conflict_is_admitted_with_its_exact_approval(ref, monkeypatch):
    _conflict_on_external_2(ref)
    result = ref.rehearse()
    record = result.records["governance"]
    assert (record["verdict"], record["reasons"]) == (mr.APPROVAL_REQUIRED, [])
    assert [(e["id"], e["verdict"]) for e in record["reference"]["ids"]] == [("external_2", "CONFLICT")]
    [required] = record["approvals_required"]
    assert (required["kind"], required["id"], required["fields"], required["proof"]) == (
        mr.CONFLICT_EXCEPTION, "external_2", ["display_name"],
        {"owner": "MK", "check": "judge_client", "verdict": "COMPATIBLE"})
    _approve(ref, result)
    code, lines = _run_step4(ref, monkeypatch)
    assert (code, lines) == (0, [
        "4 migrate | NO-OP | no target store has pending migrations or reference ADDs"])
    with closing(sqlite3.connect(ref.specs["governance"].db_path)) as conn:
        assert conn.execute("SELECT display_name FROM clients WHERE client_id = 'external_2'"
                            ).fetchone() == ("ChatGPT",)


class TestConflictExceptionNeedsTheTopology:
    """A CONFLICT_EXCEPTION is required -- the row
    approvable -- only when the instance topology declares the value
    production keeps; the start preflight's reconstruction builds the row
    from that topology. MK's proof still runs first and is unchanged."""

    # (case, display_name the topology declares, approvable)
    _DECLARED = [("topology_is_the_kept_value", "ChatGPT", True),
                 ("topology_is_the_release_baseline", "ChatGPT Next", False),
                 ("topology_is_a_third_value", "ChatGPT Other", False)]

    @pytest.mark.parametrize(("declared", "approvable"), [c[1:] for c in _DECLARED], ids=[c[0] for c in _DECLARED])
    def test_an_exception_is_approvable_only_when_the_topology_declares_the_kept_value(
            self, ref, declared, approvable):
        _conflict_on_external_2(ref)
        _declare_external_2(ref, display_name=declared)
        record = ref.rehearse().records["governance"]
        [conflict] = record["reference"]["conflicts"]
        assert [(e["id"], e["verdict"]) for e in record["reference"]["ids"]] == [("external_2", "CONFLICT")]
        if approvable:
            assert (record["verdict"], record["reasons"], conflict["proven"]) == (mr.APPROVAL_REQUIRED, [], True)
            [required] = record["approvals_required"]
            assert (required["kind"], required["id"], required["fields"]) == (
                mr.CONFLICT_EXCEPTION, "external_2", ["display_name"])
            return
        assert (record["verdict"], record["reasons"]) == ("BLOCK", ["REFERENCE_CHANGED_DIFFERENT"])
        assert (conflict["proven"], conflict["findings"]) == (False, [
            "display_name: not declared (client_topology.local.json declares another value than the one "
            "production keeps)"])
        assert record["approvals_required"] == []
        assert declared not in json.dumps(record), "the record stays value-free"


_BAD_CONFLICT_APPROVALS = [
    ("no_approval", lambda r, res: _approve(r, res, pick=lambda a: False), ma.APPROVAL_MISSING),
    ("approval_for_another_id",
     lambda r, res: _approve(r, res, edit=lambda e: e.update(id="external_1")), ma.APPROVAL_MISSING),
    ("approval_for_other_differences",
     lambda r, res: _approve(r, res, edit=lambda e: e.update(differences_digest="0" * 64)),
     ma.APPROVAL_MISSING),
    ("an_entry_no_record_requires",
     lambda r, res: _approve(r, res, extra={"kind": mr.INTENTIONAL_LOSS, "db": "registry"}),
     ma.APPROVAL_NOT_REQUIRED),
]


@pytest.mark.parametrize(("approve", "code"), [c[1:] for c in _BAD_CONFLICT_APPROVALS],
                         ids=[c[0] for c in _BAD_CONFLICT_APPROVALS])
def test_a_conflict_without_its_exact_approval_refuses_every_role(ref, approve, code):
    _conflict_on_external_2(ref)
    approve(ref, ref.rehearse())
    with pytest.raises(ma.AdmissionRefused) as refused:
        ref.authorize()
    assert refused.value.code == code, str(refused.value)


# (case, live change before rehearsal, candidate edit, finding named)
_UNPROVEN = [
    ("client_without_manifest_role", lambda r: None,
     lambda r: _edit_json(r.executing, _GOV_BASELINE,
                          lambda d: _client(d, "external_1").update(display_name="Claude Next")),
     "role"),
    ("authz_flag_mk_does_not_permit",
     lambda r: r.live("governance", "UPDATE clients SET worker_authorized = 1 WHERE client_id = 'external_2'"),
     _conflict_on_external_2, "worker_authorized"),
]


@pytest.mark.parametrize(("live", "edit", "finding"), [c[1:] for c in _UNPROVEN],
                         ids=[c[0] for c in _UNPROVEN])
def test_an_unproven_conflict_is_block_even_with_an_approval_entry(ref, live, edit, finding):
    live(ref)
    edit(ref)
    record = ref.rehearse().records["governance"]
    assert record["verdict"] == "BLOCK" and "REFERENCE_CHANGED_DIFFERENT" in record["reasons"]
    [conflict] = record["reference"]["conflicts"]
    assert not conflict["proven"] and any(f.startswith(finding) for f in conflict["findings"])
    assert record["approvals_required"] == []
    [entry] = record["reference"]["ids"]
    identity = sr.production_identity()
    ref.release.receipt["approvals"] = [ma.approval_entry(
        {"kind": mr.CONFLICT_EXCEPTION, "db": "governance", "id": entry["id"],
         "fields": [], "differences_digest": entry["differences_digest"],
         "proof": {"owner": "MK", "check": "judge_client", "verdict": "COMPATIBLE"}},
        record, attempt_id=_ATTEMPT, tag=identity.tag, commit=identity.commit)]
    with pytest.raises(ma.AdmissionRefused) as refused:
        ref.authorize()
    assert refused.value.code == ma.REHEARSAL_NOT_PASS


# (case, with a conflict, the approvals given, expected refusal or None)
_LOSS_CASES = [
    ("loss_exact", False, {}, None),
    ("loss_without_approval", False, {"pick": lambda a: False}, ma.APPROVAL_MISSING),
    ("loss_another_measure", False,
     {"edit": lambda e: e.update(loss={**e["loss"], "dropped_non_null_values": 1})}, ma.APPROVAL_MISSING),
    ("both_kinds_both_given", True, {}, None),
    ("both_kinds_only_the_loss", True,
     {"pick": lambda a: a["kind"] == mr.INTENTIONAL_LOSS}, ma.APPROVAL_MISSING),
    ("both_kinds_only_the_conflict", True,
     {"pick": lambda a: a["kind"] == mr.CONFLICT_EXCEPTION}, ma.APPROVAL_MISSING),
]


@pytest.mark.parametrize(("conflict", "approval", "code"), [c[1:] for c in _LOSS_CASES],
                         ids=[c[0] for c in _LOSS_CASES])
def test_an_intentional_loss_needs_its_exact_approval(ref, tmp_path, conflict, approval, code):
    _lossy_access(ref, tmp_path)
    if conflict:
        _conflict_on_external_2(ref)
    result = ref.rehearse()
    access = result.records["access"]
    assert access["verdict"] == mr.APPROVAL_REQUIRED
    assert access["approvals_required"] == [{
        "kind": mr.INTENTIONAL_LOSS, "db": "access", "version": 2, "objects": ["items"],
        "loss": {"rows_removed": 0, "dropped_non_null_values": 2, "values_overwritten_by_null": 0}}]
    _approve(ref, result, **approval)
    if code is None:
        authorities = ref.authorize()
        assert sorted(authorities) == ["access"] and authorities["access"].versions == (2,)
        return
    with pytest.raises(ma.AdmissionRefused) as refused:
        ref.authorize()
    assert refused.value.code == code, str(refused.value)


def test_the_excepted_row_changed_live_after_the_rehearsal_refuses(ref):
    _conflict_on_external_2(ref)
    result = ref.rehearse()
    _approve(ref, result)
    ref.live("governance", "UPDATE clients SET description = 'changed live' WHERE client_id = 'external_2'")
    with pytest.raises(ma.AdmissionRefused) as refused:
        ref.authorize()
    assert refused.value.code == ma.REFERENCE_LIVE_DIFFERENT and "external_2" in refused.value.detail


# --------------------------------------------------------------------------
# release-preview / release-rehearse: the candidate's commands before SWITCH
# --------------------------------------------------------------------------

_BINDINGS = ("a-e9", "a-prod", "127.0.0.2")
_UNDECLARED_014 = "SELECT 1;\n"
_LOSSY_014 = '''
from os_organism.persistence.store_compare import DeclaredChange

DECLARATIONS = {14: DeclaredChange(frozenset({"runtime_instances"}), lambda before, after: [],
                                   "probe", intentional_loss=True)}
'''


def _command(argv: list[str], specs: dict, capsys) -> tuple[int, list[str], dict, str]:
    code = main(argv, db_registry=specs)
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    return code, lines[:-1], json.loads(lines[-1]), captured.out + captured.err


def _tree_specs(r: _RefRelease, package: str = _MK[0]) -> dict[str, DbSpec]:
    """The two reference roles with their migrations in the candidate tree
    (r1, its code under ``package``), as the executing release's own DbSpecs
    have them."""
    return {
        "governance": dataclasses.replace(r.specs["governance"],
                                          migrations_dir=r.executing.joinpath(package, *_MK[1:], "migrations")),
        "registry": dataclasses.replace(r.specs["registry"],
                                        migrations_dir=r.executing.joinpath(package, *_EC[1:], "migrations")),
    }


def _as_layout(tree: Path, package: str, *, stated: Optional[str] = None) -> None:
    """Give ``tree`` (a copy of this checkout's sources, under ``_MK[0]``) the
    layout ``package``: its code directory moved there, and a ``release.json``
    stating ``stated`` (default ``package``) -- v1 for the v1 layout, else v2
    with the file listing that confirms the stated package."""
    stated = stated or package
    if package != _MK[0]:
        (tree / _MK[0]).rename(tree / package)
    if stated == V1_LAYOUT.package:
        doc = manifest_doc()
    else:
        doc = manifest_doc(schema_version=2, package=stated)
        (tree / "release.files.sha256").write_text(f"{'0' * 64}  {stated}/__init__.py\n", encoding="utf-8")
    (tree / "release.json").write_text(json.dumps(doc), encoding="utf-8")


def _candidate_registry_migration(r: _RefRelease, declarations: Optional[str], *, baseline: bool) -> None:
    """A registry migration 014 only the candidate tree has; optionally its
    owner declaration and the candidate baseline at v14."""
    migrations = r.executing.joinpath(*_EC, "migrations")
    (migrations / "014_probe.sql").write_text(_UNDECLARED_014, encoding="utf-8")
    if declarations is not None:
        (migrations / DECLARATIONS_FILE).write_text(declarations, encoding="utf-8")
    if baseline:
        _edit_json(r.executing, _REG_BASELINE, lambda d: d.update(schema_version=14))


def _preview_blocks(r: _RefRelease) -> None:
    _edit_json(r.executing, _GOV_BASELINE, lambda d: _clients(d).append(
        {**_client(d, "external_1"), "client_id": _E9, "display_name": "Probe", "description": None}))
    _candidate_registry_migration(r, None, baseline=False)  # undeclared, and the artifact is still v13


def _preview_warnings(r: _RefRelease) -> None:
    r.introduce_client()
    _write_machine(r.instance, "client_topology.local.json", {"version": 1, "clients": [_I2_ENTRY]})
    _edit_json(r.executing, _REG_BASELINE, _introduce_profile)  # no placement file at all
    _conflict_on_external_2(r)
    _candidate_registry_migration(r, _LOSSY_014, baseline=True)
    _reclassify(r.executing)  # governance has no expected migration: a WARN, not a BLOCK


def _without_external_3(r: _RefRelease) -> None:
    """The outgoing tree's governance artifact without external_3: the
    candidate introduces it (the executing tree's manifest gives it no role)."""
    def drop(data: dict) -> None:
        _clients(data).remove(_client(data, "external_3"))
    _edit_json(r.outgoing, _GOV_BASELINE, drop)


def _with_production_external_3(r: _RefRelease) -> None:
    """Live Governance already holds external_3 exactly as the candidate artifact."""
    row = _client(json.loads(r.executing.joinpath(*_GOV_BASELINE).read_text("utf-8")), "external_3")
    columns = list(row)
    with closing(sqlite3.connect(r.specs["governance"].db_path)) as conn:
        conn.execute(
            f"INSERT INTO clients ({', '.join(columns)}, grants, created_at, updated_at, updated_by) "
            f"VALUES ({', '.join('?' * len(columns))}, '{{}}', 't', 't', 'test')",
            [row[c] for c in columns])
        conn.commit()


# (case, candidate setup, expected (class, role, code) lines -- every BLOCK
# line listed --, exit code)
_PREVIEWS = [
    ("blocks", _preview_blocks, [
        ("WARN", "governance", "AUTHZ_ROLE_MISSING"),
        ("BLOCK", "registry", "REFERENCE_SOURCE_INVALID"),
        ("BLOCK", "registry", "MIGRATION_UNDECLARED"),
    ], 1),
    ("warnings", _preview_warnings, [
        ("WARN", "governance", "TOPOLOGY_ENTRY_MISSING"),
        ("WARN", "registry", "PLACEMENT_INPUT_MISSING"),
        ("WARN", "governance", "POSSIBLE_CONFLICT"),
        ("WARN", "registry", "INTENTIONAL_LOSS"),
        ("WARN", "governance", "COLUMN_RECLASSIFIED: description (reclassified: "),
        ("INFO", "registry", "DEVICE"),
    ], 0),
]


@pytest.mark.parametrize(("setup", "expected", "exit_code"), [c[1:] for c in _PREVIEWS],
                         ids=[c[0] for c in _PREVIEWS])
def test_release_preview_classes_and_opens_no_store(ref, capsys, setup, expected, exit_code):
    setup(ref)
    state = ref.specs["governance"].db_path.parent.parent
    before = _tree(state)
    code, lines, result, text = _command(
        ["release-preview", "--outgoing-root", str(ref.outgoing), "--instance-dir", str(ref.instance)],
        _tree_specs(ref), capsys)
    assert code == exit_code, text
    for cls, role, item in expected:
        assert any(line.startswith(f"release-preview | {cls} | {role} | {item}") for line in lines), (item, lines)
    if exit_code == 0:
        assert not any(" | BLOCK | " in line for line in lines), lines
    assert result["changes_expected"] is True
    assert result["counts"]["BLOCK"] == sum(cls == "BLOCK" for cls, _, _ in expected), lines
    assert _tree(state) == before  # no store opened, nothing written
    assert not any(value in text for value in _BINDINGS)


def test_an_introduced_client_already_in_production_needs_no_role(ref):
    """external_3 is introduced, has no manifest role and is live exactly as
    the candidate: NOOP, no refusal."""
    _without_external_3(ref)
    _with_production_external_3(ref)
    result = ref.rehearse()
    record = result.records["governance"]
    assert record["reasons"] == [] and record["verdict"] != "BLOCK", record
    assert [(e["id"], e["verdict"]) for e in record["reference"]["ids"]] == [("external_3", "NOOP")]
    assert record["reference"]["added"] == []
    assert result.verdict != "BLOCK"
    assert ref.authorize() == {}  # authorization reads the same diff: nothing to authorize


def test_an_introduced_client_production_lacks_is_refused_without_its_role(ref):
    """The same release while production lacks external_3: the ADD needs a
    manifest role, refused before any input is read or anything written."""
    _without_external_3(ref)
    live = ref.specs["governance"].db_path
    before = live.read_bytes()
    result = ref.rehearse()
    record = result.records["governance"]
    assert (record["verdict"], record["reasons"]) == ("BLOCK", [mr.AUTHZ_ROLE_MISSING]), record
    assert [(e["id"], e["verdict"]) for e in record["reference"]["ids"]] == [("external_3", "ADD")]
    assert record["reference"]["added"] == []
    assert result.verdict == "BLOCK"
    assert live.read_bytes() == before


_OTHER_LAYOUT = "os_organism"


@pytest.mark.parametrize(("candidate", "outgoing"), [
    (None, None),
    (_OTHER_LAYOUT, V1_LAYOUT.package),
    (V1_LAYOUT.package, _OTHER_LAYOUT),
], ids=["same-layout", "candidate-v2-outgoing-v1", "candidate-v1-outgoing-v2"])
def test_release_preview_of_identical_trees_expects_nothing(ref, capsys, candidate, outgoing):
    """Equal sources expect nothing, also when the two releases have different
    layouts: each tree's paths come from its own manifest, never the
    candidate's package (BL-205 WO-2-E; before, every migration of the
    outgoing tree read as v0, undeclared)."""
    if candidate is not None:
        _as_layout(ref.executing, candidate)
        _as_layout(ref.outgoing, outgoing)
    code, lines, result, text = _command(
        ["release-preview", "--outgoing-root", str(ref.outgoing), "--instance-dir", str(ref.instance)],
        _tree_specs(ref, candidate or _MK[0]), capsys)
    assert code == 0 and result["changes_expected"] is False, text
    assert result["counts"] == {"BLOCK": 0, "WARN": 0, "INFO": 2}  # one "expected migrations: none" per role
    assert result["expected_migrations"] == {"governance": [], "registry": []}


def test_release_preview_refuses_an_outgoing_tree_without_its_stated_package(ref, capsys):
    """A manifest stating a package its tree does not carry is a structural
    refusal naming both, before any role is read -- never an outgoing v0."""
    # The tree's code is under `_MK[0]` (os_organism); the manifest states the v1 layout.
    _as_layout(ref.outgoing, _MK[0], stated=V1_LAYOUT.package)
    code, lines, result, text = _command(
        ["release-preview", "--outgoing-root", str(ref.outgoing), "--instance-dir", str(ref.instance)],
        _tree_specs(ref), capsys)
    assert (code, result["refused"]) == (cli_mod.RELEASE_REFUSED, "OUTGOING_LAYOUT_MISMATCH"), text
    assert repr(V1_LAYOUT.package) in result["detail"] and lines == []


def test_release_preview_names_a_role_the_outgoing_package_lacks_as_introduced(ref, capsys):
    """Under a present outgoing package, an absent role directory is a role
    this release introduces: outgoing v0, said so -- the legitimate case the
    layout refusal above must not swallow."""
    shutil.rmtree(ref.outgoing.joinpath(*_EC, "migrations"))
    code, lines, result, text = _command(
        ["release-preview", "--outgoing-root", str(ref.outgoing), "--instance-dir", str(ref.instance)],
        _tree_specs(ref), capsys)
    assert any(line.startswith("release-preview | INFO | registry | role introduced by this release")
               for line in lines), lines
    assert not any(" | governance | role introduced" in line for line in lines), lines
    assert result["expected_migrations"]["registry"][0] == 1 and result["expected_migrations"]["governance"] == []


def _rehearse_command(r: _RefRelease, tmp_path: Path, capsys) -> tuple[int, list[str], dict, str]:
    r.release.write()
    receipt = r.prod / ma.RECEIPT_DIR / f"{_ATTEMPT}.json"
    scratch = tmp_path / "command-scratch"
    result = _command(
        ["release-rehearse", "--receipt", str(receipt), "--outgoing-root", str(r.outgoing),
         "--scratch-dir", str(scratch), "--instance-dir", str(r.instance)], r.specs, capsys)
    assert not scratch.exists() or not any(p.is_file() for p in scratch.rglob("*")), "scratch left behind"
    return result


def test_release_rehearse_of_an_unchanged_release_is_no_change(ref, tmp_path, capsys):
    ref.snapshot()
    code, lines, result, _ = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["verdict"], result["rehearsals"], result["approvals"]) == (0, "NO-CHANGE", [], [])
    assert [line.split(" | ")[1] for line in lines] == ["NO-CHANGE"]


def test_release_rehearse_with_a_migration_and_adds_returns_admissible_records(production, tmp_path, capsys):
    ref = _ref_release(production, tmp_path, registry_pending=True)
    ref.introduce_client()
    ref.introduce_profile(_E9)
    ref.snapshot()
    code, lines, result, text = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["verdict"]) == (0, "PASS"), text
    assert "release-rehearse | registry | PASS | state=MUTATED | reasons=-" in lines
    assert "release-rehearse | governance | PASS | state=MUTATED | reasons=-" in lines
    assert f"release-rehearse | governance | ADD: governance {_E9} (introduced)" in lines
    assert f"release-rehearse | registry | ADD: registry {_NEW_PROFILE} (introduced)" in lines
    assert not any(value in text for value in _BINDINGS)
    ref.release.receipt["rehearsals"] = result["rehearsals"]
    authorities = ref.authorize()
    assert {role: (a.versions, a.added_ids) for role, a in authorities.items()} == {
        "governance": ((), (_E9,)), "registry": ((13,), (_NEW_PROFILE,))}


def test_release_rehearse_block_gives_the_code_and_the_block_exit(ref, tmp_path, capsys):
    ref.introduce_profile("internal_2")
    ref.placement({})
    ref.snapshot()
    code, lines, result, _ = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["verdict"]) == (1, "BLOCK")
    assert any(line.startswith("release-rehearse | registry | BLOCK |") and "PLACEMENT_INPUT_MISSING" in line
               for line in lines), lines


def test_a_comparison_block_shows_values_by_role_and_withholds_bindings(ref, tmp_path, capsys):
    """Undeclared migrations change data in three roles, so each comparison
    blocks. Governance renames a client (seedable-public) and rewrites its
    binding (seedable-local): the name is shown, the binding withheld. The
    Registry moves a profile's port (a placement key): shown. Access changes
    a row: its key and both values are shown. The records are unchanged by
    this output: value-free and still matching their digests."""
    # Registry: one placed profile, and an undeclared migration moving its port.
    profile = _profiles(json.loads(_REAL_ROOT.joinpath(*_REG_BASELINE).read_text(encoding="utf-8")))[0]
    placed = {**profile, **_placement([profile])[profile["runtime_profile_id"]],
              "last_updated": "t", "registered_at": "t"}
    with closing(sqlite3.connect(ref.specs["registry"].db_path)) as conn:
        columns = [r[1] for r in conn.execute("PRAGMA table_info(runtime_instances)") if r[1] in placed]
        conn.execute(f"INSERT INTO runtime_instances ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                     [placed[c] if not isinstance(placed[c], (dict, list)) else json.dumps(placed[c]) for c in columns])
        conn.commit()
    reg_migrations = tmp_path / "reg-migrations-probe"
    shutil.copytree(_REAL_ROOT.joinpath(*_EC, "migrations"), reg_migrations)
    reg_newest = max(int(p.name[:3]) for p in reg_migrations.glob("[0-9][0-9][0-9]_*.sql"))
    (reg_migrations / f"{reg_newest + 1:03d}_probe.sql").write_text(
        "UPDATE runtime_instances SET port = port + 1;\n", encoding="utf-8")
    ref.specs["registry"] = dataclasses.replace(
        ref.specs["registry"], migrations_dir=reg_migrations,
        manifest_path=_REAL_ROOT.joinpath(*_EC, "classification_manifest.yaml"))
    # Access: a store whose undeclared 002 rewrites one label.
    access = _store(ref.specs["governance"].db_path.parent.parent, tmp_path, "access", "EC", pending=False)
    (access.migrations_dir / "002_relabel.sql").write_text(
        "UPDATE items SET label = 'A2' WHERE item_id = 'a';", encoding="utf-8")
    ref.specs["access"] = access
    migrations = tmp_path / "gov-migrations"
    shutil.copytree(_REAL_ROOT.joinpath(*_MK, "migrations"), migrations)
    newest = max(int(p.name[:3]) for p in migrations.glob("[0-9][0-9][0-9]_*.sql"))
    (migrations / f"{newest + 1:03d}_probe.sql").write_text(
        "UPDATE clients SET display_name = 'Claude Renamed' WHERE client_id = 'external_1';\n"
        "UPDATE client_bindings SET binding_value = 'a-changed' WHERE client_id = 'external_1';\n",
        encoding="utf-8")
    ref.specs["governance"] = dataclasses.replace(
        ref.specs["governance"], migrations_dir=migrations,
        manifest_path=_REAL_ROOT.joinpath(*_MK, "classification_manifest.yaml"))
    with closing(sqlite3.connect(ref.specs["governance"].db_path)) as conn:
        bound = [row[0] for row in conn.execute(
            "SELECT binding_value FROM client_bindings WHERE client_id = 'external_1'")]
        [(named,)] = conn.execute("SELECT display_name FROM clients WHERE client_id = 'external_1'").fetchall()
    assert bound, "the fixture client holds a binding"
    ref.snapshot()
    code, lines, result, text = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["verdict"]) == (1, "BLOCK"), text
    # Each FINDING line is followed by its EXAMPLE lines; collect them per
    # (role, table), with the finding's column.
    examples: dict[tuple[str, str], list[tuple[Optional[str], dict]]] = {}
    where = None
    for line in lines:
        parts = line.split(" | ")
        if len(parts) > 5 and parts[2] == "FINDING":
            table, _, column = parts[5].partition(".")
            where = (parts[1], table, column or None)
        elif len(parts) > 3 and parts[2] == "EXAMPLE" and where:
            examples.setdefault(where[:2], []).append((where[2], json.loads(line.split(" | EXAMPLE | ", 1)[1])))
        else:
            where = None
    assert set(examples) >= {("governance", "clients"), ("governance", "client_bindings"),
                             ("registry", "runtime_instances"), ("access", "items")}, lines

    def values(found: list, column: str) -> list:
        """Every value `column` takes in the examples of one table, whatever
        their shape (keyed row, multiset row, or a before/after change)."""
        out = [part[column] for _, e in found for part in (e.get("key"), e.get("row"))
               if isinstance(part, dict) and column in part]
        return out + [e[side] for col, e in found if col == column for side in ("before", "after") if side in e]

    def text_value(value: str) -> dict:
        return {"type": "text", "value": value}

    # Governance: the renamed client is visible by its ID, the rewritten binding is not.
    clients = examples[("governance", "clients")]
    assert text_value("Claude Renamed") in values(clients, "display_name"), clients
    assert named is None or text_value(named) in values(clients, "display_name")
    assert text_value("external_1") in values(clients, "client_id")
    bindings = values(examples[("governance", "client_bindings")], "binding_value")
    assert bindings and set(map(str, bindings)) == {"<withheld>"}, examples[("governance", "client_bindings")]
    for value in [*bound, "a-changed", *_BINDINGS]:
        assert value not in text, value
    # Registry: the moved port, a placement value, is shown with its profile ID.
    instances = examples[("registry", "runtime_instances")]
    port = placed["port"]
    assert {"type": "integer", "value": port + 1} in values(instances, "port"), instances
    assert {"type": "integer", "value": port} in values(instances, "port")
    assert text_value(profile["runtime_profile_id"]) in values(instances, "runtime_profile_id")
    # Access: the row's key and both values are shown.
    items = examples[("access", "items")]
    assert text_value("a") in values(items, "item_id"), items
    assert text_value("A") in values(items, "label") and text_value("A2") in values(items, "label"), items
    for role in ("governance", "registry", "access"):
        [record] = [r["record"] for r in result["rehearsals"] if r["db"] == role]
        assert record["verdict"] == "BLOCK" and record["record_digest"] == record_digest(record)
        assert all("examples" not in f for c in record["comparisons"] for f in c.get("findings", []))
    assert not any(v in json.dumps(result["rehearsals"]) for v in ("Claude Renamed", "A2"))


def test_release_rehearse_conflict_yields_the_approval_text_and_entry(ref, tmp_path, capsys):
    _conflict_on_external_2(ref)
    ref.snapshot()
    code, lines, result, text = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["verdict"]) == (0, "APPROVAL_REQUIRED")
    [approval] = result["approvals"]
    assert approval["text"] == [
        "CONFLICT_EXCEPTION governance external_2",
        '  display_name: production="ChatGPT" candidate="ChatGPT Next"',
        "  production keeps its row as stored; the candidate's reference row is not written",
        "  owner proof: MK judge_client: COMPATIBLE",
    ]
    assert f"release-rehearse | APPROVAL 1 | {approval['text'][1]}" in lines
    assert not any(value in text for value in _BINDINGS)
    ref.release.receipt["rehearsals"] = result["rehearsals"]
    ref.release.receipt["approvals"] = [approval["entry"]]
    assert ref.authorize() == {}


_RECEIPT_EDITS = [
    ("as_returned", lambda receipt: None, []),
    ("record_value_changed",
     lambda receipt: receipt["rehearsals"][0]["record"].update(state="EDITED"),
     ["RECORD_DIGEST", "REHEARSALS_DIFFER"]),
    ("approval_changed",
     lambda receipt: receipt["approvals"][0].update(fields=["description"]),
     ["APPROVALS_DIFFER"]),
]


@pytest.mark.parametrize(("edit", "codes"), [c[1:] for c in _RECEIPT_EDITS], ids=[c[0] for c in _RECEIPT_EDITS])
def test_release_receipt_check_refuses_what_the_rehearsal_did_not_return(ref, tmp_path, capsys, edit, codes):
    """The flow re-serializes the rehearsal's records and approval entries
    into its receipt before the cut-over; admission would notice a changed
    value only after it. The check reads the receipt file against the
    rehearsal's own result line: equal passes, any changed value refuses."""
    _conflict_on_external_2(ref)
    ref.snapshot()
    _, _, result, _ = _rehearse_command(ref, tmp_path, capsys)
    assert result["verdict"] == "APPROVAL_REQUIRED"
    ref.release.receipt["rehearsals"] = json.loads(json.dumps(result["rehearsals"]))
    ref.release.receipt["approvals"] = [json.loads(json.dumps(a["entry"])) for a in result["approvals"]]
    edit(ref.release.receipt)
    ref.release.write()
    returned = tmp_path / "rehearsal-result.json"
    returned.write_text(json.dumps(result), encoding="utf-8")
    code, lines, outcome, _ = _command(
        ["release-receipt-check", "--receipt", str(ref.prod / ma.RECEIPT_DIR / f"{_ATTEMPT}.json"),
         "--rehearsal-result", str(returned)], ref.specs, capsys)
    assert (code, outcome["ok"]) == ((1, False) if codes else (0, True)), lines
    assert [m.split(":")[0] for m in outcome["mismatches"]] == codes
    assert all(line.startswith("release-receipt-check | MISMATCH | ") for line in lines) == bool(codes)


def test_release_rehearse_refuses_a_receipt_of_another_release(ref, tmp_path, capsys):
    ref.snapshot()
    ref.release.receipt["tag"] = "v0.0.0-other"
    code, lines, result, _ = _rehearse_command(ref, tmp_path, capsys)
    assert (code, result["refused"]) == (3, "RECEIPT_OF_ANOTHER_RELEASE")
