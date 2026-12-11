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
  3. Reduced auto-backup: pre-import, pre-delete and pre-bounds (a
     runtime-bounds update) only. INSERT and ordinary UPDATEs are not
     destructive — provenance columns and, where wired, the post-commit .db snapshot
     hook cover those cases.

Cross-DB FK validation for client_id is performed against MKStore. The
caller passes an MKStore instance; tooling does not own the connection
lifecycle. If no MKStore is supplied, FK validation is skipped — the
caller takes responsibility (e.g., bootstrap scripts, tests).
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from os_organism.EC.profiles.contracts import (
    ClientSyncStatus,
    ProfileChange,
    ProfileSyncResult,
    ProfileSyncStatus,
    ProfileWriteOp,
    ReconcileHook,
)
from os_organism.EC.registry.launch_schema import (
    CANONICAL_QUANTIZATIONS,
    CONTAINER_NAME_COLLISION,
    GENERATOR_RELEVANT_PROFILE_FIELDS,
    CliFlagsShapeError,
    LaunchVocabularyError,
    container_name_collisions,
    validate_cli_flags,
    validate_parser_token,
)
from os_organism.EC.registry.models import RuntimeInstance
from os_organism.EC.registry.store import _BOUNDS_FIELDS, RegistryStore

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
# The `.<n>` collision suffix (`_reserve_backup_path`) sits inside `.+`.
_BACKUP_NAME_RE = re.compile(r"^registry_(\d{8}_\d{6})_.+\.json$")


def _backup_dir(store: RegistryStore) -> Path:
    """Backup directory of the store actually in use."""
    return store.db_path.parent / _BACKUP_DIR_NAME


# Upper bound on `.<n>` suffixes tried for one second and operation; far
# beyond any real burst, it only keeps a broken directory from looping.
_BACKUP_NAME_ATTEMPTS = 1000


