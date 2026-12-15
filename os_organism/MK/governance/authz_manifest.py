"""authz-Manifest loader/applier.

The manifest (``authz_manifest.json``) is a git-tracked, durable record of the
per-client *grants* — the three authz roles (``worker`` / ``governance`` /
``registry``) plus the capability grants ``grants`` (``{cluster: {kind:
mode}}``, BL-165 D2; replaces the BL-079 auto-approval flags). It is the
reconstruction source a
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
  * Capability grants are provisioning intent, never runtime truth (F165-01,
    PL ruling R4): they are written only to the caller's ``grant_targets`` --
    by default the roles whose client is absent or reserved when the run
    starts (``classify_grant_slots`` + ``select_grant_targets``). An occupied
    client keeps its operator-granted runtime grants unless the operator asks
    for an explicit reset.
  * A system cluster (``system_permissions``) is policy, never manifest intent:
    a role granting one is refused (``SystemClusterRefused``) before any write
    by ``apply_authz_manifest`` and by the topology plan. ``load_manifest``
    itself still accepts such a role, because it also reads the manifests of
    other trees (release handoff), whose history may carry one. A stored entry
    of a system cluster is never revoked or rewritten here: apply only sets the
    entries the manifest names.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Set
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Optional, cast

from .identity import BOOTSTRAP_CLIENT as _BOOTSTRAP_CLIENT
from .identity import governance_holder, protected_authority
from .models import GrantsParseError, grants_to_json, parse_grants
from .store import MKStore
from .tooling import GovernanceTooling, refuse_system_cluster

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

# Capability grants (BL-165 D2): ``roles.<slot>.grants`` = ``{cluster: {kind:
# mode}}``, the same shape as ``clients.grants``. Written entry by entry through
# ``GovernanceTooling.set_grant`` (NOT set_authz_flag, whose whitelist is
# authz-only); re-moding is never bootstrap-protected. NOT UI data --
# visible_in_ui stays in the topology (concept ruling B).
_GRANTS_KEY = "grants"

class ManifestError(ValueError):
    """Raised on a malformed manifest or a fatal (required, missing) client."""


def load_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict:
    """Load and structurally validate the authz manifest.

    Validates: top-level ``version`` (int) + ``roles`` (dict), and every role
    carrying ``required`` (bool), the three role booleans (``worker`` /
    ``governance`` / ``registry``) and a ``grants`` object of the
    ``clients.grants`` shape (``models.parse_grants`` rules: non-empty IDs,
    ``GrantMode`` values).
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
        validate_role(client_id, role)
    return raw


def validate_role(client_id: str, role: object) -> None:
    """The shape rule of one manifest role (the per-role part of ``load_manifest``).

    ``required`` and the three role keys are booleans; ``grants`` has the
    ``clients.grants`` shape. Raises ``ManifestError`` naming the client.
    """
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
    _validate_holder(client_id, role)
    try:
        parse_grants(json.dumps(role.get(_GRANTS_KEY)))
    except GrantsParseError as e:
        raise ManifestError(
            f"role for {client_id!r} has invalid {_GRANTS_KEY!r}: {e}"
        ) from e


def _validate_holder(client_id: str, role: Mapping[str, object]) -> None:
    if role.get("governance") and not governance_holder(client_id):
        raise ManifestError(f"only internal_0 may hold governance authority, got {client_id!r}")


def refuse_system_grants(manifest: Mapping[str, object], *, operation: str) -> None:
    """Preflight even unvalidated role dictionaries for Governance exclusivity.
    Raise ``SystemClusterRefused`` for the first role grant of a system
    cluster (manifest order); reads and writes nothing. A role without
    ``grants`` (an unvalidated caller dict) grants nothing."""
    for client_id, role in cast(Mapping[str, Mapping[str, object]], manifest["roles"]).items():
        _validate_holder(client_id, role)
        for cluster in cast(Mapping[str, object], role.get(_GRANTS_KEY) or {}):
            refuse_system_cluster(cluster, operation=operation)


def role_columns(role: Mapping[str, object]) -> dict[str, bool]:
    """The authz column values a valid ``role`` declares (the C2 expectation:
    ``consistency_checks.RequiredRowCheck`` compares each column to it)."""
    return {column: bool(role[role_key]) for role_key, column in _ROLE_TO_COLUMN.items()}


