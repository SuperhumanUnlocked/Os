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
# Summary: "RegistryStore: SQLite CRUD with WAL mode, invariant enforcement, exclusive slot."
# DocID: "c2d3e4f5a6b7890123456789012cdef0"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---
"""
S0 RegistryStore — SQLite database for model and runtime data.

Single Source of Truth for all model identity, runtime deployment,
and agent spec data in Gepetto OS.

Key invariants:
  - Exclusive Slot: max 1 running Heavy per device (atomically enforced)
  - Running Heavy MUST have non-empty endpoint
  - Timestamp monotonicity on last_updated
  - FK: runtime_instances.model_id → models.model_id
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from Gepetto.EC.registry.models import InstanceWithModel, Model, RuntimeInstance

# Default DB location: Gepetto/EC/registry/data/registry.db
_DEFAULT_DB_DIR = Path(__file__).parent / "data"
_DEFAULT_DB_PATH = _DEFAULT_DB_DIR / "registry.db"

# Schema version for future migrations
SCHEMA_VERSION = 1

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

_SCHEMA_SQL = """\
-- ============================================================
-- Table 1: MODELS — Identity + Sedcard (1 row per model)
-- ============================================================
CREATE TABLE IF NOT EXISTS models (
    model_id            TEXT PRIMARY KEY,
    display_name        TEXT NOT NULL,
    model_family        TEXT,
    parameter_count     TEXT,
    quantization        TEXT,

    -- Sedcard (populated later by E³, Epoptis, manual)
    training_language   TEXT,
    strengths           TEXT,
    response_time_avg   REAL,
    work_quality        REAL,
    reasoning_depth     TEXT,
    notes               TEXT,

    registered_at       TEXT NOT NULL
);

-- ============================================================
-- Table 2: RUNTIME_INSTANCES — Deployment + State + Agent Spec
-- ============================================================
CREATE TABLE IF NOT EXISTS runtime_instances (
    runtime_profile_id  TEXT PRIMARY KEY,
    model_id            TEXT NOT NULL
                        REFERENCES models(model_id),

    -- Runtime identification
    runtime             TEXT NOT NULL,
    device              TEXT NOT NULL,
    container_image     TEXT,
    container_name      TEXT,
    runtime_version     TEXT,

    -- Network
    endpoint            TEXT,
    health_url          TEXT,
    port                INTEGER,

    -- Lifecycle scripts
    start_script        TEXT,
    stop_script         TEXT,

    -- Capabilities
    max_seq_len         INTEGER,
    capabilities        TEXT DEFAULT '{}',

    -- Warmup config
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,

    -- Agent Spec data (C3 resolver config, NULL for non-Agent-managed)
    agent_spec          TEXT,

    -- Runtime state (mutable, updated by S2)
    runtime_status      TEXT DEFAULT 'idle',
    last_updated        TEXT NOT NULL,

    registered_at       TEXT NOT NULL
);

-- ============================================================
-- Indices
-- ============================================================
CREATE INDEX IF NOT EXISTS idx_ri_model_id ON runtime_instances(model_id);
CREATE INDEX IF NOT EXISTS idx_ri_device ON runtime_instances(device);
CREATE INDEX IF NOT EXISTS idx_ri_runtime ON runtime_instances(runtime);

-- ============================================================
-- Schema metadata
-- ============================================================
CREATE TABLE IF NOT EXISTS _schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO _schema_meta (key, value) VALUES ('schema_version', '1');
"""

# Column lists for dataclass construction
_MODEL_COLUMNS = [
    "model_id", "display_name", "registered_at",
    "model_family", "parameter_count", "quantization",
    "training_language", "strengths", "response_time_avg",
    "work_quality", "reasoning_depth", "notes",
]

_INSTANCE_COLUMNS = [
    "runtime_profile_id", "model_id", "runtime", "device",
    "last_updated", "registered_at",
    "container_image", "container_name", "runtime_version",
    "endpoint", "health_url", "port",
    "start_script", "stop_script",
    "max_seq_len", "capabilities",
    "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
    "agent_spec", "runtime_status",
]

# SQL for the joined query (instances + models)
_JOIN_SQL = """\
SELECT
    ri.runtime_profile_id, ri.model_id, ri.runtime, ri.device,
    ri.last_updated, ri.registered_at,
    ri.container_image, ri.container_name, ri.runtime_version,
    ri.endpoint, ri.health_url, ri.port,
    ri.start_script, ri.stop_script,
    ri.max_seq_len, ri.capabilities,
    ri.warmup_prompt, ri.warmup_max_tokens, ri.warmup_timeout_sec,
    ri.agent_spec, ri.runtime_status,
    m.display_name, m.model_family, m.parameter_count, m.quantization