def _reserve_backup_path(directory: Path, ts: str, operation: str) -> Path:
    """Create a new, empty backup file exclusively and return its path.

    The name is `registry_<ts>_<operation>.json`; when that exists (a second
    backup of the same operation inside the same second), the next free
    `registry_<ts>_<operation>.<n>.json`, n = 2, 3, ... Both shapes match
    `_BACKUP_NAME_RE`, so rotation sees them. The create is exclusive
    (O_CREAT | O_EXCL), so neither an earlier backup nor a concurrent
    writer's file can be overwritten. Raises FileExistsError when every
    attempt is taken.
    """
    for n in range(1, _BACKUP_NAME_ATTEMPTS + 1):
        suffix = "" if n == 1 else f".{n}"
        candidate = directory / f"registry_{ts}_{operation}{suffix}.json"
        try:
            candidate.touch(exist_ok=False)
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError(
        f"no free backup name for registry_{ts}_{operation} "
        f"after {_BACKUP_NAME_ATTEMPTS} attempts"
    )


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

    Triggered only before destructive operations (pre_import, pre_delete_<id>,
    pre_bounds_<id>; `cli.restore_baseline_into` adds pre_restore_baseline).
    INSERT and ordinary UPDATEs rely on provenance columns + last_updated and
    (where wired) the post-commit .db snapshot hook for recoverability.

    The snapshot is written into the backup directory of `store` under a name
    that was free and is created exclusively (`_reserve_backup_path`): a
    second backup of the same operation inside the same second gets a `.<n>`
    suffix, so no backup ever overwrites an earlier one. Then older
    snapshots there are rotated down to `keep_last`. Rotation runs after the
    write and cannot touch the file just written, so a caller that gates a
    destructive operation on this return value sees a path that exists. A
    rotation failure is logged and swallowed for the same reason:
    housekeeping must not turn a successful backup into a refused restore.

    Returns the snapshot path on success, None on failure (logged, never
    raised; a reserved name whose write failed is removed again). Whether a None blocks the operation is the caller's decision:
    the clearing `import_instances` (pre_import) and
    `cli.restore_baseline_into` (pre_restore_baseline) refuse on it; the
    single-row delete and the bounds update proceed.
    """
    backup_path: Optional[Path] = None
    try:
        backup_dir = _backup_dir(store)
        backup_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

        instances = store.list_instances()
        snapshot = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "operation": operation,
            "count": len(instances),
            "instances": [_instance_to_dict(i) for i in instances],
        }
        backup_path = _reserve_backup_path(backup_dir, ts, operation)
        backup_path.write_text(
            json.dumps(snapshot, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Auto-backup: %s (%d instances)", backup_path.name, len(instances))
    except Exception as e:
        logger.warning("Auto-backup failed for '%s': %s", operation, e)
        if backup_path is not None:
            # The reserved name holds no snapshot; leaving it would look
            # like a recovery point that is not there.
            backup_path.unlink(missing_ok=True)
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

    Preserves all 54 columns. Used by auto-backup and CLI export.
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
        "worker_capable": inst.worker_capable,
        # Canonical launch schema (migration 010)
        "model_revision": inst.model_revision,
        "dtype": inst.dtype,
        "tool_parser": inst.tool_parser,
        "reasoning_parser": inst.reasoning_parser,
        "chat_template": inst.chat_template,
        "served_model_name": inst.served_model_name,
        # KV-cache + Profile-Start (bounds + default)
        "context_max_technical": inst.context_max_technical,
        "context_ui_max": inst.context_ui_max,
        "kv_cache_budget_max_technical": inst.kv_cache_budget_max_technical,
        "kv_cache_budget_ui_max": inst.kv_cache_budget_ui_max,
        "kv_cache_budget_default": inst.kv_cache_budget_default,
        "kv_cache_dtype": inst.kv_cache_dtype,
        "kv_cache_dtype_allowed": inst.kv_cache_dtype_allowed,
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
    worker_capable: Optional[bool] = None

    # --- Canonical launch schema (migration 010) ----------------------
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
    # *_ui_max bounds are tooling-authored. No bounds here by design —
    # restored as-is.
    context_max_technical: Optional[int] = Field(default=None, ge=1)
    context_ui_max: Optional[int] = Field(default=None, ge=1)
    kv_cache_budget_max_technical: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    kv_cache_budget_ui_max: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    # The operator default is bounded like the ceilings it sits under; the
    # ordering relation against them is not asserted here because a partial
    # UPDATE may supply the default without the ceilings.
    kv_cache_budget_default: Optional[float] = Field(default=None, gt=0.0, le=1.0)
    kv_cache_dtype: Optional[str] = None
    kv_cache_dtype_allowed: Optional[str] = None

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
        from os_organism.EC.registry.store import VALID_STATUSES
        if v not in VALID_STATUSES:
            raise ValueError(
                f"runtime_status must be one of {sorted(VALID_STATUSES)}, got '{v}'"
            )
        return v

    # ------------------------------------------------------------------
    # JSON-string structural validators
    # ------------------------------------------------------------------

    @field_validator("cli_flags", "quirks")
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
    """Raised when client_id does not resolve to an active MK client."""


class ContainerNameCollisionError(ValueError):
    """Raised before a write that would give two profiles one container_name.

    ``code`` is the classified cause (`CONTAINER_NAME_COLLISION`), the same
    code intake reports, so a caller can tell this refusal from any other.
    """

    code = CONTAINER_NAME_COLLISION

    def __init__(self, runtime_profile_id: str, container_name: str, others: tuple[str, ...]) -> None:
        self.others = others
        super().__init__(
            f"{CONTAINER_NAME_COLLISION}: container_name {container_name!r} of "
            f"'{runtime_profile_id}' is already used by {list(others)}"
        )


class DuplicateProfileIdError(ValueError):
    """Raised before a bulk import whose batch names one profile id twice.

    The primary key would refuse the second row anyway, but only mid-import;
    refusing up front means the backup, the clear and every insert are never
    reached. ``duplicates`` lists each repeated id once, sorted.
    """

    def __init__(self, duplicates: tuple[str, ...]) -> None:
        self.duplicates = duplicates
        super().__init__(
            "duplicate runtime_profile_id in the import batch: "
            f"{list(duplicates)}; nothing was changed"
        )


class ImportBackupError(RuntimeError):
    """Raised when a clearing import cannot write its pre_import backup.

    Fail-closed: a destructive import never runs without a snapshot to
    restore from, so the table is left as it was.
    """

    def __init__(self) -> None:
        super().__init__(
            "pre_import backup failed; the registry was not cleared and "
            "nothing was imported"
        )


@dataclass(frozen=True)
class WriteResult:
    """Outcome of one sanctioned RegistryTooling write: EC half + sync half.

    D10 keeps the two answers apart, so this type does too. `committed`
    says the Registry decided and persisted; `sync` says whether the
    device converged, or is `None` when no reconciliation was owed (no
    hook wired, or nothing generator-relevant changed). A failed sync
    never makes `committed` False — the row is written either way, and a
    caller that conflated them would roll back an EC decision because an
    Agent was offline.

    `__bool__` is `committed`, which is exactly what these writers
    returned before this type existed (`update`/`delete` returned "the
    instance existed and was written"). Keeping that meaning is the point:
    the alternative — a plain object — makes every legacy `if result:`
    silently always-true, which is a worse failure than a boolean that
    still means what it always meant. It deliberately does NOT fold `sync`
    in: `if result:` asks about the commit, and a caller that wants
    convergence has to say `result.sync`.

    `profile_ids` is what the write actually touched — empty when nothing
    was (a missing row), one id for the single-row writers, the whole
    batch for an import. `cleared` is import-only and stays 0 elsewhere.
    """

    committed: bool
    profile_ids: tuple[str, ...] = ()
    sync: Optional[ProfileSyncResult] = None
    cleared: int = 0

    def __bool__(self) -> bool:
        return self.committed


def _relevant_row_surface(inst: Any) -> frozenset[str]:
    """The generator-relevant fields an INSERT or DELETE writes: all of them.

    An insert brings a row's whole launch surface into existence and a
    delete takes all of it away; neither has a "before" and an "after" to
    diff, so neither can report a narrower honest answer. Filtered by
    `hasattr` rather than returned wholesale so a field that is in the
    generator set but not on the row model could not be announced as
    written — `TestWrittenFields` pins that the two sets agree today.
    """
    return frozenset(
        name for name in GENERATOR_RELEVANT_PROFILE_FIELDS if hasattr(inst, name)
    )


def _changed_relevant_fields(current: Any, patch: dict[str, Any]) -> frozenset[str]:
    """Generator-relevant patch keys whose value actually differs from the row.

    A diff, not the patch's key set, because the trigger's question is
    "would the generated artefacts differ?" and `profile_revision` is a
    digest over exactly these fields. Re-writing a column with the value it
    already holds — the NULL -> NULL no-op an idempotent ingest produces on
    every unevidenced fact — moves no revision, so reconciling on it would
    be pure noise on the path that runs most often.

    Comparison is `!=` on the values as stored, so a patch that supplies a
    dict where the column holds its JSON text counts as changed. That is
    the conservative direction: an unnecessary reconcile costs a no-op
    release, a missed one leaves a device stale.
    """
    return frozenset(
        name
        for name, value in patch.items()
        if name in GENERATOR_RELEVANT_PROFILE_FIELDS
        and value != getattr(current, name, None)
    )


def _clients(*values: Optional[str]) -> frozenset[str]:
    """Client ids as a set, dropping NULLs — a row without a client has no
    deployment target, so it belongs to neither side of a ProfileChange."""
    return frozenset(v for v in values if v)


class RegistryTooling:
    """Validated write-side facade over RegistryStore.

    Pattern: caller hands in a Store + (optional) MKStore. Tooling does
    NOT own connection lifecycle — caller opens/closes both stores.

    All writes go through Pydantic validation first. Cross-DB FK is
    checked against MKStore — if no MKStore was supplied, FK validation is
    skipped (legitimate for bootstrap or test fixtures; R20).

    Two post-commit hooks, with deliberately different failure contracts:

      snapshot_hook   best-effort, swallowed. A snapshot that fails must
                      not fail the curation write that triggered it.
      reconcile_hook  result-surfacing. Its answer is returned to the
                      caller in `WriteResult.sync`, and a raise becomes
                      REGISTRY_COMMITTED_PROFILE_SYNC_FAILED rather than
                      propagating — the EC write is already committed by
                      then and must not be made to look failed.
    """

    def __init__(
        self,
        store: RegistryStore,
        *,
        snapshot_hook: Optional[Callable[[str], None]] = None,
        reconcile_hook: Optional[ReconcileHook] = None,
        mk_store: Any = None,
    ) -> None:
        """Bind a RegistryStore (and optionally an MKStore) for writes.

        mk_store exposes get_client(id) -> client | None; when None,
        cross-DB FK validation for client_id is skipped. It is now
        keyword-only: with three optional collaborators, a bare second
        positional argument no longer says which one it is.

        Both hooks are injected by the composition site (the registry CLI
        for snapshots, the profile-reconcile seam for reconciliation); the
        facade never resolves a snapshot spec or builds a reconciler
        itself.
        """
        self._store = store
        self._mk = mk_store
        self._snapshot_hook = snapshot_hook
        self._reconcile_hook = reconcile_hook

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

    def _fire_reconcile_hook(
        self, change: ProfileChange
    ) -> Optional[ProfileSyncResult]:
        """Post-commit reconciliation trigger, fired at most once per write.

        Returns None — not a status — when nothing was owed: no hook wired,
        or the change left every desired release exactly as it was
        (`ProfileChange.owes_reconciliation`). None and a ProfileSyncResult
        say different things, and collapsing "nobody was asked" into
        UNCHANGED would claim a convergence that was never attempted.

        A raising hook is caught and reported, never propagated: the EC
        write committed before this call, so letting the exception out
        would hand the caller a failure for a write that succeeded. The
        combined answer AC11 asks for says both halves at once.
        """
        if self._reconcile_hook is None or not change.owes_reconciliation:
            return None
        try:
            return self._reconcile_hook(change)
        except Exception as e:  # noqa: BLE001 - surfaced as a result, by contract
            logger.error(
                "RegistryTooling: reconcile hook failed after a committed %s "
                "of %s: %s",
                change.op.value, list(change.profile_ids), e,
            )
            return ProfileSyncResult(
                status=ProfileSyncStatus.REGISTRY_COMMITTED_PROFILE_SYNC_FAILED,
                per_client={
                    client: ClientSyncStatus.FAILED for client in change.clients
                },
                message=(
                    f"Registry {change.op.value} of "
                    f"{', '.join(change.profile_ids) or '(no rows)'} is committed; "
                    f"profile sync raised {type(e).__name__}: {e}"
                ),
            )

    # ------------------------------------------------------------------
    # Cross-DB FK
    # ------------------------------------------------------------------

    def _validate_client_fk(self, client_id: Optional[str]) -> None:
        """Verify client_id is an ACTIVE client in MKStore, if one was supplied.

        Existence alone is not enough (R20 + D5): a profile is only
        reconcilable onto a client that is still live, and letting a row
        attach to a retired client_id creates a desired release with no
        target — which would surface later as an unreachable device rather
        than as the governance decision it actually is.

        Status is read defensively so a caller may still pass a minimal
        read-double exposing only `get_client`; a double with no `status`
        is treated as active, exactly the pre-BL-050 behaviour.

        Raises ClientFKError if MKStore is present and client_id is
        non-null but unknown or not active. Silently passes when MKStore is
        None (bootstrap / test path).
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
        status = getattr(client, "status", None)
        if status is not None and status != "active":
            raise ClientFKError(
                f"client_id='{client_id}' is '{status}' in MK governance store; "
                f"only active clients may own a runtime profile."
            )

    # ------------------------------------------------------------------
    # CRUD — validated wrappers
    # ------------------------------------------------------------------

    def _refuse_container_name_collision(
        self, runtime_profile_id: str, container_name: Optional[str],
    ) -> None:
        """F152-23: one container per name, refused before the write."""
        others = container_name_collisions(
            runtime_profile_id, container_name, self._store.list_instances(),
        )
        if others:
            raise ContainerNameCollisionError(runtime_profile_id, container_name, others)

    def add_instance(self, inst: RuntimeInstance) -> WriteResult:
        """Validate + insert a runtime instance.

        Validation chain:
          1. Pydantic on the dataclass payload (full row, all invariants)
          2. Cross-DB FK on client_id (if MKStore present)
          3. Store.add_instance (which performs DB integrity checks)

        Then, post-commit: the snapshot hook, and the reconcile hook with
        the new client as the only side owed a release (D5: ADD -> new).
        """
        payload = _instance_to_dict(inst)
        InstanceWriteModel.model_validate(payload)
        self._validate_client_fk(inst.client_id)
        self._refuse_container_name_collision(inst.runtime_profile_id, inst.container_name)
        self._store.add_instance(inst)
        logger.info("RegistryTooling: added instance '%s'", inst.runtime_profile_id)
        self._fire_snapshot_hook("add_instance")
        sync = self._fire_reconcile_hook(
            ProfileChange(
                op=ProfileWriteOp.ADD,
                profile_ids=(inst.runtime_profile_id,),
                old_clients=frozenset(),
                new_clients=_clients(inst.client_id),
                written_fields=_relevant_row_surface(inst),
            )
        )
        return WriteResult(
            committed=True,
            profile_ids=(inst.runtime_profile_id,),
            sync=sync,
        )

    def update_instance(
        self, runtime_profile_id: str, /, **fields: Any
    ) -> WriteResult:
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

        `committed` is True if the instance existed and was updated. The
        reconcile hook fires only for a patch that actually moves a
        generator-relevant value; a client_id change puts the old and the
        new client on the two sides of the change (D5: UPDATE -> old u new).
        """
        if "runtime_status" in fields:
            raise ValueError(
                "runtime_status cannot be changed via update_instance; "
                "use RegistryStore.update_status() which enforces transitions "
                "and the endpoint invariant."
            )
        if not fields:
            exists = self._store.get_instance(runtime_profile_id) is not None
            return WriteResult(
                committed=exists,
                profile_ids=(runtime_profile_id,) if exists else (),
            )

        # Compose the merged state for full-invariant validation
        current = self._store.get_instance(runtime_profile_id)
        if current is None:
            return WriteResult(committed=False)
        merged = {**_instance_to_dict(current), **fields}
        InstanceWriteModel.model_validate(merged)

        # FK validation when client_id is being changed
        if "client_id" in fields:
            self._validate_client_fk(fields["client_id"])
        if "container_name" in fields:
            self._refuse_container_name_collision(runtime_profile_id, fields["container_name"])

        ok = self._store.update_instance(runtime_profile_id, **fields)
        logger.info(
            "RegistryTooling: updated instance '%s' (fields: %s)",
            runtime_profile_id, sorted(fields),
        )
        if not ok:
            return WriteResult(committed=False)

        self._fire_snapshot_hook("update_instance")
        sync = self._fire_reconcile_hook(
            ProfileChange(
                op=ProfileWriteOp.UPDATE,
                profile_ids=(runtime_profile_id,),
                old_clients=_clients(current.client_id),
                new_clients=_clients(fields.get("client_id", current.client_id)),
                written_fields=_changed_relevant_fields(current, fields),
            )
        )
        return WriteResult(
            committed=True, profile_ids=(runtime_profile_id,), sync=sync
        )

    def update_runtime_bounds(
        self, runtime_profile_id: str, /, **bounds: Any
    ) -> WriteResult:
        """Validated facade over the Assessment-Center-owned bounds writer.

        `RegistryStore.update_runtime_bounds` stays the raw, self-validating
        writer; what it lacked was everything the other curated writes get —
        merged-row invariant validation, a pre-backup, and the two
        post-commit hooks. All five of its columns are generator-relevant,
        so before this facade existed a bounds change could move a
        profile's revision with nothing downstream ever hearing about it.

        The allowed field set is `store._BOUNDS_FIELDS`, imported rather
        than restated: a second copy here would be a second answer to
        "which columns are bounds", and the guard test's premise is that
        there is one. Checked before the backup so a refused call does not
        leave a snapshot behind.

        Reports `ProfileWriteOp.UPDATE`: a bounds write is a field update on
        an existing row, and no reconciler behaviour turns on which of the
        two writers produced it.
        """
        bad = set(bounds) - _BOUNDS_FIELDS
        if bad:
            raise ValueError(
                f"update_runtime_bounds: forbidden fields {bad}. "
                f"Allowed: {sorted(_BOUNDS_FIELDS)}"
            )
        if not bounds:
            exists = self._store.get_instance(runtime_profile_id) is not None
            return WriteResult(
                committed=exists,
                profile_ids=(runtime_profile_id,) if exists else (),
            )

        current = self._store.get_instance(runtime_profile_id)
        if current is None:
            return WriteResult(committed=False)
        InstanceWriteModel.model_validate({**_instance_to_dict(current), **bounds})

        _auto_export(self._store, f"pre_bounds_{runtime_profile_id}")
        ok = self._store.update_runtime_bounds(runtime_profile_id, **bounds)
        logger.info(
            "RegistryTooling: updated bounds on '%s' (fields: %s)",
            runtime_profile_id, sorted(bounds),
        )
        if not ok:
            return WriteResult(committed=False)

        self._fire_snapshot_hook("update_runtime_bounds")
        sync = self._fire_reconcile_hook(
            ProfileChange(
                op=ProfileWriteOp.UPDATE,
                profile_ids=(runtime_profile_id,),
                old_clients=_clients(current.client_id),
                new_clients=_clients(current.client_id),
                written_fields=_changed_relevant_fields(current, bounds),
            )
        )
        return WriteResult(
            committed=True, profile_ids=(runtime_profile_id,), sync=sync
        )

    def delete_instance(self, runtime_profile_id: str) -> WriteResult:
        """Pre-backup + delete a runtime instance.

        Auto-export of the full instance set is written before the
        delete — this is one of the two destructive operations in
        the system (the other is import).

        `committed` is True if the instance existed and was deleted. The
        row is read first for its client_id: after the delete there is
        nothing left to ask, and the client that just lost a profile is
        exactly the one owed a release without it (D5: DELETE -> old).
        """
        # Skip backup if the row doesn't exist — saves a snapshot for nothing
        current = self._store.get_instance(runtime_profile_id)
        if current is None:
            return WriteResult(committed=False)

        _auto_export(self._store, f"pre_delete_{runtime_profile_id}")
        ok = self._store.delete_instance(runtime_profile_id)
        logger.info(
            "RegistryTooling: deleted instance '%s' (existed=%s)",
            runtime_profile_id, ok,
        )
        if not ok:
            return WriteResult(committed=False)

        self._fire_snapshot_hook("delete_instance")
        sync = self._fire_reconcile_hook(
            ProfileChange(
                op=ProfileWriteOp.DELETE,
                profile_ids=(runtime_profile_id,),
                old_clients=_clients(current.client_id),
                new_clients=frozenset(),
                written_fields=_relevant_row_surface(current),
            )
        )
        return WriteResult(
            committed=True, profile_ids=(runtime_profile_id,), sync=sync
        )

    # ------------------------------------------------------------------
    # Bulk import — destructive, pre-backed up
    # ------------------------------------------------------------------

    def import_instances(
        self,
        instances: list[RuntimeInstance],
        *,
        clear_first: bool = True,
    ) -> WriteResult:
        """Import a batch of runtime_instances.

        When clear_first=True, runtime_instances is emptied before insert.

        All or nothing, in three steps:
          1. The batch is checked before anything is written: a repeated
             runtime_profile_id (DuplicateProfileIdError), every payload
             (InstanceWriteModel), the client FK and container_name
             collisions. A refusal here writes neither a backup nor a row.
          2. A pre_import auto-backup is written. For a clearing import it is
             fail-closed: no backup, no clear (ImportBackupError). A
             non-clearing import deletes nothing and keeps it best-effort.
          3. The clear and every insert run in ONE transaction. Any failure
             rolls all of it back and re-raises, so the table is exactly as
             it was and neither the snapshot nor the reconcile hook fires.

        Exactly one reconcile hook call for the whole batch, not one
        per row: the reconciler's unit of work is a client's complete
        desired release, so N calls would rebuild the same release N times
        and publish N-1 intermediate ones that were never a desired state.

        Returns a WriteResult whose `profile_ids` are the imported rows and
        whose `cleared` is the number removed before insert (0 if
        clear_first=False).
        """
        # F168-18: the primary key would refuse a repeated id only mid-import.
        seen: set[str] = set()
        duplicates: set[str] = set()
        for inst in instances:
            if inst.runtime_profile_id in seen:
                duplicates.add(inst.runtime_profile_id)
            seen.add(inst.runtime_profile_id)
        if duplicates:
            raise DuplicateProfileIdError(tuple(sorted(duplicates)))

        # Validate all payloads up-front
        for inst in instances:
            InstanceWriteModel.model_validate(_instance_to_dict(inst))
            self._validate_client_fk(inst.client_id)

        # F152-23 for the bulk paths (`import`, `import-baseline`): the batch
        # is checked against itself, and against the rows that stay when the
        # table is not cleared first -- before the backup, the clear or any
        # insert, so a colliding snapshot changes nothing.
        survivors = [] if clear_first else [
            row for row in self._store.list_instances()
            if row.runtime_profile_id not in {i.runtime_profile_id for i in instances}
        ]
        for inst in instances:
            others = container_name_collisions(
                inst.runtime_profile_id, inst.container_name, [*instances, *survivors],
            )
            if others:
                raise ContainerNameCollisionError(inst.runtime_profile_id, inst.container_name, others)

        # Read the outgoing clients before the clear removes the evidence:
        # a row dropped by the import owes its client a release without it,
        # exactly as a delete does.
        old_clients: frozenset[str] = frozenset()
        if clear_first:
            old_clients = _clients(
                *(row.client_id for row in self._store.list_instances())
            )

        # Pre-backup before any destructive action. A clearing import is
        # fail-closed on it; restore_baseline_into keeps its own gate on top.
        if _auto_export(self._store, "pre_import") is None and clear_first:
            raise ImportBackupError()

        # Clear + inserts are one transaction: the connection's implicit
        # BEGIN opens at the first DML, and add_instance(commit=False) leaves
        # each row in it, so nothing is visible until the single commit.
        conn = self._store.connection
        cleared = 0
        try:
            if clear_first:
                cur = conn.execute("DELETE FROM runtime_instances")
                cleared = cur.rowcount or 0
            for inst in instances:
                self._store.add_instance(inst, commit=False)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise

        logger.info(
            "RegistryTooling: imported %d instances (cleared=%d)",
            len(instances), cleared,
        )
        self._fire_snapshot_hook("import_instances")

        profile_ids = tuple(inst.runtime_profile_id for inst in instances)
        # An import that inserted nothing and cleared nothing changed no
        # row's launch surface, so it announces nothing. Anything else
        # rewrote whole rows, which is the same "no before to diff against"
        # case as an insert.
        touched = bool(instances) or cleared > 0
        sync = self._fire_reconcile_hook(
            ProfileChange(
                op=ProfileWriteOp.IMPORT,
                profile_ids=profile_ids,
                old_clients=old_clients,
                new_clients=_clients(*(inst.client_id for inst in instances)),
                written_fields=(
                    frozenset(GENERATOR_RELEVANT_PROFILE_FIELDS)
                    if touched
                    else frozenset()
                ),
            )
        )
        return WriteResult(
            committed=True, profile_ids=profile_ids, sync=sync, cleared=cleared
        )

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
