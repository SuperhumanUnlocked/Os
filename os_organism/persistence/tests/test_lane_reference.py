"""lane_reference refuses every malformed lane input before returning anything.

Failure mechanism protected: a lane reference that admits a wrong roster,
binding, authz flag or placement becomes the provisioning input of a lane's
governance and registry stores -- wrong identity bindings, wrong authority
flags or an unstartable profile written into a live lane. No other gate sees
the composed input: the MK and EC writers only meet it later, row by row.

Everything runs on temporary copies of the tracked sources plus a synthetic
machine input derived from them; the executing code root is redirected to the
copy and ``OS_ORGANISM_INSTANCE_DIR`` points inside it, so no ambient config,
machine-local file or productive path is read.
"""
from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path
from typing import Any, Callable

import pytest

from os_organism.EC.registry.generator.core import check_generatable
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.persistence import lane_reference as lr
from os_organism.persistence.state_root import PRODUCTIVE_MARKER_NAME

_REAL_ROOT = Path(lr.__file__).resolve().parents[2]
_MK = ("os_organism", "MK", "governance")
_EC = ("os_organism", "EC", "registry")
_COPIES = (
    (*_MK, "seeds", "governance_baseline.json"),
    (*_MK, "authz_manifest.json"),
    (*_MK, "classification_manifest.yaml"),
    (*_EC, "seeds", "registry_baseline.json"),
    (*_EC, "classification_manifest.yaml"),
)


def _binding(client_id: str, kind: str) -> dict[str, str]:
    if kind == "internal":
        return {"binding_kind": "ip_allowlist", "binding_value": "127.0.0.1", "status": "active"}
    return {"binding_kind": "process_anchor", "binding_value": f"{client_id}-01", "status": "active"}


def _placement(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Seedable-local values that generate: script names taken from the
    generator's own ``expected`` on a first, deliberately unnamed pass."""
    placement: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(rows):
        pid = row["runtime_profile_id"]
        port = 8100 + index
        local = {
            "endpoint": f"http://127.0.0.1:{port}",
            "health_url": f"http://127.0.0.1:{port}/v1/models",
            "port": port,
            "container_name": pid.replace("-", "_"),
            "start_script": None,
            "stop_script": None,
        }
        probe = RuntimeInstance(**row, **local, last_updated="t", registered_at="t")
        for refusal in check_generatable(probe):
            local[refusal.missing_fields[0]] = refusal.expected
        placement[pid] = local
    return placement


@dataclasses.dataclass
class _World:
    lane: Path
    machine: Path
    gov: dict
    reg: dict
    authz: dict
    topo: dict
    place: dict
    repo_root: Path
    lane_root: Path
    machine_root: Path

    def write(self) -> None:
        for parts, data in (
            ((*_MK, "seeds", "governance_baseline.json"), self.gov),
            ((*_MK, "authz_manifest.json"), self.authz),
            ((*_EC, "seeds", "registry_baseline.json"), self.reg),
        ):
            self.lane.joinpath(*parts).write_text(json.dumps(data), encoding="utf-8")
        self.machine.mkdir(parents=True, exist_ok=True)
        (self.machine / lr.TOPOLOGY_FILE).write_text(json.dumps(self.topo), encoding="utf-8")
        (self.machine / lr.PLACEMENT_FILE).write_text(json.dumps(self.place), encoding="utf-8")

    def client(self, client_id: str) -> dict:
        return next(c for c in self.topo["clients"] if c["client_id"] == client_id)

    def roster(self, client_id: str) -> dict:
        rows = self.gov["tables"]["clients"]["rows"]
        return next(r for r in rows if r["client_id"] == client_id)

    def load(self) -> lr.LaneReference:
        return lr.load_lane_reference(self.repo_root, self.machine_root, self.lane_root)


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _World:
    lane = (tmp_path / "lane").resolve()
    for parts in _COPIES:
        target = lane.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_REAL_ROOT.joinpath(*parts), target)
    for owner in (_MK, _EC):
        shutil.copytree(_REAL_ROOT.joinpath(*owner, "migrations"), lane.joinpath(*owner, "migrations"))
    (lane / "instance").mkdir()
    monkeypatch.setattr(lr, "_code_root", lambda: lane)
    monkeypatch.setenv("OS_ORGANISM_INSTANCE_DIR", str(lane / "instance"))

    read = lambda *parts: json.loads(lane.joinpath(*parts).read_text(encoding="utf-8"))  # noqa: E731
    gov = read(*_MK, "seeds", "governance_baseline.json")
    reg = read(*_EC, "seeds", "registry_baseline.json")
    topo = {"version": 1, "clients": [
        {"client_id": r["client_id"], "workspace_root": None,
         "bindings": [_binding(r["client_id"], r["client_kind"])]}
        for r in gov["tables"]["clients"]["rows"]
    ]}
    place = {"version": 1, "profiles": _placement(reg["tables"]["runtime_instances"]["rows"])}
    machine = tmp_path / "machine"
    w = _World(lane, machine, gov, reg, read(*_MK, "authz_manifest.json"), topo, place,
               repo_root=lane, lane_root=lane, machine_root=machine)
    w.write()
    return w


