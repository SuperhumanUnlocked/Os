"""Regression: a snapshot-copy rehearsal never yields an unearned or unbound PASS.

Failure mechanisms guarded: the rehearsal runs on bytes other than the named
snapshot, on a damaged or foreign store, or in productive scratch; it reports
PASS over a failed or undeclared migration; it touches the source snapshot;
or its record digest does not move with the migration bytes it vouches for --
each lets a later productive migration rely on a record that proves nothing.

Release rehearsal (``rehearse_release``): a reference ADD that is not proven
additive and replayable, an introduced or changed ID that differs from
production, a missing productive input, a Registry client check that does
not see the same release's Governance ADDs, a record that carries a binding
or placement value, or an input digest that ignores a changed entry -- each
lets a release write wrong or unproven reference rows into production.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from dataclasses import field as dc_field
from pathlib import Path
from typing import Optional

import pytest

from os_organism.EC.registry.store import RegistryStore
from os_organism.EC.registry.tooling import RegistryTooling
from os_organism.MK.governance.identity import BindingKind, BindingSpec, ClientKind
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import provision_test_governance_db
from os_organism.MK.governance.tooling import GovernanceTooling
from os_organism.persistence import migration_rehearsal as mr
from os_organism.persistence.db_registry import DbSpec
from os_organism.persistence.identity import stamp_identity
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.state_root import PRODUCTIVE_MARKER_NAME
from os_organism.persistence.store_compare import BLOCK, PASS
from os_organism.persistence.tests.test_lane_reference import (
    _EC,
    _MK,
    _REAL_ROOT,
    _placement,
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
    _tree,
    _write_machine,
)

_INIT = "CREATE TABLE items (item_id TEXT PRIMARY KEY NOT NULL, label TEXT NOT NULL, weight INTEGER);"
_ADD = "ALTER TABLE items ADD COLUMN extra TEXT NOT NULL DEFAULT 'x';"
_FAIL = "INSERT INTO no_such_table VALUES (1);"
_DECLARATIONS = '''
from os_organism.persistence.store_compare import DeclaredChange

_KEPT = "SELECT item_id, label, weight FROM items ORDER BY item_id"


def _extra_added(before, after):
    violations = []
    if before.execute(_KEPT).fetchall() != after.execute(_KEPT).fetchall():
        violations.append("existing items changed")
    if {r[0] for r in after.execute("SELECT extra FROM items")} != {"x"}:
        violations.append("extra is not 'x' everywhere")
    return violations


DECLARATIONS = {2: DeclaredChange(frozenset({"items"}), _extra_added, "add items.extra")}
'''
_MARKER = '{"kind": "gepetto.productive-state-root", "schema_version": 1}'

ADDITIVE = {"002_add_extra.sql": _ADD, mr.DECLARATIONS_FILE: _DECLARATIONS}


def _spec(migrations: Path) -> DbSpec:
    # A role without a reference artifact: rehearse_store refuses the other two.
    return DbSpec(name="access", db_path=migrations / "unused.db", migrations_dir=migrations,
                  seeds_dir=None, db_role="access", schema_owner="EC")


def _snapshot(tmp_path: Path, *, role: str = "access", owner: str = "EC",
              under_marker: bool = False) -> tuple[Path, Path]:
    """A v1 store snapshot (VACUUM INTO) plus its migrations directory."""
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_init.sql").write_text(_INIT, encoding="utf-8")
    live = tmp_path / "live" / "registry.db"
    MigrationRunner(live, migrations).migrate_up()
    with closing(sqlite3.connect(live)) as conn:
        conn.executemany("INSERT INTO items VALUES (?, ?, ?)", [("a", "A", 1), ("b", "B", None)])
        conn.commit()
    stamp_identity(live, db_role=role, schema_owner=owner)
    holder = tmp_path / ("state" if under_marker else "snapshots")
    holder.mkdir()
    if under_marker:
        (holder / PRODUCTIVE_MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    snapshot = holder / "registry.20261116T000000Z.v1.manual.snapshot.db"
    with closing(sqlite3.connect(live)) as conn:
        conn.execute("VACUUM INTO ?", (str(snapshot),))
    return snapshot, migrations


def _add(migrations: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (migrations / name).write_text(text, encoding="utf-8")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rehearse(snapshot: Path, migrations: Path, scratch: Path) -> dict:
    record = mr.rehearse_store(_spec(migrations), snapshot, _sha(snapshot), scratch)
    assert json.loads(json.dumps(record)) == record
    assert record["record_digest"] == mr.record_digest(record)
    assert not (scratch / "rehearsal-access").exists()  # scratch cleaned up
    assert (record["record_version"], record["reference"]) == (mr.RECORD_VERSION, None)
    return record


@pytest.mark.parametrize("files, under_marker, applied", [
    (ADDITIVE, False, [2]),
    ({}, False, []),
    (ADDITIVE, True, [2]),
], ids=["declared_additive_assertion_holds", "no_pending_migration",
        "snapshot_under_productive_marker_read_as_bytes"])
def test_rehearsal_passes_and_leaves_the_source_untouched(tmp_path, files, under_marker, applied):
    snapshot, migrations = _snapshot(tmp_path, under_marker=under_marker)
    _add(migrations, files)
    before = (_sha(snapshot), snapshot.stat().st_mtime_ns)
    record = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert record["verdict"] == PASS, record
    assert [m["version"] for m in record["migrations"] if m["status"] == "applied"] == applied
    assert record["to_version"] == (applied[-1] if applied else 1)
    assert record["source"]["sha256"] == before[0]
    assert (_sha(snapshot), snapshot.stat().st_mtime_ns) == before
    assert sorted(p.name for p in snapshot.parent.iterdir() if p.name.endswith((".db-wal", ".db-shm"))) == []


@pytest.mark.parametrize("files, reason, statuses", [
    ({**ADDITIVE, "003_broken.sql": _FAIL}, mr.MIGRATION_FAILED, ["applied", "failed"]),
    ({"002_add_extra.sql": _ADD}, mr.COMPARISON_BLOCK, ["applied"]),
], ids=["migration_fails_midway", "undeclared_change"])
def test_failed_or_undeclared_migration_blocks(tmp_path, files, reason, statuses):
    snapshot, migrations = _snapshot(tmp_path)
    _add(migrations, files)
    record = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert record["verdict"] == BLOCK
    assert reason in record["reasons"]
    assert [m["status"] for m in record["migrations"]] == statuses
    assert record["to_version"] == 2


@pytest.mark.parametrize("case, code", [
    ("hash_mismatch", mr.SOURCE_HASH_MISMATCH),
    ("corrupt_snapshot", mr.COPY_DAMAGED),
    ("foreign_role", mr.COPY_IDENTITY),
    ("scratch_under_marker", mr.SCRATCH_PRODUCTIVE),
])
def test_refuses_before_any_migration(tmp_path, case, code):
    role, owner = ("governance", "MK") if case == "foreign_role" else ("access", "EC")
    snapshot, migrations = _snapshot(tmp_path, role=role, owner=owner)
    _add(migrations, ADDITIVE)
    scratch = tmp_path / "scratch"
    if case == "corrupt_snapshot":
        snapshot.write_bytes(b"not a database " * 300)
    if case == "scratch_under_marker":
        scratch.mkdir()
        (scratch / PRODUCTIVE_MARKER_NAME).write_text(_MARKER, encoding="utf-8")
    expected = "0" * 64 if case == "hash_mismatch" else _sha(snapshot)
    with pytest.raises(mr.RehearsalRefused) as refused:
        mr.rehearse_store(_spec(migrations), snapshot, expected, scratch)
    assert refused.value.code == code
    assert not (scratch / "rehearsal-access").exists()


def test_record_digest_binds_the_migration_bytes(tmp_path):
    snapshot, migrations = _snapshot(tmp_path)
    _add(migrations, ADDITIVE)
    first = _rehearse(snapshot, migrations, tmp_path / "scratch")
    again = _rehearse(snapshot, migrations, tmp_path / "scratch")
    _add(migrations, {"002_add_extra.sql": _ADD + "\n-- reworded\n"})
    changed = _rehearse(snapshot, migrations, tmp_path / "scratch")
    assert first["verdict"] == changed["verdict"] == PASS
    assert again["record_digest"] == first["record_digest"]
    assert changed["record_digest"] != first["record_digest"]


# ---------------------------------------------------------------------------
# Release rehearsal
# ---------------------------------------------------------------------------

# Registry 013 drops runtime_instances.capabilities; on an empty table nothing
# is lost, so with this owner declaration the step is PASS. DROP COLUMN
# renumbers the columns after it, which moves the key-column ids of the five
# named indexes, so they are declared with the table.
_REGISTRY_013 = '''
from os_organism.persistence.store_compare import DeclaredChange

_COUNT = "SELECT COUNT(*) FROM runtime_instances"
_OBJECTS = frozenset({"runtime_instances", "idx_ri_model_id", "idx_ri_device", "idx_ri_runtime",
                      "idx_ri_client_id", "idx_ri_worker_capable"})


def _rows_kept(before, after):
    same = before.execute(_COUNT).fetchone() == after.execute(_COUNT).fetchone()
    return [] if same else ["row count changed"]


DECLARATIONS = {13: DeclaredChange(_OBJECTS, _rows_kept, "drop capabilities")}
'''


def _gov_factory(path: Path) -> GovernanceTooling:
    return GovernanceTooling(path)


@contextmanager
def _reg_factory(registry: Path, governance: Path):
    store = RegistryStore(registry)
    try:
        yield RegistryTooling(store, mk_store=MKStore(governance))
    finally:
        store.close()


def _vacuum(live: Path, snapshot: Path) -> tuple[Path, str]:
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(live)) as conn:
        conn.execute("VACUUM INTO ?", (str(snapshot),))
    return snapshot, _sha(snapshot)


@dataclass
class _Release:
    root: Path
    outgoing: Path
    candidate: Path
    instance: Path
    specs: dict[str, DbSpec]
    snapshots: dict[str, tuple[Path, str]] = dc_field(default_factory=dict)

    def topology(self, clients: list[dict]) -> None:
        _write_machine(self.instance, "client_topology.local.json",
                       {"version": 1, "clients": clients})

    def placement(self, profiles: dict) -> None:
        _write_machine(self.instance, "registry_placement.local.json",
                       {"version": 1, "profiles": profiles})

    def run(self, scratch: str = "scratch") -> mr.ReleaseRehearsal:
        return mr.rehearse_release(
            self.snapshots, self.root / scratch, outgoing_root=self.outgoing,
            candidate_root=self.candidate, instance_dir=self.instance,
            governance_tooling=_gov_factory, registry_tooling=_reg_factory, specs=self.specs)


def _release(tmp_path: Path, *, registry_pending: bool = False,
             production_e9: Optional[str] = None) -> _Release:
    """Production: Governance (internal_0, external_1, internal_2) at v7,
    Registry empty at v13 (v12 with ``registry_pending``), Access at its
    version. Trees: two copies of the tracked sources."""
    root = tmp_path
    gov_dir = root / "prod" / "governance"
    gov_dir.mkdir(parents=True)
    gov = provision_test_governance_db(gov_dir, clients=["external_1", "internal_2"])
    if production_e9 is not None:
        GovernanceTooling(gov).create_client(
            _E9, ClientKind.EXTERNAL, [BindingSpec(BindingKind.PROCESS_ANCHOR, "a-prod")],
            display_name=production_e9, actor="test")
    stamp_identity(gov, db_role="governance", schema_owner="MK")
    reg_migrations = root / "reg-migrations"
    shutil.copytree(_REAL_ROOT.joinpath(*_EC, "migrations"), reg_migrations)
    (reg_migrations / mr.DECLARATIONS_FILE).write_text(_REGISTRY_013, encoding="utf-8")
    reg = root / "prod" / "registry" / "registry.db"
    reg.parent.mkdir(parents=True)
    MigrationRunner(reg, reg_migrations).migrate_up(target=12 if registry_pending else None)
    stamp_identity(reg, db_role="registry", schema_owner="EC")
    access_migrations = _REAL_ROOT / "os_organism" / "EC" / "file_service" / "migrations"
    access = root / "prod" / "access" / "access.db"
    access.parent.mkdir(parents=True)
    MigrationRunner(access, access_migrations).migrate_up()
    stamp_identity(access, db_role="access", schema_owner="EC")
    specs = {
        "governance": DbSpec(name="governance", db_path=gov, seeds_dir=None, db_role="governance",
                             migrations_dir=_REAL_ROOT.joinpath(*_MK, "migrations"),
                             schema_owner="MK"),
        "registry": DbSpec(name="registry", db_path=reg, migrations_dir=reg_migrations,
                           seeds_dir=None, db_role="registry", schema_owner="EC"),
        "access": DbSpec(name="access", db_path=access, migrations_dir=access_migrations,
                         seeds_dir=None, db_role="access", schema_owner="EC"),
    }
    release = _Release(root, _tree(root / "outgoing"), _tree(root / "candidate"),
                       root / "instance", specs)
    for role, spec in specs.items():
        release.snapshots[role] = _vacuum(spec.db_path, root / "snapshots" / f"{role}.snapshot.db")
    release.topology([_I2_ENTRY, _E9_ENTRY])
    return release


def _introduce_client(release: _Release) -> None:
    def introduce(data: dict) -> None:
        _clients(data).append({**_client(data, "external_1"), "client_id": _E9,
                               "display_name": "Probe", "description": None})
    _edit_json(release.candidate, _GOV_BASELINE, introduce)
    _declare_role(release.candidate, _ALL_FALSE_ROLE)


def _introduce_profile_for(release: _Release, client_id: str) -> dict:
    def introduce(data: dict) -> None:
        _introduce_profile(data)
        _profiles(data)[-1]["client_id"] = client_id
    _edit_json(release.candidate, _REG_BASELINE, introduce)
    row = _profiles(json.loads(release.candidate.joinpath(*_REG_BASELINE).read_text("utf-8")))[-1]
    place = _placement([row])
    release.placement(place)
    return place[_NEW_PROFILE]


# (case, registry migration pending, Governance ADD, Registry profile's client,
#  expected states)
_PASSING = [
    ("migration_and_adds", True, True, "internal_2", {"governance": mr.MUTATED,
                                                      "registry": mr.MUTATED}),
    ("reference_only_dependency", False, False, "internal_2",
     {"governance": mr.DEPENDENCY, "registry": mr.MUTATED}),
    ("client_added_same_release", False, True, _E9,
     {"governance": mr.MUTATED, "registry": mr.MUTATED}),
]


@pytest.mark.parametrize(("pending", "gov_add", "client", "states"), [c[1:] for c in _PASSING],
                         ids=[c[0] for c in _PASSING])
def test_release_rehearsal_passes_and_replays_noop(tmp_path, pending, gov_add, client, states):
    release = _release(tmp_path, registry_pending=pending)
    if gov_add:
        _introduce_client(release)
    place = _introduce_profile_for(release, client)

    result = release.run()

    records = result.records
    assert result.verdict == PASS, {r: (v["verdict"], v["reasons"]) for r, v in records.items()}
    assert {role: records[role]["state"] for role in states} == states
    assert (records["access"]["state"], records["access"]["reference"]) == (mr.OBSERVED, None)
    gov, reg = records["governance"]["reference"], records["registry"]["reference"]
    assert gov["added"] == ([_E9] if gov_add else []) and reg["added"] == [_NEW_PROFILE]
    assert gov["replay"] == [{"id": i, "verdict": "NOOP"} for i in gov["added"]]
    assert reg["replay"] == [{"id": _NEW_PROFILE, "verdict": "NOOP"}]
    assert reg["governance_record_digest"] == records["governance"]["record_digest"]
    assert [(d["profile_id"], d["client_id"]) for d in reg["dependencies"]] == [(_NEW_PROFILE, client)]
    assert reg["dependencies"][0]["client_digest"] is not None
    assert [m["status"] for m in records["registry"]["migrations"]] == (["applied"] if pending else [])
    for record in records.values():
        assert record["record_version"] == 2 and record["record_digest"] == mr.record_digest(record)
    assert [v.id for v in result.verdicts["registry"]] == [_NEW_PROFILE]
    # Value-free: no binding, workspace or placement value of the fixtures.
    text = json.dumps(records)
    for value in ("a-e9", "127.0.0.2", "D:/ws/probe", place["endpoint"], place["health_url"],
                  place["container_name"], place["start_script"], place["stop_script"]):
        assert value not in text, value
    assert not any((tmp_path / "scratch").iterdir())


def _changed_external_1(release: _Release) -> None:
    _edit_json(release.candidate, _GOV_BASELINE,
               lambda d: _client(d, "external_1").update(display_name="Claude Next"))


# (case, production external_9, candidate edit, role, reason)
_BLOCKING = [
    ("introduced_present_different", "Other", _introduce_client, "governance",
     "REFERENCE_INTRODUCED_DIFFERENT"),
    ("changed_different", None, _changed_external_1, "governance", "REFERENCE_CHANGED_DIFFERENT"),
    ("topology_entry_missing", None,
     lambda r: (_introduce_client(r), r.topology([_I2_ENTRY])), "governance",
     "TOPOLOGY_ENTRY_MISSING"),
    ("placement_missing", None,
     lambda r: (_introduce_profile_for(r, "internal_2"), r.placement({})), "registry",
     "PLACEMENT_INPUT_MISSING"),
]


@pytest.mark.parametrize(("production_e9", "edit", "role", "reason"), [c[1:] for c in _BLOCKING],
                         ids=[c[0] for c in _BLOCKING])
def test_release_rehearsal_blocks_with_the_code(tmp_path, production_e9, edit, role, reason):
    release = _release(tmp_path, production_e9=production_e9)
    edit(release)

    result = release.run()

    record = result.records[role]
    assert (result.verdict, record["verdict"]) == (BLOCK, BLOCK)
    assert reason in record["reasons"], record["reasons"]
    assert record["reference"]["added"] == []


def test_unchanged_artifacts_judge_nothing(tmp_path):
    result = _release(tmp_path).run()
    assert result.verdict == PASS
    for role in mr.REFERENCE_ROLES:
        block = result.records[role]["reference"]
        assert block["artifact"]["unchanged"] is True
        assert (block["ids"], block["added"], block["comparison"]) == ([], [], None)
        assert result.records[role]["state"] == mr.OBSERVED and result.verdicts[role] == ()


def test_input_digest_moves_with_a_placement_entry(tmp_path):
    release = _release(tmp_path)
    place = _introduce_profile_for(release, "internal_2")
    first = release.run("scratch-1").records["registry"]
    release.placement({_NEW_PROFILE: {**place, "port": place["port"] + 1,
                                      "endpoint": place["endpoint"].replace(
                                          str(place["port"]), str(place["port"] + 1))}})
    second = release.run("scratch-2").records["registry"]
    assert first["verdict"] == second["verdict"] == PASS
    assert first["reference"]["input_digest"] != second["reference"]["input_digest"]
    assert first["record_digest"] != second["record_digest"]
