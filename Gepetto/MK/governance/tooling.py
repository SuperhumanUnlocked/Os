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
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Sole writer for MK/governance.db (Charter v0.7 §2 / KR-15). Six typed
#   setters update the seven seeded client rows; actor identity is a
#   mandatory per-call kwarg so updated_by reflects the true caller.
#   migrate_from_yaml imports clients.yaml + access.db.client_settings
#   atomically (BL-046 Slice 1 A-6).
# DocID: "bca6510a040000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Slots"
#   - "Gepetto.Persistence"
# DependsOn: []
# ---

"""GovernanceTooling — sole writer for MK/governance.db (BL-046 Slice 1 A-4 + A-6).

Implementation per Concept v0.5.2 §3.9 with execution-level refinements
recorded in the Slice 1 Progress Tracker:

- ``clear_slot`` is implemented and resets occupant data (display_name,
  active_profile_id, approvals, limits, description) to seed defaults
  while preserving structural columns (client_type, visible_in_ui, the
  four authz flags). ``internal_0`` — the designated Bootstrap-Admin
  slot (Charter v0.7 §3.3) — is rejected with ``ValueError``; it must
  not end up in a half-empty state.
- ``actor`` is a mandatory per-call keyword argument on every setter.
  An empty or whitespace-only actor is rejected as ``ValueError``
  (garbage-in/garbage-out for the audit trail is not acceptable).
- ``set_display_name`` and ``set_active_profile`` accept ``None`` as
  a deliberate clear; they reject empty and whitespace-only strings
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

``migrate_from_yaml`` is the sole exception: it wraps its four UPDATEs
in an explicit ``BEGIN IMMEDIATE`` / ``COMMIT`` block because atomicity
is a hard requirement (the four clients must land as a unit or not at
all). This deviation is documented per call-site, not hidden.

Every successful setter records ``updated_at = datetime('now')`` and
``updated_by = actor`` as part of the same UPDATE, so the audit trail
in ``governance.db`` remains truthful regardless of caller.

Threading: not thread-safe beyond SQLite's own guarantees. Each setter
call opens, uses, and closes a fresh connection. Callers must not
share a single ``GovernanceTooling`` instance's in-flight state across
threads.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Optional

import yaml  # pyyaml is already a transitive project dependency (EC/file_service)

from Gepetto.persistence._db import connect_write

from .slots import is_valid_slot


# Whitelist of columns writable via ``set_authz_flag``. SQL identifiers
# cannot be parameterised by sqlite3, so membership check followed by
# safe interpolation is the only defensible path.
_AUTHZ_FLAGS: frozenset[str] = frozenset({
    "ollama_authorized",
    "worker_authorized",
    "governance_authorized",
    "registry_authorized",
})

# Whitelist of values accepted by ``set_policy_role`` and by the
# ``type`` → ``policy_role`` mapping in ``migrate_from_yaml``. SQLite
# ALTER TABLE ADD COLUMN cannot carry a CHECK constraint (§3.5), so
# enum enforcement lives in the Python layer — consistent with the
# slot-ID validation pattern (§3.4). ``NULL`` is permitted at the DB
# layer (reserved slots) but is not a member of this set; callers
# pass ``None`` explicitly to clear.
POLICY_ROLES: frozenset[str] = frozenset({"external", "local_remote", "admin"})

# ----------------------------------------------------------------------
# Constants for migrate_from_yaml (A-6 / Concept v0.5.2 §3.9)
# ----------------------------------------------------------------------

# Hardcoded mapping from legacy YAML client keys to 7-slot identifiers.
# The YAML file is deleted in E-1, so this table is the single source of
# truth for the translation. Any YAML top-level key outside this mapping
# raises ValueError in migrate_from_yaml (Q12).
_YAML_TO_SLOT: dict[str, str] = {
    "claude_desktop":  "external_1",
    "chatgpt_desktop": "external_2",
    "spark_llm":       "internal_2",
    "gepetto_ui":      "internal_0",
}

# Confirmation values accepted in clients.yaml. ``auto`` maps to
# ``*_auto_approve = 1``; ``always`` and ``require`` both map to 0. Any
# other string triggers ValueError (Q3 / Concept §3.9).
_VALID_CONFIRMATION_VALUES: frozenset[str] = frozenset(
    {"auto", "always", "require"}
)

# Slots the idempotency guard protects against re-run (Q11 / Concept §3.6).
# ``internal_0`` is excluded by design — its ``display_name`` is set by the
# seed, not by migration, so guarding on ``display_name IS NOT NULL`` there
# would misclassify every fresh DB as ``already migrated``.
_GUARDED_SLOTS: tuple[str, ...] = ("external_1", "external_2", "internal_2")


class GovernanceTooling:
    """Sole writer for MK/governance.db (Charter v0.7 §2 / KR-15).

    All state-changing operations on governance data funnel through
    this class. No other code path writes SQL to ``governance.db``
    directly. Callers: governance CLI (A-5), S1 ``/ops/clients``
    handler (C-3), migration CLI (A-6).
    """

    def __init__(self, db_path: Path) -> None:
        path = Path(db_path)
        if not path.exists():
            raise FileNotFoundError(
                f"MK governance DB not found at {path}. "
                f"Bootstrap with: "
                f"python -m Gepetto.persistence migrate up --db governance "
                f"&& python -m Gepetto.persistence seed --db governance"
            )
        self._db_path = path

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
        self._require_valid_slot(slot)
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

        BL-051 AP-1 (Concept v0.8.3 §2.2 + AP-1). Replaces the global
        ``service.yaml.workspace.root`` value with a per-client filesystem
        boundary stored in ``governance.db.clients.workspace_root``.

        Semantic of the stored value:
            ``None`` (NULL in DB) means "no active workspace boundary
            assigned for this client" — AP-6 makes ``check_access`` Step 0
            reject every access attempt for clients with NULL boundary.
            NULL is the safe default; it does not mean "unrestricted
            access". Empty or whitespace-only strings are rejected with
            ``ValueError`` — they are ambiguous between "unset" and
            "typo" and must not silently reach the DB.

        Path-level semantics (existence on disk, canonicalisation,
        symlink resolution, containment) are deliberately NOT enforced
        here. They live in AP-6's ``AccessService.check_access`` Step 0,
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
        self._require_valid_slot(slot)
        self._execute_update(
            "UPDATE clients SET workspace_root = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (root, actor, slot),
            slot=slot,
        )

    def set_policy_role(
        self,
        slot: str,
        role: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Set the ``policy_role`` for a slot. ``None`` clears it.

        ``policy_role`` is the zone-policy classification dimension
        (Charter v0.7.1 §3.3) — it is orthogonal to ``client_type`` and
        to the authz flags. Values map 1:1 to ``zones.yaml`` keys.

        ``role`` must be either ``None`` (clear) or a member of
        ``POLICY_ROLES``. Empty or whitespace-only strings are rejected
        with ``ValueError`` — they are ambiguous between "unset" and
        "typo" (same rule as ``set_display_name``).

        Unlike ``set_display_name``, this setter does NOT protect
        ``internal_0`` from being reset to ``None``: ``internal_0``'s
        role is set by Migration 002 (not by the seed), and a future
        admin-level reconfiguration is a legitimate operator act.
        ``clear_slot`` deliberately does not touch ``policy_role``
        (§3.9) so the two paths cannot collide.
        """
        self._require_nonempty_actor(actor)
        if role is not None:
            if not isinstance(role, str) or not role.strip():
                raise ValueError(
                    "policy_role must be a non-empty, non-whitespace "
                    "string; use None to clear"
                )
            if role not in POLICY_ROLES:
                raise ValueError(
                    f"unknown policy_role {role!r}; "
                    f"must be one of {sorted(POLICY_ROLES)} or None"
                )
        self._require_valid_slot(slot)
        self._execute_update(
            "UPDATE clients SET policy_role = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (role, actor, slot),
            slot=slot,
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
        self._require_valid_slot(slot)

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
        self._execute_update(sql, tuple(params), slot=slot)

    def set_active_profile(
        self,
        slot: str,
        profile_id: Optional[str],
        *,
        actor: str,
    ) -> None:
        """Bind (or clear) the active profile for a slot.

        ``profile_id`` is NOT validated against ``EC/registry.db``:
        cross-database referential integrity is a Slice 2 concern.
        This layer persists whatever the caller supplies. Empty or
        whitespace-only strings are rejected (``ValueError``); use
        ``None`` explicitly to clear a binding.
        """
        self._require_nonempty_actor(actor)
        if profile_id is not None and not profile_id.strip():
            raise ValueError(
                "profile_id must be a non-empty, non-whitespace string; "
                "use None to clear"
            )
        self._require_valid_slot(slot)
        self._execute_update(
            "UPDATE clients SET active_profile_id = ?, "
            "updated_at = datetime('now'), updated_by = ? "
            "WHERE client_id = ?",
            (profile_id, actor, slot),
            slot=slot,
        )

    def set_limits(
        self,
        slot: str,
        *,
        max_lines: Optional[int] = None,
        max_bytes: Optional[int] = None,
        allow_full_file: Optional[bool] = None,
        actor: str,
    ) -> None:
        """Update output limits.

        At least one kwarg must be non-``None`` — otherwise
        ``ValueError``. Negative ``max_lines`` or ``max_bytes`` are
        rejected (policy-undefined, always caller error). ``0``
        remains valid; its interpretation lives in the policy engine.
        """
        self._require_nonempty_actor(actor)
        if (
            max_lines is None
            and max_bytes is None
            and allow_full_file is None
        ):
            raise ValueError(
                "set_limits requires at least one of "
                "max_lines/max_bytes/allow_full_file to be set"
            )
        if max_lines is not None and max_lines < 0:
            raise ValueError(f"max_lines must be >= 0, got {max_lines}")
        if max_bytes is not None and max_bytes < 0:
            raise ValueError(f"max_bytes must be >= 0, got {max_bytes}")
        self._require_valid_slot(slot)

        assignments: list[str] = []
        params: list[object] = []
        if max_lines is not None:
            assignments.append("max_lines = ?")
            params.append(max_lines)
        if max_bytes is not None:
            assignments.append("max_bytes = ?")
            params.append(max_bytes)
        if allow_full_file is not None:
            assignments.append("allow_full_file = ?")
            params.append(1 if allow_full_file else 0)
        assignments.append("updated_at = datetime('now')")
        assignments.append("updated_by = ?")
        params.append(actor)
        params.append(slot)

        sql = (
            f"UPDATE clients SET {', '.join(assignments)} "
            f"WHERE client_id = ?"
        )
        self._execute_update(sql, tuple(params), slot=slot)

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
        self._require_valid_slot(slot)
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
        )

    def clear_slot(self, slot: str, *, actor: str) -> None:
        """Reset occupant data for a slot while preserving structure.

        Occupant columns reset to seed defaults:
          ``display_name``         → NULL
          ``active_profile_id``    → NULL
          ``read_auto_approve``    → 0
          ``write_auto_approve``   → 0
          ``max_lines``            → 0
          ``max_bytes``            → 0
          ``allow_full_file``      → 0
          ``description``          → NULL
          ``workspace_root``       → NULL  (BL-051 AP-1)

        Structural columns are untouched: ``client_type``,
        ``visible_in_ui``, and the four authz flags.

        ``workspace_root`` is occupant-boundary state — it must not
        survive a slot clear, otherwise a re-populated slot would
        silently inherit the previous occupant's filesystem root.
        NULL is the safe default; AP-6's ``check_access`` Step 0
        rejects access for slots without a boundary, so a cleared
        slot is correctly inaccessible until re-configured via
        ``set_workspace_root``.

        ``internal_0`` is the Bootstrap-Admin slot (Charter v0.7 §3.3)
        and is rejected with ``ValueError`` — clearing it would leave
        a privileged slot in a half-empty state. Individual setters
        must be used if a specific field on ``internal_0`` really
        needs to change.
        """
        self._require_nonempty_actor(actor)
        if slot == "internal_0":
            raise ValueError(
                "internal_0 is the Bootstrap-Admin slot and cannot be cleared; "
                "use individual setters for targeted changes"
            )
        self._require_valid_slot(slot)
        self._execute_update(
            "UPDATE clients SET "
            "display_name = NULL, "
            "active_profile_id = NULL, "
            "read_auto_approve = 0, "
            "write_auto_approve = 0, "
            "max_lines = 0, "
            "max_bytes = 0, "
            "allow_full_file = 0, "
            "description = NULL, "
            "workspace_root = NULL, "
            "updated_at = datetime('now'), "
            "updated_by = ? "
            "WHERE client_id = ?",
            (actor, slot),
            slot=slot,
        )

    # ------------------------------------------------------------------
    # Migration (A-6 stub)
    # ------------------------------------------------------------------

    def migrate_from_yaml(
        self,
        yaml_path: Path,
        *,
        access_db: Optional[Path] = None,
        dry_run: bool = False,
        actor: str = "migration",
    ) -> dict:
        """Import ``clients.yaml`` (+ ``access.db.client_settings``) into governance.db.

        Sole writer path for the 4-client YAML migration (Concept v0.5.2
        §3.9). Design decisions Q1–Q13 are recorded in the Slice 1
        Progress Tracker; the most load-bearing ones are reflected below.

        Args:
            yaml_path: Path to ``Gepetto/MK/policies/clients.yaml``. Must
                exist; ``FileNotFoundError`` otherwise.
            access_db: Optional path to S1's ``access.db``. When provided,
                ``client_settings`` is read and its values win over the
                YAML-derived confirmation flags (Q4). If the file is
                missing, or the ``client_settings`` table is absent,
                migration aborts — no silent fallback (Q9). ``None``
                selects a YAML-only path that is *deliberately* for the
                library/unit-test API only; the CLI never passes ``None``.
            dry_run: when ``True``, compute the full plan (including the
                occupied-slot guard check) and return it without writing
                to ``governance.db``.
            actor: recorded as ``updated_by`` on every UPDATE. Must be a
                non-empty, non-whitespace string; ``ValueError`` otherwise.

        Returns:
            A dict with keys ``dry_run``, ``yaml_path``, ``access_db``,
            and either ``plan`` (dry-run) or ``applied`` (real run).
            The plan / applied value is a ``{slot_id: {column: value}}``
            mapping covering only the four migration-populated slots.

        Raises:
            FileNotFoundError: ``yaml_path`` missing, or ``access_db``
                provided but absent on disk.
            RuntimeError: ``client_settings`` table absent in an otherwise
                existing ``access_db``; occupied-slot guard triggered
                (Q11); an UPDATE matched zero rows (seed row missing).
            ValueError: unknown YAML client key (Q12); unknown
                confirmation value (Q3); empty/whitespace actor; YAML
                structure lacks the top-level ``clients:`` mapping.

        Transaction model:
            All per-slot UPDATEs are issued inside a single explicit
            ``BEGIN IMMEDIATE`` / ``COMMIT`` block (Q7). This is the
            sole deviation from the autocommit-per-setter pattern used
            elsewhere in this class; atomicity is mandatory because a
            half-applied migration would leave ``governance.db`` in a
            visibly inconsistent state (e.g. Claude migrated, ChatGPT
            not). On any exception mid-transaction, ``ROLLBACK`` is
            issued before the exception propagates.

        Note on the ``access_db=None`` path:
            It exists so unit tests can exercise the YAML-only branch
            without needing to materialise a real ``access.db`` fixture
            with the ``client_settings`` table. The CLI (A-6) always
            resolves a concrete default path and passes it through —
            the library escape hatch is intentionally not reachable
            from the operator surface (Q9).
        """
        self._require_nonempty_actor(actor)
        yaml_path = Path(yaml_path)
        if not yaml_path.exists():
            raise FileNotFoundError(
                f"YAML file not found: {yaml_path}"
            )

        # Validate access.db up front (Q9). Failing late, mid-plan, would
        # leave the operator wondering whether any state was touched.
        access_db_resolved: Optional[Path] = None
        if access_db is not None:
            access_db_resolved = Path(access_db)
            if not access_db_resolved.exists():
                raise FileNotFoundError(
                    f"access.db not found at {access_db_resolved}. "
                    f"Migration aborted — UI-driven overrides in "
                    f"client_settings would be lost if we proceeded "
                    f"with YAML-only. Re-run with a valid --access-db."
                )
            self._require_client_settings_table(access_db_resolved)

        # Build the in-memory plan from YAML, then let access.db override
        # the two approval flags (Q4). The plan is the single structure
        # the guard check, the dry-run return, and the apply step all read.
        with open(yaml_path, "r", encoding="utf-8") as f:
            yaml_data = yaml.safe_load(f) or {}
        plan = self._build_migration_plan(yaml_data)
        if access_db_resolved is not None:
            self._apply_access_db_overrides(access_db_resolved, plan)

        # Idempotency guard — refuse to overwrite already-migrated slots
        # (Q11). ``internal_0`` is exempt; see _GUARDED_SLOTS.
        occupied = self._check_occupied_slots()
        if occupied:
            raise RuntimeError(
                f"Migration refused: guarded slots already populated "
                f"(display_name IS NOT NULL): {', '.join(occupied)}. "
                f"Use `python -m Gepetto.MK.governance client clear "
                f"<slot>` for each listed slot to explicitly opt in "
                f"to re-migration."
            )

        result: dict = {
            "dry_run": dry_run,
            "yaml_path": str(yaml_path),
            "access_db": (
                str(access_db_resolved) if access_db_resolved else None
            ),
        }
        if dry_run:
            result["plan"] = plan
            return result

        self._apply_plan_transactional(plan, actor)
        result["applied"] = plan
        return result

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

    @staticmethod
    def _require_valid_slot(slot: str) -> None:
        """Reject unknown slot strings early, before any SQL is built."""
        if not is_valid_slot(slot):
            raise ValueError(
                f"unknown slot {slot!r}; "
                f"must be a member of the 7-slot universe"
            )

    def _execute_update(
        self,
        sql: str,
        params: tuple,
        *,
        slot: str,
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

    # ------------------------------------------------------------------
    # Internals — migrate_from_yaml (A-6)
    # ------------------------------------------------------------------

    @staticmethod
    def _require_client_settings_table(access_db: Path) -> None:
        """Verify ``client_settings`` exists in the provided access.db.

        Raises ``RuntimeError`` otherwise. The explicit failure
        preserves the Q9 contract: UI-driven overrides must never be
        silently skipped — an operator who pointed the CLI at an
        ``access.db`` without that table has misconfigured something
        and deserves to see it.
        """
        with closing(sqlite3.connect(str(access_db))) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'client_settings'"
            ).fetchone()
        if row is None:
            raise RuntimeError(
                f"Table 'client_settings' not found in {access_db}. "
                f"Migration aborted — cannot reconcile UI-driven "
                f"overrides. Start the file_service once so it creates "
                f"the table, or pass a different --access-db."
            )

    @staticmethod
    def _build_migration_plan(yaml_data: dict) -> dict[str, dict]:
        """Translate the YAML ``clients:`` dict into a per-slot plan.

        One entry per YAML-declared client, keyed by slot ID. Unknown
        YAML keys raise ``ValueError`` (Q12). The plan for
        ``internal_0`` carries no ``display_name`` entry — the seed
        value wins (Q10).
        """
        yaml_clients = yaml_data.get("clients")
        if not isinstance(yaml_clients, dict):
            raise ValueError(
                "YAML structure invalid: expected top-level 'clients:' "
                "mapping"
            )

        plan: dict[str, dict] = {}
        for yaml_key, cdata in yaml_clients.items():
            if yaml_key not in _YAML_TO_SLOT:
                raise ValueError(
                    f"Unknown YAML client {yaml_key!r}; must be one of "
                    f"{sorted(_YAML_TO_SLOT)}"
                )
            slot = _YAML_TO_SLOT[yaml_key]
            plan[slot] = GovernanceTooling._build_plan_entry(
                yaml_key, cdata or {}, slot
            )
        return plan

    @staticmethod
    def _build_plan_entry(
        yaml_key: str,
        cdata: dict,
        slot: str,
    ) -> dict:
        """Extract one slot's update dict from a single YAML client entry.

        Most fields are optional at the YAML layer — whatever the file
        declares is migrated; whatever it omits is left at seed defaults.
        ``display_name`` is the one exception: it is required in the
        YAML for every migration-populated slot (``external_1``,
        ``external_2``, ``internal_2``) and sourced directly from
        ``cdata``. ``internal_0`` is excluded — the seed value
        ``"Gepetto_UI"`` wins (Q10); any YAML-supplied value is
        silently ignored.
        """
        entry: dict = {}

        # display_name: required in YAML for migration-populated slots
        # (external_1/2, internal_2). ``internal_0`` is excluded — the
        # seed value "Gepetto_UI" wins (Concept §3.6 / Q10); any
        # YAML-supplied value for ``internal_0`` is silently ignored.
        if slot != "internal_0":
            yaml_display_name = cdata.get("display_name")
            if (
                not isinstance(yaml_display_name, str)
                or not yaml_display_name.strip()
            ):
                raise ValueError(
                    f"{yaml_key}.display_name must be a non-empty string "
                    f"for migration-populated slots; got "
                    f"{yaml_display_name!r}"
                )
            entry["display_name"] = yaml_display_name

        # policy_role: sourced from YAML `type` field, validated against
        # POLICY_ROLES. Required for migration-populated slots
        # (external_1/2, internal_2); for internal_0 the seed/Migration-002
        # value 'admin' wins (same principle as display_name — Q10).
        if slot != "internal_0":
            yaml_type = cdata.get("type")
            if (
                not isinstance(yaml_type, str)
                or yaml_type not in POLICY_ROLES
            ):
                raise ValueError(
                    f"{yaml_key}.type must be one of "
                    f"{sorted(POLICY_ROLES)} for migration-populated "
                    f"slots; got {yaml_type!r}"
                )
            entry["policy_role"] = yaml_type

        if "description" in cdata:
            entry["description"] = cdata["description"]

        limits = cdata.get("limits") or {}
        if "max_lines" in limits:
            entry["max_lines"] = int(limits["max_lines"])
        if "max_bytes" in limits:
            entry["max_bytes"] = int(limits["max_bytes"])
        if "allow_full_file" in limits:
            entry["allow_full_file"] = (
                1 if limits["allow_full_file"] else 0
            )

        confirmation = cdata.get("confirmation") or {}
        read_val = confirmation.get("read")
        if read_val is not None:
            if read_val not in _VALID_CONFIRMATION_VALUES:
                raise ValueError(
                    f"{yaml_key}.confirmation.read = {read_val!r}; "
                    f"must be one of "
                    f"{sorted(_VALID_CONFIRMATION_VALUES)}"
                )
            entry["read_auto_approve"] = 1 if read_val == "auto" else 0

        write_val = confirmation.get("write")
        if write_val is not None:
            if write_val not in _VALID_CONFIRMATION_VALUES:
                raise ValueError(
                    f"{yaml_key}.confirmation.write = {write_val!r}; "
                    f"must be one of "
                    f"{sorted(_VALID_CONFIRMATION_VALUES)}"
                )
            entry["write_auto_approve"] = 1 if write_val == "auto" else 0

        return entry

    @staticmethod
    def _apply_access_db_overrides(
        access_db: Path,
        plan: dict[str, dict],
    ) -> None:
        """Let access.db.client_settings win over YAML for approvals (Q4).

        Reads ``client_settings`` keyed by the legacy client IDs (same
        keys as ``_YAML_TO_SLOT``) and overwrites the two approval
        columns in the in-memory plan. Legacy rows with no YAML
        counterpart are skipped silently — ``access.db`` may carry
        stale entries from superseded clients, and refusing on that
        ground would be operator-hostile.
        """
        with closing(sqlite3.connect(str(access_db))) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT client_id, read_auto_approve, write_auto_approve "
                "FROM client_settings"
            ).fetchall()

        for row in rows:
            legacy_id = row["client_id"]
            slot = _YAML_TO_SLOT.get(legacy_id)
            if slot is None or slot not in plan:
                continue
            plan[slot]["read_auto_approve"] = int(row["read_auto_approve"])
            plan[slot]["write_auto_approve"] = int(row["write_auto_approve"])

    def _check_occupied_slots(self) -> list[str]:
        """Return guarded slots with ``display_name IS NOT NULL`` (Q11).

        Only ``external_1`` / ``external_2`` / ``internal_2`` are queried;
        ``internal_0`` is excluded by design (see ``_GUARDED_SLOTS``).
        """
        placeholders = ",".join("?" for _ in _GUARDED_SLOTS)
        with closing(connect_write(self._db_path)) as conn:
            rows = conn.execute(
                f"SELECT client_id FROM clients "
                f"WHERE client_id IN ({placeholders}) "
                f"  AND display_name IS NOT NULL "
                f"ORDER BY client_id",
                _GUARDED_SLOTS,
            ).fetchall()
        return [r[0] for r in rows]

    def _apply_plan_transactional(
        self,
        plan: dict[str, dict],
        actor: str,
    ) -> None:
        """Apply every slot update inside a single transaction (Q7).

        This is the sole deliberate exception to the per-setter
        autocommit pattern. The four clients must land as a unit —
        partial application would leave governance.db in a visibly
        inconsistent state (e.g. Claude migrated but ChatGPT not).

        ``BEGIN IMMEDIATE`` acquires the write lock eagerly, so a
        concurrent writer blocks here rather than mid-transaction,
        which keeps error semantics simple: either we own the lock
        and commit, or we fail before any UPDATE has been issued.

        An empty ``plan`` is legal (e.g. YAML with ``clients: {}``):
        the method issues BEGIN, writes nothing, and COMMITs a
        zero-statement transaction. SQLite handles this cleanly.
        """
        with closing(connect_write(self._db_path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                for slot, entry in plan.items():
                    if not entry:
                        continue
                    columns = list(entry.keys())
                    assignments = [f"{c} = ?" for c in columns]
                    params: list[object] = [entry[c] for c in columns]
                    assignments.append("updated_at = datetime('now')")
                    assignments.append("updated_by = ?")
                    params.append(actor)
                    params.append(slot)
                    sql = (
                        f"UPDATE clients SET {', '.join(assignments)} "
                        f"WHERE client_id = ?"
                    )
                    cur = conn.execute(sql, params)
                    if cur.rowcount == 0:
                        raise RuntimeError(
                            f"UPDATE matched zero rows for slot "
                            f"{slot!r} during migrate_from_yaml — "
                            f"governance.db may be missing seed rows"
                        )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
