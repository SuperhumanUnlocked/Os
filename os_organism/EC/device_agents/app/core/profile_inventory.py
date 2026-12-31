"""
---
Header_Standard: "V1.4"
Title: "Profile Inventory"
DocType: "Code"
CodeType: "Component"
System: "Os"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/profile_inventory.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "2 - Draft"
Status: "Active"
Summary: >
  Enumerates the Spec files this agent holds and classifies each one singly:
  an installed profile with its revision, or a closed-set issue saying why it
  is not one. Reads through the same parse and the same launch-contract check
  the resolver uses. Productive inventory is read-only. The isolated local Trial slot is internal.
DocID: "profile-inventory-152-001"
Visibility: "Visible"
Calls:
  - "os_organism.EC.DeviceAgents.Core.SpecLoader"
  - "os_organism.EC.DeviceAgents.Core.AgentInfo"
  - "os_organism.EC.DeviceAgents.Core.Models"
DependsOn:
  - "pip:pyyaml"
---
"""

import hashlib
import json
import logging
import os
import re
import secrets
import stat
import time
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import yaml

from .. import __version__
from . import agent_info, spec_loader
from .installed_assets import (
    InstalledBinding,
    VerifiedMount,
    _settings,
    check_installed_mounts,
)
from .models import (
    InstalledProfile,
    ProfileInventoryIssue,
    ProfileInventoryIssueCode,
    ProfilesResponse,
    TrialAssignment,
)

logger = logging.getLogger("spark-agent.profile_inventory")

SPEC_GLOB = "*.yaml"


@dataclass(frozen=True)
class _Candidate:
    """A file that cleared parse and the launch contract and named itself."""

    spec_file: str
    profile_id: str
    profile_revision: Optional[str]


def _revision_of(spec: Any) -> Optional[str]:
    """`metadata.profile_revision` when the Spec states a readable one.

    None covers both "states none" and "states something that is not a
    string", and the two are deliberately not distinguished: the field answers
    *can this agent name the version it holds*, and in both cases it cannot.
    Neither makes the profile any less installed, so neither is an issue —
    inventory integrity and revision verifiability are separate facts.
    Stringifying a non-string would invent a revision, which is worse than
    admitting there is none to report.
    """
    metadata = spec.get("metadata") if isinstance(spec, dict) else None
    if not isinstance(metadata, dict):
        return None
    revision = metadata.get("profile_revision")
    return revision if isinstance(revision, str) and revision else None


def _canonical_id(spec: Any) -> Optional[str]:
    """`profile.id`, the Spec's own name for itself, or None if it has none.

    Never the file stem and never an alias. The stem is where the bytes happen
    to live and an alias is a second name for one thing; an inventory keyed on
    either would report a profile under a name its own Spec does not claim.
    """
    profile = spec.get("profile") if isinstance(spec, dict) else None
    if not isinstance(profile, dict):
        return None
    canonical = profile.get("id")
    if not isinstance(canonical, str) or not canonical.strip():
        return None
    return canonical


def _classify(spec_path: Path):
    """One file -> one `_Candidate`, or one issue saying why it is not one.

    Returns `(candidate, issue)` with exactly one of the two set. The order of
    the checks is the order `/resolve` would hit them, using the same reading
    and the same `_validate_spec`: a file that cannot be read never reaches
    validation, and a file that fails validation never becomes a profile.
    """
    name = spec_path.name

    try:
        spec = spec_loader.read_spec_file(spec_path)
    except (OSError, yaml.YAMLError) as e:
        logger.warning("Spec %s is unreadable: %s", name, e)
        return None, ProfileInventoryIssue(
            code=ProfileInventoryIssueCode.SPEC_UNREADABLE, spec_file=name
        )

    try:
        spec_loader._validate_spec(spec, spec_path.stem)
    except spec_loader.SpecParseError as e:
        logger.warning("Spec %s fails the launch contract: %s", name, e)
        return None, ProfileInventoryIssue(
            code=ProfileInventoryIssueCode.SPEC_INVALID, spec_file=name
        )

    canonical = _canonical_id(spec)
    if canonical is None:
        # The launch contract does not require `profile.id`, because a direct
        # file match can launch a Spec by its stem. An INVENTORY does require
        # it: its whole vocabulary is the canonical id, so a Spec with none
        # cannot be named here. Reporting it as refused is the fail-closed
        # answer; dropping it would be the silent one.
        logger.warning("Spec %s carries no canonical profile.id", name)
        return None, ProfileInventoryIssue(
            code=ProfileInventoryIssueCode.SPEC_INVALID, spec_file=name
        )

    return _Candidate(
        spec_file=name,
        profile_id=canonical,
        profile_revision=_revision_of(spec),
    ), None


