from __future__ import annotations

import pytest

from os_organism.EC.mainhost_lifecycle.controller import (
    derive_lifecycle_state,
    standalone_status,
)
from os_organism.EC.mainhost_lifecycle.models import (
    OPERATION_LOCAL_STATES,
    STATUS_STATES,
    LifecycleState,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)


@pytest.mark.tier_b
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
    # One rule: an incarnation identity exists exactly when presence is ALIVE,
    # and an observation that cannot be ALIVE always says why.
    @pytest.mark.parametrize(
        ("service", "presence", "instance_id", "diagnostic", "kept_presence", "kept_instance"),
        [
            pytest.param(
                "access", PresenceState.ALIVE, "pid:1", None,
                PresenceState.ALIVE, "pid:1",
                id="alive-requires-an-incarnation-identity",
            ),
            pytest.param(
                "access", PresenceState.ALIVE, None, None,
                PresenceState.INDETERMINATE, None,
                id="alive-without-identity-is-demoted-to-indeterminate",
            ),
            pytest.param(
                "router", PresenceState.ALIVE, "   ", None,
                PresenceState.INDETERMINATE, None,
                id="blank-identity-is-not-a-weaker-alive",
            ),
            pytest.param(
                "m2", PresenceState.ABSENT, "stale", "gone",
                PresenceState.ABSENT, None,
                id="absent-never-carries-an-identity",
            ),
            pytest.param(
                "caddy", PresenceState.INDETERMINATE, "maybe", "denied",
                PresenceState.INDETERMINATE, None,
                id="indeterminate-never-carries-an-identity",
            ),
            pytest.param(
                "workerbee", PresenceState.INDETERMINATE, None, None,
                PresenceState.INDETERMINATE, None,
                id="indeterminate-is-never-silent",
            ),
        ],
    )
    def test_identity_exists_exactly_when_alive(
        self, service, presence, instance_id, diagnostic, kept_presence, kept_instance
    ):
        kwargs = {"instance_id": instance_id}
        if diagnostic is not None:
            kwargs["diagnostic"] = diagnostic
        obs = new_observation(service, presence, **kwargs)
        assert obs.presence is kept_presence
        assert obs.instance_id == kept_instance
        if kept_presence is PresenceState.INDETERMINATE:
            assert obs.evidence.diagnostic


class TestBl143Parity:
    def test_router_mirror_uses_the_same_presence_values(self):
        from os_organism.EC.router.core._observation import (
            PresenceState as RouterPresence,
        )

        assert {item.value for item in PresenceState} == {
            item.value for item in RouterPresence
        }

    @pytest.mark.os_organism_proof("ec_device_agents.target_launch_contract.wiring.mainhost_lifecycle")
    def test_device_agent_mirror_uses_the_same_presence_values(self):
        from os_organism.EC.device_agents.app.core.models import (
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

    # The projection does not branch on the service: one identity carries each
    # row.
    @pytest.mark.parametrize(
        ("presence", "ownership", "instance_id", "status"),
        [
            pytest.param(
                PresenceState.ALIVE, OwnershipState.EXPECTED, "access:1",
                StatusState.READY, id="alive-expected-projects-ready",
            ),
            pytest.param(
                PresenceState.ALIVE, OwnershipState.FOREIGN, "access:1",
                StatusState.CONFLICT, id="alive-foreign-projects-conflict-not-presence",
            ),
            pytest.param(
                PresenceState.ABSENT, None, None,
                StatusState.STOPPED, id="absent-projects-stopped",
            ),
            pytest.param(
                PresenceState.INDETERMINATE, None, None,
                StatusState.UNKNOWN, id="indeterminate-projects-unknown",
            ),
            pytest.param(
                PresenceState.ALIVE, OwnershipState.UNVERIFIED, "access:1",
                StatusState.UNKNOWN, id="alive-unverified-projects-unknown",
            ),
        ],
    )
    def test_observation_projects_a_standalone_status(
        self, presence, ownership, instance_id, status
    ):
        kwargs = {}
        if ownership is not None:
            kwargs["ownership"] = ownership
        if instance_id is not None:
            kwargs["instance_id"] = instance_id
        if presence is PresenceState.INDETERMINATE:
            kwargs["diagnostic"] = "unreadable"
        obs = new_observation("access", presence, **kwargs)
        assert obs.presence is presence
        projected = standalone_status(obs)
        assert projected is status
        assert projected.value in STATUS_STATES
        assert projected.value not in OPERATION_LOCAL_STATES
        assert projected.value not in {item.value for item in PresenceState}

    def test_unsatisfied_evidence_on_expected_alive_is_blocked(self):
        obs = new_observation(
            "caddy",
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id="caddy:1",
        )
        assert standalone_status(obs, evidence_satisfied=False) is StatusState.BLOCKED

    # Operation-local phases exist only when an operation names them; they never
    # become a standalone status, and nothing else is accepted as a phase.
    @pytest.mark.parametrize(
        ("phase", "presence", "status"),
        [
            pytest.param(
                LifecycleState.STARTING, PresenceState.ABSENT, StatusState.STOPPED,
                id="starting-exists-only-as-an-operation-local-phase",
            ),
            pytest.param(
                LifecycleState.STOPPING, PresenceState.ALIVE, StatusState.READY,
                id="stopping-exists-only-as-an-operation-local-phase",
            ),
            pytest.param(
                LifecycleState.FAILED, PresenceState.ALIVE, StatusState.READY,
                id="failed-is-not-a-standalone-status-value",
            ),
            pytest.param(
                LifecycleState.READY, PresenceState.ALIVE, StatusState.READY,
                id="a-standalone-state-is-refused-as-a-phase",
            ),
        ],
    )
    def test_operation_local_phases_stay_operation_local(self, phase, presence, status):
        kwargs = {}
        if presence is PresenceState.ALIVE:
            kwargs = {"ownership": OwnershipState.EXPECTED, "instance_id": "r:1"}
        obs = new_observation("router", presence, **kwargs)
        if phase.value in OPERATION_LOCAL_STATES:
            assert phase.value not in STATUS_STATES
            assert derive_lifecycle_state(obs, operation_phase=phase) is phase
        else:
            with pytest.raises(ValueError, match="not operation-local"):
                derive_lifecycle_state(obs, operation_phase=phase)
        assert standalone_status(obs) is status
