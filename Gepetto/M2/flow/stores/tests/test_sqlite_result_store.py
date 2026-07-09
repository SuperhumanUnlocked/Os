# ---
# Header_Standard: "V1.4"
# Title: "SQLiteResultStore Unit Tests (BL-103 AP-2)"
# DocType: "Test"
# CodeType: "Tests"
# System: "Gepetto"
# Component: "Gepetto.M2.Flow.Stores.SQLiteResultStore.Tests"
# FilePath: "Gepetto/M2/flow/stores/tests/test_sqlite_result_store.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Store-level tests for SQLiteResultStore over a freshly-migrated access.db
#   (migration 005): composite PK isolation, upsert re-arm, complete()
#   idempotency + fail-open insert, composite get() with derived is_expired,
#   expire_overdue selectivity + log-and-return on failure, and UTC ISO-8601
#   round-trip. Time is controlled via the now_utc seam — no sleeps, no live DB.
# DocID: "e1f2a3b4c5d6789012345678901234ef"
# Visibility: "Visible"
# DependsOn:
#   - "pip:pytest@7.4.0"
# ---

"""SQLiteResultStore unit tests (BL-103 AP-2)."""

import sqlite3
from datetime import datetime, timedelta, timezone

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2.flow.stores.sqlite_result_store import (
    RESULT_TTL_SECONDS,
    SQLiteResultStore,
)

T0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def _make_store(tmp_path):
    """Build a SQLiteResultStore over a freshly-migrated access.db (proves 005 applies)."""
    db_file = tmp_path / "access.db"
    apply_access_migrations(db_file)
    return SQLiteResultStore(db_file)


def _count(store) -> int:
    with sqlite3.connect(store.db_file) as conn:
        return conn.execute("SELECT COUNT(*) FROM execution_results").fetchone()[0]


def test_composite_pk_two_slots_independent_rows(tmp_path):
    """Same correlation_id under two slots are two independent rows."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-shared", "worker", now_utc=T0)
    store.upsert_pending("internal_3", "corr-shared", "chat", now_utc=T0)

    assert _count(store) == 2
    a = store.get("internal_2", "corr-shared", now_utc=T0)
    b = store.get("internal_3", "corr-shared", now_utc=T0)
    assert a is not None and a.kind == "worker"
    assert b is not None and b.kind == "chat"


def test_upsert_pending_rearm_single_row_refreshed(tmp_path):
    """upsert_pending twice on one key => one row, status pending, refreshed timestamps."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)
    later = T0 + timedelta(minutes=30)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=later)

    assert _count(store) == 1
    row = store.get("internal_2", "corr-1", now_utc=later)
    assert row is not None
    assert row.status == "pending"
    assert row.created_at == later.isoformat()          # refreshed
    assert row.expires_at == (later + timedelta(seconds=RESULT_TTL_SECONDS)).isoformat()


def test_complete_on_existing_pending_preserves_kind(tmp_path):
    """complete() on a pending row => completed + payload; kind/created_at preserved."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)
    store.complete("internal_2", "corr-1", '{"final_answer": "hi"}', now_utc=T0 + timedelta(minutes=5))

    row = store.get("internal_2", "corr-1", now_utc=T0)
    assert row is not None
    assert row.status == "completed"
    assert row.payload_json == '{"final_answer": "hi"}'
    assert row.kind == "worker"                 # preserved from the pending row
    assert row.created_at == T0.isoformat()     # preserved, not the complete() instant


def test_complete_without_prior_row_fail_open(tmp_path):
    """complete() with no prior row still captures (D8 fail-open insert)."""
    store = _make_store(tmp_path)
    store.complete("internal_2", "corr-orphan", '{"content": "x"}', now_utc=T0)

    row = store.get("internal_2", "corr-orphan", now_utc=T0)
    assert row is not None
    assert row.status == "completed"
    assert row.payload_json == '{"content": "x"}'
    assert row.kind is None                     # unknown on the fail-open path


def test_complete_idempotent_last_write_wins(tmp_path):
    """A second complete() overwrites the payload (LWW), still one row."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "chat", now_utc=T0)
    store.complete("internal_2", "corr-1", '{"v": 1}', now_utc=T0)
    store.complete("internal_2", "corr-1", '{"v": 2}', now_utc=T0)

    assert _count(store) == 1
    row = store.get("internal_2", "corr-1", now_utc=T0)
    assert row.status == "completed"
    assert row.payload_json == '{"v": 2}'


