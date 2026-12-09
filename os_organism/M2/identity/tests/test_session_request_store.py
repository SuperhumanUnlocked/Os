import hashlib
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from stores.sqlite_session_request_store import SQLiteSessionRequestStore

from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2.identity.stores import _sqlite_conn
from os_organism.M2.identity.stores.sqlite_session_store import SQLiteSessionStore
from os_organism.persistence import state_root
from os_organism.persistence.db_registry import DEFAULT_DB_REGISTRY
from os_organism.persistence.runner import MigrationRunner
from os_organism.persistence.tests.test_state_root import (
    active_release,
    junction,
    mark_state_root,
)

pytestmark = pytest.mark.os_organism_proof("m2.sessions.oracle")


@pytest.fixture(scope="module")
def _access_template(tmp_path_factory):
    """One migrated access.db per module; `store` copies its bytes.

    The stores no longer create schema in _init_db(), so the template carries
    the access migrations. A byte copy is the same database only when nothing
    lives beside the file.
    """
    db = tmp_path_factory.mktemp("access-template") / "access.db"
    apply_access_migrations(db)
    leftovers = [s for s in ("-wal", "-shm", "-journal") if db.with_name(db.name + s).exists()]
    assert not leftovers, f"access.db left {leftovers} beside the template"
    digest = hashlib.sha256(db.read_bytes()).hexdigest()
    yield db
    assert hashlib.sha256(db.read_bytes()).hexdigest() == digest, (
        "a test changed the shared access.db template"
    )


@pytest.fixture
def store(tmp_path, _access_template):
    db_path = tmp_path / "access.db"
    shutil.copyfile(_access_template, db_path)
    return SQLiteSessionRequestStore(db_path)


def test_upsert_creates_new_request(store):
    req = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100",
        scopes=["read", "write"],
        reason="Integration test"
    )
    
    assert req.client_id == "test_client"
    assert req.source_ip == "192.168.1.100"
    assert req.scopes == ["read", "write"]
    assert req.reason == "Integration test"
    assert req.status == "pending"


def test_upsert_updates_existing_request(store):
    """upsert() updates timestamp on existing request (idempotent)"""
    req1 = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100"
    )
    
    import time
    time.sleep(0.1)
    
    req2 = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.101"  # Different IP
    )
    
    assert req2.client_id == req1.client_id
    
    assert req2.source_ip == "192.168.1.101"
    
    assert req2.requested_at > req1.requested_at
    
    pending = store.list_pending()
    assert len(pending) == 1


@pytest.mark.tier_b
def test_upsert_defaults(store):
    req = store.upsert(
        client_id="test_client",
        source_ip="192.168.1.100"
    )
    
    assert req.scopes == ["read"]
    assert req.reason == "MCP read operation"


@pytest.mark.tier_b
def test_count_pending_requests(store):
    assert store.count() == 0
    
    store.upsert("client1", "192.168.1.1")
    assert store.count() == 1
    
    store.upsert("client2", "192.168.1.2")
    assert store.count() == 2
    
    store.approve("client1")
    assert store.count() == 1


@pytest.mark.tier_b
def test_clear_removes_all(store):
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    
    assert store.count() == 2
    
    cleared = store.clear()
    assert cleared == 2
    assert store.count() == 0


