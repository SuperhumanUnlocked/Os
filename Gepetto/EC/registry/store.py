"""
S0 RegistryStore — SQLite database for runtime instance data.
Single Source of Truth for all profile rows in Gepetto OS.

Key invariants:
  - Status writes are scoped to the target instance only; no cross-instance
    side-effects. Multi-active per device is allowed at the data layer.
  - Running Heavy MUST have non-empty endpoint
  - Valid status transitions
  - model_id is a denormalized handle (no SQL FK)
"""
from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.persistence.state_root import (
    MarkedStateError,
    MarkedStateReason,
    MarkedStateRefused,
    admit_state_path,
    productive_marker,
    productive_missing_hint,
    registry_db_path,
)

# Default DB location: resolved from the configured state root
# (`paths.data_dir`), not from this file's directory. BL-050 AP-3: the
# `__file__`-relative constant that used to live here put live operator state
# inside the source tree and gave a productive deployment no way to move it.
#
# The name survives as an OVERRIDE SLOT rather than a value. `None` means "ask
# the resolver", which happens per construction, not at import — so importing
# this module still pulls in no config machinery. Tests keep setting the name
# to a tmp_path (the package conftest does it autouse, and two Router modules
# do it as a net); those all keep working unchanged, and each is now the only
# thing that can point the default anywhere but the configured root.
_DEFAULT_DB_PATH: Optional[Path] = None


# ======================================================================
# Authoritative-Registry identity
# ======================================================================

# The reason a write on a non-authoritative Registry reports instead of
# converging. Named once, here, because it is a value two packages read:
# the write composition that skips, and the direct
# `EC.profiles --db` entry that will bind to the same rule.
NOT_STATE_ROOT_REGISTRY = "NOT_STATE_ROOT_REGISTRY"


def _comparable_db_path(path: str | Path) -> str:
    """One spelling for one file.

    `.resolve()` is the canonicalisation the state-root code already uses
    (`state_root.release_identity` / `is_production_root`), and it absolutises, follows
    links and collapses `.`/`..` — so a `.\\registry.db` spelling, a relative path and
    an absolute one reduce to the same string. `os.path.normcase` adds the
    platform's case rule on top (lowercase on Windows, identity on POSIX),
    matching how the repo already compares paths for identity
    (`EC/file_service/file_ops.py:478-485`).

    A plain `==` on two `Path` objects is not enough: on Windows it is
    case-insensitive but NOT normalising, so `D:/x/../registry/registry.db`
    compares unequal to the real file it names.
    """
    return os.path.normcase(str(Path(path).expanduser().resolve()))


def is_state_root_registry(db_path: str | Path) -> bool:
    """True iff ``db_path`` IS the Registry database of the ACTIVE state root.

    The authority question behind every device-mutating action: a
    reconciliation deploys what a Registry says, so the Registry it read has
    to be the one this host is actually run from. The production gate —
    `NOT_PRODUCTION_ROOT` (`profiles/reconcile.py` →
    `state_root.is_production_root()`) — asks where the CODE runs from, never
    where the ROWS came from: on a host that passes it (every productive
    host) a write to a temp or copied database would converge the real device
    from rows that were never the Registry's. That is not hypothetical: a write
    to such a database once published a one-profile bundle onto a real device.

    Deliberately compared against ``registry_db_path()`` and NOT against
    ``_DEFAULT_DB_PATH``. That slot is a TEST seam — no production code
    sets it, and every setter in the tree is a test or a fixture. Honouring
    it here would let a redirected default make a tmp database
    authoritative, which is precisely the state a test suite is in, and the
    guard would then be disarmed exactly where it is needed most.

    FAIL-CLOSED. An unresolvable state root answers False: if this cannot
    be PROVEN to be the authoritative Registry it is treated as not being
    one, because the cost of a wrong False is a skipped convergence an
    operator can re-run, and the cost of a wrong True is an unrelated
    database published to a device.
    """
    try:
        authoritative = registry_db_path()
    except Exception:  # noqa: BLE001 - unresolvable root is a refusal, not a crash
        return False
    try:
        return _comparable_db_path(db_path) == _comparable_db_path(authoritative)
    except (OSError, ValueError):
        return False


# ======================================================================
# Open refusals
# ======================================================================

