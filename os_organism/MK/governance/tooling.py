"""GovernanceTooling — sole writer for MK/governance.db.

``actor`` is a mandatory per-call keyword on every setter; per-method
docstrings carry each setter's own validation contract.

Every write runs under an explicit ``BEGIN IMMEDIATE`` and ``COMMIT``, single
UPDATEs included: the schema check (``store.require_governance_schema``) is
the first statement inside it, so no migration can land between the check and
the write. Connections come from ``store.open_governance``.

Every successful setter records ``updated_at = datetime('now')`` and
``updated_by = actor`` as part of the same UPDATE, so the audit trail
in ``governance.db`` remains truthful regardless of caller.

Threading: not thread-safe beyond SQLite's own guarantees. Each setter
call opens, uses, and closes a fresh connection. Callers must not
share a single ``GovernanceTooling`` instance's in-flight state across
threads.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, Optional, Sequence, cast

from .identity import (
    BOOTSTRAP_CLIENT as _BOOTSTRAP_SLOT,
)
from .identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    IdentityFailure,
    LifecycleStatus,
    check_atomic_create_invariant,
    governance_holder,
    is_loopback_binding,
    is_valid_binding_value,
    permitted_binding,
    protected_authority,
    validate_client_id_format,
)
from .models import (
    DEFAULT_GRANTS,
    GrantMode,
    GrantsParseError,
    grants_to_json,
    parse_grants,
)
from .store import (
    MKStore,
    open_governance,
    require_existing_governance,
    require_governance_schema,
)
from .system_permissions import is_system_cluster

logger = logging.getLogger(__name__)


class TopologyError(ValueError):
    """Raised by the topology writers (create/deactivate/existence gate).

    Carries the ``IdentityFailure`` that classifies the rejection when one
    applies (``None`` for a malformed binding_value or a duplicate create --
    rejections that have no identity-resolution failure code).
    """

    def __init__(self, message: str, *, failure: Optional[IdentityFailure] = None):
        super().__init__(message)
        self.failure = failure


class ClientVerdictKind(str, Enum):
    """MK's verdict on one client: a creation input, or a stored client."""

    CREATE_VALID = "CREATE_VALID"
    CREATE_INVALID = "CREATE_INVALID"
    COMPATIBLE = "COMPATIBLE"
    INCOMPATIBLE = "INCOMPATIBLE"


@dataclass(frozen=True)
class ClientFinding:
    """One violated rule: the field it concerns and why. No binding value is
    ever rendered (bindings are deployment-local); a binding is named by index."""

    field: str
    reason: str


@dataclass(frozen=True)
class ClientVerdict:
    client_id: str
    verdict: ClientVerdictKind
    findings: tuple[ClientFinding, ...] = ()

    @property
    def ok(self) -> bool:
        return self.verdict in (ClientVerdictKind.CREATE_VALID, ClientVerdictKind.COMPATIBLE)

    def describe(self) -> str:
        if not self.findings:
            return f"{self.client_id}: {self.verdict.value}"
        return f"{self.client_id}: {self.verdict.value}: " + "; ".join(
            f"{f.field}: {f.reason}" for f in self.findings
        )


@dataclass(frozen=True)
class NewClient:
    """The complete configuration of one client to create.

    The three authz flags must equal the role handed in beside it; the grants
    are the role's. ``client_type`` is the kind and ``status`` is ``active``,
    as ``create_client`` writes them.
    """

    client_id: str
    client_kind: ClientKind
    bindings: tuple[BindingSpec, ...]
    display_name: Optional[str] = None
    description: Optional[str] = None
    workspace_root: Optional[str] = None
    visible_in_ui: bool = True
    worker_authorized: bool = False
    governance_authorized: bool = False
    registry_authorized: bool = False


class ClientCreationRefused(TopologyError):
    """``create_new_client`` wrote nothing; ``verdict`` names every finding."""

    def __init__(self, verdict: ClientVerdict, *, failure: Optional[IdentityFailure] = None):
        super().__init__(f"create_new_client rejected: {verdict.describe()}", failure=failure)
        self.verdict = verdict


# The reason a system-cluster grant entry is refused (a finding's reason and
# the refusal's message).
SYSTEM_MANAGED = "system-managed (system_permissions); no ordinary grant path writes it"


class SystemClusterRefused(TopologyError):
    """An ordinary grant path was handed an entry of a system cluster
    (``system_permissions``); nothing was written. ``cluster`` names it."""

    def __init__(self, cluster: str, *, operation: str):
        super().__init__(f"{operation} refused: cluster {cluster!r} is {SYSTEM_MANAGED}")
        self.cluster = cluster


def refuse_system_cluster(cluster: object, *, operation: str) -> None:
    """Raise ``SystemClusterRefused`` iff ``cluster`` is a system cluster."""
    if is_system_cluster(cluster):
        raise SystemClusterRefused(cast(str, cluster), operation=operation)


_TEXT_FIELDS = ("display_name", "description", "workspace_root")


def _identity_field(failure: IdentityFailure) -> str:
    return "client_id" if failure is IdentityFailure.INVALID_CLIENT_ID_FORMAT else "bindings"


