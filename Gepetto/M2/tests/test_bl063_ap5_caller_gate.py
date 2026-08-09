# ---
# Header_Standard: "V1.4"
# Title: "BL-063 AP-5 M2 caller gate"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.M2.Tests.Bl063Ap5CallerGate"
# FilePath: "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py"
# Layer: "Domain"
# Owner: "Mirko Kubin"
# Maturity: "1 - Emerging"
# Status: "Active"
# Summary: >
#   Pins the fail-closed caller gate: RESOLVED via direct peer and via
#   trusted-proxy last-XFF (forged prefix ignored); typed 403s for
#   SLOT_UNKNOWN (unknown/inactive/external-no-ip), CALLER_BINDING_MISMATCH,
#   CALLER_GATE_STORE_UNAVAILABLE, CALLER_GATE_NO_TRANSPORT (request None).
#   Integration (real gate): gate 403 fires before correlation 400 and before
#   any result-store access; after a gate pass the anti-IDOR unknown-collapse is
#   unchanged. These tests opt out of the conftest bypass via real_caller_gate.
# DocID: "bl063-ap5-test-caller-gate-001"
# Visibility: "Visible"
# ---

"""BL-063 AP-5 — M2 caller gate: resolution, typed 403s, gate-first ordering."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from Gepetto.EC.file_service.test_support import apply_access_migrations
from Gepetto.M2 import caller_gate, service
from Gepetto.M2.caller_gate import (
    CALLER_BINDING_MISMATCH,
    CALLER_GATE_NO_TRANSPORT,
    CALLER_GATE_STORE_UNAVAILABLE,
    SLOT_UNKNOWN,
    GateError,
    resolve,
)
from Gepetto.M2.flow.stores.sqlite_result_store import SQLiteResultStore
from Gepetto.M2.service import ExecuteRequest, execute, execute_result_status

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


def test_unknown_slot(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    with pytest.raises(GateError) as ei:
        resolve("internal_9", make_transport(host="127.0.0.1"))
    assert ei.value.code == SLOT_UNKNOWN


def test_inactive_slot(monkeypatch):
    _use_store(monkeypatch, {"internal_2": ("inactive", [("ip_allowlist", "127.0.0.1", "active")])})
    with pytest.raises(GateError) as ei:
        resolve("internal_2", make_transport(host="127.0.0.1"))
    assert ei.value.code == SLOT_UNKNOWN


def test_external_slot_no_ip_binding(monkeypatch):
    # Externals carry a process_anchor binding, never an ip_allowlist -> never on
    # this rail.
    _use_store(monkeypatch, {"external_1": ("active", [("process_anchor", "claude-01", "active")])})
    with pytest.raises(GateError) as ei:
        resolve("external_1", make_transport(host="127.0.0.1"))
    assert ei.value.code == SLOT_UNKNOWN


def test_binding_mismatch(monkeypatch):
    _use_store(monkeypatch, _INTERNAL_2)
    with pytest.raises(GateError) as ei:
        resolve("internal_2", make_transport(host="8.8.8.8"))
    assert ei.value.code == CALLER_BINDING_MISMATCH


def test_store_unavailable_distinct_marker(monkeypatch):
    def _boom():
        raise RuntimeError("db down")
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
