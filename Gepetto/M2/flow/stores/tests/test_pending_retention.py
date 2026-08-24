# ---
# Header_Standard: "V1.4"
# Title: "pending_writes Retention Tests"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Stores.SQLitePendingStore.Tests"
# FilePath: "Gepetto/M2/flow/stores/tests/test_pending_retention.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Tests for the ruled pending_writes retention (PL ruling 2026-08-24,
#   BL-133 AP-4.5): terminal rows are hard-deleted past the window, PENDING
#   rows are never age-deleted at any age, and the sweep is hooked into
#   list_active() after the expire trigger.
# DocID: "d1e2f3a4b5c6789012345678901234ac"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest"
# ---

"""Retention tests for ``SQLitePendingStore.purge_terminal_older_than``.

The ruling, restated so a failure here is readable without the WO:

  * A row in a TERMINAL state (executed / rejected / expired / failed) is
    deleted once it has been terminal for more than RETENTION_DAYS.
  * A PENDING row is NEVER age-deleted, at any age. Stale pendings belong to
    ``expire_overdue``, which turns them into ``expired`` — that transition,
    not the row's age, starts the retention clock.
  * ``approved`` is in-flight, not terminal, and is likewise never
    age-deleted.

Rows are seeded directly through sqlite3 rather than through the store API so
each case can pin an exact ``created_at``/``resolved_at`` pair; the store's own
transitions are exercised separately, where the ordering guarantee is at stake.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2.flow.stores.pending_store import PendingWriteRequest
from Gepetto.M2.flow.stores.sqlite_pending_store import (
    RETENTION_DAYS,
    TERMINAL_STATUSES,
    SQLitePendingStore,
)

NOW = datetime(2026, 8, 24, 12, 0, 0, tzinfo=timezone.utc)


# =====================================================================
# Helpers
# =====================================================================


@pytest.fixture
def store(tmp_path) -> SQLitePendingStore:
    db_file = tmp_path / "access.db"
    apply_access_migrations(db_file)
    return SQLitePendingStore(db_file)


def _seed(
    store: SQLitePendingStore,
    request_id: str,
    status: str,
    *,
    age_days: float,
    resolved: bool = True,
) -> str:
    """Insert one row whose terminal clock reads ``age_days`` old.

    ``resolved=False`` leaves ``resolved_at`` NULL so the COALESCE fallback to
    ``created_at`` can be exercised — the shape of a row predating the
    resolved_at invariant.
    """
    stamp = (NOW - timedelta(days=age_days)).isoformat()
    created = (NOW - timedelta(days=age_days + 1)).isoformat()
    with sqlite3.connect(store.db_file) as conn:
        conn.execute(
            "INSERT INTO pending_writes ("
            "request_id, client_id, action, path, payload_bytes, status, "
            "created_at, expires_at, resolved_at, resolved_by, "
            "client_root_at_request) "
            "VALUES (?, 'external_1', 'write', 'f.txt', 0, ?, ?, ?, ?, "
            "'system', '/clients/external_1')",
            (
                request_id,
                status,
                created if resolved else stamp,
                (NOW + timedelta(days=365)).isoformat(),
                stamp if resolved else None,
            ),
        )
    return request_id


def _ids(store: SQLitePendingStore) -> set[str]:
    with sqlite3.connect(store.db_file) as conn:
        return {r[0] for r in conn.execute("SELECT request_id FROM pending_writes")}


# =====================================================================
# 1. The ruling: pending is never age-deleted
# =====================================================================


class TestPendingIsNeverAgeDeleted:

    def test_ancient_pending_row_survives(self, store):
        """The headline of the ruling. A pending row is untouchable by age —
        ten years old is still not old enough."""
        _seed(store, "req_pending_old", "pending", age_days=3650, resolved=False)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert deleted == []
        assert _ids(store) == {"req_pending_old"}

    def test_pending_survives_a_sweep_that_deletes_its_neighbours(self, store):
        """Selectivity: the same sweep that clears terminal rows must leave the
        pending one standing."""
        _seed(store, "req_pending", "pending", age_days=3650, resolved=False)
        for status in TERMINAL_STATUSES:
            _seed(store, f"req_{status}", status, age_days=99)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert set(deleted) == {f"req_{s}" for s in TERMINAL_STATUSES}
        assert _ids(store) == {"req_pending"}

    def test_approved_is_never_age_deleted(self, store):
        """``approved`` is in-flight, not terminal: list_active() defines
        non-terminal as (pending OR approved). It belongs to
        pending_maintenance.reconcile_stale_approved, not to retention."""
        _seed(store, "req_approved_old", "approved", age_days=3650)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert deleted == []
        assert _ids(store) == {"req_approved_old"}


# =====================================================================
# 2. Terminal rows past the window
# =====================================================================


class TestTerminalRetention:

    @pytest.mark.parametrize("status", TERMINAL_STATUSES)
    def test_terminal_row_past_the_window_is_deleted(self, store, status):
        _seed(store, "req_old", status, age_days=RETENTION_DAYS + 1)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert deleted == ["req_old"]
        assert _ids(store) == set()

    @pytest.mark.parametrize("status", TERMINAL_STATUSES)
    def test_terminal_row_inside_the_window_is_kept(self, store, status):
        _seed(store, "req_fresh", status, age_days=RETENTION_DAYS - 1)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert deleted == []
        assert _ids(store) == {"req_fresh"}

    def test_row_exactly_at_the_boundary_is_kept(self, store):
        """`< cutoff`, not `<=`: a row exactly RETENTION_DAYS old has not yet
        been terminal for *more* than the window."""
        _seed(store, "req_boundary", "executed", age_days=RETENTION_DAYS)

        assert store.purge_terminal_older_than(now_utc=NOW) == []
        assert _ids(store) == {"req_boundary"}

    def test_returns_the_deleted_ids(self, store):
        _seed(store, "req_a", "executed", age_days=10)
        _seed(store, "req_b", "rejected", age_days=10)
        _seed(store, "req_c", "executed", age_days=1)

        deleted = store.purge_terminal_older_than(now_utc=NOW)

        assert set(deleted) == {"req_a", "req_b"}
        assert _ids(store) == {"req_c"}

    def test_empty_table_is_a_noop(self, store):
        assert store.purge_terminal_older_than(now_utc=NOW) == []

    def test_retention_days_is_overridable(self, store):
        _seed(store, "req_old", "executed", age_days=5)

        assert store.purge_terminal_older_than(now_utc=NOW, retention_days=30) == []
        assert store.purge_terminal_older_than(now_utc=NOW, retention_days=1) == ["req_old"]


# =====================================================================
# 3. Which clock the age is measured on
# =====================================================================


class TestAgeClock:

    def test_age_is_measured_from_resolution_not_creation(self, store):
        """A row created a year ago but resolved yesterday is young: the window
        is "how long has this been finished", not "how long has it existed"."""
        with sqlite3.connect(store.db_file) as conn:
            conn.execute(
                "INSERT INTO pending_writes ("
                "request_id, client_id, action, path, payload_bytes, status, "
                "created_at, expires_at, resolved_at, resolved_by, "
                "client_root_at_request) "
                "VALUES ('req_late', 'external_1', 'write', 'f.txt', 0, "
                "'executed', ?, ?, ?, 'system', '/c')",
                (
                    (NOW - timedelta(days=365)).isoformat(),
                    (NOW - timedelta(days=364)).isoformat(),
                    (NOW - timedelta(days=1)).isoformat(),
                ),
            )

        assert store.purge_terminal_older_than(now_utc=NOW) == []
        assert _ids(store) == {"req_late"}

    def test_null_resolved_at_falls_back_to_created_at(self, store):
        """Rows predating the resolved_at invariant must still age out."""
        _seed(store, "req_legacy", "executed", age_days=99, resolved=False)

        assert store.purge_terminal_older_than(now_utc=NOW) == ["req_legacy"]
        assert _ids(store) == set()

    def test_now_utc_defaults_to_wall_clock(self, store):
        """Production passes None; the seam is for tests only."""
        with sqlite3.connect(store.db_file) as conn:
            conn.execute(
                "INSERT INTO pending_writes ("
                "request_id, client_id, action, path, payload_bytes, status, "
                "created_at, expires_at, resolved_at, resolved_by, "
                "client_root_at_request) "
                "VALUES ('req_real', 'external_1', 'write', 'f.txt', 0, "
                "'executed', ?, ?, ?, 'system', '/c')",
                (
                    "2020-01-01T00:00:00+00:00",
                    "2020-01-01T01:00:00+00:00",
                    "2020-01-01T00:30:00+00:00",
                ),
            )

        assert store.purge_terminal_older_than() == ["req_real"]


# =====================================================================
# 4. The hook: retention runs from list_active(), after the expire trigger
# =====================================================================


def _make_request(**overrides) -> PendingWriteRequest:
    """A genuinely live pending request.

    Timestamps come from the real clock, not NOW: ``list_active`` runs
    ``expire_overdue`` against the wall clock, so a request stamped relative to
    the frozen NOW would be expired out from under the test the moment NOW
    drifts into the past.
    """
    real_now = datetime.now(timezone.utc)
    defaults = dict(
        request_id="req_live000001",
        client_id="external_1",
        action="write",
        path="sample.txt",
        payload_hash=None,
        payload_bytes=0,
        preview=None,
        target_pre_hash=None,
        created_at=real_now.isoformat(),
        expires_at=(real_now + timedelta(days=1)).isoformat(),
        client_root_at_request="/clients/external_1",
    )
    defaults.update(overrides)
    return PendingWriteRequest(**defaults)


class TestRetentionHook:

    def test_list_active_runs_retention(self, store):
        """Zero-ops: no scheduler, no daemon. The sweep rides the store's
        existing lazy-maintenance point."""
        _seed(store, "req_old", "executed", age_days=99)
        store.create(_make_request())

        active = store.list_active()

        assert [r.request_id for r in active] == ["req_live000001"]
        assert _ids(store) == {"req_live000001"}

    def test_list_active_does_not_delete_a_row_it_just_expired(self, store):
        """The ordering guarantee. An ancient PENDING row whose expires_at has
        long passed is expired by the trigger, then measured from that moment —
        so it must survive the retention sweep in the same pass, not be
        created and destroyed inside one call."""
        with sqlite3.connect(store.db_file) as conn:
            conn.execute(
                "INSERT INTO pending_writes ("
                "request_id, client_id, action, path, payload_bytes, status, "
                "created_at, expires_at, client_root_at_request) "
                "VALUES ('req_ancient', 'external_1', 'write', 'f.txt', 0, "
                "'pending', '2020-01-01T00:00:00+00:00', "
                "'2020-01-01T01:00:00+00:00', '/c')"
            )

        store.list_active()

        record = store.get("req_ancient")
        assert record is not None, "expired-this-pass row must not be purged"
        assert record.status == "expired"

    def test_a_second_list_active_then_removes_it(self, store):
        """...and once the window has elapsed on that new terminal timestamp,
        the ordinary sweep does take it."""
        with sqlite3.connect(store.db_file) as conn:
            conn.execute(
                "INSERT INTO pending_writes ("
                "request_id, client_id, action, path, payload_bytes, status, "
                "created_at, expires_at, resolved_at, resolved_by, "
                "client_root_at_request) "
                "VALUES ('req_ancient', 'external_1', 'write', 'f.txt', 0, "
                "'expired', '2020-01-01T00:00:00+00:00', "
                "'2020-01-01T01:00:00+00:00', '2020-01-01T02:00:00+00:00', "
                "'system', '/c')"
            )

        store.list_active()

        assert store.get("req_ancient") is None
