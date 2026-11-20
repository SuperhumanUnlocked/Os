"""reference_intake names every reference change between two release trees and
judges each affected ID against a store copy without a false NOOP or ADD.

Failure mechanisms protected (Critical: false safety verdict, wrong data in a
productive store):
- an untyped comparison treats ``1``, ``1.0`` and ``true`` (or NULL and a
  missing row) as equal, so a differing production row is judged NOOP and a
  real conflict is silently accepted;
- a schema step that adds, drops or reclassifies a public column marks every
  ID as changed (every row then needs an exception) or compares a missing
  column as NULL;
- an introduced ID that already exists differently in production is judged
  ADD or NOOP instead of BLOCK, or an omitted ID becomes a refusal;
- an invalid artifact of either tree is diffed instead of refused;
- the one accepted shipped outgoing artifact (v1.5.0 governance, version
  label 6 at tree head 7) is refused, or its waiver reaches another file,
  another declared version, another tree head or the candidate side;
- an ADD silently reconciles disagreeing sources, writes beside its one ID,
  leaves a partial row behind, or accepts a missing, foreign or invalid
  productive input entry (a wrong client or an unstartable profile in
  production);
- an input digest misses a change of a used entry, so admission would accept
  an input that changed after the rehearsal.

Trees are temporary copies of the tracked sources (the lane_reference test
world's file set); stores are scratch SQLite files under ``tmp_path``.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

import pytest

from Gepetto.EC.registry.store import RegistryStore
from Gepetto.EC.registry.tooling import RegistryTooling
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling
from Gepetto.persistence import reference_intake as ri
from Gepetto.persistence import state_root
from Gepetto.persistence.lane_reference import compose_registry_row
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.state_root import PRODUCTIVE_MARKER_NAME
from Gepetto.persistence.tests.test_lane_reference import (
    _COPIES,
    _EC,
    _MK,
    _REAL_ROOT,
    _placement,
)

_PUBLIC, _LOCAL = "seedable-public", "seedable-local"
_GOV_BASELINE = (*_MK, "seeds", "governance_baseline.json")
_REG_BASELINE = (*_EC, "seeds", "registry_baseline.json")
_GOV_MANIFEST = (*_MK, "classification_manifest.yaml")
_AUTHZ = (*_MK, "authz_manifest.json")
_DESCRIPTION_LINE = "        - { column: description,           column_class: seedable-public }\n"


def _tree(root: Path) -> Path:
    for parts in _COPIES:
        target = root.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REAL_ROOT.joinpath(*parts), target)
    for owner in (_MK, _EC):
        shutil.copytree(_REAL_ROOT.joinpath(*owner, "migrations"), root.joinpath(*owner, "migrations"))
    return root


def _edit_json(root: Path, parts: tuple[str, ...], edit: Callable[[Any], Any]) -> None:
    path = root.joinpath(*parts)
    data = json.loads(path.read_text(encoding="utf-8"))
    edit(data)
    path.write_text(json.dumps(data), encoding="utf-8")


def _edit_manifest(root: Path, old: str, new: str) -> None:
    path = root.joinpath(*_GOV_MANIFEST)
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")


def _clients(data: dict) -> list[dict]:
    return data["tables"]["clients"]["rows"]


def _client(data: dict, client_id: str) -> dict:
    return next(r for r in _clients(data) if r["client_id"] == client_id)


def _profiles(data: dict) -> list[dict]:
    return data["tables"]["runtime_instances"]["rows"]


def _schema_step(root: Path) -> None:
    """A governance migration after the last one: the baseline must follow it."""
    migrations = root.joinpath(*_MK, "migrations")
    last = max(int(p.name[:3]) for p in migrations.glob("[0-9][0-9][0-9]_*.sql"))
    (migrations / f"{last + 1:03d}_reference_probe.sql").write_text("SELECT 1;\n", encoding="utf-8")
    _edit_json(root, _GOV_BASELINE, lambda d: d.update(schema_version=last + 1))


def _drop_description(data: dict) -> None:
    data["tables"]["clients"]["columns"].remove("description")
    for row in _clients(data):
        del row["description"]


def _add_column(root: Path) -> None:
    _schema_step(root)
    _edit_manifest(root, _DESCRIPTION_LINE,
                   _DESCRIPTION_LINE + "        - { column: tier, column_class: seedable-public }\n")

    def add(data: dict) -> None:
        data["tables"]["clients"]["columns"].append("tier")
        for row in _clients(data):
            row["tier"] = "t"
    _edit_json(root, _GOV_BASELINE, add)


def _drop_by_schema_step(root: Path) -> None:
    """The step drops ``description``; one other field really changes."""
    _schema_step(root)
    _edit_manifest(root, _DESCRIPTION_LINE, "")

    def edit(data: dict) -> None:
        _drop_description(data)
        _client(data, "external_1")["display_name"] = "Claude Next"
    _edit_json(root, _GOV_BASELINE, edit)


def _reclassify(root: Path) -> None:
    _edit_manifest(root, _DESCRIPTION_LINE, _DESCRIPTION_LINE.replace(_PUBLIC, _LOCAL))
    _edit_json(root, _GOV_BASELINE, _drop_description)


def _introduce_profile(data: dict) -> None:
    _profiles(data).append({**_profiles(data)[0], "runtime_profile_id": "probe-introduced"})


def _first_profile(data: dict) -> dict:
    return _profiles(data)[0]


# (case id, role, candidate edit, introduced, changed, omitted, column changes)
_DIFF_CASES: list[tuple[str, str, Callable[[Path], None], tuple, dict, tuple, tuple]] = [
    ("no_difference", "registry", lambda root: None, (), {}, (), ()),
    ("introduced", "registry",
     lambda root: _edit_json(root, _REG_BASELINE, _introduce_profile),
     ("probe-introduced",), {}, (), ()),
    ("changed", "governance",
     lambda root: _edit_json(root, _GOV_BASELINE,
                             lambda d: _client(d, "external_1").update(display_name="Claude Next")),
     (), {"external_1": ("display_name",)}, (), ()),
    ("omitted", "governance",
     lambda root: _edit_json(root, _GOV_BASELINE,
                             lambda d: _clients(d).remove(_client(d, "external_3"))),
     (), {}, ("external_3",), ()),
    ("int_vs_float", "registry",
     lambda root: _edit_json(root, _REG_BASELINE, lambda d: _first_profile(d).update(
         context_max_technical=float(_first_profile(d)["context_max_technical"]))),
     (), {"<first>": ("context_max_technical",)}, (), ()),
    ("json_text_exact", "registry",
     lambda root: _edit_json(root, _REG_BASELINE, lambda d: _first_profile(d).update(
         cli_flags=_first_profile(d)["cli_flags"] + " ")),
     (), {"<first>": ("cli_flags",)}, (), ()),
    ("column_added", "governance", _add_column, (), {}, (), (("tier", None, _PUBLIC),)),
    ("schema_step_drops_column", "governance", _drop_by_schema_step,
     (), {"external_1": ("display_name",)}, (), (("description", _PUBLIC, None),)),
    ("column_reclassified", "governance", _reclassify, (), {}, (), (("description", _PUBLIC, _LOCAL),)),
]


@pytest.fixture
def trees(tmp_path: Path) -> tuple[Path, Path]:
    return _tree(tmp_path / "outgoing"), _tree(tmp_path / "candidate")


@pytest.mark.parametrize(("role", "edit", "introduced", "changed", "omitted", "columns"),
                         [c[1:] for c in _DIFF_CASES], ids=[c[0] for c in _DIFF_CASES])
def test_diff_names_each_change(trees: tuple[Path, Path], role: str, edit, introduced: tuple,
                                changed: dict, omitted: tuple, columns: tuple) -> None:
    outgoing, candidate = trees
    edit(candidate)
    first = json.loads(outgoing.joinpath(*_REG_BASELINE).read_text(encoding="utf-8"))
    changed = {(_first_profile(first)["runtime_profile_id"] if k == "<first>" else k): v
               for k, v in changed.items()}

    diff = ri.diff_reference(role, outgoing, candidate)

    assert diff.introduced == introduced
    assert dict(diff.changed) == changed
    assert diff.omitted == omitted
    assert tuple((c.column, c.outgoing_class, c.candidate_class) for c in diff.columns) == columns
    assert diff.unchanged is (not (introduced or changed or omitted or columns))
    assert (diff.outgoing_sha256 == diff.candidate_sha256) is diff.unchanged
    assert set(diff.candidate_rows) == {*introduced, *changed}


_INVALID: list[tuple[str, str, Callable[[Path], None], str]] = [
    ("schema_version_off", "outgoing",
     lambda root: _edit_json(root, _GOV_BASELINE, lambda d: d.update(schema_version=99)),
     "schema_version"),
    ("bool_value", "candidate",
     lambda root: _edit_json(root, _GOV_BASELINE,
                             lambda d: _client(d, "external_1").update(visible_in_ui=True)),
     "external_1.visible_in_ui"),
    ("unreadable", "candidate",
     lambda root: root.joinpath(*_GOV_BASELINE).write_text("{", encoding="utf-8"),
     "governance_baseline.json"),
]


@pytest.mark.parametrize(("side", "edit", "subject"), [c[1:] for c in _INVALID],
                         ids=[c[0] for c in _INVALID])
def test_invalid_artifact_refused(trees: tuple[Path, Path], side: str, edit, subject: str) -> None:
    outgoing, candidate = trees
    root = outgoing if side == "outgoing" else candidate
    edit(root)
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.diff_reference("governance", outgoing, candidate)
    assert refused.value.code is ri.ReferenceRefusal.SOURCE_INVALID
    assert str(root) in refused.value.subject and subject in refused.value.subject


@pytest.mark.parametrize(("left", "right", "equal"), [
    (1, 1, True), (1, 1.0, False), (1, True, False), (True, True, False),
    (0.9, 0.9, True), (0.0, -0.0, False), (None, None, True), (None, ri.ABSENT, False),
    ('{"a": 1}', '{"a":1}', False), ("x", b"x", False),
], ids=["int", "int_float", "int_bool", "bool", "float", "signed_zero", "null", "null_absent",
        "json_text", "text_blob"])
def test_typed_equality(left: Any, right: Any, equal: bool) -> None:
    assert ri.typed_equal(left, right) is equal
    assert ri.typed_equal(right, left) is equal


def test_authz_role_keys_report(trees: tuple[Path, Path]) -> None:
    outgoing, candidate = trees
    assert ri.diff_authz(outgoing, candidate).unchanged

    def edit(data: dict) -> None:
        roles = data["roles"]
        roles["internal_9"] = dict(roles["internal_2"])
        roles["internal_2"]["worker"] = False
        roles["internal_0"]["grants"] = {}
        del roles["external_2"]
    _edit_json(candidate, _AUTHZ, edit)

    diff = ri.diff_authz(outgoing, candidate)
    assert (diff.introduced, diff.omitted) == (("internal_9",), ("external_2",))
    assert dict(diff.changed) == {"internal_2": ("worker",), "internal_0": ("grants",)}
    assert not diff.unchanged


# ---------------------------------------------------------------------------
# Verdicts against a store copy
# ---------------------------------------------------------------------------


def _write_store(path: Path, columns: list[str], rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        # Untyped columns keep each value's storage class (1.0 stays REAL).
        conn.execute(f"CREATE TABLE clients ({', '.join(columns)})")
        conn.executemany(
            f"INSERT INTO clients VALUES ({', '.join('?' * len(columns))})",
            [tuple(row.get(c) for c in columns) for row in rows],
        )
        conn.commit()
    return path


@pytest.fixture
def judged(trees: tuple[Path, Path], tmp_path: Path):
    """Candidate introduces internal_9, changes external_1, omits external_3.
    Production starts as the outgoing roster."""
    outgoing, candidate = trees

    def edit(data: dict) -> None:
        _clients(data).append({**_client(data, "external_1"), "client_id": "internal_9",
                               "display_name": "Probe"})
        _client(data, "external_1")["display_name"] = "Claude Next"
        _clients(data).remove(_client(data, "external_3"))
    _edit_json(candidate, _GOV_BASELINE, edit)
    diff = ri.diff_reference("governance", outgoing, candidate)
    production = json.loads(outgoing.joinpath(*_GOV_BASELINE).read_text(encoding="utf-8"))
    columns = production["tables"]["clients"]["columns"]
    rows = {r["client_id"]: dict(r) for r in _clients(production)}

    def judge(store_edit: Callable[[dict, dict], None]) -> ri.RoleVerdicts:
        store_rows = {k: dict(v) for k, v in rows.items()}
        store_edit(store_rows, diff.candidate_rows)
        store = _write_store(tmp_path / "scratch" / "governance.db", columns, list(store_rows.values()))
        return ri.judge_store(diff, store)
    return judge


def _put(client_id: str, **change: Any) -> Callable[[dict, dict], None]:
    def edit(store: dict, candidate: dict) -> None:
        store[client_id] = {**candidate[client_id], **change}
    return edit


_VERDICTS: list[tuple[str, Callable[[dict, dict], None], str, ri.Verdict, tuple]] = [
    ("add", lambda s, c: None, "internal_9", ri.Verdict.ADD, ()),
    ("introduced_identical", _put("internal_9"), "internal_9", ri.Verdict.NOOP, ()),
    ("introduced_different", _put("internal_9", description="other"), "internal_9",
     ri.Verdict.BLOCK, (("description", "other"),)),
    ("introduced_real_for_int", _put("internal_9", visible_in_ui=1.0), "internal_9",
     ri.Verdict.BLOCK, (("visible_in_ui", 1.0),)),
    ("changed_identical", _put("external_1"), "external_1", ri.Verdict.NOOP, ()),
    ("changed_different", lambda s, c: None, "external_1", ri.Verdict.CONFLICT,
     (("display_name", "Claude"),)),
    ("changed_row_absent", lambda s, c: s.pop("external_1"), "external_1", ri.Verdict.CONFLICT,
     "<all>"),
    ("omitted", lambda s, c: None, "external_3", ri.Verdict.REPORT, ()),
]


@pytest.mark.parametrize(("store_edit", "client_id", "verdict", "differences"),
                         [c[1:] for c in _VERDICTS], ids=[c[0] for c in _VERDICTS])
def test_verdict_per_id(judged, store_edit, client_id: str, verdict: ri.Verdict,
                        differences) -> None:
    result = judged(store_edit)
    by_id = {v.id: v for v in result.verdicts}
    assert set(by_id) == {"internal_9", "external_1", "external_3"}
    judged_id = by_id[client_id]
    assert judged_id.verdict is verdict, judged_id.line()
    if differences == "<all>":
        assert all(d.store is ri.ABSENT for d in judged_id.differences)
        assert "display_name" in {d.field for d in judged_id.differences}
    else:
        assert tuple((d.field, d.store) for d in judged_id.differences) == differences
    line = judged_id.line()
    if verdict is ri.Verdict.BLOCK:
        assert judged_id.code is ri.ReferenceRefusal.INTRODUCED_DIFFERENT
        assert line.startswith("REFERENCE_INTRODUCED_DIFFERENT: governance internal_9: ")
        field, value = differences[0]
        assert f"{field} production={json.dumps(value)} candidate=" in line
    elif verdict is ri.Verdict.CONFLICT:
        assert judged_id.code is ri.ReferenceRefusal.CHANGED_DIFFERENT
        assert line.startswith("REFERENCE_CHANGED_DIFFERENT: governance external_1: ")
        assert 'candidate="Claude Next"' in line and "PL exception" in line
    else:
        assert judged_id.code is None and judged_id not in result.blocking


def _marked(tmp_path: Path) -> Path:
    root = tmp_path / "state"
    root.mkdir()
    (root / PRODUCTIVE_MARKER_NAME).write_text(
        json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}),
        encoding="utf-8")
    return _write_store(root / "governance.db", ["client_id"], [])


@pytest.mark.parametrize(("make", "code"), [
    (_marked, ri.ReferenceRefusal.STORE_PRODUCTIVE),
    (lambda tmp: _write_store(tmp / "old" / "governance.db", ["client_id", "display_name"], []),
     ri.ReferenceRefusal.STORE_INVALID),
    (lambda tmp: tmp / "absent.db", ri.ReferenceRefusal.STORE_INVALID),
], ids=["productive_marker", "candidate_column_missing", "not_a_file"])
def test_store_refused(trees: tuple[Path, Path], tmp_path: Path, make, code) -> None:
    diff = ri.diff_reference("governance", *trees)
    store = make(tmp_path)
    before = store.read_bytes() if store.is_file() else None
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.judge_store(diff, store)
    assert refused.value.code is code
    if code is ri.ReferenceRefusal.STORE_PRODUCTIVE:
        assert store.read_bytes() == before


# ---------------------------------------------------------------------------
# Productive inputs and ADD through the owners
# ---------------------------------------------------------------------------

_E9 = "external_9"
_E9_ENTRY = {"client_id": _E9, "workspace_root": "D:/ws/probe", "display_name": "Probe",
             "bindings": [{"binding_kind": "process_anchor", "binding_value": "a-e9",
                           "status": "active"}]}
_I2_ENTRY = {"client_id": "internal_2", "workspace_root": None,
             "bindings": [{"binding_kind": "ip_allowlist", "binding_value": "127.0.0.2",
                           "status": "active"}]}
_NEW_PROFILE = "probe-introduced"


def _rows_of(db: Path, *tables: str) -> dict[str, list[tuple]]:
    with closing(sqlite3.connect(db)) as conn:
        return {t: conn.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in tables}


def _write_machine(instance: Path, name: str, data: dict) -> None:
    instance.mkdir(parents=True, exist_ok=True)
    (instance / name).write_text(json.dumps(data), encoding="utf-8")


def _gov_world(trees: tuple[Path, Path], tmp_path: Path,
               edit: Callable[[dict], None] = lambda d: None):
    outgoing, candidate = trees

    def introduce(data: dict) -> None:
        _clients(data).append({**_client(data, "external_1"), "client_id": _E9,
                               "display_name": "Probe", "description": None})
        edit(_client(data, _E9))
    _edit_json(candidate, _GOV_BASELINE, introduce)
    instance = tmp_path / "instance"
    _write_machine(instance, "client_topology.local.json",
                   {"version": 1, "clients": [_I2_ENTRY, _E9_ENTRY]})
    (tmp_path / "gov").mkdir()
    db = provision_test_governance_db(tmp_path / "gov", clients=["external_1", "internal_2"])
    return ri.diff_reference("governance", outgoing, candidate), candidate, instance, db


_ALL_FALSE_ROLE = {"required": False, "worker": False, "governance": False, "registry": False,
                   "grants": {}}


def _declare_role(candidate: Path, role: dict) -> None:
    _edit_json(candidate, _AUTHZ, lambda d: d["roles"].update({_E9: role}))


def test_declared_all_false_role_writes_exactly_that_client(trees, tmp_path: Path) -> None:
    _declare_role(trees[1], _ALL_FALSE_ROLE)
    diff, candidate, instance, db = _gov_world(trees, tmp_path)
    assert ri.introduced_without_role(diff, candidate) == ()
    topology = ri.read_topology_inputs(diff, instance)
    assert set(topology.entries) == {_E9}
    before = _rows_of(db, "clients", "client_bindings")

    ri.add_governance_client(diff, _E9, topology, candidate, GovernanceTooling(db), actor="release")

    after = _rows_of(db, "clients", "client_bindings")
    for table, rows in before.items():
        assert [r for r in after[table] if r[0] != _E9] == rows
    client = MKStore(db).get_client(_E9)
    assert (client.display_name, client.description, client.workspace_root, client.status,
            client.visible_in_ui, client.worker_authorized, client.registry_authorized) == (
        "Probe", None, "D:/ws/probe", "active", True, False, False)
    assert [(b.binding_kind, b.binding_value) for b in MKStore(db).list_bindings(_E9)] == [
        ("process_anchor", "a-e9")]


class _SpyTooling:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    def create_new_client(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append((args, kwargs))


def test_client_without_manifest_role_refused_before_mk(trees, tmp_path: Path) -> None:
    diff, candidate, instance, db = _gov_world(trees, tmp_path)
    topology = ri.read_topology_inputs(diff, instance)
    spy, before = _SpyTooling(), db.read_bytes()

    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.add_governance_client(diff, _E9, topology, candidate, spy, actor="release")

    assert refused.value.code is ri.ReferenceRefusal.SOURCE_INVALID
    assert refused.value.detail.startswith("AUTHZ_ROLE_MISSING")
    assert _E9 in refused.value.detail
    assert "Gepetto/MK/governance/authz_manifest.json" in refused.value.detail
    assert spy.calls == [] and db.read_bytes() == before


def test_introduced_without_role_from_the_trees_alone(trees) -> None:
    outgoing, candidate = trees

    def introduce(data: dict) -> None:
        for client_id in (_E9, "external_8"):
            _clients(data).append({**_client(data, "external_1"), "client_id": client_id})
    _edit_json(candidate, _GOV_BASELINE, introduce)
    _edit_json(candidate, _AUTHZ, lambda d: d["roles"].update({"external_8": _ALL_FALSE_ROLE}))
    diff = ri.diff_reference("governance", outgoing, candidate)
    assert ri.introduced_without_role(diff, candidate) == (_E9,)


def _topology_clients(clients: list[dict]) -> Callable[[Path], None]:
    return lambda instance: _write_machine(instance, "client_topology.local.json",
                                           {"version": 1, "clients": clients})


_TOPOLOGY_REFUSALS: list[tuple[str, Callable[[Path], None], ri.ReferenceRefusal, str]] = [
    ("entry_missing", _topology_clients([_I2_ENTRY]), ri.ReferenceRefusal.TOPOLOGY_ENTRY_MISSING,
     _E9),
    ("file_missing", lambda instance: (instance / "client_topology.local.json").unlink(),
     ri.ReferenceRefusal.TOPOLOGY_ENTRY_MISSING, "client_topology.local.json"),
    ("echo_deviates", _topology_clients([{**_E9_ENTRY, "display_name": "Other"}]),
     ri.ReferenceRefusal.TOPOLOGY_ENTRY_INVALID, f"{_E9}.display_name"),
    ("binding_value_invalid", _topology_clients([{**_E9_ENTRY, "bindings": [
        {**_E9_ENTRY["bindings"][0], "binding_value": "has space"}]}]),
     ri.ReferenceRefusal.TOPOLOGY_ENTRY_INVALID, "binding_value"),
    ("declared_twice", _topology_clients([_E9_ENTRY, _E9_ENTRY]),
     ri.ReferenceRefusal.TOPOLOGY_ENTRY_INVALID, _E9),
]


@pytest.mark.parametrize(("edit", "code", "subject"), [c[1:] for c in _TOPOLOGY_REFUSALS],
                         ids=[c[0] for c in _TOPOLOGY_REFUSALS])
def test_topology_entry_refused_with_nothing_written(trees, tmp_path: Path, edit, code,
                                                    subject: str) -> None:
    diff, _, instance, db = _gov_world(trees, tmp_path)
    edit(instance)
    before = db.read_bytes()
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.read_topology_inputs(diff, instance)
    assert refused.value.code is code and subject in refused.value.subject, str(refused.value)
    assert "has space" not in str(refused.value)
    assert db.read_bytes() == before


_GOV_ADD_REFUSALS: list[tuple[str, Callable[[dict], None], Callable[[Path], None], str]] = [
    ("manifest_role_disagrees", lambda row: None,
     lambda root: _edit_json(root, _AUTHZ, lambda d: d["roles"].update({_E9: {
         "required": False, "worker": True, "governance": False, "registry": False,
         "grants": {}}})), "worker_authorized"),
    ("row_not_active", lambda row: row.update(status="inactive"), lambda root: None,
     f"{_E9}.status"),
]


@pytest.mark.parametrize(("row_edit", "tree_edit", "named"), [c[1:] for c in _GOV_ADD_REFUSALS],
                         ids=[c[0] for c in _GOV_ADD_REFUSALS])
def test_governance_add_never_reconciles(trees, tmp_path: Path, row_edit, tree_edit,
                                         named: str) -> None:
    tree_edit(trees[1])
    diff, candidate, instance, db = _gov_world(trees, tmp_path, row_edit)
    topology = ri.read_topology_inputs(diff, instance)
    before = _rows_of(db, "clients", "client_bindings")
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.add_governance_client(diff, _E9, topology, candidate, GovernanceTooling(db),
                                 actor="release")
    assert refused.value.code is ri.ReferenceRefusal.ADD_REFUSED
    assert named in str(refused.value)
    assert _rows_of(db, "clients", "client_bindings") == before


def _reg_world(trees: tuple[Path, Path], tmp_path: Path, row_edit: Callable[[dict], None]):
    outgoing, candidate = trees

    def introduce(data: dict) -> None:
        _introduce_profile(data)
        row_edit(_profiles(data)[-1])
    _edit_json(candidate, _REG_BASELINE, introduce)
    diff = ri.diff_reference("registry", outgoing, candidate)
    rows = _profiles(json.loads(candidate.joinpath(*_REG_BASELINE).read_text(encoding="utf-8")))
    existing, introduced = rows[0], rows[-1]
    place = _placement([existing, {**introduced, "client_id": "internal_2"}])
    (tmp_path / "gov").mkdir(parents=True)
    gov = provision_test_governance_db(tmp_path / "gov", clients=["internal_2", "internal_3"])
    GovernanceTooling(gov).deactivate_client("internal_3", actor="test")
    reg = tmp_path / "reg" / "registry.db"
    reg.parent.mkdir()
    MigrationRunner(reg, _REAL_ROOT.joinpath(*_EC, "migrations")).migrate_up()
    store = RegistryStore(reg)
    store.add_instance(compose_registry_row(existing, place[existing["runtime_profile_id"]], "t0"))
    instance = tmp_path / "instance"
    _write_machine(instance, "registry_placement.local.json",
                   {"version": 1, "profiles": {_NEW_PROFILE: place[_NEW_PROFILE]}})
    return diff, instance, store, RegistryTooling(store, mk_store=MKStore(gov)), place, existing, reg


def _placement_edit(edit: Callable[[dict, dict], None]) -> Callable[[Path, dict, dict], None]:
    def apply(instance: Path, place: dict, existing: dict) -> None:
        path = instance / "registry_placement.local.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        edit(data["profiles"], {"place": place, "existing": existing})
        path.write_text(json.dumps(data), encoding="utf-8")
    return apply


_NO_ROW_EDIT: Callable[[dict], None] = lambda row: None  # noqa: E731
_NO_PLACEMENT_EDIT: Callable[[Path, dict, dict], None] = lambda instance, place, existing: None  # noqa: E731

# (case, candidate row edit, placement edit, refusing step, code, subject part)
_REGISTRY_CASES: list[tuple[str, Callable, Callable, str, Any, str]] = [
    ("valid", _NO_ROW_EDIT, _NO_PLACEMENT_EDIT, "", None, ""),
    ("file_missing", _NO_ROW_EDIT,
     lambda instance, place, existing: (instance / "registry_placement.local.json").unlink(),
     "read", ri.ReferenceRefusal.PLACEMENT_INPUT_MISSING, "registry_placement.local.json"),
    ("entry_missing", _NO_ROW_EDIT, _placement_edit(lambda p, ctx: p.clear()),
     "read", ri.ReferenceRefusal.PLACEMENT_INPUT_MISSING, _NEW_PROFILE),
    ("unknown_key", _NO_ROW_EDIT,
     _placement_edit(lambda p, ctx: p[_NEW_PROFILE].update(runtime_status="running")),
     "read", ri.ReferenceRefusal.PLACEMENT_INVALID, f"{_NEW_PROFILE}.runtime_status"),
    ("bad_value", _NO_ROW_EDIT, _placement_edit(lambda p, ctx: p[_NEW_PROFILE].update(port=0)),
     "read", ri.ReferenceRefusal.PLACEMENT_INVALID, f"{_NEW_PROFILE}.port"),
    ("entry_not_introduced", _NO_ROW_EDIT, _placement_edit(lambda p, ctx: p.update({
        ctx["existing"]["runtime_profile_id"]: ctx["place"][ctx["existing"]["runtime_profile_id"]]})),
     "read", ri.ReferenceRefusal.PLACEMENT_INVALID, "trt-"),
    # The script names follow the container name, so all three are taken over.
    ("container_name_collision", _NO_ROW_EDIT, _placement_edit(lambda p, ctx: p[_NEW_PROFILE].update(
        {key: ctx["place"][ctx["existing"]["runtime_profile_id"]][key]
         for key in ("container_name", "start_script", "stop_script")})),
     "add", ri.ReferenceRefusal.ADD_REFUSED, "CONTAINER_NAME_COLLISION"),
    ("client_unknown", lambda row: row.update(client_id="internal_8"), _NO_PLACEMENT_EDIT,
     "add", ri.ReferenceRefusal.ADD_REFUSED, "'internal_8' not found"),
    ("client_inactive", lambda row: row.update(client_id="internal_3"), _NO_PLACEMENT_EDIT,
     "add", ri.ReferenceRefusal.ADD_REFUSED, "'internal_3' is 'inactive'"),
    ("not_generatable", _NO_ROW_EDIT,
     _placement_edit(lambda p, ctx: p[_NEW_PROFILE].update(start_script="wrong.sh")),
     "add", ri.ReferenceRefusal.ADD_NOT_GENERATABLE, _NEW_PROFILE),
]


@pytest.mark.parametrize(("row_edit", "placement_edit", "step", "code", "subject"),
                         [c[1:] for c in _REGISTRY_CASES], ids=[c[0] for c in _REGISTRY_CASES])
def test_registry_add(trees, tmp_path: Path, row_edit, placement_edit, step: str, code,
                      subject: str) -> None:
    diff, instance, store, tooling, place, existing, db = _reg_world(trees, tmp_path, row_edit)
    placement_edit(instance, place, existing)
    before = _rows_of(db, "runtime_instances")
    try:
        if step == "read":
            with pytest.raises(ri.ReferenceRefused) as refused:
                ri.read_placement_inputs(diff, instance)
        else:
            placement = ri.read_placement_inputs(diff, instance)
            if step == "add":
                with pytest.raises(ri.ReferenceRefused) as refused:
                    ri.add_registry_profile(diff, _NEW_PROFILE, placement, tooling, now="t1")
            else:
                assert ri.add_registry_profile(diff, _NEW_PROFILE, placement, tooling, now="t1")
                added = store.get_instance(_NEW_PROFILE)
                assert (added.port, added.container_name, added.registered_at) == (
                    place[_NEW_PROFILE]["port"], place[_NEW_PROFILE]["container_name"], "t1")
                assert [r for r in _rows_of(db, "runtime_instances")["runtime_instances"]
                        if r[0] != _NEW_PROFILE] == before["runtime_instances"]
                return
        assert refused.value.code is code and subject in str(refused.value), str(refused.value)
        assert _rows_of(db, "runtime_instances") == before
    finally:
        store.close()


def test_owner_tooling_configurations(trees, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Production: no reconcile hook, the registry auto-snapshot hook, the MK
    store of the given Governance store. Rehearsal: no hook, no snapshot."""
    monkeypatch.setattr(state_root, "_CACHE", {None: tmp_path / "ambient-unused"})
    diff, _, store, _, place, _, reg = _reg_world(trees, tmp_path, _NO_ROW_EDIT)
    store.close()
    gov = tmp_path / "gov" / "governance.db"
    with ri.PRODUCTION_TOOLINGS.registry(reg, gov) as tooling:
        assert tooling._reconcile_hook is None and tooling._snapshot_hook is not None
        assert tooling._mk.db_path == gov
    with ri.REHEARSAL_TOOLINGS.registry(reg, gov) as tooling:
        assert tooling._reconcile_hook is None and tooling._snapshot_hook is None
        tooling.add_instance(compose_registry_row(diff.candidate_rows[_NEW_PROFILE],
                                                  place[_NEW_PROFILE], "t"))
    assert [p for p in tmp_path.rglob("*") if "snapshot" in p.name] == []
    assert ri.REHEARSAL_TOOLINGS.governance(gov).db_path == gov


