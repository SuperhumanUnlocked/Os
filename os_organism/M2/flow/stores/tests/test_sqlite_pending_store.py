"""SQLitePendingStore unit tests.

The store gained the client_root_at_request column in migration 003.
These tests pin the two store-contract facts the write-path relies on:

  1. The snapshot round-trips: create() persists it and get() reads it
     back verbatim (the _row_to_record mapping is correct).
  2. create() rejects an empty/NULL snapshot. NULL is reserved for
     legacy pre-003 rows, which the Hub drift-gate reads as
     client_root_unverifiable; a freshly created row must never lack
     the snapshot, so the store refuses to forge a fake "legacy" row.
"""

import pytest

from os_organism.M2.flow.stores.pending_store import PendingWriteRequest
from os_organism.M2.flow.stores.sqlite_pending_store import SQLitePendingStore


def _make_store(tmp_path, access_db_template):
    """Build a SQLitePendingStore over a freshly-migrated access.db."""
    db_file = access_db_template(tmp_path / "access.db")
    return SQLitePendingStore(db_file)


def _make_request(**overrides):
    """Build a valid PendingWriteRequest; overrides patch individual fields."""
    defaults = dict(
        request_id="req_test000001",
        client_id="external_1",
        action="write",
        path="sample.txt",
        payload_hash=None,
        payload_bytes=0,
        preview=None,
        target_pre_hash=None,
        created_at="2026-01-01T00:00:00+00:00",
        expires_at="2026-01-01T01:00:00+00:00",
        client_root_at_request="/clients/external_1",
    )
    defaults.update(overrides)
    return PendingWriteRequest(**defaults)


@pytest.mark.tier_b
def test_create_round_trips_client_root_at_request(tmp_path, access_db_template):
    """create() persists client_root_at_request; get() reads it back verbatim."""
    store = _make_store(tmp_path, access_db_template)
    store.create(_make_request(client_root_at_request="/clients/external_1"))

    record = store.get("req_test000001")
    assert record is not None
    assert record.client_root_at_request == "/clients/external_1"


@pytest.mark.parametrize("bad_root", ["", None])
def test_create_rejects_missing_client_root_at_request(tmp_path, access_db_template, bad_root):
    """create() rejects an empty/NULL snapshot with ValueError.

    Guards the invariant that a created row always carries the snapshot.
    The guard runs before the INSERT, so no partial row is written.
    """
    store = _make_store(tmp_path, access_db_template)
    with pytest.raises(ValueError):
        store.create(_make_request(client_root_at_request=bad_root))

    # Guard fired before the INSERT — nothing was persisted.
    assert store.get("req_test000001") is None