def collect_profile_inventory() -> ProfilesResponse:
    """What this agent could launch from what it holds right now.

    Enumerates `SPECS_DIR` DIRECTLY and in sorted order — never through
    `load_spec`'s alias scan, which exists to find one named profile and skips
    anything it cannot parse on the way. An enumerator that skipped would
    report a shorter list as though it were a complete one, which is the exact
    failure this endpoint exists to make impossible.

    Every file is accounted for exactly once: it is a profile, or it is an
    issue. `inventory_complete` is true only when nothing was refused, and a
    false value means absence from `profiles` proves nothing about this
    device.
    """
    specs_dir = spec_loader.SPECS_DIR
    bundle_id = agent_info.profile_bundle_id()

    try:
        if not specs_dir.is_dir():
            raise FileNotFoundError(f"not a directory: {specs_dir}")
        spec_files = sorted(specs_dir.glob(SPEC_GLOB))
    except OSError as e:
        # The directory is the thing that could not be read, so it is what the
        # issue names. Zero profiles here is not a claim that none are
        # installed -- it is the absence of any claim at all.
        logger.warning("Profile inventory unavailable at %s: %s", specs_dir, e)
        return ProfilesResponse(
            profile_bundle_id=bundle_id,
            inventory_complete=False,
            profiles=[],
            issues=[
                ProfileInventoryIssue(
                    code=ProfileInventoryIssueCode.INVENTORY_UNAVAILABLE,
                    spec_file=str(specs_dir),
                )
            ],
        )

    candidates: list[_Candidate] = []
    issues: list[ProfileInventoryIssue] = []
    for spec_path in spec_files:
        candidate, issue = _classify(spec_path)
        if issue is not None:
            issues.append(issue)
        else:
            candidates.append(candidate)

    # Two files claiming one identity: neither is reported as a profile and
    # both are reported as refused. Picking a winner would answer "installed"
    # about a profile whose content this agent cannot determine, and the pick
    # would depend on directory order -- an answer that changes with the
    # filesystem is not an answer.
    by_id: dict[str, list[_Candidate]] = {}
    for candidate in candidates:
        by_id.setdefault(candidate.profile_id, []).append(candidate)

    profiles: list[InstalledProfile] = []
    for profile_id, claimants in by_id.items():
        if len(claimants) > 1:
            logger.warning(
                "Profile id %r is claimed by %d files: %s",
                profile_id, len(claimants),
                ", ".join(sorted(c.spec_file for c in claimants)),
            )
            issues.extend(
                ProfileInventoryIssue(
                    code=ProfileInventoryIssueCode.DUPLICATE_PROFILE_ID,
                    spec_file=claimant.spec_file,
                    profile_id=profile_id,
                )
                for claimant in claimants
            )
            continue
        only = claimants[0]
        profiles.append(
            InstalledProfile(
                profile_id=only.profile_id,
                profile_revision=only.profile_revision,
            )
        )

    profiles.sort(key=lambda entry: entry.profile_id)
    issues.sort(key=lambda issue: (issue.spec_file, issue.code.value))

    return ProfilesResponse(
        profile_bundle_id=bundle_id,
        inventory_complete=not issues,
        profiles=profiles,
        issues=issues,
    )


@dataclass(frozen=True)
class TrialSummary:
    device: str
    slot: Literal["trial"]
    generation: str
    state: Literal["EMPTY", "ASSIGNED"]
    session: str | None
    bundle: str | None
    display_name: str | None = None
    expected_identity: str | None = None
    revision: str | None = None
    image: str | None = None
    observed_status: Literal["UNOBSERVED"] = "UNOBSERVED"


# Deploy publishes one private snapshot under the Device guard. Only the
# compact approval is decoded at start. The member index is deploy-only.
_ASSET_LIMIT = 32 * 1024 * 1024


def _asset_record(device, root):
    path = root / ".installed"
    try:
        path.lstat()
    except FileNotFoundError:
        return None, b"{}"
    checksum, body = _regular(path, _ASSET_LIMIT).split(b"\n", 1)
    if checksum != _sha(body).encode():
        raise ValueError("corrupt installed evidence")
    header, index = body.split(b"\n", 1)
    record = _document(header, {"device", "root", "approval", "version"})
    if (record["device"] != device or record["root"] != str(root)
            or type(record["version"]) is not int or record["version"] != 1 or not index):
        raise ValueError("foreign installed evidence")
    return record["approval"], index


def _trial_evidence(device, root):
    """Translate record failures only for start checks. Deploy needs the original error."""
    try:
        return _asset_record(device, root)[0]
    except (OSError, ValueError, RecursionError) as exc:
        raise PermissionError("Trial asset evidence refused") from exc


def _installed_entry(slot, summary, client, release):
    """A present generation entry with null assets approves a plain launch."""
    if _existing(slot.root / ".writer") is not None or _regular(slot._pointer, 64) != summary.generation.encode():
        raise PermissionError("unresolved Trial transition")
    deployment = slot._record(summary.generation)["deployment"]
    proof = _trial_evidence(slot.device, slot.root)
    target = deployment["target"]
    _hex(deployment["order"])
    if (deployment.keys() != {"target", "release", "order"}
            or target.keys() != {"device_id", "client_id"}
            or any(type(v) is not str or not v.strip() or len(v) > 256 for v in target.values())
            or target["client_id"] != client or deployment["release"] != release
            or not isinstance(proof, dict) or proof.keys() != {"target", "approvals"}
            or proof["target"] != target or not isinstance(proof["approvals"], dict)
            or len(proof["approvals"]) > 2):
        raise PermissionError("missing or foreign Trial deployment")
    entry = proof["approvals"].get(summary.generation)
    if (not isinstance(entry, dict) or entry.keys() - {"device"} != {"release", "launch", "assets"}
            or entry["release"] != release or entry["launch"] != summary.expected_identity):
        raise PermissionError("missing Trial approval")
    return target, entry


