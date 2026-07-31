# ---
# Header_Standard: "V1.4"
# Title: "Campaign Launch Artifact Root"
# DocType: "Code"
# CodeType: "Module"
# System: "E3"
# Component: "Gepetto.E3.LLMAC.Campaign"
# FilePath: "Gepetto/E3/llmac/campaign/artifacts.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-07-31"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Where a window's launch artifacts are staged, published and quarantined. Config-owned
#   root with an ENV override, the same resolution shape the evidence and harvest roots use;
#   no default location and no path baked into code.
# Version: "0.1.0"
# DocID: "e3-llmac-campaign-artifacts-001"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---

"""Three directories, and the difference between them is the whole safety property.

`published/` is the ONLY start-eligible location. `.staging-<command_id>/` is a sibling of it
so the publish is an `os.replace` on one volume -- the same reason `evidence.py` keeps its temp
names beside their targets. `quarantine/` sits OUTSIDE the published path, so a quarantined
window cannot be reached by anything that walks what is startable.
"""

from __future__ import annotations

import os
from pathlib import Path

ARTIFACT_ROOT_ENV_KEY = "GEPETTO_LLMAC_LAUNCH_ARTIFACT_ROOT"
ARTIFACT_ROOT_CONFIG_PATH = "paths.llmac_launch_artifact_root"

PUBLISHED_DIR = "published"
QUARANTINE_DIR = "quarantine"
# Sibling of the target, per the evidence/backup idiom: os.replace is atomic on one volume.
STAGING_PREFIX = ".staging-"

LAYOUT_DIRS = (PUBLISHED_DIR, QUARANTINE_DIR)


class ArtifactRootError(RuntimeError):
    """The launch artifact root is missing, relative, or carries traversal."""


def _from_config(config: dict | None) -> str | None:
    if not isinstance(config, dict):
        return None
    node: object = config
    for part in ARTIFACT_ROOT_CONFIG_PATH.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node if isinstance(node, str) and node.strip() else None


def resolve_artifact_root(config: dict | None = None, env: dict | None = None) -> Path:
    """Config layer first, then the ENV key; absent is a startup error, never a default."""
    env = os.environ if env is None else env
    raw = _from_config(config)
    if raw is None:
        candidate = env.get(ARTIFACT_ROOT_ENV_KEY)
        raw = candidate if isinstance(candidate, str) and candidate.strip() else None
    if raw is None:
        raise ArtifactRootError(
            f"Launch artifact root is not configured. Set {ARTIFACT_ROOT_ENV_KEY} to an "
            f"absolute path (or {ARTIFACT_ROOT_CONFIG_PATH} in the config layer). "
            f"There is no default location."
        )
    path = Path(raw)
    if not path.is_absolute():
        raise ArtifactRootError(
            f"{ARTIFACT_ROOT_ENV_KEY} must be an absolute path, got relative: {raw!r}"
        )
    normalized = Path(os.path.normpath(str(path)))
    if any(part == ".." for part in normalized.parts):
        raise ArtifactRootError(
            f"{ARTIFACT_ROOT_ENV_KEY} must not contain traversal segments: {raw!r}"
        )
    return normalized


def ensure_layout(root: Path) -> Path:
    root = Path(root)
    for name in LAYOUT_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    return root


def published_path(root: Path, command_id: str) -> Path:
    return Path(root) / PUBLISHED_DIR / command_id


def staging_path(root: Path, command_id: str) -> Path:
    """A sibling of the published target, never a child of it: a half-written window must not
    be reachable by anything walking the start-eligible tree."""
    return Path(root) / PUBLISHED_DIR / f"{STAGING_PREFIX}{command_id}"


def quarantine_path(root: Path, command_id: str) -> Path:
    return Path(root) / QUARANTINE_DIR / command_id
