"""
Startup maintenance tests.

Covers:
- Stale-approved reconciliation transitions records older than
  the configured grace (DEFAULT_STALE_APPROVED_GRACE_SECONDS) from
  'approved' to 'failed', preserves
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
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from os_organism.EC.file_service.access_service import AccessService
from os_organism.EC.file_service.pending_maintenance import (
    DEFAULT_STALE_APPROVED_GRACE_SECONDS,
    reconcile_stale_approved,
    sweep_orphan_payloads,
)

pytestmark = [
    pytest.mark.os_organism_proof("s1.pending_write_integrity.wiring"),
    pytest.mark.os_organism_proof("s1.persistence_bootstrap.oracle"),
    pytest.mark.os_organism_proof("m2.sessions.wiring"),
]


def _build_service(temp_workspace, *,
                   run_startup_maintenance: bool = False) -> AccessService:
    return AccessService(
        str(temp_workspace["config_dir"]),
        mk_db_path=str(temp_workspace["governance_db"]),
        data_dir=temp_workspace["data_dir"],
        run_startup_maintenance=run_startup_maintenance,
    )


def _insert_pending(svc: AccessService, request_id: str, *,
                    status: str, resolved_at: datetime | None,
                    payload_hash: str | None = "sha256:dead") -> None:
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
    payload_file = svc.confirmation_hub.payload_dir / f"{request_id}.txt"
    payload_file.write_text("dummy", encoding="utf-8")
    if age_seconds > 0:
        backdate = time.time() - age_seconds
        os.utime(payload_file, (backdate, backdate))
    return payload_file


@pytest.mark.parametrize(
    "request_id, age_seconds, stale",
    [
        # Approved record within grace window stays 'approved'.
        ("req_fresh01", 30, False),
        # Approved record older than grace window transitions to 'failed'.
        ("req_stale01", 600, True),
    ],
    ids=[
        "reconcile_stale_approved_preserves_fresh_record",
        "reconcile_stale_approved_transitions_old_record",
    ],
)
def test_reconcile_stale_approved_preserves_fresh_record(
    temp_workspace, request_id, age_seconds, stale
):
    """Approved records: fresh ones stay 'approved', stale ones fail."""
    svc = _build_service(temp_workspace)

    resolved = datetime.now(timezone.utc) - timedelta(seconds=age_seconds)
    _insert_pending(svc, request_id, status="approved",
                    resolved_at=resolved)
    payload = _write_payload(svc, request_id)

    reconcile_stale_approved(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    record = svc.confirmation_hub.store.get(request_id)
    if stale:
        assert record is not None
        assert record.status == "failed"
        rj = json.loads(record.result_json)
        assert "execution interrupted by service restart" in rj["error"]
        assert "failed_at" in rj
        assert not payload.exists()
    else:
        assert record.status == "approved"
        assert payload.exists()


def test_reconcile_stale_approved_no_op_on_pending(temp_workspace):
    """Pending records are not touched by stale-approved reconciliation."""
    svc = _build_service(temp_workspace)

    _insert_pending(svc, "req_pend01", status="pending", resolved_at=None)

    reconcile_stale_approved(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    record = svc.confirmation_hub.store.get("req_pend01")
    assert record.status == "pending"


def test_reconcile_respects_custom_grace_seconds(temp_workspace):
    """grace_seconds is honored: a row young for the default is stale for a smaller grace.

    The reaper reads exactly ONE grace source (the passed
    grace_seconds). A record approved 120 s ago is WITHIN the 300 s default
    (untouched) but PAST a 60 s grace (reconciled).
    """
    svc = _build_service(temp_workspace)
    approved_120s_ago = datetime.now(timezone.utc) - timedelta(seconds=120)

    # Default grace (300): 120 s old -> preserved.
    _insert_pending(svc, "req_g_default", status="approved",
                    resolved_at=approved_120s_ago)
    reconcile_stale_approved(
        svc.confirmation_hub.store, svc.confirmation_hub.payload_dir,
    )
    assert svc.confirmation_hub.store.get("req_g_default").status == "approved"

    # Custom grace (60): the same age is now stale -> reconciled.
    _insert_pending(svc, "req_g_custom", status="approved",
                    resolved_at=approved_120s_ago)
    reconcile_stale_approved(
        svc.confirmation_hub.store, svc.confirmation_hub.payload_dir,
        grace_seconds=60,
    )
    assert svc.confirmation_hub.store.get("req_g_custom").status == "failed"


@pytest.mark.parametrize(
    "request_id, offset_seconds, stale",
    [
        ("req_cfg02", -60, False),
        ("req_cfg01", 60, True),
    ],
    ids=[
        "access_service_preserves_fresh_approved_within_grace",
        "access_service_injects_canonical_grace",
    ],
)
def test_access_service_preserves_fresh_approved_within_grace(
    temp_workspace, request_id, offset_seconds, stale
):
    """A row approved inside the canonical window survives startup maintenance.

    AccessService injects the canonical grace into both consumers.
    The service.yaml key that used to carry this value is retired (BL-132
    AP-2A); pending_maintenance.DEFAULT_STALE_APPROVED_GRACE_SECONDS is now the
    single owner. A row approved beyond that window, constructed with
    run_startup_maintenance=True, is reconciled, proving the constant
    reaches the startup reaper; the Hub read-path projection sees the same value.
    """
    svc_setup = _build_service(temp_workspace)
    _insert_pending(
        svc_setup, request_id, status="approved",
        resolved_at=datetime.now(timezone.utc)
        - timedelta(seconds=DEFAULT_STALE_APPROVED_GRACE_SECONDS + offset_seconds),
    )

    svc_on = _build_service(temp_workspace, run_startup_maintenance=True)
    if stale:
        assert svc_on.confirmation_hub.store.get(request_id).status == "failed"
        # One value, both consumers -- reaper and Hub read-path projection.
        assert (
            svc_on.confirmation_hub._stale_approved_grace_seconds
            == DEFAULT_STALE_APPROVED_GRACE_SECONDS
        )
    else:
        assert svc_on.confirmation_hub.store.get(request_id).status == "approved"


@pytest.mark.tier_b
def test_default_grace_constant_is_300(temp_workspace):
    """The single canonical default remains 300 s (no shadow value drifted in)."""
    assert DEFAULT_STALE_APPROVED_GRACE_SECONDS == 300


@pytest.mark.parametrize(
    "request_id, age_seconds, survives",
    [
        # No DB row but within grace window -> preserved.
        ("req_orphan02", 60, True),
        # No DB row; payload file aged past 1h grace -> deleted.
        ("req_orphan01", 4000, False),
    ],
    ids=[
        "orphan_payload_sweep_preserves_fresh_orphan",
        "orphan_payload_sweep_deletes_old_orphan",
    ],
)
def test_orphan_payload_sweep_preserves_fresh_orphan(
    temp_workspace, request_id, age_seconds, survives
):
    """Payload file with no DB row: preserved within grace, deleted past it."""
    svc = _build_service(temp_workspace)

    orphan = _write_payload(svc, request_id, age_seconds=age_seconds)

    sweep_orphan_payloads(svc.confirmation_hub.store, svc.confirmation_hub.payload_dir)

    assert orphan.exists() is survives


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


def test_startup_maintenance_default_is_off(temp_workspace):
    """Default AccessService() does NOT run maintenance: a stale-approved record stays 'approved'."""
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

    svc_on = _build_service(temp_workspace, run_startup_maintenance=True)

    # Reconciliation happened
    record = svc_on.confirmation_hub.store.get("req_setup01")
    assert record.status == "failed"

    # Sweep happened
    assert not orphan.exists()
