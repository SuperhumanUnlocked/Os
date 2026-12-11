"""M2 caller gate: resolution, typed 403s, gate-first ordering.

Tests marked `tier_b` protect shape/format only; T1/T2 plans deselect them, so they
run only at T3 or in a manual run.
"""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2 import caller_gate, service
from os_organism.M2.caller_gate import (
    CALLER_BINDING_MISMATCH,
    CALLER_GATE_NO_TRANSPORT,
    CALLER_GATE_STORE_UNAVAILABLE,
    SLOT_UNKNOWN,
    GateError,
    resolve,
)
from os_organism.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from os_organism.M2.identity.stores._sqlite_conn import AccessSchemaMismatch
from os_organism.M2.service import ExecuteRequest, execute, execute_result_status
from os_organism.MK.governance.testing import make_test_governance_db
from os_organism.persistence import state_root
from os_organism.persistence.tests.test_state_root import (
    active_release,
    mark_state_root,
)

pytestmark = [
    pytest.mark.os_organism_proof("m2.caller_gate.oracle"),
    pytest.mark.os_organism_proof("m2.result_store_durability.wiring"),
]

# Called qualified as caller_gate.test_transport — a bare `test_transport` import
# would be collected by pytest as a test (name starts with test_).
make_transport = caller_gate.test_transport

CANON = "11111111-1111-4111-8111-111111111111"


class _FakeMK:
    """In-memory MK store. roster: slot -> (status, [(kind, value, binding_status)])."""

    def __init__(self, roster):
        self._roster = roster

    def get_client(self, slot):
        if slot in self._roster:
            return SimpleNamespace(client_id=slot, status=self._roster[slot][0],
                                   client_kind="internal")
        return None

    def list_bindings(self, slot, active_only=False):
        rows = self._roster.get(slot, (None, []))[1]
        out = [SimpleNamespace(client_id=slot, binding_kind=k, binding_value=v, status=s)
               for (k, v, s) in rows]
        return [b for b in out if b.status == "active"] if active_only else out


def _use_store(monkeypatch, roster):
    monkeypatch.setattr(caller_gate, "_get_mk_store", lambda: _FakeMK(roster))


_INTERNAL_2 = {"internal_2": ("active", [("ip_allowlist", "127.0.0.1", "active")])}


# --------------------------------------------------------------------------
# resolve() — RESOLVED paths
# --------------------------------------------------------------------------

