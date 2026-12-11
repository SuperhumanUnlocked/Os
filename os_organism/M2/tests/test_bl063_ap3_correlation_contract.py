"""Hard execute/result correlation contract + validate units."""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2 import service
from os_organism.M2.correlation_contract import CorrelationFormat, validate
from os_organism.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from os_organism.M2.service import ExecuteRequest, app

pytestmark = [
    pytest.mark.os_organism_proof("m2.correlation.oracle"),
    pytest.mark.os_organism_proof("m2.execute_dto.wiring"),
    pytest.mark.os_organism_proof("m2.result_store_durability.wiring"),
]

CANON = "11111111-1111-4111-8111-111111111111"
CANON2 = "22222222-2222-4222-8222-222222222222"
LEGACY = "corr-0123456789ab"


# --------------------------------------------------------------------------
# correlation_contract.validate — classification units
# --------------------------------------------------------------------------

# A single generation point emits lowercase; uppercase is a broken contract,
# never normalized (use a letter-bearing id so case actually differs).
_LOWER = "abcdef01-1111-4111-8111-abcdefabcdef"


@pytest.mark.parametrize("cases", [
    [(CANON, CorrelationFormat.CANONICAL)],
    # corr-<12hex> classifies as INVALID: there is no legacy class.
    [(LEGACY, CorrelationFormat.INVALID)],
    [(_LOWER, CorrelationFormat.CANONICAL), (_LOWER.upper(), CorrelationFormat.INVALID)],
    [("", CorrelationFormat.INVALID)],
    [("corr-nope", CorrelationFormat.INVALID), ("not-a-uuid", CorrelationFormat.INVALID)],
    # Well-formed UUIDs of another version (1, 7) are not the v4 contract.
    [("11111111-1111-1111-8111-111111111111", CorrelationFormat.INVALID),
     ("11111111-1111-7111-8111-111111111111", CorrelationFormat.INVALID)],
], ids=["validate_canonical", "validate_legacy_is_invalid", "validate_uppercase_is_invalid",
        "validate_empty_is_invalid", "validate_garbage_is_invalid",
        "validate_non_v4_version_is_invalid"])
def test_validate_uppercase_is_invalid(cases):
    for value, expected in cases:
        assert validate(value) is expected


# --------------------------------------------------------------------------
# Fixture: TestClient over the real app with an ollama forward stub + store
# --------------------------------------------------------------------------

@pytest.fixture
def wired(tmp_path, monkeypatch):
    db = tmp_path / "access.db"
    apply_access_migrations(db)
    store = SQLiteResultStore(db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
    app.state.s2_base_url = "http://fake-s2:8000"
    app.state.s5_base_url = "http://fake-s5:8300"
    app.state.worker_policy = {}
    app.state.worker_instructions = None

    async def _fake_ollama(**kwargs):
        return {"content": "hi", "model": "qwen2.5:32b", "tokens": {}}

    monkeypatch.setattr(service, "forward_to_s2_ollama", _fake_ollama)
    return SimpleNamespace(client=TestClient(app, base_url="http://127.0.0.1"), store=store)


def _body(cid):
    return {"message": "hi", "runtime": "ollama", "model_id": "qwen2.5:32b",
            "correlation_id": cid}


def _rowcount(store) -> int:
    with closing(sqlite3.connect(store.db_file)) as conn, conn:
        return conn.execute("SELECT COUNT(*) FROM execution_results").fetchone()[0]


# --------------------------------------------------------------------------
# /execute — hard reject posture
# --------------------------------------------------------------------------

def test_execute_missing_is_required(wired):
    # The body field defaults to empty; a missing id is a hard reject, never a
    # silent server-side mint.
    assert ExecuteRequest(message="hi", runtime="ollama",
                          model_id="qwen2.5:32b").correlation_id == ""
    resp = wired.client.post("/execute", json={
        "message": "hi", "runtime": "ollama", "model_id": "qwen2.5:32b",
    })
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_REQUIRED"


# corr-<12hex> is non-canonical: rejected at /execute like any other garbage.
@pytest.mark.parametrize("cid", ["corr-nope", LEGACY],
                         ids=["execute_noncanonical_is_invalid", "execute_legacy_is_invalid"])
def test_execute_noncanonical_is_invalid(wired, cid):
    resp = wired.client.post("/execute", json=_body(cid))
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_INVALID"


def test_execute_stray_header_mismatch(wired):
    resp = wired.client.post("/execute", json=_body(CANON),
                             headers={"X-Correlation-Id": CANON2})
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_MISMATCH"


def test_execute_header_equals_body_proceeds(wired):
    resp = wired.client.post("/execute", json=_body(CANON),
                             headers={"X-Correlation-Id": CANON})
    assert resp.status_code == 200
    assert resp.headers["x-correlation-id"] == CANON       # echo


def test_execute_echo_and_body_on_success(wired):
    # The body field is a plain string: a canonical id is accepted verbatim.
    assert ExecuteRequest(**_body(CANON)).correlation_id == CANON
    resp = wired.client.post("/execute", json=_body(CANON))
    assert resp.status_code == 200
    assert resp.headers["x-correlation-id"] == CANON       # response mirror
    assert resp.json()["correlation_id"] == CANON          # DTO field unchanged


def test_execute_reject_fires_before_arm(wired):
    # A rejected request must leave NO store row (validation precedes arm).
    resp = wired.client.post("/execute", json=_body("corr-nope"))
    assert resp.status_code == 400
    assert _rowcount(wired.store) == 0


# --------------------------------------------------------------------------
# result-GET — path-id validation + legacy branch + echo
# --------------------------------------------------------------------------

# There is no result-GET legacy exact-read branch: a corr-<12hex> id is a hard
# 400, even with a matching row planted in the store.
@pytest.mark.parametrize(("cid", "plant"), [("corr-nope", False), (LEGACY, True)],
                         ids=["result_get_invalid_returns_400", "result_get_legacy_is_invalid"])
def test_result_get_invalid_returns_400(wired, cid, plant):
    if plant:
        wired.store.complete("internal_2", cid, '{"content": "legacy"}', kind="chat")
    resp = wired.client.get(f"/ui/execute/result/{cid}",
                            params={"client_slot": "internal_2"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_INVALID"


def test_result_get_canonical_echo_header(wired):
    wired.store.complete("internal_2", CANON, '{"content": "x"}', kind="chat")
    resp = wired.client.get(f"/ui/execute/result/{CANON}",
                            params={"client_slot": "internal_2"})
    assert resp.status_code == 200
    assert resp.headers["x-correlation-id"] == CANON
