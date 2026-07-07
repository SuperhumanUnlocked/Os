# ---
# Header_Standard: "V1.4"
# Title: "Pending-Store Startup Maintenance"
# DocType: "Code"
# CodeType: "Module"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.PendingMaintenance"
# FilePath: "Gepetto/EC/file_service/pending_maintenance.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "3 - Stable"
# Status: "Active"
# Summary: >
#   Pending-store startup maintenance: stale-approved reconciliation
#   and orphan payload sweep. Workspace-stateless — operates on an
#   injected PendingStore + payload_dir.
# DocID: "b7c8d9e0f1a2334455667788990aabbc"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.Stores.SQLitePendingStore"
# DependsOn: []
# ---

"""
Pending-store startup maintenance.

Workspace-stateless: the functions take a PendingStore and the payload
directory explicitly, so they carry no workspace_root and no service state.
Two passes (reconcile_stale_approved, sweep_orphan_payloads) run from the
run_pending_store_maintenance startup entry point.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone, timedelta
from pathlib import Path


# Stale-approved reconciliation grace window (DEFAULT).
# Records approved within this window are left alone (may be in
# legitimate execution by another instance). Older records are
# reconciled to 'failed'.
#
# This is the SINGLE canonical default (BL-095 AP-1b). The live value is
# config-driven: AccessService reads confirmations.stale_approved_grace_seconds
# from service.yaml, falling back to this constant, and injects the resolved
# value into BOTH this reaper (grace_seconds=) and the ConfirmationHub read-path
# projection — so there is exactly one default and no shadow value.
DEFAULT_STALE_APPROVED_GRACE_SECONDS = 300

# Orphan payload sweep threshold.
# Files younger than this may be in-flight uploads in another
# process and are not touched.
_ORPHAN_PAYLOAD_GRACE_SECONDS = 3600

_ORPHAN_SWEEP_BATCH = 500
_ORPHAN_SWEEP_TIMEOUT_SECONDS = 30


def run_pending_store_maintenance(
    store,
    payload_dir: Path,
    grace_seconds: int = DEFAULT_STALE_APPROVED_GRACE_SECONDS,
) -> None:
    """Startup-maintenance entry point (reconcile, then sweep).

    Called from AccessService.__init__ only when
    run_startup_maintenance=True (HTTP-adapter deployment). grace_seconds is
    the config-resolved stale-approved window (AccessService passes it; the
    default keeps direct callers/tests at the canonical 300 s).
    """
    reconcile_stale_approved(store, payload_dir, grace_seconds=grace_seconds)
    sweep_orphan_payloads(store, payload_dir)


def reconcile_stale_approved(
    store,
    payload_dir: Path,
    grace_seconds: int = DEFAULT_STALE_APPROVED_GRACE_SECONDS,
) -> None:
    """Transition stale 'approved' records to 'failed'.

    A record stuck in 'approved' past the grace window likely belongs to a
    previous service instance that crashed mid-execution; reconciling it to
    'failed' (structured error in result_json) keeps the state machine clean
    and surfaces it to operator review. (Within-window WHY: see constant.)

    grace_seconds is the config-resolved window (default = the canonical
    constant); it is the ONLY grace source — no second default lives here.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=grace_seconds)

    approved_records = store.list_by_status("approved")
    reconciled = 0
    for record in approved_records:
        # Compare against resolved_at (the approve() timestamp; invariant:
        # preserved across approved -> executed/failed), not created_at.
        if record.resolved_at is None:
            continue
        try:
            approved_at = datetime.fromisoformat(record.resolved_at)
        except ValueError:
            continue
        if approved_at >= cutoff:
            continue

        # Reconcile to 'failed'. failure_class="domain": interrupted execution
        # is a domain-level incomplete-delivery condition, not data-integrity.
        store.mark_failed(
            record.request_id,
            error="execution interrupted by service restart",
            failure_class="domain",
        )
        # Clean up the payload file (defensive: payload may still
        # exist if the previous instance crashed before cleanup).
        payload_file = payload_dir / f"{record.request_id}.txt"
        if payload_file.exists():
            try:
                payload_file.unlink()
            except OSError:
                pass
        reconciled += 1

    if reconciled > 0:
        print(
            f"[PendingMaintenance] Startup: reconciled {reconciled} "
            f"stale 'approved' record(s) to 'failed'"
        )


def sweep_orphan_payloads(store, payload_dir: Path) -> None:
    """Delete orphan payload files.

    Orphan = payload file in payload_dir with no pending_writes row AND older
    than _ORPHAN_PAYLOAD_GRACE_SECONDS (grace window: see constant).

    Chunked scan with hard timeout; an incomplete sweep is logged
    but does not block startup. Subsequent restarts continue cleanup.
    """
    if not payload_dir.exists():
        return

    # Known request_ids: enumerate the entire pending_writes table (any row
    # may reference a payload by request_id). Cheap at current row counts.
    known_ids: set[str] = set()
    for status in ("pending", "approved", "executed", "failed",
                   "rejected", "expired"):
        for record in store.list_by_status(status):
            known_ids.add(record.request_id)

    now = datetime.now(timezone.utc)
    grace_cutoff_ts = (now - timedelta(
        seconds=_ORPHAN_PAYLOAD_GRACE_SECONDS)
    ).timestamp()

    deadline = time.monotonic() + _ORPHAN_SWEEP_TIMEOUT_SECONDS
    deleted = 0
    scanned = 0
    timed_out = False

    # iterdir() is lazy on Windows; we batch our own time-check.
    batch: list = []
    for entry in payload_dir.iterdir():
        batch.append(entry)
        if len(batch) < _ORPHAN_SWEEP_BATCH:
            continue
        scanned += len(batch)
        deleted += _sweep_batch(batch, known_ids, grace_cutoff_ts)
        batch.clear()
        if time.monotonic() >= deadline:
            timed_out = True
            break
    else:
        if batch:
            scanned += len(batch)
            deleted += _sweep_batch(
                batch, known_ids, grace_cutoff_ts
            )

    if deleted > 0 or timed_out:
        msg = (
            f"[PendingMaintenance] Startup: orphan payload sweep "
            f"scanned={scanned} deleted={deleted}"
        )
        if timed_out:
            msg += f" (TIMEOUT after {_ORPHAN_SWEEP_TIMEOUT_SECONDS}s)"
        print(msg)


def _sweep_batch(
    batch,
    known_ids: set,
    grace_cutoff_ts: float,
) -> int:
    deleted = 0
    for entry in batch:
        if not entry.is_file():
            continue
        # Payload files are named '<request_id>.txt' (see
        # ConfirmationHub.create_request). Skip anything else.
        if entry.suffix != ".txt":
            continue
        request_id = entry.stem
        if request_id in known_ids:
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        if mtime > grace_cutoff_ts:
            continue
        try:
            entry.unlink()
            deleted += 1
        except OSError:
            pass
    return deleted