def test_cleanup_expired_removes_old(store):
    # old row via raw SQL (upsert can't backdate requested_at)
    old_time = (datetime.now(timezone.utc) - timedelta(minutes=65)).isoformat()
    
    with store._connect() as conn:
        conn.execute("""
            INSERT INTO session_requests 
            (client_id, requested_at, source_ip, scopes, reason, status)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            "old_client",
            old_time,
            "192.168.1.1",
            '["read"]',
            "Old request",
            "pending"
        ))
        conn.commit()
    
    store.upsert("new_client", "192.168.1.2")
    
    assert store.count() == 2
    
    cleaned = store.cleanup_expired(max_age_minutes=60)
    
    assert cleaned == 1
    assert store.count() == 1
    
    pending = store.list_pending()
    assert len(pending) == 1
    assert pending[0].client_id == "new_client"


def test_approve_removes_and_returns_request(store):
    store.upsert("test_client", "192.168.1.100")
    
    assert store.count() == 1
    
    req = store.approve("test_client")
    
    assert req is not None
    assert req.client_id == "test_client"
    assert req.status == "approved"
    
    assert store.count() == 0


def test_deny_removes_request(store):
    store.upsert("test_client", "192.168.1.100")
    
    assert store.count() == 1
    
    result = store.deny("test_client")
    
    assert result is True
    assert store.count() == 0


def test_upsert_does_not_reset_denied_to_pending(store):
    """upsert() must NOT silently reset a denied request back to pending.

    Regression (F2 deny->re-pend loop): the upsert is guarded by
    `WHERE session_requests.status != 'denied'`, so poll-driven upsert cannot
    overwrite an operator denial.
    """
    # Create and deny request
    store.upsert("test_client", "192.168.1.100")
    assert store.deny("test_client") is True
    
    # Re-upsert must NOT reset to pending
    store.upsert("test_client", "192.168.1.100")
    
    # Pending count remains 0; the denied row is untouched
    assert store.count() == 0
    
    # The denied row is still in the table with status='denied'
    with store._connect() as conn:
        row = conn.execute(
            "SELECT status FROM session_requests WHERE client_id = ?",
            ("test_client",)
        ).fetchone()
    assert row is not None
    assert row['status'] == 'denied'


def test_get_latest_denial_returns_executed_at(store):
    """Returns executed_at of the most recent denial (from executed_requests log); None if none."""
    # No denial yet
    assert store.get_latest_denial("test_client") is None
    
    # Create + deny
    store.upsert("test_client", "192.168.1.100")
    before = datetime.now(timezone.utc)
    assert store.deny("test_client") is True
    after = datetime.now(timezone.utc)
    
    # get_latest_denial returns a timestamp within [before, after]
    denial_time = store.get_latest_denial("test_client")
    assert denial_time is not None
    assert before <= denial_time <= after
    
    # Other clients are unaffected
    assert store.get_latest_denial("other_client") is None


@pytest.mark.tier_b
def test_list_pending_returns_all(store):
    """list_pending() returns all pending requests"""
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    store.upsert("client3", "192.168.1.3")
    
    pending = store.list_pending()
    
    assert len(pending) == 3
    assert {req.client_id for req in pending} == {"client1", "client2", "client3"}


@pytest.mark.tier_b
def test_get_returns_specific_request(store):
    """get() returns specific pending request"""
    store.upsert("client1", "192.168.1.1")
    store.upsert("client2", "192.168.1.2")
    
    req = store.get("client1")
    
    assert req is not None
    assert req.client_id == "client1"
    assert req.source_ip == "192.168.1.1"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# --- the shared access.db connection: admission, no-create, schema ------------------



def _entries(root):
    return sorted((p.relative_to(root).as_posix(), p.read_bytes() if p.is_file() else None)
                  for p in root.rglob("*"))


def _production(tmp_path, monkeypatch, state):
    """This code as the active release of a scratch ProdRoot, configured for ``state``."""
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    assert state_root.is_production_root()


def _set_version(db, version):
    # Closed here, not left to the collector: `with conn:` only commits, and
    # the close of the last connection checkpoints the WAL into the file. A
    # late, collector-timed close would change the bytes a test compares.
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("DELETE FROM _schema_version WHERE version > ?", (version,))
            conn.execute("INSERT OR IGNORE INTO _schema_version VALUES (?, 'x', 'test')", (version,))
    finally:
        conn.close()


def _expected():
    return _sqlite_conn._expected()


class TestAccessConnection:

    def test_an_unmarked_absent_db_is_still_created(self, tmp_path):
        db = tmp_path / "access.db"
        with pytest.raises(_sqlite_conn.AccessSchemaMismatch) as exc:
            with _sqlite_conn.connect(db):
                pass
        assert db.exists() and exc.value.applied is None

    def test_dev_code_is_refused_a_marked_store_before_any_open(self, tmp_path, monkeypatch):
        db = tmp_path / "prod-state" / "access" / "access.db"
        db.parent.mkdir(parents=True)
        apply_access_migrations(db)
        mark_state_root(tmp_path / "prod-state")
        before = _entries(tmp_path / "prod-state")

        def tripwire(*_args, **_kwargs):
            raise AssertionError("sqlite3.connect reached past admission")

        monkeypatch.setattr(_sqlite_conn.sqlite3, "connect", tripwire)
        with pytest.raises(state_root.MarkedStateRefused) as exc:
            with _sqlite_conn.connect(db):
                pass
        assert exc.value.code == "NOT_PRODUCTION_ROOT"
        assert _entries(tmp_path / "prod-state") == before

    def test_a_junction_alias_of_a_marked_root_is_refused(self, tmp_path):
        state = tmp_path / "prod-state"
        db = state / "access" / "access.db"
        db.parent.mkdir(parents=True)
        apply_access_migrations(db)
        mark_state_root(state)
        junction(tmp_path / "alias", state)
        with pytest.raises(state_root.MarkedStateRefused):
            with _sqlite_conn.connect(tmp_path / "alias" / "access" / "access.db"):
                pass

    def test_an_absent_productive_store_is_store_missing_and_never_created(self, tmp_path, monkeypatch):
        state = tmp_path / "prod-state"
        (state / "access").mkdir(parents=True)
        mark_state_root(state)
        _production(tmp_path, monkeypatch, state)
        before = _entries(state)
        with pytest.raises(state_root.MarkedStoreMissing) as exc:
            with _sqlite_conn.connect(state / "access" / "access.db"):
                pass
        assert exc.value.code == "STORE_MISSING"
        assert "restore --db access --snapshot <path>" in exc.value.detail
        assert "migrate up" not in exc.value.detail
        assert _entries(state) == before

    def test_production_code_reads_and_writes_its_own_store(self, tmp_path, monkeypatch):
        state = tmp_path / "prod-state"
        db = state / "access" / "access.db"
        db.parent.mkdir(parents=True)
        apply_access_migrations(db)
        mark_state_root(state)
        _production(tmp_path, monkeypatch, state)
        store = SQLiteSessionRequestStore(db)
        store.upsert(client_id="c", source_ip="127.0.0.1", scopes=["read"], reason="r")
        assert store.get("c") is not None

    @pytest.mark.parametrize("offset", [-1, 1], ids=["older", "newer"])
    def test_a_foreign_schema_refuses_reads_and_writes(self, tmp_path, offset):
        db = tmp_path / "access.db"
        if offset < 0:
            MigrationRunner(db, DEFAULT_DB_REGISTRY["access"].migrations_dir).migrate_up(
                target=_expected() - 1)
        else:
            apply_access_migrations(db)
            _set_version(db, _expected() + 1)
        before = db.read_bytes()
        store = SQLiteSessionStore(db)
        with pytest.raises(_sqlite_conn.AccessSchemaMismatch) as exc:
            store.list_active()
        assert exc.value.code == "SCHEMA_VERSION_MISMATCH"
        assert exc.value.applied == _expected() + offset
        with pytest.raises(_sqlite_conn.AccessSchemaMismatch):
            store.delete_all_sessions()
        assert db.read_bytes() == before

    def test_a_write_checks_the_schema_inside_its_immediate_transaction(self, tmp_path, monkeypatch):
        db = tmp_path / "access.db"
        apply_access_migrations(db)
        seen = []
        real = _sqlite_conn._AccessConnection.require_schema

        def recording(conn):
            seen.append(conn.in_transaction)
            return real(conn)

        monkeypatch.setattr(_sqlite_conn._AccessConnection, "require_schema", recording)
        SQLiteSessionStore(db).delete_all_sessions()
        assert seen == [False, True]

    def test_an_autocommit_write_runs_in_a_local_transaction(self, tmp_path):
        db = tmp_path / "access.db"
        apply_access_migrations(db)
        with _sqlite_conn.access_connection(db, isolation_level=None) as conn:
            conn.execute("DELETE FROM sessions")
            assert conn.in_transaction
        with _sqlite_conn.access_connection(db, isolation_level=None) as conn:
            assert not conn.in_transaction
