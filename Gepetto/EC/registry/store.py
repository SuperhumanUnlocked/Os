# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Store"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "RegistryStore: SQLite CRUD on unified runtime_instances, exclusive slot, status transitions."
# DocID: "c2d3e4f5a6b7890123456789012cdef0"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 RegistryStore — SQLite database for runtime instance data.

Single Source of Truth for all profile rows in Gepetto OS after BL-046
Slice 2 Compact. The previous Model + InstanceWithModel split is gone;
RuntimeInstance carries identity + provider binding + capabilities +
KV-cache + worker governance + denormalized sedcard + provenance.

Key invariants:
  - Exclusive Slot: max 1 running Heavy per device (atomically enforced)
  - Running Heavy MUST have non-empty endpoint
  - Valid status transitions
  - model_id is a denormalized handle (no SQL FK after Phase 5)
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from Gepetto.EC.registry.models import RuntimeInstance

# Default DB location: Gepetto/EC/registry/data/registry.db
_DEFAULT_DB_DIR = Path(__file__).parent / "data"
_DEFAULT_DB_PATH = _DEFAULT_DB_DIR / "registry.db"

# Valid status values and transitions
VALID_STATUSES = {"idle", "running", "loading", "error"}
VALID_TRANSITIONS = {
    "idle": {"loading"},
    "loading": {"running", "error"},
    "running": {"idle", "error"},
    "error": {"idle"},
}

# Runtimes excluded from exclusive slot constraint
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
    "max_seq_len", "capabilities", "worker_capable", "fc_parser",
    # KV-cache + Profile-Start
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_dtype", "kv_cache_dtype_allowed",
    # Worker Governance
    "worker_status", "default_max_tokens", "default_temperature",
    "worker_context_limit",
    # Runtime extras
    "cli_flags", "quirks",
    # Sedcard (denormalized)
    "model_display_name", "model_family", "parameter_count", "quantization",
    "training_language", "strengths", "reasoning_depth", "notes",
    "work_quality", "response_time_avg",
    # Warmup
    "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
    # State
    "runtime_status",
    # Provenance
    "created_via", "created_by", "created_at",
]

# Fields that update_instance() may set. Excludes identity, FK, runtime_status
# (which has its own dedicated method), and registered_at (immutable).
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
    "max_seq_len", "capabilities", "worker_capable", "fc_parser",
    # KV-cache + Profile-Start
    "context_max_technical", "context_ui_max",
    "kv_cache_budget_max_technical", "kv_cache_budget_ui_max",
    "kv_cache_dtype", "kv_cache_dtype_allowed",
    # Worker Governance
    "worker_status", "default_max_tokens", "default_temperature",
    "worker_context_limit",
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


def _now_iso() -> str:
    """Return current UTC time as ISO string."""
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
        max_seq_len=row["max_seq_len"],
        capabilities=row["capabilities"] or "{}",
        worker_capable=bool(row["worker_capable"]),
        fc_parser=row["fc_parser"],
        # KV-cache + Profile-Start
        context_max_technical=row["context_max_technical"],
        context_ui_max=row["context_ui_max"],
        kv_cache_budget_max_technical=row["kv_cache_budget_max_technical"],
        kv_cache_budget_ui_max=row["kv_cache_budget_ui_max"],
        kv_cache_dtype=row["kv_cache_dtype"],
        kv_cache_dtype_allowed=row["kv_cache_dtype_allowed"] or "[]",
        # Worker Governance
        worker_status=row["worker_status"],
        default_max_tokens=row["default_max_tokens"],
        default_temperature=row["default_temperature"],
        worker_context_limit=row["worker_context_limit"],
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
        runtime_status=row["runtime_status"] or "idle",
        # Provenance
        created_via=row["created_via"] or "migration",
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