# Refusal codes, named once: a caller branches on `.code`, never on the text.
REGISTRY_MISSING = "REGISTRY_MISSING"
NOT_PRODUCTION_ROOT = "NOT_PRODUCTION_ROOT"


class RegistryOpenRefused(RuntimeError):
    """`RegistryStore` refused to open ``db_path``; nothing was opened or created.

    Raised before any SQLite connection exists. A `RuntimeError` on purpose:
    callers that already fail clearly on "the Registry could not be opened"
    keep doing so, and the type carries why.
    """

    code: str = ""

    def __init__(self, db_path: Path, detail: str) -> None:
        super().__init__(f"{self.code}: registry {db_path}: {detail}")
        self.db_path = db_path
        self.detail = detail


class RegistryMissingError(RegistryOpenRefused):
    """The registry DB does not exist and the open carried no create intent.

    An absent productive Registry is not an empty one: creating it would turn
    a lost database into a silently empty fleet (F162-44).
    """

    code = REGISTRY_MISSING


class ProductiveRegistryRefused(RegistryOpenRefused):
    """The DB lies under a marked productive state root this code may not
    open: the marker is invalid, this code is not the active production
    release, or the root is not the one this release is configured for."""

    code = NOT_PRODUCTION_ROOT


#: Every refusal an ordinary registry open can raise: the store's own types
#: and the persistence admission errors other framework opens raise (an
#: absent admitted store is ``STORE_MISSING``). Each carries ``.code``.
OPEN_REFUSALS = (RegistryOpenRefused, MarkedStateError)


def _productive_refusal(db_path: Path) -> Optional[str]:
    """Why this code may not open ``db_path``, or ``None``.

    The verdict is `state_root.admit_state_path`'s; this only keeps the
    registry's message for callers that already show it. A store-generation
    refusal (`state_root.GenerationRefused`) is raised unchanged. Not cached:
    a marker placed while the process runs counts from the next open.
    """
    try:
        admit_state_path(db_path)
    except MarkedStateRefused as refusal:
        if refusal.code != NOT_PRODUCTION_ROOT:
            # A store-generation refusal (BL-195) keeps its own code: it is a
            # `MarkedStateError`, so `OPEN_REFUSALS` callers still refuse.
            raise
        marker = refusal.marker
        if refusal.reason is MarkedStateReason.INVALID_MARKER:
            return (
                f"lies under a productive state root (marker ({marker.detail}): "
                f"{marker.path}); an invalid marker still protects its root"
            )
        if refusal.reason is MarkedStateReason.NOT_PRODUCTION:
            return (
                f"lies under a productive state root (marker: {marker.path}) "
                "and this code is not the active production release"
            )
        return refusal.detail
    return None


# Valid status values and transitions (canonical uppercase, lowercase forbidden).
VALID_STATUSES = {"OFF", "LOADING", "RUNNING", "ERROR"}
# The serving status, named once for the whole system. It lives here because
# this module owns the value set: M2 previously declared its own spelling twice
# (service and policy.governance_bundle) and could not share one, since policy
# sits below service and importing upwards is circular. Both now import this.
# Kept as its own literal rather than spliced into VALID_STATUSES above, so the
# membership test below the fold stays capable of failing: a rename of either
# side is then a real disagreement, not a tautology.
RUNNING_STATUS = "RUNNING"
VALID_TRANSITIONS = {
    "OFF":     {"LOADING"},
    "LOADING": {"RUNNING", "ERROR"},
    "RUNNING": {"OFF", "ERROR"},
    "ERROR":   {"OFF"},
}

# Which existing edges a confirmed-dead runtime walks back to OFF, per current
# status. This adds no edge to VALID_TRANSITIONS — it only names which of them a
# reconciliation traverses, so the walk cannot drift from the graph above.
DEAD_RUNTIME_RECONCILE_PATH: dict[str, tuple[str, ...]] = {
    "LOADING": ("ERROR", "OFF"),
    "RUNNING": ("OFF",),
    "ERROR":   ("OFF",),
}