def _installed_approval(slot, summary, client, release):
    return _installed_entry(slot, summary, client, release)[1]["assets"]


def _trial_deployment(summary, root):
    if root == _AGENT / "config" / "heavy":
        slot = TrialSlot("local", root, agent_root=_AGENT / "releases", profiles_root=_PROFILES)
        try:
            return _installed_approval(slot, summary, json.loads(_installed_profiles()[3])["client_id"],
                                       json.loads(_agent_release())["agent_payload_id"])
        except PermissionError:
            return None
    return _trial_evidence(summary.device, root)


def _check_trial_assets(summary, proof, argv, spec, files, data):
    try:
        if (not isinstance(proof, dict) or proof.keys() != {
                "assignment", "upstream", "container", "argv", "launch_id", "bindings"}
                or proof["assignment"] != asdict(summary) or proof["argv"] != list(argv)):
            raise PermissionError("Trial asset evidence refused")
        upstream = tuple(proof["upstream"])
        container = proof["container"]
        composition = spec["metadata"]["composition"]
        profile = spec["profile"]
        settings = _settings(upstream, profile["image"], files[data["entry"]["spec"]], composition, container)
        if (upstream[0] != profile.get("model") or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", upstream[1])
                or _launch_digest({"launch": settings}) != _hex(proof["launch_id"])):
            raise ValueError("installed launch requires requalification")
        bindings = []
        for key, kind, digest, path, directory, roots, count in proof["bindings"]:
            name = f"asset-{_hex(digest[7:])}.json"
            if (type(directory) is not bool or type(count) is not int or count <= 0
                    or data["asset_counts"][name] != count):
                raise ValueError("conflicting Trial asset evidence")
            # The assignment pins the whole envelope. Its manifest bytes
            # have already been checked against this exact digest.
            mount = VerifiedMount(key, kind, digest, files[name], Path(path))
            bindings.append(InstalledBinding(mount, directory, tuple(map(Path, roots))))
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError) as exc:
        raise PermissionError("Trial asset evidence refused") from exc
    mounts = check_installed_mounts(bindings, composition, container)
    return tuple((mount.path.resolve(strict=True), _stamp(mount.path.stat())) for mount in mounts)


@dataclass(frozen=True)
class _Transition:
    device: str
    root: Path
    previous: TrialSummary | None
    proposed: TrialSummary
    challenge: str


def _authorize_trial(request: _Transition) -> _Transition | None:
    """Independent approval of this exact transition and deploy-built digest."""
    return None


def _trial_occupancy(request: _Transition):
    """Only a fresh, matching (request, stopped, detached) observation suffices."""
    return None


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _document(raw, keys):
    value = json.loads(raw)
    if not isinstance(value, dict) or value.keys() != keys or raw != _canonical(value):
        raise ValueError("ambiguous Trial document")
    return value


