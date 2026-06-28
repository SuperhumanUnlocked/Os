# ---
# Header_Standard: "V1.4"
# Title: "S0 Registry Tooling"
# DocType: "Code"
# CodeType: "Library"
# System: "Gepetto"
# Component: "Gepetto.EC.Registry"
# FilePath: "Gepetto/EC/registry/tooling.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: "RegistryTooling: validated CRUD with Pydantic + cross-DB FK, reduced auto-backup."
# DocID: "d3e4f5a6b7c8901234567890123def01"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Registry", "Gepetto.MK.Governance"]
# DependsOn: ["pip:pydantic@2"]
# ---
"""
S0 Registry Tooling — validated write-side library for runtime_instances.

Three responsibilities:
  1. Pydantic validators that enforce the invariants:
       - value <= max_technical (context, kv_cache_budget)
       - worker_context_limit <= context_ui_max
       - cli_flags / quirks / kv_cache_dtype_allowed parseable as JSON
       - enum echo for worker_status, fc_parser, created_via
  2. CRUD wrappers around RegistryStore that run validation before any
     write reaches the DB.
  3. Reduced auto-backup: pre-import + pre-delete only. INSERT and
     UPDATE are not destructive — Phase-0 backup + provenance columns
     cover those cases.

Cross-DB FK validation for client_id is performed against MKStore. The
caller passes an MKStore instance; tooling does not own the connection
lifecycle. If no MKStore is supplied, FK validation is skipped — the
caller takes responsibility (e.g., bootstrap scripts, tests).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore, _DEFAULT_DB_PATH

logger = logging.getLogger(__name__)


# ======================================================================
# Constants — fixed enums
# ======================================================================

WORKER_STATUS_VALUES = {"recommended", "supported", "experimental", "paused"}
CREATED_VIA_VALUES = {"assessment", "admin_bootstrap", "admin_hotfix", "migration"}

# fc_parser is operator-set without a Phase-1 source; the allowed set is
# the live universe of supported parsers as of 2026-04-27. Adding a new
# parser is a deliberate code change here, mirroring the runtime support.
FC_PARSER_VALUES = {"hermes", "qwen3_xml", "llama3_json", "mistral", "pythonic"}

CLIENT_TYPE_INTERNAL = "internal"
CLIENT_TYPE_EXTERNAL = "external"


# ======================================================================
# Auto-backup — reduced to pre-destructive operations
# ======================================================================

_BACKUP_DIR = _DEFAULT_DB_PATH.parent / "backups"


def _auto_export(store: RegistryStore, operation: str) -> Optional[Path]:
    """Write a pre-destructive JSON snapshot of all runtime_instances.

    Triggered only by destructive operations (pre_import, pre_delete).
    INSERT and UPDATE rely on Phase-0 backup + provenance columns +
    last_updated for recoverability.

    Returns the snapshot path on success, None on failure (logged but
    not raised — backup failure should not block the operation).
    """
    try:
        _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_path = _BACKUP_DIR / f"registry_{ts}_{operation}.json"

        instances = store.list_instances()
        snapshot = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "operation": operation,
            "count": len(instances),
            "instances": [_instance_to_dict(i) for i in instances],
        }
        backup_path.write_text(
            json.dumps(snapshot, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Auto-backup: %s (%d instances)", backup_path.name, len(instances))
        return backup_path
    except Exception as e:
        logger.warning("Auto-backup failed for '%s': %s", operation, e)
        return None


def _instance_to_dict(inst: RuntimeInstance) -> dict[str, Any]:
    """Render a RuntimeInstance to a JSON-serializable dict.

    Preserves all 55 columns. Used by auto-backup and CLI export.
    """
    return {
        # Identity
        "runtime_profile_id": inst.runtime_profile_id,
        "model_id": inst.model_id,
        "runtime": inst.runtime,
        "device": inst.device,
        "last_updated": inst.last_updated,
        "registered_at": inst.registered_at,
        # Provider binding
        "client_id": inst.client_id,
        # Container
        "container_image": inst.container_image,
        "container_name": inst.container_name,
        "runtime_version": inst.runtime_version,
        # Network
        "endpoint": inst.endpoint,
        "health_url": inst.health_url,
        "port": inst.port,
        # Lifecycle
        "start_script": inst.start_script,
        "stop_script": inst.stop_script,
        # Capabilities
        "max_seq_len": inst.max_seq_len,
        "capabilities": inst.capabilities,
        "worker_capable": inst.worker_capable,
        "fc_parser": inst.fc_parser,
        # KV-cache + Profile-Start (bounds + UI-values)
        "context_max_technical": inst.context_max_technical,
        "context_ui_max": inst.context_ui_max,
        "max_context_ui_value": inst.max_context_ui_value,
        "max_context_ui_min": inst.max_context_ui_min,
        "kv_cache_budget_max_technical": inst.kv_cache_budget_max_technical,
        "kv_cache_budget_ui_max": inst.kv_cache_budget_ui_max,
        "kv_cache_budget_ui_value": inst.kv_cache_budget_ui_value,
        "kv_cache_budget_ui_min": inst.kv_cache_budget_ui_min,
        "kv_cache_dtype": inst.kv_cache_dtype,
        "kv_cache_dtype_allowed": inst.kv_cache_dtype_allowed,
        "kv_cache_dtype_ui_value": inst.kv_cache_dtype_ui_value,
        # Worker Governance
        "worker_status": inst.worker_status,
        "default_max_tokens": inst.default_max_tokens,
        "default_temperature": inst.default_temperature,
        "worker_context_limit": inst.worker_context_limit,
        "worker_context_ui_value": inst.worker_context_ui_value,
        # Runtime extras
        "cli_flags": inst.cli_flags,
        "quirks": inst.quirks,
        # Sedcard
        "model_display_name": inst.model_display_name,
        "model_family": inst.model_family,
        "parameter_count": inst.parameter_count,
        "quantization": inst.quantization,
        "training_language": inst.training_language,
        "strengths": inst.strengths,
        "reasoning_depth": inst.reasoning_depth,
        "notes": inst.notes,
        "work_quality": inst.work_quality,
        "response_time_avg": inst.response_time_avg,
        # Warmup
        "warmup_prompt": inst.warmup_prompt,
        "warmup_max_tokens": inst.warmup_max_tokens,
        "warmup_timeout_sec": inst.warmup_timeout_sec,
        # State (incl. lifecycle timestamp)
        "runtime_status": inst.runtime_status,
        "runtime_status_since": inst.runtime_status_since,
        # Provenance
        "created_via": inst.created_via,
        "created_by": inst.created_by,
        "created_at": inst.created_at,
    }


# ======================================================================
# Pydantic validation — local to tooling.py
# ======================================================================

def _is_parseable_json_object(value: str) -> bool:
    """True if value parses to a JSON object (dict)."""
    try:
        return isinstance(json.loads(value), dict)
    except (ValueError, TypeError):
        return False


def _is_parseable_json_array(value: str) -> bool:
    """True if value parses to a JSON array (list)."""
    try:
        return isinstance(json.loads(value), list)
    except (ValueError, TypeError):
        return False


class InstanceWriteModel(BaseModel):
    """Pydantic validator for runtime_instances writes.

    Mirrors the RuntimeInstance dataclass field set, but with active
    validation rules. Used by RegistryTooling before every INSERT/UPDATE.

    For UPDATEs only a subset of fields is supplied — the model uses
    `model_config = {"extra": "forbid"}` to reject typos, and runs
    cross-field validators only when the relevant fields are present.
    """

    model_config = ConfigDict(extra="forbid")

    # --- Identity -----------------------------------------------------
    runtime_profile_id: Optional[str] = None
    model_id: Optional[str] = None
    runtime: Optional[str] = None
    device: Optional[str] = None
    last_updated: Optional[str] = None
    registered_at: Optional[str] = None

    # --- Provider binding ---------------------------------------------
    client_id: Optional[str] = None

    # --- Container ----------------------------------------------------
    container_image: Optional[str] = None
    container_name: Optional[str] = None
    runtime_version: Optional[str] = None

    # --- Network ------------------------------------------------------
    endpoint: Optional[str] = None
    health_url: Optional[str] = None
    port: Optional[int] = Field(default=None, ge=1, le=65535)

    # --- Lifecycle ----------------------------------------------------
    start_script: Optional[str] = None
    stop_script: Optional[str] = None

    # --- Capabilities -------------------------------------------------
    max_seq_len: Optional[int] = Field(default=None, ge=1)
    capabilities: Optional[str] = None
    worker_capable: Optional[bool] = None
    fc_parser: Optional[str] = None

    # --- KV-cache + Profile-Start -------------------------------------
    # *_ui_max bounds are tooling-authored. The *_ui_value / *_ui_min are
    # S2/operator-authored runtime state; tooling does not author them but
    # MUST accept them so a full backup round-trips (extra="forbid"). No
    # bounds here by design — restored as-is.
    context_max_technical: Optional[int] = Field(default=None, ge=1)
    context_ui_max: Optional[int] = Field(default=None, ge=1)
    max_context_ui_value: Optional[int] = None
    max_context_ui_min: Optional[int] = None
    kv_cache_budget_max_technical: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    kv_cache_budget_ui_max: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    kv_cache_budget_ui_value: Optional[float] = None
    kv_cache_budget_ui_min: Optional[float] = None
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: Optional[str] = None
    kv_cache_dtype_ui_value: Optional[str] = None

    # --- Worker Governance --------------------------------------------
    worker_status: Optional[str] = None
    default_max_tokens: Optional[int] = Field(default=None, ge=1)
    default_temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    worker_context_limit: Optional[int] = Field(default=None, ge=1)
    worker_context_ui_value: Optional[int] = None

    # --- Runtime extras -----------------------------------------------
    cli_flags: Optional[str] = None
    quirks: Optional[str] = None

    # --- State (validated for completeness; mutation goes via update_status) -
    runtime_status: Optional[str] = None
    runtime_status_since: Optional[str] = None

    # --- Sedcard ------------------------------------------------------
    model_display_name: Optional[str] = None
    model_family: Optional[str] = None
    parameter_count: Optional[str] = None
    quantization: Optional[str] = None
    training_language: Optional[str] = None
    strengths: Optional[str] = None
    reasoning_depth: Optional[str] = None
    notes: Optional[str] = None
    work_quality: Optional[float] = Field(default=None, ge=0.0, le=10.0)
    response_time_avg: Optional[float] = Field(default=None, ge=0.0)

    # --- Warmup -------------------------------------------------------
    warmup_prompt: Optional[str] = None
    warmup_max_tokens: Optional[int] = Field(default=None, ge=1)
    warmup_timeout_sec: Optional[int] = Field(default=None, ge=1)

    # --- Provenance ---------------------------------------------------
    created_via: Optional[str] = None
    created_by: Optional[str] = None
    created_at: Optional[str] = None

    # ------------------------------------------------------------------
    # Field-level enum echos
    # ------------------------------------------------------------------

    @field_validator("worker_status")
    @classmethod
    def _check_worker_status(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if v not in WORKER_STATUS_VALUES:
            raise ValueError(
                f"worker_status must be one of {sorted(WORKER_STATUS_VALUES)}, got '{v}'"
            )
        return v

    @field_validator("created_via")
    @classmethod
    def _check_created_via(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if v not in CREATED_VIA_VALUES:
            raise ValueError(
                f"created_via must be one of {sorted(CREATED_VIA_VALUES)}, got '{v}'"
            )
        return v

    @field_validator("fc_parser")
    @classmethod
    def _check_fc_parser(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if v not in FC_PARSER_VALUES:
            raise ValueError(
                f"fc_parser must be one of {sorted(FC_PARSER_VALUES)}, got '{v}'"
            )
        return v

    @field_validator("runtime_status")
    @classmethod
    def _check_runtime_status(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        from Gepetto.EC.registry.store import VALID_STATUSES
        if v not in VALID_STATUSES:
            raise ValueError(
                f"runtime_status must be one of {sorted(VALID_STATUSES)}, got '{v}'"
            )
        return v

    # ------------------------------------------------------------------
    # JSON-string structural validators
    # ------------------------------------------------------------------

    @field_validator("capabilities", "cli_flags", "quirks")
    @classmethod
    def _check_json_object(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not _is_parseable_json_object(v):
            raise ValueError(
                "Field must be a parseable JSON object literal (e.g. '{}' or '{\"k\":\"v\"}')."
            )
        return v

    @field_validator("kv_cache_dtype_allowed")
    @classmethod
    def _check_json_array(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        if not _is_parseable_json_array(v):
            raise ValueError(
                "kv_cache_dtype_allowed must be a parseable JSON array literal (e.g. '[]')."
            )
        return v

    # ------------------------------------------------------------------
    # Cross-field invariants
    # ------------------------------------------------------------------

    @model_validator(mode="after")
    def _check_max_technical_invariants(self) -> "InstanceWriteModel":
        """Enforce: ui_max <= max_technical, and worker_context_limit <= context_ui_max.

        Only checks pairs where both sides are present in the write payload.
        For partial UPDATEs, callers are responsible for ensuring DB-side
        invariants — RegistryTooling.update_instance() composes the current
        DB row with the patch to run a complete check.
        """
        if (
            self.context_ui_max is not None
            and self.context_max_technical is not None
            and self.context_ui_max > self.context_max_technical
        ):
            raise ValueError(
                f"context_ui_max ({self.context_ui_max}) must not exceed "
                f"context_max_technical ({self.context_max_technical})."
            )
        if (
            self.kv_cache_budget_ui_max is not None
            and self.kv_cache_budget_max_technical is not None
            and self.kv_cache_budget_ui_max > self.kv_cache_budget_max_technical
        ):
            raise ValueError(
                f"kv_cache_budget_ui_max ({self.kv_cache_budget_ui_max}) must not exceed "
                f"kv_cache_budget_max_technical ({self.kv_cache_budget_max_technical})."
            )
        if (
            self.worker_context_limit is not None
            and self.context_ui_max is not None
            and self.worker_context_limit > self.context_ui_max
        ):
            raise ValueError(
                f"worker_context_limit ({self.worker_context_limit}) must not exceed "
                f"context_ui_max ({self.context_ui_max})."
            )
        return self


# ======================================================================
# RegistryTooling — validated write-side facade
# ======================================================================

class ClientFKError(ValueError):
    """Raised when client_id does not resolve in MKStore."""


class RegistryTooling:
    """Validated write-side facade over RegistryStore.

    Pattern: caller hands in a Store + (optional) MKStore. Tooling does
    NOT own connection lifecycle — caller opens/closes both stores.

    All writes go through Pydantic validation first. Cross-DB FK is
    checked by hitting MKStore.get_client(client_id) — if no MKStore
    was supplied, FK validation is skipped (legitimate for bootstrap
    or test fixtures).
    """

    def __init__(
        self,
        store: RegistryStore,
        mk_store: Any = None,
        *,
        snapshot_hook: Optional[Callable[[str], None]] = None,
    ) -> None:
        """Bind a RegistryStore (and optionally an MKStore) for writes.

        Args:
            store: The registry store to write to.
            mk_store: Optional MKStore-like object exposing get_client(id) → client | None.
                When None, cross-DB FK validation for client_id is skipped.
            snapshot_hook: Optional best-effort curation-snapshot callback
                (BL-054 B3), called post-success with the operation name after a
                durable-curated write. Injected by the composition site (the
                registry CLI); the facade never resolves snapshot specs itself.
        """
        self._store = store
        self._mk = mk_store
        self._snapshot_hook = snapshot_hook

    def _fire_snapshot_hook(self, operation: str) -> None:
        """Best-effort post-success curation snapshot (BL-054 B3). Never raises:
        a snapshot failure must not fail the curation write that triggered it.
        """
        if self._snapshot_hook is None:
            return
        try:
            self._snapshot_hook(operation)
        except Exception as e:  # noqa: BLE001 - best-effort by contract
            logger.warning(
                "RegistryTooling: snapshot hook failed for '%s': %s", operation, e
            )

    # ------------------------------------------------------------------
    # Cross-DB FK
    # ------------------------------------------------------------------

    def _validate_client_fk(self, client_id: Optional[str]) -> None:
        """Verify client_id exists in MKStore if MKStore was supplied.

        Raises ClientFKError if MKStore is present and client_id is
        non-null but not found. Silently passes when MKStore is None
        (bootstrap / test path).
        """
        if client_id is None:
            return
        if self._mk is None:
            return
        client = self._mk.get_client(client_id)
        if client is None:
            raise ClientFKError(
                f"client_id='{client_id}' not found in MK governance store."
            )

    # ------------------------------------------------------------------
    # CRUD — validated wrappers
    # ------------------------------------------------------------------

    def add_instance(self, inst: RuntimeInstance) -> None:
        """Validate + insert a runtime instance.

        Validation chain:
          1. Pydantic on the dataclass payload (full row, all invariants)
          2. Cross-DB FK on client_id (if MKStore present)
          3. Store.add_instance (which performs DB integrity checks)
        """
        payload = _instance_to_dict(inst)
        InstanceWriteModel.model_validate(payload)
        self._validate_client_fk(inst.client_id)
        self._store.add_instance(inst)
        logger.info("RegistryTooling: added instance '%s'", inst.runtime_profile_id)
        self._fire_snapshot_hook("add_instance")

    def update_instance(self, runtime_profile_id: str, /, **fields: Any) -> bool:
        """Validate + update fields on an existing instance.

        runtime_status is rejected here — use RegistryStore.update_status
        for status changes (which enforces transition rules + endpoint
        invariant). InstanceWriteModel allows runtime_status
        for full-row validation in add/import paths, but the tooling
        update path explicitly bars it.

        Cross-field invariants are checked against the *merged* state
        (current DB row + patch). This catches cases like setting only
        worker_context_limit without supplying context_ui_max in the same
        call — the patch alone would pass, but the merged row might not.

        Returns True if the instance existed and was updated.
        """
        if "runtime_status" in fields:
            raise ValueError(
                "runtime_status cannot be changed via update_instance; "
                "use RegistryStore.update_status() which enforces transitions "
                "and the endpoint invariant."
            )
        if not fields:
            return self._store.get_instance(runtime_profile_id) is not None

        # Compose the merged state for full-invariant validation
        current = self._store.get_instance(runtime_profile_id)
        if current is None:
            return False
        merged = {**_instance_to_dict(current), **fields}
        InstanceWriteModel.model_validate(merged)

        # FK validation when client_id is being changed
        if "client_id" in fields:
            self._validate_client_fk(fields["client_id"])

        ok = self._store.update_instance(runtime_profile_id, **fields)
        logger.info(
            "RegistryTooling: updated instance '%s' (fields: %s)",
            runtime_profile_id, sorted(fields),
        )
        if ok:
            self._fire_snapshot_hook("update_instance")
        return ok

    def delete_instance(self, runtime_profile_id: str) -> bool:
        """Pre-backup + delete a runtime instance.

        Auto-export of the full instance set is written before the
        delete — this is one of the two destructive operations in
        the system (the other is import).

        Returns True if the instance existed and was deleted.
        """
        # Skip backup if the row doesn't exist — saves a snapshot for nothing
        if self._store.get_instance(runtime_profile_id) is None:
            return False

        _auto_export(self._store, f"pre_delete_{runtime_profile_id}")
        ok = self._store.delete_instance(runtime_profile_id)
        logger.info(
            "RegistryTooling: deleted instance '%s' (existed=%s)",
            runtime_profile_id, ok,
        )
        if ok:
            self._fire_snapshot_hook("delete_instance")
        return ok

    # ------------------------------------------------------------------
    # Bulk import — destructive, pre-backed up
    # ------------------------------------------------------------------

    def import_instances(
        self,
        instances: list[RuntimeInstance],
        *,
        clear_first: bool = True,
    ) -> dict[str, int]:
        """Import a batch of runtime_instances.

        When clear_first=True, runtime_instances is emptied before insert.
        A pre_import auto-backup is always written.

        All payloads are validated as a batch before any DB write begins —
        a single bad row aborts the whole import (no partial state).

        Returns:
            {"instances": N, "cleared": int} — count inserted, count
            of rows removed before insert (0 if clear_first=False).
        """
        # Validate all payloads up-front
        for inst in instances:
            InstanceWriteModel.model_validate(_instance_to_dict(inst))
            self._validate_client_fk(inst.client_id)

        # Pre-backup before any destructive action
        _auto_export(self._store, "pre_import")

        cleared = 0
        if clear_first:
            cur = self._store.connection.execute(
                "DELETE FROM runtime_instances"
            )
            self._store.connection.commit()
            cleared = cur.rowcount or 0

        for inst in instances:
            self._store.add_instance(inst)

        logger.info(
            "RegistryTooling: imported %d instances (cleared=%d)",
            len(instances), cleared,
        )
        self._fire_snapshot_hook("import_instances")
        return {"instances": len(instances), "cleared": cleared}

    # ------------------------------------------------------------------
    # Read-side passthroughs (for CLI convenience)
    # ------------------------------------------------------------------

    def list_instances(self) -> list[RuntimeInstance]:
        return self._store.list_instances()

    def get_instance(self, runtime_profile_id: str) -> Optional[RuntimeInstance]:
        return self._store.get_instance(runtime_profile_id)

    def export_snapshot(self) -> dict[str, Any]:
        """Render the full registry as a JSON-serializable snapshot.

        Used by `cli export`. Format mirrors auto-backup but without the
        operation tag.
        """
        instances = self._store.list_instances()
        return {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "count": len(instances),
            "instances": [_instance_to_dict(i) for i in instances],
        }