def _text_findings(values: Mapping[str, object]) -> list[ClientFinding]:
    findings: list[ClientFinding] = []
    for name in _TEXT_FIELDS:
        value = values[name]
        if value is not None and not isinstance(value, str):
            findings.append(ClientFinding(name, "must be a string or None"))
        elif _is_blank(value):
            findings.append(ClientFinding(name, "empty or whitespace-only; use None to clear"))
    return findings


def _role_findings(client_id: str, role: object,
                   flags: Mapping[str, object]) -> list[ClientFinding]:
    """The role's shape (``authz_manifest.validate_role``) and each authz column
    against it (``authz_manifest.role_columns``, the C2 expectation)."""
    # authz_manifest imports this module; the rule is read at call time.
    from .authz_manifest import ManifestError, role_columns, validate_role

    try:
        validate_role(client_id, role)
    except ManifestError as e:
        return [ClientFinding("role", str(e))]
    # validate_role refused anything but a dict.
    return [
        ClientFinding(column, f"client {flags[column]!r}, role {expected}")
        for column, expected in role_columns(cast(dict, role)).items()
        if flags[column] is not expected
    ]


def validate_new_client(client: NewClient, role: object) -> ClientVerdict:
    """MK's verdict on a creation input, before any write. ``CREATE_VALID`` iff
    no finding; nothing is read or written.

    The rules are the existing ones: the binding-value rule and the
    atomic-create invariant of ``create_client`` (``identity``), the setters'
    text rule, the role shape of ``authz_manifest.load_manifest``, and the
    flags against the role as C2 compares them. The Bootstrap-Admin slot is
    never created here (it is the tooling's protected slot). A role grant of
    a system cluster (``system_permissions``) is a finding: no new client
    receives one.
    """
    cid = client.client_id
    findings: list[ClientFinding] = []
    if not isinstance(cid, str):
        return ClientVerdict(str(cid), ClientVerdictKind.CREATE_INVALID,
                             (ClientFinding("client_id", "must be a string"),))
    if cid == _BOOTSTRAP_SLOT:
        findings.append(ClientFinding("client_id", IdentityFailure.BOOTSTRAP_PROTECTED.value))
    if not isinstance(client.client_kind, ClientKind):
        findings.append(ClientFinding("client_kind", f"not a ClientKind: {client.client_kind!r}"))
    typed = True
    for index, b in enumerate(client.bindings):
        if not (isinstance(b, BindingSpec) and isinstance(b.binding_kind, BindingKind)
                and isinstance(b.status, LifecycleStatus) and isinstance(b.binding_value, str)):
            findings.append(ClientFinding(f"bindings[{index}]", "not a typed BindingSpec"))
            typed = False
        elif not is_valid_binding_value(b.binding_kind, b.binding_value):
            findings.append(ClientFinding(f"bindings[{index}].binding_value",
                                          f"invalid for {b.binding_kind.value}"))
    if typed and isinstance(client.client_kind, ClientKind):
        failure = check_atomic_create_invariant(cid, client.client_kind, client.bindings)
        if failure is not None:
            findings.append(ClientFinding(_identity_field(failure), failure.value))
    findings += _text_findings({name: getattr(client, name) for name in _TEXT_FIELDS})
    flags = {
        "visible_in_ui": client.visible_in_ui,
        "worker_authorized": client.worker_authorized,
        "governance_authorized": client.governance_authorized,
        "registry_authorized": client.registry_authorized,
    }
    for name, value in flags.items():
        if not isinstance(value, bool):
            findings.append(ClientFinding(name, f"must be a bool, got {value!r}"))
    findings += _role_findings(cid, role, flags)
    role_grants = role.get("grants") if isinstance(role, dict) else None
    if isinstance(role_grants, dict):
        findings += [ClientFinding(f"grants.{cluster}", SYSTEM_MANAGED)
                     for cluster in role_grants if is_system_cluster(cluster)]
    verdict = ClientVerdictKind.CREATE_INVALID if findings else ClientVerdictKind.CREATE_VALID
    return ClientVerdict(cid, verdict, tuple(findings))


