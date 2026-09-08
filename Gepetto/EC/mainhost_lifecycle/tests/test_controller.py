# ---
# Header_Standard: "V1.4"
# Title: "MainHost Lifecycle Controller Tests"
# DocType: "Test"
# System: "Gepetto"
# Component: "Gepetto.EC.MainHostLifecycle.Tests.Controller"
# FilePath: "Gepetto/EC/mainhost_lifecycle/tests/test_controller.py"
# Layer: "Test"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Controller decisions: presence/ownership projection from port evidence,
#   mutation gates, and the post-reclaim re-observation requirement.
# DocID: "ec-mainhost-lifecycle-test-controller-001"
# Visibility: "Visible"
# Calls: ["Gepetto.EC.MainHostLifecycle.Controller"]
# DependsOn: ["pip:pytest"]
# ---

from __future__ import annotations

import pytest

from Gepetto.EC.bootstrap.facts import fact_for, managed_identities
from Gepetto.EC.bootstrap.observations import PortObservation, ProcessObservation
from Gepetto.EC.bootstrap.ports import owner_signature
from Gepetto.EC.bootstrap.tests.support import make_context
from Gepetto.EC.mainhost_lifecycle.controller import (
    ScopeError,
    decide_mutation,
    mutation_permitted,
    project_observation,
    project_scope,
    resolve_scope,
    scoped_facts,
    standalone_status,
    stop_order,
)
from Gepetto.EC.mainhost_lifecycle.guard import GuardReason, LockOutcome
from Gepetto.EC.mainhost_lifecycle.models import (
    LifecycleVerb,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)

MANAGED = managed_identities()
STAMP = "2026-09-06T00:00:00+00:00"


def _acquired(*, reclaimed=False) -> LockOutcome:
    reason = GuardReason.RECLAIMED if reclaimed else GuardReason.ACQUIRED
    return LockOutcome(
        True,
        "lock",
        "acquired" if not reclaimed else "acquired; cleared stale lock of pid 1",
        reason,
    )


def _busy() -> LockOutcome:
    return LockOutcome(False, "lock", "another operation is live", GuardReason.BUSY)


def _unknown() -> LockOutcome:
    return LockOutcome(
        False, "lock", "UNKNOWN_LOCK_OWNER: unverifiable", GuardReason.UNKNOWN_LOCK_OWNER
    )


def _listener(identity: str, command: str, pid: int = 77) -> PortObservation:
    return PortObservation(
        port=8100,
        listeners=(ProcessObservation(pid=pid, command_line=command),),
    )


def _free() -> PortObservation:
    return PortObservation(port=8100)


def _time_wait() -> PortObservation:
    return PortObservation(port=8100, time_wait=3)


class TestScope:
    def test_empty_scope_is_the_managed_set(self):
        assert resolve_scope() == MANAGED

    def test_unknown_identity_fails_closed(self):
        with pytest.raises(ScopeError, match="heavy"):
            resolve_scope(("access", "heavy"))

    def test_device_agent_is_not_in_scope(self):
        with pytest.raises(ScopeError, match="device-agent"):
            resolve_scope(("device-agent",))

    @pytest.mark.parametrize("identity", MANAGED)
    def test_each_managed_identity_is_accepted(self, identity):
        assert resolve_scope((identity,)) == (identity,)

    def test_stop_order_is_reverse_inventory(self):
        assert stop_order() == tuple(reversed(MANAGED))

    def test_stop_order_filters_scope_but_keeps_inventory_reverse(self):
        assert stop_order(("access", "caddy")) == ("caddy", "access")

    def test_scoped_facts_preserve_inventory_order(self):
        facts = scoped_facts(("caddy", "access"))
        assert tuple(item.identity for item in facts) == ("access", "caddy")


class TestProjection:
    @pytest.mark.parametrize("identity", MANAGED)
    def test_unobserved_port_is_indeterminate_never_absent(self, identity):
        fact = fact_for(identity)
        obs = project_observation(
            fact, None, "sig", observed_at=STAMP, instance_id="x"
        )
        assert obs.presence is PresenceState.INDETERMINATE
        assert obs.ownership is OwnershipState.UNVERIFIED
        assert obs.instance_id is None
        assert standalone_status(obs) is StatusState.UNKNOWN

    @pytest.mark.parametrize("identity", MANAGED)
    def test_free_port_is_absent(self, identity):
        fact = fact_for(identity)
        obs = project_observation(fact, _free(), "sig", observed_at=STAMP)
        assert obs.presence is PresenceState.ABSENT
        assert standalone_status(obs) is StatusState.STOPPED

    def test_time_wait_without_listener_is_absent_not_alive(self):
        fact = fact_for("access")
        obs = project_observation(fact, _time_wait(), "sig", observed_at=STAMP)
        assert obs.presence is PresenceState.ABSENT
        assert obs.evidence.facts.get("time_wait") == "3"
        assert standalone_status(obs) is StatusState.STOPPED

    @pytest.mark.parametrize("identity", MANAGED)
    def test_expected_listener_is_alive_expected(self, identity):
        fact = fact_for(identity)
        context = make_context()
        signature = owner_signature(fact, context)
        obs = project_observation(
            fact,
            _listener(identity, signature, pid=51),
            signature,
            instance_id=f"{identity}:51",
            observed_at=STAMP,
        )
        assert obs.presence is PresenceState.ALIVE
        assert obs.ownership is OwnershipState.EXPECTED
        assert obs.instance_id == f"{identity}:51"
        assert standalone_status(obs) is StatusState.READY

    @pytest.mark.parametrize("identity", MANAGED)
    def test_foreign_listener_is_alive_foreign_and_conflict(self, identity):
        fact = fact_for(identity)
        obs = project_observation(
            fact,
            _listener(identity, "C:\\other\\python.exe -m not.us", pid=9),
            "expected-signature",
            instance_id=f"{identity}:9",
            observed_at=STAMP,
        )
        assert obs.presence is PresenceState.ALIVE
        assert obs.ownership is OwnershipState.FOREIGN
        assert standalone_status(obs) is StatusState.CONFLICT

    def test_expected_listener_without_identity_is_demoted(self):
        fact = fact_for("m2")
        signature = "-m Gepetto.M2.service"
        obs = project_observation(
            fact,
            _listener("m2", signature),
            signature,
            instance_id=None,
            observed_at=STAMP,
        )
        assert obs.presence is PresenceState.INDETERMINATE
        assert standalone_status(obs) is StatusState.UNKNOWN

    def test_project_scope_covers_every_requested_identity(self):
        context = make_context()
        observations = {identity: _free() for identity in MANAGED}
        projected = project_scope(observations, context, observed_at=STAMP)
        assert tuple(item.service_id for item in projected) == MANAGED
        assert all(item.presence is PresenceState.ABSENT for item in projected)


