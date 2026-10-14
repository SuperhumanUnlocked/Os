"""MK governance test-DB fabric.

Single public entry point: :func:`make_test_governance_db`. Every other
symbol is an implementation detail.

Scope bounds:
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
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional

from Gepetto.persistence import connect_read, connect_write
from Gepetto.persistence.db_registry import db_file_name
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

from .identity import BindingKind, BindingSpec, ClientKind, parse_client_kind
from .models import DEFAULT_GRANTS, grants_to_json
from .tooling import GovernanceTooling

# ---------------------------------------------------------------------------
# Constants — resolved once at import time against the repo layout.
# Keep in sync with ``Gepetto.persistence.db_registry._DEFAULT_DB_REGISTRY['governance']``.
# ---------------------------------------------------------------------------

_MODULE_DIR = Path(__file__).resolve().parent

_MIGRATIONS_DIR: Path = _MODULE_DIR / "migrations"

_SEEDS_DIR: Path = _MODULE_DIR / "seeds"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotActivation:
    """One slot-activation instruction for :func:`make_test_governance_db`.

    Applied after migrate+seed. Each non-None field maps to exactly one
    GovernanceTooling setter (None = skip, slot stays at seed default).

    Field -> setter:
        slot:                  target slot id (one of the 7 fixed ids).
        display_name:          ``set_display_name``.
        grants:                ``set_grant`` once per ``{cluster: {kind: mode}}``
                               entry, overlaid on the slot's current grants
                               (created/seeded slots start at the R3 default;
                               nothing is revoked).
        governance_authorized: ``set_authz_flag`` (needed for /ops/* fixtures).
        worker_authorized:     ``set_authz_flag``. The bootstrap-only path
                               (``provision_test_governance_db``) starts all
                               authz flags at 0, so set this explicitly where
                               the seed's default used to apply (e.g. internal_2).
        workspace_root:        ``set_workspace_root``. If None but the slot is
                               bound and ``default_workspace_root`` was passed,
                               the default is applied; reserved slots stay NULL.
    """

    slot: str
    display_name: Optional[str] = None
    grants: Optional[Mapping[str, Mapping[str, str]]] = None
    governance_authorized: Optional[bool] = None
    worker_authorized: Optional[bool] = None
    workspace_root: Optional[str] = None


def make_test_governance_db(
    tmp_path: Path,
    *,
    activate: Optional[Iterable[SlotActivation]] = None,
    default_workspace_root: Optional[Path] = None,
    filename: str = db_file_name("governance"),
    actor: str = "test_fixture",
) -> Path:
    """Build a fresh MK/governance.db under ``tmp_path`` ready for consumption.

    Applies every canonical ``migrations/`` migration and every ``seeds/``
    seed, so the DB is functionally identical to a ``migrate up`` + ``seed``
    for governance — only the target path differs. Seed 001 creates
    the ``internal_0`` bootstrap row; each :class:`SlotActivation` creates its
    client if absent, then sets its occupant fields.

    Args:
        tmp_path:   Destination directory (must exist); ``filename`` is
                    created under it. Typically a pytest ``tmp_path``.
        activate:   Slot activations; each fires the minimum setters for its
                    non-None fields. Iterable order preserved.
        default_workspace_root: Default workspace boundary applied to every
                    bound slot whose ``SlotActivation.workspace_root`` is None
                    (explicit values override; reserved/unbound stay NULL).
                    Mirrors ``WHERE display_name IS NOT NULL AND
                    workspace_root IS NULL``.
        filename:   DB filename inside ``tmp_path``.
        actor:      ``updated_by`` stamped on every activation UPDATE; the
                    ``"test_fixture"`` default keeps test writes distinct.

    Returns:
        Absolute :class:`Path` to the created DB file.

    Raises:
        NotADirectoryError: ``tmp_path`` missing or not a directory.
        RuntimeError:       Migration or seed failed (underlying error
                            chained as ``__cause__``).
        ValueError:         A :class:`SlotActivation` field value is invalid
                            (propagated from GovernanceTooling).

    Example:
        >>> db = make_test_governance_db(
        ...     tmp_path,
        ...     activate=[
        ...         SlotActivation(
        ...             slot="external_1",
        ...             display_name="Claude",
        ...         ),
        ...         SlotActivation(
        ...             slot="internal_2",
        ...             display_name="Spark",
        ...             grants={"file_access": {"read": "auto"}},
        ...         ),
        ...     ],
        ... )
    """
    if not tmp_path.exists() or not tmp_path.is_dir():
        raise NotADirectoryError(
            f"tmp_path must be an existing directory: {tmp_path}"
        )

    db_path = tmp_path / filename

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
# Shared bootstrap-only provisioning
# ---------------------------------------------------------------------------

#: The one slot the bootstrap-only base seeds. Everything else is created
#: on demand via the public ``create_client`` path.
_BOOTSTRAP_SLOT = "internal_0"


def provision_test_governance_db(
    tmp_path: Path,
    *,
    clients: Optional[Iterable[str]] = None,
    activate: Optional[Iterable[SlotActivation]] = None,
    default_workspace_root: Optional[Path] = None,
    filename: str = db_file_name("governance"),
    actor: str = "test_fixture",
) -> Path:
    """Build a fresh governance.db from a **bootstrap-only base** (``internal_0``).

    Seed-independent sibling of :func:`make_test_governance_db`. Instead of the
    7-slot production seed it seeds ONLY the ``internal_0`` bootstrap row, then
    provisions every requested non-bootstrap slot through the public
    :meth:`GovernanceTooling.create_client` path — each create targets a
    *missing* client (no upsert/collision), proving a consumer does not depend
    on the 7-slot seed.

    Roster = union of ``clients`` and the ``activate`` slots (dedup, order
    preserved, ``internal_0`` excluded as the always-seeded base). Each
    provisioned slot gets one valid kind-consistent dummy binding to satisfy
    the atomic-create invariant (internal -> loopback ``ip_allowlist``;
    external -> dummy ``process_anchor``) — bindings are roster-scoped. After
    creation each :class:`SlotActivation` runs the same setter path as the
    fabric (workspace_root heuristic included).

    Args:
        tmp_path:   Destination directory (typically a pytest ``tmp_path``).
        clients:    Non-bootstrap slot ids to provision as bare active clients
                    (rows exist, no occupant fields set). Use this for
                    fixtures that only need *a* client to exist.
        activate:   Slot activations. Each activation's slot is provisioned
                    if not already, then its setters are applied. ``internal_0``
                    activations apply to the seeded base row.
        default_workspace_root: Same semantics as
                    :func:`make_test_governance_db`.
        filename:   DB filename inside ``tmp_path``.
        actor:      ``updated_by`` for create + activation writes.

    Returns:
        Absolute :class:`Path` to the created DB file.

    Raises:
        NotADirectoryError: ``tmp_path`` is missing or not a directory.
        RuntimeError:       Migration failed.
        ValueError:         A requested slot id is malformed, or a
                            :class:`SlotActivation` carries an invalid value.
        TopologyError:      ``create_client`` rejected a provisioning create.
    """
    if not tmp_path.exists() or not tmp_path.is_dir():
        raise NotADirectoryError(
            f"tmp_path must be an existing directory: {tmp_path}"
        )

    db_path = tmp_path / filename

    runner = MigrationRunner(db_path, _MIGRATIONS_DIR)
    try:
        runner.migrate_up()
    except Exception as exc:
        raise RuntimeError(
            f"provision_test_governance_db: migrate_up failed on {db_path}"
        ) from exc

    _seed_bootstrap_only(db_path)

    tooling = GovernanceTooling(db_path)

    activations = list(activate or [])
    roster: list[str] = []
    seen: set[str] = set()
    for slot in list(clients or []) + [a.slot for a in activations]:
        if slot == _BOOTSTRAP_SLOT or slot in seen:
            continue
        seen.add(slot)
        roster.append(slot)

    for slot in roster:
        kind = parse_client_kind(slot)
        if kind is None:
            raise ValueError(
                f"provision_test_governance_db: malformed slot id {slot!r}"
            )
        tooling.create_client(
            slot, kind, [_dummy_binding_for(slot, kind)], actor=actor
        )

    if activations:
        default_root_str = (
            str(default_workspace_root)
            if default_workspace_root is not None
            else None
        )
        for act in activations:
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


#: Placement clients EC Registry write tests reference (the client FK checks
#: them). ``internal_0`` is always seeded; absent ids stay absent on purpose.
REGISTRY_TEST_CLIENTS: tuple[str, ...] = ("internal_2", "external_1")


def scratch_governance_beside(
    anchor: Path, *, clients: Iterable[str] = REGISTRY_TEST_CLIENTS,
) -> Path:
    """A scratch governance DB in ``<anchor's directory>/governance/``.

    Built once from the canonical migrations + bootstrap seed, with
    ``clients`` provisioned active; later calls for the same directory return
    the same file. ``anchor`` is the test's own scratch file (typically its
    Registry DB), so the store lives in that test's tmp tree. For passing
    explicitly (``--governance-db`` / ``governance_db=``) to code that would
    otherwise resolve the live governance DbSpec.
    """
    directory = Path(anchor).parent / "governance"
    db_path = directory / db_file_name("governance")
    if not db_path.exists():
        directory.mkdir(parents=True, exist_ok=True)
        provision_test_governance_db(directory, clients=clients)
    return db_path


def _seed_bootstrap_only(db_path: Path, *, actor: str = "seed") -> None:
    """Insert ONLY the ``internal_0`` bootstrap row.

    The values mirror the ``internal_0`` row in ``seeds/001_all_slots.sql``
    (Bootstrap-Admin: governance+registry authorized, worker NOT authorized
    -- admin interface, not a worker target; ``display_name`` ``'Gepetto_UI'``,
    ``visible_in_ui=0``, R3 default ``grants``). An explicit single-row helper so the
    seed-independence proof starts bootstrap-only and every subsequent
    ``create_client`` targets a missing client. Single-statement INSERT relies
    on ``connect_write`` autocommit (same contract as GovernanceTooling)."""
    with closing(connect_write(db_path)) as conn:
        conn.execute(
            "INSERT INTO clients ("
            "client_id, display_name, client_type, client_kind, visible_in_ui, "
            "max_lines, max_bytes, grants, "
            "worker_authorized, governance_authorized, registry_authorized, "
            "status, description, created_at, updated_at, updated_by"
            ") VALUES ("
            "'internal_0', 'Gepetto_UI', 'internal', 'internal', 0, 0, 0, ?, "
            "0, 1, 1, 'active', NULL, datetime('now'), datetime('now'), ?)",
            (grants_to_json(DEFAULT_GRANTS), actor),
        )


def seed_unbound_client_for_resolver_test(
    db_path: Path,
    client_id: str,
    *,
    actor: str = "resolver_edge_state",
) -> None:
    """EDGE-STATE test helper: leave ``client_id`` ACTIVE with ZERO bindings.

    This is the active-but-unbound state that the public writers deliberately
    forbid: ``create_client`` requires >=1 active binding (atomic-create
    invariant) and ``replace_active_client_bindings([])`` refuses to strip the
    last binding off an active client. No public path reaches it — so the
    resolver's ``MISSING_BINDING`` / ``ip_allowlisted``-
    union negative paths (which the 7-slot seed used to supply as bare,
    binding-less rows) need this narrow fixture.

    Scope: ONLY unbound/MISSING_BINDING resolver tests
    (``test_identity_resolver``, ``test_mcp_governance`` external-unbound).
    It is a NEGATIVE-state fixture, NOT a general provisioning surface — use
    :func:`provision_test_governance_db` for normal rosters. It reaches the
    state by a direct ``DELETE`` of ``client_bindings`` (bypassing the
    zero-binding guard by design); the client is created first (public
    ``create_client`` + a throwaway binding) if absent so its
    kind/type/status match a real row. ``internal_0`` (already seeded
    unbound by the bootstrap base) needs no call.
    """
    tooling = GovernanceTooling(db_path)
    with closing(connect_read(db_path)) as conn:
        exists = conn.execute(
            "SELECT 1 FROM clients WHERE client_id = ?", (client_id,)
        ).fetchone() is not None
    if not exists:
        kind = parse_client_kind(client_id)
        if kind is None:
            raise ValueError(
                f"seed_unbound_client_for_resolver_test: malformed slot id "
                f"{client_id!r}"
            )
        tooling.create_client(
            client_id, kind, [_dummy_binding_for(client_id, kind)], actor=actor
        )
    with closing(connect_write(db_path)) as conn:
        conn.execute(
            "DELETE FROM client_bindings WHERE client_id = ?", (client_id,)
        )


def _dummy_binding_for(slot: str, kind: ClientKind) -> BindingSpec:
    """A single valid, kind-consistent binding for a provisioned slot.

    internal -> loopback ``ip_allowlist`` (127.0.0.1); external -> a dummy
    ``process_anchor`` (per-slot so distinct externals stay distinguishable).
    Satisfies ``create_client``'s atomic-create invariant. Fixtures that care
    about the real binding overwrite it via ``replace_active_client_bindings``
    (delete+insert)."""
    if kind is ClientKind.INTERNAL:
        return BindingSpec(BindingKind.IP_ALLOWLIST, "127.0.0.1")
    return BindingSpec(BindingKind.PROCESS_ANCHOR, f"provision-anchor-{slot}")


def _apply_activation(
    tooling: GovernanceTooling,
    activation: SlotActivation,
    *,
    actor: str,
    default_workspace_root: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> None:
    """Invoke the minimum GovernanceTooling setters for one activation.

    Each non-None field fires its setter(s). Field order is fixed (display_name
    -> grants -> authz flags -> workspace_root) so a partial failure leaves a predictable
    intermediate state for test diagnostics.

    workspace_root resolution heuristic:
        1. Explicit ``activation.workspace_root`` wins.
        2. Else, if the slot is bound — via this activation
           (``display_name is not None``) OR pre-bound in the seeded DB
           (e.g. ``internal_0`` = ``'Gepetto_UI'``) — AND
           ``default_workspace_root`` is set -> apply the default.
        3. Else -> NULL (reserved/unbound slot).

    The pre-bound check needs a DB read (``db_path``); when omitted, only
    step 2's activation branch applies (original pre-seed-aware behaviour).
    """
    if activation.display_name is not None:
        tooling.set_display_name(
            activation.slot,
            activation.display_name,
            actor=actor,
        )
    if activation.grants is not None:
        for cluster, kinds in activation.grants.items():
            for kind, mode in kinds.items():
                tooling.set_grant(
                    activation.slot, cluster, kind, mode, actor=actor
                )
    if activation.governance_authorized is not None:
        tooling.set_authz_flag(
            activation.slot,
            "governance_authorized",
            activation.governance_authorized,
            actor=actor,
        )
    if activation.worker_authorized is not None:
        tooling.set_authz_flag(
            activation.slot,
            "worker_authorized",
            activation.worker_authorized,
            actor=actor,
        )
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

    Detects seed-default bound slots (e.g. ``internal_0``) when a
    :class:`SlotActivation` only sets grants without re-supplying a
    ``display_name``. Returns False on any error (missing DB/row, SQLite
    issue) so callers fall back to the activation-only check.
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
