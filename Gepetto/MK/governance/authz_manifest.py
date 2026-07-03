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

"""authz-Manifest loader/applier (BL-062 AP-3.5 Scope A).

The manifest (``authz_manifest.json``) is a git-tracked, durable record of the
authz *roles* — which clients must carry which of the three authz flags
(``worker`` / ``governance`` / ``registry``). It is the reconstruction source a
from-example / git-only rebuild otherwise lacks: seeds carry structure, this
carries the authz matrix for the load-bearing slots.

Contract (BL-062 AP-3.5 §4):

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

# This module lives at <repo>/Gepetto/MK/governance/authz_manifest.py; the
# tracked manifest sits beside it.
_MODULE_DIR = Path(__file__).resolve().parent
DEFAULT_MANIFEST_PATH = _MODULE_DIR / "authz_manifest.json"

_APPLY_ACTOR = "authz_manifest"

# Manifest role-key -> governance.db authz column.
_ROLE_TO_COLUMN: dict[str, str] = {
    "worker": "worker_authorized",
    "governance": "governance_authorized",
    "registry": "registry_authorized",
}

# internal_0's protected flags: may never be stripped by the manifest.
_BOOTSTRAP_PROTECTED = ("governance", "registry")
_BOOTSTRAP_CLIENT = "internal_0"


class ManifestError(ValueError):
    """Raised on a malformed manifest or a fatal (required, missing) client."""


def load_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict:
    """Load and structurally validate the authz manifest.

    Validates: top-level ``version`` (int) + ``roles`` (dict), and every role
    carrying ``required`` (bool) plus the three role booleans
    (``worker`` / ``governance`` / ``registry``). Raises ``ManifestError`` on
    any shape violation so a corrupt manifest fails loudly at load, not mid-apply.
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
        for key in _ROLE_TO_COLUMN:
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

    For each role, every one of the three flags is written through
    ``GovernanceTooling.set_authz_flag`` (the sole authz writer), except a
    strip of ``internal_0``'s ``governance`` / ``registry`` flags, which is
    refused (bootstrap-protection) and recorded as a warning.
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

    return warnings


def load_and_apply(
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    actor: str = _APPLY_ACTOR,
) -> list[str]:
    """Convenience: ``load_manifest`` then ``apply_authz_manifest``.

    Returns the applier's warnings. No CLI wiring here — the explicit apply
    command is AP-3.5c; this module is the domain primitive it will call.
    """
    manifest = load_manifest(manifest_path)
    return apply_authz_manifest(
        manifest, store=store, tooling=tooling, actor=actor
    )
