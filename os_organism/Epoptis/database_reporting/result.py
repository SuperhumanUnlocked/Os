"""The Database Guard's result document (BL-194 AP B1-4).

``collect(environment_id, machine_config)`` takes the own instance's inventory
and observes every declared store (``conformity.check_store``), and returns one
document; ``write(document, directory)`` writes it atomically as
``RESULT_FILE_NAME``. The Observer reads it with closed types.

The document (``RESULT_SCHEMA``, ``RESULT_SCHEMA_VERSION``):

* ``guard`` "database"; ``status`` ``EVALUATED`` | ``REFUSED`` | ``FAILED``.
  A refused binding (``InventoryRefused``) or a failure is a valid typed
  document with ``refusal`` / ``failure`` set and no stores, never only an
  exit code;
* ``binding``: environment, kind, source identity, state root, active store
  root, release and generation where they exist (``None`` when refused or
  failed before a binding);
* ``started_at`` / ``finished_at`` (ISO 8601 UTC, ``datetime.isoformat``);
* ``stores``: per declared store its typed observation -- identity, presence,
  schema, reference, backup, health, conformity, error -- with its own
  ``observed_at``; ``stores_truncated`` (always 0: the registry bounds them).
  Every list inside is bounded by its producer and carries its own
  truncation count.

A store's ``error`` is set exactly when the store could not be read (an
inventory classification of ``unknown``, or an acquisition that failed or did
not run while the store was present): the facts are missing, not negative.
A store that is declared but absent (``expected_missing``) is a fact, with
no error. ``conformity`` is ``DRIFT`` when the schema is nonconforming or the
binding reference subset drifts, ``UNKNOWN`` when either could not be
established, else ``CONFORMS``; backup evidence never decides it.

One size limit, ``MAX_RESULT_BYTES``: ``write`` refuses a larger document
(``ResultTooLarge``) and the Observer checks the size before it parses.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from . import conformity as _conformity
from . import inventory as _inventory

RESULT_SCHEMA = "gepetto.database-guard.result"
RESULT_SCHEMA_VERSION = 1
GUARD = "database"
RESULT_FILE_NAME = "database-result.json"
#: The one size limit (writer and Observer reader). The largest legitimate
#: document is four stores, each with at most 64 schema differences and 3 × 64
#: reference keys at roughly 150 bytes: about 160 KiB; measured on the real
#: Lane 1 stores it is a few KiB.
MAX_RESULT_BYTES = 256 * 1024

EVALUATED, REFUSED, FAILED = "EVALUATED", "REFUSED", "FAILED"


class ResultTooLarge(ValueError):
    """The document exceeds ``MAX_RESULT_BYTES``; nothing was written."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def collect(environment_id: str, machine_config: str | Path, *,
            clock: Callable[[], datetime] = utc_now) -> dict[str, Any]:
    """The result document of the own instance bound as ``environment_id``."""
    started = clock()
    try:
        inventory = _inventory.take_inventory(environment_id, machine_config=machine_config)
    except _inventory.InventoryRefused as refused:
        return _document(REFUSED, environment_id, None, started, clock(), [],
                         refusal={"code": refused.code.value, "detail": refused.detail})
    except Exception as error:   # InventoryFailure and anything unforeseen: a typed failure, never facts
        return _document(FAILED, environment_id, None, started, clock(), [],
                         failure={"code": type(error).__name__, "detail": str(error)[:2000]})
    observations = []
    try:
        for subject in inventory.subjects:
            if subject.role is None or subject.classification is _inventory.Classification.UNDECLARED:
                continue
            observed = _conformity.check_store(inventory, subject.role)
            observations.append((subject, observed, clock()))
        stores = [_store(subject, observed, at) for subject, observed, at in _recheck(inventory, observations)]
    except Exception as error:
        return _document(FAILED, environment_id, _binding(inventory.binding), started, clock(), [],
                         failure={"code": type(error).__name__, "detail": str(error)[:2000]})
    return _document(EVALUATED, environment_id, _binding(inventory.binding), started, clock(), stores)


def _recheck(inventory: _inventory.Inventory, observations: list[tuple[Any, Any, datetime]]) -> list[tuple[Any, Any, datetime]]:
    """The binding once more, after the last store and before the document is
    handed to ``write`` (``verify_binding``: no database opened, no row read).
    A store whose read contributed facts (``fetched_rows`` set) and whose
    binding no longer holds is published as an after-close refusal
    (``conformity.binding_changed``); the others are unchanged."""
    try:
        _inventory.verify_binding(inventory)
    except (_inventory.InventoryRefused, _inventory.InventoryFailure) as error:
        roles = getattr(error, "roles", None)
        return [(subject, _conformity.binding_changed(inventory, observed, "before publication", error)
                 if observed.fetched_rows is not None and (roles is None or subject.role in roles) else observed, at)
                for subject, observed, at in observations]
    return observations


def encode(document: dict[str, Any]) -> bytes:
    """Canonical UTF-8 JSON (sorted keys, no whitespace), size-checked."""
    data = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_RESULT_BYTES:
        raise ResultTooLarge(f"the result is {len(data)} bytes > {MAX_RESULT_BYTES}")
    return data


