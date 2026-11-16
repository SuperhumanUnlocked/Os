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
- an invalid artifact of either tree is diffed instead of refused.

Trees are temporary copies of the tracked sources (the lane_reference test
world's file set); stores are scratch SQLite files under ``tmp_path``.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Callable

import pytest

from Gepetto.persistence import reference_intake as ri
from Gepetto.persistence.state_root import PRODUCTIVE_MARKER_NAME
from Gepetto.persistence.tests.test_lane_reference import _COPIES, _EC, _MK, _REAL_ROOT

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