FROM runtime_instances ri
JOIN models m ON ri.model_id = m.model_id
"""


def _now_iso() -> str:
    """Return current UTC time as ISO string."""
    return datetime.now(timezone.utc).isoformat()


def _row_to_model(row: sqlite3.Row) -> Model:
    """Convert a sqlite3.Row to a Model dataclass."""
    return Model(
        model_id=row["model_id"],
        display_name=row["display_name"],
        registered_at=row["registered_at"],
        model_family=row["model_family"],
        parameter_count=row["parameter_count"],
        quantization=row["quantization"],
        training_language=row["training_language"],
        strengths=row["strengths"],
        response_time_avg=row["response_time_avg"],
        work_quality=row["work_quality"],
        reasoning_depth=row["reasoning_depth"],
        notes=row["notes"],
    )


def _row_to_instance(row: sqlite3.Row) -> RuntimeInstance:
    """Convert a sqlite3.Row to a RuntimeInstance dataclass."""
    return RuntimeInstance(
        runtime_profile_id=row["runtime_profile_id"],
        model_id=row["model_id"],
        runtime=row["runtime"],
        device=row["device"],
        last_updated=row["last_updated"],
        registered_at=row["registered_at"],
        container_image=row["container_image"],
        container_name=row["container_name"],
        runtime_version=row["runtime_version"],
        endpoint=row["endpoint"],
        health_url=row["health_url"],
        port=row["port"],
        start_script=row["start_script"],
        stop_script=row["stop_script"],
        max_seq_len=row["max_seq_len"],
        capabilities=row["capabilities"] or "{}",
        warmup_prompt=row["warmup_prompt"] or "Hi",
        warmup_max_tokens=row["warmup_max_tokens"] or 8,
        warmup_timeout_sec=row["warmup_timeout_sec"] or 30,
        agent_spec=row["agent_spec"],
        runtime_status=row["runtime_status"] or "idle",
    )


def _row_to_joined(row: sqlite3.Row) -> InstanceWithModel:
    """Convert a joined sqlite3.Row to an InstanceWithModel dataclass."""
    return InstanceWithModel(
        runtime_profile_id=row["runtime_profile_id"],
        model_id=row["model_id"],
        runtime=row["runtime"],
        device=row["device"],
        last_updated=row["last_updated"],
        registered_at=row["registered_at"],
        container_image=row["container_image"],
        container_name=row["container_name"],
        runtime_version=row["runtime_version"],
        endpoint=row["endpoint"],
        health_url=row["health_url"],
        port=row["port"],
        start_script=row["start_script"],
        stop_script=row["stop_script"],
        max_seq_len=row["max_seq_len"],
        capabilities=row["capabilities"] or "{}",
        warmup_prompt=row["warmup_prompt"] or "Hi",
        warmup_max_tokens=row["warmup_max_tokens"] or 8,
        warmup_timeout_sec=row["warmup_timeout_sec"] or 30,
        agent_spec=row["agent_spec"],
        runtime_status=row["runtime_status"] or "idle",
        display_name=row["display_name"],
        model_family=row["model_family"],
        parameter_count=row["parameter_count"],
        quantization=row["quantization"],
    )


class RegistryStore:
    """SQLite-backed registry for model and runtime data.

    Enforces:
      - Exclusive Slot: max 1 running Heavy per device
      - Running Heavy must have non-empty endpoint
      - Valid status transitions
      - FK integrity (models → runtime_instances)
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
        self._conn.executescript(_SCHEMA_SQL)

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

    def get_schema_version(self) -> int:
        cur = self._conn.execute(
            "SELECT value FROM _schema_meta WHERE key='schema_version'"
        )
        row = cur.fetchone()
        return int(row["value"]) if row else 0

    def is_wal_mode(self) -> bool:
        cur = self._conn.execute("PRAGMA journal_mode")
        row = cur.fetchone()
        return row[0].lower() == "wal" if row else False

    def count_models(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

    def count_instances(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM runtime_instances"
        ).fetchone()[0]

    # ==================================================================
    # MODELS CRUD
    # ==================================================================

    def add_model(self, model: Model) -> None:
        """Insert a new model. Raises IntegrityError if model_id exists."""
        self._conn.execute(
            "INSERT INTO models "
            "(model_id, display_name, model_family, parameter_count, quantization, "
            " training_language, strengths, response_time_avg, work_quality, "
            " reasoning_depth, notes, registered_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                model.model_id,
                model.display_name,
                model.model_family,
                model.parameter_count,
                model.quantization,
                model.training_language,
                model.strengths,
                model.response_time_avg,
                model.work_quality,
                model.reasoning_depth,
                model.notes,
                model.registered_at,
            ),
        )
        self._conn.commit()

    def get_model(self, model_id: str) -> Optional[Model]:
        """Return a Model by PK, or None."""
        cur = self._conn.execute(
            "SELECT * FROM models WHERE model_id = ?", (model_id,)
        )
        row = cur.fetchone()
        return _row_to_model(row) if row else None

    def list_models(self) -> list[Model]:
        """Return all models ordered by model_id."""
        cur = self._conn.execute("SELECT * FROM models ORDER BY model_id")
        return [_row_to_model(r) for r in cur.fetchall()]

    def update_model(self, model_id: str, /, **fields: Any) -> bool:
        """Update specific fields on a model. Returns True if row existed.

        Identity selector is positional-only so that forbidden PK updates
        arriving via **kwargs are rejected by domain validation, not by
        Python's argument binding (TypeError vs ValueError).

        Allowed fields: display_name, model_family, parameter_count,
        quantization, training_language, strengths, response_time_avg,
        work_quality, reasoning_depth, notes.
        """
        allowed = {
            "display_name", "model_family", "parameter_count", "quantization",
            "training_language", "strengths", "response_time_avg",
            "work_quality", "reasoning_depth", "notes",
        }
        invalid = set(fields) - allowed
        if invalid:
            raise ValueError(f"Cannot update model fields: {invalid}")
        if not fields:
            return self.get_model(model_id) is not None

        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [model_id]
        cur = self._conn.execute(
            f"UPDATE models SET {sets} WHERE model_id = ?", vals
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_model(self, model_id: str) -> bool:
        """Delete a model. Fails if instances still reference it (FK).

        Returns True if row existed.
        """
        cur = self._conn.execute(
            "DELETE FROM models WHERE model_id = ?", (model_id,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    # ==================================================================
    # RUNTIME INSTANCES CRUD
    # ==================================================================

    def add_instance(self, inst: RuntimeInstance) -> None:
        """Insert a new runtime instance. Raises IntegrityError if PK exists
        or model_id FK is invalid."""
        self._conn.execute(
            "INSERT INTO runtime_instances "
            "(runtime_profile_id, model_id, runtime, device, "
            " container_image, container_name, runtime_version, "
            " endpoint, health_url, port, "
            " start_script, stop_script, "
            " max_seq_len, capabilities, "
            " warmup_prompt, warmup_max_tokens, warmup_timeout_sec, "
            " agent_spec, runtime_status, last_updated, registered_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                inst.runtime_profile_id,
                inst.model_id,
                inst.runtime,
                inst.device,
                inst.container_image,
                inst.container_name,
                inst.runtime_version,
                inst.endpoint,
                inst.health_url,
                inst.port,
                inst.start_script,
                inst.stop_script,
                inst.max_seq_len,
                inst.capabilities,
                inst.warmup_prompt,
                inst.warmup_max_tokens,
                inst.warmup_timeout_sec,
                inst.agent_spec,
                inst.runtime_status,
                inst.last_updated,
                inst.registered_at,
            ),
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
        """Return all instances for a given model_id."""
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

        Identity selector is positional-only — see update_model() docstring.
        For status changes, use update_status() instead (enforces invariants).
        """
        forbidden = {"runtime_profile_id", "model_id", "runtime_status"}
        invalid = set(fields) & forbidden
        if invalid:
            raise ValueError(
                f"Cannot update via update_instance: {invalid}. "
                "Use update_status() for status changes."
            )
        allowed = {
            "device", "container_image", "container_name", "runtime_version",
            "endpoint", "health_url", "port",
            "start_script", "stop_script",
            "max_seq_len", "capabilities",
            "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
            "agent_spec", "runtime", "last_updated",
        }
        bad = set(fields) - allowed
        if bad:
            raise ValueError(f"Unknown instance fields: {bad}")
        if not fields:
            return self.get_instance(runtime_profile_id) is not None

        # Auto-set last_updated if not explicitly provided
        if "last_updated" not in fields:
            fields["last_updated"] = _now_iso()

        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [runtime_profile_id]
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
    # JOINED QUERIES
    # ==================================================================

    def get_instance_with_model(
        self, runtime_profile_id: str
    ) -> Optional[InstanceWithModel]:
        """Return joined instance + model data, or None."""
        cur = self._conn.execute(
            _JOIN_SQL + " WHERE ri.runtime_profile_id = ?",
            (runtime_profile_id,),
        )
        row = cur.fetchone()
        return _row_to_joined(row) if row else None

    def list_instances_with_models(self) -> list[InstanceWithModel]:
        """Return all instances joined with model data."""
        cur = self._conn.execute(
            _JOIN_SQL + " ORDER BY ri.runtime_profile_id"
        )
        return [_row_to_joined(r) for r in cur.fetchall()]

    def list_instances_with_models_for_device(
        self, device: str
    ) -> list[InstanceWithModel]:
        """Return all instances for a device, joined with model data."""
        cur = self._conn.execute(
            _JOIN_SQL + " WHERE ri.device = ? ORDER BY ri.runtime_profile_id",
            (device,),
        )
        return [_row_to_joined(r) for r in cur.fetchall()]

    def get_instances_by_model_id(
        self, model_id: str, device: str | None = None
    ) -> list[InstanceWithModel]:
        """Return all instances for a model_id, deterministically ordered.

        Selection priority (IC-2):
          1. Running instances first
          2. Preferred runtime (vllm > tensorrt > ollama)
          3. Alphabetical by runtime_profile_id (stable tiebreak)

        Args:
            model_id: Model identifier (e.g., 'qwen2.5:32b')
            device: Optional device filter (omit for single-device)

        Returns:
            Ordered list of InstanceWithModel. Caller picks first.
        """
        sql = (
            _JOIN_SQL
            + " WHERE ri.model_id = ?"
        )
        params: list[str] = [model_id]

        if device is not None:
            sql += " AND ri.device = ?"
            params.append(device)

        sql += (
            " ORDER BY"
            "  CASE WHEN ri.runtime_status = 'running' THEN 0 ELSE 1 END,"
            "  CASE ri.runtime"
            "    WHEN 'vllm' THEN 0"
            "    WHEN 'tensorrt' THEN 1"
            "    WHEN 'ollama' THEN 2"
            "    ELSE 3"
            "  END,"
            "  ri.runtime_profile_id"
        )

        cur = self._conn.execute(sql, params)
        return [_row_to_joined(r) for r in cur.fetchall()]

    # ==================================================================
    # OLLAMA AUTO-SYNC (WP 3.4.1, IC-1, IC-11)
    # ==================================================================

    def sync_ollama_instances(
        self,
        discovered_model_ids: list[str],
        device: str = "spark",
    ) -> dict:
        """Sync Ollama runtime instances from Agent2 discovery.

        Best-effort, idempotent (IC-1). Compares discovered models against
        existing Ollama instances in S0 for the given device.

        - New models: creates model row (if missing) + instance row
        - Gone models: deletes instance row, keeps model row (orphan strategy)
        - Empty list with call = valid state, triggers removals (IC-11)

        Args:
            discovered_model_ids: Model IDs from Agent2 (e.g., ['qwen2.5:32b'])
            device: Device identifier (default 'spark')

        Returns:
            {'registered': [...], 'removed': [...], 'unchanged': int}
        """
        now = _now_iso()
        discovered_set = set(discovered_model_ids)

        # Current Ollama instances on this device
        existing = self._conn.execute(
            "SELECT runtime_profile_id, model_id FROM runtime_instances "
            "WHERE runtime = 'ollama' AND device = ?",
            (device,),
        ).fetchall()
        existing_map = {r["model_id"]: r["runtime_profile_id"] for r in existing}
        existing_set = set(existing_map.keys())

        registered = []
        removed = []

        # --- Register new models ---
        for model_id in sorted(discovered_set - existing_set):
            # Ensure model row exists
            if self.get_model(model_id) is None:
                self.add_model(Model(
                    model_id=model_id,
                    display_name=model_id,
                    registered_at=now,
                ))

            # Create instance
            profile_id = f"ollama-{model_id}"
            self.add_instance(RuntimeInstance(
                runtime_profile_id=profile_id,
                model_id=model_id,
                runtime="ollama",
                device=device,
                last_updated=now,
                registered_at=now,
                capabilities='{"tools": false}',
                runtime_status="idle",
            ))
            registered.append(model_id)

        # --- Remove gone models ---
        for model_id in sorted(existing_set - discovered_set):
            profile_id = existing_map[model_id]
            self.delete_instance(profile_id)
            removed.append(model_id)

        unchanged = len(existing_set & discovered_set)
        return {
            "registered": registered,
            "removed": removed,
            "unchanged": unchanged,
        }

    def get_running_heavy_instance(
        self, device: str
    ) -> Optional[InstanceWithModel]:
        """Return the single running Heavy instance on a device, or None.

        Guaranteed at most 1 result by Exclusive Slot invariant.
        """
        placeholders = ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
        cur = self._conn.execute(
            _JOIN_SQL
            + " WHERE ri.device = ? "
            "  AND ri.runtime_status = 'running' "
            f"  AND ri.runtime NOT IN ({placeholders})",
            (device, *ALWAYS_ON_RUNTIMES),
        )
        row = cur.fetchone()
        return _row_to_joined(row) if row else None