def judge_client(store: MKStore, client_id: str, role: object) -> ClientVerdict:
    """MK's verdict on one stored client under current code; reads only.

    ``COMPATIBLE`` iff it violates no rule of ``validate_new_client`` that
    applies to a stored client: identity (format, prefix = kind), bindings
    (every value valid; an active client holds the atomic-create invariant),
    authorization (each flag equals ``role``, C2's comparison) and runtime
    contract (grants parse as C4 reads them, the setters' text rule, the
    Bootstrap-Admin slot invisible). An inactive client needs no binding.
    Grants are shape-checked only: their content is operator-owned runtime
    state, never compared with a role. ``store`` must be at this code's
    schema version (``MKStore`` refuses otherwise).
    """
    client = store.get_client(client_id)
    if client is None:
        return ClientVerdict(client_id, ClientVerdictKind.INCOMPATIBLE,
                             (ClientFinding("client_id", IdentityFailure.UNKNOWN_CLIENT.value),))
    findings: list[ClientFinding] = []
    kind: Optional[ClientKind] = None
    fmt = validate_client_id_format(client_id)
    if fmt is not None:
        findings.append(ClientFinding("client_id", fmt.value))
    try:
        kind = ClientKind(client.client_kind)
    except ValueError:
        findings.append(ClientFinding("client_kind", f"unknown kind {client.client_kind!r}"))
    try:
        status = LifecycleStatus(client.status)
    except ValueError:
        status = None
        findings.append(ClientFinding("status", f"unknown status {client.status!r}"))

    specs: list[BindingSpec] = []
    for index, row in enumerate(store.list_bindings(client_id)):
        try:
            spec = BindingSpec(BindingKind(row.binding_kind), row.binding_value,
                               LifecycleStatus(row.status))
        except ValueError:
            findings.append(ClientFinding(f"bindings[{index}]", "unknown kind or status"))
            continue
        if not (is_valid_binding_value(spec.binding_kind, spec.binding_value)
                and permitted_binding(client_id, spec.binding_kind, spec.binding_value)):
            findings.append(ClientFinding(f"bindings[{index}].binding_value",
                                          f"invalid for {spec.binding_kind.value}"))
        specs.append(spec)
    if kind is not None and fmt is None:
        failure = check_atomic_create_invariant(client_id, kind, specs)
        if failure is IdentityFailure.INVALID_CLIENT_ID_FORMAT or (
                failure is not None and status is LifecycleStatus.ACTIVE):
            findings.append(ClientFinding(_identity_field(failure), failure.value))

    findings += _role_findings(client_id, role, {
        "worker_authorized": client.worker_authorized,
        "governance_authorized": client.governance_authorized,
        "registry_authorized": client.registry_authorized,
    })
    raw = dict(store.list_raw_grants() or ())
    try:
        parse_grants(raw.get(client_id))
    except GrantsParseError as e:
        findings.append(ClientFinding("grants", e.reason))
    findings += _text_findings({name: getattr(client, name) for name in _TEXT_FIELDS})
    if client_id == _BOOTSTRAP_SLOT and client.visible_in_ui:
        findings.append(ClientFinding("visible_in_ui", "the Bootstrap-Admin slot stays invisible"))
    verdict = ClientVerdictKind.INCOMPATIBLE if findings else ClientVerdictKind.COMPATIBLE
    return ClientVerdict(client_id, verdict, tuple(findings))


# Whitelist of columns writable via ``set_authz_flag``. SQL identifiers
# cannot be parameterised by sqlite3, so membership check followed by
# safe interpolation is the only defensible path.
_AUTHZ_FLAGS: frozenset[str] = frozenset({
    "worker_authorized",
    "governance_authorized",
    "registry_authorized",
})


# The R3 default every file-access slot is written with by ``create_client`` and
# ``clear_slot`` (the meaning of the retired auto-approve flags at 0/0).
_DEFAULT_GRANTS_JSON = grants_to_json(DEFAULT_GRANTS)


