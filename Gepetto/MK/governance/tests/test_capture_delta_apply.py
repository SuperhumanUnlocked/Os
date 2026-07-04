# ---
# Header_Standard: "V1.4"
# Title: "capture_delta.apply_delta Route Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_capture_delta_apply.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   BL-062 AP-7 Find 2: unit coverage for the apply_delta ->
#   replace_active_client_bindings route. Closes the gap where the AP-3.5a
#   kind-check bug stayed pytest-green because no unit test drove apply_delta
#   (only the live rehearse caught it). Includes the external-ip_allowlist
#   transitional case that a resurrected kind-check would break.
# DocID: "bca6510a150000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Bl062Ap2.CaptureDelta"
#   - "Gepetto.MK.Governance.Store"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``capture_delta.apply_delta`` (BL-062 AP-7 Find 2)."""
from __future__ import annotations

import pytest

from Gepetto.MK.governance.bl062_ap2.capture_delta import apply_delta
from Gepetto.MK.governance.identity import BindingKind, BindingSpec
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import provision_test_governance_db
from Gepetto.MK.governance.tooling import GovernanceTooling


def _binding(cid, kind, value):
    return {
        "client_id": cid, "binding_kind": kind,
        "binding_value": value, "status": "active",
    }


def _values(store, cid):
    return {b.binding_value for b in store.list_bindings(cid, active_only=True)}


@pytest.fixture
def db(tmp_path):
    # BL-088 AP-2a: bootstrap-only base + internal_2 / external_1 via
    # create_client so apply_delta's replace_active_client_bindings route has
    # existing clients to rebind (delete+insert supersedes the dummy binding).
    return provision_test_governance_db(
        tmp_path, clients=["internal_2", "external_1"]
    )


def test_apply_delta_writes_bindings_and_workspace_root(db):
    delta = {
        "workspace_root": {"internal_2": "D:\\Lab"},
        "client_bindings": [
            _binding("internal_2", "ip_allowlist", "127.0.0.1"),
            _binding("internal_2", "ip_allowlist", "192.168.50.197"),
        ],
    }
    apply_delta(db, delta)
    store = MKStore(db)
    assert _values(store, "internal_2") == {"127.0.0.1", "192.168.50.197"}
    assert store.get_client("internal_2").workspace_root == "D:\\Lab"


def test_apply_delta_carries_external_ip_allowlist(db):
    """The transitional case: an EXTERNAL client bound by ip_allowlist. This is
    exactly what the AP-3.5a kind-check bug would have rejected on this route
    while staying pytest-green -- the regression guard Find 2 exists for."""
    delta = {
        "workspace_root": {},
        "client_bindings": [_binding("external_1", "ip_allowlist", "::1")],
    }
    apply_delta(db, delta)  # must NOT raise (writer is kind-agnostic)
    assert _values(MKStore(db), "external_1") == {"::1"}


def test_apply_delta_is_delete_plus_insert(db):
    """Proves the route goes through replace_active_client_bindings (delete+
    insert), not an additive raw INSERT: a pre-existing binding is superseded."""
    GovernanceTooling(db).replace_active_client_bindings(
        "internal_2", [BindingSpec(BindingKind.IP_ALLOWLIST, "10.9.9.9")],
        actor="pre",
    )
    delta = {
        "workspace_root": {},
        "client_bindings": [_binding("internal_2", "ip_allowlist", "127.0.0.1")],
    }
    apply_delta(db, delta)
    # 10.9.9.9 is gone (replaced), only the delta's binding remains.
    assert _values(MKStore(db), "internal_2") == {"127.0.0.1"}


def test_apply_delta_idempotent(db):
    delta = {
        "workspace_root": {"internal_2": "D:\\Lab"},
        "client_bindings": [
            _binding("internal_2", "ip_allowlist", "127.0.0.1"),
            _binding("external_1", "ip_allowlist", "::1"),
        ],
    }
    apply_delta(db, delta)
    apply_delta(db, delta)  # second run: no drift
    store = MKStore(db)
    assert _values(store, "internal_2") == {"127.0.0.1"}
    assert _values(store, "external_1") == {"::1"}


def test_apply_delta_rejects_unknown_binding_kind(db):
    delta = {
        "workspace_root": {},
        "client_bindings": [_binding("internal_2", "signed_token", "x")],
    }
    with pytest.raises(ValueError, match="unknown binding_kind"):
        apply_delta(db, delta)