def write(document: dict[str, Any], directory: str | Path) -> Path:
    """Write ``document`` as ``<directory>/RESULT_FILE_NAME``, atomically."""
    data = encode(document)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / RESULT_FILE_NAME
    handle, temporary = tempfile.mkstemp(prefix=f".{RESULT_FILE_NAME}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return target


def failure_document(environment_id: str, code: str, detail: str,
                     *, clock: Callable[[], datetime] = utc_now) -> dict[str, Any]:
    """A FAILED document for a failure outside ``collect`` (for example a refused write)."""
    now = clock()
    return _document(FAILED, environment_id, None, now, now, [], failure={"code": code, "detail": detail[:2000]})


# --------------------------------------------------------------------------
# Shapes
# --------------------------------------------------------------------------


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _document(status: str, environment_id: str, binding: Optional[dict[str, Any]], started: datetime,
              finished: datetime, stores: list[dict[str, Any]], *, refusal: Optional[dict[str, str]] = None,
              failure: Optional[dict[str, str]] = None) -> dict[str, Any]:
    return {
        "schema": RESULT_SCHEMA, "schema_version": RESULT_SCHEMA_VERSION, "guard": GUARD,
        "status": status, "environment_id": environment_id, "binding": binding,
        "started_at": _iso(started), "finished_at": _iso(finished),
        "refusal": refusal, "failure": failure, "stores": stores, "stores_truncated": 0,
    }


def _binding(binding: _inventory.TargetBinding) -> dict[str, Any]:
    source = binding.source
    return {
        "environment_id": binding.environment_id, "kind": binding.kind.value,
        "source_root": str(binding.source_root), "source_kind": source.kind, "source_commit": source.commit,
        "source_content_digest": source.content_digest, "source_dirty": source.dirty,
        "state_root": str(binding.state_root), "active_store_root": str(binding.active_store_root),
        "release_id": binding.release_id, "generation_id": binding.generation_id,
    }


def _store(subject: _inventory.Subject, observed: _conformity.StoreConformity, at: datetime) -> dict[str, Any]:
    physical = subject.physical
    health = observed.health
    readable = health.readable if health is not None else None
    present = subject.classification is _inventory.Classification.EXPECTED_PRESENT
    error = None
    if subject.classification is _inventory.Classification.UNKNOWN or (present and readable is not True):
        error = {"code": observed.unknown.value if observed.unknown else "not_read", "detail": observed.detail}
    return {
        "role": subject.role, "path": str(subject.canonical_path), "presence": subject.classification.value,
        "identity": None if physical is None else {
            "volume": physical.volume, "file_id": physical.file_id, "size": physical.size,
            "modified_ns": physical.modified_ns},
        "observed_at": _iso(at), "conformity": _verdict(observed),
        "schema": _schema(observed), "reference": _reference(observed.reference),
        "backup": _backup(observed.backup),
        "health": None if health is None else {
            "reachable": health.reachable, "readable": health.readable, "detail": health.detail},
        "extraction_truncated": observed.extraction_truncated, "error": error,
    }


def _verdict(observed: _conformity.StoreConformity) -> str:
    reference = observed.reference.status.value if observed.reference is not None else "not_declared"
    if observed.conformity is _conformity.Conformity.NONCONFORMING or reference == "drift":
        return "DRIFT"
    if observed.conformity is _conformity.Conformity.UNKNOWN or reference == "unknown":
        return "UNKNOWN"
    return "CONFORMS"


def _schema(observed: _conformity.StoreConformity) -> dict[str, Any]:
    return {
        "conformity": observed.conformity.value, "unknown": observed.unknown and observed.unknown.value,
        "declared_version": observed.declared_version, "observed_version": observed.observed_version,
        "version": observed.version and observed.version.value,
        "compared_to_version": observed.compared_to_version, "identity": observed.identity,
        "differences": [{"kind": d.kind, "name": d.name, "change": d.change.value, "aspects": list(d.aspects)}
                        for d in observed.differences],
        "truncated": observed.truncated, "detail": observed.detail,
    }


def _reference(part: Any) -> Optional[dict[str, Any]]:
    if part is None:
        return None
    return {
        "status": part.status.value, "unknown": part.unknown and part.unknown.value,
        "artifact": part.artifact, "artifact_sha256": part.artifact_sha256,
        "binding_keys": list(part.binding_keys), "binding_differences": list(part.binding_differences),
        "missing_keys": list(part.missing_keys), "extra_keys": list(part.extra_keys),
        "changed": [{"key": c.key, "fields": list(c.fields), "binding": c.binding} for c in part.changed],
        "truncated": part.truncated, "detail": part.detail,
    }


def _backup(part: Any) -> Optional[dict[str, Any]]:
    if part is None:
        return None
    return {
        "policy": part.policy.value,
        "locations": [{"kind": loc.kind.value, "state": loc.state.value, "count": loc.count,
                       "newest_time": loc.newest_time, "newest_age_s": loc.newest_age_s,
                       "truncated": loc.truncated, "unrecognized": loc.unrecognized} for loc in part.locations],
        "adjuncts_not_covered": list(part.adjuncts_not_covered),
        "retained_generations": len(part.retained_generations) + part.retained_truncated,
        "foreign": len(part.foreign) + part.foreign_truncated,
        "receipts": part.receipts.state, "restore_evidence": part.restore_evidence, "detail": part.detail,
    }


@dataclass(frozen=True)
class ExitCode:
    """The entry's exit codes (``__main__``)."""

    EVALUATED: int = 0
    USAGE: int = 2          # argparse
    REFUSED: int = 3        # the binding was refused; a REFUSED document was written
    FAILED: int = 4         # a failure; a FAILED document was written if at all possible


EXIT = ExitCode()

__all__ = ["EXIT", "EVALUATED", "FAILED", "GUARD", "MAX_RESULT_BYTES", "REFUSED", "RESULT_FILE_NAME",
           "RESULT_SCHEMA", "RESULT_SCHEMA_VERSION", "ResultTooLarge", "collect", "encode",
           "failure_document", "write"]