def _require_id(value: str, what: str) -> None:
    """Grant IDs are opaque but must be non-empty, unpadded strings."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(
            f"{what} must be a non-empty, unpadded string, got {value!r}"
        )


def _is_blank(value: Optional[str]) -> bool:
    """The text-field rule of the setters: ``None`` clears, a non-empty string
    is a value, an empty or whitespace-only string is refused (ambiguous
    between "unset" and "typo")."""
    return value is not None and not value.strip()


class GovernanceTooling:
    """Sole writer for MK/governance.db (Charter v0.7 §2 / KR-15).

    All state-changing operations on governance data funnel through
    this class. No other code path writes SQL to ``governance.db``
    directly. Callers: governance CLI (A-5), S1 ``/ops/clients``
    handler (C-3), migration CLI (A-6).
    """

    def __init__(
        self,
        db_path: Path,
        *,
        snapshot_hook: Optional[Callable[[str], None]] = None,
    ) -> None:
        path = Path(db_path)
        require_existing_governance(path)
        self._db_path = path
        self._snapshot_hook = snapshot_hook

    def _fire_snapshot_hook(self, operation: str) -> None:
        """Best-effort post-success curation snapshot. Never raises:
        a snapshot failure must not fail the governance write that triggered it.

        The hook is injected by the composition site (governance CLI / S1
        /ops/clients); the facade never resolves snapshot specs itself.
        """
        if self._snapshot_hook is None:
            return
        try:
            self._snapshot_hook(operation)
        except Exception as e:  # noqa: BLE001 - best-effort by contract
            logger.warning(
                "GovernanceTooling: snapshot hook failed for '%s': %s",
                operation, e,
            )

    @property
    def db_path(self) -> Path:
        return self._db_path

    # ------------------------------------------------------------------
    # Setters
    # ------------------------------------------------------------------

    def set_display_name(
        self,
        slot: str,
        name: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Set the ``display_name`` for a slot. ``None`` clears it.

        ``None`` is the canonical value for reserved/empty slots per
        the seed (``external_3``, ``internal_1``, ``internal_3``).
        Empty or whitespace-only strings are rejected with
        ``ValueError`` — they are ambiguous between "unset" and
        "typo" and must not silently reach the DB.
        """
        self._require_nonempty_actor(actor)
        if _is_blank(name):
            raise ValueError(
                "display_name must be a non-empty, non-whitespace string; "
                "use None to clear"
            )
        self._require_existing_client(slot)
        self._execute_update(
            "UPDATE clients SET display_name = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (name, actor, slot),
            slot=slot,
        )

    def set_description(
        self,
        slot: str,
        description: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Set the ``description`` for a slot. ``None`` clears it; empty /
        whitespace-only is rejected (ambiguous unset/typo)."""
        self._require_nonempty_actor(actor)
        if _is_blank(description):
            raise ValueError(
                "description must be a non-empty, non-whitespace string; "
                "use None to clear"
            )
        self._require_existing_client(slot)
        self._execute_update(
            "UPDATE clients SET description = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (description, actor, slot),
            slot=slot,
        )

    def set_workspace_root(
        self,
        slot: str,
        root: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Set the per-client ``workspace_root`` for a slot. ``None`` clears it.

        ``None`` (NULL in DB) means "no active workspace boundary
        assigned" — the M2 capability gate's precheck denies every call
        of such a client (``no_workspace_assigned``); NULL is the safe default, NOT
        "unrestricted access". Empty/whitespace-only strings are rejected
        with ``ValueError`` (ambiguous "unset"/"typo").

        Path-level semantics (existence, canonicalisation, symlink
        resolution, containment) are deliberately NOT enforced here; they
        live in EC containment (the file executor's prepare step), run
        between the gate's precheck and authorize. This setter persists the
        operator string unchanged.
        """
        self._require_nonempty_actor(actor)
        if _is_blank(root):
            raise ValueError(
                "workspace_root must be a non-empty, non-whitespace "
                "string; use None to clear"
            )
        self._require_existing_client(slot)
        self._execute_update(
            "UPDATE clients SET workspace_root = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (root, actor, slot),
            slot=slot,
            operation="set_workspace_root",
        )

    def set_grant(
        self,
        client_id: str,
        cluster: str,
        kind: str,
        mode: GrantMode | str,
        *,
        actor: str,
    ) -> None:
        """Grant ``cluster``/``kind`` to ``client_id`` with ``mode``, replacing any
        existing mode for that pair; other grants are untouched.

        ``cluster`` and ``kind`` are opaque IDs (validated against the EC
        declarations by the gate and the startup validation, not here); they
        must be non-empty, unpadded strings. ``mode`` must be a ``GrantMode``
        member or value -- anything else raises ``ValueError`` before any read.
        Re-writing the current mode is idempotent but still stamps the audit
        trail, like every other setter. A system cluster (``system_permissions``)
        raises ``SystemClusterRefused`` before any read.
        """
        self._require_nonempty_actor(actor)
        _require_id(cluster, "cluster")
        _require_id(kind, "kind")
        refuse_system_cluster(cluster, operation="set_grant")
        mode_value = GrantMode(mode).value
        self._require_existing_client(client_id)

        def _set(grants: dict[str, dict[str, str]]) -> bool:
            grants.setdefault(cluster, {})[kind] = mode_value
            return True

        self._update_grants(client_id, _set, actor=actor, operation="set_grant")

    def revoke_grant(
        self,
        client_id: str,
        cluster: str,
        kind: str,
        *,
        actor: str,
    ) -> bool:
        """Remove the ``cluster``/``kind`` grant from ``client_id``.

        Returns ``True`` if a grant was removed, ``False`` if none existed (no
        write, no audit stamp). A cluster left without kinds is dropped, so an
        absent cluster key always means "not granted". Every client's grants are
        revocable, ``internal_0`` included (BL-165 v1.2, PL R5): bootstrap
        self-lockout protection lives on ``governance_authorized`` /
        ``registry_authorized``, not on capability grants. A system cluster
        (``system_permissions``) is not a capability grant of the client: it
        raises ``SystemClusterRefused`` before any read.
        """
        self._require_nonempty_actor(actor)
        _require_id(cluster, "cluster")
        _require_id(kind, "kind")
        refuse_system_cluster(cluster, operation="revoke_grant")
        self._require_existing_client(client_id)

        def _revoke(grants: dict[str, dict[str, str]]) -> bool:
            kinds = grants.get(cluster)
            if kinds is None or kind not in kinds:
                return False
            del kinds[kind]
            if not kinds:
                del grants[cluster]
            return True

        return self._update_grants(
            client_id, _revoke, actor=actor, operation="revoke_grant"
        )

    def set_visible(self, slot: str, visible: bool, *, actor: str) -> None:
        """Set ``clients.visible_in_ui`` (Governance-tab surfacing lever).

        ``internal_0`` is the Bootstrap-Admin slot and must stay
        ``visible_in_ui=0`` (bootstrap self-lockout — the one legit
        active-but-invisible client); it is rejected with ``ValueError``,
        mirroring ``clear_slot`` / ``deactivate_client``.
        """
        self._require_nonempty_actor(actor)
        if slot == "internal_0":
            raise ValueError(
                "internal_0 is the Bootstrap-Admin slot and must remain "
                "invisible (visible_in_ui=0); set-visible is refused"
            )
        self._require_existing_client(slot)
        self._execute_update(
            "UPDATE clients SET visible_in_ui = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (1 if visible else 0, actor, slot),
            slot=slot,
            operation="set_visible",
        )

    def set_limits(
        self,
        slot: str,
        *,
        max_lines: Optional[int] = None,
        max_bytes: Optional[int] = None,
        actor: str,
    ) -> None:
        """Update output limits.

        At least one kwarg must be non-``None`` — otherwise
        ``ValueError``. Negative ``max_lines`` or ``max_bytes`` are
        rejected (policy-undefined, always caller error). ``0``
        remains valid; its interpretation lives in the policy engine.
        """
        self._require_nonempty_actor(actor)
        if max_lines is None and max_bytes is None:
            raise ValueError(
                "set_limits requires at least one of "
                "max_lines/max_bytes to be set"
            )
        if max_lines is not None and max_lines < 0:
            raise ValueError(f"max_lines must be >= 0, got {max_lines}")
        if max_bytes is not None and max_bytes < 0:
            raise ValueError(f"max_bytes must be >= 0, got {max_bytes}")
        self._require_existing_client(slot)

        assignments: list[str] = []
        params: list[object] = []
        if max_lines is not None:
            assignments.append("max_lines = ?")
            params.append(max_lines)
        if max_bytes is not None:
            assignments.append("max_bytes = ?")
            params.append(max_bytes)
        assignments.append("updated_at = datetime('now')")
        assignments.append("updated_by = ?")
        params.append(actor)
        params.append(slot)

        sql = (
            f"UPDATE clients SET {', '.join(assignments)} "
            f"WHERE client_id = ?"
        )
        self._execute_update(sql, tuple(params), slot=slot, operation="set_limits")

    def set_authz_flag(
        self,
        slot: str,
        flag: str,
        value: bool,
        *,
        actor: str,
    ) -> None:
        """Set one of the three authorisation flags on a slot.

        ``flag`` must be a member of ``_AUTHZ_FLAGS``. The whitelist
        exists because sqlite3 cannot parameterise column identifiers;
        any non-whitelisted name raises ``ValueError`` before SQL is
        constructed.
        """
        self._require_nonempty_actor(actor)
        if flag not in _AUTHZ_FLAGS:
            raise ValueError(
                f"unknown authz flag {flag!r}; "
                f"must be one of {sorted(_AUTHZ_FLAGS)}"
            )
        self._require_existing_client(slot)
        if (not value and protected_authority(slot, flag)) or (
            value and flag == "governance_authorized" and not governance_holder(slot)
        ):
            raise TopologyError(
                f"bootstrap-protected authority: {slot} {flag}",
                failure=IdentityFailure.BOOTSTRAP_PROTECTED,
            )
        # flag is whitelisted → safe to interpolate into the SQL text.
        sql = (
            f"UPDATE clients SET {flag} = ?, "
            f"updated_at = datetime('now'), updated_by = ? "
            f"WHERE client_id = ?"
        )
        self._execute_update(
            sql,
            (1 if value else 0, actor, slot),
            slot=slot,
            operation="set_authz_flag",
        )

    def clear_slot(self, slot: str, *, actor: str) -> None:
        """Reset occupant data for a slot while preserving structure.

        Occupant columns (display_name, grants, limits, description,
        workspace_root) reset to seed defaults -- grants to the R3 default,
        written explicitly; structural columns
        (``client_type``, ``visible_in_ui``, the four authz flags) are
        untouched.

        ``workspace_root`` is occupant-boundary state — it must not
        survive a slot clear, otherwise a re-populated slot would
        silently inherit the previous occupant's filesystem root.
        NULL is the safe default; the M2 capability gate denies a
        slot without a boundary (``no_workspace_assigned``), so a cleared
        slot is correctly inaccessible until re-configured via
        ``set_workspace_root``.

        ``internal_0`` is the Bootstrap-Admin slot and is rejected
        with ``ValueError`` — clearing it would leave a privileged
        slot in a half-empty state. Individual setters must be used
        if a specific field on ``internal_0`` really needs to change.
        """
        self._require_nonempty_actor(actor)
        if slot == "internal_0":
            raise ValueError(
                "internal_0 is the Bootstrap-Admin slot and cannot be cleared; "
                "use individual setters for targeted changes"
            )
        self._require_existing_client(slot)
        self._execute_update(
            "UPDATE clients SET "
            "display_name = NULL, "
            "grants = ?, "
            "max_lines = 0, "
            "max_bytes = 0, "
            "description = NULL, "
            "workspace_root = NULL, "
            "updated_at = datetime('now'), "
            "updated_by = ? "
            "WHERE client_id = ?",
            (_DEFAULT_GRANTS_JSON, actor, slot),
            slot=slot,
        )

    # ------------------------------------------------------------------
    # Topology — dynamic create / soft-delete
    # ------------------------------------------------------------------

    def create_client(
        self,
        client_id: str,
        client_kind: ClientKind,
        bindings: Sequence[BindingSpec],
        *,
        display_name: Optional[str] = None,
        description: Optional[str] = None,
        actor: str,
    ) -> None:
        """Atomically create a client + its ``client_bindings`` rows.

        One transaction: the ``clients`` row and every binding land together
        or nothing does. Rejection order (each raises ``TopologyError``):

          1. malformed ``binding_value`` -> its OWN explicit error (NOT folded
             into MISSING_BINDING), validated via the identity contract.
          2. structural invariant (format / prefix<->kind / kind<->binding /
             at least one active valid binding) -> ``check_atomic_create_invariant``,
             ``TopologyError.failure`` carries the ``IdentityFailure``.
          3. duplicate: ``client_id`` already exists.

        The row is written with the R3 default grants (``file_access`` read
        ``session`` / write ``confirmation``) explicitly, never the column
        default ``{}``.
        """
        self._require_nonempty_actor(actor)

        for b in bindings:
            if not is_valid_binding_value(b.binding_kind, b.binding_value):
                raise TopologyError(
                    f"invalid binding_value {b.binding_value!r} for "
                    f"{b.binding_kind.value}"
                )

        if governance_holder(client_id):
            raise TopologyError("internal_0 is seed-only", failure=IdentityFailure.BOOTSTRAP_PROTECTED)

        # Structural invariant (invariant-in-store, not the CLI).
        failure = check_atomic_create_invariant(client_id, client_kind, bindings)
        if failure is not None:
            raise TopologyError(
                f"create_client rejected: {failure.value}", failure=failure
            )

        if self._client_exists(client_id):
            raise TopologyError(f"client {client_id!r} already exists")

        kind = client_kind.value
        with closing(open_governance(self._db_path, write=True)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                conn.execute("BEGIN IMMEDIATE")
                require_governance_schema(conn, self._db_path)
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, display_name, description, client_type, "
                    "client_kind, grants, status, created_at, updated_at, "
                    "updated_by) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'active', datetime('now'), "
                    "datetime('now'), ?)",
                    (client_id, display_name, description, kind, kind,
                     _DEFAULT_GRANTS_JSON, actor),
                )
                for b in bindings:
                    conn.execute(
                        "INSERT INTO client_bindings "
                        "(client_id, binding_kind, binding_value, status) "
                        "VALUES (?, ?, ?, ?)",
                        (
                            client_id,
                            b.binding_kind.value,
                            b.binding_value,
                            b.status.value,
                        ),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        self._fire_snapshot_hook("create_client")

    def create_new_client(self, client: NewClient, role: object, *, actor: str) -> None:
        """Create one client with its complete configuration in one transaction.

        ``role`` is the client's authz-manifest role (``roles[<client_id>]``).
        Before any write ``validate_new_client`` must return ``CREATE_VALID``.
        Inside one ``BEGIN IMMEDIATE`` the schema is checked, the ID must not
        exist and the input is judged again, then the row -- display fields,
        workspace root, visibility, the three authz flags, grants (the R3
        default with each role grant written over it, as ``create_client`` plus
        the manifest's ``set_grant`` leave them), ``status='active'`` -- and
        every binding are written; the binding count is read back. Any
        failure rolls the whole transaction back: no client row, no binding. Raises ``ClientCreationRefused`` for a refused input or
        an existing ID; any other error propagates after the rollback. No other
        client is read or written. The snapshot hook fires after ``COMMIT``.
        """
        self._require_nonempty_actor(actor)
        verdict = validate_new_client(client, role)
        if not verdict.ok:
            raise ClientCreationRefused(verdict)
        grants = {cluster: dict(kinds) for cluster, kinds in DEFAULT_GRANTS.items()}
        for cluster, kinds in parse_grants(json.dumps(cast(dict, role)["grants"])).items():
            grants.setdefault(cluster, {}).update(kinds)
        grants_json = grants_to_json(grants)
        cid = client.client_id
        kind = client.client_kind.value

        with closing(open_governance(self._db_path, write=True)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                conn.execute("BEGIN IMMEDIATE")
                require_governance_schema(conn, self._db_path)
                if conn.execute(
                    "SELECT 1 FROM clients WHERE client_id = ?", (cid,)
                ).fetchone() is not None:
                    raise ClientCreationRefused(ClientVerdict(
                        cid, ClientVerdictKind.CREATE_INVALID,
                        (ClientFinding("client_id", "already exists"),)))
                again = validate_new_client(client, role)
                if not again.ok:
                    raise ClientCreationRefused(again)
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, display_name, description, client_type, "
                    "client_kind, visible_in_ui, worker_authorized, "
                    "governance_authorized, registry_authorized, workspace_root, "
                    "grants, status, created_at, updated_at, updated_by) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', "
                    "datetime('now'), datetime('now'), ?)",
                    (cid, client.display_name, client.description, kind, kind,
                     int(client.visible_in_ui), int(client.worker_authorized),
                     int(client.governance_authorized), int(client.registry_authorized),
                     client.workspace_root, grants_json, actor),
                )
                for b in client.bindings:
                    conn.execute(
                        "INSERT INTO client_bindings "
                        "(client_id, binding_kind, binding_value, status) "
                        "VALUES (?, ?, ?, ?)",
                        (cid, b.binding_kind.value, b.binding_value, b.status.value),
                    )
                written = conn.execute(
                    "SELECT COUNT(*) FROM client_bindings WHERE client_id = ?", (cid,)
                ).fetchone()[0]
                if written != len(client.bindings):
                    raise RuntimeError(
                        f"create_new_client {cid!r}: {written} bindings written, "
                        f"{len(client.bindings)} given"
                    )
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        self._fire_snapshot_hook("create_new_client")

    def deactivate_client(self, client_id: str, *, actor: str) -> None:
        """Soft-delete: flip ``status`` to ``inactive``. Never removes the row
        (soft-delete only; ``registry.runtime_instances`` FK).

        ``internal_0`` (Bootstrap-Admin) is protected -- deactivating the sole
        governance+registry singleton is a self-lockout, rejected with
        ``BOOTSTRAP_PROTECTED``.
        """
        self._require_nonempty_actor(actor)
        if client_id == "internal_0":
            raise TopologyError(
                "internal_0 is the protected Bootstrap-Admin and cannot be "
                "deactivated (self-lockout guard)",
                failure=IdentityFailure.BOOTSTRAP_PROTECTED,
            )
        self._require_existing_client(client_id)
        self._execute_update(
            "UPDATE clients SET status = 'inactive', "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (actor, client_id),
            slot=client_id,
            operation="deactivate_client",
        )

    def replace_active_client_bindings(
        self,
        client_id: str,
        bindings: Sequence[BindingSpec],
        *,
        actor: str,
    ) -> None:
        """Replace an existing client's bindings with ``bindings`` (delete+insert).

        The durable binding-writer that the capture stub deferred. One
        transaction deletes every existing ``client_bindings`` row for the
        client and inserts exactly the passed set, all ``status='active'`` --
        NOT a status-flip. Re-applying the same set is a clean no-op (idempotent).

        Guard order (each rejection raises ``TopologyError``):

          1. ``_require_existing_client`` -- format + existence. This writer
             NEVER creates a client; ``create_client`` stays the only creator.
          2. empty-set guard: refuse ``replace(active_client, [])`` -- an active
             client must not be left with zero bindings (it would be unreachable).
          3. every ``binding_value`` valid per the identity contract
             (``is_valid_binding_value``; CIDR ``strict=True`` inside).
          4. ``internal_0`` accepts only loopback IPs or networks. Never drop an
             existing active loopback binding of the bootstrap slot.

        NOTE (flagged for Mirko): this writer does
        NOT enforce a ``client_kind`` <-> ``binding_kind`` consistency check.
        The frozen concept and migration 006 place that constraint with
        the resolver, not the schema or this writer, precisely so the
        transitional live topology -- external clients (``external_1`` /
        ``external_2``) still bound by ``ip_allowlist`` (``::1``) until they are
        migrated to ``process_anchor`` -- is carried losslessly. Enforcing
        kind-consistency here would reject those rows and break the rebuild
        path routed through this writer (``capture_delta.apply_delta``).

        The whole delete+insert runs under an explicit ``BEGIN IMMEDIATE`` with FK
        enforcement ON; any failure rolls back (all-or-nothing). The
        post-success curation snapshot fires only after ``COMMIT``.
        """
        self._require_nonempty_actor(actor)

        # 1. Existence (not create-capable). Raises TopologyError on
        #    malformed id or unknown client.
        self._require_existing_client(client_id)

        # 2. An active client must keep at least one binding.
        if not bindings and self._client_status(client_id) == "active":
            raise TopologyError(
                f"refusing to leave active client {client_id!r} with zero "
                f"bindings"
            )

        # 3. Value validity -- the writer now owns this (apply_delta no longer
        #    pre-validates). Malformed value -> explicit rejection.
        for b in bindings:
            if not is_valid_binding_value(b.binding_kind, b.binding_value):
                raise TopologyError(
                    f"invalid binding_value {b.binding_value!r} for "
                    f"{b.binding_kind.value}"
                )

        if any(not permitted_binding(client_id, b.binding_kind, b.binding_value) for b in bindings):
            raise TopologyError(
                "internal_0 requires loopback IP bindings", failure=IdentityFailure.BOOTSTRAP_PROTECTED
            )

        # 4. internal_0 loopback is unremovable (self-lockout guard). Every
        #    existing active loopback binding must reappear in the new set.
        if client_id == "internal_0":
            new_pairs = {
                (b.binding_kind.value, b.binding_value) for b in bindings
            }
            for kind, value in self._active_bindings(client_id):
                if (
                    kind == BindingKind.IP_ALLOWLIST.value
                    and is_loopback_binding(value)
                    and (kind, value) not in new_pairs
                ):
                    raise TopologyError(
                        f"refusing to drop internal_0 loopback binding "
                        f"{value!r} (self-lockout guard)",
                        failure=IdentityFailure.BOOTSTRAP_PROTECTED,
                    )

        with closing(open_governance(self._db_path, write=True)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                conn.execute("BEGIN IMMEDIATE")
                require_governance_schema(conn, self._db_path)
                conn.execute(
                    "DELETE FROM client_bindings WHERE client_id = ?",
                    (client_id,),
                )
                for b in bindings:
                    conn.execute(
                        "INSERT INTO client_bindings "
                        "(client_id, binding_kind, binding_value, status) "
                        "VALUES (?, ?, ?, 'active')",
                        (client_id, b.binding_kind.value, b.binding_value),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        self._fire_snapshot_hook("replace_active_client_bindings")

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _require_nonempty_actor(actor: str) -> None:
        """Reject empty or whitespace-only actor strings.

        Garbage-in/garbage-out for the audit trail (``updated_by``) is
        not acceptable. Type is enforced only by the signature hint —
        passing a non-string will raise ``AttributeError`` from the
        subsequent ``.strip()`` call, which is acceptable given that
        ``actor`` is typed as ``str``.
        """
        if not actor or not actor.strip():
            raise ValueError(
                "actor must be a non-empty, non-whitespace string"
            )

    def _client_exists(self, client_id: str) -> bool:
        """True iff a ``clients`` row with this ``client_id`` exists."""
        with closing(open_governance(self._db_path)) as conn:
            row = conn.execute(
                "SELECT 1 FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        return row is not None

    def _client_status(self, client_id: str) -> Optional[str]:
        """Return the ``status`` of a client row, or ``None`` if it is absent."""
        with closing(open_governance(self._db_path)) as conn:
            row = conn.execute(
                "SELECT status FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        return row[0] if row is not None else None

    def _active_bindings(self, client_id: str) -> list[tuple[str, str]]:
        """Return ``(binding_kind, binding_value)`` for the client's active
        bindings. Read-only; used by the ``internal_0`` loopback guard."""
        with closing(open_governance(self._db_path)) as conn:
            rows = conn.execute(
                "SELECT binding_kind, binding_value FROM client_bindings "
                "WHERE client_id = ? AND status = 'active'",
                (client_id,),
            ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def _require_existing_client(self, client_id: str) -> None:
        """Gate for setters that mutate an existing client: valid format AND
        the row must exist (format + DB existence)."""
        fmt = validate_client_id_format(client_id)
        if fmt is not None:
            raise TopologyError(
                f"invalid client_id format {client_id!r}", failure=fmt
            )
        if not self._client_exists(client_id):
            raise TopologyError(
                f"unknown client {client_id!r}",
                failure=IdentityFailure.UNKNOWN_CLIENT,
            )

    def _update_grants(
        self,
        client_id: str,
        mutate: Callable[[dict[str, dict[str, str]]], bool],
        *,
        actor: str,
        operation: str,
    ) -> bool:
        """Read-modify-write of one client's ``grants`` under ``BEGIN IMMEDIATE``
        (no lost update against a concurrent writer). ``mutate`` edits a plain
        copy and returns whether to write, so every entry it does not touch,
        a stored system-cluster entry included, is written back unchanged.
        Unreadable stored grants are replaced -- a write repairs them; the store
        already treats them as not granted."""
        with closing(open_governance(self._db_path, write=True)) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                require_governance_schema(conn, self._db_path)
                row = conn.execute(
                    "SELECT grants FROM clients WHERE client_id = ?", (client_id,)
                ).fetchone()
                if row is None:
                    raise RuntimeError(
                        f"UPDATE matched zero rows for slot {client_id!r} — "
                        f"governance.db may be missing seed rows"
                    )
                try:
                    current = parse_grants(row[0])
                except GrantsParseError as e:
                    logger.warning(
                        "GovernanceTooling: replacing unreadable grants of %s (%s)",
                        client_id, e.reason,
                    )
                    current = {}
                grants = {c: dict(k) for c, k in current.items()}
                if not mutate(grants):
                    conn.execute("ROLLBACK")
                    return False
                conn.execute(
                    "UPDATE clients SET grants = ?, "
                    "updated_at = datetime('now'), updated_by = ? "
                    "WHERE client_id = ?",
                    (grants_to_json(grants), actor, client_id),
                )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        self._fire_snapshot_hook(operation)
        return True

    def _execute_update(
        self,
        sql: str,
        params: tuple,
        *,
        slot: str,
        operation: Optional[str] = None,
    ) -> None:
        """Execute a single-row UPDATE; raise if no row was matched.

        ``rowcount`` in sqlite3 reflects rows *matched* by the WHERE
        clause, not rows whose values changed. Setting a column to
        its current value therefore still returns ``rowcount == 1``
        — idempotent writes are safe. A zero-rowcount result implies
        a DB-integrity break (the caller-checked target row is gone).
        Surfacing it as ``RuntimeError`` prevents silent
        no-ops from masking a corrupted database.
        """
        with closing(open_governance(self._db_path, write=True)) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                require_governance_schema(conn, self._db_path)
                cur = conn.execute(sql, params)
                if cur.rowcount == 0:
                    raise RuntimeError(
                        f"UPDATE matched zero rows for slot {slot!r} — "
                        f"governance.db may be missing seed rows"
                    )
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        if operation is not None:
            self._fire_snapshot_hook(operation)
