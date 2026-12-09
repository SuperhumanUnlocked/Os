"""BL-063 result-GET locks — anti-IDOR bytes + AP-7 legacy retirement."""

import json
import re

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from os_organism.EC.file_service.test_support import apply_access_migrations
from os_organism.M2 import service
from os_organism.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from os_organism.M2.service import execute_result_status

pytestmark = pytest.mark.os_organism_proof("m2.result_store_durability.oracle")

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
    assert absent.created_at is None                     # no row -> no created_at
    assert _wire_bytes(absent) == _wire_bytes(foreign)   # byte-identity, not dict-equality


async def test_bl063_ap7_legacy_retired(capture):
    """AP-7 retired the legacy read branch: a corr-<12hex> id on result-GET is a
    hard 400 CORRELATION_INVALID, not an exact-read. Inverts the AP-1 lock that
    froze the pre-retirement tolerance — the lock's purpose (a safe cutover) is
    fulfilled, so the assertion of the old behavior is replaced, not kept.

    A row is planted at that exact key first to prove validation rejects BEFORE any
    lookup: even a present legacy row is unreachable.
    """
    legacy_id = "corr-0123456789ab"
    assert _LEGACY_RE.fullmatch(legacy_id)   # still the once-tolerated shape

    capture.complete("internal_2", legacy_id, '{"content": "legacy"}', kind="chat")

    resp = await execute_result_status(legacy_id, client_slot="internal_2")

    assert isinstance(resp, JSONResponse)      # a reject, not a DTO
    assert resp.status_code == 400
    assert json.loads(resp.body)["error"] == "CORRELATION_INVALID"
