# ---
# Header_Standard: "V1.4"
# Title: "GovernanceTooling — Write API for MK/governance.db"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tooling"
# FilePath: "Gepetto/MK/governance/tooling.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Sole writer for MK/governance.db. Six typed setters update the seven
#   seeded client rows; actor identity is a mandatory per-call kwarg so
#   updated_by reflects the true caller.
# DocID: "bca6510a040000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Slots"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""GovernanceTooling — sole writer for MK/governance.db.

Execution-level refinements:

- ``clear_slot`` is implemented and resets occupant data (display_name,
  approvals, limits, description) to seed defaults
  while preserving structural columns (client_type, visible_in_ui, the
  four authz flags). ``internal_0`` — the designated Bootstrap-Admin
  slot — is rejected with ``ValueError``; it must not end up in a
  half-empty state.
- ``actor`` is a mandatory per-call keyword argument on every setter.
  An empty or whitespace-only actor is rejected as ``ValueError``
  (garbage-in/garbage-out for the audit trail is not acceptable).
- ``set_display_name`` accepts ``None`` as
  a deliberate clear; it rejects empty and whitespace-only strings
  with ``ValueError``. Ambiguous values never silently reach the DB.
- ``set_authz_flag`` uses a whitelist for the flag column — SQL
  identifiers cannot be parameterised, so membership check is the
  only safe path.
- ``set_approval`` / ``set_limits`` reject all-``None`` calls with
  ``ValueError``. Partial updates are legitimate (CLI path:
  ``client set-approval internal_2 --write on``); empty updates are
  caller bugs and must fail loudly rather than silently no-op.
- ``set_limits`` rejects negative ``max_lines`` / ``max_bytes``. Zero
  remains valid — its policy semantics (unlimited vs. deny) are
  defined by the policy engine, not by this layer.

Single-statement UPDATEs rely on SQLite autocommit (inherited from
``connect_write``); no explicit ``BEGIN``/``COMMIT`` is issued.

Every successful setter records ``updated_at = datetime('now')`` and
``updated_by = actor`` as part of the same UPDATE, so the audit trail
in ``governance.db`` remains truthful regardless of caller.

