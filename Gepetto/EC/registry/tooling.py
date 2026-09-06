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
# DependsOn: ["pip:pydantic"]
# ---
"""
S0 Registry Tooling — validated write-side library for runtime_instances.

Three responsibilities:
  1. Pydantic validators that enforce the invariants:
       - value <= max_technical (context, kv_cache_budget)
       - worker_context_limit <= context_ui_max
       - cli_flags / quirks / kv_cache_dtype_allowed parseable as JSON
       - enum echo for worker_status, created_via, tool_parser,
         reasoning_parser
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
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from Gepetto.EC.registry.launch_schema import (
    CANONICAL_QUANTIZATIONS,
    CliFlagsShapeError,
    LaunchVocabularyError,
    validate_cli_flags,
    validate_parser_token,
)
from Gepetto.EC.registry.models import RuntimeInstance
from Gepetto.EC.registry.store import RegistryStore

logger = logging.getLogger(__name__)


# ======================================================================
# Constants — fixed enums
# ======================================================================

WORKER_STATUS_VALUES = {"recommended", "supported", "experimental", "paused"}
CREATED_VIA_VALUES = {"assessment", "admin_bootstrap", "admin_hotfix", "migration"}

# Parser tokens are NOT redefined here. The single allowlist for both
# tool_parser and reasoning_parser lives in launch_schema.PARSER_TOKENS;
# this module validates against it. The former FC_PARSER_VALUES set and
# the fc_parser column it guarded were dropped in migration 010.

CLIENT_TYPE_INTERNAL = "internal"
CLIENT_TYPE_EXTERNAL = "external"


# ======================================================================
# Auto-backup — reduced to pre-destructive operations
# ======================================================================

# Snapshots live beside the database they were taken from, so a store on a
# non-default `db_path` backs itself up rather than the default one. Derived
# per call, never at import: a module-level constant resolves against the
# *code* location and is wrong for every caller that passes its own path.
_BACKUP_DIR_NAME = "backups"

# How many snapshots survive a rotation. Nothing removed them before, so a
# directory only ever grew — 365 files in 17 days from tests alone. Twenty
# keeps every snapshot of a working session and still bounds the directory.
BACKUP_KEEP_LAST = 20

# `registry_<YYYYmmdd>_<HHMMSS>_<operation>.json`. The operation itself
# contains underscores (`pre_delete_<id>`), so the timestamp is matched
# positionally rather than by splitting. Only names of this shape rotate;
# anything else in the directory is somebody else's file and is left alone.
_BACKUP_NAME_RE = re.compile(r"^registry_(\d{8}_\d{6})_.+\.json$")


def _backup_dir(store: RegistryStore) -> Path:
    """Backup directory of the store actually in use."""
    return store.db_path.parent / _BACKUP_DIR_NAME


def _rotate_backups(
    directory: Path, *, keep: int = BACKUP_KEEP_LAST, protect: Optional[Path] = None
) -> list[Path]:
    """Delete all but the newest `keep` snapshots in `directory`.

    Newest is by the timestamp in the filename, with mtime breaking ties —
    two operations inside the same second carry the same stamp.

    `protect` is the snapshot just written: it is never a rotation candidate,
    so a keep value smaller than the directory's churn can still not remove
    the file the caller is about to rely on.

    A `keep` below 1 disables rotation rather than emptying the directory:
    the only caller derives it from a constant, and a zero there must not be
    the difference between housekeeping and data loss.

    Returns the paths removed. Raises nothing the caller must handle — the
    caller decides how a rotation failure is reported.
    """
    if keep < 1:
        return []
    protected = protect.resolve() if protect is not None else None
    candidates = []
    for path in directory.iterdir():
        match = _BACKUP_NAME_RE.match(path.name)
        if match is None or not path.is_file():
            continue
        if protected is not None and path.resolve() == protected:
            continue
        candidates.append((match.group(1), path.stat().st_mtime, path))

    # Newest first; everything past the keep window goes. The protected
    # snapshot is outside this list but occupies one of the kept slots.
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    surplus = candidates[max(keep - (1 if protected is not None else 0), 0):]
    removed = []
    for _, _, path in surplus:
        path.unlink()
        removed.append(path)
    return removed


def _auto_export(
    store: RegistryStore, operation: str, *, keep_last: int = BACKUP_KEEP_LAST
) -> Optional[Path]:
    """Write a pre-destructive JSON snapshot of all runtime_instances.

    Triggered only by destructive operations (pre_import, pre_delete).
    INSERT and UPDATE rely on Phase-0 backup + provenance columns +
    last_updated for recoverability.

    The snapshot is written into the backup directory of `store`, then older
    snapshots there are rotated down to `keep_last`. Rotation runs after the
    write and cannot touch the file just written, so a caller that gates a
    destructive operation on this return value (`cli.cmd_import_baseline`)
    sees a path that exists. A rotation failure is logged and swallowed for
    the same reason: housekeeping must not turn a successful backup into a
    refused restore.

    Returns the snapshot path on success, None on failure (logged but
    not raised — backup failure should not block the operation).
    """
    try:
        backup_dir = _backup_dir(store)
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_path = backup_dir / f"registry_{ts}_{operation}.json"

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
    except Exception as e:
        logger.warning("Auto-backup failed for '%s': %s", operation, e)
        return None

    try:
        removed = _rotate_backups(backup_dir, keep=keep_last, protect=backup_path)
        if removed:
            logger.info(
                "Auto-backup rotation: removed %d snapshot(s), kept %d",
                len(removed), keep_last,
            )
    except Exception as e:
        logger.warning("Auto-backup rotation failed in '%s': %s", backup_dir, e)
    return backup_path


def _instance_to_dict(inst: RuntimeInstance) -> dict[str, Any]:
    """Render a RuntimeInstance to a JSON-serializable dict.

    Preserves all 61 columns. Used by auto-backup and CLI export.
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
        # Canonical launch schema (BL-050 AP-2, migration 010)
        "model_revision": inst.model_revision,
        "dtype": inst.dtype,
        "tool_parser": inst.tool_parser,
        "reasoning_parser": inst.reasoning_parser,
        "chat_template": inst.chat_template,
        "served_model_name": inst.served_model_name,
        # KV-cache + Profile-Start (bounds + default + UI-values)
        "context_max_technical": inst.context_max_technical,
        "context_ui_max": inst.context_ui_max,
        "max_context_ui_value": inst.max_context_ui_value,
        "max_context_ui_min": inst.max_context_ui_min,
        "kv_cache_budget_max_technical": inst.kv_cache_budget_max_technical,
        "kv_cache_budget_ui_max": inst.kv_cache_budget_ui_max,
        "kv_cache_budget_default": inst.kv_cache_budget_default,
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

    # --- Canonical launch schema (BL-050 AP-2, migration 010) ---------
    # None means UNRECORDED. The parser tokens are checked against the
    # single allowlist in launch_schema; 'none' there is the explicit
    # "evidenced to use no parser" value, which None does not express.
    model_revision: Optional[str] = None
    dtype: Optional[str] = None
    tool_parser: Optional[str] = None
    reasoning_parser: Optional[str] = None
    chat_template: Optional[str] = None
    served_model_name: Optional[str] = None

    # --- KV-cache + Profile-Start -------------------------------------
    # *_ui_max bounds are tooling-authored. The *_ui_value / *_ui_min are
    # retained legacy columns whose S2/operator writer is retired; tooling never
    # authors them but MUST accept them so a full backup round-trips
    # (extra="forbid"). No bounds here by design — restored as-is.
    context_max_technical: Optional[int] = Field(default=None, ge=1)
    context_ui_max: Optional[int] = Field(default=None, ge=1)
    max_context_ui_value: Optional[int] = None
    max_context_ui_min: Optional[int] = None
    kv_cache_budget_max_technical: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    kv_cache_budget_ui_max: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    # The operator default is bounded like the ceilings it sits under; the
    # ordering relation against them is not asserted here because a partial
    # UPDATE may supply the default without the ceilings.
    kv_cache_budget_default: Optional[float] = Field(default=None, gt=0.0, le=1.0)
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

    @field_validator("tool_parser", "reasoning_parser")
    @classmethod
    def _check_parser_token(cls, v: Optional[str], info) -> Optional[str]:
        """Both parser columns share one allowlist (launch_schema).

        None stays UNRECORDED; 'none' is the explicit-absence token. The
        vocabulary error is re-raised as a plain ValueError so Pydantic
        reports it as a field error like every other rule here.
        """
        try:
            return validate_parser_token(info.field_name, v)
        except LaunchVocabularyError as error:
            raise ValueError(str(error)) from None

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

    @field_validator("quantization")
    @classmethod
    def _check_quantization(cls, v: Optional[str]) -> Optional[str]:
        """quantization is launch truth, not a free-text sedcard label.

        NULL stays UNRECORDED. Any other value must be a canonical token —
        the legacy spellings ('FP4', 'NVFP4', 'modelopt') are ambiguous
        against the canonical set and were the reason the column could not
        be trusted before BL-050 AP-2.
        """
        if v is None:
            return v
        if v not in CANONICAL_QUANTIZATIONS:
            raise ValueError(
                f"quantization must be one of {sorted(CANONICAL_QUANTIZATIONS)} "
                f"or NULL, got '{v}'"
            )
        return v

    @field_validator("cli_flags")
    @classmethod
    def _check_cli_flags_shape(cls, v: Optional[str]) -> Optional[str]:
        """cli_flags carries the two-namespace contract (launch_schema).

        The generic JSON-object check above only proves it parses; without
        this, a flat key from an older writer would still be accepted and
        the runtime/container split would stop meaning anything.
        """
        try:
            return validate_cli_flags(v)
        except CliFlagsShapeError as error:
            raise ValueError(str(error)) from None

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

        mk_store exposes get_client(id) → client | None; when None, cross-DB FK
        validation for client_id is skipped. snapshot_hook is an optional
        best-effort curation-snapshot callback called post-success
        with the operation name after a durable-curated write, injected by the
        composition site (the registry CLI); the facade never resolves snapshot
        specs itself.
        """
        self._store = store
        self._mk = mk_store
        self._snapshot_hook = snapshot_hook

    def _fire_snapshot_hook(self, operation: str) -> None:
        """Best-effort post-success curation snapshot. Never raises:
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
