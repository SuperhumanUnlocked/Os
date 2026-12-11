from __future__ import annotations

import functools

import pytest

from os_organism.EC.bootstrap.facts import fact_for, managed_identities
from os_organism.EC.bootstrap.observations import PortObservation, ProcessObservation
from os_organism.EC.bootstrap.ports import owner_signature
from os_organism.EC.bootstrap.tests.support import (
    INSTALLATION,
    image_from,
    make_context,
)
from os_organism.EC.mainhost_lifecycle.controller import (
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
from os_organism.EC.mainhost_lifecycle.guard import GuardReason, LockOutcome
from os_organism.EC.mainhost_lifecycle.models import (
    LifecycleVerb,
    OwnershipState,
    PresenceState,
    StatusState,
    new_observation,
)

pytestmark = pytest.mark.os_organism_proof("ec_bootstrap.start_decision_core.wiring")

MANAGED = managed_identities()
STAMP = "2026-09-06T00:00:00+00:00"

# BL-205 E-18: projections judge ownership in the synthetic lane `D:\repo`.
project_observation = functools.partial(project_observation, installation=INSTALLATION)
project_scope = functools.partial(project_scope, installation=INSTALLATION)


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
        listeners=(ProcessObservation(pid=pid, command_line=command, image=image_from(command)),),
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


_UNCHECKED = object()


def _port(kind: str, signature: str) -> PortObservation | None:
    return {
        "unobserved": None,
        "free": _free(),
        "time_wait": _time_wait(),
        "expected": _listener("access", rf'"D:\repo\.venv\Scripts\python.exe" {signature}', pid=51),
        "foreign": _listener("access", "C:\\other\\python.exe -m not.us", pid=9),
    }[kind]


class TestProjection:
    # The projection does not branch on the service: one identity carries each
    # row. Per-service facts are covered by test_inventory and by
    # test_project_scope_covers_every_requested_identity below.
    @pytest.mark.parametrize(
        ("port", "instance_id", "presence", "ownership", "kept_instance", "status"),
        [
            pytest.param(
                "unobserved", "x",
                PresenceState.INDETERMINATE, OwnershipState.UNVERIFIED, None,
                StatusState.UNKNOWN,
                id="unobserved-port-is-indeterminate-never-absent",
            ),
            pytest.param(
                "free", None,
                PresenceState.ABSENT, _UNCHECKED, _UNCHECKED,
                StatusState.STOPPED,
                id="free-port-is-absent",
            ),
            pytest.param(
                "time_wait", None,
                PresenceState.ABSENT, _UNCHECKED, _UNCHECKED,
                StatusState.STOPPED,
                id="time-wait-without-listener-is-absent-not-alive",
            ),
            pytest.param(
                "expected", "access:51",
                PresenceState.ALIVE, OwnershipState.EXPECTED, "access:51",
                StatusState.READY,
                id="expected-listener-is-alive-expected",
            ),
            pytest.param(
                "foreign", "access:9",
                PresenceState.ALIVE, OwnershipState.FOREIGN, _UNCHECKED,
                StatusState.CONFLICT,
                id="foreign-listener-is-alive-foreign-and-conflict",
            ),
            pytest.param(
                "expected", None,
                PresenceState.INDETERMINATE, _UNCHECKED, _UNCHECKED,
                StatusState.UNKNOWN,
                id="expected-listener-without-identity-is-demoted",
            ),
        ],
    )
    def test_observation_projects_presence_ownership_and_status(
        self, port, instance_id, presence, ownership, kept_instance, status
    ):
        fact = fact_for("access")
        signature = owner_signature(fact, make_context())
        obs = project_observation(
            fact,
            _port(port, signature),
            signature,
            instance_id=instance_id,
            observed_at=STAMP,
        )
        assert obs.presence is presence
        if ownership is not _UNCHECKED:
            assert obs.ownership is ownership
        if kept_instance is not _UNCHECKED:
            assert obs.instance_id == kept_instance
        if port == "time_wait":
            assert obs.evidence.facts.get("time_wait") == "3"
        assert standalone_status(obs) is status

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
