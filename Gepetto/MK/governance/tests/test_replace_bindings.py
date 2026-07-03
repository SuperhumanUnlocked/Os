# ---
# Header_Standard: "V1.4"
# Title: "replace_active_client_bindings Unit Tests"
# DocType: "Code"
# CodeType: "Test"
# System: "Gepetto"
# Component: "Gepetto.MK.Governance.Tests"
# FilePath: "Gepetto/MK/governance/tests/test_replace_bindings.py"
# Layer: "Infrastructure"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "1 - Draft"
# Status: "Active"
# Summary: >
#   Unit tests for GovernanceTooling.replace_active_client_bindings (BL-062
#   AP-3.5): existing-client gate, empty-set refusal, value validation,
#   delete+insert semantics, idempotency, internal_0 loopback guard, and the
#   post-success snapshot hook.
# DocID: "bca6510a0c0000000000000000000000"
# Visibility: "Visible"
# Calls:
#   - "Gepetto.MK.Governance.Tooling"
#   - "Gepetto.MK.Governance.Store"
#   - "Gepetto.Persistence"
# DependsOn:
#   - "pip:pytest@8.3.3"
# ---

"""Unit tests for ``replace_active_client_bindings``."""
from __future__ import annotations

from pathlib import Path

import pytest

from Gepetto.MK.governance.identity import BindingKind, BindingSpec
from Gepetto.MK.governance.store import MKStore
from Gepetto.MK.governance.tooling import GovernanceTooling, TopologyError
from Gepetto.persistence.cli import DEFAULT_DB_REGISTRY, expected_version
from Gepetto.persistence.runner import MigrationRunner
from Gepetto.persistence.seed import apply_seeds

_GOVERNANCE_DIR = Path(__file__).resolve().parent.parent
_GOVERNANCE_SPEC = DEFAULT_DB_REGISTRY["governance"]


@pytest.fixture
def seeded_db_path(tmp_path):
    db_path = tmp_path / "governance.db"
    MigrationRunner(db_path, _GOVERNANCE_DIR / "migrations").migrate_up()
    apply_seeds(
        db_path,
        seeds_dir=_GOVERNANCE_DIR / "seeds",
        expected_version=expected_version(_GOVERNANCE_SPEC),
        force=False,
        db_name="governance",
    )
    return db_path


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
    def test_inserts_bindings_on_client_with_none(self, tooling, store):
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("127.0.0.1"), _ip("192.168.50.197")],
            actor="op",
        )
        assert _values(store, "internal_2") == {"127.0.0.1", "192.168.50.197"}

    def test_all_inserted_are_active(self, tooling, store):
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("10.0.0.1")], actor="op"
        )
        bindings = store.list_bindings("internal_2")
        assert bindings and all(b.status == "active" for b in bindings)

    def test_replace_is_delete_plus_insert(self, tooling, store):
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("10.0.0.1"), _ip("10.0.0.2")], actor="op"
        )
        # Second call with a different set fully supersedes the first.
        tooling.replace_active_client_bindings(
            "internal_2", [_ip("10.0.0.9")], actor="op"
        )
        assert _values(store, "internal_2") == {"10.0.0.9"}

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

    def test_empty_actor_rejected(self, tooling):
        with pytest.raises(ValueError, match="actor"):
            tooling.replace_active_client_bindings(
                "internal_2", [_ip("127.0.0.1")], actor="  "
            )

    def test_external_ip_allowlist_accepted(self, tooling, store):
        """No client_kind<->binding_kind check: external clients keep their
        transitional ip_allowlist bindings (AP-2 lossless carry, AP-4 owns the
        anchor transition)."""
        tooling.replace_active_client_bindings(
            "external_1", [_ip("::1")], actor="op"
        )
        assert _values(store, "external_1") == {"::1"}

    def test_process_anchor_accepted(self, tooling, store):
        tooling.replace_active_client_bindings(
            "external_1",
            [BindingSpec(BindingKind.PROCESS_ANCHOR, "anchor-abc")],
            actor="op",
        )
        assert _values(store, "external_1") == {"anchor-abc"}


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

    def test_keeping_loopback_and_adding_allowed(self, tooling, store):
        self._seed_loopback(tooling)
        tooling.replace_active_client_bindings(
            "internal_0",
            [_ip("127.0.0.1"), _ip("::1"), _ip("192.168.1.5")],
            actor="op",
        )
        assert "192.168.1.5" in _values(store, "internal_0")
        assert {"127.0.0.1", "::1"}.issubset(_values(store, "internal_0"))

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

    def test_hook_not_fired_on_rejection(self, seeded_db_path):
        fired: list[str] = []
        t = GovernanceTooling(
            seeded_db_path, snapshot_hook=lambda op: fired.append(op)
        )
        with pytest.raises(TopologyError):
            t.replace_active_client_bindings("internal_2", [], actor="op")
        assert fired == []