def _hex(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
        raise ValueError("invalid Trial digest")
    return value


def _regular(path, limit):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("unsafe Trial file")
    with path.open("rb") as handle:
        if not os.path.samestat(info, os.fstat(handle.fileno())):
            raise ValueError("substituted Trial file")
        raw = handle.read(limit + 1)
    if len(raw) != info.st_size or not os.path.samestat(info, path.lstat()):
        raise ValueError("changed Trial file")
    return raw


def _trial_package(raw, bundle):
    # The approved whole-envelope hash pins the deploy validator's exact
    # result, including the AP-4 documents. Never reopen a named member.
    if type(raw) is not bytes or len(raw) > 32 * 1024 * 1024 or _sha(raw) != _hex(bundle):
        raise ValueError("Trial bundle mismatch")
    data = _document(raw, {"entry", "files", "expected_launch", "image", "revision", "floor"})
    floor = data["floor"]
    if (not re.fullmatch(r"\d+\.\d+\.\d+", floor)
            or not (1, 0, 14) <= tuple(map(int, floor.split("."))) <= tuple(map(int, __version__.split(".")))):
        raise ValueError("unsupported Trial Agent floor")
    entry, files = data["entry"], data["files"]
    if (entry.keys() != {"profile_id", "spec", "start_script", "stop_script", "config"}
            or any(not re.fullmatch(r"[A-Za-z0-9_.-]+", n) or not text.strip() for n, text in files.items())):
        raise ValueError("invalid Trial entries")
    spec = spec_loader._validate_spec(yaml.safe_load(files[entry["spec"]]), entry["profile_id"])
    profile, meta = spec["profile"], spec["metadata"]
    family = {"vllm": "vllm", "tensorrt": "trt"}[profile["runtime"]]
    container = spec["qualified"]["container_name"]
    if (profile["id"] != entry["profile_id"] or not profile["id"].strip()
            or profile["image"] != data["image"] or not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", data["image"])
            or meta["profile_revision"] != _hex(data["revision"])
            or entry["start_script"] != spec["exec_template"]["script_name"]
            or entry["start_script"] != container + "_start.sh" or entry["stop_script"] != family + "_stop.sh"
            or entry["config"] != (container + ".llmargs.yaml" if family == "trt" else None)):
        raise ValueError("Trial Spec mismatch")
    required = {entry["spec"], entry["start_script"], entry["stop_script"]}
    if entry["config"]:
        required.add(entry["config"])
    if "composition" in meta:
        if (family != "vllm" or meta.get("activation") != "refused_pending_device_admission"
                or "COMPOSED_LAUNCH_NOT_ADMITTED" not in files[entry["start_script"]]
                or not meta["composition"]["assets"]):
            raise ValueError("unguarded Trial composition")
        required.add("COMPOSITION_PREVIEW.txt")
        # Retain counts from the existing envelope decode, never enumerate
        # payload members at start. This field is local to the decoded copy.
        data["asset_counts"] = {}
        for asset in meta["composition"]["assets"]:
            digest = asset["manifest_sha256"]
            name = f"asset-{_hex(digest[7:])}.json"
            doc = json.loads(files[name])
            if ("sha256:" + _sha(files[name].encode()) != digest
                    or doc["mount_key"] != asset["mount_key"] or doc["kind"] != asset["kind"]):
                raise ValueError("Trial asset mismatch")
            data["asset_counts"][name] = len(doc["members"])
            required.add(name)
    if required != files.keys() or len({n.lower() for n in files}) != len(files):
        raise ValueError("unexpected Trial members")
    # Same path/payload framing as deploy.manifests.content_id in the isolated app.
    if _launch_digest({name: text.encode() for name, text in files.items()}) != data["expected_launch"]:
        raise ValueError("Trial launch mismatch")
    return data


def _launch_digest(files):
    digest = hashlib.sha256()
    for name in sorted(files):
        for part in (name.encode(), files[name]):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def _directory(path):
    if not path.is_absolute() or ".." in path.parts or path.drive.startswith("\\"):
        raise ValueError("unsafe Trial root")
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("linked Trial root")
    if path.resolve(strict=True).parts != path.parts:
        raise ValueError("aliased Trial root")
    return info


@dataclass(frozen=True)
class _Survey:
    device: str
    root: Path
    challenge: str


@dataclass(frozen=True)
class _Occupancy:
    survey: _Survey
    complete: bool
    active: bool
    conflicting: bool
    restartable: bool


def _observe_device(survey: _Survey) -> _Occupancy | None:
    """The approved local Device and lock own this one synchronous reading."""
    from ..platform.linux.container_inspector import observe_heavy

    flags = observe_heavy()
    if flags is None:
        return None
    return _Occupancy(survey, True, *flags)


class HeavyRefusal(PermissionError):
    """Only fixed admission categories may cross the HTTP boundary."""


class OccupancyUnresolved(HeavyRefusal):
    """Evidence is insufficient to determine whether a conflict exists."""


@contextmanager
def _locked(path, layout, mode='a+b'):
    with path.open(mode) as handle:
        if os.fstat(handle.fileno()).st_size:
            raise ValueError("invalid Device lock")
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise FileExistsError("Device writer unavailable") from exc

        def check():
            layout()
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or not os.path.samestat(info, os.fstat(handle.fileno()))):
                raise ValueError("Device exclusion lost")

        check.fd = handle.fileno()
        check()
        yield check
        check()


@dataclass
class _Publication:
    deployment: dict
    snapshot: bytes | None = None
    deadline: float = 0

    def verify(self, slot, proposed):
        if self.snapshot is not None:
            if _regular(slot.root / ".installed", _ASSET_LIMIT) != self.snapshot:
                raise ValueError("changed installed approval")
        elif proposed.session:
            raise PermissionError("missing installed approval")
        if time.monotonic() > self.deadline:
            raise PermissionError("expired Trial authority")


