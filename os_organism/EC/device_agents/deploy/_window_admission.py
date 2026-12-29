"""PL reservation for the published R4 checkout. Never grants deployment authority."""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from os_organism.persistence import state_root

from . import binding, git_read, single_flight
from ._window_device import Refusal, document, require

_LANE = Path("D:/Os/Dev_Lane2")
_BRANCH = "Lane2_Feature_BL167_Runtime_Overlay_and_Artifact_Provisioning_R4"
_STATE = Path("D:/Os/Prod_State")
_HOME = Path("D:/Os/Local/BL167-R4")
_ROOT = Path(__file__).resolve().parents[4]
_DIGESTS = {"binding", "trust", "payload", "bundle", "code", "profiles", "unit", "environment"}


def _file(path):
    require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1,
            "linked or missing evidence")
    return path.read_bytes()


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _source(commit):
    require(_ROOT == _LANE and _LANE.resolve(strict=True) == _LANE, "wrong checkout")
    require(os.getenv("GIT_DIR") is None
            and os.getenv("GIT_WORK_TREE") is None
            and os.getenv("GIT_INDEX_FILE") is None
            and os.getenv("GIT_COMMON_DIR") is None
            and os.getenv("GIT_OBJECT_DIRECTORY") is None, "redirected Git")
    git = git_read.make_git_runner(_LANE)
    require(Path(git(["rev-parse", "--show-toplevel"]).strip()).resolve() == _LANE
            and git(["symbolic-ref", "--short", "HEAD"]).strip() == _BRANCH
            and git(["rev-parse", "--symbolic-full-name", "@{u}"]).strip() == "refs/remotes/origin/" + _BRANCH
            and git(["rev-parse", "HEAD", "@{u}"]).splitlines() == [commit, commit]
            and not git(["--no-optional-locks", "status", "--porcelain", "--untracked-files=all"]),
            "unpublished, changed or unassigned source")


@dataclass(frozen=True)
class Admission:
    machine: binding.Binding
    approval: dict
    locks: Path
    home: Path

    def check(self):
        require(admit(self.approval["attempt"]) == self, "window authority changed")

    def pending(self):
        try:
            (self.locks / "trial.pending").lstat()
        except FileNotFoundError:
            return False
        return True


def admit(attempt):
    require(re.fullmatch("[a-f0-9]{32}", attempt), "invalid attempt")
    require((_HOME / "reservation.json").is_file(), "PL reservation missing")
    require(_HOME.resolve(strict=True) == _HOME and state_root.productive_marker(_HOME / "reservation.json") is None,
            "unsafe window state")
    doc = document(_file(_HOME / "reservation.json"))
    require(doc.keys() == _DIGESTS | {"lane", "attempt", "source", "machine", "device_id", "endpoint"}
            and type(doc["lane"]) is int and doc["lane"] == 2 and doc["attempt"] == attempt
            and re.fullmatch("[0-9a-f]{40}", doc["source"]) and re.fullmatch("[0-9a-f]{32}", doc["machine"])
            and all(re.fullmatch("[0-9a-f]{64}", doc[k]) for k in _DIGESTS), "invalid PL reservation")
    _source(doc["source"])
    path = _STATE / "deployment_targets.yaml"
    marker = state_root.productive_marker(path)
    require(marker and marker.valid and marker.path.parent == _STATE,
            "unverified provisioning root")
    require(path.is_file(), "provisioning file missing")
    raw = _file(path)
    require(_digest(raw) == doc["binding"], "provisioning changed")
    try:
        machines = binding.list_bindings(path)
    except Exception as exc:
        raise Refusal("invalid or duplicate deployment bindings") from exc
    machine = machines.get("internal_2")
    require(machine and machine.target_type == "dgx_spark" and machine.device_id == doc["device_id"]
            and re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", machine.host)
            and doc["endpoint"] == f"http://{machine.host}:8000"
            and machine.ssh_user == machine.service_user
            and PurePosixPath(machine.uv_bin).is_absolute() and PurePosixPath(machine.uv_bin).name == "uv"
            and ".." not in PurePosixPath(machine.uv_bin).parts
            and re.fullmatch("[a-z_][a-z0-9_-]{0,63}", machine.service_group)
            and re.fullmatch("[a-z_][a-z0-9_-]{0,63}", machine.ssh_user)
            and all(type(v) is str and 0 < len(v) <= 256 and v.isprintable() and v == v.strip()
                    and v.lower() != "local" and not v.startswith("<")
                    for v in (machine.agent_id, machine.device_name, machine.device_id, machine.service_group))
            and sum(m.device_id == machine.device_id or m.host.lower() == machine.host.lower()
                    for m in machines.values()) == 1 and _file(path) == raw, "ambiguous or wrong Spark binding")
    trust = _file(Path.home() / ".ssh/known_hosts")
    require(trust.strip() and _digest(trust) == doc["trust"], "SSH trust changed")
    locks = _STATE / "deploy-locks"
    lock = single_flight.lock_path_for(single_flight.device_key(machine), override=locks)
    require(lock.is_file() and lock.resolve(strict=True) == lock and lock.stat().st_nlink == 1,
            "original deploy lock unavailable")
    return Admission(machine, doc, locks, _HOME)