def test_get_foreign_slot_returns_none(tmp_path):
    """Composite lookup: the correct slot returns the row, a foreign slot None (D9)."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)

    assert store.get("internal_2", "corr-1", now_utc=T0) is not None
    assert store.get("internal_9", "corr-1", now_utc=T0) is None


def test_get_derives_is_expired(tmp_path):
    """is_expired is False within TTL, True once now > expires_at (no sleep)."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)

    fresh = store.get("internal_2", "corr-1", now_utc=T0)
    assert fresh.is_expired is False

    past_ttl = store.get("internal_2", "corr-1", now_utc=T0 + timedelta(hours=2))
    assert past_ttl.is_expired is True


def test_expire_overdue_removes_only_overdue(tmp_path):
    """expire_overdue deletes rows past expires_at and returns their keys; others kept."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-old", "worker", now_utc=T0)                 # expires 01:00
    store.upsert_pending("internal_2", "corr-new", "worker", now_utc=T0 + timedelta(hours=5))  # expires 06:00

    purged = store.expire_overdue(now_utc=T0 + timedelta(hours=2))                       # now 02:00
    assert purged == [("internal_2", "corr-old")]
    assert store.get("internal_2", "corr-old", now_utc=T0 + timedelta(hours=2)) is None
    assert store.get("internal_2", "corr-new", now_utc=T0 + timedelta(hours=2)) is not None


def test_expire_overdue_db_failure_does_not_raise(tmp_path, monkeypatch):
    """A DB failure inside expire_overdue is logged and swallowed, never raised."""
    store = _make_store(tmp_path)

    def _boom():
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(store, "_connect", _boom)
    assert store.expire_overdue(now_utc=T0) == []       # no exception propagates


def test_complete_kind_pass_through_on_fail_open_insert(tmp_path):
    """complete(kind=...) sets kind on the fail-open insert (AP-2 flag fixed)."""
    store = _make_store(tmp_path)
    store.complete("internal_2", "corr-1", '{"content": "x"}', kind="chat", now_utc=T0)

    row = store.get("internal_2", "corr-1", now_utc=T0)
    assert row is not None
    assert row.status == "completed"
    assert row.kind == "chat"


def test_complete_refreshes_expires_at_from_availability(tmp_path):
    """complete() refreshes expires_at = complete-instant + TTL (TTL from availability)."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)   # expires T0+1h
    done_at = T0 + timedelta(minutes=40)
    store.complete("internal_2", "corr-1", '{"final_answer": "hi"}', kind="worker", now_utc=done_at)

    row = store.get("internal_2", "corr-1", now_utc=done_at)
    assert row.expires_at == (done_at + timedelta(seconds=RESULT_TTL_SECONDS)).isoformat()
    assert row.created_at == T0.isoformat()   # created_at still preserved from pending


def test_utc_iso8601_round_trip(tmp_path):
    """created_at/expires_at round-trip as UTC ISO-8601 strings, tz-independent."""
    store = _make_store(tmp_path)
    store.upsert_pending("internal_2", "corr-1", "worker", now_utc=T0)

    row = store.get("internal_2", "corr-1", now_utc=T0)
    assert row.created_at == "2026-01-01T00:00:00+00:00"
    assert row.expires_at == "2026-01-01T01:00:00+00:00"
