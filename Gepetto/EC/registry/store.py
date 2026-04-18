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
# Summary: "RegistryStore: SQLite CRUD for devices/profiles/runtime_instances (BL-032 AP-a2 schema v2) with WAL, invariants, exclusive slot."
# DocID: "c2d3e4f5a6b7890123456789012cdef0"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry.aliasing", "Gepetto.EC.Registry.models"]
# DependsOn: []
# ---
"""
S0 RegistryStore — SQLite database for devices, profiles, and runtime state.

Schema version 2 (BL-032 AP-a2). Replaces the legacy models +
runtime_instances shape with a unified devices + profiles + runtime_instances
trio where profile is source of truth for identity + technical config and
runtime_instances carries only live runtime state (keyed by profile_id FK).

Key invariants:
  - profile_alias matches PROFILE_ALIAS_REGEX; UNIQUE globally
  - FK: profiles.device_id → devices.device_id (ON DELETE RESTRICT)
  - FK: runtime_instances.profile_id → profiles.profile_id (ON DELETE RESTRICT)
  - Exclusive Slot: max 1 running Heavy per device (atomically enforced via
    JOIN on profiles.device_id)
  - Running Heavy MUST have non-empty endpoint
  - Timestamp monotonicity on last_updated
  - Valid status transitions
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from Gepetto.EC.registry.aliasing import MODEL_ALIAS_OVERRIDES
# NOTE: resolve_model_alias intentionally NOT imported — store consumes the
# override map directly in sync_ollama_instances for fail-closed-per-model
# behavior (BL-032 WP §8 Q2). Migration uses resolve_model_alias from aliasing.
from Gepetto.EC.registry.models import (
    Device,
    InstanceWithProfile,
    Profile,
    ProfileWithDevice,
    RuntimeInstance,
)

logger = logging.getLogger(__name__)

# Default DB location: Gepetto/EC/registry/data/registry.db
_DEFAULT_DB_DIR = Path(__file__).parent / "data"
_DEFAULT_DB_PATH = _DEFAULT_DB_DIR / "registry.db"

# Schema version: 2 = BL-032 AP-a2 (devices + profiles + runtime_instances with
# profile_id-PK). Version 1 was the legacy models + runtime_instances shape,
# migrated to 2 by migrate_bl032.py.
SCHEMA_VERSION = 2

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

# Default Ollama port — Router/M² talk to Ollama directly (not via Spark Agent).
# Used by sync_ollama_instances when creating new Ollama profiles.
OLLAMA_DEFAULT_PORT = 11434

# BL-032 (AP-a1): profile_alias format regex.
# Format: <device_id>.<runtime>.<model_alias>[.<quant_suffix>]
# - Level 1 (device_id): lowercase letters + digits
# - Level 2 (runtime):   lowercase letters only (digits excluded to avoid
#                        confusion with port-like suffixes)
# - Level 3 (model_alias): lowercase letters + digits
# - Level 4 (quant_suffix, optional): lowercase letters + digits
# Examples valid:
#   "local2.vllm.qwen32b"
#   "local2.vllm.qwen8b.nvfp4"
#   "local2.ollama.qwen14b"
# Examples invalid:
#   "Local2.vllm.qwen32b"           (uppercase)
#   "local2.vllm-api.qwen32b"       (hyphen)
#   "local2.vllm.qwen32b.fp4.extra" (5 levels)
PROFILE_ALIAS_REGEX = re.compile(
    r"^[a-z0-9]+\.[a-z]+\.[a-z0-9]+(\.[a-z0-9]+)?$"
)

_SCHEMA_SQL = """\
-- ============================================================
-- BL-032 AP-a2: Schema v2 — devices + profiles + runtime_instances
-- (legacy `models` table removed; runtime_instances reshaped with
--  profile_id as PK/FK)
-- ============================================================

-- Table 1: DEVICES — Physical/logical compute nodes
CREATE TABLE IF NOT EXISTS devices (
    device_id       TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    host            TEXT NOT NULL,
    port            INTEGER,
    type            TEXT NOT NULL CHECK(type IN ('local', 'remote')),
    registered_at   TEXT NOT NULL
);

