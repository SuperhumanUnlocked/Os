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
#   (Concept TQ-2) and orphan payload sweep (Concept TQ-3). Workspace-
#   stateless — operates on an injected PendingStore + payload_dir.
# DocID: "b7c8d9e0f1a2334455667788990aabbc"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.M2.Flow.Stores.SQLitePendingStore"
# DependsOn: []
# ---

"""
Pending-store startup maintenance.

Extracted from AccessService (BL-060 AP-1). Workspace-stateless: the
functions take a PendingStore and the payload directory explicitly, so
they carry no workspace_root and no service state.

- reconcile_stale_approved: transition records stuck in 'approved'
  beyond the grace window to 'failed'.
- sweep_orphan_payloads: delete payload files with no store row, older
  than the grace window, under a batched hard timeout.
- run_pending_store_maintenance: run both passes (startup entry point).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone, timedelta
from pathlib import Path


# Stale-approved reconciliation grace window (Concept §3 TQ-2 v1.5).
# Records approved within this window are left alone (may be in
# legitimate execution by another instance). Older records are
# reconciled to 'failed'.
_STALE_APPROVED_GRACE_SECONDS = 300

# Orphan payload sweep threshold (Concept §3 TQ-3).
# Files younger than this may be in-flight uploads in another
# process and are not touched.
_ORPHAN_PAYLOAD_GRACE_SECONDS = 3600

# Sweep safety limits (Concept §3 TQ-3 “Sweep safety”).
_ORPHAN_SWEEP_BATCH = 500
_ORPHAN_SWEEP_TIMEOUT_SECONDS = 30


def run_pending_store_maintenance(store, payload_dir: Path) -> None:
    """BL-05X AP-8c entry point for startup maintenance.

    Runs (in order):
      1. Stale-approved reconciliation (Concept §3 TQ-2)
      2. Orphan payload sweep (Concept §3 TQ-3)

    Called from AccessService.__init__ only when
    run_startup_maintenance=True (HTTP-adapter deployment).
    """
    reconcile_stale_approved(store, payload_dir)
    sweep_orphan_payloads(store, payload_dir)


def reconcile_stale_approved(store, payload_dir: Path) -> None:
    """Transition stale 'approved' records to 'failed' (Concept §3 TQ-2).

    A record stuck in 'approved' for longer than the grace window
    likely belongs to a previous service instance that crashed mid-
    execution. Reconciling it to 'failed' (with a structured error
    in result_json) keeps the state machine clean and surfaces the
    record to operator review. Records within the grace window are
    left alone — they may be in legitimate execution by another
    running instance.
    """
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=_STALE_APPROVED_GRACE_SECONDS)

    approved_records = store.list_by_status("approved")
    reconciled = 0
    for record in approved_records:
        # resolved_at carries the approve() timestamp (TQ-2 invariant:
        # preserved across approved → executed/failed). We compare
        # against resolved_at because that is the moment the record
        # became 'approved'; created_at would be wrong.
        if record.resolved_at is None:
            continue
        try:
            approved_at = datetime.fromisoformat(record.resolved_at)
        except ValueError:
            continue
        if approved_at >= cutoff:
            # Within grace window — may be in legitimate execution
            continue

        # Reconcile to 'failed'. mark_failed() handles result_json
        # serialisation (including "failed_at") via the store's
        # field-truncation pipeline. failure_class="domain" (BL-05Y
        # AP-4b Revision F): interrupted execution is a domain-level
        # incomplete-delivery condition, not a data-integrity failure.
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
    """Delete orphan payload files (Concept §3 TQ-3).

    Orphan = payload file in payload_dir without a corresponding
    pending_writes row, AND older than _ORPHAN_PAYLOAD_GRACE_SECONDS.
    The grace window prevents accidental deletion of in-flight
    uploads being written by another process.

    Chunked scan with hard timeout; an incomplete sweep is logged
    but does not block startup. Subsequent restarts continue cleanup.
    """
    if not payload_dir.exists():
        return

    # Build the set of known request_ids from the store. We scan
    # ALL non-terminal-or-payload-bearing statuses; conservatively
    # we just enumerate the entire pending_writes table because
    # payload files are addressed by request_id and any row may
    # reference one. Cheap at current row counts.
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
        # Final partial batch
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
    """Delete orphan files in a single batch. Returns deleted count."""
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
            # Within grace window — may be in-flight upload
            continue
        try:
            entry.unlink()
            deleted += 1
        except OSError:
            pass
    return deleted
