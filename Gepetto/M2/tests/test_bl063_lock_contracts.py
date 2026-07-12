# ---
# Header_Standard: "V1.4"
# Title: "BL-063 AP-1 characterization locks (result-GET boundary)"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl063LockContracts"
# FilePath: "Gepetto/M2/tests/test_bl063_lock_contracts.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "2 - Stabilizing"
# Status: "Active"
# Summary: >
#   Freezes two BL-063 protected contracts at the M2 result-GET boundary BEFORE
#   AP-3 adds correlation validation: (3) anti-IDOR byte-identity of the 'unknown'
#   response at the SERIALIZED level (absent row vs foreign-slot row produce the
#   same wire bytes, not merely equal dicts), and (5) legacy corr-<12hex> rows
#   (inserted directly via the store) remain retrievable by exact value through
#   the result-GET path today, with no format rejection. Contracts 1/2/4 are
#   already locked elsewhere (see BL-063 concept D15 map); not duplicated here.
# DocID: "bl063-ap1-test-lock-contracts-001"
# Visibility: "Visible"
# ---

"""BL-063 characterization locks — result-GET anti-IDOR bytes + legacy exact-read."""

import re

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import service
from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from Gepetto.M2.service import execute_result_status

_LEGACY_RE = re.compile(r"corr-[0-9a-f]{12}")


@pytest.fixture
def capture(tmp_path, monkeypatch):
    """Result store over a fresh migrated access.db, wired into the service via patch."""
    db = tmp_path / "access.db"
    apply_access_migrations(db)
    store = SQLiteResultStore(db)
    monkeypatch.setattr(service, "_get_result_store", lambda: store)
    return store


def _wire_bytes(dto) -> bytes:
    """The exact response-body bytes FastAPI emits for a response_model return.

    Mirrors the framework path (jsonable_encoder -> JSONResponse) so the
    comparison is byte-identity on the wire, not dict-equality after parsing.
    """
    return JSONResponse(content=jsonable_encoder(dto)).body


async def test_bl063_lock_antiidor_byte_identity_absent_vs_foreign(capture):
    """Absent row and foreign-slot row produce byte-identical result-GET responses.

    Locks the anti-IDOR collapse as a SERIALIZED-response property (concept D15/D10):
    a foreign-slot poll must be indistinguishable from an absent one down to the
    emitted bytes — not merely equal parsed dicts.
    """
    capture.complete("internal_2", "b1111111-1111-4111-8111-111111111111", '{"content": "x"}', kind="chat")

    absent = await execute_result_status("b2222222-2222-4222-8222-222222222222", client_slot="internal_2")
    foreign = await execute_result_status("b1111111-1111-4111-8111-111111111111", client_slot="internal_9")

    assert absent.status == "unknown" and absent.result is None
    assert foreign.status == "unknown" and foreign.result is None
    assert _wire_bytes(absent) == _wire_bytes(foreign)   # byte-identity, not dict-equality


async def test_bl063_lock_legacy_corr_exact_read_via_result_get(capture):
    """A legacy corr-<12hex> row is retrievable via result-GET by exact value today.

    The row is inserted directly through the store (never via /execute — that would
    make it a client-supplied value, not a mint). Freezes that the result-GET path
    performs exact lookup with NO format rejection before AP-3 introduces validation.
    """
    legacy_id = "corr-0123456789ab"
    assert _LEGACY_RE.fullmatch(legacy_id)   # the format AP-3 will special-case

    capture.complete("internal_2", legacy_id, '{"content": "legacy"}', kind="chat")

    dto = await execute_result_status(legacy_id, client_slot="internal_2")

    assert dto.status == "completed"
    assert dto.result == {"content": "legacy"}   # exact-read, no rejection, no reformat