def test_placement_entry_of_an_introduced_profile_not_added_is_accepted(trees, tmp_path: Path) -> None:
    """One introduced profile already present in production (no ADD), one to add:
    an entry for each passes, and only the added one is used."""
    outgoing, candidate = trees

    def introduce(data: dict) -> None:
        _introduce_profile(data)
        _profiles(data).append({**_profiles(data)[0], "runtime_profile_id": "probe-present"})
    _edit_json(candidate, _REG_BASELINE, introduce)
    diff = ri.diff_reference("registry", outgoing, candidate)
    rows = [r for r in _profiles(json.loads(candidate.joinpath(*_REG_BASELINE).read_text("utf-8")))
            if r["runtime_profile_id"] in diff.introduced]
    place = _placement(rows)
    instance = tmp_path / "instance"
    _write_machine(instance, "registry_placement.local.json", {"version": 1, "profiles": place})

    placement = ri.read_placement_inputs(diff, instance, ids=(_NEW_PROFILE,))

    assert set(diff.introduced) == {_NEW_PROFILE, "probe-present"}
    assert set(placement.entries) == {_NEW_PROFILE}
    assert placement.digest == ri.entries_digest({_NEW_PROFILE: place[_NEW_PROFILE]})


def test_digest_covers_exactly_the_used_entries(trees, tmp_path: Path) -> None:
    diff, _, instance, _ = _gov_world(trees, tmp_path)
    first = ri.read_topology_inputs(diff, instance).digest
    _topology_clients([{**_I2_ENTRY, "workspace_root": "D:/ws/other"}, _E9_ENTRY])(instance)
    assert ri.read_topology_inputs(diff, instance).digest == first
    _topology_clients([_I2_ENTRY, {**_E9_ENTRY, "workspace_root": "D:/ws/moved"}])(instance)
    assert ri.read_topology_inputs(diff, instance).digest != first

    reg_diff, reg_instance, store, *_ = _reg_world(trees, tmp_path / "r", _NO_ROW_EDIT)
    store.close()
    before = ri.read_placement_inputs(reg_diff, reg_instance).digest
    _placement_edit(lambda p, ctx: p[_NEW_PROFILE].update(port=9999))(reg_instance, {}, {})
    assert ri.read_placement_inputs(reg_diff, reg_instance).digest != before


