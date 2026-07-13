# ---
# Header_Standard: "V1.4"
# Title: "MK Governance authz-Manifest Loader/Applier"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.AuthzManifest"
# FilePath: "Gepetto/MK/governance/authz_manifest.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Git-durable authz role manifest (BL-062 AP-3.5) + its loader/applier.
#   Reads authz_manifest.json and applies the worker/governance/registry
#   role flags to ALREADY-EXISTING clients via GovernanceTooling. Provisioning
#   / repair input only -- never a runtime read (the gate reads the DB column),
#   never a client creator.
# DocID: "bca6510a0b0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
# DependsOn: []
# ---

"""authz-Manifest loader/applier.

The manifest (``authz_manifest.json``) is a git-tracked, durable record of the
per-client *grants* — the three authz roles (``worker`` / ``governance`` /
``registry``) plus the two auto-approval flags (``read_auto_approve`` /
``write_auto_approve``, BL-079 AP-2). It is the reconstruction source a
from-example / git-only rebuild otherwise lacks: seeds carry structure, this
carries the grant matrix for the load-bearing slots.

Contract:

  * NEVER creates clients. Roles apply only to clients that already exist in
    ``governance.db``; the loader is not a client factory (``create_client``
    stays the only creator).
  * A role for a MISSING client is fatal iff ``required`` is true; otherwise it
    is a warning and the role is skipped.
  * The manifest is authoritative for authz roles EXCEPT ``internal_0``
    bootstrap-protection: its ``governance`` / ``registry`` flags may never be
    stripped (self-lockout guard, mirrors ``deactivate_client``). A manifest
    that tries to strip them is not honoured for those two flags — the strip is
    refused and reported as a warning, the rest of the role still applies.
  * Provisioning / repair input only. This is NOT a runtime read surface — the
    access gate keeps reading the ``governance.db`` authz columns, never this
    file.
"""
from __future__ import annotations

import json
from pathlib import Path

from .store import MKStore
from .tooling import GovernanceTooling

# Tracked manifest sits beside this module.
_MODULE_DIR = Path(__file__).resolve().parent
DEFAULT_MANIFEST_PATH = _MODULE_DIR / "authz_manifest.json"

_APPLY_ACTOR = "authz_manifest"

# Manifest authz-role key -> governance.db authz column (the set_authz_flag
# whitelist domain; bootstrap-protection applies here).
_ROLE_TO_COLUMN: dict[str, str] = {
    "worker": "worker_authorized",
    "governance": "governance_authorized",
    "registry": "registry_authorized",
}

# Auto-approval grants (BL-079 AP-2): per-client GRANTS with no reconstruction
# source otherwise (create_client defaults them to 0, the apply chain never set
# them), so they belong in this durable grant document alongside the authz roles.
# Written through the dedicated set_approval setter (NOT set_authz_flag, whose
# whitelist is authz-only) and never bootstrap-protected. NOT UI data --
# visible_in_ui stays in the topology (concept ruling B).
_APPROVAL_KEYS: tuple[str, ...] = ("read_auto_approve", "write_auto_approve")

# Full per-client grant matrix (authz roles + approvals) -> columns. The plan
# reads this to cover every column apply writes; load_manifest validates it.
_GRANT_TO_COLUMN: dict[str, str] = {
    **_ROLE_TO_COLUMN,
    **{k: k for k in _APPROVAL_KEYS},
}

# internal_0's protected flags: may never be stripped by the manifest.
_BOOTSTRAP_PROTECTED = ("governance", "registry")
_BOOTSTRAP_CLIENT = "internal_0"


class ManifestError(ValueError):
    """Raised on a malformed manifest or a fatal (required, missing) client."""


def load_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict:
    """Load and structurally validate the authz manifest.

    Validates: top-level ``version`` (int) + ``roles`` (dict), and every role
    carrying ``required`` (bool) plus the five grant booleans (``worker`` /
    ``governance`` / ``registry`` / ``read_auto_approve`` / ``write_auto_approve``).
    Raises ``ManifestError`` on any shape violation so a corrupt manifest fails
    loudly at load, not mid-apply.
    """
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ManifestError(f"cannot read authz manifest at {path}: {e}") from e

    if not isinstance(raw, dict):
        raise ManifestError("authz manifest root must be a JSON object")
    if not isinstance(raw.get("version"), int):
        raise ManifestError("authz manifest 'version' must be an integer")
    roles = raw.get("roles")
    if not isinstance(roles, dict):
        raise ManifestError("authz manifest 'roles' must be an object")

    for client_id, role in roles.items():
        if not isinstance(role, dict):
            raise ManifestError(f"role for {client_id!r} must be an object")
        if not isinstance(role.get("required"), bool):
            raise ManifestError(
                f"role for {client_id!r} missing boolean 'required'"
            )
        for key in _GRANT_TO_COLUMN:
            if not isinstance(role.get(key), bool):
                raise ManifestError(
                    f"role for {client_id!r} missing boolean {key!r}"
                )
    return raw


def apply_authz_manifest(
    manifest: dict,
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    actor: str = _APPLY_ACTOR,
) -> list[str]:
    """Apply the manifest's authz roles to already-existing clients.

    Returns a list of human-readable warnings (missing optional clients,
    refused ``internal_0`` strips). Raises ``ManifestError`` on the first
    ``required`` client that is missing from ``governance.db``.

    For each role, every one of the five grant flags is written through
    ``GovernanceTooling.set_authz_flag`` (the sole grant-column writer), except a
    strip of ``internal_0``'s ``governance`` / ``registry`` flags, which is
    refused (bootstrap-protection) and recorded as a warning. Auto-approval flags
    are not bootstrap-protected -- freely set for every client.
    """
    warnings: list[str] = []
    roles: dict = manifest["roles"]

    for client_id, role in roles.items():
        if store.get_client(client_id) is None:
            if role["required"]:
                raise ManifestError(
                    f"required client {client_id!r} is missing from "
                    f"governance.db; cannot apply authz manifest"
                )
            warnings.append(
                f"optional client {client_id!r} missing; role skipped"
            )
            continue

        for role_key, column in _ROLE_TO_COLUMN.items():
            value: bool = role[role_key]
            if (
                client_id == _BOOTSTRAP_CLIENT
                and role_key in _BOOTSTRAP_PROTECTED
                and not value
            ):
                warnings.append(
                    f"refusing to strip {_BOOTSTRAP_CLIENT} {role_key!r} "
                    f"(bootstrap-protected); left enabled"
                )
                continue
            tooling.set_authz_flag(client_id, column, value, actor=actor)

        # Auto-approval grants via the dedicated setter (not authz-flag domain).
        tooling.set_approval(
            client_id,
            read=role["read_auto_approve"],
            write=role["write_auto_approve"],
            actor=actor,
        )

    return warnings


def load_and_apply(
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    actor: str = _APPLY_ACTOR,
) -> list[str]:
    """Convenience: ``load_manifest`` then ``apply_authz_manifest``.

    Returns the applier's warnings.
    """
    manifest = load_manifest(manifest_path)
    return apply_authz_manifest(
        manifest, store=store, tooling=tooling, actor=actor
    )
