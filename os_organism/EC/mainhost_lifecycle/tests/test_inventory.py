from __future__ import annotations

import pytest

from os_organism.EC.bootstrap.facts import (
    SERVICE_FACTS,
    LifecycleResourceKind,
    fact_for,
    managed_identities,
)
from os_organism.EC.mainhost_lifecycle.controller import managed_facts, resolve_scope

pytestmark = pytest.mark.os_organism_proof("ec_bootstrap.start_decision_core.wiring")

MANAGED = ("access", "router", "workerbee", "m2", "caddy", "epoptis")


class TestSoleInventory:
    def test_managed_scope_is_the_five_workbench_services_and_the_observer(self):
        assert managed_identities() == MANAGED
        assert tuple(item.identity for item in SERVICE_FACTS) == MANAGED
        assert tuple(item.identity for item in managed_facts()) == MANAGED

    def test_controller_scope_uses_service_facts_not_a_second_registry(self):
        assert resolve_scope() == managed_identities()
        assert managed_facts() is SERVICE_FACTS


class TestLifecycleFacts:
    @pytest.mark.parametrize("identity", MANAGED)
    def test_every_managed_service_declares_a_tcp_listener(self, identity):
        fact = fact_for(identity)
        assert fact.lifecycle.resource_kind is LifecycleResourceKind.TCP_LISTENER
        # Configured under services.*, or derived under a `_` key (BL-192 AP-8).
        assert fact.port.startswith(("services.", "_epoptis."))
        assert fact.launch.owner_signature

    @pytest.mark.tier_b
    def test_lifecycle_resource_kind_has_no_speculative_cross_os_value(self):
        assert {item.value for item in LifecycleResourceKind} == {"tcp_listener"}