# --------------------------------------------------------------------------
# The shipped v1.5.0 governance artifact: version label 6 at tree head 7
# --------------------------------------------------------------------------

# Byte copies of `git show v1.5.0:Gepetto/MK/governance/seeds/governance_baseline.json`
# and `…/classification_manifest.yaml`; the migrations come from the current
# tree, whose governance head is 7 like v1.5.0's.
_V150 = Path(__file__).parent / "data" / "v1_5_0"
_V150_SHA = "2051a7b749a910ffdd28d29ec416deb62d31a73aa941c99e5a67607a1f5b555f"
_RUNTIME = "runtime-never-seed"


def _v150_tree(root: Path) -> Path:
    _tree(root)
    shutil.copyfile(_V150 / "governance_baseline.json", root.joinpath(*_GOV_BASELINE))
    shutil.copyfile(_V150 / "classification_manifest.yaml", root.joinpath(*_GOV_MANIFEST))
    return root


def test_the_shipped_v150_outgoing_artifact_diffs_with_its_label_accepted(tmp_path: Path) -> None:
    outgoing, candidate = _v150_tree(tmp_path / "outgoing"), _tree(tmp_path / "candidate")

    diff = ri.diff_reference("governance", outgoing, candidate)

    accepted = diff.outgoing_label_accepted
    assert accepted is not None
    assert (accepted.role, accepted.label, accepted.declared_version, accepted.tree_head,
            accepted.sha256) == ("governance", "v1.5.0", 6, 7, _V150_SHA)
    assert diff.outgoing_sha256 == _V150_SHA
    assert (diff.outgoing_schema_version, diff.candidate_schema_version) == (6, 7)
    assert diff.introduced == ("external_3",)
    assert (dict(diff.changed), diff.omitted) == ({}, ())
    assert [(c.column, c.kind, c.outgoing_class, c.candidate_class) for c in diff.columns] == [
        ("max_lines", "reclassified", _PUBLIC, _RUNTIME),
        ("max_bytes", "reclassified", _PUBLIC, _RUNTIME)]
    # the registry and the strict reader are untouched by the exception
    assert ri.diff_reference("registry", outgoing, candidate).outgoing_label_accepted is None
    with pytest.raises(ri.LaneReferenceRefused):
        ri.load_reference_baseline(outgoing, ri.GOVERNANCE_SOURCE)


