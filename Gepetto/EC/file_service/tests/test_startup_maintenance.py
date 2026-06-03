# ---
# Header_Standard: "V1.4"
# Title: "AccessService Startup Maintenance Tests (BL-05X AP-8c)"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.StartupMaintenance.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_startup_maintenance.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Unit tests for the pending-store startup maintenance hooks added
#   in BL-05X AP-8c: stale-approved reconciliation (Concept TQ-2) and
#   orphan payload sweep (Concept TQ-3). Tests build AccessService via
#   the shared temp_workspace fixture and exercise the helpers
#   directly; HTTP-vs-MCP single-owner discipline is verified by
#   constructing AccessService with run_startup_maintenance=False
#   (default) and =True and observing the reconciliation outcome.
# DocID: "9a8b7c6d5e4f3210fedcba0987654321"
# Visibility: "Visible"
# Calls: []
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""
Startup maintenance tests for BL-05X AP-8c.

Covers:
- Stale-approved reconciliation transitions records older than
  _STALE_APPROVED_GRACE_SECONDS from 'approved' to 'failed', preserves
  records within the grace window, ignores non-approved rows.
- Orphan payload sweep deletes payload files without a corresponding
  store row when older than _ORPHAN_PAYLOAD_GRACE_SECONDS, preserves
  files within the grace window, preserves files belonging to known
  request_ids regardless of age, and skips non-.txt files.
- run_startup_maintenance default is False (MCP/tests path) and only
  the HTTP adapter opts in.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from Gepetto.EC.file_service.access_service import AccessService
from Gepetto.EC.file_service.pending_maintenance import (
    reconcile_stale_approved,
    sweep_orphan_payloads,
)


def _build_service(temp_workspace, *,
                   run_startup_maintenance: bool = False) -> AccessService:
    """Construct an AccessService against the shared temp_workspace fixture."""
    return AccessService(
        str(temp_workspace["config_dir"]),
        mk_db_path=str(temp_workspace["governance_db"]),
        run_startup_maintenance=run_startup_maintenance,
    )


