# ---
# Header_Standard: "V1.4"
# Title: "BL-063 AP-3 hard execute/result correlation contract"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl063Ap3CorrelationContract"
# FilePath: "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Pins the hard-reject correlation contract on both M2 boundaries: /execute
#   requires a canonical UUIDv4 body id (missing -> CORRELATION_REQUIRED,
#   non-canonical incl. legacy -> CORRELATION_INVALID, stray header != body ->
#   CORRELATION_MISMATCH, equal header proceeds), rejects fire before the
#   pending row is armed, and both endpoints echo X-Correlation-Id. result-GET
#   validates the path id (canonical proceeds, anything else incl. the retired
#   legacy corr-<12hex> -> CORRELATION_INVALID). Plus correlation_contract.validate
#   units. Legacy-tolerance assertions were inverted at AP-7 (retirement).
# DocID: "bl063-ap3-test-correlation-contract-001"
# Visibility: "Visible"
# ---

"""BL-063 AP-3 — hard execute/result correlation contract + validate units."""

import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import service
from Gepetto.M2.correlation_contract import CorrelationFormat, validate
from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from Gepetto.M2.service import app

CANON = "11111111-1111-4111-8111-111111111111"
CANON2 = "22222222-2222-4222-8222-222222222222"
LEGACY = "corr-0123456789ab"


# --------------------------------------------------------------------------
# correlation_contract.validate — classification units
# --------------------------------------------------------------------------

def test_validate_canonical():
    assert validate(CANON) is CorrelationFormat.CANONICAL


def test_validate_legacy_is_invalid():
    # AP-7 retired the legacy class: corr-<12hex> now classifies as INVALID.
    assert validate(LEGACY) is CorrelationFormat.INVALID


def test_validate_uppercase_is_invalid():
    # A single generation point emits lowercase; uppercase is a broken contract,
    # never normalized (use a letter-bearing id so case actually differs).
    lower = "abcdef01-1111-4111-8111-abcdefabcdef"
    assert validate(lower) is CorrelationFormat.CANONICAL
    assert validate(lower.upper()) is CorrelationFormat.INVALID


def test_validate_empty_is_invalid():
    assert validate("") is CorrelationFormat.INVALID


def test_validate_garbage_is_invalid():
    assert validate("corr-nope") is CorrelationFormat.INVALID
    assert validate("not-a-uuid") is CorrelationFormat.INVALID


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
    return SimpleNamespace(client=TestClient(app), store=store)


def _body(cid):
    return {"message": "hi", "runtime": "ollama", "model_id": "qwen2.5:32b",
            "correlation_id": cid}


def _rowcount(store) -> int:
    with sqlite3.connect(store.db_file) as conn:
        return conn.execute("SELECT COUNT(*) FROM execution_results").fetchone()[0]


# --------------------------------------------------------------------------
# /execute — hard reject posture
# --------------------------------------------------------------------------

def test_execute_missing_is_required(wired):
    resp = wired.client.post("/execute", json={
        "message": "hi", "runtime": "ollama", "model_id": "qwen2.5:32b",
    })
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_REQUIRED"


def test_execute_noncanonical_is_invalid(wired):
    resp = wired.client.post("/execute", json=_body("corr-nope"))
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_INVALID"


def test_execute_legacy_is_invalid(wired):
    # corr-<12hex> is non-canonical: rejected at /execute (and, post-AP-7, everywhere).
    resp = wired.client.post("/execute", json=_body(LEGACY))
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

def test_result_get_invalid_returns_400(wired):
    resp = wired.client.get("/ui/execute/result/corr-nope",
                            params={"client_slot": "internal_2"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_INVALID"


def test_result_get_legacy_is_invalid(wired):
    # AP-7 retired the result-GET legacy exact-read branch: a corr-<12hex> id is
    # now a hard 400, even with a matching row planted in the store.
    wired.store.complete("internal_2", LEGACY, '{"content": "legacy"}', kind="chat")
    resp = wired.client.get(f"/ui/execute/result/{LEGACY}",
                            params={"client_slot": "internal_2"})
    assert resp.status_code == 400
    assert resp.json()["error"] == "CORRELATION_INVALID"


def test_result_get_canonical_echo_header(wired):
    wired.store.complete("internal_2", CANON, '{"content": "x"}', kind="chat")
    resp = wired.client.get(f"/ui/execute/result/{CANON}",
                            params={"client_slot": "internal_2"})
    assert resp.status_code == 200
    assert resp.headers["x-correlation-id"] == CANON
