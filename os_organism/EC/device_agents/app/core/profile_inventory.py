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
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import yaml

from .. import __version__
from . import agent_info, spec_loader
from .models import (
    InstalledProfile,
    ProfileInventoryIssue,
    ProfileInventoryIssueCode,
    ProfilesResponse,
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
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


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
        for asset in meta["composition"]["assets"]:
            digest = asset["manifest_sha256"]
            name = f"asset-{_hex(digest[7:])}.json"
            doc = json.loads(files[name])
            if ("sha256:" + _sha(files[name].encode()) != digest
                    or doc["mount_key"] != asset["mount_key"] or doc["kind"] != asset["kind"]):
                raise ValueError("Trial asset mismatch")
            required.add(name)
    if required != files.keys() or len({n.lower() for n in files}) != len(files):
        raise ValueError("unexpected Trial members")
    # Same path/payload framing as deploy.manifests.content_id in the isolated app.
    digest = hashlib.sha256()
    for name in sorted(files):
        for part in (name.encode(), files[name].encode()):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    if digest.hexdigest() != data["expected_launch"]:
        raise ValueError("Trial launch mismatch")
    return data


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

    def _load(self, generation):
        record = _regular(self.root / _hex(generation), 4096)
        if _sha(record) != generation:
            raise ValueError("Trial record mismatch")
        state = _document(record, {"device", "slot", "nonce", "session", "bundle"})
        if state["device"] != self.device or state["slot"] != "trial":
            raise ValueError("foreign Trial record")
        _hex(state["nonce"])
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

    def _transition(self, previous, raw, bundle):
        if previous is not None and type(previous) is not TrialSummary:
            raise ValueError("invalid prior Trial summary")
        self._check_layout()
        reservation = self.root / ".writer"
        reservation.mkdir()
        owner = _directory(reservation)

        def check_writer():
            self._check_layout()
            if not os.path.samestat(owner, _directory(reservation)):
                raise ValueError("Trial exclusion lost")

        try:
            if previous is None:
                if raw is not None or set(self.root.iterdir()) != {reservation}:
                    raise ValueError("Trial initialization requires a pristine slot")
            elif self.summary() != previous:
                raise ValueError("stale Trial generation")
            session = secrets.token_hex(32) if raw is not None else None
            record = _canonical(dict(device=self.device, slot="trial", nonce=secrets.token_hex(32),
                                     session=session, bundle=bundle))
            generation = _sha(record)
            proposed = (self._describe(generation, session, bundle, _trial_package(raw, bundle))
                        if raw is not None else TrialSummary(self.device, "trial", generation, "EMPTY", None, None))
            request = _Transition(self.device, self.root, previous, proposed, secrets.token_hex(32))
            if _authorize_trial(request) != request:
                raise PermissionError("Trial transition refused")
            if previous and previous.state == "ASSIGNED":
                observed = _trial_occupancy(request)
                if (not isinstance(observed, tuple) or len(observed) != 3 or observed[0] != request
                        or observed[1] is not True or observed[2] is not True):
                    raise PermissionError("Trial requires stopped and detached evidence")
            check_writer()
            if raw is not None:
                self._retain(raw)
            self._retain(record)
            pending = reservation / "next"
            with pending.open("xb") as handle:
                handle.write(generation.encode())
            if _regular(pending, 64) != generation.encode() or self._load(generation)[0] != proposed:
                raise ValueError("Trial staging changed")
            check_writer()
            if previous is not None and self.summary() != previous:
                raise ValueError("Trial changed before publication")
            if previous is None and os.path.lexists(self._pointer):
                raise ValueError("Trial already initialized")
            os.replace(pending, self._pointer)
            return proposed
        finally:
            check_writer()
            (reservation / "object").unlink(missing_ok=True)
            (reservation / "next").unlink(missing_ok=True)
            reservation.rmdir()