# The mirror contract: which existing edges a
# runtime CONFIRMED alive walks forward to RUNNING. Adds no edge either — every
# step below is already in VALID_TRANSITIONS, and the guard test walks both
# tables against it so neither can drift.
#
# ERROR takes the long way round (OFF -> LOADING -> RUNNING) because ERROR has
# no direct edge to either: a row reading ERROR while its runtime is provably
# alive is a STALE PROJECTION of a past failure, not a live fault, and the graph
# already says the only way out of ERROR is OFF.
ALIVE_ATTACH_RECONCILE_PATH: dict[str, tuple[str, ...]] = {
    "OFF":     ("LOADING", "RUNNING"),
    "LOADING": ("RUNNING",),
    "RUNNING": (),
    "ERROR":   ("OFF", "LOADING", "RUNNING"),
}

# Runtimes considered always-on. The endpoint invariant in update_status()
# skips always-on runtimes (Ollama has no endpoint).
ALWAYS_ON_RUNTIMES = {"ollama"}

# Column lists for dataclass construction. Order matches RuntimeInstance
# field order. Used both for SELECT result mapping and for INSERT SQL
# generation — single source of truth, no duplicated SQL.
_INSTANCE_COLUMNS = [
    # Identity
    "runtime_profile_id", "model_id", "runtime", "device",
    "last_updated", "registered_at",
    # Provider binding
    "client_id",
    # Container
    "container_image", "container_name", "runtime_version",
    # Network
    "endpoint", "health_url", "port",
    # Lifecycle scripts
    "start_script", "stop_script",
    # Capabilities
    "worker_capable",
    # Canonical launch schema (migration 010)
    "model_revision", "dtype", "tool_parser", "reasoning_parser",
    "chat_template", "served_model_name",
    # KV-cache + Profile-Start (bounds + default)
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_budget_default",
    "kv_cache_dtype", "kv_cache_dtype_allowed",
    # Worker Governance
    "worker_status", "default_max_tokens", "default_temperature",
    "worker_context_limit", "worker_context_ui_value",
    # Runtime extras
    "cli_flags", "quirks",
    # Sedcard (denormalized)
    "model_display_name", "model_family", "parameter_count", "quantization",
    "training_language", "strengths", "reasoning_depth", "notes",
    "work_quality", "response_time_avg",
    # Warmup
    "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
    # State (incl. lifecycle timestamp)
    "runtime_status", "runtime_status_since",
    # Provenance
    "created_via", "created_by", "created_at",
]

# Fields that update_instance() may set. Excludes identity, FK, runtime_status
# and runtime_status_since (lifecycle has its own writer — update_status), and
# registered_at (immutable).
_UPDATABLE_INSTANCE_FIELDS = {
    # Identity (mutable subset)
    "device", "runtime", "last_updated",
    # Provider binding
    "client_id",
    # Container
    "container_image", "container_name", "runtime_version",
    # Network
    "endpoint", "health_url", "port",
    # Lifecycle scripts
    "start_script", "stop_script",
    # Capabilities
    "worker_capable",
    # Canonical launch schema (migration 010)
    "model_revision", "dtype", "tool_parser", "reasoning_parser",
    "chat_template", "served_model_name",
    # KV-cache + Profile-Start (bounds + default).
    # BL-050 AP-2 R5 closed this set against the five retained legacy UI
    # columns, and BL-152 AP-6 (migration 012) removed the columns
    # themselves. There is nothing left to exclude: a writer that never
    # existed and a column that no longer does cannot disagree.
    # `worker_context_ui_value` below shares the suffix and nothing else —
    # it is worker-governance truth with live readers.
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_budget_default",
    "kv_cache_dtype", "kv_cache_dtype_allowed",
    # Worker Governance
    "worker_status", "default_max_tokens", "default_temperature",
    "worker_context_limit", "worker_context_ui_value",
    # Runtime extras
    "cli_flags", "quirks",
    # Sedcard
    "model_display_name", "model_family", "parameter_count", "quantization",
    "training_language", "strengths", "reasoning_depth", "notes",
    "work_quality", "response_time_avg",
    # Warmup
    "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
    # Provenance (mutable subset — created_via is set at insert and stays)
    "created_by", "created_at",
}

# Bounds fields settable via update_runtime_bounds.
# Written by Assessment Center, not by S2.
_BOUNDS_FIELDS = {
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_dtype_allowed",
}

