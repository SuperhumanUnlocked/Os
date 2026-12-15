from __future__ import annotations

import pytest

from os_organism.MK.governance.identity import BindingKind, BindingSpec
from os_organism.MK.governance.store import MKStore
from os_organism.MK.governance.tooling import GovernanceTooling, TopologyError


@pytest.fixture
def seeded_db_path(tmp_path, governance_template):
    # bootstrap-only base + create_client, NOT the 7-slot seed.
    # This suite only needs internal_0 (seeded base) plus internal_2 / external_1
    # as active clients to drive replace_active_client_bindings against — no seed
    # shape assumed, so it proves seed-independence.
    return governance_template(
        tmp_path, clients=["internal_2", "external_1"]
    )


@pytest.fixture
def tooling(seeded_db_path):
    return GovernanceTooling(seeded_db_path)


@pytest.fixture
def store(seeded_db_path):
    return MKStore(seeded_db_path)


def _ip(value: str) -> BindingSpec:
    return BindingSpec(BindingKind.IP_ALLOWLIST, value)


def _values(store: MKStore, client_id: str) -> set[str]:
    return {b.binding_value for b in store.list_bindings(client_id)}


class TestReplaceBindings:
    # external clients keep transitional ip_allowlist bindings: there is no
    # client_kind<->binding_kind check here (the resolver owns that transition).
    @pytest.mark.tier_b
    @pytest.mark.parametrize("client_id,specs", [
        ("internal_2", [_ip("127.0.0.1"), _ip("192.168.50.197")]),
        ("external_1", [_ip("::1")]),
        ("external_1", [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor-abc")]),
    ], ids=["internal-ips", "external-ip", "external-anchor"])
    def test_accepted_bindings_are_stored_active(self, tooling, store, client_id, specs):
        tooling.replace_active_client_bindings(client_id, specs, actor="op")
        bindings = store.list_bindings(client_id)
        assert {b.binding_value for b in bindings} == {s.binding_value for s in specs}
        assert all(b.status == "active" for b in bindings)

    def test_replace_is_delete_plus_insert(self, tooling, store):
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("10.0.0.1"), _ip("10.0.0.2")], actor="op"
        )
        # Second call with a different set fully supersedes the first.
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("10.0.0.9")], actor="op"
        )
        assert _values(store, "internal_2") == {"10.0.0.9"}

    @pytest.mark.tier_b
    def test_idempotent_no_drift(self, tooling, store):
        specs = [_ip("10.0.0.1"), _ip("10.0.0.2")]
        tooling.replace_active_client_bindings("internal_2", specs, actor="op")
        tooling.replace_active_client_bindings("internal_2", specs, actor="op")
        assert _values(store, "internal_2") == {"10.0.0.1", "10.0.0.2"}

    def test_unknown_client_rejected(self, tooling):
        with pytest.raises(TopologyError, match="unknown client"):
            tooling.replace_active_client_bindings(
                "internal_9", [_ip("127.0.0.1")], actor="op"
            )

    @pytest.mark.tier_b
    def test_malformed_client_id_rejected(self, tooling):
        with pytest.raises(TopologyError, match="invalid client_id format"):
            tooling.replace_active_client_bindings(
                "BOGUS", [_ip("127.0.0.1")], actor="op"
            )

    def test_empty_set_on_active_client_rejected(self, tooling):
        with pytest.raises(TopologyError, match="zero bindings"):
            tooling.replace_active_client_bindings(
                "internal_2", [], actor="op"
            )

    def test_invalid_binding_value_rejected(self, tooling):
        with pytest.raises(TopologyError, match="invalid binding_value"):
            tooling.replace_active_client_bindings(
                "internal_2", [_ip("not-an-ip")], actor="op"
            )

    def test_host_bit_cidr_rejected(self, tooling):
        """CIDR strictness flows through is_valid_binding_value."""
        with pytest.raises(TopologyError, match="invalid binding_value"):
            tooling.replace_active_client_bindings(
                "internal_2", [_ip("192.168.50.197/24")], actor="op"
            )

    @pytest.mark.tier_b
    def test_empty_actor_rejected(self, tooling):
        with pytest.raises(ValueError, match="actor"):
            tooling.replace_active_client_bindings(
                "internal_2", [_ip("127.0.0.1")], actor="  "
            )


class TestInternal0LoopbackGuard:
    def _seed_loopback(self, tooling):
        tooling.replace_active_client_bindings(
            "internal_0", [_ip("127.0.0.1"), _ip("::1")], actor="op"
        )

    def test_dropping_loopback_refused(self, tooling):
        self._seed_loopback(tooling)
        with pytest.raises(TopologyError, match="loopback"):
            tooling.replace_active_client_bindings(
                "internal_0", [_ip("192.168.1.5")], actor="op"
            )

    @pytest.mark.parametrize("value", ["192.168.1.5", "0.0.0.0/0", "::/0"])
    def test_only_loopback_additions_allowed(self, tooling, store, value):
        self._seed_loopback(tooling)
        local = [_ip("127.0.0.1"), _ip("::1"), _ip("127.0.0.0/8")]
        tooling.replace_active_client_bindings("internal_0", local, actor="op")
        with pytest.raises(TopologyError, match="loopback"):
            tooling.replace_active_client_bindings("internal_0", [*local, _ip(value)], actor="op")
        assert set(_values(store, "internal_0")) == {"127.0.0.1", "::1", "127.0.0.0/8"}

    def test_dropping_one_of_two_loopbacks_refused(self, tooling):
        self._seed_loopback(tooling)
        # Keep 127.0.0.1 but drop ::1 -> still a loopback drop -> refused.
        with pytest.raises(TopologyError, match="loopback"):
            tooling.replace_active_client_bindings(
                "internal_0", [_ip("127.0.0.1")], actor="op"
            )


class TestSnapshotHook:
    def test_hook_fires_after_success(self, seeded_db_path):
        fired: list[str] = []
        t = GovernanceTooling(
            seeded_db_path, snapshot_hook=lambda op: fired.append(op)
        )
        t.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1")], actor="op"
        )
        assert fired == ["replace_active_client_bindings"]

    @pytest.mark.tier_b
    def test_hook_not_fired_on_rejection(self, seeded_db_path):
        fired: list[str] = []
        t = GovernanceTooling(
            seeded_db_path, snapshot_hook=lambda op: fired.append(op)
        )
        with pytest.raises(TopologyError):
            t.replace_active_client_bindings("internal_2", [], actor="op")
        assert fired == []