class TrialSlot:
    """One private local root per device, outside both production trees.

    Only candidate_current commits a transition. Old immutable records and
    bundles survive. A stranded writer reservation requires operator recovery.
    """

    def __init__(self, device: str, root: Path, *, agent_root: Path, profiles_root: Path):
        if not device.strip():
            raise ValueError("missing Trial device")
        self.device, self.root = device, root
        self._roots = root, agent_root, profiles_root
        self._layout = tuple(_directory(p) for p in self._roots)
        if any(root.is_relative_to(p) or p.is_relative_to(root) for p in self._roots[1:]):
            raise ValueError("Trial overlaps production")
        self._pointer = root / "candidate_current"

    def _check_layout(self):
        for path, info in zip(self._roots, self._layout, strict=True):
            if not os.path.samestat(info, _directory(path)):
                raise ValueError("Trial root changed")

    def _installed_index(self):
        if self.root == _AGENT / "config" / "heavy":
            raise PermissionError("installed approval requires an atomic Trial transition")
        return json.loads(_asset_record(self.device, self.root)[1])

    def _record(self, generation):
        record = _regular(self.root / _hex(generation), 4096)
        if _sha(record) != generation:
            raise ValueError("Trial record mismatch")
        keys = {"device", "slot", "nonce", "session", "bundle"}
        if "deployment" in json.loads(record):
            keys.add("deployment")
        state = _document(record, keys)
        if state["device"] != self.device or state["slot"] != "trial":
            raise ValueError("foreign Trial record")
        _hex(state["nonce"])
        return state

    def _load(self, generation):
        state = self._record(generation)
        session, bundle = state["session"], state["bundle"]
        if session is None and bundle is None:
            return TrialSummary(self.device, "trial", generation, "EMPTY", None, None), None
        _hex(session)
        raw = _regular(self.root / _hex(bundle), 32 * 1024 * 1024)
        data = _trial_package(raw, bundle)
        return self._describe(generation, session, bundle, data), data

    def _describe(self, generation, session, bundle, data):
        return TrialSummary(self.device, "trial", generation, "ASSIGNED", session, bundle,
                            data["entry"]["profile_id"], data["expected_launch"],
                            data["revision"], data["image"])

    def _snapshot(self):
        self._check_layout()
        pointer = _regular(self._pointer, 64)
        result = self._load(pointer.decode("ascii"))
        if pointer != _regular(self._pointer, 64):
            raise ValueError("Trial changed during lookup")
        self._check_layout()
        return result

    def summary(self) -> TrialSummary:
        return self._snapshot()[0]

    def lookup(self, *, session: str, bundle: str, profile_id: str, script: str | None = None) -> bytes:
        summary, data = self._snapshot()
        if (data is None or session != summary.session or bundle != summary.bundle
                or profile_id != summary.display_name):
            raise ValueError("stale or foreign Trial lookup")
        entry = data["entry"]
        if script is not None and script not in (entry["start_script"], entry["stop_script"]):
            raise ValueError("unknown Trial script")
        return data["files"][entry["spec"] if script is None else script].encode()

    def _productive(self, intent):
        profiles = self._roots[2]
        current = profiles / "current"
        root = current.resolve(strict=True)
        if (not root.is_relative_to(profiles) or spec_loader.SPECS_DIR != current / "specs"
                or agent_info.profile_bundle_id() != intent.bundle):
            raise ValueError("wrong productive layout")
        manifest = json.loads(_regular(root / "profile-manifest.json", 1024 * 1024))
        if manifest["profile_bundle_id"] != intent.bundle:
            raise ValueError("stale productive manifest")
        (entry,) = (e for e in manifest["entries"] if e["profile_id"] == intent.profile)
        if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", entry[key]) for key in ("spec", "start_script")):
            raise ValueError("unsafe productive entry")
        # Only small generated launch material. Never traverse model or mount trees.
        files = {}
        remaining = 4 * 1024 * 1024
        for kind in ("specs", "scripts"):
            directory = root / kind
            _directory(directory)
            for path in directory.iterdir():
                if (path.name in files or not path.name.endswith(".yaml" if kind == "specs" else (".sh", ".llmargs.yaml"))
                        or len(files) >= 128):
                    raise ValueError("unexpected productive member")
                files[path.name] = _regular(path, remaining)
                remaining -= len(files[path.name])
        if (_launch_digest(files) != intent.bundle or current.resolve(strict=True) != root
                or not (root / "specs" / entry["spec"]).is_file()
                or not (root / "scripts" / entry["start_script"]).is_file()):
            raise ValueError("productive launch changed")
        return entry, files

    def _launch_material(self, intent, check_command):
        summary, data = self._snapshot()
        if intent.namespace == "trial" and data is not None and intent.session == summary.session:
            if intent.bundle != summary.bundle or intent.profile != summary.display_name:
                raise ValueError("foreign Trial")
            entry = data["entry"]
            files = {name: text.encode() for name, text in data["files"].items()}
        elif intent.namespace == "productive" and intent.session is None:
            entry, files = self._productive(intent)
        else:
            raise ValueError("unknown or stale namespace")

        spec = spec_loader._validate_spec(yaml.safe_load(files[entry["spec"]]), intent.profile)
        meta = spec["metadata"]
        script = entry["start_script"]
        body = files[script]
        image = spec["profile"]["image"]
        composed_trial = intent.namespace == "trial" and "composition" in meta
        if not composed_trial and ("composition" in meta or "activation" in meta
                                   or "COMPOSITION_PREVIEW.txt" in files or b"COMPOSED_LAUNCH_NOT_ADMITTED" in body):
            raise PermissionError("preview refused")
        if (_canonical_id(spec) != intent.profile or _hex(meta["profile_revision"]) != intent.revision
                or not re.fullmatch(r"[^@\s]+@sha256:[0-9a-f]{64}", image)
                or not re.fullmatch(r"[A-Za-z0-9_.-]+_start\.sh", script)
                or script != spec["qualified"]["container_name"] + "_start.sh" or not body.strip()):
            raise ValueError("wrong Heavy identity")
        runtime = spec["profile"]["runtime"]
        config = entry["config"]
        expected = spec["qualified"]["container_name"] + ".llmargs.yaml" if runtime == "tensorrt" else None
        if runtime not in ("vllm", "tensorrt") or config != expected:
            raise ValueError("wrong Heavy runtime configuration")
        check_command(intent, spec, script)
        if composed_trial:
            _check_trial_assets(summary, _trial_deployment(summary, self.root), intent.argv, spec, files, data)
            raise PermissionError("preview refused")
        return spec, image, script, body, files[config] if config else None

    def _retain(self, raw):
        name = _sha(raw)
        path = self.root / name
        if not os.path.lexists(path):
            staged = self.root / ".writer" / "object"
            with staged.open("xb") as handle:
                handle.write(raw)
            if _regular(staged, len(raw)) != raw:
                raise ValueError("incomplete Trial object")
            staged.rename(path)
        if _regular(path, len(raw)) != raw:
            raise ValueError("corrupt retained Trial object")
        return name

    def initialize(self):
        return self._transition(None, None, None)

    def assign(self, previous: TrialSummary, raw: bytes, *, bundle: str):
        if raw is None or previous is None:
            raise ValueError("expected Trial bundle and prior state")
        return self._transition(previous, raw, bundle)

    def clear(self, previous: TrialSummary):
        if previous.state != "ASSIGNED":
            raise ValueError("no assigned Trial")
        return self._transition(previous, None, None)

    @contextmanager
    def _exclusive(self):
        """Installed Trial writers share the lock retained by service clients."""
        if self.root != _AGENT / "config" / "heavy":
            with self._guard() as check:
                yield check
            return

        with _activation() as active, self._guard() as guarded:
            def check():
                active()
                guarded()

            check()
            yield check

    @contextmanager
    def _guard(self):
        self._check_layout()
        path = self.root / ".guard"
        with _locked(path, self._check_layout) as check:
            yield check

    def _require_free(self, check):
        survey = _Survey(self.device, self.root, secrets.token_hex(32))
        proof = _observe_device(survey)
        if (type(proof) is not _Occupancy or proof.survey != survey or proof.complete is not True
                or any(type(flag) is not bool for flag in (proof.active, proof.conflicting, proof.restartable))):
            raise OccupancyUnresolved("Heavy occupancy unresolved")
        if proof.restartable:
            raise HeavyRefusal("Heavy restart possible")
        if proof.conflicting:
            raise HeavyRefusal("Potential Heavy conflict")
        if proof.active:
            raise HeavyRefusal("Heavy active")
        check()

    def _transition(self, previous, raw, bundle):
        with self._exclusive() as check:
            with self._stage(previous, raw, bundle, check) as (request, _, _check):
                if _authorize_trial(request) != request:
                    raise PermissionError("Trial transition refused")
                if previous and previous.state == "ASSIGNED":
                    observed = _trial_occupancy(request)
                    if (not isinstance(observed, tuple) or len(observed) != 3 or observed[0] != request
                            or observed[1] is not True or observed[2] is not True):
                        raise PermissionError("Trial requires stopped and detached evidence")
            return request.proposed

    @contextmanager
    def _stage(self, previous, raw, bundle, check, *, publication=None):
        """Caller holds both installed locks. Normal exit commits only after revalidation."""

        if previous is not None and type(previous) is not TrialSummary:
            raise ValueError("invalid prior Trial summary")
        self._check_layout()
        reservation = self.root / ".writer"
        reservation.mkdir()
        owner = _directory(reservation)

        def check_writer():
            check()
            if not os.path.samestat(owner, _directory(reservation)):
                raise ValueError("Trial exclusion lost")

        try:
            if previous is None:
                if publication and _existing(self.root / ".installed"):
                    proof, _ = _asset_record(self.device, self.root)
                    if not proof or proof["target"] != publication.deployment["target"]:
                        raise PermissionError("foreign productive target")
                if raw is not None or not _empty_slot(self.root, initializing=True):
                    raise ValueError("Trial initialization requires a pristine slot")
            elif self.summary() != previous:
                raise ValueError("stale Trial generation")
            session = secrets.token_hex(32) if raw is not None else None
            state = dict(device=self.device, slot="trial", nonce=secrets.token_hex(32),
                         session=session, bundle=bundle)
            if publication is not None:
                state["deployment"] = publication.deployment
            record = _canonical(state)
            generation = _sha(record)
            data = _trial_package(raw, bundle) if raw is not None else None
            proposed = (self._describe(generation, session, bundle, data)
                        if raw is not None else TrialSummary(self.device, "trial", generation, "EMPTY", None, None))
            request = _Transition(self.device, self.root, previous, proposed, secrets.token_hex(32))
            yield request, data, check_writer
            check_writer()
            if publication is not None and previous is None:
                self._require_free(check_writer)
                if not _empty_slot(self.root, initializing=True):
                    raise ValueError("Trial initialization requires a pristine slot")
                publication.verify(self, proposed)
            if raw is not None:
                self._retain(raw)
            self._retain(record)
            pending = reservation / "next"
            with pending.open("xb") as handle:
                handle.write(generation.encode())
            if _regular(pending, 64) != generation.encode() or self._load(generation)[0] != proposed:
                raise ValueError("Trial staging changed")
            if publication is not None and previous is not None:
                self._require_free(check_writer)
            check_writer()
            if previous is not None and self.summary() != previous:
                raise ValueError("Trial changed before publication")
            if previous is None and os.path.lexists(self._pointer):
                raise ValueError("Trial already initialized")
            check_writer()
            if publication is not None:
                publication.verify(self, proposed)
            os.replace(pending, self._pointer)
            if self.summary() != proposed:
                raise ValueError("Trial commit readback failed")
        finally:
            check_writer()
            (reservation / "object").unlink(missing_ok=True)
            (reservation / "next").unlink(missing_ok=True)
            reservation.rmdir()