def test_resolved_direct_peer(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    resolve("internal_2", make_transport(host="127.0.0.1"))   # no raise


def test_resolved_via_trusted_proxy_last_xff(monkeypatch):
    _use_store(monkeypatch, {"internal_2": ("active", [("ip_allowlist", "5.6.7.8", "active")])})
    monkeypatch.setattr(caller_gate, "_trusted_proxy_peer", lambda: "10.0.0.1")
    # Peer is the trusted proxy; the LAST XFF entry (proxy-appended) wins.
    resolve("internal_2", make_transport(host="10.0.0.1", xff="1.2.3.4, 5.6.7.8"))


def test_forged_xff_prefix_ignored(monkeypatch):
    _use_store(monkeypatch, {"internal_2": ("active", [("ip_allowlist", "5.6.7.8", "active")])})
    monkeypatch.setattr(caller_gate, "_trusted_proxy_peer", lambda: "10.0.0.1")
    # Attacker forges an allowlisted IP as a PREFIX; only the appended last entry
    # is authoritative -> not resolved.
    with pytest.raises(GateError) as ei:
        resolve("internal_2", make_transport(host="10.0.0.1", xff="5.6.7.8, 9.9.9.9"))
    assert ei.value.code == CALLER_BINDING_MISMATCH


# --------------------------------------------------------------------------
# resolve() — typed 403s
# --------------------------------------------------------------------------

def test_no_transport_is_failclosed(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    with pytest.raises(GateError) as ei:
        resolve("internal_2", None)
    assert ei.value.code == CALLER_GATE_NO_TRANSPORT
    assert ei.value.status_code == 403


@pytest.mark.parametrize(("roster", "slot", "host", "code"), [
    (_INTERNAL_2, "internal_9", "127.0.0.1", SLOT_UNKNOWN),
    ({"internal_2": ("inactive", [("ip_allowlist", "127.0.0.1", "active")])},
     "internal_2", "127.0.0.1", SLOT_UNKNOWN),
    # Externals carry a process_anchor binding, never an ip_allowlist -> never on
    # this rail.
    ({"external_1": ("active", [("process_anchor", "claude-01", "active")])},
     "external_1", "127.0.0.1", SLOT_UNKNOWN),
    (_INTERNAL_2, "internal_2", "8.8.8.8", CALLER_BINDING_MISMATCH),
], ids=["unknown_slot", "inactive_slot", "external_slot_no_ip_binding", "binding_mismatch"])
def test_inactive_slot(monkeypatch, roster, slot, host, code):
    _use_store(monkeypatch, roster)
    with pytest.raises(GateError) as ei:
        resolve(slot, make_transport(host=host))
    assert ei.value.code == code


def test_store_unavailable_distinct_marker(monkeypatch):
    def _boom():
        raise sqlite3.OperationalError("db down")
    monkeypatch.setattr(caller_gate, "_get_mk_store", _boom)
    with pytest.raises(GateError) as ei:
        resolve("internal_2", make_transport(host="127.0.0.1"))
    assert ei.value.code == CALLER_GATE_STORE_UNAVAILABLE


# --------------------------------------------------------------------------
# Integration — real gate on the endpoints (opt out of the conftest bypass)
# --------------------------------------------------------------------------

@pytest.mark.real_caller_gate
async def test_gate_403_fires_before_correlation_400(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    # Unknown slot AND a malformed correlation: the gate must win (403), not the
    # correlation validator (400).
    req = ExecuteRequest(message="hi", runtime="ollama", model_id="m",
                         correlation_id="corr-nope", client_slot="internal_9")
    resp = await execute(req, request=make_transport(host="127.0.0.1"))
    assert resp.status_code == 403
    assert json.loads(resp.body)["error"] == SLOT_UNKNOWN


@pytest.mark.real_caller_gate
async def test_gate_reject_before_result_store_access(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    result_store = MagicMock()
    monkeypatch.setattr(service, "_get_result_store", lambda: result_store)
    req = ExecuteRequest(message="hi", runtime="ollama", model_id="m",
                         correlation_id=CANON, client_slot="internal_9")
    resp = await execute(req, request=make_transport(host="127.0.0.1"))
    assert resp.status_code == 403
    result_store.upsert_pending.assert_not_called()          # no store row on gate reject


@pytest.mark.real_caller_gate
async def test_gate_pass_preserves_antiidor_unknown_collapse(tmp_path, monkeypatch):
    # Two slots both gate-resolve at the same origin (per §3.5: a rail-authed
    # caller may assert slot B; anti-IDOR stays a STORE property).
    roster = {
        "internal_2": ("active", [("ip_allowlist", "127.0.0.1", "active")]),
        "internal_3": ("active", [("ip_allowlist", "127.0.0.1", "active")]),
    }
    _use_store(monkeypatch, roster)
    db = tmp_path / "access.db"
    apply_access_migrations(db)
    store = SQLiteResultStore(db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
    store.complete("internal_2", CANON, '{"content": "x"}', kind="chat")

    transport = make_transport(host="127.0.0.1")
    absent = await execute_result_status(
        "22222222-2222-4222-8222-222222222222", client_slot="internal_2", request=transport)
    foreign = await execute_result_status(
        CANON, client_slot="internal_3", request=transport)   # foreign slot, also gate-resolves
    # Gate passes for both; store-level collapse is unchanged.
    assert absent.status == "unknown" and absent.result is None
    assert foreign.status == "unknown" and foreign.result is None
    assert absent.model_dump() == foreign.model_dump()


# --------------------------------------------------------------------------
# Productive-authority refusals: one typed 503, never a 403, never swallowed
# --------------------------------------------------------------------------

_REAL_GET_RESULT_STORE = service._get_result_store


def _mark(root):
    mark_state_root(root)
    return root


def _production(tmp_path, monkeypatch, state):
    """This code as the active release of a scratch ProdRoot, configured for ``state``."""
    prod = tmp_path / "prod"
    active_release(prod)
    monkeypatch.setattr(state_root, "_code_root", lambda: prod / "current")
    monkeypatch.setattr(state_root, "resolve_state_root", lambda **_: state)
    assert state_root.is_production_root()


def _marked_governance(monkeypatch, root):
    (root / "governance").mkdir(parents=True)
    db = make_test_governance_db(root / "governance")
    _mark(root)
    monkeypatch.setattr(caller_gate, "_mk_store", None)
    monkeypatch.setattr(caller_gate, "_governance_db_path", lambda: db)
    return db


def _client():
    from fastapi.testclient import TestClient

    return TestClient(service.app, base_url="http://127.0.0.1")


@pytest.mark.real_caller_gate
def test_the_gate_raises_a_productive_refusal_instead_of_a_403(tmp_path, monkeypatch):
    _marked_governance(monkeypatch, tmp_path / "prod-state")
    with pytest.raises(state_root.MarkedStateRefused):
        resolve("internal_2", make_transport(host="127.0.0.1"))
    assert caller_gate._mk_store is None


@pytest.mark.real_caller_gate
def test_every_http_surface_answers_a_productive_refusal_with_one_503(tmp_path, monkeypatch):
    db = _marked_governance(monkeypatch, tmp_path / "prod-state")
    response = _client().get(f"/ui/execute/result/{CANON}", params={"client_slot": "internal_2"})
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == "NOT_PRODUCTION_ROOT"
    assert body["detail"].startswith(str(db))


@pytest.mark.real_caller_gate
def test_a_policy_refusal_is_still_a_403(monkeypatch):
    _use_store(monkeypatch, {})
    response = _client().get(f"/ui/execute/result/{CANON}", params={"client_slot": "internal_9"})
    assert response.status_code == 403
    assert response.json()["error"] == SLOT_UNKNOWN


class TestResultStoreReadiness:

    @pytest.fixture(autouse=True)
    def _real_probe(self, monkeypatch):
        monkeypatch.setattr(service, "_get_result_store", _REAL_GET_RESULT_STORE)
        monkeypatch.setattr(service, "_RESULT_CAPTURE_READY", None)

    def _at(self, monkeypatch, db):
        monkeypatch.setattr(caller_gate, "access_db_path", lambda: db)

    def test_an_unmarked_absent_store_is_not_ready_and_not_cached(self, tmp_path, monkeypatch):
        self._at(monkeypatch, tmp_path / "access.db")
        assert service._get_result_store() is None
        assert service._RESULT_CAPTURE_READY is None
        assert not (tmp_path / "access.db").exists()

    def test_a_marked_foreign_store_is_raised_and_not_cached(self, tmp_path, monkeypatch):
        db = tmp_path / "prod-state" / "access" / "access.db"
        db.parent.mkdir(parents=True)
        apply_access_migrations(db)
        _mark(tmp_path / "prod-state")
        self._at(monkeypatch, db)
        before = db.read_bytes()
        with pytest.raises(state_root.MarkedStateRefused):
            service._get_result_store()
        assert service._RESULT_CAPTURE_READY is None
        assert db.read_bytes() == before

    def test_a_missing_productive_store_is_store_missing(self, tmp_path, monkeypatch):
        state = _mark(tmp_path / "own-state")
        _production(tmp_path, monkeypatch, state)
        self._at(monkeypatch, state / "access" / "access.db")
        with pytest.raises(state_root.MarkedStoreMissing):
            service._get_result_store()
        assert not (state / "access").exists()

    def test_a_schema_mismatch_is_raised(self, tmp_path, monkeypatch):
        db = tmp_path / "access.db"
        apply_access_migrations(db)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("INSERT INTO _schema_version VALUES (999, 'x', 'newer code')")
        self._at(monkeypatch, db)
        with pytest.raises(AccessSchemaMismatch):
            service._get_result_store()
        assert service._RESULT_CAPTURE_READY is None

    def test_execute_answers_503_and_arms_nothing(self, tmp_path, monkeypatch):
        db = tmp_path / "prod-state" / "access" / "access.db"
        db.parent.mkdir(parents=True)
        apply_access_migrations(db)
        _mark(tmp_path / "prod-state")
        self._at(monkeypatch, db)
        before = db.read_bytes()
        response = _client().post("/execute", json={
            "message": "hi", "runtime": "ollama", "model_id": "m",
            "correlation_id": CANON, "client_slot": "internal_2"})
        assert response.status_code == 503
        assert response.json()["code"] == "NOT_PRODUCTION_ROOT"
        assert db.read_bytes() == before


class _Refusing:
    """A result store whose every operation raises ``error``."""

    def __init__(self, error):
        self.error = error

    def _raise(self, *_args, **_kwargs):
        raise self.error

    upsert_pending = expire_overdue = complete = get = _raise


def _missing(tmp_path):
    return state_root.MarkedStoreMissing(tmp_path / "access.db", None, "absent")


_HOOKS = [
    lambda store: service._safe_arm_pending(store, "internal_2", CANON),
    lambda store: service._safe_capture(store, "internal_2", CANON, {"text": "x"}, "chat"),
]


@pytest.mark.parametrize("hook", _HOOKS, ids=["arm-pending", "capture"])
def test_the_capture_hooks_propagate_a_productive_refusal(tmp_path, hook):
    with pytest.raises(state_root.MarkedStoreMissing):
        hook(_Refusing(_missing(tmp_path)))


@pytest.mark.parametrize("hook", _HOOKS, ids=["arm-pending", "capture"])
def test_the_capture_hooks_stay_fail_open_for_ordinary_errors(hook):
    hook(_Refusing(sqlite3.OperationalError("disk I/O error")))


def test_the_result_lookup_answers_503_not_unknown(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_get_result_store", lambda: _Refusing(_missing(tmp_path)))
    response = _client().get(f"/ui/execute/result/{CANON}", params={"client_slot": "internal_2"})
    assert response.status_code == 503
    assert response.json()["code"] == "STORE_MISSING"


def test_the_result_lookup_keeps_unknown_for_ordinary_errors(monkeypatch):
    monkeypatch.setattr(service, "_get_result_store",
                        lambda: _Refusing(sqlite3.OperationalError("disk I/O error")))
    response = _client().get(f"/ui/execute/result/{CANON}", params={"client_slot": "internal_2"})
    assert response.status_code == 200 and response.json()["status"] == "unknown"


class TestWorkerModels:

    @pytest.fixture
    def default_registry(self, tmp_path, monkeypatch):
        import sys

        from os_organism.EC.registry.store import RegistryStore

        db = tmp_path / "state" / "registry" / "registry.db"
        monkeypatch.setattr(sys.modules[RegistryStore.__module__], "_DEFAULT_DB_PATH", db)

        async def _offline(_url):
            return False

        monkeypatch.setattr(service, "check_s5_available", _offline)
        monkeypatch.setattr(service.app.state, "s5_base_url", "http://s5", raising=False)
        return db

    def test_a_marked_registry_answers_503_not_an_empty_list(self, default_registry):
        from os_organism.EC.registry.test_support import apply_registry_migrations

        apply_registry_migrations(default_registry)
        _mark(default_registry.parent.parent)
        response = _client().get("/api/worker/models")
        assert response.status_code == 503
        assert response.json()["code"] == "NOT_PRODUCTION_ROOT"

    @pytest.mark.tier_b
    def test_a_missing_dev_registry_is_still_an_empty_list(self, default_registry):
        response = _client().get("/api/worker/models")
        assert response.status_code == 200 and response.json() == []