# Raw write-method names on RegistryStore. SSOT for the write-surface guard
# (tests/test_registry_write_surface_guard.py): production code
# outside the sanctioned facades must not call these directly. The contract is
# in the class docstring; this list is only its machine-checkable form.
# B3 (snapshot-trigger) classification of these writes:
#   add/update/delete_instance, update_runtime_bounds
#       -> durable-curated state (snapshot-worthy; written by their sanctioned
#          owner, see the write-surface guard's per-method origins)
#   update_status, reconcile_dead_runtime_to_off,
#   reconcile_alive_runtime_to_running
#       -> runtime-lifecycle / transient (never a snapshot trigger)
RAW_WRITE_METHODS = frozenset({
    "add_instance",
    "update_instance",
    "delete_instance",
    "update_status",
    "reconcile_dead_runtime_to_off",
    "reconcile_alive_runtime_to_running",
    "update_runtime_bounds",
})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_instance(row: sqlite3.Row) -> RuntimeInstance:
    """Convert a sqlite3.Row to a RuntimeInstance dataclass.

    Defensive defaults for JSON-string columns and warmup fields preserve
    the dataclass invariants when DB values are NULL or missing.
    """
    return RuntimeInstance(
        # Identity
        runtime_profile_id=row["runtime_profile_id"],
        model_id=row["model_id"],
        runtime=row["runtime"],
        device=row["device"],
        last_updated=row["last_updated"],
        registered_at=row["registered_at"],
        # Provider binding
        client_id=row["client_id"],
        # Container
        container_image=row["container_image"],
        container_name=row["container_name"],
        runtime_version=row["runtime_version"],
        # Network
        endpoint=row["endpoint"],
        health_url=row["health_url"],
        port=row["port"],
        # Lifecycle scripts
        start_script=row["start_script"],
        stop_script=row["stop_script"],
        # Capabilities
        worker_capable=bool(row["worker_capable"]),
        # Canonical launch schema (migration 010)
        model_revision=row["model_revision"],
        dtype=row["dtype"],
        tool_parser=row["tool_parser"],
        reasoning_parser=row["reasoning_parser"],
        chat_template=row["chat_template"],
        served_model_name=row["served_model_name"],
        # KV-cache + Profile-Start (bounds + default)
        context_max_technical=row["context_max_technical"],
        context_ui_max=row["context_ui_max"],
        kv_cache_budget_max_technical=row["kv_cache_budget_max_technical"],
        kv_cache_budget_ui_max=row["kv_cache_budget_ui_max"],
        kv_cache_budget_default=row["kv_cache_budget_default"],
        kv_cache_dtype=row["kv_cache_dtype"],
        kv_cache_dtype_allowed=row["kv_cache_dtype_allowed"] or "[]",
        # Worker Governance
        worker_status=row["worker_status"],
        default_max_tokens=row["default_max_tokens"],
        default_temperature=row["default_temperature"],
        worker_context_limit=row["worker_context_limit"],
        worker_context_ui_value=row["worker_context_ui_value"],
        # Runtime extras
        cli_flags=row["cli_flags"] or "{}",
        quirks=row["quirks"] or "{}",
        # Sedcard
        model_display_name=row["model_display_name"],
        model_family=row["model_family"],
        parameter_count=row["parameter_count"],
        quantization=row["quantization"],
        training_language=row["training_language"],
        strengths=row["strengths"],
        reasoning_depth=row["reasoning_depth"],
        notes=row["notes"],
        work_quality=row["work_quality"],
        response_time_avg=row["response_time_avg"],
        # Warmup
        warmup_prompt=row["warmup_prompt"] or "Hi",
        warmup_max_tokens=row["warmup_max_tokens"] or 8,
        warmup_timeout_sec=row["warmup_timeout_sec"] or 30,
        # State
        runtime_status=row["runtime_status"] or "OFF",
        runtime_status_since=row["runtime_status_since"],
        # Provenance
        created_via=row["created_via"] or "migration",
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


class RegistryStore:
    """SQLite-backed registry for runtime profile data.

    Enforces:
      - Running Heavy must have non-empty endpoint
      - Valid status transitions (per VALID_TRANSITIONS)
      - Idempotency on same-status writes

    Status writes target only the named instance — no cross-instance
    side-effects. Single-active per device is a UI-state-machine concern,
    not a DB invariant.

    Write-surface contract: these write methods are the *raw*
    surface and do NOT run RegistryTooling's validation (Pydantic
    InstanceWriteModel, cross-DB client_id FK, auto-backup). Writes that must
    be validated go through RegistryTooling. The curated git seed is
    operator-refreshed via the persistence ``export-baseline`` CLI, which
    reads live state — so direct writes here are captured at the next
    refresh, but nothing auto-refreshes the seed. Forcing all writes through
    the validated path (store privatisation) is out of scope and tracked as a
    separate BL.
    """

    def __init__(
        self, db_path: str | Path | None = None, *, create: bool = False
    ):
        """Open the registry at ``db_path`` (default: the state root's).

        Refuses before any SQLite connection (`RegistryOpenRefused`):
        a DB under a marked productive state root that
        `state_root.admit_state_path` does not admit
        (`ProductiveRegistryRefused`), and a DB
        that does not exist (`RegistryMissingError`). The ordinary open is a
        no-create open, so no race between check and open can create a file.

        ``create=True`` is the explicit provisioning intent: the directory and
        an empty DB are created when absent. No production code passes it
        (only test fixtures do; real DBs are created by the persistence
        runner); it never bypasses the productive guard.
        """
        if db_path is None:
            # Read at call time, so a `monkeypatch.setattr` on the module
            # attribute is visible to stores constructed after it.
            db_path = (
                _DEFAULT_DB_PATH if _DEFAULT_DB_PATH is not None
                else registry_db_path()
            )
        self._db_path = Path(db_path)
        refusal = _productive_refusal(self._db_path)
        if refusal is not None:
            raise ProductiveRegistryRefused(self._db_path, refusal)
        if create:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
        # `mode=rw` never creates the file; `rwc` is the ordinary SQLite open.
        uri = (
            Path(os.path.abspath(self._db_path)).as_uri()
            + ("?mode=rwc" if create else "?mode=rw")
        )
        try:
            self._conn = sqlite3.connect(
                uri,
                timeout=5.0,
                isolation_level="DEFERRED",
                uri=True,
            )
        except sqlite3.OperationalError:
            if not create and not os.path.lexists(self._db_path):
                advice = (
                    productive_missing_hint("registry", recovery_arm=True)
                    if productive_marker(self._db_path) is not None
                    else "provision it explicitly (persistence CLI: `migrate up --db registry`)"
                )
                raise RegistryMissingError(self._db_path, f"does not exist; {advice}") from None
            raise
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "RegistryStore":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> Literal[False]:
        # Narrower than `bool` on purpose: the single return path never
        # suppresses, so a `with` body's exception always propagates and the
        # checker can see that the block does not swallow it.
        self.close()
        return False

    # ------------------------------------------------------------------
    # Schema introspection
    # ------------------------------------------------------------------

    def table_exists(self, name: str) -> bool:
        cur = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (name,),
        )
        return cur.fetchone() is not None

    def index_exists(self, name: str) -> bool:
        cur = self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name=?",
            (name,),
        )
        return cur.fetchone() is not None

    def is_wal_mode(self) -> bool:
        cur = self._conn.execute("PRAGMA journal_mode")
        row = cur.fetchone()
        return row[0].lower() == "wal" if row else False

    def count_instances(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM runtime_instances"
        ).fetchone()[0]

    # ==================================================================
    # RUNTIME INSTANCES CRUD
    # ==================================================================

    def add_instance(self, inst: RuntimeInstance, *, commit: bool = True) -> None:
        """Insert a new runtime instance. Raises IntegrityError if PK exists.

        SQL is generated from _INSTANCE_COLUMNS so adding a column requires
        only a single change (the column list and the dataclass).

        ``commit=False`` leaves the row in the caller's open transaction: the
        caller owns the commit or the rollback. It exists for the bulk import
        (`RegistryTooling.import_instances`), whose clear and inserts must be
        one transaction -- a per-row commit would publish a cleared or partly
        filled table the moment one insert failed. It stays a keyword of this
        guarded method rather than a separate private writer, so the call
        remains visible to the write-surface guard.
        """
        cols = ", ".join(_INSTANCE_COLUMNS)
        placeholders = ", ".join("?" for _ in _INSTANCE_COLUMNS)
        # Note: bool needs explicit int conversion for SQLite parameter binding;
        # everything else passes through unchanged.
        values = tuple(
            int(getattr(inst, c)) if isinstance(getattr(inst, c), bool)
            else getattr(inst, c)
            for c in _INSTANCE_COLUMNS
        )
        self._conn.execute(
            f"INSERT INTO runtime_instances ({cols}) VALUES ({placeholders})",
            values,
        )
        if commit:
            self._conn.commit()

    def get_instance(self, runtime_profile_id: str) -> Optional[RuntimeInstance]:
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE runtime_profile_id = ?",
            (runtime_profile_id,),
        )
        row = cur.fetchone()
        return _row_to_instance(row) if row else None

    def list_instances(self) -> list[RuntimeInstance]:
        """Return all instances ordered by runtime_profile_id."""
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances ORDER BY runtime_profile_id"
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def list_instances_for_model(self, model_id: str) -> list[RuntimeInstance]:
        """Return all instances for a given model_id, alphabetically by profile_id.

        Routing-priority ordering (running-first, runtime-priority) is the
        responsibility of consumers (e.g. M² resolver), not the data layer.
        """
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE model_id = ? "
            "ORDER BY runtime_profile_id",
            (model_id,),
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def list_instances_by_device(self, device: str) -> list[RuntimeInstance]:
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE device = ? "
            "ORDER BY runtime_profile_id",
            (device,),
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def update_instance(self, runtime_profile_id: str, /, **fields: Any) -> bool:
        """Update specific fields on an instance. Returns True if row existed.

        Identity selector is positional-only so that forbidden PK updates
        arriving via **kwargs are rejected by domain validation, not by
        Python's argument binding (TypeError vs ValueError).

        Forbidden fields: runtime_profile_id, model_id, runtime_status,
        registered_at, created_via. For status changes use update_status().
        For full set of allowed fields see _UPDATABLE_INSTANCE_FIELDS.
        """
        forbidden = {
            "runtime_profile_id", "model_id", "runtime_status",
            "registered_at", "created_via",
        }
        invalid = set(fields) & forbidden
        if invalid:
            raise ValueError(
                f"Cannot update via update_instance: {invalid}. "
                "Use update_status() for status changes; "
                "PK and provenance markers are immutable."
            )
        bad = set(fields) - _UPDATABLE_INSTANCE_FIELDS
        if bad:
            raise ValueError(f"Unknown instance fields: {bad}")
        if not fields:
            return self.get_instance(runtime_profile_id) is not None

        # Auto-set last_updated if not explicitly provided
        if "last_updated" not in fields:
            fields["last_updated"] = _now_iso()

        # Bool → int conversion for SQLite parameter binding
        coerced = {
            k: (int(v) if isinstance(v, bool) else v)
            for k, v in fields.items()
        }

        sets = ", ".join(f"{k} = ?" for k in coerced)
        vals = list(coerced.values()) + [runtime_profile_id]
        cur = self._conn.execute(
            f"UPDATE runtime_instances SET {sets} WHERE runtime_profile_id = ?",
            vals,
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_instance(self, runtime_profile_id: str) -> bool:
        """Delete a runtime instance. Returns True if row existed."""
        cur = self._conn.execute(
            "DELETE FROM runtime_instances WHERE runtime_profile_id = ?",
            (runtime_profile_id,),
        )
        self._conn.commit()
        return cur.rowcount > 0

    # ==================================================================
    # STATUS WRITER (target-only; multi-active per device allowed)
    # ==================================================================

    def update_status(
        self, runtime_profile_id: str, status: str,
        status_since: Optional[str] = None,
    ) -> bool:
        """Update runtime status with invariant enforcement.

        Scope: writes ONLY the target instance. No cross-instance
        side-effects.

        Running Heavy must have non-empty endpoint.

        Idempotency: if the requested status equals the current status,
        no DB write occurs and runtime_status_since is preserved.

        runtime_status_since: set to status_since if provided, else to
        _now_iso(). Only written on actual transitions.

        Returns True if the instance existed (and was updated or already in
        the requested state).
        Raises ValueError for invalid status or transition.
        """
        now = _now_iso()
        since = status_since if status_since is not None else now

        with self._conn:
            return self._apply_edge(runtime_profile_id, status, since=since, now=now)

    def _apply_edge(
        self, runtime_profile_id: str, status: str, *, since: str, now: str,
    ) -> bool:
        """One validated lifecycle edge, WITHOUT owning a transaction.

        The caller owns the transaction. A compound traversal must not nest
        `with self._conn:` — sqlite3 commits at the inner exit, which would
        publish an intermediate state and defeat atomicity. Every enforcement
        of update_status lives here, so no traversal can bypass a validation.
        """
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid status '{status}'. Must be one of: {VALID_STATUSES}"
            )

        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE runtime_profile_id = ?",
            (runtime_profile_id,),
        )
        row = cur.fetchone()
        if not row:
            return False

        current_status = row["runtime_status"] or "OFF"
        runtime = row["runtime"]
        endpoint = row["endpoint"]

        # Idempotency: same status → no write, timestamp preserved.
        if status == current_status:
            return True

        # Validate transition
        allowed = VALID_TRANSITIONS.get(current_status, set())
        if status not in allowed:
            raise ValueError(
                f"Invalid transition: '{current_status}' → '{status}'. "
                f"Allowed from '{current_status}': {allowed}"
            )

        # Endpoint invariant: running Heavy must have endpoint
        if status == "RUNNING" and runtime not in ALWAYS_ON_RUNTIMES:
            if not endpoint:
                raise ValueError(
                    f"Cannot set '{runtime_profile_id}' to 'RUNNING': "
                    "endpoint is empty. Running Heavy requires a non-empty endpoint."
                )

        # Update the target instance (incl. lifecycle timestamp).
        self._conn.execute(
            "UPDATE runtime_instances "
            "SET runtime_status = ?, "
            "    runtime_status_since = ?, "
            "    last_updated = ? "
            "WHERE runtime_profile_id = ?",
            (status, since, now, runtime_profile_id),
        )
        return True

    def reconcile_dead_runtime_to_off(self, runtime_profile_id: str) -> bool:
        """Converge a runtime whose container is confirmed absent to OFF.

        Adds no edge. VALID_TRANSITIONS has no LOADING→OFF, because a load that
        never reached RUNNING did not stop cleanly — it failed. So a stale
        LOADING row walks the existing LOADING→ERROR→OFF path, and RUNNING keeps
        its existing direct RUNNING→OFF edge.

        The whole walk is ONE transaction: the row ends at OFF or, if any step
        fails, rolls back to exactly the status it had. It never comes to rest in
        the intermediate ERROR — which matters, because ERROR has no edge back to
        LOADING or RUNNING and no probe would revisit it.

        Returns True if the instance existed, False if it did not.
        Raises ValueError if the current status has no defined dead-runtime path.
        """
        return self._reconcile_along(
            runtime_profile_id,
            target="OFF",
            path_table=DEAD_RUNTIME_RECONCILE_PATH,
            contract="dead-runtime",
        )

    def reconcile_alive_runtime_to_running(self, runtime_profile_id: str) -> bool:
        """Converge a runtime whose physical presence is confirmed to RUNNING.

        The mirror of reconcile_dead_runtime_to_off. The caller
        states the physical fact — this runtime is verifiably alive and is the
        row's own incarnation — and the lifecycle layer decides which existing
        edges that requires. Establishing the fact is emphatically NOT this
        method's job: it writes on the caller's assertion, so a caller that has
        not verified both liveness and identity will corrupt the row.

        Adds no edge. ERROR walks the long way round (OFF -> LOADING -> RUNNING)
        because the graph gives ERROR no other exit: a row reading ERROR while
        its runtime is provably alive is a stale projection of a past failure,
        not a live fault.

        The whole walk is ONE transaction: the row ends at RUNNING or, if any
        step fails, rolls back to exactly the status it had. It never comes to
        rest in an intermediate OFF or LOADING, which would be a worse lie than
        the status it replaced.

        The RUNNING endpoint invariant is enforced by _apply_edge as on any
        other path — a non-Ollama row with an empty endpoint cannot reach
        RUNNING, and the ValueError rolls the traversal back.

        Already RUNNING is a no-op: no write, runtime_status_since preserved,
        because re-observing a runtime that never stopped did not re-acquire it.

        Returns True if the instance existed, False if it did not.
        Raises ValueError if an edge is rejected (illegal transition, or the
        endpoint invariant), leaving the row exactly as it was.
        """
        return self._reconcile_along(
            runtime_profile_id,
            target="RUNNING",
            path_table=ALIVE_ATTACH_RECONCILE_PATH,
            contract="alive-attach",
        )

    def _reconcile_along(
        self,
        runtime_profile_id: str,
        *,
        target: str,
        path_table: dict[str, tuple[str, ...]],
        contract: str,
    ) -> bool:
        """One atomic reconciliation walk to `target` over existing legal edges.

        Shared by both reconciliation contracts so the ATOMICITY rule lives in
        exactly one place: the outer `with self._conn:` here is the only
        transaction, and _apply_edge deliberately opens none — sqlite3 would
        commit at each inner exit and publish the intermediate states the whole
        design exists to hide.

        Reaching `target` already is a no-op, so the lifecycle timestamp is
        preserved rather than refreshed on a status that did not change.
        """
        now = _now_iso()
        with self._conn:
            cur = self._conn.execute(
                "SELECT runtime_status FROM runtime_instances "
                "WHERE runtime_profile_id = ?",
                (runtime_profile_id,),
            )
            row = cur.fetchone()
            if not row:
                return False

            current_status = row["runtime_status"] or "OFF"
            if current_status == target:
                return True

            path = path_table.get(current_status)
            if path is None:
                raise ValueError(
                    f"No {contract} reconciliation path from '{current_status}' "
                    f"for '{runtime_profile_id}'. "
                    f"Defined from: {sorted(path_table)}"
                )

            for step in path:
                self._apply_edge(runtime_profile_id, step, since=now, now=now)

        return True

    # ==================================================================
    # SPECIALIZED QUERIES
    # ==================================================================

    def get_running_heavy_instance(
        self, device: str
    ) -> Optional[RuntimeInstance]:
        """Return the deterministic first running Heavy on a device, or None.

        The data layer allows multiple RUNNING Heavies per device; this
        method orders by `runtime_profile_id` and returns the first match
        so that interim consumers (M² `_resolve_llm_endpoint`) get a
        deterministic choice without breaking on multi-active.
        """
        placeholders = ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances "
            "WHERE device = ? "
            "  AND runtime_status = 'RUNNING' "
            f"  AND runtime NOT IN ({placeholders}) "
            "ORDER BY runtime_profile_id "
            "LIMIT 1",
            (device, *ALWAYS_ON_RUNTIMES),
        )
        row = cur.fetchone()
        return _row_to_instance(row) if row else None

    # ==================================================================
    # BOUNDS WRITER
    # ==================================================================

    def update_runtime_bounds(
        self, runtime_profile_id: str, /, **fields: Any
    ) -> bool:
        """Update Assessment-Center-owned bounds on a runtime instance.

        Allowed fields: _BOUNDS_FIELDS —
        context_max_technical, context_ui_max,
        kv_cache_budget_max_technical, kv_cache_budget_ui_max,
        kv_cache_dtype_allowed.

        Written by the Assessment Center, not by S2.

        Returns True if the instance existed.
        """
        bad = set(fields) - _BOUNDS_FIELDS
        if bad:
            raise ValueError(
                f"update_runtime_bounds: forbidden fields {bad}. "
                f"Allowed: {sorted(_BOUNDS_FIELDS)}"
            )
        if not fields:
            return self.get_instance(runtime_profile_id) is not None

        fields["last_updated"] = _now_iso()
        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [runtime_profile_id]
        cur = self._conn.execute(
            f"UPDATE runtime_instances SET {sets} "
            f"WHERE runtime_profile_id = ?",
            vals,
        )
        self._conn.commit()
        return cur.rowcount > 0

    def read_lifecycle_for_client(
        self, client_id: str
    ) -> list[tuple[str, str, Optional[str]]]:
        """Return (profile_id, runtime_status, runtime_status_since) per profile.

        Read-only helper used by RuntimeLifecycleStore. No SQL write surface.
        Consumers needing full RuntimeInstance rows should use
        list_instances_by_device or list_instances.
        """
        cur = self._conn.execute(
            "SELECT runtime_profile_id, runtime_status, runtime_status_since "
            "FROM runtime_instances WHERE client_id = ? "
            "ORDER BY runtime_profile_id",
            (client_id,),
        )
        return [
            (r["runtime_profile_id"],
             r["runtime_status"] or "OFF",
             r["runtime_status_since"])
            for r in cur.fetchall()
        ]