# R1 deployment boundary from the dgx_spark service layout. This is a local
# scope, never a claim about the MainHost's external Device ID.
_DEV_ROOT = Path("/opt/os_organism-dev")
DEVELOPMENT = Path(__file__).resolve().is_relative_to(_DEV_ROOT)
_LAYOUT = _DEV_ROOT if DEVELOPMENT else Path("/opt/os_organism")
_AGENT = _LAYOUT / "device-agent"
_PROFILES = _LAYOUT / "profiles"


def _unique(items):
    result = dict(items)
    if len(items) != len(result):
        raise ValueError("ambiguous installed manifest")
    return result


def _current(base):
    link = base / "current"
    target = link.resolve(strict=True)
    if (not (link.is_symlink() or link.is_junction()) or target.parent != base / "releases"
            or (link.is_symlink() and link.readlink() != target)):
        raise ValueError("invalid activation link")
    _directory(target)
    return target


def _manifest(root, filename, files):
    raw = _regular(root / filename, 1024 * 1024)
    return _check_manifest(raw, files)


def _check_manifest(raw, files):
    manifest = json.loads(raw, object_pairs_hook=_unique)
    hashes = {path: _sha(data) for path, data in files.items()}
    if manifest["files"] != [{"path": path, "sha256": hashes[path]} for path in sorted(files)]:
        raise ValueError("installed hashes changed")
    return manifest, hashes, raw


