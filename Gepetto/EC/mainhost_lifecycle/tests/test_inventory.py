# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Inventory Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.Inventory"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_inventory.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   SERVICE_FACTS remains the sole managed inventory; lifecycle facts are
#   present for the five Workbench services and do not admit Heavy, Ollama or
#   Device Agent.
# DocID: "ec-mainhost-lifecycle-test-inventory-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.Bootstrap.Facts"]
# DependsOn: ["pip:pytest"]
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.bootstrap.facts import (
    SERVICE_FACTS,
    LifecycleResourceKind,
    fact_for,
    managed_identities,
)
from Gepetto.EC.mainhost_lifecycle.controller import managed_facts, resolve_scope

MANAGED = ("access", "router", "workerbee", "m2", "caddy")
OUTSIDE = ("heavy", "ollama", "device-agent", "spark", "tunnel")


class TestSoleInventory:
    def test_managed_scope_is_exactly_the_five_workbench_services(self):
        assert managed_identities() == MANAGED
        assert tuple(item.identity for item in SERVICE_FACTS) == MANAGED
        assert tuple(item.identity for item in managed_facts()) == MANAGED

    def test_controller_scope_uses_service_facts_not_a_second_registry(self):
        assert resolve_scope() == managed_identities()
        assert managed_facts() is SERVICE_FACTS

    @pytest.mark.parametrize("identity", OUTSIDE)
    def test_outside_authorities_are_not_in_the_inventory(self, identity):
        assert identity not in managed_identities()
        with pytest.raises(KeyError):
            fact_for(identity)


class TestLifecycleFacts:
    @pytest.mark.parametrize("identity", MANAGED)
    def test_every_managed_service_declares_a_tcp_listener(self, identity):
        fact = fact_for(identity)
        assert fact.lifecycle.resource_kind is LifecycleResourceKind.TCP_LISTENER
        assert fact.port.startswith("services.")
        assert fact.launch.owner_signature

    def test_lifecycle_resource_kind_has_no_speculative_cross_os_value(self):
        assert {item.value for item in LifecycleResourceKind} == {"tcp_listener"}
