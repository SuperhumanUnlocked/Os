# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Model Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.Models"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_models.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Presence/ownership separation, BL-143 identity invariant, and the
#   STATUS-visible projection that excludes operation-local states.
# DocID: "ec-mainhost-lifecycle-test-models-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Models"]
# DependsOn: ["pip:pytest"]
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.bootstrap.facts import managed_identities
from Gepetto.EC.mainhost_lifecycle.controller import (
    derive_lifecycle_state,
    standalone_status,
)
from Gepetto.EC.mainhost_lifecycle.models import (
    OPERATION_LOCAL_STATES,
    STATUS_STATES,
    LifecycleState,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)


class TestPresenceContract:
    def test_presence_values_are_the_bl143_physical_set(self):
        assert {item.value for item in PresenceState} == {
            "ALIVE",
            "ABSENT",
            "INDETERMINATE",
        }

    def test_presence_does_not_carry_ownership_or_conflict(self):
        values = {item.value for item in PresenceState}
        assert "EXPECTED" not in values
        assert "FOREIGN" not in values
        assert "CONFLICT" not in values
        assert "READY" not in values

    def test_ownership_is_a_separate_axis(self):
        assert {item.value for item in OwnershipState} == {
            "EXPECTED",
            "FOREIGN",
            "UNVERIFIED",
        }
        assert not {item.value for item in OwnershipState} & {
            item.value for item in PresenceState
        }


class TestIdentityInvariant:
    def test_alive_requires_an_incarnation_identity(self):
        obs = new_observation("access", PresenceState.ALIVE, instance_id="pid:1")
        assert obs.presence is PresenceState.ALIVE
        assert obs.instance_id == "pid:1"

    def test_alive_without_identity_is_demoted_to_indeterminate(self):
        obs = new_observation("access", PresenceState.ALIVE, instance_id=None)
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.instance_id is None
        assert obs.evidence.diagnostic

    def test_blank_identity_is_not_a_weaker_alive(self):
        obs = new_observation("router", PresenceState.ALIVE, instance_id="   ")
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.instance_id is None

    def test_absent_never_carries_an_identity(self):
        obs = new_observation(
            "m2", PresenceState.ABSENT, instance_id="stale", diagnostic="gone"
        )
        assert obs.presence is PresenceState.ABSENT
        assert obs.instance_id is None

    def test_indeterminate_never_carries_an_identity(self):
        obs = new_observation(
            "caddy",
            PresenceState.INDETERMINATE,
            instance_id="maybe",
            diagnostic="denied",
        )
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.instance_id is None

    def test_indeterminate_is_never_silent(self):
        obs = new_observation("workerbee", PresenceState.INDETERMINATE)
        assert obs.evidence.diagnostic


class TestBl143Parity:
    def test_router_mirror_uses_the_same_presence_values(self):
        from Gepetto.EC.router.core._observation import PresenceState as RouterPresence

        assert {item.value for item in PresenceState} == {
            item.value for item in RouterPresence
        }

    def test_device_agent_mirror_uses_the_same_presence_values(self):
        from Gepetto.EC.device_agents.app.core.models import (
            PresenceState as AgentPresence,
        )

        assert {item.value for item in PresenceState} == {
            item.value for item in AgentPresence
        }


class TestStatusProjection:
    def test_standalone_status_vocabulary(self):
        assert STATUS_STATES == {"READY", "STOPPED", "BLOCKED", "CONFLICT", "UNKNOWN"}
        assert OPERATION_LOCAL_STATES == {"STARTING", "STOPPING", "FAILED"}
        assert not STATUS_STATES & OPERATION_LOCAL_STATES

    @pytest.mark.parametrize("identity", managed_identities())
    def test_alive_expected_projects_ready(self, identity):
        obs = new_observation(
            identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id=f"{identity}:1",
        )
        assert standalone_status(obs) is StatusState.READY

    @pytest.mark.parametrize("identity", managed_identities())
    def test_alive_foreign_projects_conflict_not_presence(self, identity):
        obs = new_observation(
            identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.FOREIGN,
            instance_id=f"{identity}:1",
        )
        assert obs.presence is PresenceState.ALIVE
        assert standalone_status(obs) is StatusState.CONFLICT
        assert "CONFLICT" not in {item.value for item in PresenceState}

    @pytest.mark.parametrize("identity", managed_identities())
    def test_absent_projects_stopped(self, identity):
        obs = new_observation(identity, PresenceState.ABSENT)
        assert standalone_status(obs) is StatusState.STOPPED

    @pytest.mark.parametrize("identity", managed_identities())
    def test_indeterminate_projects_unknown(self, identity):
        obs = new_observation(
            identity, PresenceState.INDETERMINATE, diagnostic="unreadable"
        )
        assert standalone_status(obs) is StatusState.UNKNOWN

    @pytest.mark.parametrize("identity", managed_identities())
    def test_alive_unverified_projects_unknown(self, identity):
        obs = new_observation(
            identity,
            PresenceState.ALIVE,
            ownership=OwnershipState.UNVERIFIED,
            instance_id=f"{identity}:1",
        )
        assert standalone_status(obs) is StatusState.UNKNOWN

    def test_unsatisfied_evidence_on_expected_alive_is_blocked(self):
        obs = new_observation(
            "caddy",
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id="caddy:1",
        )
        assert standalone_status(obs, evidence_satisfied=False) is StatusState.BLOCKED

    def test_standalone_status_never_returns_operation_local_states(self):
        cases = (
            new_observation(
                "access",
                PresenceState.ALIVE,
                ownership=OwnershipState.EXPECTED,
                instance_id="a:1",
            ),
            new_observation("access", PresenceState.ABSENT),
            new_observation(
                "access", PresenceState.INDETERMINATE, diagnostic="denied"
            ),
            new_observation(
                "access",
                PresenceState.ALIVE,
                ownership=OwnershipState.FOREIGN,
                instance_id="a:1",
            ),
        )
        for obs in cases:
            assert standalone_status(obs).value in STATUS_STATES
            assert standalone_status(obs).value not in OPERATION_LOCAL_STATES

    def test_starting_exists_only_as_an_operation_local_phase(self):
        obs = new_observation("access", PresenceState.ABSENT)
        phase = derive_lifecycle_state(
            obs, operation_phase=LifecycleState.STARTING
        )
        assert phase is LifecycleState.STARTING
        assert standalone_status(obs) is StatusState.STOPPED

    def test_stopping_exists_only_as_an_operation_local_phase(self):
        obs = new_observation(
            "router",
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id="r:1",
        )
        phase = derive_lifecycle_state(
            obs, operation_phase=LifecycleState.STOPPING
        )
        assert phase is LifecycleState.STOPPING
        assert standalone_status(obs) is StatusState.READY

    def test_failed_is_not_a_standalone_status_value(self):
        assert LifecycleState.FAILED.value not in STATUS_STATES
        assert LifecycleState.FAILED.value in OPERATION_LOCAL_STATES