def _agent_release():
    root = _current(_AGENT)
    if agent_info._RELEASE_MANIFEST != root / "release-manifest.json":
        raise ValueError("inactive Agent")
    files = {name: _regular(root / name, 8 << 20) for name in ("pyproject.toml", "uv.lock", ".python-version")}
    todo = [root / "app"]
    while todo:
        directory = todo.pop()
        _directory(directory)
        for path in directory.iterdir():
            if path.is_dir():
                if path.name != "__pycache__":
                    todo.append(path)
            else:
                files[path.relative_to(root).as_posix()] = _regular(path, 4 << 20)
    release, hashes, raw = _manifest(root, "release-manifest.json", files)
    digest = _launch_digest({name: value.encode() for name, value in hashes.items()})
    if (release["agent_payload_id"] != digest or release["release_id"] != root.name
            or root.name != f"agent-{__version__}-{digest[:12]}"
            or release["agent"] != dict(version=__version__, platform="linux", target_type="dgx_spark")):
        raise ValueError("unverified Agent payload")
    return raw


def _installed_profiles():
    root = _current(_PROFILES)
    current = _PROFILES / "current"
    if (spec_loader.SPECS_DIR != current / "specs"
            or os.getenv("OS_ORGANISM_SPECS_DIR") != str(current / "specs")
            or os.getenv("OS_ORGANISM_SCRIPTS_DIR") != str(current / "scripts")
            or not root.is_dir()):
        raise ValueError("wrong deployed roots")
    return _profile_bundle(root)


def _profile_bundle(root):
    _directory(root)
    if {p.name for p in root.iterdir()} != {"scripts", "specs", "profile-manifest.json"}:
        raise ValueError("wrong deployed roots")
    members, flat = {}, {}
    remaining = 4 << 20
    for kind in ("specs", "scripts"):
        _directory(root / kind)
        for path in (root / kind).iterdir():
            if (path.name in flat or len(flat) >= 128 or not re.fullmatch(r"[A-Za-z0-9_.-]+", path.name)):
                raise ValueError("ambiguous installed release")
            data = _regular(path, remaining)
            remaining -= len(data)
            members[f"{kind}/{path.name}"] = flat[path.name] = data
    return _checked_bundle(root, members, flat, _regular(root / "profile-manifest.json", 1024 * 1024))