class RegistryStore:
    """SQLite-backed registry for runtime profile data.

    Enforces:
      - Exclusive Slot: max 1 running Heavy per device
      - Running Heavy must have non-empty endpoint
      - Valid status transitions
    """

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            db_path = _DEFAULT_DB_PATH
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = sqlite3.connect(
            str(self._db_path),
            timeout=5.0,
            isolation_level="DEFERRED",
        )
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

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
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

    def add_instance(self, inst: RuntimeInstance) -> None:
        """Insert a new runtime instance. Raises IntegrityError if PK exists.

        SQL is generated from _INSTANCE_COLUMNS so adding a column requires
        only a single change (the column list and the dataclass).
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
        self._conn.commit()

    def get_instance(self, runtime_profile_id: str) -> Optional[RuntimeInstance]:
        """Return a RuntimeInstance by PK, or None."""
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

        NOTE on M² consumer migration: callers that previously used
        get_instances_by_model_id() (running-first + runtime-priority sort)
        must perform that ordering on the result of this method. The store
        no longer encodes routing-priority in SQL — that semantics belongs
        to M² (resolver), not to the data layer.
        """
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE model_id = ? "
            "ORDER BY runtime_profile_id",
            (model_id,),
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def list_instances_by_device(self, device: str) -> list[RuntimeInstance]:
        """Return all instances for a given device."""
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
    # STATUS + EXCLUSIVE SLOT INVARIANT
    # ==================================================================

    def update_status(
        self, runtime_profile_id: str, status: str
    ) -> bool:
        """Update runtime status with invariant enforcement.

        Exclusive Slot: Setting a Heavy instance to 'running' on device X
        atomically demotes any other running Heavy on the same device to 'idle'.

        Running Heavy must have non-empty endpoint.

        Returns True if the instance existed and was updated.
        Raises ValueError for invalid status or transition.
        """
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid status '{status}'. Must be one of: {VALID_STATUSES}"
            )

        now = _now_iso()

        with self._conn:
            # Fetch current instance
            cur = self._conn.execute(
                "SELECT * FROM runtime_instances WHERE runtime_profile_id = ?",
                (runtime_profile_id,),
            )
            row = cur.fetchone()
            if not row:
                return False

            current_status = row["runtime_status"] or "idle"
            runtime = row["runtime"]
            device = row["device"]
            endpoint = row["endpoint"]

            # Validate transition
            if status != current_status:
                allowed = VALID_TRANSITIONS.get(current_status, set())
                if status not in allowed:
                    raise ValueError(
                        f"Invalid transition: '{current_status}' → '{status}'. "
                        f"Allowed from '{current_status}': {allowed}"
                    )

            # Endpoint invariant: running Heavy must have endpoint
            if status == "running" and runtime not in ALWAYS_ON_RUNTIMES:
                if not endpoint:
                    raise ValueError(
                        f"Cannot set '{runtime_profile_id}' to 'running': "
                        "endpoint is empty. Running Heavy requires a non-empty endpoint."
                    )

            # Exclusive Slot enforcement
            if status == "running" and runtime not in ALWAYS_ON_RUNTIMES:
                self._conn.execute(
                    "UPDATE runtime_instances "
                    "SET runtime_status = 'idle', last_updated = ? "
                    "WHERE device = ? "
                    "  AND runtime NOT IN ({}) "
                    "  AND runtime_status = 'running' "
                    "  AND runtime_profile_id != ?".format(
                        ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
                    ),
                    (now, device, *ALWAYS_ON_RUNTIMES, runtime_profile_id),
                )

            # Update the target instance
            self._conn.execute(
                "UPDATE runtime_instances "
                "SET runtime_status = ?, last_updated = ? "
                "WHERE runtime_profile_id = ?",
                (status, now, runtime_profile_id),
            )

        return True

    # ==================================================================
    # SPECIALIZED QUERIES
    # ==================================================================

    def get_running_heavy_instance(
        self, device: str
    ) -> Optional[RuntimeInstance]:
        """Return the single running Heavy instance on a device, or None.

        Guaranteed at most 1 result by Exclusive Slot invariant.
        """
        placeholders = ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances "
            "WHERE device = ? "
            "  AND runtime_status = 'running' "
            f"  AND runtime NOT IN ({placeholders})",
            (device, *ALWAYS_ON_RUNTIMES),
        )
        row = cur.fetchone()
        return _row_to_instance(row) if row else None

    # ==================================================================
    # OLLAMA AUTO-SYNC — DEFERRED
    # ==================================================================

    def sync_ollama_instances(
        self,
        discovered_model_ids: list[str],
        device: str = "spark",
    ) -> dict:
        """Ollama instance synchronization.

        Disabled in BL-046 Slice 2 Compact pending Phase 4.4 decision
        (retire / mark / separate-table). The previous implementation relied
        on Model + add_model and is incompatible with the unified
        RuntimeInstance schema. Callers exist (or did exist) in Router /
        Agent integration paths — Smoke 4.3 surfaces them and Phase 4.4
        chooses the new behavior.

        Raises:
            NotImplementedError: always.
        """
        raise NotImplementedError(
            "sync_ollama_instances is deferred to BL-046 Slice 2 Compact "
            "Phase 4.4 (Ollama strategy decision). See "
            "workspace/BL-046_Slice_2_Compact_Concept.md §7."
        )
