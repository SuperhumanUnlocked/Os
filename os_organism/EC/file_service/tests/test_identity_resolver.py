from __future__ import annotations

import pytest

from os_organism.EC.file_service.identity_resolver import (
    ip_allowlisted,
    resolve_identity,
)
from os_organism.MK.governance.identity import (
    BindingKind,
    BindingSpec,
    IdentityFailure,
    Outcome,
    ResolvedFrom,
)
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.testing import (
    provision_test_governance_db,
    seed_unbound_client_for_resolver_test,
)
from os_organism.MK.governance.tooling import GovernanceTooling

pytestmark = [
    pytest.mark.os_organism_proof("m2.displaced_s1_evidence.oracle"),
    pytest.mark.os_organism_proof("m2.identity_binding.oracle"),
]


@pytest.fixture
def env(tmp_path):
    # bootstrap-only base (internal_0, unbound) + the roster this
    # suite drives, each left ACTIVE-but-UNBOUND so the MISSING_BINDING /
    # empty-union negatives hold and the tests set their own bindings by hand.
    # (create_client cannot make an unbound client; this is the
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


class TestExternalAnchorPath:
    def test_matching_anchor_resolves(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "external_1", [_anchor("claude-desktop-01")], actor="op")
        r = _resolve_anchor(store, "external_1", "claude-desktop-01")
        assert r.outcome is Outcome.RESOLVED
        assert r.binding_kind is BindingKind.PROCESS_ANCHOR

    @pytest.mark.parametrize(
        ("cid", "bindings", "resolve", "presented", "expected"),
        [
            ("external_1", [_anchor("claude-desktop-01")], _resolve_anchor, "wrong",
             IdentityFailure.BINDING_MISMATCH),
            ("internal_2", [_ip("127.0.0.1")], _resolve_ip, "10.0.0.1",
             IdentityFailure.BINDING_MISMATCH),
            # internal_0 seeded with no bindings
            ("internal_0", None, _resolve_ip, "127.0.0.1",
             IdentityFailure.MISSING_BINDING),
            ("external_1", [_anchor("x")], _resolve_anchor, "",
             IdentityFailure.BINDING_MISMATCH),
            # Transitional external still carrying ip_allowlist (pre-migration) ->
            # KIND_MISMATCH: kind-consistency is enforced at the resolver.
            ("external_1", [_ip("::1")], _resolve_anchor, "anything",
             IdentityFailure.KIND_MISMATCH),
            ("internal_9", None, _resolve_ip, "127.0.0.1",
             IdentityFailure.UNKNOWN_CLIENT),
            ("BOGUS", None, _resolve_ip, "127.0.0.1",
             IdentityFailure.INVALID_CLIENT_ID_FORMAT),
            ("internal_2", [_anchor("some-anchor")], _resolve_ip, "127.0.0.1",
             IdentityFailure.KIND_MISMATCH),
        ],
        ids=[
            "wrong_anchor_is_binding_mismatch",
            "wrong_ip_is_binding_mismatch",
            "no_bindings_is_missing_binding",
            "empty_anchor_never_matches",
            "external_on_ip_allowlist_is_kind_mismatch",
            "unknown_client",
            "malformed_client_id",
            "internal_on_wrong_kind_is_kind_mismatch",
        ],
    )
    def test_wrong_anchor_is_binding_mismatch(
        self, env, cid, bindings, resolve, presented, expected,
    ):
        db, tooling, store = env
        if bindings is not None:
            tooling.replace_active_client_bindings(cid, bindings, actor="op")
        assert resolve(store, cid, presented).failure is expected


@pytest.mark.os_organism_proof("cross.governance_library_surface.oracle")
class TestLifecycleAndIdentity:
    def test_inactive_client(self, env):
        db, tooling, store = env
        tooling.replace_active_client_bindings(
            "internal_3", [_ip("127.0.0.1")], actor="op")
        tooling.deactivate_client("internal_3", actor="op")
        assert _resolve_ip(store, "internal_3", "127.0.0.1").failure is \
            IdentityFailure.INACTIVE_CLIENT


class TestLayer1Allowlist:
    @pytest.mark.parametrize(
        ("cid", "bindings", "expected"),
        [
            ("internal_2", [_ip("127.0.0.1")], {"8.8.8.8": False}),
            ("internal_2", [_ip("127.0.0.1"), _ip("192.168.50.197")],
             {"127.0.0.1": True, "192.168.50.197": True}),
            ("internal_1", [_ip("10.1.0.0/16")], {"10.1.2.3": True}),
            ("external_1", [_anchor("anchor")], {"127.0.0.1": False}),
            ("internal_2", [_ip("127.0.0.1")], {"not-an-ip": False}),
        ],
        ids=[
            "unbound_ip_denied",
            "ip_in_union_passes",
            "cidr_union_contains",
            "process_anchor_not_counted_as_ip",
            "garbage_ip_denied",
        ],
    )
    def test_unbound_ip_denied(self, env, cid, bindings, expected):
        db, tooling, store = env
        tooling.replace_active_client_bindings(cid, bindings, actor="op")
        for ip, allowed in expected.items():
            assert ip_allowlisted(store, ip) is allowed

    def test_empty_bindings_denies_all(self, env):
        _, _, store = env  # no bindings anywhere
        assert ip_allowlisted(store, "127.0.0.1") is False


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