def is_bootstrap_protected(client_id: str, role_key: str) -> bool:
    """True iff the manifest may never strip this role flag of this client."""
    return protected_authority(client_id, _ROLE_TO_COLUMN.get(role_key, ""))


class SlotState(Enum):
    """Occupancy of a manifest role's client at the start of a provisioning run."""

    ABSENT = "absent"      # no clients row
    RESERVED = "reserved"  # row with display_name NULL (unoccupied slot)
    OCCUPIED = "occupied"  # row with a display_name


@dataclass(frozen=True)
class GrantSlot:
    """One manifest role's client as found before any write: its state and, for
    an existing row, its grants as canonical text (``None`` when absent)."""

    client_id: str
    state: SlotState
    grants_text: Optional[str]


def classify_grant_slots(manifest: dict, store: MKStore) -> dict[str, GrantSlot]:
    """Classify every manifest role's client (read-only, manifest order).

    Callers run this BEFORE any write of the provisioning run: a slot that the
    run itself creates or names is still a target, because occupancy is decided
    on the state the operator left behind.
    """
    slots: dict[str, GrantSlot] = {}
    for client_id in manifest["roles"]:
        client = store.get_client(client_id)
        if client is None:
            slots[client_id] = GrantSlot(client_id, SlotState.ABSENT, None)
            continue
        state = (
            SlotState.RESERVED if client.display_name is None
            else SlotState.OCCUPIED
        )
        slots[client_id] = GrantSlot(
            client_id, state, grants_to_json(client.grants)
        )
    return slots


def select_grant_targets(
    states: Mapping[str, SlotState], *, reset: bool = False
) -> frozenset[str]:
    """The clients that receive the manifest grants: absent and reserved slots;
    with ``reset`` every manifest role (the explicit re-provisioning)."""
    return frozenset(
        cid for cid, state in states.items()
        if reset or state is not SlotState.OCCUPIED
    )


def apply_authz_manifest(
    manifest: dict,
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    grant_targets: Set[str],
    actor: str = _APPLY_ACTOR,
) -> list[str]:
    """Apply the manifest's authz roles to already-existing clients.

    Returns a list of human-readable warnings (missing optional clients,
    refused ``internal_0`` strips). Raises ``ManifestError`` on the first
    ``required`` client that is missing from ``governance.db``.

    For each role, the three role flags are written through
    ``GovernanceTooling.set_authz_flag``, except a strip of ``internal_0``'s
    ``governance`` / ``registry`` flags, which is refused (bootstrap-protection)
    and recorded as a warning. The role's ``grants`` are written only when
    the client is in ``grant_targets`` (computed by the caller before any write;
    this function never decides occupancy), through
    ``GovernanceTooling.set_grant`` per entry (mode overwritten, other grants
    untouched, nothing revoked). A role grant of a system cluster raises
    ``SystemClusterRefused`` before the first write.
    """
    refuse_system_grants(manifest, operation="apply_authz_manifest")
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
            if is_bootstrap_protected(client_id, role_key) and not value:
                warnings.append(
                    f"refusing to strip {_BOOTSTRAP_CLIENT} {role_key!r} "
                    f"(bootstrap-protected); left enabled"
                )
                continue
            tooling.set_authz_flag(client_id, column, value, actor=actor)

        # Capability grants via the dedicated setter (not authz-flag domain),
        # targets only (F165-01).
        if client_id not in grant_targets:
            continue
        for cluster, kinds in role[_GRANTS_KEY].items():
            for kind, mode in kinds.items():
                tooling.set_grant(client_id, cluster, kind, mode, actor=actor)

    return warnings


def load_and_apply(
    *,
    store: MKStore,
    tooling: GovernanceTooling,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    reset_grants: bool = False,
    actor: str = _APPLY_ACTOR,
) -> list[str]:
    """Convenience: ``load_manifest``, classify the grant slots, then
    ``apply_authz_manifest`` with the selected targets.

    Returns the applier's warnings.
    """
    manifest = load_manifest(manifest_path)
    slots = classify_grant_slots(manifest, store)
    targets = select_grant_targets(
        {cid: slot.state for cid, slot in slots.items()}, reset=reset_grants
    )
    return apply_authz_manifest(
        manifest, store=store, tooling=tooling, grant_targets=targets,
        actor=actor,
    )