def _move_machine(w: _World, root: Path) -> None:
    w.machine = w.machine_root = root
    w.write()


def _profile(w: _World, index: int = 0) -> str:
    return w.reg["tables"]["runtime_instances"]["rows"][index]["runtime_profile_id"]


def _rewrite(edit: Callable[[_World], Any]) -> Callable[[_World, pytest.MonkeyPatch], None]:
    def apply(w: _World, _: pytest.MonkeyPatch) -> None:
        edit(w)
        w.write()
    return apply


def _second_profile_collides(w: _World) -> None:
    first, second = _profile(w, 0), _profile(w, 1)
    w.place["profiles"][second]["container_name"] = w.place["profiles"][first]["container_name"]


_CASES: list[tuple[lr.LaneRefusal, Callable[[_World, pytest.MonkeyPatch], None], str]] = [
    (lr.LaneRefusal.SOURCE_NOT_READY,
     _rewrite(lambda w: w.gov.update(schema_version=w.gov["schema_version"] + 1)), "schema_version"),
    (lr.LaneRefusal.LANE_ROOT_MISMATCH,
     lambda w, _: setattr(w, "repo_root", w.lane.parent / "other"), "repo_root"),
    (lr.LaneRefusal.TOPOLOGY_TARGET_OUTSIDE_LANE,
     lambda w, mp: mp.setenv("OS_ORGANISM_INSTANCE_DIR", str(w.lane.parent / "elsewhere")),
     "client_topology"),
    (lr.LaneRefusal.MACHINE_CONFIG_NOT_ABSOLUTE,
     lambda w, _: setattr(w, "machine_root", Path("machine")), "machine"),
    (lr.LaneRefusal.MACHINE_CONFIG_MISSING,
     lambda w, _: setattr(w, "machine_root", w.lane.parent / "absent"), "absent"),
    (lr.LaneRefusal.MACHINE_CONFIG_INSIDE_LANE,
     lambda w, _: _move_machine(w, w.lane / "machine"), "machine"),
    (lr.LaneRefusal.MACHINE_CONFIG_IN_GIT_WORKTREE,
     lambda w, _: ((w.lane.parent / "repo" / ".git").mkdir(parents=True),
                   _move_machine(w, w.lane.parent / "repo" / "machine")), "machine"),
    (lr.LaneRefusal.MACHINE_CONFIG_PRODUCTION_ROOT,
     lambda w, mp: mp.setattr(lr, "is_production_root",
                              lambda *, root: root == w.machine.resolve()), "machine"),
    (lr.LaneRefusal.MACHINE_CONFIG_STATE_ROOT,
     lambda w, _: (w.machine / PRODUCTIVE_MARKER_NAME).write_text(
         json.dumps({"kind": "gepetto.productive-state-root", "schema_version": 1}),
         encoding="utf-8"), PRODUCTIVE_MARKER_NAME),
    (lr.LaneRefusal.MACHINE_INPUT_MALFORMED,
     lambda w, _: (w.machine / lr.TOPOLOGY_FILE).write_text("{", encoding="utf-8"),
     lr.TOPOLOGY_FILE),
    (lr.LaneRefusal.TOPOLOGY_CLIENT_SET_MISMATCH,
     _rewrite(lambda w: w.topo["clients"].remove(w.client("external_3"))), "external_3"),
    (lr.LaneRefusal.TOPOLOGY_INVALID_BINDING,
     _rewrite(lambda w: w.client("internal_2")["bindings"][0].update(
         binding_value="192.168.50.197/24")), "internal_2"),
    (lr.LaneRefusal.TOPOLOGY_UNKNOWN_KEY,
     _rewrite(lambda w: w.client("external_1").update(grants={})), "external_1.grants"),
    (lr.LaneRefusal.TOPOLOGY_ROSTER_CONFLICT,
     _rewrite(lambda w: w.client("internal_0").update(visible_in_ui=True)),
     "internal_0.visible_in_ui"),
    (lr.LaneRefusal.PLACEMENT_UNKNOWN_PROFILE,
     _rewrite(lambda w: w.place["profiles"].update(ghost={})), "ghost"),
    (lr.LaneRefusal.PLACEMENT_MISSING_PROFILE,
     _rewrite(lambda w: w.place["profiles"].pop(_profile(w))), "trt-"),
    (lr.LaneRefusal.PLACEMENT_UNKNOWN_KEY,
     _rewrite(lambda w: w.place["profiles"][_profile(w)].update(runtime_status="running")),
     "runtime_status"),
    (lr.LaneRefusal.PLACEMENT_MISSING_KEY,
     _rewrite(lambda w: w.place["profiles"][_profile(w)].pop("health_url")), "health_url"),
    (lr.LaneRefusal.AUTHZ_CONFLICT,
     _rewrite(lambda w: w.roster("internal_2").update(worker_authorized=0)),
     "internal_2.worker_authorized"),
    (lr.LaneRefusal.AUTHZ_FLAG_WITHOUT_ROLE,
     _rewrite(lambda w: w.roster("external_1").update(registry_authorized=1)),
     "external_1.registry_authorized"),
    (lr.LaneRefusal.AUTHZ_REQUIRED_CLIENT_MISSING,
     _rewrite(lambda w: w.authz["roles"].update(
         internal_9={**w.authz["roles"]["internal_2"], "required": True})), "internal_9"),
    (lr.LaneRefusal.PROFILE_CLIENT_NOT_ACTIVE,
     _rewrite(lambda w: w.reg["tables"]["runtime_instances"]["rows"][0].update(
         client_id="internal_9")), "client_id"),
    (lr.LaneRefusal.REGISTRY_ROW_INVALID,
     _rewrite(lambda w: w.place["profiles"][_profile(w)].update(port=0)), "port"),
    (lr.LaneRefusal.CONTAINER_NAME_COLLISION, _rewrite(_second_profile_collides),
     "container_name"),
    (lr.LaneRefusal.NOT_GENERATABLE,
     _rewrite(lambda w: w.place["profiles"][_profile(w)].update(start_script="wrong.sh")),
     "trt-"),
]


@pytest.mark.parametrize(("code", "mutate", "subject"), _CASES, ids=[c.value for c, _, _ in _CASES])
def test_refuses_before_returning(world: _World, monkeypatch: pytest.MonkeyPatch,
                                  code: lr.LaneRefusal, mutate, subject: str) -> None:
    mutate(world, monkeypatch)
    with pytest.raises(lr.LaneReferenceRefused) as refused:
        world.load()
    assert refused.value.code is code, str(refused.value)
    assert subject in refused.value.subject, str(refused.value)
