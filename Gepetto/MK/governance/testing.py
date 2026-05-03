# ---
# Header_Standard: "V1.4"
# Title: "MK Governance Test DB Fabric"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Testing"
# FilePath: "Gepetto/MK/governance/testing.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Test-only factory for ephemeral MK/governance.db instances. Consumes
#   the canonical Persistence API (MigrationRunner + apply_seeds) and
#   the real repo migrations + seed directories; no SQL duplication, no
#   parallel migration logic. Built for BL-046 Slice 1 C-2 test fixtures.
# Version: "1.0.0"
# DocID: "bca6510a060000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.Persistence.Runner"
#   - "Gepetto.Persistence.Seed"
#   - "Gepetto.MK.Governance.Tooling"
# DependsOn: []
# ---

"""MK governance test-DB fabric (BL-046 Slice 1 C-2).

Single public entry point: :func:`make_test_governance_db`. Every other
symbol is an implementation detail.

Scope bounds (ChatGPT review 2026-04-24):
- Test-DB factory only. No production logic belongs here.
- No parallel GovernanceTooling implementation. Slot activation uses
  the real :class:`~Gepetto.MK.governance.tooling.GovernanceTooling`.
- No parallel migration logic. Migration application uses the real
  :class:`~Gepetto.persistence.runner.MigrationRunner` against the
  repo's ``migrations/`` directory. Seed application uses the real
  :func:`~Gepetto.persistence.seed.apply_seeds` against the repo's
  ``seeds/`` directory.

The module deliberately does NOT import pytest. Callers (pytest
fixtures) pass in a destination ``Path`` — typically ``tmp_path``.

Rationale: keeping this module in the MK package (not in a test-tree
subdirectory) follows the emerging pattern from BL-047 (Registry test
helper promotion). Cross-tree imports of ``_helpers.py``-style private
modules are not a stable foundation for fixture reuse.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

from .tooling import GovernanceTooling


# ---------------------------------------------------------------------------
# Constants — resolved once at import time against the repo layout.
# Keep in sync with ``Gepetto.persistence.cli._DEFAULT_DB_REGISTRY['governance']``.
# ---------------------------------------------------------------------------

# This module lives at <repo>/Gepetto/MK/governance/testing.py
_MODULE_DIR = Path(__file__).resolve().parent

#: Repo-relative path to the canonical migrations directory for governance.
_MIGRATIONS_DIR: Path = _MODULE_DIR / "migrations"

#: Repo-relative path to the canonical seeds directory for governance.
_SEEDS_DIR: Path = _MODULE_DIR / "seeds"

#: Schema version produced by applying all canonical migrations (v2 as of A-8).
#: Computed dynamically at call time via ``MigrationRunner.discover_migrations``
#: so this module stays in sync with future migration additions without edits.


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotActivation:
    """One slot-activation instruction for :func:`make_test_governance_db`.

    Applied after the DB is migrated + seeded. Mirrors the GovernanceTooling
    setter surface; each field maps to one setter invocation if non-None.

    Attributes:
        slot:                  Slot ID (e.g. ``"external_1"``, ``"internal_2"``).
                               Must be one of the 7 fixed slot identifiers.
        display_name:          Sets ``display_name`` via
                               :meth:`GovernanceTooling.set_display_name`. Use
                               ``None`` to skip (slot stays at seed default).
        policy_role:           Sets ``policy_role`` via
                               :meth:`GovernanceTooling.set_policy_role`. One of
                               ``"external" | "local_remote" | "admin"`` or
                               ``None`` to skip.
        read_auto_approve:     If not ``None``, sets the ``read_auto_approve``
                               Boolean via :meth:`GovernanceTooling.set_approval`.
        write_auto_approve:    If not ``None``, sets the ``write_auto_approve``
                               Boolean via :meth:`GovernanceTooling.set_approval`.
        governance_authorized: If not ``None``, sets the ``governance_authorized``
                               Boolean via :meth:`GovernanceTooling.set_authz_flag`.
                               Required for /ops/* endpoint test fixtures since
                               BL-046 Slice 1 C-3 (Q3-B / DR-4).
        workspace_root:        BL-051 AP-6. If not ``None``, sets the
                               ``workspace_root`` via
                               :meth:`GovernanceTooling.set_workspace_root`.
                               If ``None`` AND the slot is bound
                               (``display_name is not None``) AND the
                               factory was called with
                               ``default_workspace_root`` set, the default
                               is applied. Reserved/unbound slots stay NULL.
    """

    slot: str
    display_name: Optional[str] = None
    policy_role: Optional[str] = None
    read_auto_approve: Optional[bool] = None
    write_auto_approve: Optional[bool] = None
    governance_authorized: Optional[bool] = None
    workspace_root: Optional[str] = None


def make_test_governance_db(
    tmp_path: Path,
    *,
    activate: Optional[Iterable[SlotActivation]] = None,
    default_workspace_root: Optional[Path] = None,
    filename: str = "governance.db",
    actor: str = "test_fixture",
) -> Path:
    """Build a fresh MK/governance.db under ``tmp_path`` ready for consumption.

    Applies every migration in the canonical repo ``migrations/`` directory
    and every seed in the canonical ``seeds/`` directory. The resulting DB
    is functionally identical to what ``python -m Gepetto.persistence
    migrate up --db governance && python -m Gepetto.persistence seed --db
    governance`` produces live — only the target path differs.

    After migrate+seed, each :class:`SlotActivation` in ``activate`` runs
    through :class:`GovernanceTooling`. The 7 seeded slot rows are already
    present (Seed 001 creates all 7 unconditionally); activation only sets
    occupant fields on the existing rows.

    Args:
        tmp_path:   Destination directory. Typically a pytest ``tmp_path``.
                    The ``filename`` will be created under it. Must exist
                    and be a directory.
        activate:   Optional slot activations. Each one triggers the
                    minimum set of GovernanceTooling setters for its
                    non-None fields. Order within the iterable is preserved.
        default_workspace_root: BL-051 AP-6 — optional default workspace
                    boundary applied to every bound slot (``display_name
                    is not None``) whose ``SlotActivation.workspace_root``
                    is ``None``. Reserved/unbound slots stay NULL.
                    Slots with an explicit non-None ``workspace_root``
                    on the activation override this default. Mirrors the
                    Concept §AP-1 pre-fill heuristic (``WHERE display_name
                    IS NOT NULL AND workspace_root IS NULL``).
        filename:   Filename for the DB inside ``tmp_path``. Default
                    ``"governance.db"`` matches the canonical path leaf.
        actor:      ``updated_by`` value stamped on every activation UPDATE.
                    Default ``"test_fixture"`` keeps test-produced rows
                    visibly distinct from migration or operator writes.

    Returns:
        Absolute :class:`Path` to the created DB file.

    Raises:
        NotADirectoryError: ``tmp_path`` does not exist or is not a directory.
        RuntimeError:       Migration or seed application failed. The
                            underlying error from ``MigrationRunner`` or
                            ``apply_seeds`` is chained as ``__cause__``.
        ValueError:         A :class:`SlotActivation` contains an invalid
                            field value (propagated from GovernanceTooling).

    Example:
        >>> db = make_test_governance_db(
        ...     tmp_path,
        ...     activate=[
        ...         SlotActivation(
        ...             slot="external_1",
        ...             display_name="Claude",
        ...             policy_role="external",
        ...         ),
        ...         SlotActivation(
        ...             slot="internal_2",
        ...             display_name="Spark",
        ...             policy_role="local_remote",
        ...             read_auto_approve=True,
        ...         ),
        ...     ],
        ... )
    """
    if not tmp_path.exists() or not tmp_path.is_dir():
        raise NotADirectoryError(
            f"tmp_path must be an existing directory: {tmp_path}"
        )

    db_path = tmp_path / filename

    # --- 1. Migrate -------------------------------------------------------
    runner = MigrationRunner(db_path, _MIGRATIONS_DIR)
    try:
        runner.migrate_up()
    except Exception as exc:
        raise RuntimeError(
            f"make_test_governance_db: migrate_up failed on {db_path}"
        ) from exc

    # Expected version = highest discovered migration. Computed here, not
    # hardcoded, so adding Migration 003+ needs no edit in this module.
    migrations = runner.discover_migrations()
    if not migrations:
        # Defensive: MigrationRunner would normally have raised already.
        raise RuntimeError(
            f"make_test_governance_db: no migrations found in "
            f"{_MIGRATIONS_DIR}"
        )
    expected_version = max(m.version for m in migrations)

    # --- 2. Seed ----------------------------------------------------------
    try:
        apply_seeds(
            db_path,
            seeds_dir=_SEEDS_DIR,
            expected_version=expected_version,
            db_name="governance",
        )
    except Exception as exc:
        raise RuntimeError(
            f"make_test_governance_db: apply_seeds failed on {db_path}"
        ) from exc

    # --- 3. Activate requested slots --------------------------------------
    if activate:
        tooling = GovernanceTooling(db_path)
        default_root_str = (
            str(default_workspace_root)
            if default_workspace_root is not None
            else None
        )
        for act in activate:
            _apply_activation(
                tooling,
                act,
                actor=actor,
                default_workspace_root=default_root_str,
                db_path=db_path,
            )

    return db_path


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _apply_activation(
    tooling: GovernanceTooling,
    activation: SlotActivation,
    *,
    actor: str,
    default_workspace_root: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    """Invoke the minimum GovernanceTooling setters for one activation.

    Each non-None field triggers exactly one setter call. Field order is
    fixed (display_name → policy_role → approvals → workspace_root) so a
    partial failure leaves a predictable intermediate state — helpful for
    test diagnostics when an activation raises.

    BL-051 AP-6 workspace_root resolution (heuristic β'):
        1. Explicit ``activation.workspace_root`` wins.
        2. Else, if the slot is bound — either via this activation
           (``display_name is not None``) OR pre-bound in the seeded DB
           (e.g. ``internal_0`` carries ``display_name='Gepetto_UI'``
           from Seed 001 + Migration 002) — AND ``default_workspace_root``
           is provided → apply the default.
        3. Else → leave at NULL (reserved/unbound slot semantics).

    The pre-bound check requires a DB read (``db_path``). When ``db_path``
    is omitted, only step 2's first branch applies, preserving the
    original behaviour for callers that have not adopted the seed-aware
    heuristic.
    """
    if activation.display_name is not None:
        tooling.set_display_name(
            activation.slot,
            activation.display_name,
            actor=actor,
        )
    if activation.policy_role is not None:
        tooling.set_policy_role(
            activation.slot,
            activation.policy_role,
            actor=actor,
        )
    if (
        activation.read_auto_approve is not None
        or activation.write_auto_approve is not None
    ):
        tooling.set_approval(
            activation.slot,
            read=activation.read_auto_approve,
            write=activation.write_auto_approve,
            actor=actor,
        )
    if activation.governance_authorized is not None:
        tooling.set_authz_flag(
            activation.slot,
            "governance_authorized",
            activation.governance_authorized,
            actor=actor,
        )
    # BL-051 AP-6: workspace_root resolution (heuristic β').
    # Explicit activation value wins. Otherwise, the slot is considered
    # bound if either this activation supplied a display_name OR the seeded
    # DB row already carries one (e.g. internal_0 = 'Gepetto_UI'). Bound
    # slots receive the default if one was provided. Reserved slots stay NULL.
    effective_root: Optional[str]
    if activation.workspace_root is not None:
        effective_root = activation.workspace_root
    elif default_workspace_root is not None and (
        activation.display_name is not None
        or _is_db_bound(db_path, activation.slot)
    ):
        effective_root = default_workspace_root
    else:
        effective_root = None
    if effective_root is not None:
        tooling.set_workspace_root(
            activation.slot,
            effective_root,
            actor=actor,
        )


def _is_db_bound(db_path: Optional[Path], slot: str) -> bool:
    """Return True if ``slot`` already has ``display_name IS NOT NULL`` in DB.

    Used by heuristic β' to detect seed-default bound slots
    (e.g. ``internal_0`` carries ``display_name='Gepetto_UI'`` from
    Seed 001 + Migration 002) when the caller's :class:`SlotActivation`
    only toggles approvals and does not re-supply a ``display_name``.

    Returns False on any error (missing DB, missing row, SQLite issue) —
    the test factory falls back to the activation-only check, preserving
    behaviour for callers that have not adopted the heuristic.
    """
    if db_path is None:
        return False
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            row = conn.execute(
                "SELECT display_name FROM clients WHERE client_id = ?",
                (slot,),
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    if row is None:
        return False
    return row[0] is not None