-- Table 2: PROFILES — Unified identity + runtime config
CREATE TABLE IF NOT EXISTS profiles (
    profile_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_alias           TEXT NOT NULL UNIQUE,
    device_id               TEXT NOT NULL
                            REFERENCES devices(device_id) ON DELETE RESTRICT,
    model_alias             TEXT NOT NULL,

    -- Scraped from script headers (populated by sync-parser, AP-b3)
    model_handle            TEXT NOT NULL,
    runtime                 TEXT NOT NULL,
    container_image         TEXT,
    port                    INTEGER,
    cli_flags_json          TEXT NOT NULL DEFAULT '[]',

    -- Authored via CLI (`admin update-profile`)
    display_name            TEXT,
    fc_parser               TEXT,
    max_tokens_default      INTEGER,
    context_allowed_json    TEXT NOT NULL DEFAULT '[]',
    capabilities_json       TEXT NOT NULL DEFAULT '{}',
    worker_capable          INTEGER NOT NULL DEFAULT 0,
    chat_template           TEXT,
    reasoning_parser        TEXT,
    quirks_json             TEXT NOT NULL DEFAULT '{}',

    -- Sync metadata
    last_synced_at          TEXT,
    registered_at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_profiles_device_id ON profiles(device_id);
CREATE INDEX IF NOT EXISTS idx_profiles_model_alias ON profiles(model_alias);

-- Table 3: RUNTIME_INSTANCES — Live runtime state, keyed by profile_id
CREATE TABLE IF NOT EXISTS runtime_instances (
    profile_id          INTEGER PRIMARY KEY
                        REFERENCES profiles(profile_id) ON DELETE RESTRICT,
    last_updated        TEXT NOT NULL,
    registered_at       TEXT NOT NULL,
    container_name      TEXT,
    runtime_version     TEXT,
    endpoint            TEXT,
    health_url          TEXT,
    warmup_prompt       TEXT DEFAULT 'Hi',
    warmup_max_tokens   INTEGER DEFAULT 8,
    warmup_timeout_sec  INTEGER DEFAULT 30,
    agent_spec          TEXT,
    runtime_status      TEXT DEFAULT 'idle'
);

-- Schema metadata
CREATE TABLE IF NOT EXISTS _schema_meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
INSERT OR IGNORE INTO _schema_meta (key, value) VALUES ('schema_version', '2');
"""


# SQL for the joined query (profiles + devices). Unchanged from AP-a1.
_PROFILE_JOIN_SQL = """\
SELECT
    p.profile_id, p.profile_alias, p.device_id, p.model_alias,
    p.model_handle, p.runtime, p.registered_at,
    p.container_image, p.port, p.cli_flags_json,
    p.display_name, p.fc_parser, p.max_tokens_default,
    p.context_allowed_json, p.capabilities_json, p.worker_capable,
    p.chat_template, p.reasoning_parser, p.quirks_json,
    p.last_synced_at,
    d.display_name AS device_display_name,
    d.host         AS device_host,
    d.port         AS device_port,
    d.type         AS device_type
FROM profiles p
JOIN devices d ON p.device_id = d.device_id
"""


# SQL for the joined query (runtime_instances + profiles).
# Both registered_at columns are explicitly aliased to disambiguate.
_INSTANCE_PROFILE_JOIN_SQL = """\
SELECT
    ri.profile_id, ri.last_updated,
    ri.registered_at AS instance_registered_at,
    ri.container_name, ri.runtime_version,
    ri.endpoint, ri.health_url,
    ri.warmup_prompt, ri.warmup_max_tokens, ri.warmup_timeout_sec,
    ri.agent_spec, ri.runtime_status,
    p.profile_alias, p.device_id, p.model_alias, p.model_handle, p.runtime,
    p.registered_at AS profile_registered_at,
    p.display_name, p.container_image, p.port,
    p.fc_parser, p.max_tokens_default, p.context_allowed_json,
    p.capabilities_json, p.worker_capable,
    p.chat_template, p.reasoning_parser, p.quirks_json
FROM runtime_instances ri
JOIN profiles p ON ri.profile_id = p.profile_id
"""


def _now_iso() -> str:
    """Return current UTC time as ISO string."""
    return datetime.now(timezone.utc).isoformat()


def _validate_profile_alias(profile_alias: str) -> None:
    """Raise ValueError if profile_alias does not match PROFILE_ALIAS_REGEX.

    Shows both input and regex for actionable diagnosis (audience: admin/operator).
    """
    if not PROFILE_ALIAS_REGEX.match(profile_alias):
        raise ValueError(
            f"Invalid profile_alias {profile_alias!r}: "
            f"must match {PROFILE_ALIAS_REGEX.pattern}"
        )


# =====================================================================
# Row converters
# =====================================================================


def _row_to_device(row: sqlite3.Row) -> Device:
    """Convert a sqlite3.Row to a Device dataclass."""
    return Device(
        device_id=row["device_id"],
        display_name=row["display_name"],
        host=row["host"],
        type=row["type"],
        registered_at=row["registered_at"],
        port=row["port"],
    )


def _row_to_profile(row: sqlite3.Row) -> Profile:
    """Convert a sqlite3.Row to a Profile dataclass.

    Handles the INTEGER/bool conversion for worker_capable.
    """
    return Profile(
        profile_id=row["profile_id"],
        profile_alias=row["profile_alias"],
        device_id=row["device_id"],
        model_alias=row["model_alias"],
        model_handle=row["model_handle"],
        runtime=row["runtime"],
        registered_at=row["registered_at"],
        container_image=row["container_image"],
        port=row["port"],
        cli_flags_json=row["cli_flags_json"] or "[]",
        display_name=row["display_name"],
        fc_parser=row["fc_parser"],
        max_tokens_default=row["max_tokens_default"],
        context_allowed_json=row["context_allowed_json"] or "[]",
        capabilities_json=row["capabilities_json"] or "{}",
        worker_capable=bool(row["worker_capable"]),
        chat_template=row["chat_template"],
        reasoning_parser=row["reasoning_parser"],
        quirks_json=row["quirks_json"] or "{}",
        last_synced_at=row["last_synced_at"],
    )


def _row_to_profile_with_device(row: sqlite3.Row) -> ProfileWithDevice:
    """Convert a joined sqlite3.Row to a ProfileWithDevice dataclass."""
    return ProfileWithDevice(
        profile_id=row["profile_id"],
        profile_alias=row["profile_alias"],
        device_id=row["device_id"],
        model_alias=row["model_alias"],
        model_handle=row["model_handle"],
        runtime=row["runtime"],
        registered_at=row["registered_at"],
        device_display_name=row["device_display_name"],
        device_host=row["device_host"],
        device_type=row["device_type"],
        container_image=row["container_image"],
        port=row["port"],
        cli_flags_json=row["cli_flags_json"] or "[]",
        display_name=row["display_name"],
        fc_parser=row["fc_parser"],
        max_tokens_default=row["max_tokens_default"],
        context_allowed_json=row["context_allowed_json"] or "[]",
        capabilities_json=row["capabilities_json"] or "{}",
        worker_capable=bool(row["worker_capable"]),
        chat_template=row["chat_template"],
        reasoning_parser=row["reasoning_parser"],
        quirks_json=row["quirks_json"] or "{}",
        last_synced_at=row["last_synced_at"],
        device_port=row["device_port"],
    )


def _row_to_instance(row: sqlite3.Row) -> RuntimeInstance:
    """Convert a sqlite3.Row to a RuntimeInstance dataclass."""
    return RuntimeInstance(
        profile_id=row["profile_id"],
        last_updated=row["last_updated"],
        registered_at=row["registered_at"],
        container_name=row["container_name"],
        runtime_version=row["runtime_version"],
        endpoint=row["endpoint"],
        health_url=row["health_url"],
        warmup_prompt=row["warmup_prompt"] or "Hi",
        warmup_max_tokens=row["warmup_max_tokens"] or 8,
        warmup_timeout_sec=row["warmup_timeout_sec"] or 30,
        agent_spec=row["agent_spec"],
        runtime_status=row["runtime_status"] or "idle",
    )


def _row_to_instance_with_profile(row: sqlite3.Row) -> InstanceWithProfile:
    """Convert a joined sqlite3.Row to an InstanceWithProfile dataclass.

    The SQL aliases ri.registered_at → instance_registered_at and
    p.registered_at → profile_registered_at (see _INSTANCE_PROFILE_JOIN_SQL).
    """
    return InstanceWithProfile(
        # Instance fields
        profile_id=row["profile_id"],
        last_updated=row["last_updated"],
        registered_at=row["instance_registered_at"],
        container_name=row["container_name"],
        runtime_version=row["runtime_version"],
        endpoint=row["endpoint"],
        health_url=row["health_url"],
        warmup_prompt=row["warmup_prompt"] or "Hi",
        warmup_max_tokens=row["warmup_max_tokens"] or 8,
        warmup_timeout_sec=row["warmup_timeout_sec"] or 30,
        agent_spec=row["agent_spec"],
        runtime_status=row["runtime_status"] or "idle",
        # Profile fields
        profile_alias=row["profile_alias"],
        profile_registered_at=row["profile_registered_at"],
        device_id=row["device_id"],
        model_alias=row["model_alias"],
        model_handle=row["model_handle"],
        runtime=row["runtime"],
        display_name=row["display_name"],
        container_image=row["container_image"],
        port=row["port"],
        fc_parser=row["fc_parser"],
        max_tokens_default=row["max_tokens_default"],
        context_allowed_json=row["context_allowed_json"] or "[]",
        capabilities_json=row["capabilities_json"] or "{}",
        worker_capable=bool(row["worker_capable"]),
        chat_template=row["chat_template"],
        reasoning_parser=row["reasoning_parser"],
        quirks_json=row["quirks_json"] or "{}",
    )


# =====================================================================
# RegistryStore
# =====================================================================


class RegistryStore:
    """SQLite-backed registry for devices, profiles, and runtime_instances.

    Enforces:
      - profile_alias format (regex) and global uniqueness
      - FK integrity (devices → profiles; profiles → runtime_instances)
      - Exclusive Slot: max 1 running Heavy per device (via profiles.device_id)
      - Running Heavy must have non-empty endpoint
      - Valid status transitions
    """

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            db_path = _DEFAULT_DB_PATH
        self._db_path = Path(db_path)
        if str(self._db_path) != ":memory:":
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

    def count_devices(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]

    def count_profiles(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]

    def count_instances(self) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM runtime_instances"
        ).fetchone()[0]

    # For migration preflight compatibility: count_models probes the legacy
    # `models` table if it still exists (v1 DB), returns 0 on v2 DB.
    def count_models(self) -> int:
        """Count rows in the legacy `models` table. Returns 0 if the table
        has been dropped (normal state in schema v2)."""
        if not self.table_exists("models"):
            return 0
        return self._conn.execute("SELECT COUNT(*) FROM models").fetchone()[0]

    # ==================================================================
    # DEVICES CRUD
    # ==================================================================

    def add_device(self, device: Device) -> None:
        """Insert a new device. Raises IntegrityError if device_id exists
        or if `type` violates the CHECK constraint."""
        self._conn.execute(
            "INSERT INTO devices "
            "(device_id, display_name, host, port, type, registered_at) "
            "VALUES (?,?,?,?,?,?)",
            (
                device.device_id,
                device.display_name,
                device.host,
                device.port,
                device.type,
                device.registered_at,
            ),
        )
        self._conn.commit()

    def get_device(self, device_id: str) -> Optional[Device]:
        """Return a Device by PK, or None."""
        cur = self._conn.execute(
            "SELECT * FROM devices WHERE device_id = ?", (device_id,)
        )
        row = cur.fetchone()
        return _row_to_device(row) if row else None

    def list_devices(self) -> list[Device]:
        """Return all devices ordered by device_id."""
        cur = self._conn.execute("SELECT * FROM devices ORDER BY device_id")
        return [_row_to_device(r) for r in cur.fetchall()]

    def update_device(self, device_id: str, /, **fields: Any) -> bool:
        """Update specific fields on a device. Returns True if row existed.

        Forbidden fields: device_id (PK), registered_at (immutable).
        Allowed fields: display_name, host, port, type.
        """
        allowed = {"display_name", "host", "port", "type"}
        invalid = set(fields) - allowed
        if invalid:
            raise ValueError(f"Cannot update device fields: {invalid}")
        if not fields:
            return self.get_device(device_id) is not None

        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [device_id]
        cur = self._conn.execute(
            f"UPDATE devices SET {sets} WHERE device_id = ?", vals
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_device(self, device_id: str) -> bool:
        """Delete a device. Raises ValueError if profiles reference it.

        Returns True if row existed, False if not found.
        """
        cur = self._conn.execute(
            "SELECT COUNT(*) FROM profiles WHERE device_id = ?",
            (device_id,),
        )
        n_refs = cur.fetchone()[0]
        if n_refs > 0:
            raise ValueError(
                f"Cannot delete device '{device_id}': "
                f"{n_refs} profile(s) still reference it. "
                "Delete or reassign those profiles first."
            )

        cur = self._conn.execute(
            "DELETE FROM devices WHERE device_id = ?", (device_id,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    # ==================================================================
    # PROFILES CRUD
    # ==================================================================

    def add_profile(self, profile: Profile) -> int:
        """Insert a new profile. Returns the generated profile_id.

        Validates profile_alias against PROFILE_ALIAS_REGEX.
        Raises ValueError on invalid alias.
        Raises sqlite3.IntegrityError on duplicate alias or FK violation.

        The profile_id field on the input dataclass is ignored — the DB
        generates the PK via AUTOINCREMENT.
        """
        _validate_profile_alias(profile.profile_alias)

        cur = self._conn.execute(
            "INSERT INTO profiles "
            "(profile_alias, device_id, model_alias, model_handle, runtime, "
            " container_image, port, cli_flags_json, "
            " display_name, fc_parser, max_tokens_default, "
            " context_allowed_json, capabilities_json, worker_capable, "
            " chat_template, reasoning_parser, quirks_json, "
            " last_synced_at, registered_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                profile.profile_alias,
                profile.device_id,
                profile.model_alias,
                profile.model_handle,
                profile.runtime,
                profile.container_image,
                profile.port,
                profile.cli_flags_json,
                profile.display_name,
                profile.fc_parser,
                profile.max_tokens_default,
                profile.context_allowed_json,
                profile.capabilities_json,
                int(profile.worker_capable),
                profile.chat_template,
                profile.reasoning_parser,
                profile.quirks_json,
                profile.last_synced_at,
                profile.registered_at,
            ),
        )
        self._conn.commit()
        return cur.lastrowid

    def get_profile_by_id(self, profile_id: int) -> Optional[Profile]:
        """Return a Profile by internal PK, or None."""
        cur = self._conn.execute(
            "SELECT * FROM profiles WHERE profile_id = ?", (profile_id,)
        )
        row = cur.fetchone()
        return _row_to_profile(row) if row else None

    def get_profile_by_alias(self, profile_alias: str) -> Optional[Profile]:
        """Return a Profile by external alias, or None.

        Primary read path for M², S5, UI.
        """
        cur = self._conn.execute(
            "SELECT * FROM profiles WHERE profile_alias = ?", (profile_alias,)
        )
        row = cur.fetchone()
        return _row_to_profile(row) if row else None

    def list_profiles(self) -> list[Profile]:
        """Return all profiles ordered by profile_alias."""
        cur = self._conn.execute(
            "SELECT * FROM profiles ORDER BY profile_alias"
        )
        return [_row_to_profile(r) for r in cur.fetchall()]

    def list_profiles_by_device(self, device_id: str) -> list[Profile]:
        """Return all profiles for a given device, ordered by profile_alias."""
        cur = self._conn.execute(
            "SELECT * FROM profiles WHERE device_id = ? ORDER BY profile_alias",
            (device_id,),
        )
        return [_row_to_profile(r) for r in cur.fetchall()]

    def update_profile(self, profile_id: int, /, **fields: Any) -> bool:
        """Update specific fields on a profile. Returns True if row existed.

        Forbidden fields: profile_id (PK), registered_at (immutable).
        If profile_alias is updated, it is re-validated against the regex
        and a duplicate-alias will raise sqlite3.IntegrityError via the
        UNIQUE constraint.

        worker_capable is converted from bool to int transparently.
        """
        allowed = {
            "profile_alias", "device_id", "model_alias",
            "model_handle", "runtime", "container_image", "port",
            "cli_flags_json",
            "display_name", "fc_parser", "max_tokens_default",
            "context_allowed_json", "capabilities_json", "worker_capable",
            "chat_template", "reasoning_parser", "quirks_json",
            "last_synced_at",
        }
        invalid = set(fields) - allowed
        if invalid:
            raise ValueError(f"Cannot update profile fields: {invalid}")
        if not fields:
            return self.get_profile_by_id(profile_id) is not None

        # Re-validate alias if it's being touched
        if "profile_alias" in fields:
            _validate_profile_alias(fields["profile_alias"])

        # Convert worker_capable bool → int for DB
        if "worker_capable" in fields:
            fields = dict(fields)
            fields["worker_capable"] = int(fields["worker_capable"])

        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [profile_id]
        cur = self._conn.execute(
            f"UPDATE profiles SET {sets} WHERE profile_id = ?", vals
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_profile(self, profile_id: int) -> bool:
        """Delete a profile. Raises ValueError if runtime_instances reference it.

        Returns True if row existed, False if not found.
        """
        cur = self._conn.execute(
            "SELECT COUNT(*) FROM runtime_instances WHERE profile_id = ?",
            (profile_id,),
        )
        n_refs = cur.fetchone()[0]
        if n_refs > 0:
            raise ValueError(
                f"Cannot delete profile '{profile_id}': "
                f"{n_refs} runtime_instance(s) still reference it. "
                "Delete those instances first."
            )

        cur = self._conn.execute(
            "DELETE FROM profiles WHERE profile_id = ?", (profile_id,)
        )
        self._conn.commit()
        return cur.rowcount > 0

    # ==================================================================
    # RUNTIME INSTANCES CRUD
    # ==================================================================

    def add_instance(self, inst: RuntimeInstance) -> None:
        """Insert a new runtime instance.

        Raises sqlite3.IntegrityError if profile_id FK is invalid or
        profile_id PK already exists.
        """
        self._conn.execute(
            "INSERT INTO runtime_instances "
            "(profile_id, last_updated, registered_at, "
            " container_name, runtime_version, "
            " endpoint, health_url, "
            " warmup_prompt, warmup_max_tokens, warmup_timeout_sec, "
            " agent_spec, runtime_status) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                inst.profile_id,
                inst.last_updated,
                inst.registered_at,
                inst.container_name,
                inst.runtime_version,
                inst.endpoint,
                inst.health_url,
                inst.warmup_prompt,
                inst.warmup_max_tokens,
                inst.warmup_timeout_sec,
                inst.agent_spec,
                inst.runtime_status,
            ),
        )
        self._conn.commit()

    def get_instance(self, profile_id: int) -> Optional[RuntimeInstance]:
        """Return a RuntimeInstance by profile_id, or None."""
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances WHERE profile_id = ?",
            (profile_id,),
        )
        row = cur.fetchone()
        return _row_to_instance(row) if row else None

    def list_instances(self) -> list[RuntimeInstance]:
        """Return all instances ordered by profile_id."""
        cur = self._conn.execute(
            "SELECT * FROM runtime_instances ORDER BY profile_id"
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def list_instances_by_device_id(
        self, device_id: str
    ) -> list[RuntimeInstance]:
        """Return all instances on a given device (via JOIN to profiles)."""
        cur = self._conn.execute(
            "SELECT ri.* FROM runtime_instances ri "
            "JOIN profiles p ON ri.profile_id = p.profile_id "
            "WHERE p.device_id = ? "
            "ORDER BY ri.profile_id",
            (device_id,),
        )
        return [_row_to_instance(r) for r in cur.fetchall()]

    def update_instance(self, profile_id: int, /, **fields: Any) -> bool:
        """Update specific fields on an instance. Returns True if row existed.

        Forbidden fields: profile_id (PK/FK), registered_at (immutable),
        runtime_status (use update_status() instead to enforce invariants).
        """
        allowed = {
            "container_name", "runtime_version",
            "endpoint", "health_url",
            "warmup_prompt", "warmup_max_tokens", "warmup_timeout_sec",
            "agent_spec",
            "last_updated",
        }
        invalid = set(fields) - allowed
        if invalid:
            # Distinguish "forbidden" from "unknown" for better error messages.
            forbidden = {"profile_id", "registered_at", "runtime_status"}
            forbidden_hits = set(fields) & forbidden
            if forbidden_hits:
                raise ValueError(
                    f"Cannot update via update_instance: {forbidden_hits}. "
                    "Use update_status() for runtime_status changes; "
                    "profile_id and registered_at are immutable."
                )
            raise ValueError(f"Unknown instance fields: {invalid}")
        if not fields:
            return self.get_instance(profile_id) is not None

        # Auto-set last_updated if not explicitly provided
        if "last_updated" not in fields:
            fields = dict(fields)
            fields["last_updated"] = _now_iso()

        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [profile_id]
        cur = self._conn.execute(
            f"UPDATE runtime_instances SET {sets} WHERE profile_id = ?",
            vals,
        )
        self._conn.commit()
        return cur.rowcount > 0

    def delete_instance(self, profile_id: int) -> bool:
        """Delete a runtime instance. Returns True if row existed."""
        cur = self._conn.execute(
            "DELETE FROM runtime_instances WHERE profile_id = ?",
            (profile_id,),
        )
        self._conn.commit()
        return cur.rowcount > 0

    # ==================================================================
    # STATUS + EXCLUSIVE SLOT INVARIANT
    # ==================================================================

    def update_status(self, profile_id: int, status: str) -> bool:
        """Update runtime status with invariant enforcement.

        Exclusive Slot: setting a Heavy instance to 'running' on a device
        atomically demotes any other running Heavy on the same device to
        'idle'. Device membership is resolved via JOIN on profiles.device_id.

        Running Heavy must have non-empty endpoint.

        Returns True if the instance existed and was updated.
        Raises ValueError for invalid status or invalid transition.
        """
        if status not in VALID_STATUSES:
            raise ValueError(
                f"Invalid status '{status}'. Must be one of: {VALID_STATUSES}"
            )

        now = _now_iso()

        with self._conn:
            # Fetch instance + profile in one JOIN
            cur = self._conn.execute(
                "SELECT ri.runtime_status, ri.endpoint, "
                "       p.device_id, p.runtime "
                "FROM runtime_instances ri "
                "JOIN profiles p ON ri.profile_id = p.profile_id "
                "WHERE ri.profile_id = ?",
                (profile_id,),
            )
            row = cur.fetchone()
            if not row:
                return False

            current_status = row["runtime_status"] or "idle"
            device_id = row["device_id"]
            runtime = row["runtime"]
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
                        f"Cannot set profile_id={profile_id} to 'running': "
                        "endpoint is empty. Running Heavy requires a non-empty endpoint."
                    )

            # Exclusive Slot enforcement — demote all other running Heavy on
            # the same device via subquery against profiles (portable; no
            # reliance on SQLite 3.33+ UPDATE...FROM syntax).
            if status == "running" and runtime not in ALWAYS_ON_RUNTIMES:
                placeholders = ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
                self._conn.execute(
                    f"UPDATE runtime_instances "
                    f"SET runtime_status = 'idle', last_updated = ? "
                    f"WHERE profile_id IN ("
                    f"  SELECT p.profile_id FROM profiles p "
                    f"  WHERE p.device_id = ? "
                    f"    AND p.runtime NOT IN ({placeholders})"
                    f") "
                    f"  AND runtime_status = 'running' "
                    f"  AND profile_id != ?",
                    (now, device_id, *ALWAYS_ON_RUNTIMES, profile_id),
                )

            # Update the target instance
            self._conn.execute(
                "UPDATE runtime_instances "
                "SET runtime_status = ?, last_updated = ? "
                "WHERE profile_id = ?",
                (status, now, profile_id),
            )

        return True

    # ==================================================================
    # PROFILE JOINED QUERIES
    # ==================================================================

    def get_profile_with_device(
        self, profile_alias: str
    ) -> Optional[ProfileWithDevice]:
        """Return joined profile + device data by alias, or None."""
        cur = self._conn.execute(
            _PROFILE_JOIN_SQL + " WHERE p.profile_alias = ?",
            (profile_alias,),
        )
        row = cur.fetchone()
        return _row_to_profile_with_device(row) if row else None

    def list_profiles_with_devices(self) -> list[ProfileWithDevice]:
        """Return all profiles joined with device data, ordered by profile_alias."""
        cur = self._conn.execute(
            _PROFILE_JOIN_SQL + " ORDER BY p.profile_alias"
        )
        return [_row_to_profile_with_device(r) for r in cur.fetchall()]

    # ==================================================================
    # INSTANCE-WITH-PROFILE JOINED QUERIES
    # ==================================================================

    def get_instance_with_profile(
        self, profile_alias: str
    ) -> Optional[InstanceWithProfile]:
        """Return joined instance + profile by profile_alias, or None.

        Primary read path for M², S5, UI.
        """
        cur = self._conn.execute(
            _INSTANCE_PROFILE_JOIN_SQL + " WHERE p.profile_alias = ?",
            (profile_alias,),
        )
        row = cur.fetchone()
        return _row_to_instance_with_profile(row) if row else None

    def get_instance_with_profile_by_id(
        self, profile_id: int
    ) -> Optional[InstanceWithProfile]:
        """Return joined instance + profile by profile_id (int PK), or None."""
        cur = self._conn.execute(
            _INSTANCE_PROFILE_JOIN_SQL + " WHERE ri.profile_id = ?",
            (profile_id,),
        )
        row = cur.fetchone()
        return _row_to_instance_with_profile(row) if row else None

    def list_instances_with_profiles(self) -> list[InstanceWithProfile]:
        """Return all instances joined with profile data.

        Consumer: Admin-CLI `list`, M² bulk reads.
        """
        cur = self._conn.execute(
            _INSTANCE_PROFILE_JOIN_SQL + " ORDER BY p.profile_alias"
        )
        return [_row_to_instance_with_profile(r) for r in cur.fetchall()]

    def list_instances_with_profiles_for_device(
        self, device_id: str
    ) -> list[InstanceWithProfile]:
        """Return all instances on a device, joined with profile data.

        Consumer: UI RuntimeLauncher (per-device field).
        """
        cur = self._conn.execute(
            _INSTANCE_PROFILE_JOIN_SQL
            + " WHERE p.device_id = ? ORDER BY p.profile_alias",
            (device_id,),
        )
        return [_row_to_instance_with_profile(r) for r in cur.fetchall()]

    def get_running_heavy_instance(
        self, device_id: str
    ) -> Optional[InstanceWithProfile]:
        """Return the single running Heavy instance on a device, or None.

        Guaranteed at most 1 result by Exclusive Slot invariant.
        """
        placeholders = ",".join("?" for _ in ALWAYS_ON_RUNTIMES)
        cur = self._conn.execute(
            _INSTANCE_PROFILE_JOIN_SQL
            + " WHERE p.device_id = ? "
              "  AND ri.runtime_status = 'running' "
              f"  AND p.runtime NOT IN ({placeholders})",
            (device_id, *ALWAYS_ON_RUNTIMES),
        )
        row = cur.fetchone()
        return _row_to_instance_with_profile(row) if row else None

    # ==================================================================
    # OLLAMA AUTO-SYNC (BL-032 AP-a2 rewrite)
    # ==================================================================

    def sync_ollama_instances(
        self,
        discovered_model_ids: list[str],
        device_id: str = "local2",
    ) -> dict:
        """Sync Ollama runtime instances from Agent2 discovery.

        Best-effort, idempotent. Compares discovered model handles against
        existing Ollama profiles on the given device.

        Policy (BL-032 WP §8 Q2, fail-closed-per-model):
          - Unknown handle (not in MODEL_ALIAS_OVERRIDES) → skipped + warning.
            Other handles continue to sync.
          - Known handle, new → Profile + Instance created (port=11434,
            worker_capable=False, capabilities.tools=false).
          - Known handle, existing Profile but missing Instance → Instance
            recreated (reported as 'registered').
          - Known handle, existing Profile + Instance → unchanged.
          - Gone handle (existing Profile but no longer discovered) →
            Instance deleted; Profile kept (orphan strategy — Operator may
            have curated display_name/quirks).

        Args:
            discovered_model_ids: Model handles from Agent2 (e.g., ['qwen2.5:32b'])
            device_id: Device identifier (default 'local2')

        Returns:
            {
                'registered': [...],   # new profiles OR new instances on existing profiles
                'removed':    [...],   # instances deleted (profile kept)
                'unchanged':  int,     # profile + instance both intact
                'skipped':    [...],   # handles without MODEL_ALIAS_OVERRIDES entry
            }
        """
        now = _now_iso()
        discovered_set = set(discovered_model_ids)

        # Build existing-profile map: handle → (profile_id, profile_alias)
        existing_profiles: dict[str, tuple[int, str]] = {
            p.model_handle: (p.profile_id, p.profile_alias)
            for p in self.list_profiles_by_device(device_id)
            if p.runtime == "ollama"
        }
        existing_handles = set(existing_profiles)

        registered: list[str] = []
        removed: list[str] = []
        skipped: list[str] = []
        unchanged = 0

        # ---- NEW handles (discovered, not in existing profiles) ----
        for handle in sorted(discovered_set - existing_handles):
            if handle not in MODEL_ALIAS_OVERRIDES:
                logger.warning(
                    "[ollama-sync] Unknown model_handle %r — skipping. "
                    "Add an entry to aliasing.MODEL_ALIAS_OVERRIDES and retry.",
                    handle,
                )
                skipped.append(handle)
                continue

            model_alias = MODEL_ALIAS_OVERRIDES[handle]
            profile_alias = f"{device_id}.ollama.{model_alias}"

            # Create Profile with Ollama defaults
            profile_id = self.add_profile(Profile(
                profile_id=0,  # AUTOINCREMENT fills this
                profile_alias=profile_alias,
                device_id=device_id,
                model_alias=model_alias,
                model_handle=handle,
                runtime="ollama",
                container_image=None,
                port=OLLAMA_DEFAULT_PORT,
                cli_flags_json="[]",
                display_name=handle,
                fc_parser=None,
                max_tokens_default=None,
                context_allowed_json="[]",
                capabilities_json='{"tools": false, "reasoning": null, "streaming": null, "vision": null}',
                worker_capable=False,
                chat_template=None,
                reasoning_parser=None,
                quirks_json="{}",
                last_synced_at=now,
                registered_at=now,
            ))

            # Create Instance (always-on runtime: idle state, no endpoint)
            self.add_instance(RuntimeInstance(
                profile_id=profile_id,
                last_updated=now,
                registered_at=now,
                runtime_status="idle",
            ))
            registered.append(handle)

        # ---- KNOWN handles (discovered AND profile exists) ----
        for handle in sorted(discovered_set & existing_handles):
            profile_id, _ = existing_profiles[handle]
            if self.get_instance(profile_id) is None:
                # Profile exists but instance was deleted — recreate instance.
                self.add_instance(RuntimeInstance(
                    profile_id=profile_id,
                    last_updated=now,
                    registered_at=now,
                    runtime_status="idle",
                ))
                registered.append(handle)
            else:
                unchanged += 1

        # ---- GONE handles (profile exists but not discovered) ----
        for handle in sorted(existing_handles - discovered_set):
            profile_id, _ = existing_profiles[handle]
            if self.get_instance(profile_id) is not None:
                self.delete_instance(profile_id)
            removed.append(handle)

        return {
            "registered": registered,
            "removed":    removed,
            "unchanged":  unchanged,
            "skipped":    skipped,
        }
