"""
---
Header_Standard: "V1.4"
Title: "Agent Info Reader"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/core/agent_info.py"
Layer: "Core"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: >
  Builds the /info inventory from three deploy sources (release-manifest,
  profile-manifest incl. profile_bundle_id, identity file). Tolerant reads: any source absent or
  malformed yields nulls for its fields, never an exception. Read live per
  request (files change only via deploy/provisioning; matches spec_loader).
DocID: "da-agent-info-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""

import json
import logging
import os
from pathlib import Path

from .. import __version__ as AGENT_VERSION
from .models import InfoResponse

logger = logging.getLogger("spark-agent.agent_info")

PROFILE_MANIFEST_NAME = "profile-manifest.json"

# release-manifest.json sits adjacent to the app package: deployed the bundle puts
# it next to app/ (current/agent/release-manifest.json); dev it is absent. The path
# is static; only its contents change (on deploy), so we read live per request.
_RELEASE_MANIFEST = Path(__file__).resolve().parent.parent.parent / "release-manifest.json"


def _load_json(path):
    """Tolerant JSON read: missing -> None; malformed/unreadable -> None + one
    warning. Never raises, so /info cannot 500 on a bad source file."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        logger.warning("Ignoring unreadable/malformed JSON at %s: %s", path, e)
        return None


def _agent_fields() -> dict:
    data = _load_json(_RELEASE_MANIFEST) or {}
    agent = data.get("agent") or {}
    return {
        # The code always knows its own version, so fall back to __version__ when
        # the deploy manifest is absent (dev on Windows has no bundle layout).
        "agent_version": agent.get("version") or AGENT_VERSION,
        "platform": agent.get("platform"),
        "target_type": agent.get("target_type"),
        "release_id": data.get("release_id"),
    }


def _profile_fields() -> dict:
    """Identity of the profile release currently linked at profiles/current.

    Both fields come from the SAME manifest, reached through the `current`
    symlink, so a profiles-only flip moves them without a restart -- which is
    exactly what the activation probe checks. profile_bundle_id is the content
    identity (full sha256); profile_bundle_version is calendar metadata and can
    repeat across different content, so it is not usable as an identity.
    """
    empty = {"profile_bundle_version": None, "profile_bundle_id": None}
    scripts_dir = os.environ.get("OS_ORGANISM_SCRIPTS_DIR")
    if not scripts_dir:
        return empty
    data = _load_json(Path(scripts_dir).parent / PROFILE_MANIFEST_NAME) or {}
    return {
        "profile_bundle_version": data.get("bundle_version"),
        # None for a profile release built before BL-050 AP-4: the field is
        # absent there, and reporting null is honest where guessing is not.
        "profile_bundle_id": data.get("profile_bundle_id"),
    }


def _identity_fields() -> dict:
    # D-8 FENCE: identity.json is REPORTING INPUT ONLY. The agent derives NO
    # permissions/authz/trust from it, ever. Written once by bootstrap; never by
    # updates. Surfacing it here must not become a decision input anywhere.
    keys = ("client_id", "agent_id", "device_id", "device_name")
    path = os.environ.get("OS_ORGANISM_IDENTITY_FILE")
    if not path:
        return {k: None for k in keys}
    data = _load_json(path) or {}
    return {k: data.get(k) for k in keys}


def profile_bundle_id():
    """The linked profile release's content identity, or None.

    One reading, shared with `/info`: the inventory names the release it
    enumerated, and two endpoints answering differently about the same device
    at the same instant would make both unusable as evidence.
    """
    return _profile_fields()["profile_bundle_id"]


def gather_info() -> InfoResponse:
    """Assemble the three-source inventory. Nullable everywhere by construction."""
    return InfoResponse(**_agent_fields(), **_profile_fields(), **_identity_fields())