def _checked_bundle(root, members, flat, raw):
    from . import _productive

    manifest, _, raw = _check_manifest(raw, members)
    floor = manifest["min_agent_version"]
    if (root.name != _launch_digest(flat) or manifest["profile_bundle_id"] != root.name
            or not re.fullmatch(r"\d+\.\d+\.\d+", floor)
            or floor != __version__):
        raise ValueError("wrong productive bundle")
    _productive.validate(flat)
    expected, names, scripts = [], set(), set()
    for key, data in members.items():
        if not key.startswith("specs/"):
            continue
        name = key.removeprefix("specs/")
        if name.endswith(".json"):
            continue
        profile = name.removesuffix(".yaml")
        spec = spec_loader._validate_spec(yaml.safe_load(data), profile)
        container = spec["qualified"]["container_name"]
        family = {"vllm": "vllm", "tensorrt": "trt"}[spec["profile"]["runtime"]]
        start, stop = container + "_start.sh", family + "_stop.sh"
        config = container + ".llmargs.yaml" if family == "trt" else None
        if (container in names or _canonical_id(spec) != profile or name != profile + ".yaml"
                or not re.fullmatch(family + r"_[A-Za-z0-9_.-]+", container)
                or spec["exec_template"]["script_name"] != start or "composition" in spec
                or b"COMPOSED_LAUNCH_NOT_ADMITTED" in flat[start]):
            raise ValueError("unsafe productive entry")
        _hex(spec["metadata"]["profile_revision"])
        names.add(container)
        scripts.update([start, stop])
        if config:
            scripts.add(config)
        expected.append(dict(profile_id=profile, spec=name, start_script=start, stop_script=stop, config=config))
    if (sorted(expected, key=lambda e: e["profile_id"]) != manifest["entries"]
            or {k for k in members if k.startswith("scripts/")} != {"scripts/" + s for s in scripts}
            or any(not flat[s].strip() for s in scripts)):
        raise ValueError("stale productive pairing")
    return root, expected, flat, raw


def _existing(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size)


def _empty_slot(root, *, initializing=False):
    names = {p.name for p in root.iterdir()} - {".guard"}
    if initializing:
        names.discard(".writer")
    if not names:
        return True
    if not names <= {".installed", ".weights", ".productive"}:
        return False
    proof, _ = _asset_record("local", root)
    return bool(proof and proof["approvals"] == {})


def _read_trial(root, guarded):
    """Only the current generation is authoritative. Never walk retained bundles."""
    config = _stamp(_directory(root.parent))
    if _existing(root) is None:
        return (config,), TrialAssignment(state="EMPTY")
    stamp = (config, _stamp(_directory(root)))
    if (_existing(root / ".writer") is not None
            or (_existing(root / ".guard") is not None) != guarded):
        raise ValueError("unstable slot")
    pointer = _existing(root / "candidate_current")
    if pointer is None:
        if not _empty_slot(root):
            raise ValueError("partial slot")
        return stamp, TrialAssignment(state="EMPTY")
    if not guarded:
        raise ValueError("missing slot guard")
    summary = TrialSlot("local", root, agent_root=_AGENT / "releases", profiles_root=_PROFILES).summary()
    return (*stamp, _stamp(pointer), summary.generation), TrialAssignment(
        state=summary.state, session_id=summary.session, bundle_id=summary.bundle,
        profile_id=summary.display_name, profile_revision=summary.revision,
        expected_launch=summary.expected_identity)


def _read_lock(stack, path, layout):
    # Refuse links and special files before opening, including blocking FIFOs.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size:
        raise ValueError("unsafe lock")
    check = stack.enter_context(_locked(path, layout, "rb"))

    def verify():
        check()
        if _stamp(info) != _stamp(os.fstat(check.fd)):
            raise ValueError("changed lock")

    verify()
    stack.callback(verify)


@contextmanager
def state_read():
    """Activation excludes first creation even where there is no guard yet."""
    with ExitStack() as locks:
        _directory(_AGENT)
        _read_lock(locks, _AGENT / ".deploy.lock", lambda: _directory(_AGENT))
        root = _AGENT / "config" / "heavy"
        try:
            _directory(root.parent)
            if _existing(root) is not None:
                _directory(root)
            guard = root / ".guard"
            guarded = _existing(guard) is not None
            if guarded:
                _read_lock(locks, guard, lambda: _directory(root))
            before = _read_trial(root, guarded)
        except FileExistsError:
            raise
        except Exception:
            # An unreadable assignment must not erase physical evidence.
            before = None

        def finish():
            if before is not None and before == _read_trial(root, guarded):
                return before[1]
            return TrialAssignment()

        yield finish


@contextmanager
def dispatch_guard():
    """Production writers cannot enter during the supervisor's HTTP readback."""
    if DEVELOPMENT or os.name == "nt":
        yield
        return
    import fcntl

    fd = os.open(_AGENT.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise FileExistsError("Device transition active") from exc
        yield
    finally:
        os.close(fd)


@contextmanager
def _activation():
    _directory(_AGENT)
    with _locked(_AGENT / ".deploy.lock", lambda: _directory(_AGENT), "r+b") as active:
        yield active


@contextmanager
def _deployment():
    with _activation() as active:
        release = _agent_release(), _installed_profiles()
        state = _AGENT / "config" / "heavy"
        _directory(state.parent)
        state.mkdir(mode=0o700, exist_ok=True)
        slot = TrialSlot("local", state, agent_root=_AGENT / "releases", profiles_root=_PROFILES)
        with slot._guard() as locked:
            def check():
                active()
                locked()
                if release != (_agent_release(), _installed_profiles()):
                    raise PermissionError("activation changed")

            check.agent_manifest = release[0]
            check.activation_fd = active.fd
            check.pass_fds = (active.fd, locked.fd)
            check()
            yield slot, release[1], check
