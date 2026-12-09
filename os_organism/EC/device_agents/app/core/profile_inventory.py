"""
---
Header_Standard: "V1.4"
Title: "Profile Inventory"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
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
  the resolver uses. Read-only observation; decides nothing.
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

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import yaml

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