class TestMutationPermission:
    def test_absent_permits_mutation(self):
        assert mutation_permitted(new_observation("access", PresenceState.ABSENT))

    def test_alive_expected_permits_mutation(self):
        assert mutation_permitted(
            new_observation(
                "access",
                PresenceState.ALIVE,
                ownership=OwnershipState.EXPECTED,
                instance_id="a:1",
            )
        )

    def test_alive_foreign_forbids_mutation(self):
        assert not mutation_permitted(
            new_observation(
                "access",
                PresenceState.ALIVE,
                ownership=OwnershipState.FOREIGN,
                instance_id="a:1",
            )
        )

    def test_indeterminate_forbids_mutation(self):
        assert not mutation_permitted(
            new_observation(
                "access", PresenceState.INDETERMINATE, diagnostic="denied"
            )
        )

    def test_alive_unverified_forbids_mutation(self):
        assert not mutation_permitted(
            new_observation(
                "access",
                PresenceState.ALIVE,
                ownership=OwnershipState.UNVERIFIED,
                instance_id="a:1",
            )
        )


class TestGuardedDecision:
    def test_busy_guard_forbids_mutation(self):
        decision = decide_mutation(
            _busy(),
            (new_observation("access", PresenceState.ABSENT),),
            verb=LifecycleVerb.START,
        )
        assert not decision.allowed
        assert not decision.requires_reobservation

    def test_unknown_lock_owner_forbids_mutation(self):
        decision = decide_mutation(
            _unknown(),
            (new_observation("access", PresenceState.ABSENT),),
            verb=LifecycleVerb.STOP,
        )
        assert not decision.allowed
        assert "UNKNOWN_LOCK_OWNER" in decision.reason

    def test_reclaim_without_fresh_observation_forbids_mutation(self):
        decision = decide_mutation(
            _acquired(reclaimed=True),
            (new_observation("access", PresenceState.ABSENT),),
            verb=LifecycleVerb.START,
        )
        assert not decision.allowed
        assert decision.requires_reobservation

    def test_reclaim_does_not_use_the_pre_reclaim_observation(self):
        stale_view = new_observation(
            "access",
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id="old:1",
        )
        decision = decide_mutation(
            _acquired(reclaimed=True),
            (stale_view,),
            verb=LifecycleVerb.START,
        )
        assert not decision.allowed
        assert decision.requires_reobservation
        assert decision.observations == (stale_view,)

    def test_post_reclaim_observation_is_what_mutation_sees(self):
        pre = new_observation(
            "access",
            PresenceState.ALIVE,
            ownership=OwnershipState.EXPECTED,
            instance_id="old:1",
        )
        post = new_observation("access", PresenceState.ABSENT)
        decision = decide_mutation(
            _acquired(reclaimed=True),
            (pre,),
            verb=LifecycleVerb.START,
            post_reclaim_observations=(post,),
        )
        assert decision.allowed
        assert not decision.requires_reobservation
        assert decision.observations == (post,)
        assert decision.statuses == (("access", StatusState.STOPPED),)

    def test_clean_acquire_does_not_require_reobservation(self):
        obs = new_observation("access", PresenceState.ABSENT)
        decision = decide_mutation(
            _acquired(reclaimed=False),
            (obs,),
            verb=LifecycleVerb.START,
        )
        assert decision.allowed
        assert not decision.requires_reobservation

    def test_foreign_observation_after_reclaim_still_forbids_mutation(self):
        post = new_observation(
            "router",
            PresenceState.ALIVE,
            ownership=OwnershipState.FOREIGN,
            instance_id="r:9",
        )
        decision = decide_mutation(
            _acquired(reclaimed=True),
            (new_observation("router", PresenceState.ABSENT),),
            verb=LifecycleVerb.START,
            post_reclaim_observations=(post,),
        )
        assert not decision.allowed
        assert not decision.requires_reobservation
        assert "CONFLICT" in decision.reason
