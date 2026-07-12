# ---
# Header_Standard: "V1.4"
# Title: "BL-063 AP-4 downstream correlation contract propagation"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl063Ap4DownstreamContract"
# FilePath: "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Pins the S2-hop contract on M2's dispatch path: normalize_s2_response no
#   longer silently repairs correlation — a non-canonical dispatched id raises
#   CorrelationContractError, a downstream response echoing a different id is
#   logged while the original stays authoritative, and a breach raised on the
#   dispatch path traverses the capture hooks so the result row goes to error
#   (completed), never eternal pending — under the ORIGINAL correlation.
# DocID: "bl063-ap4-test-downstream-contract-001"
# Visibility: "Visible"
# ---

"""BL-063 AP-4 — S2-hop validation, response-mismatch logging, breach capture."""

import json
from unittest.mock import patch

import pytest

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import service
from Gepetto.M2.correlation_contract import CorrelationContractError
from Gepetto.M2.flow.execution_router import normalize_s2_response
from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from Gepetto.M2.service import ExecuteRequest, execute

CANON = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


# --------------------------------------------------------------------------
# normalize_s2_response — no silent repair
# --------------------------------------------------------------------------

def test_normalize_raises_on_noncanonical_dispatched():
    with pytest.raises(CorrelationContractError):
        normalize_s2_response({"content": "x"}, "ollama", "corr-nope")


def test_normalize_stamps_original_on_error_passthrough():
    raw = {"error": "s2_error", "detail": "HTTP 503"}
    out = normalize_s2_response(raw, "ollama", CANON)
    assert out["correlation_id"] == CANON      # original stamped (was setdefault)


def test_normalize_response_mismatch_logged_original_preserved(caplog):
    # A downstream response echoing a different correlation is logged as an
    # internal contract failure; the original stays authoritative (no overwrite).
    raw = {"error": "s2_error", "detail": "x", "correlation_id": OTHER}
    with caplog.at_level("ERROR"):
        out = normalize_s2_response(raw, "ollama", CANON)
    assert out["correlation_id"] == CANON
    assert any("downstream correlation mismatch" in r.message for r in caplog.records)


# --------------------------------------------------------------------------
# Breach capture (LOAD-BEARING): dispatch-path breach -> row error, not pending
# --------------------------------------------------------------------------

@pytest.fixture
def wired(tmp_path, monkeypatch):
    db = tmp_path / "access.db"
    apply_access_migrations(db)
    store = SQLiteResultStore(db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
    service.app.state.s2_base_url = "http://fake-s2:8000"
    service.app.state.s5_base_url = "http://fake-s5:8300"
    service.app.state.worker_policy = {}
    service.app.state.worker_instructions = None
    return store


async def test_s2_breach_traverses_capture_row_error_not_pending(wired):
    """A CorrelationContractError raised on the dispatch path (after arm) is
    captured: the row goes completed/error under the ORIGINAL id, not pending."""
    req = ExecuteRequest(message="hi", runtime="ollama", model_id="qwen2.5:32b",
                         correlation_id=CANON, client_slot="internal_2")

    async def _fwd(**kw):
        return {"content": "hi", "model": "m", "tokens": {}}

    def _breach(*a, **k):
        raise CorrelationContractError("simulated downstream breach")

    with patch.object(service, "forward_to_s2_ollama", _fwd), \
         patch.object(service, "normalize_s2_response", _breach):
        with pytest.raises(CorrelationContractError):
            await execute(req)

    row = wired.get("internal_2", CANON)
    assert row is not None
    assert row.status == "completed"                       # NOT eternal pending
    assert json.loads(row.payload_json)["error"] == "internal_error"
    assert row.correlation_id == CANON                     # original authoritative