Threading: not thread-safe beyond SQLite's own guarantees. Each setter
call opens, uses, and closes a fresh connection. Callers must not
share a single ``GovernanceTooling`` instance's in-flight state across
threads.
"""
from __future__ import annotations

import ipaddress
import logging
from contextlib import closing
from pathlib import Path
from typing import Callable, Optional, Sequence

from Gepetto.persistence._db import connect_read, connect_write

from .identity import (
    BindingKind,
    BindingSpec,
    ClientKind,
    IdentityFailure,
    check_atomic_create_invariant,
    is_valid_binding_value,
    validate_client_id_format,
)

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


# Whitelist of columns writable via ``set_authz_flag``. SQL identifiers
# cannot be parameterised by sqlite3, so membership check followed by
# safe interpolation is the only defensible path.
_AUTHZ_FLAGS: frozenset[str] = frozenset({
    "worker_authorized",
    "governance_authorized",
    "registry_authorized",
})


def _is_loopback_binding_value(binding_value: str) -> bool:
    """True iff ``binding_value`` is a loopback IP or a loopback network.

    Guards the ``internal_0`` bootstrap slot: its loopback binding (127.0.0.1
    / ::1) is the operator's own path into governance and must survive any
    binding replacement (self-lockout guard, mirrors ``deactivate_client``'s
    ``internal_0`` protection). CIDR values are matched non-strictly so a host
    address written as ``127.0.0.1/32`` is still recognised as loopback.
    """
    try:
        if "/" in binding_value:
            return ipaddress.ip_network(binding_value, strict=False).is_loopback
        return ipaddress.ip_address(binding_value).is_loopback
    except ValueError:
        return False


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
        if not path.exists():
            raise FileNotFoundError(
                f"MK governance DB not found at {path}. "
                f"Bootstrap with: "
                f"python -m Gepetto.persistence migrate up --db governance "
                f"&& python -m Gepetto.persistence seed --db governance"
            )
        self._db_path = path
        self._snapshot_hook = snapshot_hook

    def _fire_snapshot_hook(self, operation: str) -> None:
        """Best-effort post-success curation snapshot (BL-054 B3). Never raises:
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
        if name is not None and not name.strip():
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

    def set_workspace_root(
        self,
        slot: str,
        root: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Set the per-client ``workspace_root`` for a slot. ``None`` clears it.

        Replaces the legacy global ``service.yaml.workspace.root`` value
        with a per-client filesystem boundary stored in
        ``governance.db.clients.workspace_root``.

        Semantic of the stored value:
            ``None`` (NULL in DB) means "no active workspace boundary
            assigned for this client" — S1's ``check_access`` Step 0
            rejects every access attempt for clients with NULL boundary.
            NULL is the safe default; it does not mean "unrestricted
            access". Empty or whitespace-only strings are rejected with
            ``ValueError`` — they are ambiguous between "unset" and
            "typo" and must not silently reach the DB.

        Path-level semantics (existence on disk, canonicalisation,
        symlink resolution, containment) are deliberately NOT enforced
        here. They live in the S1 ``AccessService.check_access`` Step 0,
        co-located with the actual access check. This setter persists
        the operator-supplied string unchanged — same contract as
        ``set_display_name``.

        Idempotency: SQLite ``rowcount`` reflects matched rows, not
        changed rows; calling with the same value twice is a clean
        no-op at the data level (only ``updated_at`` / ``updated_by``
        change). The single-row UPDATE remains atomic via
        ``connect_write`` autocommit.
        """
        self._require_nonempty_actor(actor)
        if root is not None and not root.strip():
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

    def set_approval(
        self,
        slot: str,
        *,
        read: Optional[bool] = None,
        write: Optional[bool] = None,
        actor: str,
    ) -> None:
        """Update ``read_auto_approve`` / ``write_auto_approve`` flags.

        Partial updates are supported — the CLI path typically sets
        only one of the two (``--read on`` or ``--write on``). An
        all-``None`` call is a caller bug (CLI argparse fault, empty
        HTTP body, test typo) and raises ``ValueError``.
        """
        self._require_nonempty_actor(actor)
        if read is None and write is None:
            raise ValueError(
                "set_approval requires at least one of read/write to be set"
            )
        self._require_existing_client(slot)

        assignments: list[str] = []
        params: list[object] = []
        if read is not None:
            assignments.append("read_auto_approve = ?")
            params.append(1 if read else 0)
        if write is not None:
            assignments.append("write_auto_approve = ?")
            params.append(1 if write else 0)
        assignments.append("updated_at = datetime('now')")
        assignments.append("updated_by = ?")
        params.append(actor)
        params.append(slot)

        sql = (
            f"UPDATE clients SET {', '.join(assignments)} "
            f"WHERE client_id = ?"
        )
        self._execute_update(sql, tuple(params), slot=slot, operation="set_approval")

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
        """Set one of the four authorisation flags on a slot.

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

        Occupant columns reset to seed defaults:
          ``display_name``         → NULL
          ``read_auto_approve``    → 0
          ``write_auto_approve``   → 0
          ``max_lines``            → 0
          ``max_bytes``            → 0
          ``description``          → NULL
          ``workspace_root``       → NULL

        Structural columns are untouched: ``client_type``,
        ``visible_in_ui``, and the four authz flags.

        ``workspace_root`` is occupant-boundary state — it must not
        survive a slot clear, otherwise a re-populated slot would
        silently inherit the previous occupant's filesystem root.
        NULL is the safe default; S1's ``check_access`` Step 0
        rejects access for slots without a boundary, so a cleared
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
            "read_auto_approve = 0, "
            "write_auto_approve = 0, "
            "max_lines = 0, "
            "max_bytes = 0, "
            "description = NULL, "
            "workspace_root = NULL, "
            "updated_at = datetime('now'), "
            "updated_by = ? "
            "WHERE client_id = ?",
            (actor, slot),
            slot=slot,
        )

    # ------------------------------------------------------------------
    # Topology (BL-062 AP-3) — dynamic create / soft-delete
    # ------------------------------------------------------------------

    def create_client(
        self,
        client_id: str,
        client_kind: ClientKind,
        bindings: Sequence[BindingSpec],
        *,
        display_name: Optional[str] = None,
        actor: str,
    ) -> None:
        """Atomically create a client + its ``client_bindings`` rows.

        One transaction: the ``clients`` row and every binding land together
        or nothing does. Rejection order (each raises ``TopologyError``):

          1. malformed ``binding_value`` -> its OWN explicit error (NOT folded
             into MISSING_BINDING), validated via the AP-1 contract (§4).
          2. structural invariant (format / prefix<->kind / kind<->binding /
             at least one active valid binding) -> ``check_atomic_create_invariant``,
             ``TopologyError.failure`` carries the ``IdentityFailure``.
          3. duplicate: ``client_id`` already exists.

        This is the proper binding-writer that AP-2's capture stub deferred.
        """
        self._require_nonempty_actor(actor)

        # 1. Malformed binding_value -> explicit error, before the invariant.
        for b in bindings:
            if not is_valid_binding_value(b.binding_kind, b.binding_value):
                raise TopologyError(
                    f"invalid binding_value {b.binding_value!r} for "
                    f"{b.binding_kind.value}"
                )

        # 2. Structural invariant (invariant-in-store, not the CLI; §3.2).
        failure = check_atomic_create_invariant(client_id, client_kind, bindings)
        if failure is not None:
            raise TopologyError(
                f"create_client rejected: {failure.value}", failure=failure
            )

        # 3. Uniqueness.
        if self._client_exists(client_id):
            raise TopologyError(f"client {client_id!r} already exists")

        kind = client_kind.value
        with closing(connect_write(self._db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                conn.execute("BEGIN")
                conn.execute(
                    "INSERT INTO clients "
                    "(client_id, display_name, client_type, client_kind, "
                    "status, created_at, updated_at, updated_by) "
                    "VALUES (?, ?, ?, ?, 'active', datetime('now'), "
                    "datetime('now'), ?)",
                    (client_id, display_name, kind, kind, actor),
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

    def deactivate_client(self, client_id: str, *, actor: str) -> None:
        """Soft-delete: flip ``status`` to ``inactive``. Never removes the row
        (§3.2 soft-delete only; ``registry.runtime_instances`` FK).

        ``internal_0`` (Bootstrap-Admin) is protected -- deactivating the sole
        governance+registry singleton is a self-lockout, rejected with
        ``BOOTSTRAP_PROTECTED`` (§3.3).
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

        The durable binding-writer that AP-2's capture stub deferred. One
        transaction deletes every existing ``client_bindings`` row for the
        client and inserts exactly the passed set, all ``status='active'`` --
        NOT a status-flip. Re-applying the same set is a clean no-op (idempotent).

        Guard order (each rejection raises ``TopologyError``):

          1. ``_require_existing_client`` -- format + existence. This writer
             NEVER creates a client; ``create_client`` stays the only creator.
          2. empty-set guard: refuse ``replace(active_client, [])`` -- an active
             client must not be left with zero bindings (it would be unreachable).
          3. every ``binding_value`` valid per the AP-1 contract
             (``is_valid_binding_value``; CIDR ``strict=True`` inside).
          4. ``internal_0`` loopback guard: refuse if the call would drop an
             existing active loopback binding of the bootstrap slot.

        NOTE (BL-062 AP-3.5 resolution -- flagged for Mirko): this writer does
        NOT enforce a ``client_kind`` <-> ``binding_kind`` consistency check.
        The frozen concept (§4) and migration 006 place that constraint with
        the resolver (AP-4), not the schema or this writer, precisely so the
        transitional live topology -- external clients (``external_1`` /
        ``external_2``) still bound by ``ip_allowlist`` (``::1``) until AP-4
        migrates them to ``process_anchor`` -- is carried losslessly. Enforcing
        kind-consistency here would reject those rows and break the AP-2 rebuild
        path routed through this writer (``capture_delta.apply_delta``).

        The whole delete+insert runs under an explicit ``BEGIN`` with FK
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

        # 4. internal_0 loopback is unremovable (self-lockout guard). Every
        #    existing active loopback binding must reappear in the new set.
        if client_id == "internal_0":
            new_pairs = {
                (b.binding_kind.value, b.binding_value) for b in bindings
            }
            for kind, value in self._active_bindings(client_id):
                if (
                    kind == BindingKind.IP_ALLOWLIST.value
                    and _is_loopback_binding_value(value)
                    and (kind, value) not in new_pairs
                ):
                    raise TopologyError(
                        f"refusing to drop internal_0 loopback binding "
                        f"{value!r} (self-lockout guard)",
                        failure=IdentityFailure.BOOTSTRAP_PROTECTED,
                    )

        with closing(connect_write(self._db_path)) as conn:
            conn.execute("PRAGMA foreign_keys=ON")
            try:
                conn.execute("BEGIN")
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
        with closing(connect_read(self._db_path)) as conn:
            row = conn.execute(
                "SELECT 1 FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        return row is not None

    def _client_status(self, client_id: str) -> Optional[str]:
        """Return the ``status`` of a client row, or ``None`` if it is absent."""
        with closing(connect_read(self._db_path)) as conn:
            row = conn.execute(
                "SELECT status FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()
        return row[0] if row is not None else None

    def _active_bindings(self, client_id: str) -> list[tuple[str, str]]:
        """Return ``(binding_kind, binding_value)`` for the client's active
        bindings. Read-only; used by the ``internal_0`` loopback guard."""
        with closing(connect_read(self._db_path)) as conn:
            rows = conn.execute(
                "SELECT binding_kind, binding_value FROM client_bindings "
                "WHERE client_id = ? AND status = 'active'",
                (client_id,),
            ).fetchall()
        return [(r[0], r[1]) for r in rows]

    def _require_existing_client(self, client_id: str) -> None:
        """Gate for setters that mutate an existing client: valid format AND
        the row must exist. Replaces the retired ``slots.is_valid_slot``
        7-slot whitelist with format + DB existence (BL-062 AP-3, §3.2)."""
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
        a DB-integrity break (the seed guarantees all seven slot rows
        exist). Surfacing it as ``RuntimeError`` prevents silent
        no-ops from masking a corrupted database.
        """
        with closing(connect_write(self._db_path)) as conn:
            cur = conn.execute(sql, params)
            if cur.rowcount == 0:
                raise RuntimeError(
                    f"UPDATE matched zero rows for slot {slot!r} — "
                    f"governance.db may be missing seed rows"
                )
        if operation is not None:
            self._fire_snapshot_hook(operation)