def _insert_pending(svc: AccessService, request_id: str, *,
                    status: str, resolved_at: datetime | None,
                    payload_hash: str | None = "sha256:dead") -> None:
    """Insert a row directly into pending_writes for test setup."""
    now = datetime.now(timezone.utc).isoformat()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    conn = sqlite3.connect(svc.db_file)
    try:
        conn.execute(
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_hash, "
            "payload_bytes, preview, target_pre_hash, status, "
            "created_at, expires_at, resolved_at, resolved_by"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                request_id, "external_1", "write", "test.txt",
                payload_hash, 0, None, None,
                status, now, expires_at,
                resolved_at.isoformat() if resolved_at else None,
                "admin" if resolved_at else None,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _write_payload(svc: AccessService, request_id: str,
                   *, age_seconds: float = 0.0) -> Path:
    """Create a payload file and optionally backdate its mtime."""
    payload_file = svc.confirmation_hub.payload_dir / f"{request_id}.txt"
    payload_file.write_text("dummy", encoding="utf-8")
    if age_seconds > 0:
        backdate = time.time() - age_seconds
        os.utime(payload_file, (backdate, backdate))
    return payload_file


# ============================================================================
# Stale-approved reconciliation (Concept TQ-2)
# ============================================================================

def test_reconcile_stale_approved_transitions_old_record(temp_workspace):
    """Approved record older than grace window transitions to 'failed'."""
    svc = _build_service(temp_workspace)

    old_resolved = datetime.now(timezone.utc) - timedelta(seconds=600)
    _insert_pending(svc, "req_stale01", status="approved",
                    resolved_at=old_resolved)
    payload = _write_payload(svc, "req_stale01")

    reconcile_stale_approved(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    record = svc.confirmation_hub.store.get("req_stale01")
    assert record is not None
    assert record.status == "failed"
    rj = json.loads(record.result_json)
    assert "execution interrupted by service restart" in rj["error"]
    assert "failed_at" in rj

    # Payload file cleaned up
    assert not payload.exists()


def test_reconcile_stale_approved_preserves_fresh_record(temp_workspace):
    """Approved record within grace window stays 'approved'."""
    svc = _build_service(temp_workspace)

    fresh_resolved = datetime.now(timezone.utc) - timedelta(seconds=30)
    _insert_pending(svc, "req_fresh01", status="approved",
                    resolved_at=fresh_resolved)
    payload = _write_payload(svc, "req_fresh01")

    reconcile_stale_approved(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    record = svc.confirmation_hub.store.get("req_fresh01")
    assert record.status == "approved"
    # Payload preserved
    assert payload.exists()


def test_reconcile_stale_approved_no_op_on_pending(temp_workspace):
    """Pending records are not touched by stale-approved reconciliation."""
    svc = _build_service(temp_workspace)

    _insert_pending(svc, "req_pend01", status="pending", resolved_at=None)

    reconcile_stale_approved(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    record = svc.confirmation_hub.store.get("req_pend01")
    assert record.status == "pending"


# ============================================================================
# Orphan payload sweep (Concept TQ-3)
# ============================================================================

def test_orphan_payload_sweep_deletes_old_orphan(temp_workspace):
    """Payload file with no DB row, older than grace, gets deleted."""
    svc = _build_service(temp_workspace)

    # No DB row; payload file aged past 1h grace
    orphan = _write_payload(svc, "req_orphan01", age_seconds=4000)

    sweep_orphan_payloads(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    assert not orphan.exists()


def test_orphan_payload_sweep_preserves_fresh_orphan(temp_workspace):
    """Payload file with no DB row but within grace window is preserved."""
    svc = _build_service(temp_workspace)

    fresh_orphan = _write_payload(svc, "req_orphan02", age_seconds=60)

    sweep_orphan_payloads(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    assert fresh_orphan.exists()


def test_orphan_payload_sweep_preserves_known_request(temp_workspace):
    """Payload file belonging to a known request_id is preserved regardless of age."""
    svc = _build_service(temp_workspace)

    _insert_pending(svc, "req_known01", status="pending", resolved_at=None)
    # Backdate the payload heavily; it must still survive because the
    # store has a row for this request_id.
    known_payload = _write_payload(svc, "req_known01", age_seconds=10000)

    sweep_orphan_payloads(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    assert known_payload.exists()


def test_orphan_payload_sweep_skips_non_txt_files(temp_workspace):
    """Files without .txt suffix are ignored by the sweep."""
    svc = _build_service(temp_workspace)

    weird = svc.confirmation_hub.payload_dir / "stray.log"
    weird.write_text("not a payload", encoding="utf-8")
    backdate = time.time() - 10000
    os.utime(weird, (backdate, backdate))

    sweep_orphan_payloads(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    assert weird.exists()


# ============================================================================
# Integration: run_startup_maintenance flag wiring
# ============================================================================

def test_startup_maintenance_default_is_off(temp_workspace):
    """Default AccessService() does NOT run maintenance.

    Insert a stale-approved record via a first service (default flag),
    verify after construction it stays 'approved'.
    """
    svc = _build_service(temp_workspace)
    old_resolved = datetime.now(timezone.utc) - timedelta(seconds=600)
    _insert_pending(svc, "req_default01", status="approved",
                    resolved_at=old_resolved)

    # Build a SECOND service against the same DB with default flag.
    svc_default = _build_service(temp_workspace)

    record = svc_default.confirmation_hub.store.get("req_default01")
    assert record.status == "approved"


def test_startup_maintenance_true_runs_both_passes(temp_workspace):
    """run_startup_maintenance=True triggers reconciliation and sweep."""
    svc_setup = _build_service(temp_workspace)
    old_resolved = datetime.now(timezone.utc) - timedelta(seconds=600)
    _insert_pending(svc_setup, "req_setup01", status="approved",
                    resolved_at=old_resolved)
    orphan = _write_payload(svc_setup, "req_orphan99", age_seconds=4000)

    # Second service with maintenance ON
    svc_on = _build_service(temp_workspace, run_startup_maintenance=True)

    # Reconciliation happened
    record = svc_on.confirmation_hub.store.get("req_setup01")
    assert record.status == "failed"

    # Sweep happened
    assert not orphan.exists()