def _one_byte(root: Path) -> None:
    path = root.joinpath(*_GOV_BASELINE)
    data = path.read_bytes()
    assert data.count(b"2026-07-13T") == 1
    path.write_bytes(data.replace(b"2026-07-13T", b"2026-07-14T"))


def _declared_5(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The file declares 5; an entry with that very file's sha256 still
    names 6, so the declared version is what refuses."""
    _edit_json(root, _GOV_BASELINE, lambda d: d.update(schema_version=5))
    sha = hashlib.sha256(root.joinpath(*_GOV_BASELINE).read_bytes()).hexdigest()
    monkeypatch.setattr(ri, "ACCEPTED_OUTGOING_ARTIFACTS", (ri.AcceptedOutgoingArtifact(
        role="governance", sha256=sha, declared_version=6, tree_head=7, label="v1.5.0"),))


def _another_head(root: Path) -> None:
    migrations = root.joinpath(*_MK, "migrations")
    last = max(int(p.name[:3]) for p in migrations.glob("[0-9][0-9][0-9]_*.sql"))
    (migrations / f"{last + 1:03d}_reference_probe.sql").write_text("SELECT 1;\n", encoding="utf-8")


_NOT_ACCEPTED = [
    ("one_byte_changed", lambda root, mp: _one_byte(root)),
    ("declared_5", _declared_5),
    ("another_tree_head", lambda root, mp: _another_head(root)),
]


@pytest.mark.parametrize("edit", [c[1] for c in _NOT_ACCEPTED], ids=[c[0] for c in _NOT_ACCEPTED])
def test_the_label_waiver_needs_the_exact_file_version_and_head(tmp_path: Path, monkeypatch,
                                                                edit) -> None:
    outgoing, candidate = _v150_tree(tmp_path / "outgoing"), _tree(tmp_path / "candidate")
    edit(outgoing, monkeypatch)
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.diff_reference("governance", outgoing, candidate)
    assert refused.value.code is ri.ReferenceRefusal.SOURCE_INVALID
    assert str(outgoing) in refused.value.subject and "schema_version" in refused.value.subject


def test_a_candidate_with_the_stale_label_is_never_waived(tmp_path: Path) -> None:
    outgoing, candidate = _tree(tmp_path / "outgoing"), _v150_tree(tmp_path / "candidate")
    with pytest.raises(ri.ReferenceRefused) as refused:
        ri.diff_reference("governance", outgoing, candidate)
    assert refused.value.code is ri.ReferenceRefusal.SOURCE_INVALID
    assert str(candidate) in refused.value.subject and "schema_version" in refused.value.subject
