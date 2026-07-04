# ---
# Header_Standard: "V1.4"
# Title: "S1 Identity Resolver Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.FileService.Tests"
# FilePath: "Gepetto/EC/file_service/tests/test_identity_resolver.py"
# Layer: "Presentation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for the BL-062 AP-4 identity resolver: every IdentityFailure
#   class + RESOLVED, IP exact/CIDR matching, external process_anchor equality,
#   kind-consistency (external on ip_allowlist -> KIND_MISMATCH), the Layer-1
#   ip_allowlisted union, and fail-closed defaults. Behavior-neutral commit 1.
# DocID: "bca6510a130000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.EC.FileService.IdentityResolver"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.MK.Governance.Tooling"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``Gepetto.EC.file_service.identity_resolver``."""
from __future__ import annotations

import pytest

from Gepetto.EC.file_service.identity_resolver import (
    ip_allowlisted,
    resolve_identity,
)
from Gepetto.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    IdentityFailure,
    Outcome,
    ResolvedFrom,
)
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.testing import (
    provision_test_governance_db,
    seed_unbound_client_for_resolver_test,
)
from Gepetto.MK.governance.tooling import GovernanceTooling


@pytest.fixture
def env(tmp_path):
    # BL-088 AP-2a: bootstrap-only base (internal_0, unbound) + the roster this
    # suite drives, each left ACTIVE-but-UNBOUND so the MISSING_BINDING /
    # empty-union negatives hold and the tests set their own bindings by hand.
    # (create_client cannot make an unbound client; this is the AP-2a-locked
    # edge-state fallback, scoped to resolver negatives.)
    db = provision_test_governance_db(tmp_path)
    for cid in ("internal_1", "internal_2", "internal_3", "external_1"):
        seed_unbound_client_for_resolver_test(db, cid)
    return db, GovernanceTooling(db), MKStore(db)


def _ip(v):
    return BindingSpec(BindingKind.IP_ALLOWLIST, v)


def _anchor(v):
    return BindingSpec(BindingKind.PROCESS_ANCHOR, v)


def _resolve_ip(store, cid, ip):
    return resolve_identity(
        store, client_id=cid, presented_value=ip,
        resolved_from=ResolvedFrom.HEADER_IP,
    )


def _resolve_anchor(store, cid, anchor):
    return resolve_identity(
        store, client_id=cid, presented_value=anchor,
        resolved_from=ResolvedFrom.PROCESS_ENV,
    )


class TestInternalIpPath:
    def test_exact_ip_resolves(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1"), _ip("192.168.50.197")], actor="op")
        r = _resolve_ip(store, "internal_2", "192.168.50.197")
        assert r.outcome is Outcome.RESOLVED
        assert r.failure is None
        assert r.binding_kind is BindingKind.IP_ALLOWLIST

    def test_cidr_containment_resolves(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_1", [_ip("192.168.50.0/24")], actor="op")
        assert _resolve_ip(store, "internal_1", "192.168.50.99").outcome is Outcome.RESOLVED

    def test_wrong_ip_is_binding_mismatch(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1")], actor="op")
        r = _resolve_ip(store, "internal_2", "10.0.0.1")
        assert r.failure is IdentityFailure.BINDING_MISMATCH

    def test_no_bindings_is_missing_binding(self, env):
        db, tooling, store = env  # internal_0 seeded with no bindings
        r = _resolve_ip(store, "internal_0", "127.0.0.1")
        assert r.failure is IdentityFailure.MISSING_BINDING


class TestExternalAnchorPath:
    def test_matching_anchor_resolves(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("claude-desktop-01")], actor="op")
        r = _resolve_anchor(store, "external_1", "claude-desktop-01")
        assert r.outcome is Outcome.RESOLVED
        assert r.binding_kind is BindingKind.PROCESS_ANCHOR

    def test_wrong_anchor_is_binding_mismatch(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("claude-desktop-01")], actor="op")
        assert _resolve_anchor(store, "external_1", "wrong").failure is \
            IdentityFailure.BINDING_MISMATCH

    def test_empty_anchor_never_matches(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("x")], actor="op")
        assert _resolve_anchor(store, "external_1", "").failure is \
            IdentityFailure.BINDING_MISMATCH

    def test_external_on_ip_allowlist_is_kind_mismatch(self, env):
        """Transitional external still carrying ip_allowlist (pre-migration) ->
        KIND_MISMATCH: kind-consistency is enforced at the resolver."""
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_ip("::1")], actor="op")
        r = _resolve_anchor(store, "external_1", "anything")
        assert r.failure is IdentityFailure.KIND_MISMATCH


class TestLifecycleAndIdentity:
    def test_unknown_client(self, env):
        _, _, store = env
        assert _resolve_ip(store, "internal_9", "127.0.0.1").failure is \
            IdentityFailure.UNKNOWN_CLIENT

    def test_malformed_client_id(self, env):
        _, _, store = env
        assert _resolve_ip(store, "BOGUS", "127.0.0.1").failure is \
            IdentityFailure.INVALID_CLIENT_ID_FORMAT

    def test_inactive_client(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_3", [_ip("127.0.0.1")], actor="op")
        tooling.deactivate_client("internal_3", actor="op")
        assert _resolve_ip(store, "internal_3", "127.0.0.1").failure is \
            IdentityFailure.INACTIVE_CLIENT

    def test_internal_on_wrong_kind_is_kind_mismatch(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_anchor("some-anchor")], actor="op")
        assert _resolve_ip(store, "internal_2", "127.0.0.1").failure is \
            IdentityFailure.KIND_MISMATCH


class TestLayer1Allowlist:
    def test_ip_in_union_passes(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1"), _ip("192.168.50.197")], actor="op")
        assert ip_allowlisted(store, "127.0.0.1") is True
        assert ip_allowlisted(store, "192.168.50.197") is True

    def test_cidr_union_contains(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_1", [_ip("10.1.0.0/16")], actor="op")
        assert ip_allowlisted(store, "10.1.2.3") is True

    def test_unbound_ip_denied(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1")], actor="op")
        assert ip_allowlisted(store, "8.8.8.8") is False

    def test_empty_bindings_denies_all(self, env):
        _, _, store = env  # no bindings anywhere
        assert ip_allowlisted(store, "127.0.0.1") is False

    def test_process_anchor_not_counted_as_ip(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("anchor")], actor="op")
        assert ip_allowlisted(store, "127.0.0.1") is False

    def test_garbage_ip_denied(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1")], actor="op")
        assert ip_allowlisted(store, "not-an-ip") is False


class TestListAllActiveBindings:
    def test_spans_clients_active_only(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1")], actor="op")
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("a")], actor="op")
        vals = {(b.client_id, b.binding_value) for b in store.list_all_active_bindings()}
        assert ("internal_2", "127.0.0.1") in vals
        assert ("external_1", "a") in vals
        assert all(b.status == "active" for b in store.list_all_active_bindings())
